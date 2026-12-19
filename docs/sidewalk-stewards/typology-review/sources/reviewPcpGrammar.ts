import {authHeaders, localBackendUrl} from './resourceResolver';

export const layerName = 'west_loop_typology_metrics';
export const legacyTypeAxis = 'Candidate type';
export const measurementAxes = ['Sidewalk pixels', 'Plaza', 'Walkway', 'Meander', 'Fragmented', 'Roadway', 'Vegetation', 'Road mark', 'Uncertain pixels', 'Unresolved'];
const fixedFields = new Set([...measurementAxes, 'case_id', 'context_id']);

type Plot = {mark: string; dataRef: string; axis: string[]; width?: number; margins?: {left: number; right: number}};
type Grammar = {plot: Plot};
type ProjectSpec = {spec: {dataflow: {
  nodes: {id: string; type: string; content: string}[];
  edges: {source: string; sourceHandle?: string; target: string; targetHandle?: string}[];
}}};

export function candidateFields(axis: readonly string[]) {
  return axis.filter(field => !fixedFields.has(field));
}

function plotWithTypes(plot: Plot, types: readonly string[], measures?: readonly string[]) {
  const axis = [...(measures ?? plot.axis.filter(field => fixedFields.has(field))), ...types];
  if (axis.length === 0 || JSON.stringify(axis) === JSON.stringify(plot.axis)) return plot;
  const font = document.createElement('canvas').getContext('2d');
  if (font) font.font = '600 20px Arial';
  const widthOf = (label: string) => font?.measureText(label).width ?? label.length * 11;
  const widths = axis.map(widthOf);
  const left = Math.max(plot.margins?.left ?? 50, Math.ceil(widths[0] / 2) + 16);
  const right = Math.max(plot.margins?.right ?? 70, Math.ceil(widths[widths.length - 1] / 2) + 16);
  const spacing = Math.max(40, ...widths.slice(1).map((width, index) => (widths[index] + width) / 2 + 20));
  const required = left + right + Math.max(320, (axis.length - 1 + 0.2) * spacing);
  const width = Math.max(plot.width ?? 0, Math.ceil(required / 20) * 20);
  return {...plot, axis, width, margins: {...plot.margins, left, right}};
}

/** Update only the linked native plot, using Curio's conditional single-node save. */
export async function syncReviewPcpGrammar(studioId: string, plotId: string, types: readonly string[] | null, signal: AbortSignal, measures?: readonly string[]) {
  const project = /\/dataflow\/([\w-]+)\/?$/.exec(window.location.pathname)?.[1];
  const base = localBackendUrl();
  const headers = authHeaders();
  if (!project || project === 'new' || !headers.Authorization || !base) {
    return {axis: [] as string[], warning: 'Open the local workflow while signed in to update the graph columns.'};
  }
  const path = `${base}/api/projects/${encodeURIComponent(project)}`;
  const response = await fetch(path, {headers, signal, cache: 'no-store', redirect: 'error'});
  if (!response.ok) throw Error('Curio could not read the graph settings.');
  const {spec: {dataflow}}: ProjectSpec = await response.json();
  const node = dataflow.nodes.find(node => node.id === plotId && node.type === 'curio.builtin/autk-grammar');
  const linked = dataflow.edges.some(edge => edge.source === studioId && edge.sourceHandle === 'out' && edge.target === plotId);
  if (!node || !linked) throw Error('The linked native typology graph could not be found.');
  const grammar: Grammar = JSON.parse(node.content);
  const {plot} = grammar;
  if (plot?.mark !== 'parallel-coordinates' || plot.dataRef !== layerName || !Array.isArray(plot.axis)) {
    throw Error('The graph needs the Typology Studio table and parallel coordinates.');
  }
  if (types === null && !measures) return {axis: plot.axis};
  const next = plotWithTypes(plot, types ?? [], measures);
  if (next === plot) return {axis: plot.axis};
  const saved = await fetch(`${path}/history/nodes/${encodeURIComponent(plotId)}/code`, {
    method: 'POST', headers: {...headers, 'Content-Type': 'application/json'}, signal, redirect: 'error',
    body: JSON.stringify({from: node.content, code: JSON.stringify({...grammar, plot: next}, null, 2), label: 'Update typology graph columns'}),
  });
  const axis = [...new Set([...plot.axis, ...next.axis])];
  if (saved.status === 409) return {axis, warning: 'The graph was edited while updating its columns. Reload to sync the current report.'};
  if (!saved.ok) return {axis, warning: 'Curio could not save the generated graph columns.'};
  return {axis};
}
