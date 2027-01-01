/**
 * A selection that names none of the tables an Autark node reads, as a
 * Vega-Lite chart's names none, on a node of one view
 * (adapters/node/autkGrammarBehavior, autkViews `unnamedLandsOn`): it lands on
 * the table of the map's layer marked `isPick`; with none marked, on the
 * input's first table where the map draws it, whichever layer that is, else on
 * the map's first layer; and on a plot's table.
 *
 * A compute step hands its input's tables on first and the ones its passes
 * wrote after them, so the first table a map of its new table reads is one the
 * map may not draw. A table a pass of the node itself wrote lights the rows of
 * the input table it holds. One that holds none of them, such as the windows of
 * a table's buildings, takes none, and no row of another table lights in its
 * place. A node of several views that show one table takes such a selection on
 * that table too, as a map over a ground does beside a plot of what it picks, and
 * one whose views show different tables on its input's first.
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

import { unnamedLandsOn } from '../../../adapters/node/autkViews';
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

/** Another map's pick of the row *row* of its table `lots`, which names that table. */
const mapPicks = (row: number) => ({
  nodeId: 'map', details: { autk_selection: { type: 'POINT', data: [row], priority: 1, source: 'AUTK_GRAMMAR', layerRef: 'lots' } }, priority: 1,
});

/** A node of *spec* fed the step's tables, drawn, that then receives *sent*, the chart's selection of row 2 alone unless a test says. */
async function receivesAPick(nodeId: string, spec: object, sent: object[] = chartPicks(2)) {
  const node = mountAutkNode(nodeId, undefined, { input: STEP });
  await node.run(spec);
  expect(node.lastOutput()).toEqual(expect.objectContaining({ code: 'success' }));
  await node.receive(sent);
}

/** The rows each table of the first run was asked to light, clears left out. */
const lit = () => mockRuns[0].highlights.filter(([, rows]) => rows.length > 0);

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

  test("guard: with no layer marked, it lights the input's first table where the map draws it, over another too", async () => {
    await receivesAPick('unnamed-first-on-top', { map: { layerRefs: [{ dataRef: 'views' }, { dataRef: 'lots' }] } });

    await waitFor(() => expect(lit()).toEqual([['lots', [2]]]));
  });

  test("a layer that holds none of the input's rows takes none, and no row of another table lights in its place", async () => {
    // The windows of the lots are drawn over the lots, and picked on. Another map's pick, which names the lots, still lights them.
    await receivesAPick('unnamed-windows', {
      compute: [{ type: 'windows', dataRef: 'lots', floors: 2, outputTableName: 'panes' }],
      map: { layerRefs: [{ dataRef: 'lots' }, { dataRef: 'panes', isPick: true }] },
    }, [mapPicks(4), ...chartPicks(2)]);

    await waitFor(() => expect(lit()).toEqual([['lots', [4]]]));
  });

  test("repro: a map and the plot beside it both light it in the table they share, and not in the ground under it", async () => {
    await receivesAPick('unnamed-two-views', {
      map: { layerRefs: [{ dataRef: 'lots' }, { dataRef: 'views', isPick: true }] },
      plot: { mark: 'table', dataRef: 'views', axis: ['place'] },
    });

    await waitFor(() => expect(mockRuns[0].highlights).toContainEqual(['views', [2]]));
    await waitFor(() => expect(mockRuns[0].plotSelections).toContainEqual(['views', [2]]));
    expect(mockRuns[0].highlights.filter(([table, lit]) => table === 'lots' && lit.length > 0)).toEqual([]);
  });

  test("guard: a node whose views show different tables takes it on its input's first", async () => {
    await receivesAPick('unnamed-apart', {
      map: { layerRefs: [{ dataRef: 'lots', isPick: true }, { dataRef: 'views' }] },
      plot: { mark: 'table', dataRef: 'views', axis: ['place'] },
    });

    await waitFor(() => expect(mockRuns[0].highlights).toContainEqual(['lots', [2]]));
    expect(mockRuns[0].highlights.filter(([table, lit]) => table === 'views' && lit.length > 0)).toEqual([]);
  });
});

describe('the input table it lands on', () => {
  /** The input's tables, the second in a workspace of its own, and `groups`, which a pass of the node wrote from the first. */
  const inputs = ['lots', 'east/views'];
  const rowsOf = (key: string) => (key === 'groups' ? 'lots' : key);
  const layer = (dataRef: string, more: object = {}) => ({ dataRef, ...more });
  const map = (...layerRefs: object[]) => ({ map: { layerRefs } });
  const PICKS = { isPick: true };

  test.each([
    ['the layer marked isPick, over the first one', { map: { workspace: 'east', layerRefs: [layer('roads'), layer('views', PICKS)] } }, 'east/views'],
    ['the input table whose rows the marked layer holds', map(layer('roads'), layer('groups', PICKS)), 'lots'],
    ['with none marked, the first of the input where the map draws it', map(layer('roads'), layer('lots')), 'lots'],
    ['with none marked, the first of the input where the map draws a table with its rows', map(layer('roads'), layer('groups')), 'lots'],
    ["with none marked and the first of the input not drawn, the map's first layer", { map: { workspace: 'east', layerRefs: [layer('views'), layer('roads')] } }, 'east/views'],
    ['none, for a marked layer the node loads or computes itself', map(layer('lots'), layer('roads', PICKS)), undefined],
    ['none, for a map with no layer', map(), undefined],
    ["a plot's table", { plot: { dataRef: 'groups' } }, 'lots'],
    ['none, for a plot of a table the node loads or computes itself', { plot: { dataRef: 'roads' } }, undefined],
    ['the table a map and the plot beside it share', { ...map({ dataRef: 'roads' }, layer('groups', PICKS)), plot: { dataRef: 'groups' } }, 'lots'],
    ['the table of two maps and a plot of a workspace', {
      map: [1, 2].map(() => ({ workspace: 'east', layerRefs: [layer('roads'), layer('views', PICKS)] })), plot: { workspace: 'east', dataRef: 'views' },
    }, 'east/views'],
    ["the input's first, where the views show different tables", { map: { workspace: 'east', layerRefs: [layer('views', PICKS)] }, plot: { dataRef: 'groups' } }, 'lots'],
    ["the input's first, in a node of several views of what it loads itself", { ...map(layer('roads', PICKS)), plot: { dataRef: 'roads' } }, 'lots'],
  ])('is %s', (_which, spec, lands) => {
    expect(unnamedLandsOn(spec, inputs, rowsOf)).toBe(lands);
  });
});
