"""Step 5.28 of the agent chat plan, item 2: a loader's Dataset Finder is told
which ids the loader names that the asker's listing holds none of, however it
is asked.

#1682 told it so (``namedNotListed``) on the asks of a Solve and a build
(``dataset_resolution.initiate``). Two other asks read the loader themselves
and were told nothing: the Finder's own chat, and a ``dataset.discover``
delegation another agent's chat writes. Both are now handed the same input,
read by the same code (``grounding.unlisted_for``, ``delegates.named_not_listed``):
for an editor, a dataset of the owner's that the dataflow does not list and
an id that exists nowhere take the same words (#1673), and a loader that names
nothing is told nothing of the kind.

The dataflow is alice's; it lists one dataset of hers, and bob edits it. The
loader's Data widget and goal name *named*, as the dev check of 11-30's plan
set them. Every model is a script (``_Harness``).

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.agents.application.turns import titles as services_mod
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Harness,
    _in_the_dataflow,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, _account
from utk_curio.backend.tests.test_agents.test_no_dataset_swap import (
    _RUN_IDS,
    _TIMED_FIELDS,
    CHIP,
    HERS,
    INTENT,
    NOTHING_FOUND,
    NOWHERE,
    _the_loader_names,
)
from utk_curio.backend.tests.test_agents.test_what_the_finder_is_told import NOT_HELD, NOT_SAID, _inputs

FINDER = "agent.curio.dataset-finder@1"
#: What the loader's Dataset Finder answers in its own chat.
LOOKING = "I will search the Data Catalog for this loader."
#: What the Dataflow Builder answers once its delegation came back.
ASKED = "I asked the Dataset Finder for candidates."


@pytest.fixture()
def people(db, user_and_token):
    """alice, bob, whom she invites to edit her dataflows, and a dataset of
    hers, "Bilby counts", that each dataflow of hers lists."""
    alice, alice_token = user_and_token
    return alice, alice_token, _account(db, "bob", "Bob", BOB_TOKEN), _a_dataset(alice, "Bilby counts")


def _his_dataflow(client, people, monkeypatch, *, named: str | None):
    """A dataflow of alice's with one loader, which lists her "Bilby counts"
    and which bob edits: the loader's Data widget holds *named* and its goal
    names it, as bob's tab left them; with no *named*, it names nothing. The
    harness asks as bob."""
    from utk_curio.backend.app.projects import access

    alice, alice_token, bob, listed = people
    h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[NOTHING_FOUND], dl_replies=[CHIP])
    _in_the_dataflow(h, listed)
    access.add_editor(alice, h.pid, "bob")
    if named is not None:
        _the_loader_names(h, str(bob.id), widget=named, goal=INTENT.format(id=named))
    h.token = BOB_TOKEN
    return h


def _named(alice, which: str) -> str:
    """The id the loader names in the case *which*: her dataset the dataflow
    does not list, or an id that exists nowhere."""
    return _a_dataset(alice, HERS) if which == "hers" else NOWHERE


def _texts(messages) -> list[str]:
    """Every text a model call's *messages* hold, a system turn's parts
    among them."""
    texts = []
    for message in messages or []:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            texts += [part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str)]
    return texts


def _named_not_listed_in(calls) -> dict | None:
    """The ``namedNotListed`` input any of *calls*, each a model call's
    messages, holds: the JSON object around the first that names it."""
    decoder = json.JSONDecoder()
    for messages in calls:
        for text in _texts(messages):
            at = text.find('"namedNotListed"')
            while at >= 0:
                start = text.rfind("{", 0, at)
                while start >= 0:
                    try:
                        found, _end = decoder.raw_decode(text, start)
                    except ValueError:
                        found = None
                    if isinstance(found, dict) and "namedNotListed" in found:
                        return found["namedNotListed"]
                    start = text.rfind("{", 0, start)
                at = text.find('"namedNotListed"', at + 1)
    return None


def _masked(h, text: str, named: str | None) -> str:
    """*text* with *named* written ``<id>``, and the ids and times that differ
    from one dataflow to the next masked: the dataflow's, its nodes' and its
    chats'."""
    from utk_curio.backend.app.agents.application import attachments

    text = text.replace(named, "<id>") if named else text
    spec = h.spec()
    roles = {h.pid: "<dataflow>"}
    roles.update({str(node.get("id")): f"<node {at}>" for at, node in enumerate(spec["dataflow"]["nodes"])})
    roles.update({str(record.get("attachmentId")): f"<chat {at}>"
                  for at, record in enumerate(attachments.list_attachments(spec)) if record.get("attachmentId")})
    for value, role in roles.items():
        text = text.replace(value, role)
    return _TIMED_FIELDS.sub(r'"\1": "<time>"', _RUN_IDS.sub("<run id>", text))


def _the_loaders_finder(h) -> str:
    """The loader's own Dataset Finder: the one its plan attached, else one
    bob attaches to it now."""
    found = h.finder_attachment_id()
    if found:
        return found
    r = h.client.post(f"/api/agents/projects/{h.pid}/attachments",
                      json={"coord": FINDER, "target": {"kind": "node", "targetId": h.load}}, headers=_auth(h.token))
    assert r.status_code in (200, 201), r.get_data(as_text=True)
    return r.get_json()["attachmentId"]


def _his_finders_chat(h, monkeypatch) -> list:
    """bob asks the loader's Dataset Finder, in its own chat, for a source:
    the messages of each call its model is sent, the title's left out."""
    finder = _the_loaders_finder(h)
    sent: list = []

    def _run(config, messages, **kwargs):
        if messages and messages[0].get("content") == services_mod.title_prompt():
            return "Title"
        sent.append(messages)
        return LOOKING

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    r = h.client.post(f"/api/agents/projects/{h.pid}/attachments/{finder}/run",
                      json={"message": "find a source for the loader"}, headers=_auth(h.token))
    assert r.status_code == 200, r.get_data(as_text=True)
    assert sent, "the Finder's model was never asked"
    return sent


def _his_builders_delegation(h, monkeypatch, *, node: bool = True) -> str:
    """bob asks the Dataflow Builder, in its chat, for a source of the
    loader, and its model delegates ``dataset.discover`` for the loader
    (*node*), or for no node: the frame the Dataset Finder is sent."""
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = providers.run_chat_turn
    inputs = {"mission": "find a source for the community area boundaries"}
    if node:
        inputs["nodeId"] = h.load
    request = "```curio.v1\n" + json.dumps({"delegateRequest": {
        "capability": "dataset.discover", "inputs": inputs}}) + "\n```"
    asked: list = []

    def _run(config, messages, **kwargs):
        frame = (messages[-1].get("content") or "") if messages else ""
        if "[delegated task" in frame or (messages and messages[0].get("content") == services_mod.title_prompt()):
            return scripted(config, messages, **kwargs)
        asked.append(frame)
        return request if len(asked) == 1 else ASKED

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    before = len(h.discover_calls)
    r = h.client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/run",
                      json={"message": "find a source for the loader"}, headers=_auth(h.token))
    assert r.status_code == 200, r.get_data(as_text=True)
    assert len(h.discover_calls) == before + 1, (before, len(h.discover_calls))
    return h.discover_calls[-1]


def _told_alike(seen: dict) -> None:
    """Each of *seen*'s cases was told the listing holds no dataset by the
    id its loader names, ``<id>`` once masked, in words that say nothing of
    whether the id exists anywhere, and both in the same words."""
    for which, told in seen.items():
        assert isinstance(told, dict), (which, told)
        assert told.get("ids") == ["<id>"], (which, told)
        note = str(told.get("note") or "")
        assert "<id>" in note and NOT_HELD in note and NOT_SAID in note, (which, note)
        assert "exist" not in note.lower(), (which, note)
    assert seen["hers"] == seen["nowhere"], seen


class TestTheFindersOwnChat:
    @pytest.mark.parametrize("which", ["hers", "nowhere"])
    def test_his_finders_own_chat_is_told_the_listing_holds_no_dataset_by_the_id(
        self, client, people, tmp_curio, monkeypatch, which
    ):
        """bob chats with the loader's Dataset Finder, whose loader names
        *which*: its run is handed the ``namedNotListed`` input a Solve's ask
        of it is handed, naming the id and saying the listing holds no
        dataset by it."""
        named = _named(people[0], which)
        h = _his_dataflow(client, people, monkeypatch, named=named)
        told = _named_not_listed_in(_his_finders_chat(h, monkeypatch))
        assert isinstance(told, dict), "the Finder's chat was told nothing of the id"
        assert told.get("ids") == [named], told
        note = str(told.get("note") or "")
        assert named in note and NOT_HELD in note and NOT_SAID in note, note

    def test_his_finders_own_chat_is_told_so_in_the_same_words_for_her_dataset_and_an_id_that_exists_nowhere(
        self, client, people, tmp_curio, monkeypatch
    ):
        """The two cases of #1673, each in a dataflow of its own: what the
        Finder's chat is told is word for word the same once the id is
        masked, and names nothing of her dataset."""
        seen = {}
        for which in ("hers", "nowhere"):
            named = _named(people[0], which)
            h = _his_dataflow(client, people, monkeypatch, named=named)
            sent = _his_finders_chat(h, monkeypatch)
            told = _named_not_listed_in(sent)
            seen[which] = json.loads(_masked(h, json.dumps(told), named)) if told is not None else None
            assert all(HERS not in text for messages in sent for text in _texts(messages)), which
        _told_alike(seen)

    def test_a_finders_own_chat_for_a_loader_that_names_no_id_is_told_nothing_of_the_kind(
        self, client, people, tmp_curio, monkeypatch
    ):
        """Guard, green on main: a loader that names no dataset gets no such
        input in its Finder's chat."""
        h = _his_dataflow(client, people, monkeypatch, named=None)
        assert _named_not_listed_in(_his_finders_chat(h, monkeypatch)) is None


class TestAChatsDelegation:
    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    def test_a_delegation_from_his_builders_chat_is_told_so_in_the_same_words_for_both(
        self, client, people, tmp_curio, monkeypatch
    ):
        """bob's Dataflow Builder, in its chat, delegates ``dataset.discover``
        for the loader. The Dataset Finder's task names the id the loader
        names and says the listing holds no dataset by it, through the same
        input a Solve's ask hands it, and the whole task is word for word the
        same for her unlisted dataset and for an id that exists nowhere, once
        the id is masked."""
        frames = {}
        told = {}
        for which in ("hers", "nowhere"):
            named = _named(people[0], which)
            h = _his_dataflow(client, people, monkeypatch, named=named)
            frame = _his_builders_delegation(h, monkeypatch)
            assert HERS not in frame, which
            frames[which] = _masked(h, frame, named)
            got = _inputs(frame).get("namedNotListed")
            told[which] = json.loads(_masked(h, json.dumps(got), named)) if got is not None else None
        _told_alike(told)
        assert frames["hers"] == frames["nowhere"]

    def test_a_delegation_for_a_loader_that_names_no_id_or_for_no_node_is_told_nothing_of_the_kind(
        self, client, people, tmp_curio, monkeypatch
    ):
        """Guard, green on main: a delegation for a loader that names no
        dataset, and one for no node, whose loader names an id, hand the
        Finder no such input."""
        h = _his_dataflow(client, people, monkeypatch, named=None)
        assert "namedNotListed" not in _inputs(_his_builders_delegation(h, monkeypatch))
        h = _his_dataflow(client, people, monkeypatch, named=NOWHERE)
        assert "namedNotListed" not in _inputs(_his_builders_delegation(h, monkeypatch, node=False))

    def test_a_delegation_from_his_builders_chat_reads_the_listing_once(
        self, client, people, tmp_curio, monkeypatch
    ):
        """Step 5.30 of the agent chat plan, from #1687's review: bob's
        Dataflow Builder delegates ``dataset.discover`` for the loader, and the
        Data Catalog listing is read once for the delegation, for the rows its
        Dataset Finder is shown and for what its loader names alike, which it
        is told of as before."""
        from utk_curio.backend.app.agents.application.turns import delegates, turn_loop
        from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

        h = _his_dataflow(client, people, monkeypatch, named=NOWHERE)
        seen: list[str] = []
        list_catalog = DatasetCatalogService.list_catalog
        run_delegate = turn_loop.AttachmentTurn._run_delegate
        traced = delegates._run_delegate_traced

        def _read(self, *args, **kwargs):
            seen.append("listing read")
            return list_catalog(self, *args, **kwargs)

        def _delegates(self, *args, **kwargs):
            seen.append("delegation")
            return run_delegate(self, *args, **kwargs)

        def _child(*args, **kwargs):
            seen.append("its child runs")
            return traced(*args, **kwargs)

        monkeypatch.setattr(DatasetCatalogService, "list_catalog", _read)
        monkeypatch.setattr(turn_loop.AttachmentTurn, "_run_delegate", _delegates)
        monkeypatch.setattr(delegates, "_run_delegate_traced", _child)
        frame = _his_builders_delegation(h, monkeypatch)
        assert _inputs(frame).get("namedNotListed", {}).get("ids") == [NOWHERE], _inputs(frame).get("namedNotListed")
        start = seen.index("delegation")
        delegation = seen[start:seen.index("its child runs", start)]
        assert delegation.count("listing read") == 1, seen


class TestAListingThatCouldNotBeRead:
    """Step 5.30 of the agent chat plan, from #1687's review: when the Data
    Catalog listing could not be read, nothing tells what it holds, so a
    loader's Dataset Finder is told nothing of the ids its loader names, on
    a Solve's ask as on a chat's. Step 5.33 pins that such a loader is still
    sent to its Finder before any round: nothing can build it on what it
    names, and nothing else may stand in for it."""

    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    def test_his_build_tells_the_finder_nothing_of_the_id_while_the_listing_cannot_be_read(
        self, client, people, tmp_curio, monkeypatch
    ):
        """bob's Build & validate of the loader, whose Data widget and goal
        name an id, asks its Dataset Finder before any round, as with a
        listing that holds none of it, and tells it nothing of the id."""
        from utk_curio.backend.app.agents.application.turns import grounding

        h = _his_dataflow(client, people, monkeypatch, named=NOWHERE)
        monkeypatch.setattr(grounding, "_catalog_listing_items", lambda project_id, user=None: None)
        before = len(h.discover_calls)
        h.simulate("auto")
        assert len(h.discover_calls) == before + 1, (before, len(h.discover_calls))
        told = _inputs(h.discover_calls[-1]).get("namedNotListed")
        assert told is None, told

    @pytest.mark.parametrize("asked_by", ["build", "solve"])
    def test_a_loader_naming_an_id_asks_its_finder_before_any_round_while_another_source_is_at_hand(
        self, client, people, tmp_curio, monkeypatch, asked_by
    ):
        """Step 5.33 of the agent chat plan, from #1693's review, a guard:
        while no read of the listing works, no round can load the id the
        loader names (the gate finds no dataset by it, and a Solve's gate
        reads the listing again to no avail), and a round that loads anything
        else builds the loader on another source, which #1673 forbids. So
        bob's Build & validate, and his Solve, of the loader ask its Dataset
        Finder before any round, as #1673's rule does for an id the listing
        holds none of, though the loader's goal also names a URL a round's
        check would accept; nothing is built or run, and the Finder is told
        nothing of the id."""
        from utk_curio.backend.app.agents.application.turns import grounding
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import URL, _Asked

        h = _his_dataflow(client, people, monkeypatch, named=NOWHERE)
        _the_loader_names(h, str(people[2].id), goal=f"{INTENT.format(id=NOWHERE)} Its rows are also at {URL}")
        _the_loaders_finder(h)
        monkeypatch.setattr(grounding, "_catalog_listing_items", lambda project_id, user=None: None)
        asked = _Asked(h)
        if asked_by == "build":
            done = h.simulate("auto")[-1][1]
            assert done.get("status") == "paused", done
        else:
            load = h.solve()["results"][h.load]
            assert (load["status"], load["attempts"]) == ("pending", []), load
        assert asked.of_the_loader() == {"the loader's Node Builder": 0, "its Dataset Finder": 1}, asked.counts()
        assert h.node_content(h.load) == "" and h.exec_payloads == []
        told = _inputs(h.discover_calls[-1]).get("namedNotListed")
        assert told is None, told

    def test_a_solve_whose_first_read_of_the_listing_failed_decides_on_a_read_that_works(
        self, client, people, tmp_curio, monkeypatch
    ):
        """From this step's review: a Solve reads the listing once when it
        starts, and its gate reads it again for a round's code. When that
        first read failed and a read now works, its first attempt at the
        loader decides on the listing as it reads now, as a build's does on
        each of its rounds: the dataset the loader names is listed, so its
        builder is asked, the loader is built on that dataset, and its
        Dataset Finder is not asked. Main decided on the failed read and sent
        the loader to its Finder."""
        from utk_curio.backend.app.agents.application.turns import grounding
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _Asked
        from utk_curio.backend.tests.test_agents.test_no_dataset_swap import _ran
        from utk_curio.backend.tests.test_agents.test_solve_waits_upstream import _asked_by_node

        listed = people[3]
        h = _his_dataflow(client, people, monkeypatch, named=listed)
        # The node that reads the loader is answered by its own task, so the
        # loader's builder counts only the loader's rounds.
        _asked_by_node(h, monkeypatch, {h.stats: "df = input_0[0]\nreturn df.describe()"})
        items, base = grounding._catalog_listing_items, grounding._solve_grounding_base
        down = {"now": False}

        def _items(project_id, user=None):
            return None if down["now"] else items(project_id, user=user)

        def _its_start_cannot_read_the_listing(*args, **kwargs):
            down["now"] = True
            try:
                return base(*args, **kwargs)
            finally:
                down["now"] = False

        monkeypatch.setattr(grounding, "_catalog_listing_items", _items)
        monkeypatch.setattr(grounding, "_solve_grounding_base", _its_start_cannot_read_the_listing)
        asked = _Asked(h)
        load = h.solve()["results"][h.load]
        assert asked.of_the_loader() == {"the loader's Node Builder": 1, "its Dataset Finder": 0}, asked.counts()
        assert load["status"] == "solved", load
        assert _ran(h, listed), h.exec_payloads
