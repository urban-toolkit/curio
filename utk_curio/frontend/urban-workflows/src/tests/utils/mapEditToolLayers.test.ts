/**
 * The layers a Map Editor node's tools are drawn in on the map
 * (utils/editFeatures/mapEditLayers, `showMapEditTools`): the lines a box
 * would pick lie under the box, and a layer is loaded again only when what it
 * draws, or a layer under it, changed. A box dragged over a large network
 * changes with every move, and its lines only when one enters it or leaves it.
 *
 * The map stands in for autk-map 5's: a layer loaded is added last to its
 * layers, over the others, and a layer removed leaves them.
 */
import type { Geometry } from "../../utils/editFeatures/editFeatures";
import { DEGREES, MAP_METRES } from "../../utils/editFeatures/layerCoordinates";
import { toMercator } from "../../utils/editFeatures/mapEditBus";
import { showMapEditTools, type MapEditTools } from "../../utils/editFeatures/mapEditLayers";

const LINES = "Map Editor: lines";
const AREA = "Map Editor: area";
const SHAPE = "Map Editor: shape";

/** A map with no layers yet, which keeps the id of each layer it loads in *loads*. */
function toolMap() {
  const layers: { layerInfo: { id: string }; features: any[] }[] = [];
  const loads: string[] = [];
  return {
    layers,
    loads,
    layerManager: { layers },
    loadCollection: jest.fn((id: string, { collection }: { collection: { features: any[] } }) => {
      loads.push(id);
      layers.push({ layerInfo: { id }, features: collection.features });
    }),
    removeLayer: jest.fn((id: string) => {
      const at = layers.findIndex((layer) => layer.layerInfo.id === id);
      if (at >= 0) layers.splice(at, 1);
    }),
    updateRenderInfo: jest.fn(),
  };
}

const CROSSWALK: Geometry = { type: "LineString", coordinates: [[1, 1], [2, 2]] };
/** A sidewalk in two pieces. */
const SIDEWALK: Geometry = { type: "MultiLineString", coordinates: [[[12, 1], [12, 8]], [[12, 9], [14, 9]]] };

/** The tools while a box from (0, 0) to (*right*, 10) is dragged, which would pick *lit*. */
const dragging = (lit: readonly Geometry[], right: number): MapEditTools => ({
  lit,
  shapes: [{ type: "Polygon", coordinates: [[[0, 0], [right, 0], [right, 10], [0, 10], [0, 0]]] }],
  path: [],
  corners: [],
  midpoints: [],
  hidden: null,
});

/** The tool layers *map* holds, bottom to top. */
const layersOf = (map: ReturnType<typeof toolMap>) => map.layers.map((layer) => layer.layerInfo.id);

test("a box dragged on loads its lines again only when one enters it or leaves it, and always lies over them", () => {
  const map = toolMap();
  const one = [CROSSWALK];
  showMapEditTools(map, dragging(one, 5), MAP_METRES);
  expect(map.loads.splice(0)).toEqual([LINES, AREA, SHAPE]);

  // Dragged on over no other line: the box alone.
  showMapEditTools(map, dragging(one, 8), MAP_METRES);
  expect(map.loads.splice(0)).toEqual([AREA, SHAPE]);
  expect(layersOf(map)).toEqual([LINES, AREA, SHAPE]);

  // A line enters it: the lines, each piece of it one, and the box over them again.
  const two = [CROSSWALK, SIDEWALK];
  showMapEditTools(map, dragging(two, 13), MAP_METRES);
  expect(map.loads.splice(0)).toEqual([LINES, AREA, SHAPE]);
  expect(layersOf(map)).toEqual([LINES, AREA, SHAPE]);
  expect(map.layers[0].features.map((feature) => feature.geometry.coordinates)).toEqual([
    [[1, 1], [2, 2]], [[12, 1], [12, 8]], [[12, 9], [14, 9]],
  ]);

  // The canvas drawn again with nothing changed: nothing is loaded.
  showMapEditTools(map, dragging(two, 13), MAP_METRES);
  expect(map.loads).toEqual([]);

  // Let go, the map keeps none of them.
  showMapEditTools(map, null, MAP_METRES);
  expect(map.layers).toEqual([]);
});

test("one list of lines is drawn again once their coordinates go to the map another way", () => {
  const map = toolMap();
  const lit = [CROSSWALK];
  const linesDrawn = () => map.layers.filter((layer) => layer.layerInfo.id === LINES).flatMap((layer) => layer.features.map((feature) => feature.geometry.coordinates));
  showMapEditTools(map, dragging(lit, 5), MAP_METRES);
  expect(linesDrawn()).toEqual([[[1, 1], [2, 2]]]);
  // The same list, whose numbers are degrees now.
  showMapEditTools(map, dragging(lit, 5), DEGREES);
  expect(linesDrawn()).toEqual([[toMercator([1, 1]), toMercator([2, 2])]]);
});

test("a tool layer the map could not load is loaded at the next draw, with those over it", () => {
  const warned = jest.spyOn(console, "warn").mockImplementation(() => {});
  try {
    const map = toolMap();
    const load = map.loadCollection.getMockImplementation()!;
    // The lines load, and the box's area does not.
    map.loadCollection.mockImplementationOnce(load).mockImplementationOnce(() => {
      throw new Error("device lost");
    });
    const lit = [CROSSWALK];
    showMapEditTools(map, dragging(lit, 5), MAP_METRES);
    expect(layersOf(map)).toEqual([LINES]);
    expect(warned).toHaveBeenCalledTimes(1);

    showMapEditTools(map, dragging(lit, 5), MAP_METRES);
    expect(layersOf(map)).toEqual([LINES, AREA, SHAPE]);
    expect(map.loads).toEqual([LINES, AREA, SHAPE]);
  } finally {
    warned.mockRestore();
  }
});
