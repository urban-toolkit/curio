import React from "react";
import type { AgentRemedy } from "../../../services/agents";
import styles from "../../connectionKeys/AddKeyAction.module.css";

/**
 * dev/126: the ONE rendering of a `dataset-selection` remedy, the twin of
 * dev/116's AddKeyAction. A data-loading node whose source is with the user
 * carries this: its own agent that finds its datasets holds the candidates,
 * and this button opens that chat, named as that agent's manifest names it.
 * Renders nothing without an attachment to open or a way to open it, so a
 * payload from an older backend degrades to the reason line. When the Finder
 * found no usable source (*searchFirst*), its chat holds no candidates yet:
 * the tooltip says to ask it there for another search, then to pick a source
 * on the card it offers.
 */
export const OpenDatasetFinderAction: React.FC<{
  remedy?: AgentRemedy | null;
  onOpenChat?: (attachmentId: string) => void;
  /** The name of the agent that holds the candidates. Without one, the
   * button says what it opens. */
  agentName?: string | null;
  /** The node's title or goal, so the button's name says WHICH node. */
  nodeLabel?: string;
  /** The Finder found no usable source: its chat waits for another search. */
  searchFirst?: boolean;
  className?: string;
}> = ({ remedy, onOpenChat, agentName, nodeLabel, searchFirst = false, className }) => {
  if (!remedy || remedy.kind !== "dataset-selection") return null;
  const attachmentId = remedy.attachmentId;
  if (!attachmentId || !onOpenChat) return null;
  const label = (nodeLabel ?? "").trim();
  const name = (agentName ?? "").trim();
  // A Finder that found no usable source holds no candidates yet: with no
  // name, the button opens the Dataset Finder.
  const opens = name || (searchFirst ? "the Dataset Finder" : "the candidates");
  return (
    <button
      type="button"
      className={`${styles.button}${className ? ` ${className}` : ""}`}
      aria-label={`Open ${opens} for ${label || "this node"}`}
      data-tooltip={
        searchFirst
          ? `Opens this node's ${name || "Dataset Finder"} chat: ask it there for another search, then pick a ` +
            "source on its card with Use this source."
          : name
            ? `Opens this node's ${name} chat, where its candidates wait for you: pick one with Use this source.`
            : "Opens the chat where this node's candidates wait for you: pick one with Use this source."
      }
      onClick={() => onOpenChat(attachmentId)}
    >
      Open {opens}{label ? ` for ${label}` : ""}
    </button>
  );
};
