/**
 * A run's node requests say `reuseKept`, so the backend answers a node whose
 * key holds what the dataflow's runs kept without running it, as a dashboard
 * visitor's step is answered (dataflow audit step 6, step 9): those of a Run
 * All, and a Play's node with the nodes above it that the play runs. The node
 * a Shift+click asks to compute again says nothing of reuse, while the nodes
 * above it may reuse. A run that ends, a node it skips and a cancelled run
 * leave no mark behind, so a later Shift+click computes.
 *
 * These tests drive the REAL FlowProvider as runAllRelease.test.tsx does,
 * and post each node's request as both interpreters post it
 * (`runNodeOnBackend`), reading the body the backend is sent.
 */
import React from 'react';
import { render, renderHook, act } from '@testing-library/react';
import { ReactFlow, ReactFlowProvider } from 'reactflow';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

const mockRecordOutputs = jest.fn().mockResolvedValue(undefined);
const mockShowToast = jest.fn();

jest.mock('../../hook/useWorkflowOperations', () => ({
  useWorkflowOperations: () => ({
    markNodeExecuted: jest.fn(),
    markNodeStale: jest.fn(),
    markDirty: jest.fn(),
    recordOutputs: mockRecordOutputs,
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
    loadProject: jest.fn().mockResolvedValue(undefined),
    loadSharedProject: jest.fn().mockResolvedValue(undefined),
    cleanCanvas: jest.fn(),
    discardProject: jest.fn(),
  }),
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
import { useRunAll } from '../../providers/flow/useRunAll';
import { runNodeOnBackend } from '../../utils/nodeRunRequest';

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

function makeNode(id: string) {
  return {
    id,
    type: 'curio.builtin/python-computation',
    position: { x: 0, y: 0 },
    data: { nodeId: id, nodeType: 'curio.builtin/python-computation' },
  } as any;
}

async function flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

/** A -> B, seeded and ready to run; what takes the canvas off the page. */
async function seedChain(): Promise<() => void> {
  const { unmount } = render(
    <ReactFlowProvider>
      <FlowProvider>
        <Bridge />
      </FlowProvider>
    </ReactFlowProvider>,
  );
  await flush();
  await act(async () => {
    [makeNode('A'), makeNode('B')].forEach((n) => api.addNode(n, undefined, false));
  });
  await flush();
  await act(async () => {
    api.onEdgesChange([
      { type: 'add', item: { id: 'A->B', source: 'A', target: 'B', sourceHandle: 'out', targetHandle: 'in' } } as any,
    ]);
  });
  await flush();
  return unmount;
}

/** The bodies the backend was sent, in order. */
let bodies: Array<Record<string, unknown>> = [];

beforeEach(() => {
  bodies = [];
  (global as any).fetch = jest.fn((_url: string, init: any) => {
    bodies.push(JSON.parse(init.body));
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ stdout: [], stderr: '', output: { path: 'p', dataType: 'str' } }),
    });
  });
});

afterEach(() => {
  jest.clearAllMocks();
});

/** The node's run posted as both interpreters post it; the body it sent. */
async function requestOf(id: string): Promise<Record<string, unknown>> {
  await act(async () => {
    runNodeOnBackend('/processPythonCode', { code: '    return 1\n', nodeType: 'curio.builtin/python-computation', nodeId: id },
      id, () => undefined, () => undefined);
  });
  await flush();
  const sent = bodies.filter((body) => body.nodeId === id);
  return sent[sent.length - 1];
}

async function signalDone(id: string, failed = false) {
  await act(async () => {
    api.signalNodeExecDone(id, failed ? { failed: true } : undefined);
  });
  await flush();
}

describe("a run's requests may reuse what was kept, but the node a Shift+click asks to compute again", () => {
  test("every node a Run All runs says reuseKept", async () => {
    await seedChain();
    await act(async () => { api.runAllNodes(); });
    await flush();

    expect(await requestOf('A')).toMatchObject({ reuseKept: true });
    await signalDone('A');
    expect(await requestOf('B')).toMatchObject({ reuseKept: true });
  });

  test.each([['one node', 'B'], ['several', ['A', 'B']]])("every node a Play of %s runs says reuseKept", async (_what, target) => {
    await seedChain();
    await act(async () => { api.playNodesUpTo(target); });
    await flush();

    expect(await requestOf('A')).toMatchObject({ reuseKept: true });
    await signalDone('A');
    expect(await requestOf('B')).toMatchObject({ reuseKept: true });
  });

  test("the node a Shift+click plays says nothing of reuse, and the node above it that the play runs may reuse", async () => {
    await seedChain();
    await act(async () => { api.playNodesUpTo('B', { fresh: true }); });
    await flush();

    expect(await requestOf('A')).toMatchObject({ reuseKept: true });
    await signalDone('A');
    const played = await requestOf('B');
    expect(played.nodeId).toBe('B');
    expect(played).not.toHaveProperty('reuseKept');
  });

  test('a run that ends, a node it skips and a cancelled run leave no mark behind', async () => {
    await seedChain();
    await act(async () => { api.runAllNodes(); });
    await flush();
    expect(await requestOf('A')).toMatchObject({ reuseKept: true });
    await signalDone('A', true);
    // B was skipped: A, which feeds it, failed. The run is over.
    expect(api.isRunActive).toBe(false);
    expect(await requestOf('A')).not.toHaveProperty('reuseKept');
    expect(await requestOf('B')).not.toHaveProperty('reuseKept');

    await act(async () => { api.runAllNodes(); });
    await flush();
    await act(async () => { api.cancelRun(); });
    await flush();
    expect(await requestOf('A')).not.toHaveProperty('reuseKept');
  });

  test('a Shift+click on a canvas opened after one left mid-run is not answered from what was kept', async () => {
    const leave = await seedChain();
    await act(async () => { api.runAllNodes(); });
    await flush();
    expect(await requestOf('A')).toMatchObject({ reuseKept: true });
    // The canvas goes while A runs: its run never ends nor is cancelled.
    await act(async () => { leave(); });

    await seedChain();
    await act(async () => { api.playNodesUpTo('A', { fresh: true }); });
    await flush();

    expect(await requestOf('A')).not.toHaveProperty('reuseKept');
  });
});

describe("the browser's part of a run that has no server take new runs", () => {
  /** The runner of Run All over A -> B, as a run on the server hands it the nodes that only a browser runs. */
  const runner = () => renderHook(() => useRunAll({
    runAllStateRef: React.useRef<any>(null), setIsRunActive: jest.fn(), flushInstallSyncRef: { current: jest.fn() },
    showToast: jest.fn(), markNodeErroredRef: { current: jest.fn() }, setNodes: jest.fn(),
    emittedForInputRef: { current: new Map() },
    reactFlow: {
      getNodes: () => [makeNode('A'), makeNode('B')], getNode: makeNode,
      getEdges: () => [{ id: 'A->B', source: 'A', target: 'B', sourceHandle: 'out', targetHandle: 'in' }],
    } as any,
  }));

  test.each([[{ send: false }, { send: false }], [{}, {}]])("each node's request says so, and no later one (%j)", async (hooks, says) => {
    const { result } = runner();
    await act(async () => { result.current.playNodes(['A', 'B'], hooks); });
    for (const id of ['A', 'B']) {
      const { reuseKept, send } = await requestOf(id);
      expect({ reuseKept, send }).toEqual({ reuseKept: true, ...says });
      await act(async () => { result.current.signalNodeExecDone(id); });
    }

    // A person's play of the node afterwards.
    expect(await requestOf('A')).not.toHaveProperty('send');
  });
});
