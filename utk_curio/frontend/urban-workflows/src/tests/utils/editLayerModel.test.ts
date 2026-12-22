/**
 * What the Map Editor node reads off a layer (#662, `layerModel.ts`): the
 * geometry its features have, the properties a new feature is asked for, the
 * values one made of part of another keeps, the id it takes, the forms'
 * values, and the features as the log leaves them, shapes included; and the
 * corners the edit map handles (`toRings`), moves and adds.
 */
import {
  carriedValues,
  editedFeatures,
  formProblems,
  formValues,
  geometryKinds,
  inferProperties,
  mainKind,
  nextId,
  propertiesFor,
} from "../../utils/editFeatures/layerModel";
import { applyEdits } from "../../utils/editFeatures/applyEdits";
import { normalizeEdit, normalizeEditFeatures, type FeatureEdit } from "../../utils/editFeatures/editFeatures";
import { addedCorner, movedCorner, toRings } from "../../utils/editFeatures/geometryRings";

const line = (coords: number[][]) => ({ type: "LineString", coordinates: coords });
const roads = {
  type: "FeatureCollection",
  features: [
    { geometry: line([[0, 0], [1, 0]]), properties: { osm_id: 1, highway: "service", oneway: "yes", maxspeed: null, lanes: 2 } },
    { geometry: line([[0, 1], [1, 1]]), properties: { osm_id: 2, highway: "service", oneway: null, maxspeed: "30 mph", lanes: 1 } },
    { geometry: line([[0, 2], [1, 2]]), properties: { osm_id: 3, highway: "secondary", oneway: "yes", maxspeed: null, lanes: 3 } },
    { geometry: { type: "Point", coordinates: [5, 5] }, properties: { osm_id: 4, highway: "service", oneway: "no", maxspeed: null, lanes: 1 } },
  ],
};

describe("a layer's geometry", () => {
  test("is counted by kind, most first, multi-geometries with their kind", () => {
    expect(geometryKinds(roads)).toEqual([{ kind: "lines", count: 3 }, { kind: "points", count: 1 }]);
    expect(mainKind(roads)).toBe("lines");
    expect(mainKind({ features: [{ geometry: { type: "MultiPolygon", coordinates: [] } }] })).toBe("areas");
    expect(mainKind({ features: [] })).toBeNull();
  });
});

describe("the properties a new feature is asked for", () => {
  test("are read from the layer: numbers, repeated texts as choices, required where no feature is empty", () => {
    const props = inferProperties(roads, "osm_id");
    expect(props).toEqual([
      { name: "highway", type: "choice", choices: ["service", "secondary"], required: true },
      { name: "oneway", type: "choice", choices: ["yes", "no"] },
      { name: "maxspeed", type: "text" },
      { name: "lanes", type: "number", required: true },
    ]);
  });

  test("leave out the column Autark tags each OSM feature with, naming the layer it came from (#1122)", () => {
    const buildings = {
      features: [
        { properties: { building_id: 1, __autk_layer: "buildings", height: 20 } },
        { properties: { building_id: 2, __autk_layer: "buildings", height: 30 } },
        { properties: { building_id: 3, __autk_layer: "buildings", height: 20 } },
      ],
    };
    expect(inferProperties(buildings, "building_id")).toEqual([{ name: "height", type: "number", required: true }]);
    expect(propertiesFor(buildings, "building_id").map((def) => def.name)).toEqual(["height"]);
  });

  test("leave out the column a stored table keeps its row labels in, which a filtered table brings", () => {
    const filtered = {
      features: [
        { properties: { segment_id: 1, width_m: 1.5, __index_level_0__: 0 } },
        { properties: { segment_id: 2, width_m: 2, __index_level_0__: 4 } },
      ],
    };
    expect(inferProperties(filtered, "segment_id").map((def) => def.name)).toEqual(["width_m"]);
  });

  test("a form says what is missing or of the wrong kind, and reads its texts as values", () => {
    const props = inferProperties(roads, "osm_id");
    expect(formProblems(props, { highway: "", lanes: "two" })).toEqual(["highway is required", "lanes takes a number"]);
    expect(formProblems(props, { highway: "residential", lanes: "2" })).toEqual([]);
    expect(formValues(props, { highway: "residential", lanes: "2", oneway: "" })).toEqual({ highway: "residential", lanes: 2 });
  });
});

describe("the values a feature made of part of another keeps", () => {
  test("are each one the other holds, but its id, those it leaves empty and those a view, Autark or a stored table adds", () => {
    const own = { highway: "footway", width: 1.8, lit: false, steps: 0, surface: "" };
    const added = { interacted: 1, linked: true, __row_index__: 3, __input__: 0, _vgsid_: 4, __autk_layer: "roads", __index_level_0__: 7 };
    expect(carriedValues({ osm_id: 12, ...own, kerb: null, tactile_paving: undefined, ...added }, "osm_id")).toEqual({ values: own, left: [] });
    expect(carriedValues(undefined, "osm_id")).toEqual({ values: {}, left: [] });
  });

  test("leave out a list or an object, which an edit cannot hold, and name it", () => {
    const { values, left } = carriedValues({ segment_id: 1, tags: ["a", "b"], f_type: "sidewalk", source: { year: 2024 } }, "segment_id");
    expect(values).toEqual({ f_type: "sidewalk" });
    expect(left).toEqual(["tags", "source"]);
    // What is left out is what the log would drop of the edit.
    const add = { op: "add", id: 2, geometry: line([[0, 0], [1, 1]]) };
    expect(normalizeEdit({ ...add, values: { ...values, tags: ["a", "b"], source: { year: 2024 } } })).toEqual({ ...add, values });
  });
});

describe("the id an added feature takes", () => {
  test("is one more than the largest number, or the first new-N no feature or add has", () => {
    expect(nextId(roads, [], "osm_id")).toBe(5);
    const named = { features: [{ properties: { name: "a" } }, { properties: { name: "new-1" } }] };
    expect(nextId(named, [], "name")).toBe("new-2");
    const adds: FeatureEdit[] = [{ op: "add", id: "new-2", geometry: line([[0, 0], [1, 1]]) }];
    expect(nextId(named, adds, "name")).toBe("new-3");
    // An add on another layer is not this one's.
    expect(nextId(named, [{ ...adds[0], layer: "other" }], "name")).toBe("new-2");
  });

  test("follows those of the log's adds on its layer, whether they name it, as an agent's do, or name none, which is the node's own layer", () => {
    const add = (id: number, layer?: string): FeatureEdit => ({ op: "add", id, geometry: line([[0, 0], [1, 1]]), ...(layer ? { layer } : {}) });
    // On the node's own layer, roads.
    expect(nextId(roads, [add(5, "roads")], "osm_id", "roads", "roads")).toBe(6);
    expect(nextId(roads, [add(5, "roads"), add(6), add(40, "paths")], "osm_id", "roads", "roads")).toBe(7);
    // On another of its layers, whose adds name it.
    expect(nextId(roads, [add(5, "roads"), add(6), add(40, "paths")], "osm_id", "paths", "roads")).toBe(41);
    // With no layer of its own yet, the node's edits each name theirs.
    expect(nextId(roads, [add(5, "roads")], "osm_id", "roads", null)).toBe(6);
  });

  test("is found on a layer of any size", () => {
    // More ids than one call takes as its arguments.
    const features = Array.from({ length: 200000 }, (_, i) => ({ properties: { segment_id: i + 1 } }));
    expect(nextId({ features }, [], "segment_id")).toBe(200001);
  });
});

describe("the features as the log leaves them", () => {
  const square = { type: "Polygon", coordinates: [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]] };
  test("adds, redraws, sets, removes and restores, each on its own layer", () => {
    const edits: FeatureEdit[] = [
      { op: "add", id: 9, geometry: line([[3, 3], [4, 4]]), values: { highway: "residential" } },
      { op: "geometry", ids: [1], geometry: line([[0, 0], [2, 2]]) },
      { op: "set", ids: [2], column: "highway", value: "primary" },
      { op: "remove", ids: [3] },
      { op: "remove", ids: [4], layer: "elsewhere" },
      { op: "add", id: "x", layer: "sketch", geometry: square },
    ];
    const out = editedFeatures(roads, edits, "osm_id", "roads", "roads");
    expect(out.map((f) => [f.id, f.status])).toEqual([[1, "redrawn"], [2, "changed"], [4, "input"], [9, "added"]]);
    expect(out[0].geometry).toEqual(line([[0, 0], [2, 2]]));
    expect(out[3].properties).toEqual({ highway: "residential", osm_id: 9 });
    const sketch = editedFeatures({ features: [] }, edits, "id", "sketch", "roads");
    expect(sketch.map((f) => f.id)).toEqual(["x"]);
    const back = editedFeatures(roads, [...edits, { op: "restore", ids: [9, 1] }], "osm_id", "roads", "roads");
    expect(back.map((f) => f.id)).toEqual([1, 2, 4]);
    expect(back[0].geometry).toEqual(roads.features[0].geometry);
  });

  test("applyEdits counts adds and redraws, and an added feature restored is gone", () => {
    const rows = roads.features.map((f) => f.properties);
    const { state, counts } = applyEdits(rows, [
      { op: "add", id: 9, geometry: line([[0, 0], [1, 1]]), values: { lanes: 4 } },
      { op: "geometry", ids: [1], geometry: line([[0, 0], [2, 2]]) },
      { op: "add_column", column: "maxspeed", value: "25 mph" },
    ], "osm_id");
    expect(counts).toMatchObject({ add: 1, geometry: 1 });
    expect(state.map((r) => r?.maxspeed)).toEqual(["25 mph", "30 mph", "25 mph", "25 mph", "25 mph"]);
    const gone = applyEdits(rows, [{ op: "add", id: 9, geometry: line([[0, 0], [1, 1]]) }, { op: "restore", ids: [9] }], "osm_id");
    expect(gone.state.filter((r) => r !== null)).toHaveLength(4);
  });
});

describe("the new edits in the log", () => {
  test("are kept whole and nothing else", () => {
    const geometry = line([[0, 0], [1, 1]]);
    expect(normalizeEdit({ op: "add", id: 1, geometry, values: { a: 1, b: { no: 1 } } })).toEqual({ op: "add", id: 1, geometry, values: { a: 1 } });
    expect(normalizeEdit({ op: "add", geometry })).toBeNull();
    expect(normalizeEdit({ op: "add", id: 1, geometry: { type: "Circle", coordinates: [] } })).toBeNull();
    expect(normalizeEdit({ op: "geometry", ids: [1], geometry, layer: "roads" })).toEqual({ op: "geometry", layer: "roads", ids: [1], geometry });
    expect(normalizeEdit({ op: "geometry", ids: [1] })).toBeNull();
    expect(normalizeEdit({ op: "add_column", column: "kind" })).toEqual({ op: "add_column", column: "kind", value: null });
    const settings = normalizeEditFeatures({
      keys: { roads: "osm_id", bad: 3 },
      newLayers: [{ name: " sketch ", geometry: "Polygon", properties: [{ name: "kind", type: "choice", choices: ["a", " "] }, { name: "", type: "text" }] }, { name: "x", geometry: "Circle" }],
      crs: "EPSG:3395",
    });
    expect(settings).toEqual({
      keys: { roads: "osm_id" },
      newLayers: [{ name: "sketch", geometry: "Polygon", properties: [{ name: "kind", type: "choice", choices: ["a"] }] }],
      crs: "EPSG:3395",
    });
  });
});

describe("the edit map's corners", () => {
  test("an area's rings drop and get back their closing corner; multi-shapes keep their parts", () => {
    const square = { type: "Polygon", coordinates: [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]] };
    const r = toRings(square);
    expect(r.rings).toEqual([[[0, 0], [2, 0], [2, 2], [0, 2]]]);
    expect(r.closed).toEqual([true]);
    expect(r.rebuild(r.rings)).toEqual(square);
    const multi = { type: "MultiPolygon", coordinates: [square.coordinates, square.coordinates] };
    const m = toRings(multi);
    expect(m.rings).toHaveLength(2);
    expect(m.rebuild(m.rings)).toEqual(multi);
    const point = toRings({ type: "Point", coordinates: [1, 2] });
    expect(point.rebuild([[[3, 4]]])).toEqual({ type: "Point", coordinates: [3, 4] });
  });

  test("one moved keeps all it holds after x and y, and one added has what both its neighbors hold there, halfway between theirs", () => {
    const corner = (...values: number[]) => values as [number, number];
    expect(movedCorner(corner(1, 2), [3, 4])).toEqual([3, 4]);
    expect(movedCorner(corner(1, 2, 30, 7), [3, 4])).toEqual([3, 4, 30, 7]);
    expect(addedCorner(corner(0, 0), corner(4, 2))).toEqual([2, 1]);
    expect(addedCorner(corner(0, 0, 10), corner(4, 2, 40))).toEqual([2, 1, 25]);
    expect(addedCorner(corner(0, 0, 10), corner(4, 2, 40), [5, 6])).toEqual([5, 6, 25]);
    expect(addedCorner(corner(0, 0, 10), corner(4, 2))).toEqual([2, 1]);
    expect(addedCorner(corner(0, 0), corner(4, 2, 40))).toEqual([2, 1]);
  });
});
