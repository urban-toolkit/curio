/**
 * What a suite that mounts an Autark node (_support/autkNode) mocks the node's
 * modules with: the flow, the toasts, the input it fetches, and a stand-in
 * grammar that records what the node hands it and reports picks and brushes
 * as autk-grammar does. Free of app imports, so a `jest.mock` factory can
 * require it:
 *
 *     jest.mock("<src>/providers/FlowProvider", () => require("<this file>").flowProviderModule);
 */
import { arrangeViews } from './autkArrangeViews';

/** One run of the stand-in grammar. */
export type GrammarRun = {
  targets: Record<string, unknown>;
  spec: any;
  /** A pick on the map, as autk-grammar reports one: drawn positions. */
  pick: (selection: number[]) => void;
  /** A brush on the plot, as autk-grammar reports one: positions in the plot's table. */
  brush: (selection: number[]) => void;
  /** A pick as autk-grammar 5.0.0 reports one: on the map *mapId* names, on its layer *layerId*, drawn positions. */
  pickOn: (mapId: string | number, layerId: string, selection: number[]) => void;
  /** A brush as autk-grammar 5.0.0 reports one: on the plot *plotId* names (its `id`, else its `dataRef`). */
  brushOn: (plotId: string, selection: number[]) => void;
  /** Each highlight the node asked of this run's map, in order: the table and the positions lit up (none: cleared). */
  highlights: Array<[string, number[]]>;
  /** The map each of `highlights` named, by autk-grammar's `mapId` (none: every map that draws the table). */
  highlightMaps: Array<string | number | undefined>;
  /** Each selection the node asked of this run's plot, in order: the plot and its positions (none: cleared). */
  plotSelections: Array<[string, number[]]>;
  /**
   * Every highlight and plot selection the node asked of this run, in the
   * order asked: a map's table, its positions (none: cleared) and the map
   * named, or a plot and its positions (none: cleared).
   */
  calls: Array<['map', string, number[], string | number | undefined] | ['plot', string, number[]]>;
  /** The maps this run drew, made by `drawnMaps.make` when a test sets it. */
  maps: any[];
  /**
   * The `destroy()` of the database this run went on, which ends its DuckDB
   * worker, as autk-db 5's AutkDb does: the one its data adapter handed on
   * when the run loaded its sources (`grammarLoads`), a node's own where the
   * node handed it one, else one the run made.
   */
  dbDestroy: jest.Mock;
  /** The grammar's `destroy()`, which ends its maps and lets go of its engine, as autk-grammar 5's does. */
  destroy: jest.Mock;
};

/** Every run of the stand-in grammar, in order. */
export const grammarRuns: GrammarRun[] = [];

/**
 * What makes the map a run draws, for a test that reads its camera; none
 * unless a test sets it. With `makeEach`, a run draws one map per map of its
 * spec, the k-th made by `makeEach(k)`.
 */
export const drawnMaps: { make: null | (() => any); makeEach: null | ((index: number) => any) } = { make: null, makeEach: null };

/**
 * What a run waits for once it made its maps, for a test that holds a draw
 * under way: the node has its maps only when the run ends. None unless a test
 * sets it.
 */
export const heldDraws: { until: Promise<void> | null } = { until: null };

/**
 * What the next run asks the database it went on once it made its maps, and
 * once a draw a test holds (`heldDraws`) goes on, as autk-grammar's run asks
 * autk-db for each layer it draws: the run ends once that ends, and fails
 * with what it throws. The next run only, and none unless a test sets it.
 */
export const drawAsks: { of: null | ((database: any) => Promise<unknown>) } = { of: null };

/**
 * What autk-db exports of each table the node hands a run, from the features
 * handed, as `grammar.data` holds it: a test that sets it makes autk-db leave
 * rows out or keep them in an order of its own. None unless a test sets it.
 * As autk-grammar 5.7.4's, `grammar.data` lists the tables of the default
 * workspace alone, each read from the run's database each time it is read,
 * unless a pass wrote it; the database the run went on exports a table of any
 * workspace, in the workspace it works in, and none once it has ended
 * (`dbDestroy`). The grammar's `mapLayers` lists each layer its maps drew with
 * the collection it handed autk-map: the table's export, each feature with a
 * geometry, as the run read it.
 */
export const drawnExports: { of: null | ((table: string, handed: any[]) => any[]) } = { of: null };

/**
 * Whether a run hands its spec's `workspaces` and each of its sources to the
 * grammar's data adapter first, each on the database the last call returned,
 * as autk-grammar's engine does: not unless a test sets it. The grammar's own
 * adapter loads nothing: it goes on with the database it is handed, else one
 * of its own. A node hands it the node's own database (adapters/node/autkDbClose
 * `runDatabase`), which the suite's autk-db makes, so a suite that sets it
 * stands autk-db's `AutkDb` in. A run that loads nothing goes on a database
 * of its own.
 */
export const grammarLoads: { on: boolean } = { on: false };

/** A database a run makes when it is handed none, as autk-grammar's data adapter makes one: an AutkDb, which ends with its `destroy()`. */
const madeDatabase = (): any => ({ destroy: jest.fn(async () => undefined) });

/** autk-grammar's `enterWorkspace`, as its data entry has it: autk-db's default workspace is `autk`. */
export async function enterWorkspace(db: any, workspace?: string): Promise<void> {
  const name = workspace ?? 'autk';
  if (db.getCurrentWorkspace() !== name) await db.setWorkspace(name);
}

/** The workspace a source of a run's document loads into. */
const workspaceOf = (source: any): string =>
  typeof source?.workspace === 'string' && source.workspace ? source.workspace : 'autk';

/**
 * What a run fails with once it has its database, as one that fails after its
 * sources loaded, so the engine never keeps the database: for a test of a
 * failed draw; none unless a test sets it.
 */
export const failedDraws: { error: Error | null } = { error: null };

/**
 * Whether a run hands each pass of its spec's `compute` to the grammar's
 * compute adapter, in order, before it draws, each pass on the context the
 * last one returned, as autk-grammar's engine does: not unless a test sets
 * it. The stand-in adapter runs none of them, unless a test gives the grammar
 * an adapter of its own (`adapter`, made as each grammar is, such as
 * autk-grammar's `createComputeAdapter`, handed the cache of the grammar's
 * data adapter, `sources`, as autk-grammar 5.2.0 makes its own); a node that
 * wraps it (`wrapComputeAdapter`) runs its own around it. A run whose
 * database exports its tables (`drawnExports`) has that database before its
 * passes run, and puts each
 * GeoJSON source of its spec in `sources` through the grammar's own data
 * adapter (`createDataAdapter`, the build the app bundles), as its run loads
 * one, so a pass reads a `fromFeature` table as the source gave it. An
 * adapter made with the grammar's compute caches (`cache` and `types`, as
 * autk-grammar 5.7.0 wires its own) keeps each pass's result there, and the
 * run's `data` then lists each table a pass wrote, under its key, as the
 * pass's collection itself, as autk-grammar 5.7.0's `data` does.
 */
export const grammarComputes: {
  on: boolean;
  adapter: null | ((sources: Map<string, any>, cache: Map<string, any>, types: Map<string, any>) => any);
} = {
  on: false, adapter: null,
};

/** Whether the page is a dashboard (the flow's `dashboardOn`): not unless a test sets it. */
export const flowDashboard: { on: boolean } = { on: false };

/**
 * A table of a run's `data` whose reads a test holds, for the first run made
 * once a test sets it: the first read of the run's `data` once the run has
 * ended gets every table as the run left it, and each later read gets the
 * held table only once *until* settles. None unless a test sets it.
 */
export const heldReads: { table: string | null; until: Promise<void> | null } = { table: null, until: null };

/**
 * Whether a run that draws a map waits for the page's WebGPU device once its
 * sources and passes are done, as autk-grammar's run asks for it when it
 * makes its maps (autk-map's `Renderer.initWebGPU`, through the suite's own
 * autk-map): not unless a test sets it.
 */
export const mapDevices: { on: boolean } = { on: false };

/**
 * Put each GeoJSON source of *spec* in *sources*, the cache of the grammar's
 * data adapter, through the grammar's own `createDataAdapter`, on *context*,
 * a database that exports its tables (`drawnExports`); nothing when the
 * grammar module offers no data adapter.
 */
async function handedToTheDataAdapter(sources: Map<string, any>, spec: any, context: any): Promise<void> {
  const { createDataAdapter } = jest.requireMock('@urban-toolkit/autk-grammar') as { createDataAdapter?: any };
  if (typeof createDataAdapter !== 'function') return;
  const adapter = createDataAdapter(undefined, sources);
  for (const source of Array.isArray(spec?.data) ? spec.data : []) {
    if (source?.type === 'geojson' && Array.isArray(source.geojsonObject?.features)) await adapter.resolveSource(context, source);
  }
  await context.setWorkspace('autk');
}

export const AutkGrammar = jest.fn().mockImplementation((targets: Record<string, unknown>, options?: any) => {
  const handlers: Record<string, (event: any) => void> = {};
  const highlights: Array<[string, number[]]> = [];
  const highlightMaps: Array<string | number | undefined> = [];
  const plotSelections: Array<[string, number[]]> = [];
  const calls: GrammarRun['calls'] = [];
  // The cache of the grammar's data adapter, which its compute adapter reads,
  // and the caches its compute adapter keeps each pass's result and type in.
  const grammarSources = new Map<string, any>();
  const computeCache = new Map<string, any>();
  const computeTypes = new Map<string, any>();
  // The grammar's own adapters: its data adapter goes on with the database it
  // is handed, else one of its own, and its compute adapter runs no pass.
  const ownData = {
    resolveSource: jest.fn(async (context: unknown) => context ?? madeDatabase()),
    resolveWorkspaces: jest.fn(async (context: unknown) => context ?? madeDatabase()),
  };
  const ownCompute = grammarComputes.adapter
    ? grammarComputes.adapter(grammarSources, computeCache, computeTypes)
    : { resolveCompute: jest.fn(async (context: unknown) => context) };
  const grammar: any = {
    data: {},
    interactions: {
      on: (event: string, handler: (event: any) => void) => {
        handlers[event] = handler;
        return () => { delete handlers[event]; };
      },
    },
    highlightOnMap: jest.fn((table: string, positions: number[], mapId?: string | number) => {
      highlights.push([table, [...positions]]);
      highlightMaps.push(mapId);
      calls.push(['map', table, [...positions], mapId]);
    }),
    clearHighlightOnMap: jest.fn((table: string, mapId?: string | number) => {
      highlights.push([table, []]);
      highlightMaps.push(mapId);
      calls.push(['map', table, [], mapId]);
    }),
    setPlotSelection: jest.fn((plot: string, positions: number[]) => {
      plotSelections.push([plot, [...positions]]);
      calls.push(['plot', plot, [...positions]]);
    }),
    clearHighlightOnPlot: jest.fn((plot: string) => {
      plotSelections.push([plot, []]);
      calls.push(['plot', plot, []]);
    }),
    // Where autk-grammar keeps the adapters its run hands each source and each
    // pass to: its own, inside a host's own around them, each wrap function
    // called once, here, as autk-grammar 5.7.0 makes them (`AutkGrammarOptions`).
    dataAdapter: options?.wrapDataAdapter ? options.wrapDataAdapter(ownData) : ownData,
    computeAdapter: options?.wrapComputeAdapter ? options.wrapComputeAdapter(ownCompute) : ownCompute,
  };
  // autk-grammar 5's destroy() lets go of its engine, and with it the database.
  const destroy = jest.fn(() => { grammar.grammarEngine = undefined; });
  grammar.destroy = destroy;
  grammar.run = jest.fn(async (spec: any) => {
    // The database the run goes on, as autk-grammar's engine threads it
    // through the data adapter (grammarLoads), else one the run made. The
    // engine keeps it (`grammarEngine.context`) only once the run has ended.
    let context: any;
    if (grammarLoads.on) {
      if (Array.isArray(spec?.workspaces) && spec.workspaces.length > 0) {
        context = await grammar.dataAdapter.resolveWorkspaces(context, spec.workspaces);
      }
      for (const source of Array.isArray(spec?.data) ? spec.data : []) {
        context = await grammar.dataAdapter.resolveSource(context, source);
      }
    } else {
      context = madeDatabase();
    }
    const dbDestroy: jest.Mock = context?.destroy ?? jest.fn(async () => undefined);
    if (failedDraws.error) {
      grammarRuns.push({
        targets, spec, pick: () => {}, brush: () => {}, pickOn: () => {}, brushOn: () => {},
        highlights, highlightMaps, plotSelections, calls, maps: [], dbDestroy, destroy,
      });
      throw failedDraws.error;
    }
    const exportOf = drawnExports.of;
    const keyOf = (workspace: string, name: string) => (workspace === 'autk' ? name : `${workspace}/${name}`);
    // The run's sources, what its database exports of each, and what each of
    // its passes wrote, as autk-grammar's compute cache keeps it, by key (the
    // name in the default workspace, `<workspace>/<name>` in another).
    const sources: any[] = (Array.isArray(spec?.data) ? spec.data : [])
      .filter((source: any) => Array.isArray(source?.geojsonObject?.features));
    const exported = (source: any) =>
      Promise.resolve({ type: 'FeatureCollection', features: exportOf!(source.outputTableName, source.geojsonObject.features) });
    const written = new Map<string, Promise<any>>();
    // A table of the run's data that a read lists under its key, as
    // autk-grammar's `data` does: a value, or read anew each time.
    const listed = (key: string, read: { value: Promise<any> } | { get: () => Promise<any> }) =>
      Object.defineProperty(grammar.data, key, { ...read, enumerable: true, configurable: true });
    if (exportOf) {
      // The run's database, left in the default workspace, as autk-grammar leaves it.
      const database = context;
      database.workspace = 'autk';
      database.getCurrentWorkspace = () => database.workspace;
      database.setWorkspace = async (name: string) => { database.workspace = name; };
      // autk-db's CRS, and a load whose table the export above stands for.
      database.getWorkspaceConfiguration = () => ({ crs: 'EPSG:3395', precisionGrid: 0.01 });
      database.loadGeojson = async () => undefined;
      // The tables of the workspace it is in, each of its source's type.
      database.getTablesMetadata = () => sources.filter((s) => workspaceOf(s) === database.workspace)
        .map((s) => ({ name: s.outputTableName, type: s.layerType ?? 'polygons' }));
      // A read once the database has ended fails, as one of a destroyed AutkDb does.
      database.getLayer = async (name: string) => {
        if ((dbDestroy as any)?.mock?.calls?.length > 0) throw new Error('the database was destroyed');
        const source = sources.find((s) => s.outputTableName === name && workspaceOf(s) === database.workspace);
        if (!source) throw new Error(`Table ${name} not found.`);
        return exported(source);
      };
      // A table a pass writes, under its outputTableName or in place, is what
      // the pass computed over the table it read: every feature of that
      // table's export.
      for (const pass of Array.isArray(spec?.compute) ? spec.compute : []) {
        const workspace = workspaceOf(pass);
        const source = sources.find((s) => s.outputTableName === pass?.dataRef && workspaceOf(s) === workspace);
        const read = written.get(keyOf(workspace, pass?.dataRef)) ?? (source ? exported(source) : undefined);
        if (read) written.set(keyOf(workspace, pass.outputTableName ?? pass.dataRef), read);
      }
      // `data` as autk-grammar 5.7.4 makes it as its run ends: each table of
      // the database's default workspace, read from the database each time it
      // is read, unless a pass wrote it, and each table a pass wrote, as the
      // pass left it.
      grammar.data = {};
      for (const source of sources.filter((s) => workspaceOf(s) === 'autk')) {
        const name = source.outputTableName;
        listed(name, { get: () => written.get(name) ?? database.getLayer(name) });
      }
      for (const [key, read] of written) if (!(key in grammar.data)) listed(key, { value: read });
    }
    if (grammarComputes.on) {
      if (exportOf) await handedToTheDataAdapter(grammarSources, spec, context);
      for (const pass of Array.isArray(spec?.compute) ? spec.compute : []) {
        context = await grammar.computeAdapter.resolveCompute(context, pass);
      }
      // Each table a pass wrote, as autk-grammar 5.7.0's `data` lists it: the
      // pass's collection itself, under its key, in place of the export.
      for (const [key, collection] of computeCache) {
        written.set(key, Promise.resolve(collection));
        listed(key, { value: Promise.resolve(collection) });
      }
      if (context && typeof context.setWorkspace === 'function') await context.setWorkspace('autk');
    }
    // A run that draws a map waits for the page's device as it makes its maps (`mapDevices`).
    if (mapDevices.on && spec?.map != null) {
      const { MapStyle, Renderer } = jest.requireMock('@urban-toolkit/autk-map') as { MapStyle: any; Renderer: any };
      await new Renderer(document.createElement('canvas'), new MapStyle()).initWebGPU();
    }
    // A table a test holds (`heldReads`): the first read of `data` from now
    // on gets the run's tables, each later read waits for the test.
    if (heldReads.table !== null && heldReads.until !== null) {
      const held = { table: heldReads.table, until: heldReads.until };
      heldReads.table = null;
      heldReads.until = null;
      const left = grammar.data;
      const later: any = {};
      for (const key of Object.keys(left)) {
        Object.defineProperty(later, key, {
          enumerable: true,
          configurable: true,
          get: () => (key === held.table ? held.until.then(() => left[key]) : left[key]),
        });
      }
      let reads = 0;
      Object.defineProperty(grammar, 'data', {
        enumerable: true,
        configurable: true,
        get: () => (reads++ === 0 ? left : later),
      });
    }
    // The run has ended: the engine keeps the database it went on.
    grammar.grammarEngine = { context };
    const mapsOfSpec: any[] = spec?.map === undefined || spec?.map === null ? [] : Array.isArray(spec.map) ? spec.map : [spec.map];
    const makeEach = drawnMaps.makeEach;
    const maps = makeEach
      ? mapsOfSpec.map((_entry, index) => makeEach(index))
      : drawnMaps.make && spec?.map ? [drawnMaps.make()] : [];
    if (maps.length > 0) grammar.maps = maps;
    // Each layer the run's maps drew, with the collection the run handed
    // autk-map for it, as autk-grammar 5.7.0 keeps them (`mapLayers`): what a
    // pass wrote of its table, else what the run's database exported of it
    // (`drawnExports`), in the workspace of the map, each feature with a
    // geometry. A layer of a table the run's database exports nothing of is
    // not listed.
    const drawnLayers: Array<{ mapIndex: number; mapId: string | number; layerId: string; dataRef: string; collection: any }> = [];
    for (const [mapIndex, entry] of mapsOfSpec.entries()) {
      const workspace = workspaceOf(entry);
      for (const ref of Array.isArray(entry?.layerRefs) ? entry.layerRefs : []) {
        const source = sources.find((s) => s.outputTableName === ref?.dataRef && workspaceOf(s) === workspace);
        const read = written.get(keyOf(workspace, ref?.dataRef)) ?? (exportOf && source ? exported(source) : undefined);
        if (!read) continue;
        const table = await read;
        drawnLayers.push({
          mapIndex,
          mapId: entry?.id ?? mapIndex,
          layerId: typeof ref.title === 'string' && ref.title !== '' ? ref.title : ref.dataRef,
          dataRef: ref.dataRef,
          collection: { ...table, features: (table?.features ?? []).filter((f: any) => f?.geometry != null) },
        });
      }
    }
    grammar.mapLayers = (dataRef: string, mapId?: string | number) => drawnLayers
      .filter((layer) => layer.dataRef === dataRef
        && (mapId === undefined || (typeof mapId === 'number' ? layer.mapIndex === mapId : layer.mapId === mapId)))
      .map(({ mapIndex, layerId, collection }) => ({ map: maps[mapIndex], layerId, collection }));
    grammarRuns.push({
      targets,
      spec,
      pick: (selection) => handlers['map:picking']?.({ selection }),
      brush: (selection) => handlers['plot:selection']?.({ selection }),
      pickOn: (mapId, layerId, selection) => handlers['map:picking']?.({ mapId, layerId, selection }),
      brushOn: (plotId, selection) => handlers['plot:selection']?.({ plotId, event: 'brush', selection }),
      highlights,
      highlightMaps,
      plotSelections,
      calls,
      maps,
      dbDestroy,
      destroy,
    });
    if (heldDraws.until) await heldDraws.until;
    const asks = drawAsks.of;
    drawAsks.of = null;
    if (asks) await asks(context);
  });
  return grammar;
});

export const markNodeErrored = jest.fn();
export const showToast = jest.fn();

/** One upstream row, so a layer or a plot naming `input_0` resolves. */
export const ONE_ROW = {
  type: 'FeatureCollection',
  features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { pop: 1 } }],
};

/**
 * That row in a coordinate system autk-core does not know, so a map of it is
 * drawn on a database (adapters/node/autkDrawnDirectly): for a suite of what a
 * node does with one.
 */
export const ONE_ROW_FOR_A_DATABASE = { ...ONE_ROW, crs: { type: 'name', properties: { name: 'urn:ogc:def:crs:EPSG::26971' } } };

/** The FeatureCollection the node's input reads. */
export const nodeInput: { current: any } = { current: ONE_ROW };

/** What an artifact of the input reads, by its path; any other path reads `nodeInput`. */
export const inputsByPath: { current: Record<string, any> } = { current: {} };

/** The dataflow's scenarios, as the flow holds them: none unless a test sets some. */
export const flowScenarios: { current: any[] } = { current: [] };

/** The dataflow's nodes and edges, as the flow holds them: none unless a test sets some. */
export const flowNodes: { current: any[] } = { current: [] };
export const flowEdges: { current: any[] } = { current: [] };

export const flowProviderModule = {
  useFlowContext: () => ({
    nodes: flowNodes.current, edges: flowEdges.current, nodeExecStatus: {}, markNodeErrored,
    workflowNameRef: { current: 'wf' }, scenarios: flowScenarios.current, dashboardOn: flowDashboard.on,
  }),
};
export const toastProviderModule = {
  useToastContext: () => ({ showToast }),
  useOptionalToastContext: () => ({ showToast }),
};
/** How many links to map tiles the server signed. */
let linksSigned = 0;

/**
 * A link to the map tiles of the output *fileName*, an image near Chicago, as
 * the server answers one (services/api `mintMapTiles`). Its token says what it
 * opens, then when it was signed and the signature, so no two are the same.
 */
export const mapTilesLink = (fileName: string) => {
  linksSigned += 1;
  return {
    state: 'ready',
    urlTemplate: `/api/projects/flow/map-tiles/{z}/{x}/{y}?t=${fileName}.${linksSigned}.signed`,
    bounds: [-87.7, 41.8, -87.6, 41.9],
    minZoom: 0,
    maxZoom: 15,
    tileSize: 256,
    attribution: null,
    expiresIn: 28_800,
  };
};

/**
 * The server's answer for an image of the same place that a tile service holds:
 * the service's own address, which names no end.
 */
export const tileServiceLink = () => ({
  state: 'ready',
  urlTemplate: 'https://photos.example.test/export?bbox={bbox-epsg-3857}&size=256,256&format=image%2Fpng',
  fromService: true,
  bounds: [-87.7, 41.8, -87.6, 41.9],
  minZoom: 14,
  maxZoom: 21,
  tileSize: 256,
  attribution: 'A county, 2025',
});

export const apiModule = {
  fetchData: jest.fn(async (path?: string) => (
    (path !== undefined && inputsByPath.current[path]) || { dataType: 'geodataframe', data: nodeInput.current }
  )),
  fetchPreviewData: jest.fn(),
  fetchRaster: jest.fn(),
  mintMapTiles: jest.fn(),
  mapTilesRoute: () => '/api/projects/flow/map-tiles',
};
export const autkGrammarModule = { AutkGrammar, arrangeViews, enterWorkspace };

/** Forget the runs and calls of the last test, read ONE_ROW again, answer each
 * ask for map tiles with a link, and hold no scenario, node or edge. */
export function resetAutkNodeMocks(): void {
  apiModule.mintMapTiles.mockReset();
  apiModule.mintMapTiles.mockImplementation(async (fileName: string) => mapTilesLink(fileName));
  grammarRuns.length = 0;
  drawnMaps.make = null;
  drawnMaps.makeEach = null;
  heldDraws.until = null;
  drawAsks.of = null;
  drawnExports.of = null;
  failedDraws.error = null;
  grammarLoads.on = false;
  grammarComputes.on = false;
  grammarComputes.adapter = null;
  flowDashboard.on = false;
  heldReads.table = null;
  heldReads.until = null;
  mapDevices.on = false;
  AutkGrammar.mockClear();
  markNodeErrored.mockClear();
  showToast.mockClear();
  nodeInput.current = ONE_ROW;
  inputsByPath.current = {};
  flowScenarios.current = [];
  flowNodes.current = [];
  flowEdges.current = [];
}
