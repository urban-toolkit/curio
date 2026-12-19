import React from 'react';
import {useEdges, useReactFlow, useStore} from 'reactflow';
import type {SidewalkBehaviorData} from './runtimeTypes';
import type {NativePredictionCandidate, NativePredictionReference, NativePredictionReviewOptions} from './nativeLearningTypes';
import {resolveNativePredictionRow, type PredictionReviewRows} from './nativePredictionGallery';
import {fetchData} from './resourceResolver';
import {ui} from './learning/ui';

/** Ordinary native Python node: the package prepares previews, Simple View renders them. */
export const NATIVE_PREDICTION_ROWS_CODE = `import json
import pandas as pd

columns = ["proposal", "kind", "tile", "model", "id", "image_url", "overlay_url", "interacted"]
values = input_0 if isinstance(input_0, list) else [input_0]
frames = [value for value in values if isinstance(value, pd.DataFrame) and set(columns).issubset(value.columns)]
if len(frames) > 1:
    raise ValueError("Connect one unambiguous prediction preview table.")
if not frames:
    return pd.DataFrame({name: [] for name in columns})
frame = frames[0][columns].copy()
for row_id in frame["id"]:
    identity = json.loads(row_id)
    if not isinstance(identity, list) or not identity or identity[0] != "sidewalk-learning.prediction-gallery/v1":
        raise ValueError("Prediction preview rows need stable Sidewalk proposal identities.")
return frame
`;

const typeOf = (node: any) => String(node?.data?.nodeType || node?.type || '').replace(/@\d+$/, '');
const inputKey = (input: any) => JSON.stringify(input ?? null);
const codeOf = (node: any) => node?.data?.code ?? node?.data?.defaultCode;
const normalizeCode = (code: any) => typeof code === 'string' ? code.trim() : '';
const flowOf = (data: SidewalkBehaviorData) => data.agentsDataflowId
  || (typeof location === 'undefined' ? undefined : location.pathname.match(/^\/dataflow\/([^/]+)/)?.[1]);

/** Native Simple View mirrors its committed render into data.output after setting its visible rows. */
type PredictionRowResolver = (frame: any, index: unknown) => {id: string} | undefined;

function renderedCandidate(view: any, index: unknown, resolveRow: PredictionRowResolver) {
  return view?.data?.output?.code === 'success' ? resolveRow(view.data.output.content, index) : undefined;
}

/** A configured native helper may be executed only while its exact recipe and links remain intact. */
export function nativePredictionReviewLink(getNode: (id: string) => any, edges: any[], prepareId: string, config: NativePredictionReviewOptions) {
  const adapter = getNode(config.adapterNodeId), view = getNode(config.nodeId);
  if (typeOf(adapter) !== 'curio.builtin/python-computation' || typeOf(view) !== 'curio.builtin/vis-simple'
    || normalizeCode(codeOf(adapter)) !== NATIVE_PREDICTION_ROWS_CODE.trim()) return null;
  const feeds = (source: string, target: string) => edges.some(edge => edge.source === source && edge.target === target
    && edge.sourceHandle !== 'in/out' && edge.targetHandle !== 'in/out');
  const interaction = edges.some(edge => edge.sourceHandle === 'in/out' && edge.targetHandle === 'in/out'
    && ((edge.source === prepareId && edge.target === config.nodeId) || (edge.target === prepareId && edge.source === config.nodeId)));
  if (!feeds(prepareId, config.adapterNodeId) || !feeds(config.adapterNodeId, config.nodeId) || !interaction) return null;
  // An unrelated second upstream would change input_0 or the displayed rows.
  if (edges.filter(edge => edge.target === config.adapterNodeId && edge.targetHandle !== 'in/out').length !== 1
    || edges.filter(edge => edge.target === config.nodeId && edge.targetHandle !== 'in/out').length !== 1) return null;
  return {adapter, view};
}

/** Read a native view's actual incoming artifact, rather than interpreting an index in a newer table. */
export async function readNativePredictionFrame(input: any, signal?: AbortSignal): Promise<any> {
  let value = input;
  for (let depth = 0; depth < 8; depth++) {
    if (typeof value === 'string') {try {value = JSON.parse(value);} catch {value = await fetchData(value, signal);} continue;}
    if (value?.path && value.data === undefined) {value = await fetchData(value.path, signal); continue;}
    if (value?.dataType === 'dict') {value = value.data; continue;}
    if (value?.dataType === 'dataframe') return value;
    throw Error('Simple View is still refreshing. Wait for its cards and select one again.');
  }
  throw Error('Simple View has too many nested input references.');
}

/** Run the native extraction recipe through Curio's existing execution API; no flow-state mutation. */
export function executeNativePredictionRows(data: SidewalkBehaviorData, config: NativePredictionReviewOptions, artifact: any): Promise<any> {
  if (!data.pythonInterpreter?.interpretCode) return Promise.reject(Error('Python execution is unavailable for prediction previews.'));
  return new Promise((resolve, reject) => {
    data.pythonInterpreter!.interpretCode(NATIVE_PREDICTION_ROWS_CODE, NATIVE_PREDICTION_ROWS_CODE,
      artifact, ['dict'], (reply: any) => {
        if (!reply?.output?.path || reply.output.dataType !== 'dataframe' || reply.stderr) {
          reject(Error(reply?.stderr || 'The native prediction preview step did not produce image rows.')); return;
        }
        resolve(reply.output);
      }, 'curio.builtin/python-computation', config.adapterNodeId,
      data.workflowName || 'Sidewalk Preparation', data.nodeExecProv || (() => {}), flowOf(data),
      false, 'Prediction previews', [0]);
  });
}

/** Mount only for workflows explicitly configured with the native review branch. */
export function NativePredictionReviewPublisher({data, config, artifact}: {
  data: SidewalkBehaviorData; config: NativePredictionReviewOptions; artifact: any;
}) {
  const graph = useReactFlow(), edges = useEdges();
  const key = JSON.stringify([flowOf(data), data.nodeId, config, artifact]);
  const latest = React.useRef({data, config, artifact, edges, key});
  latest.current = {data, config, artifact, edges, key};
  const [error, setError] = React.useState('');
  const lastOutput = React.useRef<{key: string; output: any} | null>(null);
  React.useEffect(() => {
    if (!artifact) return;
    if (!nativePredictionReviewLink(graph.getNode, edges, data.nodeId, config)) {
      setError('Reconnect Prediction previews and Simple View, keeping the native preview recipe unchanged.'); return;
    }
    let current = true;
    setError('');
    if (lastOutput.current?.key === key) return;
    executeNativePredictionRows(data, config, artifact).then(output => {
      const after = latest.current;
      if (!current || after.key !== key || !nativePredictionReviewLink(graph.getNode, after.edges, after.data.nodeId, after.config)) return;
      lastOutput.current = {key, output};
      after.data.outputCallback(config.adapterNodeId, output);
    }).catch(cause => {if (current) setError(cause instanceof Error ? cause.message : String(cause));});
    return () => {current = false;};
  }, [key, edges]);
  return error ? <p role="alert" style={ui.error}>{error}</p> : null;
}

/** Publish native cards or text through the preview branch, separately from map geometry. */
export function NativeLivePredictionReviewPublisher({data, config, rows, emptyStatus}: {
  data: SidewalkBehaviorData; config: NativePredictionReviewOptions; rows: PredictionReviewRows; emptyStatus: string;
}) {
  const graph = useReactFlow(), edges = useEdges();
  const incoming = useStore(store => store.nodeInternals.get(config.nodeId)?.data?.input?.data);
  const rendered = useStore(store => store.nodeInternals.get(config.nodeId)?.data?.output?.content);
  const lastReplacedRender = React.useRef<unknown>(undefined);
  const [disconnected, setDisconnected] = React.useState(false);
  const {nodeId, outputCallback} = data;
  const content = rows.id.length ? rows : emptyStatus;
  React.useEffect(() => {
    const linked = !!nativePredictionReviewLink(graph.getNode, edges, nodeId, config);
    setDisconnected(!linked);
    if (!linked) return;
    // A native read started before this inline delivery can finish after it.
    // Replace each such result once, even if the desired input is already wired.
    const staleRender = rendered && rendered.data !== content && rendered !== lastReplacedRender.current;
    if (incoming !== content || staleRender) {
      lastReplacedRender.current = rendered;
      outputCallback(config.adapterNodeId, {dataType: typeof content === 'string' ? 'str' : 'dataframe', data: content});
    }
  }, [content, incoming, rendered, graph, edges, nodeId, config.nodeId, config.adapterNodeId, outputCallback]);
  return disconnected
    ? <p role="alert" style={ui.error}>Reconnect Prediction previews and Simple View, keeping the native preview recipe unchanged.</p>
    : null;
}

type PredictionSelection = {
  input: string;
  controller: AbortController;
  frame: Promise<any>;
  rows: Map<string, number>;
};

/** Each native Simple View click toggles one proposal in the pending batch. */
export function NativePredictionSelection({data, config, frame, reference, candidates, resolveRow, onSelection, onCardClick, resetKey}: {
  data: SidewalkBehaviorData; config: NativePredictionReviewOptions; frame: any;
  reference?: NativePredictionReference; candidates?: NativePredictionCandidate[];
  resolveRow?: PredictionRowResolver;
  onSelection?: (ids: string[], guard?: () => Promise<void>) => void;
  onCardClick?: (id: string) => void;
  resetKey?: number;
}) {
  const graph = useReactFlow(), edges = useEdges();
  const events = Array.isArray(data.interactions) ? data.interactions as any[] : [];
  const seen = React.useRef(new WeakSet<object>());
  const selection = React.useRef<PredictionSelection | null>(null);
  const context = JSON.stringify([flowOf(data), data.nodeId, config, reference, frame?.data?.id, resetKey]);
  const active = React.useRef({context, data, config, edges, onSelection, onCardClick});
  active.current = {context, data, config, edges, onSelection, onCardClick};
  const discard = () => {
    selection.current?.controller.abort();
    selection.current = null;
  };
  const clear = () => {
    discard();
    active.current.onSelection?.([]);
  };
  React.useEffect(() => {
    for (const entry of events) if (entry?.details?.images_click && typeof entry.details.images_click === 'object') seen.current.add(entry.details.images_click);
    clear();
    return discard;
  }, [context]);
  React.useEffect(() => {
    const link = nativePredictionReviewLink(graph.getNode, edges, data.nodeId, config);
    if (!link) {clear(); return;}
    if (!frame?.data?.id?.length) return;
    const resolve: PredictionRowResolver = resolveRow ?? ((actual, index) =>
      reference ? resolveNativePredictionRow(actual, index, reference, candidates ?? []) : undefined);
    const incoming = link.view.data.input;
    const capturedInput = inputKey(incoming);
    if (selection.current && selection.current.input !== capturedInput) clear();
    const event = events.slice().reverse().find(entry => entry.nodeId === config.nodeId && entry.priority === 1 && entry.details?.images_click);
    const click = event?.details?.images_click;
    if (!click || typeof click !== 'object' || seen.current.has(click)) return;
    seen.current.add(click);
    if (click.type !== 'POINT' || !Array.isArray(click.data) || click.data.length !== 1) {clear(); return;}
    const row = click.data[0];
    const displayed = renderedCandidate(link.view, row, resolve);
    if (!displayed) {clear(); return;}
    active.current.onCardClick?.(displayed.id);
    if (!active.current.onSelection) return;
    if (!selection.current) {
      const controller = new AbortController();
      selection.current = {
        input: capturedInput, controller, frame: readNativePredictionFrame(incoming, controller.signal),
        rows: new Map(),
      };
    }
    const batch = selection.current;
    const currentView = () => {
      const after = active.current;
      if (selection.current !== batch || after.context !== context) return;
      const view = nativePredictionReviewLink(graph.getNode, after.edges, after.data.nodeId, after.config)?.view;
      return view && inputKey(view.data.input) === capturedInput ? view : undefined;
    };
    // Validate against a shared read so clicks made while the gallery is loading keep their order.
    void batch.frame.then(currentFrame => {
      const view = currentView();
      if (!view) return;
      const matchesRow = (actualFrame: any, actualView: any, id: string, index: number) =>
        resolve(actualFrame, index)?.id === id
        && renderedCandidate(actualView, index, resolve)?.id === id;
      if (!matchesRow(currentFrame, view, displayed.id, row)) {clear(); return;}
      const rows = new Map(batch.rows);
      if (rows.has(displayed.id)) rows.delete(displayed.id);
      else rows.set(displayed.id, row);
      const matches = (actualFrame: any, actualView: any) =>
        [...rows].every(([id, index]) => matchesRow(actualFrame, actualView, id, index));
      batch.rows = rows;
      if (!rows.size) {active.current.onSelection?.([]); return;}
      const guard = async () => {
        const before = currentView();
        if (!before || batch.rows !== rows || !matches(currentFrame, before)) {
          throw Error('Simple View changed. Select the current cards before adding them.');
        }
        const checked = await readNativePredictionFrame(before.data.input);
        const after = currentView();
        if (!after || batch.rows !== rows || !matches(checked, after)) {
          throw Error('The selected predictions are no longer current. Select the current cards before adding them.');
        }
      };
      active.current.onSelection?.([...rows.keys()], guard);
    }).catch(() => {if (currentView()) clear();});
  }, [data.interactions, context, edges]);
  return null;
}

export function SelectedPredictionPreviews({rows, indices}: {
  rows: PredictionReviewRows; indices: number[];
}) {
  const first = indices[0];
  return <>
    <p style={ui.helper}>{indices.length} selected · Tile {rows.tile[first]} · {rows.model[first]}</p>
    <ul aria-label="Selected predictions" tabIndex={0} style={{
      display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, 128px), 1fr))',
      gap: 8, listStyle: 'none', margin: '6px 0', padding: 2, maxHeight: 228, overflowY: 'auto',
    }}>
      {indices.map(index => (
        <li key={rows.id[index]} style={{minWidth: 0}}>
          <figure style={{margin: 0}}>
            <img alt={`Preview of ${rows.proposal[index]}`} src={rows.overlay_url[index]}
              style={{display: 'block', width: '100%', aspectRatio: '16 / 9', objectFit: 'contain',
                borderRadius: 'var(--curio-radius-sm)'}}/>
            <figcaption style={ui.helper}>{rows.proposal[index]}</figcaption>
          </figure>
        </li>
      ))}
    </ul>
  </>;
}
