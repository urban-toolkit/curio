"""Each result of a dataflow is in a folder of the account that owns the
dataflow, and everything that shows or uses it finds it there.

alice's dataflow has a node of each kind of result: a table, a map table, a
raster, a list, a number, a text, several outputs at once, a picture, a video,
a Data Export's file, a file named by its path, and what a JavaScript node
made. One node below reads them all. She runs it, and then the folder every
result used to share, the common store, is removed.

- Her dataflow still opens with every result, her Run All computes nothing,
  and a node she changes computes on the stored results.
- So does bob, who has only its link, and a visitor of its dashboard, whose
  own run adds nothing to her folder.
- So does a copy, once the original is gone, and, for bob's, every folder of
  alice's account.
- What an editor runs is in the owner's account, its picture too, but what
  his own saved key made, which is in his.
- Deleting a dataflow takes its own folders and no others.
- What bob computed in his own tab comes with his copy, when the page names
  it as up to date and he may read it.

The sandbox is its own routes in this process, for every call the backend
makes of it (``_support/sandbox_reads.py``). The folders' own rules are in the
sandbox's ``test_results_folders.py``.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_derived_files_per_run import (  # noqa: F401 - survey is a fixture
    COLOURS,
    SURVEY,
    _png,
    survey,
)
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_copies_bring_results import IN_BLUE, _copy, _delete
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _opens, _play
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people is a fixture
    CHAIN,
    CODE,
    JS,
    NODE_MARK,
    _chain,
    _create,
    _edge,
    _node,
    _open,
    _outputs,
    _resave,
    _run,
    people,
)

PICTURE, VIDEO, NOTES = _png(COLOURS["red"]), b"a video a node cut", "noted"

DERIVES = """import pandas as pd

row = curio_derived_file("{survey}", "{photo}", 0, "{ext}", kind="{kind}")
with open(row["path"], "wb") as made:
    made.write({held!r})
return pd.DataFrame([row])"""

#: A node of each kind of result.
KINDS = {
    "table": "return pd.DataFrame({'n': [1, 2, 3]})",
    "places": (
        "import geopandas as gpd\nfrom shapely.geometry import Point\n"
        "return gpd.GeoDataFrame({'tree': ['elm']}, geometry=[Point(-87.6, 41.9)], crs='EPSG:4326')"
    ),
    "heights": (
        "import numpy as np\nimport rasterio\nfrom rasterio.transform import from_origin\n"
        "path = curio_output_file('heights.tif')\n"
        "with rasterio.open(path, 'w', driver='GTiff', width=4, height=3, count=1, dtype='float32',\n"
        "                   crs='EPSG:32616', transform=from_origin(440000, 4640000, 30, 30)) as heights:\n"
        "    heights.write(np.arange(12, dtype='float32').reshape(3, 4), 1)\n"
        "return rasterio.open(path)"
    ),
    "listed": "return [1, {'tree': 'elm'}]",
    "number": "return 7",
    "text": "return 'elm'",
    "several": "return pd.DataFrame({'n': [4]}), [5, 6], 'oak'",
    "picture": DERIVES,
    "video": DERIVES,
    "exported": "return curio_export(pd.DataFrame({'tree': ['elm']}), 'trees')",
    "notes": (
        f"path = curio_output_file('notes.txt')\nwith open(path, 'w') as notes:\n    notes.write('{NOTES}')\nreturn path"
    ),
    "script": "return [{tree: 'elm'}];",
}
#: The node below them all, which opens what each holds.
LOOKS = """def held(path):
    with open(path, 'rb') as file:
        return file.read().decode('latin-1')

return [int(input_0['n'].sum()), input_1.crs.to_epsg(), float(input_2.read(1).sum()), input_3, input_4, input_5,
        input_6[0]['n'].tolist(), list(input_6[1:]), held(input_7['path'][0]), held(input_8['path'][0]),
        input_9, held(input_10), input_11]"""
LOOKS_AGAIN = LOOKS.replace("return [int(", "return ['again', int(")
SEEN = [
    6, 4326, 66.0, [1, {"tree": "elm"}], 7, "elm", [4], [[5, 6], "oak"],
    PICTURE.decode("latin-1"), VIDEO.decode("latin-1"), "trees.csv", NOTES, [{"tree": "elm"}],
]
#: How a page reads the results it does not read as JSON.
READ_AS = {"heights": "raster", "exported": "output-file", "notes": "output-file"}


@pytest.fixture()
def computed(in_process_sandbox, monkeypatch):  # noqa: F811 - the fixture above
    """The nodes the sandbox computed so far, in order, a visitor's among
    them, when called."""
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs, viewer
    from utk_curio.backend.tests._support import sandbox_reads

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    viewer.reset()
    jobs.REGISTRY.reset()
    asked = sandbox_reads.every_call_answered_here(monkeypatch)
    yield lambda: [
        NODE_MARK.search(call.body["code"]).group(1) for call in list(asked) if call.path in ("/exec", "/execJs")
    ]
    jobs.REGISTRY.reset()


@pytest.fixture()
def every_kind(survey):  # noqa: F811 - the fixture above
    """The nodes of :data:`KINDS` and, below them, one with the code *looks*,
    with their edges, when called."""
    def spec(looks=LOOKS):
        nodes = []
        for node, code in KINDS.items():
            if code is DERIVES:
                held, ext, kind = (PICTURE, "png", "image") if node == "picture" else (VIDEO, "mp4", "video")
                code = code.format(survey=SURVEY, photo=survey, ext=ext, kind=kind, held=held)
            nodes.append(_node(node, code))
        nodes[-1].update(type=JS, content=f"// node script\n{KINDS['script']}")
        nodes.append(_node("looks", looks))
        return nodes, [_edge(node, "looks", f"in_{n}" if n else "in") for n, node in enumerate(KINDS)]

    return spec


def _the_common_store() -> Path:
    """The folder every account's results used to share."""
    from utk_curio.sandbox.util.parsers import _shared_data_dir_named

    return Path(_shared_data_dir_named())


def _lose_the_common_store():
    """Remove it. The sandbox opens an empty one the next time it needs it."""
    from utk_curio.sandbox.util.db import release_connection

    release_connection()
    shutil.rmtree(_the_common_store())


def _lose_the_account(person):
    """Remove every folder of *person*'s account, the files its nodes made too."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.sandbox.util.parsers import _shared_data_dir_named

    shutil.rmtree(users_base() / str(person.id), ignore_errors=True)
    shutil.rmtree(_shared_data_dir_named().parent / "exec-scratch" / "users" / str(person.id), ignore_errors=True)


def _results_of(person) -> set:
    """The folders of results in *person*'s account."""
    from utk_curio.backend.app.common.user_storage import users_base

    return {record.parent for record in (users_base() / str(person.id) / "results").glob("*/record.json")}


def _ran(client, people, spec, *, by="alice") -> tuple[str, dict]:
    """alice's dataflow *spec*, which *by* ran, invited to edit it when not
    alice: its id and ``{node: its output}``."""
    from utk_curio.backend.app.projects import access

    project_id = _create(client, people.tokens["alice"], *spec)
    if by != "alice":
        access.add_editor(people.alice, project_id, by)
    run = _run(client, people.tokens[by], project_id)
    assert run["status"] == "succeeded", run
    return project_id, _outputs(run)


def _value(client, token, project_id, name):
    """The value of the output *name*, as the page of *token* reads it on *project_id*."""
    from utk_curio.backend.app.execution.node_exec import plain_value

    read = client.get(f"/api/projects/{project_id}/outputs/get", query_string={"fileName": name},
                      headers=auth_headers(token))
    assert read.status_code == 200, (name, read.get_data(as_text=True)[:500])
    return plain_value(read.get_json())


def _shown(client, token, project_id, opened: dict) -> dict:
    """What the page of *token* shows of each output of *opened*."""
    shown = {}
    for node, name in opened.items():
        if node not in READ_AS:
            shown[node] = _value(client, token, project_id, name)
            continue
        read = client.get(f"/api/projects/{project_id}/outputs/{READ_AS[node]}", query_string={"fileName": name},
                          headers=auth_headers(token))
        assert read.status_code == 200, (node, read.get_data(as_text=True)[:500])
        shown[node] = read.get_data()
    return shown


def test_each_result_is_in_a_folder_of_the_account_that_owns_the_dataflow(client, people, computed, every_kind):
    """A folder for each node's, and nothing of them in the common store."""
    from utk_curio.sandbox.util.db import get_connection
    from utk_curio.sandbox.util.parsers import _shared_data_dir_named

    _project_id, made = _ran(client, people, every_kind())

    held = [set(json.loads((folder / "record.json").read_text("utf-8"))["rows"]) for folder in _results_of(people.alice)]
    assert len(held) == len(made) and all(any(name in names for names in held) for name in made.values())
    assert get_connection().execute("SELECT count(*) FROM artifacts").fetchone() == (0,)
    left = [path for path in _shared_data_dir_named().rglob("*") if path.is_file() and "curio_data.duckdb" not in path.name]
    assert left == [], "a result left a file in the common store"


def test_a_browser_test_finds_a_result_as_it_finds_an_output_of_the_common_store(
    client, people, computed, every_kind, monkeypatch,
):
    """What ``utils/sandbox.py`` reads of alice's results is what it reads of
    the outputs the same code makes in bob's tab, which has only the link."""
    from utk_curio.backend.tests._support import sandbox_reads
    from utk_curio.backend.tests.test_frontend.utils import artifact_differences, snapshot_artifact

    nodes, edges = every_kind()
    project_id, made = _ran(client, people, (nodes, edges))
    code = {node["id"]: node["content"] for node in nodes if KINDS.get(node["id"]) not in (None, DERIVES, KINDS["script"])}
    in_his_tab = {node: _play(client, people.tokens["bob"], project_id, node, content=code[node]) for node in code}
    sandbox_reads.browser_reads_answered_here(monkeypatch, client)

    for node, his in in_his_tab.items():
        assert his != made[node]
        assert artifact_differences(snapshot_artifact(made[node]), snapshot_artifact(his), node) == []
    for name, [stored] in (
        (made["listed"], [folder / f"{made['listed']}.json.zlib" for folder in _results_of(people.alice)
                          if (folder / f"{made['listed']}.json.zlib").is_file()]),
        (in_his_tab["listed"], list(_the_common_store().rglob(f"{in_his_tab['listed']}.json.zlib"))),
    ):
        sent = client.get("/api/testing/output-file", query_string={"name": name})
        assert (sent.status_code, sent.get_data()) == (200, stored.read_bytes())
    assert client.get("/api/testing/output-file", query_string={"name": "no-such-output"}).status_code == 404


@pytest.mark.parametrize("who", ["alice", "bob"], ids=["its-owner", "someone-with-its-link"])
def test_with_no_common_store_a_dataflow_opens_complete_and_its_runs_use_its_results(
    client, people, computed, every_kind, who,
):
    project_id, made = _ran(client, people, every_kind())
    shown = _shown(client, people.tokens["alice"], project_id, made)
    assert shown["looks"] == SEEN
    ran, token = computed(), people.tokens[who]
    assert sorted(ran) == sorted(made)

    _lose_the_common_store()

    assert _open(client, token, project_id, shared=who == "bob") == made
    assert _shown(client, token, project_id, made) == shown
    if who == "alice":
        assert _outputs(_run(client, token, project_id)) == made
    else:
        assert _play(client, token, project_id, "table", content=f"# node table\n{KINDS['table']}", reuseKept=True) \
            == made["table"]
    assert computed() == ran, "a run computed a node nothing changed"

    if who == "alice":
        _resave(client, token, project_id, *every_kind(LOOKS_AGAIN))
        again = _outputs(_run(client, token, project_id))["looks"]
    else:
        again = _play(client, token, project_id, "looks", inputs=[made[node] for node in KINDS],
                      content=f"# node looks\n{LOOKS_AGAIN}", reuseKept=True)
    assert computed()[len(ran):] == ["looks"]
    assert _value(client, token, project_id, again) == ["again", *SEEN]


def test_a_visitor_of_the_dashboard_uses_the_owners_results_and_adds_none_to_her_folder(client, people, computed):
    """The visitor picks Month: draw computes again, on what load made, and so
    does what reads it. What they made is the dashboard's, and the page opens
    with what it showed."""
    from utk_curio.backend.tests.test_runs.test_runs_on_a_copy import ORIGINALS, _rows, _spec, _visited

    spec = _spec()["dataflow"]
    nodes = [{**node, "content": f"# node {node['id']}\n{node['content']}"} if node["type"] == CODE else node
             for node in spec["nodes"]]
    project_id, made = _ran(client, people, (nodes, spec["edges"]))
    page = client.get(f"/api/projects/{project_id}/dashboard").get_json()
    ran, hers = computed(), _results_of(people.alice)

    _lose_the_common_store()
    visited = _visited(client, project_id)

    assert _rows(visited) == {"draw": ORIGINALS, "below": ORIGINALS, "mix": ORIGINALS * 2}
    assert sorted(computed()[len(ran):]) == ["below", "draw", "mix"], "the visitor's run computed what load made"
    assert not set(visited.values()) & set(made.values()) and _results_of(people.alice) == hers
    again = client.get(f"/api/projects/{project_id}/dashboard").get_json()
    assert again["outputs"] == page["outputs"] and page["outputs"]


@pytest.mark.parametrize("by", ["alice", "bob"], ids=["duplicate", "another-accounts-copy"])
def test_a_copy_works_once_its_original_and_all_that_was_its_owners_are_gone(client, people, computed, every_kind, by):
    alice, token = people.tokens["alice"], people.tokens[by]
    project_id, made = _ran(client, people, every_kind())
    shown, ran = _shown(client, alice, project_id, made), computed()
    copy_id = _copy(client, people, project_id, by)

    _delete(client, alice, project_id)
    _lose_the_common_store()
    if by == "bob":
        _lose_the_account(people.alice)

    assert _opens(client, token, copy_id) == (made, [])
    assert _shown(client, token, copy_id, made) == shown
    assert _outputs(_run(client, token, copy_id)) == made and computed() == ran, "the copy's Run All computed a node"
    picture = client.get(_value(client, token, copy_id, made["picture"])["image_url"][0], headers=auth_headers(token))
    assert (picture.status_code, picture.data == PICTURE) == (200, True)
    _resave(client, token, copy_id, *every_kind(LOOKS_AGAIN), name="Reuse (copy)")
    again = _outputs(_run(client, token, copy_id))["looks"]
    assert computed()[len(ran):] == ["looks"]
    assert _value(client, token, copy_id, again) == ["again", *SEEN]


def _picked(tree: str) -> tuple[list, list]:
    """Load takes the data that the text of the node above it, *tree*, picks."""
    load = {
        **_node("load", "return curio_load_data([!! data !!])"), "type": "curio.builtin/data-loading",
        "metadata": {"widgets": [{
            "name": "data", "type": "dataset", "label": "Data", "default": "",
            "options": {"pickedBy": "input_0", "choices": {
                "elm": "data.curio.example-peak-depths", "oak": "data.curio.example-park-shade",
            }},
        }]},
    }
    return [_node("tree", f"return '{tree}'"), load, _node("rows", "return len(input_0)")], [
        _edge("tree", "load"), _edge("load", "rows"),
    ]


@pytest.mark.parametrize("by", ["alice", "bob"], ids=["duplicate", "another-accounts-copy"])
def test_a_result_of_data_an_input_picks_is_up_to_date_and_so_is_its_copy(client, people, computed, by):
    """Only the value on the input says which data that is, and an open reads
    no input. Once the input picks other data, the result is out of date."""
    alice, token = people.tokens["alice"], people.tokens[by]
    project_id, made = _ran(client, people, _picked("elm"))
    ran = computed()
    assert _opens(client, alice, project_id) == (made, [])

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, token, copy_id) == (made, [])
    assert _outputs(_run(client, token, copy_id)) == made and computed() == ran, "the copy's Run All computed a node"
    _resave(client, alice, project_id, *_picked("oak"))
    picks = _outputs(_run(client, alice, project_id, target="tree"))["tree"]
    assert _opens(client, alice, project_id) == ({**made, "tree": picks}, ["load"])


def test_a_copys_results_share_their_bytes_with_the_originals(client, people, computed):
    """Two names of one file on the disk, each in its own account."""
    project_id, _made = _ran(client, people, ([_node("load", KINDS["table"])], []))
    _copy(client, people, project_id, "bob")

    files = [
        {(path.stat().st_ino, path.name) for folder in _results_of(person) for path in folder.glob("*.parquet")}
        for person in (people.alice, people.bob)
    ]

    assert len(files[0]) == 1 and files[0] == files[1]


def test_what_an_editor_ran_is_in_the_owners_account_with_its_pictures(client, people, computed, every_kind):
    """bob's results are alice's still once every folder of his is gone."""
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, every_kind(), by="bob")
    shown = _shown(client, alice, project_id, made)
    assert len(_results_of(people.alice)) == len(made) and _results_of(people.bob) == set()

    _lose_the_common_store()
    _lose_the_account(people.bob)

    assert _opens(client, alice, project_id) == (made, [])
    assert _shown(client, alice, project_id, made) == shown
    _resave(client, alice, project_id, *every_kind(LOOKS_AGAIN))
    again = _outputs(_run(client, alice, project_id))["looks"]
    assert _value(client, alice, project_id, again) == ["again", *SEEN]


def test_what_an_editors_own_saved_key_made_is_in_his_account(client, people, computed):
    """And what was made from it, which only he reads."""
    from utk_curio.backend.app.users import connection_keys

    connection_keys.default_store().put(connection_keys.storage_key_for(people.bob), "pin", "api.example.org", "4711-0815")
    nodes = [_node("load", "return 1"), _node("draw", "return len(curio_secret('pin')) + input_0"), _node("read")]

    project_id, made = _ran(client, people, (nodes, [_edge("load", "draw"), _edge("draw", "read")]), by="bob")

    assert (len(_results_of(people.alice)), len(_results_of(people.bob))) == (1, 2)
    assert _value(client, people.tokens["bob"], project_id, made["read"]) == 10


@pytest.mark.parametrize("gone", ["original", "copy"])
def test_deleting_a_dataflow_takes_its_own_results_and_no_others(client, people, computed, gone):
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain())
    hers = _results_of(people.alice)
    copy_id = _copy(client, people, project_id, "alice")
    the_copys = _results_of(people.alice) - hers
    assert len(hers) == len(the_copys) == len(CHAIN)

    _delete(client, alice, project_id if gone == "original" else copy_id)

    left = copy_id if gone == "original" else project_id
    assert _results_of(people.alice) == (the_copys if gone == "original" else hers)
    assert _opens(client, alice, left) == (made, [])
    assert _shown(client, alice, left, {"read": made["read"]}) == {"read": 1}


# ---------------------------------------------------------------------------
# What the copier's own tab computed
# ---------------------------------------------------------------------------

def _copies_his_tab(client, people, project_id, spec, *results) -> str:
    """The copy bob saves of the dataflow *spec* his tab holds, whose page
    names *results*, ``(node, output)`` each, as up to date."""
    nodes, edges = spec
    made = client.post("/api/projects", headers=auth_headers(people.tokens["bob"]), data=json.dumps({
        "name": "Reuse (copy)", "outputs": [], "copy_of": project_id,
        "spec": {"dataflow": {"name": "Reuse", "nodes": nodes, "edges": edges}},
        "results": [{"node_id": node, "filename": name, "data_type": "int"} for node, name in results],
    }))
    assert made.status_code == 201, made.get_data(as_text=True)
    return made.get_json()["id"]


@pytest.mark.parametrize("named", [True, False], ids=["up-to-date", "out-of-date"])
def test_what_bob_computed_in_his_tab_comes_with_his_copy_when_it_is_up_to_date(client, people, computed, named):
    """bob changed draw in his tab and ran it, with Save output dataset off.
    read was made from alice's draw. A result his page does not name, as it
    shows it out of date, stays in his tab."""
    bob = people.tokens["bob"]
    project_id, made = _ran(client, people, _chain())
    changed = _chain(f"{IN_BLUE} + 1")
    his = _play(client, bob, project_id, "draw", inputs=[made["load"]], kind="int", content=changed[0][1]["content"])
    ran = computed()

    copy_id = _copies_his_tab(client, people, project_id, changed, *([("draw", his)] if named else []))
    _lose_the_common_store()

    if named:
        assert _opens(client, bob, copy_id) == ({**made, "draw": his}, ["read"])
        assert _value(client, bob, copy_id, his) == 2
    else:
        assert _opens(client, bob, copy_id) == (made, ["draw"])
    now = _outputs(_run(client, bob, copy_id))
    assert computed()[len(ran):] == (["read"] if named else ["draw", "read"])
    assert _value(client, bob, copy_id, now["read"]) == 2


def test_a_copy_brings_no_result_its_caller_may_not_read(client, people, computed):
    """alice's result on a dataflow of hers bob has not opened, and one made
    in her own tab, which nobody else reads."""
    bob = people.tokens["bob"]
    project_id, made = _ran(client, people, _chain())
    _other, hers = _ran(client, people, _chain("return 4711"))
    in_her_tab = _play(client, people.tokens["alice"], None, "draw", content="# node draw\nreturn 4711")
    changed = _chain(f"{IN_BLUE} + 1")

    for named in (hers["draw"], in_her_tab, "no-such-output"):
        copy_id = _copies_his_tab(client, people, project_id, changed, ("draw", named))

        assert _opens(client, bob, copy_id) == (made, ["draw"]), named


def test_what_bobs_saved_key_made_in_his_tab_is_his_alone_in_his_copy(client, people, computed):
    from utk_curio.backend.app.users import connection_keys

    connection_keys.default_store().put(connection_keys.storage_key_for(people.bob), "pin", "api.example.org", "4711-0815")
    bob = people.tokens["bob"]
    project_id, made = _ran(client, people, _chain())
    changed = _chain("return len(curio_secret('pin'))")
    his = _play(client, bob, project_id, "draw", inputs=[made["load"]], kind="int", content=changed[0][1]["content"])

    copy_id = _copies_his_tab(client, people, project_id, changed, ("draw", his))

    assert _opens(client, bob, copy_id) == ({**made, "draw": his}, ["read"])
    seen = client.get(f"/api/projects/{copy_id}/shared", query_string={"results": "last"},
                      headers=auth_headers(people.tokens["alice"])).get_json()["outputs"]
    assert his not in {output["filename"] for output in seen}


def test_a_picture_bob_drew_in_his_tab_comes_with_his_copy(client, people, computed, survey):  # noqa: F811
    """It stays as long as the copy names it, past the sweep of files no
    result names."""
    import time

    from utk_curio.backend.app.runs import kept

    bob = people.tokens["bob"]
    draws = DERIVES.format(survey=SURVEY, photo=survey, ext="png", kind="image", held=PICTURE)
    project_id, _made = _ran(client, people, ([_node("draw", draws)], []))
    changed = f"# drawn again\n{draws}"
    his = _play(client, bob, project_id, "draw", content=f"# node draw\n{changed}")

    copy_id = _copies_his_tab(client, people, project_id, ([_node("draw", changed)], []), ("draw", his))
    kept.sweep_kept_media(time.time() + 60 * 24 * 3600)

    assert _opens(client, bob, copy_id) == ({"draw": his}, [])
    assert Path(_value(client, bob, copy_id, his)["path"][0]).read_bytes() == PICTURE
