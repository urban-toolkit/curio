/**
 * How a Vega-Lite spec is sized to its node (#202).
 *
 * `compileGrammar` used to set `width`/`height` to `"container"`
 * unconditionally. That is wrong twice over:
 *
 * 1. **Multi-view specs discard it.** vega-lite's `normalizeAutoSize` throws
 *    both away for `vconcat` / `hconcat` / `concat` / `facet` / `repeat` and
 *    leaves `autosize: pad`, so the natural size is authoritative. The repro
 *    spec (`docs/examples/05-vega-lite-multi-view-drilldown.json`) is a
 *    top-level `vconcat` of 650x400 and 650x300 sub-views: roughly 750px of
 *    chart into a ~292px pane, clipped, with the `ResizeObserver` unable to
 *    help because `autosize: pad` ignores the container.
 * 2. **It clobbers the author's own sizing.** A spec that deliberately says
 *    `width: 800` had it overwritten with no way to opt out.
 *
 * So: leave multi-view specs alone (vega-lite would discard the injection
 * anyway, and the mount container scrolls now), and for unit/layer specs fill
 * the container only where the author has not said otherwise.
 *
 * Kept as a pure function so it is testable without mocking `vega` /
 * `vega-lite`, which are ESM and unloadable under jest.
 */

/** Top-level keys whose presence makes a spec multi-view. */
const MULTI_VIEW_KEYS = ["vconcat", "hconcat", "concat", "facet", "repeat"] as const;

export function isMultiViewSpec(spec: Record<string, unknown> | null | undefined): boolean {
  if (!spec || typeof spec !== "object") return false;
  return MULTI_VIEW_KEYS.some((key) => spec[key] != null);
}

/**
 * Applies container sizing in place and returns the same object.
 *
 * - multi-view: untouched.
 * - unit/layer: a `width` or `height` the author left out becomes
 *   `"container"`, so the chart fills its node there.
 * - A spec with no `autosize` gets one that fits only the sizes that are
 *   `"container"` now, left out or written so by the author: both (`fit`),
 *   the width (`fit-x`) or the height (`fit-y`), with `resize` so the view
 *   follows its node when the node is resized.
 * - A size the author set, a number or a `{step}`, is the plot's own. Vega-Lite's
 *   default (`pad`) lays the axes, title and legend out around it, and the
 *   node's pane scrolls when the chart is larger than the node. A `fit` on such
 *   a size fitted the whole chart into it instead, so the axes and the legend
 *   took their room from the plot, and `resize: true` laid it out again on
 *   every hover (#1097).
 * - An `autosize` the author set is kept.
 * - Under a `fit`, Curio's or the author's, the titles along each fitted
 *   direction are limited to the plot's length there (limitTitlesToThePlot).
 */
export function applyContainerSizing<T extends Record<string, unknown>>(spec: T): T {
  if (!spec || typeof spec !== "object") return spec;
  if (isMultiViewSpec(spec)) return spec;

  if (spec.width === undefined) {
    (spec as Record<string, unknown>).width = "container";
  }
  if (spec.height === undefined) {
    (spec as Record<string, unknown>).height = "container";
  }
  if (spec.autosize === undefined) {
    const type = fitType(spec.width === "container", spec.height === "container");
    if (type) {
      (spec as Record<string, unknown>).autosize = {
        type,
        contains: "padding",
        resize: true,
      };
    }
  }
  limitTitlesToThePlot(spec);
  return spec;
}

/** The autosize type that fits the sizes the node gives: both, one, or none. */
function fitType(width: boolean, height: boolean): "fit" | "fit-x" | "fit-y" | undefined {
  if (width && height) return "fit";
  if (width) return "fit-x";
  if (height) return "fit-y";
  return undefined;
}

type SpecRecord = Record<string, unknown>;

/** *value* when it is a plain object, else undefined. */
function recordOf(value: unknown): SpecRecord | undefined {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as SpecRecord) : undefined;
}

/** Whether *record* has *key*, set to anything, `null` and 0 included. */
function hasKey(record: SpecRecord | undefined, key: string): boolean {
  return !!record && Object.prototype.hasOwnProperty.call(record, key);
}

/** The autosize type *spec* asks for, written as a string or in an object. */
function autosizeTypeOf(spec: SpecRecord): unknown {
  const autosize = spec.autosize;
  return typeof autosize === "string" ? autosize : recordOf(autosize)?.type;
}

function isFit(type: unknown): type is "fit" | "fit-x" | "fit-y" {
  return type === "fit" || type === "fit-x" || type === "fit-y";
}

/**
 * Limits a fitted chart's titles to its plot, so that laying it out again
 * cannot shrink it.
 *
 * Vega counts a title's whole length in the chart's margins, and an axis title
 * is centered on its axis. Under a `fit`, a title longer than its axis sticks
 * out past both ends of the plot. The fit takes that room from the plot, and
 * the shorter plot leaves more of the title sticking out, so every layout made
 * the plot smaller, down to nothing; `resize: true` lays the chart out again on
 * every update, a hover among them. Example 36's y title, "Mean summer surface
 * temperature, 2020 to 2024", is taller than its plot in a node's default box,
 * and a chart title wider than its plot does the same along x. Vega keeps
 * legends out of this but not titles, and neither Vega nor Vega-Lite limits an
 * axis title's length by default.
 *
 * So along each fitted direction the axes' titles are limited to the plot's
 * length there, the `width` or the `height` signal, and so is the chart title
 * along its side: the width at the top or bottom, the height at the left or
 * right. A title that fits is drawn as before. A longer one is cut with an
 * ellipsis, as Vega cuts a long axis label, and never sticks out. The limits go
 * into a copy of the spec's `config`, and the author's own objects stay as they
 * are. Left as the author wrote them:
 *
 * - the titles of a channel's axes when the author limited them where Curio's
 *   limit would override theirs (authorLimitsAxisTitles), and a chart title
 *   with a limit of its own or in `config.title`;
 * - a channel's axis titles the author turned across their axis
 *   (titlesTurnedAcross);
 * - every title of a spec faceted by its encoding (facetedByItsEncoding).
 */
function limitTitlesToThePlot(spec: SpecRecord): void {
  const type = autosizeTypeOf(spec);
  if (!isFit(type) || facetedByItsEncoding(spec)) return;
  const fits = { x: type !== "fit-y", y: type !== "fit-x" };
  const config: SpecRecord = { ...recordOf(spec.config) };
  let limited = false;
  if (fits.x && !authorLimitsAxisTitles(spec, "x") && !titlesTurnedAcross(spec, "x")) {
    config.axisX = { ...recordOf(config.axisX), titleLimit: { expr: "width" } };
    limited = true;
  }
  if (fits.y && !authorLimitsAxisTitles(spec, "y") && !titlesTurnedAcross(spec, "y")) {
    config.axisY = { ...recordOf(config.axisY), titleLimit: { expr: "height" } };
    limited = true;
  }
  const title = chartTitleOf(spec);
  const along = title === undefined ? undefined : titleDirection(spec, title);
  if (along && fits[along] && !hasKey(recordOf(title), "limit") && !hasKey(recordOf(config.title), "limit")) {
    config.title = { ...recordOf(config.title), limit: { expr: along === "x" ? "width" : "height" } };
    limited = true;
  }
  if (limited) spec.config = config;
}

/**
 * The axis configs whose `titleLimit` Curio's, in `axisX` or `axisY`, would
 * override: Vega-Lite ranks `axisX` and `axisY` above the sides' configs and
 * `axis`, and writes a limit given as an expression into each axis. A limit in
 * an encoding's axis, or in a type's config (`axisQuantitative`, `axisXBand`,
 * ...), ranks above Curio's and wins on its own axes, so Curio's still limits
 * the others.
 */
const AXIS_CONFIGS_CURIO_OVERRIDES = {
  x: ["axis", "axisBottom", "axisTop", "axisX"],
  y: ["axis", "axisLeft", "axisRight", "axisY"],
} as const;

/** Whether the author limited *channel*'s axis titles where Curio's limit would override theirs. */
function authorLimitsAxisTitles(spec: SpecRecord, channel: "x" | "y"): boolean {
  const config = recordOf(spec.config);
  return AXIS_CONFIGS_CURIO_OVERRIDES[channel].some((key) => hasKey(recordOf(config?.[key]), "titleLimit"));
}

/**
 * Whether *channel*'s axis titles are turned across their axis: an x title
 * upright, a y title level. Such a title adds its length to one margin once and
 * cannot shrink the plot, so a limit to the plot's length would only cut it.
 *
 * The angles are those the encodings' axes set, the spec's own and its
 * layers', which rank above any config; else those `axisX` or `axisY`, the
 * default side's config (`axisBottom`, `axisLeft`) and `axis` set. Every one
 * must be across. An angle along the axis or slanted, one from an expression
 * or a type's config, or none at all, keeps the limit: a title cut for nothing
 * is better than a plot that shrinks.
 */
function titlesTurnedAcross(spec: SpecRecord, channel: "x" | "y"): boolean {
  const across = (angle: unknown) =>
    typeof angle === "number" && (((angle - (channel === "x" ? 90 : 0)) % 180) + 180) % 180 === 0;
  const config = recordOf(spec.config);
  const inEncodings = encodingsOf(spec)
    .map((encoding) => recordOf(recordOf(encoding[channel])?.axis)?.titleAngle)
    .filter((angle) => angle !== undefined);
  const inConfig = (channel === "x" ? ["axisX", "axisBottom", "axis"] : ["axisY", "axisLeft", "axis"])
    .map((key) => recordOf(config?.[key])?.titleAngle)
    .filter((angle) => angle !== undefined);
  const angles = inEncodings.length > 0 ? inEncodings : inConfig;
  return angles.length > 0 && angles.every(across);
}

/**
 * Whether *spec* is faceted by its encoding (`row`, `column` or `facet`):
 * Vega-Lite makes it a grid of views, as a multi-view spec is, where `width`
 * and `height` are not a cell's plot. It gets no limits, as a multi-view spec
 * gets none.
 */
function facetedByItsEncoding(spec: SpecRecord): boolean {
  const encoding = recordOf(spec.encoding);
  return !!encoding && ["row", "column", "facet"].some((channel) => encoding[channel] != null);
}

/** The encodings of *spec* and of every layer in it, however deep. */
function encodingsOf(spec: SpecRecord): SpecRecord[] {
  const found: SpecRecord[] = [];
  const pending: unknown[] = [spec];
  while (pending.length > 0) {
    const view = recordOf(pending.pop());
    if (!view) continue;
    const encoding = recordOf(view.encoding);
    if (encoding) found.push(encoding);
    if (Array.isArray(view.layer)) pending.push(...view.layer);
  }
  return found;
}

/**
 * The chart's title as Vega-Lite takes it: the spec's own, else the first
 * layer's that has one, depth first, the layers in their order. Undefined for
 * a chart with none.
 */
function chartTitleOf(spec: SpecRecord): unknown {
  const pending: unknown[] = [spec];
  while (pending.length > 0) {
    const view = recordOf(pending.pop());
    if (!view) continue;
    if (hasTitleText(view.title)) return view.title;
    if (Array.isArray(view.layer)) pending.push(...[...view.layer].reverse());
  }
  return undefined;
}

/** Whether *title* has text, as Vega-Lite asks it: a string, lines, or an object's `text`. */
function hasTitleText(title: unknown): boolean {
  return !!(typeof title === "string" || Array.isArray(title) ? title : recordOf(title)?.text);
}

/** The direction the chart's *title* runs along: y at the left or the right, else x. */
function titleDirection(spec: SpecRecord, title: unknown): "x" | "y" {
  const orient = recordOf(title)?.orient ?? recordOf(recordOf(spec.config)?.title)?.orient;
  return orient === "left" || orient === "right" ? "y" : "x";
}

/**
 * Reads the mount's size into a container-sized view before it is resized (#496).
 *
 * vega-lite turns `"container"` into a `width` / `height` signal that reads
 * `containerSize()` when the view starts and again only on `window:resize`.
 * `view.resize()` re-runs autosize with whatever the signal holds, so a
 * scrollbar that appeared after the first draw, or a node resized by hand,
 * left the chart at its old width: wider than the pane, legends cut off.
 *
 * `containerSize()` is the mount's `clientWidth` / `clientHeight`, so this
 * sets the same numbers it would.
 */
export function refitToContainer(
  view: { width(value: number): unknown; height(value: number): unknown } | null | undefined,
  el: { clientWidth: number; clientHeight: number } | null | undefined,
  spec: Record<string, unknown> | null | undefined,
): void {
  if (!view || !el || !spec) return;
  if (spec.width === "container" && el.clientWidth > 0) view.width(el.clientWidth);
  if (spec.height === "container" && el.clientHeight > 0) view.height(el.clientHeight);
}

/** Whether *spec*'s plot is sized from its container: a `fit` autosize. */
export function fitsItsContainer(spec: Record<string, unknown> | null | undefined): boolean {
  if (!spec || typeof spec !== "object") return false;
  return isFit(autosizeTypeOf(spec));
}

/** The most fit passes one settle makes (settleFit). */
export const MAX_SETTLE_PASSES = 3;

/** What settleFit reads and runs of a vega view. */
export type SettlingView = {
  width(): number;
  height(): number;
  origin(): number[];
  resize(): { runAsync(): Promise<unknown> };
};

/**
 * Fits a container-sized view again until its plot holds still.
 *
 * Vega fits a plot to its container in one pass. It lays the plot out for the
 * axis labels it makes at the size it starts from, then draws the labels the
 * fitted size makes, and an axis asks for about a tick per 40 px, so the two
 * can differ. Fitted from its node's full height, a y axis up to 9 ticked every
 * 0.5 ("0.0" to "9.0"), while the plot's own height draws a tick every 1 ("0"
 * to "9"): the plot kept the room of the wider labels, an empty band beside the
 * axis. A view that gets new rows in place starts from its plot's height and
 * fitted, so the same rows were drawn two ways.
 *
 * Each pass starts from the size the pass before left, not from the mount
 * (unlike refitToContainer), so the first pass that moves nothing has the
 * layout that fits what it draws. At most MAX_SETTLE_PASSES, for an axis whose
 * labels would flip back and forth. A view that cannot say where its plot is
 * (a test's stand-in for vega's, which several suites trim to the members
 * they use) is left as it is.
 */
export async function settleFit(view: SettlingView | null | undefined): Promise<void> {
  if (!view || typeof view.origin !== "function") return;
  for (let pass = 0; pass < MAX_SETTLE_PASSES; pass += 1) {
    const before = layoutOf(view);
    await view.resize().runAsync();
    if (sameLayout(before, layoutOf(view))) return;
  }
}

function layoutOf(view: SettlingView): number[] {
  return [view.width(), view.height(), ...view.origin()];
}

function sameLayout(a: number[], b: number[]): boolean {
  return a.length === b.length && a.every((value, index) => value === b[index]);
}

/**
 * Tells a genuine resize from a refit flipping the mount's scrollbars (#496).
 *
 * When re-fitting makes a scrollbar appear or vanish, the mount changes size
 * because of the refit itself, and the next refit undoes it: A, B, A, B, every
 * frame. A size equal to the one two callbacks back is that flip, so the caller
 * resizes without re-reading the mount, and the view settles at the size that
 * fits. The cost is one missed refit when a node really is resized back to the
 * size it had two resizes ago.
 */
export function createFlipGuard(): (size: string) => boolean {
  const recent: string[] = [];
  return (size) => {
    const flipping = recent.length >= 2 && recent[recent.length - 2] === size;
    recent.push(size);
    if (recent.length > 2) recent.shift();
    return flipping;
  };
}
