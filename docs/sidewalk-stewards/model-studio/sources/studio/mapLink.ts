import {authHeaders, backend} from './recife/learning/api';
import {editorId, polygonLayer, studioId, request} from './editor';
import {defaultScore, preparePredictionCode, readSettings, validScore, writeSettings} from './settings';
import binding from './binding.json';

const mapId = 'inspect-network';
const selectionEdge = 'west-loop-studio-map-selection';

type Edge = {id: string; type?: string; source: string; target: string; sourceHandle: string; targetHandle: string};
type Widget = {name: string; value?: unknown; default?: unknown};
type Node = {id: string; type: string; content: string; metadata?: {widgets?: Widget[]}};
type Spec = {dataflow: {nodes: Node[]; edges: Edge[]}};

function connection(spec: Spec) {
  const {nodes, edges} = spec.dataflow;
  const map = nodes.find(node => node.id === mapId && node.type === 'curio.builtin/autk-grammar');
  const editor = nodes.find(node => node.id === editorId && node.type === 'curio.builtin/edit-features');
  const studio = nodes.find(node => node.id === studioId && node.type === 'curio.sidewalk-model-studio/model-studio');
  if (!map || !editor || !studio || !edges.some(edge => edge.source === studio.id && edge.target === editor.id && edge.type !== 'Interaction')
      || !edges.some(edge => edge.source === editor.id && edge.target === map.id && edge.type !== 'Interaction')) {
    throw Error('The map or Map Editor connection changed.');
  }
  return {map, studio, edges};
}

const linked = (edges: Edge[]) => edges.some(edge => edge.type === 'Interaction'
  && [edge.source, edge.target].includes(mapId) && [edge.source, edge.target].includes(studioId));

const retiredWidgets = new Set(['model', 'pilot_window', 'minimum_score']);

function needsStudioUpdate(studio: Node) {
  return studio.metadata?.widgets?.some(widget => retiredWidgets.has(widget.name))
    || /\[!! (model|pilot_window|minimum_score) !!\]/.test(studio.content);
}

function migrateStudio(studio: Node) {
  const widgets = studio.metadata?.widgets ?? [];
  const priorWindow = widgets.find(widget => widget.name === 'pilot_window');
  const windowName = String(priorWindow?.value ?? priorWindow?.default ?? '');
  const priorScore = widgets.find(widget => widget.name === 'minimum_score');
  const value = priorScore?.value ?? priorScore?.default;
  const settings = readSettings(studio.content);
  const score = validScore(settings.geoaiScore) ? settings.geoaiScore
    : validScore(value) ? Math.round(value * 100) / 100 : defaultScore;
  const caseName = Object.hasOwn(binding.tiles, windowName) ? windowName : binding.coveredTiles[0];
  const content = preparePredictionCode(studio.content.replace(/^selected = \[!! model !!\]$/m, 'selected = "Both models"'), caseName, score);
  return {...studio, content: writeSettings(content, {...settings, geoaiScore: score}),
    metadata: {...studio.metadata, widgets: widgets.filter(widget => !retiredWidgets.has(widget.name))}};
}

export async function hasMapLink(flowId: string, signal: AbortSignal) {
  const route = `/api/projects/${encodeURIComponent(flowId)}`;
  const live = await request(route, signal);
  const {edges, studio} = connection(live.spec);
  return linked(edges) && !needsStudioUpdate(studio);
}

export async function connectMap(flowId: string, signal: AbortSignal) {
  const route = `/api/projects/${encodeURIComponent(flowId)}`;
  const {project, spec} = await request(route, signal);
  const {map, studio, edges} = connection(spec);
  const mapLinked = linked(edges);
  const updateStudio = needsStudioUpdate(studio);
  if (mapLinked && !updateStudio) return;
  const grammar = JSON.parse(map.content);
  const sidewalk = grammar.map?.layerRefs?.find((layer: {dataRef: string}) => layer.dataRef === polygonLayer);
  if (!sidewalk || (!mapLinked && edges.some(edge => edge.id === selectionEdge)) || project.id !== flowId
      || !Number.isInteger(project.spec_revision)) throw Error('The existing map could not be matched.');
  sidewalk.isPick = true;
  sidewalk.selectFields = [...new Set([...(sidewalk.selectFields ?? []), 'feature_id'])];
  const next = {...spec, dataflow: {
    ...spec.dataflow,
    nodes: spec.dataflow.nodes.map((node: Node) => {
      if (node.id === studio.id && updateStudio) return migrateStudio(studio);
      return node.id === map.id && !mapLinked ? {...node, content: JSON.stringify(grammar)} : node;
    }),
    edges: mapLinked ? edges : [...edges, {id: selectionEdge, type: 'Interaction', source: studio.id, target: map.id,
      sourceHandle: 'in/out', targetHandle: 'in/out'}],
  }};
  const response = await fetch(backend() + route, {method: 'PUT', headers: authHeaders(), signal,
    body: JSON.stringify({spec: next, baseRevision: project.spec_revision})});
  if (!response.ok) throw Error(`Curio could not connect the map selection (HTTP ${response.status}).`);
  const saved = await response.json();
  const confirmed = connection(saved.spec);
  if (saved.id !== flowId || !linked(confirmed.edges) || needsStudioUpdate(confirmed.studio)) {
    throw Error('Curio did not confirm the Studio connections and controls.');
  }
}
