"""Example 46, where to build in Manhattan and what a tower would take: its Python nodes run as the sandbox runs them, and
what Autark's page of Urbane, the original it is compared with, gives for the same data.

``urbane/`` holds the original's own data and answers. They were recorded once, on an NVIDIA H100, from the page's own
modules (``usecases/src/urbane`` of urban-toolkit/autark at 12fb678011d) on its own files for Manhattan. Shapes are in its
system, EPSG:3395, on the grid of 1 cm that its database keeps:

- ``areas``, ``points`` and ``streets``: eight neighborhoods around the site, with every point and every piece of street
  near them; ``sky`` counts the pixels of 4,096 that no building covers;
- ``neighborhoods`` and ``district``: what it counts in all 38 neighborhoods, and around the 326 buildings of the
  Financial District, with their scores, every measure at a weight of 1/8;
- ``scene``: the buildings around One World Trade Center (``around``), the landmark, where it looks from (``eyes``,
  ``places``), the streets near the site (``pieces``) and the three designs it built there, as rows a piece each;
- ``views`` and ``sky``: how many of 288 looks from the landmark show each building, and how many of their pixels it fills,
  and the sky over each piece, before and after each design, and with the lot cleared (``demolished``).

The page takes the units of EPSG:3395 for meters, so ``original`` declares them so: the comparison changes loading alone.

The other city is São Paulo: ``sao-paulo-republica.osm.pbf`` is the blocks around Praça da República, one of its densest
parts, 897 buildings on 660 by 660 m, as OpenStreetMap had them on 2026-12-30 (© OpenStreetMap contributors, ODbL). It is cut
by the functions of ``scripts/build_example_pbfs.py``, without the points that stand alone.
"""
from __future__ import annotations

import contextlib
import json
import tempfile
import textwrap
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
EXAMPLE = REPO / "docs" / "examples" / "46-manhattan-new-towers.json"
SMALL = REPO / "docs" / "examples" / "dataflows" / "streets-and-their-sky.json"
FLOW, SMALL_FLOW = (json.loads(path.read_text(encoding="utf-8"))["dataflow"] for path in (EXAMPLE, SMALL))
NODES, SMALL_NODES = ({node["id"]: node for node in flow["nodes"]} for flow in (FLOW, SMALL_FLOW))
ORIGINAL = Path(__file__).with_name("urbane")
#: The original's kinds of points, in its order.
KINDS = ("arrest", "new_building", "noise", "restaurants", "school", "subway", "tree")
#: What its database leaves out, which no rule of the page explains: 3 of the 8,988 restaurants.
RESTAURANTS_LEFT_OUT = {"MN0101": 1, "MN0401": 2}
#: The site, a group of six touching buildings that the page takes for one, and the four things it does there.
SITE, DESIGNS = "278033585", ("opens", "wide", "slender", "demolished")
#: A zone of UTM, whose units are meters: what the page takes its own for.
METERS = 32618
SAO_PAULO = ORIGINAL / "sao-paulo-republica.osm.pbf"
#: The module that each package of the dataflows' nodes gives their code.
MODULES = {"curio.openstreetmap": "openstreetmap_buildings", "curio.building-proposals": "building_proposals"}


@lru_cache(maxsize=None)
def original(name: str):
    """A recorded table, one with shapes in meters of the page's own."""
    import geopandas as gpd
    import pandas as pd

    path = ORIGINAL / f"{name}.parquet"
    if name in ("neighborhoods", "district", "views", "sky"):
        return pd.read_parquet(path)
    return gpd.read_parquet(path).set_crs(METERS, allow_override=True)


def feeds(flow: dict, node_id: str) -> list[str]:
    """What each circle of a node brings, from the top."""
    return [edge["source"] for edge in flow["edges"] if edge["target"] == node_id and edge.get("type") != "Interaction"]


@contextlib.contextmanager
def _with_its_module(node_type: str):
    """While open, a package's node can import its module, staged as for a run."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    package = node_type.partition("/")[0]
    if package not in MODULES:
        yield
        return
    with tempfile.TemporaryDirectory() as folder:
        staged = stage_package_modules({"root": str(REPO / "packages" / f"{package}@1" / "sources"), "names": [MODULES[package]]}, folder)
        with importable(str(Path(folder) / staged["root"]), staged["names"]):
            yield


def run(node: dict, *inputs, output_file=None, **values):
    """What a Python node returns for *inputs*, its widgets set to *values*. A menu that follows the data takes any text."""
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    held = node["metadata"].get("widgets") or []
    assert set(values) <= {widget["name"] for widget in held}, (node["id"], sorted(values))
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else dict(widget) for widget in held]
    slots = list(range(len(inputs)))
    code = resolve_code_references(node["content"], widgets, "python", slots)
    names = {"curio_layer": curio_layer, "curio_edit_features": edit_features, "curio_output_file": output_file}
    value = None if not inputs else inputs[0] if len(inputs) == 1 else list(inputs)
    with _with_its_module(node["type"]):
        return call_as_node(textwrap.indent(code, "    "), names, value, slots)


def of_the_original() -> dict:
    """The original's data as *Manhattan's neighborhoods and points* hands on this port's: its areas, points and measures."""
    import pandas as pd

    better = {"arrest": "less", "noise": "less"}
    measures = pd.DataFrame([{"kind": kind, "label": kind, "unit": "", "how": "count", "better": better.get(kind, "more")} for kind in KINDS])
    return {"areas": original("areas"), "points": original("points").assign(value=float("nan")), "measures": measures}


def streets_of_the_original():
    streets = original("streets")
    return streets.assign(piece_id=range(len(streets)), name=None, sky=streets["sky"] / 4096)


@lru_cache(maxsize=None)
def no_points_of_ones_own() -> dict:
    """What *Own points* hands on as it opens, with no file."""
    return run(NODES["own-points"])
