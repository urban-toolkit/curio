"""A Python node's raster that reaches a dashboard's map through an Autark node.

An Autark node that loads or computes hands on a Python node's raster by its
name: the output it was read from and its part there
(``adapters/node/autkHandOn.ts``). The map of a card below asks the server for
that raster, and says which output named it. :func:`of_a_card` finds it for
whoever opens the dashboard, or raises :class:`NotHandedOn`, which says why it
is not drawn: a card reads the output that names it, that output names it, and
the node that made it feeds the node that hands it on. The last of these alone
(:func:`feeding_a_node`) decides what a page may hand on itself, in the result
of a step it ran (``runs/viewer.keep_tab_result``). When the raster is gone, a
run of the dashboard makes it again, with the nodes that hand it on
(:func:`to_make_again`).

A raster is read as every other output of the dashboard is
(``output_reads.card_read``), for the account whose run made it.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import TYPE_CHECKING, Optional

from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts
from utk_curio.backend.app.projects import output_reads, services, visitor_copies
from utk_curio.backend.app.projects.repositories import NotFoundError
from utk_curio.common import shared_constants

if TYPE_CHECKING:
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

#: The code of a raster that nothing on the dataflow, or on a hosted guest's
#: own copy of it, holds any more: the nodes have to run again. The page that
#: is answered with it asks for that run (``useDashboardRun``).
GONE = shared_constants.read("dashboardRuns")["rasterGone"]

#: How many outputs' rasters this process remembers (:func:`_told`), and the
#: most one output names: one that names more names none.
REMEMBERED_OUTPUTS = 256
MOST_RASTERS = 1024


class NotHandedOn(Exception):
    """A raster that is not given: the answer's HTTP *status*, its *code*, and
    why, in words the page reads after "input_1 cannot be drawn: "."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def _not_found() -> NotHandedOn:
    return NotHandedOn(404, "not-found", "no card of this dashboard reads it")


def _closed(why: str) -> NotHandedOn:
    return NotHandedOn(404, "closed", why)


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------

def of_a_card(
    project_id: str, named_by: str, file_name: str, part: Optional[int], *, token: Optional[str],
) -> tuple[services.CardOutput, services.CardOutput]:
    """The output *named_by*, and the output *file_name* whose part *part* is
    the raster it names, on *project_id*'s dashboard as the visitor who asks
    sees it: *named_by* is one a card reads, for every page or for the page
    that follows its run with *token* (``services.card_output``), it names the
    raster there (:func:`rasters_named_by`), and the raster's node feeds its
    node (:func:`feeding_a_node`). Raises :class:`NotHandedOn` for anything
    else."""
    try:
        named = services.card_output(project_id, named_by, token=token)
    except NotFoundError:
        raise _not_found() from None
    if (file_name, part) not in rasters_named_by(named):
        raise _not_found()
    return named, feeding_a_node(project_id, named.node_id, file_name, token=token)


def feeding_a_node(project_id: str, node_id: str, file_name: str, *, token: Optional[str]) -> services.CardOutput:
    """The output *file_name* of a node whose rasters reach *node_id*
    (:func:`makers_above`), as *project_id*'s dashboard holds it for the
    visitor who asks: what a run of the dashboard kept, for every page or for
    the page that follows its run with *token* (``viewer.dashboard_output``),
    else one of the saved outputs it shows them. On a hosted guest's own copy
    a result of the dataflow counts only where the copy makes its node as the
    dataflow does (``viewer.made_as_saved``).

    Raises :class:`NotHandedOn`: ``closed`` for an output held here that is
    someone else's or whose node does not feed *node_id*, and with no node to
    make one above it; :data:`GONE` for one that is not held here, whatever
    other dataflow holds it."""
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.app.runs.service import RunError

    row = services._dashboard_row(project_id)
    try:
        shown = services.dashboard_as_shown(project_id)
    except NotFoundError:
        raise _not_found() from None
    makers = makers_above(shown["spec"], node_id, TemplateGrammars.for_account(_packages_of(project_id)))
    holding = shown.get("holding")
    try:
        entry = viewer.dashboard_output(project_id, file_name, token)
    except RunError:
        entry = None
    if entry is not None and holding is not None and entry.project_id == project_id and entry.node_id not in holding:
        entry = None
    if entry is not None:
        maker = entry.node_id
    else:
        maker = next((ref.get("node_id") for ref in shown["outputs"] if ref.get("filename") == file_name), None)
    if maker is None or maker not in makers:
        raise _why_not(project_id, file_name, held=maker is not None, makers=makers)
    return services.on_a_card(row, file_name, maker, entry)


def _packages_of(project_id: str) -> str:
    """The key of the store whose packages say what the nodes of
    *project_id*'s dashboard are, as the visitor who asks sees it
    (``services._page_row``)."""
    return services._owner_user_dir_key(services._page_row(project_id))


def _why_not(project_id: str, file_name: str, *, held: bool, makers: set) -> NotHandedOn:
    """Why *file_name* reaches no map through a node the nodes *makers* feed:
    closed when the visitor who asks reads it here (*held*), when a run of
    the dataflow, or of their own copy of it, kept it for someone else, or the
    dataflow saved it, and when nothing feeds the node; else gone."""
    from utk_curio.backend.app.runs import kept

    if not held:
        dataflows = [each for each in (visitor_copies.dashboard_copy(project_id), project_id) if each]
        elses = kept.held_entry(dataflows, file_name)
        if elses is not None and kept.made_with_a_key(elses):
            return _closed("the node that makes it needs a key")
        held = elses is not None or services.saved_output_of(project_id, file_name) is not None
    if held or not makers:
        return _closed("the node that made it no longer feeds this map")
    return NotHandedOn(404, GONE, "this dataflow no longer has it; the node that makes it has to run again")


def to_make_again(project_id: str, file_names) -> set:
    """The nodes a run of *project_id*'s dashboard makes again, though their
    outputs are saved, when its page names the outputs *file_names*. For each
    name that is a saved output of a node a card reads, as the visitor who
    asks sees the dashboard, and that names a raster which is :data:`GONE`:
    that node, and every Autark node the raster can come to it through, whose
    output names it too. None for any other name, for a raster that is still
    here or closed, and when the sandbox does not say what the output names."""
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    again: set = set()
    for file_name in file_names:
        try:
            output = services.card_output(project_id, file_name)
            rasters = {name for name, _part in rasters_named_by(output)} if output.entry is None else ()
            if any(_is_gone(project_id, output.node_id, name) for name in rasters):
                spec = services.dashboard_as_shown(project_id)["spec"]
                again |= _way_up(spec, output.node_id, TemplateGrammars.for_account(_packages_of(project_id)))[1]
        except (NotFoundError, NotHandedOn):
            continue  # no card reads it, or what it names is not known now
    return again


def _is_gone(project_id: str, node_id: str, file_name: str) -> bool:
    """Whether the raster *file_name*, which an output of *node_id* names, is
    :data:`GONE` for every page of *project_id*'s dashboard."""
    try:
        feeding_a_node(project_id, node_id, file_name, token=None)
    except NotHandedOn as why:
        return why.code == GONE
    return False


def makers_above(spec: dict, node_id: str, packages: "TemplateGrammars") -> set:
    """The nodes of *spec* whose rasters can reach *node_id*: the first node
    on each path up from it that does not hand on what reaches it
    (:func:`_way_up`)."""
    return _way_up(spec, node_id, packages)[0]


def _way_up(spec: dict, node_id: str, packages: "TemplateGrammars") -> tuple[set, set]:
    """The way up from *node_id* along the edges of *spec* that carry data
    (``run_plan.directed_edges``), through each Autark node and each node that
    shows what reaches it (``dashboard_payload.passes_through``), to the first
    other node on each path: those nodes, and the ones the way goes through,
    *node_id* among them."""
    from utk_curio.backend.app.execution.run_plan import directed_edges
    from utk_curio.backend.app.projects.dashboard_payload import _is_autark_node, passes_through

    dataflow = (spec or {}).get("dataflow") or {}
    nodes = {node["id"]: node for node in dataflow.get("nodes") or [] if node.get("id")}
    reads: dict = {}
    for edge in directed_edges(dataflow.get("edges") or []):
        source, target = edge.get("source"), edge.get("target")
        if isinstance(source, str) and isinstance(target, str) and source in nodes:
            reads.setdefault(target, []).append(source)
    makers: set = set()
    walked: set = set()
    left = [node_id]
    while left:
        reader = left.pop()
        if reader in walked:
            continue
        walked.add(reader)
        for source in reads.get(reader, ()):
            if _is_autark_node(nodes[source], packages) or passes_through(nodes[source], packages):
                left.append(source)
            else:
                makers.add(source)
    return makers, walked


# ---------------------------------------------------------------------------
# What an output names
# ---------------------------------------------------------------------------

def rasters_named_by(output: services.CardOutput) -> frozenset:
    """The Python nodes' rasters *output* names, each as ``(output, part)``,
    as the server holds *output* for its dashboard (``output_reads.card_read``).
    Raises :class:`NotHandedOn` (503) when the sandbox does not say."""
    read = output_reads.card_read(output)
    if output.entry is not None:
        return _told(output.file_name, read.session, None)
    try:
        file = os.stat(read.saved_path)
    except (OSError, TypeError):  # it went, or was saved again, since the dashboard's outputs were listed
        return frozenset()
    return _told(output.file_name, None, (read.saved_path, file.st_size, file.st_mtime_ns))


@lru_cache(maxsize=REMEMBERED_OUTPUTS)
def _told(file_name: str, session: Optional[str], saved: Optional[tuple]) -> frozenset:
    """What the sandbox tells of the rasters *file_name* names
    (``sandbox_artifacts.named_rasters``), remembered by the *session* a run
    kept it in, or by the path, the size and the time of its *saved* file. An
    answer that did not come is raised, so it is asked for again."""
    named = sandbox_artifacts.named_rasters(
        file_name, session_id=session or output_reads.read_alone(), saved_path=saved[0] if saved else None,
    )
    if named is None:
        raise NotHandedOn(503, "unavailable", "it cannot be read now; try again in a moment")
    if len(named) > MOST_RASTERS:
        raise _not_found()
    return frozenset(named)
