export type EvidenceLayer = 'aerial' | 'combined' | 'mask' | 'network';
export type Verdict = '' | 'match' | 'error' | 'unclear' | 'unavailable';
export type Point = { x: number; y: number };

// Fractions of the full frozen 512 px crop, measured from its top left.
export type ReviewMark =
  | ({kind: 'point'} & Point)
  | {kind: 'area'; bounds: [number, number, number, number]}
  | {kind: 'outline'; points: [number, number][]};
export type ReviewLocation = ReviewMark | {kind: 'unclear'};
export const MAX_OUTLINE_POINTS = 256;

export type FeatureDiscrepancy = 'gap' | 'missing' | 'broken' | 'extra' | 'shifted' | 'connection' | 'other';
export type FeatureIssue = {verdict: 'error'; condition: string; observation: string} & (
  | {discrepancy: FeatureDiscrepancy; location: ReviewLocation}
  | {discrepancies: FeatureDiscrepancy[]; locations: ReviewLocation[]}
);
export type FeatureFinding =
  | {verdict: 'match' | 'unclear' | 'unavailable'}
  | FeatureIssue;

export function findingDiscrepancies(issue: FeatureIssue): readonly FeatureDiscrepancy[] {
  return 'discrepancies' in issue ? issue.discrepancies : [issue.discrepancy];
}

export function findingLocations(issue: FeatureIssue): readonly ReviewLocation[] {
  return 'locations' in issue ? issue.locations : [issue.location];
}

export interface CaseInfo {
  tileId: string;
  anchorPixel: [number, number];
  bounds: [number, number, number, number];
}

export interface DevelopmentPacket {
  packet: string;
  baselineRunId: string;
  cases: string[];
  caseInfo: Record<string, CaseInfo>;
}

export interface ReviewCase {
  id: string;
  overlaysSeen: boolean;
  reviewSeconds: number;
  lockedAt: string | null;
  feature?: FeatureFinding;
}

type WindowJudgment = {savedAt: string} & (
  | {verdict: 'match' | 'unclear'}
  | {verdict: 'error'; discrepancy: FeatureDiscrepancy; condition: string; observation: string; location: {kind: 'window'}}
);

const windowSchema = 'tile2net-typology-feature-review-v1';
const featureSchema = 'tile2net-typology-feature-review-v2';
const multiFindingSchema = 'tile2net-typology-feature-review-v3';

export interface ReviewSession {
  schema: typeof featureSchema | typeof multiFindingSchema;
  packet: string;
  baselineRunId: string;
  reviewerId: string;
  caseId: string;
  records: Record<string, ReviewCase>;
  windowReview?: {schema: typeof windowSchema; baselineRunId: string | null; records: Record<string, WindowJudgment>};
}

export const layerNames = {aerial: 'Aerial', mask: 'Tile2Net mask', network: 'Saved network'};
export const featureReasons: Record<FeatureDiscrepancy, {label: string; suggestion: string}> = {
  gap: {label: 'Missing or broken', suggestion: 'Part of the visible walking feature is missing from the mapping.'},
  missing: {label: 'Missing', suggestion: 'The output misses a visible walking feature.'},
  broken: {label: 'Broken', suggestion: 'The output shows the walking feature with an interruption.'},
  extra: {label: 'Extra mapping', suggestion: 'The output extends beyond the visible walking feature.'},
  shifted: {label: 'Misaligned', suggestion: 'The mapped feature is offset from the visible walking feature.'},
  connection: {label: 'Wrong connection', suggestion: 'The mapped connection differs from the visible connection.'},
  other: {label: 'Other', suggestion: ''},
};

export const emptyCase = (id: string): ReviewCase => ({id, overlaysSeen: false, reviewSeconds: 0, lockedAt: null});

export const emptySession = (packet: DevelopmentPacket): ReviewSession => ({
  schema: featureSchema, packet: packet.packet, baselineRunId: packet.baselineRunId,
  reviewerId: '', caseId: packet.cases[0], records: {},
});

export const reviewVerdict = (row: ReviewCase | undefined): Verdict => row?.lockedAt && row.feature ? row.feature.verdict : '';

export function reviewSchema(records: ReviewSession['records']): ReviewSession['schema'] {
  return Object.values(records).some(({feature}) => feature?.verdict === 'error'
    && 'discrepancies' in feature) ? multiFindingSchema : featureSchema;
}

function object(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value));
}

const timestamp = (value: unknown): value is string => typeof value === 'string' && Number.isFinite(Date.parse(value));
const fraction = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1;
const text = (value: unknown, limit: number): value is string => typeof value === 'string' && !!value.trim() && value.length <= limit;
const validDiscrepancy = (value: unknown): value is FeatureDiscrepancy =>
  typeof value === 'string' && Object.hasOwn(featureReasons, value);

export function usableOutline(points: readonly [number, number][]): boolean {
  if (points.length < 3 || points.length > MAX_OUTLINE_POINTS) return false;
  const doubleArea = points.reduce((sum, [x,y], index) => {
    const [nextX,nextY] = points[(index + 1) % points.length];
    return sum + x*nextY - nextX*y;
  }, 0);
  return Math.abs(doubleArea) > Number.EPSILON;
}

function readLocation(value: unknown): ReviewLocation | undefined {
  if (!object(value)) return;
  if (value.kind === 'unclear') return {kind: 'unclear'};
  if (value.kind === 'point' && fraction(value.x) && fraction(value.y)) return {kind: 'point', x: value.x, y: value.y};
  if (value.kind === 'area' && Array.isArray(value.bounds) && value.bounds.length === 4 && value.bounds.every(fraction)) {
    const [left, top, right, bottom] = value.bounds;
    if (left < right && top < bottom) return {kind: 'area', bounds: [left, top, right, bottom]};
  }
  if (value.kind === 'outline' && Array.isArray(value.points) && value.points.length <= MAX_OUTLINE_POINTS) {
    const points: [number, number][] = [];
    for (const point of value.points) {
      if (!Array.isArray(point) || point.length !== 2 || !fraction(point[0]) || !fraction(point[1])) return;
      points.push([point[0], point[1]]);
    }
    if (usableOutline(points)) return {kind: 'outline', points};
  }
}

function issueFields(value: Record<string, unknown>) {
  if (text(value.condition, 300) && text(value.observation, 1000)) {
    return {condition: value.condition, observation: value.observation};
  }
}

function readLocations(value: unknown): ReviewLocation[] | undefined {
  if (!Array.isArray(value) || !value.length) return;
  const locations: ReviewLocation[] = [];
  for (const raw of value) {
    const location = readLocation(raw);
    if (!location || (location.kind === 'unclear' && value.length !== 1)) return;
    locations.push(location);
  }
  return locations;
}

function readFeature(value: unknown): FeatureFinding | undefined {
  if (!object(value)) return;
  if (value.verdict === 'match' || value.verdict === 'unclear' || value.verdict === 'unavailable') return {verdict: value.verdict};
  if (value.verdict === 'error') {
    const fields = issueFields(value);
    if (!fields) return;
    if ('discrepancies' in value || 'locations' in value) {
      if ('discrepancy' in value || 'location' in value) return;
      const {discrepancies} = value;
      const locations = readLocations(value.locations);
      if (Array.isArray(discrepancies) && discrepancies.length && discrepancies.every(validDiscrepancy)
          && new Set(discrepancies).size === discrepancies.length && locations) {
        return {verdict: 'error', ...fields, discrepancies: [...discrepancies], locations};
      }
      return;
    }
    const location = readLocation(value.location);
    if (validDiscrepancy(value.discrepancy) && location) {
      return {verdict: 'error', ...fields, discrepancy: value.discrepancy, location};
    }
  }
}

function readWindow(value: unknown): WindowJudgment | undefined {
  if (!object(value) || !timestamp(value.savedAt)) return;
  if (value.verdict === 'match' || value.verdict === 'unclear') return {savedAt: value.savedAt, verdict: value.verdict};
  if (value.verdict === 'error' && object(value.location) && value.location.kind === 'window') {
    const fields = issueFields(value);
    if (fields && validDiscrepancy(value.discrepancy)) {
      return {savedAt: value.savedAt, verdict: 'error', ...fields, discrepancy: value.discrepancy, location: {kind: 'window'}};
    }
  }
}

function windowRecords(value: unknown, packet: DevelopmentPacket): Record<string, WindowJudgment> {
  if (!object(value)) throw Error('The earlier window judgments could not be read.');
  const records: Record<string, WindowJudgment> = {};
  for (const [id, raw] of Object.entries(value)) {
    const judgment = readWindow(raw);
    if (!packet.cases.includes(id) || !judgment) throw Error('The earlier window review contains an unknown case or an invalid judgment.');
    records[id] = judgment;
  }
  return records;
}

/** The browser's v1 key already names the packet. Its values cover whole windows. */
export function readWindowSession(raw: unknown, packet: DevelopmentPacket): ReviewSession {
  if (!object(raw)) throw Error('The earlier window review could not be read.');
  const records = windowRecords(raw.records, packet);
  return {...emptySession(packet),
    caseId: typeof raw.active === 'string' && packet.cases.includes(raw.active) ? raw.active : packet.cases[0],
    windowReview: {schema: windowSchema, baselineRunId: null, records},
  };
}

function sameTile(a: string, b: string) {
  const canonical = (tile: string) => tile.replace(/^(\d+)_(\d+)$/, '19/$1/$2');
  return canonical(a) === canonical(b);
}

export function readSession(raw: unknown, packet: DevelopmentPacket): ReviewSession {
  if (!object(raw) || raw.packet !== packet.packet || raw.baselineRunId !== packet.baselineRunId) {
    throw Error('Choose a review from this packet and Tile2Net baseline.');
  }
  if (raw.schema === windowSchema && Array.isArray(raw.records)) {
    const records: Record<string, WindowJudgment> = {};
    for (const item of raw.records) {
      const judgment = readWindow(item);
      if (!judgment || !object(item) || typeof item.id !== 'string' || !packet.cases.includes(item.id)
          || typeof item.tileId !== 'string' || !sameTile(item.tileId, packet.caseInfo[item.id].tileId)
          || Object.hasOwn(records, item.id)) throw Error('The earlier window review contains an invalid case.');
      records[item.id] = judgment;
    }
    return {...emptySession(packet), windowReview: {schema: windowSchema, baselineRunId: packet.baselineRunId, records}};
  }
  if ((raw.schema !== featureSchema && raw.schema !== multiFindingSchema) || !object(raw.records) || !text(raw.reviewerId, 128)
      || typeof raw.caseId !== 'string' || !packet.cases.includes(raw.caseId)) throw Error('The feature review file is incomplete.');
  const session = {...emptySession(packet), reviewerId: raw.reviewerId, caseId: raw.caseId};
  if (raw.windowReview !== undefined) {
    if (!object(raw.windowReview) || raw.windowReview.schema !== windowSchema ||
        (raw.windowReview.baselineRunId != null && raw.windowReview.baselineRunId !== packet.baselineRunId)) {
      throw Error('Unknown earlier window review format or baseline.');
    }
    session.windowReview = {schema: windowSchema, baselineRunId: raw.windowReview.baselineRunId === packet.baselineRunId ? packet.baselineRunId : null,
      records: windowRecords(raw.windowReview.records, packet)};
  }
  for (const [id, value] of Object.entries(raw.records)) {
    if (!packet.cases.includes(id) || !object(value) || value.id !== id || typeof value.overlaysSeen !== 'boolean'
        || typeof value.reviewSeconds !== 'number' || !Number.isFinite(value.reviewSeconds)
        || value.reviewSeconds < 0 || value.reviewSeconds > 86400) throw Error('The feature review contains an invalid case.');
    const feature = readFeature(value.feature);
    if ((value.lockedAt === null && value.feature !== undefined) ||
        (value.lockedAt !== null && (!timestamp(value.lockedAt) || !feature ||
          (!value.overlaysSeen && feature.verdict !== 'unavailable')))) throw Error(id + ' has an incomplete feature judgment.');
    session.records[id] = {id, overlaysSeen: value.overlaysSeen, lockedAt: value.lockedAt as string | null,
      reviewSeconds: value.reviewSeconds, ...(feature ? {feature} : {})};
  }
  return {...session, schema: reviewSchema(session.records)};
}

export function downloadReview(session: ReviewSession, packet: DevelopmentPacket) {
  const output = {...session, schema: reviewSchema(session.records),
    featureLocationFrame: 'normalized-frozen-crop', cropPixels: [512,512], caseInfo: packet.caseInfo};
  const url = URL.createObjectURL(new Blob([JSON.stringify(output, null, 2) + '\n'], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'Sidewalk feature review - ' + session.reviewerId.replace(/[^a-zA-Z0-9_-]/g, '-') + '.json';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
