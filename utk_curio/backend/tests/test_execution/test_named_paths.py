"""The folders and files outside Curio that a Python node's code names, as
``curio_data_path("<path>")`` (``execution/named_paths.py``): which paths those
are, what a look finds at one, and what an agent's check of such a node
(``runner.run_through_node``) hands the sandbox. The runs people start, and what
a dataflow opens with, are in ``test_runs/test_folder_out_of_date.py``.

The code under test is imported inside each test, so each fails by itself where
it is not there yet.
"""
from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from utk_curio.backend.app.execution import runner, runtime_journal
from utk_curio.backend.tests.test_execution.test_runner import KEY, PID, _chain_spec, _RecordingExec

#: Code, and the paths in it that Curio looks at before it runs.
NAMES = {
    "a-folder": ('import os\nreturn os.listdir(curio_data_path("/data/records"))', ["/data/records"]),
    "two-and-one-again": (
        'a, b = curio_data_path("/data/b"), curio_data_path("/data/a/one.csv")\nreturn curio_data_path("/data/b")',
        ["/data/a/one.csv", "/data/b"],
    ),
    "on-windows": (
        r'return curio_data_path("C:\\data\\records"), curio_data_path("D:/records")', [r"C:\data\records", "D:/records"],
    ),
    "as-raw-text": (r'return curio_data_path(r"\\server\records")', [r"\\server\records"]),
    "beside-a-dataset": ('return curio_data_path("/data/records"), curio_data_path("data.utk.trees")', ["/data/records"]),
    "of-40-the-first-32": (
        "\n".join(f'curio_data_path("/data/{n}")' for n in range(10, 50)), [f"/data/{n}" for n in range(10, 42)],
    ),
    "in-a-comment": ('# curio_data_path("/data/records")\nreturn 1', []),
    "in-a-text": ("return 'curio_data_path(\"/data/records\")'", []),
    "an-empty-widgets": ('if "":\n    return curio_data_path("")\nreturn 1', []),
    "put-together": ('folder = "/data"\nreturn curio_data_path(folder + "/records")', []),
    "not-from-the-root": ('return curio_data_path("records"), curio_data_path("~/records")', []),
    "code-that-does-not-parse": ('return curio_data_path("/data/records"', []),
}


@pytest.mark.parametrize("indent", ["", "    "], ids=["as-written", "as-a-play-posts-it"])
@pytest.mark.parametrize("code, named", list(NAMES.values()), ids=list(NAMES))
def test_the_paths_that_code_names(code, named, indent):
    from utk_curio.backend.app.datasets.domain.code_refs import local_paths_in_code

    assert sorted(local_paths_in_code("\n".join(indent + line for line in code.split("\n")))) == named


def _file(path: Path, text="{}") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _its(path: Path) -> list:
    """The size and the time of *path*, of a link its own."""
    its = os.lstat(path)
    return [its.st_size, its.st_mtime_ns]


def test_a_look_tells_a_folder_by_each_file_in_it_and_follows_no_link_there(tmp_path):
    from utk_curio.backend.app.execution.named_paths import look, problems

    records, elsewhere, empty = tmp_path / "records", tmp_path / "elsewhere", tmp_path / "empty"
    one, inside, _far = _file(records / "one.json"), _file(records / "2026" / "two.json"), _file(elsewhere / "far.json")
    empty.mkdir()
    links = [records / "a-folder", records / "a-file", records / "gone"]
    for link, target in zip(links, (elsewhere, elsewhere / "far.json", tmp_path / "nothing")):
        link.symlink_to(target)
    (tmp_path / "now").symlink_to(records)

    seen = look([str(path) for path in (records, one, empty, tmp_path / "now")])

    files = [["2026/two.json", *_its(inside)], ["one.json", *_its(one)], *([link.name, *_its(link)] for link in links)]
    assert seen[str(records)] == sorted(files)
    assert (seen[str(one)], seen[str(empty)]) == (_its(one), [])
    assert seen[str(tmp_path / "now")] == seen[str(records)], "a path that is itself a link names what it leads to"
    assert problems(seen) == []


def test_a_look_says_why_a_node_cannot_read_a_path(tmp_path, monkeypatch):
    from utk_curio.backend.app.execution import named_paths

    full, refused, broken = (tmp_path / name for name in ("full", "refused", "broken"))
    for folder in (full, refused, broken):
        for name in "abcd":
            _file(folder / f"{name}.json")
    _file(full / "deep" / "e.json")
    scandir, answers = os.scandir, {
        str(refused): PermissionError(errno.EACCES, "Permission denied", str(refused)),
        str(broken): OSError(errno.EIO, "Input/output error", str(broken)),
    }

    def asked(path):
        if str(path) in answers:
            raise answers[str(path)]
        return scandir(path)

    monkeypatch.setattr(os, "scandir", asked)
    monkeypatch.setattr(named_paths, "MOST_FILES", 3)
    paths = [str(path) for path in (tmp_path / "nothing", full, refused, broken)]

    assert named_paths.problems(named_paths.look(paths)) == [
        f"There is no folder or file at {tmp_path}/nothing on the computer Curio runs on.",
        f"{full} holds 5 files, and a node can name a folder of at most 3. Name a folder inside it.",
        f"Curio cannot read {refused}: Permission denied.",
        f"Curio cannot read {broken}: Input/output error.",
    ]
    monkeypatch.setattr(named_paths, "MOST_FILES", 5)
    assert len(named_paths.look([str(full)])[str(full)]) == 5, "a folder of as many files as one may hold was refused"


def test_a_folder_inside_that_curio_may_not_open_counts_by_its_own_time(tmp_path, monkeypatch):
    """A disk's own ``lost+found``, whose files the node's code cannot read
    either."""
    from utk_curio.backend.app.execution.named_paths import look

    one, closed = _file(tmp_path / "one.json"), tmp_path / "lost+found"
    closed.mkdir()
    scandir = os.scandir

    def asked(path):
        if str(path) == str(closed):
            raise PermissionError(errno.EACCES, "Permission denied", str(closed))
        return scandir(path)

    monkeypatch.setattr(os, "scandir", asked)

    assert look([str(tmp_path)]) == {str(tmp_path): [["lost+found/", *_its(closed)], ["one.json", *_its(one)]]}


# ---------------------------------------------------------------------------
# An agent's check of a node
# ---------------------------------------------------------------------------

LISTS = "import os\nreturn os.listdir({})"


def _reads(folder) -> dict:
    """A chain whose last node lists *folder*."""
    dataflow = _chain_spec(["above", "reads"])
    dataflow["dataflow"]["nodes"][1]["content"] = LISTS.format(f'curio_data_path("{folder}")')
    return dataflow


def _reads_a_widgets(folder) -> dict:
    """The same, with *folder* the value of the node's widget."""
    dataflow = _chain_spec(["above", "reads"])
    dataflow["dataflow"]["nodes"][1].update(content=LISTS.format("curio_data_path([!! folder !!])"), metadata={
        "widgets": [{"name": "folder", "type": "text", "default": "", "value": str(folder)}],
    })
    return dataflow


@pytest.mark.parametrize("make", [_reads, _reads_a_widgets], ids=["in-its-code", "in-its-widget"])
def test_an_agents_check_hands_a_node_the_folder_its_code_names(tmp_curio, tmp_path, make):
    """It alone, beside the datasets of the slice. A path is none of them: what
    the node printed is shown to whoever may read those."""
    records = _file(tmp_path / "records" / "one.json").parent
    exec_fn = _RecordingExec()

    report = runner.run_through_node(
        KEY, PID, make(records), "reads", exec_fn=exec_fn, dataset_paths={"data.utk.trees": "/trees.csv"},
    )

    assert report["ok"], report
    above, reads = (payload["dataset_paths"] for _endpoint, payload in exec_fn.calls)
    assert above == {"data.utk.trees": "/trees.csv"}
    assert reads == {**above, str(records): str(records)}
    assert runtime_journal.read_record(KEY, PID, "reads")["reads"]["datasets"] == ["data.utk.trees"]


def test_an_agents_check_of_a_node_whose_folder_is_not_there_stops_before_its_code(tmp_curio, tmp_path):
    """No other code would mend that, so its Solve asks for none
    (``downloadFailed``)."""
    exec_fn = _RecordingExec()

    report = runner.run_through_node(KEY, PID, _reads(tmp_path / "nothing"), "reads", exec_fn=exec_fn)

    assert len(exec_fn.calls) == 1, "the sandbox was sent the code of a node whose folder is not there"
    failed = report["nodes"]["reads"]
    assert (report["ok"], report["blocker"], failed["status"]) == (False, "reads", "error")
    assert failed["stderrTail"] == f"There is no folder or file at {tmp_path}/nothing on the computer Curio runs on."
    assert failed["downloadFailed"] is True


def test_an_agents_check_looks_at_no_path_where_files_come_through_the_data_catalog(tmp_curio, tmp_path, monkeypatch):
    """Whether something is there or not, the same request goes out."""
    records = _file(tmp_path / "records" / "one.json").parent

    def sent(folder) -> list:
        exec_fn = _RecordingExec()
        assert runner.run_through_node(KEY, PID, _reads(folder), "reads", exec_fn=exec_fn)["ok"]
        return [payload.get("dataset_paths") for _endpoint, payload in exec_fn.calls]

    assert sent(records) == [None, {str(records): str(records)}]

    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    assert sent(records) == sent(tmp_path / "nothing") == [None, None]
