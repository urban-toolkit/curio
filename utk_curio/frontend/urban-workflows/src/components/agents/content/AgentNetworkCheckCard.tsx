import React from "react";

import type { AgentNetworkCheckPart } from "../../../services/agents";
import styles from "./AgentNetworkCheckCard.module.css";

function number(value: number): string {
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

function counted(count: number, one: string): string {
  return `${number(count)} ${one}${count === 1 ? "" : "s"}`;
}

/** The card's title: how many problems, in how many lines. */
export function checkTitle({ counts, lines, linesInProblems }: AgentNetworkCheckPart): string {
  const problems = Object.values(counts).reduce((sum, count) => sum + count, 0);
  if (problems === 0) return `Network check: no problems in ${counted(lines, "line")}`;
  return `Network check: ${counted(problems, "problem")} in ${counted(linesInProblems, "line")}`;
}

/** What the row of the parts cut off from the rest says: the lines of each, the
 * first few when there are more. */
function cutOffWords(count: number, parts: number[]): string {
  if (count === 0) return "Lines joined to nothing else.";
  const more = count - parts.length;
  const each = parts.map((lines) => counted(lines, "line")).join(", ");
  return `Joined to nothing else: ${each}${more > 0 ? ` and ${number(more)} more` : ""}.`;
}

/** The card's rows: a row for each of the five kinds of problem, by the names
 * and in the order the `network-fixes` skill gives them. */
export function checkRows({ counts, tolerance, beside, parts }: AgentNetworkCheckPart) {
  return [
    {
      name: "Ends that stop short",
      text: `An end within ${number(tolerance)} m of a line, not on it.`,
      count: counts.end,
    },
    {
      name: "Crossings with no shared corner",
      text: "Two lines cross and share no corner there.",
      count: counts.crossing,
    },
    {
      name: "Ends on a line with no corner there",
      text: "They look joined, and no route passes.",
      count: counts.touch,
    },
    {
      name: "Lines drawn twice",
      text: `Two lines within ${number(beside)} m, side by side.`,
      count: counts.duplicate,
    },
    { name: "Parts cut off from the rest", text: cutOffWords(counts.part, parts), count: counts.part },
  ];
}

/** What a check of a network of lines (`network.check`) counted, in the reply
 * of the turn that made it. It names no line: the agent's words and its
 * selection do. */
export const AgentNetworkCheckCard: React.FC<{ part: AgentNetworkCheckPart }> = ({ part }) => (
  <div className={styles.card} data-curio-network-check="">
    <span className={styles.title}>
      <span className={styles.dot} aria-hidden="true" />
      {checkTitle(part)}
    </span>
    <ul className={styles.rows}>
      {checkRows(part).map((row) => (
        <li key={row.name} className={styles.row}>
          <span className={styles.what}>
            <span className={styles.name}>{row.name}</span>
            <span className={styles.text}>{row.text}</span>
          </span>
          <span className={styles.count}>{number(row.count)}</span>
        </li>
      ))}
    </ul>
  </div>
);
