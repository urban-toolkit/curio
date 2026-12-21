import React from "react";

import type {
  AgentReportCheck,
  AgentReportFinding,
  AgentReportNodeChecks,
  AgentReportPart,
  AgentReportTry,
} from "../../../services/agents";
import { othersCaption, PICTURE_GONE, pictureAlt, useAskersPicture } from "./AgentPictureCard";
import styles from "./AgentReportCard.module.css";

/** What the chip under a report's reply sends in the same chat. */
export const RUN_THE_CHECKS_AGAIN = "Run the checks again";

/** The line under the values tried. */
export function triesFootnote(now: string | null): string {
  const kept = "Tries ran on the server with the values laid over the current ones. Nothing was kept";
  return now === null ? `${kept}, and each control still reads its value.` : `${kept}, and the control still reads ${now}.`;
}

/** What a check whose failing rows the card leaves out says in their place. */
export function rowsLeftOutWords(asker: string): string {
  return `The rows are left out: they are ${asker}'s own results, and everyone in this dataflow sees this chat.`;
}

/** What a node the report could not check says. */
export function statusWords(status: string): string {
  if (status === "browser-only") return "It runs only in a browser, so nothing was checked.";
  if (status === "no-output") return "It has no output yet, so nothing was checked.";
  return "Nothing was checked.";
}

/** A value tried as its row reads it: a number with its thousands, a list's
 * items, and the control's units after it. */
export function valueWords(value: unknown, units?: string): string {
  const text =
    typeof value === "number"
      ? value.toLocaleString("en-US")
      : Array.isArray(value)
        ? value.map((one) => valueWords(one)).join(", ")
        : typeof value === "string"
          ? value
          : value === null || value === undefined
            ? ""
            : JSON.stringify(value);
  return units ? `${text} ${units}` : text;
}

function rowsWords(count: number): string {
  return `${count.toLocaleString("en-US")} ${count === 1 ? "row" : "rows"}`;
}

/** The words a verdict starts with, as the evaluation skill has the model
 * write them, the longer before the shorter. */
const VERDICT_WORDS = ["Mostly right", "Not right", "Right"];
/** One of the verdict words at the start of a verdict, a word of its own. */
const LEADING_WORD = new RegExp(String.raw`^\s*(${VERDICT_WORDS.join("|")})(?![A-Za-z0-9_])`, "i");
/** A count of findings as a verdict may write it, such as "2 problems", whose
 * number is a word of its own. */
const FINDINGS_COUNT = String.raw`\b(?:\d+|no|one|two|three|four|five|six|seven|eight)\s+(?:problems?|gaps?)\b`;
/** The two dashes a verdict may write before its counts (U+2013, U+2014). */
const DASHES = String.fromCharCode(0x2013, 0x2014);
/** The counts a verdict ends with, such as ": 2 problems, 1 gap", after a
 * colon, a comma, a parenthesis, a hyphen or a dash. */
const TRAILING_COUNTS = new RegExp(
  String.raw`[\s:;,.(${DASHES}-]*${FINDINGS_COUNT}(?:\s*(?:,|;|and|&)\s*${FINDINGS_COUNT})*\s*\)?\s*\.?\s*$`,
  "i",
);

function findingsCount(findings: AgentReportFinding[], kind: AgentReportFinding["kind"]): string | null {
  const count = findings.filter((finding) => finding.kind === kind).length;
  return count === 0 ? null : `${count} ${kind}${count === 1 ? "" : "s"}`;
}

/** The verdict as the card shows it: the verdict word it starts with
 * ("Right", "Mostly right" or "Not right"), else the model's own words less
 * any count they end with; then the problems and gaps the report's findings
 * hold, which the card counts itself. ``reports.verdict_words`` on the server
 * says it so to later turns, held to the same cases
 * (``reportVerdicts.cases.json``). */
export function verdictWords(verdict: string, findings: AgentReportFinding[]): string {
  const leading = LEADING_WORD.exec(verdict);
  const word = leading
    ? (VERDICT_WORDS.find((one) => one.toLowerCase() === leading[1].toLowerCase()) ?? leading[1])
    : verdict.replace(TRAILING_COUNTS, "").trim();
  const counts = [findingsCount(findings, "problem"), findingsCount(findings, "gap")].filter(Boolean).join(", ");
  if (!counts) return word || verdict;
  return word ? `${word}: ${counts}` : counts;
}

/** A check's answer: Passed or Failed, with the rows it fails, or the
 * table's rows for a check of its rows. */
export function checkWords(check: AgentReportCheck): string {
  const verdict = check.passed ? "Passed" : "Failed";
  if (!check.passed && typeof check.failing === "number") return `${verdict} · ${rowsWords(check.failing)}`;
  if (typeof check.count === "number") return `${verdict} · ${rowsWords(check.count)}`;
  return verdict;
}

/** The pictures the report's findings show, which the chat leaves off cards of their own. */
export function picturesQuoted(part: AgentReportPart): Set<string> {
  return new Set(part.findings.map((finding) => finding.picture?.pictureId).filter((id): id is string => Boolean(id)));
}

function sentence(text: string): string {
  const said = text.charAt(0).toUpperCase() + text.slice(1);
  return /[.!?]$/.test(said) ? said : `${said}.`;
}

function cellWords(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Evidence in the card's words, a span between backticks in the code font. */
const Evidence: React.FC<{ text: string }> = ({ text }) => {
  const pieces = text.split("`");
  if (pieces.length % 2 === 0) return <span className={styles.evidence}>{text}</span>;
  return (
    <span className={styles.evidence}>
      {pieces.map((piece, i) =>
        i % 2 === 1 ? (
          <code key={i} className={styles.code}>
            {piece}
          </code>
        ) : (
          <React.Fragment key={i}>{piece}</React.Fragment>
        ),
      )}
    </span>
  );
};

const FindingBox: React.FC<{ finding: AgentReportFinding; aside?: React.ReactNode; note?: string | null }> = ({
  finding,
  aside = null,
  note = null,
}) => (
  <div className={styles.finding} data-curio-finding={finding.kind}>
    <div className={styles.findingText}>
      <span className={styles.findingHead}>
        <span className={finding.kind === "problem" ? styles.problem : styles.gap}>
          {finding.kind === "problem" ? "Problem" : "Gap"}
        </span>
        <span className={styles.findingTitle}>{finding.title}</span>
      </span>
      {finding.evidence ? <Evidence text={finding.evidence} /> : null}
      {note ? <span className={styles.note}>{note}</span> : null}
    </div>
    {aside}
  </div>
);

interface PictureReading {
  askedBy: AgentReportPart["askedBy"];
  viewerAccount: string | null;
  readPicture?: (pictureId: string) => Promise<Blob>;
  nodeName: string | null;
}

/** A finding with the picture the turn saw of its node: beside it in the
 * asker's chat, and what it showed in everyone else's. */
const PicturedFinding: React.FC<
  PictureReading & { finding: AgentReportFinding; picture: NonNullable<AgentReportFinding["picture"]> }
> = ({ finding, picture, askedBy, viewerAccount, readPicture, nodeName }) => {
  const { state, theirs } = useAskersPicture(picture.pictureId, askedBy, viewerAccount, readPicture);
  const name = nodeName ?? (picture.title || picture.nodeId);
  const aside = theirs ? null : state.kind === "shown" ? (
    <img
      className={styles.thumb}
      src={state.url}
      alt={pictureAlt(name, picture)}
      data-curio-picture={picture.pictureId}
    />
  ) : state.kind === "gone" ? (
    <div className={styles.thumbGone}>{PICTURE_GONE}</div>
  ) : state.kind === "reading" ? (
    <div className={styles.thumb} aria-hidden="true" />
  ) : null;
  const note = theirs ? othersCaption(askedBy?.name || "whoever asked", picture) : null;
  return <FindingBox finding={finding} aside={aside} note={note} />;
};

const FailingRows: React.FC<{ rows: NonNullable<AgentReportCheck["failingRows"]> }> = ({ rows }) => (
  <table className={styles.failingRows} data-curio-failing-rows="">
    <thead>
      <tr>
        {rows.columns.map((column) => (
          <th key={column}>{column}</th>
        ))}
      </tr>
    </thead>
    <tbody>
      {rows.rows.map((row, i) => (
        <tr key={i}>
          {rows.columns.map((column) => (
            <td key={column}>{cellWords(row[column])}</td>
          ))}
        </tr>
      ))}
    </tbody>
  </table>
);

const NodeChecks: React.FC<{ node: AgentReportNodeChecks; name: string; current: string | null; asker: string }> = ({
  node,
  name,
  current,
  asker,
}) => (
  <div className={styles.section} data-curio-report-checks={node.nodeId}>
    <span className={styles.heading}>
      Checks on {name}
      {current !== null && !node.status ? `, at the current ${current}` : ""}
    </span>
    {node.status ? (
      <span className={styles.note}>{statusWords(node.status)}</span>
    ) : (
      <table className={styles.table}>
        <tbody>
          {node.checks.map((check) => {
            const more = !check.passed && (check.failingRows || check.rowsLeftOut || check.why || check.holds);
            return (
              <React.Fragment key={check.check}>
                <tr data-curio-check={check.passed ? "passed" : "failed"}>
                  <td>{check.check}</td>
                  <td className={check.passed ? styles.passed : styles.failed}>{checkWords(check)}</td>
                </tr>
                {more ? (
                  <tr>
                    <td colSpan={2} className={styles.checkMore}>
                      {check.why ? <span className={styles.note}>{sentence(check.why)}</span> : null}
                      {!check.why && check.holds ? <span className={styles.note}>{`It holds ${check.holds}.`}</span> : null}
                      {check.failingRows ? <FailingRows rows={check.failingRows} /> : null}
                      {check.rowsLeftOut ? <span className={styles.note}>{rowsLeftOutWords(asker)}</span> : null}
                    </td>
                  </tr>
                ) : null}
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    )}
  </div>
);

function madeWords(made: AgentReportTry["nodes"][number]): string {
  if (made.status !== "ran") return made.status;
  return typeof made.rows === "number" ? rowsWords(made.rows) : made.status;
}

function triedChecks(nodes: AgentReportTry["nodes"]): { words: string; failed: boolean } | null {
  const checked = nodes.filter((made) => typeof made.checks === "number");
  if (checked.length === 0) return null;
  const failed = checked.reduce((sum, made) => sum + (made.failed ?? 0), 0);
  return failed > 0 ? { words: `${failed} failed`, failed: true } : { words: "All passed", failed: false };
}

type Control = AgentReportTry["controls"][number];

function controlsOf(tries: AgentReportTry[]): Control[] {
  const seen = new Map<string, Control>();
  for (const one of tries) for (const control of one.controls) {
    const key = `${control.nodeId}/${control.widget}`;
    if (!seen.has(key)) seen.set(key, control);
  }
  return [...seen.values()];
}

/** *text* with each of its words kept whole on its line, so a line of the
 * values tried breaks only at a space, never inside a word, at a hyphen of
 * a date among them. */
const WholeWords: React.FC<{ text: string }> = ({ text }) => (
  <>
    {String(text ?? "").split(/(\s+)/).map((part, at) =>
      at % 2 ? part : part ? <span key={at} className={styles.word}>{part}</span> : null,
    )}
  </>
);

const ValuesTried: React.FC<{
  tries: AgentReportTry[];
  controls: Control[];
  notesTitle?: string;
  nameOf: (nodeId: string, title: string) => string;
}> = ({ tries, controls, notesTitle, nameOf }) => {
  const nodes = new Map<string, string>();
  for (const one of tries) {
    for (const made of one.nodes) if (!nodes.has(made.nodeId)) nodes.set(made.nodeId, nameOf(made.nodeId, made.title));
  }
  const checked = tries.some((one) => triedChecks(one.nodes) !== null);
  const noted = tries.some((one) => Boolean(one.note));
  const only = controls.length === 1 ? controls[0] : null;
  return (
    <div className={styles.section} data-curio-report-tries="">
      <span className={styles.heading}>Values tried</span>
      <div className={styles.triedBox}>
        <table className={`${styles.table} ${styles.tried}`}>
          <thead>
            <tr>
              {controls.map((control) => (
                <th key={`${control.nodeId}/${control.widget}`}><WholeWords text={control.label} /></th>
              ))}
              {[...nodes.entries()].map(([nodeId, title]) => (
                <th key={nodeId}><WholeWords text={title} /></th>
              ))}
              {checked ? <th>Checks</th> : null}
              {noted ? <th><WholeWords text={notesTitle || "Notes"} /></th> : null}
            </tr>
          </thead>
          <tbody>
            {tries.map((one) => {
              const checks = triedChecks(one.nodes);
              return (
                <tr key={one.try} data-curio-try={one.try}>
                  {controls.map((control) => {
                    const set = one.controls.find((c) => c.nodeId === control.nodeId && c.widget === control.widget);
                    const value = set ? set.value : control.now;
                    const now = sameValue(value, control.now) ? ", now" : "";
                    return (
                      <td key={`${control.nodeId}/${control.widget}`}>
                        <WholeWords text={`${valueWords(value, control.units)}${now}`} />
                      </td>
                    );
                  })}
                  {[...nodes.keys()].map((nodeId) => {
                    const made = one.nodes.find((m) => m.nodeId === nodeId);
                    return <td key={nodeId}><WholeWords text={made ? madeWords(made) : ""} /></td>;
                  })}
                  {checked ? (
                    <td className={checks ? (checks.failed ? styles.failed : styles.passed) : undefined}>{checks?.words ?? ""}</td>
                  ) : null}
                  {noted ? <td><WholeWords text={one.note ?? ""} /></td> : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <span className={styles.note}>{triesFootnote(only ? valueWords(only.now, only.units) : null)}</span>
    </div>
  );
};

/** "Run the checks again", under a reply that ends with a report: it sends
 * that message in the same chat. */
export const RunTheChecksAgain: React.FC<{ onSend: (message: string) => void; disabled?: boolean }> = ({
  onSend,
  disabled = false,
}) => (
  <button type="button" className={styles.again} disabled={disabled} onClick={() => onSend(RUN_THE_CHECKS_AGAIN)}>
    {RUN_THE_CHECKS_AGAIN}
  </button>
);

/**
 * The report an agent that checks ends its reply with, as board 6 draws it:
 * the verdict, each finding with its evidence (rows, a line of code or spec,
 * the picture the turn saw of its node, which only the asker sees), the
 * checks on each node with the rows that fail, and the values tried. Rows
 * the card leaves out, as everyone in the dataflow sees this chat, it says
 * so in their place.
 */
export const AgentReportCard: React.FC<{
  part: AgentReportPart;
  /** The viewer's account: only whoever asked sees a finding's picture. */
  viewerAccount: string | null;
  /** The name a node's header shows now, null when it is not on the canvas. */
  nodeNameOf?: (nodeId: string) => string | null;
  /** Reads a picture's bytes, for whoever asked alone. */
  readPicture?: (pictureId: string) => Promise<Blob>;
}> = ({ part, viewerAccount, nodeNameOf, readPicture }) => {
  const asker = part.askedBy?.name || "whoever asked";
  const controls = controlsOf(part.tries ?? []);
  const current = controls.length === 1 ? valueWords(controls[0].now, controls[0].units) : null;
  // A node by the name its header shows now, else the name it had then.
  const nameOf = (nodeId: string, title: string) => nodeNameOf?.(nodeId) ?? title;
  return (
    <div className={styles.card} data-curio-report="">
      {part.verdict ? (
        <span className={styles.verdict}>
          <span className={styles.dot} aria-hidden="true" />
          {verdictWords(part.verdict, part.findings)}
        </span>
      ) : null}
      {part.findings.length > 0 ? (
        <div className={styles.section}>
          <span className={styles.heading}>Findings</span>
          {part.findings.map((finding, i) =>
            finding.picture ? (
              <PicturedFinding
                key={i}
                finding={finding}
                picture={finding.picture}
                askedBy={part.askedBy}
                viewerAccount={viewerAccount}
                readPicture={readPicture}
                nodeName={nodeNameOf?.(finding.picture.nodeId) ?? null}
              />
            ) : (
              <FindingBox key={i} finding={finding} />
            ),
          )}
        </div>
      ) : null}
      {(part.checks ?? []).map((node) => (
        <NodeChecks
          key={node.nodeId}
          node={node}
          name={nameOf(node.nodeId, node.title)}
          current={current}
          asker={asker}
        />
      ))}
      {(part.tries ?? []).length > 0 ? (
        <ValuesTried tries={part.tries} controls={controls} notesTitle={part.notesTitle} nameOf={nameOf} />
      ) : null}
    </div>
  );
};
