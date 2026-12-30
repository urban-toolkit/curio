/**
 * An Autark map's drawing that a newer run of its node replaced while the
 * drawing waited for its database, or once it had it, is listed among the
 * node's runs, as a drawing a newer run replaced while it drew is listed: with
 * what it read and what it returned (adapters/node/autkGrammarBehavior,
 * `recordRun`). The page keeps at most four databases in use at once
 * (adapters/node/autkDbClose), so a map's drawing can wait for one, and a
 * drawing replaced once it had one ends it at once.
 *
 * The test runs the real node behavior into the real provider, as
 * provenanceAutarkRunKinds.test.tsx does, with a stand-in grammar that loads
 * each source on the database the node hands it (`grammarLoads`). The map draws
 * a row in a system only autk-db knows (`ONE_ROW_FOR_A_DATABASE`), so it has
 * one.
 */
import React from 'react';
import { act, render, waitFor } from '@testing-library/react';

jest.mock('../../providers/FlowProvider', () => require('../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../providers/ToastProvider', () => require('../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../services/api', () => require('../_support/autkNodeMocks').apiModule);
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => require('../_support/autkNodeMocks').autkGrammarModule,
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
// Each database the page makes, which ends with its destroy().
const mockDatabases: Array<{ destroy: jest.Mock }> = [];
jest.mock(
  '@urban-toolkit/autk-db',
  () => ({
    AutkDb: class {
      destroy = jest.fn(async () => undefined);
      constructor() {
        mockDatabases.push(this);
      }
      async init() { }
    },
  }),
  { virtual: true },
);
// The page's WebGPU device, which every map has at once here.
jest.mock(
  '@urban-toolkit/autk-map',
  () => ({ MapStyle: class { }, Renderer: class { async initWebGPU() { return true; } } }),
  { virtual: true },
);

import ProvenanceProvider, { useProvenanceContext, NodeExecRecord } from '../../providers/ProvenanceProvider';
import { useAutkGrammarBehavior } from '../../adapters/node/autkGrammarBehavior';
import * as pageDatabases from '../../adapters/node/autkDbClose';
import { closeAutkDb, newAutkDb } from '../../adapters/node/autkDbClose';
import {
  grammarLoads, grammarRuns, heldDraws, nodeInput, ONE_ROW_FOR_A_DATABASE, resetAutkNodeMocks, showToast,
} from '../_support/autkNodeMocks';
import { stubWebGpu, unstubWebGpu } from '../_support/autkNode';

const MAP_ID = '8c1d5e2a-4b7f-4c3e-9a6d-1f0b2e7c5a93';
/** The map's input: a layer an upstream node returned. */
const INPUT = { path: 'art-1', dataType: 'geodataframe' };
/** A map of the node's input. */
const MAP = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } });
/** Let every promise settle that can. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

/** An Autark map holding *written*, fed INPUT, inside the real provenance provider. */
function mountMap(written: string) {
  const seen: { provenance?: ReturnType<typeof useProvenanceContext>; apply?: (spec: string) => Promise<void> } = {};
  const setOutput = jest.fn();
  const Probe: React.FC = () => {
    seen.provenance = useProvenanceContext();
    const behavior = useAutkGrammarBehavior(
      { nodeId: MAP_ID, input: INPUT, code: written, defaultCode: written } as any,
      { output: { code: '', content: '' }, setOutput, code: written, setCode: jest.fn(), templateData: {} } as any,
    );
    seen.apply = behavior.applyGrammar;
    return <>{behavior.contentComponent}</>;
  };
  render(<ProvenanceProvider><Probe /></ProvenanceProvider>);
  return {
    /**
     * Run the node, and wait only for its run to start: *ended* settles once
     * it, and any run queued behind it, ended. Handed back in an object, since
     * an async function that returned it would wait for it.
     */
    start: async (): Promise<{ ended: Promise<void> }> => {
      let ended: Promise<void> = Promise.resolve();
      await act(async () => { ended = seen.apply!(written); });
      return { ended };
    },
    runs: (): NodeExecRecord[] => seen.provenance!.provenanceGraphNodes[MAP_ID] ?? [],
    lastOutput: () => setOutput.mock.calls[setOutput.mock.calls.length - 1]?.[0],
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  resetAutkNodeMocks();
  nodeInput.current = ONE_ROW_FOR_A_DATABASE;
  grammarLoads.on = true;
  mockDatabases.length = 0;
  // Every place free, as on a page just opened.
  (pageDatabases as unknown as { __resetAutkDbPlaces?: () => void }).__resetAutkDbPlaces?.();
  stubWebGpu();
});

afterEach(async () => {
  unstubWebGpu();
  // Each database a test left alive ends, and its place with it.
  mockDatabases.forEach((db) => closeAutkDb(db));
  await settle();
});

test('a drawing a newer run replaced while it waited for its database is listed, as one that drew is', async () => {
  // The page's four places, each taken.
  const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
  const node = mountMap(MAP);

  const { ended } = await node.start();
  await waitFor(() => expect(node.lastOutput()?.code).toBe('exec'));
  await act(async () => { await settle(); });
  // The node runs again while its drawing waits: that drawing is replaced.
  await node.start();
  closeAutkDb(four[0]);
  await act(async () => { await ended; });

  expect(grammarRuns).toHaveLength(1);
  expect(node.lastOutput()).toMatchObject({ code: 'success' });
  expect(showToast).not.toHaveBeenCalled();
  // Both runs are listed, the replaced one first, each with what it read and
  // returned, as a drawing a newer run replaced while it drew is listed.
  expect(node.runs()).toHaveLength(2);
  expect(node.runs().map((run) => [run.code, run.inputs, run.outputs])).toEqual([
    [MAP, ['GEODATAFRAME'], ['GEODATAFRAME']],
    [MAP, ['GEODATAFRAME'], ['GEODATAFRAME']],
  ]);
});

// A drawing a newer run replaces once it has its database ends that database
// at once (adapters/node/autkDbClose), and draws nothing more.
test('a drawing a newer run replaced once it had its database ends that database at once, and is listed, as one that drew is', async () => {
  let release = () => {};
  heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
  const node = mountMap(MAP);

  const { ended } = await node.start();
  try {
    // The drawing holds its database, which has started.
    await waitFor(() => expect(grammarRuns).toHaveLength(1));
    // The node runs again while it draws: that drawing is replaced.
    await node.start();
    await act(async () => { await settle(); });
    expect(mockDatabases[0].destroy).toHaveBeenCalledTimes(1);
  } finally {
    release();
    await act(async () => { await ended; });
  }

  expect(grammarRuns).toHaveLength(2);
  expect(node.lastOutput()).toMatchObject({ code: 'success' });
  expect(showToast).not.toHaveBeenCalled();
  // Both runs are listed, the replaced one first, each with what it read and
  // returned, as a drawing a newer run replaced while it drew is listed.
  expect(node.runs().map((run) => [run.code, run.inputs, run.outputs])).toEqual([
    [MAP, ['GEODATAFRAME'], ['GEODATAFRAME']],
    [MAP, ['GEODATAFRAME'], ['GEODATAFRAME']],
  ]);
});
