"""The single source for contracts both the model and the code must agree on.

A contract is something the code enforces: change it and the model, or the
other half of the code, is wrong about what the system accepts. Each one is
defined once. A contract the frontend shares is a JSON file in the frontend's
``src/contracts/``, which the frontend imports and this module reads at import
(``utk_curio/common/shared_constants.py``); the rest are defined here. Nothing
is generated.

The agents read these facts too. A page or prompt in ``agents/`` that states
something the code owns holds a marker for it, and each marker is a field
that ``PROMPT_FIELDS`` renders from the code that owns it (see Prompt fields
below). The backend renders every page and prompt when it starts
(``agent_text``); nothing of them is generated or committed.

Importable from an installed wheel: at import the module reads only the shared
files, and imports only the standard library and their reader. A renderer
reads the files it projects when it is called, and a prompt field imports the
module that owns its fact inside its own function (the built-in agents, the
packages layer, the egress policy), so importing this module never pulls
those in.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

from utk_curio.common import shared_constants

#: The prompt slot an Autark content run reads (``manifest.prompts``): the key the built-in
#: manifests declare and the reply-schema run looks up — one spelling, agreed here.
AUTK_PROMPT_KEY = "autk-grammar"


# --- Render outcome vocabulary ---------------------------------------------
#
# A renderer Curio owns (frontend ``renderOutcome``) counts what it drew and,
# when it drew nothing, reports a journal record whose ``kind`` is
# ``empty-render:<cause>``. The cause decides who is at fault, and therefore
# whether the harness asks for a corrected document or waits on the upstream.
# ``renderCauses.json`` holds the kind and the causes for both sides.

_RENDER_CAUSES = shared_constants.read("renderCauses")

#: The kind a renderer stamps on an empty render, with its cause appended.
EMPTY_RENDER_KIND: str = _RENDER_CAUSES["emptyRenderKind"]


@dataclass(frozen=True)
class RenderCause:
    """One reason a render drew nothing."""

    name: str
    #: Whether rewriting THIS node's document is the repair. False only when
    #: nothing arrived from upstream, so no document could have drawn a thing.
    document_at_fault: bool
    description: str


#: Every cause a renderer can report. The order is the vocabulary's own and new
#: causes are appended; which cause wins when several apply is decided by the
#: rule order in ``renderOutcome``.
RENDER_CAUSES: tuple[RenderCause, ...] = tuple(
    RenderCause(name, cause["documentAtFault"], cause["description"])
    for name, cause in _RENDER_CAUSES["causes"].items()
)

#: The cause names alone, in table order.
EMPTY_RENDER_CAUSES: tuple[str, ...] = tuple(cause.name for cause in RENDER_CAUSES)

_AT_FAULT = {cause.name: cause.document_at_fault for cause in RENDER_CAUSES}


def is_document_at_fault(cause: object) -> bool:
    """Whether an empty render with this cause is the DOCUMENT's problem.

    Read from ``RENDER_CAUSES``. A cause this build does not know is treated as
    the document's fault, so a correction is still asked for: only a cause the
    table marks as not at fault spares the document.
    """
    return _AT_FAULT.get(str(cause or ""), True)


# --- Solve stop reasons ------------------------------------------------------
#
# A node's repair loop (``solve/verified_loop.py``) reports why it stopped as
# ``stoppedBy``. The failure sentences, the loop's trace, the attempts card and
# the per-node Solve row all say it with the phrase ``solveStopReasons.json``
# gives it; ARCHITECTURE's "The Solve loop" says when each reason happens.


@dataclass(frozen=True)
class StopReason:
    """One reason a node's repair loop stopped, and how it reads."""

    key: str
    #: A clause that continues a sentence: it follows "3 attempts · " on the
    #: card and sits in the parentheses of "not fixed after 3 attempts (...)".
    phrase: str


#: Every reason a repair loop can stop. New reasons are appended.
SOLVE_STOP_REASONS: tuple[StopReason, ...] = tuple(
    StopReason(key, phrase) for key, phrase in shared_constants.read("solveStopReasons")["phrases"].items()
)


def one_phrase_per_reason(reasons: tuple[StopReason, ...]) -> dict[str, str]:
    """``{key: phrase}`` for *reasons*. A key given twice raises, where a
    dict literal would keep the last phrase and say nothing."""
    phrases: dict[str, str] = {}
    for reason in reasons:
        if reason.key in phrases:
            raise ValueError(f"the stop reason {reason.key!r} is given twice")
        phrases[reason.key] = reason.phrase
    return phrases


#: ``stoppedBy`` -> the words every surface shows for it.
STOPPED_BY_PHRASES: dict[str, str] = one_phrase_per_reason(SOLVE_STOP_REASONS)


# --- Autark grammar ---------------------------------------------------------
#
# The grammar is defined upstream: autk-grammar generates a JSON Schema from its
# TypeScript types, and ``schemas/autk-grammar.v1.json`` is a byte-for-byte copy
# of the released file (``scripts/sync_autk_schema.py``). The renderers below
# read that file. The Curio facts they add, how a node names its input and the
# grammar's words for the views of a document it refuses, are in
# ``autkGrammar.json`` with the top-level families the node routes, which a
# test holds to the schema's.

_AUTK_GRAMMAR = shared_constants.read("autkGrammar")

#: The vendored schema, beside this module so an installed wheel carries it.
# domain/contracts.py -> agents/schemas/ (one level up since the module moved into domain/, memo dev/142 B1)
AUTK_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "autk-grammar.v1.json"
#: The template whose content is an Autark document.
AUTK_TEMPLATE = "curio.builtin/autk-grammar"
#: The grammar an Autark document is written in, as a template names it (``grammarId``).
AUTK_GRAMMAR_ID = "autk-grammar"
#: What the Autark starter writes in a layer it colors by a column, past the
#: column itself, by the starter ladder's rule id (``AUTK_STARTER_LADDER``,
#: ``utils/autkDefaultSpec.ts``): the column's type and the color map,
#: whatever the input.
AUTK_STARTER_COLORING: dict[str, dict[str, str]] = _AUTK_GRAMMAR["starterColoring"]
#: What a Vega-Lite or Autark node calls its inputs: ``input_0``, ``input_1``,
#: ... in circle order. An upstream Autark node's layers keep their table names.
INPUT_TABLE_PREFIX: str = _AUTK_GRAMMAR["inputTablePrefix"]


def input_table_name(position: int) -> str:
    """The name a grammar node's input at *position* is read by.
    ``inputTableName`` in the frontend's ``contracts/autkGrammar.ts`` is the
    node's twin; ``autkGrammar.cases.json`` beside it holds the cases both run."""
    return f"{INPUT_TABLE_PREFIX}{position}"


#: What a document whose views autk-grammar refuses is told, in the grammar's
#: own words, by rule: an empty id, an id two views share, two plots known by
#: one name, a link that names no plot, no map or no layer of its map, and a map
#: that shares the lens of no map that has one of its own to share. The
#: node's error (``autkViewProblem`` in ``contracts/autkGrammar.ts``) and the
#: agents' document check (``document_validation``) say these words.
AUTK_VIEW_RULES: dict[str, str] = dict(_AUTK_GRAMMAR["viewRules"])


def _list_of(value: object) -> list:
    """*value* as a list: none (or null) is an empty list, and one value a list of one."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _field_of(view: object, key: str) -> str | None:
    """A view's own string field *key*, or None when it writes none."""
    value = view.get(key) if isinstance(view, dict) else None
    return value if isinstance(value, str) else None


def _plot_name(plot: object) -> str | None:
    """The name autk-grammar knows a plot by: its ``id``, else its ``dataRef``."""
    return _field_of(plot, "id") if _field_of(plot, "id") is not None else _field_of(plot, "dataRef")


def _layer_id(layer: object) -> str | None:
    """A map layer's id in its map: its ``title``, else its ``dataRef``."""
    return _field_of(layer, "title") if _field_of(layer, "title") is not None else _field_of(layer, "dataRef")


def _shown(value: str | None) -> str:
    """A field as the grammar's sentence shows it: one a link or a plot leaves
    out reads ``undefined``, as in the node's words."""
    return "undefined" if value is None else value


def autk_view_problem(document: object) -> str | None:
    """What *document* is told when autk-grammar refuses its views, in the
    grammar's words (``AUTK_VIEW_RULES``), else None. An id names one view:
    no id is empty, and no two maps or plots share one. A plot without an id
    is known by its ``dataRef``, so no two plots are known by one name. Each
    link names a plot (its ``id``, else its ``dataRef``), a map by its ``id``
    and a layer of that map: its ``layer``, a layer's ``title``, else its
    ``dataRef``, or without it a layer that draws the plot's table. A link
    whose target names a plot and no map links two plots, which the grammar
    draws and a node does not run yet (``autk_plot_link_problem``). A map
    whose ``lens`` is a name shares the lens of the map with that ``id``,
    another map of its workspace that has a lens of its own. Links
    join views: a document that draws none is told it runs nothing, not of
    its links. ``autkViewProblem`` is the node's twin, held to this function by the
    cases in ``autkGrammar.cases.json``."""
    if not isinstance(document, dict):
        return None
    maps, plots = _list_of(document.get("map")), _list_of(document.get("plot"))
    ids: set[str] = set()
    for view in [*maps, *plots]:
        view_id = _field_of(view, "id")
        if view_id is None:
            continue
        if view_id == "":
            return AUTK_VIEW_RULES["emptyId"]
        if view_id in ids:
            return _fill(AUTK_VIEW_RULES["sharedId"], id=view_id)
        ids.add(view_id)
    named: dict[str, bool] = {}
    for plot in plots:
        name = _plot_name(plot)
        if name is None:
            continue
        has_id = _field_of(plot, "id") is not None
        if name in named:
            if not named[name] and not has_id:
                return _fill(AUTK_VIEW_RULES["plotsWithoutIds"], table=name)
            return _fill(AUTK_VIEW_RULES["plotIdIsDataRef"], id=name)
        named[name] = has_id
    for index, view in enumerate(maps):
        name = _field_of(view, "lens")
        if name is None:
            continue
        values = {"map": str(index), "id": name}
        owner = next((other for other in maps if other is not view and _field_of(other, "id") == name), None)
        if owner is None:
            return _fill(AUTK_VIEW_RULES["lensMap"], **values)
        if "lens" not in owner:
            return _fill(AUTK_VIEW_RULES["lensMissing"], **values)
        if isinstance(owner["lens"], str):
            return _fill(AUTK_VIEW_RULES["lensShared"], **values, owner=owner["lens"])
        if _workspace_of(owner) != _workspace_of(view):
            return _fill(AUTK_VIEW_RULES["lensWorkspace"], **values)
    links = document.get("links") if maps or plots else None
    for link in links if isinstance(links, list) else []:
        source, target = _shown(_field_of(link, "source")), _shown(_field_of(link, "target"))
        plot = next((p for p in plots if _plot_name(p) == source), None)
        if plot is None:
            return _fill(AUTK_VIEW_RULES["linkSource"], source=source)
        target_map = next((m for m in maps if _field_of(m, "id") == target), None)
        if target_map is None and any(_plot_name(p) == target for p in plots):
            continue
        if target_map is None:
            return _fill(AUTK_VIEW_RULES["linkTarget"], target=target)
        layer, table = _field_of(link, "layer"), _field_of(plot, "dataRef")
        layers = _list_of(target_map.get("layerRefs"))
        if layer is not None:
            if not any(_layer_id(each) == layer for each in layers):
                return _fill(AUTK_VIEW_RULES["linkLayer"], source=source, target=target, layer=layer)
        elif not any(_field_of(each, "dataRef") == table for each in layers):
            return _fill(AUTK_VIEW_RULES["linkTable"], source=source, target=target, table=_shown(table))
    return None


#: The keys autk-grammar 5 renamed, each where it is written and its new name.
#: ``in`` is ``""`` for the document, or a section whose one object or each
#: object of its list holds the key (``"compute[]"`` a pass), or a list in each
#: of those objects, a dot before it (``"map[].layerRefs[]"`` each layer of
#: each map).
AUTK_RENAMED_KEYS: tuple[dict, ...] = tuple(_AUTK_GRAMMAR["renamedKeys"])
#: The keys of autk-grammar 5 a node does not run yet, each where it is
#: written; with ``value``, only that value of the key counts (a heatmap
#: source is ``"type": "heatmap"``). The step that runs one takes it out of the
#: file.
AUTK_NOT_RUN_YET: tuple[dict, ...] = tuple(_AUTK_GRAMMAR["notRunYet"])
#: The kinds of data source that make a raster table, a heatmap and a GeoTIFF:
#: a compute pass over one of their tables is not run (``autk_raster_pass_problem``).
AUTK_RASTER_SOURCES: tuple[str, ...] = tuple(_AUTK_GRAMMAR["rasterSources"])
#: autk-db's default workspace, where a source or a pass that names none keeps
#: and reads its tables.
AUTK_DEFAULT_WORKSPACE: str = _AUTK_GRAMMAR["defaultWorkspace"]


def _objects_at(document: dict, place: str) -> list[tuple[str, object]]:
    """Each object *document* holds where *place* says, with its path
    (``map``, ``compute[0]``, ``map[1].layerRefs[0]``): through each step of
    the place, the one object or each object of a list its key holds in each
    object before. ``objectsAt`` is the node's twin."""
    found: list[tuple[str, object]] = [("", document)]
    if place == "":
        return found
    for step in place.split("."):
        key = step.removesuffix("[]")
        reached: list[tuple[str, object]] = []
        for path, holder in found:
            held = holder.get(key) if isinstance(holder, dict) else None
            if held is None:
                continue
            at = f"{path}.{key}" if path else key
            if isinstance(held, list):
                reached += [(f"{at}[{i}]", item) for i, item in enumerate(held)]
            else:
                reached.append((at, held))
        found = reached
    return found


def _written(document: dict, rule: dict) -> str | None:
    """The path of the first object of *document* that writes *rule*'s key, or None."""
    for path, held in _objects_at(document, rule["in"]):
        if not isinstance(held, dict) or held.get(rule["key"]) is None:
            continue
        if "value" in rule and held[rule["key"]] != rule["value"]:
            continue
        return path
    return None


def _fill(template: str, **values: str) -> str:
    """*template* with each ``{name}`` replaced by its value."""
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), template)


def _not_run_yet(what: str, path: str) -> str:
    """What a document is told of *what* it uses that a node does not run yet,
    written at *path* (``""`` for the document itself)."""
    at = _fill(_AUTK_GRAMMAR["keyAt"], path=path) if path else ""
    return _fill(_AUTK_GRAMMAR["notRunYetKey"], what=what, at=at)


def _workspace_of(held: object) -> str | None:
    """The workspace *held* (a source, a pass or a raster) names, or None for
    the default one (``AUTK_DEFAULT_WORKSPACE``), named or not."""
    workspace = held.get("workspace") if isinstance(held, dict) else None
    return workspace if isinstance(workspace, str) and workspace and workspace != AUTK_DEFAULT_WORKSPACE else None


def sees_from_places(held: object) -> bool:
    """Whether the compute pass *held* measures what is seen from places: an
    ``impact`` pass, a ``shade`` pass, which asks of each place whether a
    building hides the sun there, and a ``render`` pass whose viewpoints look
    their own way (``direction``) or that counts by class (``by``, a layer's
    ``classProperty``). ``seesFromPlaces`` is the node's twin."""
    if not isinstance(held, dict) or held.get("type") not in ("impact", "shade", "render"):
        return False
    writes = lambda entry, key: isinstance(entry, dict) and key in entry  # noqa: E731
    return held["type"] != "render" or writes(held.get("viewpoints"), "direction") or writes(held.get("aggregation"), "by") or any(
        writes(layer, "classProperty") for layer in _list_of(held.get("layers")))


def without_empty_ids(document: object) -> object:
    """*document* as its node runs it, with each column of ids that a
    ``shade`` pass names by an empty text taken out, of its layers' buildings
    and of what it measures. A widget a person emptied leaves such a text, and
    it names no column: each row is then a building of its own, as where none
    is written. ``withoutEmptyIds`` is the node's twin."""
    if not isinstance(document, dict) or not isinstance(document.get("compute"), list):
        return document

    def named(held: object) -> object:
        ids = _field_of(held, "objectIdProperty")
        if ids is None or ids.strip():
            return held
        return {key: value for key, value in held.items() if key != "objectIdProperty"}

    def told(held: object) -> object:
        if not isinstance(held, dict) or held.get("type") != "shade":
            return held
        layers = held.get("layers")
        read = {"layers": [named(layer) for layer in layers]} if isinstance(layers, list) else {}
        return {**held, **read, **({"receivers": named(held["receivers"])} if "receivers" in held else {})}

    return {**document, "compute": [told(held) for held in document["compute"]]}


#: A text of ``code_references.asked_text``, and an input's own name.
_ASKED_RE = re.compile(re.escape(INPUT_TABLE_PREFIX) + r"(?:(?P<input>\d+)(?P<lacks>\??)|\?)(?::(?P<layer>.+))?")


def _asked_of(ref: object) -> tuple[int | None, bool, str] | None:
    """What *ref* asks of an input (``code_references.asked_text``): the
    input's position, None when nothing is connected to it, whether it may
    lack the layer, and the layer. None for the name of a table."""
    asked = _ASKED_RE.fullmatch(ref) if isinstance(ref, str) else None
    if asked is None or (asked["input"] and not asked["lacks"] and not asked["layer"]):
        return None
    return int(asked["input"]) if asked["input"] else None, asked["lacks"] != "", asked["layer"] or ""


def with_layers_found(document: object, layers_of: Callable[[int, str | None], list | None]) -> dict:
    """*document* with each layer its maps ask an input for
    (``code_references.asked_text``) under the name that the node calls it.
    *layers_of* gives the layers of the input at a position in a workspace,
    ``{"name", "rows"}`` each, with the ``table`` the node calls it where that
    is another name, or None where they are not known, which leaves
    what is asked of it as it is. Of an input whose circle may stay empty, a
    map layer it does not have, or has no row of, is left out without a word:
    so is one of an input that is not there.

    Returns ``{"document", "missing", "unread"}``: ``missing`` is the first
    layer asked of another input that does not have it, and ``unread`` lists
    each input that is there and that no map found a layer of, with what the
    maps asked of it. ``withLayersFound`` is the node's twin, held to this
    function by the cases in ``autkGrammar.cases.json``."""
    from utk_curio.backend.app.execution.code_references import ANY_LAYER, asks_by_kind, layer_asked_for

    missing: list[dict] = []
    unread: dict[int, dict] = {}
    found: set[int] = set()

    def in_map(view: object) -> object:
        if not isinstance(view, dict) or not isinstance(view.get("layerRefs"), list):
            return view
        refs: list = []
        for ref in view["layerRefs"]:
            asked = _asked_of(ref.get("dataRef")) if isinstance(ref, dict) else None
            if asked is None:
                refs.append(ref)
                continue
            position, may_lack, layer = asked
            if position is None:
                continue
            layers = layers_of(position, _workspace_of(view))
            if layers is None:
                refs.append(ref)
                continue
            names = [each["name"] for each in layers]
            name = layer_asked_for(layer, names)
            if name is not None and (not may_lack or any(each["name"] == name and each["rows"] for each in layers)):
                found.add(position)
                refs.append({**ref, "dataRef": next(each for each in layers if each["name"] == name).get("table", name)})
            elif not may_lack:
                missing.append({"input": position, "layer": layer, "layers": names})
                refs.append(ref)
            else:
                held = unread.setdefault(
                    position, {"input": position, "asked": [], "layers": [each["name"] for each in layers if each["rows"]]})
                kind = layer.removeprefix(ANY_LAYER) if asks_by_kind(layer) else layer
                held["asked"] += [kind] if kind not in held["asked"] else []
        return {**view, "layerRefs": refs}

    told = document
    if isinstance(document, dict) and "map" in document:
        maps = document["map"]
        told = {**document, "map": [in_map(view) for view in maps] if isinstance(maps, list) else in_map(maps)}
    return {"document": told, "missing": missing[0] if missing else None,
            "unread": [held for position, held in unread.items() if position not in found]}


#: The keys a document names a table at, in a view, a pass, a source of its
#: data, a link or a basemap.
_TABLE_KEYS = ("dataRef", "joinDataRef", "afterRef", "mapRef", "layer", "urlTemplate")


def autk_asked_elsewhere_problem(document: object) -> str | None:
    """What a document is told that asks an input for a layer
    (``code_references.asked_text``) where no run looks for one, anywhere but
    as a layer of a map, else None. ``autkAskedElsewhereProblem`` is the
    node's twin."""
    def asked_in(held: object, path: str, is_layer: bool) -> str | None:
        if isinstance(held, list):
            return next(filter(None, (asked_in(each, f"{path}[{at}]", is_layer) for at, each in enumerate(held))), None)
        if not isinstance(held, dict):
            return None
        for key, value in held.items():
            # The rows a source writes inline name no table.
            if key.endswith("Object"):
                continue
            at = f"{path}.{key}" if path else key
            asked = _asked_of(value) if key in _TABLE_KEYS and not (is_layer and key == "dataRef") else None
            if asked is not None:
                words = _AUTK_GRAMMAR["notConnected" if asked[0] is None else "askedElsewhere"]
                return _fill(words, at=at, layer=asked[2])
            said = asked_in(value, at, key == "layerRefs" and re.fullmatch(r"map(\[\d+\])?", path) is not None)
            if said:
                return said
        return None

    return asked_in(document, "", False)


def _writes_raster(held: dict) -> bool:
    """Whether the compute pass *held* writes a raster: a ``shade`` pass over
    the ``cells`` of its areas. ``writesRaster`` is the node's twin."""
    receivers = held.get("receivers")
    strategy = receivers.get("strategy") if isinstance(receivers, dict) else None
    return held.get("type") == "shade" and isinstance(strategy, dict) and strategy.get("type") == "cells"


def _tables_of_rows(held: object) -> list[tuple[str, str | None]]:
    """The tables of the compute pass *held* that may be no raster, each with
    the workspace it is read in: its ``dataRef``, and all that a pass sees from
    places (``sees_from_places``): its viewpoints, a ``shade`` pass's
    receivers, its layers' in either city, and a ``shade`` pass's sun, in the
    workspace ``sun`` names, else the pass's. ``tablesOfRows`` is the node's
    twin."""
    if not isinstance(held, dict):
        return []
    names = [held.get("dataRef")]
    if sees_from_places(held):
        names = [_field_of(held.get(key), "dataRef") for key in ("viewpoints", "receivers")]
        names += [_field_of(layer, key) for layer in _list_of(held.get("layers")) for key in ("dataRef", "afterRef")]
    tables = [(name, _workspace_of(held)) for name in names]
    if held.get("type") == "shade" and isinstance(sun := held.get("sun"), dict):
        own = sun if sun.get("workspace") is not None else held
        tables.append((sun.get("dataRef"), _workspace_of(own)))
    return [(name, workspace) for name, workspace in tables if isinstance(name, str)]


def autk_raster_pass_problem(document: object, rasters) -> str | None:
    """What a document is told when one of its compute passes reads a raster,
    else None: the first pass whose ``dataRef``, in the pass's workspace, is one
    of *rasters* (each ``{"name", "workspace"}``, the workspace left out for the
    default one), or one of the tables a pass sees from places
    (``_tables_of_rows``), or the raster a pass before it wrote
    (``_writes_raster``), with where it is written, as a key a node does not
    run yet is told (the file's ``rasterPass``). A pass computes one value for
    each feature of the table it reads, and a raster holds all its cells in one
    feature, of which nothing is seen. ``autkRasterPassProblem`` is the node's
    twin."""
    if not isinstance(document, dict):
        return None
    held_rasters = {(raster.get("name"), _workspace_of(raster)) for raster in rasters}
    # The rasters the passes before this one wrote: a later pass can write rows under the name of one.
    made: set[tuple[str, str | None]] = set()
    for path, held in _objects_at(document, "compute[]"):
        for table in _tables_of_rows(held):
            if table in held_rasters or table in made:
                return _not_run_yet(_fill(_AUTK_GRAMMAR["rasterPass"], table=table[0]), path)
        written = _field_of(held, "outputTableName")
        if written is None:
            continue
        made.discard((written, _workspace_of(held)))
        if _writes_raster(held):
            made.add((written, _workspace_of(held)))
    return None


def _own_rasters(document: dict) -> list[dict]:
    """The tables *document*'s own data sources of ``AUTK_RASTER_SOURCES``
    kinds write, its heatmaps and GeoTIFFs, each with the workspace it is in."""
    rasters = []
    for _path, held in _objects_at(document, "data[]"):
        if not isinstance(held, dict):
            continue
        table = held.get("outputTableName")
        if held.get("type") in AUTK_RASTER_SOURCES and isinstance(table, str) and table:
            rasters.append({"name": table, "workspace": _workspace_of(held)})
    return rasters


def _listed(held: object) -> list:
    """*held* as a list: none is an empty list, and one value a list of one."""
    if held is None:
        return []
    return held if isinstance(held, list) else [held]


def _changed_in_place(document: dict) -> dict[str, int]:
    """The tables *document*'s compute passes change in place without keeping
    the result in autk-db, each by its key with the first such pass's place in
    ``compute``: a GPGPU or clusters pass without ``outputTableName`` or
    ``writeBack``, in the pass's workspace. ``changedInPlace`` is the node's twin."""
    changed: dict[str, int] = {}
    for at, held in enumerate(_listed(document.get("compute"))):
        if not isinstance(held, dict):
            continue
        out, table, workspace = held.get("outputTableName"), held.get("dataRef"), _workspace_of(held)
        in_place = held.get("type") in (None, "gpgpu", "clusters") and not (isinstance(out, str) and out)
        if not in_place or held.get("writeBack") or not isinstance(table, str) or not table:
            continue
        changed.setdefault(table if workspace is None else f"{workspace}/{table}", at)
    return changed


def autk_osm_elements_problem(document: object) -> str | None:
    """What a document is told when its views read an OpenStreetMap table its
    own data section loads both as OpenStreetMap elements (``osmElements``) and
    row by row, else None: the first view that reads such a table otherwise
    than the first view of it did, with where it is written, as a key a node
    does not run yet is told (the file's ``osmElementsMixed``). A node's
    loaders read such a table one way, which every view of it then draws. Its
    tables are an area's layers, ``<outputTableName>_<layer>``, and tag sets,
    ``<outputTableName>_<name>_<type>``, each in the source's workspace; a view
    reads its table in its own. A table of the node's input is read row by row,
    whatever a view says. The maps' layers are read first, then the plots.
    So is a view that reads such a table as elements while a compute pass
    changes it in place without ``writeBack`` (the file's ``osmElementsInPlace``,
    ``_changed_in_place``). ``autkOsmElementsProblem`` is the node's twin."""
    if not isinstance(document, dict):
        return None

    def key(held: object, table: str) -> str:
        workspace = _workspace_of(held)
        return table if workspace is None else f"{workspace}/{table}"

    own: set[str] = set()
    for _path, source in _objects_at(document, "data[]"):
        if not isinstance(source, dict) or source.get("type") != "osm":
            continue
        out = source.get("outputTableName")
        if not isinstance(out, str) or not out:
            continue
        auto = source.get("autoLoadLayers")
        layers = [f"{out}_{layer}" for layer in _listed(auto.get("layers") if isinstance(auto, dict) else None)]
        tag_sets = [f"{out}_{tag_set['name']}_{tag_set['type']}" for tag_set in _listed(source.get("tagSets"))
                    if isinstance(tag_set, dict) and tag_set.get("name") and tag_set.get("type")]
        own.update(key(source, table) for table in layers + tag_sets)
    # Each such table and the way its first view reads it, by key.
    first_way: dict[str, bool] = {}
    in_place = _changed_in_place(document)

    def problem_of(view: object, reader: object) -> str | None:
        table = reader.get("dataRef") if isinstance(reader, dict) else None
        if not isinstance(table, str):
            return None
        table_key = key(view, table)
        if table_key not in own:
            return None
        as_elements = reader.get("osmElements") is True
        first_way.setdefault(table_key, as_elements)
        if first_way[table_key] != as_elements:
            return _fill(_AUTK_GRAMMAR["osmElementsMixed"], table=table_key)
        if as_elements and table_key in in_place:
            return _fill(_AUTK_GRAMMAR["osmElementsInPlace"], table=table_key, **{"pass": str(in_place[table_key])})
        return None

    for path, view in _objects_at(document, "map[]"):
        layers = view.get("layerRefs") if isinstance(view, dict) else None
        for i, layer in enumerate(_listed(layers)):
            what = problem_of(view, layer)
            if what is not None:
                at = f"{path}.layerRefs[{i}]" if isinstance(layers, list) else f"{path}.layerRefs"
                return _not_run_yet(what, at)
    for path, plot in _objects_at(document, "plot[]"):
        what = problem_of(plot, plot)
        if what is not None:
            return _not_run_yet(what, path)
    return None


def autk_plot_link_problem(document: object) -> str | None:
    """What a document is told when one of its links joins two plots, else
    None: the first link whose target names a plot (its ``id``, else its
    ``dataRef``) and no map (by its ``id``), with where it is written, as a key
    a node does not run yet is told (the file's ``plotToPlotLink``).
    autk-grammar 5.7.4 draws such a link, and a node links a plot to a map
    only. ``autkPlotLinkProblem`` is the node's twin."""
    if not isinstance(document, dict):
        return None
    maps, plots = _list_of(document.get("map")), _list_of(document.get("plot"))
    for path, link in _objects_at(document, "links[]"):
        target = _field_of(link, "target")
        if target is None or any(_field_of(m, "id") == target for m in maps):
            continue
        if any(_plot_name(p) == target for p in plots):
            what = _fill(_AUTK_GRAMMAR["plotToPlotLink"], source=_shown(_field_of(link, "source")), target=target)
            return _not_run_yet(what, path)
    return None


def autk_flow_data_problem(document: object) -> str | None:
    """What a document is told when a map's ``flowData`` reads its trips from
    a table a compute pass writes under a name of its own, else None: the
    first such map, with where it is written, as a key a node does not run yet
    is told (the file's ``flowDataOfPass``). Both are of one workspace, the
    map's and the pass's. A pass that changes a table in place leaves the
    columns the table was loaded with, which a ``flowData`` reads.
    ``autkFlowDataProblem`` is the node's twin."""
    if not isinstance(document, dict):
        return None

    def over(held: object) -> str | None:
        sources = [held, *(held.get(key) for key in ("viewpoints", "receivers"))] if isinstance(held, dict) else []
        return next((table for source in sources if (table := _field_of(source, "dataRef")) is not None), None)

    for path, view in _objects_at(document, "map[]"):
        table = _field_of(view.get("flowData") if isinstance(view, dict) else None, "dataRef")
        if not table:
            continue
        for i, held in enumerate(_list_of(document.get("compute"))):
            if (_field_of(held, "outputTableName") == table and over(held) != table
                    and _workspace_of(held) == _workspace_of(view)):
                return _not_run_yet(_fill(_AUTK_GRAMMAR["flowDataOfPass"], table=table, **{"pass": str(i)}), path)
    return None


def autk_tiles_on_terrain_problem(document: object) -> str | None:
    """What a document is told when people would select the tiles of a map
    with terrain, else None: a map whose basemap sets ``isPick: true`` and that
    writes a ``terrain``, whichever layer takes the map's picks. The words are
    the grammar's own (the file's ``tilesOnTerrain``), whose run takes an empty
    ``terrain`` for one. ``autkTilesOnTerrainProblem`` is the node's twin."""
    if not isinstance(document, dict):
        return None
    for _path, view in _objects_at(document, "map[]"):
        basemap = view.get("basemap") if isinstance(view, dict) else None
        if not isinstance(basemap, dict) or basemap.get("isPick") is not True:
            continue
        terrain = view.get("terrain")
        if terrain or isinstance(terrain, (dict, list)):
            return _AUTK_GRAMMAR["tilesOnTerrain"]
    return None


#: What a ``nearby`` source takes of the points near a row: each is a list of
#: their columns. ``NEARBY_TAKES`` is the node's twin.
_NEARBY_TAKES = ("sum", "mean", "min", "max")


def autk_nothing_taken_problem(document: object) -> str | None:
    """What a document is told with a ``nearby`` source that takes no column of
    its points, as the widgets of a new node leave it, else None (the file's
    ``nothingTaken``): in a document of several sources, with where it is
    written. ``autkNothingTakenProblem`` is the node's twin."""
    if not isinstance(document, dict):
        return None
    sources = _objects_at(document, "data[]")
    for path, source in sources:
        if not isinstance(source, dict) or source.get("type") != "nearby":
            continue
        if not any(_list_of(source.get(take)) for take in _NEARBY_TAKES):
            at = _fill(_AUTK_GRAMMAR["keyAt"], path=path) if len(sources) > 1 else ""
            return _fill(_AUTK_GRAMMAR["nothingTaken"], at=at)
    return None


def autk_key_problem(document: object) -> str | None:
    """What a document that writes a key a node does not run is told, else
    None: a key autk-grammar 5 renamed first, named with its new name
    (``AUTK_RENAMED_KEYS``), then a key a node does not run yet
    (``AUTK_NOT_RUN_YET``), the first the document writes, with where it is
    written, then a link from one plot to another (``autk_plot_link_problem``),
    then a map's trips read from a table a compute pass writes
    (``autk_flow_data_problem``), then an OpenStreetMap table of its own read
    both as elements and row by row (``autk_osm_elements_problem``), then a
    compute pass over a raster the document's own data, or a pass before it,
    writes (``autk_raster_pass_problem``), then tiles selected on a map with
    terrain (``autk_tiles_on_terrain_problem``), and last a layer asked of an
    input anywhere but as a layer of a map (``autk_asked_elsewhere_problem``),
    and a source that takes no column of the points near its rows
    (``autk_nothing_taken_problem``).
    ``autkKeyProblem`` is the node's twin, held to this function by the cases
    in ``autkGrammar.cases.json``."""
    if not isinstance(document, dict):
        return None

    def at(path: str) -> str:
        return _fill(_AUTK_GRAMMAR["keyAt"], path=path) if path else ""

    for rule in AUTK_RENAMED_KEYS:
        path = _written(document, rule)
        if path is not None:
            return _fill(_AUTK_GRAMMAR["renamedKey"], key=rule["key"], at=at(path), renamedTo=rule["renamedTo"])
    for rule in AUTK_NOT_RUN_YET:
        path = _written(document, rule)
        if path is not None:
            return _not_run_yet(rule["what"], path)
    return (autk_plot_link_problem(document) or autk_flow_data_problem(document)
            or autk_osm_elements_problem(document) or autk_raster_pass_problem(document, _own_rasters(document))
            or autk_tiles_on_terrain_problem(document) or autk_asked_elsewhere_problem(document)
            or autk_nothing_taken_problem(document))


#: A chip standing as a whole value: ``REFERENCE_RE`` in
#: ``execution/code_references.py``, with nothing around it.
_WHOLE_CHIP_RE = re.compile(r"\[!!\s*(.*?)\s*!!\]")
#: The name of an input, as :func:`input_table_name` writes it.
_INPUT_NAME_RE = re.compile(re.escape(INPUT_TABLE_PREFIX) + r"(?:0|[1-9][0-9]*)")


def autk_map_tiles_input(view: object) -> str | None:
    """The input *view*, a map, draws as map tiles, or None. A map names it as
    the ``urlTemplate`` of its basemap's source, where a tile service's
    address stands otherwise: ``"basemap": {"source": {"urlTemplate":
    "input_0", "attribution": ""}}``. Before a document's chips are resolved
    the name stands there as its chip, ``"[!! input_0 !!]"``, which names the
    same input. ``autkMapTilesInput`` is the node's twin."""
    basemap = view.get("basemap") if isinstance(view, dict) else None
    template = _field_of(basemap.get("source") if isinstance(basemap, dict) else None, "urlTemplate")
    if template is None:
        return None
    chip = _WHOLE_CHIP_RE.fullmatch(template)
    name = chip.group(1) if chip else template
    return name if _INPUT_NAME_RE.fullmatch(name) else None


def autk_map_tiles(document: object) -> list[dict[str, str]]:
    """Each map of *document* that draws an input as map tiles
    (:func:`autk_map_tiles_input`): ``path``, where the map is written, and
    ``input``, that input's name. ``autkMapTiles`` is the node's twin."""
    if not isinstance(document, dict):
        return []
    drawn = [(path, autk_map_tiles_input(view)) for path, view in _objects_at(document, "map[]")]
    return [{"path": path, "input": name} for path, name in drawn if name is not None]


def autk_map_tiles_only(document: object) -> list[str]:
    """The inputs *document* draws as map tiles and names nowhere else, each
    once: the node loads none of them, and a dashboard's page holds none of
    their rasters (``projects/dashboard_payload.py``). A basemap reads no
    table, so its title and its credit may say the input's name. Every other
    text of the document counts, whatever it says of the input: a layer's or a
    plot's ``dataRef``, a query, a plot's title, and the name of another table
    the input brings, ``input_0_1``. So an input the document may read is never
    one of these. ``autkMapTilesOnly`` is the node's twin."""
    drawn = list(dict.fromkeys(tiles["input"] for tiles in autk_map_tiles(document)))
    if not drawn:
        return []
    texts: list[str] = []
    left: list = [document]
    while left:
        value = left.pop()
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, list):
            left.extend(value)
        elif isinstance(value, dict):
            texts.extend(value)
            left.extend(held for key, held in value.items() if key != "basemap")

    def named(name: str) -> bool:
        written = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9])")
        return any(written.search(text) for text in texts)

    return [name for name in drawn if not named(name)]


def autk_map_tiles_problem(document: object, inputs: list[str] | None) -> str | None:
    """What a document is told when a map draws as map tiles an input its node
    does not have, else None: the first such map, with where it is written
    (the file's ``mapTilesInputMissing``). *inputs* are the names of the node's
    inputs, or None when they are not known. Nothing is said over a node with
    no input yet, which asks for one itself. ``autkMapTilesProblem`` is the
    node's twin, held to this function by the cases in
    ``autkGrammar.cases.json``."""
    if not inputs:
        return None
    missing = next((tiles for tiles in autk_map_tiles(document) if tiles["input"] not in inputs), None)
    if missing is None:
        return None
    return _fill(_AUTK_GRAMMAR["mapTilesInputMissing"], at=_fill(_AUTK_GRAMMAR["keyAt"], path=missing["path"]),
                 input=missing["input"], inputs=", ".join(inputs))


#: An input's chip as it reads in words, ``[!! input 0 !!]``, for the table ``input_0``.
_INPUT_WORDS_RE = re.compile(r"input\s+([0-9]+)")


def autk_table_named(ref: object) -> str | None:
    """The table *ref* names, as a layer's or a plot's ``dataRef`` and a
    plot's ``mapRef`` do, or None. Before a document's chips are resolved it
    stands there as its chip, ``[!! input_0 !!]`` or ``[!! input 0 !!]``.
    ``autkTableNamed`` is the node's twin."""
    if not isinstance(ref, str):
        return None
    chip = _WHOLE_CHIP_RE.fullmatch(ref.strip())
    if chip is None:
        return ref.strip() or None
    in_words = _INPUT_WORDS_RE.fullmatch(chip.group(1))
    return f"input_{in_words.group(1)}" if in_words else chip.group(1) or None


def autk_tile_picks(document: object) -> list[dict[str, int | None]]:
    """The maps of *document* whose tiles people select: ``index``, the map's
    place among the maps, and ``zoom``, the zoom of the tiles a selection
    holds: the basemap's ``pickZoom``, or None when no whole number is written
    there, which leaves it to the basemap's source. A basemap says so with
    ``isPick: true``, as a layer does. One layer of a map takes its picks, and
    the basemap comes last: a layer takes them that sets ``isPick``, whose
    table a plot names as its ``mapRef``, or that a link joins to a plot.
    ``autkTilePicks`` is the node's twin, held to this function by the cases in
    ``autkGrammar.cases.json``."""
    if not isinstance(document, dict):
        return []
    joined = {autk_table_named(_field_of(plot, "mapRef")) for plot in _list_of(document.get("plot"))} - {None}
    linked = {_field_of(link, "target") for link in _list_of(document.get("links"))}

    def takes_picks(layer: object) -> bool:
        return isinstance(layer, dict) and (
            layer.get("isPick") is True or autk_table_named(layer.get("dataRef")) in joined)

    picks: list[dict[str, int | None]] = []
    for index, view in enumerate(_list_of(document.get("map"))):
        basemap = view.get("basemap") if isinstance(view, dict) else None
        if not isinstance(basemap, dict) or basemap.get("isPick") is not True:
            continue
        named = _field_of(view, "id")
        if (named is not None and named in linked) or any(map(takes_picks, _list_of(view.get("layerRefs")))):
            continue
        zoom = basemap.get("pickZoom")
        whole = zoom.is_integer() if isinstance(zoom, float) else isinstance(zoom, int) and not isinstance(zoom, bool)
        picks.append({"index": index, "zoom": int(zoom) if whole else None})
    return picks


#: autk-grammar's own words for what its run refuses in a document
#: (``autk_grammar_refusal``). The node's run says them through the grammar
#: itself.
AUTK_GRAMMAR_REFUSES: dict[str, str] = dict(_AUTK_GRAMMAR["grammarRefuses"])


def _tables_read_after(source: dict) -> list:
    """The tables a source reads by name, as autk-grammar's ``dataPhases``
    reads them: a join's two and a nearby source's, a heatmap's, and a streets
    or a corners source's, an update's or a drop's."""
    kind = source.get("type")
    if kind in ("join", "nearby"):
        return [source.get("dataRef"), source.get("joinDataRef")]
    if kind == "heatmap":
        return [source.get("joinDataRef")]
    if kind in ("streets", "corners", "update", "drop"):
        return [source.get("dataRef")]
    return []


def _map_layer_id(layer: dict) -> str:
    """A layer's id as autk-grammar's map adapter names it (``layerIdOf``):
    its ``title`` unless that is empty, else its ``dataRef``, which a layer
    that writes none shows as ``undefined``."""
    title = _field_of(layer, "title")
    return title if title else _shown(_field_of(layer, "dataRef"))


def _legend_refusal(view: object, index: int) -> str | None:
    """What autk-grammar's map adapter refuses of the ``legend`` of *view*,
    map *index* of its document, before it makes the map (``checkLegend``),
    in its words, else None: ``legend`` on two layers or more, since a map
    shows one legend, then ``legend`` on the one layer of a map whose
    ``showUi`` hides the legend, ``false`` or an object whose ``legend`` is
    ``false``. Any other ``showUi`` shows the legend, an object's ``legend``
    left out among them."""
    layers = view.get("layerRefs") if isinstance(view, dict) else None
    if not isinstance(layers, list):
        return None
    legends = [_map_layer_id(layer) for layer in layers if isinstance(layer, dict) and layer.get("legend") is True]
    if len(legends) > 1:
        return _fill(AUTK_GRAMMAR_REFUSES["legendOnSeveralLayers"], map=str(index),
                     layers=" and ".join(f'"{layer}"' for layer in legends))
    if not legends:
        return None
    show_ui = view.get("showUi")
    if show_ui is False:
        return _fill(AUTK_GRAMMAR_REFUSES["legendUnderShowUiFalse"], layer=legends[0])
    if isinstance(show_ui, dict) and show_ui.get("legend") is False:
        return _fill(AUTK_GRAMMAR_REFUSES["legendUnderLegendFalse"], layer=legends[0])
    return None


def _lens_refusal(view: object, index: int) -> str | None:
    """What autk-grammar's map adapter refuses of the lens of *view*, map
    *index* of its document, in its words, else None. Of the ``lens``, two
    places to start at or none, and a ``bbox`` whose four numbers are out of
    order: the schema says the first in no words a person would use, and the
    last not at all. Of a layer that sets ``isLens``, a map without a ``lens``,
    and ``buildings`` or ``windows``, which stand up where a lens cuts what lies
    flat. Of a layer that names no ``layerType`` its table says what it is, and
    the run alone knows it."""
    if not isinstance(view, dict):
        return None
    lens = view.get("lens")
    if isinstance(lens, dict):
        if "bbox" in lens and "dataRef" in lens:
            return _fill(AUTK_GRAMMAR_REFUSES["lensPlaces"], map=str(index))
        if "bbox" not in lens and "dataRef" not in lens:
            return _fill(AUTK_GRAMMAR_REFUSES["lensNoPlace"], map=str(index))
        box = _listed(lens.get("bbox"))
        if len(box) == 4 and all(isinstance(edge, (int, float)) and not isinstance(edge, bool) for edge in box):
            west, south, east, north = box
            if not (west < east and south < north):
                return _fill(AUTK_GRAMMAR_REFUSES["lensBox"], map=str(index), bbox=json.dumps(box, separators=(",", ":")))
    for layer in _listed(view.get("layerRefs")):
        if not isinstance(layer, dict) or layer.get("isLens") is not True:
            continue
        if "lens" not in view:
            return _fill(AUTK_GRAMMAR_REFUSES["layerInNoLens"], layer=_map_layer_id(layer))
        if layer.get("layerType") in ("buildings", "windows"):
            return _fill(AUTK_GRAMMAR_REFUSES["layerAboveLens"], layer=_map_layer_id(layer), type=layer["layerType"])
    return None


def _shade_refusal(held: dict, table: str) -> str | None:
    """What autk-grammar's compute adapter refuses of the keys of the
    ``shade`` pass *held*, which writes *table*, in its words, else None, of
    what its schema does not refuse or refuses in words that do not say it: a
    ``normal`` beside a strategy that asks none; over walls and roofs
    (``surfaces``), a layer raised by a ``heightScale`` without its buildings'
    ids; the raster of ``cells`` drawn as another type or written back; and,
    counting who casts the shade (``casters``), a strategy other than
    ``inside``, a ``by``, a layer without ids, ``measures`` and ``resolution``."""
    receivers = held.get("receivers")
    strategy = receivers.get("strategy") if isinstance(receivers, dict) else None
    strategy = strategy if isinstance(strategy, dict) else {}
    kind = strategy.get("type")
    layers = [layer for layer in _listed(held.get("layers")) if isinstance(layer, dict)]

    def says(rule: str, **values: str) -> str:
        return _fill(AUTK_GRAMMAR_REFUSES[rule], table=table, **values)

    if kind != "points" and "normal" in strategy:
        return says("shadeKey", where=f'strategy "{kind}"', key="normal", takes="type and spacing")
    raised = next((layer for layer in layers if "heightScale" in layer and "objectIdProperty" not in layer), None)
    if kind == "surfaces" and raised:
        return says("shadeScaleWithoutIds", layer=str(raised.get("id")))
    if kind == "cells" and held.get("layerType", "raster") != "raster":
        return says("shadeRasterType", type=str(held["layerType"]))
    if kind == "cells" and held.get("writeBack"):
        return says("shadeRasterKept")
    counts = held.get("aggregation")
    if not isinstance(counts, dict) or counts.get("type") != "casters":
        return None
    if kind != "inside":
        return says("castersGround")
    if "by" in held:
        return says("castersBy")
    if any("objectIdProperty" not in layer for layer in layers):
        return says("castersWithoutIds")
    unread = next((key for key in held if key in ("measures", "resolution")), None)
    return says("shadeKey", where="a pass of casters", key=unread, takes=(
        "type, workspace, outputTableName, layerType, writeBack, layers, sun, receivers and aggregation")) if unread else None


def _pass_refusal(held: object) -> str | None:
    """What autk-grammar's compute adapter refuses of the compute pass *held*,
    in its words, else None, of what its schema does not refuse or refuses in
    words that do not say it: a ``type`` it does not know (``AUTK_PASSES``);
    a key of an ``impact`` pass on a ``render`` pass, which compares no two
    cities, a layer's ``afterRef``, else ``limit``; two layers of one ``id`` in
    an ``impact`` pass that counts buildings, and its background named as a
    type it counts; the keys of a ``shade`` pass that do not go together
    (``_shade_refusal``); and windows numbered in a column they carry. What
    hangs on the rows, and a column a window has of its own, the run alone
    refuses."""
    if not isinstance(held, dict):
        return None
    kind, table = held.get("type"), str(held.get("outputTableName"))
    if "type" in held and kind not in AUTK_PASSES:
        return _fill(AUTK_GRAMMAR_REFUSES["unknownPassType"], type="null" if kind is None else str(kind))
    layers = [layer for layer in _listed(held.get("layers")) if isinstance(layer, dict)]
    if kind == RENDER_PASS:
        second = next((layer for layer in layers if "afterRef" in layer), None)
        key = f'the afterRef of layer "{second.get("id")}"' if second else "limit" if "limit" in held else None
        return _fill(AUTK_GRAMMAR_REFUSES["renderCompares"], table=table, key=key) if key else None
    if kind == IMPACT_PASS:
        counts = held.get("aggregation") if isinstance(held.get("aggregation"), dict) else {}
        ids = [layer.get("id") for layer in layers]
        twice = next((name for at, name in enumerate(ids) if name in ids[:at]), None)
        if counts.get("type") == "objects" and twice is not None:
            return _fill(AUTK_GRAMMAR_REFUSES["layerIdTwice"], table=table, layer=str(twice))
        background = counts.get("backgroundLayerType") if counts.get("includeBackground") and counts.get("by") != "class" else None
        named = next((layer for layer in layers if background is not None and layer.get("type") == background), None)
        if named:
            return _fill(AUTK_GRAMMAR_REFUSES["backgroundIsClass"], table=table, background=str(background), layer=str(named.get("id")))
    if kind == SHADE_PASS:
        return _shade_refusal(held, table)
    if kind == "windows" and held.get("indexColumnName") in [str(column).split(".")[0] for column in _listed(held.get("columns"))]:
        return _fill(AUTK_GRAMMAR_REFUSES["windowNumbersTaken"], table=table, column=str(held["indexColumnName"]))
    return None


def _axis_refusal(view: object) -> str | None:
    """What autk-grammar's plot adapter refuses of the groups of columns in the
    ``axis`` of the plot *view*, in its words, else None, of what its schema
    does not say: ``axisLabels`` beside one, and a ``domain`` from high to low."""
    groups = [entry for entry in _listed(view.get("axis")) if isinstance(entry, dict)] if isinstance(view, dict) else []
    if not groups:
        return None
    plot = str(_plot_name(view))
    if "axisLabels" in view:
        return _fill(AUTK_GRAMMAR_REFUSES["labelsBesideGroup"], plot=plot)
    for group in groups:
        ends = group.get("domain")
        if isinstance(ends, list) and len(ends) == 2 and all(type(end) in (int, float) for end in ends) and ends[0] >= ends[1]:
            return _fill(AUTK_GRAMMAR_REFUSES["groupDomain"], plot=plot, group=json.dumps(group.get("startsWith")),
                         domain=json.dumps(ends, separators=(",", ":")))
    return None


def autk_origin_refusal(document: object) -> str | None:
    """What autk-grammar's map adapter refuses of the first map of *document*
    whose ``basemap`` nothing places, in its words (``AUTK_GRAMMAR_REFUSES``),
    else None. A layer says where the tiles lie, or a raster terrain, or the
    map's ``camera`` with both its ``center`` and its ``zoom``; a map whose
    ``terrain`` is tiles too is told of those first. A map that draws an
    input as map tiles needs none of the three: the input's bounds place it."""
    for index, view in enumerate(_listed(document.get("map")) if isinstance(document, dict) else []):
        if not isinstance(view, dict) or view.get("layerRefs") != [] or not view.get("basemap"):
            continue
        if autk_map_tiles_input(view) is not None:
            continue
        camera = view.get("camera")
        if isinstance(camera, dict) and camera.get("center") is not None and "zoom" in camera:
            continue
        terrain = view.get("terrain")
        if not isinstance(terrain, dict):
            return _fill(AUTK_GRAMMAR_REFUSES["basemapWithoutOrigin"], map=str(index))
        if "tileSource" in terrain:
            return _fill(AUTK_GRAMMAR_REFUSES["terrainTilesWithoutOrigin"], map=str(index))
    return None


def autk_grammar_refusal(document: object) -> str | None:
    """What autk-grammar's run refuses in a document, in the grammar's own
    words (``AUTK_GRAMMAR_REFUSES``), else None. First what its
    ``dataPhases`` refuses before anything runs, as the node's run asks it: a
    source whose ``after`` is not ``'compute'``, and a source after compute
    that reads a table a compute pass of its workspace writes without
    ``writeBack``, its ``outputTableName``, else its ``dataRef``, named with the
    first such pass. Then what its data adapter refuses as it builds a heatmap:
    a ``groupBy`` entry without ``aggregateFn``, which no aggregate combines
    (autk-grammar 5.5.1), and which 5.7.0's schema refuses too, in other
    words. The sources in the order of ``data``. Then what its compute adapter
    refuses of a pass (``_pass_refusal``), the passes in the order of
    ``compute``. Then what its map adapter refuses of a map: a camera that
    stands at a place (``standAt``) on a map with ``terrain``, its
    ``legend`` (autk-grammar 5.7.2, ``_legend_refusal``), and its lens with the
    layers in it (``_lens_refusal``), the maps in the order of ``map``: of
    these its schema only describes most. Last what its plot adapter
    refuses of a plot's groups of columns (``_axis_refusal``). What
    it refuses of a map that nothing places is ``autk_origin_refusal``."""
    if not isinstance(document, dict):
        return None
    sources = _listed(document.get("data"))
    passes = _listed(document.get("compute"))
    for at, source in enumerate(sources):
        if not isinstance(source, dict) or "after" not in source:
            continue
        kind = str(source.get("type"))
        if source["after"] != "compute":
            return _fill(AUTK_GRAMMAR_REFUSES["afterNotCompute"], at=str(at), type=kind,
                         value=json.dumps(source["after"]))
        for table in _tables_read_after(source):
            for index, held in enumerate(passes):
                if not isinstance(held, dict) or held.get("writeBack") is True:
                    continue
                if held.get("workspace") != source.get("workspace"):
                    continue
                written = held.get("outputTableName") if held.get("outputTableName") is not None else held.get("dataRef")
                if written == table:
                    return _fill(AUTK_GRAMMAR_REFUSES["afterReadsUnwritten"], at=str(at), type=kind,
                                 table=str(table), **{"pass": str(index)})
    for source in sources:
        if not isinstance(source, dict) or source.get("type") != "heatmap":
            continue
        for entry in _listed(source.get("groupBy")):
            if isinstance(entry, dict) and not entry.get("aggregateFn"):
                return _fill(AUTK_GRAMMAR_REFUSES["heatmapWithoutAggregate"],
                             table=str(source.get("outputTableName")), column=str(entry.get("column")))
    for held in passes:
        refusal = _pass_refusal(held)
        if refusal:
            return refusal
    for index, view in enumerate(_listed(document.get("map"))):
        camera = view.get("camera") if isinstance(view, dict) else None
        if isinstance(camera, dict) and camera.get("standAt") and view.get("terrain"):
            return _fill(AUTK_GRAMMAR_REFUSES["standOnTerrain"], map=str(index))
        refusal = _legend_refusal(view, index) or _lens_refusal(view, index)
        if refusal:
            return refusal
    for view in _listed(document.get("plot")):
        refusal = _axis_refusal(view)
        if refusal:
            return refusal
    return None


def load_autk_schema(path: Path = AUTK_SCHEMA_PATH) -> dict:
    """The vendored Autark schema, parsed."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _definition(schema: dict, ref: str) -> dict:
    """A definition by ``$ref`` (escaped or not) or by bare name, from a
    draft-07 ``definitions`` or a 2020-12 ``$defs``."""
    definitions = schema.get("definitions") or schema.get("$defs") or {}
    return definitions.get(unquote(ref.rsplit("/", 1)[-1]), {})


def autk_families(schema: dict) -> tuple[str, ...]:
    """The top-level keys a document can name, in schema order."""
    root = _definition(schema, schema.get("$ref", "UrbanSpec"))
    return tuple(key for key in root.get("properties", {}) if not key.startswith("$"))


def autk_step_families(schema: dict) -> tuple[str, ...]:
    """The families of *schema* that make a step: those a node loads, computes
    or draws with (``execution.autk_spec_kind.FAMILY_KIND``). A layout and
    links make none of their own, so a document must name one of these."""
    from utk_curio.backend.app.execution.autk_spec_kind import FAMILY_KIND

    return tuple(family for family in autk_families(schema) if FAMILY_KIND.get(family))


def _resolved(schema: dict, node: object) -> object:
    """*node*, or the definition its ``$ref`` names."""
    return _definition(schema, node["$ref"]) if isinstance(node, dict) and "$ref" in node else node


def _places(schema: dict, place: str) -> list:
    """The schemas of what a document holds where *place* says: ``""`` the
    document, ``"map[]"`` its map or its list of maps, and for a list in each
    of a section's objects (``"map[].layerRefs[]"``) that list in each object
    the section can be (``_objects_under``)."""
    root = _definition(schema, schema.get("$ref", "UrbanSpec"))
    if place == "":
        return [root]
    first, *rest = place.split(".")
    nodes = [root.get("properties", {}).get(first.removesuffix("[]"))]
    for step in rest:
        key = step.removesuffix("[]")
        nodes = [held for node in nodes for holder in _objects_under(schema, node, set())
                 if (held := holder.get("properties", {}).get(key)) is not None]
    return [node for node in nodes if node is not None]


def _objects_under(schema: dict, node: object, seen: set[int]) -> list[dict]:
    """Each object *node* can be, through ``$ref``, ``items``, ``anyOf``,
    ``oneOf`` and the ``then`` of an ``allOf`` member: the objects that hold
    a key written there, not the objects inside them."""
    node = _resolved(schema, node)
    if not isinstance(node, dict) or id(node) in seen:
        return []
    seen.add(id(node))
    found = [node] if "properties" in node else []
    if isinstance(node.get("items"), dict):
        found += _objects_under(schema, node["items"], seen)
    for member in [*node.get("anyOf", []), *node.get("oneOf", [])]:
        found += _objects_under(schema, member, seen)
    for clause in node.get("allOf", []):
        if isinstance(clause, dict) and "then" in clause:
            found += _objects_under(schema, clause["then"], seen)
    return found


def _names(condition: object, value: str) -> bool:
    """Whether a property's schema *condition* is the one value *value*."""
    return isinstance(condition, dict) and (condition.get("const") == value or condition.get("enum") == [value])


def _property(node: object, key: str) -> object:
    """The schema *node* gives its property *key*, if it is an object that has one."""
    return node.get("properties", {}).get(key) if isinstance(node, dict) else None


def _drop_kind(schema: dict, node: object, key: str, value: str, seen: set[int]) -> None:
    """Take out of the unions under *node* the members ``key: value`` selects:
    an ``anyOf`` or ``oneOf`` member whose *key* is that constant, an
    ``allOf`` member whose ``if`` asks for it, and the value from *key*'s
    ``enum``."""
    node = _resolved(schema, node)
    if not isinstance(node, dict) or id(node) in seen:
        return
    seen.add(id(node))
    choices = _property(node, key)
    if isinstance(choices, dict) and isinstance(choices.get("enum"), list):
        choices["enum"] = [choice for choice in choices["enum"] if choice != value]
    for union in ("anyOf", "oneOf"):
        if union in node:
            node[union] = [
                member for member in node[union]
                if not _names(_property(_resolved(schema, member), key), value)
            ]
            for member in node[union]:
                _drop_kind(schema, member, key, value, seen)
    if "allOf" in node:
        node["allOf"] = [
            clause for clause in node["allOf"]
            if not (isinstance(clause, dict) and _names(_property(clause.get("if"), key), value))
        ]
        for clause in node["allOf"]:
            if isinstance(clause, dict) and "then" in clause:
                _drop_kind(schema, clause["then"], key, value, seen)
    if isinstance(node.get("items"), dict):
        _drop_kind(schema, node["items"], key, value, seen)


#: The keys autk-grammar's schema left optional where its run refuses an
#: object without them, each by the definition that holds the object and the
#: path to it there: a heatmap's ``groupBy`` entry names its ``aggregateFn``
#: (autk-grammar 5.5.1, ``autk_grammar_refusal``), which 5.7.0's schema
#: requires itself.
AUTK_REQUIRED_KEYS: tuple[dict, ...] = (
    {"definition": "HeatmapSourceSpec", "path": ("groupBy", "items"), "key": "aggregateFn"},
)


#: What a node runs otherwise than the schema's words say, or not all of: the
#: section of ``AUTK_GRAMMAR_PAGE`` that says what a node runs of it, by the
#: definition that holds the key, and the key ("" for the definition itself).
AUTK_NODE_WORDS: dict[tuple[str, str], str] = {
    ("CameraSpec", "fitBounds"): "camera-fit-bounds", ("CameraSpec", "standAt"): "camera-stand-at",
    ("UrbanSpec", "links"): "links", ("LinkSpec", ""): "links",
    ("LinkSpec", "action"): "links-action", ("LinkSpec", "target"): "links-target",
    ("MapSpec", "regions"): "regions", ("NamedFlowSpec", "color"): "flow-color",
    ("MapSpec", "flowData"): "flow-data", ("MapUiSpec", ""): "map-ui", ("MapSpec", "lens"): "lens",
    ("MapSpec", "basemap"): "basemap", ("BasemapSpec", ""): "basemap",
    ("BasemapSpec", "source"): "basemap-source", ("BasemapPreset", ""): "basemap-preset",
    ("BasemapSource", "urlTemplate"): "basemap-url",
}


def autk_schema_curio_runs(schema: dict) -> dict:
    """A copy of *schema* without what a node does not run yet
    (``AUTK_NOT_RUN_YET``): each such key taken out of the objects that hold
    it where it is written, and out of the names such an object takes, and
    each kind a value names (a heatmap source) out of its union. And with the
    keys the grammar's run requires where its schema does not
    (``AUTK_REQUIRED_KEYS``) required, and a node's own words where the
    schema's say otherwise (``AUTK_NODE_WORDS``). The agents' text and reply
    schema are made from it, and the document check tells an agent what is
    wrong from it, so an agent does not write what a node refuses."""
    schema = json.loads(json.dumps(schema))
    for rule in AUTK_NOT_RUN_YET:
        for place in _places(schema, rule["in"]):
            if "value" in rule:
                _drop_kind(schema, place, rule["key"], rule["value"], set())
                continue
            for holder in _objects_under(schema, place, set()):
                holder.get("properties", {}).pop(rule["key"], None)
                if rule["key"] in holder.get("required", []):
                    holder["required"] = [name for name in holder["required"] if name != rule["key"]]
                names = holder.get("propertyNames", {})
                if rule["key"] in names.get("enum", []):
                    names["enum"] = [name for name in names["enum"] if name != rule["key"]]
    for rule in AUTK_REQUIRED_KEYS:
        holder = _definition(schema, rule["definition"])
        for step in rule["path"]:
            holder = _property(holder, step) if step != "items" else (holder.get("items") if isinstance(holder, dict) else None)
        if isinstance(holder, dict) and rule["key"] in holder.get("properties", {}):
            if rule["key"] not in holder.get("required", []):
                holder["required"] = [*holder.get("required", []), rule["key"]]
    for (name, key), section in AUTK_NODE_WORDS.items():
        node = _property(_definition(schema, name), key) if key else _definition(schema, name)
        if node:
            node["description"] = _autk_words(section)
    return schema


def _variants(schema: dict, union: str, key: str) -> list[tuple[list[str], dict]]:
    """A discriminated union's members: each one's ``key`` values and definition."""
    members = []
    for clause in _definition(schema, union).get("allOf", []):
        condition = clause.get("if", {}).get("properties", {}).get(key, {})
        values = [condition["const"]] if "const" in condition else list(condition.get("enum", []))
        target = clause.get("then", {}).get("$ref")
        if values and target:
            members.append((values, _definition(schema, target)))
    return members


def _either(values) -> str:
    """``a, b, c`` quoted and joined with "or"."""
    quoted = [f'"{v}"' for v in values]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " or " + quoted[-1]


def _every(values) -> str:
    """``a, b, c`` quoted and joined with "and"."""
    quoted = [f'"{v}"' for v in values]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1]


#: The compute pass a node runs: autk-grammar's GPGPU pass, a shader over a
#: table, whose ``type`` is ``gpgpu`` or left out.
GPGPU_PASS = "gpgpu"


def _compute_passes(schema: dict) -> dict[str, tuple[str, list[dict]]]:
    """Each kind of compute pass by its ``type``: its description and the
    branches it can be written as. ``ComputeSpec`` lists the passes, inline or
    by reference (a GPGPU pass and a render pass), and a pass is one branch
    per way of naming its output. A branch whose ``type`` is no constant is a
    GPGPU pass, the default; a pass with no description of its own has
    ``ComputeSpec``'s."""
    union = _definition(schema, "ComputeSpec")
    passes: dict[str, tuple[str, list[dict]]] = {}
    for member in union.get("anyOf", []):
        target = _definition(schema, member["$ref"]) if "$ref" in member else member
        description = target.get("description") or union.get("description", "")
        for listed in target.get("anyOf", [target]):
            branch = _definition(schema, listed["$ref"]) if "$ref" in listed else listed
            kind = branch.get("properties", {}).get("type", {}).get("const", GPGPU_PASS)
            passes.setdefault(kind, (description, []))[1].append(branch)
    return passes


def _gpgpu_pass(schema: dict) -> tuple[str, list[dict]]:
    """The GPGPU pass's description and branches (``_compute_passes``)."""
    return _compute_passes(schema).get(GPGPU_PASS, ("", []))


#: The ``type`` of a render pass: it draws tables from each feature of a
#: viewpoints table and writes what the frames show as a new table.
RENDER_PASS = "render"


def _render_pass(schema: dict) -> dict | None:
    """What a render pass is and requires, for the agents' text, or None when
    *schema* has none, or one that requires nothing: its description, without
    the grammar's note on which adapters read it, the fields it requires, and
    the fields each of its layers requires, the types a layer is drawn as and
    the fields its viewpoints require, each empty where the schema does not
    say, inline or by reference."""
    description, branches = _compute_passes(schema).get(RENDER_PASS, ("", []))
    required = sorted(branches[0].get("required", [])) if branches else []
    if not required:
        return None
    properties = branches[0].get("properties", {})

    def said(node: object) -> dict:
        node = _resolved(schema, node)
        return node if isinstance(node, dict) else {}

    layer = said(said(properties.get("layers")).get("items"))
    layer_type = said(_property(layer, "type"))
    return {
        "description": description.split(" Read by the ", 1)[0],
        "required": required,
        "layer_fields": sorted(layer.get("required", [])),
        "layer_types": list(layer_type.get("enum", [])),
        "viewpoint_fields": sorted(said(properties.get("viewpoints")).get("required", [])),
    }


def _render_words(render: dict) -> str:
    """The ``autark`` skill's line on a render pass (``_render_pass``): what it
    is and requires, then what each of its layers and its viewpoints require,
    when the schema says all of that."""
    words = _autk_words("render", description=render["description"], fields=_every(render["required"]))
    if render["layer_fields"] and render["layer_types"] and render["viewpoint_fields"]:
        words += " " + _autk_words(
            "render-layers", layer_fields=_every(render["layer_fields"]),
            layer_types=_either(render["layer_types"]), viewpoint_fields=_every(render["viewpoint_fields"]),
        )
    return words


#: The ``type`` of an impact pass: two cities rendered from the same looks, and
#: what changes between them.
IMPACT_PASS = "impact"

#: The ``type`` of a shade pass: where buildings cast shade, for how long, or
#: which of them cast it.
SHADE_PASS = "shade"

#: The compute passes autk-grammar runs on the CPU, by their ``type``: the
#: ``autark`` skill gives a line to each, after the render pass's.
AUTK_CPU_PASSES = ("windows", "clusters")

#: Every ``type`` a compute pass can have. autk-grammar's run refuses another.
AUTK_PASSES = (GPGPU_PASS, RENDER_PASS, IMPACT_PASS, SHADE_PASS, *AUTK_CPU_PASSES)


def _pass_words(schema: dict, kind: str) -> str:
    """The ``autark`` skill's line on the compute pass whose ``type`` is
    *kind*: what it is, in the schema's words less its note on which adapters
    read it, and the fields it requires; "" when *schema*, the schema of what a
    node runs, holds no such pass."""
    description, branches = _compute_passes(schema).get(kind, ("", []))
    if not branches:
        return ""
    required = [field for field in branches[0].get("required", []) if field != "type"]
    return _autk_words(
        "pass", kind=kind, description=description.split(" Read by the ", 1)[0], fields=_every(required),
    )


def _pass_lines(schema: dict) -> list[str]:
    """The ``autark`` skill's lines on each kind of compute pass but the
    GPGPU one: a render pass, with how its viewpoints look their own way and
    how it counts by class, an ``impact`` and a ``shade`` pass, those the
    grammar runs on the CPU, with the windows' rows and columns, and what a
    node asks of the tables a pass sees from places. A line of a pass or a key
    *schema*, the schema of what a node runs, does not hold is left out."""
    lines: list[str] = []
    passes = _compute_passes(schema)

    def takes(kind: str, path: str) -> bool:
        branches = passes.get(kind, ("", []))[1]
        return bool(branches) and bool(_said(schema, branches[0], path))

    render = _render_pass(schema)
    if render:
        lines.append("  - " + _render_words(render))
        if takes(RENDER_PASS, "viewpoints.direction"):
            lines.append("    - " + _autk_words("looks"))
    for kind in (IMPACT_PASS, SHADE_PASS):
        branches = passes.get(kind, ("", []))[1]
        if branches:
            required = [field for field in branches[0].get("required", []) if field != "type"]
            lines.append("  - " + _autk_words(kind, fields=_every(required)))
    for kind in AUTK_CPU_PASSES:
        words = _pass_words(schema, kind)
        if words:
            lines.append(f"  - {words}")
        if takes(kind, "rowHeight"):
            lines.append("    - " + _autk_words("window-keys"))
    if IMPACT_PASS in passes:
        lines.append("  - " + _autk_words("places"))
    return lines


def _compute_required(schema: dict) -> tuple[list[str], list[str]]:
    """The fields every GPGPU pass needs, and the fields it needs one of."""
    branches = [set(branch.get("required", [])) for branch in _gpgpu_pass(schema)[1]] or [set()]
    common = set.intersection(*branches)
    return sorted(common), sorted(set.union(*branches) - common)


def _plot_required(schema: dict) -> list[str]:
    """The fields every plot needs, whatever its mark."""
    sets = [set(d.get("required", [])) for _, d in _variants(schema, "PlotSpec", "mark")] or [set()]
    return sorted(set.intersection(*sets))


def map_layers(schema: dict) -> tuple[str, list[str]]:
    """The map key that lists its layers, and what each layer requires: the
    list of ``MapLayerSpec``. A map lists other things too, such as its named
    regions, and the schema can name that list first."""
    spec = _definition(schema, "MapSpec")
    for key, prop in spec.get("properties", {}).items():
        ref = prop.get("items", {}).get("$ref", "")
        if ref and unquote(ref.rsplit("/", 1)[-1]) == "MapLayerSpec":
            return key, _definition(schema, ref).get("required", [])
    return "", []


def render_autk_shape(schema: dict) -> str:
    """One line naming what an Autark document is, for a refusal's text, of
    what a node runs (``autk_schema_curio_runs``). The map example leads, so
    it survives the attempt trail's shorter cut."""
    from utk_curio.backend.app.agents.domain import agent_text

    schema = autk_schema_curio_runs(schema)
    layers, layer_required = map_layers(schema)
    common, either = _compute_required(schema)
    source_types = _definition(schema, "DataSourceSpec").get("properties", {}).get("type", {}).get("enum", [])
    first = input_table_name(0)
    example_layer = "{" + ", ".join(f'"{field}": "{first}"' for field in layer_required) + "}"
    # A render pass is a compute pass written with "type": "render", which
    # its clause names before the other fields it requires.
    render = _render_pass(schema)
    render_fields = [field for field in render["required"] if field != "type"] if render else []
    render_pass = agent_text.message(
        "document.autk-shape-render", fields=_every(render_fields),
    ) if render_fields else ""
    return agent_text.message(
        "document.autk-shape", layers=layers, example_layer=example_layer, first=first,
        families=_either(autk_step_families(schema)), plot_fields=_every(_plot_required(schema)),
        compute_fields=_every(common), compute_one_of=_either(either), render_pass=render_pass,
        source_type=source_types[0] if source_types else "",
    )


#: The page of the base entry that holds the words of the ``autark`` skill's
#: section on Autark documents, one section per line (``render_autk_region``).
AUTK_GRAMMAR_PAGE = "autark-grammar.md"


def _autk_words(name: str, **values: str) -> str:
    """The section *name* of ``AUTK_GRAMMAR_PAGE``, its places filled."""
    from utk_curio.backend.app.agents.domain import agent_text

    where = f"{agent_text.PAGE_PREFIX}{AUTK_GRAMMAR_PAGE}, section {name}"
    return agent_text.fill(agent_text.section(AUTK_GRAMMAR_PAGE, name), values, where)


def render_autk_region(schema: dict, label: str) -> str:
    """The ``autark`` skill's section on Autark documents: the words of the
    base entry's ``autark-grammar.md``, filled from the schema of what a node
    runs (``autk_schema_curio_runs``), with the lines of the schema's own
    choices between them."""
    schema = autk_schema_curio_runs(schema)
    root = _definition(schema, schema.get("$ref", "UrbanSpec"))
    props = root.get("properties", {})
    layers, layer_required = map_layers(schema)
    common, either = _compute_required(schema)
    pass_description, pass_branches = _gpgpu_pass(schema)
    compute_fields = (pass_branches or [{}])[0].get("properties", {})
    directive = _definition(schema, "FromFeatureDirective")
    iterate = directive.get("properties", {}).get("fromFeature", {}).get("properties", {}).get("iterate", {})
    layer_spec = _definition(schema, "MapLayerSpec")
    interpolators = _definition(
        schema, layer_spec.get("properties", {}).get("colorMapInterpolator", {}).get("$ref", "")
    ).get("enum", [])
    # What "title" does in a map; the grammar's note on which adapters read it is left out.
    layer_title = layer_spec.get("properties", {}).get("title", {}).get("description", "")
    layer_title = layer_title.split(" Read by the ", 1)[0]

    lines = [
        _autk_words(
            "intro", label=label, template=AUTK_TEMPLATE, schema_id=str(schema.get("$id")),
            families=_either(autk_step_families(schema)),
        ),
        _autk_words("inputs", first=input_table_name(0), second=input_table_name(1), label=label),
        "",
        "- " + _autk_words("data", description=props.get("data", {}).get("description", "")),
    ]
    for values, definition in _variants(schema, "DataSourceSpec", "type"):
        required = [f for f in definition.get("required", []) if f != "type"]
        fields = _source_words(schema, values, definition)
        lines.append(
            f"  - {_either(values)}: {definition.get('description', '')}"
            + (" " + _autk_words("requires", fields=_every(required)) if required else "")
            + (" " + fields if fields else "")
        )
    # When a source runs, in the schema's words less its note on which adapters read it.
    after = _definition(schema, "SourcePhase").get("description", "").split(" Read by the ", 1)[0]
    if after:
        lines.append("  - " + _autk_words("after", after=after))
    lines += _workspace_lines(schema)
    lines += [
        "- " + _autk_words(
            "compute", description=props.get("compute", {}).get("description", ""),
            pass_description=pass_description, fields=_every(common),
        ),
    ]
    for field in common:
        description = compute_fields.get(field, {}).get("description")
        if description:
            lines.append(f'  - "{field}": {description}')
    lines.append(("  - " + _autk_words(
        "uniform", directive=directive.get("description", ""), iterate=iterate.get("description", ""),
    )).rstrip())
    lines += _pass_lines(schema)
    # What a GPGPU pass's writeBack does, which every pass takes, in the schema's words.
    write_back = compute_fields.get("writeBack", {}).get("description", "").split(" Read by the ", 1)[0]
    if write_back:
        lines.append("  - " + _autk_words("write-back", write_back=write_back))
    lines += [
        "- " + _autk_words("views"),
        ("- " + _autk_words(
            "map", description=props.get("map", {}).get("description", ""),
            map_fields=_every(_definition(schema, "MapSpec").get("required", [])),
            layers=layers, layer_fields=_every(layer_required), interpolators=_either(interpolators),
            layer_title=layer_title,
        )).rstrip(),
    ]
    lines += _camera_lines(schema)
    lines += _map_key_lines(schema)
    lines.append("- " + _autk_words(
        "plot", description=props.get("plot", {}).get("description", ""), plot_fields=_every(_plot_required(schema)),
    ))
    # What each mark draws, in the schema's words less its note on the adapter no node uses.
    for values, definition in _variants(schema, "PlotSpec", "mark"):
        said = definition.get("description", "").split(" The deck.gl adapter ", 1)[0]
        lines.append(f"  - {_either(values)}: {said}")
    lines.append("  - " + _autk_words("plot-keys"))
    elements = _said(schema, _definition(schema, "MapLayerSpec"), "osmElements")
    if elements:
        lines.append("  - " + _autk_words("elements", elements=elements))
    lines += _view_lines(schema)
    return "\n".join(lines)


#: The fields of a data source whose schema's words the ``autark`` skill's
#: words on that source give (the section ``source-<type>`` of
#: ``AUTK_GRAMMAR_PAGE``), by the place each fills: the field's path in the
#: source, through the objects it holds.
AUTK_SOURCE_FIELDS = {
    "osm": {
        "tag_sets": "tagSets", "force_refresh": "forceRefresh",
        "coordinate_format": "autoLoadLayers.coordinateFormat",
    },
    "sql": {"query": "query", "layer_type": "layerType"},
    "update": {"strategy": "strategy", "id_column": "idColumn"},
    "streets": {"at": "at", "density": "density", "middle": "middle"},
    "nearby": {"distance": "distance", "nearest": "nearest", "around": "around"},
    "corners": {"mean": "mean"},
}


def _said(schema: dict, definition: object, path: str) -> str:
    """What the field of *definition* at *path* (dotted, through the objects
    it holds) is, in the schema's words, less its note on which adapters read
    it; "" when *definition* has no such field."""
    node: object = definition
    for key in path.split("."):
        node = _property(_resolved(schema, node), key)
    said = node.get("description", "") if isinstance(node, dict) else ""
    return said.split(" Read by the ", 1)[0]


def _source_words(schema: dict, values: list[str], definition: dict) -> str:
    """The ``autark`` skill's words on the fields of the data source
    *definition*, whose ``type`` is one of *values* (``AUTK_SOURCE_FIELDS``),
    each place the schema's words on its field; "" for a source it says
    nothing more of, or when the schema lacks one of those fields."""
    for value in values:
        fields = AUTK_SOURCE_FIELDS.get(value)
        if not fields:
            continue
        said = {place: _said(schema, definition, path) for place, path in fields.items()}
        return _autk_words(f"source-{value}", **said) if all(said.values()) else ""
    return ""


def _workspace_lines(schema: dict) -> list[str]:
    """The lines of a document's ``workspaces`` in the ``autark`` skill: what
    the schema says of it, less its note on which adapters read it, then each
    field of a workspace's entry. None when *schema*, the schema of what a node
    runs, holds no ``workspaces``."""
    root = _definition(schema, schema.get("$ref", "UrbanSpec"))
    prop = root.get("properties", {}).get("workspaces")
    if not isinstance(prop, dict):
        return []
    entry = _resolved(schema, prop.get("items"))
    said = prop.get("description", "").split(" Read by the ", 1)[0]
    return [f'- "workspaces": {said}'] + [
        f'  - "{name}": {field.get("description", "")}'
        for name, field in (entry.get("properties", {}) if isinstance(entry, dict) else {}).items()
    ]


def _view_lines(schema: dict) -> list[str]:
    """The lines of a document's ``layout`` and ``links`` in the ``autark``
    skill, which arrange and link the views a node draws: what the schema says
    of each, its first paragraph less its note on which adapters read it, then
    each of its fields. None for a key *schema*, the schema of what a node
    runs, does not hold."""
    root = _definition(schema, schema.get("$ref", "UrbanSpec"))
    lines: list[str] = []
    for key in ("layout", "links"):
        prop = root.get("properties", {}).get(key)
        if not isinstance(prop, dict):
            continue
        spec = _resolved(schema, prop.get("items") if prop.get("type") == "array" else prop)
        if not isinstance(spec, dict):
            continue
        said = spec.get("description", "").split("\n\n", 1)[0].split(" Read by the ", 1)[0]
        lines.append(f'- "{key}": {said}')
        lines += [
            f'  - "{name}": {field.get("description", "")}'
            for name, field in spec.get("properties", {}).items()
        ]
    return lines


#: The keys of a map, and of each of its layers, whose schema's words the
#: ``autark`` skill gives below the map's line, one line each.
AUTK_MAP_KEYS = ("style", "highlightColor", "invalidValueColor", "showUi", "terrain", "basemap", "lens")
AUTK_LAYER_KEYS = (
    "layerType", "widthBy", "widthScale", "legend", "skippedComps", "pickedComps", "buildingsZeroHeight", "rgbBands", "isLens",
)


def _map_key_lines(schema: dict) -> list[str]:
    """The lines of a map's keys and its layers' in the ``autark`` skill
    (``AUTK_MAP_KEYS``, ``AUTK_LAYER_KEYS``): each in the schema's words, less
    its note on which adapters read it, the layers' under a line of their own.
    A key *schema*, the schema of what a node runs, does not hold is left out."""
    map_spec = _definition(schema, "MapSpec")
    layer_spec = _definition(schema, "MapLayerSpec")
    lines = [f'  - "{key}": {said}' for key in AUTK_MAP_KEYS if (said := _said(schema, map_spec, key))]
    layer_lines = [f'    - "{key}": {said}' for key in AUTK_LAYER_KEYS if (said := _said(schema, layer_spec, key))]
    if layer_lines:
        layers, _required = map_layers(schema)
        lines += ["  - " + _autk_words("layer-keys", layers=layers), *layer_lines, *_mark_lines(schema)]
    return lines


def _mark_lines(schema: dict) -> list[str]:
    """The lines of a layer's ``mark`` in the ``autark`` skill: what the
    schema says it draws and how it is colored, then each of its keys, and
    each kind of its ``chart`` with what it requires. None when *schema*, the
    schema of what a node runs, holds no ``mark``."""
    said = _said(schema, _definition(schema, "MapLayerSpec"), "mark")
    if not said:
        return []
    drawn = " ".join(said.split("\n\n")[:2])
    lines = [f'    - "mark": {_autk_words("mark", mark=drawn)}']
    for key, field in _definition(schema, "MarkSpec").get("properties", {}).items():
        lines.append(f'      - "{key}": {field.get("description", "")}')
        for values, definition in _variants(schema, "MarkChart", "type") if key == "chart" else ():
            required = [name for name in definition.get("required", []) if name != "type"]
            lines.append(f"        - {_either(values)}: {definition.get('description', '')} "
                         + _autk_words("requires", fields=_every(required)))
    return lines


def _camera_lines(schema: dict) -> list[str]:
    """The lines of a map's ``camera`` in the ``autark`` skill, which a node
    turns the map it framed by: what the schema says of it, less its note on
    which adapters read it, then each of its fields. None when *schema*, the
    schema of what a node runs, holds no camera."""
    camera = _resolved(schema, _definition(schema, "MapSpec").get("properties", {}).get("camera"))
    if not isinstance(camera, dict):
        return []
    said = camera.get("description", "").split(" Read by the ", 1)[0]
    return [f'  - "camera": {said}'] + [
        f'    - "{name}": {field.get("description", "")}'
        for name, field in camera.get("properties", {}).items()
    ]


# --- Starter specs and image columns ----------------------------------------
#
# Two things a visualization node does with its input by itself, which the
# shared preamble describes so a model writes what the node would. A Vega-Lite
# or Autark node whose editor is empty fills it with a starter chosen by a
# ladder of rules over the input's column roles (frontend ``vegaDefaultSpec``,
# ``autkDefaultSpec``, ``starterSpec``), and a Simple View node draws the
# columns that hold images as cards (``imageColumns``). ``visDefaults.json``
# holds the tables for both sides: the frontend keeps each rule's builder, keyed
# by the rule's id, and the matching logic.

_VIS_DEFAULTS = shared_constants.read("visDefaults")

#: The ``$schema`` of a Vega-Lite spec Curio writes.
VEGA_SCHEMA_URL: str = _VIS_DEFAULTS["vegaSchemaUrl"]

#: The roles a column can have, in the order a ladder groups them.
COLUMN_ROLES: tuple[str, ...] = tuple(_VIS_DEFAULTS["columnRoles"])


@dataclass(frozen=True)
class DtypeRole:
    """The pandas dtypes that give a column one role: those named whole and
    those that start with one of the prefixes. Matched in lower case."""

    role: str
    names: tuple[str, ...] = ()
    prefixes: tuple[str, ...] = ()


#: A dtype's role is the first entry's that matches it, in this order, and a
#: dtype no entry matches gives its column no role. ``str`` is pandas 3's
#: string dtype; pandas 2 said ``object``.
DTYPE_ROLES: tuple[DtypeRole, ...] = tuple(
    DtypeRole(entry["role"], names=tuple(entry["names"]), prefixes=tuple(entry["prefixes"]))
    for entry in _VIS_DEFAULTS["dtypeRoles"]
)


@dataclass(frozen=True)
class CountRange:
    """At least ``least``, and at most ``most`` when it is set."""

    least: int
    most: int | None = None


def _count(entry: dict) -> CountRange:
    """A ``{"least", "most"}`` count of the file as a :class:`CountRange`."""
    return CountRange(entry["least"], entry.get("most"))


@dataclass(frozen=True)
class StarterRule:
    """One rule of a starter ladder. The ladder is tried in order and the first
    rule whose condition holds writes the starter."""

    #: Stable id: the frontend keys the rule's builder by it.
    id: str
    #: The mark a Vega-Lite rule's spec draws, or the family an Autark rule's
    #: document names.
    produces: str
    #: What the starter holds, in one line.
    description: str
    #: How many columns of each role the rule needs; for an Autark rule, in
    #: every layer of the input, or in the one ``row`` is of.
    columns: tuple[tuple[str, CountRange], ...] = ()
    #: For an Autark rule, how many layers with geometry the input has.
    layers: CountRange | None = None
    #: For an Autark rule that asks for a layer of one row among the input's,
    #: what that row holds: each column it names, with its value.
    row: tuple[tuple[str, str], ...] = ()


def _starter_ladder(rules: list[dict]) -> tuple[StarterRule, ...]:
    """A ladder of the file, rule by rule, in its order."""
    return tuple(
        StarterRule(
            rule["id"], rule["produces"], rule["description"],
            columns=tuple((role, _count(count)) for role, count in rule["columns"].items()),
            layers=_count(rule["layers"]) if "layers" in rule else None,
            row=tuple(rule.get("row", {}).items()),
        )
        for rule in rules
    )


#: The Vega-Lite starter ladder.
VEGA_STARTER_LADDER: tuple[StarterRule, ...] = _starter_ladder(_VIS_DEFAULTS["vegaStarterLadder"])

#: The Autark starter ladder, over the input's layers that have geometry.
AUTK_STARTER_LADDER: tuple[StarterRule, ...] = _starter_ladder(_VIS_DEFAULTS["autkStarterLadder"])

#: The column names Simple View checks for images first, in this order.
IMAGE_COLUMNS: tuple[str, ...] = tuple(_VIS_DEFAULTS["imageColumns"])
#: The extensions an image URL has in a column not named above.
IMAGE_EXTENSIONS: tuple[str, ...] = tuple(_VIS_DEFAULTS["imageExtensions"])
#: The share of a column's non-empty values that must be images for it to
#: count as an image column.
IMAGE_MATCH_THRESHOLD: float = _VIS_DEFAULTS["imageMatchThreshold"]


# --- The preamble's node vocabulary ----------------------------------------
#
# The shared preamble describes Trill and the built-in templates. Both halves
# are rendered: the Trill block is a projection of ``docs/schemas/trill.v1.json``
# and every list of templates reads ``packages/curio.builtin@1/manifest.json``
# (description, editor, ports, interaction support). Templates are named by
# their labels. A node's ``type`` is a template id, and the per-run roster of
# available templates is the authority on ids, so the preamble lists none.

#: The built-in node manifest the rendered lists read.
BUILTIN_MANIFEST = "packages/curio.builtin@1/manifest.json"
#: Its package id, which a built-in template's namespaced id starts with.
BUILTIN_PACKAGE = BUILTIN_MANIFEST.split("/")[1].split("@", 1)[0]
#: The Trill schema the preamble's Trill block projects, by its repository
#: path (``utk_curio/shipped.py`` finds it).
TRILL_SCHEMA = "docs/schemas/trill.v1.json"
#: The Trill fields the preamble shows, per definition: what an agent reads in
#: a dataflow or writes into one. The rest of the schema is bookkeeping.
TRILL_PROMPT_FIELDS: dict[str, tuple[str, ...]] = {
    "dataflowBase": ("nodes", "edges", "name", "task", "scenarios"),
    "node": ("id", "type", "content", "goal", "title", "x", "y", "in", "out", "metadata"),
    # #662: a node's widgets are what an agent declares for its code to read,
    # and a copy's lineage is how two scenarios' levers pair. A Data Pool's
    # conflict modes and a Simple View's image column are what an agent sets
    # on one.
    "nodeMetadata": ("keywords", "widgets", "copiedFrom", "dataPool", "simpleVis"),
    "edge": ("id", "source", "target", "type", "sourceHandle", "targetHandle", "metadata"),
    # Where a scenario sits on the canvas and where it came from are the
    # canvas's own bookkeeping, and its description is for people.
    "scenario": ("id", "name", "color", "nodes"),
}
#: The JSON Schema keywords a projection keeps.
_PROJECTED_KEYWORDS = ("type", "enum", "pattern", "items", "properties", "required")


def _builtin_template(manifest: dict, coord: str) -> dict:
    """A built-in template by its namespaced id, such as ``curio.builtin/autk-grammar``."""
    for template in manifest.get("templates", []):
        if f"{manifest.get('id', '').split('@')[0]}/{template.get('id')}" == coord:
            return template
    raise KeyError(coord)


def _resolve(schema: dict, node: dict, fields: tuple[str, ...] | None) -> tuple[dict, tuple[str, ...] | None]:
    """*node* with its ``$ref`` and ``allOf`` followed into one object, and the
    field list of the first definition on the way that ``TRILL_PROMPT_FIELDS``
    names."""
    while True:
        if "$ref" in node:
            rest = {k: v for k, v in node.items() if k != "$ref"}
            fields = fields or TRILL_PROMPT_FIELDS.get(node["$ref"].rsplit("/", 1)[-1])
            node = {**_definition(schema, node["$ref"]), **rest}
        elif "allOf" in node:
            merged = {k: v for k, v in node.items() if k != "allOf"}
            for part in node["allOf"]:
                part, part_fields = _resolve(schema, part, None)
                fields = fields or part_fields
                properties = {**part.get("properties", {}), **merged.get("properties", {})}
                merged = {**part, **merged, **({"properties": properties} if properties else {})}
            node = merged
        else:
            return node, fields


def _project(schema: dict, node: dict) -> dict:
    """*node* resolved, keeping only the projected keywords and, where
    ``TRILL_PROMPT_FIELDS`` names its definition, only those fields."""
    node, fields = _resolve(schema, node, None)
    out: dict = {}
    for keyword in _PROJECTED_KEYWORDS:
        if keyword not in node:
            continue
        value = node[keyword]
        if keyword == "properties":
            value = {n: _project(schema, value[n]) for n in (fields or value) if n in value}
        elif keyword == "required":
            value = [n for n in value if not fields or n in fields]
            if not value:
                continue
        elif keyword == "items":
            value = _project(schema, value)
        out[keyword] = value
    return out


def render_trill_block(schema: dict) -> str:
    """The preamble's Trill block: the schema's shape for the fields an agent uses."""
    dataflow = schema["properties"]["dataflow"]
    block = {
        "$schema": schema.get("$schema"),
        "type": "object",
        "properties": {"dataflow": _project(schema, dataflow)},
        "required": [f for f in schema.get("required", []) if f == "dataflow"],
    }
    return _compact_json(block)


def _compact_json(value, depth: int = 0) -> str:
    """JSON indented two spaces, with a list or an object of plain values on
    one line."""
    pad = "  " * depth
    if isinstance(value, dict) and any(isinstance(v, (dict, list)) for v in value.values()):
        items = [f"{pad}  {json.dumps(k)}: {_compact_json(v, depth + 1)}" for k, v in value.items()]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        items = [f"{pad}  {_compact_json(v, depth + 1)}" for v in value]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    if isinstance(value, list):
        return "[" + ", ".join(json.dumps(v) for v in value) + "]"
    return json.dumps(value)


def _is_python_code(template: dict) -> bool:
    """Whether a node made from *template* is controlled through Python code."""
    return template.get("editor") == "code" and template.get("engine") != "javascript"


def _control(template: dict) -> str:
    editor = template.get("editor")
    if editor == "grammar":
        return "controllable through grammar."
    if _is_python_code(template):
        return "controllable through python code."
    if editor == "code":
        return "controllable through JavaScript code."
    return "uncontrollable."


def _types(port_list: list) -> str:
    types = [t for port in port_list for t in port.get("types", [])]
    return ", ".join(dict.fromkeys(types))


def builtin_lists(manifest: dict) -> dict[str, str]:
    """The preamble's lists of built-in templates, one line per template in
    manifest order, keyed by the ``{{builtin.<list>}}`` field each fills. An
    input count is the connections a node accepts (``maxIncomingEdges``):
    one port's declared maximum, or one per port when there are several."""
    from utk_curio.backend.app.packages.application.templates import input_capacity

    rows: dict[str, list[str]] = {
        "nodes": [], "control": [], "inputs": [], "outputs": [],
        "input_count": [], "interaction": [],
    }
    for template in manifest.get("templates", []):
        label = template.get("label") or template.get("id")
        inputs, outputs = template.get("inputPorts", []), template.get("outputPorts", [])
        rows["nodes"].append(f"- {label}: {template.get('description', '')}")
        rows["control"].append(f"- {label}: {_control(template)}")
        rows["inputs"].append(f"- {label}: {_types(inputs) or 'no input supported'}")
        rows["outputs"].append(f"- {label}: {_types(outputs) or 'no output supported'}")
        if inputs:
            single = inputs[0].get("cardinality") if len(inputs) == 1 else None
            capacity = input_capacity(len(inputs), single)
            rows["input_count"].append(f"- {label}: {'any number' if capacity is None else capacity}")
        if template.get("bidirectional"):
            rows["interaction"].append(f"- {label}")
    return {f"builtin.{key}": "\n".join(lines) for key, lines in rows.items()}


# --- Tool bounds --------------------------------------------------------------
#
# What a read tool returns at most, which its description tells the model and
# its executor (``application/tools.py``) holds it to.

#: models.search: the most rows a call returns, and the most labels per row.
#: A Transformers checkpoint may name hundreds of classes.
MODELS_SEARCH_MAX_ROWS = 40
MODEL_LABELS_MAX = 40

#: How many notes one request carries: a package.install's ``notes``, and
#: the rows a mint keeps of any notes list
#: (``turns/delegates._notes_from_delegate_inputs``).
MAX_NOTES = 16

#: node.check's checks, each with what it takes beside ``check``, and the
#: kinds a type check names: the tool's schema (``application/tools.py``) and
#: its reader (``application/node_checks.py``) agree on them here.
NODE_CHECKS = {
    "column": ("column",), "type": ("column", "type"), "notEmpty": ("column",), "unique": ("column",),
    "range": ("column", "min", "above", "max", "below"), "among": ("column", "values"), "rows": ("min", "max"),
}
NODE_CHECK_TYPES = ("number", "text", "boolean", "date", "time", "geometry")


# --- Prompt fields ------------------------------------------------------------
#
# A page or prompt in ``agents/`` that states something the code owns holds a
# marker for it, ``{{field}}`` or ``{{field:argument}}``, which
# ``render_template`` fills from ``PROMPT_FIELDS`` when the backend renders the
# file (``agent_text``). Each field is one small function that reads its
# source when the file is rendered, so a change there reaches the agents with
# no edit to the text. ``{{include:<path>}}`` puts another page of the base
# entry there whole, and ``{{skill:<name>}}`` a skill Curio ships, its body
# without its frontmatter.

#: A marker: a field name, then the argument after a colon when it takes one.
_MARKER_RE = re.compile(r"\{\{([a-z][a-z0-9_.]*)(?::([^{}]+))?\}\}")


class PromptTemplateError(ValueError):
    """A page or prompt names a field the registry does not define, gives a
    field the wrong argument, includes a page that cannot be read or that
    includes it, or renders to text that still holds a marker."""


class _Sources:
    """The files the fields read, each loaded at most once per render, and
    the pages and skills being rendered around the marker, outermost first."""

    def __init__(self, including: tuple[str, ...] = ()) -> None:
        self.including = including

    @cached_property
    def manifest(self) -> dict:
        from utk_curio import shipped

        return json.loads(shipped.path(BUILTIN_MANIFEST).read_text(encoding="utf-8"))

    @cached_property
    def trill(self) -> dict:
        from utk_curio import shipped

        return json.loads(shipped.path(TRILL_SCHEMA).read_text(encoding="utf-8"))

    @cached_property
    def autk(self) -> dict:
        return load_autk_schema()

    @cached_property
    def lists(self) -> dict[str, str]:
        return builtin_lists(self.manifest)

    def package(self, package_id: str) -> dict:
        """The manifest of the package Curio ships as *package_id*
        (``packages/<id>@<major>``, its highest major). KeyError when Curio
        ships none."""
        read = self.__dict__.setdefault("_packages", {})
        if package_id not in read:
            from utk_curio import shipped

            folders = [
                (int(folder.name.rsplit("@", 1)[1]), folder)
                for folder in shipped.path("packages").glob(f"{package_id}@*")
                if folder.name.rsplit("@", 1)[1].isdigit() and (folder / "manifest.json").is_file()
            ]
            if not folders:
                raise KeyError(package_id)
            read[package_id] = json.loads((max(folders)[1] / "manifest.json").read_text(encoding="utf-8"))
        return read[package_id]


@dataclass(frozen=True)
class PromptField:
    """One fact a prompt states from code. ``render`` takes the sources, and
    the marker's argument as well when the field ``takes_arg``."""

    render: Callable[..., str]
    takes_arg: bool = False


def _builtin_list(key: str) -> PromptField:
    """One of ``builtin_lists``: every built-in template, one line each."""
    return PromptField(lambda src: src.lists[key])


def _agent_name(_src: _Sources, agent_id: str) -> str:
    """The display name of an agent Curio ships, by its id, from its manifest
    (``builtin.list_builtin_manifests``)."""
    from utk_curio.backend.app.agents.domain import builtin

    for manifest in builtin.list_builtin_manifests():
        if manifest.agent_id == agent_id:
            return manifest.name
    raise PromptTemplateError(f"no built-in agent has the id {agent_id!r}")


def _template_label(src: _Sources, coord: str) -> str:
    """A template's label, by ``<package id>/<template id>``: a built-in
    one's, or one's of a package Curio ships, such as the Vega-Lite package's
    charts (``packages/curio.vega-lite@1``)."""
    package_id = coord.rpartition("/")[0]
    where = BUILTIN_MANIFEST if package_id == BUILTIN_PACKAGE else f"packages/{package_id}"
    try:
        manifest = src.manifest if package_id == BUILTIN_PACKAGE else src.package(package_id)
        return _builtin_template(manifest, coord)["label"]
    except KeyError:
        raise PromptTemplateError(f"{where} has no labelled template {coord!r}") from None


def _input_handles(_src: _Sources) -> str:
    """The handles of a node's input circles, first ones then an ellipsis
    (``slot_handle_id``)."""
    from utk_curio.backend.app.execution.workflow_spec import slot_handle_id

    return ", ".join(f'"{slot_handle_id(k)}"' for k in range(3)) + ", ..."


def _input_chip(_src: _Sources, text: str) -> str:
    """The chip node code reads an input by: ``0`` is input_0, ``0.height``
    a column of it, ``0:roads`` the layer of it named roads and
    ``0:roads.height`` a column of that layer (``reference_text``)."""
    from utk_curio.backend.app.execution.code_references import (
        input_reference_inner,
        reference_text,
    )

    head, _, column = text.partition(".")
    slot, colon, layer = head.partition(":")
    if not slot.strip().isdigit() or (colon and not layer):
        raise PromptTemplateError(
            f"an input chip names a circle number, then a layer after a colon and a column after a dot "
            f"if it reads one, not {text!r}"
        )
    return reference_text(input_reference_inner(int(slot), column or None, layer or None))


def _stacked_column_chip(_src: _Sources, column: str) -> str:
    """The chip a Vega-Lite spec names a column of every input's rows stacked
    by, ``[!! inputs.<column> !!]`` (``stacked_reference_inner``)."""
    from utk_curio.backend.app.execution.code_references import reference_text, stacked_reference_inner

    return reference_text(stacked_reference_inner(column))


def _selection_chip(_src: _Sources, name: str) -> str:
    """The reference a node's code places its selection tag *name* by
    (``selection_reference_inner``)."""
    from utk_curio.backend.app.execution.code_references import reference_text, selection_reference_inner

    return reference_text(selection_reference_inner(_widget_name(name)))


def _selection_id_cap(_src: _Sources) -> str:
    """The most ids one selection tag holds (``SELECTION_ID_CAP``), as ``10,000``."""
    from utk_curio.backend.app.execution.code_references import SELECTION_ID_CAP

    return f"{SELECTION_ID_CAP:,}"


def _stacked_dataset_chip(_src: _Sources) -> str:
    """The chip a Vega-Lite spec names every input's rows stacked by,
    ``[!! inputs !!]`` (``STACKED_DATASET``, ``reference_text``)."""
    from utk_curio.backend.app.execution.code_references import STACKED_DATASET, reference_text

    return reference_text(STACKED_DATASET)


def _scenario_chip(_src: _Sources, what: str) -> str:
    """A chip a Vega-Lite or Autark spec writes its scenarios with: ``colors``,
    ``text_colors`` or ``order`` for the scale or the names of every input's
    box, ``input.1`` for the color of input_1's box (``reference_text``)."""
    from utk_curio.backend.app.execution.code_references import SCENARIO_LISTS, reference_text

    if what in SCENARIO_LISTS:
        return reference_text(f"scenario {what}")
    prefix, _, slot = what.partition(".")
    if prefix != "input" or not slot.isdigit():
        raise PromptTemplateError(f"a scenario chip is {', '.join(SCENARIO_LISTS)} or input.<k>, not {what!r}")
    return reference_text(f"scenario input_{int(slot)}")


def _widget_kinds(_src: _Sources) -> str:
    """The kinds a widget can be (``WIDGET_KINDS``), as ``a, b ... or z``."""
    from utk_curio.backend.app.execution.code_references import WIDGET_KINDS

    return _join(list(WIDGET_KINDS), "or")


def _widget_name(name: str) -> str:
    """*name*, of the ``WIDGET_NAME_RE`` shape matched whole, as the Widgets
    tab matches it."""
    from utk_curio.backend.app.execution.code_references import WIDGET_NAME_RE

    if not WIDGET_NAME_RE.fullmatch(name):
        raise PromptTemplateError(f"{name!r} is not a widget name")
    return name


def _widget_reference(_src: _Sources, name: str) -> str:
    """The reference code places a node's widget *name* by (``reference_text``)."""
    from utk_curio.backend.app.execution.code_references import reference_text

    return reference_text(_widget_name(name))


def _widget_name_pattern(_src: _Sources) -> str:
    """The pattern a widget's name matches whole (``WIDGET_NAME_RE``)."""
    from utk_curio.backend.app.execution.code_references import WIDGET_NAME_RE

    return WIDGET_NAME_RE.pattern


def _widgets_max(_src: _Sources) -> str:
    """The most widgets an agent declares on a node (``MAX_WIDGETS``)."""
    from utk_curio.backend.app.agents.domain.widget_grammar import MAX_WIDGETS

    return f"{MAX_WIDGETS:,}"


def _widget_label_chars(_src: _Sources) -> str:
    """The most characters a widget's label holds (``widget_grammar._TEXT_MAX_CHARS``)."""
    from utk_curio.backend.app.agents.domain.widget_grammar import _TEXT_MAX_CHARS

    return f"{_TEXT_MAX_CHARS:,}"


def _widget_value_chars(_src: _Sources) -> str:
    """The most characters a widget's default or value holds as JSON
    (``widget_grammar._VALUE_MAX_CHARS``), as ``2,000``."""
    from utk_curio.backend.app.agents.domain.widget_grammar import _VALUE_MAX_CHARS

    return f"{_VALUE_MAX_CHARS:,}"


def _dashboard_data_mb(_src: _Sources) -> str:
    """The most data a dashboard's page carries, in whole MB as its refusal
    counts them (``DEFAULT_PAYLOAD_LIMIT_BYTES``)."""
    from utk_curio.backend.app.projects.dashboard_payload import DEFAULT_PAYLOAD_LIMIT_BYTES

    return f"{DEFAULT_PAYLOAD_LIMIT_BYTES // (1024 * 1024):,}"


def _dashboard_kept_days(_src: _Sources) -> str:
    """How many days a kept output serves the runs that need it, a dashboard
    viewer's among them (``KEPT_DAYS``)."""
    from utk_curio.backend.app.runs.kept import KEPT_DAYS

    return f"{KEPT_DAYS:,}"


def _not_code(src: _Sources) -> str:
    """The built-in templates whose nodes hold no Python or JavaScript code
    (``_control`` calls them uncontrollable or grammar), one ``- <label>`` line
    each: there is no code for the coherence check to judge."""
    return "\n".join(
        f"- {template.get('label') or template.get('id')}"
        for template in src.manifest.get("templates", [])
        if template.get("editor") != "code"
    )


def _note_palette(_src: _Sources) -> str:
    """The colour names a node's appearance accepts (``NOTE_PALETTE``)."""
    from utk_curio.backend.app.packages.application.note_palette import NOTE_PALETTE

    return ", ".join(NOTE_PALETTE.colors)


def _web_calls_per_run(_src: _Sources) -> str:
    """How many web calls one run may make (``MAX_CALLS_PER_RUN``)."""
    from utk_curio.backend.app.common.egress_policy import MAX_CALLS_PER_RUN

    return str(MAX_CALLS_PER_RUN)


def _pictures_per_turn(_src: _Sources) -> str:
    """How many pictures of charts and maps one turn sees (``pictures.MAX_PER_TURN``)."""
    from utk_curio.backend.app.agents.domain import pictures

    return str(pictures.MAX_PER_TURN)


def _report_findings(_src: _Sources) -> str:
    """How many findings a report holds (``reports.MAX_FINDINGS``)."""
    from utk_curio.backend.app.agents.domain import reports

    return str(reports.MAX_FINDINGS)


def _report_verdict_chars(_src: _Sources) -> str:
    """How many characters a report's verdict takes."""
    from utk_curio.backend.app.agents.domain import reports

    return str(reports.VERDICT_CHARS)


def _report_title_chars(_src: _Sources) -> str:
    """How many characters a finding's title takes."""
    from utk_curio.backend.app.agents.domain import reports

    return str(reports.TITLE_CHARS)


def _report_evidence_chars(_src: _Sources) -> str:
    """How many characters a finding's evidence takes, a number with no
    separator, as the form's other bounds are written."""
    from utk_curio.backend.app.agents.domain import reports

    return str(reports.EVIDENCE_CHARS)


def _report_notes_title_chars(_src: _Sources) -> str:
    """How many characters the title of the notes on the tries takes."""
    from utk_curio.backend.app.agents.domain import reports

    return str(reports.NOTES_TITLE_CHARS)


def _report_note_chars(_src: _Sources) -> str:
    """How many characters a note on a try takes."""
    from utk_curio.backend.app.agents.domain import reports

    return str(reports.NOTE_CHARS)


def _rows_per_lane(_src: _Sources) -> str:
    """How many rows each lane of a candidates card holds."""
    from utk_curio.backend.app.agents.domain.content import _CANDIDATES_MAX_ROWS_PER_LANE

    return str(_CANDIDATES_MAX_ROWS_PER_LANE)


def _candidate_min_fit(_src: _Sources) -> str:
    """The fit a candidates row needs to be offered."""
    from utk_curio.backend.app.agents.domain.content import CANDIDATE_MIN_FIT

    return str(CANDIDATE_MIN_FIT)


def _runtime_block_keys(_src: _Sources) -> str:
    """The keys of a node row's ``runtime`` block, as ``{a, b, ...}``."""
    from utk_curio.backend.app.agents.domain.node_context import RUNTIME_BLOCK_KEYS

    return "{" + ", ".join(RUNTIME_BLOCK_KEYS) + "}"


def _input_kind_several(_src: _Sources) -> str:
    """The ``inputContract`` kind of several circles, one value each, quoted."""
    from utk_curio.backend.app.agents.domain.input_contract import KIND_SEVERAL

    return json.dumps(KIND_SEVERAL)


def _input_kind_gathered(_src: _Sources) -> str:
    """The ``inputContract`` kind of one circle holding several edges' values, quoted."""
    from utk_curio.backend.app.agents.domain.input_contract import KIND_GATHERED

    return json.dumps(KIND_GATHERED)


def _input_kind_single(_src: _Sources) -> str:
    """The ``inputContract`` kind of one circle that is one value, quoted."""
    from utk_curio.backend.app.agents.domain.input_contract import KIND_SINGLE

    return json.dumps(KIND_SINGLE)


def _vega_runtime_field(_src: _Sources, name: str) -> str:
    """A field Curio adds to the rows a Vega-Lite node reads, quoted; the
    argument must be one of ``RUNTIME_FIELDS``."""
    from utk_curio.backend.app.agents.domain.document_validation import RUNTIME_FIELDS

    if name not in RUNTIME_FIELDS:
        raise PromptTemplateError(f"{name!r} is not one of RUNTIME_FIELDS {RUNTIME_FIELDS}")
    return json.dumps(name)


def _handler_pattern(_src: _Sources) -> str:
    """The pattern a package backend handler's name must match."""
    from utk_curio.backend.app.packages.domain.backend_contract import HANDLER_NAME_RE

    return HANDLER_NAME_RE.pattern


def _timeout_classes(_src: _Sources) -> str:
    """The timeout classes a handler may declare, quoted, as ``"a"|"b"``."""
    from utk_curio.backend.app.packages.domain.backend_contract import TIMEOUT_CLASSES

    return "|".join(json.dumps(name) for name in TIMEOUT_CLASSES)


def _server_code_permission(_src: _Sources) -> str:
    """The permission a package with backend code declares."""
    from utk_curio.backend.app.packages.domain.backend_contract import PERMISSION_SERVER_CODE

    return PERMISSION_SERVER_CODE


def _server_network_permission(_src: _Sources) -> str:
    """The permission a package whose backend code reaches the network declares."""
    from utk_curio.backend.app.packages.domain.backend_contract import PERMISSION_SERVER_NETWORK

    return PERMISSION_SERVER_NETWORK


def _data_dir_env(_src: _Sources) -> str:
    """The environment variable that names a handler's persistent directory."""
    from utk_curio.backend.app.packages.domain.backend_contract import DATA_DIR_ENV

    return DATA_DIR_ENV


def _default_timeout_class(_src: _Sources) -> str:
    """The timeout class a handler that declares none gets, quoted."""
    from utk_curio.backend.app.packages.domain.backend_contract import DEFAULT_TIMEOUT_CLASS

    return json.dumps(DEFAULT_TIMEOUT_CLASS)


def _payload_mib(_src: _Sources) -> str:
    """The most a handler's request carries, in MiB (``PAYLOAD_MAX_BYTES``)."""
    from utk_curio.backend.app.packages.domain.backend_contract import PAYLOAD_MAX_BYTES

    return f"{PAYLOAD_MAX_BYTES // (1024 * 1024):,}"


def _result_mib(_src: _Sources) -> str:
    """The most a handler's reply carries, in MiB (``RESULT_MAX_BYTES``)."""
    from utk_curio.backend.app.packages.domain.backend_contract import RESULT_MAX_BYTES

    return f"{RESULT_MAX_BYTES // (1024 * 1024):,}"


def _data_dir_mib(_src: _Sources) -> str:
    """The most a handler's persistent directory holds, in MiB
    (``backend_runtime.DATA_DIR_MAX_BYTES``)."""
    from utk_curio.backend.app.packages.infrastructure.backend_runtime import DATA_DIR_MAX_BYTES

    return f"{DATA_DIR_MAX_BYTES // (1024 * 1024):,}"


def _timeout_class_choices(_src: _Sources) -> str:
    """The timeout classes a handler may declare, as ``a | b``, where a
    JSON string lists them."""
    from utk_curio.backend.app.packages.domain.backend_contract import TIMEOUT_CLASSES

    return " | ".join(TIMEOUT_CLASSES)


def _note_palette_choices(_src: _Sources) -> str:
    """The colour names a node's appearance accepts (``NOTE_PALETTE``), as
    ``a|b|c``, where a JSON string lists them."""
    from utk_curio.backend.app.packages.application.note_palette import NOTE_PALETTE

    return "|".join(NOTE_PALETTE.colors)


def _suggested_prompt_chars(_src: _Sources) -> str:
    """How many characters a suggested prompt may hold."""
    from utk_curio.backend.app.agents.domain.content import _PROMPT_MAX_CHARS

    return str(_PROMPT_MAX_CHARS)


def _suggested_prompt_alternatives(_src: _Sources) -> str:
    """How many alternatives a suggested prompts block may hold."""
    from utk_curio.backend.app.agents.domain.content import _MAX_ALTERNATIVES

    return str(_MAX_ALTERNATIVES)


def _candidate_source_types(_src: _Sources) -> str:
    """The source types a candidate row may name, as ``a|b|c``."""
    from utk_curio.backend.app.agents.domain.content import _CANDIDATE_SOURCE_TYPES

    return "|".join(_CANDIDATE_SOURCE_TYPES)


def _candidate_name_chars(_src: _Sources) -> str:
    """How many characters a candidate row's name may hold."""
    from utk_curio.backend.app.agents.domain.content import _CANDIDATE_NAME_MAX_CHARS

    return str(_CANDIDATE_NAME_MAX_CHARS)


def _candidate_text_chars(_src: _Sources) -> str:
    """How many characters each other text field of a candidate row may hold."""
    from utk_curio.backend.app.agents.domain.content import _CANDIDATE_TEXT_MAX_CHARS

    return str(_CANDIDATE_TEXT_MAX_CHARS)


def _wire_name(_src: _Sources, tool_id: str) -> str:
    """The name a run on native tools calls the tool *tool_id* by
    (``tool_names.wire_name``)."""
    from utk_curio.backend.app.agents.domain.tool_names import tool_id_of, wire_name

    if tool_id_of(wire_name(tool_id)) != tool_id:
        raise PromptTemplateError(f"{tool_id!r} is not a tool id")
    return wire_name(tool_id)


def _delegate_tool(_src: _Sources) -> str:
    """The native name of delegation (``tool_names.DELEGATE_TOOL``)."""
    from utk_curio.backend.app.agents.domain.tool_names import DELEGATE_TOOL

    return DELEGATE_TOOL


def _include(src: _Sources, page: str) -> str:
    """Another page of the base entry, by its path there, rendered, to include
    whole without its final line breaks (``agent_text.include``)."""
    from utk_curio.backend.app.agents.domain import agent_text

    return agent_text.include(page, src.including)


def _skill(src: _Sources, name: str) -> str:
    """A skill Curio ships, by its name, its body rendered without its
    frontmatter and its final line breaks (``agent_text.skill_text``)."""
    from utk_curio.backend.app.agents.domain import agent_text

    return agent_text.skill_text(name, src.including)


_NUMBER_WORDS =("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def _number(n: int) -> str:
    return _NUMBER_WORDS[n] if 0 <= n < len(_NUMBER_WORDS) else str(n)


def _join(words: list[str], last: str) -> str:
    """``a, b and c``, with *last* as the final joiner."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" {last} " + words[-1]


def _role_phrase(role: str, count: CountRange) -> str:
    """A role a starter rule needs: the role alone for at least one column."""
    if count.most is None:
        return role if count.least == 1 else f"{_number(count.least)} or more {role}"
    if count.most == count.least:
        return f"exactly {_number(count.least)} {role}"
    return f"{_number(count.least)} to {_number(count.most)} {role}"


def _layer_phrase(count: CountRange) -> str:
    """The layers an Autark starter rule needs, such as ``two or more layers``."""
    noun = "layer" if count.most == 1 else "layers"
    if count.most is None:
        return f"{_number(count.least)} or more {noun}"
    if count.most == count.least:
        return f"{_number(count.least)} {noun}"
    return f"{_number(count.least)} to {_number(count.most)} {noun}"


def _row_phrase(row: tuple[tuple[str, str], ...]) -> str:
    """The layer of one row an Autark starter rule needs among the input's, by
    what that row's columns hold."""
    pairs = [f"{json.dumps(column)}: {json.dumps(value)}" for column, value in row]
    return f"a layer of one row with {_join(pairs, 'and')}"


def render_starter_ladder(rules: tuple[StarterRule, ...]) -> str:
    """A starter ladder, one ``- <condition> -> <produces>: <description>`` line
    per rule in ladder order. The condition joins the layers, the row and the
    column roles the rule needs with ``+``."""
    lines = []
    for rule in rules:
        terms = [_layer_phrase(rule.layers)] if rule.layers else []
        terms += [_row_phrase(rule.row)] if rule.row else []
        terms += [_role_phrase(role, count) for role, count in rule.columns]
        lines.append(f"- {' + '.join(terms) or 'any input'} -> {rule.produces}: {rule.description}")
    return "\n".join(lines)


def _dtype_roles(_src: _Sources) -> str:
    """Which pandas dtypes give which column role, in ``DTYPE_ROLES`` order."""
    parts = []
    for entry in DTYPE_ROLES:
        subjects = []
        if entry.names:
            subjects.append(_join([f"`{name}`" for name in entry.names], "and"))
        if entry.prefixes:
            subjects.append("a dtype that starts with " + _join([f"`{p}`" for p in entry.prefixes], "or"))
        plural = len(entry.names) > 1 or len(subjects) > 1
        parts.append(f"{' and '.join(subjects)} {'are' if plural else 'is'} {entry.role}")
    return "; ".join(parts)


def _image_column(_src: _Sources, name: str) -> str:
    """One of ``IMAGE_COLUMNS``, quoted; the argument must be one of them."""
    if name not in IMAGE_COLUMNS:
        raise PromptTemplateError(f"{name!r} is not one of IMAGE_COLUMNS {IMAGE_COLUMNS}")
    return json.dumps(name)


def _image_extensions(_src: _Sources) -> str:
    """``IMAGE_EXTENSIONS`` as ``.png, .jpg ... or .avif``."""
    return _join([f".{extension}" for extension in IMAGE_EXTENSIONS], "or")


def _image_threshold(_src: _Sources) -> str:
    """``IMAGE_MATCH_THRESHOLD`` as a percentage."""
    return f"{IMAGE_MATCH_THRESHOLD:.0%}"


#: Every field a page or prompt may name, by the name its marker uses.
PROMPT_FIELDS: dict[str, PromptField] = {
    "trill.schema": PromptField(lambda src: render_trill_block(src.trill)),
    **{key: _builtin_list(key) for key in (
        "builtin.nodes", "builtin.control", "builtin.inputs", "builtin.outputs",
        "builtin.input_count", "builtin.interaction",
    )},
    "inputs.handles": PromptField(_input_handles),
    "inputs.chip": PromptField(_input_chip, takes_arg=True),
    "inputs.stacked": PromptField(_stacked_dataset_chip),
    "inputs.stacked_column": PromptField(_stacked_column_chip, takes_arg=True),
    "selections.reference": PromptField(_selection_chip, takes_arg=True),
    "selections.id_cap": PromptField(_selection_id_cap),
    "scenarios.chip": PromptField(_scenario_chip, takes_arg=True),
    "widgets.kinds": PromptField(_widget_kinds),
    "widgets.reference": PromptField(_widget_reference, takes_arg=True),
    "widgets.name_pattern": PromptField(_widget_name_pattern),
    "widgets.max": PromptField(_widgets_max),
    "widgets.label_chars": PromptField(_widget_label_chars),
    "widgets.value_chars": PromptField(_widget_value_chars),
    "dashboards.data_mb": PromptField(_dashboard_data_mb),
    "dashboards.kept_days": PromptField(_dashboard_kept_days),
    "builtin.not_code": PromptField(_not_code),
    "autk.grammar": PromptField(
        lambda src: render_autk_region(src.autk, _template_label(src, AUTK_TEMPLATE))
    ),
    "agent.name": PromptField(_agent_name, takes_arg=True),
    "template.label": PromptField(_template_label, takes_arg=True),
    "note.palette": PromptField(_note_palette),
    "egress.calls_per_run": PromptField(_web_calls_per_run),
    "pictures.per_turn": PromptField(_pictures_per_turn),
    "report.findings": PromptField(_report_findings),
    "report.verdict_chars": PromptField(_report_verdict_chars),
    "report.title_chars": PromptField(_report_title_chars),
    "report.evidence_chars": PromptField(_report_evidence_chars),
    "report.notes_title_chars": PromptField(_report_notes_title_chars),
    "report.note_chars": PromptField(_report_note_chars),
    "candidates.rows_per_lane": PromptField(_rows_per_lane),
    "candidates.min_fit": PromptField(_candidate_min_fit),
    "node_context.runtime_keys": PromptField(_runtime_block_keys),
    "input_contract.several": PromptField(_input_kind_several),
    "input_contract.gathered": PromptField(_input_kind_gathered),
    "input_contract.single": PromptField(_input_kind_single),
    "vega.runtime_field": PromptField(_vega_runtime_field, takes_arg=True),
    "backend.handler_pattern": PromptField(_handler_pattern),
    "backend.timeout_classes": PromptField(_timeout_classes),
    "backend.server_code_permission": PromptField(_server_code_permission),
    "backend.server_network_permission": PromptField(_server_network_permission),
    "backend.data_dir_env": PromptField(_data_dir_env),
    "backend.default_timeout_class": PromptField(_default_timeout_class),
    "backend.payload_mib": PromptField(_payload_mib),
    "backend.result_mib": PromptField(_result_mib),
    "backend.data_dir_mib": PromptField(_data_dir_mib),
    "backend.timeout_class_choices": PromptField(_timeout_class_choices),
    "note.palette_choices": PromptField(_note_palette_choices),
    "suggested_prompts.max_chars": PromptField(_suggested_prompt_chars),
    "suggested_prompts.alternatives": PromptField(_suggested_prompt_alternatives),
    "candidates.source_types": PromptField(_candidate_source_types),
    "candidates.name_chars": PromptField(_candidate_name_chars),
    "candidates.text_chars": PromptField(_candidate_text_chars),
    "models.search_max_rows": PromptField(lambda _src: str(MODELS_SEARCH_MAX_ROWS)),
    "models.max_labels": PromptField(lambda _src: str(MODEL_LABELS_MAX)),
    "notes.max": PromptField(lambda _src: str(MAX_NOTES)),
    "tools.wire_name": PromptField(_wire_name, takes_arg=True),
    "tools.delegate": PromptField(_delegate_tool),
    "include": PromptField(_include, takes_arg=True),
    "skill": PromptField(_skill, takes_arg=True),
    "vega.schema_url": PromptField(lambda _src: VEGA_SCHEMA_URL),
    "vega.starter_ladder": PromptField(lambda _src: render_starter_ladder(VEGA_STARTER_LADDER)),
    "autk.starter_ladder": PromptField(lambda _src: render_starter_ladder(AUTK_STARTER_LADDER)),
    "starter.dtype_roles": PromptField(_dtype_roles),
    "image.columns": PromptField(lambda _src: _either(IMAGE_COLUMNS)),
    "image.column": PromptField(_image_column, takes_arg=True),
    "image.extensions": PromptField(_image_extensions),
    "image.threshold": PromptField(_image_threshold),
}


def render_template(text: str, name: str = "the template", *, including: tuple[str, ...] = ()) -> str:
    """*text* with every marker filled from ``PROMPT_FIELDS``. *including*
    holds the pages of the base entry and the skills being rendered around
    it, outermost first, for ``{{include:<path>}}`` and ``{{skill:<name>}}``
    to refuse a page or a skill that includes itself.

    Raises ``PromptTemplateError`` on a field the registry does not define, on
    a marker whose argument does not fit its field, and on any ``{{`` left in
    the result."""
    sources = _Sources(including)

    def fill(match: re.Match) -> str:
        key, argument = match.group(1), match.group(2)
        field = PROMPT_FIELDS.get(key)
        if field is None:
            raise PromptTemplateError(f"{name} names {match.group(0)}, which no prompt field defines")
        if field.takes_arg != (argument is not None):
            needs = "an argument after a colon" if field.takes_arg else "no argument"
            raise PromptTemplateError(f"{name} names {match.group(0)}, but {key} takes {needs}")
        return field.render(sources, argument) if field.takes_arg else field.render(sources)

    text = _MARKER_RE.sub(fill, text)
    if "{{" in text:
        at = text.index("{{")
        raise PromptTemplateError(f"{name} still holds {text[at:at + 40]!r} once rendered")
    return text


# --- System turn composition -------------------------------------------------
#
# Every system turn, for an attached run or a delegated run, is composed here
# from fixed slots in a fixed order. A slot holds one
# kind of text with one owner:
#
#   preamble       the built-ins' shared preamble, or a definition's own; optional
#   skill-catalog  the skills a chat run may load, by name and description; optional
#   skills         the skills a run is handed or loaded earlier, each whole; optional
#   instruction    exactly one: the agent's, the invoked mode's, or an edited intent
#   configuration  the catalog settings the run reads, framed as data
#   tool-protocol  how to request a tool, and which tools are granted
#   runtime        blocks composed per run: template rosters, the delegation paragraph
#
# The slots run from what the most runs share to what varies most, so a
# provider's cache holds the longest prefix: the preamble and the catalog an
# agent's runs share, then the skills of what one run works on. Skills are
# the repository's text, as the preamble is. A run selects its instruction; it
# never appends to one. Everything a user wrote (an edited intent, a setting)
# comes before every runtime-owned slot, so none of it can strip or pose as one.


@dataclass(frozen=True)
class SystemSlot:
    kind: str
    text: str


def compose_system(
    *,
    instruction: str,
    preamble: str | None = None,
    skill_catalog: str | None = None,
    skills: str | None = None,
    configuration: str | None = None,
    tool_protocol: str | None = None,
    runtime: tuple[str | None, ...] | list[str | None] = (),
) -> tuple[SystemSlot, ...]:
    """The system turn's slots in order, each runtime block its own slot.
    Empty pieces are left out."""
    pieces = [
        ("preamble", preamble),
        ("skill-catalog", skill_catalog),
        ("skills", skills),
        ("instruction", instruction),
        ("configuration", configuration),
        ("tool-protocol", tool_protocol),
        *(("runtime", block) for block in runtime),
    ]
    return tuple(SystemSlot(kind, text) for kind, text in pieces if text)


def join_system(slots: tuple[SystemSlot, ...]) -> str:
    """The slots as one system message."""
    return "\n\n".join(slot.text for slot in slots)


def system_message(slots: tuple[SystemSlot, ...]) -> dict:
    """The system turn as a message: its joined text as ``content``, and the
    slots themselves, which a provider that takes several system blocks
    receives one by one (``providers``)."""
    return {
        "role": "system",
        "content": join_system(slots),
        "slots": [{"kind": slot.kind, "text": slot.text} for slot in slots],
    }


# --- Catalog settings --------------------------------------------------------
#
# A catalog setting is a value the user owns: a domain decision that changes
# with their work, such as the types a keyword can take. Each key is defined
# here once, with the JSON Schema its value must satisfy and how a run
# receives it; the value Curio ships is a page of the base entry. A definition
# declares the keys a run reads, per capability
# (``capabilities[].requiredConfig``) or for every run
# (``inputs.requiredConfig``); those keys fill the run's configuration slot.
# Values are stored per account and edited in the Agent Catalog.


@dataclass(frozen=True)
class CatalogSetting:
    key: str
    label: str
    description: str
    #: JSON Schema of the value.
    schema: dict
    #: The page of the base entry that holds the value Curio ships, as its one
    #: block fenced as json.
    default_page: str
    #: The value as lines of the configuration slot.
    render: Callable[[object], str]
    #: The entry field that must be unique, for a list of objects.
    unique_by: str | None = None

    @property
    def default(self) -> object:
        """The value Curio ships: its page's json block, read as an agent
        reads the page (``agent_text``), a fresh value on every read."""
        from utk_curio.backend.app.agents.domain import agent_text

        page = self.default_page
        return agent_text.json_block(agent_text.page_text(page), agent_text.PAGE_PREFIX + page)


def _one_line(max_length: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": max_length, "pattern": "^[^\\r\\n]*$"}


def _render_keyword_types(value) -> str:
    lines = []
    for entry in value:
        line = f"- {entry['name']}: {entry['description']}"
        examples = entry.get("examples") or []
        if examples:
            line += " Examples: " + ", ".join(json.dumps(e, ensure_ascii=False) for e in examples) + "."
        lines.append(line)
    return "\n".join(lines)


#: The page of the base entry that holds the keyword types Curio ships.
KEYWORD_TYPES_PAGE = "keyword-types.md"

KEYWORD_TYPES = CatalogSetting(
    key="keywordTypes",
    label="Keyword types",
    description=(
        "The types a keyword in a dataflow's description can take. Keywords are "
        "extracted with these types and bound to the nodes and edges they describe."
    ),
    schema={
        "type": "array",
        "minItems": 1,
        "maxItems": 30,
        "items": {
            "type": "object",
            "required": ["name", "description"],
            "additionalProperties": False,
            "properties": {
                "name": _one_line(40),
                "description": _one_line(400),
                "examples": {"type": "array", "maxItems": 12, "items": _one_line(80)},
            },
        },
    },
    default_page=KEYWORD_TYPES_PAGE,
    render=_render_keyword_types,
    unique_by="name",
)

#: Every catalog setting, by key, in the order the configuration slot lists them.
CATALOG_SETTINGS: dict[str, CatalogSetting] = {s.key: s for s in (KEYWORD_TYPES,)}

def configuration_frame() -> str:
    """The configuration slot's first line, which frames the values as data:
    the section ``configuration`` of the base entry's ``frames.md``."""
    from utk_curio.backend.app.agents.domain import agent_text, builtin

    return agent_text.section(builtin.FRAMES_FILE, "configuration")


def render_configuration(values: dict) -> str | None:
    """The configuration slot for *values* (key to value), in registry order;
    ``None`` when no registered key is among them."""
    sections = [
        f"{setting.label}:\n{setting.render(values[key])}"
        for key, setting in CATALOG_SETTINGS.items()
        if key in values
    ]
    if not sections:
        return None
    return "\n\n".join([configuration_frame(), *sections])
