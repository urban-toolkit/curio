/**
 * An Autark plot fills its pane where its document did not size it
 * (`utils/autkPlotSizing.ts`), the Vega-Lite node's rule: at the pane's width,
 * through autk-grammar's width `'auto'`, which autk-plot follows, and at the
 * pane's height. Before, autk-plot's fixed 800 x 500 overflowed every node
 * smaller than that.
 */
import { MIN_FITTED_PLOT_PX, fitPlotToPane } from "../../utils/autkPlotSizing";

const PANE_HEIGHT = 480.2;

describe("fitPlotToPane", () => {
  test("fills the pane where the document set no size", () => {
    const plot = { dataRef: "roads", mark: "bar", axis: ["sunlight"] };

    expect(fitPlotToPane(plot, PANE_HEIGHT)).toEqual({ ...plot, width: "auto", height: 480 });
  });

  test("keeps each size the document set", () => {
    expect(fitPlotToPane({ mark: "bar", width: 1200 }, PANE_HEIGHT)).toEqual({
      mark: "bar",
      width: 1200,
      height: 480,
    });
    expect(fitPlotToPane({ mark: "bar", height: 300 }, PANE_HEIGHT)).toEqual({
      mark: "bar",
      width: "auto",
      height: 300,
    });
    const sized = { mark: "bar", width: "auto", height: 300 };
    expect(fitPlotToPane(sized, PANE_HEIGHT)).toBe(sized);
  });

  test("gives a pane lower than the plot's margins the lowest plot, which scrolls", () => {
    expect(fitPlotToPane({ mark: "bar" }, 90)).toEqual({
      mark: "bar",
      width: "auto",
      height: MIN_FITTED_PLOT_PX,
    });
  });

  test("leaves a height the pane has not laid out yet to autk-plot, and the width to its element", () => {
    expect(fitPlotToPane({ mark: "bar" }, 0)).toEqual({
      mark: "bar",
      width: "auto",
    });
  });

  test("leaves several plots alone, like a multi-view Vega-Lite spec", () => {
    const plots = [{ mark: "bar" }, { mark: "scatter" }];

    expect(fitPlotToPane(plots, PANE_HEIGHT)).toBe(plots);
  });

  test("does not change the document's own plot", () => {
    const plot = { mark: "bar" };

    fitPlotToPane(plot, PANE_HEIGHT);

    expect(plot).toEqual({ mark: "bar" });
  });
});
