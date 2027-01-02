"""Tests for the typed content-part contracts + structured-tail parser
(memo dev/39, DEC-043)."""

from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.tests._support import candidate_blocks


def _tail(payload: object) -> str:
    return f"```curio.v1\n{json.dumps(payload)}\n```"


PROMPTS = {"suggestedPrompts": {"primary": "Do the thing", "alternatives": ["Or this"]}}
CARDS = {"cards": [{"kind": "result", "title": "Created node"}]}
REPORT = {"report": {"verdict": "Not right", "findings": [{"kind": "problem", "title": "Every building has one color."}]}}
REQUEST = {"toolRequest": {"tool": "node.read", "params": {"nodeId": "map"}}}
DELEGATION = {"delegateRequest": {"capability": "node.kind.author", "inputs": {"look": "post-it"}}}
CANDIDATES = {"datasetCandidates": {"lanes": {"catalog": [
    {"name": "Trees", "sourceType": "catalog", "datasetId": "data.test.trees"}]}}}
#: The line a person reads of its row where no card shows it.
ITS_LINE = "- Trees · catalog · data.test.trees"
PLAN = {"dataflowPlan": {"goal": "Map the trees", "nodes": [
    {"ref": "a", "title": "Trees", "nodeType": "curio.builtin/python-computation", "intent": "Load the trees"}]}}


class TestSplitTail:
    def test_no_fence_returns_reply_untouched(self):
        assert content.split_tail("plain reply") == ("plain reply", None)

    def test_terminal_block_is_split(self):
        reply = "Here you go.\n\n" + _tail(PROMPTS)
        visible, body = content.split_tail(reply)
        assert visible == "Here you go."
        assert json.loads(body) == PROMPTS

    def test_trailing_whitespace_after_close_is_tolerated(self):
        reply = "Text\n" + _tail(PROMPTS) + "\n  \n"
        visible, body = content.split_tail(reply)
        assert visible == "Text"
        assert body is not None

    def test_mid_reply_block_is_body_text(self):
        reply = "Example:\n" + _tail(PROMPTS) + "\nAnd more prose after."
        assert content.split_tail(reply) == (reply, None)

    def test_reply_that_is_only_a_block(self):
        reply = _tail(PROMPTS)
        visible, body = content.split_tail(reply)
        assert visible == ""
        assert body is not None

    def test_unclosed_fence_is_not_a_tail(self):
        reply = "Text\n```curio.v1\n{\"suggestedPrompts\":"
        assert content.split_tail(reply) == (reply, None)

    def test_fence_not_at_line_start_is_not_a_tail(self):
        reply = "inline ```curio.v1\n{}\n```"
        assert content.split_tail(reply) == (reply, None)

    def test_last_terminal_block_wins_over_earlier_quoted_one(self):
        reply = "Syntax:\n" + _tail({"x": 1}) + "\nUse it like so.\n" + _tail(PROMPTS)
        visible, body = content.split_tail(reply)
        assert visible.endswith("Use it like so.")
        assert json.loads(body) == PROMPTS


class TestParseParts:
    def test_suggested_prompts_parse(self):
        parts = content.parse_parts(json.dumps(PROMPTS))
        assert parts == [
            {"type": "suggestedPrompts", "primary": "Do the thing", "alternatives": ["Or this"]}
        ]

    def test_alternatives_optional_and_deduped(self):
        payload = {
            "suggestedPrompts": {
                "primary": "P",
                "alternatives": ["A", "A", "P"],
            }
        }
        (part,) = content.parse_parts(json.dumps(payload))
        # Duplicates and primary-echoes are dropped, order kept.
        assert part["alternatives"] == ["A"]

    def test_cards_parse_in_order_before_prompts(self):
        payload = {
            "cards": [{"kind": "result", "title": "Created node", "lines": ["a", "b"]}],
            **PROMPTS,
        }
        parts = content.parse_parts(json.dumps(payload))
        assert [p["type"] for p in parts] == ["card", "suggestedPrompts"]
        assert parts[0] == {
            "type": "card",
            "kind": "result",
            "title": "Created node",
            "lines": ["a", "b"],
        }

    def test_card_lines_optional(self):
        payload = {"cards": [{"kind": "result", "title": "T"}]}
        (card,) = content.parse_parts(json.dumps(payload))
        assert card["lines"] == []

    def test_unknown_top_level_keys_are_ignored(self):
        payload = {**PROMPTS, "futurePartType": {"x": 1}}
        parts = content.parse_parts(json.dumps(payload))
        assert [p["type"] for p in parts] == ["suggestedPrompts"]

    def test_unknown_only_payload_is_invalid(self):
        assert content.parse_parts(json.dumps({"futurePartType": {}})) is None

    def test_bad_json_is_invalid(self):
        assert content.parse_parts("{not json") is None

    def test_non_object_payload_is_invalid(self):
        assert content.parse_parts(json.dumps([1, 2])) is None

    def test_bounds_primary_length(self):
        payload = {"suggestedPrompts": {"primary": "x" * 201}}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_bounds_alternative_count(self):
        payload = {"suggestedPrompts": {"primary": "P", "alternatives": ["a", "b", "c", "d"]}}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_bounds_empty_primary(self):
        payload = {"suggestedPrompts": {"primary": "   "}}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_bounds_card_count_and_fields(self):
        card = {"kind": "result", "title": "T"}
        assert content.parse_parts(json.dumps({"cards": [card] * 5})) is None
        assert content.parse_parts(json.dumps({"cards": [{"kind": "", "title": "T"}]})) is None
        assert (
            content.parse_parts(json.dumps({"cards": [{"kind": "k", "title": "x" * 121}]}))
            is None
        )
        assert (
            content.parse_parts(
                json.dumps({"cards": [{"kind": "k", "title": "T", "lines": ["y" * 301]}]})
            )
            is None
        )

    def test_bounds_block_size(self):
        payload = {"suggestedPrompts": {"primary": "P"}, "pad": "x" * 5000}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_one_malformed_known_part_invalidates_the_block(self):
        # Fail-open to text beats attaching half-validated content.
        payload = {
            "cards": [{"kind": "result", "title": "ok"}, {"kind": "bad"}],  # second lacks title
        }
        assert content.parse_parts(json.dumps(payload)) is None

    @pytest.mark.parametrize("payload", [PROMPTS, {**CARDS, **PROMPTS}, {**REPORT, **PROMPTS}], ids=["prompts", "cards", "report"])
    def test_a_block_that_only_shows_something_is_read_without_its_last_bracket(self, payload):
        """As a model wrote its follow-up prompts in 5 replies of the visual
        evaluation of 12-26 and the run after it: the chat showed them as
        code."""
        body = json.dumps(payload)
        whole = content.parse_parts(body)

        assert whole and content.parse_parts(body[:-1]) == whole
        assert content.parse_parts(body[:-2]) is None

    @pytest.mark.parametrize("payload", [
        REQUEST,
        DELEGATION,
        PLAN,
        CANDIDATES,
        {**PROMPTS, "futurePartType": {}},
    ], ids=["tool", "delegation", "plan", "candidates", "unknown-key"])
    def test_a_block_that_asks_for_something_is_never_mended(self, payload):
        """It is asked for again, with what is wrong with it."""
        body = json.dumps(payload)

        assert content.parse_parts(body)
        assert content.parse_parts(body[:-1]) is None

    @pytest.mark.parametrize("held", [REPORT, CANDIDATES], ids=["a-report", "candidates"])
    def test_a_block_that_misses_an_earlier_bracket_is_not_mended(self, held):
        """One more at its end would put the second part inside the first,
        where nothing reads it: the block stays as the model wrote it."""
        body = json.dumps(PROMPTS)[:-2] + ", " + json.dumps(held)[1:]

        assert list(json.loads(body + "}")) == ["suggestedPrompts"]
        assert content.parse_parts(body) is None


class TestToolRequestPart:
    """toolRequest parsing (memo dev/41): one per reply, exclusive, bounded."""

    def test_valid_tool_request_parses(self):
        parts = content.parse_parts(
            json.dumps({"toolRequest": {"tool": "dataflow.read", "params": {}}})
        )
        assert parts == [{"type": "toolRequest", "tool": "dataflow.read", "params": {}}]

    def test_params_default_to_empty_object(self):
        (part,) = content.parse_parts(json.dumps({"toolRequest": {"tool": "node.read"}}))
        assert part["params"] == {}

    def test_tool_id_grammar_enforced(self):
        for bad in ("Read", "dataflow", "dataflow/read", "dataflow_read"):
            assert content.parse_parts(json.dumps({"toolRequest": {"tool": bad}})) is None

    def test_params_size_bounded(self):
        payload = {"toolRequest": {"tool": "node.read", "params": {"x": "y" * 2000}}}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_request_is_exclusive_other_parts_dropped(self):
        # A request turn is a request turn (dev/41 §4.1).
        payload = {
            "toolRequest": {"tool": "dataflow.read", "params": {}},
            **PROMPTS,
        }
        parts = content.parse_parts(json.dumps(payload))
        assert [p["type"] for p in parts] == ["toolRequest"]

    def test_malformed_request_invalidates_the_block(self):
        payload = {"toolRequest": {"params": {}}, **PROMPTS}  # missing tool id
        assert content.parse_parts(json.dumps(payload)) is None

    def test_model_emitted_proposal_invalidates_the_block(self):
        # The review flow can never be spoofed from the tail (dev/41 §4.1).
        for key in ("proposal", "proposals"):
            payload = {key: {"tool": "node.content.write"}, **PROMPTS}
            assert content.parse_parts(json.dumps(payload)) is None


class TestContentClassToolBudgets:
    """#245 — the mutate tools whose params carry a node's SOURCE.

    The parser refused at 1KB (``_TOOL_PARAMS_MAX_BYTES``) what the mints
    accept at ``PROPOSAL_CONTENT_MAX_CHARS`` (65536), so every non-trivial
    node.create failed open and the whole request rendered as raw JSON in the
    chat with no node and no review card. The budget is scoped to the CONTENT
    FIELD, never to the tool — the smuggling tests below are why.
    """

    def _request(self, tool, params):
        return json.dumps({"toolRequest": {"tool": tool, "params": params}})

    def test_node_create_content_gets_the_proposal_budget(self):
        body = self._request("node.create", {
            "nodeType": "curio.builtin/python-computation",
            "content": "x" * 20000, "title": "Loader", "goal": "load a CSV"})
        assert len(body.encode()) > content.TAIL_MAX_BYTES
        (part,) = content.parse_parts(body)
        assert part["tool"] == "node.create"
        assert len(part["params"]["content"]) == 20000  # byte-identical passthrough

    def test_content_over_the_mint_bound_is_refused(self):
        # Parser and mint now agree at ONE number, so an oversized body is a
        # correctable refusal rather than a silent fail-open leak.
        body = self._request("node.create", {
            "nodeType": "a/b", "content": "x" * (content.PROPOSAL_CONTENT_MAX_CHARS + 1)})
        assert content.parse_parts(body) is None

    def test_non_content_params_keep_a_classic_cap(self):
        # The whole reason the budget is field-scoped: a per-tool budget would
        # hand `pad` a 256KB allowance too.
        body = self._request("node.create", {"pad": "x" * 8000})
        assert content.parse_parts(body) is None

    def test_node_content_write_gets_it_too(self):
        (part,) = content.parse_parts(
            self._request("node.content.write", {"nodeId": "n1", "content": "z" * 20000}))
        assert part["tool"] == "node.content.write"

    def test_a_nested_content_field_is_lifted_by_its_path(self):
        # The content field is named by its path in the params, so a field
        # one level down is budgeted the same way, and the caller's params
        # are never mutated.
        params = {"template": {"label": "L", "content": "y" * 20000}, "pad": "p"}
        text, rest = content._pop_content_field(params, ("template", "content"))
        assert text == "y" * 20000
        assert rest == {"template": {"label": "L"}, "pad": "p"}
        assert params["template"]["content"] == "y" * 20000
        # An object or an array is lifted as the JSON text its node lands it
        # as, so a chart's or a map's document given as a value is budgeted as
        # content too; the caller's params are still never mutated.
        document = {"template": {"label": "L", "content": {"map": {"layerRefs": []}}}}
        assert content._pop_content_field(document, ("template", "content")) == (
            '{\n  "map": {\n    "layerRefs": []\n  }\n}', {"template": {"label": "L"}})
        assert document["template"]["content"] == {"map": {"layerRefs": []}}
        assert content._pop_content_field({"content": ["a"]}, ("content",)) == ('[\n  "a"\n]', {})
        # Any other wrong-typed field stays where it is, for the mint's own refusal.
        for value in (7, True, None):
            wrong = {"template": {"content": value}}
            assert content._pop_content_field(wrong, ("template", "content")) == (None, wrong)

    def test_wrong_typed_content_still_reaches_the_mint(self):
        # A content field the parser does not lift stays in the remainder, so
        # the mint's own refusal fires; an object is lifted and reaches the
        # mint too, which knows whether the node takes a JSON document.
        for value in ({"not": "a string"}, 7):
            assert content.parse_parts(self._request("node.create", {
                "nodeType": "a/b", "content": value})) is not None

    def test_a_document_given_as_an_object_gets_the_content_budget(self):
        """A map's document given as an object, as muse-glimmer gave Autark's
        in the 11-05 Skill evaluations pilot (CI run 41953187658), is budgeted
        as content, by the JSON text its node lands it as. Left among the other
        params, an object over the classic cap was refused as if the code were
        outside params.content."""
        document = {"map": {"layerRefs": [
            {"dataRef": f"layer_{i}", "style": {"opacity": 0.8, "fill": True}} for i in range(120)]}}
        params = {"nodeType": "curio.builtin/autk-grammar", "content": document}
        assert len(json.dumps(params).encode()) > content.TAIL_MAX_BYTES
        request, errors = content.parse_tool_request_verbose({"tool": "node.create", "params": params})
        assert errors == [], errors
        assert request["params"]["content"] == document  # the mint reads the value as it came
        (part,) = content.parse_parts(self._request("node.create", params))
        assert part["params"]["content"] == document
        # Over the mint's bound, by the same number, the error names the field.
        huge = {"title": "x" * content.PROPOSAL_CONTENT_MAX_CHARS}
        _, errors = content.parse_tool_request_verbose(
            {"tool": "node.content.write", "params": {"nodeId": "n1", "content": huge}})
        count = len(json.dumps(huge, indent=2, ensure_ascii=False))
        assert errors == [f"params.content is {count} chars (max {content.PROPOSAL_CONTENT_MAX_CHARS})"]

    def test_other_tools_are_byte_identical(self):
        assert content.parse_parts(self._request("node.read", {"x": "y" * 2000})) is None
        (part,) = content.parse_parts(self._request("node.create", {
            "nodeType": "a/b", "content": "print(1)"}))
        assert part["params"]["content"] == "print(1)"

    def test_smuggling_a_content_tool_name_stays_refused(self):
        payload = {"suggestedPrompts": {"primary": "P"},
                   "pad": '"node.create"' + "x" * 8000}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_verbose_errors_name_the_real_field_path(self):
        _, errors = content.parse_tool_request_verbose({
            "tool": "node.content.write",
            "params": {"nodeId": "n1", "content": "y" * (content.PROPOSAL_CONTENT_MAX_CHARS + 1)}})
        # The model cannot correct what the error does not name.
        assert errors and "params.content" in errors[0]
        _, errors = content.parse_tool_request_verbose({
            "tool": "node.create",
            "params": {"nodeType": "a/b", "content": "y", "pad": "x" * (content.TAIL_MAX_BYTES + 1)}})
        assert errors and "params.content" in errors[0] and "not in other fields" in errors[0]
        _, errors = content.parse_tool_request_verbose({"tool": "node.create", "params": []})
        assert errors == ["toolRequest.params must be an object"]

    def test_the_reported_leak_is_gone_end_to_end(self):
        # Issue #245's exact shape: prose, then the request block.
        body = self._request("node.create", {
            "nodeType": "curio.builtin/python-computation", "content": "x" * 20000})
        visible, parts = content.extract_content("I will add that node.\n\n"
                                                 f"```curio.v1\n{body}\n```")
        assert parts and parts[0]["tool"] == "node.create"
        assert "toolRequest" not in visible


class TestInstallNotesBudget:
    """package.install carries the findings that become notes once the
    package is enlisted, in ``params.notes``: they get a budget of their own,
    as node.create's content does, and the dirName and the reason keep the
    classic 1 KB."""

    def _notes(self, count, chars):
        return [{"title": f"Finding {i}", "content": "x" * chars, "color": "green"} for i in range(count)]

    def _params(self, **params):
        return {"dirName": "curio.notes@1", "reason": "the findings need a note template", **params}

    def test_ten_notes_of_600_characters_parse_whole(self):
        params = self._params(notes=self._notes(10, 600))
        body = json.dumps({"toolRequest": {"tool": "package.install", "params": params}})
        assert len(body.encode()) > content.TAIL_MAX_BYTES
        (part,) = content.parse_parts(body)
        assert part == {"type": "toolRequest", "tool": "package.install", "params": params}
        visible, parts = content.extract_content(f"I will install it.\n\n```curio.v1\n{body}\n```")
        assert [p["params"]["notes"] for p in parts] == [params["notes"]]
        assert "toolRequest" not in visible

    def test_notes_over_their_budget_are_refused_with_their_own_message(self):
        _, errors = content.parse_tool_request_verbose(
            {"tool": "package.install", "params": self._params(notes=self._notes(16, 3000))})
        assert len(errors) == 1 and errors[0].startswith("params.notes is "), errors

    def test_the_dirname_and_the_reason_keep_the_classic_cap(self):
        reason = "r" * 1100
        _, errors = content.parse_tool_request_verbose(
            {"tool": "package.install", "params": self._params(reason=reason, notes=self._notes(2, 100))})
        assert len(errors) == 1 and errors[0].startswith("the params other than params.notes are "), errors
        # With no notes, the request is the classic one, refused as before.
        _, errors = content.parse_tool_request_verbose(
            {"tool": "package.install", "params": self._params(reason=reason)})
        assert len(errors) == 1 and errors[0].startswith("toolRequest.params is "), errors


class TestSelectionValuesBudget:
    """view.select names rows by their key values: its values, and its
    where's value, the list an in compares with. Under the classic 1 KB cap a
    call held about 150 short keys, so a selection of the 200 keys a message
    carries failed at parse, and the tool's own cap of 10,000 values, whose
    refusal names the count, was never reached. The lists get the tail's
    largest budget; every other param keeps the classic cap."""

    LISTS = "params.values and params.where.value"

    def _request(self, **params):
        return {"tool": "view.select", "params": {"nodeId": "chart", **params}}

    def test_ten_thousand_and_one_values_reach_the_tool_whose_own_cap_refuses_them(self):
        request = self._request(values=list(range(10_001)))
        body = json.dumps({"toolRequest": request})
        assert content.TAIL_MAX_BYTES < len(body.encode()) <= content.PLAN_TAIL_MAX_BYTES
        (part,) = content.parse_parts(body)
        assert part == {"type": "toolRequest", **request}
        visible, parts = content.extract_content(f"I will select them.\n\n```curio.v1\n{body}\n```")
        assert [p["params"]["values"] for p in parts] == [list(range(10_001))]
        assert "toolRequest" not in visible

    def test_an_in_lists_values_get_the_budget_too(self):
        where = {"column": "building_id", "op": "in", "value": [f"building-{i}" for i in range(2_000)]}
        request = self._request(where=where)
        assert len(json.dumps(request).encode()) > content.TAIL_MAX_BYTES
        assert content.parse_tool_request_verbose(request) == ({"type": "toolRequest", **request}, [])
        (part,) = content.parse_parts(json.dumps({"toolRequest": request}))
        assert part["params"]["where"] == where

    def test_values_past_the_budget_are_refused_by_their_bytes(self):
        from utk_curio.backend.app.agents.domain import agent_text

        values = ["x" * 250] * 1_100
        assert content.parse_parts(json.dumps({"toolRequest": self._request(values=values)})) is None
        _, errors = content.parse_tool_request_verbose(self._request(values=values))
        assert errors == [agent_text.message(
            "request.values-too-big", lists=self.LISTS, values_bytes=len(json.dumps(values).encode()),
            max_bytes=content.PLAN_TAIL_MAX_BYTES)]

    def test_every_other_param_keeps_the_classic_cap(self):
        from utk_curio.backend.app.agents.domain import agent_text

        padded = "x" * 8000
        cases = [
            # A padded layer beside a list: the list is lifted, the layer is not.
            ({"layer": padded, "values": [1]}, {"nodeId": "chart", "layer": padded}),
            # A where whose value is no list keeps all of it beside the lists.
            ({"where": {"column": padded, "op": ">", "value": 1}},
             {"nodeId": "chart", "where": {"column": padded, "op": ">", "value": 1}}),
            # A where's in list is lifted, its padded column is not.
            ({"where": {"column": padded, "op": "in", "value": [1, 2]}},
             {"nodeId": "chart", "where": {"column": padded, "op": "in"}}),
            # Values given as a text are no list, so they stay beside them.
            ({"values": "1, " * 3000}, {"nodeId": "chart", "values": "1, " * 3000}),
        ]
        for params, rest in cases:
            request = self._request(**params)
            assert content.parse_parts(json.dumps({"toolRequest": request})) is None, params
            _, errors = content.parse_tool_request_verbose(request)
            assert errors == [agent_text.message(
                "request.params-beside-values-too-big", lists=self.LISTS, rest_bytes=len(json.dumps(rest).encode()),
                max_bytes=1024)], params

    def test_smuggling_the_tools_name_stays_refused(self):
        payload = {"suggestedPrompts": {"primary": "P"}, "pad": '"view.select"' + "x" * 8000}
        assert content.parse_parts(json.dumps(payload)) is None


class TestChecksBudget:
    """node.check's checks, and dataflow.try's, a map of such lists by node,
    get the budget a selection's values get, so an among check reaches its
    own cap of 1,000 values; the params beside them keep the classic cap."""

    AMONG = [{"check": "among", "column": "zone", "values": [f"zone-{i}" for i in range(1_000)]}]

    def test_an_among_checks_thousand_values_reach_each_tool(self):
        for request in (
            {"tool": "node.check", "params": {"nodeId": "heights", "checks": self.AMONG}},
            {"tool": "dataflow.try", "params": {"nodeIds": ["heights"], "checks": {"heights": self.AMONG}}},
        ):
            body = json.dumps({"toolRequest": request})
            assert content.TAIL_MAX_BYTES < len(body.encode()) <= content.PLAN_TAIL_MAX_BYTES
            (part,) = content.parse_parts(body)
            assert part == {"type": "toolRequest", **request}

    def test_a_tries_values_beside_its_checks_keep_the_classic_cap(self):
        from utk_curio.backend.app.agents.domain import agent_text

        values = {"grid": {"period": "x" * 2000}}
        request = {"tool": "dataflow.try", "params": {"nodeIds": ["grid"], "values": values,
                                                      "checks": {"grid": self.AMONG}}}

        assert content.parse_parts(json.dumps({"toolRequest": request})) is None
        _, errors = content.parse_tool_request_verbose(request)
        rest = {"nodeIds": ["grid"], "values": values}
        assert errors == [agent_text.message(
            "request.params-beside-checks-too-big", lists="params.checks", rest_bytes=len(json.dumps(rest).encode()),
            max_bytes=1024)]

    def test_checks_past_the_budget_are_refused_by_their_bytes(self):
        from utk_curio.backend.app.agents.domain import agent_text

        checks = [{"check": "among", "column": "zone", "values": ["x" * 250] * 1_000}] * 2
        request = {"tool": "node.check", "params": {"nodeId": "heights", "checks": checks}}

        assert content.parse_parts(json.dumps({"toolRequest": request})) is None
        _, errors = content.parse_tool_request_verbose(request)
        assert errors == [agent_text.message(
            "request.checks-too-big", lists="params.checks", values_bytes=len(json.dumps(checks).encode()),
            max_bytes=content.PLAN_TAIL_MAX_BYTES)]


class TestFixesBudget:
    """network.fix's fixes, and the places it leaves, name lines by their ids,
    and get the budget a selection's values get: a call of one fix more than
    the tool makes, its ids as long as a line's may be, reaches the tool,
    whose refusal names the count. The params beside them keep the classic cap."""

    LISTS = "params.fixes and params.left"
    LINE = "w" * 256

    def _request(self, fixes, **params):
        return {"tool": "network.fix", "params": {
            "nodeId": "walks-map", "fixes": [{"fix": "snap", "line": self.LINE, "to": self.LINE}] * fixes,
            "left": [{"lines": [self.LINE, self.LINE], "why": "cross on a bridge"}] * 20, **params}}

    def test_fifty_one_fixes_reach_the_tool_whose_own_cap_refuses_them(self):
        request = self._request(51)
        body = json.dumps({"toolRequest": request})
        assert content.TAIL_MAX_BYTES < len(body.encode()) <= content.PLAN_TAIL_MAX_BYTES
        (part,) = content.parse_parts(body)
        assert part == {"type": "toolRequest", **request}

    def test_fixes_past_the_budget_are_refused_by_their_bytes(self):
        from utk_curio.backend.app.agents.domain import agent_text

        request = self._request(500)
        assert content.parse_parts(json.dumps({"toolRequest": request})) is None
        _, errors = content.parse_tool_request_verbose(request)
        lists = [request["params"][name] for name in ("fixes", "left")]
        assert errors == [agent_text.message(
            "request.fixes-too-big", lists=self.LISTS, values_bytes=sum(len(json.dumps(one).encode()) for one in lists),
            max_bytes=content.PLAN_TAIL_MAX_BYTES)]

    def test_a_layer_beside_them_keeps_the_classic_cap(self):
        from utk_curio.backend.app.agents.domain import agent_text

        layer = "x" * 2000
        request = self._request(1, layer=layer)
        assert content.parse_parts(json.dumps({"toolRequest": request})) is None
        _, errors = content.parse_tool_request_verbose(request)
        rest = {"nodeId": "walks-map", "layer": layer}
        assert errors == [agent_text.message(
            "request.params-beside-fixes-too-big", lists=self.LISTS, rest_bytes=len(json.dumps(rest).encode()),
            max_bytes=1024)]


class TestTailInstruction:
    def test_grantless_instruction_is_byte_identical(self):
        # Regression pin (dev/41): runs without grants are unchanged from T2.
        assert content.tail_instruction() == content.tail_instruction()
        assert content.tail_instruction([]) == content.tail_instruction()

    def test_granted_instruction_enumerates_exactly_the_grants(self):
        text = content.tail_instruction(
            [("dataflow.read", "Read the saved spec."), ("node.read", "Read one node.")]
        )
        assert text.startswith(content.tail_instruction())
        assert "- dataflow.read: Read the saved spec." in text
        assert "- node.read: Read one node." in text
        assert '"toolRequest"' in text


class TestCandidatesInstruction:
    """An agent asked for datasetCandidates has to be shown the shape (#269).

    The Dataset Finder's intent names a "datasetCandidates block with two lanes",
    but the runtime tail only ever taught suggestedPrompts and toolRequest. With
    no schema to follow the model invented markup — XML in the reports — which is
    not a terminal curio.v1 fence, so the parser never saw it and the fail-open
    folded the raw tags into the visible transcript, losing the card entirely.
    """

    def test_a_catalog_searcher_is_shown_the_schema(self):
        text = content.tail_instruction(
            [("catalog.search", "Search the catalog."), ("dataset.install", "Install.")]
        )
        assert '"datasetCandidates"' in text
        assert '"lanes"' in text
        assert '"datasetId"' in text

    def test_other_agents_are_not(self):
        # Nothing should invite a card from an agent that cannot produce one.
        text = content.tail_instruction([("dataflow.read", "Read the saved spec.")])
        assert "datasetCandidates" not in text

    def test_grantless_runs_are_still_byte_identical(self):
        assert "datasetCandidates" not in content.tail_instruction()

    def test_the_documented_example_is_valid_json(self):
        # A schema the model cannot copy verbatim is worse than none.
        text = content.tail_instruction([("catalog.search", "Search the catalog.")])
        match = re.search(r'\{"datasetCandidates".*?\}\}\}', text, re.S)
        assert match is not None
        payload = json.loads(match.group(0))
        assert set(payload["datasetCandidates"]["lanes"]) == set(content._CANDIDATE_LANES)

    def test_the_documented_shape_is_what_the_parser_accepts(self):
        # Pins the schema against the parser, so the two cannot drift.
        parsed = content._parse_dataset_candidates(
            {
                "lanes": {
                    "external": [
                        {
                            "name": "Chicago boundaries",
                            "sourceType": "portal",
                            "url": "https://example.org/data",
                            "provider": "City of Chicago",
                            "format": "GeoJSON",
                            "coverage": "Chicago, 2020",
                            "requirement": "none",
                            "fit": {"score": 80, "rationale": "matches the area"},
                        }
                    ],
                    "catalog": [
                        {
                            "name": "Neighborhoods",
                            "datasetId": "data.cityofchicago.neighborhoods",
                            "sourceType": "catalog",
                            "installed": False,
                            "fit": {"score": 90, "rationale": "already local"},
                        }
                    ],
                }
            }
        )
        assert parsed is not None
        assert parsed["type"] == "datasetCandidates"

    def test_a_requirement_left_empty_as_the_prompt_asks_keeps_the_card(self):
        """What a Dataset Finder on dev answered about Paris. A photo needs
        nothing, so its requirement is empty, as the prompt asks. Its card was
        lost, and the chat showed the row as a line of text."""
        asked = content.tail_instruction([("discovery.search", "Search the portals.")])
        assert 'is empty ("") when it needs nothing' in asked
        row = {
            "name": "France Aerial Imagery (IGN BD ORTHO)", "sourceType": "discovery", "url": "https://www.ign.fr/",
            "provider": "Institut national de l'information géographique et forestière (IGN)",
            "format": "tiles (256 px, Web Mercator)",
            "coverage": "Mainland France and Corsica, including Paris; refreshed about every 3 years, 0.2 m pixels",
            "requirement": "",
            "fit": {"score": 95, "rationale": "Authoritative nationwide IGN orthophoto whose bounds fully contain "
                                              "Paris; the only imagery source here covering it."},
            "sourceId": "source.france.aerial-imagery@1", "resourceId": "photo",
        }
        card = _tail({"datasetCandidates": {"lanes": {"external": [row]}}})
        visible, parts = content.extract_content(f"I searched for aerial photography over Paris.\n\n{card}")
        assert visible == "I searched for aerial photography over Paris."
        del row["requirement"]
        assert parts == [{"type": "datasetCandidates", "lanes": {"external": [row], "catalog": []}}]

    def test_a_field_left_blank_is_a_field_left_out(self):
        def read(**fields):
            return content._parse_candidate_row({"name": "Trees", "sourceType": "portal", **fields}, "external")

        plain = read()
        assert plain == {"name": "Trees", "sourceType": "portal"}
        for field in ("url", "provider", "format", "coverage", "requirement"):
            assert read(**{field: ""}) == read(**{field: " "}) == plain, field
        assert read(sourceId="", resourceId="") == plain
        # What a row cannot do without, left blank, still refuses it.
        for blank in ({"name": ""}, {"sourceType": ""}, {"sourceId": "source.a.b@1", "resourceId": ""}):
            assert read(**blank) is None, blank


class TestProposalPart:
    def test_builder_shape_and_summary_bound(self):
        part = content.make_proposal_part(
            proposal_id="p1",
            tool="node.content.write",
            summary="x" * 300,
            preview="new content",
            pins={"nodeId": "n1", "contentSha256": "abc"},
        )
        assert part["type"] == "proposal"
        assert part["status"] == "pending"
        assert len(part["summary"]) == 200
        assert part["pins"] == {"nodeId": "n1", "contentSha256": "abc"}

    def test_what_a_delegations_card_says_is_cut_on_a_word_and_says_so(self):
        part = content.make_delegation_part(
            capability="package.build", coord="agent.test.writer@1", name="Writer", category="node", attachment_id=None,
            status="failed", summary="packaging failed: " + "a long reason " * 30,
        )
        assert part["summary"].startswith("packaging failed: a long") and part["summary"].endswith(("long…", "reason…", "a…"))
        assert 190 <= len(part["summary"]) <= 200

    def test_creation_pins_carry_node_type_only(self):
        # dev/48: node.create pins no digest — the id is server-minted at
        # apply; the template is re-validated there instead.
        part = content.make_proposal_part(
            proposal_id="p2",
            tool="node.create",
            summary="Create a new Python Computation node",
            preview="print('hi')",
            pins={"nodeType": "curio.builtin/python-computation"},
        )
        assert part["pins"] == {"nodeType": "curio.builtin/python-computation"}


class TestExtractContent:
    def test_valid_tail_is_stripped_and_typed(self):
        reply = "Answer.\n" + _tail(PROMPTS)
        visible, parts = content.extract_content(reply)
        assert visible == "Answer."
        assert parts[0]["type"] == "suggestedPrompts"

    def test_invalid_tail_stays_visible_verbatim(self):
        reply = "Answer.\n```curio.v1\n{broken\n```"
        visible, parts = content.extract_content(reply)
        assert visible == reply  # fail-open: nothing stripped, nothing lost
        assert parts == []

    def test_no_tail_passthrough(self):
        assert content.extract_content("plain") == ("plain", [])

    def test_reply_that_is_only_a_valid_block_yields_empty_text(self):
        visible, parts = content.extract_content(_tail(PROMPTS))
        assert visible == ""
        assert len(parts) == 1


class TestDecoratedDisplayParts:
    """dev/115 A3 — the live gemma4 shape (2026-09-08): the Dataset Finder
    answered with a candidates fence mid-reply and a suggestedPrompts fence
    last; only the terminal fence counted, so three external rows were folded
    into prose and never probed. Earlier VALID display blocks now merge with
    the terminal one; invalid ones stay text; requests keep the A10 rule."""

    CANDIDATES = (
        '{"datasetCandidates": {"lanes": {"external": [{"name": "Chicago Community Areas", '
        '"sourceType": "portal", "url": "https://data.cityofchicago.org/City-Government/Community-Areas/886-vY6S", '
        '"provider": "City of Chicago", "format": "GeoJSON/CSV", "coverage": "Chicago, IL", '
        '"requirement": "Open Data (None)", "fit": {"score": 100, "rationale": "Official geometry."}}], '
        '"catalog": []}}}'
    )

    def test_candidates_block_before_a_terminal_prompts_block_is_kept_and_stripped(self):
        reply = (
            "I searched the catalog; nothing matched. Candidates below.\n\n"
            f"```curio.v1\n{self.CANDIDATES}\n```\n\n"
            "Select a row and confirm.\n" + _tail(PROMPTS)
        )
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["datasetCandidates", "suggestedPrompts"]
        assert parts[0]["lanes"]["external"][0]["url"].startswith("https://data.cityofchicago.org/")
        assert "```" not in visible
        assert "Candidates below." in visible and "Select a row and confirm." in visible

    def test_the_terminal_prompts_block_wins_over_an_earlier_one(self):
        earlier = '{"suggestedPrompts": {"primary": "old"}}'
        reply = f"A.\n```curio.v1\n{earlier}\n```\nB.\n" + _tail(PROMPTS)
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["suggestedPrompts"]
        assert parts[0]["primary"] == PROMPTS["suggestedPrompts"]["primary"]
        assert visible == "A.\n\nB."

    def test_an_invalid_earlier_block_stays_visible_text(self):
        reply = "A.\n```curio.v1\n{broken\n```\n" + _tail(PROMPTS)
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["suggestedPrompts"]
        assert "{broken" in visible  # fail-open: never silently dropped

    def test_valid_candidates_survive_a_broken_terminal_prompts_block(self):
        # The second live shape: the model's follow-up prompt carried an
        # unescaped quote, so the terminal block was invalid JSON.
        broken = ('{"suggestedPrompts": {"primary": "I want the "Community Areas" dataset", '
                  '"alternatives": ["more"]}}')
        reply = (
            "Searched the catalog; nothing matched.\n\n"
            f"```curio.v1\n{self.CANDIDATES}\n```\n\nPick one.\n"
            f"```curio.v1\n{broken}\n```"
        )
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["datasetCandidates"]
        # The valid block left the text; the broken terminal block stays visible verbatim.
        assert self.CANDIDATES not in visible
        assert broken in visible
        assert "Pick one." in visible

    def test_a_broken_terminal_block_with_no_earlier_valid_block_is_still_fail_open(self):
        reply = "Answer.\n```curio.v1\n{broken\n```"
        assert content.extract_content(reply) == (reply, [])

    def test_a10_decorated_request_is_byte_unchanged(self):
        request = '{"toolRequest": {"tool": "catalog.search", "params": {}}}'
        reply = f"Searching.\n```curio.v1\n{request}\n```\n" + _tail(PROMPTS)
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["toolRequest"]
        assert visible == "Searching."


class TestCandidatesWhereverTheyStand:
    """A list of data is a card to pick from wherever it stands in its reply,
    whose words stay around it: a model that asked *Which one do you want to
    add?* after it left the person a few lines and nothing to pick.
    ``test_candidates_in_a_turn.py`` has the turns, and
    ``test_finder_found_nothing.py`` the other reader of these forms."""

    @pytest.mark.parametrize("place", candidate_blocks.PLACES)
    @pytest.mark.parametrize("form", candidate_blocks.READ)
    def test_a_list_in_any_form_is_a_card_and_the_words_around_it_stay(self, form, place):
        body = candidate_blocks.listed("New York State aerial photo", "United States aerial photo")
        reply, words = candidate_blocks.said(candidate_blocks.READ[form](body), place)

        assert content.extract_content(reply) == (words, content.parse_parts(body))

    @pytest.mark.parametrize("form, place", candidate_blocks.UNREAD_PLACES)
    def test_a_list_that_cannot_be_read_is_no_card_and_its_rows_stay_to_read(self, form, place):
        make, _why = candidate_blocks.UNREAD[form]
        body = candidate_blocks.listed("A photo", "Another photo", lane="catalog")
        reply, words = candidate_blocks.said(make(body), place)

        visible, parts = content.extract_content(reply)

        assert parts == []
        assert "A photo" in visible and all(line in visible for line in words.splitlines())
        # A fence of it is its rows, a line each.
        if form not in ("in-a-sentence", "no-datasetCandidates-around-it"):
            assert "```" not in visible and "datasetCandidates" not in visible

    @pytest.mark.parametrize("field", [
        {"fit": 90}, {"fit": {"score": "90", "rationale": "It covers it"}}, {"url": "discovery"}, {"requirement": False},
        {"sourceType": "spaceship"}, {"resourceId": None},
    ], ids=["fit-a-number", "score-in-quotes", "url-no-address", "requirement-false", "no-such-source-type", "half-a-pair"])
    @pytest.mark.parametrize("place", candidate_blocks.PLACES)
    def test_one_row_that_breaks_the_contract_costs_the_list_its_card(self, place, field):
        payload = json.loads(candidate_blocks.listed("A photo", "Another photo"))
        payload["datasetCandidates"]["lanes"]["external"][1].update(field)
        reply, words = candidate_blocks.said(_tail(payload), place)

        visible, parts = content.extract_content(reply)

        assert parts == []
        assert "\n- A photo · " in f"\n{visible}" and "\n- Another photo · " in visible
        assert all(line in visible for line in words.splitlines())

    @pytest.mark.parametrize("payload", [CANDIDATES, {**CANDIDATES, **PROMPTS}, {**CANDIDATES, "futurePartType": {}}],
                             ids=["alone", "beside-prompts", "beside-an-unknown-key"])
    def test_a_list_that_misses_only_brackets_at_its_end_is_a_card(self, payload):
        """Every row is there. One that misses more, or a bracket before
        others, is broken, and so is a plan's block that holds one."""
        body = json.dumps(payload)
        brackets = len(body) - len(body.rstrip("]}"))
        misplaced = f"{json.dumps(PROMPTS)[:-2]}, {json.dumps(CANDIDATES)[1:]}"

        assert brackets > 1
        for missing in range(brackets + 1):
            reply = f"A.\n\n{candidate_blocks.fenced(body[:len(body) - missing])}\n\nB."
            assert content.extract_content(reply) == ("A.\n\nB.", content.parse_parts(body)), missing
        for broken in (body[:-brackets - 1], body + "}", misplaced, json.dumps({**payload, **PLAN})[:-1]):
            assert content.extract_content(f"A.\n\n{candidate_blocks.fenced(broken)}\n\nB.")[1] == [], broken

    def test_what_its_block_shows_beside_it_comes_with_it(self):
        beside = {**CANDIDATES, **CARDS, **REPORT, **PROMPTS}

        assert content.extract_content(f"A.\n\n{_tail(beside)}\n\nB.") == ("A.\n\nB.", content.parse_parts(json.dumps(beside)))

    def test_the_replys_last_block_gives_its_follow_up_prompts_when_it_has_some(self):
        beside = {**CANDIDATES, "suggestedPrompts": {"primary": "Add the trees"}}
        [candidates] = content.parse_parts(json.dumps(CANDIDATES))
        [last] = content.parse_parts(json.dumps(PROMPTS))

        for tag in ("json", "curio.v1"):
            block = candidate_blocks.fenced(json.dumps(beside), tag)
            visible, parts = content.extract_content(f"A.\n\n{block}\n\nB.\n\n{_tail(PROMPTS)}")
            assert (visible.split(), parts) == (["A.", "B."], [candidates, last]), tag

    def test_each_list_of_a_reply_is_a_card_in_their_order(self):
        here, there = (candidate_blocks.listed(name, lane=lane) for name, lane in (("Here", "catalog"), ("There", "external")))
        reply = f"In your catalog:\n{_tail(json.loads(here))}\nElsewhere:\n{candidate_blocks.fenced(there, 'json')}\nPick one."

        assert content.extract_content(reply) == (
            "In your catalog:\n\nElsewhere:\n\nPick one.", [*content.parse_parts(here), *content.parse_parts(there)])

    def test_a_list_written_twice_is_one_card(self):
        twice = f"A.\n\n{candidate_blocks.fenced(json.dumps(CANDIDATES), 'json')}\n\nB.\n\n{_tail(CANDIDATES)}"

        assert content.extract_content(twice) == ("A.\n\nB.", content.parse_parts(json.dumps(CANDIDATES)))

    @pytest.mark.parametrize("tag", ["python", ""], ids=["tagged", "no-tag"])
    def test_every_other_word_stays_as_the_model_wrote_it(self, tag):
        code = f"```{tag}\nx = 1\n\n\n{{'a': 2}}\n```"
        after = f"Two\n\n\n\n  blank lines, {{and}} brackets.\n{code}"

        assert content.extract_content(f"{code}\n{json.dumps(CANDIDATES)}\n\n  {after}") == (
            f"{code}\n\n{after}", content.parse_parts(json.dumps(CANDIDATES)))

    @pytest.mark.parametrize("before, kept, after", [
        ("```curio.v1\n{}", "- Trees · catalog · data.test.trees\n- Parks · spaceship", ""),
        ("```python\nx = 1\n```", "```python\nx = 1\n```", "{}"),
    ], ids=["its-fence-never-closes", "after-code"])
    def test_a_list_that_is_no_card_takes_no_word_with_it_from_around_one_that_is(self, before, kept, after):
        broken = json.loads(json.dumps(CANDIDATES))
        broken["datasetCandidates"]["lanes"]["catalog"].append({"name": "Parks", "sourceType": "spaceship"})
        before, after = (words.replace("{}", json.dumps(broken)) for words in (before, after))
        reply = "\n\n".join(filter(None, [before, _tail(CANDIDATES), after, "Which one?"]))

        assert content.extract_content(reply) == (
            "\n\n".join(filter(None, [kept, after, "Which one?"])), content.parse_parts(json.dumps(CANDIDATES)))

    @pytest.mark.parametrize("asked", [REQUEST, DELEGATION], ids=["a-tool", "a-delegation"])
    def test_a_reply_that_ends_with_a_request_is_that_request_and_its_list_stays_lines(self, asked):
        reply = f"A.\n\n{_tail(CANDIDATES)}\n\nB.\n\n{_tail(asked)}"

        assert content.extract_content(reply) == (f"A.\n\n{ITS_LINE}\n\nB.", content.parse_parts(json.dumps(asked)))

    @pytest.mark.parametrize("asked", [REQUEST, DELEGATION, PLAN], ids=["a-tool", "a-delegation", "a-plan"])
    def test_a_request_or_a_plan_in_the_middle_of_a_reply_runs_no_more_than_it_did_and_the_list_stays_lines(self, asked):
        """It is no part of the reply: the turn reads it there and in another
        fence (``tool_rounds``), and the reply is then that request."""
        block, elsewhere = _tail(asked), candidate_blocks.fenced(json.dumps(asked), "json")

        for reply in (f"A.\n\n{_tail(CANDIDATES)}\n\n{block}\n\nB.", f"{block}\n\nA.\n\n{_tail(CANDIDATES)}\n\nB.",
                      f"A.\n\n{_tail(CANDIDATES)}\n\nB.\n\n{elsewhere}"):
            visible, parts = content.extract_content(reply)
            assert parts == [] and ITS_LINE in visible, reply

    @pytest.mark.parametrize("asked, parts", [(REQUEST, []), (DELEGATION, []), (PLAN, ["dataflowPlan"])],
                             ids=["a-tool", "a-delegation", "a-plan"])
    def test_a_list_that_misses_a_bracket_changes_nothing_of_a_request_or_a_plan_before_it(self, asked, parts):
        """Where a reply asks for something, its block is broken JSON, though
        it could be read: the request before it is the turn's to read
        (``tool_rounds``), and the plan is the reply's."""
        visible, found = content.extract_content(f"{_tail(asked)}\n\nA.\n\n{candidate_blocks.fenced(json.dumps(CANDIDATES)[:-1])}")

        assert [part["type"] for part in found] == parts
        assert visible.endswith(f"A.\n\n{ITS_LINE}")

    @pytest.mark.parametrize("missing", [0, 1], ids=["whole", "short-of-a-bracket"])
    def test_a_reply_beside_a_native_call_is_that_call_and_its_list_stays_lines(self, missing):
        body = json.dumps(CANDIDATES)
        reply = f"A.\n\n{candidate_blocks.fenced(body[:len(body) - missing])}\n\nB."

        assert content.extract_content(reply, calls=True) == (f"A.\n\n{ITS_LINE}\n\nB.", [])

    @pytest.mark.parametrize("form", candidate_blocks.READ)
    def test_a_list_in_any_form_that_ends_a_reply_beside_a_native_call_is_a_card(self, form):
        """In Curio's fence it was lost, and in none it stayed as JSON. One
        with words after it stays lines."""
        body = candidate_blocks.listed("A photo", "Another photo")
        block = candidate_blocks.READ[form](body)

        assert content.extract_content(f"A.\n\n{block}", calls=True) == ("A.", content.parse_parts(body))
        visible, parts = content.extract_content(f"A.\n\n{block}\n\nB.", calls=True)
        assert (visible.splitlines()[0], visible.splitlines()[-1], parts) == ("A.", "B.", [])
        assert "- A photo · " in visible and "datasetCandidates" not in visible and "```" not in visible

    @pytest.mark.parametrize("asked", [REQUEST, DELEGATION], ids=["a-tool", "a-delegation"])
    def test_a_list_that_ends_a_reply_comes_after_the_request_before_it(self, asked):
        """It was lost, with no card and no lines."""
        visible, parts = content.extract_content(f"A.\n\n{_tail(asked)}\n\nB.\n\n{_tail(CANDIDATES)}")

        assert visible.split() == ["A.", "B."]
        assert parts == [*content.parse_parts(json.dumps(asked)), *content.parse_parts(json.dumps(CANDIDATES))]


    @pytest.mark.parametrize("before, kept", [(CARDS, CARDS), ({**CARDS, **PROMPTS}, CARDS), (PROMPTS, None), (CANDIDATES, CANDIDATES)],
                             ids=["a-card", "a-card-and-prompts", "prompts", "a-list"])
    def test_what_a_reply_shows_right_before_its_request_leaves_its_words(self, before, kept):
        """A card stayed in them as JSON, such as the one a Dataset Finder
        hands off with, and so did prompts. A card comes after the request."""
        asked = content.parse_parts(json.dumps(REQUEST))

        assert content.extract_content(f"A.\n\n{_tail(before)}\n\n{_tail(REQUEST)}") == (
            "A.", [*asked, *(content.parse_parts(json.dumps(kept)) if kept else [])])
        # One request a reply: another before it stays where the turn reads it.
        twice = f"A.\n\n{_tail(DELEGATION)}"
        assert content.extract_content(f"{twice}\n\n{_tail(REQUEST)}") == (twice, asked)


class TestPromptsWithWordsAfterThem:
    """A model that wrote one more sentence after the questions it suggests
    left them in the chat as JSON."""

    @pytest.mark.parametrize("shown", [PROMPTS, CARDS, {**CARDS, **PROMPTS}], ids=["prompts", "a-card", "both"])
    @pytest.mark.parametrize("calls", [False, True], ids=["answering", "beside-a-call"])
    def test_they_leave_the_words_around_them(self, shown, calls):
        reply = f"A.\n\n{_tail(shown)}\n\nB."

        assert content.extract_content(reply, calls=calls) == ("A.\n\nB.", content.parse_parts(json.dumps(shown)))

    def test_what_stands_before_them_is_read_as_in_a_reply_they_end(self):
        ending = f"A.\n\n{_tail(CANDIDATES)}\n\nB.\n\n{_tail(PROMPTS)}"
        visible, parts = content.extract_content(ending)

        assert [part["type"] for part in parts] == ["datasetCandidates", "suggestedPrompts"]
        assert content.extract_content(f"{ending}\n\nC.") == (f"{visible}\n\nC.", parts)

    @pytest.mark.parametrize("asked", [REQUEST, DELEGATION, PLAN], ids=["a-tool", "a-delegation", "a-plan"])
    @pytest.mark.parametrize("tag", ["curio.v1", "json"])
    def test_a_reply_that_asks_for_something_is_read_as_it_was(self, asked, tag):
        """The turn reads its request (``tool_rounds``)."""
        reply = f"{candidate_blocks.fenced(json.dumps(asked), tag)}\n\n{_tail(PROMPTS)}\n\nB."

        assert content.extract_content(reply) == (reply, [])

    def test_the_words_beside_a_request_hold_no_list_and_no_prompts(self):
        """What a turn keeps of a reply once it took its request out."""
        asked, listed, request = f"A.\n\n{_tail(REQUEST)}", f"A.\n\n{_tail(CANDIDATES)}", candidate_blocks.fenced(json.dumps(REQUEST), "json")

        assert content.words_beside(listed, f"{request}\n\n{listed}") == "A."
        assert content.words_beside(f"A.\n\n{_tail(PROMPTS)}\n\nB.", f"{request}\n\nA.\n\n{_tail(PROMPTS)}\n\nB.") == "A.\n\nB."
        assert content.words_beside(asked, f"{asked}\n\n{request}") == asked  # a call that did not run
        # A list that is no card of the reply's stays to read, beside one that is.
        for bare in (listed, f"A.\n\n{json.dumps(CANDIDATES)}"):
            assert content.words_beside(bare, f"{bare}\n\n{request}") == f"A.\n\n{ITS_LINE}"
        first = candidate_blocks.fenced(json.dumps(CANDIDATES), "json")
        last = _tail(json.loads(candidate_blocks.listed("Parks", lane="catalog")))
        assert ITS_LINE in content.words_beside(f"{first}\n\n{last}", f"{first}\n\n{request}\n\n{last}")


class TestReportBlocks:
    """A report is the card of the turn that wrote it, wherever it stands in
    its replies (``test_reports.py`` has the turns), as a list of data is a
    card."""

    def test_each_report_is_found_wherever_it_stands_and_leaves_the_words(self):
        first = {"report": {"verdict": "Right", "findings": []}, **PROMPTS}
        text = f"A.\n{_tail(first)}\nB.\n{_tail(PROMPTS)}\nC.\n{_tail(REPORT)}\n"

        assert [parts for _match, parts in content.report_blocks(text)] == [
            content.parse_parts(json.dumps(report)) for report in (first, REPORT)]
        assert content.without_reports(text) == f"A.\n\nB.\n{_tail(PROMPTS)}\nC."

    @pytest.mark.parametrize("before, after", [("A.\n", "\nB."), ("A. ", ". B."), (_tail(PROMPTS), _tail(PROMPTS))],
                             ids=["lines-of-their-own", "on-its-line", "blocks-around-it"])
    def test_a_report_may_quote_a_fence_and_stand_beside_anything(self, before, after):
        quoted = {"verdict": "Not right", "findings": [{"kind": "problem", "title": "It drops rows.", "evidence": "```df.dropna()```"}]}

        [(_match, parts)] = content.report_blocks(f"{before}{_tail({'report': quoted})}{after}")

        assert parts == [{"type": "report", **quoted}]

    @pytest.mark.parametrize("text", [
        f" A.\n{_tail({**CANDIDATES, **REPORT})}\nB.\n",
        f" A.\n```curio.v1\n{json.dumps(REPORT)}\n{_tail(PROMPTS)}\nB.\n",
        f" Syntax:\n{_tail(PROMPTS)}\nUse it like so.\n",
        f" Syntax:\n{_tail(REQUEST)}\nUse it like so.\n",
        " It says `report`.\n",
    ], ids=["a-report-beside-candidates", "a-report-whose-fence-the-next-blocks-ends", "prompts", "a-request", "no-block"])
    def test_words_with_no_whole_report_stay_byte_for_byte(self, text):
        assert content.report_blocks(text) == []
        assert content.without_reports(text) == text


class TestDelegateRequestPart:
    """dev/48 §3.4 — the model surface for depth-1 delegation."""

    def test_valid_request_is_exclusive(self):
        body = '{"delegateRequest": {"capability": "node.content.generate", "inputs": {"intent": "x"}}, "suggestedPrompts": {"primary": "next"}}'
        parts = content.parse_parts(body)
        assert parts == [
            {
                "type": "delegateRequest",
                "capability": "node.content.generate",
                "inputs": {"intent": "x"},
            }
        ]

    def test_capability_grammar_enforced(self):
        for bad in ("NotACap", "cap", "a..b", "a.b/c", ""):
            body = f'{{"delegateRequest": {{"capability": "{bad}", "inputs": {{}}}}}}'
            assert content.parse_parts(body) is None

    def test_inputs_must_be_bounded_object(self):
        assert content.parse_parts('{"delegateRequest": {"capability": "a.b", "inputs": []}}') is None
        big = "x" * 4000
        assert (
            content.parse_parts(
                f'{{"delegateRequest": {{"capability": "a.b", "inputs": {{"k": "{big}"}}}}}}'
            )
            is None
        )

    def test_both_requests_in_one_tail_invalidates_the_block(self):
        body = (
            '{"toolRequest": {"tool": "dataflow.read", "params": {}}, '
            '"delegateRequest": {"capability": "a.b", "inputs": {}}}'
        )
        assert content.parse_parts(body) is None

    def test_inputs_default_to_empty(self):
        parts = content.parse_parts('{"delegateRequest": {"capability": "a.b"}}')
        assert parts[0]["inputs"] == {}


class TestDelegationInstruction:
    def test_names_entries_and_syntax(self):
        text = content.delegation_instruction(
            [("node.content.generate", "Node Builder")]
        )
        assert "- node.content.generate: handled by Node Builder" in text
        assert '"delegateRequest"' in text


class TestCandidatesSurviveTheirOwnSchema:
    """#356 — a block the instruction invites must reach the user as a card.

    The schema says "at most 8 rows each", but datasetCandidates was on neither
    big-tail allowance list in ``parse_parts``, so a block that obeyed the
    instruction exactly blew ``TAIL_MAX_BYTES`` and fell out to visible text.
    That is #269's user-visible symptom, reached by following the documented
    shape - and no test saw it, because the shape test uses one small row.

    Built from the published bounds rather than from literals: widen a field or
    raise the row cap and these fail here, not in a transcript.
    """

    @staticmethod
    def _maximal_row(lane: str, index: int) -> dict:
        """One row with every bounded field present and at its documented max."""
        name = ("n" * (content._CANDIDATE_NAME_MAX_CHARS - 2)) + f"{index:02d}"
        text = "t" * content._CANDIDATE_TEXT_MAX_CHARS
        row = {
            "name": name,
            "fit": {"score": 99, "rationale": text},
        }
        if lane == "external":
            row["sourceType"] = "portal"
            row["url"] = "https://example.org/" + "u" * (
                content._CANDIDATE_URL_MAX_CHARS - len("https://example.org/"))
            for key in ("provider", "format", "coverage", "requirement"):
                row[key] = text
        else:
            row["sourceType"] = "catalog"
            row["datasetId"] = "d" * content._CANDIDATE_NAME_MAX_CHARS
            row["installed"] = False
        return row

    def _maximal_block(self) -> dict:
        per_lane = content._CANDIDATES_MAX_ROWS_PER_LANE
        return {"datasetCandidates": {"lanes": {
            lane: [self._maximal_row(lane, i) for i in range(per_lane)]
            for lane in content._CANDIDATE_LANES
        }}}

    def test_the_reported_leak_is_gone_end_to_end(self):
        # #269's exact shape: prose, then the block the agent was told to write.
        payload = self._maximal_block()
        visible, parts = content.extract_content(
            "Here is what I found.\n\n" + _tail(payload))

        assert parts and parts[0]["type"] == "datasetCandidates"
        assert "datasetCandidates" not in visible
        assert "```" not in visible
        assert visible.strip() == "Here is what I found."

    @staticmethod
    def _same_line(visible: str, *values: str) -> bool:
        return any(all(v in line for v in values) for line in visible.splitlines())

    def test_an_xml_shaped_reply_shows_its_rows_without_the_tags(self):
        """#269's report: the model wrote its candidates as XML. That is no
        curio.v1 fence, nothing parses it, and the tags reached the chat."""
        reply = (
            "Here is what I found.\n\n"
            "<datasetCandidates>\n"
            '  <lane name="catalog">\n'
            "    <row>\n"
            "      <name>Chicago Building Footprints</name>\n"
            "      <source>data.cityofchicago.building-footprints</source>\n"
            "    </row>\n"
            "  </lane>\n"
            '  <lane name="external">\n'
            "    <row><name>Cook County Buildings</name><source>https://example.org/cook</source></row>\n"
            "  </lane>\n"
            "</datasetCandidates>"
        )
        visible, parts = content.extract_content(reply)
        assert parts == []
        assert "<" not in visible
        assert "Here is what I found." in visible
        # One line per row, holding that row's values.
        assert self._same_line(visible, "Chicago Building Footprints", "data.cityofchicago.building-footprints")
        assert self._same_line(visible, "Cook County Buildings", "https://example.org/cook")
        assert not self._same_line(visible, "Chicago Building Footprints", "Cook County Buildings")
        # The audit's one-line reproduction.
        visible, parts = content.extract_content(
            '<datasetCandidates><lane name="catalog"><row><source>demo</source></row></lane></datasetCandidates>')
        assert parts == [] and "<" not in visible and "demo" in visible

    def test_a_fenced_block_with_a_bad_row_shows_its_rows_without_the_markup(self):
        """#356: one row breaks its contract, so the whole block fails to parse
        and used to reach the chat as raw JSON inside its fence."""
        payload = self._maximal_block()
        payload["datasetCandidates"]["lanes"]["external"][0]["sourceType"] = "spaceship"
        assert content.parse_parts(json.dumps(payload)) is None  # the premise
        visible, parts = content.extract_content("Here is what I found.\n\n" + _tail(payload))
        assert parts == []
        assert "```" not in visible and "{" not in visible
        assert "datasetCandidates" not in visible and '"name"' not in visible
        assert "Here is what I found." in visible
        row = payload["datasetCandidates"]["lanes"]["external"][0]
        assert self._same_line(visible, row["name"], row["url"])

    def test_a_block_over_the_row_cap_shows_its_rows_without_the_markup(self):
        """The instruction allows 8 rows a lane; a model that lists nine fails
        the block the same way."""
        rows = [{"name": f"Dataset {i}", "sourceType": "catalog", "datasetId": f"data.x.d{i}"} for i in range(9)]
        payload = {"datasetCandidates": {"lanes": {"catalog": rows}}}
        visible, parts = content.extract_content(_tail(payload) + "\n")
        assert parts == []
        assert "```" not in visible and "datasetCandidates" not in visible and '"datasetId"' not in visible
        for i in range(9):
            assert self._same_line(visible, f"Dataset {i}", f"data.x.d{i}")

    def test_a_reply_that_only_mentions_the_block_is_unchanged(self):
        reply = "I will list the datasetCandidates in my next reply."
        assert content.extract_content(reply) == (reply, [])

    def test_every_maximal_row_survives_the_trip(self):
        payload = self._maximal_block()
        _, parts = content.extract_content(_tail(payload))

        lanes = parts[0]["lanes"]
        for lane in content._CANDIDATE_LANES:
            assert len(lanes[lane]) == content._CANDIDATES_MAX_ROWS_PER_LANE

    def test_the_budget_covers_the_documented_maximum(self):
        """The cap is derived from the bounds; this is the arithmetic, asserted."""
        body = json.dumps(self._maximal_block())
        assert len(body.encode("utf-8")) <= content.CANDIDATES_TAIL_MAX_BYTES

    def test_the_budget_is_not_the_plan_budget(self):
        # A display block does not get the 256 KB plan allowance.
        assert content.CANDIDATES_TAIL_MAX_BYTES > content.TAIL_MAX_BYTES
        assert content.CANDIDATES_TAIL_MAX_BYTES < content.PLAN_TAIL_MAX_BYTES

    def test_an_oversized_block_is_still_refused(self):
        # The enlarged budget is a bound, not an exemption.
        payload = self._maximal_block()
        payload["datasetCandidates"]["padding"] = "p" * (
            content.CANDIDATES_TAIL_MAX_BYTES)
        visible, parts = content.extract_content(_tail(payload))
        assert parts == []

    def test_a_padded_tool_request_cannot_ride_the_candidates_budget(self):
        """The parsed-payload gate: merely naming the block is not enough."""
        payload = {"toolRequest": {
            "tool": "catalog.search",
            "params": {"query": "datasetCandidates " + "q" * content.TAIL_MAX_BYTES},
        }}
        _, parts = content.extract_content(_tail(payload))
        assert parts == []


class TestDatasetCandidatesPart:
    """dev/50 — the docs/06 two-lane suggestions contract: bounded,
    scheme-allowlisted, informational rows; coexists with suggestedPrompts;
    any malformed row fails the whole block open to text."""

    def _row(self, lane="catalog", **over):
        base = {
            "name": "Cities",
            "sourceType": "catalog" if lane == "catalog" else "api",
        }
        if lane == "catalog":
            base["datasetId"] = "imported.abc@1"
        base.update(over)
        return base

    @pytest.mark.parametrize("written, read", [
        ((0.9,), [90]), ((0.9, 1, 0), [90, 100, 0]), ((0.55, 0.29), [55, 29]),
        # 1 alone is 1, and a list that writes one of 100 writes them all so.
        ((1,), [1]), ((1, 1), [1, 1]), ((0.9, 90), [1, 90]), ((90, 85.4), [90, 85]),
    ], ids=str)
    def test_a_fit_from_0_to_1_is_that_share_of_100_when_every_row_is_written_so(self, written, read):
        """A row of 0.9 was read as 1 of 100, and dropped from the card."""
        rows = [self._row(lane="catalog" if at else "external", fit={"score": score, "rationale": "It covers it"})
                for at, score in enumerate(written)]
        part = content._parse_dataset_candidates({"lanes": {"external": rows[:1], "catalog": rows[1:]}})

        assert [row["fit"]["score"] for lane in ("external", "catalog") for row in part["lanes"][lane]] == read

    def test_two_lanes_parse_and_coexist_with_prompts(self):
        payload = {
            "datasetCandidates": {
                "lanes": {
                    "external": [
                        {
                            "name": "NOAA Climate Data API",
                            "sourceType": "api",
                            "url": "https://api.noaa.gov",
                            "provider": "NOAA",
                            "format": "json",
                            "fit": {"score": 90, "rationale": "direct match"},
                            "requirement": "API token required",
                        }
                    ],
                    "catalog": [self._row(installed=True)],
                }
            },
            "suggestedPrompts": {"primary": "Install Cities from the catalog"},
        }
        parts = content.parse_parts(json.dumps(payload))
        types = [p["type"] for p in parts]
        assert types == ["datasetCandidates", "suggestedPrompts"]
        lanes = parts[0]["lanes"]
        assert lanes["external"][0]["fit"] == {"score": 90, "rationale": "direct match"}
        assert lanes["catalog"][0]["datasetId"] == "imported.abc@1"
        assert lanes["catalog"][0]["installed"] is True

    def test_catalog_rows_require_dataset_id(self):
        payload = {"datasetCandidates": {"lanes": {"catalog": [
            {"name": "Cities", "sourceType": "catalog"},
        ]}}}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_unsafe_url_schemes_invalidate_the_block(self):
        for url in ("javascript:alert(1)", "data:text/html,x", "ftp://x", "//evil"):
            payload = {"datasetCandidates": {"lanes": {"external": [
                {"name": "X", "sourceType": "api", "url": url},
            ]}}}
            assert content.parse_parts(json.dumps(payload)) is None, url

    def test_row_and_lane_bounds(self):
        too_many = [self._row() for _ in range(9)]
        assert content.parse_parts(json.dumps(
            {"datasetCandidates": {"lanes": {"catalog": too_many}}}
        )) is None
        assert content.parse_parts(json.dumps(
            {"datasetCandidates": {"lanes": {"catalog": [self._row(name="x" * 121)]}}}
        )) is None
        assert content.parse_parts(json.dumps(
            {"datasetCandidates": {"lanes": {"external": [
                {"name": "X", "sourceType": "spaceship"},
            ]}}}
        )) is None
        assert content.parse_parts(json.dumps(
            {"datasetCandidates": {"lanes": {"external": [
                {"name": "X", "sourceType": "api", "fit": {"score": 250, "rationale": "r"}},
            ]}}}
        )) is None

    def test_empty_lanes_are_invalid(self):
        payload = {"datasetCandidates": {"lanes": {"external": [], "catalog": []}}}
        assert content.parse_parts(json.dumps(payload)) is None


class TestDataflowPlanPart:
    """dev/52 — the DR-1 typed plan grammar: backstop bounds (never product
    ceilings), the plan-specific tail budget, plan-local ref integrity."""

    def _plan(self, n_nodes=3, with_edges=True, **over):
        nodes = [
            {"ref": f"n{i}", "nodeType": "curio.builtin/python-computation",
             "title": f"Step {i}", "intent": f"does step {i}"}
            for i in range(n_nodes)
        ]
        edges = (
            [{"from": f"n{i}", "to": f"n{i + 1}"} for i in range(n_nodes - 1)]
            if with_edges else []
        )
        plan = {"goal": "build the flow", "nodes": nodes, "edges": edges}
        plan.update(over)
        return plan

    def test_valid_plan_parses_alongside_prompts(self):
        payload = {"dataflowPlan": self._plan(), **PROMPTS}
        parts = content.parse_parts(json.dumps(payload))
        assert [p["type"] for p in parts] == ["dataflowPlan", "suggestedPrompts"]
        assert len(parts[0]["nodes"]) == 3
        assert parts[0]["edges"][0] == {"from": "n0", "to": "n1"}

    def test_a_nodes_content_given_as_an_object_is_its_json_text(self):
        """A planned node's content given as an object or an array is read as
        its JSON text, as node.create and node.content.write read one, so the
        mint judges the plan as it judges the same plan carrying that text. A
        content of any other type is still no string."""
        document = {"map": {"layerRefs": []}}
        node = self._plan(n_nodes=1)["nodes"][0]
        as_text = self._plan(n_nodes=1, nodes=[{**node, "content": json.dumps(document, indent=2)}])
        as_object = self._plan(n_nodes=1, nodes=[{**node, "content": document}])
        parsed, errors = content.parse_dataflow_plan_verbose(as_object)
        assert errors == [], errors
        assert parsed == content.parse_dataflow_plan_verbose(as_text)[0]
        assert parsed["nodes"][0]["content"] == '{\n  "map": {\n    "layerRefs": []\n  }\n}'
        _, errors = content.parse_dataflow_plan_verbose(self._plan(n_nodes=1, nodes=[{**node, "content": 7}]))
        assert errors == ["nodes[0].content must be a string"]

    def test_large_plan_gets_its_own_tail_budget(self):
        # Well past the classic 4096-byte cap — sized-for-real-graphs
        # regression: the app handles far more than a dozen nodes.
        plan = self._plan(n_nodes=150)
        body = json.dumps({"dataflowPlan": plan})
        assert len(body.encode()) > content.TAIL_MAX_BYTES
        parts = content.parse_parts(body)
        assert parts is not None and len(parts[0]["nodes"]) == 150

    def test_large_non_plan_tail_still_fails_the_classic_cap(self):
        payload = {"suggestedPrompts": {"primary": "P"}, "pad": "x" * 8000}
        assert content.parse_parts(json.dumps(payload)) is None
        # And smuggling the KEY STRING inside a value doesn't unlock it.
        payload = {"suggestedPrompts": {"primary": "P"}, "pad": '"dataflowPlan"' + "x" * 8000}
        assert content.parse_parts(json.dumps(payload)) is None

    def test_large_authoring_delegation_gets_the_enlarged_budget(self):
        # dev/90 A6: the live Researcher failure — a node.kind.author
        # delegation whose inputs carry the post-it look spec + findings blew
        # the classic 3KB inputs cap and failed open as visible text. The
        # authoring capabilities now get the plan-class budget.
        inputs = {"look": "post-it", "requirements": "r" * 6000,
                  "findings": ["f" * 2000]}
        body = json.dumps({"delegateRequest": {
            "capability": "node.kind.author", "inputs": inputs}})
        assert len(body.encode()) > content.TAIL_MAX_BYTES
        parts = content.parse_parts(body)
        assert parts is not None and parts[0]["capability"] == "node.kind.author"
        # Ordinary delegations keep the classic cap — content generation
        # inputs are intent + context, never look specs.
        big_ordinary = json.dumps({"delegateRequest": {
            "capability": "node.content.generate",
            "inputs": {"intent": "x" * 6000}}})
        assert content.parse_parts(big_ordinary) is None
        # Smuggling an authoring capability STRING inside another payload
        # does not unlock the budget (the payload-key re-check).
        smuggle = json.dumps({"suggestedPrompts": {"primary": "P"},
                              "pad": '"node.kind.author"' + "x" * 8000})
        assert content.parse_parts(smuggle) is None

    def test_large_package_draft_gets_the_draft_class_budget(self):
        # dev/89: a package draft carries a whole package (manifest + behavior
        # sources) — the same enlarged budget plans get, same payload-key
        # re-check so a non-draft tail can't ride it.
        params = {"mode": "create", "target": "a.b@1",
                  "manifest": {"id": "a.b"}, "files": {"sources/x.tsx": {"text": "y" * 8000}}}
        body = json.dumps({"toolRequest": {"tool": "package.draft.apply", "params": params}})
        assert len(body.encode()) > content.TAIL_MAX_BYTES
        parts = content.parse_parts(body)
        assert parts is not None and parts[0]["tool"] == "package.draft.apply"
        # A different tool smuggling the draft key string stays refused.
        smuggle = json.dumps({"toolRequest": {"tool": "node.create",
                                              "params": {"pad": '"package.draft.apply"' + "x" * 8000}}})
        assert content.parse_parts(smuggle) is None

    def test_backstop_bounds(self):
        assert content.parse_parts(json.dumps({"dataflowPlan": self._plan(n_nodes=201)})) is None
        big_edges = self._plan(n_nodes=3)
        big_edges["edges"] = [{"from": "n0", "to": "n1"}] * 601
        assert content.parse_parts(json.dumps({"dataflowPlan": big_edges})) is None

    def test_ref_integrity(self):
        dup = self._plan(n_nodes=2)
        dup["nodes"][1]["ref"] = "n0"
        assert content.parse_parts(json.dumps({"dataflowPlan": dup})) is None
        # dev/59: an endpoint outside the plan refs names an EXISTING node —
        # grammar-valid; existence is the mint's spec check.
        existing = self._plan(n_nodes=2)
        existing["edges"] = [{"from": "n0", "to": "some-existing-node-id"}]
        parts = content.parse_parts(json.dumps({"dataflowPlan": existing}))
        assert parts is not None
        assert parts[0]["edges"][-1] == {"from": "n0", "to": "some-existing-node-id"}
        self_edge = self._plan(n_nodes=2)
        self_edge["edges"] = [{"from": "n0", "to": "n0"}]
        assert content.parse_parts(json.dumps({"dataflowPlan": self_edge})) is None
        dup_edge = self._plan(n_nodes=2)
        dup_edge["edges"] = [{"from": "n0", "to": "n1"}, {"from": "n0", "to": "n1"}]
        assert content.parse_parts(json.dumps({"dataflowPlan": dup_edge})) is None

    def test_empty_or_malformed_plan_fails_open(self):
        assert content.parse_parts(json.dumps({"dataflowPlan": self._plan(n_nodes=0)})) is None
        no_goal = self._plan()
        del no_goal["goal"]
        assert content.parse_parts(json.dumps({"dataflowPlan": no_goal})) is None
        bad_node = self._plan()
        del bad_node["nodes"][0]["intent"]
        assert content.parse_parts(json.dumps({"dataflowPlan": bad_node})) is None


class TestPlanTailDiagnosis:
    """dev/54 — verbose plan diagnosis: precise, model-correctable errors."""

    def test_non_plan_tails_are_not_diagnosed(self):
        assert content.plan_tail_diagnosis(None) is None
        assert content.plan_tail_diagnosis('{"suggestedPrompts": {"primary": "P"}}') is None
        assert content.plan_tail_diagnosis("just prose") is None

    def test_json_breakage_is_a_correctable_error(self):
        errors = content.plan_tail_diagnosis('{"dataflowPlan": {"goal": "g", nodes: []}}')
        assert errors and "not valid JSON" in errors[0]

    def test_broken_remove_only_body_is_diagnosed(self):
        # dev/61 — the removal keys mark a plan attempt too.
        errors = content.plan_tail_diagnosis('{"goal": "clear", "removeNodes": [old]}')
        assert errors and "not valid JSON" in errors[0]

    def test_field_errors_name_field_index_and_bound(self):
        import json as _json

        plan = {
            "goal": "g",
            "nodes": [
                {"ref": "n1", "nodeType": "curio.builtin/data-loading",
                 "title": "Load", "intent": "fine"},
                {"ref": "n1", "nodeType": "curio.builtin/data-loading",
                 "title": "dup", "intent": "fine"},
                {"ref": "n2", "nodeType": "curio.builtin/data-loading",
                 "title": "ok", "intent": "x" * 301},
            ],
            "edges": [{"from": "n1", "to": "n2"}],
            "removeNodes": ["victim-1", "victim-1"],
        }
        errors = content.plan_tail_diagnosis(_json.dumps({"dataflowPlan": plan}))
        joined = "\n".join(errors)
        assert "nodes[2].intent is 301 chars (max 300)" in joined
        assert "refs must be unique" in joined
        assert "removeNodes[1] duplicates 'victim-1'" in joined

    def test_valid_plan_diagnoses_clean(self):
        import json as _json

        plan = {"goal": "g", "nodes": [
            {"ref": "n1", "nodeType": "curio.builtin/data-loading",
             "title": "Load", "intent": "load"},
        ], "edges": []}
        assert content.plan_tail_diagnosis(_json.dumps({"dataflowPlan": plan})) == []


class TestExtractPlanAttempt:
    """dev/56 — fence-agnostic plan-attempt recognition."""

    def _plan(self):
        return {"goal": "g", "nodes": [
            {"ref": "n1", "nodeType": "curio.builtin/data-loading",
             "title": "Load", "intent": "load"},
        ], "edges": []}

    def test_json_fence_mid_reply_with_trailing_prose(self):
        reply = (
            "Here is your plan:\n\n```json\n"
            + json.dumps({"dataflowPlan": self._plan()}, indent=2)
            + "\n```\n\nClick Apply above to place it."
        )
        stripped, raw = content.extract_plan_attempt(reply)
        assert raw == self._plan()
        assert "```" not in stripped
        assert "Here is your plan:" in stripped and "Click Apply above" in stripped

    def test_bare_fence_and_bare_plan_object(self):
        reply = "Plan:\n```\n" + json.dumps(self._plan()) + "\n```"
        _, raw = content.extract_plan_attempt(reply)
        assert raw == self._plan()

    def test_tool_request_form_in_json_fence(self):
        body = json.dumps({"toolRequest": {"tool": "dataflow.plan.write", "params": {"dataflowPlan": self._plan()}}})
        _, raw = content.extract_plan_attempt("x\n```json\n" + body + "\n```")
        assert raw == self._plan()

    def test_broken_json_planish_fence_returns_the_body(self):
        reply = 'Try:\n```json\n{"dataflowPlan": {"goal": "g", nodes: []}}\n```'
        stripped, raw = content.extract_plan_attempt(reply)
        assert isinstance(raw, str) and "dataflowPlan" in raw
        assert "```" not in stripped

    def test_non_plan_replies_untouched(self):
        reply = "Some code:\n```python\nprint(1)\n```"
        assert content.extract_plan_attempt(reply) == (reply, None)
        assert content.extract_plan_attempt("no fences at all") == ("no fences at all", None)

    def test_remove_only_bare_json_fence_is_recognized(self):
        # dev/61 — the "clear the canvas" leak: a bare remove-only plan
        # carries no "nodes" key at all.
        plan = {"goal": "clear the canvas",
                "removeNodes": ["old-loader", "cleaner"], "removeEdges": []}
        reply = (
            "Removing everything:\n\n```json\n"
            + json.dumps(plan, indent=2)
            + "\n```\n\nReview and apply the plan."
        )
        stripped, raw = content.extract_plan_attempt(reply)
        assert raw == plan
        assert "```" not in stripped and "Removing everything:" in stripped

    def test_remove_only_without_goal_is_still_claimed(self):
        # Claimed so the parser's goal error feeds the corrective round.
        plan = {"removeNodes": ["old-loader"]}
        _, raw = content.extract_plan_attempt("```json\n" + json.dumps(plan) + "\n```")
        assert raw == plan
        parsed, errors = content.parse_dataflow_plan_verbose(raw)
        assert parsed is None and any("goal" in e for e in errors)

    def test_broken_json_remove_only_fence_returns_the_body(self):
        reply = '```json\n{"goal": "clear", "removeNodes": [old-loader]}\n```'
        stripped, raw = content.extract_plan_attempt(reply)
        assert isinstance(raw, str) and "removeNodes" in raw
        assert "```" not in stripped


class TestExtractNodeContent:
    """dev/57 — only the executable content survives response formatting;
    legitimate content is never altered."""

    CODE = "import pandas as pd\ndf = pd.read_csv('x.csv')\nprint(df.head())"

    def test_fenced_with_prose_before_and_after(self):
        reply = f"Here is the code:\n\n```python\n{self.CODE}\n```\n\nThis loads the CSV."
        assert content.extract_node_content(reply) == self.CODE

    def test_language_identifiers_dropped(self):
        for lang in ("python", "json", "javascript", ""):
            assert content.extract_node_content(f"```{lang}\n{self.CODE}\n```") == self.CODE

    def test_largest_of_multiple_fences_wins(self):
        reply = f"Setup:\n```bash\npip install pandas\n```\nMain:\n```python\n{self.CODE}\n```"
        assert content.extract_node_content(reply) == self.CODE

    def test_json_wrapper_unwraps(self):
        import json as _json

        assert content.extract_node_content(_json.dumps({"content": self.CODE})) == self.CODE
        assert content.extract_node_content(_json.dumps({"code": self.CODE})) == self.CODE

    def test_wrapper_around_fence_unwraps_both(self):
        import json as _json

        wrapped = _json.dumps({"content": f"```python\n{self.CODE}\n```"})
        assert content.extract_node_content(wrapped) == self.CODE

    def test_unwrapped_code_is_byte_identical(self):
        assert content.extract_node_content(self.CODE) == self.CODE
        # A dict-literal in code (not a wrapper) stays untouched.
        code = 'config = {"content": "x", "code": "y"}\nrun(config)'
        assert content.extract_node_content(code) == code

    def test_not_controllable_sentinel_passes_through(self):
        assert content.extract_node_content("not controllable") == "not controllable"

    def test_non_string_and_empty(self):
        assert content.extract_node_content(None) == ""
        assert content.extract_node_content("   ") == ""

    def test_a_document_given_as_an_object_is_its_json_text(self):
        """A node that holds a JSON document, a chart's or a map's, takes its
        document as an object or an array too: its JSON text, which takes the
        path the same text takes. For any other node the value is no content,
        so a dict never lands in a node's code as a dict literal."""
        document = {"plot": {"dataRef": "buildings", "mark": "bar", "title": "Façades"}}
        text = ('{\n  "plot": {\n    "dataRef": "buildings",\n    "mark": "bar",\n'
                '    "title": "Façades"\n  }\n}')
        assert content.extract_node_content(document, document=True) == text
        assert content.extract_node_content(text, document=True) == text
        assert content.extract_node_content(["a"], document=True) == '[\n  "a"\n]'
        # A wrapper given as an object unwraps as its text does.
        wrapped = {"content": json.dumps(document)}
        assert content.extract_node_content(wrapped, document=True) == json.dumps(document)
        assert content.extract_node_content(document) == ""
        assert content.extract_node_content(7, document=True) == ""
        assert content.extract_node_content(None, document=True) == ""


class TestDataflowPlanRevisionGrammar:
    """dev/59 — removeNodes/removeEdges + existing-id endpoints: additive
    plans byte-identical, remove-only plans valid, victims unreferencable."""

    def _plan(self, **over):
        plan = {
            "goal": "revise",
            "nodes": [
                {"ref": "a", "nodeType": "curio.builtin/python-computation",
                 "title": "New", "intent": "does new things"},
            ],
            "edges": [],
        }
        plan.update(over)
        return plan

    def test_additive_plans_are_byte_identical(self):
        (part,) = content.parse_parts(json.dumps({"dataflowPlan": self._plan()}))
        assert "removeNodes" not in part and "removeEdges" not in part

    def test_revision_fields_parse(self):
        plan = self._plan(
            removeNodes=["old-node-1"],
            removeEdges=["old-edge-1"],
            edges=[{"from": "a", "to": "existing-cleaner-id"}],
        )
        (part,) = content.parse_parts(json.dumps({"dataflowPlan": plan}))
        assert part["removeNodes"] == ["old-node-1"]
        assert part["removeEdges"] == ["old-edge-1"]
        assert part["edges"] == [{"from": "a", "to": "existing-cleaner-id"}]

    def test_to_handle_parses_and_stays_absent_when_unused(self):
        # dev/67-3: toHandle is optional shape — additive plans byte-identical.
        plan = {"goal": "g", "nodes": [
            {"ref": "a", "nodeType": "t", "title": "A", "intent": "i"},
            {"ref": "m", "nodeType": "curio.builtin/python-computation", "title": "M", "intent": "i"},
        ], "edges": [
            {"from": "a", "to": "m", "toHandle": "in_2"},
        ]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert errors == []
        assert part["edges"] == [{"from": "a", "to": "m", "toHandle": "in_2"}]
        plan["edges"] = [{"from": "a", "to": "m"}]
        part, _ = content.parse_dataflow_plan_verbose(plan)
        assert part["edges"] == [{"from": "a", "to": "m"}]  # key only when used

    def test_to_handle_is_bounded(self):
        plan = {"goal": "g", "nodes": [
            {"ref": "a", "nodeType": "t", "title": "A", "intent": "i"},
            {"ref": "b", "nodeType": "t", "title": "B", "intent": "i"},
        ], "edges": [{"from": "a", "to": "b", "toHandle": "x" * 25}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert part is None
        assert any("edges[0].toHandle" in e for e in errors)

    def test_remove_only_plan_is_valid(self):
        plan = {"goal": "cleanup", "removeNodes": ["old-1", "old-2"]}
        (part,) = content.parse_parts(json.dumps({"dataflowPlan": plan}))
        assert part["nodes"] == [] and part["removeNodes"] == ["old-1", "old-2"]

    def test_fully_empty_plan_stays_invalid(self):
        assert content.parse_parts(json.dumps({"dataflowPlan": {"goal": "g"}})) is None

    def test_edge_to_a_removal_victim_is_an_error(self):
        plan = self._plan(
            removeNodes=["victim-1"],
            edges=[{"from": "a", "to": "victim-1"}],
        )
        errors = content.plan_tail_diagnosis(json.dumps({"dataflowPlan": plan}))
        assert any("which this plan removes" in e for e in errors)

    def test_removal_duplicates_and_bounds(self):
        dup = self._plan(removeNodes=["x", "x"])
        errors = content.plan_tail_diagnosis(json.dumps({"dataflowPlan": dup}))
        assert any("duplicates 'x'" in e for e in errors)
        too_many = self._plan(removeNodes=[f"n{i}" for i in range(201)])
        errors = content.plan_tail_diagnosis(json.dumps({"dataflowPlan": too_many}))
        assert any("max 200" in e for e in errors)


class TestDecoratedRequest:
    """dev/90 A10 — the live two-block failure: a request block followed by a
    terminal suggestedPrompts block demoted the request to inert text."""

    REQUEST_BLOCK = ('```curio.v1\n{"delegateRequest": {"capability": '
                     '"node.kind.author", "inputs": {"look": "post-it"}}}\n```')
    PROMPTS_BLOCK = ('```curio.v1\n{"suggestedPrompts": '
                     '{"primary": "Check another city?"}}\n```')

    def test_decorated_request_wins_and_decorations_drop(self):
        reply = ("The weather is 73F.\n\nI will place a note.\n\n"
                 + self.REQUEST_BLOCK + "\n\n" + self.PROMPTS_BLOCK)
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["delegateRequest"]
        assert parts[0]["capability"] == "node.kind.author"
        assert "delegateRequest" not in visible  # the block executed, not shown
        assert "The weather is 73F." in visible

    def test_terminal_request_behavior_unchanged(self):
        reply = "prose\n\n" + self.REQUEST_BLOCK
        visible, parts = content.extract_content(reply)
        assert parts[0]["type"] == "delegateRequest"
        assert visible.strip() == "prose"

    def test_two_earlier_request_blocks_stay_conservative(self):
        reply = ("prose\n\n" + self.REQUEST_BLOCK + "\n\nmore\n\n"
                 + self.REQUEST_BLOCK + "\n\n" + self.PROMPTS_BLOCK)
        visible, parts = content.extract_content(reply)
        # One request per reply: ambiguity keeps the pre-A10 behavior.
        assert [p["type"] for p in parts] == ["suggestedPrompts"]
        assert visible.count("delegateRequest") == 2

    def test_no_terminal_block_stays_fail_open(self):
        reply = "prose\n\n" + self.REQUEST_BLOCK + "\n\ntrailing prose"
        visible, parts = content.extract_content(reply)
        assert parts == []
        assert "delegateRequest" in visible  # unchanged conservative boundary

    def test_terminal_decoration_without_any_request_unchanged(self):
        reply = "prose\n\n" + self.PROMPTS_BLOCK
        visible, parts = content.extract_content(reply)
        assert [p["type"] for p in parts] == ["suggestedPrompts"]
        assert visible.strip() == "prose"


class TestDataflowPlanEdgeKindGrammar:
    """dev/112 (DEC-070) — edges carry an explicit kind; edge-only plans are
    valid; additive data-only plans stay byte-identical."""

    def _nodes(self):
        return [
            {"ref": "v", "nodeType": "curio.builtin/vis-vega", "title": "V", "intent": "i"},
            {"ref": "p", "nodeType": "curio.builtin/data-pool", "title": "P", "intent": "i"},
        ]

    def test_data_kind_is_the_default_and_stays_byte_absent(self):
        plan = {"goal": "g", "nodes": self._nodes(), "edges": [{"from": "v", "to": "p"}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert errors == [] and part["edges"] == [{"from": "v", "to": "p"}]
        plan["edges"] = [{"from": "v", "to": "p", "kind": "data"}]
        part, _ = content.parse_dataflow_plan_verbose(plan)
        assert part["edges"] == [{"from": "v", "to": "p"}]

    def test_interaction_kind_is_kept_and_normalised(self):
        for spelling in ("interaction", "Interaction", " INTERACTION "):
            plan = {"goal": "g", "nodes": self._nodes(), "edges": [{"from": "v", "to": "p", "kind": spelling}]}
            part, errors = content.parse_dataflow_plan_verbose(plan)
            assert errors == []
            assert part["edges"] == [{"from": "v", "to": "p", "kind": "interaction"}]

    def test_type_is_accepted_as_an_alias_the_trill_vocabulary_uses(self):
        plan = {"goal": "g", "nodes": self._nodes(), "edges": [{"from": "v", "to": "p", "type": "Interaction"}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert errors == [] and part["edges"][0]["kind"] == "interaction"

    def test_unknown_kind_is_a_named_error(self):
        plan = {"goal": "g", "nodes": self._nodes(), "edges": [{"from": "v", "to": "p", "kind": "feedback"}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert part is None
        assert any("edges[0].kind 'feedback'" in e and "'interaction'" in e for e in errors)

    def test_interaction_edge_refuses_an_input_circle(self):
        # Every circle a growing node draws ("in", "in_1", ...) is a data
        # handle: naming one on an interaction edge is refused, with the fix.
        for handle in ("in", "in_1"):
            plan = {"goal": "g", "nodes": self._nodes(), "edges": [{"from": "v", "to": "p", "kind": "interaction", "toHandle": handle}]}
            part, errors = content.parse_dataflow_plan_verbose(plan)
            assert part is None
            assert any("edges[0]" in e and "an interaction edge has no input circle: drop toHandle" in e for e in errors), errors

    def test_one_node_may_feed_two_circles_of_another(self):
        # #576: example 25 joins the neighborhoods with themselves, one loader
        # on both circles of a Spatial Join. Keyed on the pair alone, the
        # second edge was a duplicate and the whole plan was refused.
        plan = {"goal": "g", "edges": [{"from": "a", "to": "j"}, {"from": "a", "to": "j", "toHandle": "in_1"}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert errors == []
        assert part["edges"] == [{"from": "a", "to": "j"}, {"from": "a", "to": "j", "toHandle": "in_1"}]

    def test_the_same_circle_twice_is_still_a_duplicate(self):
        # #576: what the key added is the circle, so two edges onto one circle,
        # or two that name none, are still refused.
        for edges in (
            [{"from": "a", "to": "j", "toHandle": "in_1"}, {"from": "a", "to": "j", "toHandle": "in_1"}],
            [{"from": "a", "to": "j"}, {"from": "a", "to": "j"}],
        ):
            part, errors = content.parse_dataflow_plan_verbose({"goal": "g", "edges": edges})
            assert part is None
            assert any("edges[1] duplicates an earlier 'a'→'j' data edge" in e for e in errors), errors

    def test_edge_only_plan_is_valid(self):
        # The owner's loop: the model added filler note nodes because this was refused.
        plan = {"goal": "connect", "edges": [{"from": "existing-vis", "to": "existing-pool", "kind": "interaction"}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert errors == []
        assert part["nodes"] == [] and len(part["edges"]) == 1

    def test_edge_only_plan_with_nodes_key_empty_is_valid(self):
        plan = {"goal": "connect", "nodes": [], "edges": [{"from": "a", "to": "b"}]}
        part, errors = content.parse_dataflow_plan_verbose(plan)
        assert errors == [] and part["edges"] == [{"from": "a", "to": "b"}]

    def test_plan_that_changes_nothing_names_the_options(self):
        part, errors = content.parse_dataflow_plan_verbose({"goal": "g", "nodes": [], "edges": []})
        assert part is None
        assert any("the plan changes nothing" in e for e in errors)
