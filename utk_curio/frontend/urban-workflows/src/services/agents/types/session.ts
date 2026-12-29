/**
 * A transcript: usage and execution records, the typed content parts a turn may carry, turns, and the session.
 *
 * Split out of `api/agentsApi.ts` (memo dev/142, F1); every shape keeps its name.
 */

import type { AgentDatasetCandidateRow, AgentRemedy } from "./evidence";
import type { AgentChangePart, AgentDataflowPlanPart, AgentProposalPart } from "./proposal";
import type { AgentRunSkillPins } from "./skills";
import type { AgentSolveAttemptsPart } from "./solve";

/** Actual provider-reported token usage (memo dev/37) — never an estimate. */
export interface AgentUsage {
  inputTokens: number;
  outputTokens: number;
}

/**
 * One tool call of a run (memo dev/41): the tool, how it ended, and, for a
 * granted call that did not succeed, the one-line reason the chat may show
 * under the reply (#447). Saved turns from before the reason have none.
 */
export interface AgentToolCall {
  tool: string;
  status: string;
  durationMs?: number;
  reason?: string;
  /** The egress policy refused it: its line stays under the reply (#447). */
  egress?: boolean;
  /** A call of a package's tool that failed: the tool's name for people, by
   *  which its line names it. */
  label?: string;
  /** A call that failed: its whole result, and the params it gave as JSON,
   *  each bounded, for a look at the run later; the chat shows neither. */
  detail?: string;
  arguments?: string;
}

/**
 * The per-run execution record riding an agent turn (memo dev/37): identity,
 * DEC-031 reproducibility pins, duration, status, and Actual usage (null when
 * the provider reports none). Turns that predate the record simply lack it.
 */
export interface AgentExecution {
  executionId: string;
  /** Present on a delegated task's record: the run that delegated it (dev/48). */
  parentExecutionId?: string | null;
  pins?: {
    coord?: string;
    promptSha256?: string | null;
    intentEdited?: boolean;
    provider?: string;
    model?: string;
    /** The LLM configuration that answered: never its key. */
    llm?: { configId: string | null; label: string; baseUrlHost: string; source: string };
    policy?: Record<string, number | null>;
    /** The skills its system turn held, each list only when it holds one. */
    skills?: AgentRunSkillPins;
  };
  usage: AgentUsage | null;
  durationMs?: number;
  /** `stopped`: someone stopped the turn; what it said and landed until
   * then stays. */
  status: "ok" | "error" | "stopped";
  /** Who stopped a stopped turn; null when the server ended it. */
  stoppedBy?: AgentTurnWriter | null;
  /** Why nothing a stopped turn's builders' check ran is kept, when the Stop
   * or the turn's clock came while the check ran its node. */
  stoppedNote?: string;
  /** The tool calls the run made, in order; absent when it made none. */
  toolCalls?: AgentToolCall[];
  /** The skills skill.read loaded during the run; absent when it loaded none. */
  skillsLoaded?: string[];
}

/**
 * Typed content parts riding an agent turn (memo dev/39): validated
 * structured content produced by the runtime's tail protocol. Unknown part
 * types must be tolerated (forward compatibility with later contracts).
 */
export interface AgentSuggestedPromptsPart {
  type: "suggestedPrompts";
  /** The most useful next prompt — prefilled (editable) into the input. */
  primary: string;
  /** Up to 3 alternatives, rendered as the SUGGESTED PROMPTS chip row. */
  alternatives: string[];
}

/** An informational inline card (docs/08): plain data, no actions, no markup. */
export interface AgentCardPart {
  type: "card";
  kind: string; // "result" today; unknown kinds render the generic shell
  title: string;
  lines: string[];
  /** A run's trace (a Solve's rounds, a delegated task's record): drawn only
   *  while the viewer shows run details. */
  runDetails?: boolean;
}

/** The dev/50 two-lane suggestions part. Selection and confirmation live
 * client-side — the rows carry no actions (docs/06). */
export interface AgentDatasetCandidatesPart {
  type: "datasetCandidates";
  lanes: { external: AgentDatasetCandidateRow[]; catalog: AgentDatasetCandidateRow[] };
  /** The lanes best first, the lane that holds the row that can be used most
   * directly first, as the server ranked them; each lane's rows come ranked
   * too. Absent on a card minted before cards were ranked. */
  laneOrder?: ("external" | "catalog")[];
  /** The card's rows as one list, best first across both lanes, by the same
   * rule: each row's lane and its index in that lane. Absent on a card minted
   * before cards were one list. */
  rowOrder?: Array<["external" | "catalog", number]>;
  /** The card's own id: a node's Finder record names the card it offers now
   * and the one the pick was made on, and a pick names its card. Absent on a
   * card minted before cards had ids. */
  discoveryId?: string;
}

/** A node's Dataset Finder candidates in the chat that asked for them (the
 * Dataflow Builder's, while it builds its plan): the node they are for, and
 * the Finder whose dataset-selection route records the pick. */
export interface AgentSourcePickPart {
  type: "sourcePick";
  /** The node's Dataset Finder: a pick posts to its route. */
  finderAttachmentId: string;
  nodeId: string;
  nodeLabel: string;
  /** The candidates, as the Finder's own card holds them. */
  lanes: AgentDatasetCandidatesPart["lanes"];
  /** The lanes best first, as the Finder's own card draws them. */
  laneOrder?: AgentDatasetCandidatesPart["laneOrder"];
  /** Its rows as one list, best first, as the Finder's own card draws them. */
  rowOrder?: AgentDatasetCandidatesPart["rowOrder"];
  /** The id of the Finder's card this one is the same as. */
  discoveryId?: string;
}

/** dev/72: a delegated task's compact entry on the PARENT's turn — the icon
 * notch links to the delegated agent's chat where the full trace lives.
 * Runtime-emitted only (like changes); attachmentId null = no home. */
export interface AgentDelegationPart {
  type: "delegation";
  capability: string;
  coord: string;
  name: string;
  category: string;
  attachmentId: string | null;
  status: "ok" | "failed" | string;
  summary: string;
  /** What the delegated agent ran on, which may not be the parent's. */
  model?: string;
  llmLabel?: string;
}

/** The server's mark on a turn whose words keep calls its model wrote as
 * text in Curio's own fence and the turn did not run (`content.
 * calls_in_curio_blocks`): each by its tool or capability, null for one too
 * broken to name. The chat leaves those calls out and says they did not run. */
export interface AgentCallNotRunPart {
  type: "callNotRun";
  tools: Array<string | null>;
}

/** On a Dataset Finder's turn that says where the card of its candidates
 * is: the chat of the agent that asked (`delegates.say_candidates_elsewhere`),
 * so the chat leaves the candidates out of the Finder's reply before it. */
export interface AgentCandidatesElsewherePart {
  type: "candidatesElsewhere";
  attachmentId: string | null;
}

/** A picture the turn saw: of a view (view.picture), such as a chart, a map
 * or a plot, as the asker's tab drew it, or of an image a node made
 * (node.output.picture), as the server drew it. The chat holds its id alone,
 * and its bytes are read for whoever asked for it (`agentsApi.readPicture`)
 * until they go, after 30 days or with the chat, the agent or the dataflow. */
export interface AgentPicturePart {
  type: "picture";
  pictureId: string;
  nodeId: string;
  /** One map or plot of an Autark node, by its id; absent for a chart, or the
   * node's first map (its first plot when it draws no map). */
  view?: string;
  /** The node's name when the picture was drawn. */
  title: string;
  width: number;
  height: number;
  /** "node.output.picture" for an image the node made, drawn on the server;
   * absent for a view as the asker's tab drew it (view.picture). */
  tool?: string;
  /** The row of the node's output that names the image's file, from 0. */
  row?: number;
  /** A video's time in seconds, for its frame then. */
  at?: number;
  /** The part of the image a closer look shows: its left, top, right and
   * bottom sides, each a fraction of the image's width or height. */
  area?: number[];
  /** Whoever asked, for whom it was drawn and who alone sees it. */
  askedBy: { account?: string; name?: string };
}

/** One finding of a report: a problem or a gap, with what shows it, and the
 * picture the turn saw of the node it names, which only the asker sees. */
export interface AgentReportFinding {
  kind: "problem" | "gap";
  title: string;
  /** The rows, a line of the code or the spec in backticks, what a picture shows. */
  evidence?: string;
  picture?: Pick<
    AgentPicturePart,
    "pictureId" | "nodeId" | "view" | "tool" | "row" | "at" | "area" | "title" | "width" | "height"
  >;
}

/** A check a report shows, as `node.check` answered it: what it checked,
 * whether it passed, how many rows fail it and up to five of them, or the
 * table's row count for a check of rows. */
export interface AgentReportCheck {
  check: string;
  passed: boolean;
  failing?: number;
  failingRows?: { columns: string[]; rows: Array<Record<string, unknown>> };
  /** The rows it fails are of a result the asker alone sees. */
  rowsLeftOut?: boolean;
  count?: number;
  holds?: string;
  why?: string;
}

/** A node a report shows the checks of; `status` when nothing was read. */
export interface AgentReportNodeChecks {
  nodeId: string;
  title: string;
  status?: string;
  source?: string;
  rows?: number | null;
  checks: AgentReportCheck[];
}

/** One try of other values (`dataflow.try`): each control it set and what
 * each node it named made, with the model's note on it. */
export interface AgentReportTry {
  try: number;
  controls: Array<{ nodeId: string; widget: string; label: string; value: unknown; now?: unknown; units?: string }>;
  nodes: Array<{ nodeId: string; title: string; status: string; rows?: number; checks?: number; failed?: number }>;
  /** The checks the try's call gave, by node, which a later turn runs again. */
  checks?: Record<string, unknown[]>;
  note?: string;
}

/** The report an agent that checks ends its reply with: its verdict and
 * findings, the checks it ran and the values it tried, and who asked. */
export interface AgentReportPart {
  type: "report";
  verdict?: string;
  findings: AgentReportFinding[];
  checks: AgentReportNodeChecks[];
  tries: AgentReportTry[];
  /** The title of the column of the model's notes on the tries. */
  notesTitle?: string;
  askedBy: { account?: string; name?: string };
}

/** A check of a network of lines (`network.check`): its call and its counts.
 * It names none of the lines, since everyone in the dataflow reads the chat. */
export interface AgentNetworkCheckPart {
  type: "networkCheck";
  tool: string;
  /** The map, or the Map Editor that feeds it, that the call named. */
  nodeId: string;
  layer: string;
  key: string;
  /** How far from a line an end that stops short of it is at most, in metres. */
  tolerance: number;
  /** The lines checked, and those the problems name. */
  lines: number;
  linesInProblems: number;
  counts: Record<"end" | "crossing" | "touch" | "duplicate" | "part", number>;
  /** The ends near no line. */
  openEnds: number;
  /** How near two lines run that are one drawn twice, in metres. */
  beside: number;
  /** How many lines each of the first parts cut off from the rest has. */
  parts: number[];
}

/** A call of a tool a node package defines: its card, in the tool's own words,
 * and the line the turns after it read of it, which the chat does not draw. */
export interface AgentPackageToolPart {
  type: "packageTool";
  tool: string;
  /** The name of the package that defines the tool. */
  package: string;
  /** The node the call worked on. */
  nodeId: string;
  /** The card's title and its rows, eight at most; none for a call that left
   * no card. */
  title?: string;
  rows?: Array<{ name: string; text?: string; value: number | string }>;
  said?: string;
}

export type AgentContentPart =
  | AgentSuggestedPromptsPart
  | AgentCallNotRunPart
  | AgentPicturePart
  | AgentReportPart
  | AgentNetworkCheckPart
  | AgentPackageToolPart
  | AgentCandidatesElsewherePart
  | AgentCardPart
  | AgentProposalPart
  | AgentChangePart
  | AgentDatasetCandidatesPart
  | AgentSourcePickPart
  | AgentDataflowPlanPart
  | AgentDelegationPart
  | AgentSolveAttemptsPart
  | { type: string };

/** Who wrote a person's message, in a chat the dataflow's owner and the
 * editors the owner invited share; named as a point of the dataflow's
 * history names a person. */
export interface AgentTurnWriter {
  kind: "person";
  account: string;
  name: string;
}

/** One persisted chat turn of an attachment's session. */
export interface AgentSessionTurn {
  role: "user" | "agent";
  text: string;
  ts?: string;
  /** Who wrote a user turn; absent on a turn from before writers were kept,
   * and on the local copy of the message this tab just sent. */
  by?: AgentTurnWriter;
  /** Display-only failure marker; excluded from the agent's context. */
  error?: boolean;
  /** A client-side error turn's remedy (the refusal's own), never persisted. */
  remedy?: AgentRemedy;
  /** A turn of an ask of this tab's that failed, which the server may hold
   * none of: its message, the reply it streamed and its error. A read of the
   * chat keeps it where it stood until the server holds the ask (its turn's
   * execution, when it had one, or the ask as it stands) or the chat is
   * cleared, from any tab. Never persisted. */
  failedAsk?: { askId: string; executionId?: string };
  /** The ask whose message, reply or error this turn is, on a turn of an ask
   * this tab follows: each ask changes its own turns alone, never another's
   * that came after them. Never persisted. */
  askId?: string;
  /** Execution record for agent turns produced by a run (memo dev/37). */
  execution?: AgentExecution;
  /** Typed content parts for agent turns (memo dev/39); absent on old turns. */
  content?: AgentContentPart[];
  /** A turn the runtime keeps for the agents alone, which the chat never
   *  draws: what it says is said on a card in view. */
  forAgents?: boolean;
  /** A task another agent asked of this one, on the user turn the runtime
   *  writes for it: who asked, and the task in a few words, which the chat
   *  draws as one quiet line. */
  asked?: { by: string; task: string };
}

export interface AgentSession {
  attachmentId: string;
  sessionId: string | null;
  turns: AgentSessionTurn[];
  /** The asks as they stand: the running turn's first, then those waiting
   * their turn, in order. Absent from an old server. */
  asks?: AgentAskView[];
  /** How many times the chat was cleared, from any tab: a tab whose read
   * finds it moved on since its last read drops the turns only it kept.
   * Absent from an old server. */
  clears?: number;
}

/** One event of an ask, as the room and a follow of the ask carry it
 * (`turn_jobs.EVENT`): `seq` is its place among the ask's events. Its
 * `event` is `asked`, `started` or `withdrawn`, one of its turn's own
 * stream's (`execution`, `delta`, `tool_result`, `change`, ..., `done`,
 * `error`), or, first in a follow, `snapshot`, whose `data` is the ask's
 * view. */
export interface AgentTurnEnvelope {
  projectId: string;
  attachmentId: string;
  askId: string;
  seq: number;
  event: string;
  data: Record<string, unknown>;
}

/** An ask as it stands, for a tab that opens while it waits or runs: its
 * message and writer, the reply's text so far and its turn's other events
 * so far, each with its `seq`; `seq` is its last event's. */
export interface AgentAskView {
  askId: string;
  by: AgentTurnWriter | null;
  message: string;
  state: "waiting" | "running" | "ended";
  askedAt: number;
  startedAt: number | null;
  seq: number;
  text: string;
  events: Array<{ seq: number; event: string; data: Record<string, unknown> }>;
}
