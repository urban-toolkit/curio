"""How long a check of the West Loop's network takes as today's read (``/network``)
and as the call of a package's tool (``/tool``), with the places of node runs
free, then all taken by nodes that sleep. It asserts what both answer, and prints
the seconds. In the branch for one run of CI."""

from __future__ import annotations

import json
import statistics
import threading
import time
import uuid
from pathlib import Path

import requests

from utk_curio.common.kept_sessions import SESSION_HEADER

from .utils import REPO_ROOT, api_json, stub_db_user
from .utils.sandbox import sandbox_auth_header, sandbox_base_url, sandbox_read_headers
from .utils.stand_ins import declared_photo, declared_stand_ins, fetched_weights_planted, photo_tiles_planted, tiles_read

EXAMPLE = json.loads(Path(REPO_ROOT, "docs", "examples", "42-west-loop-sidewalk-review.json").read_text(encoding="utf-8"))
NODES = ("west-loop-photo", "west-loop-sidewalks", "drawn-network")
FLOW = {**EXAMPLE["dataflow"], "nodes": [node for node in EXAMPLE["dataflow"]["nodes"] if node["id"] in NODES],
        "edges": [edge for edge in EXAMPLE["dataflow"]["edges"] if {edge["source"], edge["target"]} <= set(NODES)]}
SPEC = {"name": FLOW["name"], "dataflow": FLOW}
KEY = "segment_id"
DRAWN = {"oneTable": [True], "editor": None,
         "layers": [{"table": "input_0", "oneTable": "input_0", "selects": KEY, "title": "Sidewalks"}]}
KINDS = ["end", "crossing", "touch", "duplicate", "part"]
#: The same check as a tool: what ``reads/networks.py`` does with the lines, on those a tool is handed.
MODULE = '''
def check(lines, tolerance=3.0):
    import numpy as np

    from utk_curio.sandbox.reads import networks
    from utk_curio.sandbox.util import network_check

    table, kept = lines.table, np.ones(len(lines.ids), dtype=bool)
    shapes, crs = np.asarray(table.geometry.array), table.crs.to_string()
    levels, tags = networks._levels(table, kept)
    held = networks._Lines("input_0", None, None, table, kept, shapes, crs, lines.key, lines.ids, tolerance, tags)
    network = network_check.Network(shapes, crs, levels=levels)
    found = held.found(network)

    def told(number, problem):
        said = networks._told(number, problem, held)
        return {name: value for name, value in said.items() if name not in ("n", "kind")}

    return {
        "summary": f"{len(found['problems'])} problems in {found['lines']} lines.",
        "facts": held.counted(found, len(lines.ids)),
        "rows": [{"kind": problem["kind"], "places": [problem["line"]], "tell": lambda n=n, one=problem: told(n, one)}
                 for n, problem in enumerate(found["problems"], start=1)],
    }


def count(lines):
    return {"summary": f"{len(lines.ids)} lines."}
'''


def _network_of(backend: str) -> tuple[str, str]:
    """The stored output that holds the West Loop's network, which a run on the
    server made, and the key of its account."""
    login = stub_db_user(backend, username=f"tool_time_{uuid.uuid4().hex[:8]}", name="Times", project_name=FLOW["name"],
                         project_spec=SPEC)
    token, project = login["token"], login["project"]["id"]
    _dataset, source, photo = declared_photo(SPEC)
    with fetched_weights_planted(backend, token, declared_stand_ins(SPEC)), \
            photo_tiles_planted(backend, source.dir_name, photo.id, tiles_read(SPEC)):
        api_json(f"{backend}/api/packages/projects/{project}/install", token, method="POST",
                 payload={"dirName": FLOW["packages"][0]}, timeout=180)
        # The read puts the photo the dataflow names in the account, as opening it does.
        api_json(f"{backend}/api/projects/{project}", token)
        run = api_json(f"{backend}/api/projects/{project}/runs", token, method="POST", payload={})
        deadline = time.monotonic() + 900
        while run["status"] in ("queued", "running"):
            assert time.monotonic() < deadline, run
            time.sleep(1)
            run = api_json(f"{backend}/api/runs/{run['id']}", token)
    steps = {step["nodeId"]: step for step in run["steps"]}
    assert run["status"] == "succeeded", {node: (step["status"], step["stderrTail"]) for node, step in steps.items()}
    return steps["drawn-network"]["outputPath"], str(login["user"]["id"])


def _asked(route: str, body: dict, headers: dict) -> tuple[float, dict]:
    """The seconds *route* takes to answer *body*, and its answer."""
    started = time.perf_counter()
    reply = requests.post(sandbox_base_url() + route, json=body, headers={**sandbox_auth_header(), **headers}, timeout=600)
    took = time.perf_counter() - started
    assert reply.status_code == 200, (route, reply.status_code, reply.text[:1000])
    return took, json.loads(reply.text)


def _said(times: list[float]) -> str:
    return f"median {statistics.median(times):.2f} s, from {min(times):.2f} to {max(times):.2f} s"


def test_the_time_of_a_check_as_a_read_and_as_a_packages_tool(current_server, capsys):
    name, account = _network_of(current_server)
    session = sandbox_read_headers(name).get(SESSION_HEADER)
    sources = Path(REPO_ROOT, ".curio", "tool-time")
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "tool_time.py").write_text(MODULE, encoding="utf-8")
    isolated = requests.get(f"{sandbox_base_url()}/version", timeout=30).json().get("isolation") == "fork"
    # Where the stack's container sees that folder.
    root = "/app/.curio/tool-time"
    given = {"file_path": name, "dataType": "geodataframe", "input_slots": [0], "saved_paths": {name: {"session": session}}}

    def network() -> tuple[float, dict]:
        took, answer = _asked("/network", {**given, "network": {**DRAWN, "key": KEY, "check": {"tolerance": 3}}},
                              {SESSION_HEADER: str(session)})
        return took, {name: answer[name] for name in ("lines", "linesInProblems", "counts", "openEnds")}

    def tool(function: str, rows) -> tuple[float, dict]:
        took, reply = _asked("/tool", {
            **given, "session_id": "read-alone", "user_key": account, "package_modules": {"root": root, "names": ["tool_time"]},
            "tool": {"module": "tool_time", "function": function, "takes": "lines", "parameters": {}, "rows": rows,
                     "taken": [], "map": DRAWN, "layer": None, "key": KEY, "node": "Map", "editor": None}}, {})
        assert "answer" in reply, reply
        return took, reply["answer"]

    def timed(what: str) -> None:
        times: dict[str, list[float]] = {"/network": [], "/tool": [], "/tool, which only counts the lines": []}
        for _ in range(9):
            took, read = network()
            times["/network"].append(took)
            took, answer = tool("check", {"name": "problems", "kinds": KINDS})
            times["/tool"].append(took)
            assert answer["facts"] == read, (answer["facts"], read)
            took, _answer = tool("count", None)
            times["/tool, which only counts the lines"].append(took)
        with capsys.disabled():
            print(f"\n[tool-time] {what}: {read['lines']} lines, {sum(read['counts'].values())} problems, isolated={isolated}")
            for each, seconds in times.items():
                print(f"[tool-time]   {each}: {_said(seconds)}")

    timed("the places of node runs free")
    if not isolated:
        return
    wake = sources / "wake"
    wake.unlink(missing_ok=True)

    def node(code: str, ended: list) -> threading.Thread:
        body = {"code": code, "file_path": "", "nodeType": "curio.builtin/python-computation", "dataType": "",
                "user_key": account}
        run = threading.Thread(target=lambda: ended.append(_asked("/exec", body, {})[0]))
        run.start()
        return run

    # More nodes than a pool has places (8 at most), then one that ends at once when it has one.
    slept: list[float] = []
    waited: list[float] = []
    sleeps = (f"    import os, time\n    until = time.time() + 240\n"
              f"    while time.time() < until and not os.path.exists({root + '/wake'!r}):\n        time.sleep(0.2)\n    return 1\n")
    runs = [node(sleeps, slept) for _ in range(12)]
    time.sleep(6)
    runs.append(node("    return 1\n", waited))
    try:
        timed("all of them taken")
        assert not slept and not waited, "a node of the pool ended before the calls did"
    finally:
        wake.write_text("", encoding="utf-8")
        for run in runs:
            run.join()
    with capsys.disabled():
        print(f"[tool-time] a node that only returns 1 waited {waited[0]:.1f} s for its place meanwhile")
