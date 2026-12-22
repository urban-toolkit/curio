import React from "react";
import styles from "./AgentTable.module.css";

/**
 * A table an agent writes in its reply. It sits in a box of its own, so a
 * table wider than the chat scrolls sideways there, with the mouse or, once
 * the box has the focus, the arrow keys, and the chat itself never does. The
 * box is a tab stop even when its table fits: whether it scrolls changes as
 * the reply streams and with the chat's width.
 */
export const AgentTable: React.FC<{ children?: React.ReactNode }> = ({ children }) => (
  <div className={styles.box} role="group" aria-label="Table" tabIndex={0}>
    <table className={styles.table}>{children}</table>
  </div>
);
