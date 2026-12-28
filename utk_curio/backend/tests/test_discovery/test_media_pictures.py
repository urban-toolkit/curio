"""The picture an agent sees of a collection's file (``media.picture``):
drawn by the sandbox's read ``media.picture`` as a thumbnail is drawn, never
in this process, which reads of the JPEG only its length, before the rest of
it, its first bytes and its header (``media.jpeg_size``). A file that is not
on this machine is not fetched.

The sandbox here is this process's (``_support/sandbox_reads.py``) with
isolation on, else the read is made here with isolation off.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support import sandbox_reads

REPO = Path(__file__).resolve().parents[4]
STORAGE = REPO / "docs" / "examples" / "data" / "storage"

#: A collection's file of each kind an agent sees a picture of: its kind, and
#: the example storage's file.
DRAWN = {
    "an-image": ("image", "survey/2024/IMG_0001.jpg"),
    "a-raster": ("raster", "orthos/2024/tile_0001.tif"),
    "a-video": ("video", "survey/2025/clip_01.mp4"),
    "a-recording": ("audio", "noise/sensor_01/20240501_060000.wav"),
}

#: An agent's bounds, as ``agents/domain/pictures.py`` reads them.
MAX_SIDE, MAX_BYTES = 1600, 1 << 20


def _found(kind, path):
    """The collection's file at *path*, a source's file read in place, of
    the kind *kind*."""
    from utk_curio.backend.app.discovery.application import media

    path = Path(path)
    row = media.IndexRow("a" * 16, path.name, path.suffix.lstrip("."), kind, path.stat().st_size, "0")
    return media.Located(dataset_id="d", row=row, local=path, provider=None)


def _reader():
    """The service an agent's read is made through: a source's file is read
    for its reader."""
    return SimpleNamespace(user_key="7")


def _a_jpeg(size, **options) -> bytes:
    from PIL import Image

    made = io.BytesIO()
    Image.new("RGB", size, (30, 200, 30)).save(made, "JPEG", **options)
    return made.getvalue()


def _isolation(monkeypatch, isolation) -> list:
    """This process's isolation *isolation*, ``on`` with the sandbox's
    ``/read`` answered here (``sandbox_reads.answered_here``): the kind of
    each read asked of the sandbox, with isolation on."""
    if isolation == "on":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        return sandbox_reads.answered_here(monkeypatch)
    monkeypatch.delenv("CURIO_ISOLATION", raising=False)
    return []


@pytest.mark.parametrize("drawn", sorted(DRAWN))
def test_an_agent_sees_each_kind_of_file_as_a_jpeg_its_header_measures(app, monkeypatch, drawn):
    """The picture an agent sees of an image, a raster, a video or a
    recording is a JPEG within an agent's bounds, whose size, as its header
    gives it, is the size the picture decodes to."""
    from PIL import Image

    from utk_curio.backend.app.discovery.application import media

    kind, relpath = DRAWN[drawn]
    _isolation(monkeypatch, "off")

    made = media.picture(_reader(), _found(kind, STORAGE / relpath), max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert made.startswith(media.JPEG_START) and len(made) <= MAX_BYTES
    with Image.open(io.BytesIO(made)) as picture:
        assert media.jpeg_size(made) == picture.size and max(picture.size) <= MAX_SIDE, picture.size


def test_with_isolation_on_an_agents_picture_is_drawn_by_the_sandbox(app, monkeypatch, tmp_path):
    """With isolation on, an agent's picture is drawn by the sandbox's read
    ``media.picture``, one read for the one picture, at 1,600 pixels on the
    longer side of a large image."""
    from PIL import Image

    from utk_curio.backend.app.discovery.application import media

    large = tmp_path / "large.png"
    Image.new("RGB", (3200, 2400), (30, 200, 30)).save(large, "PNG")
    asked = _isolation(monkeypatch, "on")

    made = media.picture(_reader(), _found("image", large), max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert asked == ["media.picture"], f"the reads the sandbox was asked for: {asked}"
    assert media.jpeg_size(made) == (1600, 1200)


@pytest.mark.parametrize("isolation", ["on", "off"])
def test_a_closer_look_is_of_the_part_an_agent_names_drawn_as_large(app, monkeypatch, tmp_path, isolation):
    """The part of a photo an agent names is drawn as large as a whole
    picture may be, with isolation on, by the sandbox's read, as off."""
    from PIL import Image

    from utk_curio.backend.app.discovery.application import media

    photo = Image.new("RGB", (1024, 512), (30, 200, 30))
    photo.paste((200, 30, 30), (512, 0, 640, 64))
    photo.save(tmp_path / "photo.png", "PNG")
    _isolation(monkeypatch, isolation)

    made = media.picture(_reader(), _found("image", tmp_path / "photo.png"), area=(0.5, 0, 0.625, 0.125),
                         max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert media.jpeg_size(made) == (1600, 800)
    with Image.open(io.BytesIO(made)) as picture:
        red, green, _blue = picture.convert("RGB").getpixel((800, 400))
    assert red > 150 and green < 90, "the picture drawn is not the part named"


@pytest.mark.parametrize("isolation", ["on", "off"])
def test_an_agents_picture_larger_than_its_bytes_is_refused_before_it_is_read(app, monkeypatch, tmp_path, isolation):
    """A picture whose read drew more bytes than the agent's bound is
    refused, in words that say so, with isolation on as with it off: the
    length of the copy this process keeps of it is checked first, and that
    copy is never read back."""
    import builtins

    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.reads import media as sandbox_media

    _isolation(monkeypatch, isolation)
    limit = 4096

    def drawn_past_the_limit(_kind, _source, path, **_options):
        with open(path, "wb") as made:
            made.write(media.JPEG_START + bytes(limit))

    monkeypatch.setattr(sandbox_media, "write_picture", drawn_past_the_limit)
    read_back = []
    real_read_bytes, real_path_open = Path.read_bytes, Path.open

    def the_kept_copy(file) -> bool:
        if not isinstance(file, (str, os.PathLike)):
            return False
        path = Path(file)
        return path.name == media.PICTURE_COPY and path.parent.parent.name == "read-inbox"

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
    monkeypatch.setattr(media, "open", opened, raising=False)

    with pytest.raises(media.MediaUnavailable, match=f"larger than {limit} bytes"):
        media.picture(_reader(), _found("image", STORAGE / DRAWN["an-image"][1]), max_side=MAX_SIDE, max_bytes=limit)

    assert read_back == [], "the picture drawn was read before its length was checked"


@pytest.mark.parametrize("drawn, refused", [
    (b"GIF89a, not a JPEG", "not a JPEG"),
    (_a_jpeg((2000, 8)), "at most 1600 pixels on a side"),
    (_a_jpeg((8, 1601), progressive=True), "at most 1600 pixels on a side"),
    (b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes(8), "at most 1600 pixels on a side"),
], ids=["no-jpeg", "too-wide", "too-tall-progressive", "no-frame-header"])
def test_an_agents_picture_that_is_no_jpeg_within_its_side_is_refused_by_its_header(
    app, monkeypatch, drawn, refused,
):
    """A picture a read drew that is no JPEG, that has no frame header, or
    whose header gives more pixels on a side than the agent's bound, is
    refused, read from its first bytes and its header: nothing decodes it
    here."""
    from PIL import Image

    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.reads import media as sandbox_media

    _isolation(monkeypatch, "off")

    def drawn_as_given(_kind, _source, path, **_options):
        with open(path, "wb") as made:
            made.write(drawn)

    monkeypatch.setattr(sandbox_media, "write_picture", drawn_as_given)
    decoded = []
    real_open = Image.open
    monkeypatch.setattr(Image, "open", lambda *args, **kwargs: decoded.append(args) or real_open(*args, **kwargs))

    with pytest.raises(media.MediaUnavailable, match=refused):
        media.picture(_reader(), _found("image", STORAGE / DRAWN["an-image"][1]), max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert decoded == [], "the picture drawn was decoded here"


@pytest.mark.parametrize("at", [2.0, -1, float("nan"), True])
def test_a_time_that_names_no_videos_frame_is_refused_before_anything_is_read(app, monkeypatch, at):
    """A time names a video's frame, a number of seconds from 0: given for
    an image, or as anything else for a video, it is refused before the
    sandbox is asked for anything."""
    from utk_curio.backend.app.discovery.application import media

    asked = _isolation(monkeypatch, "on")
    kind, relpath = DRAWN["an-image"] if at == 2.0 else DRAWN["a-video"]

    with pytest.raises(media.MediaUnavailable, match="names a frame of a video"):
        media.picture(_reader(), _found(kind, STORAGE / relpath), at=at, max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert asked == [], f"the sandbox was asked for: {asked}"


def test_an_agent_sees_a_videos_frame_at_the_time_it_names(app, monkeypatch):
    """A video's frame at a time is drawn by the read for that time."""
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.reads import media as sandbox_media

    _isolation(monkeypatch, "off")
    asked = []
    real = sandbox_media.write_picture

    def noted(kind, source, path, *, at=None, area=None):
        asked.append((at, area))
        return real(kind, source, path, at=at, area=area)

    monkeypatch.setattr(sandbox_media, "write_picture", noted)

    made = media.picture(_reader(), _found("video", STORAGE / DRAWN["a-video"][1]), at=0.5,
                         max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert asked == [(0.5, None)] and made.startswith(media.JPEG_START)


def test_an_agents_picture_of_a_bucket_file_not_on_this_machine_fetches_nothing(app, monkeypatch):
    """A bucket's file that is not on this machine is refused, in words
    that say to cache the collection's files first, and nothing is fetched
    or read, where its thumbnail would fetch it."""
    from utk_curio.backend.app.discovery.application import media

    asked = _isolation(monkeypatch, "on")
    fetched = []
    bucket = SimpleNamespace(open=lambda *args, **kwargs: fetched.append(args))
    row = media.IndexRow("a" * 16, "photos/IMG_0001.jpg", "jpg", "image", 1024, "0")
    found = media.Located(dataset_id="d", row=row, local=None, provider=bucket)

    with pytest.raises(media.MediaUnavailable, match="cache the collection's files first") as refused:
        media.picture(_reader(), found, max_side=MAX_SIDE, max_bytes=MAX_BYTES)

    assert refused.value.status == 415
    assert (fetched, asked) == ([], []), (fetched, asked)


@pytest.mark.parametrize("case", ["baseline", "progressive", "with-exif", "with-fill-bytes"])
def test_a_jpegs_header_gives_its_size(case):
    """``jpeg_size`` reads the size a JPEG's frame header gives, past the
    segments before it, as Pillow writes them, without decoding it."""
    from PIL import Image

    from utk_curio.backend.app.discovery.application import media

    if case == "with-exif":
        exif = Image.Exif()
        exif[0x010E] = "a description long enough to fill a segment of its own " * 20
        made = _a_jpeg((321, 123), exif=exif.tobytes())
    else:
        made = _a_jpeg((321, 123), progressive=case == "progressive")
    if case == "with-fill-bytes":
        made = made[:2] + b"\xff\xff\xff" + made[2:]

    assert media.jpeg_size(made) == (321, 123)


@pytest.mark.parametrize("made", [
    b"", b"\xff\xd8", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xda\x00\x08" + bytes(8), b"\xff\xd8\xff\xc0\x00\x11\x08",
    b"\xff\xd8\xff\xe0\x00\x01", b"\xff\xd8\x00\x00",
], ids=["empty", "its-start-alone", "a-png", "a-scan-first", "a-header-cut-short", "a-length-too-short", "no-marker"])
def test_a_jpeg_whose_header_does_not_give_its_size_has_none(made):
    from utk_curio.backend.app.discovery.application import media

    assert media.jpeg_size(made) is None


def _with_a_thumbnail(jpeg: bytes) -> bytes:
    """*jpeg* with a whole JPEG of its own in a segment before its frame
    header, as a camera keeps a photo's thumbnail."""
    held = b"Exif\0\0" + _a_jpeg((16, 12))
    return jpeg[:2] + b"\xff\xe1" + (len(held) + 2).to_bytes(2, "big") + held + jpeg[2:]


@pytest.mark.parametrize("make, whole", [
    (lambda jpeg: jpeg, True),
    (lambda jpeg: jpeg + b"a phone's second picture", True),
    (_with_a_thumbnail, True),
    (lambda jpeg: jpeg[:-2], False),
    (lambda jpeg: _with_a_thumbnail(jpeg)[:-2], False),
    (lambda jpeg: b"\x89PNG\r\n\x1a\n\xff\xd9", False),
], ids=["as-made", "bytes-after-its-end", "a-thumbnail", "cut-short", "cut-short-after-a-thumbnail", "a-png"])
def test_a_jpeg_is_whole_when_it_holds_its_own_end_mark(make, whole):
    """``jpeg_is_whole`` takes the end mark after a JPEG's own frame header,
    never that of a thumbnail before it."""
    from utk_curio.backend.app.discovery.application import media

    assert media.jpeg_is_whole(make(_a_jpeg((321, 123)))) is whole
