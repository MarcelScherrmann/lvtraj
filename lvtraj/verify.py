"""Independent numpy physics and re-integration of optimised controls.

The equations are written separately from models.rhs (rotating frame via ECEF, exact piecewise US76,
direct table lookup) so an error in one of the two shows up as a mismatch.
"""
import numpy as np
from scipy.integrate import solve_ivp
from scipy.interpolate import PchipInterpolator
from . import models as M


def make_rhs(frame, engine, n_eng, aero, drag_factor):
    tab = PchipInterpolator(aero.mach, aero.ca)
    C, e0, S, cna = frame.C, frame.ecef0, aero.ref_area_m2, aero.cn_alpha_per_rad

    def f(y, b, th):
        x, vel, m = e0 + C @ y[:3], C @ y[3:6], y[6]
        be = C @ b
        d = np.sqrt(x @ x)
        k = 1.5 * M.J2 * (M.RE / d) ** 2
        s2 = (x[2] / d) ** 2
        g = -M.MU / d ** 3 * x * np.array([1 + k * (1 - 5 * s2), 1 + k * (1 - 5 * s2), 1 + k * (3 - 5 * s2)])
        w = M.OMEGA
        rot = np.array([w * w * x[0] + 2 * w * vel[1], w * w * x[1] - 2 * w * vel[0], 0.0])
        rs = M.RE * (1 - M.F) / np.sqrt((1 - M.F) ** 2 * (1 - s2) + s2)
        rho, p, a = M.us76(d - rs)
        V = np.sqrt(vel @ vel)
        force = np.zeros(3)
        if V > 0:
            cax = drag_factor * float(tab(min(V / a, aero.mach[-1])))
            along = vel @ be
            force = -0.5 * rho * V * S * (cax * along * be + cna * (vel - along * be))
        mdot = 0.0
        if n_eng:
            force = force + n_eng * (th * engine.thrust_vac_N - p * engine.exit_area_m2) * be
            mdot = n_eng * th * engine.thrust_vac_N / (engine.isp_vac_s * M.G0)
        return np.r_[y[3:6], C.T @ (g + rot + force / m), -mdot]
    return f


def control(d, k, x):
    """Quadratic control through node/mid/node of interval k, x in [0,1]."""
    i = 2 * k
    L = np.array([(1 - x) * (1 - 2 * x), 4 * x * (1 - x), x * (2 * x - 1)])
    b = d.b[:, i:i + 3] @ L
    return b / np.sqrt(b @ b), float(d.th[i:i + 3] @ L)


def propagate_interval(f, d, k, y0):
    t0, t1 = d.s[2 * k] * d.T, d.s[2 * k + 2] * d.T

    def g(t, y):
        return f(y, *control(d, k, (t - t0) / (t1 - t0)))
    s = solve_ivp(g, (t0, t1), y0, method="DOP853", rtol=1e-9, atol=1e-6)
    if not s.success:
        raise RuntimeError(f"verification integration failed: {s.message}")
    return s.y[:, -1]


def node(d, k):
    i = 2 * k
    return np.r_[d.r[:, i], d.v[:, i], d.m[i]]


def interval_errors(f, d):
    """Local position-equivalent error [m] of each interval, integrating from the optimiser's own node.

    Velocity error is weighted with 10 s, so 0.1 m/s counts as 1 m."""
    K = (len(d.s) - 1) // 2
    e = np.empty(K)
    for k in range(K):
        dy = propagate_interval(f, d, k, node(d, k)) - node(d, k + 1)
        e[k] = max(np.linalg.norm(dy[:3]), 10 * np.linalg.norm(dy[3:6]))
    return e


def propagate_phase(f, d, y0):
    for k in range((len(d.s) - 1) // 2):
        y0 = propagate_interval(f, d, k, y0)
    return y0
