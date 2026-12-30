/**
 * Measure Shade and Shade Casters, the nodes of the Shade package
 * (packages/curio.shade@1), as they ship: each document with its widgets'
 * values and its inputs' names written in, as the page writes them before a
 * run, over a block whose shade is worked out by hand
 * (fixtures/shade-by-hand.json).
 *
 * - Each hands on its one new table, after Python nodes, after Autark nodes of
 *   one layer, and after one Autark node of several, whose layers are named by
 *   their tags, straight from it or through a Data Pool, as example 06's are.
 *   Layers that come from a workspace are measured there, and the table goes on
 *   there, though neither document names one.
 * - Each word of Measure on measures what comes to the bottom circle in its own
 *   way, and each other widget changes what it says it does.
 * - Pinned to a dashboard, a node says nothing until a change runs it, and
 *   without WebGPU it says why it cannot.
 *
 * jsdom has no WebGPU: rays through the same triangles answer what the pass
 * asks of the graphics card (_support/shadeByRays), and the pass runs through
 * the autk-grammar build the app bundles. What a pass does with other
 * documents is autkShade.test.tsx's.
 */
import React from 'react';
import { act, render, renderHook } from '@testing-library/react';

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ProvenanceProvider', () => ({ useProvenanceContext: () => ({ nodeExecProv: jest.fn() }) }));
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => ({
    ...require('../../_support/autkComputeStandIns').grammarBuild(),
    ...require('../../_support/autkNodeMocks').autkGrammarModule,
  }),
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => require('../../_support/autkComputeStandIns').autkComputeModule, { virtual: true });
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });
jest.mock('@urban-toolkit/autk-map', () => require('../../_support/autkComputeStandIns').autkMapModule, { virtual: true });
jest.mock('@urban-toolkit/autk-plot', () => require('../../_support/autkComputeStandIns').autkPlotModule, { virtual: true });
// Neither document needs a database: a run that asks for one fails.
jest.mock('@urban-toolkit/autk-db', () => ({ DEFAULT_WORKSPACE_CRS: 'EPSG:3395', DEFAULT_WORKSPACE_NAME: 'autk' }), { virtual: true });

import fs from 'fs';
import path from 'path';
import { useAutkGrammarBehavior } from '../../../adapters/node/autkGrammarBehavior';
import useTableData from '../../../hook/useTableData';
import { normalizeFlowInput } from '../../../utils/flowOutputRef';
import { describeReferenceProblems, resolveReferences } from '../../../utils/references/codeReferences';
import { columnsOfPreview, readInputPreview } from '../../../utils/references/inputScope';
import { resetComputeStandIns } from '../../_support/autkComputeStandIns';
import { apiModule, flowDashboard, flowEdges, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { BY_HAND, ZONE, holds, sceneTable, typeOf, type SceneTable } from '../../_support/shadeScene';
import { REPO_ROOT } from '../../_support/workflowPaths';

const PACKAGE = path.join(REPO_ROOT, 'packages', 'curio.shade@1');
const { templates } = JSON.parse(fs.readFileSync(path.join(PACKAGE, 'manifest.json'), 'utf8'));
type Shipped = { document: string; widgets: any[] };
/** The node *id* of the package: its document as text, and its widgets. */
function shipped(id: string): Shipped {
  const { source, widgets } = templates.find((template: any) => template.id === id);
  return { document: fs.readFileSync(path.join(PACKAGE, source), 'utf8'), widgets };
}
const MEASURE = shipped('measure-shade');
const CASTERS = shipped('shade-casters');
/** The node *id* of the shipped example *file*, a Shade node with its document as the example writes it and its widgets as it sets them. */
function inExample(file: string, id: string): Shipped {
  const { dataflow } = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'docs', 'examples', file), 'utf8'));
  const { content, metadata } = dataflow.nodes.find((node: any) => node.id === id);
  return { document: content, widgets: metadata.widgets };
}

/** The table *name* of the block. The sun's rows have the columns Sun Steps gives beside those a pass reads. */
function tableOf(name: SceneTable, crs = ZONE) {
  const made = sceneTable(name, crs);
  if (name === 'sun') {
    for (const { properties } of made.features) {
      Object.assign(properties, { period: 'December solstice', month: 12, time: `2026-12-21T${properties.hour}:30:00Z` });
    }
  }
  return made;
}
type Layer = [named: string, of: SceneTable];
/**
 * What a circle brings: a table of a Python node, in *crs* when it says one, or the layers an Autark node hands on, from
 * *workspace* when it keeps them in one of their own, through a Data Pool when *pooled*.
 */
type Circle = { of: SceneTable; crs?: string } | { layers: Layer[]; pooled?: boolean; workspace?: string };
const layerOf = ([named, of]: Layer, workspace?: string) =>
  ({ dataType: 'geodataframe', data: tableOf(of), layerName: named, layerType: typeOf(of), ...(workspace ? { workspace } : {}) });

/** The input of a node of *circles*: each one's output as the sandbox keeps it, by its path. */
function bring(circles: Circle[]): any {
  const outputs = circles.map((circle) => {
    if ('of' in circle) return { dataType: 'geodataframe', data: tableOf(circle.of, circle.crs) };
    const layers = circle.layers.map((layer) => layerOf(layer, circle.workspace));
    return layers.length === 1 ? layers[0] : { dataType: 'dict', data: { dataType: 'outputs', data: layers } };
  });
  inputsByPath.current = Object.fromEntries(outputs.map((output, i) => [`art-${i}`, output]));
  return { dataType: 'outputs', data: outputs.map(({ dataType }, i) => ({ path: `art-${i}`, dataType })) };
}
const BLOCK: Circle[] = [{ of: 'city' }, { of: 'sun' }, { of: 'yards' }];

/** What a Data Pool fed *output* hands on, as the canvas holds it: its tabs, which travel in the page. */
async function throughAPool(output: any): Promise<any> {
  const outputCallback = jest.fn();
  const data = { nodeId: 'pool', input: output, outputCallback } as any;
  const { result } = renderHook(() => useTableData({ data }));
  await act(async () => { await result.current.processDataAsync(); });
  return normalizeFlowInput(outputCallback.mock.calls[0][1]);
}

/** The document of *node* as a run gets it over *input*, its widgets at *values*, and why it does not run, when it does not. */
async function filled({ document, widgets }: Shipped, input: any, values: Record<string, unknown> = {}) {
  const inputs = await Promise.all(input.data.map(async (value: any, slot: number) =>
    ({ slot, dataType: value.dataType, ...columnsOfPreview(await readInputPreview(value, true)) })));
  const set = widgets.map((widget) => (widget.name in values ? { ...widget, value: values[widget.name] } : widget));
  const { code, problems } = resolveReferences(document, { widgets: set, inputs, selections: [] } as any, 'json', 'autk-grammar');
  return { code, problem: problems.length > 0 ? describeReferenceProblems(problems) : null };
}

/** The node over *input*, *code* its document as written. */
function mount(input: any, code = '{}') {
  const outputCallback = jest.fn();
  const outputs: any[] = [];
  let apply: (spec: string) => Promise<void> = async () => { };
  const Probe: React.FC = () => {
    const [output, setOutput] = React.useState<any>({ code: '', content: '' });
    const behavior = useAutkGrammarBehavior(
      { nodeId: 'shade', input, defaultCode: code, outputCallback, interactionsCallback: jest.fn() } as any,
      { code, output, setOutput: (next: any) => { outputs.push(next); setOutput(next); }, setCode: jest.fn(), templateData: {} } as any,
    );
    apply = behavior.applyGrammar as (spec: string) => Promise<void>;
    return <>{behavior.contentComponent}</>;
  };
  const { container } = render(<Probe />);
  return {
    run: async (spec: string) => { await act(async () => { await apply(spec); }); },
    /** What the node says it did, and what its body reads. */
    said: () => outputs[outputs.length - 1],
    text: () => container.textContent ?? '',
    /** The tables it handed on, by name. */
    handed: (): Record<string, any> => {
      const output = outputCallback.mock.calls.map((call) => call[1]).pop();
      const tables = output == null ? [] : output.dataType === 'outputs' ? output.data : [output];
      return Object.fromEntries(tables.map((one: any) => [one.layerName, one]));
    },
  };
}
const rowsOf = (table: any): any[] => table.data.features.map((row: any) => row.properties);

/** Plays *node* over *circles*, its widgets at *values*: what it says, and the tables it hands on. */
async function play(node: Shipped, circles: Circle[], values: Record<string, unknown> = {}) {
  const input = bring(circles);
  for (const [at, circle] of circles.entries()) if ('pooled' in circle) input.data[at] = await throughAPool(input.data[at]);
  const { code, problem } = await filled(node, input, values);
  expect(problem).toBeNull();
  const played = mount(input);
  await played.run(code);
  return { said: played.said(), handed: played.handed() };
}

const INSIDE = { measure_on: 'inside', spacing: 2, measures: ['shade_minutes', 'longest_shade_minutes', 'sun_minutes', 'shade_share'] };

beforeEach(() => {
  resetAutkNodeMocks();
  resetComputeStandIns();
  // The preview of a table this small is the table.
  apiModule.fetchPreviewData.mockImplementation(async (at: string) => inputsByPath.current[at]);
  stubWebGpu();
});
afterEach(unstubWebGpu);

describe('Measure Shade, over the block', () => {
  test.each([
    ['Python nodes', BLOCK],
    ['Autark nodes of one layer each', [{ layers: [['table_osm_buildings', 'city']] }, { of: 'sun' }, { layers: [['area', 'yards']] }]],
    ['buildings in degrees and an area in World Mercator', [{ of: 'city', crs: 'EPSG:4326' }, { of: 'sun' }, { of: 'yards', crs: 'EPSG:3395' }]],
  ] as Array<[string, Circle[]]>)('hands on its one table, with the minutes by hand, after %s', async (_which, circles) => {
    const { said, handed } = await play(MEASURE, circles, INSIDE);
    expect(said).toEqual({ code: 'success', content: 'Computed 1 layer: shade (2 rows)' });
    expect(Object.keys(handed)).toEqual(['shade']);
    holds(rowsOf(handed.shade), BY_HAND.inside);
  });

  test('reads the layers of an Autark node of several by their tags, one node on two circles, and drops them all', async () => {
    const layers: Layer[] = [['buildings', 'city'], ['roads', 'street'], ['parks', 'yards']];
    const circles: Circle[] = [{ layers }, { of: 'sun' }, { layers }];
    // As it comes, it says which there are and what to do.
    expect((await filled(MEASURE, bring(circles), INSIDE)).problem).toContain('input_0 carries several layers (buildings, roads, parks). Drag one of its layer chips here.');
    const document = MEASURE.document.replace('"[!! input_0 !!]"', '"[!! input_0:buildings !!]"').replace('"[!! input_2 !!]"', '"[!! input_2:parks !!]"');
    const { handed } = await play({ ...MEASURE, document }, circles, INSIDE);
    expect(Object.keys(handed)).toEqual(['shade']);
    holds(rowsOf(handed.shade), BY_HAND.inside);
  });

  test("as example 06 writes it, reads the city's layers through a Data Pool, beside the sun, and drops them all", async () => {
    const layers: Layer[] = [['table_osm_parks', 'yards'], ['table_osm_roads', 'street'], ['table_osm_buildings', 'city']];
    const circles: Circle[] = [{ layers, pooled: true }, { of: 'sun' }];
    const { said, handed } = await play(inExample('06-back-bay-road-sunlight.json', 'whatif-baseline-compute'), circles, { ...INSIDE, measure_on: 'along' });
    expect(said).toEqual({ code: 'success', content: 'Computed 1 layer: shade (1 rows)' });
    expect(Object.keys(handed)).toEqual(['shade']);
    holds(rowsOf(handed.shade), BY_HAND.along);
  });

  test("as example 38 writes it, reads a city from the workspace its loader keeps it in, and hands its roads on there beside the layers a map draws", async () => {
    const layers: Layer[] = [['table_osm_parks', 'yards'], ['table_osm_roads', 'street'], ['table_osm_buildings', 'city'], ['place', 'eyes']];
    const { said, handed } = await play(
      inExample('38-autark-solstice-sun-two-cities.json', 'back-bay-shade'), [{ layers, workspace: 'boston' }, { of: 'sun' }], { ...INSIDE, measure_on: 'along' },
    );
    expect(said).toEqual({ code: 'success', content: 'Computed 3 layers: boston/table_osm_parks (2 rows), boston/table_osm_buildings (2 rows), boston/shade (1 rows)' });
    expect(Object.values(handed).map(({ layerName, workspace }) => [layerName, workspace]))
      .toEqual([['table_osm_parks', 'boston'], ['table_osm_buildings', 'boston'], ['shade', 'boston']]);
    holds(rowsOf(handed.shade), BY_HAND.along);
  });

  test.each([false, true])('measures layers that came from a workspace, which it does not name, and hands its one table on there; through a Data Pool: %s', async (pooled) => {
    const circles: Circle[] = [{ layers: [['table_osm_buildings', 'city']], workspace: 'boston', pooled }, { of: 'sun' }, { layers: [['area', 'yards']], workspace: 'boston', pooled }];
    const { said, handed } = await play(MEASURE, circles, INSIDE);
    expect(said).toEqual({ code: 'success', content: 'Computed 1 layer: boston/shade (2 rows)' });
    expect(Object.values(handed).map(({ layerName, workspace }) => [layerName, workspace])).toEqual([['shade', 'boston']]);
    holds(rowsOf(handed.shade), BY_HAND.inside);
  });

  test('as it comes gives a raster of the open ground, with a band for each of its two measures', async () => {
    const { said, handed } = await play(MEASURE, BLOCK, { spacing: 2 });
    expect(said).toEqual({ code: 'success', content: 'Computed 1 layer: shade (800 cells)' });
    expect(handed.shade.dataType).toBe('raster');
    expect(rowsOf(handed.shade)[0].bands.map(({ label }: any) => label)).toEqual(['shade_minutes', 'shade_share']);
  });

  test.each([
    ['along', 'street', { spacing: 2 }, BY_HAND.along],
    // Facing up at the height of an eye, nothing stands between them and the sun.
    ['points', 'eyes', {}, BY_HAND.points.map(({ name }: any) => ({ name, shade_minutes: 0, sun_minutes: 120, shade_share: 0 }))],
    ['surfaces', 'city', { spacing: 5 }, BY_HAND.surfaces],
  ] as Array<[string, SceneTable, object, any[]]>)('measures on %s', async (measure_on, of, values, wanted) => {
    const { handed } = await play(MEASURE, [{ of: 'city' }, { of: 'sun' }, { of }], { ...INSIDE, ...values, measure_on });
    holds(rowsOf(handed.shade), wanted);
  });

  test.each([
    ['along', 'street', 'polylines'], ['points', 'eyes', 'points'], ['inside', 'yards', 'polygons'], ['surfaces', 'city', 'buildings'],
  ] as Array<[string, SceneTable, string]>)('set to %s, hands on the table %s of a Python node, which names no layer type, as %s, which a map draws', async (measure_on, of, type) => {
    const { handed } = await play(MEASURE, [{ of: 'city' }, { of: 'sun' }, { of }], { ...INSIDE, measure_on });
    expect(handed.shade.layerType).toBe(type);
  });

  test('gives a row with no shape for each step, and one with its shape where all steps are of one day or month', async () => {
    const { handed: { shade } } = await play(MEASURE, BLOCK, { ...INSIDE, by: 'time' });
    holds(rowsOf(shade), BY_HAND.by_hour.map(({ hour, ...row }: any) => ({ ...row, time: `2026-12-21T${hour}:30:00Z` })));
    expect(shade.data.features.map((row: any) => row.geometry)).toEqual(Array(6).fill(null));
    for (const by of ['day', 'month']) {
      const { handed } = await play(MEASURE, BLOCK, { ...INSIDE, by });
      holds(rowsOf(handed.shade), BY_HAND.inside);
      expect(handed.shade.data.features.map((row: any) => row.geometry)).toEqual(tableOf('yards').features.map((row) => row.geometry));
    }
  });

  test('makes the buildings taller, counts close suns as one, and gives the measures that are ticked alone', async () => {
    // Twice as tall, the tower shades 20 of the yard's 40 meters across, right through it, for the hour and for the half hour.
    const taller = await play(MEASURE, BLOCK, { ...INSIDE, height_factor: 2 });
    expect(rowsOf(taller.handed.shade)[0].shade_minutes).toBeCloseTo(45, 6);
    const { handed: { shade } } = await play(MEASURE, BLOCK, { ...INSIDE, measures: ['sun_minutes'], as_one: 0 });
    expect(rowsOf(shade).map(({ sun_tolerance }) => sun_tolerance)).toEqual([0, 0]);
    expect(Object.keys(rowsOf(shade)[0].compute)).toEqual(['sun_minutes', 'open_ground', 'sun_tolerance']);
  });

  test('takes buildings with no ids once the column of ids is left empty', async () => {
    const input = bring(BLOCK);
    for (const row of inputsByPath.current['art-0'].data.features) delete row.properties.building_id;
    const ran = async (id_column: string) => {
      const node = mount(input);
      await node.run((await filled(MEASURE, input, { ...INSIDE, id_column })).code);
      return node;
    };
    expect((await ran('building_id')).said().content).toContain('2 of the 2 rows of "input_0" have no "building_id"');
    holds(rowsOf((await ran('')).handed().shade), BY_HAND.inside);
  });
});

describe('Shade Casters, over the block', () => {
  // No place stands behind both buildings, so the nearest alone gives the same.
  test.each(['overlap', 'nearest'])('hands on a row for each building that shades the yards, the most first: %s', async (credit) => {
    const { said, handed } = await play(CASTERS, BLOCK, { spacing: 2, credit });
    expect(said).toEqual({ code: 'success', content: 'Computed 1 layer: casters (2 rows)' });
    expect(Object.keys(handed)).toEqual(['casters']);
    holds(rowsOf(handed.casters), BY_HAND.casters);
  });

  test('says that it needs a column of ids', async () => {
    const { said, handed } = await play(CASTERS, BLOCK, { spacing: 2, id_column: '' });
    expect(said).toEqual({ code: 'error', content: 'Compute failed: casters: Shade pass "casters": aggregation "casters" gives a row for each building: set objectIdProperty.' });
    expect(handed).toEqual({});
  });
});

test('pinned to a dashboard, it says nothing until a change runs it, and why it cannot without WebGPU', async () => {
  flowDashboard.on = true;
  flowEdges.current = ['in', 'in_1', 'in_2'].map((targetHandle) => ({ id: targetHandle, source: 'above', target: 'shade', sourceHandle: 'out', targetHandle }));
  const input = bring(BLOCK);
  const tile = mount(input, MEASURE.document);
  expect(tile.text()).toBe('');
  const { code } = await filled(MEASURE, input, INSIDE);
  await tile.run(code);
  expect(tile.text()).toContain('Computed 1 layer: shade (2 rows)');
  unstubWebGpu();
  await tile.run(code);
  expect(tile.said().code).toBe('error');
  expect(tile.text()).toContain('WebGPU');
});
