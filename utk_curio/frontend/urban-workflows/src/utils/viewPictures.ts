/**
 * What an agent's view.picture reads from a view: the picture this tab draws
 * of it now, with the view's own code, as the person sees it
 * (agents/application/view_pictures.py).
 *
 * A node's view is one its template declares in its manifest (`view`), and
 * its tab draws it by the way the template's behavior registers beside its
 * hook (registry/behaviorRegistry `registerBehavior`, a `BehaviorPicture`),
 * which the ask names; a behavior that registers none draws no picture
 * (`no-picture`). The built-in behaviors register `pictureOfTheMountedView`,
 * as a package's `behaviors.js` can through `window.curio`: each view hands
 * over its drawer here as it mounts (`providePicture`). A Vega-Lite chart
 * draws through its view's own `toCanvas`, which its `toImageURL` draws
 * through too (hook/useVega), and an Autark node draws one of its maps in the
 * frame that renders it (adapters/node/autkMapDrawing `mapPicture`) and one
 * of its plots from the SVG autk-plot drew (`plotPicture`, `svgPicture`).
 * Each picture is at most `PICTURE_MAX_SIDE` pixels on its longer side and
 * `PICTURE_MAX_BYTES` bytes, the bounds the server checks
 * (`contracts/agentPictures.json`): drawn at a smaller scale when the view is
 * larger, and encoded again smaller while its PNG takes more bytes. A tab
 * that cannot draw a picture says in its console which check declined it
 * (`drawFailed`).
 */
import agentPictures from "../contracts/agentPictures.json";

/** Why a tab drew no picture of a view, as the server reads it. */
export type PictureDecline = "not-drawn" | "no-view" | "no-picture" | "draw-failed";

/** The most pixels a picture has on its longer side. */
export const PICTURE_MAX_SIDE: number = agentPictures.maxSide;
/** The most bytes a picture's PNG takes. */
export const PICTURE_MAX_BYTES: number = agentPictures.maxBytes;
/** Every reason a tab may give for drawing no picture. */
export const PICTURE_DECLINES = agentPictures.declines as readonly PictureDecline[];

/** A picture of a view, or why none was drawn. */
export type ViewPicture = { png: Blob; width: number; height: number } | { declined: PictureDecline };

/** How the console's line begins when a tab could not draw a picture. */
export const PICTURE_WARNING = "[view.picture]";

/** A picture this tab could not draw (`draw-failed`), the console saying
 * which check declined it, *why*, so that a browser log tells. */
export function drawFailed(why: string, ...detail: unknown[]): ViewPicture {
  console.warn(`${PICTURE_WARNING} draw-failed: ${why}`, ...detail);
  return { declined: "draw-failed" };
}

/** What draws a view: *view* names one map or plot of an Autark node by its
 * id; null is a chart, or the node's first map (its first plot when it draws
 * no map). */
export type PictureDrawer = (view: string | null) => Promise<ViewPicture>;

/** How a behavior draws a picture of a view of node *nodeId* in this tab,
 * which it registers beside its hook (registry/behaviorRegistry): *view* as
 * a `PictureDrawer` reads it. */
export type BehaviorPicture = (nodeId: string, view: string | null) => Promise<ViewPicture>;

const drawers = new Map<string, PictureDrawer>();

/** Hand over what draws the view *nodeId*. Returns what takes it back, for an unmount. */
export function providePicture(nodeId: string, drawer: PictureDrawer): () => void {
  drawers.set(nodeId, drawer);
  return () => {
    if (drawers.get(nodeId) === drawer) drawers.delete(nodeId);
  };
}

/** What draws the view *nodeId* in this tab, or null when no view of it is mounted. */
export function pictureDrawerOf(nodeId: string): PictureDrawer | null {
  return drawers.get(nodeId) ?? null;
}

/** The way the built-in behaviors register to draw a picture: by the drawer
 * the node's mounted view handed over (`providePicture`). A tab that holds no
 * view of the node has drawn nothing. */
export const pictureOfTheMountedView: BehaviorPicture = async (nodeId, view) => {
  const drawer = pictureDrawerOf(nodeId);
  return drawer ? drawer(view) : { declined: "not-drawn" };
};

/** The scale that brings a picture of *width* by *height* within *maxSide*
 * on its longer side: 1 when it fits. */
export function scaleWithin(width: number, height: number, maxSide: number = PICTURE_MAX_SIDE): number {
  const longer = Math.max(width, height);
  return longer > maxSide ? maxSide / longer : 1;
}

/** The size *width* by *height* takes at *scale*: whole pixels, at least one.
 * At `scaleWithin`'s scale the longer side is `PICTURE_MAX_SIDE` at most. */
export function sizeAt(width: number, height: number, scale: number): { width: number; height: number } {
  const side = (length: number) => Math.max(1, Math.round(length * scale));
  return { width: side(width), height: side(height) };
}

/** A copy of *source*, *width* by *height*, drawn at *scale* on a canvas of
 * its own; null when the page gives no 2D context. */
export function scaledCopy(
  source: CanvasImageSource,
  width: number,
  height: number,
  scale: number,
): HTMLCanvasElement | null {
  const size = sizeAt(width, height, scale);
  const copy = document.createElement("canvas");
  copy.width = size.width;
  copy.height = size.height;
  const context = copy.getContext("2d");
  if (!context) return null;
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  context.drawImage(source, 0, 0, size.width, size.height);
  return copy;
}

/** Whether *canvas* holds one pixel that is not wholly transparent: a WebGPU
 * canvas can read back blank, as one read when no frame rendered it does. */
export function drawsSomething(canvas: HTMLCanvasElement): boolean {
  const context = canvas.getContext("2d");
  if (!context || canvas.width === 0 || canvas.height === 0) return false;
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
  for (let alpha = 3; alpha < pixels.length; alpha += 4) {
    if (pixels[alpha] !== 0) return true;
  }
  return false;
}

/** The PNG of *canvas*, or null when it cannot be read (a canvas that drew
 * an image of another site's). The canvas's own `toBlob` takes its picture
 * as it is called, here, and only encodes it later. */
export function pngOf(canvas: HTMLCanvasElement): Promise<Blob | null> {
  return new Promise((resolve) => {
    try {
      canvas.toBlob((blob) => resolve(blob), "image/png");
    } catch {
      resolve(null);
    }
  });
}

/** How much smaller each side gets when a PNG takes too many bytes, and how
 * many times a picture is encoded before it is given up. */
const SHRINK = 0.7;
const ENCODINGS = 6;

/** The picture of *canvas* within the bounds: its PNG, encoded again at a
 * smaller size while it takes more than `PICTURE_MAX_BYTES` bytes. A canvas
 * already within `PICTURE_MAX_SIDE` is taken as it is. */
export async function pictureWithinBounds(canvas: HTMLCanvasElement): Promise<ViewPicture> {
  let current = canvas;
  for (let encoded = 0; encoded < ENCODINGS; encoded++) {
    const png = await pngOf(current);
    if (!png) return drawFailed(`the PNG of the ${current.width} x ${current.height} picture could not be made`);
    if (png.size <= PICTURE_MAX_BYTES) return { png, width: current.width, height: current.height };
    const smaller = scaledCopy(current, current.width, current.height, SHRINK);
    if (!smaller) return drawFailed("the page gave no 2D canvas to draw the picture smaller on");
    current = smaller;
  }
  return drawFailed(`the picture's PNG still took more than ${PICTURE_MAX_BYTES} bytes after ${ENCODINGS} encodings`);
}

/** What a Vega view gives for its pictures: its own drawing on a canvas, at a scale. */
export interface DrawsOnACanvas {
  toCanvas: (scaleFactor?: number) => Promise<HTMLCanvasElement>;
}

/**
 * The picture of a Vega view as it shows now: drawn by the view itself
 * (`toCanvas`, which its `toImageURL` draws through), again at a smaller
 * scale when it is larger than the bounds. A view laid out at no size has
 * drawn nothing.
 */
export async function vegaPicture(view: DrawsOnACanvas): Promise<ViewPicture> {
  const drawn = await view.toCanvas(1);
  if (!drawn.width || !drawn.height) return { declined: "not-drawn" };
  const scale = scaleWithin(drawn.width, drawn.height);
  return pictureWithinBounds(scale < 1 ? await view.toCanvas(scale) : drawn);
}

/** What loads an SVG's markup, as a data URL, into an image a canvas draws. */
export type ImageLoader = (url: string) => Promise<CanvasImageSource>;

/** The image *url* loads as in this page; it fails when the page cannot load it. */
export function loadImage(url: string): Promise<CanvasImageSource> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("the page could not load it"));
    image.src = url;
  });
}

/** The CSS an SVG drawn inline takes from the page, which an image of its
 * markup alone would not. */
const INHERITED = ["font-family", "font-size", "font-weight", "color"] as const;

/** How long *svg* is along *side*, in whole pixels: as its attribute writes
 * it in pixels, else as it is laid out; 0 when neither says. */
function svgLength(svg: SVGSVGElement, side: "width" | "height"): number {
  const written = (svg.getAttribute(side) ?? "").trim();
  const pixels = /^\d+(\.\d+)?(px)?$/.test(written) ? Number.parseFloat(written) : 0;
  return Math.round(pixels || (side === "width" ? svg.clientWidth : svg.clientHeight));
}

/**
 * The picture of *svg*, a drawing inline in the page, as it shows now: a
 * copy of its markup, with the font and color it takes from the page written
 * on it, loaded as an image (*load*) and drawn on white at the scale that
 * brings it within the bounds. An SVG of no size has drawn nothing.
 */
export async function svgPicture(svg: SVGSVGElement, load: ImageLoader = loadImage): Promise<ViewPicture> {
  const width = svgLength(svg, "width");
  const height = svgLength(svg, "height");
  if (!width || !height) return { declined: "not-drawn" };
  const copy = svg.cloneNode(true) as SVGSVGElement;
  copy.setAttribute("width", String(width));
  copy.setAttribute("height", String(height));
  const shown = window.getComputedStyle(svg);
  for (const property of INHERITED) {
    const value = shown.getPropertyValue(property);
    if (value && !copy.style.getPropertyValue(property)) copy.style.setProperty(property, value);
  }
  const markup = new XMLSerializer().serializeToString(copy);
  let image: CanvasImageSource;
  try {
    image = await load(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(markup)}`);
  } catch (error) {
    return drawFailed(`the ${width} x ${height} SVG did not load as an image:`, error);
  }
  const size = sizeAt(width, height, scaleWithin(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = size.width;
  canvas.height = size.height;
  const context = canvas.getContext("2d");
  if (!context) return drawFailed("the page gave no 2D canvas to draw the SVG on");
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, size.width, size.height);
  context.drawImage(image, 0, 0, size.width, size.height);
  return pictureWithinBounds(canvas);
}
