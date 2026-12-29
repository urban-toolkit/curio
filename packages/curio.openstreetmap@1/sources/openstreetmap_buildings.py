"""The buildings of an OpenStreetMap extract, one id for each.

OpenStreetMap draws a building as an *outline*, tagged ``building``, and can
draw *parts* of it too, tagged ``building:part``, each with a height of its
own: a tower, its podium, a roof on top. The outline lies under its parts, and
only the extract says whose a part is: a relation of type ``building`` lists
it, or an outline holds it. :func:`read_buildings`, which the OpenStreetMap
Buildings node calls, gives each building as its parts and what they leave of
its outline:

- **Whose part.** A part belongs to the outline of the relation that lists it,
  wherever that outline is, else to the smallest outline that holds it,
  ``HOLDS`` of it or more. What a relation lists as a part beside an outline is
  a part too when it is tagged ``building``. A part with no outline, such as a
  shop across two buildings, is a building of its own.
- **What a part describes.** The ground under it, when it has a height and
  starts below the outline's roof. One that starts at most ``ON_THE_ROOF``
  below the roof stands on the building.
- **What the outline keeps.** The ground that no part of its own describes, at
  the outline's own height. Strips narrower than ``STRIP`` go: they are how the
  shapes were drawn. An outline with nothing left goes too.
- **An outline with no height** keeps that ground with no height. So does one
  as tall as a part that describes it, within ``SAME_HEIGHT``: that height is
  the part's.
- **A part with no height** goes: its ground stays its outline's.

A height that OpenStreetMap does not give is left empty, for the next node to
decide. osmium reads the extract and puts OpenStreetMap's shapes together.
"""

import math
import os
import re

import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import shapely

#: What node code calls.
__all__ = ["read_buildings"]

#: The share of a part that lies in an outline that holds it: parts are drawn a little over their outline.
HOLDS = 0.9
#: How far below its outline's roof a part may start, in meters, and still stand on it.
ON_THE_ROOF = 1.0
#: How far apart two heights may be, in meters, and still be the same height: one may be rounded to a whole meter.
SAME_HEIGHT = 0.5
#: The narrowest ground an outline keeps, in meters.
STRIP = 2.0
#: Meters to a level, as an Autark map counts a building's levels.
LEVEL = 3.4

#: The columns a row has.
COLUMNS = ["building_id", "osm_type", "osm_id", "name", "height", "min_height", "height_from", "geometry"]
#: OpenStreetMap's own grid, in degrees: about a centimeter.
GRID = 1e-7
#: OpenStreetMap's word for the kind of each member of a relation that has a shape.
KINDS = {"w": "way", "r": "relation"}

_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
_LENGTH = re.compile(rf"({_NUMBER})\s*(m|metres?|meters?|km|mi|nmi|ft)?", re.ASCII | re.IGNORECASE)
_FEET_INCHES = re.compile(r"(?:(\d+(?:\.\d+)?)\s*')?\s*(?:(\d+(?:\.\d+)?)\s*\")?", re.ASCII)
_COUNT = re.compile(_NUMBER, re.ASCII)
#: Meters in a unit other than the meter, which is written in several ways.
_UNITS = {"km": 1000, "mi": 1609.344, "nmi": 1852, "ft": 0.3048}


def read_buildings(extract, bounds=None):
    """The buildings of an OpenStreetMap extract, as a GeoDataFrame of their
    pieces in longitude and latitude, with one ``building_id`` for each
    building and each piece's height and base in meters above the ground.

    *extract* is the path of an ``.osm.pbf`` file, or the one row
    ``curio_load_collection`` gives of a collection that holds it. *bounds*,
    ``(west, south, east, north)`` in degrees, keeps the buildings that reach
    into that box, each of them whole; None or empty keeps every building.

    A piece is a part of a building, or what is left of its outline where no
    part of its own describes the ground. Each has a row:

    - ``building_id``, the same for every piece of a building and at every
      run: ``relation/<id>`` of the building relation that lists its outline,
      else the outline's own, ``way/<id>`` or ``relation/<id>``;
    - ``osm_type`` (``way`` or ``relation``) and ``osm_id``, what OpenStreetMap
      draws the piece as, which no other row has;
    - ``name``, the building's, else its address;
    - ``height`` and ``min_height``, its top and its base. ``height`` is empty
      where OpenStreetMap gives none, or none that is the piece's own;
    - ``height_from``, ``mapped`` for a height OpenStreetMap gives, ``levels``
      for one counted from its levels, 3.4 m each, and empty with no height.

    Pillars, and what lies under the ground, are left out. So is a shape whose
    edges cross or are not all in the extract, and the run names it. The run
    also prints how many buildings and pieces it gives, and how many have no
    height. An Autark map draws the rows as buildings.
    """
    box = _box(bounds)
    drawn, listed, relations = _read(_file(extract))
    if drawn.empty:
        raise ValueError("The extract holds no buildings.")
    drawn["owner"] = _owners(drawn, listed)
    _name_buildings(drawn, listed, relations)
    meters = drawn.estimate_utm_crs()
    if box is not None:
        # A building comes whole, and as it does without the box.
        reached = drawn.loc[drawn.intersects(box), "building_id"]
        drawn = drawn[drawn["building_id"].isin(reached)].copy()
        if drawn.empty:
            raise ValueError("No building of the extract reaches into the box that bounds gives.")

    rows = _pieces(drawn, meters).sort_values(["building_id", "osm_type", "osm_id"], ignore_index=True)[COLUMNS]
    for column in ("name", "height_from"):
        rows[column] = rows[column].where(rows[column] != "")
    # In __dict__: pandas warns of an attribute it takes for a column.
    rows.__dict__["metadata"] = {"layerType": "buildings"}
    print(f"Buildings: {rows['building_id'].nunique():,}. Pieces: {len(rows):,}. "
          f"Pieces with no height: {rows['height'].isna().sum():,}.")
    return rows


def _file(extract):
    """The path *extract* gives: itself, or that of the one file of a collection's rows."""
    if isinstance(extract, pd.DataFrame):
        if len(extract) != 1:
            raise ValueError(f"The collection gives {len(extract)} files, and an extract is one: keep its row alone.")
        extract = extract["path"].iloc[0]
    if not extract:
        raise ValueError("No extract is named. Write the path of an OpenStreetMap extract, an .osm.pbf file.")
    if not os.path.isfile(extract):
        raise FileNotFoundError(f"There is no extract at {extract}.")
    return str(extract)


def _box(bounds):
    """*bounds* as a shape in longitude and latitude; None when there are none."""
    if bounds is None or len(bounds) == 0:
        return None
    if len(bounds) == 4:
        west, south, east, north = bounds
        if -180 <= west < east <= 180 and -90 <= south < north <= 90:
            return shapely.box(west, south, east, north)
    raise ValueError("bounds is four numbers in degrees: west, south, east and north, in that order.")


# What the extract holds --------------------------------------------------------------


def _read(path):
    """``(drawn, listed, relations)`` of the extract at *path*.

    *drawn* has a row for each shape tagged as a building or as a part of one,
    by type and id, with its height and base. *listed* gives the building
    relations that list a shape, by its type and id, each with the role it has
    there. *relations* gives each building relation's name and address."""
    relations, listed = {}, {}
    of_buildings = osmium.filter.TagFilter(("type", "building"))
    for relation in osmium.FileProcessor(path, osmium.osm.RELATION).with_filter(of_buildings):
        relations[relation.id] = _names(relation.tags)
        for member in relation.members:
            if member.type in KINDS:
                listed.setdefault((KINDS[member.type], member.ref), []).append((relation.id, member.role))

    tagged = osmium.filter.KeyFilter("building", "building:part")
    kinds = osmium.filter.EntityFilter(osmium.osm.WAY | osmium.osm.RELATION | osmium.osm.AREA)
    to_wkb = osmium.geom.WKBFactory().create_multipolygon
    rows, shapes, areas, made = [], [], set(), set()
    for thing in osmium.FileProcessor(path).with_areas(tagged).with_filter(kinds).with_filter(tagged):
        tags = thing.tags
        outline = tags.get("building", "no") != "no"
        if not outline and tags.get("building:part", "no") == "no":
            continue
        if tags.get("location") == "underground" or tags.get("man_made") == "pillar":
            continue
        if not thing.is_area():
            # What osmium makes an area of, where the extract holds all of it.
            if thing.is_way() and thing.is_closed() or tags.get("type") == "multipolygon":
                areas.add(("way" if thing.is_way() else "relation", thing.id))
            continue
        key = ("way" if thing.from_way() else "relation", thing.orig_id())
        try:
            shapes.append(to_wkb(thing))
        except RuntimeError:  # its edges cross, or do not close
            continue
        made.add(key)
        rows.append((*key, outline, *_names(tags), *_heights(tags)))
    lost = [f"{kind}/{number}" for kind, number in sorted(areas - made)]
    if lost:
        more = f" and {len(lost) - 10:,} more" if len(lost) > 10 else ""
        print(f"Left out, since their edges cross or are not all in the extract: {', '.join(lost[:10])}{more}.")

    shapes = shapely.from_wkb(shapes)
    crossed, single = ~shapely.is_valid(shapes), shapely.get_num_geometries(shapes) == 1
    shapes[single] = shapely.get_geometry(shapes[single], 0)
    shapes[crossed] = shapely.make_valid(shapes[crossed], method="structure", keep_collapsed=False)
    columns = ["osm_type", "osm_id", "outline", "name", "address", "height", "min_height", "height_from"]
    drawn = gpd.GeoDataFrame(pd.DataFrame(rows, columns=columns), geometry=shapes, crs="EPSG:4326")
    return drawn.sort_values(["osm_type", "osm_id"], ignore_index=True), listed, relations


def _names(tags):
    """``(name, address)`` that *tags* give, each empty when they give none."""
    number, street = tags.get("addr:housenumber"), tags.get("addr:street")
    return tags.get("name", ""), f"{number} {street}" if number and street else ""


def _heights(tags):
    """``(height, min_height, height_from)`` that *tags* give, in meters above
    the ground, read as an Autark map reads them: from the first tag that holds
    a number above 0. The height is NaN, from nowhere, when none does or when
    it is not above the base. The base is the ground when no tag gives one."""
    def first(*values):
        return next((value for value in values if value and value > 0), 0.0)

    mapped = first(_length(tags.get("height")), _length(tags.get("building:height")))
    height = mapped or first(_levels(tags.get("levels")), _levels(tags.get("building:levels")))
    base = first(_length(tags.get("min_height")), _levels(tags.get("min_level")), _levels(tags.get("building:min_level")))
    if height <= base:
        return math.nan, base, ""
    return height, base, "mapped" if mapped else "levels"


def _length(text):
    """*text*, a tag's value, in meters: a number, alone or with its unit, or
    feet and inches. None for any other, as for Curio's other loaders of
    OpenStreetMap."""
    text = (text or "").strip()
    found, factor = _LENGTH.fullmatch(text), 1
    if found:
        factor = _UNITS.get((found[2] or "m").lower(), 1)
        meters = float(found[1]) * factor
    else:
        found = _FEET_INCHES.fullmatch(text)
        if not found or not any(found.groups()):
            return None
        factor = _UNITS["ft"]
        meters = (float(found[1] or 0) + float(found[2] or 0) / 12) * factor
    if not math.isfinite(meters):
        return None
    return meters if factor == 1 else round(meters, 2)


def _levels(text):
    """*text*, a tag's count of levels, in meters; None when it is no number alone."""
    found = _COUNT.fullmatch((text or "").strip())
    meters = float(found[0]) * LEVEL if found else math.inf
    return round(meters, 2) if math.isfinite(meters) else None


# Whose part is whose -----------------------------------------------------------------


def _owners(drawn, listed):
    """For each row of *drawn*, the row of the outline it is a part of, -1 for none."""
    shapes, outline = drawn.geometry.to_numpy(), drawn["outline"].to_numpy()
    listings = [listed.get(key, []) for key in zip(drawn["osm_type"], drawn["osm_id"])]
    # The outlines each relation lists, and those of them no relation calls a part.
    lists, heads = {}, {}
    for row in np.flatnonzero(outline):
        a_part = any(role == "part" for _relation, role in listings[row])
        for relation, _role in listings[row]:
            lists.setdefault(relation, []).append(row)
            if not a_part:
                heads.setdefault(relation, []).append(row)
    # A part may be of any outline its relations list. An outline is a part
    # only where a relation calls it one, of an outline that is none itself.
    of_relation = [
        [o for relation, role in listing if role == "part" for o in heads.get(relation, [])] if outline[row]
        else [o for relation, _role in listing for o in lists.get(relation, [])]
        for row, listing in enumerate(listings)
    ]

    # Square degrees: they compare shapes that lie in one place.
    size = shapely.area(shapes)
    seeking = np.array([row for row, found in enumerate(of_relation) if found or not outline[row]], dtype=int)
    at, on = shapely.STRtree(shapes[outline]).query(shapes[seeking], predicate="intersects")
    rows, on = seeking[at], np.flatnonzero(outline)[on]
    # How much of each part lies in each outline, counted up to what holds it.
    inside = np.minimum(shapely.area(shapely.intersection(shapes[rows], shapes[on])) / size[rows], HOLDS).round(3)
    shares = {}
    for row, o, share in zip(rows, on, inside):
        shares.setdefault(row, {})[o] = share

    owner = np.full(len(drawn), -1)
    for row in seeking:
        share = shares.get(row, {})
        among = of_relation[row] or [o for o in share if share[o] == HOLDS]
        if among:
            # Where most of it lies; of several that hold it, the smallest; of two as large, the one that is a part.
            owner[row] = min(among, key=lambda o: (-share.get(o, 0), round(size[o] / size[row], 3), not of_relation[o], o))
    # A part with no height goes, and what it owns goes to its outline.
    for row in np.flatnonzero(outline & (owner >= 0) & drawn["height"].isna().to_numpy()):
        owner[owner == row] = owner[row]
    return owner


def _name_buildings(drawn, listed, relations):
    """Give each row of *drawn* its ``building_id``, from its outline's
    relation, else its outline, and its building's name, else its address."""
    outline = np.where(drawn["owner"] < 0, drawn.index, drawn["owner"])
    outline = outline[outline]
    keys = list(zip(drawn["osm_type"], drawn["osm_id"]))
    names, addresses = drawn["name"].tolist(), drawn["address"].tolist()
    ids, called = [], []
    for row, of in enumerate(outline):
        relation = min((relation for relation, _role in listed.get(keys[of], [])), default=None)
        ids.append(f"relation/{relation}" if relation is not None else "{}/{}".format(*keys[of]))
        name, address = relations.get(relation, ("", ""))
        called.append(names[of] or name or names[row] or addresses[of] or address or addresses[row])
    drawn["building_id"], drawn["name"] = ids, called


# What the outlines keep --------------------------------------------------------------


def _pieces(drawn, meters):
    """The rows of *drawn* that its buildings are handed on as: their parts
    with a height, and what those leave of their outlines, measured in
    *meters*, a coordinate system."""
    part, known = drawn["owner"] >= 0, drawn["height"].notna()
    roof = drawn["height"].reindex(drawn["owner"]).set_axis(drawn.index)
    # Every part with a height starts below a roof whose height is not known.
    describes = part & known & ~((roof - drawn["min_height"]).round(2) <= ON_THE_ROOF)
    as_tall = drawn.loc[describes & ((roof - drawn["height"]).abs().round(2) <= SAME_HEIGHT), "owner"]

    flat = drawn[["owner", "geometry"]].to_crs(meters)
    described = flat[describes].dissolve("owner").geometry
    left = flat.geometry[described.index].difference(described)
    wide = left.buffer(-STRIP / 2, join_style="mitre").buffer(STRIP / 2, join_style="mitre").intersection(left)
    wide = wide.explode()
    wide = wide[(wide.geom_type == "Polygon") & (wide.area >= 1)]
    # Back on OpenStreetMap's grid, a corner that did not move is the corner it was.
    kept = wide.to_frame("geometry").dissolve(level=0).geometry.to_crs(drawn.crs).set_precision(GRID)

    gone = (part & ~known) | drawn.index.isin(described.index.difference(kept.index))
    drawn.loc[kept.index, "geometry"] = kept
    drawn.loc[as_tall.unique(), ["height", "height_from"]] = [math.nan, ""]
    return drawn[~gone]
