/**
 * A scenario dragged in from the Scenario Catalog brings the results its
 * project saved, and its box shows them: a node that arrives holding its saved
 * output reads Done on its card, not Stale. A reopened dataflow's collapsed
 * scenario shows the results its load restored the same way. A scenario that
 * joins the copy of its set an earlier drop made is wired to nodes the canvas
 * already had, whose outputs may have changed since: a copy one of them feeds
 * reads Stale.
 *
 * Example 06's "Twice as tall", as it was before the Shade package's nodes and
 * as it is written out here, dropped into an empty dataflow, brings its shadow
 * step holding the layers it handed on and its Roads node, a Python node,
 * holding the roads its project saved. Both cards in the scenario's box
 * read Stale, and the Roads card stayed so: a node holding its saved output
 * runs nothing.
 *
 * A drop loads its copies as opening a dataflow loads its nodes
 * (`useScenarioDrop`, then `useCode().loadTrill` with the restored outputs),
 * and `loadParsedTrill` replays each saved edge through `onConnect`. That
 * replay marked each edge's target stale, the nodes holding a restored output
 * among them, and a card reads a stale mark before the node's output
 * (`outputStatus`).
 *
 * The real ProjectLoader, FlowProvider, useWorkflowOperations, useCode,
 * useScenarioDrop and CanvasScenarioLayers run here, under a router on the
 * dataflow's address; the projects and runs APIs and the Scenario Catalog's
 * routes are mocked, the routes answering as the server plans and copies a
 * drop. The nodes are React Flow's plain nodes, so nothing runs or draws: a
 * card shows what the drop or the load left.
 */
import React, { useMemo } from 'react';
import { render, act, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Position, ReactFlow, ReactFlowProvider, type Connection } from 'reactflow';
import { faCircle } from '@fortawesome/free-solid-svg-icons';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

// A new id each time, as uuid gives them: a drop names each copy, loader,
// scenario and set with one. The stub the suites share answers one id always.
jest.mock('uuid', () => {
  let calls = 0;
  return { v4: () => `00000000-0000-4000-8000-${String(++calls).padStart(12, '0')}` };
});

const mockShowToast = jest.fn();
const mockGetProject = jest.fn();
const mockUpdateProject = jest.fn();
const mockGetCopyPlan = jest.fn();
const mockCopyInto = jest.fn();

jest.mock('../../api/projectsApi', () => {
  const actual = jest.requireActual('../../api/projectsApi');
  return {
    ...actual,
    projectsApi: {
      ...actual.projectsApi,
      get: (...args: any[]) => mockGetProject(...args),
      update: (...args: any[]) => mockUpdateProject(...args),
    },
  };
});

jest.mock('../../services/runs/runsApi', () => {
  const actual = jest.requireActual('../../services/runs/runsApi');
  return {
    ...actual,
    runsApi: {
      ...actual.runsApi,
      // An opened canvas asks for the dataflow's last run: it has none.
      listForProject: () => Promise.resolve([]),
    },
  };
});

jest.mock('../../services/scenarioCatalog/scenarioCatalogApi', () => ({
  scenarioCatalogApi: {
    getCopyPlan: (...args: any[]) => mockGetCopyPlan(...args),
    copyInto: (...args: any[]) => mockCopyInto(...args),
  },
}));

jest.mock('../../registry/packageRegistryBootstrap', () => ({
  refreshPackageRegistry: () => Promise.resolve(),
}));

jest.mock('../../providers/packages/useEnsureWorkflowDeps', () => ({
  useEnsureWorkflowDeps: () => () => {},
}));

jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));

jest.mock('../../providers/CollaborationProvider', () => ({
  useCollab: () => ({
    lockedNodes: {},
    lockNode: jest.fn(),
    unlockNode: jest.fn(),
    onRemote: jest.fn(),
  }),
}));

// The canvas here binds to no doc of the dataflow, so a drop takes the open
// dataflow's id as it is: it would otherwise wait out the bind each time.
jest.mock('../../providers/FlowProvider', () => {
  const actual = jest.requireActual('../../providers/FlowProvider');
  return {
    __esModule: true,
    ...actual,
    default: actual.default,
    useFlowContext: () => {
      const flow = actual.useFlowContext();
      return { ...flow, ensureProjectId: async () => flow.projectId };
    },
  };
});

jest.mock('../../components/apiSettings/useHostedGuest', () => ({
  ...jest.requireActual('../../components/apiSettings/useHostedGuest'),
  useHostedGuest: () => false,
}));

// The box's commands open the Scenario Catalog drawer, whose provider this
// suite does not mount.
jest.mock('../../providers/scenarioCatalog/scenarioCatalogDrawerContext', () => ({
  useScenarioCatalogDrawer: () => ({
    openScenarioCatalogDrawer: jest.fn(),
    closeScenarioCatalogDrawer: jest.fn(),
    isScenarioCatalogDrawerOpen: false,
  }),
}));

// The pointers of the others in the room, drawn beside the boxes, read the
// doc's presence, which this canvas has none of.
jest.mock('../../components/collab/CanvasCursors', () => ({ CanvasCursors: () => null }));

jest.mock('../../hook/useVega', () => ({
  useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

import FlowProvider, { useFlowContext } from '../../providers/FlowProvider';
import { ProjectLoader } from '../../components/ProjectLoader';
import { CanvasScenarioLayers } from '../../components/scenarios/CanvasScenarioLayers';
import { useScenarioDrop, type DroppedScenario } from '../../components/scenarios/useScenarioDrop';
import { NodeType, SupportedType } from '../../constants';
import { registerNode } from '../../registry/nodeRegistry';
import type { NodeDescriptor } from '../../registry/types';
import type {
  ScenarioCopyOutput,
  ScenarioCopyPlan,
  ScenarioCopyResult,
  ScenarioDragPayload,
} from '../../services/scenarioCatalog';
import { runKeyOf } from '../../utils/references/runKeys';
import { scenarioCanvasView } from '../../utils/scenarios/scenarioCanvasView';

/** The empty dataflow the scenarios are dropped into. */
const TARGET_ID = '5f0c7a2e-91d4-4b6a-8c3e-2d7f1a9b4e61';
/** The project the scenarios come from, which ran and saved its results. */
const SOURCE_ID = '0b9d6c1e-2f3a-4b5c-8d7e-6f5a4b3c2d1e';
const SOURCE_NAME = 'Back Bay road sunlight when buildings change';
/** A saved dataflow with a collapsed scenario, reopened. */
const SAVED_ID = '9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d';

const AUTARK = 'curio.builtin/autk-grammar';
const DATA_LOADING = 'curio.builtin/data-loading';
const DATA_POOL = 'curio.builtin/data-pool';
/** Python Computation: one input port that grows a circle per edge. */
const COMPUTATION = 'curio.builtin/python-computation';

beforeAll(() => {
  // Python Computation as its shipped manifest declares its input: `[1,n]`.
  const descriptor: NodeDescriptor = {
    id: `${COMPUTATION}@1` as NodeType,
    category: 'computation',
    label: 'Python Computation',
    icon: faCircle,
    inputPorts: [{ types: [SupportedType.DATAFRAME], cardinality: '[1,n]' }],
    outputPorts: [{ types: [SupportedType.DATAFRAME] }],
    editor: 'code',
    inPalette: true,
    description: '',
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    adapter: {
      handles: [
        { id: 'in', type: 'target', position: Position.Left },
        { id: 'out', type: 'source', position: Position.Right },
      ],
      editor: { code: true, grammar: false, widgets: false },
      container: {},
      useNodeBehavior: () => ({}),
    },
  };
  registerNode(descriptor);
});

function specNode(id: string, type: string, title: string | null, content: string, x: number, y: number) {
  return {
    id, type, x, y, content, in: 'DEFAULT', out: 'DEFAULT', goal: '', metadata: { keywords: [] },
    ...(title ? { title } : {}),
  };
}

function specEdge(source: string, target: string) {
  return { id: `reactflow__edge-${source}out-${target}in`, source, target };
}

// Example 06's "Twice as tall", as it was before the Shade package's nodes, a
// step only a browser runs above a Python node, as the server plans its drop into
// a dataflow that holds nothing of its set: the shadow step (its spec trimmed), the
// map of the roads it hands on, and the Roads node, which takes the roads for
// the chart. The map and the Roads node are its last nodes, which the set's
// shared outcomes read; none of those lands with it alone. The Data Pool its
// shadow step reads crosses into it, and arrives as a Data Loading node with
// what Back Bay layers passed on.
const DATA = 'whatif-data';
const POOL = 'whatif-pool';
const COMPUTE = 'whatif-modified-compute';
const MAP = 'whatif-modified-map';
const ROADS = 'whatif-modified-roads';
const ROADS_CODE = [
  '# The shadow step hands on all five of its layers, the roads with each',
  "# one's minutes of sunlight among them. This takes the roads, for the",
  "# chart of the scenarios' mean sunlight.",
  'return [!! input_0:table_osm_roads !!]',
  '',
].join('\n');

const TWICE_AS_TALL: ScenarioCopyPlan = {
  scenario: { id: 's-twice', name: 'Twice as tall', color: '#e86a3c', description: 'Every building twice as tall.' },
  set: { id: 'set-s-baseline', name: 'Back Bay road sunlight' },
  project: { id: SOURCE_ID, name: SOURCE_NAME },
  nodes: [COMPUTE, MAP, ROADS],
  // A drawing Autark node saves nothing: the shadow step's output stands for the map's.
  last: [
    { nodeId: MAP, sources: [COMPUTE] },
    { nodeId: ROADS, sources: [ROADS] },
  ],
  context: [{ nodeId: POOL, label: 'Data Pool', source: { nodeId: DATA, copiedFrom: [] } }],
  shared: [],
  outcomes: ['whatif-compare-chart', 'whatif-compare-difference', 'whatif-difference-map'],
  dataflow: {
    nodes: [
      specNode(COMPUTE, AUTARK, 'Shadow study', '{"compute": [{"dataRef": "table_osm_roads", "outputColumnName": "sunlight"}]}', 1308, 1214),
      specNode(MAP, AUTARK, 'Roads by sunlight', '{"map": {"layerRefs": [{"dataRef": "table_osm_roads", "getFnv": "sunlight"}]}}', 1970, 1214),
      specNode(ROADS, COMPUTATION, 'Roads', ROADS_CODE, 2087, 1934),
    ],
    edges: [specEdge(POOL, COMPUTE), specEdge(COMPUTE, MAP), specEdge(COMPUTE, ROADS)],
  },
  packages: [],
  toRun: [],
  problems: [],
};

// Example 06's "Baseline", the first scenario of the same set: the same three
// steps at every building's own height, over the same Data Pool, which
// arrives as a Data Loading node with what Back Bay layers passed on.
const BASELINE_COMPUTE = 'whatif-baseline-compute';
const BASELINE_MAP = 'whatif-baseline-map';
const BASELINE_ROADS = 'whatif-baseline-roads';

const BASELINE: ScenarioCopyPlan = {
  scenario: { id: 's-baseline', name: 'Baseline', color: '#3567c7', description: 'Every building at its own height.' },
  set: TWICE_AS_TALL.set,
  project: TWICE_AS_TALL.project,
  nodes: [BASELINE_COMPUTE, BASELINE_MAP, BASELINE_ROADS],
  last: [
    { nodeId: BASELINE_MAP, sources: [BASELINE_COMPUTE] },
    { nodeId: BASELINE_ROADS, sources: [BASELINE_ROADS] },
  ],
  context: TWICE_AS_TALL.context,
  shared: [],
  outcomes: TWICE_AS_TALL.outcomes,
  dataflow: {
    nodes: [
      specNode(BASELINE_COMPUTE, AUTARK, 'Shadow study', '{"compute": [{"dataRef": "table_osm_roads", "outputColumnName": "sunlight"}]}', 1308, 0),
      specNode(BASELINE_MAP, AUTARK, 'Roads by sunlight', '{"map": {"layerRefs": [{"dataRef": "table_osm_roads", "getFnv": "sunlight"}]}}', 1970, 0),
      specNode(BASELINE_ROADS, COMPUTATION, 'Roads', ROADS_CODE, 2087, 720),
    ],
    edges: [specEdge(POOL, BASELINE_COMPUTE), specEdge(BASELINE_COMPUTE, BASELINE_MAP), specEdge(BASELINE_COMPUTE, BASELINE_ROADS)],
  },
  packages: [],
  toRun: [],
  problems: [],
};

// A scenario whose Python node reads its rows through a Data Pool of its own.
// The pool passes rows on and saves nothing, so the Python node's only edge
// comes from a copy that arrives with no output.
const LAYERS = 'layers';
const LEVER_POOL = 'summary-pool';
const SUMMARY = 'summary';
const SUMMARY_CODE = 'return [!! input_0 !!]\n';
const SUMMARIES = { id: 'set-s-summary', name: 'Summaries' };

const SUMMARIZED: ScenarioCopyPlan = {
  scenario: { id: 's-summary', name: 'Summarized', color: '#2f8f4a', description: '' },
  set: SUMMARIES,
  project: { id: SOURCE_ID, name: SOURCE_NAME },
  nodes: [LEVER_POOL, SUMMARY],
  last: [{ nodeId: SUMMARY, sources: [SUMMARY] }],
  context: [{ nodeId: LAYERS, label: 'Layers', source: { nodeId: LAYERS, copiedFrom: [] } }],
  shared: [],
  outcomes: [],
  dataflow: {
    nodes: [
      specNode(LEVER_POOL, DATA_POOL, null, '', 645, 0),
      specNode(SUMMARY, COMPUTATION, 'Summary', SUMMARY_CODE, 1290, 0),
    ],
    edges: [specEdge(LAYERS, LEVER_POOL), specEdge(LEVER_POOL, SUMMARY)],
  },
  packages: [],
  toRun: [],
  problems: [],
};

/** The file a source node's saved output is in, as the copy names it. */
const fileOf = (source: string) => `art_${source}`;

/** The dataset the copy made of a context node's saved output, as the Data Catalog lists it. */
function datasetOf(source: string) {
  const id = `computed-${source}`;
  return {
    id,
    title: 'Back Bay layers',
    format: 'bundle',
    uri: `${id}@1/data/bundle.json`,
    path: null,
    origin: 'computed',
    loaderSnippet: {
      language: 'python',
      imports: [],
      pathVariable: null,
      code: `layers = curio_load_data("${id}")`,
      returnVariable: 'layers',
    },
  };
}

/**
 * What `POST /api/scenarios/<project>/<scenario>/copy` answers for *plan*: a
 * dataset for each context loader, and every output asked for copied and
 * restored on its copy.
 */
function copied(plan: ScenarioCopyPlan, outputs: ScenarioCopyOutput[]): ScenarioCopyResult {
  const contextSources = new Set(plan.context.map((entry) => entry.source?.nodeId));
  return {
    packages: [],
    added: [],
    datasets: Object.fromEntries(
      outputs.filter((output) => contextSources.has(output.source)).map((output) => [output.node, datasetOf(output.source)]),
    ),
    outputs: outputs.map((output) => ({ node_id: output.node, filename: fileOf(output.source), data_type: 'outputs' })),
  };
}

/** What `GET /api/projects/<id>` answers: the empty dataflow, or the saved one. */
function loadResponse(id: string) {
  if (id !== SAVED_ID) {
    return {
      project: {
        id: TARGET_ID, name: 'Shadow comparison', spec_revision: 1,
        updated_at: '2026-10-27T09:00:00Z', categories: {},
      },
      spec: { dataflow: { name: 'Shadow comparison', task: '', nodes: [], edges: [] } },
      outputs: [],
    };
  }
  return {
    project: {
      id: SAVED_ID, name: 'Summarized layers', spec_revision: 4,
      updated_at: '2026-10-27T09:00:00Z', categories: {},
    },
    spec: {
      dataflow: {
        name: 'Summarized layers',
        task: '',
        nodes: [
          specNode(LAYERS, DATA_LOADING, 'Layers', 'return curio_load_data("layers")\n', 0, 0),
          specNode(LEVER_POOL, DATA_POOL, null, '', 645, 0),
          specNode(SUMMARY, COMPUTATION, 'Summary', SUMMARY_CODE, 1290, 0),
        ],
        edges: [specEdge(LAYERS, LEVER_POOL), specEdge(LEVER_POOL, SUMMARY)],
        scenarios: [
          {
            id: 's-summary', name: 'Summarized', color: '#2f8f4a', nodes: [LEVER_POOL, SUMMARY],
            set: SUMMARIES.id, context: [LAYERS], outcomes: [], collapsed: true,
          },
        ],
        scenarioSets: [SUMMARIES],
      },
    },
    // The loader and the summary ran and were saved; the pool saves nothing.
    outputs: [
      { node_id: LAYERS, filename: fileOf(LAYERS), data_type: 'dataframe' },
      { node_id: SUMMARY, filename: fileOf(SUMMARY), data_type: 'dataframe' },
    ],
  };
}

type FlowApi = ReturnType<typeof useFlowContext>;
let api: FlowApi;
let drop: ReturnType<typeof useScenarioDrop>;

const Bridge: React.FC = () => {
  api = useFlowContext();
  drop = useScenarioDrop();
  const { nodes, edges, scenarios, scenarioSets } = api;
  // What MainCanvas hands its scenario layers.
  const view = useMemo(
    () => scenarioCanvasView(nodes, edges, scenarios ?? [], { sets: scenarioSets }),
    [nodes, edges, scenarios, scenarioSets],
  );
  return (
    <div style={{ width: 800, height: 600 }}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={api.onNodesChange}
        onEdgesChange={api.onEdgesChange}
      />
      <CanvasScenarioLayers view={view} editable />
    </div>
  );
};

/** Open the dataflow *id* on the canvas, at its address. */
function open(id: string) {
  render(
    <MemoryRouter initialEntries={[`/dataflow/${id}`]}>
      <Routes>
        <Route
          path="/dataflow/:id"
          element={
            <ReactFlowProvider>
              <FlowProvider>
                <ProjectLoader>
                  <Bridge />
                </ProjectLoader>
              </FlowProvider>
            </ReactFlowProvider>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

async function wait(ms: number) {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
  });
}

/** The empty dataflow, open and saved, so a drop has a project to copy into. */
async function openTheEmptyDataflow() {
  open(TARGET_ID);
  await waitFor(() => expect(api.projectId).toBe(TARGET_ID), { timeout: 5000 });
}

/**
 * Drop *plan*'s scenario onto the canvas, as a card dragged from the drawer;
 * the dropped scenario's id. *joins*: an earlier drop made the copy of its set
 * here, which this one joins.
 */
async function dropScenario(plan: ScenarioCopyPlan, joins = false): Promise<string> {
  mockGetCopyPlan.mockResolvedValue(plan);
  mockCopyInto.mockImplementation(
    async (_dragged: ScenarioDragPayload, _target: string, _present: string[], outputs: ScenarioCopyOutput[]) =>
      copied(plan, outputs),
  );
  const payload: ScenarioDragPayload = {
    projectId: SOURCE_ID, scenarioId: plan.scenario.id, name: plan.scenario.name,
    setId: plan.set.id, setName: plan.set.name,
  };
  let dropped = null as DroppedScenario | null;
  await act(async () => {
    dropped = await drop(payload, { x: 1300, y: 0 });
  });
  // The restored outputs go down a tick after the load (hydrateRestoredOutputs).
  await wait(50);
  expect(mockShowToast).not.toHaveBeenCalledWith(expect.anything(), 'error');
  // The first scenario of its set here makes the set's copy; a later one joins it.
  expect(mockShowToast).toHaveBeenCalledWith(
    `Added "${plan.scenario.name}" from ${SOURCE_NAME} ${joins ? 'to' : 'as'} the scenario set "${plan.set.name}".`,
    'success',
  );
  expect(dropped).not.toBeNull();
  return dropped!.scenario;
}

/** The copy of each node of the source project the drop made, by the original's id. */
function copies(): Map<string, any> {
  const byOriginal = new Map<string, any>();
  for (const node of api.nodes) {
    const lineage: unknown = node.data?.copiedFrom;
    if (Array.isArray(lineage) && lineage.length > 0) byOriginal.set(lineage[lineage.length - 1], node);
  }
  return byOriginal;
}

/** A node's card in its scenario's collapsed box: its text, and the word its status shows. */
function boxCard(scenarioId: string, nodeId: string | undefined) {
  const card = document.querySelector(`[data-scenario-box="${scenarioId}"] [data-scenario-row="${nodeId}"]`);
  const status = card?.querySelector('[data-tone]');
  if (!card || !status) return null;
  return { text: card.textContent ?? '', status: status.textContent, tone: status.getAttribute('data-tone') };
}

const done = (title: string) => ({ text: expect.stringContaining(title), status: 'Done', tone: 'done' });

beforeEach(() => {
  mockGetProject.mockImplementation(async (id: string) => loadResponse(id));
  mockUpdateProject.mockImplementation(async (id: string) => ({
    ...loadResponse(id).project, spec: loadResponse(id).spec, outputs: [],
  }));
});

afterEach(() => {
  jest.clearAllMocks();
});

describe("a dropped scenario's nodes show the results its project saved, not Stale", () => {
  test("example 06's Twice as tall: its shadow step and its Roads node read Done", async () => {
    await openTheEmptyDataflow();
    const scenario = await dropScenario(TWICE_AS_TALL);

    const copy = copies();
    const shadow = copy.get(COMPUTE);
    const roads = copy.get(ROADS);
    // The Data Pool's stand-in arrived with what Back Bay layers passed on,
    // the shadow step with the layers it handed on, and the Roads node with
    // the roads its project saved.
    expect(copy.get(DATA)?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(DATA)}` });
    expect(shadow?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(COMPUTE)}` });
    expect(roads?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(ROADS)}` });
    // The box lists all three. The map's card waits for the map to draw,
    // which nothing does here.
    expect(boxCard(scenario, copy.get(MAP)?.id)).not.toBeNull();
    expect({ shadow: boxCard(scenario, shadow.id), roads: boxCard(scenario, roads.id) }).toEqual({
      shadow: done('Shadow study'),
      roads: done('Roads'),
    });
  });

  test('a Python node fed through a Data Pool of the scenario reads Done', async () => {
    await openTheEmptyDataflow();
    const scenario = await dropScenario(SUMMARIZED);

    const copy = copies();
    const summary = copy.get(SUMMARY);
    // The pool arrives with no output, and the summary with the one its project saved.
    expect(copy.get(LEVER_POOL)?.data?.output).toBeUndefined();
    expect(summary?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(SUMMARY)}` });
    expect(boxCard(scenario, summary.id)).toEqual(done('Summary'));
  });
});

/** The nodes a play of *target* starts at once. */
function startedBy(target: string): string[] {
  const before = new Map(api.nodes.map((node) => [node.id, node.data?.triggerExec]));
  act(() => {
    api.playNodesUpTo(target);
  });
  const started = api.nodes.filter((node) => node.data?.triggerExec !== before.get(node.id));
  // Its end stops the walk's watchdog, which would outlive the test.
  act(() => {
    api.cancelRun();
  });
  return started.map((node) => node.id);
}

/** The loader standing in for the Data Pool runs with *code*, its own unless given: every run hands on a new output. */
async function runLoader(output: string, code?: string) {
  const { id, data } = copies().get(DATA);
  if (code !== undefined) Object.assign(data, { code, executedCode: runKeyOf(code, data.widgets, data.selections) });
  act(() => {
    api.applyNewOutput({ nodeId: id, output: { path: output, dataType: 'outputs' } });
  });
  await wait(50);
}

describe("a play in a dropped scenario reuses the results its project saved", () => {
  test("example 06's Twice as tall: its Roads node runs alone, also once the loader above it ran again with nothing changed", async () => {
    await openTheEmptyDataflow();
    await dropScenario(TWICE_AS_TALL);
    await runLoader('art_layers-again');

    const roads = copies().get(ROADS).id;
    expect(startedBy(roads)).toEqual([roads]);
  });

  test("example 06's Twice as tall beside Baseline: its Roads node runs alone, until the loader both read runs with other code", async () => {
    await openTheEmptyDataflow();
    await dropScenario(BASELINE);
    await dropScenario(TWICE_AS_TALL, true);
    const copy = copies();
    const [shadow, roads] = [copy.get(COMPUTE).id, copy.get(ROADS).id];

    await runLoader('art_layers-again');
    expect(startedBy(roads)).toEqual([roads]);

    await runLoader('art_other-layers', 'return curio_load_data("other-layers")\n');
    // The shadow step leads the play, and the Roads node waits for it.
    expect(startedBy(roads)).toEqual([shadow]);
  });
});

describe("a reopened dataflow's collapsed scenario shows the results its load restored, not Stale", () => {
  test('its Python node fed through a Data Pool reads Done, until a new edge reaches it', async () => {
    open(SAVED_ID);
    await waitFor(() => expect(boxCard('s-summary', SUMMARY)).not.toBeNull(), { timeout: 5000 });
    // The restored outputs go down a tick after the load (hydrateRestoredOutputs).
    await wait(50);

    expect(api.nodes.find((node) => node.id === SUMMARY)?.data?.output?.code).toBe('success');
    expect(boxCard('s-summary', SUMMARY)).toEqual(done('Summary'));

    // A new input still leaves the node's result stale: this edge is one the
    // load never replayed.
    act(() => {
      api.onConnect(
        { source: LAYERS, target: SUMMARY, sourceHandle: 'out', targetHandle: 'in_1' } as Connection,
        undefined, undefined, undefined, false, true,
      );
    });
    await wait(50);
    expect(boxCard('s-summary', SUMMARY)).toEqual({ text: expect.stringContaining('Summary'), status: 'Stale', tone: 'stale' });
  });
});

/** What the Data Loading node standing in for the Data Pool holds once it is changed and run again. */
const EDITED_LAYERS = { path: 'art_edited-layers', dataType: 'outputs' };

describe("a scenario joining its set's copy here reads Stale where a node the canvas already had feeds it", () => {
  test("example 06's Twice as tall after Baseline, whose loader ran again: its shadow step reads Stale, its Roads node Done", async () => {
    await openTheEmptyDataflow();
    await dropScenario(BASELINE);
    const loader = copies().get(DATA);
    expect(loader?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(DATA)}` });

    // The loader standing in for the Data Pool is changed and run: the run
    // hands the flow its new output, as every run does.
    act(() => {
      api.applyNewOutput({ nodeId: loader.id, output: EDITED_LAYERS });
    });
    await wait(50);

    // Twice as tall joins the set's copy Baseline made. Its plan is the one
    // above: the server's would also bring the two shared outcomes that read
    // both scenarios' maps, which this case leaves out.
    const scenario = await dropScenario(TWICE_AS_TALL, true);

    const copy = copies();
    const shadow = copy.get(COMPUTE);
    const roads = copy.get(ROADS);
    // It brought no loader of its own: its shadow step is wired to
    // Baseline's, which handed it the layers it holds now, while the result
    // the shadow step holds was made from those its project's pool passed on.
    expect(api.nodes.filter((node) => (node.data?.copiedFrom as string[] | undefined)?.at(-1) === DATA)).toHaveLength(1);
    expect(api.edges.filter((edge) => edge.target === shadow?.id).map((edge) => edge.source)).toEqual([loader.id]);
    expect(shadow?.data?.input).toEqual(EDITED_LAYERS);
    expect(shadow?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(COMPUTE)}` });
    expect(roads?.data?.output).toEqual({ code: 'success', content: `Saved to file: ${fileOf(ROADS)}` });
    // So the shadow step's card reads Stale. The Roads node, fed by the
    // shadow step's copy alone, shows the roads its project saved.
    expect({ shadow: boxCard(scenario, shadow?.id), roads: boxCard(scenario, roads?.id) }).toEqual({
      shadow: { text: expect.stringContaining('Shadow study'), status: 'Stale', tone: 'stale' },
      roads: done('Roads'),
    });
  });
});
