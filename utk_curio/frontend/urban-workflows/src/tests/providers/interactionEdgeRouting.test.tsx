/**
 * Where a selection made in a view goes, through the REAL FlowProvider
 * routing (providers/flow/useInteractions.ts).
 *
 * Every view's selection is recorded, whatever its edges, and
 * applyNewInteractions, the one writer of a node's `data.interactions`, sends
 * it along each edge whose both handles are `in/out`: to a Data Pool, or to
 * the view at the other end, one hop. A chart or a Simple View linked to
 * another view gets its own back too. Two other paths reach views with no
 * interaction edge, by design: a Data Pool echoes the rows a selection flags
 * to every node it feeds on data edges, and a selection tag reads any view.
 *
 * A selection follows its edges as they change: removing an interaction edge,
 * or the node at one end, takes back what it delivered, a Data Pool's echo
 * included, and a new edge delivers the selection already made. An edge
 * between two Simple Views is drawn as any other, and a data edge from a pool
 * back into a chart linked to it is no cycle, drawn or loaded: an interaction
 * edge carries selections, never data.
 *
 * Harness as in growingInputPropagation.test.tsx. <ReactFlow> is wired as
 * MainCanvas wires it, so a delete takes the Delete key's path
 * (deleteElements). The templates are registered with the ports the shipped
 * manifest declares, so onConnect checks an edge as it does on the canvas.
 */
import fs from 'fs';
import path from 'path';
import React, { useCallback } from 'react';
import { render, act, waitFor } from '@testing-library/react';
import { Position, ReactFlow, ReactFlowProvider, useReactFlow } from 'reactflow';
import type { Connection, Node, NodeChange, NodeTypes, ReactFlowInstance } from 'reactflow';
import { faCircle } from '@fortawesome/free-solid-svg-icons';

// jsdom polyfills ReactFlow needs.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

// Mocks: replace the heavy and IO collaborators, keep reactflow REAL.
jest.mock('../../hook/useWorkflowOperations', () => ({
  useWorkflowOperations: () => ({
    markNodeExecuted: jest.fn(),
    markNodeStale: jest.fn(),
    markDirty: jest.fn(),
    recordOutputs: jest.fn().mockResolvedValue(undefined),
    beginPendingInstall: jest.fn(),
    endPendingInstall: jest.fn(),
    applyRemoveChanges: jest.fn(),
    allMinimized: false,
    setAllMinimized: jest.fn(),
    expandStatus: {},
    setExpandStatus: jest.fn(),
    updateDataNode: jest.fn(),
    updateDefaultCode: jest.fn(),
    workflowGoal: '',
    acceptSuggestion: jest.fn(),
  }),
}));

// onConnect says why it refuses an edge in a toast: each test checks for none.
const mockShowToast = jest.fn();
jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));

jest.mock('../../providers/CollaborationProvider', () => ({
  useCollab: () => ({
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

import FlowProvider, { useFlowContext } from '../../providers/FlowProvider';
import type { IPropagation } from '../../providers/flow/flowTypes';
import { CURIO_UNIVERSAL_NODE_TYPE, NodeType, VisInteractionType } from '../../constants';
import { registerNode } from '../../registry/nodeRegistry';
import { registerSavedNode } from '../_support/savedNode';
import type {
  NodeBehaviorData,
  NodeBehaviorResult,
  NodeDescriptor,
  UseNodeStateReturn,
} from '../../registry/types';
import { useDataPoolBehavior } from '../../adapters/node/dataPoolBehavior';
import { editSelection } from '../../utils/editFeatures/mapEditSelection';
import { selectionViewsOf } from '../../hook/useSelectionViews';
import { isSelectionEcho, selectionEchoSource, type SelectionEchoOptions } from '../../utils/selectionEcho';
import { isActiveSelect, objectRows, type SelectDetail } from '../../utils/selectionMatch';
import { PLAYER_SELECT, latestSelect, playedRange, playerSelect } from '../../utils/playerSelection';
import {
  latestViewSelection,
  provideViewRows,
  resetViewSelections,
} from '../../utils/references/viewSelections';

const LOADER = 'curio.builtin/data-loading@1';
const POOL = 'curio.builtin/data-pool@1';
const VEGA = 'curio.builtin/vis-vega@1';
const SIMPLE = 'curio.builtin/vis-simple@1';
const AUTARK = 'curio.builtin/autk-grammar@1';
const PYTHON = 'curio.builtin/python-computation@1';
/** A Data Pool saved as a package's node. */
const SAVED_POOL = 'ai.test.saved/pool@1';
const POOLS = [['a Data Pool', POOL], ["one saved as a package's node", SAVED_POOL]];

/** The built-in templates as packages/curio.builtin@1/manifest.json declares them. */
const SHIPPED_TEMPLATES: any[] = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, '../../../../../../packages/curio.builtin@1/manifest.json'),
    'utf8',
  ),
).templates;

/** A built-in template with its shipped ports: onConnect checks an edge by
 * them, and a `[1,n]` input grows a circle per edge, as on the canvas. */
function shippedDescriptor(templateId: string): NodeDescriptor {
  const template = SHIPPED_TEMPLATES.find((t) => t.id === templateId);
  return {
    id: `curio.builtin/${templateId}@1`,
    category: template.category,
    label: template.label,
    icon: faCircle,
    inputPorts: template.inputPorts,
    outputPorts: template.outputPorts,
    editor: template.editor,
    behavior: template.behavior,
    inPalette: true,
    description: '',
    hasCode: template.hasCode,
    hasWidgets: template.hasWidgets,
    hasGrammar: template.hasGrammar,
    adapter: {
      handles: [
        { id: 'in', type: 'target', position: Position.Left },
        { id: 'out', type: 'source', position: Position.Right },
      ],
      editor: null,
      container: {},
      useNodeBehavior: () => ({}),
    },
  };
}

beforeAll(() => {
  for (const templateId of ['data-loading', 'data-pool', 'vis-vega', 'vis-simple', 'autk-grammar']) {
    registerNode(shippedDescriptor(templateId));
  }
  registerSavedNode('pool', shippedDescriptor('data-pool'));
});

type FlowApi = ReturnType<typeof useFlowContext>;
let api: FlowApi;
let canvas: ReactFlowInstance;

/** What each Data Pool's behavior returned last, by node id. */
const poolBehaviors: Record<string, NodeBehaviorResult> = {};

/** A Data Pool's real behavior, run on its node's data as UniversalNode runs
 * it (components/UniversalNode.tsx:130). It reads no node state. */
const PoolBehavior: React.FC<{ data: NodeBehaviorData }> = ({ data }) => {
  poolBehaviors[data.nodeId] = useDataPoolBehavior(data, {} as UseNodeStateReturn);
  return null;
};

/** The nodes as React Flow renders them on the canvas, out of its own store: a
 * change of the edges reaches a node before the change of its data the flow
 * makes for it. A Data Pool alone runs its behavior. */
const nodeTypes: NodeTypes = {
  [CURIO_UNIVERSAL_NODE_TYPE]: ({ data }) => (
    POOLS.some(([, type]) => type === data.nodeType) ? <PoolBehavior data={data} /> : null
  ),
};

/** The canvas, wired as MainCanvas wires it (MainCanvas.tsx:584-606,
 * 620-623, 719-724): a node change goes to onNodesDelete and then to
 * onNodesChange, and the edges a delete takes go to onEdgesDelete. */
const Bridge: React.FC = () => {
  const ctx = useFlowContext();
  api = ctx;
  canvas = useReactFlow();
  const { onNodesDelete, onNodesChange } = ctx;
  const handleNodesChange = useCallback((changes: NodeChange[]) => {
    onNodesDelete(changes);
    onNodesChange(changes);
  }, [onNodesDelete, onNodesChange]);
  return (
    <div style={{ width: 800, height: 600 }}>
      <ReactFlow
        nodes={ctx.nodes}
        edges={ctx.edges}
        nodeTypes={nodeTypes}
        onNodesChange={handleNodesChange}
        onEdgesChange={ctx.onEdgesChange}
        onEdgesDelete={ctx.onEdgesDelete}
      />
    </div>
  );
};

async function flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

async function renderFlow() {
  render(
    <ReactFlowProvider>
      <FlowProvider>
        <Bridge />
      </FlowProvider>
    </ReactFlowProvider>,
  );
  await flush();
}

const dataOf = (id: string): any => api.nodes.find((n) => n.id === id)?.data;

/** A node as a palette drop builds one (hook/useCode.ts:496-498): the
 * universal React Flow type, the versioned template id, and the provider's
 * callbacks. */
function makeNode(id: string, nodeType: string, data: Record<string, unknown> = {}): Node {
  return {
    id,
    type: CURIO_UNIVERSAL_NODE_TYPE,
    position: { x: 0, y: 0 },
    data: {
      nodeId: id,
      nodeType,
      input: '',
      inputTypes: [],
      outputCallback: (nodeId: string, output: unknown, options?: SelectionEchoOptions) =>
        api.applyNewOutput({ nodeId, output, ...options }),
      interactionsCallback: (details: unknown, nodeId: string) => api.interactionsCallback(details, nodeId),
      propagationCallback: (propagation: IPropagation) => api.applyNewPropagation(propagation),
      ...data,
    },
  };
}

async function addNodes(...nodes: Node[]) {
  await act(async () => {
    nodes.forEach((n) => api.addNode(n, undefined, false));
  });
  await flush();
}

/** Draw an edge as on the canvas, where MainCanvas hands the connection to
 * onConnect (MainCanvas.tsx:610-613). A data edge goes from `out` to `in`; an
 * interaction edge joins the two `in/out` handles. */
async function draw(source: string, target: string, kind: 'data' | 'interaction') {
  const handles = kind === 'data'
    ? { sourceHandle: 'out', targetHandle: 'in' }
    : { sourceHandle: 'in/out', targetHandle: 'in/out' };
  await act(async () => {
    api.onConnect({ source, target, ...handles } as Connection);
  });
  await flush();
}

/** The edges on the canvas, as [source, target, kind]. */
const drawn = () =>
  api.edges.map((e) => [
    e.source,
    e.target,
    e.sourceHandle === 'in/out' && e.targetHandle === 'in/out' ? 'interaction' : 'data',
  ]);

/** The canvas holds exactly *edges*, and onConnect refused none. */
function expectDrawn(edges: string[][]) {
  expect(drawn()).toEqual(edges);
  expect(mockShowToast).not.toHaveBeenCalled();
}

/** A view reports a selection as a chart does (hook/useVega.ts:419), through
 * the callback its node data carries. */
async function select(viewId: string, details: Record<string, unknown>) {
  await act(async () => {
    dataOf(viewId).interactionsCallback(details, viewId);
  });
  await flush();
}

/** A Vega-Lite chart's click on *rows* (hook/useVega.ts:763-770). */
const pick = (rows: number[]) => ({
  pick: { type: VisInteractionType.POINT, data: rows, priority: 1, source: NodeType.VIS_VEGA },
});

/** What a chart tells as it is drawn: its select holds nothing yet. */
const EMPTY = { pick: { type: VisInteractionType.UNDETERMINED, data: [], source: NodeType.VIS_VEGA } };
/** A pick on *rows* as a chart's draw tells it, back from its tags. */
const putBack = (rows: number[]) => ({ pick: { ...pick(rows).pick, drawnAgain: true } });

/** An Autark view's pick on *rows* of its table (adapters/node/autkGrammarBehavior, utils/autkSelects). */
const autkPick = (rows: number[], priority: number) => ({
  type: VisInteractionType.POINT, data: rows, priority, source: NodeType.AUTK_GRAMMAR, layerRef: 'input_0',
});

/** A Simple View's click on a card (adapters/node/simpleVisBehavior.tsx, `clickRow`). */
const cardClick = (row: number) => ({
  images_click: { type: VisInteractionType.POINT, data: [row], priority: 1, source: NodeType.VIS_SIMPLE },
});

/** The rows the selections *nodeId* holds from the view *viewId* pick: what
 * *nodeId* shows of that view's selection. None when it holds no selection
 * from that view, or only an empty one. */
function picksFrom(nodeId: string, viewId: string): number[] {
  const held: any[] = dataOf(nodeId)?.interactions ?? [];
  return held
    .filter((entry) => entry?.nodeId === viewId)
    .flatMap((entry) => Object.values(entry.details ?? {}) as SelectDetail[])
    .filter((detail) => isActiveSelect(detail))
    .flatMap((detail) => detail.data as number[]);
}

/** Every selection *nodeId* holds, from any view. */
const heldBy = (nodeId: string): unknown[] => dataOf(nodeId)?.interactions ?? [];

/** Three rows, as a node hands a dataframe on inline. */
const frame = () => ({
  dataType: 'dataframe',
  data: { osm_id: [101, 102, 103], height: [10, 30, 50] },
});

/** The `interacted` flag of each row of a node's input, as a Data Pool sets them. */
const flags = (nodeId: string) => Object.values(dataOf(nodeId)?.input?.data?.interacted ?? {});

/** An edge as a saved dataflow holds it. */
const saved = (id: string, source: string, target: string, kind: 'data' | 'interaction') =>
  kind === 'data'
    ? { id, source, target, sourceHandle: 'out', targetHandle: 'in' }
    : { id, source, target, sourceHandle: 'in/out', targetHandle: 'in/out', type: 'Interaction' };

/** Open a dataflow's edges as loadParsedTrill does (hook/useWorkflowOperations.ts:524-545):
 * each saved edge goes through onConnect, handed the edges replayed before it
 * and skipValidation, and then the selections the flow held are reset. */
async function load(edges: ReturnType<typeof saved>[]) {
  await act(async () => {
    const soFar: unknown[] = [];
    for (const edge of edges) {
      api.onConnect(edge as unknown as Connection, api.nodes, soFar, 'flow', false, true, true);
      soFar.push(edge);
    }
    api.setInteractions(() => []);
  });
  await flush();
}

/** Rows arrive at *loader*, and the Data Pool *pool* hands them on unflagged
 * before anyone selects: it takes a selection in only once it holds its rows
 * (dataPoolBehavior.tsx:153). */
async function rowsReachThePool(loader: string, pool: string, fedByPool: string) {
  await act(async () => {
    api.applyNewOutput({ nodeId: loader, output: frame() });
  });
  await waitFor(() => expect(poolBehaviors[pool]?.outputOverride?.content).toBeTruthy());
  await waitFor(() => expect(flags(fedByPool)).toEqual(['0', '0', '0']));
}

afterEach(() => {
  resetViewSelections();
  for (const id of Object.keys(poolBehaviors)) delete poolBehaviors[id];
  jest.clearAllMocks();
});

describe('a selection goes along interaction edges, one hop', () => {
  test('a selection in view A reaches view B, linked to A by an interaction edge', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
  });

  test('a view with no interaction edge to A gets nothing', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(heldBy('C')).toEqual([]);
  });

  test('a view fed by A on a data edge alone gets nothing', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('D', VEGA));
    await draw('A', 'D', 'data');
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'D', 'data'], ['A', 'B', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(heldBy('D')).toEqual([]);
    // Nor rows: a chart hands its input on when it draws (hook/useVega.ts:847), not when it selects.
    expect(dataOf('D').input).toBe('');
  });

  test("with A linked to B and B linked to C, A's selection reaches B but not C", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'C', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(heldBy('C')).toEqual([]);
  });
});

// Issue #1329, case 4. A selection goes one hop, so three or more views share
// one selection, with no Data Pool, when every two of them are linked
// (docs/USAGE.md, "Linking charts").
describe('views linked two by two share one selection', () => {
  /** An interaction edge between every two of *ids*, drawn as on the canvas. */
  async function linkEveryTwo(...ids: string[]) {
    const pairs = ids.flatMap((from, i) => ids.slice(i + 1).map((to) => [from, to]));
    for (const [from, to] of pairs) await draw(from, to, 'interaction');
    expectDrawn(pairs.map(([from, to]) => [from, to, 'interaction']));
    return pairs.length;
  }

  /** *details* selected in *view*: all the others of *ids* then hold that selection and no other. */
  async function selectAndSeeInTheOthers(ids: string[], view: string, details: Record<string, unknown>) {
    await select(view, details);
    const others = ids.filter((id) => id !== view);
    expect(Object.fromEntries(others.map((id) => [id, heldBy(id)]))).toEqual(
      Object.fromEntries(others.map((id) => [id, [{ nodeId: view, details, priority: 1 }]])),
    );
  }

  test('a chart, an Autark map and a Simple View: a selection made in any of them takes the place of the last in the other two', async () => {
    const ids = ['A', 'M', 'S'];
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK), makeNode('S', SIMPLE));
    expect(await linkEveryTwo(...ids)).toBe(3);

    await selectAndSeeInTheOthers(ids, 'A', pick([1]));
    // A node of one view sends its pick under `autk_selection` (utils/autkSelects).
    await selectAndSeeInTheOthers(ids, 'M', { autk_selection: autkPick([2], 1) });
    await selectAndSeeInTheOthers(ids, 'S', cardClick(0));
    await selectAndSeeInTheOthers(ids, 'A', pick([2]));
  });

  test('four charts take six edges, and a selection made in any of them reaches the other three', async () => {
    const ids = ['A', 'B', 'C', 'D'];
    await renderFlow();
    await addNodes(...ids.map((id) => makeNode(id, VEGA)));
    expect(await linkEveryTwo(...ids)).toBe(6);

    for (const [row, id] of [...ids, 'B'].entries()) await selectAndSeeInTheOthers(ids, id, pick([row]));
  });

  test('a selection cleared leaves the others with none: the one another view made before it does not come back', async () => {
    const ids = ['A', 'B', 'C'];
    await renderFlow();
    await addNodes(...ids.map((id) => makeNode(id, VEGA)));
    await linkEveryTwo(...ids);
    await selectAndSeeInTheOthers(ids, 'B', pick([2]));
    await selectAndSeeInTheOthers(ids, 'A', pick([1]));

    await selectAndSeeInTheOthers(ids, 'A', pick([]));

    for (const id of ['B', 'C']) {
      expect(picksFrom(id, 'A')).toEqual([]);
      expect(picksFrom(id, 'B')).toEqual([]);
    }
  });
});

/**
 * A Vega-Lite chart and a Simple View light rows only by the selections they
 * receive, so one linked straight to another view gets its own back, as if one
 * more view told it (providers/flow/interactionRoutes `ownRoutes`): the views
 * at both ends show the newest selection, whichever it was made in.
 */
describe('a view linked straight to another holds the newest selection, its own included', () => {
  const PACKAGE_CHART = 'ai.example.charts/bars@1';
  /** A package's chart, whose template names Vega-Lite's grammar (registry/vegaLiteNodes). */
  const registerChart = (id: string) => registerNode({ ...shippedDescriptor('vis-vega'), id, grammarId: 'vega-lite' });
  beforeAll(() => registerChart(PACKAGE_CHART));

  /** All a node holds once a selection of *view* is its newest. */
  const from = (view: string, details: Record<string, unknown>) => [{ nodeId: view, details, priority: 1 }];
  /** What each of *ids* holds. */
  const held = (...ids: string[]) => Object.fromEntries(ids.map((id) => [id, heldBy(id)]));

  /** A and B, of these types, linked. */
  async function linked(a = VEGA, b = VEGA) {
    await renderFlow();
    await addNodes(makeNode('A', a), makeNode('B', b));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);
  }

  async function removeEdge(id: string) {
    await act(async () => {
      canvas.deleteElements({ edges: [{ id }] });
    });
    await flush();
    expect(api.edges.map((edge) => edge.id)).not.toContain(id);
  }

  test.each([
    ['two charts', VEGA, VEGA],
    ["a package's chart and a chart", PACKAGE_CHART, VEGA],
    ['a Simple View and a chart', SIMPLE, VEGA],
    ['two Simple Views', SIMPLE, SIMPLE],
  ])('%s: both hold the selection made last, whichever it was made in', async (_, a, b) => {
    const types: Record<string, string> = { A: a, B: b };
    await linked(a, b);

    for (const [id, row] of [['A', 1], ['B', 2], ['A', 0]] as const) {
      const details = types[id] === SIMPLE ? cardClick(row) : pick([row]);
      await select(id, details);
      expect(held('A', 'B')).toEqual({ A: from(id, details), B: from(id, details) });
    }
  });

  test('guard: an Autark map holds none of its own, which it lights as it is made', async () => {
    const details = { autk_selection: autkPick([2], 1) };
    await linked(VEGA, AUTARK);

    await select('B', details);

    expect(held('A', 'B')).toEqual({ A: from('B', details), B: [] });
  });

  const DIRECT = saved('direct', 'A', 'B', 'interaction');
  const FED = [saved('feed', 'rows', 'pool', 'data'), saved('out', 'pool', 'A', 'data')];

  // The rows of a chart that a linked Data Pool feeds come marked by the pool, its own picks among them.
  test.each([
    ['with no interaction edge', [], false],
    ['linked to a Data Pool alone', [saved('link', 'A', 'pool', 'interaction')], false],
    ['linked to the Data Pool that feeds it and to another chart', [...FED, saved('link', 'A', 'pool', 'interaction'), DIRECT], true],
    ['linked to another chart and fed by a Data Pool a third is linked to', [...FED, saved('link', 'C', 'pool', 'interaction'), DIRECT], true],
  ])('guard: a chart %s holds none of its own', async (_, edges, reachesB) => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), ...['A', 'B', 'C'].map((id) => makeNode(id, VEGA)));
    await load(edges);

    await select('A', pick([1]));

    expect(held('A', 'B')).toEqual({ A: [], B: reachesB ? from('A', pick([1])) : [] });
  });

  test('a chart linked to another, and to a Data Pool that feeds it no rows, holds its own', async () => {
    await renderFlow();
    await addNodes(makeNode('pool', POOL), makeNode('A', VEGA), makeNode('B', VEGA));
    await load([saved('link', 'A', 'pool', 'interaction'), DIRECT]);

    await select('A', pick([1]));

    expect(held('A', 'B', 'pool')).toEqual({ A: from('A', pick([1])), B: from('A', pick([1])), pool: from('A', pick([1])) });
  });

  // `forOthers` (utils/references/selectionTags): the view that made it marks none of its rows by it.
  test.each([
    ['a brush in a plot that shows only the selected rows', VEGA, {
      brush: { type: VisInteractionType.INTERVAL, data: { height: [10, 30] }, priority: 1, source: NodeType.VIS_VEGA, forOthers: true },
    }],
    ["what a Simple View's player has played", SIMPLE, latestSelect(null, PLAYER_SELECT, playerSelect(playedRange({}, 4.5)))],
  ])("guard: %s goes to the other view, and its own keeps the other's pick", async (_, type, details) => {
    await linked(type);
    await select('B', pick([2]));

    await select('A', details);

    expect(held('A', 'B')).toEqual({ A: from('B', pick([2])), B: from('A', details) });
  });

  test("a pick cleared goes off both views, and leaves another view's newer one in both", async () => {
    await renderFlow();
    await addNodes(...['A', 'B', 'C'].map((id) => makeNode(id, VEGA)));
    await load([DIRECT, saved('ac', 'A', 'C', 'interaction'), saved('bc', 'B', 'C', 'interaction')]);
    await select('A', pick([1]));
    expect(picksFrom('A', 'A')).toEqual([1]);
    await select('A', pick([]));
    expect([picksFrom('A', 'A'), picksFrom('B', 'A')]).toEqual([[], []]);

    await select('A', pick([1]));
    await select('B', pick([2]));
    await select('A', pick([]));

    // C, which made neither, takes the clear as the newest: a selection cleared leaves the others with none.
    expect(held('A', 'B', 'C')).toEqual({ A: from('B', pick([2])), B: from('B', pick([2])), C: from('A', pick([])) });
  });

  test('guard: a click beside every mark, with nothing selected, gives a chart nothing of its own', async () => {
    await linked();

    await select('A', pick([]));

    expect(heldBy('A')).toEqual([]);
  });

  test("drawn again, a chart takes its own pick off both views, and one it puts back leaves the other's newer one", async () => {
    await linked();
    await select('A', pick([1]));
    expect(picksFrom('A', 'A')).toEqual([1]);

    await select('A', EMPTY);
    expect([picksFrom('A', 'A'), picksFrom('B', 'A')]).toEqual([[], []]);

    await select('B', pick([2]));
    await select('A', putBack([1]));
    expect(held('A', 'B')).toEqual({ A: from('B', pick([2])), B: from('B', pick([2])) });
  });

  // A chart leaves its zoom to the others, and tells with it what its pick holds by then.
  test("a double click that takes a chart's zoom off with its pick takes the pick off both charts", async () => {
    const grid = { type: VisInteractionType.INTERVAL, data: {}, priority: 1, source: NodeType.VIS_VEGA, forOthers: true };
    await linked();
    await select('A', pick([1]));
    expect(picksFrom('A', 'A')).toEqual([1]);

    await select('A', { grid, pick: { ...pick([]).pick, priority: 0 } });

    expect([picksFrom('A', 'A'), picksFrom('B', 'A')]).toEqual([[], []]);
  });

  test('linked once one of them has picked, two charts both hold that pick', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('B', pick([2]));

    await draw('A', 'B', 'interaction');

    expect(held('A', 'B')).toEqual({ A: from('B', pick([2])), B: from('B', pick([2])) });
  });

  test.each([['a chart', VEGA], ['a map', AUTARK]])("guard: linked once both have selected, a chart and %s hold each other's", async (_, type) => {
    const [mine, other] = [pick([0]), type === VEGA ? pick([2]) : { autk_selection: autkPick([2], 1) }];
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', type));
    await select('A', mine);
    await select('B', other);

    await draw('A', 'B', 'interaction');

    expect(held('A', 'B')).toEqual({ A: from('B', other), B: from('A', mine) });
  });

  test('its own goes with its last interaction edge, and stays while it has another', async () => {
    await renderFlow();
    await addNodes(...['A', 'B', 'C'].map((id) => makeNode(id, VEGA)));
    await load([DIRECT, saved('ac', 'A', 'C', 'interaction')]);
    await select('A', pick([1]));

    await removeEdge('direct');
    expect(held('A', 'B', 'C')).toEqual({ A: from('A', pick([1])), B: [], C: from('A', pick([1])) });

    await removeEdge('ac');
    expect(held('A', 'B', 'C')).toEqual({ A: [], B: [], C: [] });
  });

  test.each(POOLS)('its own goes once %s that another chart selects into feeds it', async (_, pool) => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', pool), ...['A', 'B', 'C'].map((id) => makeNode(id, VEGA)));
    await load([FED[0], saved('link', 'C', 'pool', 'interaction'), DIRECT]);
    await select('A', pick([1]));
    expect(heldBy('A')).toEqual(from('A', pick([1])));

    await draw('pool', 'A', 'data');

    expect(held('A', 'B')).toEqual({ A: [], B: from('A', pick([1])) });
  });

  test("a package's chart whose template came after it gets its own, and none once its last interaction edge goes", async () => {
    const late = 'ai.example.late/bars@1';
    await renderFlow();
    await addNodes(makeNode('A', late), makeNode('B', VEGA));
    await load([DIRECT]);
    await act(async () => registerChart(late));
    await select('A', pick([1]));
    expect(held('A', 'B')).toEqual({ A: from('A', pick([1])), B: from('A', pick([1])) });

    await removeEdge('direct');

    expect(held('A', 'B')).toEqual({ A: [], B: [] });
  });
});

describe('two pools', () => {
  test.each(POOLS)('%s hands the rows it marks to the pool it is linked to', async (_, pool) => {
    await renderFlow();
    await addNodes(makeNode('P', pool), makeNode('Q', pool), makeNode('C', VEGA));
    await draw('P', 'Q', 'interaction');
    await draw('P', 'C', 'interaction');

    await act(async () => {
      dataOf('P').propagationCallback({ nodeId: 'P', propagation: { 1: '1' } });
    });
    await flush();

    expect(['P', 'Q', 'C'].map((id) => dataOf(id).propagation)).toEqual([undefined, { 1: '1' }, undefined]);
  });
});

describe('by design, a selection also reaches views with no interaction edge', () => {
  test("a view fed by a Data Pool on a data edge, with no interaction edge of its own, gets the pool's rows with A's picks flagged", async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA), makeNode('C', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('pool', 'A', 'data');
    await draw('pool', 'C', 'data');
    await draw('A', 'pool', 'interaction');
    expectDrawn([
      ['rows', 'pool', 'data'],
      ['pool', 'A', 'data'],
      ['pool', 'C', 'data'],
      ['A', 'pool', 'interaction'],
    ]);

    // The rows arrive, and the pool hands them on unflagged before anyone selects:
    // it takes a selection in only once it holds its rows (dataPoolBehavior.tsx:153).
    await act(async () => {
      api.applyNewOutput({ nodeId: 'rows', output: frame() });
    });
    await waitFor(() => expect(poolBehaviors.pool?.outputOverride?.content).toBeTruthy());
    await waitFor(() => expect(flags('C')).toEqual(['0', '0', '0']));

    await select('A', pick([1]));

    // The pool echoes the rows A picked to every node it feeds on a data edge
    // (adapters/node/dataPoolBehavior.tsx:346, providers/flow/useGraphEdits.ts:122).
    await waitFor(() => expect(flags('C')).toEqual(['0', '1', '0']));
    expect(isSelectionEcho(dataOf('C').input)).toBe(true);
    expect(selectionEchoSource(dataOf('C').input)).toBe('A');
    // Routing gave C nothing: the flags are all it has.
    expect(heldBy('C')).toEqual([]);
  });

  test("a selection tag reads A's selection with no edge between them", async () => {
    await renderFlow();
    provideViewRows('A', () => ({
      rows: objectRows([{ osm_id: 101 }, { osm_id: 102 }, { osm_id: 103 }]),
      columns: ['osm_id'],
    }));
    await addNodes(
      makeNode('A', VEGA),
      makeNode('T', PYTHON, { selections: [{ name: 'picked', node: 'A', column: 'osm_id', ids: [] }] }),
    );
    expectDrawn([]);
    // The tag's picker offers every view, linked or not (hook/useSelectionViews.ts:30-33).
    expect(selectionViewsOf(api.nodes, 'T').map((view) => view.id)).toEqual(['A']);

    await select('A', pick([1]));

    // providers/flow/useSelectionTags.ts:91-122 writes the ids into every tag on A.
    await waitFor(() => expect(dataOf('T').selections[0].ids).toEqual([102]));
    expect(heldBy('T')).toEqual([]);
  });
});

// Removing an edge or a node takes back what the edge delivered, and a new
// edge delivers the selection its ends already hold. On main, a delete left
// the other node's data.interactions as they were
// (providers/flow/useGraphEdits.ts:291-373), and routing ran only when a
// selection changed (providers/flow/useInteractions.ts:205-207).
describe('a selection follows its edges as they change', () => {
  test("removing the interaction edge between A and B clears B's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);
    await select('A', pick([1]));
    expect(picksFrom('B', 'A')).toEqual([1]);

    const edgeId = api.edges[0].id;
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: edgeId }] });
    });
    await flush();
    expect(drawn()).toEqual([]);

    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test("deleting A clears B's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);
    await select('A', pick([1]));
    expect(picksFrom('B', 'A')).toEqual([1]);

    await act(async () => {
      canvas.deleteElements({ nodes: [{ id: 'A' }] });
    });
    await flush();
    expect(api.nodes.map((n) => n.id)).toEqual(['B']);
    expect(drawn()).toEqual([]);

    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test('drawing an interaction edge from A to B after A selected gives B the current selection', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('A', pick([1]));
    // The flow holds A's selection when the edge is drawn.
    expect(latestViewSelection('A')).toEqual(pick([1]));
    expect(picksFrom('B', 'A')).toEqual([]);

    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([1]);
  });

  test("drawing an interaction edge from A to B after B selected gives A B's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('B', pick([2]));
    expect(picksFrom('A', 'B')).toEqual([]);

    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('A', 'B')).toEqual([2]);
  });

  test("an edge drawn from A after A, then C, selected gives B A's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await select('A', pick([1]));
    // C selected last, so A's is no longer the newest selection the flow holds.
    await select('C', pick([2]));

    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(picksFrom('B', 'C')).toEqual([]);
  });

  test('guard: a dataflow opened after a selection was made gets nothing from it', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('A', pick([1]));

    await load([saved('link', 'A', 'B', 'interaction')]);
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test("removing the interaction edge between a chart and a Data Pool takes the chart's picks out of the rows the pool feeds", async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA), makeNode('C', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('pool', 'A', 'data');
    await draw('pool', 'C', 'data');
    await draw('A', 'pool', 'interaction');
    await rowsReachThePool('rows', 'pool', 'C');
    await select('A', pick([1]));
    await waitFor(() => expect(flags('C')).toEqual(['0', '1', '0']));

    const link = api.edges.find((e) => e.sourceHandle === 'in/out')!.id;
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: link }] });
    });
    await flush();
    expect(drawn()).toEqual([['rows', 'pool', 'data'], ['pool', 'A', 'data'], ['pool', 'C', 'data']]);

    await waitFor(() => expect(flags('C')).toEqual(['0', '0', '0']));
  });

  // The view of the older pick shows the newer one's rows by then, and an
  // Autark plot leaves alone what comes back named as its own.
  test.each([
    ["the older pick, the newest one's view gone, as no view's", 'B', 'A', ['1', '0', '0'], undefined],
    ["guard: the newest pick, the older one's view gone, as its own view's", 'A', 'B', ['0', '0', '1'], 'B'],
  ])('a Data Pool sends back %s', async (_, gone, stays, picked, named) => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', AUTARK), makeNode('B', AUTARK));
    await draw('rows', 'pool', 'data');
    for (const view of ['A', 'B']) {
      await draw('pool', view, 'data');
      await draw(view, 'pool', 'interaction');
    }
    await rowsReachThePool('rows', 'pool', 'A');
    await select('A', { autk_selection: autkPick([0], 1) });
    await waitFor(() => expect(flags('B')).toEqual(['1', '0', '0']));
    await select('B', { autk_selection: autkPick([2], 1) });
    await waitFor(() => expect(flags('A')).toEqual(['0', '0', '1']));

    const before = dataOf(stays).input;
    const link = api.edges.find((e) => e.source === gone)!.id;
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: link }] });
    });
    // The pool sends what it still holds, and once more when the flow takes back what the view that left delivered.
    await waitFor(() => expect(dataOf(stays).input).not.toBe(before));
    await waitFor(() => expect(picksFrom('pool', gone)).toEqual([]));
    await flush();

    expect(flags(stays)).toEqual(picked);
    expect(isSelectionEcho(dataOf(stays).input)).toBe(true);
    expect(selectionEchoSource(dataOf(stays).input)).toBe(named);
  });
});

describe('Simple Views', () => {
  // A Simple View lights what it receives in its own view and writes nothing
  // on its rows (adapters/node/simpleVisBehavior.tsx): its input stays as it came.
  test("a Simple View linked to a chart sends its clicks to the chart, and none of the Simple View's rows is flagged", async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('S', SIMPLE), makeNode('A', VEGA));
    await draw('rows', 'S', 'data');
    await draw('rows', 'A', 'data');
    await draw('S', 'A', 'interaction');
    expectDrawn([['rows', 'S', 'data'], ['rows', 'A', 'data'], ['S', 'A', 'interaction']]);
    await act(async () => {
      api.applyNewOutput({ nodeId: 'rows', output: frame() });
    });
    await flush();
    expect(dataOf('S').input).toEqual(frame());

    await select('S', cardClick(1));
    expect(picksFrom('A', 'S')).toEqual([1]);

    await select('A', pick([2]));
    expect(dataOf('S').input).toEqual(frame());
  });

  // What a Simple View's player has played is a select of the view
  // (utils/playerSelection), sent over the edges drawn from it as an
  // interaction edge is drawn from any view.
  test("a Simple View's player reaches the chart and the map it is linked to as the range it has played", async () => {
    await renderFlow();
    await addNodes(makeNode('S', SIMPLE), makeNode('A', VEGA), makeNode('M', AUTARK));
    await draw('S', 'A', 'interaction');
    await draw('S', 'M', 'interaction');
    expectDrawn([['S', 'A', 'interaction'], ['S', 'M', 'interaction']]);

    const played = latestSelect(cardClick(0), PLAYER_SELECT, playerSelect(playedRange({}, 4.5)));
    await select('S', played);

    expect(heldBy('A')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);
    expect(heldBy('M')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);
    expect((played as any)[PLAYER_SELECT].data).toEqual({ t_s: [0, 4.5] });
  });

  // A Simple View linked to two charts lights the newest selection that
  // reaches it (adapters/node/simpleVisBehavior), as a chart linked to two does.
  test("a Simple View linked to two charts holds the newest pick: B's, once B picks after A", async () => {
    await renderFlow();
    await addNodes(makeNode('S', SIMPLE), makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'S', 'interaction');
    await draw('B', 'S', 'interaction');
    expectDrawn([['A', 'S', 'interaction'], ['B', 'S', 'interaction']]);

    await select('A', pick([0]));
    expect(heldBy('S')).toEqual([{ nodeId: 'A', details: pick([0]), priority: 1 }]);

    await select('B', pick([2]));
    expect(heldBy('S')).toEqual([{ nodeId: 'B', details: pick([2]), priority: 1 }]);
  });

  // A Simple View lights what it receives, so an edge between two of them
  // carries something: a click on a card of one reaches the other.
  test('an interaction edge between two Simple Views is drawn, and a card clicked in one reaches the other', async () => {
    await renderFlow();
    await addNodes(makeNode('S1', SIMPLE), makeNode('S2', SIMPLE));

    await draw('S1', 'S2', 'interaction');

    expectDrawn([['S1', 'S2', 'interaction']]);
    await select('S1', cardClick(2));
    expect(heldBy('S2')).toEqual([{ nodeId: 'S1', details: cardClick(2), priority: 1 }]);
  });

  test('guard: a saved interaction edge between two Simple Views opens', async () => {
    await renderFlow();
    await addNodes(makeNode('S1', SIMPLE), makeNode('S2', SIMPLE));

    await load([saved('link', 'S1', 'S2', 'interaction')]);

    expectDrawn([['S1', 'S2', 'interaction']]);
  });
});

// A data edge from a Data Pool into a chart linked to it is no cycle: an
// interaction edge carries selections, never data. On main the cycle check
// followed interaction edges too (providers/flow/useConnect.ts:86-88).
describe('a data edge from a pool into a chart linked to it', () => {
  test('a chart linked to a pool, then fed by it, keeps both edges', async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('A', 'pool', 'interaction');

    await draw('pool', 'A', 'data');

    expectDrawn([['rows', 'pool', 'data'], ['A', 'pool', 'interaction'], ['pool', 'A', 'data']]);
  });

  test('guard: so does a chart whose interaction edge was drawn from the pool', async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('pool', 'A', 'interaction');

    await draw('pool', 'A', 'data');

    expectDrawn([['rows', 'pool', 'data'], ['pool', 'A', 'interaction'], ['pool', 'A', 'data']]);
  });

  test('a saved dataflow that lists the interaction edge first keeps its data edge when it is opened', async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA));

    await load([
      saved('link', 'A', 'pool', 'interaction'),
      saved('feed', 'rows', 'pool', 'data'),
      saved('back', 'pool', 'A', 'data'),
    ]);

    expectDrawn([['A', 'pool', 'interaction'], ['rows', 'pool', 'data'], ['pool', 'A', 'data']]);
  });

  test('guard: a data edge that closes a loop of data edges is still refused', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'data');

    await draw('B', 'A', 'data');

    expect(drawn()).toEqual([['A', 'B', 'data']]);
    expect(mockShowToast).toHaveBeenCalledWith('Cycles are not allowed in the dataflow', 'warning');
  });
});

/**
 * A view of an Autark node has an interaction handle of its own,
 * `in/out@<id>`, beside the node's `in/out` (contracts/interactionEdges.ts).
 * An edge from it is an interaction edge, opened from a saved dataflow or
 * drawn, and two interaction edges between the same two nodes are two edges:
 * removing one leaves the selection the other still carries.
 */
describe('interaction edges that name a view', () => {
  /** The edge from the view *view* of *source* to *target*'s own handle, as a dataflow saves it. */
  const fromView = (id: string, source: string, view: string, target: string) => ({
    id, source, target, sourceHandle: `in/out@${view}`, targetHandle: 'in/out', type: 'Interaction',
  });

  test('a saved edge from a view opens as an interaction edge on the handles it names, and carries a selection', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));

    await load([fromView('link', 'M', 'heights', 'B')]);

    expect(api.edges.map((e) => [e.id, e.sourceHandle, e.targetHandle, e.type])).toEqual([
      ['link', 'in/out@heights', 'in/out', 'BIDIRECTIONAL_EDGE'],
    ]);
    expect(mockShowToast).not.toHaveBeenCalled();
    // The view's own select, which its edge carries.
    await select('M', { 'autk_selection@heights': autkPick([1], 1) });
    expect(picksFrom('B', 'M')).toEqual([1]);
  });

  test('drawn from a view, an edge to a chart is an interaction edge, not a data edge into an input', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));

    await act(async () => {
      api.onConnect({ source: 'M', target: 'B', sourceHandle: 'in/out@heights', targetHandle: 'in/out' } as Connection);
    });
    await flush();

    expect(api.edges.map((e) => [e.sourceHandle, e.targetHandle, e.type])).toEqual([
      ['in/out@heights', 'in/out', 'BIDIRECTIONAL_EDGE'],
    ]);
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  // Both edges carry the view heights' select: the node's own handle sends
  // every view's, and the view's handle sends that view's alone.
  test('two interaction edges between the same two nodes carry one selection, and removing one takes nothing back', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([saved('own', 'M', 'B', 'interaction'), fromView('view', 'M', 'heights', 'B')]);

    await select('M', { 'autk_selection@heights': autkPick([1], 1) });
    expect(heldBy('B')).toHaveLength(1);
    expect(picksFrom('B', 'M')).toEqual([1]);

    // The view's edge still links the two nodes.
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'own' }] });
    });
    await flush();
    expect(api.edges.map((e) => e.id)).toEqual(['view']);
    expect(picksFrom('B', 'M')).toEqual([1]);

    // With no edge left between them, the selection goes.
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'view' }] });
    });
    await flush();
    expect(api.edges).toEqual([]);
    expect(picksFrom('B', 'M')).toEqual([]);
  });
});

/**
 * An edge on a view's dot routes that view's selection alone
 * (providers/flow/interactionRoutes): out of the view, only its select goes,
 * at priority 1; into it, the selection is delivered to that view, which the
 * delivery names (`toView`). A node's own dot carries every view's selects,
 * out and in, so an edge between two nodes' own dots works as before.
 */
describe('routing per view', () => {
  /** An interaction edge as a saved dataflow holds it, a view's handle at an end that names one. */
  const link = (id: string, source: string, sourceView: string | null, target: string, targetView: string | null) => ({
    id,
    source,
    target,
    sourceHandle: sourceView === null ? 'in/out' : `in/out@${sourceView}`,
    targetHandle: targetView === null ? 'in/out' : `in/out@${targetView}`,
    type: 'Interaction',
  });
  /** What a node of a map `city` and a plot `heights` sends: a pick on the map, then a brush on the plot. */
  const BOTH = { 'autk_selection@city': autkPick([2], 0), 'autk_selection@heights': autkPick([0, 1], 1) };
  /** The map's, told again as the plot is brushed: `byItself`. */
  const CITY = { nodeId: 'M', details: { 'autk_selection@city': autkPick([2], 1) }, priority: 1, fromView: 'city', byItself: true };
  const HEIGHTS = { nodeId: 'M', details: { 'autk_selection@heights': autkPick([0, 1], 1) }, priority: 1, fromView: 'heights' };

  test("an edge from a view's dot sends that view's select alone, at priority 1 though another view's is newer", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('link', 'M', 'city', 'B', null)]);

    await select('M', BOTH);

    expect(heldBy('B')).toEqual([CITY]);
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  test("an edge from a view's dot sends nothing while that view holds no select", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('link', 'M', 'city', 'B', null)]);

    await select('M', { 'autk_selection@heights': autkPick([0, 1], 1) });

    expect(heldBy('B')).toEqual([]);
  });

  test("an edge into a view's dot delivers to that view alone, which the delivery names", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK));
    await load([link('link', 'A', null, 'M', 'heights')]);

    await select('A', pick([1]));

    expect(heldBy('M')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1, toView: 'heights' }]);
  });

  test("an edge between two nodes' own dots carries every view's selects to the whole node, as before", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([saved('link', 'M', 'B', 'interaction')]);

    await select('M', BOTH);

    expect(heldBy('B')).toEqual([{ nodeId: 'M', details: BOTH, priority: 1 }]);
  });

  test("two edges from two views of one node each carry their own view's select, and removing one takes back that view's alone", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('city', 'M', 'city', 'B', null), link('heights', 'M', 'heights', 'B', null)]);
    await select('M', BOTH);
    expect(heldBy('B')).toEqual([CITY, HEIGHTS]);

    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'city' }] });
    });
    await flush();

    expect(api.edges.map((e) => e.id)).toEqual(['heights']);
    expect(heldBy('B')).toEqual([HEIGHTS]);
  });

  // A receiver lights the last select it holds: the one made now, not the map's older pick.
  test('two views linked to one chart deliver the one selected in now last, whichever edge was drawn first', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('heights', 'M', 'heights', 'B', null), link('city', 'M', 'city', 'B', null)]);

    await select('M', BOTH);

    expect(heldBy('B')).toEqual([CITY, HEIGHTS]);
  });

  test("a brush in one view leaves a chart's newer click on what is linked to the node's other view", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('A', VEGA), makeNode('B', VEGA));
    await load([link('city', 'M', 'city', 'B', null), saved('link', 'A', 'B', 'interaction')]);
    await select('M', { 'autk_selection@city': autkPick([2], 1) });
    expect(picksFrom('B', 'M')).toEqual([2]);
    await select('A', pick([0]));
    expect(heldBy('B')).toEqual([{ nodeId: 'A', details: pick([0]), priority: 1 }]);

    // The plot, which B is not linked to, is brushed: the node sends the map's older pick again.
    await select('M', BOTH);

    expect(heldBy('B')).toEqual([{ nodeId: 'A', details: pick([0]), priority: 1 }]);
    // A new pick on the map is a person's, and takes its place.
    await select('M', { 'autk_selection@heights': autkPick([0, 1], 0), 'autk_selection@city': autkPick([1], 1) });
    expect(picksFrom('B', 'M')).toEqual([1]);
    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test("an edge drawn into a view's dot after a selection hands that view the selection already made", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK));
    await select('A', pick([1]));

    await act(async () => {
      api.onConnect({ source: 'A', target: 'M', sourceHandle: 'in/out', targetHandle: 'in/out@heights' } as Connection);
    });
    await flush();

    expect(api.edges.map((e) => [e.sourceHandle, e.targetHandle])).toEqual([['in/out', 'in/out@heights']]);
    expect(mockShowToast).not.toHaveBeenCalled();
    expect(heldBy('M')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1, toView: 'heights' }]);
  });

  test("an edge drawn into a second view of a node already linked hands that view the selection too", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK));
    await load([link('city', 'A', null, 'M', 'city')]);
    await select('A', pick([1]));
    expect(heldBy('M')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1, toView: 'city' }]);

    await act(async () => {
      api.onConnect({ source: 'A', target: 'M', sourceHandle: 'in/out', targetHandle: 'in/out@heights' } as Connection);
    });
    await flush();

    expect(heldBy('M')).toEqual([
      { nodeId: 'A', details: pick([1]), priority: 1, toView: 'city' },
      { nodeId: 'A', details: pick([1]), priority: 1, toView: 'heights' },
    ]);
  });

  test("an edge drawn from a second view of a node already linked leaves the chart on the brush made last", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('heights', 'M', 'heights', 'B', null)]);
    await select('M', BOTH);

    await act(async () => {
      api.onConnect({ source: 'M', target: 'B', sourceHandle: 'in/out@city', targetHandle: 'in/out' } as Connection);
    });
    await flush();

    expect(heldBy('B').map((entry: any) => entry.fromView)).toEqual(['city', 'heights']);
  });

  test("an edge drawn from a view with nothing selected leaves another chart's pick in place", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('A', VEGA), makeNode('B', VEGA));
    await load([saved('link', 'A', 'B', 'interaction')]);
    await select('M', { 'autk_selection@city': autkPick([], 0), 'autk_selection@heights': autkPick([0, 1], 1) });
    await select('A', pick([0]));

    await act(async () => {
      api.onConnect({ source: 'M', target: 'B', sourceHandle: 'in/out@city', targetHandle: 'in/out' } as Connection);
    });
    await flush();

    expect(api.edges).toHaveLength(2);
    expect(heldBy('B')).toEqual([{ nodeId: 'A', details: pick([0]), priority: 1 }]);
  });

  test.each([['city', 'heights'], ['heights', 'city']])(
    'a Data Pool linked to the views %s, then %s, flags the rows of the one selected in now',
    async (first, second) => {
      await renderFlow();
      await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('M', AUTARK), makeNode('C', VEGA));
      await load([
        saved('feed', 'rows', 'pool', 'data'), saved('out', 'pool', 'C', 'data'),
        link('one', 'M', first, 'pool', null), link('two', 'M', second, 'pool', null),
      ]);
      await rowsReachThePool('rows', 'pool', 'C');

      await select('M', BOTH);
      await waitFor(() => expect(flags('C')).toEqual(['1', '1', '0']));
      await select('M', { 'autk_selection@heights': autkPick([0, 1], 0), 'autk_selection@city': autkPick([2], 1) });
      await waitFor(() => expect(flags('C')).toEqual(['0', '0', '1']));
    },
  );
});

/**
 * A view tells its selects with nobody selecting too: drawn again, a chart
 * tells that they hold nothing, or the selection it put back (`drawnAgain`,
 * hook/useVega). Told so, a selection never takes the place of the newest one
 * a person made in another view (providers/flow/interactionRoutes
 * `staysNewest`), in a view linked to both or in a Data Pool (#1329).
 */
describe('a selection no person made leaves the newest one another view made', () => {
  /** The charts A and B, each linked to C. */
  async function linkedToC() {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'C', 'interaction');
    await draw('B', 'C', 'interaction');
  }

  test.each([
    ['that its select holds nothing', EMPTY],
    ['the pick it put back', putBack([0])],
    ['that it has no select left', {}],
  ])("A drawn again after B's pick tells %s: C keeps B's pick", async (_, told) => {
    await linkedToC();
    await select('A', pick([0]));
    await select('B', pick([2]));

    await select('A', told);

    expect(heldBy('C')).toEqual([{ nodeId: 'B', details: pick([2]), priority: 1 }]);
    // The flow holds what A tells now, for a tag on it and an edge drawn from it later.
    expect(latestViewSelection('A')).toEqual(told);
  });

  test("a pick a person takes off in B stays off when A's is put back", async () => {
    await linkedToC();
    await select('A', pick([0]));
    await select('B', pick([2]));
    await select('B', pick([]));

    await select('A', putBack([0]));

    expect(heldBy('C')).toEqual([{ nodeId: 'B', details: pick([]), priority: 1 }]);
  });

  test("guard: drawn again, a chart takes its own pick off C, and its next one goes there", async () => {
    await linkedToC();
    await select('A', pick([0]));
    expect(picksFrom('C', 'A')).toEqual([0]);

    await select('A', EMPTY);
    expect(picksFrom('C', 'A')).toEqual([]);

    await select('B', pick([2]));
    await select('A', pick([1]));
    expect(heldBy('C')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1 }]);
  });

  // The charts a run draws tell theirs in one update of the flow, and each goes out.
  test.each([
    ['nothing', 'first', ['A', 'B']],
    ['nothing', 'last', ['B', 'A']],
    ["B's newer pick", 'first', ['A', 'B']],
    ["B's newer pick", 'last', ['B', 'A']],
  ])('C holds %s; A, drawn with B in one moment, puts its pick back and tells it %s: C gets it', async (held, _, order) => {
    await linkedToC();
    if (held !== 'nothing') {
      await select('A', pick([0]));
      await select('B', pick([2]));
    }
    const told: Record<string, Record<string, unknown>> = { A: putBack([0]), B: EMPTY };

    await act(async () => {
      for (const id of order) dataOf(id).interactionsCallback(told[id], id);
    });
    await flush();

    expect(heldBy('C')).toEqual([{ nodeId: 'A', details: putBack([0]), priority: 1, byItself: true }]);
  });

  test("a Data Pool keeps the flags of B's pick when A, linked to it too, is drawn again", async () => {
    await renderFlow();
    await addNodes(
      makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA),
    );
    await draw('rows', 'pool', 'data');
    await draw('pool', 'C', 'data');
    await draw('A', 'pool', 'interaction');
    await draw('B', 'pool', 'interaction');
    await rowsReachThePool('rows', 'pool', 'C');
    await select('A', pick([0]));
    await waitFor(() => expect(flags('C')).toEqual(['1', '0', '0']));
    await select('B', pick([2]));
    await waitFor(() => expect(flags('C')).toEqual(['0', '0', '1']));

    await select('A', putBack([0]));

    expect(flags('C')).toEqual(['0', '0', '1']);
  });
});

/** An Autark map keeps, beside a Map Editor node's pick, what a chart selected before it (providers/flow/interactionRoutes `receivedByMap`). */
describe("a Map Editor node's pick on a map that a chart selected on", () => {
  const EDITOR = 'curio.builtin/edit-features@1';
  const picked = editSelection([4], 'id', 'walks', NodeType.EDIT_FEATURES);
  const PICK_HELD = { nodeId: 'editor', details: picked, priority: 1 };

  /** The map and a second chart, each linked to the chart and to the Map Editor node, after the chart's pick and then the editor's. */
  async function edited() {
    await renderFlow();
    await addNodes(makeNode('chart', VEGA), makeNode('editor', EDITOR), makeNode('map', AUTARK), makeNode('other', VEGA));
    await load(['map', 'other'].flatMap((to) => [saved(`c-${to}`, 'chart', to, 'interaction'), saved(`e-${to}`, 'editor', to, 'interaction')]));
    await select('chart', pick([1]));
    await select('editor', picked);
  }

  test("the map holds both, the pick last, and a chart, which has no table to edit, the pick alone", async () => {
    await edited();
    expect(heldBy('map')).toEqual([{ nodeId: 'chart', details: pick([1]), priority: 1, exceptOn: ['walks'] }, PICK_HELD]);
    expect(heldBy('other')).toEqual([PICK_HELD]);
  });

  test.each([
    ['that its pick is gone', EMPTY],
    ['the pick it put back', putBack([0])],
  ])('drawn again, the chart tells %s: the map holds that, beside the pick', async (_, told) => {
    await edited();
    await select('chart', told);
    expect(heldBy('map')).toEqual([{ nodeId: 'chart', details: told, priority: 1, byItself: true, exceptOn: ['walks'] }, PICK_HELD]);
  });

  test("the map holds a person's next pick in the chart alone", async () => {
    await edited();
    await select('chart', pick([0]));
    expect(heldBy('map')).toEqual([{ nodeId: 'chart', details: pick([0]), priority: 1 }]);
  });

  test('what the chart selected goes with its edge to the map', async () => {
    await edited();
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: api.edges.find(({ source, target }) => source === 'chart' && target === 'map')!.id }] });
    });
    await flush();
    expect(heldBy('map')).toEqual([PICK_HELD]);
  });
});
