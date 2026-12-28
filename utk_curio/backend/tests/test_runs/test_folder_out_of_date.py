"""A node whose code names a folder outside Curio is out of date once a file
there is new, gone or changed.

Something else writes there: a simulation, sensors, a nightly export. The code
names the folder as ``curio_data_path("<path>")``, Curio looks at it before the
code runs and as the dataflow opens (``execution/named_paths.py``), and the
result is stored under what its run saw there (``runs/kept.py``).

- A file is new, gone, or of another size or time: the node opens out of date,
  and a Run All computes it and the node below it. What a link in the folder
  leads to counts for nothing, and a node can name one file.
- Nothing changed: the owner, an editor and the copies use the stored results.
  A result that only a copier's own page has opens out of date in the copy.
- What changes while the code runs is new the next time: in a folder, in a
  dataset, among a collection's files. What a node above wrote in the same run
  is there.
- A folder that is not there, or of 10,001 files, stops the node before its
  code, whose ``try`` changes nothing.
- A disk that does not answer: the dataflow opens after two seconds with the
  node out of date, and a run says what it waits for.
- Where files come through the Data Catalog, no such path is looked at.
- A node that names no folder keeps the key its result is stored under.

The sandbox is its own routes in this process (``computed``), or a fake
(``sandbox``) that keeps what it was sent. Names main lacks are imported inside
the tests, so each fails by itself there.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_copies_bring_results import _copy
from utk_curio.backend.tests.test_runs.test_first_use_downloads import _events
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _opens, _play
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import (  # noqa: F401 - computed is a fixture
    _copies_his_tab,
    _ran,
    _value,
    computed,
)
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people and sandbox are fixtures
    CODE,
    SURVEY,
    _a_collection,
    _a_dataset,
    _create,
    _edge,
    _listed,
    _node,
    _outputs,
    _run,
    _steps,
    people,
    sandbox,
)


def _file(path: Path, text: str = "{}") -> Path:
    """A file written at one time, whatever its *text*."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (1, 1))
    return path


@pytest.fixture()
def records(tmp_path) -> Path:
    """The folder: a file, one in a folder inside it, and a link to the first."""
    folder = tmp_path / "records"
    _file(folder / "one.json")
    _file(folder / "2026" / "two.json")
    (folder / "latest").symlink_to("one.json")
    return folder


def _lists(folder) -> str:
    """Code that returns the name of each file in *folder* and below it."""
    return (
        f'import os\nfolder = curio_data_path("{folder}")\n'
        "return sorted(os.path.relpath(os.path.join(at, name), folder)"
        " for at, _inside, names in os.walk(folder) for name in names)"
    )


def _chain(code: str) -> tuple[list, list]:
    """``reads``, with *code*, and ``count`` below it."""
    return [_node("reads", code), _node("count", "return len(input_0)")], [_edge("reads", "count")]


# ---------------------------------------------------------------------------
# What changes there
# ---------------------------------------------------------------------------

CHANGES = {
    "new": lambda folder: _file(folder / "three.json"),
    "new-in-a-folder-inside": lambda folder: _file(folder / "2026" / "three.json"),
    "gone": lambda folder: (folder / "one.json").unlink(),
    "of-another-size": lambda folder: _file(folder / "one.json", '{"hours": 6}'),
    "of-another-time": lambda folder: os.utime(folder / "one.json", (2, 2)),
    "a-link-that-moved": lambda folder: ((folder / "latest").unlink(), (folder / "latest").symlink_to("2026/two.json")),
}


@pytest.mark.parametrize("change", list(CHANGES.values()), ids=list(CHANGES))
def test_a_change_in_the_folder_puts_its_node_out_of_date_and_a_run_all_computes_it_and_the_node_below(
    client, people, computed, records, change,  # noqa: F811
):
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain(_lists(records)))
    assert _opens(client, alice, project_id) == (made, [])

    change(records)

    assert _opens(client, alice, project_id) == (made, ["reads"])
    assert computed() == ["reads", "count"], "opening the dataflow ran a node"
    now = _outputs(_run(client, alice, project_id))
    assert computed() == ["reads", "count"] * 2
    assert _value(client, alice, project_id, now["reads"]) == sorted(
        str(path.relative_to(records)) for path in records.rglob("*") if not path.is_dir()
    )
    assert _opens(client, alice, project_id) == (now, [])


def test_what_a_link_leads_to_counts_for_nothing_and_a_node_can_name_one_file(
    client, people, computed, records, tmp_path,  # noqa: F811
):
    alice, one = people.tokens["alice"], records / "one.json"
    far = _file(tmp_path / "elsewhere" / "far.json")
    (records / "far").symlink_to(far.parent)
    nodes = [_node("folder", _lists(records)), _node("file", f'return open(curio_data_path("{one}")).read()')]
    project_id, made = _ran(client, people, (nodes, []))

    _file(far, "changed")
    _file(far.parent / "new.json")
    assert _opens(client, alice, project_id) == (made, [])

    _file(records / "three.json")
    assert _opens(client, alice, project_id) == (made, ["folder"])

    _file(one, "changed")
    assert _opens(client, alice, project_id) == (made, ["file", "folder"])
    now = _outputs(_run(client, alice, project_id))
    assert _value(client, alice, project_id, now["file"]) == "changed"


def test_a_node_takes_its_folder_from_a_widget_and_can_ask_first_whether_it_is_empty(
    client, people, computed, records,  # noqa: F811
):
    alice = people.tokens["alice"]
    code = (
        "import os\nif [!! folder !!]:\n    return len(os.listdir(curio_data_path([!! folder !!])))\n"
        "return 'no folder yet'"
    )

    def spec(folder: str) -> tuple[list, list]:
        widget = {"name": "folder", "type": "text", "label": "Folder", "default": "", "value": folder}
        return [_node("reads", code, metadata={"widgets": [widget]})], []

    full, made = _ran(client, people, spec(str(records)))
    assert _value(client, alice, full, made["reads"]) == 3
    _file(records / "three.json")
    assert _opens(client, alice, full) == (made, ["reads"])

    empty, made = _ran(client, people, spec(""))
    assert _value(client, alice, empty, made["reads"]) == "no folder yet"
    assert _opens(client, alice, empty) == (made, [])


# ---------------------------------------------------------------------------
# What changes as a run goes on
# ---------------------------------------------------------------------------

def test_a_file_that_comes_while_the_code_runs_is_new_the_next_time(
    client, people, computed, records,  # noqa: F811
):
    """The code writes it itself here, once it has listed the folder, and not
    when it is there."""
    alice, late = people.tokens["alice"], str(records / "late.json")
    code = _lists(records).replace("return ", "found = ")
    code += f"\nif not os.path.exists({late!r}):\n    open({late!r}, 'w').close()\nreturn found"
    project_id, made = _ran(client, people, _chain(code))
    assert "late.json" not in _value(client, alice, project_id, made["reads"])

    assert _opens(client, alice, project_id) == (made, ["reads"])
    now = _outputs(_run(client, alice, project_id))

    assert "late.json" in _value(client, alice, project_id, now["reads"])
    assert _opens(client, alice, project_id) == (now, [])


def test_a_dataset_that_changes_while_the_code_runs_is_new_the_next_time(
    client, people, computed, tmp_path, monkeypatch,  # noqa: F811
):
    """One rule for all that a node reads."""
    alice = people.tokens["alice"]
    _reader, trees = _a_dataset(client, alice, tmp_path, monkeypatch)
    project_id = _create(client, alice, [_node("reads", f"""path = curio_data_path("{trees}")
rows = open(path).read()
if "ash" not in rows:
    with open(path, "a") as file:
        file.write("3,ash")
return rows""")])
    _listed(client, alice, project_id, trees)
    made = _outputs(_run(client, alice, project_id))
    assert "ash" not in _value(client, alice, project_id, made["reads"])

    assert _opens(client, alice, project_id) == (made, ["reads"])
    now = _outputs(_run(client, alice, project_id))

    assert "ash" in _value(client, alice, project_id, now["reads"])
    assert _opens(client, alice, project_id) == (now, [])


def test_a_collections_node_is_out_of_date_only_once_a_file_was_cached_as_it_ran(
    client, people, sandbox, tmp_path, monkeypatch,  # noqa: F811
):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.execution import node_exec

    alice = people.tokens["alice"]
    photo = media_dirs.media_work_root(str(people.alice.id)) / "objects" / SURVEY / "photo.jpg"
    node, _dataset = _a_collection(client, alice, tmp_path, monkeypatch)
    project_id = _create(client, alice, [node])
    made = _outputs(_run(client, alice, project_id))
    assert _opens(client, alice, project_id) == (made, []), "a collection's node is out of date as its run ends"

    def and_a_photo_is_cached(method, path, **asked):
        if path == "/exec":
            _file(photo)
        return sandbox(method, path, **asked)

    monkeypatch.setattr(node_exec, "sandbox_request", and_a_photo_is_cached)
    again = _outputs(_run(client, alice, project_id, target="step", fresh=True))

    assert _opens(client, alice, project_id) == (again, ["step"]), "its rows name no file cached as it ran"
    settled = _outputs(_run(client, alice, project_id))
    assert _opens(client, alice, project_id) == (settled, [])
    assert _outputs(_run(client, alice, project_id)) == settled != again


def test_a_node_finds_what_a_node_above_it_wrote_in_the_same_run(client, people, computed, records):  # noqa: F811
    alice = people.tokens["alice"]
    hands_over = f"open({str(records / 'three.json')!r}, 'w').close()\nreturn 1"
    nodes = [_node("hands-over", hands_over), _node("reads", _lists(records))]
    project_id, made = _ran(client, people, (nodes, [_edge("hands-over", "reads")]))

    assert "three.json" in _value(client, alice, project_id, made["reads"])
    assert _opens(client, alice, project_id) == (made, [])
    assert _outputs(_run(client, alice, project_id)) == made
    assert computed() == ["hands-over", "reads"]


# ---------------------------------------------------------------------------
# Who uses the results
# ---------------------------------------------------------------------------

def test_the_owner_an_editor_and_the_copies_use_the_results_until_the_folder_changes(
    client, people, computed, records,  # noqa: F811
):
    from utk_curio.backend.app.projects import access

    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id, made = _ran(client, people, _chain(_lists(records)))
    access.add_editor(people.alice, project_id, "bob")
    copies = [(alice, _copy(client, people, project_id, "alice")), (bob, _copy(client, people, project_id, "bob"))]

    for token, dataflow in [(alice, project_id), (bob, project_id), *copies]:
        assert _outputs(_run(client, token, dataflow)) == made
    assert computed() == ["reads", "count"], "a run computed what nothing changed"

    _file(records / "three.json")

    for token, dataflow in copies:
        assert _opens(client, token, dataflow) == (made, ["reads"])
    editors = client.get(
        f"/api/projects/{project_id}/shared", query_string={"results": "last"}, headers=auth_headers(bob),
    ).get_json()["outputs"]
    assert {output["node_id"]: bool(output.get("stale")) for output in editors} == {"reads": True, "count": False}
    now = _outputs(_run(client, bob, project_id))
    assert _outputs(_run(client, alice, project_id)) == now != made
    assert computed() == ["reads", "count"] * 2, "the owner's run computed again what the editor's did"


def test_a_file_that_comes_as_a_copy_is_made_puts_its_node_out_of_date_there(
    client, people, computed, records, monkeypatch,  # noqa: F811
):
    """The copy's results are told by the look the original's were found by."""
    from utk_curio.backend.app.execution import named_paths

    alice, look = people.tokens["alice"], named_paths.look
    project_id, made = _ran(client, people, _chain(_lists(records)))

    def and_a_file_comes(paths, **how):
        seen = look(paths, **how)
        _file(records / "three.json")
        return seen

    with monkeypatch.context() as patched:
        patched.setattr(named_paths, "look", and_a_file_comes)
        copy_id = _copy(client, people, project_id, "alice")

    assert _opens(client, alice, copy_id) == (made, ["reads"])


def test_what_a_copier_computed_from_the_folder_in_his_own_page_opens_out_of_date_in_his_copy(
    client, people, computed, records,  # noqa: F811
):
    """Nothing tells what his run saw there."""
    bob, code = people.tokens["bob"], f"# listed again\n{_lists(records)}"
    project_id, made = _ran(client, people, _chain(_lists(records)))
    his = _play(client, bob, project_id, "reads", content=f"# node reads\n{code}")

    copy_id = _copies_his_tab(client, people, project_id, _chain(code), ("reads", his))

    assert _opens(client, bob, copy_id) == ({**made, "reads": his}, ["count", "reads"])


def test_a_visitor_of_the_dashboard_gets_what_is_in_the_folder_as_their_step_takes_its_turn(
    client, people, computed, records, monkeypatch,  # noqa: F811
):
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.extensions import db

    kind = {"name": "kind", "type": "choice", "label": "Kind", "default": "all",
            "options": {"choices": ["all", "json"], "display": "radio"}}
    reads = _node("reads", f"kind = [!! kind !!]\n{_lists(records)}", dashboardPinned=True, metadata={"widgets": [kind]})
    chart = {"id": "chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True}
    project_id, _made = _ran(client, people, ([reads, chart], [_edge("reads", "chart")]))

    def computed_for_a_visitor() -> int:
        """How often the node ran for one who picks json."""
        before = len(computed())
        started = client.post(f"/api/projects/{project_id}/dashboard/runs", json={"values": {"reads": {"kind": "json"}}})
        assert started.status_code == 202, started.get_data(as_text=True)
        viewer.REGISTRY.get_job(started.get_json()["runId"]).thread.join(timeout=60)
        db.session.rollback()
        return len(computed()) - before

    assert [computed_for_a_visitor(), computed_for_a_visitor()] == [1, 0]
    _file(records / "three.json")
    assert [computed_for_a_visitor(), computed_for_a_visitor()] == [1, 0]

    bring, late = node_exec.with_its_tiles, records / "late.json"

    def and_a_file_comes(*of):
        """What a step does last before it waits for its turn."""
        _file(late)
        return bring(*of)

    _file(records / "four.json")
    with monkeypatch.context() as patched:
        patched.setattr(node_exec, "with_its_tiles", and_a_file_comes)
        assert computed_for_a_visitor() == 1
    assert computed_for_a_visitor() == 0, "the step's result was not stored by what its code saw"
    late.unlink()
    assert computed_for_a_visitor() == 1, "a visitor was shown a file that is gone"


def test_an_editor_reads_what_the_owners_run_of_the_node_printed(client, people, computed, records):  # noqa: F811
    """What a run printed shows to the members who may read each dataset it
    read, and a folder is none."""
    from utk_curio.backend.app.projects import access

    prints = f'import os\nprint(sorted(os.listdir(curio_data_path("{records}"))))\nreturn 1'
    project_id, _made = _ran(client, people, ([_node("reads", prints)], []))
    access.add_editor(people.alice, project_id, "bob")

    shown = client.get("/nodeRuntime", query_string={"dataflowId": project_id, "nodeId": "reads"},
                       headers=auth_headers(people.tokens["bob"]))

    assert shown.status_code == 200, shown.get_data(as_text=True)
    assert "one.json" in shown.get_json()["run"]["stdoutTail"]


# ---------------------------------------------------------------------------
# What a run or an open does not get to see
# ---------------------------------------------------------------------------

def _nothing(records) -> tuple[Path, str]:
    folder = records / "nothing"
    return folder, f"There is no folder or file at {folder} on the computer Curio runs on."


def _too_many(records) -> tuple[Path, str]:
    folder = records / "many"
    folder.mkdir()
    for number in range(10_001):
        (folder / f"{number}.json").touch()
    return folder, f"{folder} holds 10,001 files, and a node can name a folder of at most 10,000. Name a folder inside it."


@pytest.mark.parametrize("make", [_nothing, _too_many], ids=["not-there", "too-many-files"])
def test_a_folder_that_cannot_be_read_stops_its_node_before_the_code_which_cannot_hide_it(
    client, people, computed, records, make,  # noqa: F811
):
    alice, (folder, said) = people.tokens["alice"], make(records)
    tries = f'import os\ntry:\n    return os.listdir(curio_data_path("{folder}"))\nexcept Exception:\n    return []'

    steps = _steps(_run(client, alice, _create(client, alice, *_chain(tries))))

    assert (steps["reads"]["status"], steps["reads"].get("stderrTail")) == ("error", said)
    assert steps["count"]["status"] == "skipped"
    assert computed() == []


def _holds(monkeypatch) -> threading.Event:
    """A disk that answers no look until the event is set."""
    from utk_curio.backend.app.execution import named_paths

    answers, seen_at = threading.Event(), named_paths._seen_at

    def held(path, *, counts):
        assert answers.wait(60), "the test never let the disk answer"
        return seen_at(path, counts=counts)

    monkeypatch.setattr(named_paths, "_seen_at", held)
    return answers


def _tells(monkeypatch, then) -> None:
    """Calls *then* once a run said what it waits for, which is at once here."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.execution import named_paths

    say = left_out_files.say

    def said(message):
        say(message)
        # A look at a disk that answers is never late, however busy the machine.
        monkeypatch.setattr(named_paths, "ANSWERS_WITHIN_S", 60)
        then()

    monkeypatch.setattr(named_paths, "ANSWERS_WITHIN_S", 0.01)
    monkeypatch.setattr(left_out_files, "say", said)


def test_a_dataflow_opens_after_two_seconds_with_the_node_out_of_date_when_the_disk_does_not_answer(
    client, people, sandbox, records, monkeypatch,  # noqa: F811
):
    from utk_curio.backend.app.execution import named_paths

    alice = people.tokens["alice"]
    project_id = _create(client, alice, *_chain(_lists(records)))
    made = _outputs(_run(client, alice, project_id))
    answers, started = _holds(monkeypatch), time.monotonic()
    try:
        opened, took = _opens(client, alice, project_id), time.monotonic() - started
    finally:
        answers.set()

    assert opened == (made, ["reads"])
    assert named_paths.ANSWERS_WITHIN_S == 2 and took < 30, took


def test_a_run_says_that_it_waits_for_a_disk_that_does_not_answer(
    client, people, sandbox, records, monkeypatch,  # noqa: F811
):
    alice = people.tokens["alice"]
    _tells(monkeypatch, _holds(monkeypatch).set)

    run = _run(client, alice, _create(client, alice, *_chain(_lists(records))))

    assert run["status"] == "succeeded", run
    said = [step for kind, step in _events(client, alice, run["id"]) if kind == "step_progress"]
    assert [(step["nodeId"], step["message"]) for step in said] == [
        ("reads", f"Waiting for the disk to answer: {records}"), ("reads", ""),
    ]


def test_a_play_says_so_too(app, client, people, sandbox, records, monkeypatch):  # noqa: F811
    alice, waits, played = people.tokens["alice"], threading.Event(), []
    answers = _holds(monkeypatch)
    _tells(monkeypatch, waits.set)
    project_id = _create(client, alice, *_chain(_lists(records)))
    play = threading.Thread(target=lambda: played.append(_play(
        app.test_client(), alice, project_id, "reads", content=f"# node reads\n{_lists(records)}", progressId="play-0a1b2c",
    )))

    def said() -> str:
        return client.get("/processPythonCode/progress?play=play-0a1b2c", headers=auth_headers(alice)).get_json()["message"]

    play.start()
    try:
        assert waits.wait(30), "the play never said what it waits for"
        assert said() == f"Waiting for the disk to answer: {records}"
    finally:
        answers.set()
        play.join(60)
    assert played and said() == ""


@pytest.fixture()
def looks(records, monkeypatch) -> list:
    """What this process asks the disk about the folder, each time it does."""
    asked = []

    def told(ask):
        def asking(path=".", *args, **how):
            if str(path).startswith(str(records)):
                asked.append(str(path))
            return ask(path, *args, **how)

        return asking

    for name in ("listdir", "lstat", "scandir", "stat"):
        monkeypatch.setattr(os, name, told(getattr(os, name)))
    return asked


def test_a_run_looks_at_no_path_where_files_come_through_the_data_catalog(
    client, people, sandbox, records, looks, node_code_runs_as,  # noqa: F811
):
    alice = people.tokens["alice"]

    def sent(folder) -> dict:
        _run(client, alice, _create(client, alice, *_chain(_lists(folder))))
        return sandbox.bodies["reads"]["dataset_paths"]

    assert sent(records) == {str(records): str(records)} and looks
    looks.clear()
    node_code_runs_as(None)

    assert sent(records) == sent(records / "nothing") == {}
    assert looks == []


def test_a_dataflow_opens_with_no_look_at_a_path_where_files_come_through_the_data_catalog(
    client, people, sandbox, records, looks, node_code_runs_as,  # noqa: F811
):
    alice = people.tokens["alice"]
    project_id = _create(client, alice, *_chain(_lists(records)))
    made = _outputs(_run(client, alice, project_id))
    looks.clear()
    assert _opens(client, alice, project_id) == (made, []) and looks

    node_code_runs_as(None)
    made = _outputs(_run(client, alice, project_id))
    _file(records / "three.json")
    looks.clear()

    assert _opens(client, alice, project_id) == (made, [])
    assert looks == []


#: Code that names no folder, what it reads, and what its result was stored
#: under, and told to be made from, before a node could name one.
STORED = {
    "no-dataset": (
        "return 1", {},
        "18dafce92675901f9a0a876bd10d6ad6621ee5092b59c3c632f5d23f2c055787",
        "bd91b50f48db1445564dfc7844e07d9c5adb8c3d42601f14dc3c467830d23dcc",
    ),
    "a-dataset": (
        'return curio_load_data("data.utk.trees")', {"data.utk.trees": [9, 1_000_000_000]},
        "14993d47bd67db4a410f2584240aab74603e8cb79732e8e92c2fca5389eeac77",
        "3c41357771f216e3cbb94937c7300dab5adb8c3d42601f14dc3c467830d23dcc",
    ),
}


@pytest.mark.parametrize("code, read, key, made_from", list(STORED.values()), ids=list(STORED))
def test_a_result_stored_before_a_node_could_name_a_folder_is_still_used(
    tmp_path, monkeypatch, code, read, key, made_from,
):
    """guard: a node that names none keeps its key, so an update of Curio
    computes nothing again for it."""
    import utk_curio
    from utk_curio.backend.app.runs import kept

    monkeypatch.setattr(utk_curio, "__version__", "0")
    trees = _file(tmp_path / "trees.csv", "tree\nelm\n")

    datasets = kept.datasets_read(code, "", None, paths={dataset: str(trees) for dataset in read})

    call = kept.StepCall(code=code, engine="python", input={"path": "art-1", "dataType": "dataframe"}, slots=(0,))
    assert datasets == read
    assert kept.call_key(call, packages="p", node_type=CODE, datasets=datasets) == key
    assert kept.made_from(call, packages={}, node_type=CODE, datasets=datasets, made={"art-1": "a" * 64}) == made_from
