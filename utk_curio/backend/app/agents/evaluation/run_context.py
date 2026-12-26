"""The context a browser sends beside each chat message of an attached agent (memo dev/44), for a run of ``agent_eval.py skills``.

A chat's every send composes it from the canvas (``composeAgentRunContext``
in the canvas's ``src/services/agents/agentRunContext.ts``), and the run
request carries it as its ``context``: each read the agent's manifest
declares (``inputs.reads``), in that order, as a labeled line, such as
``Target node: {...}`` for the node the agent is attached to. A skill
evaluation sends the message to the route a browser sends it to, so it
sends this beside it, or its runs would hold less than a user's run holds.

The dataflow's graph is not among those lines: for ``graphContext``,
``dataflowContext``, and ``targetContext`` away from a node, the run route
adds it, read from the dataflow as it is now, each node's code left out
(``turns/canvas_context.py``). An evaluation posts to that route, so its
runs get the same graph through the same server code.

Python cannot call the canvas's TypeScript, and no server code composes the
lines a browser sends (the server's ``node_context`` composes a delegated
run's neighborhood, another thing), so this module repeats them, label for
label. ``test_skill_eval_context.py`` runs the canvas's own cases through it
and checks each label against the TypeScript.

Where an evaluation's context differs from a browser's, and why:

- A node's snapshot is the one the server holds, not the canvas's live Trill:
  no node of an evaluation's dataflow is unsaved, and the two hold the same
  nodes and edges.
- In a run of the text set no node has run, since it has no sandbox, so a
  node's ``current_input`` and ``current_output`` are what the canvas says of
  a node that never ran: nothing feeds it, or it waits for input from the
  nodes wired into it, none of which ran either.

In a run of the visual set the dataflow has run and is open in a tab, so the
caller hands over each node's state as that tab holds it (*live*), and what
the person selected before asking (*selected*).
:func:`summarize_input` and :func:`summarize_output` say them in the canvas's
words (``nodeRuntimeSummary.ts``): ``nodeRuntimeSummary.cases.json`` holds the
cases both sides run.

Pure, as the rest of ``evaluation/`` is: it takes the dataflow as a value.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping

from utk_curio.backend.app.execution.run_plan import is_interaction_edge

#: What the canvas says of a node with no output (``nodeRuntimeSummary.ts``).
NEVER_EXECUTED = "never-executed"
#: The most characters of an artifact's id, and of an error's text, it says.
ARTIFACT_CHARS, ERROR_CHARS = 60, 240
CUT = "…"
#: What the canvas says of a node that received nothing, which no edge feeds.
NO_INPUT = "no upstream input"
#: What the canvas says of a node with no input yet that data edges feed:
#: it waits for input, wired from these nodes, and of each, that it has not
#: run (``WIRED_INPUT`` in ``nodeRuntimeSummary.ts``).
WAITING = "waiting for input"
WIRED_FROM = ": wired from "
FEEDER = "node "
NOT_RUN = ", which has not run"
FAILED = ", which failed"
RUNNING = ", which is running"
RAN = ", which ran"
BETWEEN = "; "
MORE = "and {n} more"
#: A node wired in names the widgets it declares, beside its type.
WIDGETS = "widgets "
#: Every word above, which the canvas's summary must write too.
WIRED_INPUT = (WAITING, WIRED_FROM, FEEDER, NOT_RUN, FAILED, RUNNING, RAN, BETWEEN, MORE, WIDGETS)
#: The most nodes it names before it counts the rest (``LISTED_SLOTS``).
LISTED = 6

#: The label each fragment starts with, as the canvas writes it.
NODE_ID = "Node ID: "
SUBTASK = "Subtask: "
TASK = "Task: "
NODE_CONTENT = "Node content: "
NODE_TYPE = "Node type: "
WORKFLOW = "Workflow: "
MISSION = "Mission: "
NODE_INTENT = "Node intent: "
TARGET_NODE = "Target node: "
CONNECTION = "Connection: the output of node "
CONNECTION_INTO = " into the input of node "
SELECTIONS = "Selections in the user's views: "
#: Every label above, which the canvas's composer must write too.
LABELS = (NODE_ID, SUBTASK, TASK, NODE_CONTENT, NODE_TYPE, WORKFLOW, MISSION,
          NODE_INTENT, TARGET_NODE, CONNECTION, CONNECTION_INTO, SELECTIONS)
#: The reads whose context is the dataflow's graph, which the run route adds
#: (``turns/canvas_context.py``), so a browser composes none of it.
GRAPH_READS = ("dataflowContext", "graphContext")


def _json(value) -> str:
    """*value* as ``JSON.stringify`` writes it: no spaces, no escaped non-ASCII."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _declared(value) -> str:
    return f" (declared: {value.strip()})" if isinstance(value, str) and value.strip() else ""


def _dataflow(spec: Mapping | None) -> Mapping:
    flow = (spec or {}).get("dataflow") if isinstance(spec, Mapping) else None
    return flow if isinstance(flow, Mapping) else {}


def _node(spec: Mapping | None, node_id: str | None) -> Mapping | None:
    if not node_id:
        return None
    return next((node for node in _dataflow(spec).get("nodes") or []
                 if isinstance(node, Mapping) and node.get("id") == node_id), None)


def _feeders(spec: Mapping | None, node_id) -> list[str]:
    """The nodes wired into *node_id* by data edges, once each in the edges'
    order (``feedersOf``): an interaction edge carries a selection, not data."""
    flow = _dataflow(spec)
    nodes = {node.get("id") for node in flow.get("nodes") or []
             if isinstance(node, Mapping) and isinstance(node.get("id"), str)}
    feeders: list[str] = []
    for edge in flow.get("edges") or []:
        if not isinstance(edge, Mapping) or edge.get("target") != node_id or is_interaction_edge(edge):
            continue
        source = edge.get("source")
        if isinstance(source, str) and source and source in nodes and source not in feeders:
            feeders.append(source)
    return feeders


def _widgets(node: Mapping) -> list[str]:
    """The names of the widgets *node* declares, which set what it hands on."""
    widgets = (node.get("metadata") or {}).get("widgets") if isinstance(node.get("metadata"), Mapping) else None
    return [w["name"] for w in widgets or [] if isinstance(w, Mapping) and isinstance(w.get("name"), str) and w["name"]]


def _cut(text: str, most: int) -> str:
    return text[:most] + CUT if len(text) > most else text


def _run_state(data: Mapping, stored) -> str:
    """Whether a node ran, as its output *data* and the output *stored* of it
    say (``runState``): what ``current_output`` reads, and what
    ``current_input`` says of each node wired into one with no input yet."""
    code = (data.get("output") or {}).get("code")
    if code == "error":
        return FAILED
    if code == "exec":
        return RUNNING
    return RAN if code == "success" or isinstance(stored, (Mapping, list)) else NOT_RUN


def _named_feeders(feeders: list) -> str:
    """The nodes wired into a node, each with whether it ran, the first few by
    name (``namedFeeders``)."""
    named = []
    for feeder in feeders[:LISTED]:
        kind, widgets = feeder.get("type"), feeder.get("widgets")
        kinds = ([kind] if kind else []) + ([WIDGETS + ", ".join(widgets)] if widgets else [])
        named.append(f"{FEEDER}{feeder['id']}" + (f" ({BETWEEN.join(kinds)})" if kinds else "")
                     + _run_state(feeder.get("data") or {}, feeder.get("storeOutput")))
    if len(feeders) > LISTED:
        named.append(MORE.replace("{n}", str(len(feeders) - LISTED)))
    return BETWEEN.join(named)


def _artifact(value: Mapping) -> str:
    found = next((value[key] for key in ("dataset", "path") if value.get(key) is not None), "")
    return _cut(found, ARTIFACT_CHARS) if isinstance(found, str) else ""


def _value(value) -> str:
    """One input value, whatever shape it arrived in (``summarizeValue``)."""
    if value is None or value == "":
        return "empty"
    if isinstance(value, str):
        return f"string ({len(value)} chars)"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        slots = "; ".join(f"[{at}] {_value(slot)}" for at, slot in enumerate(value[:LISTED]))
        return f"MULTIPLE ({len(value)} slots): {slots}"
    kind = value.get("dataType") if isinstance(value.get("dataType"), str) else ""
    artifact = _artifact(value)
    return (kind or "unknown type") + (f" from artifact {artifact}" if artifact else "")


def summarize_input(data: Mapping, feeders: list) -> str:
    """What a node received when it last ran, as the canvas says it of the
    node's *data* (its ``input``, and the type it declares, ``in``)
    (``summarizeNodeInput``): with none, whether it waits for input from its
    *feeders* or nothing feeds it; beside what it received, those that
    declare widgets, since those widgets set what arrived. Each feeder is its
    ``id``, its ``type``, the ``widgets`` it declares, its own ``data`` and
    the output stored of it (``storeOutput``)."""
    value, declared = data.get("input"), _declared(data.get("in"))
    if value is None or value == "":
        return f"{WAITING}{declared}{WIRED_FROM}{_named_feeders(feeders)}" if feeders else f"{NO_INPUT}{declared}"
    setters = [feeder for feeder in feeders if feeder.get("widgets")]
    return f"{_value(value)}{declared}" + (f"{WIRED_FROM}{_named_feeders(setters)}" if setters else "")


def summarize_output(data: Mapping, stored=None) -> str:
    """What a node made, or why it did not, as the canvas says it of the
    node's *data* (its ``output``, and the type it declares, ``out``) and the
    output *stored* of it (``summarizeNodeOutput``)."""
    output, declared = data.get("output") or {}, _declared(data.get("out"))
    state = _run_state(data, stored)
    if state == FAILED:
        said = output.get("content")
        return f"error: {_cut('unknown error' if said is None else str(said), ERROR_CHARS)}{declared}"
    if state in (RUNNING, NOT_RUN):
        return f"{'running' if state == RUNNING else NEVER_EXECUTED}{declared}"
    stored = stored if isinstance(stored, Mapping) else {}
    kept, artifact = stored.get("dataType") if isinstance(stored.get("dataType"), str) else "", _artifact(stored)
    said = "success (restored)"
    if output.get("code") == "success":
        said, kept = "success", output.get("dataType") or output.get("outputType") or kept
    return f"{said}: {kept or 'unknown type'}" + (f" artifact {artifact}" if artifact else "") + declared


def _runtime(spec: Mapping | None, node: Mapping, live: Mapping | None) -> dict:
    """What the canvas says *node* received and made, each node's state as a
    tab holds it in *live* (its ``input``, its ``output`` and the output
    ``stored`` of it), or that it never ran when no tab holds one."""
    def data(one: Mapping) -> dict:
        held = (live or {}).get(one.get("id")) or {}
        return {"input": held.get("input"), "output": held.get("output"), "in": one.get("in"), "out": one.get("out")}

    def stored(one_id):
        return ((live or {}).get(one_id) or {}).get("stored")

    feeders = []
    for feeder_id in _feeders(spec, node.get("id")):
        feeder = _node(spec, feeder_id) or {}
        kind = feeder.get("type")
        feeders.append({"id": feeder_id, "type": kind if isinstance(kind, str) else "", "widgets": _widgets(feeder),
                        "data": data(feeder), "storeOutput": stored(feeder_id)})
    return {"current_input": summarize_input(data(node), feeders),
            "current_output": summarize_output(data(node), stored(node.get("id")))}


def _target_id(target: Mapping | None, kind: str) -> str | None:
    if isinstance(target, Mapping) and target.get("kind") == kind:
        found = target.get("targetId")
        return str(found) if found else None
    return None


def fragment(read: str, target: Mapping | None, spec: Mapping | None, name: str, goal: str,
             live: Mapping | None = None, selected: Iterable = ()) -> str | None:
    """The line *read* adds to the context of an agent attached to *target*,
    or None when it adds none (``readFragment``)."""
    node_id = _target_id(target, "node")
    node = _node(spec, node_id)
    if read in GRAPH_READS:
        return None
    if read == "nodeId":
        return NODE_ID + node_id if node_id else None
    if read == "subtask":
        return SUBTASK + node["goal"] if node and node.get("goal") else None
    if read == "workflowGoal":
        return TASK + goal if goal else None
    if read == "connectionSide":
        edge_id = _target_id(target, "connection")
        edge = next((e for e in _dataflow(spec).get("edges") or []
                     if isinstance(e, Mapping) and edge_id and e.get("id") == edge_id), None)
        if not edge or not edge.get("source") or not edge.get("target"):
            return None
        return f"{CONNECTION}{edge['source']}{CONNECTION_INTO}{edge['target']}"
    if read == "nodeContext":
        if node is None:
            return None
        return _json({"id": node.get("id"), "type": node.get("type") or "", "content": node.get("content") or "",
                      **_runtime(spec, node, live)})
    if read in ("codeContext", "nodeContent"):
        return NODE_CONTENT + node["content"] if node and node.get("content") else None
    if read == "nodeType":
        return NODE_TYPE + node["type"] if node and node.get("type") else None
    if read == "mission":
        parts = [WORKFLOW + name if name else None, MISSION + goal if goal else None]
        lines = [part for part in parts if part]
        return "\n".join(lines) if lines else None
    if read == "nodeIntent":
        return NODE_INTENT + node["goal"] if node and node.get("goal") else None
    if read == "targetContext":
        # On a node, its snapshot; away from one, the dataflow's graph, which
        # the run route adds.
        if node is None:
            return None
        return TARGET_NODE + _json({"id": node.get("id"), "type": node.get("type") or "",
                                    "goal": node.get("goal") or "", "content": node.get("content") or "",
                                    **_runtime(spec, node, live)})
    if read == "externalSelection":
        return SELECTIONS + _json(list(selected)) if selected else None
    # installedTemplates (retired: the server lists the templates), and the
    # reads with no chat-time source: connectionSide off a connection,
    # keywords, currentTask, userMessage, catalog.
    return None


def compose(reads: Iterable[str], target: Mapping | None, spec: Mapping | None, *, name: str,
            goal: str, live: Mapping | None = None, selected: Iterable = ()) -> str | None:
    """The context a browser sends beside a message to an agent that
    declares *reads*, attached to *target* of the dataflow *spec* holds,
    whose canvas is named *name* with the goal *goal*; None when no read
    composes anything (``composeAgentRunContext``). *live* is each node's
    state as a tab holds it, None for a dataflow none of whose nodes ran, and
    *selected* what the person selected before asking. The dataflow's graph
    is the run route's to add."""
    lines = [fragment(str(read), target, spec, name, goal, live, selected) for read in reads or ()]
    found = [line for line in lines if line is not None]
    return "\n".join(found) if found else None
