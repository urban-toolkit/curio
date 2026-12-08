import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { attachmentDisplayName, type AgentAttachment } from "../../../services/agents";
import {
  agentCategoryIcon,
  agentCategoryKey,
} from "../../menus/nodes/agentsPalette/agentCategoryStyle";
import styles from "./AgentAvatarBadge.module.css";

/** The class that tints an agent's chip in its category's color: its badge's,
 *  and its chip's among the people in the canvas's dock. */
export function agentTint(category: string | null | undefined): string {
  return styles[`tint_${agentCategoryKey(category)}` as keyof typeof styles];
}

/**
 * What an agent at work is doing, for its running dot, or null while it is not
 * at work: *atWork*, its chip's words while it is in the dataflow's room, else
 * its Solve running in the background (dev/115; opening the chat re-attaches).
 * Its badge, its chip in the dock and its entry in the chat's rail all ask
 * this.
 */
export function workingText(attachment: AgentAttachment, atWork: string | null = null): string | null {
  return atWork
    ?? (attachment.liveJob?.status === "running"
      ? `${attachmentDisplayName(attachment)} is solving in the background`
      : null);
}

/** What an agent can wait for you to do, as the listing says: pick a node's
 *  source on its card (`waitsForYou`), or, the node's Dataset Finder having
 *  found no usable source, ask it for another search or add a dataset
 *  (`waitsForSearch`). */
export type YourWait = "pick" | "search";

/** What each wait asks of you, after "waits for you to". */
const WAIT_ASKS: Record<YourWait, string> = {
  pick: "pick a source",
  search: "ask for another search or add a dataset",
};

/** What *attachment*'s agent waits for you to do, as the listing says, a
 * pick before a search: a node's Dataset Finder, and every agent whose chat
 * asked for that node's source. The one reading its badge, its chip in the
 * dock, its entry in the chat's rail and a node's badges show the waiting dot
 * by, and name the wait by (`waitWords`). */
export function yourWaitsOf(attachment: AgentAttachment): YourWait[] {
  const waits: YourWait[] = [];
  if ((attachment.waitsForYou ?? []).length > 0) waits.push("pick");
  if ((attachment.waitsForSearch ?? []).length > 0) waits.push("search");
  return waits;
}

/** Whether *attachment*'s agent waits for you, either way (`yourWaitsOf`). */
export function waitsForYou(attachment: AgentAttachment): boolean {
  return yourWaitsOf(attachment).length > 0;
}

/** What *waits* ask of you, after an agent's name: "waits for you to pick a
 * source", "waits for you to ask for another search or add a dataset", or
 * both; null for none. */
export function waitWords(waits: readonly YourWait[]): string | null {
  return waits.length > 0 ? `waits for you to ${waits.map((wait) => WAIT_ASKS[wait]).join(", and to ")}` : null;
}

/**
 * What an agent's chip holds: its category's glyph, not the generic robot
 * (several agents can be attached to one canvas, and on the canvas the badge
 * is all there is to tell them apart), while it works the running dot, which
 * *working* labels, and while it waits for you (*waits*) the waiting dot, in
 * the running dot's corner, which moves aside for it, named by what it waits
 * for you to do.
 */
export function AgentGlyph({
  category,
  working,
  waits = [],
}: {
  category: string | null | undefined;
  working: string | null;
  waits?: readonly YourWait[];
}) {
  const waiting = waitWords(waits);
  return (
    <>
      <FontAwesomeIcon icon={agentCategoryIcon(category)} className={styles.icon} />
      {working ? (
        <span
          className={waiting ? `${styles.runningDot} ${styles.runningDotAside}` : styles.runningDot}
          role="img"
          aria-label={working}
        />
      ) : null}
      {waiting ? (
        <span className={styles.waitingDot} role="img" aria-label={`${waiting.charAt(0).toUpperCase()}${waiting.slice(1)}`} />
      ) : null}
    </>
  );
}

/**
 * A single attached-agent avatar: a category-tinted robot chip that opens the
 * agent's chat on click and detaches via a hover ✕. Shared by the node badges
 * and the canvas dock so both render identically (per the concept). Its name
 * is the badge's tooltip, the one Curio tooltip, the same size at any zoom; the
 * ✕'s own tooltip says Detach and that name, as its accessible name does.
 *
 * While the agent is at work in the dataflow's room (`atWork`, what its chip
 * among the people says), the tooltip says what it is doing and the running
 * dot shows, as on its chip in the row: a canvas agent keeps this one chip.
 * While it waits for you (`yourWaitsOf`), to pick a node's source or to ask
 * for another search, the waiting dot shows, and its name and tooltip say
 * which wait it is.
 */
export const AgentAvatarBadge: React.FC<{
  attachment: AgentAttachment;
  active: boolean;
  onOpen: () => void;
  onDetach: () => void;
  /** What the agent at work is doing, "Dataflow Builder (asked by Ana),
   *  using catalogs"; null while it is not at work. */
  atWork?: string | null;
}> = ({ attachment, active, onOpen, onDetach, atWork = null }) => {
  // "<name>: <title>" once the conversation is titled (memo dev/25), so
  // multiple instances of the same template stay distinguishable.
  const displayName = attachmentDisplayName(attachment);
  // dev/115 (docs/11:178): the dock's running dot, while this agent's Solve
  // runs in the background, or while the agent is at work in the room.
  const working = workingText(attachment, atWork);
  const waits = yourWaitsOf(attachment);
  const waiting = waitWords(waits);
  return (
    <div
      className={`${styles.badge} ${active ? styles.badgeActive : ""}`}
      data-tooltip={atWork ?? (waiting ? `${displayName} ${waiting}` : displayName)}
      data-agent-at-work={atWork ? "true" : undefined}
    >
      <button
        type="button"
        className={`${styles.avatar} ${agentTint(attachment.category)}`}
        aria-label={`Open chat with ${displayName}${waiting ? `, ${waiting}` : ""}`}
        onClick={(e) => {
          e.stopPropagation();
          onOpen();
        }}
      >
        <AgentGlyph category={attachment.category} working={working} waits={waits} />
      </button>
      <button
        type="button"
        className={styles.detach}
        aria-label={`Detach ${displayName}`}
        data-tooltip={`Detach ${displayName}`}
        onClick={(e) => {
          e.stopPropagation();
          onDetach();
        }}
      >
        ✕
      </button>
    </div>
  );
};
