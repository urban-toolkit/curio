/**
 * What a run that sees a city from places gives autk-db
 * (adapters/node/autkPlaces): the system its workspaces are kept in, a line
 * around all its tables, loaded first so that autk-db cuts none to another,
 * and a count of each table once it is loaded; and, before the run, a load of
 * its own data section that cuts no table of a file.
 *
 * A document sees from places with an `impact` or a `shade` pass, a render pass
 * with a `direction` or a count by class, a map whose camera stands at a row of
 * a table (`standAt`) or one that draws windows. Any other document gets none
 * of the four, but for the system of a map that draws a raster in a zone of
 * UTM: that zone, where the raster's cells lie as they were measured.
 */
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });

import { AREA_TABLE, areaLines, countedLoads, loadedAlone, workspacesForPlaces } from '../../../adapters/node/autkPlaces';
import { coordinateSystemsApi, type CoordinateSystem } from '../../../api/coordinateSystemsApi';
import recorded from '../../../utils/editFeatures/layerCoordinates.cases.json';
import { autkCoreBuild } from '../../_support/autkComputeStandIns';

type Table = { type: string; outputTableName: string; geojsonObject: any; coordinateFormat: string; workspace?: string };

const point = (at: number[], properties: object = {}) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: at }, properties });
const square = (x: number, y: number, side: number, properties: object = {}) => ({
  type: 'Feature',
  geometry: { type: 'Polygon', coordinates: [[[x, y], [x + side, y], [x + side, y + side], [x, y + side], [x, y]]] },
  properties,
});
const table = (outputTableName: string, coordinateFormat: string, features: object[], more: object = {}): Table =>
  ({ type: 'geojson', outputTableName, coordinateFormat, geojsonObject: { type: 'FeatureCollection', features }, ...more });

/** Lower Manhattan, in zone 18 of UTM, in World Mercator and in degrees. */
const UTM = 'EPSG:32618';
const [X, Y] = [583330, 4507340];
const DEGREES = [-74.0135, 40.7127];

const city = table('city', UTM, [square(X, Y, 20)]);
const cityAfter = table('city_with_tower', UTM, [square(X, Y, 20), square(X + 60, Y, 20)]);
const eyes = table('eyes', UTM, [point([X + 40, Y - 50, 1.6], { view_id: 'v1' })]);

const LOOK = { bearing: 'bearing' };
const layer = { id: 'city', dataRef: 'city', type: 'buildings' };
/** Each kind of pass and map that sees from places, over the tables above. */
const impact = {
  type: 'impact', outputTableName: 'change', layers: [{ ...layer, afterRef: 'city_with_tower' }],
  viewpoints: { dataRef: 'eyes' }, aggregation: { type: 'classes' },
};
const direction = {
  type: 'render', outputTableName: 'views', layers: [layer], viewpoints: { dataRef: 'eyes', direction: LOOK }, aggregation: { type: 'classes' },
};
const byClass = {
  type: 'render', outputTableName: 'views', layers: [{ ...layer, classProperty: 'class' }], viewpoints: { dataRef: 'eyes' },
  aggregation: { type: 'classes', by: 'class' },
};
const shade = {
  type: 'shade', outputTableName: 'shade', layers: [layer], sun: { dataRef: 'sun' }, receivers: { dataRef: 'yards', strategy: { type: 'inside', spacing: 2 } },
};
const standing = { camera: { standAt: { dataRef: 'eyes', direction: LOOK } }, layerRefs: [{ dataRef: 'city' }] };
const windows = { layerRefs: [{ dataRef: 'city' }, { dataRef: 'eyes', layerType: 'windows' }] };
/** Documents of the keys a node ran before: a render pass with neither, and a map with a camera. */
const OLDER = {
  compute: [{ type: 'render', outputTableName: 'views', layers: [layer], viewpoints: { dataRef: 'eyes' }, aggregation: { type: 'classes' } }],
  map: { camera: { pitch: 40 }, layerRefs: [{ dataRef: 'city' }, { dataRef: 'eyes', layerType: 'points' }] },
};

/** The box of a line around tables: west, south, east and north. */
function boxOf(line: any): number[] {
  const ring: number[][] = line.geojsonObject.features[0].geometry.coordinates;
  return [0, 1].flatMap((axis) => [Math.min(...ring.map((at) => at[axis]))])
    .concat([0, 1].map((axis) => Math.max(...ring.map((at) => at[axis]))));
}

describe('the system a workspace is kept in', () => {
  test('is that of the table a map stands at or a pass looks from, when it is one in metres', () => {
    for (const spec of [{ map: standing }, { compute: [impact] }, { compute: [direction] }, { compute: [byClass] }]) {
      expect(workspacesForPlaces(spec, [city, cityAfter, eyes])).toEqual([{ coordinateFormat: UTM, precisionGrid: 0.01 }]);
    }
  });

  test("is left to autk-db for a document that sees nothing from places, a map of windows, and a table in autk-db's own", () => {
    expect(workspacesForPlaces(OLDER, [city, eyes])).toBeUndefined();
    expect(workspacesForPlaces({ map: windows }, [city, eyes])).toBeUndefined();
    const mercator = table('eyes', 'EPSG:3395', [point([-8239000, 4940000, 2])]);
    expect(workspacesForPlaces({ map: standing }, [city, mercator])).toBeUndefined();
  });

  test('is what the document writes for a workspace, and is found for each one it does not name', () => {
    const other = { name: 'other', coordinateFormat: 'EPSG:3857', precisionGrid: 1 };
    const own = { coordinateFormat: 'EPSG:32617', precisionGrid: 0.1 };
    const found = { coordinateFormat: UTM, precisionGrid: 0.01 };
    const inOther = (source: Table) => ({ ...source, workspace: 'other' });
    for (const spec of [{ map: standing }, { compute: [impact] }]) {
      // An entry of another workspace says nothing of the default one, which `autk` names too.
      expect(workspacesForPlaces({ ...spec, workspaces: [other] }, [city, eyes])).toEqual([other, found]);
      expect(workspacesForPlaces({ ...spec, workspaces: [other, own] }, [city, eyes])).toEqual([other, own]);
      expect(workspacesForPlaces({ ...spec, workspaces: [{ name: 'autk', ...own }] }, [city, eyes])).toEqual([{ name: 'autk', ...own }]);
    }
    // Nor does one of the default workspace of another.
    expect(workspacesForPlaces({ workspaces: [own], compute: [{ ...impact, workspace: 'other' }] }, [inOther(city), inOther(eyes)]))
      .toEqual([own, { name: 'other', ...found }]);
    // A document that sees nothing from places keeps its entries alone.
    expect(workspacesForPlaces({ ...OLDER, workspaces: [other] }, [city, eyes])).toEqual([other]);
  });

  test('is the zone of UTM a table in degrees lies in, that of the row picked', () => {
    const places = (format: string, ...rows: Array<[string, number[]]>) => table('eyes', format, rows.map(([view_id, at]) => point(at, { view_id })));
    const zoneOf = (source: Table, stand: object = {}) =>
      workspacesForPlaces({ map: { ...standing, camera: { standAt: { ...standing.camera.standAt, ...stand } } } }, [city, source])?.[0].coordinateFormat;
    expect(zoneOf(places('EPSG:4326', ['v1', DEGREES]))).toBe(UTM);
    expect(zoneOf(places('EPSG:4269', ['v1', DEGREES]))).toBe(UTM);
    expect(zoneOf(places('EPSG:4326', ['v1', [-43.1, -22.9]]))).toBe('EPSG:32723');
    // Boston is one zone east of Manhattan.
    const both = places('EPSG:4326', ['new york', DEGREES], ['boston', [-71.06, 42.36]]);
    expect(zoneOf(both)).toBe(UTM);
    expect(zoneOf(both, { key: 'view_id', picked: ['boston'] })).toBe('EPSG:32619');
  });

  test("is the zone of a pass's middle place, which a stray row at 0, 0 is not, wherever it stands in the table", () => {
    const zoneOf = (...places: number[][]) =>
      workspacesForPlaces({ compute: [impact] }, [city, table('eyes', 'EPSG:4326', places.map((at) => point(at)))])?.[0].coordinateFormat;
    const SYDNEY = [151.21, -33.87];
    for (const [here, zone] of [[DEGREES, UTM], [SYDNEY, 'EPSG:32756']] as const) {
      expect(zoneOf([0, 0], [...here])).toBe(zone);
      expect(zoneOf([0, 0], [...here], [here[0] + 0.01, here[1]])).toBe(zone);
      expect(zoneOf([...here], [here[0] + 0.01, here[1]], [0, 0])).toBe(zone);
    }
  });

  test('is found through the pass of the document that makes the table, and kept for each workspace by its name', () => {
    const made = { type: 'windows', dataRef: 'city', floors: 2, outputTableName: 'facades' };
    const map = { camera: { standAt: { dataRef: 'facades', direction: { vector: 'normal' } } }, layerRefs: [{ dataRef: 'city' }] };
    expect(workspacesForPlaces({ compute: [made], map }, [city])).toEqual([{ coordinateFormat: UTM, precisionGrid: 0.01 }]);
    expect(workspacesForPlaces({ map: { ...standing, workspace: 'east' } }, [table('eyes', UTM, eyes.geojsonObject.features, { workspace: 'east' })]))
      .toEqual([{ name: 'east', coordinateFormat: UTM, precisionGrid: 0.01 }]);
  });

  test("is asked for, in words, when Autark does not know the unit of the table's: a zone of UTM, and never the table's own system", () => {
    const feet = (more: object = {}) => table('eyes', 'EPSG:2263', [point([981000, 199000, 5])], more);
    const asked = (name: string, entry: string) =>
      `${name} is in EPSG:2263, and Autark does not know that system to be in metres, which what is seen from a place needs. `
      + 'Bring the table into the zone of UTM it lies in, with to_crs in the Python node that makes it, or have the node work in that zone: '
      + `"workspaces": [${entry}], where NN is the zone, and 327NN is one south of the equator.`;
    expect(() => workspacesForPlaces({ map: standing }, [city, feet()]))
      .toThrow(asked('eyes', '{"coordinateFormat": "EPSG:326NN", "precisionGrid": 0.01}'));
    // In a workspace of its own, the entry names it: one without the name would say nothing of it.
    expect(() => workspacesForPlaces({ compute: [{ ...impact, workspace: 'east' }] }, [feet({ workspace: 'east' })]))
      .toThrow(asked('east/eyes', '{"name": "east", "coordinateFormat": "EPSG:326NN", "precisionGrid": 0.01}'));
    // What the document names is taken, a zone of UTM among it.
    const workspaces = [{ coordinateFormat: UTM, precisionGrid: 0.01 }];
    expect(workspacesForPlaces({ workspaces, map: standing }, [city, feet()])).toEqual(workspaces);
  });
});

describe('the zone a shade pass measures in', () => {
  const yards = (format: string, at: number[], more: object = {}) => table('yards', format, [point(at)], more);
  const kept = (...workspaces: object[]) => workspaces.map((entry) => ({ ...entry, precisionGrid: 0.01 }));

  test('is the system of its workspace, for places in that zone, in degrees and in either Mercator', () => {
    // The same corner of Lower Manhattan, and one of Sydney, as each system has it.
    const sources = [
      yards(UTM, [X, Y]), yards('EPSG:4326', DEGREES), yards('EPSG:4269', DEGREES),
      yards('EPSG:3395', [-8239150, 4938000]), yards('EPSG:3857', [-8239150, 4970000]),
    ];
    for (const source of sources) expect(workspacesForPlaces({ compute: [shade] }, [city, source])).toEqual(kept({ coordinateFormat: UTM }));
    expect(workspacesForPlaces({ compute: [shade] }, [yards('EPSG:3395', [16832600, -3990000])])).toEqual(kept({ coordinateFormat: 'EPSG:32756' }));
    // autk-db moves any other system into its own, and the pass from there.
    expect(workspacesForPlaces({ compute: [shade] }, [yards('EPSG:2263', [981000, 199000])])).toBeUndefined();
  });

  test('goes before the system of a place a map stands at or another pass looks from, in the same workspace', () => {
    const mercator = table('eyes', 'EPSG:3395', [point([-8239000, 4940000, 2])]);
    const inYards = yards('EPSG:3395', [-8239150, 4938000]);
    expect(workspacesForPlaces({ map: standing, compute: [impact] }, [city, mercator])).toBeUndefined();
    expect(workspacesForPlaces({ map: standing, compute: [impact, shade] }, [city, mercator, inYards])).toEqual(kept({ coordinateFormat: UTM }));
    expect(workspacesForPlaces({ map: standing, compute: [{ ...shade, workspace: 'east' }] }, [city, mercator, { ...inYards, workspace: 'east' }]))
      .toEqual(kept({ name: 'east', coordinateFormat: UTM }));
    // What the document writes is taken as it is.
    const workspaces = [{ coordinateFormat: 'EPSG:3395', precisionGrid: 0.01 }];
    expect(workspacesForPlaces({ workspaces, compute: [shade] }, [city, inYards])).toEqual(workspaces);
  });
});

describe('a map of a raster in a zone of UTM', () => {
  const raster = (crs: string, more: object = {}): any => ({ type: 'curio-raster', outputTableName: 'heat', grid: { crs }, ...more });
  const drawn = { layerRefs: [{ dataRef: 'city' }, { dataRef: 'heat', getFnv: 'band_1' }] };
  const opensIn = (spec: object, ...sources: any[]) => workspacesForPlaces(spec, [city, ...sources])?.map(({ name, coordinateFormat }) => [name, coordinateFormat]);
  const clusters = { type: 'clusters', dataRef: 'city', outputColumnName: 'block' };

  test('opens in that zone, whether it draws the raster or raises its ground to it', () => {
    expect(opensIn({ map: drawn }, raster(UTM))).toEqual([[undefined, UTM]]);
    expect(opensIn({ map: drawn }, raster('epsg:32756'))).toEqual([[undefined, 'EPSG:32756']]);
    expect(opensIn({ map: { terrain: { dataRef: 'heat', band: 'band_1' }, layerRefs: [{ dataRef: 'city' }] } }, raster(UTM))).toEqual([[undefined, UTM]]);
    // The first of its rasters in one says which.
    const two = { layerRefs: [{ dataRef: 'tiles' }, ...drawn.layerRefs] };
    expect(opensIn({ map: two }, raster('EPSG:3857', { outputTableName: 'tiles' }), raster(UTM))).toEqual([[undefined, UTM]]);
  });

  test('is left as it was for a raster in any other system, and for one no map draws', () => {
    for (const crs of ['EPSG:3395', 'EPSG:3857', 'EPSG:4326', 'EPSG:26918', 'EPSG:2263', 'EPSG:32661']) expect(opensIn({ map: drawn }, raster(crs))).toBeUndefined();
    expect(opensIn({ map: { layerRefs: [{ dataRef: 'city' }] } }, raster(UTM))).toBeUndefined();
    expect(opensIn({ map: drawn }, raster(UTM, { workspace: 'east' }))).toBeUndefined();
  });

  test('keeps the system of a workspace the document names, or where another pass computes, whose numbers would change', () => {
    const web = { coordinateFormat: 'EPSG:3857', precisionGrid: 1 };
    expect(workspacesForPlaces({ workspaces: [web], map: drawn }, [city, raster(UTM)])).toEqual([web]);
    expect(opensIn({ map: drawn, compute: [clusters] }, raster(UTM))).toBeUndefined();
    expect(opensIn({ map: drawn, compute: [{ ...clusters, workspace: 'east' }] }, raster(UTM))).toEqual([[undefined, UTM]]);
    // A shade pass measures in meters whatever the system: beside one, the map opens in the zone of its places, else of the raster.
    expect(opensIn({ map: drawn, compute: [shade] }, raster(UTM), table('yards', 'EPSG:2263', [point([981000, 199000])]))).toEqual([[undefined, UTM]]);
  });

  test('says so of each workspace by itself', () => {
    const east = { ...drawn, workspace: 'east' };
    expect(opensIn({ map: [drawn, east] }, raster('EPSG:3395'), raster(UTM, { workspace: 'east' }))).toEqual([['east', UTM]]);
  });
});

describe('the line around the tables of a workspace', () => {
  test('goes first, a closed line that no table reaches, for each way a document sees from places', async () => {
    const far = table('ground', UTM, [square(X - 500, Y - 500, 1000)]);
    for (const spec of [{ map: standing }, { map: windows }, { compute: [impact] }, { compute: [direction] }, { compute: [byClass] }]) {
      const lines = await areaLines(spec, [city, far, eyes]);
      expect(lines).toHaveLength(1);
      expect(lines[0]).toMatchObject({ type: 'geojson', outputTableName: AREA_TABLE, layerType: 'polylines', coordinateFormat: UTM });
      const ring = lines[0].geojsonObject.features[0].geometry.coordinates;
      expect(lines[0].geojsonObject.features).toHaveLength(1);
      expect(ring[ring.length - 1]).toEqual(ring[0]);
      expect(boxOf(lines[0])).toEqual([X - 510, Y - 510, X + 510, Y + 510]);
    }
  });

  test('goes around the tables of a map that draws marks, which the city it draws under them could cut', async () => {
    const marks = { layerRefs: [{ dataRef: 'city' }, { dataRef: 'eyes', mark: { width: 6 } }] };
    const lines = await areaLines({ map: marks }, [city, eyes]);
    expect(lines.map(boxOf)).toEqual([[X - 10, Y - 60, X + 50, Y + 30]]);
    expect(await areaLines({ map: marks }, [eyes])).toEqual([]);
  });

  test('is none for a document that sees nothing from places, or a workspace of one table, and is of its own workspace', async () => {
    expect(await areaLines(OLDER, [city, eyes])).toEqual([]);
    expect(await areaLines({ map: standing }, [eyes])).toEqual([]);
    const east = (source: Table) => ({ ...source, workspace: 'east' });
    const lines = await areaLines({ map: [{ ...standing, workspace: 'east' }, OLDER.map] }, [city, east(city), east(eyes), eyes]);
    expect(lines.map(({ workspace }) => workspace)).toEqual(['east']);
  });

  test('goes around what a shade pass measures and its city, and not around its sun, which can have no place', async () => {
    const yards = table('yards', UTM, [square(X, Y + 40, 40)]);
    const sun = table('sun', 'EPSG:4326', [{ type: 'Feature', geometry: null, properties: { azimuth: 180 } }]);
    const [line, ...others] = await areaLines({ compute: [shade] }, [yards, city, sun]);
    expect(others).toEqual([]);
    expect(boxOf(line)).toEqual([X - 10, Y - 10, X + 50, Y + 90]);
  });

  test('holds the tables of several systems, in that of the first', async () => {
    const inDegrees = table('eyes', 'EPSG:4326', [point([...DEGREES, 2])]);
    const [line] = await areaLines({ map: standing }, [city, inDegrees]);
    expect(line.coordinateFormat).toBe(UTM);
    // The eye stands 4 m west and 7 m south of the city's corner, and the line goes 10 m further.
    expect(boxOf(line).map(Math.round)).toEqual([X - 14, Y - 17, X + 30, Y + 30]);
  });

  test('holds a table in a system only the server knows, such as one in feet, beside others', async () => {
    const FEET = '+proj=tmerc +lat_0=36.6666666666667 +lon_0=-88.3333333333333 +k=0.999975 +x_0=300000 +y_0=0 +ellps=GRS80 +units=us-ft +no_defs';
    // The page and autk-core have one list of systems, where the answer goes. jest's build of autk-core has its own, and is told here.
    const read = jest.spyOn(coordinateSystemsApi, 'read').mockImplementation(async (code) => {
      autkCoreBuild().registerCrs(code, FEET);
      return recorded['EPSG:3435'] as unknown as CoordinateSystem;
    });
    const inFeet = table('eyes', 'EPSG:3435', [point(autkCoreBuild().createCoordinateTransform(UTM, FEET)([X + 40, Y - 50]))]);
    const [line] = await areaLines({ map: standing }, [city, inFeet]);
    expect(read.mock.calls).toEqual([['EPSG:3435']]);
    read.mockRestore();
    expect(line.coordinateFormat).toBe(UTM);
    expect(boxOf(line).map(Math.round)).toEqual([X - 10, Y - 60, X + 50, Y + 30]);
  });

  test('is refused, in words, for tables the page cannot lay over one another', async () => {
    const feet = table('city', 'EPSG:2263', [square(981000, 199000, 60)]);
    await expect(areaLines({ map: standing }, [feet, eyes])).rejects.toThrow(
      'city is in EPSG:2263, which the page cannot lay over the other tables this node loads: city in EPSG:2263, eyes in EPSG:32618. '
      + 'Bring them into one system, in metres, with to_crs in the Python node that makes a table.',
    );
    // Two in the one system need no other.
    expect(await areaLines({ map: standing }, [feet, { ...eyes, coordinateFormat: 'EPSG:2263' }])).toHaveLength(1);
  });
});

describe("the load of a document's own data section", () => {
  const file = (outputTableName: string, more: object = {}): any =>
    ({ type: 'geojson', geojsonFileUrl: `data/${outputTableName}.geojson`, outputTableName, ...more });
  const osm: any = { type: 'osm', pbfFileUrl: 'data/area.osm.pbf', outputTableName: 'map', autoLoadLayers: { layers: ['surface', 'buildings'] } };
  const workspacesOf = (sources: any[]) => sources.map(({ workspace }) => workspace);

  test('gives each table of a file a workspace of its own, in the system of the file, and takes it back', () => {
    const sources = [
      osm, file('city'), file('city_with_tower', { coordinateFormat: 'epsg:32618' }), file('lots', { coordinateFormat: 'EPSG:2263' }),
      { type: 'csv', csvFileUrl: 'data/eyes.csv', outputTableName: 'eyes', geometryColumns: { wktColumnName: 'at', coordinateFormat: UTM } },
      { type: 'csv', csvFileUrl: 'data/notes.csv', outputTableName: 'notes' },
    ];
    for (const spec of [{ map: standing }, { map: windows }, { compute: [impact] }, { compute: [direction] }, { compute: [byClass] }]) {
      const load = loadedAlone(spec, sources, undefined);
      expect(workspacesOf(load.sources)).toEqual([undefined, '__curio_alone_1', '__curio_alone_2', '__curio_alone_3', '__curio_alone_4', undefined]);
      expect(load.workspaces).toEqual([
        { name: '__curio_alone_1', coordinateFormat: 'EPSG:4326', precisionGrid: 1e-7 },
        { name: '__curio_alone_2', coordinateFormat: UTM, precisionGrid: 0.01 },
        { name: '__curio_alone_3', coordinateFormat: 'EPSG:4326', precisionGrid: 1e-7 },
        { name: '__curio_alone_4', coordinateFormat: UTM, precisionGrid: 0.01 },
      ]);
      expect(load.broughtBack([{ name: 'map_surface' }, { name: 'city', workspace: '__curio_alone_1' }])).toEqual([{ name: 'map_surface' }, { name: 'city' }]);
      expect(load.said('missing: __curio_alone_2/city_with_tower (geojson: 404)')).toBe('missing: city_with_tower (geojson: 404)');
    }
  });

  test('keeps each in the workspace and the system the document writes for it', () => {
    const workspaces = [{ coordinateFormat: UTM, precisionGrid: 0.01 }, { name: 'east', coordinateFormat: 'EPSG:32619', precisionGrid: 0.1 }];
    const east = { workspace: 'east' };
    const west = { workspace: 'west' };
    const load = loadedAlone({ compute: [impact, { ...impact, ...east }] }, [file('city'), file('city', east), file('city', west)], workspaces);
    // Nothing is seen from places in the west.
    expect(workspacesOf(load.sources)).toEqual(['__curio_alone_0', '__curio_alone_1', 'west']);
    expect(load.workspaces).toEqual([...workspaces, { ...workspaces[0], name: '__curio_alone_0' }, { ...workspaces[1], name: '__curio_alone_1' }]);
    expect(load.broughtBack([{ name: 'a', workspace: '__curio_alone_0' }, { name: 'b', workspace: '__curio_alone_1' }, { name: 'c', ...west }]))
      .toEqual([{ name: 'a' }, { name: 'b', ...east }, { name: 'c', ...west }]);
    expect(load.said('__curio_alone_1/city is gone')).toBe('east/city is gone');
  });

  test('gives the sun of a shade pass one too, in the workspace it is read in, which nothing else is seen in', () => {
    const spec = { compute: [{ ...shade, sun: { dataRef: 'steps', workspace: 'sky' } }] };
    const load = loadedAlone(spec, [file('yards'), file('city'), file('steps', { workspace: 'sky' }), file('steps', { workspace: 'west' })], undefined);
    expect(workspacesOf(load.sources)).toEqual(['__curio_alone_0', '__curio_alone_1', '__curio_alone_2', 'west']);
    expect(load.broughtBack([{ name: 'steps', workspace: '__curio_alone_2' }])).toEqual([{ name: 'steps', workspace: 'sky' }]);
  });

  test('is as it is written for a document that sees nothing from places', () => {
    const sources = [file('city'), file('eyes')];
    const load = loadedAlone(OLDER, sources, undefined);
    expect(load.sources).toEqual(sources);
    expect(load.workspaces).toBeUndefined();
  });

  test('leaves a table another source of the section reads with that one, and fails, in words, where it may be cut there', () => {
    const spec = { compute: [impact] };
    const join = { type: 'join', dataRef: 'city_with_tower', joinDataRef: 'stops', near: { distance: 100 } };
    const refusal = (table: string, first: string) =>
      `${table}: another source of this node's data section reads it, in a database where ${first} is loaded before it, and Autark cuts it to `
      + 'that table there. What is seen from a place could then lack some of it. Join, change or query it in a node before this one, and bring '
      + 'in what that gives.';

    // The first table is cut to none, and what is joined onto it is not seen.
    const first = loadedAlone(spec, [file('city_with_tower'), file('stops'), join, file('city')], undefined);
    expect(workspacesOf(first.sources)).toEqual([undefined, undefined, undefined, '__curio_alone_3']);
    expect(() => loadedAlone(spec, [file('stops'), file('city_with_tower'), join], undefined)).toThrow(refusal('city_with_tower', 'stops'));
    // A table of the node's input is loaded there too, just before the source that reads it, and is cut and cuts as any.
    expect(() => loadedAlone(spec, [file('stops'), join], undefined)).toThrow(refusal('city_with_tower', 'stops'));
    expect(loadedAlone(spec, [join], undefined).sources).toEqual([join]);
    expect(() => loadedAlone(spec, [join, { ...join, dataRef: 'city' }], undefined)).toThrow(refusal('city', 'city_with_tower'));
    // A SQL query names a table in any case. autk-db cuts none that a query makes.
    const query = { type: 'sql', query: 'SELECT * FROM Extra', outputTableName: 'city_with_tower' };
    expect(() => loadedAlone(spec, [osm, file('extra'), query], undefined)).toThrow(refusal('extra', 'map'));
    expect(loadedAlone(spec, [osm, { ...query, query: 'SELECT * FROM map_buildings' }], undefined).sources[1]).toEqual({ ...query, query: 'SELECT * FROM map_buildings' });
    // A table a heatmap alone bins is none the document sees.
    const heatmap = { type: 'heatmap', joinDataRef: 'stops', near: { distance: 100 }, outputTableName: 'heat', grid: { rows: 2, columns: 2 } };
    expect(workspacesOf(loadedAlone(spec, [osm, file('stops'), heatmap], undefined).sources)).toEqual([undefined, undefined, undefined]);
  });
});

describe('the count of a table once it is loaded', () => {
  /** An adapter whose database keeps *kept* rows of each table, and the queries it was asked. */
  function loading(kept: Record<string, number>) {
    const asked: string[] = [];
    const db = {
      rawQuery: async ({ query }: { query: string }) => {
        asked.push(query);
        return [{ kept: kept[/FROM "([^"]+)"/.exec(query)![1]] }];
      },
    };
    const adapter = { resolveSource: jest.fn(async (_context: unknown, _source: unknown) => db), resolveWorkspaces: jest.fn() };
    return { adapter, asked, db };
  }

  test('fails the run when autk-db kept fewer than its source gave, naming the table and how many it lost', async () => {
    const { adapter, db } = loading({ city: 1, city_with_tower: 1, eyes: 1 });
    const counted = countedLoads(adapter, { compute: [impact] });
    expect(counted.resolveWorkspaces).toBe(adapter.resolveWorkspaces);
    expect(await counted.resolveSource(undefined, city)).toBe(db);
    expect(await counted.resolveSource(db, eyes)).toBe(db);
    await expect(counted.resolveSource(db, cityAfter)).rejects.toThrow(
      "city_with_tower: Autark's database dropped 1 of its 2 rows as it loaded them, so what is seen from a place would lack them. "
      + 'Bring the tables this node reads into one coordinate system, in metres.',
    );
  });

  test('counts the rows with a shape alone, of the tables such a pass reads or such a map draws, and of no other', async () => {
    const rows = [square(X, Y, 20), { type: 'Feature', geometry: null, properties: {} }, { type: 'Feature', geometry: { type: 'GeometryCollection', geometries: [] }, properties: {} }];
    const { adapter, asked } = loading({ city: 1 });
    const spec = { map: [standing, { layerRefs: [{ dataRef: 'elsewhere' }] }] };
    const counted = countedLoads(adapter, spec);
    await counted.resolveSource(undefined, table('city', UTM, rows));
    // The place the map stands at is read as its source gave it, a table only another map draws as autk-db cuts it.
    await counted.resolveSource(undefined, eyes);
    await counted.resolveSource(undefined, table('elsewhere', UTM, [square(X, Y, 20)]));
    await counted.resolveSource(undefined, { type: 'json', outputTableName: 'city', jsonObject: [] });
    expect(asked).toEqual(['SELECT CAST(count(*) AS INTEGER) AS kept FROM "city" WHERE geometry IS NOT NULL AND NOT ST_IsEmpty(geometry)']);
  });

  test('counts the city and the yards of a shade pass, and not its sun, whose rows it reads as they were given', async () => {
    const { adapter, asked } = loading({ city: 1, yards: 1, sun: 0 });
    const counted = countedLoads(adapter, { compute: [shade] });
    for (const source of [table('sun', UTM, [point([X, Y])]), table('yards', UTM, [square(X, Y + 40, 40)]), city]) await counted.resolveSource(undefined, source);
    expect(asked.map((query) => /FROM "([^"]+)"/.exec(query)![1])).toEqual(['yards', 'city']);
  });

  test('is made for no document that sees nothing from places', () => {
    const { adapter } = loading({});
    expect(countedLoads(adapter, OLDER)).toBe(adapter);
  });
});
