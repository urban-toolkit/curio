# Frontend E2E Tests

See [CONTRIBUTING.md](../../../../docs/CONTRIBUTING.md#frontend-e2e-tests)
for the repo-wide E2E workflow. Test-specific details live here.

Playwright-based end-to-end tests that upload workflow JSON files into the Curio frontend and verify the ReactFlow canvas renders correctly.

## Run

```bash
# full suite
pytest utk_curio/backend/tests/test_frontend/

# headed (watch the browser; required for AUTK fixtures to actually render, see below)
pytest utk_curio/backend/tests/test_frontend/ --headed

# use already-running servers (e.g. docker compose); the caller is responsible for
# booting them with CURIO_TESTING=1 + DATABASE_URL pointing at the test DB
CURIO_E2E_USE_EXISTING=1 pytest utk_curio/backend/tests/test_frontend/
```

### Parallel

```bash
python curio.py test e2e --parallel 4          # boots the stack + 3 extra pairs, runs 4 xdist workers
bash scripts/test.sh --e2e-only --parallel auto # auto = min(4, cores/4)
```

Every worker gets its **own backend+sandbox pair** behind the one frontend. That
is the unit of isolation, not the test: the suite truncates `user` / `project` /
`user_session` between tests through `/api/testing/reset-db`, so two workers on
one backend would delete each other's logged-in users mid-test. Shard 0 is the
stack as configured; shards 1..N-1 get their ports, sqlite DB, DuckDB store,
dataset-catalog copy and logs from `backend/tests/shards.py`, relocated under
`.curio/shards/<k>/` through `CURIO_STATE_DIR`. The bundle picks its backend at
runtime (`window.__CURIO_BACKEND_URL__`, injected per browser context by the
`browser` fixture), so one webpack build serves all of them.

Tests are scheduled with `--dist loadgroup`: one group per workflow in
`test_workflows.py` (its class-scoped methods share a browser and a login),
one per scene in `test_walkthrough_baselines.py`, one group per file everywhere
else. CI's CPU parts split finer than these groups (see *Where CI runs each
test*). A missing screenshot baseline **fails** in every run; baselines are
made on CI -- see *Screenshot baselines*.

### Where CI runs each test

CI splits the suite between a self-hosted GPU runner, the only kind with
hardware WebGPU, and a matrix of CPU runners
([`runner_split.py`](runner_split.py)). The run chooses
each job's runner: GitHub-hosted `ubuntu-latest` while the organization's
hosted runners have room, the self-hosted arcade runners (`[self-hosted,
arcade, cpu]`) after that, and the `utk-desktop` runners when arcade is full too; for the GPU
share an arcade GPU runner (`arcade-gpu-01` to `arcade-gpu-04`) while one is free, then `utk-gpu`, then `utk-desktop-01` or `utk-desktop-03`. The GPU share is
still called `utk`, after the first GPU runner. A test runs on `utk` when its
browser runs WebGPU: a `test_workflows.py` case whose dataflow has an Autark node, a
walkthrough scene whose example or script drives Autark or the GPU, and any
other module whose source mentions Autark or WebGPU. So does a `test_workflows.py`
case whose dataflow's node code imports torch: only the GPU job's container has
the GPU, and there `test_node_execution` fails a torch node whose `device`
column does not say `cuda` (`CURIO_E2E_REQUIRE_CUDA`). Such tests carry the
`webgpu` marker. A test that needs the sibling backends of `--parallel` is
marked `needs_parallel` and runs on `utk` too. The GPU job runs as many
workers as its runner's free memory and video memory hold
(`scripts/ci_memory_budget.py`), and always at least two backend and sandbox
pairs: on a runner that holds only one worker, the second pair
answers only those tests, and the serial run counts it from
`CURIO_E2E_SHARDS`. Everything else runs on the CPU runners. Two variables
select a share, and a run with neither runs everything:

```bash
CURIO_E2E_RUNNER=utk pytest utk_curio/backend/tests/test_frontend/       # the webgpu share
CURIO_E2E_RUNNER=desktop CURIO_E2E_PART=3/14 pytest ...                  # one of fourteen desktop parts
```

CI runs `E2E_DESKTOP_PARTS` desktop parts (`tests/parts.py`; a Jest test
holds the workflow's matrix to it). A part holds whole groups
(`runner_split.part_key`), and most groups are one test: a test that gets the
per-test database reset shares nothing with its neighbours. A class in
`fixtures._SHARED_SESSION_CLASSES`, and a test that uses `loaded_workflow` or
`workflow_page`, keeps its `--dist loadgroup` group above. A module that
defines a module- or class-scoped fixture of its own stays whole, so its
server or session starts once. The split runs after pytest's `-m` and `-k`
deselection, so a part's load counts only the tests that will run in it.

`CURIO_E2E_PART` balances the parts by each test's seconds in
`e2e_durations.json`: a group costs the sum of its tests. Refresh it from a
run's e2e JUnit, `e2e.xml` in the `ci-inputs-test-gpu` and
`ci-inputs-e2e-desktop-*` artifacts, with
`python scripts/e2e_durations.py <e2e.xml> ...`, when the CI report's spread
line warns; a test missing from it is priced at the median recorded test.

A filtered run of the Full stack build (a re-mint's `remint_filter`, or its
`tests` input) starts only the parts that hold a selected test. Its
build-image job collects the suite once with `CURIO_LIST_PARTS=<file>`
(`tests/parts.py`), which writes each job's share, split as each part splits
it, and runs nothing. test-gpu lists its own share that way before it starts
its stack, and with none stops there. To run a few tests on CI, a before-run
among them:

```
gh workflow run docker-compose.yml --ref <branch> \
  -f tests='utk_curio/backend/tests/test_frontend/test_x_e2e.py::test_y utk_curio/frontend/urban-workflows/src/tests/x.test.ts'
```

`tests` takes space-separated pytest node ids or paths under
`utk_curio/backend/tests` or `utk_curio/sandbox/tests`, and Jest test files
(`scripts/ci_selected_tests.py`); `scripts/test.sh` reads it as `CURIO_TESTS`.
The CI report then checks that every selected test ran.

With `--use-existing`, pairs 1..N-1 must already be running on the ports
`python -m utk_curio.backend.tests.shards K` prints (that is what CI does,
inside its one container).

### AUTK / WebGPU note

Autark workflows use the single `AUTK_GRAMMAR` node type, which renders its map/plot via WebGPU. The `browser_type_launch_args` fixture in the **parent** [`../conftest.py`](../conftest.py) points `executable_path` at the system-installed Google Chrome and passes the flags `launch_flags` in [`../_support/chrome_flags.py`](../_support/chrome_flags.py) gives each platform: on Windows and macOS a minimal set (`--enable-unsafe-webgpu --enable-unsafe-swiftshader`). This is deliberate: Playwright's bundled Chromium on Windows ships without a working Dawn/WebGPU runtime (`requestAdapter()` returns null), whereas real Chrome 113+ returns an adapter. When Chrome can't be found it falls back to bundled Chromium.

There is **no WebGPU tolerance**: an `AUTK_GRAMMAR` node that errors (including because WebGPU is unavailable) is a hard test failure. To run the autk examples you need a browser that provides WebGPU - which the system-Chrome `executable_path` above ensures. `_webgpu_diagnostics` still probes adapter/device state once per session and attaches it to the failure dump for debugging.

A test that needs an adapter asks with `require_webgpu(page)` (fails without one, on every stack) or asserts `webgpu_adapter(page)`, both in `utils/webgpu.py`. Never with its own `requestAdapter()`: these ask through the app's probe itself (`window.__curio_probeWebGpu`, from `src/utils/webgpuSupport.ts`), which waits until the page has drawn a frame and asks again after a null before calling the adapter missing. A request made before the page draws can be dropped by Chrome's switch to software compositing. The probe waits at most 10 s for that frame, and a freshly launched Chrome on a busy GPU runner can take longer (#1017). So a probe whose wait ran out and that found no adapter with every request made before the page drew waits for a frame once more and asks again once one comes, which is what a dashboard's own GPU steps rely on; when the page drew nothing through that wait either, the helper runs the probe again, for up to a minute.

`AUTK_GRAMMAR` is a `"grammar"` node (grammar/JSON editor + output tab) and exercises the full matrix: `test_node_type_and_content` checks the grammar editor; `test_node_execution` verifies each node reaches **Done**. Its grammar content (and any JavaScript/WGSL compute blocks) is excluded from the Python random-seed injection used by Python `CODE_TYPES` nodes.

## Multi-user stress tiers

`test-gpu-stress` in CI runs the shipped examples with 5, 10, 50 and 100 users
at once. It has two halves, because a dataflow does. Its stack runs 16 backend
processes behind nginx, the count chosen for dev and stable, and each report
gives every process its rooms, sync and turns.

It is not part of every run. It holds the single GPU runner for ~30 minutes,
which roughly doubles a build, so it runs on a schedule (3 AM Chicago time on
Monday, Wednesday and Friday) and on demand: tick `stress` when dispatching the
workflow by hand, or put the `stress` label on a PR. Label the PR whenever the
change is concurrency-shaped - the sandbox, the queue, the session or user
handling - or touches this harness, since the schedule will not cover it
before it merges.

**The HTTP tiers** (`utk_curio/backend/tests/stress/`) need no browser: they
call the same backend endpoints the canvas does, including the Autark data
load, which is compiled to autk-db JavaScript and runs in the sandbox. That is
what makes 100 users affordable. Against a stack that is already up:

```bash
# Node 26 is required: the harness runs the frontend's own Autark compiler
# through Node's type stripping instead of reimplementing it in Python.
python -m utk_curio.backend.tests.stress \
    --backend http://127.0.0.1:5002 --tiers 5,10 --out .curio/stress
```

It writes `report.json` and `summary.md` (errors by kind, p50/p95/max per
endpoint, the slowest users, every failure with its stderr) and exits non-zero
if any tier had any failure.

**Each user's tab** (`stress/sockets.py`). A tier's users are also put in rooms
of five (`--room-size`, 0 for none). The first user of a room owns the dataflow
it created, and invites the others as editors by username through the Share
menu's route (`POST /api/projects/<id>/editors`), since the server drops a
watcher's changes. While its own dataflow runs, each user opens a tab of the
room's dataflow as the canvas does: a pycrdt doc that connects with the user's
token over WebSocket (python-socketio's client and `websocket-client`), joins
the room (`join_session`) and syncs over the `yjs` event, with the frames the
server's doc speaks (`collaboration/dataflow_docs.py`). It then types two
comment lines into a node's code, a keystroke a transaction, and drags the node
every 15 keystrokes, at five keys a second in the burst profile and at a
person's pace in the session profile. Once every tab of the room has typed, the
tabs check they hold the same code and places, and each stays open until its
user's dataflow work is done. A tier's users run in harness processes of at
most ten, two whole rooms each, behind one start gate, so no one process
carries every tab. The report adds, per tier:

- sync times, p50, p95 and max: how long an update took from its tab to every
  other tab of the room, known by its sender's client id and clock, as Yjs
  knows what a doc holds; an update not in every tab 60 s after the room's
  last one is an `unsynced` failure, and a tab whose nodes' code and places
  then differ from the room's first tab's is a `diverged` one;
- the backend's threads and resident memory before the tier, at their peak (read
  every second while it runs) and after it;
- the CPU, user plus system, of the backend's process and of the harness's
  processes, which drive every user's calls and tab: the seconds each ran, and
  the cores that kept busy over the tier and at most over one reading;
- the doc logs the tier's dataflows left on disk, each day's checkpoint
  (`ydoc/<doc id>/<day>.bin`) and updates (`<day>.updates`), and the size of
  the doc a tab joining at the end downloads.

The backend's process and files are read by `stress/backend_probe.py`, run with
Python where the backend runs: `--probe "docker exec <container> python"` in
CI, since the stack's `.curio` is its root's alone, and this Python by default,
for a stack started on this machine. A reading it cannot take is reported as
not measured, with the reason; `--no-probe` reads nothing.

Two profiles, because they answer different questions. `--profile burst` (the
default, and what the tiers gate on) starts every user at the same instant and
runs flat out: can the stack survive a thundering herd. `--profile session`
spreads arrivals over a ramp and pauses between node runs, like a room of
people reading a result before running the next node: how many users can work
at once. A stack can pass one and fail the other, so the report records which
profile produced its numbers. Useful flags: `--mix` to pick the examples,
`--register-concurrency N` to cap how many accounts are created at once
(uncapped by default), and `CURIO_NODE_BIN` to point at a Node 26 binary when
it is not the one on PATH.

**The browser tier** (`test_stress_browser.py`) covers what only a browser can:
Autark's map, plot and compute run on WebGPU in the page. Five real browser
contexts, one per user, all rendering together.

```bash
CURIO_STRESS=1 CURIO_E2E_USE_EXISTING=1 \
  pytest utk_curio/backend/tests/test_frontend/test_stress_browser.py -v
```

`CURIO_STRESS_BROWSER_USERS` and `CURIO_STRESS_BROWSER_WORKFLOW` change the
user count and the dataflow. It stops at a handful of users on purpose: each
one is a WebGPU context, and the CI runner has one GPU.

## Test database contract

These tests boot the **real** backend through `curio.py start`, so they must never touch the developer's dev DB. The strategy keeps dev and test state fully separate:

- `CURIO_TESTING=1` switches `utk_curio/backend/config.py` to a test-only SQLAlchemy URL under `<CURIO_LAUNCH_CWD>/.curio/test/urban_workflow_test.db` (never the dev `urban_workflow.db`).
- A session-scoped `test_databases` fixture in `utk_curio/backend/tests/conftest.py` runs **once before any E2E test or the `curio start` subprocess**:
  1. creates a clean workspace directory (temp by default, or `CURIO_TEST_WORKSPACE` if set),
  2. sets `CURIO_LAUNCH_CWD`, `DATABASE_URL` (→ `sqlite:///…/urban_workflow_test.db`), and `CURIO_TESTING=1` in `os.environ` so the subprocess inherits them,
  3. **wipes** any pre-existing `urban_workflow_test.db` and re-creates the schema via `flask db upgrade`.
- A function-scoped autouse `e2e_clean_db` fixture truncates the mutable tables (`user`, `user_session`, `auth_attempt`, `project`, `exec_cache_entry`) between tests so hardcoded usernames like `e2etestuser`, `ownera`, `ownerb`, `prjtester` can be re-created fresh in every test, and deletes the per-user stores under `.curio/test/` that those freed ids would otherwise be handed (#308). Curio's own account stays, with the shipped dataflows and its store.

In other words: **every pytest invocation starts against an empty database**, and tests are independent of each other - the same isolation Django's test runner aims to provide.

| Variable | Purpose |
|---|---|
| `CURIO_TESTING` | When `1`, backend uses test-only DB paths **and** mounts the `/api/testing/*` stubs. Exported by [`../conftest.py`](../conftest.py) at import time, so every pytest run under `tests/` already has it; a server started outside pytest needs it passed in. |
| `DATABASE_URL_TEST` | Override for the SQLAlchemy test DB URL (defaults to `sqlite:///…/.curio/test/urban_workflow_test.db`). |
| `CURIO_TEST_WORKSPACE` | Persist the temp workspace at this path instead of `tempfile.mkdtemp` (useful for debugging). |

## Authenticated test setup

The SPA wraps `/projects` and `/workflow/:id?` in `RequireAuth`, so every E2E test needs an authenticated browser session before it can interact with those pages. Two reusable strategies live in [`utils/auth.py`](utils/auth.py) and [`utils/db_stubs.py`](utils/db_stubs.py); pick based on what the test is actually asserting.

### Strategy A - drive the signup form (UI coverage)

Use when the test's purpose is to exercise the real `/auth/signup` / `/auth/signin` pages, or when a test must hit the exact same code path a first-time user would. Helpers:

| Helper | What it does |
|---|---|
| `signup_e2e_user(page, base_url, *, name, username, password=DEFAULT_TEST_PASSWORD)` | Fills `/auth/signup`, submits, waits for redirect to `/projects`. |
| `open_new_workflow(page)` | From `/projects`, clicks `+ New Workflow` and waits for `/workflow/**`. |
| `signup_and_enter_new_workflow(page, base_url, *, name, username, password=…)` | Convenience wrapper: signup + `+ New Workflow`. |

Used by `test_auth_flow.py`, `test_project_save_load.py`, `test_project_dirty_guard.py`, `test_project_ownership.py`.

### Strategy B - DB stub (fast path)

Use when auth is incidental setup rather than the subject of the test (e.g. `test_workflows.py`'s parametrized canvas checks, one signup per workflow class ≈ seconds saved). The browser session is prepared through test-only backend endpoints instead of the signup UI:

1. `POST /api/testing/stub-login` → create-or-find a user, return `{user, token, created}`. The password is stored only when the account is created; an existing account keeps the hash it had.
2. `POST /api/testing/stub-project` → seed an empty `Project` owned by that user and return `{id, name, slug, …}`.

The blueprint lives in [`utk_curio/backend/app/testing/routes.py`](../../app/testing/routes.py). `create_app` registers it only when **both** `_is_dev()` (`CURIO_ENV != 'prod'`) and `CURIO_TESTING` hold, and a blueprint-level `before_request` checks both again at each request, refusing with 404 unless they hold. `CURIO_ENV` defaults to `dev`, so the second factor is what keeps `stub-login` off an ordinary deployment. Helpers:

| Helper | What it does |
|---|---|
| `stub_db_login(page, frontend_url, backend_url, *, username, name, password=…, project_name=None, project_spec=None)` | POSTs to `/api/testing/stub-login`, installs the returned token as the `session_token` cookie on `page.context`, and optionally seeds a project via `/api/testing/stub-project`. |
| `install_session_cookie(page, frontend_url, token)` | Low-level: matches `js-cookie`'s defaults (path=`/`, host-only) so the SPA's `Cookies.get("session_token")` finds the same value. |
| `stub_login_and_enter_workflow(page, frontend_url, backend_url, *, username, name, password=…, project_name="StubbedWorkflow", project_spec=None)` | Stubs user + empty project, installs the cookie, and navigates **directly** to `/workflow/<project_id>` - no `/auth/signup`, no `+ New Workflow` click. Used by the class-scoped `loaded_workflow` fixture. |

The DB stub is strictly additive - Strategy A still works against the same test DB. Keep project-ownership / signup UI tests on Strategy A so regressions in the real auth flow still fail those tests.

### Shared helpers

| Helper | What it does |
|---|---|
| `api_json(url, token, *, method="GET", payload=None, timeout=HTTP_TIMEOUT_S, raw=False, dataflow=None)` | Authenticated JSON request, stdlib only. The escape hatch for asserting backend state from a browser test: a seeding or persistence problem then fails in about a second with the offending payload, instead of as a 15-second locator timeout that says nothing about which side broke. An answer that is only late is waited for up to `HTTP_TIMEOUT_S` (60 s), as the stub helpers wait: a CI host whose disk stalls answers a synced write that late. `raw=True` returns bytes, for binary endpoints such as a `.curio.zip`. The call names its dataflow in the `X-Curio-Dataflow` header, by which nginx reaches the backend process that owns it: `dataflow` for a route whose path holds no dataflow's id (`/api/runs/<id>`, `/processPythonCode`), else the id after `/projects/` or `/dataflows/` in its path. |
| `photo_service(page, source, *, resource="photo", answers=True)` | A context manager around whatever draws an aerial photo of the Discovery Catalog on a map: it answers the photo's service inside the page with the tiles recorded of it, so no request of the page leaves the stack, and yields what the page asked for (`tiles`, `hosts`). Enter it before the page opens. A tile that was not recorded, or a request to any other host, fails the test as the block ends, naming it; record a tile by adding it to a set of the photo's tiles (`TILE_PLAN` in `scripts/record_discovery_fixtures.py`, or a list of ids in `test_discovery/fixtures/<service>/<set>.json`) and running that script with `--only <service>`. With `answers=False` the service is down. `MapView`, `seen` and `unlike_the_photo` compare a map's canvas with those tiles, and `asked_by_the_backend` is what the backend asked that service for itself. |
| `stand_ins_in_place(page, backend_url, token, spec)` | A context manager around a page that opens a shipped dataflow, whose JSON is `spec`: it puts in place what the dataflow declares and CI lacks, and takes it out as the block ends. For a model package whose weights download on first use, its stand-in (`STAND_INS` in `utils/stand_ins.py`); for a node that learns, one recorded training (`NODE_STAND_INS`, planted by `package_sources_planted`), since no two machines learn the same; for an aerial photo, the map tiles its nodes read, each cut from the tile recorded two zooms out, but for those that come with Curio, which a run finds by itself, and `photo_service` in the page; for a map over OpenStreetMap's tiles, `street_tiles` in the page. Enter it before the page opens the dataflow. `loaded_workflow` enters it for each example of the matrix. |
| `street_tiles(page)` | A context manager around whatever draws a map over OpenStreetMap's tiles, the `openStreetMap`, `osmLight` and `osmDark` basemaps: it answers that service inside the page with one drawn tile, the same for every place, and yields the tiles the page asked for. Enter it before the page opens. |
| `no_host_but_the_stacks(page)` | A context manager around a test whose maps need no network, such as a map of a raster a Python node makes: it refuses every request of the page to a host outside the test stack, and fails the test as the block ends when there was one, naming each address. Enter it before the page opens. |
| `require_owner_view(page, *, timeout=4000)` | **Fails** unless the tab is the dataflow's owner's: a watcher's canvas shows the read-only banner, and an invited editor's has no save status. Only the owner sees the dataflow's installed packages, datasets and agents, so on anyone else's tab every catalog fetch comes back empty and the test asserts nothing. The usual cause is a stack without user auth, where the browser lands as the shared guest: boot it with `--deploy`. |
| `open_tools_palette(page, kind)` | Opens one left-rail palette, `"builtin"`, `"packages"`, `"datasets"`, `"agents"` or `"models"`, and returns its panel locator. Re-callable: it matches either the `Open …` or the `Close …` tooltip (`data-tooltip`) and clicks only when the panel is not already showing, so a test that needs two palettes can come back to the first one. They are mutually exclusive (`ToolsMenu` keeps a single `activePalette`), so opening one closes the other. `close_tools_palette(page, kind)` closes one, and `tools_palette_is_open(page, kind)` says whether it shows. |

### Canvas authoring helpers

Everything else in this suite gets its graph from a file or a seeded spec. These
build one by hand, the way a user does, and they are the only coverage of the
palette drag and the edge drag.

| Helper | What it does |
|---|---|
| `drag_to_canvas(page, source, *, at=None)` | One synthetic HTML5 drag from any draggable palette source onto `.curio-canvas-drop-target`; returns the new node's id, diffed from the canvas because ids are `uuid4`. |
| `drag_builtin_to_canvas(page, tile, *, at=None)` | That drag for a built-in node's tile (`#tile-<template>`): opens the rail's Built-in palette, drags the tile, and closes the palette again unless it was open, so its panel covers none of the canvas afterwards. |
| `drag_onto_node(page, source, node_id)` | That drag dropped on the middle of a node, for a dataset's or a model's row, which the node takes. |
| `drag_to_canvas_with_the_mouse(page, grip, *, at)` | The same drag with `page.mouse`: press on *grip* (a card's title, a palette row's name), move in steps, release over the canvas. The browser routes every event, so it is the only one that meets what lies over the canvas, such as an open drawer's scrim. Fails with the element that took the drop, or none. |
| `drag_with_the_mouse_onto_canvas(page, grip, *, at)` | That mouse drag without waiting for a node, for a drop that opens a dialog first or is refused. Answers what the drop did: the element that took it, whether it is the canvas, and the drop effect. |
| `offline_catalog_package(backend_url, dir_name, libraries)` | A context manager: a test package from `packages/` in the backend's catalog, and its libraries as wheels in a wheelhouse the backend's pip reads instead of an index (`PIP_NO_INDEX` with `PIP_FIND_LINKS`). Undone afterwards. `library_installed(backend_url, library)` says whether pip installed one. `offline_package(dir_name)` reads a test package's manifest: its name, its one library and its nodes. Each test of an install path has a package and a library of its own. `offline_libraries(backend_url, libraries)` stages libraries alone (`wheelhouse_library(dist, version)` names one), for a test that installs one by its name, and puts pip back afterwards. The `pip_behaviour` fixture (`conftest.py`) makes the backend's pip fail, in one of the ways `/api/testing/pip-behaviour` names, until the test ends or asks for `normal`. |
| `connect_nodes(page, source_id, target_id, *, source_handle="out", target_handle="in")` | Draws an edge with real pointer moves between two `.react-flow__handle`s and returns the derived edge id. |
| `set_node_code(page, node_id, code)` / `read_node_code(page, node_id)` | Writes / reads a code node's source through that node's own Monaco instance. |
| `open_strip_category(page, node_id, category)` | Opens a category (`inputs`, `scenarios`, `widgets` or `selections`) of the header above a node's code or spec, unless it is open, and returns the locator of its chips. Every category starts closed, so a test that drags a tag opens its category first; opening one closes the one open in that header. Fails when the header has no such category. |
| `canvas_nodes(page)` / `canvas_node_type(page, node_id)` | `{id, nodeType}` for the canvas, read from `window.__curio_reactFlow`. Projected, because `node.data` holds a `PythonInterpreter` and callbacks that Playwright cannot serialize. |
| `play_node`, `wait_for_node_done`, `wait_for_node_settled`, `run_node_and_wait` | Press a node's play button and wait for it to settle. `wait_for_node_done` raises with the node's own error text; `wait_for_node_settled` returns `"done"` / `"error"` for a test where the failure *is* the expected outcome. |
| `watch_node_run(page, node_id)`, `wait_for_node_run_to_end(page, node_id, ...)` | For a node that already shows a result before the click: call `watch_node_run` before it, then the wait returns `"done"` / `"error"` only after the node has gone `running` and settled. `wait_for_node_settled` would return at once on the old result (#892). |
| `run_node_and_wait_for_the_maps_it_feeds(page, node_id, map_ids, ...)`, `play_node_and_wait_for_its_run(page, node_id, ...)` | Run a node that feeds Autark maps, then play a map. A map draws an input that lands on its own once no run is going, so the node's run sets off a run of each map; the first waits for those drawings, and the second waits for the run its click started, never for a result from before it. |
| `read_node_output_text(page, node_id)` | The inline output box's text: the `[N]:` counter, stdout, and `Saved to file: …`. The return value is never shown, so a result assertion has to `print` what it wants to check. |
| `activate_header_icon(locator)` | Presses a node header's button (the title's pencil, Minimize) wherever it is, hidden or under the top bar. `press_header_button(page, node_id, name)` presses it as a person does, with the mouse, which shows it first. |
| `zoom_in_on(page, node_id)` | Frames a node when the canvas is under 50% zoom, where each node shows its summary and its header, editor and controls are hidden (`ZOOMED_OUT`). The helpers that press, type or open something in a node call it themselves; a test that does so with a locator of its own calls it first. |
| `leave_every_node(page)` | Clicks the empty canvas, so no node is selected or under the pointer and every header is at rest. A header says **Done** only then: on a node that is selected or pointed at, its buttons take that word's place. Call it before a picture of a node that a later one is compared with, too. |
| `open_node_menu(page, node_id)`, `choose_in_node_menu(page, node_id, row)` | Opens a node's menu, from the **...** in its header or a right-click on a folded node's chip, and chooses a row by its words: **Rename**, **Node settings**, **About ...**, **Show in Node Catalog**, **Provenance**. The menu is on the page, not in the node (`node_menu(page)`), and `close_node_menu(page)` closes it. |
| `wait_for_tab_offered(page, node_id, tab)` | Waits until a person can go to a node's tab (`"output"`): a button of its header, or a row of its menu (**Show output**) where the header is too narrow for its tabs. |
| `node_menu_setting(page, node_id, row)`, `set_in_node_menu(...)`, `expect_in_node_menu(...)` | Reads, sets or waits for **Save output** or **Pin to dashboard** in a node's menu. `enable_save_output(page, node_id)` and `pin_node(page, node_id)` are the two, and `NODE_PINNED` is the mark a pinned node's header has. |
| `dismiss_toasts(page)` | Closes visible toasts and waits for the toast region to stay quiet, so a late toast cannot drift into a screenshot. Safe when there are none. **Never call it before an assertion about a toast** - `test_computed_json_output_e2e.py` records toasts through a MutationObserver instead, because `showToast` removes each one after 5 s. |

Five things here are easy to get wrong:

- **The element a locator finds is not always the draggable one.** A tile, a
  palette row and a card drag themselves; an OpenStreetMap import's block
  (`data-osm-group-id`) holds the header that does, so `drag_to_canvas` resolves
  a `[draggable]` descendant - events bubble up, never down.
- **`dragstart` must be fired on the source.** Dataset drags keep their payload in
  a module singleton set by `beginDatasetDrag`, which the canvas reads in
  preference to `getData`, so a hand-built `drop` on its own carries nothing and
  `handleDrop` ignores it without a word.
- **Nodes are 525x350 at zoom 1.** In a 1280x720 viewport, drops less than ~600 px
  apart horizontally overlap, and the later node's body then covers the earlier
  one's handle. React Flow hit-tests whatever is under the pointer, so the
  connection drag becomes a silent no-op; `connect_nodes` checks
  `elementFromPoint` up front and fails with the covering element instead.
- **Never `keyboard.type` into Monaco.** `autoClosingBrackets: "always"` and
  `formatOnType: true` mean typed Python does not round-trip. `setValue` fires the
  same `onChange` -> `floatCode` -> `data.code` chain a keystroke does, so it is
  the user path, not a back door.
- **Never `__curio_reactFlow.setNodes`.** The canvas hands React Flow its nodes
  as props, so the call replaces the canvas's whole node list with what its
  updater makes of React Flow's own copy, which React Flow takes from the canvas
  in an effect after each commit. A node the canvas took from the dataflow's doc
  in that commit is dropped, and the canvas then writes its removal into the doc,
  for every tab. Select a node as a person does: a click on its name
  (`select_node`), or the node focused and Enter (`_SELECT_ONLY_JS`
  in `test_agent_queue_e2e.py`). Never click a node at a fixed offset from its
  corner: the canvas's own fit of a dataflow it opens can land after a test
  framed the node, at another zoom, and the offset then falls off the node.

A node header's buttons show while the pointer is over the node, and hidden they
take no press (but for the tabs), which a `click()` checks before it moves the
pointer: move it first (`point_at_node`, `press_header_button`), or use
`activate_header_icon`, which skips hit-testing. They activate on `pointerdown` +
`pointerup`, so press-and-drag still moves the node.

A control's words are in its `data-tooltip`: Curio writes no `title` (Tooltips in
`docs/ARCHITECTURE.md`), so select `[data-tooltip="Delete node"]`, never
`[title=...]`. Playwright's `get_by_title` matched part of the title in any case;
`[data-tooltip*="..." i]` does the same. The tooltip itself is the one
`[role="tooltip"]`, in a portal on `document.body`, shown 400 ms after the pointer
rests on its control (move the pointer with `page.mouse`: a locator's `hover`
fails its actionability check under React Flow's pane).

### Browser-test conventions

Four things are easy to get wrong against the catalog drawers:

- **Disable motion before navigating.** `page.emulate_media(reduced_motion="reduce")` - both drawer providers read `prefers-reduced-motion` through `useSyncExternalStore`, so this makes presentation synchronous and collapses the 380 ms close timer to zero. Do it *before* `stub_login_and_enter_workflow`; a `page.reload()` afterwards races `ProjectLoader` into the shared-guest fallback.
- **`to_be_visible()` is not a gate for a drawer.** All three slide in via `transform: translate3d(100%, 0, 0)`, which keeps a full bounding box off-screen. Gate on where the panel actually *is*: `stress.py::wait_for_drawer_presented` polls the dialog's bounding box until its left edge is inside the viewport. `canvasDrawerParity.test.ts` keeps the three drawers from diverging. Never `force=True` on drawer internals - `force` skips the very hit-target check that protects against clicking a mid-slide panel.

  **The agent chat panel slides too.** It is a fourth surface on the same 300 ms curve, presented through the same `useSlideDrawerPresentation` as the three drawers, so everything above applies to `[role="dialog"][aria-label^="Chat with"]` as well. Two differences worth knowing: it carries `aria-hidden="true"` for the length of its exit, so a `get_by_role("dialog")` locator stops matching as soon as it starts closing rather than when it unmounts; and it stays in the DOM through that exit showing the agent it last showed, so a detach is not instantly followed by an empty canvas.
- **Wait for a close with `wait_for_drawer_closed(page, root)`.** A closed drawer is either still mounted with `aria-hidden="true"` or already unmounted, and under reduced motion the first form lasts 0 ms, so a wait for `[aria-hidden="true"]` alone can miss it. The helper accepts both forms and still fails if the drawer stays open.
- **Settle the canvas before clicking anything on a node.** ReactFlow's initial `fitView` animates the viewport, and a visible-but-still-moving element makes `click()` time out with no useful message. Call `_wait_for_reactflow_ready(page)` first.

## Screenshot baselines

`save_workflow_test_screenshot` compares the canvas against a PNG in
`docs/examples/dataflows/expected_outputs/`, named
`screenshot_<stem>_<test_name>.png`. **A missing baseline fails the run.**

Baselines are made on CI and nowhere else. A PR's own run of the Full stack
build already holds the frames to review, the ones a re-mint would write, as
candidates:

1. Open the PR run's `curio-ci-report.html`. The **Candidates** filter shows
   every frame that moved past the re-mint threshold (below) and held still on
   a second capture, and every settled capture of a frame without a baseline,
   each next to its committed baseline. A candidate keeps its comparison's
   status, so one over its budget still reads Over budget and its test failed.
2. Check every candidate the PR means to change, as for a re-mint (step 2
   below), and leave out main's drift and run noise.
3. Download the run's `candidate-baselines` artifact, copy the approved frames
   into `docs/examples/dataflows/expected_outputs/` and commit them. The next
   PR run compares with them.

The PR run tests the PR merged with current main, so there is no need to merge
main first. On that run a frame over its budget or without a baseline no
longer stops its test: the test goes on and fails at its end, naming every
such frame, so the frames after it are captured too. Frames that did not move
cost nothing extra; one that moved is judged exactly as a re-mint judges it.

A re-mint dispatch is still the way for frames a fix changes by less than the
threshold (`remint_force`), for a baseline of one GPU kind (`remint_gpu_kind`,
see "Baselines per GPU kind" below), and for a branch with no PR:

```
gh workflow run docker-compose.yml --ref <branch> -f remint=true
# only some tests: add -f remint_filter='<a pytest -k expression>'
# frames a fix changes by only a few words: add -f remint_force='<name part>,<name part>'
# a frame the two GPU models draw differently: see "Baselines per GPU kind" below
```

A normal dispatch of a branch with no PR keeps candidates too, the same way a
PR run does.

A re-mint run is the e2e suite alone, under `--remint-baselines`, on the GPU share
and the CPU parts alike (with a filter, only the parts that hold a test it
selects start, and the run fails when it selects none), each re-minting the
baselines it compares: each
capture is compared with its committed baseline, and when its screen changed
the capture is written over the baseline; a missing baseline is minted. Then:

1. Open the run's `curio-ci-report.html`. Its **Re-minted** cards show each new
   frame next to the baseline it replaced, biggest change first; the baselines
   it kept are listed below the cards.
2. Check every re-minted frame: every node in it finished, no toast, no stray
   tooltip or hover, nothing cut off.
3. Download the run's `reminted-baselines` artifact into
   `docs/examples/dataflows/expected_outputs/` and commit it.

A screen counts as changed when more than 0.05% of its pixels differ
(`REMINT_MIN_RATIO`), not counting text a run writes fresh every time (file
names, ids, dates, times of day and the app version, `VOLATILE_TEXT`) or the
rest of its line, which such text moves. The report's difference images draw
those pixels blue. A baseline whose name contains a `remint_force` part is
replaced whatever changed, and its card says it was requested. A few frames
change a little between any two runs (an id wrapping at another character, a
node a pixel away), so each re-mint replaces some of them too. A re-minted frame is captured twice, and
when the two differ by more than the budget the screen had not settled: the
baseline is left as committed and the test fails. Minting refuses a capture
whose webfont did not load or that came out blank. A PR run applies the same
rule, the same checks and the same second capture to each frame that moved,
in the same function (`_judge` in `utils/screenshots.py`); a frame that fails
them there is no candidate, its card says why, and the test's outcome stays
its comparison's.

`--mint-baselines` and `--remint-baselines` refuse to run anywhere but CI
(`GITHUB_ACTIONS=true`). Candidates are kept only where CI's e2e jobs set
`CURIO_E2E_CANDIDATE_DIR`, so a local run fails at its first failed frame, as
before.

On a canvas page the helper first waits for the dataflow to open
(`wait_for_dataflow_open`, up to 60 s): its nodes come with that load, which a
stalled CI host has held for 16 and 24 s. It then waits until no node on the
canvas is running, so a view that draws on its own after its input arrives is
captured drawn; pass `allow_running=True` only for a frame whose subject is a
run in progress. It then calls
`_wait_for_reactflow_ready`, so baseline and comparison always share one
fitView'd viewport. Comparison allows 10% of pixels (`MAX_DIFF_RATIO`) to differ
by more than 30/255 per channel. Two CI runs capture the same screen within about
1.3% of each other.

Pass `fit_reactflow=False` for a page that has no canvas - the projects list, the
catalog. That fitView step waits on `.react-flow__node`, so it would otherwise
burn its whole timeout waiting for a node that is never going to appear. Note
that `_capture_full_page` measures the *document*, so a page whose scrolling
lives in an inner `overflow-y: auto` container needs two captures, at the top and
at the bottom, to show anything moved; `test_project_page_scroll_e2e.py` does
exactly that.

Pass `sweep_toasts=True` when capturing anything that follows a node run.
Toasts are bottom-right, up to 360px wide, and land exactly where canvas content
usually is - and a node reaching "Done" does not mean its follow-up work has
finished: the record of its output is debounced 500 ms past it and answers
seconds later, so any toast it raises lands well after the status flips. The
helper sweeps, waits for a quiet window, and sweeps again, right before the
shutter.

An open Curio tooltip is hidden in every capture, so a pointer left resting on a
control does not put its tooltip in the frame. Pass `keep_tooltip=True` when the
tooltip is the subject, and `clip_rect`, a box of the page as
`{x, y, width, height}`, to capture that box alone: `test_tooltips_e2e.py`
frames each tooltip with its control and a margin, compared like a node close-up.

A *"couldn't be generated"* warning is a **bug**, not routine noise (#180):
`test_computed_json_output_e2e.py` fails on it. Sweeping is for the ordinary
toasts (saves, installs), not for hiding that one.

Two families of baseline live in that folder:

- one per bundled dataflow JSON, for `TestWorkflowCanvas` (two per workflow,
  `test_node_type_and_content` and `test_node_execution`), each paired with a
  `_browser_log.txt` because autk swallows its errors into React state. Every
  Autark node whose grammar has a `map` or `plot`, and every Vega-Lite chart but
  those `EXPECTED_EMPTY` says draw nothing, also gets a
  `test_node_execution_closeup_<node id>` baseline: the node alone, framed at up
  to 100% zoom (`save_node_closeup`) and compared at a per-channel tolerance of
  5 instead of 30, against a 5% budget instead of 10%, once two captures of it
  in a row agree (`still=True`). An Autark node of several views also gets one
  for each view's pane, `test_node_execution_closeup_<node id>_<pane>` (`map-0`
  and on, then `plot-0` and on; `save_node_closeup`'s `view`). In the full-page frame a
  map, plot or chart that drew nothing can stay under the budget; up close it cannot. Walkthrough scenes with a drawn map
  or chart take one with `ctx.capture_node`. A workflow in `INTERACTIONS`
  (test_workflows.py) also gets
  `test_node_interaction_<step>_{before,after}_<node id>` baselines. Each step
  frames its two nodes together, captures both, does its gesture (a hover held
  on a Vega mark, a double-click pick on an Autark map, or a drag across a
  Vega-Lite interval or an Autark plot's brush), and captures both
  again without moving the pointer (`save_interaction_frame`, compared like a
  close-up). The test asserts
  that the target changed and kept its drawing (a highlight, not a redraw), and
  that taking the gesture back restores it. It waits for both as long as an
  Autark node may run (`INTERACTION_SHOWN_TIMEOUT_MS`): a map shows a change
  only in a frame drawn after it, and on a loaded GPU runner that frame waits
  for every frame queued before it. The CI report shows these frames as
  Interaction pairs. Re-mint them with the workflow's whole class selected
  (`remint_filter="TestWorkflowCanvas and <workflow>"`), as CI runs them: the
  class's earlier tests can move the pair by a fraction of a pixel, which shifts
  the node's text and borders past the close-up budget;
- one per hand-built surface, keyed by the stem the test passes in place of a
  workflow path: `canvas-authoring`, `package-roundtrip`,
  `package-metadata-roundtrip`, `package-export-drawer`, `save-as-modal`,
  `library-manager`, `node-catalog-drawer`, `data-catalog-drawer`,
  `agent-catalog-drawer`, `agent-run` (one per built-in agent, plus a
  `_chat` companion for the four that mutate), `agent-change-card`,
  `agent-reply-table`, `dataset-export`, `dataset-lineage`, `autark-grammar-edit`,
  `multi-input-authoring`, `canvas-delete-key`, `projects-page-scroll`,
  `global-imports`, `optional-package-install`, `data-pool-scroll`,
  `computed-json-output` and `workflow-deps-import`. These guard what the semantic assertions cannot see -
  most usefully that an edge is actually *drawn*, not merely present in the
  React Flow store, and that a modal rendered the values the test typed in.

One test may capture more than once by varying `test_name`, and a *file* may
capture under one stem from several tests.
`test_package_metadata_roundtrip_e2e.py` takes three under the
`package-metadata-roundtrip` stem, because its subject is a sequence of modals
and a single end-state shot would show none of them. Capture while the modal is
still open: `_capture_full_page` uses `full_page=True` and `ModalShell` portals
into `document.body`, so an open modal is in the shot.

Non-determinism inside a capture is normal and the 10% budget is what absorbs it.
The metadata modal, for instance, renders the generated coordinate
(`curio.canvas.draft.<random>@1`) in its subtitle, which differs on every run.

Baselines are captured with the executable `browser_type_launch_args` resolves
to - **system Google Chrome** when it is installed, bundled Chromium otherwise -
so regenerate them on the machine that will police them if that ever diverges.

A failing comparison writes `screenshot_<stem>_<test_name>_actual.png` next to the
baseline and attaches expected/actual/diff to the Allure report. Those `_actual`
files are debris; do not commit them.

With `CURIO_E2E_COMPARE_DIR` set, every comparison, passing or not, also writes a
folder there: the expected and created images, a difference image (red: pixels
counted against the budget; amber: different, but within the per-channel
tolerance), and `record.json` with the tolerance, the budget and the measured
share. Every CI e2e job sets it, and the run's `ci-report` job builds
`curio-ci-report.html` from all of them; open it from the run's artifact list.
The same page from a local run:

```bash
CURIO_E2E_COMPARE_DIR=$PWD/.curio/compare PYTEST_ADDOPTS=--junitxml=$PWD/.curio/e2e.xml \
  bash scripts/test.sh --e2e-only
python scripts/ci_report.py --junit "End-to-end tests=.curio/e2e.xml" \
  --comparisons .curio/compare --failures .curio/playwright/failures --out report.html
```

### Baselines per GPU kind

The GPU job runs on one of three GPU kinds: an arcade runner (arcade-gpu-01 to
04 share an H100), utk-gpu (an RTX PRO 6000) or a desktop (kind `utk-desktop`:
utk-desktop-01 has an RTX 3070, utk-desktop-03 an RTX 4080). Nearly every frame
draws the same on all of them. A frame that does not may also keep a baseline of
one GPU kind beside its default one: `<name>.utk-gpu.png`, `<name>.arcade-gpu.png`
or `<name>.utk-desktop.png`. A shader that computes on map coordinates in metres
draws alike on every kind only when it measures them from a local origin first, as
the shadow passes of examples 06, 07 and 38 do.

- The test-gpu job sets `CURIO_E2E_GPU_KIND` from its runner's name. A frame
  with a baseline of that kind is compared with it. Every other frame, and every
  run without a kind (a local run, a CPU runner), uses the default baseline.
  The report's card names the baseline each comparison used, and a badge marks
  a GPU kind's.
- A kind is for what a GPU model draws, never for a time zone: test-gpu runs in
  UTC, the time zone of GitHub-hosted and arcade runners, where the time zone
  of utk-gpu and the desktops would move a Vega-Lite time axis whose times
  carry no offset (`TZ` in its environment, as in the CPU jobs').
- A CPU job has no kind because it draws alike on every runner, a utk desktop
  included: its Chrome draws with SwiftShader and keeps Chrome's Vulkan off,
  which would otherwise draw with the desktop's NVIDIA GPU
  (`../_support/chrome_flags.py`), and the job runs in UTC, the time zone of
  GitHub-hosted and arcade runners, where a desktop's own would move every
  Vega-Lite time axis (`TZ` in e2e-desktop's and test-isolated's environment).
- A re-mint writes the baseline it compared with, so on utk-gpu it rewrites a
  frame's `.utk-gpu.png` and never its default. When the screen of such a frame
  changes, re-mint it on each kind: the run on the other kind refreshes the
  default.
- A frame's first baseline of a kind comes from a re-mint that names it and
  whose test-gpu job runs on that kind:

  ```
  gh workflow run docker-compose.yml --ref <branch> -f remint=true \
    -f remint_filter='<the test that captures it>' \
    -f remint_gpu_kind='utk-gpu:<baseline name>.png' -f gpu_pool=utk
  ```

  `remint_gpu_kind` names frames the way `remint_force` does. That run writes
  only the frames it names, each only when the kind draws it more than 0.05%
  apart from the default, and compares every other frame without writing it.
  It refuses to run on another GPU kind. Each new baseline's card shows it
  next to the default one it was compared with.
- Delete a kind's baseline once the two GPU models draw the frame alike again.

## Workflow Subset Filtering

Run only specific workflows by setting `CURIO_E2E_WORKFLOWS` (comma-separated basenames):

```bash
CURIO_E2E_WORKFLOWS=vega.json,autk-map.json pytest utk_curio/backend/tests/test_frontend/test_workflows.py
```

When unset, all workflows listed in `conftest.py::WORKFLOW_FILES` are tested.

## Dry Run

Preview which tests will run without executing them:

```bash
pytest --collect-only utk_curio/backend/tests/test_frontend/test_workflows.py
```

## Run a Single Test

```bash
# one workflow, one test method
pytest utk_curio/backend/tests/test_frontend/test_workflows.py::TestWorkflowCanvas::test_node_and_edge_count[vega.json]

# all checks for one workflow
pytest utk_curio/backend/tests/test_frontend/test_workflows.py -k "vega.json"
```

## Test Matrix

`TestWorkflowCanvas` is parametrized per workflow via `pytest_generate_tests` in `conftest.py`. Each workflow runs three checks:

| Test | What it verifies |
|---|---|
| `test_node_and_edge_count` | Canvas has the exact node/edge counts from the JSON |
| `test_node_positions` | Relative x-ordering of nodes is preserved |
| `test_node_type_and_content` | Correct editor widget per node category (code, grammar, datapool, passive) |
| `test_node_execution` | Nodes execute correctly and produce the expected output |

## File Layout

```
test_frontend/
  conftest.py                 # workflow list, env filtering, pytest_generate_tests hook
  stacks.py                   # the kinds of stack, the markers of what a test needs, each kind's -m rule
  fixtures.py                 # server startup, browser/page fixtures, loaded_workflow (DB-stub login)
  utils/                      # helpers, one module per area; `from .utils import X` finds any of them
    environment.py            # REPO_ROOT, state_root, stack flags and public config, debug_log
    sandbox.py                # direct sandbox calls, execute_workflow_programmatically
    vega_svg.py               # Vega-Lite SVG helpers
    capture_waits.py          # viewport fit, dismiss_toasts, webfont, loaded-editor and running-node waits
    images.py                 # captures (a Curio tooltip hidden unless kept), _compare_images
    dialogs.py                # accept_confirm_dialog, wait_for_drawer_closed, leave_agent_badge
    screenshots.py            # save_workflow_test_screenshot, mint, re-mint and candidates, frame_nodes
    closeups.py               # save_node_closeup, node captures (wait_for_node_still), close-up budgets, viewport hints
    interactions.py           # interaction frames, brush and mark probes
    tooltips.py               # the Curio tooltip: hovers, the one on screen, its close-up box
    servers.py                # ports, e2e_existing_servers
    auth.py                   # signup helpers, require_owner_view
    db_stubs.py               # stub_* helpers, api_json
    palettes.py               # open_tools_palette, close_tools_palette, tools_palette_is_open
    upload.py                 # upload_workflow
    canvas_authoring.py       # drag_to_canvas, connect_nodes, set_node_code, play_node
    photos.py                 # an aerial photo's service answered in the page, a map compared with its tiles,
                              # a page held to the test stack's host
    street_tiles.py           # OpenStreetMap's tiles answered in the page with a drawn one
    run_all.py                # Run All state, holding a run open
    node_drawings.py          # assert_vega_canvas_rendered and the other drawing checks
    offline_install.py        # a test package in the catalog, its library in a wheelhouse
    stand_ins.py              # a model's stand-in planted as fetched, a photo's map tiles planted,
                              # a bucket collection cached
    page.py                   # FrontendPage
    scripted_llm.py           # scripted agent turns
  packages/                   # test packages, planted in a backend's catalog for one test
  test_alive.py               # smoke tests: backend, sandbox, frontend are live
  test_auth_flow.py           # signup → projects → signout → signin (UI path)
  test_workflows.py           # TestWorkflowCanvas - DB-stubbed auth via loaded_workflow
  test_project_save_load.py   # + New Workflow → save → reload (UI auth)
  test_project_dirty_guard.py # beforeunload guard on dirty canvas (UI auth)
  test_project_ownership.py   # two-user isolation via /api/projects (UI auth)
  test_guest_project_cleanup.py
  test_guest_flag.py          # ALLOW_GUEST_LOGIN toggle
  test_no_project_menu.py     # File-menu UI in --no-project mode (CURIO_E2E_STACK=no-project)
  test_share_link.py          # share URL: owner creates, second context visits read-only
  test_curios_dataflows_e2e.py # the gallery by user, and a change to one of Curio's dataflows kept in a copy: an
                              # account's, and a hosted guest's in the account it creates
  test_shared_guest_workspace.py  # guest workspace shared across browser contexts
  test_examples.py            # structural drift check on docs/examples (no browser)
  test_dataset_palette.py     # computed dataset shows in the dataset palette and persists
  test_node_catalog.py        # Node Catalog drawer: list, search, add/remove -> palette
  test_data_catalog.py        # Data Catalog drawer: hub datasets, search, add/remove, import
  test_agent_catalog.py       # Agent Catalog drawer: list, search, add -> palette, requiresAgents closure
  test_agent_runs_e2e.py      # EVERY built-in agent: install -> attach -> run a scripted turn (NO browser)
  test_agent_chat_e2e.py      # one chat-panel baseline screenshot per agent + a change card and its Undo + a table in a reply
  test_dataset_export.py      # Data Catalog detail panel -> Export: the downloaded name and bytes
  test_dataset_lineage_e2e.py # one edge -> the dataset's lineage grows (panel, card badge, server)
  test_computed_json_output_e2e.py # dict/scalar node output installs as json, no warning (#180)
  test_data_pool_scroll_e2e.py     # the Data Pool node scrolls its own rows (#156)
  test_package_export_import.py   # palette export download -> re-import (dup + renamed clone)
  test_save_as_package.py     # node -> Save as package -> Export -> load back
  test_canvas_authoring_e2e.py     # build by hand: dataset -> drag -> connect -> run
  test_multi_input_authoring_e2e.py # two palette-dragged producers wired into one node's circles (#159, #662)
  test_canvas_delete_key_e2e.py    # Delete and Backspace both delete; neither does inside Monaco (#153)
  test_editor_on_demand_e2e.py     # sign-in never loads Monaco, and the gallery loads it ahead; on the canvas
                                   # an editor takes typing and runs, with no request outside the test stack
  test_autark_grammar_edit_e2e.py  # a mid-document grammar edit sticks on the first keystroke (#157)
  test_project_page_scroll_e2e.py  # the projects grid scrolls inside the viewport (#161) - no canvas
  test_global_imports_e2e.py       # an upstream import reaches downstream; np/wkt need none (#158)
  test_optional_package_install_e2e.py # a package with the built-in package's libraries installs beside it (#154)
  test_example_docs_parity.py      # examples vs their walkthroughs and README (#148) - no browser
  test_spa_deep_link_e2e.py   # a dotted deep link boots the app on the PRODUCTION static server
                              # (needs a built dist/; FAILS rather than skips without one)
  test_library_manager_e2e.py      # Installed-libraries modal -> a node imports the lib
  test_broken_library_e2e.py       # pip says installed, python cannot import: every install surface
                                   # says which library and why, and holds the pip-failed and
                                   # probe-failed answers apart from it (offline via
                                   # /api/testing/broken-library + /api/testing/pip-behaviour;
                                   # writes nothing to the shared catalog)
  test_package_roundtrip_e2e.py    # canvas node -> package -> archive -> import -> run it
  test_package_metadata_roundtrip_e2e.py  # Node settings + package metadata survive the archive
  test_saved_package_nodes_e2e.py  # a saved copy of each kind of node works as the node, for an
                                   # agent and a shared dataflow's reader too; a node its package is
                                   # too old for says to update it
  test_saved_map_e2e.py           # a saved copy of an Autark map works as the map, for the same two
  test_owners_package_nodes_e2e.py # an invited editor drags a node of the owner's package, which opens
                                   # with its code, the owner's tab open or closed, or her package
                                   # saved again since, and saves one of hers into a package of his
                                   # own: hers stays as it is
  test_link_package_nodes_e2e.py  # a node of the owner's package, for someone with only the link:
                                  # its stored result, or which package it needs, whose words
                                  # show whole
  test_link_autark_loader_e2e.py  # the same below an Autark node that only loads data: each stored
                                  # result, the loader's too, and still once it loaded again
  test_workflow_deps_e2e.py   # loading a dataflow auto-installs its declared packages
  test_package_libraries_offline_e2e.py  # a package's library installs on every path that adds
                                   # it: a drawer card drop (and its menu of a package's
                                   # nodes), a dataflow's lockfile (and the node's card, when
                                   # that install fails), the catalog page
                                   # (offline via /api/testing/wheelhouse and
                                   # /api/testing/catalog-package)
  test_library_install_integration.py  # library install -> sandbox import (NO browser)
  tour.py                     # screencast toolkit: caption/cursor overlay, pacing, video output
  test_feature_tour_video.py  # records the feature-tour screencast (CURIO_TOUR=1; not a test)
  stress.py                   # stress harness: issue probe, step wrapper, report writer
  test_stress_tour_video.py   # records the six-chapter stress screencast (CURIO_STRESS=1)
```

Four of these deliberately do not drive a browser. `test_examples.py` is a
structural check on the bundled dataflow JSON, and `test_example_docs_parity.py`
is its documentation counterpart - it holds each example's walkthrough and its
`docs/README.md` row to what the JSON actually contains, comparing parsed
structures rather than text so the prose can stay hand-condensed.
`test_library_install_integration.py` requests no `page` fixture: it lives here
only to reuse `curio_servers` / `current_server` / `sandbox_server`, and isolates
the backend-to-sandbox process boundary from every UI concern, so a failure says
immediately which half broke.
`test_agent_runs_e2e.py` requests no `page` fixture for the same reason, and is
described under **Agent runs** below.

## CURIO_NO_PROJECT-mode tests

The suite has two configurations with mutually-exclusive UI surfaces:

- **default** (`CURIO_NO_PROJECT=0`, the implicit value): the SPA exposes a per-user `/projects` page and the File menu offers `New dataflow` / `Load dataflow` / `Save dataflow` / `Save dataflow as` / `Export as notebook` / `Installed libraries` / `Go to projects`.
- **no-project** (`CURIO_NO_PROJECT=1`): the SPA auto-guest-signs in, routes `/` directly to `/dataflow`, and hides only the project-backed entries (`Save dataflow` and `Go to projects`); `New dataflow`, `Load dataflow`, `Save dataflow as`, `Export as notebook` and `Installed libraries` remain visible.

A test of the no-project UI is marked `no_project`, and runs only against a stack started with `--no-project`, which no CI job starts (see the next section). To run them:

```bash
CURIO_E2E_STACK=no-project pytest utk_curio/backend/tests/test_frontend/test_no_project_menu.py
```

`fixtures.py::curio_servers` starts its stack with `--no-project` for that kind, so no extra wiring is needed.

## What a test needs of its stack

No e2e test skips. A test that needs something of its stack carries a marker, and a run deselects it where its stack cannot run it ([`stacks.py`](stacks.py)):

| Marker | The test needs | CI job that runs it |
|---|---|---|
| `accounts` | sign-in and accounts (`CURIO_NO_AUTH=0`) | test-gpu or an e2e-desktop part |
| `no_accounts` | a stack without accounts (`CURIO_NO_AUTH=1`) | test-isolated |
| `no_project` | a stack started with `--no-project` | none |
| `needs_parallel` | the sibling backends of `--parallel` | test-gpu |
| `stress`, `tour`, `gallery` | `CURIO_STRESS=1`, `CURIO_TOUR=1`, `CURIO_UI_GALLERY=1` | none of the e2e jobs; test-gpu-stress runs the browser tier (`test_stress_browser.py`) |

A test with none of them runs on every stack but a `--no-project` one. `CURIO_E2E_STACK` names the kind of stack a run is against: unset for a stack with accounts and the projects page (test-gpu's, e2e-desktop's, test-gpu-stress's and a local run's), `isolated` for one without accounts (test-isolated's), and `no-project` for one started with `--no-project`. Each kind adds a fixed rule to pytest's `-m`, after any `-m` of the caller's:

| `CURIO_E2E_STACK` | The rule it adds |
|---|---|
| unset | `not no_accounts and not no_project` |
| `isolated` | `not accounts and not needs_parallel and not no_project` |
| `no-project` | `no_project and not accounts and not no_accounts and not needs_parallel` |

and every kind adds `not stress`, `not tour` and `not gallery` unless that suite's variable is 1. `picked(variable, name)` marks one recording of an opt-in suite, which runs when its variable is unset or lists its name (`CURIO_STRESS_CHAPTERS`, `CURIO_STRESS_SESSIONS`).

Once its servers are up and before its first test, a session checks that the stack's `/api/config/public` says what `CURIO_E2E_STACK` declares: accounts on or off, the projects page on or off, and, with accounts, guest sign-in on (`ALLOW_GUEST_LOGIN=1`). When it does not, every test fails, naming what to set. A `needs_parallel` test in a run of one shard fails at its setup. The collection refuses a test marked both `accounts` and `no_accounts`, an e2e test with a marker no plugin registers, and a `picked` variable that names no test it collected.

A run that writes JUnit writes beside it `<stem>.deselected.json`, every e2e test it deselected and why: `ci-report/e2e.deselected.json` beside `ci-report/e2e.xml`. Outside the e2e suite, [`../places.py`](../places.py) deselects the same way, by where the run is, each test whose marker needs what the run cannot give it (a checkout, the preview runner, the exec-user stack, a GPU), with the same composer, reasons and record ([`../selection.py`](../selection.py)). The CI report's check that every test ran (`scripts/ci_never_run.py`) reads them: it fails the run for a test that every job deselected by a marker unless its `KNOWN` list names it, for any test that skipped in any job that sends its results to the report (test-gpu-stress's browser tier sends none), and for an e2e or unit job whose JUnit has no record beside it. A test that cannot run on a stack it is selected on fails there.

## Catalog surfaces

**No seeding is needed.** All three catalogs are live scans of committed
content: the Node Catalog reads `<repo_root>/packages/`, the Data Catalog reads
`<repo_root>/datasets/` (surfacing as `origin: "hub"`), and the Agent Catalog
reads the shipped agents in `<repo_root>/agents/`. A fresh test user already
sees five packages, three datasets and seven agents.

**Only a test package may be installed in a test, `test.ui-node@1` when any will do.** It is a test package
(`packages/test.ui-node@1/`, made with `scripts/new_package.py --with-ui`, its
bundle built by `npm run build:packages`), which the `ui_node_in_catalog`
fixture plants in the backend's catalog for one test and takes out after
(`utils/offline_install.py`'s `catalog_test_package`). It declares no python
dependencies, so nothing shells out to pip. `curio.weather@1`,
`curio.ensembles@1` and `model.curio.ddrnet23-slim@1` pull rasterio / geopandas /
**torch** through a synchronous call capped at 30 minutes - and worse, the
resulting user-store copy makes *every later* `curio start` re-resolve those deps
(`utk_curio/cli/dependencies.py` walks every user store on boot and `sys.exit(1)`s if pip fails). The
e2e suite cannot stub pip: it runs in the backend subprocess, not the pytest
process. Guard the install endpoint with `page.route` so a mis-targeted click
fails in milliseconds instead.

Other things that surprise people here:

- **"Installed" in a drawer means the project lockfile**, not the user store. A
  fresh project's Node and Data drawers therefore offer `Add to project`, even
  though `.curio/users/*/packages/` persists across runs. A package the
  lockfile names and the store lacks, as after an install that failed, has
  `Install` beside `Remove from project`; one the catalog lacks too has a row
  that says so, with `Remove from project` alone. Its Agent Catalog
  drawer offers `Remove from project` on every card: each new dataflow starts
  with the seven agents, so a test about adding one first takes it out through
  the API (`DELETE /api/agents/projects/<id>/<coord>`, or
  `DELETE /api/agents/imports/<coord>` for all projects).
- `curio.builtin@*` is always treated as installed and offers **no** buttons: it
  ships with every instance and can be neither uninstalled nor published.
- **Export is palette-only** and gated to (user store ∩ project lockfile) minus
  builtin.
- **A plain re-import is expected to 400.** `onPickArchive` never sets
  `replace`, and no UI path does, so re-importing an installed coordinate fails
  by design. Rename the manifest `id` to fork it instead.
- Card roots carry `data-pkg-dir` / `data-dataset-id` / `data-agent-coord`.
  Prefer them over display copy.
- **Catalog ages run on a fixed date.** Cards, details panels and palette rows
  say how long ago each item was made ("2d ago", "Updated 141d ago"), measured
  against the browser's clock, and shipped items carry fixed dates. A test
  whose captures show one carries the `catalog_calendar` marker (a walkthrough
  scene: `catalog_calendar=True`). Its browser then runs on `CATALOG_CALENDAR`
  (`utils/catalog_clock.py`) through Playwright's clock, and the backend stamps
  the datasets, packages and models the test makes on the same date
  (`/api/testing/clock`), so they read "1m ago" beside the shipped ones. Both
  clocks run on from that date at the real pace. A test whose captures show
  times to the second, as a node's runs in its provenance drawer do, carries
  `catalog_calendar(stopped=True)`: the backend's clock then stands at the
  date for the whole test, so everything it stamps, the start and end of each
  node a run on the server runs among them, reads that one time. A test that
  makes records at different times stands the backend's clock at each with
  `stand_record_clock_at`.
  `test_catalog_calendar_e2e.py` fails when a shipped item is dated less than
  two days before the calendar: move the date past it, then re-mint the frames
  of the marked tests.
- **Every catalog confirms an add and a remove, with an in-app dialog** (#196,
  #197). No drawer calls `window.confirm`, so `page.on("dialog", ...)` never
  fires for them - a test written that way clicks the card
  button, silently does nothing, and fails later for the wrong reason. Use
  `utils.accept_confirm_dialog(page, title=..., button=...)`, and note the
  ordering: the card click only *opens* the dialog, so the request to wait on
  is triggered by the confirm, not by the click. The Node catalog keeps its
  richer `InstallPermissionsDialog` for adds (permissions + dependency
  conflicts); Data and Agent use the plain ConfirmDialog.
- **`get_by_role("dialog")` is ambiguous while a drawer is open.** The drawers
  are themselves `role="dialog"`, so scope by accessible name -
  `page.get_by_role("dialog", name="Remove Chat?")` - which
  ConfirmDialog wires from its heading via `aria-labelledby`.
- **`packagesApi` percent-encodes the dirName**, so the `@` in
  `curio.canvas.draft.<slug>@1` reaches the wire as `%40`. An
  `expect_response` predicate built from the raw dirName never fires; match on
  the method and a path prefix instead.
- **Two authoring fields are write-only and cannot be round-tripped.**
  `#pkg-meta-runtime` (`compatibility.curioRuntime`) is not carried on
  `PackagePayload`, so `PackageMetadataModal` opens it blank every time and a
  reopened modal can never show what was saved. The Node settings modal's
  `Provenance` checkbox is canvas-local: a saved node declares its
  template's own `hasProvenance`, whatever the box says. Asserting the box
  through an archive fails for reasons that have nothing to do with the
  archive.
- **Node settings port rows have no label, id or test id**, and their class
  names are hashed CSS modules. Locate the section by its heading text and step
  up one level (`get_by_text("Input ports", exact=True).locator("xpath=..")`),
  then index `input` / `select` per row.
- **The Node settings -> Save As handoff crosses a store sync.** Node settings'
  `onSave` calls `updateDataNode` and `setSaveAsOpen(true)` in one batch, but
  `updateDataNode` writes FlowProvider's `useNodesState` array, which reaches
  React Flow's store only when its prop-sync effect runs - after the render
  where `show` flips true. `NodeSaveAsModal` selects the node off the store
  with `useStore`, so it packages the edited node. Guarded by
  `test_package_metadata_roundtrip_e2e.py::test_node_settings_configuration_reaches_the_saved_package`
  and, in milliseconds, by `src/tests/components/nodeSaveAsModalNodeSource.test.tsx`.
  Worth knowing when reading `test_package_roundtrip_e2e.py`, which sets its
  labels through the node header pencil in a *separate* interaction and so never
  exercises the same-batch handoff.
- Palette kind rows carry `data-pkg-template-id` - the same descriptor id the
  row writes into `dataTransfer`, so addressing a row and dropping that kind
  cannot drift apart. Canvas nodes carry `data-curio-node-status`
  (`idle` / `running` / `done` / `error`) and `data-curio-node-output` on the
  inline output box. The last one matters: `.nowheel.nodrag` is on the editor
  wrapper too, so a `.first` match there returns Monaco's rendered code.

## Agent runs

`test_agent_catalog.py` covers the drawer and the palette but never runs a turn.
These two modules run one, for **every** built-in agent, and both parametrize
over the shipped agents directly (`builtin.list_builtin_manifests()`, the folders
in `agents/`): add an agent folder and it is covered on the next run, or it fails. `test_agent_runs_e2e.py` also asserts
that the parametrized set equals what `GET /api/agents/catalog` serves, so an
agent arriving by some other path cannot slip past.

| Module | Browser | What it is for |
|---|---|---|
| `test_agent_runs_e2e.py` | no | The correctness gate: install -> attach -> run -> the reply, the change that landed or the tool round, and the persisted transcript. ~1-2 s per agent. Each agent runs twice, fenced and on native tools, and one run falls back from native to fenced. One more writes an Autark document under its reply schema, and one holds the Dataflow Builder's model call past `api_json`'s default wait: a turn is waited for until it ends (`TURN_S` bounds only a turn that never does). Another answers the scripted LLM configuration's write 30 s late, through a loopback server in front of the backend, as a stalled CI disk did: setup waits for it. |
| `test_agent_chat_e2e.py` | yes | Drives a real chat turn per agent and captures the baselines below. A mutate-capable agent's **change lands with the reply and is held to the canvas actually changing**; a report-only one is held to the canvas NOT changing. A table in a reply, wider than the chat, scrolls sideways in its own box and breaks no word, but for one longer than its column, which breaks inside its own cell. |

**What gets captured, and why it differs by agent.** 3 of the 4 catalog agents
make a change these tests can see land; the Dataset Finder's turn is a read
(its one mutation, a dataset install, needs a real catalog row) - so there are
two kinds of evidence and two capture shapes.

| Agent kind | Baselines under `agent-run` | The assertion behind it |
|---|---|---|
| report-only (1) | `<agent-id>.png` - the chat panel, clipped | the reply rendered, and the saved dataflow is byte-identical afterwards |
| mutate-capable (3) | `<agent-id>_chat.png` (panel) + `<agent-id>.png` (full canvas) | the change landed and the node was really created or rewritten, on the server *and* on the canvas |

Three things about those captures are deliberate:

- **The report-only baseline is clipped to the panel** (`clip_selector` on
  `save_workflow_test_screenshot`). A full-page capture was more than half
  canvas and left rail - nothing about the agent - and worse, it diluted the
  comparison: a regression inside the panel had to move 10 % of a frame it only
  partly occupies before the diff would notice.
- **The mutate baseline closes the chat panel first.** `fitView` spreads nodes
  across the whole viewport while the panel covers its right ~44 %, so the node
  the agent just created sits behind it - the canvas is the evidence, and it has
  to be in frame to be evidence.
- **A screenshot is never the only check.** A missing baseline is written and
  passed, so an error banner or an empty transcript would become "expected
  output" as quietly as a good capture. Every parameter asserts the outcome
  first, and the PNGs still want reviewing by eye before they are committed.

**No LLM, no key, no network.** `api_type == "testing"` dispatches to the
scripted provider in [`app/agents/testing_provider.py`](../../app/agents/testing_provider.py),
which pops replies off an in-process FIFO and records every message list it was
handed. Three things make that usable from a test:

| Step | How |
|---|---|
| Point the user at it | `use_scripted_llm(backend, token)` - real `/api/agents/llm` calls that add a `testing` LLM configuration and make it the default, so the production `resolve_llm` path is the one under test |
| Script the replies | `script_agent_replies(backend, *replies, dataflow=project_id)` -> `POST /api/testing/agent-script`. One entry **per provider call**: a reply carrying a `toolRequest` tail is answered by the runtime and the model is prompted again, so script the follow-up too |
| Script native tool calls | `script_agent_replies(backend, *replies, native_tools=True, dataflow=project_id)`: the scripted endpoint calls tools natively, so runs are offered their tools instead of the fenced syntax (a reset puts it back). A reply is then `{"text", "toolCalls": [{"name", "arguments"}]}`, the name a tool id or its native name; `{"error": ..., "status": 400}` makes the call refuse the tools, which is how a test reaches the fallback tool calls: the same round again on the fenced protocol. `structured_output=True` makes it take a reply schema, so content written for an Autark node is scripted as the constrained JSON (`reply_schemas.autk_reply_schema(...).encode(document)`) |
| Script a created node's id | `script_agent_replies(backend, *replies, node_ids=(uuid,), dataflow=project_id)`: the next nodes an agent's change creates get these ids, in order, until the next reset. Use it when a capture shows the change card: it prints the id, and a random one wraps that line or not by its width, moving the transcript by a line |
| Read what reached the model | `captured_system_prompt(backend, dataflow=project_id)` / `captured_agent_prompts(backend, dataflow=project_id)` -> `GET /api/testing/agent-script`; `captured_agent_calls(...)` says which configuration answered each call, and `captured_agent_offers(...)` which native tools and which reply schema each call carried |

Like every route in that blueprint, the `agent-script` routes answer only on a
test rig that is not production; they also check the scripted provider's own
switch, since unlike `stub-login` they read prompt text back out of the process.

Every one of these helpers takes `dataflow`, the dataflow whose turns it
scripts or reads, and none has a default. The scripted model's queues are each
backend process's own, and a dataflow's turns run in the process that owns it,
so with several backend processes (`--backend-processes`) the call carries the
`X-Curio-Dataflow` header that nginx routes it by, and a process that does not
own the dataflow refuses it. `dataflow=None` is for the calls the home process
makes for no dataflow.

Things worth knowing before adding to these:

- **The scripted reply proves nothing about *which* agent ran** - it is the same
  string for every parameter. The per-agent claim is on the captured system
  prompt, which the run composes from that agent's own preamble + instruction
  bytes. Keep that assertion or the parametrization becomes decoration.
- **Never script `web.search` / `web.fetch`.** `agent.curio.researcher` declares
  them and `app/agents/egress.py` really opens sockets. The suite scripts its
  `node.create` instead, and it also declares the local read tools
  `dataflow.read` and `node.read`.
- **`discovery.search` is the exception, and only because of the corpus.**
  `agent.curio.dataset-finder` declares it, and it too really opens sockets - but the
  harness exports `CURIO_DISCOVERY_FIXTURES`, so in this stack the discovery
  transport answers from recorded responses instead. That is what makes an
  agent-driven download testable at all. It holds only while that variable is
  set: if you copy a Discovery Catalog spec into a harness that does not export it, the
  stack will reach a real portal. `discovery.sources` is safe unconditionally -
  it reads manifests off disk.
- **Only three mutate tools are minted here**, and `MINTABLE_TOOLS` is ordered
  most-specific-first because an agent that declares several gets the first
  match: `dataflow.plan.write` (so the Dataflow Builder plans rather than
  creating one node), then `node.create` (it puts a NEW node on the
  canvas - the most visible proof an agent did something), then
  `node.content.write`. That spread is intentional: one plan and two node
  creations. No card's first match is `node.content.write` (node content is
  the Node Builder's mode), so `TestAgentChangeCard` in
  `test_agent_chat_e2e.py` lands a content replacement and undoes it. The remaining mutate contracts
  (`dataset.install`, `package.install`, `package.draft.apply`) each need a real
  catalog row, or a run of the isolated build service; their mints are covered
  in-process by
  `test_agents/test_routes_turns.py` and `test_agents/test_routes_proposals.py`,
  and an agent declaring only those falls through
  to the read-tool leg.
- **A change lands with the reply**: a plan, a node, a node's code or
  settings reach the canvas as the reply ends, and the change's card in the
  chat offers **Undo**. Only an install has a review card's `Apply`.
- **The transcript's vocabulary is `{"role": "user"|"agent", "text": ...}`.**
  `assistant` exists only in the provider-context mapping in `sessions.py`.
- **`TestAgentChatGallery` is in `fixtures.py::_SHARED_SESSION_CLASSES`**, so the
  DB is not truncated between its parameters - it logs in once and each
  parameter stubs its own *project*. A reset would invalidate the stub user's
  token while the browser still holds the cookie.
- Two things inside a capture vary run to run and the 10 % budget absorbs both:
  the run-status line's wall-clock duration, and the session id in the panel
  header. Token counts do not vary (`DEFAULT_USAGE` is fixed), so
  `2 calls x 46 = 92 tokens` is stable for a one-tool-round turn.

**One run at a time.** Two concurrent E2E runs share ports 5002/2000/8080 *and*
`.curio/test/urban_workflow_test.db`, so the second one's autouse
`e2e_clean_db` truncates `user_session` out from under the first, which then
fails with a 401 wherever it happens to be. It looks exactly like a flaky test
and is not one.

## Libraries

`test_library_install_integration.py`, `test_library_manager_e2e.py` and the
real-install test of `test_missing_module_install_e2e.py` **really run pip**, on
a local wheelhouse and no index (`offline_libraries`), so nothing is downloaded.
Each installs a library of its own, a wheel built for it whose module holds
`MESSAGE`. In the first two, the node's output must carry that message. The
real-install test's node only imports the library and returns `[1]`: after the
install, its run's reply must hold an output path and a `missingModule` of
`None`.

- **JS library install does not exist.** `POST /api/packages/libraries` with
  `kind: "js"` returns 501, as does the DELETE. There is no npm runner; JS nodes
  resolve imports only against `<repo_root>/node_modules`, populated by
  `npm install` at launch.
- **Only a library outside the sandbox's `_globals_cache` can demonstrate a
  fresh import.** Anything in that cache (`pandas`, `geopandas`, the DuckDB
  helpers, …) is already in `sys.modules` for the sandbox's lifetime. The tests
  use `curio-wheelhouse-library-install`, `curio-wheelhouse-library-manager`
  and `curio-wheelhouse-missing-module`: never preloaded, and each a
  *different* library, so none can poison another's negative control within
  one server session.
- **Not repeat-safe.** Teardown pip-uninstalls the library, but its module
  stays warm in `sys.modules` of the still-running sandbox, so the negative
  control cannot be re-armed within one server session: the test fails. Restart
  the servers between runs.
- A library install is importable by the next node execution with **no sandbox
  restart**: backend and sandbox launch from the same `sys.executable`, so pip
  writes into the site-packages the sandbox already imports from.

## Cleaning up after a test

`e2e_clean_db` truncates the mutable tables AND deletes the accounts' stores in
`.curio/test/users/` plus `.curio/test/agents-catalog/` and
`.curio/test/skills-catalog/` between tests, over
`/api/testing/reset-db` when it is talking to a separately-started backend and
on the files otherwise (#308). That matters because `user.id` is a bare sqlite
rowid alias, so ids recycle: a store left behind is handed to the next
account a test creates. Curio's own account stays, with the shipped dataflows
and its store, as the stack's start made them; an example a test had made there
(`/api/testing/stub-project`, asked for the shared guest) goes. Before it
deletes anything, the reset stops the agent
jobs still running, as the user's Stop does, and waits for them as it waits
for the requests in flight: a Solve session keeps making passes until its
deadline, and its calls to the scripted model would take the replies the next
test scripts.

What that clean does NOT undo is anything a test leaves outside those trees:
libraries pip-installed into the interpreter, the shared Data Catalog, files
written under `.curio/data/`. A test that installs a package, imports a shared
dataset or adds a library still has to clean up after itself.

Use a **non-autouse** yield fixture and request it explicitly: the autouse
`e2e_clean_db` finalizes *last*, so an explicitly-requested fixture still has a
live stub user (and a valid token) to authenticate its DELETE calls with. Go
through the real routes rather than deleting files - for libraries that matters,
because the route runs in the backend process, the only interpreter guaranteed to
match the sandbox's.

A `page.route` handler that does more than answer, abort or continue its route
(one that calls `route.fetch()` and reads the answer) comes off before its
context closes. Closing a context does not wait for the calls of a route still
running: one that reads its answer after the close fails with "Response has
been disposed", and Playwright raises that at the worker's next call, which can
be the next test's. Close a context the test opened with
`close_after_routes(context)`, and end the routes of pytest-playwright's `page`
in a `finally` with `end_routes(page)` (`utils/routes.py`). Both wait for the
calls still running, so release any route a test parks unanswered first.

## Feature-tour screencast

`test_feature_tour_video.py` is not a test. It borrows this harness - the stack
boot, the WebGPU-capable Chrome, the canvas helpers - to record a narrated
screencast of Curio's features, and it is marked `tour`, so a run deselects it
unless `CURIO_TOUR=1` and a normal suite run never pays for it.

```bash
# from utk_curio/backend, with PYTHONPATH=<repo root>
CURIO_TOUR=1 pytest tests/test_frontend/test_feature_tour_video.py -s

# re-record two scenes, slower
CURIO_TOUR=1 CURIO_TOUR_SCENES=linkedviews,dashboard CURIO_TOUR_SPEED=0.8 \
  pytest tests/test_frontend/test_feature_tour_video.py -s
```

The take is one continuous Playwright recording of a single page, so the whole
tour runs in one browser session: signup, the projects page, configuring the AI
provider, authoring a dataflow from a catalog dataset, dataset lineage, the Node
Catalog, the Agent Catalog, attaching and running an agent, Vega-Lite views,
the dashboard page, provenance, linked interactions, an Autark/WebGPU map, and the
catalog pages. Captions, a synthetic cursor and the spotlight ring come
from [`tour.py`](tour.py), which paints them into the page above the app -
Playwright records the page and nothing else, so a real pointer would be
invisible and a click would look unmotivated.

### The agent scenes need a provider

`apisettings` adds an LLM configuration (a base URL, an API key and a model) on
the API keys tab of API Settings on camera, and `agentrun` then asks that
endpoint a real question.
Curio ships no provider of its own and the tour's account starts with no
configuration, so this is load-bearing rather than decorative.

**The endpoint and the key are never constants**: put both in
`.curio/tour-provider.json` (`.curio/` is gitignored), or set
`CURIO_TOUR_LLM_BASE_URL` and `CURIO_TOUR_LLM_API_KEY`. The model comes from the
same file or `CURIO_TOUR_LLM_MODEL`, else gemma4. `apisettings` types the
endpoint on camera (the key shows as dots), and so does the user stress video
(`test_user_stress_video.py`), which runs the same scene, so a recording to
publish uses an endpoint that may be shown.

```json
{ "baseUrl": "https://…/", "model": "…", "apiKey": "sk-…" }
```

Without both an endpoint and a key, both scenes still record: they show the
panel and the chat, say so in a caption, and skip the call. Filming an agent
that visibly errors is worse than filming one that admits it is unconfigured. `agentrun` is the only scene
that leaves the machine, which makes it the one most likely to be the scene that
failed.

| Variable | Purpose |
|---|---|
| `CURIO_TOUR` | Must be `1`; a run deselects the module otherwise. |
| `CURIO_TOUR_SCENES` | Comma-separated scene ids (see `SCENES`); default all. A subset that starts mid-tour stub-logs-in and opens a scratch dataflow first. A scene that starts from another scene's work brings that scene along (`NEEDS`: `build` records `datacatalog` too). |
| `CURIO_TOUR_OUT` | Output directory (default `.curio/tour/`, which is gitignored). |
| `CURIO_TOUR_SPEED` | Pacing multiplier: `2` halves every hold, `0.8` lengthens them. Caption holds are derived from their word count, so this scales reading time too. |

Output is `curio-feature-tour.webm`. An `.mp4` is written alongside it when a
**system** ffmpeg is on `PATH`; Playwright's bundled ffmpeg is compiled down to
vp8/webm and cannot do it. A scene that raises is reported (with a
`failed-<scene>.png` next to the video) and the tour continues, so one broken
step costs a chapter rather than the whole take - the run then fails at the end
naming the scenes that broke.

## Stress-test screencast

`test_stress_tour_video.py` is the feature tour's adversarial sibling, and like
it, it is not a test. Where the tour shows each feature's happy path once, this
walks *everything* - every built-in and catalog node type, every catalog
dataset, every built-in agent - and deliberately takes the paths that are
supposed to refuse: an output wired to an output, a cycle, a node whose body
raises, a re-imported archive. It is marked `stress`, so a run deselects it
unless `CURIO_STRESS=1`; `CURIO_STRESS_CHAPTERS` picks chapters by their ids,
and the collection refuses an id it does not know.

```bash
# from utk_curio/backend, with PYTHONPATH=<repo root>
CURIO_STRESS=1 pytest tests/test_frontend/test_stress_tour_video.py -s -v

# one chapter, at the tour's pace instead of the stress default of 1.6x
CURIO_STRESS=1 CURIO_STRESS_CHAPTERS=agents CURIO_STRESS_SPEED=1.0   pytest tests/test_frontend/test_stress_tour_video.py -s
```

Six chapters, six recordings, **one pytest session** - the session-scoped
`curio_servers` fixture boots the stack once and owns its lifecycle. Run
`bash scripts/kill-curio.sh` first: an orphaned backend holds the test sqlite
file and the next run dies at conftest import with `PermissionError: [WinError
32]`.

| Chapter | What it drives |
|---|---|
| `access` | signup validation, real signup, the persona picker, sign out, a wrong password, sign in; the projects page - search, all three sorts, grid/list, card click / Enter / Space / right-click, Duplicate, Rename, Delete, the detail drawer; Jupyter notebook import |
| `canvas` | all ten built-in tiles dropped and identity-checked; header band, resize, pin; every editor tab; Node settings including the port editor; invalid connections and cycles; the guarded delete; Backspace inside Monaco; box select; zoom; minimize/expand all; a node that raises; Run All; Save-as JSON and notebook export |
| `nodes` | the Node Catalog drawer's four tabs; **a real install of every catalog package** (`curio.weather`, `curio.ensembles`, `model.curio.ddrnet23-slim` each shell out to pip); every template those packages ship dropped onto the canvas; **authoring a new node type** through Node settings -> Save as package node -> a new package, then dragging it back out of the palette; package metadata; export, re-import (400 by design), the library manager (a real `titlecase` install, then a JS install that 501s) |
| `data` | the Data Catalog drawer's four tabs; **every hub dataset added to the dataflow**; the detail panel's four tabs; **a real import of every format** - CSV, Parquet, GeoJSON, GeoTIFF, an OSM PBF (split per layer) and a shapefile the chapter synthesises, since the repo ships none; dataset drag to canvas; a computed dataset and its lineage; the catalog pages and a deliberately bad dataset id |
| `agents` | API Settings from both of its entry points, a new LLM configuration with all four provider tabs and Fetch models, the HF token; **every agent in the catalog installed**; all three attach targets (node, connection, canvas); the chat panel's controls; **one live turn per attached agent** against the configured provider; applying a proposal |
| `views` | all eleven bundled examples loaded and run, Autark/WebGPU among them; linked brushing; the Data Pool scroll; a node with several inputs; JS Computation; widgets; the dashboard page and its layout editing; the provenance drawer, for the dataflow and for a node |

### What it produces

Output goes to `.curio/stress/` (gitignored), overridable with
`CURIO_STRESS_OUT`:

- `curio-stress-<chapter>.webm`, one per chapter. An `.mp4` lands beside each
  only when a **system** ffmpeg is on `PATH` - Playwright's bundled build is
  compiled down to vp8/webm and cannot do it.
- `<chapter>/` - screenshots, named for the step that took them, plus that
  chapter's `issues.json`.
- `ISSUES.md` and a merged `issues.json`, written by a class-scoped fixture once
  every selected chapter has run.

Every row in `ISSUES.md` is a **lead, not a verified defect**. `stress.Probe`
reports what the app said - console errors, uncaught page errors, failed
requests, 4xx/5xx responses, error and warning toasts (caught with a
MutationObserver, because `showToast` removes each one after 5 s) - plus any
node that finished red and any step that raised. Each carries the `mm:ss` offset
into its chapter's recording, so the moment can be watched rather than
reconstructed. `stress.EXPECTED` filters out what the app is documented to do
(the re-import 400, the JS-library 501, webpack chatter); those are still
exercised, still on camera, and logged to stdout so a rule that starts
swallowing a real regression can be spotted.

`StressRun.step` is the unit: it captions the step on camera, times it, catches
whatever it raises, screenshots the moment, and attributes the probe's output to
it. **A broken step never ends the chapter**, and a broken chapter never loses
the recording - `_record` finalizes the video in a `finally`.

### Two things to know before running it

- **It installs packages and libraries for real.** When pytest owns the stack,
  `tests/conftest.py` sets `CURIO_LAUNCH_CWD` to the **repo root**, so user
  package stores land in `<repo>/.curio/users/<id>/` - and `utk_curio/cli/dependencies.py` walks every
  user store on boot and `sys.exit(1)`s if pip cannot re-resolve one. Budget
  10-25 minutes for the torch install in `nodes`, and check that
  `python curio.py start` still boots afterwards.
- **The agent chapter needs a provider.** It reads
  `.curio/tour-provider.json` or `CURIO_TOUR_LLM_*`, the same way the feature
  tour does, so neither the endpoint nor its key is ever committed. Its API
  Settings step types the endpoint on camera, and its still and the saved row
  show it, so a recording to publish uses an endpoint that may be shown. With
  no endpoint it saves a placeholder that never resolves, since the form saves
  none without one. Without both it saves no key, records the surfaces, says so
  on camera, and skips the turns.

The class is listed in `fixtures._SHARED_SESSION_CLASSES`: chapter `access`
signs one account up through the real form and the other five keep using it, so
the autouse `e2e_clean_db` must not truncate between them.


## Environment Variables

| Variable | Purpose |
|---|---|
| `CURIO_E2E_WORKFLOWS` | Comma-separated workflow basenames to run (default: all) |
| `CURIO_E2E_USE_EXISTING` | Set to `1` to skip server startup and use running servers. Those servers **must** carry `CURIO_TESTING=1` or every `/api/testing/*` call 404s and the autouse `e2e_clean_db` fixture errors on setup; the CI overlays (`docker-compose.ci.yml`, `docker-compose.ci-isolated.yml`) and `scripts/test.sh` set it. `scripts/test.sh` also exports this variable for its whole run, so the backend unit suite does not claim ownership of a DB the running stack is serving from. |
| `CURIO_E2E_HOST` | Host for existing servers (default: `localhost`) |
| `CURIO_E2E_BACKEND_PORT` | Backend port for existing servers (default: `5002`) |
| `CURIO_E2E_SANDBOX_PORT` | Sandbox port for existing servers (default: `2000`). Reaches both the `/live` wait in `e2e_existing_servers` **and** the two helpers that call the sandbox directly, via `utils/sandbox.py::sandbox_base_url`. |
| `CURIO_SANDBOX_TOKEN` | The sandbox's shared secret for `/exec`, `/execJs`, `/get`, `/artifact-meta` and `/monitor` (`sandbox/app/auth.py`). The self-managed path mints one and publishes it to this process; **with `CURIO_E2E_USE_EXISTING=1` you must set it yourself, to the same value the running stack was started with**: `curio.py start` mints a random one otherwise, and nothing can recover it. A mismatch fails with that sentence. |
| `CURIO_E2E_FRONTEND_PORT` | Frontend port for existing servers (default: `8080`) |
| `CURIO_E2E_COMPARE_DIR` | Record every screenshot comparison, passing or not, into this directory: one folder each with the expected, created and difference images and `record.json`, which `scripts/ci_report.py` turns into one HTML page. Unset, nothing is recorded. |
| `CURIO_E2E_CANDIDATE_DIR` | CI's e2e jobs set it on every run but a re-mint: keep the captures a re-mint would write in this directory, under their baselines' names, and fail a test with a failed frame at its end, naming every such frame (see "Screenshot baselines"). Unset, or on a mint or re-mint run, nothing is kept and a failed frame fails its test where it is taken. |
| `CURIO_E2E_GPU_KIND` | The run's GPU kind, `arcade-gpu`, `utk-gpu` or `utk-desktop`: a frame with a baseline of that kind is compared with it (see *Baselines per GPU kind*). CI's test-gpu job sets it from its runner's name. Unset, every frame is compared with its default baseline. |
| `CURIO_TESTING` | Two jobs: switches the backend to test-only DB paths under `.curio/test/`, **and** is the second factor the `/api/testing/*` blueprint and the scripted LLM provider require. Exported by `../conftest.py`; externally-booted servers (compose stacks included) must be given it explicitly. |
| `DATABASE_URL_TEST` | SQLAlchemy URL for the test DB (defaults to `sqlite:///…/.curio/test/urban_workflow_test.db`). |
| `CURIO_TEST_WORKSPACE` | Persist the per-session test workspace here instead of a temp dir (debugging). |
