"""The layers a map draws without autk-db are the ones autk-db would hand it.

A map that only draws its node's input goes without the database in the
browser when autk-db would hand each layer back as it is
(``adapters/node/autkDrawnDirectly.ts`` ``whyDatabase``, in the frontend's
``src/``). The run reads its layers from ``adapters/node/autkLayersInMemory.ts``
then, which answers what autk-grammar asks autk-db.

Each test loads the same layers both ways in the sandbox's Node, through
autk-grammar's own data adapter: into autk-db, with the DuckDB extension Curio
ships, and into that module, which Node runs as it is written. A shipped layer
of each kind goes beside made-up ones with the cases it has none of. The last
test holds what autk-db does to the layers after the first, which the rule
leaves to it.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from utk_curio.sandbox.util.node_runtime import node_modules_dir, resolve_pkg_entry_url

REPO_ROOT = Path(__file__).resolve().parents[3]
IN_MEMORY = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/adapters/node/autkLayersInMemory.ts"

#: How far apart, in meters, the two ways may put a corner: autk-db puts each
#: on a grid of 1 cm, the other leaves it where it lies.
A_CENTIMETER = 0.01

#: A shipped layer of each kind: the outlines of the areas for the lines.
SHIPPED = {
    "lines": "datasets/data.cityofchicago.neighborhoods@1/data/neighborhoods.geojson",
    "points": "datasets/data.sideseeing.west-loop-corners@1/data/corners.geojson",
    "areas": "datasets/data.usgs.quad-cities-waterways@1/data/waterways.geojson",
    "buildings": "datasets/data.scout.loop-buildings@1/data/loop-buildings.geojson",
}

#: Run as ``node both_ways.mjs <what to do> <its settings, as JSON>``: loads
#: layers both ways and prints what came out as one JSON line.
_BOTH_WAYS = r"""
import { readFileSync } from "node:fs";

const [task, settings] = process.argv.slice(2);
const { packages, inMemory, shipped } = JSON.parse(settings);
const [{ AutkDb }, core, { createDataAdapter }, { LayersInMemory }] = await Promise.all(
  [packages.db, packages.core, packages.data, inMemory].map((url) => import(url)));

// A place in Chicago so many meters east and north of one, about.
const at = (east, north, ...up) => [-87.64 + east / 82800, 41.88 + north / 111100, ...up];
const line = (...corners) => ({ type: "LineString", coordinates: corners });
const box = (x, y, w, h) => [at(x, y), at(x + w, y), at(x + w, y + h), at(x, y + h), at(x, y)];
const area = (...rings) => ({ type: "Polygon", coordinates: rings });
const point = (...corner) => ({ type: "Point", coordinates: corner });
const parts = (...geometries) => ({ type: "GeometryCollection", geometries });
const EMPTY = parts();
/** Rows of these shapes, each marked with its place, with a value of each kind and a property that is only some rows'. */
const rows = (...shapes) => shapes.map((geometry, row) => ({
  type: "Feature", geometry,
  properties: { row, name: `Straße "${row}"`, share: row * 1.1, none: null, yes: row % 2 === 0, list: [1, { a: null }], tiny: -1e-9, text: "", height: 10 + row },
}));

const CASES = {
  lines: {
    plain: rows(line(at(0, 0), at(5, 30), at(0, 60)), line(at(10, 0), at(15, 30)), line(at(20, 0), at(25, 30))),
    "rows with no shape": rows(line(at(0, 0), at(9, 9)), EMPTY, line(at(5, 0), at(9, 2)), EMPTY),
    "heights of their own": rows(line(at(0, 0, 12.5), at(9, 9, 14)), line(at(20, 0, 1), at(9, 30, -4))),
    "several lines in one row": rows({ type: "MultiLineString", coordinates: [[at(0, 0), at(4, 4)], [at(10, 0), at(14, 4), at(18, 0)]] }, parts(line(at(0, 20), at(4, 24)), line(at(8, 20), at(12, 24)))),
    "a ring, and a line across itself": rows(line(...box(10, 0, 5, 5)), line(at(0, 0), at(10, 10), at(10, 0), at(0, 10))),
  },
  points: {
    plain: rows(point(...at(0, 0)), point(...at(10, 1)), point(...at(20, 2))),
    "rows with no shape": rows(point(...at(0, 0)), EMPTY, point(...at(5, 5))),
    "heights of their own": rows(point(...at(0, 0, 12.5)), point(...at(9, 9, 3))),
    "several points in one row, and two in one place": rows({ type: "MultiPoint", coordinates: [at(0, 0), at(4, 4)] }, point(...at(9, 9)), point(...at(9, 9))),
  },
  areas: {
    plain: rows(area(box(0, 0, 8, 8)), area(box(10, 0, 8, 8)), area(box(20, 0, 8, 8))),
    "rows with no shape": rows(area(box(0, 0, 8, 8)), EMPTY, area(box(10, 0, 8, 8))),
    "heights of their own": rows(area(box(0, 0, 8, 8).map((corner) => [...corner, 7]))),
    "several areas in one row, one with a hole": rows({ type: "MultiPolygon", coordinates: [[box(0, 0, 8, 8), box(2, 2, 3, 3).reverse()], [box(20, 0, 8, 8)]] }, parts(area(box(0, 20, 8, 8)), area(box(20, 20, 8, 8)))),
    "one over the other, and one the other way round": rows(area(box(0, 0, 8, 8).reverse()), area(box(4, 4, 8, 8))),
  },
};
CASES.buildings = CASES.areas;
/** What autk-db refuses a whole layer for, though each has a shape a map can draw, or does without. */
const REFUSED = {
  "a line of a millimeter": { features: rows(line(at(0, 0), at(9, 9)), line(at(3, 3), at(3.001, 3)), line(at(5, 0), at(9, 2))) },
  "an area across itself": { features: rows(area([at(0, 0), at(10, 10), at(10, 0), at(0, 10), at(0, 0)]), area(box(20, 0, 8, 8))) },
  "a building thinner than a centimeter": { layerType: "buildings", features: rows(area(box(0, 0, 8, 0.004)), area(box(20, 0, 8, 8))) },
};

/** *features* as a source of a run, in the system *crs*. */
const source = (outputTableName, features, { crs = "EPSG:4326", ...more } = {}) => ({
  type: "geojson", outputTableName, sourceCrs: crs, ...more,
  geojsonObject: core.reprojectFeatureCollection({ type: "FeatureCollection", features }, "EPSG:4326", crs),
});
/** The layers *sources* make in *db*, each as a map reads it: in a workspace of their own, when the database keeps several. */
async function layersIn(db, sources, workspace) {
  const adapter = createDataAdapter();
  for (const each of sources) await adapter.resolveSource(db, workspace ? { ...each, workspace } : each);
  if (workspace) await db.setWorkspace(workspace);
  const types = new Map(db.getTablesMetadata().map(({ name, type }) => [name, type]));
  return Promise.all(sources.map(async ({ outputTableName: name }) => ({ ...(await db.getLayer(name)), type: types.get(name) })));
}

const spread = (held, isOne) => (isOne(held) ? [held] : held.flatMap((each) => spread(each, isOne)));
const each = (shape, isOne) => (shape.type === "GeometryCollection" ? shape.geometries.flatMap((part) => each(part, isOne)) : shape.coordinates.length ? spread(shape.coordinates, isOne) : []);
const cornersOf = (shape) => each(shape, (held) => typeof held[0] === "number");
/** The lines, rings or points of a shape. */
const pathsOf = (shape) => each(shape, (held) => typeof held[0] === "number" || typeof held[0]?.[0] === "number").length;
const farthest = (from, to) => Math.max(0, ...from.map(([x, y]) => Math.min(...to.map(([u, v]) => Math.hypot(x - u, y - v)))));
const facts = ({ type, features, bbox }) => ({
  type, bbox,
  rows: features.map(({ properties }) => properties.row),
  values: features.map(({ properties }) => JSON.stringify(properties)),
  ids: features.map(({ id }) => id),
  heights: features.map(({ geometry }) => [...new Set(cornersOf(geometry).map(([, , up]) => up ?? null))].sort()),
  paths: features.map(({ geometry }) => pathsOf(geometry)),
});
const compared = (database, memory) => ({
  database: facts(database), memory: facts(memory),
  farthest: Math.max(0, ...database.features.map(({ geometry }, i) => {
    const [theirs, mine] = [geometry, memory.features[i]?.geometry ?? EMPTY].map(cornersOf);
    return Math.max(farthest(theirs, mine), farthest(mine, theirs));
  })),
});

const db = new AutkDb();
await db.init();
const report = {};
if (task === "cut") {
  const inside = [area(box(10, 10, 8, 8)), line(at(10, 10), at(20, 20)), point(...at(15, 15))];
  const outside = [area(box(200, 0, 8, 8)), line(at(200, 0), at(220, 5)), point(...at(200, 10))];
  const across = [area(box(95, 10, 10, 8)), line(at(90, 30), at(110, 30))];
  const layers = [["polygons", 0], ["polylines", 1], ["points", 2], ["buildings", 0]];
  for (const [first, shape] of [["areas", area(box(0, 0, 100, 100))], ["lines", line(at(0, 0), at(100, 100))]]) {
    const sources = [source("first", rows(shape)), ...layers.map(([layerType, kind]) => source(layerType, rows(outside[kind], inside[kind], ...(across[kind] ? [across[kind]] : [])), { layerType }))];
    const came = await layersIn(db, sources, first);
    report[first] = Object.fromEntries(layers.map(([layerType], i) => [layerType, Object.fromEntries(came[i + 1].features.map(({ properties, geometry }) => {
      const xs = cornersOf(geometry).map(([x]) => x);
      return [properties.row, (Math.max(...xs) - Math.min(...xs)) * Math.cos((41.88 * Math.PI) / 180)];
    }))]));
  }
  // Forty rows of each inside one area, as they come back.
  const spots = Array.from({ length: 40 }, (_, i) => [((i * 37) % 90) + 1, ((i * 53) % 90) + 1]);
  const many = { polygons: ([x, y]) => area(box(x, y, 3, 3)), polylines: ([x, y]) => line(at(x, y), at(x + 4, y + 8)), points: (spot) => point(...at(...spot)), buildings: ([x, y]) => area(box(x, y, 3, 3)) };
  const [, ...came] = await layersIn(db, [source("first", rows(area(box(0, 0, 100, 100)))), ...layers.map(([layerType]) => source(layerType, rows(...spots.map(many[layerType])), { layerType }))], "many");
  report.many = Object.fromEntries(layers.map(([layerType], i) => [layerType, came[i].features.map(({ properties }) => properties.row)]));
} else if (task === "refused") {
  for (const [name, { features, ...more }] of Object.entries(REFUSED)) {
    const [{ type, features: came }] = await layersIn(new LayersInMemory(core), [source("layer", features, more)]);
    report[name] = { type, rows: came.map(({ properties }) => properties.row), corners: came.map(({ geometry }) => cornersOf(geometry).length) };
  }
} else {
  const layerType = task === "buildings" ? task : undefined;
  const { features } = JSON.parse(readFileSync(shipped, "utf8"));
  const outlined = ({ type, coordinates }) => ({ type: "MultiLineString", coordinates: type === "Polygon" ? coordinates : coordinates.flat() });
  const real = features.map((feature, row) => ({ ...feature, geometry: task === "lines" ? outlined(feature.geometry) : feature.geometry, properties: { ...feature.properties, row } }));
  const cases = [
    ...Object.entries(CASES[task]).map(([name, made]) => [name, source("layer", made, { layerType })]),
    ...["EPSG:3857", "EPSG:4269", "EPSG:32616"].map((crs) => [`plain, in ${crs}`, source("layer", CASES[task].plain, { layerType, crs })]),
    ["a shipped layer", source("layer", real, { layerType })],
  ];
  for (const [name, layer] of cases) {
    const [[theirs], [mine]] = [await layersIn(db, [layer], name), await layersIn(new LayersInMemory(core), [layer])];
    report[name] = compared(theirs, mine);
  }
  // The second layer of a map, each row of which touches the first: with a row of no shape, which only a first layer keeps.
  const under = source("first", rows(line(at(-50, -50), at(50, 90))));
  const over = source("layer", [...CASES[task]["rows with no shape"]], { layerType });
  const [[, theirs], [, mine]] = [await layersIn(db, [under, over], "second"), await layersIn(new LayersInMemory(core), [under, over])];
  report["over a first layer"] = compared(theirs, mine);
}
await db.destroy();
process.stdout.write(`${JSON.stringify(report)}\n`, () => process.exit(0));
"""


def _both_ways(task: str, tmp_path, monkeypatch) -> dict:
    """What ``_BOTH_WAYS`` reports of *task*: a kind of layer, ``cut`` or ``refused``."""
    from utk_curio.cli import dependencies

    node = shutil.which("node")
    assert node, "these tests run autk-db in Node, which is not on PATH"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    dependencies.seed_duckdb_extensions()
    names = {"db": "@urban-toolkit/autk-db", "core": "@urban-toolkit/autk-core", "data": "@urban-toolkit/autk-grammar/data"}
    settings = {
        "packages": {key: resolve_pkg_entry_url(name, node_modules_dir()) for key, name in names.items()},
        "inMemory": IN_MEMORY.as_uri(),
        "shipped": str(REPO_ROOT / SHIPPED[task]) if task in SHIPPED else None,
    }
    script = tmp_path / "both_ways.mjs"
    script.write_text(_BOTH_WAYS, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), task, json.dumps(settings)],
        cwd=tmp_path, capture_output=True, text=True, timeout=240, check=False,
    )
    assert done.returncode == 0 and done.stdout.strip(), f"Node exited {done.returncode}: {done.stderr[-4000:]}"
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("kind", list(SHIPPED))
def test_a_layer_comes_out_of_memory_as_it_comes_out_of_autk_db(kind, tmp_path, monkeypatch):
    """The same type, rows, order, values, ids, heights and parts, the same box, and each corner within a centimeter."""
    report = _both_ways(kind, tmp_path, monkeypatch)
    assert len(report) >= 9, list(report)
    for name, seen in report.items():
        database, memory = seen["database"], seen["memory"]
        assert database["rows"], f"{name}: autk-db handed no row back"
        boxes = [memory.pop("bbox"), database.pop("bbox")]
        assert memory == database, name
        assert seen["farthest"] <= A_CENTIMETER, f"{name}: a corner lies {seen['farthest'] * 100:.2f} cm from its place"
        assert all(abs(one - other) <= A_CENTIMETER for one, other in zip(*boxes, strict=True)), (name, boxes)


def test_a_layer_autk_db_refuses_for_one_row_comes_out_of_memory_whole(tmp_path, monkeypatch):
    """A line shorter than the grid's step, an area across itself and a building too thin for it: every row, each corner of it."""
    report = _both_ways("refused", tmp_path, monkeypatch)
    assert {name: (seen["type"], seen["rows"], seen["corners"]) for name, seen in report.items()} == {
        "a line of a millimeter": ("polylines", [0, 1, 2], [2, 2, 2]),
        "an area across itself": ("polygons", [0, 1], [5, 5]),
        "a building thinner than a centimeter": ("buildings", [0, 1], [5, 5]),
    }


def test_autk_db_cuts_the_layers_after_the_first_as_the_rule_says(tmp_path, monkeypatch):
    """What ``whyDatabase`` leaves to autk-db. Each later layer has a row
    outside the first one (0), one inside (1) and, of areas and of lines, one
    across its edge (2). Over areas, the row outside goes, and lines and areas
    are cut to the outline, but no building is, and lines and areas come back
    in another order. Over lines, whose box counts, the row outside goes and
    no row is cut."""
    report = _both_ways("cut", tmp_path, monkeypatch)
    many = report.pop("many")
    assert {layer: sorted(rows) for layer, rows in many.items()} == {layer: list(range(40)) for layer in many}
    assert [layer for layer, rows in many.items() if rows != sorted(rows)] == ["polygons", "polylines"]
    wide = {over: {layer: {row: round(width) for row, width in rows.items()} for layer, rows in layers.items()} for over, layers in report.items()}
    assert wide == {
        "areas": {
            "polygons": {"1": 8, "2": 5}, "polylines": {"1": 10, "2": 10},
            "points": {"1": 0}, "buildings": {"1": 8, "2": 10},
        },
        "lines": {
            "polygons": {"1": 8, "2": 10}, "polylines": {"1": 10, "2": 20},
            "points": {"1": 0}, "buildings": {"1": 8, "2": 10},
        },
    }
