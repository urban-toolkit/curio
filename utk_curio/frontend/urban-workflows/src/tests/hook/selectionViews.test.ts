/**
 * The views a selection tag can read (`selectionViewsOf`): Vega-Lite charts
 * and Autark nodes. A package chart that draws with the Vega-Lite grammar (a
 * chart of the Vega-Lite package) draws with the Vega-Lite node's behavior, whose view
 * hands its selection on, so it is one of them too, and so is a package's
 * Autark node (Media's Mosaic Map), each of its views with an `id` included.
 */
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => ({}) }));

import { NodeType } from "../../constants";
import { selectionViewsOf } from "../../hook/useSelectionViews";
import { AUTARK_TEMPLATE, clearAutarkTemplate, registerAutarkTemplate } from "../_support/autarkTemplate";
import { VEGA_LITE_TEMPLATE, clearVegaLiteTemplate, registerVegaLiteTemplate } from "../_support/vegaLiteTemplate";

function node(id: string, nodeType: string, data: Record<string, unknown> = {}) {
  return { id, type: "__curioUniversalNode", data: { nodeId: id, nodeType, ...data } } as any;
}

beforeEach(() => {
  registerVegaLiteTemplate();
  registerAutarkTemplate();
});
afterEach(() => {
  clearVegaLiteTemplate();
  clearAutarkTemplate();
});

test("a package chart that draws with Vega-Lite is a view, as the Vega-Lite node is", () => {
  const nodes = [
    node("tags", NodeType.PYTHON_COMPUTATION),
    node("chart", NodeType.VIS_VEGA),
    node("donuts", VEGA_LITE_TEMPLATE),
    node("plain", "curio.vega-lite/donuts"),
    node("map", NodeType.AUTK_GRAMMAR),
    node("heatmap", "acme.tools/heatmap@1"),
  ];

  expect(selectionViewsOf(nodes, "tags").map((view) => view.id)).toEqual(["chart", "donuts", "plain", "map"]);
});

test("a package's Autark node is a view, whole and by each of its views with an id, as the Autark node is", () => {
  const code = JSON.stringify({
    map: [{ id: "heights", layerRefs: [{ dataRef: "input_0" }] }, { id: "uses", layerRefs: [{ dataRef: "input_0" }] }],
  });
  const viewsOf = (nodeType: string) => selectionViewsOf([node("tags", NodeType.PYTHON_COMPUTATION), node("map", nodeType, { code })], "tags")
    .map(({ id, view }) => (view ? `${id}/${view}` : id));

  expect(viewsOf(NodeType.AUTK_GRAMMAR)).toEqual(["map", "map/heights", "map/uses"]);
  expect(viewsOf(AUTARK_TEMPLATE)).toEqual(viewsOf(NodeType.AUTK_GRAMMAR));
  expect(viewsOf("curio.media/mosaic-map")).toEqual(viewsOf(NodeType.AUTK_GRAMMAR));
});
