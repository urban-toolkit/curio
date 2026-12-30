/**
 * The block of fixtures/shade-by-hand.json, whose shade is worked out by
 * hand, as the tables a `shade` pass reads: `city`, `yards`, `street`, `eyes`
 * and `sun`. Each is in the coordinate system a suite asks for, moved there by
 * autk-core, which the suite stands in with `autkCoreBuild`
 * (_support/autkComputeStandIns).
 */
import * as fs from 'fs';
import * as path from 'path';
import { autkCoreBuild } from './autkComputeStandIns';

// jsdom's window has no structuredClone, which every browser has and the node's run of a shade pass asks for.
(globalThis as any).structuredClone ??= (value: unknown) => JSON.parse(JSON.stringify(value));

const SCENE = JSON.parse(fs.readFileSync(path.join(__dirname, '../fixtures/shade-by-hand.json'), 'utf8'));

/** What the passes of `shadePass` give, by hand. */
export const BY_HAND = SCENE.measured;
/** The zone of UTM the block is laid out in, which its shade is measured in, and its corner there. */
export const ZONE: string = SCENE.crs;
export const CORNER: [number, number] = SCENE.corner;

const TYPES = { city: 'buildings', yards: 'polygons', street: 'polylines', eyes: 'points', sun: 'points' } as const;
export type SceneTable = keyof typeof TYPES;
export type Collection = { type: 'FeatureCollection'; crs?: object; features: any[] };

/** The table *name* of the block in *crs*, a sun's rows with a place each when *sunHasPlaces*, as a file of an Autark node has them. */
export function sceneTable(name: SceneTable, crs = ZONE, sunHasPlaces = false): Collection {
  const move = crs === ZONE ? (at: number[]) => at : autkCoreBuild().createCoordinateTransform(ZONE, crs);
  const at = ([x, y, ...up]: number[]) => [...move([CORNER[0] + x, CORNER[1] + y]).slice(0, 2), ...up];
  const shapeOf = ({ box, line, point }: any) => {
    if (point) return { type: 'Point', coordinates: at(point) };
    if (line) return { type: 'LineString', coordinates: line.map(at) };
    if (!box) return sunHasPlaces ? { type: 'Point', coordinates: at([20, 20]) } : null;
    const [west, south, east, north] = box;
    return { type: 'Polygon', coordinates: [[[west, south], [east, south], [east, north], [west, north], [west, south]].map(at)] };
  };
  return {
    type: 'FeatureCollection',
    crs: { type: 'name', properties: { name: `urn:ogc:def:crs:EPSG::${crs.split(':')[1]}` } },
    features: SCENE[name].map((row: any) => {
      const { box: _box, line: _line, point: _point, ...properties } = row;
      return { type: 'Feature', geometry: shapeOf(row), properties };
    }),
  };
}

/** Every table of the block in *crs*, as a compute step holds them. */
export const sceneLayers = (crs = ZONE) =>
  (Object.keys(TYPES) as SceneTable[]).map((name) => ({ name, type: TYPES[name] as string, geojson: sceneTable(name, crs) }));
export const typeOf = (name: SceneTable): string => TYPES[name];

/** Has *rows*, a table's properties, hold the columns that *wanted*'s rows name, each number to a millionth. */
export function holds(rows: any[], wanted: any[]): void {
  const as = (row: any, like: any) => Object.fromEntries(Object.keys(like).map((column) =>
    [column, typeof row[column] === 'number' ? Math.round(row[column] * 1e6) / 1e6 : row[column]]));
  expect(rows.map((row, i) => as(row, wanted[i] ?? row))).toEqual(wanted.map((row) => as(row, row)));
}

const CASTS = { id: 'city', dataRef: 'city', type: 'buildings', objectIdProperty: 'building_id' };
const ON: Record<string, [table: SceneTable, strategy: object]> = {
  inside: ['yards', { type: 'inside', spacing: 2 }],
  cells: ['yards', { type: 'cells', spacing: 2 }],
  along: ['street', { type: 'along', spacing: 2 }],
  points: ['eyes', { type: 'points', normal: 'way' }],
  surfaces: ['city', { type: 'surfaces', spacing: 5 }],
};

/** A pass that measures the block's shade *on* its yards, its cells, its street, its people or its buildings, into `shade`. */
export function shadePass(on: keyof typeof ON = 'inside', more: object = {}): any {
  const [dataRef, strategy] = ON[on];
  return {
    type: 'shade', outputTableName: 'shade', layers: [CASTS], sun: { dataRef: 'sun' },
    receivers: { dataRef, strategy, ...(on === 'surfaces' ? { objectIdProperty: 'building_id' } : {}) }, ...more,
  };
}
