"""Workflow spec model + topology (promoted from the Playwright test tree,
memo dev/67-7).

Single source: the e2e suite imports THIS module through a shim, so the
headless runner and the browser tests read one semantics — Kahn ordering that
skips Interaction edges, ``in_N`` input ordering, the legacy/namespaced
type mapping, and the code/grammar/datapool/passive classification.
"""

import json
import os
import re
from dataclasses import dataclass, field
from collections import deque

from utk_curio import shipped
from utk_curio.backend.app.execution import document_call
from utk_curio.backend.app.execution.code_references import (
    CodeReferenceError,
    choices_from,
    normalize_selections,
    normalize_widgets,
    picked_slots,
    resolve_references,
)
from utk_curio.backend.app.execution.run_plan import EACH, ONE, is_interaction_edge
from utk_curio.sandbox.util.stored_inputs import LISTS_INPUTS, POOL_TAB, POOL_TABS


def named_input_slot(edge: dict) -> int | None:
    """Which input circle an edge names: ``in`` → 0, ``in_N`` → N, or None.

    The HANDLE is the authority, exactly as the canvas reads it
    (``inputSlots.inputSlotOf(e.targetHandle)`` → the circle whose ``input_k``
    Play binds it to). The edge id's ``in_N`` suffix is the canvas's own legacy
    encoding and stays as a fallback for specs saved with no handle; an edge
    whose handle is ``in`` is circle 0 whatever its id says.

    dev/128, from a field failure: agent-applied edges carry a UUID id and the
    slot in ``targetHandle`` (dev/67-3 made handles explicit), so reading only
    the id left every plan-created fan-in unordered, sorted lexicographically
    by UUID. A node then validated against its inputs in one order and ran at Play
    in another: dataflow ``00708324`` passed *"solved · pass after 1 round"* and
    failed on Play with ``KeyError: 'tract_id'``, because validation handed it
    ``[population, boundaries]`` and Play handed it ``[boundaries, population]``.
    """
    if not isinstance(edge, dict):
        return None
    for key in ("targetHandle", "target_handle"):
        handle = edge.get(key)
        if isinstance(handle, str):
            text = handle.strip()
            if text == "in":
                return 0
            m = re.match(r"^in_(\d+)$", text)
            if m:
                return int(m.group(1))
    # e.g. ``...78504in_1`` (no hyphen before ``in_``): the canvas's edge ids.
    m = re.search(r"in_(\d+)$", str(edge.get("id") or ""))
    return int(m.group(1)) if m else None


def input_slot(edge: dict) -> int:
    """The circle an edge feeds: ``in_N`` is circle N, and the plain ``in``
    handle (or none) is circle 0."""
    index = named_input_slot(edge)
    return index if index is not None else 0


def slot_handle_id(slot: int) -> str:
    """The handle id of circle *slot*; ``slotHandleId`` in ``utils/inputSlots.ts``."""
    return "in" if slot == 0 else f"in_{slot}"


# ---------------------------------------------------------------------------
# Data model: parse workflow JSON into structured specs
# ---------------------------------------------------------------------------

GRAMMAR_TYPES = {"VIS_VEGA", "AUTK_GRAMMAR"}
# Python-content code nodes — the only ones that can be Python-seeded /
# Python-exec'd by the programmatic runner. JS_COMPUTATION is a CODE node
# but its content is JavaScript, so it must be excluded from this set.
# dev/120: every member must have a namespaced spelling in NAMESPACED_TO_LEGACY
# (test-pinned) — a legacy name no canvas can produce is a phantom, and two
# (CONSTANTS, FLOW_SWITCH) lived here after main had already removed them.
# These tables are the OFFLINE FALLBACK (DEC-076): the template roster decides
# executability whenever it is reachable; do not grow them.
PY_CODE_TYPES = {
    "DATA_LOADING", "DATA_EXPORT", "PYTHON_COMPUTATION",
}
CODE_TYPES = PY_CODE_TYPES | {"JS_COMPUTATION"}

# The CODE_TYPES that render a "code" tab with a Monaco editor: all of them.
CODE_EDITOR_TYPES = {
    "DATA_LOADING", "DATA_EXPORT", "PYTHON_COMPUTATION",
    "JS_COMPUTATION",
}


# Map from package-namespaced node-type ids (the format every workflow JSON
# has used since commit f787905 migrated built-ins onto the curio.builtin@1
# manifest) back to the legacy uppercase identifiers this test module
# classifies and dispatches against. Without this, `classify_node` returns
# `"passive"` for every node and `_execute_all_playable_nodes` silently
# skips the entire workflow, turning the suite into a render-only smoke test.
# Legacy uppercase ids that already appear in JSON pass through unchanged.
NAMESPACED_TO_LEGACY: dict[str, str] = {
    "curio.builtin/data-loading":         "DATA_LOADING",
    "curio.builtin/data-export":          "DATA_EXPORT",
    "curio.builtin/python-computation": "PYTHON_COMPUTATION",
    "curio.builtin/data-summary":         "DATA_SUMMARY",
    "curio.builtin/js-computation":       "JS_COMPUTATION",
    "curio.builtin/vis-vega":             "VIS_VEGA",
    "curio.builtin/vis-simple":           "VIS_SIMPLE",
    "curio.builtin/data-pool":            "DATA_POOL",
    "curio.builtin/autk-grammar":         "AUTK_GRAMMAR",
}


#: What a node whose document a function of its package takes is classified as
#: (``packages/domain/grammars.py``). No built-in node is one.
PACKAGE_DOCUMENT = "PACKAGE_DOCUMENT"
#: The built-in node a shipped package's template runs as, by what it declares
#: (its ``behavior``, ``engine`` and ``editor``).
_RUNS_AS = {
    ("code", "python", "code"): "PYTHON_COMPUTATION",
    ("code", "python", "grammar"): PACKAGE_DOCUMENT,
    ("autk-grammar", "python", "grammar"): "AUTK_GRAMMAR",
}
_package_types: dict[str, str] | None = None
#: The function that takes the documents of each of those templates that is a
#: :data:`PACKAGE_DOCUMENT`, by namespaced id.
_document_runs: dict[str, str] = {}


def _shipped_package_types() -> dict[str, str]:
    """Shipped package templates that run as a built-in node does, with that
    node's legacy id, by namespaced id: the Python code nodes
    (:func:`package_code_types`), the nodes whose document runs
    (:data:`PACKAGE_DOCUMENT`) and the Autark nodes (Media's Mosaic Map),
    whose document a run and the e2e suite read as the Autark node's."""
    global _package_types
    if _package_types is None:
        packages_dir = shipped.path("packages")
        found: dict[str, str] = {}
        for entry in sorted(os.listdir(packages_dir)) if os.path.isdir(packages_dir) else []:
            path = os.path.join(packages_dir, entry, "manifest.json")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as handle:
                manifest = json.load(handle)
            for template in manifest.get("templates") or []:
                runs_as = _RUNS_AS.get((template.get("behavior"), template.get("engine"), template.get("editor")))
                if runs_as is None:
                    continue
                found[f"{manifest['id']}/{template['id']}"] = runs_as
                if runs_as == PACKAGE_DOCUMENT:
                    _document_runs[f"{manifest['id']}/{template['id']}"] = (
                        manifest["grammars"][template["grammarId"]]["run"])
        _package_types = found
    return _package_types


def package_code_types() -> dict[str, str]:
    """Shipped package templates that are Python code nodes, by namespaced id.

    A template with ``behavior: "code"``, ``engine: "python"`` and a code
    editor renders and runs like a Python Computation node, so the e2e suite
    plays it, reads its editor, and executes it for the ground truth like one.
    Without this, a package's code node reads as passive and its output is
    never computed, so every node downstream compares against its input. The
    built-in package's count too (the Spatial Join), after
    :data:`NAMESPACED_TO_LEGACY`, which names its other ones.
    """
    return {node_type: runs_as for node_type, runs_as in _shipped_package_types().items() if runs_as in PY_CODE_TYPES}


def normalize_type(node_type: str) -> str:
    """Return the legacy uppercase id for *node_type*, or pass-through.

    dev/119 hotfix: palette-dragged nodes persist the VERSIONED canonical id
    (``curio.builtin/data-loading@1``, the trill contract's own words); the
    lookup used to see the ``@1`` and fall through to "passive", so the runner
    refused a user's real Data Loading code as not executable while the gate
    (which did strip the version) had said it was. Strip first, like
    ``packages/spec_packages.unversioned_node_type``.
    """
    if isinstance(node_type, str) and "@" in node_type:
        node_type = node_type.split("@", 1)[0]
    if node_type in NAMESPACED_TO_LEGACY:
        return NAMESPACED_TO_LEGACY[node_type]
    return _shipped_package_types().get(node_type, node_type)


def document_run_of(node_type: object, templates: dict | None = None) -> str | None:
    """The function of its package that takes the document of a node of
    *node_type* as the node runs, ``<module>:<name>``, or None for any other
    node. The roster row (*templates*) says so; for a type it does not name,
    the manifests Curio ships do."""
    if not isinstance(node_type, str) or not node_type:
        return None
    key = node_type.split("@", 1)[0]
    row = (templates or {}).get(key)
    if isinstance(row, dict):
        return row.get("runs") or None
    return _document_runs.get(key) if normalize_type(key) == PACKAGE_DOCUMENT else None


def is_executable_kind(node_type: str, templates: dict | None = None) -> bool:
    """dev/118 (DEC-075) → dev/119 (DEC-076): whether the sandbox can RUN a
    node of this kind. With a roster snapshot the template's own facts decide
    (``executable``); without one the legacy ``code`` category is the offline
    fallback. Accepts namespaced ids with or without an ``@version`` suffix."""
    if not isinstance(node_type, str) or not node_type:
        return False
    category, _engine = _classify_with_roster(node_type, templates)
    return category == "code"


def runs_what_it_holds(node_type: object, templates: dict | None = None) -> bool:
    """Whether what is written into a node of *node_type* runs: its code, or
    the document a function of its package takes (:func:`document_run_of`). A
    chart's or a map's document is drawn in the page instead."""
    return (content_kind(str(node_type or ""), templates) == CONTENT_KIND_CODE
            or document_run_of(node_type, templates) is not None)


#: dev/134: the content kinds ``content_kind`` answers with — the same four the
#: roster derives (``packages.services.template_content_kind``).
CONTENT_KIND_CODE = "code"
CONTENT_KIND_GRAMMAR = "grammar"
CONTENT_KIND_NOTE = "note"
CONTENT_KIND_NONE = "none"

#: The offline fallback for a grammar kind's grammar id, used only when there is
#: no roster snapshot (the legacy tables' equivalent for ``grammarId``).
_LEGACY_GRAMMAR_IDS = {"VIS_VEGA": "vega-lite", "AUTK_GRAMMAR": "autk-grammar"}


def content_kind(node_type: str, templates: dict | None = None) -> str:
    """What kind of content a node of this type carries (memo dev/134).

    The write gate's routing, beside ``is_executable_kind`` and derived the same
    way: with a roster snapshot the template's own facts decide
    (``contentKind``), and without one the legacy category tables answer —
    ``code`` runs, ``grammar`` is a validated document, and ``datapool`` /
    ``passive`` author nothing at all (they render or forward their input).
    A document a function of its package takes is ``grammar`` and runs too
    (:func:`document_run_of`).
    """
    if not isinstance(node_type, str) or not node_type:
        return CONTENT_KIND_NONE
    if templates:
        key = node_type.split("@", 1)[0]
        row = templates.get(key)
        if isinstance(row, dict) and row.get("contentKind"):
            return str(row["contentKind"])
    legacy = normalize_type(node_type)
    category = classify_node(legacy)
    if legacy == PACKAGE_DOCUMENT:
        return CONTENT_KIND_GRAMMAR
    if category == "code":
        return CONTENT_KIND_CODE
    if category == "grammar":
        return CONTENT_KIND_GRAMMAR
    return CONTENT_KIND_NONE


def grammar_id_of(node_type: str, templates: dict | None = None) -> str | None:
    """Which grammar a ``grammar`` node's document is written in, or None."""
    if not isinstance(node_type, str) or not node_type:
        return None
    if templates:
        row = templates.get(node_type.split("@", 1)[0])
        if isinstance(row, dict) and row.get("grammar"):
            return str(row["grammar"])
    return _LEGACY_GRAMMAR_IDS.get(normalize_type(node_type))


def classify_node(node_type: str) -> str:
    """Classify a workflow node type string into a test category.

    Categories:
        "code"     : the sandbox runs it: has a Monaco code editor, of its code
                     or of a document a function of its package takes, and a
                     play button
        "grammar"  – has a JSON / grammar editor and a play button
        "datapool" – has ``#data-tabs`` but NO play button
        "passive"  : no standard editor and no play button (e.g. VIS_SIMPLE)
    """
    if node_type in GRAMMAR_TYPES:
        return "grammar"
    if node_type == "DATA_POOL":
        return "datapool"
    if node_type in CODE_TYPES or node_type == PACKAGE_DOCUMENT:
        return "code"
    # VIS_SIMPLE, COMMENTS, or any unknown type
    return "passive"


@dataclass
class NodeSpec:
    """Expected properties of a single node parsed from the workflow JSON."""
    id: str
    type: str            # legacy uppercase id, e.g. "DATA_LOADING", "VIS_VEGA"
    raw_type: str        # original on-the-wire id, e.g. "curio.builtin/data-loading"
    x: float
    y: float
    content: str         # raw content string (may be empty for DataPool)
    in_type: str         # "DEFAULT", "DATAFRAME", etc.
    out_type: str
    category: str        # "code" | "grammar" | "datapool" | "passive"
    #: dev/119: the template's engine when a roster classified this node —
    #: "python" | "javascript"; the legacy tables' answer otherwise.
    engine: str = "python"
    #: #662: the node's widgets (``metadata.widgets``), which its
    #: ``[!! name !!]`` references resolve against.
    widgets: list = field(default_factory=list)
    #: #662: the node's selection tags (``metadata.selections``), each holding
    #: the ids its ``[!! selection name !!]`` references resolve to.
    selections: list = field(default_factory=list)
    #: Its title (``node_names.saved_node_title``): what an input it feeds
    #: from no scenario box is named by.
    title: str = ""
    #: Whether its template has a Widgets tab, as the roster a run classifies
    #: against says (:func:`_widgets_tab`): a run tells a node with none so of
    #: a widget or a selection tag it lacks, rather than to add one there.
    widgets_tab: bool = True
    #: The circles of an Autark node that may stay empty, as that roster says
    #: (:func:`may_stay_empty`): its document can ask one for a layer that is
    #: not there.
    may_stay_empty: tuple = ()
    #: The function of its package that takes its content, a document, as the
    #: node runs (:func:`document_run_of`): its code is then the call of it.
    runs: str | None = None

    @property
    def has_play_button(self) -> bool:
        """Only code and grammar nodes expose a play button."""
        return self.category in ("code", "grammar")


@dataclass
class WorkflowSpec:
    """Expected structure of a complete workflow parsed from JSON."""
    filepath: str
    name: str
    nodes: list          # list[NodeSpec]
    edges: list          # list[dict]  –  each: {id, source, target, type?}
    #: #662: the dataflow's scenario boxes (``dataflow.scenarios``), as a spec
    #: keeps them (``projects/scenarios.normalize_scenarios``).
    scenarios: list = field(default_factory=list)
    #: The template labels by unversioned id (``node_names.template_labels``),
    #: when the caller has them: what an untitled node is named by, as its
    #: canvas header names it.
    labels: dict | None = None

    @property
    def nodes_count(self) -> int:
        return len(self.nodes)

    @property
    def edges_count(self) -> int:
        """Count all edges, including Interaction-type edges.

        Workflow JSON files contain two kinds of edges:

        1. **Regular edges** – standard data-flow connections between an
           ``out`` handle and an ``in`` handle (``type`` is ``None`` or
           absent).

        2. **Interaction edges** – ``type == 'Interaction'``.  These link
           ``in/out`` handles and represent a bidirectional interaction
           channel (e.g. brushing / highlighting) between visualisation
           nodes.

        Both kinds are rendered as ``.react-flow__edge`` DOM elements by
        the frontend, so the total count must match what the canvas shows.
        """
        return len(self.edges)

    def _data_edges_to(self, node_id: str) -> list[dict]:
        """The data-flow edges into *node_id*, in circle order."""
        edges_to = [
            e for e in self.edges
            if e["target"] == node_id and e.get("type") != "Interaction"
        ]

        def sort_key(e: dict) -> tuple:
            return (input_slot(e), str(e.get("id") or ""))

        return sorted(edges_to, key=sort_key)

    def upstream_nodes(self, node_id: str) -> list[str]:
        """Return source node IDs feeding into *node_id* (data-flow edges only).

        Interaction edges are excluded because they carry selection state,
        not data.

        Sources are ordered by the circle they feed: the plain ``in`` handle
        first, then ``in_1``, ``in_2``, … — the same authority the canvas uses
        to name ``input_0``, ``input_1``, … at Play (``inputSlots``), with the edge id's legacy
        ``in_N`` suffix as a fallback (dev/128).
        """
        return [e["source"] for e in self._data_edges_to(node_id)]

    def input_slots(self, node_id: str) -> list[int]:
        """The circles of *node_id* that have an edge, in order."""
        return [input_slot(e) for e in self._data_edges_to(node_id)]

    def node_label(self, node_id: str) -> str:
        """What the canvas names the node *node_id* as an input's label: its
        name as ``node_names.display_label`` writes it, its title else its
        template's label looked up by the canonical template id as
        ``node_names.saved_node_label`` looks it up, else the first characters
        of its id; ``nodeLabel`` in ``components/scenarios/scenarioLabels.ts``."""
        from utk_curio.backend.app.execution.node_names import display_label
        from utk_curio.backend.app.packages.service import canonical_template_id

        node = next((n for n in self.nodes if n.id == node_id), None)
        if node is None:
            return node_id[:8]
        template = (self.labels or {}).get(canonical_template_id(node.raw_type)) if node.raw_type else None
        return display_label(node.raw_type, node.title, template) or node_id[:8]

    def input_scenarios(self, node_id: str) -> dict:
        """The label each wired circle of *node_id* carries, by circle: the id,
        name, color and rank of the box its feeding node is in (the first box
        that holds it, ranked by its place in the dataflow's list), else that
        node's name in grey. What the scenario chips write, as the canvas's
        ``inputScenarios`` labels an input (``utils/scenarios/inputScenarios.ts``):
        an interaction edge is no input, and a circle is fed by the first edge
        that lands on it."""
        from utk_curio.backend.app.execution.code_references import NO_SCENARIO_COLOR

        box_of: dict = {}
        for rank, scenario in enumerate(self.scenarios):
            for member in scenario.get("nodes") or []:
                box_of.setdefault(member, (rank, scenario))
        sources: dict = {}
        for edge in self.edges:
            if edge.get("target") != node_id or is_interaction_edge(edge):
                continue
            slot = input_slot(edge)
            if slot >= 0 and slot not in sources:
                sources[slot] = edge.get("source")
        labels: dict = {}
        for slot in sorted(sources):
            source = sources[slot]
            if source in box_of:
                rank, scenario = box_of[source]
                labels[slot] = {"scenario": scenario["id"], "name": scenario["name"], "color": scenario["color"], "rank": rank}
            else:
                labels[slot] = {"name": self.node_label(source), "color": NO_SCENARIO_COLOR}
        return labels

    def node_code(
        self, node, language: str, content: str | None = None, grammar: str | None = None,
        picked: dict | None = None,
    ) -> str:
        """*node*'s code (or *content* in its place) with its references
        resolved as the canvas resolves them before a run: its widgets, its
        wired circles, each with the scenario label its rows carry, and its
        selection tags. *grammar* is the grammar its JSON document
        is written in, which a Vega-Lite chart's spec names to write a column's
        name escaped where Vega-Lite reads a field. *picked* is what the run
        read of the circles a picked dataset widget names (:func:`picked_inputs`).
        The code of a node whose document a function of its package takes is
        the call of that function, in Python whatever *language* says
        (``document_call.as_call``). Raises ``CodeReferenceError``."""
        return _resolved_or_raise(*self.node_code_and_problems(node, language, content, grammar, picked))

    def node_code_and_problems(
        self, node, language: str, content: str | None = None, grammar: str | None = None,
        picked: dict | None = None,
    ) -> tuple[str, list]:
        """:meth:`node_code`, with each reference *node* cannot resolve yet
        left as written and its problem listed rather than raised: what a check
        of a document an agent proposes reads, since the node may be wired
        after the proposal. A document that runs and is no JSON has that one
        problem, which says where."""
        text = node.content if content is None else content
        if node.runs:
            text, mistake = document_call.as_call(text or "", node.runs)
            if mistake is not None:
                return text, [{"reference": "", "message": mistake}]
            language, grammar = "python", None
        if picked:
            # A menu's refusal names the node its list comes from, as that node's header does.
            for slot, source in zip(self.input_slots(node.id), self.upstream_nodes(node.id)):
                if slot in picked:
                    picked = {**picked, slot: {"label": self.node_label(source), **picked[slot]}}
        return code_references_and_problems(
            text,
            node.widgets,
            language,
            self.input_slots(node.id),
            node.selections,
            grammar,
            input_scenarios=self.input_scenarios(node.id),
            picked=picked,
            widgets_tab=node.widgets_tab,
            may_stay_empty=node.may_stay_empty,
        )

    def input_refs(self, node_id: str, input_ref) -> dict:
        """``{circle: reference}``: what each wired circle of *node_id* holds,
        out of *input_ref*, one upstream's output or an ``outputs`` bundle in
        circle order, as a run hands it the node. A Data Pool's (``tabs``) is
        told by its first input."""
        slots = self.input_slots(node_id)
        if not isinstance(input_ref, dict) or not slots:
            return {}
        if input_ref.get("dataType") in LISTS_INPUTS and isinstance(input_ref.get("data"), list):
            return dict(zip(slots, input_ref["data"]))
        return {slots[0]: input_ref} if len(slots) == 1 else {}

    def topo_sorted_nodes(self) -> list:
        """Return nodes in topological (dependency) order using Kahn's algorithm.

        Source / root nodes come first so upstream nodes execute before
        downstream ones.  If cycles exist the remaining nodes are appended
        at the end.
        """
        node_map = {n.id: n for n in self.nodes}
        in_degree = {n.id: 0 for n in self.nodes}
        adj: dict[str, list[str]] = {n.id: [] for n in self.nodes}

        for edge in self.edges:
            # Skip Interaction edges to match upstream_nodes(): they carry
            # selection state, not data, and may form cycles with the
            # data-flow edges (e.g. example 09's VIS_VEGA↔DATA_POOL pair).
            # Including them here makes Kahn's algorithm unable to drain the
            # queue and forces a nodes-list-order fallback that can visit a
            # downstream code node before its data upstream is in outputs.
            if edge.get("type") == "Interaction":
                continue
            src, tgt = edge["source"], edge["target"]
            if src in adj and tgt in in_degree:
                adj[src].append(tgt)
                in_degree[tgt] += 1

        queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
        ordered: list[NodeSpec] = []

        while queue:
            nid = queue.popleft()
            ordered.append(node_map[nid])
            for neighbour in adj[nid]:
                in_degree[neighbour] -= 1
                if in_degree[neighbour] == 0:
                    queue.append(neighbour)

        # Append any remaining nodes (cycles or disconnected)
        visited = {n.id for n in ordered}
        for n in self.nodes:
            if n.id not in visited:
                ordered.append(n)

        return ordered


def parse_workflow(filepath: str) -> WorkflowSpec:
    """Read a workflow JSON file and return a ``WorkflowSpec``.

    Forces UTF-8 — Windows defaults to cp1252 here, which mangles
    non-ASCII content (e.g. "Niterói" in regression.json) and breaks
    string-equality checks against the Monaco editor value.
    """
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.loads(f.read())

    dataflow = data["dataflow"]

    nodes = [
        NodeSpec(
            # Normalize at parse time so the rest of the test module can
            # keep comparing against canonical legacy ids (e.g.
            # `node.type == "DATA_POOL"`). The raw namespaced string is
            # preserved on `raw_type` for any sandbox-facing callsite that
            # needs the on-the-wire id.
            id=n["id"],
            type=normalize_type(n["type"]),
            raw_type=n["type"],
            x=float(n.get("x", 0)),
            y=float(n.get("y", 0)),
            content=n.get("content", ""),
            in_type=n.get("in", "DEFAULT"),
            out_type=n.get("out", "DEFAULT"),
            category=classify_node(normalize_type(n["type"])),
            widgets=normalize_widgets((n.get("metadata") or {}).get("widgets")),
            selections=normalize_selections((n.get("metadata") or {}).get("selections")),
            runs=document_run_of(n["type"]),
            **_names_of(n),
        )
        for n in dataflow["nodes"]
    ]

    edges = [
        {
            "id": e["id"],
            "source": e["source"],
            "target": e["target"],
            "type": e.get("type"),
            # dev/128: the input handle is what orders a node's inputs, and
            # dropping it here is what made an agent-applied fan-in unordered.
            "targetHandle": e.get("targetHandle") or e.get("target_handle"),
            "sourceHandle": e.get("sourceHandle") or e.get("source_handle"),
        }
        for e in dataflow["edges"]
    ]

    return WorkflowSpec(
        filepath=filepath,
        name=data.get("name", os.path.basename(filepath)),
        nodes=nodes,
        edges=edges,
        scenarios=_scenarios_of(dataflow, nodes),
    )


def _names_of(node: dict) -> dict:
    """A saved node's title, for ``NodeSpec``."""
    from utk_curio.backend.app.execution.node_names import saved_node_title

    return {"title": saved_node_title(node)}


def _scenarios_of(dataflow: dict, nodes: list) -> list:
    """The dataflow's scenario boxes as a spec keeps them, against its nodes."""
    from utk_curio.backend.app.projects.scenarios import normalize_scenarios

    return normalize_scenarios((dataflow or {}).get("scenarios"), [n.id for n in nodes])



def legacy_engine(raw_type: object) -> str:
    """The engine a node of *raw_type* runs its code in when no template row
    names one, as the legacy tables answer: JavaScript for the built-in
    JavaScript Computation, Python for any other kind."""
    return "javascript" if normalize_type(str(raw_type or "")) == "JS_COMPUTATION" else "python"


def _classify_with_roster(raw_type: str, templates: dict | None) -> tuple[str, str]:
    """dev/119 (DEC-076): ``(category, engine)`` for a node type. With a
    roster snapshot (``{canonical_id: {"executable", "engine"}}``, unversioned
    keys) the template's own facts decide; without one — or for a type the
    roster does not know — the legacy tables answer, as the offline fallback."""
    legacy = normalize_type(raw_type)
    legacy_category = classify_node(legacy)
    default_engine = legacy_engine(raw_type)
    if not templates:
        return legacy_category, default_engine
    key = raw_type.split("@", 1)[0] if isinstance(raw_type, str) else raw_type
    row = templates.get(key)
    if not isinstance(row, dict):
        return legacy_category, default_engine
    engine = row.get("engine") or default_engine
    if row.get("executable"):
        return "code", engine
    # Known to the roster and not executable: never "code", whatever the
    # legacy table thought (data-pool and grammar kinds keep their categories).
    return (legacy_category if legacy_category != "code" else "passive"), engine


def _widgets_tab(raw_type: object, templates: dict | None) -> bool:
    """Whether a node of *raw_type* has a Widgets tab, as the roster snapshot
    says (``packages.roster_templates``, whose row carries ``hasWidgets`` only
    for a template with one). With no roster, or for a type it does not name,
    the node is taken to have one, as a run said before it read the roster."""
    if not templates or not isinstance(raw_type, str):
        return True
    row = templates.get(raw_type.split("@", 1)[0])
    return bool(row.get("hasWidgets")) if isinstance(row, dict) else True


def may_stay_empty(raw_type: object, templates: dict | None) -> tuple:
    """The circles of a node of *raw_type* that may stay empty, as the roster
    snapshot says (``packages.roster_templates``, whose row carries
    ``mayStayEmpty`` only for an Autark document's template with one): none
    with no roster, or for a type it does not name."""
    row = (templates or {}).get(raw_type.split("@", 1)[0]) if isinstance(raw_type, str) else None
    return tuple(row.get("mayStayEmpty") or ()) if isinstance(row, dict) else ()


def parse_workflow_dict(
    data: dict, *, name: str = "", templates: dict | None = None, labels: dict | None = None,
) -> WorkflowSpec:
    """Build a :class:`WorkflowSpec` from an in-memory project spec dict —
    the app-side entry (`projects_storage.read_spec` output); byte-equivalent
    field mapping to :func:`parse_workflow`. ``templates`` (dev/119): the
    roster snapshot that classifies executability; None → the legacy tables.
    ``labels``: the project's template labels (``node_names.template_labels``),
    which name an untitled input from no scenario box as its header does."""
    dataflow = (data or {}).get("dataflow") or {}
    nodes = []
    for n in dataflow.get("nodes") or []:
        if not (isinstance(n, dict) and n.get("id")):
            continue
        raw_type = n.get("type", "")
        category, engine = _classify_with_roster(raw_type, templates)
        nodes.append(NodeSpec(
            id=n["id"],
            type=normalize_type(raw_type),
            raw_type=raw_type,
            x=float(n.get("x", 0) or 0),
            y=float(n.get("y", 0) or 0),
            content=n.get("content", ""),
            in_type=n.get("in", "DEFAULT"),
            out_type=n.get("out", "DEFAULT"),
            category=category,
            engine=engine,
            widgets=normalize_widgets((n.get("metadata") or {}).get("widgets")),
            selections=normalize_selections((n.get("metadata") or {}).get("selections")),
            widgets_tab=_widgets_tab(raw_type, templates),
            may_stay_empty=may_stay_empty(raw_type, templates),
            runs=document_run_of(raw_type, templates),
            **_names_of(n),
        ))
    edges = [
        {
            "id": e.get("id"),
            "source": e.get("source"),
            "target": e.get("target"),
            "type": e.get("type"),
            # dev/128: see the twin projection above: the handle is the node's
            # slot authority, the same one the canvas uses at Play.
            "targetHandle": e.get("targetHandle") or e.get("target_handle"),
            "sourceHandle": e.get("sourceHandle") or e.get("source_handle"),
        }
        for e in dataflow.get("edges") or []
        if isinstance(e, dict)
    ]
    return WorkflowSpec(
        filepath="", name=name or (data or {}).get("name", ""), nodes=nodes, edges=edges,
        scenarios=_scenarios_of(dataflow, nodes), labels=labels,
    )


# ---------------------------------------------------------------------------
# Input resolution: what a node receives from the nodes above it
# ---------------------------------------------------------------------------
#
# Every non-browser runner needs this and must agree with the others and with
# the canvas: the headless ``runner``, ``test_frontend.utils`` (expected
# outputs for the E2E comparisons) and ``tests/stress`` (the CI load harness).
# One copy, here, is what stops them drifting apart.
#
# The reference shape mirrors ``parse_input_ref`` in
# ``backend/app/execution/node_exec.py``: ``{"path": <artifact id | list of refs>,
# "dataType": <sandbox data type | "outputs">}``.


def bundled(ref: dict) -> dict:
    """*ref*, what a node hands on, as a run on the server holds it
    (``run_engine.node_input``): several inputs, as a Data Pool or a view of
    several gathers them, are an ``outputs`` bundle."""
    return {"dataType": "outputs", "data": ref["path"]} if isinstance(ref.get("path"), list) else ref


def several_inputs(refs: list) -> dict:
    """The reference of several inputs, *refs*, in circle order, one that is
    several itself among them (:func:`bundled`)."""
    return {"path": [bundled(ref) for ref in refs], "dataType": "outputs"}


def with_every_tab(handed: dict) -> dict:
    """*handed*, what a page says a Data Pool holds, with the tables with no
    rows it names beside the pool's tabs (``noRows``) among them, each in the
    place its number says; *handed* itself when it names none.
    ``withEveryTab`` in ``utils/poolNumbers.ts``."""
    if not isinstance(handed.get("noRows"), list):
        return handed
    several = handed.get("dataType") == "outputs" and isinstance(handed.get("data"), list)
    tabs = list(handed["data"]) if several else [{key: held for key, held in handed.items() if key != "noRows"}]
    named = [one for one in handed["noRows"] if isinstance(one, dict) and isinstance(one.get("at"), int)]
    for one in sorted(named, key=lambda one: one["at"]):
        tabs.insert(one["at"], one.get("tab"))
    return {"dataType": "outputs", "data": tabs}


def as_tabs(handed, how: str):
    """*handed*, what a Data Pool hands on in a run on the server, for a node
    that goes by the pool's tabs, *how* (``run_plan.goes_by_tabs``): under the
    type by which the sandbox gives it the tabs, or the one tab, in its place
    (``stored_inputs.OF_A_POOL``), or as it is where that is the same. So are a
    table, a raster or a value alone, the pool's one tab, and several inputs of
    one table each, whose list counts as the pool does, those with no rows too.
    One that may hold several (``WRAPPER_KINDS``) is opened, but a pool's only
    one by a node that counts places: each thing in a tuple or a dict has its
    own there, and in a list, which may hold values, the pool makes no tab of
    those. The tabs a page gives in the place of the inputs count with those of
    tables with no rows (:func:`with_every_tab`), but for the one tab.
    ``tabsAlone`` in ``utils/flowOutputRef.ts``."""
    from utk_curio.backend.app.execution.node_exec import WRAPPER_KINDS, _named_output

    if not isinstance(handed, dict):
        return handed
    if how != ONE:
        handed = with_every_tab(handed)
    gathered = handed.get("dataType") == "outputs" and isinstance(handed.get("data"), list) and _named_output(handed) is None
    inputs = handed["data"] if gathered else [handed]
    kinds = {str(one.get("dataType") or "") for one in inputs if isinstance(one, dict)} & WRAPPER_KINDS
    if how == ONE:
        return {"dataType": POOL_TAB, "data": inputs} if gathered or kinds else handed
    opened = kinds if gathered or how == EACH else kinds & {"list", ""}
    return {"dataType": POOL_TABS, "data": inputs} if opened else handed


def input_by_tabs(spec, node_id: str, outputs: dict, *, forwards, pools, how: str):
    """What *node_id*, a node that goes by the tabs of its input, *how*
    (``run_plan.goes_by_tabs``), reads: what ``run_engine.node_input`` gives any
    other node, with each Data Pool above it handing on its tabs
    (:func:`as_tabs`), straight to it or through the views between. *outputs* is
    what each node hands on, *forwards* the nodes that hand on their input, and
    *pools* the Data Pools among them."""
    def handed(source, below):
        held = outputs.get(source)
        if source in pools:
            return as_tabs(held, how)
        # A view shows what it is given, unless the run holds its output alone.
        through = source in forwards and held is not None and source not in below
        given = reads(source, below) if through else None
        return held if given is None else given

    def reads(reader, below=()):
        values = [handed(source, (*below, reader)) for source in spec.upstream_nodes(reader)]
        if not values or any(value is None for value in values):
            return None
        return values[0] if len(values) == 1 else {"dataType": "outputs", "data": values}

    return reads(node_id)


def resolve_node_input(spec, node_id: str, outputs: dict) -> dict:
    """Return the input reference for *node_id*, for a node about to execute.

    Raises ``KeyError`` when an upstream has not produced an output yet: for a
    node that is being executed, a missing upstream is a bug in the caller's
    ordering, not something to paper over.
    """
    upstreams = spec.upstream_nodes(node_id)
    if not upstreams:
        return {"path": "", "dataType": ""}
    if len(upstreams) == 1:
        return dict(outputs[upstreams[0]])
    return several_inputs([outputs[uid] for uid in upstreams])


def propagate_node_input(spec, node_id: str, outputs: dict) -> dict | None:
    """Return what a *non-executing* node passes downstream, or ``None``.

    Passive and browser-only nodes (VIS_*, DATA_POOL, a JS node in a Python
    runner, an Autark map that only draws its input) produce nothing of their
    own, so they forward what is above them. An Autark node whose document
    only loads data hands on the tables its data section loads and makes,
    never its input, which that section may read; one that draws and also
    loads data or runs passes hands on what it loads and computes, which only
    a browser makes, never its input alone: each forwards nothing
    (``_hands_on_its_own_tables``). An Autark compute step forwards its input
    here, as it always has.
    Unlike ``resolve_node_input`` this tolerates gaps: whole branches of a
    dataflow may never have run in the runner that is asking.
    """
    node = next((n for n in spec.nodes if n.id == node_id), None)
    if node is not None and _hands_on_its_own_tables(node):
        return None
    upstreams = spec.upstream_nodes(node_id)
    if len(upstreams) == 1 and upstreams[0] in outputs:
        return dict(outputs[upstreams[0]])
    if len(upstreams) > 1:
        return several_inputs([outputs[uid] for uid in upstreams if uid in outputs])
    return None


def _hands_on_its_own_tables(node) -> bool:
    """Whether *node* hands on the tables it makes rather than its input, read
    as the canvas reads it (``autk_spec_kind``): an Autark node whose document
    only loads data, as a run on the server runs it (``run_engine``'s
    ``autk_data`` steps), or one whose document draws and also loads data or
    runs passes (``only_draws_its_input``), which a run leaves to the browser."""
    from utk_curio.backend.app.execution.autk_spec_kind import (
        AUTK_GRAMMAR,
        classify_autk_spec_string,
        only_draws_its_input_string,
    )

    if node.type != AUTK_GRAMMAR:
        return False
    kind = classify_autk_spec_string(node.content)
    return kind == "data" or (kind == "render" and not only_draws_its_input_string(node.content))


# ---------------------------------------------------------------------------
# Node source shaping: deterministic seeding and widget defaults, the two
# things the canvas applies to a node's code before sending it
# ---------------------------------------------------------------------------

_SEED_PREFIX = (
    "import numpy as _np; _np.random.seed({seed}); "
    "import random as _rnd; _rnd.seed({seed})\n"
)


def seed_node_code(code: str, seed: int = 42) -> str:
    """Prepend deterministic random-seed lines to *code*.

    Underscore-prefixed aliases (``_np``, ``_rnd``) never shadow the user's
    own ``import numpy as np``.
    """
    return _SEED_PREFIX.format(seed=seed) + code


def resolve_code_references(
    code: str, widgets=(), language: str = "python", input_slots=(), selections=(), grammar=None,
    input_scenarios=None,
) -> str:
    """Replace a node's references with code, exactly as the frontend does
    before posting to the sandbox (#662): widget references with their values,
    input and column references by *input_slots*, the circles that have an
    edge, selection references with the ids the node's *selections* hold
    (``metadata.selections``), and scenario chips with the label each circle
    carries in *input_scenarios* (``WorkflowSpec.input_scenarios``). In a JSON
    document of the *grammar* ``vega-lite``, a name where Vega-Lite reads a
    field is written escaped (``code_references.resolve_references``).

    Raises ``CodeReferenceError`` naming every reference that cannot be
    resolved: an old ``[!! name$TYPE$default !!]`` marker, a name the node has
    no widget or selection tag for, an input with no edge, a selection holding
    more ids than a tag takes, or a scenario chip where no label is known.
    """
    return _resolved_or_raise(*code_references_and_problems(
        code, widgets, language, input_slots, selections, grammar, input_scenarios=input_scenarios,
    ))


def code_references_and_problems(
    code: str, widgets=(), language: str = "python", input_slots=(), selections=(), grammar=None,
    input_scenarios=None, picked=None, widgets_tab: bool = True, may_stay_empty=(),
) -> tuple[str, list]:
    """:func:`resolve_code_references`, with each reference it cannot resolve
    left as written and its problem (``{"reference", "message"}``) listed
    rather than raised. *picked* (:func:`picked_inputs`) gives the circles a
    picked dataset widget reads their data type and the value a run read. A
    node with no Widgets tab (*widgets_tab* false) is told so of a widget or a
    selection tag it lacks. *may_stay_empty* are the circles of an Autark node
    that may (:func:`may_stay_empty`)."""
    labels = input_scenarios or {}
    read = picked or {}
    inputs = [
        {"slot": slot, **({"scenario": labels[slot]} if slot in labels else {}), **read.get(slot, {})}
        for slot in input_slots
    ]
    return resolve_references(code, widgets, language, inputs, selections=selections, grammar=grammar,
                              widgets_tab=widgets_tab, may_stay_empty=may_stay_empty)


#: The data types of a value a picked dataset widget reads nothing from: no
#: text is in a table or a raster.
_NOT_A_TEXT = ("dataframe", "geodataframe", "raster")


def picked_inputs(widgets, refs: dict, read) -> dict:
    """``{circle: {"dataType", "value"?}}`` for each circle a dataset widget
    among *widgets* is picked by or a menu lists
    (``code_references.picked_slots``) that has
    an edge: the data type of what *refs* (``{circle: reference}``) holds on
    it, and its value, ``read(circle, reference)``, unless it is a table or a
    raster. What a run reads before it writes the node's code, so the
    widget writes the dataset that value picks (``code_references._picked``),
    and a menu's pick is looked up in its list. A menu's circle always has a
    value, None when nothing reached it or nobody reads it: a run never
    writes a pick it did not look up. Several values, or the ``several``
    inputs of a Data Pool (``run_engine.picked_values``), are no list of a
    menu's, and are not read for one.
    Raises ``CodeReferenceError`` when a read fails, saying why, never with
    what the circle holds."""
    menus = {address[0] for address in map(choices_from, widgets) if address is not None}
    out: dict = {}
    for slot in picked_slots(widgets):
        ref = refs.get(slot)
        if not isinstance(ref, dict):
            if slot in menus:
                out[slot] = {"value": None}
            continue
        kind = "outputs" if slot in menus and ref.get("several") else str(ref.get("dataType") or "")
        entry: dict = {"dataType": kind, **({"value": None} if slot in menus else {})}
        if kind.lower() not in _NOT_A_TEXT and read is not None and not (slot in menus and kind == "outputs"):
            try:
                entry["value"] = read(slot, ref)
            except Exception as exc:  # noqa: BLE001 - the node's own failure, said as it is
                what = "for the choices of a menu" if slot in menus else "to pick a dataset"
                raise CodeReferenceError(f"input_{slot} could not be read {what}: {exc}") from exc
        out[slot] = entry
    return out


def _resolved_or_raise(resolved: str, problems: list) -> str:
    """*resolved*, or ``CodeReferenceError`` naming every problem, one of a chip
    the text writes several times once (``describeReferenceProblems``)."""
    if problems:
        raise CodeReferenceError("\n".join(dict.fromkeys(p["message"] for p in problems)))
    return resolved
