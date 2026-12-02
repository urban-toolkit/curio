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


def _the_start_cannot_read_the_listing(monkeypatch) -> dict:
    """A Solve's start, which reads the Data Catalog listing twice, for its
    grounding base and for the rows its Dataset Finders are shown, can read
    it neither time; every read after the start works. Returns how many times
    the grounding reads the listing after the start, counted as it reads."""
    from utk_curio.backend.app.agents.application.turns import grounding
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    down = {"now": False}
    reads = {"after the start": 0}
    list_catalog = DatasetCatalogService.list_catalog
    base, rows, items = (grounding._solve_grounding_base, grounding._catalog_rows_for_discovery,
                         grounding._catalog_listing_items)

    def _list_catalog(self, *args, **kwargs):
        if down["now"]:
            raise RuntimeError("the Data Catalog cannot be read")
        return list_catalog(self, *args, **kwargs)

    def _base(*args, **kwargs):
        down["now"] = True
        return base(*args, **kwargs)

    def _rows(*args, **kwargs):
        try:
            return rows(*args, **kwargs)
        finally:
            down["now"] = False

    def _items(project_id, user=None):
        if not down["now"]:
            reads["after the start"] += 1
        return items(project_id, user=user)

    monkeypatch.setattr(DatasetCatalogService, "list_catalog", _list_catalog)
    monkeypatch.setattr(grounding, "_solve_grounding_base", _base)
    monkeypatch.setattr(grounding, "_catalog_rows_for_discovery", _rows)
    monkeypatch.setattr(grounding, "_catalog_listing_items", _items)
    return reads


def _his_solve_of_the_loader(h, asked_by: str):
    """bob's Solve of the plan (*asked_by* ``solve``), or his Solve this node
    on the loader, from its Node Builder's chat: the loader's result, or the
    node Solve's done payload."""
    from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _solve_this_node

    if asked_by == "solve":
        return h.solve()["results"][h.load]
    return _solve_this_node(h, h.node_builder_attachment_id())


def _the_loaders_builder_calls(h, monkeypatch) -> list:
    """Every message of each call the loader's own content run is sent from
    now on, each call answered as before."""
    from utk_curio.backend.app.agents.infrastructure import providers

    run = providers.run_chat_turn
    calls: list = []

    def _run(config, messages, **kwargs):
        frame = str(messages[-1].get("content") or "") if messages else ""
        first = frame.split("\n", 1)[0]
        if (first.startswith("[delegated task") and "capability node.content.generate" in first
                and f'"nodeId": "{h.load}"' in frame):
            calls.append(messages)
        return run(config, messages, **kwargs)

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    return calls


class TestAListingThatCouldNotBeRead:
    """Step 5.30 of the agent chat plan, from #1687's review: when the Data
    Catalog listing could not be read, nothing tells what it holds, so a
    loader's Dataset Finder is told nothing of the ids its loader names, on
    a Solve's ask as on a chat's. Step 5.33 pins that such a loader is still
    sent to its Finder before any round: nothing can build it on what it
    names, and nothing else may stand in for it. Step 5.36: once a Solve
    whose start could not read it reads it again, what its Finders are shown
    and what its builders' dataflow block lists come from that read, which it
    keeps for the rest of its pass. Step 5.41: so do they when the read that
    works is one the rounds make."""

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

    @pytest.mark.parametrize("asked_by", ["solve", "solve this node"])
    def test_its_finder_is_shown_the_rows_of_a_read_that_works(
        self, client, people, tmp_curio, monkeypatch, asked_by
    ):
        """Step 5.36, from #1698's review: the loader names an id no listing
        holds, so its Dataset Finder is asked before any round. The Solve's
        start could read the listing neither for its grounding base nor for
        the rows its Finders are shown, and every read after it works: bob's
        Solve, and his Solve this node, show the Finder the listing's rows,
        as a read that works gives them. Main told it the listing was
        unavailable for the whole Solve, though the read of what its loader
        names worked."""
        from utk_curio.backend.app.agents.domain import agent_text

        h = _his_dataflow(client, people, monkeypatch, named=NOWHERE)
        _the_loaders_finder(h)
        _the_start_cannot_read_the_listing(monkeypatch)
        before = len(h.discover_calls)
        _his_solve_of_the_loader(h, asked_by)
        assert len(h.discover_calls) == before + 1, (before, len(h.discover_calls))
        catalog = _inputs(h.discover_calls[-1]).get("catalog") or {}
        rows = [row.get("id") for row in catalog.get("rows") or []]
        assert catalog.get("note") == agent_text.message("dataset.catalog-listed"), catalog
        assert people[3] in rows, rows

    @pytest.mark.parametrize("asked_by", ["solve", "solve this node"])
    def test_its_builder_is_handed_the_dataflow_block_of_a_read_that_works(
        self, client, people, tmp_curio, monkeypatch, asked_by
    ):
        """Step 5.36, from #1698's review: the loader names the dataset the
        dataflow lists, so its builder is asked. The Solve's start could not
        read the listing, and every read after it works: the dataflow block
        bob's Solve, and his Solve this node, hand the loader's builder lists
        the dataflow's dataset with its line. Main's block held the failed
        read's datasets, none, for the pass, though the loader was decided on
        the read that worked (#1698)."""
        from utk_curio.backend.app.agents.domain import dataflow_block
        from utk_curio.backend.app.datasets.domain.catalog_item import loader_snippet

        listed = people[3]
        h = _his_dataflow(client, people, monkeypatch, named=listed)
        calls = _the_loaders_builder_calls(h, monkeypatch)
        _the_start_cannot_read_the_listing(monkeypatch)
        _his_solve_of_the_loader(h, asked_by)
        assert calls, "the loader's builder was never asked"
        frame = dict(dataflow_block.words())["frame"]
        blocks = [m for m in calls[0] if str(m.get("content") or "").split("\n", 1)[0] == frame]
        assert len(blocks) == 1, [str(m.get("content") or "")[:80] for m in calls[0]]
        line = loader_snippet("csv", None, dataset_id=listed)["code"]
        assert line in blocks[0]["content"], blocks[0]["content"]

    def test_a_read_again_that_works_is_kept_for_the_rest_of_the_pass(
        self, client, people, tmp_curio, monkeypatch
    ):
        """Step 5.36, from #1698's review: after the Solve's start could not
        read the listing, it is read again before the loader's rounds, and that
        read is the Solve's for the rest of the pass: nothing reads it again,
        for the loader or for the node below it. Main read it again for each
        grounding context its nodes' work read, three reads here: two for the
        loader (its builder's inputs and its rounds), one for the node below."""
        from utk_curio.backend.tests.test_agents.test_solve_waits_upstream import _asked_by_node

        h = _his_dataflow(client, people, monkeypatch, named=people[3])
        _asked_by_node(h, monkeypatch, {h.stats: "df = input_0[0]\nreturn df.describe()"})
        reads = _the_start_cannot_read_the_listing(monkeypatch)
        results = h.solve()["results"]
        assert (results[h.load]["status"], results[h.stats]["status"]) == ("solved", "solved"), results
        assert reads == {"after the start": 1}, reads

    @pytest.mark.parametrize("asked_by", ["solve", "solve this node"])
    def test_its_finder_is_shown_the_rows_of_the_read_its_rounds_kept(
        self, client, people, tmp_curio, monkeypatch, asked_by
    ):
        """Step 5.41, from #1703's review: the loader names an id no listing
        holds, so its Dataset Finder is asked before any round. The Solve's
        start could not read the listing, and neither could its reads again
        before the loader's rounds, for the rounds' start and for its
        builder's inputs (``grounding._listing_read_again``); the rounds' own
        read again works, and the Solve keeps it for the rest of its pass
        (``SolveBatch._read_again_one_at_a_time``). bob's Solve shows the
        Finder the listing's rows, as that read gives them. Main showed it the
        rows of the reads before the rounds, unavailable, though the Solve
        held the rows of the read that worked. Step 5.44, item 9: so does his
        Solve this node on the loader, which showed the rows of its start
        until then."""
        from utk_curio.backend.app.agents.application.solve import verified_loop
        from utk_curio.backend.app.agents.application.turns import grounding
        from utk_curio.backend.app.agents.domain import agent_text

        h = _his_dataflow(client, people, monkeypatch, named=NOWHERE)
        _the_loaders_finder(h)
        _the_start_cannot_read_the_listing(monkeypatch)
        down = {"now": True}
        read_again, rounds = grounding._listing_read_again, verified_loop.VerifiedRounds.__init__

        def _listing_read_again(*args, **kwargs):
            return None if down["now"] else read_again(*args, **kwargs)

        def _the_rounds_start(self, *args, **kwargs):
            down["now"] = False
            rounds(self, *args, **kwargs)

        monkeypatch.setattr(grounding, "_listing_read_again", _listing_read_again)
        monkeypatch.setattr(verified_loop.VerifiedRounds, "__init__", _the_rounds_start)
        before = len(h.discover_calls)
        _his_solve_of_the_loader(h, asked_by)
        assert len(h.discover_calls) == before + 1, (before, len(h.discover_calls))
        catalog = _inputs(h.discover_calls[-1]).get("catalog") or {}
        rows = [row.get("id") for row in catalog.get("rows") or []]
        assert catalog.get("note") == agent_text.message("dataset.catalog-listed"), catalog
        assert people[3] in rows, rows


class TestTheBatchsReaderOfTheListing:
    """Step 5.36 of the agent chat plan, from #1698's review: the reader of
    the Data Catalog a Solve batch hands its rounds
    (``SolveBatch._read_again_one_at_a_time``) had no test of its own."""

    @staticmethod
    def _batch(monkeypatch, base, **batch):
        import threading

        from utk_curio.backend.app.agents.application.solve import batch as batch_mod

        monkeypatch.setattr(batch_mod.agents_roster, "_roster_templates", lambda user_key, project_id: {})
        return batch_mod.SolveBatch(
            "u", "p", "a", None, [], {}, None, "agent.curio.dataflow-builder@1", None, "x", threading.Event(),
            grounding_base=base, verify=False, collections={}, dataset_paths={}, **batch,
        )

    @pytest.mark.parametrize("base_read", [False, True], ids=["the base unread too", "the base read"])
    def test_rows_that_cannot_be_read_are_read_again_before_the_next_nodes_work(
        self, monkeypatch, tmp_curio, base_read
    ):
        """From this PR's reviews: a Solve whose start could not read its
        Finders' rows, and perhaps its grounding base, reads the listing again
        before a node's work while either is unavailable. A read whose rows
        read fails keeps the listing and leaves the rows unavailable, so the
        next node's start reads them again, and its Finder is shown them. The
        first review's head kept the listing and read no more, so every
        Finder of the pass was told the catalog was unavailable; main read
        neither again in the pass."""
        from utk_curio.backend.app.agents.application.turns import grounding

        item = {"id": "imported.x0b0b0b0b0b01", "title": "Rows", "format": "csv", "installed": True}
        # The rows read fails once, then works.
        rows_failing = [True, False]

        def _rows(user_key, project_id, *, user=None):
            # A read that fails gives no rows, told apart from a listing with none.
            return grounding.UnavailableRows() if rows_failing.pop(0) else [{"id": item["id"], "name": "Rows"}]

        monkeypatch.setattr(grounding, "_catalog_listing_items", lambda project_id, user=None: [dict(item)])
        monkeypatch.setattr(grounding, "_catalog_rows_for_discovery", _rows)
        batch = self._batch(monkeypatch, {"read_catalog": lambda: None, "catalog_read": base_read},
                            catalog_rows=grounding.UnavailableRows(), acting_user=object())
        batch._the_listing_before_the_rounds()
        assert (batch.solve_ground.get("catalog_read"), batch.catalog_rows) == (True, []), batch.solve_ground
        assert grounding.rows_unavailable(batch.catalog_rows), batch.catalog_rows
        batch._the_listing_before_the_rounds()
        assert [row.get("id") for row in batch.catalog_rows] == [item["id"]], batch.catalog_rows
        assert rows_failing == [], "the rows were not read again before the next node's work"

    @pytest.mark.parametrize("start", ["read", "unread"])
    def test_a_later_pass_keeps_the_listing_when_its_rows_cannot_be_read(self, monkeypatch, tmp_curio, start):
        """From this PR's delta review: from its second pass on, a Solve
        reads the listing again for each pass, and keeps what the listing
        holds now whatever its Finders' rows read gives, as main does; rows
        that cannot be read stay as they were. The delta review's branch kept
        nothing when the rows read failed, so the pass decided on the base its
        start left, without a dataset added since."""
        from utk_curio.backend.app.agents.application.turns import grounding

        first = {"id": "imported.x0b0b0b0b0b01", "title": "Rows", "format": "csv", "installed": True}
        added = {"id": "imported.x0b0b0b0b0b02", "title": "More rows", "format": "csv", "installed": True}
        monkeypatch.setattr(grounding, "_catalog_listing_items",
                            lambda project_id, user=None: [dict(first), dict(added)])
        monkeypatch.setattr(grounding, "_catalog_rows_for_discovery",
                            lambda user_key, project_id, *, user=None: grounding.UnavailableRows())
        base = {"read_catalog": lambda: None, "catalog_read": start == "read",
                "catalog_ids": {first["id"]: "ref"} if start == "read" else {}}
        batch = self._batch(monkeypatch, base, catalog_rows=grounding.UnavailableRows(), acting_user=object())
        batch._read_the_data_catalog_again()
        assert batch.solve_ground.get("catalog_read") is True, batch.solve_ground
        assert sorted(batch.solve_ground.get("catalog_ids") or {}) == [first["id"], added["id"]], batch.solve_ground
        assert batch.catalog_rows == [], batch.catalog_rows
        assert grounding.rows_unavailable(batch.catalog_rows), batch.catalog_rows

    def test_it_reads_holding_the_batchs_lock(self, monkeypatch, tmp_curio):
        """While the reader reads, another thread cannot take the batch's lock
        over its database reads, and the base keeps all it held but the
        reader, which it wraps."""
        import threading

        listing = ({}, {"imported.x1": "ref"})
        other_took: list = []

        def _reader():
            def _try():
                took = batch.dataset_lookups.acquire(blocking=False)
                if took:
                    batch.dataset_lookups.release()
                other_took.append(took)

            other = threading.Thread(target=_try)
            other.start()
            other.join(10)
            return listing

        batch = self._batch(monkeypatch, {"read_catalog": _reader, "catalog_read": True, "texts": ["t"]})
        read = batch.solve_ground["read_catalog"]
        assert {k: v for k, v in batch.solve_ground.items() if k != "read_catalog"} == {
            "catalog_read": True, "texts": ["t"]}
        assert read is not _reader
        assert read() == listing
        assert other_took == [False], other_took

    def test_it_reads_on_a_thread_that_holds_the_batchs_lock(self, monkeypatch, tmp_curio):
        """A thread that holds the batch's lock reads too: the lock is the one
        its pool's lookups take inside one another (``run_text.carrying``)."""
        import threading

        listing = ({}, {"imported.x1": "ref"})
        batch = self._batch(monkeypatch, {"read_catalog": lambda: listing, "catalog_read": True})
        read = batch.solve_ground["read_catalog"]
        again: list = []

        def _holding():
            with batch.dataset_lookups:
                again.append(read())

        holder = threading.Thread(target=_holding, daemon=True)
        holder.start()
        holder.join(10)
        assert again == [listing], "a read on a thread that holds the batch's lock did not end"

    def test_a_read_the_rounds_make_that_works_is_the_batchs_too(self, monkeypatch, tmp_curio):
        """Step 5.39 of the agent chat plan, item 3, from #1700's Limits: the
        batch's read before a node's rounds fails, and the rounds' own read for
        their grounding context works a moment later
        (``grounding._grounding_catalog``). That read decides the node, and
        the batch keeps it, as it keeps a read that works before a node's
        rounds: the next node's start reads nothing. Main kept it for the node
        alone, so the next node's start read the listing again."""
        from utk_curio.backend.app.agents.application.turns import grounding

        item = {"id": "imported.x0b0b0b0b0b01", "title": "Rows", "format": "csv", "installed": True}
        reads: list = []

        def _items(project_id, user=None):
            # The first read fails, and every read after it works.
            reads.append(project_id)
            return None if len(reads) == 1 else [dict(item)]

        monkeypatch.setattr(grounding, "_catalog_listing_items", _items)
        base = {"catalog_read": False,
                "read_catalog": lambda: grounding._catalog_grounding_refs("p", grounding._catalog_listing_items("p"))}
        batch = self._batch(monkeypatch, base, catalog_rows=[{"id": item["id"], "name": "Rows"}],
                            acting_user=object())
        batch._the_listing_before_the_rounds()
        assert (len(reads), batch.solve_ground.get("catalog_read")) == (1, False), batch.solve_ground
        decided = grounding._grounding_catalog("p", batch.solve_ground)
        assert decided[2] and item["id"] in decided[1], decided
        assert batch.solve_ground.get("catalog_read") is True, batch.solve_ground
        assert item["id"] in (batch.solve_ground.get("catalog_ids") or {}), batch.solve_ground
        before = len(reads)
        batch._the_listing_before_the_rounds()
        assert len(reads) == before, reads

    def test_a_read_kept_while_a_nodes_dataflow_block_is_composed_fails_no_node(self, monkeypatch, tmp_curio):
        """From this PR's review: the batch keeps each node's dataflow block in
        its blocks, which a read of the listing that works sets anew
        (``_read_the_data_catalog_again``), and a round's own read now makes
        such a read on its node's thread while other nodes' threads work. A
        block was written into the batch's blocks and read back from them, so
        a read kept between the two raised KeyError, and the node failed as a
        solve worker error. The node gets the block it composed."""
        from utk_curio.backend.app.agents.application.solve import batch as batch_mod

        batch = self._batch(monkeypatch, {"catalog_read": True, "keys": "u"})
        monkeypatch.setattr(batch_mod.agents_dataflow_block, "compose", lambda *args, **kwargs: "the block")

        class _SetAnewOnceWritten(dict):
            """The batch's blocks, set anew by another node's read right after
            a block is written into them."""

            def __setitem__(self, key, value):
                super().__setitem__(key, value)
                batch.dataflow_blocks = {}

        batch.dataflow_blocks = _SetAnewOnceWritten()
        assert batch._dataflow_block("n1") == "the block"

    @pytest.mark.parametrize("who", ["a Solve", "Solve this node"])
    def test_a_listing_that_holds_no_dataset_is_not_read_again(self, monkeypatch, tmp_curio, who):
        """Step 5.39 of the agent chat plan, item 5, from #1700's second delta
        review: a Data Catalog listing that holds no dataset at all gives a
        Dataset Finder no rows. That read worked, and no node's start reads
        the listing and the rows again for it. Main read rows that are none as
        rows that could not be read, so each node's start read both again."""
        from utk_curio.backend.app.agents.application.solve import node_solve
        from utk_curio.backend.app.agents.application.turns import grounding

        reads: list = []
        monkeypatch.setattr(grounding, "_catalog_listing_items",
                            lambda project_id, user=None: reads.append("listing") or [])
        monkeypatch.setattr(grounding, "_catalog_rows_for_discovery",
                            lambda user_key, project_id, *, user=None: reads.append("rows") or [])
        base = {"read_catalog": lambda: ({}, {}), "catalog_read": True, "catalog_paths": {}, "catalog_ids": {}}
        if who == "a Solve":
            batch = self._batch(monkeypatch, base, catalog_rows=[], acting_user=object())
            batch._the_listing_before_the_rounds()
            batch._the_listing_before_the_rounds()
        else:
            node_solve._the_listing_before_the_rounds("u", "p", base, [], object())
        assert reads == [], reads
