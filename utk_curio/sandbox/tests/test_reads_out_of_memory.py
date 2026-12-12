"""A read of a dataset's file that runs out of memory, as a read's process
does past its address-space cap (``RLIMIT_AS``), is refused as a read that
cannot be made now, 503 ``runner-unavailable``, in words that say so, its
``meta`` marked (``reads.OUT_OF_MEMORY``), by which the backend tells it
(``backend/app/reads.ran_out_of_memory``): the reads ``dataset.count``,
``media.refs`` and ``carry.paths`` (``kinds._the_files_own_answer``). Any
other read that meets an ``ENOMEM`` raised with its number is refused 503
in words that name its open, its ``meta`` marked the same way
(``reads.refusal_of``). A read whose kind runs out of memory otherwise,
Python's ``MemoryError``, Arrow's among them, or GDAL's own, which pyogrio
and rasterio each raise an error of their own while handling, is refused 503
in words that say it needed more memory than a read may use, its ``meta``
marked, while rasterio's error raised for another of GDAL's errors keeps the
422 of a raster rasterio could not read.

Each read is made in this process, with isolation off, the function of the
read that reads the file standing in for one that runs out of memory: it
raises what an allocation or an open past the cap raises. Names main lacks
are looked up inside the tests, so the module imports there and each test
fails on its own.
"""
from __future__ import annotations

import errno
import importlib
import os

import pytest

#: Each read of a dataset's file the backend asks for, by its kind: the
#: module of the function the read reads the file with, that function's
#: name, and the options the read is asked with.
READS = {
    "dataset.count": ("utk_curio.sandbox.reads.counts", "counted", {"format": "csv", "maxJsonBytes": 1 << 20}),
    "media.refs": ("utk_curio.sandbox.util.saved_rows", "refs_in_json", {"format": "json"}),
    "carry.paths": ("utk_curio.sandbox.util.saved_rows", "paths_to_point", {"keptFolder": "/kept"}),
}


def _runs_out_of_memory(how):
    """A stand-in of the function that reads the file, which runs out of
    memory as *how* says: ``python``, a ``MemoryError``, as an allocation
    past a read's address-space cap raises; ``arrow``, Arrow's
    ``ArrowMemoryError``, a ``MemoryError`` too; ``while-handling-one``,
    another error, raised while a ``MemoryError`` was handled; ``enomem``,
    an ``OSError`` that carries ``ENOMEM``, as an open or a map past that
    cap raises it with its number; ``gdal``, GDAL's own
    ``CPLE_OutOfMemoryError``, which pyogrio raises an error of its own
    while handling; ``rasterio``, the same error of rasterio's classes,
    which rasterio raises an error of its own while handling
    (:func:`_rasterio_raises_for`)."""
    def read(*_args, **_kwargs):
        if how == "python":
            raise MemoryError()
        if how == "arrow":
            import pyarrow

            raise pyarrow.ArrowMemoryError("malloc of size 1048576 failed")
        if how == "enomem":
            raise OSError(errno.ENOMEM, os.strerror(errno.ENOMEM))
        if how == "gdal":
            from pyogrio._err import CPLE_OutOfMemoryError
            from pyogrio.errors import DataLayerError

            try:
                raise CPLE_OutOfMemoryError(3, 2, "Out of memory allocating 1048576 bytes")
            except CPLE_OutOfMemoryError as gdals:
                raise DataLayerError(str(gdals)) from None
        if how == "rasterio":
            _rasterio_raises_for("CPLE_OutOfMemoryError", 2, "Out of memory allocating 1048576 bytes")
        try:
            raise MemoryError()
        except MemoryError:
            raise ValueError("the rows could not be read") from None
    return read


def _rasterio_raises_for(gdals, number, said):
    """Raise rasterio's own error, ``RasterioIOError``, in GDAL's words
    *said*, while handling GDAL's error *gdals* of rasterio's classes, whose
    number is *number*: as rasterio raises its own for an error of GDAL's,
    inside an ``except CPLE_BaseError`` of its own."""
    import rasterio._err
    from rasterio.errors import RasterioIOError

    try:
        raise getattr(rasterio._err, gdals)(3, number, said)
    except rasterio._err.CPLE_BaseError as gdal_error:
        raise RasterioIOError(str(gdal_error))


@pytest.mark.parametrize("how", ["python", "arrow", "while-handling-one", "enomem"])
@pytest.mark.parametrize("kind", list(READS))
def test_a_read_of_a_datasets_file_that_runs_out_of_memory_is_refused_503_in_words_that_say_so(
    workspace, monkeypatch, kind, how,
):
    """The read *kind*, whose function that reads the file runs out of
    memory as *how* says, is refused 503 ``runner-unavailable`` in words
    that say so, its ``meta`` marked."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import ReadRefused

    module, name, options = READS[kind]
    monkeypatch.setattr(importlib.import_module(module), name, _runs_out_of_memory(how))
    data = workspace / "datasets" / "stops@1" / "data" / "stops.csv"
    data.parent.mkdir(parents=True)
    data.write_text("stop,riders\nalpha,1\n", encoding="utf-8")

    with pytest.raises(ReadRefused) as caught:
        reads.read(kind, [reads.file(data)], options)

    refused = caught.value
    assert (refused.status, refused.code, str(refused)) == (
        503, "runner-unavailable", "The dataset's file could not be read now: out of memory",
    ), (refused.status, refused.code, str(refused))
    assert refused.meta == {"outOfMemory": True}, refused.meta


@pytest.mark.parametrize("error, marked", [("ENOMEM", True), ("EMFILE", False)])
def test_a_reads_open_out_of_memory_is_refused_503_marked_as_out_of_memory(tmp_path, error, marked):
    """A read whose open of its file cannot be made now, raised with its
    number, is refused 503 ``runner-unavailable`` in words that name the
    file and say why (``reads.refusal_of``): one out of memory, ``ENOMEM``,
    as a read's process meets past its address-space cap, has its ``meta``
    marked as a read that ran out of memory (``reads.OUT_OF_MEMORY``); one
    out of open files has none."""
    from utk_curio.sandbox import reads

    number = getattr(errno, error)
    opened = OSError(number, os.strerror(number), str(tmp_path / "rows.json"))

    refused = reads.refusal_of(opened, [str(tmp_path)])

    assert refused == {
        "status": 503, "code": "runner-unavailable",
        "message": f"rows.json could not be opened now: {os.strerror(number)}",
        "meta": {"outOfMemory": True} if marked else None,
    }, refused


#: What a read whose kind ran out of memory as it ran says
#: (``reads.refusal_of``).
PAST_A_READS_MEMORY = "This read needed more memory than a read may use."

#: A JavaScript node's result line of another layout than its wrapper writes,
#: which the read ``js.result`` parses.
RESULT_LINE = b'{"value": [1, 2], "success": true, "logs": []}'


@pytest.mark.parametrize("how", ["python", "arrow", "while-handling-one", "gdal", "rasterio"])
def test_a_read_whose_kind_runs_out_of_memory_is_refused_503_in_words_that_say_it_passed_a_reads_memory(
    tmp_path, how,
):
    """A read whose kind runs out of memory as *how* says, otherwise than
    by an ``ENOMEM`` raised with its number, is refused 503
    ``runner-unavailable``, as an import's layer that ran out of memory is
    (``imports._out_of_memory``), in words that say it needed more memory
    than a read may use, its ``meta`` marked (``reads.refusal_of``)."""
    from utk_curio.sandbox import reads

    with pytest.raises(Exception) as raised:
        _runs_out_of_memory(how)()

    assert reads.refusal_of(raised.value, [str(tmp_path)]) == {
        "status": 503, "code": "runner-unavailable", "message": PAST_A_READS_MEMORY, "meta": {"outOfMemory": True},
    }


#: GDAL's errors other than out of memory, of rasterio's classes, that
#: rasterio raises its own error while handling: the class, its number, and
#: GDAL's words after the read's folder, as they name a file of the read.
GDALS_OTHER_ERRORS = [
    pytest.param("CPLE_OpenFailedError", 4, "dem.tif: No such file or directory", id="open-failed"),
    pytest.param(
        "CPLE_AppDefinedError", 1, "dem.tif, band 1: IReadBlock failed at X offset 0, Y offset 0", id="read-failed",
    ),
]


@pytest.mark.parametrize("gdals, number, said", GDALS_OTHER_ERRORS)
def test_a_rasters_error_for_another_of_gdals_errors_keeps_its_422_in_gdals_words(tmp_path, gdals, number, said):
    """rasterio's own error, raised while handling another of GDAL's errors
    than out of memory, is refused as a raster rasterio could not read:
    422 ``unreadable`` in GDAL's words, the read's folder taken out, and
    not marked as a read that ran out of memory (``reads.refusal_of``)."""
    from utk_curio.sandbox import reads

    with pytest.raises(Exception) as raised:
        _rasterio_raises_for(gdals, number, os.path.join(str(tmp_path), said))

    assert reads.refusal_of(raised.value, [str(tmp_path)]) == {
        "status": 422, "code": "unreadable", "message": f"This raster could not be read: {said}", "meta": None,
    }


def _json_that_runs_out_of_memory():
    """The ``json`` module as the reads' kinds hold it, whose ``load`` runs
    out of memory, as a parse past a read's address-space cap does."""
    import json

    class RunsOutOfMemory:
        def __getattr__(self, name):
            return getattr(json, name)

        @staticmethod
        def load(*_args, **_kwargs):
            raise MemoryError()

    return RunsOutOfMemory()


def test_a_result_lines_read_that_runs_out_of_memory_is_refused_503_in_words(workspace, monkeypatch):
    """With isolation off, the read ``js.result`` of a JavaScript node's
    result line, whose parse runs out of memory, is refused 503 in words
    that say it needed more memory than a read may use, its ``meta``
    marked."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import kinds

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setattr(kinds, "json", _json_that_runs_out_of_memory())

    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("js.result", [reads.bytes_file(RESULT_LINE)], {})

    assert (refused.value.status, refused.value.code, str(refused.value), refused.value.meta) == (
        503, "runner-unavailable", PAST_A_READS_MEMORY, {"outOfMemory": True},
    )


def test_a_result_lines_read_whose_process_runs_out_of_memory_is_refused_503_in_words(workspace, monkeypatch):
    """With isolation on, the read ``js.result`` whose process runs out of
    memory as it parses the line writes a result that says so, and the read
    is refused 503 in those words, its ``meta`` marked. The read's process
    runs here, as the zygote's child does once confined, and the status it
    exits with is the one the zygote reports."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import child, runner, supervisor
    from utk_curio.sandbox.reads import kinds

    statuses = []

    def exited(status):
        statuses.append(status)
        raise SystemExit(status)

    def run(self, request, *, wall_timeout, descriptors=()):
        with pytest.raises(SystemExit):
            child.main(request, dict)
        return statuses[0], None, False

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setenv("GDAL_CACHEMAX", str(reads.GDAL_CACHE_MB))
    monkeypatch.setattr(child, "confine", lambda **_kwargs: None)
    monkeypatch.setattr(child, "point_numba_at_scratch", lambda _folder: None)
    monkeypatch.setattr(kinds, "json", _json_that_runs_out_of_memory())
    monkeypatch.setattr(os, "_exit", exited)
    monkeypatch.setattr(supervisor.ZygoteClient, "run", run)
    config = runner.IsolationConfig(socket_path=str(workspace / "exec.sock"), limits={}, wall_timeout=5)

    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("js.result", [reads.bytes_file(RESULT_LINE)], {}, isolation=config)

    assert (statuses, refused.value.status, refused.value.code, str(refused.value), refused.value.meta) == (
        [0], 503, "runner-unavailable", PAST_A_READS_MEMORY, {"outOfMemory": True},
    )
