"""autk-db's ``destroy()`` ends a database's DuckDB-Wasm worker at once.

The map database of an Autark node ends with autk-db's ``destroy()``
(``utk_curio/frontend/urban-workflows/src/adapters/node/autkDbClose.ts``).
autk-db 5.0.0's waits for a start under way and for the database's
connection to close, so a DuckDB-Wasm worker that answers neither keeps that
end from settling and the worker running. Curio installs autk-db
5.0.0-curio.1, release 5.0.0 with urban-toolkit/autark#161, from the tarball
the frontend vendors (``vendor/autark/``): its ``destroy()`` ends the worker
of a start under way, and ends the worker of a started database after asking
it to close, without waiting for the answer.

Each test runs autk-db's browser build, the one a page runs, from the
sandbox's Node.js packages, which take the frontend's tarball too
(``backend/tests/test_autark_packages.py``), in Node, with DuckDB-Wasm's
browser build. In place of DuckDB's worker is one of the test's own, which
answers each request as DuckDB's worker does but the one the test holds, which
it never answers, and records what it was asked and when it was ended.
"""
from __future__ import annotations

import json
import shutil
import subprocess

from utk_curio.sandbox.util.node_runtime import node_modules_dir

#: How soon an end must settle: well within the 10 s after which Curio's own
#: end of a map database stops waiting for it (``AUTK_DB_END_LIMIT_MS``).
AT_ONCE_MS = 2000

#: The request of a start its worker never answers in the first test, and the
#: close of the connection in the second.
START = "RUN_QUERY INSTALL spatial; LOAD spatial;"
CLOSE = "DISCONNECT"

#: Run as ``node destroy.mjs <autk-db's browser build> <request held> <at once, in ms>``:
#: starts a database, destroys it while its worker holds the request, and
#: prints what happened as one JSON line.
_DESTROY = r"""
import { createRequire, registerHooks } from "node:module";
import { pathToFileURL } from "node:url";

const [build, held, atOnce] = process.argv.slice(2);
const AT_ONCE_MS = Number(atOnce);
const REACHED_MS = 10000;

// DuckDB-Wasm as a page resolves it, its browser build; every other package
// as Node resolves it.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier !== "@duckdb/duckdb-wasm") return nextResolve(specifier, context);
    return nextResolve(specifier, { ...context, conditions: ["browser", ...context.conditions] });
  },
});

const arrow = createRequire(build)("apache-arrow");
const ANSWERS = {
  INSTANTIATE: ["OK", null],
  CONNECT: ["CONNECTION_INFO", 0],
  RUN_QUERY: ["QUERY_RESULT", arrow.tableToIPC(arrow.tableFromArrays({ ok: Int32Array.of(1) }), "file")],
  DISCONNECT: ["OK", null],
};

const asked = [];
const errors = [];
const unhandled = [];
let workers = 0;
process.on("unhandledRejection", (reason) => { unhandled.push(String(reason?.stack ?? reason)); });

// In place of DuckDB's worker: answers each request on the next turn, as
// DuckDB's worker answers it, but the one held, and nothing once ended.
globalThis.Worker = class extends EventTarget {
  #next = 0;
  #ended = false;
  constructor() { super(); workers += 1; }
  postMessage(message) {
    const request = message.type === "RUN_QUERY" ? `RUN_QUERY ${message.data[1]}` : message.type;
    asked.push(request);
    if (request === held) return;
    const [type, data] = ANSWERS[message.type]
      ?? ["ERROR", { name: "Error", message: `the test's worker has no answer for ${message.type}`, stack: "" }];
    setTimeout(() => {
      if (this.#ended) return;
      this.dispatchEvent(new MessageEvent("message", {
        data: { messageId: this.#next++, requestId: message.messageId, type, data },
      }));
    });
  }
  terminate() {
    this.#ended = true;
    asked.push("terminate");
  }
};

const { AutkDb } = await import(pathToFileURL(build).href);
// What DuckDB-Wasm logs from here on, such as a request it could not send.
console.error = (...parts) => { errors.push(parts.map(String).join(" ")); };
const after =(ms, value) => new Promise((resolve) => setTimeout(resolve, ms, value));
const outcome = (promise) => promise.then(() => "settled", (error) => `failed: ${error?.message ?? error}`);
const within = (promise, ms) => Promise.race([promise, after(ms, "pending")]);

const bundle = { mainModule: "https://duckdb.invalid/duckdb.wasm", mainWorker: "https://duckdb.invalid/duckdb.worker.js" };
const db = new AutkDb();
const starting = outcome(db.init({ duckdbBundles: { mvp: bundle, eh: bundle } }));
const report = {};
if (held === "DISCONNECT") {
  // Only an end asks to close: the start finishes first.
  report.started = await within(starting, REACHED_MS);
} else {
  const until = Date.now() + REACHED_MS;
  while (!asked.includes(held) && Date.now() < until) await after(5);
  report.reached = asked.includes(held);
}
report.destroy = await within(outcome(db.destroy()), AT_ONCE_MS);
report.start = await within(starting, AT_ONCE_MS);
Object.assign(report, { asked, workers, errors, unhandled });
process.stdout.write(`${JSON.stringify(report)}\n`, () => process.exit(0));
"""


def _destroy(held: str, tmp_path) -> tuple[str, dict]:
    """The installed autk-db's version, and what its browser build did when
    its database was destroyed while its worker held *held* unanswered."""
    node = shutil.which("node")
    assert node, "these tests run autk-db in Node, which is not on PATH"
    package = node_modules_dir() / "@urban-toolkit" / "autk-db"
    manifest = json.loads((package / "package.json").read_text(encoding="utf-8"))
    build = package / manifest["exports"]["."]["browser"]["import"]["default"]
    script = tmp_path / "destroy.mjs"
    script.write_text(_DESTROY, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), str(build), held, str(AT_ONCE_MS)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0 and done.stdout.strip(), (
        f"autk-db {manifest['version']} in Node exited {done.returncode}: {done.stderr[-4000:]}"
    )
    return manifest["version"], json.loads(done.stdout.strip().splitlines()[-1])


def test_destroying_a_database_whose_start_hangs_ends_the_starts_worker_at_once(tmp_path):
    """The start waits for an answer its worker never gives: the end ends that
    worker at once and asks it nothing more, and the start fails."""
    version, ended = _destroy(START, tmp_path)
    asked = ended["asked"]
    assert ended["reached"], f"autk-db {version}'s start never asked {START!r}: {asked}"
    assert ended["destroy"] == "settled", (
        f"autk-db {version}'s destroy() did not settle within {AT_ONCE_MS} ms of a start whose worker "
        f"never answers {START!r} ({ended['destroy']}); the worker was asked {asked}"
    )
    assert asked[-2:] == [START, "terminate"] and asked.count("terminate") == 1, (
        f"autk-db {version}'s destroy() did not end the start's worker once, last: {asked}"
    )
    assert ended["start"].startswith("failed"), f"the start that was destroyed did not fail: {ended['start']}"
    assert ended["workers"] == 1, f"the start made {ended['workers']} workers"
    assert ended["errors"] == [] and ended["unhandled"] == [], (
        f"the end logged {ended['errors']} and left failures no one handled: {ended['unhandled']}"
    )


def test_destroying_a_database_whose_worker_never_answers_its_close_ends_that_worker_at_once(tmp_path):
    """The database started, and its worker never answers the close of its
    connection: the end asks for that close, ends the worker at once and asks
    it nothing more."""
    version, ended = _destroy(CLOSE, tmp_path)
    asked = ended["asked"]
    assert ended["started"] == "settled", f"autk-db {version}'s start did not finish ({ended['started']}): {asked}"
    assert ended["destroy"] == "settled", (
        f"autk-db {version}'s destroy() did not settle within {AT_ONCE_MS} ms when its worker never "
        f"answers the close of its connection ({ended['destroy']}); the worker was asked {asked}"
    )
    assert asked[-2:] == [CLOSE, "terminate"] and asked.count("terminate") == 1, (
        f"autk-db {version}'s destroy() did not end the worker once, last, after asking it to close: {asked}"
    )
    assert ended["workers"] == 1, f"the start made {ended['workers']} workers"
    assert ended["errors"] == [] and ended["unhandled"] == [], (
        f"the end logged {ended['errors']} and left failures no one handled: {ended['unhandled']}"
    )
