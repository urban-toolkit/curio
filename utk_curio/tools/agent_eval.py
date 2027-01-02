#!/usr/bin/env python3
"""Run the example-derived agent evaluation against a live Curio (memo dev/121).

    export CURIO_EVAL_LIVE=1
    python -m utk_curio.tools.agent_eval run \
        --backend-url http://localhost:5002 --token "$CURIO_EVAL_TOKEN" \
        --tier T0,T1

    python -m utk_curio.tools.agent_eval list
    python -m utk_curio.tools.agent_eval export --split validation --out eval.jsonl

    python utk_curio/tools/agent_eval.py skills --pilot --out ../skill-evals
    python utk_curio/tools/agent_eval.py benchmark compare <a> <b>

``skills`` evaluates the skills Curio ships as agentskills.io describes, each
from its ``evals/evals.json``, against the endpoint the variables
``CURIO_EVAL_BASE_URL``, ``CURIO_EVAL_API_KEY`` and ``CURIO_EVAL_MODEL`` name,
with no web stack (``skill_eval_runner.py``, EXTENDING's "Evaluating a
skill").

What comes out is an **evaluation report**, not a gate: ``report.json`` carries
``isReleaseGate: false`` and ``report.md`` says so in its header. Nothing in
Curio passes or fails because of these numbers, and the first thing to do with a
low score is read the transcript the report kept. Without ``--out``, the
reports go to ``eval/`` in Curio's state directory: ``.curio/`` in the folder
the tool runs from, or ``CURIO_STATE_DIR``. Each fixture's own
``build.json`` is written in a folder beside them as it ends.

With ``--page`` the built dataflow is opened in Chrome, and ``build.json`` says
whether it **works**: every node that runs finished and every chart, map and
Simple View drew something (``evaluation/builds.py``). ``--shipped`` does the
same to the dataflow Curio ships for each fixture, and asks no model.

``run`` never reads a provider key. Which model answers is whatever the
evaluation account saved in API Settings; the report records the provider type,
the base URL's host and the model name. Every transcript byte is scrubbed before
it is written. ``skills`` reads its endpoint from its three variables, and
writes none of them but the model's name.

Cost is not computed unless you supply a rate (``--price-per-mtoken IN,OUT``),
and then it is labelled as yours -- Curio has no price table and will not invent
one.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from utk_curio import shipped
from utk_curio.backend.app.agents.evaluation import export as export_mod
from utk_curio.backend.app.agents.evaluation import live as live_mod
from utk_curio.backend.app.agents.evaluation.canonical import TemplateFacts
from utk_curio.backend.app.agents.evaluation.fixtures import (
    fixture_paths,
    load_fixture,
)
from utk_curio.backend.app.agents.evaluation.report import (
    RunReport,
    new_run_id,
)
from utk_curio.backend.app.common.user_storage import curio_root
from utk_curio.tools import skill_benchmark, skill_eval_runner

#: The folder of Curio's state directory ``run`` writes its reports to when no
#: ``--out`` is given.
EVAL_FOLDER = "eval"


def template_index() -> dict:
    """Manifest facts for every template in this checkout's package catalog.

    Read from ``packages/*/manifest.json`` -- the same source the schema suite
    and the deterministic harness read, so no second table of node kinds
    exists anywhere (``DEC-062``).
    """
    index: dict = {}
    for manifest_path in sorted(shipped.path("packages").glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        package_id = str(manifest.get("id") or "")
        for template in manifest.get("templates") or []:
            template_id = str(template.get("id") or "")
            if not package_id or not template_id:
                continue
            index[f"{package_id}/{template_id}"] = TemplateFacts(
                template_id=template_id,
                category=str(template.get("category") or "computation"),
                engine=str(template.get("engine") or "python"),
                editor=str(template.get("editor") or "code"),
                has_code=bool(template.get("hasCode")),
                has_grammar=bool(template.get("hasGrammar")),
                behavior=template.get("behavior"),
                backend_handler=template.get("backendHandler"),
                loads_dataset=bool(template.get("loadsDataset")),
                view=bool(template.get("view")),
            )
    return index


def load_all(fixtures_root: Path | None = None) -> list:
    return [load_fixture(path) for path in fixture_paths(fixtures_root)]


def _examples_for(fixtures) -> dict:
    out: dict = {}
    for fixture in fixtures:
        out[fixture.fixture_id] = json.loads(
            fixture.source_path.read_text(encoding="utf-8")
        )
    return out


def cmd_list(args) -> int:
    fixtures = load_all(args.fixtures)
    print(f"{len(fixtures)} fixtures")
    print(f"{'fixture':44s} {'tier':5s} {'split':11s} review     needs")
    for fixture in fixtures:
        print(
            f"{fixture.fixture_id:44s} {fixture.tier:5s} {fixture.split:11s} "
            f"{fixture.review_status:10s} {','.join(fixture.needs) or '-'}"
        )
    summary = export_mod.split_summary(fixtures)
    print()
    for split, counts in summary.items():
        print(f"{split:11s} total {counts['total']:3d}  approved {counts['approved']:3d}")
    return 0


#: The agent an evaluation attaches, and so the one a measured model runs as.
_BUILDER = "agent.curio.dataflow-builder"


def _curio_pick(listing: dict, model: str) -> str | None:
    """The choice of *model* on the first of this Curio's endpoints that lists
    it (``curio:["<endpoint>","<model>"]``, as the server writes one), or None."""
    for endpoint in (listing.get("deployment") or {}).get("endpoints") or []:
        if model in (endpoint.get("models") or []):
            pair = json.dumps([endpoint.get("name"), model], separators=(",", ":"), ensure_ascii=False)
            return "curio:" + pair
    return None


def _switch_to_model(client, model: str, tag: str) -> tuple[str | None, str | None]:
    """Choose *model* for the evaluation account's Dataflow Builder; return
    ``(its previous choice, temporary configuration id or None)``.

    This is how a model that is not active gets measured at all: the Builder
    answers with what is chosen for it, so evaluating another model means
    choosing one that names it for the duration. A model this Curio's own
    endpoints list is chosen as it is. Otherwise a copy is made server-side
    from the configuration the Builder answers with now, so this tool never
    reads a key. The caller restores the choice, and removes a copy, in a
    ``finally``.
    """
    listing = client.json("/api/agents/llm")
    builder = next(
        (row for row in listing.get("agents") or [] if row.get("id") == _BUILDER), {}
    )
    previous = builder.get("choice")
    answering = (builder.get("answers") or {}).get("configId")
    pick = _curio_pick(listing, model)
    if pick and not answering:
        client.json("/api/agents/llm/assignments", method="PUT", payload={_BUILDER: pick})
        return previous, None
    if not answering:
        raise live_mod.LiveEvalRefused(
            "the evaluation account has no LLM configuration to evaluate a model "
            "on; add one in API Settings first"
        )
    created = client.json(
        f"/api/agents/llm/configs/{answering}/duplicate", method="POST",
        payload={"label": f"agent_eval {tag}", "model": model},
    )["config"]
    client.json("/api/agents/llm/assignments", method="PUT", payload={_BUILDER: created["id"]})
    return previous, created["id"]


def _signs_up(base_url: str, model: str):
    """What signs in a new account for each fixture, whose agents all answer
    with *model*, one of this Curio's own, or with its default when it is empty."""
    def account():
        client = live_mod.new_account(base_url)
        if model:
            pick = _curio_pick(client.json("/api/agents/llm"), model)
            if pick is None:
                raise live_mod.LiveEvalRefused(f"no endpoint of this Curio lists the model {model!r}")
            # The Builder's, and the default of every agent it hands work to.
            client.json("/api/agents/llm/assignments", method="PUT", payload={_BUILDER: pick})
            client.json("/api/agents/llm/default", method="PUT", payload={"configId": pick})
        return client

    return account


def _folder(out: Path, record) -> Path:
    """Where what came of *record*'s fixture is kept: ``build.json`` and the picture of its page."""
    folder = out / (record.fixture_id if record.attempt == 1 else f"{record.fixture_id}-{record.attempt}")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _keeper(out: Path):
    """What writes each fixture under *out* as it ends, and says how it ended."""
    def kept(record) -> None:
        (_folder(out, record) / "build.json").write_text(
            json.dumps(record.as_dict(), indent=2) + "\n", encoding="utf-8")
        said = {True: "works", False: "does not work", None: "could not be judged"}[record.works]
        print(f"{record.fixture_id}: {said} ({record.latency_ms // 1000} s)", flush=True)
        for problem in record.problems:
            first = str(problem["error"]).strip().splitlines()[-1][:300]
            print(f"  {problem['part']}, {problem.get('name') or 'the dataflow'}: {first}", flush=True)
        if record.error or record.fault:
            print(f"  {record.error or record.fault}", flush=True)

    return kept


def _looker(tab, out: Path):
    """What opens a dataflow in *tab*, one at a time, presses its Run all and
    keeps the page under *out* (``live.LiveRun.look``). A tab that does not come
    to that is tried once more, in a new browser."""
    from utk_curio.tools.skill_eval_tab import Fault

    one_at_a_time = threading.Lock()

    def look(record, project_id: str, token: str, names, ended) -> dict:
        with one_at_a_time:
            for _ in range(2):
                found: dict = {}
                try:
                    tab.open(project_id, token, names, ())
                    found["shown"] = tab.run_all()
                    found["run"] = ended()
                except Fault as fault:
                    found = {"fault": str(fault)}
                finally:
                    found["said"] = tab.picture(_folder(out, record) / "page.png", whole=True)
                    with contextlib.suppress(Fault):  # one that does not close is ended
                        tab.close(browser="fault" in found)
                if "fault" not in found:
                    break
            return found

    return look


def cmd_run(args) -> int:
    try:
        if not args.shipped:
            live_mod.require_opt_in()
    except live_mod.LiveEvalRefused as refusal:
        # A refusal is an answer, not a crash: an operator who forgot the flag
        # should read one sentence, not a traceback.
        print(f"refused: {refusal}", file=sys.stderr)
        return 3
    if not args.token and not args.sign_up:
        print(
            "a token for the evaluation account is required (--token, or "
            "CURIO_EVAL_TOKEN), or --sign-up for a new account; run never "
            "reads a provider key",
            file=sys.stderr,
        )
        return 2
    fixtures = [
        fixture for fixture in load_all(args.fixtures)
        if not args.only or fixture.fixture_id in set(args.only.split(","))
    ]
    tiers = tuple(t.strip() for t in args.tier.split(",") if t.strip())
    price = None
    if args.price_per_mtoken:
        parts = args.price_per_mtoken.split(",")
        if len(parts) != 2:
            print("--price-per-mtoken takes IN,OUT", file=sys.stderr)
            return 2
        price = (float(parts[0]), float(parts[1]))

    report = RunReport(run_id=new_run_id(), mode="live", price_per_mtoken=price)
    client = live_mod.HttpClient(base_url=args.backend_url, token=args.token or "")
    tab = None
    if args.page:
        from utk_curio.tools import skill_eval_tab

        tab = skill_eval_tab.Tab(args.page.rstrip("/"), args.backend_url.rstrip("/"))
    folder = Path(args.out) / report.run_id
    run = live_mod.LiveRun(
        client=client,
        templates=template_index(),
        report=report,
        attempts_per_fixture=max(1, args.attempts),
        include_external=args.include_external,
        tiers=tiers,
        jobs=args.jobs,
        shipped=args.shipped,
        model=args.model,
        account=_signs_up(args.backend_url, "" if args.shipped else args.model) if args.sign_up else None,
        look=_looker(tab, folder) if tab else None,
        kept=_keeper(folder),
    )
    previous_choice = None
    temporary_id = None
    switched = False
    try:
        if args.model and not args.sign_up and not args.shipped:
            previous_choice, temporary_id = _switch_to_model(client, args.model, report.run_id)
            switched = True
            report.notes.append(
                f"evaluated model {args.model!r} through a temporary choice "
                "for the Dataflow Builder (previous choice: "
                f"{previous_choice or 'none, it followed the default'})"
            )
        run.run(fixtures, examples=_examples_for(fixtures))
    except live_mod.LiveEvalRefused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 3
    finally:
        if tab:
            with contextlib.suppress(skill_eval_tab.Fault):
                tab.close(browser=True)
        if switched:
            try:
                client.json(
                    "/api/agents/llm/assignments", method="PUT",
                    payload={_BUILDER: previous_choice},
                )
                if temporary_id is not None:
                    client.json(f"/api/agents/llm/configs/{temporary_id}", method="DELETE")
            except Exception as exc:  # noqa: BLE001 - say so, do not hide it
                removal = f" and remove {temporary_id}" if temporary_id is not None else ""
                print(
                    "WARNING: could not restore the Dataflow Builder's choice "
                    f"({previous_choice or 'none, it followed the default'}) on the "
                    f"evaluation account{removal}: {exc}. Do it in API Settings.",
                    file=sys.stderr,
                )

    print(f"{sum(record.works is True for record in report.attempts)} of {len(report.attempts)} work, kept in {folder}")
    if args.shipped:
        # Nothing was built, so there is nothing to score.
        return 0
    json_path, markdown_path = report.write(Path(args.out))
    print(markdown_path.read_text(encoding="utf-8"))
    print(f"\nwrote {json_path}\nwrote {markdown_path}")
    return 0


def cmd_export(args) -> int:
    fixtures = load_all(args.fixtures)
    try:
        rows = export_mod.rows_for_split(
            fixtures,
            split=args.split,
            require_approved=not args.include_unapproved,
        )
    except export_mod.ExportRefused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 3
    if not rows:
        print(f"nothing to export for split {args.split!r}", file=sys.stderr)
        return 1
    written = export_mod.write_jsonl(rows, Path(args.out))
    print(f"wrote {written} rows to {args.out} (split {args.split})")
    print("This file is data. Nothing in Curio trains a model on it.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent_eval", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--fixtures", type=Path, default=None,
                        help="fixture root (default: docs/examples/prompts)")
    sub = parser.add_subparsers(dest="command", required=True)

    listing = sub.add_parser("list", help="show the fixtures and their splits")
    listing.set_defaults(func=cmd_list)

    run = sub.add_parser("run", help="evaluate against a running Curio (opt-in)")
    run.add_argument("--backend-url", default="http://localhost:5002")
    run.add_argument("--token", default=None,
                     help="bearer token for the evaluation account "
                          "(or CURIO_EVAL_TOKEN)")
    run.add_argument("--sign-up", action="store_true",
                     help="build each fixture in a new account of its own, in place of --token's")
    run.add_argument("--page", default="",
                     help="the address of the running Curio's page, to open each dataflow in Chrome there, press "
                          "its Run all and say whether it works (needs Chrome, Playwright and a GPU)")
    run.add_argument("--shipped", action="store_true",
                     help="run and open the dataflow Curio ships for each fixture, with no model asked")
    run.add_argument("--jobs", type=int, default=2, help="how many fixtures to build at once (default: 2)")
    run.add_argument("--tier", default="T0,T1")
    run.add_argument("--only", default="", help="comma-separated fixture ids")
    run.add_argument("--attempts", type=int, default=1)
    run.add_argument("--include-external", action="store_true",
                     help="also run fixtures needing the network or a GPU")
    run.add_argument("--price-per-mtoken", default="",
                     help="IN,OUT rate for an operator-supplied cost estimate")
    run.add_argument("--out", type=Path, default=curio_root() / EVAL_FOLDER)
    run.add_argument("--model", default="",
                     help="evaluate this model instead of the one the Dataflow "
                          "Builder runs on (a temporary configuration chosen for it, "
                          "always restored)")
    run.set_defaults(func=cmd_run)

    exporter = sub.add_parser(
        "export", help="write prompt -> expected pairs for one split"
    )
    exporter.add_argument("--split", required=True,
                          choices=list(export_mod.SPLITS))
    exporter.add_argument("--out", type=Path, required=True)
    exporter.add_argument("--include-unapproved", action="store_true",
                          help="export prompts a person has not reviewed")
    exporter.set_defaults(func=cmd_export)

    skill_eval_runner.add_parser(sub)
    skill_benchmark.add_parser(sub)
    return parser


def main(argv: list | None = None) -> int:
    import os

    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "token", None) is None:
        args.token = os.environ.get("CURIO_EVAL_TOKEN")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
