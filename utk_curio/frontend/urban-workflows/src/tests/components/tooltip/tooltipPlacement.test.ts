/**
 * Where the one Curio tooltip goes, as a pure function of the target's box on
 * screen, the tooltip's size and the window's: above the target, centered on
 * it, 6 px away; below it when there is no room above; shifted to stay 8 px
 * inside the window. The tool rail's buttons and its palette rows open it to
 * the right, a drawer's close X below it, above only when there is no room
 * below, and a chart's data tooltip goes where the pointer is, by the same
 * rules.
 *
 * Its size caps are pure too: plain text is at most 320 px wide, a preview at
 * most 480 x 360 px, and neither is wider than the window less 16 px.
 *
 * The numbers are the plan's, written out, so a change to any of them shows
 * here.
 */
import { placeTooltip, tooltipMaxSize, visiblePart } from "../../../components/tooltip/tooltipPlacement";

/** A box as getBoundingClientRect gives it. */
function box(left: number, top: number, width: number, height: number) {
  return { left, top, width, height, right: left + width, bottom: top + height, x: left, y: top };
}

const WINDOW = { width: 1000, height: 800 };
const SIZE = { width: 120, height: 40 };

describe("above the target", () => {
  test("centered on it, 6 px above it", () => {
    // Centered on x = 420: 420 - 60. Its bottom 6 px above the target's top.
    expect(placeTooltip({ target: box(400, 300, 40, 20), size: SIZE, viewport: WINDOW, side: "top" })).toEqual({
      left: 360,
      top: 254,
      placement: "top",
    });
  });

  test("above is the default side", () => {
    expect(placeTooltip({ target: box(400, 300, 40, 20), size: SIZE, viewport: WINDOW })).toEqual({
      left: 360,
      top: 254,
      placement: "top",
    });
  });

  test("below it, 6 px away, when there is no room above", () => {
    // Above, its top would be 20 - 6 - 40 = -26, out of the window.
    expect(placeTooltip({ target: box(400, 20, 40, 20), size: SIZE, viewport: WINDOW })).toEqual({
      left: 360,
      top: 46,
      placement: "bottom",
    });
  });

  test("shifted right to stay 8 px inside the window's left edge", () => {
    // Centered on x = 8 it would start at -52.
    expect(placeTooltip({ target: box(0, 300, 16, 16), size: SIZE, viewport: WINDOW })).toEqual({
      left: 8,
      top: 254,
      placement: "top",
    });
  });

  test("shifted left to stay 8 px inside the window's right edge", () => {
    // Centered on x = 992 it would end at 1052; it ends at 1000 - 8 instead.
    expect(placeTooltip({ target: box(984, 300, 16, 16), size: SIZE, viewport: WINDOW })).toEqual({
      left: 872,
      top: 254,
      placement: "top",
    });
  });
});

describe("to the right, for the tool rail's buttons and its palette rows", () => {
  test("6 px right of the row, centered on it from top to bottom", () => {
    expect(placeTooltip({ target: box(40, 300, 200, 24), size: SIZE, viewport: WINDOW, side: "right" })).toEqual({
      left: 246,
      top: 292,
      placement: "right",
    });
  });

  test("shifted up to stay 8 px inside the window's bottom edge", () => {
    // Centered on y = 788 it would end at 808; it ends at 800 - 8 instead.
    expect(placeTooltip({ target: box(40, 780, 200, 16), size: SIZE, viewport: WINDOW, side: "right" })).toEqual({
      left: 246,
      top: 752,
      placement: "right",
    });
  });
});

describe("below the target, for a drawer's close X", () => {
  test("centered on it, 6 px below it", () => {
    // Its top 6 px under the target's bottom, 300 + 20.
    expect(placeTooltip({ target: box(400, 300, 40, 20), size: SIZE, viewport: WINDOW, side: "bottom" })).toEqual({
      left: 360,
      top: 326,
      placement: "bottom",
    });
  });

  test("below it where there is room above too: an X under the top bar", () => {
    // Above, its top would be 83 - 6 - 40 = 37, over the bar. Centered on
    // x = 966 it would end at 1026; it ends at 1000 - 8 instead.
    expect(placeTooltip({ target: box(952, 83, 28, 28), size: SIZE, viewport: WINDOW, side: "bottom" })).toEqual({
      left: 872,
      top: 117,
      placement: "bottom",
    });
  });

  test("above it, 6 px away, when there is no room below", () => {
    // Below, it would end at 770 + 20 + 6 + 40 = 836, past 800 - 8.
    expect(placeTooltip({ target: box(400, 770, 40, 20), size: SIZE, viewport: WINDOW, side: "bottom" })).toEqual({
      left: 360,
      top: 724,
      placement: "top",
    });
  });

  test("below it when there is room on neither side", () => {
    // Below, it would end at 10 + 780 + 6 + 40 = 836, past 800 - 8; above,
    // its top would be 10 - 6 - 40 = -36, out of the window.
    expect(placeTooltip({ target: box(400, 10, 40, 780), size: SIZE, viewport: WINDOW, side: "bottom" })).toEqual({
      left: 360,
      top: 796,
      placement: "bottom",
    });
  });

  test("below it up to 8 px from the window's bottom edge, above it past that", () => {
    // Below, it would end at 726 + 20 + 6 + 40 = 792, which is 800 - 8: it fits.
    expect(placeTooltip({ target: box(400, 726, 40, 20), size: SIZE, viewport: WINDOW, side: "bottom" })).toEqual({
      left: 360,
      top: 752,
      placement: "bottom",
    });
    // 4 px lower it would end at 796, past 800 - 8: above, 6 px over the target.
    expect(placeTooltip({ target: box(400, 730, 40, 20), size: SIZE, viewport: WINDOW, side: "bottom" })).toEqual({
      left: 360,
      top: 684,
      placement: "top",
    });
  });
});

describe("at the pointer, for a chart's data tooltip", () => {
  const chart = box(100, 100, 600, 400);

  test("above the pointer, centered on it, 6 px away, wherever the chart is", () => {
    const placed = { left: 240, top: 204, placement: "top" };
    expect(
      placeTooltip({ target: chart, size: SIZE, viewport: WINDOW, side: "pointer", pointer: { x: 300, y: 250 } }),
    ).toEqual(placed);
    // The chart's own box does not move it: the pointer does.
    expect(
      placeTooltip({ target: box(0, 0, 900, 700), size: SIZE, viewport: WINDOW, side: "pointer", pointer: { x: 300, y: 250 } }),
    ).toEqual(placed);
  });

  test("below the pointer when there is no room above it", () => {
    expect(
      placeTooltip({ target: chart, size: SIZE, viewport: WINDOW, side: "pointer", pointer: { x: 300, y: 30 } }),
    ).toEqual({ left: 240, top: 36, placement: "bottom" });
  });

  test("shifted to stay 8 px inside the window", () => {
    expect(
      placeTooltip({ target: chart, size: SIZE, viewport: WINDOW, side: "pointer", pointer: { x: 990, y: 250 } }),
    ).toEqual({ left: 872, top: 204, placement: "top" });
  });
});

describe("beside the part of a target its list shows", () => {
  // A list that shows from y = 100 to 500, under the tabs of a drawer.
  const list = box(0, 100, 300, 400);

  test("a target in view is whole", () => {
    expect(visiblePart(box(16, 140, 72, 72), list)).toEqual({ left: 16, top: 140, width: 72, height: 72 });
  });

  test("one cut at the top is the part below the list's top edge", () => {
    expect(visiblePart(box(16, 64, 72, 72), list)).toEqual({ left: 16, top: 100, width: 72, height: 36 });
  });

  test("one cut at the bottom is the part above the list's bottom edge", () => {
    expect(visiblePart(box(16, 460, 72, 72), list)).toEqual({ left: 16, top: 460, width: 72, height: 40 });
  });

  test("one that none of the list shows is itself", () => {
    const hidden = box(16, 20, 72, 72);
    expect(visiblePart(hidden, list)).toBe(hidden);
  });

  test("a tooltip to the right goes beside the part in view", () => {
    // The whole square's middle is at y = 100, on the list's top edge; the
    // 36 px in view are 100 to 136, middle 118, and a 40 px tooltip centered
    // there starts at 98.
    expect(
      placeTooltip({ target: visiblePart(box(16, 64, 72, 72), list), size: SIZE, viewport: WINDOW, side: "right" }),
    ).toEqual({ left: 94, top: 98, placement: "right" });
  });
});

describe("how large it may grow", () => {
  test("plain text is at most 320 px wide", () => {
    expect(tooltipMaxSize("text", { width: 1280, height: 800 }).maxWidth).toBe(320);
  });

  test("a preview is at most 480 x 360 px", () => {
    expect(tooltipMaxSize("preview", { width: 1280, height: 800 })).toEqual({ maxWidth: 480, maxHeight: 360 });
  });

  test("neither is wider than the window less 16 px", () => {
    expect(tooltipMaxSize("preview", { width: 400, height: 800 }).maxWidth).toBe(384);
    expect(tooltipMaxSize("text", { width: 300, height: 600 }).maxWidth).toBe(284);
  });
});
