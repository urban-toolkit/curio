import React from 'react';
import type {ClassifiedTile} from './reviewModel';
import type {ReviewSession} from './typologySwipeRecords';

export interface AgentReport {
  runId: string;
  digest: string;
  status: string;
  auditIds: string[];
  tiles?: ClassifiedTile[];
  candidates: {
    id: string;
    title: string;
    condition: string;
    discrepancy: string;
    caseIds: string[];
    blocks: number;
    flaggedCaseIds?: string[];
    comparison?: {with: number; without: number; pairs: number};
  }[];
}

export interface CandidateMap {
  active: number;
  flagsOnly: boolean;
  select: (index: number, flags?: readonly string[]) => void;
}

/** The candidate list remains frozen while a separate sample is audited. */
export function AgentCandidates({report, caseCount, session, onAudit, onSupport, supportStatus, candidateMap}: {
  report: AgentReport;
  caseCount: number;
  session: ReviewSession;
  onAudit: () => void;
  onSupport?: (id: string) => void;
  supportStatus?: string;
  candidateMap?: CandidateMap;
}) {
  const saved = report.auditIds.filter(id => session.records[id]?.lockedAt);
  const complete = saved.length === report.auditIds.length;
  const audited = new Set(report.auditIds);
  const unresolved = report.tiles?.filter(tile => !tile.assessable).length ?? 0;
  return <>
    <div className="cue">
      <div className="review-line review-header">
        <strong>{report.tiles ? report.tiles.length + ' tiles' : caseCount + ' measured'} · {report.candidates.length} proposed</strong>
        <button type="button" className="primary audit-action" onClick={onAudit}>
          {complete ? 'Inspect audit' : saved.length ? 'Resume audit' : 'Start audit'}
        </button>
      </div>
      <p className="quiet">{report.status}</p>
      {report.tiles
        ? <p className="quiet">Provisional conditions can overlap. Graph values show a match (1) or no match (0).
          {unresolved > 0 && <> {unresolved} unresolved tiles use −1 for membership and any unavailable counts.</>}</p>
        : <p className="quiet">Each type pairs an urban condition with a possible mapping issue. A tile may support several types.</p>}
    </div>
    {!report.candidates.length && <p>No recurring pattern met the discovery rule.</p>}
    {report.candidates.map((candidate, index) => {
      const active = candidateMap?.active === index;
      const flags = candidate.flaggedCaseIds;
      const flagsOnly = active && candidateMap?.flagsOnly;
      const available = (flagsOnly && flags ? flags : candidate.caseIds).filter(id => complete || !audited.has(id));
      const visible = report.tiles ? available.slice(0, 4) : available;
      const checked = candidate.caseIds.filter(id => audited.has(id));
      const count = (verdict: string) => checked.filter(id =>
        session.records[id]?.feature?.verdict === verdict).length;
      return <details key={candidate.id} className="review-options" open={report.candidates.length === 1}>
        <summary>{candidate.title} · {candidate.caseIds.length} {report.tiles ? 'matching tiles' : 'tiles'} · {candidate.blocks}
          {report.tiles ? ' discovery' : ''} {candidate.blocks === 1 ? 'block' : 'blocks'}</summary>
        <div className="pad">
          <p><strong>Condition</strong> · {candidate.condition}</p>
          <p><strong>Check for</strong> · {candidate.discrepancy}</p>
          {flags && <p className="quiet">The detector flagged {flags.length} of {candidate.caseIds.length} matching tiles. Errors remain unverified.</p>}
          {candidate.comparison && <p className="quiet">Detector flags in matched pairs · {candidate.comparison.with}/{candidate.comparison.pairs} with this condition
            {' · '}{candidate.comparison.without}/{candidate.comparison.pairs} without it. Human confirmation pending.</p>}
          {report.tiles && candidateMap && <div className="review-line">
            <button type="button" aria-pressed={active && !flagsOnly}
              onClick={() => candidateMap.select(index)}>{active && !flagsOnly ? 'Clear selection' : 'Show matches on map'}</button>
            {flags && flags.length > 0 && <button type="button" aria-pressed={flagsOnly}
              onClick={() => candidateMap.select(index, flags)}>{flagsOnly ? 'Clear selection' : 'Flags only'}</button>}
          </div>}
          {visible.length > 0 && <div className="review-line">
            {visible.map(id => <button type="button" key={id} onClick={() => onSupport?.(id)}
              aria-label={'Inspect ' + id + ' on Autark'}>{id}</button>)}
          </div>}
          {complete && <p className="quiet">Audited here · {count('error')} issues · {count('match')} mapped correctly
            {' · '}{count('unclear') + count('unavailable')} unresolved. Counts include any issue on the feature.</p>}
        </div>
      </details>;
    })}
    {supportStatus && <p role="status" className="quiet">{supportStatus}</p>}
    <p className="quiet">{complete
      ? 'These checks describe the sample. Confirm elevated risk separately on fresh, matched blocks.'
      : 'The audit uses a separate sample. Case links stay hidden until the sample is complete. The graph pauses during the audit.'}</p>
  </>;
}
