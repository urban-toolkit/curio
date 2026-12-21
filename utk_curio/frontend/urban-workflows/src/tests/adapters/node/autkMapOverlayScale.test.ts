/**
 * What autk-map draws over a map, the arrows of `flows` and the region or arrow
 * a person is drawing, is on the map at every zoom of Curio's canvas
 * (adapters/node/autkMapOverlayScale).
 *
 * The maps are the ones of the autk-map Curio installs, with its own overlays.
 * jsdom lays nothing out, so each map gets its sizes here: a canvas of 600 by
 * 400 laid-out pixels, 8 right of and 6 below its holder's corner, shown at the
 * zoom a test names. An overlay's svg fills the holder, inside the scaled
 * canvas, so one of its points shows on the page at the holder's corner plus
 * the zoom times the point.
 */
import * as path from "path";
import { attachMapOverlayScale } from "../../../adapters/node/autkMapOverlayScale";

// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

// The autk-map build the app bundles, as CommonJS. A map is made without
// WebGPU, which only its `init()` asks for.
const { AutkMap } = require(path.resolve(
  __dirname, "../../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs",
));
const { NamedSelection } = require("@urban-toolkit/autk-core");

type XY = [number, number];

/** The page's place of the holder's corner, and of the canvas in the holder, laid out. */
const HOLDER: XY = [40, 30];
const INSET: XY = [8, 6];
const FROM: XY = [-87.632, 41.88];
const TO: XY = [-87.618, 41.881];

type Shown = {
  map: any;
  holder: HTMLElement;
  /** The canvas's zoom, as a test sets it. */
  zoom: number;
  stop: () => void;
  /** Where a point of an overlay shows on the page. */
  onPage: (point: number[]) => XY;
  /** Where the map shows a longitude and latitude on the page. */
  placeOf: (lonLat: XY) => XY;
};
const made: Shown[] = [];

/** Let the page run a frame, then what watches its elements. */
const frame = () => new Promise<void>((done) => {
  requestAnimationFrame(() => { setTimeout(done, 0); });
});

/** A map shown at *zoom*, started as autk-grammar starts it, with what autk-map draws over it put on it. */
async function shownMap(zoom: number): Promise<Shown> {
  const holder = document.createElement("div");
  const canvas = document.createElement("canvas");
  holder.appendChild(canvas);
  document.body.appendChild(holder);
  const box = (left: number, top: number, width: number, height: number) =>
    ({ left, top, width, height, right: left + width, bottom: top + height }) as DOMRect;
  const map = new AutkMap(canvas);
  const shown: Shown = {
    map, holder, zoom,
    stop: () => undefined,
    onPage: ([x, y]) => [HOLDER[0] + x * shown.zoom, HOLDER[1] + y * shown.zoom],
    placeOf: ([lon, lat]) => {
      const [x, y] = map.lonLatToScreen(lon, lat);
      const { left, top } = canvas.getBoundingClientRect();
      return [left + x, top + y];
    },
  };
  made.push(shown);
  holder.getBoundingClientRect = () => box(HOLDER[0], HOLDER[1], 616 * shown.zoom, 412 * shown.zoom);
  canvas.getBoundingClientRect = () => box(
    HOLDER[0] + INSET[0] * shown.zoom, HOLDER[1] + INSET[1] * shown.zoom, 600 * shown.zoom, 400 * shown.zoom);
  Object.defineProperties(canvas, {
    offsetWidth: { get: () => 600 }, offsetHeight: { get: () => 400 }, clientHeight: { get: () => 400 },
  });
  shown.stop = attachMapOverlayScale(canvas);
  // jsdom has nothing to draw with: a frame only builds the camera's matrices, as autk-map's does first.
  jest.spyOn(map, "render").mockImplementation(() => map.camera.update());
  await map.init();
  map.draw();
  map.setView({ center: { longitude: -87.625, latitude: 41.88 }, zoom: 14 });
  await frame();
  return shown;
}

/** The points of *shape*, as its svg counts them. */
const pointsOf = (shape: Element | null): number[][] =>
  shape!.getAttribute("points")!.split(" ").map((point) => point.split(",").map(Number));

/** *actual* is at *expected*, to a fifth of a pixel: autk-map writes a point to a tenth of a displayed one. */
function expectAt(actual: number[], expected: number[]): void {
  expect(actual).toHaveLength(2);
  actual.forEach((value, i) => expect(Math.abs(value - expected[i])).toBeLessThanOrEqual(0.2));
}

/** The trips from one region to another, whose arrow runs FROM to TO, on *shown*'s map. */
async function drawTrips({ map }: Shown): Promise<void> {
  const region = (west: number, east: number) => ({
    kind: "region",
    ring: [[west, 41.875], [east, 41.875], [east, 41.885], [west, 41.885], [west, 41.875]],
  });
  const trips = new NamedSelection("Trips", "#126a82");
  trips.addFlow({ from: region(-87.64, -87.63), to: region(-87.62, -87.61), a: FROM, b: TO });
  map.addNamedSelection(trips);
  await frame();
}

/** The points of the arrow on *shown*'s map: its shaft's, then its head's. */
function arrowOf({ holder }: Shown): number[][][] {
  const lines = holder.querySelectorAll(".autk-selection-overlay polyline");
  expect(lines).toHaveLength(2);
  return Array.from(lines).map(pointsOf);
}

/** The arrow whose lines are *shaft* and *head* runs from *start* to *end* on the page, its head of autk-map's own size. */
function expectArrow({ onPage }: Shown, [shaft, head]: number[][][], start: XY, end: XY): void {
  expectAt(onPage(shaft[0]), start);
  expectAt(onPage(shaft[shaft.length - 1]), end);
  const [arm, tip, other] = head;
  expectAt(onPage(tip), end);
  // 14 pixels of the node's, whatever the zoom, as the width of its line is.
  [arm, other].forEach((point) => expect(Math.hypot(point[0] - tip[0], point[1] - tip[1])).toBeCloseTo(14, 0));
}

/** Send *overlay* a mouse's *type* event at a place of the page. */
function send(overlay: Element, type: string, [clientX, clientY]: XY): void {
  overlay.dispatchEvent(new MouseEvent(type, { clientX, clientY, button: 0, bubbles: true, cancelable: true }));
}

beforeEach(() => {
  // Without WebGPU, `init()` says so, then sets up the rest.
  jest.spyOn(console, "error").mockImplementation(() => undefined);
  jest.spyOn(console, "warn").mockImplementation(() => undefined);
});

afterEach(() => {
  made.splice(0).forEach(({ map, stop }) => { stop(); map.destroy(); });
  document.body.innerHTML = "";
  jest.restoreAllMocks();
});

describe("the arrow of a map's flows", () => {
  test.each([0.4, 1, 1.5])("runs between the places the map shows on a canvas at zoom %s", async (zoom) => {
    const shown = await shownMap(zoom);
    await drawTrips(shown);
    expectArrow(shown, arrowOf(shown), shown.placeOf(FROM), shown.placeOf(TO));
  });

  test("is still on the map at the canvas's next zoom, where autk-map draws nothing anew", async () => {
    const shown = await shownMap(0.4);
    await drawTrips(shown);
    const drawn = arrowOf(shown);
    shown.zoom = 1.5;
    await frame();
    expect(arrowOf(shown)).toEqual(drawn);
    expectArrow(shown, drawn, shown.placeOf(FROM), shown.placeOf(TO));
  });

  test("follows the map as its view moves", async () => {
    const shown = await shownMap(0.4);
    await drawTrips(shown);
    const before = shown.placeOf(TO);
    shown.map.camera.translate(0.1, 0.05);
    await frame();
    const after = shown.placeOf(TO);
    expect(Math.hypot(after[0] - before[0], after[1] - before[1])).toBeGreaterThan(10);
    expectArrow(shown, arrowOf(shown), shown.placeOf(FROM), after);
  });

  test("is left as autk-map writes it once the caller disposes: in the pixels the screen shows, off the map", async () => {
    const shown = await shownMap(0.4);
    shown.stop();
    await drawTrips(shown);
    const [, [, tip]] = arrowOf(shown);
    const place = shown.placeOf(TO);
    expectAt(tip, [place[0] - HOLDER[0], place[1] - HOLDER[1]]);
    expect(Math.hypot(shown.onPage(tip)[0] - place[0], shown.onPage(tip)[1] - place[1])).toBeGreaterThan(50);
  });
});

describe("what a person is drawing on a map", () => {
  /** Points of the overlay inside the map, as places of the page. */
  const placesOf = (shown: Shown, points: XY[]) => points.map((point) => shown.onPage(point));

  test.each([0.5, 1.25])("a region runs through the points they click, up to the pointer, at zoom %s", async (zoom) => {
    const shown = await shownMap(zoom);
    shown.map.setSelectionTool("polygon");
    const overlay = shown.holder.querySelector(".autk-draw-overlay")!;
    const [first, second, third, pointer] = placesOf(shown, [[200, 100], [300, 120], [260, 240], [180, 200]]);
    [first, second, third].forEach((click) => send(overlay, "pointerup", click));
    send(overlay, "pointermove", pointer);
    await frame();

    const ring = pointsOf(overlay.querySelector("polygon")).map(shown.onPage);
    expect(ring).toHaveLength(4);
    [first, second, third, pointer].forEach((place, i) => expectAt(ring[i], place));
    const corners = Array.from(overlay.querySelectorAll("circle"))
      .map((circle) => shown.onPage(["cx", "cy"].map((at) => Number(circle.getAttribute(at)))));
    expect(corners).toHaveLength(3);
    [first, second, third].forEach((place, i) => expectAt(corners[i], place));
  });

  test.each([0.5, 1.25])("an arrow runs from the press to the pointer, at zoom %s", async (zoom) => {
    const shown = await shownMap(zoom);
    shown.map.setSelectionTool("arrow");
    const overlay = shown.holder.querySelector(".autk-draw-overlay")!;
    // jsdom captures no pointer.
    Object.assign(overlay, { setPointerCapture: () => undefined, hasPointerCapture: () => false });
    const [press, pointer] = placesOf(shown, [[200, 100], [400, 250]]);
    send(overlay, "pointerdown", press);
    send(overlay, "pointermove", pointer);
    await frame();
    expectArrow(shown, Array.from(overlay.querySelectorAll("polyline")).map(pointsOf), press, pointer);
  });
});
