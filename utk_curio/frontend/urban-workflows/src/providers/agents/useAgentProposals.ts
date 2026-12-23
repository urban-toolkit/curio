/**
 * An agent's changes and the installs a person reviews, from the client's side
 * (memo dev/142, F2: extracted from `AgentAttachmentsProvider`): an install's
 * apply and dismiss, a change's Undo, the dataset selection and the portal
 * import. An applied install and an Undo carry their mutation to the LIVE
 * canvas through the dev/48 §3.3 bridge: the server's answer is the only
 * payload source: and then refresh the transcript and the listing, which are
 * the truth. Why the server refused a card's Undo, Apply or Dismiss is kept
 * here, by chat and card (`refusals`), so the card says it across the reads
 * that draw it anew, until the user acts on it again, or while the card holds
 * the status it was refused on: someone else's action that moves it on (an
 * Undo, an Apply in another tab) leaves the reason nothing to say. The fixes
 * of a network of lines have an Undo and a status each, so the reasons for
 * theirs are kept by fix.
 */
import type { DatasetDiscoverySourceInput } from "../../services/datasetCatalog/datasetCatalogTypes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useFlowContext } from "../FlowProvider";
import { useOptionalToastContext } from "../ToastProvider";
import { notifyDatasetCatalogRefresh } from "../../services/datasetCatalog/datasetCatalogApi";
import { useDatasetCatalog } from "../../services/datasetCatalog/datasetCatalogHooks";
import { useDatasetImport } from "../../services/datasetCatalog/useDatasetImport";
import {
  agentsApi,
  fixCardId,
  isFixOf,
  notifyAgentCanvasMutation,
  notifyAgentCatalogRefresh,
  notifyAgentChangesLanded,
} from "../../services/agents";
import type {
  AgentApplyResult,
  AgentDatasetPick,
  AgentDatasetSelection,
  AgentNetworkFix,
  AgentSessionTurn,
  AgentUndoResult,
} from "../../services/agents/types";

export interface AgentProposalsSlice {
  applyProposal: (attachmentId: string, proposalId: string) => Promise<AgentApplyResult>;
  dismissProposal: (attachmentId: string, proposalId: string) => Promise<void>;
  /** Undo a change the attachment's agent made; rejects with the refusal
   * (who changed it after) when nothing was undone. A plan whose nodes people
   * typed into after it landed answers who typed where, still applied, until
   * asked again with *anyway*. *fix* undoes one fix of a network of lines,
   * by its number; without it they all go, but those the answer says stayed. */
  undoChange: (
    attachmentId: string,
    changeId: string,
    anyway?: boolean,
    fix?: number,
  ) => Promise<AgentUndoResult>;
  /** Record a pick on the node's Dataset Finder *attachmentId*, naming the
   * card it was made on (*discoveryId*) when the card has an id. */
  recordDatasetSelection: (
    attachmentId: string,
    picks: AgentDatasetPick[],
    discoveryId?: string,
  ) => Promise<AgentDatasetSelection>;
  /** `discoverySource` is where the file came from, recorded with it. */
  importDataset: (file: File, discoverySource?: DatasetDiscoverySourceInput) => Promise<string | null>;
  /** Why the server refused the last Undo, Apply or Dismiss of a card, by
   * chat and by the card's change or proposal id: its card says it, though a
   * read of the chat draws the card anew, until the user acts on it again,
   * and while the card holds the status it was refused on. A fix that was not
   * undone has its reason under its own id (`fixCardId`), by its own status. */
  refusals: Record<string, Record<string, string>>;
}

/** A refusal kept for a card, or for one fix of it: the server's reason, and
 * the status the chat read after it held of it (*on*), none when that read
 * found none. */
interface KeptRefusal {
  why: string;
  on?: string;
}

export function useAgentProposals(opts: {
  effectiveProjectId: string | null;
  projectRef: React.MutableRefObject<string | null>;
  refreshAfterMutation: (attachmentId: string) => Promise<AgentSessionTurn[] | null>;
  /** Each chat's turns as this tab holds them: what holds each card's status. */
  transcripts: Record<string, AgentSessionTurn[]>;
}): AgentProposalsSlice {
  const { effectiveProjectId, projectRef, refreshAfterMutation, transcripts } = opts;
  const transcriptsRef = useRef(transcripts);
  transcriptsRef.current = transcripts;
  // The canvas's doc as an Undo answers, which tells the others what the
  // Undo took out.
  const { dataflowDoc } = useFlowContext();
  const dataflowDocRef = useRef(dataflowDoc);
  dataflowDocRef.current = dataflowDoc;
  // dev/132: the toast is how the shared import reports itself; the provider
  // must still render where none is mounted (a test, an embedded surface).
  const toast = useOptionalToastContext();
  const showToast = useCallback(
    (message: string, kind: "success" | "warning" | "error") => {
      if (toast) toast.showToast(message, kind);
    },
    [toast],
  );
  // dev/132: the catalog hook is used for its import ONLY — `enabled: false`
  // fetches no listing here (the drawer and the catalog page own that).
  const datasetCatalog = useDatasetCatalog({ dataflowId: effectiveProjectId ?? undefined, enabled: false });
  const { importFile: importDatasetFile } = useDatasetImport({
    importDataset: datasetCatalog.importDataset,
    showToast,
  });
  const importDataset = useCallback(
    async (file: File, discoverySource?: DatasetDiscoverySourceInput) => {
      const imported = await importDatasetFile(file, discoverySource ? { discoverySource } : undefined);
      const id = (imported as { id?: string } | null | undefined)?.id;
      return typeof id === "string" && id ? id : null;
    },
    [importDatasetFile],
  );

  const [kept, setKept] = useState<Record<string, Record<string, KeptRefusal>>>({});
  // Another dataflow's cards are not this one's.
  useEffect(() => setKept({}), [effectiveProjectId]);
  // What each card says: the reason kept for it while the chat holds the card
  // on the status it was refused on. Once someone else's action moved the
  // card on, or the chat holds it no more (a clear), the reason goes: a
  // card's status moves on, never back.
  const refusals = useMemo(() => {
    const said: Record<string, Record<string, string>> = {};
    for (const [attachmentId, cards] of Object.entries(kept)) {
      for (const [cardId, refusal] of Object.entries(cards)) {
        if (refusal.on !== undefined && statusOfCard(transcripts[attachmentId], cardId) === refusal.on) {
          (said[attachmentId] ??= {})[cardId] = refusal.why;
        }
      }
    }
    return said;
  }, [kept, transcripts]);
  /** Act on the card *cardId* of *attachmentId*'s chat with *request*: the
   * reason the server refused its last action goes as the user acts again;
   * whatever the answer, the chat and the listing are read again after it
   * and waited for, so the card never offers its action again on its old
   * status; a refusal's reason, the server's words, is kept for the card,
   * which a read may draw anew, before the refusal reaches it, with the
   * status the read after it holds of the card (the chat as the tab holds it
   * when that read failed). With *fix*, the action is that fix's: its reason
   * goes and is kept, and the other fixes' stay; an action on the whole card
   * is one on each of its fixes. *request* is handed `stayed`, for what a
   * request that succeeded left as it was, by its id, with why. */
  const actOnCard = useCallback(
    async <T,>(
      attachmentId: string,
      cardId: string,
      request: (stayed: (id: string, why: string) => void) => Promise<T>,
      fix?: number,
    ): Promise<T> => {
      const actedOn = fix === undefined ? cardId : fixCardId(cardId, fix);
      const goes = (id: string) => id === cardId || id === actedOn || (fix === undefined && isFixOf(id, cardId));
      setKept((prev) => {
        const cards = Object.entries(prev[attachmentId] ?? {});
        const rest = cards.filter(([id]) => !goes(id));
        return rest.length === cards.length ? prev : { ...prev, [attachmentId]: Object.fromEntries(rest) };
      });
      const whys: Record<string, string> = {};
      try {
        return await request((id, why) => {
          whys[id] = why;
        });
      } catch (e) {
        if (e instanceof Error && e.message) whys[actedOn] = e.message;
        throw e;
      } finally {
        const read = await refreshAfterMutation(attachmentId);
        const said = Object.entries(whys);
        if (said.length > 0) {
          const turns = read ?? transcriptsRef.current[attachmentId];
          const refused = Object.fromEntries(said.map(([id, why]) => [id, { why, on: statusOfCard(turns, id) }]));
          setKept((prev) => ({ ...prev, [attachmentId]: { ...prev[attachmentId], ...refused } }));
        }
      }
    },
    [refreshAfterMutation],
  );

  const applyProposal = useCallback(
    async (attachmentId: string, proposalId: string) => {
      const pid = projectRef.current;
      if (!pid) throw new Error("no project");
      // Success appends the result turn + statuses; a 409 marked it stale:
      // either way the transcript and listing are the truth.
      return actOnCard(attachmentId, proposalId, async () => {
        const result = await agentsApi.applyProposal(pid, attachmentId, proposalId);
        bridgeApplyResult(proposalId, result);
        // dev/106: a reviewed project.install landed a template (and its
        // required closure) in the lockfile: the AGENTS palette repaints.
        if (result.installedCoord) notifyAgentCatalogRefresh();
        // A dataset it brought into the Data Catalog, or into this dataflow:
        // every list of them reads again, as after the page's own adds, so
        // none stays without what the chat says is there.
        if (result.datasetId || result.installedDataset) notifyDatasetCatalogRefresh();
        return result;
      });
    },
    [projectRef, actOnCard],
  );

  const dismissProposal = useCallback(
    async (attachmentId: string, proposalId: string) => {
      const pid = projectRef.current;
      if (!pid) throw new Error("no project");
      await actOnCard(attachmentId, proposalId, () => agentsApi.dismissProposal(pid, attachmentId, proposalId));
    },
    [projectRef, actOnCard],
  );

  const undoChange = useCallback(
    async (attachmentId: string, changeId: string, ...how: [anyway?: boolean, fix?: number]) => {
      const pid = projectRef.current;
      if (!pid) throw new Error("no project");
      const [, fix] = how;
      // Undone, the card says so; refused, nothing changed, and the card
      // says why; asked first, nothing changed, and the card asks. An Undo
      // of a network's fixes that left some took the others out all the same.
      return actOnCard(attachmentId, changeId, async (stayed) => {
        const result = await agentsApi.undoChange(pid, attachmentId, changeId, ...how);
        for (const { n, message } of result.kept ?? []) stayed(fixCardId(changeId, n), message);
        if (result.status !== "undone" && !result.network) return result;
        // The nodes the Undo took out are this tab's removal: a tab that was
        // editing one says who removed it.
        const removed = (Array.isArray(result.canvas) ? result.canvas : []).flatMap((mutation) =>
          "removedNodeIds" in mutation && Array.isArray(mutation.removedNodeIds) ? mutation.removedNodeIds : [],
        );
        if (removed.length > 0) dataflowDocRef.current?.noteRemoval(removed);
        // The server put it back in the dataflow's doc; a canvas no doc
        // binds takes the same mutations here. The Undo is this tab's, so
        // the widget values it puts back run here, as a value set here does,
        // and its mutations say it is the Undo's (`undone`): an agent's
        // selection taken off names the change as its apply did.
        notifyAgentChangesLanded(result.canvas, true, true);
        return result;
      }, fix);
    },
    [projectRef, actOnCard],
  );

  const recordDatasetSelection = useCallback(
    async (attachmentId: string, picks: AgentDatasetPick[], discoveryId?: string) => {
      const pid = projectRef.current;
      if (!pid) throw new Error("no project");
      try {
        return await (discoveryId
          ? agentsApi.recordDatasetSelection(pid, attachmentId, picks, discoveryId)
          : agentsApi.recordDatasetSelection(pid, attachmentId, picks));
      } finally {
        // The record lives on the attachment and the confirmation is logged
        // as a turn: refresh both, exactly as an apply does.
        await refreshAfterMutation(attachmentId);
      }
    },
    [projectRef, refreshAfterMutation],
  );

  return useMemo(
    () => ({ applyProposal, dismissProposal, undoChange, recordDatasetSelection, importDataset, refusals }),
    [applyProposal, dismissProposal, undoChange, recordDatasetSelection, importDataset, refusals],
  );
}

/** The status *turns* hold of the card *cardId*, a change's, an install's or
 * a fix's of a change (`fixCardId`); none when they hold no such card. */
function statusOfCard(turns: AgentSessionTurn[] | null | undefined, cardId: string): string | undefined {
  let status: string | undefined;
  for (const turn of turns ?? []) {
    for (const part of turn.content ?? []) {
      const card = part as {
        type: string;
        changeId?: string;
        proposalId?: string;
        status?: string;
        network?: { fixes?: AgentNetworkFix[] };
      };
      const id = card.type === "change" ? card.changeId : card.type === "proposal" ? card.proposalId : undefined;
      if (id === undefined) continue;
      if (id === cardId) status = card.status;
      const fix = card.network?.fixes?.find(({ n }) => fixCardId(id, n) === cardId);
      if (fix) status = fix.status;
    }
  }
  return status;
}

/** The apply→canvas bridge (dev/48 §3.3): the saved spec was mutated; carry
 * the same mutation to the LIVE canvas in this user action so the next save
 * can't clobber it. An applied package (dev/89), or a package's install that
 * placed notes, refreshes the package registry BEFORE painting its nodes. */
function bridgeApplyResult(proposalId: string, result: AgentApplyResult): void {
  if (result.requiresRegistryRefresh && result.installedPackage) {
    notifyAgentCanvasMutation({
      kind: "package-nodes-created",
      artifactDigest: proposalId,
      packageDir: result.installedPackage.dirName,
      nodes: result.createdNodes ?? [],
    });
  }
}
