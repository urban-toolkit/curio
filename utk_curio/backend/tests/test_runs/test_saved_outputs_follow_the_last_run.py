"""A dataflow's saved outputs, which its dashboard shows, are those of its last
run, whichever setting that run went back to.

``gpu`` is an Autark step that only a browser runs, below ``day``, which the
server runs. Run for March, for December, then for March again, it makes
March's rows again, and those keep the name the first run gave them
(``node_exec._reused``), whose artifact is older than December's. What a tab
records after a run, and what a save sends, is dated by the last run that made
it or reused it (``services._last_ran``), so March's output is the saved one
again. Dated by its artifact alone, it lost to December's: ``day`` was saved as
March's, which a run on the server records, and ``gpu`` stayed December's, on
one dashboard, while the owner's canvas showed March.

- the owner goes back to a day, on her dataflow and on a Duplicate of it: the
  record after the run saves that day's outputs, and so does a save;
- a tab left open on another day puts back neither an older output nor the one
  of the day gone back from, however late its record comes, and a dashboard
  visitor who looks at a day dates nothing;
- two people run one dataflow: an editor's run dates the outputs too, whoever
  made them, though only the owner's tab records them;
- a dataflow whose dashboard was left with two days before this was so is put
  right by a save alone.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _drew, _gpu
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people, sandbox and stored are fixtures
    _alices,
    _create,
    _edge,
    _node,
    _open,
    _outputs,
    _resave,
    _run,
    _saved,
    people,
    sandbox,
    stored,
)

#: What the browser makes of ``gpu`` on each day.
ROWS = {"March": "[1, 2]", "December": "[7, 8]"}


def _on(day: str) -> tuple:
    """The nodes and the edges of the dataflow set to *day*."""
    return (
        [_node("day", f"return '{day}'", saveOutputDataset=True), {**_gpu(), "saveOutputDataset": True}],
        [_edge("day", "gpu")],
    )


def _runs(client, token, project_id, day: str, *, owner=None) -> dict:
    """Set the dataflow to *day* and Run All, *token*'s: what their canvas
    holds then, ``{node: output}``. The server runs ``day``, and the page makes
    the rows of ``gpu`` and stores them. *owner*'s is the change of the day,
    which the doc of a shared dataflow takes from anyone who edits it."""
    _resave(client, owner or token, project_id, *_on(day))
    made = _outputs(_run(client, token, project_id))["day"]
    return {"day": made, "gpu": _drew(client, token, project_id, made, rows=ROWS[day])}


def _sent(holds: dict) -> str:
    return json.dumps({"outputs": [{"node_id": node, "filename": name} for node, name in holds.items()]})


def _records(client, token, project_id, holds: dict, *, status=200) -> None:
    """A tab that holds *holds* records it, as after each run and on File > Save."""
    resp = client.post(f"/api/projects/{project_id}/outputs", data=_sent(holds), headers=auth_headers(token))
    assert resp.status_code == status, resp.get_data(as_text=True)


def _saves(client, token, project_id, holds: dict) -> None:
    """A save that sends *holds*, as a program's does."""
    resp = client.put(f"/api/projects/{project_id}", data=_sent(holds), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)


@pytest.mark.parametrize("keeps", [_records, _saves], ids=["a-tabs-record", "a-save"])
@pytest.mark.parametrize("on", ["her-dataflow", "a-duplicate"])
def test_a_day_gone_back_to_is_the_one_saved_again(stored, client, user_and_token, on, keeps):  # noqa: F811
    _user, token = user_and_token
    project_id = _create(client, token, *_on("March"))
    march = _runs(client, token, project_id, "March")
    keeps(client, token, project_id, march)
    if on == "a-duplicate":
        copy = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(token))
        assert copy.status_code == 201, copy.get_data(as_text=True)
        project_id = copy.get_json()["id"]
    december = _runs(client, token, project_id, "December")
    keeps(client, token, project_id, december)
    assert _saved(client, token, project_id) == december

    again = _runs(client, token, project_id, "March")
    keeps(client, token, project_id, again)

    assert again == march, "the same rows did not keep the name they had"
    assert _open(client, token, project_id) == march
    assert _saved(client, token, project_id) == march, "the dashboard has another day than the canvas"


def test_an_old_tab_puts_back_no_day_but_the_last_one_run(stored, client, user_and_token):  # noqa: F811
    """Her second tab still holds the day before the last one run."""
    _user, token = user_and_token
    project_id = _create(client, token, *_on("March"))
    march = _runs(client, token, project_id, "March")
    _records(client, token, project_id, march)
    december = _runs(client, token, project_id, "December")
    _records(client, token, project_id, december)
    # A visitor picks March on the dashboard, whose step looks its result up.
    for name in march.values():
        assert kept.kept_reply(project_id, KeptStepOutput.query.filter_by(output_path=name).one().step_key)

    for keeps in (_records, _saves):
        keeps(client, token, project_id, march)
        assert _saved(client, token, project_id) == december, "an old tab put back the older output it holds"

    _records(client, token, project_id, _runs(client, token, project_id, "March"))
    for keeps in (_records, _saves):
        keeps(client, token, project_id, december)
        assert _saved(client, token, project_id) == march, "an old tab put back the day that was gone back from"


def test_a_late_record_does_not_take_the_place_of_a_day_run_since(stored, client, user_and_token):  # noqa: F811
    """The tab that ran December records it only once March, already on
    record, was run again."""
    _user, token = user_and_token
    project_id = _create(client, token, *_on("March"))
    march = _runs(client, token, project_id, "March")
    _records(client, token, project_id, march)
    december = _runs(client, token, project_id, "December")
    _records(client, token, project_id, _runs(client, token, project_id, "March"))

    _records(client, token, project_id, december)

    assert _saved(client, token, project_id) == march


def test_two_people_leave_the_day_that_either_of_them_ran_last(stored, client, people):  # noqa: F811
    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id = _alices(client, people, *_on("March"))
    march = _runs(client, alice, project_id, "March")
    _records(client, alice, project_id, march)

    december = _runs(client, bob, project_id, "December", owner=alice)
    _records(client, bob, project_id, december, status=404)
    assert _open(client, alice, project_id) == december
    _records(client, alice, project_id, december)
    assert _saved(client, alice, project_id) == december

    # He goes back to the day she ran, and is handed her results.
    assert _runs(client, bob, project_id, "March", owner=alice) == march
    _records(client, alice, project_id, _open(client, alice, project_id))
    assert _saved(client, alice, project_id) == march
    _records(client, alice, project_id, december)
    assert _saved(client, alice, project_id) == march, "her old tab put back the day he went back from"


def test_a_dashboard_left_with_two_days_is_put_right_by_a_save_alone(stored, client, user_and_token):  # noqa: F811
    """The dataflow as it was left before outputs were dated by their last
    run: March run last, ``day`` saved as March's and ``gpu`` as December's,
    dated by its artifact."""
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _produced_at, _user_dir_key

    user, token = user_and_token
    project_id, ukey = _create(client, token, *_on("March")), _user_dir_key(user)
    march = _runs(client, token, project_id, "March")
    _records(client, token, project_id, march)
    december = _runs(client, token, project_id, "December")
    _records(client, token, project_id, december)
    _runs(client, token, project_id, "March")
    with storage.spec_write_lock(ukey, project_id):
        storage.record_outputs(ukey, project_id, [{
            "node_id": "gpu", "filename": december["gpu"], "data_type": "dataframe",
            "produced_at": _produced_at(december["gpu"]),
        }])
    assert _saved(client, token, project_id) == {"day": march["day"], "gpu": december["gpu"]}

    _records(client, token, project_id, _open(client, token, project_id))

    assert _saved(client, token, project_id) == march
