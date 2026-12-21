"""A picture of a chart or a map, asked of the asker's tab in a turn (``view.picture``).

A turn's call of the tool asks a tab of the asker's for the picture through
the turn's own events (``picture_asked``), which every tab of the owner and
the editors hears, and waits for its first answer: only whoever asked
answers, once, while the call waits, through the route beside the turn's
follow, and only in the process that owns the dataflow. The picture is kept
for the asker, who alone reads it, and the model gets it with the call's
result; the turn's events, its ask and its chat carry the picture's id,
never its bytes. With no tab of the asker's open the call says so at once, a
tab that never answers ends the wait at its time, and so does Stop. A turn
sees at most six pictures and keeps only the latest of each view in its
request; a later turn's request holds a line for each. A model that takes no
pictures gets the chart's node instead, and no tab is asked. A model's
server that refuses a request with a picture, with a 400, a 413 or a 422, is
asked again once without it, on the same protocol, and nothing is recorded
of the endpoint; a look later in that turn answers at once that no picture
can be sent, and asks no tab. A refusal of a request with no picture still
moves the turn to the fenced protocol and is recorded. Clearing the chat,
detaching the agent or deleting the dataflow takes its pictures away. A node
draws a view when its template declares one, a package's template of another
grammar too, and the tab is asked to draw it by the template's behavior. A
chat on the canvas gets the skills of a node's view it does not hold with
its first picture of the node, as skill.read loads them.

alice owns the dataflow, a chart, and attached to it an agent she imported
that asks for pictures, as the View Analyst does; bob is an editor she
invited, and carol is signed in and invited to nothing, so she watches. The model is Curio's scripted one, on alice's settings, which calls
tools natively and takes pictures; for a server's refusals, alice's turns
run on Curio's own endpoint instead, through each provider's request
builder, the model's server answering in place of each provider's request.
The app runs on a SQLite file, as ``test_turn_jobs.py``'s does: a turn's
thread and the test's requests use the database at once.
"""

from __future__ import annotations

import base64
import json
import struct
import uuid
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.agents.application import view_pictures
from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.domain import agent_text, pictures, tool_names
from utk_curio.backend.app.agents.infrastructure import providers, testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn, Picture, ToolCall
from utk_curio.backend.app.agents.repositories import model_catalog
from utk_curio.backend.app.agents.repositories import view_pictures as picture_store
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import _project
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _person
from utk_curio.backend.tests.test_agents.test_turn_jobs import (
    NAMESPACE,
    _ask,
    _end,
    _end_turns,
    _eventually,
    _session,
    _tab,
    _told,
)

ALICE = "alice-token-pictures"
BOB = "bob-token-pictures"
CAROL = "carol-token-pictures"
#: The agent alice imports: it reads the dataflow and its nodes, and sees
#: pictures of its charts and maps.
AGENT = "agent.test.chart-looker"
COORD = f"{AGENT}@1"
CHART = "chart"
TITLE = "Rides by hour"
#: The chart's Vega-Lite document.
SPEC = {
    "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
    "mark": "bar",
    "encoding": {"x": {"field": "hour", "type": "ordinal"}, "y": {"field": "rides", "type": "quantitative"}},
}
#: What bob's tab draws of the chart, and what it draws of it later: real
#: PNGs, 150 by 110 pixels each.
PNG = pictures.drawn_number("12")
LATER_PNG = pictures.drawn_number("34")
#: How every PNG starts in base64, as a data URL or a JSON field would hold
#: it: no event, ask or chat may hold it.
PNG_IN_BASE64 = base64.b64encode(pictures.PNG_SIGNATURE + b"\x00").decode("ascii")[:11]


def _chart() -> dict:
    return {"id": CHART, "type": "curio.builtin/vis-vega", "title": TITLE, "goal": "Show the rides by hour",
            "content": json.dumps(SPEC), "x": 0, "y": 0}


def _code() -> dict:
    """A node of the dataflow that is no chart or map: Python code."""
    return {"id": "rides", "type": "curio.builtin/python-computation", "title": "Rides", "goal": "Count the rides",
            "content": "return 1", "x": -400, "y": 0}


def _import_the_agent(client, token) -> None:
    """The account of *token* imports the agent that asks for pictures, as
    the Agent Catalog's import does (``POST /api/agents/imports/upload``)."""
    manifest = {
        "id": AGENT,
        "name": "Chart Looker",
        "category": "node",
        "version": "1.0.0",
        "capabilities": [{"id": "conversation.respond", "contractVersion": "1"}],
        "compatibleTargets": [{"kind": "node", "requires": []}],
        "prompts": {
            "system": {"path": "prompts/system.md", "variables": []},
            "instruction": {"path": "prompts/chat.md", "variables": []},
        },
        "inputs": {"reads": ["userMessage", "nodeContext", "dataflowContext"], "requiredConfig": []},
        "tools": [{"id": "dataflow.read"}, {"id": "node.read"}, {"id": pictures.TOOL}],
        "provenance": {"publisher": "alice", "trust": "imported"},
    }
    prompts = {
        "prompts/system.md": "You are part of a visual analytics dataflow editor.",
        "prompts/chat.md": "You are Chart Looker. Look at a chart before you say what it shows.",
    }
    uploaded = client.post("/api/agents/imports/upload", json={"manifest": manifest, "prompts": prompts},
                           headers=_auth(token))
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)


def _scripted_model(client, token) -> None:
    """The account of *token* runs its agents on Curio's scripted model."""
    created = client.post("/api/agents/llm/configs", headers=_auth(token),
                          json={"label": "Scripted", "apiType": "testing", "model": "scripted"})
    assert created.status_code == 201, created.get_data(as_text=True)
    chosen = client.put("/api/agents/llm/default", headers=_auth(token),
                        json={"configId": created.get_json()["config"]["id"]})
    assert chosen.status_code == 200, chosen.get_data(as_text=True)


@pytest.fixture()
def flow(tmp_curio, tmp_path):
    """alice's dataflow, Python code and a chart, with the agent she imported
    attached to the chart; bob invited to edit it, carol signed in and
    invited to nothing. On a
    SQLite file, as on a server, and on alice's scripted model, which calls
    tools natively and takes pictures."""
    from utk_curio.backend.app import create_app
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.extensions import db
    from utk_curio.backend.tests._unit_fixtures import TestConfig

    class FileTestConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'pictures.db'}"

    application = create_app(FileTestConfig)
    with application.app_context():
        db.create_all()
        people = {}
        for username, name, token in (("alice", "Alice", ALICE), ("bob", "Bob", BOB), ("carol", "Carol", CAROL)):
            person = User(username=username, name=name, email=f"{username}@test.com")
            db.session.add(person)
            db.session.flush()
            db.session.add(UserSession(user_id=person.id, token=token))
            people[username] = person
        db.session.commit()
        client = application.test_client()
        _import_the_agent(client, ALICE)
        project = _project(client, people["alice"], ALICE, [_code(), _chart()], [])
        installed = client.post(f"/api/agents/projects/{project}/install", json={"coord": COORD},
                                headers=_auth(ALICE))
        assert installed.status_code == 201, installed.get_data(as_text=True)
        attached = client.post(f"/api/agents/projects/{project}/attachments",
                               json={"coord": COORD, "target": {"kind": "node", "targetId": CHART}},
                               headers=_auth(ALICE))
        assert attached.status_code in (200, 201), attached.get_data(as_text=True)
        access.add_editor(people["alice"], project, "bob")
        _scripted_model(client, ALICE)
        testing_provider.reset()
        testing_provider.script_chat_capabilities(tools=True, pictures=True)
        yield SimpleNamespace(app=application, client=client, project=project,
                              att=attached.get_json()["attachmentId"], **people)
        _end_turns()
        testing_provider.reset()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


class _Tab:
    """A tab of the dataflow's room, and every turn event it was told."""

    def __init__(self, flow, token):
        self.socket = _tab(flow, token)
        self.told: list[dict] = []

    def heard(self) -> list[dict]:
        self.told.extend(_told(self.socket))
        return self.told

    def asked_for_pictures(self) -> list[dict]:
        """The pictures the turns asked of the asker's tabs, as this tab heard them."""
        return [envelope for envelope in self.heard() if envelope["event"] == view_pictures.EVENT]

    def asked(self, count: int = 1) -> list[dict]:
        """The first *count* pictures asked, once this tab heard them."""
        found = _eventually(self.asked_for_pictures, lambda asked: len(asked) >= count)
        assert len(found) >= count, f"the tab heard {len(found)} pictures asked, not {count}"
        return found[:count]

    def close(self) -> None:
        self.socket.disconnect(namespace=NAMESPACE)


@pytest.fixture()
def tabs(flow):
    """The tabs a test opens, closed at its end: of the dataflow of
    :func:`flow`, or of *dataflow* when given."""
    opened: list[_Tab] = []

    def _open(token, dataflow=None) -> _Tab:
        tab = _Tab(dataflow or flow, token)
        opened.append(tab)
        return tab

    yield _open
    for tab in opened:
        tab.close()


def _look(view=None) -> dict:
    """The model's native call of the tool on the chart, of one *view* of it
    when given."""
    return {"text": "", "toolCalls": [
        {"name": pictures.TOOL, "arguments": {"nodeId": CHART, **({"view": view} if view else {})}},
    ]}


def _answer(flow, token, ask_id, request_id, data=PNG, content_type=pictures.MEDIA_TYPE, att=None):
    """A tab of *token*'s account answers the picture *request_id* of the ask *ask_id*."""
    return flow.client.post(
        f"/api/agents/projects/{flow.project}/attachments/{att or flow.att}/turns/{ask_id}/pictures/{request_id}",
        data=data, headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
    )


def _declined(flow, token, ask_id, request_id, why):
    return _answer(flow, token, ask_id, request_id, data=json.dumps({"declined": why}).encode("utf-8"),
                   content_type="application/json")


def _picture(flow, token, picture_id, att=None):
    return flow.client.get(f"/api/agents/projects/{flow.project}/attachments/{att or flow.att}/pictures/{picture_id}",
                           headers=_auth(token))


def _png_head(width: int, height: int) -> bytes:
    """A PNG's signature and header giving *width* by *height* pixels, and nothing after."""
    return pictures.PNG_SIGNATURE + struct.pack(">I4sII", 13, b"IHDR", width, height) + bytes(9)


def _run_calls() -> list[list]:
    """The scripted model's requests, each its messages, the title's left out."""
    return [messages for messages in testing_provider.captured()
            if not (messages and messages[0].get("content") == titles.title_prompt())]


def _results(messages: list) -> list[dict]:
    """The results of the calls a request holds: its tool messages."""
    return [message for message in messages if message.get("role") == "tool"]


def _pictures_in(messages: list) -> list:
    return [picture for message in messages for picture in message.get("pictures") or ()]


def _turns_once(flow, count: int) -> list[dict]:
    """The chat once it holds *count* turns, read without following the ask,
    which would make the reader a tab that follows it."""
    turns = _eventually(lambda: _session(flow, ALICE)["turns"], lambda found: len(found) >= count)
    assert len(turns) >= count, turns
    return turns


def _picture_parts(turn: dict) -> list[dict]:
    return [part for part in turn.get("content") or [] if part.get("type") == "picture"]


def _owner_key(flow) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(flow.alice)


def _kept_files(flow) -> list:
    folder = picture_store.pictures_dir(_owner_key(flow), flow.project)
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


def _a_picture(flow, tabs) -> str:
    """bob's turn sees the chart, his tab answering with :data:`PNG`: the id
    of the picture kept."""
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), "Rides peak at eight.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    taken = _answer(flow, BOB, ask_id, asked["data"]["requestId"])
    assert taken.status_code == 200, taken.get_data(as_text=True)
    assert _end(flow, BOB, ask_id)["event"] == "done"
    (part,) = _picture_parts(_session(flow, BOB)["turns"][-1])
    return part["pictureId"]


# ---------------------------------------------------------------------------
# The asker's tab draws, and the model sees the picture
# ---------------------------------------------------------------------------

def test_the_askers_tab_answers_and_the_model_sees_the_picture_with_the_calls_result(flow, tabs):
    """bob asks what the chart shows. The turn asks his tab for a picture of
    it: alice's tab and his hear the ask, which names bob, and carol's, a
    watcher's, hears nothing. His tab's picture comes with the call's result
    in the model's next request, the chat shows it on a card that names the
    chart, and only bob reads it."""
    alices, bobs, carols = tabs(ALICE), tabs(BOB), tabs(CAROL)
    testing_provider.push_replies(_look(), "Rides peak at eight.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202

    (asked,) = bobs.asked()
    request_id = asked["data"]["requestId"]
    assert asked["askId"] == ask_id
    assert asked["data"] == {"requestId": request_id, "nodeId": CHART, "view": None, "behavior": "vega",
                             "askedBy": {"account": str(flow.bob.id), "name": "Bob"}}
    assert [envelope["data"] for envelope in alices.asked()] == [asked["data"]]
    # A tab that opens while the call waits finds the ask among the turn's events.
    (running,) = _session(flow, ALICE)["asks"]
    assert [event["data"] for event in running["events"] if event["event"] == view_pictures.EVENT] == [asked["data"]]

    taken = _answer(flow, BOB, ask_id, request_id)
    assert taken.status_code == 200, taken.get_data(as_text=True)
    assert taken.get_json() == {"askId": ask_id, "requestId": request_id, "answered": True}
    done = _end(flow, BOB, ask_id)
    assert done["event"] == "done", done
    assert carols.heard() == [], "a watcher's tab was told of the turn"

    first, second = _run_calls()
    (result,) = _results(second)
    assert result["pictures"] == [Picture(PNG)]
    assert agent_text.message("view-picture.taken", width=150, height=110) in result["content"]
    assert _pictures_in(first) == []
    turns = _session(flow, BOB)["turns"]
    assert [(turn["role"], turn["text"]) for turn in turns] == [
        ("user", "What does the chart show?"), ("agent", "Rides peak at eight.")]
    (part,) = _picture_parts(turns[1])
    assert part == {"type": "picture", "pictureId": part["pictureId"], "nodeId": CHART, "title": TITLE,
                    "width": 150, "height": 110, "askedBy": {"account": str(flow.bob.id), "name": "Bob"}}
    assert _picture_parts({"content": done["data"]["content"]}) == [part]

    read = _picture(flow, BOB, part["pictureId"])
    assert read.status_code == 200, read.get_data(as_text=True)
    assert read.data == PNG and read.mimetype == pictures.MEDIA_TYPE
    assert read.headers["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in read.headers["Cache-Control"]
    assert _picture(flow, ALICE, part["pictureId"]).status_code == 403
    assert _picture(flow, CAROL, part["pictureId"]).status_code == 403


def test_no_event_ask_or_chat_holds_a_pictures_bytes(flow, tabs):
    """The turn's events, as alice's tab, bob's tab and a follow heard them,
    the chat, and every file of the dataflow that is no PNG, its chats and
    the picture's record among them, hold the picture's id and never its
    bytes."""
    alices, bobs = tabs(ALICE), tabs(BOB)
    testing_provider.push_replies(_look(), "Rides peak at eight.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    assert _answer(flow, BOB, ask_id, asked["data"]["requestId"]).status_code == 200
    _end(flow, BOB, ask_id)
    picture_id = _picture_parts(_session(flow, BOB)["turns"][1])[0]["pictureId"]

    said = json.dumps({"alice": alices.heard(), "bob": bobs.heard(),
                       "follow": _end(flow, ALICE, ask_id), "session": _session(flow, BOB)})
    assert picture_id in said
    assert PNG_IN_BASE64 not in said
    from utk_curio.backend.app.projects import storage as projects_storage

    folder = projects_storage.project_dir(_owner_key(flow), flow.project)
    record = picture_store.pictures_dir(_owner_key(flow), flow.project) / f"{picture_id}.json"
    written = [path for path in folder.rglob("*") if path.is_file() and path.suffix != ".png"]
    assert record in written
    for path in written:
        data = path.read_bytes()
        assert pictures.PNG_SIGNATURE not in data and PNG_IN_BASE64.encode("ascii") not in data, path
    assert record.with_suffix(".png").read_bytes() == PNG


def test_a_fenced_run_gets_the_picture_with_its_result(flow, tabs):
    """On the fenced protocol the call's result is a user message, and the
    picture comes with it."""
    testing_provider.script_chat_capabilities(tools=False, pictures=True)
    bobs = tabs(BOB)
    look = "```curio.v1\n" + json.dumps({"toolRequest": {"tool": pictures.TOOL, "params": {"nodeId": CHART}}}) + "\n```"
    testing_provider.push_replies(look, "Rides peak at eight.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    assert _answer(flow, BOB, ask_id, asked["data"]["requestId"]).status_code == 200
    assert _end(flow, BOB, ask_id)["event"] == "done"

    _first, second = _run_calls()
    (result,) = [message for message in second if message.get("pictures")]
    assert result["role"] == "user" and result["pictures"] == [Picture(PNG)]
    assert agent_text.message("view-picture.taken", width=150, height=110) in result["content"]


def test_a_tab_that_draws_nothing_says_why_and_the_model_is_told(flow, tabs):
    """bob's tab has drawn nothing of the chart yet: it says so, and the
    call's result says why no picture came; nothing is kept."""
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), "It has not run yet.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    declined = _declined(flow, BOB, ask_id, asked["data"]["requestId"], "not-drawn")
    assert declined.status_code == 200, declined.get_data(as_text=True)
    assert _end(flow, BOB, ask_id)["event"] == "done"

    (result,) = _results(_run_calls()[1])
    assert agent_text.message("view-picture.not-drawn") in result["content"]
    assert "pictures" not in result
    assert _picture_parts(_session(flow, BOB)["turns"][1]) == []
    assert _kept_files(flow) == []


# ---------------------------------------------------------------------------
# Who answers, and when
# ---------------------------------------------------------------------------

def test_only_whoever_asked_answers_once_while_the_call_waits(flow, tabs):
    """bob's turn waits for his tab's picture. alice, who owns the dataflow,
    and carol, who watches it, are refused; so is an answer to a picture or
    an ask that does not wait. A body that is no PNG, too large, too wide or
    a reason that is none is refused, and the call goes on waiting; bob's
    picture is taken, and a second answer is refused."""
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), "Rides peak at eight.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    request_id = asked["data"]["requestId"]

    assert _answer(flow, ALICE, ask_id, request_id).status_code == 403
    assert _answer(flow, CAROL, ask_id, request_id).status_code == 403
    assert _answer(flow, BOB, ask_id, uuid.uuid4().hex).status_code == 409
    assert _answer(flow, BOB, uuid.uuid4().hex, request_id).status_code == 404
    assert _answer(flow, BOB, ask_id, request_id, data=b"GIF89a" + bytes(40)).status_code == 415
    assert _answer(flow, BOB, ask_id, request_id, data=_png_head(pictures.MAX_SIDE + 1, 100)).status_code == 422
    assert _answer(flow, BOB, ask_id, request_id, data=PNG + bytes(pictures.MAX_BYTES)).status_code == 413
    assert _declined(flow, BOB, ask_id, request_id, "tired").status_code == 400

    taken = _answer(flow, BOB, ask_id, request_id)
    assert taken.status_code == 200, taken.get_data(as_text=True)
    again = _answer(flow, BOB, ask_id, request_id, data=LATER_PNG)
    assert again.status_code == 409, again.get_data(as_text=True)
    assert _end(flow, BOB, ask_id)["event"] == "done"
    (result,) = _results(_run_calls()[1])
    assert result["pictures"] == [Picture(PNG)]
    assert len(_kept_files(flow)) == 2  # one picture: its PNG and its record


def test_with_no_tab_of_the_askers_open_the_call_says_so_at_once(flow, tabs):
    """alice's tab is open, bob's is not. bob's turn asks no tab for a
    picture and does not wait: its result says no tab of his is open, and
    names the read the agent has that tells of the chart without one."""
    alices = tabs(ALICE)
    testing_provider.push_replies(_look(), "I could not see it.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    turns = _turns_once(flow, 2)

    assert turns[1]["text"] == "I could not see it."
    assert alices.asked_for_pictures() == [], "a tab was asked for a picture with none of the asker's open"
    (result,) = _results(_run_calls()[1])
    assert agent_text.message("view-picture.no-tab-read-instead", tools="node.read") in result["content"]
    assert "pictures" not in result


def test_a_tab_that_never_answers_ends_the_wait_and_a_late_answer_is_refused(flow, tabs, monkeypatch):
    """bob's tab hears the ask and never answers: the call waits its time
    and says no tab drew the view; an answer after that is refused."""
    monkeypatch.setattr(pictures, "WAIT_S", 1.0)
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), "No picture came.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    _turns_once(flow, 2)

    late = _answer(flow, BOB, ask_id, asked["data"]["requestId"])
    assert late.status_code == 409, late.get_data(as_text=True)
    (result,) = _results(_run_calls()[1])
    assert agent_text.message("view-picture.no-answer", seconds=1) in result["content"]
    assert _kept_files(flow) == []


def test_stop_ends_the_wait(flow, tabs):
    """alice stops bob's turn while it waits for his tab: the turn ends,
    stopped by alice, without asking the model again, and bob's answer after
    that is refused."""
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), "Never said.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()

    stopping = flow.client.post(f"/api/agents/projects/{flow.project}/attachments/{flow.att}/turns/{ask_id}/stop",
                                headers=_auth(ALICE))
    assert stopping.status_code == 200, stopping.get_data(as_text=True)
    done = _end(flow, BOB, ask_id)
    assert done["event"] == "done" and done["data"]["stopped"] == {"by": _person(flow.alice)}, done
    assert len(_run_calls()) == 1, "the model was asked again after the turn was stopped"
    assert _answer(flow, BOB, ask_id, asked["data"]["requestId"]).status_code == 409


def test_a_process_that_does_not_own_the_dataflow_refuses_an_answer(flow, monkeypatch):
    """With several backend processes, only the one that owns the dataflow
    holds its turns: any other refuses an answer with a 421 that names the
    owner."""
    from utk_curio.backend.tests.test_collaboration._processes import (
        PROCESSES,
        as_process,
        assert_names_the_owner,
        owner_of,
    )

    owner = owner_of(flow.project)
    here = (owner + 1) % PROCESSES
    as_process(monkeypatch, here)
    refused = _answer(flow, BOB, uuid.uuid4().hex, uuid.uuid4().hex)
    assert refused.status_code == 421, refused.get_data(as_text=True)
    assert_names_the_owner(refused.get_json()["error"], flow.project, owner=owner, here=here)


# ---------------------------------------------------------------------------
# A turn's pictures
# ---------------------------------------------------------------------------

def test_a_turn_sees_at_most_six_pictures(flow, tabs):
    """The model asks for seven views, each of its own, so no round repeats
    another: bob's tab draws six, the seventh call is not run and asks no
    tab, and the model's last request holds the six pictures."""
    bobs = tabs(BOB)
    views = [f"view-{number}" for number in range(pictures.MAX_PER_TURN + 1)]
    testing_provider.push_replies(*[_look(view) for view in views], "Six were enough.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "Look at every view.", ask_id=ask_id).status_code == 202
    for number in range(pictures.MAX_PER_TURN):
        asked = bobs.asked(number + 1)[number]
        assert asked["data"]["view"] == views[number]
        taken = _answer(flow, BOB, ask_id, asked["data"]["requestId"])
        assert taken.status_code == 200, taken.get_data(as_text=True)
    assert _end(flow, BOB, ask_id)["event"] == "done"

    assert len(bobs.asked_for_pictures()) == pictures.MAX_PER_TURN, "the call past the turn's pictures asked a tab"
    last = _run_calls()[-1]
    results = _results(last)
    assert len(results) == pictures.MAX_PER_TURN + 1
    assert agent_text.message("view-picture.turn-cap", count=pictures.MAX_PER_TURN) in results[-1]["content"]
    assert _pictures_in(last) == [Picture(PNG)] * pictures.MAX_PER_TURN
    parts = _picture_parts(_session(flow, BOB)["turns"][1])
    assert [part["view"] for part in parts] == views[:-1]


def test_only_the_latest_picture_of_a_view_stays_in_the_turns_request(flow, tabs):
    """The model looks at the chart twice in a turn: the request after the
    second look holds the second picture alone, the first result saying a
    later one replaced its picture; the request before it went as it was."""
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), _look(), "It changed.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "Look at it, then look again.", ask_id=ask_id).status_code == 202
    first = bobs.asked(1)[0]
    assert _answer(flow, BOB, ask_id, first["data"]["requestId"]).status_code == 200
    second = bobs.asked(2)[1]
    assert _answer(flow, BOB, ask_id, second["data"]["requestId"], data=LATER_PNG).status_code == 200
    assert _end(flow, BOB, ask_id)["event"] == "done"

    _first, after_one, after_two = _run_calls()
    assert _pictures_in(after_one) == [Picture(PNG)]
    earlier, later = _results(after_two)
    assert "pictures" not in earlier
    assert earlier["content"].endswith(agent_text.message("view-picture.replaced"))
    assert later["pictures"] == [Picture(LATER_PNG)]
    assert _pictures_in(after_two) == [Picture(LATER_PNG)]
    assert len(_picture_parts(_session(flow, BOB)["turns"][1])) == 2


def test_a_later_turns_request_holds_a_line_for_each_picture_and_no_picture(flow, tabs):
    """bob asks again after a turn that saw the chart: the next turn's
    request holds the earlier turn's reply with a line saying it saw a
    picture of the chart, and no picture."""
    _a_picture(flow, tabs)
    testing_provider.push_replies("It still peaks at eight.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "And now?", ask_id=ask_id).status_code == 202
    assert _end(flow, BOB, ask_id)["event"] == "done"

    later = _run_calls()[-1]
    assert _pictures_in(later) == []
    line = agent_text.message("view-picture.seen-in-an-earlier-turn", node_id=repr(CHART))
    replies = [message["content"] for message in later if message.get("role") == "assistant"]
    assert any(reply.startswith("Rides peak at eight.") and reply.endswith(line) for reply in replies), replies


def test_a_model_that_takes_no_pictures_gets_the_charts_node_and_no_tab_is_asked(flow, tabs):
    """The model takes no pictures, as its endpoint's picture trial found: the
    call's result holds the chart's node, says no picture was sent, and bob's
    open tab is asked for none."""
    testing_provider.script_chat_capabilities(tools=True, pictures=False)
    bobs = tabs(BOB)
    testing_provider.push_replies(_look(), "From its spec, a bar chart.")
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "What does the chart show?", ask_id=ask_id).status_code == 202
    assert _end(flow, BOB, ask_id)["event"] == "done"

    assert bobs.asked_for_pictures() == []
    (result,) = _results(_run_calls()[1])
    assert "pictures" not in result
    said = agent_text.message("view-picture.text-instead", node="")
    assert said.strip() in result["content"]
    assert f'"title": "{TITLE}"' in result["content"] and '\\"mark\\": \\"bar\\"' in result["content"]
    assert _picture_parts(_session(flow, BOB)["turns"][1]) == []


def test_a_node_that_is_no_chart_or_map_asks_no_tab(flow, tabs):
    """The model names the Python node, then a node the dataflow lacks: each
    call says so, and no tab is asked."""
    bobs = tabs(BOB)
    testing_provider.push_replies(
        {"text": "", "toolCalls": [{"name": pictures.TOOL, "arguments": {"nodeId": "rides"}}]},
        {"text": "", "toolCalls": [{"name": pictures.TOOL, "arguments": {"nodeId": "nowhere"}}]},
        "Neither is a chart.",
    )
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "Look at those nodes.", ask_id=ask_id).status_code == 202
    assert _end(flow, BOB, ask_id)["event"] == "done"

    assert bobs.asked_for_pictures() == []
    code, missing = _results(_run_calls()[-1])
    assert agent_text.message("view-picture.not-a-view", node_id=repr("rides")) in code["content"]
    assert agent_text.message("tools.node-not-in-spec", node_id=repr("nowhere")) in missing["content"]
    assert _pictures_in(_run_calls()[-1]) == []


# ---------------------------------------------------------------------------
# What draws a view, and the skills a view hands
# ---------------------------------------------------------------------------

#: The package of a chart that draws with a grammar of its own, neither
#: Vega-Lite nor Autark's, by a behavior of its own, and a node of it.
RINGS = "acme.rings"
RING = "rings"
#: An Autark node of alice's other dataflow.
MAP = "buildings"
#: An agent alice imports that works on the canvas, of the evaluate category:
#: it sees pictures of views and lists both views skills.
VIEW_AGENT = "agent.test.view-looker"
VIEW_COORD = f"{VIEW_AGENT}@1"


def _ring_package(flow, *, view: bool) -> None:
    """alice's store holds the ring chart's package, whose template declares
    the view its node draws when *view*."""
    from utk_curio.backend.tests.test_packages.test_available_templates import _write_package

    template = {
        "id": "ring-chart", "label": "Ring Chart", "category": "vis_grammar", "engine": "javascript",
        "editor": "grammar", "grammarId": "ring-grammar", "behavior": "ring-chart",
        "description": "Draws a ring for each row.",
        "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
        "outputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
        **({"view": {"keyFields": ["/rings/*/selectFields"]}} if view else {}),
    }
    _write_package(_owner_key(flow), RINGS, 1, [template])


def _map() -> dict:
    """An Autark node, whose maps and plots are views."""
    return {"id": MAP, "type": "curio.builtin/autk-grammar", "title": "Buildings", "goal": "Show the buildings",
            "content": "{}", "x": 400, "y": 0}


def _import_the_view_agent(client, token) -> None:
    """The account of *token* imports :data:`VIEW_AGENT`, as the Agent
    Catalog's import does."""
    manifest = {
        "id": VIEW_AGENT,
        "name": "View Looker",
        "category": "evaluate",
        "version": "1.0.0",
        "capabilities": [{"id": "conversation.respond", "contractVersion": "1"}],
        "compatibleTargets": [{"kind": "canvas", "requires": []}],
        "prompts": {
            "system": {"path": "prompts/system.md", "variables": []},
            "instruction": {"path": "prompts/chat.md", "variables": []},
        },
        "inputs": {"reads": ["userMessage", "dataflowContext"], "requiredConfig": []},
        "tools": [{"id": "dataflow.read"}, {"id": "node.read"}, {"id": pictures.TOOL}],
        "skills": ["vega-lite-views", "autark-views"],
        "provenance": {"publisher": "alice", "trust": "imported"},
    }
    prompts = {
        "prompts/system.md": "You are part of a visual analytics dataflow editor.",
        "prompts/chat.md": "You are View Looker. Look at a view before you say what it shows.",
    }
    uploaded = client.post("/api/agents/imports/upload", json={"manifest": manifest, "prompts": prompts},
                           headers=_auth(token))
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)


def _another_dataflow(flow, nodes: list, coord: str, target: dict) -> SimpleNamespace:
    """alice's other dataflow of *nodes*, with the agent *coord* she imported
    attached to *target*, as the helpers read a flow."""
    project = _project(flow.client, flow.alice, ALICE, nodes, [])
    installed = flow.client.post(f"/api/agents/projects/{project}/install", json={"coord": coord},
                                 headers=_auth(ALICE))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = flow.client.post(f"/api/agents/projects/{project}/attachments",
                                json={"coord": coord, "target": target}, headers=_auth(ALICE))
    assert attached.status_code in (200, 201), attached.get_data(as_text=True)
    return SimpleNamespace(app=flow.app, client=flow.client, project=project,
                           att=attached.get_json()["attachmentId"], alice=flow.alice)


def _look_at(node_id: str) -> dict:
    """The model's native call of the tool on the node *node_id*."""
    return {"text": "", "toolCalls": [{"name": pictures.TOOL, "arguments": {"nodeId": node_id}}]}


def test_a_packages_template_that_declares_a_view_is_asked_of_the_tab_by_its_behavior(flow, tabs):
    """A package's ring chart draws with a grammar neither Vega-Lite nor
    Autark's, and its template declares the view its node draws: the turn
    asks alice's tab for its picture, naming the template's behavior, by
    whose way the tab draws, and the model sees the picture. The same
    template without the declaration draws no view: the call says so, and no
    tab is asked."""
    _ring_package(flow, view=True)
    ring = {"id": RING, "type": f"{RINGS}/ring-chart", "title": "Rings", "goal": "Show the rings",
            "content": "{}", "x": 0, "y": 0}
    other = _another_dataflow(flow, [ring], COORD, {"kind": "node", "targetId": RING})
    alices = tabs(ALICE, other)
    testing_provider.push_replies(_look_at(RING), "Three rings.")
    ask_id = uuid.uuid4().hex
    assert _ask(other, ALICE, "What do the rings show?", ask_id=ask_id).status_code == 202
    (asked,) = alices.asked()
    assert asked["data"] == {"requestId": asked["data"]["requestId"], "nodeId": RING, "view": None,
                             "behavior": "ring-chart", "askedBy": {"account": str(flow.alice.id), "name": "Alice"}}
    taken = _answer(other, ALICE, ask_id, asked["data"]["requestId"])
    assert taken.status_code == 200, taken.get_data(as_text=True)
    assert _end(other, ALICE, ask_id)["event"] == "done"
    (result,) = _results(_run_calls()[1])
    assert result["pictures"] == [Picture(PNG)]

    _ring_package(flow, view=False)
    testing_provider.push_replies(_look_at(RING), "It draws no view.")
    again = uuid.uuid4().hex
    assert _ask(other, ALICE, "And now?", ask_id=again).status_code == 202
    assert _end(other, ALICE, again)["event"] == "done"
    assert len(alices.asked_for_pictures()) == 1, "a tab was asked for a picture of a node that draws no view"
    refused = _results(_run_calls()[-1])[-1]
    assert agent_text.message("view-picture.not-a-view", node_id=repr(RING)) in refused["content"]
    assert "pictures" not in refused


def test_a_chat_on_the_canvas_is_handed_a_views_skill_with_its_first_result_on_the_node(flow, tabs):
    """alice's agent on the canvas, of the evaluate category, lists both
    views skills and holds neither. Its first picture of the Autark node
    comes with ``autark-views``, as skill.read loads it, and its turn records
    the skill as loaded; its second picture of the node in that turn comes
    with no skill. Its next turn holds the skill from its start, so its
    picture of the node comes with none either."""
    _import_the_view_agent(flow.client, ALICE)
    other = _another_dataflow(flow, [_chart(), _map()], VIEW_COORD, {"kind": "canvas"})
    alices = tabs(ALICE, other)
    testing_provider.push_replies(_look_at(MAP), _look_at(MAP), "Tall buildings line the river.")
    ask_id = uuid.uuid4().hex
    assert _ask(other, ALICE, "What does the map show?", ask_id=ask_id).status_code == 202
    first = alices.asked(1)[0]
    assert (first["data"]["nodeId"], first["data"]["behavior"]) == (MAP, "autk-grammar")
    assert _answer(other, ALICE, ask_id, first["data"]["requestId"]).status_code == 200
    second = alices.asked(2)[1]
    assert _answer(other, ALICE, ask_id, second["data"]["requestId"], data=LATER_PNG).status_code == 200
    assert _end(other, ALICE, ask_id)["event"] == "done"

    handed = agent_text.message("skills.handed-with-a-view", node_id=repr(MAP), names="autark-views")
    _first, after_one, after_two = _run_calls()
    (with_skill,) = _results(after_one)
    assert agent_text.message("view-picture.taken", width=150, height=110) in with_skill["content"]
    assert handed in with_skill["content"]
    assert with_skill["content"].count('<skill_content name="autark-views">') == 1
    assert '<skill_content name="vega-lite-views">' not in with_skill["content"]
    _earlier, later = _results(after_two)
    assert "<skill_content" not in later["content"] and handed not in later["content"]
    execution = _session(other, ALICE)["turns"][-1]["execution"]
    assert execution["skillsLoaded"] == ["autark-views"]
    assert execution["pins"]["skills"] == {"catalog": ["vega-lite-views", "autark-views"]}

    testing_provider.push_replies(_look_at(MAP), "Still tall.")
    again = uuid.uuid4().hex
    assert _ask(other, ALICE, "And now?", ask_id=again).status_code == 202
    third = alices.asked(3)[2]
    assert _answer(other, ALICE, again, third["data"]["requestId"]).status_code == 200
    assert _end(other, ALICE, again)["event"] == "done"
    result = _results(_run_calls()[-1])[-1]
    assert "<skill_content" not in result["content"] and handed not in result["content"]
    execution = _session(other, ALICE)["turns"][-1]["execution"]
    assert execution["pins"]["skills"]["kept"] == ["autark-views"]
    assert "skillsLoaded" not in execution


# ---------------------------------------------------------------------------
# A model's server that refuses a request with a picture
# ---------------------------------------------------------------------------

#: The model's call of the tool on the chart, on the fenced protocol.
FENCED_LOOK = ("```curio.v1\n" + json.dumps({"toolRequest": {"tool": pictures.TOOL, "params": {"nodeId": CHART}}})
               + "\n```")
#: What the model answers once it has the call's result.
SERVER_REPLY = "The bars rise to a peak at eight."
#: Each request builder Curio's endpoint speaks, by its API, and how the
#: request it builds shows a picture.
_BUILDERS = {
    "anthropic": (providers._anthropic_messages, '"type": "image"'),
    "gemini": (providers._gemini_contents, '"inline_data"'),
    "openai_compatible": (providers._openai_messages, '"image_url"'),
}


class _Refusing(Exception):
    """What an SDK raises for an answer of the model's server with *status_code*."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


class _ModelServer:
    """The model's server behind Curio's own endpoint, in place of each
    provider's request (``providers._one_turn``, ``providers._one_stream``):
    every request a turn sends it, as the endpoint's request builder writes
    it, refused with *status* when ``refuses(request)`` says so; else each
    request whose number *looks* names (the first by default) is answered
    with the model's call of the tool on the chart, natively when the
    request offered tools, and every other with :data:`SERVER_REPLY`. The
    conversation's title is answered apart."""

    def __init__(self, monkeypatch, status: int, refuses, *, looks: tuple = (1,)):
        self.status = status
        self.refuses = refuses
        self.looks = looks
        self.requests: list[dict] = []
        monkeypatch.setattr(providers, "_one_turn", self._whole)
        monkeypatch.setattr(providers, "_one_stream", self._streamed)

    def _answer(self, config, messages: list, tools) -> ChatTurn:
        if messages and messages[0].get("content") == titles.title_prompt():
            return ChatTurn(text="Title", stop_reason="stop")
        build, shown = _BUILDERS[config.api_type]
        request = {"messages": [dict(message) for message in messages], "offered": bool(tools),
                   "picture": shown in json.dumps(build(messages), default=repr)}
        self.requests.append(request)
        if self.refuses(request):
            raise _Refusing(f"the model's server took none of this request ({self.status})", self.status)
        if len(self.requests) in self.looks:
            if not tools:
                return ChatTurn(text=FENCED_LOOK, stop_reason="stop")
            look = ToolCall(id=f"look-{len(self.requests)}", name=tool_names.wire_name(pictures.TOOL),
                            arguments={"nodeId": CHART})
            return ChatTurn(text="", tool_calls=(look,), stop_reason="tool_calls")
        return ChatTurn(text=SERVER_REPLY, stop_reason="stop")

    def _whole(self, config, messages, max_output_tokens, usage_out, tools, tool_choice, reply_schema):
        return self._answer(config, messages, tools)

    def _streamed(self, config, messages, max_output_tokens, usage_out, tools, tool_choice, finish):
        turn = self._answer(config, messages, tools)
        if turn.text:
            yield turn.text
        yield from turn.tool_calls
        finish["reason"] = turn.stop_reason


def _on_curios_endpoint(flow, monkeypatch, api_type: str, native: bool) -> tuple:
    """alice's turns run on Curio's own endpoint, which speaks *api_type*: an
    OpenAI-compatible server the table does not know, or an Anthropic or a
    Gemini section at a gateway's base URL of its own. A picture trial found
    its model sees pictures, and a tools trial that it calls tools natively
    or not, as *native* says; a section calls them natively with no trial.
    Returns the endpoint's ``(api_type, base_url, model)``."""
    chosen = flow.client.put("/api/agents/llm/default", json={"configId": None}, headers=_auth(ALICE))
    assert chosen.status_code == 200, chosen.get_data(as_text=True)
    section = {} if api_type == "openai_compatible" else {
        "api_type": api_type, "base_url": f"https://gw.invalid/{api_type}"}
    endpoint = llm_deployment.change_first(monkeypatch, **section)
    found = (api_type, endpoint.base_url, endpoint.models[0])
    key = _owner_key(flow)
    model_catalog.remember_picture_capability(
        key, *found, {"pictures": True, "reason": "it read the number", "cause": providers.TRIAL_READ})
    if not native:
        model_catalog.remember_chat_capabilities(
            key, *found, {"tools": False, "reason": "it answered without the tool", "cause": providers.TRIAL_IGNORED})
    elif api_type == "openai_compatible":
        model_catalog.remember_chat_capabilities(
            key, *found, {"tools": True, "reason": "it called the tool", "cause": providers.TRIAL_CALLED})
    return found


def _refusals_recorded(monkeypatch) -> list:
    """The reason of each refusal of a run's native tools recorded from now
    on (``chat_capabilities.record_native_refusal``), which still records it."""
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities

    recorded: list = []
    real = chat_capabilities.record_native_refusal

    def _recording(config, user_key, reason):
        recorded.append(reason)
        real(config, user_key, reason)

    monkeypatch.setattr(chat_capabilities, "record_native_refusal", _recording)
    return recorded


def _drawn_at_once(monkeypatch) -> list:
    """Each picture a turn asks for is drawn at once, as an open tab of the
    asker's answers it, with :data:`PNG`: a turn whose request waits for its
    reply (``/run``) holds the test's one thread while it runs. Returns the
    node of each picture asked, as the turn asks it."""
    real = view_pictures.PictureAsks.open
    asked: list = []

    def _drawn(asks, node_id, view):
        asked.append(node_id)
        waiting = real(asks, node_id, view)
        asks.hand(waiting.request_id, view_pictures.Answer(png=PNG, width=150, height=110))
        return waiting

    monkeypatch.setattr(view_pictures.PictureAsks, "open", _drawn)
    return asked


def _asked_on(flow, path: str, message: str) -> str:
    """alice asks *message* through *path*: ``run``, whose request waits for
    the turn's whole reply, or ``turns``, whose turn streams. Its reply."""
    if path == "run":
        ran = flow.client.post(f"/api/agents/projects/{flow.project}/attachments/{flow.att}/run",
                               json={"message": message}, headers=_auth(ALICE))
        assert ran.status_code == 200, ran.get_data(as_text=True)
        return ran.get_json()["reply"]
    ask_id = uuid.uuid4().hex
    assert _ask(flow, ALICE, message, ask_id=ask_id).status_code == 202
    done = _end(flow, ALICE, ask_id)
    assert done["event"] == "done", done
    return done["data"]["reply"]


@pytest.mark.parametrize("status", [400, 413, 422])
@pytest.mark.parametrize("native", [True, False], ids=["native", "fenced"])
@pytest.mark.parametrize("path", ["run", "turns"])
@pytest.mark.parametrize("api_type", sorted(_BUILDERS))
def test_a_refused_request_with_a_picture_is_asked_again_without_it_on_the_same_protocol(
        flow, tabs, monkeypatch, api_type, path, native, status):
    """The model's server refuses the request that carries the chart's
    picture with a 400, a 413 or a 422, on each request builder, whole and
    streamed, native and fenced. The turn asks again once, on the same
    protocol: the one message that changed is the call's result, which
    carries no picture and says none was sent, with no word that tells the
    model to look again; and the turn goes on to its reply. Nothing is
    recorded of the endpoint's tools or of its pictures, and the chat shows
    the picture."""
    endpoint = _on_curios_endpoint(flow, monkeypatch, api_type, native)
    key = _owner_key(flow)
    tools_before = model_catalog.remembered_chat_capabilities(key, *endpoint)
    pictures_before = model_catalog.remembered_picture_capability(key, *endpoint)
    server = _ModelServer(monkeypatch, status, lambda request: request["picture"])
    recorded = _refusals_recorded(monkeypatch)
    _drawn_at_once(monkeypatch)
    tabs(ALICE)

    assert _asked_on(flow, path, "What does the chart show?") == SERVER_REPLY
    assert [request["picture"] for request in server.requests] == [False, True, False]
    assert [request["offered"] for request in server.requests] == [native] * 3
    refused, again = (request["messages"] for request in server.requests[1:])
    changed = [(before, after) for before, after in zip(refused, again) if before != after]
    assert len(refused) == len(again) and len(changed) == 1, changed
    ((before, after),) = changed
    taken = agent_text.message("view-picture.taken", width=150, height=110)
    not_sent = agent_text.message("view-picture.not-sent", width=150, height=110)
    assert before["pictures"] == [Picture(PNG)] and taken in before["content"]
    assert "pictures" not in after and taken not in after["content"]
    assert after["content"] == before["content"].replace(taken, not_sent, 1)
    assert pictures.seen_line(CHART) not in after["content"]
    assert recorded == []
    assert model_catalog.remembered_chat_capabilities(key, *endpoint) == tools_before
    assert model_catalog.remembered_picture_capability(key, *endpoint) == pictures_before
    turn = _session(flow, ALICE)["turns"][-1]
    pins = turn["execution"]["pins"]
    assert (pins["provider"], pins["toolProtocol"]) == (api_type, "native" if native else "fenced")
    assert "nativeToolsRefused" not in pins
    assert len(_picture_parts(turn)) == 1


@pytest.mark.parametrize("status", [400, 422])
@pytest.mark.parametrize("path", ["run", "turns"])
@pytest.mark.parametrize("api_type", sorted(_BUILDERS))
def test_a_refused_request_with_no_picture_falls_back_to_the_fenced_protocol_and_is_recorded(
        flow, monkeypatch, api_type, path, status):
    """A refusal of a request that carries no picture is what it was before
    pictures: the endpoint takes no native tools after all, so the turn asks
    again on the fenced protocol, and once that request is answered the
    refusal is recorded, so the endpoint's next run starts fenced."""
    endpoint = _on_curios_endpoint(flow, monkeypatch, api_type, native=True)
    server = _ModelServer(monkeypatch, status, lambda request: request["offered"], looks=())
    recorded = _refusals_recorded(monkeypatch)

    assert _asked_on(flow, path, "What does the chart show?") == SERVER_REPLY
    assert [(request["offered"], request["picture"]) for request in server.requests] == [(True, False), (False, False)]
    (reason,) = recorded
    assert "took none of this request" in reason
    remembered = model_catalog.remembered_chat_capabilities(_owner_key(flow), *endpoint)
    assert (remembered["tools"], remembered["cause"]) == (False, providers.TRIAL_REFUSED)
    pins = _session(flow, ALICE)["turns"][-1]["execution"]["pins"]
    assert (pins["toolProtocol"], pins["nativeToolsRefused"]) == ("fenced", True)


@pytest.mark.parametrize("native", [True, False], ids=["native", "fenced"])
@pytest.mark.parametrize("path", ["run", "turns"])
def test_after_a_refused_picture_a_later_look_in_the_turn_answers_at_once_and_asks_no_tab(
        flow, tabs, monkeypatch, path, native):
    """The model's server refuses the request that carries the chart's
    picture (413), and the model, asked again without it, looks at the chart
    again in the same turn: that call answers at once that no picture can be
    sent in this turn, naming the read the run is granted, asks no tab and
    adds no card. No request after the refusal tells the model to look
    again, and the turn goes on to its reply."""
    _on_curios_endpoint(flow, monkeypatch, "openai_compatible", native)
    server = _ModelServer(monkeypatch, 413, lambda request: request["picture"], looks=(1, 3))
    asked = _drawn_at_once(monkeypatch)
    alices = tabs(ALICE)

    assert _asked_on(flow, path, "What does the chart show?") == SERVER_REPLY
    assert [request["picture"] for request in server.requests] == [False, True, False, False]
    assert [request["offered"] for request in server.requests] == [native] * 4
    assert asked == [CHART], "the look after the refusal asked a tab"
    alices.asked()
    assert len(alices.asked_for_pictures()) == 1, "the look after the refusal asked a tab"
    last = server.requests[-1]["messages"]
    withheld = agent_text.message("view-picture.withheld-read-instead", tools="node.read")
    assert withheld in str(last[-1].get("content")), last[-1]
    for request in server.requests[2:]:
        said = [str(message.get("content")) for message in request["messages"]]
        assert not any(pictures.seen_line(CHART) in text for text in said), said
    assert len(_picture_parts(_session(flow, ALICE)["turns"][-1])) == 1


@pytest.mark.parametrize("status", [400, 422])
@pytest.mark.parametrize("path", ["run", "turns"])
def test_a_refused_request_asked_again_without_its_picture_and_refused_again_falls_back_to_the_fenced_protocol(
        flow, tabs, monkeypatch, path, status):
    """The model's server refuses the request that carries the chart's
    picture, then the same round asked again without it: that second
    refusal, of a request with no picture, is what any such refusal is, so
    the turn asks again on the fenced protocol, with no picture, and once
    that request is answered the refusal is recorded, once."""
    endpoint = _on_curios_endpoint(flow, monkeypatch, "openai_compatible", native=True)
    server = _ModelServer(monkeypatch, status, lambda request: len(server.requests) in (2, 3))
    recorded = _refusals_recorded(monkeypatch)
    _drawn_at_once(monkeypatch)
    tabs(ALICE)

    assert _asked_on(flow, path, "What does the chart show?") == SERVER_REPLY
    assert [(request["offered"], request["picture"]) for request in server.requests] == [
        (True, False), (True, True), (True, False), (False, False)]
    (reason,) = recorded
    assert "took none of this request" in reason
    remembered = model_catalog.remembered_chat_capabilities(_owner_key(flow), *endpoint)
    assert (remembered["tools"], remembered["cause"]) == (False, providers.TRIAL_REFUSED)
    turn = _session(flow, ALICE)["turns"][-1]
    assert (turn["execution"]["pins"]["toolProtocol"], turn["execution"]["pins"]["nativeToolsRefused"]) == (
        "fenced", True)
    assert len(_picture_parts(turn)) == 1


# ---------------------------------------------------------------------------
# Where a picture goes
# ---------------------------------------------------------------------------

def test_clearing_the_chat_takes_its_pictures(flow, tabs):
    picture_id = _a_picture(flow, tabs)
    assert len(_kept_files(flow)) == 2
    cleared = flow.client.delete(f"/api/agents/projects/{flow.project}/attachments/{flow.att}/session",
                                 headers=_auth(ALICE))
    assert cleared.status_code == 200, cleared.get_data(as_text=True)
    assert _kept_files(flow) == []
    assert _picture(flow, BOB, picture_id).status_code == 404


def test_detaching_the_agent_takes_its_pictures(flow, tabs):
    picture_id = _a_picture(flow, tabs)
    detached = flow.client.delete(f"/api/agents/projects/{flow.project}/attachments/{flow.att}",
                                  headers=_auth(ALICE))
    assert detached.status_code == 200, detached.get_data(as_text=True)
    assert _kept_files(flow) == []
    assert _picture(flow, BOB, picture_id).status_code == 404


def test_deleting_the_dataflow_takes_its_pictures(flow, tabs):
    _a_picture(flow, tabs)
    folder = picture_store.pictures_dir(_owner_key(flow), flow.project)
    assert folder.is_dir()
    deleted = flow.client.delete(f"/api/projects/{flow.project}", headers=_auth(ALICE))
    assert deleted.status_code == 204, deleted.get_data(as_text=True)
    assert not folder.exists()


def test_a_picture_is_read_from_its_own_chat_alone(flow, tabs):
    """A picture is read by its id through the attachment whose chat saw it:
    through another attachment, or by an id never kept, it is not found."""
    picture_id = _a_picture(flow, tabs)
    assert _picture(flow, BOB, picture_id, att=uuid.uuid4().hex).status_code == 404
    assert _picture(flow, BOB, uuid.uuid4().hex).status_code == 404
    assert _picture(flow, BOB, "not-an-id").status_code == 404


# ---------------------------------------------------------------------------
# Hosted guests
# ---------------------------------------------------------------------------

VISITOR_A = "hosted-guest-pictures-a"
VISITOR_B = "hosted-guest-pictures-b"


@pytest.fixture()
def example(tmp_curio, tmp_path, monkeypatch):
    """An example the shared guest account owns, a chart, and the agent that
    asks for pictures, which the account imported while its Curio ran for
    one person; then two hosted guests signed in to that account, VISITOR_A
    and VISITOR_B, as two browsers sign in to a Curio started with
    ``--deploy``. On a SQLite file."""
    from utk_curio.backend import config
    from utk_curio.backend.app import create_app
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.extensions import db
    from utk_curio.backend.tests._unit_fixtures import TestConfig
    from utk_curio.backend.tests.test_agents import test_routes_proposals

    class FileTestConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'guests.db'}"

    application = create_app(FileTestConfig)
    with application.app_context():
        db.create_all()
        guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com",
                     is_guest=True)
        db.session.add(guest)
        db.session.flush()
        for token in (VISITOR_A, VISITOR_B):
            db.session.add(UserSession(user_id=guest.id, token=token))
        db.session.commit()
        client = application.test_client()
        monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
        test_routes_proposals.TestNodeCreate()._write_builtin_package(GUEST_KEY)
        _import_the_agent(client, VISITOR_A)
        created = client.post("/api/projects", headers=_auth(VISITOR_A), json={
            "name": "Example", "spec": {"dataflow": {"nodes": [_chart()], "edges": [], "packages": []}},
            "outputs": []})
        assert created.status_code == 201, created.get_data(as_text=True)
        monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
        yield SimpleNamespace(app=application, client=client, project=created.get_json()["id"])
        _end_turns()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def _events_of(response):
    """The events a turn's stream says, ``(name, data)``, read as they come."""
    for chunk in response.response:
        text = chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk
        for block in text.strip().split("\n\n"):
            lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
            if "event" in lines:
                yield lines["event"], json.loads(lines["data"])


def test_another_hosted_guest_finds_no_ask_of_a_guests_turn_nor_its_picture(example, monkeypatch):
    """Every hosted guest signs in to the one guest account and works on a
    copy of their own. VISITOR_A's turn asks her tab, which follows the
    turn's stream, for a picture of the chart: VISITOR_B, on the same
    account, finds no such ask to answer, and no picture once hers is kept,
    while she answers and reads hers."""
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities
    from utk_curio.backend.tests.test_agents.test_turn_jobs import _Model

    client, pid = example.client, example.project
    installed = client.post(f"/api/agents/projects/{pid}/install", json={"coord": COORD}, headers=_auth(VISITOR_A))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = client.post(f"/api/agents/projects/{pid}/attachments",
                           json={"coord": COORD, "target": {"kind": "node", "targetId": CHART}},
                           headers=_auth(VISITOR_A))
    assert attached.status_code in (200, 201), attached.get_data(as_text=True)
    att = attached.get_json()["attachmentId"]
    # The guests' model, the suite's endpoint, stands in here, and takes pictures.
    monkeypatch.setattr(chat_capabilities, "picture_capability",
                        lambda config, user_key: chat_capabilities.PictureCapability(True, chat_capabilities.SOURCE_TRIAL))
    look = "```curio.v1\n" + json.dumps({"toolRequest": {"tool": pictures.TOOL, "params": {"nodeId": CHART}}}) + "\n```"
    _Model(monkeypatch, look, "Rides peak at eight.")

    ask_id = uuid.uuid4().hex
    followed = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run/stream",
                           json={"message": "What does the chart show?", "askId": ask_id}, headers=_auth(VISITOR_A))
    assert followed.status_code == 200, followed.get_data(as_text=True)
    try:
        events = _events_of(followed)
        asked = next(data for name, data in events if name == view_pictures.EVENT)
        path = f"/api/agents/projects/{pid}/attachments/{att}/turns/{ask_id}/pictures/{asked['requestId']}"
        others = client.post(path, data=PNG, headers={"Authorization": f"Bearer {VISITOR_B}",
                                                      "Content-Type": pictures.MEDIA_TYPE})
        assert others.status_code == 404, others.get_data(as_text=True)
        hers = client.post(path, data=PNG, headers={"Authorization": f"Bearer {VISITOR_A}",
                                                    "Content-Type": pictures.MEDIA_TYPE})
        assert hers.status_code == 200, hers.get_data(as_text=True)
        done = next(data for name, data in events if name == "done")
    finally:
        followed.close()

    (part,) = _picture_parts(done)
    picture = f"/api/agents/projects/{pid}/attachments/{att}/pictures/{part['pictureId']}"
    assert client.get(picture, headers=_auth(VISITOR_B)).status_code == 404
    read = client.get(picture, headers=_auth(VISITOR_A))
    assert read.status_code == 200 and read.data == PNG
