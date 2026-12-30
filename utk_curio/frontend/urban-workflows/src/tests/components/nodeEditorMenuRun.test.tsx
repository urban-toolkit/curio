/**
 * A run in the page of a node with a menu (`options.choicesFrom`), as a hosted
 * guest's Run All plays it: the node above just made the list, and the run comes
 * while the page still reads it. It waits for that list, then looks the pick up
 * in it, so it goes by neither the list before nor none. On a dashboard, whose
 * visitor runs no node, the menu says nothing of one to run, and says itself that
 * its pick is gone.
 *
 * CodeEditor is stubbed to show the code it would run.
 */
import React from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";

let mockDashboardOn = false;
const mockFlow = {
  nodes: [{ id: "schemes", data: { nodeType: "curio.builtin/python-computation", title: "Schemes" } }],
  edges: [{ id: "e0", source: "schemes", sourceHandle: "out", target: "scheme", targetHandle: "in" }],
};
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    dashboardOn: mockDashboardOn, markDirty: jest.fn(), markNodeStale: jest.fn(), requestAutoRun: jest.fn(), ...mockFlow,
  }),
}));

jest.mock("../../components/editing/CodeEditor", () => ({
  __esModule: true,
  default: ({ replacedCode }: any) => <pre data-testid="replaced">{replacedCode}</pre>,
}));

const mockFetchPreviewData = jest.fn();
jest.mock("../../services/api", () => ({
  ...jest.requireActual("../../services/api"),
  fetchPreviewData: (...args: any[]) => mockFetchPreviewData(...args),
}));

import NodeEditor from "../../components/editing/NodeEditor";

const MENU = {
  name: "scheme", type: "choice", label: "Scheme", default: "", value: "Kessler", options: { choicesFrom: "input_0" },
};
const CODE = "# [!! scheme !!]\nreturn [!! scheme !!]";

/** The node, running, with what is on its one circle, and how to play it. */
function renderNode(schemes: unknown) {
  let play: ((code: string) => void) | undefined;
  const setOutputCallback = jest.fn();
  render(
    <NodeEditor
      {...({
        setSendCodeCallback: (send: any) => { play = send; },
        setOutputCallback,
        data: {
          nodeId: "scheme", inputSlots: [schemes], outputCallback: jest.fn(), widgets: [MENU], dashboardPinned: true,
        },
        output: { code: "exec", content: "" },
        nodeType: "curio.builtin/python-computation",
        readOnly: false,
        code: true,
        grammar: false,
        widgets: true,
        defaultValue: CODE,
      } as any)}
    />,
  );
  return { play: () => act(() => play!(CODE)), setOutputCallback };
}

const listOf = (...texts: string[]) => ({ dataType: "list", data: texts.map((data) => ({ dataType: "str", data })) });
const sent = () => screen.getByTestId("replaced").textContent;

let arrive: (envelope: unknown) => Promise<void>;
beforeEach(() => {
  mockDashboardOn = false;
  mockFetchPreviewData.mockReset();
  mockFetchPreviewData.mockReturnValue(new Promise((resolve) => {
    arrive = async (envelope) => { await act(async () => resolve(envelope)); };
  }));
});

test("a run that comes while the list is on its way waits for it, then sends the pick", async () => {
  const { play, setOutputCallback } = renderNode({ path: "art-schemes", dataType: "list" });
  play();
  expect([sent(), setOutputCallback.mock.calls]).toEqual(["", []]);

  await arrive(listOf("WSM6", "Kessler"));

  expect(sent()).toBe('# Kessler\nreturn "Kessler"');
  expect(setOutputCallback).not.toHaveBeenCalled();
});

test("a pick the list that came lacks ends the run, and no code is sent", async () => {
  const { play, setOutputCallback } = renderNode({ path: "art-schemes", dataType: "list" });
  play();

  await arrive(listOf("BMJ"));

  expect(setOutputCallback.mock.calls).toEqual([
    [{ code: "error", content: 'Scheme: "Kessler" is not in the list of Schemes now. Pick another.' }],
  ]);
  expect(sent()).toBe("");
});

test("once the list is here, a run goes at once", async () => {
  const { play } = renderNode({ path: "art-schemes", dataType: "list" });
  await arrive(listOf("Kessler"));
  play();
  expect(sent()).toBe('# Kessler\nreturn "Kessler"');
});

test("a dashboard's menu with no list yet names no node to run", () => {
  mockDashboardOn = true;
  renderNode(undefined);
  const tile = within(document.querySelector<HTMLElement>("[data-widget-controls]")!);
  expect((tile.getByLabelText("Scheme") as HTMLSelectElement).value).toBe("Kessler");
  expect(tile.queryByText(/^Run Schemes/)).toBeNull();
});

test("a dashboard's menu says that its pick is gone, until its visitor picks another", async () => {
  mockDashboardOn = true;
  renderNode({ path: "art-schemes", dataType: "list" });
  const tile = within(document.querySelector<HTMLElement>("[data-widget-controls]")!);
  const gone = 'Scheme: "Kessler" is not in the list of Schemes now. Pick another.';
  expect(tile.queryByText(gone)).toBeNull();

  await arrive(listOf("WSM6", "BMJ"));
  expect(tile.getByText(gone)).toBeTruthy();

  fireEvent.change(tile.getByLabelText("Scheme"), { target: { value: "BMJ" } });
  expect(tile.queryByText(gone)).toBeNull();
});
