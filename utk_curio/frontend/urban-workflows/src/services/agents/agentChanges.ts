/**
 * What the cards of an agent's work ask of it: whether it lands at once as the
 * agent's change, with its Undo (`proposals/changes.py` on the server), and the
 * id a fix of a change goes by.
 */
import { installsIntoAccount } from "./agentEditors";

/** Whether the work of *tool* lands as the agent's change: that of any tool but
 * the installs a person reviews, into the owner's account
 * (`contracts/agentInstalls.json`) or, `project.install`, into the dataflow. A
 * review of one was saved before agents changed the dataflow directly and can
 * no longer be applied: its card says so and offers Dismiss alone, and the
 * server refuses its Apply. */
export function landsAsAChange(tool: string | null | undefined): boolean {
  return typeof tool === "string" && !installsIntoAccount(tool) && tool !== "project.install";
}

/** The id the fix *n* of the change *changeId* goes by where a chat keeps
 * what the server said of a card: a row of its card, with an Undo of its own. */
export function fixCardId(changeId: string, n: number): string {
  return `${changeId}#${n}`;
}

/** Whether *cardId* is that of a fix of the change *changeId*. */
export function isFixOf(cardId: string, changeId: string): boolean {
  return cardId.startsWith(`${changeId}#`);
}
