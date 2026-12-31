"""Mission definition: phase table, branch links, objective, staged solution and mesh refinement."""
from dataclasses import dataclass
import logging
import time
import casadi as ca
import numpy as np
from . import models as M
from .case import Case
from .conditions import MissionConditions
from .masses import MassBudget
from .ocp import Phase, PhaseData, SolveError
from .guess import Guess
from .limits import path_limits
from .phases import flown_phases
from . import provenance, verify


LOG = logging.getLogger(__name__)
IPOPT_LOG = logging.getLogger("lvtraj.ipopt")


@dataclass
class Result:
    cfg: Case
    phases: dict[str, PhaseData]
    payload_kg: float
    stats: dict
    mission: "Mission"
    peaks: dict                      # {phase: {path quantity: peak}}, along the re-integrated trajectory
    provenance: dict


class Mission:
    def __init__(self, cfg: Case):
        self.c = cfg
        self.fr = M.Frame(cfg.launch_site)
        self.mode = cfg.recovery.mode
        self.flight = flown_phases(cfg)
        self.ascent = [name for name, phase in self.flight.items() if not phase.is_return]
        self.back = [name for name, phase in self.flight.items() if phase.is_return]
        r = cfg.recovery
        self.masses = MassBudget.of_case(cfg)
        self.pad = (self.fr.to_enu(r.pad_latitude_deg, r.pad_longitude_deg, r.pad_altitude_m)
                    if self.mode == "rtls" else None)
        self._rhs: dict[str, ca.Function] = {}
        self.phase_names = list(self.flight)
        self.mesh = {name: np.full(count, 1 / count) for name, phase in self.flight.items()
                     for count in [max(3, int(round(phase.intervals * cfg.numerics.mesh_scale)))]}

    def _model(self, name):
        phase = self.flight[name]
        return phase.engine, phase.engines_running, phase.aero, phase.drag_factor

    def np_rhs(self, name):
        return verify.make_rhs(self.fr, *self._model(name))

    def heat_factor(self, name):
        """Equation: stagnation heat flux = heat_factor * sqrt(rho) * V^3 (Sutton-Graves)."""
        return M.SUTTON_GRAVES / np.sqrt(self.flight[name].nose_radius_m)

    def phase(self, name):
        """The phase as the solver needs it."""
        flight = self.flight[name]
        if name not in self._rhs:
            self._rhs[name] = M.rhs(self.fr, flight.engine, flight.engines_running, flight.aero, flight.drag_factor,
                                    self.heat_factor(name))
        rate_deg_s = flight.max_attitude_rate_deg_s
        return Phase(name=name, rhs=self._rhs[name], mesh=self.mesh[name],
                     mass_scale=self.masses.scales_kg[flight.vehicle], T=flight.duration_s,
                     throttle=flight.throttle, b_fixed=np.array([0, 0, 1.0]) if flight.vertical else None,
                     alpha_max_deg=flight.max_alpha_deg, aft=flight.engines_first,
                     limits=path_limits(self.c, name),
                     rate_max=None if rate_deg_s is None else rate_deg_s * (np.pi / 180), h_min=flight.min_altitude_m)

    def build(self, guess, names, payload_guess_kg, fixed_meco=None, fixed_sep=None):
        """The NLP of the given phases: the ascent, the return, or both.

        `fixed_meco` is a stage 1 mass at separation in kg, `fixed_sep` a separation state with its body axis.
        """
        conditions = MissionConditions(self.c, self.fr, self.masses, self.pad)
        for name in names:
            conditions.add_phase(self.phase(name), guess[name])
        self._payload_kg, separation_mass_kg = None, None
        if self.ascent[0] in names:
            self._payload_kg, separation_mass_kg = conditions.launch(payload_guess_kg)
            if fixed_meco is not None or not self.back:
                conditions.stage1_separation_mass(separation_mass_kg, fixed_meco)
        if self.back and self.back[0] in names:
            if separation_mass_kg is not None:
                conditions.return_from_ascent(self.back[0], separation_mass_kg)
            else:
                conditions.return_from_fixed_state(self.back[0], *fixed_sep)
            conditions.landing(self.back)
        return conditions.nlp

    def _run(self, label, guess, names, payload0, warm=False, **kw):
        n, t = self.c.numerics, time.time()
        P = self.build(guess, names, payload0, **kw)
        try:
            sol, st = P.solve(n.ipopt_tol, n.ipopt_max_iter, mu0=1e-4 if warm else 1e-1,
                              verbose=IPOPT_LOG.isEnabledFor(logging.DEBUG))
        except SolveError as e:
            raise SolveError(f"[{self.mode}: {label}] {e}") from None
        pay = float(P.val(self._payload_kg).item()) if self._payload_kg is not None else None
        if pay is not None:
            st["payload_per_percent_kg"] = {limit: value * self.masses.payload_scale_kg / 100
                                            for limit, value in P.price.items()}
        st["seconds"] = round(time.time() - t, 1)
        LOG.info(f"  {label:<22} {st['iterations']:4d} iterations  {st['seconds']:6.1f} s"
                 + (f"  payload {pay:8.1f} kg" if pay is not None else ""))
        return sol, pay, st

    def errors(self, sol):
        return {n: verify.interval_errors(self.np_rhs(n), d) for n, d in sol.items()}

    def interval_peaks(self, sol):
        """Peaks along the re-integrated trajectory: {phase: {path quantity: array over the intervals}}."""
        return {n: verify.interval_peaks(self.fr, self.np_rhs(n), self.heat_factor(n), d) for n, d in sol.items()}

    def _limit_excess(self, peaks):
        """Relative excess over the path and angle of attack limits in every interval: {phase: array}, 0 where all hold."""
        excess = {n: np.zeros(len(mesh)) for n, mesh in self.mesh.items()}
        for n, peak in peaks.items():
            alpha_max_deg = self.phase(n).alpha_max_deg
            if alpha_max_deg is not None:
                excess[n] = np.maximum(excess[n], peak["alpha_deg"] / alpha_max_deg - 1)
        for x in self.c.path_constraints.limits:
            for n in set(x.phases) & set(peaks):
                excess[n] = np.maximum(excess[n], peaks[n][x.quantity] / x.value - 1)
        return excess

    def _check_aero_tables(self, phase_peaks):
        """The solver holds the last value of a table beyond its end, so a solution that gets there is not valid."""
        for name, peak in phase_peaks.items():
            _, _, aero, _ = self._model(name)
            if peak["mach"] > aero.mach[-1]:
                raise SolveError(f"[{self.mode}] phase '{name}' reaches Mach {peak['mach']:.1f}, but its aerodynamic table "
                                 f"ends at Mach {aero.mach[-1]:g}")

    def _refine(self, err, tol, excess, excess_tol):
        """Split every interval whose local error or excess over a path limit is above its tolerance.

        The number of parts follows from how the two shrink with the interval length: 5th order for the local error,
        2nd order for a peak between two points. Next to a jump in throttle the peak shrinks more slowly or not at all;
        the run then fails after the last refinement.
        """
        for n, e in err.items():
            parts = np.where(e > tol, np.clip(np.ceil((e / (0.3 * tol)) ** 0.2), 2, 4), 1)
            over = np.maximum(excess[n], 0) / (0.3 * excess_tol)
            for_limits = np.where(excess[n] > excess_tol, np.clip(np.ceil(over ** 0.5), 2, 4), 1)
            parts = np.maximum(parts, for_limits).astype(int)
            self.mesh[n] = np.concatenate([np.full(p, w / p) for w, p in zip(self.mesh[n], parts, strict=True)])

    def solve(self, warm: Result | None = None) -> Result:
        """warm: Result of a neighbouring case with the same recovery mode."""
        c, names = self.c, self.phase_names
        LOG.info(f"{c.name} [{self.mode}]")
        if warm is not None:
            if warm.cfg.recovery.mode != self.mode:
                raise ValueError("warm start needs the same recovery mode")
            guess, pay = warm.phases, warm.payload_kg
            self.mesh = {n: np.diff(d.s[::2]) for n, d in guess.items()}
        else:
            pay = c.numerics.guess_payload_kg
            G = Guess(c, self.fr, self.np_rhs)
            stack2 = self.masses.stage2_wet_kg + pay
            sep = self.masses.stage1_end_kg + (c.numerics.guess_return_propellant_kg if self.back else 0)
            guess, ymeco, b0 = G.ascent(self.masses.stage1_full_kg + stack2, sep + stack2, stack2)
            guess, pay, _ = self._run("ascent only", guess, self.ascent, pay, fixed_meco=sep)
            if self.back:
                a = guess["ascent"]
                y, b = np.r_[a.r[:, -1], a.v[:, -1], sep], a.b[:, -1]
                g2 = G.back(y, b, self.pad, self.masses.stage1_end_kg)
                g2, _, _ = self._run("return only", g2, self.back, None, fixed_sep=(y, b))
                guess = guess | g2
        sol, pay, st = self._run("joint", guess, names, pay)
        tol, excess_tol = c.numerics.mesh_tol_m, c.numerics.limit_tol_percent / 100
        for i in range(c.numerics.max_refinements + 1):
            err = self.errors(sol)
            worst = max(e.max() for e in err.values())
            peaks = self.interval_peaks(sol)
            excess = self._limit_excess(peaks)
            worst_excess = max(e.max() for e in excess.values())
            if worst <= tol and worst_excess <= excess_tol:
                break
            if i == c.numerics.max_refinements:
                raise SolveError(
                    f"[{self.mode}] after {i} refinements: mesh error {worst:.1f} m (allowed: {tol:g} m), path limits "
                    f"exceeded by up to {100 * worst_excess:.2f} % (allowed: {100 * excess_tol:g} %)")
            self._refine(err, tol, excess, excess_tol)
            sol, pay, st = self._run(f"refined mesh {i + 1}", sol, names, pay, warm=True)
        st["mesh_error_m"] = float(worst)
        st["limit_excess_percent"] = float(100 * worst_excess)
        LOG.info(f"  mesh error {worst:.2f} m, path limits exceeded by up to {100 * worst_excess:.2f} %")
        phase_peaks = {n: {quantity: float(p.max()) for quantity, p in peaks[n].items()} for n in peaks}
        self._check_aero_tables(phase_peaks)
        return Result(c, sol, pay, st, self, phase_peaks, provenance.collect())
