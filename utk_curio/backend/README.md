## Database management

See [CONTRIBUTING.md](../../docs/CONTRIBUTING.md#database-migrations) for
repo-wide migration guidance. Backend-specific notes are below.

- Create migration

```shell
# after update any model, run it to generate a new migration
FLASK_APP=server.py flask db migrate -m "Migration Name"
```

- Apply migrations

```shell
# run it to apply any migration that hasn't run yet
FLASK_APP=server.py flask db upgrade
```

## Test databases

Any test that boots the real backend (Playwright/E2E suite under `tests/test_frontend/`) runs against a **dedicated, wiped-clean test database**, never the dev `urban_workflow.db`. This keeps dev and test state fully separate.

- `CURIO_TESTING=1` must be set. `tests/conftest.py` exports it at import time, so every pytest run under `tests/` has it, whether launched by `curio test` or by pytest directly.
- The backend then resolves `SQLALCHEMY_DATABASE_URI` → `sqlite:///<CURIO_LAUNCH_CWD>/.curio/test/urban_workflow_test.db` (override with `DATABASE_URL_TEST`).
- A session-scoped fixture in `tests/conftest.py` wipes the file and re-applies migrations at the start of every pytest session; a per-test autouse fixture truncates mutable tables between tests.
- Unit tests in `tests/test_users/` and `app/projects/tests/` already use in-memory `sqlite://` and do not need `CURIO_TESTING`.

### Test-only DB stub endpoints

`create_app` registers [`app/testing/`](app/testing/routes.py) only on a test rig that is not production, when `CURIO_TESTING` is set and `_is_dev()` holds (`CURIO_ENV != 'prod'`). It is a Flask blueprint exposing:

- `POST /api/testing/stub-login` - create-or-find a user, open a `UserSession`, return `{user, token}`. A `password` is used only when creating the account; it is never applied to an account that already exists.
- `POST /api/testing/stub-project` - seed an empty `Project` owned by a user, return its `id`/`slug`.
- `POST /api/testing/reset-db` - truncate the mutable tables (`exec_cache_entry`, `dataflow_run_step`, `dataflow_run`, `kept_step_output`, `project_editor`, `project`, `auth_attempt`, `user_session`, `user`) and delete the per-user stores under `.curio/test/` that the freed ids would otherwise be handed (`stores: false` keeps them, to inspect what a test left). A request may name a subset of tables; anything outside that set is refused. Before it deletes anything, it answers new requests with 503 (all but `/live`, which still answers) and waits up to 30 s for the ones already running ([`app/testing/in_flight.py`](app/testing/in_flight.py)), so no request outlives its user; one still running after that is named in `still_running`. Runs on the server are stopped first, as Stop does, and waited for in the same 30 s: a run still going after that is named, with the nodes it runs, in `runs_still_going`, and the answer is 409 with nothing deleted.
- `POST|GET|DELETE /api/testing/agent-script` - the out-of-process door to the scripted LLM provider's reply queue (see [`app/agents/testing_provider.py`](app/agents/testing_provider.py)).
- `POST|DELETE /api/testing/clock` - set the clock that datasets, packages, models, the history's entries and a run's steps are dated by ([`app/common/record_clock.py`](app/common/record_clock.py)) to `{"now": <ISO 8601 time with a zone>}`, from which it runs on, or, with `"stopped": true`, at which it stands, or put it back on the system clock, as `reset-db` also does. E2E tests marked `catalog_calendar` set it to the date their browser runs on; one marked `catalog_calendar(stopped=True)` stops it there.
- `POST|DELETE /api/testing/run-server` - start a server of runs for a test ([`tests/_support/run_server.py`](tests/_support/run_server.py)), which every backend process may then ask as it asks those of `--run-servers-file`. It computes nothing: the body says how its runs stand now, with their files, and the answer names the runs it has and holds all it was asked. `reset-db` stops it, but with `run_server: false`.

A blueprint-level `before_request` also refuses with 404 unless `_is_dev()` **and** `CURIO_TESTING` both hold, and the `agent-script` routes additionally require the scripted provider to be enabled. Both factors matter, at the registration and in the guard: `CURIO_ENV` defaults to `dev`, so `_is_dev()` alone would mount `stub-login` - which issues a valid session for any username with no password - on any deployment whose operator never set it. Off a test rig, a path under `/api/testing/` or `/internal/testing/` answers as any unknown path does. Playwright helpers in [`tests/test_frontend/utils/db_stubs.py`](tests/test_frontend/utils/db_stubs.py) (`stub_db_login`, `stub_login_and_enter_workflow`) use these to skip the signup UI for tests where auth is incidental setup - e.g. the parametrized `TestWorkflowCanvas` class. Tests whose subject *is* the auth UI (`test_auth_flow.py`, `test_project_save_load.py`, `test_project_ownership.py`, `test_project_dirty_guard.py`) still drive the real `/auth/signup` and `/auth/signin` forms via `signup_e2e_user` / `signup_and_enter_new_workflow`.

See [`tests/test_frontend/README.md`](tests/test_frontend/README.md) for the full contract.
