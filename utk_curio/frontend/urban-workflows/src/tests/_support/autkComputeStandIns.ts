/**
 * What a suite that runs Autark compute passes stands autk-compute in with,
 * and the autk-grammar build the app bundles, which runs them: its
 * `runCompute`, `createComputeAdapter` and `tableKey` are the grammar's own.
 * jsdom has no WebGPU, so the stand-in hands each GPGPU dispatch and each
 * render pipeline run to `computeRuns`, which a suite sets, in the error
 * scopes autk-compute's own build runs a pass's GPU work in (its
 * `GpuPipeline`'s `submitInErrorScopes`), on a device that reports in a scope
 * the GPU error a suite sets in `gpuErrors`: a pass the GPU refused rejects as
 * autk-compute rejects it. Free of app imports, so a `jest.mock` factory can
 * require it. Autark's packages are mocked virtually, as every suite mocks
 * them (tests/mockKinds.test.ts):
 *
 *     jest.mock("@urban-toolkit/autk-grammar", () => require("<this file>").grammarBuild(), { virtual: true });
 *     jest.mock("@urban-toolkit/autk-compute", () => require("<this file>").autkComputeModule, { virtual: true });
 *     jest.mock("@urban-toolkit/autk-core", () => require("<this file>").autkCoreBuild(), { virtual: true });
 *     jest.mock("@urban-toolkit/autk-map", () => require("<this file>").autkMapModule, { virtual: true });
 *     jest.mock("@urban-toolkit/autk-plot", () => require("<this file>").autkPlotModule, { virtual: true });
 *
 * The grammar build reads autk-db too, which each suite stands in itself.
 */
import * as path from 'path';
import { onTheCard, pictures, rays } from './shadeByRays';

/** Autark's packages, as the app installs them. */
const AUTARK = path.resolve(__dirname, '../../../node_modules/@urban-toolkit');

type Scope = 'validation' | 'internal' | 'out-of-memory';

/**
 * Each GPGPU dispatch and each render pipeline run, with the parameters
 * autk-compute was handed; each answers what its function answers. A GPGPU
 * dispatch hands its collection back, and a render run its viewpoints'
 * collection, unless a suite says otherwise.
 */
export const computeRuns = {
  gpgpu: jest.fn(async (params: any): Promise<any> => params.collection),
  render: jest.fn(async (params: any): Promise<any> => params.viewpoints.collection),
  /** Each set of pictures a shade pass takes from the sun, by how many points, how many directions and how fine. */
  sun: jest.fn((_asked: { points: number; directions: number; resolution: number }) => undefined),
  /** Each question a shade pass asks by rays: from how many points, toward how many directions, and for which buildings. */
  rays: jest.fn((_asked: { points: number; directions: number; query: any }) => undefined),
};

/** The GPU error each error scope reports when it is popped; none unless a suite sets one. */
export const gpuErrors: { next: Partial<Record<Scope, string>> } = { next: {} };

const scopes: Scope[] = [];

/** autk-compute's shared device: the error scopes a pass's GPU work is run in, pushed and popped. */
export const computeDevice = {
  pushErrorScope: jest.fn((scope: Scope) => {
    scopes.push(scope);
  }),
  popErrorScope: jest.fn(async () => {
    const scope = scopes.pop();
    const message = scope ? gpuErrors.next[scope] : undefined;
    return message ? { message } : null;
  }),
};

/**
 * *run*, as autk-compute's pipeline named *label* runs a pass's GPU work: in
 * the error scopes of autk-compute's own build on its device, rejected with
 * what they caught. The build, as CommonJS, is read when a pass first runs; it
 * reads autk-core, which a suite that runs passes stands in with
 * `autkCoreBuild`.
 */
function inErrorScopes(label: string, run: () => Promise<any>): Promise<any> {
  const { GpuPipeline } = computeBuild();
  return new GpuPipeline().submitInErrorScopes(computeDevice, label, run);
}

/** autk-compute's own build, as CommonJS. */
function computeBuild(): any {
  return jest.requireActual(`${AUTARK}/autk-compute/dist/autk-compute.umd.cjs`);
}

/**
 * autk-compute, as the stand-in: its pipelines and its engine, every one on its
 * shared device, its own functions that find where a pass looks from and
 * each of its looks, which need no GPU, and what a `shade` pass asks of it,
 * answered by rays (_support/shadeByRays).
 */
export const autkComputeModule = {
  generateViewOrigins: (...given: any[]) => computeBuild().generateViewOrigins(...given),
  expandCameraSamples: (...given: any[]) => computeBuild().expandCameraSamples(...given),
  ComputeGpgpu: class {
    run(params: any) {
      return inErrorScopes('ComputeGpgpu', () => computeRuns.gpgpu(params));
    }
  },
  ComputeRender: class {
    run(params: any) {
      return inErrorScopes('ComputeRender', () => computeRuns.render(params));
    }
    async prepare(city: any) {
      const scene = pictures(city);
      return {
        ...scene,
        runGpu(card: unknown, options: any) {
          computeRuns.sun({ points: city.receivers.length / 3, directions: options.sampling.directions.length, resolution: options.resolution });
          return inErrorScopes('directional occlusion', () => scene.runGpu(card, options));
        },
      };
    }
  },
  ComputeRaycast: class {
    async prepare(city: any) {
      const scene = rays(city);
      return {
        ...scene,
        run(options: any) {
          computeRuns.rays({ points: options.origins.length / 3, directions: options.sampling.directions.length, query: options.query });
          return scene.run(options);
        },
      };
    }
  },
  GpuWorkspace: { run: onTheCard },
  AutkComputeEngine: class {
    gpgpuPipeline(params: any) {
      return inErrorScopes('ComputeGpgpu', () => computeRuns.gpgpu(params));
    }
    renderPipeline(params: any) {
      return inErrorScopes('ComputeRender', () => computeRuns.render(params));
    }
  },
};

/** What a stand-in render run says one row's looks saw: each class's share, or each object's, of the looks and of their pixels. */
export type Seen = { classes?: Record<string, number>; objects?: Record<string, { looks: number; pixels: number }> };

/**
 * Has each render run see what *seen* says of it, for a suite whose passes
 * count by class or by object: *row* is the place of a viewpoint in its table,
 * and *params* what autk-compute was handed, whose layers are the city it
 * draws. An object is named `<layer>:<id>`, as autk-compute names one. The
 * grammar's own question of what autk-compute can do, one look at a hut, is
 * answered as the packed build answers it.
 */
export function rendersSee(seen: (params: any, row: number) => Seen): void {
  computeRuns.render.mockImplementation(async (params: any) => {
    const asked = params.layers.some((layer: any) => layer.id === 'hut');
    const counts = params.aggregation.type;
    const { collection } = params.viewpoints;
    return {
      ...collection,
      features: collection.features.map((feature: any, row: number) => {
        const { classes = {}, objects = {} } = asked ? { classes: { hut: 1 }, objects: { 'hut:0': { looks: 1, pixels: 1 } } } : seen(params, row);
        const render = counts === 'classes' ? { sampleCount: 1, classes } : {
          sampleCount: 1,
          objects: Object.fromEntries(Object.entries(objects).map(([name, { looks, pixels }]) => [
            name.split(':').map(encodeURIComponent).join(':'), { sampleRatio: looks, coverage: { fraction: pixels } },
          ])),
        };
        return { ...feature, properties: { ...feature.properties, compute: { ...feature.properties?.compute, render } } };
      }),
    };
  });
}

/** The render runs of a pass, with what autk-compute was handed, without the grammar's own question of what it can do. */
export const rendersOfPasses = (): any[] =>
  computeRuns.render.mock.calls.map(([params]) => params).filter((params) => !params.layers.some((layer: any) => layer.id === 'hut'));

/** The autk-grammar build the app bundles, as CommonJS. */
export function grammarBuild(): any {
  return require(`${AUTARK}/autk-grammar/dist/autk-grammar.umd.cjs`);
}

/**
 * autk-core, as CommonJS: its package names its ES build before its CommonJS
 * one, so the grammar gets this one, as the other tests of Autark's builds do.
 * It copies a shape's members with `structuredClone`, which jsdom's window does
 * not have.
 */
export function autkCoreBuild(): any {
  (globalThis as any).structuredClone ??= (value: unknown) => JSON.parse(JSON.stringify(value));
  return jest.requireActual(`${AUTARK}/autk-core/dist/autk-core.umd.cjs`);
}

/** autk-map and autk-plot: what the grammar build reads of them, as autk-map 5's names have it. */
export const autkMapModule = {
  AutkMap: class {},
  MapEvent: { CLICK: 'click' },
};
export const autkPlotModule = {
  PlotEvent: { CLICK: 'click', BRUSH: 'brush', BRUSH_X: 'brushX', BRUSH_Y: 'brushY' },
};

/** Forget the last test's runs, scopes and GPU errors, and answer as by default. */
export function resetComputeStandIns(): void {
  computeRuns.gpgpu.mockReset();
  computeRuns.gpgpu.mockImplementation(async (params: any) => params.collection);
  computeRuns.render.mockReset();
  computeRuns.render.mockImplementation(async (params: any) => params.viewpoints.collection);
  computeRuns.sun.mockClear();
  computeRuns.rays.mockClear();
  gpuErrors.next = {};
  scopes.length = 0;
  computeDevice.pushErrorScope.mockClear();
  computeDevice.popErrorScope.mockClear();
}
