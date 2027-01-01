"""Estimate Views: what is seen from places, or out of windows, as a trained field says.

Inputs: what Train View Field gives; the places: points whose third coordinate
is the eye's height, with a bearing and a pitch, or the windows of a windows
pass of an Autark node, in a table named windows; and the buildings.
Output: the same rows, with a column share_<class> for each class of what is
seen, from 0 to 1. A window counts as the mean of a few points on it. The
Widgets tab sets how many. A place in a building is left out, and a window with
a building right in front of it has no shares.
The direct query of the neural view field (IEEE TVCG, 2026).
"""
from view_field.estimates import estimate_views

return estimate_views(input_0, [!! input_1:windows !!], [!! input_2:buildings !!], points=int([!! points !!]))
