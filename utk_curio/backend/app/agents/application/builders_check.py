"""The builders' check (``content.quality.evaluate``): what a builder's
hand-off of a node's code to the Evaluator's check is handed besides what
the builder wrote.

Before the check reads a word, Curio runs the node the hand-off is for once,
as it is, as a try of no values that keeps nothing, as the person who asked
(``dataflow_tries.for_a_check``): no run is written, and the widgets and the
saved outputs are as they were. The check is handed the node's context, its
goal and its code among it (``node_context``), and how the run went: each
step's end, the node's output described as ``node.output.read`` describes
one, each column's empty values counted, or why the node could not run. The
check asks for no tool: it judges what it is handed. A hand-off that names
no node is handed nothing more.
"""

from __future__ import annotations

import logging
from typing import Optional

from utk_curio.backend.app.agents.application import dataflow_tries
from utk_curio.backend.app.agents.domain import agent_text, node_context
from utk_curio.backend.app.collaboration import dataflow_docs

log = logging.getLogger(__name__)

#: The mode of the Evaluator a builder hands its code to.
CAPABILITY = "content.quality.evaluate"


def inputs(user_key: str, project_id: str, loop_ctx: dict, given: dict, node_id: Optional[str]) -> dict:
    """*given*, what a builder handed the check of *node_id*, a node of the
    dataflow *project_id* that *user_key* stores, with the node's context
    (``nodeContext``) and how a try of it went just now (``run``), both the
    runtime's whatever the builder wrote under them; *given* as it is for no
    node, or a node the dataflow does not hold."""
    if not node_id:
        return given
    spec = dataflow_docs.read(user_key, project_id)
    composed = node_context.compose_node_context(user_key, project_id, spec, node_id, reader=loop_ctx.get("asker"))
    if composed is None:
        return given
    try:
        run = dataflow_tries.for_a_check(user_key, project_id, loop_ctx, node_id)
    except Exception:  # noqa: BLE001 - a node that could not run is judged on its code, told why
        log.warning("The builders' check could not run node %s of %s", node_id, project_id, exc_info=True)
        run = {"notRun": agent_text.message("dataflow-try.not-now")}
    return {**given, "nodeContext": composed, "run": run}
