import React from 'react';
import {authHeaders, backend} from './api';
import {Button, modelActionButtonStyle, ui} from './ui';

interface CatalogModel {id: string; name: string}
interface Props {
  selectCatalogModel?: (id: string) => Promise<void>;
  disabled?: boolean;
}

/** Keyboard alternative to a catalog drop, using the same host adoption path. */
export function CatalogModelChooser({selectCatalogModel, disabled = false}: Props) {
  const [open, setOpen] = React.useState(false);
  const [models, setModels] = React.useState<CatalogModel[]>([]);
  const [selected, setSelected] = React.useState('');
  const [loading, setLoading] = React.useState(false);
  const [selecting, setSelecting] = React.useState(false);
  const [error, setError] = React.useState('');
  const alive = React.useRef(true);
  const lock = React.useRef(false);
  const selectId = React.useId();
  React.useEffect(() => {alive.current = true; return () => {alive.current = false;};}, []);
  React.useEffect(() => {
    if (!open || !selectCatalogModel) return;
    const controller = new AbortController();
    setLoading(true); setError(''); setModels([]); setSelected('');
    void Promise.all(['/api/packages?kind=model', '/api/packages/catalog?kind=model'].map(async path => {
      const response = await fetch(backend() + path, {headers: authHeaders(), cache: 'no-store', signal: controller.signal});
      if (!response.ok) throw Error(`Could not load the Model Catalog (HTTP ${response.status}).`);
      const value = await response.json();
      if (!Array.isArray(value?.packages)) throw Error('Model Catalog returned an unreadable model list.');
      return value.packages;
    })).then(lists => {
      if (controller.signal.aborted) return;
      const entries = new Map<string, CatalogModel>();
      for (const entry of lists.flat()) {
        if (entry?.kind !== 'model' || typeof entry.packageId !== 'string'
          || !/^[a-zA-Z0-9_.-]+$/.test(entry.packageId) || typeof entry.name !== 'string' || !entry.name.trim()) continue;
        // Installed identity/name wins when the shared catalog also lists it.
        if (!entries.has(entry.packageId)) entries.set(entry.packageId, {id: entry.packageId, name: entry.name});
      }
      setModels([...entries.values()].sort((a, b) => a.name.localeCompare(b.name)));
    }).catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : String(cause));
    }).finally(() => {if (!controller.signal.aborted) setLoading(false);});
    return () => controller.abort();
  }, [open, !!selectCatalogModel]);

  async function load() {
    if (!selectCatalogModel || disabled || loading || !selected || lock.current) return;
    lock.current = true; setSelecting(true); setError('');
    try {await selectCatalogModel(selected);}
    catch (cause) {if (alive.current) setError(cause instanceof Error ? cause.message : String(cause));}
    finally {lock.current = false; if (alive.current) setSelecting(false);}
  }
  if (!selectCatalogModel) return null;
  return <details open={open} onToggle={event => setOpen(event.currentTarget.open)} style={{marginTop: 4}}>
    <summary style={{...ui.helper, fontWeight: 600, cursor: 'pointer'}}>Choose a catalog model</summary>
    <div style={{marginTop: 6}} aria-busy={loading || selecting}>
      <label htmlFor={selectId} style={ui.helper}>Catalog model</label>
      <div style={{...ui.row, marginTop: 4}}>
        <select id={selectId} value={selected} disabled={disabled || loading || selecting || !models.length}
          onChange={event => setSelected(event.target.value)} style={{...ui.input, flex: 1, minWidth: 0}}>
          <option value="">Choose a model…</option>
          {models.map(model => <option key={model.id} value={model.id}>{model.name}</option>)}
        </select>
        <Button style={modelActionButtonStyle} disabled={disabled || loading || selecting || !selected}
          onClick={() => void load()}>Load model</Button>
      </div>
      {loading && <p role="status" style={ui.helper}>Loading catalog models…</p>}
      {selecting && <p role="status" style={ui.helper}>Checking model selection…</p>}
      {!loading && !error && !models.length && <p style={ui.helper}>No catalog models are available.</p>}
      {error && <p role="alert" style={ui.error}>{error}</p>}
    </div>
  </details>;
}
