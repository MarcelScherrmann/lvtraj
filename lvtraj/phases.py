"""The flight phases: the one place that says how the vehicle flies in each of them."""
from dataclasses import dataclass
from typing import Any

from .case import AeroTable, Case, Duration, Engine, ReturnBurn

ALL_MODES = ("expendable", "downrange", "rtls")
RECOVERY_MODES = ("downrange", "rtls")


@dataclass(frozen=True, kw_only=True)
class FlightPhase:
    """One phase of a mission, with values taken from the case.

    `vehicle` is what flies: the "stack", "stage2", or "stage1" on its return. The stack and stage 2 form the ascent
    branch. `engine` belongs to the stage also when no engine runs. `duration_s` and `throttle` are lower and upper bound;
    equal bounds fix the value. `intervals` is the number of mesh intervals at mesh_scale 1.
    """
    name: str
    vehicle: str
    engine: Engine
    engines_running: int
    aero: AeroTable
    duration_s: tuple[float, float]
    intervals: int
    nose_radius_m: float
    drag_factor: float = 1.0
    throttle: tuple[float, float] = (0.0, 0.0)
    vertical: bool = False
    max_attitude_rate_deg_s: float | None = None
    max_alpha_deg: float | None = None
    engines_first: bool = False
    min_altitude_m: float = 0.0
    modes: tuple[str, ...] = ALL_MODES

    @property
    def is_return(self) -> bool:
        return self.vehicle == "stage1"


def _bounds_s(duration: Duration) -> tuple[float, float]:
    return duration.min_duration_s, duration.max_duration_s


def all_phases(case: Case) -> list[FlightPhase]:
    """Every phase in the order of flight, whether or not the recovery mode of the case flies it."""
    stage1, stage2, ascent, recovery = case.stage1, case.stage2, case.ascent, case.recovery
    durations, nose = case.phase_durations, case.path_constraints

    stack: dict[str, Any] = dict(vehicle="stack", engine=stage1.engine, engines_running=stage1.engine_count,
                                  aero=stage1.aero_ascent, nose_radius_m=nose.ascent_nose_radius_m)
    upper_stage: dict[str, Any] = dict(vehicle="stage2", engine=stage2.engine, aero=stage2.aero,
                                        nose_radius_m=nose.ascent_nose_radius_m,
                                        max_attitude_rate_deg_s=ascent.max_attitude_rate_deg_s)
    upper_stage_burn: dict[str, Any] = dict(upper_stage, engines_running=1, throttle=(stage2.engine.throttle_min, 1))
    returning: dict[str, Any] = dict(vehicle="stage1", engine=stage1.engine, aero=stage1.aero_descent,
                                      nose_radius_m=nose.return_nose_radius_m, modes=RECOVERY_MODES,
                                      max_attitude_rate_deg_s=recovery.max_attitude_rate_deg_s,
                                      min_altitude_m=recovery.pad_altitude_m if recovery.mode == "rtls" else 0.0)
    engines_first: dict[str, Any] = dict(engines_first=True, max_alpha_deg=recovery.max_alpha_deg)

    def return_burn(burn: ReturnBurn, modes=RECOVERY_MODES) -> dict[str, Any]:
        return dict(returning, engines_running=burn.engines, drag_factor=burn.drag_factor, duration_s=_bounds_s(burn),
                    throttle=(stage1.engine.throttle_min, burn.throttle_max), modes=modes)

    return [
        FlightPhase(name="rise", **stack, duration_s=_bounds_s(durations.rise), intervals=3, throttle=(1, 1),
                    vertical=True),
        FlightPhase(name="ascent", **stack, duration_s=_bounds_s(durations.ascent), intervals=36,
                    throttle=(stage1.engine.throttle_min, 1), max_alpha_deg=ascent.max_alpha_deg,
                    max_attitude_rate_deg_s=ascent.max_attitude_rate_deg_s),
        FlightPhase(name="s2_coast", **upper_stage, engines_running=0, intervals=3,
                    duration_s=(ascent.separation_coast_s, ascent.separation_coast_s)),
        FlightPhase(name="s2_burn1", **upper_stage_burn, duration_s=_bounds_s(durations.s2_burn1), intervals=10),
        FlightPhase(name="s2_burn2", **upper_stage_burn, duration_s=_bounds_s(durations.s2_burn2), intervals=22),
        FlightPhase(name="flip", **returning, engines_running=0, duration_s=_bounds_s(durations.flip), intervals=8),
        FlightPhase(name="boostback", **return_burn(recovery.boostback, modes=("rtls",)), intervals=12),
        FlightPhase(name="coast", **returning, engines_running=0, duration_s=_bounds_s(durations.coast), intervals=24),
        FlightPhase(name="entry", **return_burn(recovery.entry), **engines_first, intervals=8),
        FlightPhase(name="aero", **returning, **engines_first, engines_running=0, duration_s=_bounds_s(durations.aero),
                    intervals=24),
        FlightPhase(name="landing", **return_burn(recovery.landing), intervals=14),
    ]


def flown_phases(case: Case) -> dict[str, FlightPhase]:
    """The phases that the recovery mode of the case flies, by name, in the order of flight."""
    return {phase.name: phase for phase in all_phases(case) if case.recovery.mode in phase.modes}
