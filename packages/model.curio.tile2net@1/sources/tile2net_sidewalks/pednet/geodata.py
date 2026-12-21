"""Tile2Net polygon buffering in EPSG:3857. See SOURCE.json."""

import logging

import shapely
from geopandas import GeoDataFrame

__all__ = []

logger = logging.getLogger(__name__)


def unary_multi(gdf: GeoDataFrame) -> GeoDataFrame:
    # handles the errors with multipolygon
    loc = ~gdf.is_valid.values
    # logger.warning(f'Number of invalid geometries: {loc.sum()} out of {len(gdf)}')
    count = loc.sum()
    if count:
        logger.warning(f'Number of invalid geometries: {count} out of {len(gdf)}')
    gdf.loc[loc, gdf.geometry.name] = shapely.make_valid(gdf.geometry.loc[loc])
    result = (
        gdf
        # dissolve overlapping geometries
        .dissolve()
        # explode multipart geometries
        .explode()
    )
    return result


def buffer_union(gdf, buff, simp1, simp2):
    """
    buffer and union the polygons in a GeoDataFrame
    Parameters
    ----------
    gdf: GeoDataFrame
    buff: float
        buffer distance
    simp1: float
        simplification tolerance for the buffer
    simp2: float
        simplification tolerance for the union

    Returns
    -------
    gdf_uni: GeoDataFrame
    """
    gdf.geometry = gdf.geometry.buffer(buff, join_style=2, cap_style=3)
    gdf.geometry = gdf.simplify(simp1)
    gdf_uni = unary_multi(gdf)
    gdf_uni.geometry = gdf_uni.geometry.set_crs(3857)
    gdf_uni.geometry = gdf_uni.geometry.simplify(simp2)
    return gdf_uni


def buffer_union_erode(gdf: GeoDataFrame, buff: float, erode: float, simp1: float, simp2: float, simp3: float):
    """ Buffer, union, erode, simplify the polygons in a GeoDataFrame to create elongated polygons
    Parameters
    ----------
    gdf: GeoDataFrame
        Polygon GeoDataFrame
    buff: float
        buffer distance
    erode: float
        erode distance
    simp1: float
        simplification tolerance for the buffer
    simp2: float
        simplification tolerance for the union
    simp3: float
        simplification tolerance for the final simplification
    Returns
    -------
    gdf_uni: GeoDataFrame
        Transformed GeoDataFrame
    """
    gdf_buff = buffer_union(gdf, buff, simp1, simp2)
    gdf_erode = gdf_buff.copy()
    gdf_erode.geometry = gdf_buff.geometry.buffer(erode, join_style=2, cap_style=3)
    gdf_uni = unary_multi(gdf_erode)
    gdf_uni.geometry = gdf_uni.geometry.set_crs(3857)
    gdf_uni.geometry = gdf_uni.geometry.simplify(simp3)
    gdf_uni = gdf_uni[(gdf_uni.geometry.geom_type == 'MultiPolygon') | (gdf_uni.geometry.geom_type == 'Polygon')]

    return gdf_uni


def geo2geodf(geo_lst: list) -> GeoDataFrame:
    """
    Converts a list of shapely geometries to a GeoDataFrame
    Parameters
    ----------
    geo_lst: list

    Returns
    -------
    gdf: GeoDataFrame

    """
    gdf = GeoDataFrame(geometry=geo_lst)
    return gdf
