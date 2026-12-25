"""A copy of a dataflow comes with its results, and its runs use them.

A copy is its owner's Duplicate, or the Save a copy of someone who has its
link. It gets a record of its own of each result the original shows whoever
copies it (``runs/reopen.copy_results``), under the key the copy's own run
looks up. So it opens with every output, whether or not its node saves it to
the Data Catalog, and its runs compute what changed and nothing else, as the
original's do. What is out of date in the original is out of date in the copy.

What a changed node reads comes with another account's copy: each dataset the
original's owner put in it, with a collection's downloaded photos, and the
packages it uses that the shared catalog holds.

From then on each has its own results, with their stored files, in its owner's
account: the sandbox is told to forget those of the one that goes alone.
What the files hold is ``test_results_in_account_folders.py``'s.

The sandbox is the fake of ``test_run_all_reuses_kept.py``, and so are the
people: alice, whose dataflow it is, and bob and dave, who only have its link
unless a test invites them to edit it.
"""
from __future__ import annotations

import errno
import io
import json
import time
from datetime import timedelta
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import (
    AROUND,
    _create,
    _drew,
    _gpu,
    _opens,
    _package,
    _play,
)
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people, sandbox and stored are fixtures
    CHAIN,
    REPO,
    TREES,
    _a_collection,
    _a_dataset,
    _a_javascript_node,
    _a_layer_group,
    _an_autark_load,
    _chain,
    _folders,
    _install_a_package,
    _kept,
    _listed,
    _made_at,
    _node,
    _open,
    _outputs,
    _resave,
    _reused,
    _run,
    people,
    sandbox,
    stored,
)

COPIES = pytest.mark.parametrize("by", ["alice", "bob"], ids=["duplicate", "another-accounts-copy"])
#: draw's code of :func:`_chain` once someone changed it.
IN_BLUE = "# drawn in blue now\nreturn input_0"


def _copy(client, people, project_id, by, *, shown=None, outputs=(), naming=(), told=None) -> str:
    """The copy *by* makes of *project_id*: alice's Duplicate, or the Save a
    copy of a tab open on its link, which sends the dataflow as the tab holds
    it, *shown* its nodes and edges when *by* changed them there, *naming*
    the datasets the tab adds to those it lists, and the outputs of the nodes
    that save theirs. *told*, a list, takes what the answer says did not come."""
    token = people.tokens[by]
    if by == "alice":
        made = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(token))
    else:
        spec = client.get(f"/api/projects/{project_id}/shared", headers=auth_headers(token)).get_json()["spec"]
        if shown is not None:
            spec["dataflow"]["nodes"], spec["dataflow"]["edges"] = shown
        spec["dataflow"].setdefault("datasets", []).extend(naming)
        made = client.post("/api/projects", data=json.dumps({
            "name": "Reopen (copy)", "spec": spec, "outputs": list(outputs), "copy_of": project_id,
        }), headers=auth_headers(token))
    assert made.status_code == 201, made.get_data(as_text=True)
    if told is not None:
        told.append(made.get_json().get("files_not_copied"))
    return made.get_json()["id"]


def _ran(client, people, nodes=None, edges=(), **dataflow) -> tuple[str, dict]:
    """alice's dataflow, a chain unless *nodes* are given, which she ran: its
    id and ``{node: its output}``."""
    if nodes is None:
        nodes, edges = _chain()
    project_id = _create(client, people.tokens["alice"], nodes, edges, **dataflow)
    run = _run(client, people.tokens["alice"], project_id)
    assert run["status"] == "succeeded", run
    return project_id, _outputs(run)


def _delete(client, token, project_id):
    gone = client.delete(f"/api/projects/{project_id}", headers=auth_headers(token))
    assert gone.status_code in (200, 204), gone.get_data(as_text=True)


def _import(client, token, name: str) -> str:
    """A file of trees, *name*, dropped into the Data Catalog: its id."""
    made = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(TREES), name)}, content_type="multipart/form-data",
    )
    assert made.status_code == 201, made.get_data(as_text=True)
    return made.get_json()["id"]


def _loading(dataset_id: str) -> str:
    return f'# node load\nreturn curio_load_data("{dataset_id}")'


def _ref(dataset_id: str) -> dict:
    """What a dataflow's list says of a dataset."""
    return {"datasetId": dataset_id, "dirName": f"{dataset_id}@1", "origin": "imported"}


def _holders() -> set:
    """The accounts that hold a folder of files a run derived."""
    return {account for account, _names in _folders()}


def _folder(person, dataset_id: str) -> Path:
    """Where *person*'s account holds a dataset."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    return dataset_dir(str(person.id), f"{dataset_id}@1")


# ---------------------------------------------------------------------------
# A copy opens with every result, and its runs use them
# ---------------------------------------------------------------------------

@COPIES
def test_a_copy_opens_with_every_result_and_its_runs_use_them(client, people, sandbox, by):
    """No node saves its output to the Data Catalog. dave, whom the copy's
    owner invites, and whoever has only the copy's link use them too."""
    from utk_curio.backend.app.projects import access

    token = people.tokens[by]
    project_id, made = _ran(client, people)

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, token, copy_id) == (made, [])
    access.add_editor(getattr(people, by), copy_id, "dave")
    for who, asked in ((token, {}), (token, {"target": "read"}), (token, {"targets": ["draw", "read"]}),
                       (people.tokens["dave"], {})):
        run = _run(client, who, copy_id, **asked)
        assert run["status"] == "succeeded" and _outputs(run) == made, run
        assert _reused(run) == _made_at(_kept(project_id)), "a result does not keep its date"
    by_its_link = people.tokens["bob" if by == "alice" else "alice"]
    shown = _play(client, by_its_link, copy_id, "load", content="# node load\nreturn 1", reuseKept=True)
    assert shown == made["load"]
    assert sandbox.sent() == list(CHAIN), "a run of the copy computed a node nothing changed"


def test_a_copy_of_a_copy_comes_with_the_same_results(client, people, sandbox):
    project_id, made = _ran(client, people)
    bobs = _copy(client, people, project_id, "bob")

    daves = _copy(client, people, bobs, "dave")

    assert _opens(client, people.tokens["dave"], daves) == (made, [])
    assert _outputs(_run(client, people.tokens["dave"], daves)) == made and sandbox.sent() == list(CHAIN)


@COPIES
def test_a_copy_comes_with_what_an_invited_editor_ran(client, people, sandbox, by):
    """bob's copy is of the dataflow he edits."""
    from utk_curio.backend.app.projects import access

    project_id = _create(client, people.tokens["alice"], *_chain())
    access.add_editor(people.alice, project_id, "bob")
    his = _outputs(_run(client, people.tokens["bob"], project_id))

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, people.tokens[by], copy_id) == (his, [])
    assert _outputs(_run(client, people.tokens[by], copy_id)) == his and sandbox.sent() == list(CHAIN)


@COPIES
def test_the_nodes_around_a_step_a_browser_made_use_their_results_in_a_copy(client, people, sandbox, by):
    """gpu is an Autark step on the GPU. On each run the page makes its rows
    again and stores them, once for all the runs that make the same: in the
    copy too, though alice has a package bob lacks. So b reads what it read."""
    alice, token = people.tokens["alice"], people.tokens[by]
    _install_a_package(people.alice)
    project_id = _create(client, alice, [_node("a"), _gpu(), _node("b")], AROUND)
    made = {"a": _play(client, alice, project_id, "a")}
    made["gpu"] = _drew(client, alice, project_id, made["a"])
    made["b"] = _play(client, alice, project_id, "b", inputs=[made["gpu"]])
    ran = sandbox.sent()

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, token, copy_id) == (made, [])
    assert _play(client, token, copy_id, "a", reuseKept=True) == made["a"]
    assert _drew(client, token, copy_id, made["a"]) == made["gpu"], "the copy stored the same rows again"
    assert _play(client, token, copy_id, "b", inputs=[made["gpu"]], reuseKept=True) == made["b"]
    assert sandbox.sent() == ran


def _of_a_package(client, people) -> dict:
    _package(people.alice, "test.depth-tools")
    return {"type": "test.depth-tools/depth"}


def _naming_a_package(client, people) -> dict:
    _install_a_package(people.alice)
    return {"content": "# node load\n# calls test.run-all-tools\nreturn 1"}


def _reading_a_dataset(client, people) -> dict:
    return {"content": _loading(_import(client, people.tokens["alice"], "trees.csv"))}


@pytest.mark.parametrize("load", [_of_a_package, _naming_a_package, _reading_a_dataset],
                         ids=["the-package-of-its-type", "a-package-its-code-names", "a-dataset"])
def test_a_result_is_used_though_what_made_it_stayed_with_its_owner(client, people, sandbox, load):
    """A package that alice alone has, a model among them, does not come with
    bob's copy, nor does a dataset her dataflow does not list. The result
    does, and a run of the node computes nothing, so it misses neither."""
    nodes, edges = _chain()
    nodes[0].update(load(client, people))
    project_id, made = _ran(client, people, nodes, edges, packages=["test.depth-tools@1"])
    ran, bob = sandbox.sent(), people.tokens["bob"]

    copy_id = _copy(client, people, project_id, "bob")

    assert _opens(client, bob, copy_id) == (made, [])
    for asked in ({}, {"target": "load"}, {"target": "read"}):
        run = _run(client, bob, copy_id, **asked)
        assert run["status"] == "succeeded", run
        assert _outputs(run).items() <= made.items() and all(_reused(run).values()), run
    assert sandbox.sent() == ran


@COPIES
@pytest.mark.parametrize("make", [_a_dataset, _a_layer_group, _a_collection, _a_javascript_node, _an_autark_load],
                         ids=["dataset", "layer-group", "collection", "javascript", "autark-load"])
def test_every_kind_of_step_uses_its_result_in_a_copy(client, people, sandbox, tmp_path, monkeypatch, make, by):
    """Each kind whose key is built from something else than its code and its
    inputs: what a copy records it under is what the copy's run looks up."""
    alice = people.tokens["alice"]
    node, dataset_id = make(client, alice, tmp_path, monkeypatch)
    project_id = _create(client, alice, [node])
    if dataset_id:
        _listed(client, alice, project_id, dataset_id)
    made = _outputs(_run(client, alice, project_id))

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, people.tokens[by], copy_id) == (made, [])
    assert _outputs(_run(client, people.tokens[by], copy_id)) == made
    assert len(sandbox.sent()) == 1, "the copy's Run All computed the step again"


@COPIES
def test_a_copy_whose_nodes_save_their_outputs_uses_them_and_saves_none_twice(stored, client, people, by):
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    nodes, edges = _chain()
    project_id, made = _ran(client, people, [{**node, "saveOutputDataset": True} for node in nodes], edges)
    copy_id = _copy(client, people, project_id, by, outputs=[
        {"node_id": node, "filename": name, "data_type": "dataframe"} for node, name in made.items()
    ])
    store = _folder(getattr(people, by), "computed.any").parent

    def saved() -> set:
        return {folder.name for folder in store.iterdir() if folder.name.startswith("computed.")}

    came = saved()
    assert came >= {f"{computed_dataset_id(node, copy_id)}@1" for node in CHAIN}
    assert _opens(client, people.tokens[by], copy_id) == (made, [])
    assert _outputs(_run(client, people.tokens[by], copy_id)) == made
    assert stored.sent() == list(CHAIN), "the copy's Run All computed a node again"
    assert saved() == came


# ---------------------------------------------------------------------------
# The datasets it lists and the packages it uses come too
# ---------------------------------------------------------------------------

def test_a_copy_brings_each_dataset_its_original_lists(client, people, sandbox):
    """bob's next run computes nothing, and once he changes the node that
    loads the dataset, his run reads his own copy of it."""
    alice, bob = people.tokens["alice"], people.tokens["bob"]
    trees = _import(client, alice, "trees.csv")
    project_id = _create(client, alice, [_node("load", content=_loading(trees))])
    _listed(client, alice, project_id, trees)
    made = _outputs(_run(client, alice, project_id))

    copy_id = _copy(client, people, project_id, "bob")

    his = _folder(people.bob, trees)
    assert (his / "manifest.json").is_file(), "the dataset did not come with the copy"
    assert _opens(client, bob, copy_id) == (made, [])
    assert _outputs(_run(client, bob, copy_id)) == made and sandbox.sent() == ["load"]
    _play(client, bob, copy_id, "load", content=_loading(trees) + ".head()", reuseKept=True)
    assert sandbox.sent() == ["load", "load"]
    read = Path(sandbox.bodies["load"]["dataset_paths"][trees])
    assert read.is_relative_to(his) and read.read_bytes() == TREES


@pytest.mark.parametrize("rows_differ", [True, False], ids=["other-rows", "the-same-rows"])
def test_a_dataset_the_copier_has_already_stays_and_the_copy_says_when_it_is_another_version(
    client, people, sandbox, rows_differ,
):
    """bob's first copy brought it, and his first copy goes on loading it.
    alice wrote it again since: his second copy shows her result all the
    same."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

    alice, bob = people.tokens["alice"], people.tokens["bob"]
    trees = _import(client, alice, "trees.csv")
    project_id = _create(client, alice, [_node("load", content=_loading(trees))])
    _listed(client, alice, project_id, trees)
    _copy(client, people, project_id, "bob")
    hers, his = _folder(people.alice, trees), _folder(people.bob, trees)
    rows, name = load_dataset_manifest(hers).data_file, load_dataset_manifest(hers).name
    (hers / rows).write_bytes(TREES + b"3,ash\n" if rows_differ else TREES)
    manifest = json.loads((hers / "manifest.json").read_text("utf-8"))
    (hers / "manifest.json").write_text(json.dumps({**manifest, "updatedAt": "2027-01-01T00:00:00Z"}), "utf-8")
    made, told = _outputs(_run(client, alice, project_id)), []

    copy_id = _copy(client, people, project_id, "bob", told=told)

    said = f"Your account already has another version of {name}, and the copy loads that one."
    assert told == [said if rows_differ else None]
    assert (his / rows).read_bytes() == TREES
    assert _opens(client, bob, copy_id) == (made, [])


@pytest.mark.parametrize("of_her_duplicate", [False, True], ids=["a-copy-of-it", "a-copy-of-its-owners-duplicate"])
def test_a_dataset_its_original_does_not_list_does_not_come(client, people, sandbox, of_her_duplicate):
    """Three datasets of alice's, each named in the copy bob saves: one an
    editor's tab wrote into her dataflow, one that tab took out, which she
    had added, and one bob's own tab names. Her Duplicate lists none of them
    either."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import access

    alice = people.tokens["alice"]
    written, taken_out, named = (_import(client, alice, name) for name in ("a.csv", "b.csv", "c.csv"))
    project_id = _create(client, alice, [_node("load")])
    _listed(client, alice, project_id, taken_out)
    access.add_editor(people.alice, project_id, "dave")
    with dataflow_docs.writing(
        str(people.alice.id), project_id, dataflow_docs.person(str(people.dave.id), "edit"),
    ) as spec:
        spec["dataflow"]["datasets"] = [_ref(written)]
    if of_her_duplicate:
        project_id = _copy(client, people, project_id, "alice")

    copy_id = _copy(client, people, project_id, "bob", naming=[_ref(taken_out), _ref(named)])

    listed = client.get(f"/api/projects/{copy_id}", headers=auth_headers(people.tokens["bob"])).get_json()["spec"]
    assert [ref["datasetId"] for ref in listed["dataflow"]["datasets"]] == [written, taken_out, named]
    assert [d for d in (written, taken_out, named) if _folder(people.bob, d).exists()] == []


@pytest.mark.parametrize("all_its_rows", [False, True], ids=["one-of-its-rows", "all-its-rows"])
def test_a_copy_brings_a_collection_whole_with_its_downloaded_photos(client, people, monkeypatch, all_its_rows):
    """bob held some of its rows already, and none of the photos."""
    import pandas as pd

    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.infrastructure import media_dirs, storage
    from utk_curio.backend.tests.test_discovery.test_storage_media import EXAMPLE, collection

    monkeypatch.setenv(storage.ENV_ROOT, str(REPO / "discovery"))
    alice = people.tokens["alice"]
    dataset, index = collection(client, auth_headers(alice), "survey", source=EXAMPLE)
    photos = index[index["kind"] == "image"]["file_id"].tolist()
    hers, his = (_folder(person, dataset["id"]) for person in (people.alice, people.bob))
    carry._carry_collection(hers, his, set(index["file_id"]) if all_its_rows else {photos[0]})
    cached = {
        person: media_dirs.media_work_root(str(person.id)) / "objects" / dataset["id"] / f"{photos[0]}.jpg"
        for person in (people.alice, people.bob)
    }
    cached[people.alice].parent.mkdir(parents=True)
    cached[people.alice].write_bytes(b"a photo alice's Curio had downloaded")
    project_id = _create(client, alice, [_node("load")])
    _listed(client, alice, project_id, dataset["id"])

    _copy(client, people, project_id, "bob")

    held = pd.read_parquet(his / load_dataset_manifest(his).data_file)
    assert sorted(held["file_id"]) == sorted(index["file_id"]), "a part of the collection came"
    assert cached[people.bob].read_bytes() == cached[people.alice].read_bytes()


def test_a_copy_brings_the_packages_it_uses_that_the_shared_catalog_holds(client, people, sandbox):
    """They come before its results are recorded, whose keys hold the
    packages of bob's account: opening the copy adds none, and his run
    computes nothing."""
    from utk_curio.backend.app.packages.application.store_install import _ensure_user_store_install
    from utk_curio.backend.app.packages.repositories.store import package_dir

    bob = people.tokens["bob"]
    _ensure_user_store_install(str(people.alice.id), "curio.media@1", libraries=False)
    nodes, edges = _chain()
    nodes[0]["type"] = "curio.media/video-frames"
    project_id, made = _ran(client, people, nodes, edges, packages=["curio.media@1"])

    copy_id = _copy(client, people, project_id, "bob")

    for package in ("curio.media@1", "curio.rasterization@1"):
        assert (package_dir(str(people.bob.id), package) / "manifest.json").is_file(), package
    assert _opens(client, bob, copy_id) == (made, [])
    assert _outputs(_run(client, bob, copy_id)) == made and sandbox.sent() == list(CHAIN)


# ---------------------------------------------------------------------------
# What changed computes, there alone
# ---------------------------------------------------------------------------

@COPIES
def test_a_change_in_a_copy_or_in_its_original_computes_there_alone(client, people, sandbox, by):
    alice, token = people.tokens["alice"], people.tokens[by]
    project_id, first = _ran(client, people)
    copy_id = _copy(client, people, project_id, by)
    _resave(client, token, copy_id, *_chain(IN_BLUE), name="Reopen (copy)")

    changed = _outputs(_run(client, token, copy_id))

    assert sandbox.sent() == [*CHAIN, "draw", "read"], "the copy did not compute exactly the changed node and below"
    assert changed["load"] == first["load"] and not {changed["draw"], changed["read"]} & set(first.values())
    assert _outputs(_run(client, token, copy_id)) == changed, "the copy's next run did not use its own results"
    assert _opens(client, alice, project_id) == (first, []) and _outputs(_run(client, alice, project_id)) == first
    assert sandbox.sent() == [*CHAIN, "draw", "read"]

    _resave(client, alice, project_id, *_chain("# in red\nreturn input_0"), name="Reopen")
    hers = _outputs(_run(client, alice, project_id))

    assert sandbox.sent() == [*CHAIN, *("draw", "read") * 2]
    assert not {hers["draw"], hers["read"]} & {*first.values(), *changed.values()}
    assert _opens(client, token, copy_id) == (changed, []) and _outputs(_run(client, token, copy_id)) == changed


@COPIES
def test_what_is_out_of_date_in_the_original_is_out_of_date_in_its_copy(client, people, sandbox, by):
    """alice changed draw and ran nothing since."""
    alice, token = people.tokens["alice"], people.tokens[by]
    project_id, first = _ran(client, people)
    _resave(client, alice, project_id, *_chain(IN_BLUE), name="Reopen")
    assert _opens(client, alice, project_id) == (first, ["draw"])

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, token, copy_id) == (first, ["draw"])
    computed = _outputs(_run(client, token, copy_id))
    assert sandbox.sent() == [*CHAIN, "draw", "read"] and computed["load"] == first["load"]
    assert _opens(client, token, copy_id) == (computed, [])


@COPIES
def test_after_an_update_of_curio_a_copy_computes_again_as_its_original_does(client, people, sandbox, monkeypatch, by):
    """Nothing in the dataflow changed, so both open with every result."""
    alice, token = people.tokens["alice"], people.tokens[by]
    project_id, made = _ran(client, people)
    before = _copy(client, people, project_id, by)
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    after = _copy(client, people, project_id, by)

    for who, dataflow in ((alice, project_id), (token, before), (token, after)):
        ran = len(sandbox.sent())
        assert _opens(client, who, dataflow) == (made, [])
        _run(client, who, dataflow)
        assert sandbox.sent()[ran:] == list(CHAIN), "a run used what an earlier version of Curio computed"


def test_a_node_changed_while_watching_is_out_of_date_in_the_copy(client, people, sandbox):
    """bob's tab holds other code for draw when he saves the copy."""
    bob = people.tokens["bob"]
    project_id, first = _ran(client, people)

    copy_id = _copy(client, people, project_id, "bob", shown=_chain(IN_BLUE))

    assert _opens(client, bob, copy_id) == (first, ["draw"])
    _run(client, bob, copy_id)
    assert sandbox.sent() == [*CHAIN, "draw", "read"]


def test_a_result_saved_with_the_copy_shows_over_the_originals(stored, client, people):
    """bob ran his own draw while watching, with Save output dataset on, so
    his result is saved with the copy. read was made from alice's."""
    bob = people.tokens["bob"]
    project_id, first = _ran(client, people)
    nodes, edges = _chain(IN_BLUE, saveOutputDataset=True)
    his = _play(client, bob, project_id, "draw", inputs=[first["load"]], content=nodes[1]["content"], saveOutputDataset=True)
    assert his != first["draw"]

    copy_id = _copy(client, people, project_id, "bob", shown=(nodes, edges),
                    outputs=[{"node_id": "draw", "filename": his, "data_type": "dataframe"}])

    assert _opens(client, bob, copy_id) == ({**first, "draw": his}, ["read"])


# ---------------------------------------------------------------------------
# What does not come
# ---------------------------------------------------------------------------

def _made_with_alices_key(project_id, *nodes):
    """*nodes*' results as a run that was handed a saved key of alice's, and
    the runs on its result, leave them: hers alone."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.extensions import db

    KeptStepOutput.query.filter_by(project_id=project_id).filter(KeptStepOutput.node_id.in_(nodes)).update(
        {"private_to": kept.OWNER_ONLY},
    )
    db.session.commit()


def test_a_result_made_with_a_saved_key_comes_with_its_owners_copy_alone(client, people, sandbox):
    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id, made = _ran(client, people)
    _made_with_alices_key(project_id, "draw", "read")

    hers, his = (_copy(client, people, project_id, by) for by in ("alice", "bob"))

    assert _opens(client, alice, hers) == (made, [])
    assert _outputs(_run(client, alice, hers)) == made and sandbox.sent() == list(CHAIN)
    assert _open(client, bob, hers, shared=True) == {"load": made["load"]}, "whoever has the copy's link reads her key's"
    assert _opens(client, bob, his) == ({"load": made["load"]}, [])
    _run(client, bob, his)
    assert sandbox.sent() == [*CHAIN, "draw", "read"]


@COPIES
def test_a_copy_says_so_when_the_sandbox_copies_no_result(client, people, sandbox, monkeypatch, by):
    """The copy is made by then, and computes its nodes."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError, timeout_words
    from utk_curio.backend.app.runs import kept

    words, told = timeout_words("/artifact-sessions/copy", kept.SESSIONS_COPY_TIMEOUT), []
    project_id, _made = _ran(client, people)

    def out_of_time(_copies):
        raise SandboxTransportError({"message": words}, 504)

    monkeypatch.setattr(kept, "copy_sessions", out_of_time)
    copy_id = _copy(client, people, project_id, by, told=told)

    assert told == [f"The files of Reopen could not be copied: {words}"]
    assert _open(client, people.tokens[by], copy_id) == {}


def test_a_result_that_goes_before_its_files_are_copied_does_not_come(client, people, sandbox, monkeypatch):
    """The sandbox has forgotten its files by then: the copy says one did not
    come, and computes it."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.runs import kept

    alice, told = people.tokens["alice"], []
    project_id, made = _ran(client, people)
    bring = carry.bring

    def while_she_deletes_it(*args, **kwargs):
        bring(*args, **kwargs)
        kept.forget_node(project_id, "draw")

    monkeypatch.setattr(carry, "bring", while_she_deletes_it)
    copy_id = _copy(client, people, project_id, "alice", told=told)

    assert told[0].count("could not be copied") == 1, told
    assert "draw" not in _open(client, alice, copy_id)
    _run(client, alice, copy_id)
    assert sandbox.sent() == [*CHAIN, "draw", "read"], sandbox.sent()
    assert _open(client, alice, copy_id)["load"] == made["load"]


def test_a_result_that_goes_once_its_files_are_copied_comes_all_the_same(client, people, sandbox, monkeypatch):
    """The copy has files of its own by then."""
    from utk_curio.backend.app.runs import kept

    bob, told = people.tokens["bob"], []
    project_id, made = _ran(client, people)
    keep = kept.keep_copies

    def once_she_deleted_it(*args):
        assert kept.forget_node(project_id, "draw") == 1
        keep(*args)

    monkeypatch.setattr(kept, "keep_copies", once_she_deleted_it)
    copy_id = _copy(client, people, project_id, "bob", told=told)

    assert _opens(client, bob, copy_id) == (made, []) and told == [None]
    assert _outputs(_run(client, bob, copy_id)) == made and sandbox.sent() == list(CHAIN)


def test_no_result_of_a_copy_whose_records_could_not_be_saved_is_left(client, people, sandbox, monkeypatch):
    """Its files were copied by then, and nothing would name them."""
    from utk_curio.backend.app.runs import kept

    project_id, _made = _ran(client, people)
    sessions, copy_sessions = [], kept.copy_sessions

    def noted(copies):
        sessions.extend(to for _ids, _session, to in copies)
        return copy_sessions(copies)

    def refused(*_args):
        raise RuntimeError("the database is busy")

    monkeypatch.setattr(kept, "copy_sessions", noted)
    monkeypatch.setattr(kept, "keep_copies", refused)
    copy_id = _copy(client, people, project_id, "alice")

    assert _kept(copy_id) == [] and _open(client, people.tokens["alice"], copy_id) == {}
    assert len(sessions) == len(CHAIN) and set(sandbox.forgotten) == set(sessions)


def test_the_files_of_a_result_that_do_not_fit_are_copied_once(client, people, sandbox, monkeypatch):
    """read hands on the rows of draw, so its result names draw's files too:
    neither comes, the copy says so once, and load's does."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.runs import kept

    project_id, made = _ran(client, people)
    [draws] = [kept.folders_of(entry) for entry in _kept(project_id) if entry.node_id == "draw"]
    bring, tried, told = carry.bring, [], []

    def with_no_room_for_draws(*args, runs=(), name, **kwargs):
        if draws <= set(runs):
            tried.append(runs)
            raise carry.FilesNotCopied(name, OSError(errno.ENOSPC, "full"))
        bring(*args, runs=runs, name=name, **kwargs)

    monkeypatch.setattr(carry, "bring", with_no_room_for_draws)
    copy_id = _copy(client, people, project_id, "bob", told=told)

    assert len(tried) == 1 and told[0] and told[0].count("could not be copied") == 1, (tried, told)
    assert _open(client, people.tokens["bob"], copy_id) == {"load": made["load"]}


def test_files_bobs_first_copy_held_come_again_when_it_goes_while_his_second_is_made(
    client, people, sandbox, monkeypatch,
):
    from utk_curio.backend.app.runs import kept

    project_id, _made = _ran(client, people)
    first = _copy(client, people, project_id, "bob")
    keep = kept.keep_copies

    def once_the_first_went(*args):
        kept.forget_dataflows([first])
        assert _holders() == {str(people.alice.id)}
        keep(*args)

    monkeypatch.setattr(kept, "keep_copies", once_the_first_went)
    _copy(client, people, project_id, "bob")

    assert _holders() == {str(people.alice.id), str(people.bob.id)}


# ---------------------------------------------------------------------------
# Each drops its own
# ---------------------------------------------------------------------------

@COPIES
@pytest.mark.parametrize("first_gone", ["original", "copy"])
def test_each_delete_takes_the_dataflows_own_stored_files_and_no_others(client, people, sandbox, by, first_gone):
    from utk_curio.common.kept_sessions import account_of

    project_id, made = _ran(client, people)
    copy_id = _copy(client, people, project_id, by)
    theirs = {project_id: people.tokens["alice"], copy_id: people.tokens[by]}
    holds = {project_id: str(people.alice.id), copy_id: str(getattr(people, by).id)}
    sessions = {each: {entry.session_id for entry in _kept(each)} for each in holds}
    gone, left = (project_id, copy_id) if first_gone == "original" else (copy_id, project_id)
    assert _holders() == set(holds.values()), "the file draw derived is not in the account of each"
    assert {each: {account_of(session) for session in sessions[each]} for each in holds} == {
        each: {account} for each, account in holds.items()
    }, "a result is not in the account of its dataflow's owner"
    assert len(sessions[gone] | sessions[left]) == 2 * len(CHAIN), "the two name the same stored files"

    _delete(client, theirs[gone], gone)

    assert set(sandbox.forgotten) == sessions[gone], "the sandbox was told to forget what the other dataflow shows"
    assert _holders() == {holds[left]}
    assert _opens(client, theirs[left], left) == (made, [])
    assert _outputs(_run(client, theirs[left], left)) == made and sandbox.sent() == list(CHAIN)
    _delete(client, theirs[left], left)
    assert set(sandbox.forgotten) == sessions[gone] | sessions[left]
    assert _holders() == set()


def test_the_sweep_takes_what_a_run_derived_from_the_account_whose_results_are_gone(client, people, sandbox):
    """alice's results went and left draw's file, as a backend stopped
    between the two leaves it. The results of bob's copy name a folder of the
    same name, his own, which stays."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.extensions import db

    project_id, _made = _ran(client, people)
    _copy(client, people, project_id, "bob")
    KeptStepOutput.query.filter_by(project_id=project_id).delete()
    db.session.commit()
    assert _holders() == {str(people.alice.id), str(people.bob.id)}

    kept.sweep_kept_media(time.time() + timedelta(days=60).total_seconds())

    assert _holders() == {str(people.bob.id)}


def test_a_run_on_a_copy_reads_the_files_of_the_copys_accounts_alone(client, people, sandbox):
    """So a file its inputs name in alice's folder is opened in bob's, who
    copied her dataflow, by his runs and by those of dave, whom he invited
    (``own_files.owned``), and never in hers."""
    from utk_curio.backend.app.projects import access

    project_id, _made = _ran(client, people)
    copy_id = _copy(client, people, project_id, "bob")
    access.add_editor(people.bob, copy_id, "dave")
    bob, dave = str(people.bob.id), str(people.dave.id)

    for who, accounts in (("bob", [bob]), ("dave", [dave, bob])):
        run = _run(client, people.tokens[who], copy_id, target="read", fresh=True)
        sent = sandbox.bodies["read"]
        assert run["status"] == "succeeded" and sandbox.sent()[-1] == "read"
        assert [sent["user_key"], *sent.get("library_keys", [])] == accounts


@COPIES
@pytest.mark.parametrize("first_run", ["original", "copy"])
def test_one_computing_again_takes_nothing_from_the_other(client, people, sandbox, by, first_run):
    """Its new results take its old ones' place, which the next sweeps drop,
    and past their days each still shows the last it had."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    project_id, made = _ran(client, people)
    copy_id = _copy(client, people, project_id, by)
    theirs = {project_id: people.tokens["alice"], copy_id: people.tokens[by]}
    again, other = (project_id, copy_id) if first_run == "original" else (copy_id, project_id)
    before = {entry.session_id for entry in _kept(again)}

    anew = _outputs(_run(client, theirs[again], again, fresh=True))
    for later in (timedelta(hours=2), timedelta(days=60)):
        kept.prune(naive_utc_now() + later)

    assert not set(anew.values()) & set(made.values())
    assert set(sandbox.forgotten) == before, "the sandbox was told to forget what the other dataflow shows"
    assert _opens(client, theirs[other], other) == (made, [])
    assert _opens(client, theirs[again], again) == (anew, [])
    assert _outputs(_run(client, theirs[other], other)) == made and sandbox.sent() == [*CHAIN, *CHAIN]
