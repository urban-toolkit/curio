"""A collection's files as the browser sees them: by id, sniffed, bounded."""

from __future__ import annotations

import errno
import io
import os
import time
from urllib.parse import quote

import pytest

from utk_curio.backend.tests.test_discovery.conftest import (
    a_storage_manifest,
    write_files,
    write_source,
)

EXAMPLE = "source.curio.example-storage@1"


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


@pytest.fixture()
def segment(tmp_path, monkeypatch):
    """The Segmentation package's ``segment_images``, staged and imported as a
    run of a segmentation model's node imports it, running each model on the
    runner the test's model carries instead of opening its runtime."""
    import importlib
    from pathlib import Path

    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    sources = Path(__file__).resolve().parents[4] / "packages" / "curio.segmentation@1" / "sources"
    run = tmp_path / "run-segmentation"
    run.mkdir()
    staged = stage_package_modules({"root": str(sources), "names": ["semantic_segmentation"]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        module = importlib.import_module("semantic_segmentation")
        monkeypatch.setattr(module, "_runner", lambda model: model.runner)
        yield module.segment_images


@pytest.fixture()
def split_audio(tmp_path):
    """The Media package's ``split_audio``, staged and imported as a run of
    Split Audio imports it."""
    import importlib
    from pathlib import Path

    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    sources = Path(__file__).resolve().parents[4] / "packages" / "curio.media@1" / "sources"
    run = tmp_path / "run-media"
    run.mkdir()
    staged = stage_package_modules({"root": str(sources), "names": ["media_collections"]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield importlib.import_module("media_collections").split_audio


def wait_for(client, auth, job_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/discovery/jobs/{job_id}", headers=auth).get_json()
        if body["status"] in ("completed", "failed", "refused", "cancelled"):
            return body
        time.sleep(0.02)
    raise AssertionError("job never finished")


def collection(client, auth, resource_id, source=EXAMPLE):
    res = client.post(
        f"/api/discovery/sources/{source}/resources/{quote(resource_id, safe='')}/acquire",
        headers=auth, json={},
    )
    job = wait_for(client, auth, res.get_json()["jobId"])
    assert job["status"] == "completed", job.get("error")
    import pandas as pd

    dataset = job["dataset"]
    return dataset, pd.read_parquet(dataset["path"]).set_index("name")


def media(client, headers, dataset_id, file_id, variant="thumb", *, kept=None, **extra):
    """A file as the browser asks for it; *kept* names the folder of the run
    that derived it, as a derived row's URLs do."""
    query = f"variant={variant}" + (f"&kept={kept}" if kept else "")
    return client.get(f"/api/datasets/{dataset_id}/media/{file_id}?{query}", headers={**headers, **extra})


def a_runs_folder(user) -> str:
    """A run's own folder in *user*'s media folder, as the backend gives each
    run (``media_dirs.derived_root``): where its ``curio_derived_file`` writes."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.common.kept_sessions import new_session_id

    return str(media_dirs.derived_root(str(user.id), kept=media_dirs.kept_media_name(new_session_id())))


def kept_of(row):
    """The run's folder a derived row's URLs name (``?kept=``)."""
    from urllib.parse import parse_qs, urlparse

    return parse_qs(urlparse(row["thumbnail"]).query).get("kept", [None])[0]


def file_id_of(index, name: str) -> str:
    """The first file called *name*: names repeat across folders."""
    rows = index.loc[[name], "file_id"]
    return rows.iloc[0]


def _image_size(data: bytes):
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        return image.size


def _a_video(path) -> bytes:
    """A second of a tiny MP4, written with PyAV as node code writes one, its
    index at the front; returns its bytes. MPEG-4 Part 2, which every build
    of PyAV encodes."""
    import av
    import numpy as np

    with av.open(str(path), "w", options={"movflags": "faststart"}) as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 64, 48, "yuv420p"
        for shade in range(0, 200, 20):
            pixels = np.full((48, 64, 3), shade, dtype=np.uint8)
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    with open(path, "rb") as handle:
        return handle.read()


def _a_jpeg(path) -> None:
    """A small JPEG, as node code writes a photo's copy."""
    from PIL import Image

    Image.new("RGB", (64, 48), (90, 90, 90)).save(path, "JPEG")


def _a_png(path) -> None:
    """A small PNG, as node code writes an overlay or a picture of a file."""
    from PIL import Image

    Image.new("RGB", (64, 48), (30, 200, 30)).save(path, "PNG")


def _a_webm(path) -> None:
    """A second of a tiny WebM, VP8 in WebM's own container as a browser plays
    it, written with PyAV, whose builds encode VP8 with libvpx."""
    import av
    import numpy as np

    with av.open(str(path), "w", format="webm") as container:
        stream = container.add_stream("libvpx", rate=10)
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 64, 48, "yuv420p"
        for shade in range(0, 200, 20):
            pixels = np.full((48, 64, 3), shade, dtype=np.uint8)
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


class TestThumbnails:
    @pytest.mark.parametrize("resource_id, name", [
        ("survey", "IMG_0001.jpg"),
        ("orthos", "tile_0001.tif"),
        ("dashcam", "trip01_000001.jpg"),
        ("noise", "20240501_060000.wav"),
        ("survey", "clip_01.mp4"),
    ])
    def test_every_kind_has_a_jpeg_thumbnail(self, client, auth, app, shipped_root, resource_id, name):
        dataset, index = collection(client, auth, resource_id)
        res = media(client, auth, dataset["id"], file_id_of(index, name))
        assert res.status_code == 200, res.get_data(as_text=True)
        assert res.mimetype == "image/jpeg"
        assert res.headers["X-Content-Type-Options"] == "nosniff"
        width, height = _image_size(res.data)
        assert max(width, height) <= 384

    def test_a_video_has_a_poster_and_an_image_does_not(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "survey")
        assert media(client, auth, dataset["id"], index.loc["clip_01.mp4", "file_id"], "poster").status_code == 200
        assert media(client, auth, dataset["id"], index.loc["IMG_0001.jpg", "file_id"], "poster").status_code == 415

    def test_thumbnails_are_cached_outside_the_source(self, client, auth, app, shipped_root):
        from utk_curio.backend.app.discovery.infrastructure.storage import storage_root
        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT

        root = storage_root(load_source_manifest(SHIPPED_ROOT / EXAMPLE))
        before = sorted(p.as_posix() for p in root.rglob("*"))
        dataset, index = collection(client, auth, "noise")
        media(client, auth, dataset["id"], index["file_id"].iloc[0])
        assert sorted(p.as_posix() for p in root.rglob("*")) == before


class TestOriginals:
    def test_an_image_video_and_recording_are_served_as_themselves(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "survey")
        photo = media(client, auth, dataset["id"], index.loc["IMG_0001.jpg", "file_id"], "original")
        assert photo.status_code == 200 and photo.mimetype == "image/jpeg"
        clip = media(client, auth, dataset["id"], index.loc["clip_01.mp4", "file_id"], "original",
                     Range="bytes=0-99")
        assert clip.status_code == 206 and clip.mimetype == "video/mp4" and len(clip.data) == 100
        noise, rows = collection(client, auth, "noise")
        wav = media(client, auth, noise["id"], rows["file_id"].iloc[0], "original")
        assert wav.status_code == 200 and wav.mimetype == "audio/wav"

    def test_a_raster_is_never_served_raw(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "orthos")
        assert media(client, auth, dataset["id"], index["file_id"].iloc[0], "original").status_code == 415

    def test_a_file_that_is_not_what_its_name_says_is_refused(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "evil", {"page.jpg": "<html><script>alert(1)</script></html>"})
        write_source(discovery_dir, "source.example.folder@1", a_storage_manifest(root, [
            {"id": "pics", "name": "Pics", "kind": "images", "path": "*"}
        ]))
        dataset, index = collection(client, auth, "pics", source="source.example.folder@1")
        file_id = index.loc["page.jpg", "file_id"]
        assert media(client, auth, dataset["id"], file_id, "original").status_code == 415
        assert media(client, auth, dataset["id"], file_id, "thumb").status_code == 415


class TestWhoCanSeeIt:
    def test_a_token_is_required(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "noise")
        assert media(client, {}, dataset["id"], index["file_id"].iloc[0]).status_code == 401

    def test_another_account_cannot_reach_it(self, client, auth, app, shipped_root, db):
        from utk_curio.backend.app.users.models import User, UserSession

        dataset, index = collection(client, auth, "noise")
        bob = User(username="bob", name="Bob", email="bob@test.com")
        db.session.add(bob)
        db.session.flush()
        db.session.add(UserSession(user_id=bob.id, token="bob-token"))
        db.session.commit()
        res = media(client, {"Authorization": "Bearer bob-token"}, dataset["id"], index["file_id"].iloc[0])
        assert res.status_code == 404

    def test_an_unknown_file_id_is_not_found(self, client, auth, app, shipped_root):
        dataset, _index = collection(client, auth, "noise")
        assert media(client, auth, dataset["id"], "0" * 16).status_code == 404
        assert media(client, auth, dataset["id"], "../../etc").status_code == 404


class TestSignedLinks:
    def _link(self, client, auth, dataset_id, file_id):
        res = client.post(f"/api/datasets/{dataset_id}/media/{file_id}/link", headers=auth)
        assert res.status_code == 200, res.get_data(as_text=True)
        return res.get_json()["url"]

    def test_a_link_plays_without_a_token_and_with_range(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "survey")
        url = self._link(client, auth, dataset["id"], index.loc["clip_01.mp4", "file_id"])
        assert url.startswith("/api/media/")
        whole = client.get(url)
        assert whole.status_code == 200 and whole.mimetype == "video/mp4"
        part = client.get(url, headers={"Range": "bytes=10-19"})
        assert part.status_code == 206 and part.data == whole.data[10:20]

    def test_a_tampered_link_is_refused(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "noise")
        url = self._link(client, auth, dataset["id"], index["file_id"].iloc[0])
        assert client.get(url[:-2] + ("aa" if not url.endswith("aa") else "bb")).status_code == 404

    def test_a_link_expires(self, client, auth, app, shipped_root, monkeypatch):
        from utk_curio.backend.app.discovery.application import media as media_module

        dataset, index = collection(client, auth, "noise")
        url = self._link(client, auth, dataset["id"], index["file_id"].iloc[0])
        monkeypatch.setattr(media_module, "LINK_TTL_SECONDS", -1)
        assert client.get(url).status_code == 404

    def test_no_link_is_minted_for_what_a_browser_cannot_show(self, client, auth, app, shipped_root):
        dataset, index = collection(client, auth, "orthos")
        res = client.post(f"/api/datasets/{dataset['id']}/media/{index['file_id'].iloc[0]}/link", headers=auth)
        assert res.status_code == 415


def test_the_sniffer_knows_the_allowlisted_formats():
    from utk_curio.backend.app.discovery.application.media import sniff

    assert sniff(b"\xff\xd8\xff\xe0") == "image/jpeg"
    assert sniff(b"\x89PNG\r\n\x1a\n") == "image/png"
    assert sniff(b"RIFF\x00\x00\x00\x00WAVE") == "audio/wav"
    assert sniff(b"\x00\x00\x00\x18ftypisom") == "video/mp4"
    assert sniff(b"<svg xmlns=") is None
    assert sniff(b"<html>") is None


class TestDerivedFiles:
    def test_a_frame_a_node_wrote_is_served_by_its_id(self, client, auth, app, shipped_root, user_and_token):
        from PIL import Image

        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        video_id = file_id_of(index, "clip_01.mp4")
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        row = derive(dataset["id"], video_id, 500)
        Image.new("RGB", (64, 48), (200, 30, 30)).save(row["path"], "JPEG")
        thumb = client.get(row["thumbnail"], headers=auth)
        assert thumb.status_code == 200 and thumb.mimetype == "image/jpeg"
        original = client.get(row["image_url"], headers=auth)
        assert original.status_code == 200 and original.mimetype == "image/jpeg"
        assert media(client, auth, dataset["id"], f"{video_id}@999", kept=kept_of(row)).status_code == 404

    def test_an_overlay_a_node_wrote_is_served_to_its_owner_only(
        self, client, auth, app, shipped_root, user_and_token, db
    ):
        """What Image Segmentation writes beside a photo: served by its id,
        to the account whose node wrote it, as the old overlay route was."""
        from PIL import Image

        from utk_curio.backend.app.users.models import User, UserSession
        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        photo = file_id_of(index, "IMG_0001.jpg")
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        row = derive(dataset["id"], photo, 0, "png", kind="image")
        Image.new("RGB", (64, 48), (30, 200, 30)).save(row["path"], "PNG")
        overlay = client.get(row["image_url"], headers=auth)
        assert overlay.status_code == 200 and overlay.mimetype == "image/png"
        assert client.get(row["image_url"]).status_code == 401
        bob = User(username="bob_overlay", name="Bob", email="bob_overlay@test.com")
        db.session.add(bob)
        db.session.flush()
        db.session.add(UserSession(user_id=bob.id, token="bob-overlay-token"))
        db.session.commit()
        assert client.get(row["image_url"], headers={"Authorization": "Bearer bob-overlay-token"}).status_code == 404
        # One never written is not found either.
        assert media(client, auth, dataset["id"], f"{photo}@500", kept=kept_of(row)).status_code == 404

    def test_two_models_on_one_photo_keep_an_overlay_each(
        self, client, auth, app, shipped_root, user_and_token, segment,
    ):
        """#621: two Image Segmentation nodes segment one photo with two
        models. An overlay was named by its photo alone in one folder, so the
        second model's overlay replaced the first's and both rows pointed at
        one file. Each node's run writes in a folder of its own, which its
        rows' URLs name, so each model's overlay is a file of its own, served
        back as the one that model drew."""
        from types import SimpleNamespace

        import numpy as np

        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.app.discovery.infrastructure.storage import storage_root
        from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT
        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, _index = collection(client, auth, "survey")
        root = storage_root(load_source_manifest(SHIPPED_ROOT / EXAMPLE))

        def a_run():
            """The helpers of one node's run, deriving in a folder of its own."""
            return make_collection_helpers(
                lambda _id: dataset["path"],
                {dataset["id"]: {"kind": "images", "root": str(root)}},
                a_runs_folder(user),
            )

        helpers = a_run()
        rows = helpers["curio_load_collection"](dataset["id"])
        photo = rows[rows["name"] == "IMG_0001.jpg"].head(1)

        def a_model(model_id, label):
            """A model that labels every pixel *label*, as curio_load_model gives
            one, with the runner ``segment`` runs it on."""
            class Runner:
                labels = ["road", "sky"]

                def __call__(self, image):
                    return np.full((image.height, image.width), self.labels.index(label))

            return SimpleNamespace(id=model_id, manifest={}, path="", runner=Runner())

        def served(url):
            res = client.get(url, headers=auth)
            assert res.status_code == 200 and res.mimetype == "image/png", res.get_data()[:300]
            return res.data

        road = segment(photo, a_model("model.test.road@1", "road"), helpers["curio_derived_file"])
        road_url = road["overlay_url"].iloc[0]
        by_road = served(road_url)
        sky = segment(photo, a_model("model.test.sky@1", "sky"), a_run()["curio_derived_file"])
        sky_url = sky["overlay_url"].iloc[0]
        by_sky = served(sky_url)
        assert road_url != sky_url, f"both models' overlays are {road_url}"
        assert by_road != by_sky
        assert served(road_url) == by_road, "the second model's overlay replaced the first's"

    def test_two_split_audio_nodes_on_one_recording_each_play_their_own_clip(
        self, client, auth, app, shipped_root, user_and_token, split_audio,
    ):
        """Split Audio on one recording with windows of 0.25 s and of 0.5 s:
        both have a window at 0 s, named by where it starts. Each node's run
        writes in a folder of its own, which its rows' URLs name. Simple View
        plays a window's row as it plays a recording, through a signed link
        to the row's id in the folder its URL names, and each node's row at
        0 s plays the clip that node wrote, after the other node ran too."""
        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.app.discovery.infrastructure.storage import storage_root
        from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT
        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, _index = collection(client, auth, "noise")
        root = storage_root(load_source_manifest(SHIPPED_ROOT / EXAMPLE))

        def a_run():
            """The helpers of one node's run, deriving in a folder of its own."""
            return make_collection_helpers(
                lambda _id: dataset["path"],
                {dataset["id"]: {"kind": "audio", "root": str(root)}},
                a_runs_folder(user),
            )

        helpers = a_run()
        rows = helpers["curio_load_collection"](dataset["id"])
        recording = rows[(rows["sensor"] == "sensor_01") & (rows["name"] == "20240501_060000.wav")]
        assert len(recording) == 1

        def played(row):
            """What the player plays for *row*: its link, asked for as Simple View
            asks, naming the run's folder the row's URLs name."""
            link = client.post(
                f"/api/datasets/{dataset['id']}/media/{quote(row['file_id'], safe='')}/link",
                query_string={"kept": kept_of(row)}, headers=auth,
            )
            assert link.status_code == 200, link.get_data(as_text=True)[:300]
            clip = client.get(link.get_json()["url"])
            assert clip.status_code == 200 and clip.mimetype == "audio/wav", clip.get_data()[:300]
            return clip.data

        shorter = split_audio(recording, helpers["curio_derived_file"], window_seconds=0.25).iloc[0]
        by_shorter = played(shorter)
        longer = split_audio(recording, a_run()["curio_derived_file"], window_seconds=0.5).iloc[0]
        assert (shorter["t_s"], longer["t_s"]) == (0.0, 0.0)
        assert played(shorter) == by_shorter, "the 0.5 s node's clip replaced the 0.25 s node's"
        assert played(longer) != by_shorter
        assert shorter["file_id"] == longer["file_id"] and shorter["audio_url"] != longer["audio_url"]

    def test_a_raster_tile_derives_no_file_of_its_own(self, client, auth, app, shipped_root, user_and_token):
        """A raster tile has no file it derives by default, as a video has its
        frame: an id that names no extension names no file of a tile, even
        where a photo's own file would be, and the same file is served by its
        own id, which names its extension."""
        from pathlib import Path

        from PIL import Image

        user, _token = user_and_token
        dataset, index = collection(client, auth, "orthos")
        tile = index["file_id"].iloc[0]
        run = Path(a_runs_folder(user))
        assert media(client, auth, dataset["id"], f"{tile}@0", kept=run.name).status_code == 404
        there = run / "overlays" / dataset["id"] / tile / "0.png"
        there.parent.mkdir(parents=True)
        Image.new("RGB", (64, 48), (30, 200, 30)).save(there, "PNG")
        assert media(client, auth, dataset["id"], f"{tile}@0", "original", kept=run.name).status_code == 404
        drawn = media(client, auth, dataset["id"], f"{tile}@0.png", "original", kept=run.name)
        assert (drawn.status_code, drawn.mimetype) == (200, "image/png"), drawn.get_data(as_text=True)[:300]

    def test_a_video_a_node_made_from_a_video_plays_and_seeks(self, client, auth, app, shipped_root, user_and_token):
        """What Track Objects writes beside a collection's video: an overlay
        MP4. Simple View plays its row as it plays the video's: it asks for a
        signed link, then fetches the file a range at a time, and its card
        shows the video's poster."""
        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        video_id = file_id_of(index, "clip_01.mp4")
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        row = derive(dataset["id"], video_id, 0, "mp4", tag="overlay")
        run = kept_of(row)
        body = _a_video(row["path"])
        whole = media(client, auth, dataset["id"], row["file_id"], "original", kept=run)
        assert whole.status_code == 200, whole.get_data(as_text=True)[:300]
        assert whole.mimetype == "video/mp4" and whole.data == body
        part = media(client, auth, dataset["id"], row["file_id"], "original", kept=run, Range="bytes=0-99")
        assert part.status_code == 206 and part.data == body[:100]
        assert (part.headers.get("Accept-Ranges"), part.headers.get("Content-Range")) == (
            "bytes", f"bytes 0-99/{len(body)}"
        )
        poster = media(client, auth, dataset["id"], row["file_id"], "poster", kept=run)
        for picture in (client.get(row["thumbnail"], headers=auth), poster):
            assert picture.status_code == 200 and picture.mimetype == "image/jpeg", picture.get_data()[:300]
        assert (row["kind"], row["dataset_id"]) == ("video", dataset["id"])
        assert row["file_id"] == f"{video_id}@0-overlay.mp4"

        link = client.post(f"/api/datasets/{dataset['id']}/media/{row['file_id']}/link",
                           query_string={"kept": run}, headers=auth)
        assert link.status_code == 200, link.get_data(as_text=True)[:300]
        seek = client.get(link.get_json()["url"], headers={"Range": f"bytes={len(body) - 50}-"})
        assert seek.status_code == 206 and seek.data == body[-50:]
        assert seek.headers["Content-Range"] == f"bytes {len(body) - 50}-{len(body) - 1}/{len(body)}"

        # An id that names no file a node wrote is still not found: another
        # tag, another time, the frame at this time and tag, the frame's id
        # with an extension.
        for missing in (f"{video_id}@0-other.mp4", f"{video_id}@500-overlay.mp4", f"{video_id}@0-overlay",
                        f"{video_id}@0-overlay.jpg"):
            assert media(client, auth, dataset["id"], missing, "original", kept=run).status_code == 404, missing

    def test_a_table_a_node_found_in_a_video_is_no_derived_file_and_never_served(
        self, client, auth, app, shipped_root, user_and_token
    ):
        """What a node finds in a video, such as Track Objects' tracks, is a
        table the node returns, which goes on its edge: ``curio_derived_file``
        refuses to name a file for it, saying to return it, and the media
        route serves no file under a table's id, even one where such an id
        would put it."""
        from pathlib import Path

        import pandas as pd

        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        video_id = file_id_of(index, "clip_01.mp4")
        root = Path(a_runs_folder(user))
        derive = make_collection_helpers(None, {}, str(root))["curio_derived_file"]
        with pytest.raises(ValueError, match="not 'parquet': return a table from the node as its output"):
            derive(dataset["id"], video_id, 0, "parquet", tag="overlay")
        assert not (root / "tables").exists()
        there = root / "tables" / dataset["id"] / video_id / "0-overlay.parquet"
        there.parent.mkdir(parents=True)
        pd.DataFrame({"label": ["car"], "frames_seen": [12]}).to_parquet(there)
        assert media(
            client, auth, dataset["id"], f"{video_id}@0-overlay.parquet", "original", kept=root.name,
        ).status_code == 404

    def test_an_overlay_of_a_sequences_frame_is_served(self, client, auth, app, shipped_root, user_and_token):
        """A frames collection's file (dashcam) is an image, as a photo is:
        Image Segmentation writes its overlay as a photo's, and the route
        serves it. It answered 404: no frame had derived files."""
        from PIL import Image

        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "dashcam")
        frame = file_id_of(index, "trip01_000001.jpg")
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        row = derive(dataset["id"], frame, 0, "png", kind="image", tag="0a1b2c3d4e5f")
        Image.new("RGB", (64, 48), (30, 30, 200)).save(row["path"], "PNG")
        overlay = client.get(row["image_url"], headers=auth)
        assert overlay.status_code == 200 and overlay.mimetype == "image/png", overlay.get_data(as_text=True)[:300]

    def test_an_overlay_of_a_frame_sampled_from_a_video_is_served(
        self, client, auth, app, shipped_root, user_and_token, segment,
    ):
        """Image Segmentation on Sample Video Frames' rows, whose ids name a
        video and a time (``<videoId>@<t_ms>``): the node stopped with "not a
        collection file". The frame's overlay is the video's, named by the
        video and the frame's time alone, and served."""
        from types import SimpleNamespace

        import numpy as np
        import pandas as pd
        from PIL import Image

        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        video_id = file_id_of(index, "clip_01.mp4")
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        sampled = derive(dataset["id"], video_id, 500)
        Image.new("RGB", (64, 48), (200, 30, 30)).save(sampled["path"], "JPEG")
        frames = pd.DataFrame([{
            "dataset_id": dataset["id"], "file_id": sampled["file_id"], "kind": "frame", "path": sampled["path"],
        }])

        class Road:
            labels = ["road", "sky"]

            def __call__(self, image):
                return np.zeros((image.height, image.width))

        model = SimpleNamespace(id="model.test.road@1", manifest={}, path="", runner=Road())
        url = segment(frames, model, derive)["overlay_url"].iloc[0]
        overlay = client.get(url, headers=auth)
        assert overlay.status_code == 200 and overlay.mimetype == "image/png", overlay.get_data(as_text=True)[:300]
        assert url.startswith(f"/api/datasets/{dataset['id']}/media/{video_id}@500.png?variant=original"), url

    @pytest.mark.parametrize("resource_id, name, kind, ext, write, row_kind, mimetype", [
        ("survey", "IMG_0001.jpg", "image", "jpg", _a_jpeg, "image", "image/jpeg"),
        ("orthos", "tile_0001.tif", "raster", "png", _a_png, "image", "image/png"),
        ("noise", "20240501_060000.wav", "audio", "png", _a_png, "image", "image/png"),
        ("survey", "clip_01.mp4", "video", "webm", _a_webm, "video", "video/webm"),
    ], ids=["a-jpg-from-a-photo", "a-png-from-a-raster-tile", "a-png-from-a-recording", "a-webm-from-a-video"])
    def test_an_image_a_video_or_a_recording_a_node_wrote_from_a_file_of_any_kind_is_served_by_its_id(
        self, client, auth, app, shipped_root, user_and_token, resource_id, name, kind, ext, write, row_kind, mimetype,
    ):
        """What a node writes from a collection's file of any kind, as an image,
        a video or a recording: its row is that family's, and every link it
        carries is served by the id ``curio_derived_file`` gave it, the file
        itself as its format, through a signed link with Range too. A page
        written in its place is refused: what is served is decided by bytes."""
        from pathlib import Path

        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, resource_id)
        source = file_id_of(index, name)
        assert index.loc[[name], "kind"].iloc[0] == kind
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        row = derive(dataset["id"], source, 0, ext, kind=kind, tag="made")
        write(row["path"])
        assert (row["file_id"], row["kind"], row["dataset_id"]) == (f"{source}@0-made.{ext}", row_kind, dataset["id"])
        links = {column: row[column] for column in ("thumbnail", "image_url", "audio_url") if row[column]}
        assert "thumbnail" in links
        for column, url in links.items():
            res = client.get(url, headers=auth)
            served_as = mimetype if "variant=original" in url else "image/jpeg"
            assert (res.status_code, res.mimetype) == (200, served_as), (column, res.get_data()[:300])
        itself = media(client, auth, dataset["id"], row["file_id"], "original", kept=kept_of(row))
        assert (itself.status_code, itself.mimetype) == (200, mimetype), itself.get_data()[:300]
        assert itself.data == Path(row["path"]).read_bytes()
        link = client.post(f"/api/datasets/{dataset['id']}/media/{quote(row['file_id'], safe='')}/link",
                           query_string={"kept": kept_of(row)}, headers=auth)
        assert link.status_code == 200, link.get_data(as_text=True)[:300]
        part = client.get(link.get_json()["url"], headers={"Range": "bytes=0-9"})
        assert (part.status_code, part.data) == (206, itself.data[:10])

        Path(row["path"]).write_text("<html><script>alert(1)</script></html>", encoding="utf-8")
        assert media(client, auth, dataset["id"], row["file_id"], "original", kept=kept_of(row)).status_code == 415

    def test_a_derived_file_that_holds_a_page_is_never_served(self, client, auth, app, shipped_root, user_and_token):
        """What is served is decided by a file's first bytes, a derived file's
        too: an overlay a node named ``.png`` that holds a page is refused as
        itself, as a thumbnail and as a link."""
        from pathlib import Path

        from utk_curio.sandbox.util.collections import make_collection_helpers

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        photo = file_id_of(index, "IMG_0001.jpg")
        derive = make_collection_helpers(None, {}, a_runs_folder(user))["curio_derived_file"]
        row = derive(dataset["id"], photo, 0, "png", kind="image", tag="page")
        Path(row["path"]).write_text("<html><script>alert(1)</script></html>", encoding="utf-8")
        assert media(client, auth, dataset["id"], row["file_id"], "original", kept=kept_of(row)).status_code == 415
        assert client.get(row["thumbnail"], headers=auth).status_code == 415
        assert client.post(f"/api/datasets/{dataset['id']}/media/{row['file_id']}/link",
                           query_string={"kept": kept_of(row)}, headers=auth).status_code == 415

    def test_deleting_a_collection_removes_what_nodes_derived_in_every_folder(
        self, client, auth, app, shipped_root, user_and_token
    ):
        """A derived file goes in the folder of its row's kind in its run's
        folder, whatever it is derived from: frames, overlays, videos or
        clips. Deleting the collection removes its files in each of them, of
        any extension: a video's frame, a photo's JPEG among the overlays, a
        video's WebM among the videos and its sound among the clips."""
        from pathlib import Path

        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        photo, video = file_id_of(index, "IMG_0001.jpg"), file_id_of(index, "clip_01.mp4")
        root = media_dirs.media_work_root(str(user.id))
        run = Path(a_runs_folder(user))
        made = [
            run / "frames" / dataset["id"] / video / "0.jpg",
            run / "overlays" / dataset["id"] / photo / "0-gray.jpg",
            run / "videos" / dataset["id"] / video / "0-vp8.webm",
            run / "clips" / dataset["id"] / video / "0-sound.wav",
        ]
        for path in made:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        deleted = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)
        assert deleted.status_code == 200
        assert [str(path.relative_to(root)) for path in made if path.exists()] == []

    def test_a_delete_whose_removal_of_what_curio_made_fails_partway_keeps_the_collection_whole_and_says_so(
        self, client, auth, app, shipped_root, user_and_token, monkeypatch
    ):
        """What Curio made from a collection's files goes before anything
        else of it. A removal of those files that fails partway, here after
        its thumbnails went, keeps the collection whole, its data file, its
        row and the files nodes derived from it, and the delete answers 503
        in words that say nothing of it was deleted. The next delete removes
        everything, what went already taken as removed."""
        from pathlib import Path

        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.sandbox.isolation import exec_folders

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        folder_name = Path(dataset["path"]).parents[1].name
        photo, video = file_id_of(index, "IMG_0001.jpg"), file_id_of(index, "clip_01.mp4")
        assert media(client, auth, dataset["id"], photo).status_code == 200
        thumbnails = media_dirs.media_cache_dir(str(user.id), dataset["id"])
        assert any(thumbnails.iterdir()), "no thumbnail was made"
        run = Path(a_runs_folder(user))
        made = [
            run / "frames" / dataset["id"] / video / "0.jpg",
            run / "overlays" / dataset["id"] / photo / "0-gray.jpg",
        ]
        for path in made:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        removing = exec_folders.Folder.remove
        failed = []

        def failing_once(folder, entry, *args, **kwargs):
            if entry == dataset["id"] and not failed:
                failed.append(entry)
                raise OSError(errno.EIO, "Input/output error")
            return removing(folder, entry, *args, **kwargs)

        monkeypatch.setattr(exec_folders.Folder, "remove", failing_once)

        refused = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)

        assert refused.status_code == 503, refused.get_data(as_text=True)
        from utk_curio.backend.app.datasets.application.mutations import MEDIA_NOT_REMOVED

        assert refused.get_json() == {"error": MEDIA_NOT_REMOVED}
        assert failed == [dataset["id"]], "no removal of what Curio made from it failed"
        assert Path(dataset["path"]).is_file(), "its data file went"
        assert index_repo.get_by_dir(str(user.id), folder_name) is not None, "its row went"
        assert [path for path in made if not path.exists()] == [], "a file a node derived from it went"
        assert not thumbnails.exists(), "its thumbnails, removed before the removal failed, stayed"

        deleted = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)

        assert deleted.status_code == 200, deleted.get_data(as_text=True)
        assert deleted.get_json()["deleted"] is True
        assert not Path(dataset["path"]).exists(), "its data file stayed"
        assert index_repo.get_by_dir(str(user.id), folder_name) is None, "its row stayed"
        assert [path for path in made if path.exists()] == [], "a file a node derived from it stayed"

    @pytest.mark.parametrize("staying", ["a-derived-frame", "its-thumbnails"])
    def test_a_delete_whose_removal_leaves_a_file_in_place_keeps_the_collection_whole(
        self, client, auth, app, shipped_root, user_and_token, monkeypatch, staying
    ):
        """A removal of what Curio made from a collection's files that leaves
        a file in place without raising, here a frame a node derived from it
        that its unlink leaves, or its thumbnails' folder that its removal
        leaves, keeps the collection whole, its data file, its row and that
        file, and the delete answers 503 in the words of
        ``MEDIA_NOT_REMOVED``. Once the file can go, the next delete removes
        the collection, its frame and its thumbnails."""
        import shutil
        from pathlib import Path

        from utk_curio.backend.app.datasets.application.mutations import MEDIA_NOT_REMOVED
        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.sandbox.isolation import exec_folders

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        folder_name = Path(dataset["path"]).parents[1].name
        photo, video = file_id_of(index, "IMG_0001.jpg"), file_id_of(index, "clip_01.mp4")
        assert media(client, auth, dataset["id"], photo).status_code == 200
        thumbnails = media_dirs.media_cache_dir(str(user.id), dataset["id"])
        assert any(thumbnails.iterdir()), "no thumbnail was made"
        frame = Path(a_runs_folder(user)) / "frames" / dataset["id"] / video / "0.jpg"
        frame.parent.mkdir(parents=True)
        frame.write_bytes(b"x")
        holding, held = [True], []
        unlinking, removing = exec_folders.Folder._unlinked, shutil.rmtree

        def unlinked(folder, name):
            if holding and staying == "a-derived-frame" and name == frame.name:
                held.append(name)
                return False  # it stays, as a file its unlink cannot take does
            return unlinking(folder, name)

        def rmtree(path, *args, **kwargs):
            if holding and staying == "its-thumbnails" and Path(path) == thumbnails:
                held.append(thumbnails.name)
                return None  # it stays, as what rmtree(ignore_errors=True) cannot take does
            return removing(path, *args, **kwargs)

        monkeypatch.setattr(exec_folders.Folder, "_unlinked", unlinked)
        monkeypatch.setattr(shutil, "rmtree", rmtree)

        refused = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)

        assert (refused.status_code, refused.get_json()) == (503, {"error": MEDIA_NOT_REMOVED}), (
            refused.get_data(as_text=True)
        )
        assert held, "no file Curio made from it stayed in place"
        assert Path(dataset["path"]).is_file(), "its data file went"
        assert index_repo.get_by_dir(str(user.id), folder_name) is not None, "its row went"
        assert frame.is_file(), "the frame a node derived from it went"
        if staying == "its-thumbnails":
            assert thumbnails.is_dir() and any(thumbnails.iterdir()), "its thumbnails went"

        holding.clear()
        deleted = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)

        assert deleted.status_code == 200, deleted.get_data(as_text=True)
        assert deleted.get_json()["deleted"] is True
        assert not Path(dataset["path"]).exists(), "its data file stayed"
        assert index_repo.get_by_dir(str(user.id), folder_name) is None, "its row stayed"
        assert not frame.exists(), "the frame a node derived from it stayed"
        assert not thumbnails.exists(), "its thumbnails stayed"

    def test_a_delete_of_an_id_her_store_does_not_hold_answers_404_and_removes_nothing(
        self, client, auth, app, shipped_root, user_and_token
    ):
        """An account's store holds no dataset of an id, and the Data Catalog
        no entry of it, while its media folder holds a frame a node derived
        under that id and its media cache a thumbnail. A delete of the id
        answers 404, and the frame and the thumbnail stay."""
        from pathlib import Path

        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        user, _token = user_and_token
        dataset_id = "imported.x0123456789ab"
        thumbnail = media_dirs.media_cache_dir(str(user.id), dataset_id) / "0123456789abcdef-thumb.jpg"
        thumbnail.write_bytes(b"a thumbnail")
        frame = Path(a_runs_folder(user)) / "frames" / dataset_id / "0123456789abcdef" / "0.jpg"
        frame.parent.mkdir(parents=True)
        frame.write_bytes(b"x")

        missing = client.delete(f"/api/datasets/{dataset_id}", headers=auth)

        assert missing.status_code == 404, missing.get_data(as_text=True)
        assert frame.is_file(), "a frame derived under the id went"
        assert thumbnail.is_file(), "a thumbnail drawn under the id went"

    def test_a_delete_of_a_collection_whose_derived_files_are_already_gone_goes_through(
        self, client, auth, app, shipped_root, user_and_token
    ):
        """A delete takes what Curio made from a collection's files and is
        gone already as removed, as after a delete that removed part of
        them: the collection goes, its row with it."""
        from pathlib import Path

        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        folder_name = Path(dataset["path"]).parents[1].name
        photo = file_id_of(index, "IMG_0001.jpg")
        assert media(client, auth, dataset["id"], photo).status_code == 200
        made = Path(a_runs_folder(user)) / "overlays" / dataset["id"] / photo / "0-gray.jpg"
        made.parent.mkdir(parents=True, exist_ok=True)
        made.write_bytes(b"x")
        media_dirs.forget_media(str(user.id), dataset["id"])
        assert not made.exists()

        deleted = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)

        assert deleted.status_code == 200, deleted.get_data(as_text=True)
        assert deleted.get_json()["deleted"] is True
        assert not Path(dataset["path"]).exists(), "its data file stayed"
        assert index_repo.get_by_dir(str(user.id), folder_name) is None, "its row stayed"

    def test_a_delete_refused_for_an_entry_in_the_data_catalog_it_did_not_publish_removes_nothing(
        self, client, auth, app, shipped_root, user_and_token, tmp_path, monkeypatch
    ):
        """The Data Catalog holds an entry of a collection's id that someone
        else published, which an unpublish refuses to remove. A delete of the
        collection is refused with 403 before anything of it goes: its
        thumbnails, the files nodes derived from it, its data file, its row
        and the entry stay."""
        from pathlib import Path

        from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest
        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        user, _token = user_and_token
        dataset, index = collection(client, auth, "survey")
        folder_name = Path(dataset["path"]).parents[1].name
        photo, video = file_id_of(index, "IMG_0001.jpg"), file_id_of(index, "clip_01.mp4")
        assert media(client, auth, dataset["id"], photo).status_code == 200
        thumbnails = media_dirs.media_cache_dir(str(user.id), dataset["id"])
        assert any(thumbnails.iterdir()), "no thumbnail was made"
        run = Path(a_runs_folder(user))
        made = [
            run / "frames" / dataset["id"] / video / "0.jpg",
            run / "overlays" / dataset["id"] / photo / "0-gray.jpg",
        ]
        for path in made:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        entry = tmp_path / "data-catalog" / f"{dataset['id']}@1"
        entry.mkdir(parents=True)
        write_manifest(
            DatasetManifest(
                id=dataset["id"], name="Survey", version="1.0.0", format="csv", description="",
                publisher="someone-else", license="MIT", tags=[], data_file="data/out.csv", major=1,
            ),
            entry,
        )
        monkeypatch.setenv("CURIO_CATALOG_ROOT", str(entry.parent))

        refused = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)

        assert refused.status_code == 403, refused.get_data(as_text=True)
        assert thumbnails.is_dir() and any(thumbnails.iterdir()), "its thumbnails went"
        assert [path for path in made if not path.exists()] == [], "a file a node derived from it went"
        assert Path(dataset["path"]).is_file(), "its data file went"
        assert index_repo.get_by_dir(str(user.id), folder_name) is not None, "its row went"
        assert (entry / "manifest.json").is_file(), "the entry went"


def test_a_node_derives_from_a_file_of_every_kind_a_collection_sorts_its_files_into():
    """``curio_derived_file`` takes a file of every kind a collection's index
    gives its files (``probe.file_kind``, over every resource kind and every
    extension one takes by default): from each, an image, a video and a
    recording."""
    from utk_curio.backend.app.discovery.application.probe import file_kind
    from utk_curio.backend.app.discovery.domain.manifest import COLLECTION_KINDS, DEFAULT_EXTENSIONS
    from utk_curio.sandbox.util.collections import derived_type

    names = {f"x.{ext}" for extensions in DEFAULT_EXTENSIONS.values() for ext in extensions} | {"x.csv", "README"}
    kinds = {file_kind(resource, name) for resource in COLLECTION_KINDS for name in names}
    derived = {}
    for kind in sorted(kinds):
        try:
            derived[kind] = [derived_type(kind, ext)[2] for ext in ("png", "mp4", "wav")]
        except ValueError as exc:
            derived[kind] = str(exc)
    assert derived == {kind: ["image", "video", "audio"] for kind in kinds}


class TestExecutionResolution:
    def test_code_that_reads_a_collection_gets_its_root_and_a_media_directory(
        self, client, auth, app, shipped_root, user_and_token
    ):
        from utk_curio.backend.app.discovery.application.exec_collections import resolve_exec_collections
        from utk_curio.backend.app.execution.node_exec import resolve_dataset_paths
        from utk_curio.backend.app.discovery.infrastructure.storage import storage_root
        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT

        user, _token = user_and_token
        dataset, _index = collection(client, auth, "noise")
        code = f'    frame = curio_load_collection("{dataset["id"]}")\n    x = curio_load_collection("imported.xnone")\n'
        with app.test_request_context():
            collections, media_dir = resolve_exec_collections(code, str(user.id), user=user)
            paths = resolve_dataset_paths(code, None, user)
        from utk_curio.sandbox.util.collections import kept_of as run_folder_of

        root = storage_root(load_source_manifest(SHIPPED_ROOT / EXAMPLE))
        assert collections == {dataset["id"]: {"kind": "audio", "root": str(root)}}
        # The run's own folder (<media>/kept/<name>), in the account's media folder.
        assert media_dir and os.path.dirname(os.path.dirname(media_dir)).endswith(os.path.join(str(user.id), "media"))
        assert run_folder_of(media_dir), media_dir
        assert paths[dataset["id"]] == dataset["path"]

    def test_a_collection_call_counts_as_using_the_dataset(self):
        from utk_curio.backend.app.datasets.domain.code_refs import (
            collection_ids_in_code,
            dataset_ids_in_code,
        )

        code = 'a = curio_load_collection("imported.xa@1")\nb = curio_data_path("imported.xb")'
        assert dataset_ids_in_code(code) == ["imported.xa@1", "imported.xb"]
        assert collection_ids_in_code(code) == ["imported.xa@1"]


class TestSampleThumbnails:
    def test_a_rows_samples_are_drawn_by_position(self, client, auth, app, shipped_root):
        for _ in range(100):
            body = client.get(f"/api/discovery/sources/{EXAMPLE}/search", headers=auth).get_json()
            if body["sources"][0]["status"] == "ok":
                break
            time.sleep(0.05)
        row = next(r for r in body["resources"] if r["resourceId"] == "orthos")
        assert row["samples"]
        res = client.get(f"/api/discovery/sources/{EXAMPLE}/thumbnails/0/orthos", headers=auth)
        assert res.status_code == 200 and res.mimetype == "image/jpeg"
        assert client.get(f"/api/discovery/sources/{EXAMPLE}/thumbnails/99/orthos", headers=auth).status_code == 404
        assert client.get(f"/api/discovery/sources/{EXAMPLE}/thumbnails/0/orthos").status_code == 401


class TestTheCommittedExampleCollections:
    """The storage examples read collections committed to ``datasets/``, and
    those behave like one a user added from the Discovery Catalog."""

    ORTHOS = "data.curio.storage-orthos"

    def test_it_is_listed_with_its_collection_block(self, client, auth, app, shipped_root):
        item = client.get(f"/api/datasets/{self.ORTHOS}", headers=auth).get_json()
        assert item["format"] == "collection"
        assert item["collection"]["sourceId"] == EXAMPLE
        assert item["loaderSnippet"]["code"] == f'collection = curio_load_collection("{self.ORTHOS}")'

    def test_its_files_are_served_by_id(self, client, auth, app, shipped_root):
        import pandas as pd

        item = client.get(f"/api/datasets/{self.ORTHOS}", headers=auth).get_json()
        file_id = pd.read_parquet(item["path"])["file_id"].iloc[0]
        res = client.get(f"/api/datasets/{self.ORTHOS}/media/{file_id}?variant=thumb", headers=auth)
        assert res.status_code == 200 and res.mimetype == "image/jpeg"

    def test_node_code_resolves_it_to_the_source_folder(self, app, shipped_root, user_and_token):
        from utk_curio.backend.app.discovery.application.exec_collections import resolve_exec_collections
        from utk_curio.backend.app.discovery.infrastructure.storage import storage_root
        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.app.discovery.infrastructure.storage import source_dir

        user, _token = user_and_token
        with app.test_request_context():
            collections, media_dir = resolve_exec_collections(
                f'media = curio_load_collection("{self.ORTHOS}")', str(user.id), user=user
            )
        root = storage_root(load_source_manifest(source_dir(EXAMPLE)))
        assert collections[self.ORTHOS] == {"kind": "rasters", "root": str(root)}
        assert media_dir


class TestACollectionFromBeforeTheRename:
    """#620: a collection added before #555 names its source by the Data Lake
    id, ``lake.<x>@1``. The source is ``source.<x>@1`` now, and the collection
    must still open: its files are where they always were."""

    LEGACY = "lake.curio.example-storage@1"

    def _as_before_the_rename(self, monkeypatch, dataset_id):
        from utk_curio.backend.app.datasets.service import DatasetCatalogService

        real = DatasetCatalogService.get_dataset

        def legacy(service, wanted, *args, **kwargs):
            item = real(service, wanted, *args, **kwargs)
            if wanted == dataset_id:
                item = {**item, "collection": {**item["collection"], "sourceId": self.LEGACY}}
            return item

        monkeypatch.setattr(DatasetCatalogService, "get_dataset", legacy)

    def test_its_files_still_open(self, client, auth, app, shipped_root, monkeypatch):
        dataset, index = collection(client, auth, "survey")
        self._as_before_the_rename(monkeypatch, dataset["id"])
        res = media(client, auth, dataset["id"], file_id_of(index, "IMG_0001.jpg"))
        assert res.status_code == 200, res.get_data(as_text=True)

    def test_its_source_is_the_renamed_one(self, client, auth, app, shipped_root, monkeypatch, user_and_token):
        from utk_curio.backend.app.discovery.service import DiscoveryService

        dataset, _index = collection(client, auth, "survey")
        self._as_before_the_rename(monkeypatch, dataset["id"])
        user, _token = user_and_token
        with app.app_context():
            _item, manifest = DiscoveryService(str(user.id), user=user).collection(dataset["id"])
        assert manifest.dir_name == EXAMPLE
