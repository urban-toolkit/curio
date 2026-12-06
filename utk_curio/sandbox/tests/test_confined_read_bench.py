"""Diagnostic only, on tmp/confined-read-bench: what a geo read costs in a
fresh confined child, against the same read in the server's process.

Each child is started as a confined read would start: a fork of the zygote,
the execution account, seccomp, the file linked into the child's own folder,
and the finished reply left in that folder, which the server opens without
following a link, checks is a regular file and reads. Each in-process read is
what the sandbox's routes do today, under the same cwd lock.

The test ends with ``pytest.fail`` carrying every number, so the job's JUnit
keeps them. Fixtures are made in the test's own folder; nothing reaches an
outside site.
"""

import contextlib
import json
import math
import os
import shutil
import stat
import statistics
import sys
import threading
import time

import pytest

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="confined reads need Linux (fork, seccomp, setuid)",
)

try:  # pragma: no cover - probe
    import pyseccomp  # noqa: F401

    HAS_PYSECCOMP = True
except Exception:  # pragma: no cover - probe
    HAS_PYSECCOMP = False

EXEC_USER = "curio-exec"
MEMORY_MB = 2048
WALL_TIMEOUT = 120
REPS = 21
WARMUP = 2
BURST = 20
BURST_ROUNDS = 3
BURST_SLOTS = (2, 4, 8)
PROPOSED_SLOTS = 4
MAX_CELLS = 4096 * 4096
MAX_SIDE = 8192
MARK = "CONFINED_READ_BENCH"


# ---------------------------------------------------------------------------
# What the child runs: node code, the body of userCode, reading input_0
# ---------------------------------------------------------------------------

_STATS = (
    '    return _json.dumps({"began": _began, "ended": _time.time(),\n'
    '                        "maxrss_kb": _resource.getrusage(_resource.RUSAGE_SELF).ru_maxrss})\n'
)

NOOP_CODE = (
    "    import json as _json\n"
    "    import resource as _resource\n"
    "    import time as _time\n"
    "    _began = _time.time()\n"
) + _STATS

FRAME_CODE = (
    "    import json as _json\n"
    "    import resource as _resource\n"
    "    import time as _time\n"
    "    from utk_curio.sandbox.util.parsers import parseOutput as _parse_output\n"
    "    _began = _time.time()\n"
    "    _frame = input_0 if ROWS is None else input_0.head(ROWS)\n"
    "    _data = _parse_output(_frame)\n"
    '    with open("reply.json", "w", encoding="utf-8") as _handle:\n'
    '        _handle.write(_json.dumps(_data, separators=(",", ":"), allow_nan=False))\n'
) + _STATS

VECTOR_FILE_CODE = (
    "    import json as _json\n"
    "    import resource as _resource\n"
    "    import time as _time\n"
    "    import geopandas as _gpd\n"
    "    from utk_curio.sandbox.util.parsers import parseOutput as _parse_output\n"
    "    _began = _time.time()\n"
    "    _data = _parse_output(_gpd.read_file(input_0).head(100))\n"
    '    with open("reply.json", "w", encoding="utf-8") as _handle:\n'
    '        _handle.write(_json.dumps(_data, separators=(",", ":"), allow_nan=False))\n'
) + _STATS

RASTER_CODE = (
    "    import json as _json\n"
    "    import resource as _resource\n"
    "    import time as _time\n"
    "    from rasterio.shutil import copy as _copy_raster\n"
    "    from utk_curio.sandbox.util.rasters import raster_meta as _raster_meta\n"
    "    _began = _time.time()\n"
    "    _meta = _raster_meta(input_0)\n"
    '    _large = (_meta["width"] * _meta["height"] > MAX_CELLS\n'
    '              or max(_meta["width"], _meta["height"]) > MAX_SIDE)\n'
    "    if not _large:\n"
    '        _copy_raster(input_0, "reply.tif", driver="GTiff", COMPRESS="DEFLATE")\n'
    "    input_0.close()\n"
    '    with open("reply.json", "w", encoding="utf-8") as _handle:\n'
    '        _handle.write(_json.dumps({"meta": _meta, "tooLarge": _large}))\n'
).replace("MAX_CELLS", str(MAX_CELLS)).replace("MAX_SIDE", str(MAX_SIDE)) + _STATS


def _frame_code(rows):
    return FRAME_CODE.replace("ROWS", repr(rows))


# ---------------------------------------------------------------------------
# Fixtures, all made here
# ---------------------------------------------------------------------------

def _polygons(count, seed):
    import geopandas as gpd
    import numpy as np
    import shapely

    rng = np.random.default_rng(seed)
    x = rng.uniform(-74.05, -73.75, count)
    y = rng.uniform(40.60, 40.90, count)
    size = 0.0004
    return gpd.GeoDataFrame(
        {
            "id": np.arange(count),
            "height": rng.uniform(3, 120, count).round(2),
            "use": rng.choice(["res", "com", "ind", "mix"], count),
        },
        geometry=shapely.box(x, y, x + size, y + size),
        crs="EPSG:4326",
    )


def _write_raster(path, *, width, height, count, dtype, seed, noise):
    """A GeoTIFF, tiled and uncompressed, written a strip at a time: a smooth
    field, with random low bits when *noise*, so DEFLATE has work to do."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.windows import Window

    rng = np.random.default_rng(seed)
    profile = {
        "driver": "GTiff", "width": width, "height": height, "count": count,
        "dtype": dtype, "crs": "EPSG:32618", "nodata": 0,
        "transform": from_origin(580000.0, 4520000.0, 1.0, 1.0),
        "tiled": True, "blockxsize": 256, "blockysize": 256,
    }
    columns = np.arange(width, dtype=np.float32)
    strip = 512
    with rasterio.open(path, "w", **profile) as out:
        for top in range(0, height, strip):
            rows = min(strip, height - top)
            r = np.arange(top, top + rows, dtype=np.float32)[:, None]
            smooth = (np.sin(r / 211.0) + np.cos(columns / 173.0)) * 1000.0 + 3000.0
            for band in range(1, count + 1):
                if noise:
                    low = rng.integers(0, 256, size=(rows, width), dtype=np.uint16)
                    data = (smooth.astype(np.uint16) + low).astype(dtype)
                else:
                    data = (smooth + band).astype(dtype)
                out.write(data, band, window=Window(0, top, width, rows))


def _store_raster(path):
    import rasterio

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    dataset = rasterio.open(path)
    try:
        return save_to_duckdb(dataset)
    finally:
        dataset.close()


# ---------------------------------------------------------------------------
# One read, two ways
# ---------------------------------------------------------------------------

def _launch_dir():
    return os.environ.get("CURIO_LAUNCH_CWD")


def _in_process_frame(art_id, rows):
    from utk_curio.sandbox.app.worker import chdir_locked
    from utk_curio.sandbox.util.parsers import load_artifact, parseOutput

    with chdir_locked(_launch_dir()):
        raw = load_artifact(art_id)
        if rows is not None:
            raw = raw.head(rows)
        data = parseOutput(raw)
    return json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _in_process_vector_file(path):
    import geopandas as gpd

    from utk_curio.sandbox.app.worker import chdir_locked
    from utk_curio.sandbox.util.parsers import parseOutput

    with chdir_locked(_launch_dir()):
        data = parseOutput(gpd.read_file(path).head(100))
    return json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _in_process_raster(art_id):
    from utk_curio.sandbox.app.worker import chdir_locked
    from utk_curio.sandbox.util.rasters import RasterRefused, serve_raster

    with chdir_locked(_launch_dir()):
        try:
            payload, meta = serve_raster(art_id, max_cells=MAX_CELLS, max_side=MAX_SIDE)
        except RasterRefused as refused:
            payload, meta = b"", refused.meta
    return payload + json.dumps(meta).encode("utf-8")


def _read_reply(path):
    """The child's reply, as a server reads a file a child wrote: opened
    without following a link and without waiting on a FIFO, then checked to
    be a regular file before a byte is read."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise AssertionError(f"the reply {path} is not a regular file")
        buffer = bytearray(info.st_size)
        view = memoryview(buffer)
        done = 0
        while done < info.st_size:
            count = os.readv(fd, [view[done:]])
            if count == 0:
                break
            done += count
        return bytes(view[:done])
    finally:
        os.close(fd)


def _child_read(config, code, *, art_id=None, file_path=None):
    from utk_curio.sandbox.isolation import protocol, supervisor
    from utk_curio.sandbox.util import staging
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    started = time.perf_counter()
    scratch = supervisor.make_scratch_dir(str(_shared_data_dir()), exec_uid=config.exec_uid)
    made = time.perf_counter()
    try:
        if art_id is not None:
            spec = staging.stage_input(art_id, scratch)
        elif file_path is not None:
            name = "in" + os.path.splitext(file_path)[1]
            os.link(file_path, os.path.join(scratch, name))
            spec = {"kind": "str", "value": name}
        else:
            spec = {"kind": "none"}
        staged = time.perf_counter()
        request = protocol.build_exec_request(
            code=code, node_type="bench/confined-read", data_type="",
            scratch_dir=scratch, input_spec=spec, work_dir=None,
            limits=config.limits, wall_timeout=config.wall_timeout,
        )
        client = supervisor.ZygoteClient(config.socket_path)
        wall_before = time.time()
        exit_code, signal_number, timed_out = client.run(request, wall_timeout=config.wall_timeout)
        wall_after = time.time()
        ran = time.perf_counter()
        if timed_out or exit_code not in (0, None) or signal_number is not None:
            raise AssertionError(
                f"the child died: exit {exit_code}, signal {signal_number}, "
                f"timed out {timed_out}, memory {client.memory}"
            )
        manifest = supervisor.read_child_manifest(scratch)
        if not manifest["ok"]:
            raise AssertionError(f"the read failed in the child: {manifest['stderr'][-3000:]}")
        stats = json.loads(manifest["output"]["value"])
        read_manifest = time.perf_counter()
        reply_bytes = 0
        for name in ("reply.json", "reply.tif"):
            path = protocol.resolve_in_scratch(scratch, name)
            if os.path.lexists(path):
                reply_bytes += len(_read_reply(path))
        replied = time.perf_counter()
    finally:
        supervisor.cleanup_scratch(scratch)
    ended = time.perf_counter()
    return {
        "total": ended - started,
        "scratch": made - started,
        "stage": staged - made,
        "run": ran - staged,
        "launch": stats["began"] - wall_before,
        "work": stats["ended"] - stats["began"],
        "finish": wall_after - stats["ended"],
        "manifest": read_manifest - ran,
        "reply": replied - read_manifest,
        "cleanup": ended - replied,
        "reply_bytes": reply_bytes,
        "maxrss_kb": stats["maxrss_kb"],
    }


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------

def _ms(seconds):
    return round(seconds * 1000.0, 1)


def _nearest_rank(ordered, percent):
    index = max(0, min(len(ordered) - 1, math.ceil(percent / 100.0 * len(ordered)) - 1))
    return ordered[index]


def _summary(values):
    ordered = sorted(values)
    if not ordered:
        return {"n": 0}
    return {
        "n": len(ordered),
        "median_ms": _ms(statistics.median(ordered)),
        "p95_ms": _ms(_nearest_rank(ordered, 95)),
        "min_ms": _ms(ordered[0]),
        "max_ms": _ms(ordered[-1]),
    }


def _series(config, *, code, in_process, art_id=None, file_path=None, reps=REPS):
    """*reps* reads each way after WARMUP of each, alternating which goes
    first, with the child's parts and the paired differences."""
    children, inline, pairs = [], [], []
    reply_bytes = 0
    for index in range(WARMUP + reps):
        if index % 2 == 0:
            child = _child_read(config, code, art_id=art_id, file_path=file_path)
            began = time.perf_counter()
            in_process()
            own = time.perf_counter() - began
        else:
            began = time.perf_counter()
            in_process()
            own = time.perf_counter() - began
            child = _child_read(config, code, art_id=art_id, file_path=file_path)
        if index < WARMUP:
            continue
        children.append(child)
        inline.append(own)
        pairs.append(child["total"] - own)
        reply_bytes = child["reply_bytes"]
    parts = {
        key: _ms(statistics.median([child[key] for child in children]))
        for key in ("scratch", "stage", "run", "launch", "work", "finish", "manifest", "reply", "cleanup")
    }
    copy_rates = [
        child["reply_bytes"] / child["reply"] / 1e6 for child in children if child["reply"] > 0
    ]
    return {
        "in_process": _summary(inline),
        "child": _summary([child["total"] for child in children]),
        "extra_paired": _summary(pairs),
        "extra_median_ms": _ms(
            statistics.median([c["total"] for c in children]) - statistics.median(inline)
        ),
        "extra_p95_ms": _ms(
            _nearest_rank(sorted(c["total"] for c in children), 95) - _nearest_rank(sorted(inline), 95)
        ),
        "child_parts_median_ms": parts,
        "child_maxrss_mb_median": round(statistics.median([c["maxrss_kb"] for c in children]) / 1024.0, 1),
        "child_maxrss_mb_max": round(max(c["maxrss_kb"] for c in children) / 1024.0, 1),
        "reply_mb": round(reply_bytes / 1e6, 2),
        "reply_read_mb_per_s_median": round(statistics.median(copy_rates), 1) if copy_rates else None,
    }


def _burst(read, *, slots=None, count=BURST):
    barrier = threading.Barrier(count + 1)
    gate = threading.BoundedSemaphore(slots) if slots else contextlib.nullcontext()
    latencies = [0.0] * count
    errors = []

    def one(index):
        barrier.wait()
        began = time.perf_counter()
        try:
            with gate:
                read()
        except Exception as exc:  # noqa: BLE001 - counted, reported
            errors.append(repr(exc)[:300])
        latencies[index] = time.perf_counter() - began

    threads = [threading.Thread(target=one, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    barrier.wait()
    began = time.perf_counter()
    for thread in threads:
        thread.join()
    return time.perf_counter() - began, latencies, errors


def _bursts(read, *, slots=None):
    totals, latencies, errors = [], [], []
    _burst(read, slots=slots)  # warm-up round, not counted
    for _round in range(BURST_ROUNDS):
        total, each, failed = _burst(read, slots=slots)
        totals.append(total)
        latencies.extend(each)
        errors.extend(failed)
    return {
        "total_ms_median": _ms(statistics.median(totals)),
        "total_ms_max": _ms(max(totals)),
        "latency": _summary(latencies),
        "errors": errors[:3],
    }


# ---------------------------------------------------------------------------
# The zygote, as a server with an execution account starts it
# ---------------------------------------------------------------------------

@pytest.fixture
def bench_root(tmp_path_factory, monkeypatch):
    import pwd

    from utk_curio.sandbox.util.db import init_db, release_connection

    if os.getuid() != 0:
        pytest.fail("the bench starts its children as the execution account, so it runs as root")
    try:
        pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account does not exist on this host")

    root = tmp_path_factory.mktemp("confined-read", numbered=True)
    current = root
    while str(current) != os.path.dirname(str(current)):
        try:
            os.chmod(current, 0o711)
        except OSError:
            break
        current = current.parent

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(root))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(root / "data"))
    monkeypatch.setenv("CURIO_EXEC_SOCKET", str(root / "zygote.sock"))
    monkeypatch.setenv("CURIO_EXEC_TIMEOUT", str(WALL_TIMEOUT))
    monkeypatch.setenv("CURIO_EXEC_MEMORY_MB", str(MEMORY_MB))
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    release_connection()
    init_db()
    os.chmod(root / "data", 0o711)
    try:
        yield root
    finally:
        release_connection()


@contextlib.contextmanager
def _zygote(monkeypatch, *, warm):
    from utk_curio.sandbox.isolation import lifecycle, runner

    if warm:
        monkeypatch.setenv("CURIO_BENCH_WARM_READERS", "1")
    else:
        monkeypatch.delenv("CURIO_BENCH_WARM_READERS", raising=False)
    config = runner.IsolationConfig.from_environment()
    lifecycle.ensure_running(config, exec_user=EXEC_USER, require_seccomp=HAS_PYSECCOMP)
    try:
        yield config
    finally:
        lifecycle.shutdown()


def _measure(results, name, run):
    began = time.perf_counter()
    try:
        results[name] = run()
    except Exception as exc:  # noqa: BLE001 - one variant's failure keeps the others' numbers
        import traceback

        results[name] = {"error": repr(exc)[:500], "trace": traceback.format_exc()[-1500:]}
    results[name]["seconds"] = round(time.perf_counter() - began, 1)


def test_confined_read_speed(bench_root, monkeypatch):
    import rasterio

    from utk_curio.sandbox.isolation import lifecycle, supervisor
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    results = {"env": {
        "cpus": os.cpu_count(),
        "usable_cpus": supervisor.usable_cpus(),
        "kernel": os.uname().release,
        "python": sys.version.split()[0],
        "gdal": rasterio.__gdal_version__,
        "seccomp": HAS_PYSECCOMP,
        "memory_mb": MEMORY_MB,
        "reps": REPS,
    }}
    big = []
    try:
        began = time.perf_counter()
        store = bench_root / "store-files"
        store.mkdir()
        small = save_to_duckdb(_polygons(1_000, 1))
        preview = save_to_duckdb(_polygons(50_000, 2))
        geojson = str(store / "parcels.geojson")
        _polygons(1_000, 3).to_file(geojson, driver="GeoJSON")
        small_tif = str(store / "small.tif")
        _write_raster(small_tif, width=1024, height=1024, count=1, dtype="float32", seed=4, noise=False)
        small_raster = _store_raster(small_tif)
        tif_100 = str(store / "100mb.tif")
        big.append(tif_100)
        _write_raster(tif_100, width=4096, height=4096, count=3, dtype="uint16", seed=5, noise=True)
        raster_100 = _store_raster(tif_100)
        raster_1g = None
        tif_1g = str(store / "1gb.tif")
        if shutil.disk_usage(str(store)).free > 4 * (1 << 30):
            big.append(tif_1g)
            _write_raster(tif_1g, width=16384, height=16384, count=1, dtype="float32", seed=6, noise=False)
            raster_1g = _store_raster(tif_1g)
        results["env"]["fixtures_s"] = round(time.perf_counter() - began, 1)
        results["env"]["fixture_mb"] = {
            name: round(os.path.getsize(path) / 1e6, 1)
            for name, path in (("geojson", geojson), ("small_tif", small_tif), ("tif_100", tif_100),
                               ("tif_1g", tif_1g))
            if os.path.exists(path)
        }

        variants = {
            "noop": dict(code=NOOP_CODE, in_process=lambda: None),
            "small_geoparquet_1k": dict(code=_frame_code(None), art_id=small,
                                        in_process=lambda: _in_process_frame(small, None)),
            "preview_geoparquet_50k_to_100": dict(code=_frame_code(100), art_id=preview,
                                                  in_process=lambda: _in_process_frame(preview, 100)),
            "geojson_1k_to_100": dict(code=VECTOR_FILE_CODE, file_path=geojson,
                                      in_process=lambda: _in_process_vector_file(geojson)),
            "small_raster_4mb": dict(code=RASTER_CODE, art_id=small_raster,
                                     in_process=lambda: _in_process_raster(small_raster)),
        }
        if raster_1g is not None:
            variants["raster_1gb_refused"] = dict(code=RASTER_CODE, art_id=raster_1g,
                                                  in_process=lambda: _in_process_raster(raster_1g))

        # Today's zygote: the geo readers a raster read needs are imported
        # by each child.
        with _zygote(monkeypatch, warm=False) as config:
            results["env"]["memory_limit"] = list(lifecycle.memory_limit())
            results["env"]["node_slots"] = config.parallelism
            today = results.setdefault("today", {})
            for name, variant in variants.items():
                _measure(today, name, lambda variant=variant: _series(config, **variant))

        # A zygote with rasterio and pyogrio imported before its first fork.
        with _zygote(monkeypatch, warm=True) as config:
            warm = results.setdefault("warm", {})
            for name, variant in variants.items():
                _measure(warm, name, lambda variant=variant: _series(config, **variant))
            _measure(warm, "raster_100mb", lambda: _series(
                config, code=RASTER_CODE, art_id=raster_100,
                in_process=lambda: _in_process_raster(raster_100),
            ))

            bursts = results.setdefault("burst_small_geoparquet", {})
            _measure(bursts, "in_process_today_cwd_lock", lambda: _bursts(
                lambda: _in_process_frame(small, None)))
            _measure(bursts, "in_process_no_lock", lambda: _bursts(
                lambda: _in_process_frame_unlocked(small)))
            for slots in BURST_SLOTS:
                _measure(bursts, f"children_{slots}_slots", lambda slots=slots: _bursts(
                    lambda: _child_read(config, _frame_code(None), art_id=small), slots=slots))
            raster_bursts = results.setdefault("burst_small_raster", {})
            _measure(raster_bursts, "in_process_today_cwd_lock", lambda: _bursts(
                lambda: _in_process_raster(small_raster)))
            _measure(raster_bursts, f"children_{PROPOSED_SLOTS}_slots", lambda: _bursts(
                lambda: _child_read(config, RASTER_CODE, art_id=small_raster), slots=PROPOSED_SLOTS))
    finally:
        for path in big:
            with contextlib.suppress(OSError):
                os.remove(path)

    results["gate"] = _gate(results)
    line = MARK + " " + json.dumps(results, separators=(",", ":"), default=str)
    print(line, flush=True)
    pytest.fail(line)


def _in_process_frame_unlocked(art_id):
    from utk_curio.sandbox.util.parsers import load_artifact, parseOutput

    data = parseOutput(load_artifact(art_id))
    return json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _gate(results):
    """The owner's gate: a small read's median extra over 75 ms, or a burst
    of 20 that adds over 0.5 s with the proposed read slots."""
    verdict = {}
    try:
        verdict["small_read_extra_median_ms"] = results["warm"]["small_geoparquet_1k"]["extra_paired"]["median_ms"]
        verdict["small_read_over_75ms"] = verdict["small_read_extra_median_ms"] > 75
    except (KeyError, TypeError):
        verdict["small_read"] = "not measured"
    try:
        bursts = results["burst_small_geoparquet"]
        added = (bursts[f"children_{PROPOSED_SLOTS}_slots"]["total_ms_median"]
                 - bursts["in_process_today_cwd_lock"]["total_ms_median"])
        verdict["burst_added_ms"] = round(added, 1)
        verdict["burst_over_500ms"] = added > 500
    except (KeyError, TypeError):
        verdict["burst"] = "not measured"
    return verdict
