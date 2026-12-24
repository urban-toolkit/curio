/**
 * A raster on the Autark node's input (#662, step 8), read through the path
 * the Autark and Vega-Lite nodes share (utils/grammarInput). The Autark node
 * takes it as the table `input_<k>`, like any other input, and is told where
 * the raster is rather than handed its bytes; the Vega-Lite node still refuses
 * it in the same sentence as before.
 */
const mockFetchData = jest.fn();
const mockFetchPreviewData = jest.fn();
jest.mock("../../services/api", () => ({
  fetchData: (...args: any[]) => mockFetchData(...args),
  fetchPreviewData: (...args: any[]) => mockFetchPreviewData(...args),
}));

import { autkSourcesFrom, readAutkInput } from "../../utils/autkInput";
import { rasterAsItCame, readGrammarInput } from "../../utils/grammarInput";
import { autkStarterText } from "../../utils/autkDefaultSpec";
import cases from "../../utils/raster/rasterWire.cases.json";

const MAP_ON = (...refs: string[]) => ({ map: { layerRefs: refs.map((dataRef) => ({ dataRef, getFnv: "band_1" })) } });
const ENVELOPE = cases.cases[0].envelope;

const fc = () => ({
  type: "FeatureCollection",
  features: [{ type: "Feature", geometry: { type: "Point", coordinates: [0, 0] }, properties: { value: 1 } }],
});

beforeEach(() => {
  mockFetchData.mockReset();
  mockFetchPreviewData.mockReset();
});

describe("a Python node's raster", () => {
  test("is the table input_0, named by its artifact and never fetched as rows", async () => {
    const read = await readAutkInput({ path: "art-heat", dataType: "raster" });
    expect(mockFetchData).not.toHaveBeenCalled();
    expect(read.frames).toHaveLength(1);
    expect(read.frames[0]).toMatchObject({ dataType: "raster", payload: { artifact: "art-heat" }, circle: 0 });

    const prepared = autkSourcesFrom(read, MAP_ON("input_0"));
    expect(prepared.sources).toEqual([]);
    expect(prepared.rasters).toEqual([{ outputTableName: "input_0", payload: { artifact: "art-heat" } }]);
    expect(prepared.tables).toEqual(["input_0"]);
    expect(prepared.emptyReason).toBeUndefined();
    expect(prepared.inputProblem).toBeUndefined();
  });

  test("is still refused by the Vega-Lite node, in the same sentence as before", async () => {
    const read = await readGrammarInput({ path: "art-heat", dataType: "raster" }, { label: "the 2D Plot (Vega-Lite)", circles: true });
    expect(read).toEqual({
      frames: [],
      emptyReason: "input-type-rejected",
      detail: "raster is not a valid input type for the 2D Plot (Vega-Lite).",
    });
  });

  test("restored without its type, it is found to be a raster and named by its artifact", async () => {
    mockFetchData.mockResolvedValue({ dataType: "raster", data: "/app/data/heat.tif" });
    const read = await readAutkInput({ path: "art-heat" });
    expect(read.frames.map((f) => [f.dataType, f.payload])).toEqual([["raster", { artifact: "art-heat" }]]);
  });

  test("beside a layer, each input is its own table, in circle order", async () => {
    mockFetchData.mockResolvedValue({ dataType: "geodataframe", data: fc() });
    const read = await readAutkInput({
      dataType: "outputs",
      data: [{ path: "art-roads", dataType: "geodataframe" }, { path: "art-heat", dataType: "raster" }],
    });
    expect(mockFetchData.mock.calls.map((c) => c[0])).toEqual(["art-roads"]);
    const prepared = autkSourcesFrom(read, MAP_ON("input_0", "input_1"));
    expect(prepared.sources.map((s) => s.outputTableName)).toEqual(["input_0"]);
    expect(prepared.rasters).toEqual([{ outputTableName: "input_1", payload: { artifact: "art-heat" } }]);
    expect(prepared.tables).toEqual(["input_0", "input_1"]);
  });

  test("a raster in a Python tuple is named by its place in it", async () => {
    mockFetchData.mockResolvedValue({
      dataType: "outputs",
      data: [{ dataType: "geodataframe", data: fc() }, { dataType: "raster", data: "/app/data/heat.tif" }],
    });
    const read = await readAutkInput({ path: "art-tuple", dataType: "outputs" });
    expect(read.frames.map((f) => [f.dataType, f.payload.artifact ?? null, f.payload.part ?? null])).toEqual([
      ["geodataframe", null, null],
      ["raster", "art-tuple", 1],
    ]);
  });
});

describe("a raster an upstream Autark node handed on", () => {
  test("arrives as its collection, under the layer name it was given", async () => {
    mockFetchData.mockResolvedValue({ dataType: "dict", data: { ...ENVELOPE, layerName: "heat" } });
    const read = await readAutkInput({ path: "art-autk", dataType: "dict" });
    expect(read.frames).toHaveLength(1);
    expect(read.frames[0]).toMatchObject({ name: "heat", dataType: "raster", payload: { envelope: { dataType: "raster" } } });

    // A one-layer input is `input_0` too, when the document reads that name.
    const prepared = autkSourcesFrom(read, MAP_ON("input_0"));
    expect(prepared.rasters.map((r) => r.outputTableName)).toEqual(["input_0", "heat"]);
  });

  test("beside the layers of a compute step's output", async () => {
    mockFetchData.mockResolvedValue({
      dataType: "dict",
      data: {
        dataType: "outputs",
        data: [
          { dataType: "geodataframe", data: fc(), layerName: "roads", layerType: "roads" },
          { ...ENVELOPE, layerName: "heat" },
        ],
      },
    });
    const read = await readAutkInput({ path: "art-autk", dataType: "dict" });
    expect(read.frames.map((f) => [f.name, f.dataType])).toEqual([["roads", "geodataframe"], ["heat", "raster"]]);
    expect(read.skipped).toBeUndefined();
  });

  test("two of one name, on two inputs: each input reads its own (#744)", async () => {
    // Two scenarios' copies of one Autark node, each handing on its raster `heat`.
    const [base, tall] = [cases.cases[0].envelope, cases.cases[1].envelope];
    mockFetchData.mockImplementation(async (path: string) => ({ dataType: "dict", data: path === "art-base" ? base : tall }));
    const read = await readAutkInput({
      dataType: "outputs",
      data: [{ path: "art-base", dataType: "dict" }, { path: "art-tall", dataType: "dict" }],
    });
    expect(read.frames.map((f) => [f.name, f.circle])).toEqual([["heat", 0], ["heat", 1]]);

    const prepared = autkSourcesFrom(read, MAP_ON("input_0", "input_1"));
    const raster = (name: string) => prepared.rasters.find((r) => r.outputTableName === name)?.payload;
    expect(raster("input_0")).toEqual({ envelope: base });
    expect(raster("input_1")).toEqual({ envelope: tall });
    expect(raster("heat")).toEqual({ envelope: base });
  });
});

describe("a Python node's raster an upstream Autark node handed on", () => {
  /** The raster of a Python tuple as an Autark node hands it on: by its artifact and its place there. */
  const HANDED_ON = {
    dataType: "raster", data: "/app/data/heat.tif", artifact: "art-tuple", part: 1, layerName: "input_1",
  };
  const LAYERS = [
    { dataType: "geodataframe", data: fc(), layerName: "input_0" },
    { dataType: "geodataframe", data: fc(), layerName: "doubled" },
    HANDED_ON,
  ];
  const STORED = { dataType: "dict", data: { dataType: "outputs", data: LAYERS } };
  const NAMED = { artifact: "art-tuple", part: 1, namedBy: "art-autk" };
  /** The same raster as a Data Pool hands it on: with the output the pool read it from (utils/inputTabs). */
  const POOLED = { ...HANDED_ON, namedBy: "art-autk" };

  const rasters = async (input: unknown) =>
    (await readAutkInput(input)).frames.filter((frame) => frame.dataType === "raster").map((frame) => frame.payload);

  test.each([
    ["beside its layers", STORED, { path: "art-autk", dataType: "dict" }],
    ["alone, with no wrapper", { dataType: "dict", data: HANDED_ON }, { path: "art-autk", dataType: "dict" }],
    ["on one of several inputs", STORED, { dataType: "outputs", data: [{ path: "art-autk", dataType: "dict" }] }],
  ])("%s, is known by the output that named it too", async (_how, stored, input) => {
    mockFetchData.mockResolvedValue(stored);
    expect(await rasters(input)).toEqual([NAMED]);
  });

  test.each([
    ["of several layers", { dataType: "outputs", data: [LAYERS[0], LAYERS[1], POOLED], filename: "art-autk" }],
    ["of several inputs", { dataType: "outputs", data: [LAYERS[0], LAYERS[1], POOLED] }],
    ["of one", { ...POOLED, filename: "art-autk" }],
    ["of one, on one of several inputs", { dataType: "outputs", data: [{ ...POOLED, filename: "art-autk" }] }],
  ])("through a Data Pool %s, is known by the output the pool says it read", async (_how, input) => {
    expect(await rasters(input)).toEqual([NAMED]);
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  test.each([
    ["the output it is read from", { path: "art-autk", dataType: "dict" }],
    ["a Data Pool", { ...POOLED, filename: "art-autk" }],
  ])("is handed on again by its own artifact alone, whichever output named it: %s", async (_how, input) => {
    mockFetchData.mockResolvedValue(STORED);
    const [payload] = await rasters(input);
    expect(payload).toEqual(NAMED);
    expect(rasterAsItCame(payload)).toStrictEqual(HANDED_ON);
  });
});

test("a raster offers no starter document: the editor stays empty for one", async () => {
  const read = await readAutkInput({ path: "art-heat", dataType: "raster" });
  expect(autkStarterText(read)).toBeNull();
});
