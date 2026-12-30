/**
 * What a node's editor knows of the list a menu of it takes its choices from
 * (`options.choicesFrom`, hook/useInputScope): that it is on its way, its texts
 * once read, that a read gave none, that something above it changed since, and
 * that a Data Pool gathers several inputs there. Nothing is read for a node with
 * no such widget, unless a form asks for every input.
 *
 * boroughs feeds schemes, whose list feeds the node with the menu, beside lots.
 */
import { act, renderHook, waitFor } from "@testing-library/react";

const mockFlow = {
  nodes: ["boroughs", "schemes", "lots"].map((id) => ({
    id, data: { nodeType: "curio.builtin/python-computation", title: id[0].toUpperCase() + id.slice(1) },
  })),
  edges: [
    { id: "e0", source: "boroughs", sourceHandle: "out", target: "schemes", targetHandle: "in" },
    { id: "e1", source: "schemes", sourceHandle: "out", target: "scheme", targetHandle: "in" },
    { id: "e2", source: "lots", sourceHandle: "out", target: "scheme", targetHandle: "in_1" },
  ],
  scenarios: [],
  nodeExecStatus: {} as Record<string, string>,
};
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));

const mockFetchPreviewData = jest.fn();
jest.mock("../../services/api", () => ({
  fetchData: jest.fn(),
  fetchPreviewData: (...args: any[]) => mockFetchPreviewData(...args),
}));

import { useInputScope } from "../../hook/useInputScope";
import { resolveReferences } from "../../utils/references/codeReferences";
import type { WidgetDef } from "../../utils/widgets/widgetModel";

const SCHEMES = { path: "art-schemes", dataType: "list" };
const LOTS = { path: "art-lots", dataType: "geodataframe" };
const TEXTS = ["WSM6", "Kessler"];
const MENU: WidgetDef = {
  name: "scheme", type: "choice", label: "Scheme", default: "", value: "Kessler", options: { choicesFrom: "input_0" },
};

const nodeWith = (schemes: unknown, widgets: WidgetDef[] = [MENU]) => ({
  nodeId: "scheme", nodeType: "curio.builtin/python-computation", inputSlots: [schemes, LOTS], input: "", widgets,
});
const read = (data: ReturnType<typeof nodeWith>) =>
  renderHook(() => useInputScope(data, false, true)).result;

beforeEach(() => {
  mockFlow.nodeExecStatus = {};
  mockFetchPreviewData.mockReset();
  mockFetchPreviewData.mockResolvedValue({ dataType: "list", data: TEXTS.map((data) => ({ dataType: "str", data })) });
});

test("the list is read once as it arrives, and told to be on its way until then", async () => {
  const result = read(nodeWith(SCHEMES));
  expect(result.current.inputs[0]).toMatchObject({ slot: 0, label: "Schemes", reading: true });

  await waitFor(() => expect(result.current.inputs[0].value).toEqual(TEXTS));

  expect(result.current.inputs[0]).not.toHaveProperty("reading");
  expect(result.current.inputs[0]).not.toHaveProperty("outOfDate");
  expect(mockFetchPreviewData.mock.calls).toEqual([["art-schemes"]]);
});

test("a list that cannot be read stops the run, naming the node to run again", async () => {
  mockFetchPreviewData.mockRejectedValue(new Error("the output is gone"));
  const result = read(nodeWith(SCHEMES));

  await waitFor(() => expect(result.current.inputs[0].unreadable).toBe(true));

  const { problems } = resolveReferences("return [!! scheme !!]", { widgets: [MENU], inputs: result.current.inputs }, "python");
  expect(problems.map((problem) => problem.message)).toEqual(["The list of Schemes could not be read. Run Schemes again."]);
});

test.each(["schemes", "boroughs"])("once %s is edited, the list is of its last run", async (edited) => {
  mockFlow.nodeExecStatus = { schemes: "executed", boroughs: "executed", [edited]: "stale" };
  const result = read(nodeWith(SCHEMES));

  await waitFor(() => expect(result.current.inputs[0].value).toEqual(TEXTS));

  expect(result.current.inputs[0].outOfDate).toBe(true);
});

test.each([
  ["two tabs", { dataType: "outputs", data: [{ dataType: "list", data: [] }, LOTS], gathered: [SCHEMES, LOTS] }],
  ["the tab of one of them", { ...SCHEMES, gathered: [SCHEMES, LOTS] }],
])("a Data Pool of several inputs that shows %s is no list", async (_shows, pool) => {
  const result = read(nodeWith(pool));
  await waitFor(() => expect(result.current.inputs[0]).not.toHaveProperty("reading"));

  const { problems } = resolveReferences("return [!! scheme !!]", { widgets: [MENU], inputs: result.current.inputs }, "python");
  expect(problems.map((problem) => problem.message)).toEqual([
    "Schemes hands on several values. A menu takes one list of texts: connect a node that hands on that list alone, "
      + "or a dict with the list under a key.",
  ]);
});

test("a node with no menu reads nothing until a form asks for every input, and a table never", async () => {
  const result = read(nodeWith(SCHEMES, []));
  expect(mockFetchPreviewData).not.toHaveBeenCalled();
  expect(result.current.inputs[0]).not.toHaveProperty("reading");

  act(() => result.current.readEvery(true));

  await waitFor(() => expect(result.current.inputs[0].value).toEqual(TEXTS));
  expect(mockFetchPreviewData.mock.calls).toEqual([["art-schemes"]]);
  act(() => result.current.readEvery(false));
  expect(result.current.inputs[0]).not.toHaveProperty("value");
});
