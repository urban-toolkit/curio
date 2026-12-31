"""Weather's index over polygons: the mean UTCI of each (``utci_zonal_mean``),
which UTCI Zonal Mean calls.
"""

import numpy as np
from rasterstats import zonal_stats

#: What node code calls.
__all__ = ["utci_zonal_mean"]


def utci_zonal_mean(raster, utci, polygons):
    """The mean UTCI of each polygon: a copy of the polygons, with their
    columns, and the mean as ``mean``.

    *raster* is the raster the index was computed from, an open ``rasterio``
    dataset, whose transform, scaled to the grid's shape, places the grid.
    *utci* is UTCI from raster + weather's ``(grid, shape)``, the grid as a
    list of rows and its shape as ``[width, height]``. *polygons* is a
    GeoDataFrame, such as census tracts. They are placed on the raster in its
    CRS, those with no CRS as they are, and handed on in their own. A NaN cell
    counts toward no mean, and a polygon over no cell with a value has none.
    ``rasterstats`` takes the NaN cells as an explicit nodata value, so it
    warns about none of them.
    """
    utci_list = utci[0]
    utci_shape = utci[1]

    grid = np.asarray(utci_list, dtype=float)
    if grid.ndim != 2:
        raise ValueError(
            f"Expected 2D UTCI array, got shape={grid.shape}, ndim={grid.ndim}"
        )

    transform = raster.transform * raster.transform.scale(
        (raster.width / utci_shape[0]),
        (raster.height / utci_shape[1]),
    )

    nodata_value = -999.0
    grid_for_stats = np.where(np.isnan(grid), nodata_value, grid)

    placed = polygons
    if polygons.crs is not None and raster.crs is not None:
        placed = polygons.to_crs(raster.crs)
    joined = zonal_stats(
        placed,
        grid_for_stats,
        stats=["mean"],
        affine=transform,
        nodata=nodata_value,
    )

    out = polygons.copy()
    out["mean"] = np.array([d["mean"] for d in joined], dtype=float)
    return out
