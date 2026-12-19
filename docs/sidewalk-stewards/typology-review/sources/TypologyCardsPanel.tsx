import React, { useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import type { EvidenceLayer } from './typologySwipeRecords';
import { sidewalkNodeStyles as ui } from './sidewalkNodeStyles';

interface Evidence {
  caseId: string;
  reason: string;
}

export interface TypologyCard {
  id: string;
  title: string;
  definition: string;
  include: string;
  exclude: string;
  examples: Evidence[];
  counterexamples: Evidence[];
  limits: string;
  condition?: string;
  errorTest?: string;
  diagnostic?: string;
}

export interface TypologyCardDecision {
  verdict: 'keep' | 'revise' | 'set-aside';
  note: string;
  savedAt: string;
}

const viewLabels: Record<EvidenceLayer, string> = {
  aerial: 'Aerial', mask: 'Saved mask', network: 'Saved network', combined: 'Mask and network',
};
type Plan = { action: 'confirm' | 'revise' | 'aside'; note: string };
type Plans = Record<string, Plan>;

interface Props {
  cards: readonly TypologyCard[];
  cases: readonly { id: string }[];
  selectedId: string | null;
  decisions: Record<string, TypologyCardDecision>;
  mapStatus: string;
  onOpenChange: (open: boolean) => void;
  onSelectCase?: (caseId: string, centerOnMap: boolean) => void;
  view?: EvidenceLayer;
  onViewChange?: (view: EvidenceLayer) => void;
  onClearCase?: () => void;
  reviewKey?: string;
  open?: boolean;
}

const planLabels = { confirm: 'Queued locally', revise: 'Needs revision', aside: 'Set aside' };
const legacyLabels = { keep: 'Kept', revise: 'Needs revision', 'set-aside': 'Set aside' };
const box: CSSProperties = {
  padding: '8px 9px', border: '1px solid var(--curio-border)',
  background: 'var(--curio-card-bg)', borderRadius: 'var(--curio-radius-sm)',
};
const grid: CSSProperties = { display: 'grid', gap: 7 };
const line: CSSProperties = { display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 5 };
const heading: CSSProperties = { margin: 0, fontSize: 'var(--curio-font-size-sm)', fontWeight: 650 };
const button: CSSProperties = { ...ui.secondaryButton, minHeight: 28 };
const selectedButton: CSSProperties = {
  ...button, color: 'var(--curio-text-on-dark)',
  background: 'var(--curio-top-bar-bg)', border: '1px solid var(--curio-top-bar-bg)',
};
const primary: CSSProperties = { ...ui.primaryButton, minHeight: 28, borderRadius: 'var(--curio-radius-sm)' };
const detailRow: CSSProperties = { display: 'grid', gridTemplateColumns: '51px minmax(0, 1fr)', alignItems: 'baseline', gap: 6 };

function readPlans(key: string | undefined): Plans {
  if (!key) return {};
  try {
    const raw = JSON.parse(localStorage.getItem(key) ?? '{}');
    return Object.fromEntries(Object.entries(raw).filter(([, value]) => {
      const plan = value as Partial<Plan> | null;
      return plan && typeof plan.note === 'string' && plan.note.length <= 360
        && (plan.action === 'confirm' || plan.action === 'revise' || plan.action === 'aside');
    })) as Plans;
  } catch { return {}; }
}

function CaseChips({ rows, kind, selectedId, available, onSelect }: {
  rows: readonly Evidence[];
  kind: 'candidate' | 'comparison';
  selectedId: string | null;
  available: Set<string>;
  onSelect?: (id: string) => void;
}) {
  const group = kind === 'comparison' ? 'comparison' : 'candidate';
  const label = `${rows.length} ${group} ${rows.length === 1 ? 'window' : 'windows'}`;
  return <div style={line}>
    <span style={{ ...ui.helper, minWidth: 146 }}>{label}</span>
    {rows.length > 0 && <div style={line}>
      {rows.map(({ caseId }) => {
        const hasEvidence = available.has(caseId);
        const disabled = !hasEvidence || !onSelect;
        return <button key={caseId} type="button" disabled={disabled}
          title={!hasEvidence ? 'Saved map evidence unavailable' : !onSelect ? 'Close the Map Editor tool to inspect this case.' : undefined}
          aria-label={`Show ${caseId} · ${kind}${hasEvidence ? '' : ' · map evidence unavailable'}`}
          aria-pressed={selectedId === caseId} onClick={() => onSelect?.(caseId)}
          style={selectedId === caseId ? selectedButton : { ...button, opacity: disabled ? 0.55 : 1 }}>
          {caseId}
        </button>;
      })}
    </div>}
  </div>;
}

function CandidatePanel({ cards, cases, selectedId, decisions, mapStatus, onOpenChange, onSelectCase,
  view, onViewChange, onClearCase, reviewKey, open }: Props) {
  const key = reviewKey ? `curio-chicago-west-loop-candidate-plans-v1-${reviewKey}` : undefined;
  const [plans, setPlans] = useState(() => readPlans(key));
  const [cardId, setCardId] = useState(cards[0]?.id);
  const [draft, setDraft] = useState<string | null>(null);
  const [storageWarning, setStorageWarning] = useState('');
  const lastOpen = useRef(false);
  const card = cards.find(item => item.id === cardId) ?? cards[0];
  const available = new Set(cases.map(item => item.id));
  const plan = card && plans[card.id];
  const earlier = card && decisions[card.id];
  const observation = card && [...card.examples, ...card.counterexamples].find(row => row.caseId === selectedId);
  const inspectCase = onSelectCase && ((id: string) => onSelectCase(id, true));

  function startPreview(candidate: TypologyCard | undefined) {
    onViewChange?.('combined');
    const first = candidate && [...candidate.examples, ...candidate.counterexamples]
      .find(example => available.has(example.caseId));
    if (first) onSelectCase?.(first.caseId, false);
    else onClearCase?.();
  }

  function chooseCandidate(candidate: TypologyCard) {
    if (candidate.id === card?.id) return;
    setCardId(candidate.id);
    setDraft(null);
    startPreview(candidate);
  }

  function savePlan(next: Plan | null) {
    if (!card) return;
    const updated = { ...plans };
    if (next) updated[card.id] = next;
    else delete updated[card.id];
    setPlans(updated);
    setDraft(null);
    if (key) {
      try {
        localStorage.setItem(key, JSON.stringify(updated));
        setStorageWarning('');
      } catch { setStorageWarning('The plan will last for this session. Browser storage is unavailable.'); }
    } else setStorageWarning('The plan will last for this session.');
  }

  return (
    <details open={open} className="nodrag nopan nowheel" style={{ ...ui.panel, padding: 0 }} onToggle={event => {
      if (event.target !== event.currentTarget) return;
      const next = event.currentTarget.open;
      if (next === lastOpen.current) return;
      lastOpen.current = next;
      onOpenChange(next);
      if (next) startPreview(card);
      else setDraft(null);
    }}>
      <summary style={{ padding: '7px 10px', fontWeight: 650, cursor: 'pointer' }}>
        Prepared hypotheses · {cards.length}
      </summary>
      <div style={{ ...grid, padding: '0 8px 8px' }}>
        {!card && <p style={ui.helper}>There are no candidate types in this review packet.</p>}
        {card && <>
          <div role="group" aria-label="Candidate types" style={grid}>
            {cards.map(item => {
              const active = item.id === card.id;
              const status = plans[item.id];
              const [name, error] = item.title.split(' · ', 2);
              return <button key={item.id} type="button" aria-pressed={active}
                style={{
                  ...box, ...line, textAlign: 'left', justifyContent: 'space-between', cursor: 'pointer',
                  minHeight: 36, fontFamily: 'inherit', color: 'var(--curio-text-primary)',
                  border: active ? '1px solid var(--curio-text-primary)' : '1px solid var(--curio-border)',
                }} onClick={() => chooseCandidate(item)}>
                <span style={{ display: 'grid', gap: 1 }}>
                  <strong>{name}</strong>
                  {error && <span style={ui.helper}>{error}</span>}
                </span>
                <span style={{ ...ui.helper, fontWeight: 600 }}>{status ? planLabels[status.action] : 'Provisional'}</span>
              </button>;
            })}
          </div>
          <article aria-label={card.title} style={{ ...box, ...grid }}>
            <dl aria-label="Candidate definition" style={{ ...grid, margin: 0, gap: 5 }}>
              <div style={detailRow}><dt><strong>Look for</strong></dt><dd style={{ margin: 0 }}>{card.condition ?? card.include}</dd></div>
              <div style={detailRow}><dt><strong>Check</strong></dt><dd style={{ margin: 0 }}>{card.errorTest ?? card.definition}</dd></div>
            </dl>
            <section aria-label="Compare selected examples" style={{ ...grid, padding: '6px 0', borderTop: '1px solid var(--curio-border)' }}>
              <div style={{ ...line, justifyContent: 'space-between' }}>
                <h3 style={heading}>Compare examples</h3>
                <span style={ui.helper}>Local pilot</span>
              </div>
              <CaseChips rows={card.examples} kind="candidate" available={available} selectedId={selectedId} onSelect={inspectCase} />
              <CaseChips rows={card.counterexamples} kind="comparison" available={available} selectedId={selectedId} onSelect={inspectCase} />
              {observation && <p style={{ ...ui.helper, color: 'var(--curio-text-primary)' }}>
                <strong>{observation.caseId}</strong> · {observation.reason}
              </p>}
              {onViewChange && <div role="group" aria-label="Autark evidence view" style={line}>
                {(['aerial', 'mask', 'network', 'combined'] as const).map(item =>
                  <button key={item} type="button" aria-pressed={(view ?? 'combined') === item}
                    disabled={!observation} style={(view ?? 'combined') === item ? selectedButton : button}
                    onClick={() => onViewChange(item)}>{viewLabels[item]}</button>)}
              </div>}
              {![...card.examples, ...card.counterexamples].some(example => available.has(example.caseId))
                ? <p style={ui.helper}>Saved map evidence is unavailable for these cases.</p>
                : mapStatus && <p role="status" style={ui.helper}>{mapStatus}</p>}
            </section>
            <details style={{ padding: '4px 0' }}>
              <summary style={{ cursor: 'pointer', fontWeight: 600 }}>Definition details</summary>
              <div style={{ ...grid, marginTop: 5 }}>
                {[
                  ['Include', card.include],
                  ['Exclude', card.exclude],
                  ['Diagnostic', card.diagnostic],
                  ['Evidence limits', card.limits],
                ].map(([label, value]) => value && <p key={label} style={ui.helper}><strong>{label}</strong> · {value}</p>)}
                <p style={ui.helper}>
                  These windows illustrate a proposed mechanism. Test it on independently reviewed sites with and without the condition. Citywide risk is unestimated.
                </p>
              </div>
            </details>
            <section aria-label="Candidate review plan" style={{ ...grid, paddingTop: 6, borderTop: '1px solid var(--curio-border)' }}>
              <strong>Matched comparison pending</strong>
              {draft === null ? (
                <div style={line}>
                  <button type="button" style={primary} aria-pressed={plan?.action === 'confirm'}
                    disabled={plan?.action === 'confirm'} onClick={() => savePlan({ action: 'confirm', note: '' })}>
                    {plan?.action === 'confirm' ? 'Queued locally' : 'Send to confirmation'}
                  </button>
                  <button type="button" style={button} onClick={() => setDraft(plan?.action === 'revise' ? plan.note : '')}>Revise</button>
                  <button type="button" style={button} aria-pressed={plan?.action === 'aside'}
                    disabled={plan?.action === 'aside'} onClick={() => savePlan({ action: 'aside', note: '' })}>Set aside</button>
                  {plan && <button type="button" style={button} onClick={() => savePlan(null)}>Clear plan</button>}
                </div>
              ) : (
                <form style={grid} onSubmit={event => {
                  event.preventDefault();
                  if (draft.trim()) savePlan({ action: 'revise', note: draft.trim() });
                }}>
                  <label style={ui.field}>Revision note
                    <textarea rows={2} maxLength={360} style={{ ...ui.input, resize: 'vertical' }}
                      value={draft} onChange={event => setDraft(event.currentTarget.value)} />
                  </label>
                  <div style={line}>
                    <button type="submit" style={primary} disabled={!draft.trim()}>Save note</button>
                    <button type="button" style={button} onClick={() => setDraft(null)}>Cancel</button>
                  </div>
                </form>
              )}
              <p role="status" style={ui.helper}>
                {plan?.action === 'confirm' ? 'Added to the local confirmation plan.' :
                  plan?.action === 'revise' ? `Revision note · ${plan.note}` :
                  plan?.action === 'aside' ? 'Set aside in the local review plan.' :
                  'Actions update the local review plan.'}
              </p>
              {storageWarning && <p role="status" style={ui.warning}>{storageWarning}</p>}
            </section>
            {earlier && <details>
              <summary style={{ cursor: 'pointer' }}>Saved type annotation</summary>
              <p style={ui.helper}>{legacyLabels[earlier.verdict]}{earlier.note && ` · ${earlier.note}`}</p>
            </details>}
          </article>
        </>}
      </div>
    </details>
  );
}

export function TypologyCardsPanel(props: Props) {
  return <CandidatePanel key={props.reviewKey} {...props} />;
}
