"""Validating the content the sandbox cannot run.

Memo dev/129, from the owner's instruction: *"it should never put failing code
inside a node."*

``DEC-075`` (dev/118) made Solve honest about node kinds the sandbox cannot
execute — a Vega-Lite chart, an AUTK map grammar — by writing their content and
saying plainly that it was not executed. Honest, and too permissive: those
kinds carry a **document**, and "cannot be run" is not "cannot be checked". The
field proof is dataflow ``00708324``, where the Vega spec Solve wrote and
called *solved* is invalid — ``altair`` (already a dependency, its Vega-Lite
schema bundled) reports ``additional property 'else' is not allowed`` inside
``encoding.color.condition`` — and the node renders red while the chat says
solved.

So a document is validated before it is written, and the answer is one of three
things, never a guess:

- ``valid``    — write it, and say it was validated as a document, not executed;
- ``invalid``  — a failed ROUND: the validator's message is the correction, and
                 the loop's existing budget and trail carry it;
- ``unchecked``— nothing here can check this kind: write NOTHING and say so.

Kind routing is by the template's own ``grammarId`` (``DEC-076``'s rule: the
roster, not a name list), with the template id suffix as the offline fallback.
Pure: no I/O, no network, no spec.

dev/134 corrects two things this module could not do, both proven by the owner's
``e72c7080``:

- a reply that is not a document AT ALL — prose, a decline, the
  ``not controllable`` marker — is a **refusal** for a kind that has a validator
  (the field log wrote the sentence "not controllable" into an ``autk-grammar``
  node as its grammar), so the loop asks again with the shape named and writes
  nothing until it gets one. ``unchecked`` keeps its narrow meaning: *nothing
  here can check this kind*;
- a Vega document's **field references** are checked against the columns its
  input actually has (dev/129 **F3**): the same spec encoded
  ``y.field: "neighborhood"`` over a frame whose name column is ``community``,
  which the schema cannot know and a reader of the columns can. A view that
  names the dataset ``inputs`` reads its inputs stacked, with the columns the
  stack adds beside theirs (``INPUTS_FIELDS``) and without a GeoDataFrame's
  geometry, so a view of it that draws one is refused. A field names a column
  when its text, or its text unescaped (:func:`unescaped_field`), is the
  column's name: ``rain\\.mm`` and ``rain.mm`` both name the column
  ``rain.mm``, since Vega-Lite escapes a field itself in some places (an
  aggregate, a bin transform, a condition's test). A path through a column,
  ``zone.id`` beside a column ``zone``, names none.

#662: a chart or a map writes its scenarios through chips, which are not JSON
until they are resolved: ``"scale": [!! scenario colors !!]``. The loop
resolves them over the dataflow before it checks (``_resolved_document`` in
``solve/verified_loop.py``). One no dataflow resolved, for a node the saved spec
does not hold, is read as a value of its shape (``with_stand_in_chips``), and
the dataset ``[!! inputs !!]`` and a field of it as their names, so a view
that reads that dataset is checked with the columns the stack adds, and the
rest of the document is still checked;
a chip that cannot stand where it is written (a scale inside quotes, a chip no
scenario chip is called) is refused in its own words.
"""

from __future__ import annotations

import json
import logging
import re

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.execution import autk_spec_kind

log = logging.getLogger(__name__)

STATUS_VALID = "valid"
STATUS_INVALID = "invalid"
STATUS_UNCHECKED = "unchecked"

#: The marker a passive node's content carries — nothing was authored, so there
#: is nothing to validate and nothing to write.
NOT_CONTROLLABLE = "not controllable"

_DETAIL_CHARS = 600
#: Placeholder data for validation only: Curio supplies a Vega node's data at
#: render time from its input, so a spec without ``data`` is CORRECT here and
#: the schema's "data is required" must not be reported as the author's error.
_DATA_STUB = {"values": [{}]}


def _detail(text: object) -> str:
    """The start of what a validator said, kept by the one rule for a kept
    text (``kept_text.kept``)."""
    return kept_text.kept(str(text or "").strip(), None, _DETAIL_CHARS)


def _parse_json(content: str) -> tuple[object | None, str | None]:
    try:
        return json.loads(content), None
    except ValueError as exc:
        return None, agent_text.message("document.not-json", exc=exc)


def validate_vega_lite(
    content: str, *, columns: list | None = None, geometry_columns: list | None = None,
    inputs: list | None = None,
) -> dict:
    """A Vega-Lite document, against the schema ``altair`` bundles offline —
    and (dev/134) against the columns its input actually has, of which
    *geometry_columns* are not in the dataset ``inputs``. The names of the
    node's *inputs* change nothing here."""
    payload, error = _parse_json(content)
    if error:
        return {"status": STATUS_INVALID, "detail": _detail(error)}
    if not isinstance(payload, dict):
        return {"status": STATUS_INVALID,
                "detail": agent_text.message("document.vega-not-object")}
    try:
        import altair as alt
    except Exception as exc:  # noqa: BLE001
        return {"status": STATUS_UNCHECKED,
                "why": _detail(f"altair is unavailable, so the Vega-Lite schema "
                               f"could not be read: {exc}")}
    spec = dict(payload)
    if "data" not in spec:
        # Never overwrite an author's own data block; only stand in for the one
        # the runtime injects.
        spec["data"] = _DATA_STUB
    try:
        alt.Chart.from_dict(spec, validate=True)
    except Exception as exc:  # noqa: BLE001  (altair raises SchemaValidationError)
        return {"status": STATUS_INVALID, "detail": _vega_message(exc)}
    fields = check_vega_fields(payload, columns, geometry_columns)
    if fields is not None:
        return fields
    return {"status": STATUS_VALID}


#: dev/134: names Curio's own runtime adds to the rows it hands Vega, so an
#: encoding may use them even though no upstream column is called that.
#: ``__row_index__`` is on every row, stamped by ``prepareVegaInput``
#: (``utils/vegaInput.ts``). ``interacted`` is there only behind a Data Pool
#: (``useTableData``) or after a direct selection (``useVega``'s ``setInteracted``).
RUNTIME_FIELDS = ("interacted", "__row_index__")

#: The dataset a Vega-Lite spec names to read every input's rows stacked
#: (``INPUTS_DATASET`` in ``utils/vegaDatasets.ts``, ``STACKED_DATASET`` in
#: ``execution/code_references.py``), by its chip ``[!! inputs !!]``.
INPUTS_DATASET = "inputs"
#: The columns each of its rows carries beside its input's own: its circle and
#: its scenario box's id and name. ``stack_inputs`` in
#: ``utk_curio/sandbox/util/scenario_stack.py`` writes them, under these names.
#: It also writes ``value`` for an input that is a value, but it refuses a
#: value beside a table, and the check knows only tables' columns: there,
#: ``value`` is a column only when a table has one.
INPUTS_FIELDS = ("__input__", "scenario", "scenario_name")

#: Transforms whose output column names cannot be known from the document
#: alone. A spec that uses one is schema-checked and its FIELDS are left alone —
#: refusing a field this module cannot enumerate would be a guess.
_OPAQUE_TRANSFORMS = ("pivot", "fold", "flatten", "sample", "lookup", "density", "loess")

#: Keys under which a Vega-Lite spec nests another spec.
_SPEC_CONTAINERS = ("layer", "hconcat", "vconcat", "concat", "spec", "facet", "repeat")


def unescaped_field(field: str) -> str:
    """The text *field* spells, each backslash keeping the character after it
    as it is, as Vega reads a field: ``rain\\.mm`` is ``rain.mm``. Kept in sync
    with ``unescapedVegaField`` in ``utils/vegaFieldNames.ts``."""
    out: list[str] = []
    i = 0
    while i < len(field):
        if field[i] == "\\":
            i += 1
            if i < len(field):
                out.append(field[i])
        else:
            out.append(field[i])
        i += 1
    return "".join(out)


def _named_column(field: str, names) -> str | None:
    """The one of *names* that *field* names: its text, or its text unescaped;
    None when it names neither."""
    if field in names:
        return field
    plain = unescaped_field(field)
    return plain if plain in names else None


def _transform_outputs(spec: dict) -> tuple[set, bool]:
    """``(names a transform creates, whether any transform is opaque)``."""
    produced: set = set()
    opaque = False
    for entry in spec.get("transform") or []:
        if not isinstance(entry, dict):
            continue
        if any(key in entry for key in _OPAQUE_TRANSFORMS):
            opaque = True
        for key in ("as",):
            value = entry.get(key)
            if isinstance(value, str):
                produced.add(value)
            elif isinstance(value, list):
                produced.update(v for v in value if isinstance(v, str))
        for key in ("aggregate", "joinaggregate", "window"):
            for item in entry.get(key) or []:
                if isinstance(item, dict) and isinstance(item.get("as"), str):
                    produced.add(item["as"])
        if isinstance(entry.get("calculate"), str) and isinstance(entry.get("as"), str):
            produced.add(entry["as"])
        # A lookup brings the fields it names from another dataset under their
        # own names, unless an ``as`` renames them (counted above).
        source = entry.get("from")
        if "lookup" in entry and "as" not in entry and isinstance(source, dict):
            produced.update(unescaped_field(name) for name in source.get("fields") or [] if isinstance(name, str))
    for key in _SPEC_CONTAINERS:
        child = spec.get(key)
        for sub in (child if isinstance(child, list) else [child]):
            if isinstance(sub, dict):
                names, sub_opaque = _transform_outputs(sub)
                produced |= names
                opaque = opaque or sub_opaque
    return produced, opaque


def _field_refs(spec: dict, path: str = "") -> list[tuple[str, str, bool]]:
    """Every ``(json path, field name, whether its view reads inputs)`` an
    encoding or a transform reads, a fold's listed columns among them. A view
    reads the dataset its own ``data`` names, else the one of the view it sits
    in.

    Only string fields: ``{"repeat": "column"}`` and a bare ``count`` aggregate
    name no column, and inventing one would produce a false refusal. Nor does
    an encoding whose aggregate is ``count`` read its field: Vega-Lite's count
    draws ``__count`` whatever the field names.
    """
    refs: list[tuple[str, str, bool]] = []

    def _walk(node: object, where: str, on_inputs: bool) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("data"), dict):
                on_inputs = _names_inputs(node["data"])
            for key, value in node.items():
                if key == "field" and isinstance(value, str):
                    if node.get("aggregate") != "count":
                        refs.append((f"{where}.field", value, on_inputs))
                elif key in ("groupby", "fold") and isinstance(value, list):
                    for i, name in enumerate(value):
                        if isinstance(name, str):
                            refs.append((f"{where}.{key}[{i}]", name, on_inputs))
                else:
                    _walk(value, f"{where}.{key}" if where else key, on_inputs)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                _walk(item, f"{where}[{index}]", on_inputs)

    _walk(spec, path, False)
    return refs


def _names_inputs(data: object) -> bool:
    return (
        isinstance(data, dict) and data.get("name") == INPUTS_DATASET
        and "url" not in data and "values" not in data
    )


def check_vega_fields(
    payload: dict, columns: list | None, geometry_columns: list | None = None,
) -> dict | None:
    """dev/134 (closes dev/129 **F3**): does this document read columns that
    exist?

    The field proof is the owner's `e72c7080`: a schema-valid bar chart encoding
    ``y.field: "neighborhood"`` against a frame whose name column is
    ``community`` — a chart that renders axes and no bars. The columns come from
    the SAME bounded artifact preview the generation request was handed
    (``DEC-063``: never refuse a model for ignoring something it was not told),
    so when they are unknown this check does not run at all.

    A view that reads ``inputs`` may read the columns the stack adds
    (``INPUTS_FIELDS``), and none of *geometry_columns*: the stack leaves a
    GeoDataFrame's geometry out of its rows, as the preamble says. A view of
    one input's own dataset has only the inputs' columns.

    A field names a column when its text, or its text unescaped, is the
    column's name (:func:`_named_column`): ``rain\\.mm`` and ``rain.mm`` both
    name the column ``rain.mm``, and ``zone.id`` beside a column ``zone``
    names none.
    """
    if not columns:
        return None
    known = {str(c) for c in columns} | set(RUNTIME_FIELDS)
    produced, opaque = _transform_outputs(payload)
    refs = _field_refs(payload)
    # The geometry the stack leaves out is missing whatever else a view's
    # transforms do, unless one of them makes that column (a lookup's fields),
    # so this runs before an opaque transform leaves the other fields alone.
    left_out = {str(c) for c in geometry_columns or ()} - produced
    for where, field, on_inputs in refs:
        column = _named_column(field, left_out)
        if on_inputs and column is not None:
            return {
                "status": STATUS_INVALID,
                "detail": _detail(
                    agent_text.message(
                        "document.vega-inputs-geometry", where=where, column=repr(column),
                        inputs_dataset=repr(INPUTS_DATASET),
                    )
                ),
            }
    if opaque:
        return None  # a transform creates names this module cannot enumerate
    known |= produced
    for where, field, on_inputs in refs:
        added = RUNTIME_FIELDS + (INPUTS_FIELDS if on_inputs else ())
        if _named_column(field, known | set(added)) is not None:
            continue
        available = ", ".join(sorted(str(c) for c in columns)[:20])
        return {
            "status": STATUS_INVALID,
            "detail": _detail(
                agent_text.message(
                    "document.vega-unknown-field", where=where, field=repr(unescaped_field(field)), available=available,
                    added=', '.join(added),
                )
            ),
        }
    return None


def _vega_message(exc: Exception) -> str:
    """The offending property and where it sits, from a schema error.

    ``altair``'s message is a full schema dump; the first line carries the
    complaint and the ``$.…`` path line carries the location. Both are worth
    keeping, nothing after them is.
    """
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    if not lines:
        return _detail(agent_text.message("document.vega-schema-mismatch", error=type(exc).__name__))
    head = lines[0]
    # A JSON path (``$.encoding.color.condition``) is the useful location when
    # altair emits one; the bare "On instance:" label and the schema dump that
    # follows are not, so they are dropped rather than truncated into noise.
    path = next((line for line in lines if line.startswith("$.")), "")
    rule = next(
        (line for line in lines if line.startswith("Failed validating")), ""
    )
    parts = [head]
    if path:
        parts.append(f"at {path}")
    elif rule:
        parts.append(rule.rstrip(":"))
    return _detail(", ".join(parts))


#: At most this many schema errors are reported, in the order the schema meets
#: them, so the refusal stays inside ``_DETAIL_CHARS``.
_MAX_SCHEMA_ERRORS = 5


#: A table a document names by its place among the node's inputs, ``input_1``,
#: or in one of them, ``input_1_2``, rather than by a name of its own.
_BY_NUMBER_RE = re.compile(r"input_\d+(?:_\d+)?")
#: How many characters a refusal gives the tables that are there, and those the
#: document asks for: with its own words, which say what to do between the two,
#: they stay inside ``_DETAIL_CHARS``.
_THERE_CHARS, _ASKED_CHARS = 240, 160


def _draws_no_table_there(payload: dict, arriving: autk_spec_kind.Arriving | None) -> str | None:
    """What a document is told when its maps and plots draw none of the tables
    that are there to draw, which its node's page says once it is drawn (the
    first rule of ``utils/renderOutcome.ts``): none of those its input gives,
    *arriving*, by any name they have there, and none of its own. None where
    what arrives is not known or nothing is there at all, for a document that
    draws an input by its number where the numbers are not known, and for one
    with a map that draws an input as map tiles. A table of another workspace
    is another table."""
    from utk_curio.backend.app.agents.domain import contracts

    drawn = autk_spec_kind.tables_drawn(payload)
    if arriving is None or not drawn or contracts.autk_map_tiles(payload):
        return None
    made = autk_spec_kind.tables_made(payload, arriving.names)
    there = arriving.names | made
    if not there or any(
        table in there or (not arriving.numbered and _BY_NUMBER_RE.fullmatch(table[1])) for table in drawn
    ):
        return None
    return agent_text.message(
        "document.autk-tables-not-there", asked=tables_by_place(drawn, _ASKED_CHARS),
        there=tables_by_place([*arriving.tables, *autk_spec_kind.in_order(made - set(arriving.tables))], _THERE_CHARS),
    )


def tables_by_place(tables, room: int) -> str:
    """*tables* by the workspace they are in, each workspace with as many of
    its names, one at least, as its share of *room* characters holds, and how
    many more it has."""
    places: dict = {}
    for workspace, name in tables:
        place = f"in the workspace {workspace!r}: " if workspace else "in the default workspace: "
        places.setdefault(place, []).append(name)
    share = (room - sum(map(len, places))) // len(places)
    said = []
    for place, names in places.items():
        shown = names[:1]
        while len(shown) < len(names) and len(", ".join(names[:len(shown) + 1])) <= share:
            shown = names[:len(shown) + 1]
        left = len(names) - len(shown)
        said.append(place + ", ".join(shown) + (f" and {left} more" if left else ""))
    return "; ".join(said)


def _layers_arriving(arriving: autk_spec_kind.Arriving | None):
    """What ``contracts.with_layers_found`` finds a map's layers among: the
    tables *arriving*, whichever input brings them, or nothing where they are
    not known. A table that came called by the number of another circle is there
    by both, ``input_1_input_0`` (``input_names.name_on_circle``), and asked of
    its input by the name it came with, ``input_0``."""
    def layers_of(position: int, workspace: str | None) -> list | None:
        if arriving is None or not arriving.tables:
            return None
        both = re.compile(rf"input_{position}_(input_\d+)")
        came = {name: found[1] for place, name in autk_spec_kind.in_order(arriving.names)
                if place == workspace and (found := both.fullmatch(name))}
        there = [name for place, name in arriving.tables if place == workspace and name not in came]
        return [{"name": name, "rows": True} for name in there] + [
            {"name": name, "rows": True, "table": table} for table, name in came.items()]
    return layers_of


def _missing_layer(input: int, layer: str, layers: list) -> str:
    """What a document is told whose map asks an input for a layer that it
    does not have: what its node says of it."""
    from utk_curio.backend.app.execution.code_references import (
        input_reference_inner, missing_layer_message, reference_text,
    )

    return missing_layer_message(reference_text(input_reference_inner(input, layer=layer)), input, layer, layers)


def validate_autk_grammar(
    content: str, *, columns: list | None = None, geometry_columns: list | None = None,
    inputs: list | None = None, arriving: autk_spec_kind.Arriving | None = None,
) -> dict:
    """An Autark document, against the grammar's own JSON Schema. A map reads
    each table with its geometry, so *geometry_columns* change nothing here.

    The schema is the vendored copy of what autk-grammar publishes
    (``contracts.AUTK_SCHEMA_PATH``), and the document is read as its node runs
    it, with no column of ids a widget left empty
    (``contracts.without_empty_ids``) and each layer that its maps ask an
    input for under its name, or left out (``contracts.with_layers_found``),
    where the tables that come, *arriving*, are known. Five rules sit on top,
    because no schema form says them. A document whose views autk-grammar refuses (an id two
    views share, two plots known by one name, a link that names no view or
    layer) is refused first, in the grammar's words, which the node's own
    error says too (``contracts.autk_view_problem``). A document that writes a
    key autk-grammar 5 renamed, or a key a node does not run yet, is refused
    next, with the node's words too (``contracts.autk_key_problem``). A map
    that draws as map tiles an input its node does not have is refused next,
    in the node's words, where the names of the node's *inputs* are known
    (``contracts.autk_map_tiles_problem``). A document the grammar's run
    refuses (a source after compute that reads what a pass did not keep in
    autk-db, an ``after`` other than ``'compute'``, a heatmap entry with no
    aggregate, a map's ``legend`` on two layers or on a layer of a map whose
    ``showUi`` hides the legend) is refused next, in the words the node's run
    says (``contracts.autk_grammar_refusal``), before the schema: the grammar
    runs no schema check, its 5.7.0 schema refuses the ``after`` and the
    heatmap entry in other words, and its schema only describes the legend's
    rules. A document the schema refuses is told what is wrong by the schema
    of what a node runs (``contracts.autk_schema_curio_runs``), which offers
    no key a node refuses. And one it takes must load, compute or draw
    something, and each map must list a layer or have a basemap
    (``_draws_nothing``), which something must place, else it is refused in
    the words the node's run says (``contracts.autk_origin_refusal``). Last, a
    document whose maps and plots draw none of the tables that are there is
    refused, where the tables its input gives, *arriving*, are known
    (``_draws_no_table_there``).
    """
    from utk_curio.backend.app.agents.domain import contracts

    payload, error = _parse_json(content)
    if error:
        return {"status": STATUS_INVALID, "detail": _detail(error)}
    if not isinstance(payload, dict):
        return {"status": STATUS_INVALID,
                "detail": agent_text.message("document.autk-not-object")}
    payload = contracts.without_empty_ids(payload)
    asked = contracts.with_layers_found(payload, _layers_arriving(arriving))
    if asked["missing"]:
        return {"status": STATUS_INVALID, "detail": _detail(_missing_layer(**asked["missing"]))}
    payload = asked["document"]
    view_problem = contracts.autk_view_problem(payload)
    if view_problem:
        return {"status": STATUS_INVALID, "detail": _detail(view_problem)}
    key_problem = contracts.autk_key_problem(payload)
    if key_problem:
        return {"status": STATUS_INVALID, "detail": _detail(key_problem)}
    tiles_problem = contracts.autk_map_tiles_problem(payload, inputs)
    if tiles_problem:
        return {"status": STATUS_INVALID, "detail": _detail(tiles_problem)}
    grammar_refusal = contracts.autk_grammar_refusal(payload)
    if grammar_refusal:
        return {"status": STATUS_INVALID, "detail": _detail(grammar_refusal)}
    try:
        import jsonschema
    except Exception as exc:  # noqa: BLE001
        return {"status": STATUS_UNCHECKED,
                "why": _detail(f"jsonschema is unavailable, so the Autark schema could not be applied: {exc}")}
    try:
        schema = contracts.load_autk_schema()
        validator_class = jsonschema.validators.validator_for(schema, default=jsonschema.Draft7Validator)
        validator_class.check_schema(schema)
    except Exception as exc:  # noqa: BLE001
        return {"status": STATUS_UNCHECKED,
                "why": _detail(f"the Autark schema could not be read: {exc}")}

    def said(applied: dict) -> list[str]:
        errors = _told(list(validator_class(applied).iter_errors(payload)))
        return list(dict.fromkeys(message for err in errors for message in _messages(err, jsonschema)))

    messages = said(schema)
    if messages:
        # Told by the schema the agents read. A refused key written null breaks
        # only the grammar's own, which holds that key.
        messages = said(contracts.autk_schema_curio_runs(schema)) or messages
        return {"status": STATUS_INVALID, "detail": _detail("; ".join(messages[:_MAX_SCHEMA_ERRORS]))}
    undrawn = (_draws_nothing(payload, schema) or contracts.autk_origin_refusal(payload)
               or _draws_no_table_there(payload, arriving))
    if undrawn:
        return {"status": STATUS_INVALID, "detail": _detail(undrawn)}
    return {"status": STATUS_VALID}


#: JSON type names, for a value that fits none of a field's forms.
_JSON_TYPES = {dict: "object", list: "array", str: "string", bool: "boolean",
               int: "number", float: "number", type(None): "null"}


def _told(errors: list) -> list:
    """Those of *errors*, the ones a value's schema finds in it, that a
    document is told. A value of another JSON type is told that alone, whatever
    else its schema says of it, and a missing field is told as missing, not
    also of the value it cannot have (``_barred``)."""
    mistyped = {tuple(error.absolute_path) for error in errors if error.validator == "type"}
    missing = {(*error.absolute_path, name) for error in errors if error.validator == "required"
               for name in error.validator_value if name not in (error.instance or {})}

    def said_beside(error) -> bool:
        path, barred = tuple(error.absolute_path), _barred(error)
        return (path in mistyped and error.validator != "type") or (barred is not None and (*path, barred[0]) in missing)

    return [error for error in errors if not said_beside(error)]


def _barred(error) -> tuple[str, object] | None:
    """The field *error* says cannot have a value, and that value
    (``{"not": {"properties": {"isPick": {"const": false}}}}``), or None for
    any other error."""
    rule = error.validator_value if error.validator == "not" else None
    fields = rule["properties"] if isinstance(rule, dict) and list(rule) == ["properties"] else {}
    if len(fields) != 1:
        return None
    [(key, held)] = fields.items()
    return (key, held["const"]) if isinstance(held, dict) and list(held) == ["const"] else None


def _messages(error, jsonschema) -> list[str]:
    """What *error* says. An ``anyOf`` failure (``map`` and ``plot`` are one
    object or a list of them, a compute pass a GPGPU pass or a render pass) is
    explained by the branches that fit the value. A branch that is itself an
    ``anyOf`` of the same value counts as its branches (a GPGPU pass names its
    output one of two ways), and a branch for another kind of value is left
    out: one of another JSON type, and one whose constant the value does not
    have (``_another_kind``), unless every branch is."""
    if error.validator not in ("anyOf", "oneOf") or not error.context:
        return [_schema_message(error)]
    branches: dict = {}
    types: list = []
    for key, subs in _branches(error).items():
        # A branch of another JSON type is for another kind of value, whatever else it says of this one.
        typed = [sub for sub in subs if sub.validator == "type" and not sub.relative_path]
        for sub in typed:
            types += [sub.validator_value] if isinstance(sub.validator_value, str) else sub.validator_value
        if not typed:
            branches[key] = subs
    if not branches:
        given = _JSON_TYPES.get(type(error.instance), "value")
        return [agent_text.message(
            "document.autk-wrong-type", where=_where(error), types=_or(dict.fromkeys(types)), given=given,
        )]
    branches = {key: subs for key, subs in branches.items() if not _another_kind(subs)} or branches
    lacking = [_lacking(subs) for subs in branches.values()]
    if len(lacking) > 1 and all(lacking):
        # Every branch that fits only lacks fields: what all of them need, then the choice.
        common = [f for f in lacking[0] if all(f in fields for fields in lacking)]
        choice = [f for fields in lacking for f in fields if f not in common]
        needs = ([_and([f'"{f}"' for f in common])] if common else []) + (
            [agent_text.message("document.autk-one-of", choices=_or(dict.fromkeys(choice)))] if choice else [])
        return [f"{_where(error)}: missing " + ", and ".join(needs)]
    best = jsonschema.exceptions.best_match([sub for subs in branches.values() for sub in subs])
    return [m for sub in _told(branches[_branch_of(best, branches)]) for m in _messages(sub, jsonschema)]


def _branches(error) -> dict[tuple, list]:
    """An ``anyOf`` failure's errors by the branch they came from, keyed by
    the branch's place in the schema; a branch whose one error is an ``anyOf``
    failure of the same value is spread into that one's branches."""
    grouped: dict = {}
    for sub in error.context:
        grouped.setdefault(sub.relative_schema_path[0], []).append(sub)
    branches: dict = {}
    for key, subs in grouped.items():
        inner = subs[0]
        if len(subs) == 1 and inner.validator in ("anyOf", "oneOf") and inner.context and not inner.relative_path:
            branches.update({(key, *place): errors for place, errors in _branches(inner).items()})
        else:
            branches[(key,)] = subs
    return branches


def _another_kind(errors) -> bool:
    """Whether a branch's *errors* show it is for another kind of value: one
    of the value's fields is not the constant the branch gives it, or the
    value lacks a field the branch requires to be a constant (a render pass's
    ``"type": "render"``)."""
    for error in errors:
        if error.validator == "const" and len(error.relative_path) == 1:
            return True
        if error.validator == "required" and not error.relative_path:
            properties = error.schema.get("properties", {}) if isinstance(error.schema, dict) else {}
            if any(name not in (error.instance or {}) and "const" in properties.get(name, {})
                   for name in error.validator_value):
                return True
    return False


def _branch_of(error, branches: dict) -> tuple:
    """The key of the branch *error* belongs to: ``best_match`` can answer an
    error from inside one of the branch's errors."""
    while error is not None:
        for key, subs in branches.items():
            if any(error is sub for sub in subs):
                return key
        error = error.parent
    return next(iter(branches))


def _lacking(errors) -> list[str]:
    """The fields a branch is missing, if missing fields are all that is wrong with it."""
    if not all(e.validator == "required" and not e.relative_path for e in errors):
        return []
    return list(dict.fromkeys(name for e in errors for name in e.validator_value
                              if name not in (e.instance or {})))


def _where(error) -> str:
    """``map.layerRefs[0]``, or "the document" at the root."""
    path = ""
    for part in error.absolute_path:
        path += f"[{part}]" if isinstance(part, int) else (f".{part}" if path else str(part))
    return path or agent_text.message("document.root-name")


def _and(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _or(values) -> str:
    quoted = [f'"{v}"' for v in values]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " or " + quoted[-1]


def _schema_message(error) -> str:
    """``map.layerRefs[0]: missing "dataRef"``, with the field's own description."""
    where = _where(error)
    if error.validator == "required":
        properties = error.schema.get("properties", {}) if isinstance(error.schema, dict) else {}
        missing = [name for name in error.validator_value if name not in (error.instance or {})]
        if not missing:
            return f"{where}: {error.message}"
        named = []
        for name in missing:
            described = properties.get(name, {}).get("description")
            named.append(f'"{name}"' + (f" ({described})" if described else ""))
        return f"{where}: missing " + _and(named)
    barred = _barred(error)
    if barred is not None:
        key, value = barred
        return agent_text.message("document.autk-barred-value", where=where, key=key, value=json.dumps(value))
    described = error.schema.get("description") if isinstance(error.schema, dict) else None
    return f"{where}: {error.message}" + (f" ({described})" if described else "")


def _draws_nothing(payload: dict, schema: dict) -> str | None:
    """Why a schema-valid document would still run nothing, or None. A map
    draws its layers and its basemap: a tile service's tiles, or an input as
    map tiles."""
    from utk_curio.backend.app.agents.domain import contracts

    if not any(payload.get(f) not in (None, [], {}) for f in contracts.autk_step_families(schema)):
        return agent_text.message("document.autk-runs-nothing", shape=contracts.render_autk_shape(schema))
    layers, _ = contracts.map_layers(schema)
    maps = payload.get("map")
    for index, grammar in enumerate(maps if isinstance(maps, list) else [maps] if maps else []):
        if isinstance(grammar, dict) and not grammar.get(layers) and not grammar.get("basemap"):
            where = f"map[{index}]" if isinstance(maps, list) else "map"
            return agent_text.message("document.autk-map-no-layers", where=where, layers=layers)
    return None


#: GRAMMAR ID → validator (dev/134: the manifest's own ``grammarId``, so a
#: package that ships its own Vega node validates through the same entry). Read
#: by ``validate`` only, so a new grammar is one entry rather than a branch.
_VALIDATORS = {
    "vega-lite": validate_vega_lite,
    "autk-grammar": validate_autk_grammar,
}

#: The offline fallback: a template id suffix → the grammar it carries, for a
#: caller with no roster snapshot (dev/119's pattern).
_SUFFIX_GRAMMARS = {
    "vis-vega": "vega-lite",
    "autk-grammar": "autk-grammar",
}

def grammar_shape(grammar: str | None) -> str:
    """What a document in *grammar* is, for the refusal a non-document reply
    gets. A Vega-Lite document's ``$schema`` is the one Curio writes
    (``contracts.VEGA_SCHEMA_URL``)."""
    from utk_curio.backend.app.agents.domain import contracts

    if grammar == "autk-grammar":
        try:
            return contracts.render_autk_shape(contracts.load_autk_schema())
        except Exception:  # noqa: BLE001
            return agent_text.message("document.autk-shape-fallback")
    if grammar == "vega-lite":
        return agent_text.message("document.vega-shape", schema_url=contracts.VEGA_SCHEMA_URL)
    return agent_text.message("document.json-shape")


def _authors_nothing(node_type: object, content_kind: object) -> bool:
    """Whether this kind is known to author nothing: the roster's content kind
    when there is one, else the offline tables for a kind they name."""
    from utk_curio.backend.app.execution import workflow_spec

    if content_kind is not None:
        return content_kind == workflow_spec.CONTENT_KIND_NONE
    legacy = workflow_spec.normalize_type(str(node_type or ""))
    if legacy not in workflow_spec.NAMESPACED_TO_LEGACY.values():
        return False
    return workflow_spec.content_kind(legacy) == workflow_spec.CONTENT_KIND_NONE


def canonical_suffix(node_type: object) -> str:
    """``"curio.builtin/vis-vega@2"`` → ``"vis-vega"`` (versioned and legacy
    enum spellings tolerated, as everywhere else)."""
    return str(node_type or "").rsplit("/", 1)[-1].split("@", 1)[0].lower().replace("_", "-")


def grammar_of(node_type: object, grammar_id: object = None) -> str | None:
    """Which grammar this node's document is written in (dev/134).

    The roster's ``grammarId`` when the caller has one; otherwise the template
    id suffix, the offline fallback.
    """
    if isinstance(grammar_id, str) and grammar_id.strip():
        return grammar_id.strip()
    return _SUFFIX_GRAMMARS.get(canonical_suffix(node_type))


def holds_autark(node_type: object, grammar_id: object = None) -> bool:
    """Whether a node of this kind holds an Autark document (:func:`grammar_of`)."""
    return grammar_of(node_type, grammar_id) == "autk-grammar"


def validate(
    node_type: object,
    content: object,
    *,
    grammar_id: object = None,
    content_kind: object = None,
    columns: list | None = None,
    geometry_columns: list | None = None,
    inputs: list | None = None,
    arriving: autk_spec_kind.Arriving | None = None,
) -> dict:
    """Validate a non-executable node's content. See the module docstring.

    *columns* are the ones the node's inputs have (``upstream_schema.columns_of``),
    and *geometry_columns* those of them only a GeoDataFrame's geometry fills
    (``upstream_schema.geometry_columns_of``). *inputs* are the names an Autark
    document reads those inputs by (``input_contract.input_names``), or None
    where the caller does not know them, and *arriving* the tables they give
    an Autark document (``autk_spec_kind.Arriving``), or None alike.

    ``content_kind`` is the roster's for this template; a kind of ``none``
    authors nothing (it renders or forwards its input), so a marker in its
    place is ``passive``. Without a roster row the offline tables answer for
    the kinds they know, and an unknown kind is not passive.

    dev/134: the kind is routed by its GRAMMAR (the roster's ``grammarId``), and
    a reply that is not a document at all — prose, a decline, the
    ``not controllable`` marker — is a REFUSAL for a kind that has a validator,
    not an "unchecked". The owner's `e72c7080` wrote the sentence
    "not controllable" into an ``autk-grammar`` node as its grammar; the loop
    must ask again with the shape named, and write nothing until it gets one.
    """
    from utk_curio.backend.app.execution.code_references import with_stand_in_chips

    # #662: a scenario chip, the dataset `[!! inputs !!]` or a field of it,
    # that no dataflow resolved (the node is not in the saved spec) is read as
    # a value of its shape, so
    # the rest of the document is checked rather than refused as no JSON; one
    # that cannot stand where it is written is refused in its own words.
    text, refused_chips = with_stand_in_chips(content) if isinstance(content, str) else ("", [])
    suffix = canonical_suffix(node_type)
    grammar = grammar_of(node_type, grammar_id)
    passive = _authors_nothing(node_type, content_kind)
    validator = _VALIDATORS.get(grammar or "")
    stripped = text.strip()
    if not stripped or stripped.lower() == NOT_CONTROLLABLE:
        if validator is not None:
            return {
                "status": STATUS_INVALID,
                "detail": _detail(
                    agent_text.message(
                        "document.no-document", reply=" " + agent_text.message(
                            "document.no-document-reply", reply=repr(stripped),
                        ) if stripped else "",
                        shape=grammar_shape(grammar),
                    )
                ),
            }
        # A wired box's marker, or nothing at all: there is no document.
        return {"status": STATUS_UNCHECKED,
                "why": "there is no authored document to validate",
                "passive": passive}
    if validator is None:
        return {"status": STATUS_UNCHECKED,
                "why": f"no document validator exists for {grammar or suffix or 'this kind'}",
                "passive": passive}
    if not stripped.startswith(("{", "[")):
        # Prose where a document belongs: say what was expected rather than
        # letting a JSON parse error stand in for the real problem.
        return {
            "status": STATUS_INVALID,
            "detail": _detail(
                agent_text.message(
                    "document.prose-not-document", reply=repr(stripped[:120]), shape=grammar_shape(grammar),
                )
            ),
        }
    if refused_chips:
        # The chip's own refusal, not the schema's reading of it as text.
        return {"status": STATUS_INVALID, "detail": _detail(" ".join(refused_chips))}
    try:
        known = {} if arriving is None or grammar != "autk-grammar" else {"arriving": arriving}
        return validator(text, columns=columns, geometry_columns=geometry_columns, inputs=inputs, **known)
    except Exception as exc:  # noqa: BLE001
        log.warning("Document validation failed for %s", grammar or suffix, exc_info=True)
        return {"status": STATUS_UNCHECKED,
                "why": _detail(f"the validator for {grammar or suffix} could not run: {exc}")}


def refusal_text(node_type: object, verdict: dict, *, grammar_id: object = None) -> str:
    """What the model is told, and what a human reads in the trail. The detail
    is a clause of its sentence, so a detail that ends a sentence of its own
    gives up its final period."""
    grammar = grammar_of(node_type, grammar_id)
    what = "Vega-Lite" if grammar == "vega-lite" else (
        "Autark grammar" if grammar == "autk-grammar" else
        grammar or canonical_suffix(node_type) or "document"
    )
    detail = _detail(verdict.get("detail")).removesuffix(".")
    return agent_text.message("document.refused", what=what, detail=detail)
