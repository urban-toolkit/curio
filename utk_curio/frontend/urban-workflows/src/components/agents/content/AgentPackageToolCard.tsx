import React from "react";

import type { AgentPackageToolPart } from "../../../services/agents";
import { agentCategoryKey } from "../../menus/nodes/agentsPalette/agentCategoryStyle";
import styles from "./AgentPackageToolCard.module.css";

/** What a call of a tool a node package defines found, in the reply of the turn
 * that made it: the title and the rows the tool gave, as plain text, and the
 * name of its package. */
export const AgentPackageToolCard: React.FC<{
  part: AgentPackageToolPart;
  /** The category of the agent that called the tool, whose colors the values
   * of the rows take. */
  category: string | null;
  /** Tint class carrying that category's color, for the title and its dot. */
  tintClassName?: string;
}> = ({ part, category, tintClassName = "" }) => {
  const chip = styles[`chip_${agentCategoryKey(category)}` as keyof typeof styles];
  const rows = part.rows ?? [];
  return (
    <div className={styles.card} data-curio-package-tool={part.tool}>
      <div className={`${styles.header} ${tintClassName}`}>
        <span className={styles.dot} aria-hidden="true" />
        <div className={styles.titles}>
          <div className={styles.title}>{part.title}</div>
          <div className={styles.from}>from {part.package}</div>
        </div>
      </div>
      {rows.length > 0 ? (
        <ul className={styles.rows}>
          {rows.map((row, at) => (
            <li key={at} className={styles.row}>
              <div className={styles.what}>
                <div className={styles.name}>{row.name}</div>
                {row.text ? <div className={styles.text}>{row.text}</div> : null}
              </div>
              <span className={`${styles.value} ${chip}`}>
                {typeof row.value === "number"
                  ? row.value.toLocaleString("en-US", { maximumFractionDigits: 2 })
                  : row.value}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
};
