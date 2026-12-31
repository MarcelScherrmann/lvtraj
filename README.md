# lvtraj

3-DoF preliminary design optimiser for a two-stage launcher. It maximises payload to orbit and optimises first-stage
recovery **in the same problem**, so staging is traded against the return flight.

For offline performance and design work. It is not guidance software.

## Quick start

Needs [uv](https://docs.astral.sh/uv/). The first command creates the environment.

```bash
uv run lvtraj solve   configs/generic_rtls.xml --out results/rtls      # one case
uv run lvtraj compare configs/generic_rtls.xml --out results           # expendable, downrange and rtls
uv run lvtraj report  results/rtls                                        # write the reports again, without solving
uv run lvtraj sweep   configs/generic_rtls.xml --param stage1/dry_mass_kg --values 23000 25000 27000 --out results/dry
uv run pytest                                                          # about two minutes
```

A case takes roughly 10-30 s; a few take up to a minute.

`--set PATH=VALUE` overrides any input and can be repeated:

```bash
uv run lvtraj solve configs/generic_rtls.xml --set recovery/mode=downrange \
    --set "path_constraints/limit[@id='return_heat']=40000"
```

## Example result

`configs/generic_rtls.xml` is an **invented** methalox vehicle, not any company's data. Target: 200 km circular, 45 deg.

| Mode | Payload | Staging speed | Staging flight path angle | Return propellant |
|---|---|---|---|---|
| expendable | 23.1 t | 2989 m/s | 20.4 deg | - |
| downrange | 16.2 t | 2395 m/s | 22.6 deg | 31.1 t |
| rtls | 11.3 t | 1769 m/s | 39.3 deg | 66.7 t |

## Input file

One XML file per case, validated against `lvtraj/vehicle.xsd`. Units are in the element names. There are no defaults: a
missing element is an error.

| Section | Contents |
|---|---|
| `launch_site`, `orbit` | WGS84 site; perigee, apogee, inclination |
| `stage1`, `stage2` | masses, engine, axial force coefficient over Mach, normal force slope |
| `ascent` | vertical rise, angle of attack, attitude rate, separation coast, fairing jettison heat flux |
| `recovery` | mode, pad, reserves, flip, and the boostback, entry and landing burns |
| `path_constraints` | limits per phase, see below |
| `numerics` | mesh, IPOPT settings, starting guess |

Recovery modes:

- `expendable`: no return.
- `downrange`: flip, coast, entry burn, descent, landing burn. The solver places the site at zero altitude.
- `rtls`: adds a boostback burn and lands at the given pad.

## Path constraints

```xml
<limit id="return_heat" quantity="heat_flux_W_m2" phases="coast entry aero landing">60000</limit>
```

| Quantity | Definition |
|---|---|
| `dynamic_pressure_Pa` | 0.5 rho V^2 |
| `heat_flux_W_m2` | Sutton-Graves cold-wall stagnation point, 1.7415e-4 sqrt(rho/rn) V^3 |
| `axial_accel_g` | sensed: thrust plus aerodynamic force along the body axis |
| `q_alpha_Pa_deg` | q sin(alpha), expressed in degrees |

Phases: `rise ascent s2_coast s2_burn1 s2_burn2 flip boostback coast entry aero landing`.

- Use several limits with different phases to set different values per phase.
- One quantity may be limited only once in each phase.
- A phase without a limit is unconstrained. Its peak is listed in `summary.json` under `unconstrained_peaks`.
- Each active limit reports the payload gained by relaxing it by 1 %.

## Output

| File | Contents |
|---|---|
| `summary.json` | payload, staging, phase budget, constraint peaks and payload value, checks, solver statistics and settings, version, commit and libraries |
| `solve.log` | the messages of the run, also when it fails |
| `case.xml`, `solution.npz` | the case as solved, with all `--set` values, and the full solution; format in `lvtraj/solution.py` |
| `trajectory.csv` | state, controls, loads, heating and drag-free impact point at every mesh point |
| `profile.png`, `histories.png` | altitude over downrange; time histories with limits |
| `compare.png`, `sweep.csv`, `sweep.png` | written by `compare` and `sweep`; `sweep` also saves the solution of every value |

`solve` and `sweep` accept `--warm FOLDER` to start from a saved solution. `--quiet` prints only the result,
`--verbose` also the iterations of IPOPT.

## Method

Hermite-Simpson collocation with exact CasADi derivatives, solved with IPOPT:

1. Simulate a starting guess.
2. Solve the ascent alone, then the return alone.
3. Solve both together with staging free.
4. Refine the mesh until the re-integrated error of every interval is below `mesh_tol_m`, and no path limit is
   exceeded by more than `limit_tol_percent` between mesh points.

The optimised controls are then flown open loop from lift-off with a second implementation of the dynamics, and the
differences are reported. Any failure stops the run with an error.

## If a case does not solve

- `GuessError`: the starting guess failed. Adjust the `numerics/guess_*` values named in the message.
- `SolveError`: the message lists the most violated constraints. The case may be infeasible, so relax those first.
- Implausible result: solutions are local optima. Vary `guess_meco_fpa_deg` and `guess_return_propellant_kg`, and check
  the phase durations and `unconstrained_peaks`.

## Modelling limits

- Point mass with a rate-limited body axis. No trim, slosh, wind, or engine start and shutdown transients.
- One upper-stage engine, with insertion at perigee. Radii are altitude + 6378.137 km. No circularisation burn.
- Launches are guessed northbound. Southbound trajectories need a change in `guess.py`.
- Retropropulsion drag is one constant `drag_factor` per burn. The example value of 0.3 is an assumption.
- Heat flux is for comparing trajectories. It does not represent base or plume heating, and there is no heat-load limit.
- The impact point is reported but not constrained. The landing burn has no offset aim point.
- Reserves are fixed masses. The entry burn is mandatory in recovery modes.
- No vehicle sizing: masses and propellant loads are inputs.

To change the code, read [AGENTS.md](AGENTS.md); details are in [docs/](docs/).
