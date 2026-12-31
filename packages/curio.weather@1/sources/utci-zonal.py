"""UTCI Zonal Mean.

Input, in order: the mean radiant temperature raster on input_0, which places
the grid; UTCI from raster + weather's `(grid, shape)` on input_1; polygons, such
as census tracts, on input_2. Returns the polygons with their columns and
`mean`, the mean UTCI over each.
"""

from weather_zones import utci_zonal_mean

return utci_zonal_mean([!! input_0 !!], [!! input_1 !!], [!! input_2 !!])
