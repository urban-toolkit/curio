import React from "react";
import type { AgentNetworkSave } from "../../../../services/agents";
import styles from "../AgentReviewCard.module.css";
import { saveNext, saveRows } from "./networkText";

/**
 * A node's Save output an agent turned on, under its card's title: whose Data
 * Catalog keeps the network, by what name and when, and what to do with it
 * next. The network is kept for the dataflow's owner alone, whoever asked, so
 * the card names the owner to everyone else who reads it (*viewerAccount*).
 * The name is the node's as its header shows it (*nodeName*), or the one it
 * had, once it is off the canvas.
 */
export const NetworkSave: React.FC<{
  save: AgentNetworkSave["save"];
  nodeName: string | null;
  viewerAccount: string | null;
}> = ({ save, nodeName, viewerAccount }) => {
  const owner = save.owner.account === viewerAccount ? null : save.owner.name;
  return (
    <>
      <dl className={styles.networkSave}>
        {saveRows(nodeName ?? save.name, owner).map((row) => (
          <React.Fragment key={row.name}>
            <dt className={styles.networkSaveName}>{row.name}</dt>
            <dd className={styles.networkSaveText}>{row.text}</dd>
          </React.Fragment>
        ))}
      </dl>
      <div className={styles.networkNextHead}>What you can do next</div>
      <ul className={styles.networkNext}>
        {saveNext(save.exports, owner).map(({ lead, text }) => (
          <li key={lead}>
            <b>{lead}</b> {text}
          </li>
        ))}
      </ul>
    </>
  );
};
