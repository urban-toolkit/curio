/**
 * What a Map Editor node hands on of an input of several layers, rasters and
 * values, in the browser: `editedOutput`, which the map it feeds draws before
 * Commit edits. Every case of `mapEditsHandOn.cases.json` goes through it, and
 * `utk_curio/sandbox/tests/test_feature_edits_cases.py` runs the same cases
 * through `curio_edit_features`, so the map and a run hand on the same. After
 * the edits the map finds a layer by every name it had before them.
 */
import shared from "../../utils/editFeatures/mapEditsHandOn.cases.json";
import { autkSourcesFrom } from "../../utils/autkInput";
import { drawnInput, editedOutput } from "../../utils/editFeatures/mapEditsPreview";
import { readGrammarInput, type GrammarInput } from "../../utils/grammarInput";

type HandOnCase = { name: string; inputs: any[]; edits: any[]; newLayers?: any[]; handsOn: unknown[] };

const cases = shared.cases as HandOnCase[];

const line = (id: number) => ({
  type: "Feature",
  geometry: { type: "LineString", coordinates: [[0, id], [1, id]] },
  properties: { id },
});
const table = (more: object = {}) => ({ dataType: "geodataframe", data: { type: "FeatureCollection", features: [line(1), line(2)], ...more } });

/** What the case file calls each thing an input holds, as the sandbox answers it; a number is itself. */
const THINGS: Record<string, any> = {
  table: table(),
  "table in east": table({ metadata: { workspace: "east" } }),
  rows: { dataType: "dataframe", data: { id: [1, 2] } },
  raster: { dataType: "raster", data: "/data/dem.tif" },
};
const held = (one: string | number) => THINGS[one] ?? { dataType: "int", data: one };

/** An input of the case file, as the sandbox answers it (pytest compares its answer with the file's words). */
function answered(given: any): { dataType: string; data: unknown } {
  if (typeof given !== "object") return held(given);
  if (given.dict) {
    return { dataType: "dict", data: Object.fromEntries(Object.entries<string | number>(given.dict).map(([key, one]) => [key, held(one)])) };
  }
  return given.list ? { dataType: "list", data: given.list.map(held) } : { dataType: "outputs", data: given.tuple.map(held) };
}

const KINDS: Record<string, string> = { geodataframe: "table", dataframe: "rows", raster: "raster" };

/** What *output* hands on, in the case file's words. */
const handedOn = (output: any) => (output.dataType === "outputs" ? output.data : [output]).map((one: any) => one && {
  kind: KINDS[one.dataType],
  ...(one.layerName ? { name: one.layerName } : {}),
  ...(one.workspace ? { workspace: one.workspace } : {}),
  ...(one.dataType === "geodataframe" ? { ids: one.data.features.map((feature: any) => feature.properties.id) } : {}),
});

/** The names a map's document finds *read*'s layers and rasters by. */
const namesOf = (read: GrammarInput) => autkSourcesFrom(read, {}, { alias: false }).tables;

test.each(cases.map((c) => [c.name, c] as const))("%s", async (_name, c) => {
  const refs = c.inputs.map((given, k) => ({ path: `in_${k}`, dataType: answered(given).dataType }));
  const read = await readGrammarInput(refs.length > 1 ? { dataType: "outputs", data: refs } : refs[0], {
    label: "the map", bundles: true, rasters: true, read: async (path) => answered(c.inputs[Number(path.slice(3))]),
  });
  const feed = { settings: { key: "id", edits: c.edits, newLayers: c.newLayers }, circles: refs.length };

  expect(handedOn(editedOutput(read, feed))).toEqual(c.handsOn);

  const drawn = await drawnInput(read, [{ ...feed, nodeId: "editor", position: 0, several: false, input: "in" }], async () => read);
  expect(namesOf(drawn)).toEqual(expect.arrayContaining(namesOf(read)));
});
