"""A list of data an agent offers is a card to pick from wherever it stands in its reply.

A Dataset Finder offers data as a block (``datasetCandidates``), and a model
may go on after it, to ask which one the person wants. The turn ends with the
list's card and the words around it all the same, whether the turn answers,
its server cuts it or its clock ends it once the reply is whole, and neither
its words nor its stream show the block's JSON. A reply that calls a tool too
is that call: its list stays lines to read, as does one the turn stops inside
or right after, whose rows nobody checked.

The forms the block comes in are ``test_content.py``'s. These turns run on
scripted replies, and offer a dataset the Data Catalog ships, so no portal is
asked anything.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests._support.agent_routes import READER, _write_reader
from utk_curio.backend.tests._support.candidate_blocks import AFTER, BEFORE, fenced
from utk_curio.backend.tests.test_agents import test_output_cap as cuts
from utk_curio.backend.tests.test_agents import test_rounds_that_change_nothing as scripted
from utk_curio.backend.tests.test_agents.test_rounds_that_change_nothing import headers  # noqa: F401 - a fixture

DATASET = "data.cityofchicago.neighborhoods"
ROW = {"name": "Chicago Neighborhoods", "sourceType": "catalog", "datasetId": DATASET,
       "fit": {"score": 90, "rationale": "Its 98 neighborhoods"}}
BODY = json.dumps({"datasetCandidates": {"lanes": {"catalog": [ROW]}}})
#: What a person reads of the row where no card shows it.
LINE = f"- Chicago Neighborhoods · catalog · {DATASET} · Its 98 neighborhoods"


def _offered(parts: list) -> list:
    """The datasets each card among a turn's *parts* offers."""
    return [[row["datasetId"] for row in part["lanes"]["catalog"]] for part in parts if part["type"] == "datasetCandidates"]


@pytest.mark.parametrize("path", scripted.PATHS)
@pytest.mark.parametrize("block", [fenced(BODY), fenced(BODY, "json"), fenced(BODY[:-2]), BODY],
                         ids=["curio-fence", "json-fence", "no-last-brackets", "no-fence"])
def test_a_list_with_words_after_it_is_the_turns_card(
        client, headers, user_and_token, alice_project, path, block):  # noqa: F811
    _write_reader(user_and_token[0])
    att = scripted._attach(client, headers, alice_project, READER)
    testing_provider.push_replies(f"{BEFORE}\n\n{block}\n\n{AFTER}", attachment=att)

    kind, ended, _streamed = scripted._ask(client, headers, alice_project, att, path)

    assert kind == "done", ended
    turn = scripted._last_turn(client, headers, alice_project, att)
    for words, parts in ((ended["reply"], ended["content"]), (turn["text"], turn["content"])):
        assert (words, _offered(parts)) == (f"{BEFORE}\n\n{AFTER}", [[DATASET]])


@pytest.mark.parametrize("path", scripted.PATHS)
def test_a_list_beside_a_call_stays_lines_to_read(
        client, headers, user_and_token, alice_project, path):  # noqa: F811
    """The round is its call, and the turn goes on: what it ends with offers
    the data, or not."""
    _write_reader(user_and_token[0])
    att = scripted._attach(client, headers, alice_project, READER)
    testing_provider.push_replies(
        {"text": f"{BEFORE}\n\n{fenced(BODY)}\n\nI look once more.", "toolCalls": [{"name": "dataflow.read", "arguments": {}}]},
        "It is as I said.", attachment=att,
    )

    kind, ended, _streamed = scripted._ask(client, headers, alice_project, att, path)

    assert kind == "done", ended
    assert ended["reply"] == f"{BEFORE}\n\n{LINE}\n\nI look once more.\n\nIt is as I said."
    assert _offered(ended["content"]) == []


def test_the_stream_shows_the_lists_rows_and_never_its_json(
        client, headers, user_and_token, alice_project, monkeypatch):  # noqa: F811
    """As the words after the list come, its rows are lines to read, until
    the turn ends with their card."""
    from utk_curio.backend.app.agents.infrastructure import providers

    written = f"{BEFORE}\n\n{fenced(BODY)}\n\n{AFTER}"
    pieces = [written[at:at + 7] for at in range(0, len(written), 7)]
    monkeypatch.setattr(providers, "stream_chat_turn", lambda config, messages, **kwargs: iter(pieces))
    _write_reader(user_and_token[0])
    att = scripted._attach(client, headers, alice_project, READER)

    kind, ended, streamed = scripted._ask(client, headers, alice_project, att, "run/stream")

    assert (kind, ended.get("reply")) == ("done", f"{BEFORE}\n\n{AFTER}"), ended
    assert streamed == f"{BEFORE}\n\n{LINE}\n\n{AFTER}"


@pytest.mark.parametrize("path", cuts.PATHS)
def test_a_turn_its_server_cuts_after_the_list_keeps_the_card(
        client, user_and_token, tmp_curio, alice_project, monkeypatch, path):
    cuts._CutAtItsLimit(monkeypatch, [f"{BEFORE}\n\n", fenced(BODY), "\n\nWhich one do y"], thinking=False)
    _, token = user_and_token
    att = cuts._attach(client, token, alice_project)

    ended = cuts._ended(client, token, alice_project, att, path)

    assert ended["cutAtOutputLimit"] is True and _offered(ended["content"]) == [[DATASET]]
    assert ended["reply"].startswith(f"{BEFORE}\n\nWhich one do y\n\n")


@pytest.mark.parametrize("path", cuts.PATHS)
def test_a_list_its_server_cuts_off_is_no_card_and_its_rows_stay(
        client, user_and_token, tmp_curio, alice_project, monkeypatch, path):
    """Its last row may be half written."""
    whole = json.dumps({"datasetCandidates": {"lanes": {"catalog": [ROW, {**ROW, "name": "Another"}]}}})
    written = whole[:whole.rindex(', "fit"')]
    cuts._CutAtItsLimit(monkeypatch, [f"{BEFORE}\n\n", f"```curio.v1\n{written}"], thinking=False)
    _, token = user_and_token
    att = cuts._attach(client, token, alice_project)

    ended = cuts._ended(client, token, alice_project, att, path)

    assert ended["cutAtOutputLimit"] is True and _offered(ended["content"]) == []
    assert ended["reply"].startswith(f"{BEFORE}\n\n{LINE}\n- Another · catalog · {DATASET}\n\n")


def test_a_turn_that_ends_while_its_model_writes_on_after_the_list_keeps_its_rows_to_read(
        client, user_and_token, tmp_curio, alice_project, monkeypatch):
    """By its clock, as by Stop: no row was checked yet, so none is offered."""
    from utk_curio.backend.app.agents.application.turns import policy
    from utk_curio.backend.app.agents.infrastructure import providers

    clock = {"now": 0.0}

    def writes_on(config, messages, **kwargs):
        yield from (f"{BEFORE}\n\n", fenced(BODY), "\n\nWhich one ")
        clock["now"] = float(policy.TURN_DEADLINE_S)
        yield "do you want to add?"

    monkeypatch.setattr(policy, "_turn_clock", lambda: clock["now"])
    monkeypatch.setattr(providers, "stream_chat_turn", writes_on)
    monkeypatch.setattr(providers, "run_chat_turn", lambda config, messages, **kwargs: "Title")
    _, token = user_and_token
    att = cuts._attach(client, token, alice_project)

    ended = cuts._ended(client, token, alice_project, att, "run/stream")

    assert ended["reply"].startswith(f"{BEFORE}\n\n{LINE}\n\nWhich one \n\n")
    assert _offered(ended["content"]) == []


@pytest.mark.parametrize("path", scripted.PATHS)
def test_a_turn_that_ends_as_the_lists_rows_are_checked_keeps_the_card(
        client, headers, user_and_token, alice_project, monkeypatch, path):  # noqa: F811
    """The reply was whole, and its card was checked as any is."""
    from utk_curio.backend.app.agents.application.turns import grounding, policy

    clock = {"now": 0.0}
    check = grounding._verify_candidate_parts

    def checked_as_the_clock_runs_out(parts, loop_ctx=None):
        check(parts, loop_ctx)
        clock["now"] = float(policy.TURN_DEADLINE_S)

    monkeypatch.setattr(policy, "_turn_clock", lambda: clock["now"])
    monkeypatch.setattr(grounding, "_verify_candidate_parts", checked_as_the_clock_runs_out)
    _write_reader(user_and_token[0])
    att = scripted._attach(client, headers, alice_project, READER)
    testing_provider.push_replies(f"{BEFORE}\n\n{fenced(BODY)}\n\n{AFTER}", attachment=att)

    kind, ended, _streamed = scripted._ask(client, headers, alice_project, att, path)

    assert kind == "done", ended
    assert ended["reply"].startswith(f"{BEFORE}\n\n{AFTER}\n\n") and _offered(ended["content"]) == [[DATASET]]
