"""The transcription alone, on problems with known optimal solutions. No launcher model is involved."""
import casadi as ca
import numpy as np
import pytest
from scipy.optimize import brentq, fsolve
from lvtraj.ocp import NLP, Phase, PhaseData, SCALE_R, SCALE_V, SolveError

G, G0 = 9.81, 9.80665


def flat_rhs(thrust, exhaust_speed):
    """Constant gravity along -z, no atmosphere, thrust along b. Same interface as models.rhs."""
    r, v, m, b, th = ca.SX.sym("r", 3), ca.SX.sym("v", 3), ca.SX.sym("m"), ca.SX.sym("b", 3), ca.SX.sym("th")
    ax = thrust * th / m
    dx = ca.vertcat(v, ax * b + ca.vertcat(0, 0, -G), -thrust * th / exhaust_speed)
    zero = ca.SX(0)
    return ca.Function("flat", [r, v, m, b, th], [dx, zero, zero, zero, zero, ca.sqrt(ca.dot(v, v) + 1e-4), ax, r[2]],
                       ["r", "v", "m", "b", "th"], ["dx", "q", "qa2", "cosa", "rho", "V", "ax", "h"])


def line(T, r, v, m, b, th, n=21):
    """Straight-line guess between start and end values."""
    s = np.linspace(0, 1, n)
    mix = lambda a: np.outer(a[0], 1 - s) + np.outer(a[1], s)
    return PhaseData(s, T, mix(r), mix(v), mix(np.atleast_2d(m).T)[0], np.tile(np.array(b, float)[:, None], n),
                     np.full(n, float(th)))


def uniform(k):
    return np.full(k, 1 / k)


UP = np.array([0, 0, 1.0])


# ---------- vertical soft landing: coast, then full thrust ----------
H0, V0, M0, F, C = 4000.0, -150.0, 30e3, 700e3, 3000.0


def landing_reference():
    """Free fall for t1, then full thrust until height and speed are zero together. Rocket equation in closed form."""
    flow = F / C

    def burn(t1):
        h1, v1 = H0 + V0 * t1 - G * t1 ** 2 / 2, V0 - G * t1
        tb = brentq(lambda t: v1 - G * t - C * np.log(1 - flow * t / M0), 1e-3, 60)
        x = 1 - flow * tb / M0
        height = h1 + v1 * tb - G * tb ** 2 / 2 + C * M0 / flow * (x * np.log(x) - x + 1)
        return height, tb
    t1 = brentq(lambda t: burn(t)[0], 0.0, 15.0)
    return t1, burn(t1)[1]


def landing_ends(P, first, last):
    P.con("start", ca.vertcat(first["r"][:, 0] - ca.DM([0, 0, H0]) / SCALE_R, first["v"][:, 0] - ca.DM([0, 0, V0]) / SCALE_V,
                              first["m"][0] - M0 / first["p"].mass_scale))
    P.con("stop", ca.vertcat(last["r"][2, -1], last["v"][2, -1]) * 10)
    P.obj -= last["m"][-1]


def test_soft_landing_with_two_phases():
    """Free durations and a linked state must reproduce the switching time and the propellant."""
    t1, tb = landing_reference()
    f = flat_rhs(F, C)
    P = NLP()
    common = dict(rhs=f, mass_scale=1e4, b_fixed=UP)
    a = P.add(Phase("coast", mesh=uniform(3), T=(0.5, 60), throttle=(0, 0), **common),
              line(5, ([0, 0, H0], [0, 0, 2500]), ([0, 0, V0], [0, 0, -200]), (M0, M0), UP, 0), smooth=0)
    b = P.add(Phase("burn", mesh=uniform(12), T=(0.5, 60), throttle=(1, 1), **common),
              line(20, ([0, 0, 2500], [0, 0, 0]), ([0, 0, -200], [0, 0, 0]), (M0, 25e3), UP, 1), smooth=0)
    P.con("link", ca.vertcat(a["r"][:, -1] - b["r"][:, 0], a["v"][:, -1] - b["v"][:, 0], a["m"][-1] - b["m"][0]))
    landing_ends(P, a, b)
    sol, _ = P.solve(1e-9, 300)
    assert sol["coast"].T == pytest.approx(t1, abs=1e-3)
    assert sol["burn"].T == pytest.approx(tb, abs=1e-3)
    assert M0 - sol["burn"].m[-1] == pytest.approx(F / C * tb, abs=0.2)


def test_soft_landing_finds_bang_bang_throttle():
    """With free throttle in a single phase, the optimiser must find the structure by itself."""
    t1, tb = landing_reference()
    P = NLP()
    d = P.add(Phase("fall", flat_rhs(F, C), uniform(60), 1e4, (5, 80), throttle=(0, 1), b_fixed=UP),
              line(25, ([0, 0, H0], [0, 0, 0]), ([0, 0, V0], [0, 0, 0]), (M0, 25e3), UP, 0.5), smooth=0)
    landing_ends(P, d, d)
    sol, _ = P.solve(1e-9, 500)
    x = sol["fall"]
    t = x.s * x.T
    step = 2 * x.T / 60
    assert x.T == pytest.approx(t1 + tb, abs=0.05)
    assert M0 - x.m[-1] == pytest.approx(F / C * tb, rel=2e-3)
    assert x.th[t < t1 - step].max() < 0.01 and x.th[t > t1 + step].min() > 0.99


# ---------- fastest climb to a height with zero vertical speed and given horizontal speed ----------
ACC, HF, UF = 25.0, 60e3, 2000.0


def steering_reference():
    """Linear tangent law tan(angle) = a - b t for constant acceleration; three equations for a, b and T."""
    def end(p, n=4001):
        a, b, T = p
        t = np.linspace(0, T, n)
        tan = a - b * t
        ax, az = ACC / np.sqrt(1 + tan ** 2), ACC * tan / np.sqrt(1 + tan ** 2) - G
        w = np.ones(n)
        w[1:-1:2], w[2:-1:2] = 4, 2
        w *= T / (n - 1) / 3
        return [(w @ ax - UF) / 1e3, (w @ az) / 1e3, (w @ (az * (T - t)) - HF) / 1e4]
    p, _, ok, msg = fsolve(end, [1.5, 0.015, 110.0], full_output=True, xtol=1e-13)
    assert ok == 1, msg
    return p


def climb(k):
    """Horizontal position is free, mass is constant because the exhaust speed is made very large."""
    P = NLP()
    d = P.add(Phase("climb", flat_rhs(ACC * 1e4, 1e15), uniform(k), 1e4, (30, 400), throttle=(1, 1)),
              line(120, ([0, 0, 0], [1e5, 0, HF]), ([0, 0, 0], [UF, 0, 0]), (1e4, 1e4), [0.7, 0, 0.7], 1), smooth=0)
    P.con("start", ca.vertcat(d["r"][:, 0], d["v"][:, 0], d["m"][0] - 1))
    P.con("axis", ca.sumsqr(d["b"][:, 0]) - 1)       # NLP.add leaves this to the phase link
    P.con("end", ca.vertcat(d["r"][2, -1] - HF / SCALE_R, d["v"][0, -1] - UF / SCALE_V, d["v"][2, -1]))
    P.con("plane", ca.vertcat(d["r"][1, -1], d["v"][1, -1]))
    P.obj += d["T"][0]
    return P.solve(1e-10, 300)[0]["climb"]


def test_linear_tangent_steering():
    a, b, T = steering_reference()
    x = climb(30)
    t = x.s * x.T
    assert x.T == pytest.approx(T, abs=1e-4)
    assert x.b[2] / x.b[0] == pytest.approx(a - b * t, abs=1e-5)
    assert x.b[1] == pytest.approx(0, abs=1e-6)


def test_convergence_order():
    """Hermite-Simpson is fourth order for a smooth solution."""
    T = steering_reference()[2]
    error = [abs(climb(k).T - T) for k in (8, 16, 32)]
    order = np.log2(np.array(error[:-1]) / error[1:])
    assert order == pytest.approx(4, abs=0.2)


# ---------- value of an active limit ----------
def test_value_of_active_limit():
    """Vertical climb of fixed duration at an acceleration limit L: final speed is (L G0 - G) T."""
    L, T = 3.0, 50.0
    P = NLP()
    d = P.add(Phase("up", flat_rhs(6 * G0 * 1e4, 1e15), uniform(8), 1e4, (T, T), throttle=(0, 1), b_fixed=UP,
                    limits=(("accel", "axial_accel_g", L),)),
              line(T, ([0, 0, 0], [0, 0, 3e4]), ([0, 0, 0], [0, 0, 900]), (1e4, 1e4), UP, 0.4), smooth=0)
    P.con("start", ca.vertcat(d["r"][:, 0], d["v"][:, 0], d["m"][0] - 1))
    P.obj -= d["v"][2, -1]
    x = P.solve(1e-9, 200)[0]["up"]
    assert x.v[2, -1] == pytest.approx((L * G0 - G) * T, rel=1e-6)
    assert P.price["accel"] * SCALE_V == pytest.approx(L * G0 * T, rel=1e-5)   # d(speed) / d(ln L)


def test_unsolvable_problem_raises():
    """At 40 % thrust the speed cannot reach zero within the 80 s allowed: SolveError, not a poor solution."""
    P = NLP()
    d = P.add(Phase("fall", flat_rhs(0.4 * F, C), uniform(10), 1e4, (5, 80), throttle=(0, 1), b_fixed=UP),
              line(25, ([0, 0, H0], [0, 0, 0]), ([0, 0, V0], [0, 0, 0]), (M0, 25e3), UP, 0.5), smooth=0)
    landing_ends(P, d, d)
    with pytest.raises(SolveError, match="Infeasible_Problem_Detected"):
        P.solve(1e-8, 100)


# ---------- attitude rate ----------
def turn(angle_deg, rate_deg_s, k, t_max=100.0):
    """Shortest time to rotate the axis by an angle at a rate limit, without thrust."""
    P, a = NLP(), np.radians(angle_deg)
    guess = line(20, ([0, 0, 0], [0, 0, -2e3]), ([0, 0, 0], [0, 0, -200]), (1e4, 1e4), UP, 0)
    x = np.linspace(0, a, len(guess.s))
    guess.b = np.array([np.sin(x), 0 * x, np.cos(x)])
    d = P.add(Phase("turn", flat_rhs(1e4, 1e15), uniform(k), 1e4, (1, t_max), rate_max=np.radians(rate_deg_s), h_min=None), guess,
              smooth=0)
    P.con("start", ca.vertcat(d["r"][:, 0], d["v"][:, 0], d["m"][0] - 1, d["b"][:, 0] - ca.DM(UP)))
    P.con("end", d["b"][[0, 1], -1] - ca.DM([np.sin(a), 0]))
    P.obj += d["T"][0]
    return P.solve(1e-9, 300)[0]["turn"]


@pytest.mark.parametrize("k", [1, 2, 8])
def test_attitude_rate_limits_the_angle(k):
    """120 deg at 10 deg/s take 12 s on any mesh. Limiting the chord would allow 11.5 s on a single interval."""
    assert turn(120, 10, k).T == pytest.approx(12, abs=1e-4)


def test_mesh_too_coarse_for_attitude_rate_raises():
    """10 s in two steps at 50 deg/s allow 250 deg per step. Beyond half a turn the limit is no longer exact."""
    P = NLP()
    d = P.add(Phase("turn", flat_rhs(1e4, 1e15), uniform(1), 1e4, (10, 10), rate_max=np.radians(50),
                    h_min=None),
              line(10, ([0, 0, 0], [0, 0, -500]), ([0, 0, 0], [0, 0, -100]), (1e4, 1e4), UP, 0), smooth=1e-3)
    P.con("start", ca.vertcat(d["r"][:, 0], d["v"][:, 0], d["m"][0] - 1, d["b"][:, 0] - ca.DM(UP)))
    with pytest.raises(SolveError, match="mesh too coarse"):
        P.solve(1e-8, 200)
