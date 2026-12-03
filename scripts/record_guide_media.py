#!/usr/bin/env python3
"""Record the guide's scenes on CI and fetch what they made.

Dispatches the Full stack build (.github/workflows/docker-compose.yml) with
guide_media=<value>, and gpu_pool=<on> when given; finds the run it started
(the URL gh prints, else the one dispatch of the workflow on the ref since
then); waits for it, asking every 60 s; downloads each guide-media-<machine>
artifact into <out>/<machine>/; and prints the run's URL and where the files
went. With --keep-actions, the actions.json of each scene that passed
becomes the checkout's utk_curio/backend/tests/test_frontend/tour_actions/
<scene>.json, which the next recording's take 1 plays.

The standard library and the gh CLI only:

    python scripts/record_guide_media.py "scenes canvas" --on arcade --out ~/guide-takes
    python scripts/record_guide_media.py "scenes autark" --out ~/guide-takes --keep-actions

Exits 1 when the run did not succeed, once its files are down.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

WORKFLOW = "docker-compose.yml"
REPO_ROOT = Path(__file__).resolve().parent.parent
ACTIONS_DIR = REPO_ROOT / "utk_curio" / "backend" / "tests" / "test_frontend" / "tour_actions"
ARTIFACT = "guide-media-"
RUN_URL = re.compile(r"https://\S+/actions/runs/(\d+)")
POLL_S = 60
FIND_S = 180


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("value", help='the guide_media input, such as "scenes canvas autark"')
    parser.add_argument("--on", choices=("arcade", "utk"), help="the GPU runners to record on (gpu_pool)")
    parser.add_argument("--ref", default="test/guide-recorder", help="the branch whose workflow runs")
    parser.add_argument("--out", required=True, type=Path, help="where each machine's files go")
    parser.add_argument("--keep-actions", action="store_true",
                        help="copy each passing scene's actions.json into the checkout's tour_actions/")
    parser.add_argument("--gh", default="gh", help="the gh CLI to call")
    parser.add_argument("--repo", help="OWNER/REPO, when not the checkout's own")
    parser.add_argument("--run", type=int, help="a run already started: wait for it and fetch its files")
    return parser.parse_args(argv)


def gh(opts: argparse.Namespace, args: list[str], *, with_errors: bool = False) -> str:
    """What gh prints; with *with_errors*, what it prints to stderr too."""
    env = dict(os.environ)
    if opts.repo:
        env["GH_REPO"] = opts.repo
    done = subprocess.run([opts.gh, *args], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"{opts.gh} {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()[-1500:]}")
    return done.stdout + (done.stderr if with_errors else "")


def stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def dispatch(opts: argparse.Namespace) -> tuple[int | None, datetime]:
    """The dispatch, and the run's id when gh names it."""
    since = datetime.now(timezone.utc)
    args = ["workflow", "run", WORKFLOW, "--ref", opts.ref, "-f", f"guide_media={opts.value}"]
    if opts.on:
        args += ["-f", f"gpu_pool={opts.on}"]
    said = gh(opts, args, with_errors=True)
    found = RUN_URL.search(said)
    return (int(found.group(1)) if found else None), since


def find_run(opts: argparse.Namespace, since: datetime) -> int:
    """The run a dispatch started when gh did not say: the one dispatch of the
    workflow on the ref created since then. Two or more is a question only
    the caller can answer (--run)."""
    deadline = time.monotonic() + FIND_S
    while True:
        listed = json.loads(gh(opts, ["run", "list", "--workflow", WORKFLOW, "--branch", opts.ref, "--event",
                                      "workflow_dispatch", "--limit", "20", "--json", "databaseId,createdAt,url"]))
        runs = [run for run in listed
                if datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00")) >= since - timedelta(seconds=30)]
        if len(runs) == 1:
            return int(runs[0]["databaseId"])
        if len(runs) > 1:
            raise SystemExit(f"{len(runs)} dispatches of {WORKFLOW} on {opts.ref} began since {since:%H:%M:%S} UTC: "
                             f"{[run['url'] for run in runs]}; name yours with --run")
        if time.monotonic() > deadline:
            raise SystemExit(f"no dispatch of {WORKFLOW} on {opts.ref} began within {FIND_S} s of ours")
        time.sleep(10)


def wait(opts: argparse.Namespace, run_id: int) -> dict:
    """The run, once it has completed."""
    while True:
        run = json.loads(gh(opts, ["run", "view", str(run_id), "--json", "status,conclusion,url"]))
        if run.get("status") == "completed":
            return run
        print(f"{stamp()} run {run_id}: {run.get('status')}", flush=True)
        time.sleep(POLL_S)


def download(opts: argparse.Namespace, run_id: int) -> dict[str, Path]:
    """Each guide-media-<machine> artifact of the run, in <out>/<machine>/."""
    names = gh(opts, ["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/artifacts", "--paginate",
                      "--jq", ".artifacts[] | select(.expired | not) | .name"]).split()
    got: dict[str, Path] = {}
    for name in sorted(n for n in names if n.startswith(ARTIFACT)):
        machine = name[len(ARTIFACT):]
        folder = opts.out / machine
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        gh(opts, ["run", "download", str(run_id), "-n", name, "-D", str(folder)])
        got[machine] = folder
    return got


def keep_actions(folder: Path) -> tuple[list[Path], list[str]]:
    """Each passing scene's actions.json, as the checkout's action file."""
    kept, left = [], []
    for actions in sorted(folder.glob("*/actions.json")):
        scene = actions.parent.name
        try:
            passes = json.loads((actions.parent / "scores.json").read_text()).get("passes")
        except (OSError, ValueError):
            passes = False
        if not passes:
            left.append(f"{scene} (its scores.json does not pass)")
            continue
        ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
        dest = ACTIONS_DIR / f"{scene}.json"
        shutil.copyfile(actions, dest)
        kept.append(dest)
    return kept, left


def main(argv: list[str]) -> int:
    opts = parse_args(argv)
    opts.out = opts.out.expanduser().resolve()
    if opts.run:
        run_id = opts.run
    else:
        run_id, since = dispatch(opts)
        if run_id is None:
            run_id = find_run(opts, since)
    url = json.loads(gh(opts, ["run", "view", str(run_id), "--json", "url"]))["url"]
    print(f"{stamp()} run {run_id}: {url}", flush=True)
    run = wait(opts, run_id)
    print(f"{stamp()} run {run_id} {run.get('conclusion')}: {url}", flush=True)
    got = download(opts, run_id)
    if not got:
        print(f"the run left no {ARTIFACT}* artifact", flush=True)
    for machine, folder in got.items():
        print(f"{machine}: {folder}", flush=True)
        summary = folder / "summary.json"
        if summary.exists():
            for part, numbers in json.loads(summary.read_text()).items():
                print(f"  {part}: passes={numbers.get('passes')} failing={numbers.get('failing')}", flush=True)
        if opts.keep_actions:
            kept, left = keep_actions(folder)
            for path in kept:
                print(f"  kept {path.relative_to(REPO_ROOT)}", flush=True)
            for why in left:
                print(f"  not kept: {why}", flush=True)
    return 0 if run.get("conclusion") == "success" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
