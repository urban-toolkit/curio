"""The picture an agent sees of a raster a node returned
(``api/routes.raster_picture``): drawn by the sandbox's ``/raster-picture``
in a read's process and never decoded in this one, which reads of it only
its length, as it comes, its first bytes and its JPEG header
(``media.jpeg_size``), and which passes on the sandbox's refusals with their
status, their words and what the sandbox says of the raster.

The sandbox is a stand-in behind ``routes.sandbox_request``, but in the
tests that take ``sandbox_store``, where the sandbox's own route answers in
this process from a store of the test's own."""

from __future__ import annotations

import io
import json

import pytest
import requests

#: An agent's bounds (``agents/domain/pictures.py``).
PICTURE_SIDE, PICTURE_BYTES = 1600, 1 << 20

#: The most cells and the longest side of a raster drawn, as its caller
#: names them.
RASTER_BOUNDS = {"max_cells": 100_000, "max_side": 4096}


def _a_jpeg(size) -> bytes:
    from PIL import Image

    made = io.BytesIO()
    Image.new("RGB", size, (30, 200, 30)).save(made, "JPEG")
    return made.getvalue()


class _Answer:
    """The sandbox's streamed answer as ``requests`` gives it: its status,
    its headers and its body's parts, each one chunk as it comes. It counts
    the parts read and says whether it was closed; one that *breaks* raises
    ``requests``' error for a stream cut short after its parts."""

    def __init__(self, status=200, headers=None, parts=(), breaks=False):
        self.status_code = status
        self.headers = requests.structures.CaseInsensitiveDict(headers or {})
        self._parts = list(parts)
        self._breaks = breaks
        self.parts_read = 0
        self.closed = False

    @property
    def ok(self):
        return self.status_code < 400

    def iter_content(self, chunk_size=1):
        for part in self._parts:
            self.parts_read += 1
            yield part
        if self._breaks:
            raise requests.exceptions.ChunkedEncodingError("Connection broken")

    def json(self):
        return json.loads(b"".join(self.iter_content()))

    def close(self):
        self.closed = True


def _asked(monkeypatch, answer) -> list:
    """Each request this process sends the sandbox from now on: answered
    with *answer*, or raising it when it is an error."""
    from utk_curio.backend.app.api import routes

    asked = []

    def sandbox_request(method, path, **kwargs):
        asked.append({"method": method, "path": path, **kwargs})
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(routes, "sandbox_request", sandbox_request)
    return asked


def _drawn(art_id="art-1", session="session-1", **options):
    """The picture an agent sees of the raster *art_id* made under
    *session*, for the account ``7``, who reads the files of ``8``, at an
    agent's bounds."""
    from utk_curio.backend.app.api import routes

    return routes.raster_picture(
        art_id, session, account="7", owners=("8",), **{**RASTER_BOUNDS, **options},
        picture_side=PICTURE_SIDE, picture_bytes=PICTURE_BYTES,
    )


def test_a_rasters_picture_is_asked_for_its_account_and_comes_with_what_the_sandbox_says_of_the_raster(monkeypatch):
    """The picture is asked of ``/raster-picture`` for the raster and its
    part, under the session that made it, with its caller's bounds, for the
    account that reads it, and comes back whole with the raster's
    description; the answer is closed."""
    meta = {"width": 2000, "height": 10, "crs": "EPSG:32616"}
    jpeg = _a_jpeg((1600, 8))
    answer = _Answer(headers={"X-Curio-Raster": json.dumps(meta)}, parts=[jpeg[:100], jpeg[100:]])
    asked = _asked(monkeypatch, answer)

    picture, described = _drawn(part=1)

    assert (picture, described) == (jpeg, meta)
    assert [(call["method"], call["path"]) for call in asked] == [("get", "/raster-picture")]
    assert asked[0]["params"] == {
        "fileName": "art-1", "sessionId": "session-1", "maxCells": 100_000, "maxSide": 4096, "part": 1,
    }
    assert (asked[0]["account"], tuple(asked[0]["owners"]), asked[0]["stream"]) == ("7", ("8",), True)
    assert answer.closed

    # A closer look names the part of the raster to draw.
    asked = _asked(monkeypatch, _Answer(parts=[jpeg]))
    assert _drawn(area=(0.5, 0, 1, 0.25)) == (jpeg, None)
    assert asked[0]["params"]["area"] == "0.5,0,1,0.25"


def test_a_picture_longer_than_its_bound_by_its_answers_length_is_refused_before_any_of_it_is_read(monkeypatch):
    """A picture whose answer gives a length past the agent's bound is
    refused, in words that say so, and none of it is read."""
    from utk_curio.backend.app.api.routes import PictureNotDrawn

    answer = _Answer(headers={"Content-Length": str(PICTURE_BYTES + 1)}, parts=[_a_jpeg((8, 8))])
    _asked(monkeypatch, answer)

    with pytest.raises(PictureNotDrawn) as refused:
        _drawn()

    assert refused.value.status == 415 and f"larger than {PICTURE_BYTES} bytes" in str(refused.value), refused.value
    assert (answer.parts_read, answer.closed) == (0, True)


def test_a_picture_that_grows_past_its_bound_as_it_comes_is_refused_and_no_more_of_it_is_read(monkeypatch):
    """A picture whose answer gives no length is read a part at a time, and
    refused as soon as it passes the agent's bound: the rest of it is never
    read."""
    from utk_curio.backend.app.api.routes import PictureNotDrawn

    half = PICTURE_BYTES // 2 + 1
    answer = _Answer(parts=[b"\xff\xd8\xff" + bytes(half), bytes(half), b"the rest"])
    _asked(monkeypatch, answer)

    with pytest.raises(PictureNotDrawn) as refused:
        _drawn()

    assert refused.value.status == 415 and f"larger than {PICTURE_BYTES} bytes" in str(refused.value), refused.value
    assert (answer.parts_read, answer.closed) == (2, True)


@pytest.mark.parametrize("drawn", [
    b"\x89PNG\r\n\x1a\n" + bytes(32), _a_jpeg((2000, 8)), _a_jpeg((8, 1601)), b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes(8),
], ids=["a-png", "too-wide", "too-tall", "no-frame-header"])
def test_a_picture_that_is_no_jpeg_within_its_side_is_refused_by_its_header_and_never_decoded(monkeypatch, drawn):
    """A picture that is no JPEG, has no frame header, or whose header gives
    more pixels on a side than the agent's bound is refused, read from its
    first bytes and its header: nothing decodes it here."""
    from PIL import Image

    from utk_curio.backend.app.api.routes import PictureNotDrawn

    decoded = []
    real_open = Image.open
    monkeypatch.setattr(Image, "open", lambda *args, **kwargs: decoded.append(args) or real_open(*args, **kwargs))
    answer = _Answer(parts=[drawn])
    _asked(monkeypatch, answer)

    with pytest.raises(PictureNotDrawn) as refused:
        _drawn()

    assert refused.value.status == 415, refused.value
    assert f"at most {PICTURE_SIDE} pixels on a side" in str(refused.value), refused.value
    assert decoded == [] and answer.closed


@pytest.mark.parametrize("status, body, words, meta", [
    (413, json.dumps({
        "error": "too-large", "message": "the raster is 2000 by 10 cells", "meta": {"width": 2000, "height": 10},
        "fileName": "art-1",
    }).encode(), "the raster is 2000 by 10 cells", {"width": 2000, "height": 10}),
    (404, json.dumps({"error": "not-found", "message": "no raster artifact art-1"}).encode(),
     "no raster artifact art-1", None),
    (500, b"<html>an error page</html>", "the raster's picture was not drawn: HTTP 500", None),
], ids=["too-large", "not-there", "no-words"])
def test_a_refusal_comes_back_with_its_status_its_words_and_what_the_sandbox_says_of_the_raster(
    monkeypatch, status, body, words, meta,
):
    """A refusal of the sandbox's comes back with its status, its words and,
    for a raster past its caller's bounds, what the sandbox says of it; one
    with no words of its own says its status."""
    from utk_curio.backend.app.api.routes import PictureNotDrawn

    answer = _Answer(status=status, parts=[body])
    _asked(monkeypatch, answer)

    with pytest.raises(PictureNotDrawn) as refused:
        _drawn()

    assert (refused.value.status, str(refused.value), refused.value.meta) == (status, words, meta)
    assert answer.closed


@pytest.mark.parametrize("how", ["not-asked", "broken-off"])
def test_a_picture_the_sandbox_could_not_be_asked_for_or_whose_answer_broke_off_cannot_be_drawn_now(monkeypatch, how):
    """A sandbox that could not be asked, or whose answer broke off, is a
    picture that cannot be drawn now, 503, in words that say so."""
    from utk_curio.backend.app.api.routes import PictureNotDrawn
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    if how == "not-asked":
        answer = SandboxTransportError({"error": "sandbox_unreachable", "message": "The sandbox did not answer."}, 502)
    else:
        answer = _Answer(parts=[b"\xff\xd8\xff"], breaks=True)
    _asked(monkeypatch, answer)

    with pytest.raises(PictureNotDrawn) as refused:
        _drawn()

    assert refused.value.status == 503 and "cannot be drawn now" in str(refused.value), refused.value
    assert how == "not-asked" or answer.closed


# -- the sandbox's own route, in this process ----------------------------------


@pytest.fixture()
def sandbox_store(tmp_path, monkeypatch):
    """A sandbox store of the test's own, in *tmp_path*, whose reads are made
    in this process, and ``routes.sandbox_request`` answered by the
    sandbox's own routes here, the session it names sent in its header, as
    the sandbox's client sends it: the paths asked, in order."""
    from utk_curio.backend.app.api import routes
    from utk_curio.backend.app.execution import sandbox_auth
    from utk_curio.common.kept_sessions import SESSION_HEADER
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setattr(api, "_isolation_state", False)
    (tmp_path / "data").mkdir()
    asked = []

    def sandbox_request(method, path, *, params=None, **_kwargs):
        asked.append(path)
        params = dict(params or {})
        session = params.pop("sessionId", None)
        response = api.app.test_client().open(
            path, method=method.upper(), query_string=params,
            headers=sandbox_auth.sandbox_headers({SESSION_HEADER: session} if session else {}),
        )
        try:
            answered = requests.models.Response()
            answered.status_code = response.status_code
            answered.headers.update(dict(response.headers))
            answered._content = response.get_data()
            answered._content_consumed = True
            answered.url = path
        finally:
            response.close()
        return answered

    monkeypatch.setattr(routes, "sandbox_request", sandbox_request)
    release_connection()
    init_db()
    yield asked
    release_connection()


def _stored_raster(tmp_path, session, size=(2000, 10)) -> str:
    """A raster a node returned, *size* cells in EPSG:32616, stored under
    *session*: its artifact's id."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    width, height = size
    path = tmp_path / "cells.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=1, dtype="float32",
        crs="EPSG:32616", transform=from_origin(447000.0, 4641000.0, 1.0, 1.0),
    ) as target:
        target.write(np.arange(width * height, dtype="float32").reshape(1, height, width))
    with rasterio.open(path) as dataset:
        return save_to_duckdb(dataset, "python-node", session_id=session)


def test_the_sandboxs_route_draws_a_rasters_picture_this_process_takes(sandbox_store, tmp_path):
    """The sandbox's own ``/raster-picture`` draws the raster's picture, a
    JPEG this process takes at an agent's bounds, 1,600 pixels on its longer
    side, with what the sandbox says of the raster."""
    from utk_curio.backend.app.discovery.application.media import jpeg_size

    art_id = _stored_raster(tmp_path, "owner")

    picture, described = _drawn(art_id, "owner")

    assert sandbox_store == ["/raster-picture"]
    assert jpeg_size(picture) == (1600, 8)
    assert (described["width"], described["height"], described["crs"]) == (2000, 10, "EPSG:32616"), described


def test_the_sandboxs_refusal_of_a_raster_past_its_callers_bounds_comes_back_with_its_description(
    sandbox_store, tmp_path,
):
    """A raster of more cells than its caller's bound is refused by the
    sandbox's own route, 413, and the refusal comes back with what the
    sandbox says of the raster; nothing is drawn."""
    from utk_curio.backend.app.api.routes import PictureNotDrawn

    art_id = _stored_raster(tmp_path, "owner")

    with pytest.raises(PictureNotDrawn) as refused:
        _drawn(art_id, "owner", max_cells=19_999)

    assert refused.value.status == 413, refused.value
    assert (refused.value.meta["width"], refused.value.meta["height"]) == (2000, 10), refused.value.meta
