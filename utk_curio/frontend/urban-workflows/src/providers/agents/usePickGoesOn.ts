/**
 * The user's pick on a node's candidates card, from the client's side: the
 * pick is recorded on the node's Dataset Finder (`useAgentProposals`), naming
 * the card it was made on, then every chat that asked for the candidates is
 * read again, since each says the source is recorded too, and the plan that
 * waited for the node goes on by itself, as the pick's `plan-waiting` answer
 * says, as the user was going: with its Build & validate after a Build &
 * validate, with one Step after a Step, else with the plan row's Solve that
 * left the node waiting. A build running now builds the node itself, and a
 * pick no plan waited on starts nothing more here (the server starts the
 * node's builder).
 */
import { useCallback } from "react";

import { useOptionalToastContext } from "../ToastProvider";
import type { AgentDatasetPick, AgentDatasetSelection } from "../../services/agents/types";

/** What goes on with a plan: its Build & validate or one Step, and a plan
 * row's Solve, each started from this tab. */
export interface PlanRuns {
  runSimulation: (attachmentId: string, mode: "step" | "auto") => Promise<unknown>;
  validateNode: (attachmentId: string, target: { ref?: string }) => Promise<unknown>;
}

/** The control on the plan's line each way of going on is, which a toast
 * offers when the start was refused. */
const ITS_CONTROL = { build: "Build & validate plan", step: "Step", node: "Solve" } as const;

/**
 * The plan that waited for a node goes on from this tab, as a `plan-waiting`
 * answer says (*delegated*: a direct pick's, or the one the owner's Apply of
 * an editor's pick kept for the tab of the editor who picked,
 * `useGoesOnOnceAdded`): with its Build & validate (`build`), with one Step
 * (`step`), or with the plan row's Solve (`node`) for its ref. A build
 * running now builds the node itself, and any other answer starts nothing.
 * A start the server refused for good is said in a toast, whose button
 * starts the run again, as the plan line's own does; *onFailed* hears why, so
 * the tab of a kept go-on gives it back and no tab starts the run again
 * unasked. A start refused only because the plan runs something now (the
 * answer's `busy`) is no failure: nothing is said, and the go-on's tab asks
 * again once the run it started settles (the promise this returns; null when
 * nothing started), as `useGoesOnOnceAdded` does.
 */
export function goOnWithThePlan(
  delegated: AgentDatasetSelection["delegated"] | null | undefined,
  runs: PlanRuns,
  toast: ReturnType<typeof useOptionalToastContext>,
  onFailed?: (why: string) => void,
): Promise<{ busy: boolean }> | null {
  if (delegated?.status !== "plan-waiting" || !delegated.attachmentId || delegated.running) return null;
  const planAgent = delegated.attachmentId;
  const way = delegated.continueWith;
  const start = (): Promise<unknown> | null =>
    way === "build"
      ? runs.runSimulation(planAgent, "auto")
      : way === "step"
        ? runs.runSimulation(planAgent, "step")
        : way === "node" && delegated.ref
          ? runs.validateNode(planAgent, { ref: delegated.ref })
          : null;
  const said = (e: unknown): { busy: boolean } => {
    if ((e as { body?: { busy?: boolean } } | null)?.body?.busy) return { busy: true };
    const why = e instanceof Error ? e.message : String(e);
    onFailed?.(why);
    toast?.showToast(`The plan could not go on with the source: ${why}`, "error", {
      action: way ? { label: ITS_CONTROL[way], onClick: () => void start()?.catch(said) } : undefined,
    });
    return { busy: false };
  };
  return start()?.then(() => ({ busy: false }), said) ?? null;
}

export function usePickGoesOn(opts: {
  recordDatasetSelection: (
    attachmentId: string,
    picks: AgentDatasetPick[],
    discoveryId?: string,
  ) => Promise<AgentDatasetSelection>;
  refreshAfterMutation: (attachmentId: string) => Promise<unknown>;
  runSimulation: (attachmentId: string, mode: "step" | "auto") => Promise<unknown>;
  validateNode: (attachmentId: string, target: { ref?: string }) => Promise<unknown>;
}): (attachmentId: string, picks: AgentDatasetPick[], discoveryId?: string) => Promise<AgentDatasetSelection> {
  const { recordDatasetSelection, refreshAfterMutation, runSimulation, validateNode } = opts;
  // The toast says why a plan could not go on; the provider still renders
  // where none is mounted (a test, an embedded surface).
  const toast = useOptionalToastContext();

  return useCallback(
    async (attachmentId: string, picks: AgentDatasetPick[], discoveryId?: string) => {
      const selection = await (discoveryId
        ? recordDatasetSelection(attachmentId, picks, discoveryId)
        : recordDatasetSelection(attachmentId, picks));
      // Every chat that asked holds the same card and its Source recorded turn.
      const askers = selection.askers?.length ? selection.askers : selection.askedBy ? [selection.askedBy] : [];
      for (const asker of askers) {
        if (asker !== attachmentId) void refreshAfterMutation(asker).catch(() => undefined);
      }
      goOnWithThePlan(selection.delegated, { runSimulation, validateNode }, toast);
      return selection;
    },
    [recordDatasetSelection, refreshAfterMutation, runSimulation, validateNode, toast],
  );
}
