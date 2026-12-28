import sys
from pathlib import Path
import casadi as ca
import numpy as np
import pytest
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from lvtraj import config, models as M, report, verify          # noqa: E402
from lvtraj.ocp import SolveError                               # noqa: E402
from lvtraj.problem import Mission                              # noqa: E402

CASE = ROOT / "configs/generic_rtls.xml"
quiet = lambda *a: None


def solve(**ov):
    return Mission(config.load(CASE, ov.get("ov", {})), log=quiet).solve(warm=ov.get("warm"))


@pytest.fixture(scope="module")
def rtls():
    return solve()


def test_atmosphere_reference_values():
    for h, rho, p in ((0, 1.225, 101325), (11019, 0.3639, 22632), (30000, 0.01841, 1197.0), (71802, 6.4211e-5, 3.9564)):
        r, q, _ = M.us76(h)
        assert r == pytest.approx(rho, rel=3e-3) and q == pytest.approx(p, rel=3e-3)


def test_geodetic_round_trip():
    assert M.ecef_to_geodetic(M.geodetic_to_ecef(69.1, 15.6, 2e5)) == pytest.approx((69.1, 15.6, 2e5), abs=1e-3)


def test_two_physics_implementations_agree():
    mis = Mission(config.load(CASE), log=quiet)
    rng = np.random.default_rng(1)
    for name in ("ascent", "boostback", "aero", "landing", "s2_burn2"):
        f, g = mis.phase(name).rhs, mis.np_rhs(name)
        for _ in range(20):
            r = np.r_[rng.uniform(-2e5, 2e5, 2), rng.uniform(1e3, 1.2e5)]
            v, b = rng.uniform(-1500, 1500, 3), rng.normal(size=3)
            b /= np.linalg.norm(b)
            a = np.array(f(r, v, 4e4, b, 0.7)[0]).ravel()
            assert a == pytest.approx(g(np.r_[r, v, 4e4], b, 0.7), rel=2e-2, abs=1e-2)


def test_rtls_solution(rtls):
    H = report.histories(rtls)
    s = report.summary(rtls, H)
    assert 9000 < s["payload_kg"] < 13000
    for x in s["limits"]:
        assert x["peak"] <= 1.005 * x["limit"], x["id"]
    assert H["landing"]["lon_deg"][-1] == pytest.approx(-80.62, abs=1e-5)
    assert s["open_loop_check"]["touchdown_position_error_m"] < 200
    assert s["open_loop_check"]["insertion_velocity_error_m_s"] < 0.5


def test_mass_budget(rtls):
    c, p = rtls.cfg, rtls.phases
    burned = sum(d.m[0] - d.m[-1] for n, d in p.items() if not n.startswith("s2"))
    left = p["landing"].m[-1] - c.stage1.dry_mass_kg - c.recovery.recovery_hardware_kg
    assert burned + left == pytest.approx(c.stage1.propellant_kg, abs=1)
    assert left >= c.stage1.residual_kg + c.recovery.landing_reserve_kg - 1


def test_constraint_price_matches_finite_difference():
    """The reported payload value of a limit must equal the change found by re-solving."""
    base = solve(ov={"recovery/mode": "downrange"})
    key = "path_constraints/limit[@id='return_q']"
    up = solve(ov={"recovery/mode": "downrange", key: 70700}, warm=base)
    dn = solve(ov={"recovery/mode": "downrange", key: 69300}, warm=base)
    fd = (up.payload_kg - dn.payload_kg) / 2
    assert base.stats["payload_per_percent_kg"]["return_q"] == pytest.approx(fd, rel=0.1)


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
                                {"path_constraints/limit[@id='return_heat']": 0}])
def test_bad_input_fails(ov):
    with pytest.raises(config.ConfigError):
        config.load(CASE, ov)


def test_infeasible_limit_fails_loudly(rtls):
    ov = {"path_constraints/limit[@id='return_heat']": 500, "numerics/ipopt_max_iter": 150}
    with pytest.raises(SolveError):
        solve(ov=ov, warm=rtls)
