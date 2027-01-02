"""The tables that feed a map or a plot, by every name its document can call them.

Solve holds an Autark document against them before it calls its node solved
(``document_validation``). Where the documents above the node say them all, they
are read there (``autk_spec_kind.tables_arriving``). Below a step that runs code
only its output says them: the step ran, so its output is stored, and the page's
own code, run in Node (``common/autk_data_compiler.tables_fed``), says what a
document can call each table. Nothing here reads what an output holds or names
a table.

When one thing that feeds the node is not known, none is, and the document is
held against nothing: a step that has not run, or that something changed since;
an output that is gone, too large, or another member's; an Autark step that
computes on what a step's code made; no Node, or a page built before this.
"""

from __future__ import annotations

import contextlib

from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.domain import upstream_schema
from utk_curio.backend.app.execution import autk_spec_kind
from utk_curio.backend.app.execution import run_plan
from utk_curio.backend.app.execution import run_text
from utk_curio.backend.app.execution import runner
from utk_curio.backend.app.execution import runtime_journal
from utk_curio.backend.app.execution import workflow_spec
from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
from utk_curio.common import autk_data_compiler

#: The most bytes read of an output with one row of each of its tables, whose
#: shapes can be large: nine frames of a city's areas are past what a summary
#: of an input reads (``runner.ARTIFACT_PREVIEW_MAX_BYTES``).
MAX_BYTES = 8_000_000


def arriving(loop) -> autk_spec_kind.Arriving | None:
    """The tables that arrive at the node of *loop*
    (``verified_loop.VerifiedRounds``), or None when one is not known. Those a
    refusal tells hold none of the saved keys of whoever asked."""
    def is_autark(node) -> bool:
        return loop._holds_autark(node.raw_type)

    graph = workflow_spec.parse_workflow_dict(loop.spec or {}, templates=loop.loop_templates)
    above = _Above(loop, graph, is_autark)
    feeds = above.feeds(loop.node_id, ())
    if feeds is None:
        return None
    if not above.outputs:
        return autk_spec_kind.tables_arriving(graph, loop.node_id, is_autark)
    found = autk_data_compiler.tables_fed(feeds, above.outputs)
    keys = agents_grounding._saved_key_values(
        agents_grounding._keys_of(loop.grounding_base, loop.user_key, loop.acting_user))
    return autk_spec_kind.Arriving(
        tables=[(table["workspace"], str(upstream_schema._kept(table["names"][0], keys, cut=False)))
                for table in found["tables"]],
        names={(table["workspace"], name) for table in found["tables"] for name in table["names"]},
        numbered=above.all_ran, kinds=tuple(found["kinds"]),
    )


class _Above:
    """What feeds the nodes of *graph*, the dataflow of *loop*, as the page's
    code takes it (``Feed`` in ``utils/tablesFed.ts``). *outputs* holds each
    stored output a feed names, as the sandbox answers it, its tables cut to
    one row: a Data Pool counts a table with no rows otherwise. *all_ran* says
    whether every feed is a stored output: what an Autark node's document says
    it hands on, a run may have left a table out of."""

    def __init__(self, loop, graph, is_autark):
        self.loop, self.graph, self.is_autark = loop, graph, is_autark
        self.nodes = {node.id: node for node in graph.nodes}
        self.saved = {node.get("id"): node for node in ((loop.spec or {}).get("dataflow") or {}).get("nodes") or []
                      if isinstance(node, dict)}
        self.packages = TemplateGrammars.for_account(loop.user_key)
        self.outputs: dict = {}
        self.all_ran = True

    def feeds(self, node_id: str, below: tuple) -> list | None:
        """What feeds each circle of *node_id*, in their order, or None when
        that of one is not known. *below* are the nodes it feeds in turn."""
        found, reached = [], (*below, node_id)
        for source in self.graph.upstream_nodes(node_id):
            feed = None if source in reached else self._handed_on(source, reached)
            if feed is None:
                return None
            found.append(feed)
        return found or None

    def _handed_on(self, node_id: str, below: tuple) -> dict | None:
        node, saved = self.nodes.get(node_id), self.saved.get(node_id) or {}
        role = run_plan.node_role(saved, self.loop.loop_templates, self.packages) if node is not None else None
        if role == "forward":
            fed = self.feeds(node_id, below)
            return fed and {"pool" if run_plan.is_data_pool(saved, self.packages) else "view": fed}
        if role is not None and self.is_autark(node):
            self.all_ran = False
            tables = autk_spec_kind.tables_handed_on(self.graph, node_id, self.is_autark, below)
            return None if tables is None else {"tables": [
                {"workspace": workspace, "name": name} for workspace, name in autk_spec_kind.in_order(tables)]}
        return self._output_of(node) if role == "run" else None

    def _output_of(self, node) -> dict | None:
        """The stored output of *node*, which runs code, as it makes it now:
        this Solve's run's of it, the last run's a check made of it, or the one
        the canvas of whoever asked shows."""
        loop = self.loop
        said = run_text.RunText(loop.acting_user, store_key=loop.user_key, dataflow_id=loop.project_id)
        ref = (loop._round_prior_outputs() or {}).get(node.id) or runtime_journal.output_now(
            loop.user_key, loop.project_id, self.graph, node.id, may_read=said.may_read)
        if ref:
            account, owners = runner.run_account(loop.user_key, loop.project_id, loop.acting_user)
            held = runner.load_artifact_preview(
                ref["path"], max_rows=1, max_bytes=MAX_BYTES, account=account, owners=owners)
        else:
            ref, held = self._shown(node.id)
        if not ref or held is None:
            return None
        self.outputs[ref["path"]] = held
        return {"path": ref["path"], "dataType": ref.get("dataType") or ""}

    def _shown(self, node_id: str) -> tuple[dict | None, dict | None]:
        """The result of *node_id* the canvas of whoever asked shows, unless
        something changed since, and what it holds. It is in the account whose
        run made it, and read as the canvas reads it."""
        from utk_curio.backend.app.projects import output_reads

        loop, asker = self.loop, self.loop.acting_user
        if asker is None:
            return None, None
        with loop.lookups or contextlib.nullcontext():
            shown = output_reads.node_output(asker, loop.user_key, loop.project_id, loop.spec, node_id)
            ref = shown.ref or {}
            if not isinstance(ref.get("path"), str) or not ref["path"]:
                return None, None
            read = output_reads.output_read(asker, shown.dataflow, ref["path"], sign_in=None)
            account = output_reads.reader_account(asker, shown.dataflow, read)
        try:
            return ref, output_reads.first_rows(read, 1, MAX_BYTES, account=account)
        except output_reads.OutputTooLarge:
            return None, None
