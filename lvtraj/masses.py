"""Masses at the staging events, before the payload is known."""
from dataclasses import dataclass

from .case import Case


@dataclass(frozen=True)
class MassBudget:
    """`stage1_end_kg` is the least mass of stage 1 at the end of its flight: at separation, or at touchdown."""
    stage1_dry_kg: float
    stage1_end_kg: float
    stage1_full_kg: float
    stage2_wet_kg: float

    @classmethod
    def of_case(cls, case: Case) -> "MassBudget":
        stage1, stage2, recovery = case.stage1, case.stage2, case.recovery
        recovered = recovery.mode != "expendable"
        dry_kg = stage1.dry_mass_kg + (recovery.recovery_hardware_kg if recovered else 0)
        return cls(stage1_dry_kg=dry_kg,
                   stage1_end_kg=dry_kg + stage1.residual_kg + (recovery.landing_reserve_kg if recovered else 0),
                   stage1_full_kg=dry_kg + stage1.propellant_kg,
                   stage2_wet_kg=stage2.dry_mass_kg + stage2.propellant_kg + stage2.fairing_mass_kg)

    @property
    def scales_kg(self) -> dict[str, float]:
        """Solver scale for each `FlightPhase.vehicle`. A scaled mass is of order 1 for any size of launcher."""
        return {"stack": self.stage1_full_kg + self.stage2_wet_kg, "stage2": self.stage2_wet_kg,
                "stage1": self.stage1_end_kg}

    @property
    def payload_scale_kg(self) -> float:
        """Also the scale of the objective."""
        return 0.1 * self.stage2_wet_kg
