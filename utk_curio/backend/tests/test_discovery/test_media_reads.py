"""With isolation on, the picture a thumbnail shows of a collection's file
is drawn by the sandbox's read ``media.thumbnail``, in a process of its own
there.

The sandbox here is this process's (``_support/sandbox_reads.py``): its
``/read`` is answered by the sandbox's own route, with the sandbox's
isolation off, as a sandbox whose zygote this process does not see. Where
the sandbox cannot be asked, nothing is drawn, and no file is opened here
instead.
"""

from __future__ import annotations

import io
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from utk_curio.backend.tests._support import sandbox_reads
from utk_curio.backend.tests.test_discovery.conftest import a_storage_manifest, write_files, write_source

REPO = Path(__file__).resolve().parents[4]
STORAGE = REPO / "docs" / "examples" / "data" / "storage"
SOURCE = "source.example.folder@1"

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

    assert (res.status_code, res.mimetype) == (200, "image/jpeg"), res.get_data(as_text=True)[:300]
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

    assert res.status_code == 200, res.get_data(as_text=True)[:300]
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

    assert res.status_code == 503, res.get_data(as_text=True)[:300]
    assert opened == [], f"opened here: {opened}"
