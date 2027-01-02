"""What a server has of a setup's runs, as node code loads it with
``curio_load_runs``, in process and isolated.

The backend asks the server and keeps the files of its answer. A run's request
hands the sandbox the answer, the setup's document and each file's digest, and no
path. The sandbox checks it, puts the answer and the document into a folder of the
run's own, links the files there from where the backend keeps them, and the
function finds that folder by the setup it is given. The folder goes when the run
ends.

The isolated path runs here up to its fork, as in ``test_source_tiles.py``, whose
fixtures these are. ``test_isolation_linux.py`` runs the real one, from a store
the sandbox's start has closed.
"""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from utk_curio.common import server_runs
from utk_curio.sandbox.isolation import exec_folders, supervisor
from utk_curio.sandbox.tests.test_source_tiles import (  # noqa: F401 - the last five are fixtures
    _made_a_folder,
    _made_a_link,
    _Zygote,
    left_of_runs,
    same_file,
    exec_route,
    in_process,
    isolated,
    run,
)
from utk_curio.sandbox.util import staging

#: A setup's document, with what JSON can hold that two readers could write
#: otherwise.
DOCUMENT = {
    "hours": 2.0, "start": "né ✓ \u2028", "step": 1e-05, "most": 1e22, "cells": 2 ** 53 + 1, "none": None, "map": {},
    "runs": [{"name": "root", "rain": 1}, {"name": "wet", "from": "root", "rain": 2, "tags": []}],
}
SETUP = {"server": "localhost", "ensemble": DOCUMENT}
ROOT, WET = "0123456789abcdef", "fedcba9876543210"

GONE = "A file of the runs this node reads is no longer on Curio's server. Run this node again to get it again."
NO_INPUT = (
    "Give curio_load_runs an input of the node, such as input_0. Curio asks the server before the node runs."
)


@pytest.fixture
def keep(tmp_path, monkeypatch):
    """Keeps what a file of a run holds where the backend keeps it: its digest."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))

    def keep_one(data: bytes) -> str:
        sha256 = hashlib.sha256(data).hexdigest()
        path = server_runs.file_at(sha256)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(exec_folders.FIXED_MODE)
        return sha256

    return keep_one


def _told(run_id: str, name: str, files: dict[str, bytes], **words) -> dict:
    """What an answer says of a run with *files*."""
    return {"name": name, "from": None, "id": run_id, "state": "running", "new": True, "step": "model", "hours": 2,
            "done": len(files), "left_s": 60, "says": None, "files": [
                {"name": file, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
                for file, data in files.items()], **words}


def asked(*runs, document=DOCUMENT, server="localhost") -> dict:
    """What a run's request holds of one setup, as the backend makes it."""
    answer = {"protocol": 1, "version": "1.0.0", "runs": list(runs), "server": server}
    return {server_runs.digest(server, document): {
        "answer": answer, "document": document, "files": server_runs.files_of(answer),
    }}


#: Two runs, the second with the file of the first hour of the first.
HOURS = {"d01/00.txt": b"the first hour", "d01/01.txt": b"the second hour"}
TWO = (_told(ROOT, "root", HOURS), _told(WET, "wet", {"d01/00.txt": b"the first hour"}))


@pytest.fixture
def kept(keep) -> dict[str, Path]:
    """The store's own file of each thing the runs of :data:`TWO` hold."""
    return {data.decode(): server_runs.file_at(keep(data)) for data in HOURS.values()}


# ---- The request ----

def _changed(change) -> dict:
    """The request of :data:`TWO`, harmed by *change*, which gets what it holds
    of the one setup."""
    request = copy.deepcopy(asked(*TWO))
    [(digest, held)] = request.items()
    return change(digest, held) or request


def _with(run=None, file=None):
    """Another word of the answer's first run, or of its first file, and of the
    request's files alike."""
    def change(_digest, held):
        held["answer"]["runs"][0].update(run or {})
        held["answer"]["runs"][0]["files"][0].update(file or {})
        held["files"] = server_runs.files_of(held["answer"])

    return change


#: Requests of another shape than a run's, each wrong in one thing.
WRONG = {
    "a list": lambda _digest, held: [held],
    "a text": lambda _digest, _held: "localhost",
    "a setup of nothing": lambda digest, _held: {digest: None},
    "under another digest": lambda _digest, held: {"ab" * 32: held},
    "another document": lambda _digest, held: held.update(document={"hours": 3}),
    "no document": lambda _digest, held: held.pop("document") and None,
    "another server": lambda _digest, held: held["answer"].update(server="other.example.test"),
    "no server": lambda _digest, held: held["answer"].pop("server") and None,
    "no answer": lambda _digest, held: held.pop("answer") and None,
    "an answer of another shape": lambda _digest, held: held["answer"].update(protocol=2),
    "no files": lambda _digest, held: held.pop("files") and None,
    "fewer files than the answer": lambda _digest, held: held["files"][ROOT].popitem() and None,
    "another file than the answer's": lambda _digest, held: held["files"][ROOT].update({"d01/00.txt": "ab" * 32}),
    "a file of no run": lambda _digest, held: held["files"].update({"ab" * 8: {}}),
    "a file with a path that climbs": _with(file={"name": "../../../answer.json"}),
    "a file by a whole path": _with(file={"name": "/etc/passwd"}),
    "a file whose digest climbs": _with(file={"sha256": "../" * 21 + "a"}),
    "a run whose id climbs": _with(run={"id": "../../up"}),
}


@pytest.mark.parametrize("change", WRONG.values(), ids=WRONG)
def test_a_request_of_another_shape_is_refused_and_nothing_runs(change, exec_route, kept):  # noqa: F811
    request = _changed(change)

    with pytest.raises(server_runs.Unreadable):
        server_runs.handed(request)
    assert exec_route(server_runs=request) == (400, [])


def test_the_route_hands_on_what_servers_have_and_nothing_where_there_is_none(exec_route):  # noqa: F811
    request = asked(*TWO)

    assert exec_route(server_runs=request)[0] == exec_route()[0] == 200
    status, runs = exec_route(server_runs={})

    assert status == 200
    assert [of.get("server_runs", "none given") for of in runs] == [request, "none given", "none given"]


# ---- The folder ----

def test_a_setups_folder_holds_the_answer_the_document_and_the_stores_own_files(kept, tmp_path):
    request = {**asked(*TWO), **asked(_told(WET, "wet", {}), document={"hours": 1}, server=" LocalHost/")}

    folders = staging.stage_server_runs(request, tmp_path)

    first, second = (Path(folders[digest]) for digest in request)
    assert [first, second] == [tmp_path / "server_runs" / "0", tmp_path / "server_runs" / "1"]
    for folder, held in zip((first, second), request.values()):
        assert json.loads((folder / "answer.json").read_text(encoding="utf-8")) == held["answer"]
        assert json.loads((folder / "document.json").read_text(encoding="utf-8")) == held["document"]
    assert sorted(path.relative_to(first).as_posix() for path in first.rglob("*") if path.is_file()) == sorted([
        "answer.json", "document.json", f"{ROOT}/d01/00.txt", f"{ROOT}/d01/01.txt", f"{WET}/d01/00.txt",
    ])
    assert same_file(first / ROOT / "d01" / "00.txt", kept["the first hour"])
    assert same_file(first / WET / "d01" / "00.txt", kept["the first hour"])
    assert same_file(first / ROOT / "d01" / "01.txt", kept["the second hour"])
    assert sorted(path.name for path in second.iterdir()) == ["answer.json", "document.json"]
    made = [path for path in (tmp_path / "server_runs").rglob("*")]
    assert {path.stat().st_mode & 0o777 for path in made if path.is_dir()} == {0o755}
    assert {path.stat().st_mode & 0o777 for path in made if path.is_file()} == {0o644}


@pytest.mark.parametrize("change", [
    lambda path: path.unlink(), lambda path: path.write_bytes(b""),
    lambda path: path.parent.rename(path.parent.with_name("zz")), _made_a_link, _made_a_folder,
], ids=["gone", "empty", "in another folder", "a link", "a folder"])
def test_a_file_that_is_not_where_the_backend_keeps_it_stops_the_node_before_its_code(
    change, run, kept, workspace,  # noqa: F811
):
    change(kept["the first hour"])

    result = run("print('the code ran')\nreturn 1\n", server_runs=asked(*TWO))

    assert (result["stdout"], result["stderr"], result["output"]["path"]) == ([], GONE, "")
    assert left_of_runs(workspace) == []


def test_files_that_cannot_be_linked_stop_the_node_in_the_systems_words_and_name_no_path(
    run, kept, workspace, monkeypatch,  # noqa: F811
):
    def full(self, source, name, _new_name):
        raise OSError(errno.ENOSPC, "No space left on device", source.at(name))

    monkeypatch.setattr(exec_folders.Folder, "link_in", full)

    assert run("return 1\n", server_runs=asked(*TWO))["stderr"] == (
        "Curio could not give this node the files of its runs (No space left on device). Run this node again."
    )
    assert left_of_runs(workspace) == []


def test_a_run_in_process_with_no_room_for_its_folder_says_so_and_names_no_path(
    in_process, kept, monkeypatch,  # noqa: F811
):
    def full(*_args, **_options):
        raise OSError(errno.ENOSPC, "No space left on device", "/a/folder")

    monkeypatch.setattr(supervisor, "make_scratch_dir", full)

    assert in_process("return 1\n", server_runs=asked(*TWO))["stderr"] == (
        "Curio could not give this node the files of its runs (No space left on device). Run this node again."
    )


# ---- The function, either way ----

#: A node that says what it finds of its input's runs, and which files they are.
READS = """
import json, os
folder = curio_load_runs(input_0)
with open(os.path.join(folder, "answer.json"), encoding="utf-8") as file:
    answer = json.load(file)
with open(os.path.join(folder, "document.json"), encoding="utf-8") as file:
    document = json.load(file)
print(answer["server"], document == input_0["ensemble"])
for run in answer["runs"]:
    for file in run["files"]:
        path = os.path.join(folder, run["id"], file["name"])
        with open(path) as handle:
            print(run["name"], file["name"], handle.read(), os.stat(path).st_dev, os.stat(path).st_ino)
print(folder)
"""


def _setup_node() -> str:
    """The stored output of a node that gives the setup, with what stands beside
    it: a table, and texts."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb({**SETUP, "runs": pd.DataFrame({"run": ["root", "wet"]}), "files": {"run.txt": "a text"}})


@pytest.mark.parametrize("ends", ["return 1\n", "raise RuntimeError('it ends here')\n"], ids=["returns", "raises"])
def test_a_node_reads_its_inputs_runs_from_a_folder_that_goes_when_it_ends(ends, run, kept, workspace):  # noqa: F811
    result = run(READS + ends, _setup_node(), "dict", server_runs=asked(*TWO))

    def of(name: str, file: str, holds: str) -> str:
        its = kept[holds].stat()
        return f"{name} {file} {holds} {its.st_dev} {its.st_ino}"

    *said, folder = result["stdout"]
    assert said == [
        "localhost True", of("root", "d01/00.txt", "the first hour"), of("root", "d01/01.txt", "the second hour"),
        of("wet", "d01/00.txt", "the first hour"),
    ], result
    assert ("it ends here" in result["stderr"]) is ends.startswith("raise")
    assert (workspace / "exec-scratch").resolve() in Path(folder).resolve().parents
    assert not Path(folder).exists() and left_of_runs(workspace) == []
    assert {path.stat().st_nlink for path in kept.values()} == {1}


def test_the_setup_reads_the_same_to_the_backend_and_to_the_node(run, kept, monkeypatch):  # noqa: F811
    """The backend tells a setup by what ``/get`` gives of the stored output, and
    the function by the input of the node: two readers of one document."""
    from utk_curio.sandbox.app import api, app
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    document = {**DOCUMENT, "not a number": float("nan"), "deep": [[{"b": 1.0, "a": [True, False, -0.0]}]], "0": 0}
    held = save_to_duckdb({"server": "localhost", "ensemble": document, "runs": pd.DataFrame({"run": ["root"]})})
    monkeypatch.setattr(api, "_isolation_state", False)
    read = json.loads(app.test_client().get("/get", query_string={
        "fileName": held, "only": "server,ensemble", "maxRows": 1}).get_data())["data"]

    result = run(
        "print(len(curio_load_runs(input_0)) > 0)\nreturn 1\n", held, "dict",
        server_runs=asked(*TWO, document=read["ensemble"], server=read["server"]),
    )

    assert read["ensemble"]["hours"] == 2.0 and read["ensemble"]["not a number"] is None
    assert (result["stdout"], result["stderr"]) == (["True"], "")


def test_an_isolated_runs_request_names_the_folder_alone(isolated, kept):  # noqa: F811
    """The answer and the files can be megabytes, and a request is read a byte at
    a time."""
    request = asked(*TWO)

    isolated("return 1\n", server_runs=request)

    [sent] = _Zygote.requests
    [(digest, folder)] = sent["server_runs"].items()
    assert digest in request and folder == os.path.join(sent["scratch_dir"], "server_runs", "0")
    assert not any(path.name in json.dumps(sent) for path in kept.values())


#: What the function is given that is no setup it was asked about, each after a
#: line of its own.
OTHERS = {
    "nothing": "None", "a text": "'localhost'", "a table": "input_0['runs']", "a part of the input": "input_0['ensemble']",
    "an input the code changed": "{**input_0, 'server': 'other.example.test'}", "a list": "[input_0]",
    "a setup that is none": "{'server': object(), 'ensemble': object()}",
}


@pytest.mark.parametrize("argument", OTHERS.values(), ids=OTHERS)
def test_anything_but_an_input_curio_asked_about_is_refused_in_words(argument, run, kept):  # noqa: F811
    for servers in ({}, {"server_runs": asked(*TWO)}):
        result = run(f"return curio_load_runs({argument})\n", _setup_node(), "dict", **servers)

        assert f"ValueError: {NO_INPUT}" in result["stderr"], result
        assert result["output"]["path"] == ""
