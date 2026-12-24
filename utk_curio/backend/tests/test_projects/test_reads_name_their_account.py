"""A read the backend asks the sandbox for names the account it is made
for, as a node run of the same request names it: the account signed in, an
editor the dataflow's owner invited with the owner after her, and, on a
dashboard, whose runs run as the dataflow's own, its owner. A read of a
result of the dataflow names the account whose run made it, whoever reads it.
The sandbox makes the read as that account's system account
(``sandbox/isolation/accounts.py``)."""
import json
import types

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


class _Answer:
    """The streamed reply of the sandbox a route passes on."""

    status_code = 200
    ok = True
    headers = {"Content-Type": "image/tiff"}

    def iter_content(self, chunk_size=1):
        yield b"cells"

    def close(self):
        pass


def _sent(monkeypatch) -> list:
    """The headers of each read the backend asks the sandbox for, in order."""
    from utk_curio.backend.app.execution import sandbox_client

    sent = []

    def ask(url, timeout=None, **kwargs):
        sent.append(dict(kwargs.get("headers") or {}))
        return _Answer()

    monkeypatch.setattr(sandbox_client._sandbox_session, "get", ask)
    return sent


def _dataflow(client, token) -> str:
    spec = {"dataflow": {
        "name": "reads", "task": "", "timestamp": 1748990000000, "provenance_id": "reads",
        "nodes": [{"id": "py", "type": "curio.builtin/python-computation", "x": 0, "y": 0}], "edges": [],
    }}
    resp = client.post(
        "/api/projects", data=json.dumps({"name": "Reads", "spec": spec, "outputs": []}), headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _another_account(db, name):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=name, name=name.title(), email=f"{name}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=f"{name}-token"))
    db.session.commit()
    return user, f"{name}-token"


def test_a_read_names_the_account_signed_in(client, user_and_token, monkeypatch):
    user, token = user_and_token
    sent = _sent(monkeypatch)

    for route in ("/get", "/get-preview", "/raster"):
        resp = client.get(route, query_string={"fileName": "a1"}, headers=_auth(token))
        resp.get_data()
        resp.close()

    assert [headers.get(ACCOUNT_HEADER) for headers in sent] == [str(user.id)] * 3


def test_a_read_on_a_dataflow_names_an_invited_editor_then_its_owner(client, db, user_and_token, monkeypatch):
    owner, owner_token = user_and_token
    dataflow = _dataflow(client, owner_token)
    editor, editor_token = _another_account(db, "bob")
    stranger, stranger_token = _another_account(db, "carol")
    invited = client.post(
        f"/api/projects/{dataflow}/editors", data=json.dumps({"username": "bob"}), headers=_auth(owner_token),
    )
    assert invited.status_code == 201, invited.get_data(as_text=True)
    sent = _sent(monkeypatch)

    for token in (owner_token, editor_token, stranger_token):
        resp = client.get(
            f"/api/projects/{dataflow}/outputs/raster", query_string={"fileName": "a1"}, headers=_auth(token),
        )
        resp.get_data()
        resp.close()

    assert [headers.get(ACCOUNT_HEADER) for headers in sent] == [
        str(owner.id), f"{editor.id},{owner.id}", str(stranger.id),
    ]


def _kept(dataflow, name, made_by) -> None:
    """The raster *name* as a run of *made_by* kept it for the node ``py``."""
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
    from utk_curio.backend.extensions import db
    from utk_curio.common.kept_sessions import new_session_id

    now = naive_utc_now()
    db.session.add(KeptStepOutput(
        project_id=dataflow, node_id="py", step_key=name.rjust(64, "0"), session_id=new_session_id(),
        output=json.dumps({"path": name, "dataType": "raster"}), output_path=name, artifact_ids=json.dumps([name]),
        size_bytes=1, private_to=None, made_by=made_by, created_at=now, used_at=now,
    ))
    db.session.commit()


def test_a_read_of_a_dataflows_result_names_the_account_whose_run_made_it(client, db, user_and_token, monkeypatch):
    """Whoever opens the dataflow reads what a run of it made as that run
    read: the owner's for her account, an editor's for his, with her files
    too. What their own run left on their canvas alone is read for them, a
    hosted guest's for the hosted guests' own account."""
    from utk_curio.backend import config
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.sandbox.isolation.accounts import VISITORS_KEY

    owner, owner_token = user_and_token
    dataflow = _dataflow(client, owner_token)
    editor, editor_token = _another_account(db, "bob")
    access.add_editor(owner, dataflow, "bob")
    stranger, stranger_token = _another_account(db, "carol")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    db.session.add(UserSession(user_id=guest.id, token="guest-token"))
    db.session.commit()
    _kept(dataflow, "hers", kept.MADE_BY_OWNER)
    _kept(dataflow, "his", kept.account_private(editor.id))
    sent = _sent(monkeypatch)

    for token in (owner_token, editor_token, stranger_token, "guest-token"):
        for name in ("hers", "his", "their-own"):
            resp = client.get(
                f"/api/projects/{dataflow}/outputs/raster", query_string={"fileName": name}, headers=_auth(token),
            )
            assert resp.status_code == 200, resp.get_data(as_text=True)
            resp.get_data()
            resp.close()

    hers, his = str(owner.id), f"{editor.id},{owner.id}"
    assert [headers[ACCOUNT_HEADER] for headers in sent] == [
        hers, his, hers,
        hers, his, his,
        hers, his, str(stranger.id),
        hers, his, VISITORS_KEY,
    ]


def test_a_dashboards_read_names_the_dataflows_owner(client, db, user_and_token, monkeypatch):
    """Or the editor whose run made what the dashboard shows, then her."""
    from utk_curio.backend.app.runs import kept, viewer

    owner, owner_token = user_and_token
    editor, _editor_token = _another_account(db, "bob")
    dataflow = _dataflow(client, owner_token)
    sent = _sent(monkeypatch)

    for made_by in (kept.MADE_BY_VIEWER, kept.MADE_BY_OWNER, kept.account_private(editor.id)):
        shown = types.SimpleNamespace(session_id="kept-1", project_id=dataflow, made_by=made_by, private_to=None)
        monkeypatch.setattr(viewer, "dashboard_output", lambda *args, shown=shown: shown)
        resp = client.get(f"/api/projects/{dataflow}/dashboard/outputs/raster", query_string={"fileName": "a1"})
        resp.get_data()
        resp.close()

    assert [headers.get(ACCOUNT_HEADER) for headers in sent] == [
        str(owner.id), str(owner.id), f"{editor.id},{owner.id}",
    ]
