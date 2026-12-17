import React from 'react';
import {Button, ui} from './recife/learning/ui';
import type {CoeditingFeature} from './recife/coeditingGeometry';
import {appearances} from './mapPreview';

export type ProposalItem = {
  id: string;
  label: string;
  kind: 'polygon' | 'line' | 'building';
  feature: CoeditingFeature;
};

const groups = [
  {kind: 'polygon', title: 'Sidewalk polygons', appearance: 'sidewalks'},
  {kind: 'line', title: 'Network lines', appearance: 'network'},
  {kind: 'building', title: 'Building footprints', appearance: 'buildings'},
] as const;

export function ProposalReview({items, selected, located, selectedOnly, disabled, sendDisabled, visible, controls,
  onSelection, onLocate, onSelectedOnly, onSend}: {
  items: ProposalItem[];
  selected: ReadonlySet<string>;
  located?: string;
  selectedOnly: boolean;
  disabled: boolean;
  sendDisabled?: boolean;
  visible: boolean;
  controls: React.ReactNode;
  onSelection: (ids: string[], isolate?: string) => void;
  onLocate: (id: string) => void;
  onSelectedOnly: (value: boolean) => void;
  onSend: () => void;
}) {
  const allCheckbox = React.useRef<HTMLInputElement>(null);
  const allSelected = items.length > 0 && selected.size === items.length;
  React.useEffect(() => {
    if (allCheckbox.current) allCheckbox.current.indeterminate = selected.size > 0 && !allSelected;
  }, [selected.size, allSelected, visible]);

  return <section aria-label="Model prediction review" style={{...ui.panel, marginTop: 8}}>
    <div style={{...ui.row, flexWrap: 'wrap', justifyContent: 'space-between'}}>
      <strong>Results</strong>
      <span role="status" style={ui.helper}>{items.length} {items.length === 1 ? 'proposal' : 'proposals'} · {selected.size} selected</span>
    </div>
    {controls}
    {visible && !!items.length && <>
      <div style={{...ui.row, flexWrap: 'wrap', justifyContent: 'space-between', margin: '8px 0 4px'}}>
        <label style={ui.row}>
          <input ref={allCheckbox} type="checkbox" checked={allSelected} disabled={disabled}
            onChange={event => onSelection(event.currentTarget.checked ? items.map(item => item.id) : [])}/>
          Select all
        </label>
        <label style={ui.row}>
          <input type="checkbox" checked={selectedOnly} disabled={disabled}
            onChange={event => onSelectedOnly(event.currentTarget.checked)}/>
          Selected only on map
        </label>
      </div>
      <p style={ui.helper}>{selectedOnly && !selected.size && !located
        ? 'Select a proposal or click its name to preview it on Autark.' : 'Click a name to locate it on Autark.'}</p>
      <div role="group" aria-label="Predictions to add" style={{maxHeight: 250, overflowY: 'auto', width: '100%'}}>
        {groups.map(({kind, title, appearance}) => {
          const rows = items.filter(item => item.kind === kind);
          if (!rows.length) return null;
          const count = rows.filter(row => selected.has(row.id)).length;
          const {r, g, b} = appearances[appearance].color;
          return <details key={kind} open>
            <summary style={{...ui.helper, cursor: 'pointer', padding: '5px 3px', background: 'var(--curio-muted-bg, transparent)'}}>
              <strong>{title}</strong> <span style={{float: 'right'}}>{count} of {rows.length} selected</span>
            </summary>
            {rows.map(row => <div key={row.id} style={{display: 'grid', gridTemplateColumns: '24px minmax(0, 1fr) auto', gap: 4,
              alignItems: 'center', background: row.id === located ? 'var(--curio-accent-sky-bg)' : undefined}}>
              <label style={{display: 'grid', placeItems: 'center', minHeight: 28}}>
                <input type="checkbox" aria-label={`Select ${row.label}`} disabled={disabled} checked={selected.has(row.id)}
                  onChange={event => onSelection(event.currentTarget.checked ? [...selected, row.id] : [...selected].filter(id => id !== row.id))}/>
              </label>
              <Button aria-label={`Locate ${row.label}`} aria-pressed={located === row.id} disabled={disabled}
                onClick={() => onLocate(row.id)} style={{display: 'flex', alignItems: 'center', gap: 6, padding: '4px 5px',
                  justifyContent: 'flex-start', borderColor: 'transparent', background: 'transparent', minWidth: 0}}>
                <span aria-hidden="true" style={{width: 10, height: kind === 'line' ? 3 : 8, flexShrink: 0,
                  background: `rgb(${r}, ${g}, ${b})`, border: '1px solid var(--curio-border-strong)'}}/>{row.label}
              </Button>
              <Button aria-label={`Select only ${row.label}`} disabled={disabled} onClick={() => onSelection([row.id], row.id)}
                style={{padding: '4px 8px', borderColor: 'transparent', background: 'transparent', color: 'var(--curio-accent-sky-fg)'}}>Only</Button>
            </div>)}
          </details>;
        })}
      </div>
    </>}
    {!!items.length && <div style={{...ui.row, justifyContent: 'flex-end', marginTop: 8}}>
      <Button disabled={disabled || sendDisabled || !selected.size} onClick={onSend}>
        {selected.size ? `Add ${selected.size} to Map Editor` : 'Add to Map Editor'}
      </Button>
    </div>}
  </section>;
}
