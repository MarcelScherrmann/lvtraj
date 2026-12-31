"""Laws that both dynamics must obey anywhere, checked at random states and launch sites with a fixed seed.

None of these tests compares the two implementations with each other: an error that is in both would pass such a test.
"""
import numpy as np
import pytest
import reference as ref
from conftest import CASE
from lvtraj import config, models
from lvtraj.problem import Mission

WEIGHTLESS_MASS_KG = 1e30
VEHICLE_MASS_KG = 4e4
SAMPLES = 40
PHASES = ("ascent", "s2_burn2", "flip", "boostback", "entry", "aero", "landing")


def random_site(random):
    return {"launch_site/latitude_deg": random.uniform(-60, 60), "launch_site/longitude_deg": random.uniform(-180, 180),
            "orbit/inclination_deg": 90, "recovery/mode": "expendable"}


def random_direction(random):
    direction = random.normal(size=3)
    return direction / np.linalg.norm(direction)


def dynamics(mission, phase):
    """Both implementations as functions of position, velocity, mass, body axis and throttle."""
    solver, second = mission.phase(phase).rhs, mission.np_rhs(phase)
    return {"solver": lambda *state: np.array(solver(*state)[0]).ravel(),
            "second": lambda position, velocity, mass, axis, throttle:
                second(np.r_[position, velocity, mass], axis, throttle)}


def geopotential(position_m):
    """Source: Vallado, Fundamentals of Astrodynamics, zonal potential up to J2."""
    distance_m = np.linalg.norm(position_m)
    legendre = (3 * (position_m[2] / distance_m) ** 2 - 1) / 2
    return ref.MU / distance_m * (1 - 1.08262982e-3 * (ref.RE / distance_m) ** 2 * legendre)


def gravity(position_m, step_m=10.0):
    """Gradient of the potential by central differences."""
    return np.array([geopotential(position_m + step) - geopotential(position_m - step)
                     for step in step_m * np.eye(3)]) / (2 * step_m)


def inertial_acceleration(position_m, velocity_m_s, acceleration_m_s2, step_s=1.0):
    """Second derivative of a path that is given in the rotating frame, after turning it into the inertial frame."""
    def inertial_position(time_s):
        angle = ref.OMEGA * time_s
        turn = np.array([[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1]])
        return turn @ (position_m + velocity_m_s * time_s + acceleration_m_s2 * time_s ** 2 / 2)
    return (inertial_position(step_s) - 2 * inertial_position(0) + inertial_position(-step_s)) / step_s ** 2


@pytest.mark.parametrize("implementation", ["solver", "second"])
def test_free_motion_is_gravity_seen_from_a_rotating_frame(implementation):
    """Coriolis, centrifugal and J2 terms, without writing any of them down."""
    random = np.random.default_rng(2)
    for _ in range(SAMPLES):
        case = config.load(CASE, random_site(random))
        state_rate = dynamics(Mission(case, log=lambda *_: None), "s2_coast")[implementation]
        position = np.r_[random.uniform(-1e6, 1e6, 2), random.uniform(2e5, 6e5)]
        velocity = random.uniform(-8e3, 8e3, 3)
        rate = state_rate(position, velocity, WEIGHTLESS_MASS_KG, random_direction(random), 0.0)
        to_ecef = ref.pad_axes(case)
        found = inertial_acceleration(ref.to_ecef(case, position), to_ecef @ velocity, to_ecef @ rate[3:6])
        assert found == pytest.approx(gravity(ref.to_ecef(case, position)), abs=2e-5)
        assert rate[:3] == pytest.approx(velocity)


def random_flight(random):
    """Position below 60 km, velocity, body axis and throttle."""
    return (np.r_[random.uniform(-1e5, 1e5, 2), random.uniform(1e3, 6e4)], random.uniform(-1500, 1500, 3),
            random_direction(random), random.uniform(0.4, 1))


@pytest.mark.parametrize("implementation", ["solver", "second"])
@pytest.mark.parametrize("phase", PHASES)
def test_forces(phase, implementation):
    """Thrust acts along the body axis, air never speeds the vehicle up, and it pushes against the sideways motion."""
    random = np.random.default_rng(3)
    case = config.load(CASE)
    state_rate = dynamics(Mission(case, log=lambda *_: None), phase)[implementation]
    engines, installed, _ = ref.propulsion(case, phase)
    engine = installed or case.stage1.engine
    for _ in range(SAMPLES):
        position, velocity, axis, throttle = random_flight(random)
        rate = state_rate(position, velocity, VEHICLE_MASS_KG, axis, throttle)
        free_rate = state_rate(position, velocity, WEIGHTLESS_MASS_KG, axis, throttle)
        height_m = ref.geodetic_height(ref.to_ecef(case, position))
        thrust_n = engines * (throttle * engine.thrust_vac_N - models.us76(height_m)[1] * engine.exit_area_m2)
        air_n = (rate - free_rate)[3:6] * VEHICLE_MASS_KG - thrust_n * axis
        sideways = velocity - (velocity @ axis) * axis
        assert air_n @ velocity < 0
        assert air_n @ sideways < 0
        assert air_n @ np.cross(velocity, axis) == pytest.approx(
            0, abs=1e-6 * np.linalg.norm(air_n) * np.linalg.norm(velocity))
        assert rate[6] == pytest.approx(-engines * throttle * engine.thrust_vac_N / (engine.isp_vac_s * ref.G0))


def test_geodetic_coordinates_everywhere():
    random = np.random.default_rng(4)
    for _ in range(SAMPLES):
        place = random.uniform(-89, 89), random.uniform(-180, 180), random.uniform(-1e3, 1e6)
        assert models.geodetic_to_ecef(*place) == pytest.approx(ref.ecef(*place), abs=1e-3)
        assert models.ecef_to_geodetic(ref.ecef(*place)) == pytest.approx(place, abs=1e-3)
