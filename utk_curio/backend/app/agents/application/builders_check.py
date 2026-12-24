"""The builders' check (``content.quality.evaluate``): what a hand-off of a
node's code to the Evaluator's check is handed besides what the agent that
handed it wrote.

The check is about one node: the one the hand-off names (``nodeId``), else
the node the agent that hands it off is attached to, unless the hand-off
carries code, content or a spec of its own (:data:`HANDED_CODE`): such a
hand-off that names no node is handed nothing more. The check is handed the
node's context, its goal and its code among it (``node_context``), read
from the dataflow as it is now, once.

A builder's hand-off, one whose agent's ``delegatesTo`` names the agent
that runs the check, is handed a run too (``run``,
``dataflow_tries.for_a_check``): Curio runs the node's own step once, as it
is, as a try of no values that keeps nothing, as the person who asked, on
what its inputs show on that person's canvas, so no node above it runs, and
hands the check how it went, cut as a chat's try is cut. It runs only the
code the check judges: code handed that is not the node's code on the
canvas runs nothing, and neither does a chart's or a map's spec, whose
inputs' columns the check is handed instead. Each reason the node did not
run is written for the check. Any other hand-off, such as a chat's that
reaches the check through the agents it may hand work to, is handed the
node's context alone. The check asks for no tool: it judges what it is
handed.

What the check is handed is decided before anything runs (:func:`decided`),
so the turn that hands it off can say, as it happens, which node the check
is about and that the node runs for it, and can stop while it runs
(``turn_loop``): the run is a try that the turn waits for, which its Stop
or its clock ends, the node's code in the sandbox with it
(``dataflow_tries.TryRun``).
"""

from __future__ import annotations

import json
import logging
from typing import Callable, Optional

from utk_curio.backend.app.agents.application import dataflow_tries
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import agent_text, node_context
from utk_curio.backend.app.collaboration import dataflow_docs

log = logging.getLogger(__name__)

#: The mode of the Evaluator a builder hands its code to.
CAPABILITY = "content.quality.evaluate"
#: The keys of a hand-off that carry the code the check judges.
HANDED_CODE = ("code", "content", "spec")


class Check:
    """A builders' check, decided (:func:`decided`): what it is handed but
    its run (*enriched*), the node it is about and that node's name on the
    canvas (*title*), and its run (*run*): None when it is handed none, why
    not (``{"notRun": ...}``) when Curio does not run the node, else the
    try that runs it, not yet started (``dataflow_tries.TryRun``)."""

    def __init__(self, enriched: dict, node_id: Optional[str] = None, title: Optional[str] = None, run=None):
        self.enriched = enriched
        self.node_id = node_id
        self.title = title
        self.run = run
        # How the run went, once it ended (_ran).
        self._result: Optional[dict] = None

    def _trying(self) -> bool:
        return isinstance(self.run, dataflow_tries.TryRun)

    def start(self, stopping: Callable[[], bool]) -> bool:
        """Start the node's run: True once it runs, False when there is none
        to run or it did not start, which the check is then told
        (:meth:`handed`)."""
        if not self._trying():
            return False
        try:
            return self.run.start(stopping)
        except Exception:  # noqa: BLE001 - a node that could not run is judged on its code, told why
            log.warning("The builders' check could not start its run of node %s", self.node_id, exc_info=True)
            self.run = {"notRun": agent_text.message("builders-check.server-error")}
            return False

    @property
    def started_at(self) -> Optional[float]:
        """When the node's run started, by the wall clock."""
        return self.run.started_at if self._trying() else None

    def duration_ms(self) -> int:
        """How long the node's run ran, until now while it runs."""
        return self.run.duration_ms() if self._trying() else 0

    def wait(self, stopping: Callable[[], bool]) -> bool:
        """Wait for the node's run to end: False as soon as *stopping* says
        the turn stops first, the run then stopped with it
        (``dataflow_tries.TryRun.wait``)."""
        return self.run.wait(stopping) if self._trying() else True

    def outcome(self) -> str:
        """How the node's run ended, once it did: ``ran`` when the node's step
        ran, else ``failed``."""
        entries = self._ran().get("nodes")
        ran = isinstance(entries, list) and entries and all(entry.get("status") == "ran" for entry in entries)
        return "ran" if ran else "failed"

    def handed(self) -> dict:
        """What the check is handed, once the node's run ended: *enriched*,
        with how the run went (``run``), both the runtime's whatever the
        hand-off wrote under them, when the check is handed one."""
        if self.run is None:
            return self.enriched
        return {**self.enriched, "run": _cut(self._ran())}

    def _ran(self) -> dict:
        """How the node's run went, as the check is told it: its answer, or
        why it did not run."""
        if self._result is not None:
            return self._result
        run = self.run
        if not self._trying():
            self._result = run if isinstance(run, dict) else {}
        elif run.refused is not None and run.refused.status == 429:
            self._result = {"notRun": agent_text.message("builders-check.busy")}
        elif run.refused is not None:
            self._result = {"notRun": agent_text.message("builders-check.server-error")}
        else:
            try:
                self._result = run.outcome()
            except Exception:  # noqa: BLE001 - a node that could not run is judged on its code, told why
                log.warning("The builders' check could not run node %s", self.node_id, exc_info=True)
                self._result = {"notRun": agent_text.message("builders-check.server-error")}
        return self._result


def decided(user_key: str, project_id: str, loop_ctx: dict, given: dict, node_id: Optional[str]) -> Check:
    """What the check of *node_id*, a node of the dataflow *project_id* that
    *user_key* stores, is handed for *given*, what an agent handed it,
    decided before anything runs: the node's context (``nodeContext``) and,
    for a builder's hand-off (:func:`_a_builders`), the run of the node it
    is handed once that run ends (``dataflow_tries.for_a_check``), with the
    node's name on the canvas. *given* as it is for no node, a node the
    dataflow does not hold, or code handed with no node named."""
    names_it = isinstance(given.get("nodeId"), str) and bool(given["nodeId"])
    if not node_id or (not names_it and _handed(given)):
        return Check(given)
    spec = dataflow_docs.read(user_key, project_id)
    composed = node_context.compose_node_context(user_key, project_id, spec, node_id, reader=loop_ctx.get("asker"))
    if composed is None:
        return Check(given)
    enriched = {**given, "nodeContext": composed}
    title = _title_of(user_key, project_id, spec, node_id)
    if not _a_builders(user_key, loop_ctx):
        return Check(enriched, node_id, title)
    own_code = all(_same_code(code, _content_of(spec, node_id)) for code in _handed(given))
    try:
        run = dataflow_tries.for_a_check(user_key, project_id, loop_ctx, node_id, spec, own_code=own_code)
    except Exception:  # noqa: BLE001 - a node that could not run is judged on its code, told why
        log.warning("The builders' check could not run node %s of %s", node_id, project_id, exc_info=True)
        run = {"notRun": agent_text.message("builders-check.server-error")}
    return Check(enriched, node_id, title, run)


def inputs(user_key: str, project_id: str, loop_ctx: dict, given: dict, node_id: Optional[str]) -> dict:
    """*given*, what an agent handed the check of *node_id*, a node of the
    dataflow *project_id* that *user_key* stores, with the node's context
    (``nodeContext``) and, for a builder's hand-off (:func:`_a_builders`),
    how a try of the node went just now (``run``), run here to its end, both
    the runtime's whatever the hand-off wrote under them (:func:`decided`).
    *given* as it is for no node, a node the dataflow does not hold, or code
    handed with no node named."""
    stopping = loop_ctx.get("stopping") or _never
    check = decided(user_key, project_id, loop_ctx, given, node_id)
    check.start(stopping)
    if not check.wait(stopping):
        # The run was stopped, and its steps end now.
        check.wait(_never)
    return check.handed()


def _never() -> bool:
    return False


def _title_of(user_key: str, project_id: str, spec: dict, node_id: str) -> str:
    """The name of *node_id*, a node of *spec*, as a run names its step: its
    title, else its template's label (``run_engine.node_label``)."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_engine import node_label

    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((one for one in nodes if isinstance(one, dict) and one.get("id") == node_id), {"id": node_id})
    return node_label(node, template_labels(user_key, project_id))


def _a_builders(user_key: str, loop_ctx: dict) -> bool:
    """Whether the agent whose run hands the check over is a builder: its
    manifest's ``delegatesTo`` names an agent that runs the check
    (``delegation.delegate_name``), as the Node Builder's and the Dataflow
    Builder's do. A chat that reaches the check only through the agents it
    may hand any work to is none."""
    parent = loop_ctx.get("manifest")
    return parent is not None and delegation.delegate_name(user_key, parent, CAPABILITY) is not None


def _handed(given: dict) -> list:
    """The code, content or spec *given* carries (:data:`HANDED_CODE`), each
    one given."""
    return [given[key] for key in HANDED_CODE
            if isinstance(given.get(key), (dict, list)) or (isinstance(given.get(key), str) and given[key].strip())]


def _content_of(spec: dict, node_id: str) -> str:
    """The code of *node_id* on the canvas, whole, as *spec* holds it: the
    node's context holds only its start when it is long."""
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((one for one in nodes if isinstance(one, dict) and one.get("id") == node_id), {})
    return str(node.get("content") or "")


def _same_code(handed, current) -> bool:
    """Whether *handed*, code, content or a spec a hand-off carries, is the
    node's code on the canvas, *current*: the same text but for the spaces
    around it, or the same JSON."""
    current = current if isinstance(current, str) else ""
    if isinstance(handed, str) and handed.strip() == current.strip():
        return True
    try:
        mine = json.loads(handed) if isinstance(handed, str) else handed
        return mine == json.loads(current)
    except ValueError:
        return False


def _cut(run: dict):
    """*run* as the check is handed it: whole when its JSON is within what a
    chat's try answers, else that JSON cut as a chat's try is cut
    (``tools._truncate``)."""
    text = json.dumps(run, ensure_ascii=False)
    cut = tools._truncate(text)
    return run if cut == text else cut
