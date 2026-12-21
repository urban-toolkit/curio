import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faRobot } from "@fortawesome/free-solid-svg-icons";

import type { RunStatusDisplay } from "../../../../services/agents";
import { AgentRunStatusLine } from "../AgentRunStatusLine";
import styles from "../AgentChatPanel.module.css";

/** The reply hasn't streamed its first delta yet (tool rounds, the blocking
 * fallback): a standalone pending row keeps the live indicator visible at the
 * transcript tail (dev/80 amendment), saying what runs now when the run names
 * it (`runningDisplay`), such as the node the builders' check runs. */
export const PendingReplyRow: React.FC<{ tint: string; display: RunStatusDisplay }> = ({ tint, display }) => (
  <div className={styles.agentRow}>
    <span className={`${styles.agentRowAvatar} ${tint}`} aria-hidden="true">
      <FontAwesomeIcon icon={faRobot} />
    </span>
    <div className={styles.agentCol}>
      <div className={styles.turnMeta}>
        <AgentRunStatusLine display={display} tintClassName={tint} />
      </div>
    </div>
  </div>
);
