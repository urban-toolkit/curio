/**
 * Choosing a starter Autark document from the input: the counterpart of the
 * Vega-Lite ladder, offered the same way (hook/useStarterSpec).
 */
import { autkMapTiles, autkTilePicks } from "../../contracts/autkGrammar";
import {
  AUTK_STARTER_RULES,
  autkStarterText,
  chooseAutkStarter,
  starterLayer,
} from "../../utils/autkDefaultSpec";
import { autkOnlyDrawsItsInput } from "../../utils/autkSpecKind";
import type { GrammarFrame } from "../../utils/grammarInput";

const point = { type: "Point", coordinates: [0, 0] };
const frame = (over: Partial<GrammarFrame>): GrammarFrame => ({
  name: null,
  dataType: "geodataframe",
  payload: { type: "FeatureCollection", features: [{ type: "Feature", geometry: point, properties: {} }] },
  schema: null,
  geometryName: "geometry",
  crsName: null,
  fromBundle: false,
  index: 0,
  circle: 0,
  ...over,
});
const geo = (properties: Record<string, unknown>, schema: Record<string, string> | null = null) =>
  frame({
    payload: { type: "FeatureCollection", features: [{ type: "Feature", geometry: point, properties }] },
    schema,
  });
const doc = (text: string | null) => (text ? JSON.parse(text) : null);

describe("AUTK_STARTER_RULES", () => {
  test("the ids and their order match the table in docs/USAGE.md", () => {
    // First match wins, so the order *is* the behaviour. If you add or reorder
    // a rule, update the Autark starter table in docs/USAGE.md to match.
    expect(AUTK_STARTER_RULES.map((r) => r.id)).toEqual([
      "map-tiles",
      "layers",
      "geometry+quantitative",
      "geometry+nominal",
      "geometry",
    ]);
  });

  test("each rule's document only draws its input, which is what a node nobody has written is taken for", () => {
    // `isPassThroughNode` and `passes_through` in the backend hand on the input
    // of such a node. A rule whose document loads data or runs a pass breaks that.
    const layer = {
      name: "input_0",
      input: "input_0",
      row: { ext: "tiles", zoom: 17 },
      columns: { geometry: ["geometry"], temporal: ["built"], quantitative: ["pop"], nominal: ["zone"] },
    };
    for (const rule of AUTK_STARTER_RULES) {
      expect({ rule: rule.id, onlyDraws: autkOnlyDrawsItsInput(rule.build([layer, layer])) }).toEqual({
        rule: rule.id,
        onlyDraws: true,
      });
    }
  });
});

describe("autkStarterText", () => {
  // A colored layer is titled with the column it is colored by, so its legend
  // reads the column and not `input_0`, the layer's id when it has no title.
  test("a layer with a number is coloured by it, explicitly, and its legend titled by it", () => {
    const text = autkStarterText({ frames: [geo({ zone: "n", pop: 3 }, { zone: "str", pop: "int64", geometry: "geometry" })] });
    expect(doc(text)).toEqual({
      map: { layerRefs: [{ dataRef: "input_0", title: "pop", getFnv: "pop", getFnvType: "quantitative", colorMapInterpolator: "interpolateViridis" }] },
    });
  });

  test("a layer with only categories is coloured by the first, and its legend titled by it", () => {
    const text = autkStarterText({ frames: [geo({ zone: "n" }, { zone: "str" })] });
    expect(doc(text).map.layerRefs[0]).toEqual({
      dataRef: "input_0", title: "zone", getFnv: "zone", getFnvType: "categorical", colorMapInterpolator: "schemeTableau10",
    });
  });

  test("geometry alone is a plain layer", () => {
    expect(doc(autkStarterText({ frames: [geo({})] }))).toEqual({ map: { layerRefs: [{ dataRef: "input_0" }] } });
  });

  test("several layers are drawn together, each under its own name", () => {
    const text = autkStarterText({
      frames: [
        frame({ name: "table_osm_roads", fromBundle: true, index: 0 }),
        frame({ fromBundle: true, index: 1 }),
      ],
    });
    expect(doc(text)).toEqual({ map: { layerRefs: [{ dataRef: "table_osm_roads" }, { dataRef: "input_1" }] } });
  });

  test("a layer named by its source keeps that name", () => {
    expect(doc(autkStarterText({ frames: [frame({ name: "census" })] })).map.layerRefs[0].dataRef).toBe("census");
  });

  test("a DataFrame with a geometry column is a layer; one without is nothing", () => {
    const withGeometry = frame({
      dataType: "dataframe", geometryName: null, payload: { where: [point], pop: [3] }, schema: { where: "str", pop: "int64" },
    });
    expect(doc(autkStarterText({ frames: [withGeometry] })).map.layerRefs[0]).toMatchObject({ getFnv: "pop" });

    const without = frame({ dataType: "dataframe", geometryName: null, payload: { pop: [3] } });
    expect(autkStarterText({ frames: [without] })).toBeNull();
  });

  test("empty layers and layers with no geometry are not offered", () => {
    const empty = frame({ payload: { type: "FeatureCollection", features: [] }, fromBundle: true, index: 0 });
    const nullGeometry = frame({
      payload: { type: "FeatureCollection", features: [{ type: "Feature", geometry: null, properties: {} }] },
      fromBundle: true, index: 1,
    });
    expect(starterLayer(empty)).toBeNull();
    expect(starterLayer(nullGeometry)).toBeNull();
    expect(autkStarterText({ frames: [empty, nullGeometry] })).toBeNull();
  });

  test("nothing drawable leaves the editor empty", () => {
    expect(chooseAutkStarter([])).toBeNull();
    expect(autkStarterText({ frames: [] })).toBeNull();
  });
});

describe("the starter of a photo its service gives as map tiles", () => {
  const box = { type: "Polygon", coordinates: [[[-88, 41], [-87, 41], [-87, 42], [-88, 42], [-88, 41]]] };
  /** The one row of such a photo: the box it covers, the zoom nodes read it at, and no file. */
  const ROW = { relpath: "county", name: "county", ext: "tiles", kind: "raster", zoom: 17, bytes: 0 };
  const rows = (...properties: Record<string, unknown>[]) => ({
    type: "FeatureCollection",
    features: properties.map((each) => ({ type: "Feature", geometry: box, properties: each })),
  });
  const photo = (over: Partial<GrammarFrame> = {}) => frame({
    payload: rows(ROW),
    schema: { relpath: "str", name: "str", ext: "str", kind: "str", zoom: "int64", bytes: "int64", geometry: "geometry" },
    ...over,
  });
  /** The map of the photo *input* brings, whose tiles people select at *zoom*. */
  const mapOf = (input: string, zoom = 17) => ({
    map: { basemap: { source: { urlTemplate: input, attribution: "" }, isPick: true, pickZoom: zoom }, layerRefs: [] },
  });
  const colored = [expect.objectContaining({ dataRef: "input_0", getFnv: "zoom" })];

  test("is a map of the photo, not of its box colored by its zoom, and names it as the grammar reads an input", () => {
    const text = autkStarterText({ frames: [photo()] });
    expect(doc(text)).toEqual(mapOf("input_0"));
    expect(text).toBe(JSON.stringify(mapOf("input_0"), null, 2));
    expect(autkMapTiles(doc(text))).toEqual([{ path: "map", input: "input_0" }]);
  });

  test("lets people select its tiles, at the zoom its row says", () => {
    const written = doc(autkStarterText({ frames: [photo({ payload: rows({ ...ROW, zoom: 16 }) })] }));
    expect(written).toEqual(mapOf("input_0", 16));
    expect(autkTilePicks(written)).toEqual([{ index: 0, zoom: 16 }]);
  });

  test("leaves the zoom of its tiles to the photo when its row says none", () => {
    const { zoom: _zoom, ...unsaid } = ROW;
    for (const row of [unsaid, { ...ROW, zoom: null }, { ...ROW, zoom: "17" }, { ...ROW, zoom: 17.5 }]) {
      const written = doc(autkStarterText({ frames: [photo({ payload: rows(row) })] }));
      expect(written.map).toEqual({ basemap: { source: { urlTemplate: "input_0", attribution: "" }, isPick: true }, layerRefs: [] });
      expect(autkTilePicks(written)).toEqual([{ index: 0, zoom: null }]);
    }
  });

  test("names the photo's input, whatever its layer is called and wherever it is among the inputs", () => {
    expect(doc(autkStarterText({ frames: [photo({ name: "aerial" })] }))).toEqual(mapOf("input_0"));
    const table = frame({ dataType: "dataframe", geometryName: null, payload: { pop: [3] }, fromBundle: true });
    expect(doc(autkStarterText({ frames: [table, photo({ name: "aerial", fromBundle: true, index: 1, circle: 1 })] })))
      .toEqual(mapOf("input_1"));
  });

  test("is told by the row alone: another file's row, several rows and one row of a longer table are layers", () => {
    for (const payload of [
      rows({ ...ROW, ext: "tif", name: "tiles", kind: "tiles" }),
      rows({ relpath: "tiles", zoom: 17 }),
      rows(ROW, ROW),
    ]) {
      expect(doc(autkStarterText({ frames: [photo({ payload })] }))).toEqual({ map: { layerRefs: colored } });
    }
    expect(doc(autkStarterText({ frames: [photo({ totalRows: 40, previewRows: 1 })] }))).toEqual({ map: { layerRefs: colored } });
    expect(doc(autkStarterText({ frames: [photo({ totalRows: 1, previewRows: 1 })] }))).toEqual(mapOf("input_0"));
  });

  test("is the same for that row in a DataFrame", () => {
    const table = frame({
      dataType: "dataframe",
      geometryName: null,
      payload: { ...Object.fromEntries(Object.entries(ROW).map(([column, value]) => [column, [value]])), where: [box] },
    });
    expect(doc(autkStarterText({ frames: [table] }))).toEqual(mapOf("input_0"));
  });

  /** *over*, brought by the input at *place*. */
  const at = (place: number, over: Partial<GrammarFrame> = {}) => ({ fromBundle: true, index: place, circle: place, ...over });
  const roads = (place: number) => frame(at(place, { name: "roads" }));
  const zones = (place: number) => ({ ...geo({ pop: 3 }, { pop: "int64", geometry: "geometry" }), ...at(place, { name: "zones" }) });
  /** The map of the photo *input* brings, under *layerRefs*. */
  const under = (layerRefs: unknown[], input = "input_0") => ({ map: { ...mapOf(input).map, layerRefs } });

  test("lies under the input's other layers, which are drawn as they are with no photo", () => {
    const byPop = { dataRef: "zones", title: "pop", getFnv: "pop", getFnvType: "quantitative", colorMapInterpolator: "interpolateViridis" };
    const cases: [GrammarFrame[], unknown[]][] = [
      [[roads(1)], [{ dataRef: "roads" }]],
      [[zones(1)], [byPop]],
      [[roads(1), zones(2)], [{ dataRef: "roads" }, { dataRef: "zones" }]],
    ];
    for (const [others, layerRefs] of cases) {
      expect(doc(autkStarterText({ frames: others }))).toEqual({ map: { layerRefs } });
      const written = doc(autkStarterText({ frames: [photo(at(0)), ...others] }));
      expect(written).toEqual(under(layerRefs));
      // None of them takes the picks from the photo's tiles.
      expect(autkTilePicks(written)).toEqual([{ index: 0, zoom: 17 }]);
    }
    expect(doc(autkStarterText({ frames: [zones(0), photo(at(1))] }))).toEqual(under([byPop], "input_1"));
  });

  test("is the first photo alone of several, and no other's box is drawn over it", () => {
    expect(doc(autkStarterText({ frames: [photo(at(0)), photo(at(1))] }))).toEqual(mapOf("input_0"));
    expect(doc(autkStarterText({ frames: [roads(0), photo(at(1)), photo(at(2))] })))
      .toEqual(under([{ dataRef: "roads" }], "input_1"));
  });

  test("is a layer when no input's name says the photo, one of the named layers of one input", () => {
    const aerial = photo({ name: "aerial", fromBundle: true });
    const empty = frame({ name: "roads", payload: rows(), fromBundle: true, index: 1 });
    expect(doc(autkStarterText({ frames: [aerial, empty] })))
      .toEqual({ map: { layerRefs: [expect.objectContaining({ dataRef: "aerial", getFnv: "zoom" })] } });
    expect(doc(autkStarterText({ frames: [aerial, frame({ name: "roads", fromBundle: true, index: 1 })] })))
      .toEqual({ map: { layerRefs: [{ dataRef: "aerial" }, { dataRef: "roads" }] } });
  });
});
