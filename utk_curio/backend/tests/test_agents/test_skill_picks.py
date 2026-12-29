"""The skills a person's message needs, picked by the chat's own model before the turn's first round.

One request reads the message, what was said right before it, the names of
the skills the chat holds, and the names and descriptions of those it lists
and does not hold, in the words of ``frames.md``'s ``skill-pick``
(``application/skill_picks.py``). The turn holds those the answer names whole
from its first round, on either protocol, and its list reads under
``skill-catalog-picked``. The next message is picked for anew: no later turn
holds what this one's was given. It is asked once the turn is admitted, for a
message a person wrote alone, while the chat has a skill left to pick. One
that fails, names no skill it was given, waits too long, or ends at Stop or at
the turn's clock leaves the turn as it was: the list under its own words, and
nothing said in the chat. So does none asked, on an endpoint the pick does not
suit (``test_spared_endpoints.py``).

The model is Curio's scripted one (``testing_provider``), which answers a pick
apart from its queues: ``none``, unless a test scripts its answer
(``push_picks``). The rest of the suite asks for no pick (the root conftest's
``_no_skill_picked``); here ``picking`` has it asked as Curio asks it.
"""

from __future__ import annotations

import json
import logging
import re
import time

import pytest

from utk_curio.backend.app.agents.application import skill_picks, skill_runs
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.turns import turn_loop
from utk_curio.backend.app.agents.domain import agent_text, builtin, skills
from utk_curio.backend.app.agents.infrastructure import providers, testing_provider
from utk_curio.backend.app.agents.repositories import ledger, sessions
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support import short_keys
from utk_curio.backend.tests.test_agents.test_calls_end_at_stop_and_clock import (  # noqa: F401 - slow is a fixture
    ALICE,
    BOUND_S,
    HOLD,
    HOLD_MAX_S,
    WAIT_S,
    _Asked,
    _Clock,
    _deadline_line,
    _held,
    _session,
    slow,
)
from utk_curio.backend.tests.test_agents.test_delegation import _delegate_tail
from utk_curio.backend.tests.test_agents.test_skill_runs import (  # noqa: F401 - scripted is a fixture
    CA,
    CORE,
    ENDPOINT,
    NB,
    NB_INSTRUCTION,
    NB_SKILLS,
    _attach,
    _listed,
    _project,
    _read,
    _run,
    _run_calls,
    _slot,
    _turns,
    _user_agent,
    _wrapped,
    scripted,
)
from utk_curio.backend.tests.test_agents.test_turn_jobs import flow  # noqa: F401 - a fixture, which slow takes
from utk_curio.backend.tests.test_agents.test_turn_until_answer import TOO_LONG
from utk_curio.common import redaction

#: The pick as Curio asks it, read as this module is imported, before the
#: suite's conftest puts its stand-in in its place for each test.
REAL_PICK = skill_picks.pick
#: A message that holds none of the words a skill names (``curio-asks``).
MESSAGE = "Let people set the year the chart shows"
#: What the Node Builder's chat on the canvas lists and does not hold.
OFFERED = [name for name in NB_SKILLS if name not in NB_INSTRUCTION]


@pytest.fixture()
def picking(monkeypatch):
    """Each person's message asked about as Curio asks it, of the scripted
    model, whose held calls wait HOLD_MAX_S at most."""
    monkeypatch.setattr(skill_picks, "pick", REAL_PICK)
    monkeypatch.setattr(testing_provider, "HOLD_MAX_S", HOLD_MAX_S)


@pytest.fixture()
def chat(client, tmp_curio, scripted):  # noqa: F811 - the fixture imported above
    """The Node Builder on the canvas of an empty dataflow, on the scripted
    model: the client, the owner's headers, the dataflow and the attachment."""
    pid = _project(client, scripted)
    return client, scripted, pid, _attach(client, scripted, pid, NB)


def _section(name: str) -> str:
    return agent_text.section(builtin.FRAMES_FILE, name)


def _read_by(request: list) -> dict:
    """What one pick read: its only message is ``skill-pick`` with, in their
    places, the ``skills`` to pick from, those the chat has ``held`` so far,
    what was said ``before`` the message (None for nothing) and the
    ``message``, and nothing else."""
    (only,) = request
    assert set(only) == {"role", "content"} and only["role"] == "user", only
    opening, after = _section("skill-pick").split("{skills}{beside}")
    between, ending = after.split("{message}")
    text = only["content"]
    assert text.startswith(opening + "<available_skills>\n") and text.endswith(ending), text
    listed, _, rest = text[len(opening):-len(ending)].partition("\n</available_skills>")
    beside, _, message = rest.partition(between)
    holds, told, before = beside.partition("\n\n" + _section("skill-pick-before").removesuffix("{said}"))
    named, end = _section("skill-pick-held").split("{names}")
    if holds:
        assert holds.startswith(f"\n\n{named}") and holds.endswith(end), holds
        holds = holds.removeprefix(f"\n\n{named}").removesuffix(end)
    return {"skills": _listed(listed), "held": holds.split(", ") if holds else [],
            "before": before if told else None, "message": message}


def _asked_of(request: list) -> tuple[list[str], str]:
    """The skills one pick chose from, and the message (:func:`_read_by`)."""
    read = _read_by(request)
    return read["skills"], read["message"]


def _picks_asked() -> list[tuple[list[str], str]]:
    return [_asked_of(request) for request in testing_provider.picks()]


def _held_by(call: list) -> list[str]:
    """The skills the system turn of the model's *call* holds beyond its preamble's."""
    return _wrapped(_slot(call[0], "skills"))


def _list_words(call: list) -> str:
    """The words over the skills the system turn of the model's *call* lists."""
    return _slot(call[0], "skill-catalog").split("\n\n<available_skills>\n")[0]


def _pins(client, headers, pid, att) -> dict:
    return _turns(client, headers, pid, att)[-1]["execution"]["pins"]["skills"]


# --- What is asked, and what the turn then holds ------------------------------------------


@pytest.mark.parametrize("native", [False, True], ids=["fenced", "native"])
def test_the_model_is_asked_which_skills_a_message_needs_and_the_turn_holds_them_from_its_first_round(
        chat, picking, native):
    """The Node Builder's model is asked about the person's message and the
    skills its chat lists and does not hold. It names two: the turn's first
    call holds both whole, after those its instruction names, in the answer's
    order, under a list that has the other skills loaded only for what the
    work turns out to need. The record and the answer say they were picked."""
    client, headers, pid, att = chat
    if native:
        testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_picks("widgets\nselection-chips")
    testing_provider.push_reply("Done.")
    payload = _run(client, headers, pid, att, MESSAGE)
    assert [_read_by(request) for request in testing_provider.picks()] == [
        {"skills": OFFERED, "held": [*CORE, *NB_INSTRUCTION], "before": None, "message": MESSAGE}]
    (call,) = _run_calls()
    assert bool(testing_provider.offered()[0]["tools"]) is native
    assert _held_by(call) == [*NB_INSTRUCTION, "widgets", "selection-chips"]
    assert _list_words(call) == _section("skill-catalog-picked") != _section("skill-catalog")
    assert _listed(_slot(call[0], "skill-catalog")) == NB_SKILLS
    assert call[-1]["content"] == MESSAGE and payload["reply"] == "Done."
    held = {"handed": NB_INSTRUCTION, "picked": ["widgets", "selection-chips"]}
    assert payload["skills"] == held and "skillsLoaded" not in payload
    assert _pins(client, headers, pid, att) == {"catalog": NB_SKILLS, **held}


def test_the_list_a_pick_reads_gives_each_skill_the_description_the_chats_own_list_does(chat, picking):
    client, headers, pid, att = chat
    testing_provider.push_reply("Done.")
    _run(client, headers, pid, att, MESSAGE)

    def entries(text: str) -> dict[str, str]:
        found = re.findall(r"  <skill>\n.*?\n  </skill>", text, re.DOTALL)
        return dict(zip(_listed(text), found, strict=True))

    ((only,),) = testing_provider.picks()
    in_the_chat = entries(_slot(_run_calls()[0][0], "skill-catalog"))
    assert list(in_the_chat) == NB_SKILLS and all("<description>" in entry for entry in in_the_chat.values())
    assert entries(only["content"]) == {name: in_the_chat[name] for name in OFFERED}


def test_the_turn_asked_again_on_the_fenced_protocol_holds_the_picked_skills_too(chat, picking):
    """The model refuses the native tools of the turn's first call, without
    the picked skills too, and the round is asked again on the fenced
    protocol: the first system turn and the last hold what was picked, and
    the message is asked about once. Each refusal is in
    ``test_refused_picks.py``."""
    client, headers, pid, att = chat
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_picks("widgets")
    refused = {"error": "tools are not supported", "status": 400}
    testing_provider.push_replies(refused, refused, "Done.")
    payload = _run(client, headers, pid, att, MESSAGE)
    native, without, fenced = _run_calls()
    assert [bool(offer["tools"]) for offer in testing_provider.offered()[:3]] == [True, True, False]
    for call in (native, fenced):
        assert _held_by(call) == [*NB_INSTRUCTION, "widgets"]
        assert _list_words(call) == _section("skill-catalog-picked")
    assert _held_by(without) == NB_INSTRUCTION and _list_words(without) == _section("skill-catalog")
    assert payload["reply"] == "Done." and len(testing_provider.picks()) == 1
    assert payload["skills"]["picked"] == ["widgets"]


@pytest.mark.parametrize("answer", ["none", "reuse-first", "nodes\ndata-sources"])
def test_a_message_that_needs_no_skill_is_handed_none_and_opens_none_for_nothing(chat, picking, answer):
    """The answer is ``none``, or names only skills the chat holds, which is
    an answer: the turn holds what it held, under the list's words that
    follow a pick."""
    client, headers, pid, att = chat
    testing_provider.push_picks(answer)
    testing_provider.push_reply("You are welcome.")
    payload = _run(client, headers, pid, att, "Thanks!")
    (call,) = _run_calls()
    assert _held_by(call) == NB_INSTRUCTION
    assert _list_words(call) == _section("skill-catalog-picked")
    assert payload["skills"] == {"handed": NB_INSTRUCTION}
    assert _pins(client, headers, pid, att) == {"catalog": NB_SKILLS, "handed": NB_INSTRUCTION}


def test_a_turn_holds_four_picked_skills_at_most_the_first_the_answer_names(chat, picking):
    client, headers, pid, att = chat
    testing_provider.push_picks("provenance\nwidgets\nstreet-trees\nwidgets\ndashboards\nautark\nmap-edits")
    testing_provider.push_reply("Done.")
    payload = _run(client, headers, pid, att, MESSAGE)
    (call,) = _run_calls()
    picked = ["provenance", "widgets", "dashboards", "autark"]
    assert _held_by(call) == [*NB_INSTRUCTION, *picked]
    assert payload["skills"]["picked"] == picked
    assert skills.PICKED_MOST == 4 and "at most four" in _section("skill-pick")


@pytest.mark.parametrize("answer, picked", [
    ("widgets", ["widgets"]),
    ("scenarios\nwidgets\n", ["scenarios", "widgets"]),
    ("- widgets\n- scenarios", ["widgets", "scenarios"]),
    ("1. `widgets`\n2. **scenarios**.", ["widgets", "scenarios"]),
    ("widgets, scenarios", ["widgets", "scenarios"]),
    ("widgets\nwidgets", ["widgets"]),
    ("widgets\nstreet-trees", ["widgets"]),
    ("Here they are:\nwidgets", ["widgets"]),
    ("widgets\nnone", ["widgets"]),
    ("none", []),
    ("None.", []),
    ("", None),
    (None, None),
    ("street-trees", None),
    ("Widgets", None),
    ("widget", None),
    ("The message needs the widgets skill.", None),
    ("None of them but widgets, scenarios too", None),
    # With why, in the tags of the list, or as a JSON list.
    ("widgets: it asks for a slider, not a map\nscenarios: it compares two", ["widgets", "scenarios"]),
    ("- **widgets:** it asks for a slider\n2. `scenarios`: two weeks", ["widgets", "scenarios"]),
    ("none: it is a thank-you", []),
    ("<name>widgets</name>\n<name>scenarios</name>", ["widgets", "scenarios"]),
    ('["widgets", "scenarios"]', ["widgets", "scenarios"]),
    ('```json\n[\n  "widgets",\n  "scenarios"\n]\n```', ["widgets", "scenarios"]),
    ("[]", []),
    ("The message needs this one: widgets", None),
    ("Skills: widgets, scenarios", None),
    # What a model thought in its text is no answer, finished or not.
    ("<think>\nWhich?\n- autark\n- scenarios\nOnly a slider.\n</think>\nwidgets", ["widgets"]),
    ("- autark\n- scenarios\n</think>\n\nnone", []),
    ("<think>\nautark\n</think>\n<think>\nscenarios\n</think>widgets", ["widgets"]),
    ("<think>\nWhich?\n- autark\n- scenarios", None),
    # A skill the chat holds is an answer, and no pick.
    ("nodes", []),
    ("nodes\nwidgets", ["widgets"]),
])
def test_an_answer_picks_the_names_it_was_offered_and_nothing_else(answer, picked):
    """Each name alone or with why after a colon, exactly, in the answer's
    order and once; a name in a sentence or in the model's thinking, or no
    name of the list, picks nothing."""
    assert skills.picked_in(answer, ["autark", "scenarios", "widgets"], ["nodes"]) == picked


# --- What stays as it was --------------------------------------------------------------------


def test_the_skills_a_message_names_or_asks_for_stay_as_they_are_and_out_of_the_picks_list(chat, picking):
    client, headers, pid, att = chat
    testing_provider.push_picks("map-edits")
    testing_provider.push_reply("Done.")
    message = "/provenance compare the two scenarios"
    payload = _run(client, headers, pid, att, message)
    assert _picks_asked() == [([name for name in OFFERED if name not in ("provenance", "scenarios")], message)]
    (call,) = _run_calls()
    assert _held_by(call) == [*NB_INSTRUCTION, "provenance", "scenarios", "map-edits"]
    assert payload["skills"] == {
        "handed": NB_INSTRUCTION, "named": ["provenance"], "asked": ["scenarios"], "picked": ["map-edits"]}


def test_the_turn_that_picked_a_skill_is_not_sent_it_again(chat, picking):
    """Loading it answers that the conversation has it, and loads nothing."""
    client, headers, pid, att = chat
    testing_provider.push_picks("widgets")
    testing_provider.push_replies(_read("widgets"), "Done.")
    first = _run(client, headers, pid, att, MESSAGE)
    again = _run_calls()[1][-1]["content"]
    assert agent_text.message("skills.already-loaded", name="widgets") in again and not _wrapped(again)
    assert "skillsLoaded" not in first


# --- One message at a time ---------------------------------------------------------------------


@pytest.mark.parametrize("native", [False, True], ids=["fenced", "native"])
def test_each_message_of_a_chat_is_picked_for_anew_and_its_turn_holds_no_pick_but_its_own(chat, picking, native):
    """Five messages of one chat. Each pick is offered every skill the chat
    does not hold, what an earlier message was given among them, and each
    turn's system turn holds what was picked for its own message alone. What
    the model loads by itself, what a message names and what it asks for stay
    for the rest of the chat. Each reply's line and its record name what was
    picked for its message."""
    client, headers, pid, att = chat
    # The message, its pick, what the turn's model loads, and what the message itself hands the chat.
    said = [
        (MESSAGE, ["widgets", "dashboards", "autark"], ["provenance"], {}),
        ("/map-edits lower the towers", ["selection-chips", "autark"], [], {"named": ["map-edits"]}),
        ("Compare the two scenarios", [], [], {"asked": ["scenarios"]}),
        ("Now the month too", ["widgets"], [], {}),
        ("Thanks!", [], [], {}),
    ]
    kept: list[str] = []
    for message, picked, loads, itself in said:
        testing_provider.reset()
        testing_provider.script_chat_capabilities(tools=native)
        testing_provider.push_picks("\n".join(picked) or "none")
        testing_provider.push_replies(*[_read(name) for name in loads], "Done.")
        payload = _run(client, headers, pid, att, message)
        own = [name for names in itself.values() for name in names]
        ((offered, _),) = _picks_asked()
        assert offered == [name for name in OFFERED if name not in (*kept, *own)], message
        for call in _run_calls()[:len(loads) + 1]:
            assert _held_by(call) == [*NB_INSTRUCTION, *kept, *own, *picked], message
        held = {"handed": NB_INSTRUCTION, **({"kept": list(kept)} if kept else {}), **itself,
                **({"picked": picked} if picked else {})}
        assert payload["skills"] == held and payload.get("skillsLoaded", []) == loads, message
        assert _pins(client, headers, pid, att) == {"catalog": NB_SKILLS, **held}
        kept += [*own, *loads]


#: A message, and an answer to it that the next message can take up in a few words.
FIRST = "What could I improve here?"
OFFER = "One of two things:\n1. a slider for the year;\n\n2. a page to share.\nWhich one?"


def test_a_pick_reads_what_was_said_right_before_its_message(chat, picking):
    """The last message a person wrote and the agent's answer to it, which
    tell what "the second one" is; of an answer that failed, the message
    alone. Neither a first message nor the turn's own requests change."""
    client, headers, pid, att = chat
    testing_provider.push_replies(OFFER, "A title")
    _run(client, headers, pid, att, FIRST)
    testing_provider.push_reply({"error": "the model is away", "status": 500})
    url = f"/api/agents/projects/{pid}/attachments/{att}/run"
    assert client.post(url, json={"message": "Yes, do the second one"}, headers=headers).status_code == 502
    testing_provider.push_reply("Done.")
    _run(client, headers, pid, att, "Try again")
    assert [(read["before"], read["message"]) for read in map(_read_by, testing_provider.picks())] == [
        (None, FIRST),
        (f"<person>\n{FIRST}\n</person>\n<agent>\n{OFFER}\n</agent>", "Yes, do the second one"),
        ("<person>\nYes, do the second one\n</person>", "Try again"),
    ]
    assert _run_calls()[-1][-1]["content"] == "Try again"


@pytest.mark.parametrize("turns, exchange", [
    ([], None),
    ([("agent", "Asked for a source.")], None),
    ([("user", "[Delegated by Dataflow Builder] Solve it"), ("agent", "Solved.")], None),
    ([("user", "One"), ("agent", "Done one."), ("user", "Two"), ("agent", "Done two.")], ("Two", "Done two.")),
    ([("user", "One"), ("agent", "Done."), ("agent", "Its source landed.")], ("One", "Done.")),
    ([("user", "One"), ("agent", "Done."), ("user", "[Delegated by Researcher] Two"), ("agent", "Three.")],
     ("One", "Done.")),
    ([("user", "One"), ("error", "(error) the model is away")], ("One", "")),
    ([("user", "One")], ("One", "")),
])
def test_an_exchange_is_a_persons_last_message_and_the_answer_to_it(turns, exchange):
    kept = [sessions.make_turn("agent" if role == "error" else role, text, error=role == "error")
            for role, text in turns]
    assert sessions.last_exchange(kept) == exchange


def _one_pick(message: str, before=None) -> dict:
    """What a pick for *message*, right after *before*, read (:func:`_read_by`)."""
    run = skill_runs.RunSkills(catalog=(skills.parse(skills.skills_dir() / "widgets"),))
    assert REAL_PICK(ENDPOINT, message, run, before=before) == []
    return _read_by(testing_provider.picks()[-1])


def test_a_long_message_and_what_came_before_it_are_read_from_their_starts_and_ends(tmp_curio):
    """A pasted table of 300,000 characters reaches the pick as at most 4,000
    of it, and each text said before as at most 600, a word never cut in two."""
    testing_provider.reset()
    rows = "\n".join(f"row{n} park{n % 5} trips{n * 7}" for n in range(12_000))
    asks, ends = "Which of these rows is wrong?", "And let people set the year"
    read = _one_pick(f"{asks}\n{rows}\n{ends}", (f"{asks} {rows}", f"{rows} {ends}"))
    message, (person, agent) = read["message"], re.fullmatch(
        r"<person>\n(.*)\n</person>\n<agent>\n(.*)\n</agent>", read["before"], re.DOTALL).groups()
    words = {*rows.split(), *asks.split(), *ends.split(), "…"}
    for text, limit in ((message, 4000), (person, 600), (agent, 600)):
        assert limit * 0.9 < len(text) <= limit + len(" … ") and text.count(" … ") == 1, (limit, len(text))
        assert set(text.split()) <= words, "a word of it was cut in two"
    assert message.startswith(f"{asks}\nrow0 ") and message.endswith(f" trips{11_999 * 7}\n{ends}")
    assert person.startswith(asks) and agent.endswith(ends)
    # A message that is short enough goes in whole, line breaks and all.
    assert _one_pick(f"{asks}\n\n{ends}") == {
        "skills": ["widgets"], "held": [], "before": None, "message": f"{asks}\n\n{ends}"}


@pytest.mark.parametrize("form", short_keys.CUT_FORMS)
@pytest.mark.parametrize("end", [False, True], ids=["its start", "its end"])
def test_no_cut_of_what_a_pick_reads_leaves_a_part_of_a_key(tmp_curio, form, end):
    testing_provider.reset()
    long = {limit: short_keys.at_the_cut(form, 20_000, limit // 2, end=end) for limit in (4000, 600)}
    with sink_keys.scope(also={"mine": short_keys.PLAIN_SHORT, "other": short_keys.LONG}):
        read = _one_pick(long[4000], (long[600], long[600]))
    for text in (read["message"], read["before"]):
        assert not redaction.holds(text, [short_keys.PLAIN_SHORT]) and "filler" in text, text[-120:]
        assert not short_keys.holds_a_part(text, short_keys.LONG), text[-120:]


# --- Who is asked, and when ------------------------------------------------------------------


def test_a_chat_with_no_skill_left_to_pick_is_asked_nothing(
        client, user_and_token, tmp_curio, scripted, picking):  # noqa: F811
    """An agent whose message names its only skill, and one that lists none:
    neither asks, and the list keeps its own words."""
    user, _ = user_and_token
    pid = _project(client, scripted)
    for agent_id, listed, message in (("agent.test.one-skill@1", ["map-edits"], "/map-edits lower the towers"),
                                      ("agent.test.no-skill@1", [], "Lower the towers")):
        coord = _user_agent(user, agent_id, preamble="curio:default_preamble.md", skills=listed)
        att = _attach(client, scripted, pid, coord)
        testing_provider.reset()
        testing_provider.push_reply("Done.")
        assert _run(client, scripted, pid, att, message)["reply"] == "Done."
        (call,) = _run_calls()
        assert testing_provider.picks() == [], agent_id
        if listed:
            assert _held_by(call) == listed and _list_words(call) == _section("skill-catalog")
        else:
            assert _slot(call[0], "skill-catalog") is None


def test_only_a_message_a_person_wrote_is_asked_about(
        client, user_and_token, tmp_curio, scripted, picking):  # noqa: F811
    """The Node Builder on the canvas hands a node's content to its own mode:
    the person's message is asked about, and the delegated run is not. Nor is
    a task the runtime records for a delegate, or the list of skills a chat's
    / menu shows."""
    pid = _project(client, scripted, nodes=[{"id": "n1", "type": CA, "content": "return 1", "x": 0, "y": 0}])
    att = _attach(client, scripted, pid, NB)
    testing_provider.push_replies(_delegate_tail(), "return 20", "Done.")
    assert _run(client, scripted, pid, att, "Fill the node").get("reply", "").endswith("Done.")
    _, delegated, _ = _run_calls()
    assert "[delegated task" in str(delegated[-1]["content"])
    assert [message for _, message in _picks_asked()] == ["Fill the node"]

    testing_provider.reset()
    shown = client.get(f"/api/agents/projects/{pid}/attachments/{att}/skills", headers=scripted)
    assert [row["name"] for row in shown.get_json()["skills"]] == NB_SKILLS
    run = skill_runs.RunSkills(catalog=(skills.parse(skills.skills_dir() / "widgets"),))
    assert REAL_PICK(ENDPOINT, f"{sessions.DELEGATED_TURN_PREFIX}Node Builder] Add a slider.", run) is None
    assert testing_provider.picks() == []
    assert REAL_PICK(ENDPOINT, "Add a slider.", run) == [] and len(testing_provider.picks()) == 1


def test_a_turn_that_is_not_admitted_asks_nothing(chat, picking, monkeypatch):
    client, headers, pid, att = chat

    def refuse(*_args, **_kwargs):
        raise AgentServiceError("no run is admitted now", status=429)

    monkeypatch.setattr(ledger, "reserve", refuse)
    resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run", json={"message": MESSAGE}, headers=headers)
    assert resp.status_code == 429, resp.get_data(as_text=True)
    assert (testing_provider.picks(), testing_provider.captured()) == ([], [])


# --- When it fails -----------------------------------------------------------------------------


def _streamed(client, headers, pid, att, message) -> list[tuple[str, dict]]:
    """The events of a streamed turn, what each says without its ids, its time
    and what it spent."""
    resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run/stream",
                       json={"message": message}, headers=headers)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    events = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        said = json.loads(lines["data"])
        for key in ("attachmentId", "executionId", "durationMs", "usage"):
            said.pop(key, None)
        events.append((lines["event"], said))
    return events


@pytest.mark.parametrize("answer", [
    pytest.param({"error": "the model is away", "status": 500}, id="an error"),
    pytest.param({"error": "no such request", "status": 400}, id="a refusal"),
    pytest.param(TOO_LONG, id="too long for its context window"),
    pytest.param("", id="empty"),
    pytest.param("The message needs the widgets skill.", id="a sentence"),
    pytest.param("street-trees\nsliders", id="names it was not offered"),
    pytest.param("<think>\nWhich?\n- widgets\n- dashboards", id="thinking it never finished"),
])
def test_a_pick_that_fails_leaves_the_turn_as_it_was_and_says_nothing(chat, monkeypatch, answer):
    """The same message to two chats of one agent, the second asked about and
    given no answer: the model reads the same messages, the chat tells the
    same events, and the two records hold the same skills."""
    client, headers, pid, att = chat
    turns = {}
    for attachment, pick in ((att, None), (_attach(client, headers, pid, NB), REAL_PICK)):
        testing_provider.reset()
        if pick is not None:
            monkeypatch.setattr(skill_picks, "pick", pick)
            testing_provider.push_picks(answer)
        testing_provider.push_reply("Done.")
        events = _streamed(client, headers, pid, attachment, MESSAGE)
        turns[pick] = ([[(message["role"], message["content"]) for message in call] for call in _run_calls()], events,
                       _pins(client, headers, pid, attachment))
        assert len(testing_provider.picks()) == (1 if pick else 0)
    assert turns[REAL_PICK] == turns[None]
    calls, events, held = turns[REAL_PICK]
    assert _section("skill-catalog") in calls[0][0][1] and _section("skill-catalog-picked") not in calls[0][0][1]
    assert held == {"catalog": NB_SKILLS, "handed": NB_INSTRUCTION}
    assert events[-1][0] == "done" and events[-1][1]["reply"] == "Done.", events


def test_a_turn_waits_twenty_seconds_for_its_pick_at_most(chat, picking, monkeypatch):
    """A model that does not answer the pick keeps the turn waiting its limit,
    20 seconds, here cut to a fraction of one: the call ends, and the turn
    goes on with its list as it was."""
    client, headers, pid, att = chat
    assert skill_picks.PICK_WAIT_S == 20.0
    monkeypatch.setattr(skill_picks, "PICK_WAIT_S", 0.3)
    testing_provider.push_picks({"hold": HOLD, "text": "widgets"})
    testing_provider.push_reply("Done.")
    began = time.monotonic()
    payload = _run(client, headers, pid, att, MESSAGE)
    assert time.monotonic() - began < BOUND_S, "the turn waited past its pick's limit"
    (call,) = _run_calls()
    assert _held_by(call) == NB_INSTRUCTION and _list_words(call) == _section("skill-catalog")
    assert payload["reply"] == "Done." and payload["skills"] == {"handed": NB_INSTRUCTION}


@pytest.mark.parametrize("ended_by", ["stop", "clock"])
@pytest.mark.parametrize("route", ["turns", "run"])
def test_stop_or_the_clock_ends_a_turn_that_waits_for_its_pick_within_seconds(
        slow, picking, monkeypatch, route, ended_by):  # noqa: F811 - the fixture imported above
    """alice asks the Node Builder on her sum, whose model is slow to answer
    the pick, and presses Stop, or the turn's clock runs out. The turn ends
    within BOUND_S, says why as any turn does, and asks its model for no
    round and no title."""
    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    testing_provider.push_picks({"hold": HOLD, "text": "map-edits"})
    testing_provider.push_reply("Not asked for.")
    asked = _Asked(slow, route, "Rewrite the sum.")
    try:
        assert _held(), "the pick was never asked"
        asked.end(clock)
        ended = asked.ended_within(BOUND_S)
    finally:
        testing_provider.release_holds()
        asked.ended_within(WAIT_S)
    assert ended, f"the turn went on {BOUND_S:g} s past its {ended_by}"
    assert testing_provider.captured() == [] and testing_provider.pending() == 1
    turn = _session(slow, ALICE)["turns"][-1]
    execution = turn["execution"]
    assert "picked" not in execution["pins"]["skills"], execution["pins"]["skills"]
    if ended_by == "stop":
        assert (execution["status"], execution["stoppedBy"]["name"]) == ("stopped", "Alice"), execution
    else:
        assert execution["endedBy"] == "clock" and turn["text"] == _deadline_line(), turn


def test_a_picked_skill_that_cannot_be_read_leaves_the_turn_as_it_was(chat, picking, monkeypatch, caplog):
    client, headers, pid, att = chat
    real = skill_runs.text_of

    def text_of(skill):
        if skill.name == "widgets":
            raise OSError("the skill's text could not be read")
        return real(skill)

    monkeypatch.setattr(skill_runs, "text_of", text_of)
    caplog.set_level(logging.WARNING, logger=turn_loop.__name__)
    testing_provider.push_picks("provenance\nwidgets")
    testing_provider.push_reply("Done.")
    payload = _run(client, headers, pid, att, MESSAGE)
    (call,) = _run_calls()
    assert _held_by(call) == NB_INSTRUCTION and _list_words(call) == _section("skill-catalog")
    assert payload["reply"] == "Done." and payload["skills"] == {"handed": NB_INSTRUCTION}
    logged = [str(record.exc_info[1]) for record in caplog.records if record.name == turn_loop.__name__]
    assert logged == ["the skill's text could not be read"]


# --- An endpoint it does not suit ----------------------------------------------------------------

#: What a server that gets too many requests answers, and one that fails.
BUSY = {"error": "too many requests", "status": 429}
AWAY = {"error": "the model is away", "status": 500}


@pytest.fixture()
def clock(monkeypatch):
    """The clock an endpoint is spared by, in seconds: ``clock[0]``."""
    now = [5_000.0]
    monkeypatch.setattr(providers, "_lookup_clock", lambda: now[0])
    return now


def _asked_about(chat) -> bool:
    """Send the chat a message, which its model answers: whether the model
    was asked for a pick first. A turn that was not goes on as one whose pick
    failed: the list under its own words, and no pick in its record."""
    client, headers, pid, att = chat
    before = len(testing_provider.picks())
    testing_provider.push_reply("Done.")
    payload = _run(client, headers, pid, att, MESSAGE)
    assert payload["reply"] == "Done."
    asked = len(testing_provider.picks()) - before
    if not asked:
        call = _run_calls()[-1]
        assert _held_by(call) == NB_INSTRUCTION and _list_words(call) == _section("skill-catalog")
        assert payload["skills"] == {"handed": NB_INSTRUCTION}
        assert _pins(client, headers, pid, att) == {"catalog": NB_SKILLS, "handed": NB_INSTRUCTION}
    return bool(asked)


@pytest.mark.parametrize("picks, replies", [
    pytest.param([BUSY], ["Done."], id="its pick"),
    pytest.param([], [BUSY], id="the turn"),
    pytest.param([], ["Done.", BUSY], id="its title"),
])
def test_after_a_429_the_next_messages_ask_for_no_pick_for_ten_minutes(chat, picking, clock, picks, replies):
    """Whichever request of a message met it."""
    client, headers, pid, att = chat
    testing_provider.push_picks(*picks)
    testing_provider.push_replies(*replies)
    url = f"/api/agents/projects/{pid}/attachments/{att}/run"
    client.post(url, json={"message": MESSAGE}, headers=headers)
    assert (len(testing_provider.picks()), testing_provider.pending()) == (1, 0)
    assert not _asked_about(chat)
    clock[0] += 599
    assert not _asked_about(chat)
    clock[0] += 1
    assert _asked_about(chat) and _asked_about(chat)


@pytest.mark.parametrize("unanswered", [
    pytest.param(AWAY, id="an error"),
    pytest.param("The message needs the widgets skill.", id="a sentence"),
    pytest.param({"hold": HOLD, "text": "widgets"}, id="not in time"),
])
def test_after_two_picks_in_a_row_with_no_answer_the_next_messages_ask_for_none(
        chat, picking, monkeypatch, clock, unanswered):
    """An answer between two begins the count again. Ten minutes on, a
    message asks for a pick again, and one more with no answer is enough."""
    monkeypatch.setattr(skill_picks, "PICK_WAIT_S", 0.3)
    testing_provider.push_picks(unanswered, "none", unanswered, AWAY)
    assert [_asked_about(chat) for _ in range(6)] == [True, True, True, True, False, False]
    clock[0] += 600
    testing_provider.push_picks(unanswered)
    assert [_asked_about(chat), _asked_about(chat)] == [True, False]
    clock[0] += 600
    assert [_asked_about(chat), _asked_about(chat)] == [True, True]


def test_a_pick_that_stop_or_the_clock_ended_says_nothing_of_its_endpoint(tmp_curio):
    testing_provider.reset()
    run = skill_runs.RunSkills(catalog=(skills.parse(skills.skills_dir() / "widgets"),))
    testing_provider.push_picks(*[{"hold": HOLD, "text": "widgets"}] * 3)
    for _ in range(3):
        with providers.bounded(lambda: True):
            assert REAL_PICK(ENDPOINT, MESSAGE, run) is None
    assert REAL_PICK(ENDPOINT, MESSAGE, run) == [] and len(testing_provider.picks()) == 4


# --- When the server refuses the request that holds them ------------------------------------------


@pytest.mark.parametrize("read_before", [False, True], ids=["the first request", "after two reads"])
def test_a_request_too_long_with_the_picked_skills_is_asked_without_them(chat, picking, read_before):
    """The model's server refuses the request as too long. A turn with older
    results leaves them out first; refused again, or with none, it is asked
    without the skills picked for it, under the list's own words, and
    answers. The conversation keeps none of them."""
    client, headers, pid, att = chat
    reads = [_read("provenance"), _read("dashboards")] if read_before else []
    testing_provider.push_picks("widgets")
    testing_provider.push_replies(*reads, *[TOO_LONG] * (2 if read_before else 1), "Done.")
    payload = _run(client, headers, pid, att, MESSAGE)
    calls = _run_calls()
    assert len(calls) == (5 if read_before else 2)
    assert [_held_by(call) for call in calls] == [
        *[[*NB_INSTRUCTION, "widgets"]] * (len(calls) - 1), NB_INSTRUCTION]
    assert _list_words(calls[-1]) == _section("skill-catalog")
    assert payload["reply"].endswith("Done.") and "picked" not in payload["skills"]
    assert "picked" not in _pins(client, headers, pid, att)

    testing_provider.reset()
    testing_provider.push_reply("Done again.")
    again = _run(client, headers, pid, att, "And now?")
    assert "widgets" not in again["skills"].get("kept", []), again["skills"]


def test_a_request_too_long_without_the_picked_skills_too_ends_the_turn(chat, picking):
    client, headers, pid, att = chat
    testing_provider.push_picks("widgets")
    testing_provider.push_replies(TOO_LONG, TOO_LONG, "Not asked for.")
    payload = _run(client, headers, pid, att, MESSAGE)
    assert payload["reply"] == agent_text.message("turn.ended-context-full")
    assert _turns(client, headers, pid, att)[-1]["execution"]["endedBy"] == "context"
    assert len(_run_calls()) == 2


# --- What it costs, and what is asked of a real model ----------------------------------------------


@pytest.mark.parametrize("answer", ["widgets", "none", "The message needs widgets."])
def test_what_a_pick_spends_is_the_turns_whatever_it_answered(chat, user_and_token, picking, answer):
    """The pick's tokens are in the turn's usage, as the chat and its record
    show it, and in the account's ledger, whose sum holds the title's call
    too. The pick is no reply of the turn's."""
    client, headers, pid, att = chat
    user, _ = user_and_token
    testing_provider.push_picks(answer, usage={"in": 900, "out": 5, "cacheRead": 800})
    testing_provider.push_reply("Done.", usage={"in": 100, "out": 20})
    testing_provider.push_reply("A chart by year", usage={"in": 3, "out": 1})
    payload = _run(client, headers, pid, att, MESSAGE)
    execution = _turns(client, headers, pid, att)[-1]["execution"]
    spent = {"inputTokens": 1000, "outputTokens": 25, "cacheReadTokens": 800}
    assert payload["usage"] == execution["usage"] == spent
    assert execution["rounds"] == 1
    counted = ledger.aggregates(_user_dir_key(user))
    assert (counted["runs"], counted["usage"]["inputTokens"], counted["usage"]["outputTokens"]) == (1, 1003, 26)


@pytest.mark.parametrize("answer, stop_reason, picked", [
    ("widgets\nscenarios", "stop", ["widgets", "scenarios"]),
    ("widgets\nscenarios", "length", ["widgets"]),
    ("widgets", "length", None),
])
def test_a_model_is_asked_in_one_short_request_with_room_to_think_and_no_tools(
        tmp_curio, monkeypatch, answer, stop_reason, picked):
    """A real provider's request carries a small output limit, the room a
    model that thinks gets on top of it, and no tools. The last line of a
    reply its server cut may be the start of another name, so it picks
    nothing."""
    asked = []

    def run_chat_turn(config, messages, **kwargs):
        asked.append((config, messages, dict(kwargs)))
        kwargs["usage_out"].update(inputTokens=7, outputTokens=3)
        return providers.ChatTurn(text=answer, stop_reason=stop_reason)

    monkeypatch.setattr(providers, "run_chat_turn", run_chat_turn)
    config = providers.ProviderConfig(api_key="", api_type="openai_compatible", base_url="http://model.invalid/v1",
                                      model="a-model")
    run = skill_runs.RunSkills(catalog=tuple(skills.parse(skills.skills_dir() / name)
                                             for name in ("widgets", "scenarios")))
    spent = {}
    assert REAL_PICK(config, MESSAGE, run, usage_out=spent) == picked
    ((on, messages, kwargs),) = asked
    assert on is config and _asked_of(messages) == (["widgets", "scenarios"], MESSAGE)
    assert kwargs == {"max_output_tokens": 96, "thinking_tokens": 1024, "usage_out": spent}
    assert spent == {"inputTokens": 7, "outputTokens": 3}


def test_the_room_lists_the_picked_skills_as_the_first_round_is_asked(chat, picking, monkeypatch):
    from utk_curio.backend.app.collaboration import agent_peers

    client, headers, pid, att = chat
    real, listed = providers.run_chat_turn, []

    def run_chat_turn(*args, **kwargs):
        peer = agent_peers.peer_of(pid, att)
        listed.append(list(peer.skills) if peer is not None else None)
        return real(*args, **kwargs)

    monkeypatch.setattr(providers, "run_chat_turn", run_chat_turn)
    testing_provider.push_picks("widgets")
    testing_provider.push_reply("Done.")
    _run(client, headers, pid, att, MESSAGE)
    assert listed[0] == [*NB_INSTRUCTION, "widgets"], listed


# --- The scripted model ------------------------------------------------------------------------------


def test_the_scripted_model_answers_a_pick_apart_from_its_queues(chat, picking):
    """A turn whose test scripted no pick is answered ``none`` for it, for no
    tokens: its replies answer its own calls alone, and what reached the
    model holds those calls alone."""
    client, headers, pid, att = chat
    testing_provider.push_replies("Done.", "A title", "Left over.")
    payload = _run(client, headers, pid, att, MESSAGE)
    assert payload["reply"] == "Done." and payload["usage"] == {
        "inputTokens": testing_provider.DEFAULT_USAGE["in"], "outputTokens": testing_provider.DEFAULT_USAGE["out"]}
    assert testing_provider.pending() == 1 and len(testing_provider.picks()) == 1
    for records in (testing_provider.captured(), testing_provider.calls(), testing_provider.offered()):
        assert len(records) == 2, records
    testing_provider.reset()
    assert testing_provider.picks() == []


def test_the_script_route_takes_the_answers_of_picks_and_says_what_each_asked(chat, picking):
    client, headers, pid, att = chat
    url = "/api/testing/agent-script"
    assert "picks" not in client.get(url).get_json()
    for body in ({"picks": "widgets"}, {"picks": [7]}, {"picks": [{"text": "widgets", "extra": 1}]}):
        assert client.post(url, json=body).status_code == 400, body
    pushed = client.post(url, json={"replies": ["Done."], "picks": ["widgets"]})
    assert pushed.status_code == 200 and pushed.get_json()["pending"] == 1
    assert _run(client, headers, pid, att, MESSAGE)["skills"]["picked"] == ["widgets"]
    read = client.get(url).get_json()
    assert [_asked_of(request) for request in read["picks"]] == [(OFFERED, MESSAGE)]
    assert len(read["captured"]) == 2, "the pick is among the turn's own calls"
    assert client.post(url, json={}).status_code == 200
    assert "picks" not in client.get(url).get_json()
