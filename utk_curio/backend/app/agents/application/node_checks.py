"""``node.check`` ("Check a node's output"): checks from a fixed list run on
the whole of what one node made, as the canvas of the person the run asks
for shows it (``node_outputs.to_read``): its last result, whoever ran it,
else the dataflow's saved output.

The checks are those of the sandbox's read ``output.check``
(``sandbox/reads/checks.py``), asked through the route a selection's match
takes (``output_reads.output_check``): a column is there; its type; no empty
values; values unique; values within bounds; values among a list; the row
count within bounds. A column is found by its name, matched exactly, and a
value is compared as a value. Each check answers passed or failed, in words
that say what it checked, with how many rows fail it and up to 5 of them,
holding none of the person's saved keys (``upstream_schema.table_of_rows``).
A node only a browser runs, and a node with no output yet, are named, and
nothing is read. Each answer is kept on the turn for its report
(``reports.py``), with whether everyone in the dataflow may see the rows it
shows (``node_outputs.shown_to_everyone``).
"""

from __future__ import annotations

import json
import math
import re
from typing import Optional

from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import agent_text, contracts, labels, upstream_schema
from utk_curio.backend.app.collaboration import dataflow_docs

TOOL = "node.check"
#: What the call takes.
PARAMS = ("nodeId", "checks", "part")
#: Each check of the list, with what it takes beside ``check``, as the
#: tool's schema lists them (``contracts``).
CHECKS = contracts.NODE_CHECKS
#: The kinds a type check names.
TYPES = contracts.NODE_CHECK_TYPES
#: The most checks a call runs, the most values an among check takes, and
#: the most failing rows a check shows.
MOST_CHECKS = 10
MOST_VALUES = 1_000
ROWS_SHOWN = 5
#: How many of an among check's values its words name.
NAMED = 3
#: A row count written as text.
_WHOLE_AS_TEXT = re.compile(r"[0-9]{1,18}")
#: Where a turn keeps what its checks answered, for its report.
KEPT = "nodeChecks"


def _scalar(value) -> bool:
    """A value a bound or an among check may name: a boolean, a text, a
    whole number, or a number with a fraction that is finite (no NaN and no
    infinity)."""
    if isinstance(value, (bool, str, int)):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _row_count(value):
    """A row count written as text, as the tools' schemas ask for a check's
    bounds (``tools._json_value``), as the whole number it spells."""
    return int(value) if isinstance(value, str) and _WHOLE_AS_TEXT.fullmatch(value) else value


def read_checks(checks):
    """*checks*, a call's list of checks, as it runs: each ``rows`` check's
    bounds read by :func:`_row_count`. The other checks' bounds and values
    stay as given: the sandbox reads each as its column's kind.
    ``node.check`` and ``dataflow.try`` both read their checks here."""
    if not isinstance(checks, list):
        return checks
    return [
        {**check, **{key: _row_count(check[key]) for key in ("min", "max") if key in check}}
        if isinstance(check, dict) and check.get("check") == "rows" else check
        for check in checks
    ]


def _check_problem(index: int, check) -> Optional[str]:
    """What is wrong with *check*, the call's check *index*, or None."""
    names = ", ".join(CHECKS)
    if not isinstance(check, dict) or check.get("check") not in CHECKS:
        return agent_text.message("node-check.not-a-check", index=index, names=names)
    name = check["check"]
    unknown = sorted(str(key) for key in set(check) - set(CHECKS[name]) - {"check"})
    if unknown:
        return agent_text.message("node-check.unknown-fields", index=index, name=name,
                                  fields=", ".join(CHECKS[name]), unknown=", ".join(unknown))
    if name == "rows":
        bounds = [key for key in ("min", "max") if key in check]
        if not bounds or not all(_whole(check[key]) for key in bounds):
            return agent_text.message("node-check.rows-bounds", index=index)
        return None
    if not isinstance(check.get("column"), str) or not check["column"]:
        return agent_text.message("node-check.no-column-named", index=index, name=name)
    if name == "type" and check.get("type") not in TYPES:
        return agent_text.message("node-check.no-type", index=index, types=", ".join(TYPES))
    if name == "range":
        bounds = {key for key in ("min", "above", "max", "below") if key in check}
        if not bounds or {"min", "above"} <= bounds or {"max", "below"} <= bounds or not all(
                _scalar(check[key]) for key in bounds):
            return agent_text.message("node-check.range-bounds", index=index)
    if name == "among":
        values = check.get("values")
        if not isinstance(values, list) or not 1 <= len(values) <= MOST_VALUES or not all(
                _scalar(value) for value in values):
            return agent_text.message("node-check.among-values", index=index, most=f"{MOST_VALUES:,}")
    return None


def check_problems(checks) -> list:
    """What is wrong with *checks*, a call's list of checks, one line each:
    none when it lists 1 to :data:`MOST_CHECKS` checks of the list, each with
    what it takes. ``dataflow.try`` checks its checks so too."""
    if not isinstance(checks, list) or not 1 <= len(checks) <= MOST_CHECKS:
        return [agent_text.message("node-check.checks-not-list", most=MOST_CHECKS, names=", ".join(CHECKS))]
    return [problem for index, check in enumerate(checks) if (problem := _check_problem(index, check))]


def _call_problem(params: dict) -> Optional[str]:
    """What the model must give instead of *params*, or None."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        return agent_text.message("node-check.unknown-params", keys=", ".join(PARAMS), unknown=", ".join(unknown))
    problems = check_problems(params.get("checks"))
    if problems:
        return agent_text.message("node-check.checks-refused", problems="; ".join(problems))
    part = params.get("part")
    if part is not None and not _whole(part):
        return agent_text.message("node-check.part-not-a-number")
    return None


# ── the words ────────────────────────────────────────────────────────────────

def _value(value) -> str:
    """A value as a check's words name it: a whole number with its commas."""
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return f"{int(value):,}"
    return str(value)


def _quoted(value) -> str:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, str) else _value(value)


def _bounds(check: dict) -> str:
    """A range check's bounds in words: ``between 1 and 5``, ``above 0``."""
    if "min" in check and "max" in check:
        return agent_text.message("node-check.bound-between", min=_value(check["min"]), max=_value(check["max"]))
    lower = upper = None
    if "min" in check:
        lower = agent_text.message("node-check.bound-at-least", value=_value(check["min"]))
    elif "above" in check:
        lower = agent_text.message("node-check.bound-above", value=_value(check["above"]))
    if "max" in check:
        upper = agent_text.message("node-check.bound-at-most", value=_value(check["max"]))
    elif "below" in check:
        upper = agent_text.message("node-check.bound-below", value=_value(check["below"]))
    if lower and upper:
        return agent_text.message("node-check.bounds-and", lower=lower, upper=upper)
    return lower or upper or ""


def _kind_words(kind) -> str:
    """The values a column of *kind* holds, in words."""
    words = {
        "number": lambda: agent_text.message("node-check.kind-number"),
        "text": lambda: agent_text.message("node-check.kind-text"),
        "boolean": lambda: agent_text.message("node-check.kind-boolean"),
        "date": lambda: agent_text.message("node-check.kind-date"),
        "time": lambda: agent_text.message("node-check.kind-time"),
        "geometry": lambda: agent_text.message("node-check.kind-geometry"),
        "empty": lambda: agent_text.message("node-check.kind-empty"),
        "mixed": lambda: agent_text.message("node-check.kind-mixed"),
    }
    return words.get(kind, lambda: agent_text.message("node-check.kind-other"))()


def said(check: dict) -> str:
    """What *check* checks, in words: ``height_m above 0``, ``Rows between
    1 and 5,000``."""
    name, column = check["check"], check.get("column")
    if name == "rows":
        if "min" in check and "max" in check:
            return agent_text.message("node-check.said-rows-between", min=_value(check["min"]),
                                      max=_value(check["max"]))
        if "min" in check:
            return agent_text.message("node-check.said-rows-at-least", min=_value(check["min"]))
        return agent_text.message("node-check.said-rows-at-most", max=_value(check["max"]))
    if name == "column":
        return agent_text.message("node-check.said-column", column=column)
    if name == "type":
        return agent_text.message("node-check.said-type", column=column, kind=_kind_words(check["type"]))
    if name == "notEmpty":
        return agent_text.message("node-check.said-not-empty", column=column)
    if name == "unique":
        return agent_text.message("node-check.said-unique", column=column)
    if name == "range":
        return agent_text.message("node-check.said-range", column=column, bounds=_bounds(check))
    values = check["values"]
    shown = ", ".join(_quoted(value) for value in values[:NAMED])
    if len(values) > NAMED:
        shown = agent_text.message("view-select.and-more", values=shown, more=f"{len(values) - NAMED:,}")
    return agent_text.message("node-check.said-among", column=column, values=shown)


def _why(reason, column) -> Optional[str]:
    if reason == "no-column":
        return agent_text.message("node-check.why-no-column", column=column)
    if reason == "two-columns":
        return agent_text.message("node-check.why-two-columns", column=column)
    if reason == "mixed":
        return agent_text.message("node-check.why-mixed", column=column)
    return None


def result(check: dict, answer: dict, keys) -> dict:
    """What the model and the report read of *check*'s *answer*: what it
    checked (``check``), whether it ``passed``, and, as it may say, how many
    rows fail it (``failing``) and up to :data:`ROWS_SHOWN` of them, holding
    none of *keys* (``failingRows``: their columns and rows), the kind its
    column holds (``holds``), the table's row count (``count``), or why its
    column could not be read (``why``)."""
    answer = answer if isinstance(answer, dict) else {}
    shown = {"check": said(check), "passed": bool(answer.get("passed"))}
    if isinstance(answer.get("failing"), int):
        shown["failing"] = answer["failing"]
    table = upstream_schema.table_of_rows(answer.get("rows"), keys, most=ROWS_SHOWN)
    if table:
        shown["failingRows"] = {"columns": [column["name"] for column in table["columns"]],
                                "rows": table["sampleRows"]}
    if "type" in answer and answer["type"] is not None:
        shown["holds"] = _kind_words(answer["type"])
    if isinstance(answer.get("count"), int):
        shown["count"] = answer["count"]
    why = _why(answer.get("reason"), check.get("column"))
    if why:
        shown["why"] = why
    return shown


def _the_calls_to_fix(refused) -> bool:
    """Whether the sandbox's refusal *refused* is of something the call
    gave, such as a value that does not compare with its column."""
    return refused.code not in ("not-a-table", "not-found") and refused.status == 400 and bool(str(refused))


def refusal_words(refused, node_id: str) -> str:
    """The sandbox's refusal of the checks on what *node_id* made
    (``output_reads.MatchRefused``), in the agents' words."""
    if refused.code == "not-a-table":
        return agent_text.message("node-check.not-a-table", node_id=node_id)
    if refused.code == "not-found":
        return agent_text.message("node-check.no-longer-stored", node_id=node_id)
    if _the_calls_to_fix(refused):
        return agent_text.message("node-check.refused", said=str(refused))
    return agent_text.message("node-check.read-failed", node_id=node_id, status=refused.status)


def _refusal(refused, node_id: str) -> tuple[str, object]:
    """The sandbox's refusal of the checks as the call's answer: refused
    when the call is the one to fix, else an error."""
    words = refusal_words(refused, node_id)
    return _refused(words) if _the_calls_to_fix(refused) else ("error", words)


# ── the call ─────────────────────────────────────────────────────────────────

def _refused(text: str) -> tuple[str, object]:
    return "refused", agents_tool_rounds.ParamRefusal(text)


def run(user_key: str, project_id: str, loop_ctx: dict, params: dict) -> tuple[str, object]:
    """``node.check`` on the dataflow *project_id* that *user_key* stores, for
    the person the turn asks for (``loop_ctx["asker"]``, else the request's
    account): the call's checks run on what the node shows that person, and
    their answers kept on *loop_ctx* for the turn's report. A refused call
    reads nothing."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.projects import output_reads

    params = {**params, "checks": read_checks(params.get("checks"))}
    problem = _call_problem(params)
    if problem is not None:
        return _refused(problem)
    node_id = tools._resolve_node_id(loop_ctx.get("target"), params)
    if not node_id:
        return _refused(agent_text.message("tools.no-node-id"))
    spec = dataflow_docs.read(user_key, project_id)
    if spec is None:
        return "error", agent_text.message("mint.no-saved-spec")
    node = next((one for one in (spec.get("dataflow") or {}).get("nodes") or []
                 if isinstance(one, dict) and one.get("id") == node_id), None)
    if node is None:
        return _refused(agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)))
    found = node_outputs.to_read(spec, node_id, user_key=user_key, project_id=project_id,
                                 reader=loop_ctx.get("asker"))
    title = labels.node_label(node, templates=template_labels(user_key, project_id))
    if found.status:
        record = {"nodeId": node_id, "status": found.status}
        loop_ctx.setdefault(KEPT, []).append({**record, "title": title})
        return "ok", json.dumps(record)
    part = params.get("part")
    if (part is None and len(found.reads) > 1) or (part is not None and part >= len(found.reads)):
        return _refused(agent_text.message("node-check.which-part", node_id=node_id, count=len(found.reads),
                                           last=len(found.reads) - 1))
    checks = params["checks"]
    read = found.reads[part or 0]
    try:
        answer = output_reads.output_check(
            read, checks, account=output_reads.reader_account(found.reader, found.dataflow, read))
    except output_reads.MatchRefused as refused:
        return _refusal(refused, node_id)
    answers = answer.get("checks") if isinstance(answer.get("checks"), list) else []
    results = [result(check, one, found.keys) for check, one in zip(checks, answers)]
    record = {"nodeId": node_id, "source": found.source, "rows": answer.get("rows"), "checks": results}
    # The report shows everyone in the dataflow the rows a check fails only
    # as view.select picks rows for everyone.
    shown = node_outputs.shown_to_everyone(found.reader, read, project_id)
    loop_ctx.setdefault(KEPT, []).append({**record, "title": title, "rowsShown": shown})
    return "ok", tools._truncate(json.dumps(record, ensure_ascii=False))
