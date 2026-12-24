/**
 * A raster on an Autark node (#662, step 8): asked of the sandbox by its
 * artifact, loaded into the database the grammar's run goes on with autk-db's
 * `loadGeoTiff` (at its own size, `nearest`, in its CRS), and drawn by the
 * grammar's map. autk-grammar has no source of raster bytes, so the node
 * hands the grammar one around its data adapter (`wrapDataAdapter`); nothing
 * in Autark changes.
 */
const mockFetchRaster = jest.fn();
jest.mock("../../../services/api", () => ({
  fetchRaster: (...args: any[]) => mockFetchRaster(...args),
}));
// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

import * as path from "path";
import {
  CURIO_RASTER_SOURCE,
  RASTER_EXPORT_MISSING,
  loadGeoTiffParams,
  bleedIntoClearCells,
  resolveRasterInputs,
  withRasterSources,
  type CurioRasterSource,
} from "../../../adapters/node/autkRasters";
import cases from "../../../utils/raster/rasterWire.cases.json";
import { RASTER_MAX_CELLS, RASTER_MAX_SIDE } from "../../../utils/raster/rasterLoad";
import { grammarThatRan } from "../../_support/autkGrammarMaps";

// The autk-map build the app bundles, as CommonJS: its LayerManager places a
// map by the first collection it loads, with no WebGPU.
const { LayerManager } = require(path.resolve(__dirname, "../../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs"));

/** Where autk-map places a map whose first layer is *collection*: its origin and its bounds. */
function placedBy(collection: any): { origin: number[]; bounds: number[] | undefined } {
  const layers = new LayerManager();
  layers.initializeOrigin(collection);
  return { origin: layers.origin, bounds: layers.bounds };
}

const META = {
  width: 40,
  height: 30,
  count: 1,
  crs: "EPSG:32616",
  crsWkt: null,
  transform: [30, 0, 447000, 0, -30, 4637000],
  nodata: -9999,
};

beforeEach(() => mockFetchRaster.mockReset());

const base64Of = (buffer: ArrayBuffer) => Buffer.from(new Uint8Array(buffer)).toString("base64");

describe("resolveRasterInputs", () => {
  test("a Python node's raster is asked for by its artifact, and loads at its own size, nearest, in its CRS", async () => {
    const bytes = new Uint8Array([0x49, 0x49, 42, 0]).buffer;
    mockFetchRaster.mockResolvedValue({ ok: true, bytes, meta: META });

    const resolved = await resolveRasterInputs([
      { outputTableName: "input_0", payload: { artifact: "art-heat", part: 1 } },
    ]);

    expect(mockFetchRaster).toHaveBeenCalledWith("art-heat", {
      part: 1, maxCells: RASTER_MAX_CELLS, maxSide: RASTER_MAX_SIDE,
    });
    expect(resolved.problems).toEqual([]);
    expect(resolved.sources).toHaveLength(1);
    expect(loadGeoTiffParams(resolved.sources[0])).toEqual({
      geotiffArrayBuffer: bytes,
      outputTableName: "input_0",
      sourceCrs: "EPSG:32616",
      maxRasterCells: 1200,
      resampleMethod: "nearest",
    });
    expect(resolved.sources[0]).toMatchObject({
      type: CURIO_RASTER_SOURCE,
      cells: 1200,
      grid: { crs: "EPSG:32616", width: 40, height: 30, originX: 447000, originY: 4637000, resX: 30, resY: -30 },
    });
  });

  test("a raster too large to load is refused with its size and what to do, and nothing else is fetched", async () => {
    mockFetchRaster.mockResolvedValue({
      ok: false, status: 413, meta: { ...META, width: 5000, height: 5000 }, message: "the raster is 5000 by 5000 cells",
    });
    const resolved = await resolveRasterInputs([{ outputTableName: "depth", payload: { artifact: "art-big" } }]);
    expect(resolved.sources).toEqual([]);
    expect(resolved.unusable).toEqual(["depth"]);
    expect(resolved.problems).toEqual([
      expect.stringMatching(/^depth is 5000 by 5000 cells, more than an Autark map loads at its own size .* Crop it in the node that makes it/),
    ]);
  });

  test("one the document can draw as map tiles is told so, by the bands the sandbox counted", async () => {
    const refusalOf = async (count: number) => {
      mockFetchRaster.mockResolvedValue({
        ok: false, status: 413, meta: { ...META, width: 15000, height: 4100, count }, message: "the raster is 15000 by 4100 cells",
      });
      return (await resolveRasterInputs([{ outputTableName: "input_0", payload: { artifact: "photo" } }])).problems[0];
    };
    const form = ' or draw it as map tiles: "basemap": {"source": {"urlTemplate": "input_0", "attribution": ""}}.';
    expect(await refusalOf(3)).toMatch(/^input_0 is 15000 by 4100 cells, .* and run that node again,/);
    expect((await refusalOf(3)).endsWith(form)).toBe(true);
    expect((await refusalOf(2)).endsWith("and run that node again.")).toBe(true);
  });

  test("a raster with no CRS is refused, naming it", async () => {
    mockFetchRaster.mockResolvedValue({ ok: true, bytes: new ArrayBuffer(8), meta: { ...META, crs: null } });
    const resolved = await resolveRasterInputs([{ outputTableName: "input_0", payload: { artifact: "art" } }]);
    expect(resolved.problems).toEqual([
      "input_0 has no CRS, so Autark cannot place it. Set one in the node that makes it.",
    ]);
  });

  test("a collection an upstream Autark node handed on is written back to GeoTIFF bytes, nothing fetched", async () => {
    const [c] = cases.cases;
    const resolved = await resolveRasterInputs([{ outputTableName: "heat", payload: { envelope: c.envelope } }]);
    expect(mockFetchRaster).not.toHaveBeenCalled();
    expect(resolved.problems).toEqual([]);
    const [source] = resolved.sources;
    expect(base64Of(source.geotiffArrayBuffer)).toBe(c.geotiff_base64);
    expect(source.load).toEqual({ sourceCrs: "EPSG:32616", maxRasterCells: 12, resampleMethod: "nearest" });
    expect(source.grid).toEqual(c.grid);
  });

  test("a collection that cannot be read is refused, naming it", async () => {
    const envelope = JSON.parse(JSON.stringify(cases.cases[0].envelope));
    delete envelope.data.grid;
    const resolved = await resolveRasterInputs([{ outputTableName: "heat", payload: { envelope } }]);
    expect(resolved.problems).toEqual(["heat cannot be drawn: it does not say which grid its cells lie on."]);
  });

  test("one its dashboard's dataflow no longer has is told by the output that named it, and one refused for another reason is not", async () => {
    const goneOf = async (answer: object, namedBy?: string) => {
      mockFetchRaster.mockResolvedValue({ ok: false, status: 404, message: "the server's words", ...answer });
      const resolved = await resolveRasterInputs([
        { outputTableName: "input_1", payload: { artifact: "art-tuple", part: 1, ...(namedBy ? { namedBy } : {}) } },
      ]);
      // Whatever the reason, the map is told what it goes without, and why.
      expect(resolved.unusable).toEqual(["input_1"]);
      expect(resolved.problems).toEqual(["input_1 cannot be drawn: the server's words"]);
      return resolved.gone;
    };
    expect(await goneOf({ code: "gone" }, "art-autk")).toEqual(["art-autk"]);
    expect(await goneOf({ code: "closed" }, "art-autk")).toEqual([]);
    expect(await goneOf({ code: "not-found" }, "art-autk")).toEqual([]);
    expect(await goneOf({ code: "unavailable", status: 503 }, "art-autk")).toEqual([]);
    expect(await goneOf({}, "art-autk")).toEqual([]);
    // A raster that reached the map on its own has no output to make again.
    expect(await goneOf({ code: "gone" })).toEqual([]);
  });
});

describe("withRasterSources", () => {
  const source: CurioRasterSource = {
    type: CURIO_RASTER_SOURCE,
    outputTableName: "input_0",
    geotiffArrayBuffer: new ArrayBuffer(4),
    load: { sourceCrs: "EPSG:32616", maxRasterCells: 1200, resampleMethod: "nearest" },
    grid: { crs: "EPSG:32616", width: 40, height: 30, originX: 447000, originY: 4637000, resX: 30, resY: -30 },
    cells: 1200,
  };
  // autk-grammar's data adapter, which the node hands withRasterSources.
  const fakeAdapter = () => {
    const original = jest.fn(async (db: any) => db ?? { made: "by the grammar" });
    return { adapter: { resolveSource: original }, original };
  };
  // What getRaster gives: the raster's own extent and one geometry-less feature.
  const RASTER = {
    type: "FeatureCollection",
    bbox: [-9785700, 5106000, -9781700, 5110000],
    features: [{ type: "Feature", geometry: null, properties: { rasterResX: 40, rasterResY: 30, bands: [] } }],
  };
  // What getRaster gives a raster of *count* bands loadGeoTiff loaded: each labelled by its id.
  const asLoaded = (count: number, bbox: number[] = RASTER.bbox) => ({
    ...RASTER,
    bbox,
    features: [{
      type: "Feature",
      geometry: null,
      properties: { rasterResX: 40, rasterResY: 30, bands: Array.from({ length: count }, (_, i) => ({ id: `band_${i + 1}`, label: `band_${i + 1}` })) },
    }],
  });
  const bandsOf = (collection: any) => collection.features[0].properties.bands;
  // autk-db's getLayer of a table with geometry, once a layer set the workspace extent.
  const STAMPED = { ...RASTER, bbox: [0, 0, 1, 1] };
  // autk-db 5's database: its getLayer answers a raster table, one loadGeoTiff
  // made, with the database's own getRaster (autkDbRasterLayer.test.ts).
  const fakeDb = () => {
    const rasters = new Set<string>();
    return {
      loadGeoTiff: jest.fn(async (params: any) => {
        rasters.add(params.outputTableName);
        return { type: "raster" };
      }),
      getRaster: jest.fn().mockResolvedValue(RASTER),
      getLayer: jest.fn(async function (this: any, name: string, ..._rest: any[]): Promise<any> {
        return rasters.has(name) ? this.getRaster(name) : STAMPED;
      }),
    };
  };

  test("a raster source goes into the run's database by loadGeoTiff, with its parameters", async () => {
    const { adapter: grammars, original } = fakeAdapter();
    const db = fakeDb();
    const adapter = withRasterSources(grammars);

    const out = await adapter.resolveSource(db, source);

    expect(out).toBe(db);
    expect(db.loadGeoTiff).toHaveBeenCalledWith({
      geotiffArrayBuffer: source.geotiffArrayBuffer,
      outputTableName: "input_0",
      sourceCrs: "EPSG:32616",
      maxRasterCells: 1200,
      resampleMethod: "nearest",
    });
    expect(original).not.toHaveBeenCalled();
  });

  test("as the first source, it goes into the database the node hands the run, which the rest of the document loads into", async () => {
    // Read off the module as it is, so a checkout without it fails this case on its own.
    const { runDatabase } = require("../../../adapters/node/autkDbClose") as any;
    const { adapter: grammars, original } = fakeAdapter();
    const db = fakeDb();
    const make = jest.fn().mockResolvedValue(db);
    // As a map node hands the grammar its data adapter: the raster loader
    // around the grammar's, inside the one that hands the run its database.
    const adapter = runDatabase(make).handedTo(withRasterSources(grammars));
    expect(await adapter.resolveSource(undefined, source)).toBe(db);
    expect(db.loadGeoTiff).toHaveBeenCalledTimes(1);
    const geojson = { type: "geojson", outputTableName: "roads", geojsonObject: { type: "FeatureCollection", features: [] } };
    expect(await adapter.resolveSource(db, geojson)).toBe(db);
    expect(original).toHaveBeenCalledWith(db, geojson);
    expect(make).toHaveBeenCalledTimes(1);
  });

  test("every other source is the grammar's to load, as before", async () => {
    const { adapter: grammars, original } = fakeAdapter();
    const adapter = withRasterSources(grammars);
    const geojson = { type: "geojson", outputTableName: "roads", geojsonObject: { type: "FeatureCollection", features: [] } };
    const db = { id: "db" };
    expect(await adapter.resolveSource(db, geojson)).toBe(db);
    expect(original).toHaveBeenCalledWith(db, geojson);
  });

  test("the map reads the raster back by getRaster, at its own extent, where autk-map places a map that starts with it", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    const getRaster = db.getRaster;
    await adapter.resolveSource(db, source);

    // autk-db's getLayer answers a raster table with getRaster.
    const layer = await db.getLayer("input_0");
    expect(getRaster).toHaveBeenCalledWith("input_0");
    expect(layer).toEqual(RASTER);
    expect(layer.bbox).toEqual(RASTER.bbox);
    // A map that starts with the raster is placed at its middle, over its extent, not at (0, 0).
    expect(placedBy(layer)).toEqual({
      origin: [-9783700, 5108000],
      bounds: [-9785700, 5106000, -9781700, 5110000],
    });
  });

  // autk-grammar 5's map reads a raster table with getRaster, not getLayer.
  test("repro: the map's getRaster of a raster Curio loaded reads it from the database, at its own extent", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    const getRaster = db.getRaster;
    await adapter.resolveSource(db, source);

    const raster = await db.getRaster("input_0");
    expect(raster).toEqual(RASTER);
    expect(raster.bbox).toEqual(RASTER.bbox);
    expect(placedBy(raster).origin).toEqual([-9783700, 5108000]);
    // Read once, as the map reads it.
    expect(getRaster.mock.calls).toEqual([["input_0"]]);
  });

  // loadGeoTiff labels a band by its id. A heatmap's bands are labelled
  // `<aggregateFn>_<table>`, and a map's getFnv `count.noise` finds its band
  // by that label, so the map reads the labels the bands were made with.
  test("repro: a raster's bands keep the labels they were made with, so a getFnv such as count.noise finds its band", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    db.getRaster.mockResolvedValue(asLoaded(2));
    const made = [{ id: "band_1", label: "count_noise" }, { id: "band_2", label: "sum_noise" }];
    await adapter.resolveSource(db, { ...source, bands: made });

    const raster = await db.getRaster("input_0");
    expect(bandsOf(raster)).toEqual(made);
    expect(raster.bbox).toEqual(RASTER.bbox);
    expect(raster.features).toHaveLength(1);
    // autk-db's getLayer reads it through the same getRaster.
    expect(bandsOf(await db.getLayer("input_0"))).toEqual(made);
  });

  test("guard: any other table's getRaster is the database's to answer, with all it was asked", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    const getRaster = db.getRaster;
    await adapter.resolveSource(db, { ...source, bands: [{ id: "band_1", label: "heights" }] });

    // A heatmap, which the grammar's own data adapter builds.
    const heat = asLoaded(1, [1, 2, 3, 4]);
    getRaster.mockResolvedValueOnce(heat);
    expect(await db.getRaster("noise_density", { a: 1 })).toBe(heat);
    expect(getRaster).toHaveBeenLastCalledWith("noise_density", { a: 1 });
  });

  test("repro: a raster loaded again into the same database is read anew, not answered with the first", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    const getRaster = db.getRaster;
    getRaster.mockResolvedValue(asLoaded(1));
    await adapter.resolveSource(db, { ...source, bands: [{ id: "band_1", label: "heights" }] });
    // The database holds the raster loaded again from then on, made with no labels of its own.
    const again = asLoaded(1, [-9785600, 5106100, -9781600, 5110100]);
    getRaster.mockResolvedValue(again);
    await adapter.resolveSource(db, source);

    expect(await db.getRaster("input_0")).toEqual(again);
    expect(await db.getLayer("input_0")).toEqual(again);
  });

  test("every other table is the database's to answer, with all it was asked", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    const getLayer = db.getLayer;
    await adapter.resolveSource(db, source);

    expect(await db.getLayer("roads", { a: 1 })).toBe(STAMPED);
    expect(getLayer).toHaveBeenCalledWith("roads", { a: 1 });
  });

  test("a second raster in the same database keeps its own labels, through the same getRaster", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const db = fakeDb();
    const getRaster = db.getRaster;
    getRaster.mockResolvedValue(asLoaded(1));
    await adapter.resolveSource(db, { ...source, bands: [{ id: "band_1", label: "heights" }] });
    const wrapped = db.getRaster;
    await adapter.resolveSource(db, { ...source, outputTableName: "input_1", bands: [{ id: "band_1", label: "shadows" }] });

    expect(db.getRaster).toBe(wrapped);
    expect(bandsOf(await db.getRaster("input_0"))).toEqual([{ id: "band_1", label: "heights" }]);
    expect(bandsOf(await db.getLayer("input_1"))).toEqual([{ id: "band_1", label: "shadows" }]);
    expect(getRaster).toHaveBeenCalledWith("input_1");
  });

  test("a database with no getRaster is named when the raster is loaded", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const { getRaster: _missing, ...db } = fakeDb() as any;
    await expect(adapter.resolveSource(db, source)).rejects.toThrow(RASTER_EXPORT_MISSING);
  });

  // autk-db 5 keeps raster cells in a store of each database, keyed by
  // workspace and table (autkDbRasterStore.test.ts): both nodes' input_0 is
  // "autk.input_0", each in its own database's store. Each node's database
  // here keeps them so; *held* holds its load once its cells are stored.
  const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
  const nodeDb = (cells: string, held: Promise<void> = Promise.resolve()) => {
    const store = new Map<string, any>();
    const db = {
      loadGeoTiff: jest.fn(async () => { await tick(); store.set("autk.input_0", cells); await held; }),
      // getRaster queries its table first, then reads the store.
      getRaster: jest.fn(async (_table: string) => { await tick(); return { ...RASTER, cells: store.get("autk.input_0") }; }),
      // autk-db 5's getLayer answers a raster table with its getRaster.
      getLayer: jest.fn(async (table: string): Promise<any> => db.getRaster(table)),
    };
    return db;
  };
  /** A gate a test opens: `shut` settles once `open` is called. */
  const gate = () => {
    let open: () => void = () => undefined;
    const shut = new Promise<void>((resolve) => { open = resolve; });
    return { shut, open };
  };

  test("two maps loading a raster of the same name at once each draw their own, and neither waits for the other", async () => {
    const heightsLoaded = gate();
    const heights = nodeDb("heights", heightsLoaded.shut);
    const shadows = nodeDb("shadows");
    const first = withRasterSources(fakeAdapter().adapter);
    const second = withRasterSources(fakeAdapter().adapter);

    const loadingHeights = first.resolveSource(heights, source);
    // The second map loads its raster while the first's load is under way.
    await second.resolveSource(shadows, source);
    heightsLoaded.open();
    await loadingHeights;

    expect((await heights.getLayer("input_0")).cells).toBe("heights");
    expect((await shadows.getLayer("input_0")).cells).toBe("shadows");
  });

  test("repro: two maps loading a raster of the same name at once each read their own by getRaster too", async () => {
    const heightsLoaded = gate();
    const heights = nodeDb("heights", heightsLoaded.shut);
    const shadows = nodeDb("shadows");
    const first = withRasterSources(fakeAdapter().adapter);
    const second = withRasterSources(fakeAdapter().adapter);

    const loadingHeights = first.resolveSource(heights, source);
    await second.resolveSource(shadows, source);
    heightsLoaded.open();
    await loadingHeights;

    expect((await heights.getRaster("input_0")).cells).toBe("heights");
    expect((await shadows.getRaster("input_0")).cells).toBe("shadows");
  });

  test("a raster that fails to load does not hold up the next one", async () => {
    const adapter = withRasterSources(fakeAdapter().adapter);
    const broken = { ...fakeDb(), loadGeoTiff: jest.fn().mockRejectedValue(new Error("bad tiff")) };
    await expect(adapter.resolveSource(broken, source)).rejects.toThrow("bad tiff");
    const db = fakeDb();
    await adapter.resolveSource(db, source);
    expect(await db.getLayer("input_0")).toEqual(RASTER);
  });
});

// autk-map 5 places a map by the first collection it loads, and a raster, which
// has no geometry, by the extent it declares (autk-core's computeOrigin).
describe("a map that starts with a raster", () => {
  test("is placed by the raster's own extent, and the raster is drawn as it is", () => {
    const raster = {
      type: "FeatureCollection",
      bbox: [10, 20, 30, 50],
      features: [{ type: "Feature", geometry: null, properties: { rasterResX: 2, rasterResY: 2, band_1: new Float32Array(4) } }],
    };
    expect(placedBy(raster)).toEqual({ origin: [20, 35], bounds: [10, 20, 30, 50] });
    // The raster handed to it is not changed.
    expect(raster.features).toHaveLength(1);
  });
});

// What replaces recolorRasters: autk-grammar 4.2 colors a raster's cells in its
// scheme itself (`updateColorMap`, with `colorMapCenter` and `colorMapReverse`)
// and takes autk-map's transfer function on a raster layer (`transferFunction`).
// Curio writes that transfer function into every raster layer it draws, and
// keeps #718's edge bleed, run after the grammar's run on the layer the
// grammar's lookup finds (`mapLayer`), whatever its title.
describe("withOpaqueRasters", () => {
  const RASTER = { type: CURIO_RASTER_SOURCE, outputTableName: "input_0" };
  const OPAQUE = { opacityMin: 1, opacityMax: 1 };

  test("repro: a layer of a raster the node loads is drawn with every cell that has a value opaque, as SCOUT draws its tiles", () => {
    const { withOpaqueRasters } = require("../../../adapters/node/autkRasters");
    const spec = {
      data: [RASTER, { type: "geojson", outputTableName: "table_osm_roads" }],
      map: { layerRefs: [{ dataRef: "input_0", getFnv: "band_1" }, { dataRef: "table_osm_roads" }] },
    };
    const drawn = withOpaqueRasters(spec);
    expect(drawn.map.layerRefs).toEqual([
      { dataRef: "input_0", getFnv: "band_1", transferFunction: OPAQUE },
      { dataRef: "table_osm_roads" },
    ]);
    expect(drawn.data).toBe(spec.data);
    // The document the node holds is not changed.
    expect(spec.map.layerRefs[0]).toEqual({ dataRef: "input_0", getFnv: "band_1" });
  });

  test("repro: a heatmap the document computes is a raster too", () => {
    const { withOpaqueRasters } = require("../../../adapters/node/autkRasters");
    const spec = {
      data: [{ type: "heatmap", outputTableName: "noise_density" }],
      map: { layerRefs: [{ dataRef: "noise_density", colorMapInterpolator: "interpolateReds" }] },
    };
    expect(withOpaqueRasters(spec).map.layerRefs[0].transferFunction).toEqual(OPAQUE);
  });

  test("a GeoTIFF the document loads is a raster too", () => {
    const { withOpaqueRasters } = require("../../../adapters/node/autkRasters");
    const spec = {
      data: [{ type: "geotiff", geotiffFileUrl: "docs/examples/data/lst.tif", outputTableName: "lst" }],
      map: { layerRefs: [{ dataRef: "lst", getFnv: "band_24", colorMapInterpolator: "interpolateYlOrRd" }] },
    };
    expect(withOpaqueRasters(spec).map.layerRefs[0].transferFunction).toEqual(OPAQUE);
  });

  test("repro: what a layer writes of the transfer function is kept, and the rest is opaque", () => {
    const { withOpaqueRasters } = require("../../../adapters/node/autkRasters");
    const spec = {
      data: [RASTER],
      map: [{ layerRefs: [{ dataRef: "input_0", transferFunction: { opacityMin: 0.2, gamma: 2 } }] }],
    };
    // A list of one map is that map.
    expect(withOpaqueRasters(spec).map[0].layerRefs[0].transferFunction).toEqual({ opacityMin: 0.2, opacityMax: 1, gamma: 2 });
  });

  test("guard: a document that draws no raster is handed on as it is", () => {
    const { withOpaqueRasters } = require("../../../adapters/node/autkRasters");
    const roads = { data: [{ type: "geojson", outputTableName: "roads" }], map: { layerRefs: [{ dataRef: "roads" }] } };
    expect(withOpaqueRasters(roads)).toBe(roads);
    const plot = { data: [RASTER], plot: { dataRef: "input_0", mark: "bar" } };
    expect(withOpaqueRasters(plot)).toBe(plot);
  });

  test("repro: a raster drawn in true color from three bands is handed on with no transfer function, which the grammar refuses on it", () => {
    const { withOpaqueRasters } = require("../../../adapters/node/autkRasters");
    const trueColor = { dataRef: "photo", rgbBands: ["band_1", "band_2", "band_3"] };
    const spec = {
      data: [{ type: "geotiff", geotiffFileUrl: "photo.tif", outputTableName: "photo" }],
      map: { layerRefs: [trueColor, { dataRef: "photo", getFnv: "band_1" }] },
    };
    const drawn = withOpaqueRasters(spec);
    expect(drawn.map.layerRefs[0]).toBe(trueColor);
    expect(drawn.map.layerRefs[0]).not.toHaveProperty("transferFunction");
    // A layer of the same raster drawn through a color map is still opaque.
    expect(drawn.map.layerRefs[1].transferFunction).toEqual(OPAQUE);
    // A document whose only raster layer is in true color is handed on as it is.
    const alone = { data: spec.data, map: { layerRefs: [trueColor] } };
    expect(withOpaqueRasters(alone)).toBe(alone);
  });
});

// autk-map draws a layer of a base-map type (surface, parks, water, roads) in
// a place of its own under every other layer, a raster included, whatever the
// order a map lists them in, and every raster cell is opaque, so a GeoTIFF
// hid the parks and roads drawn on it (example 36's map drew its temperature
// alone). A table the map lists after a raster is handed on as plain geometry,
// which autk-map draws in the map's order.
describe("withLayersOverRasters", () => {
  const LST = { type: CURIO_RASTER_SOURCE, outputTableName: "lst" };
  const layer = (name: string, layerType?: string, workspace?: string) => ({
    type: "geojson", outputTableName: name, geojsonObject: { type: "FeatureCollection", features: [] },
    ...(layerType ? { layerType } : {}), ...(workspace ? { workspace } : {}),
  });

  test("repro: the parks and roads a map lists after a GeoTIFF are drawn over it, as plain geometry", () => {
    const { withLayersOverRasters } = require("../../../adapters/node/autkRasters");
    const spec = {
      data: [LST, layer("table_osm_surface", "surface"), layer("table_osm_parks", "parks"), layer("table_osm_roads", "roads")],
      map: { layerRefs: [
        { dataRef: "table_osm_surface" },
        { dataRef: "lst", getFnv: "band_24" },
        { dataRef: "table_osm_parks", color: "#2ca02c" },
        { dataRef: "table_osm_roads" },
      ] },
    };
    const drawn = withLayersOverRasters(spec);
    expect(drawn.data.map((source: any) => [source.outputTableName, source.layerType])).toEqual([
      ["lst", undefined],
      // Listed before the raster, the surface stays under it, typed.
      ["table_osm_surface", "surface"],
      ["table_osm_parks", undefined],
      ["table_osm_roads", undefined],
    ]);
    expect(drawn.map).toBe(spec.map);
    // The document the node holds is not changed.
    expect(spec.data[2]).toEqual(layer("table_osm_parks", "parks"));
  });

  test("a heatmap the document builds is a raster too, in its map's workspace, and a table no map draws keeps its type", () => {
    const { withLayersOverRasters } = require("../../../adapters/node/autkRasters");
    const spec = {
      data: [
        { type: "heatmap", joinDataRef: "table_osm_parks", outputTableName: "park_access", workspace: "east" },
        layer("table_osm_roads", "roads", "east"),
        layer("table_osm_water", "water"),
      ],
      map: { workspace: "east", layerRefs: [{ dataRef: "park_access" }, { dataRef: "table_osm_roads" }] },
    };
    expect(withLayersOverRasters(spec).data.map((source: any) => source.layerType)).toEqual([undefined, undefined, "water"]);
  });

  test("guard: buildings keep their type, and so does every layer of a map with no raster", () => {
    const { withLayersOverRasters } = require("../../../adapters/node/autkRasters");
    const buildings = {
      data: [LST, layer("table_osm_buildings", "buildings")],
      map: { layerRefs: [{ dataRef: "lst" }, { dataRef: "table_osm_buildings" }] },
    };
    expect(withLayersOverRasters(buildings)).toBe(buildings);
    const streets = {
      data: [layer("table_osm_parks", "parks"), layer("table_osm_roads", "roads")],
      map: { layerRefs: [{ dataRef: "table_osm_parks" }, { dataRef: "table_osm_roads" }] },
    };
    expect(withLayersOverRasters(streets)).toBe(streets);
  });
});

describe("bleedRasterEdges", () => {
  // A map as autk-map keeps it: its layers by id, one raster here whose two
  // cells are a red cell with a value and a cell with no data.
  function rasterMap(layerId: string, typeLayer = "raster") {
    const layer: any = {
      layerInfo: { id: layerId, typeLayer },
      rasterResX: 2,
      rasterResY: 1,
      rasterData: new Float32Array([200, 10, 10, 255, 0, 0, 0, 0]),
      makeLayerDataDirty: jest.fn(),
    };
    const map = {
      layerManager: { searchByLayerId: (id: string) => (id === layerId ? layer : null) },
      requestRender: jest.fn(),
    };
    return { map, layer };
  }

  test("repro: a titled raster's clear cells take a neighbor's color: the grammar's lookup finds the layer under its title", () => {
    const { bleedRasterEdges } = require("../../../adapters/node/autkRasters");
    const { map, layer } = rasterMap("Accumulated shadow (minutes)");
    const spec = { map: { layerRefs: [{ dataRef: "input_0", title: "Accumulated shadow (minutes)", getFnv: "band_1" }] } };
    bleedRasterEdges(grammarThatRan(spec, map), spec);
    expect(Array.from(layer.rasterData)).toEqual([200, 10, 10, 255, 200, 10, 10, 0]);
  });

  test("repro: the cells written in place are marked for the GPU, then the map is asked for a frame", () => {
    const { bleedRasterEdges } = require("../../../adapters/node/autkRasters");
    const { map, layer } = rasterMap("input_0");
    let cellsWhenAsked: number[] = [];
    map.requestRender.mockImplementation(() => { cellsWhenAsked = Array.from(layer.rasterData); });
    const spec = { map: { layerRefs: [{ dataRef: "input_0", colorMapInterpolator: "interpolateReds" }] } };
    bleedRasterEdges(grammarThatRan(spec, map), spec);
    // autk-map uploads a layer's cells only when they are marked, and draws on demand.
    expect(layer.makeLayerDataDirty).toHaveBeenCalled();
    expect(map.requestRender).toHaveBeenCalled();
    expect(layer.makeLayerDataDirty.mock.invocationCallOrder[0]).toBeLessThan(map.requestRender.mock.invocationCallOrder[0]);
    expect(cellsWhenAsked).toEqual([200, 10, 10, 255, 200, 10, 10, 0]);
  });

  test("repro: two maps that draw a raster of one table each bleed their own cells, once", () => {
    const { bleedRasterEdges } = require("../../../adapters/node/autkRasters");
    const first = rasterMap("heat");
    const second = rasterMap("heat");
    const spec = { map: [{ layerRefs: [{ dataRef: "heat" }] }, { workspace: "south", layerRefs: [{ dataRef: "heat" }] }] };
    bleedRasterEdges(grammarThatRan(spec, first.map, second.map), spec);
    for (const { map, layer } of [first, second]) {
      expect(Array.from(layer.rasterData)).toEqual([200, 10, 10, 255, 200, 10, 10, 0]);
      expect(layer.makeLayerDataDirty).toHaveBeenCalledTimes(1);
      expect(map.requestRender).toHaveBeenCalledTimes(1);
    }
  });

  test("repro: two layers of one map that draw one raster under two titles each bleed theirs", () => {
    const { bleedRasterEdges } = require("../../../adapters/node/autkRasters");
    const shaded = rasterMap("Shade");
    const plain = rasterMap("Shade, plain");
    const layers: Record<string, any> = { Shade: shaded.layer, "Shade, plain": plain.layer };
    const map = { layerManager: { searchByLayerId: (id: string) => layers[id] ?? null }, requestRender: jest.fn() };
    const spec = { map: { layerRefs: [{ dataRef: "shade", title: "Shade" }, { dataRef: "shade", title: "Shade, plain" }] } };
    bleedRasterEdges(grammarThatRan(spec, map), spec);
    expect(Array.from(shaded.layer.rasterData)).toEqual([200, 10, 10, 255, 200, 10, 10, 0]);
    expect(Array.from(plain.layer.rasterData)).toEqual([200, 10, 10, 255, 200, 10, 10, 0]);
  });

  test("guard: a layer that is not a raster is left as drawn", () => {
    const { bleedRasterEdges } = require("../../../adapters/node/autkRasters");
    const { map, layer } = rasterMap("buildings", "buildings");
    const spec = { map: { layerRefs: [{ dataRef: "buildings", getFnv: "height" }] } };
    bleedRasterEdges(grammarThatRan(spec, map), spec);
    expect(layer.makeLayerDataDirty).not.toHaveBeenCalled();
    expect(map.requestRender).not.toHaveBeenCalled();
  });

  test("guard: a grammar that drew no map, or has no lookup, is no error", () => {
    const { bleedRasterEdges } = require("../../../adapters/node/autkRasters");
    const spec = { map: { layerRefs: [{ dataRef: "input_0" }] } };
    expect(() => bleedRasterEdges({}, spec)).not.toThrow();
    expect(() => bleedRasterEdges(grammarThatRan(spec), spec)).not.toThrow();
    expect(() => bleedRasterEdges(grammarThatRan({ plot: {} }), { plot: {} })).not.toThrow();
  });
});

describe("bleedIntoClearCells", () => {
  // Four values a cell: red, green, blue, alpha.
  const cell = (rgba: Float32Array, i: number) => Array.from(rgba.slice(i * 4, i * 4 + 4));

  test("a clear region takes the color of the nearest cell with a value, and stays clear", () => {
    // 4 by 1: blue, clear, clear, red.
    const rgba = new Float32Array([0, 0, 255, 255, 0, 0, 0, 0, 0, 0, 0, 0, 255, 0, 0, 255]);
    bleedIntoClearCells(rgba, 4, 1);
    expect(cell(rgba, 1)).toEqual([0, 0, 255, 0]);
    expect(cell(rgba, 2)).toEqual([255, 0, 0, 0]);
    expect(cell(rgba, 0)).toEqual([0, 0, 255, 255]);
    expect(cell(rgba, 3)).toEqual([255, 0, 0, 255]);
  });

  test("it reaches across rows and through a whole clear region", () => {
    // 3 by 3, one green cell in a corner.
    const rgba = new Float32Array(9 * 4);
    rgba.set([0, 255, 0, 255], 0);
    bleedIntoClearCells(rgba, 3, 3);
    for (let i = 1; i < 9; i++) expect(cell(rgba, i)).toEqual([0, 255, 0, 0]);
  });

  test("a raster with no value at all is left as it is", () => {
    const rgba = new Float32Array(4 * 4);
    bleedIntoClearCells(rgba, 2, 2);
    expect(Array.from(rgba).every((v) => v === 0)).toBe(true);
  });
});
