"""Simulation-based initial guess: gravity turn, linear-pitch upper stage, ballistic return with timed burns."""
import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq, least_squares
from . import models as M
from .case import Case
from .ocp import PhaseData


class GuessError(RuntimeError):
    pass


unit = lambda a: a / np.linalg.norm(a)


def slerp(a, b, x, over):
    """Rotate a to b; `over` picks the plane when they are nearly opposite."""
    ang = np.arccos(np.clip(a @ b, -1, 1))
    t = b - (a @ b) * a
    t = unit(t if np.linalg.norm(t) > 0.2 else over - (a @ over) * a)
    return np.cos(x * ang) * a + np.sin(x * ang) * t


def fly(f, y0, T, policy, event=None, n=161):
    ev = None
    if event:
        ev = lambda t, y: event(t, y)
        ev.terminal, ev.direction = True, getattr(event, "direction", 0)  # type: ignore[attr-defined]  # (solve_ivp reads them)
    s = solve_ivp(lambda t, y: f(y, *policy(t, y)), (0, T), y0, rtol=1e-6, atol=1e-3, dense_output=True,
                  events=ev, max_step=max(T / 20, 1.0))
    if not s.success:
        raise GuessError(s.message)
    hit = bool(event and len(s.t_events[0]))
    Te = s.t[-1]
    t = np.linspace(0, Te, n)
    y = s.sol(t)
    u = [policy(a, b) for a, b in zip(t, y.T, strict=True)]
    return PhaseData(t / Te, Te, y[:3], y[3:6], y[6], np.array([a for a, _ in u]).T,
                     np.array([a for _, a in u], float)), y[:, -1], hit


class Guess:
    def __init__(self, cfg: Case, frame, rhs_for):
        self.c, self.fr, self.rhs_for = cfg, frame, rhs_for

    def up(self, r):
        return unit(self.fr.R0 + r)

    def h(self, r):
        return self.fr.to_geodetic(r)[2]

    def ascent(self, liftoff_mass, meco_mass, stack2):
        c, fr = self.c, self.fr
        f = self.rhs_for("ascent")
        z = np.array([0, 0, 1.0])
        lift = lambda t, y: y[2] - c.ascent.vertical_rise_m
        rise, y, hit = fly(f, np.r_[np.zeros(6), liftoff_mass], 60, lambda t, y: (z, 1.0), lift)
        if not hit:
            raise GuessError("vehicle does not clear the vertical rise: check lift-off thrust-to-weight")
        # inertial launch azimuth corrected for Earth rotation
        o, la = c.orbit, np.radians(c.launch_site.latitude_deg)
        az = np.arcsin(np.clip(np.cos(np.radians(o.inclination_deg)) / np.cos(la), -1, 1))
        ve = 7800 * np.sin(az) - M.OMEGA * M.RE * np.cos(la)
        d = unit(np.array([ve, 7800 * np.cos(az), 0]))
        e1 = c.stage1.engine
        tb = (liftoff_mass - meco_mass - (liftoff_mass - y[6])) / (
            c.stage1.engine_count * e1.thrust_vac_N / (e1.isp_vac_s * M.G0))

        def turn(kick):
            k = np.radians(kick)

            def pol(t, y):
                return (np.cos(k) * z + np.sin(k) * d, 1.0) if t < 6 else (unit(y[3:6]), 1.0)
            return fly(f, y, tb, pol)

        def fpa_err(kick):
            ye = turn(kick)[1]
            return np.degrees(np.arcsin(unit(ye[3:6]) @ self.up(ye[:3]))) - c.numerics.guess_meco_fpa_deg
        grid = np.array([0.3, 0.6, 1, 1.5, 2.2, 3, 4, 6, 9, 13])
        val = [fpa_err(g) for g in grid]
        idx = [i for i in range(len(grid) - 1) if val[i] * val[i + 1] < 0]
        if not idx:
            raise GuessError(f"no pitch-over kick reaches guess_meco_fpa_deg; errors were {np.round(val, 1)}")
        asc, ymeco, _ = turn(brentq(fpa_err, grid[idx[0]], grid[idx[0] + 1], xtol=1e-3))
        out = {"rise": rise, "ascent": asc}

        y2 = np.r_[ymeco[:6], stack2]
        b0 = asc.b[:, -1]
        sep, y2, _ = fly(self.rhs_for("s2_coast"), y2, c.ascent.separation_coast_s, lambda t, y: (b0, 0.0))
        out["s2_coast"] = sep
        rp, ra = M.RE + o.perigee_km * 1e3, M.RE + o.apogee_km * 1e3
        vp = np.sqrt(M.MU * (2 / rp - 2 / (rp + ra)))
        f2 = self.rhs_for("s2_burn1")
        inertial = lambda y: y[3:6] + np.cross(fr.w, fr.R0 + y[:3])
        reach = lambda t, y: np.linalg.norm(inertial(y)) - vp

        def burn(th):
            def pol(t, y):
                a = np.radians(th[0] + (th[1] - th[0]) * t / 400)
                u = self.up(y[:3])
                hor = unit(y[3:6] - (y[3:6] @ u) * u)
                return np.cos(a) * hor + np.sin(a) * u, 1.0
            return fly(f2, y2, 700, pol, reach)

        def miss(th):
            _, ye, hit = burn(th)
            u = self.up(ye[:3])
            return [(np.linalg.norm(fr.R0 + ye[:3]) - rp) / 1e4, (ye[3:6] @ u) / 50, 0.0 if hit else 10.0]
        sol = least_squares(miss, [20, 0], diff_step=1e-2, x_scale=[10, 10], max_nfev=40)
        b2, ye, hit = burn(sol.x)
        if not hit:
            raise GuessError("upper stage guess never reaches orbital speed: lower guess_payload_kg")
        rho = np.array([M.us76(self.h(r))[0] for r in b2.r.T])
        hot = 0.5 * rho * np.linalg.norm(b2.v, axis=0) ** 3 > c.ascent.fairing_heat_flux_W_m2
        i = int(np.max(np.nonzero(hot)[0], initial=0)) + 1
        i = min(max(i, 5), len(b2.s) - 10)
        cut = lambda sl, a, b: PhaseData((b2.s[sl] - b2.s[a]) / (b2.s[b] - b2.s[a]), b2.T * (b2.s[b] - b2.s[a]),
                                         b2.r[:, sl], b2.v[:, sl], b2.m[sl], b2.b[:, sl], b2.th[sl])
        out["s2_burn1"] = cut(slice(0, i + 1), 0, i)
        out["s2_burn2"] = cut(slice(i, None), i, -1)
        out["s2_burn2"].m = out["s2_burn2"].m - c.stage2.fairing_mass_kg
        return out, ymeco, b0

    def back(self, y, b0, target, m_end):
        """Return from separation state y (stage-1 mass). target None = downrange."""
        c, out = self.c, {}
        R = c.recovery
        u0 = self.up(y[:3])
        rate = 0.6 * np.radians(R.max_attitude_rate_deg_s)
        if target is not None:
            to = target - y[:3]
            b1 = unit(to - (to @ u0) * u0)
        else:
            b1 = -unit(y[3:6])
        Tf = max(self.c.phase_durations.flip.min_duration_s, np.arccos(np.clip(b0 @ b1, -1, 1)) / rate)
        out["flip"], y, _ = fly(self.rhs_for("flip"), y, Tf, lambda t, s: (slerp(b0, b1, t / Tf, u0), 0.0))
        fc = self.rhs_for("coast")
        down = lambda alt: _descending(lambda s: self.h(s[:3]) - alt)
        aft = lambda t, s: (-unit(s[3:6]), 0.0)
        if target is not None:
            fb = self.rhs_for("boostback")

            def short(tb):
                _, ye, _ = fly(fb, y, tb, lambda t, s: (b1, 1.0), n=3)
                _, ye, hit = fly(fc, ye, 1500, aft, down(0.0), n=3)
                if not hit:
                    raise GuessError("ballistic return never reaches the ground")
                return (target - ye[:3]) @ b1
            lo, hi = 1.0, 20.0
            if short(lo) < 0:
                raise GuessError("stage overshoots the pad without boostback")
            while short(hi) > 0:
                lo, hi = hi, hi * 1.4
                if hi > 200:
                    raise GuessError("no boostback duration below 200 s reaches the pad")
            tb = brentq(short, lo, hi, xtol=1e-2)
            out["boostback"], y, _ = fly(fb, y, tb, lambda t, s: (b1, 1.0))
        cst, ye, hit = fly(fc, y, 1500, aft, down(55e3))
        if not hit:
            raise GuessError("return coast never descends through 55 km")
        bend = cst.b[:, -1]
        cst.b = np.array([slerp(b1, bend, min(1, 1.5 * s), u0) for s in cst.s]).T
        out["coast"], y = cst, ye.copy()
        # The guessed return propellant is rarely consistent with the burns flown here. Start entry at the mass that
        # lands near the required touchdown mass; the NLP closes the resulting mass gap between coast and entry.
        e1 = c.stage1.engine
        flow = e1.thrust_vac_N / (e1.isp_vac_s * M.G0)
        y[6] = m_end + flow * (R.entry.engines * c.numerics.guess_entry_burn_s + 15 * R.landing.engines)
        out["entry"], y, _ = fly(self.rhs_for("entry"), y, c.numerics.guess_entry_burn_s,
                                 lambda t, s: (-unit(s[3:6]), 1.0))
        out["aero"], y, hit = fly(self.rhs_for("aero"), y, 600, aft, down(3000.0))
        if not hit:
            raise GuessError("aerodynamic descent never reaches 3 km")
        # Landing: kinematic constant deceleration to rest at the surface. Not a flown trajectory; the NLP makes it one.
        th = 0.5 * (e1.throttle_min + R.landing.throttle_max)
        u = self.up(y[:3])
        T = -2 * self.h(y[:3]) / (y[3:6] @ u)
        t = np.linspace(0, T, 81)
        r = y[:3, None] + y[3:6, None] * (t - t ** 2 / (2 * T))
        v = y[3:6, None] * (1 - t / T) - u[:, None]
        b = -v / np.linalg.norm(v, axis=0)
        out["landing"] = PhaseData(t / T, T, r, v, y[6] - R.landing.engines * flow * th * t, b, np.full(81, th))
        return out


def _event(fun, direction=1):
    f = lambda t, y: fun(y)
    f.direction = direction  # type: ignore[attr-defined]  # (solve_ivp reads it)
    return f


def _descending(fun):
    return _event(fun, -1)
