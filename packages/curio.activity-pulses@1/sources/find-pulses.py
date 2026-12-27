"""Find Pulses: the places that stand out from what lies around them, and their beats.

Input: a raster with a band for each time step, as Activity Grids gives it.
Output: {"pulses": a row for each place, with its cells and its ranks,
"beats": a row for each place and time step: whether the place is a
significant maximum then, whether it is a maximum at all, and how much goes on}.
The Widgets tab sets how many peaks of a time step count at most, and how far
one has to stand out, as a share of the greatest value.
The second step of Urban Pulse, https://doi.org/10.1109/TVCG.2016.2598585.
"""
from activity_pulses.pulses import find_pulses

return find_pulses(input_0, most=int([!! most !!]), least=float([!! least !!]))
