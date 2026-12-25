"""A hosted guest who makes an account takes their work along
(``POST /api/projects/<id>/keep-guest-copy``, ``services.keep_guest_copy``).

What a guest changed of one of Curio's dataflows is in a copy of their own,
which their guest sign-in names. The page they make an account on sends that
sign-in with the account's, and the account gets a dataflow of its own.

- It opens with the guest's changes, what the guest computed and Curio's
  results for the rest, and its Run All computes nothing, also once every
  folder of the guests', of Curio's and of the common store is gone. The
  picture a guest's node drew comes too, and a node of the account opens it.
- It has the name the guest gave it and the guest's history, and none of the
  guest's agents.
- The datasets the guest added come, and none of another guest's, though the
  guest's page, and the rows of what they imported, may name any.
- A guest who changed nothing takes Curio's dataflow, with its results.
- Only a live sign-in of a hosted guest's hands their copy over. Whatever else
  is sent is refused in the same words, and no sign-in is logged.

The dataflow of every kind of result, the guests and their page are
``test_guests_copy_shows_curios_results.py``'s."""

from __future__ import annotations

import io
import json
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.tests._support.curio_account import curios_key, guest_writes
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_derived_files_per_run import COLOURS, _png
from utk_curio.backend.tests.test_runs.test_guests_copy_shows_curios_results import (  # noqa: F401 - fixtures
    VISITOR_A,
    VISITOR_B,
    _curio_ran,
    _page_runs_every_node,
    chain,
    computed,
    curios,
    every_kind,
    hosted,
    in_process_sandbox,
    sandbox,
    survey,
)
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _opens, _play
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import (
    LOOKS_AGAIN,
    PICTURE,
    SEEN,
    _lose_the_account,
    _lose_the_common_store,
    _value,
)
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people is a fixture
    CHAIN,
    _chain,
    _create,
    _node,
    _outputs,
    _resave,
    _run,
    people,
)

CHANGED = "# node read\nreturn input_0 * 2"


def _asked(client, token: str, project_id: str, body):
    path = f"/api/projects/{project_id}/keep-guest-copy"
    return client.post(path, data=json.dumps(body), headers=auth_headers(token))


def _keeps(client, token: str, project_id: str, guest: str = VISITOR_A) -> dict:
    """The dataflow the account of *token* gets of what the guest signed in as
    *guest* made of *project_id*, as the request answers it."""
    answer = _asked(client, token, project_id, {"guest_token": guest})
    assert answer.status_code == 201, answer.get_data(as_text=True)
    assert answer.get_json().get("files_not_copied") is None, answer.get_json()
    return answer.get_json()


def test_a_guests_changes_and_their_results_are_in_the_account_they_make(
    client, people, curios, computed, every_kind,  # noqa: F811
):
    project_id, made = curios
    blue, bob = _png(COLOURS["blue"]), people.tokens["bob"]
    seen = [blue.decode("latin-1") if each == PICTURE.decode("latin-1") else each for each in SEEN]

    def in_blue(spec) -> tuple:
        nodes, edges = spec
        for node in nodes:
            node["content"] = node["content"].replace(repr(PICTURE), repr(blue))
        return nodes, edges

    nodes, _edges = in_blue(every_kind())
    guest_writes(VISITOR_A, project_id, picture=next(node["content"] for node in nodes if node["id"] == "picture"))
    theirs = _page_runs_every_node(client, VISITOR_A, project_id, nodes)
    assert {node for node in made if theirs[node] != made[node]} == {"picture", "looks"}
    ran = computed()

    kept = _keeps(client, bob, project_id)

    assert _opens(client, bob, kept["id"]) == (theirs, [])
    assert _outputs(_run(client, bob, kept["id"])) == theirs
    assert computed() == ran, "the account's Run All computed a node"
    assert _opens(client, VISITOR_A, project_id) == (theirs, []), "the guest lost their copy"

    _lose_the_common_store()
    for key in (GUEST_KEY, curios_key()):
        _lose_the_account(SimpleNamespace(id=key))

    assert _value(client, bob, kept["id"], theirs["looks"]) == seen
    drawn = client.get(_value(client, bob, kept["id"], theirs["picture"])["image_url"][0], headers=auth_headers(bob))
    assert (drawn.status_code, drawn.data == blue) == (200, True)
    _resave(client, bob, kept["id"], *in_blue(every_kind(LOOKS_AGAIN)), name=kept["name"])
    again = _outputs(_run(client, bob, kept["id"]))["looks"]
    assert computed()[len(ran):] == ["looks"]
    assert _value(client, bob, kept["id"], again) == ["again", *seen]


def test_a_guest_who_changed_nothing_takes_curios_dataflow_with_its_results(
    client, people, chain, sandbox,  # noqa: F811
):
    project_id, made = chain
    bob = people.tokens["bob"]

    kept = _keeps(client, bob, project_id)

    assert kept["name"] == "Reuse (copy)" and kept["id"] != project_id
    assert _opens(client, bob, kept["id"]) == (made, [])
    assert _outputs(_run(client, bob, kept["id"])) == made and sandbox.sent() == list(CHAIN)


def test_it_keeps_the_name_the_guest_gave_and_their_history_and_none_of_their_agents(
    client, people, chain,  # noqa: F811
):
    from utk_curio.backend.app.collaboration import dataflow_docs, history
    from utk_curio.backend.app.projects import storage

    project_id, _made = chain
    own, bob = guest_writes(VISITOR_A, project_id, read=CHANGED), str(people.bob.id)
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.by_curio(GUEST_KEY, "agent")) as spec:
        spec["dataflow"]["agentAttachments"] = [{
            "attachmentId": "a-guests-chat", "coord": "agent.curio.node-builder@1",
            "target": {"kind": "node", "targetId": "read"},
        }]
    renamed = client.put(f"/api/projects/{project_id}", data=json.dumps({"name": "My trees"}),
                         headers=auth_headers(VISITOR_A))
    assert renamed.status_code == 200, renamed.get_data(as_text=True)

    kept = _keeps(client, people.tokens["bob"], project_id)

    assert kept["name"] == "My trees"
    dataflow = storage.read_spec(bob, kept["id"])["dataflow"]
    assert next(node["content"] for node in dataflow["nodes"] if node["id"] == "read") == CHANGED
    assert not dataflow.get("agentAttachments")
    versions = [each["id"] for each in history.versions(GUEST_KEY, own)["versions"]]
    assert versions and [each["id"] for each in history.versions(bob, kept["id"])["versions"]] == versions


def _photos_of(guest: str) -> str:
    """The id of a collection of one photo that the guest signed in as *guest*
    added from the Discovery Catalog."""
    from utk_curio.backend.app.datasets.repositories import index
    from utk_curio.backend.app.projects.visitor_copies import visitor_of
    from utk_curio.backend.tests.test_datasets.test_carry_published_copy import _collection

    photos = f"imported.{visitor_of(guest)}.x0123456789ab"
    assert index.upsert_from_dir(GUEST_KEY, _collection(GUEST_KEY, photos)) is not None
    return photos


def _imports_rows_of(client, guest: str, *collections: str) -> str:
    """The id of a file the guest signed in as *guest* imports, whose rows
    name the photo of each of *collections*."""
    from utk_curio.backend.tests.test_datasets.test_carry_published_copy import FILE_ID

    rows = [{"image_url": f"/api/datasets/{each}/media/{FILE_ID}?variant=original"} for each in collections]
    answer = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {guest}"},
        data={"file": (io.BytesIO(json.dumps(rows).encode()), "photos.json")}, content_type="multipart/form-data",
    )
    assert answer.status_code == 201, answer.get_data(as_text=True)
    return answer.get_json()["id"]


def test_the_datasets_a_guest_added_come_and_none_of_another_guests(client, people, hosted, computed):  # noqa: F811
    """A's copy names one of B's too, as a guest's page may write any, and the
    rows of A's own name a photo of B's collection beside one of A's."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.datasets.install.carry import held
    from utk_curio.backend.tests.test_projects.test_guest_own_imports import _import

    project_id, _made = _curio_ran(client, hosted, ([_node("trees", "return 1")], []))
    photos, anothers_photos = _photos_of(VISITOR_A), _photos_of(VISITOR_B)
    mine, anothers = _imports_rows_of(client, VISITOR_A, photos, anothers_photos), _import(client, VISITOR_B)
    code = f'# node trees\nreturn curio_load_data("{mine}")'
    own = guest_writes(VISITOR_A, project_id, trees=code)
    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({"datasetId": mine}),
                        headers=auth_headers(VISITOR_A))
    assert added.status_code == 200, added.get_data(as_text=True)
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.person(GUEST_KEY, "save")) as spec:
        listed = spec["dataflow"]["datasets"]
        ref = next(each for each in listed if each["datasetId"] == mine)
        spec["dataflow"]["datasets"] = [
            *listed, {**ref, **{name: anothers for name in ("id", "datasetId") if name in ref},
                      "dirName": held(GUEST_KEY, anothers).name},
        ]
    loaded = _play(client, VISITOR_A, project_id, "trees", content=code)
    bob = str(people.bob.id)

    kept = _keeps(client, people.tokens["bob"], project_id)

    assert [held(bob, each) is not None for each in (mine, photos)] == [True, True]
    assert [held(bob, each) for each in (anothers, anothers_photos)] == [None, None]
    assert _opens(client, people.tokens["bob"], kept["id"]) == ({"trees": loaded}, [])
    ran = computed()
    assert _outputs(_run(client, people.tokens["bob"], kept["id"])) == {"trees": loaded} and computed() == ran


@pytest.mark.parametrize("sent", [
    "an-accounts", "expired", "signed-out", "unknown", "empty", "a-number", "none-named", "of-a-local-curio",
])
def test_only_a_live_sign_in_of_a_hosted_guest_hands_their_copy_over(
    client, db, people, chain, monkeypatch, caplog, capsys, sent,  # noqa: F811
):
    from utk_curio.backend import config
    from utk_curio.backend.app.projects.services import GUEST_COPY_REFUSAL
    from utk_curio.backend.app.users.models import UserSession

    project_id, _made = chain
    guest_writes(VISITOR_A, project_id, read=CHANGED)
    session = UserSession.query.filter_by(token=VISITOR_A).one()
    if sent == "expired":
        session.expires_at = datetime(2020, 1, 1)
    elif sent == "signed-out":
        session.active = False
    db.session.commit()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", sent == "of-a-local-curio")
    token = {"an-accounts": people.tokens["alice"], "unknown": "no-such-sign-in", "empty": "", "a-number": 7}.get(
        sent, VISITOR_A)
    capsys.readouterr()

    body = {} if sent == "none-named" else {"guest_token": token}
    with caplog.at_level(logging.DEBUG, logger="utk_curio"):
        refused = _asked(client, people.tokens["bob"], project_id, body)

    assert (refused.status_code, refused.get_json()) == (403, {"error": GUEST_COPY_REFUSAL})
    listed = client.get("/api/projects", headers=auth_headers(people.tokens["bob"])).get_json()
    assert [(row["id"], row["owner"]) for row in listed] == [(project_id, "curio")]
    said = caplog.text + "".join(capsys.readouterr())
    assert not token or str(token) not in said, "a refused sign-in was logged"


def test_the_sign_in_that_hands_a_copy_over_is_logged_nowhere(client, people, chain, caplog, capsys):  # noqa: F811
    project_id, _made = chain
    guest_writes(VISITOR_A, project_id, read=CHANGED)
    capsys.readouterr()

    with caplog.at_level(logging.DEBUG, logger="utk_curio"):
        kept = _keeps(client, people.tokens["bob"], project_id)

    assert VISITOR_A not in caplog.text + "".join(capsys.readouterr()) + json.dumps(kept)


def test_a_hosted_guest_takes_no_copy_and_no_other_dataflow_is_taken_so(client, people, chain):  # noqa: F811
    """A guest saves nothing, another guest's sign-in in hand or not. And the
    guest's sign-in hands over what they made of Curio's alone: another
    account's dataflow, which they open by its link, is not found, nor is the
    copy by its own id."""
    from utk_curio.backend.app.projects.services import GUEST_SAVE_REFUSAL

    project_id, _made = chain
    own = guest_writes(VISITOR_A, project_id, read=CHANGED)
    alices = _create(client, people.tokens["alice"], *_chain())

    refused = _asked(client, VISITOR_B, project_id, {"guest_token": VISITOR_A})
    assert (refused.status_code, refused.get_json()) == (403, {"error": GUEST_SAVE_REFUSAL})
    for dataflow in (alices, own, "no-such-dataflow"):
        answer = _asked(client, people.tokens["bob"], dataflow, {"guest_token": VISITOR_A})
        assert answer.status_code == 404, (dataflow, answer.get_data(as_text=True))
