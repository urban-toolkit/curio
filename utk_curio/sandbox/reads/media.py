"""What a read's process makes of a media file: the picture a thumbnail
shows, a video's poster or a recording's spectrogram among them
(``media.thumbnail``), the larger picture an agent sees, a video's frame at
a time among them (``media.picture``), and what a collection's files say of
themselves (``collection.probe``).

Each file comes open to read, opened by the server without following a link
and handed to the read (``reads.held_file``), or by its path in a server
whose isolation is off. It is decoded only as the format its first bytes say
it is, and only by the one reader :data:`KIND_READERS` names for that
format, opened through ``geo_open``: Pillow reads images (lazily for their
details: the header, EXIF and GPS, never the pixels), PyAV the video and
audio formats it opens, and rasterio georeferenced rasters. A raster given
as an open file is read through that file alone, a part at a time: GDAL
finds no other file beside it, no sidecar among them.

A file whose details cannot be read says why in its ``probe_error`` rather
than raising, so one bad file costs its own details and never the others'.
"""
from __future__ import annotations

import errno
import functools
import io
import math
import os
import threading
from datetime import datetime
from typing import Any

from utk_curio.sandbox.reads import geo_open

#: The first bytes of a TIFF, a BigTIFF among them, in either byte order.
TIFF_SIGNATURES = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")

#: How long a read may spend on one video or recording before it is given up on.
AV_TIMEOUT_SECONDS = 20

#: A thumbnail's longest side, in pixels, and the quality of its JPEG.
THUMB_EDGE = 384
JPEG_QUALITY = 82

#: An image larger than this, after JPEG's own downscaling, has no thumbnail:
#: decoding it would cost more memory than a preview is worth.
MAX_THUMB_SOURCE_PIXELS = 64_000_000

#: The file ``media.thumbnail`` writes: the picture, as a JPEG.
THUMBNAIL_FILE = "thumbnail.jpg"

#: A picture an agent sees (``media.picture``, ``artifact.raster_picture``):
#: its longest side, in pixels, and the most bytes its JPEG takes. The
#: sandbox reads no contract file: these are copies of ``maxSide`` and
#: ``maxBytes`` in ``src/contracts/agentPictures.json``, which
#: ``test_shared_constants.py`` holds equal.
PICTURE_EDGE = 1600
PICTURE_BYTES = 1 << 20

#: The qualities a picture's JPEG is written at, in turn, until one fits
#: :data:`PICTURE_BYTES` (:func:`fitted_jpeg`).
PICTURE_QUALITIES = (JPEG_QUALITY, 70, 55, 40)

#: The longest side a picture is made as small as, at most, to fit
#: :data:`PICTURE_BYTES`; one that fits at no size down to it is refused.
SMALLEST_PICTURE_EDGE = 100

#: The file ``media.picture`` and ``artifact.raster_picture`` write: the
#: picture, as a JPEG.
PICTURE_FILE = "picture.jpg"

#: The details a probe gives as a time, which its JSON holds as ISO text.
TIMES = ("taken_at", "recorded_at")


class NotItsFormat(ValueError):
    """A file whose bytes are not a format its kind may be."""


class Unavailable(Exception):
    """A file that has no picture of the kind asked for, in words a page
    shows."""


def sniff(head: bytes) -> str | None:
    """The type a file's first bytes say it is, or None."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "video/x-msvideo"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "audio/aiff"
    if head.startswith(b"BM"):
        return "image/bmp"
    if head[:4] in TIFF_SIGNATURES:
        return "image/tiff"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"M4A ", b"M4B "):
            return "audio/mp4"
        if brand == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if head[:12] == b"\x00\x00\x00\x0cjP  \r\n\x87\n":
        return "image/jp2"
    return None


_IMAGE_READERS = {
    "image/jpeg": "JPEG", "image/png": "PNG", "image/gif": "GIF",
    "image/webp": "WEBP", "image/bmp": "BMP", "image/tiff": "TIFF",
}

#: The formats each kind of collection file may be, by its first bytes, and
#: the one reader each is opened with: a Pillow format, a GDAL driver, or an
#: ffmpeg demuxer. A file is decoded only when its content is one of these,
#: whatever its name says, and only by that reader. Left to themselves, GDAL
#: and ffmpeg choose a reader from the content, and some of theirs (a VRT, a
#: playlist) read other files or hosts that the file names.
KIND_READERS: dict[str, dict[str, str]] = {
    "image": _IMAGE_READERS,
    "frame": _IMAGE_READERS,
    "raster": {"image/tiff": "GTiff", "image/jp2": "JP2OpenJPEG"},
    "video": {
        "video/mp4": "mov", "video/quicktime": "mov", "video/webm": "matroska",
        "video/x-msvideo": "avi",
    },
    "audio": {
        "audio/wav": "wav", "audio/mpeg": "mp3", "audio/ogg": "ogg",
        "audio/flac": "flac", "audio/mp4": "mov", "audio/aiff": "aiff",
    },
}

_KIND_NOUN = {
    "image": "an image", "frame": "an image", "raster": "a GeoTIFF or JPEG 2000 raster",
    "video": "a video", "audio": "a recording",
}


def _is_path(source) -> bool:
    return isinstance(source, (str, os.PathLike))


def _head(source) -> bytes:
    """The first bytes of *source*, a path or a file open to read; an open
    file is left at its start."""
    if _is_path(source):
        with open(source, "rb") as handle:
            return handle.read(32)
    source.seek(0)
    head = source.read(32)
    source.seek(0)
    return head


def reader_for(kind: str, source) -> str:
    """The one reader *source*, a path or a file open to read, may be opened
    with, as a *kind* file."""
    found = sniff(_head(source))
    reader = KIND_READERS.get(kind, {}).get(found or "")
    if reader is None:
        raise NotItsFormat(f"its contents are not {_KIND_NOUN.get(kind, 'a file')} Curio reads")
    return reader


def open_image(source, kind: str = "image"):
    """*source*, a path or a file open to read, opened by Pillow as the
    image its first bytes say it is. An open file stays open when the image
    is closed."""
    return geo_open.image(source, [reader_for(kind, source)])


#: The name GDAL reads a raster given as an open file under, by its reader
#: (:func:`open_raster`).
_RASTER_NAMES = {"GTiff": "raster.tif", "JP2OpenJPEG": "raster.jp2"}


def open_raster(source):
    """*source*, a path or a file open to read, opened by rasterio as the
    raster its first bytes say it is. An open file is the one file GDAL
    reads, a part at a time (:func:`_one_file`)."""
    driver = reader_for("raster", source)
    if _is_path(source):
        return geo_open.raster(source, driver=driver)
    name = _RASTER_NAMES[driver]
    return geo_open.raster(name, driver=driver, opener=_one_file(source.fileno(), name))


def open_container(source, kind: str):
    """*source*, a path or a file open to read, opened by PyAV in the one
    format its first bytes say it is."""
    return geo_open.container(
        str(source) if _is_path(source) else source, reader_for(kind, source), timeout=AV_TIMEOUT_SECONDS,
    )


#: Held while a file is read at a position where the system has no
#: positioned read (:func:`_read_at`).
_POSITIONED = threading.Lock()


def _read_at(fd: int, size: int, position: int) -> bytes:
    """Up to *size* bytes of the descriptor *fd* from *position*."""
    if hasattr(os, "pread"):
        return os.pread(fd, size, position)
    with _POSITIONED:
        os.lseek(fd, position, os.SEEK_SET)
        return os.read(fd, size)


class _Positioned(io.RawIOBase):
    """A file to read over the descriptor *fd*, from a position of its own,
    which neither moves nor closes the descriptor: GDAL may open the one
    file more than once at a time."""

    def __init__(self, fd: int) -> None:
        super().__init__()
        self._fd = fd
        self._position = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        data = _read_at(self._fd, len(buffer), self._position)
        buffer[: len(data)] = data
        self._position += len(data)
        return len(data)

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if whence == os.SEEK_CUR:
            offset += self._position
        elif whence == os.SEEK_END:
            offset += os.fstat(self._fd).st_size
        elif whence != os.SEEK_SET:
            raise ValueError(f"no such whence: {whence}")
        if offset < 0:
            raise OSError(errno.EINVAL, "a position before the start of the file")
        self._position = offset
        return offset

    def tell(self) -> int:
        return self._position


@functools.lru_cache(maxsize=1)
def _one_file_type():
    from rasterio.abc import FileContainer

    class OneFile(FileContainer):
        """The one file GDAL may open, the descriptor *fd* under *name*, to
        read; every other name, a sidecar's among them, is not there."""

        def __init__(self, fd: int, name: str) -> None:
            self._fd = fd
            self._name = name

        def _only(self, path) -> None:
            if path != self._name:
                raise FileNotFoundError(errno.ENOENT, f"no file {path}")

        def open(self, path, mode="r", **_options):
            self._only(path)
            if any(flag in mode for flag in "wax+"):
                raise PermissionError(errno.EROFS, f"{path} is read only")
            return _Positioned(self._fd)

        def isfile(self, path) -> bool:
            return path == self._name

        def isdir(self, path) -> bool:
            return False

        def ls(self, path) -> list:
            return []

        def mtime(self, path) -> int:
            self._only(path)
            return int(os.fstat(self._fd).st_mtime)

        def size(self, path) -> int:
            self._only(path)
            return os.fstat(self._fd).st_size

        def rm(self, path) -> None:
            raise PermissionError(errno.EROFS, f"{path} is read only")

    return OneFile


def _one_file(fd: int, name: str):
    """An opener for rasterio (``rasterio.abc.FileContainer``) that hands
    GDAL the open file *fd* under *name*, and nothing else."""
    return _one_file_type()(fd, name)


# -- what a file says of itself (collection.probe) --------------------------

_EXIF_IFD = 0x8769
_GPS_IFD = 0x8825
_DATETIME_ORIGINAL = 0x9003
_DATETIME = 0x0132


def _error(exc: Exception) -> dict[str, Any]:
    text = str(exc).strip() or type(exc).__name__
    return {"probe_error": text[:200]}


def _exif_time(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip()[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _dms(value: Any, ref: Any) -> float | None:
    try:
        degrees, minutes, seconds = (float(part) for part in value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    decimal = degrees + minutes / 60 + seconds / 3600
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", "ignore")
    if str(ref).strip().upper() in ("S", "W"):
        decimal = -decimal
    return round(decimal, 7)


def probe_image(source, kind: str = "image") -> dict[str, Any]:
    """Size, capture time and GPS position of an image, a path or a file
    open to read."""
    try:
        with open_image(source, kind) as image:
            width, height = image.size
            # The size is in the header; EXIF may not be. A PNG keeps it after
            # the pixels, so a bucket file probed from its first bytes has a
            # size and no EXIF, which is still a row worth having.
            try:
                exif = image.getexif()
            except Exception:  # noqa: BLE001 - a partial file, or a broken EXIF block
                exif = None
            taken = lat = lon = None
            if exif is not None:
                orientation = exif.get(0x0112)
                # A camera held on its side writes the pixels landscape and
                # says so here: the size a viewer shows is the swapped one.
                if orientation in (5, 6, 7, 8):
                    width, height = height, width
                taken = _exif_time(exif.get_ifd(_EXIF_IFD).get(_DATETIME_ORIGINAL)) or _exif_time(
                    exif.get(_DATETIME)
                )
                gps = exif.get_ifd(_GPS_IFD)
                lat = _dms(gps.get(2), gps.get(1)) if gps else None
                lon = _dms(gps.get(4), gps.get(3)) if gps else None
    except Exception as exc:  # noqa: BLE001 - one bad file must not stop the rest
        return _error(exc)
    out: dict[str, Any] = {"width": width, "height": height, "taken_at": taken}
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
        out["gps_lat"], out["gps_lon"] = lat, lon
    return out


def _container_time(container) -> datetime | None:
    meta = dict(container.metadata or {})
    for key in ("creation_time", "date"):
        value = meta.get(key)
        if not value:
            continue
        text = str(value).replace("Z", "+00:00")
        for fmt in (None, "%Y-%m-%d", "%Y:%m:%d %H:%M:%S"):
            try:
                parsed = datetime.fromisoformat(text) if fmt is None else datetime.strptime(text[:19], fmt)
                return parsed.replace(tzinfo=None)
            except ValueError:
                continue
    # A Broadcast Wave file says when it was recorded in its bext chunk.
    date, time = meta.get("origination_date"), meta.get("origination_time")
    if date and time:
        try:
            return datetime.strptime(f"{date} {time}".replace(":", "-", 2)[:19], "%Y-%m-%d %H-%M-%S")
        except ValueError:
            return None
    return None


def _duration(container, stream) -> float | None:
    if stream.duration is not None and stream.time_base is not None:
        return round(float(stream.duration * stream.time_base), 3)
    if container.duration is not None:
        return round(container.duration / 1_000_000, 3)
    return None


def probe_video(source) -> dict[str, Any]:
    """Size, duration, frame rate and codec of a video, a path or a file
    open to read."""
    try:
        with open_container(source, "video") as container:
            if not container.streams.video:
                return {"probe_error": "no video stream"}
            stream = container.streams.video[0]
            rate = stream.average_rate or stream.base_rate
            return {
                "width": stream.codec_context.width or None,
                "height": stream.codec_context.height or None,
                "duration_s": _duration(container, stream),
                "fps": round(float(rate), 3) if rate else None,
                "codec": stream.codec_context.name,
                "taken_at": _container_time(container),
            }
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def probe_audio(source) -> dict[str, Any]:
    """Duration, sample rate, channels and codec of a recording, a path or a
    file open to read."""
    try:
        with open_container(source, "audio") as container:
            if not container.streams.audio:
                return {"probe_error": "no audio stream"}
            stream = container.streams.audio[0]
            context = stream.codec_context
            channels = getattr(getattr(context, "layout", None), "nb_channels", None) or getattr(
                context, "channels", None
            )
            return {
                "duration_s": _duration(container, stream),
                "sample_rate": context.sample_rate or None,
                "channels": channels or None,
                "codec": context.name,
                "recorded_at": _container_time(container),
            }
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def probe_raster(source) -> dict[str, Any]:
    """Georeferencing, size, bands and footprint of a raster, a path or a
    file open to read, and its coordinate system as a person reads it
    (``crs_label``)."""
    try:
        from shapely.geometry import box

        with open_raster(source) as src:
            if src.crs is None or src.transform.is_identity:
                return {
                    "width": src.width, "height": src.height, "bands": src.count,
                    "probe_error": "not georeferenced",
                }
            west, south, east, north = geo_open.raster_box_in_wgs84(src)
            epsg = src.crs.to_epsg()
            crs = f"EPSG:{epsg}" if epsg else src.crs.to_wkt()[:500]
            tags = src.tags()
            return {
                "crs": crs,
                "crs_label": geo_open.crs_label(crs),
                "transform": list(src.transform)[:6],
                "res": round(float(src.res[0]), 6),
                "width": src.width,
                "height": src.height,
                "bands": src.count,
                "dtype": str(src.dtypes[0]),
                "nodata": src.nodata,
                "taken_at": _exif_time(tags.get("TIFFTAG_DATETIME")),
                "geometry": box(west, south, east, north),
            }
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def probe(file_kind_name: str, source) -> dict[str, Any]:
    """What a *file_kind_name* file says of itself, *source* a path or a
    file open to read."""
    if file_kind_name in ("image", "frame"):
        return probe_image(source, file_kind_name)
    if file_kind_name == "video":
        return probe_video(source)
    if file_kind_name == "audio":
        return probe_audio(source)
    if file_kind_name == "raster":
        return probe_raster(source)
    return {}


def as_json(details: dict[str, Any]) -> dict[str, Any]:
    """*details*, what :func:`probe` found, as JSON holds them: each time of
    :data:`TIMES` as ISO text, a footprint as its ``[west, south, east,
    north]``, a raster's ``nodata`` that is no finite number as its text
    (``"nan"``), and any other number that is not finite as null. A read's
    answer holds finite numbers only."""
    out: dict[str, Any] = {}
    for key, value in details.items():
        if key in TIMES and isinstance(value, datetime):
            value = value.isoformat()
        elif key == "geometry" and value is not None:
            value = _finite([float(bound) for bound in value.bounds])
            value = None if None in value else value
        elif key == "nodata" and isinstance(value, float) and not math.isfinite(value):
            value = repr(value)
        else:
            value = _finite(value)
        out[key] = value
    return out


def _finite(value):
    """*value*, or each value of a list, with a number that is not finite as
    None."""
    if isinstance(value, list):
        return [_finite(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


# -- the picture a thumbnail shows (media.thumbnail) ----------------------


def write_thumbnail(kind: str, source, path) -> None:
    """Write at *path* the picture of the *kind* file *source*, a path or a
    file open to read (:func:`drawn`), as a JPEG at most :data:`THUMB_EDGE`
    pixels on a side. The picture is drawn first, then written: a file the
    read makes and cannot open or write, for an error that carries its
    number, says nothing of the file, and refuses the read as one that
    cannot be made now, 503 ``runner-unavailable`` (``reads.written_now``)."""
    from utk_curio.sandbox.reads import written_now

    picture = drawn(kind, source)
    picture.thumbnail((THUMB_EDGE, THUMB_EDGE))
    made = io.BytesIO()
    picture.convert("RGB").save(made, "JPEG", quality=JPEG_QUALITY)
    with written_now("The picture this read drew"), open(path, "wb") as target:
        target.write(made.getbuffer())


def drawn(kind: str, source, *, edge: int = THUMB_EDGE, at: float | None = None, max_pixels: int | None = None,
          area: tuple | None = None):
    """The picture of a *kind* file, *source* a path or a file open to read,
    for a picture at most *edge* pixels on a side: an image itself, a
    raster's bands (:func:`stretched`), a video's frame (:func:`_frame`), the
    one shown *at* seconds from its start or, with no *at*, its poster's, or
    a recording's spectrogram. With *area*, the part of that picture it
    bounds (:func:`_bounds`), cut from the file's own pixels before any is
    scaled away. An image larger than
    :data:`MAX_THUMB_SOURCE_PIXELS` has none; with *max_pixels*, neither has
    a raster or a video whose header gives more pixels than that, and none
    of it is read. Raises :class:`Unavailable` for a file that has none."""
    if kind in ("image", "frame"):
        return _image(source, kind, edge=edge, area=area)
    if kind == "raster":
        with open_raster(source) as src:
            return stretched(src, edge=edge, max_pixels=max_pixels, area=area)
    if kind == "video":
        return _cut(_frame(source, at=at, max_pixels=max_pixels), area)
    if kind == "audio":
        return _spectrogram(source, edge=edge, area=area)
    raise Unavailable(f"no preview for a {kind}")


def is_area(value) -> bool:
    """Whether *value* bounds a part of a picture: a list of its left, top,
    right and bottom sides, each a fraction from 0 to 1 of the picture's width
    or height from its top left corner, the left before the right and the top
    before the bottom."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return False
    if any(isinstance(side, bool) or not isinstance(side, (int, float)) or not 0 <= side <= 1 for side in value):
        return False
    return value[0] < value[2] and value[1] < value[3]


def _bounds(width: int, height: int, area: tuple) -> tuple[int, int, int, int]:
    """The left, top, right and bottom pixel of the part of a picture of
    *width* by *height* pixels that *area* bounds (:func:`is_area`): every
    pixel it touches, at least one each way."""
    left, top = min(int(area[0] * width), width - 1), min(int(area[1] * height), height - 1)
    return left, top, max(left + 1, math.ceil(area[2] * width)), max(top + 1, math.ceil(area[3] * height))


def _cut(picture, area: tuple | None):
    """The part of *picture* that *area* bounds, or all of it with none."""
    return picture if area is None else picture.crop(_bounds(*picture.size, area))


def _image(source, kind: str = "image", *, edge: int = THUMB_EDGE, area: tuple | None = None):
    from PIL import ImageOps

    with open_image(source, kind) as image:
        if area is None:
            image.draft("RGB", (edge, edge))
        else:
            # A part keeps the file's own pixels: a JPEG is decoded smaller
            # only as far as one of more pixels than a picture is drawn from.
            pixels = image.width * image.height
            times = next((times for times in (1, 2, 4) if pixels <= MAX_THUMB_SOURCE_PIXELS * times ** 2), 8)
            image.draft("RGB", (image.width // times, image.height // times))
        if image.width * image.height > MAX_THUMB_SOURCE_PIXELS:
            raise Unavailable("the image is too large to preview")
        return _cut(ImageOps.exif_transpose(image).convert("RGB"), area)


def _within(width: int, height: int, max_pixels: int | None, what: str) -> None:
    """Refuse *what*, of *width* by *height* pixels, when it holds more than
    *max_pixels* (:class:`Unavailable`); with no *max_pixels*, nothing."""
    if max_pixels is not None and width * height > max_pixels:
        raise Unavailable(f"{what} is too large to preview: {width} by {height} pixels")


def stretched(src, *, edge: int = THUMB_EDGE, max_pixels: int | None = None, area: tuple | None = None):
    """The picture of the open raster *src*, or of the part of it *area*
    bounds (:func:`_bounds`), of which alone the cells are read: its first
    three bands, or its one band in grey, read at most *edge* cells on a side
    with average resampling, each band stretched from its 2nd to its 98th
    percentile, its no-data cells black. With *max_pixels*, a raster whose
    header gives more cells than that is refused (:class:`Unavailable`)
    before any of it is read."""
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.enums import Resampling
    from rasterio.windows import Window

    _within(src.width, src.height, max_pixels, "the raster")
    left, top, right, bottom = _bounds(src.width, src.height, area or (0, 0, 1, 1))
    scale = max(right - left, bottom - top) / edge
    width = max(1, int((right - left) / max(scale, 1)))
    height = max(1, int((bottom - top) / max(scale, 1)))
    bands = list(range(1, min(src.count, 3) + 1))
    # In this thread alone: GDAL decodes the tiles of a JPEG 2000 file in
    # threads of its own, where rasterio hears of no error, and the cells that
    # do not decode would be drawn black (test_a_jpeg_2000_cut_short_has_no_picture).
    window = None if area is None else Window(left, top, right - left, bottom - top)
    with rasterio.Env(GDAL_NUM_THREADS="1"):
        data = src.read(bands, window=window, out_shape=(len(bands), height, width), resampling=Resampling.average)
    nodata = src.nodata
    data = data.astype("float64")
    if nodata is not None:
        data = np.where(data == nodata, np.nan, data)
    out = np.zeros_like(data)
    for index in range(data.shape[0]):
        band = data[index]
        finite = band[np.isfinite(band)]
        low, high = (np.percentile(finite, [2, 98]) if finite.size else (0.0, 1.0))
        high = high if high > low else low + 1
        out[index] = np.clip((band - low) / (high - low), 0, 1)
    pixels = (np.nan_to_num(out) * 255).astype("uint8")
    if pixels.shape[0] == 1:
        return Image.fromarray(pixels[0], mode="L")
    if pixels.shape[0] == 2:
        pixels = np.concatenate([pixels, pixels[:1]])
    return Image.fromarray(np.transpose(pixels, (1, 2, 0)), mode="RGB")


def _frame(source, *, at: float | None = None, max_pixels: int | None = None):
    """A video's frame: the one shown *at* seconds from its start
    (:func:`_frame_at`), or with no *at* its poster's, the first frame
    decoded from a tenth of the way in. With *max_pixels*, a video whose
    header gives its frames more pixels than that is refused before any is
    decoded, and so is a frame decoded larger."""
    with open_container(source, "video") as container:
        stream = container.streams.video[0]
        if max_pixels is not None:
            context = stream.codec_context
            _within(context.width or 0, context.height or 0, max_pixels, "the video")
        if at is not None:
            return _frame_at(container, stream, at, max_pixels).to_image()
        duration = None
        if stream.duration is not None and stream.time_base is not None:
            duration = float(stream.duration * stream.time_base)
        elif container.duration:
            duration = container.duration / 1_000_000
        if duration:
            container.seek(int(duration * 0.1 / stream.time_base), stream=stream, any_frame=False)
        for frame in container.decode(stream):
            _within(frame.width, frame.height, max_pixels, "the video")
            return frame.to_image()
    raise Unavailable("the video has no frame to show")


def _frame_at(container, stream, at: float, max_pixels: int | None):
    """The frame of the video *stream* shown *at* seconds from its start,
    taken as the tick of the stream's clock nearest it: the last frame whose
    time is at or before it, decoded forward from the keyframe at or before
    it. A time past the video's end is refused (:class:`Unavailable`): one
    past the duration its header gives, before any frame is decoded, or,
    with none given, one the frames end before."""
    duration = _duration(container, stream)
    if duration is not None and at > duration:
        raise Unavailable(f"the video is {duration:g} seconds long: it has no frame at {at:g} seconds")
    if stream.time_base is None:
        raise Unavailable("the video gives its frames no times")
    target = (stream.start_time or 0) + round(at / stream.time_base)
    container.seek(target, stream=stream, any_frame=False)
    shown = None
    for frame in container.decode(stream):
        _within(frame.width, frame.height, max_pixels, "the video")
        if frame.pts is not None and frame.pts > target:
            return frame if shown is None else shown
        shown = frame
        if frame.pts is not None and frame.pts == target:
            return frame
    if shown is None:
        raise Unavailable("the video has no frame to show")
    if duration is None:
        raise Unavailable(f"the video ends before {at:g} seconds")
    return shown


def _spectrogram(source, *, seconds: float = 60.0, edge: int = THUMB_EDGE, area: tuple | None = None):
    """A log-magnitude spectrogram of the first minute, or the part of it
    *area* bounds, drawn in viridis-like tones."""
    import av
    import numpy as np
    from PIL import Image

    samples = []
    rate = 16000
    with open_container(source, "audio") as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
        total = 0
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunk = out.to_ndarray().reshape(-1)
                samples.append(chunk)
                total += chunk.size
            if total >= seconds * rate:
                break
    if not samples:
        raise Unavailable("the recording holds no samples")
    signal = np.concatenate(samples)[: int(seconds * rate)]
    window, hop = 512, 256
    if signal.size < window:
        signal = np.pad(signal, (0, window - signal.size))
    frames = 1 + (signal.size - window) // hop
    stack = np.lib.stride_tricks.as_strided(
        signal, shape=(frames, window), strides=(signal.strides[0] * hop, signal.strides[0])
    )
    magnitude = np.abs(np.fft.rfft(stack * np.hanning(window), axis=1)).T
    db = 20 * np.log10(magnitude + 1e-6)
    db = np.clip((db - db.max() + 80) / 80, 0, 1)[::-1]
    stops = np.array([[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]], float)
    positions = db * (len(stops) - 1)
    low = np.floor(positions).astype(int).clip(0, len(stops) - 2)
    frac = (positions - low)[..., None]
    rgb = stops[low] * (1 - frac) + stops[low + 1] * frac
    image = Image.fromarray(rgb.astype("uint8"), mode="RGB")
    return _cut(image, area).resize((edge, edge // 3))


# -- the picture an agent sees (media.picture, artifact.raster_picture) -----


def write_picture(kind: str, source, path, *, at: float | None = None, area: tuple | None = None) -> None:
    """Write at *path* the picture an agent sees of the *kind* file
    *source*, a path or a file open to read: drawn as a thumbnail is
    (:func:`drawn`), but for a picture :data:`PICTURE_EDGE` pixels on a
    side, a video's frame the one shown *at* seconds from its start, or
    with no *at* its poster's, and a raster or a video whose header gives
    more pixels than :data:`MAX_THUMB_SOURCE_PIXELS` refused before any of
    it is read, as an image larger than that is; with *area*, the part of it
    that bounds, drawn as large; then written as a JPEG that fits
    :data:`PICTURE_BYTES` (:func:`fitted_jpeg`). A file the read
    makes and cannot open or write is refused as a thumbnail's is
    (:func:`write_thumbnail`)."""
    from utk_curio.sandbox.reads import written_now

    made = fitted_jpeg(
        drawn(kind, source, edge=PICTURE_EDGE, at=at, max_pixels=MAX_THUMB_SOURCE_PIXELS, area=area),
        closer=area is not None,
    )
    with written_now("The picture this read drew"), open(path, "wb") as target:
        target.write(made)


def fitted_jpeg(picture, *, closer: bool = False) -> bytes:
    """*picture* as a JPEG at most :data:`PICTURE_EDGE` pixels on a side and
    :data:`PICTURE_BYTES` long: written at each quality of
    :data:`PICTURE_QUALITIES` in turn, then, when none fits, at half the
    size, again and again, down to :data:`SMALLEST_PICTURE_EDGE`. A picture
    that fits at none of them is refused (:class:`Unavailable`). One that is a
    *closer* look at a part of a picture is first made as large as a whole one
    may be, so what is small in the whole is larger in it."""
    from PIL import Image

    whole = picture.convert("RGB")
    larger = PICTURE_EDGE / max(whole.size)
    if closer and larger > 1:
        whole = whole.resize([max(1, round(side * larger)) for side in whole.size], Image.Resampling.LANCZOS)
    whole.thumbnail((PICTURE_EDGE, PICTURE_EDGE))
    edge = max(whole.size)
    while True:
        sized = whole.copy()
        sized.thumbnail((edge, edge))
        for quality in PICTURE_QUALITIES:
            made = io.BytesIO()
            sized.save(made, "JPEG", quality=quality)
            if made.tell() <= PICTURE_BYTES:
                return made.getvalue()
        if edge <= SMALLEST_PICTURE_EDGE:
            raise Unavailable(f"the picture drawn does not fit in {PICTURE_BYTES} bytes")
        edge = max(SMALLEST_PICTURE_EDGE, edge // 2)
