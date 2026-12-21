"""Selected Tile2Net topology routines. See SOURCE.json."""

import math
import logging
import operator
from functools import reduce

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, MultiLineString, Point
from shapely import ops

from .geodata import geo2geodf
from .shapes import Convexity

METRIC_CRS = "EPSG:3857"

__all__ = []


def replace_convexhull(gdf, convex=0.8):
    """
    replace the convex polygons with their envelopes
    Args:
        gdf: geopandas geodataframe
        convex:: convexity threshold to filter lines

    Returns:
        geopandas geodataframe
    """
    gdf['convexity'] = Convexity(gdf).series
    gdf.reset_index(drop=True, inplace=True)

    # find the convex polygons
    straights = gdf[gdf.convexity > convex].copy()

    hulls_ = [g.convex_hull for g in straights.geometry]
    if hulls_:
        hulls = pd.Series(hulls_, index=straights.index)
        gdf.loc[straights.index, 'geometry'] = hulls
        gdf.set_geometry('geometry', inplace=True)
        if not gdf.crs:
            gdf.set_crs(METRIC_CRS, inplace=True)
        return gdf

    return gdf


def get_line_sepoints(line_gdf):
    '''Get the start and end points of lines
    '''
    # main idea from https://github.com/pysal/momepy/blob/a8475f620ee2611eb1c8432ce16cb17160602918/momepy/preprocessing.py
    linegeom = line_gdf.geometry.values
    # extract array of coordinates and number per geometry
    coords = shapely.get_coordinates(linegeom)
    # how many geometries are there
    indices = shapely.get_num_coordinates(linegeom)
    # generate a list of start and end coordinates and create point geometries
    edges = [0]
    i = 0
    for ind in indices:
        ix = i + ind
        edges.append(ix - 1)
        edges.append(ix)
        i = ix
    edges = edges[:-1]
    points = vectorize_points(np.unique(coords[edges], axis=0))
    return points


def vectorize_points(lst):
    try:
        return np.apply_along_axis(Point, 1, lst)
    except ValueError:
        return np.array([], dtype=object)


def get_shortest(gdf1, gdf2, f_type: str, max_dist=12):
    nearest_sw_s = gdf1.sindex.nearest(gdf2.geometry, max_distance=max_dist)
    # First subarray of indices contains input geometry indices. (here pdfS)
    # The second subarray of indices contains tree geometry indices. (here sidewalks)

    # pair the start indices
    # (the nearest sidewalk indice, nearest crosswlk points indice)
    indnear = list(zip(nearest_sw_s[0], nearest_sw_s[1]))

    # iterate over the returned indices and draw the shortest line between the two geometries
    new_lines = []
    for k, v in indnear:
        new_lines.append(shapely.shortest_line(gdf1.iloc[v, gdf1.columns.get_loc(gdf1.geometry.name)],
                                               gdf2.iloc[k, gdf2.columns.get_loc(gdf2.geometry.name)]))

    connect = gpd.GeoDataFrame(geometry=new_lines)
    connect.geometry = connect.geometry.set_crs(METRIC_CRS)
    connect['f_type'] = f_type
    return connect


def find_zigzag_lines(ldf):
    lgeom = ldf.geometry.values
    # how many geometries are there
    indices = shapely.get_num_coordinates(lgeom)
    possible_zigzag = np.where(indices > 8)
    return possible_zigzag


def wrinkle_remover(ldf: gpd.GeoDataFrame, trh: float):
    zigzag_ind = find_zigzag_lines(ldf)
    ldf.loc[ldf.index.isin(zigzag_ind[0]), 'geometry'] = \
        ldf.loc[ldf.index.isin(zigzag_ind[0]), 'geometry'].simplify(trh)
    return ldf


def get_extrapolated_line(coords, tolerance, point=False):
    """From Momepy
    Creates a line extrapoled in p1->p2 direction.
    """
    p1 = coords[:2]
    p2 = coords[2:]
    a = p2

    # defining new point based on the vector between existing points
    if p1[0] >= p2[0] and p1[1] >= p2[1]:
        b = (
            p2[0]
            - tolerance
            * math.cos(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
            p2[1]
            - tolerance
            * math.sin(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
        )
    elif p1[0] <= p2[0] and p1[1] >= p2[1]:
        b = (
            p2[0]
            + tolerance
            * math.cos(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
            p2[1]
            - tolerance
            * math.sin(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
        )
    elif p1[0] <= p2[0] and p1[1] <= p2[1]:
        b = (
            p2[0]
            + tolerance
            * math.cos(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
            p2[1]
            + tolerance
            * math.sin(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
        )
    else:
        b = (
            p2[0]
            - tolerance
            * math.cos(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
            p2[1]
            + tolerance
            * math.sin(
                math.atan(
                    math.fabs(p1[1] - p2[1] + 0.000001)
                    / math.fabs(p1[0] - p2[0] + 0.000001)
                )
            ),
        )
    if point:
        return b
    return shapely.LineString([a, b])

def _minimum_rectangle(geometry):
    # GEOS tests the slope of vertical edges while finding the rectangle.
    # Its internal floating-point warning can fire for a valid result.
    with np.errstate(divide="ignore", invalid="ignore"):
        return geometry.minimum_rotated_rectangle



def to_cline(geom: shapely.geometry.Polygon, t: float, simpl: float, **attributes):
    """Create a line from a shapely polygon geometry

    geom: the polygon geometry to create line
    t: the interpolation distance of centerline function,
    this is the maximum distance between two consecutive points on the polygon boundary
    simpl: the threshold to simplify the polygon
    attributes:extra attributes to assign to centerline function
    Return: the shapely geometry of the line
    """

    from centerline.geometry import Centerline

    if geom.area / _minimum_rectangle(geom).area >= 0.68:
        cent = get_crosswalk_cnl(geom)
        return cent
    else:
        cent = Centerline(geom.simplify(simpl), t).geometry
        try:
            line = ops.linemerge(cent)
            return line
        except ValueError:
            return cent


def recover_centerline(geometry, spacing, simplify):
    """Retry narrow Voronoi failures without changing successful Tile2Net cases."""
    from centerline.exceptions import TooFewRidgesError
    from scipy.spatial import QhullError

    try:
        return to_cline(geometry, spacing, simplify)
    except (TooFewRidgesError, QhullError):
        for trial, trial_simplify in ((spacing / 2, simplify / 2), (spacing / 4, simplify / 4), (spacing / 6, 0)):
            try:
                result = to_cline(geometry, trial, trial_simplify)
            except (TooFewRidgesError, QhullError):
                continue
            logging.getLogger(__name__).warning("PedNet retried a centerline with spacing %g instead of %g.", trial, spacing)
            return result
        logging.getLogger(__name__).warning("PedNet used a rectangle centerline after three Voronoi retries.")
        return get_crosswalk_cnl(geometry)


def fill_holes(gs: gpd.GeoSeries, max_area):
    """
    finds holes in the polygons
    Parameters
    ----------
    gs: gpd.GeoSeries
        the GeoSeries of Shapely Polygons to be filled
    max_area: int
        maximum area of holes to be filled

    Returns
    -------
    newgeom: list[shapely.geometry.Polygon]
        list of polygons with holes filled
    """
    newgeom = None
    rings = [i for i in gs["geometry"].interiors]  # List all interior rings
    if len(rings) > 0:  # If there are any rings
        to_fill = [shapely.geometry.Polygon(ring) for ring in rings if
                   shapely.geometry.Polygon(ring).area < max_area]  # List the ones to fill
        if len(to_fill) > 0:  # If there are any to fill
            newgeom = reduce(lambda geom1, geom2: geom1.union(geom2),
                             [gs["geometry"]] + to_fill)  # Union the original geometry with all holes
    if newgeom:

        return newgeom
    else:

        return gs["geometry"]


def trim_lines(line, trh1, trh2):
    # adopted from https://github.com/meliharvey/sidewalkwidths-nyc

    if line.geom_type == 'MultiLineString':
        line_list = []
        for c, linestring in enumerate(line.geoms):

            other_lines = MultiLineString([x for j, x in enumerate(line.geoms) if j != c])

            p0 = Point(linestring.coords[0])
            p1 = Point(linestring.coords[-1])

            is_deadend = False

            if p0.disjoint(other_lines): is_deadend = True
            if p1.disjoint(other_lines): is_deadend = True

            if not is_deadend or linestring.length > trh1:
                line_list.append(linestring)
        return MultiLineString(line_list)

    else:
        if line.length > trh2:
            line = line.simplify(0.5)
            return line
        else:
            return LineString()


def trim_checkempty(line, trim1, trim2):
    line_tr = trim_lines(line, trim1, trim2)
    if line_tr.is_empty:
        line_ = trim_lines(line, trim1 / 2, trim2 / 2)
        if line_.is_empty:
            line__ = trim_lines(line, trim1 / 4, trim2 / 4)
            if not line__.is_empty:
                return line__
            else:
                return line
        else:
            return line_
    else:
        return line_tr


def clean_deadend_dangles(gdf, dang_trh=25, dead_trh=18):
    """Drop short unconnected and dead-end lines using PedNet’s thresholds."""
    df = gdf.reset_index(drop=True).explode().reset_index(drop=True)

    geom = df.geometry.values

    # extract array of coordinates and number per geometry
    coords = shapely.get_coordinates(geom)
    indices = shapely.get_num_coordinates(geom)

    # generate a list of start and end coordinates and create point geometries
    edges = [0]
    i = 0
    for ind in indices:
        ix = i + ind
        edges.append(ix - 1)
        edges.append(ix)
        i = ix
    edges = edges[:-1]
    points = vectorize_points(np.unique(coords[edges], axis=0))

    # query LineString geometry to identify points intersecting 2 geometries
    inp, res = df.sindex.query(geo2geodf(points).geometry, predicate="intersects")
    unique, counts = np.unique(inp, return_counts=True)
    ends = np.unique(res[np.isin(inp, unique[counts == 1])])

    dangles = []
    dangind = []
    deads = []
    deadind = []
    # iterate over cul-de-sac-like segments and attempt to snap them to street network
    for line in ends:

        l_coords = shapely.get_coordinates(geom[line])

        start = Point(l_coords[0])
        end = Point(l_coords[-1])

        first = list(geom.sindex.query(start, predicate="intersects"))
        second = list(geom.sindex.query(end, predicate="intersects"))
        first.remove(line)
        second.remove(line)

        if (first and not second) or (not first and second):
            deads.append(geom[line])
            deadind.append(line)

        if not first and not second:
            dangles.append(geom[line])
            dangind.append(line)

    dang = gpd.GeoDataFrame({0: dangind}, geometry=dangles)
    dea = gpd.GeoDataFrame({0: deadind}, geometry=deads)
    dang.set_crs(METRIC_CRS, inplace=True)
    dea.set_crs(METRIC_CRS, inplace=True)
    drop1 = dang[dang.length < dang_trh][0]
    drop2 = dea[dea.length < dead_trh][0]
    drop_list = set(list(drop1) + list(drop2))

    gdf.drop(drop_list, inplace=True)

    return gdf


class UnpairedNetworkNodes(ValueError):
    """The pinned PedNet routine could not pair degree-two segments."""


def remove_false_nodes(gdf):
    """Wrapper around momepy to remove pygeos dependency.
    Clean topology of existing LineString geometry by removal of nodes of degree 2.
    Returns the original gdf if there's no node of degree 2.
    Parameters
    ----------
    gdf : GeoDataFrame, GeoSeries, array of pygeos geometries
        (Multi)LineString data of street network
    Returns
    -------
    gdf : GeoDataFrame, GeoSeries
    See also
    --------
    momepy.extend_lines
    momepy.close_gaps
    """
    if gdf.empty:
        return gdf
    if isinstance(gdf, (gpd.GeoDataFrame, gpd.GeoSeries)):
        # explode to avoid MultiLineStrings
        # reset index due to the bug in GeoPandas explode
        # if GPD_10:
        #     df = gdf.reset_index(drop=True).explode(ignore_index=True)
        # else:
        df = gdf.reset_index(drop=True).explode().reset_index(drop=True)

        # get underlying pygeos geometry
        geom = df.geometry.values
    else:
        geom = gdf
        df = gpd.GeoSeries(gdf)

    # extract array of coordinates and number per geometry
    coords = shapely.get_coordinates(geom)
    indices = shapely.get_num_coordinates(geom)

    # generate a list of start and end coordinates and create point geometries
    edges = [0]
    i = 0
    for ind in indices:
        ix = i + ind
        edges.append(ix - 1)
        edges.append(ix)
        i = ix
    edges = edges[:-1]
    points = vectorize_points(np.unique(coords[edges], axis=0))
    # query LineString geometry to identify points intersecting 2 geometries
    inp, res = df.sindex.query(geo2geodf(points).geometry, predicate="intersects")
    unique, counts = np.unique(inp, return_counts=True)
    merge = np.unique(res[np.isin(inp, unique[counts == 2])])

    if len(merge) > 0:
        # filter duplications and create a dictionary with indication of components to
        # be merged together
        if len(merge) == 1:
            # Tile2Net's split has zero sections for a single segment.
            raise UnpairedNetworkNodes("PedNet cannot pair all degree-two segments.")
        # The pinned call passes len(merge) / 2 as a float to np.split.
        # NumPy truncates the section count and accepts the extra item when
        # there is an odd number of segments. The first pair in each section
        # is used below, including a section that holds three segments.
        split = np.array_split(merge, len(merge) // 2)
        components = {}
        for component, chunk in enumerate(split):
            components[chunk[0]] = component
            components[chunk[1]] = component

        # iterate through components and create new geometries
        new = []
        for c in set(components.values()):
            keys = []
            for item in components.items():
                if item[1] == c:
                    keys.append(item[0])
            new.append(shapely.line_merge(shapely.union_all(geom[keys])))

        # remove incorrect geometries and append fixed versions
        df = df.drop(merge)
        #  if GPD_10:
        #      final = gpd.GeoSeries(new).explode(ignore_index=True)
        # else:
        final = gpd.GeoSeries(new).explode().reset_index(drop=True)
        if isinstance(gdf, gpd.GeoDataFrame):
            return pd.concat(
                [
                    df,
                    gpd.GeoDataFrame({df.geometry.name: final}, geometry=df.geometry.name, crs=df.crs),
                ],
                ignore_index=True,
            )
        return pd.concat([df, final], ignore_index=True)

    # if there's nothing to fix, return the original dataframe
    return gdf


def get_crosswalk_cnl(geom):

    """
    Creates the centerline of crosswalk polygons which are almost rectangular

    Parameters
    ----------
    geom: shapely Polygon
        The shapely Polygon of the crosswalk

    Returns
    ----------
        shapely.LineString
        The centerline of the crosswalk, connecting the centroids of the two shortest edges

    """
    # if geom.area/_minimum_rectangle(geom).area <= 0.4:
    #     geom_er = geom.buffer(-0.85)
    #     if geom_er.type == "MultiPolygon":
    #         mylines = []

    rec = list(_minimum_rectangle(geom).exterior.coords)
    lin1 = LineString([Point(rec[0]), Point(rec[3])])
    lin2 = LineString([Point(rec[1]), Point(rec[2])])
    lin3 = LineString([Point(rec[0]), Point(rec[1])])
    lin4 = LineString([Point(rec[3]), Point(rec[2])])
    if lin1.length < lin3.length:
        clin1 = lin1.centroid
        clin2 = lin2.centroid
        longest = LineString([Point(clin1), Point(clin2)])
        return longest
    else:
        clin3 = lin3.centroid
        clin4 = lin4.centroid
        longest = LineString([Point(clin3), Point(clin4)])
        return longest


def extend_lines(gdf, tolerance, target=None, barrier=None, extension=0):
    """Extends lines from gdf to itself or target within a set tolerance
    Extends unjoined ends of LineString segments to join with other segments or
    target. If ``target`` is passed, extend lines to target. Otherwise extend
    lines to itself.
    If ``barrier`` is passed, each extended line is checked for intersection
    with ``barrier``. If they intersect, extended line is not returned. This
    can be useful if you don't want to extend street network segments through
    buildings.
    Parameters
    ----------
    gdf : GeoDataFrame
        GeoDataFrame containing LineString geometry
    tolerance : float
        tolerance in snapping (by how much could be each segment
        extended).
    target : GeoDataFrame, GeoSeries
        target geometry to which ``gdf`` gets extended. Has to be
        (Multi)LineString geometry.
    barrier : GeoDataFrame, GeoSeries
        extended line is not used if it intersects barrier
    extension : float
        by how much to extend line beyond the snapped geometry. Useful
        when creating enclosures to avoid floating point imprecision.
    Returns
    -------
    GeoDataFrame
        GeoDataFrame of with extended geometry
    See also
    --------
    momepy.close_gaps
    momepy.remove_false_nodes
    """
    if gdf.empty:
        return gdf

    # explode to avoid MultiLineStrings
    # reset index due to the bug in GeoPandas explode
    # if GPD_10:
    #     df = gdf.reset_index(drop=True).explode(ignore_index=True)
    # else:
    df = gdf.reset_index(drop=True).explode().reset_index(drop=True)

    if target is None:
        target = df
        itself = True
    else:
        itself = False

    # get underlying pygeos geometry
    geom = df.geometry.values

    # extract array of coordinates and number per geometry
    coords = shapely.get_coordinates(geom)
    indices = shapely.get_num_coordinates(geom)

    # generate a list of start and end coordinates and create point geometries
    edges = [0]
    i = 0
    for ind in indices:
        ix = i + ind
        edges.append(ix - 1)
        edges.append(ix)
        i = ix
    edges = edges[:-1]
    points = vectorize_points(np.unique(coords[edges], axis=0))

    # query LineString geometry to identify points intersecting 2 geometries
    inp, res = df.sindex.query(geo2geodf(points).geometry, predicate="intersects")
    unique, counts = np.unique(inp, return_counts=True)
    ends = np.unique(res[np.isin(inp, unique[counts == 1])])

    new_geoms = []
    # iterate over cul-de-sac-like segments and attempt to snap them to street network
    for line in ends:
        l_coords = shapely.get_coordinates(geom[line])

        start = Point(l_coords[0])
        end = Point(l_coords[-1])

        first = list(geom.sindex.query(start, predicate="intersects"))
        second = list(geom.sindex.query(end, predicate="intersects"))
        first.remove(line)
        second.remove(line)

        t = target if not itself else target.drop(line)
        if first and not second:
            snapped = _extend_line(l_coords, t, tolerance)
            if (
                    barrier is not None
                    and barrier.sindex.query(
                shapely.linestrings(snapped), predicate="intersects"
            ).size
                    > 0
            ):
                new_geoms.append(geom[line])
            else:
                if extension == 0:
                    new_geoms.append(shapely.linestrings(snapped))
                else:
                    new_geoms.append(
                        shapely.linestrings(
                            _extend_line(snapped, t, extension, snap=False)
                        )
                    )
        elif not first and second:
            snapped = _extend_line(np.flip(l_coords, axis=0), t, tolerance)
            if (
                    barrier is not None
                    and barrier.sindex.query(
                shapely.linestrings(snapped), predicate="intersects"
            ).size
                    > 0
            ):
                new_geoms.append(geom[line])
            else:
                if extension == 0:
                    new_geoms.append(shapely.linestrings(snapped))
                else:
                    new_geoms.append(
                        shapely.linestrings(
                            _extend_line(snapped, t, extension, snap=False)
                        )
                    )
        elif not first and not second:
            one_side = _extend_line(l_coords, t, tolerance)
            one_side_e = _extend_line(one_side, t, extension, snap=False)
            snapped = _extend_line(np.flip(one_side_e, axis=0), t, tolerance)
            if (
                    barrier is not None
                    and barrier.sindex.query(
                shapely.linestrings(snapped), predicate="intersects"
            ).size
                    > 0
            ):
                new_geoms.append(geom[line])
            else:
                if extension == 0:
                    new_geoms.append(shapely.linestrings(snapped))
                else:
                    new_geoms.append(
                        shapely.linestrings(
                            _extend_line(snapped, t, extension, snap=False)
                        )
                    )

    df.iloc[ends, df.columns.get_loc(df.geometry.name)] = new_geoms
    return df


def _extend_line(coords, target, tolerance, snap=True):
    """
    Extends a line geometry to snap on the target within a tolerance.
    """
    if snap:
        extrapolation = get_extrapolated_line(
            coords[-4:] if len(coords.shape) == 1 else coords[-2:].flatten(),
            tolerance,
        )
        int_idx = target.sindex.query(extrapolation, predicate="intersects")
        intersection = shapely.intersection(
            target.iloc[int_idx].geometry.values, extrapolation
        )
        if intersection.size > 0:
            if len(intersection) > 1:
                distances = {}
                ix = 0
                for p in intersection:
                    distance = shapely.distance(p, Point(coords[-1]))
                    distances[ix] = distance
                    ix = ix + 1
                minimal = min(distances.items(), key=operator.itemgetter(1))[0]
                new_point_coords = shapely.get_coordinates(intersection[minimal])

            else:
                new_point_coords = shapely.get_coordinates(intersection[0])
            coo = np.append(coords, new_point_coords)
            new = np.reshape(coo, (int(len(coo) / 2), 2))

            return new
        return coords

    extrapolation = get_extrapolated_line(
        coords[-4:] if len(coords.shape) == 1 else coords[-2:].flatten(),
        tolerance,
        point=True,
    )
    return np.vstack([coords, extrapolation])
