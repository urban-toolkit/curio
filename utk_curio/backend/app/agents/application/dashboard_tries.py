"""``dashboard.try``: the View Analyst tries the dashboard's controls as a visitor of its page does.

A try is a viewer's run of control values the model picks (``runs/viewer.py``,
``start_viewer_run``), made as an agent's try (``viewer.Try``): it keeps
nothing, joins no visitor's run and is joined by none, runs only what any
visitor of the dashboard may run, on its owner's saved outputs and datasets
and with no key, and changes nothing saved. It reuses what viewers' runs kept.

The try waits for its run within the turn's Stop and clock
(``providers.bound_ended``), at most :data:`MAX_WAIT_S`, and stops it at
either. Each output a tile draws is read on the run's own threads as its step
makes it, under that step's session, for the account the page's reader names
(``viewer.page_reader``), before the run forgets it; here, on the turn's
thread, each is described as ``node.output.read`` describes an output
(``node_outputs``), with more of its first rows
(``upstream_schema.TRIED_ROWS``), holding none of the asker's saved keys. A
tile's source the values do not reach shows its saved output, and one only a
browser runs gives no result on the server: the try names the tiles that
need one.

Its runs count for the person who asked, a hosted guest's visitor counting as
one, and every hosted guest's together, as an agent's jobs count
(``agent_jobs.counted_as``), within the viewers' overall budget and step
slots. A hosted guest's agent, which works on the guest's own copy of an
example, tries that copy's dashboard, named by the example, as the guest's
page names it (``visitor_copies.dashboard_copy_id``). A try is made in the
request of the person who asked: a run with none is refused.
"""

from __future__ import annotations

import threading
import time

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.domain import agent_text, labels, upstream_schema
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.agents.infrastructure import providers

TOOL = "dashboard.try"
#: What the call takes.
PARAMS = ("values",)
#: The longest a try waits for its run, within the turn's Stop and clock.
MAX_WAIT_S = 5 * 60
#: How often the wait asks the turn's Stop and clock.
LOOK_S = 0.25
#: What a tile's source says when only a browser runs it.
IN_THE_BROWSER = "computed in the browser"


class _Rows:
    """The first rows a try's run reads of each output a tile draws, by node
    id, read on the step's thread (``viewer.Try.read``)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.by_node: dict = {}

    def __call__(self, node_id: str, output: dict, session: str, account) -> None:
        from utk_curio.backend.app.projects import output_reads

        kinds = node_outputs.output_kinds(output)
        previews = [
            node_outputs.first_rows(output_reads.OutputRead(file_name=name, session=session, saved_path=None),
                                    account=account, most=upstream_schema.TRIED_ROWS, kind=kinds.get(name))
            for name in node_outputs.output_names(output)
        ]
        with self._lock:
            self.by_node[node_id] = previews


def _values(params: dict) -> tuple[dict | None, str | None]:
    """The control values a call gives, ``{node id: {widget: value}}``, or
    what the model must give instead."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        return None, agent_text.message(
            "dashboard-try.unknown-params", unknown=", ".join(unknown), keys=", ".join(PARAMS),
        )
    values = params.get("values")
    if not isinstance(values, dict) or not values or not all(
            isinstance(node_id, str) and isinstance(chosen, dict) and chosen for node_id, chosen in values.items()):
        return None, agent_text.message("dashboard-try.values-not-map")
    return values, None


def _dashboard_of(asker, project_id: str) -> str:
    """The dataflow whose dashboard a try runs, named as its page names it:
    for a hosted guest's own copy of an example, the example, whose
    dashboard is that copy's for the guest (``visitor_copies.dashboard_copy_id``);
    else *project_id*, a guest's own new dataflow among them."""
    from utk_curio.backend.app.projects import visitor_copies

    source = visitor_copies.own_copy_source(asker, project_id)
    return source if source is not None and not visitor_copies.is_new(project_id) else project_id


def _refused(exc, viewer) -> tuple[str, str]:
    """What the model is told of a try its dashboard's run refused
    (``RunError``): the values to change (422), the tries spent (429), or the
    run's own words."""
    if exc.status == 422:
        problems = exc.extra.get("problems") or [str(exc)]
        return "refused", agent_text.message("dashboard-try.values-refused", problems=" ".join(problems))
    if exc.status == 429:
        return "refused", agent_text.message("dashboard-try.too-many", tries=viewer.RUNS_PER_ADDRESS_PER_MINUTE)
    return "refused", agent_text.message("dashboard-try.refused", why=str(exc))


def _ended(job, trial) -> bool:
    """Whether the try's run ended, what its steps made forgotten, before the
    turn's Stop or clock (``providers.bound_ended``) and :data:`MAX_WAIT_S`;
    at either, the run is stopped (``Try.stop``) and the answer is False."""
    until = time.monotonic() + MAX_WAIT_S
    thread = getattr(job, "thread", None)
    while thread is not None and thread.is_alive():
        if providers.bound_ended() or time.monotonic() >= until:
            trial.stop.set()
            return False
        thread.join(timeout=LOOK_S)
    return True


def _drawn(source: str, settled: dict | None, previews: list | None, keys: dict) -> dict:
    """What the try says of *source*, a node a tile draws: its output as
    ``node.output.read`` gives it, with as many rows as a try shows
    (``upstream_schema.TRIED_ROWS``), or why there is none."""
    if previews:
        return {"nodeId": source, "output": node_outputs.output_of(
            [node_outputs.described(preview, keys, most=upstream_schema.TRIED_ROWS) for preview in previews])}
    if settled is None:
        # The values do not reach it: the tile shows its saved output.
        return {"nodeId": source, "status": "unchanged"}
    status = settled.get("status")
    if status in ("browser", "waiting"):
        return {"nodeId": source, "status": IN_THE_BROWSER}
    if status == "error":
        return {"nodeId": source, "status": "failed", "error": settled.get("said") or ""}
    if status == "skipped":
        return {"nodeId": source, "status": "skipped", "why": settled.get("said") or ""}
    return {"nodeId": source, "status": "unreadable"}


def _tiles(spec: dict, trial, rows: _Rows, keys: dict, *, templates, packages) -> dict:
    """The tiles of *spec*, the dashboard the try ran, each with what it
    draws (:func:`_drawn`), and the titles of those that need a browser."""
    from utk_curio.backend.app.projects import dashboard_payload

    tiles, browser = [], []
    for node in (spec.get("dataflow") or {}).get("nodes") or []:
        if not isinstance(node, dict) or not node.get("id") or not dashboard_payload.is_pinned(node):
            continue
        draws = [
            _drawn(source, trial.settled.get(source), rows.by_node.get(source), keys)
            for source in sorted(dashboard_payload.tile_source_node_ids(spec, [node["id"]], packages))
        ]
        title = labels.node_label(node, templates=templates)
        tiles.append({"nodeId": node["id"], "title": title, "drawsFrom": draws})
        if any(drawn.get("status") == IN_THE_BROWSER for drawn in draws):
            browser.append(title)
    record: dict = {"tiles": tiles}
    if browser:
        record["needTheBrowser"] = browser
    return record


def try_(spec: dict, params: dict, *, user_key: str, project_id: str, reader) -> tuple[str, str | dict]:
    """``dashboard.try`` of *spec*, the dataflow *project_id* as it is now:
    its dashboard run with the call's control values as an agent's try
    (``viewer.Try``), waited for within the turn's Stop and clock, and read
    tile by tile (:func:`_tiles`), for the person who asked: *reader*, else
    the request's account. ``("ok", its tiles)``, which
    ``tools._execute_dashboard_try`` writes as JSON, or a refusal that says
    what to change; a refused call runs nothing."""
    from flask import has_request_context

    from utk_curio.backend.app.execution import run_starter
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.app.runs.service import RunError

    asker = reader if reader is not None else askers.person()
    if not has_request_context() or asker is None:
        return "refused", agent_text.message("dashboard-try.no-request")
    values, problem = _values(params)
    if problem is not None:
        return "refused", problem
    keys_of = askers.keys_account(user_key, asker)
    # Raises when the store cannot be listed: nothing runs then.
    keys = askers.saved_key_values(keys_of)
    rows = _Rows()
    trial = viewer.Try(*agent_jobs.counted_as(keys_of), rows, run_starter.of(asker))
    try:
        started = viewer.start_viewer_run(_dashboard_of(asker, project_id), values, address="", trial=trial)
    except RunError as exc:
        return _refused(exc, viewer)
    if started["runId"] is None:
        return "ok", agent_text.message("dashboard-try.nothing-ran")
    if not _ended(viewer.REGISTRY.get_job(started["runId"]), trial):
        return "error", agent_text.message("dashboard-try.out-of-time")
    return "ok", _tiles(spec, trial, rows, keys, templates=template_labels(user_key, project_id),
                        packages=TemplateGrammars.for_account(user_key))
