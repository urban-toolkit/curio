import {useEffect, useState} from 'react';
import {authHeaders, backendUrl} from './resourceResolver';
import type {EvidenceLayer} from './typologySwipeRecords';
import manifest from '../manifest.json';
const evidencePackage = manifest.id + '@1';
export const program = 'chicago-typology-swipe';
export const styles = `
section.${program} {
  min-width: 0;
  color: var(--curio-text-primary);
  background: var(--curio-card-bg);
  font: var(--curio-font-size-md)/1.45 var(--curio-font-family);
}
.${program} * { box-sizing: border-box; }
.${program} [hidden] { display: none !important; }
.${program} :is(button,select,input,textarea) { font: inherit; color: inherit; }
.${program} :is(h2,h3,p) { margin: 0; }
.${program} h2 { font-size: 1.2rem; font-weight: 650; }
.${program} h3 { font-size: var(--curio-font-size-lg); font-weight: 620; }
.${program} button {
  background: var(--curio-card-bg);
  border: 1px solid var(--curio-border-strong);
  border-radius: var(--curio-radius-sm);
  min-height: 32px;
  padding: 6px 10px;
  font-weight: 570;
  cursor: pointer;
}
.${program} button:hover:not(:disabled) { background: var(--curio-surface-muted); }
.${program} button:disabled { opacity: .5; cursor: default; }
.${program} :is(button,input,select,textarea):focus-visible { outline: 2px solid var(--curio-focus-ring); outline-offset: 2px; }
.${program} button[aria-pressed=true] {
  background: var(--curio-accent-sky-bg);
  border-color: var(--curio-accent-sky-fg);
  color: var(--curio-accent-sky-fg);
}
.${program} button.primary {
  color: var(--curio-text-on-dark);
  background: var(--curio-top-bar-bg);
  border-color: var(--curio-top-bar-bg);
}
.${program} button.primary:hover:not(:disabled) { background: var(--curio-top-bar-bg-hover); }
.${program} button.audit-action {
  min-width: min(112px, 100%);
  max-width: 100%;
  padding: 5px 14px;
  font-weight: 600;
  line-height: 20px;
}
.${program} button.match {
  color: var(--curio-success-text);
  color: color-mix(in srgb, var(--curio-success-text) 83%, black);
  border-color: transparent;
  background: var(--curio-success-bg);
}
.${program} button.match:hover:not(:disabled) {
  background: var(--curio-success-bg);
  border-color: currentColor;
}
.${program} button.flag {
  color: var(--curio-warning-text);
  border-color: transparent;
  background: var(--curio-warning-bg);
}
.${program} button.flag:hover:not(:disabled) {
  background: var(--curio-warning-bg);
  border-color: var(--curio-warning-text);
}
.${program} .review-body {
  padding: 8px;
  display: grid;
  gap: 9px;
}
.${program} .studio-batch {
  padding: 6px 8px 9px;
  align-items: center;
}
.${program} .studio-progress { display: grid; gap: 3px; text-align: right; font-variant-numeric: tabular-nums; }
.${program} .studio-progress progress { width: 100%; height: 5px; accent-color: var(--curio-success-text); }
.${program} .studio-views {
  display: flex;
  gap: 12px;
  padding: 0 8px;
  border-bottom: 1px solid var(--curio-border);
}
.${program} .studio-views button {
  background: transparent;
  border: 0;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  min-width: 0;
  padding: 5px 3px;
}
.${program} .studio-views button[aria-pressed=true] {
  background: transparent;
  color: var(--curio-text-primary);
  border-bottom-color: var(--curio-focus-ring);
}
.${program} .review-line { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.${program} .review-header { justify-content: space-between; }
.${program} .review-header > button { width: auto; flex: none; }
.${program} .review-state { color: var(--curio-text-secondary); font-size: var(--curio-font-size-sm); }
.${program} .review-line > button { width: auto; }
.${program} .evidence-layers { gap: 6px 12px; }
.${program} .evidence-layers label {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--curio-font-size-sm); cursor: pointer;
}
.${program} .evidence-layers input { margin: 0; accent-color: var(--curio-focus-ring); }
.${program} .evidence-key { display: inline-block; width: 11px; height: 5px; border-radius: 1px; }
.${program} .evidence-key.mask { background: #32cbdf; }
.${program} .evidence-key.network { background: #ffad48; height: 3px; }
.${program} .evidence-key.review-boundary { border: 1px solid #468574; background: #71e6bc; height: 8px; }
.${program} .evidence-key.issue-mark { background: #176ccb; }
/* Keep the shared map grid and batch selection visible over the evidence crop. */
:has(> [data-typology-map-evidence][data-review-spotlight-active])
  > svg[data-curio-tile-spotlight] {
  z-index: 31 !important;
}
.${program} .case-id { font-size: 1.45rem; line-height: 1.15; font-variant-numeric: tabular-nums; }
.${program} .decision-actions { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); gap: 6px; }
.${program} .decision-actions button { min-width: 0; white-space: normal; }
.${program} [data-review-case-grid] { border-top: 1px solid var(--curio-border); padding-top: 8px; }
.${program} .review-options { border-top: 1px solid var(--curio-border); padding-top: 6px; }
.${program} :is(.review-options, .candidate-results) > .pad { padding: 6px 0 0; }
.${program} .pad { padding: 8px; display: grid; gap: 8px; }
.${program} .quiet { color: var(--curio-text-secondary); font-size: var(--curio-font-size-md); }
.${program} .cue {
  touch-action: pan-y;
  user-select: none;
  padding: 8px 10px;
  background: var(--curio-surface-muted);
  border-radius: var(--curio-radius-sm);
}
.${program} .cue[data-swipe-ready=true] { cursor: grab; }
.${program} .cue[data-dragging=true] { cursor: grabbing; }
.${program} .cue[data-swipe=left] { box-shadow: inset 3px 0 var(--curio-warning-text); }
.${program} .cue[data-swipe=right] { box-shadow: inset -3px 0 var(--curio-success-text); }
.${program} .cue.locked { cursor: default; user-select: text; }
.${program} .label { display: grid; gap: 4px; font-size: var(--curio-font-size-md); }
.${program} :is(textarea,input,select) {
  padding: 6px 8px;
  border: 1px solid var(--curio-border-strong);
  background: var(--curio-card-bg);
  border-radius: var(--curio-radius-sm);
  min-width: 0;
}
.${program} textarea { width: 100%; min-height: 48px; }
.${program} details > summary { cursor: pointer; }
.${program} .warning { color: var(--curio-warning-text); font-size: var(--curio-font-size-md); }
@media (pointer:coarse) { .${program} button { min-height: 44px; } }
`;

export function useLocalImage(caseId: string, kind: EvidenceLayer, enabled: boolean) {
  const asset = `${caseId}-${kind}.jpg`;
  const [result, setResult] = useState<{ asset: string; url?: string; error?: string }>();
  useEffect(() => {
    setResult(undefined);
    if (!enabled) return;
    const abort = new AbortController();
    let objectUrl: string | undefined;
    async function load() {
      try {
        const url = new URL(backendUrl());
        if (!['http:', 'https:'].includes(url.protocol) || !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
          || !['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)) {
          throw Error('Open this review on the local Curio server.');
        }
        const res = await fetch(new URL(`/api/packages/${evidencePackage}/file/sources/evidence/${asset}`, url), {
          signal: abort.signal, headers: authHeaders(), redirect: 'error', cache: 'no-store',
        });
        if (!res.ok || !(res.headers.get('content-type') ?? '').startsWith('image/jpeg')) {
          throw Error('The saved evidence image is unavailable.');
        }
        const blob = await res.blob();
        if (abort.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob);
        setResult({ asset, url: objectUrl });
      } catch (cause) {
        if (!abort.signal.aborted) setResult({ asset, error: cause instanceof Error ? cause.message : 'Could not read local evidence.' });
      }
    }
    void load();
    return () => { abort.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [asset, enabled]);
  return result?.asset === asset ? result : undefined;
}
