/**
 * Solve from the client's side (memo dev/142, F2 — extracted from
 * `AgentAttachmentsProvider`): the streamed batch (dev/52/63) and its
 * per-node overlay, the per-node Solve (dev/115 A2) and its narration, the
 * background-job re-attach (dev/115, DEC-021 slice), and cancel. Streaming
 * is THE solve path: per-node progress overlays the pills and each solved
 * node's content reaches the LIVE canvas the moment its child finishes;
 * the persisted session is refetched at the end either way.
 */
import { useCallback, useMemo, useRef, useState } from "react";

import { AT_WORK_RUNS } from "../../components/agents/attach/builderStrip/builderStripDerived";
import { agentsApi, bridgeLandedChangeEvent, notifyAgentCanvasMutation } from "../../services/agents";
import type { AgentAttachment, AgentRemedy, AgentSolveResult, AgentSolveWave } from "../../services/agents/types";
import { downloadLine } from "../../utils/downloadLine";

/** What a Solve waits on, per node: a `dataset-selection` node waits for the
 *  person, for a pick, or, its Dataset Finder having found no usable source,
 *  for an ask in its chat for another search (`sourceWait: "search"`). */
export type AgentSolveWaiting = Array<{
  nodeId: string;
  kind: string;
  reason?: string;
  attachmentId?: string | null;
  sourceWait?: string;
}>;

export interface AgentSolveSlice {
  solveAttachment: (attachmentId: string, nodeIds?: string[]) => Promise<AgentSolveResult>;
  solveProgress: Record<string, Record<string, string>>;
  solveErrors: Record<string, Record<string, string>>;
  solveRemedies: Record<string, Record<string, AgentRemedy>>;
  solveWave: Record<string, AgentSolveWave>;
  solveNotices: Record<string, Record<string, string>>;
  solvePass: Record<string, number>;
  solveWaiting: Record<string, AgentSolveWaiting>;
  solveEndedBy: Record<string, string>;
  cancelSolve: (attachmentId: string) => Promise<void>;
  solveNode: (attachmentId: string, nodeId: string) => Promise<Record<string, unknown>>;
  solveNodeActivity: Record<string, string>;
  attachSolveJob: (attachmentId: string) => Promise<void>;
}

type ById<T> = Record<string, T>;

function without<T>(prev: ById<T>, key: string): ById<T> {
  const { [key]: _gone, ...rest } = prev;
  return rest;
}

function readWaiting(raw: unknown): AgentSolveWaiting {
  return Array.isArray(raw)
    ? (raw as Array<Record<string, unknown>>).map((w) => ({
        nodeId: String(w.nodeId ?? ""),
        kind: String(w.kind ?? "retry"),
        reason: typeof w.reason === "string" ? w.reason : undefined,
        attachmentId: typeof w.attachmentId === "string" ? w.attachmentId : null,
        ...(typeof w.sourceWait === "string" ? { sourceWait: w.sourceWait } : {}),
      }))
    : [];
}

export function useAgentSolve(opts: {
  projectRef: React.MutableRefObject<string | null>;
  attachments: AgentAttachment[];
  refreshAfterMutation: (attachmentId: string) => Promise<unknown>;
}): AgentSolveSlice {
  const { projectRef, attachments, refreshAfterMutation } = opts;
  // dev/63: the live solve's per-node overlay + its abort handle.
  const [solveProgress, setSolveProgress] = useState<ById<Record<string, string>>>({});
  const [solveErrors, setSolveErrors] = useState<ById<Record<string, string>>>({});
  const [solveRemedies, setSolveRemedies] = useState<ById<Record<string, AgentRemedy>>>({});
  const [solveWave, setSolveWave] = useState<ById<AgentSolveWave>>({});
  const [solveNotices, setSolveNotices] = useState<ById<Record<string, string>>>({});
  const [solvePass, setSolvePass] = useState<ById<number>>({});
  const [solveWaiting, setSolveWaiting] = useState<ById<AgentSolveWaiting>>({});
  const [solveEndedBy, setSolveEndedBy] = useState<ById<string>>({});
  // dev/115: the per-node Solve's narration, and the background jobs this
  // client is already attached to (never attach twice to one execution).
  const [solveNodeActivity, setSolveNodeActivity] = useState<ById<string>>({});
  const attachedJobsRef = useRef<Set<string>>(new Set());
  const solveAbortRef = useRef<Map<string, AbortController>>(new Map());

  // dev/115: ONE handler for the Solve stream, whether the batch was started
  // here or re-attached — node_started/node_result (dev/63) plus the verified
  // loop's rounds (node_round → generating, node_executed → verifying,
  // node_verdict → verified | fixing) so the pills say what is happening.
  const solveEventHandler = useCallback((attachmentId: string) => {
    const mark = (nodeId: string, status: string) =>
      setSolveProgress((prev) => ({ ...prev, [attachmentId]: { ...(prev[attachmentId] ?? {}), [nodeId]: status } }));
    /**
     * A run of *nodeId* the Solve's work caused: the node the Solve works on
     * is verifying; any other is a node upstream of it that its validation
     * runs again, which is not at work, so it stays as it was, whether this
     * Solve built it or never worked on it (the batched dev check of 11-30,
     * side finding 3). The stream names the node that ran, not the node the
     * Solve works on, so the one at work is the one this Solve's own events
     * left at work (`AT_WORK_RUNS`, what the Solve line counts).
     */
    const markRan = (nodeId: string) =>
      setSolveProgress((prev) => {
        const forAttachment = prev[attachmentId] ?? {};
        if (!AT_WORK_RUNS.has(forAttachment[nodeId] ?? "")) return prev;
        return { ...prev, [attachmentId]: { ...forAttachment, [nodeId]: "verifying" } };
      });
    /**
     * dev/137: drop what an earlier pass said about this node. dev/131 made
     * Solve a SESSION of passes, and these maps were only ever written — so
     * the owner's `7a27b702` showed every pill *solved* beside "not fixed
     * after 15 attempts …". Both lines were true of an earlier pass; the
     * event that supersedes a line is what removes it.
     */
    const forget = (nodeId: string) => {
      const drop = <T,>(prev: ById<Record<string, T>>) => {
        const forAttachment = prev[attachmentId];
        if (!forAttachment || !(nodeId in forAttachment)) return prev;
        return { ...prev, [attachmentId]: without(forAttachment, nodeId) };
      };
      setSolveErrors(drop);
      setSolveNotices(drop);
      setSolveRemedies(drop);
    };
    return (name: string, payload: Record<string, unknown>) => {
      // A change an agent made landed: a canvas no doc binds takes it.
      if (bridgeLandedChangeEvent(name, payload)) return;
      if (name === "solve_pass" || name === "solve_waiting") {
        // dev/131: the session keeps making passes; `waiting` names the nodes
        // it is blocked on, and a "dataset-selection" kind means the USER is
        // the blocker.
        if (typeof payload.pass === "number") {
          setSolvePass((prev) => ({ ...prev, [attachmentId]: payload.pass as number }));
        }
        setSolveWaiting((prev) => ({ ...prev, [attachmentId]: readWaiting(payload.waiting) }));
        setSolveEndedBy((prev) => without(prev, attachmentId));
        // dev/137: a node this pass will attempt again carries nothing from
        // the pass before it.
        if (Array.isArray(payload.targets)) {
          for (const target of payload.targets) {
            if (typeof target === "string") forget(target);
          }
        }
        return;
      }
      if (name === "solve_wave") {
        // dev/118 (DEC-075): the batch runs in topological waves.
        const wave = typeof payload.wave === "number" ? payload.wave : 0;
        const of = typeof payload.of === "number" ? payload.of : 0;
        const ids = Array.isArray(payload.nodeIds) ? payload.nodeIds.filter((x): x is string => typeof x === "string") : [];
        setSolveWave((prev) => ({ ...prev, [attachmentId]: { wave, of, nodeIds: ids } }));
        return;
      }
      const nodeId = typeof payload.nodeId === "string" ? payload.nodeId : null;
      if (!nodeId) return;
      if (name === "node_download") {
        // How far what the node reads has downloaded on its first use, on its
        // row of the plan's card while it does; nothing once that is over.
        const message = downloadLine(payload);
        setSolveNotices((prev) => {
          const forAttachment = prev[attachmentId] ?? {};
          if (message) return { ...prev, [attachmentId]: { ...forAttachment, [nodeId]: message } };
          return nodeId in forAttachment ? { ...prev, [attachmentId]: without(forAttachment, nodeId) } : prev;
        });
        return;
      }
      if (name === "node_started") mark(nodeId, "solving");
      else if (name === "node_round") mark(nodeId, "generating");
      else if (name === "node_executed") markRan(nodeId);
      else if (name === "node_verdict")
        mark(nodeId, payload.verdict === "pass" ? "verified" : payload.verdict === "fail" ? "fixing" : "solving");
      else if (name === "node_result") {
        const status = typeof payload.status === "string" ? payload.status : "failed";
        const verification = payload.verification as { status?: unknown; reason?: unknown } | undefined;
        const notExecutable = status === "solved" && verification?.status === "not-executable";
        // A chart's or a map's document its grammar validated is VALID.
        const documentValid = status === "solved" && verification?.status === "document-valid";
        // dev/118: a browser-rendered kind is WRITTEN, never "verified".
        mark(
          nodeId,
          notExecutable
            ? "written"
            : documentValid
              ? "valid"
              : status === "solved" && payload.verdict === "pass"
                ? "verified"
                : status,
        );
        // dev/137: this result is the node's current truth — whatever an
        // earlier pass said about it is gone before the new state is written.
        forget(nodeId);
        // Why a node is left pending or skipped, in the words its row says
        // after a reload too (the plan's ledger keeps the same reason): its
        // reason, or the error a sandbox outage leaves it pending with.
        const left = typeof payload.reason === "string" ? payload.reason : typeof payload.error === "string" ? payload.error : null;
        const notice =
          notExecutable && typeof verification?.reason === "string"
            ? verification.reason
            : (status === "pending" || status === "skipped") && left
              ? `${status}: ${left}`
              : null;
        if (notice) {
          setSolveNotices((prev) => ({ ...prev, [attachmentId]: { ...(prev[attachmentId] ?? {}), [nodeId]: notice } }));
        }
        if (typeof payload.error === "string" && payload.error) {
          const reason = payload.error;
          setSolveErrors((prev) => ({ ...prev, [attachmentId]: { ...(prev[attachmentId] ?? {}), [nodeId]: reason } }));
        }
        const remedy = payload.remedy;
        if (remedy && typeof remedy === "object" && typeof (remedy as { kind?: unknown }).kind === "string") {
          const typed = remedy as AgentRemedy;
          setSolveRemedies((prev) => ({ ...prev, [attachmentId]: { ...(prev[attachmentId] ?? {}), [nodeId]: typed } }));
        }
        if (payload.status === "solved" && typeof payload.content === "string") {
          notifyAgentCanvasMutation({
            kind: "node-content-applied",
            nodeId,
            content: payload.content,
            // The agent that wrote it, which the node's change is named after.
            ...(typeof payload.agent === "string" && payload.agent ? { agent: payload.agent } : {}),
          });
        }
      }
    };
  }, []);

  /** The live overlay is display-only: gone on the terminal event. So is what
   * the session waited on the person for, however it ended (finished,
   * stopped, out of time): its list, and its remedies that wait for a pick or
   * a search (`dataset-selection`). What still waits once it ended is the
   * plan's ledger's and the listing's to say (`waitsForYou`), which the
   * refresh after it reads. Kept past the end, they held back the nodes below
   * a loader built since, and the plan line named it as needing a source. A
   * key's remedy stays: its Add key is the fix. */
  const clearLiveOverlay = useCallback((attachmentId: string) => {
    solveAbortRef.current.delete(attachmentId);
    setSolveProgress((prev) => without(prev, attachmentId));
    setSolveWave((prev) => without(prev, attachmentId));
    setSolveWaiting((prev) => without(prev, attachmentId));
    setSolveRemedies((prev) => {
      const forAttachment = prev[attachmentId];
      if (!forAttachment || !Object.values(forAttachment).some((remedy) => remedy?.kind === "dataset-selection")) {
        return prev;
      }
      const kept = Object.fromEntries(
        Object.entries(forAttachment).filter(([, remedy]) => remedy?.kind !== "dataset-selection"),
      );
      return Object.keys(kept).length > 0 ? { ...prev, [attachmentId]: kept } : without(prev, attachmentId);
    });
  }, []);

  const solveAttachment = useCallback(
    async (attachmentId: string, nodeIds?: string[]) => {
      const pid = projectRef.current;
      if (!pid) throw new Error("no project");
      const controller = new AbortController();
      solveAbortRef.current.set(attachmentId, controller);
      // dev/106: a fresh batch starts with a clean reason slate.
      setSolveErrors((prev) => without(prev, attachmentId));
      setSolveNotices((prev) => without(prev, attachmentId));
      setSolveRemedies((prev) => without(prev, attachmentId));
      try {
        const result = await agentsApi.solveAttachmentStream(
          pid, attachmentId, solveEventHandler(attachmentId), nodeIds, controller.signal,
        );
        // dev/131: how the session ended, for the strip's one honest line.
        const endedBy = (result as { endedBy?: string } | undefined)?.endedBy;
        if (typeof endedBy === "string" && endedBy) {
          setSolveEndedBy((prev) => ({ ...prev, [attachmentId]: endedBy }));
        }
        // dev/137: a session that ended waits for nothing, however it ended
        // (`clearLiveOverlay`, below).
        return result;
      } finally {
        clearLiveOverlay(attachmentId);
        setSolvePass((prev) => without(prev, attachmentId));
        // The solve result turn + the builder session both refresh.
        await refreshAfterMutation(attachmentId);
      }
    },
    [projectRef, solveEventHandler, clearLiveOverlay, refreshAfterMutation],
  );

  const narrateNodeSolve = useCallback((attachmentId: string, line: string | null) => {
    setSolveNodeActivity((prev) => (line === null ? without(prev, attachmentId) : { ...prev, [attachmentId]: line }));
  }, []);

  // dev/115 (DEC-021 slice): re-attach to a running background Solve — the
  // batch kept going while the panel was closed or the page reloaded; the
  // stream replays what happened and tails the rest. One attach per
  // execution; the session refetch at the end is the truth.
  const attachSolveJob = useCallback(
    async (attachmentId: string) => {
      const pid = projectRef.current;
      if (!pid) return;
      const attachment = attachments.find((a) => a.attachmentId === attachmentId);
      const job = attachment?.liveJob;
      if (!job || job.status !== "running" || attachedJobsRef.current.has(job.executionId)) return;
      attachedJobsRef.current.add(job.executionId);
      const controller = new AbortController();
      solveAbortRef.current.set(attachmentId, controller);
      try {
        if (job.kind === "solve-batch") {
          const result = await agentsApi.attachJobStream(pid, attachmentId, solveEventHandler(attachmentId), controller.signal);
          // How the session ended, as the tab that started it reads it: the
          // line's words and its action after a Stop or a timeout. None for a
          // job that errored.
          const endedBy = (result as { endedBy?: unknown } | null)?.endedBy;
          if (typeof endedBy === "string" && endedBy) {
            setSolveEndedBy((prev) => ({ ...prev, [attachmentId]: endedBy }));
          }
        } else {
          await agentsApi.attachJobStream(
            pid, attachmentId,
            (name, payload) => {
              if (bridgeLandedChangeEvent(name, payload)) return;
              const round = typeof payload.round === "number" ? payload.round : null;
              const running = `Round ${round ?? ""}: running in the sandbox…`.replace("Round : ", "");
              const line =
                name === "generation_round" ? `Round ${round ?? "?"}: generating…`
                : name === "node_executed" ? running
                // How far what the node reads has downloaded on its first use.
                : name === "node_download" ? downloadLine(payload) ?? running
                : name === "round_verdict" ? `Round ${round ?? "?"}: ${payload.verdict === "pass" ? "passed" : "failed, fixing…"}`
                : null;
              if (line) narrateNodeSolve(attachmentId, line);
            },
            controller.signal,
          );
        }
      } catch {
        // A dropped re-attach is display-only; the job runs on the server.
      } finally {
        clearLiveOverlay(attachmentId);
        narrateNodeSolve(attachmentId, null);
        await refreshAfterMutation(attachmentId);
      }
    },
    [projectRef, attachments, solveEventHandler, clearLiveOverlay, narrateNodeSolve, refreshAfterMutation],
  );

  // dev/115 (Amendment A2): the per-node Solve from the node's own agent.
  const solveNode = useCallback(
    async (attachmentId: string, nodeId: string) => {
      const pid = projectRef.current;
      if (!pid) throw new Error("no project");
      narrateNodeSolve(attachmentId, "Starting: running the node's current code…");
      try {
        return await agentsApi.solveNodeStream(pid, attachmentId, nodeId, (name, payload) => {
          // Corrected code that passed landed as the agent's change.
          if (bridgeLandedChangeEvent(name, payload)) return;
          const round = typeof payload.round === "number" ? payload.round : null;
          const line =
            name === "generation_round"
              ? round === 1 ? "Round 1: running the current code…" : `Round ${round}: generating a fix…`
              : name === "node_executed" ? "Running in the sandbox…"
              // How far what the node reads has downloaded on its first use.
              : name === "node_download" ? downloadLine(payload) ?? "Running in the sandbox…"
              : name === "round_verdict"
                ? `Round ${round ?? "?"}: ${payload.verdict === "pass" ? "passed ✓" : payload.verdict === "fail" ? "failed, fixing…" : "not verified (the sandbox could not run code)"}`
                : null;
          if (line) narrateNodeSolve(attachmentId, line);
        });
      } finally {
        narrateNodeSolve(attachmentId, null);
        await refreshAfterMutation(attachmentId);
      }
    },
    [projectRef, narrateNodeSolve, refreshAfterMutation],
  );

  const cancelSolve = useCallback(async (attachmentId: string) => {
    const pid = projectRef.current;
    if (!pid) return;
    try {
      // The durable signal: the server stops dispatching at the next node
      // boundary; the stream then ends normally with `done.cancelled` — no
      // abort needed, so in-flight pills still resolve.
      await agentsApi.cancelSolve(pid, attachmentId);
    } catch {
      // No solve running (finished meanwhile) — fine. If the endpoint is
      // unreachable, at least stop listening: the server halts dispatch at
      // its next yield to the gone client.
      solveAbortRef.current.get(attachmentId)?.abort();
    }
  }, [projectRef]);

  return useMemo(
    () => ({
      solveAttachment, solveProgress, solveErrors, solveRemedies, solveWave, solveNotices, solvePass,
      solveWaiting, solveEndedBy, cancelSolve, solveNode, solveNodeActivity, attachSolveJob,
    }),
    [solveAttachment, solveProgress, solveErrors, solveRemedies, solveWave, solveNotices, solvePass,
     solveWaiting, solveEndedBy, cancelSolve, solveNode, solveNodeActivity, attachSolveJob],
  );
}
