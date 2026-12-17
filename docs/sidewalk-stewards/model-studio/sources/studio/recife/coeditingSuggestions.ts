/** Conservative, review-only centerline proposals for committed sidewalk geometry. */
import {
  buildCoeditingRelations, coeditingNames, featureIndex,
  type CoeditingCollection, type CoeditingFeature, type CoeditingLayers,
  type CoeditingOptions, type CoeditingRelation,
} from './coeditingGeometry';

export const SOURCE_POLYGON_ID = 'coedit_source_polygon_id';
export const SOURCE_POLYGON_GEOMETRY = 'coedit_source_polygon_geometry';
export const SUGGESTION_LAYER = 'suggested_network';

export interface CoeditingSuggestion {
  id: string;
  polygonId: string;
  action: 'add' | 'replace';
  targetId?: string;
  feature: CoeditingFeature;
  note?: string;
}

export interface CoeditingSuggestionReview {
  polygonId: string;
  reason: string;
}

export function polygonGeometryFingerprint(feature: CoeditingFeature): string {
  // GeoDataFrame export may round longitude and latitude on an otherwise unchanged edit.
  return JSON.stringify([feature.geometry?.type, feature.geometry?.coordinates], (_key, value) =>
    typeof value === 'number' && Number.isFinite(value) ? Number(value.toFixed(10)) : value,
  );
}

type Point = [number, number];
type Edge = [Point, Point];
const EPS = 1e-6;
const metresPerDegree = 6378137 * Math.PI / 180;
const isPoint = (value: unknown): value is Point =>
  Array.isArray(value) && value.length === 2 && Number.isFinite(value[0]) &&
  Number.isFinite(value[1]) && Math.abs(value[0]) <= 180 && Math.abs(value[1]) < 85.06;
const subtract = (a: Point, b: Point): Point => [a[0] - b[0], a[1] - b[1]];
const dot = (a: Point, b: Point) => a[0] * b[0] + a[1] * b[1];
const cross = (a: Point, b: Point) => a[0] * b[1] - a[1] * b[0];
const length = (a: Point) => Math.hypot(a[0], a[1]);
const lerp = (a: Point, b: Point, t: number): Point => [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])];
const consecutive = (points: Point[]): Edge[] => points.slice(1).map((point, i) => [points[i], point]);

/** Parameter positions on a->b where the segments meet, including collinear overlap. */
function intersections(a: Point, b: Point, c: Point, d: Point): number[] {
  const u = subtract(b, a);
  const v = subtract(d, c);
  const offset = subtract(c, a);
  const uLength = length(u);
  const vLength = length(v);
  if (uLength <= EPS) return [];
  const scale = Math.max(uLength, vLength, 1);
  const denominator = cross(u, v);
  if (Math.abs(denominator) <= EPS * scale) {
    if (Math.abs(cross(offset, u)) > EPS * uLength) return [];
    const uu = dot(u, u);
    const t0 = dot(offset, u) / uu;
    const t1 = dot(subtract(d, a), u) / uu;
    const start = Math.max(0, Math.min(t0, t1));
    const end = Math.min(1, Math.max(t0, t1));
    return end + EPS / uLength < start ? [] : [start, Math.max(start, end)];
  }
  const t = cross(offset, v) / denominator;
  const s = cross(offset, u) / denominator;
  if (t < -EPS / uLength || t > 1 + EPS / uLength ||
      s < -EPS / vLength || s > 1 + EPS / vLength) return [];
  return [Math.max(0, Math.min(1, t))];
}

function covered(point: Point, edges: Edge[]): boolean {
  let inside = false;
  for (const [a, b] of edges) {
    const direction = subtract(b, a);
    const offset = subtract(point, a);
    const edgeLength = length(direction);
    const along = dot(offset, direction);
    if (Math.abs(cross(direction, offset)) <= EPS * edgeLength &&
        along >= -EPS * edgeLength && along <= edgeLength * (edgeLength + EPS)) return true;
    if ((a[1] > point[1]) !== (b[1] > point[1]) &&
        point[0] < a[0] + (b[0] - a[0]) * (point[1] - a[1]) / (b[1] - a[1])) inside = !inside;
  }
  return inside;
}

function pathCovered(points: Point[], edges: Edge[]): boolean {
  if (points.some(point => !covered(point, edges))) return false;
  return consecutive(points).every(([a, b]) => {
    const positions = [0, 1, ...edges.flatMap(([c, d]) => intersections(a, b, c, d))].sort((x, y) => x - y);
    return positions.slice(1).every((t, i) => covered(lerp(a, b, (positions[i] + t) / 2), edges));
  });
}

function localCoordinates(origin: Point) {
  const eastScale = metresPerDegree * Math.cos(origin[1] * Math.PI / 180);
  return {
    project: (p: Point): Point => [(p[0] - origin[0]) * eastScale, (p[1] - origin[1]) * metresPerDegree],
    unproject: (p: Point): Point => [origin[0] + p[0] / eastScale, origin[1] + p[1] / metresPerDegree],
  };
}

function outline(feature: CoeditingFeature): Point[] | null {
  const rings = feature.geometry?.coordinates;
  if (feature.geometry?.type !== 'Polygon' || !Array.isArray(rings) || rings.length !== 1) return null;
  const ring = rings[0];
  if (!Array.isArray(ring) || ring.length < 4 || ring.length > 257 || !ring.every(isPoint)) return null;
  const first = ring[0];
  const last = ring[ring.length - 1];
  if (first[0] !== last[0] || first[1] !== last[1]) return null;
  return ring;
}

function simple(edges: Edge[]): boolean {
  return edges.every(([a, b], i) => {
    if (length(subtract(b, a)) <= EPS) return false;
    return edges.slice(i + 2).every(([c, d], offset) => {
      const j = i + 2 + offset;
      return (i === 0 && j === edges.length - 1) || intersections(a, b, c, d).length === 0;
    });
  });
}

/** Use the long axis of the smallest edge-aligned bounding box. */
function longAxis(points: Point[], edges: Edge[]): Point | null {
  let best: { area: number; span: number; width: number; axis: Point } | undefined;
  for (const [a, b] of edges) {
    const direction = subtract(b, a);
    const magnitude = length(direction);
    const axis: Point = [direction[0] / magnitude, direction[1] / magnitude];
    const along = points.map(point => dot(axis, point));
    const across = points.map(point => cross(axis, point));
    const dx = Math.max(...along) - Math.min(...along);
    const dy = Math.max(...across) - Math.min(...across);
    const area = dx * dy;
    const span = Math.max(dx, dy);
    const width = Math.min(dx, dy);
    let long: Point = dx >= dy ? axis : [-axis[1], axis[0]];
    if (long[0] < -EPS || (Math.abs(long[0]) <= EPS && long[1] < 0)) long = [-long[0], -long[1]];
    if (!best || area < best.area - EPS || (Math.abs(area - best.area) <= EPS && long[0] > best.axis[0] + EPS)) {
      best = {area, span, width, axis: long};
    }
  }
  return best && best.span >= 0.5 && best.width >= 0.1 && best.span >= 1.35 * best.width ? best.axis : null;
}

/** Join the midpoints of consecutive cross sections. Multiple intervals need manual review. */
function interiorLine(points: Point[], edges: Edge[]): Point[] | null {
  const axis = longAxis(points, edges);
  if (!axis) return null;
  const rotated = points.map(point => [dot(axis, point), cross(axis, point)] as Point);
  const cuts = [...new Set(rotated.map(point => point[0]))].sort((a, b) => a - b)
    .filter((x, i, xs) => i === 0 || x - xs[i - 1] > EPS);
  const start = cuts[0];
  const end = cuts[cuts.length - 1];
  const inset = Math.min(0.25, (end - start) * 0.05);
  const rotatedEdges = consecutive(rotated);
  const line: Point[] = [];
  const yAt = ([a, b]: Edge, x: number) => a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]);
  for (let i = 1; i < cuts.length; i++) {
    const lo = cuts[i - 1];
    const hi = cuts[i];
    const mid = (lo + hi) / 2;
    const sides = rotatedEdges.filter(([a, b]) => (a[0] < mid) !== (b[0] < mid));
    if (sides.length !== 2) return null;
    const from = Math.max(lo, start + inset);
    const to = Math.min(hi, end - inset);
    if (to - from <= EPS) continue;
    const stations = [from, (from + to) / 2, to];
    for (const x of stations) {
      const y = (yAt(sides[0], x) + yAt(sides[1], x)) / 2;
      const next: Point = [axis[0] * x - axis[1] * y, axis[1] * x + axis[0] * y];
      if (!line.length || length(subtract(next, line[line.length - 1])) > EPS) line.push(next);
    }
  }
  return line.length >= 2 && pathCovered(line, edges) ? line : null;
}

function hasInteriorConnection(path: Point[], otherEdges: Edge[]): boolean {
  const ends = [path[0], path[path.length - 1]];
  return consecutive(path).some(([a, b]) => otherEdges.some(([c, d]) =>
    intersections(a, b, c, d).some(t => ends.every(endpoint => length(subtract(endpoint, lerp(a, b, t))) > EPS)),
  ));
}

function edgesOfNetwork(network: Map<string, CoeditingFeature>, except: string, project: (p: Point) => Point): Edge[] {
  const edges: Edge[] = [];
  for (const [id, feature] of network) {
    if (id === except) continue;
    const geometry = feature.geometry;
    const parts = geometry?.type === 'LineString' ? [geometry.coordinates] : geometry?.coordinates;
    if (!Array.isArray(parts)) continue;
    for (const line of parts) {
      if (Array.isArray(line) && line.every(isPoint)) edges.push(...consecutive(line.map(project)));
    }
  }
  return edges;
}

function keepEndpoints(line: Point[], old: Point[]): Point[] | null {
  const first = old[0];
  const last = old[old.length - 1];
  const near = length(subtract(first, line[0])) + length(subtract(last, line[line.length - 1]));
  const far = length(subtract(last, line[0])) + length(subtract(first, line[line.length - 1]));
  const ordered = near <= far ? line : [...line].reverse();
  // Retain the proposed shape in the interval between the fixed ends only.
  const direction = subtract(last, first);
  const squaredLength = dot(direction, direction);
  const between = ordered.filter(point => {
    const along = dot(subtract(point, first), direction);
    return along > EPS && along < squaredLength - EPS;
  });
  if (between.some((point, i) => i > 0 && dot(subtract(point, between[i - 1]), direction) <= 0)) return null;
  return [first, ...between, last];
}

export function buildCoeditingSuggestions(
  referencePolygons: CoeditingCollection,
  committed: CoeditingLayers,
  options: CoeditingOptions = {},
  relations: CoeditingRelation[] = buildCoeditingRelations(committed, options),
): {suggestions: CoeditingSuggestion[]; needsReview: CoeditingSuggestionReview[]} {
  const {idKey} = coeditingNames(options);
  const before = featureIndex(referencePolygons, idKey);
  const polygons = featureIndex(committed.polygons, idKey);
  const network = featureIndex(committed.network, idKey);
  const owned = new Map<string, string[]>();
  for (const [id, feature] of network) {
    const owner = feature.properties?.[SOURCE_POLYGON_ID];
    if (typeof owner === 'string' && owner) owned.set(owner, [...(owned.get(owner) || []), id]);
  }
  const suggestions: CoeditingSuggestion[] = [];
  const needsReview: CoeditingSuggestionReview[] = [];
  for (const polygonId of owned.keys()) {
    if (polygons.get(polygonId)?.properties?.label !== 'Sidewalk') {
      needsReview.push({polygonId, reason: 'A saved line refers to a polygon that was removed or relabeled. Review the line manually.'});
    }
  }
  for (const [polygonId, polygon] of polygons) {
    if (polygon.properties?.label !== 'Sidewalk') continue;
    const fingerprint = polygonGeometryFingerprint(polygon);
    const previous = before.get(polygonId);
    const ownerIds = owned.get(polygonId) || [];
    const targetId = ownerIds.length === 1 ? ownerIds[0] : undefined;
    const target = targetId === undefined ? undefined : network.get(targetId);
    const unchanged = previous?.properties?.label === 'Sidewalk' && polygonGeometryFingerprint(previous) === fingerprint;
    if (target?.properties?.[SOURCE_POLYGON_GEOMETRY] === fingerprint || (ownerIds.length === 0 && unchanged)) continue;
    const review = (reason: string) => needsReview.push({polygonId, reason});
    if (ownerIds.length > 1) {
      review('Several saved lines refer to this polygon. Choose the line to edit in Map Editor.');
      continue;
    }
    if (!target && relations.some(relation => relation.polygonId === polygonId)) {
      review('This polygon is close to existing lines. Review them in Map Editor before adding or changing a line.');
      continue;
    }
    const ring = outline(polygon);
    if (!ring) {
      review('This polygon has several parts, a hole, or an invalid outline. Draw its network line in Map Editor.');
      continue;
    }
    const {project, unproject} = localCoordinates(ring[0]);
    const points = ring.map(project);
    const edges = consecutive(points);
    const line = simple(edges) ? interiorLine(points, edges) : null;
    if (!line) {
      review('No clear centerline fits this outline. Draw its network line in Map Editor.');
      continue;
    }
    let coordinates = line.map(unproject);
    const id = targetId ?? `network:suggested:${polygonId}`;
    if (!target && network.has(id)) {
      review('A saved line already uses this suggestion ID. Review the saved line in Map Editor.');
      continue;
    }
    if (target && targetId !== undefined) {
      const old = target.geometry?.coordinates;
      if (target.geometry?.type !== 'LineString' || !Array.isArray(old) || old.length < 2 || !old.every(isPoint)) {
        review('The saved line has several parts or an invalid shape. Review it in Map Editor.');
        continue;
      }
      const oldLine = old.map(project);
      const revised = keepEndpoints(line, oldLine);
      const otherEdges = edgesOfNetwork(network, targetId, project);
      if (!revised || revised.length < 3 || !pathCovered(revised, edges) ||
          hasInteriorConnection(oldLine, otherEdges) || hasInteriorConnection(revised, otherEdges)) {
        review('A new centerline could disturb a saved junction or endpoint. Review the line in Map Editor.');
        continue;
      }
      coordinates = [old[0], ...revised.slice(1, -1).map(unproject), old[old.length - 1]];
    }
    suggestions.push({
      id, polygonId, action: target ? 'replace' : 'add', ...(targetId === undefined ? {} : {targetId}),
      feature: {
        ...target,
        type: 'Feature',
        geometry: {type: 'LineString', coordinates},
        properties: {
          ...(target?.properties || {tile_id: polygon.properties?.tile_id, layer_role: 'network', origin: 'polygon-suggestion'}),
          [idKey]: id,
          [SOURCE_POLYGON_ID]: polygonId,
          [SOURCE_POLYGON_GEOMETRY]: fingerprint,
        },
      },
      ...(!target ? {note: 'This line has no verified connection to the saved network.'} : {}),
    });
  }
  return {suggestions, needsReview};
}
