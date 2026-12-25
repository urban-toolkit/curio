"""``curio examples``: run the dataflows Curio ships, whose results everyone who
opens them sees (``docs/DEPLOYMENT.md``, "Curio's dataflows").

They run as Curio's own account, which nobody signs in to. So the command makes
its own sign-in in the database, and runs where Curio does, in the folder Curio
was started in: on a hosted stack, in its container. The rest it asks over the
calls ``curio dataflow`` makes.
"""

import argparse
import logging
import sys
import textwrap
import time
from contextlib import contextmanager
from datetime import timedelta
from urllib.error import HTTPError

from utk_curio.cli import dataflow

#: The runs one account may have going at once (``backend/app/runs/jobs.py``).
AT_ONCE = 2
#: The statuses of a run the server has not ended.
GOING = ("queued", "running")
#: The statuses of a step no page has run yet: one only a browser runs, and one below it.
LEFT = ("browser", "waiting")
#: A start refused for now: the dataflow runs already, or its account runs all it may at once.
BUSY = (409, 429)
#: The longest a server may answer nothing before the command gives up on it, in seconds.
SILENT = 120
#: The longest a sign-in made here is good for, when nothing ended it before.
SIGN_IN_LASTS = timedelta(hours=6)


def _database():
    """This Curio's database, as the backend reads it: an app whose context opens it."""
    from utk_curio.backend.app import create_app

    # The app logs that a backend starts, which none does here.
    logging.disable(logging.INFO)
    try:
        return create_app(startup_work=False)
    finally:
        logging.disable(logging.NOTSET)


def _new_sign_in(database):
    """The token of a new sign-in of Curio's own account."""
    from utk_curio.backend.app.users import repositories as users

    with database.app_context():
        account = users.curio_account()
        if account is None:
            raise SystemExit("This Curio has none of the dataflows it ships. Start it with --with-examples.")
        return users.create_session(account.id, lasts=SIGN_IN_LASTS).token


def patient(ask):
    """*ask*, whose GET asks again while the server answers nothing, or an error of its own, for up to
    :data:`SILENT` seconds: the runs it is asked about go on meanwhile."""
    def asked(method, path, body=None):
        until = time.monotonic() + SILENT
        while True:
            try:
                return ask(method, path, body)
            except OSError as error:  # an HTTPError is one
                if method != "GET" or getattr(error, "code", 500) < 500 or time.monotonic() > until:
                    raise
            time.sleep(1)

    return asked


@contextmanager
def _signed_in(args):
    """:func:`dataflow.asking`, as Curio's own account while the block runs."""
    from utk_curio.backend.app.users import repositories as users

    database = _database()
    token = _new_sign_in(database)
    try:
        yield dataflow.asking(args.backend_port, token)
    finally:
        with database.app_context():
            users.invalidate_session(token)


def shipped(ask):
    """The rows of Curio's dataflows, as *ask* lists them."""
    return [row for row in ask("GET", "/api/projects") if dataflow._is_curios(row)]


def _not_here(rows):
    """How many of the dataflows Curio ships are not among *rows*: those the start could not put in place."""
    from utk_curio.backend.app.projects.seed import shipped_sources

    return len(shipped_sources().keys() - {row["id"] for row in rows})


def problems(run):
    """What went wrong in *run*: a text for each node that failed, and why the run itself stopped, when it did."""
    failed = [f"{step['label']}: {(step['stderrTail'] or 'it failed and gave no reason').strip()}"
              for step in run["steps"] if step["status"] == "error"]
    if run["status"] in ("succeeded", "needs_canvas") or (failed and run["status"] == "failed"):
        return failed
    return [*failed, run["error"] or f"The run was {run['status']}."]


def left_in(run):
    """How many nodes of *run* no page has run yet."""
    return sum(step["status"] in LEFT for step in run["steps"])


def tell(row, seconds, wrong, left=0):
    """Print how the run of *row* ended: what went *wrong*, and how many nodes are *left* for a browser."""
    rest = f", {left} {'nodes' if left > 1 else 'node'} left for a browser" if left else ""
    print(f"{row['name']}: {'failed' if wrong else 'done'} in {seconds:.0f} s{rest}")
    for text in wrong:
        print(textwrap.indent(text, "  "))
    sys.stdout.flush()


def sum_up(rows, failed):
    """Print how the runs of *rows* ended, those of the names *failed* among them; the command's exit code."""
    print(f"{len(rows) - len(failed)} of {len(rows)} dataflows done." + (" Failed:" if failed else ""))
    for name in failed:
        print(f"  {name}")
    return 1 if failed else 0


def _ended(ask, rows):
    """Run each of *rows*, :data:`AT_ONCE` at a time. Each row as it ends: its run, the seconds it took and its
    :func:`problems`, or, when it could not start, no run and why. One refused for now (:data:`BUSY`), by a run
    another command left going, starts once it may."""
    rows, going, told = list(rows), {}, patient(ask)
    try:
        while rows or going:
            while rows and len(going) < AT_ONCE:
                row = rows.pop(0)
                try:
                    going[row["id"]] = row, ask("POST", f"/api/projects/{row['id']}/runs", {}), time.monotonic()
                except HTTPError as error:
                    if error.code in BUSY:
                        rows.append(row)
                        break
                    yield row, None, 0, [dataflow.refusal(error)]
            time.sleep(1)
            for name, (row, run, since) in list(going.items()):
                run = told("GET", f"/api/runs/{run['id']}?dataflow={name}")
                if run["status"] not in GOING:
                    del going[name]
                    yield row, run, time.monotonic() - since, problems(run)
    except KeyboardInterrupt:
        for name, (_, run, _) in going.items():
            ask("POST", f"/api/runs/{run['id']}/cancel?dataflow={name}")
        raise SystemExit("Stopped. A node that already runs goes on to its end.") from None


def _run(args):
    failed, missing = [], 0
    with _signed_in(args) as ask:
        rows = shipped(ask)
        if args.dataflow:
            rows = [dataflow._one(called, [(row, (row["name"], row["id"])) for row in rows], "dataflows")
                    for called in args.dataflow]
        elif missing := _not_here(rows):
            print(f"Curio ships {missing} more, which its start could not put in place: its log says why.")
        for row, run, seconds, wrong in _ended(ask, rows):
            tell(row, seconds, wrong, left_in(run) if run else 0)
            if wrong:
                failed.append(row["name"])
    return sum_up(rows, failed) or int(bool(missing))


def _sign_in(args):
    print(_new_sign_in(_database()))


def _parser(prefix):
    parser = argparse.ArgumentParser(prog=f"{prefix} examples", description=(
        "Run the dataflows Curio ships as Curio's own account, so that whoever opens one finds its results. "
        "Type it where Curio runs, in the folder it was started in."))
    commands = parser.add_subparsers(metavar="command", required=True)
    what = ("Run every dataflow Curio ships, or those named, two at a time, and say how each ended. Exits with 1 "
            "when one failed. scripts/examples_in_browser.py runs what only a browser runs.")
    run = commands.add_parser("run", help=what, description=what)
    run.add_argument("dataflow", nargs="*", help="a dataflow, by its name or id (default: every one)")
    run.add_argument("--backend-port", default="5002", help="the port of Curio's backend (default: 5002)")
    run.set_defaults(run=_run)
    what = "Print a sign-in of Curio's own account, good for 6 hours, for scripts/examples_in_browser.py."
    commands.add_parser("sign-in", help=what, description=what).set_defaults(run=_sign_in, backend_port=None)
    return parser


def main(argv, prefix):
    # Whatever a node printed, also where a pipe takes fewer characters, as on Windows.
    sys.stdout.reconfigure(encoding="utf-8")
    return dataflow.ended(_parser(prefix).parse_args(argv), prefix)
