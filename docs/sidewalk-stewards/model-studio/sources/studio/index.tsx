import React from 'react';
import pointOnFeature from '@turf/point-on-feature';
import type {NodeBehaviorData, NodeBehaviorResult, UseNodeStateReturn} from '@curio/registry/types';
import {coeditingPick} from './recife/coeditingGeometry';
import {MAX_REGIONAL_PREDICTIONS, useNativeLearning} from './recife/useNativeLearning';
import {PredictionGallery} from './predictionGallery';
import {regionalTileSelection, useRegionalTileView} from './recife/useRegionalTileSelection';
import {persistNativeLearningSettings, stageBuildingPreview} from './recife/coeditingNativeEditor';
import type {NativeLearningOptions, NativePredictionCandidate} from './recife/nativeLearningTypes';
import type {SidewalkBehaviorData} from './recife/runtimeTypes';
import {Button, ui} from './recife/learning/ui';
import binding from './binding.json';
import {connectMap, hasMapLink} from './mapLink';
import {defaultScore, minimumScore, preparePredictionCode, readSettings, validScore, writeSettings} from './settings';
import {applyBuildings, connectedOrthophoto, previewBuildings} from './geoai';
import {appearances, proposalPreview, sidewalkChanges, useMapPredictionPreview, type PreviewLayer} from './mapPreview';
import {useMapEditContinuity} from './mapEditContinuity';
import {focusAutarkTile, useTileSpotlight} from './tileSpotlight';
import {selectActiveTile, useActiveTile} from './activeTile';
import {ProposalReview, type ProposalItem} from './ProposalReview';
import {StudioModelPicker, StudioTabs, type StudioTab} from './StudioTabs';
import type {CoeditingFeature} from './recife/coeditingGeometry';
import {buildingLayer, editorId, editorReference, networkLayer, polygonLayer, readEditorOutput, studioId, type SavedEditor} from './editor';

const mapNodeId = 'inspect-network';
const tileToCase = new Map(Object.entries(binding.tiles).map(([name, id]) => [id, name]));
const coveredTiles = new Set(binding.coveredTiles);
const trainingTiles = new Set(binding.trainingTiles);
const noLayers: PreviewLayer[] = [];
const noProposals: ProposalItem[] = [];
type BuildingDraft = {tileId: string; score: number; dataset: string; runId: string; features: CoeditingFeature[]};
type PreviewMode = 'proposals' | 'changes' | 'hidden';
type ReviewView = {mode: PreviewMode; selectedOnly: boolean; located?: string; selected?: string[]};
type BatchTile = {tileId: string; runId: string; items: ProposalItem[]};
type BatchReview = {tiles: BatchTile[]; model: 'geoai' | 'sidewalk'; score: number; editorPath?: string; modelVersion?: string};
const defaultReview: ReviewView = {mode: 'proposals', selectedOnly: true};

const tileName = (tile: string) => tileToCase.has(tile) ? `${tileToCase.get(tile)} · ${tile}` : tile;
const sidewalkItems = (candidates: NativePredictionCandidate[]): ProposalItem[] => candidates.map((item, index) => ({
  ...item, label: `${item.kind === 'polygon' ? 'Polygon' : 'Line'} ${index + 1}`,
}));
const buildingItems = (draft: BuildingDraft): ProposalItem[] => draft.features.map((feature, index) => ({
  id: `${draft.runId}:${feature.properties.proposal_id ?? index}`, label: `Building ${index + 1}`, kind: 'building', feature,
}));

function PreviewLegend({types}: {types: PreviewLayer['type'][]}) {
  return <div style={{...ui.row, gap: 8, marginTop: 6}}>
    {types.map(type => {
      const {color, title} = appearances[type];
      return <span key={type} style={ui.helper}>
        <span aria-hidden="true" style={{display: 'inline-block', width: 10, height: 9, marginRight: 4,
          background: `rgb(${color.r}, ${color.g}, ${color.b})`, border: '1px solid var(--curio-border-strong)'}}/>
        {title}
      </span>;
    })}
  </div>;
}

function MapControls({mode, choose, buildings}: {mode: PreviewMode; choose: (mode: PreviewMode) => void; buildings: boolean}) {
  return <section aria-label="Map preview" style={{marginTop: 8}}>
    <div style={{...ui.row, flexWrap: 'wrap'}}>
      <Button selected={mode === 'proposals'} aria-pressed={mode === 'proposals'} onClick={() => choose('proposals')}>Proposals</Button>
      {!buildings && <Button selected={mode === 'changes'} aria-pressed={mode === 'changes'} onClick={() => choose('changes')}>Tile2Net changes</Button>}
      <Button selected={mode === 'hidden'} aria-pressed={mode === 'hidden'} onClick={() => choose('hidden')}>Hide preview</Button>
    </div>
    {mode === 'proposals' && <PreviewLegend types={buildings ? ['buildings'] : ['sidewalks', 'network']}/>}
    {mode === 'changes' && <>
      <PreviewLegend types={['added', 'removed']}/>
      <p style={ui.helper}>Compares the full prediction with the original Tile2Net mask. These differences are for reference.</p>
    </>}
  </section>;
}

function useCommittedEditor(flowId: string | undefined) {
  const [state, setState] = React.useState<{value?: SavedEditor; error?: string}>({});
  const last = React.useRef<SavedEditor>();
  React.useEffect(() => {
    if (!flowId) return;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    async function refresh() {
      try {
        if (document.visibilityState === 'hidden') return;
        const reference = await editorReference(flowId!, controller.signal);
        if (last.current?.input.path !== reference.path) {
          const value = await readEditorOutput(reference, controller.signal);
          if (!controller.signal.aborted) last.current = value;
        }
        if (!controller.signal.aborted) setState(before => before.value === last.current && !before.error
          ? before : {value: last.current});
      } catch (error) {
        if (!controller.signal.aborted) setState(before => before.error === String(error) ? before : {error: String(error)});
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 3000);
      }
    }
    void refresh();
    return () => {controller.abort(); clearTimeout(timer);};
  }, [flowId]);
  return state;
}

function MapSelectionSetup({flowId, onReady}: {flowId: string; onReady: (ready: boolean) => void}) {
  const [linked, setLinked] = React.useState<boolean>();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const controller = React.useMemo(() => new AbortController(), [flowId]);
  React.useEffect(() => {
    void hasMapLink(flowId, controller.signal).then(ready => {
      if (!controller.signal.aborted) {
        setLinked(ready);
        onReady(ready);
      }
    }).catch(problem => {
      if (!controller.signal.aborted) setError(String(problem));
    });
    return () => controller.abort();
  }, [flowId, controller]);

  async function link() {
    setBusy(true);
    setError('');
    try {
      await connectMap(flowId, controller.signal);
      window.location.reload();
    } catch (problem) {
      if (!controller.signal.aborted) setError(String(problem));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <>{linked === false && <Button disabled={busy} onClick={() => void link()}>
    Finish Studio setup
  </Button>}{error && <p role="alert" style={ui.error}>{error}</p>}</>;
}

function GeoAISettings({busy, score, onScore, onScoreCommit}: {
  busy: boolean; score: number; onScore: (score: number) => void; onScoreCommit: (score: number) => void;
}) {
  return <>
    <strong>GeoAI USA RGB Mask R-CNN</strong>
    <label style={{...ui.field, marginTop: 8}}>
      Minimum GeoAI score <output aria-label="Current GeoAI score">{score.toFixed(2)}</output>
      <input type="range" aria-label="Minimum GeoAI score" min={minimumScore} max={1} step={0.05} value={score} disabled={busy}
        onChange={event => onScore(event.currentTarget.valueAsNumber)}
        onPointerUp={event => onScoreCommit(event.currentTarget.valueAsNumber)}
        onKeyUp={event => onScoreCommit(event.currentTarget.valueAsNumber)}/>
    </label>
    <p style={ui.helper}>This model is an ONNX export for prediction. It has no training checkpoint configured in this Studio.</p>
  </>;
}

function useWestLoopStudio(data: NodeBehaviorData, state: UseNodeStateReturn): NodeBehaviorResult {
  const flowId = window.location.pathname.match(/^\/dataflow\/([^/]+)\/?$/)?.[1];
  const enabled = data.nodeId === studioId && flowId === binding.flowId;
  useMapEditContinuity(enabled ? mapNodeId : undefined, editorId);
  const local = useCommittedEditor(enabled ? flowId : undefined);
  const activeTile = useActiveTile(enabled ? mapNodeId : undefined, editorId, coveredTiles,
    local.value?.featureLayers, data.interactions);
  const [setupReady, setSetupReady] = React.useState(false);
  const [notice, setNotice] = React.useState('');
  const [editedScore, setEditedScore] = React.useState<number>();
  const scoreWrite = React.useRef(false);
  const [changingModel, setChangingModel] = React.useState(false);
  const [buildingAction, setBuildingAction] = React.useState<'preview' | 'send' | null>(null);
  const [buildingPreviews, setBuildingPreviews] = React.useState<Record<string, BuildingDraft>>({});
  const [buildingResult, setBuildingResult] = React.useState('');
  const [reviews, setReviews] = React.useState<Record<string, ReviewView>>({});
  const [showTileBoundaries, setShowTileBoundaries] = React.useState(true);
  const [pickingTile, setPickingTile] = React.useState(false);
  const [pickedTiles, setPickedTiles] = React.useState<string[]>([]);
  const [studioTab, setStudioTab] = React.useState<StudioTab>('apply');
  const tabsId = React.useId();
  const [pendingTile, setPendingTile] = React.useState<string>();
  const [batch, setBatch] = React.useState<BatchReview>();
  const [batchProgress, setBatchProgress] = React.useState('');
  const [showBatch, setShowBatch] = React.useState(false);
  const buildingRequest = React.useRef<AbortController>();
  React.useEffect(() => () => buildingRequest.current?.abort(), []);
  const focus = useRegionalTileView(mapNodeId, enabled);
  const tileId = focus.tileId;
  const tileLabel = tileId && tileName(tileId);
  const spotlightTile = !!focus.confirmedTileId && coveredTiles.has(focus.confirmedTileId);
  React.useEffect(() => {
    if (!pickingTile) return;
    function cancel(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setPickingTile(false);
        setNotice('');
      }
    }
    window.addEventListener('keydown', cancel);
    return () => window.removeEventListener('keydown', cancel);
  }, [pickingTile]);
  React.useEffect(() => {
    if (!pendingTile) return;
    if (focus.confirmedTileId === pendingTile) {
      setPendingTile(undefined);
      return;
    }
    const timeout = window.setTimeout(() => {
      setPendingTile(undefined);
      setNotice('The picked tile did not load at full resolution. Pick it again or zoom into it on Autark.');
    }, 10000);
    return () => window.clearTimeout(timeout);
  }, [pendingTile, focus.confirmedTileId]);
  const documentCode = data.defaultCode ?? state.code;
  const [write, setWrite] = React.useState<{before: string; after: string}>();
  const source = write && documentCode === write.before ? write.after : documentCode;
  const config = readSettings(source);
  const model = config.studioModel === 'geoai' ? 'geoai' : 'sidewalk';
  const score = editedScore ?? (validScore(config.geoaiScore) ? config.geoaiScore : defaultScore);
  function setCode(code: string) {
    setWrite({before: documentCode, after: code});
    state.setCode(code);
  }
  async function chooseModel(next: string) {
    if (!flowId || changingModel || next === model) return;
    setChangingModel(true);
    setNotice('');
    try {
      const code = writeSettings(source, {...config, studioModel: next, geoaiScore: score});
      await persistNativeLearningSettings(flowId, data.nodeId, source, code, 'Select Model Studio model');
      setCode(code);
    } catch (error) {
      setNotice(String(error));
    } finally {
      setChangingModel(false);
    }
  }
  async function saveScore(next: number) {
    if (!flowId || !setupReady || !validScore(next) || next === config.geoaiScore || scoreWrite.current) return;
    scoreWrite.current = true;
    setNotice('');
    try {
      const code = writeSettings(source, {...config, geoaiScore: next});
      await persistNativeLearningSettings(flowId, data.nodeId, source, code, 'Set GeoAI confidence threshold');
      setCode(code);
      setEditedScore(draft => draft === next ? undefined : draft);
    } catch (error) {
      setNotice(String(error));
    } finally {
      scoreWrite.current = false;
    }
  }
  const options = React.useMemo<NativeLearningOptions>(() => ({
    mapNodeId, polygonLayer, networkLayer, idKey: 'feature_id',
    downstreamEditorId: editorId, learning: config.learning,
    regionalLearning: {sourceId: binding.sourceId, polygonLayer, networkLayer},
    readSettings, writeSettings,
  }), [source]);
  const preparationData: SidewalkBehaviorData = {...data, agentsDataflowId: flowId,
    input: local.value?.input, outputCallback: data.outputCallback, interactionsCallback: data.interactionsCallback};
  const training = useNativeLearning(preparationData, {...state, code: source, setCode}, options,
    local.value?.layers ?? null, coeditingPick(data.interactions, options), enabled && setupReady && model === 'sidewalk'
      && (!tileId || trainingTiles.has(tileId) || pickedTiles.length > 0),
    local.value?.layers, false, model === 'sidewalk', true);

  const savedBuildingPreview = tileId ? buildingPreviews[tileId] : undefined;
  const draft = model === 'geoai' && savedBuildingPreview?.score === score ? savedBuildingPreview : undefined;
  const sidewalkPreview = training.mapPreview?.tileId === tileId && model === 'sidewalk' ? training.mapPreview : null;
  const runId = sidewalkPreview?.runId ?? draft?.runId ?? '';
  const view = reviews[runId] ?? defaultReview;
  const setReview = (next: ReviewView) => {
    if (runId) setReviews(previous => ({...previous, [runId]: next}));
  };
  const items = React.useMemo<ProposalItem[]>(() => {
    if (draft) return buildingItems(draft);
    return sidewalkPreview ? sidewalkItems(sidewalkPreview.candidates) : noProposals;
  }, [draft, sidewalkPreview]);
  const selected = React.useMemo(() => new Set(view.selected ?? items.map(item => item.id)), [view.selected, items]);
  const selectedOnly = view.selectedOnly;
  const located = items.find(item => item.id === view.located);
  const activeBatch = batch?.model === model && (model === 'geoai' ? batch.score === score
    : batch.editorPath === local.value?.input.path && batch.modelVersion === training.activeModelVersion) ? batch : undefined;
  const extraItems = React.useMemo(() => !showBatch || !activeBatch ? noProposals : activeBatch.tiles
    .filter(result => result.tileId !== tileId)
    .flatMap(result => {
      const review = reviews[result.runId];
      if (review?.mode === 'hidden') return [];
      return review?.selectedOnly && review.selected ? result.items.filter(item => review.selected!.includes(item.id)) : result.items;
    }), [activeBatch, showBatch, tileId, reviews]);

  function selectProposals(ids: string[], isolate?: string) {
    if (tileId) selectActiveTile(mapNodeId, tileId);
    if (isolate) {
      setShowBatch(false);
      setReview({...view, mode: 'proposals', selected: ids, selectedOnly: true, located: isolate});
    } else setReview({...view, mode: 'proposals', selected: ids,
      located: selectedOnly && view.located && !ids.includes(view.located) ? undefined : view.located});
  }

  function locateProposal(id: string) {
    if (tileId) selectActiveTile(mapNodeId, tileId);
    setReview({...view, mode: 'proposals', located: view.located === id ? undefined : id});
  }

  const comparison = React.useMemo<{layers: PreviewLayer[]; note: string}>(() => {
    if (!sidewalkPreview || view.mode !== 'changes') return {layers: noLayers, note: ''};
    if (sidewalkPreview.error) return {layers: noLayers, note: sidewalkPreview.error};
    try {
      return {layers: sidewalkChanges(sidewalkPreview.original, sidewalkPreview.candidates), note: ''};
    } catch (error) {
      return {layers: noLayers, note: error instanceof Error ? error.message : 'Could not compare the sidewalk masks.'};
    }
  }, [sidewalkPreview, view.mode]);
  const previewLayers = React.useMemo<PreviewLayer[]>(() => {
    if (batchProgress || view.mode === 'hidden' || sidewalkPreview?.error) return noLayers;
    return view.mode === 'changes' ? comparison.layers : proposalPreview([...items, ...extraItems],
      new Set([...selected, ...extraItems.map(item => item.id)]), selectedOnly, located);
  }, [batchProgress, view.mode, sidewalkPreview?.error, comparison.layers, items, extraItems, selected, selectedOnly, located]);
  const previewError = useMapPredictionPreview(enabled ? mapNodeId : undefined, previewLayers);
  const marker = React.useMemo(() => {
    if (!located || !tileId || batchProgress || view.mode !== 'proposals') return;
    try {
      const [x, y] = pointOnFeature(located.feature as Parameters<typeof pointOnFeature>[0]).geometry.coordinates;
      if (Number.isFinite(x) && Number.isFinite(y)) return {tileId, label: located.label, point: [x, y] as [number, number]};
    } catch {
      return undefined;
    }
  }, [located, tileId, batchProgress, view.mode]);
  const pickableTiles = model === 'geoai' ? coveredTiles : trainingTiles;
  function centerTile(picked: string) {
    selectActiveTile(mapNodeId, picked);
    if (!focusAutarkTile(mapNodeId, picked)) {
      setNotice('The Autark map is still loading. Pick the tile again when the map is ready.');
      return false;
    }
    setPendingTile(picked);
    setNotice('');
    return true;
  }
  useTileSpotlight(enabled ? mapNodeId : undefined,
    coveredTiles, showTileBoundaries || pickingTile, activeTile, marker, pickedTiles, pickingTile ? {
      tiles: pickableTiles,
      onMiss: () => setNotice('Choose a tile inside the coverage for this model.'),
      onPick: (picked, extend) => {
        if (extend) {
          if (!pickedTiles.includes(picked) && pickedTiles.length >= MAX_REGIONAL_PREDICTIONS) {
            setNotice(`Choose up to ${MAX_REGIONAL_PREDICTIONS} tiles for one run.`);
            return;
          }
          setPickedTiles(previous => previous.includes(picked) ? previous.filter(tile => tile !== picked) : [...previous, picked]);
          selectActiveTile(mapNodeId, picked);
          setNotice('');
        } else if (centerTile(picked)) {
          setPickedTiles([picked]);
          setPickingTile(false);
        }
      },
    } : undefined);

  async function runSelectedTiles(targets: readonly string[]) {
    if (!flowId || buildingRequest.current || scoreWrite.current) return;
    const controller = new AbortController();
    buildingRequest.current = controller;
    setBuildingAction('preview');
    setBatch(undefined);
    setShowBatch(false);
    setBuildingResult('');
    setNotice('');
    const progress = (tile: string, index: number) => setBatchProgress(`Applying model · ${index + 1} of ${targets.length} · ${tileName(tile)}`);
    progress(targets[0], 0);
    try {
      let completed: BatchTile[];
      let failures: {tileId: string; message: string}[];
      if (model === 'sidewalk') {
        const result = await training.applyBatch(targets, controller.signal, progress);
        completed = result.completed.map(({reference, candidates}) => ({tileId: reference.tileId,
          runId: reference.runId, items: sidewalkItems(candidates)}));
        failures = result.failures;
      } else {
        const signal = controller.signal;
        const dataset = await connectedOrthophoto(flowId, signal);
        const drafts: BuildingDraft[] = [];
        failures = [];
        for (const [index, target] of targets.entries()) {
          progress(target, index);
          try {
            const result = await previewBuildings(flowId, tileToCase.get(target) ?? target, score, signal);
            if (result.dataset !== dataset) throw Error('The aerial imagery changed during the run.');
            drafts.push({...result, tileId: target, score});
          } catch (error) {
            signal.throwIfAborted();
            failures.push({tileId: target, message: error instanceof Error ? error.message : String(error)});
          }
        }
        signal.throwIfAborted();
        if (await connectedOrthophoto(flowId, signal) !== dataset) throw Error('The aerial imagery changed during the run.');
        setBuildingPreviews(previous => ({...previous, ...Object.fromEntries(drafts.map(draft => [draft.tileId, draft]))}));
        completed = drafts.map(draft => ({tileId: draft.tileId, runId: draft.runId, items: buildingItems(draft)}));
      }
      controller.signal.throwIfAborted();
      if (completed.length) {
        setBatch({tiles: completed, model, score, editorPath: local.value?.input.path, modelVersion: training.activeModelVersion});
        setShowBatch(targets.length > 1);
      }
      if (failures.length) setNotice(failures.map(failure => `${tileName(failure.tileId)} · ${failure.message}`).join(' '));
    } catch (error) {
      if (!controller.signal.aborted) setNotice(error instanceof Error ? error.message : String(error));
    } finally {
      buildingRequest.current = undefined;
      if (!controller.signal.aborted) {
        setBatchProgress('');
        setBuildingAction(null);
      }
    }
  }

  async function sendBuildingPreview(reviewed: BuildingDraft, features: CoeditingFeature[]) {
    if (!flowId || buildingRequest.current || !local.value || !features.length) return;
    const controller = new AbortController();
    buildingRequest.current = controller;
    setBuildingAction('send');
    setBuildingResult('');
    setNotice('');
    try {
      if (await connectedOrthophoto(flowId, controller.signal) !== reviewed.dataset) {
        throw Error('The aerial imagery changed. Preview this tile again first.');
      }
      const {count, warning} = await stageBuildingPreview(flowId, data.nodeId, source, local.value.input, options,
        buildingLayer, reviewed.tileId, tileToCase.get(reviewed.tileId) ?? reviewed.tileId, features, local.value.buildingIds);
      setBuildingResult(warning || (count ? `${count} building proposals added. Review and commit them in Map Editor.`
        : 'These proposals are already accounted for in Map Editor.'));
      if (count) {
        setReview({...view, selected: [], selectedOnly: true, located: undefined});
      }
    } catch (error) {
      if (!controller.signal.aborted) setNotice(error instanceof Error ? error.message : String(error));
    } finally {
      buildingRequest.current = undefined;
      if (!controller.signal.aborted) setBuildingAction(null);
    }
  }

  async function runBuildings() {
    if (!flowId || buildingRequest.current) return;
    if (scoreWrite.current) {
      setNotice('The GeoAI score is saving. Apply the model once the setting is saved.');
      return;
    }
    const confirmedTile = regionalTileSelection(mapNodeId);
    if (!setupReady || !confirmedTile || !coveredTiles.has(confirmedTile)) {
      const message = 'Zoom into a covered tile on Autark before applying a model.';
      setNotice(message);
      state.setOutput({code: 'error', content: message});
      return;
    }
    const controller = new AbortController();
    buildingRequest.current = controller;
    setBuildingAction('send');
    setBuildingResult('');
    setNotice('');
    try {
      const code = preparePredictionCode(writeSettings(source, {...config, geoaiScore: score}),
        tileToCase.get(confirmedTile) ?? confirmedTile, score);
      await persistNativeLearningSettings(flowId, data.nodeId, source, code, 'Apply model to Autark tile');
      setCode(code);
      if (regionalTileSelection(mapNodeId) !== confirmedTile) {
        throw Error('The map moved before the prediction started. Apply the model to the current tile.');
      }
      const {output, message} = await applyBuildings(flowId, controller.signal);
      if (controller.signal.aborted) return;
      data.outputCallback(data.nodeId, output, {endsNoRun: true});
      setBuildingResult(message);
      setBuildingPreviews({});
      state.setOutput({code: 'success', content: message});
    } catch (error) {
      if (controller.signal.aborted) return;
      const message = error instanceof Error ? error.message : String(error);
      setNotice(message);
      state.setOutput({code: 'error', content: message});
    } finally {
      buildingRequest.current = undefined;
      if (!controller.signal.aborted) setBuildingAction(null);
    }
  }
  if (!enabled) return {contentComponent: <p role='status'>This Model Studio was built for another workflow. Rebuild with your own binding.</p>};
  const buildings = model === 'geoai';
  const activeTab = buildings ? 'apply' : studioTab;
  const targets = pickedTiles.length ? pickedTiles : focus.confirmedTileId ? [focus.confirmedTileId] : [];
  const useBatch = buildings || targets.length > 1 || targets[0] !== focus.confirmedTileId;
  const validTargets = targets.length > 0 && targets.every(target => pickableTiles.has(target));
  const applyDisabled = !validTargets || !setupReady || changingModel || !!buildingAction || !!pendingTile
    || (pickingTile && !pickedTiles.length) || (useBatch ? !buildings && !training.batchReady : training.applyAction.disabled);
  function applyFocusedModel() {
    setPickingTile(false);
    if (useBatch) void runSelectedTiles(targets);
    else {
      setBatch(undefined);
      setShowBatch(false);
      training.applyAction.onClick();
    }
  }
  const panel = <div className="nodrag nopan nowheel" aria-label="Model Studio"
    style={{...ui.body, height: '100%', minHeight: 0, overflowY: 'auto'}}>
    <MapSelectionSetup flowId={flowId!} onReady={setSetupReady}/>
    <PredictionGallery data={preparationData} tileId={tileId} model={model} runId={runId} items={items}
      pending={!!batchProgress || changingModel || !!buildingAction || (!buildings && training.applyAction.running)}
      onLocate={id => {
        if (regionalTileSelection(mapNodeId) === tileId && items.some(item => item.id === id)) {
          if (tileId) selectActiveTile(mapNodeId, tileId);
          setReview({...view, mode: 'proposals', located: id});
        }
      }}/>
    <StudioModelPicker model={model} disabled={!setupReady || training.busy || changingModel || !!buildingAction}
      onChange={next => void chooseModel(next)} version={buildings ? 'Pretrained ONNX' : training.activeModelVersion}
      versionLabel={buildings ? 'GeoAI USA RGB Mask R-CNN' : training.activeModelName}
      settings={buildings
        ? <GeoAISettings busy={!!buildingAction} score={score} onScore={setEditedScore}
            onScoreCommit={next => void saveScore(next)}/>
        : training.settingsComponent}/>
    <StudioTabs id={tabsId} active={activeTab} canTrain={!buildings} onChange={next => {
      if (next === 'train') setPickingTile(false);
      setStudioTab(next);
    }}/>
    {activeTile && activeTile !== tileId && <p style={ui.helper}>Highlighted tile <output aria-label="Highlighted tile">{tileName(activeTile)}</output></p>}
    {notice && <p role="alert" style={ui.error}>{notice}</p>}
    {local.error && <p role="alert" style={ui.error}>{local.error}</p>}
    <section role="tabpanel" id={`${tabsId}-panel-apply`} aria-labelledby={`${tabsId}-tab-apply`} hidden={activeTab !== 'apply'}
      style={activeTab === 'apply' ? {display: 'grid', gap: 6} : undefined}>
    <div style={{...ui.row, justifyContent: 'space-between', flexWrap: 'wrap'}}>
      <p style={ui.helper}>Map tile <output aria-label="Map tile">{tileLabel ?? 'Zoom into Autark'}</output></p>
      <div style={{...ui.row, flexWrap: 'wrap'}}>
        <Button selected={pickingTile} aria-pressed={pickingTile} disabled={!setupReady || training.busy || !!buildingAction || changingModel}
          onClick={() => {setPickingTile(value => !value); setNotice('');}}>
          {pickingTile ? 'Done picking' : 'Pick tile'}
        </Button>
        <Button primary disabled={applyDisabled} title={useBatch ? undefined : training.applyAction.title} onClick={applyFocusedModel}>
          {buildingAction === 'preview' || (!buildings && training.applyAction.running) ? 'Applying model…'
            : targets.length > 1 ? `Apply model to ${targets.length} tiles` : 'Apply model'}
        </Button>
      </div>
    </div>
    <label style={{...ui.row, gap: 4, ...ui.helper}}>
      <input type="checkbox" checked={showTileBoundaries} onChange={event => setShowTileBoundaries(event.currentTarget.checked)}/>
      Tile grid
    </label>
    {pickingTile && <p role="status" style={ui.helper}>Click to pick one tile. Shift-click to add or remove tiles.</p>}
    {!!pickedTiles.length && <div style={{...ui.row, flexWrap: 'wrap'}}>
      <span role="status" style={ui.helper}>{pickedTiles.length} {pickedTiles.length === 1 ? 'tile' : 'tiles'} picked</span>
      <Button disabled={!!buildingAction || training.busy} onClick={() => {setPickedTiles([]); setNotice('');}}>Clear tiles</Button>
    </div>}
    {!!pickedTiles.length && !validTargets && <p role="status" style={ui.helper}>Some picked tiles lack resources for this model.</p>}
    {batchProgress && <p role="status" style={ui.helper}>{batchProgress}</p>}
    {activeBatch && <section aria-label="Applied tiles" style={{...ui.panel, marginTop: 8}}>
      <strong>{activeBatch.tiles.length} {activeBatch.tiles.length === 1 ? 'tile' : 'tiles'} applied</strong>
      {activeBatch.tiles.length > 1 && <label style={{...ui.row, marginTop: 4}}>
        <input type="checkbox" checked={showBatch} onChange={event => setShowBatch(event.currentTarget.checked)}/>
        Show batch on map
      </label>}
      <div style={{...ui.row, flexWrap: 'wrap', maxHeight: 110, overflowY: 'auto', marginTop: 4}}>
        {activeBatch.tiles.map(result => <Button key={result.tileId} selected={result.tileId === tileId}
          disabled={!!buildingAction || training.busy} onClick={() => centerTile(result.tileId)}>
          {tileName(result.tileId)} · {result.items.length}
        </Button>)}
      </div>
    </section>}
    {!pickingTile && pendingTile && <p role="status" style={ui.helper}>Loading tile {pendingTile} at full resolution…</p>}
    {!pickingTile && !pendingTile && !spotlightTile && !tileId && <p style={ui.helper}>Pick a tile or zoom into Autark.</p>}
    {tileId && !coveredTiles.has(tileId) && <p role="status" style={ui.helper}>This tile is outside the saved coverage.</p>}
    {tileId && coveredTiles.has(tileId) && model === 'sidewalk' && !trainingTiles.has(tileId)
      && <p role="status" style={ui.helper}>Sidewalk Stewards needs a tile with complete imagery and Tile2Net coverage.</p>}
    {sidewalkPreview && view.mode === 'changes' && !comparison.note
      && !comparison.layers.some(layer => layer.features.length) && <p role="status" style={ui.helper}>No sidewalk area changes from Tile2Net for this tile.</p>}
    {sidewalkPreview?.error && view.mode !== 'changes' && <p role="alert" style={ui.error}>{sidewalkPreview.error}</p>}
    {comparison.note && <p role="alert" style={ui.error}>{comparison.note}</p>}
    {previewError && <p role="alert" style={ui.error}>{previewError}</p>}
    {!buildings && training.contentComponent}
    {buildings && buildingResult && <p role="status" style={ui.helper}>{buildingResult}</p>}
    {buildings && draft && !draft.features.length && <p role="status" style={ui.helper}>GeoAI found no buildings at this score.</p>}
    {buildings && !draft && !applyDisabled && !activeBatch && <p style={ui.helper}>Ready to apply.</p>}
    {(!!items.length || (sidewalkPreview && !sidewalkPreview.error && !buildings)) && <ProposalReview
      items={items} selected={selected} selectedOnly={selectedOnly} located={located?.id}
      disabled={changingModel || !!buildingAction || (!buildings && training.busy)} sendDisabled={buildings && !local.value}
      visible={view.mode !== 'changes'}
      controls={<MapControls mode={view.mode} buildings={buildings} choose={mode => setReview({...view, mode})}/>}
      onSelection={selectProposals} onLocate={locateProposal}
      onSelectedOnly={value => setReview({...view, mode: 'proposals', selectedOnly: value,
        located: value && !selected.has(view.located ?? '') ? undefined : view.located})}
      onSend={() => {
        if (draft) void sendBuildingPreview(draft, items.filter(item => selected.has(item.id)).map(item => item.feature));
        else training.addSelected(selected, () => setReview({...view, selected: [], selectedOnly: true, located: undefined}));
      }}/>}
    </section>
    {!buildings && <section role="tabpanel" id={`${tabsId}-panel-train`} aria-labelledby={`${tabsId}-tab-train`} hidden={activeTab !== 'train'}>
      <p style={ui.helper}>Map tile <output aria-label="Training tile">{tileLabel ?? 'Zoom into Autark'}</output></p>
      {training.trainingComponent ?? <p style={ui.helper}>Select a tile with complete imagery and Tile2Net coverage to train.</p>}
    </section>}
  </div>;
  return {
    contentComponent: panel,
    modelDropBinding: training.modelDropBinding,
    sendCodeOverride: () => runBuildings(),
  };
}

type Host = {registerBehavior: (name: string, hook: typeof useWestLoopStudio) => void};
(window as Window & {curio?: Host}).curio?.registerBehavior(
  'curio.sidewalk-model-studio/recife-studio', useWestLoopStudio,
);
