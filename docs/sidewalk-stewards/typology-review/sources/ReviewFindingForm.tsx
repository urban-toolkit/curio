import React, {useEffect, useRef, useState} from 'react';
import type {CSSProperties} from 'react';
import {sidewalkNodeStyles as ui} from './sidewalkNodeStyles';
import {featureReasons} from './typologySwipeRecords';
import type {FeatureDiscrepancy, FeatureFinding, ReviewLocation, ReviewMark} from './typologySwipeRecords';

type MarkMode = ReviewLocation['kind'];

const conditions = ['Driveway apron', 'Open paving', 'Tree canopy', 'Shadows', 'Raised curb', 'Crossing', 'Unpaved edge'];
const unclearCondition = 'Condition unclear';
const markModes: Record<MarkMode, string> = {point: 'Point', area: 'Rectangle', outline: 'Free-form', unclear: 'Location unclear'};
const markLabels = {
  point: ['point', 'points'], area: ['rectangle', 'rectangles'], outline: ['outline', 'outlines'],
} as const;
const discrepancies = ['missing', 'broken', 'extra', 'shifted', 'connection', 'other'] as const;

export interface ReviewFindingFormProps {
  markMode: MarkMode;
  marks: readonly ReviewMark[];
  onModeChange: (mode: MarkMode) => void;
  onUndoMark: () => void;
  onCommit: (finding: FeatureFinding) => void;
  onCancel: () => void;
  disabled?: boolean;
}

const stack: CSSProperties = {display: 'grid', gap: 7, minWidth: 0};
const section: CSSProperties = {...stack, gap: 4};
const field: CSSProperties = {...ui.input, width: '100%'};
const action: CSSProperties = {...ui.primaryButton, borderRadius: 'var(--curio-radius-sm)'};
const selected: CSSProperties = {
  border: '1px solid var(--curio-accent-sky-fg)',
  background: 'var(--curio-accent-sky-bg)',
  color: 'var(--curio-accent-sky-fg)',
};
const choice: CSSProperties = {...ui.secondaryButton, minHeight: 25, padding: '2px 8px'};
const inactive: CSSProperties = {opacity: 0.65, cursor: 'default'};

function Choice({label, pressed, onClick, disabled}: {
  label: string;
  pressed: boolean;
  onClick: () => void;
  disabled: boolean;
}) {
  return (
    <button type="button" aria-pressed={pressed} disabled={disabled}
      style={{...choice, ...(pressed && selected), ...(disabled && inactive)}} onClick={onClick}>
      {label}
    </button>
  );
}

function locationHint(mode: MarkMode): string {
  switch (mode) {
    case 'point':
      return 'Click each issue location on Autark.';
    case 'area':
      return 'Drag on Autark to add a rectangle.';
    case 'outline':
      return 'Trace the boundary on Autark, then release to close the outline.';
    case 'unclear':
      return 'The issue will be saved without a map location.';
  }
}

export function describeMarks(marks: readonly ReviewMark[]) {
  return (Object.keys(markLabels) as ReviewMark['kind'][]).flatMap(kind => {
    const count = marks.filter(mark => mark.kind === kind).length;
    return count ? [`${count} ${markLabels[kind][count === 1 ? 0 : 1]}`] : [];
  }).join(' · ');
}

export function ReviewFindingForm({
  markMode,
  marks,
  onModeChange,
  onUndoMark,
  onCommit,
  onCancel,
  disabled = false,
}: ReviewFindingFormProps) {
  const [selectedReasons, setSelectedReasons] = useState<FeatureDiscrepancy[]>([]);
  const [conditionChoice, setConditionChoice] = useState('');
  const [customCondition, setCustomCondition] = useState('');
  const [editedObservation, setEditedObservation] = useState<string | null>(null);
  const [showObservation, setShowObservation] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => { heading.current?.focus({preventScroll: true}); }, []);

  const confirmedLocations: ReviewLocation[] = markMode === 'unclear' ? [{kind:'unclear'}] : [...marks];
  const condition = conditionChoice === 'Other' ? customCondition.trim() : conditionChoice;
  const suggestion = selectedReasons.map(reason => featureReasons[reason].suggestion).filter(Boolean).join(' ');
  const observation = (editedObservation ?? suggestion).trim();
  const canCommit = Boolean(!disabled && confirmedLocations.length && selectedReasons.length && condition && observation);

  return (
    <form className="nodrag nopan" aria-label="Mapping issue" style={stack} onSubmit={event => {
      event.preventDefault();
      if (canCommit) {
        onCommit({verdict:'error', discrepancies:selectedReasons, condition, observation, locations:confirmedLocations});
      }
    }}>
      <h3 ref={heading} tabIndex={-1} style={{margin: 0}}>Mark the mapping issue</h3>

      <section style={section} aria-label="Issue locations">
        <strong>Mark the issue locations</strong>
        <div style={ui.row} role="group" aria-label="Location mode">
          {(Object.keys(markModes) as MarkMode[]).map(mode => (
            <Choice key={mode} label={markModes[mode]} pressed={markMode === mode}
              disabled={disabled || (mode === 'unclear' && marks.length > 0)}
              onClick={() => onModeChange(mode)}/>
          ))}
        </div>
        <p style={ui.helper}>{locationHint(markMode)}</p>
        <div style={ui.row}>
          <output style={ui.helper} aria-live="polite">{describeMarks(marks)}</output>
          {marks.length > 0 && <button type="button" style={choice} disabled={disabled} onClick={onUndoMark}>Undo last mark</button>}
        </div>
      </section>

      <section style={section} aria-label="Mapping discrepancy">
        <strong>What differs from the imagery?</strong>
        <p style={ui.helper}>Select all that apply.</p>
        <div style={ui.row} role="group" aria-label="Discrepancy choices">
          {discrepancies.map(id => (
            <Choice key={id} label={featureReasons[id].label} pressed={selectedReasons.includes(id)}
              disabled={disabled} onClick={() => setSelectedReasons(current => current.includes(id)
                ? current.filter(reason => reason !== id) : [...current, id])}/>
          ))}
        </div>
      </section>

      <section style={section} aria-label="Observed urban condition">
        <strong>Error condition</strong>
        <p style={ui.helper}>What’s visible around the error?</p>
        <div style={ui.row} role="group" aria-label="Urban condition choices">
          {[...conditions, 'Other', unclearCondition].map(label => (
            <Choice key={label} label={label} pressed={conditionChoice === label} disabled={disabled}
              onClick={() => setConditionChoice(label)}/>
          ))}
        </div>
        {conditionChoice === 'Other' && (
          <label style={ui.field}>Observed urban condition
            <input type="text" style={field} value={customCondition} maxLength={300} disabled={disabled}
              onChange={event => setCustomCondition(event.target.value)}/>
          </label>
        )}
      </section>

      {selectedReasons.length > 0 && (
        selectedReasons.includes('other') || showObservation ? (
          <label style={ui.field}>Observation
            <textarea rows={2} style={field} value={editedObservation ?? suggestion}
              maxLength={1000} disabled={disabled}
              onChange={event => setEditedObservation(event.target.value)}/>
          </label>
        ) : (
          <div>
            <button type="button" style={choice} disabled={disabled} onClick={() => setShowObservation(true)}>
              Edit suggested observation
            </button>
          </div>
        )
      )}

      <div style={{...ui.row, justifyContent: 'space-between'}}>
        <button type="button" style={choice} onClick={onCancel}>Cancel</button>
        <button type="submit" style={{...action, ...(!canCommit && inactive)}} disabled={!canCommit}>
          Save judgment &amp; next
        </button>
      </div>
    </form>
  );
}
