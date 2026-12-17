import React, {useEffect, useState} from 'react';
import {featureReasons, findingDiscrepancies} from './typologySwipeRecords';
import type {DevelopmentPacket, FeatureDiscrepancy, ReviewSession} from './typologySwipeRecords';

export type ReviewCandidate = {
  title: string;
  condition: string;
  discrepancy: FeatureDiscrepancy;
  supportCaseIds: string[];
};
type Report = {
  schema: 'sidewalk-review-discovery-v1';
  inputHash: string;
  agent: 'agent.local.sidewalk-typology-reviewer';
  agentVersion: string;
  model: string;
  candidates: ReviewCandidate[];
};
type SavedReport = {input: string; report: Report};
type ConfirmationQueue = {reportSignature: string; candidates: string[]};

const candidateKey = (candidate: ReviewCandidate) => JSON.stringify([
  candidate.discrepancy, candidate.condition, [...candidate.supportCaseIds].sort(),
]);

function reviewInput(session: ReviewSession, packet: DevelopmentPacket) {
  const records = packet.cases.flatMap(caseId => {
    const row = session.records[caseId];
    const feature = row?.lockedAt ? row.feature : undefined;
    if (!feature) return [];
    const basic = {caseId, verdict: feature.verdict};
    if (feature.verdict !== 'error') return [basic];
    const discrepancies = findingDiscrepancies(feature);
    const reasons = discrepancies.length === 1 ? {discrepancy: discrepancies[0]}
      : {discrepancies: [...discrepancies].sort()};
    return [{...basic, ...reasons, condition: feature.condition, observation: feature.observation}];
  });
  const input = JSON.stringify({phase: 'discovery', packet: packet.packet, baselineRunId: packet.baselineRunId, records});
  return {input, count: records.length, issues: records.filter(row => row.verdict === 'error').length,
    matches: records.filter(row => row.verdict === 'match').length};
}

function readSavedReport(key: string): SavedReport | undefined {
  try {
    const result = JSON.parse(localStorage.getItem(key) ?? 'null');
    if (typeof result?.input === 'string' && result.report?.schema === 'sidewalk-review-discovery-v1'
        && Array.isArray(result.report.candidates)) return result;
  } catch {
    return undefined;
  }
}

function readQueue(key: string): ConfirmationQueue | undefined {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null');
    if (typeof saved?.reportSignature === 'string' && Array.isArray(saved.candidates)
        && saved.candidates.every((value: unknown) => typeof value === 'string')) return saved;
  } catch {
    return undefined;
  }
}

async function runLocalDiscovery(input: string): Promise<Report> {
  let response: Response;
  try {
    response = await fetch('http://127.0.0.1:8681/discover', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: input, credentials: 'omit',
      signal: AbortSignal.timeout(215000),
    });
  } catch {
    throw Error('Could not reach the Sidewalk Typology Reviewer on this Mac. Check that the local service is running.');
  }
  const report = await response.json();
  if (!response.ok) throw Error(typeof report.error === 'string' ? report.error : 'Local discovery failed.');
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(input));
  const hash = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
  if (report.schema !== 'sidewalk-review-discovery-v1' || report.agent !== 'agent.local.sidewalk-typology-reviewer'
      || report.inputHash !== hash || !Array.isArray(report.candidates)) {
    throw Error('The result does not match the submitted review.');
  }
  return report;
}

/** Discover candidates from the completed human review and link them to the saved map cases. */
export function ReviewDiscovery({session, packet, storageKey, onCase, onCandidates, activeCaseId}: {
  session: ReviewSession;
  packet: DevelopmentPacket;
  storageKey: string;
  onCase?: (id: string) => void;
  onCandidates?: (candidates: readonly ReviewCandidate[] | null) => void;
  activeCaseId?: string;
}) {
  const key = storageKey + ':local-discovery-v1';
  const queueKey = key + ':confirmation-v1';
  const [saved, setSaved] = useState(() => readSavedReport(key));
  const [queue, setQueue] = useState(() => readQueue(queueKey));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const {input, count, issues, matches} = reviewInput(session, packet);
  const complete = count === packet.cases.length;
  const report = complete && saved?.input === input ? saved.report : undefined;
  const candidates = report?.candidates ?? null;
  useEffect(() => {onCandidates?.(candidates);}, [candidates, onCandidates]);
  const signature = report ? JSON.stringify(report) : undefined;
  const queued = signature && queue?.reportSignature === signature ? queue.candidates : [];

  function toggleConfirmation(candidate: ReviewCandidate) {
    if (!signature) return;
    const id = candidateKey(candidate);
    const latest = readQueue(queueKey);
    const previous = latest?.reportSignature === signature ? latest.candidates : queued;
    const next: ConfirmationQueue = {reportSignature: signature, candidates: previous.includes(id)
      ? previous.filter(candidateId => candidateId !== id) : [...previous, id]};
    setQueue(next);
    try {
      localStorage.setItem(queueKey, JSON.stringify(next));
      setError('');
    } catch {
      setError('The browser could not save the confirmation queue for next time.');
    }
  }

  async function discover() {
    setBusy(true);
    setError('');
    try {
      const result = await runLocalDiscovery(input);
      const snapshot = {input, report: result};
      setSaved(snapshot);
      try {
        localStorage.setItem(key, JSON.stringify(snapshot));
      } catch {
        setError('The candidates are available below. The browser could not save them for next time.');
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  if (!complete) return null;
  return <section aria-label="Candidates from development" className="candidate-results">
    <div className="pad">
      <div className="review-line">
        <strong>Candidates from development</strong>
        <button type="button" className="primary" disabled={busy} onClick={() => void discover()}>
          {busy ? 'Running locally…' : report ? 'Run again' : 'Run local agent'}
        </button>
      </div>
      <p className="quiet">{count} reviewed · {issues} mapping issues · {matches} mapped correctly</p>
      {busy && <p role="status" className="quiet">The Sidewalk Typology Reviewer is analyzing your saved judgments on this Mac.</p>}
      {error && <p role="alert" className="warning">{error}</p>}
      {saved && !report && <p role="status" className="quiet">The review changed. Run the agent again to update the candidates.</p>}
      {report && <div aria-label="Local discovery result">
        <p className="quiet">{report.candidates.length} provisional {report.candidates.length === 1 ? 'candidate' : 'candidates'} · {report.model}</p>
        {report.candidates.length === 0 && <p>No recurring condition and error pair met the two-case evidence rule.</p>}
        {report.candidates.map(candidate => {
          const id = candidateKey(candidate);
          const inQueue = queued.includes(id);
          return <details key={id} open={report.candidates.length === 1}>
            <summary><strong>{candidate.title}</strong> · {candidate.supportCaseIds.length} cases</summary>
            <div className="pad">
              <p role="status" className="quiet">{inQueue ? 'Saved for follow-up' : 'Provisional'}</p>
              <p>{candidate.condition} · {featureReasons[candidate.discrepancy].label}</p>
              <div className="review-line" aria-label="Supporting review cases">
                {candidate.supportCaseIds.map(caseId => <button type="button" key={caseId}
                  aria-label={'Inspect supporting case ' + caseId} aria-pressed={caseId === activeCaseId}
                  disabled={!onCase} title={!onCase ? 'Switch the map to Review to inspect this case.' : undefined}
                  onClick={() => onCase?.(caseId)}>{caseId}</button>)}
              </div>
              <button type="button" aria-pressed={inQueue} onClick={() => toggleConfirmation(candidate)}>
                {inQueue ? 'Remove from follow-up' : 'Save for follow-up'}
              </button>
            </div>
          </details>;
        })}
      </div>}
    </div>
  </section>;
}
