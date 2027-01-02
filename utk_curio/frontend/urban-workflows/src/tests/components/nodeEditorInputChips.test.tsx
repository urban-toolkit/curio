/**
 * Input chips on a run (#662). A node without a Widgets tab (JS Computation,
 * Data Summary) used to forward its code untouched; it now resolves its
 * references with the same table as every other node, so `[!! input_1 !!]`
 * reaches the sandbox as `input_1`. A node with several inputs waits until each
 * one holds a value.
 *
 * CodeEditor and GrammarEditor are stubbed to show the code or spec they would
 * run.
 */
import React from "react";
import { act, render, screen } from "@testing-library/react";

const mockFlow: { nodes: any[]; edges: any[] } = { nodes: [], edges: [] };
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ dashboardOn: false, markDirty: jest.fn(), markNodeStale: jest.fn(), ...mockFlow }),
}));

jest.mock("../../components/editing/CodeEditor", () => ({
  __esModule: true,
  default: ({ replacedCode, stripInputs }: any) => (
    <div>
      <pre data-testid="replaced">{replacedCode}</pre>
      <span data-testid="strip-inputs">{(stripInputs ?? []).map((i: any) => `${i.slot}:${i.label}`).join(",")}</span>
    </div>
  ),
}));

// A Vega-Lite or Autark node's spec editor, stubbed the same way.
jest.mock("../../components/editing/GrammarEditor", () => ({
  __esModule: true,
  default: ({ replacedCode }: any) => <pre data-testid="replaced">{replacedCode}</pre>,
}));

import NodeEditor from "../../components/editing/NodeEditor";
import { clearAutarkTemplate, registerAutarkTemplate } from "../_support/autarkTemplate";

function setFlow() {
  mockFlow.nodes = [
    { id: "roads", data: { nodeType: "x", title: "Roads" } },
    { id: "parcels", data: { nodeType: "x", title: "Parcels" } },
  ];
  mockFlow.edges = [
    { id: "e0", source: "roads", target: "t", sourceHandle: "out", targetHandle: "in" },
    { id: "e1", source: "parcels", target: "t", sourceHandle: "out", targetHandle: "in_1" },
  ];
}

function renderJsNode(inputSlots: unknown[], setOutputCallback = jest.fn()) {
  let play: ((code: string) => void) | undefined;
  render(
    <NodeEditor
      {...({
        setSendCodeCallback: (cb: any) => { play = cb; },
        setOutputCallback,
        data: { nodeId: "t", inputSlots, outputCallback: jest.fn() },
        output: { code: "", content: "" },
        nodeType: "curio.builtin/js-computation",
        readOnly: false,
        code: true,
        grammar: false,
        widgets: false,
        defaultValue: "",
      } as any)}
    />,
  );
  return { play: (code: string) => act(() => play!(code)), setOutputCallback };
}

/** Python Computation: it has a Widgets tab, so a run resolves there (the real
 *  WidgetsEditor), not in NodeEditor itself. */
function renderPythonNode(inputSlots: unknown[], setOutputCallback = jest.fn()) {
  let play: ((code: string) => void) | undefined;
  render(
    <NodeEditor
      {...({
        setSendCodeCallback: (cb: any) => { play = cb; },
        setOutputCallback,
        data: { nodeId: "t", inputSlots, outputCallback: jest.fn() },
        output: { code: "", content: "" },
        nodeType: "curio.builtin/python-computation",
        readOnly: false,
        code: true,
        grammar: false,
        widgets: true,
        defaultValue: "",
      } as any)}
    />,
  );
  return { play: (code: string) => act(() => play!(code)), setOutputCallback };
}

/** An Autark node, or a package's of *nodeType*, with *held* beside its inputs: a
 *  spec, resolved in its Widgets tab as the Python node's code is. */
function renderAutarkNode(inputSlots: unknown[], setOutputCallback = jest.fn(), nodeType = "curio.builtin/autk-grammar", held: object = {}) {
  let play: ((code: string) => void) | undefined;
  render(
    <NodeEditor
      {...({
        setSendCodeCallback: (cb: any) => { play = cb; },
        setOutputCallback,
        data: { nodeId: "t", inputSlots, outputCallback: jest.fn(), ...held },
        output: { code: "", content: "" },
        nodeType,
        readOnly: false,
        code: false,
        grammar: true,
        widgets: true,
        defaultValue: "",
      } as any)}
    />,
  );
  return { play: (code: string) => act(() => play!(code)), setOutputCallback };
}

beforeEach(() => setFlow());

test("a node without a Widgets tab runs its input chips as its circles' names", () => {
  const { play } = renderJsNode([{ path: "a" }, { path: "b" }]);
  play("return [!! input_1 !!].length;");
  expect(screen.getByTestId("replaced").textContent).toBe("return input_1.length;");
});

test("a JavaScript node runs a layer chip as the call that picks the layer out of its input", () => {
  const { play, setOutputCallback } = renderJsNode([{ path: "a" }, { path: "b" }]);
  play("return [!! input_1:table_osm_roads !!].features.length;");
  expect(screen.getByTestId("replaced").textContent).toBe('return curio_layer(input_1, "table_osm_roads", 1).features.length;');
  expect(setOutputCallback).not.toHaveBeenCalledWith(expect.objectContaining({ code: "error" }));
});

test("a Python node runs a layer chip as the call that picks the layer out of its input", () => {
  const { play, setOutputCallback } = renderPythonNode([{ path: "a" }, { path: "b" }]);
  play("roads = [!! input_0:table_osm_roads !!]\nreturn roads[[!! input_0:table_osm_roads.highway !!]]");
  expect(screen.getByTestId("replaced").textContent)
    .toBe('roads = curio_layer(input_0, "table_osm_roads", 0)\nreturn roads["highway"]');
  expect(setOutputCallback).not.toHaveBeenCalledWith(expect.objectContaining({ code: "error" }));
});

test("an Autark node runs a layer chip on an input of one frame as the table that frame is read by", () => {
  // input_0 is a GeoDataFrame a Python node returned: one frame with no layer
  // name, read as input_0 whatever the chip names. input_1 carries layers,
  // read by their own names.
  const { play, setOutputCallback } = renderAutarkNode([
    { path: "a", dataType: "geodataframe" },
    { path: "b", dataType: "outputs" },
  ]);
  play('{"map": {"layerRefs": [{"dataRef": [!! input_0:roads !!]}, {"dataRef": [!! input_1:table_osm_parks !!]}]}}');
  expect(screen.getByTestId("replaced").textContent)
    .toBe('{"map": {"layerRefs": [{"dataRef": "input_0"}, {"dataRef": "table_osm_parks"}]}}');
  expect(setOutputCallback).not.toHaveBeenCalledWith(expect.objectContaining({ code: "error" }));
});

describe("a package's map with a circle that may stay empty", () => {
  const MARKS = "ai.test.maps/marks@1";
  const DOCUMENT = '{"map": {"layerRefs": [{"dataRef": "[!! input_1:*roads !!]"}, {"dataRef": "[!! input_0 !!]", "mark": {"width": 4}}]}}';
  const asking = (roads: string) => DOCUMENT.replace("[!! input_1:*roads !!]", roads).replace("[!! input_0 !!]", "input_0");
  const STREETS = { path: "a", dataType: "geodataframe" };

  /** What the map runs of its document, and what it was refused, with *cardinality* on its second circle and what each holds. */
  function ran(cardinality: string, portInputs: Record<string, unknown>) {
    registerAutarkTemplate(MARKS, [{ types: ["GEODATAFRAME"], cardinality: "1" }, { types: ["LIST"], cardinality }]);
    mockFlow.edges = mockFlow.edges.filter((edge) => edge.targetHandle in portInputs);
    const { play, setOutputCallback } = renderAutarkNode([], jest.fn(), MARKS, { inputSlots: undefined, portInputs });
    play(DOCUMENT);
    const refused = setOutputCallback.mock.calls.map(([output]) => output).filter((output) => output?.code === "error");
    return { code: screen.getByTestId("replaced").textContent, refused: refused.map(({ content }) => content) };
  }

  afterEach(clearAutarkTemplate);

  test("runs with nothing on it, and asks the run for each layer it may lack", () => {
    expect(ran("[0,1]", { in: STREETS })).toEqual({ code: asking("input_?:*roads"), refused: [] });
  });

  test("asks what is on it for its layers", () => {
    expect(ran("[0,1]", { in: STREETS, in_1: { path: "b", dataType: "outputs" } })).toEqual({ code: asking("input_1?:*roads"), refused: [] });
  });

  test("is refused with nothing on a circle that may not", () => {
    const { refused } = ran("1", { in: STREETS });
    expect(refused).toEqual([expect.stringContaining("[!! input_1:*roads !!]: input_1 has no edge.")]);
  });
});

test("the strip above JavaScript code offers the inputs, named after their nodes", () => {
  renderJsNode([{ path: "a" }, { path: "b" }]);
  expect(screen.getByTestId("strip-inputs").textContent).toBe("0:Roads,1:Parcels");
});

test("a chip for an input with no edge ends the run with the problem", () => {
  const { play, setOutputCallback } = renderJsNode([{ path: "a" }, { path: "b" }]);
  play("return [!! input_4 !!];");
  expect(setOutputCallback).toHaveBeenCalledWith({
    code: "error",
    content: expect.stringContaining("input_4 has no edge"),
  });
  expect(screen.getByTestId("replaced").textContent).toBe("");
});

test("a node with several inputs waits until each holds a value", () => {
  const { play, setOutputCallback } = renderJsNode([{ path: "a" }, undefined]);
  play("return [!! input_0 !!];");
  expect(setOutputCallback).toHaveBeenCalledWith({
    code: "error",
    content: "input_1 (from Parcels) has no value yet. Run the node that feeds it.",
  });
});

test("a Python node with an empty wired circle runs nothing and names the input it waits for", () => {
  // Circle 0 empty, circle 1 filled: the run must not go ahead with input_1
  // alone, and must say which input is missing.
  const { play, setOutputCallback } = renderPythonNode([undefined, { path: "b" }]);
  play("return [!! input_1 !!]");
  expect(setOutputCallback).toHaveBeenCalledTimes(1);
  expect(setOutputCallback).toHaveBeenCalledWith({
    code: "error",
    content: "input_0 (from Roads) has no value yet. Run the node that feeds it.",
  });
  expect(screen.getByTestId("replaced").textContent).toBe("");
});
