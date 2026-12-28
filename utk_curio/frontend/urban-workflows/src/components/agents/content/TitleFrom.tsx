import React from "react";

import styles from "./TitleFrom.module.css";

/** The title of a card that a package's tool left in a chat, with the name of
 * its package under it. */
export const TitleFrom: React.FC<{ title: string; packageName: string }> = ({ title, packageName }) => (
  <div className={styles.titles}>
    <div className={styles.title}>{title}</div>
    <div className={styles.from}>from {packageName}</div>
  </div>
);
