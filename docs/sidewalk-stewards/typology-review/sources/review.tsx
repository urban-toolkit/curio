import {AgentCandidates, type AgentReport, type CandidateMap} from './AgentCandidates';
import React, {useLayoutEffect, useEffect, useRef, useState} from 'react';
import {centerReviewCase, useMapEvidence} from './mapEvidence';
import {ReviewCaseGrid} from './ReviewCaseGrid';
import {ReviewDiscovery} from './ReviewDiscovery';
import type {ReviewCandidate} from './ReviewDiscovery';
import {program, styles, useLocalImage} from './reviewEvidence';
import {describeMarks, ReviewFindingForm} from './ReviewFindingForm';
import {reviewArrow, useReviewMapKeyboard} from './reviewMapKeyboard';
import {downloadReview, emptyCase, emptySession, featureReasons, findingDiscrepancies, findingLocations,
  layerNames, readSession, readWindowSession, reviewSchema, reviewVerdict} from './typologySwipeRecords';
import type {DevelopmentPacket, EvidenceLayer, FeatureFinding, ReviewCase, ReviewLocation, ReviewMark, ReviewSession} from './typologySwipeRecords';

const visuals = {...layerNames, combined:'Mask + network'};
const featureStatus = {
  '':'To review', match:'Mapped correctly', error:'Mapping issue', unclear:'Unclear', unavailable:'Unavailable',
};
type MarkMode = ReviewLocation['kind'];
type ErrorDraft = {mode:MarkMode; marks:ReviewMark[]};
type StudioView = 'review' | 'candidates';
const noMarks: readonly ReviewMark[] = [];

function savedIssue(row: ReviewCase) {
  return row.feature?.verdict === 'error' ? row.feature : undefined;
}

function sameLockedReview(before: ReviewCase, after?: ReviewCase) {
  if (!after || before.lockedAt !== after.lockedAt) return false;
  if (before.feature?.verdict !== after.feature?.verdict) return false;
  const left = savedIssue(before), right = savedIssue(after);
  if (!left || !right) return true;
  return left.condition === right.condition && left.observation === right.observation
    && JSON.stringify([...findingDiscrepancies(left)].sort()) === JSON.stringify([...findingDiscrepancies(right)].sort())
    && JSON.stringify(findingLocations(left)) === JSON.stringify(findingLocations(right));
}

export function CombinedReview({packet,mapId,nodeId,mapPick,suspended = false,
  editorMode = false,onReturn,onCandidates,preparedCandidates,report,caseCount,onAudit,onSupport,supportStatus,candidateMap}: {
  packet: DevelopmentPacket; mapId: string;
  nodeId: string;
  mapPick?: {id:string};
  suspended?: boolean; onReturn?: () => void;
  editorMode?: boolean;
  onCandidates?: (candidates: readonly ReviewCandidate[] | null) => void;
  preparedCandidates?: React.ReactNode;
  report?: AgentReport | null;
  caseCount?: number;
  onAudit?: (active:boolean) => void;
  onSupport?: (id:string) => void;
  supportStatus?: string;
  candidateMap?: CandidateMap;
}) {
  const key = `curio-tile2net-feature-review-v2:${packet.packet}:${packet.baselineRunId}:${nodeId}`;
  const oldKey = `curio-tile2net-typology-review:${packet.packet}:${nodeId}`;
  const viewKey = key + ':studio-view';
  const [initial] = useState(() => {
    let session = emptySession(packet);
    let protectedStorage = false;
    let historyWarning = '';
    try {
      const saved = localStorage.getItem(key);
      if (saved !== null) session = readSession(JSON.parse(saved),packet);
      else {
        const earlier = localStorage.getItem(oldKey);
        if (earlier !== null) {
          try { session = readWindowSession(JSON.parse(earlier),packet); }
          catch { historyWarning = 'The earlier window review could not be read. Its browser copy is preserved.'; }
        }
      }
    } catch {
      protectedStorage = true;
    }
    return {session:{...session, reviewerId:session.reviewerId || `local-${crypto.randomUUID()}`}, protectedStorage, historyWarning};
  });
  const [state,setState] = useState<ReviewSession>(initial.session);
  const protectedStorage = initial.protectedStorage;
  const [studioView,setStudioView] = useState<StudioView>(() => {
    try {
      const saved = localStorage.getItem(viewKey);
      if (saved === 'review' || saved === 'candidates') return saved;
    } catch { /* Use the review progress as the default. */ }
    return report || packet.cases.every(id => initial.session.records[id]?.lockedAt) ? 'candidates' : 'review';
  });
  useLayoutEffect(() => {
    onAudit?.(Boolean(report && studioView === 'review'));
  }, [onAudit, report, studioView]);
  const [view,setView] = useState<EvidenceLayer>('combined');
  const [aerialFirst,setAerialFirst] = useState(false);
  const [draft,setDraft] = useState<ErrorDraft>();
  const flagging = Boolean(draft);
  const [undo,setUndo] = useState<{session:ReviewSession; view:EvidenceLayer}>();
  const [message,setMessage] = useState(initial.historyWarning);
  const [storageError,setStorageError] = useState(false);
  const [offset,setOffset] = useState(0);
  const upload = useRef<HTMLInputElement>(null);
  const reviewPanel = useRef<HTMLElement>(null);
  const wasSuspended = useRef(false);
  const swipe = useRef<{id:number;x:number;y:number} | undefined>(undefined);
  const since = useRef(Date.now());
  const elapsedBeforePause = useRef(0);
  const row = state.records[state.caseId] ?? emptyCase(state.caseId);
  const active = !editorMode && !suspended && (!report || studioView === 'review');
  const image = useLocalImage(row.id,view,active);
  const issue = savedIssue(row);
  const issueLocations = issue ? findingLocations(issue) : noMarks;
  const savedMarks = issueLocations.filter((location): location is ReviewMark => location.kind !== 'unclear');
  const marks = studioView === 'review' ? draft?.marks ?? savedMarks : savedMarks;
  const evidence = useMapEvidence({
    mapId, imageUrl:image?.url, caseId:row.id,
    tileId:packet.caseInfo[row.id].tileId,
    anchorPixel:packet.caseInfo[row.id].anchorPixel, view, active,
    markMode:studioView === 'review' && draft?.mode !== 'unclear' ? draft?.mode : undefined,
    marks,
    onLocate:mark => setDraft(current => current?.mode === mark.kind ? {...current, marks:[...current.marks,mark]} : current),
  });
  const count = Object.values(state.records).filter(item => item.lockedAt).length;
  const shown = view !== 'aerial';
  const error = active ? image?.error || evidence.error : undefined;
  const framingHint = active && evidence.ready && (!evidence.boundaryVisible || !evidence.anchorVisible)
    ? `${row.id} extends beyond the current map view. Use Fit ${row.id} to see the full review area.` : '';
  const caseVisible = evidence.ready && evidence.anchorVisible && !error;
  const canJudge = active && studioView === 'review' && !row.lockedAt && view === 'combined' && caseVisible;

  useEffect(() => {
    if (protectedStorage) return;
    try { localStorage.setItem(key,JSON.stringify(state)); } catch { setStorageError(true); }
  },[key,state,protectedStorage]);

  useEffect(() => {
    if (wasSuspended.current !== !active) {
      if (!active) elapsedBeforePause.current += Date.now() - since.current;
      else since.current = Date.now();
    }
    wasSuspended.current = !active;
  },[active]);

  function restartTimer() {
    since.current = Date.now();
    elapsedBeforePause.current = 0;
  }

  function focusReview() {
    // The panel stays mounted while its controls change or the next image loads.
    reviewPanel.current?.focus({preventScroll:true});
  }

  function markIssue() {
    if (canJudge) setDraft({mode:'point',marks:[]});
  }

  function setMarkMode(mode: MarkMode) {
    setDraft(current => !current || current.mode === mode ? current : {...current,mode});
  }

  function startView() {
    return aerialFirst ? 'aerial' : 'combined';
  }

  function navigate(id: string, fromCandidate = false) {
    if (id === row.id && !fromCandidate) return;
    setView(fromCandidate ? 'combined' : startView());
    setState({...state, caseId:id});
    setDraft(undefined);
    setMessage('');
    restartTimer();
    if (!fromCandidate) focusReview();
  }

  function inspectCase(id: string, fromCandidate = false) {
    centerReviewCase(mapId, packet.caseInfo[id].tileId);
    navigate(id, fromCandidate);
  }

  function changeStudioView(next: StudioView) {
    if (editorMode || studioView === next) return;
    onReturn?.();
    resetSwipe();
    setView(next === 'review' ? startView() : 'combined');
    if (next === 'review' && report) centerReviewCase(mapId, packet.caseInfo[row.id].tileId);
    setStudioView(next);
    try { localStorage.setItem(viewKey,next); } catch { /* Keep the selected view for this session. */ }
    restartTimer();
  }

  useEffect(() => {
    if (mapPick && active && studioView === 'review' && packet.cases.includes(mapPick.id)) navigate(mapPick.id);
  },[mapPick]);

  function toggleOverlay() {
    if (!shown && (!evidence.ready || error)) return;
    focusReview();
    if (shown) {
      setView('aerial');
      return;
    }
    setState(previous => ({
      ...previous, records:{...previous.records, [row.id]:{...row,overlaysSeen:true}},
    }));
    setView('combined');
  }

  function showCombined() {
    focusReview();
    setView('combined');
  }

  function commit(finding: FeatureFinding, retainMapFocus = false) {
    if (!active) return;
    const isIssue = finding.verdict === 'error';
    const unavailable = Boolean(error) && finding.verdict === 'unavailable';
    const ready = isIssue ? Boolean(draft && caseVisible) : canJudge;
    if (row.lockedAt || (!ready && !unavailable)) return;
    const updated: ReviewCase = {
      ...row, feature:finding, overlaysSeen:unavailable ? row.overlaysSeen : true, lockedAt:new Date().toISOString(),
      reviewSeconds:Math.min(86400,row.reviewSeconds + (elapsedBeforePause.current + Date.now() - since.current) / 1000),
    };
    const records = {...state.records,[row.id]:updated};
    const ix = packet.cases.indexOf(row.id);
    const next = [...packet.cases.slice(ix+1),...packet.cases.slice(0,ix)].find(id => !records[id]?.lockedAt);
    setUndo({session:state, view});
    if (next) {
      setView(startView());
      centerReviewCase(mapId, packet.caseInfo[next].tileId);
    }
    setState({...state,caseId:next ?? row.id,records,schema:reviewSchema(records)});
    setDraft(undefined);
    setMessage(next ? `${row.id} saved.` : `${row.id} saved. Review complete.`);
    restartTimer();
    if (!retainMapFocus) focusReview();
  }

  function judgeArrow(verdict: 'issue' | 'match', retainMapFocus = false) {
    if (!canJudge || flagging) return false;
    if (verdict === 'issue') markIssue();
    else commit({verdict:'match'}, retainMapFocus);
    return true;
  }
  useReviewMapKeyboard(mapId, active && studioView === 'review', verdict => judgeArrow(verdict, true));

  function undoLast() {
    if (!undo) return;
    centerReviewCase(mapId, packet.caseInfo[undo.session.caseId].tileId);
    setState(undo.session);
    setView(undo.view);
    setUndo(undefined);
    setDraft(undefined);
    setMessage('Last feature judgment undone.');
    restartTimer();
    focusReview();
  }

  function resetSwipe() {
    swipe.current = undefined;
    setOffset(0);
  }

  async function resume(file?: File) {
    if (!file) return;
    try {
      if (file.size > 2*1024*1024) throw Error('Choose a review JSON from this packet.');
      const next = readSession(JSON.parse(await file.text()),packet);
      const historicalOnly = !next.reviewerId && !!next.windowReview;
      if (!historicalOnly && Object.values(state.records).some(item => item.lockedAt &&
          (next.reviewerId !== state.reviewerId || !sameLockedReview(item,next.records[item.id])))) {
        throw Error('This file would replace a saved feature judgment.');
      }
      const historical = {...state.windowReview?.records};
      for (const [id, judgment] of Object.entries(next.windowReview?.records ?? {})) {
        if (historical[id] && JSON.stringify(historical[id]) !== JSON.stringify(judgment)) {
          throw Error('This file conflicts with an earlier whole-window judgment for ' + id + '.');
        }
        historical[id] = judgment;
      }
      const restored = historicalOnly ? {...state} : {...next};
      if (Object.keys(historical).length) {
        const earlierSources = [state.windowReview,next.windowReview].filter(source => source && Object.keys(source.records).length);
        const bound = earlierSources.every(source => source?.baselineRunId === packet.baselineRunId);
        restored.windowReview = {schema:'tile2net-typology-feature-review-v1',baselineRunId:bound ? packet.baselineRunId : null,records:historical};
      }
      setState(restored);
      setUndo(undefined);
      setDraft(undefined);
      setView(startView());
      setMessage(historicalOnly ? 'Earlier whole-window judgments loaded.' : 'Review resumed.');
      restartTimer();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Could not read the review file.');
    }
  }

  const earlier = state.windowReview?.records[row.id];
  return <section className={`${program} nodrag nopan nowheel`} aria-label="Sidewalk Typology Studio">
    <style>{styles}</style>
    <div className="studio-batch review-line review-header">
      <strong>{report ? 'Pattern discovery' : 'Development review'}</strong>
      <div className="studio-progress">
        <strong aria-live="polite">{count} / {packet.cases.length} {report ? 'audited' : 'reviewed'}</strong>
        <progress value={count} max={packet.cases.length} aria-label="Feature review progress"/>
      </div>
    </div>
    <div className="studio-views" role="group" aria-label="Typology Studio views">
      <button type="button" aria-pressed={studioView === 'review'}
        onClick={() => changeStudioView('review')}>{report ? 'Audit sample' : 'Review cases'}</button>
      <button type="button" aria-pressed={studioView === 'candidates'}
        onClick={() => changeStudioView('candidates')}>Candidate types</button>
    </div>
    <section ref={reviewPanel} tabIndex={0} hidden={studioView !== 'review'}
      aria-label="Combined Tile2Net review" onKeyDown={e => {
        const verdict = reviewArrow(e.nativeEvent);
        if (verdict && judgeArrow(verdict)) {
          e.preventDefault();
          e.stopPropagation();
        }
      }}>
      <div className="review-body">
        <div className="review-line review-header">
          <div className="review-line"><strong className="case-id">{row.id}</strong>
            <span className="review-state">{flagging ? 'Error review' : featureStatus[reviewVerdict(row)]}</span>
          </div>
          <div className="review-line">
            <button type="button" className={framingHint ? 'primary' : undefined}
              onClick={() => centerReviewCase(mapId, packet.caseInfo[row.id].tileId)}>Fit {row.id}</button>
            <button type="button" className={shown ? undefined : 'primary'}
              disabled={!shown && (!evidence.ready || Boolean(error))} aria-pressed={shown} onClick={toggleOverlay}>{shown ? 'Hide overlays' : 'Show overlays'}</button>
          </div>
        </div>
        {shown && <div className="review-line evidence-layers" aria-label="Autark evidence layers">
          <label><input type="checkbox" checked={view !== 'network'} onChange={event => {
            if (view === 'mask' && !event.target.checked) focusReview();
            setView(event.target.checked ? 'combined' : view === 'mask' ? 'aerial' : 'network');
          }} />
            <span className="evidence-key mask" aria-hidden="true" /> Tile2Net mask
          </label>
          <label><input type="checkbox" checked={view !== 'mask'} onChange={event => {
            if (view === 'network' && !event.target.checked) focusReview();
            setView(event.target.checked ? 'combined' : view === 'network' ? 'aerial' : 'mask');
          }} />
            <span className="evidence-key network" aria-hidden="true" /> Saved network
          </label>
          <span><span className="evidence-key review-boundary" aria-hidden="true" /> Review area</span>
        </div>}
        {row.lockedAt ? <div className="cue locked" aria-label="Locked feature judgment">
          <strong>{featureStatus[reviewVerdict(row)]}{issue
            ? ` · ${findingDiscrepancies(issue).map(reason => featureReasons[reason].label).join(' + ')}` : ''}</strong>
          {issue && <>
            <p className="quiet">{issue.observation}</p>
            <p className="quiet">Condition · {issue.condition}</p>
            <p className="quiet">{savedMarks.length
              ? <><span className="evidence-key issue-mark" aria-hidden="true" /> Issue mark · {describeMarks(savedMarks)}</>
              : 'Location unclear'}</p>
          </>}

        </div> : draft ? <ReviewFindingForm key={row.id} markMode={draft.mode} marks={draft.marks}
          onUndoMark={() => setDraft(current => current && {...current,marks:current.marks.slice(0,-1)})}
          onModeChange={setMarkMode} disabled={!active || !caseVisible}
          onCancel={() => { setDraft(undefined); focusReview(); }} onCommit={commit} /> : <>
          <div className="cue" aria-label="Swipe left if there is a mapping issue or right if the feature is mapped correctly"
            data-swipe-ready={canJudge} data-dragging={offset !== 0} data-swipe={offset > 10 ? 'right' : offset < -10 ? 'left' : undefined}
            style={{transform:`translateX(${offset}px)`}} onPointerDown={e => {
              if (!canJudge || !e.isPrimary || e.button !== 0) return;
              focusReview();
              swipe.current = {id:e.pointerId,x:e.clientX,y:e.clientY};
              e.currentTarget.setPointerCapture(e.pointerId);
            }} onPointerMove={e => {
              const start = swipe.current;
              if (start?.id !== e.pointerId) return;
              const dx = e.clientX - start.x, dy = e.clientY - start.y;
              setOffset(Math.abs(dx) > Math.abs(dy) ? Math.max(-24,Math.min(24,dx*.35)) : 0);
            }} onPointerUp={e => {
              const start = swipe.current;
              resetSwipe();
              if (start?.id !== e.pointerId || !canJudge) return;
              const dx = e.clientX - start.x;
              if (Math.abs(dx) < 50 || Math.abs(dx) < 1.4 * Math.abs(e.clientY - start.y)) return;
              if (dx > 0) commit({verdict:'match'});
              else markIssue();
            }} onPointerCancel={resetSwipe} onLostPointerCapture={resetSwipe}>
            <div className="review-line review-header">
              <h3>{!shown ? 'Inspect the aerial in Autark' : view !== 'combined' ? 'Compare both outputs' : 'Is this feature mapped correctly?'}</h3>
              {canJudge && <span aria-hidden="true" className="quiet">{offset > 10 ? 'Mapped correctly →' : offset < -10 ? '← Mapping issue' : '← / →'}</span>}
            </div>
          </div>
          {view === 'combined' && <div className="decision-actions" aria-label="Feature judgment">
            <button type="button" className="flag" aria-keyshortcuts="ArrowLeft" disabled={!canJudge} onClick={markIssue}>← Mapping issue</button>
            <button type="button" disabled={!canJudge} onClick={() => commit({verdict:'unclear'})}>Unclear</button>
            <button type="button" className="match" aria-keyshortcuts="ArrowRight" disabled={!canJudge} onClick={() => commit({verdict:'match'})}>Looks right →</button>
          </div>}
          {shown && view !== 'combined' && <div className="review-line">
            <button className="primary" type="button" onClick={showCombined}>Show both outputs</button>
          </div>}
        </>}
        {(!flagging || error || framingHint || (active && !caseVisible)) && <p className={error || framingHint ? 'warning' : 'quiet'} role="status">
          {error || framingHint || (evidence.ready || editorMode
            ? canJudge ? 'Swipe or use ← / → in this node or on the Autark map.'
              : shown ? `${visuals[view]} on Autark · Judge inside the green area.` : 'Review the walking feature nearest the yellow crosshair.'
            : 'Loading tile evidence on Autark…')}
        </p>}
        {error && !row.lockedAt && <div className="review-line">
          <button type="button" onClick={() => commit({verdict:'unavailable'})}>Record unavailable</button>
        </div>}
        {!flagging && <ReviewCaseGrid cases={packet.cases} activeId={row.id} records={state.records} onSelect={id => inspectCase(id)} hideProgress
          onUndo={undoLast} canUndo={Boolean(undo)} />}
        {((!flagging && message) || storageError || protectedStorage) && <p className="quiet" role="status">
          {[!flagging ? message : '', protectedStorage
            ? 'The existing review could not be opened. It remains in local storage. Export new judgments to keep them.'
            : storageError ? 'Local storage is unavailable. Export to keep your work.' : ''].filter(Boolean).join(' ')}
        </p>}
        {!flagging && earlier && <details className="review-options">
          <summary>Earlier whole-window judgment · {row.id}</summary>
          <div className="pad">
            <strong>{featureStatus[earlier.verdict]}</strong>
            {earlier.verdict === 'error' && <p>{featureReasons[earlier.discrepancy].label} · {earlier.condition}<br/>{earlier.observation}</p>}
            <p className="quiet">Recorded {earlier.savedAt} for the whole window. The feature at the anchor has its own judgment.</p>
            {!state.windowReview?.baselineRunId && <p className="quiet">The earlier browser review identified the packet only.</p>}
          </div>
        </details>}
        {!flagging && <details className="review-options">
          <summary className="quiet">Review options</summary>
          <div className="pad">
            <label className="quiet"><input type="checkbox" checked={aerialFirst}
              onChange={event => setAerialFirst(event.target.checked)} /> Start each new case with aerial only</label>
            <div className="review-line">
              <button type="button" onClick={() => downloadReview(state,packet)}>Export review</button>
              <button type="button" disabled={flagging} onClick={() => upload.current?.click()}>Resume from file</button>
              <input ref={upload} type="file" hidden accept=".json,application/json" onChange={event => {
                const file = event.target.files?.[0];
                event.currentTarget.value = '';
                void resume(file);
              }}/>
            </div>
          </div>
        </details>}
      </div>
    </section>
    <div className="review-body" hidden={studioView !== 'candidates'} aria-label="Candidate types">
      {report ? (studioView === 'candidates' && <AgentCandidates report={report}
        caseCount={caseCount ?? packet.cases.length} session={state} onAudit={() => changeStudioView('review')}
        onSupport={onSupport} supportStatus={supportStatus} candidateMap={candidateMap}/>) : <>
      {count !== packet.cases.length && <p className="quiet">Finish reviewing the development cases to run the local agent.</p>}
      <ReviewDiscovery session={state} packet={packet} storageKey={key} onCandidates={onCandidates} activeCaseId={suspended ? undefined : row.id}
        onCase={editorMode ? undefined : id => {onReturn?.(); inspectCase(id,true);}}/>
      {preparedCandidates}
      <details className="review-options">
        <summary>Agent settings</summary>
        <div className="pad">
          <p className="quiet">Sidewalk Typology Reviewer · Gemma 4 E2B · Local</p>
          <p className="quiet">At least two cases with the same recorded condition and discrepancy.</p>
        </div>
      </details>
      </>}
    </div>
  </section>;
}
