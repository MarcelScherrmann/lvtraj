# 0006 Return guess has a mass jump and a kinematic landing

**Context.** The guessed return propellant rarely matches the burns flown in the guess, and a flown landing burn is
hard to target by simulation.

**Decision.** `Guess.back` starts the entry burn at a mass estimated to land near `s1_end`, leaving a mass jump between
`coast` and `entry`; the landing is constant deceleration to rest, not integrated.

**Consequence.** The return guess is not dynamically consistent; the NLP closes both gaps. Do not "fix" them to make the
guess look better. Source: author, code comments.
