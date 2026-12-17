import React, {useEffect, useRef, useState} from 'react';
import type {CSSProperties, PointerEvent} from 'react';
import {discrepancies, nextUnreviewed, readSession, selectedCaseIds, selectionFor} from './reviewModel';
import type {Discrepancy, Judgment, MapInteraction, ReviewConfig, Session} from './reviewModel';

export interface NodeData {
  nodeId: string;
  input?: unknown;
  outputCallback?: (nodeId: string, output: unknown) => void;
  interactions?: MapInteraction[];
  interactionsCallback?: (selection: ReturnType<typeof selectionFor>, nodeId: string) => void;
}

const conditions = ['Driveway apron', 'Open paving', 'Tree canopy', 'Raised curb', 'Crossing', 'Unpaved edge', 'Condition unclear'];
const other = 'Other condition';
const verdictLabels = {match: 'Mapped correctly', error: 'Mapping issue', unclear: 'Unclear'} as const;
const verdictSymbols = {match: '✓', error: '!', unclear: '?'} as const;
const verdictColors = {
  match: {color: 'var(--curio-success-text)', background: 'var(--curio-success-bg)'},
  error: {color: 'var(--curio-danger-text)', background: 'var(--curio-danger-bg)'},
  unclear: {color: 'var(--curio-warning-text)', background: 'var(--curio-warning-bg)'},
};

const panel: CSSProperties = {
  display: 'grid', alignContent: 'start', gap: 10, padding: 8, height: '100%', minWidth: 0,
  overflowY: 'auto', boxSizing: 'border-box', color: 'var(--curio-text-primary)',
  background: 'var(--curio-card-bg)', font: 'var(--curio-font-size-sm)/1.4 var(--curio-font-family)',
};
const row: CSSProperties = {display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 5};
const between: CSSProperties = {...row, justifyContent: 'space-between'};
const group: CSSProperties = {display: 'grid', gap: 5, minWidth: 0};
const hint: CSSProperties = {margin: 0, color: 'var(--curio-text-secondary)'};
const button: CSSProperties = {
  minHeight: 28, padding: '4px 7px', border: '1px solid var(--curio-border)',
  borderRadius: 'var(--curio-radius-sm)', background: 'var(--curio-surface-muted)',
  color: 'var(--curio-text-primary)', font: 'inherit', fontWeight: 600, cursor: 'pointer',
};
const disabled: CSSProperties = {opacity: 0.55, cursor: 'default'};
const active: CSSProperties = {
  border: '1px solid var(--curio-focus-ring)', boxShadow: 'inset 0 0 0 1px var(--curio-focus-ring)',
};
const input: CSSProperties = {...button, width: '100%', boxSizing: 'border-box', fontWeight: 400, cursor: 'text'};
const mosaic: CSSProperties = {
  display: 'grid', gap: 4,
  gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, max(43px, calc((100% - 21px) / 6))), 1fr))',
};

function IssueForm({onCancel, onCommit}: {
  onCancel: () => void;
  onCommit: (discrepancy: Discrepancy, condition: string, observation: string) => void;
}) {
  const [discrepancy, setDiscrepancy] = useState<Discrepancy>();
  const [condition, setCondition] = useState('');
  const [customCondition, setCustomCondition] = useState('');
  const [observation, setObservation] = useState<string>();
  const [showObservation, setShowObservation] = useState(false);
  const conditionValue = condition === other ? customCondition.trim() : condition;
  const suggestion = discrepancy ? discrepancies[discrepancy].observation : '';
  const observationValue = (observation ?? suggestion).trim();
  const canSave = Boolean(discrepancy && conditionValue && observationValue);

  return (
    <form aria-label="Mapping issue" style={group} onSubmit={event => {
      event.preventDefault();
      if (canSave && discrepancy) onCommit(discrepancy, conditionValue, observationValue);
    }}>
      <strong>What differs from the imagery?</strong>
      <div role="group" aria-label="Discrepancy" style={row}>
        {(Object.keys(discrepancies) as Discrepancy[]).map(key => (
          <button key={key} type="button" aria-pressed={discrepancy === key}
            style={{...button, ...(discrepancy === key && active)}} onClick={() => setDiscrepancy(key)}>
            {discrepancies[key].label}
          </button>
        ))}
      </div>
      <strong>What urban condition is visible?</strong>
      <div role="group" aria-label="Visible urban condition" style={row}>
        {[...conditions, other].map(label => (
          <button key={label} type="button" aria-pressed={condition === label}
            style={{...button, ...(condition === label && active)}} onClick={() => setCondition(label)}>{label}</button>
        ))}
      </div>
      {condition === other && (
        <label style={group}>Observed condition
          <input style={input} value={customCondition} maxLength={300}
            onChange={event => setCustomCondition(event.target.value)}/>
        </label>
      )}
      {discrepancy && (showObservation || discrepancy === 'other' ? (
        <label style={group}>Observation
          <textarea style={input} rows={2} value={observation ?? suggestion} maxLength={1000}
            onChange={event => setObservation(event.target.value)}/>
        </label>
      ) : (
        <div><button type="button" style={button} onClick={() => setShowObservation(true)}>Edit suggested observation</button></div>
      ))}
      <div style={between}>
        <button type="button" style={button} onClick={onCancel}>Cancel</button>
        <button type="submit" disabled={!canSave}
          style={{...button, ...(!canSave && disabled)}}>Save judgment &amp; next</button>
      </div>
    </form>
  );
}

function exportSession(config: ReviewConfig, session: Session) {
  const payload = {
    schema: 'tile2net-typology-feature-review-v1',
    packet: config.packet.packet,
    baselineRunId: config.expectedRunId,
    records: config.packet.cases.flatMap(item =>
      Object.hasOwn(session.records, item.id) ? [{...item, ...session.records[item.id]}] : []),
  };
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2) + '\n'], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'Tile2Net typology review.json';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function WindowReview({config, data}: {config: ReviewConfig; data: NodeData}) {
  const key = `curio-tile2net-typology-review:${config.packet.packet}:${data.nodeId}`;
  const [session, setSession] = useState<Session>(() => {
    try { return readSession(JSON.parse(localStorage.getItem(key) ?? 'null'), config.packet); }
    catch { return readSession(null, config.packet); }
  });
  const [issueFor, setIssueFor] = useState('');
  const [undo, setUndo] = useState<Session>();
  const [storageWarning, setStorageWarning] = useState(false);
  const [gestureOffset, setGestureOffset] = useState(0);
  const gesture = useRef<{id: number; x: number; y: number} | undefined>(undefined);
  const emitSelection = useRef(data.interactionsCallback);
  emitSelection.current = data.interactionsCallback;
  const {cases} = config.packet;
  const item = cases.find(row => row.id === session.active) ?? cases[0];
  const current = Object.hasOwn(session.records, item.id) ? session.records[item.id] : undefined;
  const knownSelection = JSON.stringify(selectedCaseIds(config, data.interactions));
  const mapDetails = data.interactions?.find(source => source.nodeId === config.mapNodeId)?.details;
  const previousSelection = useRef<ReadonlySet<string>>(new Set());
  const next = nextUnreviewed(cases, item.id, session.records);
  const count = Object.keys(session.records).length;
  const inspectingIssue = issueFor === item.id && !current;

  useEffect(() => {
    const picked: string[] = JSON.parse(knownSelection);
    const added = picked.filter(id => !previousSelection.current.has(id));
    previousSelection.current = new Set(picked);
    // A new map pick can select the same case again after the grid moved away.
    const candidates = picked.length === 1 ? picked : added;
    if (!candidates.length) return;

    setSession(previous => {
      const alternatives = candidates.filter(id => id !== previous.active);
      return alternatives.length === 1 ? {...previous, active: alternatives[0]} : previous;
    });
  }, [knownSelection, mapDetails]);

  useEffect(() => {
    emitSelection.current?.(selectionFor(config, item), data.nodeId);
  }, [data.nodeId, config, item]);

  useEffect(() => {
    try { localStorage.setItem(key, JSON.stringify(session)); }
    catch { setStorageWarning(true); }
  }, [key, session]);

  function navigate(id: string) {
    setIssueFor('');
    setSession({...session, active: id});
  }

  function commit(judgment: Judgment) {
    if (current) return;
    const records = {...session.records, [item.id]: judgment};
    setUndo(session);
    setIssueFor('');
    setSession({active: nextUnreviewed(cases, item.id, records)?.id ?? item.id, records});
  }

  function judge(verdict: 'match' | 'unclear') {
    commit({verdict, savedAt: new Date().toISOString()});
  }

  function finishGesture(event: PointerEvent<HTMLDivElement>) {
    const started = gesture.current;
    gesture.current = undefined;
    setGestureOffset(0);
    if (!started || started.id !== event.pointerId || current || inspectingIssue) return;
    const dx = event.clientX - started.x;
    const dy = event.clientY - started.y;
    if (Math.abs(dx) < 45 || Math.abs(dx) <= 1.4 * Math.abs(dy)) return;
    if (dx < 0) setIssueFor(item.id);
    else judge('match');
  }

  return (
    <div className="nodrag nopan nowheel" style={panel} aria-label="Tile2Net Typology Review">
      <div style={between}>
        <strong>{item.id} <span style={hint}>· {item.tileId}</span></strong>
        <span aria-live="polite">{count} / {cases.length} reviewed</span>
      </div>
      <p style={hint}>Double-click a case outline on Autark or choose a tile below. Inspect the aerial imagery, mask, and network on the map.</p>
      {current ? (
        <div style={{...group, ...verdictColors[current.verdict], padding: 7, borderRadius: 'var(--curio-radius-sm)'}}>
          <strong>{verdictLabels[current.verdict]}</strong>
          {current.verdict === 'error' && <>
            <span>{discrepancies[current.discrepancy].label} · {current.condition}</span>
            <span>{current.observation}</span>
          </>}
        </div>
      ) : inspectingIssue ? (
        <IssueForm key={item.id} onCancel={() => setIssueFor('')}
          onCommit={(discrepancy, condition, observation) => commit({
            verdict: 'error', savedAt: new Date().toISOString(), discrepancy, condition, observation,
            location: {kind: 'window'},
          })}/>
      ) : (
        <>
          <div tabIndex={0} role="group" aria-label="Swipe or use arrows to review this tile"
            style={{...button, touchAction: 'pan-y', userSelect: 'none', cursor: gestureOffset ? 'grabbing' : 'grab',
              color: 'var(--curio-text-secondary)', transform: `translateX(${gestureOffset * 0.15}px)`}}
            onPointerDown={event => {
              if (!event.isPrimary || event.button !== 0) return;
              gesture.current = {id: event.pointerId, x: event.clientX, y: event.clientY};
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={event => {
              if (event.pointerId !== gesture.current?.id) return;
              setGestureOffset(Math.max(-80, Math.min(80, event.clientX - gesture.current.x)));
            }}
            onPointerUp={finishGesture}
            onPointerCancel={() => {gesture.current = undefined; setGestureOffset(0);}}
            onKeyDown={event => {
              if (!['ArrowLeft', 'ArrowRight', 'ArrowDown'].includes(event.key) || event.repeat) return;
              event.preventDefault();
              event.stopPropagation();
              if (event.key === 'ArrowLeft') setIssueFor(item.id);
              else judge(event.key === 'ArrowRight' ? 'match' : 'unclear');
            }}>
            ← Mapping issue <span aria-hidden="true">·</span> Mapped correctly →
          </div>
          <div style={row}>
            <button type="button" style={{...button, ...verdictColors.error}} onClick={() => setIssueFor(item.id)}>Mapping issue</button>
            <button type="button" style={button} onClick={() => judge('unclear')}>Unclear</button>
            <button type="button" style={{...button, ...verdictColors.match}} onClick={() => judge('match')}>Mapped correctly</button>
          </div>
        </>
      )}
      {!inspectingIssue && <>
        <div role="group" aria-label="Review tiles" style={mosaic}>
          {cases.map(reviewCase => {
            const saved = Object.hasOwn(session.records, reviewCase.id) ? session.records[reviewCase.id] : undefined;
            const focused = item.id === reviewCase.id;
            return (
              <button type="button" key={reviewCase.id} aria-current={focused || undefined}
                aria-label={`${reviewCase.id}. ${saved ? verdictLabels[saved.verdict] : 'To review'}`}
                style={{...button, padding: '3px 5px', ...(saved && verdictColors[saved.verdict]), ...(focused && active)}}
                onClick={() => navigate(reviewCase.id)}>
                {reviewCase.id} <span aria-hidden="true">{saved ? verdictSymbols[saved.verdict] : '·'}</span>
              </button>
            );
          })}
        </div>
        <div style={row}>
          <button type="button" disabled={!undo} style={{...button, ...(!undo && disabled)}} onClick={() => {
            if (!undo) return;
            setSession(undo);
            setUndo(undefined);
          }}>Undo</button>
          <button type="button" disabled={!next} style={{...button, ...(!next && disabled)}}
            onClick={() => next && navigate(next.id)}>Next unreviewed</button>
          <button type="button" disabled={!count} style={{...button, ...(!count && disabled)}}
            onClick={() => exportSession(config, session)}>Export judgments</button>
        </div>
      </>}
      {storageWarning && <p role="status" style={hint}>Local storage is unavailable. Export before closing this page.</p>}
    </div>
  );
}
