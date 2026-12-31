"""Independent formulas for checking a solution.

Constants and equations are written out here on purpose. Do not import them from lvtraj: an error in the package must
not reach the value it is checked against. The one exception is `models.us76`, which has its own test.
"""
from types import SimpleNamespace

import numpy as np
from scipy.integrate import solve_ivp
from scipy.interpolate import BarycentricInterpolator, PchipInterpolator
from lvtraj.models import us76

MU = 3.986004418e14              # m3/s2, WGS84
RE = 6378137.0                   # m, WGS84 equatorial radius
FLAT = 1 / 298.257223563         # WGS84 flattening
E2 = FLAT * (2 - FLAT)
OMEGA = 7.292115e-5              # rad/s
G0 = 9.80665                     # m/s2
SUTTON_GRAVES = 1.7415e-4        # Earth, SI units: W/m2
RETURN = ("flip", "boostback", "coast", "entry", "aero", "landing")


def ecef(lat, lon, h):
    a, o = np.radians([lat, lon])
    n = RE / np.sqrt(1 - E2 * np.sin(a) ** 2)
    return np.array([(n + h) * np.cos(a) * np.cos(o), (n + h) * np.cos(a) * np.sin(o), (n * (1 - E2) + h) * np.sin(a)])


def pad_axes(cfg):
    """Columns are the East, North and Up directions of the launch site in ECEF."""
    a, o = np.radians([cfg.launch_site.latitude_deg, cfg.launch_site.longitude_deg])
    east = [-np.sin(o), np.cos(o), 0]
    north = [-np.sin(a) * np.cos(o), -np.sin(a) * np.sin(o), np.cos(a)]
    return np.array([east, north, [np.cos(a) * np.cos(o), np.cos(a) * np.sin(o), np.sin(a)]]).T


def to_ecef(cfg, r):
    s = cfg.launch_site
    return (ecef(s.latitude_deg, s.longitude_deg, s.altitude_m) + (pad_axes(cfg) @ r).T).T


def geodetic_height(x):
    p = np.hypot(x[0], x[1])
    lat = np.arctan2(x[2], p * (1 - E2))
    for _ in range(8):
        n = RE / np.sqrt(1 - E2 * np.sin(lat) ** 2)
        lat = np.arctan2(x[2] + E2 * n * np.sin(lat), p)
    return p * np.cos(lat) + x[2] * np.sin(lat) - RE * np.sqrt(1 - E2 * np.sin(lat) ** 2)


def orbit(cfg, d):
    """Perigee altitude, apogee altitude (m, above the equatorial radius) and inclination (deg) at the phase end."""
    x = to_ecef(cfg, d.r[:, -1])
    v = pad_axes(cfg) @ d.v[:, -1] + np.cross([0, 0, OMEGA], x)
    radius, h = np.linalg.norm(x), np.cross(x, v)
    a = 1 / (2 / radius - v @ v / MU)
    e = np.linalg.norm(np.cross(v, h) / MU - x / radius)
    return a * (1 - e) - RE, a * (1 + e) - RE, np.degrees(np.arccos(h[2] / np.linalg.norm(h)))


def propulsion(cfg, name):
    """Number of running engines, engine, and largest allowed throttle."""
    if name in ("rise", "ascent"):
        return cfg.stage1.engine_count, cfg.stage1.engine, 1.0
    if name in ("s2_burn1", "s2_burn2"):
        return 1, cfg.stage2.engine, 1.0
    if name in ("boostback", "entry", "landing"):
        burn = getattr(cfg.recovery, name)
        return burn.engines, cfg.stage1.engine, burn.throttle_max
    return 0, None, 0.0


def aerodynamics(cfg, name):
    """Aero table and factor on the axial force."""
    if name in ("rise", "ascent"):
        return cfg.stage1.aero_ascent, 1.0
    if name.startswith("s2"):
        return cfg.stage2.aero, 1.0
    burning = name in ("boostback", "entry", "landing")
    return cfg.stage1.aero_descent, getattr(cfg.recovery, name).drag_factor if burning else 1.0


def flow(cfg, d):
    """Density, pressure, speed of sound and airspeed at every column."""
    rho, p, a = np.array([us76(h) for h in geodetic_height(to_ecef(cfg, d.r))]).T
    return rho, p, a, np.linalg.norm(d.v, axis=0)


def path_quantity(cfg, name, d, quantity):
    rho, p, a, speed = flow(cfg, d)
    q = 0.5 * rho * speed ** 2
    cos_alpha = (d.v * d.b).sum(axis=0) / np.maximum(speed, 1e-3)
    if quantity == "dynamic_pressure_Pa":
        return q
    if quantity == "heat_flux_W_m2":
        pc = cfg.path_constraints
        nose = pc.return_nose_radius_m if name in RETURN else pc.ascent_nose_radius_m
        return SUTTON_GRAVES * np.sqrt(rho / nose) * speed ** 3
    if quantity == "q_alpha_Pa_deg":
        return np.degrees(q * np.sqrt(np.maximum(0, 1 - cos_alpha ** 2)))
    if quantity == "axial_accel_g":
        n, engine, _ = propulsion(cfg, name)
        table, factor = aerodynamics(cfg, name)
        thrust = n * (d.th * engine.thrust_vac_N - p * engine.exit_area_m2) if n else 0.0
        ca = factor * PchipInterpolator(table.mach, table.ca)(np.minimum(speed / a, table.mach[-1]))
        return np.abs(thrust - q * table.ref_area_m2 * ca * cos_alpha) / d.m / G0
    raise ValueError(quantity)


def angle_of_attack_deg(d):
    """Angle between body axis and velocity line, for flight in either direction."""
    cos = np.abs((d.v * d.b).sum(axis=0)) / np.linalg.norm(d.v, axis=0)
    return np.degrees(np.arccos(np.minimum(cos, 1)))


def fly_intervals(rhs, d, samples=41):
    """Each interval of a phase, integrated from its first node with the control polynomial, as densely sampled data."""
    for i in range(0, len(d.s) - 2, 2):
        yield fly_interval(rhs, d, i, np.linspace(0, 1, samples))


def fly_interval(rhs, phase, first, fractions):
    """The interval that starts at column `first`, at the given fractions of its length."""
    columns = slice(first, first + 3)
    length = (phase.s[first + 2] - phase.s[first]) * phase.T
    body_axis = BarycentricInterpolator([0, 0.5, 1], phase.b[:, columns], axis=1)
    throttle = BarycentricInterpolator([0, 0.5, 1], phase.th[columns])

    def control(fraction):
        direction = body_axis(fraction)
        return direction / np.linalg.norm(direction, axis=0), throttle(fraction)

    start = np.r_[phase.r[:, first], phase.v[:, first], phase.m[first]]
    flown = solve_ivp(lambda time, state: rhs(state, *control(time / length)), (0, length), start,
                      rtol=1e-8, atol=1e-5, t_eval=fractions * length)
    axes, throttles = control(fractions)
    return SimpleNamespace(s=fractions, T=length, r=flown.y[:3], v=flown.y[3:6], m=flown.y[6], b=axes, th=throttles)


def integrate(d, f):
    """Simpson integral over a phase, exact for the transcription's own node-midpoint-node values."""
    return float((np.diff(d.s[::2]) * d.T / 6 * (f[:-1:2] + 4 * f[1::2] + f[2::2])).sum())
