/**
 * What the canvas reports of a node's outcome names the content that ran, by
 * which an agent is told whether the node has changed since
 * (`services/nodeRuntimeReport`; `node.read` on the server).
 *
 * A chart draws again with no run when new rows reach it, or the node is
 * relabeled: what was typed since the run is not what that draw drew. And the
 * starter Curio drew is not the node's content, which is saved empty.
 */
import { act, renderHook } from "@testing-library/react";

jest.mock("../../providers/StarterProvider", () => ({
  useStarterContext: () => ({ editUserStarter: jest.fn() }),
}));
jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => ({ user: null }),
}));
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ projectId: "p1", nodes: [] }),
}));
const mockReported = jest.fn();
jest.mock("../../services/nodeRuntimeReport", () => ({
  ...jest.requireActual("../../services/nodeRuntimeReport"),
  reportNodeRuntime: (report: any) => mockReported(report),
}));

import { useNodeState } from "../../hook/useNodeState";

const STARTER = '{"mark": "bar"}';
const WRITTEN = '{"mark": "line"}';

function chart(content: Record<string, unknown>) {
  const data: any = { nodeId: "chart", ...content };
  const { result } = renderHook(() => useNodeState(data, "curio.builtin/vis-vega" as any));
  return {
    data,
    type: (text: string) => act(() => result.current.setCode(text)),
    show: (code: string) => act(() => result.current.setOutput({ code, content: code === "error" ? "boom" : "" })),
  };
}

/** The content each report named, in order. */
const named = () => mockReported.mock.calls.map(([report]) => report.code);

beforeEach(() => mockReported.mockClear());

test("a run names the content it ran, and one after an edit the new content", () => {
  const node = chart({ code: WRITTEN });

  node.show("exec");
  node.show("success");
  node.type('{"mark": "area"}');
  node.show("exec");
  node.show("error");

  expect(named()).toEqual([WRITTEN, '{"mark": "area"}']);
});

test("a redraw with no run names what the last run ran, not what was typed since", () => {
  const node = chart({ code: WRITTEN });

  node.show("exec");
  node.show("success");
  node.type('{"mark": "area"}');
  node.show("error");

  expect(named()).toEqual([WRITTEN, WRITTEN]);
});

test("a starter nobody has edited is reported as the empty content the node is saved with", () => {
  const node = chart({ code: "", defaultCode: "" });
  // As UniversalNode keeps it, and the editor shows it.
  node.data.starter = STARTER;
  node.type(STARTER);

  node.show("exec");
  node.show("success");
  expect(named()).toEqual([""]);

  // Edited, it is somebody's content.
  node.type(WRITTEN);
  node.show("exec");
  node.show("success");
  expect(named()).toEqual(["", WRITTEN]);
});
