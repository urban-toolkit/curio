/**
 * The views a selection tag can read (`selectionViewsOf`): Vega-Lite charts
 * and Autark nodes. A package chart that draws with the Vega-Lite grammar (a
 * chart of the Vega-Lite package) draws with the Vega-Lite node's behavior, whose view
 * hands its selection on, so it is one of them too, and so is a package's
 * Autark node (Media's Mosaic Map), each of its views with an `id` included.
 * A map whose tiles people select says so, for the Add selection form to name
 * them by `tile_id`.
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

describe("a map whose tiles people select", () => {
  const PHOTO = { source: { urlTemplate: "input_0", attribution: "" }, isPick: true, pickZoom: 17 };
  /** What the list says of a node of the document *spec*: each view it offers, its table, and whether its tiles are selected. */
  const offered = (spec: unknown, nodeType: string = NodeType.AUTK_GRAMMAR) => {
    const map = node("photo", nodeType, { defaultCode: typeof spec === "string" ? spec : JSON.stringify(spec) });
    return selectionViewsOf([node("tags", NodeType.PYTHON_COMPUTATION), map], "tags")
      .map(({ view, layer, tiles }) => [view ?? null, layer ?? null, tiles ?? null]);
  };

  test("is marked so for a node of that one view, with layers over the photo or none", () => {
    expect(offered({ map: { basemap: PHOTO, layerRefs: [] } })).toEqual([[null, null, "only"]]);
    expect(offered({ map: { basemap: PHOTO, layerRefs: [{ dataRef: "sidewalks" }] } })).toEqual([[null, null, "only"]]);
  });

  test("is marked so in a package's Autark node too", () => {
    expect(offered({ map: { basemap: PHOTO, layerRefs: [] } }, "curio.media/mosaic-map")).toEqual([[null, null, "only"]]);
  });

  test("is no longer one once a layer takes the map's picks, or nothing asks for its tiles", () => {
    expect(offered({ map: { basemap: PHOTO, layerRefs: [{ dataRef: "sidewalks", isPick: true }] } })).toEqual([[null, null, null]]);
    expect(offered({ map: { basemap: { source: PHOTO.source }, layerRefs: [] } })).toEqual([[null, null, null]]);
  });

  test("among a node's views is marked on its own, and on the node beside the rows of the others", () => {
    expect(offered({
      map: { id: "photo", basemap: PHOTO, layerRefs: [] },
      plot: { id: "areas", dataRef: "input_1", mark: "bar" },
    })).toEqual([
      [null, null, "too"],
      ["photo", null, "only"],
      ["areas", "input_1", null],
    ]);
  });

  test("beside another such map leaves the node nothing but tiles to select", () => {
    expect(offered({ map: [{ id: "before", basemap: PHOTO, layerRefs: [] }, { basemap: PHOTO, layerRefs: [] }] })).toEqual([
      [null, null, "only"],
      ["before", null, "only"],
    ]);
  });

  test("is not known while the document is typed", () => {
    expect(offered('{"map": {"basemap": {"isPick": true,')).toEqual([[null, null, null]]);
  });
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
