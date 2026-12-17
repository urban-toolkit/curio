import React from 'react';
import type {SidewalkBehaviorData, SidewalkNodeState} from './runtimeTypes';
import {coeditingPick, type CoeditingLayers, type CoeditingPick} from './coeditingGeometry';
import {regionalPredictionForTile, type NativeLearningOptions, type NativePredictionCandidate, type NativePredictionReference} from './nativeLearningTypes';
import {useAutomaticPrediction} from './useAutomaticPrediction';
import {nativeTrainingLabels, nativePolygonSignature} from './nativeTrainingLabels';
import {acceptNativePrediction, assignNativePolygonLabel, persistNativeLearningSettings, readCommittedNativeEditor} from './coeditingNativeEditor';
import {displayGeometry, predictionLayers as preparePredictionLayers} from './nativeLearningPredictions';
import {api} from './learning/api';
import type {Dataset, StudioConfig, Tile} from './learning/types';
import {useModelManagement} from './learning/useModelManagement';
import {trainingReadiness} from './learning/trainingReadiness';
import {Button, DisclosureSummary, modelPanelBodyStyle, ui} from './learning/ui';
import {ModelTrainingActions} from './learning/ModelTrainingActions';
import {buildNativePredictionGallery, emptyNativePredictionGallery, nativePredictionGalleryLayer} from './nativePredictionGallery';
import {NativePredictionSelection, SelectedPredictionPreviews} from './nativePredictionReview';
import {indexRegionalNativeLayers, scopeRegionalNativeLayers} from './regionalNativeGeometry';
import {regionalTileSelection, useRegionalTileView} from './useRegionalTileSelection';

const EMPTY_PREDICTIONS: any[] = [
  {dataType: 'geodataframe', layerName: 'model_polygons', layerType: 'polygons', data: {type: 'FeatureCollection', features: []}},
  {dataType: 'geodataframe', layerName: 'model_network', layerType: 'polylines', data: {type: 'FeatureCollection', features: []}},
];
const EMPTY_GALLERY = emptyNativePredictionGallery();
const EMPTY_GALLERY_LAYER = nativePredictionGalleryLayer(EMPTY_GALLERY);
export const MAX_REGIONAL_PREDICTIONS = 64;
const messageOf = (error: unknown) => error instanceof Error ? error.message : String(error);

function projectId(data: SidewalkBehaviorData): string | undefined {
  return data.agentsDataflowId || (typeof location === 'undefined' ? undefined : location.pathname.match(/^\/dataflow\/([^/]+)/)?.[1]);
}

function boundTile(options: NativeLearningOptions, layers: CoeditingLayers | null): string {
  if (options.networkSuggestions?.tileId) return options.networkSuggestions.tileId;
  const ids = new Set([...(layers?.polygons.features ?? []), ...(layers?.network.features ?? [])]
    .map(feature => feature.properties.tile_id).filter((id): id is string => typeof id === 'string' && !!id));
  return ids.size === 1 ? [...ids][0] : '';
}

function identityIssue(layers: CoeditingLayers | null, dataset: Dataset | undefined, tileId: string): string {
  const metadata = layers?.metadata;
  const tile = dataset?.tiles.find(value => value.tileId === tileId);
  if (metadata && (!tile || metadata.datasetId !== dataset?.datasetId || metadata.tileId !== tileId
    || metadata.sourceHash !== tile.sourceHash || metadata.displayCRS !== 'EPSG:4326')) {
    return 'The training resources do not match the native polygon source. Select its matching saved dataset.';
  }
  return '';
}

/** Observe either the visible saved result or a job that must finish before launching another. */
function useNativePredictionJob(reference: NativePredictionReference | undefined) {
  const [prediction, setPrediction] = React.useState<{runId: string; status: string; result?: any; error?: string} | null>(null);
  const referenceKey = JSON.stringify(reference);
  React.useEffect(() => {
    if (!reference?.runId) {setPrediction(null); return;}
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    setPrediction({runId: reference.runId, status: 'running'});
    const poll = async () => {
      try {
        const record = await api(`/jobs/${encodeURIComponent(reference.runId)}`, undefined, controller.signal);
        if (controller.signal.aborted) return;
        if (record.status === 'running') {
          setPrediction({runId: reference.runId, status: 'running'});
          timer = setTimeout(() => void poll(), 600);
        } else if (record.status === 'done') {
          if (record.kind !== 'predict' || record.datasetVersion !== reference.datasetVersion
            || (reference.requestHash && record.requestHash !== reference.requestHash)) {
            throw Error('The saved prediction does not match its captured dataset.');
          }
          setPrediction({runId: reference.runId, status: 'done', result: record.result});
        } else {
          setPrediction({runId: reference.runId, status: 'error', error: record.error || 'Prediction failed.'});
        }
      } catch (error) {
        if (!controller.signal.aborted) setPrediction({runId: reference.runId, status: 'error', error: messageOf(error)});
      }
    };
    void poll();
    return () => {controller.abort(); clearTimeout(timer);};
  }, [referenceKey]);

  return prediction?.runId === reference?.runId ? prediction : null;
}

/** Native edits provide geometry; the immutable learning dataset owns resources. */
export function useNativeLearning(
  data: SidewalkBehaviorData,
  state: SidewalkNodeState,
  options: NativeLearningOptions,
  layers: CoeditingLayers | null,
  pick: CoeditingPick | null,
  enabled: boolean,
  regionalLayers?: CoeditingLayers,
  separateReview = false,
  reviewActive = true,
  compact = false,
) {
  const settings = options.learning;
  const regional = options.regionalLearning;
  const preparedTileId = options.pilotTileId ?? boundTile(options, layers);
  const mapView = useRegionalTileView(options.mapNodeId, enabled && !!regional);
  const tileId = regional ? mapView.tileId ?? '' : preparedTileId;
  const regionalTile = !!options.pilotTileId || (!!regional && !!tileId && tileId !== preparedTileId);
  const flowId = projectId(data);
  const datasetBinding = JSON.stringify([settings?.datasetVersion, settings?.sourceVersion]);
  const binding = JSON.stringify([datasetBinding, regional?.sourceId, tileId]);
  const mounted = React.useRef(true);
  React.useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const [resource, setResource] = React.useState<{binding: string; dataset: Dataset} | null>(null);
  const [tileResource, setTileResource] = React.useState<{key:string; tile?:Tile; error?:string} | null>(null);
  const [resourceError, setResourceError] = React.useState('');
  const [loading, setLoading] = React.useState(false);
  const [refresh, setRefresh] = React.useState(0);
  const [feedback, setFeedback] = React.useState<{text:string; error:boolean; tileId:string; area:'apply'|'train'}>(
    {text: '', error: false, tileId: '', area: 'train'});
  const [actionBusy, setActionBusy] = React.useState(false);
  const actionLock = React.useRef(false);
  const [settingsOpen, setSettingsOpen] = React.useState(false);
  const [label, setLabel] = React.useState('Sidewalk');
  const [datasetField, setDatasetField] = React.useState(settings?.datasetVersion ?? '');
  const [sourceField, setSourceField] = React.useState(settings?.sourceVersion ?? '');
  const settingsId = React.useId();

  React.useEffect(() => {
    setDatasetField(settings?.datasetVersion ?? '');
    setSourceField(settings?.sourceVersion ?? '');
  }, [settings?.datasetVersion, settings?.sourceVersion]);

  const updateSettings = async (patch: Record<string, unknown>, expectedBinding?: string, expectedCode?: string, selectSidewalk = false) => {
    const current = latest.current;
    if (!mounted.current || !enabled || (expectedBinding && current.binding !== expectedBinding)
      || (expectedCode !== undefined && current.state.code !== expectedCode)) {
      throw Error('The learning source changed. Review the current tile before continuing.');
    }
    const config = current.options.readSettings?.(current.state.code) ?? JSON.parse(current.state.code || '{}');
    const next = {...config, ...(selectSidewalk ? {studioModel:'sidewalk'} : {}), learning: {...config.learning, ...patch}};
    // Keep the native source text intact when model initialization changes nothing.
    if (JSON.stringify(next) === JSON.stringify(config)) return;
    if (!current.flowId) throw Error('Open a saved workflow before changing learning settings.');
    const code = current.options.writeSettings?.(current.state.code, next) ?? JSON.stringify(next);
    await persistNativeLearningSettings(current.flowId, current.data.nodeId, current.state.code, code);
    const after = latest.current;
    if (!mounted.current || after.flowId !== current.flowId || after.data.nodeId !== current.data.nodeId
      || (after.state.code !== current.state.code && after.state.code !== code)) {
      throw Error('The workflow changed while saving learning settings. Review its current version.');
    }
    after.state.setCode(code);
  };

  React.useEffect(() => {
    setResourceError('');
    if (!enabled || !settings?.datasetVersion || !settings.sourceVersion) {
      setResource(null); setLoading(false); return;
    }
    const controller = new AbortController();
    setLoading(true);
    const versions = [...new Set([settings.datasetVersion, settings.sourceVersion])];
    Promise.all(versions.map(version => api(`/datasets/${encodeURIComponent(version)}?view=workspace`, undefined, controller.signal)))
      .then(values => {
        if (controller.signal.aborted) return;
        const dataset = values[0] as Dataset;
        const original = values[versions.indexOf(settings.sourceVersion)] as Dataset;
        const originals = new Map(original.tiles.map(tile => [tile.tileId, tile.sourceHash]));
        if (dataset.datasetId !== original.datasetId || dataset.tiles.some(tile => originals.get(tile.tileId) !== tile.sourceHash)) {
          throw Error('The saved learning dataset does not contain the matching native tile resources.');
        }
        setResource({binding:datasetBinding, dataset});
      }).catch(error => {
        if (!controller.signal.aborted) {setResource(null); setResourceError(messageOf(error));}
      }).finally(() => {if (!controller.signal.aborted) setLoading(false);});
    return () => controller.abort();
  }, [enabled, datasetBinding, refresh]);

  const dataset = resource?.binding === datasetBinding ? resource.dataset : undefined;
  const corpusTile = dataset?.tiles.find(item => item.tileId === tileId);
  const resourceKey = JSON.stringify([regional?.sourceId, dataset?.datasetId, tileId, refresh]);
  const newRegionalTile = regionalTile && !corpusTile && !!dataset;
  React.useEffect(() => {
    if (!enabled || !regional || !newRegionalTile || !dataset?.datasetId
      || (tileResource?.key === resourceKey && tileResource.tile)) return;
    const controller = new AbortController();
    const timeout = setTimeout(() => {
      void api('/resources/tile', {sourceId:regional.sourceId,tileId,prepare:false}, controller.signal).then(response => {
        if (response.datasetId !== dataset.datasetId || response.tileId !== tileId || response.tile?.tileId !== tileId) {
          throw Error('This tile’s resources do not match the saved dataset.');
        }
        if (!controller.signal.aborted) setTileResource({key:resourceKey,tile:response.tile});
      }).catch(error => {
        if (!controller.signal.aborted) setTileResource({key:resourceKey,error:messageOf(error)});
      });
    }, 200);
    return () => {clearTimeout(timeout); controller.abort();};
  }, [enabled, newRegionalTile, resourceKey]);
  const currentResource = newRegionalTile && tileResource?.key === resourceKey ? tileResource : undefined;
  const tile = corpusTile ?? (newRegionalTile ? currentResource?.tile : undefined);
  const confirmedTileId = mapView.confirmedTileId;
  // Keep the current tile geometry through a native canvas replacement; edits
  // still require live, full-resolution focus on this tile.
  const confirmedRegionalTile = confirmedTileId && confirmedTileId !== preparedTileId
    ? dataset?.tiles.find(item => item.tileId === confirmedTileId)
      ?? (tileResource?.key === JSON.stringify([regional?.sourceId, dataset?.datasetId, confirmedTileId, refresh])
        ? tileResource.tile : undefined)
    : undefined;
  const tileDataset = React.useMemo(() => dataset && tile && !corpusTile
    ? {...dataset,tiles:[tile]} : dataset, [dataset,tile,corpusTile]);
  const localOptions = React.useMemo(() => regionalTile && regional ? {...options,polygonLayer:regional.polygonLayer,networkLayer:regional.networkLayer} : options,
    [regionalTile, regional?.polygonLayer, regional?.networkLayer, options]);
  const regionalIndex = React.useMemo(() => regionalLayers && indexRegionalNativeLayers(regionalLayers), [regionalLayers]);
  const scoped = React.useMemo(() => {
    if (!regionalTile) return {layers,error:''};
    if (!regionalIndex || !tile) return {layers:null,error:''};
    try {return {layers:scopeRegionalNativeLayers(regionalIndex,tile,localOptions),error:''};}
    catch (error) {return {layers:null,error:messageOf(error)};}
  }, [layers,regionalTile,regionalIndex,tile,localOptions.idKey]);
  const localPick = regionalTile && regional ? coeditingPick(data.interactions,localOptions) : pick;
  const latest = React.useRef({data,state,options:localOptions,layers:scoped.layers,settings,binding,tileId,flowId,regionalTile});
  latest.current = {data,state,options:localOptions,layers:scoped.layers,settings,binding,tileId,flowId,regionalTile};
  const report = (text: string, error = false, area: 'apply' | 'train' = 'train') => {
    if (mounted.current) setFeedback({text:text.replace(/Tile Edit/g,'Model Studio'),error,tileId,area});
  };
  const signature = React.useMemo(() => {
    if (!scoped.layers || !tileId) return {value:'',error:''};
    try {return {value:nativePolygonSignature(scoped.layers,tileId,localOptions,regionalTile),error:''};}
    catch (error) { return {value: '', error: messageOf(error)}; }
  }, [scoped.layers,tileId,localOptions.idKey,localOptions.polygonLayer,regionalTile]);
  const savedSignature = regionalTile ? settings?.savedPolygonSignatures?.[tileId] : settings?.savedPolygonSignature;
  const labelsDirty = !signature.value || signature.value !== savedSignature;
  const cfg: StudioConfig = {
    ...settings,
    dataset,
    datasetVersion: labelsDirty ? undefined : settings?.datasetVersion,
    activeTileId: tileId,
  };
  const cfgRef = React.useRef(cfg);
  cfgRef.current = cfg;
  const modelEnabled = enabled && !!settings?.datasetVersion && !!settings.sourceVersion;
  const management = useModelManagement(cfg, cfgRef, (next, reason) => {
    if (!latest.current.settings) return;
    const patch: Record<string, unknown> = {};
    if (next.modelWorkspaceId) patch.modelWorkspaceId = next.modelWorkspaceId;
    if (next.modelReferences) patch.modelReferences = next.modelReferences;
    if (Object.keys(patch).length) return updateSettings(patch, undefined, undefined, reason === 'select-catalog');
  }, report, data.browseCatalogModels, modelEnabled, {
    predictionTarget: 'Model Studio',
    selectCatalogModel: data.selectCatalogModel,
    beforeTrain: async () => {
      const {current} = await currentSnapshot();
      const saved = current.regionalTile ? current.settings?.savedPolygonSignatures?.[current.tileId] : current.settings?.savedPolygonSignature;
      if (nativePolygonSignature(current.layers!, current.tileId, current.options, current.regionalTile) !== saved) {
        throw Error('Save training labels for the current committed polygons before training.');
      }
    },
  });
  const activeModel = management.active;
  const activeReview = React.useRef({reviewActive, version: activeModel?.version});
  activeReview.current = {reviewActive, version: activeModel?.version};
  const reference = regionalTile ? regionalPredictionForTile(settings, tileId) : settings?.prediction;
  const referenceKey = JSON.stringify(reference);
  const [launched, setLaunched] = React.useState<NativePredictionReference>();
  const launchedJob = useNativePredictionJob(enabled ? launched : undefined);
  const focusedJob = useNativePredictionJob(enabled && reference?.runId !== launched?.runId ? reference : undefined);
  const prediction = reference?.runId === launched?.runId ? launchedJob : focusedJob;
  const launchRunning = !!launched && (!launchedJob || launchedJob.status === 'running');
  const predictionRunning = prediction?.runId === reference?.runId && prediction?.status === 'running';
  const predictionCurrent = !!reference && (regionalTile || reference.datasetVersion === settings?.datasetVersion)
    && reference.tileId === tileId && reference.sourceHash === tile?.sourceHash
    && reference.modelVersion === activeModel?.version && reference.polygonSignature === signature.value
    && !identityIssue(scoped.layers,tileDataset,tileId);
  const verificationKey = JSON.stringify([referenceKey,data.input,state.code]);
  const [verifiedPrediction, setVerifiedPrediction] = React.useState<{key: string; error?: string; stale?: boolean} | null>(null);
  React.useEffect(() => {
    if (!reference || prediction?.status !== 'done' || prediction.runId !== reference.runId || !flowId || !layers) return;
    let canceled = false;
    // Verify the saved editor artifact once per run/input. The map may replace
    // its canvas while this read is in flight. Focus gates usage, not the read.
    readCommittedNativeEditor(flowId,data.nodeId,state.code,data.input,options).then(snapshot => {
      if (canceled) return;
      setVerifiedPrediction(snapshot.codeHash === reference.editorCodeHash ? {key: verificationKey}
        : {key: verificationKey, stale: true,
          error: 'The native edits changed after this prediction. Apply the model again for the current committed geometry.'});
    }).catch(error => {if (!canceled) setVerifiedPrediction({key: verificationKey, error: messageOf(error)});});
    return () => {canceled = true;};
  }, [flowId,!!layers,prediction?.status,prediction?.runId,verificationKey]);
  const verified = verifiedPrediction?.key === verificationKey && !verifiedPrediction.error;
  const preview = React.useMemo(() => {
    if (!verified || !predictionCurrent || prediction?.status !== 'done' || prediction.runId !== reference?.runId || !tileDataset) return null;
    try { return {...preparePredictionLayers(prediction.result,reference!,tileDataset,localOptions),error:''}; }
    catch (error) { return {layers: EMPTY_PREDICTIONS, candidates: [], note: undefined, error: messageOf(error)}; }
  }, [prediction,predictionCurrent,verified,referenceKey,tileDataset,localOptions.idKey]);
  const mapPreview = React.useMemo(() => {
    if (!options.downstreamEditorId || !preview || preview.error || !tile || !reference) return null;
    try {
      return {runId:reference.runId, tileId:reference.tileId, candidates:preview.candidates,
        original:tile.original.map(geometry => displayGeometry(geometry, tile.grid.crs)), error:''};
    } catch (error) {
      return {runId:reference.runId, tileId:reference.tileId, candidates:[], original:[], error:messageOf(error)};
    }
  }, [options.downstreamEditorId, preview, tile, reference]);
  const reviewConfig = options.predictionReview;
  const galleryKey = JSON.stringify([referenceKey, !!preview, reviewConfig]);
  const [gallery, setGallery] = React.useState<{key: string; frame: any; error: string} | null>(null);
  React.useEffect(() => {
    if (!reviewActive || !reviewConfig || !preview?.candidates.length || !reference || !tile) {setGallery(null); return;}
    let current = true;
    void buildNativePredictionGallery(preview.candidates, reference, tile).then(frame => {
      if (current) setGallery({key: galleryKey, frame, error: ''});
    }).catch(error => {if (current) setGallery({key: galleryKey, frame: EMPTY_GALLERY, error: messageOf(error)});});
    return () => {current = false;};
  }, [galleryKey, preview, tile, reviewActive]);
  const galleryFrame = gallery?.key === galleryKey ? gallery.frame : EMPTY_GALLERY;
  const galleryPublication = React.useMemo(() => {
    if (separateReview || galleryFrame === EMPTY_GALLERY) return {layer:EMPTY_GALLERY_LAYER,error:''};
    try {return {layer: nativePredictionGalleryLayer(galleryFrame, preview?.candidates ?? [], reference), error: ''};}
    catch (error) {return {layer: EMPTY_GALLERY_LAYER, error: messageOf(error)};}
  }, [galleryFrame, preview, referenceKey, separateReview]);
  // Publishing the gallery can redraw Autark's canvas. A confirmed move or
  // overview clears its cards, while a temporary loss of the canvas preserves
  // the last confirmed tile. Accepting still requires the live map focus.
  const retainedReview = React.useRef<{
    tileId: string; key: string; layer: typeof EMPTY_GALLERY_LAYER; frame: typeof EMPTY_GALLERY;
  } | null>(null);
  if (!reviewActive || !regional || retainedReview.current?.tileId !== mapView.confirmedTileId) retainedReview.current = null;
  if (reviewActive && regional && tileId && tileId === mapView.confirmedTileId && preview
    && (galleryFrame.data.id?.length || !preview.candidates.length)) {
    retainedReview.current = {tileId, key: galleryKey, layer: galleryPublication.layer, frame: galleryFrame};
  }
  const reviewRows = regional && !tileId && retainedReview.current?.key === galleryKey
    ? retainedReview.current.frame.data : galleryFrame.data;
  const galleryError = (gallery?.key === galleryKey ? gallery.error : '') || galleryPublication.error;
  const [selectedCandidateIds, setSelectedCandidateIds] = React.useState<string[]>([]);
  const [reviewReset, setReviewReset] = React.useState(0);
  const reviewGuard = React.useRef<(() => Promise<void>) | undefined>(undefined);
  const receiveGallerySelection = (ids: string[], guard?: () => Promise<void>) => {
    reviewGuard.current = guard;
    setSelectedCandidateIds(before => JSON.stringify(before) === JSON.stringify(ids) ? before : ids);
  };
  const lastPredictionPick = React.useRef('');
  React.useEffect(() => {
    setSelectedCandidateIds([]);
    reviewGuard.current = undefined;
    lastPredictionPick.current = '';
  }, [referenceKey, reviewActive]);
  React.useEffect(() => {
    if (compact || reviewConfig || !preview?.candidates.length || !options.mapNodeId || !Array.isArray(data.interactions)) return;
    const event = data.interactions.filter((value: any) => value?.nodeId === options.mapNodeId
      && Number(value.priority ?? value.details?.autk_selection?.priority ?? 0) === 1
      && ['model_polygons', 'model_network'].includes(value.details?.autk_selection?.layerRef)).at(-1) as any;
    const selection = event?.details?.autk_selection;
    if (!selection || !['POINT', 'UNDETERMINED'].includes(selection.type) || !Array.isArray(selection.data)) return;
    const idKey = options.idKey || 'coedit_id';
    const ids = selection.type === 'POINT' ? selection.data.map((value: any) => value?.[idKey]).filter((id: any) =>
      (typeof id === 'string' || typeof id === 'number') && preview.candidates.some(candidate => candidate.id === String(id))).map(String) : [];
    const pickKey = JSON.stringify([referenceKey, selection.layerRef, ids]);
    if (pickKey === lastPredictionPick.current) return;
    lastPredictionPick.current = pickKey;
    setSelectedCandidateIds([...new Set<string>(ids)]);
  }, [data.interactions, preview, options.mapNodeId, options.idKey, referenceKey, !!reviewConfig, compact]);
  const selectedIndices = React.useMemo(() => {
    const selected = new Set(selectedCandidateIds);
    return preview?.candidates.flatMap((candidate, index) => selected.has(candidate.id) ? [index] : []) ?? [];
  }, [preview, selectedCandidateIds]);
  const selectedCandidates = React.useMemo(() => preview ? selectedIndices.map(index => preview.candidates[index]) : [],
    [preview, selectedIndices]);
  const busy = actionBusy || management.busy || !!predictionRunning || launchRunning;

  const checkFocus = (current: typeof latest.current) => {
    if (regional && regionalTileSelection(current.options.mapNodeId) !== current.tileId) {
      throw Error('The map focus changed. Center it on a full-resolution tile before continuing.');
    }
  };

  const run = (action: () => Promise<void>, onError?: (error: unknown) => void, area: 'apply' | 'train' = 'train') => {
    if (actionLock.current || management.busy || predictionRunning || launchRunning) return;
    actionLock.current = true; setActionBusy(true); report('', false, area);
    void action().catch(onError ?? (error => report(messageOf(error), true, area))).finally(() => {
      actionLock.current = false;
      if (mounted.current) setActionBusy(false);
    });
  };
  const currentSnapshot = async () => {
    const current = latest.current;
    if (!current.flowId || !current.layers || !current.settings || !current.tileId) throw Error('Connect committed native polygon and network layers first.');
    checkFocus(current);
    const snapshot = await readCommittedNativeEditor(current.flowId, current.data.nodeId,
      current.state.code, current.data.input, current.options);
    if (latest.current.binding !== current.binding || latest.current.data.input !== current.data.input
      || latest.current.state.code !== current.state.code) throw Error('The workflow changed. Review the latest committed tile.');
    checkFocus(current);
    return {current, snapshot};
  };

  const save = async () => {
    if (!tileDataset || !tile) throw Error('Load matching training resources before saving labels.');
    const {current} = await currentSnapshot();
    const converted = nativeTrainingLabels(current.layers!,tileDataset,current.tileId,current.options,current.regionalTile);
    if (current.regionalTile && !converted.tile.review.annotations.length && !current.settings?.savedPolygonSignatures?.[current.tileId]) {
      throw Error('Label at least one committed polygon in this tile before saving training labels.');
    }
    const savedSignature = nativePolygonSignature(current.layers!,current.tileId,current.options,current.regionalTile);
    let {datasetVersion,sourceVersion} = current.settings!;
    if (newRegionalTile && regional) {
      const extended = await api('/resources/extend',{sourceId:regional.sourceId,tileId:current.tileId,datasetVersion,sourceVersion,
        galleryVersion:datasetVersion,view:'workspace'});
      if (extended.datasetId !== tileDataset.datasetId || extended.tile?.sourceHash !== tile.sourceHash || extended.tile?.tileId !== current.tileId) {
        throw Error('The tile’s source changed. Reload its resources before saving training labels.');
      }
      ({datasetVersion,sourceVersion} = extended);
    }
    const saved = await api('/reviews', {
      datasetVersion,
      sourceVersion,
      reviews: converted.reviews,
      reviewTileIds:[current.tileId],explicitLabelTileIds:[current.tileId],view:'workspace',
    });
    const signatures = current.regionalTile
      ? {savedPolygonSignatures:{...current.settings?.savedPolygonSignatures,[current.tileId]:savedSignature}}
      : {savedPolygonSignature:savedSignature};
    await updateSettings({datasetVersion:saved.reference.version,sourceVersion,...signatures},undefined,current.state.code);
    report(`Training labels saved for tile ${current.tileId}.`);
  };

  const train = async () => {
    if (labelsDirty) throw Error('Save training labels for the current committed polygons before training.');
    await management.train(false);
  };

  const apply = async (automatic = false) => {
    if (!tileDataset || !tile || !activeModel?.canInfer) throw Error('Activate a compatible model before applying it.');
    const {current, snapshot} = await currentSnapshot();
    const problem = identityIssue(current.layers,tileDataset,current.tileId);
    if (problem) throw Error(problem);
    const selectedModel = activeModel;
    let datasetVersion = current.settings!.datasetVersion;
    if (newRegionalTile && regional) {
      const captured = await api('/resources/tile',{sourceId:regional.sourceId,tileId:current.tileId});
      if (captured.datasetId !== tileDataset.datasetId || captured.tile?.sourceHash !== tile.sourceHash
        || captured.tileId !== current.tileId || !captured.datasetVersion) {
        throw Error('The tile’s source changed. Reload its resources before applying the model.');
      }
      datasetVersion = captured.datasetVersion;
    }
    if (automatic && (!activeReview.current.reviewActive || activeReview.current.version !== selectedModel.version
      || regionalTileSelection(current.options.mapNodeId) !== current.tileId)) return;
    checkFocus(current);
    if (latest.current.state.code !== current.state.code || latest.current.data.input !== current.data.input) {
      throw Error('The workflow changed. Review the latest committed tile.');
    }
    const started = await api('/jobs/predict', {
      datasetVersion,tileIds:[current.tileId],config:{topology:true},
      ...(selectedModel.packageId ? {modelPackageId: selectedModel.packageId, modelCatalogVersion: selectedModel.version} : {modelId: selectedModel.modelId}),
    });
    const captured: NativePredictionReference = {
      runId:started.runId,tileId:current.tileId,datasetVersion,
      sourceHash: tile.sourceHash, modelVersion: selectedModel.version, editorCodeHash: snapshot.codeHash,
      polygonSignature:nativePolygonSignature(current.layers!,current.tileId,current.options,current.regionalTile),
      requestHash: started.requestHash,
    };
    if (separateReview) setLaunched(captured);
    if ((separateReview || compact) && current.regionalTile) {
      const legacy = current.settings?.regionalPrediction;
      const recent = Object.entries({
        ...(legacy ? {[legacy.tileId]:legacy} : {}),
        ...current.settings?.regionalPredictions,
      }).filter(([id]) => id !== captured.tileId).slice(1 - MAX_REGIONAL_PREDICTIONS);
      const regionalPredictions = Object.fromEntries([...recent, [captured.tileId, captured]]);
      await updateSettings({regionalPrediction:captured, regionalPredictions},undefined,current.state.code);
    } else {
      await updateSettings(current.regionalTile ? {regionalPrediction:captured} : {prediction:captured},undefined,current.state.code);
    }
    if (!automatic) report(`Applying the active model to tile ${current.tileId}…`, false, 'apply');
  };

  /** Run captured tile requests without moving the map or changing the editor. */
  const applyBatch = async (tileIds: readonly string[], signal: AbortSignal, progress: (tileId: string, done: number) => void) => {
    const current = latest.current;
    const selectedModel = activeModel;
    if (!current.flowId || !current.settings || !dataset || !regional || !regionalIndex || !selectedModel?.canInfer) {
      throw Error('Connect committed Map Editor layers and activate a compatible model before applying to multiple tiles.');
    }
    const snapshot = await readCommittedNativeEditor(current.flowId, current.data.nodeId, current.state.code, current.data.input, options);
    const assertCurrent = () => {
      signal.throwIfAborted();
      if (latest.current.state.code !== current.state.code || latest.current.data.input !== current.data.input
          || activeReview.current.version !== selectedModel.version) {
        throw Error('The model or committed geometry changed while applying the batch. Review the latest workflow before applying again.');
      }
    };
    const completed: {reference: NativePredictionReference; candidates: NativePredictionCandidate[]; regional: boolean}[] = [];
    const failures: {tileId: string; message: string}[] = [];
    for (const [index, target] of tileIds.entries()) {
      assertCurrent();
      progress(target, index);
      try {
        const corpus = dataset.tiles.find(item => item.tileId === target);
        const captured = corpus ? {tileId: target, datasetId: dataset.datasetId, tile: corpus, datasetVersion: current.settings.datasetVersion}
          : await api('/resources/tile', {sourceId: regional.sourceId, tileId: target}, signal);
        const targetTile: Tile = captured.tile;
        if (captured.tileId !== target || captured.datasetId !== dataset.datasetId || targetTile?.tileId !== target || !captured.datasetVersion) {
          throw Error('The tile’s imagery and Tile2Net resources do not match the learning source.');
        }
        const regionalTarget = !!options.pilotTileId || target !== preparedTileId;
        const targetLayers = regionalTarget ? scopeRegionalNativeLayers(regionalIndex, targetTile, options) : layers;
        const targetDataset = corpus ? dataset : {...dataset, tiles: [targetTile]};
        const problem = identityIssue(targetLayers, targetDataset, target);
        if (!targetLayers || problem) throw Error(problem || 'Commit Map Editor geometry for this tile.');
        const polygonSignature = nativePolygonSignature(targetLayers, target, options, regionalTarget);
        assertCurrent();
        const started = await api('/jobs/predict', {
          datasetVersion: captured.datasetVersion, tileIds: [target], config: {topology: true},
          ...(selectedModel.packageId ? {modelPackageId: selectedModel.packageId, modelCatalogVersion: selectedModel.version} : {modelId: selectedModel.modelId}),
        }, signal);
        const reference: NativePredictionReference = {runId: started.runId, tileId: target, datasetVersion: captured.datasetVersion,
          sourceHash: targetTile.sourceHash, modelVersion: selectedModel.version, editorCodeHash: snapshot.codeHash,
          polygonSignature, requestHash: started.requestHash};
        const deadline = Date.now() + 130000;
        let job = await api(`/jobs/${encodeURIComponent(reference.runId)}`, undefined, signal);
        while (job.status === 'running' && Date.now() < deadline) {
          await new Promise(resolve => setTimeout(resolve, 400));
          assertCurrent();
          job = await api(`/jobs/${encodeURIComponent(reference.runId)}`, undefined, signal);
        }
        if (job.status !== 'done') throw Error(job.error || 'The prediction did not finish in time.');
        const {candidates} = preparePredictionLayers(job, reference, targetDataset, options);
        completed.push({reference, candidates, regional: regionalTarget});
      } catch (error) {
        assertCurrent();
        failures.push({tileId: target, message: messageOf(error)});
      }
    }
    if (completed.length) {
      assertCurrent();
      const editor = await readCommittedNativeEditor(current.flowId, current.data.nodeId, current.state.code, current.data.input, options);
      if (editor.codeHash !== snapshot.codeHash) throw Error('Map Editor changed before the batch could be saved.');
      const legacy = current.settings.regionalPrediction;
      const refs = new Map(Object.entries({...(legacy ? {[legacy.tileId]: legacy} : {}), ...current.settings.regionalPredictions}));
      let latestRegional = legacy;
      let prepared = current.settings.prediction;
      for (const {reference, regional: scoped} of completed) {
        if (scoped) {
          refs.delete(reference.tileId);
          refs.set(reference.tileId, reference);
          latestRegional = reference;
        } else prepared = reference;
      }
      await updateSettings({regionalPrediction: latestRegional, prediction: prepared,
        regionalPredictions: Object.fromEntries([...refs].slice(-MAX_REGIONAL_PREDICTIONS))}, undefined, current.state.code);
    }
    return {completed, failures};
  };

  const assignLabel = async () => {
    if (localPick?.layer !== 'polygons' || !localPick.ids.length) throw Error('Select polygons in Autark before assigning a label.');
    const {current} = await currentSnapshot();
    const result = await assignNativePolygonLabel(current.flowId!, current.data.nodeId, current.state.code,
      current.data.input,current.layers!,current.options,localPick.ids,label);
    report(result.warning || 'Polygon label added to Map Editor. Commit edits there before saving training labels.');
  };

  const acceptPrediction = async (chosen = selectedCandidates) => {
    if (!chosen.length || !reference || !predictionCurrent) throw Error('Select current model predictions before adding them.');
    const guard = reviewGuard.current;
    const {current} = await currentSnapshot();
    if (reviewConfig && !galleryError) {
      if (!guard) throw Error('Select a current card in Simple View before adding it.');
      await guard();
    }
    const result = await acceptNativePrediction(current.flowId!, current.data.nodeId, current.state.code,
      current.data.input, current.layers!, current.options, reference, chosen);
    setSelectedCandidateIds([]);
    reviewGuard.current = undefined;
    setReviewReset(value => value + 1);
    report(result.warning || 'Selected predictions added to Map Editor. Review them and Commit edits there.', false, 'apply');
  };

  const bind = async () => {
    const before = latest.current.state.code;
    const version = datasetField.trim();
    const sourceVersion = sourceField.trim() || version;
    if (!/^[a-zA-Z0-9_-]{1,80}$/.test(version) || !/^[a-zA-Z0-9_-]{1,80}$/.test(sourceVersion)) throw Error('Enter valid saved dataset version references.');
    const saved = await api(`/datasets/${encodeURIComponent(version)}?view=workspace`);
    if (!saved.tiles?.some((item: any) => item.tileId === tileId)) throw Error('That dataset does not contain the native tile.');
    if (latest.current.state.code !== before) throw Error('The workflow changed while loading resources. Review its current settings.');
    await updateSettings({datasetVersion:version,sourceVersion,savedPolygonSignature:undefined,savedPolygonSignatures:undefined,prediction:undefined,regionalPrediction:undefined,regionalPredictions:undefined},undefined,before);
    setRefresh(value => value + 1);
    report('Training resources selected. Review and save the native polygon labels.');
  };

  const baseIssue = !enabled ? 'Learning controls are unavailable.' : !settings?.datasetVersion ? 'Choose a saved learning dataset.'
    : regional && !tileId ? 'Zoom into a tile at full resolution and center it on the map.'
    : loading || (newRegionalTile && !currentResource) ? 'Loading original training resources…'
    : resourceError || currentResource?.error || scoped.error || signature.error || identityIssue(scoped.layers,tileDataset,tileId)
    || (!scoped.layers || !tileDataset || !tile ? 'Connect committed native polygons and matching training resources.' : '');
  const trainIssue = baseIssue || (labelsDirty ? 'Save training labels for the current committed polygons before training.'
    : trainingReadiness(cfg, management.history, activeModel));
  const applyIssue = baseIssue || (!activeModel?.canInfer ? activeModel?.fineTuneReason || 'Activate a compatible model in Model settings or Training history.' : '');
  const autoKey = separateReview && regional && reviewActive && confirmedTileId && activeModel?.canInfer
    ? JSON.stringify([flowId, confirmedTileId, activeModel.version, datasetBinding, data.input]) : '';
  const [autoFailure, setAutoFailure] = React.useState<{key: string; message: string}>();
  const stale = verifiedPrediction?.key === verificationKey && verifiedPrediction.stale;
  const autoNeeded = !predictionCurrent || stale;
  useAutomaticPrediction(autoKey, !!autoKey && !!tileId && !busy && !applyIssue && !!autoNeeded,
    () => regionalTileSelection(options.mapNodeId) === tileId, () => {
      setAutoFailure(undefined);
      run(() => apply(true), error => setAutoFailure({key: autoKey, message: messageOf(error)}));
    });
  const selectedIds = localPick?.layer === 'polygons' ? localPick.ids : [];
  const trainingTiles = dataset?.tiles.filter(item => item.review.selected) ?? [];
  const trainingGroups = new Set(trainingTiles.map(item => item.groupId)).size;
  const tileFeedback = !options.downstreamEditorId || feedback.tileId === tileId ? feedback.text : '';
  const feedbackText = tileFeedback.startsWith('Applying the active model to tile ')
    ? prediction?.status === 'done' ? `Prediction completed for tile ${reference?.tileId}. Review proposals before adding them to Map Editor.`
      : prediction?.status === 'error' ? '' : tileFeedback
    : tileFeedback;

  const applyAction = {disabled: busy || !!applyIssue, title: applyIssue || 'Predict this tile using the active model',
    running: !!predictionRunning, onClick: () => {setAutoFailure(undefined); run(() => apply(), undefined, 'apply');}};
  const trainingControls = <>
      <p style={ui.helper}>Use committed Map Editor polygons. Save their reviewed labels before training. Unmarked areas are ignored.</p>
      {selectedIds.length > 0 && <div role="group" aria-label="Polygon training label" style={{...ui.row, marginTop: 8}}>
        <label style={ui.field}>Polygon label
          <select aria-label="Polygon training label" value={label} onChange={event => setLabel(event.target.value)} style={ui.input} disabled={busy}>
            <option>Sidewalk</option><option>Not sidewalk</option><option>Ignore</option>
          </select>
        </label>
        <Button disabled={busy || !!baseIssue} onClick={() => run(assignLabel)}>Set polygon label</Button>
      </div>}
      <ModelTrainingActions
        saveLabels={{disabled: busy || !!baseIssue, title: baseIssue || 'Save this tile’s committed labels for training',
          onClick: () => run(save)}}
        train={{disabled: busy || !!trainIssue, title: trainIssue || 'Fine-tune the active model using saved reviewed labels',
          onClick: () => run(train)}}
        apply={compact ? undefined : applyAction}/>
      {!compact && dataset && <p style={ui.helper}>Training set: {trainingTiles.length} saved tiles · {trainingGroups} spatial groups.</p>}
      {(baseIssue || trainIssue) && <p style={{...ui.helper, marginTop: 6}}>{baseIssue || trainIssue}</p>}
  </>;
  const modelSettings = <fieldset disabled={actionBusy || !!predictionRunning}
    style={{border: 0, margin: 0, padding: 0, minWidth: 0}}>
    {management.settingsContent}
  </fieldset>;
  const trainingSettings = <>
      <fieldset disabled={actionBusy || !!predictionRunning} style={{border: 0, margin: 0, padding: 0, minWidth: 0}}>
        {management.historyContent}
      </fieldset>
      <details style={{marginTop: 8}}>
        <summary style={{...ui.helper, cursor: 'pointer'}}>Training resources</summary>
        <p style={ui.helper}>Reference the saved dataset containing original RGB imagery, Tile2Net masks, confidence, and this tile.</p>
        <label style={ui.field}>Dataset version<input aria-label="Training dataset version" value={datasetField} onChange={event => setDatasetField(event.target.value)} style={ui.input} disabled={busy}/></label>
        <label style={ui.field}>Original source version<input aria-label="Training source version" value={sourceField} onChange={event => setSourceField(event.target.value)} style={ui.input} disabled={busy}/></label>
        <Button disabled={busy || !tileId || !datasetField.trim()} onClick={() => run(bind)}>Use training resources</Button>
      </details>
  </>;

  return {
    modelDropBinding: management.modelDropBinding ? {
      ...management.modelDropBinding,
      validate: async (id: string) => {
        if (busy) throw Error('Wait for the current learning action before selecting another model.');
        return management.modelDropBinding!.validate(id);
      },
      select: async (id: string, validated: any) => {
        if (busy) throw Error('Wait for the current learning action before selecting another model.');
        return management.modelDropBinding!.select(id, validated);
      },
    } : undefined,
    tileId,
    confirmedTileId,
    confirmedRegionalTile,
    regionalIndex,
    mapPreview,
    selectedCandidates,
    setSelectedCandidateIds,
    applyAction,
    addSelected: (ids: ReadonlySet<string>, onAdded: () => void) => run(async () => {
      await acceptPrediction(preview?.candidates.filter(candidate => ids.has(candidate.id)) ?? []);
      onAdded();
    }, undefined, 'apply'),
    applyBatch,
    batchReady: !!dataset && !!regionalIndex && !!activeModel?.canInfer && !busy,
    activeModelVersion: activeModel?.version,
    activeModelName: activeModel?.name,
    settingsComponent: modelSettings,
    trainingComponent: enabled ? <section aria-label="Sidewalk model training">
      <div style={{...ui.panel, marginTop: 8}}>
        <div style={{...ui.row, justifyContent:'space-between', alignItems:'baseline'}}>
          <strong>Training labels</strong>
          {dataset && <span style={ui.helper}>{trainingTiles.length} saved tiles · {trainingGroups} spatial groups</span>}
        </div>
        {trainingControls}
        {feedback.area === 'train' && feedback.text &&
          <p role={feedback.error ? 'alert' : 'status'} style={feedback.error ? ui.error : ui.helper}>{feedback.text}</p>}
      </div>
      {trainingSettings}
    </section> : null,
    predictionLayers: reviewConfig ? EMPTY_PREDICTIONS : preview?.layers ?? EMPTY_PREDICTIONS,
    predictionReviewRows: reviewActive ? reviewRows : EMPTY_GALLERY.data,
    predictionReviewStatus: !confirmedTileId && regional ? 'Scroll inside the map to zoom to a full-resolution tile.'
      : predictionRunning ? 'Applying the sidewalk model…'
      : galleryError || preview?.error || (prediction?.status === 'error' && prediction.error)
        || (autoFailure?.key === autoKey && autoFailure.message)
        || (preview ? (preview.candidates.length ? 'Preparing sidewalk previews…' : 'No sidewalk proposals for this tile.')
          : autoKey ? applyIssue || (launchRunning ? 'Finishing the previous sidewalk prediction…'
            : autoNeeded ? 'Preparing a sidewalk prediction for this tile…'
              : verifiedPrediction?.key === verificationKey && verifiedPrediction.error
                || 'Checking the saved sidewalk prediction…')
            : 'Select Apply model in Model Studio to generate sidewalk proposals.'),
    predictionReviewLayer: regional ? retainedReview.current?.layer ?? EMPTY_GALLERY_LAYER : galleryPublication.layer,
    busy,
    contentComponent: enabled ? <section aria-label={compact ? 'Sidewalk model status' : 'Native polygon training and prediction'} style={compact ? undefined : ui.panel}>
      {reviewActive && reviewConfig && <NativePredictionSelection data={data} config={reviewConfig} frame={galleryFrame}
        reference={preview ? reference : undefined} candidates={preview?.candidates ?? []} onSelection={receiveGallerySelection}
        resetKey={reviewReset}/>}
      {!compact && <strong>Training and prediction</strong>}
      {!options.downstreamEditorId && (regional || options.pilotTileId) && tileId && <p style={ui.helper}>Map tile <strong>{tileId}</strong></p>}
      {!compact && trainingControls}
      {regional && tile?.sourceWarnings?.length ? <p style={ui.helper}>{tile.sourceWarnings.join(' ')}</p> : null}
      {feedbackText && (!compact || feedback.area === 'apply') &&
        <p role={feedback.error ? 'alert' : 'status'} style={feedback.error ? ui.error : ui.helper}>{feedbackText}</p>}
      {prediction?.status === 'error' && <p role="alert" style={ui.error}>{prediction.error}</p>}
      {compact && applyIssue && tileId && <p style={ui.helper}>{applyIssue}</p>}
      {regional && tileId && !autoKey && reference?.tileId !== tileId && (!compact || !applyIssue && !busy)
        && <p style={ui.helper}>{compact ? 'Ready to apply to this tile.' : 'Use Apply model to preview predictions for this tile.'}</p>}
      {!autoKey && reference?.tileId === tileId && !predictionCurrent && prediction?.status === 'done' &&
        <p style={ui.helper}>The saved prediction belongs to an earlier model or polygon state. Apply the current model to review a new result.</p>}
      {predictionCurrent && verifiedPrediction?.key === verificationKey && verifiedPrediction.error && <p role="alert" style={ui.error}>{verifiedPrediction.error}</p>}
      {preview?.error && <p role="alert" style={ui.error}>{preview.error}</p>}
      {preview?.note && <p style={ui.helper}>{preview.note}</p>}
      {galleryError && <p role="alert" style={ui.error}>Prediction previews could not be prepared: {galleryError}</p>}
      {!compact && !!preview?.candidates.length && <div role="group" aria-label="Model prediction review" style={{marginTop: 8}}>
        <p style={ui.helper}>{preview.candidates.length} model {preview.candidates.length === 1 ? 'proposal' : 'proposals'} · {reviewConfig && !galleryError ? 'click cards in Simple View to select or deselect them.' : options.downstreamEditorId ? 'select proposals in the list to add them to Map Editor.' : 'select them on Autark or in the list.'}</p>
        {reviewConfig && !galleryError && <div aria-live="polite" style={{marginTop: 6}}>
          {selectedIndices.length && galleryFrame.data.id.length
            ? <SelectedPredictionPreviews rows={galleryFrame.data} indices={selectedIndices}/>
            : <p style={ui.helper}>{galleryFrame.data.id.length ? 'Select prediction cards to review them here.' : 'Preparing prediction image cards…'}</p>}
        </div>}
        <div style={ui.row}>
          {(!reviewConfig || !!galleryError) && <div role="group" aria-label="Predictions to add" style={{maxHeight: 160, overflowY: 'auto', width: '100%'}}>
            {preview.candidates.map((item, index) => <label key={item.id} style={{...ui.row, gap: 6}}>
              <input type="checkbox" aria-label={`Select predicted ${item.kind} ${index + 1}`} disabled={busy} checked={selectedCandidateIds.includes(item.id)}
                onChange={event => {
                  const checked = event.currentTarget.checked;
                  setSelectedCandidateIds(ids => checked ? [...ids, item.id] : ids.filter(id => id !== item.id));
                }}/>
              {item.kind === 'polygon' ? 'Polygon' : 'Line'} {index + 1}
            </label>)}
          </div>}
          <Button disabled={busy || !predictionCurrent || !selectedCandidates.length} onClick={() => run(acceptPrediction)}>Add selected predictions to Map Editor</Button>
        </div>
      </div>}
      {!compact && <details open={settingsOpen} onToggle={event => setSettingsOpen(event.currentTarget.open)}
        style={{...ui.panel, marginTop: 8, padding: 0}}>
        <DisclosureSummary icon="settings" title="Model settings" open={settingsOpen} controls={settingsId}/>
        <div id={settingsId} style={modelPanelBodyStyle}>{modelSettings}</div>
      </details>}
      {!compact && trainingSettings}

    </section> : null,
  };
}
