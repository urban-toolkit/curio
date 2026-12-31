"""Find Views: from where, in an area, can such a view be had?

Inputs: what Train View Field gives, the areas or lines to look in, and the
buildings, so that no place lies in one.
Output: places, the best first, with a bearing, a pitch and what the field says
is seen from there. A render pass of an Autark node says what really is.
The Widgets tab sets what to look for and how much of the view it fills, and
from what height. To look for what a brush on a plot of the field's views
picked, add a selection tag there, with view_id as its column, and hand it on
here as brushed.
The inverse query of the neural view field (IEEE TVCG, 2026).
"""
from view_field.search import find_views

return find_views(
    input_0,
    input_1,
    [!! input_2:buildings !!],
    look_for=[!! look_for !!],
    share=[!! share !!],
    conditions=[!! conditions !!],
    heights=[!! heights !!],
    tilt=float([!! tilt !!]),
    count=int([!! count !!]),
    apart=float([!! apart !!]),
    margin=float([!! margin !!]),
    seed=int([!! seed !!]),
)
