"""Checks every boundary condition and limit of the solved example case, in all recovery modes, against reference.py."""
import dataclasses
import json
import re
from itertools import pairwise
import casadi as ca
import numpy as np
import pytest
import reference as ref
from conftest import CASE, ROOT, solve
from lxml import etree
from lvtraj import config, report
from lvtraj.ocp import SolveError
from lvtraj.problem import Mission


def stack2(sol):
    s2 = sol.cfg.stage2
    return s2.dry_mass_kg + s2.propellant_kg + s2.fairing_mass_kg + sol.payload_kg


def test_phases_flown(solutions):
    """Other tests skip phases that a mode does not have, so a phase lost by mistake must fail here."""
    stage2 = ["rise", "ascent", "s2_coast", "s2_burn1", "s2_burn2"]
    assert list(solutions("expendable").phases) == stage2
    assert list(solutions("downrange").phases) == stage2 + ["flip", "coast", "entry", "aero", "landing"]
    assert list(solutions("rtls").phases) == stage2 + ["flip", "boostback", "coast", "entry", "aero", "landing"]


def check_orbit(sol):
    o = sol.cfg.orbit
    perigee, apogee, inclination = ref.orbit(sol.cfg, sol.phases["s2_burn2"])
    assert perigee == pytest.approx(o.perigee_km * 1e3, abs=100)
    assert apogee == pytest.approx(o.apogee_km * 1e3, abs=100)
    assert inclination == pytest.approx(o.inclination_deg, abs=1e-3)


def test_insertion_orbit(sol):
    check_orbit(sol)


def test_insertion_elliptic_orbit():
    """The example orbit is circular, which cannot show an ignored apogee."""
    check_orbit(solve({"recovery/mode": "expendable", "orbit/apogee_km": 500}))


def test_liftoff_state(sol):
    s1, d = sol.cfg.stage1, sol.phases["rise"]
    hardware = sol.cfg.recovery.recovery_hardware_kg if "landing" in sol.phases else 0
    assert d.r[:, 0] == pytest.approx([0, 0, 0], abs=0.01) and d.v[:, 0] == pytest.approx([0, 0, 0], abs=1e-4)
    assert d.m[0] == pytest.approx(s1.dry_mass_kg + hardware + s1.propellant_kg + stack2(sol), abs=1)
    assert d.r[2, -1] == pytest.approx(sol.cfg.ascent.vertical_rise_m, abs=0.1)
    assert np.allclose(d.b.T, [0, 0, 1])


def test_stage2_masses(sol):
    s2, p = sol.cfg.stage2, sol.phases
    assert p["s2_coast"].m[0] == pytest.approx(stack2(sol), abs=1)
    assert p["s2_burn1"].m[-1] - p["s2_burn2"].m[0] == pytest.approx(s2.fairing_mass_kg, abs=1)
    assert p["s2_burn2"].m[-1] == pytest.approx(s2.dry_mass_kg + s2.residual_kg + sol.payload_kg, abs=1)


def test_stage1_final_mass(sol):
    """The optimum uses all propellant that is not residual or reserve, so this is an equality."""
    s1, r, p = sol.cfg.stage1, sol.cfg.recovery, sol.phases
    if "landing" in p:
        assert p["flip"].m[0] == pytest.approx(p["ascent"].m[-1] - stack2(sol), abs=1)
        assert p["landing"].m[-1] == pytest.approx(
            s1.dry_mass_kg + r.recovery_hardware_kg + s1.residual_kg + r.landing_reserve_kg, abs=1)
    else:
        assert p["ascent"].m[-1] - stack2(sol) == pytest.approx(s1.dry_mass_kg + s1.residual_kg, abs=1)


def test_propellant_flow_and_throttle(sol):
    for name, d in sol.phases.items():
        n, engine, throttle_max = ref.propulsion(sol.cfg, name)
        used = d.m[0] - d.m[-1]
        if n == 0:
            assert used == pytest.approx(0, abs=0.1), name
            continue
        flow = n * engine.thrust_vac_N / (engine.isp_vac_s * ref.G0)
        assert used == pytest.approx(flow * ref.integrate(d, d.th), abs=1), name
        assert d.th.min() >= engine.throttle_min - 1e-6 and d.th.max() <= throttle_max + 1e-6, name


def test_branches_are_continuous(sol):
    """Mass steps at staging and fairing jettison are checked in the mass tests."""
    p = sol.phases
    steps = {("ascent", "s2_coast"), ("ascent", "flip"), ("s2_burn1", "s2_burn2")}
    stage2 = ["rise", "ascent", "s2_coast", "s2_burn1", "s2_burn2"]
    stage1 = ["ascent"] + [n for n in ref.RETURN if n in p]
    for branch in (stage2, stage1):
        for a, b in pairwise(branch):
            assert np.linalg.norm(p[a].r[:, -1] - p[b].r[:, 0]) < 0.1, (a, b)
            assert np.linalg.norm(p[a].v[:, -1] - p[b].v[:, 0]) < 1e-3, (a, b)
            assert np.linalg.norm(p[a].b[:, -1] - p[b].b[:, 0]) < 1e-5, (a, b)
            assert (a, b) in steps or p[a].m[-1] == pytest.approx(p[b].m[0], abs=0.1), (a, b)


def test_altitude_floor(sol):
    for name, d in sol.phases.items():
        assert ref.geodetic_height(ref.to_ecef(sol.cfg, d.r)).min() > -1, name


def test_attitude_rate(sol):
    for name, d in sol.phases.items():
        if name == "rise":
            continue
        limit = (sol.cfg.recovery if name in ref.RETURN else sol.cfg.ascent).max_attitude_rate_deg_s
        angle = np.degrees(2 * np.arcsin(np.linalg.norm(np.diff(d.b, axis=1), axis=0) / 2))
        assert (angle / (np.diff(d.s) * d.T)).max() <= 1.001 * limit, name
        assert np.linalg.norm(d.b, axis=0) == pytest.approx(1, abs=1e-5), name


def test_angle_of_attack(sol):
    c = sol.cfg
    for name, sign, limit in (("ascent", 1, c.ascent.max_alpha_deg), ("entry", -1, c.recovery.max_alpha_deg),
                              ("aero", -1, c.recovery.max_alpha_deg)):
        if name in sol.phases:
            d = sol.phases[name]
            cos = sign * (d.v * d.b).sum(axis=0) / np.linalg.norm(d.v, axis=0)
            assert np.degrees(np.arccos(np.clip(cos, -1, 1))).max() <= limit + 0.05, name
            flown = ref.fly_intervals(sol.mission.np_rhs(name), d)
            assert max(ref.angle_of_attack_deg(x).max() for x in flown) <= 1.0051 * limit, (name, "between mesh points")


def test_throttle_limits_between_mesh_points(sol):
    for name, phase in sol.phases.items():
        lowest, highest = sol.mission.phase(name).throttle
        for flown in ref.fly_intervals(sol.mission.np_rhs(name), phase):
            assert flown.th.min() >= lowest - 1e-4 and flown.th.max() <= highest + 1e-4, name


def flown_peak(sol, name, quantity):
    """Peak along the trajectory that results from flying the controls through each interval from its first node."""
    return max(ref.path_quantity(sol.cfg, name, flown, quantity).max()
               for flown in ref.fly_intervals(sol.mission.np_rhs(name), sol.phases[name]))


def test_path_limits(sol):
    for x in sol.cfg.path_constraints.limits:
        for name in x.phases:
            if name in sol.phases:
                peak = ref.path_quantity(sol.cfg, name, sol.phases[name], x.quantity).max()
                assert peak <= 1.005 * x.value, (x.id, name)
                assert flown_peak(sol, name, x.quantity) <= 1.0051 * x.value, (x.id, name, "between mesh points")


def test_reported_peaks(sol):
    """report.summary must show every limit, with the largest peak of all its phases and the phase it occurs in."""
    reported = {x["id"]: x for x in report.summary(sol, report.histories(sol))["limits"]}
    expected = {}
    for x in sol.cfg.path_constraints.limits:
        peaks = {n: flown_peak(sol, n, x.quantity) for n in x.phases if n in sol.phases}
        if peaks:
            expected[x.id] = peaks
    assert set(reported) == set(expected)
    for i, peaks in expected.items():
        assert reported[i]["peak"] == pytest.approx(max(peaks.values()), rel=1e-3), i
        assert peaks[reported[i]["peak_phase"]] == pytest.approx(max(peaks.values()), rel=1e-3), i


def test_reported_acceleration(sol):
    """Every column of every phase. Shows a wrong engine or aero table, which both physics versions would share."""
    for name, h in report.histories(sol).items():
        expected = ref.path_quantity(sol.cfg, name, sol.phases[name], "axial_accel_g")
        assert np.abs(h["axial_accel_g"]) == pytest.approx(expected, abs=1e-3), name


@pytest.mark.parametrize("quantity", ["dynamic_pressure_Pa", "heat_flux_W_m2", "q_alpha_Pa_deg"])
def test_reported_loads(sol, quantity):
    for name, h in report.histories(sol).items():
        expected = ref.path_quantity(sol.cfg, name, sol.phases[name], quantity)
        assert h[report.QUANT[quantity]] == pytest.approx(expected, rel=1e-3, abs=1), name


def test_flight_beyond_the_aerodynamic_table_fails():
    """Stage 2 passes Mach 10 below 86 km. The solver would silently keep using the last value of the table."""
    with pytest.raises(SolveError, match="s2_.*reaches Mach 1.*ends at Mach 9"):
        solve({"recovery/mode": "expendable", "stage2/aero/mach": "0 2 4 8 9"})


def test_transfer_orbit_is_not_limited_by_the_aerodynamic_table():
    """At perigee the speed corresponds to Mach 36, beyond the end of the table, but there is no air to speak of."""
    sol = solve({"recovery/mode": "expendable", "orbit/apogee_km": 35786, "numerics/guess_payload_kg": 5000})
    assert sol.peaks["s2_burn2"]["mach"] < 30


def test_limits_of_phases_that_are_not_flown_are_reported(solutions):
    not_applied = {mode: report.summary(sol, report.histories(sol))["limits_not_applied"]
                   for mode, sol in ((mode, solutions(mode)) for mode in ("downrange", "rtls"))}
    assert not_applied["rtls"] == {}
    assert not_applied["downrange"]["return_heat"] == ["boostback"]
    text = report.text(report.summary(solutions("downrange"), report.histories(solutions("downrange"))))
    assert "limit return_heat not applied in boostback: not flown" in text


def test_limit_exceeded_between_points_fails_without_refinement():
    """The mesh error is allowed to be large here, so only the path limits can stop the run."""
    with pytest.raises(SolveError) as error:
        solve({"recovery/mode": "downrange", "numerics/max_refinements": 0, "numerics/mesh_tol_m": 1e9})
    assert "IPOPT" not in str(error.value), "the case does not solve"
    assert "path limits exceeded by up to 1" in str(error.value)


def test_reported_landing_site(rtls):
    r, site = rtls.cfg.recovery, report.summary(rtls, report.histories(rtls))["landing_site"]
    assert site["lat_deg"] == pytest.approx(r.pad_latitude_deg, abs=1e-5)
    assert site["lon_deg"] == pytest.approx(r.pad_longitude_deg, abs=1e-5)


def test_fairing_heat_flux(sol):
    rho, _, _, speed = ref.flow(sol.cfg, sol.phases["s2_burn2"])
    flux, limit = 0.5 * rho * speed ** 3, sol.cfg.ascent.fairing_heat_flux_W_m2
    assert flux.max() <= 1.005 * limit
    reported = report.summary(sol, report.histories(sol))["fairing"]
    assert reported["limit_W_m2"] == limit
    assert reported["flux_at_jettison_W_m2"] == pytest.approx(flux[0], rel=1e-3)
    assert reported["peak_flux_after_W_m2"] == pytest.approx(flux.max(), rel=1e-3)


@pytest.mark.parametrize("mode", ["downrange", "rtls"])
def test_touchdown(solutions, mode):
    sol = solutions(mode)
    c, r, d = sol.cfg, sol.cfg.recovery, sol.phases["landing"]
    x = ref.to_ecef(c, d.r[:, -1])
    if mode == "rtls":
        assert np.linalg.norm(x - ref.ecef(r.pad_latitude_deg, r.pad_longitude_deg, r.pad_altitude_m)) < 1
    else:
        assert ref.geodetic_height(x) == pytest.approx(0, abs=1)
    normal = x / [1, 1, (1 - ref.FLAT) ** 2]
    up = ref.pad_axes(c).T @ (normal / np.linalg.norm(normal))
    assert d.v[:, -1] == pytest.approx(-r.touchdown_speed_m_s * up, abs=0.01)
    assert np.degrees(np.arccos(min(1, d.b[:, -1] @ up))) <= r.max_landing_tilt_deg + 0.05


def test_phase_durations(sol):
    c, p = sol.cfg, sol.phases
    assert p["s2_coast"].T == pytest.approx(c.ascent.separation_coast_s, abs=1e-3)
    if "flip" in p:
        assert p["flip"].T >= c.phase_durations.flip.min_duration_s - 0.01
    for name in ("boostback", "entry", "landing"):
        if name in p:
            burn = getattr(c.recovery, name)
            assert burn.min_duration_s - 0.01 <= p[name].T <= burn.max_duration_s + 0.01, name


def test_open_loop_flight(sol):
    e = report.open_loop(sol)
    assert e["insertion_velocity_error_m_s"] < 0.5
    assert e.get("touchdown_position_error_m", 0) < 200


def test_payload_matches_baseline(sol):
    """An intended change needs a new baseline, which needs the owner's approval (docs/validation.md)."""
    baseline = json.loads((ROOT / "docs/baseline.json").read_text())["cases"]["example"]["modes"]
    assert sol.payload_kg == pytest.approx(baseline[sol.cfg.recovery.mode]["payload_kg"], abs=5)


def similar_vehicle(k):
    """Overrides that multiply every mass, thrust and area of the example by k. All accelerations stay the same."""
    out = {}
    for el in etree.parse(str(CASE)).getroot().iter():
        if isinstance(el.tag, str) and re.search(r"(_kg|_N|_area_m2)$", el.tag):
            out["/".join(x.tag for x in reversed([el, *el.iterancestors()][:-1]))] = float(el.text) * k
    assert len(out) == 18                                # a new mass, thrust or area must be covered too
    return out


def scaled_problems(sol, cfg, k):
    """All numbers of the ascent, return and joint NLP near the solution, with masses times k.

    The point is moved away from the solution: there, equality constraints are zero whatever their scale is."""
    guess = {n: dataclasses.replace(d, m=d.m * k) for n, d in sol.phases.items()}
    ascent = [n for n in guess if n not in ref.RETURN]
    back = [n for n in guess if n in ref.RETURN]
    a = guess["ascent"]
    builds = [(ascent, dict(fixed_meco=5e4 * k)), (list(guess), {})]
    if back:
        builds.append((back, dict(fixed_sep=(np.r_[a.r[:, -1], a.v[:, -1]], a.b[:, -1]))))
    for names, kw in builds:
        mission = Mission(cfg, log=lambda *a: None)
        mission.mesh = {n: np.diff(d.s[::2]) for n, d in guess.items()}
        nlp = mission.build(guess, names, sol.payload_kg * k, **kw)
        x, x0 = ca.vertcat(*nlp.w), np.concatenate(nlp.w0)
        x0 = x0 * (1 + 0.01 * np.sin(np.arange(len(x0))))
        g, f = ca.Function("nlp", [x], [ca.vertcat(*nlp.g), nlp.obj])(x0)
        yield from (x0, np.array(g).ravel(), *map(np.concatenate, (nlp.lbg, nlp.ubg, nlp.lbw, nlp.ubw)), float(f))


def test_scaling_follows_the_vehicle(sol):
    """The scaled problem of a similar vehicle must be numerically identical, so the solver behaves the same for any
    vehicle size. A fixed scale anywhere breaks this."""
    k = 0.01
    small = config.load(CASE, similar_vehicle(k) | {"recovery/mode": sol.cfg.recovery.mode})
    for a, b in zip(scaled_problems(sol, sol.cfg, 1), scaled_problems(sol, small, k), strict=True):
        assert a == pytest.approx(b, rel=1e-9, abs=1e-9)


def test_similar_small_vehicle_solves_to_the_same_payload(rtls):
    """End to end, including the starting guess: payload is exactly proportional to vehicle size."""
    k = 0.01
    assert solve(similar_vehicle(k)).payload_kg == pytest.approx(k * rtls.payload_kg, rel=1e-5)
