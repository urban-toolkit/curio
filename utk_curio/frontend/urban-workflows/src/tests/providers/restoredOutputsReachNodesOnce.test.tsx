/**
 * A load hands each output it restores to each node below it once.
 *
 * Opening a dataflow, a shared link to it or its dashboard restores its saved
 * outputs (`ProjectLoader.applyResult`): `outputs` gets them, for a save and a
 * play's `reuse`, and `hydrateRestoredOutputs` passes them down the edges the
 * load built. The load builds those edges by replaying each saved edge through
 * `onConnect`, which hands a new edge its source's output from `outputsRef`;
 * `setOutputs` writes that ref at once, before the replay runs, so the replay
 * found the restored outputs there and handed them over as well. Every node
 * below a restored output got it twice, and a Data Pool fetched its artifact
 * twice.
 *
 * A new edge from the producer, one the user draws or one Duplicate selection
 * wires into a copy, hands its output to the edge's own target. It also pushed
 * that output to every node the producer already fed, so each of them took it
 * in again.
 *
 * The real ProjectLoader, FlowProvider, useWorkflowOperations and useCode run
 * here, under a router on the dataflow's or the dashboard's address; the
 * projects and runs APIs are mocked. A delivery is a new `data.input` on a
 * node: each one is a fresh object (`normalizeFlowInput`), and a node's effects
 * run again on it, so the bridge records every value a node commits.
 */
import React, { useEffect } from 'react';
import { render, act, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Position, ReactFlow, ReactFlowProvider } from 'reactflow';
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

const mockShowToast = jest.fn();
const mockGetProject = jest.fn();
const mockGetShared = jest.fn();
const mockUpdateProject = jest.fn();

jest.mock('../../api/projectsApi', () => {
  const actual = jest.requireActual('../../api/projectsApi');
  return {
    ...actual,
    projectsApi: {
      ...actual.projectsApi,
      get: (...args: any[]) => mockGetProject(...args),
      getShared: (...args: any[]) => mockGetShared(...args),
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
      // A reopened canvas asks for the dataflow's last run: it has none.
      listForProject: () => Promise.resolve([]),
    },
  };
});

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

// The scenario commands open the Scenario Catalog drawer, whose provider this
// suite does not mount.
jest.mock('../../providers/scenarioCatalog/scenarioCatalogDrawerContext', () => ({
  useScenarioCatalogDrawer: () => ({
    openScenarioCatalogDrawer: jest.fn(),
    closeScenarioCatalogDrawer: jest.fn(),
    isScenarioCatalogDrawerOpen: false,
  }),
}));

jest.mock('../../hook/useVega', () => ({
  useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

// A connection the user draws goes through the node type check, which reads
// descriptors this suite does not register. What is tested is the hand-over.
jest.mock('../../ConnectionValidator', () => ({
  ConnectionValidator: { checkBoxCompatibility: () => true },
}));

import FlowProvider, { useFlowContext } from '../../providers/FlowProvider';
import { ProjectLoader } from '../../components/ProjectLoader';
import { useScenarioActions } from '../../components/scenarios/useScenarioActions';
import { CURIO_UNIVERSAL_NODE_TYPE, NodeType, SupportedType } from '../../constants';
import { registerNode } from '../../registry/nodeRegistry';
import type { NodeDescriptor } from '../../registry/types';
import { bringsNothingNew, isRestoredInput } from '../../utils/restoredInput';

const PROJECT_ID = '5f0c7a2e-91d4-4b6a-8c3e-2d7f1a9b4e60';

const DATA_LOADING = 'curio.builtin/data-loading';
const DATA_POOL = 'curio.builtin/data-pool';
const VEGA = 'curio.builtin/vis-vega';
/** Python Computation: one input port that grows a circle per edge. */
const COMPUTATION = 'curio.builtin/python-computation';

// The node a load restores, and the nodes below it.
/** A frame, saved. */
const PRODUCER = 'producer';
/** A tuple, saved as a bundle. */
const TUPLE = 'tuple';
/** Never ran: nothing saved. */
const IDLE = 'idle';
/** The producer's one input. */
const POOL = 'pool';
/** The producer on its one circle. */
const SUMMARY = 'summary';
/** The producer on circle 0 and the tuple on circle 1. */
const JOIN = 'join';
/** Below the pool, which never runs here. */
const CHART = 'chart';
/** The idle node on its one circle. */
const WAITING = 'waiting';
const IDS = [PRODUCER, TUPLE, IDLE, POOL, SUMMARY, JOIN, CHART, WAITING];
/** A Python node put on the canvas after the load, which nothing feeds. */
const ADDED = 'added';

/** The saved outputs, as `GET /api/projects/<id>` lists them. */
const SAVED = [
  { node_id: PRODUCER, filename: 'art_producer', data_type: 'dataframe' },
  { node_id: TUPLE, filename: 'art_tuple', data_type: 'outputs' },
];
/** Each saved output as the nodes below it take it in. */
const FRAME = { path: 'art_producer', dataType: 'dataframe' };
const TUPLE_REF = { path: 'art_tuple', dataType: 'outputs' };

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

function spec() {
  const node = (id: string, type: string, x: number, y: number) => ({
    id, type, x, y, content: '', in: 'DEFAULT', out: 'DEFAULT', goal: '', metadata: { keywords: [] },
  });
  const edge = (source: string, target: string, targetHandle: string) => ({
    id: `${source}->${target}:${targetHandle}`, source, target, sourceHandle: 'out', targetHandle,
  });
  return {
    dataflow: {
      name: 'Restored once',
      task: '',
      description: '',
      packages: [],
      datasets: [],
      nodes: [
        node(PRODUCER, DATA_LOADING, 0, 0),
        node(TUPLE, COMPUTATION, 0, 500),
        node(IDLE, DATA_LOADING, 0, 1000),
        node(POOL, DATA_POOL, 700, 0),
        node(SUMMARY, COMPUTATION, 700, 500),
        node(JOIN, COMPUTATION, 700, 1000),
        node(WAITING, COMPUTATION, 700, 1500),
        node(CHART, VEGA, 1400, 0),
      ],
      edges: [
        edge(PRODUCER, POOL, 'in'),
        edge(PRODUCER, SUMMARY, 'in'),
        edge(PRODUCER, JOIN, 'in'),
        edge(TUPLE, JOIN, 'in_1'),
        edge(IDLE, WAITING, 'in'),
        edge(POOL, CHART, 'in'),
      ],
    },
  };
}

/** What `GET /api/projects/<id>` (or its shared twin) answers. */
function loadResponse() {
  return {
    project: {
      id: PROJECT_ID, name: 'Restored once', spec_revision: 2,
      updated_at: '2026-10-08T09:00:00Z', categories: {},
    },
    spec: spec(),
    outputs: SAVED.map((ref) => ({ ...ref })),
  };
}

type FlowApi = ReturnType<typeof useFlowContext>;
let api: FlowApi;
let scenarioActions: ReturnType<typeof useScenarioActions>;
/** Every value each node's `data.input` committed, in order: one per delivery. */
let delivered: Map<string, unknown[]>;

const Bridge: React.FC = () => {
  api = useFlowContext();
  scenarioActions = useScenarioActions();
  const { nodes } = api;
  useEffect(() => {
    for (const node of nodes) {
      const input = node.data?.input;
      if (input === undefined || input === null || input === '') continue;
      const values = delivered.get(node.id) ?? [];
      if (!values.includes(input)) values.push(input);
      delivered.set(node.id, values);
    }
  }, [nodes]);
  return (
    <div style={{ width: 800, height: 600 }}>
      <ReactFlow
        nodes={api.nodes}
        edges={api.edges}
        onNodesChange={api.onNodesChange}
        onEdgesChange={api.onEdgesChange}
      />
    </div>
  );
};

/** Open the saved dataflow at its address, as the canvas or as its dashboard. */
function open(page: 'dataflow' | 'dashboard') {
  const dashboard = page === 'dashboard';
  render(
    <MemoryRouter initialEntries={[`/${page}/${PROJECT_ID}`]}>
      <Routes>
        <Route
          path={`/${page}/:id`}
          element={
            <ReactFlowProvider>
              <FlowProvider dashboardOn={dashboard}>
                <ProjectLoader presentation={dashboard}>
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

const deliveriesTo = (id: string) => delivered.get(id) ?? [];

async function wait(ms: number) {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
  });
}

/** The load landed and passed its outputs on; anything later has had its turn. */
async function settle() {
  await waitFor(() => expect(deliveriesTo(JOIN)).not.toHaveLength(0), { timeout: 5000 });
  // The restored outputs go down a tick after the load (hydrateRestoredOutputs).
  await wait(50);
}

function expectEachRestoredOutputOnce() {
  expect({
    [POOL]: deliveriesTo(POOL),
    [SUMMARY]: deliveriesTo(SUMMARY),
    [JOIN]: deliveriesTo(JOIN),
    [CHART]: deliveriesTo(CHART),
    [WAITING]: deliveriesTo(WAITING),
  }).toEqual({
    [POOL]: [FRAME],
    [SUMMARY]: [FRAME],
    // Both circles in one value, in circle order: never one of them alone.
    [JOIN]: [{ dataType: 'outputs', data: [FRAME, TUPLE_REF] }],
    // The pool never runs here, and nothing was saved for the idle node.
    [CHART]: [],
    [WAITING]: [],
  });
}

beforeEach(() => {
  delivered = new Map();
  mockGetProject.mockResolvedValue(loadResponse());
  mockGetShared.mockResolvedValue(loadResponse());
  mockUpdateProject.mockImplementation(async (id: string) => ({
    id, name: 'Restored once', spec_revision: 3, spec: spec(), categories: {}, outputs: [],
  }));
});

afterEach(() => {
  jest.clearAllMocks();
});

describe('a load hands each restored output to each node below it once', () => {
  test('when the dataflow is reopened', async () => {
    open('dataflow');
    await settle();

    expect(mockGetShared).not.toHaveBeenCalled();
    expectEachRestoredOutputOnce();
  });

  test('when a shared link opens it', async () => {
    mockGetProject.mockRejectedValue(Object.assign(new Error('not found'), { status: 404 }));

    open('dataflow');
    await settle();

    // A canvas asks for the results an invited editor's runs left it with.
    expect(mockGetShared).toHaveBeenCalledWith(PROJECT_ID, { lastResults: true, signal: expect.any(AbortSignal) });
    expectEachRestoredOutputOnce();
  });

  test('when its dashboard opens', async () => {
    open('dashboard');
    await settle();

    expectEachRestoredOutputOnce();
  });
});

// A chart or a map nobody wrote draws the starter it fills with only when a load
// brought its input (`utils/restoredInput`, components/UniversalNode).
describe('what a load hands down can be told from what a person wires', () => {
  /** Whether a load brought what each node holds now. */
  const restored = (...ids: string[]) =>
    Object.fromEntries(ids.map((id) => [id, isRestoredInput(dataOf(id)?.input)]));
  /** *id* hands on rows of its own, as a node that drew or fetched does. */
  const handsOn = (id: string) => act(async () => {
    api.applyNewOutput({ nodeId: id, output: { path: `art_${id}`, dataType: 'dataframe' } });
  });

  test.each(['dataflow', 'dashboard'] as const)('in the %s opened', async (page) => {
    open(page);
    await settle();

    expect(restored(POOL, SUMMARY, JOIN)).toEqual({ [POOL]: true, [SUMMARY]: true, [JOIN]: true });
  });

  test('a connection somebody draws hands down the same output unmarked', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    await connect(PRODUCER, ADDED);

    expect(dataOf(ADDED).input).toEqual(FRAME);
    expect(restored(ADDED, SUMMARY)).toEqual({ [ADDED]: false, [SUMMARY]: true });
  });

  test('nor a connection from a node that handed on several of them', async () => {
    open('dataflow');
    await settle();
    // A Data Pool's output is what it was handed: here both, as the load brought them.
    const { input } = dataOf(JOIN);
    await act(async () => {
      api.applyNewOutput({ nodeId: POOL, output: input });
    });
    await addPythonNode(ADDED);
    await connect(POOL, ADDED);

    expect(dataOf(ADDED).input).toEqual(input);
    expect(restored(ADDED, JOIN)).toEqual({ [ADDED]: false, [JOIN]: true });
  });

  test("a Data Pool that hands its rows on hands them on as the load's", async () => {
    open('dataflow');
    await settle();
    expect(deliveriesTo(CHART)).toEqual([]);

    await handsOn(POOL);

    expect(deliveriesTo(CHART)).toHaveLength(1);
    expect(restored(CHART)).toEqual({ [CHART]: true });
  });

  test('a node that ran hands on what is new', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    await connect(SUMMARY, ADDED);

    await handsOn(SUMMARY);

    expect(deliveriesTo(ADDED)).toHaveLength(1);
    expect(restored(SUMMARY, ADDED)).toEqual({ [SUMMARY]: true, [ADDED]: false });

    // And the pool, once what feeds it ran again.
    await handsOn(PRODUCER);
    await handsOn(POOL);
    expect(restored(POOL, CHART)).toEqual({ [POOL]: false, [CHART]: false });
  });
});

// A node that draws its input lists a run only for what is new here
// (`utils/restoredInput`): whoever opens a dataflow, or watches someone else's
// run, runs nothing.
describe('what is only shown here can be told from what somebody made here', () => {
  /** Whether each node holds what is new here, to one that has drawn nothing. */
  const isNew = (...ids: string[]) =>
    Object.fromEntries(ids.map((id) => [id, !bringsNothingNew(dataOf(id)?.input, undefined)]));

  test('what a load brought is only shown; a connection somebody draws hands down what is new', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    await connect(PRODUCER, ADDED);

    expect(isNew(POOL, SUMMARY, JOIN, ADDED)).toEqual({ [POOL]: false, [SUMMARY]: false, [JOIN]: false, [ADDED]: true });
  });

  test("so is an outcome of another tab's run, which no load brought, and this tab's own run is new", async () => {
    open('dataflow');
    await settle();
    const ranAgain = { path: 'art_again', dataType: 'dataframe' };
    await act(async () => {
      api.hydrateRestoredOutputs([{ nodeId: PRODUCER, output: ranAgain }] as any);
    });
    await wait(50);
    expect(dataOf(SUMMARY).input).toEqual(ranAgain);
    expect(isNew(POOL, SUMMARY)).toEqual({ [POOL]: false, [SUMMARY]: false });
    expect(isRestoredInput(dataOf(SUMMARY).input)).toBe(false);

    await act(async () => {
      api.applyNewOutput({ nodeId: PRODUCER, output: ranAgain });
    });
    expect(isNew(POOL, SUMMARY)).toEqual({ [POOL]: true, [SUMMARY]: true });
  });

  test('what a pool hands on, once or again before the chart below draws, is as new as what came to it', async () => {
    open('dataflow');
    await settle();
    const rows = () => act(async () => {
      api.applyNewOutput({ nodeId: POOL, output: { path: 'art_pool', dataType: 'dataframe' } });
    });
    for (let times = 0; times < 2; times += 1) {
      await rows();
      expect(isNew(CHART)).toEqual({ [CHART]: false });
    }
    await act(async () => {
      api.applyNewOutput({ nodeId: PRODUCER, output: { path: 'art_again', dataType: 'dataframe' } });
    });
    for (let times = 0; times < 2; times += 1) {
      await rows();
      expect(isNew(CHART)).toEqual({ [CHART]: true });
    }
  });

  test('and so is what a node makes by itself of what is only shown here, or lets a selection pass', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    await connect(SUMMARY, ADDED);
    const output = () => ({ path: 'art_made', dataType: 'dataframe' });
    for (const [said, news] of [[{}, true], [{ onlyShown: true }, false], [{ ranNothing: true }, false]] as const) {
      await act(async () => {
        api.applyNewOutput({ nodeId: SUMMARY, output: output(), ...said });
      });
      expect(isNew(ADDED)).toEqual({ [ADDED]: news });
    }
  });
});

// These two pass before the change too. They pin what the edge replay still
// does: set up a circle whose source has nothing to give, and hand a node the
// canvas already had a new edge's output.
describe('what the load still does', () => {
  test('a circle whose source has no saved output is wired and waits', async () => {
    open('dataflow');
    await settle();

    const waiting = api.nodes.find((n) => n.id === WAITING);
    expect(waiting?.data?.input).toBe('');
    expect(Array.isArray(waiting?.data?.inputSlots)).toBe(true);
    expect(waiting?.data?.sourceSlots?.[0]).toBe(IDLE);
  });

  test('Duplicate selection hands the copy the output that feeds it', async () => {
    open('dataflow');
    await settle();

    await act(async () => {
      api.onNodesChange([{ id: SUMMARY, type: 'select', selected: true }]);
    });
    await act(async () => {
      scenarioActions.duplicate();
    });
    await wait(50);

    const copies = api.nodes.filter((n) => !IDS.includes(n.id));
    expect(copies).toHaveLength(1);
    expect(api.edges.some((e) => e.source === PRODUCER && e.target === copies[0].id)).toBe(true);
    expect(copies[0].data?.input).toEqual(FRAME);
  });
});

/** How many values each node had committed: a mark to read what came after. */
function mark(): Map<string, number> {
  return new Map(Array.from(delivered, ([id, values]) => [id, values.length] as const));
}

/** What *id* was handed after *before*. */
const handedSince = (before: Map<string, number>, id: string) =>
  deliveriesTo(id).slice(before.get(id) ?? 0);

/** What the nodes the load handed the restored outputs to were handed after *before*. */
function handedToTheFedNodes(before: Map<string, number>) {
  return {
    [POOL]: handedSince(before, POOL),
    [SUMMARY]: handedSince(before, SUMMARY),
    [JOIN]: handedSince(before, JOIN),
  };
}
const NOTHING_MORE = { [POOL]: [], [SUMMARY]: [], [JOIN]: [] };

const dataOf = (id: string): any => api.nodes.find((n) => n.id === id)?.data;

/** A Python node, as a palette drag puts one on the canvas. */
async function addPythonNode(id: string) {
  await act(async () => {
    api.addNode(
      {
        id,
        type: CURIO_UNIVERSAL_NODE_TYPE,
        position: { x: 1400, y: 1000 },
        data: { nodeId: id, nodeType: `${COMPUTATION}@1`, input: '', inputTypes: [], code: '', defaultCode: '' },
      } as any,
      undefined,
      false,
    );
  });
}

/** A connection the user draws: the canvas hands `onConnect` the connection alone. */
async function connect(source: string, target: string, targetHandle = 'in') {
  await act(async () => {
    api.onConnect({ source, sourceHandle: 'out', target, targetHandle });
  });
  await wait(50);
}

/** Duplicate selection on *id* alone; the copy it made. */
async function duplicate(id: string) {
  const present = new Set(api.nodes.map((n) => n.id));
  await act(async () => {
    api.onNodesChange([{ id, type: 'select', selected: true }]);
  });
  await act(async () => {
    scenarioActions.duplicate();
  });
  await wait(50);
  const copies = api.nodes.filter((n) => !present.has(n.id));
  expect(copies).toHaveLength(1);
  return copies[0];
}

describe("a new edge hands its source's output to its own target alone", () => {
  test('a connection the user draws, then one into the next circle', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    mockShowToast.mockClear();

    let before = mark();
    await connect(PRODUCER, ADDED);
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, ADDED)).toEqual([FRAME]);

    // Dropped on the taken circle, it lands on the next one. The node reads
    // both, in circle order, from this one hand-over.
    before = mark();
    await connect(TUPLE, ADDED);
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, ADDED)).toEqual([{ dataType: 'outputs', data: [FRAME, TUPLE_REF] }]);
    expect(api.edges.filter((e) => e.target === ADDED).map((e) => e.targetHandle)).toEqual(['in', 'in_1']);
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  test('an edge moved to another node clears the node it left', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);

    const before = mark();
    const moved = api.edges.find((e) => e.source === PRODUCER && e.target === SUMMARY)!;
    await act(async () => {
      api.onEdgesDelete([moved]);
      api.onEdgesChange([{ type: 'remove', id: moved.id }]);
    });
    await connect(PRODUCER, ADDED);

    expect(dataOf(SUMMARY).input).toBe('');
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, ADDED)).toEqual([FRAME]);
  });

  test('Duplicate selection hands the output to the copy, and nothing to the nodes that hold it', async () => {
    open('dataflow');
    await settle();

    const before = mark();
    const copy = await duplicate(SUMMARY);
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, copy.id)).toEqual([FRAME]);
  });

  test('a copy with two circles fed from outside reads both in one value, in circle order', async () => {
    open('dataflow');
    await settle();

    const before = mark();
    const copy = await duplicate(JOIN);
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, copy.id)).toEqual([{ dataType: 'outputs', data: [FRAME, TUPLE_REF] }]);
  });

  test('a copy whose second circle waits for a node that never ran reads nothing yet', async () => {
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    await connect(PRODUCER, ADDED);
    await connect(IDLE, ADDED);
    expect(dataOf(ADDED).input).toBe('');

    const before = mark();
    const copy = await duplicate(ADDED);
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, copy.id)).toEqual([]);
    const data = dataOf(copy.id);
    expect(data.inputSlots[0]).toEqual(FRAME);
    expect(data.sourceSlots.slice(0, 2)).toEqual([PRODUCER, IDLE]);
    expect(data.input).toBe('');
  });

  test('a merge that adds a connection and no node hands the output to its target', async () => {
    // A merge (`loadParsedTrill` with `merge`, as a scenario copy or drop
    // makes one) whose nodes are on the canvas already.
    open('dataflow');
    await settle();
    await addPythonNode(ADDED);
    const nodes = api.nodes.filter((n) => n.id === PRODUCER || n.id === ADDED);
    const edge = { id: 'producer-added', source: PRODUCER, sourceHandle: 'out', target: ADDED, targetHandle: 'in' };

    const before = mark();
    // No work is left for the canvas, as between two changes (after each
    // change the canvas sets its suggestion count again, which renders once
    // with nothing new). Two updates that change nothing leave it so even
    // when a render was still due, and nothing runs between them and the
    // merge, which then queues nothing before its connection.
    act(() => api.setOutputs((outputs) => outputs));
    act(() => api.setOutputs((outputs) => outputs));
    act(() => {
      api.loadParsedTrill('Restored once', '', nodes, [edge], false, true);
    });
    await wait(50);

    expect(api.edges.some((e) => e.id === edge.id)).toBe(true);
    expect(handedToTheFedNodes(before)).toEqual(NOTHING_MORE);
    expect(handedSince(before, ADDED)).toEqual([FRAME]);
  });
});
