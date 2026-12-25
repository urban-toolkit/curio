"""The files a node's run writes for its output, and the one a download reads.

Every Python run has a folder of its own for the files it returns, named after
the artifact its output is stored as: ``<shared data>/outputs/<artifact id>/``,
or, for a run whose output goes in an account, ``outputs/<artifact id>/`` in the
folder of its result (``util/results.py``), from the start, so a path the output
holds is right for good. ``curio_output_file`` gives paths in it, and
``curio_export`` writes there.

- In process the run writes into that folder directly (``worker.execute_code``).
- An isolated child writes into its scratch directory, which goes when the run
  ends. The parent moves the one file a run's text output names, among those
  ``curio_output_file`` gave the child, into the folder (:func:`keep_named_file`).

A file another run wrote, or a raster of a dataset, that a run in process hands
on gets a second name in the folder of the output that names it
(``parsers.ArtifactKeep.handed_on``).

A run's output that is text naming such a file (a Data Export node's) is
downloaded by its artifact id (:func:`named_file`, behind the sandbox's
``/output-file``): a plain name is a file in the output's folder, a path must
lie inside it, whatever links it passes through. The store's sweeps remove a
folder with its artifact (``parsers.forget_made_before``,
``parsers.forget_session_artifacts``), and one in a result goes with it.

A file an isolated child leaves is kept, stored or read only when it is a
regular file itself (:func:`regular_file`, :func:`open_regular_file`).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
from pathlib import Path

from utk_curio.common.kept_sessions import account_of, results_folder
from utk_curio.sandbox.isolation import exec_folders
from utk_curio.sandbox.util import results

# One definition each, in the module that reaches the folders node code
# writes; the store's readers and the supervisor take them from here.
NotARegularFile = exec_folders.NotARegularFile
open_regular_file = exec_folders.open_regular_file
regular_file = exec_folders.regular_file

#: The folder, in the sandbox's shared data directory, that holds every run's.
OUTPUTS_DIRNAME = "outputs"

#: An artifact id, as ``parsers._make_id`` makes it.
_ARTIFACT_ID_RE = re.compile(r"^[0-9]{1,20}_[0-9a-f]{8}$")


class OutputFileRefused(Exception):
    """A download the store will not serve: *status* is the HTTP answer."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def outputs_root() -> Path:
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    return _shared_data_dir() / OUTPUTS_DIRNAME


def is_artifact_id(value) -> bool:
    return isinstance(value, str) and bool(_ARTIFACT_ID_RE.match(value))


def run_output_dir(art_id: str, session=None) -> Path:
    """The folder of the run whose output is stored as *art_id*, in the
    account's result *session* names when it names one; not made here:
    ``curio_output_file`` makes it when a run first writes there."""
    if not is_artifact_id(art_id):
        raise ValueError(f"not an artifact id: {art_id!r}")
    root = outputs_root() if account_of(session) is None else results_folder(session) / OUTPUTS_DIRNAME
    return root / art_id


def forget_run_output(art_id: str, session=None) -> None:
    """Remove the folder of *art_id*'s run, if there is one, and the folder of
    the account's result *session* names when nothing else was kept in it."""
    if is_artifact_id(art_id):
        folder = run_output_dir(art_id, session)
        if folder.is_dir() and not folder.is_symlink():
            shutil.rmtree(folder, ignore_errors=True)
    if account_of(session) is not None:
        results.forget_unfinished(session)


def folder_bytes(art_id: str) -> int:
    """How many bytes the files of *art_id*'s run hold."""
    if not is_artifact_id(art_id):
        return 0
    total = 0
    for root, _dirs, files in os.walk(run_output_dir(art_id)):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, name)).st_size
    return total


def folder_of(path_text) -> str | None:
    """The run folder (its artifact id) a file path lies in, else None."""
    if not isinstance(path_text, str) or not os.path.isabs(path_text):
        return None
    root = os.path.realpath(outputs_root())
    try:
        relative = os.path.relpath(os.path.realpath(path_text), root)
    except ValueError:
        return None
    first = relative.split(os.sep, 1)[0]
    if relative.startswith("..") or not is_artifact_id(first):
        return None
    return first


def folders_named_by(rows) -> set:
    """The run folders (their artifact ids) that store rows, ``(kind,
    value_str)``, name a file in: a raster's file, or a text output's path.
    A row kept before an output had a name of its own for what it handed on
    names the folder of another."""
    named = set()
    for kind, value in rows:
        if kind in ("raster", "str"):
            folder = folder_of(value)
            if folder:
                named.add(folder)
    return named


def _scratch_entry(value, scratch_dir) -> str | None:
    """The flat name in *scratch_dir* a text output names: the text itself
    when it is one plain name, the name of a path directly inside it."""
    if not isinstance(value, str) or not value:
        return None
    if "/" not in value and "\\" not in value:
        return value if value not in (".", "..") else None
    if not os.path.isabs(value):
        return None
    if os.path.realpath(os.path.dirname(value)) != os.path.realpath(scratch_dir):
        return None
    return os.path.basename(value)


def keep_named_file(descriptor, scratch_dir, names, art_id, *, exec_uid=None, session=None) -> Path | None:
    """Move the file an isolated run's text output names out of its scratch
    directory into the folder of *art_id*, the id the output is stored as under
    *session* (:func:`run_output_dir`).

    Only a file ``curio_output_file`` gave the child (*names*), and only a
    plain file: not a link, and not a second name of another file. The file
    is reached by descriptor, from the folder that holds the scratch
    directory, and the folder of *art_id* holds the very file that was
    checked, or a copy of it when its name no longer leads to it
    (``exec_folders.Folder.link_in``); its name in the scratch directory
    goes. The output then names the kept file: a plain name stays as it is,
    and a path becomes the kept file's path. Returns the kept file, or None.
    A file that cannot be moved or taken from the child raises, and the
    folder goes when it holds nothing.
    """
    from utk_curio.sandbox.isolation import protocol

    if not isinstance(descriptor, dict) or descriptor.get("kind") != "str" or not names:
        return None
    value = descriptor.get("value")
    name = _scratch_entry(value, scratch_dir)
    if name is None or name not in names:
        return None
    protocol.validate_scratch_filename(name)
    status = regular_file(os.path.join(scratch_dir, name))
    if status is None or status.st_nlink != 1:
        return None
    above, scratch_name = os.path.split(os.path.abspath(scratch_dir))
    if account_of(session) is not None:
        results.make(session)
    folder = run_output_dir(art_id, session)
    target = folder / name
    taken = False
    try:
        with exec_folders.open_base(above, account=exec_folders.confined_uid()) as holder, \
                holder.child(scratch_name) as scratch, exec_folders.open_base(folder, create=True) as run_folder:
            with contextlib.suppress(exec_folders.NotARegularFile):  # no longer a plain file: not kept
                run_folder.link_in(scratch, name, name)
                taken = True
            if taken:
                scratch.remove(name)
        if taken and exec_uid is not None:
            from utk_curio.sandbox.util.staging import _take_from_child

            _take_from_child(target)
    except BaseException:
        with contextlib.suppress(OSError):
            folder.rmdir()
        raise
    if not taken:
        with contextlib.suppress(OSError):  # it holds something: it stays
            folder.rmdir()
        return None
    if os.path.isabs(value):
        descriptor["value"] = str(target)
    return target


def named_file(art_id, session_id=None) -> Path:
    """The file the output *art_id* names, for a reader under *session_id*.

    The output must be text: a plain name of a file in the folder of the run
    that made it, or a path inside that folder, once every link on the way is
    followed. Anything else is refused (:class:`OutputFileRefused`): an output
    the session may not read is not found, as ``/get`` answers it.
    """
    from utk_curio.sandbox.util.parsers import stored_row

    if not is_artifact_id(art_id):
        raise OutputFileRefused(404, "not-found", f"no output {art_id}")
    try:
        kind, _int, _float, value, *_rest = stored_row(art_id, session_id)
    except KeyError:
        raise OutputFileRefused(404, "not-found", f"no output {art_id}") from None
    if kind != "str" or not value:
        raise OutputFileRefused(404, "no-file", "This node's output names no file.")
    in_a_result = results.row(art_id, session_id) is not None
    root = os.path.realpath(run_output_dir(art_id, session_id if in_a_result else None))
    candidate = os.path.realpath(value if os.path.isabs(value) else os.path.join(root, value))
    if not candidate.startswith(root + os.sep):
        raise OutputFileRefused(
            403, "outside", "This node's output names a file outside the folder of the run that made it.",
        )
    if not os.path.isfile(candidate):
        raise OutputFileRefused(404, "gone", "The file this node's output names is gone: run the node again.")
    return Path(candidate)
