"""A read of a dataset's file that runs out of memory, as a read's process
does past its address-space cap (``RLIMIT_AS``), is refused as a read that
cannot be made now, 503 ``runner-unavailable``, in words that say so, its
``meta`` marked (``reads.OUT_OF_MEMORY``), by which the backend tells it
(``backend/app/reads.ran_out_of_memory``): the reads ``dataset.count``,
``media.refs`` and ``carry.paths`` (``kinds._the_files_own_answer``). Any
other read that meets an ``ENOMEM`` raised with its number is refused 503
in words that name its open, its ``meta`` marked the same way
(``reads.refusal_of``).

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
    cap raises it with its number."""
    def read(*_args, **_kwargs):
        if how == "python":
            raise MemoryError()
        if how == "arrow":
            import pyarrow

            raise pyarrow.ArrowMemoryError("malloc of size 1048576 failed")
        if how == "enomem":
            raise OSError(errno.ENOMEM, os.strerror(errno.ENOMEM))
        try:
            raise MemoryError()
        except MemoryError:
            raise ValueError("the rows could not be read") from None
    return read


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
