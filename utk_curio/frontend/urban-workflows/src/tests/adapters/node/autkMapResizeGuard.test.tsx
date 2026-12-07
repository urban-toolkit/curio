/**
 * An Autark node sends the window resize autk-map sizes its maps on
 * (adapters/node/autkGrammarBehavior) once the node's size has settled, 150 ms
 * after it last changed, and drops one that would change nothing, since each
 * makes every map on the page build its GPU targets again.
 *
 * A node dragged from A to B and back to A within those 150 ms is back at the
 * size it last sent. A map its run made while it was at B draws at B, on a
 * canvas laid out at A, and so does one another node's resize sized while it
 * was at B: the node still sends the resize, so the map draws at its canvas's
 * size. A node that settles while its run still loads holds only the last
 * run's maps, so the run sizes each map it made to its canvas as it ends,
 * before it puts back the view of the map before it on a node that keeps its
 * view (`keepsView`). With its map at its canvas's size, a node back at A
 * sends nothing.
 *
 * A run fits a map in terrain mode to its terrain at the size the map draws
 * at then. One the run's end sized to its canvas, or one a window resize
 * sized while the run loaded, is fit again for its canvas's size as the run
 * ends, and one drawn while hidden once it is first shown; one no window
 * resize reached while the run loaded, or one a resize left at its size,
 * keeps its fit. Its R key, pressed before its node's resize goes out, sizes
 * it to its canvas, then fits it.
 *
 * The grammar is a stand-in that makes one real autk-map map on the node's
 * canvas, sized to it and following the window's resizes as autk-map's
 * `init()` does, which jsdom cannot run: it asks for WebGPU. In terrain mode,
 * the map's terrain is a stand-in whose fit records the size the map draws
 * at. A test can hold a run before it makes its map and once it made it, on a
 * node mounted for it or on one whose last run has ended. jsdom lays nothing
 * out, so the node's body measures the size each test gives it, and a map's
 * canvas the size the node gave the element the canvas fills.
 */
import React from 'react';
import * as path from 'path';
import { render, act, waitFor } from '@testing-library/react';
import { grammarThatRan } from '../../_support/autkGrammarMaps';

// The node reads its input edge from the flow context (hook/useGrammarInputState);
// the real provider would load the whole node registry, vega included.
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ edges: [], nodeExecStatus: {} }),
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
// One upstream row, so the map's `input_0` table resolves and the node gets as
// far as running the grammar.
jest.mock('../../../services/api', () => ({
  fetchData: jest.fn().mockResolvedValue({
    dataType: 'geodataframe',
    data: {
      type: 'FeatureCollection',
      features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { pop: 1 } }],
    },
  }),
  fetchPreviewData: jest.fn(),
}));
jest.mock('../../../JavaScriptInterpreter', () => ({
  JavaScriptInterpreter: class { },
}));

// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });

// The autk-map build the app bundles, as CommonJS.
const { AutkMap: mockAutkMap } = require(path.resolve(
  __dirname, '../../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs',
));

/** Every map the stand-in grammar made, in order. */
const mockMaps: any[] = [];
/** What a run waits for before it makes its map. */
let mockBeforeTheMap: Promise<void> = Promise.resolve();
/** What a run waits for once it made its map, before it ends. */
let mockAfterTheMap: Promise<void> = Promise.resolve();
/** Told once a run made its map. */
let mockMapMade: () => void = () => undefined;
/** Whether a run's map is in terrain mode. */
let mockInTerrainMode = false;
/** The CSS size the map drew at as each fit to its terrain was made, in order. */
const mockFits: number[][] = [];

const mockAutkGrammar = jest.fn().mockImplementation((targets: Record<string, string>) => {
  const grammar: any = { data: {} };
  grammar.run = jest.fn(async (spec: any) => {
    await mockBeforeTheMap;
    const map = new mockAutkMap(document.getElementById(targets.map));
    // jsdom has nothing to draw with.
    map.render = () => undefined;
    // What autk-map's init() does for the map's size: it sizes the map to its
    // canvas now, and again on each window resize.
    map._resizeEvents.bindEvents();
    map._resizeEvents.resize();
    if (mockInTerrainMode) {
      // autk-map's terrain path, which `loadTerrain` makes, in its place: its
      // `resetCamera` fits the camera to the terrain at the size the map draws
      // at, which each fit records. The run fits the map to its terrain once
      // it loaded it, as autk-grammar's does.
      map._terrainRenderPath = {
        maxHeight: 0,
        resetCamera: () => { mockFits.push([map.renderer.cssWidth, map.renderer.cssHeight]); },
        destroy: () => undefined,
      };
      map.resetCamera();
    }
    mockMaps.push(map);
    Object.assign(grammar, grammarThatRan(spec, map));
    map.draw();
    mockMapMade();
    await mockAfterTheMap;
  });
  grammar.destroy = jest.fn(() => {
    for (const map of grammar.maps ?? []) map.destroy();
    if (Array.isArray(grammar.maps)) grammar.maps.length = 0;
  });
  return grammar;
});
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => ({
    AutkGrammar: mockAutkGrammar,
    // autk-grammar's arrangeViews, which places each view's pane.
    arrangeViews: require('../../_support/autkArrangeViews').arrangeViews,
  }),
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });

import { useAutkGrammarBehavior, type AutkBehaviorOptions } from '../../../adapters/node/autkGrammarBehavior';
import { __resetWebGpuSupportCache } from '../../../utils/webgpuSupport';

const MAP = JSON.stringify({ map: { layerRefs: [{ dataRef: 'input_0' }] } });

type Size = { width: number; height: number };
/** The node's size as it opens and once it is back. */
const A: Size = { width: 480, height: 300 };
/** The node's size while it is dragged. */
const B: Size = { width: 480, height: 600 };

/** The element the node is rendered in. */
let host: HTMLElement | null = null;
/** The size of the node's body, the element the node sizes its map's element to. */
let body: Size = A;
/** Each element a ResizeObserver of the node observes, with what it calls. */
let observed: Array<{ target: Element; observer: StandInResizeObserver }> = [];

/** jsdom has no ResizeObserver; the node watches its body with one. */
class StandInResizeObserver {
  constructor(readonly callback: (entries: unknown[], observer: StandInResizeObserver) => void) { }

  observe(target: Element): void {
    observed.push({ target, observer: this });
  }

  unobserve(): void {
    // Only disconnect() ends what the node observes.
  }

  disconnect(): void {
    observed = observed.filter(({ observer }) => observer !== this);
  }
}

/** The node's body: the first element of what the node renders. */
const nodeBody = (): Element | null => host?.firstElementChild ?? null;

/** The node is laid out at *size*, and its ResizeObserver is told, as a browser tells it. */
function resizeBody(size: Size): void {
  body = size;
  for (const { target, observer } of observed) {
    if (target === nodeBody()) observer.callback([], observer);
  }
}

/** The size a map's *canvas* is laid out at: the size the node gave the element it fills, in pixels. */
function laidOut(canvas: HTMLElement): Size {
  for (let element = canvas.parentElement; element; element = element.parentElement) {
    if (element.style.width.endsWith('px') && element.style.height.endsWith('px')) {
      return { width: parseFloat(element.style.width), height: parseFloat(element.style.height) };
    }
  }
  return { width: 0, height: 0 };
}

/** The CSS size *map*'s renderer draws at, and the size its canvas is laid out at. */
const sizes = (map: any) => ({
  renderer: [map.renderer.cssWidth, map.renderer.cssHeight],
  canvas: [map.canvas.offsetWidth, map.canvas.offsetHeight],
});

/** How many of the node's runs have reached the grammar's own run. */
const runsAtTheGrammar = (): number =>
  mockAutkGrammar.mock.results.filter((result) => (result.value?.run?.mock?.calls?.length ?? 0) > 0).length;

/** Whether the node's run has reached the grammar's own run. */
const reachedTheGrammar = (): boolean => runsAtTheGrammar() > 0;

/** The node on the page: `run()` runs it to its end, `start()` starts a run. */
type MountedNode = { run: () => Promise<void>; start: () => Promise<void> };

/** Mount the node, its hook given *options*, its third argument (`keepsView` among them). */
function mountNode(options: AutkBehaviorOptions = {}): MountedNode {
  let apply: (spec: string) => Promise<void> = async () => { };
  const setOutput = jest.fn();
  const setCode = jest.fn();
  const Probe: React.FC = () => {
    const behavior = useAutkGrammarBehavior(
      { nodeId: 'map-1', input: { path: 'art-1', dataType: 'geodataframe' }, defaultCode: '{}' } as any,
      { output: { code: '', content: '' }, setOutput, setCode, templateData: {} } as any,
      options,
    );
    apply = behavior.applyGrammar as (spec: string) => Promise<void>;
    return <div ref={(el) => { host = el; }}>{behavior.contentComponent}</div>;
  };
  render(<Probe />);
  return {
    run: async () => {
      await act(async () => { await apply(MAP); });
    },
    start: () => apply(MAP),
  };
}

/**
 * Mount the node, or take *mounted*, a node whose last run has ended, and
 * start its run, which waits before it makes its map and again once it made
 * it: `makeMap()` lets it make its map, at the size the node is laid out at
 * then, and waits until it has; `end()` lets it end and waits until it has.
 */
async function startHeldRun(mounted?: MountedNode): Promise<{ makeMap: () => Promise<void>; end: () => Promise<void> }> {
  let goOn!: () => void;
  mockBeforeTheMap = new Promise<void>((resolve) => { goOn = resolve; });
  let finish!: () => void;
  mockAfterTheMap = new Promise<void>((resolve) => { finish = resolve; });
  const made = new Promise<void>((resolve) => { mockMapMade = resolve; });
  const node = mounted ?? mountNode();
  // The node's runs that reached the grammar before this one: none on a node mounted for it.
  const before = runsAtTheGrammar();
  let running!: Promise<void>;
  await act(async () => {
    running = node.start();
    // Until the run reaches the grammar, which waits before it makes its map.
    for (let i = 0; i < 500 && runsAtTheGrammar() === before; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 10));
    }
  });
  expect(runsAtTheGrammar()).toBe(before + 1);
  return {
    makeMap: () => act(async () => {
      goOn();
      await made;
    }),
    end: () => act(async () => {
      finish();
      await running;
    }),
  };
}

/** Wait past the 150 ms the node waits for its size to settle, and for the resize it then sends or drops. */
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 400)); });

beforeEach(() => {
  mockMaps.length = 0;
  mockBeforeTheMap = Promise.resolve();
  mockAfterTheMap = Promise.resolve();
  mockMapMade = () => undefined;
  mockInTerrainMode = false;
  mockFits.length = 0;
  mockAutkGrammar.mockClear();
  host = null;
  body = A;
  observed = [];
  (globalThis as any).ResizeObserver = StandInResizeObserver;
  jest.spyOn(Element.prototype, 'clientWidth', 'get')
    .mockImplementation(function (this: Element) { return this === nodeBody() ? body.width : 0; });
  jest.spyOn(Element.prototype, 'clientHeight', 'get')
    .mockImplementation(function (this: Element) { return this === nodeBody() ? body.height : 0; });
  jest.spyOn(HTMLElement.prototype, 'offsetWidth', 'get')
    .mockImplementation(function (this: HTMLElement) { return this instanceof HTMLCanvasElement ? laidOut(this).width : 0; });
  jest.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
    .mockImplementation(function (this: HTMLElement) { return this instanceof HTMLCanvasElement ? laidOut(this).height : 0; });
  __resetWebGpuSupportCache();
  Object.defineProperty(navigator, 'gpu', {
    configurable: true,
    value: {
      requestAdapter: jest.fn().mockResolvedValue({ name: 'fake' }),
      getPreferredCanvasFormat: () => 'bgra8unorm',
    },
  });
});

afterEach(() => {
  for (const map of mockMaps) map.destroy();
  jest.restoreAllMocks();
  delete (globalThis as any).ResizeObserver;
  __resetWebGpuSupportCache();
  Object.defineProperty(navigator, 'gpu', { configurable: true, value: undefined });
});

test("a map made while its node was dragged draws at its canvas's size once the node settles back at the size it last sent", async () => {
  let release!: () => void;
  mockBeforeTheMap = new Promise<void>((resolve) => { release = resolve; });
  const made = new Promise<void>((resolve) => { mockMapMade = resolve; });
  // The node opens at A and sends its resize at once, which it remembers.
  const node = mountNode();
  let running!: Promise<void>;
  await act(async () => {
    running = node.start();
    // Until the run reaches the grammar, which waits before it makes its map.
    for (let i = 0; i < 500 && !reachedTheGrammar(); i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 10));
    }
  });
  expect(reachedTheGrammar()).toBe(true);

  await act(async () => {
    // The node is dragged to B, and its run makes its map meanwhile, at the
    // size its canvas is laid out at then...
    resizeBody(B);
    release();
    await made;
    expect(sizes(mockMaps[0])).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });
    // ...and is back at A before its resize was sent: nothing between waits
    // for a timer, so the 150 ms the node waits for its size cannot pass.
    resizeBody(A);
    await running;
  });

  // Once the node's size settles, the map draws at its canvas's size.
  await waitFor(() => {
    expect(sizes(mockMaps[0])).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
  }, { timeout: 2000 });
});

test("a node back at the size it last sent sends no resize while its map draws at its canvas's size", async () => {
  const node = mountNode();
  await node.run();
  const [map] = mockMaps;
  expect(sizes(map)).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });

  const sent = jest.fn();
  window.addEventListener('resize', sent);
  try {
    // Dragged to B and back to A within the 150 ms the node waits for its size to settle.
    resizeBody(B);
    resizeBody(A);
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 400)); });
  } finally {
    window.removeEventListener('resize', sent);
  }
  expect(sent).not.toHaveBeenCalled();
  expect(sizes(map)).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
});

test("a map whose node settles back at the size it last sent while its run still loads draws at its canvas's size once the run ends", async () => {
  const run = await startHeldRun();
  // The node is dragged to B, and its run makes its map meanwhile, at B...
  resizeBody(B);
  await run.makeMap();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });
  // ...and it settles back at A while the run still loads: the resize it
  // would send is the one it last sent, and the node holds no map of this
  // run yet to find drawing at another size.
  resizeBody(A);
  await settle();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [B.width, B.height], canvas: [A.width, A.height] });

  // As the run ends, it sizes its map to its canvas.
  await run.end();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
});

test("a map whose node keeps its view and settles back at the size it last sent while its run still loads draws at its canvas's size once the run ends, at the view of the map before it", async () => {
  // A node that keeps its maps' view from run to run, as one a Map Editor
  // node feeds does. Its first run draws at A, and that map is zoomed and
  // panned.
  const node = mountNode({ keepsView: true });
  await node.run();
  const [first] = mockMaps;
  first.camera.resetCamera([0, 1, 0], [120, -80, 0], [120, -80, 2500]);
  const view = { eye: first.camera.getEye(), lookAt: first.camera.getLookAt() };

  // Its next run is held. The node is dragged to B, where the run makes its
  // map, and settles back at A while the run still loads: the resize it
  // would send is the one it last sent, and the node holds no map of this
  // run yet to find drawing at another size.
  const run = await startHeldRun(node);
  resizeBody(B);
  await run.makeMap();
  const second = mockMaps[1];
  expect(sizes(second)).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });
  resizeBody(A);
  await settle();
  expect(sizes(second)).toEqual({ renderer: [B.width, B.height], canvas: [A.width, A.height] });

  // As the run ends, it sizes its map to its canvas and puts back the view.
  await run.end();
  expect(sizes(second)).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
  expect(second.camera.getEye()).toEqual(view.eye);
  expect(second.camera.getLookAt()).toEqual(view.lookAt);
});

test("a map another node's resize sized while its node was dragged draws at its canvas's size once the node settles back at the size it last sent", async () => {
  const node = mountNode();
  await node.run();
  const [map] = mockMaps;
  // The node is dragged to B, where another node's resize sizes its map...
  resizeBody(B);
  window.dispatchEvent(new Event('resize'));
  expect(sizes(map)).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });
  // ...and it settles back at A, the size it last sent.
  resizeBody(A);
  await settle();
  expect(sizes(map)).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
});

test("a map in terrain mode its run made at the size it is shown at, with no resize while it loaded, keeps the fit its run gave it", async () => {
  mockInTerrainMode = true;
  await mountNode().run();
  expect(mockFits).toEqual([[A.width, A.height]]);
});

test("a map in terrain mode its run made while its node was dragged is fit to its terrain again for its canvas's size as the run ends", async () => {
  mockInTerrainMode = true;
  const run = await startHeldRun();
  // The node is dragged to B, where its run makes its map and fits it to its
  // terrain, and settles back at A while the run still loads: nothing sizes
  // the map then.
  resizeBody(B);
  await run.makeMap();
  resizeBody(A);
  await settle();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [B.width, B.height], canvas: [A.width, A.height] });
  expect(mockFits).toEqual([[B.width, B.height]]);

  // As the run ends, it sizes the map to its canvas and fits it again.
  await run.end();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
  expect(mockFits).toEqual([[B.width, B.height], [A.width, A.height]]);
});

test("a map in terrain mode a window resize sized while its run loaded is fit to its terrain again for that size as the run ends", async () => {
  mockInTerrainMode = true;
  const run = await startHeldRun();
  // The run makes its map at A and fits it to its terrain; the node is then
  // dragged to B and settles there while the run still loads, and the resize
  // it sends sizes the map.
  await run.makeMap();
  resizeBody(B);
  await settle();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });
  expect(mockFits).toEqual([[A.width, A.height]]);

  await run.end();
  expect(mockFits).toEqual([[A.width, A.height], [B.width, B.height]]);
});

test("a map in terrain mode another node's resize left at its size while its run loaded keeps the fit its run gave it", async () => {
  mockInTerrainMode = true;
  const run = await startHeldRun();
  // The run makes its map at A and fits it to its terrain; another node's
  // resize comes while the run still loads, and leaves the map at A.
  await run.makeMap();
  window.dispatchEvent(new Event('resize'));
  expect(sizes(mockMaps[0])).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
  expect(mockFits).toEqual([[A.width, A.height]]);

  await run.end();
  expect(mockFits).toEqual([[A.width, A.height]]);
});

test("a map in terrain mode drawn while hidden is fit to its terrain once it is first shown, for the size it is shown at", async () => {
  mockInTerrainMode = true;
  // A collapsed scenario's member: its node is not laid out.
  body = { width: 0, height: 0 };
  const node = mountNode();
  await node.run();
  expect(mockFits).toHaveLength(1);

  resizeBody(A);
  await settle();
  expect(sizes(mockMaps[0])).toEqual({ renderer: [A.width, A.height], canvas: [A.width, A.height] });
  expect(mockFits).toHaveLength(2);
  expect(mockFits[1]).toEqual([A.width, A.height]);
});

test("a map in terrain mode whose R key is pressed while it draws at another size than its canvas is fit to its terrain at its canvas's size", async () => {
  mockInTerrainMode = true;
  await mountNode().run();
  const [map] = mockMaps;
  expect(mockFits).toEqual([[A.width, A.height]]);

  // The node is dragged to B, and the map's R key is pressed before the
  // node's resize goes out, 150 ms after its size last changed.
  resizeBody(B);
  expect(sizes(map)).toEqual({ renderer: [A.width, A.height], canvas: [B.width, B.height] });
  map.resetCamera();
  expect(mockFits).toEqual([[A.width, A.height], [B.width, B.height]]);
  expect(sizes(map)).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });

  // The node's resize, once it goes out, fits nothing again.
  await settle();
  expect(sizes(map)).toEqual({ renderer: [B.width, B.height], canvas: [B.width, B.height] });
  expect(mockFits).toEqual([[A.width, A.height], [B.width, B.height]]);
});
