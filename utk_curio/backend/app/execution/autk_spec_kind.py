"""What kind of step an Autark document describes, decided as the canvas
decides it.

The twin of ``classifyAutkSpec`` and ``classifyAutkSpecString`` in
``utils/autkSpecKind.ts``; ``utils/autkSpecKind.cases.json`` beside it holds
the cases both run. ``render`` draws a map or a plot, ``compute`` runs WGSL
over layers, ``data`` only loads sources, and anything else is ``unknown``.
A document that draws and has no data source and no pass of its own only
draws its node's input (:func:`only_draws_its_input`), the twin of
``autkOnlyDrawsItsInput``: its node hands on its input as it came, where a node
that draws and also loads or computes hands on what it loads and computes.
A document nobody has written (:func:`is_unwritten`) is ``unknown``: its node
draws the one Curio starts it with, which only draws its input.

Also which tables of the node's input a document's data section reads
(:func:`section_input_tables`), the twin of ``sectionInputTables`` in
``adapters/node/autkDataCompile.ts``, with the cases both run in
``autkSectionInputs.cases.json`` beside it: a data node that reads some
runs on its input on the server too.

And the tables the documents above a node give it by name
(:func:`tables_arriving`), which what its maps and plots draw
(:func:`tables_drawn`) is held against. Below a node that runs code, no document
says them: its stored output does, and the page names them
(``agents/application/solve/fed_tables.py``).
"""
from __future__ import annotations

import json
from typing import NamedTuple

from utk_curio.common import shared_constants

#: autk-db's default workspace: a source that names none, or names it, is in it.
DEFAULT_WORKSPACE: str = shared_constants.read("autkGrammar")["defaultWorkspace"]

#: The step each top-level family describes (``FAMILY_KIND``). A family of
#: None describes none of its own: a layout arranges views, links join them
#: and workspaces set where the sources load, so a document with one is the
#: step its other families describe.
FAMILY_KIND = {
    "map": "render", "plot": "render", "layout": None, "links": None, "workspaces": None,
    "compute": "compute", "data": "data",
}

#: Drawing wins over computing, and computing over loading.
KIND_ORDER = ("render", "compute", "data")

AUTK_GRAMMAR = "AUTK_GRAMMAR"


def is_unwritten(spec_text) -> bool:
    """Whether nobody has written the document a node holds as text: it holds
    none, or an empty one. The canvas then shows the document Curio starts the
    node with for its input, which is not the node's until someone edits it.
    The twin of ``isEmptySpecBuffer`` in ``utils/starterSpec.ts``."""
    return spec_text is None or (isinstance(spec_text, str) and spec_text.strip() in ("", "{}"))


def _names(spec: dict, family: str) -> bool:
    """Whether *spec* names *family*: a map or a plot as soon as it is named,
    a step list only when it holds a step."""
    if FAMILY_KIND[family] == "render":
        return spec.get(family) is not None
    value = spec.get(family)
    return isinstance(value, list) and len(value) > 0


def classify_autk_spec(spec) -> str:
    """``render``, ``compute``, ``data`` or ``unknown`` for a parsed document.
    A map or a plot counts as soon as it is named; a step list only when it
    holds a step."""
    if not isinstance(spec, dict):
        return "unknown"
    for kind in KIND_ORDER:
        if any(FAMILY_KIND[family] == kind and _names(spec, family) for family in FAMILY_KIND):
            return kind
    return "unknown"


def only_draws_its_input(spec) -> bool:
    """Whether a parsed document only draws its node's input: it draws (a map
    or a plot) and has no data source and no pass of its own. Its node hands
    on its input as it came, which a run on the server forwards; a node that
    draws and also loads or computes hands on what it loads and computes, as a
    compute step does, which only the browser makes."""
    return classify_autk_spec(spec) == "render" and not _names(spec, "data") and not _names(spec, "compute")


def _not_json(constant: str):
    raise ValueError(f"{constant} is not JSON")


def _parsed(spec_text):
    """A document as text, read as ``JSON.parse`` reads it, before its chips
    are resolved: a chip standing on its own, ``"color": [!! scenario input_1 !!]``,
    holds its place (``code_references.with_chip_placeholders``), so the
    document is read for what it declares rather than taken for no document.
    None for no document, and for text that is no JSON."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    if not isinstance(spec_text, str) or not spec_text.strip():
        return None
    try:
        return json.loads(with_chip_placeholders(spec_text), parse_constant=_not_json)
    except ValueError:
        return None


def classify_autk_spec_string(spec_text) -> str:
    """:func:`classify_autk_spec` for a document as text, read as
    ``JSON.parse`` reads it, before its chips are resolved (``_parsed``)."""
    return classify_autk_spec(_parsed(spec_text))


def only_draws_its_input_string(spec_text) -> bool:
    """:func:`only_draws_its_input` for a document as text (``_parsed``)."""
    return only_draws_its_input(_parsed(spec_text))


def is_autk_data_node(node: dict, packages=None) -> bool:
    """An Autark node of a saved dataflow whose document only loads data: one
    of a package Curio ships and, with *packages* (a ``TemplateGrammars``, the
    account's), one of the account's own packages too, by the behavior its
    template declares."""
    from utk_curio.backend.app.execution.workflow_spec import normalize_type
    from utk_curio.backend.app.projects.dashboard_payload import _is_autark_node

    node_type = (node or {}).get("type")
    return (
        isinstance(node_type, str)
        and (normalize_type(node_type) == AUTK_GRAMMAR
             or (packages is not None and _is_autark_node(node, packages)))
        and classify_autk_spec_string(node.get("content")) == "data"
    )


def _workspace_of(entry) -> str | None:
    """The workspace *entry* names, or None for the default one, named or not."""
    workspace = entry.get("workspace") if isinstance(entry, dict) else None
    return workspace if isinstance(workspace, str) and workspace and workspace != DEFAULT_WORKSPACE else None


def _table_key(workspace: str | None, name: str) -> str:
    """A table's key: its name in the default workspace, ``<workspace>/<name>``
    in another (``autkTableKey``)."""
    return name if workspace is None else f"{workspace}/{name}"


#: A table as documents name it: the workspace it is in, None for the default
#: one, and its name there.
Table = tuple[str | None, str]


class Arriving(NamedTuple):
    """The tables a node's input gives it: *tables*, each once, by its own
    name, and *names*, every name a document can read one of them by. Those by
    a number, ``input_1``, are among the names only when *numbered*. *kinds* is
    the data type of what each of its circles holds, where that is known."""

    tables: list[Table]
    names: set[Table]
    numbered: bool = False
    kinds: tuple = ()


def _listed(held) -> list[dict]:
    """The objects of *held*, one or a list of them."""
    return [each for each in (held if isinstance(held, list) else [held]) if isinstance(each, dict)]


def _made_tables(sources) -> set[Table]:
    """The tables a data section's sources load and make, as
    ``requestedLayerTables`` names them: an OSM load's layers
    ``<outputTableName>_<layer>`` and tag sets ``<outputTableName>_<name>_<type>``,
    and any other source's ``outputTableName``. A join, a nearby source, an
    update and a drop make none."""
    tables: set[Table] = set()
    for source in _listed(sources):
        out, workspace = source.get("outputTableName"), _workspace_of(source)
        if not isinstance(out, str) or not out:
            continue
        if source.get("type") != "osm":
            tables.add((workspace, out))
            continue
        auto, tag_sets = source.get("autoLoadLayers"), source.get("tagSets")
        layers = auto.get("layers") if isinstance(auto, dict) else None
        tables.update((workspace, f"{out}_{layer}") for layer in (layers if isinstance(layers, list) else []))
        tables.update((workspace, f"{out}_{each['name']}_{each['type']}")
                      for each in _listed(tag_sets) if each.get("name") and each.get("type"))
    return tables


def _loaded_tables(sources: list) -> set[str]:
    """The keys of a data section's own tables: those its sources load and
    make (:func:`_made_tables`), and every name a source gives its table
    (``outputTableName``, an OSM load's and a SQL source's included)."""
    named = {(_workspace_of(source), source["outputTableName"]) for source in _listed(sources)
             if isinstance(source.get("outputTableName"), str) and source["outputTableName"]}
    return {_table_key(*table) for table in _made_tables(sources) | named}


#: The fields each kind of source names the tables it reads in, in the order
#: it reads them, as ``READS`` of ``autkDataCompile.ts`` lists them: a heatmap
#: bins one, a join and a nearby source write onto one what they take of
#: another, a streets source cuts one and a corners source finds the corners
#: of one, and an update or a drop changes one.
_READS = {
    "heatmap": ("joinDataRef",), "join": ("dataRef", "joinDataRef"), "nearby": ("dataRef", "joinDataRef"),
    "streets": ("dataRef",), "corners": ("dataRef",), "update": ("dataRef",), "drop": ("dataRef",),
}

#: The sources that change a table another source made, or one of the node's
#: input, which the node then hands on as they made it.
_CHANGE = ("join", "nearby", "update")


def _in_phase_order(sources: list) -> list:
    """*sources* in the order autk-grammar runs them when no pass runs between
    them: those without ``after``, then those with it (``after: 'compute'``),
    each in the order of ``data``. ``inPhaseOrder`` is the node's twin."""
    return ([source for source in sources if not isinstance(source, dict) or "after" not in source]
            + [source for source in sources if isinstance(source, dict) and "after" in source])


def section_input_tables(spec) -> list[str]:
    """The keys of the tables a document's data section reads from the node's
    input, in the order it first reads them: each table a source reads by name
    (``_READS``), in the entry's workspace, that none of the section's own
    sources loads. The section is read in the order autk-grammar runs it
    (``_in_phase_order``)."""
    sources = spec.get("data") if isinstance(spec, dict) else None
    if not isinstance(sources, list):
        return []
    loaded = _loaded_tables(sources)
    keys: list[str] = []
    for source in _in_phase_order(sources):
        if not isinstance(source, dict) or source.get("type") not in _READS:
            continue
        read = [source.get(field) for field in _READS[source["type"]]]
        for table in read:
            if not isinstance(table, str) or not table:
                continue
            key = _table_key(_workspace_of(source), table)
            if key not in loaded and key not in keys:
                keys.append(key)
    return keys


def reads_input_tables(node: dict) -> bool:
    """Whether the document of an Autark node of a saved dataflow reads tables
    of the node's input in its data section (:func:`section_input_tables`),
    read before its chips are resolved, a chip standing on its own holding its
    place: a chip in a document always names something the input carries."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    content = (node or {}).get("content")
    if not isinstance(content, str) or not content.strip():
        return False
    try:
        spec = json.loads(with_chip_placeholders(content), parse_constant=_not_json)
    except ValueError:
        return False
    return bool(section_input_tables(spec))


def loads_data(spec_text) -> bool:
    """Whether a node loads data where it loads the data section of its
    document, given as text: the document has a data source, and, when it has
    compute passes, one that waits for none of them (``after``), as
    ``loadedSources`` of ``autkDataCompile.ts`` tells them."""
    spec = _parsed(spec_text)
    if not isinstance(spec, dict) or not _names(spec, "data"):
        return False
    return not _names(spec, "compute") or any(
        isinstance(source, dict) and "after" not in source for source in spec["data"])


def hands_on_its_own(spec_text) -> bool:
    """Whether a node hands on tables its document, given as text, loads or
    computes, rather than its input as it came: never one that holds no Autark
    document."""
    spec = _parsed(spec_text)
    return classify_autk_spec(spec) != "unknown" and not only_draws_its_input(spec)


def only_a_browser_makes(spec_text) -> bool:
    """Whether what an Autark node hands on, its document given as text, only
    a browser makes: it computes, or it draws and loads data of its own. One
    that only loads is run on the server, and one that only draws hands on its
    input (:func:`only_draws_its_input`)."""
    spec = _parsed(spec_text)
    return classify_autk_spec(spec) in ("render", "compute") and not only_draws_its_input(spec)


def tables_drawn(spec: dict) -> list[Table]:
    """The tables the layers of a parsed document's maps and its plots read,
    each in the workspace of its map or plot, in the document's order."""
    read = [(view, layer) for view in _listed(spec.get("map")) for layer in _listed(view.get("layerRefs"))]
    read += [(plot, plot) for plot in _listed(spec.get("plot"))]
    return list(dict.fromkeys(
        (_workspace_of(view), held["dataRef"]) for view, held in read
        if isinstance(held.get("dataRef"), str) and held["dataRef"]))


def _tables_a_pass_reads(held: dict) -> set[str]:
    """The names of the tables the compute pass *held* reads in its own
    workspace, its sun's aside (``documentTableRefs`` of ``autkInput.ts``)."""
    groups = [group for key in ("uniforms", "uniformMatrices") if isinstance(group := held.get(key), dict)]
    names = [held.get("dataRef")]
    names += [each.get("dataRef") for key in ("viewpoints", "receivers") for each in _listed(held.get(key))]
    names += [layer.get(key) for layer in _listed(held.get("layers")) for key in ("dataRef", "afterRef")]
    names += [each.get("layer") for group in groups for value in _listed(list(group.values()))
              for each in _listed(value.get("fromFeature"))]
    return {name for name in names if isinstance(name, str) and name}


def tables_made(spec: dict, arrived: set[Table]) -> set[Table]:
    """The tables a parsed document loads, and those its compute passes write
    anew over them and the tables that *arrived*. A pass that names no
    workspace writes in the one its tables came in, as its node places it
    (``inItsTablesWorkspace`` of ``autkInput.ts``): the only other one that
    holds every table it reads, where the default one holds none."""
    made = _made_tables(spec.get("data"))
    for held in _listed(spec.get("compute")):
        out, workspace, known = held.get("outputTableName"), _workspace_of(held), arrived | made
        reads = _tables_a_pass_reads(held)
        if not held.get("workspace") and reads and not any((None, name) in known for name in reads):
            others = {other for other, _name in known if other and all((other, name) in known for name in reads)}
            workspace = others.pop() if len(others) == 1 else None
        if isinstance(out, str) and out:
            made.add((workspace, out))
    return made


def tables_arriving(graph, node_id: str, is_autark) -> Arriving | None:
    """The tables the input of the node *node_id* of *graph* (a parsed
    dataflow, ``workflow_spec.WorkflowSpec``) gives it by their names, read in
    the documents above it (:func:`tables_handed_on`); None when those do not
    say."""
    known = _all_of(_by_their_circles(
        [tables_handed_on(graph, source, is_autark, (node_id,)) for source in graph.upstream_nodes(node_id)]))
    return None if known is None else Arriving(in_order(known), known)


def _by_their_circles(given: list) -> list:
    """*given*, what each circle of an Autark node brings, with each number left
    to its circle (``byTheirCircles`` of ``autkInput.ts``): a table called by
    another circle's is ``input_1_input_0``. That it goes by ``input_1`` when it
    is all its circle brings is for a document to say, as of any number
    (:class:`Arriving`)."""
    from utk_curio.sandbox.util.input_names import name_on_circle

    return [tables and {(workspace, name_on_circle(name, position, len(given))) for workspace, name in tables}
            for position, tables in enumerate(given)]


def in_order(tables) -> list[Table]:
    """*tables* as a refusal lists them: the default workspace's first."""
    return sorted(tables, key=lambda table: (table[0] or "", table[1]))


def tables_handed_on(graph, source: str, is_autark, below: tuple = ()) -> set[Table] | None:
    """The tables the node *source* of *graph* hands the nodes under it, which
    *below* lists, by their names, read in its document and those above it;
    None when those do not say, as for a node that runs code, which names its
    own. *is_autark* tells a node that holds an Autark document. One that only
    loads data hands on what it loads, and the tables of its input a source of
    it changes (``_CHANGE``); one that computes, or draws and loads, hands its
    input on beside what it makes; any other node with no code, a Data Pool or
    a chart, hands on its input as it came."""
    node = next((node for node in graph.nodes if node.id == source), None)
    if node is None or node.category == "code" or source in below:
        return None
    autark, upstream = is_autark(node), graph.upstream_nodes(source)
    spec = None
    if autark and not is_unwritten(node.content):
        try:
            spec = _parsed(graph.node_code(node, "json"))
        except ValueError:
            return None
        if classify_autk_spec(spec) == "data":
            changed = [each for each in _listed(spec["data"]) if each.get("type") in _CHANGE]
            return _made_tables(spec["data"]) | {
                (_workspace_of(each), str(each.get("dataRef"))) for each in changed}
        if classify_autk_spec(spec) == "unknown":
            return None
    elif not upstream:
        return set() if autark else None
    given = [tables_handed_on(graph, each, is_autark, (*below, source)) for each in upstream]
    if spec is None or only_draws_its_input(spec):
        return _all_of(given)
    above = _all_of(_by_their_circles(given))
    return None if above is None else above | tables_made(spec, above)


def _all_of(given: list) -> set[Table] | None:
    """The tables of every one of *given*, None when one of them is."""
    return None if any(tables is None for tables in given) else {table for tables in given for table in tables}
