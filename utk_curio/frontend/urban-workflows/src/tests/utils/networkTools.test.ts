/**
 * The Map Editor node's tools for a network of lines
 * (`utils/editFeatures/networkTools`), on the cases `networkTools.cases.json`
 * holds: Split's two edits, the ends Snap ends to corners puts on corners,
 * the lines At a point and In a box pick, the removal of them, the id an added
 * line takes (`nextId`) and the values the part of a line that is cut keeps
 * (`carriedValues`). The sandbox's twin runs the same cases
 * (`sandbox/tests/test_network_tools.py`). The geometry is Luiza Melo's Tile
 * Edit's (#1016). On a large network a tool places on the screen only the
 * points near what it measures, whatever system its layer is in.
 */
import shared from "../../utils/editFeatures/networkTools.cases.json";
import type { EditValue, FeatureEdit } from "../../utils/editFeatures/editFeatures";
import { placingOf } from "../../utils/editFeatures/layerCoordinates";
import { carriedValues, nextId } from "../../utils/editFeatures/layerModel";
import { toMercator } from "../../utils/editFeatures/mapEditBus";
import { drawnSize } from "../../utils/editFeatures/mapEditGeometry";
import {
  cornerNear,
  cornersOf,
  linesAtCorner,
  linesInBox,
  pointAt,
  snapEnds,
  splitEdits,
  splitPlace,
  type NetworkLine,
  type ToolView,
  type XY,
} from "../../utils/editFeatures/networkTools";
import type { SelectionId } from "../../utils/references/selectionTags";

type SplitCase = {
  name: string;
  line: NetworkLine & { id: SelectionId; values?: Record<string, EditValue> };
  at: XY;
  reach?: number;
  newId: SelectionId;
  edits: FeatureEdit[] | null;
};
type SnapCase = { name: string; lines: NetworkLine[]; points: XY[]; reach: number; coordinates: XY[]; edit?: FeatureEdit };
type CornerCase = { name: string; lines: NetworkLine[]; at: XY; reach: number; corner: XY | null; ids: SelectionId[]; edit: FeatureEdit | null };
type BoxCase = { name: string; lines: NetworkLine[]; box: [XY, XY]; ids: SelectionId[]; edit: FeatureEdit | null };
type NextIdCase = { name: string; ids: (SelectionId | null)[]; edits: FeatureEdit[]; layer: string; own: string | null; id: SelectionId };
type CarriedCase = { name: string; properties: Record<string, unknown> | null; key: string; values: Record<string, EditValue>; left: string[] };

const cases = shared as unknown as {
  split: SplitCase[];
  snap: SnapCase[];
  corner: CornerCase[];
  box: BoxCase[];
  nextId: NextIdCase[];
  carriedValues: CarriedCase[];
};
const named = <C extends { name: string }>(list: C[]) => list.map((c) => [c.name, c] as const);

/** *value* with every number to 1e-9, so a split point computed along a segment compares with the one the case writes. */
function rounded(value: unknown): unknown {
  if (typeof value === "number") return Math.round(value * 1e9) / 1e9;
  if (Array.isArray(value)) return value.map(rounded);
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, rounded(v)]));
  return value;
}

/** The removal Remove writes for the lines picked, as the form writes it (`RemoveForm`). */
const removal = (ids: SelectionId[]): FeatureEdit | null => (ids.length > 0 ? { op: "remove", ids } : null);

/** A line drawn through *points*, each snapped as it was placed to the corner of *corners* within *reach*, as a click on the map places it. */
const drawn = (points: XY[], corners: XY[], reach: number, view?: ToolView): XY[] =>
  snapEnds(points.map((at) => ({ at, corner: cornerNear(corners, at, reach, view) })));

describe("Split", () => {
  test.each(named(cases.split))("%s", (_name, c) => {
    const place = splitPlace(c.line.geometry, c.at, c.reach ?? 0);
    expect(place).not.toBeNull();
    expect(rounded(splitEdits(c.line, place!, c.newId))).toEqual(rounded(c.edits));
  });

  test("both parts of a split go through one point, on the segment it splits", () => {
    for (const c of cases.split.filter((one) => one.edits !== null)) {
      const place = splitPlace(c.line.geometry, c.at, c.reach ?? 0)!;
      const [redraw, add] = splitEdits(c.line, place, c.newId)!;
      const before = (redraw.geometry!.type === "MultiLineString" ? redraw.geometry!.coordinates[0] : redraw.geometry!.coordinates) as XY[];
      const after = (add.geometry!.type === "MultiLineString" ? add.geometry!.coordinates[0] : add.geometry!.coordinates) as XY[];
      expect(before[before.length - 1]).toEqual(after[0]);
      expect(rounded(after[0])).toEqual(rounded(pointAt(c.line.geometry, place)));
    }
  });
});

describe("Snap ends to corners", () => {
  test.each(named(cases.snap))("%s", (_name, c) => {
    const snapped = drawn(c.points, cornersOf(c.lines), c.reach);
    expect(snapped).toEqual(c.coordinates);
    if (c.edit) expect(c.edit.geometry?.coordinates).toEqual(snapped);
  });

  test("a snapped end is the corner's own point, not a copy of where it was drawn", () => {
    const { lines, points, reach } = cases.snap[0];
    const corners = cornersOf(lines);
    const snapped = drawn(points, corners, reach);
    expect(corners).toContain(snapped[0]);
    expect(corners).toContain(snapped[snapped.length - 1]);
  });

  test("the reach is measured where the map shows the points: 10 px on a map zoomed out to a tenth is 100 of the layer's units", () => {
    const { lines } = cases.snap[0];
    const zoomedOut: ToolView = { toScreen: ([x, y]) => [x / 10, y / 10], toData: (x, y) => [x * 10, y * 10] };
    expect(drawn([[383, 444], [440, 520]], cornersOf(lines), 10, zoomedOut)).toEqual([[380, 440], [380, 480]]);
    expect(drawn([[383, 444], [440, 520]], cornersOf(lines), 10)).toEqual([[380, 440], [440, 520]]);
  });

  test("an end that snapped to no corner stays where it was placed, and one point placed twice stays twice, when neither end is on a corner", () => {
    const placed: XY[] = [[1, 1], [5, 5], [5, 5]];
    expect(snapEnds(placed.map((at) => ({ at, corner: null })))).toEqual(placed);
  });
});

describe("At a point", () => {
  test.each(named(cases.corner))("%s", (_name, c) => {
    const corner = cornerNear(cornersOf(c.lines), c.at, c.reach);
    expect(corner).toEqual(c.corner);
    const ids = corner ? linesAtCorner(c.lines, corner) : [];
    expect(ids).toEqual(c.ids);
    expect(removal(ids)).toEqual(c.edit);
  });
});

describe("In a box", () => {
  test.each(named(cases.box))("%s", (_name, c) => {
    const ids = linesInBox(c.lines, c.box[0], c.box[1]);
    expect(ids).toEqual(c.ids);
    expect(removal(ids)).toEqual(c.edit);
  });

  test("the box is measured where the map shows the lines", () => {
    const flipped: ToolView = { toScreen: ([x, y]) => [x, -y], toData: (x, y) => [x, -y] };
    const lines = cases.box[2].lines;
    expect(linesInBox(lines, [40, 40], [60, 60], flipped)).toEqual([1]);
  });
});

describe("The id an added line takes", () => {
  test.each(named(cases.nextId))("%s", (_name, c) => {
    const features = c.ids.map((id) => ({ type: "Feature", geometry: null, properties: { segment_id: id } }));
    expect(nextId({ features }, c.edits, "segment_id", c.layer, c.own)).toBe(c.id);
  });
});

describe("The values the part of a line that is cut keeps", () => {
  test.each(named(cases.carriedValues))("%s", (_name, c) => {
    expect(carriedValues(c.properties, c.key)).toEqual({ values: c.values, left: c.left });
  });
});

/**
 * A layer in UTM zone 16N (EPSG:32616), whose grid turns against the map's
 * away from its meridian, 87 W: a side of a box, straight on the map, is a
 * curve in the layer's own axes, which reaches past the box's corners the
 * more the wider the box is.
 */
test("a box as wide as a state on a layer in UTM holds a line in the middle of its side", () => {
  const { toMap, fromMap } = placingOf({ crs: { properties: { name: "EPSG:32616" } } }).coordinates!;
  // 1,200 by 800 px around the zone's meridian at Chicago's latitude, 300 of the map's metres to a pixel.
  const units = 300;
  const [middle, level] = toMercator([-87, 41.88]);
  const view: ToolView = {
    toScreen: (xy) => {
      const [x, y] = toMap(xy);
      return [600 + (x - middle) / units, 400 - (y - level) / units];
    },
    toData: (x, y) => fromMap([middle + units * (x - 600), level - units * (y - 400)]),
  };
  const line = (id: number, ...points: XY[]): NetworkLine => ({ id, geometry: { type: "LineString", coordinates: points.map(([x, y]) => view.toData(x, y)) } });
  // One 3 px inside the south side, one 3 px outside it, and one inside a corner.
  const lines = [line(1, [600, 797], [600, 900]), line(2, [600, 803], [600, 900]), line(3, [20, 20], [30, 30])];
  expect(linesInBox(lines, view.toData(0, 0), view.toData(1200, 800), view)).toEqual([1, 3]);
});

/**
 * 40,000 lines, 200 rows of 200, each 6 units long and 10 from the next: a
 * network of 80,000 corners. The map shows it turned by 30 degrees, two of
 * its units to a pixel, and counts the points placed on the screen.
 */
describe("On a large network", () => {
  const lines: NetworkLine[] = Array.from({ length: 40000 }, (_, i) => {
    const [x, y] = [(i % 200) * 10, Math.floor(i / 200) * 10];
    return { id: i, geometry: { type: "LineString", coordinates: [[x, y], [x + 6, y]] } };
  });
  const corners = cornersOf(lines);
  const turned = () => {
    const [c, s] = [Math.cos(Math.PI / 6), Math.sin(Math.PI / 6)];
    const view = {
      placed: 0,
      toScreen: ([x, y]: XY): XY => {
        view.placed += 1;
        return [(c * x - s * y) / 2, -(s * x + c * y) / 2];
      },
      toData: (x: number, y: number): XY => [2 * (c * x - s * y), -2 * (s * x + c * y)],
    };
    return view;
  };

  test("the corner under the pointer is found with the points near it alone placed on the screen", () => {
    const view = turned();
    // 2 units, 1 px, from the second corner of line 20,100.
    expect(cornerNear(corners, [1006, 1002], 10, view)).toEqual([1006, 1000]);
    expect(view.placed).toBeLessThan(100);
    // Off the network, no corner is placed on it at all: the pointer alone.
    view.placed = 0;
    expect(cornerNear(corners, [-500, -500], 10, view)).toBeNull();
    expect(view.placed).toBe(1);
  });

  test("the lines in a box are found with the points in it alone placed on the screen", () => {
    const view = turned();
    const [a, b] = [view.toData(0, -500), view.toData(20, -480)];
    const picked = linesInBox(lines, a, b, view);
    expect(view.placed).toBeLessThan(200);
    // As with every point placed there.
    const shown = ([x, y]: XY) => x >= 0 - 1e-9 && x <= 20 + 1e-9 && y >= -500 - 1e-9 && y <= -480 + 1e-9;
    expect(picked).toEqual(lines.filter((line) => (line.geometry!.coordinates as XY[]).some((point) => shown(view.toScreen(point)))).map((line) => line.id));
    expect(picked.length).toBeGreaterThan(5);
  });

  test("how far a click reaches a line is read from the widths of a layer of any size", () => {
    // A width for each line, more than one call takes as its arguments.
    const widths = new Float32Array(200000).fill(4);
    widths[150000] = 30;
    const layer = { layerInfo: { id: "sidewalks" }, layerRenderInfo: { polylinesWidth: 12, polylinesWidthByComponent: widths } };
    const map = { layerManager: { layers: [layer], searchByLayerId: () => layer } };
    expect(drawnSize(map, "sidewalks").lineHalfWidth).toBe(15);
  });
});
