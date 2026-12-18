import {studioId, request, type Artifact} from './editor';
import {authHeaders, backend} from './recife/learning/api';
import {fetchData} from './recife/resourceResolver';
import type {CoeditingFeature} from './recife/coeditingGeometry';
import {studioType, validScore} from './settings';
import binding from './binding.json';

const baselineId = 'tile2net-extraction';

interface OutputRef {node_id: string; filename: string; data_type: string}
interface RunStep {nodeId: string; status: string; outputPath?: string; outputType?: string;
  stderrTail?: string; stdoutTail?: string; codeCurrent?: boolean}

/** Reuse the canvas result even when Tile2Net's Data Catalog toggle is off. */
export async function applyBuildings(flowId: string, signal: AbortSignal): Promise<{output: Artifact; message: string}> {
  const projectPath = `/api/projects/${encodeURIComponent(flowId)}`;
  const open = await request(projectPath + '?results=last', signal);
  const baseline = (open.outputs as OutputRef[] | undefined)?.find(output => output.node_id === baselineId);
  if (!baseline?.filename || baseline.data_type !== 'dict') throw Error('Run Tile2Net before applying the model.');
  const response = await fetch(backend() + projectPath + '/runs', {
    method: 'POST', headers: authHeaders(), signal,
    body: JSON.stringify({target: studioId, reuse: {[baselineId]: {path: baseline.filename, dataType: baseline.data_type}}}),
  });
  const accepted = await response.json();
  if (!response.ok || typeof accepted.id !== 'string') throw Error(accepted.error || `Could not start GeoAI (HTTP ${response.status}).`);
  const runPath = `/api/runs/${encodeURIComponent(accepted.id)}`;
  const deadline = Date.now() + 120000;
  while (!signal.aborted && Date.now() < deadline) {
    const run = await request(runPath, signal);
    if (run.status === 'queued' || run.status === 'running') {
      await new Promise(resolve => setTimeout(resolve, 500));
      continue;
    }
    const steps: RunStep[] = run.steps ?? [];
    const studio = steps.find(step => step.nodeId === studioId);
    if (run.status !== 'succeeded' || !studio?.outputPath || studio.outputType !== 'list') {
      throw Error(studio?.stderrTail || run.error || 'Curio did not produce the editable proposal layers.');
    }
    if (studio.codeCurrent === false) throw Error('Model Studio settings changed during prediction. Apply the model again.');
    return {
      output: {path: studio.outputPath, dataType: studio.outputType},
      message: studio.stdoutTail?.split('\n').find(line => line.includes('building footprint proposals'))
        || 'Building proposals ready in Map Editor.',
    };
  }
  if (signal.aborted) throw new DOMException('Prediction view closed', 'AbortError');
  throw Error('GeoAI is still running. Check the dataflow run before applying it again.');
}

export async function connectedOrthophoto(flowId: string, signal: AbortSignal): Promise<string> {
  const projectPath = `/api/projects/${encodeURIComponent(flowId)}`;
  const project = await request(projectPath, signal);
  const flow = project.spec?.dataflow;
  const loader = flow?.nodes?.find((node: any) => node.id === 'load-orthophoto' && node.type === 'curio.builtin/data-loading');
  const widgets = loader?.metadata?.widgets;
  const input = Array.isArray(widgets)
    ? widgets.find(widget => widget?.name === 'data' && widget.type === 'dataset')
    : undefined;
  const dataset = input ? input.value : loader?.metadata?.datasetWidgets?.data?.id;
  if (typeof dataset !== 'string' || !/^imported\.[a-z0-9]+$/.test(dataset)
      || !flow.edges?.some((edge: any) => edge.source === loader.id && edge.target === studioId && edge.type !== 'Interaction')) {
    throw Error('Connect the orthophoto to Model Studio before previewing buildings.');
  }
  return dataset;
}

/** Run preview inference without a node ID or a saved output. */
export async function previewBuildings(flowId: string, tile: string, score: number, signal: AbortSignal) {
  if (!/^(W\d{2}|\d{1,6}_\d{1,6})$/.test(tile) || !validScore(score)) {
    throw Error('Choose a covered tile and a valid GeoAI score.');
  }
  const dataset = await connectedOrthophoto(flowId, signal);
  const code = [
    `from ${binding.moduleName} import predict_buildings`,
    'model = curio_load_model("model.local.geoai-buildings@1")',
    `with curio_load_data(${JSON.stringify(dataset)}, bounds=None) as aerial:`,
    `    frames = predict_buildings(aerial, model, model_name="GeoAI building footprints", pilot_window=${JSON.stringify(tile)}, minimum_score=${score})`,
    'return frames["building_footprint_proposals"].to_geo_dict(drop_id=True)',
  ].map(line => '    ' + line).join('\n');
  const response = await fetch(backend() + '/processPythonCode', {
    method: 'POST', headers: authHeaders(), signal,
    body: JSON.stringify({
      code, nodeType: studioType, dataflowId: flowId,
      nodeName: 'Model Studio · GeoAI preview', saveOutputDataset: false,
    }),
  });
  const reply = await response.json();
  if (!response.ok || reply.output?.dataType !== 'dict' || typeof reply.output.path !== 'string') {
    throw Error(reply.stderr || reply.message || 'GeoAI did not produce a map preview.');
  }
  const artifact = await fetchData(reply.output.path, signal);
  if (artifact?.dataType !== 'dict' || artifact.data?.type !== 'FeatureCollection' || !Array.isArray(artifact.data.features)) {
    throw Error('GeoAI returned an unreadable map preview.');
  }
  return {dataset, runId: reply.output.path as string, features: artifact.data.features as CoeditingFeature[]};
}
