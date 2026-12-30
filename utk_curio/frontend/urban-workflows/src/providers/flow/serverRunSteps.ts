// What a run on the server means for the canvas, as plain functions: what an
// event does to its node, which nodes the browser still has to run, which
// outputs a reopened canvas takes from the run, and which ancestor outputs a
// play reuses. useServerRun applies them.
import type { Edge, Node } from "reactflow";
import type { NodeOutput } from "../../hook/useNodeState";
import type { RunEvent, RunStatus, RunStep, StepRole, StepStatus } from "../../services/runs/runsApi";
import type { IOutput } from "./flowTypes";
import { directedEdgesOf, nodesToRunUpTo, type Emitted } from "./runLevels";
import { isAutarkNodeType } from "../../registry/declaredNodes";
import { isPassThroughNode } from "../../utils/dashboardLayout";
import { executionInputRef, gathersInputs, rowsAlone } from "../../utils/flowOutputRef";
import { getFlowNodeCanonicalType } from "../../utils/flowNodeCanonicalType";
import { inputSlotOf } from "../../utils/inputSlots";
import { nobodyHasWritten } from "../../utils/starterSpec";
import { pickedSlotsOf } from "../../utils/widgets/widgetModel";

/** What a node shows when Stop ended the run while it was executing. */
export const STOPPED_MESSAGE = "Stopped before this node finished, so its result was not kept.";

/** A step as the canvas tracks it while the run goes. */
export type TrackedStep = { role: StepRole; status: StepStatus };

export type NodeChange =
  | { kind: "running" }
  /** Still running, and saying what it does, such as a download's progress; nothing to say once that is over. */
  | { kind: "progress"; message: string }
  | { kind: "result"; reply: any; startedAt?: number; finishedAt?: number }
  | { kind: "skipped"; reason: string }
  | { kind: "stopped" };

/**
 * What a step event does to its node, or ``null`` when the canvas does
 * nothing: a node the run forwarded passes its data on as it lands, and one
 * only the browser runs waits for the run's end.
 */
export function nodeChangeFor(
  event: RunEvent,
  step: TrackedStep | undefined,
  { started }: { started: boolean },
): NodeChange | null {
  if (event.kind === "step_started") return { kind: "running" };
  if (event.kind === "step_progress") return { kind: "progress", message: event.message ?? "" };
  if (event.kind !== "step_finished") return null;
  switch (event.status) {
    case "ok":
    case "error":
      // A node whose package is not installed is ok when the run found the
      // result a run kept of it.
      if (step && step.role !== "run" && !(step.role === "missing" && event.status === "ok")) return null;
      return {
        kind: "result",
        reply: event.reply ?? replyFromTails(event),
        startedAt: event.startedAt,
        finishedAt: event.finishedAt,
      };
    case "skipped":
      return { kind: "skipped", reason: event.skipReason ?? "" };
    case "cancelled":
    case "interrupted":
      // A node that never started keeps what it showed.
      return started ? { kind: "stopped" } : null;
    default:
      return null;
  }
}

/**
 * What a running step shows on its node, on the canvas and on a dashboard
 * alike: running, saying what its run says it does, such as how far what it
 * reads has downloaded, until its outcome lands; after that, a replayed event
 * shows nothing. *run* holds the nodes it showed as running (`started`) and
 * those its outcome reached (`applied`). Whether *change* is a running one.
 */
export function showRunning(
  change: NodeChange,
  nodeId: string,
  run: { started: Set<string>; applied: Set<string> },
  showOnNode: (nodeId: string, output: NodeOutput) => void,
): boolean {
  if (change.kind !== "running" && change.kind !== "progress") return false;
  run.started.add(nodeId);
  const content = change.kind === "progress" ? change.message : "";
  if (!run.applied.has(nodeId)) showOnNode(nodeId, { code: "exec", content });
  return true;
}

/**
 * The reply a step stands for when the run kept only its tails: an
 * engine-made failure, or a record. A step that reused what its maker's runs
 * kept says when that was made (`reused`), as its live reply did.
 */
export function replyFromTails(step: {
  output?: { path?: string; dataType?: string } | null;
  stdoutTail?: string | null;
  stderrTail?: string | null;
  reusedMadeAt?: string | null;
}): any {
  const path = step.output?.path ?? "";
  return {
    stdout: step.stdoutTail ? [step.stdoutTail] : [],
    stderr: step.stderrTail ?? "",
    output: { path, dataType: step.output?.dataType ?? "str" },
    ...(step.reusedMadeAt ? { reused: { madeAt: step.reusedMadeAt } } : {}),
  };
}

/** A recorded step as the event that finished it, the library it missed included. */
export function replyFromRecord(step: RunStep): any {
  return {
    ...replyFromTails({
      output: step.outputPath ? { path: step.outputPath, dataType: step.outputType ?? undefined } : null,
      stdoutTail: step.stdoutTail,
      stderrTail: step.stderrTail,
      reusedMadeAt: step.reusedMadeAt,
    }),
    missingModule: step.missingModule ?? null,
  };
}

/**
 * The maps nobody has written that show no outcome yet: a run draws them,
 * from the document Curio starts them with (hook/useStarterSpec).
 */
export function undrawnMaps(nodes: Node[]): Set<string> {
  return new Set(nodes
    .filter(({ type, data }) => isAutarkNodeType(getFlowNodeCanonicalType({ type, data }))
      && nobodyHasWritten(data ?? {}) && !data?.output?.code)
    .map(({ id }) => id));
}

/**
 * The nodes a tab runs once the server's part has ended: every node only a
 * browser can run, every node that waited for one, and the nodes the run
 * forwarded above them. A forwarded node passes its data on in the canvas, a
 * Data Pool after a fetch of its own, so the walk includes it and runs a node
 * below it only once that data has arrived, as Run All does.
 *
 * A run of the whole dataflow also runs every other node it forwarded (each
 * chart, map and pool), as Run All plays every node: the run ends once they
 * have drawn, and a map that cannot draw says why.
 *
 * *played* is the node a play ran up to, or the nodes a run of several ran
 * (#845). When the run only forwarded one of them (a chart, say), the browser
 * still runs it, as its play button would. It runs too the maps of *undrawn*
 * above them, which the run forwarded and the canvas has yet to draw.
 */
export function browserWalk(
  steps: Map<string, TrackedStep>,
  edges: Edge[],
  played?: string | readonly string[] | null,
  undrawn: ReadonlySet<string> = new Set(),
): string[] {
  const targets = played == null ? [] : typeof played === "string" ? [played] : [...played];
  const walk = new Set<string>();
  for (const [nodeId, step] of steps) {
    if (step.status === "browser" || step.status === "waiting") walk.add(nodeId);
    else if (!targets.length && step.status === "forwarded") walk.add(nodeId);
  }
  for (const target of targets) {
    if (steps.get(target)?.status === "forwarded") walk.add(target);
  }
  const predecessors = new Map<string, string[]>();
  for (const edge of directedEdgesOf(edges)) {
    const list = predecessors.get(edge.target) ?? [];
    list.push(edge.source);
    predecessors.set(edge.target, list);
  }
  // The set grows as it is walked, up to the sources.
  const above = new Set(undrawn.size ? targets : []);
  for (const nodeId of above) {
    if (undrawn.has(nodeId) && steps.get(nodeId)?.status === "forwarded") walk.add(nodeId);
    for (const source of predecessors.get(nodeId) ?? []) above.add(source);
  }
  const queue = [...walk];
  while (queue.length) {
    const nodeId = queue.pop()!;
    for (const source of predecessors.get(nodeId) ?? []) {
      if (!walk.has(source) && steps.get(source)?.status === "forwarded") {
        walk.add(source);
        queue.push(source);
      }
    }
  }
  return [...walk];
}

/**
 * How a run ended once every step has finished, by the rule the engine writes
 * it (`run_engine.run_events`): stopped, else failed, else waiting for the
 * canvas, else succeeded.
 */
export function settledStatus(steps: Map<string, TrackedStep>): RunStatus {
  const statuses = new Set([...steps.values()].map((s) => s.status));
  if (statuses.has("cancelled")) return "cancelled";
  if (statuses.has("interrupted")) return "interrupted";
  if (statuses.has("error")) return "failed";
  if (statuses.has("waiting")) return "needs_canvas";
  return "succeeded";
}

/** Whether the browser's outcome for this step is the run's to record. */
export function reportsToRun(step: TrackedStep | undefined): boolean {
  return !!step && (step.role === "browser" || step.status === "waiting");
}

/**
 * Whether what *nodeId* hands on picks a dataset widget of a node of *willRun*,
 * straight from it or through the charts, pools and maps of *willRun* that hand
 * it on: a Data Pool's first tab does.
 */
function picksADataset(nodeId: string, willRun: ReadonlySet<string>, nodes: Node[], edges: Edge[]): boolean {
  const read = directedEdgesOf(edges).filter(({ target }) => willRun.has(target));
  // The set grows as it is walked, down to the nodes that make an output of their own.
  const handOn = new Set([nodeId]);
  for (const id of handOn) {
    for (const { target, targetHandle } of read.filter(({ source }) => source === id)) {
      const node = nodes.find((one) => one.id === target)!;
      if (isPassThroughNode(node)) handOn.add(target);
      else if (pickedSlotsOf(node.data?.widgets).includes(inputSlotOf(targetHandle))) return true;
    }
  }
  return false;
}

/**
 * The ancestor outputs a play of *target* reuses (one node, or the several of
 * an automatic run): those of the ancestors the in-browser walk would not run
 * again, as the canvas holds them. What a Data Pool or a view of several hands
 * on is the list of its inputs, as a play in the browser sends it
 * (utils/flowOutputRef `executionInputRef`), and a pool of one output that may
 * hold several tables hands on that one: the server gives the tabs to each node
 * of the run that goes by them (`step_input` in execution/run_engine.py). Once
 * the pool picks a dataset widget (`picksADataset`), every node gets the tabs
 * it shows, as when no stored output holds one of its inputs. Its tables with
 * no rows go beside those tabs (`noRows`), and the server puts them back for a
 * node that goes by the tabs, as a play in the browser does (`tabsAlone`).
 */
export function reuseFor(
  target: string | readonly string[],
  nodes: Node[],
  edges: Edge[],
  emittedForInput: Map<string, Emitted>,
  outputs: IOutput[],
): Record<string, unknown> {
  const { ancestorIds, willRun } = nodesToRunUpTo(target, nodes, edges, emittedForInput);
  const reuse: Record<string, unknown> = {};
  for (const nodeId of ancestorIds) {
    if (willRun.has(nodeId)) continue;
    const held = outputs.find((o) => o.nodeId === nodeId)?.output as any;
    const picks = picksADataset(nodeId, willRun, nodes, edges);
    const given = picks ? rowsAlone(held) : held?.tabsOf ?? (gathersInputs(held) ? executionInputRef(held) : rowsAlone(held));
    // The inputs, or the one output that holds every tab, bring the tables with no rows themselves.
    const output = held?.noRows && !held.tabsOf && (picks || !held.gathered) ? { ...given, noRows: held.noRows } : given;
    if (output && typeof output === "object" && (output.path || output.data)) reuse[nodeId] = output;
  }
  return reuse;
}
