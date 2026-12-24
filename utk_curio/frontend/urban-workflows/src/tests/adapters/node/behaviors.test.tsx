import React from 'react';
import { renderHook, render, act, waitFor } from '@testing-library/react';
import type { NodeBehaviorHook, NodeBehaviorData, UseNodeStateReturn, NodeBehaviorResult, NodeDescriptor } from '../../../registry/types';

jest.setTimeout(15000);

jest.mock('../../../hook/useVega', () => ({
  useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));

jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({
    nodeExecProv: jest.fn(),
    provenanceGraphNodes: {},
    provenanceGraphNodesRef: { current: {} },
    selectedParentExecRef: { current: {} },
    setSelectedExec: jest.fn(),
    loadNodeProvenance: jest.fn(),
    getAllNodeProvenance: jest.fn(() => ({})),
  }),
}));

// The edges and exec statuses a grammar node reads its input state from
// (hook/useGrammarInputState); settable per test, reset in afterEach.
let mockFlowEdges: any[] = [];
let mockNodeExecStatus: Record<string, string> = {};
const mockSignalNodeExecDone = jest.fn();
const mockPlayNodesUpTo = jest.fn();
let mockIsRunActive = false;
// A dashboard's page: a viewer's run going (serverRunActive), or why it stopped,
// and how far each step's downloads on first use have come, by node.
let mockDashboard: {
  dashboardOn?: boolean; serverRunActive?: boolean; dashboardStopped?: string | null;
  dashboardDownloads?: Record<string, string>;
} = {};
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({
    workflowNameRef: { current: 'test-workflow' },
    edges: mockFlowEdges,
    nodeExecStatus: mockNodeExecStatus,
    signalNodeExecDone: mockSignalNodeExecDone,
    playNodesUpTo: mockPlayNodesUpTo,
    isRunActive: mockIsRunActive,
    ...mockDashboard,
  }),
}));

// jsdom has no URL.createObjectURL; the export tests only need to know it was asked.
jest.mock('../../../services/packages/packagesBlobTransport', () => ({
  ...jest.requireActual('../../../services/packages/packagesBlobTransport'),
  triggerBlobDownload: jest.fn(),
}));

jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));

jest.mock('../../../services/api', () => ({
  fetchData: jest.fn().mockResolvedValue({ data: {}, dataType: 'dataframe' }),
  fetchPreviewData: jest.fn().mockResolvedValue({ data: {}, dataType: 'dataframe' }),
  fetchRaster: jest.fn(),
}));

jest.mock('../../../components/editing/OutputContent', () => {
  const mockReact = require('react');
  return { __esModule: true, default: () => mockReact.createElement('div', null, 'output') };
});

// `useEdges()` is settable per test so a test can wire a node's input
// circles. Defaults to [] for every other behavior test; reset in afterEach.
let mockEdges: any[] = [];
let mockNodes: Record<string, any> = {};
jest.mock('reactflow', () => ({
  Position: { Left: 'left', Right: 'right', Top: 'top', Bottom: 'bottom' },
  useStoreApi: () => ({
    subscribe: jest.fn().mockReturnValue(jest.fn()),
    getState: () => ({ edges: [] }),
  }),
  useEdges: () => mockEdges,
  useReactFlow: () => ({ getNode: (id: string) => mockNodes[id] }),
}));

jest.mock('../../../providers/StarterProvider', () => ({
  useStarterContext: () => ({ templates: [] }),
}));

jest.mock('../../../utils/parsing', () => ({
  // The real geometry-name resolver: the Vega fill depends on it, and a stub
  // returning undefined would make every geo case below silently fall back.
  activeGeometryName: jest.requireActual('../../../utils/parsing').activeGeometryName,
  // The real reader of a GeoDataFrame's rows with their geometry, as the
  // chart's draw hands them to normalizeGeoSpec.
  parseGeoDataframeWithGeometry: jest.requireActual('../../../utils/parsing').parseGeoDataframeWithGeometry,
  shortenString: (s: string) => s,
}));

jest.mock('../../../utils/formatters', () => ({
  formatDate: () => '2026-01-01',
  mapTypes: (t: any) => t,
}));

jest.mock('@urban-toolkit/autk-grammar', () => ({
  // autk-grammar's arrangeViews, which places each view's pane.
  arrangeViews: require('../../_support/autkArrangeViews').arrangeViews,
  AutkGrammar: jest.fn().mockImplementation(() => ({ run: jest.fn().mockResolvedValue(undefined), data: {} })),
  // The grammar's applyCamera, which the node turns a framed map by when the
  // map's entry writes a camera (adapters/node/autkMapView).
  applyCamera: (...a: any[]) => mockApplyCamera(...a),
}), { virtual: true });
const mockApplyCamera = jest.fn();

// In-browser AutkDb fallback (loadSpecLayers). Mockable per test so the
// "backend fails → fall back to browser" path can be exercised. `mock`-prefixed
// names are the only out-of-scope refs jest.mock's hoisted factory may capture.
const mockAutkDbLoadOsm = jest.fn().mockResolvedValue(undefined);
// Declared with a rest parameter so the forwarding wrapper below
// (`(...a: any[]) => mockAutkDbGetLayersMetadata(...a)`) can spread into it.
const mockAutkDbGetLayersMetadata = jest.fn(
  (..._a: unknown[]) => [] as Array<{ name: string; type?: string }>,
);
const mockAutkDbSpatialQuery = jest.fn((..._a: unknown[]) => Promise.resolve(undefined));
// Overridable per test for the same reason: dev/136 reads the feature count
// off what the fallback loaded, so a test about a SUCCESSFUL fallback has to
// give it something to have loaded.
const mockAutkDbGetLayer = jest.fn(
  (..._a: unknown[]) => Promise.resolve({ type: 'FeatureCollection', features: [] as any[] }),
);
// A raster on the input is loaded into the grammar's database this way.
const mockAutkDbLoadGeoTiff = jest.fn((..._a: unknown[]) => Promise.resolve({ type: 'raster' }));
// What it is read back as: its own extent, one feature with no geometry.
const mockAutkDbGetRaster = jest.fn((..._a: unknown[]) => Promise.resolve({
  type: 'FeatureCollection',
  bbox: [-9785700, 5106000, -9781700, 5110000],
  features: [{ type: 'Feature', geometry: null, properties: { rasterResX: 40, rasterResY: 30 } }],
}));
jest.mock('@urban-toolkit/autk-db', () => ({
  AutkDb: jest.fn().mockImplementation(() => {
    // The raster tables loadGeoTiff made, which autk-db 5's getLayer answers
    // with the database's own getRaster.
    const rasters = new Set<string>();
    return {
      init: jest.fn().mockResolvedValue(undefined),
      // The default workspace, which autk-grammar's data adapter enters.
      getCurrentWorkspace: () => 'autk',
      setWorkspace: jest.fn().mockResolvedValue(undefined),
      loadGeoTiff: (...a: any[]) => {
        rasters.add(a[0]?.outputTableName);
        return mockAutkDbLoadGeoTiff(...a);
      },
      getRaster: (...a: any[]) => mockAutkDbGetRaster(...a),
      loadOsm: (...a: any[]) => mockAutkDbLoadOsm(...a),
      loadGeojson: jest.fn().mockResolvedValue(undefined),
      loadCsv: jest.fn().mockResolvedValue(undefined),
      loadJson: jest.fn().mockResolvedValue(undefined),
      spatialQuery: (...a: any[]) => mockAutkDbSpatialQuery(...a),
      getLayersMetadata: (...a: any[]) => mockAutkDbGetLayersMetadata(...a),
      getLayer(...a: any[]): Promise<any> {
        return rasters.has(a[0]) ? this.getRaster(a[0]) : mockAutkDbGetLayer(...a);
      },
    };
  }),
  DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
  DEFAULT_WORKSPACE_NAME: 'autk',
}), { virtual: true });

import { useCodeNodeBehavior } from '../../../adapters/node/codeNodeBehavior';
import { useVegaBehavior } from '../../../adapters/node/vegaBehavior';
import { useSimpleVisBehavior } from '../../../adapters/node/simpleVisBehavior';
import { standardInOut, withInputCircles } from '../../../adapters/node/handleHelpers';
import { useDataPoolBehavior } from '../../../adapters/node/dataPoolBehavior';
import { useAutkGrammarBehavior, requestedLayerTables, SANDBOX_BACKEND_URL_TOKEN, classifyAutkSpec, classifyAutkSpecString } from '../../../adapters/node/autkGrammarBehavior';
import { describeAutkRun } from '../../../adapters/node/autkRunDescriptions';
import { __resetWebGpuSupportCache } from '../../../utils/webgpuSupport';
import { markSelectionEcho } from '../../../utils/selectionEcho';
import { PLAYER_SELECT, latestSelect, playedRange, playerSelect } from '../../../utils/playerSelection';
import { clearPackageNodes, registerNode } from '../../../registry/nodeRegistry';
import { parseGeoDataframeWithGeometry } from '../../../utils/parsing';
import { normalizeGeoSpec } from '../../../utils/vegaGeoSpec';
import { METRES_PER_LEVEL, deriveBuildingHeight } from '../../../utils/buildingHeight';
import { withFitBounds } from '../../_support/autkMapFit';

function makeMockData(overrides: Partial<NodeBehaviorData> = {}): NodeBehaviorData {
  return {
    nodeId: 'node-1',
    // Real versioned dispatcher id, as the palette/loadTrill produce since the
    // curio.builtin@1 pack — invented unversioned strings masked dev/64.
    nodeType: 'curio.builtin/data-loading@1',
    outputCallback: jest.fn(),
    propagationCallback: jest.fn(),
    interactionsCallback: jest.fn(),
    input: '',
    ...overrides,
  };
}

function makeMockNodeState(overrides: Partial<UseNodeStateReturn> = {}): UseNodeStateReturn {
  return {
    output: { code: '', content: '', outputType: '' },
    setOutput: jest.fn(),
    code: '',
    setCode: jest.fn(),
    sendCode: undefined,
    templateData: {},
    setTemplateData: jest.fn(),
    newTemplateFlag: false,
    showDescriptionModal: false,
    user: undefined,
    setTemplateConfig: jest.fn(),
    promptModal: jest.fn(),
    closeModal: jest.fn(),
    promptDescription: jest.fn(),
    closeDescription: jest.fn(),
    updateTemplate: jest.fn(),
    setSendCodeCallback: jest.fn(),
    ...overrides,
  } as unknown as UseNodeStateReturn;
}

const BEHAVIOR_RESULT_KEYS: (keyof NodeBehaviorResult)[] = [
  'applyGrammar',
  'customWidgetsCallback',
  'defaultValueOverride',
  'sendCodeOverride',
  'setSendCodeCallbackOverride',
  'untilHandedOn',
  'choosingStarter',
  'showLoading',
  'contentComponent',
  'viewRows',
  'drawsAlone',
  'controlsComponent',
  'ownWidgets',
  'setOutputCallbackOverride',
  'outputOverride',
  'outputIdOverride',
  'disablePlay',
  'dynamicHandles',
  'handlesOverride',
];

function assertValidBehaviorResult(result: NodeBehaviorResult) {
  for (const key of Object.keys(result)) {
    expect(BEHAVIOR_RESULT_KEYS).toContain(key);
  }
}

/**
 * The calls an Autark node made to its JavaScript interpreter (*interpretCode*)
 * to load its data section in the sandbox: each but the one that keeps what a
 * node that draws and also loads hands on (`const __wrapper = ...`,
 * autkLayerMaterialize `persistLayersToBackend`).
 */
function loadsSent(interpretCode: jest.Mock): any[][] {
  return interpretCode.mock.calls.filter((call) => !String(call[1]).startsWith('const __wrapper = '));
}

async function callBehavior(
  hook: NodeBehaviorHook,
  data?: Partial<NodeBehaviorData>,
  nodeState?: Partial<UseNodeStateReturn>,
) {
  const stableData = makeMockData(data);
  const stableNodeState = makeMockNodeState(nodeState);
  let hookResult: { current: NodeBehaviorResult };
  await act(async () => {
    const rendered = renderHook(() =>
      hook(stableData, stableNodeState),
    );
    hookResult = rendered.result;
  });
  return hookResult!;
}

describe('Behavior hooks — NodeBehaviorHook contract conformance', () => {
  describe('useCodeNodeBehavior', () => {
    test('returns empty behavior (output is inline in CodeEditor)', async () => {
      const result = await callBehavior(useCodeNodeBehavior);
      assertValidBehaviorResult(result.current);
      expect(result.current.contentComponent).toBeUndefined();
    });
  });

  describe('useVegaBehavior', () => {
    test('text typed into a fresh chart is not overwritten when its first input arrives', async () => {
      const result = await callBehavior(
        useVegaBehavior,
        { input: { dataType: 'dataframe', data: { a: [1, 2] } } } as any,
        { code: '{"mark": "line"}' } as any,
      );
      await act(async () => {});
      expect(result.current.defaultValueOverride).toBeUndefined();
    });

    test('returns applyGrammar', async () => {
      const result = await callBehavior(useVegaBehavior);
      assertValidBehaviorResult(result.current);
      expect(typeof result.current.applyGrammar).toBe('function');
    });

    // ── default spec on connect ──────────────────────────────────────────
    //
    // The safety property throughout: a default is only ever offered into an
    // empty buffer. A wrong default the user has to notice and undo is worse
    // than no default at all.

    const geoInput = {
      dataType: 'geodataframe',
      data: {
        type: 'FeatureCollection',
        geometry_name: 'geometry',
        schema: { zip: 'str', pop: 'int64', geometry: 'geometry' },
        features: [{ properties: { zip: '60601', pop: 1 }, geometry: null }],
      },
    } as any;

    const frameInput = {
      dataType: 'dataframe',
      data: { zone: ['N', 'S'], pop: [1, 2] },
      schema: { zone: 'str', pop: 'int64' },
    } as any;

    test('an empty buffer plus an arriving input populates', async () => {
      const result = await callBehavior(useVegaBehavior, { input: geoInput });

      const spec = JSON.parse(result.current.defaultValueOverride as string);
      expect(spec.mark).toBe('geoshape');
      expect(spec.encoding.shape).toEqual({ field: 'geometry', type: 'geojson' });
      // A starter, which the dataflow's doc does not take as the chart's spec.
      expect(result.current.defaultValueIsStarter).toBe(true);
    });

    test('an artifact input is classified from the preview envelope, geometry included', async () => {
      // What the app actually hands a downstream node is an artifact reference,
      // never the data (normalizeFlowInput). The preview fetched for it is
      // parseOutput's envelope, with the dtypes BESIDE the FeatureCollection.
      // Reading them off the FeatureCollection, which has none, left the
      // classifier with the feature properties, where the geometry column never
      // appears, and a GeoDataFrame of string attributes became a bar of counts.
      const { fetchPreviewData } = require('../../../services/api');
      (fetchPreviewData as jest.Mock).mockResolvedValueOnce({
        dataType: 'geodataframe',
        data: {
          type: 'FeatureCollection',
          geometry_name: 'geometry',
          features: Array.from({ length: 12 }, (_, i) => ({
            type: 'Feature',
            properties: { zip: String(60600 + (i % 11)), shape_area: String(i) },
            geometry: null,
          })),
        },
        schema: { zip: 'str', shape_area: 'str', geometry: 'geometry' },
        filename: 'artifact-1',
        preview: true,
      });

      const result = await callBehavior(useVegaBehavior, {
        input: { path: 'artifact-1', dataType: 'geodataframe' } as any,
      });

      expect(fetchPreviewData).toHaveBeenCalledWith('artifact-1');
      await waitFor(() => expect(result.current.defaultValueOverride).toBeDefined());
      const spec = JSON.parse(result.current.defaultValueOverride as string);
      expect(spec.mark).toBe('geoshape');
      expect(spec.encoding.shape).toEqual({ field: 'geometry', type: 'geojson' });
    });

    // A starter map is drawn in the projection the chart's draw would give it
    // (utils/vegaGeoSpec): mercator for lon/lat, identity for a projected CRS,
    // whose metres mercator draws as NaN paths, so the map would start blank.

    /** Three squares of *size* in a row from *corner*, in *epsg*, as /get-preview
     * sends a GeoDataFrame's preview. New geometry on every call, since
     * normalizeGeoSpec rewinds lon/lat rings in place. */
    const previewIn = (epsg: number, corner: [number, number], size: number) => ({
      dataType: 'geodataframe',
      data: {
        type: 'FeatureCollection',
        geometry_name: 'geometry',
        crs: { type: 'name', properties: { name: `urn:ogc:def:crs:EPSG::${epsg}` } },
        features: [0, 1, 2].map((i) => {
          const [x, y] = [corner[0] + 2 * i * size, corner[1]];
          return {
            type: 'Feature',
            properties: { zip: `6060${i}`, pop: 10 * (i + 1) },
            geometry: {
              type: 'Polygon',
              coordinates: [[[x, y], [x, y + size], [x + size, y + size], [x + size, y], [x, y]]],
            },
          };
        }),
      },
      schema: { zip: 'str', pop: 'int64', geometry: 'geometry' },
      filename: `artifact-epsg-${epsg}`,
      preview: true,
    });

    /** The projection the chart's draw gives a map of *preview*: its rows
     * and CRS, read as the draw reads them, through normalizeGeoSpec. */
    const drawnProjection = (preview: ReturnType<typeof previewIn>) => {
      const { values, geometryName, crsName } = parseGeoDataframeWithGeometry(preview.data, true);
      const spec: any = { mark: 'geoshape' };
      normalizeGeoSpec(spec, values, { geometryName, crsName });
      return spec.projection;
    };

    /** The spec the starter writes when an artifact with *preview* arrives. */
    const starterFor = async (preview: ReturnType<typeof previewIn>) => {
      const { fetchPreviewData } = require('../../../services/api');
      (fetchPreviewData as jest.Mock).mockResolvedValueOnce(preview);
      const result = await callBehavior(useVegaBehavior, {
        input: { path: preview.filename, dataType: 'geodataframe' } as any,
      });
      expect(fetchPreviewData).toHaveBeenCalledWith(preview.filename);
      await waitFor(() => expect(result.current.defaultValueOverride).toBeDefined());
      return JSON.parse(result.current.defaultValueOverride as string);
    };

    test('a GeoDataFrame in a projected CRS starts as a map in the projection its draw gives it, not mercator', async () => {
      // EPSG:3395 metres around the Chicago Loop.
      const loop = () => previewIn(3395, [-9752000, 5137000], 300);

      const spec = await starterFor(loop());

      expect(spec.mark).toBe('geoshape');
      expect(drawnProjection(loop())).toEqual({ type: 'identity', reflectY: true });
      expect(spec.projection).toEqual(drawnProjection(loop()));
    });

    test('a GeoDataFrame in lon/lat keeps its mercator starter', async () => {
      const loop = () => previewIn(4326, [-87.63, 41.88], 0.003);

      const spec = await starterFor(loop());

      expect(spec.mark).toBe('geoshape');
      expect(spec.projection).toEqual({ type: 'mercator' });
      expect(spec.projection).toEqual(drawnProjection(loop()));
    });

    test('an inline FeatureCollection with no geometry_name still starts as a map', async () => {
      // Spatial Join hands its consumer plain GeoJSON, inline and undeclared.
      const result = await callBehavior(useVegaBehavior, {
        input: {
          dataType: 'geodataframe',
          data: {
            type: 'FeatureCollection',
            features: [{ type: 'Feature', properties: { zip: '60601' }, geometry: { type: 'Point', coordinates: [0, 0] } }],
          },
        } as any,
      });

      await waitFor(() => expect(result.current.defaultValueOverride).toBeDefined());
      const spec = JSON.parse(result.current.defaultValueOverride as string);
      expect(spec.mark).toBe('geoshape');
      expect(spec.encoding.shape).toEqual({ field: 'geometry', type: 'geojson' });
    });

    test('a plain DataFrame gets a chart from the ladder, not a map', async () => {
      const result = await callBehavior(useVegaBehavior, { input: frameInput });

      const spec = JSON.parse(result.current.defaultValueOverride as string);
      expect(spec.mark).toBe('bar');
      expect(spec.encoding.x.field).toBe('zone');
    });

    test('a non-empty buffer is never touched', async () => {
      // The whole safety property.
      const result = await callBehavior(
        useVegaBehavior,
        { input: geoInput, defaultCode: '{"mark": "bar"}' },
      );

      expect(result.current.defaultValueOverride).toBeUndefined();
      expect(result.current.defaultValueIsStarter).toBeUndefined();
    });

    test('no input leaves the buffer empty', async () => {
      // An edge alone carries no schema, so there is nothing to fill from.
      const result = await callBehavior(useVegaBehavior, { input: '' as any });

      expect(result.current.defaultValueOverride).toBeUndefined();
    });

    test('an input with nothing chartable in it fills nothing', async () => {
      const result = await callBehavior(useVegaBehavior, {
        input: { dataType: 'dataframe', data: {}, schema: {} } as any,
      });

      expect(result.current.defaultValueOverride).toBeUndefined();
    });
  });

  describe('useSimpleVisBehavior', () => {
    test('renders table for tabular input', async () => {
      const result = await callBehavior(useSimpleVisBehavior, {
        input: { dataType: 'dataframe', data: {} } as any,
      });
      assertValidBehaviorResult(result.current);
      expect(result.current.contentComponent).toBeDefined();
      expect(typeof result.current.setSendCodeCallbackOverride).toBe('function');
    });

    test('renders image grid for image DataFrame input', async () => {
      const result = await callBehavior(useSimpleVisBehavior, {
        input: { dataType: 'dataframe', data: { image_id: {}, image_content: {} } } as any,
      });
      assertValidBehaviorResult(result.current);
      expect(result.current.contentComponent).toBeDefined();
      expect(typeof result.current.setSendCodeCallbackOverride).toBe('function');
    });

    test('explains itself instead of rendering nothing (text/value mode)', async () => {
      // It used to return `undefined` here, so UniversalNode rendered an empty
      // box and a node with an unshowable payload looked identical to a broken
      // one (#224). Every branch now requires actual content, and the fallback
      // says which kind of empty this is.
      const result = await callBehavior(useSimpleVisBehavior, {
        input: { dataType: 'value', data: 42 } as any,
      });
      assertValidBehaviorResult(result.current);
      expect(result.current.contentComponent).toBeDefined();
      expect(typeof result.current.setSendCodeCallbackOverride).toBe('function');
    });

    test('shows a list as its values, not the envelope around each one (#516)', async () => {
      // js-computation's `[1, 2, 3].map(x => x * 2)`, as the sandbox returns it.
      const result = await callBehavior(useSimpleVisBehavior, {
        input: {
          dataType: 'list',
          data: [2, 4, 6].map((n) => ({ data: n, dataType: 'int' })),
        } as any,
      });
      const { container } = render(<>{result.current.contentComponent}</>);
      const text = container.textContent ?? '';
      expect(text).toContain('[\n  2,\n  4,\n  6\n]');
      expect(text).not.toContain('dataType');
    });

    describe('on a dashboard, with nothing in yet', () => {
      afterEach(() => {
        mockEdges = [];
        mockDashboard = {};
      });
      const WIRED = [{ id: 'e1', source: 'average', target: 'node-1' }];

      test('says it is computing while a viewer\'s run makes its rows, not which node to run', async () => {
        mockEdges = WIRED;
        mockDashboard = { dashboardOn: true, serverRunActive: true };
        const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
        const { container } = render(<>{result.current.contentComponent}</>);
        expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-running');
        expect(container.textContent).toContain('Computing...');
        expect(container.textContent).toContain('Results will be shown here once they are ready.');
        expect(container.textContent).not.toContain('Run the node');
      });

      test('while a step above it downloads on its first use, it says how far on a line under Computing...', async () => {
        // The node that downloads, two steps up, is hidden on the dashboard:
        // the tile says what that node says, and still names no node to run.
        const MESSAGE = 'Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)';
        mockEdges = WIRED;
        mockFlowEdges = [{ id: 'e0', source: 'sam3', target: 'average' }, ...WIRED];
        mockDashboard = { dashboardOn: true, serverRunActive: true, dashboardDownloads: { sam3: MESSAGE } };
        try {
          const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
          const { container } = render(<>{result.current.contentComponent}</>);
          expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-running');
          const lines = Array.from(container.querySelectorAll('[data-curio-node-empty] span')).map((span) => span.textContent);
          expect(lines).toEqual(['Computing...', MESSAGE, 'Results will be shown here once they are ready.']);
          expect(container.textContent).not.toContain('Run the node');
        } finally {
          mockFlowEdges = [];
        }
      });

      test('says why the run stopped before it, as the page tells it', async () => {
        mockEdges = WIRED;
        mockDashboard = { dashboardOn: true, dashboardStopped: '"Cast sun rays on the GPU" could not run in this browser.' };
        const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
        const { container } = render(<>{result.current.contentComponent}</>);
        expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-stopped');
        expect(container.textContent).toContain('"Cast sun rays on the GPU" could not run in this browser.');
      });

      test('on the canvas a run going on changes nothing: it still says to run the node feeding it', async () => {
        mockEdges = WIRED;
        mockDashboard = { dashboardOn: false, serverRunActive: true };
        const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
        const { container } = render(<>{result.current.contentComponent}</>);
        expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-not-run');
      });

      test('on the canvas, when the node feeding it failed, it says so, as the Data Pool does (#347)', async () => {
        // It said "Run the node feeding this one": the node the user just
        // watched fail (owner, 10-25).
        mockEdges = WIRED;
        mockFlowEdges = WIRED;
        mockNodeExecStatus = { average: 'errored' };
        try {
          const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
          const { container } = render(<>{result.current.contentComponent}</>);
          expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-errored');
          expect(container.textContent).toContain('The node feeding this one failed. Open it to see the error.');
          expect(container.textContent).not.toContain('Run the node feeding this one');
        } finally {
          mockFlowEdges = [];
          mockNodeExecStatus = {};
        }
      });

      test('on a dashboard, when the node feeding it failed, it says a step failed, with no node to open', async () => {
        mockEdges = WIRED;
        mockFlowEdges = WIRED;
        mockNodeExecStatus = { average: 'errored' };
        mockDashboard = { dashboardOn: true };
        try {
          const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
          const { container } = render(<>{result.current.contentComponent}</>);
          expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-stopped');
          expect(container.textContent).toContain('No results');
          expect(container.textContent).toContain('A step before this one failed.');
          expect(container.textContent).not.toContain('Open it');
        } finally {
          mockFlowEdges = [];
          mockNodeExecStatus = {};
        }
      });

      test('with no run going yet and nothing in, it says computing, not which node to run', async () => {
        // As the page opens, before its run starts or its saved rows land: on
        // dev (10-25) a visitor read "Run the node feeding this one" for 170 ms.
        mockEdges = WIRED;
        mockDashboard = { dashboardOn: true };
        const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
        const { container } = render(<>{result.current.contentComponent}</>);
        expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-running');
        expect(container.textContent).toContain('Computing...');
        expect(container.textContent).not.toContain('Run the node');
      });

      test('when the run ended at a step that failed, it names the step, with no node to open', async () => {
        // The run's stop says which step failed (useDashboardRun): Simple View
        // reads no upstream failure of its own.
        mockEdges = WIRED;
        mockDashboard = { dashboardOn: true, dashboardStopped: '"Load parcels" failed.' };
        const result = await callBehavior(useSimpleVisBehavior, { input: '' } as any);
        const { container } = render(<>{result.current.contentComponent}</>);
        expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-stopped');
        expect(container.textContent).toContain('No results');
        expect(container.textContent).toContain('"Load parcels" failed.');
        expect(container.textContent).not.toContain('Open it');
      });
    });

    describe('while it reads the rows of an input that just arrived', () => {
      afterEach(() => {
        mockEdges = [];
      });

      test('says it is computing until the rows are in, then shows them, never that the input is not a table', async () => {
        // On a dashboard the table read "Nothing to display" for about a second
        // between "Computing..." and its rows (10-25): the input names its
        // artifact before its rows are read.
        mockEdges = [{ id: 'e1', source: 'average', target: 'node-1' }];
        const api = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        let deliver: (value: unknown) => void = () => {};
        api.fetchData.mockImplementationOnce(() => new Promise((resolve) => { deliver = resolve; }));
        const nodeState = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ data }) => useSimpleVisBehavior(data, nodeState),
          { initialProps: { data: makeMockData({ input: '' }) } },
        );

        await act(async () => {
          rerender({ data: makeMockData({ input: { path: 'average-7', dataType: 'dataframe' } as any }) });
        });
        const reading = render(<>{result.current.contentComponent}</>);
        expect(reading.container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-running');
        expect(reading.container.textContent).toContain('Computing...');
        expect(reading.container.textContent).not.toContain('Nothing to display');
        reading.unmount();

        await act(async () => {
          deliver({ dataType: 'dataframe', data: { Selection: { 0: 'Dec 21' }, Shade: { 0: '40 min' } } });
        });
        const read = render(<>{result.current.contentComponent}</>);
        expect(read.container.querySelector('[data-curio-node-empty]')).toBeNull();
        expect(read.container.textContent).toContain('40 min');
      });

      test('the very render that brings the input already says it is computing', async () => {
        // Told by an effect after the render, the input's first render still
        // read "Nothing to display": 38 ms on dev (10-25).
        mockEdges = [{ id: 'e1', source: 'average', target: 'node-1' }];
        const api = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        let deliver: (value: unknown) => void = () => {};
        api.fetchData.mockImplementationOnce(() => new Promise((resolve) => { deliver = resolve; }));
        const nodeState = makeMockNodeState();
        const bodies: React.ReactNode[] = [];
        const { rerender } = renderHook(
          ({ data }) => {
            const behavior = useSimpleVisBehavior(data, nodeState);
            bodies.push(behavior.contentComponent);
            return behavior;
          },
          { initialProps: { data: makeMockData({ input: '' }) } },
        );
        const before = bodies.length;

        await act(async () => {
          rerender({ data: makeMockData({ input: { path: 'average-7', dataType: 'dataframe' } as any }) });
        });
        await act(async () => {
          deliver({ dataType: 'dataframe', data: { Selection: { 0: 'Dec 21' }, Shade: { 0: '40 min' } } });
        });

        // What each render from the input's arrival to its rows said.
        const said = bodies.slice(before).map((body) => {
          const shown = render(<>{body}</>);
          const reason = shown.container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty') ?? null;
          shown.unmount();
          return reason;
        });
        expect(said[0]).toBe('upstream-running');
        expect(said).not.toContain('not-tabular');
        expect(said[said.length - 1]).toBeNull();
      });
    });
  });

  // A node whose one input port takes several edges grows a circle per edge
  // (#662): UniversalNode replaces the template's `in` handle with them
  // (`withInputCircles`), unless the behavior replaces the handles itself.
  describe('growing nodes: input circles', () => {
    test('growing behaviors leave handlesOverride unset, so the node draws a circle per wired input plus a free one', async () => {
      for (const hook of [useCodeNodeBehavior, useVegaBehavior, useDataPoolBehavior, useSimpleVisBehavior]) {
        const result = await callBehavior(hook);
        assertValidBehaviorResult(result.current);
        // A handlesOverride would hide the circles (UniversalNode skips them).
        expect(result.current.handlesOverride).toBeUndefined();
      }
      // 4 wired circles + 1 free circle + 1 output handle.
      const handles = withInputCircles(standardInOut(), [0, 1, 2, 3], Infinity);
      expect(handles).toHaveLength(6);
      // The pass-through a fan-in goes through keeps its output state locally.
      const pool = await callBehavior(useDataPoolBehavior);
      expect(typeof pool.current.setOutputCallbackOverride).toBe('function');
    });

    test('input circles have their ids and positions, and stop at the template maximum', async () => {
      const handles = withInputCircles(standardInOut(), [0, 1, 2, 3], Infinity);

      const inputs = handles.slice(0, 5);
      inputs.forEach((h, i) => {
        // Circle 0 keeps the plain `in`, so a node with one input draws as before.
        expect(h.id).toBe(i === 0 ? 'in' : `in_${i}`);
        expect(h.type).toBe('target');
        expect(h.position).toBe('left');
        // Spread down the left edge in circle order.
        expect(h.style?.top).toBe(`${((i + 1) * 100) / 6}%`);
      });

      const output = handles[5];
      expect(output.id).toBe('out');
      expect(output.type).toBe('source');
      expect(output.position).toBe('right');

      // At a `[1,2]` template's maximum there is no free circle left to offer.
      const full = withInputCircles(standardInOut(), [0, 1], 2);
      expect(full.map((h) => h.id)).toEqual(['in', 'in_1', 'out']);
    });
  });

  describe('useDataPoolBehavior', () => {
    afterEach(() => {
      mockEdges = [];
    });

    // Regression for #151: a pass-through node must not set `disablePlay`.
    // When Merge Flow did, UniversalNode's Run All handler short-circuited
    // (signalNodeExecDone + return) before invoking `sendCode`, so the run
    // advanced to the downstream level before the node's output was
    // propagated, and downstream nodes ran with stale or empty input. Routing
    // Run All through `sendCodeOverride` is what keeps the order. The Data
    // Pool is the pass-through a fan-in goes through now.
    test('does not disable Play and exposes sendCodeOverride for Run All', async () => {
      const result = await callBehavior(useDataPoolBehavior);
      expect(result.current.disablePlay).toBeFalsy();
      expect(typeof result.current.sendCodeOverride).toBe('function');
    });

    // The actual #151 bug was about ORDERING: Run All must propagate the
    // node's output downstream before the run advances. This drives
    // sendCodeOverride on a pool fed through two circles and asserts
    // outputCallback fires with both inputs, in circle order, before the
    // returned run settles.
    test('fed through two circles, Run All emits both inputs in circle order before its run settles', async () => {
      mockEdges = [
        { source: 'a', target: 'pool-1', targetHandle: 'in' },
        { source: 'b', target: 'pool-1', targetHandle: 'in_1' },
      ];
      const first = { dataType: 'dataframe', data: { first: { 0: 1, 1: 2 } } };
      const second = { dataType: 'dataframe', data: { second: { 0: 3 } } };
      const outputCallback = jest.fn();
      const result = await callBehavior(useDataPoolBehavior, {
        nodeId: 'pool-1',
        outputCallback,
        // What the growing node reads once both circles hold a value.
        input: { dataType: 'outputs', data: [first, second] } as any,
      });
      // Let the run the input started on mount finish (its result lands in the
      // pool's own output), so the Run All call below starts its own run
      // instead of returning that one.
      await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: 'success' }));
      expect(outputCallback).toHaveBeenCalled();

      outputCallback.mockClear();
      let settled = false;
      const settledWhenEmitted: boolean[] = [];
      outputCallback.mockImplementation(() => settledWhenEmitted.push(settled));
      await act(async () => {
        await result.current.sendCodeOverride!('');
        settled = true;
      });

      expect(outputCallback).toHaveBeenCalledTimes(1);
      expect(settledWhenEmitted).toEqual([false]);
      const [nodeId, emitted] = outputCallback.mock.calls[0];
      expect(nodeId).toBe('pool-1');
      expect(emitted.dataType).toBe('outputs');
      expect(emitted.data).toHaveLength(2);
      expect(emitted.data[0]).toMatchObject({ dataType: 'dataframe', data: { first: { 0: 1, 1: 2 } } });
      expect(emitted.data[1]).toMatchObject({ dataType: 'dataframe', data: { second: { 0: 3 } } });
      expect(result.current.outputOverride).toMatchObject({ code: 'success', content: { dataType: 'outputs' } });
    });

    test('a dict of frames is drawn as a tab per key and passed on as a tuple of them is', async () => {
      const api = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
      // What /get answers for a node that returned {"roads": gdf, "blocks": df}:
      // each frame's envelope under its key, in the order Flask writes keys.
      api.fetchData.mockResolvedValueOnce({
        dataType: 'dict',
        data: {
          blocks: { dataType: 'dataframe', data: { block: ['Brera', 'Duomo'], population: [120, 340] } },
          roads: {
            dataType: 'geodataframe',
            data: {
              type: 'FeatureCollection',
              features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [9.186, 45.466] }, properties: { name: 'Via Dante' } }],
            },
          },
        },
      });
      const outputCallback = jest.fn();
      const result = await callBehavior(useDataPoolBehavior, {
        nodeId: 'pool-1',
        outputCallback,
        input: { path: 'art-dict', dataType: 'dict' } as any,
      });
      await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: 'success' }));

      const [, emitted] = outputCallback.mock.calls[outputCallback.mock.calls.length - 1];
      expect(emitted?.dataType).toBe('outputs');
      expect(emitted.data.map((part: any) => [part.layerName, part.dataType])).toEqual([
        ['blocks', 'dataframe'],
        ['roads', 'geodataframe'],
      ]);
      const { getByTestId } = render(<>{result.current.contentComponent}</>);
      const tabs = Array.from(getByTestId('data-pool-tabs').querySelectorAll('.nav-link'));
      expect(tabs.map((tab) => tab.textContent)).toEqual(['blocks', 'roads']);
    });

    /** fetchData answers *answer* for one test, and this file's default
     * answer comes back after it, however the test ends. */
    async function answering(answer: unknown, body: (fetchData: jest.Mock) => Promise<void>) {
      const api = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
      api.fetchData.mockResolvedValueOnce(answer);
      try {
        await body(api.fetchData);
      } finally {
        api.fetchData.mockReset();
        api.fetchData.mockResolvedValue({ data: {}, dataType: 'dataframe' });
      }
    }

    test("a Python node's tuple, an output that names its artifact, is read for its frames, not taken for a bundle with nothing in yet", async () => {
      // What /get answers for a node that returned (df, df).
      const tuple = {
        dataType: 'outputs',
        data: [
          { dataType: 'dataframe', data: { block: ['Brera', 'Duomo'], population: [120, 340] } },
          { dataType: 'dataframe', data: { block: ['Navigli'], population: [80] } },
        ],
      };
      await answering(tuple, async (fetchData) => {
        const outputCallback = jest.fn();
        const result = await callBehavior(useDataPoolBehavior, {
          nodeId: 'pool-1',
          outputCallback,
          input: { path: 'art-tuple', dataType: 'outputs' } as any,
        });
        await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: 'success', content: { dataType: 'outputs' } }));

        expect(fetchData).toHaveBeenCalledWith('art-tuple');
        const [, emitted] = outputCallback.mock.calls[outputCallback.mock.calls.length - 1];
        expect(emitted.filename).toBe('art-tuple');
        expect(emitted.data.map((part: any) => Object.keys(part.data.interacted))).toEqual([['0', '1'], ['0']]);
      });
    });

    test('a list of frames is drawn as a tab per frame and passed on as a tuple of them is', async () => {
      // What /get answers for a node that returned [df, gdf]: each frame in
      // its envelope, in the list's order.
      const list = {
        dataType: 'list',
        data: [
          { dataType: 'dataframe', data: { block: ['Brera', 'Duomo'], population: [120, 340] } },
          {
            dataType: 'geodataframe',
            data: {
              type: 'FeatureCollection',
              features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [9.186, 45.466] }, properties: { name: 'Via Dante' } }],
            },
          },
        ],
      };
      await answering(list, async () => {
        const outputCallback = jest.fn();
        const result = await callBehavior(useDataPoolBehavior, {
          nodeId: 'pool-1',
          outputCallback,
          input: { path: 'art-list', dataType: 'list' } as any,
        });
        await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: 'success' }));

        const [, emitted] = outputCallback.mock.calls[outputCallback.mock.calls.length - 1];
        expect(emitted?.dataType).toBe('outputs');
        expect(emitted.filename).toBe('art-list');
        expect(emitted.data.map((part: any) => part.dataType)).toEqual(['dataframe', 'geodataframe']);
        expect(emitted.data[0].data.interacted).toEqual({ 0: '0', 1: '0' });
        expect(emitted.data[1].data.features[0].properties.interacted).toBe('0');
        const { getByTestId } = render(<>{result.current.contentComponent}</>);
        const tabs = Array.from(getByTestId('data-pool-tabs').querySelectorAll('.nav-link'));
        expect(tabs.map((tab) => tab.textContent)).toEqual(['Tab 1', 'Tab 2']);
      });
    });

    test('returns contentComponent and overrides, and no widgets callback', async () => {
      const result = await callBehavior(useDataPoolBehavior);
      assertValidBehaviorResult(result.current);
      expect(result.current.contentComponent).toBeDefined();
      // The conflict-mode selects are part of the body (#581). The pool has no
      // Widgets tab ("editor": "none"), so a widgets callback never ran.
      expect(result.current.customWidgetsCallback).toBeUndefined();
      expect(typeof result.current.setOutputCallbackOverride).toBe('function');
      expect(typeof result.current.setSendCodeCallbackOverride).toBe('function');
      // sendCodeOverride lets Run All wait for processDataAsync to propagate
      // before the next topological level fires.
      expect(typeof result.current.sendCodeOverride).toBe('function');
    });
  });

  describe('useAutkGrammarBehavior', () => {
    // Autark refuses to run without a WebGPU adapter now (#201), and jsdom has
    // no `navigator.gpu` at all - so without this every case in here would take
    // the refusal path and assert nothing about the grammar. The dedicated
    // coverage for the refusal itself is
    // `autkGrammarWebgpuFallback.test.tsx`.
    beforeEach(() => {
      __resetWebGpuSupportCache();
      Object.defineProperty(navigator, 'gpu', {
        configurable: true,
        value: { requestAdapter: jest.fn().mockResolvedValue({ name: 'fake' }), getPreferredCanvasFormat: () => 'bgra8unorm' },
      });
    });

    afterEach(() => {
      __resetWebGpuSupportCache();
      Object.defineProperty(navigator, 'gpu', { configurable: true, value: undefined });
    });

    test('returns applyGrammar and contentComponent; a fresh node opens empty, like a Vega chart', async () => {
      const result = await callBehavior(useAutkGrammarBehavior);
      assertValidBehaviorResult(result.current);
      expect(typeof result.current.applyGrammar).toBe('function');
      expect(result.current.contentComponent).toBeDefined();
      expect(result.current.defaultValueOverride).toBeUndefined();
    });

    test('omits defaultValueOverride when node already has code', async () => {
      const result = await callBehavior(useAutkGrammarBehavior, {
        defaultCode: '{"map":{}}',
      } as any);
      assertValidBehaviorResult(result.current);
      expect(result.current.defaultValueOverride).toBeUndefined();
    });

    // dev/70 regression: ``data.code`` is mutated by useNodeState one commit
    // behind the editor (and the old reset chain even wrote ``undefined`` into
    // it), so an override derived from it per render flip-flopped
    // ``defaultValue`` and reset the editor while the user typed. The starter,
    // once offered, stays put until a document is written in from outside.
    test('the starter stays stable while data.code mutates mid-typing (dev/70)', async () => {
      const stableData = makeMockData({
        input: {
          dataType: 'geodataframe',
          data: { type: 'FeatureCollection', features: [
            { type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { pop: 1 } },
          ] },
        },
      } as any);
      const stableNodeState = makeMockNodeState();
      let rendered: any;
      await act(async () => {
        rendered = renderHook(() => useAutkGrammarBehavior(stableData, stableNodeState));
      });
      await waitFor(() => expect(rendered.result.current.defaultValueOverride).toBeDefined());
      const starter = rendered.result.current.defaultValueOverride;
      expect(JSON.parse(starter).map.layerRefs[0].dataRef).toBe('input_0');
      // A starter, which the dataflow's doc does not take as the map's document.
      expect(rendered.result.current.defaultValueIsStarter).toBe(true);

      // Editor floats a keystroke back into the mutable node data.
      (stableData as any).code = '{"user":"typed"}';
      await act(async () => { rendered.rerender(); });
      expect(rendered.result.current.defaultValueOverride).toBe(starter);

      // The old reset chain cleared it again: the override must not flip.
      (stableData as any).code = undefined;
      await act(async () => { rendered.rerender(); });
      expect(rendered.result.current.defaultValueOverride).toBe(starter);

      // An explicit external update (dataset drop / LLM apply) writes
      // data.defaultCode via updateDefaultCode and must win over the starter.
      (stableData as any).defaultCode = '{"map":{}}';
      await act(async () => { rendered.rerender(); });
      expect(rendered.result.current.defaultValueOverride).toBeUndefined();
      expect(rendered.result.current.defaultValueIsStarter).toBeUndefined();
    });

    test('a package template that ships its own document is never filled from its input', async () => {
      // Enough of a package descriptor for the registry: its type and its starter.
      registerNode({
        id: 'test.maps/map@1',
        source: 'package',
        package: {
          packageId: 'test.maps', major: 1, version: '1.0.0', name: 'Test maps', publisher: 'Test',
          source: 'sources/map.autk.json', createdAtMs: 0,
        },
      } as unknown as NodeDescriptor);
      const input = {
        dataType: 'geodataframe',
        data: { type: 'FeatureCollection', features: [
          { type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { pop: 1 } },
        ] },
      };
      try {
        // A built-in Autark node given the same input at the same moment: once
        // it has a starter, the template's ladder has had the same chance.
        let plain: any;
        let template: any;
        await act(async () => {
          plain = renderHook(() => useAutkGrammarBehavior(
            makeMockData({ nodeId: 'plain', input } as any), makeMockNodeState(),
          )).result;
          template = renderHook(() => useAutkGrammarBehavior(
            makeMockData({ nodeId: 'template', nodeType: 'test.maps/map@1', input } as any), makeMockNodeState(),
          )).result;
        });
        await waitFor(() => expect(plain.current.defaultValueOverride).toBeDefined());
        await act(async () => {});
        expect(template.current.defaultValueOverride).toBeUndefined();
        // Only the starter a node chose from its input is not its document.
        expect(plain.current.defaultValueIsStarter).toBe(true);
        expect(template.current.defaultValueIsStarter).toBeUndefined();
      } finally {
        clearPackageNodes();
      }
    });

    test('data-only node runs the data section in the backend and emits the DuckDB artifact ref', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } }),
      );
      const outputCallback = jest.fn();
      const result = await callBehavior(useAutkGrammarBehavior, {
        outputCallback,
        jsInterpreter: { interpretCode } as any,
      });

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'geojson',
            geojsonObject: { type: 'FeatureCollection', features: [] },
            outputTableName: 't',
          }],
          // no map / plot => data-only node
        }));
      });

      // The authored data section was sent to the backend sandbox …
      expect(interpretCode).toHaveBeenCalledTimes(1);
      // … and the node emits the DuckDB artifact reference downstream (DB-backed,
      // like a normal code node), not an in-memory layer array.
      expect(outputCallback).toHaveBeenCalledWith('node-1', { path: 'art-1', dataType: 'list' });
    });

    test('data-only node says what it loaded instead of leaving the body blank (#282)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } }),
      );
      const setOutput = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
        { setOutput },
      );

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'geojson',
            geojsonObject: { type: 'FeatureCollection', features: [] },
            outputTableName: 't',
          }],
        }));
      });

      // The success output names the table rather than carrying an empty
      // string - a Python node leaves "[1]: Saved to file"; this is the
      // Autark equivalent.
      expect(setOutput).toHaveBeenLastCalledWith({
        code: 'success',
        content: expect.stringContaining('Loaded 1 table: t'),
      });
      // And the body shows it: the wrapper the grammar owns is empty for a
      // data-only spec, so this sibling is the only thing in the node.
      const { container } = render(<>{result.current.contentComponent}</>);
      const summary = container.querySelector('[data-curio-autk-summary="data"]');
      expect(summary).not.toBeNull();
      expect(summary!.textContent).toContain('Loaded 1 table: t');
      expect(container.querySelector('[data-curio-node-empty]')).toBeNull();
    });

    test('data-only node before its first run says what running it will do (#282)', async () => {
      const code = JSON.stringify({
        data: [{ type: 'geojson', geojsonObject: { type: 'FeatureCollection', features: [] }, outputTableName: 't' }],
      });
      const result = await callBehavior(useAutkGrammarBehavior, { code } as any, { code } as any);

      const { container } = render(<>{result.current.contentComponent}</>);
      // It loads its own data, so it is "not run", and says what running it does.
      const empty = container.querySelector('[data-curio-node-empty="not-run"]');
      expect(empty).not.toBeNull();
      expect(empty!.textContent).toContain('Not run yet');
      expect(empty!.textContent).toContain('This step loads data');
      expect(container.querySelector('[data-curio-autk-summary]')).toBeNull();
    });

    test('render node before its first run says it has not been drawn, as a Vega chart does', async () => {
      const result = await callBehavior(useAutkGrammarBehavior, {
        code: JSON.stringify({ map: { layerRefs: [] } }),
      } as any, { code: JSON.stringify({ map: { layerRefs: [] } }) } as any);

      const { container } = render(<>{result.current.contentComponent}</>);
      const empty = container.querySelector('[data-curio-node-empty="not-run"]');
      expect(empty?.textContent).toContain('Not drawn yet');
      expect(container.querySelector('[data-curio-autk-summary]')).toBeNull();
    });

    test('render node loads data in the backend, then runs the grammar in the browser', async () => {
      const { fetchData } = require('../../../services/api');
      const { AutkGrammar } = require('@urban-toolkit/autk-grammar');
      // Capture the spec handed to grammar.run so we can assert the backend layer
      // actually survives the DuckDB round-trip into spec.data.
      let runSpec: any = null;
      (AutkGrammar as jest.Mock).mockReset();
      // It stays the grammar of the tests after this one.
      (AutkGrammar as jest.Mock).mockImplementation(() => ({
        run: jest.fn((s: any) => { runSpec = s; return Promise.resolve(); }),
        data: {},
      }));
      // Mock fetchData with the REAL /get shape: parseOutput wraps the 'list'
      // artifact AND each element, so a backend layer array round-trips as
      // {dataType:'list', data:[{dataType:'dict', data:{name,type,geojson}}]}.
      // (The earlier bare-array mock masked a layer-dropping bug in asFc.)
      // Layer carries one feature: the behavior drops empty-FeatureCollection
      // layers before handing them to the grammar (autk-db 2.1.2's loadGeojson
      // throws on an empty FC), so a non-empty layer is needed to verify the
      // backend layer is injected (and that asFc doesn't drop the wrapped layer).
      (fetchData as jest.Mock).mockResolvedValueOnce({
        dataType: 'list',
        data: [
          { dataType: 'dict', data: { name: 't', type: 'points', geojson: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: {} }] } } },
        ],
      });

      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: '', output: { path: 'art-2', dataType: 'list' } }),
      );
      const result = await callBehavior(useAutkGrammarBehavior, {
        jsInterpreter: { interpretCode } as any,
      });

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'geojson',
            geojsonObject: { type: 'FeatureCollection', features: [] },
            outputTableName: 't',
          }],
          map: { layerRefs: [{ dataRef: 't' }] },
        }));
      });

      // Data ran in the backend, once; the node keeps there what it hands on,
      // the table it loads, as a compute step keeps its tables …
      expect(loadsSent(interpretCode)).toHaveLength(1);
      expect(interpretCode).toHaveBeenCalledTimes(2);
      // … the layers were fetched back from DuckDB …
      expect(fetchData).toHaveBeenCalledWith('art-2');
      // … and compute/map/plot ran in the browser via AutkGrammar.
      expect(AutkGrammar).toHaveBeenCalledTimes(1);
      // … and the backend layer was injected as a geojson source the map can
      // reference (this fails if asFc drops the parseOutput-wrapped layer).
      expect(runSpec).toBeTruthy();
      const injected = (runSpec.data || []).find((s: any) => s.outputTableName === 't');
      expect(injected).toBeTruthy();
      expect(injected.geojsonObject?.type).toBe('FeatureCollection');
      // coordinateFormat reflects the coordinates as loaded (autk-db 2.1.2
      // keeps tables in EPSG:4326; 2.0.1 projected to EPSG:3395). The mock
      // layer's Point sits at (0,0) degrees, so detection yields WGS84.
      expect(injected.coordinateFormat).toBe('EPSG:4326');
    });

    // The counts behind the empty-render verdict ride as data. Where they
    // cannot be counted there is no verdict and no invented zero; where a node's
    // own sources loaded nothing, the document is blamed, not the upstream.
    describe('selections and redraws, by the rules a Vega chart follows', () => {
      const point = (x: number) => ({ type: 'Point', coordinates: [x, x] });
      const INPUT = {
        dataType: 'geodataframe',
        data: { type: 'FeatureCollection', features: [0, 1, 2].map((i) => ({ type: 'Feature', geometry: point(i), properties: { i } })) },
      };
      const MAP = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } });
      const grammarMock = () => jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };

      test('a selection across a direct interaction edge highlights the matching feature, without a redraw', async () => {
        const highlightOnMap = jest.fn();
        const clearHighlightOnMap = jest.fn();
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({
          run: jest.fn().mockResolvedValue(undefined), data: {}, highlightOnMap, clearHighlightOnMap,
        }));
        const base = makeMockData({ outputCallback: jest.fn(), input: INPUT } as any);
        const state = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
          { initialProps: { d: base } },
        );
        await act(async () => { await result.current.applyGrammar!(MAP); });
        const constructed = grammarMock().AutkGrammar.mock.calls.length;

        const selection = [{ nodeId: 'bar', details: { highlight: { type: 'POINT', data: [1], priority: 1 } }, priority: 1 }];
        await act(async () => { rerender({ d: { ...base, interactions: selection } }); });

        // On the node's one map, which each highlight names by its index (adapters/node/autkViews).
        await waitFor(() => expect(highlightOnMap).toHaveBeenCalledWith('input_0', [1], 0));
        expect(grammarMock().AutkGrammar.mock.calls.length).toBe(constructed);
      });

      // Simple View's player sends what it has played as an interval on t_s
      // (utils/playerSelection), which the map matches against its own rows
      // as it matches a brush's interval: by their time, wherever they sit.
      test("a player's range across a direct interaction edge lights the features walked up to where it stands", async () => {
        const highlightOnMap = jest.fn();
        const clearHighlightOnMap = jest.fn();
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({
          run: jest.fn().mockResolvedValue(undefined), data: {}, highlightOnMap, clearHighlightOnMap,
        }));
        // The point walked k-th, k / 10 s in, is in the input at its place in ORDER.
        const ORDER = [3, 0, 4, 1, 2];
        const WALK = {
          dataType: 'geodataframe',
          data: {
            type: 'FeatureCollection',
            features: ORDER.map((k) => ({ type: 'Feature', geometry: point(k), properties: { t_s: k / 10 } })),
          },
        };
        const base = makeMockData({ outputCallback: jest.fn(), input: WALK } as any);
        const state = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
          { initialProps: { d: base } },
        );
        await act(async () => { await result.current.applyGrammar!(MAP); });
        const constructed = grammarMock().AutkGrammar.mock.calls.length;
        const standingAt = (at: number | null) => [{
          nodeId: 'view',
          details: latestSelect({}, PLAYER_SELECT, playerSelect(at === null ? null : playedRange({}, at))),
          priority: 1,
        }];

        // Each highlight and each clear names the node's one map by its index (adapters/node/autkViews).
        await act(async () => { rerender({ d: { ...base, interactions: standingAt(0.2) } }); });
        await waitFor(() => expect(highlightOnMap).toHaveBeenLastCalledWith('input_0', [1, 3, 4], 0));
        await act(async () => { rerender({ d: { ...base, interactions: standingAt(0.1) } }); });
        await waitFor(() => expect(highlightOnMap).toHaveBeenLastCalledWith('input_0', [1, 3], 0));
        // The player closed: the map lights nothing.
        const cleared = clearHighlightOnMap.mock.calls.length;
        const lit = highlightOnMap.mock.calls.length;
        await act(async () => { rerender({ d: { ...base, interactions: standingAt(null) } }); });
        await waitFor(() => expect(clearHighlightOnMap.mock.calls.length).toBeGreaterThan(cleared));
        expect(clearHighlightOnMap).toHaveBeenLastCalledWith('input_0', 0);
        expect(highlightOnMap.mock.calls.length).toBe(lit);
        expect(grammarMock().AutkGrammar.mock.calls.length).toBe(constructed);
      });

      // A layer's title is its id in autk-map (autk-grammar 4.2). The grammar
      // finds the layer of a table under its title (`mapLayer`), so Curio names
      // the table, never the title.
      test('guard: a selection lights up a titled layer by its table, which the grammar finds under its title', async () => {
        const highlightOnMap = jest.fn();
        const clearHighlightOnMap = jest.fn();
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({
          run: jest.fn().mockResolvedValue(undefined), data: {}, highlightOnMap, clearHighlightOnMap,
        }));
        const base = makeMockData({ outputCallback: jest.fn(), input: INPUT } as any);
        const state = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
          { initialProps: { d: base } },
        );
        const titled = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0', title: 'Sensors' }] } });
        await act(async () => { await result.current.applyGrammar!(titled); });

        const selection = [{ nodeId: 'bar', details: { highlight: { type: 'POINT', data: [2], priority: 1 } }, priority: 1 }];
        await act(async () => { rerender({ d: { ...base, interactions: selection } }); });

        // On the node's one map, which each highlight names by its index (adapters/node/autkViews).
        await waitFor(() => expect(highlightOnMap).toHaveBeenCalledWith('input_0', [2], 0));
        const named = [...highlightOnMap.mock.calls, ...clearHighlightOnMap.mock.calls].map((call) => call[0]);
        expect(named).not.toContain('Sensors');
      });

      // A map drawn again, as after an upstream run, shows none of the pick it
      // made: it says so, as a Vega chart does when it compiles
      // (hook/useVega.ts:813-821), so the views linked to it stop showing it.
      describe('a pick of its own, and the map drawn again', () => {
        const PICKABLE = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0', isPick: true }] } });
        const pickedWith = (listeners: Record<string, (event: { selection: number[] }) => void>) => () => ({
          run: jest.fn().mockResolvedValue(undefined), data: {},
          highlightOnMap: jest.fn(), clearHighlightOnMap: jest.fn(),
          interactions: {
            on: (event: string, listener: (event: { selection: number[] }) => void) => {
              listeners[event] = listener;
              return () => {};
            },
          },
        });
        const drawnTwice = async (pick: number[] | null) => {
          const listeners: Record<string, (event: { selection: number[] }) => void> = {};
          grammarMock().AutkGrammar
            .mockImplementationOnce(pickedWith(listeners))
            .mockImplementationOnce(pickedWith(listeners));
          const interactionsCallback = jest.fn();
          const base = makeMockData({ nodeId: 'map-1', outputCallback: jest.fn(), interactionsCallback, input: INPUT } as any);
          const state = makeMockNodeState();
          const { result } = renderHook(({ d }: { d: any }) => useAutkGrammarBehavior(d, state), { initialProps: { d: base } });
          await act(async () => { await result.current.applyGrammar!(PICKABLE); });
          if (pick) {
            await act(async () => { listeners['map:picking']({ selection: pick }); });
            expect(interactionsCallback).toHaveBeenLastCalledWith(
              { autk_selection: expect.objectContaining({ type: 'POINT', data: pick }) }, 'map-1',
            );
          }
          const before = interactionsCallback.mock.calls.length;
          await act(async () => { await result.current.applyGrammar!(PICKABLE); });
          return interactionsCallback.mock.calls.slice(before);
        };

        test('the map says its pick is gone', async () => {
          const told = await drawnTwice([1]);
          expect(told).toEqual([
            [{ autk_selection: expect.objectContaining({ type: 'UNDETERMINED', data: [], drawnAgain: true }) }, 'map-1'],
          ]);
        });

        test('guard: a map with no pick of its own says nothing', async () => {
          expect(await drawnTwice(null)).toEqual([]);
        });
      });

      // autk-db can leave rows out of a layer and keep the others in an order
      // of its own, and autk-grammar hands a map only the features with a
      // geometry: a map's positions are not the input's rows. Each feature
      // Curio hands autk-db carries its row, read back from the export.
      describe('positions as autk-db exported each layer', () => {
        // Row 0 left out, the others the other way round, and a feature with
        // no geometry between them, which the map is not handed.
        const cropped = (handed: any[]) => [handed[2], { ...handed[1], geometry: null }, handed[1]];
        const reversed = (handed: any[]) => [...handed].reverse();
        /**
         * A grammar that exports each table as *exportOf* says; its map's layer
         * of *picking* is the one that picks. Each layer its map drew is listed
         * with what the run handed autk-map for it, as autk-grammar 5.7.4's
         * `mapLayers` lists it: the export's features with a geometry.
         */
        const exporting = (
          exportOf: Record<string, (handed: any[]) => any[]>,
          picking: string,
          listeners: Record<string, (event: any) => void> = {},
        ) => () => {
          const layers: Record<string, any> = {};
          const handed: Record<string, any> = {};
          const map = {
            layerManager: { get layers() { return Object.values(layers); } },
            get activeClickLayer() { return layers[picking] ?? null; },
          };
          const grammar: any = {
            data: {},
            mapLayer: (table: string) => (layers[table] ? { map, layerId: table } : undefined),
            mapLayers: (table: string) => (layers[table] ? [{ map, layerId: table, collection: handed[table] }] : []),
            highlightOnMap: jest.fn(), clearHighlightOnMap: jest.fn(),
            interactions: {
              on: (event: string, listener: (event: any) => void) => {
                listeners[event] = listener;
                return () => {};
              },
            },
            run: jest.fn(async (spec: any) => {
              grammar.data = {};
              for (const source of spec.data) {
                const exported = (exportOf[source.outputTableName] ?? ((handed: any[]) => handed))(source.geojsonObject.features);
                grammar.data[source.outputTableName] = Promise.resolve({ type: 'FeatureCollection', features: exported });
                handed[source.outputTableName] = { type: 'FeatureCollection', features: exported.filter((f: any) => f.geometry != null) };
                layers[source.outputTableName] = {
                  layerInfo: { id: source.outputTableName },
                  components: exported.filter((f: any) => f.geometry != null).map((_: any, i: number) => ({ featureIndex: i })),
                };
              }
            }),
          };
          return grammar;
        };
        const lastGrammar = () => {
          const results = grammarMock().AutkGrammar.mock.results;
          return results[results.length - 1].value;
        };
        const select = (row: number) => [{ nodeId: 'bar', details: { highlight: { type: 'POINT', data: [row], priority: 1 } }, priority: 1 }];

        test('a selection lights the position the map drew its row at, and nothing for a row left out', async () => {
          grammarMock().AutkGrammar.mockImplementationOnce(exporting({ input_0: cropped }, 'input_0'));
          const base = makeMockData({ outputCallback: jest.fn(), input: INPUT } as any);
          const state = makeMockNodeState();
          const { result, rerender } = renderHook(
            ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
            { initialProps: { d: base } },
          );
          await act(async () => { await result.current.applyGrammar!(MAP); });
          const grammar = lastGrammar();

          // The map drew row 2 first and row 1 second. Each highlight and each
          // clear names the node's one map by its index (adapters/node/autkViews).
          await act(async () => { rerender({ d: { ...base, interactions: select(2) } }); });
          await waitFor(() => expect(grammar.highlightOnMap).toHaveBeenLastCalledWith('input_0', [0], 0));
          await act(async () => { rerender({ d: { ...base, interactions: select(1) } }); });
          await waitFor(() => expect(grammar.highlightOnMap).toHaveBeenLastCalledWith('input_0', [1], 0));
          // Row 0 is not drawn: nothing lights.
          const lit = grammar.highlightOnMap.mock.calls.length;
          grammar.clearHighlightOnMap.mockClear();
          await act(async () => { rerender({ d: { ...base, interactions: select(0) } }); });
          await waitFor(() => expect(grammar.clearHighlightOnMap).toHaveBeenCalledWith('input_0', 0));
          expect(grammar.highlightOnMap.mock.calls.length).toBe(lit);
        });

        test('a pick names the row the map drew at its position', async () => {
          const listeners: Record<string, (event: any) => void> = {};
          grammarMock().AutkGrammar.mockImplementationOnce(exporting({ input_0: cropped }, 'input_0', listeners));
          const interactionsCallback = jest.fn();
          const base = makeMockData({ nodeId: 'map-1', outputCallback: jest.fn(), interactionsCallback, input: INPUT } as any);
          const state = makeMockNodeState();
          const { result } = renderHook(({ d }: { d: any }) => useAutkGrammarBehavior(d, state), { initialProps: { d: base } });
          await act(async () => { await result.current.applyGrammar!(MAP); });

          await act(async () => { listeners['map:picking']({ selection: [0], layerId: 'input_0' }); });
          await waitFor(() => expect(interactionsCallback).toHaveBeenLastCalledWith(
            { autk_selection: expect.objectContaining({ type: 'POINT', data: [2], layerRef: 'input_0' }) }, 'map-1',
          ));
        });

        // autk-map has one layer that picks: the last a document marks
        // isPick, or one picked in its menu since.
        test("a pick is on the layer that picks now, not the document's first that may", async () => {
          const listeners: Record<string, (event: any) => void> = {};
          grammarMock().AutkGrammar.mockImplementationOnce(exporting({ input_1: reversed }, 'input_1', listeners));
          const interactionsCallback = jest.fn();
          const base = makeMockData({
            nodeId: 'map-1', outputCallback: jest.fn(), interactionsCallback,
            input: { dataType: 'outputs', data: [INPUT, INPUT] },
          } as any);
          const state = makeMockNodeState();
          const { result } = renderHook(({ d }: { d: any }) => useAutkGrammarBehavior(d, state), { initialProps: { d: base } });
          const both = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0', isPick: true }, { dataRef: 'input_1', isPick: true }] } });
          await act(async () => { await result.current.applyGrammar!(both); });

          // The event names the map by a layer it draws, here another than the
          // one that picks: the node goes by the map's layer that picks.
          await act(async () => { listeners['map:picking']({ selection: [0], layerId: 'input_0' }); });
          await waitFor(() => expect(interactionsCallback).toHaveBeenLastCalledWith(
            { autk_selection: expect.objectContaining({ type: 'POINT', data: [2], layerRef: 'input_1' }) }, 'map-1',
          ));
        });

        // A pick reads the features the map was handed, which the node keeps
        // as the draw ends, and not the database the draw went on, which
        // ends with it (adapters/node/autkDbClose).
        test('a pick names its row with no read of the export, which the ended draw no longer gives', async () => {
          const listeners: Record<string, (event: any) => void> = {};
          const held = exporting({ input_0: cropped }, 'input_0', listeners);
          grammarMock().AutkGrammar.mockImplementationOnce(() => {
            // Its export of input_0 never comes once the run has ended.
            const grammar = held();
            const run = grammar.run;
            grammar.run = jest.fn(async (spec: any) => {
              await run(spec);
              grammar.data = { input_0: new Promise(() => {}) };
            });
            return grammar;
          });
          const interactionsCallback = jest.fn();
          const base = makeMockData({ nodeId: 'map-1', outputCallback: jest.fn(), interactionsCallback, input: INPUT } as any);
          const state = makeMockNodeState();
          const { result } = renderHook(({ d }: { d: any }) => useAutkGrammarBehavior(d, state), { initialProps: { d: base } });
          await act(async () => { await result.current.applyGrammar!(MAP); });

          await act(async () => { listeners['map:picking']({ selection: [0], layerId: 'input_0' }); });
          await waitFor(() => expect(interactionsCallback).toHaveBeenLastCalledWith(
            { autk_selection: expect.objectContaining({ type: 'POINT', data: [2], layerRef: 'input_0' }) }, 'map-1',
          ));
        });
      });

      const OTHER_INPUT = { ...INPUT, data: { ...INPUT.data, features: [...INPUT.data.features] } };
      test.each([
        ['its one input', (pooled: any) => pooled],
        ['one of its two inputs', (pooled: any) => ({ dataType: 'outputs', data: [pooled, OTHER_INPUT] })],
      ])("a plot's own selection back through a pool on %s is left alone; another chart's is applied", async (_, inputOf) => {
        const setPlotSelection = jest.fn();
        const clearHighlightOnPlot = jest.fn();
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({
          run: jest.fn().mockResolvedValue(undefined), data: {}, setPlotSelection, clearHighlightOnPlot,
        }));
        const PLOT = JSON.stringify({ plot: { dataRef: 'input_0', mark: 'bar', axis: ['i', '@transform'],
          transform: { preset: 'binning-1d' }, events: ['brushX'] } });
        const base = makeMockData({ nodeId: 'plot-1', outputCallback: jest.fn(), input: inputOf(INPUT) } as any);
        const state = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
          { initialProps: { d: base } },
        );
        await act(async () => { await result.current.applyGrammar!(PLOT); });
        await waitFor(() => expect(clearHighlightOnPlot).toHaveBeenCalled());
        clearHighlightOnPlot.mockClear();

        const flagged = (row: number | null) => ({
          ...INPUT,
          data: { ...INPUT.data, features: INPUT.data.features.map((f, i) => ({
            ...f, properties: { ...f.properties, interacted: i === row ? '1' : '0' } })) },
        });
        // A press between two bars: the plot's own selection is empty for a
        // moment, and comes back through the pool with every flag off.
        await act(async () => { rerender({ d: { ...base, input: inputOf(markSelectionEcho(flagged(null), 'plot-1')) } }); });
        // Then the brush it draws over row 0.
        await act(async () => { rerender({ d: { ...base, input: inputOf(markSelectionEcho(flagged(0), 'plot-1')) } }); });
        // Then a map's selection of row 1.
        await act(async () => { rerender({ d: { ...base, input: inputOf(markSelectionEcho(flagged(1), 'map-1')) } }); });
        await waitFor(() => expect(setPlotSelection).toHaveBeenCalledWith('input_0', [1]));
        await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
        expect(clearHighlightOnPlot).not.toHaveBeenCalled();
        expect(setPlotSelection).toHaveBeenCalledTimes(1);
      });

      // The node asks the grammar to light a plot only when its rows change:
      // a plot lit from another chart, whose own selection comes back empty
      // through the pool, keeps what it shows, and is asked for the next
      // chart's selection alone.
      test("guard: a plot lit by another chart is not cleared by its own empty selection back through a pool", async () => {
        const setPlotSelection = jest.fn();
        const clearHighlightOnPlot = jest.fn();
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({
          run: jest.fn().mockResolvedValue(undefined), data: {}, setPlotSelection, clearHighlightOnPlot,
        }));
        const PLOT = JSON.stringify({ plot: { dataRef: 'input_0', mark: 'bar', axis: ['i', '@transform'],
          transform: { preset: 'binning-1d' }, events: ['brushX'] } });
        const base = makeMockData({ nodeId: 'plot-1', outputCallback: jest.fn(), input: INPUT } as any);
        const state = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
          { initialProps: { d: base } },
        );
        await act(async () => { await result.current.applyGrammar!(PLOT); });
        const flagged = (row: number | null) => ({
          ...INPUT,
          data: { ...INPUT.data, features: INPUT.data.features.map((f, i) => ({
            ...f, properties: { ...f.properties, interacted: i === row ? '1' : '0' } })) },
        });
        // A map's selection of row 2 lights the plot.
        await act(async () => { rerender({ d: { ...base, input: markSelectionEcho(flagged(2), 'map-1') } }); });
        await waitFor(() => expect(setPlotSelection).toHaveBeenLastCalledWith('input_0', [2]));
        clearHighlightOnPlot.mockClear();

        // The plot's own selection, empty for a moment, back through the pool.
        await act(async () => { rerender({ d: { ...base, input: markSelectionEcho(flagged(null), 'plot-1') } }); });
        // Then a map's selection of row 1.
        await act(async () => { rerender({ d: { ...base, input: markSelectionEcho(flagged(1), 'map-1') } }); });
        await waitFor(() => expect(setPlotSelection).toHaveBeenLastCalledWith('input_0', [1]));
        await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
        expect(clearHighlightOnPlot).not.toHaveBeenCalled();
      });

      // autk-grammar 5 knows a plot by its id when it has one, else by its
      // table (plotKey): a selection named by the table reached no plot.
      test('a selection reaches a plot with an id by that id', async () => {
        const setPlotSelection = jest.fn();
        const clearHighlightOnPlot = jest.fn();
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({
          run: jest.fn().mockResolvedValue(undefined), data: {}, setPlotSelection, clearHighlightOnPlot,
        }));
        const PLOT = JSON.stringify({ plot: { id: 'heights', dataRef: 'input_0', mark: 'bar', axis: ['i', '@transform'],
          transform: { preset: 'binning-1d' }, events: ['brushX'] } });
        const base = makeMockData({ nodeId: 'plot-1', outputCallback: jest.fn(), input: INPUT } as any);
        const state = makeMockNodeState();
        const { result, rerender } = renderHook(
          ({ d }: { d: any }) => useAutkGrammarBehavior(d, state),
          { initialProps: { d: base } },
        );
        await act(async () => { await result.current.applyGrammar!(PLOT); });
        await waitFor(() => expect(clearHighlightOnPlot).toHaveBeenCalled());
        expect(clearHighlightOnPlot.mock.calls.every(([plot]) => plot === 'heights')).toBe(true);

        const flagged = {
          ...INPUT,
          data: { ...INPUT.data, features: INPUT.data.features.map((f, i) => ({
            ...f, properties: { ...f.properties, interacted: i === 1 ? '1' : '0' } })) },
        };
        await act(async () => { rerender({ d: { ...base, input: markSelectionEcho(flagged, 'map-1') } }); });
        await waitFor(() => expect(setPlotSelection).toHaveBeenCalledWith('heights', [1]));
        expect(setPlotSelection.mock.calls.every(([plot]) => plot === 'heights')).toBe(true);
      });

      test('a run asked for while one is under way runs once more afterwards, with the latest document', async () => {
        const base = makeMockData({ outputCallback: jest.fn(), input: INPUT } as any);
        const result = await callBehavior(useAutkGrammarBehavior, base as any);
        const latest = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0', opacity: 0.5 }] } });
        const before = grammarMock().AutkGrammar.mock.results.length;
        // The first run draws until the test has asked again.
        let release = () => {};
        const held = new Promise<void>((resolve) => { release = resolve; });
        const firstDraw = jest.fn(() => held);
        grammarMock().AutkGrammar.mockImplementationOnce(() => ({ run: firstDraw, data: {} }));

        let first: Promise<void> = Promise.resolve();
        try {
          await act(async () => { first = result.current.applyGrammar!(MAP); });
          // Asked again only once the first run has made its grammar and
          // draws: a run asked for before then replaces it (supersede).
          await waitFor(() => expect(firstDraw).toHaveBeenCalled());
          await act(async () => {
            await result.current.applyGrammar!(MAP);
            await result.current.applyGrammar!(latest);
          });
        } finally {
          release();
          await act(async () => { await first; });
        }

        const runs = grammarMock().AutkGrammar.mock.results.slice(before).map((r: any) => r.value.run.mock.calls[0]?.[0]);
        // Two runs, one after the other: the one under way, then the latest ask.
        expect(runs).toHaveLength(2);
        expect(runs[1].map.layerRefs[0].opacity).toBe(0.5);
      });
    });

    describe('what an Autark node says before it draws, as a Vega chart does', () => {
      const MAP_ON_UPSTREAM = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } });
      const body = async (code: string, data: any = {}) => {
        const result = await callBehavior(useAutkGrammarBehavior, { code, ...data } as any, { code } as any);
        const { container } = render(<>{result.current.contentComponent}</>);
        return { result, container, reason: container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty') };
      };

      afterEach(() => {
        mockFlowEdges = [];
        mockNodeExecStatus = {};
      });

      test('a map on its input with nothing connected asks for a connection', async () => {
        expect((await body(MAP_ON_UPSTREAM)).reason).toBe('disconnected');
      });

      test('connected to a node that has not run: run it', async () => {
        mockFlowEdges = [{ source: 'py', target: 'node-1' }];
        expect((await body(MAP_ON_UPSTREAM)).reason).toBe('upstream-not-run');
      });

      test('connected to a node that failed: says so', async () => {
        mockFlowEdges = [{ source: 'py', target: 'node-1' }];
        mockNodeExecStatus = { py: 'errored' };
        expect((await body(MAP_ON_UPSTREAM)).reason).toBe('upstream-errored');
      });

      // An interaction edge joins two nodes' in/out handles to pass selections,
      // never data: the chart at its other end feeds nothing in, failed or not.
      test('joined to a chart only by an interaction edge: asks for a connection', async () => {
        mockFlowEdges = [{ source: 'bar', target: 'node-1', sourceHandle: 'in/out', targetHandle: 'in/out' }];
        mockNodeExecStatus = { bar: 'errored' };
        expect((await body(MAP_ON_UPSTREAM)).reason).toBe('disconnected');
      });

      test('a compute step needs its input; a data step does not', async () => {
        expect((await body(JSON.stringify({ compute: [{ dataRef: 'x', wgslFunction: '' }] }))).reason)
          .toBe('disconnected');
        const data = JSON.stringify({ data: [{ type: 'json', jsonObject: [{ a: 1 }], outputTableName: 't' }] });
        expect((await body(data)).reason).toBe('not-run');
      });

      test('an empty editor asks for a connection first, as Vega does', async () => {
        expect((await body('')).reason).toBe('disconnected');
      });

      test('after a run, an input it cannot draw is named in the body', async () => {
        mockFlowEdges = [{ source: 'py', target: 'node-1' }];
        const { result, container } = await body(MAP_ON_UPSTREAM, {
          outputCallback: jest.fn(),
          input: { dataType: 'dataframe', data: { pop: [1, 2] } },
        });
        await act(async () => {
          await result.current.applyGrammar!(MAP_ON_UPSTREAM);
        });
        const empty = container.querySelector('[data-curio-node-empty]');
        expect(empty?.getAttribute('data-curio-node-empty')).toBe('geometry-unresolved');
        expect(empty?.textContent).toContain('input_0 has no geometry column');
      });

      test("typing does not change the body's identity, so the editor keeps its tab", async () => {
        const stableData = makeMockData({ code: MAP_ON_UPSTREAM } as any);
        // The node's output is state in the app: the same object until a run.
        const output = { code: '', content: '', outputType: '' };
        let code = MAP_ON_UPSTREAM;
        const { result, rerender } = renderHook(
          () => useAutkGrammarBehavior(stableData, makeMockNodeState({ code, output } as any)),
        );
        const before = result.current.contentComponent;
        code = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'v' }] } });
        rerender();
        expect(result.current.contentComponent).toBe(before);
      });
    });

    describe('its input, read the way the Vega-Lite node reads its own', () => {
      const api = () => jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
      const lastRunSpec = () => {
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const instances = AutkGrammar.mock.results.map((r: any) => r.value);
        const run = instances[instances.length - 1]?.run as jest.Mock | undefined;
        return run?.mock.calls[run.mock.calls.length - 1]?.[0];
      };
      const point = (x: number, y: number) => ({ type: 'Point', coordinates: [x, y] });

      afterEach(() => {
        api().fetchData.mockReset();
        api().fetchData.mockResolvedValue({ data: {}, dataType: 'dataframe' });
      });

      test('a DataFrame with a geometry column reaches the map as the table input_0', async () => {
        const result = await callBehavior(useAutkGrammarBehavior, {
          outputCallback: jest.fn(),
          input: { dataType: 'dataframe', data: { zone: ['n', 's'], where: [point(0, 0), point(1, 1)] } } as any,
        });
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } }));
        });
        const upstream = lastRunSpec()?.data?.find((s: any) => s.outputTableName === 'input_0');
        expect(upstream?.type).toBe('geojson');
        expect(upstream?.geojsonObject.features.map((f: any) => f.properties.zone)).toEqual(['n', 's']);
      });

      test('input_0 is added only when the document names it', async () => {
        const layer = (name: string) => ({
          dataType: 'geodataframe', layerName: name,
          data: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: point(0, 0), properties: {} }] },
        });
        const result = await callBehavior(useAutkGrammarBehavior, {
          outputCallback: jest.fn(),
          input: { dataType: 'outputs', data: [layer('table_osm_roads'), layer('table_osm_water')] } as any,
        });
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'table_osm_roads' }] } }));
        });
        expect(lastRunSpec()?.data.map((s: any) => s.outputTableName)).toEqual(['table_osm_roads']);
      });

      // autk-db makes the first table it loads the workspace's extent, and the
      // first polygon table its crop layer, and clips every later table to
      // both. So the grammar gets only the input's tables the document names,
      // in the order they arrived: its map's layers, its plot's table and the
      // map that plot links to, and its compute blocks' tables (#886). An OSM
      // load's surface goes too, first, when the document names a layer of it.
      describe('only the tables the document names reach autk-db', () => {
        const square = (x: number, y: number) => ({
          type: 'Polygon',
          coordinates: [[[x, y], [x + 0.01, y], [x + 0.01, y + 0.01], [x, y + 0.01], [x, y]]],
        });
        // One polygon at (x, y), as a Python node's GeoDataFrame arrives.
        const cells = (x: number, y: number, layerName?: string) => ({
          dataType: 'geodataframe',
          ...(layerName ? { layerName } : {}),
          data: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: square(x, y), properties: { pop: 1 } }] },
        });
        const run = async (input: any, spec: object) => {
          const result = await callBehavior(useAutkGrammarBehavior, { outputCallback: jest.fn(), input });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify(spec));
          });
        };
        const handed = () => lastRunSpec()?.data.map((s: any) => s.outputTableName);

        test("Renzo's repro: a Python node returns two cities, a first, and a map of b gets b alone", async () => {
          await run(
            { dataType: 'dict', data: { a: cells(-46.63, -23.55), b: cells(-87.63, 41.88) } },
            { map: { layerRefs: [{ dataRef: 'b' }] } },
          );
          expect(handed()).toEqual(['b']);
        });

        test('a plot gets its table and the table of the map it links to', async () => {
          await run(
            { dataType: 'outputs', data: [cells(0, 0, 'a'), cells(1, 1, 'b'), cells(2, 2, 'c')] },
            { plot: { dataRef: 'b', mapRef: 'c', mark: 'bar', axis: ['pop', '@transform'], transform: { preset: 'binning-1d' } } },
          );
          expect(handed()).toEqual(['b', 'c']);
        });

        test('a compute block gets its table and the layer a uniform reads from', async () => {
          await run(
            { dataType: 'outputs', data: [cells(0, 0, 'a'), cells(1, 1, 'b'), cells(2, 2, 'c')] },
            {
              compute: [{ dataRef: 'b', wgslFunction: '', uniforms: { near: { fromFeature: { layer: 'c', path: 'pop' } } } }],
              map: { layerRefs: [{ dataRef: 'b' }] },
            },
          );
          expect(handed()).toEqual(['b', 'c']);
        });

        test('a raster the document does not draw is left out too', async () => {
          const { fetchRaster } = jest.requireMock('../../../services/api') as { fetchRaster: jest.Mock };
          fetchRaster.mockResolvedValueOnce({
            ok: true,
            bytes: new ArrayBuffer(16),
            meta: {
              width: 40, height: 30, count: 1, crs: 'EPSG:32616', crsWkt: null,
              transform: [30, 0, 447000, 0, -30, 4637000], nodata: -9999,
            },
          });
          // The grammar as autk-grammar builds it: a raster loads through its
          // data adapter, which the node wraps (`wrapDataAdapter`).
          const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
          AutkGrammar.mockImplementationOnce(() => ({
            data: {},
            run: jest.fn().mockResolvedValue(undefined),
          }));
          await run(
            { dataType: 'outputs', data: [{ path: 'art-r', dataType: 'raster' }, cells(1, 1, 'b')] },
            { map: { layerRefs: [{ dataRef: 'b' }] } },
          );
          expect(handed()).toEqual(['b']);
        });

        // A map of OSM layers is cropped to their load's query area: the
        // load's surface goes first, so parks never cut the roads.
        describe('with the surface of each OSM load they are layers of, first', () => {
          // An Autark data node's tables, as /get answers them: `{name, type,
          // geojson}` records, an OSM load's layers named `<load>_<layer>`.
          const osmTables = (...tables: Array<[string, string]>) => ({
            dataType: 'list',
            data: tables.map(([name, type], i) => ({
              dataType: 'dict',
              data: {
                name, type,
                geojson: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: square(i, i), properties: {} }] },
              },
            })),
          });
          const PARKS_AND_ROADS = { map: { layerRefs: [{ dataRef: 'table_osm_parks' }, { dataRef: 'table_osm_roads' }] } };

          test("a map of parks and roads gets the load's surface first, though it does not draw it", async () => {
            await run(
              osmTables(['table_osm_surface', 'surface'], ['table_osm_parks', 'parks'], ['table_osm_roads', 'roads']),
              PARKS_AND_ROADS,
            );
            expect(handed()).toEqual(['table_osm_surface', 'table_osm_parks', 'table_osm_roads']);
          });

          test('the surface goes first when the load lists it last', async () => {
            await run(
              osmTables(['table_osm_parks', 'parks'], ['table_osm_roads', 'roads'], ['table_osm_surface', 'surface']),
              PARKS_AND_ROADS,
            );
            expect(handed()).toEqual(['table_osm_surface', 'table_osm_parks', 'table_osm_roads']);
          });

          test("a layer brings its own load's surface, not another load's", async () => {
            // Two OSM loads, the second named with the first's name at its start.
            await run(
              osmTables(
                ['table_osm_surface', 'surface'], ['table_osm_parks', 'parks'],
                ['table_osm_chicago_surface', 'surface'], ['table_osm_chicago_parks', 'parks'],
              ),
              { map: { layerRefs: [{ dataRef: 'table_osm_chicago_parks' }] } },
            );
            expect(handed()).toEqual(['table_osm_chicago_surface', 'table_osm_chicago_parks']);
          });

          test("a Discovery download's layers, keyed by layer, bring its surface first too", async () => {
            // An OpenStreetMap download's group loader returns its layers in a
            // dict keyed by layer, each frame typed by its own metadata.
            const layer = (kind: string, i: number) => ({
              dataType: 'geodataframe',
              data: {
                type: 'FeatureCollection',
                metadata: { layerType: kind },
                features: [{ type: 'Feature', geometry: square(i, i), properties: {} }],
              },
            });
            await run(
              { dataType: 'dict', data: { surface: layer('surface', 0), parks: layer('parks', 1), roads: layer('roads', 2) } },
              { map: { layerRefs: [{ dataRef: 'parks' }, { dataRef: 'roads' }] } },
            );
            expect(handed()).toEqual(['surface', 'parks', 'roads']);
          });
        });

        test('a layer that names no table of the input blames the document, listing every table it brings', async () => {
          const setOutput = jest.fn();
          const result = await callBehavior(
            useAutkGrammarBehavior,
            { outputCallback: jest.fn(), input: { dataType: 'dict', data: { a: cells(0, 0), b: cells(1, 1) } } as any },
            { setOutput },
          );
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'c' }] } }));
          });
          const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
          expect(errCall![0].kind).toBe('empty-render:no-layers');
          expect(errCall![0].content).toContain('(asked for: c; available: a, b)');
        });

        test('a compute step hands on every layer it gets, named or not', async () => {
          const outputCallback = jest.fn();
          const result = await callBehavior(useAutkGrammarBehavior, {
            outputCallback,
            input: { dataType: 'dict', data: { a: cells(0, 0), b: cells(1, 1) } } as any,
          });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({ compute: [] }));
          });
          const passedOn = outputCallback.mock.calls[0]?.[1];
          expect(passedOn?.dataType).toBe('outputs');
          expect(passedOn.data.map((layer: any) => layer.layerName)).toEqual(['a', 'b']);
        });
      });

      test('a compute step reads its input once', async () => {
        api().fetchData.mockResolvedValue({
          dataType: 'geodataframe',
          data: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: point(0, 0), properties: {} }] },
        });
        const result = await callBehavior(useAutkGrammarBehavior, {
          outputCallback: jest.fn(),
          input: { path: 'art-in', dataType: 'geodataframe' } as any,
        });
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ compute: [] }));
        });
        expect(api().fetchData.mock.calls.filter((c: any[]) => c[0] === 'art-in')).toHaveLength(1);
      });

      test('a DataFrame with no geometry column is refused with the reason, blaming the upstream', async () => {
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          {
            outputCallback: jest.fn(),
            input: { dataType: 'dataframe', data: { zone: ['n'], pop: [3] } } as any,
          },
          { setOutput },
        );
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const constructed = AutkGrammar.mock.calls.length;
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } }));
        });
        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall![0].kind).toBe('empty-render:no-input-rows');
        expect(errCall![0].content).toContain('input_0 has no geometry column');
        expect(errCall![0].content).toContain('not at fault');
        // Nothing drawable, so the grammar is never handed the document.
        expect(AutkGrammar.mock.calls.length).toBe(constructed);
      });

      test('an input type it cannot read says so', async () => {
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), input: { path: 'art-s', dataType: 'str' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } }));
        });
        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall![0].content).toContain('str is not a valid input type for the Autark node.');
        expect(api().fetchData.mock.calls.filter((c: any[]) => c[0] === 'art-s')).toHaveLength(0);
      });

      // A map's flowData reads the columns of its trips by name, so their rows
      // reach autk-db as a JSON table of their own (utils/autkInput
      // tripsForMaps): a DataFrame of trips needs no geometry.
      describe("the trips a map's flowData reads", () => {
        const ENDS = { origin: ['ox', 'oy'], destination: ['dx', 'dy'] };
        const TRIPS = [{ ox: 0.1, oy: 0.2, dx: 1.1, dy: 1.2 }, { ox: 0.3, oy: 0.4, dx: 1.3, dy: 1.4 }];
        const ZONES = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: point(0, 0), properties: { zone: 'n' } }] };
        const errorsIn = (setOutput: jest.Mock) =>
          setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error').map((c: any[]) => c[0].content);

        test("a node's DataFrame of them goes as that table alone, beside the layer", async () => {
          const setOutput = jest.fn();
          const frame = { dataType: 'dataframe', data: { ox: [0.1, 0.3], oy: [0.2, 0.4], dx: [1.1, 1.3], dy: [1.2, 1.4], fare: [9, 8] } };
          const result = await callBehavior(
            useAutkGrammarBehavior,
            {
              outputCallback: jest.fn(),
              input: { dataType: 'outputs', data: [{ dataType: 'geodataframe', data: ZONES }, frame] } as any,
            },
            { setOutput },
          );
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              map: { flowData: { dataRef: 'input_1', ...ENDS, limit: 10 }, layerRefs: [{ dataRef: 'input_0' }] },
            }));
          });
          expect(errorsIn(setOutput)).toEqual([]);
          const { data, map } = lastRunSpec();
          expect(data.map((s: any) => s.outputTableName)).toEqual(['input_0', 'input_1_trips']);
          expect(data[1]).toEqual({ type: 'json', jsonObject: TRIPS, outputTableName: 'input_1_trips' });
          expect(map.flowData).toEqual({ dataRef: 'input_1_trips', ...ENDS, limit: 10 });
        });

        // A table the document loads keeps its place, which a layer, a plot or
        // a pass reads. The sandbox hands a CSV's rows on as features with no
        // geometry (autkDataCompile's plainTableRecord).
        const loadingTrips = async (flowData: object) => {
          api().fetchData.mockImplementation(async (path: string) => (path === 'art-trips'
            ? { dataType: 'list', data: [
              { dataType: 'dict', data: { name: 'zones', type: 'points', geojson: ZONES } },
              { dataType: 'dict', data: { name: 'trips', geojson: {
                type: 'FeatureCollection',
                features: TRIPS.map((properties) => ({ type: 'Feature', geometry: null, properties })),
              } } },
            ] }
            : { data: {}, dataType: 'dataframe' }));
          const interpretCode = jest.fn(
            (_unresolved, _code, _input, _inputTypes, cb) =>
              cb({ stdout: [], stderr: '', output: { path: 'art-trips', dataType: 'list' } }),
          );
          const setOutput = jest.fn();
          const result = await callBehavior(
            useAutkGrammarBehavior, { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any }, { setOutput },
          );
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              data: [
                { type: 'geojson', outputTableName: 'zones', geojsonObject: ZONES },
                { type: 'csv', outputTableName: 'trips', csvObject: [Object.keys(TRIPS[0]), ...TRIPS.map(Object.values)] },
              ],
              map: { flowData, layerRefs: [{ dataRef: 'zones' }] },
            }));
          });
          return errorsIn(setOutput);
        };

        test('a table of them the document loads goes again as one', async () => {
          expect(await loadingTrips({ dataRef: 'trips', ...ENDS })).toEqual([]);
          const { data, map } = lastRunSpec();
          expect(data.map((s: any) => [s.type, s.outputTableName]))
            .toEqual([['geojson', 'zones'], ['geojson', 'trips'], ['json', 'trips_trips']]);
          expect(data[2].jsonObject).toEqual(TRIPS);
          expect(map.flowData).toEqual({ dataRef: 'trips_trips', ...ENDS });
        });

        test('a column no row of them has fails the node, named', async () => {
          expect(await loadingTrips({ dataRef: 'trips', ...ENDS, origin: ['olon', 'oy'] }))
            .toEqual([expect.stringContaining('flowData names olon, which no row of trips has.')]);
        });
      });

      test('a raster is loaded into the grammar\'s own database with loadGeoTiff, at its own size, nearest, and drawn', async () => {
        const { fetchRaster } = jest.requireMock('../../../services/api') as { fetchRaster: jest.Mock };
        const bytes = new ArrayBuffer(16);
        fetchRaster.mockResolvedValueOnce({
          ok: true,
          bytes,
          meta: {
            width: 40, height: 30, count: 1, crs: 'EPSG:32616', crsWkt: null,
            transform: [30, 0, 447000, 0, -30, 4637000], nodata: -9999,
          },
        });
        mockAutkDbLoadGeoTiff.mockClear();
        // The grammar as autk-grammar builds it: its engine hands each data
        // source to its data adapter, threading the database through, and a
        // host's own adapter around it (`wrapDataAdapter`) comes first.
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        let runSpec: any = null;
        let mapLayer: any = null;
        const resolved: any[] = [];
        AutkGrammar.mockImplementationOnce((_targets: unknown, options?: any) => {
          const grammar: any = { data: {} };
          const own = { resolveSource: jest.fn(async (db: any) => db), resolveWorkspaces: jest.fn(async (db: any) => db) };
          grammar.dataAdapter = options?.wrapDataAdapter ? options.wrapDataAdapter(own) : own;
          grammar.run = jest.fn(async (spec: any) => {
            runSpec = spec;
            let db: any;
            for (const source of spec.data) {
              db = await grammar.dataAdapter.resolveSource(db, source);
              resolved.push(db);
            }
            // Its map then asks the database for each layer it draws.
            mapLayer = await db.getLayer(spec.map.layerRefs[0].dataRef);
          });
          return grammar;
        });
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), input: { path: 'art-r', dataType: 'raster' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'band_1' }] } }));
        });

        expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeUndefined();
        expect(api().fetchData.mock.calls.filter((c: any[]) => c[0] === 'art-r')).toHaveLength(0);
        expect(fetchRaster).toHaveBeenCalledWith('art-r', expect.objectContaining({ maxCells: 4096 * 4096 }));
        expect(runSpec.data.map((s: any) => [s.type, s.outputTableName])).toEqual([['curio-raster', 'input_0']]);
        expect(mockAutkDbLoadGeoTiff).toHaveBeenCalledWith({
          geotiffArrayBuffer: bytes,
          outputTableName: 'input_0',
          sourceCrs: 'EPSG:32616',
          maxRasterCells: 1200,
          resampleMethod: 'nearest',
        });
        // The database the raster went into is the one the grammar's map reads,
        // and the map gets the raster as it is, at its own extent, by which
        // autk-map places a map that starts with it (autkRasters.test.ts).
        expect(resolved[0]?.loadGeoTiff).toBeDefined();
        expect(mapLayer.bbox).toEqual([-9785700, 5106000, -9781700, 5110000]);
        expect(mapLayer.features).toHaveLength(1);
        expect(mapLayer.features[0].geometry).toBeNull();
        expect(setOutput.mock.calls.map((c: any[]) => c[0]?.code)).toContain('success');
      });

      // A heatmap a data section builds, as the sandbox's loader hands it on
      // (compileDataSpecToAutkDbJs): the layers' records, then the heatmap in
      // its envelope, each item of the list in the `dict` envelope /get
      // answers it in. 3 columns by 2 rows of 500 m, rows from south to north.
      const HEAT_BBOX = [-9785700, 5106000, -9784200, 5107000];
      const heatList = () => ({
        dataType: 'list',
        data: [
          {
            dataType: 'dict',
            data: {
              name: 'readings',
              type: 'points',
              geojson: {
                type: 'FeatureCollection',
                crs: { type: 'name', properties: { name: 'urn:ogc:def:crs:EPSG::3395' } },
                features: [{ type: 'Feature', geometry: point(-9785000, 5106500), properties: { db: 61 } }],
              },
            },
          },
          {
            dataType: 'dict',
            data: {
              dataType: 'raster',
              layerName: 'density',
              data: {
                type: 'FeatureCollection',
                bbox: HEAT_BBOX,
                grid: { crs: 'EPSG:3395', width: 3, height: 2, originX: -9785700, originY: 5107000, resX: 500, resY: -500 },
                features: [{
                  type: 'Feature',
                  geometry: null,
                  properties: {
                    rasterResX: 3,
                    rasterResY: 2,
                    bands: [{ id: 'band_1', label: 'count_readings' }],
                    band_1: { float32le: Buffer.from(Float32Array.from([0, 1, 2, 2, 1, 0]).buffer).toString('base64') },
                  },
                }],
              },
            },
          },
        ],
      });
      // What the grammar's database reads the heatmap back as once Curio loaded
      // it with loadGeoTiff: its own extent, its band labelled by its id.
      const heatAsLoaded = () => ({
        type: 'FeatureCollection',
        bbox: HEAT_BBOX,
        features: [{
          type: 'Feature',
          geometry: null,
          properties: { rasterResX: 3, rasterResY: 2, bands: [{ id: 'band_1', label: 'band_1' }], band_1: new Float32Array(6) },
        }],
      });
      // The grammar as autk-grammar builds it: each data source through its
      // data adapter, a host's own around it first (`wrapDataAdapter`), then
      // its map reads the raster table with getRaster. The sandbox's list is
      // what /get answers for the artifact `art-heat`. Every mock is put back
      // afterwards, whatever the test reached.
      async function drawingHeatmaps(table: string, run: (drawn: { spec: any; raster: any }) => Promise<void>) {
        const drawn: { spec: any; raster: any } = { spec: null, raster: null };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        const getRasterAsBefore = mockAutkDbGetRaster.getMockImplementation()!;
        AutkGrammar.mockImplementation((_targets: unknown, options?: any) => {
          const grammar: any = { data: {} };
          const own = { resolveSource: jest.fn(async (db: any) => db), resolveWorkspaces: jest.fn(async (db: any) => db) };
          grammar.dataAdapter = options?.wrapDataAdapter ? options.wrapDataAdapter(own) : own;
          grammar.run = jest.fn(async (spec: any) => {
            drawn.spec = spec;
            let db: any;
            for (const source of spec.data) db = await grammar.dataAdapter.resolveSource(db, source);
            drawn.raster = await db.getRaster(table);
          });
          return grammar;
        });
        mockAutkDbGetRaster.mockImplementation(() => Promise.resolve(heatAsLoaded() as any));
        api().fetchData.mockImplementation(async (path: string) => (
          path === 'art-heat' ? heatList() : { data: {}, dataType: 'dataframe' }
        ));
        mockAutkDbLoadGeoTiff.mockClear();
        try {
          await run(drawn);
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
          mockAutkDbGetRaster.mockImplementation(getRasterAsBefore);
        }
      }

      test('a heatmap the data section builds is drawn as every raster is: at its own extent, its cells opaque, its band named as it was made', () => drawingHeatmaps('density', async (drawn) => {
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-heat', dataType: 'list' } }),
        );
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [
              { type: 'geojson', outputTableName: 'readings', geojsonObject: { type: 'FeatureCollection', features: [] } },
              { type: 'heatmap', joinDataRef: 'readings', outputTableName: 'density', near: { distance: 400 }, grid: { rows: 2, columns: 3 } },
            ],
            map: { layerRefs: [{ dataRef: 'density', getFnv: 'count.readings' }] },
          }));
        });

        expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeUndefined();
        // The sandbox built it: the code it was sent imports the grammar's ./data entry.
        expect(interpretCode.mock.calls[0][1]).toContain("import { createDataAdapter } from '@urban-toolkit/autk-grammar/data';");
        // The grammar is handed a raster of Curio's own, loaded at its own size, in its CRS.
        expect(drawn.spec.data.map((s: any) => [s.type, s.outputTableName])).toEqual([
          ['curio-raster', 'density'],
          ['geojson', 'readings'],
        ]);
        expect(mockAutkDbLoadGeoTiff).toHaveBeenCalledWith(expect.objectContaining({
          outputTableName: 'density', sourceCrs: 'EPSG:3395', maxRasterCells: 6, resampleMethod: 'nearest',
        }));
        // Every cell opaque, as every raster layer is drawn.
        expect(drawn.spec.map.layerRefs).toEqual([
          { dataRef: 'density', getFnv: 'count.readings', transferFunction: { opacityMin: 1, opacityMax: 1 } },
        ]);
        // The map reads it as it is, at its own extent, its band labelled as
        // the heatmap made it, which `count.readings` names.
        expect(drawn.raster.bbox).toEqual(HEAT_BBOX);
        expect(drawn.raster.features).toHaveLength(1);
        expect(drawn.raster.features[0].geometry).toBeNull();
        expect(drawn.raster.features[0].properties.bands).toEqual([{ id: 'band_1', label: 'count_readings' }]);
        expect(setOutput.mock.calls.map((c: any[]) => c[0]?.code)).toContain('success');
      }));

      test('a heatmap an upstream Autark node hands on after its layers is drawn by its table\'s name', () => drawingHeatmaps('density', async (drawn) => {
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), input: { path: 'art-heat', dataType: 'list' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'density', getFnv: 'count.readings' }] } }));
        });

        expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeUndefined();
        expect(drawn.spec.data.map((s: any) => [s.type, s.outputTableName])).toEqual([['curio-raster', 'density']]);
        expect(mockAutkDbLoadGeoTiff).toHaveBeenCalledWith(expect.objectContaining({
          outputTableName: 'density', sourceCrs: 'EPSG:3395', maxRasterCells: 6,
        }));
        expect(drawn.raster.features[0].properties.bands).toEqual([{ id: 'band_1', label: 'count_readings' }]);
        expect(drawn.raster.features).toHaveLength(1);
      }));

      test('a raster too large to load is not drawn, and the node says to crop it', async () => {
        const { fetchRaster } = jest.requireMock('../../../services/api') as { fetchRaster: jest.Mock };
        fetchRaster.mockResolvedValueOnce({
          ok: false, status: 413, message: 'the raster is 6000 by 6000 cells',
          meta: { width: 6000, height: 6000, count: 1, crs: 'EPSG:32616', transform: [1, 0, 0, 0, -1, 0] },
        });
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const constructed = AutkGrammar.mock.calls.length;
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), input: { path: 'art-big', dataType: 'raster' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } }));
        });
        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall![0].kind).toBe('empty-render:no-input-rows');
        expect(errCall![0].content).toContain('input_0 is 6000 by 6000 cells');
        expect(errCall![0].content).toContain('Crop it in the node that makes it');
        expect(AutkGrammar.mock.calls.length).toBe(constructed);
      });

      test('an empty layer from an Autark data node reaches a compute step as an empty table', async () => {
        // The data node's artifact, as /get returns it: a list of layer
        // records, where a layer the load found empty has no feature list.
        api().fetchData.mockResolvedValue({
          dataType: 'list',
          data: [
            { dataType: 'dict', data: { name: 'table_osm_roads', type: 'roads', geojson: {
              type: 'FeatureCollection', features: [{ type: 'Feature', geometry: point(0, 0), properties: {} }] } } },
            { dataType: 'dict', data: { name: 'table_osm_water', type: 'water', geojson: {
              type: 'FeatureCollection', features: null } } },
          ],
        });
        const setOutput = jest.fn();
        const outputCallback = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback, input: { path: 'art-db', dataType: 'list' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ compute: [] }));
        });
        expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeUndefined();
        // One layer left, so it is passed on as a single frame.
        const passedOn = outputCallback.mock.calls[0]?.[1];
        expect(passedOn).toMatchObject({ dataType: 'geodataframe', layerName: 'table_osm_roads' });
      });

      test('a compute step with nothing it can read passes nothing on', async () => {
        const setOutput = jest.fn();
        const outputCallback = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback, input: { dataType: 'dataframe', data: { pop: [3] } } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ compute: [] }));
        });
        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall![0].kind).toBe('empty-render:no-input-rows');
        expect(errCall![0].content).toContain('has no geometry column');
        expect(outputCallback).not.toHaveBeenCalled();
      });

      test('a data step does not read its input', async () => {
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } }),
        );
        const result = await callBehavior(useAutkGrammarBehavior, {
          outputCallback: jest.fn(),
          jsInterpreter: { interpretCode } as any,
          input: { path: 'art-in', dataType: 'geodataframe' } as any,
        });
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{ type: 'osm', pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
                     outputTableName: 'table_osm', autoLoadLayers: { layers: ['parks'] } }],
          }));
        });
        expect(api().fetchData.mock.calls.filter((c: any[]) => c[0] === 'art-in')).toHaveLength(0);
      });

      // A GeoTIFF a data section loads, as the sandbox's loader hands it on
      // (compileDataSpecToAutkDbJs): in its envelope, the list's one item in
      // the `dict` envelope /get answers it in. 4 columns by 3 rows of 5.5 by
      // 5 km over Niterói, rows from south to north, two of its bands.
      test('a GeoTIFF the data section loads is drawn as every raster is: at its own extent, its cells opaque, its bands named as they were read', async () => {
        const bbox = [-4802000, -2604000, -4780000, -2589000];
        const bands = [{ id: 'band_1', label: 'band_1' }, { id: 'band_2', label: 'band_2' }];
        const wire = (values: number[]) => ({ float32le: Buffer.from(Float32Array.from(values).buffer).toString('base64') });
        api().fetchData.mockImplementation(async (path: string) => (path === 'art-tif' ? {
          dataType: 'list',
          data: [{
            dataType: 'dict',
            data: {
              dataType: 'raster',
              layerName: 'lst',
              data: {
                type: 'FeatureCollection',
                bbox,
                grid: { crs: 'EPSG:3395', width: 4, height: 3, originX: -4802000, originY: -2589000, resX: 5500, resY: -5000 },
                features: [{
                  type: 'Feature',
                  geometry: null,
                  properties: {
                    rasterResX: 4,
                    rasterResY: 3,
                    bands,
                    band_1: wire([27.5, 28, 28.5, 29, 29.5, 30, 30.5, 31, 31.5, 32, 32.5, 33]),
                    band_2: wire([26.5, 27, 27.5, 28, 28.5, 29, 29.5, 30, 30.5, 31, 31.5, 32]),
                  },
                }],
              },
            },
          }],
        } : { data: {}, dataType: 'dataframe' }));
        // The grammar as autk-grammar builds it: each data source through its
        // data adapter, a host's own around it first (`wrapDataAdapter`), then
        // its map reads the raster table with getRaster, which the grammar's
        // database answers, once Curio loaded the raster with loadGeoTiff, at
        // its own extent, its bands labelled by their ids. Every mock is put
        // back afterwards, whatever the test reached.
        const drawn: { spec: any; raster: any } = { spec: null, raster: null };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        const getRasterAsBefore = mockAutkDbGetRaster.getMockImplementation()!;
        AutkGrammar.mockImplementation((_targets: unknown, options?: any) => {
          const grammar: any = { data: {} };
          const own = { resolveSource: jest.fn(async (db: any) => db), resolveWorkspaces: jest.fn(async (db: any) => db) };
          grammar.dataAdapter = options?.wrapDataAdapter ? options.wrapDataAdapter(own) : own;
          grammar.run = jest.fn(async (spec: any) => {
            drawn.spec = spec;
            let db: any;
            for (const source of spec.data) db = await grammar.dataAdapter.resolveSource(db, source);
            drawn.raster = await db.getRaster('lst');
          });
          return grammar;
        });
        mockAutkDbGetRaster.mockImplementation(() => Promise.resolve({
          type: 'FeatureCollection',
          bbox,
          features: [{
            type: 'Feature',
            geometry: null,
            properties: { rasterResX: 4, rasterResY: 3, bands, band_1: new Float32Array(12), band_2: new Float32Array(12) },
          }],
        } as any));
        mockAutkDbLoadGeoTiff.mockClear();
        try {
          const interpretCode = jest.fn(
            (_unresolved, _code, _input, _inputTypes, cb) =>
              cb({ stdout: [], stderr: '', output: { path: 'art-tif', dataType: 'list' } }),
          );
          const setOutput = jest.fn();
          const result = await callBehavior(
            useAutkGrammarBehavior,
            { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
            { setOutput },
          );
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              data: [{ type: 'geotiff', geotiffFileUrl: 'docs/examples/data/niteroi_lst_verao_2001_2024.tif', outputTableName: 'lst' }],
              map: { layerRefs: [{ dataRef: 'lst', getFnv: 'band_2', colorMapInterpolator: 'interpolateYlOrRd' }] },
            }));
          });

          expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeUndefined();
          // The sandbox loaded it: the code it was sent imports the grammar's
          // ./data entry and fetches the file from the backend's /file/ route.
          const code = interpretCode.mock.calls[0][1];
          expect(code).toContain("import { createDataAdapter } from '@urban-toolkit/autk-grammar/data';");
          expect(code).toContain(`"geotiffFileUrl":"${SANDBOX_BACKEND_URL_TOKEN}/file/docs/examples/data/niteroi_lst_verao_2001_2024.tif"`);
          // The grammar is handed a raster of Curio's own, loaded at its own
          // size, cell for cell, in the CRS of the grid its cells lie on.
          expect(drawn.spec.data.map((s: any) => [s.type, s.outputTableName])).toEqual([['curio-raster', 'lst']]);
          expect(mockAutkDbLoadGeoTiff).toHaveBeenCalledWith(expect.objectContaining({
            outputTableName: 'lst', sourceCrs: 'EPSG:3395', maxRasterCells: 12, resampleMethod: 'nearest',
          }));
          // Every cell opaque, as every raster layer is drawn.
          expect(drawn.spec.map.layerRefs).toEqual([{
            dataRef: 'lst', getFnv: 'band_2', colorMapInterpolator: 'interpolateYlOrRd',
            transferFunction: { opacityMin: 1, opacityMax: 1 },
          }]);
          // The map reads it as it is, at its own extent, by which a map that
          // starts with it is placed, its bands named as they were read.
          expect(drawn.raster.bbox).toEqual(bbox);
          expect(drawn.raster.features).toHaveLength(1);
          expect(drawn.raster.features[0].geometry).toBeNull();
          expect(drawn.raster.features[0].properties.bands).toEqual(bands);
          expect(setOutput.mock.calls.map((c: any[]) => c[0]?.code)).toContain('success');
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
          mockAutkDbGetRaster.mockImplementation(getRasterAsBefore);
        }
      });

      // A map that draws an Autark data node's GeoTIFF, then its parks and
      // roads, as example 36's does. autk-map draws a layer of a base-map type
      // (surface, parks, water, roads) under every raster whatever the map's
      // order, and every raster cell is opaque, so the GeoTIFF hid them: the
      // map drew the temperature alone. The parks and roads are handed to the
      // grammar as plain geometry, which autk-map draws in the map's order.
      test('the parks and roads a map lists after a GeoTIFF reach the grammar as plain geometry, drawn over it', async () => {
        const wire = (values: number[]) => ({ float32le: Buffer.from(Float32Array.from(values).buffer).toString('base64') });
        const area = (x: number) => ({
          type: 'Polygon',
          coordinates: [[[x, -2596000], [x + 1000, -2596000], [x + 1000, -2595000], [x, -2595000], [x, -2596000]]],
        });
        api().fetchData.mockImplementation(async (path: string) => (path === 'art-lst' ? {
          dataType: 'list',
          data: [
            { dataType: 'dict', data: { name: 'table_osm_parks', type: 'parks', geojson: {
              type: 'FeatureCollection', features: [{ type: 'Feature', geometry: area(-4790000), properties: {} }] } } },
            { dataType: 'dict', data: { name: 'table_osm_roads', type: 'roads', geojson: {
              type: 'FeatureCollection',
              features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [[-4795000, -2595000], [-4785000, -2595000]] }, properties: {} }] } } },
            { dataType: 'dict', data: {
              dataType: 'raster',
              layerName: 'lst',
              data: {
                type: 'FeatureCollection',
                bbox: [-4802000, -2604000, -4780000, -2589000],
                grid: { crs: 'EPSG:3395', width: 2, height: 1, originX: -4802000, originY: -2589000, resX: 11000, resY: -15000 },
                features: [{
                  type: 'Feature',
                  geometry: null,
                  properties: { rasterResX: 2, rasterResY: 1, bands: [{ id: 'band_1', label: 'band_1' }], band_1: wire([30, 31]) },
                }],
              },
            } },
          ],
        } : { data: {}, dataType: 'dataframe' }));
        const drawn: { spec: any } = { spec: null };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        AutkGrammar.mockImplementation(() => {
          const grammar: any = { data: {} };
          grammar.run = jest.fn(async (spec: any) => { drawn.spec = spec; });
          return grammar;
        });
        try {
          const setOutput = jest.fn();
          const result = await callBehavior(
            useAutkGrammarBehavior,
            { outputCallback: jest.fn(), input: { path: 'art-lst', dataType: 'list' } as any },
            { setOutput },
          );
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              map: { layerRefs: [
                { dataRef: 'lst', getFnv: 'band_1', colorMapInterpolator: 'interpolateYlOrRd' },
                { dataRef: 'table_osm_parks', color: '#2ca02c', opacity: 0.45 },
                { dataRef: 'table_osm_roads', color: '#4d4d4d' },
              ] },
            }));
          });

          expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeUndefined();
          const handed = Object.fromEntries((drawn.spec.data as any[]).map((s: any) => [s.outputTableName, s]));
          expect(handed.lst.type).toBe('curio-raster');
          expect(handed.table_osm_parks).toMatchObject({ type: 'geojson' });
          expect(handed.table_osm_parks.layerType).toBeUndefined();
          expect(handed.table_osm_roads.layerType).toBeUndefined();
          // The map's order is the document's.
          expect(drawn.spec.map.layerRefs.map((ref: any) => ref.dataRef)).toEqual(['lst', 'table_osm_parks', 'table_osm_roads']);
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
        }
      });

      // A GPGPU pass computes one value for each feature of its table, and a
      // raster holds all its cells in one feature, so a pass over a raster
      // fails the node before anything is loaded, computed or drawn, naming
      // the pass and the raster (contracts/autkGrammar autkRasterPassProblem).
      const warming = (dataRef: string, band: string) => ({
        dataRef, attributes: { t: band }, outputColumns: ['warming'], wgslFunction: 'return t;',
      });

      test('a compute pass over the GeoTIFF the document loads fails the node before anything runs, naming the pass and the raster', async () => {
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-tif', dataType: 'list' } }),
        );
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarsBefore = AutkGrammar.mock.calls.length;
        const setOutput = jest.fn();
        const outputCallback = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback, jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{
              type: 'geotiff', geotiffFileUrl: 'docs/examples/data/niteroi_lst_verao_2001_2024.tif',
              outputTableName: 'lst', resampleMethod: 'nearest',
            }],
            compute: [warming('lst', 'band_24')],
            map: { layerRefs: [{ dataRef: 'lst', getFnv: 'band_24' }] },
          }));
        });
        const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
        expect(errors.map((c: any[]) => c[0].content)).toEqual([
          'This spec uses a compute pass over the raster "lst" at compute[0], which Curio does not run yet.',
        ]);
        expect(interpretCode).not.toHaveBeenCalled();
        expect(AutkGrammar.mock.calls.length).toBe(grammarsBefore);
        expect(outputCallback).not.toHaveBeenCalled();
      });

      test('a compute pass over a raster the input brings fails a map the same way', async () => {
        const { fetchRaster } = jest.requireMock('../../../services/api') as { fetchRaster: jest.Mock };
        // A map reads its input's raster as GeoTIFF bytes.
        fetchRaster.mockResolvedValueOnce({
          ok: true,
          bytes: new ArrayBuffer(16),
          meta: {
            width: 40, height: 30, count: 1, crs: 'EPSG:32616', crsWkt: null,
            transform: [100, 0, 447000, 0, -100, 4637000], nodata: -9999,
          },
        });
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarsBefore = AutkGrammar.mock.calls.length;
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), input: { path: 'art-r', dataType: 'raster' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            compute: [warming('input_0', 'band_1')],
            map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'band_1' }] },
          }));
        });
        const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
        expect(errors.map((c: any[]) => c[0].content)).toEqual([
          'This spec uses a compute pass over the raster "input_0" at compute[0], which Curio does not run yet.',
        ]);
        expect(AutkGrammar.mock.calls.length).toBe(grammarsBefore);
      });

      test('a compute pass over a raster the input brings fails a compute step the same way, and nothing is handed on', async () => {
        const setOutput = jest.fn();
        const outputCallback = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback, input: { path: 'art-r', dataType: 'raster' } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ compute: [warming('input_0', 'band_1')] }));
        });
        const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
        expect(errors.map((c: any[]) => c[0].content)).toEqual([
          'This spec uses a compute pass over the raster "input_0" at compute[0], which Curio does not run yet.',
        ]);
        expect(outputCallback).not.toHaveBeenCalled();
      });

      // A GeoTIFF wider than a map holds (8192 cells on a side), as the
      // sandbox's loader hands it on: autk-db shrinks one to the source's
      // maxRasterCells as it loads it, so that is what the node says to lower.
      test('a GeoTIFF the data section loads too large to draw says to lower its source\'s maxRasterCells', async () => {
        const width = 9000;
        api().fetchData.mockImplementation(async (path: string) => (path === 'art-wide' ? {
          dataType: 'list',
          data: [{
            dataType: 'dict',
            data: {
              dataType: 'raster',
              layerName: 'lst',
              data: {
                type: 'FeatureCollection',
                bbox: [-4802000, -2604000, -4780000, -2603000],
                grid: { crs: 'EPSG:3395', width, height: 1, originX: -4802000, originY: -2603000, resX: 22000 / width, resY: -1000 },
                features: [{
                  type: 'Feature',
                  geometry: null,
                  properties: {
                    rasterResX: width,
                    rasterResY: 1,
                    bands: [{ id: 'band_1', label: 'band_1' }],
                    band_1: { float32le: Buffer.from(new Float32Array(width).fill(30).buffer).toString('base64') },
                  },
                }],
              },
            },
          }],
        } : { data: {}, dataType: 'dataframe' }));
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-wide', dataType: 'list' } }),
        );
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarsBefore = AutkGrammar.mock.calls.length;
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{
              type: 'geotiff', geotiffFileUrl: 'docs/examples/data/wide.tif', outputTableName: 'lst',
              maxRasterCells: 20000000,
            }],
            map: { layerRefs: [{ dataRef: 'lst', getFnv: 'band_1' }] },
          }));
        });
        const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
        expect(errors.map((c: any[]) => c[0].content)).toEqual([
          'lst is 9000 by 1 cells, more than an Autark map loads at its own size (16777216 cells, 8192 on a side). '
          + 'Give its geotiff source a lower maxRasterCells, which shrinks it as it loads, and run the node again.',
        ]);
        expect(AutkGrammar.mock.calls.length).toBe(grammarsBefore);
      });
    });

    describe('empty-render counts', () => {
      const setOutputKinds = (setOutput: jest.Mock) =>
        setOutput.mock.calls.map((c: any[]) => c[0]?.kind).filter(Boolean);

      test('the default sandbox path counts nothing, so it claims nothing', async () => {
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } }),
        );
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{ type: 'osm', pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
                     outputTableName: 'table_osm', autoLoadLayers: { layers: ['parks'] } }],
          }));
        });
        const last = setOutput.mock.calls[setOutput.mock.calls.length - 1][0];
        expect(last.code).toBe('success');
        expect(last.content).toBe('Loaded 1 table: table_osm_parks');
        expect(last.content).not.toContain('undefined');
        expect(setOutputKinds(setOutput)).toEqual([]);
      });

      test('a data node whose own sources loaded zero rows reports empty-source', async () => {
        // The backend is down, so the in-browser load hands back layers in hand,
        // and the one it loaded is empty.
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: 'sandbox down', output: { path: '', dataType: 'str' } }),
        );
        mockAutkDbLoadOsm.mockReset();
        mockAutkDbLoadOsm.mockResolvedValue(undefined);
        mockAutkDbGetLayersMetadata.mockReset();
        mockAutkDbGetLayersMetadata.mockReturnValue([{ name: 'table_osm_parks', type: 'parks' }]);
        mockAutkDbGetLayer.mockResolvedValue({ type: 'FeatureCollection', features: [] });

        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{ type: 'osm', pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf', queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
                     outputTableName: 'table_osm', autoLoadLayers: { layers: ['parks'] } }],
          }));
        });

        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall).toBeTruthy();
        // Not `no-input-rows`: that would tell the harness to stop repairing a
        // document whose own source is what came back empty.
        expect(errCall![0].kind).toBe('empty-render:empty-source');
        expect(errCall![0].content).toContain('table_osm_parks (0 features)');

        mockAutkDbGetLayersMetadata.mockReset();
        mockAutkDbGetLayersMetadata.mockReturnValue([]);
      });

      test('a map whose upstream delivered nothing blames the upstream, not its layerRefs', async () => {
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), input: undefined as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            map: { layerRefs: [{ dataRef: 'table_osm_roads' }] },
          }));
        });

        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall).toBeTruthy();
        // No table arrived at all, so no name could have resolved: the node
        // that should feed this one is what must change.
        expect(errCall![0].kind).toBe('empty-render:no-input-rows');
        expect(errCall![0].content).not.toContain('does not produce');
      });

      test('a compute node fed an empty upstream reports no-input-rows', async () => {
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          {
            outputCallback: jest.fn(),
            input: { dataType: 'geodataframe', data: { type: 'FeatureCollection', features: [] } } as any,
          },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({ compute: [] }));
        });

        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall).toBeTruthy();
        // Counted before the empty layer was dropped: zero rows arrived, and
        // the compute document is not at fault for that.
        expect(errCall![0].kind).toBe('empty-render:no-input-rows');
        // Nor does the message go on to blame the spec for naming nothing.
        expect(errCall![0].content).toContain('not at fault');
        expect(errCall![0].content).not.toContain('names no');
      });

      test('a data node whose load found no tables says only that its sources were empty', async () => {
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: 'sandbox down', output: { path: '', dataType: 'str' } }),
        );
        mockAutkDbLoadOsm.mockReset();
        mockAutkDbLoadOsm.mockResolvedValue(undefined);
        mockAutkDbGetLayersMetadata.mockReset();
        mockAutkDbGetLayersMetadata.mockReturnValue([]);

        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { outputCallback: jest.fn(), jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{ type: 'osm', pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf', queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
                     outputTableName: 'table_osm', autoLoadLayers: { layers: ['parks'] } }],
          }));
        });

        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall).toBeTruthy();
        expect(errCall![0].kind).toBe('empty-render:empty-source');
        // The spec does name a table; the load just found no rows for it.
        expect(errCall![0].content).not.toContain('names no');
      });

      test('a map that drew one layer and dropped an empty one says so', async () => {
        const { fetchData } = require('../../../services/api');
        const { AutkGrammar } = require('@urban-toolkit/autk-grammar');
        let runSpec: any = null;
        (AutkGrammar as jest.Mock).mockReset();
        (AutkGrammar as jest.Mock).mockImplementation(() => ({
          run: jest.fn((s: any) => { runSpec = s; return Promise.resolve(); }),
          data: {},
        }));
        const point = { type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: {} };
        (fetchData as jest.Mock).mockResolvedValueOnce({
          dataType: 'list',
          data: [
            { dataType: 'dict', data: { name: 'roads', type: 'roads', geojson: { type: 'FeatureCollection', features: [point] } } },
            { dataType: 'dict', data: { name: 'parks', type: 'parks', geojson: { type: 'FeatureCollection', features: [] } } },
          ],
        });
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-mixed', dataType: 'list' } }),
        );
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{ type: 'osm', pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
                     outputTableName: 'table_osm', autoLoadLayers: { layers: ['roads', 'parks'] } }],
            map: { layerRefs: [{ dataRef: 'roads' }, { dataRef: 'parks' }] },
          }));
        });

        // Only the populated layer reached the grammar ...
        expect(runSpec.map.layerRefs).toEqual([{ dataRef: 'roads' }]);
        // ... and the run still succeeds, naming the layer it lost.
        const last = setOutput.mock.calls[setOutput.mock.calls.length - 1][0];
        expect(last.code).toBe('success');
        expect(last.content).toContain('drew 1 of 2 layers');
        expect(last.content).toContain('parks has no rows');
      });

      test('a map whose ref names its own EMPTY table blames the source, not the ref', async () => {
        const { fetchData } = require('../../../services/api');
        (fetchData as jest.Mock).mockResolvedValueOnce({
          dataType: 'list',
          data: [
            { dataType: 'dict', data: { name: 'parks', type: 'parks', geojson: { type: 'FeatureCollection', features: [] } } },
          ],
        });
        const interpretCode = jest.fn(
          (_unresolved, _code, _input, _inputTypes, cb) =>
            cb({ stdout: [], stderr: '', output: { path: 'art-empty', dataType: 'list' } }),
        );
        const setOutput = jest.fn();
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { jsInterpreter: { interpretCode } as any },
          { setOutput },
        );
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [{ type: 'osm', pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
                     outputTableName: 'table_osm', autoLoadLayers: { layers: ['parks'] } }],
            map: { layerRefs: [{ dataRef: 'parks' }] },
          }));
        });

        const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
        expect(errCall).toBeTruthy();
        // The table exists with zero rows: `no-layers` would claim the
        // document names data the dataflow does not produce.
        expect(errCall![0].kind).toBe('empty-render:empty-source');
      });
    });

    // Regression: the flaky 06-back-bay-road-sunlight failure. The backend
    // data load occasionally returns no artifact; the node then fell back to an
    // in-browser AutkDb load whose PBF fetch 404'd, and autk-db crashed with
    // "Cannot read properties of null (reading 'length')" — surfaced to the user
    // as an opaque error with no hint at the real (backend) cause. The fix:
    // retry the backend load once, and when both paths fail, report BOTH reasons
    // instead of letting a null-deref escape.
    test('data-only node: backend failure retries once, then surfaces an attributed error (no null crash)', async () => {
      // Backend load always fails (no output.path) with a known stderr.
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'sandbox boom', output: { path: '', dataType: 'str' } }),
      );
      // In-browser fallback also fails: the PBF load rejects (mirrors the 404),
      // and no tables result — loadSpecLayers must report this, not crash.
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockRejectedValue(new Error('HTTP error! Status: 404'));
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);

      const setOutput = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any },
        { setOutput },
      );

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'osm',
            pbfFileUrl: 'docs/examples/data/back_bay.osm.pbf',
            queryArea: { geocodeArea: 'Boston', areas: ['Back Bay'] },
            outputTableName: 'table_osm',
            autoLoadLayers: { layers: ['surface'] },
          }],
          // no map / plot => data-only node
        }));
      });

      // The backend load was retried once (2 attempts total) before falling back.
      expect(interpretCode).toHaveBeenCalledTimes(2);

      // The node ends in error with an ATTRIBUTED message carrying BOTH reasons …
      const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
      expect(errCall).toBeTruthy();
      expect(errCall![0].content).toContain('sandbox boom');
      expect(errCall![0].content).toContain('404');
      // … and never the opaque autk-db null-deref the user used to see.
      expect(errCall![0].content).not.toContain("reading 'length'");

      // Restore defaults so the persistent rejection can't leak to later tests.
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);
    });

    // Regression for #248. autk-db's loadOsm walks autoLoadLayers.layers in
    // order and lets a per-layer failure propagate, so a throw partway leaves
    // the earlier tables registered and the later ones absent. Both loaders
    // check getLayersMetadata() against the tables the spec asks for, so the
    // node that ran the load fails, instead of a spatialQuery two nodes
    // downstream reporting "Table table_osm_roads not found".
    test('data-only node: a SHORT load fails the node and names the missing table (#248)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'sandbox short load', output: { path: '', dataType: 'str' } }),
      );
      // The exact #248 state: the load broke partway (a recorded reason) and
      // three of the four requested layers exist. `roads` is last in the spec,
      // so `roads` is the one that goes missing.
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockRejectedValue(new Error('undici assert(!this.paused)'));
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([
        { name: 'table_osm_surface', type: 'surface' },
        { name: 'table_osm_parks', type: 'parks' },
        { name: 'table_osm_water', type: 'water' },
      ]);

      const setOutput = jest.fn();
      const outputCallback = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any, outputCallback },
        { setOutput },
      );

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'osm',
            pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
            queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
            outputTableName: 'table_osm',
            autoLoadLayers: { dropOsmTable: true, layers: ['surface', 'parks', 'water', 'roads'] },
          }],
          // no map / plot => data-only node
        }));
      });

      // The node ends in error naming the table that is missing, and why .
      const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
      expect(errCall).toBeTruthy();
      expect(errCall![0].content).toContain('table_osm_roads');
      expect(errCall![0].content).toContain('undici');
      // . and the three layers that DID load are never published downstream, so
      // no consumer can trip over the missing fourth.
      expect(outputCallback).not.toHaveBeenCalled();
      // dropOsmTable drops the raw osm tables on purpose - they must not be
      // reported as missing, or every spec that sets it would fail.
      expect(errCall![0].content).not.toContain('table_osm_boundaries');

      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);
    });

    // The recovery half of #248: a short load is usually a transient in a
    // city-scale PBF read, and making it a failure is what finally reaches
    // runDataInBackend's existing retry (which only ever fired on "no
    // output.path", a shape a partial load never produced).
    test('data-only node: a load that fails once then succeeds recovers on the retry (#248)', async () => {
      let attempt = 0;
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) => {
          attempt += 1;
          cb(attempt === 1
            ? {
              stdout: [],
              stderr: 'autk data load produced 1 fewer table(s) than the spec asked for'
                + ' - missing: table_osm_roads',
              output: { path: '', dataType: 'str' },
            }
            : { stdout: [], stderr: '', output: { path: 'art-ok', dataType: 'list' } });
        },
      );

      const setOutput = jest.fn();
      const outputCallback = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any, outputCallback },
        { setOutput },
      );

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'osm',
            pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
            queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
            outputTableName: 'table_osm',
            autoLoadLayers: { layers: ['surface', 'parks', 'water', 'roads'] },
          }],
        }));
      });

      expect(interpretCode).toHaveBeenCalledTimes(2);
      // Recovered: the artifact ref goes downstream and the node is not in error.
      expect(outputCallback).toHaveBeenCalledWith('node-1', { path: 'art-ok', dataType: 'list' });
      expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeFalsy();
    });

    // The rest of #248. When the backend load fails (in CI: undici's
    // assert(!this.paused) in the sandbox's Node) and the in-browser fallback
    // succeeds, the node went green but handed downstream a bare layer array.
    // A Data Pool cannot read that shape, so it sat on "No data yet" and
    // test_node_execution timed out waiting for its table.
    const FALLBACK_SPEC = JSON.stringify({
      data: [{
        type: 'osm',
        pbfFileUrl: 'docs/examples/data/back_bay.osm.pbf',
        queryArea: { geocodeArea: 'Boston', areas: ['Back Bay'] },
        outputTableName: 'table_osm',
        autoLoadLayers: { layers: ['surface', 'roads'] },
      }],
      // no map / plot => data-only node
    });
    const isPersist = (code: string) => code.startsWith('const __wrapper = ');
    const persistedWrapper = (code: string) =>
      JSON.parse(code.slice('const __wrapper = '.length, code.lastIndexOf(';\nreturn')));

    test('data-only node: an in-browser fallback hands the Data Pool a persisted wrapper, not bare layers (#248)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, code, _input, _inputTypes, cb) => cb(isPersist(code)
          ? { stdout: [], stderr: '', output: { path: 'art-fallback', dataType: 'dict' } }
          : { stdout: [], stderr: 'undici assert(!this.paused)', output: { path: '', dataType: 'str' } }),
      );
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([
        { name: 'table_osm_surface', type: 'surface' },
        { name: 'table_osm_roads', type: 'roads' },
      ]);
      // The fallback succeeded, so its layers hold features; without this the
      // dev/136 empty-render gate reports this successful load as an error.
      mockAutkDbGetLayer.mockResolvedValue({
        type: 'FeatureCollection',
        features: [{ type: 'Feature', properties: {}, geometry: null }],
      });

      const setOutput = jest.fn();
      const outputCallback = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any, outputCallback },
        { setOutput },
      );
      await act(async () => {
        await result.current.applyGrammar!(FALLBACK_SPEC);
      });

      // Two backend load attempts, then the fallback's layers are persisted.
      expect(interpretCode).toHaveBeenCalledTimes(3);
      const persisted = persistedWrapper(interpretCode.mock.calls[2][1]);
      expect(persisted.dataType).toBe('outputs');
      expect(persisted.data.map((d: any) => d.layerName))
        .toEqual(['table_osm_surface', 'table_osm_roads']);
      // Downstream gets the artifact ref the Data Pool fetches, never the bare array.
      expect(outputCallback).toHaveBeenCalledWith('node-1', { path: 'art-fallback', dataType: 'dict' });
      expect(outputCallback.mock.calls.some((c: any[]) => Array.isArray(c[1]))).toBe(false);
      expect(setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error')).toBeFalsy();

      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);
      mockAutkDbGetLayer.mockResolvedValue({ type: 'FeatureCollection', features: [] });
    });

    test('data-only node: if persisting the fallback fails too, the Data Pool still gets the wrapper inline (#248)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'sandbox down', output: { path: '', dataType: 'str' } }),
      );
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([
        { name: 'table_osm_surface', type: 'surface' },
        { name: 'table_osm_roads', type: 'roads' },
      ]);

      const outputCallback = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any, outputCallback },
      );
      await act(async () => {
        await result.current.applyGrammar!(FALLBACK_SPEC);
      });

      expect(outputCallback).toHaveBeenCalledTimes(1);
      const [, out] = outputCallback.mock.calls[0];
      expect(Array.isArray(out)).toBe(false);
      expect(out.dataType).toBe('outputs');
      expect(out.data.map((d: any) => d.layerName)).toEqual(['table_osm_surface', 'table_osm_roads']);

      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);
    });

    // The other side of the predicate: missing WITHOUT a recorded error is a
    // genuinely empty query area (autk-db creates a layer table even at zero
    // features), so the contract check must not call it a partial load. What
    // it does report is an empty render: the sources loaded no rows, which is
    // the document's to fix (empty-source), not a load failure.
    test('data-only node: an empty query area is an empty source, not a partial load (#248)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'sandbox down', output: { path: '', dataType: 'str' } }),
      );
      // Load succeeded (nothing recorded), it just found nothing.
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);

      const setOutput = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any },
        { setOutput },
      );

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'osm',
            pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
            queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
            outputTableName: 'table_osm',
            autoLoadLayers: { layers: ['parks'] },
          }],
        }));
      });

      const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
      expect(errCall?.[0]?.content ?? '').not.toContain('fewer table');
      expect(errCall?.[0]?.kind).toBe('empty-render:empty-source');
    });

    // The case the seven-workflow e2e run turned up: the layers exist in the DB
    // but getLayer() throws "Cannot read properties of null" for some of them,
    // so the array published downstream is short. That is the same loss as a
    // table that was never created - a consumer asking for table_osm_roads
    // cannot tell the two apart - so it has to fail here too. An genuinely
    // EMPTY layer is not affected: getLayer returns an empty FeatureCollection
    // for it and it stays in the published array.
    test('data-only node: a requested layer that cannot be exported also fails (#248)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'osm: fetch failed', output: { path: '', dataType: 'str' } }),
      );
      // The load itself succeeded and created all four tables .
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([
        { name: 'table_osm_surface', type: 'surface' },
        { name: 'table_osm_parks', type: 'parks' },
        { name: 'table_osm_water', type: 'water' },
        { name: 'table_osm_roads', type: 'roads' },
      ]);
      // . but two of them are empty, so exporting them throws.
      const { AutkDb } = require('@urban-toolkit/autk-db');
      (AutkDb as jest.Mock).mockImplementationOnce(() => ({
        init: jest.fn().mockResolvedValue(undefined),
        getCurrentWorkspace: () => 'autk',
        setWorkspace: jest.fn().mockResolvedValue(undefined),
        loadOsm: (...a: any[]) => mockAutkDbLoadOsm(...a),
        loadGeojson: jest.fn().mockResolvedValue(undefined),
        loadCsv: jest.fn().mockResolvedValue(undefined),
        loadJson: jest.fn().mockResolvedValue(undefined),
        getLayersMetadata: (...a: any[]) => mockAutkDbGetLayersMetadata(...a),
        getLayer: jest.fn((name: string) => (
          name === 'table_osm_parks' || name === 'table_osm_water'
            ? Promise.reject(new TypeError("Cannot read properties of null (reading 'length')"))
            : Promise.resolve({ type: 'FeatureCollection', features: [] })
        )),
      }));

      const setOutput = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any },
        { setOutput },
      );

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'osm',
            pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
            queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
            outputTableName: 'table_osm',
            autoLoadLayers: { layers: ['surface', 'parks', 'water', 'roads'] },
          }],
        }));
      });

      // Reported by name, with the export failure as the reason, rather than
      // handing a two-layer array to a node that asked for four.
      const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
      expect(errCall).toBeTruthy();
      expect(errCall![0].content).toContain('table_osm_parks');
      expect(errCall![0].content).toContain('table_osm_water');
      // The two that DID export are not reported as missing.
      expect(errCall![0].content).not.toContain('table_osm_surface');
      expect(errCall![0].content).not.toContain('table_osm_roads');

      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);
    });

    // #319. A join rewrites a table another source created, so the missing-table
    // check can never see it fail: regression.json's join died with a DuckDB
    // Binder Error on every run while its node reported Done.
    const JOIN_SPEC = {
      data: [
        {
          type: 'osm',
          pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
          queryArea: { geocodeArea: 'Rio de Janeiro', areas: ['Niterói'] },
          outputTableName: 'table_osm',
          autoLoadLayers: { layers: ['surface', 'roads'] },
        },
        {
          type: 'join',
          dataRef: 'table_osm_roads',
          joinDataRef: 'table_osm_surface',
          near: { distance: 50 },
          groupBy: [{ column: 'osm_id', aggregateFn: 'count' }],
        },
      ],
    };
    // What autk-db's spatialQuery is handed for JOIN_SPEC's join: autk-grammar
    // 5 names a join's tables `dataRef` and `joinDataRef`, and autk-db takes
    // them as `tableRootName` and `tableJoinName`, with `near` and `groupBy`,
    // as the grammar's own data adapter hands them.
    const JOIN_QUERY = {
      tableRootName: 'table_osm_roads',
      tableJoinName: 'table_osm_surface',
      near: { distance: 50 },
      groupBy: [{ column: 'osm_id', aggregateFn: 'count' }],
    };
    // A join with neither, as autk-db is handed it: the two names alone.
    const BARE_JOIN_SPEC = {
      data: [
        JOIN_SPEC.data[0],
        { type: 'join', dataRef: 'table_osm_roads', joinDataRef: 'table_osm_surface' },
      ],
    };
    const BINDER_ERROR = 'Binder Error: Referenced column "osm_id" not found in FROM clause!';
    const JOIN_TABLES = [
      { name: 'table_osm_surface', type: 'surface' },
      { name: 'table_osm_roads', type: 'roads' },
    ];

    // The script the sandbox runs, captured from the first interpretCode call.
    async function captureSandboxScript(spec: object): Promise<string> {
      let sent = '';
      const interpretCode = jest.fn((_u, code, _i, _t, cb) => {
        if (!sent) sent = code;
        cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } });
      });
      const result = await callBehavior(useAutkGrammarBehavior, {
        jsInterpreter: { interpretCode } as any,
      });
      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify(spec));
      });
      return sent;
    }

    // Run that script the way the sandbox does (an async function body), with a
    // stand-in for the autk-db module its first import names and autk-grammar's
    // own data adapter, which its second names.
    function runSandboxScript(code: string, db: Record<string, any>): Promise<any> {
      const body = code
        .replace(/^import \{ AutkDb, DEFAULT_WORKSPACE_CRS \} from '@urban-toolkit\/autk-db';/, '')
        .replace(/^import \{ createDataAdapter \} from '@urban-toolkit\/autk-grammar\/data';$/m, '');
      const { createDataAdapter } = jest.requireActual('@urban-toolkit/autk-grammar/data');
      // Built from source text rather than `AsyncFunction`: the test transform
      // compiles `async` arrows down, so their constructor is plain Function.
      return new Function(
        'AutkDb', 'DEFAULT_WORKSPACE_CRS', 'createDataAdapter', `return (async () => {\n${body}\n})();`,
      )(function AutkDb() { return db; }, 'EPSG:3395', createDataAdapter);
    }

    function fakeSandboxDb(spatialQuery?: (...a: any[]) => Promise<unknown>) {
      return {
        init: async () => {},
        getCurrentWorkspace: () => 'autk',
        setWorkspace: async () => {},
        loadOsm: async () => {},
        ...(spatialQuery ? { spatialQuery } : {}),
        getLayersMetadata: () => JOIN_TABLES,
        getLayer: async () => ({ type: 'FeatureCollection', features: [] }),
      };
    }

    test('sandbox script: a failed spatial join fails the run (#319)', async () => {
      const code = await captureSandboxScript(JOIN_SPEC);
      const db = fakeSandboxDb(() => Promise.reject(new Error(BINDER_ERROR)));
      await expect(runSandboxScript(code, db)).rejects.toThrow(/join.*osm_id/s);
    });

    test('sandbox script: a join autk-db cannot run fails the run (#319)', async () => {
      const code = await captureSandboxScript(JOIN_SPEC);
      await expect(runSandboxScript(code, fakeSandboxDb())).rejects.toThrow(/join/);
    });

    test('sandbox script: a join that succeeds still returns every layer (#319)', async () => {
      const code = await captureSandboxScript(JOIN_SPEC);
      const out = await runSandboxScript(code, fakeSandboxDb(() => Promise.resolve(undefined)));
      expect(out.map((l: any) => l.name)).toEqual(['table_osm_surface', 'table_osm_roads']);
    });

    test('in-browser load: a failed spatial join fails the node instead of reporting Done (#319)', async () => {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'sandbox down', output: { path: '', dataType: 'str' } }),
      );
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue(JOIN_TABLES);
      mockAutkDbSpatialQuery.mockReset();
      mockAutkDbSpatialQuery.mockRejectedValue(new Error(BINDER_ERROR));

      const setOutput = jest.fn();
      const outputCallback = jest.fn();
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any, outputCallback },
        { setOutput },
      );
      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify(JOIN_SPEC));
      });

      const errCall = setOutput.mock.calls.find((c: any[]) => c[0]?.code === 'error');
      expect(errCall).toBeTruthy();
      expect(errCall![0].content).toContain('join');
      expect(errCall![0].content).toContain('osm_id');
      expect(outputCallback).not.toHaveBeenCalled();

      mockAutkDbSpatialQuery.mockReset();
      mockAutkDbSpatialQuery.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue([]);
    });

    test('sandbox script: a join reaches spatialQuery under the names autk-db takes', async () => {
      const code = await captureSandboxScript(JOIN_SPEC);
      const spatialQuery = jest.fn((..._a: unknown[]) => Promise.resolve(undefined));
      await runSandboxScript(code, fakeSandboxDb(spatialQuery));
      expect(spatialQuery.mock.calls).toEqual([[JOIN_QUERY]]);
    });

    test('sandbox script: a join with neither near nor groupBy hands autk-db the two names alone', async () => {
      const code = await captureSandboxScript(BARE_JOIN_SPEC);
      const spatialQuery = jest.fn((..._a: unknown[]) => Promise.resolve(undefined));
      await runSandboxScript(code, fakeSandboxDb(spatialQuery));
      expect(spatialQuery).toHaveBeenCalledTimes(1);
      const [query] = spatialQuery.mock.calls[0] as any[];
      expect(Object.keys(query).sort()).toEqual(['tableJoinName', 'tableRootName']);
      expect(query).toEqual({ tableRootName: 'table_osm_roads', tableJoinName: 'table_osm_surface' });
    });

    // The browser's loader, which a node falls back to when the sandbox fails.
    async function loadInTheBrowser(spec: object) {
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: 'sandbox down', output: { path: '', dataType: 'str' } }),
      );
      mockAutkDbLoadOsm.mockReset();
      mockAutkDbLoadOsm.mockResolvedValue(undefined);
      mockAutkDbGetLayersMetadata.mockReset();
      mockAutkDbGetLayersMetadata.mockReturnValue(JOIN_TABLES);
      mockAutkDbSpatialQuery.mockReset();
      mockAutkDbSpatialQuery.mockResolvedValue(undefined);
      try {
        const result = await callBehavior(useAutkGrammarBehavior, { jsInterpreter: { interpretCode } as any });
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify(spec));
        });
        return [...mockAutkDbSpatialQuery.mock.calls];
      } finally {
        mockAutkDbGetLayersMetadata.mockReset();
        mockAutkDbGetLayersMetadata.mockReturnValue([]);
      }
    }

    test('in-browser load: a join reaches spatialQuery under the names autk-db takes', async () => {
      expect(await loadInTheBrowser(JOIN_SPEC)).toEqual([[JOIN_QUERY]]);
    });

    // A document that writes a key autk-grammar 5 renamed, or one the node does
    // not run yet, or whose views autk-grammar refuses, fails before anything
    // is loaded, computed or drawn, with the sentence the agents' document
    // check says too (contracts/autkGrammar).
    test.each([
      [
        'a join written with tableRootName',
        { data: [JOIN_SPEC.data[0], { type: 'join', tableRootName: 'table_osm_roads', joinDataRef: 'table_osm_surface' }] },
        'This spec uses "tableRootName" at data[1], which autk-grammar 5 renamed to "dataRef".',
      ],
      [
        'a compute pass written with wglsFunction',
        { compute: [{ dataRef: 'input_0', attributes: {}, wglsFunction: 'return 1.0;', outputColumnName: 'x' }] },
        'This spec uses "wglsFunction" at compute[0], which autk-grammar 5 renamed to "wgslFunction".',
      ],
      [
        'a map in a document with a layout and a link to a map it does not have',
        {
          layout: { type: 'horizontal' },
          map: { id: 'city', layerRefs: [{ dataRef: 'input_0' }] },
          plot: { id: 'heights', dataRef: 'input_0', mark: 'bar', axis: ['height'] },
          links: [{ source: 'heights', target: 'town' }],
        },
        'Link target "town" is not the id of a map of this specification.',
      ],
      [
        'a layout beside a data section, over two maps of one id',
        {
          data: [{ type: 'csv', csvFileUrl: 'a.csv', outputTableName: 'a' }],
          layout: { type: 'horizontal' },
          map: [{ id: 'a', layerRefs: [{ dataRef: 'a' }] }, { id: 'a', layerRefs: [{ dataRef: 'a' }] }],
        },
        'Two maps or plots have the id "a"; an id names one view.',
      ],
      [
        'a map whose params show controls beside it',
        {
          map: {
            params: [{ name: 'Roads', target: 'opacity', layer: 'input_0', value: 0.5 }],
            layerRefs: [{ dataRef: 'input_0' }],
          },
        },
        'This spec uses "params" (their controls show beside the map, in a part of the page an Autark node does not have) '
          + 'at map, which Curio does not run yet.',
      ],
      [
        'a map whose flowData sums its trips up in a tripSummary',
        {
          map: {
            regions: [{ name: 'West', color: '#1f77b4', ring: [[-87.64, 41.87], [-87.63, 41.87], [-87.63, 41.88], [-87.64, 41.87]] }],
            flowData: {
              dataRef: 'input_0', origin: ['olon', 'olat'], destination: ['dlon', 'dlat'],
              tripSummary: { hour: 'hour', durationSeconds: 'seconds', fareUsd: 'fare' },
            },
            layerRefs: [{ dataRef: 'input_0' }],
          },
        },
        'This spec uses "tripSummary" (its charts show beside the map, in a part of the page an Autark node does not have) '
          + 'at map.flowData, which Curio does not run yet.',
      ],
      [
        'a map whose flows draw arrows between its regions',
        {
          map: {
            regions: [
              { name: 'West', color: '#1f77b4', ring: [[-87.64, 41.87], [-87.63, 41.87], [-87.63, 41.88], [-87.64, 41.87]] },
              { name: 'East', color: '#d62728', ring: [[-87.63, 41.87], [-87.62, 41.87], [-87.62, 41.88], [-87.63, 41.87]] },
            ],
            flows: [{ name: 'West to east', color: '#6d28d9', from: 'West', to: 'East', a: [-87.635, 41.873], b: [-87.625, 41.873] }],
            layerRefs: [{ dataRef: 'input_0' }],
          },
        },
        'This spec uses "flows" (their arrows lie over the map, not on it) at map, which Curio does not run yet.',
      ],
      [
        'a map whose showUi turns its selection editor on',
        { map: { showUi: { selection: true }, layerRefs: [{ dataRef: 'input_0' }] } },
        'This spec uses "selection" (what a person draws with it lies over the map, not on it) at map.showUi, '
          + 'which Curio does not run yet.',
      ],
      [
        'a map whose flowData reads the table a compute pass writes',
        {
          compute: [{
            dataRef: 'input_0', attributes: { km: 'km' }, wgslFunction: 'return km;', outputColumnName: 'far',
            writeBack: true, outputTableName: 'speeds',
          }],
          map: {
            flowData: { dataRef: 'speeds', origin: ['olon', 'olat'], destination: ['dlon', 'dlat'] },
            layerRefs: [{ dataRef: 'input_0' }],
          },
        },
        'This spec uses "flowData" over the table "speeds" that compute pass 0 writes at map, '
          + 'which Curio does not run yet.',
      ],
      [
        'a link whose action filters the map',
        {
          map: { id: 'city', layerRefs: [{ dataRef: 'input_0' }] },
          plot: { id: 'heights', dataRef: 'input_0', mark: 'bar', axis: ['height'] },
          links: [{ source: 'heights', target: 'city', action: 'filter' }],
        },
        'This spec uses a link\'s "action": "filter" (an Autark node\'s link lights on the map what the plot selects, '
          + 'and hides nothing) at links[0], which Curio does not run yet.',
      ],
      [
        'a link from one plot to another',
        {
          plot: [
            { id: 'heights', dataRef: 'input_0', mark: 'bar', axis: ['height'] },
            { id: 'floors', dataRef: 'input_0', mark: 'scatter', axis: ['height', 'floors'] },
          ],
          links: [{ source: 'heights', target: 'floors' }],
        },
        'This spec uses a link from the plot "heights" to the plot "floors" (an Autark node links a plot to a map only) '
          + 'at links[0], which Curio does not run yet.',
      ],
    ])('%s fails the node before anything runs, naming the key', async (_what, spec, said) => {
      // The sandbox answers, as it does for any data-only node, so a node that
      // does not refuse fails the checks below at once instead of waiting.
      const interpretCode = jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } }),
      );
      const setOutput = jest.fn();
      const outputCallback = jest.fn();
      mockAutkDbSpatialQuery.mockClear();
      const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
      const grammarsBefore = AutkGrammar.mock.calls.length;
      const result = await callBehavior(
        useAutkGrammarBehavior,
        { jsInterpreter: { interpretCode } as any, outputCallback },
        { setOutput },
      );
      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify(spec));
      });
      const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
      expect(errors.map((c: any[]) => c[0].content)).toEqual([said]);
      expect(interpretCode).not.toHaveBeenCalled();
      expect(mockAutkDbSpatialQuery).not.toHaveBeenCalled();
      expect(AutkGrammar.mock.calls.length).toBe(grammarsBefore);
      expect(outputCallback).not.toHaveBeenCalled();
    });

    // A map's camera runs: the node frames the map on its layers, then turns it
    // by the camera through the grammar's applyCamera (adapters/node/autkMapView).
    test('a map with a camera runs: its map is framed on its layers, then turned by the camera', async () => {
      const camera = { pitch: 50, bearing: 30 };
      // autk-map's camera keeps the view resetCamera sets, which its getters read.
      const view = { eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] };
      const map: any = withFitBounds({
        camera: {
          getFovyRadians: () => Math.PI / 4,
          getFar: () => 5e5,
          getEye: () => [...view.eye],
          getLookAt: () => [...view.lookAt],
          getUp: () => [...view.up],
          resetCamera: jest.fn((up: number[], lookAt: number[], eye: number[]) => Object.assign(view, { up, lookAt, eye })),
          resize: jest.fn(),
        },
        renderer: { pixelWidth: 960, pixelHeight: 600 },
        canvas: { offsetWidth: 960, offsetHeight: 600 },
        // What its one layer drew: 100 by 50 world units from the origin.
        layerManager: {
          layers: [{ position: new Float32Array([0, 0, 100, 50]), _dimension: 2 }],
          hasOrigin: true,
          origin: [1000, 2000],
        },
        resetCamera: jest.fn(),
        requestRender: jest.fn(),
        destroy: jest.fn(),
      });
      const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
      AutkGrammar.mockImplementationOnce(() => {
        const grammar: any = { data: {} };
        grammar.run = jest.fn(async () => { grammar.maps = [map]; });
        return grammar;
      });
      mockApplyCamera.mockClear();
      const setOutput = jest.fn();
      const input = {
        dataType: 'geodataframe',
        data: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { i: 0 } }] },
      };
      const result = await callBehavior(useAutkGrammarBehavior, { outputCallback: jest.fn(), input } as any, { setOutput });
      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({ map: { camera, layerRefs: [{ dataRef: 'input_0' }] } }));
      });

      expect(setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error')).toEqual([]);
      expect(setOutput).toHaveBeenCalledWith(expect.objectContaining({ code: 'success' }));
      // Framed first: straight down on the middle of what the layer drew.
      const [up, lookAt] = map.camera.resetCamera.mock.calls[0];
      expect(up).toEqual([0, 1, 0]);
      expect(lookAt).toEqual([50, 25, 0]);
      // Then turned by the map's camera, and the matrices built after the turn.
      expect(mockApplyCamera).toHaveBeenCalledTimes(1);
      expect(mockApplyCamera).toHaveBeenCalledWith(map, camera);
      const turnedAt = mockApplyCamera.mock.invocationCallOrder[0];
      expect(turnedAt).toBeGreaterThan(map.camera.resetCamera.mock.invocationCallOrder[0]);
      expect(Math.max(...map.camera.resize.mock.invocationCallOrder)).toBeGreaterThan(turnedAt);
    });

    test('in-browser load: a join with neither near nor groupBy hands autk-db the two names alone', async () => {
      const calls = await loadInTheBrowser(BARE_JOIN_SPEC);
      expect(calls).toHaveLength(1);
      const [query] = calls[0] as any[];
      expect(Object.keys(query).sort()).toEqual(['tableJoinName', 'tableRootName']);
      expect(query).toEqual({ tableRootName: 'table_osm_roads', tableJoinName: 'table_osm_surface' });
    });

    // The browser must not put a host or port in a URL the SANDBOX will fetch:
    // the two are in different network namespaces under Docker, and on a
    // custom-port stack no constant is right. Forcing :5002 here made every
    // OSM/PBF load fail with "fetch failed" on any non-default-port stack,
    // which silently pushed each Autark data load onto the in-browser
    // fallback (#248).
    test('data-only node: the sandbox gets a backend-URL token, never an address (#248)', async () => {
      let sentCode = '';
      const interpretCode = jest.fn(
        (_unresolved, code, _input, _inputTypes, cb) => {
          sentCode = code;
          cb({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'list' } });
        },
      );

      const result = await callBehavior(useAutkGrammarBehavior, {
        jsInterpreter: { interpretCode } as any,
      });

      await act(async () => {
        await result.current.applyGrammar!(JSON.stringify({
          data: [{
            type: 'osm',
            pbfFileUrl: 'docs/examples/data/niteroi.osm.pbf',
            outputTableName: 'table_osm',
            autoLoadLayers: { layers: ['roads'] },
          }],
        }));
      });

      // The relative path is still resolved against a base .
      expect(sentCode).toContain(
        `${SANDBOX_BACKEND_URL_TOKEN}/file/docs/examples/data/niteroi.osm.pbf`,
      );
      // . but that base is the token the sandbox resolves at execution time,
      // not an address guessed in the browser.
      expect(sentCode).not.toContain('5002');
      expect(sentCode).not.toContain('127.0.0.1');
      expect(sentCode).not.toContain('localhost');
    });

    // A data section's heatmap or join reads a table of the node's input: the
    // node reads its input, finds the table there by the names it reads its
    // input by, and sends its input with the load the sandbox runs, which
    // reads the table there (autkDataCompile inputTablesFrom).
    describe('a data section that reads its input\'s tables', () => {
      /** Points a Python node returned, as /get answers for its GeoDataFrame. */
      const POINTS = {
        dataType: 'geodataframe',
        data: {
          type: 'FeatureCollection',
          crs: { type: 'name', properties: { name: 'urn:ogc:def:crs:EPSG::3395' } },
          features: [
            { type: 'Feature', geometry: { type: 'Point', coordinates: [-9755000, 5142500] }, properties: { db: 61 } },
            { type: 'Feature', geometry: { type: 'Point', coordinates: [-9754000, 5142600] }, properties: { db: 74 } },
          ],
        },
      };
      const HEATMAP = {
        type: 'heatmap', joinDataRef: 'input_0', outputTableName: 'density',
        near: { distance: 400 }, grid: { rows: 2, columns: 3 },
      };
      const loads = () => jest.fn(
        (_unresolved, _code, _input, _inputTypes, cb) =>
          cb({ stdout: [], stderr: '', output: { path: 'art-heat', dataType: 'list' } }),
      );

      test('a data-only node whose heatmap bins input_0 reads its input and sends it with its load', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        fetchData.mockImplementation(async (path: string) => (path === 'art-points' ? POINTS : { data: {}, dataType: 'dataframe' }));
        try {
          const interpretCode = loads();
          const outputCallback = jest.fn();
          const input = { path: 'art-points', dataType: 'geodataframe' };
          const result = await callBehavior(useAutkGrammarBehavior, {
            outputCallback, input: input as any, jsInterpreter: { interpretCode } as any,
          });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({ data: [HEATMAP] }));
          });
          expect(fetchData).toHaveBeenCalledWith('art-points');
          expect(interpretCode).toHaveBeenCalledTimes(1);
          const [, code, sentInput] = interpretCode.mock.calls[0];
          // The node's input goes with the load, and the load reads input_0 from it.
          expect(sentInput).toEqual(input);
          expect(code).toContain('const __inputTables = [{"name":"input_0","before":0,');
          expect(outputCallback).toHaveBeenCalledWith('node-1', { path: 'art-heat', dataType: 'list' });
        } finally {
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      });

      test('its load is kept until its input changes, and runs again on a new one', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        fetchData.mockImplementation(async () => POINTS);
        try {
          const interpretCode = loads();
          const data = makeMockData({ input: { path: 'art-points', dataType: 'geodataframe' } as any, jsInterpreter: { interpretCode } as any });
          let rendered: any;
          await act(async () => {
            rendered = renderHook(() => useAutkGrammarBehavior(data, makeMockNodeState()));
          });
          const run = async () => {
            await act(async () => { await rendered.result.current.applyGrammar!(JSON.stringify({ data: [HEATMAP] })); });
          };
          await run();
          await run();
          // The same sources and the same input: the load the sandbox made stands.
          expect(interpretCode).toHaveBeenCalledTimes(1);
          // The node above ran again: a new output, so the load runs again on it.
          (data as any).input = { path: 'art-points-2', dataType: 'geodataframe' };
          await run();
          expect(interpretCode).toHaveBeenCalledTimes(2);
          expect(interpretCode.mock.calls[1][2]).toEqual({ path: 'art-points-2', dataType: 'geodataframe' });
        } finally {
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      });

      test('guard: a data section that names no table of its input never reads its input, and sends none', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        fetchData.mockClear();
        const interpretCode = loads();
        const result = await callBehavior(useAutkGrammarBehavior, {
          input: { path: 'art-points', dataType: 'geodataframe' } as any, jsInterpreter: { interpretCode } as any,
        });
        await act(async () => {
          await result.current.applyGrammar!(JSON.stringify({
            data: [
              { type: 'geojson', outputTableName: 'levels', geojsonObject: POINTS.data },
              { ...HEATMAP, joinDataRef: 'levels' },
            ],
          }));
        });
        expect(fetchData).not.toHaveBeenCalledWith('art-points');
        expect(interpretCode).toHaveBeenCalledTimes(1);
        expect(interpretCode.mock.calls[0][2]).toBe('');
        expect(interpretCode.mock.calls[0][1]).not.toContain('__inputs');
      });

      test('a table the input does not carry fails the node with the words both loaders say, before any load', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        fetchData.mockImplementation(async () => POINTS);
        try {
          const interpretCode = loads();
          const setOutput = jest.fn();
          const outputCallback = jest.fn();
          const result = await callBehavior(
            useAutkGrammarBehavior,
            { outputCallback, input: { path: 'art-points', dataType: 'geodataframe' } as any, jsInterpreter: { interpretCode } as any },
            { setOutput },
          );
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({ data: [{ ...HEATMAP, joinDataRef: 'labels' }] }));
          });
          const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
          expect(errors.map((c: any[]) => c[0].content)).toEqual([
            'The heatmap "density" bins "labels", a table its data section does not load and the node\'s input does not carry.',
          ]);
          expect(interpretCode).not.toHaveBeenCalled();
          expect(outputCallback).not.toHaveBeenCalled();
        } finally {
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      });

      test('a map reads its input once: the load hands the joined input table back, and nothing else of the input', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        const drawn: { spec: any } = { spec: null };
        AutkGrammar.mockImplementation(() => ({
          run: jest.fn(async (spec: any) => { drawn.spec = spec; }), data: {},
        }));
        const roads = { type: 'FeatureCollection', features: [
          { type: 'Feature', geometry: { type: 'LineString', coordinates: [[-9755100, 5142400], [-9753900, 5142700]] }, properties: { road: 1 } },
        ] };
        // What /get answers for the load's list: the section's roads, then the
        // input table a join wrote its columns onto.
        const joined = { ...POINTS.data, features: POINTS.data.features.map((f: any) => ({ ...f, properties: { ...f.properties, roads: 1 } })) };
        fetchData.mockImplementation(async (path: string) => {
          if (path === 'art-points') return POINTS;
          if (path === 'art-joined') {
            return { dataType: 'list', data: [
              { dataType: 'dict', data: { name: 'roads', type: 'roads', geojson: roads } },
              { dataType: 'dict', data: { name: 'input_0', type: 'points', geojson: joined } },
            ] };
          }
          return { data: {}, dataType: 'dataframe' };
        });
        try {
          const interpretCode = jest.fn(
            (_unresolved, _code, _input, _inputTypes, cb) =>
              cb({ stdout: [], stderr: '', output: { path: 'art-joined', dataType: 'list' } }),
          );
          const input = { path: 'art-points', dataType: 'geodataframe' };
          const result = await callBehavior(useAutkGrammarBehavior, { input: input as any, jsInterpreter: { interpretCode } as any });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              data: [
                { type: 'geojson', outputTableName: 'roads', geojsonObject: roads },
                { type: 'join', dataRef: 'input_0', joinDataRef: 'roads' },
              ],
              map: { layerRefs: [{ dataRef: 'roads' }, { dataRef: 'input_0' }] },
            }));
          });
          // One load, on the node's input; the other call keeps what the map
          // hands on, the tables it loads, as a compute step keeps its own.
          expect(loadsSent(interpretCode)).toHaveLength(1);
          expect(interpretCode).toHaveBeenCalledTimes(2);
          expect(interpretCode.mock.calls[0][2]).toEqual(input);
          const loaded = drawn.spec.data.map((s: any) => s.outputTableName);
          // input_0 once, as the join made it.
          expect(loaded.filter((name: string) => name === 'input_0')).toEqual(['input_0']);
          const point = drawn.spec.data.find((s: any) => s.outputTableName === 'input_0');
          expect(point.geojsonObject.features.map((f: any) => f.properties.roads)).toEqual([1, 1]);
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      });

      test('guard: a map that does not name the input table its heatmap bins does not load that table', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        const drawn: { spec: any } = { spec: null };
        AutkGrammar.mockImplementation(() => ({
          run: jest.fn(async (spec: any) => { drawn.spec = spec; }), data: {},
        }));
        const roads = { type: 'FeatureCollection', features: [
          { type: 'Feature', geometry: { type: 'LineString', coordinates: [[-9755100, 5142400], [-9753900, 5142700]] }, properties: { road: 1 } },
        ] };
        fetchData.mockImplementation(async (path: string) => {
          if (path === 'art-points') return POINTS;
          if (path === 'art-roads') return { dataType: 'list', data: [{ dataType: 'dict', data: { name: 'roads', type: 'roads', geojson: roads } }] };
          return { data: {}, dataType: 'dataframe' };
        });
        try {
          const interpretCode = jest.fn(
            (_unresolved, _code, _input, _inputTypes, cb) =>
              cb({ stdout: [], stderr: '', output: { path: 'art-roads', dataType: 'list' } }),
          );
          const result = await callBehavior(useAutkGrammarBehavior, {
            input: { path: 'art-points', dataType: 'geodataframe' } as any, jsInterpreter: { interpretCode } as any,
          });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              data: [
                { type: 'geojson', outputTableName: 'roads', geojsonObject: roads },
                { type: 'join', dataRef: 'roads', joinDataRef: 'input_0' },
              ],
              map: { layerRefs: [{ dataRef: 'roads' }] },
            }));
          });
          expect(drawn.spec.data.map((s: any) => s.outputTableName)).toEqual(['roads']);
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      });

      test('with nothing arrived, it says what feeds it before a run, and a run says nothing arrived', async () => {
        const interpretCode = loads();
        const setOutput = jest.fn();
        const code = JSON.stringify({ data: [HEATMAP] });
        const result = await callBehavior(
          useAutkGrammarBehavior,
          { code, jsInterpreter: { interpretCode } as any } as any,
          { code, setOutput } as any,
        );
        const { container } = render(<>{result.current.contentComponent}</>);
        expect(container.querySelector('[data-curio-node-empty="disconnected"]')).not.toBeNull();
        await act(async () => {
          await result.current.applyGrammar!(code);
        });
        const errors = setOutput.mock.calls.filter((c: any[]) => c[0]?.code === 'error');
        expect(errors.map((c: any[]) => [c[0].content, c[0].kind])).toEqual([[
          'rendered nothing: 0 rows arrived at this node, so there was nothing to draw. The upstream node that '
            + 'feeds it is what must change; this document is not at fault.',
          expect.any(String),
        ]]);
        expect(interpretCode).not.toHaveBeenCalled();
      });
    });

    // A building part the node's own data section loads reaches its maps and
    // passes with the height autk-map draws for it, as a part of its input
    // does (utils/autkInput withReadableHeights): a pass that reads every
    // building's `properties.height` with `required: true` leaves none out.
    // A part with no height reaches them 6 m tall above its base, a layer
    // with buildingsZeroHeight with none, which autk-map raises at random,
    // and a plot of the table with none (utils/autkInput heightsAtUse).
    describe('a building part its own data section loads', () => {
      const footprint = (i: number) => {
        const x = -9755100 + 20 * i;
        return { type: 'Polygon', coordinates: [[[x, 5142400], [x + 10, 5142400], [x + 10, 5142410], [x, 5142400]]] };
      };
      const OSM = {
        type: 'osm',
        pbfFileUrl: 'docs/examples/data/back_bay.osm.pbf',
        queryArea: { geocodeArea: 'Boston', areas: ['Back Bay'] },
        outputTableName: 'city',
        autoLoadLayers: { layers: ['roads', 'buildings'] },
      };
      const SHADOW_PASS = {
        dataRef: 'city_roads',
        attributes: { seg: 'geometry' },
        uniforms: {
          bld_height: { fromFeature: { layer: 'city_buildings', iterate: 'batched', path: 'properties.height', required: true } },
        },
        wgslFunction: 'return bld_height[0];',
        outputColumnName: 'sunlight',
        outputTableName: 'city_road_sun',
        layerType: 'roads',
      };

      /** The document the grammar is handed for *spec*, its own data section loading *parts* as the sandbox hands them on. */
      async function handedFor(parts: object[], spec: object): Promise<any> {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        const drawn: { spec: any } = { spec: null };
        AutkGrammar.mockImplementation(() => ({
          run: jest.fn(async (handed: any) => { drawn.spec = handed; }), data: {},
        }));
        const buildings = {
          type: 'FeatureCollection',
          features: parts.map((properties, i) => ({ type: 'Feature', geometry: footprint(i), properties })),
        };
        const roads = { type: 'FeatureCollection', features: [
          { type: 'Feature', geometry: { type: 'LineString', coordinates: [[-9755100, 5142390], [-9755000, 5142390]] }, properties: { highway: 'residential' } },
        ] };
        fetchData.mockImplementation(async (path: string) => (path === 'art-city'
          ? { dataType: 'list', data: [
            { dataType: 'dict', data: { name: 'city_roads', type: 'roads', geojson: roads } },
            { dataType: 'dict', data: { name: 'city_buildings', type: 'buildings', geojson: buildings } },
          ] }
          : { data: {}, dataType: 'dataframe' }));
        try {
          const interpretCode = jest.fn(
            (_unresolved, _code, _input, _inputTypes, cb) =>
              cb({ stdout: [], stderr: '', output: { path: 'art-city', dataType: 'list' } }),
          );
          const result = await callBehavior(useAutkGrammarBehavior, { jsInterpreter: { interpretCode } as any });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({ data: [OSM], ...spec }));
          });
          // One load; the node also keeps what it hands on, as a compute step does.
          expect(loadsSent(interpretCode)).toHaveLength(1);
          expect(interpretCode).toHaveBeenCalledTimes(2);
          return drawn.spec;
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      }
      const tableOf = (spec: any, name: string) => spec?.data?.find((s: any) => s.outputTableName === name);

      test('a part with no height reaches its map and its passes 6 m tall above its base', async () => {
        const handed = await handedFor([{ height: 12 }, {}, { height: null, min_height: 4 }], {
          compute: [SHADOW_PASS],
          map: { layerRefs: [{ dataRef: 'city_buildings' }, { dataRef: 'city_road_sun', getFnv: 'compute.sunlight' }] },
        });
        const loaded = tableOf(handed, 'city_buildings');
        expect(loaded.geojsonObject.features.map((f: any) => f.properties.height))
          .toEqual([12, deriveBuildingHeight({}), deriveBuildingHeight({ min_height: 4 })]);
        expect(loaded.geojsonObject.features.map((f: any) => f.properties.height)).toEqual([12, 6, 10]);
      });

      test('a layer with buildingsZeroHeight is handed a part with no height holding no key of one, which autk-map raises', async () => {
        const handed = await handedFor(
          [{ height: 12 }, {}, { height: null }, { height: 'unknown', 'building:levels': 2 }],
          { compute: [SHADOW_PASS], map: { layerRefs: [{ dataRef: 'city_buildings', buildingsZeroHeight: true }] } },
        );
        expect(handed).not.toBeNull();
        expect(handed.map.layerRefs).toEqual([{ dataRef: 'city_buildings', buildingsZeroHeight: true }]);
        const loaded = tableOf(handed, 'city_buildings');
        expect(loaded.layerType).toBe('buildings');
        // The pass reads the table as the layer draws it: the parts with no
        // height have none, so it leaves them out.
        expect(loaded.geojsonObject.features.map((f: any) => f.properties)).toEqual([
          { height: 12 }, {}, {}, { height: 2 * METRES_PER_LEVEL, 'building:levels': 2 },
        ]);
      });

      test('a node that only plots its buildings plots the heights they hold, none for a part with none', async () => {
        const handed = await handedFor([{ height: 12 }, {}, { 'building:levels': 3 }], {
          plot: { dataRef: 'city_buildings', mark: 'bar', axis: ['height', '@transform'], transform: { preset: 'binning-1d' } },
        });
        const loaded = tableOf(handed, 'city_buildings');
        expect(loaded.geojsonObject.features.map((f: any) => f.properties)).toEqual([
          { height: 12 }, {}, { 'building:levels': 3, height: 3 * METRES_PER_LEVEL },
        ]);
      });

      test('reaches its map and its passes with the height autk-map draws, read back from the sandbox', async () => {
        const { fetchData } = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };
        const { AutkGrammar } = jest.requireMock('@urban-toolkit/autk-grammar') as { AutkGrammar: jest.Mock };
        const grammarAsBefore = AutkGrammar.getMockImplementation();
        const drawn: { spec: any } = { spec: null };
        AutkGrammar.mockImplementation(() => ({
          run: jest.fn(async (spec: any) => { drawn.spec = spec; }), data: {},
        }));
        // The parts as the sandbox's load hands them on: one with a height,
        // one with only its levels, one with an empty height beside its
        // levels, one with only a building:height.
        const parts = [{ height: 12 }, { 'building:levels': 3 }, { height: null, 'building:levels': 2 }, { 'building:height': 30 }];
        const buildings = {
          type: 'FeatureCollection',
          features: parts.map((properties, i) => ({ type: 'Feature', geometry: footprint(i), properties })),
        };
        const roads = { type: 'FeatureCollection', features: [
          { type: 'Feature', geometry: { type: 'LineString', coordinates: [[-9755100, 5142390], [-9755000, 5142390]] }, properties: { highway: 'residential' } },
        ] };
        fetchData.mockImplementation(async (path: string) => (path === 'art-city'
          ? { dataType: 'list', data: [
            { dataType: 'dict', data: { name: 'city_roads', type: 'roads', geojson: roads } },
            { dataType: 'dict', data: { name: 'city_buildings', type: 'buildings', geojson: buildings } },
          ] }
          : { data: {}, dataType: 'dataframe' }));
        try {
          const interpretCode = jest.fn(
            (_unresolved, _code, _input, _inputTypes, cb) =>
              cb({ stdout: [], stderr: '', output: { path: 'art-city', dataType: 'list' } }),
          );
          const result = await callBehavior(useAutkGrammarBehavior, { jsInterpreter: { interpretCode } as any });
          await act(async () => {
            await result.current.applyGrammar!(JSON.stringify({
              data: [{
                type: 'osm',
                pbfFileUrl: 'docs/examples/data/back_bay.osm.pbf',
                queryArea: { geocodeArea: 'Boston', areas: ['Back Bay'] },
                outputTableName: 'city',
                autoLoadLayers: { layers: ['roads', 'buildings'] },
              }],
              compute: [{
                dataRef: 'city_roads',
                attributes: { seg: 'geometry' },
                uniforms: {
                  bld_height: { fromFeature: { layer: 'city_buildings', iterate: 'batched', path: 'properties.height', required: true } },
                },
                wgslFunction: 'return bld_height[0];',
                outputColumnName: 'sunlight',
                outputTableName: 'city_road_sun',
                layerType: 'roads',
              }],
              map: { layerRefs: [{ dataRef: 'city_buildings' }, { dataRef: 'city_road_sun', getFnv: 'compute.sunlight' }] },
            }));
          });
          // One load; the node also keeps what it hands on, as a compute step does.
          expect(loadsSent(interpretCode)).toHaveLength(1);
          expect(interpretCode).toHaveBeenCalledTimes(2);
          const loaded = drawn.spec.data.find((s: any) => s.outputTableName === 'city_buildings');
          expect(loaded.layerType).toBe('buildings');
          expect(loaded.geojsonObject.features.map((f: any) => f.properties.height))
            .toEqual([12, 3 * METRES_PER_LEVEL, 2 * METRES_PER_LEVEL, 30]);
          // Each part keeps its own tags.
          expect(loaded.geojsonObject.features.map((f: any) => f.properties['building:levels']))
            .toEqual([undefined, 3, 2, undefined]);
        } finally {
          AutkGrammar.mockImplementation(grammarAsBefore);
          fetchData.mockImplementation(async () => ({ data: {}, dataType: 'dataframe' }));
        }
      });
    });
  });

  // The naming rules the contract check is built on. Kept as a direct unit test
  // because a wrong name here is invisible in the happy path and shows up only
  // as a phantom "missing table" failure - or, worse, as the silent short load
  // of #248 going undetected.
  describe('classifyAutkSpec / describeAutkRun (#282)', () => {
    test('a map or plot is a render step, whatever else the spec carries', () => {
      expect(classifyAutkSpec({ map: {}, data: [{}], compute: [{}] })).toBe('render');
      expect(classifyAutkSpec({ plot: {} })).toBe('render');
    });

    test('compute outranks data; data alone is a data step', () => {
      expect(classifyAutkSpec({ data: [{}], compute: [{ shader: 'x' }] })).toBe('compute');
      expect(classifyAutkSpec({ data: [{}] })).toBe('data');
      expect(classifyAutkSpec({ data: [], compute: [] })).toBe('unknown');
    });

    test('the string form tolerates garbage, so a half-typed spec cannot throw at render', () => {
      expect(classifyAutkSpecString('{"data": [{}]}')).toBe('data');
      expect(classifyAutkSpecString('{ not json')).toBe('unknown');
      expect(classifyAutkSpecString(undefined)).toBe('unknown');
      expect(classifyAutkSpecString('')).toBe('unknown');
    });

    test('describeAutkRun pluralises and lists', () => {
      expect(describeAutkRun('Loaded', 'table', ['a'])).toBe('Loaded 1 table: a');
      expect(describeAutkRun('Computed', 'layer', ['a (3 rows)', 'b (0 rows)']))
        .toBe('Computed 2 layers: a (3 rows), b (0 rows)');
      expect(describeAutkRun('Loaded', 'table', [])).toMatch(/nothing/);
    });
  });

  describe('requestedLayerTables (autk data-spec contract)', () => {
    test('osm: one table per requested layer, using autk-db naming', () => {
      expect(requestedLayerTables([{
        type: 'osm',
        outputTableName: 'table_osm',
        autoLoadLayers: { layers: ['surface', 'parks', 'water', 'roads'] },
      }])).toEqual([
        'table_osm_surface', 'table_osm_parks', 'table_osm_water', 'table_osm_roads',
      ]);
    });

    test('osm: dropOsmTable does not make the raw osm tables expected', () => {
      const names = requestedLayerTables([{
        type: 'osm',
        outputTableName: 'table_osm',
        autoLoadLayers: { dropOsmTable: true, layers: ['roads'] },
      }]);
      expect(names).toEqual(['table_osm_roads']);
      expect(names).not.toContain('table_osm');
      expect(names).not.toContain('table_osm_boundaries');
    });

    test('geojson / csv / json: the declared outputTableName', () => {
      expect(requestedLayerTables([
        { type: 'geojson', outputTableName: 'g' },
        { type: 'csv', outputTableName: 'c' },
        { type: 'json', outputTableName: 'j' },
      ])).toEqual(['g', 'c', 'j']);
    });

    test('join: expects nothing (it rewrites a table another source created)', () => {
      expect(requestedLayerTables([{
        type: 'join',
        dataRef: 'table_osm_roads',
        joinDataRef: 'lst',
        output: { type: 'MODIFY_ROOT' },
      }])).toEqual([]);
    });

    test('tolerates specs with nothing to promise', () => {
      expect(requestedLayerTables([])).toEqual([]);
      expect(requestedLayerTables(undefined as any)).toEqual([]);
      // osm with no autoLoadLayers splits no layers, so it promises no layer table.
      expect(requestedLayerTables([{ type: 'osm', outputTableName: 'table_osm' }])).toEqual([]);
    });
  });
});
