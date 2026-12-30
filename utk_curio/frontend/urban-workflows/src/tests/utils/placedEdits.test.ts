/**
 * An edit of the Map Editor whose shape is stored in another coordinate system
 * than its layer's (`placedEdits.cases.json`), as the map the node feeds draws
 * it (`mapEditsPreview.drawnInput`): at the same place, in the layer's own
 * numbers, where a run puts it too
 * (`utk_curio/sandbox/tests/test_feature_edits_cases.py` runs the same cases).
 * The numbers expected are PROJ's. What the server answers for EPSG:3435, which
 * proj4 does not know, is `layerCoordinates.cases.json`'s.
 */
import systems from "../../utils/editFeatures/layerCoordinates.cases.json";
import shared from "../../utils/editFeatures/placedEdits.cases.json";
import { normalizeEditFeatures } from "../../utils/editFeatures/editFeatures";
import { drawnInput } from "../../utils/editFeatures/mapEditsPreview";
import type { GrammarFrame } from "../../utils/grammarInput";

type Case = { name: string; layer: any; edits: any[]; crs?: string; newLayers?: any[]; expected: { type: string; coordinates: any[] }; within: number };
const cases = shared.cases as unknown as Case[];

/** The codes the server was asked for, in order: it knows EPSG:3435 alone. */
let asked: string[] = [];
const originalFetch = global.fetch;
beforeEach(() => {
  asked = [];
  global.fetch = jest.fn(async (url: string) => {
    const code = decodeURIComponent(url.split("/api/coordinate-systems/")[1]);
    asked.push(code);
    return code === "EPSG:3435"
      ? { ok: true, status: 200, json: async () => systems["EPSG:3435"] }
      : { ok: false, status: 404, json: async () => ({ error: "no such system" }) };
  }) as unknown as typeof fetch;
});
afterEach(() => {
  global.fetch = originalFetch;
});

/** The features of the last layer the map draws of *layer* with the edits of *more*. */
async function drawn(layer: any, more: Pick<Case, "edits" | "crs" | "newLayers">): Promise<any[]> {
  const settings = normalizeEditFeatures({ key: "id", ...more })!;
  expect(settings.edits).toHaveLength(more.edits.length);
  const frame: GrammarFrame = {
    name: null, dataType: "geodataframe", payload: layer, schema: null, geometryName: null, crsName: null, fromBundle: false, index: 0, circle: 0,
  };
  const feed = { nodeId: "editor", position: 0, several: false, input: "fed", settings, circles: 1 };
  const { frames } = await drawnInput({ frames: [] }, [feed], async () => ({ frames: [frame] }));
  return frames[frames.length - 1].payload.features;
}

const numbers = (coordinates: any): number[] => (Array.isArray(coordinates) ? coordinates.flatMap(numbers) : [coordinates]);

test.each(cases.map((c) => [c.name, c] as const))("%s", async (_name, { layer, expected, within, ...more }) => {
  const before = JSON.stringify(layer);
  const features = await drawn(layer, more);
  const { type, coordinates } = features[features.length - 1].geometry;
  const [found, wanted] = [numbers(coordinates), numbers(expected.coordinates)];
  expect([type, found.length]).toEqual([expected.type, wanted.length]);
  expect(Math.max(...found.map((value, i) => Math.abs(value - wanted[i])))).toBeLessThanOrEqual(within);
  expect(JSON.stringify(layer)).toBe(before);
  expect(asked.filter((code) => code !== "EPSG:3435")).toEqual([]);
});

test("a shape with no place in its layer's system, or in one nobody knows, is left out, and the other edits are drawn", async () => {
  const at = (id: number, coordinates: number[], crs: string) => ({ op: "add", id, values: {}, crs, geometry: { type: "Point", coordinates } });
  // São Paulo, in its zone of UTM: the first is in meters, and says it is in degrees.
  const features = await drawn(cases[3].layer, {
    edits: [at(2, [332219, 7395163], "EPSG:4326"), at(3, [5000, 6000], "EPSG:9998"), at(4, [332219, 7395163], "EPSG:32723")],
  });
  expect(features.map((feature) => feature.properties.id)).toEqual([1, 4]);
  expect(asked).toEqual(["EPSG:9998"]);
});
