"""A dashboard's steps, and the reads of what they kept, are sent to the
sandbox as the account the steps run as (``sandbox/isolation/accounts.py``).

A step of a hosted guest's own copy's dashboard, or of their own new
dataflow's, serves that guest alone: it is sent as a hosted guest's run
(``"visitor": true``, ``exec_collections.visitors_run``), derives in the
guest's own folder, and a read of what it kept names the hosted guests'
account (``accounts.VISITORS_KEY``). A step of an example's own dashboard
runs the example's code for every visitor as the shared guest account,
derives in that account's folder, and a read of what it kept names that
account, whoever asks.

These tests use the example, the visitors, the stand-in sandbox and the new
dataflow of ``test_guest_dashboard_copy.py`` and
``test_guest_new_dataflow_dashboard.py``.
"""
from __future__ import annotations

from pathlib import Path

from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import VISITOR_A, VISITOR_B, _Reply
from utk_curio.backend.tests.test_projects.test_guest_dashboard_copy import (  # noqa: F401 - fixtures
    COPY_CODE,
    _change,
    _headers,
    _ran,
    app,
    dashboard,
    sandbox,
)
from utk_curio.backend.tests.test_projects.test_guest_new_dataflow_dashboard import mine  # noqa: F401 - fixture

#: What a read made for a hosted guest names as its account.
HOSTED_GUESTS_KEY = "visitors"


def _sent_once(sandbox) -> dict:
    """The body of the one run the stand-in sandbox was sent."""
    assert len(sandbox.runs) == 1, sandbox.runs
    _node, body = sandbox.runs[0]
    return body


def _folder_of(body) -> tuple:
    """The folders the run's own folder is in, below the store's folder:
    ``(visitors, <visitor>, kept)`` for a hosted guest's, ``(guest, media,
    kept)`` for the shared guest account's."""
    return Path(body["media_dir"]).parts[-4:-1]


def _named_by_reads(client, monkeypatch, dataflow, reads) -> list:
    """The account each read names, as the sandbox is asked for it: for each
    ``(sign_in, kept)`` of *reads*, the visitor signed in as *sign_in* reads
    the kept output *kept* on *dataflow*'s dashboard, by ``get``,
    ``get-preview`` and ``raster``."""
    from utk_curio.backend.app.api import routes as api_routes

    named = []

    def call(method, path, **kwargs):
        named.append(kwargs.get("account"))
        return _Reply({"dataType": "str", "data": "Month"})

    monkeypatch.setattr(api_routes, "_sandbox_call", call)
    for sign_in, kept in reads:
        for read in ("get", "get-preview", "raster"):
            resp = client.get(
                f"/api/projects/{dataflow}/dashboard/outputs/{read}",
                query_string={"fileName": kept.output_path}, headers=_headers(sign_in),
            )
            resp.get_data()
            resp.close()
    return named


def test_a_hosted_guests_copys_dashboard_steps_are_theirs_and_derive_in_their_own_folder(
    client, dashboard, sandbox,
):
    from utk_curio.backend.app.projects import visitor_copies

    example, _saved = dashboard
    _change(VISITOR_A, example, COPY_CODE)

    _ran(client, VISITOR_A, example, {"shade": {"period": "Month"}})

    sent = _sent_once(sandbox)
    assert sent.get("visitor") is True, sorted(sent)
    assert sent["user_key"] == GUEST_KEY
    assert _folder_of(sent) == ("visitors", visitor_copies.visitor_of(VISITOR_A), "kept"), sent["media_dir"]


def test_an_examples_own_dashboard_steps_are_the_guest_accounts_and_derive_in_its_folder(
    client, dashboard, sandbox,
):
    """B has no copy: the example's own dashboard runs for B as it runs for
    every visitor."""
    example, _saved = dashboard

    _ran(client, VISITOR_B, example, {"shade": {"period": "Month"}})

    sent = _sent_once(sandbox)
    assert "visitor" not in sent, sorted(sent)
    assert sent["user_key"] == GUEST_KEY
    assert _folder_of(sent) == (GUEST_KEY, "media", "kept"), sent["media_dir"]


def test_a_dashboards_reads_name_the_account_its_steps_ran_as(client, dashboard, sandbox, monkeypatch):
    """What A's copy's dashboard kept is read for the hosted guests' account,
    whose run made it; what the example's own dashboard kept is read for the
    shared guest account, for A as for B."""
    example, _saved = dashboard
    copy = _change(VISITOR_A, example, COPY_CODE)
    _ran(client, VISITOR_A, example, {"shade": {"period": "Month"}})
    _ran(client, VISITOR_B, example, {"shade": {"period": "Year"}})
    theirs = KeptStepOutput.query.filter_by(project_id=copy).one()
    examples = KeptStepOutput.query.filter_by(project_id=example).one()

    named = _named_by_reads(client, monkeypatch, example, [
        (VISITOR_A, theirs), (VISITOR_A, examples), (VISITOR_B, examples),
    ])

    assert named == [HOSTED_GUESTS_KEY] * 3 + [GUEST_KEY] * 6


def test_a_hosted_guests_new_dataflows_dashboard_steps_and_reads_are_theirs(client, mine, sandbox, monkeypatch):
    from utk_curio.backend.app.projects import visitor_copies

    _ran(client, VISITOR_A, mine, {"shade": {"period": "Month"}})

    sent = _sent_once(sandbox)
    assert sent.get("visitor") is True, sorted(sent)
    assert _folder_of(sent) == ("visitors", visitor_copies.visitor_of(VISITOR_A), "kept"), sent["media_dir"]
    kept = KeptStepOutput.query.filter_by(project_id=mine).one()
    assert _named_by_reads(client, monkeypatch, mine, [(VISITOR_A, kept)]) == [HOSTED_GUESTS_KEY] * 3
