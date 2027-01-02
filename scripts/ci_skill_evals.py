"""The steps of the Skill evaluations workflow (``.github/workflows/skill-evals.yml``).

- ``mask [--env NAME]``: on the runner, before anything prints, has GitHub mask
  the base URL's host and its host and port in the job's log, as it masks the
  secrets themselves. It prints only the ``::add-mask::`` commands GitHub reads.
  The URL is ``CURIO_EVAL_BASE_URL``'s, or the variable ``--env`` names: the
  Deploy workflow masks ``CURIO_DEPLOY_BASE_URL`` with it.
- ``previous --scope <file> --out <folder>``: on the runner, the per-model
  summaries of the newest finished run of this workflow on main that measured
  the scope's own set, from its ``skill-evals-summary`` artifact, or
  ``skill-evals-visual-summary`` for the visual set. The report compares with
  them. Nothing found is no failure.
- ``run --scope <file> --out <folder>``: in the CI image, or for the visual
  set on the runner with that image's Python, on the branch's own
  code. It reads the models from ``CURIO_EVAL_MODELS`` (a JSON list) and the
  endpoint from ``CURIO_EVAL_BASE_URL`` and ``CURIO_EVAL_API_KEY``.
  1. Each model is probed with one short request, and one that does not
     answer is not run. So is each model's grader, the first model of
     ``CURIO_EVAL_GRADER_MODEL`` that is not the model itself: a model whose
     grader does not answer its probe is not run, and a grader that answered
     grades even when its own answers have no grader.
  2. Each model that answered runs ``agent_eval.py skills --scope``, side by
     side, into ``results/<model>/``. Each runs ``CURIO_EVAL_JOBS`` workers,
     a number or a JSON object of a number per model, 4 when unset.
  3. The report (``scripts/skill_evals_report.py``) is written.
  4. Every file under the out folder is checked for the key, the base URL and
     its host.

  It fails on a probe that failed, a runner that failed, a run left in an
  error, a leak or a skill shown worse than main's last run. A scope that is a
  capture asks no model: it needs none of these variables, probes nothing and
  runs once.

The key and the base URL go to the runners in their environment only. No
output names either, and every line a runner prints is scrubbed of both
before it reaches the log. That line, and a failed probe's error, lose every
other host they name too (``skill_evals.without_hosts``), such as the model's
own server, which a gateway's error names. Each runner gets this process's
environment but the models and the jobs, so ``CURIO_SEARCH_URL``, the URL its
workers' web.search asks, and ``CURIO_EVAL_SEARCH``, the words its
``run.json`` names that search with, reach it as the workflow hands them to
the container.

Whole builds, which models make on a live Curio in a container of its own,
take three steps of their own, on the runner with that image's Python:

- ``endpoint --out <folder> --to <file>``: with the three variables above,
  probes each model and writes the file a hosted Curio reads its models from
  (``--llm-endpoint-file``), which only its owner reads, with those that
  answered. A capture, which asks no model, never runs it.
- ``build --scope <file> --out <folder> --backend <URL> --page <URL>``: has
  ``agent_eval.py run`` drive that Curio, a process for each model that
  answered, side by side, into ``results/<model>/``, or, for a capture, one
  process that runs the dataflows Curio ships (``--shipped``). It holds
  neither the key nor the base URL, and hands on neither.
- ``builds-report --scope <file> --out <folder> --project <name>``: whatever
  the builds came to, keeps the container's own logs under ``logs/``, scrubbed
  as a runner's lines are, counts each build's tokens from its account's
  ledger there, writes the report (``scripts/builds_report.py``), and removes
  every file that holds the key, the base URL or its host, which fails the
  run.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
#: Workers each model runs when CURIO_EVAL_JOBS does not say.
DEFAULT_JOBS = 4
#: What the probe asks, and how long it waits.
PROBE_MESSAGE = "Answer with the single word: ready."
PROBE_TIMEOUT_S = 90.0
PROBE_TRIES = 2
#: The artifact a run's per-model summaries go to, by the set it measured, and this workflow's file.
SUMMARY_ARTIFACTS = {"text": "skill-evals-summary", "visual": "skill-evals-visual-summary"}
WORKFLOW = "skill-evals.yml"
#: The name a capture's one run goes by, which asks no model (``skill_eval_runner._no_endpoint``).
NO_MODEL = "no-model"
#: The set of a scope of whole builds, and how many each model makes at once when CURIO_EVAL_JOBS does not say.
BUILDS, BUILDS_JOBS = "builds", "2"
#: What the steps of whole builds tell the next one: how each model's probe went, and how its builds ended.
PROBES, EXITS = "probes.json", "exits.json"
#: What API Settings calls the endpoint a build's Curio is given.
ENDPOINT_NAME = "Evaluation"

ENV_MODELS = "CURIO_EVAL_MODELS"
ENV_JOBS = "CURIO_EVAL_JOBS"
ENV_BASE_URL = "CURIO_EVAL_BASE_URL"
ENV_API_KEY = "CURIO_EVAL_API_KEY"
#: The benchmark's graders, which the workers read (``skill_eval_worker.ENV_GRADER``): one model, or a
#: JSON list of them in order, the best first. Each model is graded by the first that is not itself.
ENV_GRADER = "CURIO_EVAL_GRADER_MODEL"
#: What ``agent_eval.py run`` asks for before it asks a model anything (``live.LIVE_ENV_FLAG``).
LIVE = "CURIO_EVAL_LIVE"


def _say(text: str) -> None:
    print(text, flush=True)


# --- mask ----------------------------------------------------------------------------


def masks(base_url: str) -> list[str]:
    """What to mask of *base_url* besides the URL, a secret already: the URL
    without its last slash, its host and port, and its host."""
    parts = urlsplit(base_url.strip())
    found = [base_url.strip().rstrip("/"), parts.netloc, parts.hostname or ""]
    return sorted({value for value in found if value and value not in ("localhost", "127.0.0.1")},
                  key=len, reverse=True)


def cmd_mask(args) -> int:
    for value in masks(os.environ.get(getattr(args, "env", None) or ENV_BASE_URL, "")):
        print(f"::add-mask::{value}", flush=True)
    return 0


# --- previous ------------------------------------------------------------------------


def _api(url: str, token: str, *, raw: bool = False):
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    # Not sent on to where an artifact's download redirects, a signed URL of
    # its own that refuses a second credential.
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    return body if raw else json.loads(body)


def cmd_previous(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scope = json.loads(Path(args.scope).read_text(encoding="utf-8")) if args.scope else {}
    artifact = SUMMARY_ARTIFACTS[scope.get("set", "text")]
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GH_TOKEN", "")
    try:
        listing = _api(f"{api}/repos/{repo}/actions/workflows/{WORKFLOW}/runs?branch=main&status=completed"
                       "&per_page=20", token)
        for run in listing.get("workflow_runs") or []:
            artifacts = _api(f"{api}/repos/{repo}/actions/runs/{run['id']}/artifacts?name={artifact}",
                             token).get("artifacts") or []
            if not artifacts or artifacts[0].get("expired"):
                continue
            data = _api(artifacts[0]["archive_download_url"], token, raw=True)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = [name for name in archive.namelist() if name.endswith(".json") and "/" not in name]
                for name in names:
                    (out / name).write_bytes(archive.read(name))
            _say(f"compared with run {run['id']} of {run.get('created_at')}: {len(names)} model(s)")
            return 0
        _say("no earlier run of the skills on main to compare with")
    except Exception as exc:  # noqa: BLE001 - nothing to compare with is no failure
        _say(f"no earlier run to compare with: {type(exc).__name__}")
    return 0


# --- run -----------------------------------------------------------------------------


def models_from(value: str) -> list[str]:
    """The models a ``CURIO_EVAL_MODELS`` value lists, in its order."""
    try:
        found = json.loads(value or "[]")
    except ValueError:
        raise ValueError(f"{ENV_MODELS} must be a JSON list of model names") from None
    if not isinstance(found, list) or not all(isinstance(name, str) and name.strip() for name in found):
        raise ValueError(f"{ENV_MODELS} must be a JSON list of model names")
    return list(dict.fromkeys(name.strip() for name in found))


def graders_from(value: str) -> list[str]:
    """The graders a ``CURIO_EVAL_GRADER`` value names, the best first: one
    model's name, or a JSON list of them."""
    value = (value or "").strip()
    if not value.startswith(("[", "{")):
        return [value] if value else []
    try:
        found = json.loads(value)
    except ValueError:
        raise ValueError(f"{ENV_GRADER} must be a model's name or a JSON list of them") from None
    if not isinstance(found, list) or not all(isinstance(name, str) and name.strip() for name in found):
        raise ValueError(f"{ENV_GRADER} must be a model's name or a JSON list of them")
    return list(dict.fromkeys(name.strip() for name in found))


def grader_for(model: str, graders: list[str]) -> str | None:
    """Who grades *model*'s answers: the first of *graders* that is not
    *model*, since no model grades its own when another is named; None,
    when no other is named, for the model itself."""
    return next((grader for grader in graders if grader != model), None) if graders else None


def jobs_for(value: str, model: str) -> int:
    """How many workers *model* runs, from a ``CURIO_EVAL_JOBS`` value: a
    number for every model, or an object of a number per model (``default``
    for the others)."""
    value = (value or "").strip()
    if not value:
        return DEFAULT_JOBS
    found = json.loads(value)
    if isinstance(found, dict):
        found = found.get(model, found.get("default", DEFAULT_JOBS))
    if not isinstance(found, int) or isinstance(found, bool) or found < 1:
        raise ValueError(f"{ENV_JOBS} must be a whole number above 0, or an object of them per model")
    return found


def probe(model: str, base_url: str, api_key: str, scrub) -> dict:
    """Whether *model* answers one short request: ``ok``, the seconds it took, and the error it gave."""
    from openai import OpenAI

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=PROBE_TIMEOUT_S, max_retries=0)
    error = ""
    for attempt in range(1, PROBE_TRIES + 1):
        started = time.monotonic()
        try:
            client.chat.completions.create(model=model, messages=[{"role": "user", "content": PROBE_MESSAGE}],
                                           max_tokens=256)
            return {"ok": True, "seconds": round(time.monotonic() - started, 2), "attempts": attempt}
        except Exception as exc:  # noqa: BLE001 - every failure is the answer here
            status = getattr(exc, "status_code", None)
            error = scrub(f"{type(exc).__name__}{f' {status}' if status else ''}: {exc}")[:300]
        if attempt < PROBE_TRIES:
            time.sleep(15)
    return {"ok": False, "error": error, "attempts": PROBE_TRIES}


def _stream(process: subprocess.Popen, prefix: str, scrub) -> None:
    for line in process.stdout:
        print(f"[{prefix}] {scrub(line.rstrip())}", flush=True)


def _limits() -> str:
    """The container's memory limit and CPUs, for the log."""
    try:
        memory = Path("/sys/fs/cgroup/memory.max").read_text(encoding="utf-8").strip()
    except OSError:
        memory = "unknown"
    if memory.isdigit():
        memory = f"{int(memory) / 2**30:.1f} GiB"
    return f"memory limit {memory}, {os.cpu_count()} CPUs"


def _side_by_side(out: Path, calls: dict[str, tuple[list[str], dict]], scrub) -> dict[str, int]:
    """Run ``agent_eval.py`` for each model of *calls*, side by side, with its
    own arguments and environment, into ``results/<model>/``; each one's exit code."""
    sys.path.insert(0, str(HERE))
    import skill_evals_report as report

    processes: dict[str, subprocess.Popen] = {}
    threads = []
    for model, (arguments, env) in calls.items():
        folder = out / "results" / report.slug(model)
        folder.mkdir(parents=True, exist_ok=True)
        command = [sys.executable, str(REPO_ROOT / "utk_curio" / "tools" / "agent_eval.py"), *arguments,
                   "--out", str(folder)]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   encoding="utf-8", cwd=REPO_ROOT, env=env)
        processes[model] = process
        thread = threading.Thread(target=_stream, args=(process, report.slug(model), scrub), daemon=True)
        thread.start()
        threads.append(thread)
    exits = {model: process.wait() for model, process in processes.items()}
    for thread in threads:
        thread.join()
    return exits


def _environment(*without: str) -> dict:
    """This process's environment without the variables *without* names."""
    return {key: value for key, value in os.environ.items() if key not in without}


def _runners(out: Path, jobs: dict[str, int], own: dict[str, dict], scrub) -> dict[str, int]:
    """Run ``agent_eval.py skills --scope`` for each model of *own*, side by
    side, with *jobs* workers and variables of its own; each one's exit code."""
    env = _environment(ENV_MODELS, ENV_JOBS)
    return _side_by_side(out, {
        model: (["skills", "--scope", str(out / "scope.json"), "--jobs", str(jobs[model])], {**env, **variables})
        for model, variables in own.items()}, scrub)


def _ended(out: Path, runs: list, problems: list[str], passed: str) -> int:
    """Print the run's summary, then why it failed, or *passed*; the exit code."""
    import skill_evals_report as report

    _say((out / report.SUMMARY).read_text(encoding="utf-8"))
    if problems:
        print("FAILED:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    _say(f"passed: {sum(run.runs for run in runs)} runs{passed}")
    return 0


def cmd_run(args) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.backend.app.agents.evaluation.report import scrub as scrub_text

    sys.path.insert(0, str(HERE))
    import skill_evals_report as report

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scope = json.loads(Path(args.scope).read_text(encoding="utf-8"))
    (out / "scope.json").write_text(json.dumps(scope, indent=2) + "\n", encoding="utf-8")
    if scope.get("error"):
        print(f"FAILED: the run's scope could not be read: {scope['error']}", file=sys.stderr)
        return 1
    if scope.get("set") == BUILDS:
        print("FAILED: whole builds run in the workflow's own job for them, on a Curio in a container", file=sys.stderr)
        return 1
    run_url = os.environ.get("CURIO_EVAL_RUN_URL") or None
    if scope.get("capture"):
        exits = _runners(out, {NO_MODEL: jobs_for(os.environ.get(ENV_JOBS, ""), NO_MODEL)}, {NO_MODEL: {}}, str)
        runs, problems = report.build(out, [NO_MODEL], scope=scope, exits=exits, run_url=run_url)
        return _ended(out, runs, problems, ", with no model asked")
    base_url, api_key = os.environ.get(ENV_BASE_URL, "").strip(), os.environ.get(ENV_API_KEY, "").strip()
    if not base_url or not api_key:
        print(f"FAILED: {ENV_BASE_URL} and {ENV_API_KEY} are not set. A fork's branch gets no secrets: push it to "
              "this repository and start the Skill evaluations workflow by hand on it.", file=sys.stderr)
        return 1
    try:
        models = models_from(os.environ.get(ENV_MODELS, ""))
        jobs = {model: jobs_for(os.environ.get(ENV_JOBS, ""), model) for model in models}
        graders = graders_from(os.environ.get(ENV_GRADER, ""))
    except ValueError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    if not models:
        print(f"FAILED: the repository variable {ENV_MODELS} lists no model", file=sys.stderr)
        return 1
    secrets = skill_evals.Endpoint(base_url=base_url, api_key=api_key, model=models[0]).secrets()

    def scrub(text: str) -> str:
        return skill_evals.without_hosts(scrub_text(text, values=secrets))

    grader_of = {model: grader_for(model, graders) for model in models}
    asked = list(dict.fromkeys([*models, *(grader for grader in grader_of.values() if grader)]))
    said = "; ".join(f"{model} by {grader_of[model] or 'itself'}" for model in models)
    _say(f"{len(models)} model(s), each graded: {said}; "
         f"{len(scope.get('measures') or {})} skill(s) measured; {_limits()}")
    try:
        from openai import OpenAI

        listed = [one.id for one in OpenAI(api_key=api_key, base_url=base_url, timeout=30).models.list()]
        _say(scrub("offered: " + (", ".join(sorted(name for name in listed if "claude" in name or "curio" in name)) or "none")))
    except Exception as exc:  # noqa: BLE001 - a listing that fails keeps no model from being asked
        _say(scrub(f"offered: not listed, {type(exc).__name__}"))
    with ThreadPoolExecutor(max_workers=len(asked)) as pool:
        probes = dict(zip(asked, pool.map(lambda model: probe(model, base_url, api_key, scrub), asked)))
    for model, answer in probes.items():
        _say(f"probe {model}: " + (f"answered in {answer['seconds']} s" if answer["ok"]
                                   else f"FAILED, {answer['error']}"))
    # The probes as they came back: a grader that answered grades, even when
    # it is not run itself because its own grader did not answer.
    answered = {model: answer["ok"] for model, answer in probes.items()}
    for model, grader in grader_of.items():
        if grader and not answered[grader] and probes[model]["ok"]:
            # Every grade of its answers would fail: it does not run.
            probes[model] = {"ok": False, "error": f"its grader, {grader}, did not answer its probe"}

    exits = _runners(out, jobs, {model: {"CURIO_EVAL_MODEL": model, ENV_GRADER: grader_of[model] or ""}
                                 for model in models if probes[model]["ok"]}, scrub)
    runs, problems = report.build(out, models, scope=scope, probes=probes, exits=exits,
                                  previous=Path(args.previous) if args.previous else None, run_url=run_url)
    endpoint = skill_evals.Endpoint(base_url=base_url, api_key=api_key, model=models[0])
    leaked = skill_evals.leaks(out, endpoint)
    if leaked:
        problems.append(f"{len(leaked)} file(s) hold the key, the base URL or its host: {', '.join(leaked[:5])}")
    return _ended(out, runs, problems, f" on {len(runs)} model(s), no file holds the endpoint")


# --- whole builds ---------------------------------------------------------------------


def _endpoint():
    """The endpoint this step's environment names, or None when it names none."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    base_url, api_key = os.environ.get(ENV_BASE_URL, "").strip(), os.environ.get(ENV_API_KEY, "").strip()
    return skill_evals.Endpoint(base_url=base_url, api_key=api_key, model="") if base_url and api_key else None


def _scrubber(endpoint):
    """What takes *endpoint*, when there is one, and every host out of a text."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.backend.app.agents.evaluation.report import scrub as scrub_text

    secrets = endpoint.secrets() if endpoint else None
    return lambda text: skill_evals.without_hosts(scrub_text(text, values=secrets))


def cmd_endpoint(args) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    endpoint, out = _endpoint(), Path(args.out)
    if endpoint is None:
        print(f"FAILED: {ENV_BASE_URL} and {ENV_API_KEY} are not set", file=sys.stderr)
        return 1
    try:
        models = models_from(os.environ.get(ENV_MODELS, ""))
    except ValueError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    scrub = _scrubber(endpoint)
    with ThreadPoolExecutor(max_workers=max(1, len(models))) as pool:
        probes = dict(zip(models, pool.map(lambda model: probe(model, endpoint.base_url, endpoint.api_key, scrub), models)))
    for model, answer in probes.items():
        _say(f"probe {model}: " + (f"answered in {answer['seconds']} s" if answer["ok"] else f"FAILED, {answer['error']}"))
    out.mkdir(parents=True, exist_ok=True)
    (out / PROBES).write_text(json.dumps(probes, indent=2) + "\n", encoding="utf-8")
    answered = [model for model in models if probes[model]["ok"]]
    if not answered:
        print("FAILED: no model answered its probe", file=sys.stderr)
        return 1
    # Its owner's alone from the first byte on.
    with os.fdopen(os.open(args.to, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as sink:
        sink.write(f"[{ENDPOINT_NAME}]\nbase_url={endpoint.base_url}\napi_key={endpoint.api_key}\n"
                   f"models={','.join(answered)}\n")
    return 0


def _builders(scope: dict, probes: dict, backend: str, page: str) -> dict[str, tuple[list[str], dict]]:
    """The arguments and the environment of ``agent_eval.py`` for each model
    that builds *scope*'s requests, or for a capture's one run, which asks none.
    Neither holds the endpoint, whatever this step's environment does."""
    held = _environment(ENV_MODELS, ENV_JOBS, ENV_BASE_URL, ENV_API_KEY, LIVE)
    jobs = os.environ.get(ENV_JOBS, "").strip() or BUILDS_JOBS
    shared = ["run", "--backend-url", backend, "--page", page, "--sign-up", "--tier", "T0,T1,T2,T3",
              "--only", ",".join(scope["builds"])]
    if scope.get("capture"):
        return {NO_MODEL: ([*shared, "--shipped", "--jobs", str(jobs_for(jobs, NO_MODEL))], held)}
    return {model: ([*shared, "--model", model, "--jobs", str(jobs_for(jobs, model))], {**held, LIVE: "1"})
            for model, answer in probes.items() if answer.get("ok")}


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def cmd_build(args) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    out, scope = Path(args.out), _read(Path(args.scope))
    if scope.get("error") or scope.get("set") != BUILDS:
        print(f"FAILED: the scope asks for no builds: {scope.get('error') or scope.get('measure')}", file=sys.stderr)
        return 1
    calls = _builders(scope, _read(out / PROBES), args.backend, args.page)
    _say(f"{len(scope['builds'])} build(s) of {', '.join(calls)}")
    exits = _side_by_side(out, calls, _scrubber(None))
    (out / EXITS).write_text(json.dumps(exits, indent=2) + "\n", encoding="utf-8")
    return 1 if any(exits.values()) else 0


def _compose(project: str, *command: str) -> list[str]:
    """The lines ``docker compose`` answers *command* with for *project*, its errors among them."""
    return subprocess.run(["docker", "compose", "-p", project, *command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", cwd=REPO_ROOT).stdout.splitlines()


def _keep_logs(out: Path, project: str, scrub) -> None:
    """The log of *project*'s Curio and the messages it keeps in its state
    folder, each line scrubbed, under ``logs/``."""
    (out / "logs").mkdir(parents=True, exist_ok=True)
    for name, command in (("container.txt", ["logs", "--no-color", "--no-log-prefix", "curio"]),
                          ("messages.txt", ["exec", "-T", "curio", "cat", ".curio/messages.log"])):
        (out / "logs" / name).write_text(
            "".join(f"{scrub(line)}\n" for line in _compose(project, *command)), encoding="utf-8")


def _count_every_token(out: Path, project: str) -> None:
    """Give each build of *out* what its account used in all, as the account's
    ledger on *project*'s Curio says (``agents/repositories/ledger.py``). Each
    build has an account of its own, and the ledger holds every request made
    for it, also those no chat keeps: the conversation's title, the checks of
    what a model can do, and a run that was cut short."""
    from utk_curio.backend.app.agents.repositories import ledger

    accounts: dict[str, list] = {}
    for line in _compose(project, "exec", "-T", "curio", "sh", "-c", "grep -H '' .curio/users/*/agents/ledger/*.jsonl"):
        file, _, entry = line.partition(".jsonl:")
        with contextlib.suppress(ValueError):
            accounts.setdefault(file.rpartition("/")[0], []).append(json.loads(entry))
    spent = {entry.get("reservationId"): entries for entries in accounts.values() for entry in entries}
    for path in (out / "results").glob("*/*/*/build.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        entries = next((spent[run["executionId"]] for run in record.get("runs") or [] if run["executionId"] in spent), None)
        if entries is not None:
            record["usage"] = ledger._aggregate(entries)["usage"]
            path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def cmd_builds_report(args) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    sys.path.insert(0, str(HERE))
    import builds_report

    from utk_curio.backend.app.agents.evaluation import skill_evals

    out, scope, endpoint = Path(args.out), _read(Path(args.scope)), _endpoint()
    out.mkdir(parents=True, exist_ok=True)
    if scope.get("error"):
        print(f"FAILED: the run's scope could not be read: {scope['error']}", file=sys.stderr)
        return 1
    probes = _read(out / PROBES)
    try:
        _keep_logs(out, args.project, _scrubber(endpoint))
        _count_every_token(out, args.project)
        runs, problems = builds_report.build(
            out, [NO_MODEL] if scope.get("capture") else list(probes), scope=scope, probes=probes,
            exits=_read(out / EXITS), run_url=os.environ.get("CURIO_EVAL_RUN_URL") or None)
    finally:
        # Even when the report could not be written: the next steps upload what is here.
        leaked = skill_evals.leaks(out, endpoint) if endpoint else []
        for name in leaked:
            (out / name).unlink()
    if leaked:
        problems.append(f"{len(leaked)} file(s) held the key, the base URL or its host, and are gone: {', '.join(leaked[:5])}")
    if (out / "summary.md").is_file():
        _say((out / "summary.md").read_text(encoding="utf-8"))
    for problem in problems:
        print(f"FAILED: {problem}", file=sys.stderr)
    if not problems:
        _say(f"passed: {sum(run.works for run in runs)} of {sum(len(run.asked) for run in runs)} work"
             + ("" if endpoint else ", with no model asked"))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    mask = sub.add_parser("mask", help="mask the base URL's host in the job's log")
    mask.add_argument("--env", default=ENV_BASE_URL, help=f"the variable holding the base URL (default {ENV_BASE_URL})")
    mask.set_defaults(func=cmd_mask)
    previous = sub.add_parser("previous", help="fetch main's last per-model summaries")
    previous.add_argument("--scope", default=None, help="the run's scope, which names their set (default: text)")
    previous.add_argument("--out", required=True)
    previous.set_defaults(func=cmd_previous)
    run = sub.add_parser("run", help="probe, run and report every model")
    run.add_argument("--scope", required=True)
    run.add_argument("--out", required=True)
    run.add_argument("--previous", default=None)
    run.set_defaults(func=cmd_run)
    endpoint = sub.add_parser("endpoint", help="probe each model and write the file a hosted Curio reads them from")
    endpoint.add_argument("--out", required=True)
    endpoint.add_argument("--to", required=True, help="the file, which must not be there yet")
    endpoint.set_defaults(func=cmd_endpoint)
    build = sub.add_parser("build", help="have each model that answered build the scope's requests")
    build.add_argument("--scope", required=True)
    build.add_argument("--out", required=True)
    build.add_argument("--backend", required=True, help="the address of the Curio's backend")
    build.add_argument("--page", required=True, help="the address of its page")
    build.set_defaults(func=cmd_build)
    builds = sub.add_parser("builds-report", help="keep the Curio's logs, write the report and scan what is kept")
    builds.add_argument("--scope", required=True)
    builds.add_argument("--out", required=True)
    builds.add_argument("--project", required=True, help="the Curio's compose project")
    builds.set_defaults(func=cmd_builds_report)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
