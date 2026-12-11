"""The dataflow's graph in a chat run's canvas context (memo dev/44).

A browser composes the reads an agent's manifest declares (``inputs.reads``)
from the canvas and sends them beside each message
(``composeAgentRunContext`` in ``src/services/agents/agentRunContext.ts``),
but the dataflow itself. For the reads that take it, ``graphContext``,
``dataflowContext`` and ``targetContext`` away from a node, the server adds
the graph here, the text dataflow.read answers with (``tools.dataflow_view``):
its nodes without their code, read from the dataflow as it is now, so a
node nobody saved yet is in it, and fitted to what the run context's bound
(``policy.CONTEXT_MAX_CHARS``) leaves after the lines the browser sent, or
left out whole, with a line that says so, when even what the fit never
sheds passes that room. An agent reads a node's code with node.read; a
node's own snapshot, which the browser sends for ``targetContext`` on a
node, keeps its code.

A tab opened before this sent the whole dataflow, code and all, as one line
labelled ``Current Trill:``; that line is left out, and the graph is sent in
its place. Which reads take the graph is the manifest's, never an agent id.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application.turns import policy as agents_policy
from utk_curio.backend.app.agents.domain import agent_text, builtin
from utk_curio.common import json_text

#: The reads whose context is the dataflow's graph on any target.
GRAPH_READS = ("graphContext", "dataflowContext")
#: The read whose context is the graph away from a node, and on a node that
#: node's own snapshot, which the browser composes.
TARGET_READ = "targetContext"
#: How the line a tab opened before this sent of the whole dataflow starts.
OLD_TAB_DATAFLOW = "Current Trill: "


def graph_frame() -> str:
    """The line that heads the graph in the context (``frames.md``)."""
    return agent_text.section(builtin.FRAMES_FILE, "dataflow-graph")


def takes_the_graph(reads: Iterable[str] | None, target: Mapping | None) -> bool:
    """Whether an agent that declares *reads*, attached to *target*, is
    told the dataflow's graph: for ``graphContext`` or ``dataflowContext``,
    and for ``targetContext`` unless *target* is a node, as the browser
    names one (a node target with an id)."""
    declared = {str(read) for read in reads or ()}
    if declared.intersection(GRAPH_READS):
        return True
    on_a_node = isinstance(target, Mapping) and target.get("kind") == "node" and bool(target.get("targetId"))
    return TARGET_READ in declared and not on_a_node


def _a_whole_dataflow(line: str) -> bool:
    """Whether *line* is a whole dataflow as a tab opened before this sent
    it: its label, then a Trill spec as one line of JSON."""
    if not line.startswith(OLD_TAB_DATAFLOW):
        return False
    try:
        sent = json_text.loads(line[len(OLD_TAB_DATAFLOW):])
    except ValueError:
        return False
    return isinstance(sent, dict) and "dataflow" in sent


def without_a_whole_dataflow(run_context: str | None) -> str | None:
    """*run_context* without the whole dataflow an older tab sends in it,
    or None when nothing else is left."""
    if not isinstance(run_context, str):
        return run_context
    lines = run_context.split("\n")
    kept = [line for line in lines if not _a_whole_dataflow(line)]
    if len(kept) == len(lines):
        return run_context
    left = "\n".join(kept)
    return left if left.strip() else None


def compose(user_key: str, project_id: str, manifest, target: Mapping | None,
            run_context: str | None) -> str | None:
    """The run context a chat's turn is framed with: the lines its browser
    sent (*run_context*), less a whole dataflow an old tab sends, then, for
    an agent whose reads take it (:func:`takes_the_graph`), the dataflow's
    graph under its frame line, fitted to the room the bound leaves after
    those lines. When even what the fit never sheds (the connections, the
    scenarios and what ran) passes that room, the graph is left out whole,
    and a line before those lines says so and that dataflow.read reads it:
    the bound, which cuts those lines when they pass it, keeps that line. So
    the context never cuts the graph's JSON. None when there is nothing to
    say."""
    sent = without_a_whole_dataflow(run_context)
    if manifest is None or not takes_the_graph(manifest.inputs_reads, target):
        return sent
    sent = agents_policy._bounded_context(sent)
    frame = graph_frame()
    room = agents_policy.CONTEXT_MAX_CHARS - len(frame) - 1 - (len(sent) + 1 if sent else 0)
    graph = tools.dataflow_view(user_key, project_id, bound=max(room, 0))
    if graph is None:
        return sent
    if len(graph) > room:
        # The fit shed all it can, and what is left passes the room.
        return "\n".join(part for part in (agent_text.message("turn.graph-left-out"), sent) if part)
    return "\n".join(part for part in (sent, frame, graph) if part)
