"""Multi-phase Hermite-Simpson direct collocation built on CasADi and IPOPT."""
from dataclasses import dataclass
import numpy as np
import casadi as ca


class SolveError(RuntimeError):
    pass


SCALE_R, SCALE_V, SCALE_T = 1e5, 1e3, 100.0


@dataclass
class Phase:
    name: str
    rhs: ca.Function                 # models.rhs
    mesh: np.ndarray                 # interval fractions, sum = 1
    mass_scale: float
    T: tuple                         # (lb, ub) duration [s]
    throttle: tuple = (0.0, 0.0)     # (lb, ub); equal bounds fix the throttle
    b_fixed: np.ndarray | None = None       # fixed body axis (vertical rise)
    alpha_max_deg: float | None = None      # total angle of attack limit
    aft: bool = False                # engines-first flight: b opposes velocity
    limits: tuple = ()               # (id, quantity, value) path constraints
    heat_k: float = np.nan           # Equation: heat flux = heat_k * sqrt(rho) * V^3 (Sutton-Graves)
    rate_max: float | None = None           # rad/s, body axis
    h_min: float = 0.0
    branch: str = "ascent"

    def __post_init__(self):
        if np.isnan(self.heat_k) and any(quantity == "heat_flux_W_m2" for _, quantity, _ in self.limits):
            raise ValueError(f"phase '{self.name}' has a heat flux limit but no heat_k")


@dataclass
class PhaseData:
    """Samples on nodes and interval midpoints (2K+1 columns), SI units."""
    s: np.ndarray                    # normalised time 0..1
    T: float
    r: np.ndarray
    v: np.ndarray
    m: np.ndarray
    b: np.ndarray
    th: np.ndarray

    def resample(self, s):
        f = lambda a: np.array([np.interp(s, self.s, x) for x in np.atleast_2d(a)])
        b = f(self.b)
        b /= np.linalg.norm(b, axis=0)
        return PhaseData(s, self.T, f(self.r), f(self.v), f(self.m)[0], b, f(self.th)[0])


def points(mesh):
    n = np.r_[0, np.cumsum(mesh)]
    n[-1] = 1.0
    s = np.empty(2 * len(mesh) + 1)
    s[::2], s[1::2] = n, 0.5 * (n[1:] + n[:-1])
    return s


class NLP:
    def __init__(self):
        self.w, self.lbw, self.ubw, self.w0 = [], [], [], []
        self.g, self.lbg, self.ubg, self.gname = [], [], [], []
        self.obj = 0
        self.ph = {}

    def var(self, name, shape, bounds, x0):
        x = ca.MX.sym(name, *shape)
        full = lambda a: np.broadcast_to(np.asarray(a, float), shape).ravel(order="F")
        self.w.append(ca.vec(x))
        self.lbw.append(full(bounds[0])), self.ubw.append(full(bounds[1])), self.w0.append(full(x0))
        return x

    def con(self, name, expr, lb=0.0, ub=0.0, scale=1.0):
        """lb <= expr / scale <= ub"""
        e = ca.vec(expr) / scale
        n = e.numel()
        self.g.append(e), self.gname.append((name, n))
        self.lbg.append(np.full(n, lb) if np.isscalar(lb) else np.ravel(lb))
        self.ubg.append(np.full(n, ub) if np.isscalar(ub) else np.ravel(ub))

    def add(self, p: Phase, guess: PhaseData, smooth=1e-5):
        K, N = len(p.mesh), 2 * len(p.mesh) + 1
        g = guess.resample(points(p.mesh))
        r = self.var(p.name + "_r", (3, N), (-np.inf, np.inf), g.r / SCALE_R)
        v = self.var(p.name + "_v", (3, N), (-np.inf, np.inf), g.v / SCALE_V)
        m = self.var(p.name + "_m", (1, N), (1e-3, np.inf), (g.m / p.mass_scale)[None])
        T = self.var(p.name + "_T", (1, 1), (p.T[0] / SCALE_T, p.T[1] / SCALE_T),
                     np.clip(g.T, *p.T) / SCALE_T)
        if p.b_fixed is None:
            b = self.var(p.name + "_b", (3, N), (-1.1, 1.1), g.b)
            # the first column is linked to an axis that is already unit length; constraining it again is redundant
            self.con(p.name + ":unit axis", ca.sum1(b[:, 1:] ** 2), 1, 1)
        else:
            b = ca.repmat(ca.DM(p.b_fixed), 1, N)
        th = self.var(p.name + "_th", (1, N), p.throttle, np.clip(g.th, *p.throttle)[None])
        o = p.rhs.map(N)(r=r * SCALE_R, v=v * SCALE_V, m=m * p.mass_scale, b=b, th=th)
        x = ca.vertcat(r, v, m)
        sc = np.r_[[SCALE_R] * 3, [SCALE_V] * 3, p.mass_scale]
        f = o["dx"] * SCALE_T / ca.repmat(ca.DM(sc), 1, N)
        h = ca.repmat(T * ca.DM(p.mesh).T, 7, 1)
        x0, xm, x1 = x[:, 0:N - 1:2], x[:, 1:N:2], x[:, 2:N:2]
        f0, fm, f1 = f[:, 0:N - 1:2], f[:, 1:N:2], f[:, 2:N:2]
        self.con(p.name + ":hermite", xm - 0.5 * (x0 + x1) - h / 8 * (f0 - f1))
        self.con(p.name + ":simpson", x1 - x0 - h / 6 * (f0 + 4 * fm + f1))
        if p.h_min is not None and p.b_fixed is None:
            self.con(p.name + ":altitude", o["h"][1:-1] / 1e4, p.h_min / 1e4, np.inf)
        for lid, quantity, val in p.limits:
            low = -np.inf
            if quantity == "dynamic_pressure_Pa":
                e = o["q"] / val
            elif quantity == "heat_flux_W_m2":
                e = p.heat_k * ca.sqrt(o["rho"]) * o["V"] ** 3 / val
            elif quantity == "axial_accel_g":            # sensed: thrust + aerodynamic force along the body axis
                e, low = o["ax"] / (val * 9.80665), -1.0
            elif quantity == "q_alpha_Pa_deg":           # squared to stay smooth at zero incidence
                e = o["qa2"] / np.radians(val) ** 2
            else:
                raise ValueError(quantity)
            self.con(f"{p.name}:limit:{lid}", e, low, 1)
        if p.alpha_max_deg is not None:
            c = np.cos(np.radians(p.alpha_max_deg))
            self.con(p.name + ":alpha", (-1 if p.aft else 1) * o["cosa"], c, np.inf)
        if p.b_fixed is None:
            db = b[:, 1:] - b[:, :-1]
            half = ca.DM(np.repeat(p.mesh, 2) / 2).T
            if p.rate_max:
                # angle between unit vectors p, q: tan(a/2) = |p - q| / |p + q|. Exact for any step; the small
                # number keeps the square roots smooth at 0 and 180 deg and changes the angle by 0.001 deg at most.
                diff, total = ca.sum1(db ** 2), ca.sum1((b[:, 1:] + b[:, :-1]) ** 2)
                angle = 2 * ca.atan2(ca.sqrt(diff + 1e-10), ca.sqrt(total + 1e-10))
                self.con(p.name + ":rate", angle ** 2 - (p.rate_max * T * SCALE_T * half) ** 2, -np.inf, 0)
            self.obj += smooth * ca.sum2(ca.sum1(db ** 2) / half)
        if p.throttle[1] > p.throttle[0]:
            self.con(p.name + ":linear throttle", th[1::2] - 0.5 * (th[:-1:2] + th[2::2]))
            self.obj += smooth * ca.sum2((th[1:] - th[:-1]) ** 2) * K
        self.ph[p.name] = dict(p=p, r=r, v=v, m=m, b=b, T=T, th=th, o=o)
        return self.ph[p.name]

    def solve(self, tol, max_iter, verbose=False, mu0=1e-1):
        w, g = ca.vertcat(*self.w), ca.vertcat(*self.g)
        lbg, ubg = np.concatenate(self.lbg), np.concatenate(self.ubg)
        opt = {"ipopt.tol": tol, "ipopt.max_iter": max_iter, "ipopt.print_level": 5 if verbose else 0,
               "print_time": False, "ipopt.sb": "yes", "ipopt.mu_strategy": "adaptive" if mu0 > 1e-2 else "monotone",
               "ipopt.mu_init": mu0, "ipopt.acceptable_iter": 0, "ipopt.constr_viol_tol": 1e-7,
               "ipopt.nlp_scaling_method": "gradient-based", "ipopt.max_cpu_time": 600.0}
        if mu0 <= 1e-2:
            opt |= {"ipopt.warm_start_init_point": "yes", "ipopt.warm_start_bound_push": 1e-5,
                    "ipopt.warm_start_mult_bound_push": 1e-5, "ipopt.bound_push": 1e-5}
        S = ca.nlpsol("S", "ipopt", {"x": w, "f": self.obj, "g": g}, opt)
        sol = S(x0=np.concatenate(self.w0), lbx=np.concatenate(self.lbw), ubx=np.concatenate(self.ubw),
                lbg=lbg, ubg=ubg)
        st = S.stats()
        gv = np.array(sol["g"]).ravel()
        viol = np.maximum(lbg - gv, 0) + np.maximum(gv - ubg, 0)
        if st["return_status"] != "Solve_Succeeded":
            worst, i = [], 0
            for name, n in self.gname:
                worst.append((viol[i:i + n].max(initial=0), name))
                i += n
            largest = ", ".join(f"{n}={v:.1e}" for v, n in sorted(worst, reverse=True)[:5])
            raise SolveError(f"IPOPT: {st['return_status']} after {st['iter_count']} iterations. "
                             f"Largest scaled violations: {largest}")
        self.val = lambda e: np.array(ca.Function("e", [w], [ca.densify(e)])(sol["x"]))
        price: dict[str, float] = {}
        lam, i = np.array(sol["lam_g"]).ravel(), 0
        for name, n in self.gname:                       # -d(objective)/d(relative limit), summed per limit id
            if ":limit:" in name:
                lid = name.split(":")[-1]
                price[lid] = price.get(lid, 0.0) + float(np.abs(lam[i:i + n]).sum())
            i += n
        self.price = price
        out = {}
        for n, d in self.ph.items():
            out[n] = PhaseData(points(d["p"].mesh), float(self.val(d["T"]).item() * SCALE_T),
                               self.val(d["r"]) * SCALE_R, self.val(d["v"]) * SCALE_V,
                               self.val(d["m"]).ravel() * d["p"].mass_scale, self.val(ca.MX(d["b"])),
                               self.val(d["th"]).ravel())
        return out, dict(ipopt_options=opt, iterations=st["iter_count"], max_violation=float(viol.max()), variables=w.numel(),
                         constraints=g.numel())
