/**
 * What a run that sees a city from places gives autk-db
 * (adapters/node/autkPlaces): the system its workspaces are kept in, a line
 * around all its tables, loaded first so that autk-db cuts none to another,
 * and a count of each table once it is loaded.
 *
 * A document sees from places with an `impact` pass, a render pass with a
 * `direction` or a count by class, a map whose camera stands at a row of a
 * table (`standAt`) or one that draws windows. Any other document gets none of
 * the three.
 */
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });

import { AREA_TABLE, areaLines, countedLoads, workspacesForPlaces } from '../../../adapters/node/autkPlaces';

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

  test('is what the document says, when it writes any workspace', () => {
    const workspaces = [{ name: 'other', coordinateFormat: 'EPSG:3857', precisionGrid: 1 }];
    expect(workspacesForPlaces({ workspaces, map: standing }, [city, eyes])).toBe(workspaces);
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

  test('is found through the pass of the document that makes the table, and kept for each workspace by its name', () => {
    const made = { type: 'windows', dataRef: 'city', floors: 2, outputTableName: 'facades' };
    const map = { camera: { standAt: { dataRef: 'facades', direction: { vector: 'normal' } } }, layerRefs: [{ dataRef: 'city' }] };
    expect(workspacesForPlaces({ compute: [made], map }, [city])).toEqual([{ coordinateFormat: UTM, precisionGrid: 0.01 }]);
    expect(workspacesForPlaces({ map: { ...standing, workspace: 'east' } }, [table('eyes', UTM, eyes.geojsonObject.features, { workspace: 'east' })]))
      .toEqual([{ name: 'east', coordinateFormat: UTM, precisionGrid: 0.01 }]);
  });

  test('is asked for, in words, when Autark does not know the unit of the table\'s', () => {
    const feet = table('eyes', 'EPSG:2263', [point([981000, 199000, 5])]);
    expect(() => workspacesForPlaces({ map: standing }, [city, feet])).toThrow(
      'eyes is in EPSG:2263, and Autark does not know that system to be in metres, which what is seen from a place needs. '
      + 'Bring the table into a zone of UTM with to_crs in the Python node that makes it, or name the system the node works in: '
      + '"workspaces": [{"coordinateFormat": "EPSG:2263", "precisionGrid": 0.01}].',
    );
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

  test('is none for a document that sees nothing from places, or a workspace of one table, and is of its own workspace', async () => {
    expect(await areaLines(OLDER, [city, eyes])).toEqual([]);
    expect(await areaLines({ map: standing }, [eyes])).toEqual([]);
    const east = (source: Table) => ({ ...source, workspace: 'east' });
    const lines = await areaLines({ map: [{ ...standing, workspace: 'east' }, OLDER.map] }, [city, east(city), east(eyes), eyes]);
    expect(lines.map(({ workspace }) => workspace)).toEqual(['east']);
  });

  test('holds the tables of several systems, in that of the first', async () => {
    const inDegrees = table('eyes', 'EPSG:4326', [point([...DEGREES, 2])]);
    const [line] = await areaLines({ map: standing }, [city, inDegrees]);
    expect(line.coordinateFormat).toBe(UTM);
    const [west, south, east, north] = boxOf(line);
    // The eye stands 25 m west and 15 m south of the city's corner, to the metre.
    expect(west).toBeLessThan(X - 20);
    expect(west).toBeGreaterThan(X - 120);
    expect([south < Y, east > X + 20, north > Y + 20]).toEqual([true, true, true]);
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

  test('is made for no document that sees nothing from places', () => {
    const { adapter } = loading({});
    expect(countedLoads(adapter, OLDER)).toBe(adapter);
  });
});
