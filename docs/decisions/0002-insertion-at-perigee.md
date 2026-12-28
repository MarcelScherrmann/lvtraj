# 0002 Insertion as radius, speed and zero radial velocity at perigee

**Context.** Constraining perigee and apogee radii is singular for circular orbits (author).

**Decision.** At the end of `s2_burn2`: `abs(R) = r_p`, inertial speed = vis-viva perigee speed, `R.v_i = 0`, plus
inclination (`Mission.build`).

**Consequence.** Well-posed for circular and elliptical targets. Insertion is always at perigee; no circularisation
burn; `r_p` uses the equatorial radius plus `perigee_km`.
