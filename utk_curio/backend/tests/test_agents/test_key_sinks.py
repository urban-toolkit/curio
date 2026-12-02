"""What Curio keeps and shows of the keys a dataflow's members saved.

alice owns the dataflow and bob edits it. Each has saved keys, made here from
fixed seeds when the module loads, so no file holds one: alice a Node code
key named ``canary-alice``, a Data source key and the key of her model, which
bob's asks of her dataflow's agents run on too; bob a Node code key named
``canary-bob``.

Wherever Curio keeps or shows a text (a run's rows, its replay and its
stream, a download's job, a turn's events and the room's, the messages a
model is sent, a chat's files, the runtime journal, the answers of the
agents' routes, a page and the results of a search a run reads, the files
under the state folder and the log), the text holds
none of those keys whole in any reading the detector below makes of it: as
written, and once its URL, HTML, JSON or Python escapes are read, up to four
times over. A stream's deltas hold none once joined either, and what a
reload or another tab reads of a reply while its turn waits holds none of
this Curio's own keys. What an editor types of a key, a part of it, comes
back as typed. A node whose code holds
its owner's key, edited by an agent, still runs with it: the model is shown
the key's mark, writes ``curio_secret`` with the key's name, and the run is
handed the key.

Every model is the scripted one and every sandbox a stand-in. The detector
shares no code with ``utk_curio/common/redaction.py``. A failed check names
its sink, the reading and the canary's name, never a text or a key.
"""

from __future__ import annotations

import html
import json
import logging
import random
import re
import string
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, unquote, unquote_plus

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth, _record_defaults_removed

CA = "curio.builtin/python-computation"
DL = "curio.builtin/data-loading"
NB = "agent.curio.node-builder@1"
DF = "agent.curio.dataset-finder@1"
DFB = "agent.curio.dataflow-builder@1"
#: The room's namespace, as a tab joins it.
NAMESPACE = "/collab"
#: How long a test waits for a model's call to reach its hold.
WAIT_S = 15.0
ALICE_TOKEN = "alice-token-key-sinks"
BOB_TOKEN = "bob-token-key-sinks"
ALICE_KEY_NAME = "canary-alice"
BOB_KEY_NAME = "canary-bob"
KEY_HOST = "api.example.org"
#: The secret id of the keyed Discovery source's Data source key.
SOURCE_SECRET_ID = "test.query-key"
SOURCE_ID = "source.test.keyed"
SOURCE_DIR = f"{SOURCE_ID}@1"
PORTAL = "https://portal.test"

# ---------------------------------------------------------------------------
# The canaries: built at run time, the same on every run
# ---------------------------------------------------------------------------

_ALNUM = string.ascii_letters + string.digits


def _canary(seed: int, size: int) -> str:
    """*size* letters and digits, the same on every run."""
    pick = random.Random(seed)
    return "".join(pick.choice(_ALNUM) for _ in range(size))


def _odd_canary(seed: int) -> str:
    """24 characters: letters and digits with ``/``, ``+``, ``=`` and ``|``
    among them, each a character a URL escapes."""
    chars = list(_canary(seed, 20))
    for at, char in ((4, "/"), (9, "+"), (14, "="), (19, "|")):
        chars.insert(at, char)
    return "".join(chars)


#: alice's Node code key, ``canary-alice``.
CANARY_40 = _canary(4040, 40)
#: bob's Node code key, ``canary-bob``.
CANARY_20 = _canary(2020, 20)
#: alice's Data source key, for :data:`SOURCE_SECRET_ID`.
CANARY_ODD = _odd_canary(2424)
#: The key of alice's model.
CANARY_LLM = _canary(4141, 40)
#: Each canary by its name, in the order a check reads them.
CANARIES = (
    ("CANARY_40", CANARY_40),
    ("CANARY_20", CANARY_20),
    ("CANARY_ODD", CANARY_ODD),
    ("CANARY_LLM", CANARY_LLM),
)
if len({value for _name, value in CANARIES}) != len(CANARIES) or any(
    one != other and one in other for _a, one in CANARIES for _b, other in CANARIES
):
    raise RuntimeError("the canaries must stand apart")

#: What a text shows in place of ``canary-alice``'s key, and how every such mark opens.
MARK_OPEN = chr(0xAB) + "redacted:"
MARK = MARK_OPEN + ALICE_KEY_NAME + chr(0xBB)

# ---------------------------------------------------------------------------
# Shared fixtures: the app on a database file, alice and bob, the model
# ---------------------------------------------------------------------------


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app on a SQLite file, outside the state folder: a run's and a
    turn's threads use the database beside the test's requests."""
    from utk_curio.backend.app import create_app
    from utk_curio.backend.extensions import db as _db
    from utk_curio.backend.tests._unit_fixtures import TestConfig

    class FileConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'keys.db'}"

    application = create_app(FileConfig)
    with application.app_context():
        _db.create_all()
        yield application
        try:
            from utk_curio.backend.app.agents.application.turns import turn_jobs
        except ImportError:  # a checkout whose turns run in their request
            turn_jobs = None
        if turn_jobs is not None:
            for job in turn_jobs.stop_all():
                if job.thread is not None:
                    job.thread.join(30)
        _db.session.remove()
        _db.drop_all()
        _db.engine.dispose()


@pytest.fixture()
def people(app, db):
    """alice and bob, signed in, each with the keys of their own: alice's
    Node code key and Data source key, bob's Node code key."""
    from utk_curio.backend.app.users import connection_keys, source_keys
    from utk_curio.backend.app.users.models import User, UserSession

    made = {}
    for username, name, token in (("alice", "Alice", ALICE_TOKEN), ("bob", "Bob", BOB_TOKEN)):
        person = User(username=username, name=name, email=f"{username}@test.com")
        db.session.add(person)
        db.session.flush()
        db.session.add(UserSession(user_id=person.id, token=token))
        made[username] = person
    db.session.commit()
    alice, bob = made["alice"], made["bob"]
    for person in (alice, bob):
        _record_defaults_removed(person)
    store = connection_keys.default_store()
    store.put(connection_keys.storage_key_for(alice), ALICE_KEY_NAME, KEY_HOST, CANARY_40)
    store.put(connection_keys.storage_key_for(bob), BOB_KEY_NAME, KEY_HOST, CANARY_20)
    source_keys.save_for(alice, {SOURCE_SECRET_ID: CANARY_ODD})
    return SimpleNamespace(alice=alice, bob=bob)


@pytest.fixture()
def scripted(client, people):
    """alice's model: the scripted one, on a key of hers, made her default.
    An editor's asks of her dataflow's agents run on it too."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider

    testing_provider.reset()
    created = client.post("/api/agents/llm/configs", json={
        "label": "Scripted", "apiType": "testing", "model": "scripted", "apiKey": CANARY_LLM,
    }, headers=_auth(ALICE_TOKEN))
    _check(created.status_code == 201, f"saving alice's model answered {created.status_code}")
    chosen = client.put("/api/agents/llm/default", json={"configId": created.get_json()["config"]["id"]},
                        headers=_auth(ALICE_TOKEN))
    _check(chosen.status_code == 200, f"making it her default answered {chosen.status_code}")
    yield
    testing_provider.reset()


# ---------------------------------------------------------------------------
# The detector
# ---------------------------------------------------------------------------

_JSON_ESCAPE = re.compile(r'\\(u[0-9a-fA-F]{4}|["\\/bfnrt])')
_JSON_CHARS = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_PYTHON_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[\\'\"nrt])")
_PYTHON_CHARS = {"\\": "\\", "'": "'", '"': '"', "n": "\n", "r": "\r", "t": "\t"}


def _json_read(text: str) -> str:
    """*text* with the escapes of a JSON string read."""
    def one(match):
        code = match.group(1)
        return chr(int(code[1:], 16)) if code[0] == "u" else _JSON_CHARS[code]

    return _JSON_ESCAPE.sub(one, text)


def _python_read(text: str) -> str:
    """*text* with the escapes of a Python string literal read."""
    def one(match):
        code = match.group(1)
        if code[0] in "xuU":
            point = int(code[1:], 16)
            return chr(point) if point <= 0x10FFFF else match.group(0)
        return _PYTHON_CHARS[code]

    return _PYTHON_ESCAPE.sub(one, text)


#: Each reader: its name, the characters a text needs for it to read
#: anything, and the reader.
_READERS = (
    ("unquote", "%", unquote),
    ("unquote_plus", "%+", unquote_plus),
    ("html", "&", html.unescape),
    ("json", "\\", _json_read),
    ("python", "\\", _python_read),
)
#: The most readings one text is read as.
_MAX_READINGS = 64


def _readings(text: str) -> list[tuple[str, str]]:
    """*text* as written, then as each reader reads it, and each of those
    read again, four rounds at most, each text once: ``(reading, text)``,
    the reading named by its readers, the last one first."""
    found = {text: "written"}
    current = [text]
    for _round in range(4):
        following = []
        for seen in current:
            for reader, needs, read in _READERS:
                if len(found) >= _MAX_READINGS:
                    break
                if not any(char in seen for char in needs):
                    continue
                read_out = read(seen)
                if read_out not in found:
                    name = found[seen]
                    found[read_out] = reader if name == "written" else f"{reader}+{name}"
                    following.append(read_out)
        current = following
    return [(name, seen) for seen, name in found.items()]


def _held(text: str) -> list[tuple[str, str]]:
    """``(canary, reading)`` for each canary a reading of *text* holds
    whole, the first such reading, in the canaries' order."""
    readings = _readings(text)
    held = []
    for name, value in CANARIES:
        for reading, seen in readings:
            if value in seen:
                held.append((name, reading))
                break
    return held


def _check(holds: bool, said: str) -> None:
    """Fail with *said* alone when *holds* is false. Every check fails here,
    so the frame a failure ends in holds no value a check read."""
    if not holds:
        raise AssertionError(said)


def _assert_holds_none(sink: str, text: object) -> None:
    """*text* holds no canary whole in any reading; else fail naming the
    sink, the reading and the canary."""
    held = _held(text if isinstance(text, str) else json.dumps(text, default=str))
    name, reading = held[0] if held else ("", "")
    _check(not held, f"{sink}: holds {name} in its {reading} reading")


def _strings(value):
    """Every text a JSON-like *value* holds, its keys among them, in order."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _assert_value_holds_none(sink: str, value: object) -> None:
    """A JSON-like *value* holds no canary: neither as JSON nor in any of
    its texts."""
    _assert_holds_none(sink, json.dumps(value, default=str))
    for at, text in enumerate(_strings(value)):
        _assert_holds_none(f"{sink}, its text {at}", text)


def _assert_no_part_of(sink: str, text: str, name: str, key: str, size: int = 12) -> None:
    """*text* holds no *size* characters in a row of *key* in any reading."""
    pieces = [key[at:at + size] for at in range(len(key) - size + 1)]
    for reading, seen in _readings(text):
        _check(not any(piece in seen for piece in pieces),
               f"{sink}: holds {size} characters in a row of {name} in its {reading} reading")


def _reads(text: str, wanted: str) -> bool:
    """Whether a reading of *text* holds *wanted*."""
    return any(wanted in seen for _reading, seen in _readings(text))


def _marked_in_place(text: str, leads: tuple) -> str | None:
    """The first reading of *text* in which a key's mark follows one of
    *leads*, or None."""
    for reading, seen in _readings(text):
        if any(lead + MARK_OPEN in seen for lead in leads):
            return reading
    return None


def _key_stores() -> frozenset:
    """The files that hold saved keys by design, which no scan reads."""
    from utk_curio.backend.app.agents.infrastructure import llm_configs
    from utk_curio.backend.app.users import connection_keys, source_keys

    return frozenset({connection_keys.STORE_FILENAME, source_keys.STORE_FILENAME, llm_configs.STORE_FILENAME})


def _files(root: Path) -> list[tuple[str, str]]:
    """Each file under *root* but the key stores, ``(path, text)``, its
    bytes read as UTF-8 with what does not decode replaced, in path order."""
    if not root.is_dir():
        return []
    stores = _key_stores()
    found = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name in stores:
            continue
        try:
            data = path.read_bytes()
        except OSError:  # a file a write moved away while the scan listed it
            continue
        found.append((path.relative_to(root).as_posix(), data.decode("utf-8", errors="replace")))
    return found


def _assert_files_hold_none(where: str, root: Path) -> None:
    """No file under *root* but the key stores holds a canary, in its path
    or its bytes."""
    for path, text in _files(root):
        _assert_holds_none(f"a file's path under {where}", path)
        _assert_holds_none(f"{where}'s file {path}", text)


def _assert_log_holds_none(caplog) -> None:
    """The log holds no canary: its text, and each record's message and
    traceback."""
    _assert_holds_none("the log", caplog.text)
    for at, record in enumerate(caplog.records):
        try:
            said = record.getMessage()
        except Exception:  # a record whose arguments do not fit its message
            said = f"{record.msg} {record.args}"
        _assert_holds_none(f"the log's record {at} ({record.name})", said)
        if record.exc_text:
            _assert_holds_none(f"the log's record {at} ({record.name}), its traceback", record.exc_text)


def _assert_calls_hold_none(who: str) -> None:
    """No message of any call the scripted model was sent holds a canary."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider

    for call, messages in enumerate(testing_provider.captured()):
        for at, message in enumerate(messages):
            _assert_value_holds_none(f"{who}'s call {call}, message {at}", message)


# ---------------------------------------------------------------------------
# What the stand-ins answer
# ---------------------------------------------------------------------------


class _Reply:
    """A sandbox's answer as ``requests`` hands it over."""

    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None

    def close(self):
        return None


def _forms(key: str, *, quoted: bool = True) -> list[str]:
    """*key* whole; within a JSON string and within a Python literal, with
    escaped line breaks beside it; and with *quoted*, within a URL's escapes."""
    said = f"key:\n{key}\n"
    forms = [key, json.dumps(said), repr(said)]
    if quoted:
        forms.append(quote(f"{PORTAL}/v1?key={key}&page=1", safe=""))
    return forms


def _cuts(size: int) -> tuple[int, int, int]:
    """Where a kept text of *size* characters is cut: after its first 2000
    characters, and before its last 4000 and its last 2000."""
    return (2000, size - 4000, size - 2000)


def _with_cuts(lines: list[str], size: int = 7000) -> str:
    """*lines* at the start of a text of *size* characters and again at its
    end, with one long line between them in which CANARY_40 stands across
    each place a kept text is cut (:func:`_cuts`)."""
    head = "\n".join(lines) + "\n"
    tail = "\n" + "\n".join(lines)
    line = list(("words of one long line " * size)[: size - len(head) - len(tail)])
    for cut in _cuts(size):
        at = cut - len(head) - len(CANARY_40) // 2
        if at < 1 or at + len(CANARY_40) + 1 > len(line):
            raise ValueError("a cut falls outside the long line")
        line[at - 1] = " "
        line[at:at + len(CANARY_40)] = CANARY_40
        line[at + len(CANARY_40)] = " "
    return head + "".join(line) + tail


def _across_the_cuts(text: str) -> bool:
    """Whether CANARY_40 stands across each place :func:`_cuts` names in *text*."""
    half = len(CANARY_40) // 2
    return all(text[cut - half:cut + half] == CANARY_40 for cut in _cuts(len(text)))


def _across_the_thirds(size: int = 600) -> str:
    """A reply of *size* characters holding each canary once: CANARY_40
    across the end of its first third and CANARY_20 across the end of its
    second, which a cut at its thirds splits, CANARY_ODD within its first
    third and CANARY_LLM within its last."""
    chars = list(("words go on " * size)[:size])
    for value, centre in ((CANARY_ODD, 60), (CANARY_40, size // 3), (CANARY_20, 2 * size // 3),
                          (CANARY_LLM, size - 80)):
        at = centre - len(value) // 2
        chars[at - 1] = " "
        chars[at:at + len(value)] = value
        chars[at + len(value)] = " "
    return "".join(chars)


def _thirds(text: str) -> list[str]:
    """*text* cut at its thirds, as :func:`_in_thirds` streams it."""
    first, second = len(text) // 3, 2 * len(text) // 3
    return [text[:first], text[first:second], text[second:]]


def _in_thirds(monkeypatch) -> None:
    """Every text the model streams reaches the turn as three deltas, cut at
    its thirds; the scripted model answers as before."""
    from utk_curio.backend.app.agents.infrastructure import providers

    streamed = providers.stream_chat_turn

    def thirds(*args, **kwargs):
        events = streamed(*args, **kwargs)
        try:
            for event in events:
                if isinstance(event, str) and len(event) >= 3:
                    yield from _thirds(event)
                else:
                    yield event
        finally:
            close = getattr(events, "close", None)
            if close is not None:
                close()

    monkeypatch.setattr(providers, "stream_chat_turn", thirds)


def _fenced(payload: dict) -> str:
    return "```curio.v1\n" + json.dumps(payload) + "\n```"


def _play_indent(code: str) -> str:
    """A node's code as Play posts it: each line indented by four spaces and
    ended with a line break (``PythonInterpreter.playIndent``)."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


# ---------------------------------------------------------------------------
# alice's dataflows, which bob edits, and the asks of their agents
# ---------------------------------------------------------------------------


def _dataflow(client, people, nodes, edges=(), *, templates=True) -> str:
    """alice's dataflow of *nodes* and *edges*, which bob edits; with
    *templates*, on the test templates the agents' tests use."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.services import _user_dir_key

    if templates:
        from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
        from utk_curio.backend.tests.test_agents.test_verified_rounds import TEMPLATES

        routes_proposals.TestNodeCreate()._write_builtin_package(_user_dir_key(people.alice), templates=TEMPLATES)
    created = client.post("/api/projects", json={
        "name": "Keys", "spec": {"dataflow": {"nodes": nodes, "edges": list(edges), "packages": []}}, "outputs": [],
    }, headers=_auth(ALICE_TOKEN))
    _check(created.status_code == 201, f"making alice's dataflow answered {created.status_code}")
    project_id = created.get_json()["id"]
    access.add_editor(people.alice, project_id, "bob")
    return project_id


def _install(client, project_id, *coords) -> None:
    for coord in coords:
        client.post(f"/api/agents/projects/{project_id}/install", json={"coord": coord}, headers=_auth(ALICE_TOKEN))


def _attach(client, project_id, coord, target) -> str:
    attached = client.post(f"/api/agents/projects/{project_id}/attachments",
                           json={"coord": coord, "target": target}, headers=_auth(ALICE_TOKEN))
    _check(attached.status_code in (200, 201), f"attaching {coord} answered {attached.status_code}")
    return attached.get_json()["attachmentId"]


def _node_builder_on_the_sum(client, people) -> tuple[str, str]:
    """alice's dataflow of a load feeding a sum, bob its editor, with the
    Node Builder attached to the sum: the dataflow and the attachment."""
    project_id = _dataflow(client, people, [
        {"id": "load", "type": CA, "title": "Load", "goal": "Load the parks", "content": "return 1", "x": 0, "y": 0},
        {"id": "sum", "type": CA, "title": "Sum", "goal": "Sum them", "content": "return input_0", "x": 400, "y": 0},
    ], [{"id": "e1", "source": "load", "target": "sum", "sourceHandle": "out", "targetHandle": "in"}])
    _install(client, project_id, NB)
    return project_id, _attach(client, project_id, NB, {"kind": "node", "targetId": "sum"})


def _sse(text: str) -> list[tuple[str, object]]:
    """A stream's events, in order, as ``(event, data)``."""
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" not in lines:
            continue
        try:
            data = json.loads(lines.get("data", "null"))
        except ValueError:
            data = lines.get("data")
        events.append((lines["event"], data))
    return events


def _envelopes(text: str) -> list[dict]:
    """The turn events a follow of an ask said, each its room envelope."""
    return [data for name, data in _sse(text) if name == "turn" and isinstance(data, dict)]


def _ask(client, token, project_id, att, message) -> tuple[str, dict]:
    """An ask of the attachment's agent, answered at once: its id and the answer."""
    ask_id = uuid.uuid4().hex
    asked = client.post(f"/api/agents/projects/{project_id}/attachments/{att}/turns",
                        json={"message": message, "askId": ask_id}, headers=_auth(token))
    _check(asked.status_code == 202, f"asking a turn answered {asked.status_code}")
    return ask_id, asked.get_json()


def _follow(client, token, project_id, att, ask_id):
    """A follow of the ask: once this returns, the ask's next events reach it."""
    followed = client.get(f"/api/agents/projects/{project_id}/attachments/{att}/turns/{ask_id}/stream",
                          headers=_auth(token))
    _check(followed.status_code == 200, f"following the ask answered {followed.status_code}")
    return followed


def _ending(envelopes: list[dict]) -> dict:
    """How an ask ended: its done or error event, which the view the follow
    began with holds when the ask had ended before it."""
    for envelope in reversed(envelopes):
        if envelope.get("event") in ("done", "error"):
            return envelope
    last = envelopes[-1] if envelopes else {}
    kept = (last.get("data") or {}).get("events") or [] if last.get("event") == "snapshot" else []
    return kept[-1] if kept else last


def _joined_deltas(envelopes: list[dict]) -> str:
    """What an ask's deltas said, joined in order: the text of the view a
    follow began with, then each delta's."""
    joined = ""
    for envelope in envelopes:
        if envelope.get("event") in ("snapshot", "delta"):
            joined += str((envelope.get("data") or {}).get("text") or "")
    return joined


def _waits_on(hold: str) -> bool:
    """Whether a call of the scripted model waits on *hold* within :data:`WAIT_S`."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider

    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if testing_provider.held().get(hold):
            return True
        time.sleep(0.02)
    return False


def _tab(app, project_id, token):
    """A tab of the dataflow's room, joined, its join's events read."""
    socketio = app.extensions.get("socketio")
    socket = socketio.test_client(app, namespace=NAMESPACE, auth={"token": token})
    _check(socket.is_connected(namespace=NAMESPACE), "the tab did not connect")
    ack = socket.emit("join_session", {"projectId": project_id}, namespace=NAMESPACE, callback=True)
    _check(isinstance(ack, dict) and ack.get("ok") is True, "the tab did not join the dataflow's room")
    socket.get_received(namespace=NAMESPACE)
    return socket


# ---------------------------------------------------------------------------
# 1. A run on the server
# ---------------------------------------------------------------------------


def test_a_server_run_keeps_no_saved_key_in_its_rows_its_replay_or_its_stream(
    app, client, people, tmp_path, monkeypatch, caplog,
):
    """alice runs her dataflow on the server. Its one node names her key,
    and its sandbox prints her key and bob's, each whole, within a JSON
    string, a Python literal and a URL's escapes, and hers again across each
    place a kept text is cut. Neither stands in the run's rows, its replay,
    its record, its stream, a file under the state folder or the log."""
    from sqlalchemy import inspect as mapped

    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs as run_jobs
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import DataflowRun, DataflowRunStep
    from utk_curio.backend.extensions import db

    caplog.set_level(logging.DEBUG)
    printed = _with_cuts(_forms(CANARY_40) + _forms(CANARY_20))
    _check([name for name, _reading in _held(printed)] == ["CANARY_40", "CANARY_20"],
           "what the sandbox prints does not hold the two keys")
    _check(_across_the_cuts(printed), "CANARY_40 does not stand across each cut of what the sandbox prints")

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    run_jobs.REGISTRY.reset()
    sent: list = []

    def _sandbox(method, path, **kwargs):
        sent.append(json.loads(kwargs.get("data") or "{}"))
        return _Reply({"stdout": [printed], "stderr": printed, "output": {"path": "", "dataType": "str"}})

    def _forgets(method, path, **kwargs):
        return _Reply({"forgotten": len(json.loads(kwargs.get("data") or "{}").get("sessionIds") or [])})

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", _sandbox)
    monkeypatch.setattr(kept, "sandbox_request", _forgets)
    project_id = _dataflow(client, people, [
        {"id": "a", "type": CA, "content": f'token = curio_secret("{ALICE_KEY_NAME}")\nreturn token'},
    ], templates=False)

    started = client.post(f"/api/projects/{project_id}/runs", json={}, headers=_auth(ALICE_TOKEN))
    _check(started.status_code == 202, f"starting the run answered {started.status_code}")
    run_id = started.get_json()["id"]
    job = run_jobs.REGISTRY.get_job(run_id)
    _check(job is not None, "the run has no job")
    job.thread.join(timeout=60)
    _check(not job.thread.is_alive(), "the run did not end within a minute")
    db.session.rollback()

    rows = (DataflowRun.query.filter_by(id=run_id).all()
            + DataflowRunStep.query.filter_by(run_id=run_id).order_by(DataflowRunStep.id).all())
    for at, row in enumerate(rows):
        for column in mapped(type(row)).column_attrs:
            _assert_holds_none(f"the run's {row.__tablename__} row {at}, column {column.key}",
                               getattr(row, column.key))
    for at, item in enumerate(run_jobs.REGISTRY.subscribe(job)):
        _assert_value_holds_none(f"the run's replay, item {at}", item)
    record = client.get(f"/api/runs/{run_id}", headers=_auth(ALICE_TOKEN))
    _assert_value_holds_none("the run's record", record.get_json())
    stream = client.get(f"/api/runs/{run_id}/stream", headers=_auth(ALICE_TOKEN)).get_data(as_text=True)
    _assert_holds_none("the run's stream", stream)
    for at, (name, data) in enumerate(_sse(stream)):
        _assert_value_holds_none(f"the run's stream, event {at} ({name})", data)
    _assert_files_hold_none("the state folder", tmp_path / ".curio")
    _assert_log_holds_none(caplog)

    # What the checks read was a run's of alice's key: it kept rows and was handed the key.
    _check(len(rows) >= 2, "the run kept no row of its step")
    handed = any((body.get("secrets") or {}).get(ALICE_KEY_NAME) == CANARY_40 for body in sent)
    _check(handed, "the run's node was not handed canary-alice")


# ---------------------------------------------------------------------------
# 2. A download from the Discovery Catalog
# ---------------------------------------------------------------------------

#: A file of the keyed source. Its link with ``?key=`` after it is 108
#: characters, so a cut to its first 120 falls within the key.
_RESOURCE_HEAD = f"{PORTAL}/exports/"
RESOURCE = _RESOURCE_HEAD + "r" * (108 - len("?key=") - len(_RESOURCE_HEAD) - len(".csv")) + ".csv"
#: The link as the transport sends it, the key joined as a query.
SENT = f"{RESOURCE}?key={CANARY_ODD}"


def test_a_failed_download_keeps_no_saved_key_in_its_job(app, client, people, tmp_path, monkeypatch, caplog):
    """alice downloads a file of a source that sends her Data source key as
    a query. The transport fails, saying the link it sent, the key joined:
    whole, cut to its first 120 characters, within the key, and escaped as
    a URL escapes it. Her key stands neither in the job, nor in what the job
    route answers, a file under the state folder or the log."""
    from utk_curio.backend.app.discovery.application import jobs as download_jobs
    from utk_curio.backend.app.discovery.infrastructure import ratelimit, storage, transport
    from utk_curio.backend.tests.test_discovery.conftest import (
        FIXTURES,
        a_manifest,
        workers_finish_first,
        write_source,
    )

    caplog.set_level(logging.DEBUG)
    said = f"could not reach {SENT} (first 120: {SENT[:120]}) (escaped: {quote(SENT, safe='')})"
    _check([name for name, _reading in _held(said)] == ["CANARY_ODD"], "what the transport says does not hold the key")
    _check(SENT.index(CANARY_ODD) < 120 < SENT.index(CANARY_ODD) + len(CANARY_ODD),
           "a cut to 120 characters does not fall within the key")

    sources = tmp_path / "sources"
    sources.mkdir()
    write_source(sources, SOURCE_DIR, a_manifest(
        id=SOURCE_ID, name="Keyed portal",
        provider={"type": "direct", "baseUrl": PORTAL},
        auth={"mode": "required-token", "secretId": SOURCE_SECRET_ID, "scheme": "query",
              "paramName": "key", "label": "Portal key"},
        capabilities={"search": False, "describe": True, "download": True, "formats": ["csv"],
                      "maxDownloadBytes": 1024},
    ))
    monkeypatch.setenv(storage.ENV_ROOT, str(sources))
    monkeypatch.setenv(transport.ENV_FIXTURES, str(FIXTURES))
    monkeypatch.setenv("CURIO_TESTING", "1")
    # The process's download budgets, as the discovery tests start them.
    ratelimit.limiter.reset()
    ratelimit.download_slots.reset()
    workers_finish_first(monkeypatch)
    created: list = []
    asked: list = []
    create = download_jobs.jobs.create

    def _recorded(*args, **kwargs):
        made = create(*args, **kwargs)
        created.append(made)
        return made

    def _refused(self, url, *args, **kwargs):
        asked.append(url)
        raise ConnectionError(said)

    monkeypatch.setattr(download_jobs.jobs, "create", _recorded)
    monkeypatch.setattr(transport.FixtureDiscoveryTransport, "download", _refused)

    started = client.post(f"/api/discovery/sources/{SOURCE_DIR}/resources/{quote(RESOURCE, safe='')}/acquire",
                          json={}, headers=_auth(ALICE_TOKEN))
    _check(started.status_code == 202, f"starting the download answered {started.status_code}")
    _check(len(created) == 1, "the download made no job")
    job = created[0]

    _assert_value_holds_none("the download's job", job.to_row())
    answer = client.get(f"/api/discovery/jobs/{job.job_id}", headers=_auth(ALICE_TOKEN))
    _assert_value_holds_none("the job route's answer", answer.get_json())
    _assert_files_hold_none("the state folder", tmp_path / ".curio")
    _assert_log_holds_none(caplog)

    # What the checks read was a failed download's: the transport was asked for the file.
    _check(bool(asked), "the transport was never asked for the file")
    _check(bool(job.to_row().get("error")), "the download's job says no error")


# ---------------------------------------------------------------------------
# 3. An editor's streamed turn
# ---------------------------------------------------------------------------


def test_an_editors_streamed_turn_keeps_no_saved_key_anywhere_it_is_told(
    app, client, people, scripted, tmp_path, monkeypatch, caplog,
):
    """bob asks the Node Builder of alice's dataflow twice while alice's tab
    is in its room. The model's first reply holds every saved key once, two
    of them across the cuts of its deltas, and the conversation's title is
    alice's Node code key; its second call fails, its error naming the key
    of alice's model and her Node code key. No key stands in an event either
    follow or her tab is told, in their deltas joined, in a message the model
    is sent, in what the agents' routes answer, in a file under the state
    folder or in the log."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider
    from utk_curio.backend.app.agents.repositories import sessions
    from utk_curio.backend.app.projects.services import _user_dir_key

    caplog.set_level(logging.DEBUG)
    reply = _across_the_thirds()
    _check([name for name, _reading in _held(reply)] == [name for name, _value in CANARIES],
           "the reply does not hold the four keys")
    _check(all(CANARY_40 not in piece and CANARY_20 not in piece for piece in _thirds(reply)),
           "a cut at the reply's thirds leaves CANARY_40 or CANARY_20 whole")
    refused = f"the endpoint refused {CANARY_LLM} for a call that read {CANARY_40}"

    project_id, att = _node_builder_on_the_sum(client, people)
    # An ask through /turns runs streamed (turn_jobs.ask's default): the
    # model's text reaches the turn, the follow and the room as deltas.
    _in_thirds(monkeypatch)
    testing_provider.push_replies({"text": reply, "hold": "keys"}, {"error": refused, "status": 401},
                                  attachment=att)
    # The conversation's title, asked once the first exchange is kept.
    testing_provider.push_reply(CANARY_40)
    tab = _tab(app, project_id, ALICE_TOKEN)
    try:
        first, first_answer = _ask(client, BOB_TOKEN, project_id, att, "What do the saved keys say?")
        _check(_waits_on("keys"), "the model's first call never waited on its hold")
        followed = _follow(client, BOB_TOKEN, project_id, att, first)
        testing_provider.release("keys")
        first_said = _envelopes(followed.get_data(as_text=True))
        second, second_answer = _ask(client, BOB_TOKEN, project_id, att, "Once more, please.")
        second_said = _envelopes(_follow(client, BOB_TOKEN, project_id, att, second).get_data(as_text=True))
        told = tab.get_received(namespace=NAMESPACE)
    finally:
        tab.disconnect(namespace=NAMESPACE)

    for which, said in (("first", first_said), ("second", second_said)):
        _check(bool(said), f"the follow of the {which} ask said nothing")
        ending = _ending(said)
        _assert_value_holds_none(f"the {which} ask's {ending.get('event')} event", ending)
        for envelope in said:
            _assert_value_holds_none(
                f"the {which} ask's follow, event {envelope.get('seq')} ({envelope.get('event')})", envelope)
        _assert_holds_none(f"the {which} ask's deltas, joined", _joined_deltas(said))
    for at, event in enumerate(told):
        _assert_value_holds_none(f"alice's tab, event {at} ({event.get('name')})", event.get("args"))
    for which, ask_id in (("first", first), ("second", second)):
        heard = [args[0] for args in (event.get("args") or [] for event in told if event.get("name") == "agent_turn")
                 if args and isinstance(args[0], dict) and args[0].get("askId") == ask_id]
        _assert_holds_none(f"alice's tab, the {which} ask's deltas, joined", _joined_deltas(heard))
    _assert_calls_hold_none("the model")
    _assert_value_holds_none("the first ask's answer", first_answer)
    _assert_value_holds_none("the second ask's answer", second_answer)
    for who, token in (("alice", ALICE_TOKEN), ("bob", BOB_TOKEN)):
        listing = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(token))
        _assert_value_holds_none(f"the chats' listing {who} reads", listing.get_json())
        session = client.get(f"/api/agents/projects/{project_id}/attachments/{att}/session", headers=_auth(token))
        _assert_value_holds_none(f"the chat {who} reads", session.get_json())
    _assert_files_hold_none("the state folder", tmp_path / ".curio")
    _assert_log_holds_none(caplog)

    # What the checks read was the first reply's, kept with canary-alice's mark in place of the key.
    chats = _files(sessions.sessions_dir(_user_dir_key(people.alice), project_id))
    _check(any(_reads(text, MARK) for _path, text in chats), "the chat's files show no mark of canary-alice")


# ---------------------------------------------------------------------------
# 4. A delegation's reply and a Dataset Finder's mission
# ---------------------------------------------------------------------------

#: The intents the Dataflow Builder's delegations name, which answer them.
FIND = "find-keyed-readings"
SUGGEST = "suggest-keyed-step"


def test_a_delegate_reply_and_a_finder_mission_keep_no_saved_key(
    app, client, people, scripted, tmp_path, monkeypatch, caplog,
):
    """alice's Dataflow Builder asks the Dataset Finder for a source, its
    mission naming her Node code key, and the Finder answers naming bob's;
    then it asks for a next step, whose reply names hers. No key stands in a
    message any model is sent, a chat's file, the stream, what the agents'
    routes answer or the log."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider
    from utk_curio.backend.app.agents.repositories import sessions
    from utk_curio.backend.app.discovery.infrastructure import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    caplog.set_level(logging.DEBUG)
    # No Discovery source to search: the Finder's search asks no portal.
    nowhere = tmp_path / "no-sources"
    nowhere.mkdir()
    monkeypatch.setenv(storage.ENV_ROOT, str(nowhere))
    mission = f"find the readings the {CANARY_40} key opens for the loader"
    found = f"No source yet. The portal I asked answered for {CANARY_20} alone."
    suggested = f"Add a chart of what {CANARY_40} reads."
    _check([name for name, _reading in _held(mission + found)] == ["CANARY_40", "CANARY_20"],
           "the mission and the Finder's reply do not hold the two keys")

    project_id = _dataflow(client, people, [
        {"id": "load", "type": DL, "title": "Load readings", "goal": "load the tract readings", "content": "",
         "x": 0, "y": 0},
    ])
    # The agents the Dataflow Builder needs come first.
    _install(client, project_id, DF, NB, DFB)
    att = _attach(client, project_id, DFB, {"kind": "canvas"})
    testing_provider.route_by_intent({FIND: found, SUGGEST: suggested})
    testing_provider.push_replies(
        _fenced({"delegateRequest": {"capability": "dataset.discover",
                                     "inputs": {"intent": FIND, "mission": mission, "nodeId": "load"}}}),
        _fenced({"delegateRequest": {"capability": "workflow.suggest", "inputs": {"intent": SUGGEST}}}),
        "Both helpers answered.",
        attachment=att,
    )
    testing_provider.push_reply("Helpers")
    streamed = client.post(f"/api/agents/projects/{project_id}/attachments/{att}/run/stream",
                           json={"message": "Find a source for the loader, then suggest a step."},
                           headers=_auth(ALICE_TOKEN))
    _check(streamed.status_code == 200, f"asking the Dataflow Builder answered {streamed.status_code}")
    events = _sse(streamed.get_data(as_text=True))

    _assert_calls_hold_none("a model")
    for path, text in _files(sessions.sessions_dir(_user_dir_key(people.alice), project_id)):
        _assert_holds_none(f"the chat file {path}", text)
    for at, (name, data) in enumerate(events):
        _assert_value_holds_none(f"the stream, event {at} ({name})", data)
    _assert_holds_none("the stream's deltas, joined", "".join(
        str(data.get("text") or "") if isinstance(data, dict) else str(data or "")
        for name, data in events if name == "delta"))
    listing = client.get(f"/api/agents/projects/{project_id}/attachments", headers=_auth(ALICE_TOKEN)).get_json()
    _assert_value_holds_none("the chats' listing", listing)
    for card in (listing or {}).get("attachments") or []:
        chat = client.get(f"/api/agents/projects/{project_id}/attachments/{card.get('attachmentId')}/session",
                          headers=_auth(ALICE_TOKEN))
        _assert_value_holds_none(f"the chat of {card.get('coord') or card.get('attachmentId')}", chat.get_json())
    _assert_log_holds_none(caplog)

    # What the checks read was of two delegations: the Finder was handed its
    # mission with canary-alice's mark in place of the key, and a helper was
    # asked for a next step.
    lasts = [str(messages[-1].get("content") or "") for messages in testing_provider.captured()
             if messages and isinstance(messages[-1], dict)]
    finder = [text for text in lasts if "[delegated task from" in text and FIND in text]
    _check(bool(finder), "the Dataset Finder was never asked for a source")
    _check(any("[delegated task from" in text and SUGGEST in text for text in lasts),
           "no helper was asked for a next step")
    _check(any(_reads(text, MARK) for text in finder), "the Finder's mission shows no mark of canary-alice")


# ---------------------------------------------------------------------------
# 5. A Solve that fails
# ---------------------------------------------------------------------------


def _keyed_loader(dataset_id: str, attempt: int = 0) -> str:
    """A loader's code that reads *dataset_id* and names alice's key, as
    written on try *attempt*."""
    lines = [
        "import pandas as pd",
        f'token = curio_secret("{ALICE_KEY_NAME}")',
        f'dataset_path = curio_data_path("{dataset_id}")',
        "df = pd.read_csv(dataset_path)",
        "return df",
    ]
    if attempt:
        lines.insert(0, f"# try {attempt}")
    return "\n".join(lines)


def test_a_failed_solve_keeps_no_saved_key_in_what_it_keeps_or_carries(
    app, client, people, scripted, monkeypatch, caplog,
):
    """alice solves a loader that names her key, and every run of it fails,
    its error holding her key whole, across where a kept text is cut, within
    a JSON string and a Python literal, and bob's key whole. No key stands in
    a message the model is sent, the Solve's stream, its job's replay, the
    chat's files, the runtime journal or the log, and the chat's files and
    the journal hold no twelve characters in a row of hers."""
    import requests

    from utk_curio.backend.app.agents.infrastructure import agent_jobs, testing_provider
    from utk_curio.backend.app.agents.repositories import sessions
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    caplog.set_level(logging.DEBUG)
    said = _with_cuts(["Traceback (most recent call last):", *_forms(CANARY_40, quoted=False), CANARY_20])
    _check([name for name, _reading in _held(said)] == ["CANARY_40", "CANARY_20"],
           "what the runs say does not hold the two keys")
    _check(_across_the_cuts(said), "CANARY_40 does not stand across each cut of what the runs say")

    user_key = _user_dir_key(people.alice)
    dataset_id = install_imported_file(user_key, b"a,b\n1,2\n", "heat.csv", "csv").manifest.id
    project_id = _dataflow(client, people, [
        {"id": "n1", "type": DL, "goal": "load the heat data", "content": _keyed_loader(dataset_id), "x": 0, "y": 0},
    ])
    # The heat data joins the dataflow, so the Solve's runs of its loader run.
    listed = client.post(f"/api/dataflows/{project_id}/datasets/install", json={"datasetId": dataset_id},
                         headers=_auth(ALICE_TOKEN))
    _check(listed.status_code == 200, f"adding the heat data to alice's dataflow answered {listed.status_code}")
    _install(client, project_id, NB)
    att = _attach(client, project_id, NB, {"kind": "node", "targetId": "n1"})
    # Each correction the model writes: three tries a pass, two passes, and to spare.
    testing_provider.push_replies(*(_keyed_loader(dataset_id, attempt) for attempt in range(1, 9)))
    post = requests.post
    ran: list = []

    def _sandbox(url, *args, **kwargs):
        if not str(url).endswith("/exec"):
            return post(url, *args, **kwargs)
        ran.append(kwargs.get("json") or {})
        return _Reply({"stdout": [], "stderr": said, "output": {"path": "", "dataType": "str"}})

    monkeypatch.setattr(requests, "post", _sandbox)

    solved = client.post(f"/api/agents/projects/{project_id}/attachments/{att}/solve-node",
                         json={"nodeId": "n1"}, headers=_auth(ALICE_TOKEN))
    _check(solved.status_code == 200, f"the Solve answered {solved.status_code}")
    events = _sse(solved.get_data(as_text=True))

    _assert_calls_hold_none("the model")
    for at, (name, data) in enumerate(events):
        _assert_value_holds_none(f"the Solve's stream, event {at} ({name})", data)
    job = agent_jobs.latest_job(user_key, project_id, att)
    _check(job is not None, "the Solve left no job to replay")
    for at, item in enumerate(agent_jobs.subscribe(job)):
        _assert_value_holds_none(f"the Solve's replay, item {at}", item)
    chats = _files(sessions.sessions_dir(user_key, project_id))
    for path, text in chats:
        _assert_holds_none(f"the chat file {path}", text)
    journal = _files(projects_storage.project_dir(user_key, project_id) / "runtime")
    for path, text in journal:
        _assert_holds_none(f"the journal's file {path}", text)
    _assert_log_holds_none(caplog)
    for path, text in chats:
        _assert_no_part_of(f"the chat file {path}", text, "CANARY_40", CANARY_40)
    for path, text in journal:
        _assert_no_part_of(f"the journal's file {path}", text, "CANARY_40", CANARY_40)

    # What the checks read was of runs handed alice's key, which the journal
    # recorded, and of corrections the model was asked for.
    handed = any((body.get("secrets") or {}).get(ALICE_KEY_NAME) == CANARY_40 for body in ran)
    _check(handed, f"no run of the Solve was handed canary-alice ({len(ran)} runs; the Solve said "
                   f"{', '.join(name for name, _data in events) or 'nothing'})")
    _check(bool(journal), "the journal recorded no run of the Solve")
    _check(bool(testing_provider.captured()), "the Solve never asked the model for a correction")


# ---------------------------------------------------------------------------
# 6. An editor's guesses (passes before and after any change: a guard)
# ---------------------------------------------------------------------------


def test_an_editors_guesses_of_a_saved_key_come_back_as_typed(app, client, people, scripted):
    """bob asks three times, each ask holding a longer start of alice's Node
    code key, and each reply says it back. Each start stands as he typed it,
    with no key's mark, in the chat's files, the messages the model is sent
    and the follow of its ask: a part of a key is no key."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider
    from utk_curio.backend.app.agents.repositories import sessions
    from utk_curio.backend.app.projects.services import _user_dir_key

    guesses = [CANARY_40[:8], CANARY_40[:20], CANARY_40[:39]]
    asked = [f"Is my key {guess} (try {k})?" for k, guess in enumerate(guesses, 1)]
    echoed = [f"You typed {guess} (try {k})." for k, guess in enumerate(guesses, 1)]
    _check(not _held("\n".join(asked + echoed)), "a guess holds a whole key")

    project_id, att = _node_builder_on_the_sum(client, people)
    testing_provider.push_replies(*echoed, attachment=att)
    testing_provider.push_reply("Guesses")
    follows = []
    for message in asked:
        ask_id, _answer = _ask(client, BOB_TOKEN, project_id, att, message)
        follows.append(_follow(client, BOB_TOKEN, project_id, att, ask_id).get_data(as_text=True))

    kept = "\n".join(text for _path, text in _files(sessions.sessions_dir(_user_dir_key(people.alice), project_id)))
    shown = "\n".join(text for messages in testing_provider.captured() for text in _strings(messages))
    # A follow says the reply in deltas: its text and its deltas joined.
    heard = [followed + "\n" + _joined_deltas(_envelopes(followed)) for followed in follows]
    for k, (message, echo, said) in enumerate(zip(asked, echoed, heard), 1):
        _check(message in kept and echo in kept, f"the chat's files do not hold try {k} as typed")
        _check(message in shown, f"the model was not sent try {k} as typed")
        _check(message in said and echo in said, f"the follow of try {k} does not hold it as typed")
    for sink, text in (("the chat's files", kept), ("the model's messages", shown),
                       *((f"the follow of try {k}", said) for k, said in enumerate(heard, 1))):
        reading = _marked_in_place(text, ("Is my key ", "You typed "))
        _check(reading is None, f"{sink}: a key's mark stands in place of a guess in the {reading} reading")


# ---------------------------------------------------------------------------
# 7. A node whose code holds its owner's key, edited by an agent
# ---------------------------------------------------------------------------


def test_a_node_holding_a_saved_key_in_its_code_still_runs_after_an_agent_edits_it(
    app, client, people, scripted, monkeypatch,
):
    """alice's node holds her Node code key as written. She asks the Node
    Builder on it to read the key by its name: the model reads the node and
    is shown the key's mark in its place, never the key, and writes
    ``curio_secret`` with the key's name; the change lands, and a play of the
    node is handed her key."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    held = f'TOKEN = "{CANARY_40}"\nreturn TOKEN'
    written = f'TOKEN = curio_secret("{ALICE_KEY_NAME}")\nreturn TOKEN'
    project_id = _dataflow(client, people, [
        {"id": "n1", "type": CA, "title": "Token", "goal": "Hand on the token", "content": held, "x": 0, "y": 0},
    ])
    _install(client, project_id, NB)
    att = _attach(client, project_id, NB, {"kind": "node", "targetId": "n1"})
    testing_provider.push_replies(
        _fenced({"toolRequest": {"tool": "node.read", "params": {"nodeId": "n1"}}}),
        _fenced({"toolRequest": {"tool": "node.content.write", "params": {"nodeId": "n1", "content": written}}}),
        "Written.",
        attachment=att,
    )
    testing_provider.push_reply("Token")
    asked = client.post(f"/api/agents/projects/{project_id}/attachments/{att}/run",
                        json={"message": "Read the token by its saved key's name."}, headers=_auth(ALICE_TOKEN))
    _check(asked.status_code == 200, f"asking the Node Builder answered {asked.status_code}")

    _assert_calls_hold_none("the Node Builder")
    shown = [text for messages in testing_provider.captured() for text in _strings(messages)]
    _check(any(MARK in text for text in shown),
           f"the Node Builder was not shown canary-alice's mark ({len(testing_provider.captured())} calls, "
           f"{'some' if any(MARK_OPEN in text for text in shown) else 'no'} key's mark among them)")

    # The dataflow as it is now: the doc every writer goes through.
    live = dataflow_docs.live(_user_dir_key(people.alice), project_id) or {}
    nodes = {node.get("id"): node for node in (live.get("dataflow") or {}).get("nodes") or []}
    content = str((nodes.get("n1") or {}).get("content") or "")
    _check(f'curio_secret("{ALICE_KEY_NAME}")' in content, "the agent's change to n1 did not land")

    played: list = []

    def _sandbox(method, path, **kwargs):
        played.append(json.loads(kwargs.get("data") or "{}"))
        return _Reply({"stdout": [], "stderr": "", "output": {"path": "", "dataType": "str"}})

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", _sandbox)
    answer = client.post("/processPythonCode", json={
        "code": _play_indent(content), "nodeType": "PYTHON_COMPUTATION", "nodeId": "n1", "dataflowId": project_id,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }, headers=_auth(ALICE_TOKEN))
    handed = any((body.get("secrets") or {}).get(ALICE_KEY_NAME) == CANARY_40 for body in played)
    _check(handed, "the play of n1 was not handed canary-alice")
    _check(answer.status_code == 200, f"the play of n1 answered {answer.status_code}")


# ---------------------------------------------------------------------------
# 8. A job whose first word is a log line
# ---------------------------------------------------------------------------


def test_a_job_whose_first_word_is_a_log_line_keeps_no_saved_key_in_it(app, client, people, caplog):
    """A job on alice's dataflow logs, before it tells anything, a line
    holding bob's key that names no dataflow: the line holds none, since the
    job's scope asks who the dataflow's members are as it opens, in the
    job's app, though the job's thread starts in none."""
    from utk_curio.backend.app.common.job_registry import JobRegistry
    from utk_curio.backend.app.projects.services import _user_dir_key

    caplog.set_level(logging.DEBUG)
    project_id = _dataflow(client, people, [], templates=False)
    registry = JobRegistry(name="key-sinks", kinds=("probe",), max_active_per_user=None, finished_ttl_seconds=60.0,
                           max_events=20, busy_message="busy", cap_message="at its cap")
    said = logging.getLogger("utk_curio.tests.key_sinks")

    def _events():
        said.warning("the probe saw %s", CANARY_20)
        yield "done", {}

    job = registry.start(user_key=_user_dir_key(people.alice), project_id=project_id, key="probe", kind="probe",
                         job_id=uuid.uuid4().hex, events=_events(), app_context=app.app_context)
    job.thread.join(WAIT_S)
    _check(not job.live, "the job did not end")
    _check(any(record.name == said.name for record in caplog.records), "the job's log line was not made")
    _assert_log_holds_none(caplog)


# ---------------------------------------------------------------------------
# 9. A page and the results of a search a run reads
# ---------------------------------------------------------------------------


def _web(monkeypatch, answer: str, content_type: str) -> None:
    """Every fetch a tool makes answered *answer*, through egress's own
    fetch, its policy and its scrub, with no socket."""
    from utk_curio.backend.app.agents.infrastructure import egress

    fetch = egress.fetch

    def _answer(method, url, trusted_host=None):
        return 200, {"Content-Type": content_type}, answer.encode(), None

    monkeypatch.setattr(egress, "fetch", lambda url, **kwargs: fetch(
        url, request_fn=_answer, resolver=lambda host: ["93.184.216.34"], **kwargs))


def test_a_page_a_run_fetches_holds_no_part_of_a_saved_key_where_the_tool_cuts_it(monkeypatch):
    """A page a run fetches (web.fetch) holds alice's key where the tool cuts
    the preview it hands the model: the preview holds no part of it, since
    the key is taken out of the page before any cut."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.common import sink_keys

    _web(monkeypatch, "w" * (tools._WEB_BODY_PREVIEW_MAX_CHARS - 25) + CANARY_40 + " and the rest.", "text/plain")
    with sink_keys.scope(also={ALICE_KEY_NAME: CANARY_40}):
        status, answer = tools._execute_web_fetch({"url": f"https://{KEY_HOST}/page"})
    _check(status == "ok", f"web.fetch answered {status}")
    _assert_no_part_of("web.fetch's answer", answer, "CANARY_40", CANARY_40)


def test_the_results_of_a_search_a_run_makes_hold_no_saved_key_and_are_read_as_they_came(monkeypatch):
    """A search a run makes (web.search) is answered one line of JSON: a
    result whose title holds bob's key where the tool cuts the title, and one
    whose snippet holds a short key of alice's once its escapes are read.
    The answer is read as it came, and the results the tool hands the model
    hold no part of bob's key, and the short key's mark in its place."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.common import sink_keys

    short = _canary(6060, 6)
    rows = [
        {"title": "t" * 146 + CANARY_20 + " more", "url": "https://example.org/a", "content": "first"},
        {"title": "Trees", "url": "https://example.org/b", "content": f"the notes\n{short} follow"},
    ]
    monkeypatch.setenv("CURIO_SEARCH_URL", f"https://{KEY_HOST}/search?q={{q}}")
    _web(monkeypatch, json.dumps({"results": rows}), "application/json")
    with sink_keys.scope(also={BOB_KEY_NAME: CANARY_20, "short": short}):
        status, answer = tools._execute_web_search({"q": "trees"})
    _check(status == "ok", f"web.search answered {status}")
    _assert_no_part_of("web.search's answer", answer, "CANARY_20", CANARY_20)
    snippet = json.loads(answer)["results"][1]["snippet"]
    _check(snippet == "the notes\n" + MARK_OPEN + "short" + chr(0xBB) + " follow",
           "the second result's snippet is not the answer's with the short key's mark in its place")


# ---------------------------------------------------------------------------
# 10. A reply while its turn waits
# ---------------------------------------------------------------------------

#: Where this Curio's own key is set: a Discovery Catalog key's default, as
#: an operator sets one.
OWN_VARIABLE = "CURIO_DEFAULT_KEY_SINKS_CANARY"
#: This Curio's own key, of two words, the same on every run.
OWN_WORDS = _canary(7070, 7) + "\n" + _canary(7171, 3)


def _paused(monkeypatch, cuts: tuple[int, ...]) -> tuple[threading.Event, threading.Event]:
    """The first text the model streams reaches the turn in pieces cut at
    *cuts*, and the model waits after the last of them until the test lets
    it go on: the event set once it waits, and the one that lets it go on."""
    from utk_curio.backend.app.agents.infrastructure import providers

    streamed = providers.stream_chat_turn
    waiting, go = threading.Event(), threading.Event()

    def paused(*args, **kwargs):
        events = streamed(*args, **kwargs)
        try:
            for event in events:
                if not isinstance(event, str) or waiting.is_set():
                    yield event
                    continue
                start = 0
                for end in cuts:
                    yield event[start:end]
                    start = end
                waiting.set()
                go.wait(WAIT_S)
                yield event[start:]
        finally:
            close = getattr(events, "close", None)
            if close is not None:
                close()

    monkeypatch.setattr(providers, "stream_chat_turn", paused)
    return waiting, go


def _told_of(told: list, ask_id: str) -> list[dict]:
    """The envelopes of the ask *ask_id* among the events a tab was told."""
    return [args[0] for args in (event.get("args") or [] for event in told if event.get("name") == "agent_turn")
            if args and isinstance(args[0], dict) and args[0].get("askId") == ask_id]


def test_a_waiting_turns_reply_so_far_holds_no_key_for_a_reload_or_another_tab(
    app, client, people, scripted, monkeypatch,
):
    """This Curio holds a key of its own. bob asks the Node Builder of
    alice's dataflow while alice's tab is in its room, and the model writes
    that key into its reply, then waits. While it waits, the reply so far
    that a reload reads (a chat read and a follow's view) and that alice's
    tab was told is the start of the reply as it is sent once it ends, the
    key's mark in its place; once it ends, each reads that whole reply."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider

    monkeypatch.setenv(OWN_VARIABLE, OWN_WORDS)
    reply = f"The key reads **{OWN_WORDS}** for now.\nThat is all."
    expected = reply.replace(OWN_WORDS, MARK_OPEN + "data-source-key" + chr(0xBB))
    first = reply.index("\n") + 1
    waiting, go = _paused(monkeypatch, (first, reply.index("\n", first) + 1))
    project_id, att = _node_builder_on_the_sum(client, people)
    testing_provider.push_replies(reply, attachment=att)
    session = f"/api/agents/projects/{project_id}/attachments/{att}/session"
    tab = _tab(app, project_id, ALICE_TOKEN)
    try:
        ask_id = _ask(client, BOB_TOKEN, project_id, att, "What does this Curio's key say?")[0]
        _check(waiting.wait(WAIT_S), "the model never waited in the middle of its reply")
        followed = _follow(client, BOB_TOKEN, project_id, att, ask_id)
        read = client.get(session, headers=_auth(ALICE_TOKEN))
        heard = _told_of(tab.get_received(namespace=NAMESPACE), ask_id)
        go.set()
        said = _envelopes(followed.get_data(as_text=True))
        later = _told_of(tab.get_received(namespace=NAMESPACE), ask_id)
    finally:
        go.set()
        tab.disconnect(namespace=NAMESPACE)

    _check(read.status_code == 200, f"a chat read while the turn waited answered {read.status_code}")
    running = [each for each in read.get_json().get("asks") or [] if each.get("askId") == ask_id]
    _check(len(running) == 1, "a chat read while the turn waited did not list its ask")
    _check(bool(said) and said[0].get("event") == "snapshot", "the follow did not begin with the ask as it stood")
    for view, so_far in (("a chat read", running[0].get("text")),
                         ("a follow's view", (said[0].get("data") or {}).get("text")),
                         ("alice's tab", _joined_deltas(heard))):
        _check(expected.startswith(str(so_far or "")),
               f"while the turn waited, {view} held what the reply is not sent as")
    turns = client.get(session, headers=_auth(ALICE_TOKEN)).get_json().get("turns") or []
    _check([turn.get("text") for turn in turns if turn.get("role") == "agent"] == [expected],
           "the chat does not keep the reply with the key's mark in its place")
    _check(_joined_deltas(said) == expected,
           "the follow's view and deltas, joined, are not the reply with the key's mark in its place")
    _check(_joined_deltas(heard + later) == expected,
           "alice's tab's deltas, joined, are not the reply with the key's mark in its place")


# ---------------------------------------------------------------------------
# 11. A reply around a tool call
# ---------------------------------------------------------------------------


def test_a_reply_told_around_a_tool_call_holds_no_saved_key_in_its_deltas_joined(app, client, people, scripted):
    """bob asks the Node Builder of alice's dataflow while alice's tab is in
    its room. The model calls its tools natively and writes its reply in two
    parts, a call of node.read between them, the reply holding alice's Node
    code key. What the follow and alice's tab are told of the reply, joined,
    is the reply with the key's mark in its place."""
    from utk_curio.backend.app.agents.infrastructure import testing_provider

    testing_provider.script_chat_capabilities(tools=True)
    half = len(CANARY_40) // 2
    project_id, att = _node_builder_on_the_sum(client, people)
    read_the_sum = {"name": "node.read", "arguments": {"nodeId": "sum"}}
    testing_provider.push_replies(
        {"text": "The key is " + CANARY_40[:half], "toolCalls": [read_the_sum]},
        CANARY_40[half:] + " and the rest.",
        attachment=att,
    )
    tab = _tab(app, project_id, ALICE_TOKEN)
    try:
        ask_id = _ask(client, BOB_TOKEN, project_id, att, "What does the key say?")[0]
        said = _envelopes(_follow(client, BOB_TOKEN, project_id, att, ask_id).get_data(as_text=True))
        heard = _told_of(tab.get_received(namespace=NAMESPACE), ask_id)
    finally:
        tab.disconnect(namespace=NAMESPACE)

    _check(any(envelope.get("event") == "tool_result" for envelope in heard), "alice's tab was told no tool's result")
    _check(_joined_deltas(heard).endswith(" and the rest."), "alice's tab was not told the model's second reply")
    _assert_holds_none("the follow's deltas, joined", _joined_deltas(said))
    _assert_holds_none("alice's tab's deltas, joined", _joined_deltas(heard))
    expected = "The key is " + MARK + " and the rest."
    _check(_joined_deltas(said) == expected,
           "the follow's view and deltas, joined, are not the reply with the key's mark in its place")
    _check(_joined_deltas(heard) == expected,
           "alice's tab's deltas, joined, are not the reply with the key's mark in its place")
