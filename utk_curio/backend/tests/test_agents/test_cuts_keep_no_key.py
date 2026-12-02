"""Step 5.45: each cut of a text a Solve keeps or shows keeps no key.

A cut of a text that holds no key makes none: it never leaves a short key
standing whole at its end, read as written, as JSON writes it or as a piece
of a URL, nor a part of a long one. Each case puts a key in one of those
forms where the place's cut falls (``short_keys.at_the_cut``). Where the
place ends what it keeps with an ellipsis, which ends no word the redactor
reads, only the long key's part is a case.

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.tests._support.short_keys import CUT_FORMS

KEY = "4242"
PID = "p-cuts"
PY = "curio.builtin/python-computation"
VEGA = "curio.builtin/vis-vega"


def _at(form):
    """``(size, limit) -> text``: a text of *size* characters that holds a
    key in *form* where a cut to its first *limit* falls."""
    from utk_curio.backend.tests._support.short_keys import at_the_cut

    return lambda size, limit: at_the_cut(form, size, limit)


def _holds_no_key(texts):
    """Each of *texts* says something, and holds no short key whole in a
    form the redactor reads and no part of the long one."""
    from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, holds_a_part
    from utk_curio.common import redaction

    texts = list(texts)
    assert texts, "the place kept nothing to read"
    for text in texts:
        assert isinstance(text, str) and text, texts
        assert not redaction.holds(text, [PLAIN_SHORT]), text[-80:]
        assert not holds_a_part(text, LONG), text[-80:]


def _batch():
    """A Solve's batch over one Python node, with what its records read."""
    from utk_curio.backend.app.agents.application.solve.batch import SolveBatch

    node = {"id": "n1", "type": PY, "title": "Held", "goal": "load the counts", "content": ""}
    spec = {"dataflow": {"nodes": [node], "edges": []}}
    batch = object.__new__(SolveBatch)
    batch.nodes_by_id = {"n1": node}
    batch.spec = spec
    batch.current = {"spec": spec, "wave": 1}
    batch.user_key, batch.project_id = KEY, PID
    batch.results, batch.unstarted, batch.delegations, batch.applied_contents = {}, [], [], []
    batch.wave_outputs, batch.download_codes, batch.weak_passes, batch.targets = {}, {}, {}, []
    batch.batch_reason = batch.resolution = batch.manifest = None
    batch.batch_templates = {}
    return batch


def _said(batch, event):
    """What *event* and the batch's record of the node say: each reason
    and error, and its verification's reason."""
    found = []
    for record in (event or {}, batch.results.get("n1") or {}):
        found += [record[key] for key in ("reason", "error") if isinstance(record.get(key), str)]
        verification = record.get("verification")
        if isinstance(verification, dict) and isinstance(verification.get("reason"), str):
            found.append(verification["reason"])
    return found


def _verified(outcome):
    return lambda batch, at, monkeypatch: _said(batch, batch._record_verified("n1", outcome(batch, at)))


def _solved(where):
    """What the batch says of code written without a run that *where*
    refuses: its references, its gate, its dashboard or its Map Editor."""

    def case(batch, at, monkeypatch):
        from utk_curio.backend.app.agents.application.solve import batch as batch_module

        said = at(600, 300)
        monkeypatch.setattr(
            batch_module.agents_grounding, "_reference_problems",
            lambda *args, **kwargs: [said] if where == "references" else [],
        )
        batch._gate_unverified = lambda node_id, code: said if where == "gate" else None
        monkeypatch.setattr(batch_module.dashboards, "refusal", lambda *args, **kwargs: said if where == "dashboard" else None)
        monkeypatch.setattr(batch_module.map_edits, "refusal", lambda *args, **kwargs: said if where == "map" else None)
        return _said(batch, batch._record_solved("n1", "x = 1\nreturn x"))

    return case


def _ungrounded_after_rounds(batch, at):
    clause = batch._ungrounded_remedy("n1")
    return {"verdict": "fail", "rounds": 1,
            "evidence": {"kind": "ungrounded-source", "detail": at(200, 200 - len(clause))}}


def _missing_after_rounds(batch, at):
    from utk_curio.backend.app.agents.application.turns import grounding

    sentence = grounding._source_missing_remedy(None)
    return {"verdict": "fail", "rounds": 1,
            "evidence": {"kind": "source-missing", "detail": at(200, 200 - len(sentence) - 2)}}


def _source_wait(wait):
    def outcome(batch, at):
        from utk_curio.backend.app.agents.application import dataset_resolution

        evidence = {"detail": at(600, 240)}
        if wait:
            evidence["sourceWait"] = getattr(dataset_resolution, wait)
        return {"verdict": "awaiting-source", "evidence": evidence}

    return outcome


def _one_line_answer(batch, at, monkeypatch):
    from utk_curio.backend.app.agents.application.solve import rounds
    from utk_curio.backend.app.agents.domain import agent_text
    from utk_curio.backend.app.execution import workflow_spec

    batch.content_kind = lambda node: workflow_spec.CONTENT_KIND_CODE
    batch.is_data_loading = lambda node: False
    said = agent_text.message("solve.builder-answered", answer="MARK")
    at_mark = len(f"{rounds.ONE_LINE_ANSWER_KIND}: ") + said.index("MARK")
    return [batch._unwritten_answer(batch.nodes_by_id["n1"], at(400, 300 - at_mark))]


def _nothing_can_move(batch, at, monkeypatch):
    from utk_curio.backend.app.agents.domain import upstream_wait

    batch.results = {"n1": {"status": "pending", "waitingOn": "upstream"}}
    batch._template_names = lambda: {}
    blocker = {"name": "MARK"}
    batch._upstream_rule_on = lambda spec: lambda node_id: {
        "why": upstream_wait.NO_CODE, "nodeId": "up", "name": blocker["name"],
    }
    at_mark = batch._nothing_can_move(batch.spec, ["n1"]).index("MARK")
    blocker["name"] = at(600, 300 - at_mark)
    return [batch._nothing_can_move(batch.spec, ["n1"])]


def _kept_reason(batch, at, monkeypatch):
    from utk_curio.backend.app.agents.application.solve import batch as batch_module

    batch.batch_reason = at(600, 300)
    session: dict = {}
    batch._keep_reasons(session, [])
    return [session[batch_module.BATCH_REASON]]


def _result_reason(batch, at, monkeypatch):
    from utk_curio.backend.app.agents.application.solve import batch as batch_module

    return [batch_module.reason_of_result({"status": "failed", "error": at(600, 300)})]


def _ungrounded_code(batch, at, monkeypatch):
    from types import SimpleNamespace

    said = at(600, 300 - len("ungrounded code: "))
    return [batch._ungrounded_error("refused", "n1", SimpleNamespace(violations=[said], code_violations=[said]))]


def _no_content(batch, at, monkeypatch):
    batch.nodes_by_id["n1"]["content"] = "x = 1"
    return _said(batch, batch._record_no_content("n1", at(600, 300)))


def _upstream_goal(batch, at, monkeypatch):
    batch.nodes_by_id["n1"]["goal"] = at(600, 200)
    batch._verified_pass("n1", {"candidate": "x = 1", "evidence": {}}, {})
    return [batch.wave_outputs["n1"]["goal"]]


def _transcript(result):
    def case(batch, at, monkeypatch):
        batch.results = {"n1": result(at)}
        lines, _parts = batch._transcript_lines(False)
        return lines

    return case


#: Each place a Solve's batch cuts a text it keeps or shows, by what it says.
BATCH_PLACES = {
    "a result's reason": _result_reason,
    "the Solve's reason": _kept_reason,
    "ungrounded code": _ungrounded_code,
    "an ungrounded source": lambda batch, at, monkeypatch: [
        batch._ungrounded_error(at(600, 220 - len("ungrounded source: ")), "n1"),
    ],
    "a builder that failed": lambda batch, at, monkeypatch: _said(
        batch, batch._record_outcome_inner("n1", "failed", at(600, 300), None),
    ),
    "no content": _no_content,
    "a sandbox not reached": _verified(lambda batch, at: {
        "verdict": "infrastructure", "evidence": {"detail": at(600, 160)},
    }),
    "a wait for another search": _verified(_source_wait("WAITS_FOR_SEARCH")),
    "a wait for a pick": _verified(_source_wait(None)),
    "a document unchecked": _verified(lambda batch, at: {
        "verdict": "not-executable", "candidate": "{}", "evidence": {"documentUnchecked": at(600, 200)},
    }),
    "a kind not run": _verified(lambda batch, at: {
        "verdict": "not-executable", "candidate": "{}", "evidence": {"detail": at(600, 300)},
    }),
    "an upstream with no content": _verified(lambda batch, at: {
        "verdict": "fail", "evidence": {"kind": "execution-error", "upstreamEmpty": True, "detail": at(600, 240)},
    }),
    "a slice refused": _verified(lambda batch, at: {
        "verdict": "fail", "evidence": {"kind": "precondition", "detail": at(600, 240)},
    }),
    "an ungrounded source after its rounds": _verified(_ungrounded_after_rounds),
    "a missing source after its rounds": _verified(_missing_after_rounds),
    "unresolved references": _solved("references"),
    "a gate's refusal": _solved("gate"),
    "a dashboard's refusal": _solved("dashboard"),
    "a Map Editor's refusal": _solved("map"),
    "a one-line answer": _one_line_answer,
    "a dependent's upstream": _upstream_goal,
    "the transcript's reason": _transcript(lambda at: {"status": "pending", "reason": at(600, 120)}),
    "the transcript's endpoint": _transcript(lambda at: {
        "status": "failed", "verdict": "fail", "rounds": 1,
        "attempts": [{"round": 1, "verdict": "fail", "kind": "execution-error", "detail": "NameError: boom",
                      "endpointEvidence": at(600, 200)}],
    }),
    "nothing can move": _nothing_can_move,
}


@pytest.mark.parametrize("form", CUT_FORMS)
@pytest.mark.parametrize("place", sorted(BATCH_PLACES))
def test_what_a_solve_says_of_a_node_holds_no_key(app, tmp_curio, monkeypatch, place, form):
    with app.test_request_context():
        texts = BATCH_PLACES[place](_batch(), _at(form), monkeypatch)
    _holds_no_key(texts)


@pytest.mark.parametrize("form", CUT_FORMS)
def test_what_the_trail_says_an_endpoint_answered_holds_no_key(form):
    from utk_curio.backend.app.agents.application.solve import rounds

    url = "https://e.example/a"
    head = rounds._url_evidence_summary([{"url": url, "verification": {"status": "unverified", "detail": "MARK"}}])
    said = rounds._url_evidence_summary([{
        "url": url, "verification": {"status": "unverified", "detail": _at(form)(1200, 600 - head.index("MARK"))},
    }])
    _holds_no_key([said])


def test_what_the_trail_says_of_an_endpoint_named_at_length_holds_no_part_of_a_key():
    from utk_curio.backend.app.agents.application.solve import rounds

    said = rounds._url_evidence_summary([{"url": _at("long")(300, 87), "verification": {"status": "unverified"}}])
    _holds_no_key([said])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_what_a_correction_is_told_of_a_probe_that_failed_holds_no_key(form):
    from types import SimpleNamespace

    from utk_curio.backend.app.agents.application.solve import rounds

    said = _at(form)(600, 200)

    def probe(url, **_more):
        raise RuntimeError(said)

    code = 'import requests\nr = requests.get("https://e.example/a/b.csv")\nreturn r.text\n'
    found = rounds._correction_url_evidence(code, "HTTPError: 400", SimpleNamespace(probe=probe, verified_urls=None))
    assert found, found
    _holds_no_key([entry["verification"]["detail"] for entry in found])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_an_attempts_error_in_the_transcript_holds_no_key(form):
    from utk_curio.backend.app.agents.domain import content

    part = content.make_solve_attempts_part(
        node_id="n1", label="Load", attachment_id=None, rounds=1, stopped_by="attempts",
        attempts=[{"round": 1, "kind": "execution-error", "detail": _at(form)(3000, content.SOLVE_ATTEMPT_ERROR_MAX_CHARS)}],
    )
    _holds_no_key([part["attempts"][0]["error"]])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_the_solve_cards_trail_line_of_an_endpoint_holds_no_key(form):
    from utk_curio.backend.app.agents.application.solve import node_solve

    _holds_no_key(node_solve._trail_lines([{
        "round": 1, "verdict": "fail", "kind": "execution-error", "detail": "NameError: boom",
        "endpointEvidence": _at(form)(600, 200),
    }]))


@pytest.mark.parametrize("form", CUT_FORMS)
def test_what_solve_this_node_says_of_a_document_unchecked_holds_no_key(app, tmp_curio, form):
    from utk_curio.backend.app.agents.application.solve import node_solve

    node = {"id": "n1", "type": VEGA, "title": "Chart", "goal": "chart the counts", "content": ""}
    spec = {"dataflow": {"nodes": [node], "edges": []}}
    outcome = {"verdict": "not-executable", "attempts": [], "rounds": 1,
               "evidence": {"documentUnchecked": _at(form)(600, 200)}}
    with app.test_request_context():
        text, _kind, _parts = node_solve._conclude(KEY, PID, "att-1", None, spec, node, "Chart", False, None, outcome, {})
    _holds_no_key([text])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_why_validated_code_did_not_land_holds_no_key(app, tmp_curio, monkeypatch, form):
    from utk_curio.backend.app.agents.application.solve import validate

    monkeypatch.setattr(validate.agents_mint, "_mint_node_content_write",
                        lambda *args, **kwargs: ("refused", _at(form)(600, 300), None))
    monkeypatch.setattr(validate.agents_changes, "take_landed", lambda ctx: [])
    done = {"verdict": "pass", "evidence": {}}
    with app.test_request_context():
        list(validate._land_validated(KEY, PID, "att-1", None, None, None, "n1", "Load", "x = 1", done, 1, []))
    _holds_no_key([done["evidence"]["mintError"]])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_what_a_probe_keeps_of_an_answer_that_is_no_data_holds_no_key(form):
    from utk_curio.backend.app.agents.application import verify

    evidence = verify._body_evidence(_at(form)(1000, 120), "text/plain")
    _holds_no_key([evidence["bodySample"]])


@pytest.mark.parametrize("path", [
    "\\".join(("C:", "a", "b", "k3y4", "c", "d.py")),
    "\\".join(("C:", "a", "b", "k3y4")) + "/c/d.py",
], ids=["one separator", "two separators"])
def test_the_frame_a_failure_names_holds_no_key_its_traceback_did_not(path):
    from utk_curio.backend.app.agents.domain import failure_text
    from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT
    from utk_curio.common import redaction

    raw = f'Traceback (most recent call last):\n  File "{path}", line 3, in load\nValueError: bad value\n'
    assert not redaction.holds(raw, [PLAIN_SHORT])
    for said in (failure_text.raising_frame(raw), failure_text.summary(raw, limit=300)):
        assert said and not redaction.holds(said, [PLAIN_SHORT]), said


def test_a_sample_cell_an_input_shows_holds_no_part_of_a_key():
    from utk_curio.backend.app.agents.domain import upstream_schema

    summary = upstream_schema.summarize({
        "dataType": "dataframe", "data": {"c": [_at("long")(600, upstream_schema.MAX_VALUE_CHARS)]},
    })
    _holds_no_key([summary["sampleRows"][0]["c"]])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_the_code_an_attempt_keeps_holds_no_key(form):
    from utk_curio.backend.app.agents.application.solve import budgets, rounds

    limit = budgets.ATTEMPT_CODE_CHARS
    _holds_no_key([rounds._attempt_code_field(_at(form)(limit * 2, limit))["code"]])


@pytest.mark.parametrize("form", CUT_FORMS)
def test_the_code_the_transcript_shows_of_an_attempt_holds_no_key(form):
    from utk_curio.backend.app.agents.domain import content

    limit = content.SOLVE_ATTEMPT_CODE_MAX_CHARS
    part = content.make_solve_attempts_part(
        node_id="n1", label="Load", attachment_id=None, rounds=1, stopped_by="attempts",
        attempts=[{"round": 1, "kind": "execution-error", "detail": "NameError: boom",
                   "code": _at(form)(limit * 2, limit)}],
    )
    _holds_no_key([part["attempts"][0]["code"]])


def _frame(data):
    """The sandbox's preview of a frame that holds *data*."""
    return {"dataType": "dataframe", "data": data}


def _handed(app, monkeypatch, previews):
    """A Solve's node ``down``, fed by ``up``, whose code names two saved
    keys and whose output's preview is *previews*' ``art-up``: the batch,
    once it asked for down's code, and the rows of its input it handed the
    rounds."""
    from utk_curio.backend.app.agents.application.solve import batch as batch_module
    from utk_curio.backend.app.execution import runner, workflow_spec
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.users.connection_keys import default_store
    from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT

    store = default_store()
    store.put(KEY, "pin", "api.example.org", PLAIN_SHORT)
    store.put(KEY, "tok", "api.example.org", LONG)
    up = {"id": "up", "type": PY, "title": "Load", "goal": "load",
          "content": 'pin = curio_secret("pin")\ntok = curio_secret("tok")\nreturn frame\n'}
    down = {"id": "down", "type": PY, "title": "Count", "goal": "count", "content": ""}
    spec = {"dataflow": {"nodes": [up, down], "edges": [{"id": "e1", "source": "up", "target": "down"}]}}
    projects_storage.write_spec(KEY, PID, spec)
    monkeypatch.setattr(runner, "load_artifact_preview", lambda artifact_id, *args, **kwargs: previews[artifact_id])
    batch = _batch()
    batch.nodes_by_id = {"up": up, "down": down}
    batch.spec = spec
    batch.current = {"spec": spec, "wave": 2}
    batch.applied_contents = [{"nodeId": "up", "content": up["content"]}]
    batch.wave_outputs = {"up": {"nodeId": "up", "goal": "load", "outputDataType": "dataframe", "wave": 1,
                                 "output": {"path": "art-up", "dataType": "dataframe"}}}
    batch.schema_cache, batch.goals = {}, []
    batch.solve_ground = {"keys": KEY}
    batch.acting_user = None
    batch.verify = True
    batch.outcome_queue = batch_module._queue.Queue()
    batch.should_stop = lambda: False
    batch._batch_deadline_spent = lambda: False
    batch._the_listing_before_the_rounds = lambda: None
    batch.holds_content = lambda node: False
    batch.content_kind = lambda node: workflow_spec.CONTENT_KIND_CODE
    handed = []
    batch._run_verified_worker = lambda node_id, node, wave_spec, upstream_outputs: handed.append(upstream_outputs)
    with app.test_request_context():
        batch.solve_one("down")
    assert handed and handed[0], list(batch.outcome_queue.queue)
    return batch, handed[0]


def _preview_holding(held):
    """The preview of an output that holds the keys as *held* says: in a
    cell, in a column's name, in a cell longer than a summary shows, or in
    the name of a geotable's coordinate reference system."""
    from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT

    past_the_cut = f"see {PLAIN_SHORT} " + "x" * 90
    if held == "a value":
        return _frame({"area": ["Loop", f"see {PLAIN_SHORT}"], "token": [f"bearer {LONG}", "none"]})
    if held == "a column":
        return _frame({"area": ["Loop", "Austin"], PLAIN_SHORT: [1, 2], f"x {LONG}": [3, 4]})
    if held == "a long value":
        return _frame({"area": ["Loop", "Austin"], "note": [past_the_cut, "none"]})
    feature = {"type": "Feature", "properties": {"area": "Loop"}, "geometry": {"type": "Point", "coordinates": [0, 0]}}
    return {"dataType": "geodataframe", "data": {
        "type": "FeatureCollection", "features": [feature],
        "crs": {"type": "name", "properties": {"name": past_the_cut}},
    }}


@pytest.mark.parametrize("held", ["a value", "a column", "a long value", "a CRS"])
def test_the_rows_a_dependent_is_handed_hold_no_key_its_upstream_was_handed(app, tmp_curio, monkeypatch, held):
    """A node of a Solve is handed what the node upstream of it made, its
    columns and a few rows. A key the upstream's code was handed, which its
    output holds, is in no text of them, not even in part."""
    import json

    from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, holds_a_part
    from utk_curio.common import redaction

    rows = _handed(app, monkeypatch, {"art-up": _preview_holding(held)})[1]
    said = json.dumps(rows, ensure_ascii=False)
    assert "Loop" in said, said
    assert not redaction.holds(said, [PLAIN_SHORT, LONG]), said
    assert PLAIN_SHORT not in said and not holds_a_part(said, LONG), said


def test_what_solve_this_node_reads_of_its_result_holds_no_key(app, tmp_curio, monkeypatch):
    """Solve this node reads its node's result, which its checks quote, as a
    Solve reads each of its nodes': holding none of the saved keys of
    whoever asked for it."""
    import json

    from utk_curio.backend.app.agents.application.solve import node_solve
    from utk_curio.backend.app.execution import runner
    from utk_curio.backend.app.users.connection_keys import default_store
    from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, holds_a_part
    from utk_curio.common import redaction

    store = default_store()
    store.put(KEY, "pin", "api.example.org", PLAIN_SHORT)
    store.put(KEY, "tok", "api.example.org", LONG)
    monkeypatch.setattr(runner, "load_artifact_preview", lambda artifact_id, *args, **kwargs: _frame(
        {"area": ["Loop", f"see {PLAIN_SHORT}"], f"x {LONG}": [None, None]}))
    handed = {}

    def rounds(*args, **kwargs):
        handed.update(kwargs)
        return {"verdict": "fail", "attempts": [], "rounds": 0}
        yield  # the rounds are a generator

    monkeypatch.setattr(node_solve.agents_rounds, "_verified_content_rounds", rounds)
    monkeypatch.setattr(node_solve.agents_dataflow_block, "compose", lambda *args, **kwargs: "")
    node = {"id": "n1", "type": PY, "title": "Load", "goal": "load the counts", "content": ""}
    spec = {"dataflow": {"nodes": [node], "edges": []}}
    with app.test_request_context():
        list(node_solve._run_node_loop(
            KEY, PID, "att-1", None, spec, node, None, "coord", "s1", "e1", None,
            manifest=None, grounding_base={"keys": KEY}, dataset_paths={}, catalog_rows=None, acting_user=None,
        ))
        said = json.dumps(handed["result_summary_fn"]("art-n1"), ensure_ascii=False)
    assert "Loop" in said, said
    assert not redaction.holds(said, [PLAIN_SHORT, LONG]), said
    assert PLAIN_SHORT not in said and not holds_a_part(said, LONG), said


def test_what_a_node_is_told_it_emptied_is_its_own_and_holds_no_key(app, tmp_curio, monkeypatch):
    """A Solve reads a node's result as it reads the rows it handed the node
    of its inputs: a column an input handed on empty is not one the node
    emptied, whatever its name, and what the check tells the builder of the
    columns the node emptied holds no key."""
    from utk_curio.backend.app.agents.domain import result_shape
    from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, holds_a_part
    from utk_curio.common import redaction

    empty = [None, None]
    batch, rows = _handed(app, monkeypatch, {
        "art-up": _frame({"area": ["Loop", "Austin"], PLAIN_SHORT: empty}),
        "art-down": _frame({"area": ["Loop", "Austin"], PLAIN_SHORT: empty, f"x {LONG}": empty}),
    })
    with app.test_request_context():
        result = batch.schema_of_artifact("art-down")
    emptied = result_shape.created_null_columns(result, rows)
    assert len(emptied) == 1, emptied
    told = result_shape.null_refusal_text(columns=emptied, summary=result, upstream_outputs=rows)
    assert not redaction.holds(told, [PLAIN_SHORT, LONG]) and not holds_a_part(told, LONG), told
