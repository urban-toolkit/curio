"""The picture of a collection's file is read of a file the read takes
open: it is opened once by the server, without following a link, and
handed to the read's process, which reads it as a file open to read and
opens nothing by its name.

The tests that take ``read_children`` (conftest.py) read in the children of
a zygote of the suite's own, whose isolation is on. Nothing this change adds
is imported before a test reads, so a checkout without it fails each test on
its own.
"""
from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
STORAGE = REPO / "docs" / "examples" / "data" / "storage"

#: The colour of the pictures the tests draw.
GREEN = (30, 200, 30)


def _a_picture(path, size=(640, 480)):
    """A PNG of one colour, :data:`GREEN`, at *path*."""
    from PIL import Image

    Image.new("RGB", size, GREEN).save(path, "PNG")
    os.chmod(path, 0o644)
    return path


def test_a_thumbnail_is_drawn_in_a_child_from_the_file_handed_to_it(read_children):
    """The read ``media.thumbnail`` of a file the read takes open is made in
    a child, which is handed that file and draws its picture: a JPEG at most
    384 pixels on a side, of the file's own colour."""
    from PIL import Image

    from utk_curio.sandbox.reads import held_file, read

    folder = read_children.folder / "pictures"
    folder.mkdir()
    picture = _a_picture(folder / "green.png")

    result = read(
        "media.thumbnail", [held_file(str(picture), str(folder))], {"kind": "image"},
        isolation=read_children.config,
    )
    try:
        with result.open(result.files[0]) as handle:
            drawn = handle.read()
    finally:
        result.close()

    assert read_children.reads() == ["media.thumbnail"], "no child drew the picture"
    with Image.open(io.BytesIO(drawn)) as thumbnail:
        assert thumbnail.format == "JPEG" and max(thumbnail.size) <= 384, (thumbnail.format, thumbnail.size)
        red, green, _blue = thumbnail.convert("RGB").getpixel((thumbnail.width // 2, thumbnail.height // 2))
    assert green > red, "the picture drawn is not the file's"


def test_a_server_with_isolation_on_opens_no_image_video_or_recording_itself(monkeypatch, tmp_path):
    """With its isolation on, the sandbox's own opening of an image, a video
    or a recording is refused (``geo_open.ReadInAChild``), so a picture is
    drawn in a read's process alone: no decoder is reached here."""
    import av
    from PIL import Image

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open, media

    picture = _a_picture(tmp_path / "green.png", size=(8, 8))
    opened = []

    def noted(name, real):
        def opening(*args, **kwargs):
            opened.append(name)
            return real(*args, **kwargs)
        return opening

    monkeypatch.setattr(Image, "open", noted("an image", Image.open))
    monkeypatch.setattr(av, "open", noted("a video or a recording", av.open))
    monkeypatch.setattr(api, "_isolation_state", ("isolation", "on"))

    for kind, path in (
        ("image", picture),
        ("video", STORAGE / "survey" / "2025" / "clip_01.mp4"),
        ("audio", STORAGE / "noise" / "sensor_01" / "20240501_060000.wav"),
    ):
        with pytest.raises(geo_open.ReadInAChild):
            media.drawn(kind, str(path))
    assert opened == [], f"opened here: {opened}"
