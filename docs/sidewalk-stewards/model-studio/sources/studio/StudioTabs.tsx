import React from 'react';
import {Button, Icon, ui} from './recife/learning/ui';

export type StudioTab = 'apply' | 'train';
const label = {apply: 'Apply', train: 'Train'} as const;

export function StudioTabs({id, active, canTrain, onChange}: {
  id: string; active: StudioTab; canTrain: boolean; onChange: (tab: StudioTab) => void;
}) {
  const tabs: StudioTab[] = canTrain ? ['apply', 'train'] : ['apply'];
  function moveFocus(event: React.KeyboardEvent<HTMLButtonElement>, tab: StudioTab) {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    const next = event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs[tabs.length - 1]
      : tabs.find(item => item !== tab) ?? tab;
    onChange(next);
    document.getElementById(`${id}-tab-${next}`)?.focus();
  }
  return <div role="tablist" aria-label="Model Studio" style={{display: 'flex', gap: 10,
    borderBottom: '1px solid var(--curio-border)'}}>
    {tabs.map(tab => <button key={tab} type="button" role="tab" id={`${id}-tab-${tab}`}
      aria-controls={`${id}-panel-${tab}`} aria-selected={active === tab} tabIndex={active === tab ? 0 : -1}
      onClick={() => onChange(tab)} onKeyDown={event => moveFocus(event, tab)}
      style={{font: 'inherit', fontWeight: 600, cursor: 'pointer', padding: '6px 9px',
        background: 'transparent', color: active === tab ? 'var(--curio-text-primary)' : 'var(--curio-text-secondary)',
        border: 0, borderBottom: `2px solid ${active === tab ? 'var(--curio-accent-sky-fg)' : 'transparent'}`}}>
      {label[tab]}
    </button>)}
  </div>;
}

export function StudioModelPicker({model, disabled, onChange, version, versionLabel, settings}: {
  model: 'sidewalk' | 'geoai'; disabled: boolean; onChange: (value: string) => void;
  version?: string; versionLabel?: string; settings: React.ReactNode;
}) {
  const [open, setOpen] = React.useState(false);
  const settingsId = React.useId();
  const displayVersion = version ?? 'None selected';
  const shortVersion = displayVersion.length > 20 ? displayVersion.slice(0, 12) + '…' : displayVersion;
  return <>
    <div style={{...ui.row, justifyContent: 'space-between', columnGap: 8, minWidth: 0}}>
      <label style={{...ui.row, flexWrap: 'nowrap', minWidth: 0, maxWidth: '100%'}}>
        <span>Model</span>
        <span style={{position: 'relative', minWidth: 0}}>
          <select style={{...ui.input, display: 'block', appearance: 'none', maxWidth: '100%',
            paddingInlineStart: 8, paddingInlineEnd: 30}}
            value={model} disabled={disabled} onChange={event => onChange(event.target.value)}>
            <option value="sidewalk">Sidewalk Stewards</option>
            <option value="geoai">GeoAI buildings</option>
          </select>
          <svg aria-hidden="true" width="10" height="10" viewBox="0 0 10 10" fill="none"
            style={{position: 'absolute', insetInlineEnd: 10, top: '50%', transform: 'translateY(-50%)',
              pointerEvents: 'none', color: 'var(--curio-text-secondary)'}}>
            <path d="M1.5 3.5 5 7 8.5 3.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
        </span>
      </label>
      <div style={{display: 'flex', flexDirection: 'column', alignItems: 'flex-start', overflowWrap: 'anywhere'}}>
        <span style={ui.helper}>Active version</span>
        <output aria-label="Active model version" title={versionLabel ? `${versionLabel} · ${displayVersion}` : displayVersion}
          style={{fontWeight: 600, fontSize: 'var(--curio-font-size-xs)'}}>{shortVersion}</output>
      </div>
      <Button selected={open} aria-expanded={open} aria-controls={settingsId}
        style={{flexShrink: 0}} onClick={() => setOpen(value => !value)}>
        <Icon name="settings"/>Model settings
      </Button>
    </div>
    <div role="region" aria-label="Model settings" id={settingsId} hidden={!open}
      style={{...ui.panel, flexShrink: 0, minWidth: 0, padding: 12, background: 'var(--curio-card-bg)'}}>
      {settings}
    </div>
  </>;
}
