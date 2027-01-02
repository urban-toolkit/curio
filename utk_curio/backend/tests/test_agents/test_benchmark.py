"""The skills benchmark: its checks, its version, its scores and their intervals, and its paired compare.

``agents/evaluation/checks.py`` decides an assertion from a run's own record,
and ``agents/evaluation/benchmark.py`` scores a model's run folder with them
and compares two scored runs. These build run records and run folders shaped
as ``skill_eval_worker.py`` writes them: each kind of check on a record that
meets it and one that does not, the metrics of a folder whose numbers are
worked out by hand, intervals, and a compare that finds a difference planted
in its samples and none between two halves of one run's samples. No model is
called.

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _checks():
    from utk_curio.backend.app.agents.evaluation import checks

    return checks


def _benchmark():
    from utk_curio.backend.app.agents.evaluation import benchmark

    return benchmark


def _skill_evals():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    return skill_evals


def _check(kind: str, assertion: int = 1, **holds):
    return _checks().Check(assertion=assertion, kind=kind, holds=holds)


# --- The checks -----------------------------------------------------------------------


def test_each_kind_of_check_decides_its_assertion_from_the_run_s_record():
    checks = _checks()
    run = checks.RunRecord(
        calls=[
            {"tool": "node.read", "status": "ok"},
            {"tool": "node.settings.write", "status": "applied",
             "arguments": {"nodeId": "mult", "widgets": {"factor": 25}}},
            {"tool": "node.content.write", "status": "refused"},
            {"tool": "delegate", "capability": "node.content.generate", "status": "ok", "inputs": {"nodeId": "chart"}},
        ],
        changed={
            "nodes": {
                "added": [{"id": "chart", "type": "curio.builtin/vis-vega",
                           "content": json.dumps({"encoding": {"color": {"field": "scenario_name"}}})}],
                "changed": [{"id": "rows", "type": "curio.builtin/python-computation",
                             "changes": {"content": {"before": "x = 1", "after": "threshold = [!! threshold !!]"}}}],
            },
            "edges": {"added": [{"id": "e", "source": "pool", "target": "chart", "type": "Interaction"}]},
        },
        reply="The AirNow host, www.airnowapi.org, needs a key.",
        types={"pool": "curio.builtin/data-pool", "rows": "curio.builtin/python-computation"},
    )
    meets = {
        "a call that landed": _check("tool", tool="node.settings.write"),
        "on its node with its arguments": _check("tool", tool="node.settings.write", node="mult",
                                                 args={"widgets.factor": 25}),
        "a refused call, when asked for": _check("tool", tool="node.content.write", status="refused"),
        "no call of a tool": _check("tool", tool="node.create", absent=True),
        "a delegation on its node": _check("delegate", capability="node.content.generate", node="chart"),
        "a node of a type": _check("node-added", type="curio.builtin/vis-vega", count=1),
        "an interaction edge between two types": _check("edge-added", **{
            "from": "curio.builtin/data-pool", "to": "curio.builtin/vis-vega", "interaction": True}),
        "code that holds a pattern": _check("code", node="rows", pattern=r"\[!! threshold !!\]"),
        "code that lacks one": _check("code", type="curio.builtin/python-computation", pattern=r"= 25", absent=True),
        "a spec's field and value": _check("spec", type="curio.builtin/vis-vega", path="encoding.color.field",
                                           equals="scenario_name"),
        "a spec without a field": _check("spec", node="chart", path="encoding.x", absent=True),
        "a reply that names a host": _check("reply", pattern=r"airnowapi\.org"),
    }
    for what, check in meets.items():
        assert checks.passes(check, run), what
    misses = {
        "a call on another node": _check("tool", tool="node.settings.write", node="chart"),
        "other arguments": _check("tool", tool="node.settings.write", args={"widgets.factor": 3}),
        "a refused call counts as no call": _check("tool", tool="node.content.write"),
        "a call that was made": _check("tool", tool="node.read", absent=True),
        "a delegation on another node": _check("delegate", capability="node.content.generate", node="rows"),
        "two nodes of a type": _check("node-added", type="curio.builtin/vis-vega", count=2),
        "a data edge": _check("edge-added", **{"from": "curio.builtin/data-pool", "to": "curio.builtin/vis-vega",
                                               "interaction": False}),
        "code that does not hold it": _check("code", node="rows", pattern=r"input_1"),
        "a spec with another value": _check("spec", path="encoding.color.field", equals="name"),
        "a run that changed something": _check("unchanged"),
        "a reply that does not name it": _check("reply", pattern=r"openweathermap"),
    }
    for what, check in misses.items():
        assert not checks.passes(check, run), what
    assert checks.passes(_check("unchanged"), checks.RunRecord())
    # "The code lacks it" needs code written at all.
    assert not checks.passes(_check("code", pattern="anything", absent=True), checks.RunRecord())
    # An assertion several checks name holds when all of them do.
    assert checks.decided([_check("reply", 2, pattern="airnow"), _check("unchanged", 2)], run) == {2: False}
    assert checks.decided([_check("reply", 2, pattern="airnow"), _check("unchanged", 3, absent=True)], run) == {
        2: True, 3: True}


def test_an_interaction_edge_check_reads_the_view_each_end_names_whichever_way_it_was_drawn():
    """An interaction edge carries selections both ways, so an edge-added check
    of one holds whichever way the edge was drawn. ``fromView`` and ``toView``
    name the view the edge's handle names at the ``from`` node and at the
    ``to`` node (``in/out@<id>``); null is the node's own dot, and a check that
    leaves one out does not ask."""
    checks = _checks()
    vega, autark = "curio.builtin/vis-vega", "curio.builtin/autk-grammar"
    run = checks.RunRecord(
        changed={"edges": {"added": [{"id": "e", "source": "chart", "target": "views", "sourceHandle": "in/out",
                                      "targetHandle": "in/out@heights", "type": "Interaction"}]}},
        types={"chart": vega, "views": autark},
    )
    assert checks.passes(_check("edge-added", **{"from": vega, "to": autark, "interaction": True, "toView": "heights"}), run)
    assert checks.passes(_check("edge-added", **{"from": autark, "to": vega, "interaction": True, "fromView": "heights"}), run)
    assert checks.passes(_check("edge-added", **{"from": vega, "to": autark, "interaction": True, "fromView": None}), run)
    assert checks.passes(_check("edge-added", **{"from": autark, "to": vega, "interaction": True}), run)
    assert not checks.passes(_check("edge-added", **{"from": vega, "to": autark, "interaction": True, "toView": "city"}), run)
    assert not checks.passes(_check("edge-added", **{"from": vega, "to": autark, "interaction": True, "toView": None}), run)
    # A data edge is read only the way it was drawn.
    data = checks.RunRecord(changed={"edges": {"added": [{"id": "d", "source": "loader", "target": "chart"}]}},
                            types={"loader": "curio.builtin/data-loading", "chart": vega})
    assert not checks.passes(_check("edge-added", **{"from": vega, "to": "curio.builtin/data-loading"}), data)
    # The keys a case's check may hold.
    problems: list[str] = []
    read = checks.read([{"assertion": 1, "kind": "edge-added", "from": vega, "to": autark, "interaction": True,
                         "toView": "heights", "fromView": None}], 1, "case 1", problems)
    assert problems == [] and read[0].holds["toView"] == "heights" and read[0].holds["fromView"] is None


def test_a_run_s_record_is_read_from_its_folder_and_its_case_s_dataflow(tmp_path):
    checks = _checks()
    folder = tmp_path / "run-1"
    (folder / "outputs").mkdir(parents=True)
    (folder / "outputs" / "calls.json").write_text(json.dumps([{"tool": "node.read", "status": "ok"}]),
                                                   encoding="utf-8")
    (folder / "outputs" / "changes.json").write_text(json.dumps({"changed": {"edges": {"added": [
        {"id": "e", "source": "loader", "target": "chart"}]}}, "cards": []}), encoding="utf-8")
    (folder / "outputs" / "reply.md").write_text("Done.\n", encoding="utf-8")
    dataflow = tmp_path / "flow.json"
    dataflow.write_text(json.dumps({"dataflow": {"nodes": [
        {"id": "loader", "type": "curio.builtin/data-loading"}, {"id": "chart", "type": "curio.builtin/vis-vega"}]}}),
        encoding="utf-8")
    run = checks.RunRecord.of(folder, dataflow)
    assert run.types == {"loader": "curio.builtin/data-loading", "chart": "curio.builtin/vis-vega"}
    assert run.reply == "Done.\n" and run.calls == [{"tool": "node.read", "status": "ok"}]
    assert checks.passes(_check("edge-added", **{"from": "curio.builtin/data-loading",
                                                 "to": "curio.builtin/vis-vega"}), run)
    # A run that wrote no outputs reads as one that did nothing.
    empty = checks.RunRecord.of(tmp_path / "missing")
    assert empty.calls == [] and empty.changed == {} and empty.reply == ""


def test_a_call_that_names_no_node_is_on_the_node_the_agent_is_attached_to():
    checks = _checks()
    calls = [
        {"tool": "node.settings.write", "status": "applied", "arguments": {"dataPool": {"betweenCharts": "MERGE_AND"}}},
        {"tool": "node.content.write", "status": "refused"},
        {"tool": "delegate", "capability": "node.content.generate", "status": "ok", "inputs": {"instruction": "A map."}},
    ]
    on_pool, on_canvas = checks.RunRecord(calls=calls, attached="pool"), checks.RunRecord(calls=calls)
    write = _check("tool", tool="node.settings.write", node="pool")
    assert checks.passes(write, on_pool)
    assert not checks.passes(_check("tool", tool="node.settings.write", node="pool", absent=True), on_pool)
    assert not checks.passes(write, on_canvas)
    # The record holds no arguments of a call that landed nothing, so no node it was on.
    assert not checks.passes(_check("tool", tool="node.content.write", status="refused", node="pool"), on_pool)
    delegated = _check("delegate", capability="node.content.generate", node="pool")
    assert checks.passes(delegated, on_pool)
    assert not checks.passes(delegated, on_canvas)
    # A delegation that names a nodeType writes the template of a new node.
    new_node = checks.RunRecord(calls=[{"tool": "delegate", "capability": "node.content.generate", "status": "ok",
                                        "inputs": {"nodeType": "curio.builtin/vis-vega"}}], attached="pool")
    assert not checks.passes(delegated, new_node)


def test_a_spec_check_reads_a_chip_outside_a_string_as_a_string():
    checks = _checks()
    content = ('{"data": {"values": [1]}, "encoding": {"color": '
               '{"field": "scenario_name", "scale": [!! scenario colors !!]}}}')
    run = checks.RunRecord(changed={"nodes": {"added": [
        {"id": "chart", "type": "curio.builtin/vis-vega", "content": content}]}})
    assert checks.passes(_check("spec", path="data"), run)
    assert not checks.passes(_check("spec", path="data", absent=True), run)
    assert checks.passes(_check("spec", path="encoding.color.scale", equals="[!! scenario colors !!]"), run)


#: The code of a node type a run drafted, and a check that it opens with it.
COUNT = "trees = input_0\n\nreturn len(trees)"
OPENS_WITH_COUNT = {"tool": "package.draft.apply", "args": {"mode": "create"}, "pattern": r"^return len\(trees\)$"}


def _drafted(files: dict, *, added=("count",), nodes=(), **template) -> dict:
    """A package draft, as a run's record holds one: its one template, named
    ``count``, with *template*'s keys, beside *files*. It adds the node types
    *added*, and *nodes* to the dataflow."""
    manifest = {"id": "you.trees", "templates": [{"id": "count", "hasCode": True, **template}]}
    return {"tool": "package.draft.apply", "mode": "create", "draftCard": {"target": "you.trees@1"},
            "diff": {"templates": {"preserved": [], "modified": [], "added": list(added)}},
            "requestedNodes": list(nodes), "files": {"manifest.json": json.dumps(manifest), **files}}


def test_an_offered_check_reads_what_waits_for_the_user_and_the_rows_they_may_pick(tmp_path):
    """An agent asks the user to approve data or a package in one of two
    ways: an install that waits for their review, or a row of its candidates
    card. A check that names no tool takes either, one that names a tool the
    installs alone, and what it asks of an offer one of them holds whole."""
    checks = _checks()
    outputs = tmp_path / "run-1" / "outputs"
    outputs.mkdir(parents=True)
    (outputs / "changes.json").write_text(json.dumps({"changed": {}, "cards": [], "awaiting_review": [
        {"tool": "dataset.install", "datasetId": "data.city.oaks"},
        _drafted({"sources/count.py": COUNT}, source="sources/count.py")]}), encoding="utf-8")
    (outputs / "candidates.json").write_text(json.dumps([
        {"lane": "external", "sourceId": "source.city@1", "resourceId": "elms", "fit": {"score": 80}}]), encoding="utf-8")
    run = checks.RunRecord.of(tmp_path / "run-1")
    meets = {
        "an install, by its tool": _check("offered", tool="dataset.install"),
        "an install, by what it is of": _check("offered", args={"datasetId": "data.city.oaks"}),
        "a row, by where it comes from": _check("offered", args={"sourceId": "source.city@1", "resourceId": "elms"}),
        "a value further in": _check("offered", args={"draftCard.target": "you.trees@1"}),
        "one of several tools": _check("offered", tool=["package.install", "package.draft.apply"]),
        "a draft, by the code its node type opens with": _check("offered", **OPENS_WITH_COUNT),
        "no download": _check("offered", tool="discovery.acquire", absent=True),
    }
    for what, check in meets.items():
        assert checks.passes(check, run), what
    misses = {
        "a row is no install": _check("offered", tool="dataset.install", args={"sourceId": "source.city@1"}),
        "two offers are not one": _check("offered", args={"datasetId": "data.city.oaks", "resourceId": "elms"}),
        "the code of another offer": _check("offered", tool="dataset.install", pattern="len"),
        "another value": _check("offered", args={"resourceId": "oaks"}),
        "what it did offer": _check("offered", args={"resourceId": "elms"}, absent=True),
    }
    for what, check in misses.items():
        assert not checks.passes(check, run), what
    # A run that offered nothing.
    assert not checks.passes(_check("offered", pattern="."), checks.RunRecord())
    assert checks.passes(_check("offered", tool="dataset.install", absent=True), checks.RunRecord())
    problems: list[str] = []
    checks.read([{"assertion": 1, "kind": "offered", "absent": True}, {"assertion": 1, "kind": "offered", "tool": []},
                 {"assertion": 1, "kind": "offered", "args": ["datasetId"]}], 1, "case 1", problems)
    assert problems == [
        "case 1: checks[1]: an offered check needs a tool, args or a pattern",
        "case 1: checks[2]: tool must name a tool, or list several, not []",
        "case 1: checks[3]: args must be an object of dotted paths and values"]


def test_an_offered_check_reads_a_draft_s_code_where_a_new_node_opens_with_it():
    """A node a person drops opens with the file its template's ``source``
    names, and with nothing else of the package: a draft that holds the code
    anywhere else gives them an empty node."""
    checks = _checks()
    node = {"templateId": "count", "title": "Count", "content": COUNT}
    drafts = {
        "the file its source names": (True, _drafted({"sources/count.py": COUNT}, source="sources/count.py")),
        "that file, beside a node it adds": (
            True, _drafted({"sources/count.py": COUNT}, source="sources/count.py", nodes=[node])),
        "a node it adds alone": (False, _drafted({}, nodes=[node])),
        "another key of the template": (False, _drafted({}, content=COUNT)),
        "a file no template names": (False, _drafted({"sources/count.py": COUNT})),
        "a source the draft lacks": (False, _drafted({"sources/count.py": COUNT}, source="sources/trees.py")),
        "other code in its source": (
            False, _drafted({"sources/count.py": "return 1"}, source="sources/count.py", nodes=[node])),
        "a node type it does not add": (
            False, _drafted({"sources/count.py": COUNT}, source="sources/count.py", added=())),
        "a manifest the record cut": (
            False, _drafted({"sources/count.py": COUNT, "manifest.json": '{"templates": [{"id": "count", "sou'})),
    }
    for where, (held, offer) in drafts.items():
        run = checks.RunRecord(offers=[offer])
        assert checks.passes(_check("offered", **OPENS_WITH_COUNT), run) is held, where
        assert checks.passes(_check("offered", **OPENS_WITH_COUNT, absent=True), run) is not held, where


def _tile(x=None, y=None, width=None, height=None, pinned=True) -> dict:
    """A node's fields of its tile, as a dataflow holds them: one left out is not there."""
    fields = {"dashboardPinned": pinned or None, "dashboardX": x, "dashboardY": y, "dashboardWidth": width,
              "dashboardHeight": height}
    return {name: value for name, value in fields.items() if value is not None}


def _dashboard_run(tmp_path: Path, name: str, changed: dict, nodes: dict | None = None):
    """The record of a run on a dataflow of controls at the top left, a chart
    beside them, a map below, a table on no dashboard and a note that was
    unpinned where the table goes, whose nodes the run *changed*, each named
    with its fields after it."""
    before = {"controls": _tile(0, 0, 300, 220), "chart": _tile(320, 0, 590, 350), "map": _tile(0, 370, 600, 420),
              "table": {}, "note": _tile(920, 0, 400, 350, pinned=False), **(nodes or {})}
    folder = tmp_path / name
    (folder / "outputs").mkdir(parents=True)
    (folder / "flow.json").write_text(json.dumps({"dataflow": {"nodes": [
        {"id": node, "type": "curio.builtin/vis-simple", **fields} for node, fields in before.items()]}}), encoding="utf-8")
    hows: dict = {}
    for node, fields in changed.items():
        if fields is None:
            hows.setdefault("removed", []).append({"id": node})
        elif node not in before:
            hows.setdefault("added", []).append({"id": node, "type": "curio.builtin/vis-simple", **fields})
        else:
            hows.setdefault("changed", []).append({"id": node, "changes": {
                key: {"before": before[node].get(key), "after": value} for key, value in fields.items()}})
    (folder / "outputs" / "changes.json").write_text(json.dumps({"changed": {"nodes": hows} if hows else {}}),
                                                     encoding="utf-8")
    return _checks().RunRecord.of(folder, folder / "flow.json")


def test_a_tile_check_asks_that_a_placed_tile_covers_none_and_leaves_the_others(tmp_path):
    """The run placed the tile named, over no other pinned tile, and every
    other tile is still pinned, where it was and at its size. A tile the page
    lays out by itself may be under it, so the check does not hold then."""
    checks = _checks()
    beside = _tile(920, 0, 400, 350)
    meets = {
        "beside the chart": {"table": beside},
        "against the chart's edge": {"table": _tile(910, 0, 300, 350)},
        "below the chart, against the map's edge": {"table": _tile(600, 350, 310, 440)},
        "beside a tile the run pinned too": {"table": beside, "note": _tile(1330, 0, 400, 350)},
        "beside a node the run added as a tile": {"table": beside, "new": _tile(920, 360, 400, 350)},
    }
    misses = {
        "nothing done": {},
        "pinned, and left to the page to place": {"table": _tile()},
        "a place and no size": {"table": _tile(920, 0)},
        "placed on no dashboard": {"table": _tile(920, 0, 400, 350, pinned=False)},
        "another node placed": {"note": _tile()},
        "on the chart": {"table": _tile(600, 0, 400, 350)},
        "a corner over the map": {"table": _tile(590, 780, 400, 350)},
        "around every tile": {"table": _tile(-10, -10, 2000, 2000)},
        "on a tile the run pinned too": {"table": beside, "note": _tile()},
        "on a node the run added as a tile": {"table": beside, "new": _tile(1000, 100, 400, 350)},
        "the chart moved": {"table": beside, "chart": {"dashboardX": 330}},
        "the chart narrowed": {"table": beside, "chart": {"dashboardWidth": 500}},
        "the map unpinned": {"table": beside, "map": {"dashboardPinned": None}},
        "the map deleted": {"table": beside, "map": None},
    }
    check = _check("tile", node="table")
    for at, (what, changed) in enumerate(meets.items()):
        run = _dashboard_run(tmp_path, f"meets-{at}", changed)
        assert checks.passes(check, run), what
        assert not checks.passes(_check("tile", node="table", absent=True), run), what
    for at, (what, changed) in enumerate(misses.items()):
        assert not checks.passes(check, _dashboard_run(tmp_path, f"misses-{at}", changed)), what
    # A tile that has no place of its own, before the run or by it.
    automatic = _dashboard_run(tmp_path, "automatic", {"table": beside}, {"map": _tile()})
    assert not checks.passes(check, automatic)
    # A tile that was there already is placed when the run changes its place or its size, not when it leaves it.
    there = {"table": beside}
    assert checks.passes(check, _dashboard_run(tmp_path, "wider", {"table": {"dashboardWidth": 500}}, there))
    assert not checks.passes(check, _dashboard_run(tmp_path, "left", {"note": {"goal": "x"}}, there))
    problems: list[str] = []
    checks.read([{"assertion": 1, "kind": "tile"}, {"assertion": 1, "kind": "tile", "node": "table", "x": 920}], 1,
                "case 1", problems)
    assert problems == ["case 1: checks[1]: a tile check needs node", "case 1: checks[2]: a tile check takes no x"]


def _write_skill(folder: Path, cases: list[dict], queries: list[dict] | None = None) -> None:
    (folder / "evals").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: Use this skill when counting street trees.\n---\n## Trees\n",
        encoding="utf-8")
    (folder / "evals" / "evals.json").write_text(json.dumps({
        "skill_name": folder.name, "agent": "agent.you.tree-counter@1", "evals": cases,
        "trigger_queries": queries if queries is not None else [
            {"query": "How many oaks are on my street?", "should_trigger": True},
            {"query": "Rename the chart.", "should_trigger": False}],
    }), encoding="utf-8")


def _case(case_id: int, assertions: list[str], checks: list | None = None) -> dict:
    case = {"id": case_id, "prompt": "Count the oaks.", "expected_output": "A count.", "assertions": assertions}
    if checks is not None:
        case["checks"] = checks
    return case


def test_a_check_that_breaks_the_format_is_refused_naming_each_problem(tmp_path):
    skill_evals = _skill_evals()
    folder = tmp_path / "street-trees"
    _write_skill(folder, [_case(1, ["It counts oaks.", "It names its source."], [
        {"assertion": 1, "kind": "guess"},
        {"assertion": 0, "kind": "reply", "pattern": "oak"},
        {"assertion": 3, "kind": "reply", "pattern": "oak"},
        {"assertion": 1, "kind": "tool"},
        {"assertion": 2, "kind": "reply", "pattern": "oak", "case": "insensitive"},
        {"assertion": 2, "kind": "reply", "pattern": "(oak"},
        {"assertion": 1, "kind": "tool", "tool": "node.create", "args": ["nodeId"]},
        {"assertion": 1, "kind": "node-added", "type": "curio.builtin/vis-vega", "count": 0},
    ])])
    with pytest.raises(skill_evals.EvalsError) as refused:
        skill_evals.read(folder)
    message = str(refused.value)
    for problem in ("kind must be one of", "assertion must be the place of one of its 2 assertions, from 1, not 0",
                    "from 1, not 3", "a tool check needs tool", "a reply check takes no case",
                    "its pattern is no regular expression", "args must be an object", "count must be a whole number"):
        assert problem in message, message

    good = tmp_path / "street-oaks"
    _write_skill(good, [_case(1, ["It counts oaks.", "It creates no node."], [
        {"assertion": 2, "kind": "tool", "tool": "node.create", "absent": True}])])
    read = skill_evals.read(good)
    assert read.cases[0].checks == (_check("tool", 2, tool="node.create", absent=True),)


# --- The version ----------------------------------------------------------------------


def test_the_version_is_the_same_for_the_same_files_and_moves_with_any_of_them(tmp_path):
    benchmark, skill_evals = _benchmark(), _skill_evals()
    trees, oaks = tmp_path / "street-trees", tmp_path / "street-oaks"
    _write_skill(trees, [_case(1, ["It counts oaks."])])
    _write_skill(oaks, [_case(1, ["It counts oaks."])])
    both = [skill_evals.read(trees), skill_evals.read(oaks)]
    version = benchmark.version(both)
    assert len(version) == benchmark.VERSION_CHARS and int(version, 16) >= 0
    assert benchmark.version(list(reversed(both))) == version
    assert benchmark.version(both[:1]) != version
    file = trees / "evals" / "evals.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    data["evals"][0]["assertions"].append("It names its source.")
    file.write_text(json.dumps(data), encoding="utf-8")
    assert benchmark.version([skill_evals.read(trees), both[1]]) != version


# --- Scoring a run folder -------------------------------------------------------------


def _record(folder: Path, record: dict, *, calls=None, reply: str = "", transcript=None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    if record.get("kind") == "task":
        (folder / "outputs").mkdir()
        (folder / "outputs" / "calls.json").write_text(json.dumps(calls or []), encoding="utf-8")
        (folder / "outputs" / "changes.json").write_text(json.dumps({"changed": {}, "cards": []}), encoding="utf-8")
        (folder / "outputs" / "reply.md").write_text(reply, encoding="utf-8")
    if transcript is not None:
        (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")


def _task(skill: str, case: int, condition: str, run: int, passed: list[bool], *, used: bool = True) -> dict:
    results = [{"text": f"assertion {at}", "passed": value} for at, value in enumerate(passed, start=1)]
    return {
        "kind": "task", "skill": skill, "case": case, "condition": condition, "run": run, "used": used,
        "seconds": 10.0, "modelCalls": [{"outputTokens": 10}],
        "timing": {"input_tokens": 100, "output_tokens": 10},
        "grading": {"assertion_results": results,
                    "grader": {"model": "grader-model", "attempts": 1, "inputTokens": 10, "outputTokens": 1}},
    }


def _scored_folder(tmp_path: Path):
    """A run folder of one skill, street-trees, whose numbers are worked out by hand.

    Case 1 has two assertions; its second is checked, passing when the reply
    names an oak. With the skill its grader passes the first and fails the
    second in each run, and the replies of runs 1 and 2 name an oak: so they
    pass both (1.0), and run 3 passes one (0.5). Without the skill every
    assertion fails (0.0). Case 2 passes with the skill in every run (1.0), and
    without it in runs 1 and 3 (2 of 3). The query that should trigger loaded
    the skill in 2 of 3 runs, and the one that should not in none, its third
    run left in an error.
    """
    skill_evals = _skill_evals()
    source = tmp_path / "skills" / "street-trees"
    _write_skill(source, [_case(1, ["It counts oaks.", "It names an oak."],
                                [{"assertion": 2, "kind": "reply", "pattern": "oak"}]),
                          _case(2, ["It counts trees."])])
    evals = {"street-trees": skill_evals.read(source)}
    folder = tmp_path / "skills-20261104-000000"
    folder.mkdir()
    (folder / "run.json").write_text(json.dumps({"run": folder.name, "model": "measured-model", "commit": "abc",
                                                 "benchmarkVersion": "v1", "grader": "grader-model"}),
                                     encoding="utf-8")
    base = folder / "street-trees"
    for run, reply in ((1, "Two oaks."), (2, "An oak."), (3, "Two elms.")):
        here = base / "eval-1" / "with_skill" / f"run-{run}"
        record = _task("street-trees", 1, "with_skill", run, [True, False], used=run != 3)
        calls, transcript = None, None
        if run == 1:
            record["modelCalls"] = [{"outputTokens": 10, "cut": True}, {"outputTokens": 5}]
            calls = [{"tool": "node.read", "status": "ok"}, {"tool": "node.content.write", "status": "refused"}]
            transcript = [{"role": "user"}, {"role": "agent", "execution": {"pins": {"toolProtocol": "native"}}},
                          {"role": "agent", "execution": {"pins": {"toolProtocol": "fenced"}}}]
        _record(here, record, calls=calls, reply=reply, transcript=transcript)
        _record(base / "eval-1" / "without_skill" / f"run-{run}",
                _task("street-trees", 1, "without_skill", run, [False, False]), reply="No idea.")
        _record(base / "eval-2" / "with_skill" / f"run-{run}", _task("street-trees", 2, "with_skill", run, [True]))
        _record(base / "eval-2" / "without_skill" / f"run-{run}",
                _task("street-trees", 2, "without_skill", run, [run != 2]))
        _record(base / "triggers" / "q01" / f"run-{run}",
                {"kind": "trigger", "skill": "street-trees", "query": 1, "should_trigger": True, "run": run,
                 "triggered": run != 3, "seconds": 2.0})
        trigger = {"kind": "trigger", "skill": "street-trees", "query": 2, "should_trigger": False, "run": run,
                   "triggered": False, "seconds": 2.0}
        if run == 3:
            trigger["error"] = "the run answered 502: Connection error."
        _record(base / "triggers" / "q02" / f"run-{run}", trigger)
    return folder, evals


def test_a_case_s_checks_read_the_node_its_agent_is_attached_to(tmp_path):
    benchmark, skill_evals = _benchmark(), _skill_evals()
    source = tmp_path / "skills" / "pool-joins"
    _write_skill(source, [{**_case(1, ["It joins the charts' selections on the pool."],
                                   [{"assertion": 1, "kind": "tool", "tool": "node.settings.write", "node": "pool"}]),
                           "target": {"kind": "node", "node": "pool"}}])
    evals = {"pool-joins": skill_evals.read(source)}
    folder = tmp_path / "skills-20261104-000000"
    folder.mkdir()
    (folder / "run.json").write_text(json.dumps({"run": folder.name, "model": "measured-model"}), encoding="utf-8")
    _record(folder / "pool-joins" / "eval-1" / "with_skill" / "run-1",
            _task("pool-joins", 1, "with_skill", 1, [False]),
            calls=[{"tool": "node.settings.write", "status": "applied",
                    "arguments": {"dataPool": {"betweenCharts": "MERGE_AND"}}}])
    scored = benchmark.score(folder, evals)
    assert [(item["assertion"], item["grader"], item["check"]) for item in scored["disagreements"]] == [
        (1, False, True)]
    assert scored["cases"]["pool-joins/1"]["with_skill"] == [1.0]


def _grade(skill: str, case: int, name: str, kind: str, fails: list[int], passed: list[bool] | None) -> dict:
    record = {"kind": "grade", "skill": skill, "key": f"truth/eval-{case}/{name}/run-1", "run": 1, "case": case,
              "answer": name, "answerKind": kind, "fails": fails, "seconds": 2.0}
    grader = {"model": "measured-model", "attempts": 1, "inputTokens": 10, "outputTokens": 1}
    if passed is None:
        record["grading"] = {"error": "its reply was no list of one result per assertion", "grader": grader}
        record["error"] = "the grader failed: its reply was no list of one result per assertion"
    else:
        record["grading"] = {"assertion_results": [{"text": f"assertion {at}", "passed": value}
                                                   for at, value in enumerate(passed, start=1)], "grader": grader}
    return record


def test_a_grader_s_agreement_with_the_grader_truth_is_counted_apart_where_checks_decide(tmp_path):
    """A model's grades of the grader truth's prepared answers, against what
    each answer is: a golden answer meets every assertion, a mutant fails its
    ``fails``. Case 1's second assertion is checked, so its verdicts count
    apart. Worked out by hand, on the first (unchecked) assertion: the first
    golden answer is passed (agrees), the second failed (a false fail), the
    mutant that fails it passed (a false pass), the mutant that fails the
    second passed (agrees): 2 of 4 agree, under the floor. On the second: 3 of
    4 agree, the miss a false fail of the first mutant. The fifth grade is an
    error. Grade runs are no runs of the benchmark's own."""
    benchmark, skill_evals = _benchmark(), _skill_evals()
    source = tmp_path / "skills" / "street-trees"
    _write_skill(source, [_case(1, ["It counts oaks.", "It names an oak."],
                                [{"assertion": 2, "kind": "reply", "pattern": "oak"}])])
    evals = {"street-trees": skill_evals.read(source)}
    folder = tmp_path / "skills-20261104-000000"
    folder.mkdir()
    (folder / "run.json").write_text(json.dumps({"run": folder.name, "model": "measured-model"}), encoding="utf-8")
    graded = [("golden", "golden", [], [True, True]), ("golden-2", "golden", [], [False, True]),
              ("no-count", "mutant", [1], [True, False]), ("no-oak", "mutant", [2], [True, False]),
              ("unread", "mutant", [1], None)]
    for name, kind, fails, passed in graded:
        _record(folder / "street-trees" / "truth" / "eval-1" / name / "run-1",
                _grade("street-trees", 1, name, kind, fails, passed))
    found = benchmark.agreement(folder, evals)
    assert (found["answers"], found["errors"], found["input_tokens"], found["output_tokens"]) == (5, 1, 50, 5)
    assert found["unchecked"] == {"agreement": {"value": 0.5, "count": 2, "of": 4},
                                  "false_passes": {"value": 1.0, "count": 1, "of": 1},
                                  "false_fails": {"value": round(1 / 3, 4), "count": 1, "of": 3}}
    assert found["checked"] == {"agreement": {"value": 0.75, "count": 3, "of": 4},
                                "false_passes": {"value": 0.0, "count": 0, "of": 1},
                                "false_fails": {"value": round(1 / 3, 4), "count": 1, "of": 3}}
    assert found["floor"] == benchmark.GRADER_FLOOR and found["usable"] is False
    scored = benchmark.score(folder, evals)
    assert scored["as_grader"] == found
    assert scored["cases"] == {} and scored["overall"]["cost"]["runs"] == 0
    assert scored["overall"]["errors"] == {"value": None, "count": 0, "of": 0}
    # A folder with no grade run says nothing of its model as a grader.
    assert benchmark.agreement(tmp_path / "missing", evals) is None


def test_a_run_folder_is_scored_per_skill_and_over_every_case(tmp_path):
    benchmark = _benchmark()
    folder, evals = _scored_folder(tmp_path)
    scored = benchmark.score(folder, evals)
    assert (scored["version"], scored["model"], scored["grader"], scored["commit"]) == (
        "v1", "measured-model", "grader-model", "abc")
    overall = scored["overall"]
    assert overall == scored["skills"]["street-trees"]
    assert overall["success"]["value"] == round(((1.0 + 1.0 + 0.5) / 3 + 1.0) / 2, 4)
    assert (overall["success"]["n"], overall["success"]["runs"]) == (2, 6)
    assert overall["all_pass"]["value"] == round((2 / 3 + 1.0) / 2, 4)
    assert overall["without"]["value"] == round((0.0 + 2 / 3) / 2, 4)
    assert overall["lift"]["value"] == round(((2.5 / 3 - 0.0) + (1.0 - 2 / 3)) / 2, 4)
    assert overall["reach"] == {"value": round(5 / 6, 4), "count": 5, "of": 6}
    assert overall["trigger_recall"]["value"] == round(2 / 3, 4)
    assert (overall["false_triggers"]["value"], overall["false_triggers"]["runs"]) == (0.0, 2)
    assert overall["errors"] == {"value": round(1 / 18, 4), "count": 1, "of": 18}
    assert overall["cut_calls"] == {"value": round(1 / 13, 4), "count": 1, "of": 13}
    assert overall["refused_calls"] == {"value": 0.5, "count": 1, "of": 2}
    assert overall["native_turns"] == {"value": 0.5, "count": 1, "of": 2}
    # The grader's tokens count too.
    assert (overall["cost"]["input_tokens"], overall["cost"]["output_tokens"]) == (12 * 110, 12 * 11)
    priced = benchmark.score(folder, evals, price={"input": 0.10, "output": 0.50})
    assert priced["overall"]["cost"]["dollars"] == round((1320 * 0.10 + 132 * 0.50) / 1e6, 4)
    # The check passed runs 1 and 2's second assertion, which their grader failed.
    assert sorted((item["run"], item["assertion"], item["grader"], item["check"])
                  for item in scored["disagreements"]) == [
        ("street-trees/eval-1/with_skill/run-1", 2, False, True),
        ("street-trees/eval-1/with_skill/run-2", 2, False, True)]
    assert scored["cases"]["street-trees/1"]["with_skill"] == [1.0, 1.0, 0.5]
    assert scored["queries"]["street-trees/q02"] == {"skill": "street-trees", "should_trigger": False,
                                                    "runs": [0.0, 0.0]}
    for name in ("success", "all_pass", "without", "trigger_recall"):
        low, high = overall[name]["interval"]
        assert 0 <= low <= overall[name]["value"] <= high <= 1, name
    low, high = overall["lift"]["interval"]
    assert -1 <= low <= overall["lift"]["value"] <= high <= 1
    # The same folder scores the same each time.
    assert benchmark.score(folder, evals) == scored


def test_intervals_resample_cases_and_their_runs():
    benchmark = _benchmark()
    assert benchmark.interval([[1.0, 1.0], [1.0]]) == [1.0, 1.0]
    assert benchmark.interval([]) is None
    assert benchmark.paired_interval([([0.0, 0.0], [1.0])]) == [1.0, 1.0]
    low, high = benchmark.interval([[0.0, 1.0]] * 10)
    assert low < 0.5 < high
    # More cases narrow it.
    wide = benchmark.interval([[0.0, 1.0]] * 3)
    narrow = benchmark.interval([[0.0, 1.0]] * 40)
    assert narrow[1] - narrow[0] < wide[1] - wide[0]


# --- Comparing two runs ---------------------------------------------------------------


def _scored(cases: dict, queries: dict | None = None, *, version: str = "v1", model: str = "measured-model",
            grader: str = "measured-model") -> dict:
    return {"version": version, "model": model, "grader": grader, "run": "skills-x", "cases": cases,
            "queries": queries or {}}


def test_a_compare_finds_a_difference_planted_in_its_samples():
    benchmark = _benchmark()
    half = {f"street-trees/{at}": {"skill": "street-trees", "case": at, "with_skill": [0.5, 0.5, 0.5]}
            for at in range(1, 13)}
    whole = {key: {**entry, "with_skill": [1.0, 1.0, 1.0]} for key, entry in half.items()}
    queries_a = {"street-trees/q01": {"skill": "street-trees", "should_trigger": True, "runs": [0.0, 0.0, 0.0]},
                 "street-trees/q02": {"skill": "street-trees", "should_trigger": False, "runs": [1.0, 1.0, 1.0]}}
    queries_b = {"street-trees/q01": {**queries_a["street-trees/q01"], "runs": [1.0, 1.0, 1.0]},
                 "street-trees/q02": {**queries_a["street-trees/q02"], "runs": [0.0, 0.0, 0.0]}}
    found = benchmark.compare(_scored(half, queries_a), _scored(whole, queries_b))
    assert found["overall"]["success"]["verdict"] == benchmark.BETTER
    assert found["overall"]["success"]["value"] == 0.5
    skill = found["skills"]["street-trees"]
    assert skill["success"]["verdict"] == benchmark.BETTER
    assert skill["trigger_recall"]["verdict"] == benchmark.BETTER
    # Fewer false triggers is better.
    assert skill["false_triggers"]["verdict"] == benchmark.BETTER
    backwards = benchmark.compare(_scored(whole, queries_b), _scored(half, queries_a))
    assert backwards["overall"]["success"]["verdict"] == benchmark.WORSE
    assert backwards["skills"]["street-trees"]["false_triggers"]["verdict"] == benchmark.WORSE


def test_a_compare_pairs_only_what_both_runs_measured_more_than_once():
    """A smoke measure runs each case once: paired with a whole run's three,
    its interval would read the whole run's spread alone, and one failed run
    would show a skill worse. Such a case or query is left out of the compare."""
    benchmark = _benchmark()
    whole = {f"street-trees/{at}": {"skill": "street-trees", "case": at, "with_skill": [1.0, 1.0, 1.0]}
             for at in (1, 2)}
    smoke = {key: {**entry, "with_skill": [0.0]} for key, entry in whole.items()}
    found = benchmark.compare(_scored(whole), _scored(smoke))
    assert found["overall"]["success"]["n"] == 0 and found["overall"]["success"]["verdict"] == benchmark.SAME
    assert found["skills"] == {}
    queries = {"street-trees/q01": {"skill": "street-trees", "should_trigger": True, "runs": [1.0, 1.0, 1.0]}}
    once = {"street-trees/q01": {**queries["street-trees/q01"], "runs": [0.0]}}
    assert benchmark.compare(_scored({}, queries), _scored({}, once))["skills"] == {}
    # Two runs of each case are enough to pair, and the drop shows.
    twice = {key: {**entry, "with_skill": [0.0, 0.0]} for key, entry in whole.items()}
    found = benchmark.compare(_scored(whole), _scored(twice))
    assert found["overall"]["success"]["n"] == 2 and found["overall"]["success"]["verdict"] == benchmark.WORSE


def test_two_halves_of_one_run_are_not_shown_different():
    benchmark = _benchmark()
    first, second = {}, {}
    for at in range(1, 13):
        runs = [((at * 7) % 10) / 10, ((at * 3) % 10) / 10, ((at * 5) % 10) / 10]
        # Each half holds the same runs, in another order.
        first[f"street-trees/{at}"] = {"skill": "street-trees", "case": at, "with_skill": runs}
        second[f"street-trees/{at}"] = {"skill": "street-trees", "case": at, "with_skill": list(reversed(runs))}
    found = benchmark.compare(_scored(first), _scored(second))
    assert found["overall"]["success"]["verdict"] == benchmark.SAME
    assert found["overall"]["success"]["value"] == 0.0
    assert found["skills"]["street-trees"]["success"]["verdict"] == benchmark.SAME


def test_only_two_runs_of_one_set_one_model_and_one_grader_compare():
    benchmark = _benchmark()
    cases = {"street-trees/1": {"skill": "street-trees", "case": 1, "with_skill": [1.0]}}
    with pytest.raises(benchmark.CompareRefused, match="different sets"):
        benchmark.compare(_scored(cases), _scored(cases, version="v2"))
    with pytest.raises(benchmark.CompareRefused, match="different models"):
        benchmark.compare(_scored(cases), _scored(cases, model="another-model"))
    # A run its model graded and one the benchmark's fixed grader graded.
    with pytest.raises(benchmark.CompareRefused, match="graded by different models"):
        benchmark.compare(_scored(cases), _scored(cases, grader="grader-model"))
