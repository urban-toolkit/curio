/**
 * How an Autark plot is sized to its node.
 *
 * autk-plot draws a plot at a fixed 800 x 500 pixels unless its config sets
 * `width` and `height`, and autk-grammar passes a plot spec's own `width` and
 * `height` through. So a plot whose document set neither was wider and taller
 * than its node: the pane scrolled where scrollbars show, and cut off the last
 * bar where they hide.
 *
 * The rule is the Vega-Lite node's (`vegaSpecSizing.ts`): a plot fills its
 * pane where the document did not say otherwise, and a size the document set
 * is kept (the pane scrolls). A document with several views gives each plot a
 * pane of its own, which it fills. A plot the document gave no width gets
 * autk-grammar's width `'auto'`: autk-plot draws it at the width of the
 * element it draws in, and again at each new width the element gets, as a Vega
 * view lays itself out again when its node is resized. autk-plot keeps the
 * height it drew a plot at, so a plot the document gave no height is drawn at
 * its pane's height, measured each time its node runs.
 */

/**
 * The smallest height a plot is fitted to. autk-plot keeps 130 px of a plot's
 * height for the title and the x axis, so a pane lower than this gets a plot
 * this high, and scrolls.
 */
export const MIN_FITTED_PLOT_PX = 200;

/**
 * The plot section with `width` set to `'auto'` and `height` filled from
 * *paneHeight* wherever the document left them out. A new object: the spec it
 * came from is not changed. A pane that measures 0 (not laid out) leaves the
 * height to autk-plot.
 */
export function fitPlotToPane<T>(plot: T, paneHeight: number): T {
  if (!plot || typeof plot !== "object" || Array.isArray(plot)) return plot;
  const spec = plot as Record<string, unknown>;
  const width = spec.width === undefined ? "auto" : undefined;
  const height = spec.height === undefined && paneHeight > 0
    ? Math.max(Math.floor(paneHeight), MIN_FITTED_PLOT_PX)
    : undefined;
  if (width === undefined && height === undefined) return plot;
  return {
    ...spec,
    ...(width !== undefined ? { width } : {}),
    ...(height !== undefined ? { height } : {}),
  } as T;
}
