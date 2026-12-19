import React, {useLayoutEffect, useMemo, useRef, useState} from 'react';
import {CombinedReview} from './review';
import {TypologyCardsPanel} from './TypologyCardsPanel';
import {centerReviewCase, useMapEvidence, usePcpTileFocus, useReviewTileHighlights} from './mapEvidence';
import {reviewHandoffStyles, useMapEditorHandoff} from './reviewMapHandoff';
import {useLocalImage} from './reviewEvidence';
import {selectedCaseIds} from './reviewModel';
import {useReviewPcp} from './reviewPcp';
import {pcpHeadingStyles} from './reviewPcpHeadings';
import frozenReport from './evidence/agent-report.json';
import type {AgentReport} from './AgentCandidates';
import type {ReviewCandidate} from './ReviewDiscovery';
import type {ReviewConfig} from './reviewModel';
import type {NodeData} from './WindowReview';
import type {DevelopmentPacket, EvidenceLayer} from './typologySwipeRecords';
import {sidewalkNodeStyles as ui} from './sidewalkNodeStyles';
import candidateCards from './evidence/candidate-cards.json';
import provenance from './evidence/candidate-provenance.json';

type EvidenceCase = {
  tileId: string; anchorPixel: number[]; cropBoundsLonLat: number[];
  networkFeaturesInCrop: number;
};
const report = frozenReport as AgentReport | null;
export const projectedTiles = report?.tiles;
const tileById = new Map(projectedTiles?.map(row => [row.id, row.tileId]));
const memberships = report?.candidates.map(({title,caseIds}) => ({title, supportCaseIds: caseIds}));
const evidence: Record<string,EvidenceCase> = provenance.cases;
const coordinate = (pair: number[]): [number,number] => [pair[0],pair[1]];
const canonicalTile = (tile: string) => tile.replace(/^(\d+)_(\d+)$/, '19/$1/$2');

/** A packet may order these windows differently, but its evidence must refer to the same tiles and run. */
export function checkReviewPacket(config: ReviewConfig): boolean {
  return config.expectedRunId !== provenance.baselineRunId || config.packet.cases.length !== Object.keys(evidence).length ||
    config.packet.cases.some(row => !Object.hasOwn(evidence,row.id) || canonicalTile(evidence[row.id].tileId) !== row.tileId);
}

const caseInfo = Object.fromEntries(Object.entries(evidence).map(([id,c]) => [id, {
  tileId:c.tileId, anchorPixel:coordinate(c.anchorPixel), bounds:c.cropBoundsLonLat as [number,number,number,number],
}]));
const viewLabel: Record<EvidenceLayer,string> = {
  aerial:'Aerial', mask:'Saved mask', network:'Saved network', combined:'Mask and network',
};

interface PausedReview {open: boolean; candidate: string|null; view: EvidenceLayer}

function readPause(key: string): PausedReview | undefined {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? 'null');
    if (value?.mode !== 'editor') return;
    return {
      open: value.open === true,
      candidate: typeof value.candidate === 'string' && Object.hasOwn(evidence,value.candidate) ? value.candidate : null,
      view: typeof value.view === 'string' && Object.hasOwn(viewLabel,value.view) ? value.view : 'combined',
    };
  } catch { return; }
}

export function PacketReview({config,data}: {config:ReviewConfig; data:NodeData}) {
  const packet = useMemo<DevelopmentPacket>(() => ({
    packet:report ? config.packet.packet + '.audit.' + report.digest : config.packet.packet,
    cases:report?.auditIds ?? config.packet.cases.map(c => c.id), baselineRunId:provenance.baselineRunId,
    caseInfo:report ? Object.fromEntries(report.auditIds.map(id => [id,caseInfo[id]])) : caseInfo,
  }),[config]);
  const modeKey = `curio-typology-map-mode:${packet.packet}:${packet.baselineRunId}:${data.nodeId}`;
  const [paused] = useState(() => readPause(modeKey));
  const usingEditor = useMapEditorHandoff(config.mapNodeId);
  const [candidates, setCandidates] = useState<readonly ReviewCandidate[] | null>();
  const {tiles: pcpTiles, warning: pcpWarning, candidateMap} =
    useReviewPcp(config, data, memberships ?? candidates, projectedTiles);
  const [auditing,setAuditing] = useState(false);
  const visibleTiles = useMemo(() => auditing ? [] : pcpTiles, [auditing,pcpTiles]);
  // The linked graph can give away proposed membership while a case is judged.
  useLayoutEffect(() => {
    if (!auditing || !config.pcpNodeId) return;
    const style = document.createElement('style');
    // Keep the plot's layout intact across redraws. Hide both rendering layers
    // and their focusable headings, even when Autark sets visibility inline.
    const plot = '#' + CSS.escape(config.pcpNodeId + 'resizable') + ' :is(svg.autk-plot, svg#plot, canvas)';
    style.textContent = `${plot}, ${plot} * { visibility: hidden !important; pointer-events: none !important; }`;
    document.head.appendChild(style);
    return () => style.remove();
  }, [auditing,config.pcpNodeId]);
  useReviewTileHighlights(config.mapNodeId, visibleTiles);
  usePcpTileFocus(config.mapNodeId, visibleTiles);
  const [open,setOpen] = useState(paused?.open ?? false);
  const [candidateId,setCandidateId] = useState<string|null>(paused?.candidate ?? null);
  const [view,setView] = useState<EvidenceLayer>(paused?.view ?? 'combined');
  const reviewContent = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!paused) return;
    // Restore the previous open case once when upgrading from the manual mode switch.
    try { localStorage.removeItem(modeKey); } catch { /* The active review stays in memory. */ }
  }, [modeKey, paused]);
  useLayoutEffect(() => {
    reviewContent.current?.toggleAttribute('inert', usingEditor);
  }, [usingEditor]);
  const preparedCaseSelected = Boolean(open && candidateId && evidence[candidateId]);
  const inspecting = !usingEditor && preparedCaseSelected;
  const candidate = candidateId ? evidence[candidateId] : undefined;
  const localImage = useLocalImage(candidateId ?? '',view,inspecting);
  const display = useMapEvidence({
    mapId:config.mapNodeId, caseId:candidateId ?? '', tileId:candidate?.tileId, imageUrl:localImage?.url,
    anchorPixel:candidateId ? caseInfo[candidateId]?.anchorPixel : undefined, view, active:inspecting,
  });
  const mapStatus = inspecting ? localImage?.error || display.error || (display.ready
    ? display.anchorVisible && display.boundaryVisible
      ? `${candidateId} · ${viewLabel[view]} on Autark` + (view === 'network' && !candidate?.networkFeaturesInCrop ? ' · No saved line in this crop' : '')
      : `${candidateId} extends beyond the current map view. Select its case again to fit the review area.`
    : `Loading ${candidateId} on Autark…`) : '';
  const mapEvent = data.interactions?.find(source => source.nodeId === config.mapNodeId);
  const previous = useRef<string[]>([]);
  const mapPick = useMemo(() => {
    const ids = selectedCaseIds(config,mapEvent ? [mapEvent] : []);
    const added = ids.filter(id => !previous.current.includes(id));
    previous.current = ids;
    const choice = ids.length === 1 ? ids : added;
    return choice.length === 1 ? {id:choice[0]} : undefined;
  },[config,mapEvent?.details]);
  return <div className="nodrag nopan nowheel" aria-label="Tile2Net Typology Studio"
    style={{...ui.body, padding: 0, position:'relative'}}>
    <style>{reviewHandoffStyles + pcpHeadingStyles}</style>
    <div ref={reviewContent} className="west-loop-review-scroll">
    {pcpWarning && <p role="status" style={ui.warning}>{pcpWarning}</p>}
    <CombinedReview packet={packet} mapId={config.mapNodeId} nodeId={data.nodeId}
      editorMode={usingEditor} suspended={preparedCaseSelected}
      onReturn={() => setOpen(false)} onCandidates={setCandidates} mapPick={mapPick}
      report={report} caseCount={config.packet.cases.length} onAudit={setAuditing}
      candidateMap={candidateMap && {...candidateMap, select(index, flags) {setOpen(false); candidateMap.select(index, flags);}}}
      onSupport={id => {
        if (!caseInfo[id]) {
          // Only the separate audit has frozen crops. Other matches use the
          // current map's native imagery and layers, without requesting files.
          setOpen(false);
          const tile = tileById.get(id);
          if (tile) centerReviewCase(config.mapNodeId, tile);
          return;
        }
        centerReviewCase(config.mapNodeId,caseInfo[id].tileId);
        setOpen(true);
        setCandidateId(id);
        setView('combined');
      }} supportStatus={mapStatus}
      preparedCandidates={!report && candidateCards.cards.length > 0 && <TypologyCardsPanel cards={candidateCards.cards} cases={candidateCards.cases} decisions={{}}
      selectedId={candidateId} open={open} view={view} onViewChange={usingEditor ? undefined : setView} mapStatus={mapStatus}
      reviewKey={packet.packet + ':' + packet.baselineRunId + ':' + data.nodeId} onOpenChange={setOpen}
      onSelectCase={usingEditor ? undefined : (id, centerOnMap) => {
        if (centerOnMap) centerReviewCase(config.mapNodeId, caseInfo[id].tileId);
        setCandidateId(id);
      }}
      onClearCase={usingEditor ? undefined : () => setCandidateId(null)}/>}/>
    </div>
    {usingEditor && <div className="west-loop-review-lock" role="status">
      <div>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
          <rect x="3" y="7" width="10" height="7" rx="1.5"/>
          <path d="M5 7V5a3 3 0 0 1 6 0v2"/>
        </svg>
        <div><strong>Editing on map</strong><p>Close the Map Editor tool to resume this review.</p></div>
      </div>
    </div>}
  </div>;
}
