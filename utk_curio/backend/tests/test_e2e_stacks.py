"""The kinds of e2e stack and the tests each runs (test_frontend/stacks.py).

A test that needs something of its stack says so with a marker, and a run
deselects it where its stack cannot run it: never a skip. These check the -m
rule each kind adds, against pytest's own reading of it, the reasons a run
records for what it leaves out, the session's check of the stack, the setup's
last check, what the collection refuses and the old guards that now fail, on
stand-ins for pytest's items and config. test_e2e_runner_split.py checks, on
the real suite, the record a run writes and the listing of a filtered run.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from _pytest.mark.expression import Expression

from utk_curio.backend.tests.test_frontend import fixtures, stacks
from utk_curio.backend.tests.test_frontend.utils import auth as auth_utils
from utk_curio.backend.tests.test_frontend.utils import environment as environment_utils

#: The e2e suite's folder: the plugin judges the tests under it and none elsewhere.
E2E = Path(__file__).resolve().parent / "test_frontend"

#: Every marker the rules name.
MARKERS = ("accounts", "no_accounts", "no_project", "needs_parallel", "stress", "tour", "gallery")

#: The opt-in suites, all on.
OPTED_IN = {variable: "1" for variable in stacks.OPT_IN.values()}

#: What a stack with accounts, the projects page and guest sign-in answers.
FULL = {"curio_no_auth": False, "curio_no_project": False, "skip_project_page": False,
        "allow_guest_login": True}


def _selects(expression: str, markers: set[str]) -> bool:
    """Whether pytest's -m *expression* selects a test that carries *markers*."""
    return Expression.compile(expression).evaluate(lambda name, **_: name in markers)


def _item(*marks, nodeid="tests/test_frontend/test_x.py::test_y[chromium]", path=None):
    """A collected item, in the file at *path*, that carries *marks*, each ``(name, *args)``."""
    marks = [SimpleNamespace(name=name, args=tuple(args)) for name, *args in marks]
    return SimpleNamespace(nodeid=nodeid, path=path, iter_markers=lambda: iter(marks),
                           get_closest_marker=lambda name: next((m for m in marks if m.name == name), None))


def _config(*registered, **options):
    """A config whose markers are *registered* and whose options are *options*."""
    lines = [f"{name}: what it needs" for name in registered]
    return SimpleNamespace(getini=lambda key: lines if key == "markers" else [],
                           option=SimpleNamespace(**options))


def test_the_kind_comes_from_curio_e2e_stack_and_an_unknown_one_is_refused():
    assert stacks.kind({}) == ""
    assert stacks.kind({"CURIO_E2E_STACK": " isolated "}) == "isolated"
    assert stacks.kind({"CURIO_E2E_STACK": "no-project"}) == "no-project"
    with pytest.raises(pytest.UsageError, match="'gpu' is no kind of stack"):
        stacks.kind({"CURIO_E2E_STACK": "gpu"})


def test_each_kind_adds_a_fixed_rule_to_the_callers_m():
    opt_ins = "not stress and not tour and not gallery"
    assert stacks.rule("", {}) == f"not no_accounts and not no_project and {opt_ins}"
    assert stacks.rule("isolated", {}) == f"not accounts and not needs_parallel and not no_project and {opt_ins}"
    assert stacks.rule("no-project", {}) == (
        f"no_project and not accounts and not no_accounts and not needs_parallel and {opt_ins}")
    assert stacks.rule("", {"CURIO_STRESS": "1", "CURIO_TOUR": "yes"}) == (
        "not no_accounts and not no_project and not tour and not gallery")
    assert stacks.compose("slow or fast", "", {}) == f"(slow or fast) and {stacks.rule('', {})}"
    assert stacks.compose("", "isolated", {}) == stacks.rule("isolated", {})


@pytest.mark.parametrize("environ", [{}, OPTED_IN], ids=["no-opt-in", "every-opt-in"])
@pytest.mark.parametrize("stack", stacks.KINDS)
def test_the_rule_leaves_out_exactly_the_tests_the_record_and_the_setup_give_a_reason_for(stack, environ):
    """For every set of markers: pytest's reading of the rule, the reasons a
    run records (left_out_by) and the setup's check (why_not_here) agree."""
    in_parallel = {**environ, "CURIO_E2E_SHARDS": "2"}
    for bits in range(1 << len(MARKERS)):
        markers = {name for k, name in enumerate(MARKERS) if bits >> k & 1}
        selected = _selects(stacks.rule(stack, environ), markers)
        assert selected == (not stacks.left_out_by(markers, stack, environ)), (stack, markers)
        assert selected == (stacks.why_not_here(markers, stack, in_parallel) is None), (stack, markers)


def test_each_kind_runs_what_its_stack_can():
    assert _selects(stacks.rule("", {}), {"accounts"})
    assert _selects(stacks.rule("", {}), {"needs_parallel"})
    assert not _selects(stacks.rule("", {}), {"no_accounts"})
    assert _selects(stacks.rule("isolated", {}), {"no_accounts"})
    assert _selects(stacks.rule("isolated", {}), set())
    assert not _selects(stacks.rule("isolated", {}), {"accounts"})
    assert _selects(stacks.rule("no-project", {}), {"no_project"})
    assert not _selects(stacks.rule("no-project", {}), set())
    assert not _selects(stacks.rule("", {}), {"stress"})
    assert _selects(stacks.rule("", {"CURIO_STRESS": "1"}), {"stress"})


def test_the_reasons_name_each_marker_and_what_a_kind_runs_alone():
    assert stacks.left_out_by({"accounts", "stress"}, "isolated", {}) == ["marker accounts", "marker stress"]
    assert stacks.left_out_by(set(), "no-project", {}) == ["marker not no_project"]
    assert stacks.left_out_by({"stress"}, "", {"CURIO_STRESS": "1"}) == []


def test_a_needs_parallel_test_fails_its_setup_in_a_run_of_one_shard():
    assert "this run has one shard" in stacks.why_not_here({"needs_parallel"}, "", {})
    assert stacks.why_not_here({"needs_parallel"}, "", {"PYTEST_XDIST_WORKER_COUNT": "2"}) is None


def test_a_test_its_stack_cannot_run_fails_its_setup_should_it_run(monkeypatch):
    monkeypatch.setattr(stacks, "is_e2e", lambda item: True)
    item = _item(("accounts",))
    with pytest.raises(pytest.fail.Exception, match=r"it is marked accounts, which a stack of this kind "
                                                    r"\(CURIO_E2E_STACK=isolated\) cannot run"):
        stacks.Selection("isolated", {}, {}).pytest_runtest_setup(item)
    stacks.Selection("", {}, {}).pytest_runtest_setup(item)


def test_the_plugin_judges_only_the_tests_under_test_frontend():
    """The e2e conftest loads in the unit suite's session too: a test of
    another folder, even one marked for a stack it is not on, is no test the
    plugin may fail."""
    inside = _item(("accounts",), path=E2E / "test_x_e2e.py")
    outside = _item(("accounts",), path=Path(__file__))
    assert stacks.is_e2e(inside)
    assert not stacks.is_e2e(outside)
    with pytest.raises(pytest.fail.Exception, match="it is marked accounts"):
        stacks.Selection("isolated", {}, {}).pytest_runtest_setup(inside)
    stacks.Selection("isolated", {}, {}).pytest_runtest_setup(outside)


def test_the_session_checks_the_stack_is_the_kind_the_run_declares():
    assert stacks.stack_problem(FULL, "") is None
    assert stacks.stack_problem({**FULL, "curio_no_auth": True, "allow_guest_login": False}, "isolated") is None
    assert stacks.stack_problem({**FULL, "curio_no_project": True}, "no-project") is None
    assert "set CURIO_E2E_STACK=isolated" in stacks.stack_problem({**FULL, "curio_no_auth": True}, "")
    assert "unset CURIO_E2E_STACK" in stacks.stack_problem(FULL, "isolated")
    assert "set CURIO_E2E_STACK=no-project" in stacks.stack_problem({**FULL, "skip_project_page": True}, "")
    assert "start it with --no-project" in stacks.stack_problem(FULL, "no-project")
    assert "http://127.0.0.1:5002 did not answer" in stacks.stack_problem(None, "", "http://127.0.0.1:5002")


def test_a_stack_with_accounts_must_let_guests_sign_in():
    """The share-link and visitor tests sign in as guests. Without accounts
    every visitor is the shared guest, so only a stack with accounts needs it."""
    no_guests = {**FULL, "allow_guest_login": False}
    assert "ALLOW_GUEST_LOGIN=1" in stacks.stack_problem(no_guests, "")
    both = stacks.stack_problem({**no_guests, "curio_no_auth": True}, "")
    assert "set CURIO_E2E_STACK=isolated" in both and "ALLOW_GUEST_LOGIN" not in both


def test_the_session_fails_a_stack_that_is_not_the_kind_it_declares_and_passes_the_right_one(monkeypatch):
    """curio_servers checks the stack once its servers answer (fixtures.py): a
    wrong stack fails with the problem's text, which every test then shows."""
    url = "http://127.0.0.1:5002"
    monkeypatch.setenv(stacks.STACK, "isolated")
    monkeypatch.setattr(stacks, "public_config", lambda backend_url: FULL)
    problem = stacks.stack_problem(FULL, "isolated", url)
    assert problem
    with pytest.raises(pytest.fail.Exception,
                       match=re.escape(f"The e2e stack at {url} is not the kind this run declares: {problem}.")):
        fixtures._check_the_stack(url)
    monkeypatch.setattr(stacks, "public_config", lambda backend_url: {**FULL, "curio_no_auth": True})
    assert fixtures._check_the_stack(url) is None


class _Answer:
    """What ``urlopen`` gives for a 200 answer whose body is *body*."""

    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def getcode(self):
        return 200

    def read(self):
        return self.body


def test_the_public_config_is_asked_again_when_a_request_drops(monkeypatch):
    asked, slept = [], []

    def answers_the_third_time(request, timeout):
        asked.append(request.full_url)
        if len(asked) < 3:
            raise stacks.URLError("connection reset")
        return _Answer(b'{"curio_no_auth": false}')

    def never_answers(request, timeout):
        asked.append(request.full_url)
        raise OSError("connection refused")

    monkeypatch.setattr(stacks.time, "sleep", slept.append)
    monkeypatch.setattr(stacks, "urlopen", answers_the_third_time)
    assert stacks.public_config("http://backend") == {"curio_no_auth": False}
    assert asked == ["http://backend/api/config/public"] * 3
    # Two attempts followed another, each after a wait of 2 s.
    assert slept == [2, 2]
    asked.clear()
    slept.clear()
    monkeypatch.setattr(stacks, "urlopen", never_answers)
    assert stacks.public_config("http://backend", attempts=2) is None
    assert len(asked) == 2
    assert slept == [2]


@pytest.mark.parametrize("body", [b"[]", b'"ok"', b"3", b"null", b""],
                         ids=["array", "string", "number", "null", "empty"])
def test_a_body_that_is_no_json_object_is_no_answer_and_is_asked_again(monkeypatch, body):
    """A 200 whose body is no JSON object (a proxy's ``[]`` or a string, a
    number, ``null`` or an empty body) is no config: it is asked again, and
    ends as None, so the stack check says the stack did not answer, instead of
    raising on it or naming a wrong cause."""
    asked, slept = [], []

    def answers_with_it(request, timeout):
        asked.append(request.full_url)
        return _Answer(body)

    monkeypatch.setattr(stacks.time, "sleep", slept.append)
    monkeypatch.setattr(stacks, "urlopen", answers_with_it)
    config = stacks.public_config("http://backend")
    assert config is None
    assert len(asked) == 3 and slept == [2, 2]
    assert "did not answer" in stacks.stack_problem(config, "")


def test_an_object_after_a_body_that_is_no_object_is_the_answer(monkeypatch):
    bodies = [b"[]", b'{"curio_no_auth": true}']
    slept = []
    monkeypatch.setattr(stacks.time, "sleep", slept.append)
    monkeypatch.setattr(stacks, "urlopen", lambda request, timeout: _Answer(bodies.pop(0)))
    assert stacks.public_config("http://backend") == {"curio_no_auth": True}
    assert bodies == [] and slept == [2]


def test_a_picked_recording_runs_unless_its_variable_names_others():
    item = _item(("picked", "CURIO_STRESS_SESSIONS", "s2"))
    assert not stacks.not_picked(item, {})
    assert not stacks.not_picked(item, {"CURIO_STRESS_SESSIONS": "s1, s2"})
    assert stacks.not_picked(item, {"CURIO_STRESS_SESSIONS": "s1"})
    assert not stacks.not_picked(_item(("stress",)), {"CURIO_STRESS_SESSIONS": "s1"})


def test_the_collection_refuses_a_test_no_stack_runs_a_misspelled_marker_and_a_misspelled_pick():
    config = _config("accounts", "no_accounts", "stress", "picked(variable, name)")
    with pytest.raises(pytest.UsageError, match="both accounts and no_accounts"):
        stacks.Selection("", {}, {})._refuse(config, [_item(("accounts",), ("no_accounts",))])
    with pytest.raises(pytest.UsageError, match="carries acounts, which no plugin registers"):
        stacks.Selection("", {}, {})._refuse(config, [_item(("acounts",))])
    with pytest.raises(pytest.UsageError, match="CURIO_STRESS_SESSIONS names s9, which no test"):
        stacks.Selection("", {}, {"CURIO_STRESS_SESSIONS": "s1,s9"})._refuse(
            config, [_item(("picked", "CURIO_STRESS_SESSIONS", "s1"))])
    stacks.Selection("", {}, {"CURIO_STRESS_SESSIONS": "s1"})._refuse(
        config, [_item(("picked", "CURIO_STRESS_SESSIONS", "s1"), ("stress",)), _item(("accounts",))])


def test_a_run_records_every_reason_it_left_a_test_out(monkeypatch):
    monkeypatch.setattr(stacks.runner_split, "item_needs_webgpu", lambda item: False)
    config = _config(videos=False, examples=True, live_eval=False)
    on_gpu = stacks.Selection("", {"only_workflows": lambda item: "vega" in item.nodeid},
                              {"CURIO_E2E_RUNNER": "utk", "CURIO_STRESS_SESSIONS": "s1"})
    item = _item(("video",), ("stress",), ("picked", "CURIO_STRESS_SESSIONS", "s2"),
                 nodeid="tests/test_frontend/test_x.py::test_y[vega.json-chromium]")
    assert on_gpu.reasons(config, item) == ["video", "only_workflows", "picked", "marker stress", "runner desktop"]
    assert on_gpu.reasons(config, _item(("examples",))) == ["runner desktop"]
    on_a_part = stacks.Selection("", {}, {"CURIO_E2E_RUNNER": "desktop", "CURIO_E2E_PART": "3/14"})
    assert on_a_part.reasons(config, _item()) == ["part"]
    assert stacks.Selection("", {}, {}).reasons(config, _item()) == ["other"]


@pytest.mark.parametrize("runner, webgpu, reasons", [
    ("utk", False, ["runner desktop"]),
    ("desktop", True, ["runner utk"]),
    ("utk", True, ["other"]),
    ("desktop", False, ["other"]),
], ids=["utk-without-webgpu", "desktop-with-webgpu", "utk-with-webgpu", "desktop-without-webgpu"])
def test_a_run_records_the_other_runner_as_why_it_left_a_test_out(monkeypatch, runner, webgpu, reasons):
    """A run on one runner leaves out the tests of the other, in both
    directions; a test that belongs on its runner has no runner reason."""
    monkeypatch.setattr(stacks.runner_split, "item_needs_webgpu", lambda item: webgpu)
    config = _config(videos=False, examples=True, live_eval=False)
    selection = stacks.Selection("", {}, {"CURIO_E2E_RUNNER": runner})
    assert selection.reasons(config, _item()) == reasons


def test_the_record_is_written_beside_the_junit_by_one_process(tmp_path):
    config = SimpleNamespace(option=SimpleNamespace(xmlpath=str(tmp_path / "ci-report" / "e2e.run2.xml")))
    stacks.Selection("isolated", {}, {"PYTEST_XDIST_WORKER": "gw1"})._write(config, {"t::a": ["other"]})
    stacks.Selection("", {}, {})._write(SimpleNamespace(option=SimpleNamespace(xmlpath=None)), {"t::a": ["other"]})
    assert not (tmp_path / "ci-report").exists()
    stacks.Selection("isolated", {}, {"PYTEST_XDIST_WORKER": "gw0", "CURIO_E2E_PART": "2/3"})._write(
        config, {"t::b": ["marker accounts"], "t::a": ["other"]})
    record = json.loads((tmp_path / "ci-report" / "e2e.run2.deselected.json").read_text(encoding="utf-8"))
    assert record == {"stack": "isolated", "runner": None, "part": "2/3",
                      "deselected": {"t::a": ["other"], "t::b": ["marker accounts"]}}
    assert list(record["deselected"]) == ["t::a", "t::b"]


def test_register_adds_the_markers_and_the_rule_and_installs_the_plugin(monkeypatch):
    monkeypatch.setenv(stacks.STACK, "isolated")
    for variable in stacks.OPT_IN.values():
        monkeypatch.delenv(variable, raising=False)
    lines, plugins = [], {}
    config = SimpleNamespace(option=SimpleNamespace(markexpr="not slow"),
                             addinivalue_line=lambda key, line: lines.append((key, line)),
                             pluginmanager=SimpleNamespace(register=lambda plugin, name: plugins.update({name: plugin})))
    stacks.register(config, not_applicable={"only_workflows": bool})
    assert config.option.markexpr == f"(not slow) and {stacks.rule('isolated', {})}"
    assert [key for key, _ in lines] == ["markers"] * len(stacks.MARKERS)
    assert [line.split(":", 1)[0] for _, line in lines] == list(stacks.MARKERS)
    selection = plugins["curio-e2e-stacks"]
    assert (selection.stack, list(selection.not_applicable)) == ("isolated", ["only_workflows"])


@pytest.mark.parametrize("guard, instead", [
    ("require_user_auth", "mark the test pytest.mark.accounts"),
    ("require_project_page", "delete the call"),
    ("require_no_project_mode", "mark the test pytest.mark.no_project"),
])
def test_a_guard_that_used_to_skip_fails_and_says_what_to_do_instead(guard, instead):
    """A module written before the markers still imports and calls its guard:
    the test fails, naming the marker to use or the call to delete."""
    with pytest.raises(pytest.fail.Exception, match=re.escape(f"{guard}() no longer skips a test: {instead}")):
        getattr(environment_utils, guard)()


def test_signing_up_fails_on_a_stack_without_accounts_and_goes_on_to_the_form_with_them(monkeypatch):
    """signup_e2e_user asks auth.py's own auth_enabled_env, where a patch goes."""
    page = mock.MagicMock()
    monkeypatch.setattr(auth_utils, "auth_enabled_env", lambda: False)
    with pytest.raises(pytest.fail.Exception,
                       match=r"signup_e2e_user signs up through the form.*pytest\.mark\.accounts"):
        auth_utils.signup_e2e_user(page, "http://frontend", name="Ada", username="ada")
    assert page.mock_calls == []
    monkeypatch.setattr(auth_utils, "auth_enabled_env", lambda: True)
    auth_utils.signup_e2e_user(page, "http://frontend", name="Ada", username="ada")
    page.goto.assert_called_once_with("http://frontend/auth/signup")
