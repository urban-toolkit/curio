"""Every run derives into a folder of its own (dataflow audit step 6).

A node that derives a file from one of a collection's files (a frame, a clip,
an overlay) writes it where ``curio_derived_file`` says, in the media folder
the backend hands its run. The stand-in node here, Draw, draws an overlay of
the committed street survey's first photo in the colour its code names, with
no tag, as a node whose package hashes no setting into the names it gives,
and returns the row it derived as a table the store holds, made in its run's
session, so a play or a save installs it as a run's output is installed.

- two plays of Draw with other code keep a file each, and each row's URL
  reads its own;
- two plays of the same code keep one output, the last one's, with its
  files: the first play's output still reads for an hour, then the sweep
  takes its session and its folder, the folder only once no saved output
  records it; two plays of other code keep both outputs, each with its own
  folder;
- a saved output keeps its files when its node runs again, past its kept
  output's days and the sweep, and loses them when its Data Catalog dataset
  is deleted; so does the output a dataflow's first save records from a play
  of the canvas before that save; a play whose save cannot read its rows now
  saves nothing, and the saved output keeps its record and its files;
- a play's files go with its kept output, and an invited editor's from his
  own media folder and from the owner's, where his result went too, with his
  kept output and with the dataflow;
- a kept output that hands on a saved output's rows keeps their files once
  the saved output goes, until it goes too; while the saved output's record
  cannot be read, a play that hands its rows on keeps no output, and its
  delete keeps their files for the sweep of runs' folders;
- two folders' files of one id keep a thumbnail each;
- whoever opens the dataflow reads the files its results name through it,
  the owner's and an invited editor's, by the media route and by the
  player's signed link, also while a saved output's record cannot be read,
  and its dashboard's page, with no sign-in, by the links it is given;
  through no dataflow, each account reads what it holds alone;
- where each account's node code runs as a system account of its own, a run
  of an editor's opens the files the owner's result names, a run of hers finds
  those of an editor's result in her own account, and whoever has only the link,
  and a hosted guest on a dataflow of Curio's, uses such a result too: the files
  it names come into their account before a run of theirs on it;
- Save a copy into another account brings the files its outputs name, those
  it saved and those its runs kept, an editor's copy and a copy by someone
  who has only the link alike; and the owner's save of an editor's result
  keeps its files in her account.

Names main lacks are imported inside the tests, so the module imports there
and each test fails on its own.
"""
from __future__ import annotations

import contextlib
import io
import json
import logging
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from utk_curio.backend.tests._support.result_copies import copied_here
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

CODE = "curio.builtin/python-computation"
#: The committed street survey: three photos and a video, in a folder of the repo.
SURVEY = "data.curio.storage-survey"
COLOURS = {"red": (200, 30, 30), "blue": (30, 30, 200)}
TOKENS = {
    "bob": "bob-token-for-derived-files", "carol": "carol-token-for-derived-files",
    "guest": "a-hosted-guests-token-for-derived-files",
}
REPO = Path(__file__).resolve().parents[4]


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


def _png(colour) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(buffer, "PNG")
    return buffer.getvalue()


def _tone(jpeg: bytes) -> str:
    """Whether a thumbnail is drawn from the red overlay or the blue one."""
    from PIL import Image

    with Image.open(io.BytesIO(jpeg)) as image:
        pixel = image.convert("RGB").getpixel((image.width // 2, image.height // 2))
    return "red" if pixel[0] > pixel[2] else "blue"


@pytest.fixture()
def survey(monkeypatch, client, user_and_token):
    """The committed street survey, which every account's Data Catalog
    holds, its source read where the repo keeps it: its first photo's id."""
    import pandas as pd

    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(REPO / "discovery"))
    _, token = user_and_token
    item = client.get(f"/api/datasets/{SURVEY}", headers=auth_headers(token))
    assert item.status_code == 200, item.get_data(as_text=True)
    index = pd.read_parquet(item.get_json()["path"])
    return index[index["kind"] == "image"]["file_id"].tolist()[0]


@pytest.fixture()
def sandbox(monkeypatch, survey):
    """The sandbox as Draw's runs meet it: a run draws the survey's first
    photo in the colour its code names, where ``curio_derived_file`` says in
    the media folder the backend sent, and answers the row it derived as a
    table the store holds, made in the run's session. Each row, in order. A
    run of After (``# hand on``) draws nothing and answers the first row
    drawn, as a node that hands on the rows it reads (a filter, a join). The
    sessions the backend asks it to forget are noted (``forgotten``)."""
    import pandas as pd

    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.util.collections import make_collection_helpers
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    state = SimpleNamespace(rows=[], made={}, forgotten=[])

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        if "# hand on" in body["code"]:
            handed = save_to_duckdb(pd.DataFrame([{"colour": "handed on", **state.rows[0]}]),
                                    node_id="after", session_id=body["session_id"])
            state.made[body["session_id"]] = handed
            return _Reply({"stdout": [], "stderr": "", "output": {"path": handed, "dataType": "dataframe"}})
        colour = body["code"].split("# colour ", 1)[1].split("\n", 1)[0].strip()
        derive = make_collection_helpers(None, {}, body.get("media_dir"))["curio_derived_file"]
        row = derive(SURVEY, survey, 0, "png", kind="image")
        Path(row["path"]).write_bytes(_png(COLOURS[colour]))
        state.rows.append(row)
        table = pd.DataFrame([{"colour": colour, **row}])
        made = save_to_duckdb(table, node_id="draw", session_id=body["session_id"])
        state.made[body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        if path.endswith("/copy"):
            return _Reply(copied_here(kwargs["data"]))
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state.made.get(s, "")]} for s in named}})
        state.forgotten.extend(named)
        return _Reply({"forgotten": len(named)})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    return state


def _play(client, sandbox, token, project_id, colour, *, save=False, node="draw", reuse=False):
    """A Play of Draw in *colour*, as the canvas posts one, on the dataflow
    *project_id*, or on a canvas not saved yet with none: the row it derived,
    the artifact its output is and its reply. *node* is another node with
    Draw's code. With *reuse* it may use a stored result, whose row is the
    last derived."""
    body = {
        "code": f"    # node draw\n    # colour {colour}\n    return input_0\n",
        "nodeType": CODE, "nodeId": node,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": save,
    }
    if reuse:
        body["reuseKept"] = True
    if project_id:
        body["dataflowId"] = project_id
    resp = client.post("/processPythonCode", data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    output = resp.get_json()["output"]
    assert output.get("path"), resp.get_json()
    return SimpleNamespace(row=sandbox.rows[-1], artifact=output["path"], reply=resp.get_json())


def _read(client, token, url):
    return client.get(url, headers={"Authorization": f"Bearer {token}"})


def _reads(client, token, url, colour) -> bool:
    """Whether *url* answers the overlay drawn in *colour* to *token*."""
    read = _read(client, token, url)
    return (read.status_code, read.data == _png(COLOURS[colour])) == (200, True)


def _kept_of(url: str):
    return parse_qs(urlparse(url).query).get("kept", [None])[0]


def _run_folder(row) -> Path:
    """The run's folder that holds *row*'s file: the one its URL names."""
    name = _kept_of(row["image_url"])
    return next(folder for folder in Path(row["path"]).parents if folder.name == name)


def _days_later(days: int) -> tuple:
    """``(prune's now, the sweep's now)`` *days* from now."""
    from utk_curio.backend.app.runs.models import naive_utc_now

    return naive_utc_now() + timedelta(days=days), time.time() + days * 24 * 3600


def _an_hour_on():
    """prune's now an hour and a minute from now: past the hour a replaced
    output still serves the pages and runs that read it."""
    from utk_curio.backend.app.runs.models import naive_utc_now

    return naive_utc_now() + timedelta(hours=1, minutes=1)


def _drawn_dataflow(client, sandbox, token, name="Overlays"):
    """A dataflow made by its first save, of Draw's output from a play of the
    canvas before it was saved, as the canvas saves one: its id, and that
    play (its row and its output's artifact)."""
    first = _play(client, sandbox, token, None, "red")
    resp = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": [{"id": "draw", "type": CODE}], "edges": []}},
        "outputs": [{"node_id": "draw", "filename": first.artifact, "data_type": "dataframe"}],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert [output["node_id"] for output in body["outputs"]] == ["draw"], body
    return body["id"], first


def _delete_dataset(client, token, project_id):
    """Delete the node Draw's saved output from the Data Catalog."""
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    resp = client.delete(f"/api/datasets/{computed_dataset_id('draw', project_id)}", headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _the_record() -> Path:
    """The one record of the runs' folders a saved output's rows name that
    the accounts' stores hold (``media_records.record_path``)."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install.media_records import MEDIA_SIDECAR_SUFFIX

    [record] = users_base().rglob(f"*{MEDIA_SIDECAR_SUFFIX}")
    return record


def _account(db, username: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKENS[username]))
    db.session.commit()
    return user


@pytest.fixture()
def people(db, user_and_token):
    alice, alice_token = user_and_token
    return SimpleNamespace(
        alice=alice, bob=_account(db, "bob"), carol=_account(db, "carol"),
        tokens={"alice": alice_token, **TOKENS},
    )


def _alices(client, people) -> str:
    """alice's dataflow of Draw, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    project_id = create_project(client, people.tokens["alice"], name="Street overlays")
    access.add_editor(people.alice, project_id, "bob")
    return project_id


# -- Two runs never share a file ------------------------------------------------

def test_two_plays_of_a_node_with_other_code_keep_a_file_each(client, user_and_token, sandbox):
    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")

    first = _play(client, sandbox, token, project_id, "red").row
    second = _play(client, sandbox, token, project_id, "blue").row

    assert Path(first["path"]).read_bytes() == _png(COLOURS["red"]), (
        f"the second play wrote over the first play's file: both at {second['path']}"
    )
    assert Path(second["path"]).read_bytes() == _png(COLOURS["blue"])
    assert first["image_url"] != second["image_url"], "both rows name one file"
    assert _reads(client, token, first["image_url"], "red"), _read(client, token, first["image_url"]).status_code
    assert _reads(client, token, second["image_url"], "blue"), _read(client, token, second["image_url"]).status_code


# -- How long a run's files live ----------------------------------------------------

def test_a_saved_output_keeps_its_files_when_its_node_runs_again_and_loses_them_with_its_dataset(
    client, user_and_token, sandbox,
):
    """A play saves Draw's red overlay. Two later plays save nothing. Past
    7 days the kept outputs of all but the last go, and the sweep
    runs: the saved output's file is as its play drew it, and reads. Its
    Data Catalog delete takes it."""
    from utk_curio.backend.app.runs import kept

    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    saved = _play(client, sandbox, token, project_id, "red", save=True).row
    _play(client, sandbox, token, project_id, "blue")
    _play(client, sandbox, token, project_id, "red")

    assert Path(saved["path"]).read_bytes() == _png(COLOURS["red"]), "a later play wrote over a saved output's file"
    prune_at, sweep_at = _days_later(kept.KEPT_DAYS + 1)
    assert kept.prune(now=prune_at) == 2
    kept.sweep_kept_media(now=sweep_at)
    assert Path(saved["path"]).read_bytes() == _png(COLOURS["red"]), "a saved output's file went with its kept output"
    assert _reads(client, token, saved["image_url"], "red"), _read(client, token, saved["image_url"]).status_code

    _delete_dataset(client, token, project_id)
    assert not Path(saved["path"]).exists(), "a deleted saved output's file stayed"
    assert _read(client, token, saved["image_url"]).status_code == 404


def test_the_first_save_keeps_the_files_of_a_play_made_before_it(client, user_and_token, sandbox):
    """A play of a canvas not saved yet draws red, the canvas's first save
    records that output, and a play with other code follows. The saved
    output's file stays as drawn, past 7 days and the sweep too, though no
    kept output ever named it, and its Data Catalog delete takes it at once."""
    from utk_curio.backend.app.runs import kept

    _, token = user_and_token
    project_id, first = _drawn_dataflow(client, sandbox, token)
    saved = first.row
    _play(client, sandbox, token, project_id, "blue")

    assert Path(saved["path"]).read_bytes() == _png(COLOURS["red"]), "a later play wrote over a saved output's file"
    prune_at, sweep_at = _days_later(kept.KEPT_DAYS + 1)
    kept.prune(now=prune_at)
    kept.sweep_kept_media(now=sweep_at)
    assert Path(saved["path"]).read_bytes() == _png(COLOURS["red"]), "a saved output's file went with the sweep"
    assert _reads(client, token, saved["image_url"], "red"), _read(client, token, saved["image_url"]).status_code

    _delete_dataset(client, token, project_id)
    assert not Path(saved["path"]).exists(), "a deleted saved output's file stayed"
    assert _read(client, token, saved["image_url"]).status_code == 404


def test_a_play_that_cannot_read_its_rows_now_saves_nothing_and_the_saved_output_keeps_its_record(
    client, user_and_token, sandbox, monkeypatch,
):
    """A play saves Draw's red overlay. A play with other code whose save
    meets an error reading its rows that says nothing of them, out of open
    files, saves nothing, and its reply says so: the saved output keeps its
    record, so its file outlives both plays' kept outputs, which go 7 days on
    as a third play follows them, and the other play's file goes with its
    own."""
    import errno
    import os

    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.util import saved_rows

    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    red = _play(client, sandbox, token, project_id, "red", save=True)
    record = _the_record()
    recorded = record.read_text(encoding="utf-8")

    def out_of_open_files(_path):
        raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))

    monkeypatch.setattr(saved_rows, "refs_in_parquet", out_of_open_files)
    blue = _play(client, sandbox, token, project_id, "blue", save=True)

    assert blue.reply["datasetDiagnostic"]["status"] == "failed", blue.reply["datasetDiagnostic"]
    assert sorted(users_base().rglob(f"*{media_records.MEDIA_SIDECAR_SUFFIX}")) == [record], (
        "a save that could not read its rows changed the records the store holds"
    )
    assert record.read_text(encoding="utf-8") == recorded
    _play(client, sandbox, token, project_id, "red")
    prune_at, _sweep_at = _days_later(kept.KEPT_DAYS + 1)
    assert kept.prune(now=prune_at) == 2
    assert Path(red.row["path"]).read_bytes() == _png(COLOURS["red"]), "the saved output's file went with a kept output"
    assert _reads(client, token, red.row["image_url"], "red"), _read(client, token, red.row["image_url"]).status_code
    assert not Path(blue.row["path"]).exists(), "the file of a play that saved nothing outlived its kept output"


def test_a_plays_files_go_with_its_kept_output(client, user_and_token, sandbox):
    """A week on, the last play's stay: they are the node's last result's."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    row = _play(client, sandbox, token, project_id, "red").row
    made_at = KeptStepOutput.query.filter_by(project_id=project_id).one().created_at
    last = _play(client, sandbox, token, project_id, "blue").row

    assert kept.prune(now=made_at + timedelta(days=kept.KEPT_DAYS + 1)) == 1

    assert not Path(row["path"]).exists(), "the play's overlay outlived its kept output"
    assert _read(client, token, row["image_url"]).status_code == 404
    kept.sweep_kept_media(now=time.time() + (kept.KEPT_DAYS + 1) * 24 * 3600)
    assert _reads(client, token, last["image_url"], "blue"), "the node's last result lost its overlay"


def _in_the_account_of(person, drawn: Path, by) -> Path:
    """Where *person*'s account holds the file *drawn*, which a run of *by*'s
    derived in his own."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    his, theirs = (media_dirs.media_work_root(str(each.id)) for each in (by, person))
    return theirs / drawn.relative_to(his)


def test_an_editors_files_go_from_his_media_folder_with_his_kept_output(client, people, sandbox):
    """And from alice's, where they came with his result."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput

    project_id = _alices(client, people)
    row = _play(client, sandbox, people.tokens["bob"], project_id, "red").row
    entry = KeptStepOutput.query.filter_by(project_id=project_id).one()
    assert entry.made_by == kept.account_private(people.bob.id), entry.made_by
    drawn = Path(row["path"])
    assert drawn.is_relative_to(media_dirs.media_work_root(str(people.bob.id))), drawn
    hers = _in_the_account_of(people.alice, drawn, people.bob)
    assert hers.read_bytes() == _png(COLOURS["red"]), "bob's overlay did not come into alice's account"
    made_at = entry.created_at
    last = Path(_play(client, sandbox, people.tokens["bob"], project_id, "blue").row["path"])

    assert kept.prune(now=made_at + timedelta(days=kept.KEPT_DAYS + 1)) == 1

    assert not drawn.exists() and not hers.exists(), "bob's overlay outlived his kept output"
    for held in (last, _in_the_account_of(people.alice, last, people.bob)):
        assert held.read_bytes() == _png(COLOURS["blue"]), "bob's last result lost its overlay"


def test_an_editors_files_go_from_his_media_folder_with_the_dataflow(client, people, sandbox):
    project_id = _alices(client, people)
    drawn = Path(_play(client, sandbox, people.tokens["bob"], project_id, "red").row["path"])
    hers = _in_the_account_of(people.alice, drawn, people.bob)
    assert drawn.is_file() and hers.is_file()

    resp = client.delete(f"/api/projects/{project_id}", headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code in (200, 204), resp.get_data(as_text=True)

    assert not drawn.exists() and not hers.exists(), "bob's overlay outlived the dataflow"


def _hand_on(client, token, project_id, artifact):
    """A Play of After on the dataflow *project_id*, which hands on the rows
    of its input, *artifact*, as the canvas posts it."""
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": "    # node after\n    # hand on\n    return input_0\n",
        "nodeType": CODE, "nodeId": "after", "dataflowId": project_id,
        "input": {"path": artifact, "dataType": "dataframe"}, "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["output"].get("path"), resp.get_json()


def test_a_kept_output_that_hands_on_a_saved_outputs_rows_keeps_their_files(client, user_and_token, sandbox):
    """The first save records Draw's red overlay, from a play of the canvas
    before it, which kept no output. A play of After hands that saved
    output's rows on and keeps its output, which names the folder they name:
    the overlay stays when the saved output is deleted from the Data Catalog,
    and goes with After's kept output, 7 days on, as After ran again with
    other code."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _, token = user_and_token
    project_id, first = _drawn_dataflow(client, sandbox, token)
    _hand_on(client, token, project_id, first.artifact)
    after = KeptStepOutput.query.filter_by(project_id=project_id, node_id="after").one()

    _delete_dataset(client, token, project_id)
    assert Path(first.row["path"]).read_bytes() == _png(COLOURS["red"]), (
        "deleting the saved output took the files a kept output that handed its rows on names"
    )
    assert _reads(client, token, first.row["image_url"], "red"), _read(client, token, first.row["image_url"]).status_code

    made_at = after.created_at
    _play(client, sandbox, token, project_id, "blue", node="after")
    assert kept.prune(now=made_at + timedelta(days=kept.KEPT_DAYS + 1)) == 1
    assert not Path(first.row["path"]).exists(), "the overlay outlived the last output that named it"


def test_no_output_is_kept_that_hands_on_a_saved_outputs_rows_while_its_record_cannot_be_read(
    client, user_and_token, sandbox, monkeypatch,
):
    """The first save records Draw's red overlay, from a play of the canvas
    before it. While the record of that saved output cannot be read, a play
    of After that hands its rows on keeps no output, which would not name
    the folder they name; once the record reads again, After's play keeps an
    output that names it."""
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.tests._support import folder_links

    _, token = user_and_token
    project_id, first = _drawn_dataflow(client, sandbox, token)
    record = _the_record()

    with monkeypatch.context() as refusing:
        met = folder_links.refused_at(refusing, record)
        _hand_on(client, token, project_id, first.artifact)

    assert met, "After's play never read the saved output's record"
    assert KeptStepOutput.query.filter_by(project_id=project_id, node_id="after").count() == 0, (
        "a play kept an output while the record of the saved output it hands on could not be read"
    )
    _hand_on(client, token, project_id, first.artifact)
    after = KeptStepOutput.query.filter_by(project_id=project_id, node_id="after").one()
    assert _kept_of(first.row["image_url"]) in json.loads(after.media_folders or "[]"), after.media_folders


@pytest.mark.parametrize("refused", ["the record", "its folder"])
def test_a_delete_keeps_the_runs_folders_its_record_names_while_it_cannot_be_read(
    client, user_and_token, sandbox, monkeypatch, caplog, refused,
):
    """The first save records Draw's red overlay, from a play of the canvas
    before it, which kept no output. Its Data Catalog delete while that
    record cannot be read, or the folder that holds it listed, removes the
    dataset but keeps the overlay, and the log says why; the sweep of runs'
    folders past 7 days takes it, as nothing names it any more."""
    from utk_curio.backend.app.datasets.application import mutations
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.tests._support import folder_links

    _, token = user_and_token
    project_id, first = _drawn_dataflow(client, sandbox, token)
    record = _the_record()

    with monkeypatch.context() as refusing, caplog.at_level(logging.WARNING, logger=mutations.__name__):
        met = folder_links.refused_at(refusing, record if refused == "the record" else record.parent)
        _delete_dataset(client, token, project_id)

    assert met, "the delete never read the saved output's record"
    assert not record.exists(), "the delete kept the saved output's dataset"
    assert Path(first.row["path"]).read_bytes() == _png(COLOURS["red"]), (
        "the delete removed a run's folder that a record it could not read names"
    )
    assert "its records could not all be read now" in caplog.text, caplog.text
    _prune_at, sweep_at = _days_later(kept.KEPT_DAYS + 1)
    kept.sweep_kept_media(now=sweep_at)
    assert not Path(first.row["path"]).exists(), "the sweep kept a run's folder nothing names any more"


# -- Identical runs share their files ------------------------------------------------

def test_a_play_of_the_same_code_replaces_the_last_ones_kept_output_and_files(client, user_and_token, sandbox):
    """Draw plays red twice on a saved dataflow: the same code on the same
    input, so the same key. The second play's kept output replaces the
    first's, which the sweep an hour on takes: one is left for the node, the
    sandbox forgets the first play's session, its run's folder goes and its
    row reads nothing, and the second play's row reads its own overlay. A
    node played again with nothing changed keeps one copy of its files."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    first = _play(client, sandbox, token, project_id, "red").row
    first_session = KeptStepOutput.query.filter_by(project_id=project_id, node_id="draw").one().session_id
    second = _play(client, sandbox, token, project_id, "red").row
    kept.prune(now=_an_hour_on())

    entries = KeptStepOutput.query.filter_by(project_id=project_id, node_id="draw").all()
    assert len(entries) == 1, f"two plays of the same code kept {len(entries)} outputs, not one"
    assert media_dirs.kept_media_name(entries[0].session_id) == _kept_of(second["image_url"]), (
        "the output left is not the last play's"
    )
    assert first_session in sandbox.forgotten, "the sandbox kept the replaced output's session"
    assert not _run_folder(first).exists(), "the replaced output's run folder stayed"
    assert _read(client, token, first["image_url"]).status_code == 404
    assert _reads(client, token, second["image_url"], "red"), _read(client, token, second["image_url"]).status_code


def test_a_replaced_output_reads_until_the_sweep_an_hour_on_takes_it(client, user_and_token, sandbox):
    """Draw plays red twice on a saved dataflow. The second play's request
    replaces the first play's kept output, but forgets no session and
    removes no folder: right after it, the first play's output still reads
    under its session and its overlay through its row's URL, while a reuse
    and a reopen pick the second's, and a sweep within the hour keeps it. The
    sweep an hour on takes its row, its session and its folder."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now

    user, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    first = _play(client, sandbox, token, project_id, "red").row
    made = KeptStepOutput.query.filter_by(project_id=project_id, node_id="draw").one()
    first_session, first_name, key = made.session_id, made.output_path, made.step_key
    second = _play(client, sandbox, token, project_id, "red").row
    later = KeptStepOutput.query.filter(
        KeptStepOutput.project_id == project_id, KeptStepOutput.session_id != first_session,
    ).one()

    assert sandbox.forgotten == [], f"the second play's request had the sandbox forget {sandbox.forgotten}"
    assert Path(first["path"]).is_file(), "the second play's request removed the first play's overlay"
    assert kept.account_session(user.id, first_name) == first_session, "the replaced output no longer reads"
    assert _reads(client, token, first["image_url"], "red"), _read(client, token, first["image_url"]).status_code
    assert kept.kept_output(project_id, key)[1] == json.loads(later.artifact_ids), "a reuse picked the replaced output"
    assert [(entry.step_key, entry.session_id) for entry in kept.dataflow_outputs(project_id)] == [
        (key, later.session_id),
    ], "a reopen picked the replaced output"
    assert kept.prune(now=naive_utc_now() + timedelta(minutes=59)) == 0, "a sweep within the hour took it"

    assert kept.prune(now=_an_hour_on()) == 1, "the sweep an hour on kept the replaced output"
    assert KeptStepOutput.query.filter_by(session_id=first_session).count() == 0
    assert first_session in sandbox.forgotten, "the sweep kept the replaced output's session"
    assert not _run_folder(first).exists(), "the sweep kept the replaced output's folder"
    assert _read(client, token, first["image_url"]).status_code == 404
    assert _reads(client, token, second["image_url"], "red"), _read(client, token, second["image_url"]).status_code


def test_a_replaced_outputs_files_stay_while_a_saved_output_records_them(client, user_and_token, sandbox):
    """Draw's red play is saved; a second play of the same code saves
    nothing. The first play's kept output is replaced, and the sweep an hour
    on takes it, but its run's folder stays, held by the saved output's
    record: the saved row and the new one each read their overlay. Deleting
    the saved output takes its folder, and, as deleting a node's saved output
    drops every output kept for the node (``kept.forget_node``), the second
    play's kept output and its folder too."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    saved = _play(client, sandbox, token, project_id, "red", save=True).row
    second = _play(client, sandbox, token, project_id, "red").row
    kept.prune(now=_an_hour_on())

    entries = KeptStepOutput.query.filter_by(project_id=project_id, node_id="draw").all()
    assert len(entries) == 1, f"two plays of the same code kept {len(entries)} outputs, not one"
    assert Path(saved["path"]).read_bytes() == _png(COLOURS["red"]), (
        "the saved output's file went with the kept output it replaced"
    )
    assert _reads(client, token, saved["image_url"], "red"), _read(client, token, saved["image_url"]).status_code
    assert _reads(client, token, second["image_url"], "red"), _read(client, token, second["image_url"]).status_code

    _delete_dataset(client, token, project_id)
    assert not _run_folder(saved).exists(), "a deleted saved output's run folder stayed"
    assert KeptStepOutput.query.filter_by(project_id=project_id, node_id="draw").count() == 0, (
        "deleting the node's saved output left an output kept for the node"
    )
    assert not _run_folder(second).exists(), "the node's kept output's run folder outlived its saved output's delete"
    assert _read(client, token, second["image_url"]).status_code == 404


def test_two_plays_of_other_code_keep_both_outputs_each_with_its_folder(client, user_and_token, sandbox):
    """Draw plays red, then blue: other code, so another key, and nothing is
    replaced. Both kept outputs stay, each naming the run's folder its row's
    URL names, which holds its own overlay."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _, token = user_and_token
    project_id = create_project(client, token, name="Overlays")
    first = _play(client, sandbox, token, project_id, "red").row
    second = _play(client, sandbox, token, project_id, "blue").row

    entries = KeptStepOutput.query.filter_by(project_id=project_id, node_id="draw").all()
    assert len({entry.step_key for entry in entries}) == len(entries) == 2, [entry.step_key for entry in entries]
    assert {media_dirs.kept_media_name(entry.session_id) for entry in entries} == {
        _kept_of(first["image_url"]), _kept_of(second["image_url"]),
    }, "the kept outputs do not name the folders their rows name"
    assert not {entry.session_id for entry in entries} & set(sandbox.forgotten), sandbox.forgotten
    assert Path(first["path"]).read_bytes() == _png(COLOURS["red"]), "the second play wrote over the first play's file"
    assert Path(second["path"]).read_bytes() == _png(COLOURS["blue"])
    assert _reads(client, token, first["image_url"], "red"), _read(client, token, first["image_url"]).status_code
    assert _reads(client, token, second["image_url"], "blue"), _read(client, token, second["image_url"]).status_code


# -- Who reads them ----------------------------------------------------------------

def test_two_folders_files_of_one_id_keep_a_thumbnail_each(client, user_and_token, survey, monkeypatch):
    """Two runs' folders hold an overlay of one id each, red and blue. Each
    is read twice in turn: each thumbnail is drawn once, from its own file,
    and served from where it was cached after that."""
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.util.collections import make_collection_helpers

    user, token = user_and_token
    rows = {}
    for colour in COLOURS:
        folder = media_dirs.derived_root(str(user.id), kept=media_dirs.kept_media_name(new_session_id()))
        row = make_collection_helpers(None, {}, str(folder))["curio_derived_file"](
            SURVEY, survey, 0, "png", kind="image",
        )
        Path(row["path"]).write_bytes(_png(COLOURS[colour]))
        rows[colour] = row
    assert rows["red"]["file_id"] == rows["blue"]["file_id"]
    drawn = []
    draw = media._render
    monkeypatch.setattr(media, "_render", lambda found, variant, target, *, account: (
        drawn.append(str(found.local)), draw(found, variant, target, account=account))[1])

    for _ in range(2):
        for colour, row in rows.items():
            thumb = _read(client, token, row["thumbnail"])
            assert thumb.status_code == 200, thumb.get_data(as_text=True)[:300]
            assert _tone(thumb.data) == colour

    assert len(drawn) == 2, f"each folder's thumbnail was drawn again once the other's was: {drawn}"


@pytest.mark.parametrize("ran", ["alice", "bob"], ids=["the-owners-run", "an-editors-run"])
def test_whoever_opens_the_dataflow_reads_the_files_its_results_name_through_it(client, people, sandbox, ran):
    """guard, the owner's rule: a play of alice's, or of bob's, whom she
    invited, draws the red overlay on her dataflow. alice, bob and carol, who
    has only the link, read it through the dataflow, as their canvases ask
    for it: by the media route, and by the signed link the player asks for.
    Through no dataflow, and through another, only whose account holds it does:
    its runner's, and hers, where bob's result went."""
    project_id = _alices(client, people)
    another = create_project(client, people.tokens["carol"], name="Another dataflow")
    row = _play(client, sandbox, people.tokens[ran], project_id, "red", save=ran == "alice").row
    through = f"{row['image_url']}&dataflowId={project_id}"

    for who in ("alice", "bob", "carol"):
        token = people.tokens[who]
        assert _reads(client, token, through, "red"), (who, _read(client, token, through).status_code)
        link = client.post(
            f"/api/datasets/{SURVEY}/media/{row['file_id']}/link", headers=auth_headers(token),
            query_string={"dataflowId": project_id, "kept": _kept_of(row["image_url"])},
        )
        assert link.status_code == 200, (who, link.get_data(as_text=True))
        played = client.get(f"{link.get_json()['url']}?variant=original")
        assert (played.status_code, played.data == _png(COLOURS["red"])) == (200, True), (who, played.status_code)
        alone = _read(client, token, row["image_url"]).status_code
        assert alone == (200 if who in ("alice", ran) else 404), (who, alone)
    assert _read(client, people.tokens["carol"], f"{row['image_url']}&dataflowId={another}").status_code == 404


def test_a_dashboards_card_shows_the_files_of_an_editors_result(client, people, sandbox, monkeypatch):
    """bob, whom alice invited, draws the red overlay on her dataflow, whose
    dashboard has a Simple View fed by Draw: a page with no sign-in shows
    the overlay by the link the dashboard gives it."""
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.app.projects import access

    made = client.post("/api/projects", data=json.dumps({
        "name": "Overlays", "outputs": [], "spec": {"dataflow": {
            "name": "Overlays",
            "nodes": [
                {"id": "draw", "type": CODE, "x": 0, "y": 0},
                {"id": "card", "type": "curio.builtin/vis-simple", "x": 300, "y": 0, "dashboardPinned": True},
            ],
            "edges": [{"id": "draw-card", "source": "draw", "target": "card"}],
        }},
    }), headers=auth_headers(people.tokens["alice"]))
    assert made.status_code == 201, made.get_data(as_text=True)
    project_id = made.get_json()["id"]
    access.add_editor(people.alice, project_id, "bob")
    his = _play(client, sandbox, people.tokens["bob"], project_id, "red")
    # His result as the sandbox's /get sends it: the row his run derived.
    table = {"dataType": "dataframe", "data": {column: [his.row[column]] for column in ("file_id", "image_url")}}
    monkeypatch.setattr(api_routes, "_sandbox_call", lambda method, path, **kwargs: _Reply(table))

    asked = client.post(f"/api/projects/{project_id}/dashboard/media", data=json.dumps({
        "fileName": his.artifact,
        "files": [{"datasetId": SURVEY, "fileId": his.row["file_id"], "kept": _kept_of(his.row["image_url"])}],
    }), headers={"Content-Type": "application/json"})

    assert asked.status_code == 200, asked.get_data(as_text=True)
    [link] = asked.get_json()["links"]
    shown = client.get(f"{link['url']}?variant=original")
    assert (shown.status_code, shown.data == _png(COLOURS["red"])) == (200, True), shown.status_code


@pytest.mark.parametrize("drew, runs, named, opened", [
    ("bob", "alice", [], []),
    ("alice", "bob", ["alice"], ["alice"]),
    ("alice", "alice", [], []),
    ("bob", "bob", ["alice"], []),
    ("alice", "carol", [], []),
    ("bob", "carol", [], []),
], ids=["the-owner-over-an-editors", "an-editor-over-the-owners", "the-owner-over-her-own", "an-editor-over-his-own",
        "by-the-link-over-the-owners", "by-the-link-over-an-editors"])
def test_a_members_run_is_given_the_files_of_another_members_result(
    client, people, sandbox, monkeypatch, drew, runs, named, opened,
):
    """guard, the owner's rule: where each account's node code runs as a
    system account of its own, a run of bob's, whom alice invited, over a row
    her run derived has that run's folder opened before it starts and names
    her account, as ``test_isolation_accounts_grants.py`` reads the file. Over
    a row its runner's own account holds the file of it opens nothing: one it
    derived itself, one bob's run derived for alice, or one carol, who has only
    the link, reads. bob's runs name alice's account whatever they read, for
    her packages."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.tests._support import folder_links

    keys = {who: str(getattr(people, who).id) for who in ("alice", "bob")}
    did = _what_runs_are_given(monkeypatch)
    project_id = _alices(client, people)
    with folder_links.confined(monkeypatch):
        drawn = _play(client, sandbox, people.tokens[drew], project_id, "red")
        did.clear()
        _hand_on(client, people.tokens[runs], project_id, drawn.artifact)
        folder = _kept_of(drawn.row["image_url"])
        holds = media_dirs.holders([str(getattr(people, runs).id), *(keys[who] for who in opened)], [folder])

    assert did == [*(("opened", keys[who], [folder]) for who in opened), ("ran for", [keys[who] for who in named])]
    assert holds, "no account the run was given holds the file its input names"


@pytest.mark.parametrize("apart", [True, False], ids=["each-account-apart", "all-accounts-as-one"])
def test_a_run_by_the_link_uses_a_result_that_names_files(client, people, sandbox, monkeypatch, apart):
    """alice drew the red overlay, and carol, who has only the link, runs the
    same node: she is shown alice's result, and nothing is drawn again, also
    where each account's node code runs as a system account of its own."""
    from utk_curio.backend.tests._support import folder_links

    project_id = _alices(client, people)
    with folder_links.confined(monkeypatch) if apart else contextlib.nullcontext():
        hers = _play(client, sandbox, people.tokens["alice"], project_id, "red")
        shown = _play(client, sandbox, people.tokens["carol"], project_id, "red", reuse=True)

    assert (shown.artifact, bool(shown.reply.get("reused"))) == (hers.artifact, True), shown.reply
    assert len(sandbox.rows) == 1, "carol's run drew the overlay again"


def _hosted_guest(db, monkeypatch) -> str:
    """The sign-in of a hosted guest, a guest of a Curio started with
    ``--deploy``."""
    from utk_curio.backend import config
    from utk_curio.backend.app.users.models import User, UserSession

    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    db.session.add(UserSession(user_id=guest.id, token=TOKENS["guest"]))
    db.session.commit()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    return TOKENS["guest"]


@pytest.mark.parametrize("runs, whose", [("carol", "alices"), ("guest", "alices"), ("guest", "curios")], ids=[
    "an-account", "a-hosted-guest", "a-hosted-guest-on-curios-dataflow",
])
def test_a_run_by_the_link_opens_the_files_of_the_owners_result_in_its_own_account(
    client, db, people, sandbox, monkeypatch, runs, whose,
):
    """Where each account's node code runs as a system account of its own.
    alice drew the red overlay, and carol and a hosted guest have only the
    link. A Play of theirs is shown her result, and their run of a node below
    it finds the file its row names in its own account, the guests' opened to
    a hosted guest's run. Nothing of alice's is opened to it. So it is on a
    dataflow of Curio's, whose result the guest's own copy shows."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.tests._support import curio_account, folder_links

    key = "guest" if runs == "guest" else str(people.carol.id)
    token = _hosted_guest(db, monkeypatch) if runs == "guest" else people.tokens["carol"]
    did = _what_runs_are_given(monkeypatch)
    if whose == "curios":
        owner, owners = curio_account.signed_in_as_curio()
        project_id = create_project(client, owners, name="Street overlays")
    else:
        owner, owners, project_id = people.alice, people.tokens["alice"], _alices(client, people)
    with folder_links.confined(monkeypatch):
        drawn = _play(client, sandbox, owners, project_id, "red")
        shown = _play(client, sandbox, token, project_id, "red", reuse=True)
        did.clear()
        _hand_on(client, token, project_id, drawn.artifact)
        place = Path(drawn.row["path"]).relative_to(media_dirs.media_work_root(str(owner.id)))
        own = media_dirs.media_work_root(key) / place

    assert (shown.artifact, bool(shown.reply.get("reused"))) == (drawn.artifact, True), shown.reply
    folder = _kept_of(drawn.row["image_url"])
    assert did == [*([("opened", "guest", [folder])] if runs == "guest" else []), ("ran for", [])]
    assert own.read_bytes() == _png(COLOURS["red"])


def test_an_agents_try_on_a_guests_copy_opens_the_files_of_curios_result(client, db, people, sandbox, monkeypatch):
    """A hosted guest's agents name the guest's copy by its own id. A step of
    their try (``dataflow_tries._Trial.execute``) below Curio's result finds
    the file its row names in the guests' account, as a Play of the guest's
    does."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.tests._support import curio_account, folder_links
    from utk_curio.common.kept_sessions import new_session_id

    token = _hosted_guest(db, monkeypatch)
    did = _what_runs_are_given(monkeypatch)
    curio, curios = curio_account.signed_in_as_curio()
    project_id = create_project(client, curios, name="Street overlays")
    with folder_links.confined(monkeypatch):
        drawn = _play(client, sandbox, curios, project_id, "red")
        own = curio_account.guest_writes(token, project_id)
        did.clear()
        with client.application.test_request_context(headers=auth_headers(token)):
            step = node_exec.NodeRun(
                code="    # node after\n    # hand on\n    return input_0\n", node_type=CODE, dataflow_id=own,
                input={"path": drawn.artifact, "dataType": "dataframe"}, save_output_dataset=False,
            )
            reply, _status = node_exec.execute_python_node(visitor_copies.guest_account(), new_session_id(), step)
        place = Path(drawn.row["path"]).relative_to(media_dirs.media_work_root(str(curio.id)))
        theirs = media_dirs.media_work_root("guest") / place

    assert reply["output"].get("path"), reply
    assert did == [("opened", "guest", [_kept_of(drawn.row["image_url"])]), ("ran for", [])]
    assert theirs.read_bytes() == _png(COLOURS["red"])


def _what_runs_are_given(monkeypatch) -> list:
    """What the runs are given from now on, in order: ``("opened", account,
    folders)`` for the runs' folders of an account opened before one starts,
    and ``("ran for", accounts)`` for one sent to the sandbox, with the
    accounts it names beside its runner's."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.tests._support import sandbox_reads

    run, open_folders, did = node_exec.sandbox_request, media_grants._open, []

    def ran(method, path, **kwargs):
        did.append(("ran for", json.loads(kwargs["data"]).get("library_keys", [])))
        return run(method, path, **kwargs)

    def opens(key, uid, folders, sweep):
        did.append(("opened", key, list(folders)))
        return open_folders(key, uid, folders, sweep)

    monkeypatch.setattr(node_exec, "sandbox_request", ran)
    monkeypatch.setattr(media_grants, "_open", opens)
    sandbox_reads.answered_here(monkeypatch)
    return did


@pytest.mark.parametrize("record_is", ["refused", "a-link"])
def test_a_record_no_read_opens_is_not_in_the_way_of_a_read_through_the_dataflow(
    client, people, sandbox, monkeypatch, record_is,
):
    """alice's play saves Draw's red overlay on her dataflow. While the
    record of that saved output cannot be read, or a link stands where it
    belongs, bob still reads the overlay and its thumbnail through her
    dataflow."""
    from utk_curio.backend.tests._support import folder_links

    project_id = _alices(client, people)
    row = _play(client, sandbox, people.tokens["alice"], project_id, "red", save=True).row
    through, thumbnail = (f"{row[field]}&dataflowId={project_id}" for field in ("image_url", "thumbnail"))
    record = _the_record()

    with monkeypatch.context() as refusing:
        if record_is == "refused":
            folder_links.refused_at(refusing, record)
        else:
            moved = record.with_name(f"{record.name}.moved")
            record.rename(moved)
            record.symlink_to(moved)
        read = _reads(client, people.tokens["bob"], through, "red")
        drawn = _read(client, people.tokens["bob"], thumbnail)

    assert read, _read(client, people.tokens["bob"], through).status_code
    assert drawn.status_code == 200, drawn.get_data(as_text=True)[:300]
    assert _tone(drawn.data) == "red"


def _saves_a_copy(client, token, project_id, outputs):
    """Save a copy of *project_id*, whose tab shows *outputs*, as the account
    *token* signs in to: Draw's output comes with it."""
    name = "Overlays (copy)"
    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "copy_of": project_id, "outputs": outputs,
        "spec": {"dataflow": {"name": name, "nodes": [{"id": "draw", "type": CODE}], "edges": []}},
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert [output["node_id"] for output in resp.get_json()["outputs"]] == ["draw"], resp.get_json()


@pytest.mark.parametrize("who", ["bob", "carol"], ids=["an-editors-copy", "a-copy-by-its-link"])
def test_save_a_copy_brings_the_files_of_a_result_the_dataflow_did_not_save(client, people, sandbox, who):
    """alice's play draws the red overlay on her dataflow, which saves
    nothing. bob, whom she invited, and carol, who has only the link, each
    save a copy with that result: its row reads the overlay in their own
    account, and goes on reading it once alice's result is gone."""
    from utk_curio.backend.app.runs import kept

    project_id = _alices(client, people)
    hers = _play(client, sandbox, people.tokens["alice"], project_id, "red")

    _saves_a_copy(client, people.tokens[who], project_id,
                  [{"node_id": "draw", "filename": hers.artifact, "data_type": "dataframe"}])
    assert kept.forget_node(project_id, "draw") == 1

    assert not Path(hers.row["path"]).exists()
    assert _reads(client, people.tokens[who], hers.row["image_url"], "red"), (
        _read(client, people.tokens[who], hers.row["image_url"]).status_code
    )


def test_the_owners_save_of_an_editors_result_keeps_its_files_in_her_account(client, people, sandbox):
    """bob, whom alice invited, draws the red overlay on her dataflow, and
    she saves it with his result. Her saved output reads the overlay in her
    account, and goes on reading it once she removes him and his result is
    gone."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import kept

    project_id = _alices(client, people)
    his = _play(client, sandbox, people.tokens["bob"], project_id, "red")

    resp = client.put(f"/api/projects/{project_id}", data=json.dumps({
        "outputs": [{"node_id": "draw", "filename": his.artifact, "data_type": "dataframe"}],
    }), headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    saved = resp.get_json()
    assert ([output["node_id"] for output in saved["outputs"]], saved["dataset_install_warnings"]) == (["draw"], []), saved
    access.remove_editor(people.alice, project_id, people.bob.id)
    assert kept.forget_node(project_id, "draw") == 1

    assert not Path(his.row["path"]).exists()
    assert _reads(client, people.tokens["alice"], his.row["image_url"], "red"), (
        _read(client, people.tokens["alice"], his.row["image_url"]).status_code
    )


def test_save_a_copy_into_another_account_brings_the_files_its_outputs_name(client, people, sandbox):
    """bob's dataflow saved Draw's red overlay. alice saves a copy of it into
    her account: the copy's row reads the overlay in her account, and goes on
    reading it once bob deletes his saved output."""
    project_id, first = _drawn_dataflow(client, sandbox, people.tokens["bob"], name="Bob's overlays")
    row = first.row
    shared = client.get(f"/api/projects/{project_id}/shared")
    assert shared.status_code == 200, shared.get_data(as_text=True)
    _saves_a_copy(client, people.tokens["alice"], project_id, shared.get_json()["outputs"])

    assert _reads(client, people.tokens["alice"], row["image_url"], "red"), (
        f"alice's copy reads no file of its saved output: {_read(client, people.tokens['alice'], row['image_url']).status_code}"
    )
    _delete_dataset(client, people.tokens["bob"], project_id)
    assert _reads(client, people.tokens["alice"], row["image_url"], "red"), (
        "the copy's file went with bob's saved output"
    )


# -- A copy's results, which its original did not save ---------------------------

def _drawing(client, people) -> str:
    """alice's dataflow of Draw, whose rows After hands on, with bob invited
    to edit it. Neither node saves its output to the Data Catalog."""
    from utk_curio.backend.app.projects import access

    resp = client.post("/api/projects", data=json.dumps({"name": "Overlays", "outputs": [], "spec": {"dataflow": {
        "name": "Overlays",
        "nodes": [
            {"id": "draw", "type": CODE, "content": "# node draw\n# colour red\nreturn input_0"},
            {"id": "after", "type": CODE, "content": "# node after\n# hand on\nreturn input_0"},
        ],
        "edges": [{"id": "draw-after", "source": "draw", "target": "after", "targetHandle": "in"}],
    }}}), headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    access.add_editor(people.alice, resp.get_json()["id"], "bob")
    return resp.get_json()["id"]


def _copied(client, people, project_id, who) -> str:
    """The copy *who* makes of alice's dataflow: her Duplicate, or the Save a
    copy of someone who opened it."""
    headers = auth_headers(people.tokens[who])
    if who == "alice":
        made = client.post(f"/api/projects/{project_id}/duplicate", headers=headers)
    else:
        shown = client.get(f"/api/projects/{project_id}/shared", headers=headers).get_json()
        made = client.post("/api/projects", headers=headers, data=json.dumps({
            "name": "Overlays (copy)", "spec": shown["spec"], "outputs": [], "copy_of": project_id,
        }))
    assert made.status_code == 201, made.get_data(as_text=True)
    return made.get_json()["id"]


def _opened(client, token, project_id) -> list:
    """The outputs the canvas of *token*, its owner's, opens *project_id*
    with: each node's, and whether it is marked out of date."""
    opened = client.get(f"/api/projects/{project_id}?results=last", headers=auth_headers(token))
    assert opened.status_code == 200, opened.get_data(as_text=True)
    return sorted((o["node_id"], o["filename"], bool(o.get("stale"))) for o in opened.get_json()["outputs"])


@pytest.mark.parametrize("ran, copies", [("alice", "carol"), ("bob", "carol"), ("bob", "alice")], ids=[
    "another-accounts-copy", "another-accounts-copy-of-an-editors-run", "her-duplicate-of-an-editors-run",
])
def test_a_copy_shows_the_files_of_its_results_from_its_owners_account(client, people, sandbox, ran, copies):
    """alice, or bob, whom she invited, ran both nodes. The copy opens with
    both outputs, and whoever opens it reads the overlay their rows name, once
    the original and its files are gone too."""
    project_id = _drawing(client, people)
    drawn = _play(client, sandbox, people.tokens[ran], project_id, "red")
    _hand_on(client, people.tokens[ran], project_id, drawn.artifact)
    shows = _opened(client, people.tokens["alice"], project_id)
    assert [node for node, _name, _stale in shows] == ["after", "draw"]

    copy_id = _copied(client, people, project_id, copies)
    gone = client.delete(f"/api/projects/{project_id}", headers=auth_headers(people.tokens["alice"]))
    assert gone.status_code in (200, 204), gone.get_data(as_text=True)

    assert not Path(drawn.row["path"]).exists(), "the original's file stayed in its runner's account"
    assert _opened(client, people.tokens[copies], copy_id) == shows
    for who in ("alice", "bob", "carol"):
        shown = f"{drawn.row['image_url']}&dataflowId={copy_id}"
        assert _reads(client, people.tokens[who], shown, "red"), (who, _read(client, people.tokens[who], shown).status_code)


@pytest.mark.parametrize("runs, named, opened", [("carol", [], []), ("bob", ["carol"], ["carol"])],
                         ids=["its-owners", "an-editors"])
def test_a_run_on_a_copy_is_given_the_files_of_the_copys_accounts_alone(
    client, people, sandbox, monkeypatch, runs, named, opened,
):
    """Where each account's node code runs as a system account of its own.
    carol saved a copy of alice's dataflow and invited bob to edit it: over
    the row alice's run derived, her runs open what came into her own account
    and his have that folder of hers opened, and neither is given alice's."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.tests._support import folder_links

    keys = {who: str(getattr(people, who).id) for who in ("alice", "carol")}
    did = _what_runs_are_given(monkeypatch)
    project_id = _drawing(client, people)
    with folder_links.confined(monkeypatch):
        drawn = _play(client, sandbox, people.tokens["alice"], project_id, "red")
        copy_id = _copied(client, people, project_id, "carol")
        access.add_editor(people.carol, copy_id, "bob")
        did.clear()
        _hand_on(client, people.tokens[runs], copy_id, drawn.artifact)

    folder = _kept_of(drawn.row["image_url"])
    assert did == [*(("opened", keys[who], [folder]) for who in opened), ("ran for", [keys[who] for who in named])]
