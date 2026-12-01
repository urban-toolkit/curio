"""The session a read is made under, which the backend names in a header and
never in the URL (``execution/sandbox_client.sandbox_request``): ``/get``,
as JSON or as Arrow, ``/raster`` and ``/output-file`` read under the
session that header names, and nothing a failed read prints or answers
names it. Every token is fake.

The modules this exercises are imported inside each test, so a checkout
without them fails each test on its own."""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest

#: The header a read's session comes in.
HEADER = "X-Curio-Session"
ARROW = "application/vnd.apache.arrow.stream"
REPO = Path(__file__).resolve().parents[3]
RASTER = REPO / "utk_curio" / "backend" / "tests" / "test_frontend" / "data" / "autark_raster_utm16n.tif"
#: A fake sign-in token: no test holds a real one.
TOKEN = "fake-sign-in-token-0123456789abcdef"


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """A sandbox store of the test's own, in *tmp_path*."""
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", "./.curio/data/")
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    data = tmp_path / ".curio" / "data"
    data.mkdir(parents=True)
    release_connection()
    init_db()
    yield data
    release_connection()


@pytest.fixture()
def client(store):
    from utk_curio.sandbox.app import app

    return app.test_client()


def _table(session: str) -> str:
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(pd.DataFrame({"n": [1, 2]}), node_id="t", session_id=session)


def _raster(session: str, folder: Path) -> str:
    import rasterio

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    written = folder / "returned.tif"
    shutil.copyfile(RASTER, written)
    with rasterio.open(written) as dataset:
        return save_to_duckdb(dataset, "python-node", session_id=session)


def _exported(session: str) -> str:
    from utk_curio.sandbox.app.worker import _worker_init, execute_code

    _worker_init()
    result = execute_code(
        "    import pandas as pd\n"
        "    return curio_export(pd.DataFrame({'tree': ['oak', 'elm']}), 'trees')\n",
        "", "curio.builtin/data-export@1", "", session_id=session, save_dataset=False,
    )
    assert result["output"]["path"], result["stderr"]
    return result["output"]["path"]


#: Each read route: its path, what it reads made by *session*, and the
#: headers it is asked with besides the session's.
ROUTES = {
    "/get": lambda session, folder: ("/get", _table(session), {}),
    "/get as Arrow": lambda session, folder: ("/get", _table(session), {"Accept": ARROW}),
    "/raster": lambda session, folder: ("/raster", _raster(session, folder), {}),
    "/output-file": lambda session, folder: ("/output-file", _exported(session), {}),
}


@pytest.mark.parametrize("route", list(ROUTES))
def test_a_read_is_made_under_the_session_its_header_names(client, store, tmp_path, route):
    """What one session made is read by that session's header and by no
    other session's."""
    path, made, extra = ROUTES[route]("owner", tmp_path)
    own = client.get(path, query_string={"fileName": made}, headers={HEADER: "owner", **extra})
    other = client.get(path, query_string={"fileName": made}, headers={HEADER: "another-sign-in", **extra})
    try:
        assert own.status_code == 200, own.get_data(as_text=True)[:300]
        assert other.status_code != 200, other.get_data(as_text=True)[:300]
    finally:
        own.close()
        other.close()


@pytest.mark.parametrize("arrow", [False, True], ids=["json", "arrow"])
def test_a_failed_read_names_no_session(client, store, capfd, arrow):
    """A read that fails is told in the log and in the answer by what it
    read, never by the session it read under, wherever that session came."""
    headers = {HEADER: TOKEN, **({"Accept": ARROW} if arrow else {})}
    response = client.get("/get", query_string={"fileName": "no-such-artifact", "sessionId": TOKEN}, headers=headers)
    try:
        body = response.get_data(as_text=True)
    finally:
        response.close()
    printed = capfd.readouterr()
    assert response.status_code != 200 and "no-such-artifact" in body, body[:300]
    assert TOKEN not in body, body[:300]
    assert TOKEN not in printed.out + printed.err, printed.err[-600:]
