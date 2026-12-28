"""The owner's runs of a saved dataflow are kept seven days, as a viewer's are.

A play or a run on the server by the dataflow's owner runs in a kept session
(``execution/node_exec._kept_run``) and keeps its output under the key a
viewer's run of the same step computes (``runs/kept.py``), in the account of
the dataflow's owner, which its session names. The owner reads it
through the dataflow's routes from any sign-in, and so does whoever opens the
dataflow. A run whose input is not the dataflow's own, and the run of someone
the owner did not invite, runs in the caller's session, as
before; the dataflow's kept
outputs among its inputs are read under the sessions that made them. What a
wrapper among its inputs names counts as one of its inputs, and so does the
output a raster held inline names it was read from, and each output a Data
Pool gathers on one of its circles. So are
the owner's reads on the routes that name no dataflow, which a package's node
uses. What the owner's keys made, and anything made from it, is the owner's
alone, for its full days.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project
from utk_curio.common.kept_sessions import account_of, is_kept_session, new_session_id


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


@pytest.fixture()
def sandbox(monkeypatch):
    """The sandbox as these runs meet it: a run answers an artifact named
    after its node, which is all its session made; a read is noted with the
    session it names."""
    from utk_curio.backend import config
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    state = {"runs": {}, "made": {}, "reads": [], "forgotten": []}

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        state["runs"][node] = body
        state["made"][body.get("output_session") or body["session_id"]] = f"art-{node}"
        return _Reply({"stdout": [], "stderr": "", "output": {"path": f"art-{node}", "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        state["forgotten"].extend(named)
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        state["reads"].append(kwargs["params"])
        return _Reply({"rows": []})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(api_routes, "_sandbox_call", read)
    return state


def _play(client, token, project_id, node, *, input_path=""):
    response = client.post("/processPythonCode", data=json.dumps({
        "code": f"    # node {node}\n    return input_0\n",
        "nodeType": "PYTHON_COMPUTATION", "nodeId": node, "dataflowId": project_id,
        "input": {"path": input_path, "dataType": "dataframe" if input_path else "str"},
        "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def _sign_in(db, user, token):
    from utk_curio.backend.app.users.models import UserSession

    db.session.add(UserSession(user_id=user.id, token=token))
    db.session.commit()
    return token


def _other_account(db):
    from utk_curio.backend.app.users.models import User, UserSession

    other = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(other)
    db.session.flush()
    db.session.add(UserSession(user_id=other.id, token="bob-token-789"))
    db.session.commit()
    return other, "bob-token-789"


def _read(client, token, project_id, name):
    response = client.get(
        f"/api/projects/{project_id}/outputs/get", query_string={"fileName": name},
        headers=auth_headers(token),
    )
    assert response.status_code == 200, response.get_data(as_text=True)


def test_a_play_is_read_after_a_new_sign_in(client, db, user_and_token, sandbox):
    user, token = user_and_token
    project_id = create_project(client, token, name="Kept plays")
    _play(client, token, project_id, "a")
    session = sandbox["runs"]["a"]["session_id"]
    assert is_kept_session(session)

    later = _sign_in(db, user, "alice-token-later")
    _read(client, later, project_id, "art-a")

    assert sandbox["reads"][-1]["sessionId"] == session
    entry = KeptStepOutput.query.filter_by(project_id=project_id, node_id="a").one()
    assert (entry.made_by, entry.private_to, entry.output_path) == ("owner", None, "art-a")
    assert account_of(session) == str(user.id), "the session names no folder of the owner's account"


def test_another_account_reads_a_kept_output_through_the_dataflow_alone(client, db, user_and_token, sandbox):
    """guard, the owner's rule: whoever has the dataflow's link reads its
    results, through that dataflow and no other."""
    user, token = user_and_token
    project_id = create_project(client, token, name="Kept plays")
    _play(client, token, project_id, "a")
    _other, other_token = _other_account(db)
    another = create_project(client, other_token, name="Another dataflow")

    _read(client, other_token, project_id, "art-a")
    _read(client, other_token, another, "art-a")

    assert [read["sessionId"] for read in sandbox["reads"]] == [sandbox["runs"]["a"]["session_id"], other_token]


def test_a_play_reads_the_dataflows_kept_output_in_a_kept_session(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = create_project(client, token, name="Kept plays")
    _play(client, token, project_id, "a")

    _play(client, token, project_id, "b", input_path="art-a")

    assert sandbox["runs"]["b"]["file_path"] == "art-a"
    assert is_kept_session(sandbox["runs"]["b"]["session_id"])
    assert sandbox["runs"]["b"]["imports_session"] == token


def test_an_input_from_another_dataflow_runs_in_the_callers_session(client, user_and_token, sandbox):
    """A kept session reads any kept output, so only the dataflow's own
    reach one: another dataflow's output keeps the caller's session, where
    the sandbox serves only the caller's own artifacts."""
    user, token = user_and_token
    first = create_project(client, token, name="First")
    second = create_project(client, token, name="Second")
    _play(client, token, first, "a")

    _play(client, token, second, "b", input_path="art-a")

    assert sandbox["runs"]["b"]["session_id"] == token
    assert KeptStepOutput.query.filter_by(project_id=second).count() == 0


def _record_as_saved(client, token, user, project_id, name):
    """*name* recorded as node ``n1``'s saved output in the manifest, with a
    computed dataset for ``n1``, as a save records one."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    user_key = _user_dir_key(user)
    install_computed_file_for_node(user_key, b"a\n1\n", "n1.csv", "csv", node_id="n1", dataflow_id=project_id)
    storage.record_outputs(user_key, project_id, [{"node_id": "n1", "filename": name}])


def test_a_saved_input_another_kept_run_made_runs_in_the_callers_session(client, user_and_token, sandbox):
    """A saved output is read from the store first, and a kept session reads
    any kept run's artifact: a name a manifest records that another kept run
    made, a viewer's of someone else's dashboard say, never reaches one."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    user, token = user_and_token
    project_id = create_project(client, token, name="Crafted")
    theirs = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=new_session_id())
    _record_as_saved(client, token, user, project_id, theirs)

    _play(client, token, project_id, "b", input_path=theirs)

    assert sandbox["runs"]["b"]["session_id"] == token
    assert sandbox["runs"]["b"]["saved_paths"][theirs]["path"]


def test_a_saved_input_the_caller_made_runs_in_a_kept_session(client, user_and_token, sandbox):
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    user, token = user_and_token
    project_id = create_project(client, token, name="Reopened")
    mine = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=token)
    _record_as_saved(client, token, user, project_id, mine)

    _play(client, token, project_id, "b", input_path=mine)

    assert is_kept_session(sandbox["runs"]["b"]["session_id"])
    assert sandbox["runs"]["b"]["saved_paths"][mine]["path"]


def test_a_collaborators_play_stays_in_their_own_session(client, db, user_and_token, sandbox):
    user, token = user_and_token
    project_id = create_project(client, token, name="Shared")
    _other, other_token = _other_account(db)

    _play(client, other_token, project_id, "a")

    assert sandbox["runs"]["a"]["session_id"] == other_token
    assert KeptStepOutput.query.filter_by(project_id=project_id).count() == 0


def _play_reading(client, token, project_id, node, names):
    """A play of *node* whose input circles hold *names*, as the canvas sends
    a node with several inputs."""
    response = client.post("/processPythonCode", data=json.dumps({
        "code": f"    # node {node}\n    return input_0\n",
        "nodeType": "PYTHON_COMPUTATION", "nodeId": node, "dataflowId": project_id,
        "input": {"dataType": "outputs", "data": [{"path": name, "dataType": "dataframe"} for name in names]},
        "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def test_a_run_that_is_not_kept_reads_the_dataflows_kept_input_under_its_session(client, user_and_token, sandbox):
    """A node below a step only the browser makes reads that step's layers,
    which the tab stored under its sign-in, beside an output the owner's run
    kept. The run is not kept, and its session cannot read a kept artifact,
    so the backend names the kept session for that input."""
    user, token = user_and_token
    project_id = create_project(client, token, name="Below the browser")
    _play(client, token, project_id, "a")
    kept_session = sandbox["runs"]["a"]["session_id"]

    _play_reading(client, token, project_id, "c", ["art-a", "layers-the-tab-stored"])

    run = sandbox["runs"]["c"]
    assert run["session_id"] == token
    assert run["saved_paths"] == {"art-a": {"session": kept_session}}
    assert KeptStepOutput.query.filter_by(project_id=project_id, node_id="c").count() == 0


def test_no_run_is_granted_what_another_dataflow_kept(client, user_and_token, sandbox):
    user, token = user_and_token
    first = create_project(client, token, name="First")
    second = create_project(client, token, name="Second")
    _play(client, token, first, "a")

    _play_reading(client, token, second, "c", ["art-a", "layers-the-tab-stored"])

    assert sandbox["runs"]["c"]["session_id"] == token
    assert "saved_paths" not in sandbox["runs"]["c"]


def test_a_run_of_someone_not_invited_reads_the_dataflows_kept_input_and_stays_in_their_own_session(
    client, db, user_and_token, sandbox, monkeypatch,
):
    """Whoever opens the dataflow by its link runs a node on the results it
    opened with: the run is told the session that made its input, and is not
    kept. What the owner's saved key made is no input of theirs."""
    from utk_curio.backend.app.execution import node_exec

    user, token = user_and_token
    project_id = create_project(client, token, name="Shared")
    monkeypatch.setattr(node_exec, "resolve_secrets",
                        lambda code, user, **_: {"k": "v"} if "# node keyed" in code else {})
    _play(client, token, project_id, "a")
    _play(client, token, project_id, "keyed")
    _other, other_token = _other_account(db)

    _play(client, other_token, project_id, "b", input_path="art-a")
    _play(client, other_token, project_id, "c", input_path="art-keyed")

    ran = sandbox["runs"]
    assert {node: (ran[node]["session_id"], ran[node].get("saved_paths")) for node in ("b", "c")} == {
        "b": (other_token, {"art-a": {"session": ran["a"]["session_id"]}}), "c": (other_token, None),
    }
    assert {entry.node_id for entry in KeptStepOutput.query.filter_by(project_id=project_id)} == {"a", "keyed"}


def _wrapper(session, *names):
    """A persisted ``outputs`` wrapper naming *names*, as a node that hands
    its inputs on stores one, made in *session*: its id."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(
        {"dataType": "outputs", "data": [{"path": name, "dataType": "dataframe"} for name in names]},
        node_id="w", session_id=session,
    )


def _kept_wrapper(db, project_id, *names):
    """A wrapper naming *names* that the owner's runs of *project_id* kept,
    as the play of a node returning one keeps it: its id."""
    session = new_session_id()
    wrapper = _wrapper(session, *names)
    now = naive_utc_now()
    db.session.add(KeptStepOutput(
        project_id=project_id, node_id="w", step_key="w" * 64, session_id=session,
        output=json.dumps({"path": wrapper, "dataType": "dict"}), output_path=wrapper,
        artifact_ids=json.dumps([wrapper]), made_by=kept.MADE_BY_OWNER, created_at=now, used_at=now,
    ))
    db.session.commit()
    return wrapper


def _play_on(client, token, project_id, node, input_ref):
    """A play of *node* whose one input is *input_ref*."""
    response = client.post("/processPythonCode", data=json.dumps({
        "code": f"    # node {node}\n    return input_0\n",
        "nodeType": "PYTHON_COMPUTATION", "nodeId": node, "dataflowId": project_id,
        "input": input_ref, "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert response.status_code == 200, response.get_data(as_text=True)


def test_a_run_that_is_not_kept_is_granted_the_kept_outputs_a_wrapper_it_reads_names(
    client, user_and_token, sandbox,
):
    """The sandbox reads what a wrapper names for the run whose input it is
    (``worker._expand_outputs_wrapper``). A wrapper the tab stored under its
    sign-in, naming an output the owner's run kept, gets that output's kept
    session named, as an input does."""
    user, token = user_and_token
    project_id = create_project(client, token, name="A wrapper below the browser")
    _play(client, token, project_id, "a")
    kept_session = sandbox["runs"]["a"]["session_id"]
    wrapper = _wrapper(token, "art-a", "layers-the-tab-stored")

    _play_on(client, token, project_id, "c", {"path": wrapper, "dataType": "dict"})

    run = sandbox["runs"]["c"]
    assert run["session_id"] == token
    assert run.get("saved_paths") == {"art-a": {"session": kept_session}}


@pytest.mark.parametrize("declared", ["dict", "dataframe"])
def test_a_run_reading_a_wrapper_that_names_another_runs_output_is_not_kept(
    client, db, user_and_token, sandbox, declared,
):
    """A node's code can write a wrapper naming any output, and a kept
    session reads what any kept run made. A wrapper the owner's runs kept
    makes the run that reads it a kept one only if what it names is the
    dataflow's own too, whatever kind the request calls the input."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    user, token = user_and_token
    project_id = create_project(client, token, name="A crafted wrapper")
    theirs = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=new_session_id())
    wrapper = _kept_wrapper(db, project_id, theirs)

    _play_on(client, token, project_id, "c", {"path": wrapper, "dataType": declared})

    run = sandbox["runs"]["c"]
    assert run["session_id"] == token
    assert theirs not in (run.get("saved_paths") or {})


def _saved_wrapper(user, project_id, *names):
    """A wrapper naming *names*, saved as node ``n1``'s output, with no row
    left in the store, as seven days after it was made: its name. A run
    reads it from its saved file (``parsers.load_artifact``)."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    name = "1700000000000_5a7ed0ff"
    user_key = _user_dir_key(user)
    body = {"dataType": "outputs", "data": [{"path": n, "dataType": "dataframe"} for n in names]}
    install_computed_file_for_node(
        user_key, json.dumps(body).encode("utf-8"), f"{name}.json", "json", node_id="n1", dataflow_id=project_id,
    )
    storage.record_outputs(user_key, project_id, [{"node_id": "n1", "filename": name, "data_type": "dict"}])
    return name


def test_a_saved_wrapper_with_no_row_left_counts_what_its_file_names(client, user_and_token, sandbox):
    """What the run reads, read where the run will read it: a saved wrapper
    whose row is gone names, in its file, an output of another kept run."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    user, token = user_and_token
    project_id = create_project(client, token, name="A saved wrapper")
    theirs = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=new_session_id())
    wrapper = _saved_wrapper(user, project_id, theirs)

    _play_on(client, token, project_id, "c", {"path": wrapper, "dataType": "dict"})

    run = sandbox["runs"]["c"]
    assert run["session_id"] == token
    assert theirs not in (run.get("saved_paths") or {})


def test_a_saved_wrapper_with_no_row_left_gets_its_kept_outputs_named(client, user_and_token, sandbox):
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    user, token = user_and_token
    project_id = create_project(client, token, name="A saved wrapper below the browser")
    _play(client, token, project_id, "a")
    kept_session = sandbox["runs"]["a"]["session_id"]
    layers = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="layers", session_id=token)
    wrapper = _saved_wrapper(user, project_id, "art-a", layers)

    _play_on(client, token, project_id, "c", {"path": wrapper, "dataType": "dict"})

    run = sandbox["runs"]["c"]
    assert run["session_id"] == token
    assert run["saved_paths"]["art-a"] == {"session": kept_session}
    assert run["saved_paths"][wrapper]["path"]


def test_a_run_reading_a_wrapper_of_the_dataflows_own_outputs_is_kept(client, db, user_and_token, sandbox):
    user, token = user_and_token
    project_id = create_project(client, token, name="A wrapper of its own")
    _play(client, token, project_id, "a")
    wrapper = _kept_wrapper(db, project_id, "art-a")

    _play_on(client, token, project_id, "c", {"path": wrapper, "dataType": "dict"})

    assert is_kept_session(sandbox["runs"]["c"]["session_id"])


#: A layer a Data Pool of several sources hands on inline.
POOL_LAYER = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}, "layerName": "roads"}


def _pool_raster(artifact):
    """A Python node's raster as a Data Pool of several sources hands it on
    inline: its envelope, naming the file the sandbox keeps it in, and the
    output it was read from, with its part there."""
    return {"dataType": "raster", "data": "/srv/curio/.curio/data/artifacts/dem.tif", "artifact": artifact, "part": 1}


def test_a_raster_held_inline_from_an_output_the_dataflow_did_not_keep_runs_in_the_callers_session(
    client, user_and_token, sandbox,
):
    """A raster a Data Pool hands on inline is read from the output it names
    it was read from (``staging.stage_outputs_list``), which counts as one of
    the run's inputs: one the dataflow's runs did not keep, here one another
    dataflow's run kept, is granted no session of theirs (``saved_paths``),
    so it is read in the caller's session, which reads only the caller's own
    artifacts."""
    user, token = user_and_token
    other = create_project(client, token, name="Another dataflow")
    project_id = create_project(client, token, name="A pool of two sources")
    _play(client, token, other, "a")

    _play_on(client, token, project_id, "c", {"dataType": "outputs", "data": [_pool_raster("art-a"), POOL_LAYER]})

    assert sandbox["runs"]["c"]["session_id"] == token
    assert "saved_paths" not in sandbox["runs"]["c"]


def test_a_raster_held_inline_is_read_under_the_session_that_kept_its_output(client, user_and_token, sandbox):
    """A run whose input holds a value of its own is not kept
    (``kept.holds_inline``): it reads in the caller's session, and the
    output the dataflow kept that a raster held inline was read from is
    named with the session that made it, as an input's is."""
    user, token = user_and_token
    project_id = create_project(client, token, name="A pool of two sources")
    _play(client, token, project_id, "a")
    kept_session = sandbox["runs"]["a"]["session_id"]

    _play_on(client, token, project_id, "c", {"dataType": "outputs", "data": [_pool_raster("art-a"), POOL_LAYER]})

    run = sandbox["runs"]["c"]
    assert run["session_id"] == token
    assert run["saved_paths"] == {"art-a": {"session": kept_session}}
    assert KeptStepOutput.query.filter_by(project_id=project_id, node_id="c").count() == 0


def _several(*circles):
    """A node's input, each circle an output, or the list of those a Data
    Pool gathers on it."""
    return {"dataType": "outputs", "data": [
        _several(*circle) if isinstance(circle, list) else {"path": circle, "dataType": "dataframe"} for circle in circles
    ]}


def test_a_run_of_the_dataflows_own_outputs_gathered_on_one_circle_is_kept(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = create_project(client, token, name="A pool on one circle")
    for node in ("a", "b", "z"):
        _play(client, token, project_id, node)

    _play_on(client, token, project_id, "c", _several(["art-a", "art-b"], "art-z"))

    run = sandbox["runs"]["c"]
    assert is_kept_session(run["session_id"])
    assert run["file_path"] == _several(["art-a", "art-b"], "art-z")["data"]
    assert KeptStepOutput.query.filter_by(project_id=project_id, node_id="c").count() == 1


@pytest.mark.parametrize("b_is", ["another-dataflows", "made-with-the-owners-key"])
def test_a_run_is_given_each_input_gathered_on_one_circle_as_an_input_on_a_circle_of_its_own(
    client, db, user_and_token, sandbox, monkeypatch, b_is,
):
    """a and z are outputs the dataflow kept for whoever opens it. The run
    reads all three in the caller's session, with the sessions that kept a
    and z named, whether a and b come gathered or each on its own circle."""
    from utk_curio.backend.app.execution import node_exec

    user, token = user_and_token
    project_id = create_project(client, token, name="A pool on one circle")
    b_in, caller = project_id, token
    if b_is == "another-dataflows":
        b_in = create_project(client, token, name="Another dataflow")
    else:
        monkeypatch.setattr(node_exec, "resolve_secrets",
                            lambda code, user, **_: {"k": "v"} if "# node b" in code else {})
        _other, caller = _other_account(db)
    for node, dataflow in (("a", project_id), ("b", b_in), ("z", project_id)):
        _play(client, token, dataflow, node)

    _play_on(client, caller, project_id, "gathered", _several(["art-a", "art-b"], "art-z"))
    _play_on(client, caller, project_id, "apart", _several("art-a", "art-b", "art-z"))

    ran = sandbox["runs"]
    given = (caller, {f"art-{node}": {"session": ran[node]["session_id"]} for node in ("a", "z")})
    assert {node: (ran[node]["session_id"], ran[node].get("saved_paths")) for node in ("gathered", "apart")} == {
        "gathered": given, "apart": given,
    }


@pytest.mark.parametrize("route", ["/get", "/get-preview", "/raster"])
def test_the_owners_sign_in_reads_a_kept_output_on_the_routes_that_name_no_dataflow(
    client, db, user_and_token, sandbox, route,
):
    """A package's node reads its input on ``/get``, as a node made with
    ``scripts/new_package.py --with-ui`` does on a host without
    ``window.curio.fetchData``: the owner's sign-in, a later one too, reads
    what their runs kept under the session that made it."""
    user, token = user_and_token
    project_id = create_project(client, token, name="Package reads")
    _play(client, token, project_id, "a")
    later = _sign_in(db, user, "alice-token-later")

    response = client.get(route, query_string={"fileName": "art-a"}, headers=auth_headers(later))

    assert response.status_code == 200, response.get_data(as_text=True)
    assert sandbox["reads"][-1]["sessionId"] == sandbox["runs"]["a"]["session_id"]


@pytest.mark.parametrize("route", ["/get", "/get-preview", "/raster"])
def test_a_read_whose_kept_lookup_fails_reads_under_the_sign_in(client, user_and_token, sandbox, monkeypatch, route):
    user, token = user_and_token

    def broken(_user_id, _name):
        raise RuntimeError("the kept outputs cannot be read")

    monkeypatch.setattr(kept, "account_session", broken)

    response = client.get(route, query_string={"fileName": "art-a"}, headers=auth_headers(token))

    assert response.status_code == 200, response.get_data(as_text=True)
    assert sandbox["reads"][-1]["sessionId"] == token


@pytest.mark.parametrize("route", ["/get", "/get-preview", "/raster"])
def test_another_account_reads_under_its_own_session_on_those_routes(client, db, user_and_token, sandbox, route):
    user, token = user_and_token
    project_id = create_project(client, token, name="Package reads")
    _play(client, token, project_id, "a")
    _other, other_token = _other_account(db)

    response = client.get(route, query_string={"fileName": "art-a"}, headers=auth_headers(other_token))

    assert response.status_code == 200, response.get_data(as_text=True)
    assert sandbox["reads"][-1]["sessionId"] == other_token


def test_what_the_owners_keys_made_and_what_was_made_from_it_are_the_owners_alone(
    client, user_and_token, sandbox, monkeypatch,
):
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs.service import RunError

    user, token = user_and_token
    project_id = create_project(client, token, name="Keys")
    monkeypatch.setattr(node_exec, "resolve_secrets",
                        lambda code, user: {"k": "v"} if "# node a" in code else {})
    _play(client, token, project_id, "a")
    _play(client, token, project_id, "b", input_path="art-a")

    entries = {e.node_id: e for e in KeptStepOutput.query.filter_by(project_id=project_id)}
    assert entries["a"].private_to == entries["b"].private_to == kept.OWNER_ONLY
    for entry in entries.values():
        assert kept.kept_output(project_id, entry.step_key) is None
        assert kept.kept_output(project_id, entry.step_key, private_to=kept.digest("a-viewers-token")) is None
        with pytest.raises(RunError):
            kept.readable_output(project_id, entry.output_path, "a-viewers-token")
        assert kept.dataflow_entry(project_id, entry.output_path) is None
        assert kept.dataflow_entry(project_id, entry.output_path, kept.OWNER_ONLY) == entry


def test_the_owners_own_output_lives_its_days_and_a_tabs_its_hour(app, user_and_token, client):
    from utk_curio.backend.extensions import db

    user, token = user_and_token
    project_id = create_project(client, token, name="Lifetimes")
    two_hours_ago = naive_utc_now() - timedelta(hours=2)
    for node, private_to, made_by in (("owners", kept.OWNER_ONLY, kept.MADE_BY_OWNER),
                                      ("tabs", kept.digest("tab-token"), kept.MADE_BY_VIEWER)):
        db.session.add(KeptStepOutput(
            project_id=project_id, node_id=node, step_key=f"key-{node}", session_id=new_session_id(),
            output=json.dumps({"path": f"art-{node}"}), output_path=f"art-{node}",
            artifact_ids=json.dumps([f"art-{node}"]), private_to=private_to, made_by=made_by,
            created_at=two_hours_ago, used_at=two_hours_ago,
        ))
        db.session.commit()

    assert kept.dataflow_entry(project_id, "art-owners", kept.OWNER_ONLY) is not None
    assert kept.kept_output(project_id, "key-tabs", private_to=kept.digest("tab-token")) is None


def test_the_owners_outputs_are_bounded_by_their_days_not_the_viewers_budget(app, user_and_token, client, monkeypatch):
    """The owner's open canvas shows them, so no budget evicts them; the
    viewers' outputs past theirs still go, least recently used first."""
    from utk_curio.backend.extensions import db

    user, token = user_and_token
    project_id = create_project(client, token, name="Budgets")
    monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 100)
    monkeypatch.setattr(kept, "forget_sessions", lambda sessions: None)
    now = naive_utc_now()
    for index, made_by in enumerate([kept.MADE_BY_OWNER] * 3 + [kept.MADE_BY_VIEWER] * 3):
        made = now - timedelta(minutes=10 - index)
        db.session.add(KeptStepOutput(
            project_id=project_id, node_id=f"n{index}", step_key=f"key-{index}", session_id=new_session_id(),
            output=json.dumps({"path": f"art-{index}"}), output_path=f"art-{index}",
            artifact_ids="[]", size_bytes=60, made_by=made_by, created_at=made, used_at=made,
        ))
    db.session.commit()

    kept.prune(now)

    left = {e.node_id for e in KeptStepOutput.query.filter_by(project_id=project_id)}
    assert left == {"n0", "n1", "n2", "n5"}
