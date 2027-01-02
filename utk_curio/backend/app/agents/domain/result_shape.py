"""Did this node's code produce anything? (memo dev/133)

``DEC-073``'s verified loop asks the sandbox to RUN a candidate and reads the
run's status. "It ran" and "it worked" are different claims, and for a join, a
filter, a spatial predicate or a groupby they come apart exactly when the model
guessed a key: the code is syntactically fine, the run is clean, and the result
is empty.

The field proof is the owner's ``e72c7080``. Its Python node holds

    joined_gdf = gdf_boundaries.merge(df_population,
                                      left_on='area_numbe', right_on='tract_id')

and the runtime journal records ``status: ok`` in 45 ms. On disk, the boundaries
carry ``area_numbe ∈ {32, 41}`` (integer community-area numbers) and the
population table carries ``tract_id ∈ {17031010100, …}`` (11-digit census
tracts): the key sets are disjoint by construction, so the merge returns **zero
rows**. Solve called that node *solved*, the Data Pool below it rendered
*"Nothing to display — this input is not tabular data"* (an empty GeoDataFrame
has no features to tabulate) and the Vega chart below it plotted an empty
values array. One defect, three symptoms, and a green dataflow built on nothing.

So an empty result is a **verdict**: a table or geotable with no rows, produced
from inputs that had rows, is a failed round whose diagnosis names the inputs'
key columns and their sample VALUES — the names looked joinable, the values
never did.

Pure over the summaries ``upstream_schema`` already builds: no I/O, no spec, no
network. Total — an unknown shape is never a failure.
"""

from __future__ import annotations

import ast

from utk_curio.backend.app.agents.domain.contracts import (
    EMPTY_RENDER_CAUSES,
    EMPTY_RENDER_KIND,
    is_document_at_fault,
)
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import upstream_schema

#: The summary kinds emptiness is defined for. A ``VALUE``, a ``dict``, a raster
#: or a plot has no row count, and inventing one would be a guess.
COUNTABLE_KINDS = ("table", "geotable")

_DETAIL_CHARS = 900
_MAX_SLOTS = 5
_MAX_COLUMNS_NAMED = 8


def _kept(text: str, limit: int = _DETAIL_CHARS) -> str:
    """The start of a refusal, or of what it quotes, kept to *limit* by the
    one rule for a kept text (``kept_text.kept``)."""
    return kept_text.kept(text, None, limit)


def row_count(summary: dict | None) -> int | None:
    """This summary's row count, or None when the shape has no such notion."""
    if not isinstance(summary, dict):
        return None
    kind = str(summary.get("kind") or "")
    if kind in COUNTABLE_KINDS:
        count = summary.get("rowCount")
        return int(count) if isinstance(count, int) else None
    # Several inputs are a LIST of frames: the row count is the total across the
    # parts, so "empty" means every part is empty. Nothing says so of the parts
    # left out, nor of a raster or a text beside the tables of a dict.
    counts = [row_count(part) for part in summary.get("parts") or []]
    known = [count for count in counts if count is not None]
    if not known or summary.get("partsElided") or (kind == "dict" and len(known) < len(counts)):
        return None
    return sum(known)


def is_empty(summary: dict | None) -> bool:
    """Whether this node produced a countable result with **no rows in it**."""
    count = row_count(summary)
    return count == 0


def inputs_had_rows(upstream_outputs: list | None) -> bool | None:
    """``True`` / ``False`` / ``None`` — did everything this node consumed have
    rows?

    ``None`` means unknown (no upstream described, no preview): the caller must
    not blame the node for emptiness it cannot attribute. ``False`` means an
    input was itself empty, and the blame belongs upstream, where dev/118
    already reports it.
    """
    rows = [row for row in (upstream_outputs or []) if isinstance(row, dict)]
    if not rows:
        return None
    counts = [row_count(row.get("schema")) for row in rows]
    known = [c for c in counts if c is not None]
    if not known:
        return None
    if any(c == 0 for c in known):
        return False
    return True


def column_names(summary: dict | None) -> list[str]:
    """Every column a summary names (its parts' included)."""
    names: list[str] = []
    if not isinstance(summary, dict):
        return names
    for column in summary.get("columns") or []:
        name = column.get("name") if isinstance(column, dict) else None
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    for part in summary.get("parts") or []:
        for name in column_names(part if isinstance(part, dict) else None):
            if name not in names:
                names.append(name)
    return names


def _sampled_rows(summary: dict | None) -> list[dict]:
    """The sample rows of a summary. Several inputs are a LIST of frames, and a
    column is all-null when it is all-null in every part that has it, so the
    samples are gathered across the parts."""
    if not isinstance(summary, dict):
        return []
    parts = [part for part in summary.get("parts") or [] if isinstance(part, dict)]
    return [row for one in [summary, *parts] for row in one.get("sampleRows") or [] if isinstance(row, dict)]


def _with_values(summary: dict | None) -> set[str]:
    """The columns a row of the preview holds a value of, as their dtype says:
    the rows a summary shows are the first few of those."""
    return {column["name"] for column in upstream_schema.columns_in(summary or {})
            if column.get("dtype") not in (None, "unknown", "geometry")}


def null_columns(summary: dict | None) -> list[str]:
    """Columns whose every SAMPLED value is null (memo dev/137): in every row
    the preview read, past those the summary shows, so a mean of four rows,
    blank in the first three, is none.

    dev/133's own **F1**: a result can be non-empty and still contain nothing.
    The owner's `7a27b702` is the proof — a ``how="left"`` join on keys that
    cannot match kept two rows and filled every population column with null, so
    the row count passed, the chart's field check passed (the column exists),
    and both plots were empty.

    Read from dev/127's bounded preview only: "every SAMPLED value is null" is
    what the evidence supports, and that is what the refusal says. A summary
    with no sample rows yields nothing — an unverifiable claim is never made.
    """
    samples, filled = _sampled_rows(summary), _with_values(summary)
    empty: list[str] = []
    for name in column_names(summary):
        seen = [row[name] for row in samples if name in row]
        if seen and name not in filled and all(value is None for value in seen):
            empty.append(name)
    return empty


#: The kinds of value that may hold tables their summary names no column of.
_HOLDS_ANY = frozenset({"parts", "list", "tuple", "outputs", "dict"})


def says_its_columns(schema: object) -> bool:
    """Whether an input's summary says which columns it brings: a table's
    does, and a raster or a number brings none. One with no summary, one that
    leaves some out, or a list or a dict of things no column of which is named,
    may bring any: what an Autark node loads is one list of layers, more than a
    preview holds."""
    if upstream_schema.leaves_out(schema):
        return False
    return bool(column_names(schema)) or "texts" in schema or schema.get("kind") not in _HOLDS_ANY


#: The calls that can blank a column they do not name: those that bring tables
#: together, and those that rewrite the whole table they are called on.
_BRINGS_TOGETHER = frozenset({
    "merge", "merge_asof", "merge_ordered", "join", "sjoin", "sjoin_nearest", "spatial_join", "overlay", "concat",
    "combine_first", "reindex",
})
_REWRITES = frozenset({"apply", "applymap", "map", "mask", "where"})
#: The calls whose keywords name the columns they make, and those that make a
#: table of the columns they list.
_NAMES_COLUMNS = frozenset({"assign", "agg", "aggregate", "dict"})
_MAKES_TABLE = frozenset({"DataFrame", "GeoDataFrame", "from_dict", "from_records", "from_features"})


def _names_in(index: ast.AST | None) -> set[str] | None:
    """The columns *index* spells out: a text or a list of them, alone or last
    of several, as in ``df.loc[rows, "x"]``. None when it computes one."""
    if isinstance(index, ast.Tuple) and index.elts:
        index = index.elts[-1]
    parts = index.elts if isinstance(index, ast.List) else [index]
    if all(isinstance(part, ast.Constant) and isinstance(part.value, str) for part in parts):
        return {part.value for part in parts}
    return None


def _is_such_a_query(node: ast.AST) -> bool:
    """Whether *node* is the text of a query that joins tables, or names what
    it computes."""
    parts = node.values if isinstance(node, ast.JoinedStr) else [node]
    text = " ".join(str(part.value) for part in parts if isinstance(part, ast.Constant))
    query = " ".join(text.lower().split()).partition("select ")[2]
    return " join " in query or " as " in query


def _written_by_call(call: ast.Call, *, in_a_column: bool) -> set[str] | None:
    """The columns *call* names as it makes them, None when it may blank one
    it does not name. A text's own ``join``, and a path's, bring no tables
    together, and what is computed for one column rewrites that one alone
    (*in_a_column*)."""
    called = getattr(call.func, "attr", getattr(call.func, "id", ""))
    owner = getattr(call.func, "value", None)
    joins_texts = called == "join" and (
        isinstance(owner, ast.Constant) or getattr(owner, "attr", getattr(owner, "id", "")) == "path")
    if called in _BRINGS_TOGETHER and not joins_texts:
        return None
    if called in _REWRITES and isinstance(owner, ast.Name) and not in_a_column:
        return None
    given = {keyword.arg: keyword.value for keyword in call.keywords}
    if called == "insert" and len(call.args) + len(given) > 2:  # a list's takes two
        return _names_in(given.get("column", call.args[1] if len(call.args) > 1 else None))
    if called in _NAMES_COLUMNS:
        unnamed = [keyword.value for keyword in call.keywords if keyword.arg is None]
        if called != "dict" and not all(isinstance(held, ast.Dict) for held in unnamed):
            return None
        return {name for name in given if name}
    listed = given.get("columns" if called in _MAKES_TABLE else "names" if called.startswith("read_") else "")
    return set() if listed is None else _names_in(listed)


def columns_written(code: object) -> set[str] | None:
    """The columns Python node *code* writes values under: those it assigns to
    (``df["x"] = ...``, ``df.x = ...``), and those a dict or a call that makes
    columns names.
    None when it may blank one it does not name: it computes a column's name,
    brings tables together, rewrites a whole one, or is no Python this can
    read. A column it only looks at, drops, selects or renames is none of
    them."""
    from utk_curio.backend.app.execution.code_references import REFERENCE_RE

    try:
        nodes = list(ast.walk(ast.parse(REFERENCE_RE.sub("None", code)))) if isinstance(code, str) else None
    except (SyntaxError, ValueError):
        nodes = None
    if nodes is None:
        return None
    in_columns = {
        id(part) for node in nodes
        if isinstance(node, ast.Assign) and all(isinstance(to, ast.Subscript) for to in node.targets)
        for part in ast.walk(node.value)
    }
    names: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            written = _names_in(node.slice)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            written = {node.attr}
        elif isinstance(node, ast.Dict):
            keys = [key for key in node.keys if key is not None]
            written = ({key.value for key in keys if isinstance(key.value, str)}
                       if all(isinstance(key, ast.Constant) for key in keys) else None)
        elif isinstance(node, ast.Call):
            written = _written_by_call(node, in_a_column=id(node) in in_columns)
        elif isinstance(node, ast.DictComp) or _is_such_a_query(node):
            written = None
        else:
            continue
        if written is None:
            return None
        names |= written
    return names


def created_null_columns(
    summary: dict | None, upstream_outputs: list | None, *, sources: list | None = None, code: object = None,
) -> list[str]:
    """The all-null columns THIS node emptied — never one that arrived empty.

    dev/133's attribution rule, applied to values. The comparison is about
    null-ness, not about presence: in the owner's `7a27b702` the joined frame's
    ``population`` column is all null while the population TABLE it came from
    had values (4521, 3890, …), so "the name exists upstream" would have
    excluded exactly the case this check is for. A column is this node's doing
    when it is all-null here and was NOT all-null in any input that had it.

    The datasets the node's own code reads are inputs too: *sources* holds
    what each holds in its own first rows, summarized as an input is. A column
    a dataset holds null there is the data's, as example 01's Project Sidewalk
    labels hold ``description`` and ``camera_roll`` empty, not the code's. A
    column a dataset fills, or does not have, and the code leaves null, is the
    code's. With no input described and no dataset read, every all-null column
    counts: a loader that read nothing useful is the loader's problem.

    *code* is the node's own. It answers for each column it writes values
    under, and for every one when it may have blanked some unnamed
    (:func:`columns_written`). Any other came so:

    - with what the node read, which no first rows need say, when it loads its
      data or an input does not say its columns (:func:`says_its_columns`):
      one file of a bundle, such as the Chicago Loop's trees with no species,
      a collection's photos with no sound, a path, a URL or a layer of streets
      few of which have a name.
    - with the rows it kept of its one table, as the frames of a video hold no
      ``gps_lat`` beside photos that do. Of several, a function it calls may
      have joined two that do not match.
    - from the function that made it, when most columns made there hold data,
      as beside the ``segment_error`` of photos none of which failed. Photos
      none of which could be read have that one alone, and zones a raster does
      not reach have no mean.

    Rows that are null in every column hold nothing, and the node answers for
    each, but for those its inputs say arrived so.
    """
    nulls = null_columns(summary)
    if not nulls:
        return []
    inputs = [row.get("schema") for row in (upstream_outputs or []) if isinstance(row, dict)]
    told = bool(inputs) and all(says_its_columns(schema) for schema in inputs)
    blank = not _with_values(summary) and all(value is None for row in _sampled_rows(summary) for value in row.values())
    if blank and code is not None and not told:
        return nulls
    arrived_empty: set = set()
    described = {name for schema in inputs for name in column_names(schema)}
    for schema in [*inputs, *(sources or [])]:
        upstream_nulls = set(null_columns(schema))
        present = set(column_names(schema))
        for name in nulls:
            if name in present and name in upstream_nulls:
                arrived_empty.add(name)
    emptied = [name for name in nulls if name not in arrived_empty]
    answers = None if code is None or blank else columns_written(code)
    if answers is None:
        return emptied
    made = set(column_names(summary)) - described - answers
    if told and 2 * len(made.intersection(nulls)) >= len(made):
        answers = answers | made
    if not told or len(inputs) > 1 or inputs[0].get("parts"):
        answers = answers | described
    return [name for name in emptied if name in answers]


def null_refusal_text(
    *,
    columns: list,
    summary: dict | None,
    upstream_outputs: list | None = None,
) -> str:
    """What the model is told about rows that hold nothing (dev/137)."""
    count = row_count(summary)
    named = ", ".join(str(c) for c in columns[:_MAX_COLUMNS_NAMED])
    head = agent_text.message(
        "result-shape.null", count=count if count is not None else 'some', s='' if count == 1 else 's', named=named,
    )
    rows = [row for row in (upstream_outputs or []) if isinstance(row, dict)]
    if rows:
        described = "; ".join(
            _slot_line(index, row) for index, row in enumerate(rows[:_MAX_SLOTS])
        )
        head += ". " + agent_text.message("result-shape.null-inputs", described=described)
    head += (
        ". " + agent_text.message("result-shape.null-advice")
    )
    return _kept(head)


def _columns_line(summary: dict | None) -> str:
    """``community str e.g. "Loop", area_numbe int e.g. 32`` — the columns AND
    a value each, because the names are what misled the author."""
    if not isinstance(summary, dict):
        return ""
    columns = [c for c in (summary.get("columns") or []) if isinstance(c, dict)]
    samples = [s for s in (summary.get("sampleRows") or []) if isinstance(s, dict)]
    first = samples[0] if samples else {}
    parts = []
    for column in columns[:_MAX_COLUMNS_NAMED]:
        name = str(column.get("name") or "")
        if not name:
            continue
        dtype = str(column.get("dtype") or "")
        value = first.get(name)
        piece = f"{name}{' ' + dtype if dtype else ''}"
        if value is not None:
            piece += f" e.g. {value!r}"
        parts.append(piece)
    if len(columns) > _MAX_COLUMNS_NAMED:
        parts.append(f"… {len(columns) - _MAX_COLUMNS_NAMED} more")
    return ", ".join(parts)


def _slot_line(index: int, row: dict) -> str:
    summary = row.get("schema") if isinstance(row.get("schema"), dict) else None
    goal = labels.on_a_word(row.get("goal"), labels.GOAL_NAME_CHARS) or str(row.get("upstreamNodeId") or "an input")
    # The name the node reads the row by: its circle's input, or one item of
    # the list a node with no code gathered on that circle.
    circle = row.get("circle") if isinstance(row.get("circle"), int) else index
    item = row.get("argIndex")
    where = f"input_{circle}[{item}]" if isinstance(item, int) else f"input_{circle}"
    if summary is None:
        return f"{where} {goal!r} (shape unknown)"
    count = row_count(summary)
    kind = str(summary.get("kind") or "?")
    columns = _columns_line(summary)
    return (
        f"{where} {goal!r} ({kind}"
        + (f", {count} row{'s' if count != 1 else ''}" if count is not None else "")
        + (f": {columns}" if columns else "")
        + ")"
    )


def refusal_text(
    *,
    summary: dict | None,
    upstream_outputs: list | None,
    output_data_type: str = "",
) -> str:
    """What the model is told, and what a human reads in the trail (dev/133).

    Three things the text must do: state the cause CLASS (a join or a filter
    matched nothing), show the inputs' values (the column names looked joinable,
    the values never did), and offer the honest alternative, a one-line
    answer, which the loop reads in place of code on every node whose content
    is code (``verified_loop._one_line_answer``).
    """
    kind = str((summary or {}).get("kind") or "result")
    head = agent_text.message(
        "result-shape.empty", of=" " + agent_text.message(
            "result-shape.empty-out-of", output_data_type=output_data_type,
        ) if output_data_type else f" ({kind})",
    )
    rows = [row for row in (upstream_outputs or []) if isinstance(row, dict)]
    if rows:
        described = "; ".join(
            _slot_line(index, row) for index, row in enumerate(rows[:_MAX_SLOTS])
        )
        head += ". " + agent_text.message("result-shape.empty-inputs", described=described)
    head += (
        ". " + agent_text.message("result-shape.empty-advice")
    )
    return _kept(head)


# --- dev/136: the RENDER half of "this produced nothing" ----------------------
#
# dev/133 answers it for an artifact; a grammar node produces none. What it
# produces is a picture, and a picture can be empty while its document is
# perfectly valid — so the renderer counts what it drew (frontend
# ``renderOutcome``) and reports the verdict here as a journal record whose
# ``kind`` is ``empty-render:<cause>``. The cause decides who is at fault, and
# therefore what the harness does next. The prefix, the causes and who each one
# blames are defined once in ``contracts`` (imported above), which also
# generates the frontend's copy.


def empty_render_cause(kind: object) -> str | None:
    """``"empty-render:no-input-rows"`` → ``"no-input-rows"``, else None.

    An unrecognized cause reads as ``""`` (an empty render whose reason this
    build does not know) and a kind that is not an empty render at all reads as
    None — so a caller can always tell "not this" from "this, reason unknown".
    """
    text = str(kind or "")
    if not text.startswith(EMPTY_RENDER_KIND):
        return None
    _, _, cause = text.partition(":")
    cause = cause.strip()
    return cause if cause in EMPTY_RENDER_CAUSES else ""


def empty_render_refusal(
    *,
    message: str,
    cause: object = "",
    upstream_outputs: list | None = None,
) -> str:
    """What the model is told about a render that drew nothing (dev/136).

    The renderer's own sentence first — it holds the counts — then what this
    node's inputs actually contain, so the correction is written against the
    data rather than against the goal.
    """
    head = agent_text.message("result-shape.empty-render", message=str(message or "").strip())
    rows = [row for row in (upstream_outputs or []) if isinstance(row, dict)]
    if rows and is_document_at_fault(cause):
        described = "; ".join(
            _slot_line(index, row) for index, row in enumerate(rows[:_MAX_SLOTS])
        )
        head += ". " + agent_text.message("result-shape.empty-render-inputs", described=described)
        head += (
            ". " + agent_text.message("result-shape.empty-render-advice")
        )
    return _kept(head)


# --- dev/138: an output that is not there at all ------------------------------

#: How much of the node's own reasoning the refusal quotes back. A comment is
#: the model's own conclusion, and quoting it is what makes the correction
#: land: it is not being told something new, it is being told that what it
#: already worked out has a place to go.
_QUOTED_COMMENT_CHARS = 240


def declared_conclusion(code: object) -> str:
    """The last substantive COMMENT line in this code, or ``""`` (dev/138).

    The owner's `edd71e67` node was a correct diagnosis followed by
    ``return None``: *"These IDs do not match in type or scale … A join is not
    possible with the provided columns."* Quoting that back is the difference
    between a refusal the model argues with and one it recognizes.
    """
    if not isinstance(code, str):
        return ""
    lines = [line.strip() for line in code.splitlines()]
    comments = [
        line.lstrip("#").strip()
        for line in lines
        if line.startswith("#") and len(line.lstrip("#").strip()) > 20
    ]
    return _kept(comments[-1], _QUOTED_COMMENT_CHARS) if comments else ""


def absent_output_refusal(
    *,
    code: object = "",
    output_data_type: str = "",
    upstream_outputs: list | None = None,
) -> str:
    """What the model is told when its code produced NO output (dev/138)."""
    head = agent_text.message(
        "result-shape.absent", typed=" " + agent_text.message(
            "result-shape.absent-typed", output_type=repr(output_data_type),
        ) if output_data_type else "",
    )
    conclusion = declared_conclusion(code)
    if conclusion:
        head += (
            ". " + agent_text.message("result-shape.absent-conclusion", conclusion=repr(conclusion))
        )
    else:
        head += (
            ". " + agent_text.message("result-shape.absent-decline")
        )
    rows = [row for row in (upstream_outputs or []) if isinstance(row, dict)]
    if rows:
        described = "; ".join(
            _slot_line(index, row) for index, row in enumerate(rows[:_MAX_SLOTS])
        )
        head += ". " + agent_text.message("result-shape.absent-given", described=described)
    return _kept(head)
