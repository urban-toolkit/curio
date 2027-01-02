/**
 * Several inputs on one node (#662): a template whose one input port takes
 * more than one edge grows a circle per edge. Each edge lands on the free
 * circle, the node reads its inputs as one value in circle order, and deleting
 * an edge closes the gap: all that names an input by its circle follows it, the
 * chips and the typed names in the node's code or document, the input that
 * picks a dataset, and the layers a Map Editor's edits are on. So do the names
 * the nodes below a Data Pool or a view call its tables by. The server
 * closes none, and the canvas then leaves each input on its circle.
 *
 * Drives the REAL FlowProvider (`api.onConnect`, `api.applyNewOutput`,
 * `api.onEdgesDelete`) with the same minimal <ReactFlow> bridge as
 * connectionFanInGuard.test.tsx, over descriptors registered here with the
 * cardinalities the shipped manifest declares.
 */
import React from 'react';
import { render, act } from '@testing-library/react';
import { Position, ReactFlow, ReactFlowProvider } from 'reactflow';
import { faCircle } from '@fortawesome/free-solid-svg-icons';

// ── jsdom polyfills ReactFlow needs ────────────────────────────────────────
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

// ── Mocks: replace the heavy/IO collaborators, keep reactflow REAL ──────────
// The dataflow the canvas loaded, which a canvas bound to its doc binds on
// (`useDataflowDoc`): none unless a test binds the canvas.
const mockLoaded: { current: any } = { current: null };
// The refs the doc hook reads off the workflow's operations, typed as its
// inputs are, so one the harness lacks fails the typecheck, not the hook.
const mockDocRefs: Pick<
  DataflowDocDeps, 'workflowGoalRef' | 'workflowCategoriesRef' | 'scenariosRef' | 'scenarioSetsRef' | 'autoRunRef'
> = {
  workflowGoalRef: { current: '' },
  workflowCategoriesRef: { current: {} },
  scenariosRef: { current: [] },
  scenarioSetsRef: { current: [] },
  autoRunRef: { current: false },
};
jest.mock('../../hook/useWorkflowOperations', () => ({
  useWorkflowOperations: () => ({
    markNodeExecuted: jest.fn(),
    markNodeStale: jest.fn(),
    markDirty: jest.fn(),
    recordOutputs: jest.fn().mockResolvedValue(undefined),
    beginPendingInstall: jest.fn(),
    endPendingInstall: jest.fn(),
    applyRemoveChanges: jest.fn(),
    applyReviewedRemovals: jest.fn(),
    allMinimized: false,
    setAllMinimized: jest.fn(),
    expandStatus: {},
    setExpandStatus: jest.fn(),
    updateDataNode: jest.fn(),
    updateDefaultCode: jest.fn(),
    workflowGoal: '',
    acceptSuggestion: jest.fn(),
    loadedDataflowRef: mockLoaded,
    ...mockDocRefs,
    takeDataflowFields: jest.fn(),
    quietly: (apply: () => unknown) => apply(),
  }),
}));

const mockShowToast = jest.fn();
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

jest.mock('../../hook/useCode', () => ({
  pythonInterpreter: {},
  jsInterpreter: {},
}));

jest.mock('../../hook/useVega', () => ({
  useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

jest.mock('../../ConnectionValidator', () => ({
  ConnectionValidator: { checkBoxCompatibility: () => true },
}));

import FlowProvider, { useFlowContext } from '../../providers/FlowProvider';
import type { DataflowDocProvider } from '../../providers/collab/docProvider';
import type { DataflowDocDeps } from '../../providers/flow/useDataflowDoc';
import { CURIO_UNIVERSAL_NODE_TYPE, NodeType, SupportedType } from '../../constants';
import { registerNode } from '../../registry/nodeRegistry';
import type { NodeDescriptor } from '../../registry/types';
import { circlesIn } from '../../utils/inputSlots';
import { resolveReferences } from '../../utils/references/codeReferences';

function descriptor(id: string, inputCardinality: string | null, more: Partial<NodeDescriptor> = {}): NodeDescriptor {
  return {
    id: id as NodeType,
    category: 'computation',
    label: id,
    icon: faCircle,
    inputPorts: inputCardinality === null ? [] : [{ types: [SupportedType.DATAFRAME], cardinality: inputCardinality }],
    outputPorts: [{ types: [SupportedType.DATAFRAME] }],
    editor: 'code',
    inPalette: true,
    description: '',
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    adapter: {
      handles: [
        ...(inputCardinality === null ? [] : [{ id: 'in', type: 'target' as const, position: Position.Left }]),
        { id: 'out', type: 'source', position: Position.Right },
      ],
      editor: { code: true, grammar: false, widgets: false },
      container: {},
      useNodeBehavior: () => ({}),
    },
    ...more,
  };
}

/** What a chart's template declares, the built-in one's and a package's. */
const CHART = { behavior: 'vega', grammarId: 'vega-lite', hasCode: false, hasGrammar: true };
const CHARTS = ['curio.builtin/vis-vega@1', 'acme.charts/bars@1'];
const MAP = 'curio.builtin/autk-grammar@1';
const MAP_EDITOR = 'curio.builtin/edit-features@1';
const POOL = 'curio.builtin/data-pool@1';
const VIEW = 'curio.builtin/vis-simple@1';
const DATA_EXPORT = 'curio.builtin/data-export@1';

beforeAll(() => {
  registerNode(descriptor('curio.builtin/data-loading@1', null));
  registerNode(descriptor('curio.builtin/python-computation@1', '[1,n]'));
  registerNode(descriptor('acme.steps/two-inputs@1', '[1,2]'));
  registerNode(descriptor('curio.builtin/data-summary@1', '1'));
  CHARTS.forEach((chart) => registerNode(descriptor(chart, '[1,n]', CHART)));
  registerNode(descriptor(MAP, '[0,n]', { behavior: 'autk-grammar', hasCode: false, hasGrammar: true }));
  registerNode(descriptor(MAP_EDITOR, '[1,n]', { behavior: 'edit-features' }));
  registerNode(descriptor(POOL, '[1,n]', { behavior: 'data-pool' }));
  registerNode(descriptor(VIEW, '[1,n]', { behavior: 'simple-vis' }));
  registerNode(descriptor(DATA_EXPORT, '1', { behavior: 'data-export' }));
});

type FlowApi = ReturnType<typeof useFlowContext>;
let api: FlowApi;

const Bridge: React.FC = () => {
  const ctx = useFlowContext();
  api = ctx;
  return (
    <div style={{ width: 800, height: 600 }}>
      <ReactFlow
        nodes={ctx.nodes}
        edges={ctx.edges}
        onNodesChange={ctx.onNodesChange}
        onEdgesChange={ctx.onEdgesChange}
      />
    </div>
  );
};

const PROJECT = 'project-fan-in';
/** The dataflow's doc, as every other tab reads it, when a test binds the canvas. */
let held: DataflowDocProvider | null = null;

/** The dataflow's doc and its mapping, required by the tests that bind the
 *  canvas, the others needing neither. */
function docModules() {
  return {
    ...require('../../providers/collab/docContext'),
    ...require('../../providers/collab/docProvider'),
    ...require('../../providers/collab/docMapping'),
  };
}

function renderFlow() {
  const flow = (
    <ReactFlowProvider>
      <FlowProvider>
        <Bridge />
      </FlowProvider>
    </ReactFlowProvider>
  );
  if (!held) return render(flow);
  const { DataflowDocContext } = docModules();
  return render(
    <DataflowDocContext.Provider value={{ provider: held, synced: true }}>{flow}</DataflowDocContext.Provider>,
  );
}

/** Bind the next canvas to a doc the server synced: an empty dataflow,
 *  loaded as such. */
function bindToDoc() {
  const { DataflowDocProvider: Provider, dataflowToDoc } = docModules();
  const dataflow = { name: '', nodes: [], edges: [] };
  held = new Provider(PROJECT, { canWrite: true }) as DataflowDocProvider;
  dataflowToDoc(dataflow, held.doc, 'doc-1');
  held.synced = true;
  mockLoaded.current = { epoch: 1, projectId: PROJECT, dataflow };
}

/** The dataflow as the doc holds it. */
function docDataflow(): any {
  return docModules().docToDataflow(held!.doc);
}

/** *nodeId*'s code in the doc. */
function docCode(nodeId: string): string | undefined {
  return docDataflow().nodes.find((n: any) => n.id === nodeId)?.content;
}

/** Each value *nodeId*'s code takes in the doc from now on, one per change. */
function watchDocCode(nodeId: string): string[] {
  const seen: string[] = [];
  let last = docCode(nodeId);
  held!.doc.on('afterTransaction', () => {
    const now = docCode(nodeId);
    if (now !== last) seen.push(now as string);
    last = now;
  });
  return seen;
}

/** What the doc holds of *nodeId* and of the connections into it: the circle
 *  each source feeds, the code, and the input that picks each dataset. */
function docOf(nodeId: string) {
  const { nodes, edges } = docDataflow();
  const node = nodes.find((n: any) => n.id === nodeId);
  return {
    circles: Object.fromEntries(edges.map((e: any) => [e.source, e.targetHandle])),
    code: node?.content,
    picks: (node?.metadata?.widgets ?? []).map((w: any) => w.options.pickedBy),
  };
}

/** The same, each time a change of the doc leaves another. */
function watchDoc(nodeId: string): ReturnType<typeof docOf>[] {
  const seen: ReturnType<typeof docOf>[] = [];
  let last = JSON.stringify(docOf(nodeId));
  held!.doc.on('afterTransaction', () => {
    const now = docOf(nodeId);
    if (JSON.stringify(now) !== last) seen.push(now);
    last = JSON.stringify(now);
  });
  return seen;
}

/** The server makes the dataflow *next*, in one change of the doc, as an
 *  agent's change, a program's or a version put back is made. */
async function theServerMakesIt(next: any) {
  const { applyDataflow } = docModules();
  await act(async () => {
    held!.doc.transact(() => applyDataflow(held!.doc, docDataflow(), next), 'server');
  });
  await flush();
}

function makeNode(id: string, nodeType: string, code = '', more: Record<string, unknown> = {}) {
  return {
    id,
    type: CURIO_UNIVERSAL_NODE_TYPE,
    position: { x: 0, y: 0 },
    data: { nodeId: id, nodeType, input: '', inputTypes: [], code, defaultCode: code, ...more },
  } as any;
}

async function flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

async function addNodes(nodes: any[]) {
  await act(async () => {
    nodes.forEach((n) => api.addNode(n, undefined, false));
  });
  await flush();
}

async function connect(source: string, target: string, targetHandle = 'in') {
  await act(async () => {
    api.onConnect(
      { source, target, sourceHandle: 'out', targetHandle } as any,
      undefined, undefined, undefined, false, false,
    );
  });
  await flush();
}

async function output(nodeId: string, path: string, dataType = 'dataframe') {
  await act(async () => {
    api.applyNewOutput({ nodeId, output: { path, dataType } } as any);
  });
  await flush();
}

async function deleteEdges(ids: string[]) {
  const doomed = api.edges.filter((e: any) => ids.includes(e.id));
  await act(async () => {
    api.onEdgesDelete(doomed);
    api.onEdgesChange(doomed.map((e: any) => ({ type: 'remove', id: e.id })) as any);
  });
  await flush();
}

const handleOf = (source: string) => api.edges.find((e: any) => e.source === source)?.targetHandle;
const dataOf = (id: string): any => api.nodes.find((n: any) => n.id === id)?.data;

afterEach(() => {
  jest.clearAllMocks();
  held?.destroy();
  held = null;
  mockLoaded.current = null;
});

async function fanIn(target = 'curio.builtin/python-computation@1', code = '', more: Record<string, unknown> = {}) {
  renderFlow();
  await flush();
  await addNodes([
    makeNode('a', 'curio.builtin/data-loading@1'),
    makeNode('b', 'curio.builtin/data-loading@1'),
    makeNode('c', 'curio.builtin/data-loading@1'),
    makeNode('t', target, code, more),
  ]);
}

/** The target fed by a, b and c, on circles 0, 1 and 2, each with an output. */
async function fedByThree(target: string, code: string, more: Record<string, unknown> = {}) {
  await fanIn(target, code, more);
  for (const source of ['a', 'b', 'c']) {
    await connect(source, 't');
    await output(source, `artifact-${source}`);
  }
}

/** The connections from *sources*, deleted on this canvas at once. */
const disconnect = (...sources: string[]) =>
  deleteEdges(api.edges.filter((e: any) => sources.includes(e.source)).map((e: any) => e.id));

describe('edges into a growing node', () => {
  test('each edge takes the next circle, even when dropped on a taken one', async () => {
    await fanIn();
    await connect('a', 't');
    await connect('b', 't', 'in');
    await connect('c', 't', 'in_1');
    expect([handleOf('a'), handleOf('b'), handleOf('c')]).toEqual(['in', 'in_1', 'in_2']);
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  test('past the maximum an edge is refused, naming it', async () => {
    await fanIn('acme.steps/two-inputs@1');
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    expect(api.edges).toHaveLength(2);
    expect(mockShowToast).toHaveBeenCalledWith('This node takes at most 2 inputs.', 'warning');
  });

  test('a node with one input still refuses a second edge', async () => {
    await fanIn('curio.builtin/data-summary@1');
    await connect('a', 't');
    await connect('b', 't');
    expect(api.edges).toHaveLength(1);
  });

  test('two edges never share an id, even after circles closed up', async () => {
    await fanIn();
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'a')!.id]);
    // b now sits on `in` and c on `in_1`, but c's edge keeps the id it was
    // made with, which ends in in_2. A second edge from c lands on the free
    // circle `in_2` and would build that same id.
    await connect('c', 't');
    expect(api.edges).toHaveLength(3);
    const ids = api.edges.map((e: any) => e.id);
    expect(new Set(ids).size).toBe(ids.length);
  });
});

describe('what a growing node reads', () => {
  test('one input is the value itself; several are a bundle in circle order', async () => {
    await fanIn();
    await connect('b', 't');
    await output('b', 'artifact-b');
    expect(dataOf('t').input).toMatchObject({ path: 'artifact-b' });

    await connect('a', 't');
    expect(dataOf('t').input).toBe(''); // a has produced nothing yet
    await output('a', 'artifact-a');
    expect(dataOf('t').input).toMatchObject({
      dataType: 'outputs',
      data: [{ path: 'artifact-b' }, { path: 'artifact-a' }],
    });
  });

  test('its input says how many circles it holds, however their values came, and a view hands its own on as one', async () => {
    // By that a map leaves each number to its circle (utils/autkInput `byTheirCircles`).
    await fedByThree(MAP, '');
    expect(circlesIn(dataOf('t').input)).toBe(3);

    // The results a dataflow opens with go down a tick later.
    await act(async () => {
      api.hydrateRestoredOutputs(['a', 'b', 'c'].map((nodeId) => ({ nodeId, output: { path: `saved-${nodeId}`, dataType: 'dataframe' } })) as any, api.edges);
      await new Promise((r) => setTimeout(r, 5));
    });
    expect(dataOf('t').input.data.map(({ path }: any) => path)).toEqual(['saved-a', 'saved-b', 'saved-c']);
    expect(circlesIn(dataOf('t').input)).toBe(3);

    await disconnect('a');
    expect(circlesIn(dataOf('t').input)).toBe(2);
    await disconnect('b');
    expect(circlesIn(dataOf('t').input)).toBe(1);

    // A view of two inputs, which it hands on as they came.
    await addNodes([makeNode('v', VIEW), makeNode('below', MAP)]);
    for (const source of ['a', 'b']) await connect(source, 'v');
    await connect('v', 'below');
    await act(async () => { api.applyNewOutput({ nodeId: 'v', output: dataOf('v').input } as any); });
    await flush();
    expect(dataOf('below').input.data.map(({ path }: any) => path)).toEqual(['artifact-a', 'artifact-b']);
    expect([circlesIn(dataOf('v').input), circlesIn(dataOf('below').input)]).toEqual([2, 1]);
  });
});

describe('deleting an edge closes the gap', () => {
  const CODE = 'x = [!! input_0 !!]\ny = [!! input_1.area !!]\nz = [!! input_2 !!]';

  test('later edges move up a circle, their values follow, and the chips are renumbered', async () => {
    bindToDoc();
    await fanIn('curio.builtin/python-computation@1', CODE);
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    await output('a', 'artifact-a');
    await output('b', 'artifact-b');
    await output('c', 'artifact-c');
    expect(docCode('t')).toBe(CODE);
    const codeChanges = watchDocCode('t');

    await deleteEdges([api.edges.find((e: any) => e.source === 'b')!.id]);

    expect(api.edges).toHaveLength(2);
    expect([handleOf('a'), handleOf('c')]).toEqual(['in', 'in_1']);
    expect(dataOf('t').input).toMatchObject({
      dataType: 'outputs',
      data: [{ path: 'artifact-a' }, { path: 'artifact-c' }],
    });
    const rewritten = 'x = [!! input_0 !!]\ny = [!! input_?.area !!]\nz = [!! input_1 !!]';
    expect(dataOf('t').code).toBe(rewritten);
    expect(dataOf('t').defaultCode).toBe(rewritten);
    // The other tabs get the moved edge and the new code from here, through
    // the dataflow's doc, the code in one change.
    const docEdges = docDataflow().edges;
    expect(docEdges.map((e: any) => [e.source, e.targetHandle]).sort()).toEqual([['a', 'in'], ['c', 'in_1']]);
    expect(codeChanges).toEqual([rewritten]);
  });

  test('deleting two edges at once keeps every chip on its input', async () => {
    await fanIn('curio.builtin/python-computation@1', CODE);
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    await deleteEdges(api.edges.filter((e: any) => e.source !== 'c').map((e: any) => e.id));
    expect(handleOf('c')).toBe('in');
    expect(dataOf('t').code).toBe('x = [!! input_? !!]\ny = [!! input_?.area !!]\nz = [!! input_0 !!]');
  });

  test("the same rewrite made again, once the code it replaced is back, is a new write for the node's editor", async () => {
    await fanIn('curio.builtin/python-computation@1', CODE);
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'b')!.id]);
    const { defaultCode, codeWrite } = dataOf('t');
    // Ctrl+Z, or typing, brings the code back in the editor, whose text the
    // node keeps as its `code` alone.
    dataOf('t').code = CODE;
    await connect('b', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'c')!.id]);
    expect(dataOf('t').defaultCode).toBe(defaultCode);
    expect(dataOf('t').codeWrite).toBeGreaterThan(codeWrite);
  });

  test('the last edge goes without rewriting code that names no later input', async () => {
    bindToDoc();
    await fanIn('curio.builtin/python-computation@1', 'x = [!! input_0 !!]');
    await connect('a', 't');
    await connect('b', 't');
    expect(docCode('t')).toBe('x = [!! input_0 !!]');
    const codeChanges = watchDocCode('t');
    await deleteEdges([api.edges.find((e: any) => e.source === 'b')!.id]);
    expect(dataOf('t').code).toBe('x = [!! input_0 !!]');
    // The other tabs get no change of the code.
    expect(codeChanges).toEqual([]);
    expect(docDataflow().edges.map((e: any) => e.source)).toEqual(['a']);
  });
});

describe('deleting an edge, with inputs read as input_k', () => {
  const scope = (slots: number[]) => ({ widgets: [], inputs: slots.map((slot) => ({ slot })) });

  test('later circles move up, and their chips and typed names follow', async () => {
    await fanIn(
      'curio.builtin/python-computation@1',
      'x = input_0\ny = [!! input_1.area !!] + input_1\nz = [!! input_2 !!]  # input_2',
    );
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'b')!.id]);
    expect([handleOf('a'), handleOf('c')]).toEqual(['in', 'in_1']);
    expect(dataOf('t').code).toBe('x = input_0\ny = [!! input_?.area !!] + [!! input_? !!]\nz = [!! input_1 !!]  # input_2');
  });

  test("a typed name inside an f-string's braces follows its circle, and the f-string's text stays", async () => {
    await fanIn('curio.builtin/python-computation@1', 'x = input_0\nmsg = f"input_2 has {len(input_2)} rows"');
    await connect('a', 't');
    await connect('b', 't');
    await connect('c', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'b')!.id]);
    expect(dataOf('t').code).toBe('x = input_0\nmsg = f"input_2 has {len(input_1)} rows"');
  });

  test("a node's only edge goes without rewriting the input it names, so the next edge is read by it", async () => {
    const code = 'gdf = input_0.copy()\nx = [!! input_0 !!]';
    await fanIn('curio.builtin/python-computation@1', code);
    await connect('a', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'a')!.id]);
    expect(dataOf('t').code).toBe(code);
    await connect('b', 't');
    expect(handleOf('b')).toBe('in');
    expect(dataOf('t').code).toBe(code);
    expect(resolveReferences(dataOf('t').code, scope([0]), 'python')).toEqual({
      code: 'gdf = input_0.copy()\nx = input_0',
      problems: [],
    });
  });

  test('the last of several edges goes without rewriting, so the next edge on its circle is read by it', async () => {
    const code = 'a = input_0\nb = [!! input_1 !!]';
    await fanIn('curio.builtin/python-computation@1', code);
    await connect('a', 't');
    await connect('b', 't');
    await deleteEdges([api.edges.find((e: any) => e.source === 'b')!.id]);
    expect(dataOf('t').code).toBe(code);
    await connect('c', 't');
    expect(handleOf('c')).toBe('in_1');
    expect(resolveReferences(dataOf('t').code, scope([0, 1]), 'python').code).toBe('a = input_0\nb = input_1');
  });
});

/** Boxes whose dataset the inputs *by* pick (`options.pickedBy`), one each. */
const boxesPickedBy = (...by: string[]) => by.map((pickedBy, k) => ({
  name: `data_${k}`,
  type: 'dataset',
  label: 'Data',
  default: '',
  options: { pickedBy, choices: { W042: 'data.test.w042-records', W065: 'data.test.w065-records' } },
}));
const picksOf = (id: string) => dataOf(id).widgets.map((w: any) => w.options.pickedBy);

describe('deleting an edge, with a dataset an input picks', () => {
  const PYTHON = 'curio.builtin/python-computation@1';
  const LOADS = 'base = input_2\nreturn curio_load_data([!! data_0 !!])';
  /** What a run of the node writes, each of *cameras* on the circle of its place. */
  const run = (cameras: string[]) => resolveReferences(dataOf('t').code, {
    widgets: dataOf('t').widgets,
    inputs: cameras.map((camera, slot) => ({ slot, dataType: 'dict', value: { camera } })),
  }, 'python');

  test('the box goes on reading the input it names, whose circle moved up', async () => {
    await fedByThree(PYTHON, LOADS, { widgets: boxesPickedBy('input_1.camera', 'input_2', 'input_0.camera') });
    // The camera on circle 1 picks: W065.
    expect(run(['W042', 'W065', 'W042']).code).toContain('curio_load_data("data.test.w065-records")');
    await disconnect('a');
    expect(picksOf('t')).toEqual(['input_0.camera', 'input_1', 'input_?.camera']);
    expect(dataOf('t').code).toBe('base = input_1\nreturn curio_load_data([!! data_0 !!])');
    expect(run(['W065', 'W042'])).toEqual({ code: 'base = input_1\nreturn curio_load_data("data.test.w065-records")', problems: [] });
  });

  test('a box whose own input went says so, and never reads the one that took its circle', async () => {
    await fedByThree(PYTHON, LOADS, { widgets: boxesPickedBy('input_1.camera') });
    await disconnect('b');
    expect(picksOf('t')).toEqual(['input_?.camera']);
    expect(run(['W042', 'W042']).problems.map((p) => p.message)).toEqual([
      '[!! data_0 !!]: Data is picked by input_?.camera, and the edge for this input was deleted. '
        + 'Write input_<k>.camera in its pickedBy, for a circle that has one.',
    ]);
  });

  test('a menu follows the input that lists its choices, here and on every other tab, and says when that one went', async () => {
    bindToDoc();
    const widgets = ['input_1.schemes', 'input_0'].map((choicesFrom, k) => ({
      name: `menu_${k}`, type: 'choice', label: `Menu ${k}`, default: '', value: 'WSM6', options: { choicesFrom },
    }));
    await fedByThree(PYTHON, 'return [!! menu_0 !!]', { widgets });
    const before = docDataflow();
    const menus = () => [dataOf('t'), docDataflow().nodes.find((n: any) => n.id === 't').metadata]
      .map((held) => held.widgets.map((w: any) => [w.value, w.options.choicesFrom]));
    await disconnect('a');
    expect(menus()).toEqual(Array(2).fill([['WSM6', 'input_0.schemes'], ['WSM6', 'input_?']]));
    const listed = [0, 1].map((slot) => ({ slot, dataType: 'dict', value: { schemes: ['WSM6'] } }));
    const written = (code: string) => resolveReferences(code, { widgets: dataOf('t').widgets, inputs: listed }, 'python');
    expect(written('return [!! menu_0 !!]')).toEqual({ code: 'return "WSM6"', problems: [] });
    expect(written('return [!! menu_1 !!]').problems.map((p) => p.message)).toEqual([
      'Menu 1 takes its choices from input_?, and the edge for this input was deleted. '
        + 'Edit the widget to take them from another input.',
    ]);
    // The version before put back.
    await theServerMakesIt(before);
    expect(menus()).toEqual(Array(2).fill([['WSM6', 'input_1.schemes'], ['WSM6', 'input_0']]));
  });

  test('several edges deleted at once move each pick to its own input', async () => {
    await fedByThree(PYTHON, LOADS, { widgets: boxesPickedBy('input_2.camera', 'input_1', 'input_0') });
    await disconnect('a', 'b');
    expect(picksOf('t')).toEqual(['input_0.camera', 'input_?', 'input_?']);
  });

  test('the last edge goes with no pick rewritten, so the next edge on its circle picks', async () => {
    const widgets = boxesPickedBy('input_1.camera', 'input_2.camera');
    await fedByThree(PYTHON, LOADS, { widgets });
    await disconnect('c');
    expect(dataOf('t').widgets).toBe(widgets);
    await connect('c', 't');
    expect(handleOf('c')).toBe('in_2');
    expect(picksOf('t')).toEqual(['input_1.camera', 'input_2.camera']);
  });

  test('every other tab gets the circles, the code and the picks in one change, and a version put back brings all of it back', async () => {
    bindToDoc();
    await fedByThree(PYTHON, LOADS, { widgets: boxesPickedBy('input_1.camera', 'input_2.camera') });
    const before = docDataflow();
    const was = { circles: { a: 'in', b: 'in_1', c: 'in_2' }, code: LOADS, picks: ['input_1.camera', 'input_2.camera'] };
    expect(docOf('t')).toEqual(was);
    const changes = watchDoc('t');

    await disconnect('b');
    expect(changes).toEqual([{
      circles: { a: 'in', c: 'in_1' },
      code: 'base = input_1\nreturn curio_load_data([!! data_0 !!])',
      picks: ['input_?.camera', 'input_1.camera'],
    }]);

    await theServerMakesIt(before);
    expect(docOf('t')).toEqual(was);
    expect(picksOf('t')).toEqual(was.picks);
    expect(dataOf('t').defaultCode).toBe(LOADS);
    expect([handleOf('a'), handleOf('b'), handleOf('c')]).toEqual(['in', 'in_1', 'in_2']);
    expect(dataOf('t').input.data.map((value: any) => value.path)).toEqual(['artifact-a', 'artifact-b', 'artifact-c']);
  });
});

describe('a connection the server takes out, for an agent or a program', () => {
  const CODE = 'near = input_1\nfar = input_2';
  const holds = () => dataOf('t').input.data.map((value: any) => value.path);

  test('leaves each other input on its circle, with what it holds, and puts one back where it was', async () => {
    bindToDoc();
    await fedByThree('curio.builtin/python-computation@1', CODE, { widgets: boxesPickedBy('input_1') });
    const before = docDataflow();
    await theServerMakesIt({ ...before, edges: before.edges.filter((e: any) => e.source !== 'a') });

    // The server moves no connection and rewrites no code: neither does the canvas.
    expect([handleOf('a'), handleOf('b'), handleOf('c')]).toEqual([undefined, 'in_1', 'in_2']);
    expect([dataOf('t').code, picksOf('t')]).toEqual([CODE, ['input_1']]);
    expect(dataOf('t').inputSlots[1]).toMatchObject({ path: 'artifact-b' });
    expect(holds()).toEqual(['artifact-b', 'artifact-c']);

    // An input that runs again reaches its own circle alone.
    await output('c', 'artifact-c-again');
    expect(dataOf('t').inputSlots[1]).toMatchObject({ path: 'artifact-b' });
    expect(holds()).toEqual(['artifact-b', 'artifact-c-again']);

    // Its Undo.
    await theServerMakesIt(before);
    expect(holds()).toEqual(['artifact-a', 'artifact-b', 'artifact-c-again']);
  });

  test("a deletion in another tab, which moved the circles up there, is taken as it is made", async () => {
    bindToDoc();
    await fedByThree('curio.builtin/python-computation@1', CODE, { widgets: boxesPickedBy('input_2') });
    const before = docDataflow();
    const changes = watchDoc('t');
    await theServerMakesIt({
      ...before,
      edges: before.edges.filter((e: any) => e.source !== 'b')
        .map((e: any) => (e.source === 'c' ? { ...e, targetHandle: 'in_1' } : e)),
      nodes: before.nodes.map((n: any) => (n.id !== 't' ? n : {
        ...n, content: 'near = [!! input_? !!]\nfar = input_1', metadata: { ...n.metadata, widgets: boxesPickedBy('input_1') },
      })),
    });
    expect(holds()).toEqual(['artifact-a', 'artifact-c']);
    expect([dataOf('t').defaultCode, picksOf('t')]).toEqual(['near = [!! input_? !!]\nfar = input_1', ['input_1']]);
    // This canvas renames nothing of its own.
    expect(changes).toHaveLength(1);
  });
});

describe('deleting an edge, with inputs a document types', () => {
  test.each(CHARTS)("a chart's follow their circles where it reads a dataset, and nowhere else (%s)", async (chart) => {
    await fedByThree(chart, `{
      "data": {"name": "input_2"}, "title": "input_2",
      "transform": [{"lookup": "id", "from": {"data": { "name" : "input_1" }, "key": "id", "fields": ["input_2"]}}],
      "layer": [
        {"data": {"name": "input_0"}, "mark": "bar"},
        {"data": {"name": [!! input_2 !!]}, "mark": "rule", "encoding": {"y": {"field": "input_2"}}},
        {"data": {"name": "input_2", "values": [{"data": {"name": "input_2"}}]}, "mark": "point"}
      ]
    }`);
    await disconnect('b');
    expect(dataOf('t').code).toBe(`{
      "data": {"name": "input_1"}, "title": "input_2",
      "transform": [{"lookup": "id", "from": {"data": { "name" : "[!! input_? !!]" }, "key": "id", "fields": ["input_2"]}}],
      "layer": [
        {"data": {"name": "input_0"}, "mark": "bar"},
        {"data": {"name": [!! input_1 !!]}, "mark": "rule", "encoding": {"y": {"field": "input_2"}}},
        {"data": {"name": "input_2", "values": [{"data": {"name": "input_2"}}]}, "mark": "point"}
      ]
    }`);
    expect(dataOf('t').defaultCode).toBe(dataOf('t').code);
    const { problems } = resolveReferences(dataOf('t').code, { widgets: [], inputs: [{ slot: 0 }, { slot: 1 }] }, 'json');
    expect(problems.map((p) => p.message)).toEqual([
      "[!! input_? !!]: the edge for this input was deleted. Drag one of this node's input chips here.",
    ]);
  });

  test("a map's follow theirs where it names a table, but for one it makes or a name it gives", async () => {
    await fedByThree(MAP, `{
      "data": [
        {"type": "join", "dataRef": "streets", "joinDataRef": "input_2"},
        {"type": "sql", "query": "SELECT input_2.id FROM input_2, my_input_2 WHERE x > 0", "outputTableName": "input_7"}
      ],
      "map": {"id": "input_2", "basemap": {"source": {"urlTemplate": "input_1", "attribution": "input_1"}},
        "layerRefs": [{"dataRef": "input_0", "title": "input_2", "getFnv": "input_2"}, {"dataRef": "input_2_1"},
          {"dataRef": [!! input_2 !!]}, {"dataRef": "input_7"}]},
      "compute": [{"dataRef": "input_2", "outputTableName": "input_2", "attributes": {"v": "input_2"}}],
      "plot": {"dataRef": "input_2", "mapRef": "input_1"},
      "links": [{"source": "input_1", "target": "input_2", "layer": "input_2"}]
    }`);
    await disconnect('a');
    expect(dataOf('t').code).toBe(`{
      "data": [
        {"type": "join", "dataRef": "streets", "joinDataRef": "input_1"},
        {"type": "sql", "query": "SELECT input_1.id FROM input_1, my_input_2 WHERE x > 0", "outputTableName": "input_7"}
      ],
      "map": {"id": "input_2", "basemap": {"source": {"urlTemplate": "input_0", "attribution": "input_1"}},
        "layerRefs": [{"dataRef": "[!! input_? !!]", "title": "input_2", "getFnv": "input_2"}, {"dataRef": "input_1_1"},
          {"dataRef": [!! input_1 !!]}, {"dataRef": "input_7"}]},
      "compute": [{"dataRef": "input_1", "outputTableName": "input_1", "attributes": {"v": "input_2"}}],
      "plot": {"dataRef": "input_1", "mapRef": "input_0"},
      "links": [{"source": "input_0", "target": "input_2", "layer": "input_2"}]
    }`);
  });

  test.each([
    [['a'], 'SELECT [!! input_1.height !!], input_1.id FROM [!! input_1 !!] JOIN input_0 ON [!! input_0:roads !!].id = [!! input_? !!].id'],
    [['a', 'b'], 'SELECT [!! input_0.height !!], input_0.id FROM [!! input_0 !!] JOIN [!! input_? !!] ON [!! input_?:roads !!].id = [!! input_? !!].id'],
  ])("a chip in a map's query follows its circle once, beside the names the query types (%s gone)", async (gone, left) => {
    const asking = (query: string) => `{"data": [{"type": "sql", "outputTableName": "busy", "query": "${query}"}]}`;
    await fedByThree(MAP, asking(
      'SELECT [!! input_2.height !!], input_2.id FROM [!! input_2 !!] JOIN input_1 ON [!! input_1:roads !!].id = [!! input_0 !!].id',
    ));
    await disconnect(...gone);
    expect(dataOf('t').code).toBe(asking(left));
  });

  test.each([
    ['a text and an alias',
      "SELECT 'input_1' AS source, v AS input_1 FROM input_1 UNION ALL SELECT 'input_2', input_2.v FROM input_2",
      "SELECT 'input_1' AS source, v AS input_1 FROM input_0 UNION ALL SELECT 'input_2', input_1.v FROM input_1"],
    ['a column',
      'SELECT input_1, t."input_2" FROM input_2 AS t, "input_1" WHERE input_2 > "input_1".v ORDER BY v, input_1',
      'SELECT input_1, t."input_2" FROM input_1 AS t, "input_0" WHERE input_2 > "input_0".v ORDER BY v, input_1'],
    ['the alias of another input',
      'SELECT input_1.v FROM input_2 AS input_1 JOIN (SELECT id FROM input_2 b) input_2 USING (input_1)',
      'SELECT input_1.v FROM input_1 AS input_1 JOIN (SELECT id FROM input_1 b) input_2 USING (input_1)'],
    ['a table its WITH makes',
      'WITH few AS (SELECT * FROM input_2), input_1 AS (SELECT * FROM input_1 WHERE input_1.v > 0) SELECT input_1.v FROM few, input_1',
      'WITH few AS (SELECT * FROM input_1), input_1 AS (SELECT * FROM input_0 WHERE input_0.v > 0) SELECT input_1.v FROM few, input_1'],
    ['a comment, and what a function or a comparison takes FROM',
      'SELECT EXTRACT(year FROM input_1), v -- FROM input_1\nFROM input_2 /* input_1 */ WHERE v IS DISTINCT FROM input_1',
      'SELECT EXTRACT(year FROM input_1), v -- FROM input_1\nFROM input_1 /* input_1 */ WHERE v IS DISTINCT FROM input_1'],
  ])("in a map's query, %s called as an input is keeps its name", async (_what, query, left) => {
    const asking = (asked: string) => JSON.stringify({ data: [{ type: 'sql', outputTableName: 'busy', query: asked }] });
    await fedByThree(MAP, asking(query));
    await disconnect('a');
    expect(dataOf('t').code).toBe(asking(left));
  });

  test("a query reads a table the map's document makes by its own name, and the one that makes it reads the input", async () => {
    const making = (read: string) => JSON.stringify({ data: [
      { type: 'sql', query: `SELECT * FROM ${read} WHERE ${read}.v > 0`, outputTableName: 'input_1' },
      { type: 'sql', query: 'SELECT input_1.v FROM input_1', outputTableName: 'few' },
    ] });
    await fedByThree(MAP, making('input_1'));
    await disconnect('a');
    expect(dataOf('t').code).toBe(making('input_0'));
  });

  test('beside a circle an agent left empty, a typed name follows its place among the inputs, as the document reads it', async () => {
    bindToDoc();
    await fedByThree(MAP, '{"map": {"layerRefs": [{"dataRef": "input_0"}, {"dataRef": "input_1"}, {"dataRef": "[!! input_2 !!]"}]}}');
    const before = docDataflow();
    await theServerMakesIt({ ...before, edges: before.edges.filter((e: any) => e.source !== 'a') });
    // b is input_0 to the document by now, and c input_1: the first two of its inputs.
    await disconnect('b');
    expect(handleOf('c')).toBe('in_1');
    expect(dataOf('t').code).toBe(
      '{"map": {"layerRefs": [{"dataRef": "[!! input_? !!]"}, {"dataRef": "input_0"}, {"dataRef": "[!! input_1 !!]"}]}}',
    );
    // c, the one input left, is what both name.
    expect(resolveReferences('"[!! input_1 !!]"', { widgets: [], inputs: [{ slot: 1 }] }, 'json').code).toBe('"input_0"');
  });

  test('the last edge goes with no typed name rewritten', async () => {
    const map = '{"map": {"layerRefs": [{"dataRef": "input_0"}, {"dataRef": "input_2"}]}}';
    await fedByThree(MAP, map);
    await disconnect('c');
    expect(dataOf('t').code).toBe(map);
  });
});

describe('deleting an edge into a Data Pool or a view, with nodes below that call its tables by number', () => {
  const documentOf = (...refs: string[]) => JSON.stringify({ map: { layerRefs: refs.map((dataRef) => ({ dataRef })) } });
  const chartOf = (name: string) => JSON.stringify({ data: { name }, mark: 'bar' });
  const editsOf = (...layers: string[]) => [
    'return curio_edit_features(input_0, [', ...layers.map((layer) => `    {"op": "remove", "layer": "${layer}", "ids": [7]},`), '], key="osm_id")', '',
  ].join('\n');
  const partOf = (value: string) => ({ widgets: [{ name: 'part', type: 'text', label: 'Part', default: '', value }] });
  const GONE = '[!! input_? !!]';

  /** *above*, each a pool or a view fed by the sources it lists, and *below*, each fed by one of them; each source has a table, once it *ran*. */
  async function flowOf(
    above: Record<string, [string, string[]]>, below: Record<string, [string, string, string, Record<string, unknown>?]>, ran = true,
  ) {
    const sources = Array.from(new Set(Object.values(above).flatMap(([, fed]) => fed))).filter((id) => !(id in above));
    renderFlow();
    await flush();
    await addNodes([
      ...sources.map((id) => makeNode(id, 'curio.builtin/data-loading@1')),
      ...Object.entries(above).map(([id, [type]]) => makeNode(id, type)),
      ...Object.entries(below).map(([id, [type, , code, more]]) => makeNode(id, type, code, more)),
    ]);
    for (const [id, [, fed]] of Object.entries(above)) for (const source of fed) await connect(source, id);
    for (const [id, [, from]] of Object.entries(below)) await connect(from, id);
    if (ran) for (const source of sources) await output(source, `artifact-${source}`);
  }
  const between = (source: string, target: string) => api.edges.find((e: any) => e.source === source && e.target === target)!.id;

  test('each text follows its table, and one whose table went says so', async () => {
    await flowOf({ p: [POOL, ['a', 'b', 'c']] }, {
      map: [MAP, 'p', documentOf('input_0', 'input_1', 'input_2')],
      chart: [CHARTS[0], 'p', chartOf('input_2')],
      edits: [MAP_EDITOR, 'p', editsOf('input_0', 'input_2')],
      part: [DATA_EXPORT, 'p', 'return curio_export(input_0)', partOf('Table · part 3')],
      code: ['curio.builtin/python-computation@1', 'p', 'return input_0[2]'],
    });
    await deleteEdges([between('a', 'p')]);

    expect(dataOf('map').code).toBe(documentOf(GONE, 'input_0', 'input_1'));
    expect(dataOf('map').defaultCode).toBe(dataOf('map').code);
    expect(dataOf('chart').code).toBe(chartOf('input_1'));
    expect(dataOf('edits').code).toBe(editsOf('input_?', 'input_1'));
    expect(dataOf('part').widgets).toEqual(partOf('Table · part 2').widgets);
    // Code reads the pool's list by its places: what it means is not in it.
    expect(dataOf('code').code).toBe('return input_0[2]');
    const { problems } = resolveReferences(dataOf('map').code, { widgets: [], inputs: [{ slot: 0 }] }, 'json');
    expect(problems.map((p) => p.message)).toEqual([
      "[!! input_? !!]: the edge for this input was deleted. Drag one of this node's input chips here.",
    ]);
  });

  test.each<[string, string, Array<string | null>]>([
    ['last', 'c', ['input_0', 'input_1', 'input_2']],
    ['middle', 'b', ['input_0', null, null]],
    ['first', 'a', [null, null, null]],
  ])('of three inputs that never ran the %s goes, and a name stops only where its table may have moved', async (_which, goes, left) => {
    const names = ['input_0', 'input_1', 'input_2'];
    await flowOf({ p: [POOL, ['a', 'b', 'c']] }, {
      map: [MAP, 'p', documentOf(...names)],
      edits: [MAP_EDITOR, 'p', editsOf(...names)],
      part: [DATA_EXPORT, 'p', 'return curio_export(input_0)', partOf('Table · part 1')],
    }, false);
    await deleteEdges([between(goes, 'p')]);

    expect(dataOf('map').code).toBe(documentOf(...left.map((name) => name ?? GONE)));
    expect(dataOf('edits').code).toBe(editsOf(...left.map((name) => name ?? 'input_?')));
    expect(dataOf('part').widgets).toEqual(partOf(left[0] === null ? 'input_?' : 'Table · part 1').widgets);
  });

  test('through a view and a second pool, and below two pools that each lose one at once', async () => {
    await flowOf({ p: [POOL, ['a', 'b']], q: [POOL, ['c', 'd']], v: [VIEW, ['p', 'q']], r: [POOL, ['p', 'e']] }, {
      map: [MAP, 'v', documentOf('input_0', 'input_0_1', 'input_1', 'input_1_1')],
      second: [MAP, 'r', documentOf('input_1', 'input_2')],
    });
    await deleteEdges([between('a', 'p'), between('c', 'q')]);

    expect(dataOf('map').code).toBe(documentOf(GONE, 'input_0', GONE, 'input_1'));
    expect(dataOf('second').code).toBe(documentOf('input_0', 'input_1'));
  });

  test('every other tab gets the names in the change that takes the connection out, and a version put back brings them back', async () => {
    bindToDoc();
    await flowOf({ p: [POOL, ['a', 'b']] }, { map: [MAP, 'p', documentOf('input_0', 'input_1')] });
    const before = docDataflow();
    const changes = watchDocCode('map');
    await deleteEdges([between('a', 'p')]);

    expect(changes).toEqual([documentOf(GONE, 'input_0')]);
    expect(docDataflow().edges.map((e: any) => [e.source, e.targetHandle])).toEqual([['b', 'in'], ['p', 'in']]);

    await theServerMakesIt(before);
    expect(dataOf('map').defaultCode).toBe(documentOf('input_0', 'input_1'));
    expect(docCode('map')).toBe(documentOf('input_0', 'input_1'));
  });

  test('a pool left with no input leaves the names below it to its next one', async () => {
    await flowOf({ p: [POOL, ['a']], q: [POOL, ['p', 'b']] }, { map: [MAP, 'p', documentOf('input_0')], second: [MAP, 'q', documentOf('input_1')] });
    await deleteEdges([between('a', 'p')]);

    expect(dataOf('map').code).toBe(documentOf('input_0'));
    expect(dataOf('second').code).toBe(documentOf('input_1'));

    // Once that pool goes too, nobody knows how many tables the numbers after it count.
    await deleteEdges([between('p', 'q')]);
    expect(dataOf('second').code).toBe(documentOf(GONE));
  });

  test('a pool that goes at once with its inputs takes their tables from the numbers below', async () => {
    await flowOf({ p: [POOL, ['a', 'b']], q: [POOL, ['p', 'c']] }, { map: [MAP, 'q', documentOf('input_0', 'input_1', 'input_2')] });
    await deleteEdges([between('a', 'p'), between('p', 'q'), between('b', 'p')]);

    expect(dataOf('map').code).toBe(documentOf(GONE, GONE, 'input_0'));
  });

  test('one drawn between two others leaves the last its name only where the first says how many tables it has', async () => {
    bindToDoc();
    await flowOf({ p: [POOL, ['a', 'b', 'c']], q: [POOL, ['d', 'b', 'c']] }, {
      map: [MAP, 'p', documentOf('input_0', 'input_2')], second: [MAP, 'q', documentOf('input_0', 'input_2')],
    }, false);
    for (const source of ['a', 'b', 'c']) await output(source, `artifact-${source}`);
    const before = docDataflow();
    await theServerMakesIt({
      ...before, edges: before.edges.filter((e: any) => e.source !== 'b'),
      nodes: before.nodes.map((n: any) => (n.id === 'map' || n.id === 'second' ? { ...n, content: documentOf('input_0', 'input_1') } : n)),
    });
    await connect('b', 'p', 'in_1');
    await connect('b', 'q', 'in_1');

    expect(dataOf('map').code).toBe(documentOf('input_0', 'input_2'));
    // d never ran: input_1 may be its second table.
    expect(dataOf('second').code).toBe(documentOf('input_0', GONE));
  });

  test.each([
    ['moves the names after it back', 'a', 'input_2'],
    ['from a node that never ran leaves none of them to a number nobody knows', 'n', GONE],
  ])('a connection drawn on a circle an agent left empty %s', async (_what, source, name) => {
    bindToDoc();
    await flowOf({ p: [POOL, ['a', 'b', 'c']] }, { map: [MAP, 'p', documentOf('input_0', 'input_2')] });
    await addNodes([makeNode('n', 'curio.builtin/data-loading@1')]);
    const before = docDataflow();
    // As the server writes an agent's removal: no circle moves, and the names follow.
    await theServerMakesIt({
      ...before, edges: before.edges.filter((e: any) => e.source !== 'a'),
      nodes: before.nodes.map((n: any) => (n.id === 'map' ? { ...n, content: documentOf(GONE, 'input_1') } : n)),
    });
    expect(dataOf('map').defaultCode).toBe(documentOf(GONE, 'input_1'));
    await connect(source, 'p', 'in');

    expect(Object.fromEntries(api.edges.filter((e: any) => e.target === 'p').map((e: any) => [e.source, e.targetHandle]))).toEqual({ [source]: 'in', b: 'in_1', c: 'in_2' });
    expect(dataOf('map').code).toBe(documentOf(GONE, name));
  });
});

describe("deleting an edge into a Map Editor, whose edits name layers after its inputs", () => {
  /** The node's code: the *inputs* its call hands the step, the layer of each
   *  edit after the first, which is on the call's own, and what the call names. */
  const written = (inputs: string, second: string, third: string, named: string) => [
    '# my what-if',
    `return curio_edit_features(${inputs}, [`,
    '    {"op": "remove", "ids": [7]},',
    `    {"op": "remove", "layer": "${second}", "ids": [8]},`,
    `    {"op": "set", "layer": "${third}", "ids": [9], "column": "height", "value": 12},`,
    `], key="osm_id", ${named})`,
    '',
  ].join('\n');
  const THREE = written(
    '[input_0, input_1, input_2]', 'input_1', 'input_2',
    'layer="input_0", keys={"input_1": "osm_id", "input_2": "building_id"}, by_input=True',
  );

  test('each edit stays on its own input, and those of the one that went name none', async () => {
    await fedByThree(MAP_EDITOR, THREE);
    await disconnect('b');
    expect(dataOf('t').code).toBe(written(
      '[input_0, input_1]', 'input_?', 'input_1',
      'layer="input_0", keys={"input_?": "osm_id", "input_1": "building_id"}, by_input=True',
    ));
  });

  test('two that go at once leave the edits of the one input left', async () => {
    await fedByThree(MAP_EDITOR, THREE);
    await disconnect('a', 'b');
    expect(dataOf('t').code).toBe(written(
      'input_0', 'input_?', 'input_0', 'layer="input_?", keys={"input_?": "osm_id", "input_0": "building_id"}',
    ));
  });

  test('a layer that names itself keeps its name, and the call stops where its edits could land on the one table left', async () => {
    const named = THREE.replace('layer="input_0"', 'layer="table_osm_buildings"');
    await fedByThree(MAP_EDITOR, named);
    await disconnect('b');
    expect(dataOf('t').code).toBe(written(
      '[input_0, input_1]', 'input_?', 'input_1',
      'layer="table_osm_buildings", keys={"input_?": "osm_id", "input_1": "building_id"}, by_input=True',
    ));
    // The code does not say which of the two brings the layer.
    await disconnect('a');
    expect(dataOf('t').code).toBe(written(
      '[[!! input_? !!], input_0]', 'input_?', 'input_1',
      'layer="table_osm_buildings", keys={"input_?": "osm_id", "input_1": "building_id"}, by_input=True',
    ));
  });

  test.each(['outputs', 'list', 'dict', ''])('the one input left can hold several layers (%s): the call stops, each layer under the name it had', async (dataType) => {
    const ofTwo = (inputs: string, first: string, second: string, own: string) => written(
      inputs, first, second, `layer="${own}", keys={"${first}": "osm_id", "${second}": "building_id"}, by_input=True`,
    );
    await fedByThree(MAP_EDITOR, ofTwo('[input_0, input_1, input_2]', 'input_2', 'input_2_1', 'input_0'));
    await output('c', 'artifact-c', dataType);
    // Two are left: the map still calls their layers after their circles.
    await disconnect('a');
    expect(dataOf('t').code).toBe(ofTwo('[input_0, input_1]', 'input_1', 'input_1_1', 'input_?'));
    // One is: the map calls its layers by their places in it, which the code does not say.
    await disconnect('b');
    expect(dataOf('t').code).toBe(ofTwo('[[!! input_? !!], input_0]', 'input_1', 'input_1_1', 'input_?'));
  });

  test('the last one goes with no edit rewritten', async () => {
    await fedByThree(MAP_EDITOR, THREE);
    await disconnect('c');
    expect(dataOf('t').code).toBe(THREE);
  });
});
