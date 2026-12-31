"""UTCI from raster + weather.

Input: a mean radiant temperature raster on input_0, and the hourly weather
table on input_1, in the columns of UMEP's weather files. Returns
`(grid, shape)`: the Universal Thermal Climate Index of each cell, as a list of
rows, and the grid's `[width, height]`, which UTCI Zonal Mean takes with the
raster.

The Widgets tab sets the hour, the weather table's `it`, whose weather is
used, and how many times its width and height the raster is read at.
"""

from weather_utci import utci_grid

return utci_grid(
    [!! input_0 !!], [!! input_1 !!],
    timestamp=int([!! timestamp !!]),
    upscale_factor=float([!! upscale_factor !!]),
)
