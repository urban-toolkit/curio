"""Track Objects leaves Transformers' SAM 3 as it found it.

Transformers' SAM 3 video model cleans its masks with the kernels library's
cv-utils, which it looks for at its first frame and remembers in its module's
``cv_utils_kernel``: None until it has looked, False once it found none.
Track Objects' SAM 3 cleans its masks itself, so while it runs the flag says
that the library was looked for and not found, and Transformers does not look
for it on the Hugging Face Hub.

Without isolation a node runs in the sandbox's own process, which every later
node of every dataflow shares. So the flag is as it was again once a run of
Track Objects ends, whether the run returns or raises: a later run of
Transformers' own SAM 3 looks for the library as in a fresh process, rather
than skipping its clean-up without looking.

Node code may also run SAM 3 on several threads at once, and they share the
flag. A thread that puts the flag back while another thread is still in a
frame would have that frame ask the Hub for the library, or run a cv-utils
fetched from there.

The first test runs the node's code as the canvas runs it, with the tiny SAM 3
of ``tests/_support/tiny_sam3.py``, as ``test_sam3_package.py`` does. The last
holds the module's two guards of the flag on two threads, with no SAM 3.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading

import pytest

from utk_curio.backend.tests._support import tiny_sam3
from utk_curio.backend.tests.test_packages.test_sam3_package import (
    PACKAGE,
    _collection,
    _loaded,
    _node_source,
    _staged,
)


@pytest.fixture(scope="module")
def tiny_weights(tmp_path_factory):
    """The tiny SAM 3, saved where ``--model-weights-dir`` puts the package's
    weights."""
    return tiny_sam3.weights(tmp_path_factory, tiny_sam3.config())


@pytest.fixture
def offline_on_few_threads(monkeypatch):
    """No Hugging Face Hub, and a few CPU threads for torch, whatever the
    runner shows: an arcade runner shows 192 CPUs, and torch would take half."""
    import torch

    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    threads = torch.get_num_threads()
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    yield
    torch.set_num_threads(threads)


class _Stop(Exception):
    """What a run that raises raises, as it draws its first frame."""


@pytest.mark.parametrize("ending", ["returns", "raises"])
def test_transformers_sam3_is_as_it_was_once_track_objects_ends(
        ending, tiny_weights, offline_on_few_threads, tmp_path, monkeypatch):
    """Transformers' SAM 3 has not looked for the kernels library yet, as in a
    fresh process. While Track Objects' node runs, its flag says the library
    was looked for and not found; once the run returns, or raises as it draws
    its first frame, the flag is None again."""
    from utk_curio.sandbox.util.input_names import call_as_node

    catalog = tmp_path / "catalog" / PACKAGE.name
    catalog.mkdir(parents=True)
    shutil.copyfile(PACKAGE / "manifest.json", catalog / "manifest.json")
    rows, helpers = _collection(tmp_path)
    namespace = {**helpers, "curio_load_model": _loaded(catalog, tiny_weights)}
    body = "\n".join(
        "    " + line for line in _node_source(labels=["pole", "person"], every_seconds=1.0).splitlines())

    with _staged(tmp_path) as module:
        transformers_module = sys.modules[module.TransformersSam3VideoModel.__module__]
        monkeypatch.setattr(transformers_module, "cv_utils_kernel", None)
        while_it_ran = []
        draw = module._draw

        def watched_draw(run, image, found, label_of):
            while_it_ran.append(transformers_module.cv_utils_kernel)
            if ending == "raises":
                raise _Stop("the run fails as it draws its first frame")
            return draw(run, image, found, label_of)

        monkeypatch.setattr(module, "_draw", watched_draw)
        if ending == "raises":
            with pytest.raises(_Stop):
                call_as_node(body, namespace, rows, [0])
        else:
            out = call_as_node(body, namespace, rows, [0])
            assert len(out["videos"]) == 1, out
        after = transformers_module.cv_utils_kernel

    assert while_it_ran and all(flag is False for flag in while_it_ran), (
        f"while Track Objects ran, Transformers' cv_utils_kernel was {while_it_ran}, not False: "
        "Transformers would look for the kernels library on the Hub")
    assert after is None, (
        f"once Track Objects {ending}, Transformers' cv_utils_kernel is {after!r}, not None as it was: every "
        "later run of Transformers' own SAM 3 in this process skips its clean-up without looking for the library")


#: How long a thread below waits for the test to let it in or out, and the
#: test for the thread to be in or out. Each comes at once unless a guard
#: blocks.
WAIT_S = 60


class _Named:
    """A stand-in that says what it stands for."""

    def __init__(self, what):
        self._what = what

    def __repr__(self):
        return self._what


#: A cv-utils Transformers fetched from the Hub before, as for a node that ran
#: Transformers' own SAM 3 in the process.
FETCHED = _Named("a cv-utils fetched from the Hub")
#: What the test reads where Transformers' module has no flag at all.
NO_FLAG = _Named("no flag")
#: The module's two guards of the flag: around each frame's work, and around
#: a whole run of ``_follow``.
GUARDS = {"frame": "_setting_aside_the_kernels_library", "run": "_without_the_kernels_library"}


class _Inside:
    """One of the module's guards, held on a thread of its own that goes in
    and comes out when the test says (:meth:`goes_in`, :meth:`comes_out`).
    The thread reads Transformers' flag as it goes in and again as it comes
    out, when a frame's first and last clean-ups would read it."""

    def __init__(self, guard, flag):
        self.read, self.failed = [], []
        self._guard, self._flag = guard, flag
        self._let_in, self._is_in = threading.Event(), threading.Event()
        self._let_out, self._is_out = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._hold, daemon=True)
        self._thread.start()

    def _hold(self):
        try:
            if not self._let_in.wait(WAIT_S):
                raise TimeoutError("the test never let the thread in")
            with self._guard():
                self.read.append(self._flag())
                self._is_in.set()
                if not self._let_out.wait(WAIT_S):
                    raise TimeoutError("the test never let the thread out")
                self.read.append(self._flag())
        except Exception as error:
            self.failed.append(repr(error))
        finally:
            self._is_in.set()
            self._is_out.set()

    def goes_in(self):
        self._let_in.set()
        assert self._is_in.wait(WAIT_S), "the thread never went in"

    def comes_out(self):
        self._let_out.set()
        assert self._is_out.wait(WAIT_S), "the thread never came out"

    def ends(self):
        """Let the thread in and out, whatever the test did, and wait for it
        to end, so no guard of it changes the flag after the test."""
        self._let_in.set()
        self._let_out.set()
        self._thread.join(WAIT_S)


@pytest.mark.parametrize("held", [None, FETCHED, NO_FLAG], ids=["nothing-looked-for", "fetched", "no-flag"])
@pytest.mark.parametrize("first, second", [("frame", "frame"), ("run", "frame"), ("frame", "run"), ("run", "run")])
def test_two_threads_never_show_a_frame_the_kernels_library_then_put_back_the_flag(
        first, second, held, tmp_path, monkeypatch):
    """Thread A goes into one of the module's guards, then thread B into one,
    then A comes out while B is still in, then B comes out. A frame's guard
    finds the flag set aside, False, from going in to coming out, whatever
    Transformers held, and so does a run's where Transformers had looked for
    nothing yet. Once both threads are out, the flag holds what it held, and
    a module that had no flag has none again.

    Before, each guard kept what it found and put it back. A, out first, put
    back what it held while B was still in: None, on which B's clean-up asks
    the Hub for cv-utils, or the cv-utils fetched from there, which B runs.
    B then put back the False it had found."""
    with _staged(tmp_path) as module:
        transformers_module = sys.modules[module.TransformersSam3VideoModel.__module__]
        if held is NO_FLAG:
            monkeypatch.delattr(transformers_module, "cv_utils_kernel")
        else:
            monkeypatch.setattr(transformers_module, "cv_utils_kernel", held)

        def flag():
            return vars(transformers_module).get("cv_utils_kernel", NO_FLAG)

        a = _Inside(getattr(module, GUARDS[first]), flag)
        b = _Inside(getattr(module, GUARDS[second]), flag)
        try:
            a.goes_in()
            b.goes_in()
            a.comes_out()
            b.comes_out()
        finally:
            a.ends()
            b.ends()
        after = flag()

    assert not a.failed and not b.failed, f"A: {a.failed}, B: {b.failed}"
    for name, guard, inside in (("A", first, a), ("B", second, b)):
        if guard == "frame" or held is None:
            assert inside.read == [False, False], (
                f"{name}'s {guard} read Transformers' flag as {inside.read} going in and coming out, not False "
                f"both times (A read {a.read}, B {b.read}): on None SAM 3 asks the Hub for cv-utils, and it runs a "
                "cv-utils the flag holds")
    assert after is held, f"once both threads were out, Transformers' flag was {after!r}, not {held!r} as before"
