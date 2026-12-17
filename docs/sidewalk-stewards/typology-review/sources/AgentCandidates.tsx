import React from 'react';
import type {ReviewSession} from './typologySwipeRecords';

export interface AgentReport {
  runId: string;
  digest: string;
  status: string;
  auditIds: string[];
  candidates: {
    id: string;
    title: string;
    condition: string;
    discrepancy: string;
    caseIds: string[];
    blocks: number;
    comparison?: {with: number; without: number; pairs: number};
  }[];
}

/** The candidate list remains frozen while a separate sample is audited. */
export function AgentCandidates({report, caseCount, session, onAudit, onSupport, supportStatus}: {
  report: AgentReport;
  caseCount: number;
  session: ReviewSession;
  onAudit: () => void;
  onSupport?: (id: string) => void;
  supportStatus?: string;
}) {
  const saved = report.auditIds.filter(id => session.records[id]?.lockedAt);
  const complete = saved.length === report.auditIds.length;
  const audited = new Set(report.auditIds);
  return <>
    <div className="cue">
      <div className="review-line review-header">
        <strong>{caseCount} measured · {report.candidates.length} proposed</strong>
        <button type="button" className="primary audit-action" onClick={onAudit}>
          {complete ? 'Inspect audit' : saved.length ? 'Resume audit' : 'Start audit'}
        </button>
      </div>
      <p className="quiet">{report.status}</p>
      <p className="quiet">Each type pairs an urban condition with a possible mapping issue. A tile may support several types.</p>
    </div>
    {!report.candidates.length && <p>No recurring pattern met the discovery rule.</p>}
    {report.candidates.map(candidate => {
      const visible = candidate.caseIds.filter(id => complete || !audited.has(id));
      const checked = candidate.caseIds.filter(id => audited.has(id));
      const count = (verdict: string) => checked.filter(id =>
        session.records[id]?.feature?.verdict === verdict).length;
      return <details key={candidate.id} className="review-options" open={report.candidates.length === 1}>
        <summary>{candidate.title} · {candidate.caseIds.length} tiles · {candidate.blocks} {candidate.blocks === 1 ? 'block' : 'blocks'}</summary>
        <div className="pad">
          <p><strong>Condition</strong> · {candidate.condition}</p>
          <p><strong>Check for</strong> · {candidate.discrepancy}</p>
          {candidate.comparison && <p className="quiet">Detector flags in matched pairs · {candidate.comparison.with}/{candidate.comparison.pairs} with this condition
            {' · '}{candidate.comparison.without}/{candidate.comparison.pairs} without it. Human confirmation pending.</p>}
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
      : 'Audit case links stay hidden until the sample is complete. The graph pauses during the audit.'}</p>
  </>;
}
