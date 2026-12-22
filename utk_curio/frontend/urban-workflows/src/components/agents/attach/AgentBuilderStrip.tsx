import React, { useEffect, useState } from "react";
import clsx from "clsx";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faChevronDown, faChevronUp } from "@fortawesome/free-solid-svg-icons";
import {
  ROW_SOLVE_RUNNING_HINT,
  batchRunningOn,
  buildRunningOn,
  builtNodeIds,
  isBuiltNode,
  upstreamOfAny,
  type UpstreamGraph,
} from "../../../services/agents/planBuild";
import type { AgentAttachment, AgentRemedy, AgentSolveWave } from "../../../services/agents";
import { LlmConfigAction, remedyOf } from "../../llmConfigs/LlmConfigAction";
import { useFlowContext } from "../../../providers/FlowProvider";
import { nodeLabel } from "../../scenarios/scenarioLabels";
import { useRunTicker } from "./useRunTicker";
import styles from "./AgentBuilderStrip.module.css";
import { MissingSpecialistReview } from "./builderStrip/MissingSpecialistReview";
import { SolveRemedies } from "./builderStrip/SolveFeedback";
import { useMenuPopup } from "./chat/useMenuPopup";
import {
  AT_WORK_RUNS,
  AT_WORK_WORDS,
  builtCount,
  inPlanOrder,
  mainActionOf,
  passLineText,
  planLeftToBuild,
  planLineWords,
  plural,
  remediesByHost,
  waveWords,
  type PauseView,
} from "./builderStrip/builderStripDerived";

/** The line's menu of the plan's other actions, by what it holds. */
export const PLAN_ACTIONS = "More plan actions";

/** What the line's actions do, on their tooltips. */
export const SOLVE_HINT = "Builds every node: each runs in the sandbox, is fixed, and lands only once it ran";
export const RETRY_FAILED_HINT = "Solves the nodes that failed again: each runs in the sandbox, is fixed, and lands only once it ran";
export const RETRY_INTERRUPTED_HINT =
  "Solve was interrupted: the server stopped while it was running. Finished nodes kept their content; nothing was " +
  "replayed. Retry continues from what is still pending, in a new run linked to the interrupted one.";
export const STOP_SOLVE_HINT =
  "Ends the session after the current node finishes (a running fetch cannot be aborted). Everything already written " +
  "stays. Solve keeps running if you close this chat.";
export const STOP_BUILD_HINT =
  "Stops the build after its current step. Everything built stays. The build goes on if you close this chat.";
export const SHOW_SOURCES_HINT = "Goes to its sources in this chat. Your pick builds it, and the plan goes on.";
/** Show its sources' tooltip when this chat holds no card of the node's
 *  sources: the chat of its Dataset Finder, named *finder*, does. */
export const showSourcesInFinderHint = (finder: string): string =>
  `Opens the chat of its ${finder}, which holds its sources. Your pick builds it, and the plan goes on.`;
/** Open its Dataset Finder's tooltip, for a loader whose Finder, named
 *  *finder*, found no usable source: its chat holds no sources yet, and the
 *  search asked for there offers the card to pick from. */
export const searchInFinderHint = (finder: string): string =>
  `Opens the chat of its ${finder}, which found no usable source: ask it there for another search, then pick a ` +
  "source on its card. Your pick builds it, and the plan goes on.";
export const RESUME_HINT = "Goes on with the build, in plan order, from where it paused";
export const RUN_HINT = "Runs every node of the dataflow";

/** What the menu's two builds do, under their names. */
export const BUILD_PLAN_SAYS = "In plan order, each node's code lands as it passes; the first failure pauses.";
export const STEP_SAYS = "Builds the next node only.";

/** The ledger states of a node that waits for its source, by what it waits on. */
const WAIT_OF_STATE: Record<string, PauseView["kind"]> = {
  "awaiting-source": "pick",
  "awaiting-search": "search",
  "awaiting-download": "download",
  "awaiting-install": "install",
};

/** Whether a node that waits for the person (`dataset-selection`, as a
 *  running Solve or its remedy says it) waits for an ask for another search,
 *  its Finder having found no usable source, rather than for a pick. */
const waitsForASearch = (wait: { sourceWait?: string } | null | undefined): boolean => wait?.sourceWait === "search";

/** What can hold a plan, so that the server refuses a start over it: a build
 *  of it, a Solve of the whole plan, or a node of it solved on its own. */
type PlanHold = "build" | "solve" | "node";

/** Whether *error* is the server's refusal of a start (409), as the stream's
 *  client throws it: its words say what holds the plan. */
const isRefusal = (error: unknown): boolean => (error as { status?: unknown } | null)?.status === 409;

/** The running line: the dot, what runs and on which node, the time it has
 *  run, and how many of the plan's nodes are built. */
const PlanRunLine: React.FC<{
  label: string;
  subject: string | null;
  detail: string;
  startedAt: number;
  tooltip?: string;
  srLabel: string;
}> = ({ label, subject, detail, startedAt, tooltip, srLabel }) => {
  const { elapsedLabel } = useRunTicker(startedAt);
  return (
    <span className={styles.runLine} role="status" aria-live="polite" data-tooltip={tooltip}>
      <span className={styles.srOnly}>{srLabel}</span>
      <span className={styles.runDot} aria-hidden="true" />
      <span aria-hidden="true">
        <span className={styles.linePhase}>{label}</span>
        {subject ? ` ${subject}` : null}
        <span className={styles.lineMuted}>{` · ${elapsedLabel} · ${detail}`}</span>
      </span>
    </span>
  );
};

/**
 * The plan line of an agent that declares dataflow.orchestrate (dev/52 DR-5),
 * under the chat's Goal line. Everything derives from the server-owned
 * `builderSession` (DR-2).
 *
 * The line says where the plan stands in one count: Planned, Ready, and while
 * a batch or a build runs, the node at work, the time it has run and how many
 * nodes are built. A pause or a failure names its node. It holds one action:
 * Solve (or Retry), Stop while a batch or a build runs, Show its sources while
 * a node waits for the person's pick of its source (the pick goes on by
 * itself), Open its Dataset Finder while a loader, its Finder having found no
 * usable source, waits for the person's ask in that chat for another search
 * (the pick on the card it offers goes on the same way), each while every
 * node left waits on them, after a Solve the person stopped or that ran out
 * of time too, by the waits the server keeps, Resume when a build
 * paused on anything else, Run workflow once the plan is ready. Beside it, a menu holds Build & validate plan and Step while
 * a landed plan has nodes left to build and nothing runs. Each node's own
 * state, its Solve and Run, are on its row of the plan's card. What comes with
 * a fix stays in view under the line: a missing key's Add key, a missing
 * specialist's Add to project, an action's error with its Open API Settings.
 * Before any plan there is no line: the planning templates are in the empty
 * conversation.
 */
export const AgentBuilderStrip: React.FC<{
  attachment: AgentAttachment;
  onSolve: (nodeIds?: string[]) => Promise<unknown>;
  /** dev/63: the live batch's transient per-node statuses (nodeId → status,
   * including "solving"), over the persisted nodeRuns. */
  solveProgress?: Record<string, string>;
  /** dev/106: the live batch's per-node failure reasons (nodeId → text): the
   * line's tooltip, and each on its node's row of the plan's card. */
  solveErrors?: Record<string, string>;
  /** dev/116: the live batch's per-node remedies: an Add key per host. */
  solveRemedies?: Record<string, AgentRemedy>;
  /** dev/131: what the running session is blocked on, per node — the live
   * `solve_pass`/`solve_waiting` summary. A node whose `kind` is
   * "dataset-selection" is waiting for the USER. */
  solveWaiting?: Array<{
    nodeId: string;
    kind: string;
    reason?: string;
    attachmentId?: string | null;
    /** What a `dataset-selection` node's source waits for: `search` when
     *  its Finder found no usable source. */
    sourceWait?: string;
  }>;
  /** dev/131: how the last session ended — complete | stopped | budget | blocked. */
  solveEndedBy?: string | null;
  /** dev/131: the session's pass number while it runs. */
  solvePass?: number | null;
  /** dev/118: the live batch's current wave. */
  solveWave?: AgentSolveWave;
  /** dev/63: cancel the running solve — in-flight children finish; the rest
   * revert to pending. Omitted → no Stop control. */
  onCancelSolve?: () => Promise<void>;
  /** The dev/41 review actions of an install this agent needs (a missing
   * specialist, dev/106), surfaced under the line, where its Retry is.
   * Omitted → the transcript card is the only review surface. */
  onApplyProposal?: (proposalId: string) => Promise<unknown>;
  onDismissProposal?: (proposalId: string) => Promise<void>;
  /** dev/67-9: Build & validate over the landed plan: step or auto. */
  onSimulate?: (mode: "step" | "auto") => Promise<unknown>;
  onCancelSimulate?: () => Promise<void>;
  /** dev/67-9: the running build's narration: the line's tooltip. */
  simulationActivity?: string;
  /** The build the chat runs for this agent, step or auto, which outlives
   *  this line: drawn again (the chat opened again, or the rail back on this
   *  agent), the line still shows it and its Stop. A build another tab runs,
   *  which the listing names, holds the line the same way
   *  (`buildRunningOn`). */
  simulating?: "step" | "auto" | null;
  /** Brings the card of *nodeId*'s sources into view: in this chat, else in
   *  its Dataset Finder's. For a node that waits for another search
   *  (*wait* `search`), opens its Dataset Finder's chat, which holds no card
   *  of it yet. */
  onShowSources?: (nodeId: string, wait?: "pick" | "search") => void;
  /** Where Show its sources goes for *nodeId*, on its tooltip: this chat, or
   *  its Dataset Finder's. Omitted, this chat. With *wait* `search`, where
   *  Open its Dataset Finder goes. */
  sourcesHintOf?: (nodeId: string, wait?: "pick" | "search") => string;
  /** The name of *nodeId*'s Dataset Finder, which the line says to ask for
   *  another search. Omitted, "Dataset Finder". */
  finderNameOf?: (nodeId: string) => string | null | undefined;
  /** The viewer shows run details: the batch's pass and wave. */
  runDetails?: boolean;
  /** The dock's reading of the canvas (`upstreamWaitOf`'s), which says what
   *  each node reads from: after a stopped or timed out Solve, the line goes
   *  to the waits the server keeps only while they hold back every node left.
   *  Omitted, no node waits behind another. */
  upstream?: UpstreamGraph;
  /** Why the line's Solve, its builds and its Resume wait now: a node of the
   *  plan is being solved on its own (`planSolveHoldFor`). Omitted or null,
   *  a row's Solve the listing names (`validating`) still holds the builds
   *  and Resume. */
  solveHold?: string | null;
}> = ({
  attachment,
  onSolve,
  solveProgress,
  solveErrors,
  solveRemedies,
  solveWaiting,
  solveEndedBy,
  solvePass,
  solveWave,
  onCancelSolve,
  onApplyProposal,
  onDismissProposal,
  onSimulate,
  onCancelSimulate,
  simulationActivity,
  simulating = null,
  onShowSources,
  sourcesHintOf,
  finderNameOf,
  runDetails = false,
  upstream,
  solveHold = null,
}) => {
  const { playAllNodes, isRunActive: browserRunActive, serverRunActive, nodes } = useFlowContext();
  const isRunActive = browserRunActive || serverRunActive;
  // Each plan node by the name its header shows, its title, else its
  // template's label; its short id only when it is not on the canvas.
  const flowNodes: Array<{ id: string; data?: unknown }> = Array.isArray(nodes) ? nodes : [];
  const nodeNameOf = (nodeId: string): string =>
    nodeLabel(flowNodes.find((node) => node.id === nodeId), nodeId);
  const [solving, setSolving] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [simBusy, setSimBusy] = useState<"step" | "auto" | null>(null);
  // A build this line started, one the chat still runs for this agent, or one
  // the server says runs (another tab's among them).
  const building = simBusy ?? buildRunningOn(attachment, simulating);
  // A node of the plan is solved on its own, by its row's Solve (the one a
  // pick goes on with among them) or by Solve this node, as the chat says
  // (`solveHold`): no build or Step starts over it, and the server refuses
  // one then. Why, for the line's Resume.
  const nodeWorkHold = solveHold ?? (attachment.validating ? ROW_SOLVE_RUNNING_HINT : null);
  // Its Stop was asked for: the build stops after its current step.
  const [buildStopping, setBuildStopping] = useState(false);
  // This line's build was stopped: the line says so until a build runs again.
  const [buildStopped, setBuildStopped] = useState(false);
  useEffect(() => {
    if (!building) setBuildStopping(false);
    else setBuildStopped(false);
  }, [building]);
  const [error, setError] = useState<string | null>(null);
  // The refusal's remedy, when it has one (no LLM configuration answers a
  // delegate this run relies on).
  const [errorRemedy, setErrorRemedy] = useState<AgentRemedy | null>(null);
  // The holds on the plan seen since the server refused this line's Solve or
  // build (409), which keep the refusal's words; null for any other error.
  const [refusedOver, setRefusedOver] = useState<PlanHold[] | null>(null);
  // When the line first saw what runs now.
  const [runStartedAt, setRunStartedAt] = useState<number | null>(null);

  const session = attachment.builderSession ?? { phase: "idle" as const };
  const phase = session.phase ?? "idle";
  const nodeRuns = session.nodeRuns ?? {};
  const nodeStates = session.nodeStates ?? {};
  const liveJob = attachment.liveJob?.status === "running" ? attachment.liveJob : null;
  const solveRunning = solving || phase === "solving" || liveJob?.kind === "solve-batch";

  // What holds the plan now, as the session tells this tab, never this
  // line's own start while it is asked for: a build of it, a Solve of the
  // whole plan, or a node of it solved on its own.
  const holdsNow = (["build", "solve", "node"] as const)
    .filter((hold) =>
      hold === "build"
        ? buildRunningOn(attachment, simulating) !== null
        : hold === "solve"
          ? batchRunningOn(attachment)
          : nodeWorkHold !== null,
    )
    .join(" ");
  // A refusal's words last as long as the hold that refused it, whether this
  // tab heard of that hold before the refusal came or after: the first hold
  // seen since, holds on a plan excluding each other. Once none of those
  // holds the plan, the build or the Solve having ended, the words go.
  useEffect(() => {
    if (refusedOver === null) return;
    const now = holdsNow ? (holdsNow.split(" ") as PlanHold[]) : [];
    if (refusedOver.length === 0) {
      if (now.length > 0) setRefusedOver(now);
    } else if (!refusedOver.some((hold) => now.includes(hold))) {
      setRefusedOver(null);
      setError(null);
      setErrorRemedy(null);
    }
  }, [refusedOver, holdsNow]);

  // The plan's nodes, in its order, each with its ref; then nodes the batch
  // runs that the plan does not list, an earlier plan's.
  const plan = attachment.planProposal ?? null;
  const refs = plan?.tool === "dataflow.plan.write" ? plan.appliedRefs ?? [] : [];
  const refOf: Record<string, string> = {};
  for (const ref of refs) {
    const id = plan?.nodeIds?.[ref] ?? session.nodeIds?.[ref];
    if (id) refOf[id] = ref;
  }
  const runs: Record<string, string> = { ...nodeRuns, ...(solveProgress ?? {}) };
  const canvasIds = flowNodes.map((node) => node.id);
  const ids = inPlanOrder(
    [...new Set([...Object.keys(refOf), ...Object.keys(runs)])].map((id) => [id, null] as [string, null]),
    plan,
    canvasIds,
  ).map(([id]) => id);
  const stateOf = (id: string) => (refOf[id] ? nodeStates[refOf[id]] : undefined);
  const isBuilt = (id: string) => isBuiltNode(stateOf(id), runs[id]);
  const built = ids.filter(isBuilt).length;
  const left = ids.length - built;
  const failed = ids.filter((id) => !isBuilt(id) && (runs[id] === "failed" || stateOf(id) === "failed"));
  const pending = ids.filter((id) => runs[id] === "pending");

  // A node the plan's ledger built waits for no source, whatever the last
  // whole-plan Solve said of it, in its list or its remedies (`builtNodeIds`).
  const builtIds = builtNodeIds(nodeStates, { ...(session.nodeIds ?? {}), ...(plan?.nodeIds ?? {}) }, runs);
  // The nodes that wait for the person's pick of their source: those the
  // running Solve says, those the listing says this agent waits on, and the
  // plan's nodes its ledger keeps waiting for a pick.
  const waitsForPick = new Set(
    [
      ...(solveWaiting ?? []).filter((w) => w.kind === "dataset-selection" && !waitsForASearch(w)).map((w) => w.nodeId),
      ...Object.entries(solveRemedies ?? {})
        .filter(([, remedy]) => remedy?.kind === "dataset-selection" && !waitsForASearch(remedy))
        .map(([id]) => id),
      ...(attachment.waitsForYou ?? []),
      ...ids.filter((id) => stateOf(id) === "awaiting-source"),
    ].filter((id) => !builtIds.has(id)),
  );
  const pickIds = ids.filter((id) => waitsForPick.has(id)).concat([...waitsForPick].filter((id) => !ids.includes(id)));
  // The loaders whose Dataset Finder found no usable source, which wait for
  // the person's ask in its chat for another search, the same way: no card
  // of their sources is anywhere yet, and the listing names them for this
  // agent (`waitsForSearch`). A pick known for one is its wait.
  const waitsForSearch = new Set(
    [
      ...(solveWaiting ?? []).filter((w) => w.kind === "dataset-selection" && waitsForASearch(w)).map((w) => w.nodeId),
      ...Object.entries(solveRemedies ?? {})
        .filter(([, remedy]) => remedy?.kind === "dataset-selection" && waitsForASearch(remedy))
        .map(([id]) => id),
      ...(attachment.waitsForSearch ?? []),
      ...ids.filter((id) => stateOf(id) === "awaiting-search"),
    ].filter((id) => !waitsForPick.has(id) && !builtIds.has(id)),
  );
  const searchIds = ids.filter((id) => waitsForSearch.has(id)).concat([...waitsForSearch].filter((id) => !ids.includes(id)));
  // Each node the person's action waits for, a pick's or a search's.
  const waitIds = [...pickIds, ...searchIds];
  // The name of the Finder the line says to ask for another search: the
  // loader's own, one name for several that share it.
  const finderNames = [...new Set(searchIds.map((id) => finderNameOf?.(id) || "Dataset Finder"))];
  const finderName = finderNames.length === 1 ? finderNames[0] : "Dataset Finder";

  // The plan that landed, while any of its nodes is left to build, counted as
  // the line counts them: Build & validate and Step work on it.
  const landedPlan = planLeftToBuild(plan, session, runs) ? plan : null;
  // A build's pause on a node whose check failed is about that node alone:
  // once something built it (a record saved before the server ended such a
  // pause holds it still), the plan is paused on nothing.
  const pausedOnABuiltNode = (() => {
    const held = session.pauseReason;
    if (held?.kind !== "validation-failed" || !held.ref) return false;
    const id = plan?.nodeIds?.[held.ref] ?? session.nodeIds?.[held.ref];
    return isBuiltNode(nodeStates[held.ref], id ? runs[id] : undefined);
  })();
  const pauseReason = !building && !pausedOnABuiltNode ? session.pauseReason ?? null : null;
  // Why the build paused, as the line names it; a wait for a pick or a search
  // is the line's own (`pickIds`, `searchIds`).
  const pause: PauseView | null = (() => {
    if (!pauseReason) return null;
    const idOf = (n: { ref?: string; nodeId?: string | null }) => n.nodeId ?? (n.ref ? plan?.nodeIds?.[n.ref] : undefined);
    const entries = pauseReason.nodes ?? [];
    const pausedIds = [
      ...entries.filter((n) => pauseReason.kind !== "awaiting-source" || !n.added).map(idOf),
      pauseReason.ref ? plan?.nodeIds?.[pauseReason.ref] ?? session.nodeIds?.[pauseReason.ref] : undefined,
    ].filter((id): id is string => Boolean(id));
    if (pauseReason.kind === "validation-failed") {
      return { kind: "failed", names: pausedIds.map(nodeNameOf) };
    }
    if (pauseReason.kind === "awaiting-source") {
      // A loader whose source was added while nothing ran: the pause stands
      // for it, and its Resume builds it (`added`).
      const added = entries
        .filter((n) => n.added)
        .map(idOf)
        .filter((id): id is string => Boolean(id))
        .map(nodeNameOf);
      if (pausedIds.length === 0) return { kind: "added", names: added };
      // An endpoint's add, by its entry: the ledger's state speaks of a
      // download, and an endpoint downloads nothing.
      const endpoints = new Set(entries.filter((n) => n.endpoint).map(idOf));
      const waits = pausedIds.map((id) => {
        const wait = WAIT_OF_STATE[stateOf(id) ?? ""] ?? "pick";
        return wait === "download" && endpoints.has(id) ? "add" : wait;
      });
      const kind = waits.includes("download")
        ? "download"
        : waits.includes("add")
          ? "add"
          : waits.includes("install")
            ? "install"
            : waits.includes("pick")
              ? "pick"
              : "search";
      return { kind, names: pausedIds.filter((_, i) => waits[i] === kind).map(nodeNameOf), added };
    }
    return { kind: "other", names: [], message: pauseReason.message };
  })();

  const running = solveRunning || building !== null;
  // A plan whose every node is built is ready, whatever built them: a batch,
  // a build or the rows' own Solves.
  const shownPhase = phase === "applied" && ids.length > 0 && left === 0 ? "ready" : phase;
  // The plan waits on the person when every node left to build waits for its
  // pick or for another search, or for a node upstream of it that does, as a
  // build that paused on them says by pausing: then the line's action goes to
  // the card, or to the Finder's chat to ask for the search; else Solve goes
  // on with the others.
  const waitsUpstream = new Set((solveWaiting ?? []).filter((w) => w.kind === "upstream").map((w) => w.nodeId));
  const pickBlocksAll =
    waitIds.length > 0 &&
    (pauseReason?.kind === "awaiting-source" ||
      ids
        .filter((id) => !isBuilt(id))
        .every((id) => waitsForPick.has(id) || waitsForSearch.has(id) || waitsUpstream.has(id)));
  // After a Solve the person stopped, or one that ran out of time, its list of
  // what waits is gone with it, and the line still goes to what waits on the
  // person, as the server keeps it, while those waits hold back every node
  // left to build, as `pickBlocksAll` means: each node left is such a wait,
  // or reads from one, directly or not, on the canvas the dock reads
  // (`upstream`). A loader whose pick waits (its ledger's `awaiting-source`,
  // or this chat's card of its candidates, `waitsForYou`) keeps Show its
  // sources; one that waits for another search (its ledger's
  // `awaiting-search`, or the listing's `waitsForSearch`) Open its Dataset
  // Finder. A node no wait holds back keeps the line's Solve, or its Retry.
  const endedOnTheServersWaits = solveEndedBy === "stopped" || solveEndedBy === "budget";
  const serverPicks = new Set(
    [...(attachment.waitsForYou ?? []), ...ids.filter((id) => stateOf(id) === "awaiting-source")].filter(
      (id) => !builtIds.has(id),
    ),
  );
  const serverSearches = new Set(
    [...(attachment.waitsForSearch ?? []), ...ids.filter((id) => stateOf(id) === "awaiting-search")].filter(
      (id) => !builtIds.has(id) && !serverPicks.has(id),
    ),
  );
  const serverWaits = new Set([...serverPicks, ...serverSearches]);
  const serverWaitsBlockAll =
    serverWaits.size > 0 &&
    ids
      .filter((id) => !isBuilt(id))
      .every((id) => serverWaits.has(id) || (upstream !== undefined && upstreamOfAny(id, upstream, serverWaits)));
  const words = planLineWords({
    phase: shownPhase,
    waitingForPick: running ? [] : pickIds.map(nodeNameOf),
    waitingForSearch: running ? [] : searchIds.map(nodeNameOf),
    finder: finderName,
    pickBlocksAll,
    pause: pause && pause.kind !== "pick" && pause.kind !== "search" ? pause : null,
    added: running ? [] : pause?.kind === "added" ? pause.names : pause?.added ?? [],
    failed: running ? [] : failed.map(nodeNameOf),
    ended: !solveRunning && solveEndedBy && solveEndedBy !== "complete" ? solveEndedBy : null,
    buildStopped,
    nodes: ids.length,
    left,
  });
  const main = mainActionOf({
    solveRunning,
    canStopSolve: Boolean(onCancelSolve),
    building: building !== null,
    canStopBuild: Boolean(onCancelSimulate),
    waitsForPick:
      pickIds.length > 0 && (pickBlocksAll || (endedOnTheServersWaits && serverPicks.size > 0 && serverWaitsBlockAll)),
    waitsForSearch:
      pickIds.length === 0 &&
      searchIds.length > 0 &&
      (pickBlocksAll || (endedOnTheServersWaits && serverSearches.size > 0 && serverWaitsBlockAll)),
    paused: Boolean(pauseReason && landedPlan && onSimulate),
    phase: shownPhase,
  });

  // The running line's clock: from when the server says the run began
  // (`simulatingSince` for a build, `solvingSince` for a batch, in epoch
  // seconds), so a chat opened again goes on counting; never from later than
  // this line first saw the run, so a browser clock behind the server's counts
  // from that sight, never below it. A run of another kind starts it again.
  const runKind = solveRunning ? "solve" : building ? "build" : null;
  useEffect(() => {
    setRunStartedAt(runKind ? Date.now() : null);
  }, [runKind]);
  const serverSince = runKind === "build" ? session.simulatingSince : runKind === "solve" ? session.solvingSince : undefined;
  const clockFrom =
    runStartedAt !== null && typeof serverSince === "number" && serverSince > 0
      ? Math.min(serverSince * 1000, runStartedAt)
      : runStartedAt;
  // A batch's Stop reads Stopping… until that batch ends, however it ends.
  useEffect(() => {
    if (!solveRunning) setCancelling(false);
  }, [solveRunning]);

  const solve = async (nodeIds?: string[]) => {
    setSolving(true);
    setError(null);
    setErrorRemedy(null);
    setRefusedOver(null);
    try {
      await onSolve(nodeIds);
    } catch (e) {
      setErrorRemedy(remedyOf(e));
      setError(e instanceof Error ? e.message : "Solve failed");
      setRefusedOver(isRefusal(e) ? [] : null);
    } finally {
      setSolving(false);
      setCancelling(false);
    }
  };

  const cancel = async () => {
    if (!onCancelSolve || cancelling) return;
    setCancelling(true);
    try {
      await onCancelSolve();
    } catch {
      setCancelling(false);
    }
  };

  const simulate = async (mode: "step" | "auto") => {
    if (!onSimulate || building || nodeWorkHold !== null) return;
    setSimBusy(mode);
    setError(null);
    setErrorRemedy(null);
    setRefusedOver(null);
    try {
      const done = (await onSimulate(mode)) as { status?: string } | undefined;
      if (done?.status === "cancelled") setBuildStopped(true);
    } catch (e) {
      setErrorRemedy(remedyOf(e));
      setError(e instanceof Error ? e.message : "The simulation failed");
      setRefusedOver(isRefusal(e) ? [] : null);
    } finally {
      setSimBusy(null);
    }
  };

  // The build's Stop, the line's action while it runs: it stops after its
  // current step, and what it built stays.
  const stopBuild = async () => {
    if (!onCancelSimulate || buildStopping) return;
    setBuildStopping(true);
    try {
      await onCancelSimulate();
    } catch {
      setBuildStopping(false);
    }
  };

  const review = async (fn: ((proposalId: string) => Promise<unknown>) | undefined, proposalId: string) => {
    if (!fn || !proposalId || reviewBusy) return;
    setReviewBusy(true);
    setError(null);
    setErrorRemedy(null);
    setRefusedOver(null);
    try {
      await fn(proposalId);
    } catch (e) {
      setErrorRemedy(remedyOf(e));
      setError(e instanceof Error ? e.message : "The review action failed");
    } finally {
      setReviewBusy(false);
    }
  };

  // dev/106: the missing-specialist review, from the mirror.
  const installReview =
    attachment.activeProposal &&
    attachment.activeProposal.tool === "project.install" &&
    attachment.activeProposal.status === "pending"
      ? attachment.activeProposal
      : null;
  const keyRemedies = remediesByHost(solveRemedies);
  // Before any plan there is nothing to solve, build or run, and nothing the
  // line could say: the templates are in the empty conversation.
  const shown =
    phase !== "idle" ||
    ids.length > 0 ||
    landedPlan !== null ||
    installReview !== null ||
    running ||
    Boolean(error) ||
    keyRemedies.length > 0;

  // The line's menu: the builds that can run now, never while one runs. A
  // menu the line stops drawing closes, layer and all (`useMenuPopup`).
  const menuItems: Array<{ mode: "auto" | "step"; name: string; says: string }> =
    landedPlan && onSimulate && !running && nodeWorkHold === null
      ? [
          ...(main === "resume" ? [] : [{ mode: "auto" as const, name: "Build & validate plan", says: BUILD_PLAN_SAYS }]),
          { mode: "step" as const, name: "Step", says: STEP_SAYS },
        ]
      : [];
  const menu = useMenuPopup(shown && menuItems.length > 0);
  if (!shown) return null;

  // What runs, on which node, for the running line.
  const atWork = solveRunning
    ? ids.filter((id) => AT_WORK_RUNS.has(runs[id] ?? ""))
    : building && session.currentRef
      ? [plan?.nodeIds?.[session.currentRef] ?? session.nodeIds?.[session.currentRef]].filter((id): id is string => Boolean(id))
      : [];
  const atWorkSubject = atWork.length === 1 ? nodeNameOf(atWork[0]) : atWork.length > 1 ? plural(atWork.length, "node") : null;
  const atWorkTooltip =
    atWork.length === 1
      ? building
        ? simulationActivity
          ? `${nodeNameOf(atWork[0])}: ${simulationActivity}`
          : undefined
        : AT_WORK_WORDS[runs[atWork[0]] ?? ""]
          ? `${nodeNameOf(atWork[0])}: ${AT_WORK_WORDS[runs[atWork[0]] ?? ""]}`
          : undefined
      : building
        ? simulationActivity
        : undefined;
  const pickWords =
    solveRunning && waitIds.length > 0
      ? ` · ${waitIds.length === 1 ? `${nodeNameOf(waitIds[0])} needs a source` : `${plural(waitIds.length, "node")} need a source`}`
      : "";
  // The line's tooltip: why a build paused, in the server's words, else why
  // its nodes failed, and the last Solve's own reason while nodes are left:
  // the live batch's words over those the plan's ledger keeps of the last
  // Solve (`nodeReasons`, `batchReason`), which a reload and every tab read.
  // Each node's is on its row of the card too.
  const keptReasons = session.nodeReasons ?? {};
  const reasons = pauseReason
    ? [pauseReason.message]
    : Array.from(
        new Set(
          [...failed.map((id) => solveErrors?.[id] ?? keptReasons[id]), left > 0 ? session.batchReason : undefined].filter(
            (r): r is string => Boolean(r),
          ),
        ),
      );

  // Where Show its sources goes for a node: this chat, or its Finder's.
  const sourcesHint = (nodeId: string) => sourcesHintOf?.(nodeId) ?? SHOW_SOURCES_HINT;
  // Where Open its Dataset Finder goes for a node that waits for another
  // search: its Finder's chat, which holds none of its sources yet.
  const searchHint = (nodeId: string) =>
    sourcesHintOf?.(nodeId, "search") ?? searchInFinderHint(finderNameOf?.(nodeId) || "Dataset Finder");

  const solveLabel =
    phase === "interrupted"
      ? `Retry ${left} interrupted`
      : failed.length && !pending.length
        ? `Retry ${failed.length} failed`
        : "Solve";
  const solveHint =
    phase === "interrupted" ? RETRY_INTERRUPTED_HINT : failed.length && !pending.length ? RETRY_FAILED_HINT : SOLVE_HINT;

  return (
    <div className={styles.plan} role="group" aria-label={attachment.name}>
      <div className={styles.line}>
        {running && clockFrom !== null ? (
          <span className={styles.lineWords}>
            <PlanRunLine
              label={building === "step" ? "Stepping" : building ? "Building" : "Solving"}
              subject={atWorkSubject}
              detail={builtCount(built, ids.length) + pickWords}
              startedAt={clockFrom}
              tooltip={atWorkTooltip}
              srLabel={building ? "Build running" : "Solve batch running"}
            />
          </span>
        ) : (
          // A polite live region: what comes into it, a failure or a pause, is
          // announced.
          <span
            className={styles.lineWords}
            aria-live="polite"
            data-curio-plan-words=""
            data-tooltip={reasons.length ? reasons.join("\n") : undefined}
          >
            <span className={styles.linePhase}>{words.phase}</span>
            {words.muted ? <span className={styles.lineMuted}>{` · ${words.muted}`}</span> : null}
            {words.subject || words.predicate ? <span className={styles.lineMuted}>{" · "}</span> : null}
            {/* A name too long for the line wraps between its words: the line
                shows it whole, so no tooltip says it again. */}
            {words.subject ? <span>{words.subject}</span> : null}
            {words.predicate ? (
              <span className={words.tone === "fail" ? styles.lineFail : words.tone === "warn" ? styles.lineWarn : undefined}>
                {words.subject ? ` ${words.predicate}` : words.predicate}
              </span>
            ) : null}
            {words.waits ? (
              <>
                <span className={styles.lineMuted}>{" · "}</span>
                <span className={styles.lineWarn}>{words.waits}</span>
              </>
            ) : null}
            {words.search ? (
              <>
                <span className={styles.lineMuted}>{" · "}</span>
                <span className={styles.lineWarn}>{words.search}</span>
              </>
            ) : null}
            {words.also ? (
              <>
                <span className={styles.lineMuted}>{" · "}</span>
                <span>{words.also}</span>
              </>
            ) : null}
          </span>
        )}
        {main === "solve" ? (
          <button
            type="button"
            className={styles.solve}
            // A node of the plan solved on its own holds it, saying why: the
            // batch would solve the node beside it.
            disabled={solveRunning || solveHold !== null}
            data-tooltip={solveHold ?? solveHint}
            onClick={() => void solve(failed.length && !pending.length ? failed : undefined)}
          >
            {solveRunning ? "Solving…" : solveLabel}
          </button>
        ) : null}
        {main === "stop-solve" ? (
          <button
            type="button"
            className={styles.run}
            disabled={cancelling}
            data-tooltip={STOP_SOLVE_HINT}
            onClick={() => void cancel()}
          >
            {cancelling ? "Stopping…" : "Stop"}
          </button>
        ) : null}
        {main === "stop-build" ? (
          <button
            type="button"
            className={styles.run}
            disabled={buildStopping}
            data-tooltip={STOP_BUILD_HINT}
            onClick={() => void stopBuild()}
          >
            {buildStopping ? "Stopping…" : "Stop"}
          </button>
        ) : null}
        {main === "show-sources" ? (
          <button
            type="button"
            className={styles.solve}
            // Where it goes: this chat, or the node's Dataset Finder's. With
            // several nodes waiting it goes to the first, which it names;
            // each node's row on the plan card goes to its own.
            data-tooltip={
              pickIds.length > 1
                ? `${nodeNameOf(pickIds[0])}: ${sourcesHint(pickIds[0])}`
                : sourcesHint(pickIds[0])
            }
            disabled={!onShowSources}
            onClick={() => onShowSources?.(pickIds[0])}
          >
            Show its sources
          </button>
        ) : null}
        {main === "open-finder" ? (
          <button
            type="button"
            className={styles.solve}
            // Its Finder's chat, where the search is asked for. With several
            // nodes waiting it goes to the first, which it names; each node's
            // row on the plan card goes to its own.
            data-tooltip={
              searchIds.length > 1 ? `${nodeNameOf(searchIds[0])}: ${searchHint(searchIds[0])}` : searchHint(searchIds[0])
            }
            disabled={!onShowSources}
            onClick={() => onShowSources?.(searchIds[0], "search")}
          >
            {`Open its ${finderNameOf?.(searchIds[0]) || "Dataset Finder"}`}
          </button>
        ) : null}
        {main === "resume" ? (
          <button
            type="button"
            className={styles.solve}
            disabled={nodeWorkHold !== null}
            data-tooltip={nodeWorkHold ?? RESUME_HINT}
            onClick={() => void simulate("auto")}
          >
            Resume
          </button>
        ) : null}
        {main === "run" ? (
          <button
            type="button"
            className={styles.solve}
            disabled={isRunActive}
            data-tooltip={isRunActive ? "A run is already in progress" : RUN_HINT}
            onClick={() => playAllNodes()}
          >
            Run workflow
          </button>
        ) : null}
        {menuItems.length > 0 ? (
          <span className={styles.menuWrap}>
            <button
              ref={(el) => {
                menu.anchorRef.current = el;
              }}
              type="button"
              className={clsx(styles.moreToggle, menu.open !== null && styles.moreToggleOpen)}
              aria-label={PLAN_ACTIONS}
              aria-haspopup="menu"
              aria-expanded={menu.open !== null}
              data-tooltip={PLAN_ACTIONS}
              onClick={() => menu.toggle(true)}
            >
              <FontAwesomeIcon icon={menu.open !== null ? faChevronUp : faChevronDown} />
            </button>
            {menu.open !== null ? (
              <div
                ref={menu.menuRef}
                className={styles.menu}
                role="menu"
                aria-label={PLAN_ACTIONS}
                onKeyDown={menu.onMenuKeyDown}
              >
                {menuItems.map((item) => (
                  <button
                    key={item.mode}
                    type="button"
                    role="menuitem"
                    className={styles.menuItem}
                    onClick={() => {
                      menu.close();
                      void simulate(item.mode);
                    }}
                  >
                    {item.name}
                    <span className={styles.menuItemSays}>{item.says}</span>
                  </button>
                ))}
              </div>
            ) : null}
          </span>
        ) : null}
      </div>
      {/* What comes with a fix stays in view. */}
      <SolveRemedies remedies={keyRemedies} />
      {installReview && (onApplyProposal || onDismissProposal) ? (
        <MissingSpecialistReview
          review={installReview}
          reviewBusy={reviewBusy}
          solving={solving}
          onApply={onApplyProposal ? () => void review(onApplyProposal, installReview.proposalId) : undefined}
          onDismiss={onDismissProposal ? () => void review(onDismissProposal, installReview.proposalId) : undefined}
        />
      ) : null}
      {error ? (
        <div className={styles.error}>
          {error} <LlmConfigAction remedy={errorRemedy} />
        </div>
      ) : null}
      {runDetails && solveRunning && ((solvePass ?? 0) > 0 || waveWords(solveWave)) ? (
        <div className={styles.hint} data-curio-run-details="">
          {[
            (solvePass ?? 0) > 0 ? passLineText(solvePass as number, left, waitIds.length) : null,
            waveWords(solveWave),
          ]
            .filter(Boolean)
            .join(" · ")}
        </div>
      ) : null}
    </div>
  );
};
