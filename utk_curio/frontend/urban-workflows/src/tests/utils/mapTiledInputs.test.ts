/**
 * The inputs an Autark document draws as map tiles (utils/mapTiledInputs):
 * which stored output each names, whichever way the input holds it, what is
 * refused before the server is asked, and what a draw then never loads.
 */
const mockFetchData = jest.fn();
jest.mock("../../services/api", () => ({ fetchData: (path: string) => mockFetchData(path), fetchPreviewData: jest.fn() }));

import { autkSourcesFrom, readAutkCircles, readAutkInput } from "../../utils/autkInput";
import { circlesIn, nodeInputFromSlots } from "../../utils/inputSlots";
import {
  mapTiledFrames,
  mapTiledOutputs,
  mapTilesInputOf,
  readerForDraws,
  readWithoutMapTiled,
  withoutMapTiled,
} from "../../utils/mapTiledInputs";

const PLACE = { type: "Point", coordinates: [-87.6, 41.9] };
const layer = (...names: string[]) => ({
  type: "FeatureCollection",
  features: names.map((name) => ({ type: "Feature", geometry: PLACE, properties: { name } })),
});
const geo = (...names: string[]) => ({ dataType: "geodataframe", data: layer(...names) });
/** A raster collection's rows, a file each: a new table each time, as each read is. */
const files = () => ({ dataType: "dataframe", data: { curio_file: { 0: "a.tif", 1: "b.tif" } } });
/** The one row of an image a tile service holds: the box it covers, and no file. */
const held = () => ({
  dataType: "geodataframe",
  data: {
    type: "FeatureCollection",
    features: [{
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [[[-88, 41], [-87, 41], [-87, 42], [-88, 42], [-88, 41]]] },
      properties: { relpath: "county", name: "county", ext: "tiles", kind: "raster", zoom: 19, bytes: 0, probe_error: null },
    }],
  },
});
const photo = { dataType: "raster", data: "/store/photo.tif", meta: { width: 9000, height: 9000, count: 3 } };
/** A raster of a Python tuple as an Autark node hands it on: by the tuple's artifact and its place there. */
const handedOn = (part: number) => ({ ...photo, artifact: "tuple", part, layerName: `input_${part}` });
/** The same as a Data Pool's tab, which says the output the pool read it from (utils/inputTabs). */
const pooled = (part: number) => ({ ...handedOn(part), namedBy: "handedOn" });
/** A raster as an Autark node hands one on: its cells, held by the browser. */
const heatmap = { dataType: "raster", data: { type: "FeatureCollection", features: [], grid: {} }, layerName: "heat" };

const tiles = (input: string) => ({ source: { urlTemplate: input, attribution: "" } });
/** A map of *input* as map tiles, under *layers*. */
const map = (input: string, ...layers: string[]) => ({
  basemap: tiles(input), layerRefs: layers.map((dataRef) => ({ dataRef })),
});

/** What the store answers, by artifact. */
let stored: Record<string, unknown>;

beforeEach(() => {
  stored = {};
  mockFetchData.mockReset();
  mockFetchData.mockImplementation(async (path: string) => stored[path]);
});

const outputsOf = async (input: unknown, spec: unknown) => {
  const { outputs, problem } = await mapTiledOutputs(input, spec, readAutkInput);
  return { ...Object.fromEntries(outputs), ...(problem ? { problem } : {}) };
};

describe("the stored output an input names", () => {
  it("is the artifact of a raster or a table, with nothing read", async () => {
    for (const dataType of ["raster", "geodataframe", "dataframe"]) {
      expect(await outputsOf({ path: "art-1", dataType }, { map: map("input_0") }))
        .toEqual({ input_0: { fileName: "art-1", part: null } });
    }
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  it("is the one on the circle its number names", async () => {
    const input = {
      dataType: "outputs",
      data: [{ path: "photo", dataType: "raster" }, { path: "walks", dataType: "geodataframe" }],
    };
    expect(await outputsOf(input, { map: map("input_0", "input_1") })).toEqual({ input_0: { fileName: "photo", part: null } });
    expect(await outputsOf(input, { map: map("input_1", "input_0") })).toEqual({ input_1: { fileName: "walks", part: null } });
    expect(await outputsOf(input, { map: [map("input_0"), map("input_1"), map("input_0")] }))
      .toEqual({ input_0: { fileName: "photo", part: null }, input_1: { fileName: "walks", part: null } });
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  it("is a tuple's raster or table by its place there, on one circle and on one of several", async () => {
    stored.pair = { dataType: "outputs", data: [geo("a"), photo, files()] };
    const alone = { path: "pair", dataType: "outputs" };
    expect(await outputsOf(alone, { map: [map("input_1", "input_0"), map("input_2")] }))
      .toEqual({ input_1: { fileName: "pair", part: 1 }, input_2: { fileName: "pair", part: 2 } });
    stored.photoFirst = { dataType: "outputs", data: [photo, geo("a")] };
    stored.filesFirst = { dataType: "outputs", data: [files(), geo("a")] };
    const several = {
      dataType: "outputs",
      data: [
        { path: "photoFirst", dataType: "outputs" }, { path: "walks", dataType: "geodataframe" },
        { path: "filesFirst", dataType: "outputs" },
      ],
    };
    stored.walks = geo("walk");
    expect(await outputsOf(several, { map: [map("input_0", "input_1"), map("input_2")] }))
      .toEqual({ input_0: { fileName: "photoFirst", part: 0 }, input_2: { fileName: "filesFirst", part: 0 } });
  });

  it("is a dict's by its place among the keys, and a list's by its place in it", async () => {
    stored.keyed = { dataType: "dict", data: { walks: geo("a"), photo, table: files() } };
    expect(await outputsOf({ path: "keyed", dataType: "dict" }, { map: [map("input_1", "walks"), map("input_2")] }))
      .toEqual({ input_1: { fileName: "keyed", part: 1 }, input_2: { fileName: "keyed", part: 2 } });
    stored.listed = { dataType: "list", data: [photo, photo] };
    expect(await outputsOf({ path: "listed", dataType: "list" }, { map: map("input_1") }))
      .toEqual({ input_1: { fileName: "listed", part: 1 } });
  });

  it("is what an input saved without its type turns out to be", async () => {
    stored.table = files();
    stored.raster = photo;
    expect(await outputsOf({ path: "table" }, { map: map("input_0") })).toEqual({ input_0: { fileName: "table", part: null } });
    expect(await outputsOf({ path: "raster" }, { map: map("input_0") })).toEqual({ input_0: { fileName: "raster", part: null } });
    stored.other = files();
    expect(await outputsOf(
      { dataType: "outputs", data: [{ path: "raster" }, { path: "other" }] },
      { map: [map("input_1"), map("input_0")] },
    )).toEqual({ input_0: { fileName: "raster", part: null }, input_1: { fileName: "other", part: null } });
  });

  it("is what a Data Pool read, for the one table or the raster it hands on", async () => {
    expect(await outputsOf({ ...files(), filename: "loaded" }, { map: map("input_0") }))
      .toEqual({ input_0: { fileName: "loaded", part: null } });
    const tab = { ...photo, artifact: "pair", part: 1 };
    expect(await outputsOf({ ...tab, filename: "pair" }, { map: map("input_0") }))
      .toEqual({ input_0: { fileName: "pair", part: 1 } });
    expect(await outputsOf({ dataType: "outputs", data: [geo("a"), tab], filename: "pair" }, { map: map("input_1", "input_0") }))
      .toEqual({ input_1: { fileName: "pair", part: 1 } });
  });

  it("is the Python node's own for a raster an Autark node hands on, with the output that named it", async () => {
    // Two rasters of one tuple after a layer: neither is where it is in the tuple.
    stored.handedOn = {
      dataType: "dict",
      data: { dataType: "outputs", data: [{ ...geo("a"), layerName: "doubled" }, handedOn(2), handedOn(0)] },
    };
    expect(await outputsOf({ path: "handedOn", dataType: "dict" }, { map: [map("input_2", "doubled"), map("input_0")] })).toEqual({
      input_2: { fileName: "tuple", part: 2, namedBy: "handedOn" },
      input_0: { fileName: "tuple", part: 0, namedBy: "handedOn" },
    });
    // One alone, on one of several inputs.
    stored.alone = { dataType: "dict", data: handedOn(2) };
    stored.walks = geo("walk");
    expect(await outputsOf(
      { dataType: "outputs", data: [{ path: "walks", dataType: "geodataframe" }, { path: "alone", dataType: "dict" }] },
      { map: map("input_1", "input_0") },
    )).toEqual({ input_1: { fileName: "tuple", part: 2, namedBy: "alone" } });
  });

  it.each<[string, unknown, string]>([
    ["of one tab", { ...pooled(2), filename: "handedOn" }, "input_0"],
    ["of several tabs", { dataType: "outputs", data: [geo("a"), pooled(2)], filename: "handedOn" }, "input_1"],
    ["of several inputs", { dataType: "outputs", data: [geo("a"), pooled(2)] }, "input_1"],
    [
      "of one tab, on one of several inputs",
      { dataType: "outputs", data: [{ path: "walks", dataType: "geodataframe" }, { ...pooled(2), filename: "handedOn" }] },
      "input_1",
    ],
  ])("is named, through a Data Pool %s, by the output the pool says it read", async (_how, input, name) => {
    expect(await outputsOf(input, { map: map(name) })).toEqual({ [name]: { fileName: "tuple", part: 2, namedBy: "handedOn" } });
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  it("is the raster of that name among a Data Pool's tabs, as it is for a layer, wherever it stands there", async () => {
    // An Autark node handed on a table of its own before the rasters, so neither is at its number's place.
    const tabs = [{ ...geo("a"), layerName: "input_0" }, { ...geo("b"), layerName: "doubled" }, pooled(1), pooled(2)];
    const input = { dataType: "outputs", data: tabs, filename: "handedOn" };
    const of = (part: number) => ({ fileName: "tuple", part, namedBy: "handedOn" });

    expect(await outputsOf(input, { map: [map("input_2", "input_0"), map("input_1")] })).toEqual({ input_2: of(2), input_1: of(1) });
    // A name no tab has is its number's: the fourth tab.
    expect(await outputsOf(input, { map: map("input_3") })).toEqual({ input_3: of(2) });
    expect(mockFetchData).not.toHaveBeenCalled();

    const spec = { map: map("input_2", "input_0") };
    expect(withoutMapTiled(input, spec)).toEqual({ ...input, data: [tabs[0], tabs[1], tabs[2], null] });
    const { frames } = await readAutkInput(input);
    expect([...mapTiledFrames(frames, spec)]).toEqual([frames[3]]);
  });

  it("guard: is the one on its circle, for a Data Pool of one tab beside another input, whatever name the tab has", async () => {
    const input = { dataType: "outputs", data: [{ ...pooled(1), filename: "handedOn" }, { path: "photo", dataType: "raster" }] };
    expect(await outputsOf(input, { map: map("input_1") })).toEqual({ input_1: { fileName: "photo", part: null } });
  });

  it("is the one on the circle its number names, on a node of several, whatever name a raster on another came with", async () => {
    // A raster an Autark node handed on as its input_1, now on circle 0, and a photo on circle 1.
    const held = [pooled(1), { path: "photo", dataType: "raster" }];
    const ofEach = { input_0: { fileName: "tuple", part: 1, namedBy: "handedOn" }, input_1: { fileName: "photo", part: null } };
    expect(await outputsOf(nodeInputFromSlots(held, [0, 1]), { map: [map("input_0"), map("input_1")] })).toEqual(ofEach);
    // As the tabs of one Data Pool, each goes by the name it has.
    expect(await outputsOf({ dataType: "outputs", data: held }, { map: map("input_1") })).toEqual({ input_1: ofEach.input_0 });
  });

  it("is that of the one row of an image a tile service holds, as it is of a raster collection's rows", async () => {
    expect(await outputsOf({ path: "county", dataType: "geodataframe" }, { map: map("input_0") }))
      .toEqual({ input_0: { fileName: "county", part: null } });
    expect(mockFetchData).not.toHaveBeenCalled();
    stored.pair = { dataType: "outputs", data: [geo("a"), held()] };
    expect(await outputsOf({ path: "pair", dataType: "outputs" }, { map: map("input_1", "input_0") }))
      .toEqual({ input_1: { fileName: "pair", part: 1 } });
    expect(await outputsOf({ ...held(), filename: "county" }, { map: map("input_0") }))
      .toEqual({ input_0: { fileName: "county", part: null } });
  });

  it("is that of the one thing an input brings, of any name, beside a layer drawn there in a Map Editor", async () => {
    const drawn = { ...geo("note"), layerName: "findings" };
    stored.edited = {
      dataType: "dict",
      data: { photo, findings: { ...drawn, data: { ...drawn.data, metadata: { curioMapEditor: { made: true } } } } },
    };
    const input = { dataType: "outputs", data: [{ path: "walks", dataType: "geodataframe" }, { path: "edited", dataType: "dict" }] };
    stored.walks = geo("walk");
    expect(await outputsOf(input, { map: map("input_1", "input_0", "findings") })).toEqual({ input_1: { fileName: "edited", part: 0 } });
  });

  it("is none while nothing arrived, and for a document with no map tiles", async () => {
    expect(await outputsOf("", { map: map("input_0") })).toEqual({});
    expect(await outputsOf(null, { map: map("input_0") })).toEqual({});
    expect(await outputsOf({ path: "x", dataType: "outputs" }, { map: { basemap: { source: "cartoLight" }, layerRefs: [] } })).toEqual({});
    expect(mockFetchData).not.toHaveBeenCalled();
    stored.words = { dataType: "str", data: "nothing to draw" };
    expect(await outputsOf({ path: "words", dataType: "str" }, { map: map("input_0") })).toEqual({});
  });
});

describe("the input a map names to draw one of its layers as map tiles", () => {
  /** That input, of the layer whose row a tile service holds the image of, and the stored output a map of it then names. */
  const named = async (input: unknown) => {
    const { frames } = await readAutkInput(input);
    const frame = frames.find(({ payload }) => payload.features[0].properties.ext === "tiles")!;
    const name = mapTilesInputOf(frame, frames);
    return { name, ...(name === null ? {} : await outputsOf(input, { map: map(name) })) };
  };
  const county = { path: "county", dataType: "geodataframe" };
  const walks = { path: "walks", dataType: "geodataframe" };

  beforeEach(() => {
    stored = { county: held(), walks: geo("walk") };
  });

  it("is the one the server finds that very layer by, wherever the input holds it", async () => {
    expect(await named(county)).toEqual({ name: "input_0", input_0: { fileName: "county", part: null } });
    expect(await named({ dataType: "outputs", data: [walks, county] }))
      .toEqual({ name: "input_1", input_1: { fileName: "county", part: null } });
    stored.pair = { dataType: "outputs", data: [geo("a"), held()] };
    expect(await named({ path: "pair", dataType: "outputs" })).toEqual({ name: "input_1", input_1: { fileName: "pair", part: 1 } });
    // A table with no shapes is no layer of a list, and leaves the others their places there.
    stored.listed = { dataType: "list", data: [files(), held()] };
    expect(await named({ path: "listed", dataType: "list" })).toEqual({ name: "input_1", input_1: { fileName: "listed", part: 1 } });
  });

  it("is its input's, never the layer's own name, which a map reads as an address", async () => {
    stored.county = { ...held(), layerName: "aerial" };
    expect(await named(county)).toEqual({ name: "input_0", input_0: { fileName: "county", part: null } });
    expect(await named({ dataType: "outputs", data: [walks, county] }))
      .toEqual({ name: "input_1", input_1: { fileName: "county", part: null } });
  });

  it("is none for a layer that no input's name says: one of several its input brings", async () => {
    stored.layers = {
      dataType: "list",
      data: [{ name: "roads", type: "roads", geojson: layer("a") }, { name: "aerial", type: "polygons", geojson: held().data }],
    };
    expect(await named({ path: "layers", dataType: "list" })).toEqual({ name: null });
    stored.pair = { dataType: "outputs", data: [geo("a"), held()] };
    expect(await named({ dataType: "outputs", data: [walks, { path: "pair", dataType: "outputs" }] })).toEqual({ name: null });
  });
});

describe("what is refused before the server is asked", () => {
  it("is an input the node does not have, in the contract's words", async () => {
    const two = {
      dataType: "outputs",
      data: [{ path: "photo", dataType: "raster" }, { path: "walks", dataType: "geodataframe" }],
    };
    expect(await outputsOf(two, { map: map("input_2", "input_1") })).toEqual({
      problem: "The basemap at map names input_2, an input this node does not have. It has input_0, input_1.",
    });
    expect(await outputsOf({ path: "photo", dataType: "raster" }, { map: [map("input_0"), map("input_1")] })).toMatchObject({
      problem: "The basemap at map[1] names input_1, an input this node does not have. It has input_0.",
    });
    stored.pair = { dataType: "outputs", data: [geo("a"), photo] };
    expect(await outputsOf({ path: "pair", dataType: "outputs" }, { map: map("input_2") })).toEqual({
      problem: "The basemap at map names input_2, an input this node does not have. It has input_0, input_1.",
    });
  });

  it("is a raster an Autark node made, on its circle or in what it handed on", async () => {
    const problem = "input_0 cannot be drawn: it was made in the browser, so it has no file to draw as map tiles. "
      + 'Draw it as a layer: "layerRefs": [{"dataRef": "input_0"}].';
    expect(await outputsOf(heatmap, { map: map("input_0") })).toEqual({ problem });
    // From a Data Pool that names the output it read the raster's cells from.
    expect(await outputsOf({ ...heatmap, filename: "kept" }, { map: map("input_0") })).toEqual({ problem });
    expect(await outputsOf(
      { dataType: "outputs", data: [heatmap, { path: "walks", dataType: "geodataframe" }] },
      { map: map("input_0", "input_1") },
    )).toEqual({ problem });
  });

  it("is a table with no file of its own, one of a Data Pool's several", async () => {
    expect(await outputsOf({ dataType: "outputs", data: [files(), geo("a")], filename: "pair" }, { map: map("input_0", "input_1") }))
      .toEqual({
        problem: "input_0 cannot be drawn: it was handed on in the browser, so it has no file to draw as map tiles. "
          + "Connect the node that returns it to this one.",
      });
  });

  it("is an input of several named layers", async () => {
    stored.layers = {
      dataType: "list",
      data: [{ name: "roads", type: "roads", geojson: layer("a") }, { name: "parks", type: "parks", geojson: layer("b") }],
    };
    expect(await outputsOf({ path: "layers", dataType: "list" }, { map: map("input_0", "roads") })).toEqual({
      problem: "input_0 cannot be drawn: it brings several layers (roads, parks), and map tiles draw one image. "
        + "Return the one to draw by itself.",
    });
  });
});

describe("what a draw loads", () => {
  const two = {
    dataType: "outputs",
    data: [{ path: "files", dataType: "dataframe" }, { path: "walks", dataType: "geodataframe" }],
  };

  it("leaves an input only a basemap names out, its circle empty, so the others keep their names", async () => {
    stored = { files: files(), walks: geo("walk") };
    const spec = { map: map("input_0", "input_1") };
    expect(withoutMapTiled(two, spec)).toEqual({ ...two, data: [null, two.data[1]] });
    const read = await readWithoutMapTiled(two, spec, readAutkInput);
    expect(mockFetchData.mock.calls).toEqual([["walks"]]);
    const { sources, inputProblem } = autkSourcesFrom(read, spec);
    expect(sources.map((source) => source.outputTableName)).toEqual(["input_1"]);
    expect(inputProblem).toBeUndefined();
  });

  it("leaves the tables on the other circles the numbers they have beside it", async () => {
    // A node above changed its input_0 in place: here it is the table of circle 1.
    stored = { files: files(), near: { ...geo("walk"), layerName: "input_0" } };
    const held = nodeInputFromSlots([two.data[0], { path: "near", dataType: "geodataframe" }], [0, 1]);
    const spec = { map: map("input_0", "input_1") };
    expect(circlesIn(withoutMapTiled(held, spec))).toBe(2);
    const read = await readerForDraws(readAutkCircles)(held, spec);
    expect(mockFetchData.mock.calls).toEqual([["near"]]);
    expect(autkSourcesFrom(read, spec).sources.map((source) => source.outputTableName)).toEqual(["input_1"]);
  });

  it("leaves out the one row of an image a tile service holds, which is no table of the map's", async () => {
    stored = { county: held(), walks: geo("walk"), pair: { dataType: "outputs", data: [held(), geo("a")] } };
    const spec = { map: map("input_0", "input_1") };
    const input = { ...two, data: [{ path: "county", dataType: "geodataframe" }, two.data[1]] };
    const read = await readWithoutMapTiled(input, spec, readAutkInput);
    expect(mockFetchData.mock.calls).toEqual([["walks"]]);
    expect(autkSourcesFrom(read, spec).sources.map((source) => source.outputTableName)).toEqual(["input_1"]);
    const { frames } = await readAutkInput({ path: "pair", dataType: "outputs" });
    expect([...mapTiledFrames(frames, spec)]).toEqual([frames[0]]);
  });

  it("reads nothing when that is all the input", async () => {
    expect(withoutMapTiled({ path: "files", dataType: "dataframe" }, { map: map("input_0") })).toBeNull();
    const read = await readWithoutMapTiled({ path: "files", dataType: "dataframe" }, { map: map("input_0") }, readAutkInput);
    expect(read).toEqual({ frames: [] });
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  it("reads one a layer draws too, or anything else of the document names", async () => {
    stored = { files: files(), walks: geo("walk") };
    for (const spec of [
      { map: map("input_0", "input_0", "input_1") },
      { map: map("input_0", "input_1"), plot: { dataRef: "input_0" } },
      { map: map("input_0", "input_1"), data: [{ type: "sql", query: "SELECT * FROM input_0", outputTableName: "own" }] },
    ]) {
      expect(withoutMapTiled(two, spec)).toBe(two);
      await readWithoutMapTiled(two, spec, readAutkInput);
      expect(mockFetchData.mock.calls.map(([path]) => path)).toEqual(["files", "walks"]);
      mockFetchData.mockClear();
    }
  });

  it("reads the whole input where a layer names a table by the layer it holds", async () => {
    stored = { named: { ...geo("a"), layerName: "sidewalks" }, walks: geo("walk") };
    const named = { ...two, data: [{ path: "named", dataType: "geodataframe" }, two.data[1]] };
    const spec = { map: map("input_0", "sidewalks", "input_1") };
    const read = await readWithoutMapTiled(named, spec, readAutkInput);
    expect(autkSourcesFrom(read, spec).sources.map((source) => source.outputTableName)).toEqual(["sidewalks", "input_1"]);
  });

  it("leaves a tuple whole, and says which of what it holds only a basemap names", async () => {
    stored.pair = { dataType: "outputs", data: [photo, geo("a")] };
    const pair = { path: "pair", dataType: "outputs" };
    const spec = { map: map("input_0", "input_1") };
    expect(withoutMapTiled(pair, spec)).toBe(pair);
    const { frames } = await readWithoutMapTiled(pair, spec, readAutkInput);
    expect([...mapTiledFrames(frames, spec)]).toEqual([frames[0]]);
    expect(mapTiledFrames(frames, { map: map("input_0", "input_0") }).size).toBe(0);
    expect(mapTiledFrames(frames, { map: { layerRefs: [{ dataRef: "input_0" }] } }).size).toBe(0);
  });

  it("keeps a dict's raster that a layer names by its key", async () => {
    stored.keyed = { dataType: "dict", data: { photo, walks: geo("a") } };
    const { frames } = await readAutkInput({ path: "keyed", dataType: "dict" });
    expect([...mapTiledFrames(frames, { map: map("input_0", "walks") })]).toEqual([frames[0]]);
    expect(mapTiledFrames(frames, { map: map("input_0", "photo", "walks") }).size).toBe(0);
  });

  it("keeps one that a layer names as the map of the Map Editor it came through shows it", async () => {
    const row = held();
    stored.edited = { dataType: "list", data: [{ ...row, data: { ...row.data, metadata: { curioMapEditor: { name: "aerial" } } } }, geo("a")] };
    const { frames } = await readAutkInput({ path: "edited", dataType: "list" });
    expect([...mapTiledFrames(frames, { map: map("input_0", "input_1") })]).toEqual([frames[0]]);
    expect(mapTiledFrames(frames, { map: map("input_0", "aerial", "input_1") }).size).toBe(0);
  });

  it("keeps what it read while the input and what is left out of it stay the same", async () => {
    stored = { files: files(), walks: geo("walk") };
    const readAll = jest.fn(readAutkInput);
    const read = readerForDraws(readAll);
    const first = await read(two, { map: map("input_0", "input_1") });
    // The document drawn again, changed in what is no table of its input.
    expect(await read(two, { map: { ...map("input_0", "input_1"), camera: { pitch: 40 } } })).toBe(first);
    expect(mockFetchData.mock.calls).toEqual([["walks"]]);
    const other = await read(two, { map: map("input_1", "input_0") });
    expect(other.frames.map(({ circle }) => circle)).toEqual([0]);
    expect(mockFetchData.mock.calls).toEqual([["walks"], ["files"]]);
    // The node's next input.
    await read({ ...two }, { map: map("input_1", "input_0") });
    expect(mockFetchData).toHaveBeenCalledTimes(3);
    expect(readAll).not.toHaveBeenCalled();
  });

  it("leaves a read of the whole input to the node, which keeps it", async () => {
    const whole = { frames: [] };
    const readAll = jest.fn(async () => whole);
    expect(await readerForDraws(readAll)(two, { map: map("input_0", "input_0", "input_1") })).toBe(whole);
    expect(readAll).toHaveBeenCalledWith(two);
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  it("tries again after a read that failed", async () => {
    stored = { walks: geo("walk") };
    const read = readerForDraws(readAutkInput);
    const spec = { map: map("input_0", "input_1") };
    mockFetchData.mockRejectedValueOnce(new Error("the server is busy"));
    await expect(read(two, spec)).rejects.toThrow("the server is busy");
    expect((await read(two, spec)).frames).toHaveLength(1);
  });
});
