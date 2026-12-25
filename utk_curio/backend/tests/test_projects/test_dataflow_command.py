"""``curio dataflow`` (``utk_curio/cli/dataflow.py``), typed as a person types it.

What it writes and sends goes to the app, served on a port. What a run says
comes from scripted answers here: ``test_frontend/test_cli_guide_e2e.py`` runs
the guide's commands, a run among them, on a whole stack.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import utk_curio.main as launcher
from utk_curio import shipped
from utk_curio.backend import config
from utk_curio.backend.app.execution.run_plan import is_interaction_edge
from utk_curio.backend.app.execution.workflow_spec import input_slot
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.schemas.responses import package_payload
from utk_curio.backend.app.users import routes
from utk_curio.backend.tests._support.served_app import served
from utk_curio.cli import dataflow

CODE = "curio.builtin/python-computation"


@pytest.fixture()
def typed(monkeypatch, capsys, tmp_path):
    """``typed("push", "roofs")``: the exit code of ``curio dataflow push roofs`` and what it says, in a new folder."""
    monkeypatch.chdir(tmp_path)

    def run(*words):
        monkeypatch.setattr("sys.argv", ["curio", "dataflow", *words])
        with pytest.raises(SystemExit) as end:
            launcher.main()
        code, said = end.value.code, capsys.readouterr().out
        return (1, code) if isinstance(code, str) else (code or 0, said)

    return run


@pytest.fixture()
def curio(app, typed, monkeypatch):
    """:func:`typed`, on a Curio with no accounts."""
    for module in (config, routes):
        monkeypatch.setattr(module, "CURIO_NO_AUTH", True)
    with served(app) as backend:
        yield lambda *words: typed(*words, "--backend-port", str(backend.port))


@pytest.fixture()
def two_folders(curio):
    """``mine`` and ``theirs``, two folders of one dataflow, as of a person and of whoever works on its canvas."""
    curio("new", "Roofs", "mine")
    curio("add", "mine", "python-computation", "Roofs")
    curio("push", "mine")
    curio("pull", "Roofs", "theirs")
    return Path("mine"), Path("theirs")


def _flow(folder) -> dict:
    return dataflow._read(Path(folder))[2]


def _edit(folder, title: str, /, **fields) -> None:
    """Change the node *title* in the folder's ``dataflow.json``."""
    path = Path(folder, "dataflow.json")
    graph = json.loads(path.read_text(encoding="utf-8"))
    next(node for node in graph["nodes"] if node["title"] == title).update(fields)
    path.write_text(json.dumps(graph), encoding="utf-8")


def _shipped_types() -> dict:
    folders = [manifest.parent for manifest in sorted(shipped.path("packages").glob("*/manifest.json"))]
    packages = [package_payload(load_package_manifest(folder)) for folder in folders]
    return dataflow._node_types(lambda *asked: {"packages": packages})


def test_a_dataflow_is_built_in_a_folder_and_pushed(curio):
    # With the mark some Windows editors start a file with.
    Path("largest.py").write_bytes(b"\xef\xbb\xbfreturn input_0.nlargest(2, 'area')\r\n")

    code, said = curio("new", "Roofs", "roofs")
    assert code == 0 and said.startswith("roofs: 0 nodes. Canvas: http://localhost:8080/dataflow/")
    assert Path("roofs", ".curio-pulled", ".gitignore").read_text(encoding="utf-8") == "*\n"
    curio("add", "roofs", "data-loading", "Green roofs")
    curio("add", "roofs", "Python Computation", "Largest roofs", "--code", "largest.py")
    assert curio("connect", "roofs", "Green roofs", "largest-roofs.py") == (0, "Largest roofs reads Green roofs as input_0\n")
    assert curio("connect", "roofs", "Green roofs", "Largest roofs") == (0, "Largest roofs reads Green roofs as input_1\n")
    assert curio("run", "roofs")[1].startswith("Push first. Not pushed yet:\n  Green roofs: added\n")
    code, said = curio("push", "roofs")
    assert (code, said.splitlines()[-1]) == (0, "  Green roofs -> Largest roofs: added"), said
    assert curio("push", "roofs") == (0, "Nothing to push.\n")

    assert curio("pull", "Roofs", "again")[0] == 0
    mine, landed = _flow("roofs"), _flow("again")
    for sent, kept in zip(mine["nodes"] + mine["edges"], landed["nodes"] + landed["edges"], strict=True):
        assert sent.items() <= kept.items()
    loader, largest = landed["nodes"]
    assert "[!! data !!]" in loader["content"] and loader["metadata"]["widgets"][0]["name"] == "data"
    assert (largest["type"], largest["content"]) == (CODE, "return input_0.nlargest(2, 'area')\r\n")
    assert [edge["targetHandle"] for edge in landed["edges"]] == ["in", "in_1"]


def test_a_push_lands_beside_what_others_changed(curio, two_folders):
    mine, theirs = two_folders
    _edit(theirs, "Roofs", x=900)
    curio("add", "theirs", "note", "Their note")
    assert curio("push", "theirs")[0] == 0

    _edit(mine, "Roofs", title="Green roofs")
    assert curio("push", "mine") == (0, "Pushed:\n  Green roofs: title\n")
    (mine / "roofs.py").write_text("return 2\n", encoding="utf-8")
    assert curio("push", "mine") == (0, "Pushed:\n  Green roofs: code\n")

    os.utime(mine / "roofs.py", (0, 0))
    assert curio("pull", "mine")[0] == 0
    assert (mine / "roofs.py").stat().st_mtime == 0, "a pull cut short must not cut code nobody changed"
    roofs, note = _flow(mine)["nodes"]
    assert (roofs["title"], roofs["content"], roofs["x"], note["title"]) == ("Green roofs", "return 2\n", 900, "Their note")
    assert json.loads((mine / "dataflow.json").read_text(encoding="utf-8"))["nodes"][0]["file"] == "roofs.py"


def test_code_changed_on_both_sides_is_refused_by_its_nodes_name(curio, two_folders):
    mine, theirs = two_folders
    (theirs / "roofs.py").write_text("return 'theirs'", encoding="utf-8")
    curio("push", "theirs")
    (mine / "roofs.py").write_text("return 'mine'", encoding="utf-8")

    code, said = curio("push", "mine")

    assert code == 1 and said.startswith("Nothing was changed.") and said.endswith(": Roofs/content"), said
    assert curio("pull", "mine") == (1, "Push first. Not pushed yet:\n  Roofs: code")
    assert (mine / "roofs.py").read_text(encoding="utf-8") == "return 'mine'"


@pytest.mark.parametrize("pushes", [1, 2])
def test_a_removed_node_goes_with_its_file_and_its_connections(curio, two_folders, pushes):
    mine, theirs = two_folders
    curio("add", "theirs", "python-computation", "Roofs")
    curio("connect", "theirs", "roofs.py", "roofs-2.py")
    curio("push", "theirs")
    curio("pull", "mine")
    graph = json.loads((theirs / "dataflow.json").read_text(encoding="utf-8"))
    (theirs / "dataflow.json").write_text(json.dumps({**graph, "nodes": graph["nodes"][1:]}), encoding="utf-8")
    removed, added = ["  Roofs: removed", "  Roofs -> Roofs: removed"], ["  City roofs: added", "  City roofs -> Roofs: added"]
    if pushes == 2:
        code, said = curio("push", "theirs")
        assert (code, said.splitlines()) == (0, ["Pushed:", *removed])
    curio("add", "theirs", "python-computation", "City roofs")
    assert curio("connect", "theirs", "City roofs", "Roofs") == (0, "Roofs reads City roofs as input_0\n")
    code, said = curio("push", "theirs")
    assert (code, sorted(said.splitlines()[1:])) == (0, sorted(added if pushes == 2 else removed + added)), said

    curio("pull", "mine")
    assert sorted(path.name for path in mine.iterdir()) == [
        ".curio-pulled", "city-roofs.py", "dataflow.json", "roofs-2.py"]


def test_with_accounts_the_commands_sign_in_as_the_account_a_file_names(app, client, typed, monkeypatch):
    monkeypatch.setattr(routes, "CURIO_NO_AUTH", False)
    client.post("/api/auth/signup", json={"name": "Alice", "username": "alice", "password": "password123"})
    Path("alice.json").write_text('{"identifier": "alice", "password": "password123"}', encoding="utf-8")
    with served(app) as backend:
        words = ("new", "Roofs", "roofs", "--backend-port", str(backend.port))
        assert typed(*words) == (1, "Auto guest signin is unavailable.")
        assert not Path("roofs").exists()
        assert typed(*words, "--sign-in", "alice.json")[0] == 0


@pytest.fixture()
def curios_roofs(client, curio):
    """The id of a dataflow of Curio's, Roofs, beside one of the person's own that is called so too."""
    from utk_curio.backend.tests._support.curio_account import curios_dataflow

    nodes = [{"id": "a", "type": CODE, "title": "Shipped", "content": "return 1", "x": 0, "y": 0}]
    made = curios_dataflow(client, {"name": "Roofs", "spec": {"dataflow": {"name": "Roofs", "nodes": nodes, "edges": []}}})
    curio("new", "Roofs", "mine")
    return made


def test_curios_dataflows_are_listed_as_curios_and_a_name_means_ones_own_first(curio, curios_roofs):
    mine = json.loads(Path("mine", ".curio-pulled", "dataflow.json").read_text(encoding="utf-8"))["id"]

    assert curio("list") == (0, f"{mine} Roofs\n{curios_roofs} Roofs (Curio's)\n")
    curio("pull", "Roofs", "by-name")
    curio("pull", curios_roofs, "by-id")

    assert _flow("by-name")["nodes"] == []
    assert [node["title"] for node in _flow("by-id")["nodes"]] == ["Shipped"]


@pytest.mark.parametrize("accounts", [True, False], ids=["with-accounts", "without"])
def test_one_of_curios_is_pulled_and_neither_changed_nor_run(curio, client, curios_roofs, monkeypatch, accounts):
    """It brings the folder up to date too. What would change or run it says to copy it first, but a run on a Curio
    without accounts, which is Curio's own there (``test_local_curios_results.py``)."""
    from utk_curio.backend.app.runs import service

    if accounts:
        for module in (config, routes):
            monkeypatch.setattr(module, "CURIO_NO_AUTH", False)
        client.post("/api/auth/signup", json={"name": "Alice", "username": "alice", "password": "password123"})
        Path("alice.json").write_text('{"identifier": "alice", "password": "password123"}', encoding="utf-8")
        typed = curio

        def curio(*words):
            return typed(*words, "--sign-in", "alice.json")
    assert curio("pull", f"http://localhost:8080/dataflow/{curios_roofs}", "theirs")[0] == 0
    assert curio("pull", "theirs")[0] == 0

    def starts(**asked):
        raise service.RunError(f"{asked['project_id']} starts.", 409)

    monkeypatch.setattr(service.runs_repo, "create_run", starts)
    ran = curio("run", "theirs")
    _edit("theirs", "Shipped", title="Mine")
    pushed = curio("push", "theirs")

    for code, said in (ran, pushed) if accounts else (pushed,):
        assert code == 1 and "This is Curio's dataflow." in said and "opy it to your account" in said, said
    if not accounts:
        assert ran == (1, f"{curios_roofs} starts.")


def test_every_shipped_dataflow_goes_to_a_folder_and_back_unchanged(tmp_path):
    types, seen = _shipped_types(), 0
    for path in sorted(shipped.path("docs/examples").rglob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        flow = spec.get("dataflow") if isinstance(spec, dict) else None
        if not isinstance(flow, dict):
            continue
        seen += 1
        folder = tmp_path / str(seen)
        dataflow._write(folder, "an-id", flow, types)
        parts = {part: flow[part] for part in ("task", "nodes", "edges") if part in flow}
        assert dataflow._read(folder) == ("an-id", parts, parts), path
        names = sorted(file.name for file in folder.iterdir())
        dataflow._write(folder, "an-id", flow, types)
        assert sorted(file.name for file in folder.iterdir()) == names, path
        for edge in flow["edges"]:
            assert is_interaction_edge(edge) == (edge.get("type") == "Interaction"), (path, edge)
            assert is_interaction_edge(edge) or dataflow._input(edge) == input_slot(edge), (path, edge)
    assert seen > 60


def test_a_file_is_named_for_its_node_and_keeps_its_name(tmp_path):
    types = _shipped_types()
    nodes = [{"id": key, "type": CODE, "content": key} for key in "abc"]
    dataflow._write(tmp_path, "an-id", {"nodes": nodes, "edges": []}, types)
    chart = {"id": "d", "type": "curio.builtin/vis-vega", "title": "Dataflow", "content": "{}"}
    script = {"id": "e", "type": "curio.builtin/js-computation", "title": "Árvores: 1/2", "content": "return 1"}
    note = {"id": "f", "type": "curio.builtin/note", "title": "...", "content": "Read me"}
    dataflow._write(tmp_path, "an-id", {"nodes": [*nodes[1:], chart, script, note], "edges": []}, types)

    graph = json.loads((tmp_path / "dataflow.json").read_text(encoding="utf-8"))
    assert [node["file"] for node in graph["nodes"]] == [
        "python-computation-2.py", "python-computation-3.py", "dataflow-2.json", "árvores-1-2.js", "node.md"]
    assert not (tmp_path / "python-computation.py").exists()


@pytest.mark.parametrize("file", ["gone.py", "link.py", "../secret.py", "/etc/hosts"])
def test_a_push_reads_only_files_of_its_folder(typed, file):
    folder = Path("roofs")
    dataflow._write(folder, "an-id", {"nodes": [{"id": "a", "type": CODE, "title": "Roofs", "content": "1"}], "edges": []}, {})
    Path("secret.py").write_text("a secret", encoding="utf-8")
    (folder / "link.py").symlink_to(Path("secret.py").resolve())
    _edit(folder, "Roofs", file=file)
    assert typed("push", "roofs") == (1, f"{folder / file}, the code of Roofs, is not a file in roofs.")


@pytest.fixture()
def scripted(typed, monkeypatch):
    """``scripted(answers)``: the calls the commands then make, each answered by its path."""
    def script(answers: dict) -> list:
        asked = []
        monkeypatch.setattr(dataflow, "_signed_in", lambda args: lambda *call: (
            asked.append(call), answers[call[1].split("?")[0]])[1])
        return asked

    roofs = {"id": "a", "type": CODE, "title": "Roofs", "content": "return 1", "x": 0, "y": 0}
    dataflow._write(Path("roofs"), "an-id", {"nodes": [roofs], "edges": []}, {})
    return script


def _ran(status: str, /, **step) -> dict:
    """A run of that status, of one step."""
    step = {"nodeId": "a", "label": "Roofs", "stdoutTail": None, "stderrTail": None, "skipReason": None, **step}
    return {"id": "a-run", "status": status, "steps": [step]}


@pytest.mark.parametrize("ended, code, said", [
    (_ran("succeeded", status="ok", stdoutTail="✓ 3 rows\n"), 0, "Roofs: done\n  ✓ 3 rows\n"),
    (_ran("succeeded", status="ok", reusedMadeAt="2026-12-24T15:12:00Z"), 0,
     "Roofs: done, with the stored result of 2026-12-24T15:12:00Z\n"),
    (_ran("failed", status="error", stderrTail="Traceback\nValueError"), 1, "Roofs: failed\n  Traceback\n  ValueError\n"),
    (_ran("succeeded", status="browser"), 3, "Roofs: ready, open the canvas to see it\n"),
    (_ran("needs_canvas", status="waiting", skipReason="Waits for the canvas."), 3, "Roofs: Waits for the canvas.\n"),
], ids=["done", "with-its-stored-result", "failed", "to-see", "waiting"])
def test_a_runs_exit_code_says_how_it_ended(scripted, typed, monkeypatch, ended, code, said):
    sys.stdout.reconfigure(encoding="cp1252")  # as a pipe is on Windows
    monkeypatch.setattr(dataflow, "time", SimpleNamespace(sleep=lambda seconds: None))
    asked = scripted({"/api/projects/an-id/runs": _ran("running", status="pending"), "/api/runs/a-run": ended})
    canvas = "Canvas: http://localhost:8080/dataflow/an-id\n" if code == 3 else ""
    assert typed("run", "roofs", "Roofs") == (code, said + canvas)
    assert asked[0] == ("POST", "/api/projects/an-id/runs", {"target": "a"})


@pytest.mark.parametrize("node, sent", [(["Roofs"], {"target": "a", "fresh": True}), ([], {"fresh": True})],
                         ids=["a-node", "every-node"])
def test_a_fresh_run_asks_for_the_code_to_run_though_nothing_changed(scripted, typed, node, sent):
    asked = scripted({"/api/projects/an-id/runs": _ran("succeeded", status="ok")})
    assert typed("run", "roofs", *node, "--fresh") == (0, "Roofs: done\n")
    assert asked == [("POST", "/api/projects/an-id/runs", sent)]


def test_ctrl_c_stops_the_run(scripted, typed, monkeypatch):
    def pressed(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(dataflow, "time", SimpleNamespace(sleep=pressed))
    asked = scripted({"/api/projects/an-id/runs": _ran("running", status="running"), "/api/runs/a-run/cancel": {}})
    code, said = typed("run", "roofs")
    assert code == 1 and said.startswith("Stopped.")
    assert asked[-1][:2] == ("POST", "/api/runs/a-run/cancel?dataflow=an-id")


def test_an_output_of_older_code_says_so_and_a_layer_shows_its_columns(scripted, typed):
    layer = {"features": [{"properties": {"roof": "A", "area": 120}, "geometry": {"type": "Point"}}]}
    scripted({
        "/api/projects/an-id/runs": {"runs": [{"id": "a-run"}]},
        "/api/runs/a-run": _ran("succeeded", status="ok", outputPath="an output", codeCurrent=False),
        "/api/projects/an-id/outputs/get-preview": {"dataType": "geodataframe", "data": layer, "totalRows": 359},
    })
    assert typed("output", "roofs", "roofs.md") == (
        0, 'Its code changed after this run.\n359 rows\n{"roof": "A", "area": 120}\n')


def test_a_node_of_another_package_adds_the_package_to_the_dataflow(scripted, typed):
    packages = [package_payload(load_package_manifest(shipped.path(f"packages/{name}@1")))
                for name in ("curio.builtin", "curio.vega-lite")]
    asked = scripted({"/api/packages": {"packages": packages}, "/starters": [],
                      "/api/packages/projects/an-id/install": {}})
    assert typed("add", "roofs", "curio.vega-lite/bars", "Areas") == (0, f"Added Areas, its code in {Path('roofs/areas.json')}\n")
    assert asked[-1] == ("POST", "/api/packages/projects/an-id/install", {"dirName": "curio.vega-lite@1"})
    code, said = typed("add", "roofs", "a-chart", "Areas")
    assert code == 1 and "curio.builtin/vis-vega  vis-vega  Vega-Lite" in said, said
