import React, { type CSSProperties } from 'react';
import { sidewalkNodeStyles as ui } from './sidewalkNodeStyles';
import { reviewVerdict, type ReviewCase } from './typologySwipeRecords';

interface ReviewCaseGridProps {
  cases: readonly string[];
  activeId: string;
  records: Readonly<Record<string, ReviewCase | undefined>>;
  onSelect: (id: string) => void;
  disabled?: boolean;
  onUndo?: () => void;
  canUndo?: boolean;
  hideProgress?: boolean;
}

const statuses = {
  pending: { symbol: '·', label: 'Pending', tone: 'neutral' },
  match: { symbol: '✓', label: 'Mapped correctly', tone: 'success' },
  error: { symbol: '!', label: 'Mapping issue', tone: 'danger' },
  unclear: { symbol: '?', label: 'Unclear', tone: 'warning' },
  unavailable: { symbol: '–', label: 'Unavailable', tone: 'neutral' },
} as const;

const statusColors = {
  neutral: { background: 'var(--curio-surface-muted)', color: 'var(--curio-text-secondary)' },
  success: { background: 'var(--curio-success-bg)', color: 'var(--curio-success-text)' },
  danger: { background: 'var(--curio-danger-bg)', color: 'var(--curio-danger-text)' },
  warning: { background: 'var(--curio-warning-bg)', color: 'var(--curio-warning-text)' },
};

const layout: Record<string, CSSProperties> = {
  panel: { display: 'grid', gap: 7, minWidth: 0 },
  header: { ...ui.row, justifyContent: 'space-between' },
  progress: { fontVariantNumeric: 'tabular-nums' },
  tiles: {
    display: 'grid',
    // A little room for rounding keeps the sixth column from wrapping at normal widths.
    gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, max(42px, calc((100% - 26px) / 6))), 1fr))',
    gap: 5,
  },
  tile: {
    ...ui.secondaryButton, justifyContent: 'space-between', gap: 3,
    minWidth: 0, minHeight: 28, padding: '3px 5px', fontVariantNumeric: 'tabular-nums',
  },
  active: {
    border: '1px solid var(--curio-focus-ring)',
    boxShadow: 'inset 0 0 0 1px var(--curio-focus-ring)',
  },
  disabled: { cursor: 'default', opacity: 0.65 },
  legend: { ...ui.row, columnGap: 10, color: 'var(--curio-text-secondary)', fontSize: 'var(--curio-font-size-xs)' },
};

export function ReviewCaseGrid({
  cases,
  activeId,
  records,
  onSelect,
  disabled = false,
  onUndo,
  canUndo = false,
  hideProgress = false,
}: ReviewCaseGridProps) {
  const count = cases.filter(id => records[id]?.lockedAt).length;
  const activeIndex = cases.indexOf(activeId);
  const otherCases = [...cases.slice(activeIndex + 1), ...cases.slice(0, Math.max(0, activeIndex))];
  const nextId = otherCases.find(id => !records[id]?.lockedAt);
  const undoDisabled = disabled || !canUndo;
  const nextDisabled = disabled || !nextId;

  return (
    <div className="nodrag nopan" data-review-case-grid style={layout.panel}>
      <div style={layout.header}>
        {!hideProgress && <strong aria-live="polite" style={layout.progress}>{count} / {cases.length} features reviewed</strong>}
        <div style={ui.row}>
          {onUndo && (
            <button type="button" style={undoDisabled ? {...ui.secondaryButton, ...layout.disabled} : ui.secondaryButton}
              onClick={onUndo} disabled={undoDisabled}>
              Undo
            </button>
          )}
          <button type="button" aria-label="Next unreviewed feature" title="Next unreviewed feature"
            style={nextDisabled ? {...ui.secondaryButton, ...layout.disabled} : ui.secondaryButton}
            disabled={nextDisabled} onClick={() => nextId && onSelect(nextId)}>
            Next
          </button>
        </div>
      </div>
      <div style={layout.tiles} role="group" aria-label="Review tiles">
        {cases.map(id => {
          const record = records[id];
          const status = reviewVerdict(record) || 'pending';
          const { label, symbol, tone } = statuses[status];
          const active = id === activeId;
          const description = [id, label].join('. ');

          return (
            <button
              key={id}
              type="button"
              data-status={status}
              style={{...layout.tile, ...statusColors[tone], ...(active && layout.active), ...(disabled && layout.disabled)}}
              aria-current={active ? 'true' : undefined}
              aria-label={description}
              title={description}
              disabled={disabled}
              onClick={() => onSelect(id)}
            >
              <span>{id}</span>
              <span aria-hidden="true">{symbol}</span>
            </button>
          );
        })}
      </div>
      <div style={layout.legend} aria-hidden="true">
        {Object.entries(statuses).map(([status, { label, symbol, tone }]) => (
          <span key={status}><strong style={{color: statusColors[tone].color}}>{symbol}</strong> {label}</span>
        ))}
      </div>
    </div>
  );
}
