/**
 * The dataflow an Autark node's run says it is of. What the node makes in the
 * browser is stored with the step that made it only in a dataflow
 * (`persistLayersToBackend`), and by that step the server tells whether
 * anything changed above a node of the owner's package, which someone with
 * only the dataflow's link runs.
 *
 * The owner's canvas names the dataflow it saves, an invited editor's and a
 * watched one the dataflow their link opened, and a canvas never saved none.
 * A dashboard someone watches names none either: its page keeps what its maps
 * make for itself.
 */
// What the agents' services pull in, whose ESM Jest's default transform skips.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

const mockOptions = jest.fn();
jest.mock("../../../adapters/node/autkGrammarBehavior", () => ({
  useAutkGrammarBehavior: (_data: unknown, _nodeState: unknown, options: unknown) => {
    mockOptions(options);
    return {};
  },
}));
let mockFlow: Record<string, unknown> = {};
jest.mock("../../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));
// The tab's role in the dataflow's room.
let mockRole: string | null = null;
jest.mock("../../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ lockedNodes: {}, role: mockRole }),
}));

import { renderHook } from "@testing-library/react";
import { useAutkViewBehavior } from "../../../adapters/node/autkViewBehavior";
import { clearCurrentProject, setCurrentProject } from "../../../registry/projectPackagesStore";

const ALICES = "alices-dataflow";

afterEach(() => {
  clearCurrentProject();
  mockOptions.mockClear();
});

test.each<[string, Record<string, unknown>, string | null, string | null, string | null]>([
  ["the owner's canvas names the dataflow it saves", { projectId: ALICES, viewerMode: "owner" }, "owner", ALICES, ALICES],
  ["an invited editor's names the one its link opened", { projectId: null, viewerMode: "shared" }, "editor", ALICES, ALICES],
  ["a watched canvas names it too", { projectId: null, viewerMode: "shared" }, "watcher", ALICES, ALICES],
  ["a canvas never saved names none", { projectId: null, viewerMode: "owner" }, null, null, null],
  ["nor does a dashboard someone watches", { projectId: null, viewerMode: "shared", dashboardOn: true }, "watcher", ALICES, null],
])("%s", (_what, flow, role, opened, named) => {
  mockFlow = flow;
  mockRole = role;
  if (opened) setCurrentProject(opened, []);

  renderHook(() => useAutkViewBehavior({ nodeId: "gpu" } as any, {} as any));

  expect(mockOptions).toHaveBeenCalled();
  expect(mockOptions.mock.calls[0][0].dataflowId ?? null).toBe(named);
});

// An invited editor's tab is one the page cannot tell from a watcher's until
// the room has named it: till then the node asks for what it always has.
// A hosted guest works on a copy of one of Curio's, and runs it in the page: a
// loader there says what it loads, as a watcher's does.
test.each<[string, Record<string, unknown>, string | null, boolean, boolean?]>([
  ["the owner's canvas", { projectId: ALICES, viewerMode: "owner" }, "owner", false],
  ["an invited editor's", { projectId: null, viewerMode: "shared" }, "editor", false],
  ["one its room has named no role for yet", { projectId: null, viewerMode: "shared" }, null, false],
  ["a watched canvas", { projectId: null, viewerMode: "shared" }, "watcher", true],
  ["one of Curio's, whose room no account joins", { projectId: null, viewerMode: "shared", ownedByCurio: true }, null, true],
  ["a hosted guest's own copy of one of Curio's", { projectId: ALICES, viewerMode: "owner", ownedByCurio: true }, "owner", false, true],
  ["the dashboard of one of Curio's", { projectId: ALICES, viewerMode: "owner", ownedByCurio: true, dashboardOn: true }, null, false],
  ["a dashboard someone watches", { projectId: null, viewerMode: "shared", dashboardOn: true }, "watcher", false],
])("the node knows whether it is only watched: %s", (_what, flow, role, watched, namesItsLoad = watched) => {
  mockFlow = flow;
  mockRole = role;
  setCurrentProject(ALICES, []);

  renderHook(() => useAutkViewBehavior({ nodeId: "gpu" } as any, {} as any));

  const { watched: only, namesItsLoad: names } = mockOptions.mock.calls[0][0];
  expect([!!only, !!names]).toEqual([watched, namesItsLoad]);
});
