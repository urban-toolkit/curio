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
than skipping its clean-up without looking. A run that raises has let go of
its guard of the flag by the time its error is handled.

Node code may also run SAM 3 on several threads at once, and they share the
flag. A thread that puts the flag back while another thread is still in a
frame would have that frame ask the Hub for the library, or run a cv-utils
fetched from there. So would a guard that let stand a cv-utils another
thread's lookup stored while the guards held the flag. And each run of a node
imports a copy of SAM 3's module of its own, while a thread the node's code
left running may still hold a guard of the last run's copy.

The first two tests run the node's code as the canvas runs it, with the tiny
SAM 3 of ``tests/_support/tiny_sam3.py``, as ``test_sam3_package.py`` does.
The last four hold the module's guards of the flag on two threads, with no
SAM 3.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading

import pytest

from utk_curio.backend.tests._support import tiny_sam3
from utk_curio.backend.tests.test_packages.test_sam3_package import (
    KERNELS_FLAG,
    PACKAGE,
    _collection,
    _loaded,
    _no_guard_left_in,
    _node_source,
    _staged,
)


@pytest.fixture(autouse=True)
def _no_guard_left_in_after_each_test():
    """``_no_guard_left_in`` after each test of this module, every one of
    which holds SAM 3's guards of Transformers' flag."""
    yield
    _no_guard_left_in()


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


def _shared(module):
    """The process's one count of the module's guards, and what it keeps for
    the last guard out to put back: ``(holders, held)`` of the
    ``_KernelsFlag`` on Transformers' SAM 3 video module, under the
    attribute the check after each test reads (``KERNELS_FLAG``)."""
    assert module._KERNELS_FLAG_ATTRIBUTE == KERNELS_FLAG, (
        f"SAM 3's module keeps its count in {module._KERNELS_FLAG_ATTRIBUTE}, not in {KERNELS_FLAG}, where the "
        "check after each test reads it")
    shared = module._kernels_flag()
    return shared._holders, shared._held


def test_a_run_that_raises_has_let_go_of_its_guard_while_its_error_is_handled(
        tiny_weights, offline_on_few_threads, tmp_path, monkeypatch):
    """A run of Track Objects that raises as it draws its first frame has let
    go of its guard of Transformers' flag while its error is handled: the
    guards' shared count is 0, and the flag is None again, as it was.

    The run's guard is held by the generator ``_follow`` hands ``_track``, and
    comes out once the generator is closed, which ``_track`` does on every
    way out of its loop: the guard's release does not rest on when CPython
    collects the generator. The test keeps a reference to the generator, so
    only ``_track`` closing it lets go of the guard.

    Before, ``_track`` left the generator open when ``_draw`` raised. Nothing
    else held it: it lived only on ``_track``'s value stack, which CPython
    pops as the error leaves the loop, so CPython collected it there, which
    closed it, and the guard let go at once. Closing it is defensive. Held by
    the test, the open generator kept the guard in, the count at 1 and the
    flag False."""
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
        follow, kept = module._follow, []

        def kept_follow(*args, **kwargs):
            following = follow(*args, **kwargs)
            kept.append(following)
            return following

        def raising_draw(run, image, found, label_of):
            raise _Stop("the run fails as it draws its first frame")

        monkeypatch.setattr(module, "_follow", kept_follow)
        monkeypatch.setattr(module, "_draw", raising_draw)
        handled = None
        try:
            call_as_node(body, namespace, rows, [0])
        except _Stop:
            handled = _shared(module), transformers_module.cv_utils_kernel
        finally:
            # Whatever the run left open lets go of its guard here, so no
            # later test finds the count held.
            for following in kept:
                following.close()

    assert kept, "Track Objects never handed _track a generator of _follow's"
    assert handled is not None, "the run did not raise as it drew its first frame"
    (holders, _), flag = handled
    assert holders == 0 and flag is None, (
        f"while the run's error was handled, {holders} guard(s) still held Transformers' flag, which read "
        f"{flag!r}, not None as it was: _track left _follow's generator open, so its guard comes out only when "
        "CPython collects the generator, which this test still holds")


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
#: A cv-utils that another thread stores in the flag while the guards hold
#: it, as a lookup of Transformers' own SAM 3 that began before they went in
#: stores the one it fetched from the Hub.
STORED = _Named("a cv-utils another thread fetched from the Hub while the guards held the flag")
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
        to end, so no guard of it changes the flag after the test: whether it
        ended."""
        self._let_in.set()
        self._let_out.set()
        self._thread.join(WAIT_S)
        return not self._thread.is_alive()


def _ended_and_let_go(ended, shared):
    """Both threads ended, and the guards' shared count is back at 0, with
    nothing kept for a last guard out to put back (*shared*, as
    :func:`_shared` read it once they had)."""
    assert all(ended.values()), (
        f"threads still running after {WAIT_S} s: {[name for name, done in ended.items() if not done]}; a guard of "
        "theirs may still change the flag")
    assert shared == (0, None), (
        f"once both threads ended, the guards' shared count and what it keeps for the last guard out were "
        f"{shared}, not (0, None): the next guard in would not be the first")


@pytest.mark.parametrize("held", [None, FETCHED, NO_FLAG], ids=["nothing-looked-for", "fetched", "no-flag"])
@pytest.mark.parametrize("first, second", [("frame", "frame"), ("run", "frame"), ("frame", "run"), ("run", "run")])
def test_two_threads_never_show_a_frame_the_kernels_library_then_put_back_the_flag(
        first, second, held, tmp_path, monkeypatch):
    """Thread A goes into one of the module's guards, then thread B into one,
    then A comes out while B is still in, then B comes out. A frame's guard
    finds the flag set aside, False, from going in to coming out, whatever
    Transformers held, and so does a run's where Transformers had looked for
    nothing yet. Once both threads are out, the flag holds what it held, and
    a module that had no flag has none again; both threads end, and the
    guards' shared count is 0 again.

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
            ended = {"A": a.ends(), "B": b.ends()}
        after = flag()
        shared = _shared(module)

    _ended_and_let_go(ended, shared)
    assert not a.failed and not b.failed, f"A: {a.failed}, B: {b.failed}"
    for name, guard, inside in (("A", first, a), ("B", second, b)):
        if guard == "frame" or held is None:
            assert inside.read == [False, False], (
                f"{name}'s {guard} read Transformers' flag as {inside.read} going in and coming out, not False "
                f"both times (A read {a.read}, B {b.read}): on None SAM 3 asks the Hub for cv-utils, and it runs a "
                "cv-utils the flag holds")
    assert after is held, f"once both threads were out, Transformers' flag was {after!r}, not {held!r} as before"


@pytest.mark.parametrize("held", [None, FETCHED, NO_FLAG], ids=["nothing-looked-for", "fetched", "no-flag"])
def test_two_runs_copies_of_the_module_never_show_a_frame_the_kernels_library_then_put_back_the_flag(
        held, tmp_path, monkeypatch):
    """Each run of a node imports a copy of SAM 3's module of its own, and
    drops it from ``sys.modules`` at its end, while Transformers' flag is the
    process's one. Thread A holds a frame's guard of the copy of a run that
    has ended, as a thread the node's code left running would; thread B holds
    a frame's guard of the next run's copy. A goes in, then B, then A comes
    out while B is still in, then B comes out. Both find the flag set aside,
    False, going in and coming out; once both are out, the flag holds what it
    held, and a module that had no flag has none again; both threads end, and
    the guards' shared count is 0 again.

    Before, each copy kept a count of its own. A, the only guard in its
    copy's, put back what it held while B was still in: None, on which B's
    clean-up asks the Hub for cv-utils, or the cv-utils fetched from there,
    which B runs. B, the only guard in its copy's, then put back the False it
    had found."""
    with _staged(tmp_path) as ended:
        pass
    with _staged(tmp_path) as module:
        assert module is not ended and (
            module._setting_aside_the_kernels_library is not ended._setting_aside_the_kernels_library), (
            "the next run found the ended run's copy of the module")
        transformers_module = sys.modules[module.TransformersSam3VideoModel.__module__]
        assert sys.modules[ended.TransformersSam3VideoModel.__module__] is transformers_module
        if held is NO_FLAG:
            monkeypatch.delattr(transformers_module, "cv_utils_kernel")
        else:
            monkeypatch.setattr(transformers_module, "cv_utils_kernel", held)

        def flag():
            return vars(transformers_module).get("cv_utils_kernel", NO_FLAG)

        a = _Inside(ended._setting_aside_the_kernels_library, flag)
        b = _Inside(module._setting_aside_the_kernels_library, flag)
        try:
            a.goes_in()
            b.goes_in()
            a.comes_out()
            b.comes_out()
        finally:
            threads_ended = {"A": a.ends(), "B": b.ends()}
        after = flag()
        shared = _shared(module)

    _ended_and_let_go(threads_ended, shared)
    assert not a.failed and not b.failed, f"A: {a.failed}, B: {b.failed}"
    for name, copy, inside in (("B", "the next run's", b), ("A", "the ended run's", a)):
        assert inside.read == [False, False], (
            f"{name}'s frame, of {copy} copy of the module, read Transformers' flag as {inside.read} going in and "
            f"coming out, not False both times (A read {a.read}, B {b.read}): on None SAM 3 asks the Hub for "
            "cv-utils, and it runs a cv-utils the flag holds")
    assert after is held, f"once both threads were out, Transformers' flag was {after!r}, not {held!r} as before"


@pytest.mark.parametrize("first, held", [("frame", None), ("frame", FETCHED), ("frame", NO_FLAG), ("run", None)],
                         ids=["frame-nothing-looked-for", "frame-fetched", "frame-no-flag", "run-nothing-looked-for"])
def test_a_frame_never_runs_a_cv_utils_another_thread_stores_while_guards_hold_and_the_flag_keeps_it(
        first, held, tmp_path, monkeypatch):
    """Thread A goes into a guard that holds the flag set aside: a frame's,
    whatever the flag held, or a run's, where Transformers had looked for
    nothing yet. Another thread then stores a cv-utils in the flag, as a
    lookup of Transformers' own SAM 3 that began before A went in stores the
    one it fetched from the Hub. Thread B goes into a frame's guard, A comes
    out while B is still in, then B comes out. B finds the flag set aside,
    False, going in and coming out, and so does A coming out; once both are
    out, the flag holds the cv-utils stored, for Transformers' own SAM 3; both
    threads end, and the guards' shared count is 0 again.

    Before, a guard that went in while another held changed nothing: B found
    the stored cv-utils, which its clean-up runs, and the last guard out put
    back what the flag held before A went in, throwing the stored one away."""
    with _staged(tmp_path) as module:
        transformers_module = sys.modules[module.TransformersSam3VideoModel.__module__]
        if held is NO_FLAG:
            monkeypatch.delattr(transformers_module, "cv_utils_kernel")
        else:
            monkeypatch.setattr(transformers_module, "cv_utils_kernel", held)

        def flag():
            return vars(transformers_module).get("cv_utils_kernel", NO_FLAG)

        a = _Inside(getattr(module, GUARDS[first]), flag)
        b = _Inside(module._setting_aside_the_kernels_library, flag)
        try:
            a.goes_in()
            transformers_module.cv_utils_kernel = STORED
            b.goes_in()
            a.comes_out()
            b.comes_out()
        finally:
            ended = {"A": a.ends(), "B": b.ends()}
        after = flag()
        shared = _shared(module)

    _ended_and_let_go(ended, shared)
    assert not a.failed and not b.failed, f"A: {a.failed}, B: {b.failed}"
    assert b.read == [False, False], (
        f"B's frame, which went in after another thread stored a cv-utils in the flag, read Transformers' flag as "
        f"{b.read} going in and coming out, not False both times: it runs the cv-utils fetched from the Hub")
    assert a.read == [False, False], (
        f"A's {first} read Transformers' flag as {a.read} going in and coming out, not False both times: once B went "
        "in, the stored cv-utils is set aside again for every frame")
    assert after is STORED, (
        f"once both threads were out, Transformers' flag was {after!r}, not the cv-utils another thread stored "
        "while the guards held it")


@pytest.mark.parametrize("first, held", [("frame", None), ("frame", FETCHED), ("frame", NO_FLAG), ("run", None)],
                         ids=["frame-nothing-looked-for", "frame-fetched", "frame-no-flag", "run-nothing-looked-for"])
def test_a_runs_guard_that_stays_out_still_sets_aside_a_cv_utils_another_thread_stored(
        first, held, tmp_path, monkeypatch):
    """Thread A goes into a guard that holds the flag set aside: a frame's,
    whatever the flag held, or a run's, where Transformers had looked for
    nothing yet. Another thread then stores a cv-utils in the flag, as a
    lookup of Transformers' own SAM 3 that began before A went in stores the
    one it fetched from the Hub. Thread B goes into a run's guard and comes
    out while A is still in; then A comes out.

    A run's guard goes in only where Transformers has not looked for the
    library yet, and the stored cv-utils says it has: B stays out, so the
    guards' shared count stays at A's 1 while B is in its block and after.
    Going in, B still sets the stored cv-utils aside, for the frames in, and
    keeps it for the last guard out: the flag reads False from B going in
    until A comes out, B's coming out changes nothing, and A, the last guard
    out, puts back the stored cv-utils, for Transformers' own SAM 3. Both
    threads end, and the count is 0 again."""
    with _staged(tmp_path) as module:
        transformers_module = sys.modules[module.TransformersSam3VideoModel.__module__]
        if held is NO_FLAG:
            monkeypatch.delattr(transformers_module, "cv_utils_kernel")
        else:
            monkeypatch.setattr(transformers_module, "cv_utils_kernel", held)

        def flag():
            return vars(transformers_module).get("cv_utils_kernel", NO_FLAG)

        def now():
            """Transformers' flag, and the guards' shared count."""
            return flag(), _shared(module)[0]

        a = _Inside(getattr(module, GUARDS[first]), flag)
        b = _Inside(module._without_the_kernels_library, flag)
        steps = {}
        try:
            a.goes_in()
            steps["A went in"] = now()
            transformers_module.cv_utils_kernel = STORED
            steps["another thread stored a cv-utils"] = now()
            b.goes_in()
            steps["B went in"] = now()
            b.comes_out()
            steps["B came out"] = now()
            a.comes_out()
            steps["A came out"] = now()
        finally:
            ended = {"A": a.ends(), "B": b.ends()}
        shared = _shared(module)

    _ended_and_let_go(ended, shared)
    assert not a.failed and not b.failed, f"A: {a.failed}, B: {b.failed}"
    contract = {
        "A went in": (False, 1),
        "another thread stored a cv-utils": (STORED, 1),
        "B went in": (False, 1),
        "B came out": (False, 1),
        "A came out": (STORED, 0),
    }
    wrong = {step: (seen, contract[step]) for step, seen in steps.items() if seen != contract[step]}
    assert list(steps) == list(contract) and not wrong, (
        f"after these steps Transformers' flag and the guards' count were not as the guards' contract says "
        f"(each step: what the test read, then what it should read): {wrong or steps}")
    assert b.read == [False, False], (
        f"B's run read Transformers' flag as {b.read} going in and coming out, not False both times: a run's guard "
        "that goes in after another thread stored a cv-utils sets it aside, though it stays out")
    assert a.read == [False, False], (
        f"A's {first} read Transformers' flag as {a.read} going in and coming out, not False both times: once B "
        "went in, the stored cv-utils is set aside again")
