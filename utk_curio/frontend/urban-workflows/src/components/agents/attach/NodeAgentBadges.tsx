import React from "react";
import { useAgentAttachmentsContext } from "../../../providers/agents";
import { agentSelectionEntries } from "../../../utils/references/agentSelections";
import { AgentAvatarBadge, waitsForYou } from "./AgentAvatarBadge";
import { AgentSelectionBadge } from "./AgentSelectionBadge";
import styles from "./NodeAgentBadges.module.css";

/**
 * Agent avatars for the agents attached to *this* node, rendered at the node's
 * bottom edge (per the concept). Each avatar opens the agent's chat; a hover ✕
 * detaches it. An agent that waits for you, to pick the node's source or to
 * ask for another search (`waitsForYou`), its Dataset Finder or the Node
 * Builder whose Solve asked for its source, has the waiting dot, named by
 * which wait it is, and the group's name says how many wait. An agent's
 * selection in one of the node's views (*selections*, the node's
 * `sharedSelections`) has its badge directly below the node, as wide as it,
 * one per view, the avatars below them; every tab shows it, with or without
 * an attachments provider, and puts it back by the way the node's behavior
 * (*behavior*) registers. Renders nothing when there is neither.
 */
export const NodeAgentBadges: React.FC<{ nodeId: string | undefined; selections?: unknown; behavior?: string }> = ({
  nodeId,
  selections,
  behavior,
}) => {
  const ctx = useAgentAttachmentsContext();
  if (!nodeId) return null;
  const entries = Object.entries(agentSelectionEntries(selections));

  const attached = (ctx?.attachments ?? []).filter(
    (a) => a.target.kind === "node" && a.target.targetId === nodeId,
  );
  const waiting = attached.filter(waitsForYou).length;
  const avatars =
    ctx && attached.length > 0 ? (
      <div
        className={entries.length > 0 ? styles.avatarRow : styles.badges}
        role="group"
        aria-label={
          waiting ? `Attached agents, ${waiting === 1 ? "one waits" : `${waiting} wait`} for you` : "Attached agents"
        }
      >
        {attached.map((a) => (
          <AgentAvatarBadge
            key={a.attachmentId}
            attachment={a}
            active={ctx.selectedId === a.attachmentId}
            onOpen={() => ctx.openChat(a.attachmentId)}
            onDetach={() => {
              if (ctx.selectedId === a.attachmentId) ctx.closeChat();
              ctx.detach(a.attachmentId);
            }}
          />
        ))}
      </div>
    ) : null;
  if (entries.length === 0) return avatars;

  return (
    <div className={styles.below}>
      {entries.map(([view, entry]) => (
        <AgentSelectionBadge key={view} nodeId={nodeId} view={view} entry={entry} behavior={behavior} />
      ))}
      {avatars}
    </div>
  );
};
