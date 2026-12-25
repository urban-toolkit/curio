/**
 * A scenario dropped from the Scenario Catalog whose fixed context has no
 * saved output in its own project (#662): the drop runs that context first,
 * on the server and in the scenario's project, then asks what it copies again
 * and copies it.
 *
 * - the run is of the source project, on the nodes the plan lists to run;
 * - a run that fails, or the two-runs limit, says why and adds nothing;
 * - a run already going in the source is waited out, then the context runs
 *   itself, as the canvas's play starts again (`runStarts.ts`), in at most
 *   three starts;
 * - a run that ends with the output still unsaved adds nothing;
 * - one of Curio's dataflows gets no run: its plan says what is missing and
 *   lists nothing to run.
 */
import { act, renderHook } from "@testing-library/react";

const mockShowToast = jest.fn();
const mockFlow = {
  scenarios: [],
  nodes: [],
  setScenarios: jest.fn(),
  setOutputs: jest.fn(),
  hydrateRestoredOutputs: jest.fn(),
  markDirty: jest.fn(),
  ensureProjectId: jest.fn(),
  workflowNameRef: { current: "Elsewhere" },
  workflowGoal: "",
};
const mockReactFlow = { getNodes: () => [], getEdges: () => [] };
const mockLoadTrill = jest.fn(() => ({ nodes: [], edges: [] }));

jest.mock("reactflow", () => ({ useReactFlow: () => mockReactFlow }));
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: mockShowToast }) }));
jest.mock("../../hook/useCode", () => ({ useCode: () => ({ loadTrill: mockLoadTrill }) }));
jest.mock("../../registry/packageRegistryBootstrap", () => ({ refreshPackageRegistry: jest.fn() }));
jest.mock("../../registry/projectPackagesStore", () => ({ setCurrentProjectPackages: jest.fn() }));
jest.mock("../../services/datasetCatalog", () => ({ buildDatasetLoaderNodeOptions: jest.fn() }));
jest.mock("../../TrillGenerator", () => ({
  TrillGenerator: { generateTrill: () => ({ dataflow: { nodes: [], edges: [] } }) },
}));
jest.mock("../../utils/scenarios/scenarioParts", () => ({ liveScenarios: (saved: unknown) => saved }));
jest.mock("../../utils/scenarios/scenarioDrop", () => ({
  planScenarioDrop: () => {
    const scenario = { id: "dropped", name: "Existing", color: "#2a9d8f", nodes: [] };
    const set = { id: "set-dropped", name: "Park shade", source: { project: "src", set: "park" } };
    return {
      outputs: [{ source: "buildings", node: "loader-1" }],
      loaders: [],
      scenarios: [scenario],
      sets: [set],
      scenario,
      set,
      made: true,
    };
  },
  dropGraph: () => ({ nodes: [{ id: "loader-1" }], edges: [] }),
  loaderNodes: () => [],
  alreadyInCopy: () => null,
  presentInCopy: () => [],
}));
jest.mock("../../services/scenarioCatalog", () => ({
  scenarioCatalogApi: { getCopyPlan: jest.fn(), copyInto: jest.fn() },
}));
jest.mock("../../services/runs/runsApi", () => {
  const actual = jest.requireActual("../../services/runs/runsApi");
  return { ...actual, runsApi: { start: jest.fn(), follow: jest.fn(), get: jest.fn() } };
});

import { useScenarioDrop } from "../../components/scenarios/useScenarioDrop";
import { scenarioCatalogApi } from "../../services/scenarioCatalog";
import { runsApi } from "../../services/runs/runsApi";
import type { RunEvent } from "../../services/runs/runsApi";

const catalog = scenarioCatalogApi as unknown as { getCopyPlan: jest.Mock; copyInto: jest.Mock };
const runs = runsApi as unknown as { start: jest.Mock; follow: jest.Mock; get: jest.Mock };

const PAYLOAD = { projectId: "src", scenarioId: "existing", name: "Existing", setId: "park", setName: "Park shade" };

/** What the server says a drop of "Existing" from chicago-loop-shadow-towers copies; *toRun* lists the context to run first. */
function plan(toRun: { nodeId: string; label: string }[]): any {
  return {
    scenario: { id: "existing", name: "Existing", color: "#2a9d8f", description: "" },
    set: { id: "park", name: "Park shade" },
    project: { id: "src", name: "Chicago Loop shadow with towers removed or edited" },
    nodes: ["shadow"],
    last: [],
    context: [{ nodeId: "buildings", label: "Buildings", source: { nodeId: "buildings", copiedFrom: [] } }],
    shared: [],
    outcomes: [],
    dataflow: { nodes: [], edges: [] },
    packages: [],
    problems: [],
    toRun,
  };
}

const TO_RUN = plan([{ nodeId: "buildings", label: "Buildings" }]);
const READY = plan([]);
const COPIED = { packages: [], added: [], datasets: {}, outputs: [] };

function run(id: string): any {
  return { id, projectId: "src", status: "queued", targetNodeIds: ["buildings"] };
}

/** Follow streams these events for the run, then ends. */
function streams(events: RunEvent[]) {
  runs.follow.mockImplementation(async (_runId: string, onEvent: (e: RunEvent) => void) => {
    for (const event of events) onEvent(event);
  });
}

const FINISHED_OK: RunEvent[] = [
  { kind: "step_finished", nodeId: "buildings", status: "ok" },
  { kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 },
];

function refused(status: number, message: string, body: Record<string, unknown> = {}) {
  return Object.assign(new Error(message), { status, body: { error: message, ...body } });
}

async function drop() {
  const { result } = renderHook(() => useScenarioDrop());
  let dropped: unknown;
  await act(async () => {
    dropped = await result.current(PAYLOAD, { x: 10, y: 20 });
  });
  return dropped;
}

const errors = () => mockShowToast.mock.calls.filter(([, variant]) => variant === "error").map(([message]) => message);

beforeEach(() => {
  jest.clearAllMocks();
  // Each case says what the server answers: no answer of an earlier case is left.
  for (const mock of [runs.start, runs.follow, runs.get, catalog.getCopyPlan]) mock.mockReset();
  mockFlow.ensureProjectId.mockResolvedValue("target");
  catalog.copyInto.mockResolvedValue(COPIED);
});

it("runs the context on the server in the scenario's project, plans again, then copies", async () => {
  catalog.getCopyPlan.mockResolvedValueOnce(TO_RUN).mockResolvedValueOnce(READY);
  runs.start.mockResolvedValue(run("r1"));
  streams(FINISHED_OK);

  const dropped = await drop();

  expect(runs.start).toHaveBeenCalledTimes(1);
  expect(runs.start).toHaveBeenCalledWith("src", { targets: ["buildings"] });
  expect(mockShowToast).toHaveBeenCalledWith(
    "Running Buildings in Chicago Loop shadow with towers removed or edited for \"Existing\"", "info");
  expect(runs.follow.mock.calls.map(([runId]) => runId)).toEqual(["r1"]);
  expect(catalog.getCopyPlan).toHaveBeenCalledTimes(2);
  expect(catalog.getCopyPlan).toHaveBeenLastCalledWith(PAYLOAD, "target", []);
  expect(catalog.copyInto).toHaveBeenCalledTimes(1);
  // In that order: the run, its end, the second plan, the copy.
  const [started] = runs.start.mock.invocationCallOrder;
  const [followed] = runs.follow.mock.invocationCallOrder;
  const [, replanned] = catalog.getCopyPlan.mock.invocationCallOrder;
  const [copied] = catalog.copyInto.mock.invocationCallOrder;
  expect(started < followed && followed < replanned && replanned < copied).toBe(true);
  expect(dropped).toEqual({ nodes: ["loader-1"], scenario: "dropped", set: "set-dropped" });
  expect(errors()).toEqual([]);
});

it("names every node it runs", async () => {
  catalog.getCopyPlan
    .mockResolvedValueOnce(plan([{ nodeId: "buildings", label: "Buildings" }, { nodeId: "trees", label: "Trees" }]))
    .mockResolvedValueOnce(READY);
  runs.start.mockResolvedValue(run("r1"));
  streams(FINISHED_OK);

  await drop();

  expect(runs.start).toHaveBeenCalledWith("src", { targets: ["buildings", "trees"] });
  expect(mockShowToast).toHaveBeenCalledWith(
    "Running Buildings and Trees in Chicago Loop shadow with towers removed or edited for \"Existing\"", "info");
});

it("a run that fails says why and copies nothing", async () => {
  catalog.getCopyPlan.mockResolvedValue(TO_RUN);
  runs.start.mockResolvedValue(run("r1"));
  streams([
    { kind: "step_finished", nodeId: "buildings", status: "error", stderrTail: "FileNotFoundError: buildings.geojson" },
    { kind: "run_finished", status: "failed", ok: 0, failed: 1, skipped: 0, waiting: 0 },
  ]);

  const dropped = await drop();

  expect(dropped).toBeNull();
  expect(catalog.copyInto).not.toHaveBeenCalled();
  const [message] = errors();
  expect(message).toContain("Buildings");
  expect(message).toContain("Chicago Loop shadow with towers removed or edited");
  expect(message).toContain("FileNotFoundError: buildings.geojson");
});

it("the two-runs limit says so and copies nothing", async () => {
  catalog.getCopyPlan.mockResolvedValue(TO_RUN);
  runs.start.mockRejectedValue(refused(429, "You already have two dataflows running. Wait for one to finish."));

  const dropped = await drop();

  expect(dropped).toBeNull();
  expect(runs.follow).not.toHaveBeenCalled();
  expect(catalog.copyInto).not.toHaveBeenCalled();
  expect(errors()).toEqual([expect.stringContaining("You already have two dataflows running.")]);
});

it("waits for a run of the same nodes already going in the scenario's project, then runs them itself, and copies", async () => {
  catalog.getCopyPlan.mockResolvedValueOnce(TO_RUN).mockResolvedValueOnce(READY);
  runs.start
    .mockRejectedValueOnce(refused(409, "This dataflow is already running.", { runId: "r9" }))
    .mockResolvedValueOnce(run("r1"));
  runs.get.mockImplementation(async (runId: string) => ({ ...run(runId), status: "succeeded" }));
  streams(FINISHED_OK);

  const dropped = await drop();

  expect(runs.start).toHaveBeenCalledTimes(2);
  expect(runs.start).toHaveBeenLastCalledWith("src", { targets: ["buildings"] });
  expect(runs.follow.mock.calls.map(([runId]) => runId)).toEqual(["r9", "r1"]);
  expect(runs.get).toHaveBeenCalledWith("r9");
  expect(mockShowToast).toHaveBeenCalledWith(
    "Chicago Loop shadow with towers removed or edited is already running: \"Existing\" waits for that run to end.",
    "info");
  // In that order: the refused start, the run it names followed to its end, then the drop's own start.
  const [refusedAt, startedAt] = runs.start.mock.invocationCallOrder;
  const [followedAt] = runs.follow.mock.invocationCallOrder;
  const [endReadAt] = runs.get.mock.invocationCallOrder;
  expect(refusedAt < followedAt && followedAt < endReadAt && endReadAt < startedAt).toBe(true);
  expect(catalog.copyInto).toHaveBeenCalledTimes(1);
  expect(dropped).toEqual({ nodes: ["loader-1"], scenario: "dropped", set: "set-dropped" });
  expect(errors()).toEqual([]);
});

it("waits for a run of other nodes already going in the scenario's project, then runs the context itself, and copies", async () => {
  // The run the refusal names ran other nodes and succeeded: the context has
  // no saved output until the drop's own run makes it.
  const followed: string[] = [];
  catalog.getCopyPlan.mockImplementation(async () => (followed.includes("r10") ? READY : TO_RUN));
  runs.start
    .mockRejectedValueOnce(refused(409, "This dataflow is already running.", { runId: "r9" }))
    .mockResolvedValueOnce(run("r10"));
  runs.get.mockImplementation(async (runId: string) => ({ ...run(runId), status: "succeeded" }));
  runs.follow.mockImplementation(async (runId: string, onEvent: (e: RunEvent) => void) => {
    followed.push(runId);
    const events: RunEvent[] = runId === "r9"
      ? [
        { kind: "step_finished", nodeId: "trees", status: "ok" },
        { kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 },
      ]
      : FINISHED_OK;
    for (const event of events) onEvent(event);
  });

  const dropped = await drop();

  expect(errors()).toEqual([]);
  expect(runs.start.mock.calls).toEqual([
    ["src", { targets: ["buildings"] }],
    ["src", { targets: ["buildings"] }],
  ]);
  expect(followed[followed.length - 1]).toBe("r10");
  expect(catalog.copyInto).toHaveBeenCalledTimes(1);
  expect(dropped).toEqual({ nodes: ["loader-1"], scenario: "dropped", set: "set-dropped" });
});

it("starts at most three times while each start is refused for a run already going, then says why", async () => {
  catalog.getCopyPlan.mockResolvedValue(TO_RUN);
  runs.start
    .mockRejectedValueOnce(refused(409, "This dataflow is already running.", { runId: "r7" }))
    .mockRejectedValueOnce(refused(409, "This dataflow is already running.", { runId: "r8" }))
    .mockRejectedValueOnce(refused(409, "This dataflow is already running.", { runId: "r9" }));
  runs.get.mockImplementation(async (runId: string) => ({ ...run(runId), status: "succeeded" }));
  streams(FINISHED_OK);

  const dropped = await drop();

  expect(dropped).toBeNull();
  expect(runs.start).toHaveBeenCalledTimes(3);
  expect(catalog.copyInto).not.toHaveBeenCalled();
  expect(errors()).toEqual([expect.stringContaining("This dataflow is already running.")]);
});

it("a run that ends with the context still unsaved adds nothing", async () => {
  catalog.getCopyPlan.mockResolvedValue(TO_RUN);
  runs.start.mockResolvedValue(run("r1"));
  streams(FINISHED_OK);

  const dropped = await drop();

  expect(dropped).toBeNull();
  expect(runs.start).toHaveBeenCalledTimes(1);
  expect(catalog.copyInto).not.toHaveBeenCalled();
  expect(errors()).toEqual([expect.stringContaining("Buildings")]);
});

it("a scenario of one of Curio's dataflows starts no run there: the drop shows the server's reason and copies nothing", async () => {
  // No account runs Curio's dataflows on the server, so the plan lists
  // nothing to run and says what to do instead (scenario_catalog/service.py).
  const reason = '"Shadow" reads Buildings, which has no saved output in Chicago Loop shadow with towers removed or edited, '
    + "one of Curio's dataflows: copy that dataflow to your account and run the scenario there, then drag it again.";
  catalog.getCopyPlan.mockResolvedValue({ ...READY, problems: [reason] });

  const dropped = await drop();

  expect(dropped).toBeNull();
  expect(runs.start).not.toHaveBeenCalled();
  expect(catalog.getCopyPlan).toHaveBeenCalledTimes(1);
  expect(catalog.copyInto).not.toHaveBeenCalled();
  expect(errors()).toEqual([reason]);
});

it("a plan with nothing to run copies at once, as before", async () => {
  catalog.getCopyPlan.mockResolvedValue(READY);

  const dropped = await drop();

  expect(runs.start).not.toHaveBeenCalled();
  expect(catalog.getCopyPlan).toHaveBeenCalledTimes(1);
  expect(catalog.copyInto).toHaveBeenCalledTimes(1);
  expect(dropped).toEqual({ nodes: ["loader-1"], scenario: "dropped", set: "set-dropped" });
});
