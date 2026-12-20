"""With isolation on, a collection's files are read by the sandbox: the
picture a thumbnail shows is drawn by its read ``media.thumbnail``, and what
the files say of themselves is read by its read ``collection.probe``, each in
a process of its own there. A collection's block names each coordinate
system by the label that read gave, and the backend builds none.

The sandbox here is this process's (``_support/sandbox_reads.py``): its
``/read`` is answered by the sandbox's own route, with the sandbox's
isolation off, as a sandbox whose zygote this process does not see. Where
the sandbox cannot be asked, nothing is drawn or described, and no file is
opened here instead.
"""

from __future__ import annotations

import contextlib
import io
import os
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from utk_curio.backend.tests._support import folder_links, sandbox_reads
from utk_curio.backend.tests.test_discovery.conftest import a_storage_manifest, write_files, write_source

REPO = Path(__file__).resolve().parents[4]
STORAGE = REPO / "docs" / "examples" / "data" / "storage"
SOURCE = "source.example.folder@1"

#: The account whose media folder holds the cached files.
KEY = "7"

#: The colour of the picture the tests draw.
GREEN = (30, 200, 30)

#: A collection's file of each kind a thumbnail is drawn of: the resource's
#: kind, and the example storage's file.
DRAWN = {
    "an-image": ("images", "survey/2024/IMG_0001.jpg"),
    "a-raster": ("rasters", "orthos/2024/tile_0001.tif"),
    "a-video": ("videos", "survey/2025/clip_01.mp4"),
    "a-recording": ("audio", "noise/sensor_01/20240501_060000.wav"),
}


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _fresh():
    from utk_curio.backend.app.discovery.application import media, scan

    scan.listings.reset()
    media.index_cache._rows.clear()
    yield
    scan.listings.reset()


def _added(client, auth, resource_id):
    """The dataset the add of the source's resource *resource_id* made."""
    res = client.post(
        f"/api/discovery/sources/{SOURCE}/resources/{quote(resource_id, safe='')}/acquire",
        headers=auth, json={},
    )
    assert res.status_code == 202, res.get_data(as_text=True)
    job_id = res.get_json()["jobId"]
    deadline = time.time() + 30
    while time.time() < deadline:
        job = client.get(f"/api/discovery/jobs/{job_id}", headers=auth).get_json()
        if job["status"] in ("completed", "failed", "refused", "cancelled"):
            assert job["status"] == "completed", job.get("error")
            return job["dataset"]
        time.sleep(0.02)
    raise AssertionError("the add never finished")


def _a_collection(client, auth, discovery_dir, folder, kind, files):
    """A folder source's collection of *files*, ``{relpath: bytes}``, of the
    resource kind *kind*, added: the dataset and the row of its first file."""
    import pandas as pd

    root = write_files(folder, files)
    write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
        {"id": "files", "name": "Files", "kind": kind, "path": "files/*"},
    ]))
    dataset = _added(client, auth, "files")
    return dataset, pd.read_parquet(dataset["path"]).iloc[0]


def _a_picture() -> bytes:
    """A PNG of one colour, :data:`GREEN`."""
    from PIL import Image

    made = io.BytesIO()
    Image.new("RGB", (64, 48), GREEN).save(made, "PNG")
    return made.getvalue()


def _thumbnail(client, auth, dataset, row):
    return client.get(f"/api/datasets/{dataset['id']}/media/{row['file_id']}?variant=thumb", headers=auth)


def _decoders_opened(monkeypatch) -> list:
    """Each opening of an image by Pillow, of a video or a recording by
    PyAV and of a raster by rasterio from now on, in this process, in order;
    each is still made."""
    import av
    import rasterio
    from PIL import Image

    opened = []

    def noted(name, real):
        def opening(*args, **kwargs):
            opened.append(name)
            return real(*args, **kwargs)
        return opening

    monkeypatch.setattr(Image, "open", noted("an image", Image.open))
    monkeypatch.setattr(av, "open", noted("a video or a recording", av.open))
    monkeypatch.setattr(rasterio, "open", noted("a raster", rasterio.open))
    return opened


def _the_sandbox_cannot_be_asked(monkeypatch) -> None:
    """Every call of the sandbox fails as one that it does not answer."""
    from utk_curio.backend.app.execution import sandbox_client

    def unanswered(method, path, **kwargs):
        raise sandbox_client.SandboxTransportError(
            {"error": "sandbox-unreachable", "message": "the sandbox did not answer"}, 503,
        )

    monkeypatch.setattr(sandbox_client, "sandbox_request", unanswered)


def _refusals_break_off(monkeypatch) -> None:
    """Each refusal the sandbox's ``/read`` answers, a status other than
    200, as the stand-in a test put in place of the backend's client answers
    it (``sandbox_reads.answered_here``), breaks off after its first 8 bytes,
    as a stream cut short does: reading its words raises ``requests``' error
    for it, as for a body urllib3 reads cut short
    (``sandbox_reads.BROKEN_OFF``). Other answers are as they were."""
    import requests
    import urllib3

    from utk_curio.backend.app.execution import sandbox_client

    class CutShort(io.BytesIO):
        def stream(self, amt=None, decode_content=None):
            yield self.read(8)
            raise urllib3.exceptions.ProtocolError(sandbox_reads.BROKEN_OFF)

    answered = sandbox_client.sandbox_request

    def answer(method, path, **kwargs):
        response = answered(method, path, **kwargs)
        if path != "/read" or response.status_code == 200:
            return response
        broken = requests.models.Response()
        broken.status_code, broken.headers, broken.url = response.status_code, response.headers, response.url
        broken.raw = CutShort(response.content)
        return broken

    monkeypatch.setattr(sandbox_client, "sandbox_request", answer)


#: How a read the sandbox makes with its isolation on cannot be made now:
#: its folder is not made, the zygote refuses to start its process, its
#: process cannot be confined, which ends it with status 3 before it reads,
#: or, out of open files, the file it takes open is not opened, nor the
#: manifest its process left once it ended as it should.
NOT_NOW = ("no-folder", "no-process", "not-confined", "no-descriptor", "no-descriptor-for-the-result")

#: How, out of open files, the picture a thumbnail's read drew is not
#: opened: to be sent, or with isolation off to be copied here; the file
#: this process copies it into; or that copy, read back to be kept.
PICTURE_NOT_OPENED = ("no-descriptor-for-the-picture", "no-descriptor-for-its-copy", "no-descriptor-to-read-it-back")


def _reads_not_made_now(patched, tmp_path, how) -> None:
    """The sandbox makes its reads with its isolation on, and none can be
    made now, as *how* names it (:data:`NOT_NOW`, or for a thumbnail
    :data:`PICTURE_NOT_OPENED`); *patched* is the monkeypatch that takes
    this back. Its ``/read`` is answered in this process
    (``sandbox_reads.answered_here``). With this process's isolation off,
    a read it makes itself cannot be made now the same way: its folder not
    made, or its file, the picture it drew or the copy of that picture not
    opened."""
    import errno

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor

    config = runner.IsolationConfig(
        socket_path=str(tmp_path / "zygote.sock"), limits=dict(supervisor.DEFAULT_LIMITS), wall_timeout=30,
    )

    def no_folder(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    def no_process(_client, _request, **_kwargs):
        raise supervisor.IsolatedExecutionError("zygote refused: fork failed: [Errno 11] Try again")

    def not_confined(_client, _request, **_kwargs):
        return 3, None, False

    patched.setattr(api, "_read_isolation", lambda: config)
    if how == "no-folder":
        patched.setattr(supervisor, "make_scratch_dir", no_folder)
    elif how == "no-descriptor":
        _held_files_not_opened_now(patched)
    elif how == "no-descriptor-for-the-result":
        _results_not_opened_now(patched)
    elif how in PICTURE_NOT_OPENED:
        _the_picture_not_opened(patched, how, errno.EMFILE)
    else:
        patched.setattr(supervisor.ZygoteClient, "run", no_process if how == "no-process" else not_confined)


def _held_files_not_opened_now(patched) -> None:
    """Each file a read takes open (``reads.open_held``) meets the error of
    a process out of open files, ``EMFILE``, as the folder it is opened
    below is opened (``exec_folders.open_base``); every other opening of a
    folder is made as it was. *patched* takes this back."""
    import errno
    import threading

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import exec_folders

    taking_open = threading.local()
    real_open_held, real_open_base = reads.open_held, exec_folders.open_base

    def open_held(path, beneath, *, account=None):
        taking_open.now = True
        try:
            return real_open_held(path, beneath, account=account)
        finally:
            taking_open.now = False

    def open_base(*args, **kwargs):
        if getattr(taking_open, "now", False):
            raise OSError(errno.EMFILE, "Too many open files")
        return real_open_base(*args, **kwargs)

    patched.setattr(reads, "open_held", open_held)
    patched.setattr(exec_folders, "open_base", open_base)


def _results_not_opened_now(patched) -> None:
    """Each read's process ends as it should, leaving its manifest in its
    folder, and the open of that manifest meets the error of a process out
    of open files, ``EMFILE``; every other file is opened as it was.
    *patched* takes this back."""
    import errno
    import json

    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.isolation.child import RESULT_FILENAME
    from utk_curio.sandbox.util import output_files

    real_open_regular_file = output_files.open_regular_file

    def a_result_left(_client, request, **_kwargs):
        with open(os.path.join(request["scratch_dir"], RESULT_FILENAME), "w", encoding="utf-8") as manifest:
            json.dump({"ok": True, "json": {}, "files": []}, manifest)
        return 0, None, False

    def open_regular_file(path, *args, **kwargs):
        if os.path.basename(os.fspath(path)) == RESULT_FILENAME:
            raise OSError(errno.EMFILE, "Too many open files")
        return real_open_regular_file(path, *args, **kwargs)

    patched.setattr(supervisor.ZygoteClient, "run", a_result_left)
    patched.setattr(output_files, "open_regular_file", open_regular_file)


#: The name of the copy the backend keeps of the picture a thumbnail's read
#: drew, in a read inbox folder of its own (``media._draw``).
KEPT_PICTURE = "thumbnail.jpg"


def _the_picture_not_opened(patched, how, number) -> None:
    """A thumbnail's read draws its picture, a JPEG: with isolation on, its
    process ends as it should, leaving in its folder that picture and its
    manifest, which names it; with isolation off, the read here draws it.
    Then, as *how* names it (:data:`PICTURE_NOT_OPENED`), the open of that
    picture, to send it or to copy it here, the open of the file this
    process copies it into (``reads.read``'s *into*), or the read of that
    copy back meets the error *number*; every other file is opened as it
    was. *patched* takes this back."""
    import builtins
    import json

    from PIL import Image

    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.isolation.child import RESULT_FILENAME
    from utk_curio.sandbox.reads import media
    from utk_curio.sandbox.util import output_files

    drawn = io.BytesIO()
    Image.new("RGB", (8, 8), GREEN).save(drawn, "JPEG")
    picture = drawn.getvalue()

    def a_picture_left(_client, request, **_kwargs):
        folder = request["scratch_dir"]
        with open(os.path.join(folder, media.THUMBNAIL_FILE), "wb") as made:
            made.write(picture)
        with open(os.path.join(folder, RESULT_FILENAME), "w", encoding="utf-8") as manifest:
            json.dump({"ok": True, "json": {}, "files": [
                {"name": media.THUMBNAIL_FILE, "size": len(picture), "media_type": "image/jpeg"},
            ]}, manifest)
        return 0, None, False

    patched.setattr(supervisor.ZygoteClient, "run", a_picture_left)
    if how == "no-descriptor-for-the-picture":
        real_open_regular_file = output_files.open_regular_file

        def open_regular_file(path, *args, **kwargs):
            if os.path.basename(os.fspath(path)) == media.THUMBNAIL_FILE:
                raise OSError(number, os.strerror(number))
            return real_open_regular_file(path, *args, **kwargs)

        patched.setattr(output_files, "open_regular_file", open_regular_file)
    elif how == "no-descriptor-for-its-copy":
        def opened(path, *args, **kwargs):
            if os.path.basename(os.fspath(path)) == KEPT_PICTURE:
                raise OSError(number, os.strerror(number))
            return builtins.open(path, *args, **kwargs)

        # The module's own name is looked up before the builtin.
        patched.setattr(backend_reads, "open", opened, raising=False)
    else:
        real_read_bytes = Path.read_bytes

        def read_bytes(self):
            if self.name == KEPT_PICTURE and self.parent.parent.name == "read-inbox":
                raise OSError(number, os.strerror(number))
            return real_read_bytes(self)

        patched.setattr(Path, "read_bytes", read_bytes)


def _its_copy_not_written(patched, number) -> None:
    """The copy this process keeps of the picture a thumbnail's read drew
    (``reads.read``'s *into*, :data:`KEPT_PICTURE`) is opened, and each
    write of it meets the error *number*; every other file is opened as it
    was. *patched* takes this back."""
    import builtins

    from utk_curio.backend.app import reads as backend_reads

    class Unwritten(io.BytesIO):
        def write(self, _data):
            raise OSError(number, os.strerror(number))

    def opened(path, *args, **kwargs):
        if os.path.basename(os.fspath(path)) == KEPT_PICTURE:
            return Unwritten()
        return builtins.open(path, *args, **kwargs)

    # The module's own name is looked up before the builtin.
    patched.setattr(backend_reads, "open", opened, raising=False)


# ── thumbnails ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("drawn", sorted(DRAWN))
def test_a_thumbnail_is_drawn_by_the_sandbox(client, auth, app, discovery_dir, tmp_path, monkeypatch, drawn):
    """With isolation on, the thumbnail of a collection's image, raster,
    video or recording is drawn by the sandbox's read ``media.thumbnail``,
    one read for the one picture, and served as the JPEG that read drew."""
    from PIL import Image

    kind, relpath = DRAWN[drawn]
    name = "files/" + relpath.rsplit("/", 1)[-1]
    dataset, row = _a_collection(client, auth, discovery_dir, tmp_path / "f", kind, {
        name: (STORAGE / relpath).read_bytes(),
    })
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)

    res = _thumbnail(client, auth, dataset, row)

    assert (res.status_code, res.mimetype) == (200, "image/jpeg"), res.data[:300]
    assert asked == ["media.thumbnail"], f"the reads the sandbox was asked for: {asked}"
    with Image.open(io.BytesIO(res.data)) as picture:
        assert picture.format == "JPEG" and max(picture.size) <= 384, (picture.format, picture.size)


def test_a_thumbnail_is_the_picture_of_the_file_itself(client, auth, app, discovery_dir, tmp_path, monkeypatch):
    """The JPEG a thumbnail serves with isolation on is the picture the
    sandbox's read drew of the file: a green picture's thumbnail is green."""
    from PIL import Image

    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 200, res.data[:300]
    assert asked == ["media.thumbnail"], f"the reads the sandbox was asked for: {asked}"
    with Image.open(io.BytesIO(res.data)) as picture:
        red, green, _blue = picture.convert("RGB").getpixel((picture.width // 2, picture.height // 2))
    assert green > red, "the thumbnail is not the picture of the file"


def test_a_thumbnail_the_sandbox_cannot_draw_now_is_not_drawn_here(
    client, auth, app, discovery_dir, tmp_path, monkeypatch,
):
    """With isolation on and a sandbox that cannot be asked, a thumbnail
    answers 503, and the file is not opened here instead."""
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    opened = _decoders_opened(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    _the_sandbox_cannot_be_asked(monkeypatch)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    assert opened == [], f"opened here: {opened}"


def test_a_thumbnail_whose_picture_breaks_off_on_its_way_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch,
):
    """With isolation on, a thumbnail whose picture, drawn by the sandbox's
    read, breaks off on its way to the backend, as a stream cut short does,
    answers 503, as one the sandbox cannot be asked for, and not 415: it can
    be drawn later."""
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)
    sandbox_reads.files_sent_break_off(monkeypatch)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    assert "cannot be drawn now: the sandbox did not answer" in res.get_json()["error"], res.data[:300]
    assert asked == ["media.thumbnail"], f"the reads the sandbox was asked for: {asked}"


def test_a_thumbnail_whose_refusal_breaks_off_on_its_way_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch,
):
    """With isolation on, a thumbnail whose read the sandbox cannot make
    now, its folder not made, and whose refusal then breaks off on its way
    to the backend, as a stream cut short does, answers 503, as one the
    sandbox cannot be asked for, and not 415: it can be drawn later."""
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)
    _reads_not_made_now(monkeypatch, tmp_path, "no-folder")
    _refusals_break_off(monkeypatch)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    assert "cannot be drawn now: the sandbox did not answer" in res.get_json()["error"], res.data[:300]
    assert asked == ["media.thumbnail"], f"the reads the sandbox was asked for: {asked}"


@pytest.mark.parametrize("isolation", ["on", "off"])
def test_a_thumbnail_whose_read_is_stopped_over_its_budget_is_not_asked_for_again(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, isolation,
):
    """A thumbnail whose read is stopped over its memory budget answers 415
    in the read's words, with isolation on as with it off, and not 503, the
    answer of a thumbnail that cannot be drawn now: asking again would be
    stopped again."""
    from utk_curio.sandbox import reads

    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    words = "This read used more than its memory budget of 1024 MB, so it was stopped."
    real = reads.read

    def read(kind, inputs, options=None, **kwargs):
        if kind == "media.thumbnail":
            raise reads.ReadStopped(words)
        return real(kind, inputs, options, **kwargs)

    monkeypatch.setattr(reads, "read", read)
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 415, res.data[:300]
    assert words in res.get_data(as_text=True), res.data[:300]


@pytest.mark.parametrize("isolation", ["on", "off"])
def test_a_thumbnail_whose_read_ends_without_a_result_is_not_asked_for_again(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, isolation,
):
    """A thumbnail whose read ended without a result answers 415 in the
    read's words, with isolation on as with it off, and not 503: the read
    was made, and asking again would end the same way."""
    from utk_curio.sandbox import reads

    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    words = ENDED["failed"][1]
    real = reads.read

    def read(kind, inputs, options=None, **kwargs):
        if kind == "media.thumbnail":
            raise reads.ReadFailed(words)
        return real(kind, inputs, options, **kwargs)

    monkeypatch.setattr(reads, "read", read)
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 415, res.data[:300]
    assert words in res.get_data(as_text=True), res.data[:300]


@pytest.mark.parametrize("how", (*NOT_NOW, *PICTURE_NOT_OPENED))
def test_a_thumbnail_whose_read_cannot_be_made_now_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, how,
):
    """With isolation on, a thumbnail whose read the sandbox cannot make
    now, its folder or its process not made, its process not confined, or,
    out of open files, its file or its result not opened, or the picture it
    drew not opened to be sent, nor the copy this process keeps of it to be
    written or read back, answers 503, as one the sandbox cannot be asked
    for: it can be drawn later."""
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)
    _reads_not_made_now(monkeypatch, tmp_path, how)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    assert asked == ["media.thumbnail"], f"the reads the sandbox was asked for: {asked}"


@pytest.mark.parametrize("how", ("no-folder", "no-descriptor", *PICTURE_NOT_OPENED))
def test_a_thumbnail_whose_read_cannot_be_made_here_now_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, how,
):
    """With isolation off, a thumbnail whose read this process cannot make
    now, its folder not made, or, out of open files, its file or the
    picture it drew not opened, nor the copy it keeps of that picture to be
    written or read back, answers 503, as with isolation on: it can be
    drawn later."""
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    _reads_not_made_now(monkeypatch, tmp_path, how)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    assert "cannot be drawn now" in res.get_data(as_text=True), res.data[:300]


@pytest.mark.parametrize("how", ("no-descriptor-for-the-picture", "no-descriptor-to-read-it-back"))
def test_a_thumbnail_whose_picture_cannot_be_opened_for_a_reason_of_its_own_answers_415(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, how,
):
    """With isolation off, a thumbnail whose picture cannot be opened for a
    reason of its own, an input or output error, to be copied here or, once
    copied, to be read back, answers 415, as a picture that could not be
    drawn: only an open that cannot be made now answers 503. The copy itself
    is the server's own, and an ``OSError`` of its making, whatever its
    number, answers 503
    (``test_a_thumbnail_whose_copy_of_its_picture_cannot_be_made_here_answers_503``)."""
    import errno

    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    _the_picture_not_opened(monkeypatch, how, errno.EIO)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 415, res.data[:300]
    assert os.strerror(errno.EIO) in res.get_data(as_text=True), res.data[:300]


@pytest.mark.parametrize("isolation", ["on", "off"])
def test_a_thumbnail_whose_read_drew_a_picture_past_its_limit_is_refused_before_it_is_read(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, isolation,
):
    """A thumbnail whose read drew a picture larger than a thumbnail's limit
    answers 415, in words that say so, with isolation on as with it off: the
    length of the copy this process keeps of it is checked first, and that
    copy is never read back."""
    import builtins

    from utk_curio.backend.app.discovery.application import media as drawn_here
    from utk_curio.sandbox.reads import media as sandbox_media

    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    limit = 4096
    monkeypatch.setattr(drawn_here, "MAX_THUMBNAIL_BYTES", limit, raising=False)

    def drawn_past_the_limit(_kind, _source, path):
        with open(path, "wb") as made:
            made.write(drawn_here.JPEG_START + bytes(limit))

    monkeypatch.setattr(sandbox_media, "write_thumbnail", drawn_past_the_limit)
    read_back = []
    real_read_bytes, real_path_open = Path.read_bytes, Path.open

    def the_kept_copy(file) -> bool:
        if not isinstance(file, (str, os.PathLike)):
            return False
        path = Path(file)
        return path.name == KEPT_PICTURE and path.parent.parent.name == "read-inbox"

    def read_bytes(self):
        if the_kept_copy(self):
            read_back.append("read_bytes")
        return real_read_bytes(self)

    def path_open(self, mode="r", *args, **kwargs):
        if the_kept_copy(self) and not any(flag in mode for flag in "wxa+"):
            read_back.append(f"Path.open({mode!r})")
        return real_path_open(self, mode, *args, **kwargs)

    def opened(file, mode="r", *args, **kwargs):
        if the_kept_copy(file) and not any(flag in mode for flag in "wxa+"):
            read_back.append(f"open({mode!r})")
        return builtins.open(file, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(Path, "open", path_open)
    # The module's own name is looked up before the builtin.
    monkeypatch.setattr(drawn_here, "open", opened, raising=False)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 415, res.data[:300]
    assert f"larger than {limit} bytes" in res.get_json()["error"], res.data[:300]
    assert read_back == [], "the picture drawn was read before its length was checked"


#: Where the copy this process keeps of the picture a thumbnail's read drew
#: (``reads.read``'s *into*) meets an error: its open, an input or output
#: error, or its write, out of room or an input or output error.
COPY_NOT_MADE = (("its-open", "EIO"), ("its-write", "ENOSPC"), ("its-write", "EIO"))


@pytest.mark.parametrize("isolation", ["on", "off"])
@pytest.mark.parametrize("where, error", COPY_NOT_MADE)
def test_a_thumbnail_whose_copy_of_its_picture_cannot_be_made_here_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, isolation, where, error,
):
    """A thumbnail whose read drew its picture, and whose copy of that
    picture this process keeps cannot be opened or written, an ``OSError``
    whatever its number, out of room or an input or output error, answers
    503 in words that say
    so, with isolation on as with it off: that copy is the server's own, and
    its failure says nothing of the file, which can be drawn later."""
    import errno

    number = getattr(errno, error)
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    if where == "its-open":
        _the_picture_not_opened(monkeypatch, "no-descriptor-for-its-copy", number)
    else:
        _its_copy_not_written(monkeypatch, number)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    words = res.get_json()["error"]
    assert "cannot be drawn now: What this read made could not be copied here" in words, words
    assert os.strerror(number) in words, words


def _a_derived_picture(client, auth, discovery_dir, folder, user) -> dict:
    """A green picture a run derived from a collection's picture, written in
    the run's own folder of *user*'s media folder (``curio_derived_file``):
    its row, whose ``thumbnail`` URL names it."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import make_collection_helpers

    dataset, row = _a_collection(client, auth, discovery_dir, folder, "images", {"files/green.png": _a_picture()})
    runs = media_dirs.derived_root(str(user.id), kept=media_dirs.kept_media_name("a run of the picture"))
    derived = make_collection_helpers(None, {}, str(runs))["curio_derived_file"](
        dataset["id"], row["file_id"], 0, "png", kind="image",
    )
    Path(derived["path"]).write_bytes(_a_picture())
    return derived


def _media_walks_meet(patched, number, *, after=0) -> None:
    """Each walk of the backend's to a file in a media folder
    (``media_dirs.media_folder``) after the first *after* meets the error
    *number* as it opens the folder it starts from
    (``exec_folders.open_base``); every other opening of a folder, the
    read's own among them, is made as it was. *patched* takes this back."""
    import threading

    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    walking = threading.local()
    walks = []
    real_media_folder, real_open_base = media_dirs.media_folder, exec_folders.open_base

    def media_folder(*args, **kwargs):
        walks.append(args)
        walking.now = len(walks) > after
        try:
            return real_media_folder(*args, **kwargs)
        finally:
            walking.now = False

    def open_base(*args, **kwargs):
        if getattr(walking, "now", False):
            raise OSError(number, os.strerror(number), os.fspath(args[0]))
        return real_open_base(*args, **kwargs)

    patched.setattr(media_dirs, "media_folder", media_folder)
    patched.setattr(exec_folders, "open_base", open_base)


#: The backend's walks to a picture a run derived, by how many walks come
#: before it: the walk that finds the file, then the thumbnail's own.
LOOK_UPS = {"its-look-up": 0, "the-thumbnails-look-up": 1}


@pytest.mark.parametrize("isolation", ["on", "off"])
@pytest.mark.parametrize("where", sorted(LOOK_UPS))
def test_a_thumbnail_whose_file_cannot_be_looked_up_now_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, isolation, where,
):
    """A thumbnail of a picture a run derived, whose look-up by descriptor
    in its media folder meets an open that cannot be made now, out of open
    files, as the walk that finds the file or the thumbnail's own walk to it
    opens its first folder, answers 503 in words that say it cannot be drawn
    now and name no folder, with isolation on as with it off: it can be
    drawn later."""
    import errno

    user, _token = user_and_token
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    derived = _a_derived_picture(client, auth, discovery_dir, tmp_path / "f", user)
    _media_walks_meet(monkeypatch, errno.EMFILE, after=LOOK_UPS[where])

    res = client.get(derived["thumbnail"], headers=auth)

    assert res.status_code == 503, res.data[:300]
    assert res.get_json() == {"error": f"This file cannot be drawn now: {os.strerror(errno.EMFILE)}"}


@pytest.mark.parametrize("error", ("EACCES",))
def test_a_thumbnail_whose_file_cannot_be_looked_up_for_a_reason_of_its_own_keeps_its_answer(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, error,
):
    """With isolation off, a thumbnail of a picture a run derived, whose
    look-up in its media folder meets an error that is not of an open that
    cannot be made now, a folder it may not open, keeps its answer, 500 in
    the error's words: only an open that cannot be made now answers 503,
    and an input or output error, in the words of the app's last handler
    (:func:`test_a_thumbnail_whose_look_up_meets_an_input_or_output_error_answers_503`)."""
    import errno

    user, _token = user_and_token
    number = getattr(errno, error)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    derived = _a_derived_picture(client, auth, discovery_dir, tmp_path / "f", user)
    _media_walks_meet(monkeypatch, number)

    res = client.get(derived["thumbnail"], headers=auth)

    assert res.status_code == 500, res.data[:300]
    assert os.strerror(number) in res.get_json()["error"], res.data[:300]


def test_a_thumbnail_whose_look_up_meets_an_input_or_output_error_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token,
):
    """With isolation off, a thumbnail of a picture a run derived, whose
    look-up in its media folder meets an input or output error, which no
    route answers in words of its own, answers 503 in the words of the
    app's last handler, which say Curio could not finish this now and why,
    naming no folder."""
    import errno

    user, _bearer = user_and_token
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    derived = _a_derived_picture(client, auth, discovery_dir, tmp_path / "f", user)
    _media_walks_meet(monkeypatch, errno.EIO)

    res = client.get(derived["thumbnail"], headers=auth)

    assert (res.status_code, res.get_json()) == (
        503, {"error": f"Curio could not finish this now: {os.strerror(errno.EIO)}."},
    ), res.data[:300]


#: The backend's walks to a picture a run derived, asked for itself, by how
#: many walks come before it: the walk that finds the file, then the open
#: that serves it (``media.original``).
OPENS = {"its-look-up": 0, "its-open": 1}


def _asked_for_itself(client, auth, derived, route):
    """The answer to a request for the file *derived* names itself, as
    *route* asks for it: ``its-original``, the file served; ``its-link``,
    a link to it, which opens it to check what it will serve."""
    if route == "its-original":
        return client.get(derived["image_url"], headers=auth)
    path, query = derived["image_url"].split("?", 1)
    return client.post(f"{path}/link?{query}", headers=auth)


@pytest.mark.parametrize("isolation", ["on", "off"])
@pytest.mark.parametrize("route", ["its-original", "its-link"])
@pytest.mark.parametrize("where", sorted(OPENS))
def test_a_file_whose_look_up_or_open_cannot_be_made_now_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, isolation, where, route,
):
    """A picture a run derived, asked for itself or for a link to it, whose
    look-up by descriptor in its media folder, or the open that serves it,
    meets an open that cannot be made now, out of open files, as its walk
    opens its first folder, answers 503 in words that say it cannot be
    opened now and name no folder, with isolation on as with it off: it can
    be served later."""
    import errno

    user, _token = user_and_token
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    derived = _a_derived_picture(client, auth, discovery_dir, tmp_path / "f", user)
    _media_walks_meet(monkeypatch, errno.EMFILE, after=OPENS[where])

    res = _asked_for_itself(client, auth, derived, route)

    assert res.status_code == 503, res.data[:300]
    assert res.get_json() == {"error": f"This file cannot be opened now: {os.strerror(errno.EMFILE)}"}


@pytest.mark.parametrize("route", ["its-original", "its-link"])
@pytest.mark.parametrize("error", ("EACCES",))
def test_a_file_whose_look_up_fails_for_a_reason_of_its_own_keeps_its_answer(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, error, route,
):
    """With isolation off, a picture a run derived, asked for itself or for
    a link to it, whose look-up in its media folder meets an error that is
    not of an open that cannot be made now, a folder it may not open, keeps
    its answer, 500 in the error's words: only an open that cannot be made
    now answers 503, and an input or output error, in the words of the
    app's last handler
    (:func:`test_a_file_whose_look_up_meets_an_input_or_output_error_answers_503`)."""
    import errno

    user, _token = user_and_token
    number = getattr(errno, error)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    derived = _a_derived_picture(client, auth, discovery_dir, tmp_path / "f", user)
    _media_walks_meet(monkeypatch, number)

    res = _asked_for_itself(client, auth, derived, route)

    assert res.status_code == 500, res.data[:300]
    assert os.strerror(number) in res.get_json()["error"], res.data[:300]


@pytest.mark.parametrize("route", ["its-original", "its-link"])
def test_a_file_whose_look_up_meets_an_input_or_output_error_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, route,
):
    """With isolation off, a picture a run derived, asked for itself or for
    a link to it, whose look-up in its media folder meets an input or
    output error, which no route answers in words of its own, answers 503
    in the words of the app's last handler, which say Curio could not
    finish this now and why, naming no folder."""
    import errno

    user, _bearer = user_and_token
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    derived = _a_derived_picture(client, auth, discovery_dir, tmp_path / "f", user)
    _media_walks_meet(monkeypatch, errno.EIO)

    res = _asked_for_itself(client, auth, derived, route)

    assert (res.status_code, res.get_json()) == (
        503, {"error": f"Curio could not finish this now: {os.strerror(errno.EIO)}."},
    ), res.data[:300]


def _the_reads_picture_not_written(patched, number) -> None:
    """The file a thumbnail's read writes the picture it drew into
    (``media.write_thumbnail``) meets the error *number*: ``EMFILE`` as it
    is opened, any other as it is written; every other file is opened as it
    was. *patched* takes this back."""
    import builtins
    import errno

    from utk_curio.sandbox.reads import media

    class Unwritten(io.BytesIO):
        def write(self, _data):
            raise OSError(number, os.strerror(number))

    def opened(path, *args, **kwargs):
        if os.path.basename(os.fspath(path)) != media.THUMBNAIL_FILE:
            return builtins.open(path, *args, **kwargs)
        if number == errno.EMFILE:
            raise OSError(number, os.strerror(number), os.fspath(path))
        return Unwritten()

    # The module's own name is looked up before the builtin.
    patched.setattr(media, "open", opened, raising=False)


@pytest.mark.parametrize("isolation", ["on", "off"])
@pytest.mark.parametrize("error", ("EMFILE", "ENOSPC", "EIO"))
def test_a_thumbnail_whose_read_cannot_write_its_picture_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, isolation, error,
):
    """A thumbnail whose read drew its picture and cannot open or write the
    file it writes it into, out of open files or room or an input or output
    error, answers 503 in words that say so, with isolation on as with it
    off: that file is the read's own, and the file drawn can be drawn
    later."""
    import errno

    number = getattr(errno, error)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        sandbox_reads.answered_here(monkeypatch)
    _the_reads_picture_not_written(monkeypatch, number)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    words = res.get_json()["error"]
    assert "cannot be drawn now: The picture this read drew could not be written now" in words, words
    assert os.strerror(number) in words, words


def test_a_thumbnail_of_a_file_that_is_no_picture_answers_415_whatever_its_write_would_meet(
    client, auth, app, discovery_dir, tmp_path, monkeypatch,
):
    """With isolation off, a thumbnail of a file whose bytes are no picture
    answers 415, saying it could not be drawn, though the file its read
    would write its picture into has no room: the drawing fails before the
    read writes anything, and that failure is the file's own."""
    import errno

    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/broken.png": b"not a picture"},
    )
    _the_reads_picture_not_written(monkeypatch, errno.ENOSPC)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 415, res.data[:300]
    assert "could not be drawn" in res.get_json()["error"], res.data[:300]


#: Where the folder and the file the backend keeps a thumbnail's picture in,
#: in its media cache, meet an error: the folder as it is made, out of room;
#: the file as it is made, out of open files or an input or output error, or
#: as it is written, out of room.
PICTURE_NOT_KEPT = (
    ("its-folder", "ENOSPC"), ("its-file-made", "EMFILE"), ("its-file-made", "EIO"), ("its-write", "ENOSPC"),
)


@pytest.mark.parametrize("where, error", PICTURE_NOT_KEPT)
def test_a_thumbnail_whose_picture_cannot_be_kept_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, where, error,
):
    """With isolation off, a thumbnail whose picture was drawn and whose
    folder or file in the backend's media cache cannot be made or written,
    an ``OSError`` whatever its number, answers 503 in words that say so
    and name no folder,
    and leaves no part of the picture there: that folder and that file are
    the server's own, and their failure says nothing of the file drawn,
    which can be drawn later."""
    import errno
    import tempfile

    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.tests._support import full_disk

    user, _token = user_and_token
    number = getattr(errno, error)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    cache = media_dirs.media_cache_dir(str(user.id), dataset["id"])
    if where == "its-folder":
        real_mkdir = Path.mkdir

        def mkdir(self, *args, **kwargs):
            if "media-cache" in self.parts:
                raise OSError(number, os.strerror(number), str(self))
            return real_mkdir(self, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", mkdir)
    elif where == "its-file-made":
        real_mkstemp = tempfile.mkstemp

        def mkstemp(*args, **kwargs):
            if os.path.realpath(os.fspath(kwargs.get("dir") or "")) == os.path.realpath(cache):
                raise OSError(number, os.strerror(number), os.fspath(kwargs["dir"]))
            return real_mkstemp(*args, **kwargs)

        monkeypatch.setattr(tempfile, "mkstemp", mkstemp)
    else:
        full_disk.NoRoom(monkeypatch).fill(cache)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    words = res.get_json()["error"]
    assert "cannot be drawn now: its picture could not be kept" in words, words
    assert os.strerror(number) in words and str(cache) not in words, words
    assert not list(cache.glob("*.part")), "a part of the picture was left in the media cache"


@pytest.mark.parametrize("error", ("EBUSY", "EACCES"))
def test_a_thumbnail_whose_older_picture_cannot_be_removed_answers_with_its_new_picture(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, user_and_token, caplog, error,
):
    """With isolation off, a thumbnail drawn of a file whose older picture,
    drawn before, is in the backend's media cache and cannot be removed once
    the new one is kept, here a file in use or one it may not remove,
    answers 200 with the new picture, which the cache keeps; the older
    picture stays, and the log says it could not be removed."""
    import errno
    import logging

    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    user, _token = user_and_token
    number = getattr(errno, error)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )
    cache = media_dirs.media_cache_dir(str(user.id), dataset["id"])
    older = cache / f"{row['file_id']}-thumb-0000000000.jpg"
    older.write_bytes(b"\xff\xd8\xff an older picture")
    real_unlink = Path.unlink

    def unlink(self, *args, **kwargs):
        if self.parent == cache and self.name.startswith(f"{row['file_id']}-thumb-"):
            raise OSError(number, os.strerror(number), str(self))
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.discovery.application.media")

    res = _thumbnail(client, auth, dataset, row)

    assert (res.status_code, res.mimetype) == (200, "image/jpeg"), res.data[:300]
    kept = [path for path in cache.glob(f"{row['file_id']}-thumb-*.jpg") if path != older]
    assert len(kept) == 1 and kept[0].read_bytes() == res.data, kept
    assert older.read_bytes() == b"\xff\xd8\xff an older picture"
    assert any("could not be removed" in record.getMessage() for record in caplog.records), caplog.text


@pytest.mark.parametrize("error", ("ENOSPC", "EACCES"))
def test_a_thumbnail_whose_read_inbox_folder_cannot_be_made_answers_503(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, error,
):
    """With isolation off, a thumbnail whose read inbox folder, which the
    picture its read draws is copied into, cannot be made, an ``OSError``
    whatever its number, out of room or a folder it may not write, answers
    503 in words that say
    so: that folder is the server's own, and its failure says nothing of the
    file, which can be drawn later."""
    import errno

    from utk_curio.backend.app import reads

    number = getattr(errno, error)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    dataset, row = _a_collection(
        client, auth, discovery_dir, tmp_path / "f", "images", {"files/green.png": _a_picture()},
    )

    def no_folder():
        raise OSError(number, os.strerror(number), "read-inbox")

    monkeypatch.setattr(reads, "inbox_folder", no_folder)

    res = _thumbnail(client, auth, dataset, row)

    assert res.status_code == 503, res.data[:300]
    words = res.get_json()["error"]
    assert "cannot be drawn now: no folder could be made for its read" in words, words
    assert os.strerror(number) in words, words


# ── what a collection's files say of themselves ────────────────────────────


def _rasters(folder, crs, count=2):
    """*count* small GeoTIFFs in the coordinate system *crs*, ``files/<n>.tif``
    in *folder*, as ``{relpath: bytes}``."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    folder.mkdir(parents=True, exist_ok=True)
    made = {}
    for number in range(count):
        path = folder / f"{number}.tif"
        with rasterio.open(
            path, "w", driver="GTiff", width=4, height=4, count=1, dtype="uint8",
            crs=crs, transform=from_origin(447000.0 + 4 * number, 4641000.0, 1.0, 1.0),
        ) as target:
            target.write(np.ones((4, 4), dtype=np.uint8), 1)
        made[f"files/{number}.tif"] = path.read_bytes()
    return made


def test_a_collections_files_are_probed_by_the_sandbox(client, auth, app, discovery_dir, tmp_path, monkeypatch):
    """With isolation on, what a collection's rasters say of themselves is
    read by the sandbox's read ``collection.probe``, every file of the batch
    in one read: the index holds each one's size, bands and footprint, and
    the collection's block names their coordinate system as that read
    labelled it."""
    import geopandas as gpd

    files = _rasters(tmp_path / "made", "EPSG:32616")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)

    dataset, _row = _a_collection(client, auth, discovery_dir, tmp_path / "f", "rasters", files)

    assert asked.count("collection.probe") == 1, f"the reads the sandbox was asked for: {asked}"
    index = gpd.read_parquet(dataset["path"])
    assert index["probe_error"].isna().all(), index["probe_error"].tolist()
    assert list(index["width"]) == [4, 4] and list(index["bands"]) == [1, 1]
    assert set(index["crs"]) == {"EPSG:32616"} and index.geometry.notna().all()
    assert "crs_label" not in index.columns
    assert dataset["collection"]["crs"] == ["EPSG:32616"]


#: How a read ends without a result: the sandbox's exception for it, and its
#: words. With isolation on, ``/read`` answers each 500, ``read-stopped`` or
#: ``read-failed``.
ENDED = {
    "stopped": ("ReadStopped", "This read was stopped after 1 s."),
    "failed": ("ReadFailed", "This read ended without a result."),
}


def _probes_end_without_a_result(monkeypatch, ended, when) -> None:
    """Each read ``collection.probe`` whose files *when* picks ends without a
    result, as *ended* names it, whether the sandbox makes it or this
    process; every other read is made as it was."""
    from utk_curio.sandbox import reads

    exception, words = ENDED[ended]
    real = reads.read

    def read(kind, inputs, options=None, **kwargs):
        if kind == "collection.probe" and when(inputs):
            raise getattr(reads, exception)(words)
        return real(kind, inputs, options, **kwargs)

    monkeypatch.setattr(reads, "read", read)


@pytest.mark.parametrize("ended", sorted(ENDED))
@pytest.mark.parametrize("isolation", ["on", "off"])
def test_a_batch_whose_read_ends_without_a_result_is_read_a_file_at_a_time(
    client, auth, app, discovery_dir, tmp_path, monkeypatch, isolation, ended,
):
    """A read of a batch of a collection's files that ends without a
    result, stopped or failed, is made again a file at a time, with
    isolation on as with it off: an add of three rasters whose batch's read
    ends so keeps each one's width and bands, and no row holds the batch's
    words."""
    import geopandas as gpd

    files = _rasters(tmp_path / "made", "EPSG:32616", count=3)
    _probes_end_without_a_result(monkeypatch, ended, lambda inputs: len(inputs) > 1)
    asked = None
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        asked = sandbox_reads.answered_here(monkeypatch)
    else:
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)

    dataset, _row = _a_collection(client, auth, discovery_dir, tmp_path / "f", "rasters", files)

    index = gpd.read_parquet(dataset["path"])
    assert index["probe_error"].isna().all(), f"the rows say: {index['probe_error'].tolist()}"
    assert list(index["width"]) == [4, 4, 4] and list(index["bands"]) == [1, 1, 1]
    if asked is not None:
        assert asked.count("collection.probe") == 4, f"the reads the sandbox was asked for: {asked}"


def test_a_collection_block_names_systems_from_its_labels(app, discovery_dir, tmp_path, monkeypatch):
    """With isolation on, a collection's block names each coordinate system
    of its rasters by the label the read of its files gave (``crs_label``),
    a row with no label by the text its ``crs`` holds, as it is, and builds
    no coordinate system from what a file named, not even from a WKT."""
    from types import SimpleNamespace

    import pandas as pd
    import pyproj

    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.discovery.application.scan import MatchedFile
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest

    wkt = pyproj.CRS.from_epsg(26916).to_wkt()
    built = []

    class Recorded:
        def __init__(self, *args, **kwargs):
            built.append(args)
            raise AssertionError("a coordinate system was built")

        @classmethod
        def from_user_input(cls, *args, **kwargs):
            built.append(args)
            raise AssertionError("a coordinate system was built")

        from_wkt = from_string = from_user_input

    write_source(discovery_dir, SOURCE, a_storage_manifest(tmp_path, [
        {"id": "files", "name": "Files", "kind": "rasters", "path": "files/*"},
    ]))
    manifest = load_source_manifest(discovery_dir / SOURCE)
    files = [MatchedFile(relpath=f"files/{name}.tif", size=10, mtime=1.0, values={}) for name in ("a", "b", "c")]
    frame = pd.DataFrame({
        "kind": ["raster", "raster", "raster"], "probe_error": [None, None, None],
        "crs": [wkt, "EPSG:32616", "ESRI:102003"], "crs_label": ["NAD83 / UTM zone 16N", "EPSG:32616", None],
    })
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setattr(pyproj, "CRS", Recorded)

    block = index_collection.collection_block(
        manifest, manifest.resources[0], "files", SimpleNamespace(split=None, narrowed=False, files=None),
        files, frame, has_gps=False,
    )

    assert block["crs"] == ["EPSG:32616", "ESRI:102003", "NAD83 / UTM zone 16N"], block.get("crs")
    assert built == [], "a coordinate system was built from what a file named"


class _InPlace:
    """A folder source's files, read where they are, below *top*."""

    def __init__(self, top):
        self.top = top

    def local_path(self, relpath):
        return self.top / relpath


def _a_picture_in_place(discovery_dir, folder):
    """``(manifest, provider, files)``: a folder source in *folder* whose
    resource holds one picture, ``files/green.png``, read in place, and the
    file as its scan matched it."""
    from utk_curio.backend.app.discovery.application.scan import MatchedFile
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest

    top = write_files(folder, {"files/green.png": _a_picture()})
    write_source(discovery_dir, SOURCE, a_storage_manifest(top, [
        {"id": "files", "name": "Files", "kind": "images", "path": "files/*"},
    ]))
    manifest = load_source_manifest(discovery_dir / SOURCE)
    files = [MatchedFile(relpath="files/green.png", size=(top / "files" / "green.png").stat().st_size,
                         mtime=1.0, values={})]
    return manifest, _InPlace(top), files


def test_a_collections_files_the_sandbox_cannot_describe_now_are_not_read_here(
    app, discovery_dir, tmp_path, monkeypatch,
):
    """With isolation on and a sandbox that cannot be asked, indexing a
    collection stops at its first batch of files, and none of them is
    opened here instead."""
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    manifest, provider, files = _a_picture_in_place(discovery_dir, tmp_path / "f")
    opened = _decoders_opened(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    _the_sandbox_cannot_be_asked(monkeypatch)

    with pytest.raises(SandboxTransportError):
        index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)
    assert opened == [], f"opened here: {opened}"


@pytest.mark.parametrize("how", NOT_NOW)
def test_an_add_whose_read_cannot_be_made_now_fails(app, discovery_dir, tmp_path, monkeypatch, how):
    """With isolation on, indexing a collection whose read of its files'
    details the sandbox cannot make now, its folder or its process not
    made, its process not confined, or, out of open files, its files or its
    result not opened, fails with that read's refusal, 503
    ``runner-unavailable``, and writes no row: the read says nothing of the
    files, and adding again reads them."""
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.sandbox.reads import ReadRefused

    manifest, provider, files = _a_picture_in_place(discovery_dir, tmp_path / "f")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = sandbox_reads.answered_here(monkeypatch)
    _reads_not_made_now(monkeypatch, tmp_path, how)

    with pytest.raises(ReadRefused) as refused:
        index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)

    assert (refused.value.status, refused.value.code) == (503, "runner-unavailable"), str(refused.value)
    assert asked == ["collection.probe"], f"the reads the sandbox was asked for: {asked}"


def test_cached_files_the_sandbox_cannot_describe_now_are_not_read_here(app, tmp_path, monkeypatch):
    """With isolation on and a sandbox that cannot be asked, the details of
    a collection's cached file are left for a later cache, and the file is
    not opened here instead."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection

    from .test_cache_collection import CLIP, _index

    dataset = _index(tmp_path, ["walks/a.mp4"])
    index = pd.read_parquet(dataset["path"])
    index["bytes"] = CLIP.stat().st_size
    index.to_parquet(dataset["path"], index=False)
    with folder_links.confined(monkeypatch):
        folder = cache_collection.objects_dir(KEY, dataset["id"])
        (folder / cache_collection.cached_name(index["file_id"][0], index["ext"][0])).write_bytes(CLIP.read_bytes())
        opened = _decoders_opened(monkeypatch)
        _the_sandbox_cannot_be_asked(monkeypatch)

        cache_collection._read_cached_details(KEY, dataset)

    rows = pd.read_parquet(dataset["path"])
    assert opened == [], f"opened here: {opened}"
    # A later cache reads only a file whose row has neither (``cache_collection._unread``).
    for column in ("duration_s", "probe_error"):
        assert column not in rows.columns or rows[column].isna().all(), rows.to_dict("records")


@pytest.mark.parametrize("how", NOT_NOW)
def test_cached_files_whose_read_cannot_be_made_now_are_read_by_a_later_cache(app, tmp_path, monkeypatch, how):
    """With isolation on, a cached clip whose read the sandbox cannot make
    now, its folder or its process not made, its process not confined, or,
    out of open files, its file or its result not opened, gets no
    ``probe_error``, which would keep every later cache from reading it: the
    next cache whose read the sandbox makes reads its details."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection

    from .test_cache_collection import CLIP, _index

    dataset = _index(tmp_path, ["walks/a.mp4"])
    index = pd.read_parquet(dataset["path"])
    index["bytes"] = CLIP.stat().st_size
    index.to_parquet(dataset["path"], index=False)
    with folder_links.confined(monkeypatch):
        asked = sandbox_reads.answered_here(monkeypatch)
        folder = cache_collection.objects_dir(KEY, dataset["id"])
        (folder / cache_collection.cached_name(index["file_id"][0], index["ext"][0])).write_bytes(CLIP.read_bytes())
        with monkeypatch.context() as patched:
            _reads_not_made_now(patched, tmp_path, how)
            cache_collection._read_cached_details(KEY, dataset)
        first = pd.read_parquet(dataset["path"])

        cache_collection._read_cached_details(KEY, dataset)

    later = pd.read_parquet(dataset["path"])
    assert asked == ["collection.probe", "collection.probe"], f"the reads the sandbox was asked for: {asked}"
    for column in ("probe_error", "duration_s"):
        assert column not in first.columns or first[column].isna().all(), first.to_dict("records")
    assert "probe_error" not in later.columns or later["probe_error"].isna().all(), later.to_dict("records")
    assert later["duration_s"].tolist() == [pytest.approx(1.0)], later.to_dict("records")


@pytest.mark.parametrize("ended", sorted(ENDED))
@pytest.mark.parametrize("isolation", ["on", "off"])
def test_a_cached_file_whose_read_ends_without_a_result_says_why(app, tmp_path, monkeypatch, isolation, ended):
    """The details of a collection's cached clips, read in a batch that ends
    without a result, stopped or failed, are read again a clip at a time,
    with isolation on as with it off: the clip whose own read ends so says
    why in its row's ``probe_error``, and the clip beside it gets its
    details."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection

    from .test_cache_collection import CLIP, _index

    dataset = _index(tmp_path, ["walks/a.mp4", "walks/b.mp4"])
    index = pd.read_parquet(dataset["path"])
    index["bytes"] = CLIP.stat().st_size
    index.to_parquet(dataset["path"], index=False)
    whole, ends = (cache_collection.cached_name(row.file_id, row.ext) for row in index.itertuples())
    _probes_end_without_a_result(
        monkeypatch, ended, lambda inputs: any(os.path.basename(str(item.get("held"))) == ends for item in inputs),
    )
    if isolation == "off":
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    with folder_links.confined(monkeypatch) if isolation == "on" else contextlib.nullcontext():
        if isolation == "on":
            sandbox_reads.answered_here(monkeypatch)
        folder = cache_collection.objects_dir(KEY, dataset["id"])
        for name in (whole, ends):
            (folder / name).write_bytes(CLIP.read_bytes())

        cache_collection._read_cached_details(KEY, dataset)

    rows = pd.read_parquet(dataset["path"]).set_index("relpath").to_dict("index")
    assert rows["walks/a.mp4"].get("duration_s") == pytest.approx(1.0), rows
    assert ENDED[ended][1] in str(rows["walks/b.mp4"].get("probe_error")), rows
