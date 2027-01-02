"""The Skill evaluations workflow's steps: masking the endpoint's host, reading the models, and failing a run that cannot measure.

``scripts/ci_skill_evals.py`` runs in the Skill evaluations workflow: on the runner it
has GitHub mask the base URL's host, and in the CI image it probes each model
of ``CURIO_EVAL_MODELS``, runs those that answer and fails on what the report
says. No model is called here: the probe is replaced, and a model that does
not answer must start no runner.
"""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
KEY = "sk-test-0123456789abcdef"
BASE_URL = "https://models.example.invalid:8443/v1/"
#: The URL the workflow's evaluations search at, its SearXNG's, and the words the report names it with.
SEARCH_URL = "http://searxng:8080/search?q={q}&format=json"
NAMED = "SearXNG searxng/searxng:2026.11.11-626105eec"


def _load(name: str):
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_scripts_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


node = _load("ci_skill_evals")


def test_the_url_s_host_and_its_host_and_port_are_masked_and_nothing_else_is_printed(monkeypatch, capsys):
    assert node.masks(BASE_URL) == [BASE_URL.rstrip("/"), "models.example.invalid:8443", "models.example.invalid"]
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    assert node.cmd_mask(None) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines and all(line.startswith("::add-mask::") for line in lines)
    monkeypatch.delenv(node.ENV_BASE_URL)
    assert node.cmd_mask(None) == 0 and capsys.readouterr().out == ""


def test_the_deploy_masks_the_url_of_the_variable_it_names(monkeypatch, capsys):
    monkeypatch.delenv(node.ENV_BASE_URL, raising=False)
    monkeypatch.setenv("CURIO_DEPLOY_BASE_URL", BASE_URL)
    assert node.main(["mask", "--env", "CURIO_DEPLOY_BASE_URL"]) == 0
    assert capsys.readouterr().out.splitlines() == [f"::add-mask::{value}" for value in node.masks(BASE_URL)]
    assert node.main(["mask"]) == 0 and capsys.readouterr().out == ""


def test_the_models_and_each_one_s_workers_come_from_the_repository_s_variables():
    assert node.models_from('["gemma4", "openai/Qwen/Qwen3.8-27B", "gemma4"]') == ["gemma4", "openai/Qwen/Qwen3.8-27B"]
    assert node.models_from("") == []
    for value in ("gemma4", '{"model": "gemma4"}', '["gemma4", 3]', '[""]'):
        with pytest.raises(ValueError, match="JSON list of model names"):
            node.models_from(value)
    assert node.jobs_for("", "gemma4") == node.DEFAULT_JOBS
    assert node.jobs_for("2", "gemma4") == 2
    per_model = '{"gemma4": 2, "default": 3}'
    assert (node.jobs_for(per_model, "gemma4"), node.jobs_for(per_model, "muse-glimmer")) == (2, 3)
    assert node.jobs_for('{"gemma4": 2}', "muse-glimmer") == node.DEFAULT_JOBS
    for value in ("0", "true", '{"gemma4": "two"}'):
        with pytest.raises(ValueError, match="whole number above 0"):
            node.jobs_for(value, "gemma4")


def test_each_model_is_graded_by_the_first_grader_named_that_is_not_itself():
    assert node.graders_from("") == [] and node.graders_from(" claude-haiku-5-5 ") == ["claude-haiku-5-5"]
    graders = node.graders_from('["openai/Qwen/Qwen3.8-27B", "claude-haiku-5-5", "openai/Qwen/Qwen3.8-27B"]')
    assert graders == ["openai/Qwen/Qwen3.8-27B", "claude-haiku-5-5"]
    assert node.grader_for("gemma4", graders) == "openai/Qwen/Qwen3.8-27B"
    # The best grader's own answers go to the next one.
    assert node.grader_for("openai/Qwen/Qwen3.8-27B", graders) == "claude-haiku-5-5"
    # With no other grader named, a model grades its own answers, as with none named.
    assert node.grader_for("claude-haiku-5-5", ["claude-haiku-5-5"]) is None
    assert node.grader_for("gemma4", []) is None
    for value in ('["gemma4", 3]', "[gemma4", '{"model": "gemma4"}'):
        with pytest.raises(ValueError, match="a model's name or a JSON list of them"):
            node.graders_from(value)


def _scope(tmp_path: Path, scope: dict) -> Path:
    path = tmp_path / "scope-in.json"
    path.write_text(json.dumps(scope), encoding="utf-8")
    return path


def _run(tmp_path, scope_file, out=None):
    import argparse

    out = out or tmp_path / "out"
    return node.cmd_run(argparse.Namespace(scope=str(scope_file), out=str(out), previous=None)), out


def test_a_run_without_the_secrets_says_how_to_measure_a_fork_s_change(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(node.ENV_BASE_URL, raising=False)
    monkeypatch.delenv(node.ENV_API_KEY, raising=False)
    code, _ = _run(tmp_path, _scope(tmp_path, {"measure": "smoke", "measures": {"nodes": {}}}))
    assert code == 1
    assert "start the Skill evaluations workflow by hand on it" in capsys.readouterr().err


def test_a_scope_that_could_not_be_read_fails_the_node(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    code, _ = _run(tmp_path, _scope(tmp_path, {"version": 1, "error": "KeyError: 'GITHUB_SHA'"}))
    assert code == 1
    assert "the run's scope could not be read: KeyError" in capsys.readouterr().err


def test_a_model_that_does_not_answer_its_probe_runs_nothing_and_fails_the_node(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, '["gemma4", "claude-haiku-5-5"]')
    monkeypatch.delenv(node.ENV_JOBS, raising=False)
    asked = []

    def probe(model, base_url, api_key, scrub):
        asked.append((model, base_url, api_key))
        return {"ok": False, "error": scrub(f"APIConnectionError: could not reach {BASE_URL} with {KEY}"),
                "attempts": 2}

    def no_runner(*args, **kwargs):
        raise AssertionError("a model that did not answer started a runner")

    monkeypatch.setattr(node, "probe", probe)
    monkeypatch.setattr(node.subprocess, "Popen", no_runner)
    code, out = _run(tmp_path, _scope(tmp_path, {"measure": "smoke", "why": ["agent code changed"],
                                                 "measures": {"nodes": {}}}))
    assert code == 1
    assert sorted(model for model, _, _ in asked) == ["claude-haiku-5-5", "gemma4"]
    captured = capsys.readouterr()
    assert "gemma4 did not answer its probe" in captured.err
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "claude-haiku-5-5 did not answer its probe" in summary
    # No output, the log among them, names the key, the base URL or its host.
    for text in [captured.out, captured.err] + [path.read_text(encoding="utf-8")
                                                for path in out.rglob("*") if path.is_file()]:
        assert KEY not in text and "models.example.invalid" not in text


#: A model's own server, made up, and what the gateway before it says when it cannot reach it.
SERVER = "gpu-7.models.example.org"
SAID = (f"Error code: 500 - litellm.InternalServerError: Hosted_vllmException - Cannot connect to host {SERVER}:443 "
        "ssl:True [Connect call failed ('192.0.2.7', 443)]")
#: What is kept of it.
LEFT = ("Error code: 500 - litellm.InternalServerError: Hosted_vllmException - Cannot connect to host "
        "«redacted:host»:443 ssl:True [Connect call failed ('«redacted:host»', 443)]")


def _named_a_host(out: Path, *printed: str) -> list:
    """Which of the texts *printed* and the files under *out* name the model's own server."""
    texts = {f"printed {at}": text for at, text in enumerate(printed)}
    texts.update({path.name: path.read_text(encoding="utf-8") for path in out.rglob("*") if path.is_file()})
    assert {"summary.md", "curio-skill-evals-report.html"} <= set(texts), sorted(texts)
    return sorted(name for name, text in texts.items() if SERVER in text or "192.0.2.7" in text)


def test_a_failed_probe_names_no_model_s_server_in_the_log_the_summary_or_the_report(tmp_path, monkeypatch, capsys):
    """The probe itself, on a client whose every request the gateway answers
    with the name of the model's own server, which it could not reach."""
    import openai

    class Failed(Exception):
        status_code = 500

    class Client:
        def __init__(self, **settings):
            self.chat = self.completions = self

        def create(self, **request):
            raise Failed(SAID)

    monkeypatch.setattr(openai, "OpenAI", Client)
    monkeypatch.setattr(node.time, "sleep", lambda seconds: None)
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, '["gemma4"]')
    monkeypatch.delenv(node.ENV_GRADER, raising=False)
    monkeypatch.delenv(node.ENV_JOBS, raising=False)
    code, out = _run(tmp_path, _scope(tmp_path, {"measure": "smoke", "measures": {"nodes": {}}}))
    captured = capsys.readouterr()
    assert code == 1
    assert _named_a_host(out, captured.out, captured.err) == []
    assert f"probe gemma4: FAILED, Failed 500: {LEFT}" in captured.out
    assert LEFT in (out / "summary.md").read_text(encoding="utf-8")


def test_a_runner_s_line_names_no_model_s_server_in_the_log(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, '["gemma4"]')
    monkeypatch.delenv(node.ENV_GRADER, raising=False)
    monkeypatch.delenv(node.ENV_JOBS, raising=False)
    monkeypatch.setattr(node, "probe", lambda model, base_url, api_key, scrub: {"ok": True, "seconds": 1.0})

    class Runner:
        def __init__(self, command, **kwargs):
            self.stdout = io.StringIO(f"[1/2] nodes/eval-1/with_skill/run-1 12.0s\n{SAID}\n")

        def wait(self):
            return 1

    monkeypatch.setattr(node.subprocess, "Popen", Runner)
    _, out = _run(tmp_path, _scope(tmp_path, {"measure": "smoke", "measures": {"nodes": {}}}))
    captured = capsys.readouterr()
    assert _named_a_host(out, captured.out, captured.err) == []
    assert f"[gemma4] [1/2] nodes/eval-1/with_skill/run-1 12.0s\n[gemma4] {LEFT}\n" in captured.out


def test_a_model_whose_grader_does_not_answer_its_probe_runs_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, '["gemma4"]')
    monkeypatch.setenv(node.ENV_GRADER, '["openai/Qwen/Qwen3.8-27B", "claude-haiku-5-5"]')
    monkeypatch.delenv(node.ENV_JOBS, raising=False)
    asked = []

    def probe(model, base_url, api_key, scrub):
        asked.append(model)
        if model == "openai/Qwen/Qwen3.8-27B":
            return {"ok": False, "error": "InternalServerError 502", "attempts": 2}
        return {"ok": True, "seconds": 1.0}

    def no_runner(*args, **kwargs):
        raise AssertionError("a model whose grader did not answer started a runner")

    monkeypatch.setattr(node, "probe", probe)
    monkeypatch.setattr(node.subprocess, "Popen", no_runner)
    code, out = _run(tmp_path, _scope(tmp_path, {"measure": "smoke", "measures": {"nodes": {}}}))
    assert code == 1
    # Only the grader of gemma4's answers is probed beside it.
    assert sorted(asked) == ["gemma4", "openai/Qwen/Qwen3.8-27B"]
    assert "gemma4 by openai/Qwen/Qwen3.8-27B" in capsys.readouterr().out
    assert ("its grader, openai/Qwen/Qwen3.8-27B, did not answer its probe"
            in (out / "summary.md").read_text(encoding="utf-8"))


def test_a_grader_that_answered_its_probe_grades_though_its_own_grader_did_not(tmp_path, monkeypatch):
    # Run 45340279194 (11-24): Haiku 5.5 failed its probe, so Qwen, whose answers
    # Haiku grades, did not run. Qwen had answered its own probe, yet DeepSeek,
    # listed after Qwen and graded by it, did not run either.
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, '["gemma4", "openai/Qwen/Qwen3.8-27B", "claude-haiku-5-5", '
                                        '"deepseek-ai/DeepSeek-V4.1-Flash-1017"]')
    monkeypatch.setenv(node.ENV_GRADER, '["openai/Qwen/Qwen3.8-27B", "claude-haiku-5-5"]')
    monkeypatch.delenv(node.ENV_JOBS, raising=False)

    def probe(model, base_url, api_key, scrub):
        if model == "claude-haiku-5-5":
            return {"ok": False, "error": "BadRequestError 400: usage limits reached", "attempts": 2}
        return {"ok": True, "seconds": 1.0}

    started = {}

    class Runner:
        def __init__(self, command, **kwargs):
            env = kwargs["env"]
            started[env["CURIO_EVAL_MODEL"]] = env[node.ENV_GRADER]
            self.stdout = io.StringIO("")

        def wait(self):
            return 0

    monkeypatch.setattr(node, "probe", probe)
    monkeypatch.setattr(node.subprocess, "Popen", Runner)
    code, out = _run(tmp_path, _scope(tmp_path, {"measure": "smoke", "measures": {"nodes": {}}}))
    assert code == 1
    # Each model whose grader answered its probe runs, graded by it, wherever it is listed.
    assert started == {"gemma4": "openai/Qwen/Qwen3.8-27B",
                       "deepseek-ai/DeepSeek-V4.1-Flash-1017": "openai/Qwen/Qwen3.8-27B"}
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "its grader, claude-haiku-5-5, did not answer its probe" in summary
    assert "its grader, openai/Qwen/Qwen3.8-27B, did not answer its probe" not in summary


def test_every_runner_gets_the_search_url_its_agents_web_search_asks(tmp_path, monkeypatch):
    """The workflow hands the evaluations' container its SearXNG's URL by
    name (``CURIO_SEARCH_URL``) and the words the report names that search
    with (``CURIO_EVAL_SEARCH``): each model's runner gets both, as it gets
    every variable but the models and the jobs, and hands them on to its
    workers, whose web.search reads the URL."""
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, '["gemma4", "deepseek-ai/DeepSeek-V4.1-Flash-1017"]')
    monkeypatch.delenv(node.ENV_GRADER, raising=False)
    monkeypatch.delenv(node.ENV_JOBS, raising=False)
    monkeypatch.setenv("CURIO_SEARCH_URL", SEARCH_URL)
    monkeypatch.setenv("CURIO_EVAL_SEARCH", NAMED)
    monkeypatch.setattr(node, "probe", lambda model, base_url, api_key, scrub: {"ok": True, "seconds": 1.0})
    started = {}

    class Runner:
        def __init__(self, command, **kwargs):
            env = kwargs["env"]
            started[env["CURIO_EVAL_MODEL"]] = (env.get("CURIO_SEARCH_URL"), env.get("CURIO_EVAL_SEARCH"))
            self.stdout = io.StringIO("")

        def wait(self):
            return 0

    monkeypatch.setattr(node.subprocess, "Popen", Runner)
    _run(tmp_path, _scope(tmp_path, {"measure": "changed", "measures": {"research-notes": {}}}))
    assert started == {"gemma4": (SEARCH_URL, NAMED), "deepseek-ai/DeepSeek-V4.1-Flash-1017": (SEARCH_URL, NAMED)}


def test_each_set_is_compared_with_main_s_last_run_of_its_own(tmp_path, monkeypatch, capsys):
    """Neither set's numbers become the other's reference: ``previous`` asks
    for the artifact of the set the run's scope measures."""
    asked = []

    def _api(url, token, *, raw=False):
        asked.append(url)
        return {"workflow_runs": [{"id": 7}]} if "/runs?" in url else {"artifacts": []}

    monkeypatch.setattr(node, "_api", _api)
    monkeypatch.setenv("GITHUB_REPOSITORY", "urban-toolkit/curio")
    found = {}
    for name, scope in (("smoke", {"measures": {}}), ("visual", {"set": "visual", "measures": {}})):
        asked.clear()
        code = node.main(["previous", "--scope", str(_scope(tmp_path, scope)), "--out", str(tmp_path / name)])
        found[name] = (code, asked[-1].split("?name=")[1])
    assert found == {"smoke": (0, "skill-evals-summary"), "visual": (0, "skill-evals-visual-summary")}
    assert node.main(["previous", "--out", str(tmp_path / "out")]) == 0
    assert asked[-1].endswith("?name=skill-evals-summary")


def test_a_capture_runs_once_with_no_model_and_no_key(tmp_path, monkeypatch, capsys):
    for name in (node.ENV_BASE_URL, node.ENV_API_KEY, node.ENV_MODELS, node.ENV_GRADER):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(node.ENV_JOBS, '{"gemma4": 6, "default": 2}')

    def no_probe(*args):
        raise AssertionError("a capture probed a model")

    started = []

    class Runner:
        def __init__(self, command, **kwargs):
            started.append((command[command.index("--jobs") + 1], sorted(
                name for name in kwargs["env"] if name.startswith("CURIO_EVAL_"))))
            folder = Path(command[command.index("--out") + 1]) / "skills-20261226-120000"
            folder.mkdir(parents=True)
            (folder / "run.json").write_text(json.dumps({"run": folder.name, "set": "visual", "capture": True}),
                                             encoding="utf-8")
            self.stdout = io.StringIO("")

        def wait(self):
            return 0

    monkeypatch.setattr(node, "probe", no_probe)
    monkeypatch.setattr(node.subprocess, "Popen", Runner)
    code, out = _run(tmp_path, _scope(tmp_path, {"measure": "visual-capture", "set": "visual", "capture": True,
                                                 "measures": {"trees": {}}}))
    assert code == 0, capsys.readouterr().err
    assert started == [("2", [])]
    assert (out / "curio-skill-evals-visual-report.html").is_file()
    assert not list((out / "summaries").iterdir()), "a capture left numbers for later runs to compare with"


# --- whole builds ---------------------------------------------------------------------

BUILDS = {"version": 1, "measure": "builds", "set": "builds", "measures": {}, "builds": ["widget", "image"]}


def _drive(tmp_path, monkeypatch, scope: dict, probes: dict | None = None, *, exits: int = 0) -> tuple[int, Path, list]:
    """``build`` of *scope*, each ``agent_eval.py`` it starts kept as its
    arguments and its environment, and none of them run."""
    started = []

    class Driver:
        def __init__(self, command, **kwargs):
            started.append((command[command.index("run"):], kwargs["env"]))
            self.stdout = io.StringIO("widget: works (3 s)\n")

        def wait(self):
            return exits

    monkeypatch.setattr(node.subprocess, "Popen", Driver)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / node.PROBES).write_text(json.dumps(probes or {}), encoding="utf-8")
    code = node.main(["build", "--scope", str(_scope(tmp_path, scope)), "--out", str(out),
                      "--backend", "http://localhost:5062", "--page", "http://localhost:8140"])
    return code, out, started


def test_a_capture_of_builds_runs_once_and_hands_on_nothing_that_asks_a_model(tmp_path, monkeypatch):
    """The one scope that runs without the owner's word. Even where the
    endpoint, the models and the word that lets a run ask one are all set,
    its one process gets none of them, and no model is probed."""
    from utk_curio.backend.app.agents.evaluation import live

    assert node.LIVE == live.LIVE_ENV_FLAG
    for name, value in ((node.ENV_BASE_URL, BASE_URL), (node.ENV_API_KEY, KEY), (node.LIVE, "1"),
                        (node.ENV_MODELS, '["claude-opus-5-6"]'), (node.ENV_JOBS, "")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(node, "probe", lambda *args: pytest.fail("a capture probed a model"))
    probes = {"claude-opus-5-6": {"ok": True, "seconds": 1.0}}
    code, out, [(command, env)] = _drive(tmp_path, monkeypatch, {**BUILDS, "capture": True}, probes)
    assert code == 0
    assert "--shipped" in command and "--model" not in command and not any("opus" in word for word in command)
    assert command[command.index("--only") + 1] == "widget,image" and command[command.index("--jobs") + 1] == "2"
    assert command[command.index("--out") + 1] == str(out / "results" / node.NO_MODEL)
    assert not {node.ENV_BASE_URL, node.ENV_API_KEY, node.ENV_MODELS, node.ENV_JOBS, node.LIVE} & set(env)
    assert KEY not in json.dumps(env) and "models.example.invalid" not in json.dumps(env)


def test_each_model_that_answered_builds_every_request_and_holds_no_key(tmp_path, monkeypatch, capsys):
    for name, value in ((node.ENV_BASE_URL, BASE_URL), (node.ENV_API_KEY, KEY), (node.ENV_JOBS, '{"gemma4": 3, "default": 1}')):
        monkeypatch.setenv(name, value)
    probes = {"gemma4": {"ok": True, "seconds": 1.0}, "silent": {"ok": False, "error": "timeout"},
              "openai/Qwen/Qwen3.8-27B": {"ok": True, "seconds": 2.0}}
    code, out, started = _drive(tmp_path, monkeypatch, BUILDS, probes, exits=3)
    assert code == 1
    assert json.loads((out / node.EXITS).read_text(encoding="utf-8")) == {"gemma4": 3, "openai/Qwen/Qwen3.8-27B": 3}
    assert [(command[command.index("--model") + 1], command[command.index("--jobs") + 1], Path(command[-1]).name)
            for command, _ in started] == [("gemma4", "3", "gemma4"),
                                           ("openai/Qwen/Qwen3.8-27B", "1", "openai-Qwen-Qwen3.8-27B")]
    for command, env in started:
        assert "--shipped" not in command and {"--sign-up", "--page", "--backend-url"} <= set(command)
        assert env[node.LIVE] == "1" and not {node.ENV_BASE_URL, node.ENV_API_KEY} & set(env)
    assert "[gemma4] widget: works (3 s)" in capsys.readouterr().out


def test_a_scope_of_builds_runs_in_its_own_job_alone(tmp_path, monkeypatch, capsys):
    """Neither job takes the other's scope, however the input was spelled: the
    job of the skills holds the key in the container it runs agents' tools in."""
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setattr(node, "probe", lambda *args: pytest.fail("it probed a model"))
    assert _run(tmp_path, _scope(tmp_path, BUILDS))[0] == 1
    assert "whole builds run in the workflow's own job" in capsys.readouterr().err
    for scope in ({"measure": "smoke", "measures": {"nodes": {}}}, {"version": 1, "error": "ValueError: nope is no request"}):
        code, _, started = _drive(tmp_path, monkeypatch, scope)
        assert (code, started) == (1, [])
    assert "nope is no request" in capsys.readouterr().err


def _endpoint(tmp_path, monkeypatch, answers: dict) -> tuple[int, Path, Path]:
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    monkeypatch.setenv(node.ENV_MODELS, json.dumps(list(answers)))
    monkeypatch.setattr(node, "probe", lambda model, base_url, api_key, scrub: (
        {"ok": True, "seconds": 1.0} if answers[model] else {"ok": False, "error": scrub(f"refused by {BASE_URL}")}))
    out, to = tmp_path / "out", tmp_path / "curio-llm-endpoint"
    return node.main(["endpoint", "--out", str(out), "--to", str(to)]), out, to


def test_the_models_that_answered_go_into_a_file_its_owner_alone_reads(tmp_path, monkeypatch, capsys):
    from utk_curio.common import llm_endpoint

    code, out, to = _endpoint(tmp_path, monkeypatch, {"claude-opus-5-6": True, "silent": False, "gemma4": True})
    assert code == 0 and to.stat().st_mode & 0o777 == 0o600
    [held] = llm_endpoint.read_endpoint_file(to)
    assert (held.base_url, held.api_key, held.models) == (BASE_URL.rstrip("/"), KEY, ("claude-opus-5-6", "gemma4"))
    said = capsys.readouterr()
    probes = (out / node.PROBES).read_text(encoding="utf-8")
    assert json.loads(probes)["silent"]["ok"] is False
    for text in (said.out, said.err, probes):
        assert KEY not in text and "models.example.invalid" not in text
    # A file an earlier step left is never written over, whoever may read it.
    with pytest.raises(FileExistsError):
        _endpoint(tmp_path, monkeypatch, {"gemma4": True})


def test_no_model_that_answers_writes_no_file_and_ends_the_job(tmp_path, monkeypatch, capsys):
    code, _, to = _endpoint(tmp_path, monkeypatch, {"silent": False})
    assert code == 1 and not to.exists()
    assert "no model answered its probe" in capsys.readouterr().err
    monkeypatch.delenv(node.ENV_API_KEY)
    assert node.main(["endpoint", "--out", str(tmp_path / "out"), "--to", str(to)]) == 1 and not to.exists()


def _reported(tmp_path, monkeypatch, scope: dict, logs: str, ledgers: str = "grep: no such file\n") -> tuple[int, Path]:
    """``builds-report`` of what ``tmp_path/out`` holds, on a stack whose every
    log is *logs* and whose accounts' ledgers read as *ledgers*."""
    asked = []

    def run(command, **kwargs):
        asked.append(command[:4])
        return subprocess.CompletedProcess(command, 0, stdout=ledgers if "ledger" in command[-1] else logs)

    monkeypatch.setattr(node.subprocess, "run", run)
    out = tmp_path / "out"
    code = node.main(["builds-report", "--scope", str(_scope(tmp_path, scope)), "--out", str(out), "--project", "curio-ci-x"])
    assert asked == [["docker", "compose", "-p", "curio-ci-x"]] * 3
    return code, out


def _built(out: Path, model: str, name: str, **record) -> Path:
    folder = out / "results" / model / "eval-1" / name
    folder.mkdir(parents=True)
    (folder / "build.json").write_text(json.dumps({
        "fixtureId": name, "works": True, "parts": {"built": True, "ran": True, "drew": True}, "latencyMs": 60_000,
        "problems": [], "request": "Show me.", **record}), encoding="utf-8")
    return folder


def test_curio_s_logs_are_kept_scrubbed_and_a_file_that_holds_the_endpoint_is_removed(tmp_path, monkeypatch, capsys):
    """The report's step runs whatever the builds came to, and the uploads
    after it take whatever is there: so a leak goes before they do, and fails."""
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    out = tmp_path / "out"
    for name in BUILDS["builds"]:
        _built(out, "gemma4", name)
    (out / node.PROBES).write_text(json.dumps({"gemma4": {"ok": True, "seconds": 1.0}}), encoding="utf-8")
    logs = f"turn failed: 502 from {BASE_URL}chat with {KEY}\nthe model's own server gpu-07.models.internal:8000 is down\n"
    code, out = _reported(tmp_path, monkeypatch, BUILDS, logs)
    assert code == 0, capsys.readouterr().err
    for name in ("container.txt", "messages.txt"):
        kept = (out / "logs" / name).read_text(encoding="utf-8")
        assert "turn failed: 502 from" in kept and "is down" in kept
        assert not any(held in kept for held in (KEY, "models.example.invalid", "gpu-07"))
    leak = _built(out, "gemma4", "vega", request=f"Ask {BASE_URL}") / "build.json"
    code, out = _reported(tmp_path, monkeypatch, BUILDS, logs)
    assert code == 1 and not leak.exists()
    assert "1 file(s) held the key, the base URL or its host, and are gone" in capsys.readouterr().err
    assert (out / "results" / "gemma4" / "eval-1" / "widget" / "build.json").is_file()


def test_each_build_s_tokens_are_all_its_account_s_ledger_holds(tmp_path, monkeypatch):
    """Its own runs, the title no chat keeps a record of, and a run that was
    cut short before its chat had it; never another build's."""
    monkeypatch.setenv(node.ENV_BASE_URL, BASE_URL)
    monkeypatch.setenv(node.ENV_API_KEY, KEY)
    out = tmp_path / "out"
    _built(out, "gemma4", "widget", runs=[{"executionId": "e1"}], usage={"inputTokens": 1, "outputTokens": 1})
    _built(out, "gemma4", "image", runs=[{"executionId": "gone"}], usage={"inputTokens": 9, "outputTokens": 9})
    (out / node.PROBES).write_text(json.dumps({"gemma4": {"ok": True, "seconds": 1.0}}), encoding="utf-8")
    entries = [
        (7, {"kind": "reserve", "reservationId": "e1"}),
        (7, {"kind": "settle", "reservationId": "e1", "usage": {"inputTokens": 100, "outputTokens": 10, "cacheReadTokens": 40}}),
        (7, {"kind": "usage", "note": "title", "usage": {"inputTokens": 20, "outputTokens": 2}}),
        (7, {"kind": "settle", "reservationId": "e2", "usage": {"inputTokens": 5, "outputTokens": 1}}),
        (8, {"kind": "settle", "reservationId": "e3", "usage": {"inputTokens": 1000, "outputTokens": 1000}}),
    ]
    ledgers = "".join(f".curio/users/{account}/agents/ledger/2027-01-01.jsonl:{json.dumps(entry)}\n"
                      for account, entry in entries)
    _reported(tmp_path, monkeypatch, BUILDS, "ready\n", ledgers)
    used = {path.parent.name: json.loads(path.read_text(encoding="utf-8"))["usage"]
            for path in (out / "results").glob("*/*/*/build.json")}
    assert used == {"widget": {"inputTokens": 125, "outputTokens": 13, "cacheReadTokens": 40},
                    "image": {"inputTokens": 9, "outputTokens": 9}}
    assert "125 in (40 cached), 13 out" in (out / "summary.md").read_text(encoding="utf-8")


def test_a_capture_s_report_needs_no_endpoint_and_fails_for_a_shipped_dataflow_that_does_not_work(
        tmp_path, monkeypatch, capsys):
    for name in (node.ENV_BASE_URL, node.ENV_API_KEY):
        monkeypatch.setenv(name, "")
    capture, out = {**BUILDS, "capture": True}, tmp_path / "out"
    _built(out, node.NO_MODEL, "widget")
    _built(out, node.NO_MODEL, "image", works=False, parts={"built": True, "ran": True, "drew": False},
           problems=[{"part": "drew", "name": "Image", "error": "it shows nothing: No rows"}])
    code, out = _reported(tmp_path, monkeypatch, capture, "ready\n")
    assert code == 1 and "1 of the dataflows Curio ships do not work: image" in capsys.readouterr().err
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "| widget | yes | yes | yes | 1.0 |" in summary and "| image | no | yes | no | 1.0 |" in summary
    (out / "results" / node.NO_MODEL / "eval-1" / "image" / "build.json").unlink()
    code, _ = _reported(tmp_path, monkeypatch, capture, "ready\n")
    assert code == 1 and "1 of 2 have no result: image" in capsys.readouterr().err


def test_a_runner_s_lines_reach_the_log_scrubbed(capsys):
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.backend.app.agents.evaluation.report import scrub

    secrets = skill_evals.Endpoint(base_url=BASE_URL, api_key=KEY, model="gemma4").secrets()

    class Process:
        stdout = io.StringIO(f"[1/2] nodes/eval-1/with_skill/run-1 12.0s\nfailed on {BASE_URL} with {KEY}\n")

    node._stream(Process(), "gemma4", lambda text: scrub(text, values=secrets))
    printed = capsys.readouterr().out
    assert "[gemma4] [1/2] nodes/eval-1/with_skill/run-1 12.0s" in printed
    assert KEY not in printed and "models.example.invalid" not in printed
