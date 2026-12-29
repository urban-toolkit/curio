"""Sun Steps.

Input: a layer of the place, such as the area to study, or the layers an Autark
node hands on. The sun is taken over the middle of its box, on the clock its
column time_zone names. Returns a row for each step of the hours that count,
day by day: its time, its minutes, and where the sun stands at its middle.

The Widgets tab picks the days, the hours of each day, by the clock or from
sunrise to sunset, and the length of a step.
"""

from sun_steps import sun_steps

return sun_steps(
    input_0,
    period=[!! period !!],
    first_day=[!! first_day !!],
    days=int([!! days !!]),
    hours=[!! hours !!],
    start=[!! start !!],
    length=float([!! length !!]),
    margin=float([!! margin !!]),
    step=float([!! step !!]),
)
