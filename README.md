# lvtraj

3-DoF preliminary design optimiser for a two-stage launcher. It maximises payload for ascent to orbit **and**
first-stage recovery in one branched problem: `expendable`, `downrange` (solver places the site) or `rtls`.

## Use
```
uv sync
uv run lvtraj solve   configs/generic_rtls.xml --out results/rtls
uv run lvtraj compare configs/generic_rtls.xml --out results
uv run lvtraj sweep   configs/generic_rtls.xml --param stage1/dry_mass_kg --values 23000 25000 27000 --out results/dry
uv run lvtraj sweep   configs/generic_rtls.xml --param "path_constraints/limit[@id='return_heat']" --values 60000 50000 40000
uv run pytest
```
`--set PATH=VALUE` overrides any input. Each run writes `summary.json`, `trajectory.csv`, `profile.png`, `histories.png`.

## Path constraints
```xml
<limit id="return_heat" quantity="heat_flux_W_m2" phases="coast entry aero landing">60000</limit>
```
| quantity | definition |
|---|---|
| `dynamic_pressure_Pa` | 0.5 rho V^2 |
| `heat_flux_W_m2` | Sutton-Graves cold-wall stagnation point, 1.7415e-4 sqrt(rho/rn) V^3 |
| `axial_accel_g` | sensed: thrust + aerodynamics along the body axis |
| `q_alpha_Pa_deg` | q sin(alpha), expressed in degrees |

Phases: `rise ascent s2_coast s2_burn1 s2_burn2 flip boostback coast entry aero landing`. Use several limits with
different phases for different values. Phases without a limit are unconstrained; their peaks are in
`summary.json/unconstrained_peaks`. For each active limit the output gives the payload gained by relaxing it by 1 %.

## Method
Hermite-Simpson collocation, CasADi exact derivatives, IPOPT. Order: simulated guess, ascent only, return only, joint
problem, mesh refinement until every interval's independently integrated error is below `mesh_tol_m`. Any failure raises.

| file | role |
|---|---|
| `vehicle.xsd`, `config.py` | input schema and checks; no defaults |
| `models.py` | WGS84, J2, US76, aero tables, thrust with back-pressure |
| `ocp.py` | generic multi-phase transcription |
| `guess.py` | simulated initial guess |
| `problem.py` | phases, links, objective, refinement |
| `verify.py` | second physics implementation and re-integration |
| `report.py` | outputs, IIP track, plots |

## Modelling limits
- Point mass with commanded body axis and rate limit. No trim, slosh, winds, or engine start/shutdown transients.
- Insertion is a single upper-stage burn at perigee; radii are perigee/apogee + 6378.137 km. No circularisation burn.
- Aerodynamics: CA(Mach) plus linear normal force. Retropropulsion is one constant `drag_factor` per burn.
- Heat flux is an indicator for comparing trajectories, not base heating or plume heating. There is no heat-load limit.
- IIP is reported (drag-free) but not constrained, and there is no landing-burn offset aim point.
- Recovery reserves are deterministic. The entry burn is mandatory in recovery modes (set its `min_duration_s` low to
  let it shrink).
- Solutions are local optima. For new cases vary `guess_meco_fpa_deg` and `guess_return_propellant_kg`.
- Fixed solver bounds, in `problem.py`: ascent 20-400 s, S2 burns 5-900 s, flip <= 120 s, coast 5-1200 s, aero 5-600 s.
