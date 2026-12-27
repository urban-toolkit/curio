"""The report an agent that checks ends its reply with: a card in its chat
with a verdict, each finding with its evidence, the checks it ran with the
rows that fail, and the values it tried.

What the model writes is its block's ``report`` (:func:`parse`): the
verdict, the findings, each a problem or a gap with its evidence and, at
most, the node whose picture shows it, and its notes on the tries, by their
numbers. A text past its bound is cut at it on a word, with an ellipsis,
and the report kept, as are the first findings and notes of a block that
gives more than a report holds. What ran is never the model's to write: the
runtime adds each node's checks and each try from what the turn kept
(``application/reports.py``), so a report that holds them is refused with
its block (:data:`RUNTIME_KEYS`). A later turn reads the report as one line
(:func:`said`), which holds no row.
"""

from __future__ import annotations

import json
import re

from utk_curio.backend.app.agents.domain import agent_text, labels

#: A report part's type, the key of the model's block that holds one.
TYPE = "report"
#: What a finding is.
KINDS = ("problem", "gap")
#: The most findings a report holds, and the most characters of its verdict
#: and of a finding's title and evidence.
MAX_FINDINGS = 8
VERDICT_CHARS = 200
TITLE_CHARS = 200
EVIDENCE_CHARS = 1_000
#: The most notes on tries a report holds, and the most characters of a
#: note and of the title of their column.
MAX_NOTES = 20
NOTE_CHARS = 120
NOTES_TITLE_CHARS = 60
#: The most characters of the node id a finding names.
NODE_ID_CHARS = 128
#: What the runtime alone writes into a report.
RUNTIME_KEYS = frozenset({"checks", "tries", "askedBy"})
#: The most bytes a reply's block that holds a report may take: its
#: findings at their longest, and the follow-up prompts beside them.
TAIL_MAX_BYTES = 32 * 1024

_TRY_NUMBER_RE = re.compile(r"[1-9][0-9]{0,2}")

#: The words a verdict starts with, as the evaluation skill has the model
#: write them, the longer before the shorter.
VERDICT_WORDS = ("Mostly right", "Not right", "Right")
#: One of the verdict words at the start of a verdict, a word of its own.
_LEADING_WORD_RE = re.compile(r"^\s*(" + "|".join(VERDICT_WORDS) + r")(?![A-Za-z0-9_])", re.IGNORECASE)
#: A count of findings as a verdict may write it, such as "2 problems", whose
#: number is a word of its own; the counts a verdict ends with, after a colon,
#: a comma, a parenthesis, a hyphen or a dash.
_FINDINGS_COUNT = r"\b(?:\d+|no|one|two|three|four|five|six|seven|eight)\s+(?:problems?|gaps?)\b"
#: The two dashes a verdict may write before its counts (U+2013, U+2014).
_DASHES = chr(0x2013) + chr(0x2014)
_TRAILING_COUNTS_RE = re.compile(
    r"[\s:;,.(" + _DASHES + r"-]*" + _FINDINGS_COUNT + r"(?:\s*(?:,|;|and|&)\s*" + _FINDINGS_COUNT
    + r")*\s*\)?\s*\.?\s*$",
    re.IGNORECASE | re.ASCII,
)


def _text(value, most: int):
    """*value* without its outer spaces, cut on a word at *most* characters
    with an ellipsis when it runs past them (``labels.fit``), when it is a
    text that holds a character; else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return labels.fit(text, most) if text else None


def _optional(raw: dict, key: str, most: int):
    """``(ok, text)``: the text *raw* holds under *key*, cut at *most*
    characters (:func:`_text`), None when it holds none, and ok False when
    what it holds is no such text."""
    if raw.get(key) is None:
        return True, None
    text = _text(raw[key], most)
    return text is not None, text


def _finding(raw):
    """The finding *raw* holds, or None when it breaks the contract. A
    picture that can name no node, a blank one or one past
    :data:`NODE_ID_CHARS`, is left out."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    title = _text(raw.get("title"), TITLE_CHARS)
    evidence_ok, evidence = _optional(raw, "evidence", EVIDENCE_CHARS)
    picture = raw.get("picture")
    if title is None or not evidence_ok or not (picture is None or isinstance(picture, str)):
        return None
    finding = {"kind": raw["kind"], "title": title}
    if evidence is not None:
        finding["evidence"] = evidence
    picture = (picture or "").strip()
    if picture and len(picture) <= NODE_ID_CHARS:
        finding["picture"] = picture
    return finding


def _tried(raw):
    """The notes on the tries *raw* holds: a note per try, by its number,
    the first :data:`MAX_NOTES` of them, and the title of their column;
    nothing when it holds no note, as a model that tried nothing writes it,
    and None when it breaks the contract."""
    if not isinstance(raw, dict):
        return None
    notes = raw.get("notes")
    if not notes:
        return {}
    if not isinstance(notes, dict):
        return None
    kept = {}
    for number, note in notes.items():
        text = _text(note, NOTE_CHARS)
        if text is None or not (isinstance(number, str) and _TRY_NUMBER_RE.fullmatch(number)):
            return None
        kept[number] = text
    title_ok, title = _optional(raw, "title", NOTES_TITLE_CHARS)
    if not title_ok:
        return None
    kept = dict(list(kept.items())[:MAX_NOTES])
    return {"notes": kept, **({"title": title} if title is not None else {})}


def parse(raw) -> dict | None:
    """The report part the model's block *raw* holds, or None when it is no
    report: a verdict; findings, each a problem or a gap with its title and,
    as it may, its evidence and the node whose picture shows it; notes on
    the tries by their numbers; and nothing the runtime alone writes
    (:data:`RUNTIME_KEYS`). Each text is cut at its bound (:func:`_text`:
    :data:`VERDICT_CHARS`, :data:`TITLE_CHARS`, :data:`EVIDENCE_CHARS`,
    :data:`NOTES_TITLE_CHARS`, :data:`NOTE_CHARS`), and the first
    :data:`MAX_FINDINGS` findings are kept. Any other key is left out."""
    if not isinstance(raw, dict) or RUNTIME_KEYS & set(raw):
        return None
    verdict = _text(raw.get("verdict"), VERDICT_CHARS)
    findings = raw.get("findings", [])
    if verdict is None or not isinstance(findings, list):
        return None
    parsed = [_finding(one) for one in findings]
    if any(one is None for one in parsed):
        return None
    part = {"type": TYPE, "verdict": verdict, "findings": parsed[:MAX_FINDINGS]}
    if raw.get("tried") is not None:
        tried = _tried(raw["tried"])
        if tried is None:
            return None
        if tried:
            part["tried"] = tried
    return part


def _check_said(check: dict) -> dict:
    return {key: check[key] for key in ("check", "passed", "failing", "count", "holds", "why") if key in check}


def _findings_count(findings: list, kind: str):
    count = sum(1 for finding in findings if isinstance(finding, dict) and finding.get("kind") == kind)
    return None if count == 0 else f"{count} {kind}{'' if count == 1 else 's'}"


def verdict_words(verdict: str, findings: list) -> str:
    """The verdict *verdict* as the report's card shows it (``verdictWords``
    in ``AgentReportCard.tsx``, held to the same cases,
    ``reportVerdicts.cases.json``): the verdict word it starts with
    (:data:`VERDICT_WORDS`), else its own words less any count they end with;
    then the problems and gaps *findings* hold, which the card counts
    itself."""
    leading = _LEADING_WORD_RE.match(verdict)
    if leading:
        word = next(one for one in VERDICT_WORDS if one.lower() == leading.group(1).lower())
    else:
        word = _TRAILING_COUNTS_RE.sub("", verdict, count=1).strip()
    counts = ", ".join(one for one in (_findings_count(findings, "problem"), _findings_count(findings, "gap")) if one)
    if not counts:
        return word or verdict
    return f"{word}: {counts}" if word else counts


def said(part: dict) -> str:
    """The line a later turn's request holds in place of the report *part*
    as its card shows it (``sessions.context_messages``): its verdict, as the
    card says it (:func:`verdict_words`), and findings, each node's checks,
    passed or failed and how many rows fail them, and each try's values, the
    checks its call gave and what its nodes made, as JSON, so a later turn
    can run each again as it ran. No row a check fails is in it."""
    told: dict = {}
    if part.get("verdict"):
        told["verdict"] = verdict_words(part["verdict"], part.get("findings") or [])
    findings = []
    for finding in part.get("findings") or []:
        one = {key: finding[key] for key in ("kind", "title", "evidence") if key in finding}
        if isinstance(finding.get("picture"), dict):
            one["picture"] = finding["picture"].get("nodeId")
        findings.append(one)
    if findings:
        told["findings"] = findings
    checks = [{**{key: node[key] for key in ("nodeId", "title", "status", "rows") if key in node},
               "checks": [_check_said(check) for check in node.get("checks") or []]}
              for node in part.get("checks") or []]
    if checks:
        told["checks"] = checks
    tries = [{key: one[key] for key in ("try", "controls", "nodes", "checks", "note") if key in one}
             for one in part.get("tries") or []]
    if tries:
        told["tries"] = tries
    return agent_text.message("report.said", report=json.dumps(told, ensure_ascii=False))
