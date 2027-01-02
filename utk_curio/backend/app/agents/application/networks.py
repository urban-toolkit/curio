"""The lines an Autark map draws, as ``network.check`` checks them and
``network.fix`` mends them (``proposals/network_fixes.py``), and the features
of a map a Map Editor feeds, as ``view.select`` picks them, the lines in the
problems of a network among them.

A map shows a Map Editor's edits before any run (``editFeedsOf`` in
``utils/editFeatures/mapEditsPreview.ts``), so each tool reads the Map
Editor's stored input with the edits its code holds now, never its stored
output, which every edit leaves behind. A map no Map Editor feeds is read from
its own stored input. Which of them bring the layer a call names is
:func:`map_of` and :meth:`DrawnMap.feeds_of`; whose results they are is
``node_outputs.for_everyone``, since everyone in the dataflow sees what comes
of each tool. The sandbox's read ``map.network`` makes each read
(:func:`ask`), the geometry among it: this process opens no node data.

What ``network.check`` answers holds ids, numbers, the kinds of the problems,
the names of nodes, layers and the key column, and, of the lines a problem
names, their values that say something in words, such as a note, which tell a
mistake from a place that is none (``notes``); nothing else of the data, and no
saved key of the asker's. Its counts are in its ``summary`` alone, which is
written to the user who asked, and in the card it leaves in the chat
(``domain/networks.py``), which holds no value of the data; the rest is for the
agent, most of it what its next calls take.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import Callable, Optional

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application.errors import Refused
from utk_curio.backend.app.agents.domain import agent_text, contracts, labels, map_edits, network_fixes, networks
from utk_curio.backend.app.collaboration import dataflow_docs

TOOL = networks.TOOL
#: What the call takes.
PARAMS = ("nodeId", "layer", "key", "tolerance", "kind", "from")
#: The bounds of ``tolerance``, in metres (``sandbox/reads/networks.py``).
LEAST_TOLERANCE, MOST_TOLERANCE = 0.5, 10
#: The sandbox's refusals of an input whose stored output is not there.
_NO_OUTPUT = ("no-input", "not-found")


# ── what a document draws ────────────────────────────────────────────────────

def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _table_named(ref) -> Optional[str]:
    """The table *ref* names, a chip left in it read as the table it stands
    for (``autkDocumentViews.ts``'s ``tableNamed``)."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    chip = re.match(r"^\[!!\s*(.*?)\s*!!\]$", ref.strip())
    named = re.sub(r"^input\s+(\d+)$", r"input_\1", chip.group(1)) if chip else ref.strip()
    return named or None


def part_of(table: Optional[str]) -> Optional[int]:
    """The input an Autark table is, ``input_<n>``; None for any other."""
    prefix = contracts.INPUT_TABLE_PREFIX
    if table and table.startswith(prefix) and table[len(prefix):].isdigit():
        return int(table[len(prefix):])
    return None


@dataclass(frozen=True)
class Table:
    """A table a view of an Autark document reads: its *name*; *one*, the name
    of the input its chip is of, which a tab reads it by instead when that
    input is one table (:meth:`settled`), None when the document writes no
    such chip; its *title*; the *fields* a selection in it goes by; the
    *workspace* it is in, None for the default one; the *view* that reads it,
    by its id, None in a node of one view; all a call may name it by; and the
    one of these *names* that is as *written*, a chip's own words."""

    name: Optional[str]
    one: Optional[str] = None
    title: Optional[str] = None
    fields: tuple = ()
    workspace: Optional[str] = None
    view: Optional[str] = None
    names: frozenset = frozenset()
    written: Optional[str] = None

    def settled(self, one_tables: list) -> Optional[str]:
        """The name a tab reads this table by, *one_tables* saying which of
        the node's inputs are one table (:func:`one_tables`)."""
        place = part_of(self.one)
        return self.one if place is not None and place < len(one_tables) and one_tables[place] else self.name


@dataclass(frozen=True)
class DocumentView:
    """A ``map`` or a ``plot`` of an Autark document, as *kind* says: its
    *id*, None for one that gives none, and the tables it reads."""

    kind: str
    id: Optional[str]
    tables: tuple


def _views_in(document: dict) -> list:
    """The maps of *document*, then its plots, each ``(kind, entry, refs)``,
    *refs* the entries that name its tables."""
    views = [("map", entry, _as_list(entry.get("layerRefs"))) for entry in _as_list(document.get("map"))
             if isinstance(entry, dict)]
    views += [("plot", entry, [entry]) for entry in _as_list(document.get("plot")) if isinstance(entry, dict)]
    return [(kind, entry, [ref for ref in refs if isinstance(ref, dict)]) for kind, entry, refs in views]


def _ref_at(views: list, at: int, place: int):
    """What the view *at* of *views* names as its table *place*, None when
    this reading of the document has no such place."""
    refs = views[at][2] if at < len(views) else []
    return refs[place].get("dataRef") if place < len(refs) else None


def document_views(workflow, node) -> Optional[list]:
    """The views of the document of *node*, an Autark node of *workflow*
    (:class:`DocumentView`), its chips replaced as a tab replaces them before
    it draws (``code_references.resolve_references``), a layer's by the
    layer's name and, for :attr:`Table.one`, by its input's. None for a
    document that does not read as JSON."""
    from utk_curio.backend.app.execution.autk_spec_kind import _workspace_of
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders
    from utk_curio.backend.app.execution.workflow_spec import code_references_and_problems

    text = str(node.content or "")
    slots = sorted(set(workflow.input_slots(node.id)))

    def read(code: str) -> Optional[list]:
        try:
            document = json.loads(with_chip_placeholders(code))
        except ValueError:
            return None
        return _views_in(document) if isinstance(document, dict) else None

    def resolved(data_type: str) -> Optional[list]:
        code, _problems = code_references_and_problems(
            text, node.widgets, "json", slots, node.selections, input_scenarios=workflow.input_scenarios(node.id),
            picked={slot: {"dataType": data_type} for slot in slots}, widgets_tab=node.widgets_tab,
            may_stay_empty=node.may_stay_empty)
        return read(code)

    written = read(text)
    if written is None:
        return None
    named, one_table = resolved("") or written, resolved("geodataframe") or written
    views = []
    for at, (kind, entry, refs) in enumerate(named):
        view_id = entry["id"] if isinstance(entry.get("id"), str) and entry["id"] else None
        tables = []
        for place, ref in enumerate(refs):
            name, one = _table_named(ref.get("dataRef")), _table_named(_ref_at(one_table, at, place))
            title = ref["title"] if kind == "map" and isinstance(ref.get("title"), str) and ref["title"] else None
            as_written = _ref_at(written, at, place)
            fields = ref.get("selectFields")
            tables.append(Table(
                name, one if one != name else None, title,
                tuple(fields) if isinstance(fields, list) and all(isinstance(f, str) and f for f in fields) else (),
                _workspace_of(entry), view_id if len(named) > 1 else None,
                frozenset(filter(None, (name, one, title, _table_named(as_written),
                                        as_written if isinstance(as_written, str) else None))),
                _table_named(as_written) or name,
            ))
        views.append(DocumentView(kind, view_id, tuple(tables)))
    return views


# ── what feeds a map ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Feed:
    """A stored input whose layers a map draws: that of the Map Editor
    *node_id*, with the edits its code holds, as *reading* gives them
    (``map_edits.read``), which reach the map on its input *place*; or, with
    no *reading*, the map's own."""

    node_id: str
    reading: Optional[dict] = None
    place: Optional[int] = None


@dataclass(frozen=True)
class DrawnMap:
    """What the maps of the node *node_id* draw: the *tables* of their layers,
    None for a map nobody has written, which draws every layer it is given;
    how many *inputs* the node has, and its *feeds*, each Map Editor that
    feeds it with nothing between, then its own input when that is not all of
    it. For a Map Editor no map shows, *node_id* and *tables* are None."""

    node_id: Optional[str]
    tables: Optional[tuple]
    inputs: int
    feeds: tuple

    def feeds_of(self, tables) -> list:
        """The feeds that may bring *tables*, in order: where the node has
        several inputs, those of the input each table names, when each names
        one, the node's own for an input no Map Editor is on."""
        places = {part_of(table.one or table.name) for table in tables} if self.inputs > 1 else {None}
        if None in places:
            return list(self.feeds)
        editors = [feed for feed in self.feeds if feed.place in places]
        own = [feed for feed in self.feeds if feed.reading is None] if places - {feed.place for feed in editors} else []
        return editors + own or list(self.feeds)

    def table_of(self, layer: str, workspace: Optional[str] = None) -> Optional[Table]:
        """The table a tab reads the layer *layer* of *workspace* by, as the
        sandbox names the two, in the first view that selects in it, else in
        the first that draws it; None for a map nobody has written. The
        sandbox reads the field a selection goes by off the same one
        (``MapLayers.shown``)."""
        shown = [table for table in self.tables or () if table.workspace == workspace and layer in (table.name, table.one)]
        return min(shown, key=lambda table: not table.fields, default=None)


def _shown_by(user_key: str, project_id: str, workflow, node) -> Optional[DrawnMap]:
    """What the maps of *node* draw, None when it draws none."""
    from utk_curio.backend.app.projects import dashboard_payload
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    saved, packages = {"type": node.raw_type, "content": node.content}, TemplateGrammars.for_account(user_key)
    if not dashboard_payload._is_autark_node(saved, packages):
        return None
    tables = None
    if not dashboard_payload.draws_a_starter(saved, packages):
        tables = tuple(table for view in document_views(workflow, node) or [] if view.kind == "map"
                       for table in view.tables if table.name)
        if not tables:
            return None
    nodes = {one.id: one for one in workflow.nodes}
    slots = workflow.input_slots(node.id)
    inputs = sorted(set(slots))
    feeds = [Feed(source, map_edits.read(nodes[source].content), inputs.index(slot))
             for source, slot in zip(workflow.upstream_nodes(node.id), slots)
             if source in nodes and map_edits.is_map_edits(user_key, project_id, nodes[source].raw_type)]
    if not slots or len(feeds) < len(slots):
        feeds.append(Feed(node.id))
    return DrawnMap(node.id, tables, len(inputs), tuple(feeds))


def map_of(user_key: str, project_id: str, workflow, node) -> Optional[DrawnMap]:
    """What the map a call names draws: *node* itself, or for a Map Editor the
    first map it feeds with nothing between, read from that Map Editor alone.
    None when *node* is neither."""
    if not map_edits.is_map_edits(user_key, project_id, node.raw_type):
        return _shown_by(user_key, project_id, workflow, node)
    for other in workflow.nodes:
        if node.id in workflow.upstream_nodes(other.id):
            shown = _shown_by(user_key, project_id, workflow, other)
            if shown is not None:
                return replace(shown, feeds=tuple(feed for feed in shown.feeds if feed.node_id == node.id))
    return DrawnMap(None, None, 1, (Feed(node.id, map_edits.read(node.content), 0),))


# ── the read ─────────────────────────────────────────────────────────────────

def for_everyone(user_key: str, project_id: str, spec: dict, who: dict, feed: Feed) -> node_outputs.ForEveryone:
    """Whose stored input of *feed*'s node an ask of *who* reads
    (``node_outputs.for_everyone``), every output it names among it, as a run
    reads them. Raises ``NotFoundError`` for a dataflow that is not there."""
    from utk_curio.backend.app.execution.node_exec import input_names, parse_input_ref
    from utk_curio.backend.app.projects import output_reads

    return node_outputs.for_everyone(
        who, lambda person: output_reads.node_input(person, user_key, project_id, spec, feed.node_id),
        lambda ref: input_names(parse_input_ref(ref)),
    )


def one_tables(workflow, node_id: str, ref) -> list:
    """Whether each input of *node_id*, in order, is stored as one table, as
    *ref*, what reaches the node (``output_reads.node_input``), says of it: a
    tab reads such a table by its input's name."""
    from utk_curio.backend.app.execution.code_references import ONE_FRAME_TYPES

    slots = workflow.input_slots(node_id)
    ref = ref if isinstance(ref, dict) else {}
    kinds: dict = {slot: [] for slot in sorted(set(slots))}
    for slot, part in zip(slots, [ref] if len(slots) == 1 else _as_list(ref.get("data"))):
        kinds[slot].append(part.get("dataType") if isinstance(part, dict) else None)
    return [len(held) == 1 and held[0] in ONE_FRAME_TYPES for held in kinds.values()]


def reads_of(who: dict, held: node_outputs.Held) -> tuple:
    """The reads of *held*, with those of the outputs its one stored output
    names when that is a list of them, which the sandbox reads for it
    (``node_exec.wrapped_input_names``)."""
    from utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts import wrapped_names
    from utk_curio.backend.app.execution.code_references import ONE_FRAME_TYPES
    from utk_curio.backend.app.projects import output_reads

    if len(held.reads) != 1 or held.ref.get("dataType") in ONE_FRAME_TYPES:
        return held.reads
    one = held.reads[0]
    named = wrapped_names(one.file_name, one.session if one.last else None, one.saved_path)
    return held.reads + tuple(
        output_reads.output_read(who["asker"], held.dataflow, name, sign_in=None)
        for name in named or () if name != one.file_name
    )


def layers_of(workflow, drawn: DrawnMap, feed: Feed, tables, held: node_outputs.Held) -> dict:
    """What says which layers the map *drawn* draws of *held*, the stored
    input of *feed*, for the sandbox to read them as a tab does
    (``sandbox/util/map_layers.MapLayers``): those *tables* names, or every one
    *feed* brings with None."""
    ones = one_tables(workflow, feed.node_id, held.ref)
    editor = None
    if feed.reading is not None:
        editor = {"settings": feed.reading.get("settings"),
                  "circles": feed.reading.get("circles") or map_edits.circles_into(feed.node_id, workflow.edges)}

    def layer(table: Table) -> dict:
        # The sandbox settles a table a Map Editor hands on, once its edits
        # are applied.
        told = {"table": table.name if editor else table.settled(ones), "oneTable": table.one if editor else None,
                "workspace": table.workspace, "title": table.title,
                "selects": table.fields[0] if table.fields else None, "names": sorted(table.names)}
        return {key: value for key, value in told.items() if value is not None}

    return {"oneTable": ones, "editor": editor, "place": feed.place or 0, "several": drawn.inputs > 1, "among": drawn.inputs,
            "layers": None if tables is None else [layer(table) for table in tables]}


def ask(workflow, who: dict, drawn: DrawnMap, feed: Feed, tables, held: node_outputs.Held, asked: dict) -> dict:
    """What the sandbox answers *asked*, one ask of ``sandbox/reads/networks.py``,
    of the layers *tables* names that *feed* brings the map *drawn*, or of
    every one it brings with None, read from *held*
    (``output_reads.map_network``). Raises ``output_reads.MatchRefused`` when
    it refuses."""
    from utk_curio.backend.app.projects import output_reads

    reads = reads_of(who, held)
    # One read of them all: an editor's account, when a run of one made any
    # of them, never the owner's.
    whose = next((read for read in reads if read.owners), reads[0])
    return output_reads.map_network(
        held.ref, workflow.input_slots(feed.node_id), reads,
        {**layers_of(workflow, drawn, feed, tables, held), **asked},
        account=output_reads.reader_account(who["asker"], held.dataflow, whose),
    )


# ── the call ─────────────────────────────────────────────────────────────────

def lines_asked(params: dict) -> dict:
    """What a call says of the lines it wants, checked, as the sandbox's read
    takes it: the layer, the key that names each line and the tolerance,
    without those the call leaves out."""
    for name in ("layer", "key"):
        if params.get(name) is not None and not (isinstance(params[name], str) and params[name].strip()):
            raise Refused(agent_text.message("network.name-not-text", name=name), params=True)
    tolerance = params.get("tolerance")
    if tolerance is not None and (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
                                  or not LEAST_TOLERANCE <= tolerance <= MOST_TOLERANCE):
        raise Refused(agent_text.message("network.bad-tolerance", least=LEAST_TOLERANCE, most=MOST_TOLERANCE),
                      params=True)
    return {name: params[name] for name in ("layer", "key", "tolerance") if params.get(name) is not None}


def _check_asked(params: dict) -> dict:
    """The check the call asks, as the sandbox's read takes it, its
    parameters checked."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        raise Refused(agent_text.message("network.unknown-params", keys=", ".join(PARAMS),
                                         unknown=", ".join(unknown)), params=True)
    asked, kind, first = lines_asked(params), params.get("kind"), params.get("from")
    if kind is not None and kind not in networks.KINDS:
        raise Refused(agent_text.message("network.bad-kind", kinds=", ".join(networks.KINDS)), params=True)
    if isinstance(first, float) and first.is_integer():
        first = int(first)
    if first is not None and (isinstance(first, bool) or not isinstance(first, int) or first < 1):
        raise Refused(agent_text.message("network.bad-from"), params=True)
    return {**asked, **{name: value for name, value in (("kind", kind), ("from", first)) if value is not None}}


# ── why a network is not read ────────────────────────────────────────────────

def _unread(who: dict, found: node_outputs.ForEveryone, given, name: str, above: list) -> Refused:
    """Why there is no stored input to read for a check that everyone in the
    dataflow sees (*found*), *given* being what the asker's canvas holds of
    the node *name*'s input and *above* the names of the nodes that feed it."""
    if found.private is not None:
        return Refused(agent_text.message("network.private-no-saved", name=who["name"], owner=who["owner_name"]))
    if given.role == "browser":
        return Refused(agent_text.message("network.browser-only", node=name))
    if not above:
        return Refused(agent_text.message("network.nothing-feeds", node=name))
    return Refused(agent_text.message("network.no-input", node=name, above=", ".join(above)), unrun=True)


def _columns_said(meta: dict) -> str:
    """The columns that would do as the key, as the sandbox's refusal of one
    lists them in its *meta*."""
    columns = [str(column) for column in meta.get("columns") or []]
    if not columns:
        return agent_text.message("network.no-column-does")
    shown = ", ".join(columns)
    if meta.get("more"):
        shown = agent_text.message("view-select.and-more", values=shown, more=f"{meta['more']:,}")
    return agent_text.message("network.columns-that-do", columns=shown)


def _key_refusal(code: str, meta: dict) -> Optional[str]:
    """The sandbox's refusal *code* of the key column, in the agents' words,
    None for a refusal of anything else."""
    key, columns = meta.get("key"), _columns_said(meta)
    if code == "no-key":
        return agent_text.message("network.no-key", columns=columns)
    if code == "no-key-column":
        return agent_text.message("network.no-key-column", key=key, columns=columns)
    if code == "key-empty":
        return agent_text.message("network.key-empty", key=key, count=f"{meta.get('count'):,}", columns=columns)
    if code == "key-too-long":
        return agent_text.message("network.key-too-long", key=key, count=f"{meta.get('count'):,}",
                                  most=meta.get("most"), columns=columns)
    if code == "key-shared":
        return agent_text.message("network.key-shared", key=key, count=f"{meta.get('count'):,}",
                                  lines=f"{meta.get('lines'):,}", columns=columns)
    return None


def _refusal(refused, meta: dict, name: str, editor: Optional[str], above: list) -> Refused:
    """The sandbox's refusal of a check, in the agents' words: *name* names
    the node the call names, *editor* the Map Editor read, *above* the nodes
    that feed what was read."""
    code = refused.code
    in_key = _key_refusal(code, meta)
    if in_key is not None:
        return Refused(in_key, params=True)
    if code == "which-layer":
        return which_layer(name, meta.get("layers") or [])
    if code == "edits-failed":
        return Refused(agent_text.message("network.edits-failed", editor=editor or name, why=meta.get("why")))
    if code == "no-coordinate-system":
        return Refused(agent_text.message("network.no-coordinate-system", node=name))
    if code == "misplaced":
        return Refused(agent_text.message("network.misplaced", node=name))
    if code == "too-dense":
        return Refused(agent_text.message("network.too-dense", node=name))
    # A stored output past what the sandbox reads is too large too, with no
    # line counted.
    if code == "too-large" and "lines" in meta:
        return Refused(agent_text.message(
            "network.too-large", node=name, lines=f"{meta['lines']:,}", corners=f"{meta['corners']:,}",
            most_lines=f"{meta['mostLines']:,}", most_corners=f"{meta['mostCorners']:,}"))
    if code in _NO_OUTPUT:
        return Refused(agent_text.message("network.no-input", node=editor or name, above=", ".join(above)), unrun=True)
    return Refused(agent_text.message("network.read-failed", node=name, status=refused.status))


def _not_brought(name: str, wanted: Optional[str], layers: list) -> Refused:
    """Why no layer was checked: none the map draws holds lines alone, or
    none of those, *layers*, is the one the call names, *wanted*."""
    if wanted is None or not layers:
        return Refused(agent_text.message("network.no-lines", node=name))
    return Refused(agent_text.message("network.no-layer", node=name, layer=wanted,
                                      layers=", ".join(map(repr, layers))), params=True)


# ── the network a call names ─────────────────────────────────────────────────

@dataclass(frozen=True)
class Named:
    """The network a call names, nothing of it read yet: the node *node_id*
    of *workflow*, with its *name*; what its map draws (*drawn*); the *layer*
    the call gives, None when it gives none, and the *tables* of the map that
    layer may be; what a refusal calls those, or all the map draws when there
    are none (*names*); the *feeds* that may bring it, in the order they are
    read; and *name_of*, which names a node of the dataflow by its id."""

    node_id: str
    name: str
    workflow: object
    drawn: DrawnMap
    layer: Optional[str]
    tables: tuple
    names: tuple
    feeds: tuple
    name_of: Callable[[str], str]

    @property
    def misnamed(self) -> Optional[Refused]:
        """The refusal of a call that gives the layer a name the map's document
        gives none of its layers: those it gives. None for any other call. A
        name a layer has of its own besides is known once its input is read."""
        if self.layer is None or self.drawn.tables is None or self.tables:
            return None
        return Refused(agent_text.message("network.no-such-layer", node=self.name, layer=self.layer,
                                          layers=", ".join(map(repr, self.names))), params=True)

    @property
    def edited(self) -> bool:
        """Whether a Map Editor may bring the lines, into which alone a tool
        writes a change of them."""
        return any(feed.reading is not None for feed in self.feeds)

    def above(self, feed: Feed) -> list:
        """The names of the nodes that feed what *feed* reads."""
        return [self.name_of(one) for one in dict.fromkeys(self.workflow.upstream_nodes(feed.node_id))]


@dataclass(frozen=True)
class Found:
    """The network a call names, as the sandbox read it: the *feed* it was in,
    the name of that feed's Map Editor (*editor*, None when it has none),
    *who* asked, whose *results* the read took (``node_outputs.ForEveryone``),
    the sandbox's *answer* as it came, and the saved *keys* to take out of
    whatever is said of it (``redaction.redact_tree``)."""

    feed: Feed
    editor: Optional[str]
    who: dict
    results: node_outputs.ForEveryone
    answer: dict
    keys: list


def which_layer(name: str, names) -> Refused:
    """The refusal of a call that may mean more than one of the layers the
    node *name* draws: *names*, what each is called."""
    return Refused(agent_text.message("network.which-layer", node=name, layers=", ".join(map(repr, names))), params=True)


def which_editor(name: str, editors, name_of: Callable[[str], str]) -> Refused:
    """The refusal of a call that names the node *name*, whose map several
    Map Editors feed: *editors*, their ids."""
    return Refused(agent_text.message("network.which-editor", node=name, editors=", ".join(
        f"{name_of(one)} ({one})" for one in dict.fromkeys(editors))), params=True)


def no_editor_either(refused: Refused, named: Named, changes: bool) -> Refused:
    """*refused*, and that no Map Editor feeds the lines *named* names, when
    those have to run first, none does and the run *changes* lines: once they
    ran, its change of them would be refused for that."""
    if not changes or not refused.unrun or named.edited:
        return refused
    return Refused(f"{refused.text}\n{agent_text.message('network.no-editor-either', node=named.name)}")


def named_by(user_key: str, project_id: str, loop_ctx: dict, spec: Optional[dict], params: dict) -> Named:
    """The network a call with *params* names in *spec*, the dataflow as it is
    now, None for one that is not there: with ``view``, which ``view.select``
    takes, one that view of the map's node draws. A name that fits layers of
    two inputs is refused here, and so is a map several Map Editors feed when
    the call gives no layer: no read of one input knows of the other. Raises
    :class:`Refused`."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.sandbox.util.map_layers import layers_meant

    node_id = tools._resolve_node_id(loop_ctx.get("target"), params)
    if not node_id:
        raise Refused(agent_text.message("tools.no-node-id"), params=True)
    if spec is None:
        raise Refused(agent_text.message("mint.no-saved-spec"))
    workflow = parse_workflow_dict(spec)
    node = next((one for one in workflow.nodes if one.id == node_id), None)
    if node is None:
        raise Refused(agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)), params=True)
    saved = {one["id"]: one for one in spec["dataflow"]["nodes"] if isinstance(one, dict) and one.get("id")}
    templates = template_labels(user_key, project_id)

    def name_of(one_id: str) -> str:
        return labels.node_label(saved.get(one_id), templates=templates)

    name = name_of(node_id)
    drawn = map_of(user_key, project_id, workflow, node)
    if drawn is None:
        raise Refused(agent_text.message("network.not-a-map", node=name), params=True)
    views = list(dict.fromkeys(table.view for table in drawn.tables or () if table.view))
    if views and params.get("view") is not None:
        if params["view"] not in views:
            raise Refused(agent_text.message("view-select.which-view", node=name, views=", ".join(map(repr, views))),
                          params=True)
        its = tuple(table for table in drawn.tables if table.view == params["view"])
        drawn = replace(drawn, tables=its, feeds=tuple(drawn.feeds_of(its)))
    layer = params.get("layer")
    tables, names = layers_meant(drawn.tables or (), layer, lambda table: table.written)
    feeds = drawn.feeds_of(tables) if tables else drawn.feeds
    if len(feeds) > 1 and len({table.one or table.name for table in tables}) > 1:
        # Each of these inputs is a read of its own, which knows its layers alone.
        raise which_layer(name, names)
    editors = [feed.node_id for feed in feeds if feed.reading is not None]
    if layer is None and len(editors) > 1:
        raise which_editor(name, editors, name_of)
    return Named(node_id, name, workflow, drawn, layer, tuple(tables), tuple(names), tuple(feeds), name_of)


def find(user_key: str, project_id: str, loop_ctx: dict, spec: dict, named: Named, asked: dict,
         words: Optional[Callable[[Feed, str, dict], Optional[str]]] = None, asks: Optional[Callable] = None) -> Found:
    """The network *named* names, with what the sandbox answers *asked* of it,
    one ``check``, one ``problems`` or one ``fix`` (:func:`ask`), or whatever
    *asks* answers in its place, handed the same (a package's tool,
    ``package_calls``), on *spec*, the
    dataflow it was named in. Each tool finds it here, the feeds read in one
    order, so a fix mends the network the check read, and a selection is of its
    lines. Raises :class:`Refused` when it cannot be read, or the sandbox
    refuses: in the words *words* gives for the feed, the refusal's code and
    what it says (its meta, saved keys taken out), a tool's own, else in the
    check's. Where the server holds no output to read, a call that names no
    layer of the map is told so first (:attr:`Named.misnamed`)."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.projects.repositories import NotFoundError
    from utk_curio.common import redaction

    def in_its_own_words(feed: Feed, code: Optional[str], meta: dict) -> Optional[Refused]:
        text = words(feed, code, meta) if words is not None and code else None
        return Refused(text) if text is not None else None

    who = node_outputs.who_asks(loop_ctx, project_id)
    keys = askers.saved_key_values(askers.keys_account(user_key, who["asker"]))
    layers: list = []
    for feed in named.feeds:
        editor = named.name_of(feed.node_id) if feed.reading is not None else None
        if editor and feed.reading.get("problem"):
            raise Refused(agent_text.message("network.unreadable-editor", editor=editor,
                                             problem=feed.reading["problem"]))
        above = named.above(feed)
        try:
            results = for_everyone(user_key, project_id, spec, who, feed)
            if results.held is None:
                given = output_reads.node_input(who["asker"], user_key, project_id, spec, feed.node_id)
                raise (named.misnamed
                       or in_its_own_words(feed, "private" if results.private is not None else None, {})
                       or _unread(who, results, given, editor or named.name, above))
            answer = (asks or ask)(named.workflow, who, named.drawn, feed, named.drawn.tables, results.held, asked)
        except NotFoundError:
            raise Refused(agent_text.message("mint.no-saved-spec")) from None
        except output_reads.MatchRefused as refused:
            meta = redaction.redact_tree(refused.meta if isinstance(refused.meta, dict) else {}, keys)
            if refused.code not in ("no-layer", "no-lines"):
                misnamed = named.misnamed if refused.code in _NO_OUTPUT else None
                raise (misnamed or in_its_own_words(feed, refused.code, meta)
                       or _refusal(refused, meta, named.name, editor, above)) from None
            layers += meta.get("layers") or []
            continue
        return Found(feed, editor, who, results, answer, keys)
    raise _not_brought(named.name, named.layer, layers)


def again(named: Named, found: Found, asked: dict, words: Optional[Callable] = None) -> dict:
    """What the sandbox answers *asked*, an ask of its own (:func:`ask`), of
    the lines *named* names, on the stored outputs *found* read them from.
    Raises :class:`Refused` when it refuses, in *words* as :func:`find` does."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.common import redaction

    feed = found.feed
    try:
        return ask(named.workflow, found.who, named.drawn, feed, named.drawn.tables, found.results.held, asked)
    except output_reads.MatchRefused as refused:
        meta = redaction.redact_tree(refused.meta if isinstance(refused.meta, dict) else {}, found.keys)
        text = words(feed, refused.code, meta) if words is not None else None
        raise (Refused(text) if text is not None
               else _refusal(refused, meta, named.name, found.editor, named.above(feed))) from None


def changed_since(user_key: str, project_id: str, spec: dict, named: Named, found: Found) -> Callable[[dict], Optional[str]]:
    """What says why a change worked out on the lines *found* read of *spec*
    does not land on the dataflow as it is by then, None when they are the
    same lines (``changes.as_it_is_now``): the node that brings them was
    removed, its Map Editor took other code, or what feeds it gave something
    else."""
    feed, editor = found.feed, found.editor or named.name

    def its_code(one: dict) -> Optional[str]:
        return next((node.get("content") or "" for node in one["dataflow"]["nodes"]
                     if isinstance(node, dict) and node.get("id") == feed.node_id), None)

    def changed(now: dict) -> Optional[str]:
        code = its_code(now)
        if code is None:
            return agent_text.message("change.node-removed-meanwhile", node_id=repr(feed.node_id))
        if feed.reading is not None and code != its_code(spec):
            return agent_text.message("network-fix.changed-meanwhile", editor=editor)
        results = for_everyone(user_key, project_id, now, found.who, feed)
        if node_outputs.files_of(results) != node_outputs.files_of(found.results):
            return agent_text.message("network-fix.input-changed", editor=editor)
        return None

    return changed


def _draws_at_once(user_key: str, workflow, node, editor_id: str) -> bool:
    """Whether a map or a plot of *node* draws what the Map Editor *editor_id*
    feeds it with nothing between: the page draws that with the edits of its
    list, before any run (``readDrawnInput`` in ``autkGrammarBehavior.tsx``)."""
    from utk_curio.backend.app.projects import dashboard_payload
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    fed_by = list(zip(workflow.upstream_nodes(node.id), workflow.input_slots(node.id)))
    saved, packages = {"type": node.raw_type, "content": node.content}, TemplateGrammars.for_account(user_key)
    if editor_id not in dict(fed_by) or not dashboard_payload._is_autark_node(saved, packages):
        return False
    if dashboard_payload.draws_a_starter(saved, packages):
        return True
    circles = sorted({slot for _source, slot in fed_by})
    drawn = {part_of(table.one or table.name) for view in document_views(workflow, node) or [] for table in view.tables
             if table.name}
    # A table with a name of its own may be of any input, and is of the only one.
    return bool(drawn) and (None in drawn or len(circles) == 1 or not drawn.isdisjoint(
        circles.index(slot) for source, slot in fed_by if source == editor_id))


def below(user_key: str, named: Named, editor_id: str) -> tuple[list, list]:
    """The names of the nodes below the Map Editor *editor_id* of the dataflow
    *named* is in, in its order: those that draw its edits at once
    (:func:`_draws_at_once`), and the others, which take them at its next
    run."""
    workflow, reached, ahead = named.workflow, set(), {editor_id}
    while ahead:
        ahead = {node.id for node in workflow.nodes if ahead.intersection(workflow.upstream_nodes(node.id))} - reached
        reached |= ahead
    drawn, others = [], []
    for node in workflow.nodes:
        if node.id in reached:
            at_once = _draws_at_once(user_key, workflow, node, editor_id)
            (drawn if at_once else others).append(named.name_of(node.id))
    return drawn, others


# ── network.check ────────────────────────────────────────────────────────────

def run(user_key: str, project_id: str, loop_ctx: dict, params: dict, minted: list) -> tuple[str, object]:
    """``network.check`` on the dataflow *project_id* that *user_key* stores,
    for the person the turn asks for. Its card joins *minted*, the turn's
    parts, unless the call goes on from an earlier answer (``from``). A
    refused call reads nothing."""
    try:
        return "ok", _checked(user_key, project_id, loop_ctx, params, minted)
    except Refused as refused:
        if refused.params:
            return "refused", agents_tool_rounds.ParamRefusal(refused.text)
        return "error", refused.text


def _checked(user_key: str, project_id: str, loop_ctx: dict, params: dict, minted: list) -> str:
    from utk_curio.common import redaction

    asked = _check_asked(params)
    spec = dataflow_docs.read(user_key, project_id)
    named = named_by(user_key, project_id, loop_ctx, spec, params)
    try:
        found = find(user_key, project_id, loop_ctx, spec, named, {"check": asked})
    except Refused as refused:
        raise no_editor_either(refused, named, network_fixes.TOOL in (loop_ctx.get("granted") or ())) from None

    drawn, answer = named.drawn, redaction.redact_tree(found.answer, found.keys)
    if asked.get("from") is None:
        part = networks.part_of(named.node_id, answer)
        if part not in minted:
            minted.append(part)
    shown = drawn.table_of(answer["layer"], answer.get("workspace"))
    record = {
        "summary": networks.summary(answer, found.results.kind, found.editor),
        "nodeId": drawn.node_id, **({"view": shown.view} if shown and shown.view else {}),
        "editor": {"nodeId": found.feed.node_id, "name": found.editor} if found.editor else None,
        **{name: answer[name] for name in ("layer", "key", "selects", "tolerance", "next")},
        "problems": [networks.listed(problem) for problem in answer["problems"]],
    }
    if drawn.node_id is None:
        record["note"] = agent_text.message("network.no-map", editor=found.editor)
    return tools._truncate(json.dumps(record, ensure_ascii=False))
