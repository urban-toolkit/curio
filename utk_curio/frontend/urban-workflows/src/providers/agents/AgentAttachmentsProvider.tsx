import React, { createContext, useCallback, useContext, useEffect, useMemo } from "react";

import { agentsApi, useAgentAttachments, type AgentAttachmentsState } from "../../services/agents";
import { chatsByTarget, noteChatsOnCanvas } from "../../services/agents/chatsOnCanvas";
import { useAgentsDataflowId } from "./useAgentsDataflowId";
import { usePictureAnswers } from "./usePictureAnswers";
import { useAgentSession, type AgentSessionSlice } from "./useAgentSession";
import { useAgentProposals, type AgentProposalsSlice } from "./useAgentProposals";
import { useAgentSolve, type AgentSolveSlice } from "./useAgentSolve";
import { useAgentSimulation, type AgentSimulationSlice } from "./useAgentSimulation";
import { useAgentNodeRuns, type AgentNodeRunsSlice } from "./useAgentNodeRuns";
import { useAttachmentsInTheRoom } from "./useAttachmentsInTheRoom";
import { usePickGoesOn } from "./usePickGoesOn";

/**
 * One source of truth for a project's agent attachments, shared by the canvas
 * dock (canvas-target agents) and the per-node badges (node-target agents) so
 * the two views stay in sync and the list is fetched once. Also owns which
 * attachment's chat panel is open and the per-attachment chat transcripts —
 * a read-through cache over the server-persisted session (memo dev/20), so
 * closing/reopening a chat (and reloading the page) restores the conversation.
 *
 * Since memo dev/142 (F2) the provider COMPOSES five hooks, one per concern —
 * `useAgentSession` (chat, transcripts, the streamed send and its run status),
 * `useAgentProposals` (an install's review, a change's Undo, the canvas bridge),
 * `useAgentSolve` (the batch, the per-node Solve, the job re-attach),
 * `useAgentSimulation`, `useAgentNodeRuns` — and the context value keeps every
 * key it had, so no consumer changed. The list is read again whenever the
 * room says someone attached an agent, took one off or changed one
 * (`useAttachmentsInTheRoom`).
 */
export interface AgentAttachmentsContextValue
  extends AgentAttachmentsState,
    Omit<AgentSessionSlice, "setSelectedId" | "projectRef" | "refreshAfterMutation">,
    AgentProposalsSlice,
    AgentSolveSlice,
    AgentSimulationSlice,
    AgentNodeRunsSlice {
  closeChat: () => void;
  /** An editor the owner invited drives the agents here: an install a
   * proposal makes waits for the owner's review (`agentsOnCanvas`). */
  installsWaitForOwner?: boolean;
  /** The dataflow these agents work on (`useAgentsDataflowId`), or null when
   * the hook is disabled or there is none. */
  dataflowId?: string | null;
  /** A picture a turn of *attachmentId*'s chat saw (view.picture), for
   * whoever asked for it alone: it fails with status 403 for anyone else, and
   * 404 once the picture is no longer kept. */
  readPicture?: (attachmentId: string, pictureId: string) => Promise<Blob>;
}

const AgentAttachmentsContext = createContext<AgentAttachmentsContextValue | null>(null);

export const AgentAttachmentsProvider: React.FC<{
  /** When false (a watcher's read-only view) the hook is disabled and no
   * attachments are fetched. */
  enabled?: boolean;
  /** An invited editor's canvas: an install waits for the owner's review. */
  installsWaitForOwner?: boolean;
  children: React.ReactNode;
}> = ({ enabled = true, installsWaitForOwner = false, children }) => {
  // The dataflow whose agents this canvas drives: on an invited editor's
  // canvas, the one its link opened, since the flow state names none there.
  const dataflowId = useAgentsDataflowId();
  const effectiveProjectId = enabled ? dataflowId : null;
  const state = useAgentAttachments(effectiveProjectId);
  useAttachmentsInTheRoom(effectiveProjectId, state.reload);
  const session = useAgentSession(effectiveProjectId, state);
  const { projectRef, refreshAfterMutation, setSelectedId, ...sessionValue } = session;
  // The canvas asks before it deletes a node that takes a chat along.
  useEffect(
    () => noteChatsOnCanvas(chatsByTarget(state.attachments, session.transcripts)),
    [state.attachments, session.transcripts],
  );
  useEffect(() => () => noteChatsOnCanvas(), []);
  // The pictures the turns ask of this account's tabs, drawn and sent from
  // here, whichever chat is open.
  usePictureAnswers(effectiveProjectId);
  const readPicture = useCallback(
    (attachmentId: string, pictureId: string) => {
      const pid = projectRef.current;
      return pid ? agentsApi.readPicture(pid, attachmentId, pictureId) : Promise.reject(new Error("no project"));
    },
    [projectRef],
  );
  const proposals = useAgentProposals({
    effectiveProjectId, projectRef, refreshAfterMutation, transcripts: session.transcripts,
  });
  const solve = useAgentSolve({ projectRef, attachments: state.attachments, refreshAfterMutation });
  const simulation = useAgentSimulation({ projectRef, refreshAfterMutation });
  const nodeRuns = useAgentNodeRuns({ projectRef, refreshAfterMutation });
  // A pick on a node's candidates card: the chat that asked reads its Source
  // recorded turn, and the plan that waited for the node goes on by itself.
  const recordDatasetSelection = usePickGoesOn({
    recordDatasetSelection: proposals.recordDatasetSelection,
    refreshAfterMutation,
    runSimulation: simulation.runSimulation,
    validateNode: nodeRuns.validateNode,
  });

  // Opening a chat whose attachment carries a running job re-attaches to it.
  const { selectedId } = session;
  const { attachSolveJob } = solve;
  useEffect(() => {
    if (!selectedId) return;
    const attachment = state.attachments.find((a) => a.attachmentId === selectedId);
    if (attachment?.liveJob?.status === "running") void attachSolveJob(selectedId);
  }, [selectedId, state.attachments, attachSolveJob]);

  const value = useMemo<AgentAttachmentsContextValue>(
    () => ({
      ...state,
      ...sessionValue,
      closeChat: () => setSelectedId(null),
      ...proposals,
      recordDatasetSelection,
      ...solve,
      ...simulation,
      ...nodeRuns,
      installsWaitForOwner,
      dataflowId: effectiveProjectId,
      readPicture,
    }),
    // `sessionValue` is a rest of `session`, whose identity already tracks its fields.
    [state, session, setSelectedId, proposals, recordDatasetSelection, solve, simulation, nodeRuns,
     installsWaitForOwner, effectiveProjectId, readPicture],
  );

  return <AgentAttachmentsContext.Provider value={value}>{children}</AgentAttachmentsContext.Provider>;
};

/** Context accessor that returns null outside a provider (node components may
 * render in ReactFlow surfaces that have no attachments provider). */
export function useAgentAttachmentsContext(): AgentAttachmentsContextValue | null {
  return useContext(AgentAttachmentsContext);
}
