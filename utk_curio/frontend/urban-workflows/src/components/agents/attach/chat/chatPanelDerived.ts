/**
 * Pure derivations the chat panel renders from (memo dev/142, F4 — split out
 * of `AgentChatPanel.tsx`): the turns a chat draws, the per-turn status meta,
 * the failed tool calls a reply keeps lines for and how they read, whether a
 * canvas agent's reply changed nothing, the plan-row state a landed plan's
 * card gets from the attachment, the header's target label, and the newest
 * turn's suggested prompts.
 */
import {
  declaresCapability,
  NODE_BUILD_CAPABILITY,
  ORCHESTRATE_CAPABILITY,
  runningDisplay,
  turnStatusDisplay,
  type AgentAttachment,
  type AgentChangePart,
  type AgentContentPart,
  type AgentDelegationPart,
  type AgentPackageToolPart,
  type AgentSessionTurn,
  type AgentToolCall,
  type AgentSuggestedPromptsPart,
  type AgentRunStatus,
  type RunStatusDisplay,
} from "../../../../services/agents";
import { batchRunningOn, isBuiltNode, type UpstreamGraph } from "../../../../services/agents/planBuild";
import type { PlanNodeReviewState } from "../../content/AgentReviewCard";

/** Whether the chat draws *turn*: a turn the runtime keeps for the agents
 * alone (`forAgents`), such as a pick's Source recorded turn, whose words the
 * card says, is read by the agents and never drawn. */
export function shownInChat(turn: AgentSessionTurn): boolean {
  return turn.forAgents !== true;
}

/** The JSON a block of a reply holds, or undefined when it holds none. */
function parsed(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/** Whether *payload* is a candidates block, as the runtime recognizes one
 * (`delegates._extract_candidates_reply`): a JSON object whose
 * `datasetCandidates.lanes` is an object. */
function isCandidates(payload: unknown): boolean {
  const lanes =
    payload && typeof payload === "object" ? (payload as { datasetCandidates?: { lanes?: unknown } }).datasetCandidates?.lanes : undefined;
  return Boolean(lanes && typeof lanes === "object" && !Array.isArray(lanes));
}

/** Whether *payload* is a tool call a model wrote as text, in a shape the
 * runtime reads one (`content.calls_in_curio_blocks`): a `toolRequest` or a
 * `delegateRequest`, or the bare `{tool, params}`. */
function isToolCall(payload: unknown): boolean {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return false;
  const call = payload as { toolRequest?: unknown; delegateRequest?: unknown; tool?: unknown; params?: unknown };
  const isObject = (value: unknown) => Boolean(value) && typeof value === "object" && !Array.isArray(value);
  return (
    "toolRequest" in call ||
    "delegateRequest" in call ||
    (typeof call.tool === "string" && isObject(call.params))
  );
}

/** A fenced block of any language tag, as the runtime reads one: its tag,
 * with whatever else its line says, then its body. */
const FENCED = /```([^`\n]*)\n([\s\S]*?)\n?```/g;

/** Curio's own fence, which the protocol writes a request in. */
const CURIO_FENCE = "curio.v1";

/** The start of a candidates object, where a line begins. */
const OPENS_CANDIDATES = /^[ \t]*(?=\{\s*"datasetCandidates"\s*:)/m;

/** Whether *text* is the candidates a Finder printed, as the runtime reads
 * them (`content.candidates_blocks`): a whole object, or the start of one,
 * which misses brackets at its end, or which the chat's cut ended in: it
 * keeps a delegated reply's first 2,000 characters
 * (`delegates._run_delegate_traced`). */
function printsCandidates(text: string): boolean {
  return isCandidates(parsed(text)) || OPENS_CANDIDATES.exec(text)?.index === 0;
}

/** Where the object *text* begins with ends: after the last bracket it parses
 * with, else at the end of *text*, which cut it. */
function endOfObject(text: string): number {
  for (let at = text.lastIndexOf("}"); at > 0; at = text.lastIndexOf("}", at - 1)) {
    if (parsed(text.slice(0, at + 1)) !== undefined) return at + 1;
  }
  return text.length;
}

/** Whether the body of a block in Curio's own fence is a call: one that
 * parses as a call, or broken JSON naming a request, as the server counts
 * one (`content.calls_in_curio_blocks`). */
function isCallBlock(body: string): boolean {
  const payload = parsed(body);
  return payload === undefined ? /"(?:toolRequest|delegateRequest)"/.test(body) : isToolCall(payload);
}

/** How a reply's words are drawn: whether a card shows the candidates it
 * printed (`candidatesShownFor`), and whether the server marked calls in it
 * that did not run (`callsNotRunIn`). */
export interface ReplyShown {
  candidatesShown?: boolean;
  callsNotRun?: boolean;
}

/**
 * A reply's words as the chat draws them (board F4). The candidates a
 * Dataset Finder printed, bare or fenced, whole or cut, are left out only
 * where a card shows them (*candidatesShown*, board S08); with no card, they
 * are the reply's whole answer, and are drawn. A call the model wrote as
 * text in Curio's own fence is left out only where the server marked the
 * reply as holding calls that did not run (*callsNotRun*): a call quoted in
 * any other fence is the reply's own words, such as an example of a call,
 * and is drawn as written. The agents read the reply whole. Any other text
 * is drawn as it is.
 */
export function shownReplyText(text: string, shown: ReplyShown = {}): string {
  const { candidatesShown = false, callsNotRun = false } = shown;
  if (candidatesShown && isCandidates(parsed(text))) return "";
  let removed = false;
  let kept = text.replace(FENCED, (block: string, tag: string, body: string) => {
    const inner = body.trim();
    const candidates = candidatesShown && printsCandidates(inner);
    const call = callsNotRun && tag.trim() === CURIO_FENCE && isCallBlock(inner);
    if (!candidates && !call) return block;
    removed = true;
    return "";
  });
  // A fence left open, by the cut or by the model, around the candidates or a
  // marked call: the reply's last fence, when it holds an odd number of them.
  const at = kept.lastIndexOf("```");
  if (at >= 0 && (kept.match(/```/g) ?? []).length % 2 === 1) {
    const head = /^```([^`\n]*)\n/.exec(kept.slice(at));
    const rest = head ? kept.slice(at + head[0].length).trim() : "";
    const openCandidates = candidatesShown && printsCandidates(rest);
    const openCall = callsNotRun && head?.[1].trim() === CURIO_FENCE && /"(?:toolRequest|delegateRequest)"/.test(rest);
    if (head && (openCandidates || openCall)) {
      kept = kept.slice(0, at) + (openCandidates ? rest.slice(endOfObject(rest)) : "");
      removed = true;
    }
  }
  // Candidates in no fence, beside the reply's words or alone: each list of
  // them, since one card holds the rows of all.
  for (let bare = candidatesShown && OPENS_CANDIDATES.exec(kept); bare; bare = OPENS_CANDIDATES.exec(kept)) {
    const rest = kept.slice(bare.index + bare[0].length);
    kept = kept.slice(0, bare.index) + rest.slice(endOfObject(rest));
    removed = true;
  }
  return removed ? kept.trim() : text;
}

/** "a tool call", or "2 tool calls": as many as the server marked. */
function toolCalls(count: number): string {
  return count === 1 ? "a tool call" : `${count} tool calls`;
}

/** What the chat says in place of a reply whose words were only *count*
 * calls the server marked as written as text and not run. */
export function callsOnlyWords(count: number): string {
  return `Its reply was ${toolCalls(count)} written as text, which did not run.`;
}

/** What the chat says under a reply whose words held *count* such calls
 * beside words of their own. */
export function callsHeldWords(count: number): string {
  return `Its reply held ${toolCalls(count)} written as text, which did not run.`;
}

/** How many calls the server marked *turn* as holding, in its words, that
 * its model wrote as text and the turn did not run (its `callNotRun`
 * parts' tools; at least one where a part names none): its runtime runs,
 * corrects or drops every call it reads, leaving none of them in the
 * words, and keeps a call quoted as an example unmarked. 0 for none. */
export function callsNotRunIn(turn: AgentSessionTurn): number {
  const marks = (turn.content ?? []).filter((part) => part.type === "callNotRun") as Array<{ tools?: unknown[] }>;
  if (marks.length === 0) return 0;
  return Math.max(1, marks.reduce((sum, mark) => sum + (Array.isArray(mark.tools) ? mark.tools.length : 0), 0));
}

/** The `candidatesElsewhere` part of an agent turn that says another chat
 * holds the card of the Finder's candidates, or undefined. */
function elsewhereOf(turn: AgentSessionTurn | undefined): { attachmentId?: string | null; gone?: boolean } | undefined {
  if (turn?.role !== "agent") return undefined;
  return (turn.content ?? []).find((part) => part.type === "candidatesElsewhere") as
    | { attachmentId?: string | null; gone?: boolean }
    | undefined;
}

/** Whether *turn* is a Finder's line about a card another chat no longer
 * holds: the server said it is gone (its chat was cleared), or the chat's
 * agent is no longer attached (*attached*). Such a line says nothing. */
export function saysOfACardGone(turn: AgentSessionTurn, attached: (attachmentId: string) => boolean = () => true): boolean {
  const part = elsewhereOf(turn);
  if (!part) return false;
  return part.gone === true || (typeof part.attachmentId === "string" && !attached(part.attachmentId));
}

/** Whether a card in the chat shows the candidates the agent turn at
 * *index* of *turns* printed: the turn carries their card itself; or the
 * turn after it does, as the runtime offers the card of a delegated
 * Finder's reply right below it; or the turn after it says, as the server
 * wrote it, that another chat's card shows them (`candidatesElsewhere`),
 * while that chat holds it (`saysOfACardGone`). */
export function candidatesShownFor(
  turns: AgentSessionTurn[],
  index: number,
  attached: (attachmentId: string) => boolean = () => true,
): boolean {
  const carries = (turn: AgentSessionTurn | undefined, type: string) =>
    turn?.role === "agent" && (turn.content ?? []).some((part) => part.type === type);
  const next = turns[index + 1];
  return (
    carries(turns[index], "datasetCandidates") ||
    carries(next, "datasetCandidates") ||
    (Boolean(elsewhereOf(next)) && !saysOfACardGone(next as AgentSessionTurn, attached))
  );
}

/** Whether *part* is the card of a call of a package's tool. The part of a call
 * that left no card holds only what the turns after it read. */
export function isPackageToolCard(part: AgentContentPart): part is AgentPackageToolPart {
  return part.type === "packageTool" && Boolean((part as AgentPackageToolPart).title);
}

/** Whether an agent turn draws nothing in the chat: its words were only
 * what the chat leaves out of them (`shownReplyText`), it carries no part
 * the chat draws (a card of its run's trace is drawn only with
 * *runDetails*), and nothing stays under it. Such a turn takes no place in
 * the chat. */
export function drawsNothing(
  turn: AgentSessionTurn,
  shownText: string,
  runDetails: boolean,
  under: { failedCalls: number; meta: boolean; canvasUnchanged: boolean },
): boolean {
  if (turn.error || !turn.text.trim() || shownText) return false;
  if (under.failedCalls > 0 || under.meta || under.canvasUnchanged || runDetails) return false;
  return (turn.content ?? []).every(
    (part) =>
      (part.type === "card" && (part as { runDetails?: boolean }).runDetails === true) ||
      (part.type === "packageTool" && !isPackageToolCard(part)),
  );
}

/** The one quiet line a task another agent asked of this one reads as:
 * "Asked by the Dataflow Builder: find a source for CPL branches." Null for
 * any other turn. */
export function askedLine(turn: AgentSessionTurn): string | null {
  const asked = turn.role === "user" ? turn.asked : undefined;
  if (!asked?.by || !asked.task) return null;
  const task = asked.task.trim().replace(/\.$/, "");
  return `Asked by the ${asked.by}: ${task}.`;
}

/** How a failed tool call reads under its reply, without its tool's id, which
 * Show run details adds: what the call did, in plain words, or a package's
 * tool's own name, then its reason. */
export function failedCallWords(call: AgentToolCall): string {
  const what = CALL_WORDS[call.tool] ?? call.label ?? "A step";
  const reason = (call.reason ?? "").trim();
  return /^refused\b/i.test(reason) ? `${what} was ${reason}` : `${what} failed: ${reason}`;
}

/** The tools whose failed calls a reply names in plain words; any other is "A
 * step". */
const CALL_WORDS: Record<string, string> = {
  "web.fetch": "A page read",
  "web.search": "A web search",
  "node.create": "Adding a node",
  "node.content.write": "Writing a node's code",
  "node.settings.write": "Changing a node's settings",
  "dataflow.plan.write": "Landing the plan",
  "view.picture": "Looking at a chart or map",
  "node.output.picture": "Looking at an image a node made",
  "node.check": "Checking a node's output",
  "network.check": "Checking a network of lines",
  "network.fix": "Fixing a network of lines",
  "dataflow.try": "Trying other values",
};

/** The tools a reply's run called, each once, in the order it first called
 * them: Show run details lists them. */
export function toolsCalledBy(turn: AgentSessionTurn): string[] {
  const tools = (turn.execution?.toolCalls ?? []).map((call) => call.tool).filter(Boolean);
  return tools.filter((tool, i) => tools.indexOf(tool) === i);
}

/** The meta line under one agent turn: the streaming reply shows the live
 * running indicator; finalized replies show their persisted execution
 * record; the newest reply to a message falls back to the live run record
 * when an old server sent no execution fields, so a final message never
 * renders bare. A turn the runtime wrote after the reply (a source's
 * candidates, a Recorded line) answers no message: it shows none. */
export function turnMetaFor(
  t: AgentSessionTurn,
  i: number,
  ctx: {
    turns: AgentSessionTurn[];
    runStatus: AgentRunStatus | null | undefined;
    runInFlight: boolean;
  },
): RunStatusDisplay | null {
  const { turns, runStatus, runInFlight } = ctx;
  const isLast = i === turns.length - 1;
  if (runInFlight && isLast && t.role === "agent" && !t.error && runStatus)
    return runningDisplay(runStatus);
  const derived = turnStatusDisplay(t);
  if (derived) {
    // The just-failed reply's elapsed-at-failure lives on the run record
    // (client error turns carry no execution).
    if (derived.kind === "error" && derived.durationMs == null && isLast && runStatus?.phase === "error")
      return { ...derived, durationMs: runStatus.durationMs };
    return derived;
  }
  if (isLast && t.role === "agent" && !t.error && turns[i - 1]?.role === "user" && runStatus?.phase === "done")
    return {
      kind: "done",
      durationMs: runStatus.durationMs,
      usage: runStatus.usage ?? null,
    };
  return null;
}

/** The statuses of a tool call that succeeded: a change that landed is
 * "applied", an install waiting for its review "proposed". */
const SUCCEEDED = new Set(["ok", "proposed", "applied"]);

/**
 * #447: the failed tool calls whose reason stays under a reply, live and after
 * a reload. Only a failed call of a granted tool carries a reason (a request
 * for a tool the agent is not granted is refused to the model only). An
 * egress refusal always keeps its line; any other failure keeps it only when
 * no later call of the same tool in that turn succeeded, so a request the
 * model corrected leaves nothing beside the change that followed.
 */
export function lastingToolFailures(turn: AgentSessionTurn): AgentToolCall[] {
  const calls = turn.execution?.toolCalls ?? [];
  return calls.filter(
    (call, i) =>
      Boolean(call.reason) &&
      (call.egress === true ||
        !calls.slice(i + 1).some((later) => later.tool === call.tool && SUCCEEDED.has(later.status))),
  );
}

/** What an agent whose work lands on the canvas declares (#243): it builds
 * nodes, or plans and solves a dataflow. */
const CANVAS_CAPABILITIES = [NODE_BUILD_CAPABILITY, ORCHESTRATE_CAPABILITY];

/**
 * #243: a canvas agent's reply that holds no change and no install's review
 * changed nothing on the canvas, and says so, so a reply that claims a new
 * node is never the only account. Read from the transcript, so it holds after
 * a reload too:
 * - only a reply to the user's message: a Solve verdict or an apply result
 *   follows no message, and a task another agent delegated here carries that
 *   run's id (`parentExecutionId`);
 * - only once the reply landed with its execution record, so a reply still
 *   streaming says nothing yet;
 * - a delegation that went through hands the change to the agent it names,
 *   whose chat holds its card, so that reply says nothing either.
 */
export function canvasUnchangedFor(attachment: AgentAttachment, turns: AgentSessionTurn[], i: number): boolean {
  const t = turns[i];
  if (!CANVAS_CAPABILITIES.some((capability) => declaresCapability(attachment, capability))) return false;
  if (t.role !== "agent" || t.error || !t.execution || "parentExecutionId" in t.execution) return false;
  if (turns[i - 1]?.role !== "user") return false;
  return !(t.content ?? []).some(
    (p) =>
      p.type === "proposal" ||
      p.type === "change" ||
      (p.type === "delegation" && (p as AgentDelegationPart).status === "ok"),
  );
}

/** What runs on a plan now, as the chat streams it: the live batch's runs,
 * its reasons and notices, the nodes it waits on the person for, and the
 * running build's narration; and the canvas the plan's nodes are on, as the
 * upstream rule reads it. */
export interface PlanLive {
  solveProgress?: Record<string, string>;
  solveErrors?: Record<string, string>;
  solveNotices?: Record<string, string>;
  /** A `dataset-selection` node waits for the person: for a pick, or, its
   *  Finder having found no usable source, for an ask for another search
   *  (`sourceWait: "search"`). */
  solveWaiting?: Array<{ nodeId: string; kind: string; sourceWait?: string }>;
  simulationActivity?: string;
  /** The dock's reading of the canvas (`upstreamWaitOf`), which its rows
   *  wait on, as Solve this node does. */
  upstream?: UpstreamGraph;
}

/** Whether a batch's *notice* of a node says the node waits: why the batch
 * left it pending or skipped (`pending: …`, `skipped: …`), in the words the
 * stream and the plan's ledger give it. A download line and the reason of a
 * node written and not run say something else. */
function saysItWaits(notice: string): boolean {
  return notice.startsWith("pending: ") || notice.startsWith("skipped: ");
}

/** A landed plan's card gets the plan's per-node state: the attachment's
 * plan (`planProposal`) and builder session, while they are this plan's,
 * with what runs on it now (*live*): whether a build runs on it
 * (*buildRunning*), on which node and doing what, or a batch Solve; the row
 * whose Solve runs on the server (the listing's `validating`), which reads
 * Building and holds the others; each node's run, the reason it failed (a
 * build's pause on it among them), the notice of one left pending or
 * skipped, and the nodes that wait for the person's pick of their source, or
 * for the person's ask for another search, their Finder having found none.
 * Reasons and notices are the live batch's words, over those the plan's
 * ledger keeps of the last Solve (`nodeReasons`), which a reload and every
 * tab read, said only of a node still not built, and not while a batch runs,
 * whose stream says its own. The canvas the dock reads (*live*'s `upstream`)
 * rides along: each row waits on it. */
export function planNodeStateFor(
  attachment: AgentAttachment,
  part: AgentChangePart,
  buildRunning = false,
  live: PlanLive = {},
): PlanNodeReviewState | undefined {
  const plan = part.planId && attachment.planProposal?.proposalId === part.planId ? attachment.planProposal : null;
  if (!plan) return undefined;
  const session = attachment.builderSession;
  const nodeIds = { ...(session?.nodeIds ?? {}), ...(plan.nodeIds ?? {}) };
  const runs = { ...(session?.nodeRuns ?? {}), ...(live.solveProgress ?? {}) };
  const batchRunning = batchRunningOn(attachment);
  // Each node's ledger state, by its id.
  const stateOf: Record<string, string | undefined> = {};
  for (const [ref, id] of Object.entries(nodeIds)) stateOf[id] = session?.nodeStates?.[ref];
  // What the last Solve said of each node it left unbuilt, as its run says.
  const keptFailures: Record<string, string> = {};
  const keptNotices: Record<string, string> = {};
  if (!batchRunning) {
    for (const [id, reason] of Object.entries(session?.nodeReasons ?? {})) {
      const run = runs[id];
      if (isBuiltNode(stateOf[id], run)) continue;
      if (run === "failed") keptFailures[id] = reason;
      else if (run === "pending" || run === "skipped") keptNotices[id] = `${run}: ${reason}`;
    }
  }
  const failures = { ...keptFailures, ...(live.solveErrors ?? {}) };
  // The live batch's notice that a node waits (pending, skipped) says nothing
  // of a node built since, by its ledger (a row's Solve, a build) or by its
  // run (another tab's batch): a loader's wait for its pick, once a pick and
  // its row's Solve built it. A download line stays, on the row of the
  // upstream node that downloads, often one the plan landed approved; so does
  // the reason of a node the batch wrote and did not run.
  const liveNotices = Object.fromEntries(
    Object.entries(live.solveNotices ?? {}).filter(
      ([id, notice]) => !(saysItWaits(notice) && isBuiltNode(stateOf[id], runs[id])),
    ),
  );
  // A build that paused on a node whose check failed says why on its row.
  const pause = session?.pauseReason;
  if (!buildRunning && pause?.kind === "validation-failed" && pause.ref && nodeIds[pause.ref]) {
    const message = pause.message.trim();
    const failedId = nodeIds[pause.ref];
    if (!failures[failedId]) failures[failedId] = `${message.charAt(0).toUpperCase()}${message.slice(1)}`;
  }
  return {
    appliedRefs: plan.appliedRefs ?? [],
    nodeStates: session?.nodeStates ?? {}, // dev/71: the lifecycle ledger
    nodeChanges: session?.nodeChanges ?? {}, // dev/72: where each node's change lives
    nodeChecks: session?.nodeChecks ?? {},
    nodeIds,
    scenarioStates: plan.scenarioStates ?? {}, // #662: which scenarios are saved
    buildRunning,
    buildRef: buildRunning ? session?.currentRef ?? null : null,
    buildActivity: buildRunning ? live.simulationActivity ?? null : null,
    batchRunning,
    solvingRef: attachment.validating?.ref ?? null,
    runs,
    failures,
    notices: { ...keptNotices, ...liveNotices },
    waitsForPick: [
      ...(attachment.waitsForYou ?? []),
      ...(live.solveWaiting ?? [])
        .filter((w) => w.kind === "dataset-selection" && w.sourceWait !== "search")
        .map((w) => w.nodeId),
    ],
    // The listing names a loader that waits for another search too, as it
    // names a pick's (`waitsForSearch`): no Solve of the whole plan writes the
    // ledger's `awaiting-search`.
    waitsForSearch: [
      ...(attachment.waitsForSearch ?? []),
      ...(live.solveWaiting ?? [])
        .filter((w) => w.kind === "dataset-selection" && w.sourceWait === "search")
        .map((w) => w.nodeId),
    ],
    upstream: live.upstream,
  };
}

/** What an agent is attached to, in the chat's words. */
export interface TargetPhrase {
  /** The header's words after the title: "on the canvas", "on Load buildings",
   *  "from Load buildings to Join blocks". */
  header: string;
  /** What the agent stays attached to: "the canvas", "Load buildings", "the
   *  connection from Load buildings to Join blocks". */
  object: string;
  /** The rail's line under the agent's name; none for the canvas. */
  short: string | null;
}

/**
 * The canvas, the node by the name its header shows, or the connection by the
 * two nodes it joins, never by an id (#228). *targetName* is resolved by the
 * overlay, which can see the canvas: a node's name, or "from A to B" for a
 * connection. A target the canvas no longer holds is named by its kind and
 * id; the ids are on the header's tooltip either way.
 */
export function targetPhraseFor(attachment: AgentAttachment, targetName: string | null | undefined): TargetPhrase {
  const { kind, targetId } = attachment.target;
  if (kind === "canvas") return { header: "on the canvas", object: "the canvas", short: null };
  const name = targetName?.trim();
  if (!name) {
    const unnamed = `${kind} ${targetId ?? ""}`.trim();
    return { header: `on ${unnamed}`, object: unnamed, short: unnamed };
  }
  return kind === "connection"
    ? { header: name, object: `the connection ${name}`, short: name }
    : { header: `on ${name}`, object: name, short: name };
}

/** A connection by the two nodes it joins, as the header and the rail say it. */
export function connectionName(from: string, to: string): string {
  return `from ${from} to ${to}`;
}

/** The diagnostic ids live in the target's tooltip rather than the header (#228). */
export function targetTooltipFor(attachment: AgentAttachment): string {
  return attachment.target.kind === "canvas"
    ? `session ${attachment.sessionId}`
    : `${attachment.target.kind} ${attachment.target.targetId ?? ""} · session ${attachment.sessionId}`;
}

/** SUGGESTED PROMPTS (memo dev/39, docs/08): only the newest turn's part
 * counts, drawn or kept for the agents: once the user replies, or the runtime
 * writes a turn after the reply, earlier follow-ups are stale noise. A turn
 * the chat does not draw offers none of its own. */
export function suggestedPromptsOf(turns: AgentSessionTurn[]): AgentSuggestedPromptsPart | null {
  const last = turns[turns.length - 1];
  if (!last || last.role !== "agent" || last.error || !shownInChat(last)) return null;
  const part = (last.content ?? []).find((p) => p.type === "suggestedPrompts");
  return (part as AgentSuggestedPromptsPart | undefined) ?? null;
}
