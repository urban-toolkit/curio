export interface ReviewCase {
  id: string;
  tileId: string;
  center?: [number, number];
  coverageIndex?: number;
}

export interface ClassifiedTile extends ReviewCase {
  sidewalkPixels: number;
  uncertainPixels: number;
  assessable: boolean;
}

export interface ReviewPacket {
  packet: string;
  cases: ReviewCase[];
}

export interface ReviewConfig {
  mapNodeId: string;
  pcpNodeId?: string;
  packet: ReviewPacket;
  mapLayer: string;
  selectionField: 'tile_id' | 'case_id';
  expectedRunId?: string;
  useLocalMeasurements?: boolean;
}

export const discrepancies = {
  gap: {label: 'Missing or broken', observation: 'Part of the visible walking feature is missing from the mapping.'},
  extra: {label: 'Extra mapping', observation: 'The output extends beyond the visible walking feature.'},
  shifted: {label: 'Misaligned', observation: 'The mapped feature is offset from the visible walking feature.'},
  connection: {label: 'Wrong connection', observation: 'The mapped connection differs from the visible connection.'},
  other: {label: 'Other issue', observation: ''},
};

export type Discrepancy = keyof typeof discrepancies;

export type Judgment = {verdict: 'match' | 'unclear'; savedAt: string} | {
  verdict: 'error';
  savedAt: string;
  discrepancy: Discrepancy;
  condition: string;
  observation: string;
  location: {kind: 'window'};
};

export interface Session {
  active: string;
  records: Record<string, Judgment>;
}

interface Selection {
  type?: string;
  data?: unknown;
  layerRef?: string;
}

export interface MapInteraction {
  nodeId: string;
  details: Record<string, Selection>;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value));
}

interface LocalEvidence {
  packet: string;
  baselineRunId: string;
  cases: Record<string, {tileId: string}>;
}

export function parseConfig(code: string, evidence?: LocalEvidence, tilesInRun?: readonly ClassifiedTile[]): ReviewConfig | undefined {
  let raw: unknown;
  try { raw = JSON.parse(code); } catch { return; }
  // Share the graph and its z19 extent only. The installed package owns all
  // case IDs and evidence. An explicitly frozen packet must never be rebound.
  const fromPackage = isObject(raw) && 'localTileBounds' in raw;
  if (fromPackage && isObject(raw)) {
    const bounds = raw.localTileBounds;
    if (!evidence || 'packet' in raw || 'expectedRunId' in raw ||
        !Array.isArray(bounds) || bounds.length !== 4 ||
        !bounds.every(n => Number.isInteger(n) && n >= 0 && n <= 2 ** 19)) return;
    const [west, north, east, south] = bounds;
    if (raw.requireTileClassification && (!tilesInRun || tilesInRun.length !== raw.expectedTileCount)) return;
    for (const tile of tilesInRun ?? []) {
      const [, x, y] = tile.tileId.split('/').map(Number);
      if (!(west <= x && x < east && north <= y && y < south)) return;
    }
    const cases = Object.entries(evidence.cases).map(([id, row]) => ({id, tileId: row.tileId}));
    for (const {tileId} of cases) {
      const [x, y] = tileId.split('_').map(Number);
      if (!(west < x && x < east - 1 && north < y && y < south - 1)) return;
    }
    raw = {...raw, expectedRunId: evidence.baselineRunId, packet: {packet: evidence.packet, cases}};
  }
  if (!isObject(raw) || !isObject(raw.packet) || typeof raw.mapNodeId !== 'string') return;
  const {packet, cases} = raw.packet;
  if (typeof packet !== 'string' || !packet || !Array.isArray(cases) || cases.length === 0) return;
  const ids = new Set<string>();
  const tiles = new Set<string>();
  const validated: ReviewCase[] = [];
  for (const item of cases) {
    if (!isObject(item) || typeof item.id !== 'string' || !item.id ||
      typeof item.tileId !== 'string' || ids.has(item.id)) return;
    const tileId = item.tileId.replace(/^(\d+)_(\d+)$/, '19/$1/$2');
    if (!/^19\/\d+\/\d+$/.test(tileId) || tiles.has(tileId)) return;
    const center = item.center;
    const coverageIndex = item.coverageIndex;
    ids.add(item.id);
    tiles.add(tileId);
    validated.push({
      id: item.id, tileId,
      ...(Array.isArray(center) && center.length === 2 && center.every(Number.isFinite)
        ? {center: [center[0], center[1]] as [number, number]} : {}),
      ...(typeof coverageIndex === 'number' && Number.isInteger(coverageIndex) && coverageIndex >= 0
        ? {coverageIndex} : {}),
    });
  }
  return {
    mapNodeId: raw.mapNodeId,
    pcpNodeId: typeof raw.pcpNodeId === 'string' && raw.pcpNodeId ? raw.pcpNodeId : undefined,
    mapLayer: typeof raw.mapLayer === 'string' && raw.mapLayer ? raw.mapLayer : 'coverage',
    selectionField: raw.selectionField === 'case_id' ? 'case_id' : 'tile_id',
    expectedRunId: typeof raw.expectedRunId === 'string' && raw.expectedRunId ? raw.expectedRunId : undefined,
    ...(fromPackage ? {useLocalMeasurements: true} : {}),
    packet: {packet, cases: validated},
  };
}

/** Read the provenance row from a Curio dict of named output parts. */
export function baselineRunId(payload: unknown): string | undefined {
  if (!isObject(payload)) return;
  const parts = isObject(payload.data) && isObject(payload.data.provenance) ? payload.data : payload;
  const part = parts.provenance;
  if (!isObject(part)) return;
  const frame = part.data ?? part;
  if (Array.isArray(frame) && isObject(frame[0]) && typeof frame[0].run_id === 'string') return frame[0].run_id;
  if (!isObject(frame)) return;
  const column = frame.run_id;
  if (typeof column === 'string') return column;
  if (Array.isArray(column) && typeof column[0] === 'string') return column[0];
  if (isObject(column) && typeof column['0'] === 'string') return column['0'];
}

export function selectedCaseIds(config: ReviewConfig, interactions: readonly MapInteraction[] | undefined): string[] {
  const pickedCases = new Set<string>();
  for (const interaction of interactions ?? []) {
    if (interaction.nodeId !== config.mapNodeId) continue;
    for (const [name, detail] of Object.entries(interaction.details ?? {})) {
      if (!/^autk_selection(?:$|[@#])/.test(name) || detail.layerRef !== config.mapLayer ||
        detail.type !== 'POINT' || !Array.isArray(detail.data)) continue;
      const field = config.selectionField;
      for (const picked of detail.data) {
        const item = config.packet.cases.find(row => typeof picked === 'number'
          ? row.coverageIndex === picked
          : isObject(picked) && (field === 'case_id' ? picked[field] === row.id : typeof picked[field] === 'string' && picked[field].replace(/^(\d+)_(\d+)$/, '19/$1/$2') === row.tileId));
        if (item) pickedCases.add(item.id);
      }
    }
  }
  return [...pickedCases].sort();
}

export function selectionFor(config: ReviewConfig, item?: ReviewCase) {
  const field = config.selectionField;
  return {
    autk_selection: {
      type: item ? 'POINT' : 'UNDETERMINED', priority: 1, layerRef: config.mapLayer,
      data: item ? [{[field]: field === 'case_id' ? item.id : item.tileId}] : [],
    },
  };
}

export function nextUnreviewed(cases: ReviewCase[], active: string, records: Session['records']) {
  const index = cases.findIndex(item => item.id === active);
  return [...cases.slice(index + 1), ...cases.slice(0, Math.max(index, 0))]
    .find(item => !Object.hasOwn(records, item.id));
}

function validJudgment(value: unknown): value is Judgment {
  if (!isObject(value) || typeof value.savedAt !== 'string' || !Number.isFinite(Date.parse(value.savedAt))) return false;
  if (value.verdict === 'match' || value.verdict === 'unclear') return true;
  return value.verdict === 'error' && typeof value.discrepancy === 'string' &&
    Object.hasOwn(discrepancies, value.discrepancy) && typeof value.condition === 'string' &&
    typeof value.observation === 'string' && isObject(value.location) && value.location.kind === 'window';
}

export function readSession(value: unknown, packet: ReviewPacket): Session {
  const fallback = packet.cases[0].id;
  if (!isObject(value) || !isObject(value.records)) return {active: fallback, records: {}};
  const validRecords = value.records;
  const records = Object.fromEntries(packet.cases.flatMap(({id}) => {
    const record = validRecords[id];
    return validJudgment(record) ? [[id, record]] : [];
  }));
  const active = packet.cases.some(item => item.id === value.active) ? String(value.active) : fallback;
  return {active, records};
}
