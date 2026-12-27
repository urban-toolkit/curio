"""Write the two hand-made OpenStreetMap extracts that the OpenStreetMap package's tests read.

``plots-north.osm.pbf`` and ``plots-south.osm.pbf`` hold the same plots of
buildings, one at 40 N, 88 W and one at 34 S, 151 E. Each plot is one case of
the rule that the OpenStreetMap Buildings node gives a building's pieces by,
drawn in meters from its own corner, and everything on plot 7 has an id from
700 to 799. The plots are turned by 29 degrees, so that no wall runs along a
meridian, and stand 150 m apart. Corners are kept to seven decimals of a
degree, as OpenStreetMap keeps them, so a part's corner on a wall is up to a
centimeter off it.

    python make_extracts.py [folder]

It needs osmium, pyproj and shapely, which Curio installs with its packages.
``test_openstreetmap_package.py`` holds the committed files to what it writes.
"""
from __future__ import annotations

import sys
from pathlib import Path

import osmium
import pyproj
from shapely.affinity import rotate, translate
from shapely.geometry import Point, Polygon, box

HERE = Path(__file__).resolve().parent
#: Each extract, with its origin in longitude and latitude and its UTM zone.
PLACES = {
    "plots-north.osm.pbf": (-88.0, 40.0, 32616),
    "plots-south.osm.pbf": (151.0, -34.0, 32756),
}
TURN = 29
APART = 150


def outline(shape, **tags):
    return shape, {"building": "yes", **tags}


def part(shape, **tags):
    return shape, {"building:part": "yes", **tags}


#: Each plot's ways, by id: the shape, in meters, and the tags. A tag's ``_``
#: stands for its ``:``, but in ``min_height``, ``min_level`` and ``man_made``.
WAYS = {
    # 1. A part hangs over the neighbor's outline, and a relation lists it with its own building.
    101: outline(box(0, 0, 30, 30), height="90", name="Tower"),
    102: part(box(0, 0, 30, 30), height="90"),
    103: part(box(30, 5, 50, 25), min_height="40", height="80"),
    104: outline(box(30, 0, 70, 30), height="20", name="Neighbor"),
    # 2. The only parts are roofs: one starts at the roof, one 0.8 m under it.
    201: outline(box(0, 0, 40, 40), height="150", building_part="yes"),
    202: part(box(5, 5, 15, 15), min_height="150", height="154"),
    203: part(box(25, 25, 35, 35), min_height="149.2", height="152"),
    # 3. A part describes some of the ground.
    301: outline(box(0, 0, 50, 40), height="40"),
    302: part(box(0, 0, 20, 40), height="120"),
    # 4. The outline is exactly as tall as a part, then 0.1 m from one, then 0.2 m from one.
    401: outline(box(0, 0, 50, 40), height="80"),
    402: part(box(0, 0, 20, 40), height="80"),
    403: part(box(20, 0, 30, 40), height="30"),
    411: outline(box(0, 50, 50, 90), height="80"),
    412: part(box(0, 50, 20, 90), height="80.5"),
    421: outline(box(60, 0, 110, 40), height="80"),
    422: part(box(60, 0, 80, 40), height="80.6"),
    # 5. The outline has no height, and its part has one.
    501: outline(box(0, 0, 50, 40), building_part="yes"),
    502: part(box(0, 0, 20, 40), height="60"),
    # 6. The part has no height: its outline has one, then has none either.
    601: outline(box(0, 0, 30, 30), height="30"),
    602: part(box(0, 0, 10, 30)),
    611: outline(box(50, 0, 80, 30)),
    612: part(box(50, 0, 60, 30)),
    # 7. Two buildings share a wall.
    701: outline(box(0, 0, 20, 20), height="10"),
    702: outline(box(20, 0, 40, 20), height="12"),
    # 8. A courtyard, with a part along one side. The outline is relation 890.
    801: (box(0, 0, 40, 40), {}),
    802: (box(10, 10, 30, 30), {}),
    803: part(box(0, 0, 40, 10), height="35"),
    # 9. Parts with no outline: one with a height, one with none.
    901: part(box(0, 0, 15, 15), height="9"),
    911: part(box(40, 0, 55, 15)),
    # 10. What is left is a rim 1.5 m wide, then a strip 3 m wide.
    1001: outline(box(0, 0, 40, 40), height="50"),
    1002: part(box(1.5, 1.5, 38.5, 38.5), height="70"),
    1011: outline(box(60, 0, 100, 40), height="50"),
    1012: part(box(60, 3, 100, 40), height="70"),
    # 11. A relation calls a part what is tagged as a building. The first such
    # part holds a part itself; the second has no height, and holds one too;
    # the third has no outline beside it.
    1101: outline(box(0, 0, 40, 40)),
    1102: outline(box(0, 0, 25, 40), height="70"),
    1103: part(box(25, 0, 40, 40), height="25"),
    1104: part(box(0, 0, 10, 10), height="5"),
    1121: outline(box(60, 0, 100, 40), height="20"),
    1122: outline(box(60, 0, 80, 40)),
    1123: part(box(60, 0, 70, 40), height="45"),
    1131: outline(box(0, 60, 40, 90), height="44"),
    1132: part(box(10, 60, 30, 90), min_height="44", height="60"),
    # 12. A part lies in a large outline, and its middle and three quarters of it in a small one too.
    1201: outline(box(0, 0, 60, 40), height="30"),
    1202: outline(box(15, 5, 45, 35), height="8"),
    1203: part(box(10, 10, 50, 30), height="45"),
    # 13. A part lies in a small outline that lies in a large one.
    1301: outline(box(0, 0, 60, 40), height="12"),
    1302: outline(box(5, 5, 25, 25), height="20"),
    1303: part(box(5, 5, 15, 25), height="28"),
    # 14. None of these is a building above the ground.
    1401: outline(box(0, 0, 20, 20), height="5", location="underground"),
    1402: outline(box(30, 0, 31, 1), height="6", man_made="pillar"),
    1403: (box(40, 0, 60, 20), {"building": "no", "height": "7"}),
    1404: (box(70, 0, 90, 20), {"building:part": "no", "height": "8"}),
    # 15. Heights by levels, in feet, and as two numbers; a base by levels; names and addresses.
    1501: outline(box(0, 0, 20, 20), building_levels="5", addr_housenumber="12", addr_street="Long Street"),
    1502: outline(box(30, 0, 50, 20), height="33 ft", addr_street="Long Street"),
    1503: outline(box(60, 0, 80, 20), height="4.0;11.6", name="Two numbers", addr_housenumber="16", addr_street="Long Street"),
    1504: outline(box(0, 40, 20, 60), height="0", building_levels="2"),
    1505: outline(box(30, 40, 50, 60), min_level="1", building_levels="3"),
    1506: outline(box(60, 40, 80, 60), min_height="6", height="6"),
    # 16. One relation lists two outlines, neither of them as a part.
    1601: outline(box(0, 0, 20, 20), height="25"),
    1602: outline(box(20, 0, 40, 20), height="28"),
    # 17. A shop of one floor runs across two buildings. A part reaches 2 m out of its outline.
    1701: outline(box(0, 0, 40, 20), height="26"),
    1702: outline(box(40, 0, 60, 20), height="33"),
    1703: part(box(0, 0, 60, 20), building_levels="1"),
    1711: outline(box(0, 40, 40, 60), height="20"),
    1712: part(box(10, 40, 42, 60), height="28"),
}
#: The relations, by id: the members, each with its role, and the tags.
RELATIONS = {
    191: ([(101, "outline"), (102, "part"), (103, "part")], {"type": "building"}),
    # An older relation for the same parts, with no outline.
    192: ([(102, "part"), (103, "part")], {"type": "building"}),
    890: ([(801, "outer"), (802, "inner")], {"type": "multipolygon", "building": "yes", "height": "20"}),
    1191: ([(1101, "outline"), (1102, "part"), (1103, "part"), (1104, "part")], {"type": "building", "name": "Block"}),
    1192: ([(1121, "outline"), (1122, "part"), (1123, "part")], {"type": "building"}),
    1193: ([(1131, "part"), (1132, "part")], {"type": "building"}),
    1691: ([(1601, ""), (1602, "")], {"type": "building", "addr:housenumber": "20", "addr:street": "Long Street"}),
}


def _key(name: str) -> str:
    return name if name in ("min_height", "min_level", "man_made") else name.replace("_", ":")


def _placed(way_id: int, shape: Polygon) -> Polygon:
    """*shape* where its plot stands, five plots a row, turned about the origin."""
    plot = way_id // 100 - 1
    return rotate(translate(shape, APART * (plot % 5), APART * (plot // 5)), TURN, origin=Point(0, 0))


def write_extract(path: Path, place: tuple, ways: dict, relations: dict) -> None:
    """Write *ways* and *relations*, given as ``WAYS`` and ``RELATIONS`` are, to
    *path*, an extract whose plots stand at *place*, one of ``PLACES``."""
    lon, lat, zone = place
    meters = pyproj.Transformer.from_crs(4326, zone, always_xy=True)
    east, north = meters.transform(lon, lat)
    nodes: dict[tuple[float, float], int] = {}
    drawn = {}
    for way_id, (shape, _tags) in ways.items():
        drawn[way_id] = []
        for x, y in _placed(way_id, shape).exterior.coords:
            degrees = meters.transform(east + x, north + y, direction="INVERSE")
            drawn[way_id].append(nodes.setdefault(tuple(round(d, 7) for d in degrees), len(nodes) + 1))

    path.unlink(missing_ok=True)
    header = osmium.io.Header()
    header.set("generator", Path(__file__).name)
    writer = osmium.SimpleWriter(str(path), header=header)
    try:
        for location, node_id in nodes.items():
            writer.add_node(osmium.osm.mutable.Node(id=node_id, location=location))
        for way_id, refs in sorted(drawn.items()):
            tags = {_key(key): value for key, value in ways[way_id][1].items()}
            writer.add_way(osmium.osm.mutable.Way(id=way_id, nodes=refs, tags=tags))
        for relation_id, (members, tags) in sorted(relations.items()):
            members = [("w", ref, role) for ref, role in members]
            writer.add_relation(osmium.osm.mutable.Relation(id=relation_id, members=members, tags=tags))
    finally:
        writer.close()


def write(folder: Path) -> None:
    """Write the two extracts into *folder*."""
    for name, place in PLACES.items():
        write_extract(Path(folder) / name, place, WAYS, RELATIONS)


if __name__ == "__main__":
    write(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
