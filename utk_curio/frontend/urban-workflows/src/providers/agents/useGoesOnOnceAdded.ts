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
 * wait, takes it then. The owner's tab takes nothing.
 */
import { useEffect, useRef, useState } from "react";

import { useOptionalToastContext } from "../ToastProvider";
import { useUserContext } from "../userContext";
import { agentsApi, type AgentAttachment } from "../../services/agents";
import { goOnWithThePlan, type PlanRuns } from "./usePickGoesOn";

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
      agentsApi
        .claimGoesOn(projectId, attachment.attachmentId)
        .then((answer) => {
          if (!answer?.delegated && answer?.retryAfterS) {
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
          goOnWithThePlan(answer?.delegated, { runSimulation, validateNode }, toast);
        })
        .catch(() => {
          // Not taken: the next listing asks again.
          asked.current.delete(key);
        });
    }
  }, [attachments, me, projectRef, runSimulation, validateNode, toast, again]);
}
