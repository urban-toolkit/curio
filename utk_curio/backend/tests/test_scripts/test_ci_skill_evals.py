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
    assert "dispatch the Full stack build on it with skill_evals" in capsys.readouterr().err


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
