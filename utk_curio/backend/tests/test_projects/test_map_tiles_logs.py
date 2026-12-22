"""Whoever holds the URL of a map tile sees what it draws until its link is
over, so nothing Curio writes holds one (``projects/map_tiles.py``): not the
request log, not the log of a failure, not what a process prints, and not the
monitor's error log, which anyone may read. nginx's log, in a start of several
backend processes, is ``test_scripts/test_backend_router_nginx.py``'s.
"""
import json
import logging

import pytest

from utk_curio.backend.app.common import signed_links
from utk_curio.backend.app.monitor import errors
from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.backend.tests._support.served_app import served


@pytest.fixture()
def sandbox(app, monkeypatch):
    return tiles.stand_in(monkeypatch)


@pytest.fixture(autouse=True)
def an_empty_error_log(tmp_curio):
    errors.reset()
    yield
    errors.reset()


@pytest.fixture()
def template(client, user_and_token, sandbox) -> str:
    """The template of a link to a raster on a dataflow's canvas."""
    _user, token = user_and_token
    sandbox.made[(token, "flood")] = tiles.Output("flood")
    return tiles.link(client, f"/api/projects/{tiles.dataflow(client, token)}/map-tiles", "flood", token=token)[
        "urlTemplate"]


def _pieces(template: str) -> list:
    """What must not be found of the token in *template*: each of its parts."""
    pieces = [piece for piece in tiles.token_of(template).split(".") if piece]
    assert len(pieces) == 3, "the claims, when they were signed, and the signature"
    return pieces


def test_no_log_holds_the_url_of_a_tile_whatever_it_answers(app, template, sandbox, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.INFO, logger="werkzeug")
    url = tiles.tile_url(template)
    path = url.split("?")[0]
    sandbox.answers = [RuntimeError(f"no tile could be read for {url}"),
                       tiles.refused(404, "not-found", tiles.NOT_OPEN)]

    with served(app) as backend:
        assert backend.ask(url)[0] == 500
        assert backend.ask(url)[0] == 404
        assert backend.ask(url)[0] == 200
        assert backend.ask(f"{url[:-1]}")[0] == 403
        # A page tells the monitor of a failure of its own, in its words.
        report = {"message": f"HTTP 500 on {url}", "stack": f"Error: {url}\n    at load ({url}:1:1)", "url": url}
        assert backend.ask("/api/monitor/errors/client", sent=report)[0] == 204
        status, listed = backend.ask("/api/monitor/errors")
    assert status == 200

    # Each of them was written: a log that holds nothing holds no token.
    requests_logged = [record.getMessage() for record in caplog.records
                       if record.name == "werkzeug" and path in record.getMessage()]
    assert [line.rsplit(" ", 2)[-2] for line in requests_logged] == ["500", "404", "200", "403"], requests_logged
    assert "no tile could be read for" in caplog.text and "Traceback" in caplog.text
    printed = capsys.readouterr()
    assert "/map-tiles/tile" in printed.out
    kept = json.loads(listed)["errors"]
    assert {entry["source"] for entry in kept} == {"backend", "client"}, kept
    assert all(signed_links.TOKEN_MARK in json.dumps(entry, ensure_ascii=False) for entry in kept), kept

    for written in (caplog.text, printed.out, printed.err, listed.decode("utf-8")):
        assert [piece for piece in _pieces(template) if piece in written] == []


def test_curio_keeps_no_link_it_gave(client, db, tmp_curio, template, sandbox):
    """No table and no file of Curio's holds one, the dataflow's document
    among them, whatever its page does with it."""
    assert client.get(tiles.tile_url(template)).status_code == 200

    rows = [repr(tuple(row)) for table in db.metadata.sorted_tables for row in db.session.execute(table.select())]
    files = {file: file.read_bytes() for file in tmp_curio.rglob("*") if file.is_file()}

    assert rows and any(file.name == "spec.trill.json" for file in files), "nothing was searched"
    for piece in _pieces(template):
        assert not any(piece in row for row in rows)
        assert [str(file) for file, held in files.items() if piece.encode("ascii") in held] == []
