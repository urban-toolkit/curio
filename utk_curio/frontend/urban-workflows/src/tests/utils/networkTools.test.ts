/**
 * The Map Editor node's tools for a network of lines
 * (`utils/editFeatures/networkTools`), on the cases `networkTools.cases.json`
 * holds: Split's two edits, the ends Snap ends to corners puts on corners,
 * the lines At a point and In a box pick, and the removal of them. The
 * geometry is Luiza Melo's Tile Edit's (#1016).
 */
import shared from "../../utils/editFeatures/networkTools.cases.json";
import type { EditValue, FeatureEdit } from "../../utils/editFeatures/editFeatures";
import {
  cornerNear,
  cornersOf,
  linesAtCorner,
  linesInBox,
  nearestPlace,
  pointAt,
  snapEnds,
  splitEdits,
  type NetworkLine,
  type XY,
} from "../../utils/editFeatures/networkTools";
import type { SelectionId } from "../../utils/references/selectionTags";

type SplitCase = {
  name: string;
  line: NetworkLine & { id: SelectionId; values?: Record<string, EditValue> };
  at: XY;
  newId: SelectionId;
  edits: FeatureEdit[] | null;
};
type SnapCase = { name: string; lines: NetworkLine[]; points: XY[]; reach: number; coordinates: XY[]; edit?: FeatureEdit };
type CornerCase = { name: string; lines: NetworkLine[]; at: XY; reach: number; corner: XY | null; ids: SelectionId[]; edit: FeatureEdit | null };
type BoxCase = { name: string; lines: NetworkLine[]; box: [XY, XY]; ids: SelectionId[]; edit: FeatureEdit | null };

const cases = shared as unknown as { split: SplitCase[]; snap: SnapCase[]; corner: CornerCase[]; box: BoxCase[] };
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

describe("Split", () => {
  test.each(named(cases.split))("%s", (_name, c) => {
    const place = nearestPlace(c.line.geometry, c.at);
    expect(place).not.toBeNull();
    expect(rounded(splitEdits(c.line, place!, c.newId))).toEqual(rounded(c.edits));
  });

  test("both parts of a split go through one point, on the segment it splits", () => {
    for (const c of cases.split.filter((one) => one.edits !== null)) {
      const place = nearestPlace(c.line.geometry, c.at)!;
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
    const snapped = snapEnds(c.points, cornersOf(c.lines), c.reach);
    expect(snapped).toEqual(c.coordinates);
    if (c.edit) expect(c.edit.geometry?.coordinates).toEqual(snapped);
  });

  test("a snapped end is the corner's own point, not a copy of where it was drawn", () => {
    const { lines, points, reach } = cases.snap[0];
    const corners = cornersOf(lines);
    const snapped = snapEnds(points, corners, reach);
    expect(corners).toContain(snapped[0]);
    expect(corners).toContain(snapped[snapped.length - 1]);
  });

  test("the reach is measured where the map shows the points: 10 px on a map zoomed out to a tenth is 100 of the layer's units", () => {
    const { lines } = cases.snap[0];
    const zoomedOut = ([x, y]: XY): XY => [x / 10, y / 10];
    expect(snapEnds([[383, 444], [440, 520]], cornersOf(lines), 10, zoomedOut)).toEqual([[380, 440], [380, 480]]);
    expect(snapEnds([[383, 444], [440, 520]], cornersOf(lines), 10)).toEqual([[380, 440], [440, 520]]);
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
    const flipped = ([x, y]: XY): XY => [x, -y];
    const lines = cases.box[2].lines;
    expect(linesInBox(lines, [40, 40], [60, 60], flipped)).toEqual([1]);
  });
});
