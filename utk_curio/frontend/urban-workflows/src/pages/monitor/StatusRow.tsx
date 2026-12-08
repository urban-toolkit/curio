import React from "react";

import type { MonitorStatus, MonitorStatusItem } from "../../api/monitorApi";
import { type TooltipTargetProps, useTooltipContent } from "../../components/tooltip/useTooltipContent";
import { Chip } from "./StatTile";
import {
  GROUP_TITLES,
  STATUS_HEADING,
  checkedLine,
  chipText,
  itemName,
  stateLine,
  statusCaption,
  statusTone,
  timeLine,
  usedForLine,
} from "./statusWords";
import pageStyles from "./MonitorPage.module.css";
import styles from "./StatusRow.module.css";

const GROUPS: Array<MonitorStatusItem["group"]> = ["curio", "discovery"];

/** An item's hover card: its name, what its last check found, when it last
 *  worked, when it was last checked, and what it is used for. */
export const StatusCard: React.FC<{ item: MonitorStatusItem; now: Date }> = ({ item, now }) => {
  const time = timeLine(item, now);
  const checked = checkedLine(item, now);
  return (
    <div className={styles.hoverCard} data-testid="monitor-status-card">
      <div className={styles.hoverName}>{itemName(item)}</div>
      <div className={styles[`hover_${statusTone(item)}`]}>{stateLine(item)}</div>
      {time ? <div>{time}</div> : null}
      {checked ? <div className={styles.hoverQuiet}>{checked}</div> : null}
      <div className={[styles.hoverQuiet, styles.hoverUse].join(" ")}>{usedForLine(item)}</div>
    </div>
  );
};

/** The props that show *card* anywhere on a row, the row's only hover, and
 *  make the row focusable, so the card shows to the keyboard too. The status
 *  row's items and the AI row's models take them, so both rows answer a
 *  hover alike. */
export function useRowCard(card: React.ReactElement): TooltipTargetProps & { tabIndex: number } {
  return { ...useTooltipContent(card), tabIndex: 0 };
}

const StatusItem: React.FC<{ item: MonitorStatusItem; now: Date }> = ({ item, now }) => {
  const card = useRowCard(<StatusCard item={item} now={now} />);
  return (
    <Chip
      label={itemName(item)}
      value={chipText(item, now)}
      tone={statusTone(item)}
      rowProps={{ ...card, "data-testid": "monitor-status-item", "data-status-item": item.id }}
    />
  );
};

/**
 * The monitor's status row: whether each outside service Curio relies on
 * answers, Curio's own and the Discovery sources in a card each, every item
 * a name and a chip of its state's words, its details in a hover card. On the
 * page the cards sit side by side; in the drawer (*compact*) they stack, and
 * the caption is shorter. *now* is the clock its times read against.
 */
export const StatusRow: React.FC<{ status: MonitorStatus; compact?: boolean; now?: Date }> = ({
  status,
  compact = false,
  now,
}) => {
  const at = now ?? new Date();
  return (
    <section className={pageStyles.section} aria-labelledby="mon-status" data-testid="monitor-status">
      <div className={styles.head}>
        <h2 id="mon-status" className={[pageStyles.heading, styles.headTitle].join(" ")}>
          {STATUS_HEADING}
        </h2>
        <span className={styles.caption} data-testid="monitor-status-caption">
          {statusCaption(status, at, compact)}
        </span>
      </div>
      <div className={compact ? styles.stacked : styles.cards}>
        {GROUPS.map((group) => {
          const items = status.items.filter((item) => item.group === group);
          if (items.length === 0) return null;
          return (
            <div key={group} className={styles.card} data-testid={`monitor-status-${group}`}>
              <h3 className={styles.cardTitle}>{GROUP_TITLES[group]}</h3>
              {items.map((item) => (
                <StatusItem key={item.id} item={item} now={at} />
              ))}
            </div>
          );
        })}
      </div>
    </section>
  );
};

export default StatusRow;
