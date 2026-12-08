import React from "react";

import type { MonitorStatus, MonitorStatusModel } from "../../api/monitorApi";
import { formatCount } from "../../utils/diagnosticsBundle";
import { useRowCard } from "./StatusRow";
import {
  AI_COLUMNS,
  AI_HEADING,
  CURIO_DEFAULT,
  aiCaption,
  checkedLine,
  chipText,
  modelStateLine,
  modelUsedForLine,
  statusTone,
  timeLine,
} from "./statusWords";
import pageStyles from "./MonitorPage.module.css";
import statusStyles from "./StatusRow.module.css";
import tileStyles from "./StatTile.module.css";
import styles from "./AiRow.module.css";

/** A model's hover card, in the status row's form: its name, what its last
 *  check found, when it last worked, when it was last checked, and what it
 *  is used for. */
export const ModelCard: React.FC<{ model: MonitorStatusModel; now: Date }> = ({ model, now }) => {
  const time = timeLine(model, now);
  const checked = checkedLine(model, now);
  return (
    <div className={statusStyles.hoverCard} data-testid="monitor-ai-card">
      <div className={statusStyles.hoverName}>{model.name}</div>
      <div className={statusStyles[`hover_${statusTone(model)}`]}>{modelStateLine(model)}</div>
      {time ? <div>{time}</div> : null}
      {checked ? <div className={statusStyles.hoverQuiet}>{checked}</div> : null}
      <div className={[statusStyles.hoverQuiet, statusStyles.hoverUse].join(" ")}>{modelUsedForLine(model)}</div>
    </div>
  );
};

/** A count's cell: the count as the monitor's tables show it. */
const CountCell: React.FC<{ count: number }> = ({ count }) => (
  <td className={pageStyles.num}>{formatCount(count)}</td>
);

/** A model's line: its hover card shows anywhere on it, the line's only
 *  hover, as on a status row's item. */
const ModelLine: React.FC<{ model: MonitorStatusModel; now: Date }> = ({ model, now }) => {
  const card = useRowCard(<ModelCard model={model} now={now} />);
  return (
    <tr {...card} data-testid="monitor-ai-model" data-model-id={model.id}>
      <td>
        {model.name}
        {model.default ? <span className={styles.defaultMark}>{CURIO_DEFAULT}</span> : null}
      </td>
      <td className={styles.statusCell}>
        <span
          className={[tileStyles.chip, tileStyles[`chip_${statusTone(model)}`]].join(" ")}
          data-model-status={model.id}
        >
          {chipText(model, now)}
        </span>
      </td>
      <CountCell count={model.inputTokens} />
      <CountCell count={model.outputTokens} />
      <CountCell count={model.requests} />
      <CountCell count={model.failed} />
    </tr>
  );
};

/**
 * The monitor's AI row, under the status row: each model of this Curio's
 * endpoint file in a table, as LLM performance's "By model" table, every
 * model its name, Curio's default marked, the chip of its state's words, and
 * its input and output tokens, requests and failed requests over the last 7
 * days, with its details in a hover card anywhere on its line, the line's
 * only hover, as the status row's items show theirs. Not
 * shown without models. In the drawer (*compact*) the caption is shorter and
 * the table scrolls sideways. *now* is the clock its times read against.
 */
export const AiRow: React.FC<{ status: MonitorStatus; compact?: boolean; now?: Date }> = ({
  status,
  compact = false,
  now,
}) => {
  const models = status.models ?? [];
  if (models.length === 0) return null;
  const at = now ?? new Date();
  return (
    <section className={pageStyles.section} aria-labelledby="mon-ai" data-testid="monitor-ai">
      <div className={statusStyles.head}>
        <h2 id="mon-ai" className={[pageStyles.heading, statusStyles.headTitle].join(" ")}>
          {AI_HEADING}
        </h2>
        <span className={statusStyles.caption} data-testid="monitor-ai-caption">
          {aiCaption(status, at, compact)}
        </span>
      </div>
      <div className={pageStyles.card}>
        <div className={pageStyles.tableScroll}>
          <table className={`${pageStyles.table} ${pageStyles.tokenTable}`} data-testid="monitor-ai-models">
            <thead>
              <tr>
                <th scope="col">{AI_COLUMNS.model}</th>
                <th scope="col">{AI_COLUMNS.status}</th>
                <th scope="col" className={pageStyles.num}>{AI_COLUMNS.inputTokens}</th>
                <th scope="col" className={pageStyles.num}>{AI_COLUMNS.outputTokens}</th>
                <th scope="col" className={pageStyles.num}>{AI_COLUMNS.requests}</th>
                <th scope="col" className={pageStyles.num}>{AI_COLUMNS.failed}</th>
              </tr>
            </thead>
            <tbody>
              {models.map((model) => (
                <ModelLine key={model.id} model={model} now={at} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
};

export default AiRow;
