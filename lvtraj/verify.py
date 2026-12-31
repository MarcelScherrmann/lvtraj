"""Independent numpy physics and re-integration of optimised controls.

The equations are written separately from models.rhs (rotating frame via ECEF, exact piecewise US76,
direct table lookup) so an error in one of the two shows up as a mismatch.
"""
import numpy as np
from scipy.integrate import solve_ivp
from scipy.interpolate import PchipInterpolator
from . import models as M

SPEED_OF_SOUND_KNOWN_UP_TO_M = 86e3
PEAK_SAMPLES = np.linspace(0, 1, 21)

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


def _fly_interval(f, d, k, y0):
    t0, t1 = d.s[2 * k] * d.T, d.s[2 * k + 2] * d.T

    def g(t, y):
        return f(y, *control(d, k, (t - t0) / (t1 - t0)))
    s = solve_ivp(g, (t0, t1), y0, method="DOP853", rtol=1e-9, atol=1e-6, dense_output=True)
    if not s.success:
        raise RuntimeError(f"verification integration failed: {s.message}")
    return s


def propagate_interval(f, d, k, y0):
    return _fly_interval(f, d, k, y0).y[:, -1]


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


def path_quantities(frame, f, heat_k, y, b, th):
    """Quantities that are limited along the path, at one state: those of the XML by their name there, `alpha_deg` and `mach`.

    Acceleration is signed. `mach` is 0 above 86 km, where the standard atmosphere gives no speed of sound. The angle of attack is that between body axis and velocity line, for either flight direction.
    Sensed acceleration is the total minus that of the same state with a massive vehicle (gravity and frame terms only).
    """
    r, v = y[:3], y[3:6]
    height_m = frame.to_geodetic(r)[2]
    rho, _, speed_of_sound = M.us76(height_m)
    speed = np.linalg.norm(v)
    sensed = f(y, b, th)[3:6] - f(np.r_[r, v, 1e30], b, th)[3:6]
    q = 0.5 * rho * speed ** 2
    across, along = (np.linalg.norm(np.cross(v, b)), abs(v @ b)) if speed > 0.5 else (0.0, 1.0)
    sin_alpha = across / speed if speed > 0.5 else 0.0
    return {"dynamic_pressure_Pa": q, "heat_flux_W_m2": heat_k * np.sqrt(rho) * speed ** 3,
            "axial_accel_g": sensed @ b / M.G0, "alpha_deg": np.degrees(np.arctan2(across, along)),
            "mach": speed / speed_of_sound if height_m <= SPEED_OF_SOUND_KNOWN_UP_TO_M else 0.0, "q_alpha_Pa_deg": np.degrees(q * sin_alpha)}


def interval_peaks(frame, f, heat_k, d):
    """Largest magnitude of each path quantity in each interval of a phase: {quantity: array over the intervals}.

    Evaluated along the re-integrated trajectory, so peaks between the points of the optimiser are included.
    """
    peaks = []
    for k in range((len(d.s) - 1) // 2):
        flown = _fly_interval(f, d, k, node(d, k))
        samples = [path_quantities(frame, f, heat_k, flown.sol(t), *control(d, k, x))
                   for x, t in zip(PEAK_SAMPLES, flown.t[0] + PEAK_SAMPLES * (flown.t[-1] - flown.t[0]), strict=True)]
        peaks.append({quantity: max(abs(sample[quantity]) for sample in samples) for quantity in samples[0]})
    return {quantity: np.array([peak[quantity] for peak in peaks]) for quantity in peaks[0]}


def propagate_phase(f, d, y0):
    for k in range((len(d.s) - 1) // 2):
        y0 = propagate_interval(f, d, k, y0)
    return y0
