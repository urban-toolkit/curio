"""Pinned Tile2Net PedNet, with in-memory outputs. See SOURCE.json."""

import logging
import math

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiLineString, Point

from .geodata import buffer_union_erode, geo2geodf
from .geometry import (
    clean_deadend_dangles,
    extend_lines,
    get_crosswalk_cnl,
    get_extrapolated_line,
    get_line_sepoints,
    get_shortest,
    recover_centerline,
    remove_false_nodes,
    trim_checkempty,
    wrinkle_remover,
)
from .shapes import Convexity, Corners

__all__ = []


class PedNet:
    """Convert Tile2Net sidewalk and crosswalk polygons into linework."""

    def __init__(self, polygons):
        self.polygons = polygons
        self.sidewalk = _empty_network()
        self.crosswalk = _empty_network()
        self.complete_net = None

    def prepare_class_gdf(self, class_name) -> object:
        """
        Filters the polygon :class:`GeoDataFrame` based on the class label

        Parameters
        ----------
        class_name : str
            the class label, i.e. sidewalk, crosswalk, road

        Returns
        -------
        :class:`GeoDataFrame`
            class specific :class:`GeoDataFrame` in metric projection
        """
        nt = self.polygons[self.polygons.f_type == f'{class_name}'].copy()

        nt.geometry = nt.geometry.to_crs(3857)
        return nt

    def validate_linemerge(self, merged_line):
        # from topojson https://github.com/mattijn/topojson/commit/cdc059bae53f3f5cfe882527e5d34e671f80173e
        """
        Returns
        -------
        list[shapely.geometry.LineString]
            If the linemerge was a MultiLineString, then returns a list of multiple single linestrings
        """

        if not isinstance(merged_line, shapely.geometry.LineString):
            merged_line = [ls for ls in merged_line.geoms]
        else:
            merged_line = [merged_line]
        return merged_line

    def make_longer(self, line, thr):
        """
        Extends a line by a given ratio

        Parameters
        ----------
        line : shapely.LineString
            The LineString to be extended

        thr : float
            ratio of the whole line by which the line is extended (e.g., 2/3)

        Returns
        -------
        shapely.LineString
            The extended line
        """
        lcoord = shapely.get_coordinates(line)
        lcoord = lcoord[-4:] if len(lcoord.shape) == 1 else lcoord[-2:].flatten()
        extended = get_extrapolated_line(lcoord, int(line.length * thr))
        line_checked = self.validate_linemerge(line)
        extended_checked = self.validate_linemerge(extended)
        new_l = MultiLineString(line_checked + extended_checked)
        merged = shapely.ops.linemerge(new_l)
        return merged

    def create_crosswalk(self):
        """
        Create crosswalks centerlines from polygons
        """
        nt_cw = self.prepare_class_gdf('crosswalk')
        if len(nt_cw) > 0:
            cw_lin_geom = []
            nt_cw.geometry = nt_cw.simplify(0.6)
            cw_union = buffer_union_erode(nt_cw, 1, -0.95, 0.6, 0.8,
                                          0.8)  # union, erode, simplify before union, simp
            # after union, simpl after erode
            cw_explode = cw_union.explode().reset_index(drop=True)
            cw_explode = cw_explode[cw_explode.geometry.notna()].reset_index(drop=True)
            for geom, convexity in zip(cw_explode.geometry, Convexity(cw_explode).series):
                if geom.area < 5:
                    continue
                else:
                    # if crosswalks are attached to each other and form a T or U
                    if convexity < 0.8:
                        av_width = 4 * geom.area / geom.length
                        geom_er = geom.buffer(-av_width / 4)
                        if geom_er.geom_type == "MultiPolygon":
                            for g in list(geom_er.geoms):  # shapely 2
                                if g.area > 2:
                                    cnl = recover_centerline(g, 0.3, 1)
                                    tr_line_ = trim_checkempty(cnl, 4.5, 2)
                                    if tr_line_.length < 8:
                                        extended = self.make_longer(tr_line_, 0.8)
                                        extended_line = extend_lines(geo2geodf([extended]),
                                                                     tolerance=8,
                                                                     target=geo2geodf([geom.boundary]), extension=0)
                                        for gi in extended_line.geometry:
                                            cw_lin_geom.append(gi)
                                    else:
                                        cw_lin_geom.append(tr_line_)
                                else:
                                    continue
                        elif geom_er.geom_type == "Polygon":
                            if geom_er.area > 2:
                                cnl = recover_centerline(geom_er, 0.2, 1)
                                tr_line_ = trim_checkempty(cnl, 4.5, 2)
                                if tr_line_.length < 8:
                                    extended = self.make_longer(tr_line_, 0.8)
                                    extended_line = extend_lines(geo2geodf([extended]),
                                                                 target=geo2geodf([geom.boundary]), tolerance=8,
                                                                 extension=0)
                                    for g in extended_line.geometry:
                                        cw_lin_geom.append(g)
                                else:
                                    cw_lin_geom.append(tr_line_)
                            else:
                                continue
                        else:
                            continue
                    else:
                        line = get_crosswalk_cnl(geom)
                        if line.length < 8:
                            extended = self.make_longer(line, 0.8)
                            extended_line = extend_lines(geo2geodf([extended]),
                                                         target=geo2geodf([geom.boundary]), tolerance=8, extension=0)
                            for g in extended_line.geometry:
                                cw_lin_geom.append(g)
                        else:
                            cw_lin_geom.append(line)

            cw_ntw = geo2geodf(cw_lin_geom)
            cw_ntw['f_type'] = 'crosswalk'
            cw_ntw.geometry = cw_ntw.geometry.set_crs(3857)
            smoothed = wrinkle_remover(cw_ntw, 1.3)
            self.crosswalk = smoothed

    def create_lines(self, gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """
        Create centerlines from polygons

        Parameters
        ----------
        gdf : :class:`GeoDataFrame`
            :class:`GeoDataFrame` of polygons

        Returns
        -------
        :class:`GeoDataFrame` | None
            Centerline polygons based on the given polygons, or None if it is not possible

        """
        lin_geom = []
        for geom, corners in zip(gdf.geometry, Corners(gdf, verbose=False).series):
            minpr = 2 * math.sqrt(math.pi * abs(geom.area))
            trim1 = 20
            trim2 = 6
            if geom.area <= 20:  # 45 DC #10 others
                continue
            elif minpr / geom.length > 0.8:
                # it is close to a circle
                # the interpolation distance to be 2/3rd of the minimum circle perimeter
                cl_arg = math.sqrt(geom.area / math.pi) / 4
            else:
                cl_arg = 0.2

            line = recover_centerline(geom, cl_arg, 1)
            if not line.is_empty:
                tr_line_ = trim_checkempty(line, trim1, trim2)
                if corners > 100:
                    tr_line = trim_checkempty(tr_line_, trim1, trim2)
                else:
                    tr_line = tr_line_

            else:
                line_clh = recover_centerline(geom, cl_arg / 2, 1)
                if not line_clh.is_empty:
                    tr_line_ = trim_checkempty(line_clh, trim1, trim2)
                    if corners > 100:
                        tr_line = trim_checkempty(tr_line_, trim1, trim2)
                    else:
                        tr_line = tr_line_
                else:
                    new_line = recover_centerline(geom, 0.1, 0.5)
                    tr_line_ = trim_checkempty(new_line, trim1, trim2)
                    if corners > 100:
                        tr_line = trim_checkempty(tr_line_, trim1, trim2)
                    else:
                        tr_line = tr_line_
            if tr_line.is_empty:
                logging.debug('empty line')
                continue
            else:
                line_tr = tr_line.simplify(1)
                extended_line = extend_lines(geo2geodf([line_tr]),
                                             target=geo2geodf([geom.boundary]), tolerance=6, extension=0)
                lin_geom.append(extended_line)

        if len(lin_geom) > 0:
            ntw = pd.concat(lin_geom)
            smoothed = wrinkle_remover(ntw, 1.5)
            return smoothed
        return None

    def create_sidewalks(self):
        """
        Create sidewalk network

        Returns
        -------
        None
        """
        sw_all = self.prepare_class_gdf('sidewalk')

        if len(sw_all) > 0:
            swntw = self.create_lines(sw_all)
            logging.info('..... creating the processed sidewalk network')
            #
            if swntw is None:
                return
            swntw.geometry = swntw.simplify(0.6)
            sw_modif_uni = gpd.GeoDataFrame(
                geometry=shapely.get_parts(swntw.geometry.union_all()), crs=3857)
            sw_uni_lines = sw_modif_uni.explode()
            sw_uni_lines.reset_index(drop=True, inplace=True)
            sw_uni_lines.geometry = sw_uni_lines.simplify(2)
            sw_uni_lines.dropna(inplace=True)
            sw_uni_line2 = sw_uni_lines.copy()

            try:
                sw_cl1 = clean_deadend_dangles(sw_uni_line2)
                sw_extended = extend_lines(sw_cl1, 10, extension=0)

                sw_cleaned = remove_false_nodes(sw_extended)
                sw_cleaned.reset_index(drop=True, inplace=True)
                sw_cleaned.geometry = sw_cleaned.geometry.set_crs(3857)

                self.sidewalk = sw_cleaned
            except Exception as error:
                # Tile2Net's bare except, but for an interrupt: any failure of
                # the cleanup, UnpairedNetworkNodes among them, keeps the lines.
                logging.getLogger(__name__).warning("PedNet retained unsnapped sidewalks because their cleanup failed: %s", error)
                self.sidewalk = sw_uni_lines

        self.sidewalk['f_type'] = 'sidewalk'

    def convert_whole_poly2line(self):
        """
        Create network from the full polygon dataset
        """
        logging.info('Starting network creation...')

        self.create_sidewalks()
        self.create_crosswalk()

        # connect the crosswalks to the nearest sidewalks
        points = get_line_sepoints(self.crosswalk)

        # Find crosswalk segments with at least one unconnected endpoint.
        inp, res = (
            self.crosswalk.sindex
                .query(geo2geodf(points).geometry, predicate="intersects")
        )
        unique, counts = np.unique(inp, return_counts=True)
        ends = np.unique(res[np.isin(inp, unique[counts == 1])])

        new_geoms_s = []
        new_geoms_e = []
        new_geoms_both = []
        all_connections = []
        # iterate over crosswalk segments that are not connected to other crosswalk segments
        # and add the start and end points to the new_geoms
        pgeom = self.crosswalk.geometry.values
        for line in ends:
            l_coords = shapely.get_coordinates(pgeom[line])

            start = Point(l_coords[0])
            end = Point(l_coords[-1])

            first = list(pgeom.sindex.query(start, predicate="intersects"))
            second = list(pgeom.sindex.query(end, predicate="intersects"))
            first.remove(line)
            second.remove(line)

            if first and not second:
                new_geoms_s.append((line, end))

            elif not first and second:
                new_geoms_e.append((line, start))
            if not first and not second:
                new_geoms_both.append((line, start))
                new_geoms_both.append((line, end))
        # create a dataframe of points
        if len(new_geoms_s) > 0:
            ps = [g[1] for g in new_geoms_s]
            pdfs = gpd.GeoDataFrame(geometry=ps)
            pdfs.set_crs(3857, inplace=True)

            connect_s = get_shortest(self.sidewalk, pdfs, f_type='sidewalk_connection')
            all_connections.append(connect_s)

        if len(new_geoms_e) > 0:
            pe = [g[1] for g in new_geoms_e]
            pdfe = gpd.GeoDataFrame(geometry=pe)
            pdfe.set_crs(3857, inplace=True)

            connect_e = get_shortest(self.sidewalk, pdfe, f_type='sidewalk_connection')
            all_connections.append(connect_e)

        if len(new_geoms_both) > 0:
            pb = [g[1] for g in new_geoms_both]
            pdfb = gpd.GeoDataFrame(geometry=pb)
            pdfb.set_crs(3857, inplace=True)

            connect_b = get_shortest(self.sidewalk, pdfb, f_type='sidewalk_connection')
            all_connections.append(connect_b)
        if len(all_connections) > 1:
            connect = pd.concat(all_connections)
        elif len(all_connections) == 1:
            connect = all_connections[0]
        else:
            connect = []

        segments = [self.crosswalk, self.sidewalk] if isinstance(connect, list) else [self.crosswalk, connect, self.sidewalk]
        combined = pd.concat(segments)

        combined.dropna(inplace=True)
        combined.geometry = combined.geometry.set_crs(3857)
        combined.geometry = combined.geometry.to_crs(4326)
        combined = combined[~combined.geometry.isna()]
        combined.drop_duplicates(subset='geometry', inplace=True)
        combined.reset_index(drop=True, inplace=True)
        self.complete_net = combined
        return combined


def _empty_network():
    return gpd.GeoDataFrame({"f_type": []}, geometry=[], crs=3857)
