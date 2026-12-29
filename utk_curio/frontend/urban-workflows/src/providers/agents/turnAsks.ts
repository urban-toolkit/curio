/**
 * A chat turn's ask as a tab follows it: the room's event that carries an
 * ask's events (`turn_jobs.EVENT` on the server), what a tab keeps of each
 * ask it follows, and how one event of the ask reads.
 *
 * A turn runs on the server as a job: every tab of the dataflow's owner and
 * editors follows it through the room, the tab that asked among them, and a
 * tab no room holds follows its own asks over HTTP. Each event of an ask
 * carries its place among the ask's events (`seq`), so a tab applies each
 * once and in order, and a tab that missed one reads the chat again.
 */
import type {
  AgentAskView,
  AgentToolCall,
  AgentTurnEnvelope,
  AgentTurnWriter,
  AgentUsage,
} from "../../services/agents/types";
import { formatDuration } from "../../services/agents/agentRunStatus";

/** The room's event that carries an ask's events to the tabs that edit the
 * dataflow, each in an `AgentTurnEnvelope`. */
export const AGENT_TURN_EVENT = "agent_turn";

/** The room's event that tells the tabs that edit the dataflow that the
 * server changed agents' chats outside their asks' own events
 * (`turn_jobs.CHAT_CHANGED_EVENT` on the server): a turn it appended, such as
 * a pick's Source recorded, a Solve's, a build's or a task another agent
 * handed over, a card's status (an Undo), or a clear. `{projectId,
 * attachmentIds}`, the chats changed since the room's last such word, which
 * it tells at most once per wait: a tab that read one of them reads it
 * again. */
export const AGENT_CHAT_CHANGED_EVENT = "agent_chat_changed";

/** The chats a room's `AGENT_CHAT_CHANGED_EVENT` names, when *payload* is one
 * of dataflow *projectId*'s; else none. */
export function changedChatsOf(payload: unknown, projectId: string | null): string[] {
  const told = payload as { projectId?: unknown; attachmentIds?: unknown } | null;
  if (!projectId || told?.projectId !== projectId || !Array.isArray(told.attachmentIds)) return [];
  return told.attachmentIds.filter((id): id is string => typeof id === "string" && id.length > 0);
}

/** An ask a tab follows, as far as the tab has seen it. */
export interface LiveAsk {
  askId: string;
  attachmentId: string;
  by: AgentTurnWriter | null;
  message: string;
  /** `asking`: this tab asked it and the server has said nothing of it yet. */
  state: "asking" | "waiting" | "running";
  /** The place of the last event of it this tab applied; -1 before any. */
  seq: number;
  /** When its turn started (epoch ms), or when this tab asked it. */
  startedAt: number;
  /** Its reply's text so far. */
  streamed: string;
  /** Its turn's tool calls, as their results said them. */
  toolCalls: AgentToolCall[];
  /** It proposed an install or landed a change: the listing moved with it. */
  sawProposal: boolean;
  /** It handed work to another agent, which may be attached for it: the
   * listing may have moved with it. */
  delegated?: boolean;
  /** Its message is the transcript's: its turn runs, or this tab placed it
   * there when it asked of an agent that had nothing to do. */
  inTranscript: boolean;
  /** How this tab follows it, one way only: through the room, or, for an
   * ask this tab made before the room held it, through that ask's own
   * stream, whose events the room's then never repeat. */
  via: "room" | "stream";
  /** Its turn's execution, once its turn said it. */
  executionId?: string;
  /** This tab asked it: its turns, should it fail, are this tab's own to
   * keep (`failedAsk`). */
  mine?: boolean;
  /** This tab's ask through the room whose request has no answer yet: the
   * server may hold nothing of it, so a read of the chat keeps it. */
  posting?: boolean;
}

/** An ask waiting its turn, as the chat lists it after the transcript. */
export interface WaitingAsk {
  askId: string;
  by: AgentTurnWriter | null;
  message: string;
  /** `sending`: this tab asked it a moment ago; `asked`: the server has it
   * and its turn starts now; `waiting`: an earlier turn runs first. */
  status: "sending" | "asked" | "waiting";
}

/** A new ask's id: 32 hexadecimal characters, as the server takes them. */
export function newAskId(): string {
  const bytes = new Uint8Array(16);
  const crypto = (globalThis as { crypto?: Crypto }).crypto;
  if (crypto?.getRandomValues) crypto.getRandomValues(bytes);
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Whether *payload*, a room event's, is an ask's envelope. */
export function isTurnEnvelope(payload: unknown): payload is AgentTurnEnvelope {
  const env = payload as Partial<AgentTurnEnvelope> | null;
  return (
    Boolean(env) &&
    typeof env?.projectId === "string" &&
    typeof env?.attachmentId === "string" &&
    typeof env?.askId === "string" &&
    typeof env?.seq === "number" &&
    typeof env?.event === "string"
  );
}

/** The ask a tab follows from *view*, an ask as the server has it now. */
export function liveAskOf(attachmentId: string, view: AgentAskView): LiveAsk {
  return {
    askId: view.askId,
    attachmentId,
    by: view.by ?? null,
    message: view.message,
    state: view.state === "running" ? "running" : "waiting",
    seq: view.seq,
    startedAt: view.startedAt ? view.startedAt * 1000 : Date.now(),
    streamed: view.text ?? "",
    toolCalls: [],
    sawProposal: false,
    inTranscript: view.state === "running",
    via: "room",
  };
}

/** One tool_result event as the turn's record keeps it (dev/41): a granted
 * call that did not succeed carries its reason, a package's tool's its name
 * for people, and an egress refusal says so (#447). */
export function toolCallOf(payload: Record<string, unknown>): AgentToolCall {
  return {
    tool: typeof payload.tool === "string" ? payload.tool : "",
    status: typeof payload.status === "string" ? payload.status : "",
    ...(typeof payload.reason === "string" && payload.reason ? { reason: payload.reason } : {}),
    ...(payload.egress === true ? { egress: true } : {}),
    ...(typeof payload.label === "string" && payload.label ? { label: payload.label } : {}),
  };
}

/** Transient system lines (dev/41 tools; dev/48 delegates; dev/54 plan
 * revisions): live during the run, gone on finalize; the durable record is
 * the execution. dev/72: the delegate event names the delegate. A tool that
 * did not succeed shows its reason, the line the reply keeps (#447). A
 * hand-off names the agent it asks in words (`agentAsNamed`), and a builder's
 * check the node it runs once before the agent reads its code
 * (`checkRunLine`). */
export function toolActivityLine(name: string, payload: Record<string, unknown>): string | null {
  const tool = typeof payload.tool === "string" ? payload.tool : "";
  const capability = typeof payload.capability === "string" ? payload.capability : "";
  const coord = typeof payload.coord === "string" ? payload.coord : "";
  const reason = typeof payload.reason === "string" && payload.reason ? payload.reason : null;
  const agent = typeof payload.name === "string" && payload.name ? payload.name : null;
  const checkOf = typeof payload.checkOf === "string" && payload.checkOf ? payload.checkOf : null;
  return name === "tool_requested"
    ? `${tool} …`
    : name === "tool_result"
      ? `${tool} · ${reason ?? payload.status ?? ""}`
      : name === "delegate_started"
        ? agent
          ? checkOf
            ? `Asking ${agentAsNamed(agent, payload)} to check ${checkOf}'s code …`
            : `Asking ${agentAsNamed(agent, payload)} …`
          : null
        : name === "check_run_started" || name === "check_run_ended"
          ? checkRunLine(name, payload)
          : name === "delegate_result"
            ? `${agent || coord || capability} · ${payload.status ?? ""}`
            : name === "plan_revision"
              ? `revising the plan (attempt ${payload.attempt ?? "?"}) …`
              : null;
}

/** *agent*, the name of the agent a hand-off asks, as its lines say it: an
 * agent Curio ships (the event's `shipped`) with "the", as "the Evaluator",
 * or "The" at the start of a sentence (*starts*), and an agent of the
 * account's own by its name alone, as "Ana's cleaner". */
function agentAsNamed(agent: string, payload: Record<string, unknown>, starts = false): string {
  return payload.shipped === true ? `${starts ? "The" : "the"} ${agent}` : agent;
}

/** A builder's check that runs its node once, as its line says it: the run
 * that starts, keeping nothing it makes, then how it ended and what the agent
 * reads next. A run its turn's Stop ended says nothing here: the turn ends. */
function checkRunLine(name: string, payload: Record<string, unknown>): string | null {
  const agent = typeof payload.name === "string" && payload.name ? payload.name : null;
  const node = typeof payload.nodeTitle === "string" && payload.nodeTitle ? payload.nodeTitle : null;
  if (!agent || !node) return null;
  if (name === "check_run_started")
    return `Running ${node} once for ${agentAsNamed(agent, payload)}'s check. Nothing it makes is kept.`;
  const took = formatDuration(typeof payload.durationMs === "number" ? payload.durationMs : 0);
  const checker = agentAsNamed(agent, payload, true);
  return payload.outcome === "ran"
    ? `${node} ran in ${took}. ${checker} checks what it made, then its code …`
    : payload.outcome === "failed"
      ? `${node}'s run failed after ${took}. ${checker} reads the error, then checks its code …`
      : null;
}

/** The usage an event carries, when it is a `usage` event's. */
export function usageOf(payload: Record<string, unknown>): AgentUsage | null {
  const usage = payload.usage as AgentUsage | null | undefined;
  return usage ?? null;
}
