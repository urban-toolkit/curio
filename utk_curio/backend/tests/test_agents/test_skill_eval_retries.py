"""The skill evaluations' worker asks again only when a model's server failed.

``agent_eval.py skills`` runs each test case on a worker
(``skill_eval_worker``) whose seams wrap the backend's functions in place,
and the run route answers 502 for every turn that failed. The worker read
every 502 as the model's server failing it, and ran the case again after 15 s
and 45 s: when a seam stopped taking what its function takes (the executor's
``made_again``), every case failed three times, a minute apart, with a
TypeError that read as a lost connection. Now a run, and a grade, are asked
again only when what the run's own model call raised says its server failed
it in a way a later try may not meet; Curio's own error shows at once. An
error of the HTTP library says so by its kind, raised bare or as the cause
of the SDK's own connection error: one that says Curio's own request was
wrong, its base URL's scheme or the request itself, is Curio's error. It
says so too when the call sent a key, as every real evaluation's does: what
such a call raises is scrubbed of the key, which takes off the error it was
raised from, words and all, and the kinds of those errors are kept on it.
Python's own errors for a lost connection are read by their class, and in
the kinds a keyed call keeps by module and name, so another library's error
named as one of them, as requests' ``ConnectionError`` and urllib3's
``TimeoutError`` are, is not read as one.
And each seam takes the parameters of the function it wraps, which a test
here checks for every one, so the next change to a function cannot break its
seam quietly.

Each run is the worker's own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider (``testing_provider``), but for the
calls that send a key: those go through ``providers.run_chat_turn`` and its
stream to the OpenAI SDK itself, on a transport that fails every request,
but for an error that is not the HTTP library's, which the SDK lets through
as it was raised: the call itself raises that one.
New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import inspect
import json
import random
import string
import types

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests.test_agents import test_plan_scenario_routes as scenario_routes
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import (  # noqa: F401 - scripted is a fixture
    MESSAGE,
    PLAN_TOOL,
    _grade,
    _taken_off_after,
    _task,
    _worker,
    scripted,
)

#: The modules whose functions a worker's seams take the place of.
SEAM_MODULES = (
    "utk_curio.backend.app.agents.application.skill_runs",
    "utk_curio.backend.app.agents.application.tool_rounds",
    "utk_curio.backend.app.agents.application.proposals.plans",
    "utk_curio.backend.app.agents.application.turns.delegates",
    "utk_curio.backend.app.agents.application.turns.prompts",
    "utk_curio.backend.app.agents.application.turns.titles",
    "utk_curio.backend.app.agents.infrastructure.providers",
)
#: What a seam that no longer takes its function's parameters raised, as the
#: one that broke every case did.
BROKEN_SEAM = "_execute() got an unexpected keyword argument 'made_again'"
#: Where a model's server is asked, in an error's words.
URL = "http://127.0.0.1/v1/chat/completions"


def _functions() -> dict:
    """Every function of the seams' modules now, by its module and name."""
    import importlib

    found = {}
    for name in SEAM_MODULES:
        module = importlib.import_module(name)
        for attribute, value in vars(module).items():
            if inspect.isfunction(value):
                found[module.__name__, attribute] = value
    return found


def _parameters(function) -> list:
    """What *function* takes: each parameter's name, kind and default."""
    return [(p.name, p.kind.name, p.default) for p in inspect.signature(function).parameters.values()]


def test_each_seam_takes_the_parameters_of_the_function_it_wraps(monkeypatch):
    """The worker installs its seams over the backend's own functions. Each
    takes what its function takes, by the same names, kinds and defaults, so
    a call the backend makes reaches the seam as it would the function, and
    the worker names each function it wraps (``SEAMS``), none more, none
    left out."""
    from utk_curio.tools import skill_eval_worker

    _taken_off_after(monkeypatch)
    before = _functions()
    skill_eval_worker._Seams().install()
    after = _functions()
    wrapped = {key: function for key, function in before.items() if after.get(key) is not function}
    assert wrapped, "the worker's seams wrapped no function"
    differ = []
    for (module, name), function in sorted(wrapped.items()):
        seam = after[module, name]
        assert (function.__module__, function.__qualname__) == (module, name), (
            f"{module}.{name} was wrapped already before the seams were installed")
        if _parameters(seam) != _parameters(function):
            differ.append(f"{module}.{name}: the seam takes {inspect.signature(seam)}, "
                          f"the function {inspect.signature(function)}")
    assert not differ, "\n".join(differ)
    named = {(module.__name__, name) for module, name in getattr(skill_eval_worker, "SEAMS", ())}
    assert named == set(wrapped), (
        f"the worker's SEAMS name {sorted(named)}, its seams wrap {sorted(wrapped)}")


class _Answered(Exception):
    """What an SDK raises for an answer of *status* from a model's server."""

    def __init__(self, status: int):
        super().__init__(f"the server answered {status}")
        self.status_code = status


def test_a_run_is_tried_again_only_when_its_model_call_says_its_server_failed():
    """The run route answers 502 for every turn that failed. The run is tried
    again when the run's own last model call raised for its server's failure
    (a 5xx, a 408 or a 429 it answered, a connection lost, refused or timed
    out), and never for Curio's own error, a call that answered, a request
    the server refused, a server that stopped sending, a call Stop or the
    clock ended, or a run Curio failed itself (500). The SDKs are built on
    httpx2, the HTTP library the image installs, whose errors they raise."""
    import httpx2
    import openai

    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.tools import skill_eval_worker

    decides_by = inspect.signature(skill_eval_worker._transient)
    assert list(decides_by.parameters) == ["status", "error", "failure"], (
        f"the worker decides a new try by {decides_by}, not by what the run's own model call raised")
    said = "the run answered 502: agent run failed: the model's call failed"
    request = httpx2.Request("POST", URL)
    retried = [
        ("a connection lost", 502, openai.APIConnectionError(request=request)),
        ("a request that timed out", 502, openai.APITimeoutError(request=request)),
        ("a read its HTTP library timed out", 502, httpx2.ReadTimeout("timed out", request=request)),
        ("a connection reset", 502, ConnectionResetError("reset by peer")),
        ("a reply its server ended before the model finished", 502, providers.ReplyCutShort("cut short")),
        ("a 500 its server answered", 502, _Answered(500)),
        ("a 503 its server answered", 502, _Answered(503)),
        ("a 429 its server answered", 502, _Answered(429)),
        ("a 408 its server answered", 502, _Answered(408)),
    ]
    not_retried = [
        ("Curio's own TypeError", 502, TypeError(BROKEN_SEAM)),
        ("Curio's own error after the call answered", 502, None),
        ("a request its server refused", 502, _Answered(400)),
        ("a request its server could not take", 502, _Answered(422)),
        ("a server that stopped sending", 502, providers.ServerStoppedSending("stopped sending")),
        ("a call Stop or the clock ended", 502, providers.CallEnded()),
        ("a run Curio failed itself", 500, openai.APIConnectionError(request=request)),
        ("a run that answered", 200, None),
    ]
    wrong = []
    for expected, cases in ((True, retried), (False, not_retried)):
        for what, status, failure in cases:
            if skill_eval_worker._transient(status, said if status != 200 else None, failure) is not expected:
                wrong.append(f"{what}: {'not ' if expected else ''}tried again")
    assert not wrong, "\n".join(wrong)


#: The errors of the HTTP library the SDKs are built on (httpx2) that say a
#: model's server failed a call: a connection it refused or dropped, a
#: connection, a read or a write it left waiting, a reply it broke off.
SERVER_ERRORS = ("ConnectError", "ConnectTimeout", "ReadError", "ReadTimeout", "WriteError", "WriteTimeout",
                 "RemoteProtocolError")
#: Its errors that say Curio's own request was wrong: a base URL's scheme it
#: cannot send, and a request built wrong on this side.
REQUEST_ERRORS = ("UnsupportedProtocol", "LocalProtocolError")


@pytest.mark.parametrize("raised", ["bare", "as the SDK's cause"])
@pytest.mark.parametrize("name, tried_again", [
    *[(name, True) for name in SERVER_ERRORS],
    *[(name, False) for name in REQUEST_ERRORS],
])
def test_an_http_error_is_its_servers_failure_by_its_kind_bare_or_as_the_sdks_cause(name, tried_again, raised):
    """The HTTP library raises an error of its own kind for each way a
    request fails, and the OpenAI SDK raises its own connection error
    (``APIConnectionError``) from any of them. A run whose call raised one
    that says the model's server failed it is tried again, the error bare or
    the cause of the SDK's; one that says Curio's own request was wrong,
    whose new try would fail as it did, is not, bare or as the cause."""
    import httpx2
    import openai

    from utk_curio.tools import skill_eval_worker

    request = httpx2.Request("POST", URL)
    failure = getattr(httpx2, name)("the call failed", request=request)
    if raised != "bare":
        sdks = openai.APIConnectionError(request=request)
        sdks.__cause__ = failure
        failure = sdks
    said = "the run answered 502: agent run failed: the model's call failed"
    assert skill_eval_worker._transient(502, said, failure) is tried_again, (
        f"{name}, {raised}: {'not ' if tried_again else ''}tried again")


#: The HTTP library's errors a keyed call's SDK error is raised from here:
#: two that say Curio's own request was wrong, and one that says its server
#: refused the connection.
KEYED_CAUSES = [("UnsupportedProtocol", False), ("LocalProtocolError", False), ("ConnectError", True)]
#: The words of the HTTP library's error, which nothing the call raises keeps.
CAUSE_WORDS = "the call failed"


def _a_key() -> str:
    """A key as long as a provider's, ``sk-`` and 48 letters and digits,
    built here and the same on every run."""
    pick = random.Random(1763)
    return "sk-" + "".join(pick.choice(string.ascii_letters + string.digits) for _ in range(48))


def _every_request_fails(monkeypatch, name: str):
    """The OpenAI SDK's client sends each request through a transport of its
    own HTTP library (httpx2) that raises that library's error *name*, so the
    SDK raises its own connection error from it, as it does for a real one.
    A request the turn sends again goes again at once. The requests sent, as
    a list, and an OpenAI-compatible endpoint's configuration with a key of a
    provider's length (:func:`_a_key`)."""
    import importlib

    import openai

    from utk_curio.backend.app.agents.infrastructure import providers

    http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])
    sent: list = []

    def handler(request):
        sent.append(request)
        raise getattr(http, name)(CAUSE_WORDS, request=request)

    real = openai.OpenAI

    def make(**settings):
        return real(**{**settings, "max_retries": 0, "http_client": http.Client(transport=http.MockTransport(handler))})

    monkeypatch.setattr(openai, "OpenAI", make)
    monkeypatch.setattr(providers, "_RESEND_WAITS_S", (0.0, 0.0))
    config = providers.ProviderConfig(api_key=_a_key(), api_type="openai_compatible",
                                      base_url="http://endpoint.invalid/v1", model="test-model")
    return sent, config


def _holds_no_key_and_no_cause(failure: BaseException, key: str) -> None:
    """*failure*, what a call that sent *key* raised, holds neither that key
    nor the error it was raised from, nor that error's words, in its words,
    its arguments or any text it keeps."""
    assert failure.__cause__ is None, repr(failure.__cause__)
    texts = [value for value in vars(failure).values() if isinstance(value, (str, bytes, list, tuple, dict))]
    for held in (str(failure), repr(failure.args), repr(texts)):
        assert key not in held, held
        assert CAUSE_WORDS not in held, held


@pytest.mark.parametrize("name, tried_again", KEYED_CAUSES)
def test_a_keyed_runs_sdk_error_is_tried_again_by_the_kind_it_was_raised_from(monkeypatch, name, tried_again):
    """A run's own model call goes through ``providers.run_chat_turn`` with a
    key, as every real evaluation's does, and the seam keeps what it raised
    (``_Seams.failed``). That is the SDK's own connection error, scrubbed of
    the key, which takes off the error it was raised from, with its words.
    The run is tried again by that error's kind all the same: not when it
    says Curio's own request was wrong, as when the endpoint's base URL has
    a scheme the HTTP library cannot send; yes when the server refused the
    connection. Before the fix every such error was tried again, read as a
    connection the SDK lost."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.tools import skill_eval_worker

    sent, config = _every_request_fails(monkeypatch, name)
    _taken_off_after(monkeypatch)
    seams = skill_eval_worker._Seams()
    seams.install()
    with pytest.raises(Exception) as raised:
        providers.run_chat_turn(config, [{"role": "user", "content": MESSAGE}])
    assert sent, "the SDK sent no request"
    failure = raised.value
    assert seams.failed is failure
    assert type(failure).__name__ == "APIConnectionError", repr(failure)
    _holds_no_key_and_no_cause(failure, config.api_key)
    said = "the run answered 502: agent run failed: the model's call failed"
    assert skill_eval_worker._transient(502, said, seams.failed) is tried_again, (
        f"{name}: {'not ' if tried_again else ''}tried again")


@pytest.mark.parametrize("name, tried_again", KEYED_CAUSES)
def test_a_keyed_streams_sdk_error_says_whose_failure_it_was_by_the_kind_it_was_raised_from(
        monkeypatch, name, tried_again):
    """The same through the streamed turn (``providers.stream_chat_turn``),
    whose failure is scrubbed of the key as a whole turn's is."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.tools import skill_eval_worker

    sent, config = _every_request_fails(monkeypatch, name)
    with pytest.raises(Exception) as raised:
        list(providers.stream_chat_turn(config, [{"role": "user", "content": MESSAGE}]))
    assert sent, "the SDK sent no request"
    failure = raised.value
    assert type(failure).__name__ == "APIConnectionError", repr(failure)
    _holds_no_key_and_no_cause(failure, config.api_key)
    assert skill_eval_worker._server_failed(failure) is tried_again, (
        f"{name}: {'not ' if tried_again else ''}its server's failure")


@pytest.mark.parametrize("name, tried_again", KEYED_CAUSES)
def test_a_keyed_grade_is_asked_again_by_the_kind_its_sdk_error_was_raised_from(
        monkeypatch, tmp_path, name, tried_again):
    """The grader's call goes through ``providers.run_chat_turn`` with the
    endpoint's key too. A grade whose SDK error was raised from an error
    that says Curio's own request was wrong ends at once, its one attempt
    counted; one raised from a connection the server refused is asked again,
    every attempt. Before the fix every such grade was asked three times."""
    from utk_curio.tools import skill_eval_worker

    sent, config = _every_request_fails(monkeypatch, name)
    monkeypatch.setattr(skill_eval_worker, "RETRY_WAITS_S", (0, 0))
    monkeypatch.setattr(skill_eval_worker.provider_config, "resolve_llm", lambda *args, **kwargs: config)
    worker = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    worker.results, worker.user_key = tmp_path, "grader"
    worker.endpoint = types.SimpleNamespace(model=config.model)
    grading = worker._grade(_task(), {"reply": MESSAGE}, {"changed": {}})
    assert sent, "the SDK sent no request"
    assert "assertion_results" not in grading and grading.get("error"), grading
    expected = skill_eval_worker.GRADER_ATTEMPTS if tried_again else 1
    assert grading["grader"]["attempts"] == expected, grading
    assert config.api_key not in json.dumps(grading)


#: Errors of other libraries named as Python's own errors for a connection
#: lost or timed out, each by its name, the base it derives from in place of
#: Python's, and its module: requests' ``ConnectionError``, an ``OSError``
#: alone, and urllib3's ``TimeoutError``, an ``Exception``.
NAMED_AS_PYTHONS = [("ConnectionError", OSError, "requests.exceptions"),
                    ("TimeoutError", Exception, "urllib3.exceptions")]


def _named_as_pythons(name: str, base: type, module: str) -> type:
    """A stand-in for another library's error class *name*, of *module*,
    named as one of Python's own is but derived from *base* in its place."""
    return type(name, (base,), {"__module__": module, "__qualname__": name})


def _sdks_error_from(error: BaseException) -> BaseException:
    """The SDK's own connection error raised from *error*, as the SDK raises
    it from what failed its request."""
    import httpx2
    import openai

    sdks = openai.APIConnectionError(request=httpx2.Request("POST", URL))
    sdks.__cause__ = error
    return sdks


def _a_keyed_call_raises(monkeypatch, made):
    """A model call through ``providers.run_chat_turn`` that sends a key of a
    provider's length (:func:`_a_key`) to an OpenAI-compatible endpoint, and
    whose own call (``providers._run_chat_turn``) raises the error *made*
    makes of that key, so the turn scrubs it as it scrubs whatever such a
    call raises. The SDK lets an error its transport raises that is not its
    HTTP library's through as it was raised, so the call raises it here,
    bare or as the SDK's cause. The endpoint's configuration."""
    from utk_curio.backend.app.agents.infrastructure import providers

    config = providers.ProviderConfig(api_key=_a_key(), api_type="openai_compatible",
                                      base_url="http://endpoint.invalid/v1", model="test-model")

    def _raises(*args, **kwargs):
        raise made(config.api_key)

    monkeypatch.setattr(providers, "_run_chat_turn", _raises)
    return config


@pytest.mark.parametrize("keyed", [False, True], ids=["no-key", "keyed"])
@pytest.mark.parametrize("raised", ["bare", "sdk-cause"])
@pytest.mark.parametrize("name, base, module", NAMED_AS_PYTHONS, ids=[name for name, _, _ in NAMED_AS_PYTHONS])
def test_another_librarys_error_named_as_a_lost_connection_is_not_tried_again(
        monkeypatch, name, base, module, raised, keyed):
    """Python's own ``ConnectionError`` and ``TimeoutError`` say a connection
    was lost, refused or timed out. Another library's error of one of those
    names that does not derive from Python's says no such thing as Python
    reads it (``isinstance``): a run whose call raised one is not tried
    again, raised bare or as the cause of the SDK's connection error. So too
    when the call sent a key: what it raises is scrubbed of the key, which
    keeps of the errors it was raised from their kinds alone, each class by
    its module and name, so Python's own reads apart from another's of its
    name. A bare error keeps its own class through the scrub. Before the fix
    the worker read every such error by its class's name alone, the error
    itself and the kinds a keyed call kept, and tried each run again."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.tools import skill_eval_worker

    alike = _named_as_pythons(name, base, module)
    assert not issubclass(alike, (ConnectionError, TimeoutError)), alike.__mro__

    def made(key: str) -> BaseException:
        error = alike(f"{CAUSE_WORDS} with {key}" if key else CAUSE_WORDS)
        return error if raised == "bare" else _sdks_error_from(error)

    if not keyed:
        failure = made("")
    else:
        config = _a_keyed_call_raises(monkeypatch, made)
        with pytest.raises(Exception) as caught:
            providers.run_chat_turn(config, [{"role": "user", "content": MESSAGE}])
        failure = caught.value
        if raised == "bare":
            assert type(failure) is alike, repr(failure)
            assert config.api_key not in str(failure), str(failure)
        else:
            assert type(failure).__name__ == "APIConnectionError", repr(failure)
            _holds_no_key_and_no_cause(failure, config.api_key)
    said = "the run answered 502: agent run failed: the model's call failed"
    assert skill_eval_worker._server_failed(failure) is False, f"{name}, {raised}: read as its server's failure"
    assert skill_eval_worker._transient(502, said, failure) is False, f"{name}, {raised}: tried again"


@pytest.mark.parametrize("raised", ["bare", "sdk-cause"])
@pytest.mark.parametrize("error", [ConnectionResetError, TimeoutError], ids=["ConnectionResetError", "TimeoutError"])
def test_pythons_own_lost_connection_from_a_keyed_call_is_tried_again(monkeypatch, error, raised):
    """Python's own errors for a connection reset or timed out, raised by a
    call that sent a key, bare or as the cause of the SDK's connection
    error: the key's scrub keeps a bare error's own class, and takes a cause
    off keeping its kinds, by module and name, which say Python's own. The
    run is tried again either way, as it is when the call sent no key."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.tools import skill_eval_worker

    def made(key: str) -> BaseException:
        own = error(f"{CAUSE_WORDS} with {key}")
        return own if raised == "bare" else _sdks_error_from(own)

    config = _a_keyed_call_raises(monkeypatch, made)
    with pytest.raises(Exception) as caught:
        providers.run_chat_turn(config, [{"role": "user", "content": MESSAGE}])
    failure = caught.value
    if raised == "bare":
        assert type(failure) is error, repr(failure)
        assert config.api_key not in str(failure), str(failure)
    else:
        assert type(failure).__name__ == "APIConnectionError", repr(failure)
        _holds_no_key_and_no_cause(failure, config.api_key)
    said = "the run answered 502: agent run failed: the model's call failed"
    assert skill_eval_worker._transient(502, said, failure) is True, f"{error.__name__}, {raised}: not tried again"


def test_a_run_curios_own_error_failed_is_not_tried_again(
        client, user_and_token, tmp_path, tmp_curio, monkeypatch, scripted, caplog):
    """A seam that no longer takes what its function takes raises a
    TypeError inside the turn, after the model's call answered, and the run
    route answers 502. The run fails at once, on its first try, naming the
    error's class, its words in the log, and its model is asked once; it was
    tried twice more, after 15 s and 45 s, as if the model's server had
    failed it."""
    from utk_curio.backend.app.agents.application import tool_rounds
    from utk_curio.tools import skill_eval_worker

    monkeypatch.setattr(skill_eval_worker, "RETRY_WAITS_S", (0, 0))
    worker = _worker(client, user_and_token, tmp_path, monkeypatch)

    def _broken(*args, **kwargs):
        raise TypeError(BROKEN_SEAM)

    monkeypatch.setattr(tool_rounds, "_execute_tool_request", _broken)
    task = _task()
    # The plan's call as a fenced toolRequest, which the executor runs.
    request = "```curio.v1\n" + json.dumps(
        {"toolRequest": {"tool": PLAN_TOOL, "params": scenario_routes._plan()}}) + "\n```"
    testing_provider.push_replies(request, request, request, _grade(task))
    record = worker.run(task)
    said = "Curio could not finish this (TypeError); ask again, or tell whoever runs this Curio"
    assert record.get("error") == f"the run answered 502: agent run failed: {said}", record
    assert f"TypeError: {BROKEN_SEAM}" in caplog.text
    assert (record.get("attempts"), record.get("failedAttempts")) == (1, None), record
    asked = [messages for messages in testing_provider.captured() if messages]
    assert len(asked) == 1, f"the model was asked {len(asked)} times"


def _grader(monkeypatch, tmp_path, failures: list):
    """A worker whose grader's calls raise each of *failures* in turn, then
    answer with a grade; the calls it made, as a list."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.tools import skill_eval_worker

    monkeypatch.setattr(skill_eval_worker, "RETRY_WAITS_S", (0, 0))
    worker = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    worker.results, worker.user_key = tmp_path, "grader"
    worker.endpoint = types.SimpleNamespace(model="test-model")
    asked: list = []
    left = list(failures)

    def _grade_call(config, messages, max_output_tokens=None, usage_out=None, **kwargs):
        asked.append(messages)
        if left:
            raise left.pop(0)
        return providers.ChatTurn(text=_grade(_task()), stop_reason="stop")

    monkeypatch.setattr(providers, "run_chat_turn", _grade_call)
    monkeypatch.setattr(skill_eval_worker.provider_config, "resolve_llm",
                        lambda *args, **kwargs: providers.ProviderConfig(
                            api_key="", api_type="testing", base_url="", model="test-model"))
    return worker, asked


@pytest.mark.parametrize("failure, asks, graded", [
    (TypeError(BROKEN_SEAM), 1, False),
    (_Answered(503), 2, True),
], ids=["curios-own-error", "a-503-its-server-answered"])
def test_the_grader_is_asked_again_only_when_its_server_failed(monkeypatch, tmp_path, failure, asks, graded):
    """The grader's call raises once. Curio's own error ends the grade at
    once, saying so; a 503 its server answered is asked again, and the
    second call grades."""
    worker, asked = _grader(monkeypatch, tmp_path, [failure])
    task = _task()
    grading = worker._grade(task, {"reply": MESSAGE}, {"changed": {}})
    assert len(asked) == asks, f"the grader was asked {len(asked)} times: {grading}"
    assert ("assertion_results" in grading) is graded, grading
    if not graded:
        assert BROKEN_SEAM in str(grading.get("error")), grading
        assert grading["grader"]["attempts"] == 1, grading
