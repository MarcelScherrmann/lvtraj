"""A launch case. Fields have the names and units of the XML elements; `vehicle.xsd` says which values are valid."""
from dataclasses import dataclass


@dataclass(frozen=True)
class LaunchSite:
    latitude_deg: float
    longitude_deg: float
    altitude_m: float


@dataclass(frozen=True)
class Orbit:
    perigee_km: float
    apogee_km: float
    inclination_deg: float


@dataclass(frozen=True)
class Engine:
    thrust_vac_N: float
    isp_vac_s: float
    exit_area_m2: float
    throttle_min: float


@dataclass(frozen=True)
class AeroTable:
    """Axial force coefficient `ca` over Mach number, and a constant slope of the normal force."""
    ref_area_m2: float
    cn_alpha_per_rad: float
    mach: tuple[float, ...]
    ca: tuple[float, ...]


@dataclass(frozen=True)
class Stage1:
    dry_mass_kg: float
    propellant_kg: float
    residual_kg: float
    engine_count: int
    engine: Engine
    aero_ascent: AeroTable
    aero_descent: AeroTable


@dataclass(frozen=True)
class Stage2:
    dry_mass_kg: float
    propellant_kg: float
    residual_kg: float
    fairing_mass_kg: float
    engine: Engine
    aero: AeroTable


@dataclass(frozen=True)
class Ascent:
    vertical_rise_m: float
    max_alpha_deg: float
    max_attitude_rate_deg_s: float
    separation_coast_s: float
    fairing_heat_flux_W_m2: float


@dataclass(frozen=True)
class Duration:
    min_duration_s: float
    max_duration_s: float


@dataclass(frozen=True)
class ReturnBurn(Duration):
    engines: int
    throttle_max: float
    drag_factor: float


@dataclass(frozen=True)
class Recovery:
    mode: str
    pad_latitude_deg: float
    pad_longitude_deg: float
    pad_altitude_m: float
    recovery_hardware_kg: float
    landing_reserve_kg: float
    max_attitude_rate_deg_s: float
    max_alpha_deg: float
    touchdown_speed_m_s: float
    max_landing_tilt_deg: float
    boostback: ReturnBurn
    entry: ReturnBurn
    landing: ReturnBurn


@dataclass(frozen=True)
class PhaseDurations:
    rise: Duration
    ascent: Duration
    s2_burn1: Duration
    s2_burn2: Duration
    flip: Duration
    coast: Duration
    aero: Duration


@dataclass(frozen=True)
class Limit:
    """Upper limit `value`, called `id`, on a quantity, in the unit that its name ends with, for the named phases."""
    id: str
    quantity: str
    phases: tuple[str, ...]
    value: float


@dataclass(frozen=True)
class PathConstraints:
    ascent_nose_radius_m: float
    return_nose_radius_m: float
    limits: tuple[Limit, ...]


@dataclass(frozen=True)
class Numerics:
    mesh_scale: float
    ipopt_tol: float
    ipopt_max_iter: int
    mesh_tol_m: float
    limit_tol_percent: float
    max_refinements: int
    guess_payload_kg: float
    guess_return_propellant_kg: float
    guess_meco_fpa_deg: float
    guess_entry_burn_s: float


@dataclass(frozen=True)
class Case:
    """`source_xml` is the text of the case file with all overrides applied."""
    name: str
    source_xml: str
    launch_site: LaunchSite
    orbit: Orbit
    stage1: Stage1
    stage2: Stage2
    ascent: Ascent
    recovery: Recovery
    phase_durations: PhaseDurations
    path_constraints: PathConstraints
    numerics: Numerics
