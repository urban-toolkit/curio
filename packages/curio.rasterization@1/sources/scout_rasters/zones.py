"""A raster under the polygons of a layer: the mean under each
(``zonal_mean``), which Zonal Mean calls with its two inputs. ``rasterstats``
finds each polygon's cells and takes their mean.
"""

import geopandas as gpd
import numpy as np
import rasterio
from rasterstats import zonal_stats

#: What node code calls.
__all__ = ["zonal_mean"]


def zonal_mean(first, second):
    """The mean of a raster's first band under each polygon of a layer: a copy
    of the layer, with its columns, and the mean as ``mean``.

    *first* and *second* are the raster, an open ``rasterio`` dataset, and the
    polygons, a ``GeoDataFrame``, in either order: each is told apart by its
    type, so the node's two input circles take them either way round. One
    that is None, a circle with no edge, is left out, and anything but one
    raster and one GeoDataFrame is refused with the types that came. The
    polygons are placed on the raster in its CRS and handed on in their own,
    or in the raster's when they have none. A cell whose center is in a
    polygon counts toward its mean, a cell with no value never does, and a
    polygon over no cell with a value, or a row with no shape, has a NaN mean.
    """
    raster, polygons = _raster_and_polygons([x for x in (first, second) if x is not None])
    out = polygons.copy()
    if out.crs is None:
        out = out.set_crs(raster.crs)

    shaped = (~(out.geometry.isna() | out.geometry.is_empty)).to_numpy()
    means = np.full(len(out), np.nan)
    if shaped.any():
        # The cells with no value are NaN, and NaN is the nodata value named,
        # so rasterstats leaves them out and warns about none.
        joined = zonal_stats(
            out.geometry[shaped].to_crs(raster.crs),
            raster.read(1, masked=True).astype(float).filled(np.nan),
            stats=["mean"],
            affine=raster.transform,
            nodata=np.nan,
        )
        means[shaped] = np.array([zone["mean"] for zone in joined], dtype=float)
    out["mean"] = means
    return out


def _raster_and_polygons(received):
    """``(raster, polygons)`` among *received*, told apart by type."""
    raster = next((x for x in received if isinstance(x, rasterio.io.DatasetReader)), None)
    polygons = next((x for x in received if isinstance(x, gpd.GeoDataFrame)), None)
    if raster is None or polygons is None:
        raise RuntimeError(
            "Zonal Mean expects a Raster + GeoDataFrame pair. "
            f"Got: {[type(x).__name__ for x in received]}"
        )
    return raster, polygons
