"""Zonal Mean.

Input: a raster, and a layer of polygons such as census tracts, on the node's
two input circles in either order. Returns the polygons with their columns and
`mean`, the mean of the raster's cells under each.
"""

from scout_rasters.zones import zonal_mean

return zonal_mean(input_0, input_1)
