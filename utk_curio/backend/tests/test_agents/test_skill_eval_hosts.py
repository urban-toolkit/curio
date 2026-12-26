"""No error the skill evaluations keep names a host.

``agent_eval.py skills`` reaches its models through one endpoint, whose key,
base URL and host it takes out of everything it writes. When that endpoint is
a gateway, its error names the model's own server behind it ("Cannot connect
to host <server>:443"), which none of those values is. A failed model call's
words now lose every host they name (``skill_evals.without_hosts``) before a
run's record, its transcript, its delegate's card or its grade holds them, and
so does each line of a worker's log.

Each run is the worker's own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider (``testing_provider``), which fails a
call with a gateway's words. New names are read inside each test, so this
module imports on a checkout without them and each test fails on its own.
"""

from __future__ import annotations

import io
import json
import types

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents import test_skill_eval_delegations as delegations
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - the runs' fixture

#: A model's own server behind the gateway, made up, and its address.
SERVER = "gpu-7.models.example.org"
ADDRESS = "192.0.2.7"
#: What the gateway says when it cannot reach that server.
SAID = ("Error code: 500 - litellm.InternalServerError: InternalServerError: Hosted_vllmException - Cannot connect "
        f"to host {SERVER}:443 ssl:True [Connect call failed ('{ADDRESS}', 443)]. "
        "Received Model Group=openai/Qwen/Qwen3.8-27B")
#: What is kept of it.
LEFT = ("Error code: 500 - litellm.InternalServerError: InternalServerError: Hosted_vllmException - Cannot connect "
        "to host «redacted:host»:443 ssl:True [Connect call failed ('«redacted:host»', 443)]. "
        "Received Model Group=openai/Qwen/Qwen3.8-27B")
#: The scripted reply of a call that fails so.
FAILS = {"error": SAID, "status": 500}

#: Texts that name a host, each with what of it may not stay.
NAMING = {
    "gateway": (SAID, (SERVER, ADDRESS)),
    "certificate": (
        f"[SSLCertVerificationError: (1, \"Hostname mismatch, certificate is not valid for '{SERVER}'. "
        "(_ssl.c:1007)\")]", (SERVER,)),
    "wildcard": (f"hostname 'vllm' doesn't match '*.{SERVER.split('.', 1)[1]}'", ("'vllm'", "models.example.org")),
    "container": (
        "Cannot connect to host 3090-qwen:8000 ssl:default [Name or service not known], then dns:///vllm-qwen:8000",
        ("3090-qwen", "vllm-qwen")),
    "java": (f"Connection refused: {SERVER}/{ADDRESS}:443", (SERVER, ADDRESS)),
    "urllib3": (
        "HTTPConnectionPool(host='vllm', port=8000): Max retries exceeded (Caused by NameResolutionError(\"Failed to "
        f"resolve '{SERVER}'\"))", ("'vllm'", SERVER)),
    "url": (
        f"Client error '404 Not Found' for url 'https://someone:word@{SERVER}:8443/v1/chat/completions'",
        (SERVER, "someone", "word@", "8443")),
    "page": (f"<address>Apache/2.4.58 (Ubuntu) Server at {SERVER} Port 443</address>", (SERVER,)),
    "nginx": (f"connect() failed, server: {SERVER}, upstream: \"http://{ADDRESS}:8000/v1\"", (SERVER, ADDRESS)),
    "json": (
        r'{"error": {"host": "vllm", "url": "https:\/\/' + SERVER + r'\/v1", "code": 502}}', ('"vllm"', SERVER)),
    "ipv6": ("[Errno 111] Connect call failed ('2001:db8::7', 8000, 0, 0)", ("2001:db8",)),
}

#: Texts that name none, though a word of theirs looks like one.
NAMING_NONE = (
    "Error code: 400 - {'error': {'message': 'usage limits reached, access back 2026-12-01 at 00:00', 'code': 400}}",
    "litellm.InternalServerError: Received Model Group=deepseek-ai/DeepSeek-V4.1-Flash, not openai/Qwen/Qwen3.8-27B",
    "[12/2016] map-edits/eval-4/with_skill/run-2 31.2s",
    "wrote /app/skill-evals/results/gemma4/skills-20261226-030000/summary.md after 504.1 minutes",
    '  File "/app/utk_curio/tools/skill_eval_worker.py", line 938, in run',
    "WARNING utk_curio.backend.app: tool node.content.write of attachment 3f2a failed",
    "RuntimeError: agent.curio.node-builder@1 could not be installed (404): None",
    "SKILL.md, turn_loop.py:120 and (_ssl.c:1007) at 2026-12-26T01:26:58Z, 20:26:30, version 5.0.0",
)


def _without_hosts(text: str) -> str:
    from utk_curio.backend.app.agents.evaluation import skill_evals

    without_hosts = getattr(skill_evals, "without_hosts", None)
    assert without_hosts is not None, "nothing takes the hosts an error names out of it"
    return without_hosts(text)


def _naming_the_server(folder) -> list:
    """The files under *folder* that hold the server's name or its address."""
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")
                  if path.is_file() and any(name in path.read_text(encoding="utf-8") for name in (SERVER, ADDRESS)))


def _transcript(worker, task) -> str:
    return (worker.results / task.path / "transcript.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("text, names", list(NAMING.values()), ids=list(NAMING))
def test_an_error_loses_every_host_it_names(text, names):
    said = _without_hosts(text)
    assert not [name for name in names if name in said], said
    assert "«redacted:host»" in said


def test_an_error_keeps_its_other_words():
    assert _without_hosts(SAID) == LEFT
    changed = {text: _without_hosts(text) for text in NAMING_NONE if _without_hosts(text) != text}
    assert not changed, changed


@pytest.mark.usefixtures("scripted")
def test_a_run_its_models_server_failed_names_no_host_in_any_file(client, user_and_token, tmp_path, monkeypatch):
    """The chat's own call fails on every try: the run's record, each try it
    made and its transcript keep the gateway's words, with no host in them."""
    from utk_curio.tools import skill_eval_worker

    monkeypatch.setattr(skill_eval_worker, "RETRY_WAITS_S", (0, 0))
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    task = calls._task()
    testing_provider.push_replies(FAILS, FAILS, FAILS)
    record = worker.run(task)
    assert _naming_the_server(worker.results) == []
    assert record["attempts"] == 3, record
    assert [LEFT in said for said in (record["error"], *record["failedAttempts"])] == [True] * 3, record
    assert LEFT in _transcript(worker, task)


@pytest.mark.usefixtures("scripted")
def test_a_run_whose_delegates_call_failed_names_no_host_in_any_file(client, user_and_token, tmp_path, monkeypatch):
    """The call of the Dataset Finder the chat delegates to fails, and the
    chat answers, so the run is no error: neither its files nor what the
    chat's model reads of the failure names a host."""
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    task = delegations._task()
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(
        delegations._delegates("native call", "dataset.discover", delegations.FIND), FAILS,
        "The Dataset Finder could not answer.", calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    assert _naming_the_server(worker.results) == []
    assert "Cannot connect to host «redacted:host»:443" in _transcript(worker, task)
    read = json.dumps(testing_provider.captured(), ensure_ascii=False, default=str)
    assert "Cannot connect to host «redacted:host»:443" in read
    assert SERVER not in read and ADDRESS not in read


@pytest.mark.usefixtures("scripted")
def test_a_run_whose_graders_server_failed_names_no_host_in_any_file(client, user_and_token, tmp_path, monkeypatch):
    from utk_curio.tools import skill_eval_worker

    monkeypatch.setattr(skill_eval_worker, "RETRY_WAITS_S", (0, 0))
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    task = calls._task()
    testing_provider.push_replies("The plan is in.", FAILS, FAILS, FAILS)
    record = worker.run(task)
    assert _naming_the_server(worker.results) == []
    assert record["error"] == f"the grader failed: {LEFT}", record
    assert record["grading"]["grader"]["attempts"] == 3, record


def test_a_workers_log_names_no_host(tmp_path):
    """The runner writes every line a worker prints to its log, a failure's
    traceback among them, which no filter of the worker's reads."""
    from utk_curio.tools import skill_eval_runner

    workers = skill_eval_runner._Workers.__new__(skill_eval_runner._Workers)
    workers.folder, workers.secrets = tmp_path, {"eval-host": "gateway.example.org"}
    lines = ["WARNING utk_curio.backend.app.agents.application.turns.delegates: The Dataset Finder could not be asked",
             "Traceback (most recent call last):", f"openai.InternalServerError: {SAID} at gateway.example.org"]
    workers._log(types.SimpleNamespace(stderr=io.StringIO("\n".join(lines) + "\n")), 1)
    logged = (tmp_path / "logs" / "worker-1.log").read_text(encoding="utf-8").splitlines()
    assert logged == [*lines[:2], f"openai.InternalServerError: {LEFT} at «redacted:eval-host»"]
