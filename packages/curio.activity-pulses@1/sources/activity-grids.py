"""Activity Grids: how much goes on around each place, at each hour, weekday and month.

Input: what a loading node hands on, {"events": points with a column time, on
the local clock, "area": the shape to cover, with its name and a short name},
or the points alone.
Output: a raster with a band for each time step, such as "hour 14", which Find
Pulses reads and an Autark map draws a band of.
The Widgets tab sets the size of a cell, how far an event reaches, and which
part of the week, the year or the day counts.
The first step of Urban Pulse, https://doi.org/10.1109/TVCG.2016.2598585.
"""
from activity_pulses.grids import activity_grids

return activity_grids(
    input_0,
    cell=float([!! cell !!]),
    reach=float([!! reach !!]),
    only=[!! only !!],
    output_file=curio_output_file,
)
