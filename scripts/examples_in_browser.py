#!/usr/bin/env python3
"""Run in Chrome what only a browser runs of the dataflows Curio ships, as Curio's own account.

    docker exec <container> python curio.py examples sign-in \\
        | python3 scripts/examples_in_browser.py --page http://localhost:8080

``curio examples run`` runs each of them on the server, which leaves the nodes only a browser runs, such as an
Autark node that computes, and the nodes below those. This opens each dataflow whose last run left some in Chrome,
with the sign-in it reads from standard input, and presses Run all: what the server ran is answered with its stored
result, and the page runs the rest and tells the run how each node went. The deploy workflow starts it on the
server's GPU runner. It needs Google Chrome, Playwright and a GPU.
"""

import argparse
import contextlib
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from utk_curio.backend.tests._support.chrome_flags import launch_flags  # noqa: E402
from utk_curio.cli import dataflow, examples  # noqa: E402
from utk_curio.cli.static_server import sign_in_cookie  # noqa: E402

#: The longest a dataflow may take to open, its nodes to run, and their results to reach the server, in seconds.
OPENS, ENDS, STORES = 120, 1200, 60


def last_run(ask, row):
    """The last run of all of the dataflow *row*, with its steps, or None."""
    runs = ask("GET", f"/api/projects/{row['id']}/runs?limit=1&mine=1&kind=all")["runs"]
    return ask("GET", f"/api/runs/{runs[0]['id']}?dataflow={row['id']}") if runs else None


def not_stored(ask, row, run):
    """The nodes only a browser runs of *run* whose result the server does not hold, or holds from before."""
    held = {output["node_id"] for output in ask("GET", f"/api/projects/{row['id']}?results=last")["outputs"]
            if not output.get("stale")}
    return [step["label"] for step in run["steps"] if step["role"] == "browser" and step["nodeId"] not in held]


def _until_none(page, left, seconds, says):
    """Ask *left* every second until it names no node; past *seconds*, the text *says* and the nodes it names."""
    until = time.monotonic() + seconds
    while names := left():
        if time.monotonic() > until:
            return [f"{says} {', '.join(names)}"]
        page.wait_for_timeout(1000)
    return []


def run_in(page, ask, row, address):
    """Run all of the dataflow *row* on *page*: what went wrong, a text for each problem."""
    before, errors = last_run(ask, row)["id"], []
    page.on("pageerror", lambda error: errors.append(f"The page raised: {error}"))
    page.goto(f"{address}/dataflow/{row['id']}", timeout=OPENS * 1000)
    page.locator(".react-flow__node").first.wait_for(timeout=OPENS * 1000)
    page.get_by_role("button", name="Run all nodes").click()

    def going():
        run = last_run(ask, row)
        if run["id"] == before:
            return ["the run did not start"]
        return [step["label"] for step in run["steps"] if step["status"] in ("pending", "running", *examples.LEFT)]

    late = _until_none(page, going, ENDS, f"After {ENDS // 60} minutes, still to run:")
    run = last_run(ask, row)
    wrong = [*late, *([] if late else examples.problems(run))]
    if not wrong:
        wrong = _until_none(page, lambda: not_stored(ask, row, run), STORES, "Ran, but no result is stored of:")
    return [*wrong, *errors] if wrong else []


def signed_in(browser, address, token, backend_port):
    """A page of *browser* that opens Curio at *address* with the sign-in *token*. One on this computer asks the
    backend at its port, since no proxy joins the two there; any other asks where Curio says its backend is."""
    context, at = browser.new_context(viewport={"width": 1600, "height": 900}), urlsplit(address)
    context.add_cookies([{"name": sign_in_cookie(at.path), "value": token, "url": f"{at.scheme}://{at.netloc}"}])
    if at.hostname == "localhost":
        context.add_init_script(f"window.__CURIO_BACKEND_URL__ = 'http://localhost:{backend_port}'")
    return context.new_page()


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--page", default="http://localhost:8080", metavar="URL",
                        help="the address Curio opens at (default: http://localhost:8080)")
    parser.add_argument("--backend-port", default="5002", help="the port of Curio's backend (default: 5002)")
    args = parser.parse_args()
    token, address = sys.stdin.read().split()[-1], args.page.rstrip("/")
    ask, failed = dataflow.asking(args.backend_port, token), []
    headless, flags = launch_flags(sys.platform, True, "hardware")
    try:
        rows = [row for row in examples.shipped(ask) if (run := last_run(ask, row)) and examples.left_in(run)]
        ask = examples.patient(ask)
        with sync_playwright() as playwright:
            for row in rows:
                since = time.monotonic()
                # A browser of its own, so one that crashes takes no other dataflow with it.
                browser = playwright.chromium.launch(channel="chrome", headless=headless, args=flags)
                try:
                    wrong = run_in(signed_in(browser, address, token, args.backend_port), ask, row, address)
                except PlaywrightError as error:
                    wrong = [str(error)]
                finally:
                    browser.close()
                examples.tell(row, time.monotonic() - since, wrong)
                if wrong:
                    failed.append(row["name"])
    finally:
        with contextlib.suppress(HTTPError):  # a Curio without accounts signs nobody out: it ends within hours
            ask("POST", "/api/auth/signout")
    return examples.sum_up(rows, failed)


if __name__ == "__main__":
    sys.exit(main())
