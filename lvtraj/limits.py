"""How the path limits of the case file are written as constraints. The formulas are those of `models.rhs`."""
import numpy as np

from .case import Case
from .models import G0
from .ocp import PathLimit

CONSTRAINTS = {
    "dynamic_pressure_Pa": lambda value: dict(output="q", scale=value),
    "heat_flux_W_m2": lambda value: dict(output="heat_flux", scale=value),
    "axial_accel_g": lambda value: dict(output="ax", scale=value * G0, lowest_ratio=-1.0),
    "q_alpha_Pa_deg": lambda value: dict(output="qa2", scale=np.radians(value) ** 2, power=2),
}


def path_limits(case: Case, phase_name: str) -> tuple[PathLimit, ...]:
    """The limits of a phase. q-alpha is limited as a square, which is smooth at zero angle of attack."""
    return tuple(PathLimit(name=limit.id, **CONSTRAINTS[limit.quantity](limit.value))
                 for limit in case.path_constraints.limits if phase_name in limit.phases)
