"""A data-loading node's source: the state machine and the discovery it starts.

Memo dev/126. Resolving a data-loading node used to end one of two ways when
nothing grounded its source: the DEC-072 gate refused a fabricated path
(``ungrounded-source``), or the content builder declined and the decline was
terminal (``source-missing``, dev/115). Both failures ended in a sentence
asking the USER to attach the Dataset Finder and drive it by hand — a remedy
the runtime can take itself, since it already holds the tool-less discovery
delegate, the catalog listing that grounds its catalog lane, and the
runtime-minted two-lane candidates part with real verification verdicts.

So resolution INITIATES discovery. The rule, in one place:

- a node whose source is already grounded (a path the user typed, a Data
  Catalog dataset it names, a URL verified in this conversation, an explicit
  synthetic request) needs no discovery — the skip is RECORDED with the literal
  that grounded it, so "always initiated" stays auditable instead of assumed,
  and the record never suppresses a later discovery;
- a node with its own Dataset Finder is grounded for a first attempt only by
  what may be its source, each tied to it (its code, its dataset widget, a
  dataset of its dataflow, a dataset or URL its goal names, a path the user
  typed in the chat that asked whose file its goal names): with none of it,
  its Finder is asked before any round, since the Data Catalog listing holds
  every dataset Curio ships and says nothing about the node. A node without
  one is grounded by any dataset of the Data Catalog, as before;
- a node whose ROUND failed for its source anyway — the gate refused a
  fabricated literal, or the content builder declined — is unresolved by
  evidence, and discovery is initiated then, with the attempt trail kept;
- a node with candidates already awaiting the user is ``candidates-pending``:
  no second delegation, no duplicate card, no model call;
- a node whose confirmed catalog pick is not installed yet is
  ``awaiting-install`` — the reviewed ``dataset.install`` lane owns that step;
- anything else is ``unresolved``, and ``initiate`` runs one ``dataset.discover``
  delegation whose candidates land in that node's OWN Dataset Finder chat.

State lives on the node's Dataset Finder attachment record (``DEC-040`` —
graph-backed), which is a backend-owned section of the spec, so a canvas save
cannot wipe it and deleting the node prunes it. The selection is recorded from
the runtime's own persisted candidate rows: a client sends KEYS, never a source.

Every candidates card the node's Finder offers carries an id of its own
(``discoveryId``), the same on the card the chat that asked holds (a
``sourcePick`` part). The record names the card on offer now
(``discoveryId``), the card its pick was made on (``pickedFrom``), every chat
besides the Finder's that holds the card on offer (``askers``, the first of
them also ``askedBy``) and, once the pick is recorded, what comes of it
(``next``). A pick names its card, and one on a card the record no longer
offers is refused, so a card is never read against another card's rows. The
record also keeps what the node held when the card was offered or the pick
made (``held``): only what the node holds since may end a wait on it.
"""

from __future__ import annotations

import hashlib
import io
import logging
import tokenize
import uuid
from datetime import datetime, timezone
from typing import NamedTuple
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application.proposals import plans
from utk_curio.backend.app.agents.application.turns import delegates
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application import spec_reads
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.domain import content as agents_content
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import node_context
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.datasets.domain.code_refs import dataset_widget_ids

log = logging.getLogger(__name__)

#: What the agent that finds a node its source declares: the node's own
#: attachment of that agent holds the node's source state.
DISCOVER = "dataset.discover"

#: The record's home on the attachment (memo dev/126).
RECORD_KEY = "datasetSource"

STATE_RESOLVED = "resolved"
STATE_UNRESOLVED = "unresolved"
STATE_CANDIDATES_PENDING = "candidates-pending"
STATE_AWAITING_INSTALL = "awaiting-install"
#: Recorded when the node's Dataset Finder, asked before the node's first
#: round, found no usable source and no dataset is tied to the node
#: (``grounding._nothing_tied_to``): no round could pass, so none runs, and
#: the node waits for the user to ask that Finder in its chat for another
#: search (:func:`source_wait`'s ``search``, :func:`wait_for_another_search`).
STATE_FOUND_NOTHING = "found-nothing"

#: Recorded when discovery was NOT needed, with the literal that grounded the
#: node instead. Informational only — it never suppresses a later discovery,
#: because the evidence that grounded the node once (a non-empty Data Catalog,
#: a path in the goal) can turn out not to ground the code the builder writes.
STATE_NOT_NEEDED = "not-needed"

#: What :func:`initiate` answers when the user picked a source for the node
#: while its Finder searched: the pick is the node's source, and the card the
#: Finder found is not offered over it.
PICKED = "picked"

#: Rows a selection may carry (a lane's rows are already bounded at parse).
MAX_PICKS = 8

_LANES = ("catalog", "external")


class DatasetResolutionError(ValueError):
    """A selection that does not resolve against the runtime's own rows."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_discovery_id() -> str:
    """The id of a candidates card the node's Finder offers."""
    return uuid.uuid4().hex


# ── the record ───────────────────────────────────────────────────────────────


def finder_attachment(spec: dict | None, node_id: str, *, user_key: str | None = None) -> dict | None:
    """The node's own attachment of the agent that finds its datasets (it
    declares ``dataset.discover``), or None. *user_key* finds the account's
    own agents; without it, only the shipped ones are read."""
    return spec_reads._node_attachment_declaring(spec, DISCOVER, node_id, user_key=user_key)


def source_record(spec: dict | None, node_id: str, *, user_key: str | None = None) -> dict | None:
    """The node's recorded source state, as read (:func:`record_as_read`),
    or None when discovery never ran."""
    record = finder_attachment(spec, node_id, user_key=user_key) or {}
    value = record_as_read(record.get(RECORD_KEY))
    return value if isinstance(value, dict) else None


def node_source_state(
    spec: dict | None,
    node_id: str,
    *,
    grounded_literal: str | None = None,
    project_literal: str | None = None,
    user_key: str | None = None,
) -> dict:
    """The node's source state — the ONE reading of it (memo dev/126).

    Two kinds of grounding evidence, deliberately ranked (the caller owns
    grounding; this module owns the state):

    - ``grounded_literal`` is about THIS node: a path or dataset id in its own
      intent, a URL verified for it, an explicit synthetic request, and, for a
      node with its own Dataset Finder, the source the user gave the node
      itself, its code or its dataset widget, counted while a card waits
      only when it came after the card (``grounding._node_own_source``). It
      wins over a pending card, because the user has since said what to load
      and should not be stuck answering a card they have overtaken.
    - ``project_literal`` is about the DATAFLOW, and may or may not cover this
      node: for a node with its own Dataset Finder, what may be its source in
      the dataflow and in the chat that asked
      (``grounding._dataflow_grounded_literal``), else "the Data Catalog
      holds N datasets". It grounds a first attempt (the content child is
      handed those rows and the ``DEC-072`` gate enforces them), but it loses
      to a pending card: once candidates are waiting, re-generating against
      the whole catalog is not progress. It wins over a Finder that found
      nothing (``found-nothing``): a source that came since, such as a
      dataset added to the dataflow, may be the node's, so its rounds run.

    Returns ``{state, attachmentId, detail}``.
    """
    attachment = finder_attachment(spec, node_id, user_key=user_key) or {}
    attachment_id = attachment.get("attachmentId")
    record = record_as_read(attachment.get(RECORD_KEY))
    record = record if isinstance(record, dict) else {}
    status = record.get("status")
    if status == STATE_RESOLVED:
        return {"state": STATE_RESOLVED, "attachmentId": attachment_id,
                "detail": _picks_detail(record)}
    if grounded_literal:
        return {"state": STATE_RESOLVED, "attachmentId": attachment_id,
                "detail": f"{grounded_literal} already grounds this node"}
    if status in (STATE_CANDIDATES_PENDING, STATE_AWAITING_INSTALL):
        return {"state": status, "attachmentId": attachment_id,
                "detail": _pending_detail(record, status)}
    if project_literal:
        return {"state": STATE_RESOLVED, "attachmentId": attachment_id,
                "detail": f"{project_literal} may cover this node"}
    if status == STATE_FOUND_NOTHING:
        return {"state": STATE_FOUND_NOTHING, "attachmentId": attachment_id,
                "detail": str(record.get("detail") or "")}
    return {"state": STATE_UNRESOLVED, "attachmentId": attachment_id, "detail": ""}


def _picks_detail(record: dict) -> str:
    picks = record.get("picks") or []
    names = [str(p.get("name") or p.get("datasetId") or p.get("url")) for p in picks]
    return ", ".join(n for n in names if n)[:200]


def ways_in(rows: list[dict]) -> list[tuple[str, str]]:
    """How each of *rows*, all on their way into the Data Catalog, comes into
    it: the names of those that are "downloading into" it, then of the
    endpoints, which download nothing and are "being added to" it."""
    ways = []
    for way, endpoint in (("downloading into", False), ("being added to", True)):
        names = [str(row.get("name") or row.get("resourceId")) for row in rows
                 if agents_content.is_endpoint(row) is endpoint]
        if names:
            ways.append((", ".join(names), way))
    return ways


def _on_their_way(record: dict) -> list[tuple[str, str]]:
    """How the picks of *record* that wait for the Data Catalog come into it
    (:func:`ways_in`). With no endpoint among the picks all of them are named;
    with one, those still on their way, since an endpoint is there before the
    file of a dataset picked with it."""
    picks = [pick for pick in record.get("picks") or [] if isinstance(pick, dict)]
    if not any(agents_content.is_endpoint(pick) for pick in picks):
        return [(_picks_detail(record) or "the source picked for it", "downloading into")]
    return ways_in([pick for pick in picks if pick.get("acquiring")] or picks)


def on_its_way_said(record: dict, *, it: str | None = None) -> str:
    """What the picks of *record* that wait for the Data Catalog do, as a
    clause: "Chicago wards is downloading into the Data Catalog", and of an
    endpoint "Chicago photo is being added to the Data Catalog". *it* stands
    for picks named already, but for an endpoint picked beside another
    source: each is named then, as they come in different ways."""
    picks = record.get("picks") or []
    if len(picks) > 1 and any(agents_content.is_endpoint(pick) for pick in picks):
        it = None
    return " and ".join(f"{it or names} is {way} the Data Catalog" for names, way in _on_their_way(record))


def adds_alone(record: dict | None) -> bool:
    """Whether each pick of *record* still on its way into the Data Catalog is
    an endpoint, so that nothing said of the wait speaks of a download."""
    picks = (record.get("picks") or []) if isinstance(record, dict) else []
    waiting = [pick for pick in picks if isinstance(pick, dict) and pick.get("acquiring")]
    return bool(waiting) and all(agents_content.is_endpoint(pick) for pick in waiting)


def _counted(total: int) -> str:
    """*total* candidates in the words a person reads: "1 candidate", "3
    candidates"."""
    return f"{total} candidate{'' if total == 1 else 's'}"


def _pending_detail(record: dict, status: str) -> str:
    if status == STATE_AWAITING_INSTALL and any(
        p.get("acquiring") for p in record.get("picks") or [] if isinstance(p, dict)
    ):
        return "; ".join(f"{names}: {way} the Data Catalog" for names, way in _on_their_way(record))
    if status == STATE_AWAITING_INSTALL:
        return f"{_picks_detail(record)}: waiting for the reviewed install"
    count = record.get("candidates")
    if isinstance(count, int) and count > 0:
        return f"{_counted(count)} awaiting your selection"
    return "candidates awaiting your selection"


def askers_of(record: dict | None) -> list[str]:
    """Every chat besides the node's Finder's that holds the card the
    record offers, in the order they asked (``askers``; a record written
    before them names its one asker as ``askedBy``)."""
    if not isinstance(record, dict):
        return []
    askers = [a for a in record.get("askers") or [] if isinstance(a, str) and a]
    if not askers and isinstance(record.get("askedBy"), str) and record["askedBy"]:
        askers = [record["askedBy"]]
    return list(dict.fromkeys(askers))


def _set_askers(record: dict, askers: list[str]) -> None:
    """Write *askers* on *record*: ``askers``, and ``askedBy`` as the first
    of them; neither when there is none."""
    askers = list(dict.fromkeys(a for a in askers if a))
    if askers:
        record["askers"] = askers
        record["askedBy"] = askers[0]
    else:
        record.pop("askers", None)
        record.pop("askedBy", None)


def held_by(node: dict | None) -> dict:
    """What *node* holds that may be its source: a digest of its code by its
    lines (``code``, :func:`_line_digest`, as main kept it), and by its
    Python tokens when it reads as Python (``tokens``, :func:`_token_digest`),
    and the Data Catalog ids its dataset widgets hold
    (``code_refs.dataset_widget_ids``). The record of a card offered for the
    node keeps it (``held``), and so does a request a build of the node filed
    (``nodeHeld``), so that only what the node holds since may end a wait on
    either (:func:`held_since`), its code compared as its language reads it."""
    node = node if isinstance(node, dict) else {}
    code = str(node.get("content") or "")
    tokens = _token_digest(code)
    return {"code": _line_digest(code), **({"tokens": tokens} if tokens else {}),
            "datasets": dataset_widget_ids(node)}


#: The tokens a code's digest leaves out (:func:`_token_digest`): its
#: comments, the ends of lines that hold no statement, and the stream's own
#: marks.
_UNREAD_TOKENS = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.ENCODING, tokenize.ENDMARKER})
#: The tokens a code's digest reads by their kind alone: a statement's end
#: and its indents.
_KIND_TOKENS = frozenset({tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT})


def code_digest(code: str, *, engine: str | None = None) -> str:
    """The digest a wait compares *code* by, in the language *engine* it
    runs in (``source_grounding.code_engine``): Python's by its tokens
    (:func:`_token_digest`), so a comment typed into it changes nothing; any
    other language's, an unknown one's and Python the tokenizer does not
    read, such as code cut short, by its lines (:func:`_line_digest`), so
    JavaScript's ``#`` of a private field, a template literal or a regular
    expression is code."""
    tokens = _token_digest(code) if engine == "python" else None
    return tokens if tokens is not None else _line_digest(code)


def _token_digest(code: str) -> str | None:
    """A digest of *code* by its Python tokens, its comments and blank lines
    left out and its indents kept; None when the tokenizer does not read it."""
    try:
        words = [tokenize.tok_name[token.type] if token.type in _KIND_TOKENS else token.string
                 for token in tokenize.generate_tokens(io.StringIO(code).readline)
                 if token.type not in _UNREAD_TOKENS]
    except (tokenize.TokenError, SyntaxError, UnicodeError):
        return None
    return hashlib.sha256("\n".join(words).encode("utf-8", "surrogatepass")).hexdigest()


def _line_digest(code: str) -> str:
    """A digest of *code* by its lines, without the spaces that end them: as
    main's ``held_by`` kept a node's code, so a wait kept before reads as
    kept then. Code holding a lone surrogate digests too."""
    text = "\n".join(line.rstrip() for line in code.splitlines()).strip()
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class Since(NamedTuple):
    """What a node holds now that it did not when a wait kept what it held
    (:func:`held_since`)."""

    #: Whether its code changed, as its language reads it.
    code: bool
    #: The Data Catalog ids its dataset widgets hold that they did not.
    datasets: frozenset
    #: The Data Catalog ids its dataset widgets held that they hold no more.
    dropped: frozenset


def held_since(kept: dict | None, node: dict | None, *, engine: str | None = None) -> Since:
    """What *node* holds that it did not when *kept*, what a wait kept of it
    (:func:`held_by`), was kept: the one comparison of every wait, a Dataset
    Finder's (``grounding._node_own_source``, whose wait a dataset dropped
    leaves alone, as on main) and a request's of a node no Finder holds
    (``loader_datasets._asked_for``). Its code is compared as the language
    *engine* reads it (:func:`code_digest`): Python's by its tokens when the
    wait kept them, else by its lines, as a wait kept before this kept them.
    A wait that kept no code, or no datasets, finds none of them changed."""
    kept = kept if isinstance(kept, dict) else {}
    node = node if isinstance(node, dict) else {}
    code = str(node.get("content") or "")
    tokens = kept.get("tokens") if engine == "python" else None
    if isinstance(tokens, str):
        changed = tokens != code_digest(code, engine=engine)
    else:
        was = kept.get("code")
        changed = was is not None and was != _line_digest(code)
    now = frozenset(dataset_widget_ids(node))
    then = kept.get("datasets", list(now))
    then = then if isinstance(then, list) else ([] if not then else list(now))
    held = frozenset(item for item in then if isinstance(item, str))
    return Since(changed, now - held, held - now)


def _bare_ids(values) -> set[str]:
    """The ids *values* write, each read bare, without its version
    (``source_grounding.bare_dataset_id``): the one reading every step of a
    pick compares ids by, so ``x@1`` and ``x`` are one id."""
    return {source_grounding.bare_dataset_id(value) for value in values or () if isinstance(value, str)}


def replaced_by_the_pick(node: dict | None, listing) -> set[str]:
    """The ids the loader *node* names that a pick on its card takes the
    place of: what sent it to its card, the ids it names that the asker's
    listing *listing* (its ids) holds none of, as #1673's rule reads them
    (``source_grounding.dataset_ids_named_by``, ``named_dataset_ids``);
    or, when it names none of those, as for a card its Finder's own chat
    offered, the one id it names, when it names one, in each spelling it
    writes it (:func:`_bare_ids`: with its version or without, one id). A
    dataset of the listing the loader names beside them stays. None of them
    when the listing could not be read (*listing* None): nothing then tells
    what sent the loader to its card, so the pick names itself on the
    loader's one Data widget alone (:func:`name_the_pick`)."""
    if listing is None:
        return set()
    own = source_grounding.dataset_ids_named_by(node)
    unheld = {dataset_id for dataset_id in own if not source_grounding.named_dataset_ids([dataset_id], listing or ())}
    if unheld:
        return unheld
    goal = str((node or {}).get("goal") or "") if isinstance(node, dict) else ""
    named = own | source_grounding.named_dataset_ids([goal], listing or ())
    return named if len(_bare_ids(named)) == 1 else set()


def _plain_dataset_widgets(node: dict) -> list[dict]:
    """The Data widgets of the loader *node* a pick may name its dataset on,
    in their order: all of them but a widget an input picks for."""
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    widgets = metadata.get("widgets") if isinstance(metadata.get("widgets"), list) else []
    return [
        widget for widget in widgets
        if isinstance(widget, dict) and widget.get("type") == "dataset"
        and "pickedBy" not in (widget.get("options") if isinstance(widget.get("options"), dict) else {})
    ]


def _widget_holds(widget: dict) -> object:
    """What the Data widget *widget* holds: its value, else its default."""
    return widget["value"] if "value" in widget else widget.get("default")


def _dataset_picks(picks) -> list[dict]:
    """The picks of *picks* that name a Data Catalog dataset, now or once
    their download lands (:func:`_names_no_dataset_yet`), in the order they
    were picked, each dataset once: a row whose download landed before the
    pick as a dataset picked beside it counts as that one pick."""
    out: list[dict] = []
    seen: set[str] = set()
    for pick in picks or ():
        if not isinstance(pick, dict) or pick.get("lane") != "catalog":
            continue
        if pick.get("datasetId"):
            if str(pick["datasetId"]) in seen:
                continue
            seen.add(str(pick["datasetId"]))
        elif not _names_no_dataset_yet(pick):
            continue
        out.append(pick)
    return out


def _pick_key(pick: dict) -> dict:
    """How a pick plan (:func:`pick_plan`) finds *pick* among the picks
    again: by the dataset it names, else by the resource its download
    fetches, which the pick it lands as keeps (:func:`acquired_pick`)."""
    if pick.get("datasetId"):
        return {"datasetId": str(pick["datasetId"])}
    source = pick.get("discoverySource") if isinstance(pick.get("discoverySource"), dict) else {}
    return {"sourceId": source.get("sourceId"), "resourceId": source.get("resourceId")}


def _the_pick_of(picks, key: object) -> dict | None:
    """The pick of *picks* the key *key* (:func:`_pick_key`) finds, while it
    lives: a Data Catalog pick by the dataset it names, a download, running
    or landed, by the resource it fetches; None once its download failed,
    which leaves it no pick of the Data Catalog."""
    if not isinstance(key, dict):
        return None
    fetched = (key.get("sourceId"), key.get("resourceId"))
    for pick in picks or ():
        if not isinstance(pick, dict) or pick.get("lane") != "catalog":
            continue
        if key.get("datasetId"):
            if str(pick.get("datasetId") or "") == str(key["datasetId"]):
                return pick
            continue
        source = pick.get("discoverySource") if isinstance(pick.get("discoverySource"), dict) else {}
        if all(fetched) and (source.get("sourceId"), source.get("resourceId")) == fetched:
            return pick
    return None


def _named_now(picks, key: object) -> str | None:
    """The Data Catalog dataset the pick *key* (:func:`_pick_key`) finds
    among *picks* names now: a catalog pick's own, or the one a download
    landed as; None while its download runs, and once it failed."""
    if not isinstance(key, dict):
        return None
    if key.get("datasetId"):
        return str(key["datasetId"])
    fetched = (key.get("sourceId"), key.get("resourceId"))
    if not all(fetched):
        return None
    for pick in picks or ():
        if not isinstance(pick, dict) or pick.get("lane") != "catalog" or not pick.get("datasetId"):
            continue
        source = pick.get("discoverySource") if isinstance(pick.get("discoverySource"), dict) else {}
        if (source.get("sourceId"), source.get("resourceId")) == fetched:
            return str(pick["datasetId"])
    return None


def pick_plan(node: dict | None, picks, replaced) -> dict | None:
    """Which Data widgets of the loader *node* the picks *picks* name their
    datasets on, read when the pick is made, in place of *replaced*
    (:func:`replaced_by_the_pick`): ``{"targets", "beyond"}``, each target a
    widget, by its place among the widgets a pick may name
    (:func:`_plain_dataset_widgets`, ``at``), what it held then (``held``)
    and the pick it takes (``pick``, :func:`_pick_key`), None for a widget
    no pick is left for; ``beyond``, the goal's word that names the picks no
    widget takes: the replaced id, read bare, of the last target whose id
    the goal writes when the pick is made, else None, kept so that a word
    renamed since does not pass it on. None when no pick names a Data
    Catalog dataset, now or once its download lands.

    The picks that name a dataset count in the order they were picked, a
    download still running among them. The widgets that take them are the
    loader's one widget, whatever it holds, or those of several that hold a
    replaced id; each takes, in their order, a pick whose dataset no other
    Data widget holds, by the rule a widget whose download failed takes one
    by (:func:`_picks_left_for`): once there is none, the one takes the
    first pick, and a widget of several the first pick a Data widget beside
    them holds, else it keeps what it holds. The picks left over are named
    in the goal (:func:`name_the_pick`). Ids are read bare
    (:func:`_bare_ids`). So a pick lands on its own widget beside a
    download, and the download, which names its dataset only when it lands,
    lands on its own. A download that fails is no pick any more: each widget
    that waited for it takes a pick left that no widget holds or waits for,
    and every other widget keeps its own (:func:`_plan_for_the_picks_left`)."""
    if not isinstance(node, dict):
        return None
    sources = _dataset_picks(picks)
    if not sources:
        return None
    gone = _bare_ids(replaced) - _bare_ids(pick.get("datasetId") for pick in sources)
    held = [_widget_holds(widget) for widget in _plain_dataset_widgets(node)]
    targets = list(range(len(held))) if len(held) == 1 else [
        at for at, value in enumerate(held) if isinstance(value, str) and source_grounding.bare_dataset_id(value) in gone
    ]
    beside = _bare_ids(value for at, value in enumerate(held) if at not in targets)
    taken = _picks_left_for(len(targets), sources, beside, [], several=len(targets) > 1)
    goal = node.get("goal") if isinstance(node.get("goal"), str) else ""
    return {"targets": [
        {"at": at, "held": held[at], "pick": None if pick is None else _pick_key(pick)}
        for at, pick in zip(targets, taken)
    ], "beyond": _the_word_beyond(goal, [held[at] for at in targets], gone)}


def _picks_left_for(count: int, sources: list[dict], held_ids: set[str], kept: list, *, several: bool,
                    beside_ids: set[str] | None = None) -> list:
    """The picks *count* widgets take, in their order, of *sources*, the
    picks that name a dataset in the order picked: each the next pick whose
    dataset no other Data widget holds (*held_ids*, read bare) and that no
    other widget kept (*kept*). Once there is none, the loader's one widget
    takes the first pick no other widget holds, else the first pick, and a
    widget of *several* takes the first pick whose dataset a Data widget
    beside them holds (*beside_ids*, read bare, the widgets no pick plan
    names; *held_ids* when not given), so that it names a dataset another
    widget loads rather than an id no listing holds; with none of those
    either, it takes none (None) and keeps what it holds. The one rule of
    the pick (:func:`pick_plan`) and of a pick left once a download failed
    (:func:`_plan_for_the_picks_left`)."""
    unheld = [pick for pick in sources if not (_bare_ids([pick.get("datasetId")]) & held_ids)]
    free = [pick for pick in unheld if not any(pick is own for own in kept)]
    beside = held_ids if beside_ids is None else beside_ids
    held_beside = [pick for pick in sources if _bare_ids([pick.get("datasetId")]) & beside]
    last = (held_beside[0] if held_beside else None) if several else (unheld or sources)[0]
    return [free.pop(0) if free else last for _ in range(count)]


def _the_word_beyond(goal: str, held: list, gone: set[str]) -> str | None:
    """The goal's word that names the picks no widget takes: the replaced id
    (of *gone*, read bare) of the last of the widgets that held *held*, in
    their order, whose id *goal* writes; None when it writes none of them."""
    for value in reversed(held):
        word = source_grounding.bare_dataset_id(value) if isinstance(value, str) else None
        if word in gone and source_grounding.dataset_id_places(goal, {word}):
            return word
    return None


def _plan_for_the_picks_left(node: dict | None, picks, replaced, plan: object) -> dict | None:
    """The plan (:func:`pick_plan`) once a download that *plan* gave a widget
    failed, *picks* the picks left. Of the widgets that still wait, those
    that hold what they held when the pick was made, each whose own pick
    lives (:func:`_the_pick_of`) keeps it, and each no pick was left for
    keeps what it holds. Each whose download failed takes, in the order
    picked, a pick that no other widget holds and no other widget waits for,
    by the rule of the pick (:func:`_picks_left_for`): a pick that only a
    waiting widget holds counts as unheld. Once there is none,
    a widget of several that the picks went one to each of takes the first
    pick a Data widget beside them holds, as at the pick, else keeps what it
    holds, as one no pick was left for does; the one widget that took the
    first pick takes the first pick no other widget holds, else the first
    pick, as it would at the pick. The plan keeps every widget, those that
    took their picks too, so each goal word reads what all its widgets hold,
    and its word for the picks beyond them (``beyond``, which a plan kept
    before plans named it lacks: :func:`name_the_pick` reads it off the
    loader then). Ids are read bare (:func:`_bare_ids`), so a pick another
    widget holds with its version or without is held. The goal's words
    follow by the one rule of the pick (:func:`name_the_pick`). A record kept
    before plans reads one off the loader (:func:`pick_plan`)."""
    if not isinstance(node, dict):
        return None
    if not isinstance(plan, dict):
        return pick_plan(node, picks, replaced)
    sources = _dataset_picks(picks)
    if not sources:
        return None
    plain = _plain_dataset_widgets(node)
    holds = [_widget_holds(widget) for widget in plain]
    planned = [target for target in plan.get("targets") or [] if isinstance(target, dict)]
    several = len(planned) > 1

    def _waits(target: dict) -> bool:
        at = target.get("at")
        return isinstance(at, int) and 0 <= at < len(plain) and holds[at] == target.get("held")

    waiting = {target.get("at") for target in planned if _waits(target)}
    held_ids = _bare_ids(value for at, value in enumerate(holds) if at not in waiting)
    targets_at = {target.get("at") for target in planned}
    beside_ids = _bare_ids(value for at, value in enumerate(holds) if at not in targets_at)
    kept = [_the_pick_of(picks, target.get("pick")) for target in planned if _waits(target)]
    failed = [
        target for target in planned
        if _waits(target) and target.get("pick") is not None and _the_pick_of(picks, target["pick"]) is None
    ]
    given = iter(_picks_left_for(len(failed), sources, held_ids, kept, several=several, beside_ids=beside_ids))
    targets: list[dict] = []
    for target in planned:
        if any(target is lost for lost in failed):
            pick = next(given)
            target = {"at": target["at"], "held": target.get("held"), "pick": None if pick is None else _pick_key(pick)}
        targets.append(target)
    return {"targets": targets, **({"beyond": plan["beyond"]} if "beyond" in plan else {})}


def name_the_pick(node: dict | None, picks, replaced, plan: dict | None = None) -> bool:
    """Name on the loader *node* the Data Catalog datasets *picks*, the user's
    pick on its card, names, in place of *replaced* (:func:`replaced_by_the_pick`),
    on the widgets *plan* gives each pick (:func:`pick_plan`), read now when
    no plan is given. A widget takes its pick's dataset once the pick names
    one, while it still holds what it held when the pick was made: a pick
    whose download still runs names its dataset when it lands
    (:func:`settle_acquisitions`), a widget that took its pick already takes
    nothing again, and a widget no pick was left for keeps what it holds.

    Each word the goal writes as a replaced id that a widget held gives way
    to what the widgets that held it hold then, each dataset once, in the
    widgets' order, once none of them waits for a download; the word of the
    last of them whose id the goal writes names after them the picks no
    widget takes (:func:`_picks_beyond_the_widgets`), once none of those
    downloads either. So the loader's one widget's word names every pick,
    its own first, at the pick and after a download fails alike, and so does
    the word of the one widget of several that held a replaced id; and the
    picks beyond several widgets are named where the goal names the last
    one's. When the goal writes such a word once for each of its widgets,
    two or more, each place names its own widget's (the last place, the
    picks beyond the widgets too), as the picks went one to each. A word one
    of its widgets keeps the id of waits until nothing downloads, so that it
    is renamed once, and one every widget of which keeps the id stays as the
    goal wrote it. Each replaced word no widget held gives way to every
    picked dataset, once none of them still downloads
    (``source_grounding.renamed_dataset_ids``). The batched dev check of
    11-30 found the widget and the goal still naming the old id after a pick,
    while the loader's code loaded the pick (side finding 4). Changes *node*
    in place, for its caller to write with what the pick changes beside it,
    as one change; False, changing nothing, when the pick names no Data
    Catalog dataset yet, as a download still running does, or the node names
    it already."""
    if not isinstance(node, dict):
        return False
    plan = plan if isinstance(plan, dict) else pick_plan(node, picks, replaced)
    if plan is None:
        return False
    targets = [target for target in plan.get("targets") or [] if isinstance(target, dict)]
    took, changed = _named_on_the_widgets(node, picks, targets)
    goal = node.get("goal")
    if isinstance(goal, str):
        renamed = _goal_naming_the_pick(goal, picks, replaced, targets, took, plan)
        if renamed != goal:
            node["goal"] = renamed
            changed = True
    return changed


def _named_on_the_widgets(node: dict, picks, targets: list[dict]) -> tuple[dict[str, list], bool]:
    """``(took, changed)``: each target of a pick plan (:func:`pick_plan`)
    named on its widget of *node* (:func:`name_the_pick`), and what each
    holds once named, by the id it held, read bare, in the widgets' order:
    None for one whose pick names no dataset yet."""
    plain = _plain_dataset_widgets(node)
    took: dict[str, list] = {}
    changed = False
    for target in targets:
        at = target.get("at")
        widget = plain[at] if isinstance(at, int) and 0 <= at < len(plain) else None
        own = target.get("pick")
        # The dataset its own pick names now; a widget no pick was left for
        # keeps what it holds.
        dataset_id = target.get("held") if own is None else _named_now(picks, own)
        holds = _widget_holds(widget) if widget is not None else dataset_id
        if (widget is not None and own is not None and dataset_id is not None
                and holds == target.get("held") and holds != dataset_id):
            widget["value"] = holds = dataset_id
            changed = True
        took.setdefault(source_grounding.bare_dataset_id(str(target.get("held"))), []).append(
            None if dataset_id is None else holds)
    return took, changed


def _picks_beyond_the_widgets(picks, targets: list[dict]) -> list:
    """What each pick of *picks* that names a Data Catalog dataset, now or
    once its download lands (:func:`_dataset_picks`), and that no target of a
    pick plan takes, names now, in the order picked: a catalog pick's
    dataset, a download's once it lands, None while it runs."""
    owned = [_the_pick_of(picks, target.get("pick")) for target in targets]
    return [_named_now(picks, _pick_key(pick)) for pick in _dataset_picks(picks)
            if not any(pick is own for own in owned)]


def _goal_naming_the_pick(goal: str, picks, replaced, targets: list[dict], took: dict[str, list],
                          plan: dict) -> str:
    """*goal* with each word it writes as a replaced id given way to what
    the pick names in its place (:func:`name_the_pick`): *took*, what the
    widgets that held each replaced id hold, by that id read bare, and the
    picks no widget takes after what the widgets of the word *plan* gives
    them hold (:func:`pick_plan`'s ``beyond``), read off the loader for a
    plan kept before plans named it (:func:`_the_word_beyond`)."""
    sources = _dataset_picks(picks)
    named = list(dict.fromkeys(str(pick["datasetId"]) for pick in sources if pick.get("datasetId")))
    downloading = any(_names_no_dataset_yet(pick) for pick in sources)
    gone = _bare_ids(replaced) - _bare_ids(named)
    beyond = _picks_beyond_the_widgets(picks, targets)
    last = plan["beyond"] if "beyond" in plan else _the_word_beyond(
        goal, [target.get("held") for target in targets], gone)
    renamed = goal
    for word in sorted(gone):
        if word in took:
            new = _what_its_word_names(took[word], beyond if word == last else [], word, downloading,
                                       source_grounding.dataset_id_places(renamed, {word}))
        else:
            new = None if downloading else " and ".join(named)
        if new:
            renamed = source_grounding.renamed_dataset_ids(renamed, {word}, new)
    return renamed


def _what_its_word_names(values: list, beyond: list, word: str, downloading: bool, places: int):
    """What the goal's word for the replaced id *word* gives way to, the
    widgets that held it holding *values* and its word naming *beyond*, the
    picks no widget takes, after them: None while it waits (:func:`name_the_pick`);
    one text for each of its *places* when it writes the word once for each
    of two or more widgets; else one text."""
    kept = [value is not None and source_grounding.bare_dataset_id(str(value)) == word for value in values]
    # A word that a widget keeping the id still writes after its renaming
    # waits until nothing downloads, so that it is renamed once: the record
    # lets go of what the pick replaced then. So does the word that names the
    # picks no widget takes, while one of them, or a widget's own download
    # that a failure would give one of them in its place, still runs. One
    # every widget of which keeps the id stays as the goal wrote it.
    if None in values or all(kept) or (downloading and (any(kept) or beyond)):
        return None
    if 1 < len(values) == places:
        return [_each_once([value, *(beyond if at == len(values) - 1 else [])]) for at, value in enumerate(values)]
    return _each_once([*values, *beyond])


def _each_once(values) -> str:
    """*values* joined with "and", each dataset once, as the first that holds
    it writes it."""
    firsts: dict[str, str] = {}
    for value in values:
        firsts.setdefault(source_grounding.bare_dataset_id(str(value)), str(value))
    return " and ".join(firsts.values())


def _node_of(spec: dict | None, record: dict | None) -> dict | None:
    """The node of *spec* that the attachment *record* is on, or None."""
    target = (record or {}).get("target") or {}
    if target.get("kind") != "node" or not target.get("targetId"):
        return None
    nodes = ((spec or {}).get("dataflow") or {}).get("nodes") or []
    return next((n for n in nodes if isinstance(n, dict) and n.get("id") == target["targetId"]), None)


def held_while_waiting(record: dict | None) -> dict | None:
    """While the node's source waits on a card, its candidates for a pick or
    its pick for an install, what the node held when that card was offered
    or that pick made (``held``, :func:`held_by`); an empty dict for a record
    written before records kept it, so that nothing the node holds is newer
    than its card. None while nothing waits."""
    record = record_as_read(record)
    if not isinstance(record, dict) or record.get("status") not in (STATE_CANDIDATES_PENDING, STATE_AWAITING_INSTALL):
        return None
    held = record.get("held")
    return dict(held) if isinstance(held, dict) else {}


def _picked(state: object) -> bool:
    """Whether a Dataset Finder's record *state* holds a pick: one that
    resolved its node, or one that waits for its download or install."""
    state = record_as_read(state)
    return isinstance(state, dict) and state.get("status") in (STATE_RESOLVED, STATE_AWAITING_INSTALL)


def _unusable(pick: dict) -> bool:
    """Whether *pick* is an external row no node is built from: its link
    answered an error, or nothing, or its download failed (``acquireError``)."""
    return pick.get("lane") == "external" and (
        (pick.get("verification") or {}).get("status") in verify.FAILED_STATUSES or bool(pick.get("acquireError"))
    )


def selection_status(picks: list[dict]) -> str:
    """The status of a record of *picks*, the one rule of a pick
    (:func:`record_selection`), of a download that failed after it
    (:func:`settle_failed_downloads`) and of a record as read
    (:func:`record_as_read`): ``candidates-pending`` when no pick is usable,
    so the card waits for another; ``awaiting-install`` while a Data Catalog
    pick waits for its file; else ``resolved``."""
    rows = [pick for pick in picks or [] if isinstance(pick, dict)]
    unusable = [pick for pick in rows if _unusable(pick)]
    if unusable and len(unusable) == len(rows):
        return STATE_CANDIDATES_PENDING  # nothing usable was confirmed
    if any(_needs_install(pick) for pick in rows):
        return STATE_AWAITING_INSTALL
    return STATE_RESOLVED


def download_failed_said(name: object, error: object, *, endpoint: bool = False) -> str:
    """Why the download of the row *name* failed, as what comes of a pick
    says it: "the download of Chicago wards failed: hub.arcgis.com answered
    404" (``proposals/acquire._acquisition_outcome``); of an *endpoint*, which
    downloads nothing, why it could not be added."""
    if endpoint:
        return f"the endpoint {name} could not be added: {error}"
    return f"the download of {name} failed: {error}"


def download_failed_next(pick: dict) -> str:
    """What comes of a pick whose only row's download failed, the row *pick*
    (``acquireError``): why, and that the card waits for another pick, the
    words of a download that failed within the confirmation's wait
    (``dataset_selection._what_comes_next``)."""
    said = download_failed_said(pick.get("name") or pick.get("resourceId"), pick.get("acquireError"),
                                endpoint=agents_content.is_endpoint(pick))
    return agent_text.message("dataset.pick-download-failed", failed=sentence(said))


def sentence(reason: str) -> str:
    """*reason* as a sentence: capitalized, ending with a period. Every
    reason a pick's answer gives opens with Curio's own words, never with a
    name, whose case a sentence never changes ("x8fc-8rcq.geojson")."""
    reason = reason.strip().rstrip(".")
    return f"{reason[:1].upper()}{reason[1:]}." if reason else ""


def record_as_read(state: object) -> object:
    """A Dataset Finder's record *state* as every reader reads it: as it is
    written, but for a resolved record none of whose picks is usable, which
    main wrote before #1670 for a pick whose only download failed (dev's
    dataflow A): it reads as #1670 writes such a record now
    (:func:`selection_status`), waiting for another pick, each row whose
    download failed claiming no download (``acquireError``), and what comes
    of the pick saying why (:func:`download_failed_next`). A copy then; any
    other record as it is. Nothing rewrites the record."""
    if not isinstance(state, dict) or state.get("status") != STATE_RESOLVED:
        return state
    picks = [pick for pick in state.get("picks") or [] if isinstance(pick, dict)]
    if not picks or selection_status(picks) != STATE_CANDIDATES_PENDING:
        return state
    failed = [pick for pick in picks if pick.get("acquireError")]
    return {
        **state,
        "status": STATE_CANDIDATES_PENDING,
        "picks": [_with_its_failure(pick, pick.get("acquireError")) for pick in picks],
        **({"next": download_failed_next(failed[0])} if failed else {}),
    }


def mark_candidates_pending(spec: dict, attachment_id: str, *, count: int,
                            asked_by: str | None = None, discovery_id: str | None = None) -> dict | None:
    """Record that candidates were minted for this node's Dataset Finder, the
    card that offers them (*discovery_id*), what the node holds now
    (:func:`held_by`), and the attachment whose chat asked for them
    (*asked_by*: the agent whose Solve or Build & validate reached the node),
    which holds the same card and waits for the pick too
    (:func:`waiting_on_user`). A card never replaces a pick: one that
    resolved the node, or waits for its download or install, made while the
    Finder ran, stays the node's source, and None is returned, as when
    *attachment_id* is no attachment of *spec*."""

    record = attachments.get_attachment(spec, attachment_id)
    if record is None:
        return None
    if _picked(record.get(RECORD_KEY)):
        return None
    state: dict = {
        "status": STATE_CANDIDATES_PENDING,
        "candidates": int(count),
        "proposedAt": _now(),
        **({"discoveryId": discovery_id} if discovery_id else {}),
        "held": held_by(_node_of(spec, record)),
    }
    _set_askers(state, [asked_by] if asked_by else [])
    record[RECORD_KEY] = state
    record["revision"] = int(record.get("revision", 1)) + 1
    return record[RECORD_KEY]


def note_offer(spec: dict, attachment_id: str, discovery_id: str, *, count: int) -> list[str] | None:
    """The node's Dataset Finder offered the candidates card *discovery_id*
    (of *count* rows) in its own chat: the record names it as the card on
    offer now, keeping its status. While the record waits for the user's pick
    (:func:`source_wait`), the chats that asked hold the new card too, and
    their ids are returned to put it there; otherwise no other chat holds it,
    and the record names no asker. A record that waits for another search
    (``search``) is answered by the card: the node waits for its pick, its
    candidates pending, with the chats that asked. None when *attachment_id*
    is no attachment of *spec*."""
    record = attachments.get_attachment(spec, attachment_id)
    if record is None:
        return None
    current = record.get(RECORD_KEY)
    state = dict(current) if isinstance(current, dict) else {}
    searched = source_wait(current) == WAITS_FOR_SEARCH
    if searched:
        state = {"status": STATE_CANDIDATES_PENDING, "candidates": int(count), "proposedAt": _now()}
        _set_askers(state, askers_of(current))
    state["discoveryId"] = discovery_id
    if searched or source_wait(current) == WAITS_FOR_PICK:
        if state.get("status") == STATE_CANDIDATES_PENDING:
            state["candidates"] = int(count)
        askers = askers_of(state)
        # The node waits on this card now: what it holds is older than it.
        state["held"] = held_by(_node_of(spec, record))
    else:
        askers = []
    _set_askers(state, askers)
    record[RECORD_KEY] = state
    record["revision"] = int(record.get("revision", 1)) + 1
    return [asker for asker in askers if asker != attachment_id]


#: What a node's source waits for, as its Dataset Finder's record says
#: (:func:`source_wait`): the user, a download into the Data Catalog, or the
#: install of the dataset picked; or, with no card to pick from, the user's
#: ask in the Finder's chat for another search.
WAITS_FOR_PICK = "pick"
WAITS_FOR_DOWNLOAD = "download"
WAITS_FOR_INSTALL = "install"
WAITS_FOR_SEARCH = "search"


def _portal_download(pick: dict) -> bool:
    """A pick whose file is on a portal: the user downloads it and imports it
    from the card, and Curio does not download it."""
    return (pick.get("lane") == "external" and pick.get("access") == verify.ACCESS_MANUAL
            and not pick.get("acquirable"))


def source_wait(record: dict | None) -> str | None:
    """What a node's source waits for, by its Dataset Finder's *record*: the
    user (``pick``) while its candidates await a pick, or while every pick
    is a portal download, which the user downloads and imports from the card
    and then picks; a download into the Data Catalog (``download``); the
    install of the dataset picked (``install``); or, when its Finder found no
    usable source and nothing is tied to the node, the user's ask in the
    Finder's chat for another search (``search``), whose card the node then
    waits on. None when it waits for nothing: the pick resolved the node,
    discovery was skipped, or there is no record. The record is read as
    every reader reads it (:func:`record_as_read`)."""
    record = record_as_read(record)
    if not isinstance(record, dict):
        return None
    status = record.get("status")
    picks = [pick for pick in record.get("picks") or [] if isinstance(pick, dict)]
    if status == STATE_CANDIDATES_PENDING:
        return WAITS_FOR_PICK
    if status == STATE_FOUND_NOTHING:
        return WAITS_FOR_SEARCH
    if status == STATE_AWAITING_INSTALL:
        return WAITS_FOR_DOWNLOAD if any(pick.get("acquiring") for pick in picks) else WAITS_FOR_INSTALL
    if status == STATE_RESOLVED and picks and all(_portal_download(pick) for pick in picks):
        return WAITS_FOR_PICK
    return None


#: What Solve this node tells its row of a source whose install waits for the
#: dataflow owner's review of an invited editor's request (:func:`reviewer_of`),
#: which only she applies: the plan's ledger reads such a loader as waiting
#: for its install.
WAITS_FOR_REVIEW = "review"

#: What a pause says of a loader that waits for an endpoint's add to the Data
#: Catalog alone (:func:`adds_alone`): the plan's ledger reads it as waiting
#: for a download, and an endpoint downloads nothing.
WAITS_FOR_ADD = "add"


def reviewer_of(record: dict | None) -> str | None:
    """Whom a node's source waits for when its install waits for the review
    of the dataflow's owner, by its Dataset Finder's *record*: the picks an
    invited editor asked her to add (``awaitsOwner``: his pick's, or his
    build's, ``loader_datasets.py``) that she has not added, by her name as
    the ask kept it (``reviewer``), else an empty name. None when its source
    waits for no such review."""
    if source_wait(record) != WAITS_FOR_INSTALL:
        return None
    asked = [
        pick for pick in (record or {}).get("picks") or []
        if isinstance(pick, dict) and pick.get("awaitsOwner") and not pick.get("installed")
    ]
    if not asked:
        return None
    return next((str(pick["reviewer"]) for pick in asked if pick.get("reviewer")), "")


def owners_review(owner: str | None, what: str, *, drawer: bool = True) -> str:
    """Whom a wait for the dataflow owner's review waits for, and where she
    reviews it, after its verb: "for Alice, who owns this dataflow, to add
    *what* from the requests in the Data Catalog's drawer". The one phrase of
    a pick's answer, a plan's pause, Solve this node, a plan's Solve and the
    chat that asked for a loader's build. Without *drawer*, for an editor
    whose drawer does not list what her own build asked for, it names no
    drawer."""
    who = f"{owner}, who owns this dataflow," if owner else "the owner of this dataflow"
    where = " from the requests in the Data Catalog's drawer" if drawer else ""
    return f"for {who} to add {what}{where}"


#: The evidence kind of a build that waits for the dataflow owner's review of
#: what its run would read, which no Dataset Finder holds: its run ran
#: nothing (``loader_datasets._left_unbuilt``).
AWAITING_OWNER = "awaiting-owner"


#: The evidence kind of a build whose run would read, while the dataflow has
#: editors, a dataset the dataflow does not list by its owner's own record and
#: that no request asks her for: nothing runs (``loader_datasets.before_the_run``).
UNLISTED = "unlisted-dataset"


def unlisted_said(dataset_ids) -> str:
    """What every place that says such a build was stopped says of it, the
    one phrase of its evidence, Solve this node, a plan's pause and the chat
    that asked: "its run reads *dataset_ids*, which this dataflow does not
    list"."""
    return f"its run reads {', '.join(str(dataset_id) for dataset_id in dataset_ids)}, which this dataflow does not list"


def waiting_on_user(spec: dict | None) -> dict[str, list[str]]:
    """Who waits for the user to pick a node's source, by attachment id: the
    ids of the nodes it waits on. A node's Dataset Finder waits while its
    source waits for the user (:func:`source_wait`): its candidates await a
    pick, or the portal file picked awaits its import. So does each
    attachment whose chat asked for them and holds their card (the record's
    askers, :func:`askers_of`) while it is on the dataflow. A pick that
    resolves the node, a skip, a round of the node that passes
    (:func:`mark_built_by_its_rounds`), the node's removal or its Finder taken
    off ends every wait, as the build writes it on the Finder's record; an
    asker's chat cleared ends its own (:func:`forget_asker`)."""
    return _waiting_for(spec, WAITS_FOR_PICK)


def waiting_for_search(spec: dict | None, listed) -> dict[str, list[str]]:
    """Who waits for the user's ask for another search, by attachment id: the
    ids of the nodes it waits on, as :func:`waiting_on_user` says who waits
    for a pick. A node's Dataset Finder waits while its source waits for
    another search (:func:`source_wait` ``search``: it found no usable
    source), until the dataflow lists a dataset it did not list then
    (*listed*, :func:`listed_of`; :func:`search_ended`), which ends the wait
    for a build too; and so does each chat that asked for the node's source,
    while it is on the dataflow. No ledger state of a whole-plan Solve says
    it: the listing does."""
    return _waiting_for(spec, WAITS_FOR_SEARCH, listed=listed)


#: A plan node's ledger states once its code landed, and the run a Solve keeps
#: of a node whose code passed its check (``validate.run_of_verdict``): what
#: makes a node one its plan counts as built (:func:`built_by_a_plan`).
PLAN_BUILT_STATES = ("validated", "approved")
PLAN_BUILT_RUN = "solved"


def built_by_a_plan(spec: dict | None) -> set[str]:
    """The nodes a landed plan of *spec* counts as built: its ledger
    validated or approved them, or its Solve's run of them passed, as the
    plan card's rows and the dock read them (``planBuild.isBuiltNode``). Such
    a node waits for no source, whatever its Finder's record says."""
    built: set[str] = set()
    for record in attachments.list_attachments(spec or {}):
        session = record.get("builderSession")
        if not isinstance(session, dict):
            continue
        states = session.get("nodeStates") or {}
        built.update(node_id for ref, node_id in (session.get("nodeIds") or {}).items()
                     if states.get(ref) in PLAN_BUILT_STATES)
        built.update(node_id for node_id, run in (session.get("nodeRuns") or {}).items() if run == PLAN_BUILT_RUN)
    return built


def _waiting_for(spec: dict | None, wait: str, *, listed=None) -> dict[str, list[str]]:
    """Who waits for the user on a node's source, by attachment id, while the
    source waits for *wait* (:func:`source_wait`), as the Finder's record
    says it, which the build writes whenever it ends a wait: unless a dataset
    the dataflow lists since a search found nothing ended it (*listed*, what
    it lists, :func:`listed_of`; :func:`search_ended`, which no wait for a
    pick asks), or its plan built the node (:func:`built_by_a_plan`). What
    the person gives the node on the node keeps the wait until a round of
    the node passes on it. The node's Dataset Finder and every chat that
    asked for the source (the record's askers, :func:`askers_of`) on the
    dataflow wait."""
    records = attachments.list_attachments(spec or {})
    present = {record.get("attachmentId") for record in records}
    built = built_by_a_plan(spec)
    waits: dict[str, list[str]] = {}
    for record in records:
        target = record.get("target") or {}
        node_id = target.get("targetId")
        if source_wait(record.get(RECORD_KEY)) != wait or node_id in built:
            continue
        if listed is not None and search_ended(record, listed, spec=spec):
            continue
        if target.get("kind") != "node" or not node_id:
            continue
        for waiter in (record.get("attachmentId"), *askers_of(record[RECORD_KEY])):
            if waiter in present and node_id not in waits.setdefault(waiter, []):
                waits[waiter].append(node_id)
    return waits


def forget_asker(spec: dict, attachment_id: str) -> list[str]:
    """The chat of *attachment_id* was cleared, so it holds no candidates it
    asked for: it is no asker of them any more, and no longer waits for their
    pick. Each node's Dataset Finder, and every other asker, still does.
    Returns the Finder attachments whose record changed."""
    changed: list[str] = []
    for record in attachments.list_attachments(spec):
        state = record.get(RECORD_KEY)
        askers = askers_of(state)
        if isinstance(state, dict) and attachment_id and attachment_id in askers:
            _set_askers(state, [asker for asker in askers if asker != attachment_id])
            record["revision"] = int(record.get("revision", 1)) + 1
            changed.append(record.get("attachmentId"))
    return changed


def forget_candidates(spec: dict, attachment_id: str) -> bool:
    """The Dataset Finder chat of *attachment_id* was cleared while its
    source waited for the user (:func:`source_wait`): the card went with it,
    so nothing is left to pick or import from, or, while it waited for
    another search, the Finder's answer that found nothing went. The record
    goes, the node is unresolved again, and the next Solve or Build &
    validate asks its Finder for candidates again. A pick that resolved the
    node, one that waits for its download or install, and a skip are kept.
    Returns whether the record went."""
    record = attachments.get_attachment(spec, attachment_id)
    state = (record or {}).get(RECORD_KEY)
    if source_wait(state) not in (WAITS_FOR_PICK, WAITS_FOR_SEARCH):
        return False
    record.pop(RECORD_KEY)
    record["revision"] = int(record.get("revision", 1)) + 1
    return True


def mark_skipped(spec: dict, attachment_id: str, *, literal: str) -> dict | None:
    """Record that discovery was skipped because the source is already
    grounded: the audit trail behind "always initiated".

    A confirmed selection is never replaced: it is what grounds the node, and
    ``node_source_state`` ranks it above every literal. Writing the note over
    it would erase the user's pick, so the next round that missed it would
    start discovery again and later Solves would hand the builder nothing."""

    record = attachments.get_attachment(spec, attachment_id)
    if record is None:
        return None
    current = record_as_read(record.get(RECORD_KEY))
    if isinstance(current, dict) and current.get("status") == STATE_RESOLVED:
        return None
    return _needs_nothing(record, literal)


def _needs_nothing(record: dict, literal: str) -> dict | None:
    """Write on the Finder's attachment *record* that its node needs no pick
    (``not-needed``), *literal* saying why: the record that ends every wait
    it said. None when it said so already: no write, no revision bump."""
    current = record.get(RECORD_KEY)
    written = {
        "status": STATE_NOT_NEEDED,
        "skippedBecause": literal[:200],
        "recordedAt": _now(),
    }
    if (
        isinstance(current, dict)
        and current.get("status") == STATE_NOT_NEEDED
        and current.get("skippedBecause") == written["skippedBecause"]
    ):
        return None  # nothing changed: no write, no revision bump
    record[RECORD_KEY] = written
    record["revision"] = int(record.get("revision", 1)) + 1
    return written


#: Why a node's source waits for nothing once a round of it passed
#: (:func:`mark_built_by_its_rounds`), as the record's ``skippedBecause``,
#: which the closed card shows: "the source of the node is grounded already
#: (its code passed its check), so no pick is needed".
BUILT_BY_ITS_ROUNDS = "its code passed its check"


def mark_built_by_its_rounds(spec: dict, node_id: str, *, user_key: str | None = None) -> dict | None:
    """A round of the node *node_id* passed, its code checked (a Solve of the
    whole plan, a row's Solve, Solve this node or a build): the wait its
    Dataset Finder's record says, for a pick on its card or for the user's
    ask for another search, is over, as the build ends it, so the record
    says the node waits for nothing (``not-needed``, as a skip says it), the
    room hears of the agents' change, and the listing names the node for no
    one. So is the wait for the import of a portal file picked, which
    grounds nothing yet: its card closes, and the import's pick on it later
    is refused, so it changes nothing on the built node. A pick that
    resolved the node stays: it is the node's source. None when nothing
    waited, as for a node with no Dataset Finder."""
    finder = finder_attachment(spec, node_id, user_key=user_key)
    if finder is None or source_wait(finder.get(RECORD_KEY)) not in (WAITS_FOR_PICK, WAITS_FOR_SEARCH):
        return None
    return _needs_nothing(finder, BUILT_BY_ITS_ROUNDS)


def resolve_picks(
    part: dict | None, picks: object, *, catalog_rows: list[dict] | None = None, owners_listing=None,
) -> list[dict]:
    """Resolve client-supplied ``{lane, key}`` picks against the runtime's OWN
    candidate rows (the persisted ``datasetCandidates`` part).

    The key is a catalog row's ``datasetId`` or an external row's ``url``, or
    for an external row with no url its Discovery Catalog coordinate (``row_key``). The
    client never sends a name, path or URL of its own, so a selection cannot
    introduce a source the runtime did not propose and probe. Raises
    ``DatasetResolutionError`` naming the first key that does not resolve.

    With *catalog_rows*, the Data Catalog listing as it is now, a catalog row
    of the card is read from it again, as an external row is probed again at
    confirmation: one the listing no longer holds is refused, and whether it
    is installed is the listing's answer, not the card's.

    *owners_listing*, for an editor the owner invited, returns the dataflow
    owner's listing, read once and only for a catalog row of the card that
    his own listing does not hold: a dataset of hers that a card of a run of
    hers offered, which his pick asks her to add. A row no listing holds is
    refused; a key no card offered is read from his listing alone.
    """
    if not isinstance(part, dict) or not isinstance(part.get("lanes"), dict):
        if not catalog_rows:
            raise DatasetResolutionError(
                "there are no dataset candidates on this node to select from"
            )
        part = {"lanes": {"catalog": [], "external": []}}
    if not isinstance(picks, list) or not picks:
        raise DatasetResolutionError("picks must be a non-empty list")
    if len(picks) > MAX_PICKS:
        raise DatasetResolutionError(f"at most {MAX_PICKS} picks may be confirmed at once")
    lanes = part["lanes"]
    resolved: list[dict] = []
    seen: set[tuple[str, str]] = set()
    owners: list[list[dict]] = []  # the owner's listing, once read

    def _listed(key: str) -> dict | None:
        listed = _listing_item(catalog_rows, key)
        if listed is None and owners_listing is not None:
            if not owners:
                owners.append(owners_listing() or [])
            listed = _listing_item(owners[0], key)
        return listed

    for pick in picks:
        if not isinstance(pick, dict):
            raise DatasetResolutionError("each pick must be an object")
        lane = pick.get("lane")
        key = pick.get("key")
        if lane not in _LANES or not isinstance(key, str) or not key.strip():
            raise DatasetResolutionError(
                f"each pick needs a lane ({' or '.join(_LANES)}) and a key, got {pick!r}"
            )
        rows = lanes.get(lane) or []
        row = next(
            (r for r in rows if isinstance(r, dict) and row_key(lane, r) == key.strip()),
            None,
        )
        if row is not None and lane == "catalog" and catalog_rows is not None:
            listed = _listed(key.strip())
            if listed is None:
                raise DatasetResolutionError(
                    f"{key!r} is not in the Data Catalog: select a dataset it holds"
                )
            row = {**row, "installed": bool(listed.get("installed"))}
        if row is None and lane == "catalog":
            # dev/132: a dataset the user JUST IMPORTED is not on the card —
            # the card is older than the file. It is still a legitimate pick:
            # the Data Catalog is the runtime's own listing (the same one
            # ``catalog.search`` serves and `DEC-072`'s gate grounds against),
            # so a key it contains was never introduced by the client.
            row = _catalog_row(catalog_rows, key.strip())
        if row is None:
            raise DatasetResolutionError(
                f"{key!r} is not a {lane} candidate of this node: select a row the "
                "Dataset Finder proposed"
            )
        if (lane, key) in seen:
            continue
        seen.add((lane, key))
        resolved.append({"lane": lane, **row})
    return resolved


def _listing_item(rows: list[dict] | None, dataset_id: str) -> dict | None:
    """The item of the Data Catalog listing *rows* whose id is *dataset_id*."""
    return next(
        (item for item in rows or [] if isinstance(item, dict) and str(item.get("id") or "") == dataset_id),
        None,
    )


def row_key(lane: str, row: dict) -> str:
    """How a pick addresses a candidate row: a catalog row by ``datasetId``, an
    external row by ``url``, or by ``sourceId/resourceId`` when it has none."""
    if lane == "catalog":
        return str(row.get("datasetId") or "")
    if row.get("url"):
        return str(row["url"])
    if row.get("sourceId") and row.get("resourceId"):
        return f"{row['sourceId']}/{row['resourceId']}"
    return ""


def _needs_install(pick: dict) -> bool:
    """A catalog pick whose file is not readable yet: neither installed into the
    dataflow nor held in the account store (a download still running counts);
    or one an invited editor's pick asked the dataflow's owner to add
    (``awaitsOwner``), which waits for her review though his own store holds
    it, as every pick of his of a dataset the dataflow does not hold does."""
    return pick.get("lane") == "catalog" and not pick.get("installed") and (
        not pick.get("imported") or bool(pick.get("awaitsOwner"))
    )


def _from(origin: str | None) -> dict:
    """A downloaded pick's ``provider``: where its data comes from (*origin*,
    ``acquire._picked_from``), which the card's Recorded line names in place of
    the Data Catalog it lands in."""
    origin = str(origin or "").strip()[:120]
    return {"provider": origin} if origin else {}


def acquired_pick(row: dict, dataset_id: str, *, origin: str | None = None) -> dict:
    """The catalog pick a downloaded external row becomes. The file is in the
    account store, so ``curio_data_path("<id>")`` resolves it like an import.
    *origin* is where its data comes from (:func:`_from`). A pick made from an
    endpoint's row says so still (``content.endpoint_fields``)."""
    return {
        "lane": "catalog",
        "name": str(row.get("name") or dataset_id)[:120],
        "sourceType": "catalog",
        "datasetId": str(dataset_id),
        "installed": False,
        "imported": True,
        "discoverySource": {"sourceId": row.get("sourceId"), "resourceId": row.get("resourceId")},
        **agents_content.endpoint_fields(row),
        **_from(origin),
    }


def acquiring_pick(row: dict, job_id: object, *, origin: str | None = None, start: str | None = None) -> dict:
    """The catalog pick for a download still running. It waits like an
    uninstalled dataset until ``settle_acquisitions`` sees the file held, or
    until its download fails (:func:`settle_failed_downloads`), when it is
    the row picked again (``pickedRow``), with why. *origin* is where its data
    comes from (:func:`_from`); *start* names the process's store of download
    jobs that runs it (``discovery/application/jobs.START``)."""
    return {
        "lane": "catalog",
        "name": str(row.get("name") or row.get("resourceId") or "")[:120],
        "sourceType": "catalog",
        "installed": False,
        "discoverySource": {"sourceId": row.get("sourceId"), "resourceId": row.get("resourceId")},
        "acquiring": {"jobId": str(job_id or ""), **({"start": str(start)} if start else {})},
        "pickedRow": {key: value for key, value in row.items() if key != "acquirable"},
        **agents_content.endpoint_fields(row),
        **_from(origin),
    }


def acquiring_jobs(spec: dict | None) -> list[tuple[str, str | None, dict]]:
    """Each download a pick of *spec* waits for: its job's id, the store of
    download jobs that ran it (None for a pick recorded before picks named
    one) and the coordinate of its resource, with what says it is an endpoint
    (``content.endpoint_fields``)."""
    jobs: list[tuple[str, str | None, dict]] = []
    for record in attachments.list_attachments(spec or {}):
        state = record.get(RECORD_KEY)
        for pick in (state.get("picks") or []) if isinstance(state, dict) else []:
            acquiring = pick.get("acquiring") if isinstance(pick, dict) else None
            if isinstance(acquiring, dict) and acquiring.get("jobId"):
                jobs.append((str(acquiring["jobId"]), acquiring.get("start") or None,
                             {**(pick.get("discoverySource") or {}), **agents_content.endpoint_fields(pick)}))
    return jobs


def settle_failed_downloads(spec: dict, failed: dict[str, str]) -> list[str]:
    """Settle each pick of *spec* whose download failed after its
    confirmation's wait (*failed*: why, by its job's id), as one that failed
    within it is settled (``proposals/acquire._download_failed``): the pick
    is the row picked again, with why (``acquireError``) and no claim that
    Curio downloads it, a pick no node is built from, so with no other
    usable pick the node waits for another (:func:`selection_status`), and
    what comes of the pick says why (:func:`download_failed_next`); beside
    another source it says why alone. A pick recorded before picks kept
    their row is its resource's row, by its coordinate, which the card finds
    it by (:func:`downloads_failed`). What waited on the loader for the
    download, a Data widget and its goal's word for what the pick replaced,
    is named by the picks left (:func:`_plan_for_the_picks_left`,
    :func:`name_the_pick`), unless the user changed the loader's code or
    widgets since the pick, as a landing does (:func:`settle_acquisitions`).
    Returns the attachment ids that changed."""
    changed: list[str] = []
    for record in attachments.list_attachments(spec):
        state = record.get(RECORD_KEY)
        if not isinstance(state, dict) or state.get("status") != STATE_AWAITING_INSTALL:
            continue
        picks = state.get("picks") or []
        ended = []
        for index, pick in enumerate(picks):
            job_id = str(((pick.get("acquiring") or {}) if isinstance(pick, dict) else {}).get("jobId") or "")
            if job_id not in failed:
                continue
            row = pick.get("pickedRow") if isinstance(pick.get("pickedRow"), dict) else {
                "lane": "external", "name": pick.get("name"), "sourceType": "discovery",
                **dict(pick.get("discoverySource") or {}), **_from(pick.get("provider")),
            }
            picks[index] = _with_its_failure({**row, "lane": "external"}, str(failed[job_id] or "the download failed")[:200])
            ended.append(picks[index])
        if not ended:
            continue
        node = _node_of(spec, record)
        since = held_since(state.get("held"), node)
        downloading = any(_names_no_dataset_yet(p) for p in picks)
        if not (since.code or since.datasets):
            plan = _plan_for_the_picks_left(node, picks, state.get("replaces"), state.get("plan"))
            if name_the_pick(node, picks, state.get("replaces"), plan):
                state["held"] = held_by(node)
            if plan is not None and downloading:
                state["plan"] = plan
        if not downloading:
            state.pop("replaces", None)
            state.pop("plan", None)
        state["status"] = selection_status(picks)
        # What came next was the download: it failed.
        state["next"] = download_failed_next(ended[0]) if state["status"] == STATE_CANDIDATES_PENDING else sentence(
            download_failed_said(ended[0].get("name"), ended[0].get("acquireError"),
                                 endpoint=agents_content.is_endpoint(ended[0])),
        )
        state["recordedAt"] = _now()
        record["revision"] = int(record.get("revision", 1)) + 1
        changed.append(record.get("attachmentId"))
    return changed


def has_acquiring_picks(spec: dict | None) -> bool:
    """Whether any node waits on a download, so a caller can skip the lookup."""

    for record in attachments.list_attachments(spec or {}):
        state = record.get(RECORD_KEY)
        if isinstance(state, dict) and any(
            isinstance(p, dict) and p.get("acquiring") for p in state.get("picks") or []
        ):
            return True
    return False


def settle_acquisitions(spec: dict, held: dict) -> list[str]:
    """Resolve picks whose download has landed since they were confirmed.

    ``held`` maps ``(sourceId, resourceId)`` to the id of the dataset the
    account holds from that resource. Returns the attachment ids that changed.
    """

    changed: list[str] = []
    for record in attachments.list_attachments(spec):
        state = record.get(RECORD_KEY)
        if not isinstance(state, dict) or state.get("status") != STATE_AWAITING_INSTALL:
            continue
        picks = state.get("picks") or []
        settled = False
        for index, pick in enumerate(picks):
            if not isinstance(pick, dict) or not pick.get("acquiring"):
                continue
            discovered = pick.get("discoverySource") or {}
            dataset_id = held.get((discovered.get("sourceId"), discovered.get("resourceId")))
            if dataset_id:
                picks[index] = acquired_pick(
                    {**discovered, "name": pick.get("name"), **agents_content.endpoint_fields(pick)}, dataset_id,
                    origin=pick.get("provider"),
                )
                settled = True
        if not settled:
            continue
        # The dataset the download landed as is named on the loader in place
        # of what the pick replaced (``replaces``, :func:`record_selection`),
        # on the widget the pick took when it was made (``plan``), as a pick
        # names its dataset (:func:`name_the_pick`), unless the user changed
        # the loader's code or widgets since the pick; what the record keeps
        # of the loader then holds it, so the landing reads as no change of
        # the user's. A record that kept no plan reads one off the loader now.
        node = _node_of(spec, record)
        since = held_since(state.get("held"), node)
        if not (since.code or since.datasets) and name_the_pick(
            node, picks, state.get("replaces"), state.get("plan"),
        ):
            state["held"] = held_by(node)
        if not any(_names_no_dataset_yet(p) for p in picks):
            state.pop("replaces", None)
            state.pop("plan", None)
        if not any(_needs_install(p) for p in picks if isinstance(p, dict)):
            state["status"] = STATE_RESOLVED
        # What the pick said came next was the download: it landed.
        state.pop("next", None)
        state["recordedAt"] = _now()
        record["revision"] = int(record.get("revision", 1)) + 1
        changed.append(record.get("attachmentId"))
    return changed


def _catalog_row(catalog_rows: list[dict] | None, dataset_id: str) -> dict | None:
    """A candidate-shaped row for a dataset that is IN the project's Data
    Catalog (dev/132), or None. ``catalog_rows`` is the runtime's own listing,
    every row of it (``tools._catalog_listing_rows``), resolved by the caller
    in the request context, as dev/126 already does for discovery."""
    for item in catalog_rows or []:
        if not isinstance(item, dict) or str(item.get("id") or "") != dataset_id:
            continue
        return {
            "name": str(item.get("name") or dataset_id)[:120],
            "sourceType": "catalog",
            "datasetId": dataset_id,
            "installed": bool(item.get("installed")),
            **({"format": str(item.get("format"))[:160]} if item.get("format") else {}),
            "imported": True,
        }
    return None


def record_selection(spec: dict, attachment_id: str, rows: list[dict], *,
                     picked_from: str | None = None, listing=None) -> dict | None:
    """Record the confirmed selection on the node's Dataset Finder attachment.

    The pick is named on the node (:func:`name_the_pick`) in place of what
    sent it to its card, read against *listing*, the ids of the picker's
    Data Catalog listing (:func:`replaced_by_the_pick`); while a pick names
    no dataset yet, the record keeps what it replaces (``replaces``) and the
    widget each pick takes (``plan``, :func:`pick_plan`).

    A catalog pick that is not installed yet leaves the node
    ``awaiting-install`` — the reviewed ``dataset.install`` lane owns that
    step; an external pick the runtime could not reach, or whose download
    failed (``acquireError``), is recorded WITH its verdict and does not
    resolve the node (the card says why). The record keeps the card on offer
    and the chats that hold it, and names the card the pick was made on
    (*picked_from*); what came of an earlier pick (``next``) goes with it.
    """

    record = attachments.get_attachment(spec, attachment_id)
    if record is None:
        return None
    # The pick is the loader's source: it names its dataset on the loader in
    # place of what sent the loader to its card (:func:`name_the_pick`), in
    # the same spec, which its caller writes as one change, before what the
    # record keeps of the loader is read, so the record holds the loader as
    # the pick left it. Which widget each pick takes is read now, a download
    # still running among the picks (:func:`pick_plan`).
    node = _node_of(spec, record)
    replaced = replaced_by_the_pick(node, listing)
    plan = pick_plan(node, rows, replaced)
    name_the_pick(node, rows, replaced, plan)
    downloading = any(_names_no_dataset_yet(row) for row in rows)
    # dev/132: a dataset the user brought in themselves after the card was
    # minted (the Import button under a portal row's download steps) is
    # ``imported``: its file is in their own account store and
    # ``curio_data_path("<id>")`` resolves it, so the node is RESOLVED. The
    # reviewed install lane adds a dataset to the DATAFLOW, which is a separate
    # act and not what reading the file needs.
    status = selection_status(rows)
    # The card on offer and the chats that asked for it are kept with the
    # pick, which names the card it was made on.
    previous = record.get(RECORD_KEY)
    previous = previous if isinstance(previous, dict) else {}
    offered = previous.get("discoveryId") or picked_from
    state: dict = {
        "status": status,
        "picks": rows,
        "recordedAt": _now(),
        **({"discoveryId": offered} if offered else {}),
        **({"pickedFrom": picked_from} if picked_from else {}),
        # A pick that waits, for its install or for another pick, waits on
        # what the node holds now: the pick came after it.
        "held": held_by(node),
        # What a pick that names no dataset yet, a download still running,
        # takes the place of once it lands, and on which widget
        # (``settle_acquisitions``).
        **({"replaces": sorted(replaced)} if replaced and downloading else {}),
        **({"plan": plan} if plan is not None and downloading else {}),
    }
    _set_askers(state, askers_of(previous))
    record[RECORD_KEY] = state
    record["revision"] = int(record.get("revision", 1)) + 1
    return record[RECORD_KEY]


def _names_no_dataset_yet(pick: object) -> bool:
    """Whether *pick* is a Data Catalog pick whose download still runs: it
    names its dataset once that lands (:func:`settle_acquisitions`)."""
    return isinstance(pick, dict) and pick.get("lane") == "catalog" and bool(pick.get("acquiring"))


def record_asked(spec: dict, attachment_id: str, rows: list[dict]) -> dict | None:
    """Record on the node's Dataset Finder attachment that its source waits
    for the dataflow owner's review of *rows*, the datasets a loader built for
    it reads that its dataflow does not list, each a pick that awaits her
    (``awaitsOwner``): the picks it holds already stay, as do the card it
    offers, the card a pick was made on and the chats that asked, each of
    *rows* joining them once. What the node holds now is kept (``held``), so
    only what it holds since ends the wait (:func:`held_while_waiting`)."""
    record = attachments.get_attachment(spec, attachment_id)
    if record is None:
        return None
    previous = record.get(RECORD_KEY)
    previous = previous if isinstance(previous, dict) else {}
    picks = [pick for pick in previous.get("picks") or [] if isinstance(pick, dict)]
    asked = {str(row.get("datasetId")) for row in rows}
    picks = [pick for pick in picks if str(pick.get("datasetId") or "") not in asked] + list(rows)
    state = {key: value for key, value in previous.items() if key not in ("next", "declined")}
    state.update({
        "status": STATE_AWAITING_INSTALL,
        "picks": picks,
        "recordedAt": _now(),
        "held": held_by(_node_of(spec, record)),
    })
    _set_askers(state, askers_of(previous))
    record[RECORD_KEY] = state
    record["revision"] = int(record.get("revision", 1)) + 1
    return state


def goal_digest(node: dict | None) -> str:
    """A digest of *node*'s goal, which a declined dataset is kept against:
    a changed goal asks again."""
    words = " ".join(str((node or {}).get("goal") or "").split())
    return hashlib.sha256(words.encode("utf-8")).hexdigest()


def _waits_on(pick: object, request: dict) -> bool:
    """Whether *pick* waits for the dataflow owner's review of *request*, a
    request for a dataset: the request it was asked by (``requestId``), or,
    for a pick recorded before picks named their request, its dataset."""
    if not isinstance(pick, dict) or not pick.get("awaitsOwner") or pick.get("installed"):
        return False
    request_id = str(request.get("proposalId") or "")
    return (str(pick.get("datasetId") or "") == str(request.get("datasetId") or "")
            and str(pick.get("requestId") or request_id) == request_id)


def mark_declined(spec: dict, request: dict, *, owner: str, left: str | None = None,
                  moved: str | None = None) -> list[str]:
    """The dataflow's owner, *owner* by name, dismissed *request*, the
    request for a dataset: each node whose source waited for her review of it
    waits no longer. Its record keeps what she declined, against the node's
    goal (``declined``, :func:`declined_of`), and says so to every tab
    (``next``): nothing asks her for it again until a new pick, or a changed
    goal. The picks waiting for it are no source (``confirmed_source`` reads
    none). A pick that waits on another request for the dataset, another
    editor's copy of it, waits on (:func:`_waits_on`). When her Apply
    refused the request, which stood no more, the record says why in place
    of her decline: *left*, the names of the editors who asked for it and
    left the dataflow, or *moved*, the name of the one whose store it copies
    from, which is no longer his. Returns the attachment ids whose record
    changed."""
    dataset_id = str(request.get("datasetId") or "")
    changed: list[str] = []
    for record in attachments.list_attachments(spec):
        state = record.get(RECORD_KEY)
        if not isinstance(state, dict) or state.get("status") != STATE_AWAITING_INSTALL:
            continue
        picks = [pick for pick in state.get("picks") or [] if isinstance(pick, dict)]
        waiting = [pick for pick in picks if _waits_on(pick, request)]
        if not waiting:
            continue
        state["status"] = STATE_UNRESOLVED
        state["declined"] = {"datasetId": dataset_id, "name": str(waiting[0].get("name") or dataset_id),
                             "by": owner, "goal": goal_digest(_node_of(spec, record)),
                             **({"moved": moved} if moved else {"left": left} if left else {})}
        state["next"] = declined_said(state["declined"])
        state["recordedAt"] = _now()
        record["revision"] = int(record.get("revision", 1)) + 1
        changed.append(record.get("attachmentId"))
    return changed


def declined_said(declined: dict) -> str:
    """What every place that says a dataset was declined says of it: who
    declined adding which, or, for a request her Apply refused since it stood
    no more, why: the editors who asked for it left the dataflow (``left``),
    or the store it copies from is no longer its asker's (``moved``); and
    what the user may do instead."""
    name = declined.get("name") or declined.get("datasetId")
    if declined.get("moved"):
        return (f"{name} was not added to this dataflow, since the Data Catalog {declined['moved']} asked for it "
                f"from is no longer {declined['moved']}'s: pick another source, or change the loader's goal")
    if declined.get("left"):
        left = str(declined["left"])
        return (f"{left[:1].upper()}{left[1:]}, who asked for {name}, left this dataflow, so it was not added: "
                "pick another source, or change the loader's goal")
    return (f"{declined.get('by') or 'The owner'} declined adding {name} "
            "to this dataflow: pick another source, or change the loader's goal")


def declined_of(record: dict | None, node: dict | None) -> dict | None:
    """What the dataflow's owner declined to add for *node*, by its Dataset
    Finder's *record* (:func:`mark_declined`), while the node's goal is the
    one it was declined against; None once a pick or a changed goal asks
    anew."""
    declined = (record or {}).get("declined") if isinstance(record, dict) else None
    if not isinstance(declined, dict) or record.get("status") != STATE_UNRESOLVED:
        return None
    return declined if declined.get("goal") == goal_digest(node) else None


def release_awaited(spec: dict, request: dict, *, nodes: set | None = None) -> list[str]:
    """What a build of the owner's asked her for (*request*, ``herBuild``)
    needs her review no more: the dataflow has no editors left, and her runs
    read her store, as on main. Each pick waiting on that request is a source
    as it is, held in her store (``imported``), and a record none of whose
    picks waits any more is resolved, as an install resolves it
    (:func:`mark_dataset_installed`): with *nodes*, only the records of those
    nodes, hers. Returns the attachment ids whose record changed."""
    changed: list[str] = []
    for record in attachments.list_attachments(spec):
        state = record.get(RECORD_KEY)
        if not isinstance(state, dict) or state.get("status") != STATE_AWAITING_INSTALL:
            continue
        if nodes is not None and str((_node_of(spec, record) or {}).get("id") or "") not in nodes:
            continue
        picks = [pick for pick in state.get("picks") or [] if isinstance(pick, dict)]
        waiting = [pick for pick in picks if _waits_on(pick, request)]
        if not waiting:
            continue
        for pick in waiting:
            pick.pop("awaitsOwner", None)
            pick.pop("reviewer", None)
            pick["imported"] = True
        if not any(_needs_install(pick) for pick in picks):
            state["status"] = STATE_RESOLVED
            state.pop("next", None)
        state["recordedAt"] = _now()
        record["revision"] = int(record.get("revision", 1)) + 1
        changed.append(record.get("attachmentId"))
    return changed


def mark_dataset_installed(spec: dict, dataset_id: str) -> list[str]:
    """An applied ``dataset.install`` resolves every node awaiting exactly that
    dataset: every attachment whose source record waits for it. Returns the
    attachment ids whose state changed."""

    changed: list[str] = []
    for record in attachments.list_attachments(spec):
        state = record.get(RECORD_KEY)
        if not isinstance(state, dict) or state.get("status") != STATE_AWAITING_INSTALL:
            continue
        picks = state.get("picks") or []
        if not any(str(p.get("datasetId") or "") == str(dataset_id) for p in picks):
            continue
        for pick in picks:
            if str(pick.get("datasetId") or "") == str(dataset_id):
                pick["installed"] = True
        if not any(_needs_install(p) for p in picks if isinstance(p, dict)):
            state["status"] = STATE_RESOLVED
            # What the pick said came next was the install: it is applied.
            state.pop("next", None)
            state["recordedAt"] = _now()
            record["revision"] = int(record.get("revision", 1)) + 1
            changed.append(record.get("attachmentId"))
    return changed


def listed_of(user_key: str, project_id: str, spec: dict | None = None) -> set[str]:
    """What the dataflow *project_id*, which the store *user_key*, its
    owner's, holds, lists: the one rule every reader of it reads. While the
    dataflow has editors (``repo.editors_of``), its owner's own record
    (``installed.listed_by_the_owner``), of the folders its refs still name
    (those of *spec* when given), never a ref of its doc alone, which an
    editor's tab writes too. With none, its doc's refs (:func:`held_datasets`,
    of *spec* when given, else of the dataflow as it is now), which only she
    and agents working for her write: a legacy ref with no folder counts, as
    on main."""
    from utk_curio.backend.app.projects import repositories as projects_repo

    if projects_repo.editors_of(project_id):
        from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

        return listed_by_the_owner(user_key, project_id, spec=spec)
    if spec is None:
        from utk_curio.backend.app.collaboration import dataflow_docs

        spec = dataflow_docs.read(user_key, project_id)
    return held_datasets(spec)


def held_datasets(spec: dict | None) -> set[str]:
    """The ids of the datasets the dataflow of *spec*'s doc holds: the refs
    Add to project, an applied install and an owner's Apply of an editor's
    request write, and any ref a tab wrote. What the dataflow lists is
    :func:`listed_of`."""
    refs = ((spec or {}).get("dataflow") or {}).get("datasets") or []
    return {
        str(ref.get("datasetId") or ref.get("id"))
        for ref in refs if isinstance(ref, dict) and (ref.get("datasetId") or ref.get("id"))
    }


#: The parts that hold a candidates card: the Finder's own, and its copy in a
#: chat that asked for it.
_CARD_PARTS = ("datasetCandidates", "sourcePick")


def cards_as_held(turns: list, spec: dict | None) -> list:
    """*turns* of a chat with each candidates card in them saying, of each
    Data Catalog row, whether the dataflow of *spec* holds its dataset now
    (``installed``, :func:`held_datasets`), not as the listing said when the
    card was offered. Once a pick for one loader adds a dataset, the card of
    another loader that offers it says so, as does a copy a chat that asked
    holds. The pick reads the listing again either way
    (:func:`resolve_picks`); the rows keep the order they were offered in.
    An external row whose download a pick on the card started and that
    failed is served as its pick holds it (:func:`downloads_failed`): with
    why, and no longer as a row Curio downloads, so no card offers that
    download again. The turns are copied where a card changes; the stored
    ones stay."""
    held = held_datasets(spec)
    failed = downloads_failed(spec)
    out = []
    for turn in turns or []:
        content = turn.get("content") if isinstance(turn, dict) else None
        if isinstance(content, list) and any(isinstance(p, dict) and p.get("type") in _CARD_PARTS for p in content):
            turn = {**turn, "content": [
                card_as_held(part, held, failed=failed) if isinstance(part, dict) and part.get("type") in _CARD_PARTS
                else part
                for part in content
            ]}
        out.append(turn)
    return out


def downloads_failed(spec: dict | None) -> dict[str, dict[str, str]]:
    """Why each download that a pick on a candidates card started failed,
    by the card's id (the record's ``pickedFrom``) and the row's key
    (:func:`row_key`): the external picks each Dataset Finder's record of
    *spec* holds with why (``acquireError``, ``acquire._download_failed``)."""
    failed: dict[str, dict[str, str]] = {}
    for record in attachments.list_attachments(spec or {}):
        state = record.get(RECORD_KEY)
        card = state.get("pickedFrom") if isinstance(state, dict) else None
        for pick in (state.get("picks") or []) if card else []:
            key = row_key("external", pick) if isinstance(pick, dict) else ""
            if key and pick.get("lane") == "external" and pick.get("acquireError"):
                failed.setdefault(str(card), {})[key] = str(pick["acquireError"])
    return failed


def _coordinate_of(row: dict) -> str:
    """An external *row*'s Discovery coordinate as a key, ``sourceId/resourceId``,
    or an empty one."""
    return f"{row['sourceId']}/{row['resourceId']}" if row.get("sourceId") and row.get("resourceId") else ""


def _failures_of_rows(rows: list, errors: dict[str, str]) -> list[str | None]:
    """Why each of *rows*, a card's external rows, failed to download, or
    None, by *errors*, its failed picks' keys (:func:`downloads_failed`): a
    row by its own key (:func:`row_key`). A key no row holds is a pick
    recorded before picks kept their row, which names its resource alone
    (:func:`settle_failed_downloads`): it is the card's one row of that
    resource, and no row when the card offers that resource twice, so that
    no other row of it is marked for a download nobody tried."""
    keys = [row_key("external", row) if isinstance(row, dict) else "" for row in rows]
    coordinates = [_coordinate_of(row) if isinstance(row, dict) else "" for row in rows]
    orphans = {key for key in errors if key not in keys}
    return [
        errors.get(key) if key and key in errors
        else errors.get(coordinate) if coordinate in orphans and coordinates.count(coordinate) == 1
        else None
        for key, coordinate in zip(keys, coordinates)
    ]


def card_as_held(part: dict, held: set[str], *, failed: dict[str, dict[str, str]] | None = None) -> dict:
    """The candidates card *part* with each Data Catalog row ``installed`` as
    the dataflow holds its dataset (*held*, :func:`held_datasets`), and each
    external row whose download failed (*failed*, :func:`downloads_failed`)
    with why and no claim that Curio downloads it; a copy."""
    lanes = part.get("lanes")
    if not isinstance(lanes, dict):
        return part
    changed = dict(lanes)
    rows = lanes.get("catalog")
    if isinstance(rows, list):
        changed["catalog"] = [
            {**row, "installed": str(row["datasetId"]) in held} if isinstance(row, dict) and row.get("datasetId")
            else row
            for row in rows
        ]
    errors = (failed or {}).get(str(part.get("discoveryId") or ""))
    if errors and isinstance(lanes.get("external"), list):
        changed["external"] = [
            _with_its_failure(row, error) if isinstance(row, dict) else row
            for row, error in zip(lanes["external"], _failures_of_rows(lanes["external"], errors))
        ]
    return {**part, "lanes": changed}


def _with_its_failure(row: dict, error: str | None) -> dict:
    """The external *row* of a card, as a pick whose download failed holds
    it (*error*, why): with why, and no claim that Curio downloads it. *row*
    as it is with no *error*."""
    if not error:
        return row
    return {**{key: value for key, value in row.items() if key != "acquirable"}, "acquireError": error}


def installs_awaited(spec: dict | None) -> set[str]:
    """The ids of the datasets a pick waits for the install of, in *spec*."""
    awaited: set[str] = set()
    for record in attachments.list_attachments(spec or {}):
        state = record.get(RECORD_KEY)
        if not isinstance(state, dict) or state.get("status") != STATE_AWAITING_INSTALL:
            continue
        awaited |= {
            str(pick["datasetId"]) for pick in state.get("picks") or []
            if isinstance(pick, dict) and pick.get("datasetId") and _needs_install(pick)
        }
    return awaited


def settle_installs(spec: dict, listed: set[str]) -> list[str]:
    """Resolve every pick that waits for the install of a dataset the
    dataflow of *spec* lists now (*listed*, :func:`listed_of`), however she
    added it: Add to project from the Data Catalog, her Apply of an editor's
    request, or an applied ``dataset.install``. While the dataflow has
    editors, a ref an editor's tab wrote settles nothing. Returns the
    attachment ids whose record resolved."""
    changed: list[str] = []
    for dataset_id in sorted(installs_awaited(spec) & set(listed)):
        changed += mark_dataset_installed(spec, dataset_id)
    return changed


def confirmed_source(spec: dict | None, node_id: str, *, user_key: str | None = None) -> dict | None:
    """The confirmed source a content delegate is HANDED for this node, or
    None. Shape mirrors the candidate rows the user actually confirmed, but
    for a row whose download failed (``acquireError``), which is no source
    (:func:`record_selection`): no builder writes code to fetch what the
    download could not have."""
    record = source_record(spec, node_id, user_key=user_key)
    if not isinstance(record, dict) or record.get("status") != STATE_RESOLVED:
        return None
    picks = [pick for pick in record.get("picks") or [] if isinstance(pick, dict) and not pick.get("acquireError")]
    if not picks:
        return None
    return {
        "note": agent_text.message("dataset.confirmed-source"),
        "picks": [
            {k: v for k, v in pick.items() if k in
             ("lane", "name", "datasetId", "url", "format", "requirement", "installed",
              # dev/132: whether code can fetch this row, and the portal steps
              # when it cannot — the builder must not author a fetch for a
              # source that only exists behind a browser download.
              "verification", "access", "accessWhy", "downloadSteps",
              # The Discovery Catalog coordinate, and whether Curio downloads it: a
              # builder must not write fetch code for a row Curio downloads.
              "sourceId", "resourceId", "acquirable", "discoverySource",
              # What an endpoint's request answers with, and where it lies.
              *agents_content.ENDPOINT_FIELDS)}
            for pick in picks
        ],
    }


# ── initiation ───────────────────────────────────────────────────────────────


def initiate(
    user_key: str,
    project_id: str,
    node: dict,
    *,
    config,
    parent_manifest,
    parent_coord: str,
    parent_execution_id: str,
    parent_attachment_id: str | None = None,
    mission: str | None = None,
    catalog_rows: list | None = None,
    asker=None,
    lookups=None,
    unlisted=(),
) -> dict:
    """Run ONE ``dataset.discover`` delegation for *node* and leave its
    candidates awaiting the user in that node's own Dataset Finder chat, and
    in the chat of *parent_attachment_id*, which asked for them
    (:func:`_mirror_candidates_turn`).

    *unlisted* are the ids the node names that the asker's listing holds
    none of (``grounding.unlisted_named``), which its Finder's task names
    as ones its listing holds no dataset by (``delegates.named_not_listed``,
    through the enrichment every ask of a Finder goes through,
    ``delegates._dataset_discover_inputs``): told nothing, it took a row of
    the listing for what the node names (dev check of 11-30, side finding 2).

    *asker* is the person the run is for, which a Solve's thread names (its
    ``acting_user``) where no request does: the delegated run holds the
    skills of the dataflow's packages as that person's runs do
    (``delegation.run_delegate``), and the portals are searched for it as that
    person, holding *lookups*, the Solve batch's lock on its reads of the
    account's store, when it gives one.

    Server-initiated: the model does not choose this, which is why the Dataset
    Finder is a declared hard dependency of both composites (``DEC-068``'s
    criterion, memo dev/126 §A). Every piece is the existing one — the node's
    attachment comes from the plan-apply helper, the delegate's catalog input
    and reply schema from the ``DEC-063`` enrichment, the two-lane part from
    the runtime mint (ungrounded catalog rows dropped, external rows carrying
    the ``DEC-053`` verdict), and the trace from the dev/72 delegation home.

    Returns ``{"status": "awaiting" | "no-candidates" | "unavailable",
    "attachmentId", "candidates", "detail"}``, or ``picked`` (:data:`PICKED`)
    when the user picked a source on a card the Finder offered before, while
    it searched: the card it found is not offered over the pick. Never raises
    into the caller's action: an unavailable specialist is reported, not
    thrown.
    """
    from utk_curio.backend.app.projects import storage as projects_storage

    node_id = str(node.get("id") or "")
    if not node_id:
        return {"status": "unavailable", "attachmentId": None,
                "detail": "the node has no id"}
    # The agent the parent asks for datasets, among the dataflow's installed
    # agents: the one this node's own attachment is of.
    resolution = delegation.resolve(
        user_key, project_id, parent_manifest, DISCOVER
    ) if parent_manifest is not None else None
    if resolution is None or resolution.outcome != "ok":
        outcome = getattr(resolution, "outcome", "unresolvable")
        name = getattr(getattr(resolution, "manifest", None), "name", None)
        existing = finder_attachment(
            projects_storage.read_spec(user_key, project_id), node_id, user_key=user_key,
        )
        return {"status": "unavailable", "attachmentId": (existing or {}).get("attachmentId"),
                "detail": (f"the {name} could not be resolved ({outcome})" if name
                           else f"no installed agent declares {DISCOVER} ({outcome})")}
    finder_name = getattr(resolution.manifest, "name", None) or resolution.coord
    attached = _attach_the_finder(user_key, project_id, node, resolution, finder_name)
    if attached["status"] != "ok":
        return attached
    attachment_id, spec = attached["attachmentId"], attached["spec"]
    loop_ctx: dict = {
        "attachment_id": parent_attachment_id,
        "manifest": parent_manifest,
        "target": {"kind": "node", "targetId": node_id},
        "asker": asker, "lookups": lookups,  # whom the portals are searched as, and the batch's lock
    }
    inputs = {
        "mission": (mission or str(node.get("goal") or "") or "").strip()[:2000],
        "nodeId": node_id,
    }
    if catalog_rows is None:
        # dev/126: a caller that held a request context listed the rows there
        # (a detached Solve job has none); one listing serves the child's
        # input and the check of its candidates.
        try:
            catalog_rows = tools._catalog_listing_rows(user_key, project_id, {})
        except Exception:  # noqa: BLE001
            log.warning("Catalog listing unavailable for the candidates of node %s",
                        node_id, exc_info=True)
            catalog_rows = []
    composed = node_context.compose_node_context(user_key, project_id, spec, node_id, reader=asker)
    if composed is not None:
        inputs["nodeContext"] = composed
    inputs = delegates._enriched_delegate_inputs(
        user_key, project_id, loop_ctx, DISCOVER, inputs, catalog_rows=catalog_rows, delegate=resolution.manifest,
        unlisted=list(unlisted or ()),
    )
    status, text, _child, _home = delegates._run_delegate_traced(
        user_key, project_id, resolution.coord, DISCOVER, inputs, config,
        parent_execution_id=parent_execution_id,
        parent_coord=parent_coord,
        attachment_id=parent_attachment_id,
        # The Finder's chat names the agent that asked, as its manifest does.
        parent_name=getattr(parent_manifest, "name", None),
        node_id=node_id,
        asker=asker,
    )
    if status != "ok":
        return {"status": "unavailable", "attachmentId": attachment_id,
                "detail": f"the {finder_name} run failed: {(text or '')[:200]}"}
    # A reply whose candidates block does not parse: the same Finder, with
    # the same inputs, is asked once more for the block, the parse error named.
    text = delegates._asked_again_for_the_block(text, lambda extra: delegates._run_delegate_traced(
        user_key, project_id, resolution.coord, DISCOVER, {**inputs, **extra}, config,
        parent_execution_id=parent_execution_id, parent_coord=parent_coord, attachment_id=parent_attachment_id,
        parent_name=getattr(parent_manifest, "name", None), node_id=node_id, asker=asker,
    )[:2])
    part, model_text, outcome = delegates._mint_candidates_from_delegate(
        loop_ctx, text, catalog_rows, name=finder_name,
    )
    if part is None:
        # No card shows its candidates: its chat says what it found and why
        # none is offered, below its reply.
        delegates.say_no_card(user_key, project_id, _home or attachment_id, loop_ctx.get(delegates.NO_CARD),
                              label=node_label(user_key, project_id, node))
        return {"status": "no-candidates", "attachmentId": attachment_id,
                "detail": model_text[:300]}
    if _picked(source_record(projects_storage.read_spec(user_key, project_id), node_id, user_key=user_key)):
        # The user picked a row of a card the Finder offered before, while
        # it ran: the pick is the node's source, and no card is offered over
        # it (:func:`mark_candidates_pending` keeps it too).
        return {"status": PICKED, "attachmentId": attachment_id,
                "detail": "a source was picked while its Finder searched"}
    total = _offer_the_card(user_key, project_id, node, part, attachment_id, parent_attachment_id,
                            coord=resolution.coord, finder_name=finder_name)
    return {"status": "awaiting", "attachmentId": attachment_id,
            "candidates": total,
            "detail": f"{_counted(total)} awaiting your selection"}


def _attach_the_finder(user_key: str, project_id: str, node: dict, resolution, finder_name: str) -> dict:
    """The node's own attachment of the Finder *resolution* names, made when
    the node has none: ``{"status": "ok", "attachmentId", "spec"}``, or
    :func:`initiate`'s ``unavailable`` answer.

    The attachment is a read-modify-write of the spec, and a Solve batch runs
    its nodes in a worker pool: under the project's own spec lock, so two
    data-loading nodes resolving at once cannot lose each other's attachment
    (dev/124's chokepoint, dev/118's pool)."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.projects import storage as projects_storage

    # Read before the spec lock, which the package store's own lock must not nest in.
    templates = packages_services.roster_templates(user_key, project_id)
    with projects_storage.spec_write_lock(user_key, project_id):
        spec = dataflow_docs.live(user_key, project_id)
        if spec is None:
            return {"status": "unavailable", "attachmentId": None,
                    "detail": "the project spec is unavailable"}
        attached = plans._attach_node_agent(
            user_key, spec, resolution.coord.split("@", 1)[0], str(node.get("id") or ""), node.get("type"),
            templates=templates,
        )
        attachment_id = attached.get("attachmentId")
        if not attachment_id:
            return {"status": "unavailable", "attachmentId": None,
                    "detail": f"no {finder_name} on this node: {attached.get('reason')}"}
        if attached.get("status") == "attached":
            # Persist BEFORE the delegate runs: the dev/72 home lookup reads
            # the saved spec, and the trace turns belong in this session.
            dataflow_docs.write(user_key, project_id, spec, dataflow_docs.by_agent(resolution.coord, user_key, "dataset"))
    return {"status": "ok", "attachmentId": attachment_id, "spec": spec}


def _offer_the_card(user_key: str, project_id: str, node: dict, part: dict, attachment_id: str,
                    parent_attachment_id: str | None, *, coord: str, finder_name: str) -> int:
    """Offer the candidates card *part*, under an id of its own, in the
    Finder's chat and in the chat of *parent_attachment_id*, which asked for
    it, and leave the Finder's record waiting for its pick. Returns how many
    rows it holds."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage as projects_storage

    total = sum(len(rows) for rows in (part.get("lanes") or {}).values())
    # The card's own id, the same in the Finder's chat and the chat that asked.
    part["discoveryId"] = new_discovery_id()
    _append_candidates_turn(user_key, project_id, attachment_id, node, part, total)
    if parent_attachment_id and parent_attachment_id != attachment_id:
        _mirror_candidates_turn(
            user_key, project_id, parent_attachment_id, attachment_id, node, part, total, finder_name=finder_name,
        )
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is not None:
            mark_candidates_pending(
                fresh, attachment_id, count=total,
                asked_by=parent_attachment_id if parent_attachment_id != attachment_id else None,
                discovery_id=part["discoveryId"],
            )
            dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_agent(coord, user_key, "dataset"))
    return total


def _append_candidates_turn(
    user_key: str, project_id: str, attachment_id: str, node: dict, part: dict, total: int
) -> None:
    """Put the two-lane card in the node's Dataset Finder chat, where the
    user selects and where the agent that owns discovery lives, under one
    line that counts the candidates and names *node* as its header does. The
    line is in the Finder's model context. Read outside the spec lock: a node
    with no title is named by its template's label, from the package store."""
    from utk_curio.backend.app.projects import storage as projects_storage

    try:
        spec = projects_storage.read_spec(user_key, project_id)
        record = attachments.get_attachment(spec or {}, attachment_id) or {}
        session_id = record.get("sessionId")
        if not isinstance(session_id, str):
            return
        label = labels.on_a_word(node_label(user_key, project_id, node), 120)
        sessions.append_turns(
            user_key, project_id, session_id, attachment_id,
            [sessions.make_turn(
                "agent",
                f"I found {_counted(total)} for {label}. Pick one with Use this source.",
                content=[part],
            )],
        )
    except Exception:  # noqa: BLE001
        log.warning("Could not append the candidates turn for attachment %s",
                    attachment_id, exc_info=True)


def node_label(user_key: str, project_id: str, node: dict | None) -> str:
    """The name the node's header shows (``labels.node_label``): its title,
    else its template's label, read only when it has no title."""
    from utk_curio.backend.app.execution import node_names

    title = node_names.saved_node_title(node) if isinstance(node, dict) else ""
    return title or labels.node_label(node, templates=node_names.template_labels(user_key, project_id))


def _mirror_candidates_turn(
    user_key: str, project_id: str, asker_id: str, finder_id: str, node: dict, part: dict, total: int,
    *, finder_name: str,
) -> None:
    """The same candidates in the chat that asked for them (*asker_id*, the
    agent whose Solve or Build & validate reached the node): one line that
    asks for the node's source and counts what its Dataset Finder found
    ("Pick a source for **CPL branches**. Its Dataset Finder found 4."),
    which the asking agent's next runs read in their context, and the card, a
    ``sourcePick`` part, its rows in the Finder's card's order. The card is no
    text, so no run reads it (``sessions.context_messages``), and its pick
    posts on the route of the Finder (*finder_id*), which records it. Read
    outside the spec lock: a node with no title is named by its template's
    label, from the package store."""
    from utk_curio.backend.app.projects import storage as projects_storage

    try:
        spec = projects_storage.read_spec(user_key, project_id)
        session_id = (attachments.get_attachment(spec or {}, asker_id) or {}).get("sessionId")
        if not isinstance(session_id, str):
            return
        node_id = str(node.get("id") or "")
        label = labels.on_a_word(node_label(user_key, project_id, node), 120)
        sessions.append_turns(
            user_key, project_id, session_id, asker_id,
            [sessions.make_turn(
                "agent",
                f"Pick a source for **{label}**. Its {finder_name} found {total}.",
                content=[{
                    "type": "sourcePick",
                    "finderAttachmentId": finder_id,
                    "nodeId": node_id,
                    "nodeLabel": label,
                    **({"discoveryId": part["discoveryId"]} if part.get("discoveryId") else {}),
                    "lanes": part.get("lanes") or {},
                    # Its lanes and its rows as the Finder's card draws them,
                    # best first.
                    **({"laneOrder": part["laneOrder"]} if part.get("laneOrder") else {}),
                    **({"rowOrder": part["rowOrder"]} if part.get("rowOrder") else {}),
                }],
            )],
        )
    except Exception:  # noqa: BLE001 - the Finder's own chat holds the card either way
        log.warning("Could not put the candidates of node %s in the chat of %s",
                    node.get("id"), asker_id, exc_info=True)


def _rows_in(part: dict) -> int:
    """How many candidate rows the card *part* holds."""
    return sum(len(rows) for rows in (part.get("lanes") or {}).values() if isinstance(rows, list))


def _offered_part(user_key: str, project_id: str, finder: dict) -> dict | None:
    """The candidates card the Finder *finder* offers now, as its chat holds
    it: the one its record names (``discoveryId``), else, for a record written
    before cards had ids, the newest. None when its chat holds none."""
    session_id = finder.get("sessionId")
    if not isinstance(session_id, str):
        return None
    record = finder.get(RECORD_KEY) if isinstance(finder.get(RECORD_KEY), dict) else {}
    offered = record.get("discoveryId")
    cards = [
        part for turn in sessions.read_turns(user_key, project_id, session_id)
        for part in (turn.get("content") or [])
        if isinstance(part, dict) and part.get("type") == "datasetCandidates"
    ]
    if offered:
        return next((part for part in reversed(cards) if part.get("discoveryId") == offered), None)
    return cards[-1] if cards else None


def _finder_name(user_key: str, finder: dict) -> str:
    """The name of the Finder *finder*, as its manifest gives it."""
    coord = str(finder.get("coord") or "")
    return spec_reads._agent_name(user_key, coord) or coord.split("@", 1)[0] or "Dataset Finder"


def ask_again(user_key: str, project_id: str, node: dict, asker_id: str) -> bool:
    """A Solve or Build & validate of the chat of *asker_id* reached *node*,
    whose candidates already wait for the user's pick, which another chat
    asked for: this chat gets the card on offer too, the same card with the
    same id, under the same line (:func:`_mirror_candidates_turn`), and joins
    the record's askers, so it waits for the pick as well. The node's Finder,
    and a chat already among the askers, get nothing. No model is asked.
    Returns whether the chat got the card."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage as projects_storage

    node_id = str(node.get("id") or "")
    try:
        spec = projects_storage.read_spec(user_key, project_id)
        finder = finder_attachment(spec, node_id, user_key=user_key) or {}
        finder_id = finder.get("attachmentId")
        record = finder.get(RECORD_KEY) if isinstance(finder.get(RECORD_KEY), dict) else None
        if (not finder_id or asker_id == finder_id or source_wait(record) != WAITS_FOR_PICK
                or asker_id in askers_of(record)):
            return False
        if not isinstance((attachments.get_attachment(spec, asker_id) or {}).get("sessionId"), str):
            return False
        part = _offered_part(user_key, project_id, finder)
        if part is None:
            return False
        # Its rows say what the dataflow holds now, not when it was offered.
        part = card_as_held(part, held_datasets(spec))
        # The card first, then the record: a tab that sees the record name this
        # chat among the askers finds the card in it.
        _mirror_candidates_turn(
            user_key, project_id, asker_id, finder_id, node, part, _rows_in(part),
            finder_name=_finder_name(user_key, finder),
        )
        with projects_storage.spec_write_lock(user_key, project_id):
            fresh = dataflow_docs.live(user_key, project_id)
            fresh_finder = attachments.get_attachment(fresh or {}, finder_id) if fresh is not None else None
            state = (fresh_finder or {}).get(RECORD_KEY)
            if not isinstance(state, dict) or state.get("discoveryId") != record.get("discoveryId"):
                return True
            askers = askers_of(state)
            if asker_id not in askers:
                _set_askers(state, [*askers, asker_id])
                fresh_finder["revision"] = int(fresh_finder.get("revision", 1)) + 1
                dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))
        return True
    except Exception:  # noqa: BLE001 - the Finder's own chat holds the card either way
        log.warning("Could not put the candidates of node %s in the chat of %s", node_id, asker_id, exc_info=True)
        return False


def finds_for_its_node(user_key: str, project_id: str, attachment_id: str) -> bool:
    """Whether the agent of *attachment_id* is the Dataset Finder of the node
    it is on, whose chat's card that node's source waits on
    (:func:`offer_from_chat`). False when the dataflow cannot be read."""
    from utk_curio.backend.app.projects import storage as projects_storage

    try:
        spec = projects_storage.read_spec(user_key, project_id)
    except Exception:  # noqa: BLE001 - a dataflow that cannot be read finds for no node
        log.warning("Could not read dataflow %s", project_id, exc_info=True)
        return False
    target = (attachments.get_attachment(spec or {}, attachment_id) or {}).get("target") or {}
    if target.get("kind") != "node" or not target.get("targetId"):
        return False
    return (finder_attachment(spec, target["targetId"], user_key=user_key) or {}).get("attachmentId") == attachment_id


def offer_from_chat(user_key: str, project_id: str, attachment_id: str, part: dict, *, follow=None) -> None:
    """The chat reply of *attachment_id* offered the candidates card *part*,
    which carries its id (``discoveryId``). When that agent is its node's
    Dataset Finder, the record names the card as the one on offer now
    (:func:`note_offer`); while the node waits for the user's pick, or for
    the user's ask for another search, which this card answers, the chats
    that asked get the same card first. *follow* ``(user_key, project_id,
    spec)``, the
    plans' waits (``simulation.follow_the_sources``, which the chat's turn
    hands it), runs in the same write: a plan that waited for the search
    waits for the card's pick now, and its pause says so. Any other chat's
    card changes nothing. Never raises: the card is in the Finder's chat
    either way."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage as projects_storage

    discovery_id = part.get("discoveryId") if isinstance(part, dict) else None
    if not discovery_id:
        return
    try:
        spec = projects_storage.read_spec(user_key, project_id)
        record = attachments.get_attachment(spec or {}, attachment_id) or {}
        target = record.get("target") or {}
        node_id = target.get("targetId")
        if target.get("kind") != "node" or not node_id:
            return
        if (finder_attachment(spec, node_id, user_key=user_key) or {}).get("attachmentId") != attachment_id:
            return
        node = next(
            (n for n in ((spec or {}).get("dataflow") or {}).get("nodes") or []
             if isinstance(n, dict) and n.get("id") == node_id),
            {"id": node_id},
        )
        state = record.get(RECORD_KEY) if isinstance(record.get(RECORD_KEY), dict) else None
        if source_wait(state) in (WAITS_FOR_PICK, WAITS_FOR_SEARCH):
            for asker in askers_of(state):
                if asker != attachment_id:
                    _mirror_candidates_turn(
                        user_key, project_id, asker, attachment_id, node, part, _rows_in(part),
                        finder_name=_finder_name(user_key, record),
                    )
        with projects_storage.spec_write_lock(user_key, project_id):
            fresh = dataflow_docs.live(user_key, project_id)
            if fresh is not None and note_offer(fresh, attachment_id, discovery_id, count=_rows_in(part)) is not None:
                if follow is not None:
                    follow(user_key, project_id, fresh)
                dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))
    except Exception:  # noqa: BLE001
        log.warning("Could not record the candidates card of attachment %s", attachment_id, exc_info=True)


# ── a Finder that found no usable source ─────────────────────────────────────


def found_nothing_said(finder_name: str | None, *, rounds: int = 0) -> str:
    """Why a loader waits when its Dataset Finder found no usable source and
    nothing is tied to it, and what the user does with the controls on
    screen: ask that Finder in its chat for another search, then pick a
    source on the card it offers. The record's ``detail``, which a plan's
    pause, a row's Solve, Solve this node and a Solve all say. When the few
    rounds another source the check accepts gave it failed (*rounds* of
    them, ``grounding._rounds_at_most``), it says that too, and that a
    dataset added to the dataflow ends the wait as well (:func:`search_ended`)."""
    name = (finder_name or "").strip() or "Dataset Finder"
    if rounds > 0:
        built = "its round" if rounds == 1 else f"its {rounds} rounds"
        return (f"its {name} found no usable source, and {built} built from the other sources at hand failed, "
                "so ask it in its chat for another search, then pick a source on its card, "
                "or add a dataset to the dataflow")
    return (f"its {name} found no usable source, so ask it in its chat for another search, "
            "then pick a source on its card")


def mark_found_nothing(spec: dict, attachment_id: str, *, detail: str, listed, asked_by: str | None = None,
                       rounds: int = 0) -> dict | None:
    """Record that the node's Dataset Finder *attachment_id*, asked before
    the node's first round, found no usable source while nothing is tied to
    the node: the node waits for another search (``found-nothing``, which
    :func:`source_wait` reads as ``search``), with why (*detail*), the chat
    that asked (*asked_by*) beside the chats that asked before, which the
    card a search in the Finder's chat offers next reaches (:func:`offer_from_chat`),
    and the datasets the dataflow lists now (*listed*, :func:`listed_of`), so
    that one it lists since ends the wait (:func:`search_ended`). The few
    rounds another source gave the
    node, when they failed first (*rounds*), are kept as ``roundsFailed``,
    which a plan's pause says. A card the record named, offered while nothing
    waited, stays named, so a pick on it is read against it. A pick, or
    candidates that wait, that came while the Finder ran is never written
    over: None then, as when *attachment_id* is no attachment of *spec*."""
    record = attachments.get_attachment(spec, attachment_id)
    if record is None:
        return None
    current = record.get(RECORD_KEY)
    if isinstance(current, dict) and current.get("status") in (
        STATE_RESOLVED, STATE_CANDIDATES_PENDING, STATE_AWAITING_INSTALL,
    ):
        return None
    state: dict = {
        "status": STATE_FOUND_NOTHING, "detail": str(detail or "")[:300], "recordedAt": _now(),
        "dataflowDatasets": sorted(str(dataset_id) for dataset_id in listed or ()),
    }
    offered = current.get("discoveryId") if isinstance(current, dict) else None
    if isinstance(offered, str) and offered:
        state["discoveryId"] = offered
    if rounds > 0:
        state["roundsFailed"] = int(rounds)
    _set_askers(state, [asker for asker in (*askers_of(current), asked_by) if asker and asker != attachment_id])
    record[RECORD_KEY] = state
    record["revision"] = int(record.get("revision", 1)) + 1
    return state


def search_ended(finder: dict | None, listed, *, spec: dict | None = None) -> bool:
    """Whether the wait of the node of the Dataset Finder *finder*, whose
    search found no usable source, ended since, by what the dataflow lists
    (*listed*, :func:`listed_of`): a dataset it did not list when the Finder
    found nothing (her Add to project), which is tied to every loader of it
    (``grounding.datasets_tied_to``), so the node's rounds may load it. While
    the dataflow has editors, a ref an editor's tab wrote into its doc ends
    no wait. The plan's ledger and a Solve's resolver read it alike: the node
    waits for nothing, and its rounds run. A loader that names datasets, as
    *spec* holds it now (``source_grounding.dataset_ids_named_by``), is tied
    to those alone, the choices of a widget an input picks for among them,
    so only one of those listed since ends its wait, whatever it named when
    its Finder found nothing. False for any other record."""
    state = (finder or {}).get(RECORD_KEY)
    if not isinstance(state, dict) or state.get("status") != STATE_FOUND_NOTHING:
        return False
    then = state.get("dataflowDatasets")
    if not isinstance(then, list):
        return False
    since = {str(dataset_id) for dataset_id in listed or ()} - {str(dataset_id) for dataset_id in then}
    named = (source_grounding.dataset_ids_named_by(_node_of(spec, finder), choices=True)
             if spec is not None else set())
    if named:
        since = source_grounding.named_dataset_ids(sorted(named), dict.fromkeys(since))
    return bool(since)


def rounds_failed(finder: dict | None) -> int:
    """How many of the few rounds another source gave the node of the Dataset
    Finder *finder* failed before it waited for another search
    (:func:`mark_found_nothing`'s ``roundsFailed``): 0 when it waits with no
    round run, or waits for nothing."""
    state = (finder or {}).get(RECORD_KEY)
    count = state.get("roundsFailed") if isinstance(state, dict) and state.get("status") == STATE_FOUND_NOTHING else None
    return count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0


def searches_ended(spec: dict | None, listed) -> bool:
    """Whether the wait of any node of *spec* for another search ended, by
    what the dataflow lists (*listed*, :func:`listed_of`; :func:`search_ended`)."""
    return any(search_ended(record, listed, spec=spec) for record in attachments.list_attachments(spec or {}))


def wait_for_another_search(user_key: str, project_id: str, node: dict, *, asked_by: str | None = None,
                            rounds: int = 0) -> dict | None:
    """The node's Dataset Finder, asked before the node's first round, found
    no usable source, and nothing is tied to the node, so no round could
    pass, or the few rounds another source the check accepts gave it failed
    (*rounds* of them): the node waits for another search
    (:func:`mark_found_nothing`), and why says both (:func:`found_nothing_said`),
    written on the dataflow as it is now, under its spec lock. The chat that
    asked (*asked_by*) says so in one line, unless it is the node's own Node
    Builder's, whose Solve this node says it in its own words. Returns the
    source resolver's answer, the node ``awaiting`` its ``search``, or None
    when nothing could be recorded: the node has no Finder any more, or a
    pick or candidates that came while the Finder ran wait now, and the
    caller goes on as for any Finder that found nothing."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage as projects_storage

    node_id = str(node.get("id") or "")
    with projects_storage.spec_write_lock(user_key, project_id):
        spec = dataflow_docs.live(user_key, project_id)
        finder = finder_attachment(spec, node_id, user_key=user_key) if spec is not None else None
        if finder is None:
            return None
        detail = found_nothing_said(_finder_name(user_key, finder), rounds=rounds)
        if mark_found_nothing(spec, finder["attachmentId"], detail=detail,
                              listed=listed_of(user_key, project_id, spec), asked_by=asked_by,
                              rounds=rounds) is None:
            return None
        dataflow_docs.write(user_key, project_id, spec, dataflow_docs.by_curio(user_key, "dataset"))
        builder = spec_reads._node_attachment_declaring(spec, "node.content.generate", node_id, user_key=user_key)
    if asked_by and asked_by not in (finder["attachmentId"], (builder or {}).get("attachmentId")):
        _say_found_nothing(user_key, project_id, asked_by, node, detail)
    return {"state": "awaiting", "detail": detail, "attachmentId": finder["attachmentId"], "wait": WAITS_FOR_SEARCH}


def join_the_search(user_key: str, project_id: str, node: dict, asker_id: str) -> bool:
    """A Solve or Build & validate of the chat of *asker_id* reached *node*,
    which waits for another search that another chat's run left it waiting
    for: this chat joins the record's askers, so the card the next search
    offers reaches it too (:func:`offer_from_chat`), and it says why once, as
    the first chat did (:func:`_say_found_nothing`), unless it is the node's
    own Node Builder's, whose Solve this node says it in its own words. The
    node's Finder, and a chat among the askers already, get nothing. No
    model is asked. Returns whether the chat joined."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage as projects_storage

    node_id = str(node.get("id") or "")
    try:
        with projects_storage.spec_write_lock(user_key, project_id):
            spec = dataflow_docs.live(user_key, project_id)
            finder = finder_attachment(spec, node_id, user_key=user_key) if spec is not None else None
            state = (finder or {}).get(RECORD_KEY)
            if (finder is None or asker_id == finder.get("attachmentId") or source_wait(state) != WAITS_FOR_SEARCH
                    or asker_id in askers_of(state)):
                return False
            if not isinstance((attachments.get_attachment(spec, asker_id) or {}).get("sessionId"), str):
                return False
            _set_askers(state, [*askers_of(state), asker_id])
            finder["revision"] = int(finder.get("revision", 1)) + 1
            dataflow_docs.write(user_key, project_id, spec, dataflow_docs.by_curio(user_key, "dataset"))
            builder = spec_reads._node_attachment_declaring(spec, "node.content.generate", node_id, user_key=user_key)
            detail = str(state.get("detail") or "")
        if asker_id != (builder or {}).get("attachmentId"):
            _say_found_nothing(user_key, project_id, asker_id, node, detail)
        return True
    except Exception:  # noqa: BLE001 - the node waits either way, as its pause or its row says
        log.warning("Could not add the chat of %s to those that asked for node %s", asker_id, node_id, exc_info=True)
        return False


def _say_found_nothing(user_key: str, project_id: str, asker_id: str, node: dict, detail: str) -> None:
    """One line in the chat that asked (*asker_id*), the agent whose Solve or
    Build & validate reached the node: the node needs a source, and
    *detail*, why its Finder offers no card and what to do. A card's chat
    gets its line with the card (:func:`_mirror_candidates_turn`); this one
    has none. Read outside the spec lock, as that line is."""
    from utk_curio.backend.app.projects import storage as projects_storage

    try:
        spec = projects_storage.read_spec(user_key, project_id)
        session_id = (attachments.get_attachment(spec or {}, asker_id) or {}).get("sessionId")
        if not isinstance(session_id, str):
            return
        label = labels.on_a_word(node_label(user_key, project_id, node), 120)
        sessions.append_turns(
            user_key, project_id, session_id, asker_id,
            [sessions.make_turn("agent", f"**{label}** needs a source: {detail}.")],
        )
    except Exception:  # noqa: BLE001 - the node waits either way, as its pause or its row says
        log.warning("Could not say in the chat of %s that node %s has no source", asker_id, node.get("id"),
                    exc_info=True)
