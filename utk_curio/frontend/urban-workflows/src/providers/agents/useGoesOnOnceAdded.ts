/**
 * The plan an invited editor's pick waited on goes on once the dataflow's
 * owner added the dataset he picked, from his tab, as after a direct pick.
 * Her Apply ends the wait and starts no build: it approves adding the
 * dataset, not spending a build. The node's Dataset Finder's record says who
 * picked (`pickedBy`) and keeps how the plan goes on (`goesOn`, the
 * `plan-waiting` answer a direct pick gives) until the plan goes on; the tab
 * of the account that picked takes it (`claimGoesOn`) and goes on with it
 * through the pick's own switch (`goOnWithThePlan`). Another tab of his that
 * asks moments after one took it is told when to ask again (`retryAfterS`),
 * and asks then: if the first tab was reloaded before it started the run,
 * this one takes it. A tab of his opened later, after one closed during the
 * wait, takes it then. The owner's tab takes nothing. A start the server
 * refused gives the go-on back (`claimGoesOn` with why), so no tab starts it
 * again unasked, and the toast's button starts it again; outside a plan, a
 * builder that could not start is said, with the control that builds it.
 */
import { useEffect, useRef, useState } from "react";

import { useOptionalToastContext } from "../ToastProvider";
import { useUserContext } from "../userContext";
import { agentsApi, type AgentAttachment } from "../../services/agents";
import { goOnWithThePlan, type PlanRuns } from "./usePickGoesOn";

/** What the server answers when the loader's builder, which a go-on outside
 * a plan starts, could not start. */
const COULD_NOT_START = new Set(["skipped", "no-builder", "manual-download"]);

/** How many times a tab asks again for a go-on whose run settled with it
 * still waiting (a Step that acted on another node, a start the plan was busy
 * for): each ask the server answers, or tells when to ask again. */
const MAX_RETAKES = 4;

export function useGoesOnOnceAdded(opts: {
  projectRef: { readonly current: string | null };
  attachments: readonly AgentAttachment[];
} & PlanRuns): void {
  const { projectRef, attachments, runSimulation, validateNode } = opts;
  const { user } = useUserContext();
  const me = user?.id != null ? String(user.id) : null;
  const toast = useOptionalToastContext();
  // Each go-on this tab asked for, by its dataflow, its Finder and the
  // record's time: a listing read again asks nothing twice.
  const asked = useRef(new Set<string>());
  // The asks again the server told this tab to make, and a count that makes
  // the listing's go-ons be read again when one is due.
  const later = useRef(new Set<ReturnType<typeof setTimeout>>());
  const [again, setAgain] = useState(0);
  // How many times this tab asked again for each go-on after its run settled.
  const retaken = useRef(new Map<string, number>());

  useEffect(() => {
    const pending = later.current;
    return () => pending.forEach(clearTimeout);
  }, []);

  useEffect(() => {
    const projectId = projectRef.current;
    if (!me || !projectId) return;
    for (const attachment of attachments) {
      const record = attachment.sourceRecord;
      if (!record?.goesOn || record.pickedBy !== me) continue;
      const key = `${projectId}:${attachment.attachmentId}:${record.recordedAt ?? ""}`;
      if (asked.current.has(key)) continue;
      asked.current.add(key);
      const finder = attachment.attachmentId;
      agentsApi
        .claimGoesOn(projectId, finder)
        .then((answer) => {
          const delegated = answer?.delegated;
          if (!delegated && answer?.retryAfterS) {
            // Another tab of his took it moments ago, and starts it: asked
            // again then, it is this tab's if that one went first.
            const timer = setTimeout(() => {
              later.current.delete(timer);
              asked.current.delete(key);
              setAgain((count) => count + 1);
            }, answer.retryAfterS * 1000);
            later.current.add(timer);
            return;
          }
          if (delegated && COULD_NOT_START.has(String(delegated.status))) {
            // Outside a plan, the loader's builder could not start: what the
            // record says of it, with what to do next.
            toast?.showToast(
              delegated.said ??
                `The loader's builder could not start: ${String(delegated.reason ?? "").replace(/\.$/, "")}. ` +
                  "Solve this node, in its Node Builder's chat, builds it once that is settled.",
              "error",
            );
            return;
          }
          // A start the server refused for good gives the go-on back, naming
          // the take it answers, which no tab then starts again unasked.
          const taken = delegated?.claimedAt;
          const started = goOnWithThePlan(delegated, { runSimulation, validateNode }, toast, (why) => {
            const report = taken === undefined
              ? agentsApi.claimGoesOn(projectId, finder, why)
              : agentsApi.claimGoesOn(projectId, finder, why, taken);
            void report.catch(() => undefined);
          });
          // A Step acts on one node, in plan order, and a start the plan was
          // busy for started nothing: either may leave the go-on waiting, so
          // the tab asks again once that settles, a few times at most.
          void started?.then(({ busy }) => {
            if (!busy && delegated?.continueWith !== "step") return;
            const tries = (retaken.current.get(key) ?? 0) + 1;
            retaken.current.set(key, tries);
            if (tries > MAX_RETAKES) return;
            asked.current.delete(key);
            setAgain((count) => count + 1);
          });
        })
        .catch(() => {
          // Not taken: the next listing asks again.
          asked.current.delete(key);
        });
    }
  }, [attachments, me, projectRef, runSimulation, validateNode, toast, again]);
}
