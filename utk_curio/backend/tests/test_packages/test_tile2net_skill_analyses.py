"""The analyses the Tile2Net skill shows, run as it shows them.

An agent writes these Python Computation nodes from ``skills/tile2net/SKILL.md``,
so each block has to hold on what a network and the data beside it bring: a line
that touches another between its ends, a label as near to two lines as to one,
and OpenStreetMap's lines beyond the photo. The network here lies where the
skill's walk goes: a sidewalk, a crosswalk from its end, and a path from its
middle.
"""

from __future__ import annotations

import re
import textwrap

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Point, box

from utk_curio.backend.tests._support.tiny_tile2net import PACKAGE

SKILL = PACKAGE / "skills" / "tile2net" / "SKILL.md"

_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.MULTILINE | re.DOTALL)
#: An input chip, ``[!! input_0:coverage !!]``, as a run reads it: the input's part by its key.
_CHIP = re.compile(r"\[!! (input_\d+):(\w+) !!\]")

#: Meters in the area's UTM zone, from the corner the sidewalk and the crosswalk share.
UTM = "EPSG:32616"
CORNER = (446_250, 4_636_950)


def _there(*geometries, crs="EPSG:4326", **columns):
    """*geometries*, drawn in meters from the corner, as a table in *crs*."""
    table = gpd.GeoDataFrame(columns, geometry=list(geometries), crs=UTM)
    return table.set_geometry(table.translate(*CORNER)).to_crs(crs)


def _analysis(holding: str, *inputs):
    """What the skill's one block that holds *holding* returns for *inputs*."""
    blocks = [code for code in _BLOCK.findall(SKILL.read_text(encoding="utf-8")) if holding in code]
    assert len(blocks) == 1, f"{len(blocks)} blocks of the skill hold {holding!r}"
    code = _CHIP.sub(r'\1["\2"]', blocks[0])
    space: dict = {}
    names = ", ".join(f"input_{k}" for k in range(len(inputs)))
    exec(f"def node({names}):\n" + textwrap.indent(code, "    "), space)
    return space["node"](*inputs)


@pytest.fixture
def extraction():
    """What Extract Sidewalks returns, in the parts the analyses read: the
    network on one map tile, and the tile east of it, which no line was drawn from."""
    return {
        "pedestrian_network": _there(
            LineString([(-50, 0), (0, 0)]), LineString([(0, 0), (0, -50)]), LineString([(-25, 0), (-25, 30)]),
            segment_id=["street", "crossing", "path"], f_type=["sidewalk", "crosswalk", "sidewalk"],
            length_m=[50.0, 50.0, 30.0],
        ),
        "coverage": _there(
            box(-60, -60, 60, 60), box(60, -60, 180, 60), crs="EPSG:3857", vectorized_context=[True, False],
        ),
    }


def test_the_length_of_each_kind_of_line(extraction):
    kinds = _analysis('groupby("f_type"', extraction).set_index("f_type")

    assert kinds["length_m"].to_dict() == {"crosswalk": 50.0, "sidewalk": 80.0}
    assert kinds["lines"].to_dict() == {"crosswalk": 1, "sidewalk": 2}


def test_a_line_that_touches_another_midway_joins_its_part(extraction):
    parts = _analysis("connected_components", extraction)

    assert len(parts) == 1
    assert parts["length_m"].iloc[0] == pytest.approx(130, abs=0.1)
    assert (parts["junctions"].iloc[0], parts["dangling_ends"].iloc[0]) == (1, 3)


def test_the_walk_turns_where_lines_touch(extraction):
    """From the path's end to the crosswalk's, over half of the sidewalk."""
    walk = _analysis("shortest_path", extraction)

    assert list(walk["step"]) == [1, 2, 3]
    assert list(walk["length_m"]) == pytest.approx([30, 25, 50], abs=0.1)


def test_openstreetmaps_lines_beyond_the_photo_are_not_missed_ones(extraction):
    """OpenStreetMap has the sidewalk, 2 m beside the network's; a line the
    network lacks, which runs on into the next tile; and one in that tile."""
    osm = _there(
        LineString([(-50, 2), (0, 2)]), LineString([(-40, 45), (100, 45)]), LineString([(80, -50), (80, 0)]),
    )

    only = _analysis('found_by="OpenStreetMap only"', extraction, osm)

    ours, theirs = (only[only["found_by"] == by] for by in ("Tile2Net only", "OpenStreetMap only"))
    assert list(ours["segment_id"]) == ["crossing", "path"]
    # The line the network lacks, up to the edge of the tile lines were drawn from.
    assert list(theirs["length_m"]) == pytest.approx([100], abs=0.5)


def test_a_label_as_near_to_two_lines_counts_on_one(extraction):
    """At a corner the nearest place of both lines is the corner itself."""
    labels = _there(
        Point(5, 5), Point(-35, 3), Point(-35, 45), label_type=["CurbRamp", "Obstacle", "Obstacle"],
    )

    lines = _analysis("sjoin_nearest", extraction, labels).set_index("segment_id")

    assert list(lines.index) == ["street", "crossing", "path"]
    # The corner's label once, the one beside the sidewalk, and none over 10 m away.
    assert lines["CurbRamp"].sum() == 1
    assert lines["Obstacle"].to_dict() == {"street": 1, "crossing": 0, "path": 0}
    assert lines["labels"].sum() == 2
