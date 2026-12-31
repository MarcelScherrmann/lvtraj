"""Mission definition: phase table, branch links, objective, staged solution and mesh refinement."""
from dataclasses import dataclass
from itertools import pairwise
import time
from typing import Any
import numpy as np
import casadi as ca
from . import models as M
from .ocp import NLP, SCALE_R, SCALE_V, Phase, SolveError
from .guess import Guess
from . import provenance, verify

ASCENT = ["rise", "ascent", "s2_coast", "s2_burn1", "s2_burn2"]
RETURN = ["flip", "boostback", "coast", "entry", "aero", "landing"]
_K = dict(rise=3, ascent=36, s2_coast=3, s2_burn1=10, s2_burn2=22, flip=8, boostback=12, coast=24, entry=8,
          aero=24, landing=14)
LANDING_R, LANDING_V = 1e3, 1e2                  # m, m/s: touchdown needs tighter scaling than the flight


def bounds_s(item):
    """Shortest and longest duration of a phase or burn in the case file."""
    return item.min_duration_s, item.max_duration_s


def _burn_bounds(burn, throttle_min) -> dict[str, Any]:
    return dict(throttle=(throttle_min, burn.throttle_max), T=bounds_s(burn))


@dataclass
class Result:
    cfg: object
    phases: dict
    payload_kg: float
    stats: dict
    mission: object
    peaks: dict                      # {phase: {path quantity: peak}}, along the re-integrated trajectory
    provenance: dict


class Mission:
    def __init__(self, cfg, log=print):
        self.c, self.log = cfg, log
        self.fr = M.Frame(cfg.launch_site)
        self.mode = cfg.recovery.mode
        self.back = {"expendable": [], "downrange": [p for p in RETURN if p != "boostback"], "rtls": RETURN}[self.mode]
        s1, s2, r = cfg.stage1, cfg.stage2, cfg.recovery
        rec = self.mode != "expendable"
        self.s1_dry = s1.dry_mass_kg + (r.recovery_hardware_kg if rec else 0)
        self.s1_end = self.s1_dry + s1.residual_kg + (r.landing_reserve_kg if rec else 0)
        self.s2_wet = s2.dry_mass_kg + s2.propellant_kg + s2.fairing_mass_kg
        # NLP scales [kg], taken from the vehicle: a scaled mass is of order 1 for any vehicle size
        self.scale_stack = self.s1_dry + s1.propellant_kg + self.s2_wet
        self.scale_s2 = self.s2_wet
        self.scale_s1 = self.s1_end
        self.scale_payload = 0.1 * self.s2_wet                   # also scales the objective
        self.pad = (self.fr.to_enu(r.pad_latitude_deg, r.pad_longitude_deg, r.pad_altitude_m)
                    if self.mode == "rtls" else None)
        self._rhs = {}
        self.phase_names = ASCENT + self.back
        self.mesh = {n: np.full(k, 1 / k) for n in self.phase_names
                     for k in [max(3, int(round(_K[n] * cfg.numerics.mesh_scale)))]}

    # ---- physics per phase ----
    def _model(self, name):
        s1, s2, r = self.c.stage1, self.c.stage2, self.c.recovery
        if name in ("rise", "ascent"):
            return s1.engine, s1.engine_count, s1.aero_ascent, 1.0
        if name.startswith("s2"):
            return s2.engine, 0 if name == "s2_coast" else 1, s2.aero, 1.0
        if name in ("flip", "coast", "aero"):
            return s1.engine, 0, s1.aero_descent, 1.0
        b = getattr(r, name)
        return s1.engine, b.engines, s1.aero_descent, b.drag_factor

    def np_rhs(self, name):
        return verify.make_rhs(self.fr, *self._model(name))

    def phase(self, name):
        a, r, deg, pc = self.c.ascent, self.c.recovery, np.pi / 180, self.c.path_constraints
        if name not in self._rhs:
            self._rhs[name] = M.rhs(self.fr, *self._model(name))
        rn = pc.return_nose_radius_m if name in RETURN else pc.ascent_nose_radius_m
        k = dict(name=name, rhs=self._rhs[name], mesh=self.mesh[name], heat_k=M.SUTTON_GRAVES / np.sqrt(rn),
                 limits=tuple((x.id, x.quantity, x.value) for x in pc.limits if name in x.phases))
        th1, th2 = self.c.stage1.engine.throttle_min, self.c.stage2.engine.throttle_min
        up = dict(rate_max=a.max_attitude_rate_deg_s * deg)
        dn = dict(rate_max=r.max_attitude_rate_deg_s * deg,
                  h_min=r.pad_altitude_m if self.mode == "rtls" else 0.0, branch="return", mass_scale=self.scale_s1)
        durations = self.c.phase_durations
        aft = dict(alpha_max_deg=r.max_alpha_deg, aft=True)

        if name == "rise":
            return Phase(**k, mass_scale=self.scale_stack, T=bounds_s(durations.rise), throttle=(1, 1),
                         b_fixed=np.array([0, 0, 1.0]))
        if name == "ascent":
            return Phase(**k, mass_scale=self.scale_stack, T=bounds_s(durations.ascent), throttle=(th1, 1),
                         alpha_max_deg=a.max_alpha_deg, **up)
        if name == "s2_coast":
            return Phase(**k, mass_scale=self.scale_s2, T=(a.separation_coast_s,) * 2, **up)
        if name in ("s2_burn1", "s2_burn2"):
            return Phase(**k, mass_scale=self.scale_s2, T=bounds_s(getattr(durations, name)), throttle=(th2, 1), **up)
        if name == "flip":
            return Phase(**k, T=bounds_s(durations.flip), **dn)
        if name == "coast":
            return Phase(**k, T=bounds_s(durations.coast), **dn)
        if name == "aero":
            return Phase(**k, T=bounds_s(durations.aero), **dn, **aft)
        if name == "boostback":
            return Phase(**k, **_burn_bounds(r.boostback, th1), **dn)
        if name == "entry":
            return Phase(**k, **_burn_bounds(r.entry, th1), **dn, **aft)
        if name == "landing":
            return Phase(**k, **_burn_bounds(r.landing, th1), **dn)
        raise KeyError(name)

    # ---- NLP assembly ----
    def build(self, guess, names, payload0, fixed_meco=None, fixed_sep=None):
        c, fr = self.c, self.fr
        P = NLP()
        d = {n: P.add(self.phase(n), guess[n]) for n in names}
        # end values of a phase in SI units; j = 0 or -1
        pos = lambda n, j: d[n]["r"][:, j] * SCALE_R
        vel = lambda n, j: d[n]["v"][:, j] * SCALE_V
        axis = lambda n, j: d[n]["b"][:, j]
        mass = lambda n, j: d[n]["m"][j] * d[n]["p"].mass_scale

        def link(a, b):
            P.con(f"link {a}>{b} r", pos(a, -1) - pos(b, 0), scale=SCALE_R)
            P.con(f"link {a}>{b} v", vel(a, -1) - vel(b, 0), scale=SCALE_V)
            P.con(f"link {a}>{b} b", axis(a, -1) - axis(b, 0))
        if "rise" in d:
            pay = P.var("payload", (1, 1), (0, np.inf), payload0 / self.scale_payload) * self.scale_payload
            stack2 = self.s2_wet + pay
            P.con("pad position", pos("rise", 0), scale=SCALE_R)
            P.con("pad velocity", vel("rise", 0), scale=SCALE_V)
            P.con("lift-off mass", mass("rise", 0) - (self.s1_dry + c.stage1.propellant_kg + stack2),
                  scale=self.scale_stack)
            P.con("vertical rise", pos("rise", -1)[2] - c.ascent.vertical_rise_m, scale=1e3)
            link("rise", "ascent")
            P.con("mass rise>ascent", mass("rise", -1) - mass("ascent", 0), scale=self.scale_stack)
            link("ascent", "s2_coast"), link("s2_coast", "s2_burn1"), link("s2_burn1", "s2_burn2")
            P.con("mass s2", ca.vertcat(mass("s2_coast", 0) - stack2, mass("s2_burn1", 0) - mass("s2_coast", -1),
                                        mass("s2_burn2", 0) - mass("s2_burn1", -1) + c.stage2.fairing_mass_kg),
                  scale=self.scale_s2)
            o = d["s2_burn1"]["o"]
            P.con("fairing heat flux", 0.5 * o["rho"][-1] * o["V"][-1] ** 3 / c.ascent.fairing_heat_flux_W_m2,
                  -np.inf, 1)
            P.con("s2 residual", mass("s2_burn2", -1) - (c.stage2.dry_mass_kg + c.stage2.residual_kg + pay),
                  0, np.inf, scale=self.scale_s2)
            # insertion at perigee (any point for a circular orbit)
            R = pos("s2_burn2", -1) + fr.R0
            v = vel("s2_burn2", -1) + ca.cross(ca.DM(fr.w), R)
            rp, ra = M.RE + c.orbit.perigee_km * 1e3, M.RE + c.orbit.apogee_km * 1e3
            vp = np.sqrt(M.MU * (2 / rp - 2 / (rp + ra)))
            H = ca.cross(R, v)
            P.con("insertion radius", ca.sqrt(ca.dot(R, R)) - rp, scale=SCALE_R)
            P.con("insertion speed", ca.sqrt(ca.dot(v, v)) - vp, scale=SCALE_V)
            P.con("insertion flight path", ca.dot(R, v), scale=rp * SCALE_V)
            P.con("inclination", ca.dot(H, fr.k) / ca.sqrt(ca.dot(H, H)) - np.cos(np.radians(c.orbit.inclination_deg)))
            s1_sep = mass("ascent", -1) - stack2
            if fixed_meco is not None:
                P.con("fixed MECO", s1_sep - fixed_meco, scale=self.scale_s1)
            elif not self.back:
                P.con("s1 residual", s1_sep - self.s1_end, 0, np.inf, scale=self.scale_s1)
            P.obj -= pay / self.scale_payload
        if "flip" in d:
            seq = [n for n in self.back]
            if "ascent" in d:
                link("ascent", "flip")
                P.con("mass s1", mass("flip", 0) - s1_sep, scale=self.scale_s1)
            else:
                y, b = fixed_sep
                P.con("sep position", pos("flip", 0) - y[:3], scale=SCALE_R)
                P.con("sep velocity", vel("flip", 0) - y[3:6], scale=SCALE_V)
                P.con("sep axis", axis("flip", 0) - b)
                P.obj += mass("flip", 0) / self.scale_s1
            for a, b in pairwise(seq):
                link(a, b)
                P.con(f"mass {a}>{b}", mass(a, -1) - mass(b, 0), scale=self.scale_s1)
            P.con("touchdown mass", mass("landing", -1) - self.s1_end, 0, np.inf, scale=self.scale_s1)
            rf, vf, bf = pos("landing", -1), vel("landing", -1), axis("landing", -1)
            u = M.up(fr, rf)
            if self.pad is not None:
                P.con("landing site", rf - self.pad, scale=LANDING_R)
            else:
                P.con("landing altitude", d["landing"]["o"]["h"][-1], scale=LANDING_R)
            P.con("touchdown velocity", vf + c.recovery.touchdown_speed_m_s * u, scale=LANDING_V)
            P.con("touchdown tilt", ca.dot(bf, u), np.cos(np.radians(c.recovery.max_landing_tilt_deg)), np.inf)
        self._pay = pay if "rise" in d else None
        return P

    def _run(self, label, guess, names, payload0, warm=False, **kw):
        n, t = self.c.numerics, time.time()
        P = self.build(guess, names, payload0, **kw)
        try:
            sol, st = P.solve(n.ipopt_tol, n.ipopt_max_iter, mu0=1e-4 if warm else 1e-1)
        except SolveError as e:
            raise SolveError(f"[{self.mode}: {label}] {e}") from None
        pay = float(P.val(self._pay).item()) if self._pay is not None else None
        # multiplier -> payload gain in kg for relaxing the limit by 1 % (q-alpha is constrained squared)
        sq = {x.id: 2 if x.quantity == "q_alpha_Pa_deg" else 1 for x in self.c.path_constraints.limits}
        if pay is not None:
            st["payload_per_percent_kg"] = {i: v * sq[i] * self.scale_payload / 100 for i, v in P.price.items()}
        st["seconds"] = round(time.time() - t, 1)
        self.log(f"  {label:<22} {st['iterations']:4d} iterations  {st['seconds']:6.1f} s"
                 + (f"  payload {pay:8.1f} kg" if pay is not None else ""))
        return sol, pay, st

    def errors(self, sol):
        return {n: verify.interval_errors(self.np_rhs(n), d) for n, d in sol.items()}

    def interval_peaks(self, sol):
        """Peaks along the re-integrated trajectory: {phase: {path quantity: array over the intervals}}."""
        return {n: verify.interval_peaks(self.fr, self.np_rhs(n), self.phase(n).heat_k, d) for n, d in sol.items()}

    def _limit_excess(self, peaks):
        """Relative excess over the path and angle of attack limits in every interval: {phase: array}, 0 where all hold."""
        excess = {n: np.zeros(len(mesh)) for n, mesh in self.mesh.items()}
        for n, peak in peaks.items():
            alpha_max_deg = self.phase(n).alpha_max_deg
            if alpha_max_deg is not None:
                excess[n] = np.maximum(excess[n], peak["alpha_deg"] / alpha_max_deg - 1)
        for x in self.c.path_constraints.limits:
            for n in set(x.phases) & set(peaks):
                excess[n] = np.maximum(excess[n], peaks[n][x.quantity] / x.value - 1)
        return excess

    def _check_aero_tables(self, phase_peaks):
        """The solver holds the last value of a table beyond its end, so a solution that gets there is not valid."""
        for name, peak in phase_peaks.items():
            _, _, aero, _ = self._model(name)
            if peak["mach"] > aero.mach[-1]:
                raise SolveError(f"[{self.mode}] phase '{name}' reaches Mach {peak['mach']:.1f}, but its aerodynamic table "
                                 f"ends at Mach {aero.mach[-1]:g}")

    def _refine(self, err, tol, excess, excess_tol):
        """Split every interval whose local error or excess over a path limit is above its tolerance.

        The number of parts follows from how the two shrink with the interval length: 5th order for the local error,
        2nd order for a peak between two points. Next to a jump in throttle the peak shrinks more slowly or not at all;
        the run then fails after the last refinement.
        """
        for n, e in err.items():
            parts = np.where(e > tol, np.clip(np.ceil((e / (0.3 * tol)) ** 0.2), 2, 4), 1)
            over = np.maximum(excess[n], 0) / (0.3 * excess_tol)
            for_limits = np.where(excess[n] > excess_tol, np.clip(np.ceil(over ** 0.5), 2, 4), 1)
            parts = np.maximum(parts, for_limits).astype(int)
            self.mesh[n] = np.concatenate([np.full(p, w / p) for w, p in zip(self.mesh[n], parts, strict=True)])

    def solve(self, warm=None):
        """warm: Result of a neighbouring case with the same recovery mode."""
        c, names = self.c, self.phase_names
        self.log(f"{c.name} [{self.mode}]")
        if warm is not None:
            if warm.cfg.recovery.mode != self.mode:
                raise ValueError("warm start needs the same recovery mode")
            guess, pay = warm.phases, warm.payload_kg
            self.mesh = {n: np.diff(d.s[::2]) for n, d in guess.items()}
        else:
            pay = c.numerics.guess_payload_kg
            G = Guess(c, self.fr, self.np_rhs)
            stack2 = self.s2_wet + pay
            sep = self.s1_end + (c.numerics.guess_return_propellant_kg if self.back else 0)
            guess, ymeco, b0 = G.ascent(self.s1_dry + c.stage1.propellant_kg + stack2, sep + stack2, stack2)
            guess, pay, _ = self._run("ascent only", guess, ASCENT, pay, fixed_meco=sep)
            if self.back:
                a = guess["ascent"]
                y, b = np.r_[a.r[:, -1], a.v[:, -1], sep], a.b[:, -1]
                g2 = G.back(y, b, self.pad, self.s1_end)
                g2, _, _ = self._run("return only", g2, self.back, None, fixed_sep=(y, b))
                guess = guess | g2
        sol, pay, st = self._run("joint", guess, names, pay)
        tol, excess_tol = c.numerics.mesh_tol_m, c.numerics.limit_tol_percent / 100
        for i in range(c.numerics.max_refinements + 1):
            err = self.errors(sol)
            worst = max(e.max() for e in err.values())
            peaks = self.interval_peaks(sol)
            excess = self._limit_excess(peaks)
            worst_excess = max(e.max() for e in excess.values())
            if worst <= tol and worst_excess <= excess_tol:
                break
            if i == c.numerics.max_refinements:
                raise SolveError(
                    f"[{self.mode}] after {i} refinements: mesh error {worst:.1f} m (allowed: {tol:g} m), path limits "
                    f"exceeded by up to {100 * worst_excess:.2f} % (allowed: {100 * excess_tol:g} %)")
            self._refine(err, tol, excess, excess_tol)
            sol, pay, st = self._run(f"refined mesh {i + 1}", sol, names, pay, warm=True)
        st["mesh_error_m"] = float(worst)
        st["limit_excess_percent"] = float(100 * worst_excess)
        self.log(f"  mesh error {worst:.2f} m, path limits exceeded by up to {100 * worst_excess:.2f} %")
        phase_peaks = {n: {quantity: float(p.max()) for quantity, p in peaks[n].items()} for n in peaks}
        self._check_aero_tables(phase_peaks)
        return Result(c, sol, pay, st, self, phase_peaks, provenance.collect())
