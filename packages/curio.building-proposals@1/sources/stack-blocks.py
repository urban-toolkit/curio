"""Stack Blocks.

Input: a layer of buildings, such as a Map Editor gives, in which a column
marks the outlines to build on. Returns the layer with one to six blocks in
place of each marked outline, a row for each, and every other building as it
came. An Autark map draws it as buildings.

The Widgets tab gives the blocks from the ground up: their heights in meters,
a first 0 keeping the outline's own, and their widths and depths, in percent
of the outline's box or in meters along its sides.
"""

from building_proposals import stack_blocks

return stack_blocks(
    input_0,
    heights=[!! heights !!],
    widths=[!! widths !!],
    depths=[!! depths !!],
    sizes=[!! sizes !!],
    floor_height=float([!! floor_height !!]),
    floor_area=float([!! floor_area !!]),
    mark_column=[!! mark_column !!],
    id_column=[!! id_column !!],
    height_column=[!! height_column !!],
    base_column=[!! base_column !!],
)
