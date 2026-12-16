"""The picture of a collection's file and what a collection's files say of
themselves are read of files the read takes open: each is opened once by the
server, without following a link, and handed to the read's process, which
reads it as a file open to read and opens nothing by its name.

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


def _a_raster(path):
    """A GeoTIFF of one band, 4 cells by 4, in EPSG:32616, whose no-data
    value is NaN."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32", nodata=float("nan"),
        crs="EPSG:32616", transform=from_origin(447000.0, 4641000.0, 1.0, 1.0),
    ) as target:
        target.write(np.ones((1, 4, 4), dtype="float32"))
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


def _a_picture_of_two_names(folder):
    """A picture, ``green.png`` in *folder*, given a second name,
    ``also-green.png``, that only its owner may read, so it is no fixed copy
    (``exec_folders.fixed_copy``)."""
    picture = _a_picture(folder / "green.png", size=(64, 48))
    os.chmod(picture, 0o600)
    os.link(picture, folder / "also-green.png")
    return picture


def _read_for_the_account_of(monkeypatch, uid):
    """Each read made where node code runs confined as an execution account
    that owns none of the test's files, its child switched to *uid*, the
    system account of the account it is made for
    (``runner.read_identity``)."""
    from utk_curio.sandbox.isolation import exec_folders, runner

    def identity(config, user_key=None, library_keys=None):
        return {"uid": uid, "gid": os.getgid(), "groups": []}

    monkeypatch.setattr(exec_folders, "confined_uid", lambda: os.getuid() + 1)
    monkeypatch.setattr(runner, "read_identity", identity)


def test_an_accounts_own_file_of_two_names_is_drawn_for_it(read_children, monkeypatch):
    """Where each account runs as a system account of its own, the
    thumbnail of a file of two names that the account the read is made for
    owns, as the start's hand-over leaves a file whose names are all in its
    folders, is drawn: the file is checked against that account, and the
    way to it against the execution account."""
    from PIL import Image

    from utk_curio.sandbox.reads import held_file, read

    folder = read_children.folder / "pictures"
    folder.mkdir()
    picture = _a_picture_of_two_names(folder)
    _read_for_the_account_of(monkeypatch, os.stat(picture).st_uid)

    result = read(
        "media.thumbnail", [held_file(str(picture), str(folder))], {"kind": "image"},
        isolation=read_children.config, user_key="7",
    )
    try:
        with result.open(result.files[0]) as handle:
            drawn = handle.read()
    finally:
        result.close()

    assert read_children.reads() == ["media.thumbnail"], "no child drew the picture"
    with Image.open(io.BytesIO(drawn)) as thumbnail:
        assert thumbnail.format == "JPEG", thumbnail.format


def test_a_file_of_two_names_the_account_does_not_own_is_not_read_for_it(read_children, monkeypatch):
    """The control: a file of two names that the account the read is made
    for does not own, and that is no fixed copy, is refused, 422
    ``unreadable``, before any child reads it."""
    from utk_curio.sandbox.reads import ReadRefused, held_file, read

    folder = read_children.folder / "pictures"
    folder.mkdir()
    picture = _a_picture_of_two_names(folder)
    _read_for_the_account_of(monkeypatch, os.stat(picture).st_uid + 2)

    with pytest.raises(ReadRefused) as refused:
        read(
            "media.thumbnail", [held_file(str(picture), str(folder))], {"kind": "image"},
            isolation=read_children.config, user_key="7",
        )

    assert (refused.value.status, refused.value.code) == (422, "unreadable"), str(refused.value)
    assert read_children.reads() == [], "a child read the file"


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
        with pytest.raises(geo_open.ReadInAChild):
            media.probe(kind, str(path))
    assert opened == [], f"opened here: {opened}"


def test_a_collections_files_are_described_in_one_child(read_children):
    """The read ``collection.probe`` of several files the read takes open is
    made in one child, which describes each as the kind it is given at its
    place: a picture's size; a raster's system, its label, its footprint,
    and a no-data value that is no finite number as its text; and why a
    file whose bytes are not its kind was not read."""
    from utk_curio.sandbox.reads import held_file, read

    folder = read_children.folder / "collection"
    folder.mkdir()
    _a_picture(folder / "a.png", size=(64, 48))
    _a_raster(folder / "b.tif")
    (folder / "c.jpg").write_bytes(b"plain text, not an image")
    os.chmod(folder / "c.jpg", 0o644)
    names = ["a.png", "b.tif", "c.jpg"]

    result = read(
        "collection.probe", [held_file(str(folder / name), str(folder)) for name in names],
        {"kinds": ["image", "raster", "image"]}, isolation=read_children.config,
    )
    try:
        details = result.json["details"]
    finally:
        result.close()

    assert read_children.reads() == ["collection.probe"], "the files were not described in one child"
    assert (details[0]["width"], details[0]["height"]) == (64, 48), details[0]
    assert (details[1]["crs"], details[1]["crs_label"]) == ("EPSG:32616", "EPSG:32616"), details[1]
    assert details[1]["nodata"] == "nan" and len(details[1]["geometry"]) == 4, details[1]
    assert "Curio reads" in details[2]["probe_error"], details[2]


def test_a_read_takes_at_most_64_files_open(monkeypatch, tmp_path):
    """A read of more files than it may take open is refused, 400
    ``too-many-files``, before any of them is opened."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import MAX_HELD_FILES, ReadRefused, held_file

    picture = _a_picture(tmp_path / "a.png", size=(8, 8))
    opened = []
    real = reads.open_held
    monkeypatch.setattr(
        reads, "open_held",
        lambda path, beneath, account=None: opened.append(path) or real(path, beneath, account=account),
    )
    many = MAX_HELD_FILES + 1

    with pytest.raises(ReadRefused) as refused:
        reads.read("collection.probe", [held_file(str(picture), str(tmp_path))] * many, {"kinds": ["image"] * many})

    assert MAX_HELD_FILES == 64
    assert (refused.value.status, refused.value.code) == (400, "too-many-files")
    assert opened == [], "a file was opened"


def _still_open(held):
    """Which of *held*, ``(descriptor, device, inode)`` as each file was
    taken open, still holds that file in this process."""
    still = []
    for fd, device, inode in held:
        try:
            status = os.fstat(fd)
        except OSError:
            continue
        if (status.st_dev, status.st_ino) == (device, inode):
            still.append(fd)
    return still


def test_the_files_a_read_takes_open_are_closed_when_it_ends_or_one_is_refused(monkeypatch, tmp_path):
    """Each file a read takes open is closed once the read ends; and when
    one of its files cannot be taken open, a link here, the read is refused,
    422, and each file taken open before it is closed then."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import ReadRefused, held_file

    folder = tmp_path / "collection"
    folder.mkdir()
    for name in ("a.png", "b.png"):
        _a_picture(folder / name, size=(8, 8))
    (folder / "c.png").symlink_to(folder / "a.png")
    held = []
    real = reads.open_held

    def taken_open(path, beneath, *, account=None):
        fd = real(path, beneath, account=account)
        status = os.fstat(fd)
        held.append((fd, status.st_dev, status.st_ino))
        return fd

    monkeypatch.setattr(reads, "open_held", taken_open)

    def files(*names):
        return [held_file(str(folder / name), str(folder)) for name in names]

    result = reads.read("collection.probe", files("a.png", "b.png"), {"kinds": ["image", "image"]})
    result.close()
    after_the_read, read_held = _still_open(held), list(held)
    held.clear()
    with pytest.raises(ReadRefused) as refused:
        reads.read("collection.probe", files("a.png", "b.png", "c.png"), {"kinds": ["image"] * 3})

    assert (len(read_held), after_the_read) == (2, []), "a file the read took open is still open once it ended"
    assert (refused.value.status, refused.value.code) == (422, "unreadable"), str(refused.value)
    assert (len(held), _still_open(held)) == (2, []), "a file taken open before the one refused is still open"


def test_the_64_files_a_read_takes_open_are_closed_when_it_raises(monkeypatch, tmp_path):
    """A read of the most files it may take open, 64, holds each of them
    open while it reads; and when the read raises once every one is open,
    its error is the read's answer and each of the 64 is closed then."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import MAX_HELD_FILES, ReadRefused, held_file, kinds

    folder = tmp_path / "collection"
    folder.mkdir()
    names = [f"{index:02d}.png" for index in range(MAX_HELD_FILES)]
    for name in names:
        _a_picture(folder / name, size=(8, 8))
    held, open_while_it_read = [], []
    real = reads.open_held

    def taken_open(path, beneath, *, account=None):
        fd = real(path, beneath, account=account)
        status = os.fstat(fd)
        held.append((fd, status.st_dev, status.st_ino))
        return fd

    def raising(values, options, folder):
        open_while_it_read.extend(_still_open(held))
        raise RuntimeError("the read raised with every file open")

    monkeypatch.setattr(reads, "open_held", taken_open)
    monkeypatch.setitem(kinds.KINDS, "collection.probe", raising)

    with pytest.raises(ReadRefused) as refused:
        reads.read(
            "collection.probe", [held_file(str(folder / name), str(folder)) for name in names],
            {"kinds": ["image"] * MAX_HELD_FILES},
        )

    assert MAX_HELD_FILES == 64
    assert (refused.value.status, refused.value.code) == (500, "RuntimeError"), str(refused.value)
    assert "the read raised with every file open" in str(refused.value), str(refused.value)
    assert (len(held), len(open_while_it_read)) == (64, 64), "the read did not hold its 64 files open while it read"
    assert _still_open(held) == [], "a file the read took open is still open once it raised"


#: The errors of an open that cannot be made now, by name: out of open files
#: or of memory, or a bucket's mount gone.
NOT_OPENED_NOW = ("EMFILE", "ENFILE", "ENOMEM", "ENOTCONN")


def _failing_with(error):
    """An open that fails with the error named *error*, and its words."""
    import errno

    number = getattr(errno, error)

    def opening(*_args, **_kwargs):
        raise OSError(number, os.strerror(number))

    return opening, os.strerror(number)


def _a_result_left(folder):
    """*folder*, holding the manifest a read's process leaves when it ends
    as it should, of a read that made no file."""
    from utk_curio.sandbox.isolation.child import RESULT_FILENAME

    folder.mkdir()
    (folder / RESULT_FILENAME).write_text('{"ok": true, "json": {}, "files": []}', encoding="utf-8")
    return folder


@pytest.mark.parametrize("error", NOT_OPENED_NOW)
def test_a_file_or_a_result_a_read_cannot_open_now_refuses_it_503(monkeypatch, tmp_path, error):
    """A file a read takes open, and the manifest its process left, that
    cannot be opened now, out of open files or of memory, or a bucket's
    mount gone, refuse the read 503 ``runner-unavailable``: it says nothing
    of the file, and asking again later can make it. The words name the
    file and the error alone. Both opens are this server's own, so an
    ``ENOMEM`` there is not marked as a read that ran out of memory: the
    refusal's ``meta`` is empty."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util import output_files

    picture = _a_picture(tmp_path / "a.png", size=(8, 8))
    folder = _a_result_left(tmp_path / "read")
    failing, words = _failing_with(error)

    with monkeypatch.context() as patched:
        patched.setattr(exec_folders, "open_base", failing)
        with pytest.raises(reads.ReadRefused) as held:
            reads.open_held(str(picture), str(tmp_path))
    assert (held.value.status, held.value.code) == (503, "runner-unavailable"), str(held.value)
    assert str(held.value) == f"a.png could not be opened now: {words}"
    assert held.value.meta is None, held.value.meta

    with monkeypatch.context() as patched:
        patched.setattr(output_files, "open_regular_file", failing)
        with pytest.raises(reads.ReadRefused) as result:
            reads.read_result(str(folder))
    assert (result.value.status, result.value.code) == (503, "runner-unavailable"), str(result.value)
    assert str(result.value) == f"This read's result could not be opened now: {words}"
    assert result.value.meta is None, result.value.meta


def test_a_file_or_a_result_a_read_cannot_open_for_a_reason_of_its_own_is_not_refused_503(monkeypatch, tmp_path):
    """A file a read takes open that cannot be opened for a reason of its
    own, a permission here, refuses the read 422 ``unreadable``, and a
    manifest that cannot be read, an input or output error here, ends the
    read without a result (``reads.ReadFailed``): neither is a read that
    cannot be made now."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util import output_files

    picture = _a_picture(tmp_path / "a.png", size=(8, 8))
    folder = _a_result_left(tmp_path / "read")

    with monkeypatch.context() as patched:
        patched.setattr(exec_folders, "open_base", _failing_with("EACCES")[0])
        with pytest.raises(reads.ReadRefused) as held:
            reads.open_held(str(picture), str(tmp_path))
    assert (held.value.status, held.value.code) == (422, "unreadable"), str(held.value)

    with monkeypatch.context() as patched:
        patched.setattr(output_files, "open_regular_file", _failing_with("EIO")[0])
        with pytest.raises(reads.ReadFailed):
            reads.read_result(str(folder))
