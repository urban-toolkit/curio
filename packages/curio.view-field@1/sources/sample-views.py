"""Sample Views: places and directions to look from, all over an area.

Input: the area's buildings, a row for each piece, with its height and
min_height above the ground in metres, or a node's tables with one named
buildings.
Output: points whose third coordinate is the eye's height, each with a bearing
and a pitch. A render pass of an Autark node measures what is seen from each.
The Widgets tab sets how many looks there are, from the open, out of walls and
at a person's height.
The first step of the neural view field (IEEE TVCG, 2026).
"""
from view_field.looks import sample_views

return sample_views(
    [!! input_0:buildings !!],
    spacing=float([!! spacing !!]),
    distance=float([!! distance !!]),
    lowest=float([!! lowest !!]),
    heights=int([!! heights !!]),
    looks=int([!! looks !!]),
    walls=int([!! walls !!]),
    street=int([!! street !!]),
    seed=int([!! seed !!]),
)
