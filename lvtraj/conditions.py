"""What connects the phases to a mission: links, boundary conditions and objective, all in SI units."""
from itertools import pairwise

import casadi as ca
import numpy as np

from . import models
from .case import Case
from .masses import MassBudget
from .ocp import NLP, SCALE_R, SCALE_V

RISE_SCALE_M = 1e3
LANDING_SCALE_M = 1e3
LANDING_SCALE_M_S = 1e2


class MissionConditions:
    """Adds the conditions of a case to an NLP that holds some or all of its phases."""

    def __init__(self, case: Case, frame: models.Frame, masses: MassBudget, landing_pad_m: np.ndarray | None):
        """`landing_pad_m` is None when the stage may land anywhere at sea level."""
        self.case, self.frame, self.masses, self.landing_pad_m = case, frame, masses, landing_pad_m
        self.nlp = NLP()

    def add_phase(self, phase, guess):
        self.nlp.add(phase, guess)

    def position(self, name, column):
        return self.nlp.ph[name]["r"][:, column] * SCALE_R

    def velocity(self, name, column):
        return self.nlp.ph[name]["v"][:, column] * SCALE_V

    def body_axis(self, name, column):
        return self.nlp.ph[name]["b"][:, column]

    def mass(self, name, column):
        return self.nlp.ph[name]["m"][column] * self.nlp.ph[name]["p"].mass_scale

    def link_motion(self, before, after):
        self.nlp.con(f"link {before}>{after} r", self.position(before, -1) - self.position(after, 0), scale=SCALE_R)
        self.nlp.con(f"link {before}>{after} v", self.velocity(before, -1) - self.velocity(after, 0), scale=SCALE_V)
        self.nlp.con(f"link {before}>{after} b", self.body_axis(before, -1) - self.body_axis(after, 0))

    def link_mass(self, before, after, vehicle):
        self.nlp.con(f"mass {before}>{after}", self.mass(before, -1) - self.mass(after, 0),
                     scale=self.masses.scales_kg[vehicle])

    def launch(self, payload_guess_kg):
        """From lift-off to orbit, for the largest payload. Returns the payload and the stage 1 mass at separation."""
        payload_scale_kg, stage2_scale_kg = self.masses.payload_scale_kg, self.masses.scales_kg["stage2"]
        stage2 = self.case.stage2
        payload_kg = self.nlp.var("payload", (1, 1), (0, np.inf), payload_guess_kg / payload_scale_kg) * payload_scale_kg
        upper_stage_kg = self.masses.stage2_wet_kg + payload_kg

        self.nlp.con("pad position", self.position("rise", 0), scale=SCALE_R)
        self.nlp.con("pad velocity", self.velocity("rise", 0), scale=SCALE_V)
        self.nlp.con("lift-off mass", self.mass("rise", 0) - (self.masses.stage1_full_kg + upper_stage_kg),
                     scale=self.masses.scales_kg["stack"])
        self.nlp.con("vertical rise", self.position("rise", -1)[2] - self.case.ascent.vertical_rise_m, scale=RISE_SCALE_M)
        self.link_motion("rise", "ascent")
        self.link_mass("rise", "ascent", "stack")
        for before, after in pairwise(("ascent", "s2_coast", "s2_burn1", "s2_burn2")):
            self.link_motion(before, after)
        self.nlp.con("mass s2", ca.vertcat(
            self.mass("s2_coast", 0) - upper_stage_kg,
            self.mass("s2_burn1", 0) - self.mass("s2_coast", -1),
            self.mass("s2_burn2", 0) - self.mass("s2_burn1", -1) + stage2.fairing_mass_kg), scale=stage2_scale_kg)
        self.fairing_jettison("s2_burn1")
        self.nlp.con("s2 residual", self.mass("s2_burn2", -1) - (stage2.dry_mass_kg + stage2.residual_kg + payload_kg),
                     0, np.inf, scale=stage2_scale_kg)
        self.insertion("s2_burn2")
        self.nlp.obj -= payload_kg / payload_scale_kg
        return payload_kg, self.mass("ascent", -1) - upper_stage_kg

    def fairing_jettison(self, before):
        """Equation: free molecular heat flux = rho V^3 / 2."""
        air = self.nlp.ph[before]["o"]
        self.nlp.con("fairing heat flux",
                     0.5 * air["rho"][-1] * air["V"][-1] ** 3 / self.case.ascent.fairing_heat_flux_W_m2, -np.inf, 1)

    def insertion(self, last):
        """At perigee, or anywhere on a circular orbit. Equation: V^2 = mu (2 / r - 1 / a)."""
        orbit = self.case.orbit
        radius_m = self.position(last, -1) + self.frame.R0
        velocity_m_s = self.velocity(last, -1) + ca.cross(ca.DM(self.frame.w), radius_m)
        perigee_m, apogee_m = (models.RE + height_km * 1e3 for height_km in (orbit.perigee_km, orbit.apogee_km))
        perigee_speed_m_s = np.sqrt(models.MU * (2 / perigee_m - 2 / (perigee_m + apogee_m)))
        angular_momentum = ca.cross(radius_m, velocity_m_s)
        self.nlp.con("insertion radius", ca.sqrt(ca.dot(radius_m, radius_m)) - perigee_m, scale=SCALE_R)
        self.nlp.con("insertion speed", ca.sqrt(ca.dot(velocity_m_s, velocity_m_s)) - perigee_speed_m_s, scale=SCALE_V)
        self.nlp.con("insertion flight path", ca.dot(radius_m, velocity_m_s), scale=perigee_m * SCALE_V)
        self.nlp.con("inclination",
                     ca.dot(angular_momentum, self.frame.k) / ca.sqrt(ca.dot(angular_momentum, angular_momentum))
                     - np.cos(np.radians(orbit.inclination_deg)))

    def stage1_separation_mass(self, separation_mass_kg, fixed_kg):
        """Fixed, or at least the final mass of an expended stage."""
        scale_kg = self.masses.scales_kg["stage1"]
        if fixed_kg is not None:
            self.nlp.con("fixed MECO", separation_mass_kg - fixed_kg, scale=scale_kg)
        else:
            self.nlp.con("s1 residual", separation_mass_kg - self.masses.stage1_end_kg, 0, np.inf, scale=scale_kg)

    def return_from_ascent(self, first, separation_mass_kg):
        self.link_motion("ascent", first)
        self.nlp.con("mass s1", self.mass(first, 0) - separation_mass_kg, scale=self.masses.scales_kg["stage1"])

    def return_from_fixed_state(self, first, state, body_axis):
        """From a given separation, with the least propellant."""
        self.nlp.con("sep position", self.position(first, 0) - state[:3], scale=SCALE_R)
        self.nlp.con("sep velocity", self.velocity(first, 0) - state[3:6], scale=SCALE_V)
        self.nlp.con("sep axis", self.body_axis(first, 0) - body_axis)
        self.nlp.obj += self.mass(first, 0) / self.masses.scales_kg["stage1"]

    def landing(self, returning):
        """Links all return phases and ends the last one with a touchdown."""
        recovery, last = self.case.recovery, returning[-1]
        for before, after in pairwise(returning):
            self.link_motion(before, after)
            self.link_mass(before, after, "stage1")
        self.nlp.con("touchdown mass", self.mass(last, -1) - self.masses.stage1_end_kg, 0, np.inf,
                     scale=self.masses.scales_kg["stage1"])
        position_m = self.position(last, -1)
        upwards = models.up(self.frame, position_m)
        if self.landing_pad_m is not None:
            self.nlp.con("landing site", position_m - self.landing_pad_m, scale=LANDING_SCALE_M)
        else:
            self.nlp.con("landing altitude", self.nlp.ph[last]["o"]["h"][-1], scale=LANDING_SCALE_M)
        self.nlp.con("touchdown velocity", self.velocity(last, -1) + recovery.touchdown_speed_m_s * upwards,
                     scale=LANDING_SCALE_M_S)
        self.nlp.con("touchdown tilt", ca.dot(self.body_axis(last, -1), upwards),
                     np.cos(np.radians(recovery.max_landing_tilt_deg)), np.inf)
