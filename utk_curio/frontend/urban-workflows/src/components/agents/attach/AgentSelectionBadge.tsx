import React, { useSyncExternalStore } from "react";
import { useFlowContext } from "../../../providers/FlowProvider";
import { useUserContext } from "../../../providers/userContext";
import { useSharedView } from "../../../hook/useSharedView";
import { behaviorSelection } from "../../../registry/behaviorRegistry";
import {
  NODE_VIEW,
  agentSelectionGoneText,
  agentSelectionStatus,
  agentSelectionText,
  subscribeAgentSelections,
  type AgentSelectionEntry,
} from "../../../utils/references/agentSelections";
import styles from "./AgentSelectionBadge.module.css";

/** What Show does, on its tooltip. */
export const SHOW_AGENT_SELECTION_HINT = "Shows the agent's selection again in this tab";
/** What Clear does, on its tooltip. */
export const CLEAR_AGENT_SELECTION_HINT = "Takes the agent's selection off this view, for everyone";

/**
 * An agent's selection in the view *view* of the node *nodeId*, below the
 * node: "View Analyst, asked by Ana: 20 buildings, 15 here", how many of its
 * values the view holds in this tab, which the view counts. On a map whose
 * tiles it selects, both are of the map's own zoom. The tab of the
 * person who asked leaves the count out while the view holds them all. Show,
 * once a person's own selection replaced it in this tab, puts it back here
 * alone, by the way the node's behavior (*behavior*) registers
 * (`behaviorSelection`); a behavior that registers none offers no Show.
 * Clear takes it off the view for everyone, as this person's change; a
 * watcher has none. A view that no longer has the selection's key field
 * shows none, and the badge says so.
 */
export const AgentSelectionBadge: React.FC<{
  nodeId: string;
  view: string;
  entry: AgentSelectionEntry;
  behavior?: string;
}> = ({ nodeId, view, entry, behavior }) => {
  const said = useSyncExternalStore(subscribeAgentSelections, () => agentSelectionStatus(nodeId, view));
  const putBack = behaviorSelection(behavior);
  const readOnly = useSharedView();
  const { clearAgentSelection } = useFlowContext();
  const { user } = useUserContext();
  // What the view said of this entry, not of one it showed before.
  const status = said?.changeId === entry.changeId ? said : undefined;
  const asked = user?.id != null && String(user.id) === entry.asker?.account;
  const count = status?.count ?? entry.values.length;
  const all = status?.here === count;
  const here = status && status.here !== null && !(asked && all) ? status.here : null;
  const text = status?.state === "gone" ? agentSelectionGoneText(entry, status.kind) : agentSelectionText(entry, here, count);
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();
  return (
    <div
      className={`${styles.badge} nodrag nopan`}
      role="group"
      aria-label={view === NODE_VIEW ? "Agent's selection" : `Agent's selection in view ${view}`}
      onMouseDown={stop}
      onDoubleClick={stop}
    >
      <span className={styles.icon} aria-hidden="true">
        <svg width="11" height="11" viewBox="0 0 12 12">
          <path d="M2 10V6M6 10V2M10 10V5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      </span>
      <span className={styles.text}>{text}</span>
      {status?.state === "dismissed" && putBack ? (
        <button
          type="button"
          className={styles.action}
          data-tooltip={SHOW_AGENT_SELECTION_HINT}
          onClick={(e) => {
            e.stopPropagation();
            putBack(nodeId, view);
          }}
        >
          Show
        </button>
      ) : null}
      {!readOnly && clearAgentSelection ? (
        <button
          type="button"
          className={styles.action}
          data-tooltip={CLEAR_AGENT_SELECTION_HINT}
          onClick={(e) => {
            e.stopPropagation();
            clearAgentSelection(nodeId, view);
          }}
        >
          Clear
        </button>
      ) : null}
    </div>
  );
};
