"""The reads a dashboard's page and a notebook's import ask the sandbox for
name the account each is made for, as a node run of the same request names
it: a dashboard's saved outputs, the rasters its maps load and the rows its
media links are made from, for the dataflow's owner, whose account its runs
run as, whoever opens it; the chart specs a notebook's import reads back
from its run, for the account that imports it. The backend names that
account in the ``X-Curio-Account`` header (``sandbox_client.sandbox_request``),
and the sandbox makes the read as that account's system account.

A stand-in answers the HTTP calls of the backend's own client of the
sandbox, so each read's header is the one the backend sends.
"""
import json
from urllib.parse import urlsplit

from utk_curio.backend.app.projects import services
from utk_curio.backend.tests.test_projects.test_dashboard_route import (
    RASTER_META,
    _create,
    _spec_with_pinned_chart,
    _spec_with_pinned_raster_map,
)

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"


class _Reply:
    """A sandbox answer, as ``requests`` hands one to the backend: JSON, or
    the bytes and headers of a raster."""

    status_code = 200
    ok = True

    def __init__(self, body=None, *, content=b"", headers=None):
        self._body = body
        self.content = json.dumps(body).encode("utf-8") if body is not None else content
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("no JSON body")
        return self._body

    def iter_content(self, chunk_size=1):
        yield self.content

    def raise_for_status(self):
        pass

    def close(self):
        pass


def _heard(monkeypatch, answer) -> list:
    """``(path, account)`` of each read the backend asks the sandbox for, in
    order, each answered by *answer* of its path."""
    from utk_curio.backend.app.execution import sandbox_client

    heard = []

    def get(url, timeout=None, **kwargs):
        path = urlsplit(url).path
        heard.append((path, (kwargs.get("headers") or {}).get(ACCOUNT_HEADER)))
        return answer(path)

    monkeypatch.setattr(sandbox_client._sandbox_session, "get", get)
    return heard


def _loaded(spec, outputs):
    """``load_shared_project`` of the dataflow *spec* with its saved *outputs*."""
    return lambda project_id, **kwargs: {
        "project": type("D", (), {"name": "Dashboard"})(),
        "spec": spec,
        "outputs": outputs,
    }


def test_a_dashboards_saved_output_and_its_maps_raster_are_read_for_the_dataflows_owner(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """The page is asked for with no sign-in, as a viewer's is."""
    owner, token = user_and_token
    pid = _create(client, token, spec=_spec_with_pinned_raster_map())
    monkeypatch.setattr(services, "load_shared_project", _loaded(
        _spec_with_pinned_raster_map(), [{"node_id": "py", "filename": "r_output", "data_type": "raster"}],
    ))
    heard = _heard(monkeypatch, lambda path: (
        _Reply(content=b"II*\x00", headers={"X-Curio-Raster": json.dumps(RASTER_META)}) if path == "/raster"
        else _Reply({"dataType": "raster", "data": "/srv/curio/data/r.tif"})
    ))

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert heard == [("/get", str(owner.id)), ("/raster", str(owner.id))]


def test_a_dashboards_media_links_read_the_tiles_rows_for_the_dataflows_owner(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """The rows a pinned tile shows, which the links are made from, are read
    for the owner when a viewer with no account asks for links."""
    owner, token = user_and_token
    pid = _create(client, token)
    monkeypatch.setattr(services, "load_shared_project", _loaded(
        _spec_with_pinned_chart(), [{"node_id": "py", "filename": "py.parquet", "data_type": "dataframe"}],
    ))
    heard = _heard(monkeypatch, lambda path: _Reply({"dataType": "dataframe", "data": {"a": [1]}}))

    res = client.post(
        f"/api/projects/{pid}/dashboard/media", data=json.dumps({"fileName": "py.parquet", "files": []}),
        headers={"Content-Type": "application/json"},
    )

    assert res.status_code == 200, res.get_data(as_text=True)
    assert heard == [("/get", str(owner.id))]


#: A notebook of one chart cell, which the import turns into a Vega-Lite node.
CELLS = ["import altair as alt", 'chart = alt.Chart(df).mark_bar().encode(x="city:N", y="population:Q")']
SPEC = {"mark": {"type": "bar"}, "encoding": {"x": {"field": "city", "type": "nominal"}}}


def test_a_notebooks_chart_specs_are_read_back_for_the_account_that_imports_it(client, user_and_token, monkeypatch):
    from utk_curio.backend.app.execution import sandbox_client

    user, token = user_and_token
    monkeypatch.setattr(
        sandbox_client._sandbox_session, "post",
        lambda url, timeout=None, **kwargs: _Reply({"stdout": [], "stderr": "", "output": {"path": "art-7", "dataType": "dict"}}),
    )
    heard = _heard(monkeypatch, lambda path: _Reply({"data": {"specs": [SPEC]}, "dataType": "dict"}))

    resp = client.post("/api/analyzeNotebook", json={"cells": CELLS}, headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert [cell["altair_spec"] for cell in resp.get_json()["analysis"]] == [None, SPEC]
    assert heard == [("/get", str(user.id))]
