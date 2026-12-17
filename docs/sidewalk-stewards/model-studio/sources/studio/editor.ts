import type {CoeditingCollection, CoeditingLayers} from './recife/coeditingGeometry';
import {authHeaders, backend} from './recife/learning/api';
import {fetchData} from './recife/resourceResolver';

export const studioId = 'model-studio';
export const editorId = 'building-proposal-map-editor';
export const polygonLayer = 'editable_sidewalk_polygons';
export const networkLayer = 'editable_pedestrian_network';
export const buildingLayer = 'building_footprint_proposals';
export const sidewalkLayer = 'sidewalk_stewards_proposals';

export interface Artifact {
  path: string;
  dataType: string;
}

export async function request(path: string, signal: AbortSignal) {
  const response = await fetch(backend() + path, {headers: authHeaders(), cache: 'no-store', signal});
  if (!response.ok) throw Error(`Could not read the committed workflow (HTTP ${response.status}).`);
  return response.json();
}

function editorLayers(raw: unknown): Map<string, CoeditingCollection> {
  const layers = new Map<string, CoeditingCollection>();
  function visit(value: any, depth: number) {
    if (depth > 8) throw Error('The committed layers have too many wrappers.');
    if (Array.isArray(value)) {
      value.forEach(item => visit(item, depth + 1));
      return;
    }
    if (!value || typeof value !== 'object') return;
    if (['outputs', 'list', 'dict'].includes(value.dataType)) {
      visit(value.data, depth + 1);
      return;
    }
    const name = value.layerName ?? value.outputTableName ?? value.name;
    const geometry = value.geojson ?? value.data;
    const collection = typeof geometry === 'string' ? JSON.parse(geometry) : geometry;
    if (typeof name !== 'string' || collection?.type !== 'FeatureCollection'
        || !Array.isArray(collection.features)) return;
    if (layers.has(name)) throw Error(`The committed output contains two ${name} layers.`);
    layers.set(name, collection);
  }
  visit(raw, 0);
  return layers;
}

export type SavedEditor = {
  input: Artifact;
  layers: CoeditingLayers;
  featureLayers: ReadonlyMap<string, CoeditingCollection>;
  buildingIds: unknown[];
};

export async function readEditorOutput(input: Artifact, signal: AbortSignal): Promise<SavedEditor> {
  const values = editorLayers(await fetchData(input.path, signal));
  const polygons = values.get(polygonLayer);
  const network = values.get(networkLayer);
  const buildings = values.get(buildingLayer);
  if (!polygons || !network || !buildings || !values.has('editable_crosswalk_polygons') || !values.has(sidewalkLayer)) {
    throw Error('Commit Map Editor with all five layers connected.');
  }
  return {input, layers: {polygons, network}, featureLayers: values,
    buildingIds: buildings.features.map(feature => feature.properties.proposal_id)};
}

export async function editorReference(flowId: string, signal: AbortSignal): Promise<Artifact> {
  const runtime = await request(`/nodeRuntime?dataflowId=${encodeURIComponent(flowId)}&nodeId=${editorId}`, signal);
  const output = runtime.run?.output;
  if (runtime.run?.status !== 'ok' || typeof output?.path !== 'string' || typeof output?.dataType !== 'string') {
    throw Error('Commit Map Editor to load the editable layers.');
  }
  return {path: output.path, dataType: output.dataType};
}
