"""The pictures an agent sees, drawn by the sandbox's reads: ``media.picture``
of a collection's file, as its thumbnail is drawn but larger, and
``artifact.raster_picture`` of a raster a node returned, through
``/raster-picture``, which reads it as ``/raster`` does.

Each is a JPEG at most ``media.PICTURE_EDGE`` pixels on a side and
``media.PICTURE_BYTES`` long. A raster's and a video's size are read from
their header and refused past ``media.MAX_THUMB_SOURCE_PIXELS``, as an
image's is, before any of it is read; a video's frame is the one shown at
the time asked, decoded forward from the keyframe before it, and a time past
its end is refused.

The modules this exercises are imported inside each test, so a checkout
without them fails each test on its own."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
STORAGE = REPO / "docs" / "examples" / "data" / "storage"

#: The colour of the pictures the tests draw.
GREEN = (30, 200, 30)

#: The header a read's session comes in.
SESSION = "X-Curio-Session"

#: A collection's file of each kind a picture is drawn of: its kind, and the
#: example storage's file.
DRAWN = {
    "an-image": ("image", "survey/2024/IMG_0001.jpg"),
    "a-raster": ("raster", "orthos/2024/tile_0001.tif"),
    "a-video": ("video", "survey/2025/clip_01.mp4"),
    "a-recording": ("audio", "noise/sensor_01/20240501_060000.wav"),
}

#: The clip the tests write (:func:`_a_clip`): its frames, its frame rate,
#: and how much greyer each frame is than the one before.
FRAMES, RATE, STEP = 20, 10, 12


def _a_picture(path, size=(640, 480)):
    """A PNG of one colour, :data:`GREEN`, at *path*."""
    from PIL import Image

    Image.new("RGB", size, GREEN).save(path, "PNG")
    os.chmod(path, 0o644)
    return path


def _a_raster(path, size=(4, 4)):
    """A GeoTIFF of one band, *size* cells, in EPSG:32616, each cell its
    place in the raster."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    width, height = size
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=1, dtype="float32",
        crs="EPSG:32616", transform=from_origin(447000.0, 4641000.0, 1.0, 1.0),
    ) as target:
        target.write(np.arange(width * height, dtype="float32").reshape(1, height, width))
    os.chmod(path, 0o644)
    return path


def _a_clip(path):
    """A clip of :data:`FRAMES` frames at :data:`RATE` a second, 64 by 48
    pixels, frame *i* grey at :data:`STEP` times *i*, whose one keyframe is
    its first: every other frame is decoded forward from it. Its encoder
    starts no new keyframe at a change of grey (``sc_threshold``)."""
    import av
    import numpy as np

    keyframes = 0
    with av.open(str(path), "w") as out:
        stream = out.add_stream(
            "mpeg4", rate=RATE, options={"g": str(FRAMES * 10), "sc_threshold": "1000000000"},
        )
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 64, 48, "yuv420p"
        for index in [*range(FRAMES), None]:
            frame = None if index is None else av.VideoFrame.from_ndarray(
                np.full((48, 64, 3), STEP * index, dtype=np.uint8), format="rgb24",
            )
            for packet in stream.encode(frame):
                keyframes += bool(packet.is_keyframe)
                out.mux(packet)
    os.chmod(path, 0o644)
    assert keyframes == 1, f"the clip has {keyframes} keyframes"
    return path


def _drawn(read_kind, kind, path, *, by_path=False, **options):
    """The JPEG the read *read_kind* draws of the *kind* file at *path*,
    taken open below its folder, or named *by_path* alone, in this
    process."""
    from utk_curio.sandbox.reads import file, held_file, read

    source = file(str(path)) if by_path else held_file(str(path), str(Path(path).parent))
    result = read(read_kind, [source], {"kind": kind, **options})
    try:
        with result.open(result.files[0]) as handle:
            return handle.read()
    finally:
        result.close()


def _picture(kind, path, **options):
    return _drawn("media.picture", kind, path, **options)


def _grey(made) -> int:
    """The grey of the middle of the JPEG *made*."""
    from PIL import Image

    with Image.open(io.BytesIO(made)) as picture:
        return picture.convert("L").getpixel((picture.width // 2, picture.height // 2))


def _frame_shown(made) -> int:
    """The frame of the clip (:func:`_a_clip`) the JPEG *made* shows: the
    one whose grey is nearest the grey of its middle."""
    grey = _grey(made)
    return min(range(FRAMES), key=lambda index: abs(grey - STEP * index))


def _size(made) -> tuple:
    from PIL import Image

    with Image.open(io.BytesIO(made)) as picture:
        assert picture.format == "JPEG", picture.format
        return picture.size


def _decodes_watched(monkeypatch) -> list:
    """Each decode of a video's frames from now on (``media.open_container``),
    in order; each is still made."""
    from utk_curio.sandbox.reads import media

    decoded, real = [], media.open_container

    class Watched:
        def __init__(self, container):
            self._container = container

        def __enter__(self):
            self._container.__enter__()
            return self

        def __exit__(self, *exc):
            return self._container.__exit__(*exc)

        def decode(self, *args, **kwargs):
            decoded.append("a decode")
            return self._container.decode(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._container, name)

    monkeypatch.setattr(media, "open_container", lambda source, kind: Watched(real(source, kind)))
    return decoded


def _cells_watched(monkeypatch) -> list:
    """Each read of a raster's cells from now on (``media.open_raster``), in
    order; each is still made."""
    from utk_curio.sandbox.reads import media

    read_cells, real = [], media.open_raster

    class Watched:
        def __init__(self, dataset):
            self._dataset = dataset

        def __enter__(self):
            self._dataset.__enter__()
            return self

        def __exit__(self, *exc):
            return self._dataset.__exit__(*exc)

        def read(self, *args, **kwargs):
            read_cells.append("a read")
            return self._dataset.read(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._dataset, name)

    monkeypatch.setattr(media, "open_raster", lambda source: Watched(real(source)))
    return read_cells


# -- a collection's file (media.picture) --------------------------------------


@pytest.mark.parametrize("drawn", sorted(DRAWN))
def test_an_agent_sees_each_kind_of_file_as_a_jpeg_within_its_bounds(drawn):
    """The picture an agent sees of an image, a raster, a video or a
    recording is a JPEG at most 1,600 pixels on a side and 1 MB long."""
    from utk_curio.sandbox.reads import media

    kind, relpath = DRAWN[drawn]

    made = _picture(kind, STORAGE / relpath)

    assert (media.PICTURE_EDGE, media.PICTURE_BYTES, media.MAX_THUMB_SOURCE_PIXELS) == (1600, 1 << 20, 64_000_000)
    assert len(made) <= media.PICTURE_BYTES and max(_size(made)) <= media.PICTURE_EDGE, (len(made), _size(made))


def test_an_agent_sees_a_large_image_at_1600_pixels_where_its_thumbnail_has_384(tmp_path):
    """A large image is drawn for an agent at 1,600 pixels on its longer
    side, its shape kept, and its colour its own; its thumbnail at 384."""
    large = _a_picture(tmp_path / "large.png", size=(3200, 2400))

    made = _picture("image", large)

    assert _size(made) == (1600, 1200)
    assert max(_size(_drawn("media.thumbnail", "image", large))) == 384
    from PIL import Image

    with Image.open(io.BytesIO(made)) as picture:
        red, green, _blue = picture.convert("RGB").getpixel((800, 600))
    assert green > red, "the picture drawn is not the file's"


def test_an_agent_sees_a_videos_frame_at_the_time_it_asks_decoded_forward_from_its_keyframe(tmp_path):
    """A video's frame at a time is the last frame shown at or before it,
    decoded forward from the keyframe before it, here the clip's first:
    between two frames, the earlier; at a frame's own time, that frame; at
    the duration the video's header gives, its last frame."""
    from utk_curio.sandbox.reads import media

    clip = _a_clip(tmp_path / "clip.mp4")
    duration = media.probe_video(str(clip))["duration_s"]
    asked = {1.25: 12, 0.7: 7, (FRAMES - 1) / RATE: FRAMES - 1, duration: FRAMES - 1}

    shown = {at: _frame_shown(_picture("video", clip, at=at)) for at in asked}

    assert abs(duration - FRAMES / RATE) <= 1 / RATE, f"the clip's header gives {duration} seconds"
    assert shown == asked, f"the frames shown at each time, by their number: {shown}"


def test_with_no_time_an_agent_sees_the_frame_the_videos_poster_shows(tmp_path):
    """With no time, an agent's picture of a video is the frame its
    thumbnail, the poster, shows."""
    clip = _a_clip(tmp_path / "clip.mp4")

    picture = _frame_shown(_picture("video", clip))
    poster = _frame_shown(_drawn("media.thumbnail", "video", clip))

    assert picture == poster, (picture, poster)


def test_a_time_past_a_videos_end_is_refused_before_a_frame_is_decoded(tmp_path, monkeypatch):
    """A time past the duration a video's header gives is refused, 415
    ``no-picture``, in words that say how long the video is, and no frame
    is decoded."""
    from utk_curio.sandbox.reads import ReadRefused

    clip = _a_clip(tmp_path / "clip.mp4")
    decoded = _decodes_watched(monkeypatch)
    past_the_end = FRAMES / RATE + 0.5

    with pytest.raises(ReadRefused) as refused:
        _picture("video", clip, at=past_the_end)

    assert (refused.value.status, refused.value.code) == (415, "no-picture"), str(refused.value)
    assert f"seconds long: it has no frame at {past_the_end:g} seconds" in str(refused.value), str(refused.value)
    assert decoded == [], "a frame was decoded"


@pytest.mark.parametrize("kind, at", [
    ("image", 1.0), ("audio", 0), ("video", -1), ("video", float("nan")), ("video", float("inf")),
    ("video", True), ("video", "2"),
])
def test_a_time_that_names_no_videos_frame_is_refused(tmp_path, kind, at):
    """A time is a number of seconds from 0, and only a video takes one: any
    other is refused, 400 ``bad-read``, before the file is read."""
    from utk_curio.sandbox.reads import ReadRefused

    with pytest.raises(ReadRefused) as refused:
        _picture(kind, _a_picture(tmp_path / "green.png"), at=at)

    assert (refused.value.status, refused.value.code) == (400, "bad-read"), str(refused.value)


#: The colour of the part of a picture the closer looks below are at.
RED = (200, 30, 30)


def _colour(made, at=(0.5, 0.5)) -> tuple:
    """The colour of the JPEG *made* at *at*, fractions of its size."""
    from PIL import Image

    with Image.open(io.BytesIO(made)) as picture:
        return picture.convert("RGB").getpixel((int(at[0] * (picture.width - 1)), int(at[1] * (picture.height - 1))))


def _is_red(colour) -> bool:
    return colour[0] > 150 and colour[1] < 90


def test_a_closer_look_is_cut_from_the_files_own_pixels_and_drawn_as_large_as_the_whole(tmp_path):
    """Of a photo 3,200 pixels wide, columns one pixel wide each, black and
    white by turns, fill a square of 100: in the whole picture, drawn at half
    the size, they are one grey. The closer look at that square is drawn
    1,600 pixels on a side from the file's own pixels, where each column
    still shows."""
    from PIL import Image

    photo = Image.new("RGB", (3200, 2400), GREEN)
    for column in range(100):
        photo.paste((0, 0, 0) if column % 2 else (255, 255, 255), (1600 + column, 600, 1601 + column, 700))
    photo.save(tmp_path / "photo.png", "PNG")

    whole = _picture("image", tmp_path / "photo.png")
    closer = _picture("image", tmp_path / "photo.png", area=[0.5, 0.25, 0.53125, 1 / 4 + 100 / 2400])

    assert _size(whole) == (1600, 1200) and _size(closer) == (1600, 1600)
    with Image.open(io.BytesIO(closer)) as picture:
        row = [picture.convert("L").getpixel((x, 800)) for x in range(8, 1600, 16)]
    assert min(row) < 60 and max(row) > 195, (min(row), max(row))
    assert all((one > 128) != (after > 128) for one, after in zip(row, row[1:])), row


def test_a_closer_look_is_at_the_picture_as_it_is_seen_when_a_camera_was_held_on_its_side(tmp_path):
    """The file's pixels lie on their side and its EXIF says so: the area
    names a part of the upright picture."""
    from PIL import Image

    upright = Image.new("RGB", (200, 400), GREEN)
    upright.paste(RED, (0, 0, 100, 100))
    exif = Image.Exif()
    exif[0x0112] = 6  # turned a quarter clockwise to be seen
    upright.transpose(Image.Transpose.ROTATE_90).save(tmp_path / "photo.jpg", "JPEG", quality=95, exif=exif)

    whole = _picture("image", tmp_path / "photo.jpg")
    closer = _picture("image", tmp_path / "photo.jpg", area=[0, 0, 0.5, 0.25])

    assert _size(whole) == (200, 400) and _is_red(_colour(whole, (0.2, 0.1)))
    assert _size(closer) == (1600, 1600)
    assert all(_is_red(_colour(closer, at)) for at in ((0.05, 0.05), (0.5, 0.5), (0.95, 0.95)))


def test_a_closer_look_at_a_jpeg_of_more_pixels_than_a_picture_is_drawn_from_is_decoded_smaller(tmp_path, monkeypatch):
    """JPEG decodes at a half or a quarter of its size, which keeps a large
    photo's closer look within the bound its whole picture keeps."""
    from PIL import Image

    from utk_curio.sandbox.reads import ReadRefused, media

    photo = Image.new("RGB", (800, 600), GREEN)
    photo.paste(RED, (0, 0, 200, 150))
    photo.save(tmp_path / "photo.jpg", "JPEG", quality=95)
    photo.save(tmp_path / "photo.png", "PNG")
    monkeypatch.setattr(media, "MAX_THUMB_SOURCE_PIXELS", 300_000)

    assert _is_red(_colour(_picture("image", tmp_path / "photo.jpg", area=[0, 0, 0.25, 0.25])))
    with pytest.raises(ReadRefused) as refused:
        _picture("image", tmp_path / "photo.png", area=[0, 0, 0.25, 0.25])
    assert (refused.value.status, refused.value.code) == (415, "no-picture"), str(refused.value)


def test_a_closer_look_at_a_raster_a_video_and_a_recording(tmp_path):
    """The cells of a raster's part alone are read and stretched; a video's
    part is of the frame asked; a recording's, of its spectrogram."""
    raster = _picture("raster", _a_raster(tmp_path / "cells.tif"), area=[0.5, 0.5, 1, 1])
    # The four cells of its last quarter, 10, 11, 14 and 15, from dark to bright.
    assert _size(raster) == (1600, 1600)
    corners = [_colour(raster, at)[0] for at in ((0, 0), (1, 0), (0, 1), (1, 1))]
    assert corners == sorted(corners) and corners[0] < 30 and corners[-1] > 225, corners

    frame = _picture("video", _a_clip(tmp_path / "clip.mp4"), at=1.25, area=[0, 0, 0.5, 0.5])
    assert (_size(frame), _frame_shown(frame)) == ((1600, 1200), 12)

    kind, relpath = DRAWN["a-recording"]
    whole, start = (_picture(kind, STORAGE / relpath, **area) for area in ({}, {"area": [0, 0, 0.25, 1]}))
    assert _size(whole) == _size(start) == (1600, 533)
    assert whole != start, "the part drawn is the whole recording"


@pytest.mark.parametrize("area", [
    [0, 0, 1], [0, 0, 1, 1, 1], [0, 0, 1.2, 1], [-0.1, 0, 1, 1], [0.5, 0, 0.5, 1], [0, 0.8, 1, 0.2], ["0", 0, 1, 1],
    [0, 0, float("nan"), 1], [True, 0, 1, 1], "0,0,1,1", {"left": 0}, 0.5,
])
def test_an_area_that_bounds_no_part_of_a_picture_is_refused(tmp_path, area):
    """An area is four fractions from 0 to 1, the left before the right and
    the top before the bottom: any other is refused, 400 ``bad-read``."""
    from utk_curio.sandbox.reads import ReadRefused

    with pytest.raises(ReadRefused) as refused:
        _picture("image", _a_picture(tmp_path / "green.png"), area=area)

    assert (refused.value.status, refused.value.code) == (400, "bad-read"), str(refused.value)


def test_a_video_whose_header_gives_more_pixels_than_the_bound_is_refused_before_a_frame_is_decoded(
    tmp_path, monkeypatch,
):
    """A video whose header gives its frames more pixels than a picture is
    drawn from is refused, 415 ``no-picture``, with its size, and no frame
    is decoded; its thumbnail is drawn as before."""
    from utk_curio.sandbox.reads import ReadRefused, media

    clip = _a_clip(tmp_path / "clip.mp4")
    decoded = _decodes_watched(monkeypatch)
    monkeypatch.setattr(media, "MAX_THUMB_SOURCE_PIXELS", 64 * 48 - 1)

    with pytest.raises(ReadRefused) as refused:
        _picture("video", clip)

    assert (refused.value.status, refused.value.code) == (415, "no-picture"), str(refused.value)
    assert "64 by 48 pixels" in str(refused.value), str(refused.value)
    assert decoded == [], "a frame was decoded"
    assert _size(_drawn("media.thumbnail", "video", clip)) == (64, 48)


def test_a_raster_whose_header_gives_more_cells_than_the_bound_is_refused_before_it_is_read(tmp_path, monkeypatch):
    """A raster whose header gives more cells than a picture is drawn from is
    refused, 415 ``no-picture``, with its size, and none of its cells is
    read; its thumbnail is drawn as before."""
    from utk_curio.sandbox.reads import ReadRefused, media

    raster = _a_raster(tmp_path / "cells.tif")
    read_cells = _cells_watched(monkeypatch)
    monkeypatch.setattr(media, "MAX_THUMB_SOURCE_PIXELS", 15)

    with pytest.raises(ReadRefused) as refused:
        _picture("raster", raster)

    assert (refused.value.status, refused.value.code) == (415, "no-picture"), str(refused.value)
    assert "4 by 4 pixels" in str(refused.value), str(refused.value)
    assert read_cells == [], "the raster's cells were read"
    assert _size(_drawn("media.thumbnail", "raster", raster)) == (4, 4)


def _in_two_halves(path, left, right, size):
    """A GeoTIFF of one band at *path*, *size* cells, those of its left half
    *left* and the others *right*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    width, height = size
    cells = np.full((1, height, width), right, dtype="uint8")
    cells[:, :, :width // 2] = left
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=1, dtype="uint8", crs="EPSG:32616",
        transform=from_origin(447000.0, 4641000.0, 1.0, 1.0),
    ) as target:
        target.write(cells)
    os.chmod(path, 0o644)
    return path


@pytest.mark.parametrize("by_path", [True, False], ids=["by-its-path", "open"])
@pytest.mark.parametrize("read_kind", ["media.thumbnail", "media.picture"])
def test_a_raster_whose_tags_name_another_file_is_drawn_from_its_own(tmp_path, read_kind, by_path):
    """A raster larger than its picture, whose tags name another file for its
    smaller copies, is drawn from its own cells, dark and then bright, where
    the other's are bright and then dark: given to the read by its path, and
    as a file it takes open."""
    import rasterio
    from PIL import Image

    raster = _in_two_halves(tmp_path / "cells.tif", 50, 200, (3200, 400))
    other = _in_two_halves(tmp_path / "other.tif", 200, 50, (1600, 200))
    with rasterio.open(raster, "r+") as tagged:
        tagged.update_tags(ns="OVERVIEWS", OVERVIEW_FILE=str(other))

    made = _drawn(read_kind, "raster", raster, by_path=by_path)

    with Image.open(io.BytesIO(made)) as picture:
        grey = picture.convert("L")
        left, right = (grey.getpixel((grey.width * quarter // 4, grey.height // 2)) for quarter in (1, 3))
    assert left < 20 and right > 235, (left, right)


@pytest.mark.parametrize("read_kind", ["media.thumbnail", "media.picture"])
def test_a_jpeg_2000_cut_short_has_no_picture(tmp_path, monkeypatch, read_kind):
    """A JPEG 2000 raster is drawn, and one whose file is cut short is
    refused, 415 ``undrawable``, not drawn with black cells in place of those
    that do not decode. GDAL has threads of its own to decode them here, as on
    any machine of several CPUs, and tells rasterio of no error met there."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from utk_curio.sandbox.reads import ReadRefused

    monkeypatch.setenv("GDAL_NUM_THREADS", "4")
    raster = tmp_path / "tiles.jp2"
    with rasterio.open(
        raster, "w", driver="JP2OpenJPEG", width=512, height=512, count=1, dtype="uint8", crs="EPSG:32616",
        transform=from_origin(447000.0, 4641000.0, 1.0, 1.0), QUALITY="100", REVERSIBLE="YES",
        BLOCKXSIZE=128, BLOCKYSIZE=128,
    ) as target:
        target.write(np.random.default_rng(7).integers(1, 255, (1, 512, 512), dtype="uint8"))
    os.chmod(raster, 0o644)
    assert _size(_drawn(read_kind, "raster", raster))[0] >= 384

    os.truncate(raster, raster.stat().st_size // 2)
    with pytest.raises(ReadRefused) as refused:
        _drawn(read_kind, "raster", raster)

    assert (refused.value.status, refused.value.code) == (415, "undrawable"), str(refused.value)


def test_a_pictures_jpeg_is_written_smaller_until_it_fits_its_bytes(monkeypatch):
    """A picture's JPEG fits 1 MB, its quality lowered and then its size
    halved until it does; one that fits at no size down to the smallest is
    refused."""
    import numpy as np
    from PIL import Image

    from utk_curio.sandbox.reads import media

    noise = Image.fromarray(np.random.default_rng(7).integers(0, 255, (1600, 1600, 3), dtype=np.uint8))

    assert len(media.fitted_jpeg(noise)) <= media.PICTURE_BYTES
    monkeypatch.setattr(media, "PICTURE_BYTES", 40_000)
    small = media.fitted_jpeg(noise)
    assert len(small) <= 40_000 and max(_size(small)) < media.PICTURE_EDGE, (len(small), _size(small))
    monkeypatch.setattr(media, "PICTURE_BYTES", 100)
    with pytest.raises(media.Unavailable):
        media.fitted_jpeg(noise)


def test_an_agents_picture_is_a_read_of_a_file_the_backend_takes_open(tmp_path, monkeypatch):
    """``media.picture`` is one of the reads of a file the backend takes
    open: asked of ``/read`` for a file of an account's media folder that is
    a link, it answers 422 ``unreadable``, and nothing is drawn."""
    from PIL import Image

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import kinds

    assert "media.picture" in api.HELD_READS
    monkeypatch.setattr(api, "_isolation_state", False)
    drawn = []
    monkeypatch.setitem(kinds.KINDS, "media.picture", lambda values, options, folder: drawn.append(values) or ({}, []))
    beneath = tmp_path / "exec-scratch"
    media = beneath / "users" / "7" / "media"
    media.mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(elsewhere / "picture.jpg", "JPEG")
    os.symlink(elsewhere / "picture.jpg", media / "picture.jpg")

    response = api.app.test_client().post("/read", json={
        "kind": "media.picture", "files": [{"path": str(media / "picture.jpg"), "beneath": str(beneath)}],
        "options": {"kind": "image"},
    })
    try:
        status, body = response.status_code, response.get_json()
    finally:
        response.close()

    assert (status, body["error"]) == (422, "unreadable"), body
    assert drawn == [], "a picture was drawn"


def test_an_agents_picture_is_drawn_in_a_child_from_the_file_handed_to_it(read_children):
    """With isolation on, ``media.picture`` is drawn in a read's child,
    which is handed the file and draws a JPEG of its own colour, larger than
    a thumbnail and at most 1,600 pixels on a side."""
    from utk_curio.sandbox.reads import held_file, read

    folder = read_children.folder / "pictures"
    folder.mkdir()
    picture = _a_picture(folder / "green.png", size=(2000, 1500))

    result = read(
        "media.picture", [held_file(str(picture), str(folder))], {"kind": "image"}, isolation=read_children.config,
    )
    try:
        with result.open(result.files[0]) as handle:
            made = handle.read()
    finally:
        result.close()

    assert read_children.reads() == ["media.picture"], "no child drew the picture"
    assert _size(made) == (1600, 1200)


# -- a raster a node returned (artifact.raster_picture, /raster-picture) ------


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """A sandbox store of the test's own, in *tmp_path*, read with isolation
    off."""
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


def _stored_raster(session, folder, size=(2000, 10)):
    """A raster a node returned, *size* cells, stored under *session*: its
    artifact's id."""
    import rasterio

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    path = _a_raster(folder / "cells.tif", size=size)
    with rasterio.open(path) as dataset:
        return save_to_duckdb(dataset, "python-node", session_id=session)


def _asked(client, art_id, session="owner", **bounds):
    response = client.get(
        "/raster-picture", query_string={"fileName": art_id, **bounds}, headers={SESSION: session},
    )
    try:
        return response.status_code, response.headers, response.get_data()
    finally:
        response.close()


def test_an_agent_sees_a_raster_a_node_returned_as_a_jpeg_with_its_description(client, tmp_path):
    """``/raster-picture`` answers with a JPEG of the raster at most 1,600
    pixels on a side, and the raster's description in ``X-Curio-Raster``,
    as ``/raster`` gives it."""
    import json

    art_id = _stored_raster("owner", tmp_path)

    status, headers, body = _asked(client, art_id, maxCells=100_000, maxSide=4096)

    assert status == 200, body[:300]
    assert headers["Content-Type"] == "image/jpeg"
    meta = json.loads(headers["X-Curio-Raster"])
    assert (meta["width"], meta["height"], meta["crs"]) == (2000, 10, "EPSG:32616"), meta
    assert _size(body) == (1600, 8)


def test_a_closer_look_at_a_raster_a_node_returned_reads_the_part_of_it_alone(client, tmp_path):
    """``area`` names the part ``/raster-picture`` draws, as large as the
    whole, with the whole raster's description; one that bounds no part is
    refused, 400."""
    import json

    art_id = _stored_raster("owner", tmp_path, size=(400, 200))

    status, headers, body = _asked(client, art_id, maxCells=100_000, maxSide=4096, area="0.0,0.0,0.25,0.5")
    assert status == 200, body[:300]
    assert _size(body) == (1600, 1600)
    meta = json.loads(headers["X-Curio-Raster"])
    assert (meta["width"], meta["height"]) == (400, 200), meta

    for wrong in ("0,0,2,1", "0,0,1", "left", ""):
        status, _headers, body = _asked(client, art_id, maxCells=100_000, maxSide=4096, area=wrong)
        assert status == 400, (wrong, body[:300])


def test_a_raster_is_drawn_only_under_the_session_that_made_it(client, tmp_path):
    """What one session made is drawn under that session's header, and
    under no other session's."""
    art_id = _stored_raster("owner", tmp_path)

    own, _headers, body = _asked(client, art_id, maxCells=100_000, maxSide=4096)
    other, _headers, _body = _asked(client, art_id, session="another-sign-in", maxCells=100_000, maxSide=4096)

    assert own == 200, body[:300]
    assert other != 200


@pytest.mark.parametrize("bounds", [
    {}, {"maxCells": 100_000}, {"maxSide": 4096}, {"maxCells": 0, "maxSide": 4096}, {"maxCells": 100_000, "maxSide": -1},
    {"maxCells": "many", "maxSide": 4096},
])
def test_a_rasters_picture_names_the_most_cells_and_the_longest_side_it_draws(client, tmp_path, monkeypatch, bounds):
    """``/raster-picture`` asked without ``maxCells`` and ``maxSide``, whole
    numbers from 1, is refused, 400, and nothing is read."""
    from utk_curio.sandbox.app import api

    art_id = _stored_raster("owner", tmp_path)
    made = []
    monkeypatch.setattr(api, "_read", lambda *args, **kwargs: made.append(args))

    status, _headers, body = _asked(client, art_id, **bounds)

    assert status == 400, body[:300]
    assert made == [], "a read was made"


def test_a_raster_larger_than_its_bounds_is_refused_with_its_description_and_not_drawn(client, tmp_path, monkeypatch):
    """A raster of more cells than ``maxCells`` is refused, 413
    ``too-large``, with its description, as ``/raster`` refuses one, and
    nothing is drawn."""
    import json

    from utk_curio.sandbox.reads import media

    art_id = _stored_raster("owner", tmp_path)
    drawn = []
    real = media.stretched
    monkeypatch.setattr(media, "stretched", lambda *args, **kwargs: drawn.append(args) or real(*args, **kwargs))

    status, _headers, body = _asked(client, art_id, maxCells=19_999, maxSide=4096)

    answer = json.loads(body)
    assert (status, answer["error"]) == (413, "too-large"), answer
    assert (answer["meta"]["width"], answer["meta"]["height"]) == (2000, 10), answer
    assert drawn == [], "the raster was drawn"


def test_a_raster_of_more_cells_than_a_picture_is_drawn_from_is_refused_before_it_is_read(store, tmp_path, monkeypatch):
    """The read of a raster's picture refuses a raster of more cells than a
    picture is drawn from, 415 ``no-picture``, with its size, whatever
    bounds its caller sets; and a read that sets no bounds is refused, 400
    ``bad-read``."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import ReadRefused, media

    art_id = _stored_raster("owner", tmp_path, size=(40, 30))
    monkeypatch.setattr(media, "MAX_THUMB_SOURCE_PIXELS", 40 * 30 - 1)

    def asked(options):
        with pytest.raises(ReadRefused) as refused:
            reads.read(
                "artifact.raster_picture", [reads.artifact(art_id, session_id="owner")], {"name": art_id, **options},
            )
        return refused.value

    too_many = asked({"maxCells": 100_000, "maxSide": 4096})
    unbounded = asked({})

    assert (too_many.status, too_many.code) == (415, "no-picture"), str(too_many)
    assert "40 by 30 pixels" in str(too_many), str(too_many)
    assert (unbounded.status, unbounded.code) == (400, "bad-read"), str(unbounded)
