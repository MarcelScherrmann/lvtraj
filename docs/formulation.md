# Formulation

What the code solves, as of 0.1.0. Every item names the function that implements it. Values that are numbers in code,
not XML inputs, are marked **hard-coded**. Reasons behind choices are in [decisions/](decisions/).

## Frame and state

- **Frame** (`models.Frame`): Earth-fixed, rotating, East-North-Up axes at the launch site, origin at the site.
  `C` maps ENU to ECEF, `R0` is the site position from Earth's centre in ENU axes, `k` is the spin axis in ENU,
  `w = OMEGA k`. Position from Earth's centre is `R = r + R0`.
- **State** per column: `r` (3, m), `v` (3, m/s, Earth-relative = airspeed, no wind), `m` (kg).
- **Controls** per column: body axis `b` (unit vector; thrust along `+b`) and throttle `th` per engine. Throttle is linear
  within an interval: `th_mid = (th_start + th_end) / 2`, so its bounds hold between the columns too.
- **Inertial velocity** (insertion only): `v + w x R`.
- **Constants** (`models`): WGS84 `RE`, `F`; `MU`; `J2`; `OMEGA`; `G0`; `SUTTON_GRAVES` 1.7415e-4; air `R_AIR`, `GAMMA`.

## Dynamics (`models.rhs`; independent numpy copy in `verify.make_rhs`)

```
r' = v
v' = g(R) - 2 w x v - w x (w x R) + (F_aero + T b) / m
m' = -n th T_vac / (Isp_vac G0)
```

- **Gravity**, J2: `g = -MU/|R|^3 [ R (1 + j (1 - 5 z^2/|R|^2)) + 2 j z k ]`, `j = 1.5 J2 RE^2/|R|^2`, `z = R.k`.
  `verify.make_rhs` writes the same in ECEF component form.
- **Thrust**: `T = n (th T_vac - p A_exit)` along `+b`, `n` engines of the phase (`Mission._model`). Throttle scales
  vacuum thrust; the back-pressure loss is not throttled.
- **Aerodynamics**, body-axis model, symmetric in `+-b`, so it serves nose-first and engines-first flight:
  `F_aero = -0.5 rho V S [ CA (v.b) b + CN_alpha v_perp ]`, `v_perp = v - (v.b) b`.
  Axial force is `q S CA cos(alpha)`; normal force is `q S CN_alpha sin(alpha)` (linear in `sin(alpha)`, not `alpha`).
  `CA = drag_factor * PCHIP(Mach)` from the XML table; `drag_factor` is 1 for unpowered and ascent phases and the
  burn's `drag_factor` for return burns (`Mission._model`). The NLP clamps Mach to the table range, and a solution
  beyond its end below 86 km raises `SolveError`; `verify` clamps
  only the upper end (same result while the table starts at Mach 0).
- **Regularised speed** in the NLP: `V = sqrt(v.v + 1e-4)` (**hard-coded**), keeps derivatives finite at rest.
- **Altitude** (`models.altitude`): `h = |R| - RE (1-F) / sqrt((1-F)^2 (1-s^2) + s^2)`, `s = z/|R|`, i.e. height
  along the geocentric radius above the ellipsoid. Measured against geodetic height: 0 at the surface, at most 1.1 m
  at 200 km and 2.6 m at 500 km (largest near 45 deg latitude).
- **Local vertical** (`models.up`): ellipsoid normal. Used for touchdown velocity and tilt.

## Atmosphere (`models.us76`, `models.ln_rho`, `models.ln_p`, `models.sound`)

- `us76`: exact US76 below 86 km (geopotential layers); above, log-linear interpolation of the published density table
  (NASA TM-X-74335, Table I) up to 1000 km, pressure scaled with density, speed of sound held at its 86 km value. Altitude clamped to -2...1000 km; a perigee above 1000 km is rejected.
- NLP uses smooth fits of `us76` on knots every 1 km up to 86 km, then the table knots: cubic splines of `ln rho`,
  `ln p`, PCHIP of sound speed (`SXSpline`, argument clamped).
- Difference NLP vs `us76` (checked for this document): density within 0.5 % from 0 to 478 km. Above 478 km the table
  has four rows only and the difference reaches 14 %; density is below 1e-12 kg/m3 there.
- Against table rows that are not knots: NLP within 0.3 %, `us76` within 0.5 % (`test_atmosphere_between_knots`).

## Path quantities (built in `ocp.NLP.add` from `models.rhs` outputs)

| Quantity | Expression | Constraint in `NLP.add` |
|---|---|---|
| `dynamic_pressure_Pa` | `q = 0.5 rho V^2` | `q / L <= 1` |
| `heat_flux_W_m2` | `heat_k sqrt(rho) V^3`, `heat_k = SUTTON_GRAVES / sqrt(r_n)` | `<= 1` after `/ L` |
| `axial_accel_g` | `ax = T/m + F_aero.b/m`, sensed along `b` | `-1 <= ax/(L G0) <= 1`: **two-sided** |
| `q_alpha_Pa_deg` | `qa2 = (0.5 rho)^2 V^2 abs(v_perp)^2 = (q sin(alpha))^2` | `qa2 / radians(L)^2 <= 1` (squared) |

`r_n` is `path_constraints/return_nose_radius_m` for phases in `RETURN`, otherwise `ascent_nose_radius_m`
(`Mission.phase`). Heat flux is assembled in `NLP.add` from `rho`, `V` and `Phase.heat_k`, so Sutton-Graves sits in
`ocp.py` (backlog). Limits apply at every column (nodes and midpoints); mesh refinement checks
them in between.

`Mission.phase` passes each phase every limit whose `phases` list names it; `NLP.add` raises `ValueError` for a
quantity it has no branch for. A limit naming a phase absent in the current mode (e.g. `boostback` in downrange)
is not applied; the summary says so (`limits_not_applied`). All limits are pointwise; there is no integrated quantity yet.

## Transcription (`ocp.NLP.add`)

- Hermite-Simpson, separated form. `K` intervals per phase, columns `2K+1` (even = nodes, odd = midpoints), uniform
  initial mesh `_K[phase] * mesh_scale` intervals, at least 3 (`Mission.__init__`). `ocp.points` gives normalised
  times.
- Free variables per column: `r, v, m, b, th`; one duration `T` per phase. The body axis at midpoints is independent, throttle is the mean of its neighbours (`:linear throttle`).
- Defects, scaled state `x`, scaled derivative `f = dx * SCALE_T / scale`, `h = T * mesh`:
  `x_m - (x_0 + x_1)/2 - h/8 (f_0 - f_1) = 0` (`:hermite`) and `x_1 - x_0 - h/6 (f_0 + 4 f_m + f_1) = 0` (`:simpson`).
- **Scaling** (`ocp`): `SCALE_R` 1e5 m, `SCALE_V` 1e3 m/s, `SCALE_T` 100 s, and mass scales from the vehicle
  (`Mission.__init__`), so a scaled mass is of order 1 for any vehicle size:

  | Scale | Value | Used for |
  |---|---|---|
  | `scale_stack` | S1 dry + hardware + S1 propellant + S2 wet | `rise`, `ascent`, lift-off mass |
  | `scale_s2` | S2 dry + propellant + fairing | S2 phases, S2 mass constraints |
  | `scale_s1` | S1 mass required at the end | return phases, S1 mass constraints |
  | `scale_payload` | 0.1 x S2 wet | payload variable and objective |

  `Mission.build` writes constraints in SI units and passes the scale to `NLP.con`. Touchdown uses tighter scales
  (`LANDING_R` 1 km, `LANDING_V` 100 m/s).
- Variable bounds: `b` components in [-1.1, 1.1]; scaled mass >= 1e-3; throttle per `Phase.throttle`; `T` per
  `Phase.T`.

### Per-phase constraints (`ocp.NLP.add`)

| Name | Expression | Where |
|---|---|---|
| `:unit axis` | `abs(b)^2 = 1` on columns 1..2K | phases with free `b` ([decision](decisions/0003-unit-axis-skips-first-column.md)) |
| `:altitude` | `h >= h_min` on interior columns | phases with free `b`; `h_min` 0, or `pad_altitude_m` on rtls return phases |
| `:alpha` | `(+-1) (v.b)/V >= cos(alpha_max)`; `-` for engines-first (`Phase.aft`) | `ascent` (`ascent/max_alpha_deg`), `entry`, `aero` (`recovery/max_alpha_deg`) |
| `:rate` | `a^2 <= (omega_max dt)^2`, `a = 2 atan2(abs(b_{i+1} - b_i), abs(b_{i+1} + b_i))` = angle between neighbouring axes, `dt` = half-interval duration; exact for any step | phases with free `b` and `rate_max` |
| `:limit:<id>` | see path quantities | phases named in the limit |

No alpha limit in `rise` (axis fixed vertical), S2 phases, `flip`, `boostback`, `coast`, `landing`.

### Phase table (`Mission.phase`)

| Phase | Engines (`Mission._model`) | Throttle | Duration bounds s | Other |
|---|---|---|---|---|
| `rise` | S1 all, `b` fixed up | 1 | 0.5-60 **hard-coded** | ends at `vertical_rise_m` |
| `ascent` | S1 all | `throttle_min`..1 | 20-400 **hard-coded** | alpha, ascent rate limit |
| `s2_coast` | none, S2 aero | 0 | = `separation_coast_s` | |
| `s2_burn1`, `s2_burn2` | S2 one engine | `throttle_min`..1 | 5-900 **hard-coded** | fairing off between them |
| `flip` | none | 0 | `min_flip_s`-120 (upper **hard-coded**) | return rate limit |
| `boostback` | `boostback/engines` | `throttle_min`..`throttle_max` | XML min/max | rtls only |
| `coast` | none | 0 | 5-1200 **hard-coded** | |
| `entry` | `entry/engines` | as boostback | XML min/max | engines-first alpha |
| `aero` | none | 0 | 5-600 **hard-coded** | engines-first alpha |
| `landing` | `landing/engines` | as boostback | XML min/max | |

## Links, boundary conditions, objective (`Mission.build`)

- **Masses** (`Mission.__init__`): `s1_dry = dry + recovery_hardware` (recovery modes); `s1_end = s1_dry + residual +
  landing_reserve` (recovery modes; `dry + residual` expendable); `s2_wet = dry + propellant + fairing`;
  `stack2 = s2_wet + payload`.
- **Lift-off**: `r = 0`, `v = 0`, `m = s1_dry + s1 propellant + stack2`. `rise` ends at Up = `vertical_rise_m`.
- **Continuity** (`link`): `r`, `v`, `b` equal across every link. Mass continuous except:
  staging (`s2_coast` starts at `stack2`; `flip` starts at `ascent` end mass minus `stack2`) and fairing
  (`s2_burn2` starts `fairing_mass_kg` lighter than `s2_burn1` ends).
- **Fairing jettison**: `0.5 rho V^3 <= fairing_heat_flux_W_m2` at the last column of `s2_burn1` (free-molecular
  flux, not Sutton-Graves). This is what places the `s2_burn1`/`s2_burn2` split.
- **S2 propellant**: end mass of `s2_burn2` >= `dry + residual + payload`.
- **Insertion** at the end of `s2_burn2`, with `v_i = v + w x R`, `r_p = RE + perigee_km` (equatorial radius),
  `v_p` from vis-viva: `abs(R) = r_p`, `abs(v_i) = v_p`, `R.v_i = 0`, `(H.k)/abs(H) = cos(i)`, `H = R x v_i`
  ([decision](decisions/0002-insertion-at-perigee.md)). No circularisation burn.
- **S1 propellant**: expendable: separation mass >= `s1_end` (`s1 residual`). Recovery: touchdown mass >= `s1_end`.
- **Landing**: rtls: final `r` = pad (ENU of `pad_*`). Downrange: final `h = 0`, position free. Final
  `v = -touchdown_speed_m_s * up`; `b.up >= cos(max_landing_tilt_deg)`.
- **Objective**: minimise `-payload/scale_payload` plus smoothing `1e-5 * (sum abs(db)^2 / half-interval + K sum dth^2)`
  (`NLP.add`, [decision](decisions/0007-control-smoothing.md)).

### Sub-problems used for the guess (`Mission.solve`, `Mission.build`)

- **Ascent only**: ascent phases with separation mass fixed to `s1_end + guess_return_propellant_kg` (`fixed MECO`).
- **Return only**: return phases from the fixed separation state and axis, minimising `flip` start mass
  (= return propellant).
- **Joint**: all phases, staging free. Then mesh refinement. See [architecture](architecture.md#solve-sequence-missionsolve).

## Solver (`ocp.NLP.solve`)

IPOPT, exact derivatives. `tol` and `max_iter` from XML. **Hard-coded**: `acceptable_iter` 0, `constr_viol_tol`
1e-7, gradient-based NLP scaling, `max_cpu_time` 600 s; cold start adaptive mu from 0.1; warm start monotone mu from
1e-4 with warm-start bound pushes 1e-5. Anything but `Solve_Succeeded` raises `SolveError` listing the five largest
scaled violations.

**Payload value of a limit** ("payload for +1 %"): `NLP.solve` sums `abs(lambda)` over every constraint whose name
contains `:limit:`, grouped by the text after the last colon (the limit id; the prefix is not parsed);
`Mission._run` multiplies by `scale_payload / 100` (objective is payload/`scale_payload`, relaxation 1 %) and by 2 for `q_alpha` (squared
constraint). For `axial_accel_g` the sum includes the lower bound.

## Mesh refinement and verification (`verify`, `Mission._refine`)

- `verify.interval_errors`: from each optimiser node, integrate one interval with `verify.make_rhs` (DOP853, rtol
  1e-9, atol 1e-6) using controls interpolated quadratically through node, midpoint, node (`verify.control`, `b`
  re-normalised). Error = `max(abs(dr), 10 s * abs(dv))` against the next node.
- `verify.interval_peaks`: peak of every path quantity at 21 points of each interval integrated in the same way.
- `Mission._refine`: intervals above `mesh_tol_m` are split into `clip(ceil((e / 0.3 tol)^0.2), 2, 4)` parts, and
  intervals where a path or angle of attack limit is exceeded by more than `limit_tol_percent` into `clip(ceil((excess / 0.3 tol)^0.5), 2, 4)`
  parts; the larger number counts. Re-solve warm. After `max_refinements` the run fails. The two
  density models differ by up to 0.07 % where limits are active, so a `limit_tol_percent` near that cannot be reached.
- `report.open_loop`: fly all controls from lift-off with `verify.make_rhs`, no corrections, staging and fairing
  masses applied as in `build`; report position and velocity differences at insertion and touchdown.

## Reported quantities (`report.histories`)

Computed after the solve with numpy physics (`Mission.np_rhs`) and exact `us76`, not the NLP splines, so a reported
peak can exceed its limit by a fraction of a percent. Sensed acceleration = `rhs(m) - rhs(m = 1e30)`. Alpha from
`abs(v.b)/V`. Downrange = `RE` times the angle from the site radius towards the insertion point. Return-phase time
restarts at separation. Peaks in `summary.json` are taken along the trajectory (`verify.interval_peaks`), so they can be
slightly above the largest value in `trajectory.csv`. `report.iip` is a drag-free Kepler impact point over a sphere of local radius, without J2.
