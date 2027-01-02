#!/usr/bin/env python
"""Record the Discovery Catalog's test fixtures from the real portals.

WHY
    The catalog is made of HTTP: five providers times search/describe/download,
    plus a federated fan-out. Testing that against live portals would make the
    suite need a network, five third parties to be up, and each of them to
    answer the same way twice - the definition of a flaky suite. So the tests
    run against a recorded corpus, and this is what records it.

    It is also how a changed portal is found. ``--only contracts`` runs the
    checks of ``test_provider_contracts.py`` against the real portals and
    keeps the answers they get in ``fixtures/contracts/``. CI then runs those
    checks on the recorded answers, and one that fails names the field a
    provider reads that the portal no longer sends. The fix is one more run
    of this script, for that provider's slug, and a reviewable diff.

HOW
    Fixtures are recorded by driving the real providers through a recording
    transport, rather than by listing URLs here. That way the corpus is
    exactly what the providers ask for: a provider that changes how it builds
    a URL re-records against the new one instead of silently missing.

USAGE
    conda run -n curio python scripts/record_discovery_fixtures.py
    conda run -n curio python scripts/record_discovery_fixtures.py --only socrata
    conda run -n curio python scripts/record_discovery_fixtures.py --only contracts

    Review the diff before committing. A fixture is test input: if a recorded
    body suddenly halves in size, that is a portal telling you something.

MEMORY
    Idempotent. Re-running overwrites the corpus in place, so a re-record is a
    git diff rather than an append. A photo's map tiles are the exception: one
    the corpus holds is kept, and its service is not asked for it again. Those
    that come with Curio, which ``discovery/`` holds, are recorded the same way.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest  # noqa: E402
from utk_curio.backend.app.discovery.domain.resource import SearchQuery  # noqa: E402
from utk_curio.backend.app.discovery.infrastructure.transport import (  # noqa: E402
    HttpDiscoveryTransport,
)
from utk_curio.backend.app.discovery.providers import build_provider, build_storage  # noqa: E402
from utk_curio.backend.app.discovery.service import DEFAULT_SEARCH_LIMIT  # noqa: E402

FIXTURES = REPO / "utk_curio" / "backend" / "tests" / "test_discovery" / "fixtures"

#: Where the map tiles that come with Curio are kept, in their source's folder.
SHIPPED_TILES = REPO / "discovery"

#: One representative query per source, chosen to return rows that are stable
#: and recognisable rather than whatever is trending, and under ``also`` the
#: other searches the skills' evaluations make of it, whose agents this corpus
#: answers too (``utk_curio/tools/skill_eval_portals.py``).
PLAN = {
    "source.cityofchicago.data-portal@1": {"slug": "socrata", "q": "crimes", "also": ["building footprints"]},
    "source.uk.data-gov@1": {"slug": "ckan", "q": "cycling"},
    "source.esri.hub-opendata@1": {"slug": "arcgis", "q": "bike lanes"},
    "source.saopaulo.geosampa@1": {"slug": "wfs", "q": "ciclo"},
}

#: The resources whose file their source makes on request, each with the
#: format asked: its portal's word on that file is recorded as the provider
#: asks it (``DownloadTarget.made``), the first ask and the next, after the
#: search. The layers of ArcGIS Hub whose downloads dev's checks found
#: failing: one asked where the Download API serves no file (11-28), and one
#: whose file the layer's own service keeps, read with the layer's service
#: from its metadata (11-30). The files are recorded by hand, as every
#: download is.
EXPORT_PLAN = {
    "source.esri.hub-opendata@1": [
        ("855a63a958ec4eb9b39b89c11edb1b8a_0", "geojson"),
        ("bbb26b7d1870430e8d8c3011435fbd9c_0", "geojson"),
    ],
}

#: The resources described after those, for shapes the search's first row does
#: not have: on ArcGIS Hub, an item that is no layer (a Document Link), and a
#: service of several layers, whose description's answer is also the one a
#: search for the item's id lists its layers from. And on Chicago's portal, the
#: building footprints the skills' evaluations ask for: the three its search
#: finds, and the older one that models write a link to from memory.
DESCRIBE_PLAN = {
    "source.cityofchicago.data-portal@1": ["syp8-uezg", "vmwt-djju", "tf32-rk4u", "hz9b-7nh8"],
    "source.esri.hub-opendata@1": ["a971ab89a5ca4da2ae44b5f55b06edfd", "6e5c9e97df7c4077b0f85aabea610896"],
}


def idot_example_files() -> dict[str, str]:
    """Each file of the SAGE-IDOT collections the Data Catalog commits, by
    relpath, with the stand-in the corpus serves for it, whose writer it puts
    in ``SYNTHETIC_FILES``."""
    import functools
    import importlib.util

    import pandas as pd

    spec = importlib.util.spec_from_file_location("build_example_idot", REPO / "scripts" / "build_example_idot.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    base = load_source_manifest(REPO / "discovery" / IDOT_SOURCE).provider.base_url
    camera, first, last = IDOT_FRAMES
    files: dict[str, str] = {}
    for manifest_path in sorted((REPO / "datasets").glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (manifest.get("collection") or {}).get("sourceId") != IDOT_SOURCE:
            continue
        index = pd.read_parquet(manifest_path.parent / manifest["dataFile"])
        for row in index.itertuples():
            url = f"{base}/{row.relpath}"
            if row.ext == "jsonl":
                day = builder.CAMERAS[row.crossing][0]
                stand_in = f"{IDOT_EXAMPLE}/{row.name}"
                SYNTHETIC_FILES[stand_in] = functools.partial(write_thinned_day, url=url, size=row.bytes, day=day)
            elif row.crossing == camera and first <= row.ns < last:
                stand_in = f"{IDOT_EXAMPLE}/{row.name}"
                SYNTHETIC_FILES[stand_in] = functools.partial(write_small_snapshot, url=url)
            else:
                stand_in = IDOT_SNAPSHOT
                SYNTHETIC_FILES[stand_in] = write_snapshot_stand_in
            files[row.relpath] = stand_in
    return files


#: Storage sources: every listing page is recorded as it arrives. The files
#: themselves are not: a probe's Range read of a real object is indexed to a
#: small synthetic file of the same format under ``download/storage/``, so the
#: corpus carries a bucket's shape and none of its imagery. A table resource
#: named under ``tables`` has each of its files indexed to a synthetic
#: stand-in in the real files' format, so its add runs on the corpus too.
#: A file named under ``files`` is indexed, whole, to a synthetic stand-in
#: this script writes (``SYNTHETIC_FILES``), so Cache files fetches it on the
#: corpus: the listing keeps the real file's size, and a cache that finds
#: another size reads nothing from the file it copied, so a committed index
#: keeps the details read from the real one. ``files`` may be a function that
#: gives them.
#: A bucket too large to keep whole names ``folder_ends``: each listing is
#: kept as one page of the first and last files of each folder, and of the
#: files named under ``files``.
STORAGE_PLAN = {
    "source.aws.sentinel-2-chicago@1": {"slug": "s3"},
    "source.huggingface.documentation-images@1": {"slug": "huggingface"},
    "source.sideseeing.street-captures@1": {
        "slug": "sideseeing",
        # gps-files lists the gps table's files, so Cache files reads its
        # stand-in too: rows 4.5 to 6.7 s after the walk below began.
        "tables": {
            "gps": "download/storage/sideseeing/gps.csv",
            "sensors-one": "download/storage/sideseeing/sensors.one.csv",
            "sensors-three": "download/storage/sideseeing/sensors.three.csv",
            "sensors-three-uncalibrated": "download/storage/sideseeing/sensors.three.uncalibrated.csv",
            "cell": "download/storage/sideseeing/cell.csv",
        },
        # The walk the Data Catalog commits, datasets/data.sideseeing.west-loop-walk@1.
        "files": {
            "chicago/west-loop/2026-10-26-16-03-17-016/video.mp4": "download/storage/sideseeing/walk.mp4",
        },
    },
    "source.sage.idot-crossings@1": {
        "slug": "idot",
        # 168,023 objects, read a folder at a time: each crossing's months,
        # then each month's snapshots on up to 9 pages.
        "folder_ends": 1,
        "tables": {
            "detections": "download/storage/idot/detections.jsonl",
            "frames": "download/storage/idot/detections.jsonl",
        },
        # The files of the SAGE-IDOT example's committed collections.
        "files": idot_example_files,
    },
}

#: What a table's listed file of no bytes is recorded as, instead of its stand-in.
EMPTY_FILE = "download/storage/empty"

#: Synthetic stand-ins for a probed file's first bytes, by extension.
SYNTHETIC_HEADS = {
    "tif": "download/storage/head.tif",
    "tiff": "download/storage/head.tif",
    "jpg": "download/storage/head.jpg",
    "jpeg": "download/storage/head.jpg",
    "png": "download/storage/head.png",
    "gif": "download/storage/head.png",
    "webp": "download/storage/head.png",
}

#: What the index probes with, restated here only to spell the fixture key.
PROBE_RANGE = "bytes=0-65535"


def write_walk_clip(path: Path) -> None:
    """An 8 s clip at 640x360 and 30 fps, H.264 as the storage examples'
    clips are (``build_example_storage.py``), which browsers play: a sidewalk
    passing under a camera that looks down at it, its joints and a pole's
    base going by, as a SideSeeing walk's video shows it."""
    import av
    import numpy as np

    width, height, rate, seconds = 640, 360, 30, 8
    rows, cols = np.mgrid[0:height, 0:width]
    path.parent.mkdir(parents=True, exist_ok=True)
    container = av.open(str(path), mode="w")
    stream = container.add_stream("libx264", rate=rate)
    stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = width, height, "yuv420p"
    stream.codec_context.options = {"crf": "30", "preset": "veryfast"}
    for index in range(rate * seconds):
        offset = index * 4
        frame = np.empty((height, width, 3), dtype=np.uint8)
        # The concrete, lighter where the slabs meet every 120 px.
        shade = 128 + 10 * np.sin((cols + rows * 0.3) / 23.0) + 6 * np.sin((rows + offset) / 7.0)
        joints = ((rows + offset) % 120) < 4
        frame[...] = np.clip(shade, 0, 255).astype(np.uint8)[..., None]
        frame[joints] = (96, 96, 96)
        # The curb along the right, and the street beyond it.
        frame[:, 540:552] = (176, 176, 168)
        frame[:, 552:] = (64, 66, 70)
        # A pole's base, passing from the top of the frame to the bottom.
        y = (index * 3) % (height + 80) - 40
        disc = (rows - y) ** 2 + (cols - 470) ** 2 < 26**2
        frame[disc] = (48, 52, 58)
        video = av.VideoFrame.from_ndarray(frame, format="rgb24")
        for packet in stream.encode(video):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()


#: Synthetic stand-ins this script writes, by their path in the corpus, for
#: the files a storage plan names under ``files``.
SYNTHETIC_FILES = {
    "download/storage/sideseeing/walk.mp4": write_walk_clip,
}


def whole_file_entry(stand_in: str) -> dict:
    """The corpus's answer to a whole-file read of a file named under a
    storage plan's ``files``: its stand-in, with no length of its own, so a
    download is bounded by the size the listing gives."""
    return {"file": stand_in, "status": 200, "headers": {"Content-Type": "application/octet-stream"}}


#: The SAGE-IDOT example's files (``scripts/build_example_idot.py``) as the
#: corpus holds them, test data that MANIFEST.in keeps out of both archives:
#: each team day of its month's records, thinned, and the snapshots of the
#: half hour its Frames tile shows first, made smaller. Every other snapshot
#: of the example's days is ``IDOT_SNAPSHOT``, a gray picture of their shape.
IDOT_EXAMPLE = "download/storage/idot/example"
IDOT_SNAPSHOT = f"{IDOT_EXAMPLE}/snapshot.jpg"
#: Of a team day's image lines, each snapshot's and every ``THIN_EVERY``-th
#: are kept, with the day's other lines (its uploads), and ``AROUND`` lines of
#: each day beside it, so a bisection for the day does real work.
THIN_EVERY = 300
AROUND = 3
#: The half hour the example's Frames tile shows first: the busiest of W042's
#: day with the Settings tile's defaults, 4:00 to 4:30 PM in Chicago, as
#: nanoseconds in UTC (``test_idot_example.py`` pins it).
IDOT_FRAMES = ("W042", 1_754_773_200_000_000_000, 1_754_775_000_000_000_000)
#: How wide the corpus's snapshots are, in pixels.
IDOT_SNAPSHOT_WIDTH = 640
IDOT_SOURCE = "source.sage.idot-crossings@1"


def thin_day(block: bytes, day: str) -> bytes:
    """The lines of *block*, whole lines of a month's records around its team
    *day*, that the corpus keeps of it (``THIN_EVERY``, ``AROUND``)."""
    lines = block.splitlines(keepends=True)
    records = [json.loads(line) for line in lines]
    inside = [i for i, record in enumerate(records) if record["timestamp"][:10] == day]
    first, last = inside[0], inside[-1]
    snapshots = {
        int(records[i]["value"].rsplit("/", 1)[-1].split("-")[0]) for i in inside if records[i]["name"] == "upload"
    }
    kept, images = lines[max(0, first - AROUND):first], 0
    for i in range(first, last + 1):
        if records[i]["name"] == "object.detections.all":
            ns = json.loads(records[i]["value"])["image_timestamp_ns"]
            if ns in snapshots or images % THIN_EVERY == 0:
                kept.append(lines[i])
            images += 1
        else:
            kept.append(lines[i])
    return b"".join(kept + lines[last + 1:last + 1 + AROUND])


def _bytes_at(url: str, start: int, end: int) -> bytes:
    """Bytes *start* to *end*, not included, of the file at *url*."""
    import urllib.request

    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end - 1}"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return response.read()


def _first_line_from(url: str, size: int, day: str) -> int:
    """Where the first line of the file at *url* dated *day* or later starts,
    by a bisection on its lines' dates, which never go down."""

    def line_after(offset: int) -> tuple[int, bytes]:
        window = _bytes_at(url, offset, min(size, offset + 65536))
        start = 0 if offset == 0 else window.index(b"\n") + 1
        end = window.find(b"\n", start)
        return offset + start, window[start:end + 1] if end >= 0 else window[start:]

    low, high = 0, size
    while low < high:
        middle = (low + high) // 2
        _start, line = line_after(middle)
        if line.strip() and json.loads(line)["timestamp"][:10] < day:
            low = middle + 1
        else:
            high = middle
    return line_after(low)[0] if low < size else size


def write_thinned_day(path: Path, url: str, size: int, day: str) -> None:
    """The corpus's copy of the month file at *url*: its team *day*, thinned."""
    from datetime import date, timedelta

    start = _first_line_from(url, size, day)
    end = _first_line_from(url, size, (date.fromisoformat(day) + timedelta(days=1)).isoformat())
    lo, hi = max(0, start - 65536), min(size, end + 65536)
    block = _bytes_at(url, lo, hi)
    # Whole lines only: what comes before the first newline and after the last.
    block = block[block.index(b"\n") + 1 if lo else 0:block.rindex(b"\n") + 1]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(thin_day(block, day))


def write_small_snapshot(path: Path, url: str) -> None:
    """The snapshot at *url*, ``IDOT_SNAPSHOT_WIDTH`` pixels wide."""
    import io
    import urllib.request

    from PIL import Image

    with urllib.request.urlopen(url, timeout=120) as response:
        image = Image.open(io.BytesIO(response.read())).convert("RGB")
    height = round(IDOT_SNAPSHOT_WIDTH * image.height / image.width)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.resize((IDOT_SNAPSHOT_WIDTH, height), Image.Resampling.LANCZOS).save(path, quality=80)


def write_snapshot_stand_in(path: Path) -> None:
    """A gray picture in the snapshots' shape, 4 by 3."""
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (160, 120), (128, 128, 128)).save(path, quality=80)


#: Services asked over HTTP: each request is recorded as the service sends it,
#: with the answers a person gives, normalized as the app normalizes them.
#: Images are not: each image URL is indexed to the synthetic JPEG, so the
#: corpus holds Mapillary's answers and none of its photos. Needs the
#: recorder's own token in CURIO_MAPILLARY_TOKEN; it is sent as a header and
#: appears in no recorded URL or body.
LINCOLN_PARK = [-87.642, 41.918, -87.639, 41.92]
SERVICE_PLAN = {
    "source.mapillary.imagery@1": {
        "slug": "mapillary",
        "token_env": "CURIO_MAPILLARY_TOKEN",
        "asks": [
            ("images", {"area": {"box": LINCOLN_PARK, "label": "Lincoln Park"}, "size": "256", "maxImages": 6}),
            ("images", {"area": {"box": LINCOLN_PARK, "label": "Lincoln Park"}, "size": "256", "maxImages": 6,
                        "imageType": "panoramas", "captured": {"start": "2023-01-01"}}),
            ("map-features", {"area": {"box": LINCOLN_PARK, "label": "Lincoln Park"}}),
        ],
    },
}


class RecordingTransport:
    """Wraps the real transport and writes what it sees."""

    def __init__(self, slug: str, index: dict) -> None:
        self.slug = slug
        self.index = index
        self.inner = HttpDiscoveryTransport()
        self.seq = 0
        #: The file each URL of this run is kept in. Adding one resource lists
        #: its folder again, often at a URL already asked: it is kept once.
        self.names: dict[str, str] = {}

    def _name(self, url: str, suffix: str) -> str:
        name = self.names.get(url)
        if name is None:
            self.seq += 1
            name = self.names[url] = f"{self.slug}/{self.seq:02d}.{suffix}"
        return name

    def json_get(self, url, *, credential=None, headers=None):
        body = self.inner.json_get(url, credential=credential, headers=headers)
        suffix = "xml" if body.lstrip().startswith("<") else "json"
        name = self._name(url, suffix)
        path = FIXTURES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        self.index[url] = {
            "file": name,
            "status": 200,
            "headers": {"Content-Type": "application/xml" if suffix == "xml" else "application/json"},
        }
        print(f"    {len(body):>8}B  {name}  <- {url[:96]}")
        return body

    def get_page(self, url, *, credential=None, headers=None):
        body, response_headers = self.inner.get_page(url, credential=credential, headers=headers)
        suffix = "xml" if body.lstrip().startswith("<") else "json"
        name = self._name(url, suffix)
        path = FIXTURES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        kept = {"Content-Type": "application/xml" if suffix == "xml" else "application/json"}
        for key, value in response_headers.items():
            if key.lower() == "link":
                kept["Link"] = value
        self.index[url] = {"file": name, "status": 200, "headers": kept}
        print(f"    {len(body):>8}B  {name}  <- {url[:96]}")
        return body, kept

    def download(self, *a, **k):  # pragma: no cover - recording metadata only
        raise NotImplementedError("downloads are recorded by hand; see the index")


#: The namespace of an S3 listing's elements.
S3_NS = "http://s3.amazonaws.com/doc/2006-03-01/"


class CondensedListingTransport(RecordingTransport):
    """Keeps an S3 bucket's listing as one page of the first and last *ends*
    files of each folder, for a bucket too large for the corpus whole.

    The real pages are read once, so the scan walks the whole bucket. Once a
    listing's last page is in, its condensed page is recorded under its first
    page's URL and says it is the last, and every later ask of that listing is
    answered with it. A listing of folders, with a delimiter, keeps each one,
    and a file named in *keep* stays between its folder's ends.
    """

    def __init__(self, slug: str, index: dict, ends: int, keep=frozenset()) -> None:
        super().__init__(slug, index)
        self.ends = ends
        self.keep = frozenset(keep)
        #: Each listing's files and folders so far, by its first page's URL.
        self.listed: dict[str, list] = {}
        self.folders: dict[str, list] = {}
        self.condensed: dict[str, str] = {}

    def json_get(self, url, *, credential=None, headers=None):
        import xml.etree.ElementTree as ET

        first = url.split("&continuation-token=", 1)[0]
        if first in self.condensed:
            return self.condensed[first]
        body = self.inner.json_get(url, credential=credential, headers=headers)
        page = ET.fromstring(body)
        self.listed.setdefault(first, []).extend(page.iter(f"{{{S3_NS}}}Contents"))
        self.folders.setdefault(first, []).extend(page.iter(f"{{{S3_NS}}}CommonPrefixes"))
        if (page.findtext(f"{{{S3_NS}}}IsTruncated") or "").lower() != "true":
            self._record(first)
        return body

    def _record(self, first: str) -> None:
        import xml.etree.ElementTree as ET

        by_folder: dict[str, list] = {}
        for item in self.listed.pop(first):
            key = item.findtext(f"{{{S3_NS}}}Key") or ""
            by_folder.setdefault(key.rsplit("/", 1)[0], []).append(item)
        ET.register_namespace("", S3_NS)
        page = ET.Element(f"{{{S3_NS}}}ListBucketResult")
        ET.SubElement(page, f"{{{S3_NS}}}IsTruncated").text = "false"
        for items in by_folder.values():
            if len(items) <= 2 * self.ends:
                page.extend(items)
                continue
            kept = [item for item in items[self.ends:-self.ends] if item.findtext(f"{{{S3_NS}}}Key") in self.keep]
            page.extend(items[:self.ends] + kept + items[-self.ends:])
        page.extend(self.folders.pop(first))
        body = '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(page, encoding="unicode")
        self.condensed[first] = body
        name = self._name(first, "xml")
        (FIXTURES / name).parent.mkdir(parents=True, exist_ok=True)
        (FIXTURES / name).write_text(body, encoding="utf-8")
        self.index[first] = {"file": name, "status": 200, "headers": {"Content-Type": "application/xml"}}
        print(f"    {len(body):>8}B  {name}  <- {first[:96]} (condensed)")


def record_storage(slug_filter: str | None, index: dict) -> None:
    """List each storage source, and index a synthetic head for every file the
    listing's resources would probe."""
    from utk_curio.backend.app.discovery.application import scan

    # One folder after another, so each listing is numbered in the order asked.
    scan.LISTING_WORKERS = 1
    for dir_name, plan in STORAGE_PLAN.items():
        if slug_filter and plan["slug"] != slug_filter:
            continue
        manifest = load_source_manifest(REPO / "discovery" / dir_name)
        print(f"\n==  {manifest.name}  ({plan['slug']})")
        # Its listings are recorded anew, so one a scan no longer asks goes.
        listings = f"{manifest.provider.base_url}/?list-type=2&"
        for url in [url for url in index if url.startswith(listings)]:
            del index[url]
        whole = plan.get("files", {})
        if callable(whole):
            whole = whole()
        ends = plan.get("folder_ends")
        if ends:
            transport = CondensedListingTransport(plan["slug"], index, ends, keep=set(whole))
        else:
            transport = RecordingTransport(plan["slug"], index)
        provider = build_storage(manifest, transport)
        result = scan.scan(manifest, provider)
        print(f"    -> {result.matched} files in {len(result.groups)} rows")
        # Adding a resource lists only under its own folder, which is a
        # different URL whenever the resources do not share one.
        for spec in manifest.resources:
            scan.scan(manifest, provider, specs=[spec])
        if ends:
            # The corpus holds only the files its condensed listing keeps.
            result = scan.scan(manifest, provider)
            print(f"    -> kept {result.matched} files in {len(result.groups)} rows")
        tables = plan.get("tables", {})
        for name in sorted(set(whole.values())):
            SYNTHETIC_FILES[name](FIXTURES / name)
        for group in result.groups:
            stand_in = tables.get(group.spec.id)
            for found in group.files:
                if found.relpath in whole:
                    # Cache files reads the whole file, with no Range; an
                    # image's add still probes its first bytes, below.
                    index[provider.file_url(found.relpath)] = whole_file_entry(whole[found.relpath])
                    if stand_in is not None:
                        continue
                elif stand_in is not None:
                    # An add reads the whole file, with no Range.
                    index[provider.file_url(found.relpath)] = {
                        "file": EMPTY_FILE if found.size == 0 else stand_in,
                        "status": 200,
                        "headers": {"Content-Type": "application/octet-stream"},
                    }
                    continue
                ext = found.relpath.rsplit(".", 1)[-1].lower()
                head = SYNTHETIC_HEADS.get(ext)
                if head is None:
                    continue
                index[f"{provider.file_url(found.relpath)} {PROBE_RANGE}"] = {
                    "file": head,
                    "status": 206,
                    "headers": {"Content-Type": "application/octet-stream"},
                }


#: Model sources: their searches, their repos' file lists and their small JSON
#: files are recorded as they are. Weights are not: each is indexed to a
#: synthetic stand-in (``make_synthetic_segmentation_onnx.py`` writes the ONNX
#: one), so the corpus holds the Hub's answers and none of anyone's weights.
MODEL_PLAN = {
    "source.huggingface.models@1": {
        "slug": "huggingface-models",
        "searches": ["segformer", "upernet"],
        # An ONNX export, a Transformers checkpoint with safetensors, and one
        # whose only weights are a pickle (refused).
        "repos": [
            "Xenova/segformer-b0-finetuned-ade-512-512",
            "openmmlab/upernet-convnext-tiny",
            "openmmlab/upernet-convnext-small",
        ],
    },
}
SYNTHETIC_WEIGHTS = {
    ".onnx": "huggingface-models/synthetic-segmentation.onnx",
    ".safetensors": "huggingface-models/synthetic.safetensors",
    ".onnx_data": "huggingface-models/synthetic.onnx_data",
}


class ModelRecordingTransport(RecordingTransport):
    """Records a model source's answers; a weights file is indexed to its
    synthetic stand-in, a small JSON file is fetched and kept."""

    def download(self, url, sink, *, max_bytes, credential=None, headers=None, progress=None,
                 ceiling=None):
        from urllib.parse import unquote, urlsplit

        from utk_curio.backend.app.agents.infrastructure import egress

        path = unquote(urlsplit(url).path)
        stand_in = next((f for suffix, f in SYNTHETIC_WEIGHTS.items() if path.endswith(suffix)), None)
        if stand_in is not None:
            blob = (FIXTURES / stand_in).read_bytes()
            name = stand_in
        else:
            chunks: list[bytes] = []
            self.inner.download(url, chunks.append, max_bytes=max_bytes, credential=credential,
                                headers=headers, ceiling=ceiling)
            blob = b"".join(chunks)
            self.seq += 1
            name = f"{self.slug}/{self.seq:02d}-{path.rsplit('/', 1)[-1]}"
            (FIXTURES / name).parent.mkdir(parents=True, exist_ok=True)
            (FIXTURES / name).write_bytes(blob)
        self.index[url] = {
            "file": name,
            "status": 200,
            "headers": {"Content-Type": "application/octet-stream", "Content-Length": str(len(blob))},
        }
        print(f"    {len(blob):>8}B  {name}  <- {url[:96]}")
        sink(blob)
        return egress.DownloadResult(url=url, final_url=url, status=200, content_type="application/octet-stream",
                                     bytes_written=len(blob), sha256="", headers={})


def record_models(slug_filter: str | None, index: dict) -> None:
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
    from utk_curio.backend.app.discovery.providers import build_model_provider

    for dir_name, plan in MODEL_PLAN.items():
        if slug_filter and plan["slug"] != slug_filter:
            continue
        manifest = load_source_manifest(REPO / "discovery" / dir_name)
        print(f"\n==  {manifest.name}  ({plan['slug']})")
        synthetic = FIXTURES / SYNTHETIC_WEIGHTS[".safetensors"]
        synthetic.parent.mkdir(parents=True, exist_ok=True)
        # The smallest file a safetensors reader accepts: an empty header.
        synthetic.write_bytes(len(b"{}").to_bytes(8, "little") + b"{}")
        (FIXTURES / SYNTHETIC_WEIGHTS[".onnx_data"]).write_bytes(b"\0" * 16)
        transport = ModelRecordingTransport(plan["slug"], index)
        provider = build_model_provider(manifest, transport)
        for text in plan["searches"]:
            page = provider.search(SearchQuery(text=text, limit=DEFAULT_SEARCH_LIMIT))
            print(f"    search {text!r}: {len(page.resources)} rows")
        for repo in plan["repos"]:
            try:
                model_plan = provider.plan(repo)
            except DiscoveryError as exc:
                print(f"    {repo}: refused ({exc})")
                continue
            for path, _size in model_plan.files:
                provider.transport.download(provider.file_url(model_plan, path), lambda _b: None,
                                            max_bytes=_size + 1024 * 1024, ceiling=2 * 1024 ** 3)
            print(f"    {repo}: {model_plan.runtime}, {len(model_plan.files)} files")


class ServiceRecordingTransport(RecordingTransport):
    """Records a service's API answers; indexes each image it downloads to the
    synthetic JPEG instead of fetching it."""

    def download(self, url, sink, *, max_bytes, credential=None, headers=None, progress=None,
                 ceiling=None):
        from utk_curio.backend.app.agents.infrastructure import egress

        blob = (FIXTURES / SYNTHETIC_HEADS["jpg"]).read_bytes()
        self.index[url] = {
            "file": SYNTHETIC_HEADS["jpg"],
            "status": 200,
            "headers": {"Content-Type": "image/jpeg", "Content-Length": str(len(blob))},
        }
        sink(blob)
        return egress.DownloadResult(
            url=url, final_url=url, status=200, content_type="image/jpeg",
            bytes_written=len(blob), sha256="", headers={},
        )


def record_services(slug_filter: str | None, index: dict) -> None:
    import os
    import tempfile

    from utk_curio.backend.app.discovery.domain import parameters as P
    from utk_curio.backend.app.discovery.infrastructure.transport import CredentialedTransport
    from utk_curio.backend.app.discovery.providers import build_service

    for dir_name, plan in SERVICE_PLAN.items():
        if slug_filter and plan["slug"] != slug_filter:
            continue
        manifest = load_source_manifest(REPO / "discovery" / dir_name)
        token = os.environ.get(plan["token_env"])
        if not token:
            print(f"!!  {manifest.name}: set {plan['token_env']} to record it - skipped")
            continue
        print(f"\n==  {manifest.name}  ({plan['slug']})")
        credential = f"{manifest.auth.header_name}:{manifest.auth.value_prefix or ''}{token}"
        transport = CredentialedTransport.for_source(
            ServiceRecordingTransport(plan["slug"], index), credential, manifest
        )
        service = build_service(manifest, transport)
        for resource_id, raw in plan["asks"]:
            values = P.validate_values(manifest.declared_parameters(resource_id), raw)
            with tempfile.TemporaryDirectory() as tmp:
                answer = service.load(manifest.resource(resource_id), values, Path(tmp))
            count = len(answer.images) if hasattr(answer, "images") else sum(layer.features for layer in answer)
            print(f"    {resource_id}: {count} recorded")
        for entry in index.values():
            assert token not in json.dumps(entry), "a recorded entry holds the token"


#: Place searches (Nominatim): the text a test searches for, and the name its
#: answer is kept under in ``nominatim/``. Asked as the app asks, one a second
#: with Curio's User-Agent, as Nominatim's usage policy requires.
PLACE_PLAN = {
    "Chicago, Illinois": "chicago-illinois",
    "Golf, Illinois": "golf-illinois",
    "Kenilworth, Illinois": "kenilworth-illinois",
    "Loop, Chicago": "loop-chicago",
    "Nowhere Land, Illinois": "nowhere-land-illinois",
    "Nowhere at all": "none",
}


def place_urls() -> dict[str, str]:
    """Each planned place search's URL, built as the app builds it, and its file."""
    from utk_curio.backend.app.discovery.application import places

    return {places.search_url(text): f"nominatim/{name}.json" for text, name in PLACE_PLAN.items()}


class PlaceRecordingTransport:
    """Wraps the real transport and keeps each place search under its planned name."""

    def __init__(self, index: dict) -> None:
        self.index = index
        self.files = place_urls()
        self.inner = HttpDiscoveryTransport()

    def json_get(self, url, *, credential=None, headers=None):
        body = self.inner.json_get(url, credential=credential, headers=headers)
        name = self.files[url]
        path = FIXTURES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        self.index[url] = {"file": name, "status": 200, "headers": {"Content-Type": "application/json"}}
        print(f"    {len(body):>8}B  {name}  <- {url[:96]}")
        return body


def record_places(slug_filter: str | None, index: dict) -> None:
    from utk_curio.backend.app.discovery.application import places

    if slug_filter and slug_filter != "nominatim":
        return
    print("\n==  OpenStreetMap place search  (nominatim)")
    transport = PlaceRecordingTransport(index)
    for text in PLACE_PLAN:
        print(f"    {text}: {len(places.search_places(transport, text))} places")


#: Map tiles of each photo its service gives as tiles (a ``request`` source's),
#: each kept as the service sends it. Of Cook County's: 16 of downtown Chicago
#: and the coarser tile that covers them, 4 more of their first row to the
#: east, the tile shown as the photo's picture, and one inside the photo's
#: bounds but off the county; then what an Autark map asks for besides, the
#: tiles in view and those one zoom out, to draw those 16, also from two zooms
#: farther out with what lies around them, or the whole county, some of which
#: lie off the photo. Of every other photo: 4 of a city and the coarser tile
#: that covers them, then the picture, then one inside the photo's bounds where
#: nothing was photographed, which its service answers with a JPEG of one color.
#: The USGS answers 404 there, so its photo has none.
#: Whose each photo is and what its license asks stand in its source's manifest.
#: More of a photo's tiles, such as those an example's maps draw and its nodes
#: read, are a set of their own: a list of their ids, zoom, column and row, in
#: ``fixtures/<slug>/<set>.json``, and beside it the zip they are kept in. A
#: tile is in one set alone. ``not-shipped`` is 16 tiles of Cook County's that
#: do not come with Curio, for the tests of what a run downloads.
#: A photo's ``ships`` names the shipped dataflows whose nodes' tiles come with
#: Curio (:func:`shipped_tiles`), in a zip of their own in the source's folder
#: (``tile_store.shipped_zip``).
TILE_PLAN = {
    "source.cookcounty.aerial-imagery-2025@1": {
        "slug": "cookcounty",
        "resource": "photo",
        "tiles": [
            *(f"19/{column}/{row}" for row in range(194864, 194868) for column in range(134528, 134532)),
            "17/33632/48716",
            *(f"19/{column}/194864" for column in range(134532, 134536)),
            "13/2095/3046",
            "19/133620/195659",
            *(f"18/{column}/{row}" for row in (97432, 97433) for column in (67264, 67265)),
            *(f"17/{column}/{row}" for row in range(48715, 48718) for column in range(33631, 33634)
              if (column, row) != (33632, 48716)),
            *(f"16/{column}/{row}" for row in (24357, 24358) for column in (16815, 16816)),
            *(f"9/{column}/{row}" for row in range(189, 192) for column in range(129, 133)),
            *(f"8/{column}/{row}" for row in (94, 95) for column in (64, 65, 66)),
        ],
        "ships": ["41-tile2net-south-loop-sidewalks.json", "42-west-loop-sidewalk-review.json"],
    },
    "source.riodejaneiro.aerial-imagery-2024@1": {
        "slug": "riodejaneiro",
        "resource": "photo",
        "tiles": [
            # Praça XV.
            "19/199266/296424", "19/199267/296424", "19/199266/296425", "19/199267/296425",
            "18/99633/148212",
            "13/3107/4631",
            # The Atlantic, south of Ipanema.
            "19/199229/296720",
        ],
    },
    "source.newyorkstate.aerial-imagery@1": {
        "slug": "newyorkstate",
        "resource": "photo",
        "tiles": [
            # Madison Square, in Manhattan.
            "19/154390/197064", "19/154391/197064", "19/154390/197065", "19/154391/197065",
            "18/77195/98532",
            "13/2370/3017",
            # Pennsylvania.
            "19/150732/195600",
        ],
    },
    "source.netherlands.aerial-imagery-2026@1": {
        "slug": "netherlands",
        "resource": "photo",
        "tiles": [
            # Dam Square, in Amsterdam.
            "19/269270/172292", "19/269271/172292", "19/269270/172293", "19/269271/172293",
            "18/134635/86146",
            "13/4215/2699",
            # Belgium, south of Antwerp.
            "19/268551/175288",
        ],
    },
    "source.france.aerial-imagery@1": {
        "slug": "france",
        "resource": "photo",
        "tiles": [
            # Notre-Dame, in Paris.
            "19/265566/180376", "19/265567/180376", "19/265566/180377", "19/265567/180377",
            "18/132783/90188",
            "13/4146/2907",
            # Spain, in Catalonia.
            "19/263600/195015",
        ],
    },
    "source.usgs.imagery@1": {
        "slug": "usgs",
        "resource": "photo",
        "tiles": [
            # The National Mall, in Washington.
            "16/18746/25072", "16/18747/25072", "16/18746/25073", "16/18747/25073",
            "15/9373/12536",
            "13/1912/3191",
        ],
    },
}

#: Seconds between two tiles asked of one service.
TILE_WAIT_S = 1


def tile_sets(dir_name: str) -> dict[str, list[str]]:
    """The planned tiles of the photo of the source *dir_name*, by the set they
    are in: ``tiles``, which ``TILE_PLAN`` lists, then each that a file lists."""
    plan = TILE_PLAN[dir_name]
    listed = sorted((FIXTURES / plan["slug"]).glob("*.json"))
    return {"tiles": plan["tiles"], **{path.stem: json.loads(path.read_text(encoding="utf-8")) for path in listed}}


def tile_urls(dir_name: str, name: str | None = None) -> dict:
    """Each planned tile of the photo of the source *dir_name*, or of its set
    *name* alone, by its URL."""
    from utk_curio.common.tile_grid import tile_of_id

    sets = tile_sets(dir_name)
    return by_url(dir_name, [tile_of_id(tile) for each in ([name] if name else sets) for tile in sets[each]])


def shipped_tiles(dir_name: str) -> list:
    """The tiles of the photo of the source *dir_name* that come with Curio:
    those the nodes of the dataflows its plan ``ships`` read."""
    from utk_curio.backend.tests.test_frontend.utils import tiles_read

    dataflows = [REPO / "docs" / "examples" / name for name in TILE_PLAN[dir_name].get("ships", ())]
    read = [tiles_read(json.loads(path.read_text(encoding="utf-8"))) for path in dataflows]
    return list(dict.fromkeys(tile for tiles in read for tile in tiles))


def by_url(dir_name: str, tiles: list) -> dict:
    """*tiles* of the photo of the source *dir_name*, each by its URL, built as
    the app builds it."""
    from utk_curio.backend.app.discovery.providers import build_service

    manifest = load_source_manifest(REPO / "discovery" / dir_name)
    photo = manifest.resource(TILE_PLAN[dir_name]["resource"])
    service = build_service(manifest, HttpDiscoveryTransport())
    return {service.tile_address(photo, tile): tile for tile in tiles}


def record_tiles(slug_filter: str | None, index: dict) -> None:
    """Keep the planned tiles of each photo, a set in one zip, by the ids their
    files have, and then those that come with Curio, which are no answers of the
    corpus and so not in its index.

    A tile that a zip of the photo holds is never asked for again, by a run that
    records every source either: another zip gets it from there. Take it out of
    each to record it anew. The others are asked for one at a time, with a wait
    between, and the first request that fails, or whose answer is no tile, is
    the last its service gets.
    """
    import zipfile

    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
    from utk_curio.backend.app.discovery.domain.request_form import request_digest
    from utk_curio.backend.app.discovery.infrastructure.tile_store import shipped_zip
    from utk_curio.backend.app.discovery.providers.request import MAX_BYTES_A_PIXEL, check_tile

    for dir_name, plan in TILE_PLAN.items():
        if slug_filter and plan["slug"] != slug_filter:
            continue
        manifest = load_source_manifest(REPO / "discovery" / dir_name)
        request = manifest.resource(plan["resource"]).request
        size = request.tile.size
        print(f"\n==  {manifest.name}  ({plan['slug']})")
        zips = {FIXTURES / plan["slug"] / f"{each}.zip": tile_urls(dir_name, each) for each in tile_sets(dir_name)}
        corpus = set(zips)
        if tiles := shipped_tiles(dir_name):
            digest = request_digest(manifest.provider.base_url, request)
            zips[shipped_zip(SHIPPED_TILES / dir_name, digest)] = by_url(dir_name, tiles)
        # Each tile a zip of the photo holds, by the id its file has: the file's name and what it holds.
        have: dict[str, tuple[str, bytes]] = {}
        for path in filter(Path.is_file, zips):
            with zipfile.ZipFile(path) as kept:
                have.update({member.partition(".")[0]: (member, kept.read(member)) for member in kept.namelist()})
        transport = HttpDiscoveryTransport()
        asked, over = 0, False
        for path, urls in zips.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(path, "a") as kept:
                held = set(kept.namelist())
                for url, tile in urls.items():
                    if tile.file_id not in have:
                        if asked:
                            time.sleep(TILE_WAIT_S)
                        asked += 1
                        chunks: list[bytes] = []
                        try:
                            transport.download(url, chunks.append, max_bytes=MAX_BYTES_A_PIXEL * size * size)
                            answer = b"".join(chunks)
                            extension = check_tile(answer, size=size, source=manifest.name)
                        except DiscoveryError as exc:
                            print(f"!!  {tile.tile_id} not recorded, and no tile asked for after it: {exc}")
                            over = True
                            break
                        have[tile.file_id] = f"{tile.file_id}.{extension}", answer
                        print(f"    {len(answer):>8}B  {tile.file_id}.{extension}  <- {tile.tile_id}")
                    member, answer = have[tile.file_id]
                    if member not in held:
                        # Dated 1980 and not compressed: the zip holds the answers and nothing of the run.
                        kept.writestr(zipfile.ZipInfo(member), answer)
                        held.add(member)
                    if path in corpus:
                        index[url] = {
                            "file": path.relative_to(FIXTURES).as_posix(),
                            "member": member,
                            "status": 200,
                            "headers": {
                                "Content-Type": "image/jpeg" if member.endswith(".jpg") else "image/png",
                                "Content-Length": str(kept.getinfo(member).file_size),
                            },
                        }
            print(f"    {asked} asked for, {len(held)} held, {path.stat().st_size:,}B  {path.parent.name}/{path.name}")
            if over:
                break


#: The answers ``test_provider_contracts.py`` reads, with an index of their
#: own, as ``overpass/`` has: the main corpus's Overture answers are a
#: stand-in (``overture_fixture.py``), and the checks read the real ones.
CONTRACTS = FIXTURES / "contracts"

#: The contract checks that read no answer of their own: the guard's, and
#: Mapillary's, which reads the main corpus's (``--only mapillary``).
CONTRACT_CHECKS_LEFT_OUT = (
    "test_the_socket_guard_is_armed_here",
    "test_a_mapillary_search_still_carries_what_the_rows_read",
)


def _contract_suffix(body: str, content_type: str) -> str:
    """The extension a recorded answer is kept under: its content type's, or
    else what its body looks like."""
    kind = content_type.split(";", 1)[0].strip().lower()
    for word in ("json", "xml", "html"):
        if word in kind:
            return word
    return "xml" if body.lstrip().startswith("<") else "json"


class ContractRecordingTransport:
    """The real transport, keeping each answer the contract checks get, named
    after its portal's host and its turn there (``<host>-<n>.<ext>``)."""

    def __init__(self) -> None:
        self.inner = HttpDiscoveryTransport()
        #: Each URL asked, in order: its file name, body and content type.
        self.answers: dict[str, tuple[str, str, str]] = {}
        #: Each request no answer came back to, with why.
        self.unanswered: list[str] = []
        self._turns: dict[str, int] = {}

    def get_page(self, url, *, credential=None, headers=None):
        from urllib.parse import urlsplit

        if url in self.answers:
            _, body, content_type = self.answers[url]
            return body, {"Content-Type": content_type}
        try:
            body, response_headers = self.inner.get_page(url, credential=credential, headers=headers)
        except Exception as exc:  # noqa: BLE001 - kept, then raised as the check would see it
            self.unanswered.append(f"{url}: {type(exc).__name__}: {exc}")
            raise
        content_type = next(
            (value for name, value in response_headers.items() if name.lower() == "content-type"), ""
        )
        host = urlsplit(url).hostname or "portal"
        self._turns[host] = self._turns.get(host, 0) + 1
        name = f"{host}-{self._turns[host]}.{_contract_suffix(body, content_type)}"
        self.answers[url] = (name, body, content_type)
        print(f"    {len(body.encode('utf-8')):>8}B  {name}  <- {url[:96]}")
        return body, {"Content-Type": content_type}

    def json_get(self, url, *, credential=None, headers=None):
        return self.get_page(url, credential=credential, headers=headers)[0]

    def download(self, *a, **k):  # pragma: no cover - the checks read metadata only
        raise NotImplementedError("the contract checks download nothing")


def record_contracts() -> int:
    """Run the contract checks against the real portals and keep the answers
    they get in ``fixtures/contracts/``, which the checks then read.

    The checks themselves are run, through a transport that records, rather
    than their URLs listed here, so what is kept is just what they ask:
    Overture's walk from its catalog to the latest release's first item
    among it. Nothing is written unless every request was answered, so a
    portal that did not answer this time leaves the recordings as they were.
    Otherwise the folder is written anew, and an answer no check asks for any
    more goes. A check that fails on the new answers is named, and its
    answers are kept: that is the change CI will report.

    Returns 1 when a request went unanswered or a check fails, else 0.
    """
    import shutil

    import pytest  # the checks fail through pytest's outcomes

    from utk_curio.backend.tests.test_discovery import test_provider_contracts as contracts

    checks = {name: check for name, check in vars(contracts).items()
              if name.startswith("test_") and callable(check)}
    missing = [name for name in CONTRACT_CHECKS_LEFT_OUT if name not in checks]
    if missing:
        raise SystemExit(f"test_provider_contracts.py has no check {', '.join(missing)}: "
                         f"update CONTRACT_CHECKS_LEFT_OUT")
    transport = ContractRecordingTransport()
    recorded = contracts.recorded
    contracts.recorded = lambda root: transport if root == contracts.RECORDINGS else recorded(root)
    print("\n==  contract checks  (contracts)")
    failing = []
    try:
        for name, check in checks.items():
            if name in CONTRACT_CHECKS_LEFT_OUT:
                continue
            try:
                check()
            except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001 - reported below
                first = (str(exc).strip().splitlines() or [""])[0]
                failing.append(f"{name}: {type(exc).__name__}: {first}")
    finally:
        contracts.recorded = recorded

    if transport.unanswered:
        print(f"\n!!  {CONTRACTS} left as it was: no answer came back to")
        for request in transport.unanswered:
            print(f"    {request}")
        return 1
    shutil.rmtree(CONTRACTS, ignore_errors=True)
    CONTRACTS.mkdir(parents=True)
    index = {}
    for url, (name, body, content_type) in transport.answers.items():
        (CONTRACTS / name).write_text(body, encoding="utf-8")
        index[url] = {"file": name, "status": 200, "headers": {"Content-Type": content_type}}
    index_path = CONTRACTS / "index.json"
    index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"\nwrote {index_path} ({len(index)} entries)")
    if failing:
        print("\n!!  these checks fail on the new answers; adjust the provider:")
        for failure in failing:
            print(f"    {failure}")
        return 1
    return 0


def record(slug_filter: str | None) -> int:
    if slug_filter == "contracts":
        # The main index is left exactly as it is.
        return record_contracts()
    index_path = FIXTURES / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}

    for dir_name, plan in PLAN.items():
        if slug_filter and plan["slug"] != slug_filter:
            continue
        source = REPO / "discovery" / dir_name
        if not source.is_dir():
            print(f"!!  {dir_name} is not in discovery/ - skipped")
            continue
        manifest = load_source_manifest(source)
        print(f"\n==  {manifest.name}  ({plan['slug']})")
        transport = RecordingTransport(plan["slug"], index)
        provider = build_provider(manifest, transport)
        try:
            # The app's own default, imported rather than restated. A corpus
            # recorded at any other limit answers a question the app never
            # asks: the limit is in the Socrata and CKAN request URLs, so a
            # recording at 5 is simply missing when the browser asks for 20,
            # and the only symptom is an empty result list in a browser test.
            page = provider.search(SearchQuery(text=plan["q"], limit=DEFAULT_SEARCH_LIMIT))
        except Exception as exc:  # noqa: BLE001 - a portal being down is not a crash
            print(f"    search failed: {type(exc).__name__}: {exc}")
            continue
        print(f"    -> {len(page.resources)} rows")
        if page.resources:
            first = page.resources[0]
            try:
                provider.describe(first.resource_id)
                print(f"    described {first.resource_id}")
            except Exception as exc:  # noqa: BLE001
                print(f"    describe failed: {type(exc).__name__}: {exc}")
        for resource_id, fmt in EXPORT_PLAN.get(dir_name, ()):
            try:
                target = provider.download_url(resource_id, fmt)
                print(f"    export of {resource_id}: {target.made(False) or 'being made'}, "
                      f"then {target.made(True) or 'still being made'}")
            except Exception as exc:  # noqa: BLE001 - a portal being down is not a crash
                print(f"    export of {resource_id} failed: {type(exc).__name__}: {exc}")
        for resource_id in DESCRIBE_PLAN.get(dir_name, ()):
            try:
                detail = provider.describe(resource_id)
                print(f"    described {resource_id}: {detail.unavailable_reason or 'it downloads'}")
            except Exception as exc:  # noqa: BLE001
                print(f"    describe of {resource_id} failed: {type(exc).__name__}: {exc}")
        for words in plan.get("also", ()):
            try:
                found = provider.search(SearchQuery(text=words, limit=DEFAULT_SEARCH_LIMIT))
                print(f"    {words!r} -> {len(found.resources)} rows")
            except Exception as exc:  # noqa: BLE001 - a portal being down is not a crash
                print(f"    the search for {words!r} failed: {type(exc).__name__}: {exc}")

    record_storage(slug_filter, index)
    record_services(slug_filter, index)
    record_models(slug_filter, index)
    record_places(slug_filter, index)
    record_tiles(slug_filter, index)

    FIXTURES.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"\nwrote {index_path} ({len(index)} entries)")
    return record_contracts() if slug_filter is None else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        help="record one provider slug (socrata, ckan, arcgis, wfs, s3, huggingface, sideseeing, idot, "
             "mapillary, huggingface-models, nominatim, cookcounty, riodejaneiro, newyorkstate, netherlands, france, "
             "usgs), or the contract checks' answers (contracts)",
    )
    sys.exit(record(parser.parse_args().only))
