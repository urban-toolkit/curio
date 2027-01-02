"""Whether a build works: what its run and its page say went wrong.

A *build* is the dataflow a model made of one request of
``docs/examples/prompts`` on a live Curio (``live.LiveRun``). It **works** when
every node that runs finished without an error and every chart, map and Simple
View drew something, except those meant to draw nothing
(:func:`meant_to_draw_nothing`). Both are read from what Curio says, the steps
of a run and what each node shows in a browser once the page's Run all ended
(``utk_curio/tools/skill_eval_tab.py``), never from pixels. The dataflow Curio
ships for the request says one thing here: whether a build of it should draw at
all. How close the two are is the score's (``attempt.py``), and no part of this.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping

from utk_curio.backend.app.agents.domain.result_shape import empty_render_cause
from utk_curio.backend.app.agents.evaluation.canonical import TemplateFacts, TemplateIndex
from utk_curio.backend.app.execution.autk_spec_kind import is_unwritten
from utk_curio.backend.app.packages.service import canonical_template_id

#: What a build is judged by, in the order it comes: its agents made a whole
#: dataflow, every node that runs finished, and every view drew something.
BUILT, RAN, DREW = PARTS = ("built", "ran", "drew")
#: The statuses of a run's step that did what it had to: it ran, or it passes its input on.
_FINISHED = ("ok", "forwarded")
#: How often the agents may try one node, over all the passes of a Solve.
TRIES = 10
#: What an agent's run says of its tokens: those a cache answered or kept are
#: among the input's.
_TOKENS = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")


def nodes_of(spec: Mapping) -> list:
    """The nodes of a dataflow as its file or a project holds it."""
    inner = spec.get("dataflow")
    return [node for node in (inner if isinstance(inner, Mapping) else spec).get("nodes") or [] if isinstance(node, Mapping)]


def _facts(node: Mapping, templates: TemplateIndex) -> TemplateFacts | None:
    return templates.get(canonical_template_id(node.get("type")))


def _draws(node: Mapping, templates: TemplateIndex) -> bool:
    facts = _facts(node, templates)
    return facts is not None and facts.draws


def _unfinished(step: Mapping) -> str | None:
    """Why *step* of a run did not finish; None when it did."""
    if step["status"] in _FINISHED:
        return None
    if step["status"] == "error":
        return _said(step.get("stderrTail"))
    return step.get("skipReason") or f"it never finished: the run left it {step['status']}"


def _said(error: object) -> str:
    """What a node that failed said, or that it said nothing."""
    return str(error or "").strip() or "it failed and gave no reason"


def _undrawn(state: Mapping | None) -> str | None:
    """Why a chart, a map or a Simple View whose node a page shows as *state*
    drew nothing; None when it drew. A node that draws says so (``success``),
    and one with nothing to show also says what it waits for (``empty``). One
    that still draws (``exec``) had its time to (``skill_eval_tab.DRAWS_S``)."""
    if state is None:
        return "it is not on the page"
    output = state.get("output") or {}
    if output.get("code") == "error":
        return _said(output.get("content"))
    if state.get("empty"):
        return f"it shows nothing: {state['empty']}"
    return {"success": None, "exec": "it never finished drawing"}.get(output.get("code"), "it drew nothing")


def meant_to_draw_nothing(spec: Mapping, *, templates: TemplateIndex, shown: Mapping | None, declared: Mapping) -> set:
    """The ids of the views of *spec* that are right to draw nothing: each says
    on its page, *shown*, that it had nothing to draw, which one that failed
    does not say. *declared*, the fixture's ``drawsNothing``, names those of
    the dataflow Curio ships. A build may hold as many where its request asks
    to see that, and none anywhere else."""
    views = {node["id"] for node in nodes_of(spec) if _draws(node, templates)}
    states = {view: (shown or {}).get(view) or {} for view in views}
    empty = {view for view in views if empty_render_cause((states[view].get("output") or {}).get("kind")) is not None}
    named = set(declared.get("nodes") or ())
    if named & views:
        return empty & named
    return empty if declared.get("asked") and len(empty) <= len(named) else set()


def problems(spec: Mapping, *, example: Mapping, templates: TemplateIndex, run: Mapping | None,
             shown: Mapping | None, solved: Mapping | None = None, meant: Collection = ()) -> list:
    """Everything that keeps the dataflow *spec* from working, each with its
    ``part`` (:data:`PARTS`), its ``error`` and, when it is a node's, the
    ``node`` and its ``name``.

    *run* is the last run of all of it, with its steps (``GET /api/runs/<id>``),
    or the ``error`` of one that could not start, and *shown* each node's state
    in a browser, by its id (``Tab.run_all``); None for a dataflow that was not
    opened in one, of which nothing is said of what it drew. *example* is the
    dataflow Curio ships for the request, *solved* each node's result of the
    agents' Solve, which says why one holds nothing, and *meant* the views that
    are right to draw nothing (:func:`meant_to_draw_nothing`).
    """
    nodes, found = nodes_of(spec), []
    steps = {step["nodeId"]: step for step in (run or {}).get("steps") or []}

    def add(part: str, error: str, node: Mapping | None = None) -> None:
        entry = {"part": part, "error": error}
        if node is not None:
            entry |= {"node": node["id"], "name": name_of(node, steps)}
        found.append(entry)

    if not nodes:
        add(BUILT, "the dataflow has no node")
        return found
    views = sum(_draws(node, templates) for node in nodes_of(example))
    if views and not any(_draws(node, templates) for node in nodes):
        add(BUILT, f"it has no chart, map or Simple View, and the dataflow Curio ships has {views}")
    for node in nodes:
        facts = _facts(node, templates)
        if facts and (facts.has_code or facts.has_grammar) and is_unwritten(node.get("content")):
            result = (solved or {}).get(node["id"]) or {}
            why = result.get("error") or result.get("reason")
            add(BUILT, "nobody wrote what it holds" + (f": {why}" if why else ""), node)

    for node in nodes if steps else ():
        step = steps.get(node["id"])
        error = _unfinished(step) if step else "the run has no step of it"
        state = (shown or {}).get(node["id"]) or {}
        # A node a run only passes through, such as a Data Pool, can still fail on the page.
        if not error and not _draws(node, templates) and (state.get("output") or {}).get("code") == "error":
            error = _said(state["output"].get("content"))
        if error:
            add(RAN, error, node)
    told = (run or {}).get("error")
    if not steps or (told and not any(one["part"] == RAN for one in found)):
        add(RAN, told or "it did not run")

    for node in nodes if shown is not None else ():
        error = _undrawn(shown.get(node["id"])) if _draws(node, templates) and node["id"] not in meant else None
        if error:
            add(DREW, error, node)
    return found


def name_of(node: Mapping, steps: Mapping) -> str:
    """What the run calls *node*, or its id when the run has no step of it."""
    return (steps.get(node["id"]) or {}).get("label") or str(node["id"])


def states_of(spec: Mapping, *, run: Mapping | None, shown: Mapping | None, tries: Mapping | None = None,
              meant: Collection = ()) -> list:
    """How each node of *spec* ended, in its order: its name and type, how
    often the agents tried it (*tries*, by its id), its step's ``role``,
    ``status``, time and error in *run*, and how the page shows it (*shown*):
    the outcome of its last draw or run, what it failed with, what it says when
    it shows nothing, and whether it is one of those *meant* to."""
    steps, found = {step["nodeId"]: step for step in (run or {}).get("steps") or []}, []
    for node in nodes_of(spec):
        step, state = steps.get(node["id"]) or {}, (shown or {}).get(node["id"])
        output = (state or {}).get("output") or {}
        found.append({
            "node": node["id"], "name": name_of(node, steps), "type": node.get("type"),
            **({"tries": tries[node["id"]]} if node["id"] in (tries or {}) else {}),
            **{key: step.get(key) for key in ("role", "status", "durationMs", "stderrTail", "skipReason") if step.get(key)},
            **({} if state is None else {"page": {
                "code": output.get("code"), "error": output.get("content"), "empty": state.get("empty"),
                **({"meant": True} if node["id"] in meant else {})}}),
        })
    return found


# --- what its agents used -------------------------------------------------------------


def agent_runs(turns) -> Iterator[dict]:
    """Every run of an agent a chat's *turns* keep, a turn's own and those of
    the agents it handed work to (``delegations``), in Solve too: its
    ``executionId``, the agent (``coord``) and the ``model`` it ran on, how it
    ended and its tokens (``usage``)."""
    if isinstance(turns, Mapping):
        pins = turns.get("pins")
        if turns.get("executionId") and isinstance(pins, Mapping):
            usage = turns.get("usage") or {}
            yield {"executionId": turns["executionId"], "coord": pins.get("coord"), "model": str(pins.get("model") or ""),
                   "status": turns.get("status"), "usage": {key: int(usage[key]) for key in _TOKENS if usage.get(key)}}
        turns = list(turns.values())
    for held in turns if isinstance(turns, list) else ():
        yield from agent_runs(held)


def spent(runs: Iterable) -> dict:
    """The tokens of *runs* together (:func:`agent_runs`)."""
    total = {"inputTokens": 0, "outputTokens": 0}
    for run in runs:
        for key, count in run["usage"].items():
            total[key] = total.get(key, 0) + count
    return total


def parts_done(found: Iterable, *, ran: bool, looked: bool) -> dict:
    """Whether each of :data:`PARTS` came out: not where the :func:`problems`
    *found* name it. Else None for a dataflow nobody *ran*, and, for what it
    drew, for one no browser showed (*looked*)."""
    wrong, known = {one["part"] for one in found}, {BUILT: ran, RAN: ran, DREW: looked}
    return {part: False if part in wrong else known[part] or None for part in PARTS}
