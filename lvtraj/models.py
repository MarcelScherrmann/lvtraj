"""Environment and vehicle physics.

`Physics(ca)` gives the CasADi SX version used by the NLP. verify.py holds a separately written numpy version.
Frame: Earth-fixed (rotating) axes, origin at the launch pad, oriented East-North-Up at the pad.
"""
import numpy as np
import casadi as ca
from scipy.interpolate import CubicSpline, PchipInterpolator

G0 = 9.80665
MU = 3.986004418e14
RE = 6378137.0
F = 1 / 298.257223563
E2 = F * (2 - F)
J2 = 1.08262982e-3
OMEGA = 7.292115e-5
SUTTON_GRAVES = 1.7415e-4
R_AIR, GAMMA = 287.05287, 1.4

# ---------- US Standard Atmosphere 1976 ----------
_HB = np.array([0, 11, 20, 32, 47, 51, 71, 84.852]) * 1e3
_LB = np.array([-6.5, 0, 1, 2.8, 0, -2.8, -2.0]) * 1e-3
_TB, _PB = [288.15], [101325.0]
for _i in range(7):
    _dh = _HB[_i + 1] - _HB[_i]
    _t = _TB[-1] + _LB[_i] * _dh
    _PB.append(_PB[-1] * (np.exp(-G0 * _dh / (R_AIR * _TB[-1])) if _LB[_i] == 0
                          else (_TB[-1] / _t) ** (G0 / (R_AIR * _LB[_i]))))
    _TB.append(_t)
# Geometric altitude [km] and density [kg/m3] above 86 km: U.S. Standard Atmosphere 1976, NASA TM-X-74335, Table I,
# pages 68-71. Spacing is chosen so that the spline (NLP) and the log-linear interpolation (us76) agree within 0.5 %
# up to 478 km. The four rows from 500 km are far apart; the two differ by up to 14 % between them.
_HI, _RHI = np.array([
    (88, 4.875e-6), (90, 3.416e-6), (92, 2.393e-6), (94, 1.670e-6), (96, 1.162e-6), (98, 8.071e-7),
    (100, 5.604e-7), (102, 3.935e-7), (104, 2.769e-7), (106, 1.954e-7), (108, 1.381e-7), (110, 9.708e-8),
    (112, 6.838e-8), (114, 4.975e-8), (116, 3.720e-8), (118, 2.847e-8), (120, 2.222e-8), (122, 1.767e-8),
    (124, 1.428e-8), (126, 1.171e-8), (128, 9.717e-9), (130, 8.152e-9), (132, 6.904e-9), (134, 5.897e-9),
    (136, 5.074e-9), (138, 4.396e-9), (140, 3.831e-9),
    (145, 2.781e-9), (150, 2.076e-9), (155, 1.585e-9), (160, 1.233e-9), (165, 9.750e-10), (170, 7.815e-10),
    (175, 6.339e-10), (180, 5.194e-10), (190, 3.581e-10), (200, 2.541e-10), (210, 1.846e-10), (220, 1.367e-10),
    (230, 1.029e-10), (240, 7.858e-11), (250, 6.073e-11), (260, 4.742e-11), (280, 2.971e-11), (300, 1.916e-11),
    (320, 1.264e-11), (340, 8.503e-12), (360, 5.805e-12), (380, 4.013e-12), (400, 2.803e-12), (420, 1.975e-12),
    (440, 1.402e-12), (460, 1.002e-12), (478, 7.447e-13), (500, 5.215e-13), (600, 1.137e-13), (800, 1.136e-14),
    (1000, 3.561e-15)]).T
H_MIN, H_MAX = -2e3, 1000e3


def us76(h):
    """Exact US76 below 86 km, log-interpolated tables above. Returns rho, p, speed of sound."""
    h = min(max(h, H_MIN), H_MAX)
    if h <= 86e3:
        z = 6356766.0 * h / (6356766.0 + h)
        i = max(0, min(6, int(np.searchsorted(_HB, z, side="right") - 1)))
        dz = z - _HB[i]
        T = _TB[i] + _LB[i] * dz
        p = _PB[i] * (np.exp(-G0 * dz / (R_AIR * _TB[i])) if _LB[i] == 0 else (_TB[i] / T) ** (G0 / (R_AIR * _LB[i])))
        return p / (R_AIR * T), p, np.sqrt(GAMMA * R_AIR * T)
    r86, p86, a86 = us76(86e3)
    rho = np.exp(np.interp(h / 1e3, np.r_[86, _HI], np.log(np.r_[r86, _RHI])))
    return rho, p86 * rho / r86, a86


_HK = np.r_[np.arange(-2, 87, 1.0), _HI]                      # knots, km
_ATM = np.array([us76(h * 1e3) for h in _HK])


class SXSpline:
    """Piecewise cubic usable inside CasADi SX graphs; the argument is clamped to the table range."""

    def __init__(self, poly):
        self.x, self.c = np.asarray(poly.x), np.asarray(poly.c)

    def __call__(self, x):
        x = ca.fmin(ca.fmax(x, self.x[0]), self.x[-1])
        steps = [x >= k for k in self.x[1:-1]]

        def pick(v):
            out = v[0]
            for s, d in zip(steps, np.diff(v), strict=True):
                if d != 0:
                    out = out + s * d
            return out
        dx = x - pick(self.x[:-1])
        c = [pick(row) for row in self.c]
        return ((c[0] * dx + c[1]) * dx + c[2]) * dx + c[3]


ln_rho = SXSpline(CubicSpline(_HK, np.log(_ATM[:, 0])))
ln_p = SXSpline(CubicSpline(_HK, np.log(_ATM[:, 1])))
sound = SXSpline(PchipInterpolator(_HK, _ATM[:, 2]))


# ---------- geometry ----------
def geodetic_to_ecef(lat_deg, lon_deg, h):
    la, lo = np.radians([lat_deg, lon_deg])
    n = RE / np.sqrt(1 - E2 * np.sin(la) ** 2)
    return np.array([(n + h) * np.cos(la) * np.cos(lo), (n + h) * np.cos(la) * np.sin(lo),
                     (n * (1 - E2) + h) * np.sin(la)])


def ecef_to_geodetic(r):
    lon, p = np.arctan2(r[1], r[0]), np.hypot(r[0], r[1])
    la = np.arctan2(r[2], p * (1 - E2))
    for _ in range(10):
        n = RE / np.sqrt(1 - E2 * np.sin(la) ** 2)
        la = np.arctan2(r[2] + E2 * n * np.sin(la), p)
    n = RE / np.sqrt(1 - E2 * np.sin(la) ** 2)
    h = p * np.cos(la) + r[2] * np.sin(la) - n * (1 - E2 * np.sin(la) ** 2)
    return np.degrees(la), np.degrees(lon), h


class Frame:
    def __init__(self, site):
        la, lo = np.radians([site.latitude_deg, site.longitude_deg])
        self.C = np.array([[-np.sin(lo), -np.sin(la) * np.cos(lo), np.cos(la) * np.cos(lo)],
                           [np.cos(lo), -np.sin(la) * np.sin(lo), np.cos(la) * np.sin(lo)],
                           [0, np.cos(la), np.sin(la)]])        # ENU -> ECEF
        self.ecef0 = geodetic_to_ecef(site.latitude_deg, site.longitude_deg, site.altitude_m)
        self.R0 = self.C.T @ self.ecef0
        self.k = self.C.T @ np.array([0, 0, 1.0])              # Earth spin axis in ENU
        self.w = OMEGA * self.k

    def to_enu(self, lat, lon, h):
        return self.C.T @ (geodetic_to_ecef(lat, lon, h) - self.ecef0)

    def to_geodetic(self, r):
        return ecef_to_geodetic(self.ecef0 + self.C @ np.asarray(r))


def altitude(frame, r):
    """Height above WGS84 along the geocentric radius; within ~2 m of geodetic height at 200 km, exact at 0."""
    R = r + frame.R0
    rn = ca.sqrt(ca.dot(R, R))
    s2 = (ca.dot(R, frame.k) / rn) ** 2
    return rn - RE * (1 - F) / ca.sqrt((1 - F) ** 2 * (1 - s2) + s2)


def up(frame, r):
    """Ellipsoid normal direction."""
    R = r + frame.R0
    n = R + (E2 / (1 - E2)) * ca.dot(R, frame.k) * frame.k
    return n / ca.sqrt(ca.dot(n, n))


def rhs(frame, engine, n_eng, aero, drag_factor, heat_factor):
    """CasADi Function (r,v,m,b,throttle) -> derivatives and path quantities, all SI.

    `heat_factor` is SUTTON_GRAVES over the square root of the nose radius.
    """
    r, v, m, b, th = ca.SX.sym("r", 3), ca.SX.sym("v", 3), ca.SX.sym("m"), ca.SX.sym("b", 3), ca.SX.sym("th")
    R = r + frame.R0
    rn2 = ca.dot(R, R)
    rn = ca.sqrt(rn2)
    z = ca.dot(R, frame.k)
    j = 1.5 * J2 * RE ** 2 / rn2
    grav = -MU / (rn2 * rn) * (R * (1 + j * (1 - 5 * z ** 2 / rn2)) + 2 * j * z * frame.k)
    w = ca.DM(frame.w)
    fict = -2 * ca.cross(w, v) - ca.cross(w, ca.cross(w, R))
    h = altitude(frame, r)
    hk = h / 1e3
    rho, p, a = ca.exp(ln_rho(hk)), ca.exp(ln_p(hk)), sound(hk)
    V = ca.sqrt(ca.dot(v, v) + 1e-4)
    mach = V / a
    CA = drag_factor * SXSpline(PchipInterpolator(aero.mach, aero.ca))(mach)
    vb = ca.dot(v, b)
    vperp = v - vb * b
    # body-axis model, symmetric in +-b: valid nose-first and engines-first at small total alpha
    Fa = -0.5 * rho * V * aero.ref_area_m2 * (CA * vb * b + aero.cn_alpha_per_rad * vperp)
    thrust = n_eng * (th * engine.thrust_vac_N - p * engine.exit_area_m2) if n_eng else 0
    mdot = n_eng * th * engine.thrust_vac_N / (engine.isp_vac_s * G0)
    acc = grav + fict + (Fa + thrust * b) / m
    q = 0.5 * rho * V ** 2
    qa2 = (0.5 * rho) ** 2 * V ** 2 * (ca.dot(vperp, vperp))    # (q sin alpha)^2
    heat_flux = heat_factor * ca.sqrt(rho) * V ** 3
    return ca.Function("rhs", [r, v, m, b, th],
                       [ca.vertcat(v, acc, -mdot), q, qa2, vb / V, rho, V, thrust / m + ca.dot(Fa, b) / m, h, heat_flux],
                       ["r", "v", "m", "b", "th"], ["dx", "q", "qa2", "cosa", "rho", "V", "ax", "h", "heat_flux"])
