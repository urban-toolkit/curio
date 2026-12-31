"""A Dataflow Builder plan's Undo asks first when someone typed into the plan's nodes after it landed.

The plan's Undo (``proposals/plans.py``, ``_undo_plan``) takes the plan's
nodes away with everything in them. When one of those nodes still holds a line
a person typed into it since the plan landed, the Undo asks first: it answers
200 with the change still applied and the facts its question names (``typed``:
each such node, named as its header names it, with the people whose lines it
holds, by account and name), and changes nothing. A person's typed lines are
the lines their typing added, a version of the history or a typing still under
way, a Map Editor's edit among them: the lines of the code it left that the
code it found lacked, compared as text, blank lines left out, but for every
line the plan or an agent wrote into that node. So typing that an agent's code
or a code put back replaced since asks no more, typing an agent's code kept,
or a code put back brought back, asks again, and the plan's own code deleted
and put back by hand asks nothing. Called again with ``{"anyway": true}``, it
ends the typing still under way in the plan's nodes, each a version of its
own, and when the version on the canvas then does not hold the dataflow as it
is, it first keeps the dataflow as it is, a version at the log's end ("Kept
before the Undo"), so the version before the Undo holds what was typed; then it
takes the plan away as before. It reads the dataflow and asks holding the spec
lock alone, so the room's tabs go on meanwhile; then, holding the doc's lock,
it reads again when a tab changed the dataflow since, and ends the typing and
writes, so no tab's change comes between. An Undo of a change another Undo
undid while it waited is refused, as undone already. The change and its card
keep the facts, which the card's Undone line names. With no line of anyone's
typing in the plan's nodes, it asks nothing. A change outside the plan's nodes
still refuses it, with its reason, and never asks.

The Undo is a version of its own made from the one on the canvas, as every
other change is, named after the Undo ("Undid Dataflow Builder's change"):
its result is the dataflow now without what the plan wrote, not the version
before the plan, which it still names (``restores``). So the Provenance
drawer lists every version on one line, the plan's, then the typing, then
the Undo, and the version right above the Undo holds what was typed.

alice owns the dataflow and asks every Undo; ana is an editor she invited.
Each types through a tab of her own, a pycrdt doc syncing over a
Flask-SocketIO test client (``test_collaboration/_ydoc_client.py``), as the
canvas types into a node's code. A typing becomes a version of the history
once its typist leaves the node's editor, or after a pause; a typing "under
way" is one that has not yet. The app runs on a SQLite file, as on a server,
so a tab's change on a thread of its own and the Undo's request each use a
database connection of their own.

On main, where the Undo never asks, the three questions fail at their check
of the answer, and the Undo anyway fails at its check that the version before
the Undo holds the typing that was still under way: main ends no typing
before it takes the nodes away, so the version before its put-back is the
plan's own, and that typing never becomes a version. The Undo as a version
on top fails at its check of the Undo's parent: on main it is a put-back of
the version before the plan, which leaves the plan and the typing on a
branch the drawer folds. The other tests of the PR's first round are guards,
passing on main too.

The tests of its review round fail on the PR's head before that round
(3cc14d1efe), each at its own check. There an agent's change to a node's code
dropped everyone who typed before it, and a code put back was no change to who
typed: so a code put back that brought ana's typing back asked nothing, nor did
an agent's code that kept her line, and the plan's own code put back over her
typing, or a Map Editor's Undo of her edit, still asked, naming her. The version
before an Undo anyway was the last typing it ended, which can end before a
typing listed above it. And the Undo let go of the doc's lock between ending
the typing and its write, so a tab's typing landed between, in a node the Undo
took away, in no version.

The tests of its last round fail on the PR's head before that round
(f421db6d49), each at its own check. There the Undo read under the doc's lock,
so a tab's typing that came while it read waited for it, and the Undo took it
away unasked, in no version before it; a person's lines took in the plan's and
an agent's, so the plan's own code put back by hand asked, and so did an
agent's code that a Map Editor edit's span took in; and an Undo marked its
change undone only after it let go of the spec lock, so a second Undo anyway
that came meanwhile undid the plan again, a second version.
"""
from __future__ import annotations

import copy

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import (
    CA,
    DFB,
    _ask,
    _by_id,
    _person_writes,
    _plan_tail,
    _saved,
    _setup,
    _the_card,
    _undo,
)
from utk_curio.backend.tests.test_agents.test_agents_write_through_the_doc import _typed

ANA = "ana-token-undo-asks"
#: The agent whose code a plan's node can get after the plan landed, as Solve's.
NODE_BUILDER = "agent.curio.node-builder@1"
#: The code that agent writes.
AGENTS_CODE = "return 'the agent wrote it'\n"
#: The code a plan's Python Computation node starts with, where its template's
#: starter is a node's whole code: the plan's own code.
PLANS_CODE = "counts = input_0.groupby('street').size()\nreturn counts\n"
#: What alice's Undo of the plan is named in the history.
UNDID = "Undid Dataflow Builder's change"
#: How long the Undo, holding the doc, waits for a tab's change that reached
#: the server meanwhile: one that nothing holds back lands well within it.
MEANWHILE_S = 2.0
#: The longest any wait here takes before the test fails.
WAIT_S = 20.0


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app on a SQLite file (``_unit_fixtures.app_on_a_file``), so each
    thread gets a connection of its own, as on a server. The in-memory engine
    the other agent tests use hands every thread the same connection."""
    from utk_curio.backend.tests._unit_fixtures import app_on_a_file

    with app_on_a_file(tmp_path / "plan-undo.db") as application:
        yield application


@pytest.fixture(autouse=True)
def _rooms():
    from utk_curio.backend.app.collaboration import room_state

    room_state.reset_for_tests()
    yield
    room_state.reset_for_tests()


class _Clock:
    """The doc server's clock, which a test moves past a typing's pause."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def clock(monkeypatch):
    from utk_curio.backend.app.collaboration import dataflow_docs

    moved = _Clock()
    monkeypatch.setattr(dataflow_docs, "_clock", moved)
    return moved


def _landed(client, user, token, monkeypatch):
    """alice's dataflow, a loader feeding a sum, where the Dataflow Builder
    landed a plan of two new nodes, Parks and Count, and the connection
    between them, on an empty goal: the project, the attachment, the plan's
    card, the dataflow as it was before the plan, and the plan's node ids by
    title."""
    project, att = _setup(client, user, token, coord=DFB)
    before = _saved(client, token, project)
    plan = {
        "goal": "count the parks by street",
        "nodes": [{"ref": "parks", "nodeType": CA, "title": "Parks", "intent": "load the parks"},
                  {"ref": "count", "nodeType": CA, "title": "Count", "intent": "count the parks by street"}],
        "edges": [{"from": "parks", "to": "count"}],
    }
    body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
    card = _the_card(body)
    assert card["kind"] == "plan", card
    ids = {node.get("title"): node["id"] for node in _saved(client, token, project)["nodes"]
           if node["id"] not in {"load", "sum"}}
    assert set(ids) == {"Parks", "Count"}, ids
    return project, att, card, before, ids


def _ana(db, alice, project):
    """ana, invited by alice to edit *project*."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User, UserSession

    ana = User(username="ana", name="Ana", email="ana@test.com")
    db.session.add(ana)
    db.session.flush()
    db.session.add(UserSession(user_id=ana.id, token=ANA))
    db.session.commit()
    access.add_editor(alice, project, "ana")
    return ana


def _tab(app, token, project):
    from utk_curio.backend.tests.test_collaboration._ydoc_client import synced_tab

    return synced_tab(app, token, project)


def _types(tab, node_id: str, text: str, *, leaves: bool = True) -> None:
    """The tab's person types *text* into *node_id*'s code, in its editor;
    with *leaves*, they leave the editor after, which makes their typing a
    version of the history; else it stays under way."""
    tab.set_presence({"editing": node_id})
    tab.edit(_typed(node_id, text))
    if leaves:
        tab.set_presence({"editing": None})


def _code(flow: dict, node_id: str):
    return next((node.get("content") for node in flow.get("nodes") or [] if node.get("id") == node_id), None)


def _agent_writes(user, project, codes: dict) -> None:
    """The Node Builder writes the code of each node *codes* names, as its
    Solve does."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    spec = dataflow_docs.live(key, project)
    for node in spec["dataflow"]["nodes"]:
        if node.get("id") in codes:
            node["content"] = codes[node["id"]]
    dataflow_docs.write(key, project, spec, dataflow_docs.by_agent(NODE_BUILDER, key, "solve"))


def _code_put_back(client, token, project, node_id: str, *, held: str, code: str, label: str) -> None:
    """*code* put back in *node_id*, which holds *held*, as node Provenance
    puts an entry's code back and a Map Editor's Undo walks the node's
    entries; an agent's card's Undo puts the code before its change back the
    same way (``history.write_code``)."""
    put = client.post(f"/api/projects/{project}/history/nodes/{node_id}/code", headers=_auth(token),
                      json={"from": held, "code": code, "label": label})
    assert put.status_code == 200, put.get_json()


def _starters_are_code(user) -> None:
    """These tests' builtin package (``TestNodeCreate``'s, which ``_setup``
    writes), its Python Computation's starter now a node's whole code
    (``starterIsContent``): a plan's last write gives each node of it
    :data:`PLANS_CODE`, the plan's own code."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_agents.test_routes_proposals import TestNodeCreate

    key = _user_dir_key(user)
    sources = user_packages_dir(key) / "curio.builtin@1" / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "python-computation.py").write_text(PLANS_CODE, encoding="utf-8")
    TestNodeCreate()._write_builtin_package(key, templates=[{
        "id": "python-computation", "label": "Python Computation",
        "category": "computation", "engine": "python", "editor": "code",
        "description": "Run python analysis code.",
        "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "[1,n]"}],
        "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
        "source": "sources/python-computation.py",
        "starterIsContent": True,
    }])


def _landed_with_its_own_code(client, user, token, monkeypatch):
    """:func:`_landed`'s plan of Parks and Count, where the template's
    starter is a node's whole code (:func:`_starters_are_code`): the plan's
    last write gives both nodes :data:`PLANS_CODE`. The project, the
    attachment, the plan's card, and the plan's node ids by title."""
    project, att = _setup(client, user, token, coord=DFB)
    _starters_are_code(user)
    plan = {
        "goal": "count the parks by street",
        "nodes": [{"ref": "parks", "nodeType": CA, "title": "Parks", "intent": "load the parks"},
                  {"ref": "count", "nodeType": CA, "title": "Count", "intent": "count the parks by street"}],
        "edges": [{"from": "parks", "to": "count"}],
    }
    body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
    card = _the_card(body)
    assert card["kind"] == "plan", card
    ids = {node.get("title"): node["id"] for node in _saved(client, token, project)["nodes"]
           if node["id"] not in {"load", "sum"}}
    assert set(ids) == {"Parks", "Count"}, ids
    return project, att, card, ids


def _replaced(node_id: str, text: str):
    """A tab's change that replaces *node_id*'s whole code with *text*, as a
    select-all and a paste do."""

    def change(doc):
        from pycrdt import Map, Text

        node = doc.get("nodes", type=Map)[node_id]
        content = node["content"] if "content" in node else None
        if isinstance(content, Text):
            del content[0:len(str(content).encode("utf-8"))]
            if text:
                content.insert(0, text)
        else:
            node["content"] = Text(text)

    return change


def _replaces(tab, node_id: str, text: str) -> None:
    """The tab's person replaces *node_id*'s code with *text* in its editor,
    then leaves it: a typing of theirs, a version of the history."""
    tab.set_presence({"editing": node_id})
    tab.edit(_replaced(node_id, text))
    tab.set_presence({"editing": None})


def _deletes(tab, node_id: str, renumbered: dict) -> None:
    """The tab's person deletes *node_id*, as the canvas writes a delete: in
    one change, it goes with its connections, and each node *renumbered*
    names holds that code, its inputs renumbered."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        was = doc_mapping.doc_to_dataflow(doc)
        now = copy.deepcopy(was)
        now["nodes"] = [node for node in now["nodes"] if node["id"] != node_id]
        now["edges"] = [edge for edge in now["edges"] if node_id not in (edge["source"], edge["target"])]
        for node in now["nodes"]:
            if node["id"] in renumbered:
                node["content"] = renumbered[node["id"]]
        assert doc_mapping.apply_dataflow(doc, was, now) == [], "the doc kept code the delete renumbered"

    acks = tab.edit(change)
    assert all(ack["ok"] for ack in acks), acks


def _erased(node_id: str, text: str):
    """A tab's change that deletes the first *text* in *node_id*'s code."""

    def change(doc):
        from pycrdt import Map

        content = doc.get("nodes", type=Map)[node_id]["content"]
        at = str(content).index(text)
        start = len(str(content)[:at].encode("utf-8"))
        del content[start:start + len(text.encode("utf-8"))]

    return change


def _types_while_the_undo_reads(monkeypatch, tab, node_id: str, text: str) -> dict:
    """While the next Undo reads who typed, its first read, *tab*'s person
    types *text* into *node_id*: the tab's change comes on a thread of its
    own, as a socket's message does, and the Undo waits up to
    :data:`MEANWHILE_S` for its answer before it goes on. What happened: the
    thread, the change's acks or what it raised, and whether it landed then
    (``landed``)."""
    import threading

    from utk_curio.backend.app.collaboration import history

    typed_since = history.typed_since
    meanwhile: dict = {}

    def reads_meanwhile(*args, **kwargs):
        read = typed_since(*args, **kwargs)
        if "thread" not in meanwhile:
            def send():
                try:
                    meanwhile["acks"] = tab.edit(_typed(node_id, text))
                except Exception as exc:  # noqa: BLE001 - reported by the test, never lost in a thread
                    meanwhile["acks"] = exc

            thread = meanwhile["thread"] = threading.Thread(target=send, name="types-meanwhile", daemon=True)
            thread.start()
            thread.join(MEANWHILE_S)
            meanwhile["landed"] = not thread.is_alive()
        return read

    monkeypatch.setattr(history, "typed_since", reads_meanwhile)
    return meanwhile


def _asks(client, token, project, att, change_id, *, anyway: bool = False):
    url = f"/api/agents/projects/{project}/attachments/{att}/changes/{change_id}/undo"
    return client.post(url, headers=_auth(token), json={"anyway": True} if anyway else {})


def _card_in_the_chat(client, token, project, att, change_id) -> dict:
    read = client.get(f"/api/agents/projects/{project}/attachments/{att}/session", headers=_auth(token))
    assert read.status_code == 200, read.get_data(as_text=True)
    cards = [part for turn in read.get_json()["turns"] for part in turn.get("content") or []
             if part.get("type") == "change" and part.get("changeId") == change_id]
    assert len(cards) == 1, cards
    return cards[0]


def _versions(client, token, project) -> list[dict]:
    """The dataflow's versions as the Provenance drawer reads them."""
    listed = client.get(f"/api/projects/{project}/history", headers=_auth(token))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return listed.get_json()["versions"]


def _as_it_is(user, project) -> tuple:
    """The file, the doc's state and its log's end, and the history's points."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    dataflow_docs.flush(project)
    with dataflow_docs._held(project, key) as entry:
        doc = (entry.doc.get_state(), dataflow_docs.log_end(entry))
    return storage.read_spec_file(key, project), doc, history.points(key, project)


def _asked_and_nothing_changed(client, user, token, project, att, card, asked) -> dict:
    """The Undo *asked* answered with its question and changed nothing: the
    change and its card are still applied, and the file, the doc and the
    history are as they were. The question's facts."""
    assert asked.status_code == 200, asked.get_json()
    answer = asked.get_json()
    assert answer.get("status") == "applied", f"the Undo did not ask first: {answer}"
    assert answer.get("typed"), f"the Undo asked without naming who typed where: {answer}"
    assert not answer.get("canvas"), answer
    assert _card_in_the_chat(client, token, project, att, card["changeId"])["status"] == "applied"
    return answer["typed"]


def test_undo_asks_first_when_someone_else_typed_into_a_plan_node(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Count after the plan landed: alice's Undo asks first,
    naming Count and ana, and changes nothing. On main it took the plan away
    with what ana typed."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Count"], "# ana's count\n")
    held = _as_it_is(alice, project)

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]
    assert _as_it_is(alice, project) == held
    flow = _saved(client, token, project)
    assert _code(flow, ids["Count"]).startswith("# ana's count\n")


def test_undo_asks_first_naming_everyone_who_typed_the_asker_among_them(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Count, alice into Parks, her typing still under way,
    then ana into Parks too: the question names Parks first, as the plan
    does, with alice and ana in the order they first typed there, then Count
    with ana. Asking ends no typing: alice's is still under way after it."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    alices_tab, anas_tab = _tab(app, token, project), _tab(app, ANA, project)
    _types(anas_tab, ids["Count"], "# ana's count\n")
    _types(alices_tab, ids["Parks"], "# alice's parks\n", leaves=False)
    anas_tab.pump()
    _types(anas_tab, ids["Parks"], "# ana's parks\n")
    held = _as_it_is(alice, project)

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    alice_by, ana_by = {"account": str(alice.id), "name": "Alice"}, {"account": str(ana.id), "name": "Ana"}
    assert typed == [
        {"nodeId": ids["Parks"], "name": "Parks", "by": [alice_by, ana_by]},
        {"nodeId": ids["Count"], "name": "Count", "by": [ana_by]},
    ]
    assert _as_it_is(alice, project) == held
    points = history.points(_user_dir_key(alice), project)
    assert not [p for p in points if p.get("kind") == "typing" and (p.get("by") or {}).get("name") == "Alice"], (
        "asking ended alice's typing")


def test_undo_asks_first_when_only_the_asker_typed(app, client, db, user_and_token, tmp_curio, monkeypatch):
    """alice typed into Count herself: her own Undo asks first too, naming
    Count and her."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    _types(_tab(app, token, project), ids["Count"], "# my count\n")
    held = _as_it_is(alice, project)

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(alice.id), "name": "Alice"}]}]
    assert _as_it_is(alice, project) == held


def test_undo_asks_first_when_a_delete_renumbered_the_line_someone_typed(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed a line into Count that names its input, then deleted Parks,
    which fed it: the delete renumbered the input in her line, so Count holds
    it as the delete wrote it, not as she typed it. It is hers all the same,
    and alice's Undo of the plan asks first, naming Count and ana."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    _types(anas_tab, ids["Count"], "parks = [!! input_0 !!]\n")
    held = _code(anas_tab.dataflow(), ids["Count"])
    _deletes(anas_tab, ids["Parks"], {ids["Count"]: held.replace("input_0", "input_?")})
    held = _as_it_is(alice, project)

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]
    assert _as_it_is(alice, project) == held
    flow = _saved(client, token, project)
    assert _code(flow, ids["Count"]).startswith("parks = [!! input_? !!]\n")
    assert ids["Parks"] not in _by_id(flow)


def test_undo_anyway_takes_the_plan_away_and_the_version_before_it_holds_what_was_typed(
    app, client, db, user_and_token, tmp_curio, monkeypatch, clock,
):
    """ana typed into Parks and left its editor; alice typed into Count, her
    typing still under way. Undo anyway takes the plan away and empties the
    goal it set, as an Undo with nothing typed does. The Provenance drawer's
    list then ends with alice's Undo, and the version listed before it holds
    what both typed: the Undo ended alice's typing first, a version of its
    own. No version of that typing comes after the Undo, once her pause is
    over. The answer, the change and its card in the chat keep who typed
    where. On main the version before the Undo was ana's, and alice's typing
    never became a version."""
    from utk_curio.backend.app.agents.application import attachments
    from utk_curio.backend.app.collaboration import dataflow_docs, history
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, token = user_and_token
    key = _user_dir_key(alice)
    project, att, card, before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    alices_tab, anas_tab = _tab(app, token, project), _tab(app, ANA, project)
    _types(anas_tab, ids["Parks"], "# ana's parks\n")
    alices_tab.pump()
    _types(alices_tab, ids["Count"], "# alice's count\n", leaves=False)

    undone = _asks(client, token, project, att, card["changeId"], anyway=True)

    assert undone.status_code == 200, undone.get_json()
    answer = undone.get_json()
    assert answer["status"] == "undone", answer
    flow = _saved(client, token, project)
    assert _by_id(flow) == _by_id(before)
    assert flow["edges"] == before["edges"]
    assert flow.get("task", "") == ""
    versions = _versions(client, token, project)
    undo, last = versions[-1], versions[-2]
    assert undo["by"]["name"] == "Alice", versions[-3:]
    kept = history.dataflow_at(key, project, last["id"])
    typed_there = {title: (_code(kept, node_id) or "") for title, node_id in ids.items()}
    assert typed_there["Parks"].startswith("# ana's parks\n") and typed_there["Count"].startswith("# alice's count\n"), (
        f"the version before the Undo, {last.get('kind')} {last.get('what')!r} by "
        f"{(last.get('by') or {}).get('name')}, does not hold what was typed: {typed_there}")
    assert (last["kind"], last["what"]) == ("typing", "Alice edited"), last
    # Her pause over, and her editor left, no version of her typing comes after the Undo.
    clock.now += history.TYPING_PAUSE_S + 1
    dataflow_docs.flush_due(clock.now)
    alices_tab.set_presence({"editing": None})
    assert _versions(client, token, project)[-1]["id"] == undo["id"]
    alice_by, ana_by = {"account": str(alice.id), "name": "Alice"}, {"account": str(ana.id), "name": "Ana"}
    typed = [
        {"nodeId": ids["Parks"], "name": "Parks", "by": [ana_by]},
        {"nodeId": ids["Count"], "name": "Count", "by": [alice_by]},
    ]
    assert answer.get("typed") == typed, answer
    shown = _card_in_the_chat(client, token, project, att, card["changeId"])
    assert (shown["status"], shown.get("typed")) == ("undone", typed), shown
    record = attachments.get_attachment(dataflow_docs.live(key, project), att)
    [change] = [c for c in record.get("changes") or [] if c.get("changeId") == card["changeId"]]
    assert (change["status"], change.get("typed")) == ("undone", typed), change


def test_a_plans_undo_is_a_version_on_top_of_the_one_before_it_named_after_the_undo(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Parks and left its editor, then alice undid the plan
    anyway. Her Undo is a version made from the one on the canvas, ana's
    typing, as any other change is: so the history is one line, which the
    Provenance drawer lists with no branch folded, the plan, then the typing,
    then the Undo. It is named after what it did, "Undid Dataflow Builder's
    change", since what it leaves is the dataflow as it was without what the
    plan wrote, not the version before the plan, which it still names
    (``restores``). On main it was a put-back of the version before the plan,
    made from that version, which left the plan and the typing on a branch."""
    alice, token = user_and_token
    project, att, card, before, ids = _landed(client, alice, token, monkeypatch)
    _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Parks"], "# ana's parks\n")

    undone = _asks(client, token, project, att, card["changeId"], anyway=True)

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", undone.get_json()
    assert _by_id(_saved(client, token, project)) == _by_id(before)
    listed = client.get(f"/api/projects/{project}/history", headers=_auth(token)).get_json()
    versions = listed["versions"]
    plan, typing, undo = versions[-3], versions[-2], versions[-1]
    assert (typing["kind"], typing["what"]) == ("typing", "Ana edited"), versions[-3:]
    assert listed["head"] == undo["id"], listed["head"]
    assert undo.get("parent") == typing["id"], (
        f"the Undo was made from {undo.get('parent')}, not from the version on the canvas, ana's typing "
        f"{typing['id']}: {versions[-4:]}")
    # One line from the first version to the Undo: no version left on a branch.
    by_id = {version["id"]: version for version in versions}
    line, at = [], listed["head"]
    while at is not None and at not in line:
        line.append(at)
        at = (by_id.get(at) or {}).get("parent")
    assert line[::-1] == [version["id"] for version in versions], (line[::-1], versions)
    assert (undo["kind"], undo["what"], undo["by"]["name"]) == ("graph", "Undid Dataflow Builder's change", "Alice"), undo
    assert undo.get("restores") == plan.get("parent"), (undo, plan)


def test_undo_asks_nothing_when_nobody_typed_into_the_plans_nodes(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """A guard. An agent wrote Count's code, as Solve does, and ana's typing
    in Parks was replaced by an agent's code after it: nothing anyone typed
    is in the plan's nodes, so the Undo asks nothing and takes the plan away
    at once."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, token = user_and_token
    key = _user_dir_key(alice)
    project, att, card, before, ids = _landed(client, alice, token, monkeypatch)
    _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Parks"], "# ana's parks\n")

    def agents_code(flow):
        for node in flow["nodes"]:
            if node.get("id") in (ids["Parks"], ids["Count"]):
                node["content"] = "return 'the agent wrote it'"

    spec = dataflow_docs.live(key, project)
    agents_code(spec["dataflow"])
    dataflow_docs.write(key, project, spec, dataflow_docs.by_agent(NODE_BUILDER, key, "solve"))
    assert _code(_saved(client, token, project), ids["Parks"]) == "return 'the agent wrote it'"

    undone = _undo(client, token, project, att, card["changeId"])

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", undone.get_json()
    assert not undone.get_json().get("typed"), undone.get_json()
    flow = _saved(client, token, project)
    assert _by_id(flow) == _by_id(before)
    assert flow["edges"] == before["edges"]


@pytest.mark.parametrize("anyway", [False, True], ids=["asked", "anyway"])
def test_a_change_outside_the_plan_still_refuses_its_undo_when_its_nodes_were_typed_into(
    app, client, db, user_and_token, tmp_curio, monkeypatch, anyway,
):
    """A guard. alice typed into Count, and the sum, outside the plan, changed
    after it: the Undo is refused with its reason, as on main, never asked,
    and nothing changes, the flag to undo anyway or not."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    _types(_tab(app, token, project), ids["Count"], "# my count\n")

    def changed(flow):
        for node in flow["nodes"]:
            if node.get("id") == "sum":
                node["content"] = "return input_0.max()  # after the plan"

    _person_writes(alice, project, changed)
    held = _as_it_is(alice, project)

    refused = _asks(client, token, project, att, card["changeId"], anyway=anyway)

    assert refused.status_code == 409, refused.get_json()
    assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
    assert "typed" not in refused.get_json()
    assert _as_it_is(alice, project) == held
    assert _card_in_the_chat(client, token, project, att, card["changeId"])["status"] == "applied"


def test_undo_asks_first_when_a_code_put_back_brings_back_what_ana_typed(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Count; the Node Builder then replaced Count's code, as
    Solve does, and alice undid its change, which puts back the code before
    it, ana's (``changes._undo_content``, ``history.write_code``). Count holds
    the line ana typed again, so the plan's Undo asks first, naming her alone:
    a code put back is no typing of alice's. Red on the PR's head before its
    review round, where the agent's code dropped ana for good."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Count"], "# ana's count\n")
    anas = _code(_saved(client, token, project), ids["Count"])
    _agent_writes(alice, project, {ids["Count"]: AGENTS_CODE})
    _code_put_back(client, token, project, ids["Count"], held=AGENTS_CODE, code=anas,
                   label="Undid Node Builder's change")
    held = _as_it_is(alice, project)

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]
    assert _as_it_is(alice, project) == held


def test_undo_asks_nothing_once_the_plans_own_code_is_put_back_over_what_ana_typed(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Count, then put the plan's own code back from Count's
    Provenance, a code put back: Count holds no line she typed, so the Undo
    asks nothing and takes the plan away at once. Red on the PR's head before
    its review round, where a code put back changed nothing of who typed, and
    the Undo asked, naming her."""
    alice, token = user_and_token
    project, att, card, before, ids = _landed(client, alice, token, monkeypatch)
    plans = _code(_saved(client, token, project), ids["Count"]) or ""
    _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Count"], "# ana's count\n")
    _code_put_back(client, ANA, project, ids["Count"], held=_code(_saved(client, token, project), ids["Count"]),
                   code=plans, label="Code put back")

    undone = _undo(client, token, project, att, card["changeId"])

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", (
        f"the Undo asked about typing Count no longer holds: {undone.get_json()}")
    assert not undone.get_json().get("typed"), undone.get_json()
    flow = _saved(client, token, project)
    assert _by_id(flow) == _by_id(before)
    assert flow["edges"] == before["edges"]


def test_undo_asks_first_when_an_agents_code_kept_the_line_ana_typed(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Count; an agent then wrote Count's code, as Solve does,
    keeping her line and adding its own. Count still holds what she typed, so
    the Undo asks first, naming her. Red on the PR's head before its review
    round, where any agent's change to the node's code dropped everyone who
    typed before it."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Count"], "# ana's count\n")
    anas = _code(_saved(client, token, project), ids["Count"])
    _agent_writes(alice, project, {ids["Count"]: anas.rstrip("\n") + "\n" + AGENTS_CODE})
    held = _as_it_is(alice, project)

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]
    assert _as_it_is(alice, project) == held


def test_a_map_editor_edit_asks_until_the_map_editors_undo_takes_it_back(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana edited Count in its body, as a Map Editor does: her tab changed
    its code from no code editor and noted the edit under its name
    (``/history/nodes/<id>/edits``), a version of hers. alice's Undo asks
    first, naming her. ana then took her edit back with the Map Editor's
    Undo, a code put back: Count holds no line of hers, so the plan's Undo
    asks nothing and takes the plan away. Red on the PR's head before its
    review round at that last Undo, which asked, naming her; its first
    question passes there."""
    alice, token = user_and_token
    project, att, card, before, ids = _landed(client, alice, token, monkeypatch)
    plans = _code(_saved(client, token, project), ids["Count"]) or ""
    ana = _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    anas_tab.edit(_typed(ids["Count"], "# ana moved point 4\n"))
    edited = _code(_saved(client, token, project), ids["Count"])
    noted = client.post(f"/api/projects/{project}/history/nodes/{ids['Count']}/edits", headers=_auth(ANA),
                        json={"label": "Moved point 4", "code": edited})
    assert noted.status_code == 201, noted.get_json()

    asked = _asks(client, token, project, att, card["changeId"])

    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]

    _code_put_back(client, ANA, project, ids["Count"], held=edited, code=plans, label="Undo")

    undone = _undo(client, token, project, att, card["changeId"])

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", (
        f"the Undo asked about an edit the Map Editor's Undo took back: {undone.get_json()}")
    assert _by_id(_saved(client, token, project)) == _by_id(before)


def test_putting_back_the_version_before_an_undo_anyway_gives_back_what_everyone_typed(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """The naming test's typing: ana typed into Count, alice into Parks, her
    typing still under way, then ana into Parks too, after alice's last
    change. Undo anyway ends alice's typing, a version that ends before ana's
    typing in Parks though it is listed after it, so it does not hold that
    typing. The Undo first keeps the dataflow as it is, a version at the
    log's end, and is made from it: putting the version before the Undo back
    gives Count and Parks back with what everyone typed. Red on the PR's head
    before its review round, where the version before the Undo was alice's
    typing, without ana's line in Parks."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    _ana(db, alice, project)
    alices_tab, anas_tab = _tab(app, token, project), _tab(app, ANA, project)
    _types(anas_tab, ids["Count"], "# ana's count\n")
    _types(alices_tab, ids["Parks"], "# alice's parks\n", leaves=False)
    anas_tab.pump()
    _types(anas_tab, ids["Parks"], "# ana's parks\n")
    flow = _saved(client, token, project)
    typed_in = {title: _code(flow, node_id) for title, node_id in ids.items()}

    undone = _asks(client, token, project, att, card["changeId"], anyway=True)

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", undone.get_json()
    versions = _versions(client, token, project)
    undo, before_it = versions[-1], versions[-2]
    assert (undo["what"], undo.get("parent")) == (UNDID, before_it["id"]), versions[-4:]
    put = client.post(f"/api/projects/{project}/history/{before_it['id']}/put-back", headers=_auth(token))
    assert put.status_code == 200, put.get_json()
    back = _saved(client, token, project)
    held = {title: _code(back, node_id) for title, node_id in ids.items()}
    assert held == typed_in, (
        f"the version before the Undo, {before_it.get('kind')} {before_it.get('what')!r} by "
        f"{(before_it.get('by') or {}).get('name')}, put back holds {held}, not what everyone typed: {typed_in}")
    assert (before_it["kind"], before_it["what"], before_it["by"]["name"]) == (
        "kept", "Kept before the Undo", "Alice"), before_it


def test_typing_that_reaches_the_server_while_an_undo_anyway_works_waits_for_it(
    app, client, db, user_and_token, tmp_curio, monkeypatch, clock,
):
    """ana typed into Count and left its editor, then went back to it, and
    alice answered the question with Undo anyway. While her Undo works, once
    it has ended the typing under way, ana types into Count again: her tab's
    change comes on a thread of its own, as a socket's message does, and
    reaches the server. The Undo ends the typing and writes in one hold of
    the doc's lock, so ana's change waits for it, and the Undo takes Count
    away as it read it: the version right before the Undo holds all Count
    held when the Undo took it away. Her change lands after, in a node the
    doc no longer holds, and once her pause is over it is no version: the
    last version is still the Undo. Red on the PR's head before its review
    round, where her change landed between, after the Undo had ended the
    typing, and went with Count in no version."""
    import threading

    from utk_curio.backend.app.collaboration import dataflow_docs, history
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, token = user_and_token
    key = _user_dir_key(alice)
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    _types(anas_tab, ids["Count"], "# ana's count\n")
    anas_tab.set_presence({"editing": ids["Count"]})
    arrived = threading.Event()
    take = dataflow_docs._take

    def taken(entry, item):
        if item.kind == dataflow_docs._UPDATE:
            arrived.set()
        return take(entry, item)

    monkeypatch.setattr(dataflow_docs, "_take", taken)
    end_typing_in = history.end_typing_in
    meanwhile: dict = {}

    def ana_types_meanwhile(*args, **kwargs):
        end_typing_in(*args, **kwargs)

        def send():
            try:
                meanwhile["acks"] = anas_tab.edit(_typed(ids["Count"], "# ana, while the Undo works\n"))
            except Exception as exc:  # noqa: BLE001 - reported by the test, never lost in a thread
                meanwhile["acks"] = exc

        thread = meanwhile["thread"] = threading.Thread(target=send, name="ana-types", daemon=True)
        thread.start()
        meanwhile["reached"] = arrived.wait(WAIT_S)
        thread.join(MEANWHILE_S)
        meanwhile["waited"] = thread.is_alive()

    monkeypatch.setattr(history, "end_typing_in", ana_types_meanwhile)

    undone = _asks(client, token, project, att, card["changeId"], anyway=True)

    meanwhile["thread"].join(WAIT_S)
    assert not meanwhile["thread"].is_alive(), "ana's change never got its answer"
    assert not isinstance(meanwhile.get("acks"), Exception), meanwhile.get("acks")
    assert meanwhile["reached"], "ana's change never reached the server"
    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", undone.get_json()
    undo = next(point for point in reversed(history.points(key, project)) if point.get("what") == UNDID)
    found = history.dataflow_found_by(key, project, undo)
    before_it = history.dataflow_at(key, project, undo["parent"])
    assert _code(found, ids["Count"]) == _code(before_it, ids["Count"]), (
        f"the Undo took Count away holding {_code(found, ids['Count'])!r}, but the version before it holds "
        f"{_code(before_it, ids['Count'])!r}: a change landed between")
    assert meanwhile["waited"], "ana's change landed while the Undo worked"
    # Her pause over, her change to a node no longer there is no version.
    clock.now += history.TYPING_PAUSE_S + 1
    dataflow_docs.flush_due(clock.now)
    versions = _versions(client, token, project)
    assert versions[-1]["id"] == undo["id"], (
        f"a version came after the Undo, of ana's change to a node the doc no longer holds: {versions[-2:]}")


def test_typing_that_lands_while_the_undo_reads_makes_it_read_again_and_ask(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """Nobody had typed into the plan's nodes when alice clicked Undo. While
    the Undo reads, ana types into Count, her tab's change on a thread of its
    own, as a socket's message comes. The Undo reads holding the spec lock
    alone, so her change lands at once and the room goes on; then, holding
    the doc's lock to write, the Undo finds the log moved since its reads,
    reads again and asks, naming ana: nothing is undone. Red on the PR's head
    before its last round, where the Undo read holding the doc's lock: her
    change waited for it, and the Undo took the plan away unasked."""
    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    anas_tab.set_presence({"editing": ids["Count"]})
    meanwhile = _types_while_the_undo_reads(monkeypatch, anas_tab, ids["Count"], "# ana, while the Undo read\n")

    asked = _asks(client, token, project, att, card["changeId"])

    meanwhile["thread"].join(WAIT_S)
    assert not meanwhile["thread"].is_alive(), "ana's change never got its answer"
    assert not isinstance(meanwhile.get("acks"), Exception), meanwhile.get("acks")
    typed = _asked_and_nothing_changed(client, alice, token, project, att, card, asked)
    assert typed == [{"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]
    assert _code(_saved(client, token, project), ids["Count"]).startswith("# ana, while the Undo read\n")
    assert meanwhile["landed"], "ana's change waited for the Undo's reads"


def test_typing_that_lands_while_an_undo_anyway_reads_is_ended_first_and_kept_before_it(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana typed into Count and left its editor, then went back to it, and
    alice answered the question with Undo anyway. While the Undo reads, ana
    types into Count again, on her tab's own thread. Her change lands at
    once; holding the doc's lock to write, the Undo finds the log moved and
    reads again, so it ends her new typing, a version of its own, before it
    takes Count away: the version right before the Undo holds her new line
    too, and all Count held when the Undo took it away. Red on the PR's head
    before its last round, where her change waited for the Undo and went
    with Count in no version."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, token = user_and_token
    key = _user_dir_key(alice)
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    ana = _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    _types(anas_tab, ids["Count"], "# ana's count\n")
    anas_tab.set_presence({"editing": ids["Count"]})
    meanwhile = _types_while_the_undo_reads(monkeypatch, anas_tab, ids["Count"], "# ana, while the Undo read\n")

    undone = _asks(client, token, project, att, card["changeId"], anyway=True)

    meanwhile["thread"].join(WAIT_S)
    assert not meanwhile["thread"].is_alive(), "ana's change never got its answer"
    assert not isinstance(meanwhile.get("acks"), Exception), meanwhile.get("acks")
    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", undone.get_json()
    undo = next(point for point in reversed(history.points(key, project)) if point.get("what") == UNDID)
    before_it = history.dataflow_at(key, project, undo["parent"])
    assert "# ana, while the Undo read" in (_code(before_it, ids["Count"]) or ""), (
        f"the version before the Undo holds {_code(before_it, ids['Count'])!r} in Count, without ana's line "
        "that landed while the Undo read")
    found = history.dataflow_found_by(key, project, undo)
    assert _code(found, ids["Count"]) == _code(before_it, ids["Count"])
    assert undone.get_json().get("typed") == [
        {"nodeId": ids["Count"], "name": "Count", "by": [{"account": str(ana.id), "name": "Ana"}]}]
    assert meanwhile["landed"], "ana's change waited for the Undo's reads"


def test_the_plans_own_code_deleted_and_put_back_by_hand_asks_nothing(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """The plan gave Count its template's code, the plan's own. ana deleted
    all of it and left the editor, then pasted it back and left again, each a
    typing of hers. The lines her paste added are the plan's own, which no
    person's typed lines hold, so the Undo asks nothing and takes the plan
    away. Red on the PR's head before its last round, where her paste's lines
    counted as hers and the Undo asked, naming her."""
    alice, token = user_and_token
    project, att, card, ids = _landed_with_its_own_code(client, alice, token, monkeypatch)
    assert _code(_saved(client, token, project), ids["Count"]) == PLANS_CODE, "the plan gave Count no code of its own"
    _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    _replaces(anas_tab, ids["Count"], "")
    _replaces(anas_tab, ids["Count"], PLANS_CODE)
    assert _code(_saved(client, token, project), ids["Count"]) == PLANS_CODE

    undone = _undo(client, token, project, att, card["changeId"])

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", (
        f"the Undo asked about the plan's own code, put back by hand: {undone.get_json()}")
    assert not undone.get_json().get("typed"), undone.get_json()


def test_a_map_editor_edit_that_spans_an_agents_write_counts_none_of_the_agents_lines(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """ana's tab changed Count from no code editor, as a Map Editor does; the
    Node Builder then wrote Count, keeping her line and adding its own; she
    then took her line out and noted her edit (``/history/nodes/<id>/edits``).
    Her edit's records span the agent's write, so the code it left holds the
    agent's line, which the code it found lacked: that line is the agent's,
    not hers. Count holds no line of hers, so the Undo asks nothing. Red on
    the PR's head before its last round, where the agent's line counted as
    hers and the Undo asked, naming her."""
    alice, token = user_and_token
    project, att, card, before, ids = _landed(client, alice, token, monkeypatch)
    _ana(db, alice, project)
    anas_tab = _tab(app, ANA, project)
    anas_tab.edit(_typed(ids["Count"], "# ana moved point 4\n"))
    _agent_writes(alice, project, {ids["Count"]: "# ana moved point 4\n" + AGENTS_CODE})
    anas_tab.pump()
    anas_tab.edit(_erased(ids["Count"], "# ana moved point 4\n"))
    edited = _code(_saved(client, token, project), ids["Count"])
    assert edited == AGENTS_CODE, edited
    noted = client.post(f"/api/projects/{project}/history/nodes/{ids['Count']}/edits", headers=_auth(ANA),
                        json={"label": "Moved point 4", "code": edited})
    assert noted.status_code == 201, noted.get_json()

    undone = _undo(client, token, project, att, card["changeId"])

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()["status"] == "undone", (
        f"the Undo asked about the agent's line, inside ana's edit: {undone.get_json()}")
    assert _by_id(_saved(client, token, project)) == _by_id(before)


def test_a_second_undo_anyway_that_came_while_the_first_worked_answers_that_it_was_undone_already(
    app, client, db, user_and_token, tmp_curio, monkeypatch,
):
    """Two Undo anyway of the plan, alice's from two tabs. The second got
    past its check that the change is applied while the first worked, and
    goes on once the first's own work is done, before the first's request
    ends. The first marks its change undone before it lets go of the spec
    lock, and the second checks again under that lock: it answers that the
    change was undone already and writes nothing, so the history holds one
    Undo. Red on the PR's head before its last round, where the first marked
    its change undone only after it let go of the lock, and the second undid
    the plan again: a second version named after the Undo."""
    import threading

    from utk_curio.backend.app.agents.application.proposals import plans as agents_plans

    alice, token = user_and_token
    project, att, card, _before, ids = _landed(client, alice, token, monkeypatch)
    _ana(db, alice, project)
    _types(_tab(app, ANA, project), ids["Count"], "# ana's count\n")
    undo_plan = agents_plans._undo_plan
    checked, first_done, second_done = threading.Event(), threading.Event(), threading.Event()

    def in_turn(*args, **kwargs):
        if threading.current_thread().name == "second-tab":
            # Past its check that the change is applied, it goes on once the first's own work is done.
            checked.set()
            assert first_done.wait(WAIT_S), "the first Undo never ended its work"
            try:
                return undo_plan(*args, **kwargs)
            finally:
                second_done.set()
        try:
            return undo_plan(*args, **kwargs)
        finally:
            # The first's own work is done, its request not yet: the second goes on now.
            first_done.set()
            second_done.wait(WAIT_S)

    monkeypatch.setattr(agents_plans, "_undo_plan", in_turn)
    second: dict = {}

    def second_tab():
        try:
            second["answer"] = _asks(client, token, project, att, card["changeId"], anyway=True)
        except Exception as exc:  # noqa: BLE001 - reported by the test, never lost in a thread
            second["answer"] = exc

    thread = threading.Thread(target=second_tab, name="second-tab", daemon=True)
    thread.start()
    assert checked.wait(WAIT_S), "the second Undo never got past its check that the change is applied"

    first = _asks(client, token, project, att, card["changeId"], anyway=True)

    thread.join(WAIT_S)
    assert not thread.is_alive(), "the second Undo never answered"
    assert first.status_code == 200, first.get_json()
    assert first.get_json()["status"] == "undone", first.get_json()
    answer = second["answer"]
    assert not isinstance(answer, Exception), answer
    assert answer.status_code == 409, f"the second Undo anyway undid the plan again: {answer.get_json()}"
    assert "undone already" in answer.get_json()["error"], answer.get_json()
    undos = [version for version in _versions(client, token, project) if version.get("what") == UNDID]
    assert len(undos) == 1, f"the history holds {len(undos)} Undos of the plan: {undos}"
