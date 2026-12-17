import {useEffect, useMemo, useRef, useState} from 'react';
import {cropOf, tilePixels} from './reviewCrop';
import {useReviewPcpHeadings} from './reviewPcpHeadings';
import {candidateFields, layerName, legacyTypeAxis, measurementAxes, syncReviewPcpGrammar} from './reviewPcpGrammar';
import type {ReviewCandidate} from './ReviewDiscovery';
import type {ReviewCase, ReviewConfig} from './reviewModel';
import type {NodeData} from './WindowReview';
import measurements from './evidence/morphology-metrics.json';

const metricsByCase = new Map(measurements.cases.map(row => [row.caseId, row]));
const noTiles: readonly string[] = [];
const percent = (share: number) => Math.round(share * 10_000) / 100;
type CasePoint = {case_id: string};

function headingSelection(points: CasePoint[], axis?: string) {
  return {autk_selection: {type: points.length ? 'POINT' : 'UNDETERMINED', data: points, priority: 1, layerRef: layerName, axis}};
}

function measurementRow(item: ReviewCase) {
  const metrics = metricsByCase.get(item.id);
  if (!metrics || item.tileId !== `19/${metrics.tileId.replace('_', '/')}`) return;
  if ('sidewalkPixels' in metrics) return {contextId: metrics.contextId, values: {
    'Sidewalk pixels': Number(metrics.sidewalkPixels), 'Uncertain pixels': metrics.uncertainPixels,
  }};
  return {contextId: metrics.contextId, values: {
    Plaza: percent(metrics.plaza),
    Walkway: percent(metrics.walkway),
    Meander: percent(metrics.meander),
    Fragmented: percent(metrics.fragmented),
    Roadway: percent(metrics.roadway),
    Vegetation: percent(metrics.vegetation),
    'Road mark': percent(metrics.roadMark),
    'Uncertain pixels': metrics.uncertainPixels,
  }};
}

function measuredMatch(item: ReviewCase, heading: string) {
  const values = measurementRow(item)?.values;
  return values && Object.hasOwn(values, heading) && values[heading as keyof typeof values] > 0;
}

function candidateMemberships(candidates: readonly Pick<ReviewCandidate,'title'|'supportCaseIds'>[] | null | undefined) {
  const memberships = new Map<string, Set<string>>();
  const reserved = new Set([...measurementAxes, 'case_id', 'context_id', legacyTypeAxis, 'interacted']);
  for (const {title, supportCaseIds} of candidates ?? []) {
    let label = title;
    for (let suffix = 2; reserved.has(label) || memberships.has(label); suffix++) label = `${title} (${suffix})`;
    memberships.set(label, new Set(supportCaseIds));
  }
  return memberships;
}

function chartOutput(config: ReviewConfig, memberships: ReadonlyMap<string, ReadonlySet<string>>, linkedAxes: readonly string[]) {
  const columns = [...new Set([...candidateFields(linkedAxes), ...memberships.keys()])];
  const features = config.packet.cases.flatMap(item => {
    const metrics = measurementRow(item);
    const crop = cropOf(item.tileId);
    if (!metrics || !crop) return [];
    const left = crop.left + tilePixels * crop.pixelWidth / 2;
    const top = crop.top - tilePixels * crop.pixelHeight / 2;
    const right = left + tilePixels * crop.pixelWidth;
    const bottom = top - tilePixels * crop.pixelHeight;
    return [{
      type: 'Feature',
      properties: {
        case_id: item.id,
        context_id: metrics.contextId,
        ...metrics.values,
        ...Object.fromEntries(columns.map(name => [name,
          name === legacyTypeAxis ? 'No candidate' : Number(memberships.get(name)?.has(item.id) ?? false)])),
      },
      geometry: {type: 'Polygon', coordinates: [[[left, bottom], [right, bottom], [right, top], [left, top], [left, bottom]]]},
    }];
  });
  return {dataType: 'geodataframe', layerName, layerType: 'polygons', data: {
    type: 'FeatureCollection', crs: {type: 'name', properties: {name: 'EPSG:3395'}}, features,
  }};
}

/** Feed the native PCP and keep its latest brush independent of map picks and review navigation. */
export function useReviewPcp(config: ReviewConfig, data: NodeData, candidates: readonly Pick<ReviewCandidate,'title'|'supportCaseIds'>[] | null | undefined) {
  const {pcpNodeId} = config;
  const current = useRef(data);
  current.current = data;
  const sentClick = useRef(false);
  const lastAxes = useRef<readonly string[]>([legacyTypeAxis]);
  const memberships = useMemo(() => candidateMemberships(candidates), [candidates]);
  const headings = useMemo(() => new Set([...measurementAxes, ...memberships.keys()]), [memberships]);
  const [selection, setSelection] = useState<{nodeId: string; tiles: readonly string[]; heading?: string}>();
  const [warning, setWarning] = useState('');
  const active = selection?.nodeId === pcpNodeId ? selection : undefined;
  useEffect(() => {
    if (!pcpNodeId || candidates === undefined || measurements.packet !== config.packet.packet
      || measurements.baselineRunId !== config.expectedRunId) return;
    if (sentClick.current) {
      current.current.interactionsCallback?.(headingSelection([]), data.nodeId);
      sentClick.current = false;
    }
    setSelection(undefined);
    const controller = new AbortController();
    const {signal} = controller;
    const publish = (axis: readonly string[], message = '') => {
      if (signal.aborted) return;
      lastAxes.current = axis;
      setWarning(message);
      current.current.outputCallback?.(data.nodeId, chartOutput(config, memberships, axis));
    };
    void syncReviewPcpGrammar(data.nodeId, pcpNodeId, candidates === null ? null : [...memberships.keys()], signal).then(
      result => publish(result.axis, result.warning),
      error => publish(lastAxes.current, error instanceof Error ? error.message : 'Curio could not update the graph columns.'),
    );
    return () => controller.abort();
  }, [candidates, config, data.nodeId, memberships, pcpNodeId]);

  const detail = pcpNodeId ? data.interactions?.find(event => event.nodeId === pcpNodeId)?.details.autk_selection : undefined;
  useEffect(() => {
    if (!pcpNodeId || detail?.layerRef !== layerName || !Array.isArray(detail.data)) return;
    if (detail.type !== 'POINT' && detail.type !== 'UNDETERMINED') return;
    const caseIds = new Set(detail.type === 'POINT' ? detail.data.map(row => row?.case_id) : []);
    const tiles = config.packet.cases.filter(item => caseIds.has(item.id)).map(item => item.tileId);
    setSelection(previous => !previous?.heading && previous?.nodeId === pcpNodeId && previous.tiles.length === tiles.length &&
      previous.tiles.every((tile, index) => tile === tiles[index]) ? previous : {nodeId: pcpNodeId, tiles});
  }, [config.packet, detail, pcpNodeId]);

  useReviewPcpHeadings(pcpNodeId, headings, active?.heading, title => {
    if (!pcpNodeId || !headings.has(title)) return;
    const heading = active?.heading === title ? undefined : title;
    const members = memberships.get(title);
    const matches = heading ? config.packet.cases.filter(item => members ? members.has(item.id) : measuredMatch(item, title)) : [];
    const tiles = matches.map(item => item.tileId);
    const points = matches.map(item => ({case_id: item.id}));
    setSelection({nodeId: pcpNodeId, tiles, heading});
    sentClick.current = points.length > 0;
    data.interactionsCallback?.(headingSelection(points, heading), data.nodeId);
  });

  return {tiles: active?.tiles ?? noTiles, warning};
}
