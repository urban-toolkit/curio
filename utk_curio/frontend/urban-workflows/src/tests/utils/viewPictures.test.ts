/**
 * What an agent's view.picture reads from a view (utils/viewPictures): the
 * drawer each view hands over as it mounts, and the picture it draws within
 * the bounds the server checks. A Vega-Lite chart draws through its view's
 * own `toCanvas`, again at a smaller scale when it is larger than the
 * bounds; a picture whose PNG takes too many bytes is encoded again smaller,
 * and one that never fits is a draw that failed.
 */
import {
  PICTURE_MAX_BYTES,
  PICTURE_MAX_SIDE,
  pictureDrawerOf,
  pictureWithinBounds,
  providePicture,
  scaleWithin,
  sizeAt,
  vegaPicture,
} from "../../utils/viewPictures";

/** Every canvas of the page draws on a stand-in context, and its PNG takes
 * *bytesOf* its size in bytes: jsdom draws nothing. */
function standInCanvases(bytesOf: (width: number, height: number) => number) {
  const drawn: Array<[number, number]> = [];
  jest.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    const canvas = this;
    return {
      imageSmoothingEnabled: false,
      imageSmoothingQuality: "low",
      drawImage: (_source: unknown, _x: number, _y: number, width: number, height: number) => {
        drawn.push([width, height]);
      },
      getImageData: () => ({ data: new Uint8ClampedArray(canvas.width * canvas.height * 4).fill(255) }),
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

  test("a PNG that never fits is a draw that failed", async () => {
    standInCanvases(() => PICTURE_MAX_BYTES + 1);
    expect(await pictureWithinBounds(canvasOf(400, 300))).toEqual({ declined: "draw-failed" });
  });

  test("a canvas that cannot be read is a draw that failed", async () => {
    jest.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(() => {
      throw new DOMException("The canvas has been tainted by cross-origin data.", "SecurityError");
    });
    expect(await pictureWithinBounds(canvasOf(400, 300))).toEqual({ declined: "draw-failed" });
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
