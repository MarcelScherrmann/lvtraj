import importlib.util
import casadi as ca
import numpy as np
import pytest
import reference as ref
from conftest import CASE, ROOT, solve
from lvtraj import config, models as M, report, verify
from lvtraj.ocp import SolveError
from lvtraj.problem import Mission

quiet = lambda *a: None


def test_atmosphere_reference_values():
    for h, rho, p in ((0, 1.225, 101325), (11019, 0.3639, 22632), (30000, 0.01841, 1197.0), (71802, 6.4211e-5, 3.9564)):
        r, q, _ = M.us76(h)
        assert r == pytest.approx(rho, rel=3e-3) and q == pytest.approx(p, rel=3e-3)
    for h, a in ((0, 340.29), (11019, 295.07)):
        assert M.us76(h)[2] == pytest.approx(a, abs=0.02)


# NASA TM-X-74335, Table I, pages 68-71: rows that are not used as knots in models.py
US76_BETWEEN_KNOTS = {
    87: 5.824e-6, 91: 2.860e-6, 95: 1.393e-6, 99: 6.725e-7, 101: 4.695e-7, 105: 2.325e-7, 109: 1.161e-7, 111: 8.111e-8,
    113: 5.811e-8, 115: 4.289e-8, 117: 3.246e-8, 119: 2.509e-8, 121: 1.977e-8, 125: 1.291e-8, 129: 8.889e-9,
    133: 6.374e-9, 137: 4.719e-9, 142: 3.358e-9, 153: 1.761e-9, 158: 1.361e-9, 163: 1.069e-9, 173: 6.883e-10,
    185: 4.295e-10, 195: 3.006e-10, 205: 2.160e-10, 215: 1.585e-10, 225: 1.184e-10, 245: 6.898e-11, 270: 3.738e-11,
    290: 2.378e-11, 310: 1.552e-11, 330: 1.035e-11, 350: 7.014e-12, 370: 4.820e-12, 390: 3.350e-12, 410: 2.350e-12,
    430: 1.662e-12, 450: 1.184e-12, 470: 8.492e-13}


def nlp_density(h_km):
    x = ca.SX.sym("h", len(h_km))
    f = ca.Function("f", [x], [ca.vertcat(*[ca.exp(M.ln_rho(x[i])) for i in range(len(h_km))])])
    return np.array(f(h_km)).ravel()


def test_atmosphere_between_knots():
    """Both versions against the published table where neither has a knot, and against each other."""
    h, rho = np.array(list(US76_BETWEEN_KNOTS)), np.array(list(US76_BETWEEN_KNOTS.values()))
    assert not set(h) & set(M._HI)
    assert np.array([M.us76(x * 1e3)[0] for x in h]) == pytest.approx(rho, rel=5e-3)
    assert nlp_density(h) == pytest.approx(rho, rel=3e-3)
    fine = np.arange(0, 478, 0.25)
    assert nlp_density(fine) == pytest.approx(np.array([M.us76(x * 1e3)[0] for x in fine]), rel=5e-3)


def test_constants():
    """Both physics versions use these, so comparing the two cannot show an error in them."""
    assert (M.MU, M.RE, M.F, M.OMEGA, M.G0) == (ref.MU, ref.RE, ref.FLAT, ref.OMEGA, ref.G0)
    assert M.J2 == pytest.approx(1.08263e-3, rel=1e-5)
    assert M.SUTTON_GRAVES == ref.SUTTON_GRAVES


def test_geodetic_round_trip():
    assert M.ecef_to_geodetic(M.geodetic_to_ecef(69.1, 15.6, 2e5)) == pytest.approx((69.1, 15.6, 2e5), abs=1e-3)


def random_states(n=40, seed=1):
    """States below 86 km, where both implementations use the same standard atmosphere."""
    rng = np.random.default_rng(seed)
    for _ in range(n):
        b = rng.normal(size=3)
        yield (np.r_[rng.uniform(-2e5, 2e5, 2), rng.uniform(1e3, 7.5e4)], rng.uniform(-1500, 1500, 3),
               b / np.linalg.norm(b), rng.uniform(0.4, 1))


PHASES = ("ascent", "s2_burn2", "flip", "boostback", "entry", "aero", "landing")


@pytest.mark.parametrize("name", PHASES)
def test_two_physics_implementations_agree(name):
    """Compare the sensed acceleration, because gravity would hide errors in the forces."""
    mis = Mission(config.load(CASE), log=quiet)
    f, g = mis.phase(name).rhs, mis.np_rhs(name)
    for r, v, b, th in random_states():
        (a1, a2), (g1, g2) = ((np.array(f(r, v, mass, b, th)[0]).ravel(), g(np.r_[r, v, mass], b, th))
                              for mass in (4e4, 1e30))               # the huge mass leaves gravity and frame terms only
        assert np.linalg.norm(g1[3:6] - g2[3:6]) < 1e-8
        s1, s2 = a1[3:6] - g1[3:6], a2[3:6] - g2[3:6]
        assert np.linalg.norm(s1 - s2) <= 5e-3 * np.linalg.norm(s2) + 1e-6
        assert a1[:3] == pytest.approx(a2[:3]) and a1[6] == pytest.approx(a2[6], rel=1e-9)


@pytest.mark.parametrize("name", ["rise", "ascent", "s2_burn1", "s2_burn2", "flip", "coast", "aero"])
def test_duration_bounds_come_from_the_case_file(name):
    overrides = {f"phase_durations/{name}/min_duration_s": 31, f"phase_durations/{name}/max_duration_s": 37}
    mission = Mission(config.load(CASE, overrides), log=quiet)
    assert mission.phase(name).T == (31, 37)


FIXED_FLIP = {"recovery/mode": "downrange", "phase_durations/flip/min_duration_s": 12,
              "phase_durations/flip/max_duration_s": 12.001}


@pytest.fixture(scope="module")
def downrange_with_fixed_flip():
    return solve(FIXED_FLIP)


@pytest.mark.parametrize("limit, value", [("return_q", 70000), ("return_q_alpha", 300000)])
def test_constraint_price_matches_finite_difference(downrange_with_fixed_flip, limit, value):
    """The reported payload value of a limit must equal the change found by re-solving. q-alpha is constrained squared.

    Flip and coast are both unpowered, so in downrange the split between them is arbitrary. Along that direction the solver
    can stop 1 to 2 kg early, depending on rounding, which is too much here. The large limit tolerance keeps the mesh."""
    base, key = downrange_with_fixed_flip, f"path_constraints/limit[@id='{limit}']"
    same_mesh = FIXED_FLIP | {"numerics/limit_tol_percent": 100}
    higher, lower = (solve(same_mesh | {key: factor * value}, warm=base) for factor in (1.01, 0.99))
    assert all(len(result.phases[name].s) == len(phase.s) for result in (higher, lower)
               for name, phase in base.phases.items())
    difference_kg = (higher.payload_kg - lower.payload_kg) / 2
    assert base.stats["payload_per_percent_kg"][limit] == pytest.approx(difference_kg, rel=0.04)


def test_iip_matches_integration():
    fr = M.Frame(config.load(CASE).launch_site)
    r, v = np.array([5e4, 2e4, 7e4]), np.array([900.0, 500.0, 400.0])
    aero = config.load(CASE).stage1.aero_ascent
    f = verify.make_rhs(fr, None, 0, aero, 0.0)
    aero.cn_alpha_per_rad = 0.0
    f = verify.make_rhs(fr, None, 0, aero, 0.0)
    from scipy.integrate import solve_ivp
    ev = lambda t, y: fr.to_geodetic(y[:3])[2]
    ev.terminal, ev.direction = True, -1
    y = solve_ivp(lambda t, y: f(y, np.array([0, 0, 1.0]), 0), (0, 1000), np.r_[r, v, 1e4], events=ev, rtol=1e-9).y
    a, b = fr.to_geodetic(y[:3, -1])[:2], report.iip(fr, r, v)
    assert np.hypot(a[0] - b[0], a[1] - b[1]) * 111e3 < 1500     # J2 and flattening are neglected in the IIP


@pytest.mark.parametrize("ov", [{"stage1/dry_mass_kg": -1}, {"nope": 1}, {"orbit/inclination_deg": 10},
                                {"path_constraints/limit[@id='return_heat']": 0},
                                {"stage2/aero/mach": "0.1 2 4 10 30"},
                                {"phase_durations/coast/max_duration_s": 5},
                                {"orbit/perigee_km": 1100, "orbit/apogee_km": 1200}])
def test_bad_input_fails(ov):
    with pytest.raises(config.ConfigError):
        config.load(CASE, ov)


def test_infeasible_limit_fails_loudly(rtls):
    ov = {"path_constraints/limit[@id='return_heat']": 500, "numerics/ipopt_max_iter": 150}
    with pytest.raises(SolveError):
        solve(ov, warm=rtls)


def test_injected_errors_still_match_the_code():
    """scripts/inject_errors.py replaces code by exact text. A rewrite must update it, or an error is silently lost."""
    spec = importlib.util.spec_from_file_location("inject_errors", ROOT / "scripts/inject_errors.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    for name, (file, old, new) in script.ERRORS.items():
        assert (ROOT / "lvtraj" / file).read_text().count(old) == 1 and old != new, name
