/**
 * autk-map 5 throws where autk-map 4 logged, and the grammar's camera throws
 * too. What Curio does to a map once the grammar drew it either fails the run
 * that does it, saying why, or, with no run to fail, tells the person in a
 * warning: a node never stays half drawn, and a map's R key, a hidden map
 * framed once it is shown, a camera tour, a raster's edges and the e2e reader
 * of the maps throw nothing out of their handlers.
 *
 * - adapters/node/autkMapView: `frameMaps` and `keepMapViews` throw what the
 *   framing of a run throws; the R key, the resize that frames a hidden map
 *   and the tour report it.
 * - adapters/node/autkRasters `bleedRasterEdges`: a raster whose edges cannot
 *   be bled is reported, and the others are bled; one autk-map cannot color
 *   throws what autk-map said.
 * - adapters/node/autkMapDrawing `renderMapsForReading`: a map that cannot be
 *   asked for a frame leaves the others asked.
 * - utils/editFeatures/mapEditGeometry: the Map Editor's camera moves.
 * - adapters/node/autkGrammarBehavior: a run whose map cannot be framed and
 *   turned, or with a raster autk-map cannot color, fails, destroys its maps
 *   and leaves the node ready for the next run; the R key of a drawn map warns
 *   and leaves the node done.
 *
 * The grammar is the stand-in of _support/autkNodeMocks, and its `applyCamera`
 * is autk-grammar's own (_support/autkApplyCamera).
 */
jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({
  JavaScriptInterpreter: class { },
}));
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => ({
    ...require('../../_support/autkNodeMocks').autkGrammarModule,
    applyCamera: (map: any, camera: any) => mockApplyCamera(map, camera),
  }),
  { virtual: true },
);
// What autk-grammar's build imports, which it reads none of while it loads.
jest.mock('@urban-toolkit/autk-db', () => ({}), { virtual: true });
jest.mock('@urban-toolkit/autk-map', () => ({}), { virtual: true });
jest.mock('@urban-toolkit/autk-plot', () => ({}), { virtual: true });
// The one export the grammar's build reads of autk-core as it loads.
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkApplyCamera').autkCoreAtLoad(), { virtual: true });
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });

import { act } from '@testing-library/react';
import { renderMapsForReading, trackMaps } from '../../../adapters/node/autkMapDrawing';
import { attachSpecCameras, frameMaps, keepMapViews, mapViews } from '../../../adapters/node/autkMapView';
import { bleedRasterEdges } from '../../../adapters/node/autkRasters';
import { MAP_METRES } from '../../../utils/editFeatures/layerCoordinates';
import { cameraView, projectionOf, showView } from '../../../utils/editFeatures/mapEditGeometry';
import { drawnExports, drawnMaps, grammarRuns, resetAutkNodeMocks, showToast } from '../../_support/autkNodeMocks';
import { lastSelection, mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { grammarThatRan } from '../../_support/autkGrammarMaps';
import { grammarApplyCamera } from '../../_support/autkApplyCamera';
import { withFitBounds } from '../../_support/autkMapFit';

const mockApplyCamera = jest.fn(grammarApplyCamera());

/** What autk-map or the grammar throws in these tests. */
const BROKE = 'the camera broke';
const breaksOnce = () => mockApplyCamera.mockImplementationOnce(() => { throw new Error(BROKE); });

/** A raster layer autk-map cannot color, which it says at the first read of its colors. */
const NO_SCHEME = 'Unknown color scheme "viridis"';
const uncolored = () => ({
  layerInfo: { typeLayer: 'raster' },
  get rasterData(): Float32Array { throw new Error(NO_SCHEME); },
});

type View = { eye: number[]; lookAt: number[]; up: number[] };

/**
 * The map the stand-in grammar draws, as autk-map 5 holds one: its canvas
 * laid out at 960 by 600 (*shown*), its one layer 100 by 50 units from its
 * origin, a camera that keeps the view `resetCamera` sets, its `fitBounds`
 * (_support/autkMapFit), and autk-map's own `resetCamera`, which looks 10,000
 * units straight down on the origin.
 */
function shownMap(shown = { width: 960, height: 600 }) {
  const camera: any = {
    view: { eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] } as View,
    getEye: () => [...camera.view.eye],
    getLookAt: () => [...camera.view.lookAt],
    getUp: () => [...camera.view.up],
    getFovyRadians: () => Math.PI / 4,
    getFar: () => 5e5,
    resize: jest.fn(),
  };
  camera.resetCamera = jest.fn((up: number[], lookAt: number[], eye: number[]) => {
    camera.view = { eye: [...eye], lookAt: [...lookAt], up: [...up] };
  });
  const map: any = withFitBounds({
    camera,
    renderer: { pixelWidth: 1920, pixelHeight: 1200 },
    canvas: {
      get offsetWidth() { return shown.width; },
      get offsetHeight() { return shown.height; },
    },
    layerManager: { layers: [{ position: new Float32Array([0, 0, 100, 50]), _dimension: 2 }], hasOrigin: true, origin: [1000, 2000] },
    requestRender: jest.fn(),
    updateRenderInfo: jest.fn(),
    destroy: jest.fn(),
  });
  map.resetCamera = jest.fn(() => camera.resetCamera([0, 1, 0], [0, 0, 0], [0, 0, 10000]));
  return map;
}

const TILTED = { pitch: 50, bearing: 30 };
const LAYERS = [{ dataRef: 'input_0', isPick: true }];

/** The grammar that drew *map* for a document whose map writes *camera*, each map given its camera, as the node gives it. */
function drawnWith(map: any, camera: Record<string, unknown> = TILTED, play?: any) {
  const spec = { map: { camera, layerRefs: LAYERS } };
  const grammar = grammarThatRan(spec, map);
  (attachSpecCameras as (...args: any[]) => void)(grammar, spec, mockApplyCamera, play);
  return grammar;
}

let warn: jest.SpyInstance;

beforeEach(() => {
  resetAutkNodeMocks();
  mockApplyCamera.mockClear();
  drawnMaps.make = shownMap;
  stubWebGpu();
  warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
});

afterEach(() => {
  unstubWebGpu();
  warn.mockRestore();
});

describe('a map framed by its node', () => {
  test('a camera that cannot turn the map fails the framing a run does, saying why', () => {
    const map = shownMap();
    const report = jest.fn();
    breaksOnce();
    expect(() => frameMaps(drawnWith(map), report)).toThrow(BROKE);
    expect(report).not.toHaveBeenCalled();
  });

  test('its R key, outside any run, throws nothing and tells the node why it could not frame and turn the map', () => {
    const map = shownMap();
    const report = jest.fn();
    frameMaps(drawnWith(map), report);
    breaksOnce();
    expect(() => map.resetCamera()).not.toThrow();
    expect(report).toHaveBeenCalledWith(`The map could not be framed and turned by its camera: ${BROKE}`);
    // The next press frames and turns it again.
    report.mockClear();
    map.resetCamera();
    expect(report).not.toHaveBeenCalled();
    expect(mockApplyCamera).toHaveBeenCalledTimes(3);
  });

  test('a map drawn while hidden, which its first resize frames, throws nothing into the resize and tells the node why', () => {
    const shown = { width: 0, height: 0 };
    const map = shownMap(shown);
    const report = jest.fn();
    frameMaps(drawnWith(map), report);
    expect(mockApplyCamera).not.toHaveBeenCalled();

    shown.width = 960;
    shown.height = 600;
    breaksOnce();
    const uncaught = jest.fn();
    window.addEventListener('error', uncaught);
    try {
      window.dispatchEvent(new Event('resize'));
    } finally {
      window.removeEventListener('error', uncaught);
    }
    expect(uncaught).not.toHaveBeenCalled();
    expect(report).toHaveBeenCalledWith(`The map could not be framed and turned by its camera: ${BROKE}`);
  });

  test('a camera tour that cannot play leaves the map framed and turned, and tells the node why', () => {
    const map = shownMap();
    const report = jest.fn();
    const play = jest.fn(() => { throw new Error('the tour broke'); });
    frameMaps(drawnWith(map, { ...TILTED, motion: [{ type: 'bearing', amount: 90, seconds: 1 }] }, play), report);
    expect(play).toHaveBeenCalledTimes(1);
    expect(report).toHaveBeenCalledWith("The map's camera tour could not play: the tour broke");
    expect(mockApplyCamera).toHaveBeenCalledTimes(1);
  });

  test('a map whose view a draw put back tells the node, on its R key, why it could not frame and turn it', () => {
    const first = shownMap();
    frameMaps(drawnWith(first));
    const views = mapViews(drawnWith(first));
    const map = shownMap();
    const report = jest.fn();
    keepMapViews(drawnWith(map), views, null, report);
    breaksOnce();
    expect(() => map.resetCamera()).not.toThrow();
    expect(report).toHaveBeenCalledWith(`The map could not be framed and turned by its camera: ${BROKE}`);
  });

  test('with no node to tell, the R key says why on the console', () => {
    const map = shownMap();
    frameMaps(drawnWith(map));
    breaksOnce();
    expect(() => map.resetCamera()).not.toThrow();
    expect(warn).toHaveBeenCalledWith('[autk-map]', `The map could not be framed and turned by its camera: ${BROKE}`);
  });
});

describe("a raster's edges", () => {
  /** A raster layer of two cells, the first colored, the second clear. */
  const raster = () => ({
    layerInfo: { typeLayer: 'raster' },
    rasterData: new Float32Array([0.2, 0.4, 0.6, 1, 0, 0, 0, 0]),
    rasterResX: 2,
    rasterResY: 1,
    makeLayerDataDirty: jest.fn(),
  });

  test('a raster whose layer autk-map cannot find is reported, and the others are bled', () => {
    const rain = raster();
    const map = { layerManager: { searchByLayerId: (id: string) => (id === 'rain' ? rain : null) }, requestRender: jest.fn() };
    const grammar = {
      mapLayers: (table: string) => {
        if (table === 'heat') throw new Error('Layer "heat" not found.');
        return [{ map, layerId: table }];
      },
    };
    const report = jest.fn();
    const spec = { map: { layerRefs: [{ dataRef: 'heat' }, { dataRef: 'rain' }] } };
    expect(() => bleedRasterEdges(grammar, spec, report)).not.toThrow();

    expect(report).toHaveBeenCalledTimes(1);
    expect(report.mock.calls[0][0]).toContain('The raster "heat" is drawn with dark lines');
    expect(report.mock.calls[0][0]).toContain('Layer "heat" not found.');
    // The clear cell takes its colored neighbor's color, and the map draws it.
    expect(Array.from(rain.rasterData.slice(4, 7))).toEqual(Array.from(rain.rasterData.slice(0, 3)));
    expect(rain.makeLayerDataDirty).toHaveBeenCalled();
    expect(map.requestRender).toHaveBeenCalled();
  });

  test('a raster autk-map cannot color throws what autk-map said, and is not reported as drawn', () => {
    const map = { layerManager: { searchByLayerId: uncolored }, requestRender: jest.fn() };
    const grammar = { mapLayers: (table: string) => [{ map, layerId: table }] };
    const report = jest.fn();
    expect(() => bleedRasterEdges(grammar, { map: { layerRefs: [{ dataRef: 'rain' }] } }, report)).toThrow(NO_SCHEME);
    expect(report).not.toHaveBeenCalled();
  });
});

describe('the maps read for a capture', () => {
  test('a map that cannot be asked for a frame leaves the others asked, and the read goes on', async () => {
    const frame = jest.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
      callback(0);
      return 0;
    });
    const broken = { requestRender: jest.fn(() => { throw new Error('destroyed'); }), destroy: jest.fn() };
    const working = { requestRender: jest.fn(), destroy: jest.fn() };
    const drop = trackMaps({ maps: [broken, working] });
    try {
      await expect(renderMapsForReading()).resolves.toBeUndefined();
      expect(working.requestRender).toHaveBeenCalled();
    } finally {
      drop();
      frame.mockRestore();
    }
  });
});

describe("the Map Editor's camera moves", () => {
  /** A map whose camera throws on every call. */
  const brokenMap = () => {
    const broken = () => { throw new Error(BROKE); };
    return {
      canvas: { isConnected: true, offsetWidth: 960, offsetHeight: 600 },
      camera: {
        getEye: broken, getUp: broken, getLookAt: broken, getViewProjectionMatrix: broken,
        resetCamera: broken, resize: broken,
      },
      layerManager: { origin: [0, 0] },
      requestRender: jest.fn(),
    };
  };

  test('a camera that throws reads as no view and no projection, and a move it refuses returns false', () => {
    const map = brokenMap();
    expect(cameraView(map)).toBeNull();
    expect(projectionOf(map, MAP_METRES)).toBeNull();
    expect(showView(map, { eye: [0, 0, 10], lookAt: [0, 0, 0], up: [0, 1, 0] })).toBe(false);
  });

  test('a move the camera takes returns true', () => {
    const map = shownMap();
    expect(showView(map, { eye: [0, 0, 10], lookAt: [0, 0, 0], up: [0, 1, 0] })).toBe(true);
    expect(map.camera.view.eye).toEqual([0, 0, 10]);
  });
});

describe('an Autark node', () => {
  test('a run whose map cannot be framed and turned by its camera fails saying why, destroys its maps, and the next run draws and picks', async () => {
    const node = mountAutkNode('throws-1');
    breaksOnce();
    await node.run({ map: { camera: TILTED, layerRefs: LAYERS } });
    expect(node.lastOutput()).toMatchObject({
      code: 'error',
      content: `The map could not be framed and turned by its camera: ${BROKE}`,
    });
    expect(grammarRuns[0].maps[0].destroy).toHaveBeenCalled();

    await node.run({ map: { camera: TILTED, layerRefs: LAYERS } });
    expect(node.lastOutput()).toMatchObject({ code: 'success' });
    act(() => grammarRuns[1].pick([0]));
    expect(lastSelection(node)).toMatchObject({ layerRef: 'input_0' });
  });

  test('a run with a raster autk-map cannot color fails saying why, destroys its maps, and the next run draws', async () => {
    drawnExports.of = (_table, handed) => handed;
    drawnMaps.make = () => {
      const map = shownMap();
      map.layerManager.searchByLayerId = uncolored;
      return map;
    };
    const node = mountAutkNode('throws-3');
    await node.run({ map: { layerRefs: LAYERS } });
    expect(node.lastOutput()).toMatchObject({ code: 'error', content: NO_SCHEME });
    expect(grammarRuns[0].maps[0].destroy).toHaveBeenCalled();

    drawnMaps.make = shownMap;
    await node.run({ map: { layerRefs: LAYERS } });
    expect(node.lastOutput()).toMatchObject({ code: 'success' });
  });

  test("the R key of a drawn map whose camera then cannot turn it warns the person, and the node stays done", async () => {
    const node = mountAutkNode('throws-2');
    await node.run({ map: { camera: TILTED, layerRefs: LAYERS } });
    expect(node.lastOutput()).toMatchObject({ code: 'success' });
    const [map] = grammarRuns[0].maps;

    breaksOnce();
    expect(() => map.resetCamera()).not.toThrow();
    expect(showToast).toHaveBeenCalledWith(`The map could not be framed and turned by its camera: ${BROKE}`, 'warning');
    expect(node.lastOutput()).toMatchObject({ code: 'success' });
    expect(map.destroy).not.toHaveBeenCalled();
  });
});
