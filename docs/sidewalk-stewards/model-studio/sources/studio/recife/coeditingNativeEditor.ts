import {
  editFeaturesCode, readEditFeaturesCode, type FeatureEdit, type EditValue, type Geometry,
} from '../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/editFeatures';
import {areaProblem} from '../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/areaCheck';
import {api, authHeaders, backend} from './learning/api';
import {coeditingNames, featureIndex, type CoeditingFeature, type CoeditingLayers, type CoeditingOptions} from './coeditingGeometry';
import {
  buildRegionalNetworkScope, networkReview, networkReviewLayers, regionalNetworkReview,
  type NetworkSuggestionSettings,
} from './coeditingNetwork';
import {SOURCE_POLYGON_ID, SOURCE_POLYGON_GEOMETRY, type CoeditingSuggestion} from './coeditingSuggestions';
import {predictionLayers} from './nativeLearningPredictions';
import {nativePolygonSignature, REGIONAL_TRAINING_LABEL} from './nativeTrainingLabels';
import {joinCoeditingRelations} from './coeditingSpatialJoin';
import {regionalPredictionForTile, type NativeLearningOptions, type NativePredictionCandidate, type NativePredictionReference} from './nativeLearningTypes';
import type {Tile} from './learning/types';
import {regionalTileSelection} from './useRegionalTileSelection';

type NativeOptions = CoeditingOptions;
type NativeEditRead = Exclude<ReturnType<typeof readEditFeaturesCode>, {problem: string}>;

export interface NativeLineAcceptance {
  editorNodeId: string;
  editorCode: string;
  preparationCode?: string;
  warning?: string;
}

function readEditor(code: string): NativeEditRead {
  const read = readEditFeaturesCode(code);
  if ('problem' in read) throw Error(`Map Editor code could not be read: ${read.problem}`);
  return read;
}

function lineAdd(feature: CoeditingFeature, options: NativeOptions): FeatureEdit {
  const {network, idKey} = coeditingNames(options);
  const id = feature.properties[idKey];
  if (feature.geometry?.type !== 'LineString' || !Array.isArray(feature.geometry.coordinates)
    || feature.geometry.coordinates.length < 2 || !feature.geometry.coordinates.every((point: any) =>
      Array.isArray(point) && point.length === 2 && point.every(Number.isFinite)
      && Math.abs(point[0]) <= 180 && Math.abs(point[1]) < 85.06)) {
    throw Error('The suggested line needs valid longitude/latitude geometry.');
  }
  if (!((typeof id === 'string' && id) || (typeof id === 'number' && Number.isFinite(id)))) {
    throw Error(`The suggested line needs a stable ${idKey}.`);
  }
  const values: Record<string, EditValue> = {display_value: 1};
  for (const [key, value] of Object.entries(feature.properties)) {
    if (key === idKey) continue;
    if (value === null || typeof value === 'string' || typeof value === 'boolean'
      || (typeof value === 'number' && Number.isFinite(value))) values[key] = value;
    else throw Error(`The suggested line property ${key} cannot be stored by Map Editor.`);
  }
  return {op: 'add', layer: network, id, geometry: feature.geometry, crs: 'EPSG:4326', values,
    label: 'Accept sidewalk network line'};
}

function appendEdits(code: string, edits: FeatureEdit[], options: NativeOptions, allowNewLayerKey = false): string {
  if (!edits.length) return code;
  const read = readEditor(code);
  const {idKey} = coeditingNames(options);
  const settings = read.settings ?? {};
  const keys = {...settings.keys};
  for (const layer of new Set(edits.map(edit => edit.layer ?? settings.layer))) {
    if (!layer) throw Error('Choose a named native layer before adding edits.');
    const usesFallbackKey = !allowNewLayerKey || layer === settings.layer
      || settings.edits?.some(edit => (edit.layer ?? settings.layer) === layer);
    const existingKey = settings.keys?.[layer] || (usesFallbackKey ? settings.key : undefined);
    if (existingKey && existingKey !== idKey) {
      throw Error('The native layer uses a different feature ID in Map Editor. Check its layer settings.');
    }
    keys[layer] = idKey;
  }
  return editFeaturesCode({...settings, keys,
    edits: [...(settings.edits ?? []), ...edits]}, read.circles, read.comments);
}

/** Reuse the native reader/writer, including comments and unrelated edit state. */
export function buildNativeLineEdits(code: string, features: CoeditingFeature[], options: NativeOptions): string {
  const read = readEditor(code);
  const {network} = coeditingNames(options);
  const additions: FeatureEdit[] = [];
  for (const feature of features) {
    const edit = lineAdd(feature, options);
    const previous = [...(read.settings?.edits ?? []), ...additions].find(item =>
      item.op === 'add' && (item.layer ?? read.settings?.layer) === network && item.id === edit.id);
    if (previous) {
      if (previous.enabled !== false && JSON.stringify(previous) === JSON.stringify(edit)) continue;
      throw Error('A different Map Editor edit already uses this line ID. Review the existing edit.');
    }
    additions.push(edit);
  }
  return appendEdits(code, additions, options);
}

/** Only artifact envelopes prove execution freshness; row properties never do. */
function inputHasUniqueArtifact(input: unknown, expectedPath: unknown): boolean {
  if (typeof expectedPath !== 'string' || !expectedPath) return false;
  const paths: string[] = [];
  const referenceKeys = new Set(['path', 'dataType', 'layerName', 'outputTableName', 'layerType', 'metadata']);
  let visited = 0, invalid = false;
  const visit = (value: any, depth = 0): void => {
    if (++visited > 1000 || depth > 12) { invalid = true; return; }
    if (typeof value === 'string') {
      try { visit(JSON.parse(value), depth + 1); }
      catch { if (value) paths.push(value); }
      return;
    }
    if (!value || typeof value !== 'object' || Array.isArray(value)) return;
    if (typeof value.path === 'string' && value.path && value.data === undefined
      && Object.keys(value).every(key => referenceKeys.has(key))) {
      paths.push(value.path);
      return;
    }
    if (value.dataType === 'outputs' && Array.isArray(value.data)) {
      for (const child of value.data) visit(child, depth + 1);
    } else if (value.dataType === 'dict') {
      visit(value.data, depth + 1);
    }
  };
  visit(input);
  return !invalid && paths.length === new Set(paths).size && paths.filter(path => path === expectedPath).length === 1;
}

async function codeHash(code: string): Promise<string> {
  // The native reader requires an unindented return line, so dedent is a
  // no-op except for whitespace-only lines (the runtime journal's rule).
  const normalized = code.replace(/^[\t ]+$/gm, '').trim();
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(normalized));
  return Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('');
}

async function readJson(path: string): Promise<any> {
  const response = await fetch(`${backend()}${path}`, {headers: authHeaders(), cache: 'no-store'});
  if (!response.ok) throw Error(`Could not read Map Editor state (HTTP ${response.status}).`);
  return response.json();
}

async function writeJson(path: string, body: unknown): Promise<void> {
  const response = await fetch(`${backend()}${path}`, {
    method: 'POST', headers: authHeaders(), body: JSON.stringify(body),
  });
  if (response.status === 409) throw Error('Map Editor or this workflow changed. Review the latest edits before accepting the line.');
  if (!response.ok) throw Error(`Could not save the native edit (HTTP ${response.status}).`);
}

/** Save package configuration through the existing compare-and-swap node API. */
export async function persistNativeLearningSettings(projectId: string, nodeId: string, from: string, code: string, label = 'Update native polygon learning settings'): Promise<void> {
  if (from === code) return;
  await writeJson(`/api/projects/${encodeURIComponent(projectId)}/history/nodes/${encodeURIComponent(nodeId)}/code`,
    {from, code, label});
}

function nativeEditor(flow: any, preparationNodeId: string, configuredId?: string, downstreamId?: string) {
  const edges = (flow?.edges ?? []).filter((edge: any) => edge.type !== 'Interaction' && edge.sourceHandle !== 'in/out'
    && (downstreamId ? edge.source === preparationNodeId && edge.target === downstreamId : edge.target === preparationNodeId));
  const editors = (flow?.nodes ?? []).filter((node: any) =>
    /^curio\.builtin\/edit-features(?:@\d+)?$/.test(node.type)
    && edges.some((edge: any) => (downstreamId ? edge.target : edge.source) === node.id)
    && (!configuredId || configuredId === node.id));
  if (editors.length !== 1) throw Error('Connect one native Map Editor directly to Model Studio.');
  return editors[0];
}

interface NativeEditorSnapshot {
  id: string;
  code: string;
  codeHash: string;
  committed: boolean;
  output: {path: string; dataType: string};
}

async function readNativeEditorSnapshot(projectId: string, preparationNodeId: string,
  preparationCode: string, input: unknown, options: NativeLearningOptions): Promise<NativeEditorSnapshot> {
  const project = await readJson(`/api/projects/${encodeURIComponent(projectId)}`);
  const flow = project.spec?.dataflow;
  if (flow?.nodes?.find((node: any) => node.id === preparationNodeId)?.content !== preparationCode) {
    throw Error('Sidewalk Preparation changed. Review its latest settings before continuing.');
  }
  const editor = nativeEditor(flow, preparationNodeId, options.networkSuggestions?.editorNodeId, options.downstreamEditorId);
  if (typeof editor.content !== 'string') throw Error('Map Editor has no readable edit list.');
  readEditor(editor.content);
  const runtime = await readJson(`/nodeRuntime?dataflowId=${encodeURIComponent(projectId)}&nodeId=${encodeURIComponent(editor.id)}`);
  const output = runtime.run?.output;
  if (runtime.run?.status !== 'ok' || !inputHasUniqueArtifact(input, output?.path)) {
    throw Error('Commit Map Editor edits before using this geometry.');
  }
  const hash = await codeHash(editor.content);
  return {id: editor.id, code: editor.content, codeHash: hash,
    committed: hash === runtime.run.executedCodeSha256, output: {path: output.path, dataType: output.dataType}};
}

export async function readCommittedNativeEditor(projectId: string, preparationNodeId: string,
  preparationCode: string, input: unknown, options: NativeLearningOptions) {
  const snapshot = await readNativeEditorSnapshot(projectId, preparationNodeId, preparationCode, input, options);
  if (!snapshot.committed) throw Error('Map Editor has uncommitted edits. Commit them before continuing.');
  return snapshot;
}

async function writeNativeAction(projectId: string, snapshot: NativeEditorSnapshot, code: string, label: string): Promise<NativeLineAcceptance> {
  const route = `/api/projects/${encodeURIComponent(projectId)}/history/nodes/${encodeURIComponent(snapshot.id)}`;
  if (code !== snapshot.code) await writeJson(`${route}/code`, {from: snapshot.code, code, label});
  const result: NativeLineAcceptance = {editorNodeId: snapshot.id, editorCode: code};
  try { await writeJson(`${route}/edits`, {label}); }
  catch { result.warning = 'The edit is in Map Editor. Commit edits to publish it and record its run in history.'; }
  return result;
}

function usesRegionalLayers(options: NativeLearningOptions): boolean {
  return !!options.pilotTileId || !!options.regionalLearning && options.polygonLayer === options.regionalLearning.polygonLayer
    && options.networkLayer === options.regionalLearning.networkLayer;
}

export async function assignNativePolygonLabel(projectId: string, preparationNodeId: string,
  preparationCode: string, input: unknown, layers: CoeditingLayers, options: NativeLearningOptions,
  selectedIds: string[], label: string) {
  if (!['Sidewalk', 'Not sidewalk', 'Ignore'].includes(label)) throw Error('Choose a supported training label.');
  const {polygons, idKey} = coeditingNames(options);
  const index = featureIndex(layers.polygons, idKey);
  if (!selectedIds.length || selectedIds.some(id => !index.has(id))) throw Error('Select saved native polygons before assigning a label.');
  const editor = await readCommittedNativeEditor(projectId, preparationNodeId, preparationCode, input, options);
  const ids = [...new Set(selectedIds)].map(id => index.get(id)!.properties[idKey]);
  const column = usesRegionalLayers(options) ? REGIONAL_TRAINING_LABEL : 'label';
  const code = appendEdits(editor.code, [{op: 'set', layer: polygons, ids, column, value: label,
    label: `Label polygons ${label}`}], options, !!options.downstreamEditorId);
  return writeNativeAction(projectId, editor, code, `Label polygons ${label}`);
}

export async function acceptNativePrediction(projectId: string, preparationNodeId: string,
  preparationCode: string, input: unknown, layers: CoeditingLayers, options: NativeLearningOptions,
  reference: NativePredictionReference, chosen: NativePredictionCandidate | NativePredictionCandidate[]) {
  const config = options.readSettings?.(preparationCode) ?? JSON.parse(preparationCode);
  const learning = config.learning;
  const regional = usesRegionalLayers(options);
  const savedReference = regionalPredictionForTile(learning, reference.tileId);
  const referenceMatches = (['runId', 'tileId', 'datasetVersion', 'sourceHash', 'modelVersion', 'editorCodeHash', 'polygonSignature', 'requestHash'] as const)
    .every(key => savedReference?.[key] === reference[key]);
  if (!learning?.modelWorkspaceId || (regional ? !referenceMatches : learning.datasetVersion !== reference.datasetVersion)) {
    throw Error('The training resources changed. Apply the active model again before accepting predictions.');
  }
  const [editor, history, job, dataset] = await Promise.all([
    readCommittedNativeEditor(projectId, preparationNodeId, preparationCode, input, options),
    api(`/studios/${learning.modelWorkspaceId}/history`), api(`/jobs/${reference.runId}`),
    api(`/datasets/${reference.datasetVersion}?view=workspace`),
  ]);
  const metadata = layers.metadata;
  const tile = dataset.tiles?.find((value: any) => value.tileId === reference.tileId);
  if (!tile || tile.sourceHash !== reference.sourceHash || (metadata && (metadata.datasetId !== dataset.datasetId
    || metadata.tileId !== reference.tileId || metadata.sourceHash !== reference.sourceHash || metadata.displayCRS !== 'EPSG:4326'))) {
    throw Error('The native source changed. Apply the model again using matching tile resources.');
  }
  const active = history.entries.find((entry: any) => entry.id === history.activeId);
  if (editor.codeHash !== reference.editorCodeHash || active?.version !== reference.modelVersion || !active?.canInfer
    || nativePolygonSignature(layers, reference.tileId, options, regional) !== reference.polygonSignature) {
    throw Error('The model or native geometry changed. Apply the active model again before accepting predictions.');
  }
  if (job.status !== 'done') throw Error('Wait for this prediction to finish.');
  if (reference.requestHash && job.requestHash !== reference.requestHash) throw Error('The saved prediction request changed. Apply the model again.');
  const prepared = predictionLayers(job, reference, dataset, options);
  const candidates = Array.isArray(chosen) ? chosen : [chosen];
  if (!candidates.length || new Set(candidates.map(candidate => candidate.id)).size !== candidates.length) {
    throw Error('Select distinct prediction features to add.');
  }
  const {polygons, network, idKey} = coeditingNames(options);
  const polygonIds = featureIndex(layers.polygons, idKey), networkIds = featureIndex(layers.network, idKey);
  const edits: FeatureEdit[] = candidates.map(candidate => {
    if (!prepared.candidates.some(value => JSON.stringify(value) === JSON.stringify(candidate))) {
      throw Error('A selected prediction no longer matches the saved model result.');
    }
    const existing = candidate.kind === 'polygon' ? polygonIds : networkIds;
    if (existing.has(candidate.id)) throw Error('This prediction is already in Map Editor.');
    const values = {...candidate.feature.properties};
    delete values[idKey];
    return {op: 'add', layer: candidate.kind === 'polygon' ? polygons : network, id: candidate.id,
      geometry: candidate.feature.geometry, crs: 'EPSG:4326', values, label: 'Accept model prediction'};
  });
  return writeNativeAction(projectId, editor, appendEdits(editor.code, edits, options, !!options.downstreamEditorId), 'Accept model predictions');
}

const GEOAI_LAYER = 'geoai_buildings';
const GEOAI_ID_KEY = 'footprint_id';
const GEOAI_LAYER_CRS = 'EPSG:3395';
const XYZ_TILE_COUNT = 2 ** 19;
const RADIANS = Math.PI / 180;
const MERCATOR_RADIUS = 6378137;
const WGS84_ECCENTRICITY = Math.sqrt(1 - (1 - 1 / 298.257223563) ** 2);

export interface NativeGeoAIProposal {
  id: string;
  geometry: Geometry;
  confidence: number;
}

function tileExtent(tileId: string) {
  if (!/^(0|[1-9][0-9]{0,5})_(0|[1-9][0-9]{0,5})$/.test(tileId)) {
    throw Error('Choose a full-resolution tile in Autark.');
  }
  const [x, y] = tileId.split('_').map(Number);
  if (x >= XYZ_TILE_COUNT || y >= XYZ_TILE_COUNT) throw Error('Choose a valid tile in Autark.');
  const longitude = (column: number) => (column / XYZ_TILE_COUNT) * 360 - 180;
  const latitude = (row: number) => Math.atan(Math.sinh(Math.PI * (1 - 2 * row / XYZ_TILE_COUNT))) / RADIANS;
  return {west: longitude(x), south: latitude(y + 1), east: longitude(x + 1), north: latitude(y)};
}

/** Native Map Editor previews use each feature layer's own coordinates. */
function buildingEditGeometry(geometry: Geometry, extent: ReturnType<typeof tileExtent>, countVertices: () => void): Geometry {
  const parts = geometry?.type === 'Polygon' ? [geometry.coordinates] : geometry?.coordinates;
  if (!['Polygon', 'MultiPolygon'].includes(geometry?.type) || !Array.isArray(parts) || !parts.length) {
    throw Error('Choose a building proposal with polygon geometry.');
  }
  const tolerance = 1e-8; // Account for the inverse projection at shared XYZ edges.
  const projected = parts.map(part => {
    if (!Array.isArray(part) || !part.length) throw Error('This building proposal has an empty polygon.');
    return part.map(ring => {
      if (!Array.isArray(ring) || ring.length < 4) throw Error('This building proposal has an incomplete ring.');
      const vertices = ring.map(point => {
        countVertices();
        if (!Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite)
          || point[0] < extent.west - tolerance || point[0] > extent.east + tolerance
          || point[1] < extent.south - tolerance || point[1] > extent.north + tolerance) {
          throw Error('This building proposal lies outside the selected tile.');
        }
        const [longitude, latitude] = point;
        const phi = latitude * RADIANS;
        const sin = WGS84_ECCENTRICITY * Math.sin(phi);
        const x = MERCATOR_RADIUS * longitude * RADIANS;
        const y = MERCATOR_RADIUS * (Math.log(Math.tan(Math.PI / 4 + phi / 2))
          + WGS84_ECCENTRICITY / 2 * Math.log((1 - sin) / (1 + sin)));
        return [x, y];
      });
      const [first, last] = [vertices[0], vertices[vertices.length - 1]];
      if (first[0] !== last[0] || first[1] !== last[1]) throw Error('This building proposal has an open ring.');
      return vertices;
    });
  });
  const result = {type: geometry.type, coordinates: geometry.type === 'Polygon' ? projected[0] : projected};
  if (areaProblem(result, GEOAI_LAYER_CRS)) throw Error('This building proposal has invalid geometry for Map Editor.');
  return result;
}

export function buildNativeGeoAIEdits(code: string, tileId: string, version: string, selected: readonly NativeGeoAIProposal[]): string {
  if (!/^[0-9a-f]{32}$/.test(version)) throw Error('Select proposals from an applied GeoAI model.');
  if (!selected.length || selected.length > 256 || new Set(selected.map(proposal => proposal.id)).size !== selected.length) {
    throw Error('Select distinct building proposals to add.');
  }
  const extent = tileExtent(tileId);
  const read = readEditor(code);
  const addedIds = new Set((read.settings?.edits ?? [])
    .filter(edit => edit.op === 'add' && (edit.layer ?? read.settings?.layer) === GEOAI_LAYER).map(edit => edit.id));
  let vertices = 0;
  const countVertices = () => {
    if (++vertices > 60_000) throw Error('Select fewer building proposals before adding them.');
  };
  const edits = selected.map((proposal): FeatureEdit => {
    if (!/^geoai-[1-9][0-9]{0,5}$/.test(proposal.id) || !Number.isFinite(proposal.confidence)
      || proposal.confidence < 0 || proposal.confidence > 1) {
      throw Error('A selected building proposal has an invalid identity or confidence.');
    }
    const id = `geoai-prediction:${version}:${tileId}:${proposal.id}`;
    if (addedIds.has(id)) throw Error('This building proposal already has an edit in Map Editor.');
    return {
      op: 'add', layer: GEOAI_LAYER, id,
      geometry: buildingEditGeometry(proposal.geometry, extent, countVertices), crs: GEOAI_LAYER_CRS,
      values: {
        class: 'building', detection_confidence: proposal.confidence, model: 'geoai-trained',
        model_version: version, tile_id: tileId, origin: 'model-prediction',
      },
      label: 'Accept GeoAI building prediction',
    };
  });
  return appendEdits(code, edits, {idKey: GEOAI_ID_KEY}, true);
}

export async function acceptNativeGeoAIPredictions(projectId: string, preparationNodeId: string,
  preparationCode: string, input: unknown, tileId: string, version: string, selected: readonly NativeGeoAIProposal[],
  guard: () => Promise<void>) {
  const config = JSON.parse(preparationCode);
  const mapNodeId = config?.geoAI?.mapNodeId;
  const assertFocused = () => {
    if (config?.geoAI?.adapter !== 'geoai-maskrcnn' || typeof mapNodeId !== 'string'
      || regionalTileSelection(mapNodeId) !== tileId) {
      throw Error('Center Autark on this tile before adding its building proposals.');
    }
  };
  assertFocused();
  const editor = await readCommittedNativeEditor(projectId, preparationNodeId, preparationCode, input, config);
  const code = buildNativeGeoAIEdits(editor.code, tileId, version, selected);
  await guard();
  assertFocused();
  return writeNativeAction(projectId, editor, code, 'Accept GeoAI building predictions');
}

/** Append West Loop building proposals to the existing native editor draft. */
export async function stageBuildingPreview(
  projectId: string, studioId: string, studioCode: string, input: unknown,
  options: NativeLearningOptions, layer: string, tileId: string, windowId: string,
  features: readonly CoeditingFeature[], savedIds: readonly unknown[],
) {
  const snapshot = await readNativeEditorSnapshot(projectId, studioId, studioCode, input, options);
  const {settings} = readEditor(snapshot.code);
  const known = new Set(savedIds);
  for (const edit of settings?.edits ?? []) {
    if ((edit.layer ?? settings?.layer) !== layer) continue;
    if (edit.op === 'add') known.add(edit.id);
    edit.ids?.forEach(id => known.add(id));
  }
  const edits: FeatureEdit[] = [];
  for (const {geometry, properties} of features) {
    const id = properties.proposal_id;
    const score = properties.score;
    if (typeof id !== 'string' || !id.startsWith(`${windowId}-geoai-`)
      || typeof score !== 'number' || !Number.isFinite(score) || score < 0 || score > 1
      || !['Polygon', 'MultiPolygon'].includes(geometry?.type) || areaProblem(geometry, 'EPSG:4326')) {
      throw Error('A building proposal has invalid geometry or metadata. Preview the tile again.');
    }
    if (known.has(id)) continue;
    known.add(id);
    edits.push({op: 'add', id, layer, geometry, crs: 'EPSG:4326', label: 'Add GeoAI building proposal',
      values: {score, pilot_window: windowId, model: 'GeoAI pretrained USA RGB Mask R-CNN', review_status: 'unreviewed'}});
  }
  if (regionalTileSelection(options.mapNodeId) !== tileId) {
    throw Error('Return to the previewed tile before sending proposals.');
  }
  if (!edits.length) return {count: 0};
  const code = appendEdits(snapshot.code, edits, {idKey: 'proposal_id'}, true);
  const result = await writeNativeAction(projectId, snapshot, code, 'Add GeoAI building proposals');
  return {count: edits.length, warning: result.warning};
}

function replacementEdits(suggestion: CoeditingSuggestion, layers: CoeditingLayers, options: NativeOptions): FeatureEdit[] {
  const {network, idKey} = coeditingNames(options);
  const target = featureIndex(layers.network, idKey).get(suggestion.targetId!);
  if (!target || target.properties[SOURCE_POLYGON_ID] !== suggestion.polygonId) {
    throw Error('The saved line changed. Commit Map Editor edits and review the latest suggestion.');
  }
  return [
    {op: 'geometry', layer: network, ids: [target.properties[idKey]], geometry: suggestion.feature.geometry,
      crs: 'EPSG:4326', label: 'Accept sidewalk network line'},
    {op: 'set', layer: network, ids: [target.properties[idKey]], column: SOURCE_POLYGON_GEOMETRY,
      value: suggestion.feature.properties[SOURCE_POLYGON_GEOMETRY], label: 'Update sidewalk line provenance'},
  ];
}

/** Recheck the current regional proposal and add a draft edit to the committed Map Editor state. */
export async function acceptNativeRegionalNetworkLine(
  projectId: string,
  preparationNodeId: string,
  previousPreparationCode: string,
  input: unknown,
  layers: CoeditingLayers,
  tile: Pick<Tile, 'tileId' | 'grid'>,
  suggestion: CoeditingSuggestion,
  options: NativeLearningOptions,
  assertFocus?: () => void,
): Promise<NativeLineAcceptance> {
  const config: NativeLearningOptions = JSON.parse(previousPreparationCode);
  const regional = config.regionalLearning;
  if (!regional || !config.networkSuggestions || config.networkSuggestions.tileId === tile.tileId
    || regional.sourceId !== options.regionalLearning?.sourceId
    || regional.polygonLayer !== options.regionalLearning.polygonLayer
    || regional.networkLayer !== options.regionalLearning.networkLayer) {
    throw Error('The regional network settings changed. Review the latest suggestions.');
  }
  const verifyFocus = assertFocus ?? (() => {
    if (regionalTileSelection(config.mapNodeId, tile.grid.zoom) !== tile.tileId) {
      throw Error('Zoom into this tile before accepting its network line.');
    }
  });
  verifyFocus();
  const scope = buildRegionalNetworkScope(layers, tile, config);
  const [editor, relations] = await Promise.all([
    readCommittedNativeEditor(projectId, preparationNodeId, previousPreparationCode, input, config),
    joinCoeditingRelations(scope.layers, scope.options),
  ]);
  const review = regionalNetworkReview(scope, relations);
  if (!review.suggestions.some(item => JSON.stringify(item) === JSON.stringify(suggestion))) {
    throw Error('This suggestion is out of date. Review the latest committed geometry.');
  }
  const code = suggestion.action === 'replace'
    ? appendEdits(editor.code, replacementEdits(suggestion, scope.layers, scope.options), scope.options)
    : buildNativeLineEdits(editor.code, [suggestion.feature], scope.options);
  verifyFocus();
  return writeNativeAction(projectId, editor, code, 'Accept sidewalk network line');
}

/** A user acceptance appends native edits. Commit edits publishes the result. */
export async function acceptNativeNetworkLine(
  projectId: string,
  preparationNodeId: string,
  previousPreparationCode: string,
  input: unknown,
  layers: CoeditingLayers,
  suggestion: CoeditingSuggestion | null,
  options: NativeOptions,
): Promise<NativeLineAcceptance> {
  const config = JSON.parse(previousPreparationCode);
  const settings = config.networkSuggestions as NetworkSuggestionSettings;
  const effective = networkReviewLayers(layers, settings, options).effective;
  const relations = await joinCoeditingRelations(effective, options);
  const review = networkReview(layers, settings, options, relations);
  if (suggestion && !review.suggestions.some(item => JSON.stringify(item) === JSON.stringify(suggestion))) {
    throw Error('This suggestion is out of date. Review the latest committed geometry.');
  }
  const projectRoute = `/api/projects/${encodeURIComponent(projectId)}`;
  const project = await readJson(projectRoute);
  const flow = project.spec?.dataflow;
  const preparation = flow?.nodes?.find((node: any) => node.id === preparationNodeId);
  if (preparation?.content !== previousPreparationCode) {
    throw Error('Sidewalk Preparation changed. Review the latest suggestions before accepting a line.');
  }
  const editor = nativeEditor(flow, preparationNodeId, settings.editorNodeId);
  const editorCode = editor.content;
  if (typeof editorCode !== 'string') throw Error('Map Editor has no readable edit list.');
  const runtime = await readJson(`/nodeRuntime?dataflowId=${encodeURIComponent(projectId)}&nodeId=${encodeURIComponent(editor.id)}`);
  if (runtime.run?.status !== 'ok' || !inputHasUniqueArtifact(input, runtime.run.output?.path)) {
    throw Error('Commit Map Editor edits before accepting a suggestion from this preview.');
  }

  const {idKey} = coeditingNames(options);
  const legacyReplacement = suggestion?.action === 'replace' && review.legacyLines.some(feature =>
    String(feature.properties[idKey]) === suggestion.targetId);
  const imports = legacyReplacement ? review.legacyLines.map(feature =>
    String(feature.properties[idKey]) === suggestion!.targetId ? suggestion!.feature : feature) : review.legacyLines;
  let code = buildNativeLineEdits(editorCode, imports, options);
  const nativeIds = featureIndex(layers.network, idKey);
  if (suggestion?.action === 'replace' && nativeIds.has(suggestion.targetId!)) {
    const edits = replacementEdits(suggestion, layers, options);
    const existing = readEditor(code).settings?.edits ?? [];
    const tail = existing.slice(-edits.length);
    if (JSON.stringify(tail) !== JSON.stringify(edits)) code = appendEdits(code, edits, options);
  } else if (suggestion && !legacyReplacement) {
    code = buildNativeLineEdits(code, [suggestion.feature], options);
  }
  const alreadyWritten = code === editorCode;
  if (!alreadyWritten && await codeHash(editorCode) !== runtime.run.executedCodeSha256) {
    throw Error('Map Editor has uncommitted edits. Commit them before accepting a suggestion.');
  }
  const editorRoute = `${projectRoute}/history/nodes/${encodeURIComponent(editor.id)}`;
  if (!alreadyWritten) {
    await writeJson(`${editorRoute}/code`, {from: editorCode, code, label: 'Accept sidewalk network line'});
  }
  const result: NativeLineAcceptance = {editorNodeId: editor.id, editorCode: code};
  try {
    // A checked code write keeps the workflow version. This ordinary edit
    // note also makes the accepted operation available to native Redo.
    await writeJson(`${editorRoute}/edits`, {label: 'Accept sidewalk network line'});
  } catch {
    result.warning = 'The line is in Map Editor. Commit edits to publish it and record its run in history.';
  }
  if (settings.acceptedLines.length) {
    const preparationCode = JSON.stringify({...config, networkSuggestions: {...settings, acceptedLines: []}});
    try {
      await writeJson(`${projectRoute}/history/nodes/${encodeURIComponent(preparationNodeId)}/code`, {
        from: previousPreparationCode, code: preparationCode, label: 'Move saved network lines to Map Editor',
      });
      result.preparationCode = preparationCode;
    } catch {
      result.warning = 'The lines are in Map Editor. Commit edits, then move any remaining saved lines again to finish the transfer.';
    }
  }
  return result;
}
