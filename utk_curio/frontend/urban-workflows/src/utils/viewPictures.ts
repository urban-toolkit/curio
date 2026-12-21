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
 * frame that renders it, with the legend the tab shows over it drawn in
 * (adapters/node/autkMapDrawing `mapPicture`, `overlayOf`), and one of its
 * plots from the SVG autk-plot drew (`plotPicture`, `svgPicture`).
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

const SVG_NS = "http://www.w3.org/2000/svg";
/** Where a word's baseline sits in the box the page lays it out in, from its top. */
const BASELINE = 0.8;

/** An element the page shows over a canvas, drawn as an SVG of its own
 * (`overlayOf`): its markup, and where it shows over the canvas, in the
 * canvas's own pixels. */
export interface Overlay {
  markup: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Where an overlay's own units start on the page, and how many of the
 * page's pixels one of them takes: the zoom the page shows its element at,
 * as the canvas's pane scales its nodes. Its units are the CSS pixels the
 * element is laid out in, which its fonts and borders are given in. */
interface Frame {
  left: number;
  top: number;
  zoom: number;
}

/** A length as the overlay's markup writes it: two decimals at most. */
const length = (value: number) => String(Math.round(value * 100) / 100);

/** Where the page shows *box*, in *frame*'s units. */
function placed(box: DOMRect, frame: Frame): { x: number; y: number; width: number; height: number } {
  return {
    x: (box.left - frame.left) / frame.zoom,
    y: (box.top - frame.top) / frame.zoom,
    width: box.width / frame.zoom,
    height: box.height / frame.zoom,
  };
}

/** *text* as XML writes it in a text or an attribute. */
function xml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

/** Whether a computed color paints nothing. */
function paintsNothing(color: string): boolean {
  return !color || color === "transparent" || /^rgba\([^)]*,\s*0(\.0+)?\s*\)$/.test(color);
}

/** The attributes an SVG text is drawn in: the font and color of *shown*,
 * an element's computed style. */
function fontOf(shown: CSSStyleDeclaration): string {
  const attributes: Array<[string, string]> = [
    ["font-family", shown.fontFamily], ["font-size", shown.fontSize], ["font-weight", shown.fontWeight],
    ["font-style", shown.fontStyle], ["fill", shown.color],
  ];
  return attributes.filter(([, value]) => value).map(([name, value]) => `${name}="${xml(value)}"`).join(" ");
}

/** *word* as the page shows it, with its element's `text-transform`. */
function transformed(word: string, transform: string): string {
  if (transform === "uppercase") return word.toUpperCase();
  if (transform === "lowercase") return word.toLowerCase();
  if (transform === "capitalize") return word.charAt(0).toUpperCase() + word.slice(1);
  return word;
}

/** The background and borders of an element the page shows at *box*, whose
 * computed style is *shown*, as rects in *frame*. */
function boxOf(box: DOMRect, frame: Frame, shown: CSSStyleDeclaration): string[] {
  if (!box.width || !box.height) return [];
  const { x, y, width: across, height: down } = placed(box, frame);
  const rect = (left: number, top: number, width: number, height: number, fill: string, radius = 0) =>
    `<rect x="${length(left)}" y="${length(top)}" width="${length(width)}" height="${length(height)}"`
    + `${radius ? ` rx="${length(radius)}"` : ""} fill="${xml(fill)}"/>`;
  const drawn: string[] = [];
  if (!paintsNothing(shown.backgroundColor)) {
    drawn.push(rect(x, y, across, down, shown.backgroundColor, Number.parseFloat(shown.borderTopLeftRadius) || 0));
  }
  for (const side of ["top", "right", "bottom", "left"] as const) {
    const width = Number.parseFloat(shown.getPropertyValue(`border-${side}-width`)) || 0;
    const style = shown.getPropertyValue(`border-${side}-style`);
    const color = shown.getPropertyValue(`border-${side}-color`);
    if (!width || style === "none" || style === "hidden" || paintsNothing(color)) continue;
    if (side === "top") drawn.push(rect(x, y, across, width, color));
    else if (side === "bottom") drawn.push(rect(x, y + down - width, across, width, color));
    else if (side === "left") drawn.push(rect(x, y, width, down, color));
    else drawn.push(rect(x + across - width, y, width, down, color));
  }
  return drawn;
}

/** Each word of *node* where the page lays it out (a `Range` of it), as an
 * SVG text in *frame*, in its element's font and color (*shown*), as wide as
 * the page draws it. */
function wordsOf(node: Text, frame: Frame, shown: CSSStyleDeclaration): string[] {
  const drawn: string[] = [];
  const font = fontOf(shown);
  const words = /\S+/g;
  let word: RegExpExecArray | null;
  while ((word = words.exec(node.data)) !== null) {
    const range = document.createRange();
    range.setStart(node, word.index);
    range.setEnd(node, word.index + word[0].length);
    const boxes = typeof range.getClientRects === "function" ? Array.from(range.getClientRects()) : [];
    const box = boxes.find((one) => one.width > 0 && one.height > 0);
    if (!box) continue;
    const at = placed(box, frame);
    drawn.push(
      `<text x="${length(at.x)}" y="${length(at.y + at.height * BASELINE)}"`
      + ` textLength="${length(at.width)}" lengthAdjust="spacingAndGlyphs" ${font}>`
      + `${xml(transformed(word[0], shown.textTransform))}</text>`,
    );
  }
  return drawn;
}

/** *svg*, a drawing inside the overlay, as an SVG of its own at the place
 * and size the page shows it at in *frame*, with the font it takes from the
 * page written on it. */
function nestedSvg(svg: SVGElement, frame: Frame): string {
  const at = placed(svg.getBoundingClientRect(), frame);
  const copy = svg.cloneNode(true) as SVGElement;
  copy.setAttribute("x", length(at.x));
  copy.setAttribute("y", length(at.y));
  copy.setAttribute("width", length(at.width));
  copy.setAttribute("height", length(at.height));
  for (const property of ["width", "height", "display"]) copy.style.removeProperty(property);
  const shown = window.getComputedStyle(svg);
  for (const property of INHERITED) {
    const value = shown.getPropertyValue(property);
    if (value && !copy.style.getPropertyValue(property)) copy.style.setProperty(property, value);
  }
  return new XMLSerializer().serializeToString(copy);
}

/** *element* and what it holds, as SVG in *frame*: each element's
 * background and borders, each word, and each SVG drawing whole; an
 * element the page hides draws nothing. */
function painted(element: Element, frame: Frame, box: DOMRect = element.getBoundingClientRect()): string[] {
  const shown = window.getComputedStyle(element);
  if (shown.display === "none" || shown.visibility === "hidden") return [];
  const drawn = boxOf(box, frame, shown);
  for (const child of Array.from(element.childNodes)) {
    if (child.nodeType === Node.TEXT_NODE) drawn.push(...wordsOf(child as Text, frame, shown));
    else if (child instanceof Element && child.namespaceURI === SVG_NS && child.localName === "svg") {
      drawn.push(nestedSvg(child as SVGElement, frame));
    } else if (child instanceof Element) drawn.push(...painted(child, frame));
  }
  return drawn;
}

/**
 * *element*, which the page shows over *canvas* (a map's legend), drawn as
 * plain SVG, which a canvas reads back as it draws it: its backgrounds and
 * borders, its words where the page lays them out, and its SVG drawings,
 * within its rounded corners; and where it shows over the canvas, in the
 * canvas's own pixels. Read from the page's layout as it is called, at the
 * zoom the page shows it at. Null when the page hides it or lays it out at
 * no size.
 */
export function overlayOf(element: Element, canvas: HTMLCanvasElement): Overlay | null {
  const shown = window.getComputedStyle(element);
  if (shown.display === "none" || shown.visibility === "hidden") return null;
  const box = element.getBoundingClientRect();
  const under = canvas.getBoundingClientRect();
  if (!box.width || !box.height || !under.width || !under.height) return null;
  const across = canvas.width / under.width;
  const down = canvas.height / under.height;
  // The width the page lays it out at, against the width it shows: 1 where
  // the page gives no layout.
  const laidOut = element instanceof HTMLElement ? element.offsetWidth : 0;
  const frame: Frame = { left: box.left, top: box.top, zoom: laidOut ? box.width / laidOut : 1 };
  const own = placed(box, frame);
  const radius = Number.parseFloat(shown.borderTopLeftRadius) || 0;
  const corners = radius
    ? `<defs><clipPath id="corners"><rect width="${length(own.width)}" height="${length(own.height)}"`
      + ` rx="${length(radius)}"/></clipPath></defs>`
    : "";
  const markup = `<svg xmlns="${SVG_NS}" width="${length(box.width * across)}" height="${length(box.height * down)}"`
    + ` viewBox="0 0 ${length(own.width)} ${length(own.height)}">${corners}`
    + `<g${radius ? ' clip-path="url(#corners)"' : ""}>${painted(element, frame, box).join("")}</g></svg>`;
  return {
    markup,
    x: (box.left - under.left) * across,
    y: (box.top - under.top) * down,
    width: box.width * across,
    height: box.height * down,
  };
}
