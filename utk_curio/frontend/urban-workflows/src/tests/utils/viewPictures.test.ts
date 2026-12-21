/**
 * What an agent's view.picture reads from a view (utils/viewPictures): the
 * drawer each view hands over as it mounts, and the picture it draws within
 * the bounds the server checks. A Vega-Lite chart draws through its view's
 * own `toCanvas`, again at a smaller scale when it is larger than the
 * bounds; a picture whose PNG takes too many bytes is encoded again smaller,
 * and one that never fits is a draw that failed, the console saying which
 * check declined it. An Autark node's plot is drawn from the SVG autk-plot
 * drew in its element, on white, within the same bounds; a plot drawn as
 * HTML alone has no picture.
 */
import { plotPicture } from "../../adapters/node/autkMapDrawing";
import {
  PICTURE_MAX_BYTES,
  PICTURE_MAX_SIDE,
  PICTURE_WARNING,
  pictureDrawerOf,
  pictureOfTheMountedView,
  pictureWithinBounds,
  providePicture,
  scaleWithin,
  sizeAt,
  svgPicture,
  vegaPicture,
} from "../../utils/viewPictures";

/** Every canvas of the page draws on a stand-in context, and its PNG takes
 * *bytesOf* its size in bytes: jsdom draws nothing. */
function standInCanvases(bytesOf: (width: number, height: number) => number) {
  const drawn: Array<[number, number]> = [];
  jest.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    return {
      imageSmoothingEnabled: false,
      imageSmoothingQuality: "low",
      fillStyle: "",
      fillRect: () => undefined,
      drawImage: (_source: unknown, _x: number, _y: number, width: number, height: number) => {
        drawn.push([width, height]);
      },
      getImageData: () => ({ data: new Uint8ClampedArray(this.width * this.height * 4).fill(255) }),
    } as unknown as CanvasRenderingContext2D;
  } as never);
  jest.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (this: HTMLCanvasElement, done) {
    done(new Blob([new Uint8Array(bytesOf(this.width, this.height))], { type: "image/png" }));
  });
  return drawn;
}

/** A canvas *width* by *height*. */
function canvasOf(width: number, height: number): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

afterEach(() => jest.restoreAllMocks());

describe("what draws each view", () => {
  test("a view hands over its drawer as it mounts, and takes back its own alone", () => {
    const first = jest.fn();
    const second = jest.fn();
    const takeBackFirst = providePicture("n1", first);
    expect(pictureDrawerOf("n1")).toBe(first);
    const takeBackSecond = providePicture("n1", second);
    takeBackFirst();
    expect(pictureDrawerOf("n1")).toBe(second);
    takeBackSecond();
    expect(pictureDrawerOf("n1")).toBeNull();
    expect(pictureDrawerOf("n2")).toBeNull();
  });

  test("the built-in behaviors' way draws by the drawer the node's view handed over, and a node with none has drawn nothing", async () => {
    const drawer = jest.fn(async () => ({ declined: "no-view" as const }));
    const takeBack = providePicture("n1", drawer);
    try {
      expect(await pictureOfTheMountedView("n1", "towers")).toEqual({ declined: "no-view" });
      expect(drawer).toHaveBeenCalledWith("towers");
      expect(await pictureOfTheMountedView("n2", null)).toEqual({ declined: "not-drawn" });
    } finally {
      takeBack();
    }
  });
});

describe("the picture's size", () => {
  test("a view within the bounds keeps its size; a larger one is scaled to them on its longer side", () => {
    expect(scaleWithin(760, 520)).toBe(1);
    expect(scaleWithin(PICTURE_MAX_SIDE, 10)).toBe(1);
    expect(sizeAt(3200, 1000, scaleWithin(3200, 1000))).toEqual({ width: PICTURE_MAX_SIDE, height: 500 });
    expect(sizeAt(900, 4801, scaleWithin(900, 4801))).toEqual({ width: 300, height: PICTURE_MAX_SIDE });
    expect(sizeAt(5000, 1, scaleWithin(5000, 1))).toEqual({ width: PICTURE_MAX_SIDE, height: 1 });
  });
});

describe("a picture within the bounds", () => {
  test("a PNG within the bytes is taken as it is", async () => {
    standInCanvases(() => 1000);
    const picture = await pictureWithinBounds(canvasOf(760, 520));
    expect(picture).toEqual({ png: expect.any(Blob), width: 760, height: 520 });
  });

  test("a PNG that takes too many bytes is encoded again, smaller, until it fits", async () => {
    // A byte a pixel: 1600 × 1200 takes more than the bounds, 1120 × 840 fits.
    const drawn = standInCanvases((width, height) => width * height);
    const picture = await pictureWithinBounds(canvasOf(1600, 1200));
    expect(1600 * 1200).toBeGreaterThan(PICTURE_MAX_BYTES);
    expect(picture).toEqual({ png: expect.any(Blob), width: 1120, height: 840 });
    expect(drawn).toEqual([[1120, 840]]);
  });

  test("a PNG that never fits is a draw that failed, and the console says it stayed too large", async () => {
    standInCanvases(() => PICTURE_MAX_BYTES + 1);
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    expect(await pictureWithinBounds(canvasOf(400, 300))).toEqual({ declined: "draw-failed" });
    expect(warn.mock.calls).toEqual([[
      `${PICTURE_WARNING} draw-failed: the picture's PNG still took more than ${PICTURE_MAX_BYTES} bytes after 6 encodings`,
    ]]);
  });

  test("a canvas that cannot be read is a draw that failed, and the console says its PNG could not be made", async () => {
    jest.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(() => {
      throw new DOMException("The canvas has been tainted by cross-origin data.", "SecurityError");
    });
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    expect(await pictureWithinBounds(canvasOf(400, 300))).toEqual({ declined: "draw-failed" });
    expect(warn.mock.calls).toEqual([[`${PICTURE_WARNING} draw-failed: the PNG of the 400 x 300 picture could not be made`]]);
  });

  test("a PNG too large on a page that gives no 2D canvas to draw it smaller is a draw that failed, and the console says so", async () => {
    standInCanvases(() => PICTURE_MAX_BYTES + 1);
    jest.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    expect(await pictureWithinBounds(canvasOf(400, 300))).toEqual({ declined: "draw-failed" });
    expect(warn.mock.calls).toEqual([[`${PICTURE_WARNING} draw-failed: the page gave no 2D canvas to draw the picture smaller on`]]);
  });
});

describe("a Vega-Lite chart's picture", () => {
  /** A Vega view laid out at *width* by *height*, which draws itself at a scale. */
  const viewOf = (width: number, height: number) => ({
    toCanvas: jest.fn(async (scale = 1) => canvasOf(Math.round(width * scale), Math.round(height * scale))),
  });

  test("a chart within the bounds is drawn once, by its own view, at its size", async () => {
    standInCanvases(() => 1000);
    const view = viewOf(760, 520);
    expect(await vegaPicture(view)).toEqual({ png: expect.any(Blob), width: 760, height: 520 });
    expect(view.toCanvas.mock.calls).toEqual([[1]]);
  });

  test("a larger chart is drawn again by its view at the scale that brings it within the bounds", async () => {
    standInCanvases(() => 1000);
    const view = viewOf(2000, 1000);
    expect(await vegaPicture(view)).toEqual({ png: expect.any(Blob), width: PICTURE_MAX_SIDE, height: 800 });
    expect(view.toCanvas.mock.calls).toEqual([[1], [PICTURE_MAX_SIDE / 2000]]);
  });

  test("a chart laid out at no size has drawn nothing", async () => {
    standInCanvases(() => 1000);
    expect(await vegaPicture(viewOf(0, 0))).toEqual({ declined: "not-drawn" });
  });
});

describe("an Autark plot's picture", () => {
  const SVG = "http://www.w3.org/2000/svg";

  /** An SVG *width* by *height* as autk-plot draws one: its size in its
   * attributes, its marks styled inline. */
  function plotSvg(width: number, height: number): SVGSVGElement {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("class", "autk-plot");
    svg.setAttribute("width", String(width));
    svg.setAttribute("height", String(height));
    const bar = document.createElementNS(SVG, "rect");
    bar.setAttribute("width", "10");
    bar.setAttribute("height", "20");
    bar.setAttribute("style", "fill: steelblue");
    svg.appendChild(bar);
    return svg;
  }

  /** A plot's element (adapters/node/autkViews), holding *children*. */
  function plotElement(...children: Element[]): HTMLElement {
    const element = document.createElement("div");
    for (const child of children) element.appendChild(child);
    return element;
  }

  /** Loads an SVG's data URL as a stand-in image, keeping the markup of each:
   * jsdom loads no image. */
  function loader() {
    const loaded: string[] = [];
    const load = jest.fn(async (url: string) => {
      expect(url.startsWith("data:image/svg+xml;charset=utf-8,")).toBe(true);
      loaded.push(decodeURIComponent(url.slice(url.indexOf(",") + 1)));
      return canvasOf(1, 1);
    });
    return { load, loaded };
  }

  test("a plot within the bounds is its SVG's markup drawn at its size", async () => {
    const drawn = standInCanvases(() => 1000);
    const { load, loaded } = loader();
    const picture = await plotPicture(plotElement(plotSvg(760, 520)), load);
    expect(picture).toEqual({ png: expect.any(Blob), width: 760, height: 520 });
    expect(drawn).toEqual([[760, 520]]);
    expect(loaded).toHaveLength(1);
    expect(loaded[0]).toMatch(/^<svg [^>]*xmlns="http:\/\/www\.w3\.org\/2000\/svg"/);
    expect(loaded[0]).toContain('width="760"');
    expect(loaded[0]).toContain("fill: steelblue");
  });

  test("a larger plot is drawn at the scale that brings it within the side, and encoded again smaller within the bytes", async () => {
    // A byte a pixel: 1600 × 1200 takes more than the bounds, 1120 × 840 fits.
    const drawn = standInCanvases((width, height) => width * height);
    const { load } = loader();
    const picture = await plotPicture(plotElement(plotSvg(3200, 2400)), load);
    expect(picture).toEqual({ png: expect.any(Blob), width: 1120, height: 840 });
    expect(drawn).toEqual([[PICTURE_MAX_SIDE, 1200], [1120, 840]]);
    expect(1120 * 840).toBeLessThanOrEqual(PICTURE_MAX_BYTES);
  });

  test("a plot drawn as HTML alone, such as a table, has no picture", async () => {
    const { load } = loader();
    const table = document.createElement("div");
    table.className = "autk-registered-html";
    expect(await plotPicture(plotElement(table), load)).toEqual({ declined: "no-picture" });
    expect(load).not.toHaveBeenCalled();
  });

  test("a plot whose element is gone, holds nothing yet or has no size has drawn nothing", async () => {
    const { load } = loader();
    expect(await plotPicture(null, load)).toEqual({ declined: "not-drawn" });
    expect(await plotPicture(plotElement(), load)).toEqual({ declined: "not-drawn" });
    expect(await plotPicture(plotElement(plotSvg(0, 520)), load)).toEqual({ declined: "not-drawn" });
    expect(load).not.toHaveBeenCalled();
  });

  test("an SVG that does not load as an image is a draw that failed, and the console says so", async () => {
    standInCanvases(() => 1000);
    const broken = new Error("the page could not load it");
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    const picture = await svgPicture(plotSvg(760, 520), async () => {
      throw broken;
    });
    expect(picture).toEqual({ declined: "draw-failed" });
    expect(warn.mock.calls).toEqual([[`${PICTURE_WARNING} draw-failed: the 760 x 520 SVG did not load as an image:`, broken]]);
  });
});
