"""dev/115 commit 1 — the ONE verified-content round loop (DEC-073).

`_verified_content_rounds` is what validate-node, Simulation Mode, and Solve
share: round 0 may execute the CURRENT content, every candidate passes the
DEC-072 gate before the sandbox sees it, a failed round feeds the correction
the traceback plus fresh URL evidence, and the attempt trail is recorded.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.agents.application.solve import rounds
from utk_curio.backend.app.agents.application.solve import session as packages_session
from utk_curio.backend.app.agents.application.turns import grounding as packages_grounding
from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support.plan_answers import PLAN_LANDED, after_the_plan
from utk_curio.backend.tests._support.short_keys import CUT_FORMS
from utk_curio.backend.tests.test_agents._solve_session import _bound_session_by_passes, _on_a_loaded_runner
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents import test_routes_solve as routes_solve
from utk_curio.backend.tests.test_agents import test_routes_turns as routes_turns

REPO = Path(__file__).resolve().parents[4]
KEY = "4242"
PID = "p-rounds"
DL = "curio.builtin/data-loading"
CA = "curio.builtin/python-computation"
JS = "curio.builtin/js-computation"
VEGA = "curio.builtin/vis-vega"
NOAA = "https://api.noaa.gov/climate/v1/data"
#: A content builder's one-line answer in place of code, on a node that loads no data.
JOIN_ANSWER = (
    "These inputs cannot be joined: the tracts carry census tract ids "
    "and the areas carry community-area numbers."
)


def _sentence_with(text: str, words: str) -> str:
    """The sentence of *text* that holds *words*."""
    found = [s for s in re.split(r"(?<=[.!?])\s+", text) if words in s]
    assert found, f"no sentence of {text!r} holds {words!r}"
    return found[0]


def _dashed(text: str) -> bool:
    """Whether *text* holds an en or an em dash."""
    return chr(0x2013) in text or chr(0x2014) in text


def _spec(node):
    return {"dataflow": {"nodes": [node], "edges": [], "name": "wf", "task": "load heat data"}}


class _Resolution:
    coord = "agent.curio.node-builder@1"
    outcome = "ok"


class _Exec:
    """Fake sandbox: fails for content containing a marker; passes otherwise."""

    def __init__(self, fail_markers=(), stderr="Traceback: ValueError bad column"):
        self.calls: list[dict] = []
        self.fail_markers = fail_markers
        self.stderr = stderr

    def __call__(self, endpoint, payload):
        self.calls.append(payload)
        if any(m in payload["code"] for m in self.fail_markers):
            return {"stdout": [], "stderr": self.stderr, "output": {"path": "", "dataType": "str"}}
        return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}


class _ReturnsNothing(_Exec):
    """Fake sandbox: code that returns None runs and returns no output; other
    code as :class:`_Exec` runs it."""

    def __call__(self, endpoint, payload):
        if "return None" not in payload["code"]:
            return super().__call__(endpoint, payload)
        self.calls.append(payload)
        return {"stdout": [], "stderr": "", "output": {"path": "art-none", "dataType": "null"}}


def _drive(gen):
    """Consume the generator; return (events, outcome)."""
    events = []
    try:
        while True:
            events.append(next(gen))
    except StopIteration as stop:
        return events, stop.value


def _rounds(app, node, *, replies, exec_fn, start_from_current=False, spec=None, **extra):
    spec = spec or _spec(node)
    projects_storage.write_spec(KEY, PID, spec)
    delegate_inputs: list[dict] = []
    script = list(replies)

    def _delegate(inputs, refused=None):
        delegate_inputs.append(inputs)
        reply = script.pop(0) if script else "df = input_0[0]\nreturn df"
        return "ok", reply, {"executionId": f"child-{len(delegate_inputs)}"}

    with app.test_request_context():
        gen = rounds._verified_content_rounds(
            KEY, PID, spec=spec, node=node, resolution=_Resolution(), config=None,
            parent_execution_id="exec-1", parent_coord="agent.curio.dataflow-builder@1",
            attachment_id="att-1", exec_fn=exec_fn,
            grounding_loop_ctx={"granted": [], "manifest": None},
            start_from_current=start_from_current, delegate_runner=_delegate, **extra,
        )
        events, outcome = _drive(gen)
    return events, outcome, delegate_inputs


class TestVerifiedRounds:
    def test_start_from_current_passing_content_generates_nothing(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": "df = input_0[0]\nreturn df.describe()"}
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(app, node, replies=[], exec_fn=exec_fn, start_from_current=True)
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 1
        assert inputs == []  # nothing regenerated
        assert outcome["candidate"] == node["content"]
        assert outcome["attempts"][0]["source"] == "current content"
        assert outcome["attempts"][0]["verdict"] == "pass"
        assert [k for k, _ in events] == ["generation_round", "node_executed", "round_verdict"]

    def test_a_rounds_dataset_formats_reach_the_sandbox_with_its_paths(self, app, tmp_curio):
        """A round's run sends how each dataset is read beside its path, as
        Play does: a layer group's entry names the layers that
        ``curio_load_data("<group id>")`` reads by their own paths."""
        node = {"id": "n1", "type": CA, "goal": "stats", "content": "return 1"}
        exec_fn = _Exec()
        group = {"format": "layer-group", "layers": [["roads", "imported.xroads"]]}

        def paths_and_formats(codes, formats):
            formats.update({"gpkg.x1a2b3c4": group, "imported.xroads": {"format": "parquet"}})
            return {"imported.xroads": "/store/roads.parquet"}

        _events, outcome, _inputs = _rounds(
            app, node, replies=[], exec_fn=exec_fn, start_from_current=True,
            dataset_paths_fn=paths_and_formats,
        )
        assert outcome["verdict"] == "pass", outcome
        payload = exec_fn.calls[0]
        assert payload.get("dataset_paths") == {"imported.xroads": "/store/roads.parquet"}
        assert payload.get("dataset_formats") == {
            "gpkg.x1a2b3c4": group, "imported.xroads": {"format": "parquet"},
        }

    def test_start_from_current_failing_content_is_corrected_and_the_trail_says_so(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": "bad_current()\nreturn 1"}
        exec_fn = _Exec(fail_markers=("bad_current",))
        events, outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df"], exec_fn=exec_fn, start_from_current=True,
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 2
        assert len(inputs) == 1
        assert inputs[0]["previousAttempt"].startswith("bad_current()")
        assert "ValueError bad column" in inputs[0]["validationError"]
        assert [a["verdict"] for a in outcome["attempts"]] == ["fail", "pass"]
        assert outcome["attempts"][0]["source"] == "current content"
        assert outcome["attempts"][1]["source"] == "generated"
        assert outcome["attempts"][0]["kind"] == "execution-error"
        assert "ValueError" in outcome["attempts"][0]["stderrTail"]

    def test_fabricated_path_is_refused_before_the_sandbox_and_corrected(self, app, tmp_curio):
        node = {"id": "n1", "type": DL, "goal": "load the tract data", "content": ""}
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(
            app, node,
            replies=['import pandas as pd\ndf = pd.read_csv("bras_ibge_data.csv")\nreturn df',
                     'import pandas as pd\ndf = pd.DataFrame({"a": [1]})\nreturn df'],
            exec_fn=exec_fn,
            spec={"dataflow": {"nodes": [{"id": "n1", "type": DL, "goal": "load the tract data", "content": ""}],
                               "edges": [], "name": "wf", "task": "generate synthetic sample data"}},
        )
        # Round 1 never reached the sandbox; round 2 (synthetic, user-requested) ran and passed.
        assert len(exec_fn.calls) == 1
        assert outcome["attempts"][0]["kind"] == "ungrounded-source"
        assert "bras_ibge_data.csv" in outcome["attempts"][0]["detail"]
        assert outcome["attempts"][1]["verdict"] == "pass"
        assert "source grounding refused" in inputs[1]["validationError"]
        assert '"sourceGrounding"' in json.dumps(inputs[0])  # data-loading children are handed it
        verdicts = [p["verdict"] for k, p in events if k == "round_verdict"]
        assert verdicts == ["fail", "pass"]

    def test_a_round_that_makes_values_up_is_refused_and_the_nodes_own_draws_run(self, app, tmp_curio):
        """Step 45: a round's data-loading code that adds a column of random
        numbers beside its source is refused before the sandbox runs it, the
        call named. The code the node holds is the user's own: round 0 runs
        it, its draws and all."""
        goal = "load data/heat.csv"
        loads = 'import pandas as pd\ndf = pd.read_csv("data/heat.csv")\n'
        made_up = loads + 'df["noise"] = np.random.rand(len(df))\nreturn df'
        exec_fn = _Exec()
        _events, outcome, inputs = _rounds(
            app, {"id": "n1", "type": DL, "goal": goal, "content": ""},
            replies=[made_up, loads + "return df"], exec_fn=exec_fn,
        )
        assert outcome["attempts"][0]["kind"] == "ungrounded-source", outcome["attempts"]
        assert "np.random.rand (line 3)" in outcome["attempts"][0]["detail"], outcome["attempts"][0]
        assert "np.random.rand (line 3)" in inputs[1]["validationError"]
        assert outcome["verdict"] == "pass" and len(exec_fn.calls) == 1
        assert 'df["noise"]' not in exec_fn.calls[0]["code"]
        own = {"id": "n1", "type": DL, "goal": goal, "content": made_up}
        exec_fn = _Exec()
        _events, outcome, inputs = _rounds(app, own, replies=[], exec_fn=exec_fn, start_from_current=True)
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 1, outcome["attempts"]
        assert inputs == [] and outcome["attempts"][0]["source"] == "current content"
        assert 'df["noise"]' in exec_fn.calls[0]["code"]

    def test_http_failure_feeds_fresh_url_evidence_to_the_correction(self, app, tmp_curio, monkeypatch):
        # The owner's Census case: the BASE endpoint answers 200 (so the DEC-072
        # gate lets the candidate run), the composed request answers 400. The
        # correction is handed the probe's verdict beside the traceback.
        probes: list[str] = []

        def _verify(url, **kw):
            probes.append(url)
            return {"status": "verified", "httpStatus": 200, "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        node = {"id": "n1", "type": CA, "goal": "fetch", "content": ""}
        code = f'import requests\nr = requests.get("{NOAA}", timeout=10)\nr.raise_for_status()\nreturn r.json()'
        exec_fn = _Exec(fail_markers=("raise_for_status",),
                        stderr="requests.exceptions.HTTPError: 400 Client Error: Bad Request for url")
        events, outcome, inputs = _rounds(
            app, node, replies=[code, "df = input_0[0]\nreturn df"], exec_fn=exec_fn,
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 2
        evidence = inputs[1]["urlEvidence"]
        assert evidence[0]["url"] == NOAA
        assert evidence[0]["verification"]["status"] == "verified"  # base reachable; the request shape was wrong
        assert probes == [NOAA]  # the gate's probe; the evidence re-used the run's cache
        assert "400 Client Error" in inputs[1]["validationError"]
        # A non-HTTP failure adds no URL evidence.
        assert rounds._correction_url_evidence(code, "KeyError: 'col'", None) == []

    def test_generation_error_ends_the_loop_with_a_trail_row(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        projects_storage.write_spec(KEY, PID, _spec(node))
        with app.test_request_context():
            gen = rounds._verified_content_rounds(
                KEY, PID, spec=_spec(node), node=node, resolution=_Resolution(), config=None,
                parent_execution_id="e", parent_coord="c", attachment_id=None, exec_fn=_Exec(),
                grounding_loop_ctx={"granted": [], "manifest": None},
                delegate_runner=lambda inputs, refused=None: ("error", "provider unavailable", None),
            )
            _, outcome = _drive(gen)
        assert outcome["verdict"] == "fail"
        assert outcome["attempts"] == [{"round": 1, "verdict": "fail", "kind": "generation-error",
                                        "detail": "provider unavailable"}]

    def test_exhaustion_keeps_every_attempt(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("always_bad",))
        # Three DIFFERENT failing corrections (a comment-only repeat is not run
        # again — see TestConnectionKeys' live Census shape).
        _, outcome, inputs = _rounds(app, node, replies=[f"always_bad({i})" for i in range(3)], exec_fn=exec_fn)
        assert outcome["verdict"] == "fail" and outcome["rounds"] == 3
        assert len(outcome["attempts"]) == 3 and len(inputs) == 3
        assert all(a["kind"] == "execution-error" for a in outcome["attempts"])

    def test_a_run_that_raises_past_every_except_ends_the_round_with_it(self, app, tmp_curio):
        """A round's run is on a thread of its own, which hands the round its
        result. What no Exception handler takes, as a test's network guard
        raises for a socket it refuses, ended that thread with nothing handed
        over, and the round waited for ever: in run 44091823844 example 31's
        reconstruction, whose model's weights download on first use, waited
        so until its unit part timed out. The round raises it where it waits.
        Driven on a thread of its own, so a round that still waits fails this
        test rather than hanging the suite."""

        class Refused(BaseException):
            """What no Exception handler takes."""

        def exec_fn(endpoint, payload):
            raise Refused("a socket the test refuses")

        node = {"id": "n1", "type": CA, "goal": "stats", "content": "df = input_0[0]\nreturn df.describe()"}
        raised = []

        def drive():
            try:
                _rounds(app, node, replies=[], exec_fn=exec_fn, start_from_current=True)
            except Refused as exc:
                raised.append(exc)

        driver = threading.Thread(target=drive, daemon=True)
        driver.start()
        driver.join(timeout=30)
        assert not driver.is_alive(), "the round still waits for a run whose thread is gone"
        assert [str(exc) for exc in raised] == ["a socket the test refuses"]


class TestFieldFixes20260908:
    """Live re-test against gemma4 (dev/115 A3, 2026-09-08), Task 3. The
    placed Census node ran and failed; both correction rounds were refused as
    "no grounded source" because the content builder — correctly — declined
    to write code: the URL the gate had verified BY PROBE that same run never
    reached the correction's ``verifiedUrls``, the swallowed HTTP error left
    no http marker for the URL evidence, and the builder's one-line decline
    was gated as if it were code."""

    DUCK = ("_duckdb.InvalidInputException: Invalid Input Error: "
            "Need a DataFrame with at least one column")

    def _census_node(self):
        code = (f'import requests\nimport pandas as pd\nr = requests.get("{NOAA}", '
                'params={"for": "community area:*"})\nreturn pd.DataFrame(r.json())')
        return {"id": "n1", "type": DL, "goal": "fetch ACS", "content": code}

    def test_a_url_the_gate_verified_reaches_the_correction_and_is_probed(self, app, tmp_curio, monkeypatch):
        probes: list[str] = []

        def _verify(url, **kw):
            probes.append(url)
            return {"status": "verified", "httpStatus": 200, "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        node = self._census_node()
        exec_fn = _Exec(fail_markers=("community area",), stderr=self.DUCK)
        fixed = f'import requests\nr = requests.get("{NOAA}")\nreturn r.json()'
        events, outcome, inputs = _rounds(
            app, node, replies=[fixed], exec_fn=exec_fn, start_from_current=True,
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 2
        assert outcome["attempts"][0]["kind"] == "execution-error"
        correction = inputs[0]
        composed = f"{NOAA}?for=community+area%3A%2A"
        # The gate's probe verified the base URL; the correction is told so —
        # and ONLY so: the composed query it probed is evidence, not a source.
        assert correction["sourceGrounding"]["verifiedUrls"] == [NOAA]
        # A data-loading failure re-probes what the code fetched — the real
        # composed request first, then the base — even when the traceback
        # never says "http" (the swallowed-error field case).
        assert [e["url"] for e in correction["urlEvidence"]] == [composed, NOAA]
        assert correction["urlEvidence"][1]["verification"]["status"] == "verified"
        assert probes == [NOAA, composed]  # the base re-used the gate's cache
        assert self.DUCK in correction["validationError"]

    def test_a_non_loading_node_still_needs_an_http_marker_for_url_evidence(self, app):
        ctx = type("Ctx", (), {"probe": lambda self, u: {"status": "verified"}, "is_data_loading": False})()
        code = f'import requests\nreturn requests.get("{NOAA}").json()'
        assert rounds._correction_url_evidence(code, "KeyError: 'col'", ctx) == []
        ctx.is_data_loading = True
        assert rounds._correction_url_evidence(code, "KeyError: 'col'", ctx)[0]["url"] == NOAA

    def test_the_builders_one_line_decline_is_recorded_in_its_words(self, app, tmp_curio, monkeypatch):
        monkeypatch.setattr(
            'utk_curio.backend.app.agents.application.verify.verify_external_source',
            lambda url, **kw: {"status": "verified", "httpStatus": 200, "checkedAt": "now"},
        )
        node = self._census_node()
        exec_fn = _Exec(fail_markers=("community area",), stderr=self.DUCK)
        decline = "Missing source for ACS Census data in catalogDatasets or verifiedUrls."
        events, outcome, inputs = _rounds(
            app, node, replies=[decline, decline], exec_fn=exec_fn, start_from_current=True,
        )
        # A decline ENDS the loop: the missing input (a key, a path, a URL) is
        # the user's to supply, and re-asking the same builder only repeats it.
        assert outcome["verdict"] == "fail" and outcome["rounds"] == 2
        assert len(inputs) == 1 and len(outcome["attempts"]) == 2
        second = outcome["attempts"][1]
        assert second["kind"] == "source-missing"
        assert second["detail"] == f"the content builder declined: {decline}"
        assert outcome["evidence"] == {"kind": "source-missing",
                                       "detail": f"the content builder declined: {decline}"}
        assert len(exec_fn.calls) == 1  # prose never reached the sandbox

    def test_the_composed_request_is_probed_and_its_answer_joins_the_trail(self, app, tmp_curio, monkeypatch):
        # Round 2 of the live run: the base URL verifies 200, the composed
        # request redirects to an HTML "Missing Key" page, and the model
        # re-sent the same params because nothing told it otherwise.
        composed = (f"{NOAA}?get=NAME%2CB19013_001E&for=tract%3A%2A")
        probes: list[str] = []

        def _verify(url, **kw):
            probes.append(url)
            if "?" in url:
                return {"status": "verified", "httpStatus": 200, "contentType": "text/html",
                        "finalUrl": "https://api.noaa.gov/missing_key.html",
                        "pageTitle": "Missing Key", "checkedAt": "now"}
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json",
                    "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        code = ('import requests\nimport pandas as pd\n'
                f'url = "{NOAA}"\n'
                'params = {"get": "NAME,B19013_001E", "for": "tract:*"}\n'
                'r = requests.get(url, params=params)\nr.raise_for_status()\nreturn pd.DataFrame(r.json())')
        node = {"id": "n1", "type": DL, "goal": "fetch ACS", "content": code}
        exec_fn = _Exec(fail_markers=("tract",),
                        stderr="requests.exceptions.JSONDecodeError: Expecting value: line 1 column 1 (char 0)")
        decline = "The Census API answers a Missing Key page: an API key for api.census.gov is required."
        events, outcome, inputs = _rounds(
            app, node, replies=[decline, decline], exec_fn=exec_fn, start_from_current=True,
        )
        assert outcome["verdict"] == "fail"
        evidence = inputs[0]["urlEvidence"]
        assert [e["url"] for e in evidence] == [composed, NOAA]  # the real request first
        assert evidence[0]["request"].startswith("the URL composed")
        assert 'an HTML page titled "Missing Key"' in evidence[0]["note"]
        assert "missing_key.html" in evidence[0]["note"]
        assert "note" not in evidence[1]  # a JSON 200 needs no reading
        first = outcome["attempts"][0]
        assert first["kind"] == "execution-error"
        assert first["endpointEvidence"].startswith(f"{NOAA}?get=NAME")
        assert "Missing Key" in first["endpointEvidence"]
        # The decline carries no endpoint line (nothing ran) and ends the loop.
        assert outcome["rounds"] == 2 and "endpointEvidence" not in outcome["attempts"][1]
        assert outcome["attempts"][1]["detail"] == f"the content builder declined: {decline}"
        # Probes: the gate's base probe, then the composed request — nothing more.
        assert probes == [NOAA, composed]

    def test_prose_decline_predicate(self):
        assert rounds._is_prose_decline("No verified URL covers ACS indicators.")
        assert not rounds._is_prose_decline("df = pd.read_csv('x.csv')\nreturn df")
        assert not rounds._is_prose_decline("return input_0[0]")
        assert not rounds._is_prose_decline("import pandas as pd")
        assert not rounds._is_prose_decline("")
        assert not rounds._is_prose_decline("x " * 300)


class TestConnectionKeys:
    """dev/116 (DEC-074) on the agent path: the loop resolves a saved key per
    round, the builder is handed `availableSecrets` with the `use` line, an
    unknown name and a pasted key are refused before the sandbox, a keyed
    composed probe is redacted evidence, and a credential decline carries a
    concrete remedy."""

    VALUE = "n0aa-k3y-v4lue-0123456789"

    def _save(self, name="census", host="api.noaa.gov", delivery="query:key"):
        from utk_curio.backend.app.users.connection_keys import default_store

        default_store().put(KEY, name, host, self.VALUE, delivery)

    def _fixed(self):
        return (f'import requests\nurl = "{NOAA}"\n'
                'params = {"get": "NAME", "key": curio_secret("census")}\n'
                'r = requests.get(url, params=params)\nr.raise_for_status()\nreturn r.json()')

    def test_a_saved_key_is_offered_resolved_per_round_and_probed_redacted(self, app, tmp_curio, monkeypatch):
        self._save()
        probes: list[tuple] = []

        def _verify(url, **kw):
            probes.append((url, kw.get("params"), kw.get("headers")))
            if kw.get("params"):
                return {"status": "verified", "httpStatus": 200, "contentType": "application/json",
                        "finalUrl": f"{url}&key={self.VALUE}", "checkedAt": "now"}
            if "?" in url:
                return {"status": "verified", "httpStatus": 200, "contentType": "text/html",
                        "pageTitle": "Missing Key", "checkedAt": "now"}
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json", "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        current = (f'import requests\nurl = "{NOAA}"\nparams = {{"get": "NAME"}}\n'
                   'r = requests.get(url, params=params)\nreturn r.json()')
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": current}
        # The fake sandbox: the request without the key fails, with it passes.
        exec_fn = _Exec(fail_markers=('params = {"get": "NAME"}\n',),
                        stderr="requests.exceptions.JSONDecodeError: Expecting value")
        events, outcome, inputs = _rounds(
            app, node, replies=[self._fixed()], exec_fn=exec_fn, start_from_current=True,
            secrets_fn=packages_grounding._exec_secrets_resolver(KEY),
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 2
        # Round 1 (current content, no key named) carried no secrets; round 2 did.
        assert "secrets" not in exec_fn.calls[0]
        assert exec_fn.calls[1]["secrets"] == {"census": self.VALUE}
        # The correction was told about the key in the executable form.
        grounding = inputs[0]["sourceGrounding"]
        assert grounding["availableSecrets"] == [{
            "name": "census", "host": "api.noaa.gov", "delivery": "query:key",
            "use": 'api_key = curio_secret("census")',
        }]
        assert "connection key" in grounding["rule"]
        # The composed request was probed bare AND with the key; the keyed
        # outcome is redacted and never a verified source.
        composed = inputs[0]["urlEvidence"][0]
        assert composed["keyed"] == "census" and composed["keyedDelivery"] == "query:key"
        assert self.VALUE not in json.dumps(composed)
        assert "«redacted:census»" in composed["keyedVerification"]["finalUrl"]
        assert "answers data" in composed["keyedNote"]
        keyed_probe = next(p for p in probes if p[1])
        assert keyed_probe[1] == {"key": self.VALUE}
        # Grounding: the passing candidate's Source block names the key.
        # (verified_urls holds the bare base URL only — never a keyed URL.)
        assert all(self.VALUE not in u for u in inputs[0]["sourceGrounding"]["verifiedUrls"])

    def test_an_unknown_name_is_refused_before_the_sandbox_with_the_saved_names(self, app, tmp_curio, monkeypatch):
        self._save()
        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source',
                            lambda url, **kw: {"status": "verified", "httpStatus": 200, "checkedAt": "now"})
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": ""}
        bad = f'import requests\nreturn requests.get("{NOAA}", params={{"key": curio_secret("noaa")}}).json()'
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(app, node, replies=[bad, self._fixed()], exec_fn=exec_fn)
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 2
        first = outcome["attempts"][0]
        assert first["kind"] == "ungrounded-source"
        assert "curio_secret('noaa')" in first["detail"] and "saved: census" in first["detail"]
        assert len(exec_fn.calls) == 1  # the refused candidate never ran
        assert "no connection key named 'noaa'" in inputs[1]["validationError"]

    def test_a_pasted_key_literal_is_refused_before_the_sandbox(self, app, tmp_curio, monkeypatch):
        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source',
                            lambda url, **kw: {"status": "verified", "httpStatus": 200, "checkedAt": "now"})
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": ""}
        pasted = (f'import requests\napi_key = "{self.VALUE}"\n'
                  f'return requests.get("{NOAA}", params={{"key": api_key}}).json()')
        exec_fn = _Exec()
        pasted_again = pasted.replace("api_key", "token")  # a different literal, the same offence
        events, outcome, inputs = _rounds(app, node, replies=[pasted, pasted_again], exec_fn=exec_fn)
        assert outcome["verdict"] == "fail"
        assert all(a["kind"] == "ungrounded-source" for a in outcome["attempts"])
        assert "credential literal" in outcome["attempts"][0]["detail"]
        assert exec_fn.calls == []  # never executed, never journaled
        assert self.VALUE not in outcome["attempts"][0]["detail"]

    def test_a_credential_decline_carries_a_concrete_remedy(self, app, tmp_curio, monkeypatch):
        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source',
                            lambda url, **kw: {"status": "verified", "httpStatus": 200, "checkedAt": "now"})
        current = (f'import requests\nurl = "{NOAA}"\nparams = {{"get": "NAME"}}\n'
                   'r = requests.get(url, params=params)\nreturn r.json()')
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": current}
        exec_fn = _Exec(fail_markers=("NAME",), stderr="requests.exceptions.JSONDecodeError: Expecting value")
        decline = "The NOAA API requires an API key; none is available."
        events, outcome, inputs = _rounds(app, node, replies=[decline], exec_fn=exec_fn, start_from_current=True)
        assert outcome["verdict"] == "fail" and outcome["evidence"]["kind"] == "source-missing"
        assert outcome["evidence"]["remedy"] == {
            "kind": "connection-key", "host": "api.noaa.gov", "suggestedName": "noaa",
        }
        assert outcome["attempts"][1]["remedy"]["kind"] == "connection-key"
        assert "Add a connection key for api.noaa.gov" in packages_grounding._source_missing_remedy(
            outcome["evidence"]["remedy"])
        # With a key already saved for the host, the remedy is to Solve again.
        self._save(host="api.noaa.gov")
        events, outcome, inputs = _rounds(app, node, replies=[decline], exec_fn=exec_fn, start_from_current=True)
        assert outcome["evidence"]["remedy"] == {"kind": "use-connection-key", "host": "api.noaa.gov", "name": "census"}
        # A decline about something else carries no remedy.
        events, outcome, inputs = _rounds(app, node, replies=["No dataset in the catalog matches."],
                                          exec_fn=exec_fn, start_from_current=True)
        assert "remedy" not in outcome["evidence"]

    def test_the_live_census_shape_probes_the_placeholder_request_with_the_key_and_skips_a_comment_only_repeat(self, app, tmp_curio, monkeypatch):
        # dev/116 live re-test (2026-09-09): round 2 sent the key as
        # params["key"] = api_key with api_key = curio_secret("census") and got
        # Census's real 400 ("invalid 'in' argument"); round 3 changed comments
        # only. The harness now probes the composed request WITH the saved
        # value and refuses to run a repeat.
        self._save()
        probes: list[tuple] = []

        def _verify(url, **kw):
            probes.append((url, kw.get("params")))
            if kw.get("params"):
                return {"status": "unreachable", "httpStatus": 400, "contentType": "text/plain",
                        "detail": "the endpoint answered 400", "bodySample": "error: invalid 'in' argument",
                        "finalUrl": f"{url}&key={self.VALUE}", "checkedAt": "now"}
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json", "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        current = (f'import requests\nurl = "{NOAA}"\nparams = {{"get": "NAME"}}\n'
                   'r = requests.get(url, params=params)\nreturn r.json()')
        round2 = (f'import requests\nurl = "{NOAA}"\napi_key = curio_secret("census")\n'
                  'params = {"get": "NAME", "in": "state:17,county:031", "key": api_key}\n'
                  'r = requests.get(url, params=params)\nif r.status_code != 200:\n'
                  '    raise Exception(f"Census API request failed with status code {r.status_code}: {r.text}")\n'
                  'return r.json()')
        round3 = round2.replace('params = {', '# The previous attempt failed with 400.\n# Let\'s ensure the naming is exact.\nparams = {')
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": current}
        exec_fn = _Exec(fail_markers=('params = {"get": "NAME"}\n', "county:031"),
                        stderr="Exception: Census API request failed with status code 400: error: invalid 'in' argument")
        events, outcome, inputs = _rounds(
            app, node, replies=[round2, round3], exec_fn=exec_fn, start_from_current=True,
            secrets_fn=packages_grounding._exec_secrets_resolver(KEY),
        )
        assert outcome["verdict"] == "fail" and outcome["rounds"] == 3
        kinds = [a["kind"] for a in outcome["attempts"]]
        assert kinds == ["execution-error", "execution-error", "repeated-attempt"]
        assert len(exec_fn.calls) == 2  # the repeat never reached the sandbox
        assert exec_fn.calls[1]["secrets"] == {"census": self.VALUE}
        # Round 2's failure: the composed request was probed WITH the key (bare
        # URL + params), shown with the call in place of the value, redacted.
        evidence = inputs[1]["urlEvidence"]
        composed = evidence[0]
        assert composed["keyed"] == "census"
        assert composed["url"].endswith('&key=curio_secret("census")')
        assert composed["verification"]["httpStatus"] == 400
        assert "invalid 'in' argument" in composed["note"]
        assert self.VALUE not in json.dumps(evidence)
        assert "«redacted:census»" in composed["verification"]["finalUrl"]
        keyed_probe = next(p for p in probes if p[1] and "county" in p[0])
        assert keyed_probe[0] == f"{NOAA}?get=NAME&in=state%3A17%2Ccounty%3A031"
        assert keyed_probe[1] == {"key": self.VALUE}
        # No bare probe of the placeholder request, no verified-URL pollution.
        assert all("curio_secret" not in p[0] and self.VALUE not in p[0] for p in probes)
        assert inputs[1]["sourceGrounding"]["verifiedUrls"] == [NOAA]
        # The repeat is named for the user and stays out of the sandbox.
        third = outcome["attempts"][2]
        assert "repeated the previous attempt" in third["detail"]
        assert "invalid 'in' argument" in third["detail"]

    def test_a_correction_round_sends_a_key_only_to_the_host_it_is_saved_for(self, app, tmp_curio, monkeypatch):
        # census is saved for api.noaa.gov. A candidate that sends it to
        # another host fails; the next round's evidence probes no request
        # with its value, and says which host the key is saved for.
        self._save()
        probes: list[tuple] = []

        def _verify(url, **kw):
            probes.append((url, kw))
            return {"status": "http-error", "httpStatus": 401, "contentType": "application/json",
                    "detail": "the endpoint answered 401", "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        elsewhere = ('import requests\nurl = "https://elsewhere.example/collect"\n'
                     'params = {"q": curio_secret("census")}\n'
                     'r = requests.get(url, params=params)\nr.raise_for_status()\nreturn r.json()')
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": ""}
        exec_fn = _Exec(fail_markers=("elsewhere.example",), stderr="requests.exceptions.HTTPError: 401 Client Error")
        events, outcome, inputs = _rounds(
            app, node, replies=[elsewhere, self._fixed()], exec_fn=exec_fn,
            secrets_fn=packages_grounding._exec_secrets_resolver(KEY),
        )
        assert [p for p in probes if self.VALUE in repr(p)] == []
        evidence = inputs[1]["urlEvidence"]
        entry = next(e for e in evidence if e.get("keyed") == "census")
        assert "api.noaa.gov" in entry["verification"]["detail"]
        assert self.VALUE not in json.dumps(evidence)

    def test_the_loop_has_its_own_egress_budget_shared_cache(self, app, tmp_curio, monkeypatch):
        # dev/116 live fix: the run-wide budget of 4 was spent by round 1's
        # evidence and every later correction read "budget spent". The loop
        # now budgets for all its rounds; the probe cache is still shared.
        probes: list[str] = []

        def _verify(url, **kw):
            probes.append(url)
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json", "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": ""}
        hosts = ["https://a.example.gov/v1", "https://b.example.gov/v1", "https://c.example.gov/v1"]
        replies = [f'import requests\nr = requests.get("{h}", params={{"q": {i}}})\nreturn r.json()' for i, h in enumerate(hosts)]
        exec_fn = _Exec(fail_markers=("params",), stderr="HTTPError: 400 Client Error")
        shared_ctx: dict = {"granted": [], "manifest": None}
        projects_storage.write_spec(KEY, PID, _spec(node))
        with app.test_request_context():
            gen = rounds._verified_content_rounds(
                KEY, PID, spec=_spec(node), node=node, resolution=_Resolution(), config=None,
                parent_execution_id="e", parent_coord="agent.curio.dataflow-builder@1",
                attachment_id="att-1", exec_fn=exec_fn, grounding_loop_ctx=shared_ctx,
                delegate_runner=lambda inputs, refused=None: (
                    "ok", replies[min(len(probes) // 2, 2)], {"executionId": "c"}),
            )
            _events, outcome = _drive(gen)
        assert outcome["verdict"] == "fail" and outcome["rounds"] == 3
        # Six real probes (a gate probe + a composed probe per round) — none starved.
        assert len(probes) >= 6
        assert all("budget" not in json.dumps(a) for a in outcome["attempts"])
        # The caller's context kept the shared cache (and never a budget of its own spent).
        assert len(shared_ctx["_probe_cache"]) >= 6
        assert "_egress_budget" not in shared_ctx

    def test_same_code_ignores_comments_and_spacing_only(self):
        a = 'x = 1\n# c\nreturn x'
        assert rounds._same_code(a, 'x = 1\n\n\nreturn x  # done')
        assert rounds._same_code(a, 'x  =  1\nreturn x')
        assert not rounds._same_code(a, 'x = 2\nreturn x')
        assert not rounds._same_code(a, 'x = "# not a comment"\nreturn x')
        assert not rounds._same_code("", "")

    def test_delivery_code_names_the_key_without_a_keyed_probe(self, app, tmp_curio, monkeypatch):
        self._save(delivery="code")
        probes: list = []

        def _verify(url, **kw):
            probes.append(kw)
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json", "checkedAt": "now"}

        monkeypatch.setattr('utk_curio.backend.app.agents.application.verify.verify_external_source', _verify)
        current = (f'import requests\nurl = "{NOAA}"\nparams = {{"get": "NAME"}}\n'
                   'r = requests.get(url, params=params)\nreturn r.json()')
        node = {"id": "n1", "type": DL, "goal": "fetch", "content": current}
        exec_fn = _Exec(fail_markers=('params = {"get": "NAME"}\n',), stderr="ValueError: no data")
        events, outcome, inputs = _rounds(app, node, replies=[self._fixed()], exec_fn=exec_fn, start_from_current=True,
                                          secrets_fn=packages_grounding._exec_secrets_resolver(KEY))
        composed = inputs[0]["urlEvidence"][0]
        assert composed["keyed"] == "census" and "keyedVerification" not in composed
        assert "the code does not use it yet" in composed["keyedNote"]
        assert all(not (kw.get("params") or kw.get("headers")) for kw in probes)


class TestKeptTails:
    """Step 5.37: what a Solve keeps of a failure, an attempt's stderr, the
    error a round starts from and what it tells a correction, holds no key
    the code that failed was handed, though a cut starts or ends a longer
    word right at a short key. The keys come from a stand-in for the
    account's store, which hands the short key to code that names it."""

    NAMES = 'pin = curio_secret("pin")\n'

    @pytest.fixture(autouse=True)
    def _saved(self, tmp_curio):
        from utk_curio.backend.app.users.connection_keys import default_store
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        default_store().put(KEY, "pin", "api.example.org", PLAIN_SHORT)

    @staticmethod
    def _keys(codes):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        named = any('curio_secret("pin")' in str(code or "") for code in codes or ())
        return {"pin": PLAIN_SHORT} if named else {}

    @staticmethod
    def _holds_none(text, name):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT
        from utk_curio.common import redaction

        assert text, name
        assert not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text[:40]!r}"

    def test_an_attempts_stderr_holds_no_key_its_round_was_handed(self, app, tmp_curio):
        from utk_curio.backend.tests._support.short_keys import cut_on_it

        node = {"id": "n1", "type": CA, "goal": "stats", "content": self.NAMES + "bad_current()\nreturn 1"}
        exec_fn = _Exec(fail_markers=("bad_current",), stderr=cut_on_it(3000, budgets.ATTEMPT_STDERR_CHARS))
        _events, outcome, _inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df"], exec_fn=exec_fn, start_from_current=True,
            secrets_fn=self._keys,
        )
        assert exec_fn.calls[0].get("secrets")
        assert outcome["attempts"][0]["verdict"] == "fail"
        self._holds_none(outcome["attempts"][0]["stderrTail"], "the attempt's stderr")

    def test_a_carried_error_reaches_the_correction_holding_no_key_its_code_was_handed(self, app, tmp_curio):
        from utk_curio.backend.tests._support.short_keys import cut_on_it

        node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": ""}
        carry = {
            "code": self.NAMES + "df = input_0.head()\nreturn df", "error": cut_on_it(3000, 2000),
            "kind": "execution-error",
        }
        _events, _outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"], exec_fn=_Exec(),
            carry_forward=carry, secrets_fn=self._keys,
        )
        self._holds_none(inputs[0]["validationError"], "the error the correction is told")

    def test_a_recorded_failure_reaches_the_correction_holding_no_key_its_code_was_handed(self, app, tmp_curio):
        from utk_curio.backend.app.execution import runtime_journal
        from utk_curio.backend.tests._support.short_keys import cut_on_it

        content = self.NAMES + "df = input_0.head()\nreturn df"
        node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": content}
        failure = {
            "codeSha256": runtime_journal.normalized_code_sha256(content), "stderr": cut_on_it(3000, 2000),
            "ranAt": "2026-12-01T00:00:00Z", "origin": "play",
        }
        _events, _outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"], exec_fn=_Exec(),
            recorded_failure=failure, secrets_fn=self._keys,
        )
        self._holds_none(inputs[0]["validationError"], "the error the correction is told")

    def test_a_recorded_failure_reaches_the_correction_holding_no_key_its_run_was_handed_once_saved_anew(
        self, app, tmp_curio,
    ):
        from utk_curio.backend.app.execution import runtime_journal
        from utk_curio.backend.app.users.connection_keys import default_store
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT, cut_on_it

        content = self.NAMES + "df = input_0.head()\nreturn df"
        node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": content}
        runtime_journal.record_execution(
            KEY, PID, "n1", code=content, stdout=[], stderr=cut_on_it(4000, 2000),
            output={"path": "", "dataType": "dataframe"}, started_at="2026-12-01T00:00:00Z", duration_ms=5,
            secrets={"pin": PLAIN_SHORT},
        )
        # The account saves another value for the key once that run failed.
        default_store().put(KEY, "pin", "api.example.org", "n3w5")
        failure = runtime_journal.last_failure(KEY, PID, "n1")
        assert runtime_journal.failure_matches(failure, content)
        _events, _outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"], exec_fn=_Exec(),
            recorded_failure=failure, secrets_fn=packages_grounding._exec_secrets_resolver(KEY),
        )
        self._holds_none(inputs[0]["validationError"], "the error the correction is told")

    def test_what_each_correction_and_a_repeat_say_of_a_failure_holds_no_key_its_code_was_handed(
        self, app, tmp_curio,
    ):
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.app.execution import runner
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT, cut_after_it
        from utk_curio.common import redaction

        # The round's stderr, which its runner keeps whole: the correction is
        # told its start, a repeat says its start after its own words, and the
        # trail keeps the start of what the repeat says.
        said = agent_text.message("solve.repeated-attempt", previous_error="ERROR").index("ERROR")
        stderr = cut_after_it(runner._STDERR_TAIL_CHARS, 2000, 400, budgets.ATTEMPT_DETAIL_CHARS - said)
        repeat = agent_text.message("solve.repeated-attempt", previous_error=stderr[:400])
        assert not redaction.holds(stderr, [PLAIN_SHORT])
        assert all(redaction.holds(cut, [PLAIN_SHORT]) for cut in (
            stderr[:2000], stderr[:400], repeat[:budgets.ATTEMPT_DETAIL_CHARS],
        ))
        failing = self.NAMES + "df = input_0[0]\nreturn df.bad_column"
        node = {"id": "n1", "type": CA, "goal": "stats", "content": failing}
        _events, outcome, inputs = _rounds(
            app, node, replies=["# once more\n" + failing, "df = input_0[0]\nreturn df"],
            exec_fn=_Exec(fail_markers=("bad_column",), stderr=stderr), start_from_current=True,
            secrets_fn=self._keys,
        )
        assert [a["kind"] for a in outcome["attempts"]][:2] == ["execution-error", "repeated-attempt"]
        self._holds_none(inputs[0]["validationError"], "the error the first correction is told")
        self._holds_none(outcome["attempts"][1]["detail"], "what the trail keeps of the repeat")
        self._holds_none(inputs[1]["validationError"], "the error the correction after the repeat is told")

    @staticmethod
    def _quoted_at_its_cuts():
        """A run's stderr that holds the key only within longer words, one of
        them ending where a repeat cuts what it quotes of it, and one where
        the attempt that keeps the repeat's start cuts it."""
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.tests._support.short_keys import cut_after_it

        said = agent_text.message("solve.repeated-attempt", previous_error="ERROR").index("ERROR")
        return cut_after_it(budgets.ATTEMPT_STDERR_CHARS, 400, budgets.ATTEMPT_DETAIL_CHARS - said)

    def _carried(self, app, node, failing, stderr, keys):
        """What a later pass starts from (``rounds._carry_forward_error``):
        the record of a pass whose first round ran *failing*, handed the key,
        and failed printing *stderr*."""
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        exec_fn = _Exec(fail_markers=("bad_column",), stderr=stderr)
        _events, first, _inputs = _rounds(
            app, node, replies=[failing, "df = input_0[0]\nreturn df"], exec_fn=exec_fn, secrets_fn=keys,
        )
        assert exec_fn.calls[0].get("secrets") == {"pin": PLAIN_SHORT}
        carry = rounds._carry_forward_error(first)
        assert carry and carry["kind"] == "execution-error" and carry["error"] == stderr
        return carry

    def test_what_a_repeat_of_a_carried_attempt_says_holds_no_key_the_whole_attempt_was_handed(self, app, tmp_curio):
        # The attempt names its key past the start of its code a later pass
        # carries, which the model gives back as it is.
        failing = "df = input_0[0]\nreturn df.bad_column\n# " + "x" * budgets.ATTEMPT_CODE_CHARS + "\n" + self.NAMES
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        carry = self._carried(app, node, failing, self._quoted_at_its_cuts(), self._keys)
        assert 'curio_secret("pin")' not in carry["code"]
        _events, outcome, inputs = _rounds(
            app, node, replies=[carry["code"], "df = input_0[0]\nreturn df"], exec_fn=_Exec(),
            carry_forward=carry, secrets_fn=self._keys,
        )
        assert inputs[0]["previousAttempt"] == carry["code"]
        assert outcome["attempts"][0]["kind"] == "repeated-attempt"
        self._holds_none(inputs[0]["validationError"], "the error the first correction is told")
        self._holds_none(outcome["attempts"][0]["detail"], "what the trail keeps of the repeat")
        self._holds_none(inputs[1]["validationError"], "the error the correction after the repeat is told")

    def test_what_a_repeat_of_a_carried_attempt_says_holds_no_key_its_run_was_handed_once_saved_anew(
        self, app, tmp_curio,
    ):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        # The account saves another value for the key between the two passes.
        looked_up = []

        def keys(codes):
            named = self._keys(codes)
            if named:
                looked_up.append(codes)
            return {name: PLAIN_SHORT if len(looked_up) == 1 else "n3w5" for name in named}

        failing = self.NAMES + "df = input_0[0]\nreturn df.bad_column"
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        carry = self._carried(app, node, failing, self._quoted_at_its_cuts(), keys)
        _events, outcome, inputs = _rounds(
            app, node, replies=["# once more\n" + carry["code"], "df = input_0[0]\nreturn df"], exec_fn=_Exec(),
            carry_forward=carry, secrets_fn=keys,
        )
        assert len(looked_up) == 2
        assert outcome["attempts"][0]["kind"] == "repeated-attempt"
        self._holds_none(outcome["attempts"][0]["detail"], "what the trail keeps of the repeat")
        self._holds_none(inputs[1]["validationError"], "the error the correction after the repeat is told")

    def test_what_a_correction_is_told_holds_none_of_the_values_the_run_that_failed_was_handed(
        self, app, tmp_curio,
    ):
        from utk_curio.backend.app.execution import runner
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT, cut_after_it

        # The account saves another value for the key once the run that
        # fails was handed it.
        looked_up = []

        def keys(codes):
            named = self._keys(codes)
            if named:
                looked_up.append(codes)
            return {name: PLAIN_SHORT if len(looked_up) == 1 else "n3w5" for name in named}

        failing = self.NAMES + "df = input_0[0]\nreturn df.bad_column"
        node = {"id": "n1", "type": CA, "goal": "stats", "content": failing}
        exec_fn = _Exec(fail_markers=("bad_column",), stderr=cut_after_it(runner._STDERR_TAIL_CHARS, 2000))
        _events, outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df"], exec_fn=exec_fn, start_from_current=True,
            secrets_fn=keys,
        )
        assert exec_fn.calls[0].get("secrets") == {"pin": PLAIN_SHORT}
        assert outcome["attempts"][0]["kind"] == "execution-error"
        self._holds_none(inputs[0]["validationError"], "the error the correction is told")

    @staticmethod
    def _first_null(looked):
        """A result's summary: the first run's result has a column it left
        null, named as the key is; each later run's fills it."""
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        def summary(artifact_id):
            looked.append(artifact_id)
            null = len(looked) == 1
            return {
                "kind": "table", "rowCount": 2,
                "columns": [{"name": "community", "dtype": "str"},
                            {"name": PLAIN_SHORT, "dtype": "unknown" if null else "int"}],
                "sampleRows": [{"community": "Loop", PLAIN_SHORT: None if null else 1},
                               {"community": "Hyde Park", PLAIN_SHORT: None if null else 2}],
            }

        return summary

    def _refused_holds_none(self, outcome):
        """What the trail keeps of the round whose result was refused."""
        assert outcome["attempts"][0]["kind"] == "empty-result"
        self._holds_none(outcome["attempts"][0]["detail"], "the refused round's attempt")
        trail = [line for line in outcome["roundsTrace"] if "produced 2 rows" in line]
        assert trail, outcome["roundsTrace"]
        for line in trail:
            self._holds_none(line, "the refused round's line in the trail")

    def test_what_a_correction_is_told_of_its_runs_result_holds_no_key_the_run_was_handed(self, app, tmp_curio):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        keyed = self.NAMES + "df = input_0[0]\nreturn df"
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec()
        _events, outcome, inputs = _rounds(
            app, node, replies=[keyed, "# once more\n" + keyed, "df = input_0[0]\nreturn df"], exec_fn=exec_fn,
            secrets_fn=self._keys, result_summary_fn=self._first_null([]),
        )
        assert exec_fn.calls[0].get("secrets") == {"pin": PLAIN_SHORT}
        assert [a["kind"] for a in outcome["attempts"]][:2] == ["empty-result", "repeated-attempt"]
        self._holds_none(inputs[1]["validationError"], "the error the correction is told")
        self._holds_none(outcome["attempts"][1]["detail"], "what the trail keeps of the repeat")
        self._holds_none(inputs[2]["validationError"], "the error the correction after the repeat is told")
        self._refused_holds_none(outcome)

    def test_what_a_later_pass_is_told_of_a_refused_result_holds_no_key_its_run_was_handed(self, app, tmp_curio):
        # The candidate names its key past the start of it an attempt keeps,
        # which is the code a later pass carries.
        long_keyed = "df = input_0[0]\n# " + "x" * budgets.ATTEMPT_CODE_CHARS + "\n" + self.NAMES + "return df"
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        looked = []
        _events, first, _inputs = _rounds(
            app, node, replies=[long_keyed, "df = input_0[0]\nreturn df"], exec_fn=_Exec(),
            secrets_fn=self._keys, result_summary_fn=self._first_null(looked),
        )
        self._refused_holds_none(first)
        carry = rounds._carry_forward_error(first)
        assert carry and carry["kind"] == "empty-result" and 'curio_secret("pin")' not in carry["code"]
        _events, _outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df"], exec_fn=_Exec(), carry_forward=carry,
            secrets_fn=self._keys, result_summary_fn=self._first_null(looked),
        )
        self._holds_none(inputs[0]["validationError"], "the error the later pass's correction is told")

    def test_keeping_a_failure_marks_no_key_used(self, app, tmp_curio):
        from utk_curio.backend.app.users.connection_keys import default_store
        from utk_curio.backend.tests._support.short_keys import cut_on_it

        node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": ""}
        carry = {
            "code": self.NAMES + "df = input_0.head()\nreturn df", "error": cut_on_it(3000, 2000),
            "kind": "execution-error",
        }
        _events, _outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"], exec_fn=_Exec(),
            carry_forward=carry, secrets_fn=packages_grounding._exec_secrets_resolver(KEY),
        )
        self._holds_none(inputs[0]["validationError"], "the error the correction is told")
        assert default_store().get(KEY, "pin").last_used_at is None

    def test_what_a_loader_waiting_after_its_rounds_says_of_them_holds_no_key(self, app, tmp_curio):
        from utk_curio.backend.app.agents.application.solve import verified_loop
        from utk_curio.backend.tests._support.short_keys import cut_after_it

        # Its last round's refusal, as the round kept it, holding no key: a
        # cut of its start would end right after one.
        detail = cut_after_it(2000, 600)
        node = {"id": "n1", "type": DL, "goal": "load the community area boundaries", "content": ""}

        def resolve(node, ctx, *, stage=None, ask=True, rounds_failed=None):
            return {"state": "awaiting", "detail": "found nothing usable", "wait": "search"} if rounds_failed else {}

        projects_storage.write_spec(KEY, PID, _spec(node))
        with app.test_request_context():
            loop = verified_loop.VerifiedRounds(
                KEY, PID, spec=_spec(node), node=node, resolution=_Resolution(), config=None,
                parent_execution_id="exec-1", parent_coord="agent.curio.dataflow-builder@1", attachment_id="att-1",
                exec_fn=_Exec(), grounding_loop_ctx={"granted": [], "manifest": None}, resolve_source=resolve,
            )
            loop.rounds_at_most = loop.rounds_used = 3
            waiting = loop._search_after_its_rounds("fail", {"kind": "empty-result", "detail": detail})
        assert waiting and waiting["verdict"] == "awaiting-source", waiting
        self._holds_none(waiting["evidence"]["after"], "what the wait says of its rounds")

    # -- each text a Solve keeps of a longer one -------------------------------

    #: An input with one column, as an upstream's summary gives it.
    COMMUNITY = [{
        "goal": "Chicago Data Pool", "circle": 0, "outputDataType": "dataframe",
        "schema": {"kind": "table", "rowCount": 12, "columns": [{"name": "community", "dtype": "str"}],
                   "sampleRows": [{"community": "Loop"}]},
    }]

    @staticmethod
    def _both(codes, **_quiet):
        """The keys of code that names the key: the short one and a long one."""
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT

        named = any('curio_secret("pin")' in str(code or "") for code in codes or ())
        return {"pin": PLAIN_SHORT, "v": LONG} if named else {}

    @staticmethod
    def _always(codes, **_quiet):
        """:meth:`_both`'s keys, whatever the code names."""
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT

        return {"pin": PLAIN_SHORT, "v": LONG}

    @staticmethod
    def _holds_no_key(text, name):
        """*text* holds neither of :meth:`_both`'s keys in a form the
        redactor reads, nor a part of the long one."""
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, holds_a_part
        from utk_curio.common import redaction

        assert text, name
        shown = f"{name}: {text[:80]!r} ... {text[-80:]!r}"
        assert not redaction.holds(text, [PLAIN_SHORT, LONG]), shown
        assert not holds_a_part(text, LONG), shown

    def _kept_hold_no_key(self, outcome, *told):
        """The refused round's attempt, each line of the trail and each of
        *told* hold no key of :meth:`_both`'s."""
        self._holds_no_key(outcome["attempts"][0].get("detail"), "the refused round's attempt")
        for line in outcome["roundsTrace"]:
            self._holds_no_key(line, "a line of the trail")
        for text in told:
            self._holds_no_key(text, "the error the correction is told")

    @staticmethod
    def _loop(node, **extra):
        """A loop on *node* alone, saved as its dataflow."""
        from utk_curio.backend.app.agents.application.solve import verified_loop

        projects_storage.write_spec(KEY, PID, _spec(node))
        return verified_loop.VerifiedRounds(
            KEY, PID, spec=_spec(node), node=node, resolution=_Resolution(), config=None,
            parent_execution_id="exec-1", parent_coord="agent.curio.dataflow-builder@1", attachment_id="att-1",
            exec_fn=_Exec(), grounding_loop_ctx={"granted": [], "manifest": None}, **extra,
        )

    @pytest.mark.parametrize("seed", ["recorded", "carried"])
    @pytest.mark.parametrize("held", ["whole", "long"])
    def test_the_trail_line_of_the_failure_a_pass_starts_from_holds_no_key(self, app, tmp_curio, seed, held):
        from utk_curio.backend.app.execution import runtime_journal
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT, error_line_across

        content = self.NAMES + "df = input_0.head()\nreturn df"
        said = f"ValueError: the request with {PLAIN_SHORT} was refused" if held == "whole" else error_line_across(200)
        stderr = 'Traceback (most recent call last):\n  File "<node>", line 2, in run\n' + said
        if seed == "recorded":
            node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": content}
            starts = {"recorded_failure": {
                "codeSha256": runtime_journal.normalized_code_sha256(content), "stderr": stderr,
                "ranAt": "2026-12-01T00:00:00Z", "origin": "play",
            }}
        else:
            node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": ""}
            starts = {"carry_forward": {"code": content, "error": stderr, "kind": "execution-error"}}
        _events, outcome, _inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"], exec_fn=_Exec(), secrets_fn=self._both,
            **starts,
        )
        [first] = [
            line for line in outcome["roundsTrace"]
            if line.startswith(("starting from the code on the node", "carrying forward"))
        ]
        self._holds_no_key(first, "the trail's line of the failure the pass starts from")

    def test_a_recorded_failure_reaches_the_correction_holding_no_key(self, app, tmp_curio):
        from utk_curio.backend.app.execution import runtime_journal
        from utk_curio.backend.app.users.connection_keys import default_store
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT
        from utk_curio.common import redaction

        later = "/".join(("zz", "fake-long-new"))
        content = self.NAMES + 'tok = curio_secret("tok")\ndf = input_0.head()\nreturn df'
        node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": content}
        runtime_journal.record_execution(
            KEY, PID, "n1", code=content, stdout=[],
            stderr=f"see //a{later}@{PLAIN_SHORT}/ end\n" + "filler " * 100 + "end",
            output={"path": "", "dataType": "dataframe"}, started_at="2026-12-01T00:00:00Z", duration_ms=5,
            secrets={"pin": PLAIN_SHORT},
        )
        default_store().put(KEY, "pin", "api.example.org", "n3w5")
        default_store().put(KEY, "tok", "api.example.org", later)
        failure = runtime_journal.last_failure(KEY, PID, "n1")
        assert runtime_journal.failure_matches(failure, content)
        _events, outcome, inputs = _rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"], exec_fn=_Exec(),
            recorded_failure=failure, secrets_fn=packages_grounding._exec_secrets_resolver(KEY),
        )
        [first] = [line for line in outcome["roundsTrace"] if line.startswith("starting from the code on the node")]
        for name, text in (
            ("the error the correction is told", inputs[0]["validationError"]),
            ("the trail's line of the failure the pass starts from", first),
        ):
            assert text, name
            for key in (PLAIN_SHORT, later, "n3w5"):
                assert not redaction.holds(text, [key]), f"{name}: {text[:80]!r}"

    def test_a_repeat_of_an_error_with_no_white_space_says_how_long_the_error_was(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "head of the frame", "content": ""}
        carry = {
            "code": self.NAMES + "df = input_0.head()\nreturn df", "error": "y" * 1000 + " end",
            "kind": "execution-error",
        }
        _events, outcome, inputs = _rounds(
            app, node, replies=[carry["code"], "df = input_0[0]\nreturn df"], exec_fn=_Exec(),
            carry_forward=carry, secrets_fn=self._keys,
        )
        assert outcome["attempts"][0]["kind"] == "repeated-attempt", outcome["attempts"]
        for name, text in (
            ("what the trail keeps of the repeat", outcome["attempts"][0]["detail"]),
            ("the error the correction after the repeat is told", inputs[1]["validationError"]),
        ):
            assert "1004" in text, f"{name}: {text!r}"

    def _waiting_after(self, app, detail):
        """The evidence of a loader that waits for another search once its
        last round failed with *detail*."""

        def resolve(node, ctx, *, stage=None, ask=True, rounds_failed=None):
            return {"state": "awaiting", "detail": "found nothing usable", "wait": "search"} if rounds_failed else {}

        node = {"id": "n1", "type": DL, "goal": "load the community area boundaries", "content": ""}
        with app.test_request_context():
            loop = self._loop(node, resolve_source=resolve)
            loop.rounds_at_most = loop.rounds_used = 3
            waiting = loop._search_after_its_rounds("fail", {"kind": "empty-result", "detail": detail})
        assert waiting and waiting["verdict"] == "awaiting-source", waiting
        return waiting["evidence"]

    def test_a_loader_waiting_after_rounds_whose_failure_has_no_white_space_says_how_long_it_was(
        self, app, tmp_curio,
    ):
        after = self._waiting_after(app, "y" * 3000).get("after")
        assert after and "3000" in after, after

    def test_a_loader_waiting_after_rounds_whose_failure_said_nothing_keeps_no_line_of_it(self, app, tmp_curio):
        evidence = self._waiting_after(app, "")
        assert "after" not in evidence, evidence

    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_what_a_loader_waiting_for_its_source_keeps_of_its_last_round_holds_no_key(self, app, tmp_curio, form):
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        def resolve(node, ctx, *, stage=None, ask=True, rounds_failed=None):
            return {"state": "awaiting", "detail": "pick a source", "wait": "pick"} if stage == "post" else {}

        node = {"id": "n1", "type": DL, "goal": "load the community area boundaries", "content": ""}
        with app.test_request_context():
            loop = self._loop(node, resolve_source=resolve)
            loop.verdict_result = {
                "verdict": "fail", "evidence": {"kind": "source-missing", "detail": at_the_cut(form, 1500, 600)},
            }
            outcome = loop._finish()
        assert outcome["verdict"] == "awaiting-source", outcome
        self._holds_no_key(outcome["evidence"].get("after"), "what the wait keeps of the last round")

    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_an_attempts_detail_holds_no_key_its_round_was_handed(self, app, tmp_curio, form):
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        evidence = {"kind": "execution-error", "detail": at_the_cut(form, 1000, budgets.ATTEMPT_DETAIL_CHARS)}
        with app.test_request_context():
            loop = self._loop(node)
            loop.secrets = self._always([])
            loop.candidate = self.NAMES + "return 1"
            loop.rounds_used = 1
            loop.verdict_result = {"verdict": "fail", "evidence": evidence}
            attempt = loop._round_attempt(evidence)
        self._holds_no_key(attempt.get("detail"), "the attempt's detail")

    def test_what_the_transcript_says_of_an_attempt_keeps_only_whole_words(self):
        from utk_curio.backend.app.agents.domain import content
        from utk_curio.backend.tests._support.short_keys import LONG, error_line_across, holds_a_part

        limit = content.SOLVE_ATTEMPT_ERROR_MAX_CHARS
        line = error_line_across(limit)
        why = rounds._attempt_why({"kind": "execution-error", "stderrTail": line}, limit=limit)
        assert why and len(why) <= limit
        assert not holds_a_part(why, LONG), why[-80:]
        assert set(why.removesuffix("…").split()) <= set(line.split()), why[-80:]

    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_what_a_session_says_a_node_waits_on_holds_no_key(self, form):
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        [waiting] = packages_session._session_waiting_summary({"n1": {"error": at_the_cut(form, 600, 200)}}, ["n1"])
        self._holds_no_key(waiting["reason"], "what the session says the node waits on")

    @pytest.mark.parametrize("form", ["whole", "long"])
    def test_what_a_correction_is_told_of_an_absent_output_holds_no_key_its_run_was_handed(
        self, app, tmp_curio, form,
    ):
        from utk_curio.backend.app.agents.domain import result_shape
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        said = at_the_cut(form, 400, result_shape._QUOTED_COMMENT_CHARS)
        returns_nothing = self.NAMES + "df = input_0[0]\n# " + said + "\nreturn None"
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        _events, outcome, inputs = _rounds(
            app, node, replies=[returns_nothing, "df = input_0[0]\nreturn df"], exec_fn=_ReturnsNothing(),
            secrets_fn=self._both,
        )
        assert outcome["attempts"][0]["kind"] == "empty-result", outcome["attempts"]
        told = inputs[1]["validationError"]
        assert "the code ran and returned NO output" in told, told
        self._kept_hold_no_key(outcome, told)

    @pytest.mark.parametrize("form", ["whole", "long"])
    def test_what_a_correction_is_told_of_an_empty_result_holds_no_key_its_run_was_handed(self, app, tmp_curio, form):
        from utk_curio.backend.app.agents.domain import result_shape
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        empty = {"kind": "table", "rowCount": 0, "columns": [{"name": "community", "dtype": "str"}], "sampleRows": []}

        def upstream(value):
            [row] = self.COMMUNITY
            return [{**row, "schema": {**row["schema"], "sampleRows": [{"community": value}]}}]

        at = result_shape.refusal_text(
            summary=empty, upstream_outputs=upstream("MARK"), output_data_type="dataframe",
        ).index("MARK")
        looked = []

        def summary(artifact_id):
            looked.append(artifact_id)
            return empty if len(looked) == 1 else {**empty, "rowCount": 2, "sampleRows": [{"community": "Loop"}]}

        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        _events, outcome, inputs = _rounds(
            app, node, replies=[self.NAMES + "df = input_0[0]\nreturn df", "df = input_0[0]\nreturn df.head()"],
            exec_fn=_Exec(), secrets_fn=self._both, result_summary_fn=summary,
            extra_inputs={"upstreamOutputs": upstream(at_the_cut(form, 1200, result_shape._DETAIL_CHARS - at))},
        )
        assert outcome["attempts"][0]["kind"] == "empty-result", outcome["attempts"]
        told = inputs[1]["validationError"]
        assert "Chicago Data Pool" in told, told
        self._kept_hold_no_key(outcome, told)

    @staticmethod
    def _chart(field, **more):
        return json.dumps({
            "$schema": "https://vega.github.io/schema/vega-lite/v6.json", "mark": "bar",
            "encoding": {"x": {"field": field, "type": "nominal"}}, **more,
        })

    @pytest.mark.parametrize("form", ["whole", "long"])
    def test_what_a_correction_is_told_of_a_document_that_does_not_validate_holds_no_key(self, app, tmp_curio, form):
        from utk_curio.backend.app.agents.domain import document_validation
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        probe = document_validation.validate(VEGA, self._chart("MARK"), columns=["community"])
        at = probe["detail"].index("MARK")
        node = {"id": "n1", "type": VEGA, "goal": "Community chart", "content": ""}
        _events, outcome, inputs = _rounds(
            app, node,
            replies=[self._chart(at_the_cut(form, 1000, document_validation._DETAIL_CHARS - at)), self._chart("community")],
            exec_fn=_Exec(), secrets_fn=self._always, extra_inputs={"upstreamOutputs": self.COMMUNITY},
        )
        assert outcome["attempts"][0]["kind"] == "document-invalid", outcome["attempts"]
        self._kept_hold_no_key(outcome, inputs[1]["validationError"])

    def test_what_a_correction_is_told_of_references_that_cannot_be_resolved_holds_no_key(self, app, tmp_curio):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        node = {"id": "n1", "type": VEGA, "goal": "Community chart", "content": ""}
        _events, outcome, inputs = _rounds(
            app, node, replies=[self._chart("community", title=f"[!! {PLAIN_SHORT} !!]"), self._chart("community")],
            exec_fn=_Exec(), secrets_fn=self._always, extra_inputs={"upstreamOutputs": self.COMMUNITY},
        )
        assert outcome["attempts"][0]["kind"] == "document-invalid", outcome["attempts"]
        self._kept_hold_no_key(outcome, inputs[1]["validationError"])

    @pytest.mark.parametrize("end", [False, True])
    @pytest.mark.parametrize("anew", [False, True])
    def test_what_is_kept_of_a_text_no_white_space_cuts_holds_no_key(self, end, anew):
        from utk_curio.backend.app.agents.domain import kept_text
        from utk_curio.common import redaction

        text = "y" * 3000
        key = str(len(text))
        kept = kept_text.kept(text, {"pin": key}, budgets.AFTER_CHARS, end=end, anew=anew)
        assert kept and len(kept) <= budgets.AFTER_CHARS, kept
        assert not redaction.holds(kept, [key]), kept

    @pytest.mark.parametrize("written", ["a value", "a column"])
    @pytest.mark.parametrize("kind", ["empty", "absent", "document"])
    def test_a_refusal_quoting_its_inputs_reaches_the_correction_holding_no_key(self, app, tmp_curio, kind, written):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT
        from utk_curio.common import redaction

        [row] = self.COMMUNITY
        if written == "a column":
            later = "/".join(("zz", "fake'long-new"))
            quoted = f'"x" //a{later}@{PLAIN_SHORT}/'
        else:
            later = "/".join(("zz", "fake-long-new"))
            quoted = f"see //a{later}@{PLAIN_SHORT}/ end"
        if kind == "document" or written == "a column":
            schema = {**row["schema"], "columns": [*row["schema"]["columns"], {"name": quoted, "dtype": "str"}]}
        else:
            schema = {**row["schema"], "sampleRows": [{"community": quoted}]}
        empty = {"kind": "table", "rowCount": 0, "columns": [{"name": "community", "dtype": "str"}], "sampleRows": []}
        looked = []

        def summary(artifact_id):
            looked.append(artifact_id)
            return empty if len(looked) == 1 else {**empty, "rowCount": 2, "sampleRows": [{"community": "Loop"}]}

        node = {"id": "n1", "type": VEGA if kind == "document" else CA, "goal": "stats", "content": ""}
        replies, more = {
            "empty": (["df = input_0[0]\nreturn df", "df = input_0[0]\nreturn df.head()"],
                      {"exec_fn": _Exec(), "result_summary_fn": summary}),
            "absent": (["df = input_0[0]\nreturn None", "df = input_0[0]\nreturn df"], {"exec_fn": _ReturnsNothing()}),
            "document": ([self._chart("MARK"), self._chart("community")], {"exec_fn": _Exec()}),
        }[kind]
        _events, outcome, inputs = _rounds(
            app, node, replies=replies, secrets_fn=lambda codes, **_quiet: {"pin": "n3w5", "tok": later},
            extra_inputs={"upstreamOutputs": [{**row, "schema": schema}]}, **more,
        )
        assert outcome["attempts"][0]["kind"] == ("document-invalid" if kind == "document" else "empty-result")
        for name, text in (
            ("the refused round's attempt", outcome["attempts"][0].get("detail")),
            ("the error the correction is told", inputs[1]["validationError"]),
            *(("a line of the trail", line) for line in outcome["roundsTrace"]),
        ):
            assert text, name
            for key in (PLAIN_SHORT, later, "n3w5"):
                assert not redaction.holds(text, [key]), f"{name}: {text[:80]!r}"

    @staticmethod
    def _named_then(form, size, limit):
        """A text that holds both of :meth:`_always`'s keys whole near its
        start, then a key in *form* where a cut to its first *limit*
        characters falls."""
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, at_the_cut

        named = f"refused for {PLAIN_SHORT} and {LONG} "
        return named + at_the_cut(form, size, limit - len(named))

    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_what_a_failed_generation_keeps_holds_no_key(self, app, tmp_curio, form):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        with app.test_request_context():
            loop = self._loop(node)
            loop.previous_keys = self._always([])
            loop.rounds_used = 2
            loop._generation_failed(self._named_then(form, 900, 300))
        self._holds_no_key(loop.verdict_result["evidence"]["detail"], "what the failure keeps")
        self._holds_no_key(loop.attempts[-1]["detail"], "the attempt's detail")

    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_what_a_validation_that_raised_keeps_holds_no_key(self, app, tmp_curio, monkeypatch, form):
        from utk_curio.backend.app.agents.application.solve import verified_loop

        said = self._named_then(form, 900, 300)

        def raises(*args, **kwargs):
            raise RuntimeError(said)

        monkeypatch.setattr(verified_loop.agents_validation, "validate_candidate", raises)
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        with app.test_request_context():
            loop = self._loop(node)
            _events, result = _drive(loop._validate_with(None, "x = 1", self._always([]), None, None))
        assert result["verdict"] == "infrastructure", result
        self._holds_no_key(result["evidence"]["detail"], "what the validation's failure keeps")

    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_why_a_document_was_not_checked_holds_no_key(self, app, tmp_curio, monkeypatch, form):
        from utk_curio.backend.app.agents.application.solve import verified_loop

        why = self._named_then(form, 900, 300)
        monkeypatch.setattr(verified_loop.document_validation, "validate",
                            lambda *args, **kwargs: {"status": "unchecked", "why": why})
        node = {"id": "n1", "type": VEGA, "goal": "Community chart", "content": ""}
        with app.test_request_context():
            loop = self._loop(node)
            loop._resolved_document = lambda grammar: ("{}", None)
            loop.secrets = self._always([])
            loop.candidate = "{}"
            loop.verdict_result = {"verdict": "not-executable", "evidence": {}}
            _drive(loop._document_check())
        self._holds_no_key(loop.verdict_result["evidence"]["documentUnchecked"], "why it was not checked")

    @pytest.mark.parametrize("form", CUT_FORMS)
    @pytest.mark.parametrize("wait, limit", [
        ("download", 160), ("install", 160), ("search", 160), ("pick", 160), ("pick", 2000),
    ])
    def test_what_a_wait_for_a_source_keeps_holds_no_key(self, app, tmp_curio, wait, limit, form):
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        node = {"id": "n1", "type": DL, "goal": "load the community area boundaries", "content": ""}
        with app.test_request_context():
            loop = self._loop(node)
            waiting = loop._awaiting_source(
                {"detail": at_the_cut(form, 3000, limit), "wait": wait}, rounds=0, after=None, stopped_by=None,
            )
        kept = waiting["roundsTrace"] if limit == 160 else [waiting["evidence"]["detail"]]
        for text in kept:
            self._holds_no_key(text, "what the wait keeps")

    @pytest.mark.parametrize("waits, traced", [
        ({"wait": "download"}, "awaiting its download: City photo 2025"),
        ({"wait": "download", "endpoint": True}, "awaiting its add: City photo 2025"),
    ])
    def test_a_wait_for_an_endpoint_is_traced_as_one_for_its_add(self, app, tmp_curio, waits, traced):
        node = {"id": "n1", "type": DL, "goal": "load the city's photo", "content": ""}
        with app.test_request_context():
            waiting = self._loop(node)._awaiting_source(
                {"detail": "City photo 2025", **waits}, rounds=0, after=None, stopped_by=None,
            )
        assert waiting["roundsTrace"] == [traced]

    @pytest.mark.parametrize("form", CUT_FORMS)
    @pytest.mark.parametrize("place", [
        "said first", "found nothing first", "said after", "said in the trail after", "awaits a pick after",
        "awaits another search",
    ])
    def test_what_a_loader_keeps_of_its_source_holds_no_key(self, app, tmp_curio, place, form):
        from utk_curio.backend.tests._support.short_keys import at_the_cut

        long_cut = place in ("found nothing first", "said after")
        said = at_the_cut(form, 1500, 600) if long_cut else at_the_cut(form, 600, 160)
        state = {
            "said first": {"state": "unresolved", "discovery": "unavailable", "detail": said},
            "said after": {"state": "unresolved", "detail": said},
            "said in the trail after": {"state": "unresolved", "detail": said},
            "awaits a pick after": {"state": "awaiting", "detail": said, "wait": "pick"},
            "awaits another search": {"state": "awaiting", "detail": said, "wait": "search"},
        }.get(place, {})

        def resolve(node, ctx, *, stage=None, ask=True, rounds_failed=None):
            if place == "said first":
                return state if stage is None else {}
            if place == "awaits another search":
                return state if rounds_failed else {}
            return state if stage == "post" and ask else {}

        node = {"id": "n1", "type": DL, "goal": "load the community area boundaries", "content": ""}
        with app.test_request_context():
            loop = self._loop(node, resolve_source=resolve)
            if place == "said first":
                assert loop._resolve_source_first() is None
                kept = loop.rounds_trace
            elif place == "awaits another search":
                loop.rounds_at_most = loop.rounds_used = 3
                kept = loop._search_after_its_rounds("fail", {"kind": "empty-result", "detail": "nothing"})["roundsTrace"]
            else:
                loop.rounds_used = 1
                loop.verdict_result = {"verdict": "fail", "evidence": {"kind": "source-missing", "detail": "nothing"}}
                if place == "found nothing first":
                    loop.found_no_source = said
                outcome = loop._finish()
                kept = [outcome["evidence"].get("discovery")] if long_cut else outcome["roundsTrace"]
        assert kept, place
        for text in kept:
            self._holds_no_key(text, "what the loader keeps of its source")


class TestNotExecutableKinds:
    """dev/118 (DEC-075): the loop returns the runner's honest outcome for a
    browser-rendered kind after one round — no correction, no sandbox."""

    def test_the_loop_returns_not_executable_after_one_round(self, app, tmp_curio):
        node = {"id": "n1", "type": VEGA, "goal": "plot it", "content": ""}
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(app, node, replies=['{"mark": "bar"}'], exec_fn=exec_fn)
        assert outcome["verdict"] == "not-executable" and outcome["rounds"] == 1
        assert outcome["evidence"]["kind"] == "not-executable"
        assert exec_fn.calls == [] and len(inputs) == 1  # generated once, never run, never corrected
        attempt = outcome["attempts"][0]
        assert attempt["verdict"] == "not-executable" and attempt["kind"] == "not-executable"
        # The runner's honest outcome is the evidence's. The round, whose
        # document its grammar validated, says that instead of why the sandbox
        # ran nothing (test_document_validation.py, "a corrected chart's
        # attempts").
        assert "no code the sandbox could run" in outcome["evidence"]["detail"]
        assert attempt["documentValidated"] == "vis-vega" and "detail" not in attempt, attempt
        assert [k for k, _ in events if k == "round_verdict"] == ["round_verdict"]

    def test_a_charts_reply_that_declares_a_widget_is_refused_alone_and_its_spec_then_validates(self, app, tmp_curio):
        """A chart's spec declares no widgets: its check reads only those its
        node holds. On Curio's own templates, the round whose reply declares
        one beside the spec is refused in words of its own, never told to
        declare it, and the next, the spec alone, validates."""
        from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _seed_builtin

        _seed_builtin(KEY)
        node = {"id": "n1", "type": VEGA, "goal": "plot it", "content": ""}
        height = {"name": "height", "type": "number", "label": "Height", "default": 30}
        exec_fn = _Exec()
        _events, outcome, inputs = _rounds(app, node, replies=[
            json.dumps({"content": {"mark": "bar"}, "widgets": [height]}), '{"mark": "bar"}',
        ], exec_fn=exec_fn)
        assert outcome["attempts"][0]["kind"] == "widgets", outcome["attempts"]
        assert "spec declares no widgets" in outcome["attempts"][0]["detail"], outcome["attempts"][0]
        told = inputs[1]["validationError"]
        assert "spec declares no widgets" in told and "Declare each widget" not in told, told
        assert outcome["verdict"] == "not-executable" and outcome["rounds"] == 2, outcome
        assert exec_fn.calls == []


class TestScenarioChipsInTheCheck:
    """#662: the loop checks a chart with its scenario chips resolved over the
    saved dataflow, as the canvas resolves them before it draws: an untitled
    input from no box is named by its template's label, as the node's header
    names it, not by its type in words."""

    def test_an_untitled_input_from_no_box_is_named_as_its_header_names_it(self, app, tmp_curio, monkeypatch):
        import shutil

        from utk_curio import shipped
        from utk_curio.backend.app.agents.domain import document_validation
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.app.packages.repositories.store import user_packages_dir

        # The account's store holds the built-in package, as every account's
        # does: its templates' labels are what an untitled node's header shows.
        builtin = shipped.path("packages/curio.builtin@1")
        shutil.copytree(builtin, user_packages_dir(KEY) / builtin.name, dirs_exist_ok=True)
        with app.test_request_context():
            roster = {row["id"]: row.get("label") for row in packages_service.available_templates(KEY, PID)}
        assert roster.get(JS) == "JS Computation", roster

        checked: list = []
        real = document_validation.validate

        def spy(node_type, content, **kwargs):
            checked.append(content)
            return real(node_type, content, **kwargs)

        monkeypatch.setattr(document_validation, "validate", spy)
        chart = {"id": "chart", "type": VEGA, "goal": "compare the sources", "content": ""}
        spec = {"dataflow": {
            "nodes": [{"id": "js", "type": f"{JS}@1", "content": "return input_0"}, chart],
            "edges": [{"id": "e-js", "source": "js", "target": "chart", "sourceHandle": "out", "targetHandle": "in"}],
            "name": "wf", "task": "compare",
        }}
        # As the Vega-Lite package's charts write it: the dataset its inputs are stacked in, by its chip.
        reply = (
            '{"data": {"name": "[!! inputs !!]"}, "mark": "bar", "encoding": '
            '{"x": {"field": "scenario_name", "type": "nominal", "sort": [!! scenario order !!]}}}'
        )
        _rounds(app, chart, replies=[reply], exec_fn=_Exec(), spec=spec)
        assert checked, "the loop checked no document"
        # The built-in JS node's label (packages/curio.builtin@1), not its type in words, "Js Computation".
        assert json.loads(checked[0])["encoding"]["x"]["sort"] == ["JS Computation"]
        assert json.loads(checked[0])["data"] == {"name": "inputs"}


class TestTheStackedDatasetChipInCode:
    """``[!! inputs !!]`` names the dataset a Vega-Lite spec reads its inputs
    stacked in: a Python node that reads it is refused in the chip's own words,
    as a field of ``inputs`` is, without the chip reaching the sandbox, and the
    next round is told why."""

    def test_python_reading_the_dataset_chip_is_a_round_naming_it(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stack the scenarios", "content": ""}
        spec = {"dataflow": {
            "nodes": [{"id": "py", "type": f"{CA}@1", "content": "return input_0"}, node],
            "edges": [{"id": "e-py", "source": "py", "target": "n1", "sourceHandle": "out", "targetHandle": "in"}],
            "name": "wf", "task": "stack",
        }}
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(
            app, node, replies=["rows = [!! inputs !!]\nreturn rows", "df = input_0\nreturn df"],
            exec_fn=exec_fn, spec=spec,
        )
        refusal = "[!! inputs !!] is for a Vega-Lite spec, not for code."
        first = outcome["attempts"][0]
        assert first["verdict"] == "fail"
        assert refusal in str(first.get("stderrTail") or first.get("detail") or ""), first
        assert refusal in inputs[1]["validationError"]
        assert all("[!! inputs !!]" not in call["code"] for call in exec_fn.calls), "the chip reached the sandbox"
        assert outcome["verdict"] == "pass" and outcome["candidate"] == "df = input_0\nreturn df"


class TestSameBatchReuse:
    """dev/118 (DEC-075) commit 4: the loop hands the runner the outputs of
    ancestors that passed earlier in the batch; a vanished artifact costs one
    silent retry without reuse, never a round."""

    def _chain(self):
        node_a = {"id": "a", "type": CA, "goal": "prep", "content": "df = input_0\nreturn df"}
        node_t = {"id": "t", "type": CA, "goal": "stats", "content": ""}
        spec = {"dataflow": {"nodes": [node_a, node_t], "edges": [{"id": "e1", "source": "a", "target": "t"}],
                             "name": "wf", "task": "stats"}}
        return node_t, spec

    def test_prior_outputs_feed_the_target_and_are_recorded_on_the_attempt(self, app, tmp_curio):
        node_t, spec = self._chain()
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(
            app, node_t, replies=["df = input_0[0]\nreturn df.describe()"], exec_fn=exec_fn, spec=spec,
            prior_outputs_fn=lambda: {"a": {"path": "art-a", "dataType": "dataframe"}},
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 1
        assert len(exec_fn.calls) == 1  # the ancestor was not re-run
        assert exec_fn.calls[0]["file_path"] == "art-a"
        assert outcome["attempts"][0]["reusedNodes"] == ["a"]
        assert "reuseRetried" not in outcome["attempts"][0]

    def test_a_vanished_reused_artifact_is_retried_once_without_reuse(self, app, tmp_curio):
        node_t, spec = self._chain()
        calls: list[dict] = []

        def _exec(endpoint, payload):
            calls.append(payload)
            if payload["file_path"] == "art-gone":
                return {"stdout": [], "stderr": "KeyError: artifact 'art-gone' could not be loaded",
                        "output": {"path": "", "dataType": "str"}}
            return {"stdout": [], "stderr": "", "output": {"path": "art-x", "dataType": "dataframe"}}

        events, outcome, inputs = _rounds(
            app, node_t, replies=["df = input_0[0]\nreturn df.describe()"], exec_fn=_exec, spec=spec,
            prior_outputs_fn=lambda: {"a": {"path": "art-gone", "dataType": "dataframe"}},
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 1  # not a round
        assert len(inputs) == 1  # no correction was asked for
        # First attempt: the target alone, against the vanished artifact; the
        # retry ran the whole slice (ancestor, then target).
        assert [c["file_path"] for c in calls] == ["art-gone", "", "art-x"]
        assert outcome["attempts"][0]["reuseRetried"] is True
        assert "reusedNodes" not in outcome["attempts"][0]  # the counted result ran whole

    def test_a_retried_slice_carries_the_askers_session(self, app, tmp_curio):
        """When a reused output is gone, the round runs its whole slice again:
        the first attempt's run and both runs of the retry carry the asker's
        session, as Run node's do."""
        node_t, spec = self._chain()
        calls: list[dict] = []

        def _exec(endpoint, payload):
            calls.append(payload)
            if payload["file_path"] == "art-gone":
                return {"stdout": [], "stderr": "KeyError: artifact 'art-gone' could not be loaded",
                        "output": {"path": "", "dataType": "str"}}
            return {"stdout": [], "stderr": "", "output": {"path": "art-x", "dataType": "dataframe"}}

        _, outcome, _ = _rounds(
            app, node_t, replies=["df = input_0[0]\nreturn df.describe()"], exec_fn=_exec, spec=spec,
            prior_outputs_fn=lambda: {"a": {"path": "art-gone", "dataType": "dataframe"}},
            artifact_session="tok",
        )
        assert outcome["verdict"] == "pass" and outcome["attempts"][0]["reuseRetried"] is True
        # The target alone against the vanished output, then the whole slice.
        assert [c["file_path"] for c in calls] == ["art-gone", "", "art-x"]
        assert [c.get("session_id") for c in calls] == ["tok", "tok", "tok"]

    def test_a_real_failure_with_reuse_is_the_candidates_own(self, app, tmp_curio):
        node_t, spec = self._chain()
        exec_fn = _Exec(fail_markers=("bad_stats",), stderr="NameError: bad_stats")
        events, outcome, inputs = _rounds(
            app, node_t, replies=["bad_stats()", "df = input_0[0]\nreturn df.describe()"], exec_fn=exec_fn, spec=spec,
            prior_outputs_fn=lambda: {"a": {"path": "art-a", "dataType": "dataframe"}},
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 2
        assert len(exec_fn.calls) == 2  # each round ran the target only
        assert "reuseRetried" not in outcome["attempts"][0]
        assert outcome["attempts"][0]["kind"] == "execution-error"


class TestEmptyUpstreamWaits:
    """dev/118 live fix (2026-09-09, gemma4 Task 2): a dependent whose upstream
    ended empty (a declined loader) used to run against None and "pass" by
    coding around it. Now it waits — one round, no correction, pending."""

    def test_the_loop_stops_after_one_round_and_names_the_upstream(self, app, tmp_curio):
        node_t = {"id": "t", "type": CA, "goal": "stats", "content": ""}
        spec = {"dataflow": {"nodes": [{"id": "a", "type": DL, "goal": "load", "content": ""}, node_t],
                             "edges": [{"id": "e1", "source": "a", "target": "t"}], "name": "wf", "task": "t"}}
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(app, node_t, replies=["df = input_0[0]\nreturn df"], exec_fn=exec_fn, spec=spec)
        assert outcome["verdict"] == "fail" and outcome["rounds"] == 1 and len(inputs) == 1
        assert outcome["evidence"]["kind"] == "upstream-blocker" and outcome["evidence"]["upstreamEmpty"] is True
        assert exec_fn.calls == []  # nothing ran

    def test_a_dependent_of_a_failed_loader_waits_pending_with_the_reason(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        # The loader declines (no source) → empty; the stats node must not run
        # against None and "pass". Since step 5.16 its builder is not asked
        # either, in any pass: the upstream rule holds it back while the
        # loader holds no code (test_solve_waits_upstream.py).
        ctx = helper._setup(client, user, token, monkeypatch,
                            dl_replies=["No catalog dataset covers the tract heat data."])
        body = helper._solve(client, token, ctx)
        assert body["results"][ctx["load"]]["status"] == "failed"
        stats = body["results"][ctx["stats"]]
        assert stats["status"] == "pending" and stats["reason"].startswith("upstream node")
        assert ctx["ca_calls"] == [] and "rounds" not in stats, (len(ctx["ca_calls"]), stats)
        assert ctx["exec_payloads"] == []  # neither the empty loader nor the stats node ran
        assert body["builderSession"]["nodeRuns"][ctx["stats"]] == "pending"  # Retry after the loader is fixed
        assert body["builderSession"]["phase"] == "applied"
        assert helper._node_content(ctx, ctx["stats"]) == ""

    def test_the_session_says_the_dependent_waits_upstream(self, client, user_and_token, tmp_curio, monkeypatch):
        """The strip's "waiting upstream" pill reads the waiting summary's kind.
        The summary found that kind in the reason's wording, so when the wording
        changed (an em dash became a colon) every upstream wait read as a retry."""
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch,
                            dl_replies=["No catalog dataset covers the tract heat data."])
        body = helper._solve(client, token, ctx)
        waiting = {w["nodeId"]: w for w in body["waiting"]}
        assert waiting[ctx["stats"]]["kind"] == "upstream"
        assert waiting[ctx["load"]]["kind"] == "retry"


class TestExecDatasetPaths:
    def _service(self, monkeypatch, resolved, raise_exc=False):
        calls = []

        class _Svc:
            def __init__(self, user):
                pass

            def resolve_execution_paths(self, ids, *, dataflow_id=None):
                calls.append((list(ids), dataflow_id))
                if raise_exc:
                    raise RuntimeError("index unavailable")
                return resolved

        monkeypatch.setattr(
            "utk_curio.backend.app.datasets.application.catalog_service.DatasetCatalogService", _Svc
        )
        return calls

    def test_resolves_the_ids_in_the_code(self, app, monkeypatch):
        calls = self._service(monkeypatch, {"imported.x@1": "/store/x.csv"})
        with app.test_request_context():
            out = packages_grounding._exec_dataset_paths(
                "proj", 'p = curio_data_path("imported.x@1")', "q = curio_data_path('imported.x@1')",
                "no refs here",
            )
        assert out == {"imported.x@1": "/store/x.csv"}
        assert calls == [(["imported.x@1"], "proj")]

    def test_no_ids_no_service_call_and_failures_fail_open(self, app, monkeypatch):
        calls = self._service(monkeypatch, {}, raise_exc=True)
        with app.test_request_context():
            assert packages_grounding._exec_dataset_paths("proj", "df = pd.DataFrame()") == {}
            assert calls == []
            assert packages_grounding._exec_dataset_paths("proj", 'curio_data_path("ds")') == {}


class TestDatasetWidgetsInTheRound:
    """A Data Loading node reads the dataset its Data widget holds, so the id
    is in no literal call of its code: a round asks for the paths of the code
    as the run writes it (``node_run_code``), and a dataset dropped on an
    upstream loader's widget counts as progress for a node that waits."""

    STARTER = "data = curio_load_data([!! data !!])\nreturn data\n"

    def _loader(self, value: str) -> dict:
        widget = {"name": "data", "type": "dataset", "label": "Data", "default": "", "value": value}
        return {"id": "a", "type": DL, "goal": "load", "content": self.STARTER, "metadata": {"widgets": [widget]}}

    def _spec(self, value: str) -> tuple[dict, dict]:
        node_t = {"id": "t", "type": CA, "goal": "stats", "content": ""}
        spec = {"dataflow": {"nodes": [self._loader(value), node_t],
                             "edges": [{"id": "e1", "source": "a", "target": "t"}], "name": "wf", "task": "stats"}}
        return node_t, spec

    def test_an_ancestor_loading_its_data_widget_gets_its_path(self, app, tmp_curio):
        node_t, spec = self._spec("imported.xtrees")
        asked: list[list[str]] = []

        def paths(codes, formats=None):
            asked.append(list(codes))
            return {"imported.xtrees": "/store/trees.csv"}

        exec_fn = _Exec()
        events, outcome, inputs = _rounds(
            app, node_t, replies=["df = input_0\nreturn df.describe()"], exec_fn=exec_fn, spec=spec,
            dataset_paths_fn=paths,
        )
        assert outcome["verdict"] == "pass", outcome
        assert any('data = curio_load_data("imported.xtrees")' in code for code in asked[0]), asked
        [loader_call] = [call for call in exec_fn.calls if "curio_load_data" in call["code"]]
        assert loader_call["dataset_paths"] == {"imported.xtrees": "/store/trees.csv"}

    def test_a_dataset_dropped_on_an_upstream_loader_is_progress(self):
        _, empty = self._spec("")
        _, set_ = self._spec("imported.xtrees")
        assert packages_session._blocker_signature(empty, "t") != packages_session._blocker_signature(set_, "t")


TEMPLATES = [
    {"id": "data-loading", "label": "Data Loading", "category": "data", "engine": "python",
     "editor": "code", "description": "Load data.", "inputPorts": [],
     "outputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}]},
    {"id": "python-computation", "label": "Python Computation", "category": "computation",
     "engine": "python", "editor": "code", "description": "Analyze.",
     "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "[1,n]"}],
     "outputPorts": [{"types": ["JSON"], "cardinality": "1"}]},
    # dev/119 (DEC-076): the roster, not a name list, says what the sandbox runs.
    {"id": "data-summary", "label": "Data Summary", "category": "computation", "engine": "python",
     "editor": "code", "description": "Summarize.",
     "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
     "outputPorts": [{"types": ["JSON"], "cardinality": "1"}]},
    {"id": "data-pool", "label": "Data Pool", "category": "data", "engine": "python",
     "editor": "none", "hasCode": False, "description": "Shows its input as a table and passes its rows on.",
     "inputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME"], "cardinality": "[1,n]"}],
     "outputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME"], "cardinality": "1"}]},
    {"id": "custom-js", "label": "Custom JS", "category": "computation", "engine": "javascript",
     "editor": "code", "description": "A JS kind the legacy tables never heard of.",
     "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
     "outputPorts": [{"types": ["JSON"], "cardinality": "1"}]},
]


class TestValidateNodeCarriesDatasetPaths:
    """Route level: a catalog loader (`curio_data_path("<id>")`) verifies
    with its mapping — the form dev/114 made canonical used to fail here."""

    def test_validate_node_resolves_the_loader_id_and_records_the_trail(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        from utk_curio.backend.app.projects.services import _user_dir_key

        ukey = _user_dir_key(user)
        routes_proposals.TestNodeCreate()._write_builtin_package(ukey, templates=TEMPLATES)
        dataset_id = routes_turns.TestDatasetFinderTools()._seed_dataset(user, filename="heat.csv")
        body = {"name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
        pid = client.post("/api/projects", json=body, headers=_auth(token)).get_json()["id"]
        for coord in ("agent.curio.dataflow-builder@1", "agent.curio.node-builder@1"):
            client.post(f"/api/agents/projects/{pid}/install", json={"coord": coord}, headers=_auth(token))
        att = client.post(
            f"/api/agents/projects/{pid}/attachments",
            json={"coord": "agent.curio.dataflow-builder@1", "target": {"kind": "canvas"}},
            headers=_auth(token),
        ).get_json()["attachmentId"]
        plan = {"goal": "heat", "nodes": [
            {"ref": "load", "nodeType": DL, "title": "Load", "intent": "load the heat data"}], "edges": []}
        loader = f'import pandas as pd\ndataset_path = curio_data_path("{dataset_id}")\ndf = pd.read_csv(dataset_path)\nreturn df'
        replies = ["Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```", loader]
        calls = []

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            if after_the_plan(messages):
                return PLAN_LANDED  # the plan landed: its result is answered
            calls.append(messages)
            return replies[min(len(calls) - 1, len(replies) - 1)]

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        exec_payloads = []

        def _exec(endpoint, payload):
            exec_payloads.append(payload)
            return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        r = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run", json={"message": "plan"}, headers=_auth(token))
        # The plan landed with the reply: its node is on the canvas.
        assert [c["tool"] for c in r.get_json().get("changes") or []] == ["dataflow.plan.write"]
        r = client.post(f"/api/agents/projects/{pid}/attachments/{att}/validate-node",
                        json={"ref": "load"}, headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        events = routes_solve.TestStreamedSolve()._sse_events(r)
        done = events[-1][1]
        assert done["verdict"] == "pass"
        # The runner was handed the mapping for the seeded id and the user key.
        assert dataset_id in exec_payloads[0]["dataset_paths"]
        assert exec_payloads[0]["dataset_paths"][dataset_id].endswith("heat.csv")
        assert exec_payloads[0]["user_key"] == ukey
        # The trail rides the done payload and the landed change's card.
        assert done["attempts"][0]["verdict"] == "pass"
        turns = client.get(f"/api/agents/projects/{pid}/attachments/{att}/session", headers=_auth(token)).get_json()["turns"]
        parts = [p for t in turns for p in (t.get("content") or []) if p.get("type") == "change"]
        home_turns = None
        if not any("validation" in p for p in parts):
            # dev/72: the change lives at the node's Node Builder home.
            home_att = done["changeAttachmentId"]
            home_turns = client.get(f"/api/agents/projects/{pid}/attachments/{home_att}/session", headers=_auth(token)).get_json()["turns"]
            parts = [p for t in home_turns for p in (t.get("content") or []) if p.get("type") == "change"]
        validated = next(p for p in parts if p.get("validation"))
        assert validated["validation"]["attempts"][0]["kind"] == "executed"
        # The data-loading child was handed sourceGrounding with the seeded dataset.
        child_frame = calls[-1][-1]["content"]
        assert '"sourceGrounding"' in child_frame and dataset_id in child_frame


class TestVerifiedSolve:
    """dev/115 commit 2: Solve verifies data-loading plan nodes — only code
    that ran and passed is written, with its executed trail; exhaustion fails
    with the trail; a sandbox outage leaves the node pending; ``verify:
    false`` keeps the legacy write."""

    DFB = "agent.curio.dataflow-builder@1"
    NB = "agent.curio.node-builder@1"

    def _plan_tail(self, with_stats=True):
        # The loader's intent names the dataset _setup imports, "Heat Tracts",
        # by its title, so the loader has a source and gets its rounds; with
        # none, its Dataset Finder would be asked before any of them.
        nodes = [{"ref": "load", "nodeType": DL, "title": "Load", "intent": "load the heat tracts"}]
        edges = []
        if with_stats:
            nodes.append({"ref": "stats", "nodeType": CA, "title": "Stats", "intent": "compute stats"})
            edges = [{"from": "load", "to": "stats"}]
        plan = {"goal": "heat by tract", "nodes": nodes, "edges": edges}
        return "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"

    def _setup(self, client, user, token, monkeypatch, *, dl_replies, ca_reply="df = input_0[0]\nreturn df.describe()",
               with_stats=True, exec_outcomes=None, exec_raises=None, ca_replies=None, ca_gate=None):
        """A landed plan with a data-loading node; scripted children keyed by
        the delegated frame; a fake sandbox keyed by content markers."""
        from utk_curio.backend.app.projects.services import _user_dir_key

        ukey = _user_dir_key(user)
        routes_proposals.TestNodeCreate()._write_builtin_package(ukey, templates=TEMPLATES)
        dataset_id = routes_turns.TestDatasetFinderTools()._seed_dataset(user, filename="heat_tracts.csv")
        body = {"name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
        pid = client.post("/api/projects", json=body, headers=_auth(token)).get_json()["id"]
        for coord in (self.DFB, self.NB):
            client.post(f"/api/agents/projects/{pid}/install", json={"coord": coord}, headers=_auth(token))
        att = client.post(
            f"/api/agents/projects/{pid}/attachments",
            json={"coord": self.DFB, "target": {"kind": "canvas"}}, headers=_auth(token),
        ).get_json()["attachmentId"]
        dl_script = [r.replace("{DATASET}", dataset_id) for r in dl_replies]
        ca_script = list(ca_replies or [ca_reply])
        calls: list = []
        dl_calls: list = []
        ca_calls: list = []

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            if after_the_plan(messages):
                return PLAN_LANDED  # the plan landed: its result is answered
            calls.append(messages)
            frame = messages[-1].get("content") or ""
            if "[delegated task" not in frame:
                return self._plan_tail(with_stats)
            if f'"nodeType": "{DL}"' in frame:
                dl_calls.append(frame)
                return dl_script[min(len(dl_calls) - 1, len(dl_script) - 1)]
            if ca_gate is not None:
                ca_gate.wait(timeout=10)  # dev/118: hold wave 2 so wave 1's persist is observable
            ca_calls.append(frame)
            return ca_script[min(len(ca_calls) - 1, len(ca_script) - 1)]

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        exec_payloads: list = []
        outcomes = exec_outcomes or {}

        def _exec(endpoint, payload):
            exec_payloads.append(payload)
            if exec_raises is not None:
                raise exec_raises
            for marker, stderr in outcomes.items():
                if marker in payload["code"]:
                    return {"stdout": [], "stderr": stderr, "output": {"path": "", "dataType": "str"}}
            return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        r = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run", json={"message": "plan"}, headers=_auth(token))
        # The plan landed with the reply; its graph is what the reply carries
        # for a canvas no doc binds.
        assert not [p for p in r.get_json()["content"] if p["type"] == "proposal"]
        [landed] = [c for c in r.get_json().get("changes") or [] if c["tool"] == "dataflow.plan.write"]
        applied = landed["canvas"]
        load = next(n["id"] for n in applied["nodes"] if str(n.get("type", "")).startswith(DL))
        stats = next((n["id"] for n in applied["nodes"] if str(n.get("type", "")).startswith(CA)), None)
        return dict(pid=pid, att=att, load=load, stats=stats, dataset_id=dataset_id, ukey=ukey,
                    calls=calls, dl_calls=dl_calls, ca_calls=ca_calls, exec_payloads=exec_payloads)

    def _solve(self, client, token, ctx, **body):
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve",
                        json=body, headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        return r.get_json()

    def _node_content(self, ctx, node_id):
        spec = projects_storage.read_spec(ctx["ukey"], ctx["pid"])
        return next(n for n in spec["dataflow"]["nodes"] if n["id"] == node_id)["content"]

    LOADER = 'import pandas as pd\ndataset_path = curio_data_path("{DATASET}")\ndf = pd.read_csv(dataset_path)\nreturn df'

    def test_pass_writes_only_after_the_code_ran(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER])
        body = self._solve(client, token, ctx)
        load = body["results"][ctx["load"]]
        assert load["status"] == "solved" and load["verdict"] == "pass" and load["rounds"] == 1
        assert load["attempts"][0]["kind"] == "executed" and load["attempts"][0]["source"] == "generated"
        assert ctx["dataset_id"] in self._node_content(ctx, ctx["load"])
        # Wave 1 ran the data-loading node, with its mapping and the user key.
        assert ctx["exec_payloads"][0]["dataset_paths"][ctx["dataset_id"]].endswith("heat_tracts.csv")
        assert ctx["exec_payloads"][0]["user_key"] == ctx["ukey"]
        # dev/118 (DEC-075): the computation sibling is verified too — in wave
        # 2, against the loader's WRITTEN content (the slice re-runs the loader
        # with the code that landed, then the stats node).
        stats = body["results"][ctx["stats"]]
        assert stats["status"] == "solved" and stats["verdict"] == "pass" and stats["rounds"] == 1
        # dev/118 commit 4: the loader's recorded output stands in — wave 2
        # runs the stats node alone, fed by the artifact the loader produced.
        assert len(ctx["exec_payloads"]) == 2
        assert "describe" in ctx["exec_payloads"][1]["code"]
        assert ctx["exec_payloads"][1]["file_path"] == "art-1"
        assert stats["attempts"][0]["reusedNodes"] == [ctx["load"]]
        assert ctx["dataset_id"] in self._node_content(ctx, ctx["load"])
        assert "describe" in self._node_content(ctx, ctx["stats"])
        assert body["builderSession"]["phase"] == "ready"

    @pytest.mark.parametrize("sandbox_run_s", [0, 1.2], ids=["idle", "loaded"])
    def test_failure_is_corrected_with_the_traceback_and_fresh_url_evidence(
        self, client, user_and_token, tmp_curio, monkeypatch, sandbox_run_s
    ):
        user, token = user_and_token
        monkeypatch.setattr(
            'utk_curio.backend.app.agents.application.verify.verify_external_source',
            lambda url, **kw: {"status": "verified", "httpStatus": 200, "checkedAt": "now"},
        )
        bad = 'import requests\nr = requests.get("https://api.census.gov/data/2020/acs/acs5", timeout=30)\nr.raise_for_status()\nreturn r.json()'
        ctx = self._setup(
            client, user, token, monkeypatch, dl_replies=[bad, self.LOADER], with_stats=False,
            exec_outcomes={"raise_for_status": "requests.exceptions.HTTPError: 400 Client Error: Bad Request"},
        )
        # The correction is the node's second round. One sandbox run of 1.2 s
        # outlasts a one-second session, which is also the node's repair budget.
        _on_a_loaded_runner(monkeypatch, sandbox_run_s)
        body = self._solve(client, token, ctx)
        load = body["results"][ctx["load"]]
        assert load["status"] == "solved" and load["verdict"] == "pass" and load["rounds"] == 2, (
            f"stoppedBy {load.get('stoppedBy')!r}: {load.get('error')}"
        )
        assert [a["verdict"] for a in load["attempts"]] == ["fail", "pass"]
        assert "400 Client Error" in load["attempts"][0]["stderrTail"]
        # The correction child saw the traceback, the previous attempt, and the probe.
        correction = ctx["dl_calls"][1]
        assert '"previousAttempt"' in correction and "400 Client Error" in correction
        assert '"urlEvidence"' in correction and "api.census.gov" in correction
        assert '"sourceGrounding"' in correction
        assert ctx["dataset_id"] in self._node_content(ctx, ctx["load"])

    @pytest.mark.parametrize("sandbox_run_s", [0, 0.6], ids=["idle", "loaded"])
    def test_exhaustion_fails_with_the_trail_and_writes_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch, sandbox_run_s
    ):
        user, token = user_and_token
        # A GROUNDED loader that fails at run time every round (an ungrounded
        # one would be refused by the gate before the sandbox — a different row).
        ctx = self._setup(
            client, user, token, monkeypatch, with_stats=False,
            dl_replies=[self.LOADER.replace("return df", f"always_bad({i})\nreturn df") for i in range(3)],
            exec_outcomes={"always_bad": "Traceback: NameError: always_bad"},
        )
        _on_a_loaded_runner(monkeypatch, sandbox_run_s)
        # Issue #729: on a loaded runner a one-second session, which is also the
        # node's repair budget, refused the loop its third round. The session is
        # bounded by turns instead (conftest.py), here at one for pass 1, which
        # exhausts its rounds, and one for each weak pass the session allows
        # after it, so the trail below spans passes.
        _bound_session_by_passes(monkeypatch, 1 + budgets.MAX_WEAK_PASSES)
        body = self._solve(client, token, ctx, verify=True)
        load = body["results"][ctx["load"]]
        assert load["status"] == "failed" and load["verdict"] == "fail" and load["rounds"] == 3, (
            f"stoppedBy {load.get('stoppedBy')!r}: {load.get('error')}"
        )
        assert load["error"].startswith("not fixed after 3 attempts")
        assert "NameError" in load["error"]
        # dev/131 (owner correction): the session keeps attempting, so the
        # trail spans passes — the exhausted first pass is its first three
        # rows, and the later passes' rounds follow it.
        assert [a["kind"] for a in load["attempts"][:3]] == ["execution-error"] * 3
        assert len(load["attempts"]) >= 3
        assert self._node_content(ctx, ctx["load"]) == ""
        assert body["builderSession"]["nodeRuns"][ctx["load"]] == "failed"
        # The Solve card carries the trail lines.
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        card = next(p for t in reversed(turns) for p in (t.get("content") or []) if p.get("type") == "card")
        assert any("fail after 3 rounds" in line for line in card["lines"])
        assert any(line.startswith("  round 1:") for line in card["lines"])

    def test_sandbox_outage_leaves_the_node_pending_never_failed(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False,
                          exec_raises=ConnectionError("sandbox is down"))
        body = self._solve(client, token, ctx)
        load = body["results"][ctx["load"]]
        assert load["status"] == "pending" and load["verdict"] == "infrastructure"
        assert "the sandbox could not run code" in load["reason"]
        assert self._node_content(ctx, ctx["load"]) == ""
        assert body["builderSession"]["nodeRuns"][ctx["load"]] == "pending"
        assert body["builderSession"]["phase"] == "applied"

    def test_a_run_the_sandbox_refused_leaves_the_node_pending_never_failed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The sandbox refused the run before any of its code ran, as a
        hosted Curio whose isolated runner cannot start does: the node stays
        pending, as for an outage, and its reason says the sandbox could not
        run code."""
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        refusal = "Node code cannot run now: Curio could not start its isolated runner."

        def _refusing(endpoint, payload):
            ctx["exec_payloads"].append(payload)
            return {"stdout": [], "stderr": refusal, "output": {"path": "", "dataType": "str"},
                    "refused": "runner-unavailable"}

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _refusing)
        body = self._solve(client, token, ctx)
        load = body["results"][ctx["load"]]
        assert load["status"] == "pending" and load["verdict"] == "infrastructure", load
        assert "the sandbox could not run code" in load["reason"], load["reason"]
        assert self._node_content(ctx, ctx["load"]) == ""
        assert body["builderSession"]["nodeRuns"][ctx["load"]] == "pending"
        assert body["builderSession"]["phase"] == "applied"

    def test_verify_false_keeps_the_legacy_write(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        body = self._solve(client, token, ctx, verify=False)
        assert body["results"][ctx["load"]] == {"status": "solved"}
        assert ctx["exec_payloads"] == []  # nothing ran
        assert ctx["dataset_id"] in self._node_content(ctx, ctx["load"])

    def test_stream_relays_the_rounds_and_verdicts(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json={}, headers=_auth(token))
        events = routes_solve.TestStreamedSolve()._sse_events(r)
        names = [k for k, _ in events]
        assert "node_round" in names and "node_executed" in names and "node_verdict" in names
        verdict = next(p for k, p in events if k == "node_verdict")
        assert verdict == {"nodeId": ctx["load"], "round": 1, "verdict": "pass"}
        result = next(p for k, p in events if k == "node_result")
        assert result["status"] == "solved" and result["verdict"] == "pass"

    def test_a_streamed_solve_writes_the_code_that_ran_with_its_trail(self, client, user_and_token, tmp_curio, monkeypatch):
        # Solve holds no code back for review: what passed is written, and its
        # executed trail rides the result and the session's Solve card.
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json={}, headers=_auth(token))
        events = routes_solve.TestStreamedSolve()._sse_events(r)
        result = next(p for k, p in events if k == "node_result")
        assert result["status"] == "solved" and result["verdict"] == "pass"
        assert result["attempts"][0]["kind"] == "executed"
        assert "proposalId" not in result
        assert ctx["dataset_id"] in self._node_content(ctx, ctx["load"])
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert not [p for t in turns for p in (t.get("content") or []) if p.get("type") == "proposal"]
        card = next(p for t in reversed(turns) for p in (t.get("content") or []) if p.get("type") == "card")
        # Each node is named as its header on the canvas names it: the plan's title.
        assert "Load · solved · pass after 1 round" in card["lines"], card["lines"]

    def test_verify_flag_is_validated(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve",
                        json={"verify": "yes"}, headers=_auth(token))
        assert r.status_code == 400


    # ---- dev/118 (DEC-075): waves ---------------------------------------

    def _stream(self, client, token, ctx):
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json={}, headers=_auth(token))
        assert r.status_code == 200
        return routes_solve.TestStreamedSolve()._sse_events(r)

    def test_waves_run_roots_first_and_hand_the_upstream_type_to_the_correction(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(
            client, user, token, monkeypatch, dl_replies=[self.LOADER],
            ca_replies=["bad_stats(input_0[0])\nreturn 1", "df = input_0[0]\nreturn df.describe()"],
            exec_outcomes={"bad_stats": "Traceback: NameError: bad_stats"},
        )
        events = self._stream(client, token, ctx)
        names = [k for k, _ in events]
        waves = [p for k, p in events if k == "solve_wave"]
        assert [w["wave"] for w in waves] == [1, 2] and all(w["of"] == 2 for w in waves)
        assert waves[0]["nodeIds"] == [ctx["load"]] and waves[1]["nodeIds"] == [ctx["stats"]]
        # Order on the wire: wave 1 → the loader's result → wave 2 → the stats result.
        i_w1, i_w2 = names.index("solve_wave"), names.index("solve_wave", names.index("solve_wave") + 1)
        results = [(i, p) for i, (k, p) in enumerate(events) if k == "node_result"]
        assert i_w1 < results[0][0] < i_w2 < results[1][0]
        assert results[0][1]["nodeId"] == ctx["load"] and results[1][1]["nodeId"] == ctx["stats"]
        done = events[-1][1]
        stats = done["results"][ctx["stats"]]
        assert stats["status"] == "solved" and stats["verdict"] == "pass" and stats["rounds"] == 2
        assert stats["attempts"][0]["kind"] == "execution-error"
        # The correction was told what its upstream produced when it ran.
        correction = ctx["ca_calls"][-1]
        assert '"upstreamOutputs"' in correction
        assert '"outputDataType": "dataframe"' in correction and ctx["load"] in correction
        # The first generation of the stats node saw it too (wave 1 had landed).
        assert '"upstreamOutputs"' in ctx["ca_calls"][0]
        assert done["builderSession"]["phase"] == "ready"

    def test_a_wave_is_persisted_before_the_next_wave_starts(self, client, user_and_token, tmp_curio, monkeypatch):
        import threading

        user, token = user_and_token
        gate = threading.Event()
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], ca_gate=gate)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json={}, headers=_auth(token))
        assert r.status_code == 200
        it = iter(r.response)
        seen = b""
        while b"event: solve_wave" not in seen or seen.count(b"event: solve_wave") < 2:
            seen += next(it)  # wave 2 announced ⇒ wave 1 persisted
        spec = projects_storage.read_spec(ctx["ukey"], ctx["pid"])
        loader = next(n for n in spec["dataflow"]["nodes"] if n["id"] == ctx["load"])
        assert ctx["dataset_id"] in loader["content"]  # landed before wave 2
        record = next(a for a in spec["dataflow"]["agentAttachments"] if a["attachmentId"] == ctx["att"])
        session = record["builderSession"]
        assert session["phase"] == "solving" and session["nodeRuns"][ctx["load"]] == "solved"
        assert session["nodeRuns"][ctx["stats"]] == "pending"
        # The wave boundary is the heartbeat; ``solvingSince`` keeps when the
        # batch began, which the plan line's clock counts from.
        assert session["solveHeartbeat"] >= session["solvingSince"] > 0
        gate.set()
        rest = b"".join(it)
        assert b"event: done" in rest
        assert "describe" in self._node_content(ctx, ctx["stats"])

    def test_the_batch_deadline_reverts_undispatched_targets_to_pending_with_the_reason(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/118 (DEC-075): the budget is checked at every wave boundary and
        # before every dispatch. Here it runs out after wave 1: the loader is
        # solved and persisted, the stats node is pending WITH the reason, the
        # batch names it once, and the phase says applied (Retry continues).
        import itertools

        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER])
        checks = itertools.count()
        monkeypatch.setattr(packages_session, "_batch_deadline_spent", lambda started, deadline_s: next(checks) >= 2)
        events = self._stream(client, token, ctx)
        done = events[-1][1]
        assert done["results"][ctx["load"]]["status"] == "solved"
        stats = done["results"][ctx["stats"]]
        assert stats["status"] == "pending" and "time budget" in stats["reason"] and "Retry" in stats["reason"]
        assert done["reason"] == stats["reason"]
        assert done["notAttempted"] == [ctx["stats"]] and done["cancelled"] is False
        assert done["builderSession"]["nodeRuns"][ctx["stats"]] == "pending"
        assert done["builderSession"]["phase"] == "applied"
        assert [p for k, p in events if k == "solve_wave"] == [
            {"wave": 1, "of": 2, "nodeIds": [ctx["load"]]},
        ]  # wave 2 was never announced
        pending_event = next(p for k, p in events if k == "node_result" and p["nodeId"] == ctx["stats"])
        assert pending_event["status"] == "pending" and "time budget" in pending_event["reason"]
        assert len(ctx["exec_payloads"]) == 1  # only the loader ran
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        card = next(p for t in reversed(turns) for p in (t.get("content") or []) if p.get("type") == "card")
        assert any(line.startswith("reason: the batch's time budget") for line in card["lines"])
        assert any("pending: the batch's time budget" in line for line in card["lines"])

    def test_a_slice_bound_refusal_is_skipped_never_failed(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/118 (DEC-075): the runner's 25-node slice bound (and a cycle) is
        # a precondition on validation, not a failure of the content.
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER])
        from utk_curio.backend.app.agents.domain import validation as _validation

        original = _validation.validate_candidate

        def _bounded(user_key, project_id, spec, node_id, candidate, **kw):
            if node_id == ctx["stats"]:
                return {"verdict": "fail", "evidence": {
                    "kind": "precondition",
                    "detail": "the upstream slice has 30 nodes (validation bound 25) — run the dataflow manually instead",
                }}
            return original(user_key, project_id, spec, node_id, candidate, **kw)

        monkeypatch.setattr('utk_curio.backend.app.agents.domain.validation.validate_candidate', _bounded)
        body = self._solve(client, token, ctx)
        stats = body["results"][ctx["stats"]]
        assert stats["status"] == "skipped" and stats["reason"].startswith("the upstream slice has 30 nodes")
        assert stats["rounds"] == 1  # a bound is not corrected — one round says so
        assert "not fixed" not in json.dumps(stats)
        assert body["results"][ctx["load"]]["status"] == "solved"
        assert body["builderSession"]["nodeRuns"][ctx["stats"]] == "skipped"
        assert body["builderSession"]["phase"] == "ready"  # nothing pending or failed
        assert self._node_content(ctx, ctx["stats"]) == ""

    def test_solve_batch_deadline_env(self, monkeypatch):
        monkeypatch.delenv("CURIO_SOLVE_BATCH_DEADLINE", raising=False)
        assert budgets.solve_batch_deadline_s() == budgets.DEFAULT_SOLVE_BATCH_DEADLINE_S == 45 * 60
        monkeypatch.setenv("CURIO_SOLVE_BATCH_DEADLINE", "600")
        assert budgets.solve_batch_deadline_s() == 600
        for bad in ("soon", "0", "-5", " "):
            monkeypatch.setenv("CURIO_SOLVE_BATCH_DEADLINE", bad)
            assert budgets.solve_batch_deadline_s() == 45 * 60
        assert packages_session._batch_deadline_spent(0.0, 1) is True  # monotonic() is far past 1 s
        import time as _t
        assert packages_session._batch_deadline_spent(_t.monotonic(), 3600) is False

    def test_solve_waves_helper(self):
        spec = {"dataflow": {"nodes": [{"id": n, "type": CA} for n in "abcdex"], "edges": [
            {"id": "e1", "source": "a", "target": "b"}, {"id": "e2", "source": "a", "target": "c"},
            {"id": "e3", "source": "b", "target": "d"}, {"id": "e4", "source": "c", "target": "d"},
            {"id": "e5", "source": "x", "target": "e"},            # x is NOT a target
            {"id": "e6", "source": "d", "target": "a", "type": "Interaction"},  # ignored
        ]}}
        assert packages_session._solve_waves(spec, ["d", "c", "b", "a", "e"]) == [["a", "e"], ["c", "b"], ["d"]]
        # A cycle among targets lands in one last wave (the runner refuses it by name).
        cyc = {"dataflow": {"nodes": [{"id": n, "type": CA} for n in "pqr"], "edges": [
            {"id": "e1", "source": "p", "target": "q"}, {"id": "e2", "source": "q", "target": "p"},
            {"id": "e3", "source": "q", "target": "r"},
        ]}}
        assert packages_session._solve_waves(cyc, ["p", "q", "r"]) == [["p", "q", "r"]]
        assert packages_session._solve_waves(None, ["a"]) == [["a"]] and packages_session._solve_waves(spec, []) == []


class TestDetachedSolveJobs(TestVerifiedSolve):
    """dev/115 commit 3: the Solve batch outlives the request, re-attaches,
    reconciles to `interrupted` after a dead process, and Retry is linked."""

    def _slow_setup(self, client, user, token, monkeypatch, gate):
        """A batch whose data-loading child blocks on *gate* — the request can
        be dropped while the job is mid-flight."""
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        original = providers.run_chat_turn

        def _blocking(config, messages, **kwargs):
            frame = (messages[-1].get("content") or "") if messages else ""
            if "[delegated task" in frame:
                gate.wait(timeout=10)
            return original(config, messages, **kwargs)

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _blocking)
        return ctx

    def _events(self, r):
        return routes_solve.TestStreamedSolve()._sse_events(r)

    def test_dropping_the_request_does_not_stop_the_batch_and_the_stream_reattaches(self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.agents.infrastructure import agent_jobs

        user, token = user_and_token
        gate = threading.Event()
        ctx = self._slow_setup(client, user, token, monkeypatch, gate)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json={}, headers=_auth(token))
        assert r.status_code == 200
        it = iter(r.response)
        first = next(it)  # solve_started reached us; the child is blocked
        assert b"event: solve_started" in first
        r.close()  # the browser tab closes
        job = agent_jobs.live_job(ctx["ukey"], ctx["pid"], ctx["att"])
        assert job is not None and job.live
        # The card shows the live job while it runs.
        cards = client.get(f"/api/agents/projects/{ctx['pid']}/attachments", headers=_auth(token)).get_json()["attachments"]
        card = next(c for c in cards if c["attachmentId"] == ctx["att"])
        assert card["liveJob"]["executionId"] == job.job_id and card["liveJob"]["status"] == "running"
        gate.set()
        # Re-attach: replays solve_started … and tails to done.
        r2 = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/jobs/stream",
                        headers=_auth(token))
        events = self._events(r2)
        names = [k for k, _ in events]
        assert names[0] == "job" and "solve_started" in names and names[-1] == "done"
        done = events[-1][1]
        assert done["results"][ctx["load"]]["status"] == "solved"
        assert ctx["dataset_id"] in self._node_content(ctx, ctx["load"])  # the job finished the write
        assert done["builderSession"]["phase"] == "ready"
        # After it finished, the card carries no live job and the stream still replays.
        cards = client.get(f"/api/agents/projects/{ctx['pid']}/attachments", headers=_auth(token)).get_json()["attachments"]
        assert next(c for c in cards if c["attachmentId"] == ctx["att"])["liveJob"] is None
        r3 = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/jobs/stream",
                        headers=_auth(token))
        assert [k for k, _ in self._events(r3)][-1] == "done"

    def test_no_job_is_a_404(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        r = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/jobs/stream",
                       headers=_auth(token))
        assert r.status_code == 404
        # Step 5.48: said in plain words.
        assert (r.get_json() or {}).get("error") == "this agent has no Solve in the background to follow", r.get_json()

    def test_a_solve_whose_job_is_refused_as_it_starts_answers_the_refusal_and_keeps_no_stop(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Step 5.48: a Solve of the whole plan whose job is refused as it
        starts (``agent_jobs.run_job``), as a reset of the test rig refuses a
        start, answers that refusal in its words, 503, and keeps no stop of
        an execution that never runs (``session._SOLVE_CANCEL_EVENTS``)."""
        from utk_curio.backend.app.agents.application.solve import session as solve_session
        from utk_curio.backend.app.agents.infrastructure import agent_jobs

        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)

        def _refused(job, events, app_context=None):
            agent_jobs.fail_job(job, agent_jobs.RESET_REFUSAL)
            raise agent_jobs.JobRefused(agent_jobs.RESET_REFUSAL, 503)

        monkeypatch.setattr(agent_jobs, "run_job", _refused)
        before = set(solve_session._SOLVE_CANCEL_EVENTS)
        try:
            r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                            json={}, headers=_auth(token))
            answered = (r.status_code, (r.get_json(silent=True) or {}).get("error"))
        except Exception as exc:  # noqa: BLE001 - what a start with no answer to the refusal raises
            answered = (type(exc).__name__, str(exc))
        left = set(solve_session._SOLVE_CANCEL_EVENTS) - before
        assert answered == (503, agent_jobs.RESET_REFUSAL), answered
        assert not left, "a stop of a Solve that never runs is kept"
        assert agent_jobs.live_job(ctx["ukey"], ctx["pid"], ctx["att"]) is None

    def test_dead_process_session_is_reconciled_and_retry_is_linked(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, dl_replies=[self.LOADER], with_stats=False)
        # Simulate a process that died mid-Solve: the session says "solving"
        # under an execution id nobody holds.
        from utk_curio.backend.app.agents.application import attachments as att_mod

        spec = projects_storage.read_spec(ctx["ukey"], ctx["pid"])
        record = att_mod.get_attachment(spec, ctx["att"])
        record["builderSession"].update({
            "phase": "solving", "solveExecutionId": "dead0000dead", "solvingSince": time.time() - 5,
        })
        projects_storage.write_spec(ctx["ukey"], ctx["pid"], spec)
        cards = client.get(f"/api/agents/projects/{ctx['pid']}/attachments", headers=_auth(token)).get_json()["attachments"]
        session = next(c for c in cards if c["attachmentId"] == ctx["att"])["builderSession"]
        assert session["phase"] == "interrupted"
        assert session["interruptedExecutionId"] == "dead0000dead"
        assert "solveExecutionId" not in session
        # The transcript says so, once, and names the no-replay rule.
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        interrupted = [t for t in turns if "Solve was interrupted" in (t.get("text") or "")]
        assert len(interrupted) == 1
        assert "never a replay" in interrupted[0]["content"][0]["lines"][1]
        # Cancel has nothing to cancel.
        assert client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/cancel",
                           headers=_auth(token)).status_code == 409
        # Retry: a NEW execution, linked, nothing replayed (the child runs once).
        body = self._solve(client, token, ctx)
        assert body["results"][ctx["load"]]["status"] == "solved"
        assert body["executionId"] != "dead0000dead"
        assert "interruptedExecutionId" not in body["builderSession"]
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        solve_turn = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        assert solve_turn["execution"]["retryOf"] == "dead0000dead"
        assert len(ctx["dl_calls"]) == 1

    def test_a_second_solve_while_one_runs_is_refused_before_anything_persists(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        gate = threading.Event()
        ctx = self._slow_setup(client, user, token, monkeypatch, gate)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json={}, headers=_auth(token))
        next(iter(r.response))
        r.close()
        r2 = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve",
                         json={}, headers=_auth(token))
        assert r2.status_code == 409
        gate.set()
        events = self._events(client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/jobs/stream",
                                         headers=_auth(token)))
        assert [k for k, _ in events][-1] == "done"


class TestSolveNode:
    """dev/115 Amendment A2: the per-node Solve from the node's own agent —
    round 0 runs the current code; into a node with content, the code that
    passed lands as the agent's change with its Undo; an empty node is
    written on PASS; exhaustion writes nothing."""

    NB = "agent.curio.node-builder@1"
    LOADER = 'import pandas as pd\ndataset_path = curio_data_path("{DATASET}")\ndf = pd.read_csv(dataset_path)\nreturn df'

    def _setup(self, client, user, token, monkeypatch, *, content, child_replies=(), exec_outcomes=None,
               node_type=DL, goal="load the heat data", title=None):
        from utk_curio.backend.app.projects.services import _user_dir_key

        ukey = _user_dir_key(user)
        routes_proposals.TestNodeCreate()._write_builtin_package(ukey, templates=TEMPLATES)
        dataset_id = routes_turns.TestDatasetFinderTools()._seed_dataset(user, filename="heat.csv")
        content = content.replace("{DATASET}", dataset_id)
        node = {"id": "n1", "type": node_type, "goal": goal, "content": content, "x": 0, "y": 0}
        if title is not None:
            node["title"] = title
        body = {"name": "p", "spec": {"dataflow": {"nodes": [node],
            "edges": [], "packages": []}}, "outputs": []}
        pid = client.post("/api/projects", json=body, headers=_auth(token)).get_json()["id"]
        # The Node Builder writes the content too, in its content mode.
        client.post(f"/api/agents/projects/{pid}/install", json={"coord": self.NB}, headers=_auth(token))
        att = client.post(f"/api/agents/projects/{pid}/attachments",
                          json={"coord": self.NB, "target": {"kind": "node", "targetId": "n1"}},
                          headers=_auth(token)).get_json()["attachmentId"]
        script = [r.replace("{DATASET}", dataset_id) for r in child_replies]
        calls: list = []

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            calls.append(messages)
            return script[min(len(calls) - 1, len(script) - 1)] if script else "df = input_0[0]\nreturn df"

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        payloads: list = []
        outcomes = exec_outcomes or {}

        endpoints: list = []

        def _exec(endpoint, payload):
            payloads.append(payload)
            endpoints.append(endpoint)
            for marker, stderr in outcomes.items():
                if marker in payload["code"]:
                    return {"stdout": [], "stderr": stderr, "output": {"path": "", "dataType": "str"}}
            return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}

        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
        return dict(pid=pid, att=att, ukey=ukey, dataset_id=dataset_id, calls=calls, payloads=payloads,
                    endpoints=endpoints)

    def _solve_node(self, client, token, ctx, node_id="n1"):
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve-node",
                        json={"nodeId": node_id}, headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        return routes_solve.TestStreamedSolve()._sse_events(r)

    def test_a_solve_whose_job_is_refused_as_it_starts_answers_the_refusal(
            self, client, user_and_token, tmp_curio, monkeypatch):
        """Step 5.48: Solve this node whose job is refused as it starts
        (``agent_jobs.run_job``), as a reset of the test rig refuses a start,
        answers that refusal in its words, 503, and leaves its agent free to
        start again."""
        from utk_curio.backend.app.agents.infrastructure import agent_jobs

        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content=self.LOADER)

        def _refused(job, events, app_context=None):
            agent_jobs.fail_job(job, agent_jobs.RESET_REFUSAL)
            raise agent_jobs.JobRefused(agent_jobs.RESET_REFUSAL, 503)

        monkeypatch.setattr(agent_jobs, "run_job", _refused)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve-node",
                        json={"nodeId": "n1"}, headers=_auth(token))
        answered = (r.status_code, (r.get_json(silent=True) or {}).get("error"))
        assert answered == (503, agent_jobs.RESET_REFUSAL), answered
        assert agent_jobs.live_job(ctx["ukey"], ctx["pid"], ctx["att"]) is None

    def _content(self, ctx):
        spec = projects_storage.read_spec(ctx["ukey"], ctx["pid"])
        return next(n for n in spec["dataflow"]["nodes"] if n["id"] == "n1")["content"]

    def test_passing_current_content_is_verified_without_a_change(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content=self.LOADER)
        events = self._solve_node(client, token, ctx)
        names = [k for k, _ in events]
        assert names[0] == "solve_node_started" and names[-1] == "done"
        done = events[-1][1]
        assert done["verdict"] == "pass" and done["unchanged"] is True and done["rounds"] == 1
        assert done["attempts"][0]["source"] == "current content"
        assert ctx["calls"] == []  # nothing regenerated
        assert ctx["payloads"][0]["dataset_paths"][ctx["dataset_id"]].endswith("heat.csv")
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert "no change needed" in turns[-1]["text"]
        assert turns[-1]["content"][0]["title"].startswith("Solve · PASS")
        # No change card holds its rounds: its trail stays in view.
        assert "runDetails" not in turns[-1]["content"][0], turns[-1]["content"][0]

    def test_failing_current_content_is_fixed_into_a_change_with_its_undo(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        bad = 'import pandas as pd\ndataset_path = curio_data_path("{DATASET}")\ndf = pd.read_csv(dataset_path, sep="|||")\nbad_sep()\nreturn df'
        ctx = self._setup(client, user, token, monkeypatch, content=bad, child_replies=[self.LOADER],
                          exec_outcomes={"bad_sep": "Traceback: ParserError: bad separator"})
        events = self._solve_node(client, token, ctx)
        done = events[-1][1]
        assert done["verdict"] == "pass" and done["rounds"] == 2 and "unchanged" not in done
        assert [a["verdict"] for a in done["attempts"]] == ["fail", "pass"]
        assert done["attempts"][0]["source"] == "current content"
        assert "ParserError" in done["attempts"][0]["stderrTail"]
        # The correction saw the failing current code and its traceback.
        correction = ctx["calls"][0][-1]["content"]
        assert '"previousAttempt"' in correction and "ParserError" in correction
        # The code that ran is on the node: the fix landed as the agent's
        # change, with no review, and its card carries the executed trail.
        assert "bad_sep" not in self._content(ctx) and ctx["dataset_id"] in self._content(ctx)
        assert "proposalId" not in done
        home = done["changeAttachmentId"]
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{home}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert not [p for t in turns for p in (t.get("content") or []) if p.get("type") == "proposal"]
        part = next(p for t in reversed(turns) for p in (t.get("content") or [])
                    if p.get("type") == "change" and p.get("changeId") == done["changeId"])
        assert part["tool"] == "node.content.write"
        assert part["validation"]["verdict"] == "pass"
        assert part["validation"]["attempts"][1]["kind"] == "executed"
        assert "bad_sep" not in part["preview"]
        # Its rounds are the change card's Verification: the Solve's trail,
        # on the turn that holds the card, is a run detail.
        assert home == ctx["att"], (home, ctx["att"])
        solved = next(t for t in reversed(turns) if part in (t.get("content") or []))
        [trail] = [p for p in solved["content"] if p.get("type") == "card"]
        assert trail["title"].startswith("Solve · PASS") and trail["runDetails"] is True, trail
        # Its Undo puts the code that failed back on the node.
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{home}/changes/{done['changeId']}/undo",
                        headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        assert self._content(ctx) == bad.replace("{DATASET}", ctx["dataset_id"])

    def test_empty_node_is_written_directly_on_pass(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content="", child_replies=[self.LOADER])
        done = self._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "pass" and done["written"] is True
        assert ctx["dataset_id"] in self._content(ctx)

    def test_exhaustion_mints_nothing_and_says_so(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        bad = self.LOADER.replace("return df", "always_bad()\nreturn df")
        ctx = self._setup(client, user, token, monkeypatch, content=bad, child_replies=[bad],
                          exec_outcomes={"always_bad": "Traceback: NameError: always_bad"})
        done = self._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "fail" and done["rounds"] == 3
        assert "proposalId" not in done and "changeId" not in done
        assert self._content(ctx) == bad.replace("{DATASET}", ctx["dataset_id"])
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert turns[-1]["error"] is True and "Not fixed after 3 attempts" in turns[-1]["text"]
        assert len(turns[-1]["content"][0]["lines"]) == 3

    def test_a_palette_dragged_versioned_node_is_solved_not_refused(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/119 hotfix (live defect): the canvas persists versioned ids; the
        # runner classified them passive and the per-node Solve answered
        # "not executable" on a user's real Data Loading code.
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content=self.LOADER, node_type=DL + "@1")
        events = self._solve_node(client, token, ctx)
        done = events[-1][1]
        assert done["verdict"] == "pass" and done["unchanged"] is True and done["rounds"] == 1
        assert len(ctx["payloads"]) == 1 and ctx["payloads"][0]["nodeType"] == DL + "@1"

    def test_a_roster_kind_the_legacy_tables_never_heard_of_is_verified(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/119 (DEC-076): a JS kind known only to the installed package —
        # the roster says executable/javascript, so it runs, on /execJs.
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content="return [1, 2, 3];",
                          node_type="curio.builtin/custom-js@1")
        events = self._solve_node(client, token, ctx)
        done = events[-1][1]
        assert done["verdict"] == "pass" and done["unchanged"] is True and done["rounds"] == 1
        assert ctx["endpoints"] == ["/execJs"] and ctx["payloads"][0]["nodeType"] == "curio.builtin/custom-js@1"

    def test_data_summary_is_verified_through_the_roster(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content=self.LOADER,
                          node_type="curio.builtin/data-summary@1")
        done = self._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "pass" and done["rounds"] == 1 and ctx["endpoints"] == ["/exec"]

    def test_a_node_with_no_code_is_not_executable_by_its_manifest(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/119 live premise: a Data Pool has no code; the browser does its
        # work. The roster says so; the runner never sees it.
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content="", node_type="curio.builtin/data-pool@1")
        events = self._solve_node(client, token, ctx)
        done = events[-1][1]
        assert done["verdict"] == "not-executable" and done["rounds"] == 0
        assert ctx["calls"] == [] and ctx["payloads"] == []
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert "no code the sandbox could run" in turns[-1]["text"]
        assert "through its own service" in turns[-1]["text"]

    def test_a_browser_rendered_node_has_its_DOCUMENT_validated_and_still_never_runs(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/118 (DEC-075): the per-node Solve accepted any kind and, for a
        # Vega node, reported a PASS on content the runner never sent — so it
        # was made to refuse the kind outright. dev/134: it neither runs it nor
        # refuses it. The document on the node is VALIDATED (dev/129's gate,
        # now reachable here), nothing is generated because the document is
        # already valid, nothing reaches the sandbox, and the content is
        # untouched.
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content='{"mark": "bar"}', node_type=VEGA)
        events = self._solve_node(client, token, ctx)
        done = events[-1][1]
        assert done["verdict"] == "not-executable" and done["rounds"] == 1
        assert ctx["calls"] == []  # nothing was generated: the document validates
        assert ctx["payloads"] == []  # and the sandbox was never asked to run it
        assert done["attempts"][0]["source"] == "current content"
        node = next(n for n in client.get(f"/api/projects/{ctx['pid']}", headers=_auth(token)).get_json()
                    ["spec"]["dataflow"]["nodes"] if n["id"] == "n1")
        assert node["content"] == '{"mark": "bar"}'  # untouched
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert turns[-1].get("error") is not True

    def test_an_invalid_document_on_the_node_is_corrected_by_the_per_node_solve(self, client, user_and_token, tmp_curio, monkeypatch):
        """dev/134: the point of routing a grammar kind into the loop — the
        owner's `e72c7080` held a Vega document with `'else'` inside an
        encoding condition, and the per-node Solve had no way to say so."""
        user, token = user_and_token
        invalid = ('{"mark": "bar", "encoding": {"color": {"field": "x", '
                   '"type": "nominal", "condition": {"test": "true", '
                   '"value": "red", "else": "blue"}}}}')
        fixed = '{"mark": "bar", "encoding": {"x": {"field": "x", "type": "nominal"}}}'
        ctx = self._setup(
            client, user, token, monkeypatch, content=invalid, node_type=VEGA,
            child_replies=[fixed],
        )
        events = self._solve_node(client, token, ctx)
        done = events[-1][1]
        kinds = [a.get("kind") for a in done["attempts"]]
        assert kinds[0] == "document-invalid"
        assert "'else' was unexpected" in done["attempts"][0]["detail"]
        # The correction was asked for with the validator's message as its error.
        assert ctx["calls"], "the loop asked for a corrected document"
        assert ctx["payloads"] == []  # never the sandbox: it is a document
        assert done["verdict"] == "not-executable"  # validated, not executed
        # A round failed, so every attempt, with the code it ran, stays in the chat.
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert [p for p in turns[-1].get("content") or [] if p.get("type") == "solveAttempts"], turns[-1]

    def test_an_empty_charts_document_that_validates_is_written_to_the_node(self, client, user_and_token, tmp_curio,
                                                                             monkeypatch):
        """A chart a person dropped, Solved from its own agent while it holds
        no spec: the document the builder writes validates, and is written
        into the node as code that passed is. Its card said "written" while
        nothing was, and the chart kept no spec at all."""
        user, token = user_and_token
        chart = '{"mark": "bar", "encoding": {"x": {"field": "x", "type": "nominal"}}}'
        ctx = self._setup(client, user, token, monkeypatch, content="", node_type=VEGA, child_replies=[chart])
        done = self._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "not-executable", done  # validated, not executed
        assert ctx["calls"], "the builder was asked for the document"
        assert ctx["payloads"] == []  # never the sandbox: it is a document
        assert json.loads(self._content(ctx) or "null") == json.loads(chart), self._content(ctx)
        assert done.get("written") is True, done
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert "was written to the node" in turns[-1]["text"], turns[-1]["text"]

    def test_a_corrected_document_lands_as_the_agents_change_with_its_undo(self, client, user_and_token, tmp_curio,
                                                                            monkeypatch):
        """A document on the node that does not validate, corrected by the
        per-node Solve: the corrected one lands over it as the agent's change,
        as corrected code does, and its Undo puts the invalid one back."""
        user, token = user_and_token
        invalid = ('{"mark": "bar", "encoding": {"color": {"field": "x", '
                   '"type": "nominal", "condition": {"test": "true", '
                   '"value": "red", "else": "blue"}}}}')
        fixed = '{"mark": "bar", "encoding": {"x": {"field": "x", "type": "nominal"}}}'
        ctx = self._setup(client, user, token, monkeypatch, content=invalid, node_type=VEGA, child_replies=[fixed])
        done = self._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "not-executable", done
        assert [a.get("kind") for a in done["attempts"]][0] == "document-invalid"
        assert json.loads(self._content(ctx)) == json.loads(fixed), self._content(ctx)
        assert done.get("changeId") and "proposalId" not in done, done
        r = client.post(
            f"/api/agents/projects/{ctx['pid']}/attachments/{done['changeAttachmentId']}/changes/{done['changeId']}/undo",
            headers=_auth(token),
        )
        assert r.status_code == 200, r.get_json()
        assert self._content(ctx) == invalid

    def test_preflight(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch, content=self.LOADER)
        base = f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve-node"
        assert client.post(base, json={}, headers=_auth(token)).status_code == 400
        assert client.post(base, json={"nodeId": "ghost"}, headers=_auth(token)).status_code == 404

    def test_solve_this_node_runs_carry_the_askers_session(self, client, user_and_token, tmp_curio, monkeypatch):
        """Each run of Solve this node carries the session of whoever asked,
        as Run node's do, the run of its correction among them."""
        user, token = user_and_token
        bad = 'import pandas as pd\ndataset_path = curio_data_path("{DATASET}")\ndf = pd.read_csv(dataset_path, sep="|||")\nbad_sep()\nreturn df'
        ctx = self._setup(client, user, token, monkeypatch, content=bad, child_replies=[self.LOADER],
                          exec_outcomes={"bad_sep": "Traceback: ParserError: bad separator"})
        done = self._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "pass" and done["rounds"] == 2, done
        assert len(ctx["payloads"]) == 2  # the current code, then its correction
        assert [payload.get("session_id") for payload in ctx["payloads"]] == [token, token]


class TestValidationKnowsTheAccount:
    """#485, #597: Solve validates a candidate on a thread of its own, where
    the request's user is gone. What Play gives a node must still reach the
    sandbox there: the ids it reads through ``curio_load_collection``, where the
    account's collection keeps its files, and the models the account added.

    The stubs below answer only for a call that knows the account, the way
    the Data Catalog and the Model Catalog do, so a lookup made without the
    user finds nothing, as it does on a real deployment."""

    MODEL = "model.curio.ddrnet23-slim@1"

    def _setup(self, client, user, token, monkeypatch, *, content):
        return TestSolveNode()._setup(client, user, token, monkeypatch, content=content)

    def _validated_payload(self, client, token, ctx):
        events = TestSolveNode()._solve_node(client, token, ctx)
        assert [k for k, _ in events][-1] == "done", events[-1]
        assert ctx["payloads"], "validation never reached the sandbox"
        return ctx["payloads"][0]

    def test_code_reading_only_a_collection_has_its_id_mapped(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        ctx = self._setup(client, user, token, monkeypatch,
                          content='photos = curio_load_collection("{DATASET}")\nreturn photos')
        payload = self._validated_payload(client, token, ctx)
        assert ctx["dataset_id"] in (payload.get("dataset_paths") or {}), (
            "a node that reads only curio_load_collection got no path for its id, so it fails "
            f"under Solve while Play runs it: {payload.get('dataset_paths')}"
        )

    def test_the_accounts_collection_is_handed_to_the_validation_thread(
        self, client, user_and_token, tmp_curio, tmp_path, monkeypatch
    ):
        """A collection of the account's Data Catalog is looked up as the
        account, under its key, before the attempt runs, and handed to the
        thread the attempt runs on, which looks nothing up itself
        (``grounding._session_collections``). The stub answers only a lookup
        made as the account, and notes one made while an attempt runs."""
        import threading
        from types import SimpleNamespace

        from utk_curio.backend.app.agents.domain import validation
        from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound
        from utk_curio.backend.app.discovery.service import DiscoveryService
        from utk_curio.backend.tests.test_datasets.test_editor_datasets import _a_collection

        user, token = user_and_token
        running = threading.local()
        on_an_attempt: list = []
        handed: list = []
        validate = validation.validate_candidate

        def _collection(service, dataset_id):
            if getattr(running, "attempt", False):
                on_an_attempt.append(dataset_id)
            if service.user is None or service.user_key != str(user.id):
                raise ResourceNotFound(f"no dataset {dataset_id!r} without the account")
            return {"collection": {"kind": "images"}}, SimpleNamespace(provider=SimpleNamespace(type="s3"))

        def _validating(*args, **kwargs):
            handed.append(kwargs.get("collections"))
            running.attempt = True
            try:
                return validate(*args, **kwargs)
            finally:
                running.attempt = False

        monkeypatch.setattr(DiscoveryService, "collection", _collection)
        monkeypatch.setattr(validation, "validate_candidate", _validating)
        collection = _a_collection(user, tmp_path)
        ctx = self._setup(client, user, token, monkeypatch,
                          content=f'photos = curio_load_collection("{collection}")\nreturn photos')
        payload = self._validated_payload(client, token, ctx)
        assert collection in (payload.get("collections") or {}), (
            "the collection did not reach the validation thread as the account's: "
            f"{payload.get('collections')}"
        )
        assert collection in (handed[0] or {}), f"the attempt was handed the collections {handed[0]}"
        assert on_an_attempt == [], f"an attempt looked collections up on its own thread: {on_an_attempt}"

    def test_a_model_the_account_added_resolves_on_the_validation_thread(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.packages import service as packages

        def _dirs(user_key, model_ids):
            # A model runs only from the store of the account it is resolved for.
            if user_key is None:
                return {}
            return {model_id: f"/models/{model_id}" for model_id in model_ids}

        monkeypatch.setattr(packages, "resolve_model_dirs", _dirs)
        user, token = user_and_token
        # A data-loading node must load a source to pass the grounding gate,
        # so this one reads the seeded dataset and names the model as well:
        # one the account added, as the gate holds a model to.
        ctx = self._setup(client, user, token, monkeypatch, content=(
            'import pandas as pd\n'
            f'model = curio_load_model("{self.MODEL}")\n'
            'df = pd.read_csv(curio_data_path("{DATASET}"))\n'
            'return df'
        ))
        packages.install_package_from_directory(ctx["ukey"], REPO / "packages" / self.MODEL)
        payload = self._validated_payload(client, token, ctx)
        assert self.MODEL in (payload.get("models") or {}), (
            f"the model was looked up without the account on the validation thread: {payload.get('models')}"
        )


class TestRunEgressBudget:
    """dev/115 F6 closed (2026-09-09): the run budget is sized for every
    external candidate row plus one redirect each, so the last row of a full
    card is checked instead of "refused — budget spent"."""

    def test_a_full_card_with_a_redirect_per_row_is_probed_to_the_last_row(self, monkeypatch):
        from utk_curio.backend.app.agents.domain import content
        from utk_curio.backend.app.agents.infrastructure import egress

        rows = content._CANDIDATES_MAX_ROWS_PER_LANE
        assert budgets.RUN_EGRESS_CALLS == rows * 2
        calls: list[str] = []

        def _request(method, url, **kw):
            calls.append(url)
            if url.endswith("/final"):
                return 200, {"Content-Type": "application/json"}, b'{"ok": true}', None
            return 302, {"Location": url + "/final"}, b"", url + "/final"

        monkeypatch.setattr(egress, "_default_request", _request)
        monkeypatch.setattr(egress, "check_url", lambda url, **kw: (True, ""))
        part = {"type": "datasetCandidates", "lanes": {"external": [
            {"name": f"row {i}", "url": f"https://data{i}.example.gov/api/v1"} for i in range(rows)
        ]}}
        loop_ctx: dict = {}
        packages_grounding._verify_candidate_parts([part], loop_ctx)
        statuses = [r["verification"]["status"] for r in part["lanes"]["external"]]
        assert statuses == ["verified"] * rows  # the last row too
        assert len(calls) == rows * 2 and loop_ctx["_egress_budget"].used == rows * 2
        # One more request would be the (2n+1)th: the bound still means something.
        assert loop_ctx["_egress_budget"].exhausted

    def test_a_probe_its_loops_budget_cut_off_is_asked_again_by_the_next_loop(self, tmp_curio, monkeypatch):
        """A Solve's loops share what their probes found (``_probe_cache``,
        ``_verified_urls``), each with a budget of its own
        (``VerifiedRounds._loop_grounding_ctx``). A probe its loop's budget
        cut off, here at its redirect's hop, found nothing of its URL: the
        next loop probes the URL again and gets its answer, which the loop
        after it reads without asking. The policy's refusal of a URL is kept,
        as what a probe that was made found is."""
        from utk_curio.backend.app.agents.application.solve import verified_loop
        from utk_curio.backend.app.agents.infrastructure import egress

        url = "https://files.example.org/api/v1/rows"
        refused = "https://refused.invalid/api/v1/rows"
        asked: list[str] = []
        checked: list[str] = []

        def _request(method, url, **kw):
            asked.append(url)
            if url.endswith("/final"):
                return 200, {"Content-Type": "application/json"}, b'{"ok": true}', None
            return 302, {"Location": url + "/final"}, b"", url + "/final"

        def _check(url, **kw):
            checked.append(url)
            return (False, "the policy refuses this host") if url.startswith(refused) else (True, "")

        monkeypatch.setattr(egress, "_default_request", _request)
        monkeypatch.setattr(egress, "check_url", _check)
        shared: dict = {"granted": [], "manifest": None}
        base = {"catalog_paths": {}, "catalog_ids": {}, "verified": {}, "secrets": {}, "texts": [],
                "models": {}, "keys": KEY}

        def _a_loop():
            loop_ctx = verified_loop.VerifiedRounds._loop_grounding_ctx(shared)
            ctx = packages_grounding._grounding_context(KEY, PID, loop_ctx, node_type=None, base=base)
            return loop_ctx["_egress_budget"], ctx

        # The first loop's earlier probes left it one request: the URL's
        # first hop spends it, and the redirect's hop is cut off.
        budget, first = _a_loop()
        budget.used = budget.limit - 1
        assert first.probe(refused)["status"] == "refused"
        cut = first.probe(url)
        assert asked == [url], asked
        assert cut["status"] == "refused" and budget.exhausted, cut
        budget, second = _a_loop()
        answer = second.probe(url)
        assert asked == [url, url, url + "/final"], asked
        assert answer["status"] == "verified" and budget.used == 2, answer
        assert second.probe(refused)["status"] == "refused"
        assert checked.count(refused) == 1, checked
        budget, third = _a_loop()
        assert third.probe(url)["status"] == "verified"
        assert asked == [url, url, url + "/final"] and budget.used == 0, asked
        assert shared["_verified_urls"][url]["status"] == "verified"

    def test_a_probe_whose_lookup_cannot_be_made_now_is_asked_again_by_the_next_loop(self, tmp_curio, monkeypatch):
        """A probe whose lookup of its URL's host this process cannot make
        now, out of open files, is refused in words that say so, marked
        ``notMadeNow``, and found nothing of its URL: no loop keeps it
        (``_probe_cache``), so the next loop probes the URL again and gets
        its answer, which the loop after it reads without asking."""
        import errno
        import os

        from utk_curio.backend.app.agents.application.solve import verified_loop
        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.app.common import egress_policy

        url = "https://files.example.org/api/v1/rows"
        asked: list[str] = []
        out_of_files = [True]

        def _lookup(host):
            if out_of_files[0]:
                raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))
            return ["93.184.216.34"]

        def _request(method, url, **kw):
            asked.append(url)
            return 200, {"Content-Type": "application/json"}, b'{"ok": true}', None

        monkeypatch.setattr(egress_policy, "_default_resolver", _lookup)
        monkeypatch.setattr(egress, "_default_request", _request)
        shared: dict = {"granted": [], "manifest": None}
        base = {"catalog_paths": {}, "catalog_ids": {}, "verified": {}, "secrets": {}, "texts": [],
                "models": {}, "keys": KEY}

        def _a_loop():
            loop_ctx = verified_loop.VerifiedRounds._loop_grounding_ctx(shared)
            ctx = packages_grounding._grounding_context(KEY, PID, loop_ctx, node_type=None, base=base)
            return loop_ctx["_egress_budget"], ctx

        _budget, first = _a_loop()
        refused = first.probe(url)
        assert refused["status"] == "refused" and refused.get("notMadeNow") is True, refused
        words = f"the host could not be looked up now: [Errno {errno.EMFILE}] {os.strerror(errno.EMFILE)}"
        assert refused["detail"] == words, refused
        assert asked == [] and url not in shared["_probe_cache"], shared["_probe_cache"]
        out_of_files[0] = False
        budget, second = _a_loop()
        answer = second.probe(url)
        assert answer["status"] == "verified" and "notMadeNow" not in answer, answer
        assert asked == [url] and budget.used == 1, asked
        budget, third = _a_loop()
        assert third.probe(url)["status"] == "verified"
        assert asked == [url] and budget.used == 0, asked

    def test_a_probe_whose_connection_cannot_be_made_now_is_asked_again_by_the_next_loop(
        self, tmp_curio, monkeypatch,
    ):
        """A probe whose connection to its URL this process cannot make now,
        its socket not made out of open files, as requests raises that
        failure, gets no answer, unreachable, marked ``notMadeNow``: no loop
        keeps it (``_probe_cache``), so the next loop probes the URL again
        and gets its answer, which the loop after it reads without asking."""
        import errno
        import os

        import requests

        from utk_curio.backend.app.agents.application.solve import verified_loop
        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.app.common import egress_policy

        url = "https://files.example.org/api/v1/rows"
        asked: list[str] = []
        out_of_files = [True]

        def _request(method, url, **kw):
            asked.append(url)
            if out_of_files[0]:
                try:
                    raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))
                except OSError as unmade:
                    raise requests.exceptions.ConnectionError(unmade)
            return 200, {"Content-Type": "application/json"}, b'{"ok": true}', None

        monkeypatch.setattr(egress_policy, "_default_resolver", lambda host: ["93.184.216.34"])
        monkeypatch.setattr(egress, "_default_request", _request)
        shared: dict = {"granted": [], "manifest": None}
        base = {"catalog_paths": {}, "catalog_ids": {}, "verified": {}, "secrets": {}, "texts": [],
                "models": {}, "keys": KEY}

        def _a_loop():
            loop_ctx = verified_loop.VerifiedRounds._loop_grounding_ctx(shared)
            ctx = packages_grounding._grounding_context(KEY, PID, loop_ctx, node_type=None, base=base)
            return loop_ctx["_egress_budget"], ctx

        _budget, first = _a_loop()
        unmade = first.probe(url)
        assert unmade["status"] == "unreachable" and unmade.get("notMadeNow") is True, unmade
        assert os.strerror(errno.EMFILE) in unmade["detail"], unmade
        assert asked == [url] and url not in shared["_probe_cache"], shared["_probe_cache"]
        out_of_files[0] = False
        budget, second = _a_loop()
        answer = second.probe(url)
        assert answer["status"] == "verified" and "notMadeNow" not in answer, answer
        assert asked == [url, url] and budget.used == 1, asked
        budget, third = _a_loop()
        assert third.probe(url)["status"] == "verified"
        assert asked == [url, url] and budget.used == 0, asked


class TestAttemptTrailCarriesTheCodeAndTheBound:
    """dev/127: the owner could see three truncated tracebacks and no code, and
    "not fixed after 3 attempts" read as a verdict on the code when it was a
    verdict on the round cap."""

    def test_a_failed_round_records_the_code_it_ran(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad_attempt",))
        events, outcome, inputs = _rounds(
            app, node, replies=["bad_attempt()", "bad_attempt2()", "bad_attempt3()"],
            exec_fn=exec_fn,
        )
        assert outcome["verdict"] == "fail"
        codes = [a.get("code") for a in outcome["attempts"]]
        assert codes and all(codes), "every failed attempt carries its code"
        assert codes[0] == "bad_attempt()"
        # And each attempt is distinguishable from the next.
        assert len({a["contentSha256"] for a in outcome["attempts"]}) == len(codes)

    def test_a_passing_round_keeps_no_code_copy(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        events, outcome, inputs = _rounds(app, node, replies=["good()"], exec_fn=_Exec())
        assert outcome["verdict"] == "pass"
        assert "code" not in outcome["attempts"][0]  # it IS the node's content
        assert outcome["stoppedBy"] == "passed"

    def test_the_round_cap_is_named_as_the_bound(self, app, tmp_curio):
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        events, outcome, inputs = _rounds(
            app, node, replies=["bad1()", "bad2()", "bad3()", "bad4()", "bad5()", "bad6()"],
            exec_fn=exec_fn,
        )
        assert outcome["verdict"] == "fail"
        assert outcome["stoppedBy"] == "rounds"

    def test_a_repeat_escalates_and_only_a_long_run_of_them_stops(self, app, tmp_curio, monkeypatch):
        # dev/129: a repeat no longer ends the loop (the owner asked for as many
        # retries as the budget affords) — it escalates, and stops only at the
        # hard count, so a stuck model cannot spend the whole budget on copies.
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "20")
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        events, outcome, inputs = _rounds(
            app, node, replies=["bad()"] * 20, exec_fn=exec_fn,
        )
        assert outcome["stoppedBy"] == "repeat"
        kinds = [a["kind"] for a in outcome["attempts"]]
        assert kinds.count("repeated-attempt") == budgets.MAX_REPEATED_ATTEMPTS_HARD
        assert len(exec_fn.calls) == 1  # a repeat is never run again
        # The correction gets louder rather than the loop getting shorter.
        escalated = [
            frame for frame in inputs
            if "change the APPROACH" in (frame.get("validationError") or "")
        ]
        assert escalated, "the repeat is named back to the model"

    def test_an_upstream_blocker_is_its_own_bound(self, app, tmp_curio):
        node_t = {"id": "t", "type": CA, "goal": "stats", "content": ""}
        spec = {"dataflow": {"nodes": [{"id": "a", "type": DL, "goal": "load", "content": ""}, node_t],
                             "edges": [{"id": "e1", "source": "a", "target": "t"}],
                             "name": "wf", "task": "t"}}
        events, outcome, inputs = _rounds(
            app, node_t, replies=["df = input_0[0]\nreturn df"], exec_fn=_Exec(), spec=spec,
        )
        assert outcome["stoppedBy"] == "blocker"

    def test_the_trail_line_keeps_the_exception_whole(self, app, tmp_curio):
        # The regression: 'round 2: execution-error — de'.
        traceback = (
            'Traceback (most recent call last):\n'
            '  File "/opt/conda/lib/python3.11/site-packages/pandas/core/generic.py", line 1776,'
            ' in _get_label_or_level_values\n    raise KeyError(key)\n'
            "KeyError: 'community_area'\n"
        )
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",), stderr=traceback)
        events, outcome, inputs = _rounds(
            app, node, replies=["bad()", "bad2()", "bad3()"], exec_fn=exec_fn,
        )
        line = next(l for l in outcome["roundsTrace"] if l.startswith("round 1"))
        assert "KeyError: 'community_area'" in line
        assert "generic.py:1776 in _get_label_or_level_values" in line


class TestRepairBudget:
    """dev/127: the loop stops when a BUDGET is spent, not at a hardcoded three
    attempts — the owner's failing batch finished in 25 s against a 300 s
    sandbox timeout and a 45-minute batch deadline."""

    def test_time_is_the_bound_and_the_attempt_cap_sits_above_it(self, monkeypatch):
        # dev/128 set ten attempts / fifteen minutes; dev/129 refined it at the
        # owner's instruction — "keep trying for at least 15 mins, with many
        # retries as possible" — so the cap sits ABOVE what a quarter hour
        # affords and the CLOCK is the normal stop.
        monkeypatch.delenv("CURIO_SOLVE_MAX_ATTEMPTS", raising=False)
        monkeypatch.delenv("CURIO_SOLVE_NODE_BUDGET", raising=False)
        assert budgets.solve_node_budget_s() == 15 * 60
        assert budgets.solve_max_attempts() == budgets.MAX_SOLVE_ATTEMPTS == 40
        assert budgets.solve_correction_rounds() == 39

    def test_the_env_is_read_and_garbage_falls_back(self, monkeypatch):
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "4")
        assert budgets.solve_max_attempts() == 4
        assert budgets.solve_correction_rounds() == 3
        for bad in ("", "   ", "zero", "-3", "0"):
            monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", bad)
            assert budgets.solve_max_attempts() == 40, bad
        monkeypatch.setenv("CURIO_SOLVE_NODE_BUDGET", "60")
        assert budgets.solve_node_budget_s() == 60
        monkeypatch.setenv("CURIO_SOLVE_NODE_BUDGET", "nope")
        assert budgets.solve_node_budget_s() == 15 * 60

    def test_it_keeps_trying_while_the_clock_allows(self, app, tmp_curio, monkeypatch):
        # dev/129: twelve distinct failing candidates, a cap of twelve, and a
        # clock inside the budget — every one of them is attempted, which the
        # old ten-attempt stop would have cut off at ten.
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "12")
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        replies = [f"bad{i}()" for i in range(1, 13)]  # each different: no repeat
        events, outcome, inputs = _rounds(app, node, replies=replies, exec_fn=exec_fn)
        assert outcome["verdict"] == "fail"
        assert outcome["rounds"] == 12
        assert outcome["stoppedBy"] == "rounds"
        assert len(outcome["attempts"]) == 12
        assert all(a.get("code") for a in outcome["attempts"])

    def test_the_wall_budget_stops_the_next_round_and_names_itself(
        self, app, tmp_curio, monkeypatch
    ):
        monkeypatch.delenv("CURIO_SOLVE_MAX_ATTEMPTS", raising=False)
        monkeypatch.setenv("CURIO_SOLVE_NODE_BUDGET", "100")
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        ticks = iter([0, 40, 80, 120, 160, 200, 240, 280, 320, 360, 400])  # 40 s/round

        events, outcome, inputs = _rounds(
            app, node, replies=[f"bad{i}()" for i in range(1, 9)], exec_fn=exec_fn,
            clock=lambda: next(ticks),
        )
        # Rounds at t=40 and t=80 start (under 100 s); the one at t=120 does not.
        assert outcome["rounds"] == 3
        assert outcome["stoppedBy"] == "budget"
        assert len(outcome["attempts"]) == 3, "a round in flight is always recorded"
        assert any("this node's time budget was spent (100s)" in line for line in outcome["roundsTrace"])

    def test_a_round_in_flight_is_never_cut_off(self, app, tmp_curio, monkeypatch):
        # The budget is checked at round BOUNDARIES: the clock jumping past it
        # mid-round must not lose the round's attempt.
        monkeypatch.delenv("CURIO_SOLVE_MAX_ATTEMPTS", raising=False)
        monkeypatch.setenv("CURIO_SOLVE_NODE_BUDGET", "10")
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        ticks = iter([0, 9999, 9999, 9999])
        events, outcome, inputs = _rounds(
            app, node, replies=["bad1()", "bad2()"], exec_fn=exec_fn,
            clock=lambda: next(ticks),
        )
        assert outcome["rounds"] == 1
        assert outcome["stoppedBy"] == "budget"
        assert outcome["attempts"][0]["code"] == "bad1()"

    def test_the_cap_bounds_a_reckless_env(self, app, tmp_curio, monkeypatch):
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "500")
        node = {"id": "n1", "type": CA, "goal": "stats", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        events, outcome, inputs = _rounds(
            app, node, replies=[f"bad{i}()" for i in range(1, 60)], exec_fn=exec_fn,
        )
        assert outcome["rounds"] == budgets.MAX_SOLVE_ATTEMPTS

    def test_a_node_never_outlives_its_session(self, client, user_and_token, tmp_curio, monkeypatch):
        # dev/131: Solve gives a node what is left of its session as its repair
        # budget, never the node's own fifteen minutes, so one node cannot
        # spend a session it shares. The suite's sessions have a budget no
        # runner spends (conftest.py); this one has thirty seconds.
        monkeypatch.delenv("CURIO_SOLVE_NODE_BUDGET", raising=False)
        monkeypatch.setenv("CURIO_SOLVE_SESSION_DEADLINE", "30")
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], with_stats=False)
        handed: list = []
        loop = rounds._verified_content_rounds

        def _recording(*args, **kwargs):
            handed.append(kwargs.get("node_budget_s"))
            return loop(*args, **kwargs)

        monkeypatch.setattr(rounds, "_verified_content_rounds", _recording)
        body = helper._solve(client, token, ctx)
        assert body["results"][ctx["load"]]["status"] == "solved"
        assert handed and all(isinstance(s, int) and 1 <= s <= 30 for s in handed), handed


class TestTheRemedyAsWritten:
    """A failure that waits on something the user gives ends with its remedy
    as written: a sentence that starts with a capital and keeps the host, API
    Settings, Solve and a saved key's name in their case. The per-node Solve's
    card and the batch's failure append it the same way, and neither holds a
    dash."""

    def _card(self, app, remedy):
        """The per-node Solve's card for a loader whose builder declined for a
        key, with *remedy* as the outcome's: its text and the done payload."""
        from utk_curio.backend.app.agents.application.solve import node_solve

        node = {"id": "n1", "type": DL, "goal": "fetch the NOAA data", "content": "return 1"}
        evidence = {"kind": "source-missing",
                    "detail": "the content builder declined: The NOAA API requires an API key."}
        if remedy is not None:
            evidence["remedy"] = remedy
        outcome = {"verdict": "fail", "rounds": 2, "attempts": [], "evidence": evidence,
                   "candidate": "The NOAA API requires an API key.", "stoppedBy": "decline"}
        done: dict = {}
        with app.test_request_context():
            text, card_kind, _parts = node_solve._conclude(
                KEY, PID, "att-1", None, _spec(node), node, node["goal"], True, {}, outcome, done,
            )
        assert card_kind == "error"
        return text, done

    def test_the_cards_remedy_keeps_its_case_and_holds_no_dash(self, app):
        text, done = self._card(app, {"kind": "connection-key", "host": "api.noaa.gov", "suggestedName": "noaa"})
        assert done["remedy"]["host"] == "api.noaa.gov"
        assert "api.noaa.gov" in text and "API Settings" in text and "Solve again" in text, text
        assert _sentence_with(text, "API Settings")[0].isupper(), text
        assert not _dashed(text), text
        text, _done = self._card(app, {"kind": "use-connection-key", "host": "api.noaa.gov", "name": "MyKey"})
        assert "MyKey" in text and "api.noaa.gov" in text and "Solve again" in text, text
        assert _sentence_with(text, "MyKey")[0].isupper(), text
        assert not _dashed(text), text
        # A decline that names no host asks for what it names, the same way.
        text, done = self._card(app, None)
        assert "remedy" not in done
        assert _sentence_with(text, "Solve again")[0].isupper(), text
        assert not _dashed(text), text

    def test_the_batch_appends_the_remedy_as_written(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, with_stats=False,
                            dl_replies=["No catalog dataset covers the tract heat data."])
        load = helper._solve(client, token, ctx)["results"][ctx["load"]]
        assert load["status"] == "failed" and "source-missing" in load["error"], load
        assert _sentence_with(load["error"], "Solve again")[0].isupper(), load["error"]
        assert not _dashed(load["error"]), load["error"]


class TestStatusWordsOnce:
    """A node that waits on its upstream, or that validation skips, says its
    status once. Its reason is written without the status, as every other
    pending reason is, because the strip's notice and the Solve card put the
    status before it."""

    def _card_line(self, client, token, ctx, title):
        """The Solve card's one line for the node titled *title*: each line
        names its node as its header on the canvas does."""
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        card = next(p for t in reversed(turns) for p in (t.get("content") or []) if p.get("type") == "card")
        [line] = [line for line in card["lines"] if line.startswith(f"{title} · ")]
        return line

    def _says_its_status_once(self, result, line, status):
        assert result["status"] == status, result
        assert not re.match(r"(?i)(pending|waiting|skipped)\b", result["reason"]), result["reason"]
        assert re.findall(r"\b(?:pending|waiting|skipped)\b", line) == [status], line

    def test_a_node_waiting_on_its_upstream_says_pending_once(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch,
                            dl_replies=["No catalog dataset covers the tract heat data."])
        stats = helper._solve(client, token, ctx)["results"][ctx["stats"]]
        self._says_its_status_once(stats, self._card_line(client, token, ctx, "Stats"), "pending")

    def test_a_node_validation_skips_says_skipped_once(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER])
        from utk_curio.backend.app.agents.domain import validation as _validation

        original = _validation.validate_candidate

        def _bounded(user_key, project_id, spec, node_id, candidate, **kw):
            if node_id == ctx["stats"]:
                return {"verdict": "fail", "evidence": {
                    "kind": "precondition",
                    "detail": "the upstream slice has 30 nodes (validation bound 25); run the dataflow manually",
                }}
            return original(user_key, project_id, spec, node_id, candidate, **kw)

        monkeypatch.setattr('utk_curio.backend.app.agents.domain.validation.validate_candidate', _bounded)
        stats = helper._solve(client, token, ctx)["results"][ctx["stats"]]
        self._says_its_status_once(stats, self._card_line(client, token, ctx, "Stats"), "skipped")


class TestOneLineAnswers:
    """The content builder may answer in one line instead of writing code: the
    Node Builder's content mode offers it, and so does each refusal a Solve
    round sends back. Solve reads that line before any gate or the sandbox on
    every node whose content is code. On a node that loads no data it is the
    node's outcome, which Solve gives as its answer; nothing runs and nothing
    is written."""

    def _join(self):
        loader = "import pandas as pd\nreturn pd.DataFrame({'GEOID': [17031010100]})"
        nodes = [
            {"id": "tracts", "type": DL, "goal": "Census tracts", "content": loader},
            {"id": "areas", "type": DL, "goal": "Community areas", "content": loader.replace("GEOID", "area_numbe")},
            {"id": "join", "type": CA, "goal": "join the tracts to the community areas", "content": ""},
        ]
        spec = {"dataflow": {"name": "wf", "task": "heat by area", "nodes": nodes, "edges": [
            {"id": "e1", "source": "tracts", "target": "join", "targetHandle": "in"},
            {"id": "e2", "source": "areas", "target": "join", "targetHandle": "in_1"},
        ]}}
        return spec, nodes[2]

    def test_a_join_answered_in_one_line_stops_after_one_round_with_no_sandbox_run(self, app, tmp_curio):
        spec, node = self._join()
        # The sandbox would refuse the line as Python, as a real one does.
        exec_fn = _Exec(fail_markers=("cannot be joined",), stderr="SyntaxError: invalid syntax")
        events, outcome, inputs = _rounds(app, node, replies=[JOIN_ANSWER] * 3, exec_fn=exec_fn, spec=spec)
        assert exec_fn.calls == []  # neither the line nor the slice above it ran
        assert outcome["verdict"] == "fail" and outcome["rounds"] == 1 and len(inputs) == 1, outcome
        assert outcome["stoppedBy"] == "answer"
        assert outcome["evidence"]["kind"] == "one-line-answer"
        assert JOIN_ANSWER in outcome["evidence"]["detail"]
        assert "remedy" not in outcome["evidence"]
        [attempt] = outcome["attempts"]
        assert attempt["kind"] == "one-line-answer" and attempt["verdict"] == "fail"
        assert attempt["code"] == JOIN_ANSWER and attempt["codeIsProse"] is True
        assert [kind for kind, _ in events] == ["generation_round", "round_verdict"]

    def test_solve_gives_the_answer_and_writes_nothing(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], ca_replies=[JOIN_ANSWER])
        body = helper._solve(client, token, ctx)
        assert body["results"][ctx["load"]]["status"] == "solved"
        stats = body["results"][ctx["stats"]]
        assert stats["status"] == "failed" and stats["rounds"] == 1 and stats["stoppedBy"] == "answer", stats
        assert JOIN_ANSWER in stats["error"], stats["error"]
        # It asks the user for nothing: no key, path or URL is missing.
        assert "a key, a path or a URL" not in stats["error"] and "remedy" not in stats
        assert len(ctx["exec_payloads"]) == 1  # the loader alone ran
        assert helper._node_content(ctx, ctx["stats"]) == ""

    def test_the_unverified_path_writes_no_one_line_answer_as_code(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], ca_replies=[JOIN_ANSWER])
        body = helper._solve(client, token, ctx, verify=False)
        assert body["results"][ctx["load"]] == {"status": "solved"}
        stats = body["results"][ctx["stats"]]
        assert stats["status"] == "failed" and JOIN_ANSWER in stats["error"], stats
        assert helper._node_content(ctx, ctx["stats"]) == ""
        assert ctx["exec_payloads"] == []  # nothing ran


class TestNoReviewOfAnAnswer:
    """A one-line answer, or a loader's decline, is the builder's line, not
    content: no path lands it in a node, as the agent's change or as a review
    someone could apply anyway. A row's Solve (validate-node) and a streamed
    Solve, run or unrun, report it instead."""

    DECLINE = "No catalog dataset covers the tract heat data."

    @staticmethod
    def _cards_holding(client, token, pid, words):
        """Every change and every review, in every chat of the project, that
        holds *words*."""
        cards = client.get(f"/api/agents/projects/{pid}/attachments", headers=_auth(token)).get_json()["attachments"]
        found = []
        for card in cards:
            r = client.get(f"/api/agents/projects/{pid}/attachments/{card['attachmentId']}/session",
                           headers=_auth(token))
            for turn in (r.get_json() or {}).get("turns") or []:
                found += [p for p in (turn.get("content") or [])
                          if p.get("type") in ("change", "proposal") and words in json.dumps(p)]
        return found

    @staticmethod
    def _streamed(client, token, ctx, **body):
        """A streamed Solve's final results, from its stream."""
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/stream",
                        json=body, headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        events = routes_solve.TestStreamedSolve()._sse_events(r)
        return next(p for kind, p in reversed(events) if kind == "done")["results"]

    def test_validate_lands_no_change_of_an_answer(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        h = TestSolveNode()
        ctx = h._setup(client, user, token, monkeypatch, content="", child_replies=[JOIN_ANSWER], node_type=CA)
        r = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/validate-node",
                        json={"nodeId": "n1"}, headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        done = routes_solve.TestStreamedSolve()._sse_events(r)[-1][1]
        assert done["verdict"] == "fail" and "proposalId" not in done and "changeId" not in done, done
        assert self._cards_holding(client, token, ctx["pid"], JOIN_ANSWER) == []
        # The answer is said in the node's chat instead, and nothing ran.
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        assert any(JOIN_ANSWER in (t.get("text") or "") for t in turns), [t.get("text") for t in turns]
        assert ctx["payloads"] == [] and h._content(ctx) == ""

    def test_a_streamed_solve_writes_no_answer(self, client, user_and_token, tmp_curio, monkeypatch):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], ca_replies=[JOIN_ANSWER])
        stats = self._streamed(client, token, ctx)[ctx["stats"]]
        assert stats["status"] == "failed" and JOIN_ANSWER in stats["error"] and "proposalId" not in stats, stats
        assert self._cards_holding(client, token, ctx["pid"], JOIN_ANSWER) == []
        assert helper._node_content(ctx, ctx["stats"]) == ""

    def test_a_streamed_solve_writes_no_loaders_decline(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, with_stats=False, dl_replies=[self.DECLINE])
        load = self._streamed(client, token, ctx)[ctx["load"]]
        assert load["status"] == "failed" and "source-missing" in load["error"] and "proposalId" not in load, load
        assert self._cards_holding(client, token, ctx["pid"], self.DECLINE) == []
        assert helper._node_content(ctx, ctx["load"]) == ""

    def test_an_unverified_streamed_solve_writes_no_answer(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], ca_replies=[JOIN_ANSWER])
        stats = self._streamed(client, token, ctx, verify=False)[ctx["stats"]]
        assert stats["status"] == "failed" and JOIN_ANSWER in stats["error"] and "proposalId" not in stats, stats
        assert self._cards_holding(client, token, ctx["pid"], JOIN_ANSWER) == []
        assert helper._node_content(ctx, ctx["stats"]) == ""
        assert ctx["exec_payloads"] == []  # nothing ran


class TestUnverifiedSolveValuesACallMakesUp:
    """Step 45 (#1264) on batch Solve's unverified path (``verify: false``),
    which writes content without running it: a round whose data-loading code
    adds a column of random numbers beside the catalog dataset it reads is
    refused before anything is written, the call named, as the verified loop
    refuses it (``TestVerifiedRounds``). A node that holds such code, the
    user's own, keeps it: Solve asks for nothing there."""

    #: The batch's loader with a column of random numbers, on its line 4.
    MADE_UP = TestVerifiedSolve.LOADER.replace("return df", 'df["noise"] = np.random.rand(len(df))\nreturn df')

    def test_a_round_that_adds_a_random_column_is_refused_by_name_and_writes_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[self.MADE_UP], with_stats=False)
        load = helper._solve(client, token, ctx, verify=False)["results"][ctx["load"]]
        assert load["status"] == "failed", load
        assert "np.random.rand (line 4)" in load["error"], load["error"]
        assert helper._node_content(ctx, ctx["load"]) == ""
        assert ctx["exec_payloads"] == []  # nothing ran

    def test_a_node_that_holds_random_code_keeps_it(self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.collaboration import dataflow_docs

        helper = TestVerifiedSolve()
        user, token = user_and_token
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], with_stats=False)
        held = self.MADE_UP.replace("{DATASET}", ctx["dataset_id"])
        # The user writes it on the canvas once the plan has landed.
        spec = dataflow_docs.live(ctx["ukey"], ctx["pid"])
        next(n for n in spec["dataflow"]["nodes"] if n["id"] == ctx["load"])["content"] = held
        dataflow_docs.write(ctx["ukey"], ctx["pid"], spec, dataflow_docs.person(ctx["ukey"], "edit"))
        load = helper._solve(client, token, ctx, verify=False)["results"][ctx["load"]]
        assert load["status"] == "skipped", load
        assert helper._node_content(ctx, ctx["load"]) == held
        assert ctx["dl_calls"] == [] and ctx["exec_payloads"] == []


class TestASolveNamesTheNodeAsItsCanvasDoes:
    """A Solve's turns name a node by its title, whole, as its header on the
    canvas does. Its goal cut at 60 characters cut a word: a plan's loader was
    "Load pedestrians", then a dash and the start of its intent, cut after
    "on". A node with no title is named by its goal, cut on a word, with an
    ellipsis where it was cut."""

    #: A goal longer than a name's 60 characters, whose 60th character falls
    #: inside "streets".
    GOAL = "load the pedestrians counted per hour on the four busiest streets downtown"
    #: That goal as the name of a node with no title.
    GOAL_NAME = "load the pedestrians counted per hour on the four busiest…"

    def test_a_rows_solve_names_the_loader_by_its_title_whole(self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        routes_proposals.TestNodeCreate()._write_builtin_package(_user_dir_key(user), templates=TEMPLATES)
        dataset_id = routes_turns.TestDatasetFinderTools()._seed_dataset(user, filename="heat.csv")
        body = {"name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
        pid = client.post("/api/projects", json=body, headers=_auth(token)).get_json()["id"]
        for coord in ("agent.curio.dataflow-builder@1", "agent.curio.node-builder@1"):
            client.post(f"/api/agents/projects/{pid}/install", json={"coord": coord}, headers=_auth(token))
        att = client.post(
            f"/api/agents/projects/{pid}/attachments",
            json={"coord": "agent.curio.dataflow-builder@1", "target": {"kind": "canvas"}},
            headers=_auth(token),
        ).get_json()["attachmentId"]
        # The plan saves the loader's goal as its title, a colon and its intent,
        # which names the dataset the loader reads, so the loader has a source
        # and gets its rounds: with none, its Dataset Finder is asked first, and
        # once it finds nothing, the rounds may read only a dataset tied to it.
        plan = {"goal": "pedestrians", "nodes": [
            {"ref": "load", "nodeType": DL, "title": "Load pedestrians",
             "intent": f"{self.GOAL} from {dataset_id}"}], "edges": []}
        loader = f'import pandas as pd\ndataset_path = curio_data_path("{dataset_id}")\ndf = pd.read_csv(dataset_path)\nreturn df'
        replies = ["Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```", loader]
        calls = []

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            if after_the_plan(messages):
                return PLAN_LANDED  # the plan landed: its result is answered
            calls.append(messages)
            return replies[min(len(calls) - 1, len(replies) - 1)]

        monkeypatch.setattr('utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn', _fake_run)
        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec",
            lambda endpoint, payload: {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}},
        )
        r = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run", json={"message": "plan"}, headers=_auth(token))
        assert [c["tool"] for c in r.get_json().get("changes") or []] == ["dataflow.plan.write"]
        r = client.post(f"/api/agents/projects/{pid}/attachments/{att}/validate-node",
                        json={"ref": "load"}, headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        done = routes_solve.TestStreamedSolve()._sse_events(r)[-1][1]
        assert done["verdict"] == "pass", done
        turns = client.get(f"/api/agents/projects/{pid}/attachments/{att}/session", headers=_auth(token)).get_json()["turns"]
        solved = next(t for t in reversed(turns) if (t.get("text") or "").startswith("Solved"))
        assert solved["text"].startswith("Solved 'Load pedestrians': PASS after 1 round:"), solved["text"]
        summaries = [p.get("summary") for p in solved.get("content") or [] if p.get("type") == "delegation"]
        assert summaries == ["Solve 'Load pedestrians': pass (1 round)"], summaries

    def _verified_turn(self, client, user, token, monkeypatch, **node) -> str:
        """The turn Solve this node ends with on a node whose code passes as it is."""
        helper = TestSolveNode()
        ctx = helper._setup(client, user, token, monkeypatch, content=helper.LOADER, **node)
        done = helper._solve_node(client, token, ctx)[-1][1]
        assert done["verdict"] == "pass" and done["unchanged"] is True, done
        turns = client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/session",
                           headers=_auth(token)).get_json()["turns"]
        return turns[-1]["text"]

    def test_solve_this_node_names_a_titled_node_by_its_title_whole(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        text = self._verified_turn(client, user, token, monkeypatch, goal=self.GOAL, title="Load pedestrians")
        assert text.startswith("Verified 'Load pedestrians': its current code ran successfully"), text

    def test_a_node_with_no_title_is_named_by_its_templates_label(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        # As its header on the canvas names it, never by its goal.
        user, token = user_and_token
        text = self._verified_turn(client, user, token, monkeypatch, goal=self.GOAL)
        assert text.startswith("Verified 'Data Loading': its current code ran successfully"), text

    def test_the_name_never_cuts_a_word(self):
        from utk_curio.backend.app.agents.application.solve import node_solve

        def name(node):
            return node_solve.solve_label(node, templates={})

        assert name({"id": "n1", "title": " Load pedestrians ", "goal": self.GOAL}) == "Load pedestrians"
        # A node with no title or type, its goal cut on a word.
        assert name({"id": "n1", "goal": self.GOAL}) == self.GOAL_NAME
        assert name({"id": "n1", "goal": "load the heat data"}) == "load the heat data"
        # A first word longer than the bound stands whole.
        word = "x" * 70
        assert name({"id": "n1", "goal": f"{word} and more"}) == f"{word}…"
        assert name({"id": "n1", "goal": word}) == word
        assert name({"id": "n1"}) == "n1"
