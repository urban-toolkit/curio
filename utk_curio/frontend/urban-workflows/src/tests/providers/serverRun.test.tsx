/**
 * Run All, a node's play and Ctrl+Enter run on the server (useServerRun): the
 * canvas saves, starts a run of the saved revision, and follows its stream.
 *
 * - each event becomes the node state a run in the browser leaves;
 * - the nodes only a browser can run start in the tick the server's part ends,
 *   and each is reported to the run;
 * - Stop gives the button back at once and cancels the run;
 * - a dataflow that already runs is followed rather than refused;
 * - a canvas opened later shows only the outputs whose code it still holds and
 *   that the saved outputs did not restore, saving nothing;
 * - a run waiting for the canvas offers "Finish run".
 */
import { act, renderHook } from "@testing-library/react";

jest.mock("../../services/runs/runsApi", () => {
  const actual = jest.requireActual("../../services/runs/runsApi");
  return {
    ...actual,
    runsApi: {
      start: jest.fn(),
      get: jest.fn(),
      listForProject: jest.fn(),
      cancel: jest.fn(),
      reportStep: jest.fn(),
      follow: jest.fn(),
    },
  };
});

import { runsApi } from "../../services/runs/runsApi";
import type { Run, RunEvent, RunStep } from "../../services/runs/runsApi";
import { useServerRun } from "../../providers/flow/useServerRun";
import {
  STOPPED_MESSAGE,
  browserWalk,
  nodeChangeFor,
  undrawnMaps,
} from "../../providers/flow/serverRunSteps";
import { nodesToRunUpTo } from "../../providers/flow/runLevels";
import { runKeyOf } from "../../utils/references/runKeys";
import { CURIO_UNIVERSAL_NODE_TYPE } from "../../constants";

const api = runsApi as jest.Mocked<typeof runsApi>;

function step(nodeId: string, fields: Partial<RunStep> = {}): RunStep {
  return {
    nodeId, label: nodeId, nodeType: "curio.builtin/python-computation", level: 0,
    role: "run", status: "pending", startedAt: null, finishedAt: null, durationMs: null,
    outputPath: null, outputType: null, installedDatasetId: null, codeSha256: null,
    stdoutTail: null, stderrTail: null, skipReason: null, ...fields,
  };
}

function run(id: string, steps: RunStep[], fields: Partial<Run> = {}): Run {
  return {
    id, projectId: "p1", projectName: "Flow", trigger: "all", targetNodeId: null,
    wholeDataflow: true, rerunOf: null, specRevision: 3, status: "queued",
    createdAt: null, startedAt: null, finishedAt: null,
    counts: { ok: 0, failed: 0, skipped: 0, waiting: 0 }, error: null, live: true,
    steps, ...fields,
  };
}

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

/** The hook over a canvas of plain nodes, with every dependency a spy. */
function harness(initial: Array<{ id: string; type?: string; data?: any }>, edges: any[] = []) {
  let nodes = initial.map((n) => ({ id: n.id, type: n.type, position: { x: 0, y: 0 }, data: { ...(n.data ?? {}) } }));
  const setNodes = jest.fn((next: any) => { nodes = typeof next === "function" ? next(nodes) : next; });
  const reactFlow: any = {
    getNode: (id: string) => nodes.find((n) => n.id === id),
    getNodes: () => nodes,
    getEdges: () => edges,
  };
  const deps = {
    reactFlow,
    setNodes,
    showToast: jest.fn(),
    // The dataflow's id once the server has this tab's every change.
    keepDataflow: jest.fn().mockResolvedValue("p1"),
    applyNewOutput: jest.fn(),
    setOutputs: jest.fn(),
    hydrateRestoredOutputs: jest.fn(),
    markNodeExecutedRef: { current: jest.fn() },
    markNodeErroredRef: { current: jest.fn() },
    playNodes: jest.fn().mockReturnValue(true),
    runAllStateRef: { current: null },
    emittedForInputRef: { current: new Map() },
    outputsRef: { current: [] as any[] },
    workflowNameRef: { current: "Flow" },
    nodeExecProv: jest.fn(),
    flushInstallSyncRef: { current: jest.fn() },
    surfaceInstallWarnings: jest.fn(),
  };
  const hook = renderHook(() => useServerRun(deps as any));
  const shown = (id: string) => nodes.find((n) => n.id === id)?.data?.serverOutput?.output;
  const node = (id: string) => nodes.find((n) => n.id === id);
  return { hook, deps, shown, node };
}

/** Follow the run through a stream the test drives. */
function stream() {
  const handle: { emit: (e: RunEvent) => void; runIds: string[] } = { emit: () => {}, runIds: [] };
  api.follow.mockImplementation((runId, onEvent, signal) => {
    handle.runIds.push(runId);
    handle.emit = (event) => act(() => onEvent(event));
    return new Promise<void>((resolve) => signal?.addEventListener("abort", () => resolve()));
  });
  return handle;
}

beforeEach(() => {
  jest.clearAllMocks();
  api.cancel.mockResolvedValue(run("r1", []));
  api.reportStep.mockResolvedValue(run("r1", []));
});

describe("what an event does to its node", () => {
  const ran = { role: "run" as const, status: "running" as const };

  it("a started step runs, a finished one shows its reply, a skipped one says why", () => {
    expect(nodeChangeFor({ kind: "step_started", nodeId: "a", startedAt: 1 }, ran, { started: false }))
      .toEqual({ kind: "running" });
    const reply = { stdout: ["hi"], stderr: "", output: { path: "art-a", dataType: "dataframe" } };
    expect(nodeChangeFor({ kind: "step_finished", nodeId: "a", status: "ok", reply }, ran, { started: true }))
      .toMatchObject({ kind: "result", reply });
    expect(nodeChangeFor({ kind: "step_finished", nodeId: "a", status: "skipped", skipReason: "No data yet" }, ran, { started: false }))
      .toEqual({ kind: "skipped", reason: "No data yet" });
  });

  it("a failure the engine made, with no reply, shows its stderr as a failed run", () => {
    const change = nodeChangeFor(
      { kind: "step_finished", nodeId: "a", status: "error", stderrTail: "Unknown reference" }, ran, { started: true },
    );
    expect(change).toMatchObject({ kind: "result", reply: { stderr: "Unknown reference", output: { path: "" } } });
  });

  it("a stopped node that never started keeps what it showed", () => {
    const stopped = { kind: "step_finished" as const, nodeId: "a", status: "cancelled" as const };
    expect(nodeChangeFor(stopped, ran, { started: true })).toEqual({ kind: "stopped" });
    expect(nodeChangeFor(stopped, ran, { started: false })).toBeNull();
  });

  it("a forwarded node, a browser node and a waiting one are left to the canvas", () => {
    for (const status of ["forwarded", "browser", "waiting"] as const) {
      expect(nodeChangeFor({ kind: "step_finished", nodeId: "a", status }, ran, { started: false })).toBeNull();
    }
  });

  it("a node whose package is not installed takes the result a run kept of it, and shows no failure of its own", () => {
    const missing = { role: "missing" as const, status: "running" as const };
    const reply = { stdout: [], stderr: "", output: { path: "art-a", dataType: "dataframe" }, reused: { madeAt: "2026-12-24T15:12:00" } };
    expect(nodeChangeFor({ kind: "step_finished", nodeId: "a", status: "ok", reply }, missing, { started: false }))
      .toMatchObject({ kind: "result", reply });
    expect(nodeChangeFor(
      { kind: "step_finished", nodeId: "a", status: "error", stderrTail: "No installed package provides x/y" }, missing, { started: false },
    )).toBeNull();
  });

  it("a step's progress says what the running node does, such as a download", () => {
    const message = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";
    // Cast: the event is the stream's, whatever the types of the code under test name.
    const event = { kind: "step_progress", nodeId: "a", message, done: 1210000000, total: 3440000000 } as any;
    expect(nodeChangeFor(event, ran, { started: true })).toEqual({ kind: "progress", message });
  });
});

describe("which nodes the browser still runs", () => {
  const steps = new Map([
    ["code", { role: "run" as const, status: "ok" as const }],
    ["pool", { role: "forward" as const, status: "forwarded" as const }],
    ["map", { role: "browser" as const, status: "browser" as const }],
    ["after", { role: "run" as const, status: "waiting" as const }],
    ["chart", { role: "forward" as const, status: "forwarded" as const }],
  ]);
  const edges: any[] = [
    { source: "code", target: "pool" }, { source: "pool", target: "map" },
    { source: "map", target: "after" }, { source: "code", target: "chart" },
  ];

  it("a play: browser and waiting nodes, and the forwarded nodes above them", () => {
    expect(new Set(browserWalk(steps, edges, "after"))).toEqual(new Set(["pool", "map", "after"]));
    // A played chart the run only forwarded is drawn by the browser, as its play draws it.
    expect(browserWalk(new Map([["chart", { role: "forward" as const, status: "forwarded" as const }]]), [], "chart"))
      .toEqual(["chart"]);
  });

  it("a run of the whole dataflow: every forwarded chart, map and pool too, as Run All plays every node", () => {
    expect(new Set(browserWalk(steps, edges))).toEqual(new Set(["pool", "map", "after", "chart"]));
  });

  it("a run of several nodes: as a play of each, so a chart among them draws and one outside does not (#845)", () => {
    expect(new Set(browserWalk(steps, edges, ["code", "chart"]))).toEqual(new Set(["pool", "map", "after", "chart"]));
    expect(new Set(browserWalk(steps, edges, ["code"]))).toEqual(new Set(["pool", "map", "after"]));
  });

  // A map nobody has written hands its input on, so a run on the server
  // passes it by. One the canvas never drew is drawn by the run all the same.
  it("a play through a map nobody has written that was never drawn: that map too", () => {
    const passed = new Map([
      ["code", { role: "run" as const, status: "ok" as const }],
      ["map", { role: "forward" as const, status: "forwarded" as const }],
      ["count", { role: "run" as const, status: "ok" as const }],
    ]);
    const line: any[] = [{ source: "code", target: "map" }, { source: "map", target: "count" }];
    const undrawn = new Set(["map"]);
    expect(browserWalk(passed, line, "count", undrawn)).toEqual(["map"]);
    expect(browserWalk(passed, line, ["count"], undrawn)).toEqual(["map"]);
    // Not one drawn before, nor one below the played node.
    expect(browserWalk(passed, line, "count")).toEqual([]);
    expect(browserWalk(passed, line, "code", undrawn)).toEqual([]);
  });

  it("a map that was never drawn is an Autark node nobody has written that shows no outcome", () => {
    const map = "curio.builtin/autk-grammar";
    const starter = '{"map": {"layerRefs": [{"dataRef": "input_0"}]}}';
    const node = (id: string, nodeType: string, data: object): any => ({
      id, type: CURIO_UNIVERSAL_NODE_TYPE, position: { x: 0, y: 0 }, data: { nodeType, ...data },
    });
    expect(undrawnMaps([
      node("opened", map, { code: "", defaultCode: "" }),
      node("dropped", `${map}@1`, { code: "{}" }),
      node("showing its starter", map, { code: starter, starter }),
      node("drawn", map, { code: starter, starter, output: { code: "success", content: "" } }),
      node("failed", map, { code: "", output: { code: "error", content: "boom" } }),
      node("typed", map, { code: '{"map": {}}', starter }),
      node("written from outside", map, { code: starter, defaultCode: starter, starter }),
      node("a chart", "curio.builtin/vis-vega", { code: "" }),
    ])).toEqual(new Set(["opened", "dropped", "showing its starter"]));
  });
});

describe("a run started on the canvas", () => {
  it("starts once the server has this tab's last change, with no save and no revision", async () => {
    stream();
    api.start.mockResolvedValue(run("r1", [step("a")]));
    const { hook, deps } = harness([{ id: "a" }]);

    await act(async () => { await hook.result.current.startRun(); });

    expect(deps.keepDataflow).toHaveBeenCalledTimes(1);
    // The server runs the dataflow as its doc holds it.
    expect(api.start).toHaveBeenCalledWith("p1", {});
    expect(deps.keepDataflow.mock.invocationCallOrder[0])
      .toBeLessThan(api.start.mock.invocationCallOrder[0]);
    expect(hook.result.current.serverRunActive).toBe(true);
  });

  it("runs nothing when there is no dataflow to run, and gives the button back", async () => {
    // keepDataflow said why itself (a guest, a shared view, a create that failed).
    const { hook, deps } = harness([{ id: "a" }]);
    deps.keepDataflow.mockResolvedValue(null);

    await act(async () => { await hook.result.current.startRun(); });

    expect(api.start).not.toHaveBeenCalled();
    expect(hook.result.current.serverRunActive).toBe(false);
    expect(deps.showToast).not.toHaveBeenCalled();
  });

  it("turns each event into the node state a run in the browser leaves", async () => {
    const live = stream();
    // "d" keeps the run going to the end of the test.
    api.start.mockResolvedValue(run("r1", [step("a"), step("b"), step("c"), step("d", { level: 1 })]));
    const { hook, deps, shown, node } = harness([
      { id: "a", data: { code: "return 1" } }, { id: "b" }, { id: "c" }, { id: "d" },
    ]);
    await act(async () => { await hook.result.current.startRun(); });

    live.emit({ kind: "step_started", nodeId: "a", startedAt: 1700000000 });
    expect(shown("a")).toEqual({ code: "exec", content: "" });

    live.emit({
      kind: "step_finished", nodeId: "a", status: "ok", startedAt: 1700000000, finishedAt: 1700000002,
      reply: { stdout: ["ran a"], stderr: "", input: null, output: { path: "art-a", dataType: "dataframe" } },
    });
    expect(shown("a")).toEqual({
      code: "success",
      content: "stdout:\nran a\nSaved to file: art-a",
      runKey: runKeyOf("return 1", undefined, undefined),
    });
    expect(deps.applyNewOutput).toHaveBeenCalledWith({ nodeId: "a", output: { path: "art-a", dataType: "dataframe" } });
    expect(deps.nodeExecProv).toHaveBeenCalledTimes(1);
    expect(deps.nodeExecProv.mock.calls[0][3]).toBe("a");
    expect(deps.nodeExecProv.mock.calls[0][6]).toBe("return 1");

    live.emit({ kind: "step_finished", nodeId: "b", status: "error", stderrTail: "Traceback: boom" });
    expect(shown("b")).toMatchObject({ code: "error", content: "Traceback: boom" });
    expect(deps.markNodeErroredRef.current).toHaveBeenCalledWith("b");

    live.emit({ kind: "step_finished", nodeId: "c", status: "skipped", skipReason: 'No data yet: "b" failed.' });
    expect(node("c")?.data.skipExec).toBe(1);
    expect(node("c")?.data.skipReason).toBe('No data yet: "b" failed.');

    // A replayed event is not applied twice.
    live.emit({ kind: "step_finished", nodeId: "a", status: "ok", reply: { output: { path: "art-a" } } });
    expect(deps.applyNewOutput).toHaveBeenCalledTimes(1);
    expect(hook.result.current.serverRunActive).toBe(true);
  });

  it("shows a step's progress on its node while it runs, such as its weights downloading, then its outcome", async () => {
    const live = stream();
    // "d" keeps the run going to the end of the test.
    api.start.mockResolvedValue(run("r1", [step("track"), step("d", { level: 1 })]));
    const { hook, shown } = harness([{ id: "track", data: { code: "return 1" } }, { id: "d" }]);
    await act(async () => { await hook.result.current.startRun(); });
    const message = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";

    live.emit({ kind: "step_started", nodeId: "track", startedAt: 1700000000 });
    // Cast: the event is the stream's, whatever the types of the code under test name.
    live.emit({ kind: "step_progress", nodeId: "track", message, done: 1210000000, total: 3440000000 } as any);
    expect(shown("track")).toEqual({ code: "exec", content: message });

    // The downloads over, the node runs.
    live.emit({ kind: "step_progress", nodeId: "track", message: "" } as any);
    expect(shown("track")).toEqual({ code: "exec", content: "" });

    live.emit({
      kind: "step_finished", nodeId: "track", status: "ok", startedAt: 1700000000, finishedAt: 1700000060,
      reply: { stdout: ["ran"], stderr: "", input: null, output: { path: "art-track", dataType: "int" } },
    });
    expect(shown("track")).toMatchObject({ code: "success" });
    // A progress replayed after the outcome changes nothing.
    live.emit({ kind: "step_progress", nodeId: "track", message } as any);
    expect(shown("track")).toMatchObject({ code: "success" });
    expect(hook.result.current.serverRunActive).toBe(true);
  });

  it("puts a step's outcome on its node's data at once, a result with its run key", async () => {
    // The node mirrors its outcome onto its data only once it renders it
    // (useNodeState). A Data Pool handing on an input as the step lands copies
    // the data before then, and the copy is what the canvas keeps.
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("edit"), step("count", { level: 1 })]));
    const { hook, node } = harness([{ id: "edit", data: { code: "return input_0" } }, { id: "count" }]);
    await act(async () => { await hook.result.current.startRun(); });

    live.emit({ kind: "step_started", nodeId: "edit", startedAt: 1700000000 });
    expect({ ...node("edit")!.data }.output).toEqual({ code: "exec", content: "" });

    live.emit({
      kind: "step_finished", nodeId: "edit", status: "ok", startedAt: 1700000000, finishedAt: 1700000002,
      reply: { stdout: ["7 removed."], stderr: "", input: null, output: { path: "art-edit", dataType: "outputs" } },
    });
    const copy = { ...node("edit")!.data, input: { path: "art-layers", dataType: "list" } };
    expect(copy.output).toEqual({
      code: "success",
      content: "stdout:\n7 removed.\nSaved to file: art-edit",
      runKey: runKeyOf("return input_0", undefined, undefined),
    });
    expect(copy.executedCode).toBe(runKeyOf("return input_0", undefined, undefined));

    live.emit({ kind: "step_finished", nodeId: "count", status: "error", stderrTail: "Traceback: boom" });
    expect(node("count")!.data.output).toMatchObject({ code: "error", content: "Traceback: boom" });
    expect(node("count")!.data.executedCode).toBeUndefined();
  });

  it("stamps a result with the selection its run started with, so a tag emptied meanwhile leaves the node stale", async () => {
    // The selection tags e2e after a reopen: Run All runs the counting node on
    // the ids the save wrote, the chart is drawn anew meanwhile and empties the
    // tag, and the node's result lands after that. Stamped with the empty tag,
    // the node read as current, and a play below reused the five rows it
    // counted (`<<R 5>>`, not `<<R 0>>`).
    const picked = (ids: number[]) => [{ name: "picked", node: "scatter", column: "osm_id", ids }];
    const sent = picked([1001, 1002, 1003, 1004, 1005]);
    const code = "ids = [!! selection picked !!]\nreturn input_0[input_0['osm_id'].isin(ids)]";
    const edges = [{ id: "count->reader", source: "count", target: "reader" }];
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("count"), step("reader", { level: 1 })]));
    const { hook, node } = harness(
      [{ id: "count", data: { code, selections: sent } }, { id: "reader", data: { code: "return input_0" } }],
      edges,
    );
    await act(async () => { await hook.result.current.startRun(); });

    node("count")!.data.selections = picked([]);
    live.emit({
      kind: "step_finished", nodeId: "count", status: "ok", startedAt: 1700000000, finishedAt: 1700000002,
      reply: { stdout: ["<<N 5>>"], stderr: "", input: null, output: { path: "art-count", dataType: "dataframe" } },
    });

    const ranWith = runKeyOf(code, undefined, sent);
    expect(node("count")!.data.serverOutput.output.runKey).toBe(ranWith);
    expect(node("count")!.data.executedCode).toBe(ranWith);
    const { willRun } = nodesToRunUpTo(
      "reader", [node("count"), node("reader")] as any, edges as any, new Map(),
    );
    expect(willRun.has("count")).toBe(true);
  });

  /**
   * a, b, c and d, each feeding the next, after a Run All. *play* plays a node
   * on the server, which runs *ran*: the nodes whose results the canvas handed
   * over for reuse.
   */
  async function chainThatRan() {
    const live = stream();
    const chain = ["a", "b", "c", "d"];
    const edges = chain.slice(1).map((target, i) => ({ id: `${chain[i]}->${target}`, source: chain[i], target }));
    const { hook, deps, node } = harness(chain.map((id) => ({ id, data: { code: "return 1" } })), edges);
    // As the canvas hands an output on: kept for a play to reuse, and the next node's input.
    deps.applyNewOutput.mockImplementation((made: any) => {
      deps.outputsRef.current = [...deps.outputsRef.current.filter((o) => o.nodeId !== made.nodeId), made];
      edges.filter((edge) => edge.source === made.nodeId).forEach((edge) => { node(edge.target)!.data.input = made.output; });
    });
    let runs = 0;
    const play = async (target: string | undefined, ran: string[]) => {
      runs += 1;
      api.start.mockResolvedValue(run(`r${runs}`, ran.map((id) => step(id))));
      await act(async () => { await hook.result.current.startRun(target); });
      for (const nodeId of ran) {
        live.emit({
          kind: "step_finished", nodeId, status: "ok",
          reply: { input: node(nodeId)!.data.input, output: { path: `${nodeId}-${runs}`, dataType: "dataframe" } },
        });
      }
      expect(api.start).toHaveBeenCalledTimes(runs);
      return Object.keys(api.start.mock.calls[runs - 1][1].reuse ?? {}).sort();
    };
    await play(undefined, chain);
    return { play, node };
  }

  it("hands a play every result above its node, also once a node among them ran again with nothing changed", async () => {
    const { play } = await chainThatRan();
    expect(await play("d", ["d"])).toEqual(["a", "b", "c"]);

    expect(await play("b", ["b"])).toEqual(["a"]);

    expect(await play("d", ["d"])).toEqual(["a", "b", "c"]);
  });

  it("hands a play no result made from code a node above it no longer ran, until it is made again", async () => {
    const { play, node } = await chainThatRan();
    node("b")!.data.code = "return 2";
    expect(await play("b", ["b"])).toEqual(["a"]);

    expect(await play("d", ["c", "d"])).toEqual(["a", "b"]);

    expect(await play("d", ["d"])).toEqual(["a", "b", "c"]);
  });

  it("files a run's entry with the code the run started with, not code typed while it ran", async () => {
    // Typing in the node while its run goes is the node's next change. Filed
    // with the code the node held when the result landed, the entry named
    // code the run never ran, and the history could not tell the typing came
    // after the run.
    const live = stream();
    // "b" keeps the run going to the end of the test.
    api.start.mockResolvedValue(run("r1", [step("a"), step("b", { level: 1 })]));
    const { hook, deps, node } = harness([{ id: "a", data: { code: "return 1" } }, { id: "b" }]);
    await act(async () => { await hook.result.current.startRun(); });

    node("a")!.data.code = "return 2";
    live.emit({
      kind: "step_finished", nodeId: "a", status: "ok", startedAt: 1700000000, finishedAt: 1700000002,
      reply: { stdout: [], stderr: "", input: null, output: { path: "art-a", dataType: "value" } },
    });

    expect(deps.nodeExecProv).toHaveBeenCalledTimes(1);
    expect(deps.nodeExecProv.mock.calls[0][3]).toBe("a");
    expect(deps.nodeExecProv.mock.calls[0][6]).toBe("return 1");
  });

  it("ends as its last step lands, starting the browser's part in that tick, and reports each node", async () => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("osm", { role: "browser" }), step("count", { level: 1 })]));
    const { hook, deps } = harness([{ id: "osm" }, { id: "count" }], [{ source: "osm", target: "count" }]);
    await act(async () => { await hook.result.current.startRun(); });

    live.emit({ kind: "step_finished", nodeId: "osm", status: "browser" });
    expect(deps.playNodes).not.toHaveBeenCalled();
    expect(hook.result.current.serverRunActive).toBe(true);
    // The last step: the run is over, before the record's own run_finished.
    live.emit({ kind: "step_finished", nodeId: "count", status: "waiting", skipReason: "Waits for the canvas" });

    expect(hook.result.current.serverRunActive).toBe(false);
    expect(deps.playNodes).toHaveBeenCalledTimes(1);
    expect(new Set(deps.playNodes.mock.calls[0][0])).toEqual(new Set(["osm", "count"]));
    live.emit({ kind: "run_finished", status: "needs_canvas", ok: 0, failed: 0, skipped: 0, waiting: 1 });
    expect(deps.playNodes).toHaveBeenCalledTimes(1);

    const { onNodeDone } = deps.playNodes.mock.calls[0][1];
    onNodeDone("osm", { failed: false });
    onNodeDone("count", { failed: true, skipReason: "The node feeding this one failed." });
    expect(api.reportStep).toHaveBeenCalledWith("r1", "osm", { status: "ok" });
    expect(api.reportStep).toHaveBeenCalledWith("r1", "count", {
      status: "error", message: "The node feeding this one failed.",
    });
  });

  it("draws a map nobody has written the first time a node below it is played, and only then", async () => {
    const live = stream();
    const { hook, deps, node } = harness(
      [
        { id: "load" },
        {
          id: "map", type: CURIO_UNIVERSAL_NODE_TYPE,
          data: { nodeType: "curio.builtin/autk-grammar", code: "", defaultCode: "" },
        },
        { id: "count" },
      ],
      [{ source: "load", target: "map" }, { source: "map", target: "count" }],
    );
    const play = async (runId: string) => {
      api.start.mockResolvedValue(run(runId, [
        step("load"), step("map", { level: 1, role: "forward" }), step("count", { level: 2 }),
      ], { trigger: "node", targetNodeId: "count", wholeDataflow: false }));
      await act(async () => { await hook.result.current.startRun("count"); });
      live.emit({ kind: "step_finished", nodeId: "load", status: "ok", reply: { output: { path: "art-load" } } });
      live.emit({ kind: "step_finished", nodeId: "map", status: "forwarded" });
      live.emit({ kind: "step_finished", nodeId: "count", status: "ok", reply: { output: { path: "art-count" } } });
    };

    await play("r1");
    expect(deps.playNodes).toHaveBeenCalledTimes(1);
    expect(deps.playNodes.mock.calls[0][0]).toEqual(["map"]);

    node("map")!.data.output = { code: "success", content: "" };
    await play("r2");
    expect(deps.playNodes).toHaveBeenCalledTimes(1);
  });

  it("Stop gives the button back at once, cancels the run, and a running node says it stopped", async () => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("a"), step("b", { level: 1 })]));
    const { hook, shown } = harness([{ id: "a" }, { id: "b" }]);
    await act(async () => { await hook.result.current.startRun(); });
    live.emit({ kind: "step_started", nodeId: "a", startedAt: 1 });

    act(() => hook.result.current.stopRun());

    expect(hook.result.current.serverRunActive).toBe(false);
    expect(api.cancel).toHaveBeenCalledWith("r1");
    expect(shown("a")).toEqual({ code: "error", content: STOPPED_MESSAGE });
    expect(shown("b")).toBeUndefined();
  });

  it("follows the run already going when the dataflow runs, and says so", async () => {
    const live = stream();
    api.start.mockRejectedValue(Object.assign(new Error("This dataflow is already running."), {
      status: 409, body: { runId: "r9" },
    }));
    api.get.mockResolvedValue(run("r9", [step("a")], { status: "running" }));
    const { hook, deps } = harness([{ id: "a" }]);

    await act(async () => { await hook.result.current.startRun(); });

    expect(api.get).toHaveBeenCalledWith("r9");
    expect(live.runIds).toEqual(["r9"]);
    expect(hook.result.current.serverRunActive).toBe(true);
    expect(deps.showToast).toHaveBeenCalledWith(expect.stringContaining("already running"), "info");
  });

  it("follows a run another tab started as a run opened later: that tab runs its browser part", async () => {
    // No tab saves a revision of its own, so any run already going is one
    // this click did not start.
    const live = stream();
    api.start.mockRejectedValue(Object.assign(new Error("This dataflow is already running."), {
      status: 409, body: { runId: "r8" },
    }));
    api.get.mockResolvedValue(run("r8", [step("osm", { role: "browser" })], { status: "running" }));
    const { hook, deps } = harness([{ id: "osm" }]);

    await act(async () => { await hook.result.current.startRun(); });

    expect(live.runIds).toEqual(["r8"]);
    expect(deps.showToast).toHaveBeenCalledWith(expect.stringContaining("already running"), "info");
    // Not this click's run: the browser's part is left to Finish run.
    live.emit({ kind: "step_finished", nodeId: "osm", status: "browser" });
    expect(hook.result.current.serverRunActive).toBe(false);
    expect(deps.playNodes).not.toHaveBeenCalled();
  });

  it("sends a browser node's report again while the server still writes the run's end", async () => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("osm", { role: "browser" })]));
    api.reportStep
      .mockRejectedValueOnce(Object.assign(new Error("The run is still going"), { status: 409 }))
      .mockResolvedValue(run("r1", []));
    const { hook, deps } = harness([{ id: "osm" }]);
    await act(async () => { await hook.result.current.startRun(); });
    live.emit({ kind: "step_finished", nodeId: "osm", status: "browser" });

    deps.playNodes.mock.calls[0][1].onNodeDone("osm", { failed: false });
    await act(async () => { await new Promise((r) => setTimeout(r, 700)); });

    expect(api.reportStep).toHaveBeenCalledTimes(2);
    expect(api.reportStep).toHaveBeenLastCalledWith("r1", "osm", { status: "ok" });
  });

  it("a played node says it runs from the click, and gets its output back if there is no dataflow to run", async () => {
    const before = { code: "success", content: "Saved to file: old" };
    const { hook, deps, shown } = harness([{ id: "a", data: { output: before } }]);
    let fail: (err: Error) => void = () => {};
    deps.keepDataflow.mockReturnValue(new Promise((_, reject) => { fail = reject; }));

    let started: Promise<void> = Promise.resolve();
    act(() => { started = hook.result.current.startRun("a"); });
    expect(shown("a")).toEqual({ code: "exec", content: "" });

    await act(async () => { fail(new Error("Guest users cannot save projects")); await started; });

    expect(shown("a")).toEqual(before);
    expect(api.start).not.toHaveBeenCalled();
    expect(hook.result.current.serverRunActive).toBe(false);
    expect(deps.showToast).toHaveBeenCalledWith(expect.stringContaining("was not run"), "error");
  });

  it("a result put back for a run that never started says what made it, not the code typed since", async () => {
    const before = { code: "success", content: "Saved to file: old" };
    const { hook, deps, shown } = harness([{ id: "a", data: { output: before, code: "new", executedCode: "old" } }]);
    deps.keepDataflow.mockRejectedValue(new Error("Guest users cannot save projects"));

    await act(async () => { await hook.result.current.startRun("a"); });

    expect(shown("a")).toEqual({ ...before, runKey: "old" });
  });

  it("a run of several nodes sends them with the outputs it reuses above them, marking none running first (#845)", async () => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("b"), step("c", { level: 1 }), step("chart", { level: 2, role: "forward" })], {
      trigger: "auto", targetNodeIds: ["b", "c", "chart"], wholeDataflow: false,
    }));
    const current = { output: { code: "success" }, code: "x", executedCode: runKeyOf("x", undefined, undefined) };
    const { hook, deps, shown } = harness(
      [{ id: "a", data: current }, { id: "b", data: { output: { code: "success", content: "old b" } } }, { id: "c" }, { id: "chart" }],
      [
        { id: "e1", source: "a", target: "b", sourceHandle: "out", targetHandle: "in_0" },
        { id: "e2", source: "b", target: "c", sourceHandle: "out", targetHandle: "in_0" },
        { id: "e3", source: "c", target: "chart", sourceHandle: "out", targetHandle: "in_0" },
      ],
    );
    const kept = { path: "art-a", dataType: "dataframe" };
    deps.outputsRef.current = [{ nodeId: "a", output: kept }];

    await act(async () => { await hook.result.current.startRun(["b", "c", "chart"]); });

    expect(api.start).toHaveBeenCalledWith("p1", { targets: ["b", "c", "chart"], reuse: { a: kept } });
    expect(shown("b")).toBeUndefined();

    // The chart among them is drawn by the run's browser part, as a play of it would.
    live.emit({ kind: "step_finished", nodeId: "b", status: "ok", reply: { output: { path: "art-b" } } });
    live.emit({ kind: "step_finished", nodeId: "c", status: "ok", reply: { output: { path: "art-c" } } });
    live.emit({ kind: "step_finished", nodeId: "chart", status: "forwarded" });
    expect(deps.playNodes).toHaveBeenCalledTimes(1);
    expect(deps.playNodes.mock.calls[0][0]).toEqual(["chart"]);
  });

  it.each([[false], [true]])("a play may use its node's kept result, on the server and in the tab, unless asked to compute it (%s)", async (fresh) => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("map", { role: "browser" })], { trigger: "node", targetNodeId: "map" }));
    const { hook, deps } = harness([{ id: "map" }]);

    await act(async () => { await hook.result.current.startRun("map", { fresh }); });
    live.emit({ kind: "step_finished", nodeId: "map", status: "browser" });

    expect(api.start).toHaveBeenCalledWith("p1", { target: "map", reuse: {}, ...(fresh ? { fresh: true } : {}) });
    expect(deps.playNodes).toHaveBeenCalledWith(["map"], expect.anything(), fresh ? ["map"] : []);
  });

  it.each([[false], [true]])("a run that sends no runs to a server says so, in its part in the browser too (send %s)", async (send) => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("map", { role: "browser" })], { trigger: "auto", targetNodeIds: ["map"] }));
    const { hook, deps } = harness([{ id: "map" }]);

    await act(async () => { await hook.result.current.startRun(["map"], { send }); });
    live.emit({ kind: "step_finished", nodeId: "map", status: "browser" });

    expect(api.start).toHaveBeenCalledWith("p1", { targets: ["map"], reuse: {}, ...(send ? {} : { send: false }) });
    const [[played, hooks]] = deps.playNodes.mock.calls;
    expect([played, hooks.send]).toEqual([["map"], send ? undefined : false]);
  });

  it("a played browser node gets its earlier output back only while it still reads running", async () => {
    // An Autark node reports done in the tick it shows its result, before
    // `data.output` follows, so the node itself decides (UniversalNode).
    const live = stream();
    const before = { code: "success", content: "Loaded 1 table" };
    api.start.mockResolvedValue(run("r1", [step("map", { role: "browser" })], { trigger: "node", targetNodeId: "map" }));
    const { hook, deps, node } = harness([{ id: "map", data: { output: before } }]);
    await act(async () => { await hook.result.current.startRun("map"); });
    live.emit({ kind: "step_finished", nodeId: "map", status: "browser" });
    expect(deps.playNodes).toHaveBeenCalledTimes(1);

    // The node's own play has ended; `data.output` still reads the click's running.
    node("map")!.data.output = { code: "exec", content: "" };
    deps.playNodes.mock.calls[0][1].onNodeDone("map", { failed: false });

    expect(node("map")!.data.serverOutput).toMatchObject({ output: before, onlyIfRunning: true });
  });

  it("an output the run could not install warns as after a save, once", async () => {
    // #180: a save answers `dataset_install_warnings` and the canvas warns; a
    // run on the server sends the same warnings with the step's event.
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("a")]));
    const { hook, deps } = harness([{ id: "a" }]);
    await act(async () => { await hook.result.current.startRun(); });
    const warning = { node_id: "a", filename: "art-a", reason: "unsupported type" };
    const finished = {
      kind: "step_finished" as const, nodeId: "a", status: "ok" as const,
      reply: { stdout: [], stderr: "", output: { path: "art-a", dataType: "dataframe" } },
      installWarnings: [warning],
    };

    live.emit(finished);
    live.emit(finished);

    expect(deps.surfaceInstallWarnings).toHaveBeenCalledTimes(1);
    expect(deps.surfaceInstallWarnings).toHaveBeenCalledWith({ dataset_install_warnings: [warning] }, ["a"]);
  });

  it("a run read back from its record still names the library a node could not import", async () => {
    // The stream dropped: the run's record says how it ended, the missing
    // library included, so the node still offers its install (#299).
    const missing = { module: "zzz_absent_lib", distribution: "zzz-absent-lib", installable: true };
    api.start.mockResolvedValue(run("r1", [step("a")]));
    api.follow.mockResolvedValue(undefined);
    api.get.mockResolvedValue(run("r1", [
      step("a", { status: "error", stderrTail: "ModuleNotFoundError: No module named 'zzz_absent_lib'", missingModule: missing as any }),
    ], { status: "failed" }));
    const { hook, shown } = harness([{ id: "a" }]);

    await act(async () => { await hook.result.current.startRun(); });
    await flush();

    expect(shown("a")).toMatchObject({ code: "error", missingModule: missing });
  });

  it("a play in the moment before the server writes the last run's end waits for it, then starts", async () => {
    // The run ends here as its last step lands; the server writes its end a
    // moment later and refuses a start until then, naming that run.
    const live = stream();
    api.start.mockResolvedValueOnce(run("r1", [step("a")]));
    const { hook, deps } = harness([{ id: "a" }]);
    await act(async () => { await hook.result.current.startRun(); });
    live.emit({
      kind: "step_finished", nodeId: "a", status: "ok",
      reply: { stdout: [], stderr: "", output: { path: "art-a", dataType: "dataframe" } },
    });
    expect(hook.result.current.serverRunActive).toBe(false);

    api.start
      .mockRejectedValueOnce(Object.assign(new Error("This dataflow is already running."), {
        status: 409, body: { runId: "r1" },
      }))
      .mockResolvedValueOnce(run("r2", [step("a")]));
    api.get
      .mockResolvedValueOnce(run("r1", [step("a", { status: "ok" })], { status: "running" }))
      .mockResolvedValueOnce(run("r1", [step("a", { status: "ok" })], { status: "succeeded" }));

    await act(async () => { await hook.result.current.startRun("a"); });

    expect(api.start).toHaveBeenCalledTimes(3);
    expect(live.runIds).toEqual(["r1", "r2"]);
    expect(deps.showToast).not.toHaveBeenCalledWith(expect.stringContaining("already running"), "info");
  });
});

describe("a canvas opened after a run", () => {
  it("leaves a finished run's outputs to the load, which shows each node's newest kept result, saving nothing", async () => {
    api.listForProject.mockResolvedValue([run("r1", [], { status: "succeeded" })]);
    api.get.mockResolvedValue(run("r1", [
      step("kept", { status: "ok", outputPath: "art-kept", outputType: "dataframe", codeCurrent: true, stdoutTail: "rows: 3" }),
      step("failed", { status: "error", codeCurrent: true }),
    ], { status: "succeeded" }));
    const { hook, deps, shown } = harness([{ id: "kept" }, { id: "failed" }]);

    await act(async () => { await hook.result.current.attachLatestRun("p1"); });

    expect(shown("kept")).toBeUndefined();
    expect(shown("failed")).toBeUndefined();
    expect(deps.hydrateRestoredOutputs).not.toHaveBeenCalled();
    // Opening a page saves nothing and records no run of its own.
    expect(deps.applyNewOutput).not.toHaveBeenCalled();
    expect(deps.nodeExecProv).not.toHaveBeenCalled();
    expect(api.follow).not.toHaveBeenCalled();
    expect(deps.showToast).not.toHaveBeenCalled();
  });

  it("asks for its own last run, since the owner's list of her dataflow's runs holds her editors' too", async () => {
    api.listForProject.mockResolvedValue([]);
    const { hook } = harness([{ id: "a" }]);

    await act(async () => { await hook.result.current.attachLatestRun("p1"); });

    expect(api.listForProject.mock.calls).toEqual([["p1", { limit: 1, mine: true }]]);
  });

  it("follows a run that is still going", async () => {
    const live = stream();
    api.listForProject.mockResolvedValue([run("r1", [], { status: "running" })]);
    api.get.mockResolvedValue(run("r1", [step("a")], { status: "running" }));
    const { hook } = harness([{ id: "a" }]);

    await act(async () => { await hook.result.current.attachLatestRun("p1"); });

    expect(live.runIds).toEqual(["r1"]);
    expect(hook.result.current.serverRunActive).toBe(true);
  });

  it("a node edited while that run goes is stale once its result lands", async () => {
    // Stamped with the code typed since, the result read as that code's, and a
    // play below reused it.
    const live = stream();
    api.listForProject.mockResolvedValue([run("r1", [], { status: "running" })]);
    api.get.mockResolvedValue(run("r1", [step("a"), step("b", { level: 1 })], { status: "running" }));
    const edges = [{ id: "a->b", source: "a", target: "b" }];
    const { hook, node } = harness([{ id: "a", data: { code: "return 1" } }, { id: "b" }], edges);
    await act(async () => { await hook.result.current.attachLatestRun("p1"); });

    node("a")!.data.code = "return 2";
    live.emit({
      kind: "step_finished", nodeId: "a", status: "ok",
      reply: { output: { path: "art-a", dataType: "dataframe" } },
    });

    expect(node("a")!.data.executedCode).toBe(runKeyOf("return 1", undefined, undefined));
    const { willRun } = nodesToRunUpTo("b", [node("a"), node("b")] as any, edges as any, new Map());
    expect(willRun.has("a")).toBe(true);
  });

  it("offers Finish run for a run waiting for the canvas, and finishes it in the browser", async () => {
    const waiting = run("r1", [
      step("osm", { role: "browser", status: "browser" }),
      step("count", { status: "waiting", level: 1 }),
    ], { status: "needs_canvas" });
    api.listForProject.mockResolvedValue([waiting]);
    api.get.mockResolvedValue(waiting);
    const { hook, deps } = harness([{ id: "osm" }, { id: "count" }], [{ source: "osm", target: "count" }]);

    await act(async () => { await hook.result.current.attachLatestRun("p1"); });

    expect(deps.playNodes).not.toHaveBeenCalled();
    const [, variant, options] = deps.showToast.mock.calls[0];
    expect(variant).toBe("info");
    expect(options.action.label).toBe("Finish run");

    await act(async () => { options.action.onClick(); });
    await flush();
    expect(new Set(deps.playNodes.mock.calls[0][0])).toEqual(new Set(["osm", "count"]));
    deps.playNodes.mock.calls[0][1].onNodeDone("count", { failed: false });
    expect(api.reportStep).toHaveBeenCalledWith("r1", "count", { status: "ok" });
  });
});

describe("a run a program starts while the canvas is open", () => {
  const output = { path: "art-a", dataType: "dataframe" };
  const aDone = { kind: "step_finished" as const, nodeId: "a", status: "ok" as const, reply: { output } };

  it("shows on its nodes, though it ended before the tab asked, and offers Finish run for the browser's part", async () => {
    const live = stream();
    api.get.mockResolvedValue(run("r1", [
      step("a"), step("osm", { role: "browser" }), step("count", { level: 1 }),
    ], { status: "needs_canvas" }));
    const { hook, deps, shown } = harness([{ id: "a" }, { id: "osm" }, { id: "count" }]);

    await act(async () => { await hook.result.current.followStarted("r1"); });
    live.emit(aDone);
    live.emit({ kind: "step_finished", nodeId: "osm", status: "browser" });
    live.emit({ kind: "step_finished", nodeId: "count", status: "waiting" });

    expect(live.runIds).toEqual(["r1"]);
    expect(shown("a")).toMatchObject({ code: "success" });
    expect(deps.markNodeExecutedRef.current).toHaveBeenCalledWith("a");
    expect(deps.hydrateRestoredOutputs).toHaveBeenCalledWith([{ nodeId: "a", output }]);
    // The tab did not start it: it files no entry and runs nothing by itself.
    expect(deps.nodeExecProv).not.toHaveBeenCalled();
    expect(deps.playNodes).not.toHaveBeenCalled();
    expect(deps.showToast.mock.calls[0][2].action.label).toBe("Finish run");
    expect(hook.result.current.serverRunActive).toBe(false);
  });

  it("is not followed again when the tab started it itself", async () => {
    const live = stream();
    api.start.mockResolvedValue(run("r1", [step("a")]));
    api.get.mockResolvedValue(run("r1", [step("a")]));
    const { hook } = harness([{ id: "a" }]);
    await act(async () => { await hook.result.current.startRun(); });

    await act(async () => { await hook.result.current.followStarted("r1"); });
    live.emit(aDone);
    await act(async () => { await hook.result.current.followStarted("r1"); });

    expect(live.runIds).toEqual(["r1"]);
    expect(hook.result.current.serverRunActive).toBe(false);
  });

  it("is left alone once another dataflow opens", async () => {
    stream();
    let answer: (record: Run) => void = () => {};
    api.get.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    const { hook } = harness([{ id: "a" }]);

    await act(async () => {
      const told = hook.result.current.followStarted("r1");
      hook.result.current.detachRun();
      answer(run("r1", [step("a")]));
      await told;
    });

    expect(api.follow).not.toHaveBeenCalled();
  });
});
