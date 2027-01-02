"""A dashboard viewer's runs: a visitor changes a pinned control and the
dataflow runs again on the server, which never changes the dataflow or its
owner's Data Catalog.

Anyone who can open the dashboard starts one: the page needs no sign-in. What
a viewer may change is what the pins put on the page (:func:`dashboard_controls`):
every widget of a pinned node, except the kinds ``contracts/dashboardRuns.json``
keeps read-only, a text or a file, whose free value could name another of the
owner's datasets or files.
Each value is checked as the Widgets tab checks it (``check_widget_value``).
A menu (``code_references.is_menu``) lists what another node hands on, so its
pick is any short text here, and its own step looks it up in the list this run
made, before the node's code runs (``run_engine.picked_values``). So a change
of one menu is not refused for another's old pick, and no text of a visitor's
reaches the code unless it is in the list. Below what the visitor's page made
(``browserOutputs``), whose list the page could write, only the saved pick is
looked up.

What runs: the saved dataflow with the values laid over it in memory, planned
as a server run plans one (``run_engine.plan_run``). Its targets are the nodes
whose outputs the tiles read (``dashboard_source_node_ids``) that the change
reaches, or that have no saved output; the owner's saved outputs stand in for
every node the change does not reach, but one the page needs and cannot read
(:func:`_plan_for_the_page`), and one the page asks for again whose raster the
dataflow no longer has (``projects/handed_on_rasters.to_make_again``). Each
step runs in the owner's store as Play runs it there (``node_exec``), with no
connection key: a node whose code reads one stops and says so. Nothing it
makes is installed, recorded or journaled, and the saved spec is never
written.

What is kept: each step's output, under a key of what made it, as viewers
made it (``runs/kept.py``: ``step_key``, ``keep``), so a visitor who opens
the page or picks values someone ran before gets the outputs at once, and a
request for a run already going joins it. The files a step derives from a
collection's files (an overlay, a video's frame) are kept with its output, in
a folder of the step's own in the owner's media folder, as every run's are
(``media_dirs.derived_root``), whose name the URLs of its rows carry, and
on a hosted guest's own copy's or new dataflow's dashboard, which serves them
alone, in their own folder there. Their bytes
count in the output's size, toward the dashboard's budget. A step that reads
an earlier step's output keeps naming that step's folder
(``kept.folders_named_by``), since its rows may hand on the files there.
Kept outputs go after their time or past their budget, with their artifacts,
and a folder goes once no kept output names it, by the sweep ``kept.py``
describes; a run sweeps at its end, and at the first start after a restart.

A hosted guest's dashboard of a dataflow every guest opens, one of Curio's, is
their own copy's once they have one (``projects/visitor_copies.py``,
``dashboard_copy``): a run of it plans the copy, the dataflow's saved outputs
standing in only for the nodes the copy makes as the dataflow does
(:func:`made_as_saved`); its steps run in the store of the guests' account,
which owns the copy, and never as the owner of the dataflow it copies, who
wrote none of the guest's code; they read the guest's own datasets, as the
guest's plays do, the request's sign-in served on their threads, and run as
hosted guests' runs do (``exec_collections.visitors_run``); and what it
keeps is kept on the copy, which no other visitor's dashboard reads. Its page
names the copy, made or not yet, as the guest's canvas does
(``dashboard_copy_id``), and from the guest's first visit its runs are a
dashboard of their own, the copy's (``dashboard:<copy id>``), which joins and
waits on no other visitor's runs: while the guest has no copy they run the
dataflow and keep on it, as anyone's run of it does. A step of the copy whose
key there holds nothing uses what the dataflow holds under the key the step has
there, where it is (``kept.copied_dataflow``).

A step only a browser runs (an Autark compute node, or an Autark map or plot
that also loads data or runs a pass) is the page's. The run ends asking for it
(``needs_canvas``), as a canvas's run on the server does, or ends ``succeeded``
when only a tile reads it; either way the page runs the node and sends what it
made (:func:`keep_tab_result`), and its next start, with the same token, runs
the steps below on that (``browserOutputs``), or nothing, when the step was a
tile's own. The server cannot check what a browser sends, so that output and
every one made from it are kept for that page alone, for
``kept.TAB_OWN_HOURS``.

An agent's try of the dashboard's controls (:class:`Try`, ``dashboard.try``)
is a viewer's run of the values the agent picks that keeps nothing: it reuses
what viewers' runs kept, reads each output a tile draws for the agent as its
step makes it, under that step's own session, and forgets what its steps made
at its end. Its key is its own, so it joins no run and none joins it; it
counts for the agent's person rather than an address, and every hosted
guest's tries together count too (:data:`GUEST_TRIES_PER_MINUTE`).

Limits, constants as a server run's are: a budget per visitor address and
overall (``common/address_limiter.py``) of the runs of values a visitor tries
(opening the page costs nothing, nor does the one start that goes on from the
steps a run left to its page), a few live runs per dashboard, and at most half
the sandbox's isolated pool running a viewer's node at once, so viewers never
take every slot from signed-in users. The map tiles a step's code asks for come
before the step takes its slot, so one that waits for a download holds none
(``node_exec.with_its_tiles``). In a start of several backend processes
the budget per address, the overall one and the slots hold across them all
(``common/shared_budgets.py``), since a visitor's dashboards and every viewer's
steps reach several processes and one pool. A dashboard's live runs are the
process's that owns the dataflow its page names alone: its dataflow's, or for
a hosted guest, the guest's own copy's, made or not yet. No other process
starts one (``owner_guard``).
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import secrets
import threading
import time
import uuid
from functools import lru_cache
from typing import Callable, Iterator, Optional

from utk_curio.backend import config
from utk_curio.backend.app.common import shared_budgets
from utk_curio.backend.app.common.address_limiter import AddressLimiter
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.common.job_registry import JobRefused, JobRegistry
from utk_curio.backend.app.execution import run_starter
from utk_curio.backend.app.execution.run_stop import RunStop
from utk_curio.backend.app.execution.sandbox_client import SANDBOX_STORE_TIMEOUT, sandbox_request
from utk_curio.backend.app.runs import jobs
from utk_curio.backend.app.runs.kept import (
    call_key,
    canonical,
    copied_dataflow,
    datasets_read,
    digest,
    folders_named_by,
    forget_sessions,
    forget_unkept,
    keep,
    kept_reply,
    kept_session,
    packages_fingerprint,
    prune_quietly,
    readable_output,
    step_call,
)
from utk_curio.backend.app.runs.service import RunError
from utk_curio.backend.extensions import db
from utk_curio.common import shared_constants
from utk_curio.common.exec_pool import exec_parallelism
from utk_curio.common.kept_sessions import new_session_id

log = logging.getLogger(__name__)

#: Runs one dashboard may have going at once.
MAX_LIVE_RUNS_PER_DASHBOARD = 2
#: Runs a minute from one visitor address, and from all of them.
RUNS_PER_ADDRESS_PER_MINUTE = 10
RUNS_PER_MINUTE = 120
#: A finished run stays followable this long.
FINISHED_TTL_SECONDS = 15 * 60
MAX_EVENTS_PER_RUN = 5000
#: The most a page's result of a step only a browser runs may weigh.
MAX_TAB_RESULT_BYTES = 64 * 1024 ** 2
#: The shapes that result comes in, as an Autark node hands on its layers: one
#: layer, of rows (``geodataframe``) or of cells (``raster``), or several
#: (``outputs``).
TAB_RESULT_KINDS = frozenset({"geodataframe", "outputs", "raster"})

NO_KEYS_MESSAGE = (
    "This node reads an API key (curio_secret), and a run a dashboard's viewer "
    "starts uses none. Open the dataflow to run it."
)

_CONTRACT = shared_constants.read("dashboardRuns")
#: The widget kinds a viewer never changes, though their node is pinned.
READ_ONLY_WIDGET_KINDS = frozenset(_CONTRACT["readOnlyWidgetKinds"])
#: The header a tab sends its run's token in.
RUN_TOKEN_HEADER = _CONTRACT["runTokenHeader"]
#: The code of a start's refusal when its page was opened under another
#: sign-in, by which the page loads itself again.
OPENED_AS_ANOTHER = _CONTRACT["openedAsAnother"]

REGISTRY = JobRegistry(
    name="dashboard-run",
    kinds=("dashboard",),
    # A run's "user" is its dashboard: the cap is per dashboard.
    max_active_per_user=MAX_LIVE_RUNS_PER_DASHBOARD,
    finished_ttl_seconds=FINISHED_TTL_SECONDS,
    max_events=MAX_EVENTS_PER_RUN,
    busy_message="This dashboard already runs these values.",
    cap_message=(
        f"At most {MAX_LIVE_RUNS_PER_DASHBOARD} runs go at once on this dashboard; "
        "try again in a moment."
    ),
)

_LIMITER = AddressLimiter(RUNS_PER_ADDRESS_PER_MINUTE, RUNS_PER_MINUTE, shared="viewer-runs")
#: Tries a minute every hosted guest's agents make together (:class:`Try`):
#: four people's, as every hosted guest's Solves together count as four
#: people's (``agent_jobs.MAX_ACTIVE_GUEST_JOBS``).
GUEST_TRIES_PER_MINUTE = 4 * RUNS_PER_ADDRESS_PER_MINUTE
_GUEST_TRIES = AddressLimiter(GUEST_TRIES_PER_MINUTE, GUEST_TRIES_PER_MINUTE, shared="viewer-guest-tries")

#: Nodes a viewer's runs may have running at once, across the server.
STEP_SLOTS = max(1, exec_parallelism() // 2)
_SLOTS = shared_budgets.Semaphore("viewer-steps", STEP_SLOTS)

_RUNS_LOCK = threading.Lock()
#: ``{run id: {"projectId", "token", "browserSteps"}}`` of the runs this
#: process holds: the steps a run leaves to the page are its browser steps.
_RUNS: dict[str, dict] = {}
_pruned_since_start = threading.Event()


def reset() -> None:
    """Test seam: drop every live run, the address budgets and the boot sweep."""
    REGISTRY.reset()
    _LIMITER.reset()
    _GUEST_TRIES.reset()
    with _RUNS_LOCK:
        _RUNS.clear()
    _pruned_since_start.clear()


# ---------------------------------------------------------------------------
# What a viewer may change
# ---------------------------------------------------------------------------

def dashboard_controls(spec: dict) -> dict:
    """``{(node id, widget name): widget}``: the controls the pins put on the
    page that a viewer may change. Every widget of a pinned node but the
    read-only kinds."""
    from utk_curio.backend.app.projects.dashboard_payload import is_pinned

    controls: dict = {}
    for node in ((spec or {}).get("dataflow") or {}).get("nodes") or []:
        if not isinstance(node, dict) or not node.get("id") or not is_pinned(node):
            continue
        widgets = (node.get("metadata") or {}).get("widgets") or []
        for widget in widgets if isinstance(widgets, list) else []:
            if not isinstance(widget, dict) or not isinstance(widget.get("name"), str):
                continue
            if widget.get("type") in READ_ONLY_WIDGET_KINDS:
                continue
            controls[(node["id"], widget["name"])] = widget
    return controls


def _check_values(controls: dict, values) -> list[str]:
    """What is wrong with *values* (``{nodeId: {widget: value}}``), one line
    each; empty when every value names a control and suits it."""
    from utk_curio.backend.app.execution.code_references import check_widget_value

    if not isinstance(values, dict):
        return ["'values' must map node ids to their widgets' values."]
    problems = []
    for node_id, by_name in values.items():
        if not isinstance(by_name, dict):
            problems.append(f"The values of {node_id} must name each widget and its value.")
            continue
        for name, value in by_name.items():
            widget = controls.get((node_id, name))
            if widget is None:
                problems.append(f"{name} on {node_id} is not a control this dashboard lets a viewer change.")
                continue
            problem = check_widget_value(widget, value)
            if problem:
                problems.append(f"{widget.get('label') or name}: {problem}")
    return problems


def _with_values(spec: dict, values: dict) -> dict:
    """A copy of *spec* with each control set to its value. The saved spec is
    never touched."""
    overlaid = copy.deepcopy(spec)
    for node in (overlaid.get("dataflow") or {}).get("nodes") or []:
        chosen = values.get(node.get("id")) if isinstance(node, dict) else None
        if not chosen:
            continue
        for widget in (node.get("metadata") or {}).get("widgets") or []:
            if isinstance(widget, dict) and widget.get("name") in chosen:
                widget["value"] = chosen[widget["name"]]
    return overlaid


def _control_values(controls: dict) -> dict:
    """``{"node/widget": value}`` of every control as it stands."""
    from utk_curio.backend.app.execution.code_references import effective_value

    return {f"{node_id}/{name}": effective_value(widget) for (node_id, name), widget in controls.items()}


def _menus_picked_in(controls: dict, values: dict) -> frozenset:
    """The nodes with a menu that *values* gives another pick than the saved one."""
    from utk_curio.backend.app.execution.code_references import effective_value, is_menu

    return frozenset(
        node_id for (node_id, name), widget in controls.items()
        if is_menu(widget) and name in (values.get(node_id) or {}) and values[node_id][name] != effective_value(widget)
    )


# ---------------------------------------------------------------------------
# What the change reaches
# ---------------------------------------------------------------------------

def _resolved_code(parsed, node, packages=None) -> Optional[str]:
    """A node's code as a run sends it, its widgets written in; None for a
    node with no code. *packages* (a ``TemplateGrammars``, the account's)
    tells an Autark node of a package of the account's own, whose document
    is its code as any grammar node's is."""
    from utk_curio.backend.app.execution.code_references import CodeReferenceError
    from utk_curio.backend.app.projects.dashboard_payload import _is_autark_node

    if node.category == "grammar":
        language = "json"
    elif node.category == "code":
        language = "javascript" if node.engine == "javascript" else "python"
    elif packages is not None and _is_autark_node({"type": node.raw_type}, packages):
        language = "json"
    else:
        return None
    try:
        return parsed.node_code(node, language, node.content or "")
    except CodeReferenceError:
        return None


def _reached(saved_parsed, overlaid_parsed, packages=None) -> set:
    """The nodes the values change: those whose code a run sends differs
    (:func:`_resolved_code`, with *packages*), and every node below them."""
    saved_nodes = {node.id: node for node in saved_parsed.nodes}
    changed = set()
    for node in overlaid_parsed.nodes:
        before = saved_nodes.get(node.id)
        if before is None:
            continue
        if _resolved_code(overlaid_parsed, node, packages) != _resolved_code(saved_parsed, before, packages):
            changed.add(node.id)
    return _with_below(overlaid_parsed, changed)


def _with_below(parsed, nodes) -> set:
    """*nodes*, and every node of *parsed* below one of them."""
    below: dict = {}
    for node in parsed.nodes:
        for upstream in parsed.upstream_nodes(node.id):
            below.setdefault(upstream, set()).add(node.id)
    reached, frontier = set(nodes), list(nodes)
    while frontier:
        for child in below.get(frontier.pop(), ()):
            if child not in reached:
                reached.add(child)
                frontier.append(child)
    return reached


def _made_by(parsed, node, packages=None) -> str:
    """What makes *node*'s output in *parsed*, as one text: its type, its code
    as written and as a run sends it (its widgets written in, :func:`_resolved_code`
    with *packages*), its widgets, and the nodes it reads, by circle."""
    return canonical([
        node.raw_type, node.content, _resolved_code(parsed, node, packages), node.widgets,
        parsed.upstream_nodes(node.id), parsed.input_slots(node.id),
    ])


def made_as_saved(user_key: str, project_id: str, spec: dict, copy_spec: dict) -> set:
    """The nodes of *copy_spec*, a hosted guest's own copy of the dataflow
    *project_id* (``projects/visitor_copies.py``), whose saved output the
    dataflow's still is: each node the copy makes as *spec*, the dataflow,
    makes it (:func:`_made_by`), and every node above it does too. A node the
    copy changed or added, and every node below one, is not among them: the
    copy's dashboard runs it on the copy, rather than show what the dataflow's
    code made. Empty when either cannot be read as a dataflow."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    try:
        templates = roster_templates(user_key, project_id)
        labels = template_labels(user_key, project_id)
        packages = TemplateGrammars.for_account(user_key)
        saved = parse_workflow_dict(spec, templates=templates, labels=labels)
        copied = parse_workflow_dict(copy_spec, templates=templates, labels=labels)
        before = {node.id: node for node in saved.nodes}
        changed = {
            node.id for node in copied.nodes
            if node.id not in before
            or _made_by(copied, node, packages) != _made_by(saved, before[node.id], packages)
        }
        return {node.id for node in copied.nodes} - _with_below(copied, changed)
    except Exception:  # noqa: BLE001 - no saved output stands in then: the copy's dashboard runs what it shows
        log.warning("could not compare a hosted guest's copy with dataflow %s", project_id, exc_info=True)
        return set()


# ---------------------------------------------------------------------------
# An agent's try: a viewer's run that keeps nothing
# ---------------------------------------------------------------------------

class Try:
    """An agent's try of the dashboard's controls (``dashboard.try``,
    ``agents/application/dashboard_tries.py``): a viewer's run of the values
    the agent picks that keeps nothing, joins no run and is joined by none.

    *counted_as* is whom its run counts for, as an agent's jobs count
    (``agent_jobs.counted_as``): a person, a hosted guest's visitor counting
    as one, with *guest* true for a hosted guest, whose tries also count with
    every guest's (:data:`GUEST_TRIES_PER_MINUTE`); all of them within the
    viewers' overall budget and step slots. *read* is called on a step's
    thread once a step whose output a tile draws has it, with the step's node
    id, that output, the session it is stored under, and the account a read
    of it is made for (:func:`page_reader`): a step the run made, which the
    run forgets at its end, or an output a viewer's run kept, which it
    reuses. *started_by* is the person who asked the agent
    (``run_starter.of``), who its steps are started by, not known when it is
    not given. :attr:`settled` holds how each of those steps ended.
    :attr:`stop`, once set, stops the run: no step starts, and the sandbox
    ends the steps it runs, with every process their code started
    (``execution/run_stop.py``)."""

    def __init__(self, counted_as: str, guest: bool, read: Callable[[str, dict, str, Optional[str]], None],
                 started_by: Optional[Asker] = None):
        self.counted_as = counted_as
        self.guest = guest
        self.read = read
        self.started_by = started_by
        self.stop = RunStop()
        #: ``{node id: {"status", "said"}}``: how each step a tile draws ended,
        #: with what it said (the end of its error, or why it was skipped).
        self.settled: dict = {}


def _try_allowed(trial: Try, now: float) -> bool:
    """Whether *trial* may run now: its person's budget, a visitor's
    address's own, and the overall one every viewer's run spends
    (:data:`_LIMITER`), then for a hosted guest every guest's tries together
    (:data:`_GUEST_TRIES`), which a guest past their own budget never
    spends."""
    if not _LIMITER.allow(f"try:{trial.counted_as}", now):
        return False
    return not trial.guest or _GUEST_TRIES.allow("guests", now)


def page_reader(project_id: str, kept_on: str) -> Optional[str]:
    """Whom a read of an output a viewer's run of *project_id*'s dashboard
    made, kept on *kept_on*, is made for: the account its step ran as. A step
    of a hosted guest's own copy's dashboard, or of their own new dataflow's,
    which the shared guest account holds, ran as the hosted guests' account,
    kept on that copy or new dataflow, whoever owns the dataflow it copies,
    and the read is made for it too
    (``exec_collections.read_account``); any other ran as the dataflow's
    owner. The dashboard's output routes read so
    (``viewer_routes._reader_of``), and so does an agent's try."""
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    project = db.session.get(Project, project_id)
    owner = _owner_user_dir_key(project) if project is not None else None
    if visitor_copies.is_copy(kept_on) and (
        kept_on != project_id or visitor_copies.dashboard_new(project_id) is not None
    ):
        owner = GUEST_KEY
    return read_account(owner, dataflow_id=kept_on, viewers_step=True)


# ---------------------------------------------------------------------------
# Starting, joining and following a run
# ---------------------------------------------------------------------------

def _saved_state(user_key: str, project_id: str):
    """The saved spec and its saved outputs that can be read
    (``services._saved_outputs``). A step reads the owner's output as its
    input whatever session it runs in, from the file the owner's store holds
    (``node_exec.resolve_saved_inputs``)."""
    from utk_curio.backend.app.projects.services import _saved_outputs

    spec, readable, _missing = _saved_outputs(user_key, project_id)
    return spec, readable


def _public(payload: dict) -> dict:
    """An event as a viewer receives it: no reply and no printed text (the
    dashboard shows no node's print), but the artifact ids its output holds,
    which the page reads through the dashboard's output routes."""
    public = {key: value for key, value in (payload or {}).items() if key not in ("reply", "stdoutTail")}
    ids = ((payload or {}).get("reply") or {}).get("artifactIds")
    if ids:
        public["artifactIds"] = list(ids)
    return public


def start_viewer_run(
    project_id: str, values, *, address: str,
    token: Optional[str] = None, browser_outputs: Optional[dict] = None,
    again: Optional[list] = None, trial: Optional[Try] = None,
) -> dict:
    """Run *project_id*'s dashboard with *values* (``{nodeId: {widget:
    value}}``) laid over its saved controls, or join the run of the same
    values already going.

    *trial* makes the run an agent's try (:class:`Try`), which keeps
    nothing: its key is its own, so it joins no run and none joins it; it
    counts for the try's person rather than an address, whatever values it
    tries, and its live runs are a dashboard's tries' own, so a try never
    takes a visitor's place. It reuses what viewers' runs kept, and what its
    steps make is read for it (``Try.read``), then forgotten at the run's
    end, as what a run cannot keep is (``kept.forget_unkept``).

    A saved result answers whoever made it: the owner's saved output stands in
    for every node the values do not reach, but one the page needs and cannot
    read (:func:`_plan_for_the_page`), and an output kept from an earlier run
    (:func:`step_key`) for every step someone ran before; only what neither
    holds runs. Opening the page, with the saved values, costs the visitor's
    address nothing: only the values a visitor tries count against its
    budget, and a start that joins a run costs nothing either.

    *browser_outputs* (``{nodeId: path}``) are what the page made of the
    steps a run of these values left to it (:func:`keep_tab_result`), under
    that run's *token*: they stand in for those steps, the steps below them
    run on them, and what those make is kept for that page alone. The run
    is followed with the same token. The first such start after a run costs
    nothing, that run having been counted (:func:`_continues_a_run`).

    *again* (``[path]``) are the page's saved outputs that name a raster its
    maps were told is gone. Where one is, the output's node counts as not
    saved, and so does every Autark node the raster comes through
    (``handed_on_rasters.to_make_again``): the run makes them again, and the
    node that makes the raster with them. Anything else in the list changes
    nothing.

    Answers ``{"runId", "token", "joined", "nodeIds"}``, the token being what
    the tab follows the run with; ``runId`` is None when nothing needs to run
    (the values are the saved ones and every tile has its saved output).

    A hosted guest who has their own copy of the dataflow runs the copy
    (``visitor_copies.dashboard_copy``), with the saved outputs that hold for
    it (:func:`made_as_saved`), as the guests' account, which owns the copy,
    and never as the dataflow's owner, and keeps what the run makes on the
    copy. A
    hosted guest's runs are their own copy's dashboard's from their first
    visit, made or not yet (``visitor_copies.dashboard_copy_id``): a start of
    values another visitor's run runs does not join it, nor does it count
    against that dashboard's live runs. The dashboard of a hosted guest's own
    new dataflow, which has no row, runs it for that guest alone
    (``visitor_copies.dashboard_new``): as it is now, with no saved output,
    kept on it; for anyone else it is not found.

    Refused first of all in a process that does not own the dataflow the
    dashboard's page names (``collaboration/owner_guard.py``): a hosted
    guest's own copy of it, made or not yet, which the guest's page names as
    its canvas does (``visitor_copies.dashboard_copy_id``), else the
    dashboard's dataflow. So a hosted guest's runs are its copy's process's,
    whether they run the copy or, while the guest has none, the dataflow,
    which that process reads as any process reads a dataflow it does not own
    (``dataflow_docs.read``)."""
    from flask import current_app

    from utk_curio.backend.app.collaboration import owner_guard
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.projects import handed_on_rasters, storage, visitor_copies

    # The dataflow the dashboard's page names, whose dashboard the run is:
    # a hosted guest's own copy, made or not yet, else the dashboard's own.
    named = visitor_copies.dashboard_copy_id(project_id)
    owner_guard.refuse(named or project_id, what="a dashboard's run")
    from utk_curio.backend.app.execution.run_engine import PlanError
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.dashboard_payload import dashboard_source_node_ids
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    if not _pruned_since_start.is_set():
        _pruned_since_start.set()
        prune_quietly()
    project = db.session.get(Project, project_id)
    new = visitor_copies.dashboard_new(project_id) if project is None else None
    if project is None and new is None:
        raise RunError("Dashboard not found.", 404)
    # The dataflow the run plans, whose account its steps run as.
    runs = project or new
    if new is not None:
        # A guest saves nothing: the dataflow as it is now, with no saved output.
        spec, saved = visitor_copies.spec_of(project_id), []
    else:
        spec, saved = _saved_state(_owner_user_dir_key(project), project_id)
    if spec is None:
        raise RunError("Dashboard not found.", 404)
    # The dataflow the run keeps on, and the visitor it serves on its threads:
    # a hosted guest's own copy, or own new dataflow, and that guest.
    kept_on, sign_in = project_id, None
    own = visitor_copies.dashboard_copy(project_id) if new is None else None
    own_row = visitor_copies.as_row(own) if own is not None else None
    own_spec = visitor_copies.spec_of(own) if own_row is not None else None
    if new is not None:
        sign_in = visitor_copies.current_sign_in()
    elif own_spec is not None:
        # What the guest wrote runs as the guests' account, which owns the
        # copy, never as the owner of the dataflow it copies: Curio.
        holding = made_as_saved(_owner_user_dir_key(project), project_id, spec, own_spec)
        spec, saved = own_spec, [ref for ref in saved if ref.node_id in holding]
        runs, kept_on, sign_in = own_row, own, visitor_copies.current_sign_in()
    user_key = _owner_user_dir_key(runs)

    controls = dashboard_controls(spec)
    problems = _check_values(controls, values if values is not None else {})
    if problems:
        raise RunError(" ".join(problems), 422, problems=problems)
    overlaid = _with_values(spec, values or {})
    tab = _tab_outputs(kept_on, browser_outputs, token) if browser_outputs and trial is None else {}

    templates = roster_templates(user_key, kept_on)
    labels = template_labels(user_key, kept_on)
    packages = TemplateGrammars.for_account(user_key)
    reached = _reached(
        parse_workflow_dict(spec, templates=templates, labels=labels),
        parse_workflow_dict(overlaid, templates=templates, labels=labels),
        packages,
    )
    # A saved output the page asks for again counts as not saved, where a
    # raster it names is gone.
    asked = {name for name in again if isinstance(name, str)} if isinstance(again, list) else set()
    remade = handed_on_rasters.to_make_again(project_id, [ref.filename for ref in saved if ref.filename in asked])
    saved_by_node = {ref.node_id: ref for ref in saved if ref.node_id not in remade}
    # A tile's own step that the page made and sent is done: the page shows it.
    targets = sorted(
        node_id for node_id in dashboard_source_node_ids(overlaid, packages)
        if (node_id in reached or node_id not in saved_by_node) and node_id not in tab
    )
    if not targets:
        return {"runId": None, "token": None, "joined": False, "nodeIds": []}
    reuse = {
        node_id: {"path": ref.filename, "dataType": ref.data_type or ""}
        for node_id, ref in saved_by_node.items() if node_id not in reached
    }
    reuse.update(tab)
    # The page holds the tiles' saved outputs it opened with, and its own results.
    held = (dashboard_source_node_ids(spec, packages) & set(saved_by_node)) | set(tab)
    try:
        plan = _plan_for_the_page(
            overlaid, targets, reuse, held,
            templates=templates, labels=labels, packages=packages,
        )
    except PlanError as exc:
        raise RunError(str(exc), 422) from exc

    _forget_finished_runs()
    # A hosted guest's dashboard is its own copy's from the guest's first
    # visit, made or not yet: its runs join no other visitor's, nor count
    # against their live ones, and no other visitor's join or count against
    # its own. What they keep is kept on *kept_on*: the copy once made, else
    # the dataflow, whose kept outputs anyone's run of the same values reuses.
    # An agent's tries are the dashboard's tries' own, beside its visitors'.
    dashboard = f"{'try' if trial is not None else 'dashboard'}:{named or kept_on}"
    keyed = {
        "revision": storage.spec_revision(user_key, kept_on),
        "values": _control_values(dashboard_controls(overlaid)),
        "targets": targets,
        "again": sorted(remade),
        "tab": sorted((node_id, output.get("path")) for node_id, output in tab.items()),
    }
    if trial is not None:
        # A try's run is its own: it joins no run, and none joins it.
        keyed["try"] = secrets.token_hex(16)
    run_key = hashlib.sha256(canonical(keyed).encode("utf-8")).hexdigest()
    live = REGISTRY.live_job(dashboard, run_key)
    if live is not None:
        with _RUNS_LOCK:
            known = _RUNS.get(live.job_id)
        if known is not None:
            return {"runId": live.job_id, "token": known["token"], "joined": True, "nodeIds": list(plan.steps)}
    if trial is not None:
        if not _try_allowed(trial, time.monotonic()):
            raise RunError("Too many tries of this dashboard for now; wait a minute.", 429)
    else:
        tried = _control_values(dashboard_controls(overlaid)) != _control_values(controls)
        # Going on from the steps a run left to its page: that run was counted.
        paid = bool(tab) and _continues_a_run(token)
        if tried and not paid and not _LIMITER.allow(address or "unknown", time.monotonic()):
            raise RunError("Too many runs from here at once; wait a minute and change the control again.", 429)
    try:
        REGISTRY.check_can_start(dashboard, run_key)
    except JobRefused as exc:
        raise RunError(str(exc), exc.status, runId=exc.job_id) from exc

    run_id = str(uuid.uuid4())
    # The page's results are read with the token they were kept under.
    token = token if tab else secrets.token_urlsafe(32)
    app = current_app._get_current_object()
    events = _run_events(
        app, project_id, runs.user_id, plan, user_key,
        kept_on=kept_on, sign_in=sign_in,
        private_to=digest(token) if tab else None, tainted=_below(plan, tab),
        picked_in=_menus_picked_in(controls, values or {}), trial=trial, reads=frozenset(targets) if trial is not None else frozenset(),
        reader=page_reader(project_id, kept_on) if trial is not None else None,
        started_by=trial.started_by if trial is not None else run_starter.at(address),
    )
    browser_steps = [node_id for node_id, step in plan.steps.items() if step.role == "browser"]
    with _RUNS_LOCK:
        _RUNS[run_id] = {
            "projectId": project_id, "keptOn": kept_on, "token": token, "browserSteps": browser_steps,
        }
    try:
        REGISTRY.start(
            user_key=dashboard, project_id=project_id, key=run_key,
            kind="dashboard", job_id=run_id, events=events, app_context=app.app_context,
        )
    except JobRefused as exc:
        with _RUNS_LOCK:
            _RUNS.pop(run_id, None)
        raise RunError(str(exc), exc.status, runId=exc.job_id) from exc
    return {"runId": run_id, "token": token, "joined": False, "nodeIds": list(plan.steps)}


def _continues_a_run(token: Optional[str]) -> bool:
    """Whether *token* is that of a run which left steps to its page and was
    not gone on from yet; from now on it has been, so a page that sends its
    results again pays for the start that follows."""
    with _RUNS_LOCK:
        for known in _RUNS.values():
            if known.get("token") == token and known.get("browserSteps") and not known.get("continued"):
                known["continued"] = True
                return True
    return False


def _forget_finished_runs() -> None:
    """Drop the tokens of runs the registry no longer holds."""
    REGISTRY.sweep_finished()
    with _RUNS_LOCK:
        for run_id in [rid for rid in _RUNS if REGISTRY.get_job(rid) is None]:
            _RUNS.pop(run_id, None)


def _run_events(
    app, project_id: str, owner_id: int, plan, user_key: str,
    *, kept_on: Optional[str] = None, sign_in: Optional[str] = None,
    private_to: Optional[str] = None, tainted: frozenset = frozenset(), picked_in: frozenset = frozenset(),
    trial: Optional[Try] = None, reads: frozenset = frozenset(), reader: Optional[str] = None,
    started_by: Optional[Asker] = None,
) -> Iterator[tuple[str, dict]]:
    """The run's thread: drive the engine with :func:`execute`, keep what
    each step makes, pass each event on as a viewer receives it. An agent's
    try (*trial*) keeps nothing: each step of *reads*, the nodes whose outputs
    the tiles draw, is read for it on its own thread, for *reader*, as soon
    as it has its output (``Try.read``), and what every step made goes at the
    run's end, as what is too big to keep goes; *trial*'s stop cancels the
    run and ends the steps the sandbox runs. A step in
    *tainted* is built on what a page sent: what it makes is kept for that
    page alone (*private_to*), and a menu of it takes no pick of the visitor's
    (*picked_in*, the nodes with one). What a step makes that is too big for the
    dashboard to keep (``kept.keep``) goes at the run's end
    (``kept.forget_unkept``), once its later steps have read it, and so does
    what a step makes whose saved input's record cannot be read now
    (``kept.folders_named_by``,
    ``test_a_step_whose_inputs_folders_are_not_known_keeps_no_output``).

    What the run keeps is kept on *kept_on*, a hosted guest's own copy of
    the dataflow on that guest's dashboard, else the dataflow. Each step runs
    as the account *owner_id*, in its store (*user_key*): the dataflow's
    owner, or the guests' for such a copy, whose steps read the dataflow's
    saved outputs from its owner's store and are
    served the guest signed in as *sign_in*, on their threads, so they read that
    guest's datasets as the guest's plays do (``visitor_copies.serving``). It
    is started by *started_by*, the visitor at the dashboard, or the person
    who asked the agent for the try, never by the dashboard's owner.

    The run counts once in the monitor's Usage tab, as a run on the server's
    does (``monitor/usage.py``'s ``run``): as it finishes, failed when it ends
    ``failed``, or as it stops on an error, failed."""
    from contextlib import nullcontext

    from utk_curio.backend.app.discovery.application.exec_collections import run_visitor
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.execution import node_exec, run_servers
    from utk_curio.backend.app.execution.run_engine import run_events
    from utk_curio.backend.app.monitor import usage as monitor_usage
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.app.users.connection_keys import secret_names
    from utk_curio.backend.app.users.models import User

    kept_on = kept_on or project_id
    # Where a step's kept output is looked for, each with the packages and the
    # account its key is of, and whom a try reads it for: what the run keeps on,
    # then, for a hosted guest's own copy, the dataflow it copies, whose results
    # it uses where they are.
    places = [(kept_on, packages_fingerprint(user_key), owner_id, reader)]
    copied = copied_dataflow(kept_on)
    if copied is not None:
        places.append((copied.id, packages_fingerprint(_owner_user_dir_key(copied)), copied.user_id,
                       page_reader(project_id, copied.id)))
    # The steps whose outputs are not kept, too big to keep (``kept.keep``) or
    # read from a saved input whose record cannot be read now, by their
    # output's name: ``(session, run's folder)``. The run's later steps still
    # read them, so they go at its end, and a later step that reads one names
    # its folder, which its rows may hand on.
    unkept: dict = {}
    unkept_lock = threading.Lock()

    def tried(node_id: str, output: dict, session: str, reader: Optional[str] = reader) -> None:
        # What an agent's try reads of a step a tile draws: a read that fails
        # is the try's to say, never the step's failure.
        try:
            trial.read(node_id, output, session, reader)
        except Exception:  # noqa: BLE001 - the try says it could not read this output
            log.warning("an agent's try could not read step %s on dataflow %s", node_id, project_id, exc_info=True)

    def key_in(place, step, call, its_runs: dict) -> str:
        """The step's key in *place*, one of the places above, by what its code
        reads now, *its_runs* what servers have of the runs it loads."""
        dataflow, packages, account, _theirs = place
        return call_key(
            call, packages=packages, node_type=step.node_type,
            datasets=datasets_read(call.code, dataflow, db.session.get(User, account), runs=its_runs),
        )

    def looked_up(step, call, private):
        """The reply of the output kept under the step's key, or None. A step
        whose key holds an output answers with it and runs nothing, as a step
        of the owner's run does (``service._run_thread``)."""
        its_runs = run_servers.seen(
            call.code, call.input, call.slots, {}, sends=False, within=run_servers.OPEN_S,
        )
        for place in places:
            key = key_in(place, step, call, its_runs)
            reused = kept_reply(place[0], key, private)
            if reused is None:
                continue
            # Read in the session of the viewer's run that kept it, which
            # the try never forgets.
            held_in = kept_session(place[0], key) if trial is not None and step.node_id in reads else None
            if held_in:
                tried(step.node_id, reused.get("output") or {}, held_in, place[3])
            return reused
        return None

    def stored(step, code, input_ref):
        """The answer of a node no installed package provides, which nothing
        here can run: the output kept under its key, or None."""
        private = private_to if step.node_id in tainted else None
        return looked_up(step, step_call(plan, step, code, input_ref), private)

    def execute(step, code, input_ref):
        jobs.hold_point()
        owner = db.session.get(User, owner_id)
        call = step_call(plan, step, code, input_ref)
        if call.engine == "python" and secret_names(call.code):
            return {"stdout": [], "stderr": NO_KEYS_MESSAGE, "output": {"path": "", "dataType": "str"}}
        private = private_to if step.node_id in tainted else None
        reused = looked_up(step, call, private)
        if reused is not None:
            return reused
        session_id = new_session_id()
        # What the step derives (an overlay, a frame) is its own, in a folder
        # of its session's that goes with its kept output, never where the
        # owner's runs write theirs under the same ids.
        kept_media = media_dirs.kept_media_name(session_id)
        node_run = node_exec.NodeRun(
            code=call.code, node_type=step.node_type,
            # No node id: a viewer's run writes nothing to the owner's runtime
            # journal (``record_runtime_outcome``) and installs nothing.
            node_id=None, input=call.input, dataflow_id=project_id, node_name=step.label,
            save_output_dataset=False, input_slots=call.slots,
            kept_on=kept_on if kept_on != project_id else None, kept_media=kept_media, viewers_step=True,
            stop=trial.stop if trial is not None else None, started_by=started_by,
        )
        run_node = node_exec.execute_js_node if call.engine == "javascript" else node_exec.execute_python_node
        try:
            if call.engine != "javascript":
                # Ahead of its turn: no place among the viewers' steps waits
                # for a download or for a server. A visitor is told who sends a
                # server its runs, where people sign in; an agent's try is not.
                node_run = node_exec.with_its_tiles(owner, session_id, node_run)
                node_run = node_exec.with_its_runs(
                    owner, session_id, node_run,
                    unsent=node_exec.SIGN_IN if trial is None and not config.CURIO_NO_AUTH else None,
                )
            its_runs = node_run.its_runs.stamps if node_run.its_runs is not None else {}
            with _SLOTS:
                # What the output is kept by, told again now that its turn came:
                # what changes while the code runs is new the next time. Of a
                # server's runs, what the step was given.
                key = key_in(places[0], step, call, its_runs) if trial is None else None
                reply, _status = run_node(owner, session_id, node_run)
        except BaseException:
            media_dirs.forget_kept(user_key, [kept_media])
            raise
        output = reply.get("output") if isinstance(reply.get("output"), dict) else {}
        if output.get("path") and trial is not None:
            # A try keeps nothing: what it reads of the step is read now, and
            # the step goes at the run's end, once its later steps read it.
            if step.node_id in reads:
                tried(step.node_id, output, session_id)
            with unkept_lock:
                unkept[str(output["path"])] = (session_id, kept_media)
            return reply
        if output.get("path"):
            # Its rows may hand on the rows it read, which name the files
            # earlier steps derived: those folders stay while this output does.
            read = node_exec.input_names(node_exec.parse_input_ref(call.input)) if call.input else []
            folders = folders_named_by(kept_on, read, saved=node_exec.resolve_saved_inputs(read, project_id))
            # No folders when a saved input's record cannot be read now: which
            # folders its rows name is not known, so the step keeps no output
            # that could leave one out, and it goes at the run's end, as one
            # too big to keep does.
            ids = None
            if folders is not None:
                with unkept_lock:
                    folders |= {unkept[name][1] for name in read if name in unkept}
                ids = keep(
                    kept_on, step.node_id, key, session_id, output, private,
                    media_folders=folders,
                    # A viewer's step derives in the account's own folder of
                    # runs, or in that of the hosted guest it serves, on their own
                    # copy's or new dataflow's dashboard (exec_collections.media_dir_for).
                    media_bytes=media_dirs.kept_bytes(
                        user_key, media_dirs.derived_names(run_visitor(user_key), kept=kept_media),
                    ),
                )
            if ids is None:
                with unkept_lock:
                    unkept[str(output["path"])] = (session_id, kept_media)
                return reply
            return {**reply, "artifactIds": ids}
        forget_sessions([session_id])
        media_dirs.forget_kept(user_key, [kept_media])
        return reply

    def read(step, input_ref, slot):
        # The value on one of the step's circles, for a dataset widget it
        # picks or a menu it lists, read as the step's own run reads that
        # input: as the dataflow's own, in a kept session of the step's, for
        # the account the step runs as (execute above).
        if step.node_id in tainted and step.node_id in picked_in:
            raise node_exec.InputReadError("this browser made them, so only the value saved with the dashboard runs here")
        owner = db.session.get(User, owner_id)
        node_run = node_exec.NodeRun(
            code="", node_type=step.node_type, node_id=None, input=input_ref, dataflow_id=project_id,
            node_name=step.label, save_output_dataset=False,
            input_slots=tuple(plan.spec.input_slots(step.node_id)) or None,
            kept_on=kept_on if kept_on != project_id else None, viewers_step=True, started_by=started_by,
        )
        return node_exec.input_value(owner, new_session_id(), node_run, slot)

    def wrap(fn):
        # The engine runs each step on a thread of its pool, which holds no
        # request and none of this thread's context.
        def in_context():
            with app.app_context(), (visitor_copies.serving(sign_in) if sign_in else nullcontext()):
                return fn()
        return in_context

    started = time.perf_counter()
    counted = False
    try:
        cancelled = trial.stop if trial is not None else threading.Event()
        for kind, payload in run_events(plan, execute, cancelled=cancelled, wrap=wrap, read=read, stored=stored):
            if trial is not None and kind == "step_finished" and payload.get("nodeId") in reads:
                trial.settled[payload["nodeId"]] = {
                    "status": payload.get("status"), "said": payload.get("stderrTail") or payload.get("skipReason") or "",
                }
            if kind == "run_finished":
                counted = True
                monitor_usage.record("run", ms=(time.perf_counter() - started) * 1000.0,
                                     failed=payload.get("status") == "failed")
            yield kind, _public(payload)
    except Exception:
        if not counted:
            monitor_usage.record("run", ms=(time.perf_counter() - started) * 1000.0, failed=True)
        raise
    finally:
        with unkept_lock:
            going = list(unkept.values())
        forget_unkept(kept_on, user_key, going)
        prune_quietly()


def _known_run(project_id: str, run_id: str, token: Optional[str]) -> dict:
    with _RUNS_LOCK:
        known = _RUNS.get(run_id)
    if known is None or known["projectId"] != project_id:
        raise RunError("This run is over. Change a control to run again.", 404)
    if not token or not secrets.compare_digest(str(token), known["token"]):
        raise RunError("This run is not yours to follow.", 403)
    return known


def dashboard_output(project_id: str, file_name: str, token: Optional[str]):
    """The kept output a read on *project_id*'s dashboard names, if the caller
    may read it (``kept.readable_output``): for a hosted guest who has their
    own copy of the dataflow, one kept on the copy, which their dashboard's
    runs keep on (``visitor_copies.dashboard_copy``), else one kept on the
    dataflow, as for anyone else. What is kept on a hosted guest's copy or
    new dataflow, named by its own id, is that guest's: only the dashboard of
    their new dataflow reads it there (``visitor_copies.dashboard_new``), and
    anyone else's read is not found."""
    from utk_curio.backend.app.projects import visitor_copies

    own = visitor_copies.dashboard_copy(project_id)
    if own is not None:
        try:
            return readable_output(own, file_name, token)
        except RunError:
            pass
    elif visitor_copies.is_copy(project_id) and visitor_copies.dashboard_new(project_id) is None:
        raise RunError("No such output on this dashboard.", 404)
    return readable_output(project_id, file_name, token)


def follow(project_id: str, run_id: str, token: Optional[str]) -> Iterator[tuple[str, dict]]:
    """The run's events, replayed and then tailed while it goes."""
    _known_run(project_id, run_id, token)
    job = REGISTRY.get_job(run_id)
    if job is None:
        with _RUNS_LOCK:
            _RUNS.pop(run_id, None)
        raise RunError("This run is over. Change a control to run again.", 404)
    return REGISTRY.subscribe(job)


# ---------------------------------------------------------------------------
# The steps a run leaves to the page
# ---------------------------------------------------------------------------

def _tab_result_problem(value, handed_on: Callable[[str], bool]) -> Optional[str]:
    """What is wrong with a page's result of a browser step, or None: it is
    one layer or several, as an Autark node hands its layers on, each the
    layer itself. A layer named by an output's id is refused: the steps below
    read the result in a kept session, which reads what any dashboard's run
    made, and the sandbox reads each output such a result names
    (``worker._expand_outputs_wrapper``). So is a Python node's raster, which
    a layer holds by its name (``stored_inputs.python_rasters``), but one that
    is the layer itself (``stored_inputs.raster_place``) and that *handed_on*
    says reaches the step, by the output it names: the maps below ask for it
    by that name, and no step reads it (``stored_inputs.refuse_rasters_by_name``).
    One that holds no data is a layer as any other: it opens nothing itself,
    and a map that asks for the raster it names is answered by the same rule."""
    from utk_curio.sandbox.util.stored_inputs import python_rasters, raster_place

    def is_a_layer(layer) -> bool:
        if python_rasters(layer):
            raster = raster_place(layer)
            return raster is not None and handed_on(raster[0])
        return isinstance(layer, dict) and "path" not in layer

    layers = []
    if python_rasters(value) and raster_place(value) is not None:
        layers = [value]
    elif not isinstance(value, dict) or value.get("dataType") not in TAB_RESULT_KINDS:
        kinds = " or ".join(sorted(TAB_RESULT_KINDS))
        return f"A page's result of a step must be an object whose dataType is {kinds}."
    elif not isinstance(value.get("data"), (dict, list)):
        return "A page's result of a step must carry its data."
    elif value["dataType"] == "outputs" and isinstance(value["data"], list):
        layers = value["data"]
    elif value["dataType"] == "raster":
        layers = [value]
    if not all(is_a_layer(layer) for layer in layers):
        return "A page's result of a step must hold its layers, not name outputs."
    return None


def keep_tab_result(project_id: str, run_id: str, node_id: str, token: Optional[str], value) -> dict:
    """Keep *value*, what the page following *run_id* made of *node_id*, one
    of the steps that run left to it, for that page alone: the server cannot
    check what a browser sends. It is written to the sandbox as it came, never
    run. Answers ``{"output", "artifactIds"}``; the page's next start names
    the output as that step's (``browserOutputs``). A result the store could
    not keep is refused: 503 in the store's words when it could not keep the
    result now, out of room, past a quota, for an input or output error or
    past the largest file the process may write (its 503, the sandbox's
    ``api._not_written_now``), 422 with the store's words when the store
    refused the result itself, nested deeper than it writes (its 400), as a
    result of another shape is refused, else 502. A result too big for
    the dashboard to keep (``kept.keep``) is refused, its session forgotten.
    A layer may be a raster of a Python node that feeds *node_id*, by its name
    (``projects/handed_on_rasters.feeding_a_node``)."""
    from utk_curio.backend.app.projects import handed_on_rasters

    known = _known_run(project_id, run_id, token)
    if node_id not in known.get("browserSteps", ()):
        raise RunError("That step is not one this run left to the page.", 409)

    @lru_cache(maxsize=None)
    def handed_on(file_name: str) -> bool:
        try:
            handed_on_rasters.feeding_a_node(project_id, node_id, file_name, token=token)
        except handed_on_rasters.NotHandedOn:
            return False
        return True

    problem = _tab_result_problem(value, handed_on)
    if problem:
        raise RunError(problem, 422)
    session_id = new_session_id()
    # The canvas's store of what a page made (``/storeOutput``) has as long: on
    # a loaded runner a dashboard's GPU results took up to 35 s each to store,
    # which the 30 s budget of a sessions call lost (run 42237534188).
    response = sandbox_request(
        "post", "/artifact-sessions/store",
        label="/artifact-sessions/store", timeout=SANDBOX_STORE_TIMEOUT,
        data=json.dumps({"sessionId": session_id, "value": value, "nodeType": "dashboard-tab"}),
        headers={"Content-Type": "application/json"},
    )
    try:
        answer = response.json() or {}
    except ValueError:
        answer = {}
    if not isinstance(answer, dict):
        answer = {}
    output = answer.get("output") or {}
    if not output.get("path"):
        forget_sessions([session_id])
        said = answer.get("error")
        if response.status_code == 503 and isinstance(said, str) and said:
            # The store could not write the result's table now: its status,
            # in its words.
            raise RunError(said, 503)
        if response.status_code == 400 and isinstance(said, str) and said:
            # The store refused the result itself: what the page sent cannot
            # be kept, whenever it is sent.
            raise RunError(f"The page's result could not be kept: {said}.", 422)
        raise RunError("The page's result could not be kept; change the control to run again.", 502)
    private_to = digest(str(token))
    key = hashlib.sha256(canonical({
        "page": private_to, "run": run_id, "node": node_id, "path": output["path"],
    }).encode("utf-8")).hexdigest()
    # On the dataflow the run keeps on: a hosted guest's copy, on theirs.
    kept_on = known.get("keptOn") or project_id
    ids = keep(kept_on, node_id, key, session_id, output, private_to)
    if ids is None:
        forget_sessions([session_id])
        raise RunError("The page's result is too big for this dashboard to keep.", 413)
    return {"output": output, "artifactIds": ids}


def _tab_outputs(project_id: str, browser_outputs, token: Optional[str]) -> dict:
    """``{nodeId: output}`` of the page's results a start names, each one the
    page holding *token* sent for that node (:func:`keep_tab_result`)."""
    if not isinstance(browser_outputs, dict) or not all(
        isinstance(node_id, str) and isinstance(path, str) for node_id, path in browser_outputs.items()
    ):
        raise RunError("'browserOutputs' must map node ids to the outputs the page sent.", 422)
    if not token:
        raise RunError("A start that names the page's results needs the token they were kept under.", 403)
    outputs = {}
    for node_id, path in browser_outputs.items():
        entry = readable_output(project_id, path, token)
        if entry.node_id != node_id or entry.private_to is None:
            raise RunError(f"{path} is not a result this page sent for {node_id}.", 403)
        outputs[node_id] = json.loads(entry.output)
    return outputs


def _below(plan, nodes) -> frozenset:
    """The steps of *plan* that read, directly or not, one of *nodes*."""
    reached = set(nodes)
    below = set()
    for level in plan.levels:
        for node_id in level:
            if any(upstream in reached for upstream in plan.spec.upstream_nodes(node_id)):
                reached.add(node_id)
                below.add(node_id)
    return frozenset(below)


def _plan_for_the_page(spec: dict, targets: list, reuse: dict, held: set, **options):
    """The run's plan (``run_engine.plan_run`` with *options*), where no saved
    output stands in for a node the page needs and cannot read.

    The page plays the steps left to it on what it holds (*held*: the tiles'
    saved outputs it opened with, and its own results) and on what the run
    sends; the dashboard's routes read only what runs kept, never the owner's
    other saved outputs. So a node whose saved output feeds such a step,
    directly or through nodes that forward what reaches them, runs too, and
    its output reaches the page as a step's does (a kept one answers at once).
    """
    from utk_curio.backend.app.execution.run_engine import plan_run

    reuse = dict(reuse)
    while True:
        plan = plan_run(spec, target_node_ids=targets, reuse=reuse, **options)
        unread = _unread_by_the_page(plan, held)
        if not unread:
            return plan
        for node_id in unread:
            del reuse[node_id]


def _unread_by_the_page(plan, held: set) -> set:
    """The nodes of *plan* whose saved outputs stand in for an input of a step
    the page plays, or of a node forwarding to one, that the page does not
    hold (*held*)."""
    walk = [node_id for node_id, step in plan.steps.items() if step.role == "browser"]
    seen, unread = set(), set()
    while walk:
        node_id = walk.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        for upstream in plan.spec.upstream_nodes(node_id):
            if upstream in plan.reuse:
                if upstream not in held:
                    unread.add(upstream)
            elif upstream in plan.steps and plan.steps[upstream].role == "forward":
                walk.append(upstream)
    return unread
