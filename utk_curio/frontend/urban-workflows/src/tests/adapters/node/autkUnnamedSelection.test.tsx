/**
 * A selection that names none of the tables an Autark node reads, as a
 * Vega-Lite chart's names none, on a node of one view
 * (adapters/node/autkGrammarBehavior): it lands on the table that view picks
 * on, a map's picking layer (autkViews `pickLayerOf`) or a plot's table, as one
 * that arrives on a view's own dot does.
 *
 * A compute step hands its input's tables on first and the ones its passes
 * wrote after them, so the first table a map of its new table reads is one the
 * map may not draw. A table a pass of the node itself wrote lights the rows of
 * the input table it holds. A node of several views still takes such a
 * selection on its input's first table.
 *
 * The grammar is a stand-in that records what the node lights
 * (_support/autkNodeMocks).
 */
import { waitFor } from '@testing-library/react';

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
jest.mock('@urban-toolkit/autk-grammar', () => require('../../_support/autkNodeMocks').autkGrammarModule, { virtual: true });
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });

import { drawnExports, grammarRuns as mockRuns, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';

/** A table of *count* places in a row, each named *name* and its place in the table. */
const places = (name: string, count: number) => ({
  type: 'FeatureCollection',
  features: Array.from({ length: count }, (_, i) => ({
    type: 'Feature', geometry: { type: 'Point', coordinates: [-87.6 + i / 1000, 41.8] }, properties: { place: `${name} ${i}` },
  })),
});

/** What a compute step hands on: the table it read, then the one its pass wrote. */
const STEP = { path: 'art-step', dataType: 'outputs' };

/** The chart's selection of the row *row*, which names no table. */
const chartPicks = (row: number) => [{ nodeId: 'chart', details: { pick: { type: 'POINT', data: [row], priority: 1 } }, priority: 1 }];

/** A node of *spec* fed the step's tables, drawn, that then receives the chart's selection of row 2. */
async function receivesAPick(nodeId: string, spec: object) {
  const node = mountAutkNode(nodeId, undefined, { input: STEP });
  await node.run(spec);
  expect(node.lastOutput()).toEqual(expect.objectContaining({ code: 'success' }));
  await node.receive(chartPicks(2));
}

beforeEach(() => {
  resetAutkNodeMocks();
  drawnExports.of = (_table, handed) => handed;
  inputsByPath.current = {
    'art-step': {
      dataType: 'outputs',
      data: [['lots', 5], ['views', 3]].map(([layerName, count]) => ({
        dataType: 'geodataframe', data: places(String(layerName), Number(count)), layerName, layerType: 'points',
      })),
    },
  };
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe('a selection that names no table, on a node of one view', () => {
  test("repro: it lights the map's picking layer, a table the step handed on last, and not the input's first", async () => {
    await receivesAPick('unnamed-pick', { map: { layerRefs: [{ dataRef: 'lots' }, { dataRef: 'views', isPick: true }] } });

    await waitFor(() => expect(mockRuns[0].highlights).toContainEqual(['views', [2]]));
    expect(mockRuns[0].highlights.filter(([table, lit]) => table === 'lots' && lit.length > 0)).toEqual([]);
  });

  test("repro: it lights the one table a map draws, and not the input's first, which the map does not draw", async () => {
    await receivesAPick('unnamed-one-layer', { map: { layerRefs: [{ dataRef: 'views' }] } });

    await waitFor(() => expect(mockRuns[0].highlights).toContainEqual(['views', [2]]));
  });

  test("repro: a plot selects the rows of its own table, and not the input's first", async () => {
    await receivesAPick('unnamed-plot', { plot: { mark: 'table', dataRef: 'views', axis: ['place'] } });

    await waitFor(() => expect(mockRuns[0].plotSelections).toContainEqual(['views', [2]]));
  });

  test('repro: a table a pass of the node wrote lights the rows of the input table it holds', async () => {
    await receivesAPick('unnamed-pass', {
      compute: [{ type: 'clusters', dataRef: 'views', outputColumnName: 'group', outputTableName: 'groups' }],
      map: { layerRefs: [{ dataRef: 'lots' }, { dataRef: 'groups', isPick: true }] },
    });

    await waitFor(() => expect(mockRuns[0].highlights).toContainEqual(['groups', [2]]));
    expect(mockRuns[0].highlights.filter(([table, lit]) => table === 'lots' && lit.length > 0)).toEqual([]);
  });

  test("guard: a node of several views takes it on its input's first table", async () => {
    await receivesAPick('unnamed-two-views', {
      map: { layerRefs: [{ dataRef: 'lots' }, { dataRef: 'views', isPick: true }] },
      plot: { mark: 'table', dataRef: 'views', axis: ['place'] },
    });

    await waitFor(() => expect(mockRuns[0].highlights).toContainEqual(['lots', [2]]));
    expect(mockRuns[0].highlights.filter(([table, lit]) => table === 'views' && lit.length > 0)).toEqual([]);
  });
});
