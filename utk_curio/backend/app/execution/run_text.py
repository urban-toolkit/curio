"""Who reads what a run printed (step 5.11 of the agent chat plan).

Every run keeps the end of what it printed: a run's record in the runtime
journal (``runtime_journal``: ``stdoutTail``, ``stderrTail``), and each step of
a run on the server (``runs/models.DataflowRunStep``: ``stdout_tail``,
``stderr_tail``). That text can hold the rows of the datasets the run read,
and other members of its dataflow read it: an editor's agents read the owner's
journal, and the owner reads her editors' runs.

The rule: what a run printed reaches a member of its dataflow other than the
one who ran it only when every dataset the run read is one that member can
read, as their own runs read datasets: each id resolves for them through
``DatasetCatalogService.resolve_execution_paths``, which gives an editor, of
the owner's datasets, those her dataflow lists, and each collection is one
``DiscoveryService.collection`` finds for them. Otherwise they read the run's
status, when it ran and for how long, and none of its text
(:func:`withheld`). The member who ran it reads all of it.

What a run read (its ``reads``) is what it was handed, the datasets its run
resolved (``dataset_paths``) and its collections, with what the runs whose
outputs it read had read (:func:`reads`): a node that prints its input prints
the rows the run before it loaded. A record that says nothing of what it read,
such as one written before this, a browser's report, or the run of an output
no record names, is read by its runner alone, and so is a run handed a saved
Node code key of its runner's (``curio_secret``), whose writers record that
what it read is not known.

Who reads is the account the caller names, else the request's. With neither,
on a job's thread that names no one, it is no one: every run's text is
withheld, since whoever the job is for may be any member.

What a run printed names no path into Curio's state folders
(:func:`without_server_paths`): such a path names the account whose store
holds the file, and a reader knows the file by the dataset the run was
handed, or as a file of the dataflow. Every text a run leaves goes through it: a Play's
answer, a run's step, a validation's report and the runtime journal as they
are written (``node_exec``, ``runner``), and every record as a reader reads it
(:meth:`RunText.shown`), a run's live events among them; and the error a run
on the server stops on, as it is written and as it is read
(``runs/service.py``).
"""

from __future__ import annotations

import contextlib
import os
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

#: The fields of a record that hold what its run printed.
TEXT_FIELDS = ("stdoutTail", "stderrTail")
#: What a record whose text is withheld from its reader says so with.
WITHHELD = "textWithheld"
#: What a record keeps of who ran it and what its run read, which is the
#: rule's and no reader's (:meth:`RunText.shown` leaves them out).
FACTS = ("ranBy", "reads")

#: The lock the reads of :class:`RunText` hold on a thread of a plan's
#: Solve's pool: its batch's lock over the database reads of those threads
#: (``SolveBatch.dataset_lookups``, :func:`carrying`).
_LOOKUPS: ContextVar = ContextVar("run_text_lookups", default=None)
#: What those threads already know of which datasets and collections each
#: reader reads, on each dataflow (``SolveBatch.text_lookups``): a batch
#: looks each up once for a reader, as it looks up the paths its rounds read.
_KNOWN: ContextVar = ContextVar("run_text_known", default=None)


#: What a path into Curio's state folders is told as when it is no file of a
#: dataset its run was handed: what a reader of the run's text knows of it.
A_FILE = "a file of this dataflow"
#: A dataset's folder in an account's store: ``<id>@<major>``.
_DATASET_FOLDER = re.compile(r"^(?P<id>.+)@(?:0|[1-9][0-9]{0,3})$")
#: What a path in a run's text runs over: no space, quote or colon
#: (``<path>: No such file``), and none of the marks code writes around one.
_PATH_CHARS = r"""[^\s'"<>|:*?=(),;\[\]{}]"""
#: One folder or file of a path: what a path runs over, but its separators.
_PART_CHARS = r"""[^\s'"<>|:*?=(),;\[\]{}\\/]"""
#: A word of a run's text that may be a path: a Windows drive, then what a
#: path runs over.
_PATH_WORD = re.compile(rf"(?:(?<![\w])[A-Za-z]:)?{_PATH_CHARS}+")
#: What cuts a path into its folders: slashes and backslashes, a repr's
#: doubled backslashes among them.
_SEPARATORS = re.compile(r"[\\/]+")
#: The folder of Curio's state folder a path with no root of its own is read
#: from (:func:`without_server_paths`).
_STATE_FOLDER = ".curio"


def _state_roots() -> tuple[str, ...]:
    """Curio's state folders as a path in a run's text begins with them, the
    longest first: ``CURIO_STATE_DIR``, else ``.curio`` in the folder Curio
    was started from (``user_storage.curio_root``), the sandbox's data folder
    (``CURIO_SHARED_DATA``), and the folders of each account's isolated runs
    and node libraries beside it (``supervisor.user_work_dir``,
    ``user_overlay_dir``), each as configured and as resolved. Read from the
    environment at each call, as ``curio_root`` reads it."""
    return _roots_of(os.environ.get("CURIO_STATE_DIR") or "", os.environ.get("CURIO_LAUNCH_CWD") or os.getcwd(),
                     os.environ.get("CURIO_SHARED_DATA") or "")


@lru_cache(maxsize=8)
def _roots_of(override: str, launch: str, shared: str) -> tuple[str, ...]:
    """:func:`_state_roots` for these settings: resolved once for each."""
    from utk_curio.sandbox.isolation.supervisor import OVERLAY_SUBDIR, SCRATCH_SUBDIR

    beside = Path(shared).absolute().parent if shared else None
    forms: set[str] = set()
    for root in (Path(override) if override else Path(launch) / _STATE_FOLDER, Path(shared) if shared else None,
                 beside / SCRATCH_SUBDIR if beside else None, beside / OVERLAY_SUBDIR if beside else None):
        if root is None:
            continue
        forms.add(str(root))
        with contextlib.suppress(OSError, RuntimeError):
            forms.add(str(root.resolve()))
    kept = {form.rstrip("\\/") for form in forms if os.path.isabs(form)}
    return tuple(sorted((form for form in kept if form), key=len, reverse=True))


def _handed(datasets) -> tuple[dict[str, str], set[str]]:
    """``(paths, ids)`` of *datasets*, the datasets a run was handed: a
    mapping of each id to the path it was handed (``dataset_paths``), or the
    ids alone (a record's ``reads``)."""
    if isinstance(datasets, dict):
        paths = {str(i): str(p) for i, p in datasets.items() if i and isinstance(p, str) and p}
        return paths, {str(i) for i in datasets if i}
    return {}, {str(i) for i in datasets or () if i}


def _told(path: str, inside: list[str], paths: dict[str, str], ids: set[str]) -> str:
    """What *path*, a path into a state folder whose folders under it are
    *inside*, is told as: a dataset its run was handed, the file it was
    handed by its id alone, another file of its folder by its place there and
    its id; else :data:`A_FILE`. A file a pip install of Curio downloads on
    first use (``left_out_files.FETCHED``) stays as it is: no account holds
    it, and the message of a download that failed says where to save it by
    hand."""
    from utk_curio.backend.app.datasets.infrastructure.left_out_files import FETCHED

    for dataset_id, handed in paths.items():
        if path == handed:
            return f"the dataset {dataset_id}"
    rest = inside[1:] if inside[:1] == ["test"] else inside
    if rest[:1] == [FETCHED]:
        return path
    if len(rest) >= 4 and rest[0] == "users" and rest[2] == "datasets":
        folder = _DATASET_FOLDER.match(rest[3])
        if folder is not None and folder.group("id") in ids:
            within = "/".join(rest[4:])
            return f"{within} of the dataset {folder.group('id')}" if within else f"the dataset {folder.group('id')}"
    return A_FILE


def without_server_paths(text, datasets=()):
    """*text*, which a run printed or a run's failure says, with each path
    into Curio's state folders told as what its reader knows of it (step 5.28
    of the agent chat plan): such a path names the account whose store holds
    its file (``/app/.curio/users/2/datasets/...``), and a run's text reaches
    agents and the dataflow's other members.

    A path into the folder of a dataset of *datasets*, the datasets its run
    was handed (``dataset_paths``, or a record's ``reads``), is that dataset,
    by its id; any other is :data:`A_FILE`, a dataset the run was not handed
    among them, which its reader may not read (#1673). A path is one that
    starts with a state folder, as configured or as resolved, or one with a
    ``.curio`` folder in it, as another process may name the folder. A path
    outside them, such as a library's, stays as it is, and so does what is no
    text. A list, as the sandbox answers the lines a run printed, is told a
    line at a time. What comes out of it comes out of it again unchanged."""
    if isinstance(text, list):
        return [without_server_paths(line, datasets) for line in text]
    if not isinstance(text, str) or not text:
        return text
    paths, ids = _handed(datasets)
    out = text
    for root in _state_roots():
        if root not in out:
            continue

        def _rooted(found: re.Match, root: str = root) -> str:
            return _ended(found.group(0), lambda path: _told(
                path, [part for part in _SEPARATORS.split(path[len(root):]) if part], paths, ids,
            ))

        # A root inside a longer path is no root: that path is read below.
        out = re.sub(rf"(?<!{_PATH_CHARS})" + re.escape(root) + rf"(?:[\\/]+{_PART_CHARS}+)+[\\/]*", _rooted, out)
    if _STATE_FOLDER not in out:
        return out

    def _word(found: re.Match) -> str:
        def told(path: str) -> str:
            parts = [part for part in _SEPARATORS.split(path) if part]
            if _STATE_FOLDER not in parts[:-1]:
                return path
            at = len(parts) - 1 - parts[::-1].index(_STATE_FOLDER)
            return _told(path, parts[at + 1:], paths, ids)

        return _ended(found.group(0), told)

    return _PATH_WORD.sub(_word, out)


def _ended(path: str, told) -> str:
    """*path* as *told* tells it, a full stop that ends it kept after what it
    is told as: the stop ends the sentence the path is in."""
    stem = path.rstrip(".")
    return told(stem) + path[len(stem):] if stem else path


def reads(dataset_ids=(), collection_ids=(), *, upstream=()) -> dict | None:
    """What a run read: the dataset and collection ids it was handed, with
    what each of *upstream*, the ``reads`` of a run whose output it read,
    holds; None, unknown, when any of *upstream* is unknown."""
    datasets = {str(i) for i in dataset_ids or () if i}
    collections = {str(i) for i in collection_ids or () if i}
    for each in upstream:
        if not isinstance(each, dict):
            return None
        datasets.update(str(i) for i in each.get("datasets") or () if i)
        collections.update(str(i) for i in each.get("collections") or () if i)
    return {"datasets": sorted(datasets), "collections": sorted(collections)}


def reader_of(given=None):
    """The account a read is for: *given*, else the request's, else None,
    no one, who reads no run's text."""
    if given is not None:
        return given
    try:
        from flask import g, has_request_context

        return getattr(g, "user", None) if has_request_context() else None
    except Exception:  # noqa: BLE001 - not under Flask: no one
        return None


def key_of(user) -> str | None:
    """*user*'s storage key, the one a run's record names its runner by."""
    if user is None:
        return None
    try:
        from utk_curio.backend.app.projects.services import _user_dir_key

        return _user_dir_key(user)
    except Exception:  # noqa: BLE001 - an account with no key reads as no one
        return None


def withheld(record: dict) -> dict:
    """*record* as a member who may not read its text reads it: its status,
    origin, kind, times and output's type, none of what its run printed."""
    out = {key: value for key, value in record.items() if key not in FACTS}
    for field in TEXT_FIELDS:
        if field in out:
            out[field] = ""
    out[WITHHELD] = True
    return out


def carrying(target, lookups, known=None):
    """*target*, a thread's work in a plan's Solve's pool, whose reads of who
    may read a run's text hold *lookups*, the batch's lock, around those reads
    alone, as its other reads of the database do, and keep what they find in
    *known*, the batch's, for the batch's other reads."""

    def run(*args, **kwargs):
        token = _LOOKUPS.set(lookups)
        known_token = _KNOWN.set(known)
        try:
            return target(*args, **kwargs)
        finally:
            _KNOWN.reset(known_token)
            _LOOKUPS.reset(token)

    return run


class RunText:
    """What *reader* reads of the runs of the dataflow *dataflow_id*, whose
    owner's store is *store_key*: each run's record whole, or with its text
    withheld (:meth:`shown`). A dataset or a collection is looked up once,
    and once for a plan's Solve's whole pool (:func:`carrying`)."""

    def __init__(self, reader=None, *, store_key: str, dataflow_id: str):
        self.reader = reader_of(reader)
        self.store_key = str(store_key or "")
        self.dataflow_id = dataflow_id
        # No one named, and no request: no one, who reads no run's text.
        self.reader_key = key_of(self.reader) if self.reader is not None else None
        # Whether the reader reads each dataset and collection, by id: the
        # batch's, on a plan's Solve's pool, else this read's own.
        known = _KNOWN.get()
        if known is None or not self.reader_key:
            known = {}
        self._datasets: dict[str, bool] = known.setdefault((self.reader_key, str(dataflow_id), "datasets"), {})
        self._collections: dict[str, bool] = known.setdefault((self.reader_key, str(dataflow_id), "collections"), {})

    # -- the rule ----------------------------------------------------------

    def _runner(self, record: dict, ran_by) -> str:
        """Who ran *record*'s run: *ran_by* when the caller knows it, else the
        record's, else the dataflow's owner, whose store holds it."""
        if ran_by is not None:
            return str(ran_by)
        return str(record.get("ranBy") or self.store_key)

    @staticmethod
    def _ids(record: dict) -> tuple[list[str], list[str]] | None:
        """The datasets and collections *record*'s run read, or None when it
        says nothing of them."""
        read = record.get("reads")
        if not isinstance(read, dict):
            return None
        datasets, collections = read.get("datasets"), read.get("collections")
        if not isinstance(datasets, list) or not isinstance(collections, list):
            return None
        return [str(i) for i in datasets if i], [str(i) for i in collections if i]

    def _needs_a_look(self, record, ran_by) -> tuple[list[str], list[str]] | None:
        """The ids the reader must be able to read for *record*'s text, or
        None when nothing is to be looked up: no one reads, the reader ran
        it, its run read nothing, or what it read is not known."""
        if not isinstance(record, dict) or not self.reader_key or self._runner(record, ran_by) == self.reader_key:
            return None
        return self._ids(record)

    def may_read(self, record, *, ran_by=None) -> bool:
        """Whether the reader reads what *record*'s run printed: never when no
        one is named and no request is behind the read."""
        if not isinstance(record, dict):
            return True
        if not self.reader_key:
            return False
        if self._runner(record, ran_by) == self.reader_key:
            return True
        ids = self._ids(record)
        if ids is None:
            return False
        datasets, collections = ids
        if not datasets and not collections:
            return True
        self._look_up(datasets, collections)
        return all(self._datasets.get(i) for i in datasets) and all(self._collections.get(i) for i in collections)

    def prepare(self, records, *, ran_by=None) -> None:
        """Look up at once what the reader must read of each of *records*, so
        :meth:`may_read` asks nothing more for them."""
        datasets: list[str] = []
        collections: list[str] = []
        for record in records:
            ids = self._needs_a_look(record, ran_by)
            if ids is not None:
                datasets.extend(i for i in ids[0] if i not in datasets)
                collections.extend(i for i in ids[1] if i not in collections)
        if datasets or collections:
            self._look_up(datasets, collections)

    def shown(self, record, *, ran_by=None):
        """*record* as the reader reads it: whole, or with what its run
        printed withheld (:func:`withheld`); never who ran it or what it read.
        What it printed names no path into Curio's state folders, the
        runner's own reading included: a record written before its text was
        told so (:func:`without_server_paths`), by the datasets it read."""
        if not isinstance(record, dict):
            return record
        if not self.may_read(record, ran_by=ran_by):
            return withheld(record)
        read = (record.get("reads") or {}).get("datasets") if isinstance(record.get("reads"), dict) else ()
        return {
            key: without_server_paths(value, read) if key in TEXT_FIELDS else value
            for key, value in record.items() if key not in FACTS
        }

    # -- the lookups, as the reader's own runs make them ---------------------

    def _look_up(self, datasets: list[str], collections: list[str]) -> None:
        """Look up whether the reader reads each of *datasets* and
        *collections* not known yet. A lookup that fails is kept for no read:
        the read that asked withholds the text, and the next asks again."""
        if not any(i not in self._datasets for i in datasets) and not any(
            i not in self._collections for i in collections
        ):
            return
        lock = _LOOKUPS.get()
        with lock if lock is not None else contextlib.nullcontext():
            # Again under the lock: another of the pool's threads may have
            # looked them up while this one waited.
            datasets = [i for i in datasets if i not in self._datasets]
            collections = [i for i in collections if i not in self._collections]
            resolved = self._resolved_datasets(self.reader, datasets) if datasets else set()
            if resolved is not None:
                for dataset_id in datasets:
                    self._datasets[dataset_id] = dataset_id in resolved
            if collections:
                self._collections.update(self._found_collections(self.reader, collections))

    def _resolved_datasets(self, account, ids: list[str]) -> set[str] | None:
        """The ids of *ids* that resolve for *account* on this dataflow, as
        its own runs resolve them; None when the lookup fails."""
        if account is None:
            return set()
        try:
            from utk_curio.backend.app.datasets.service import DatasetCatalogService

            return set(DatasetCatalogService(account).resolve_execution_paths(ids, dataflow_id=self.dataflow_id))
        except Exception:  # noqa: BLE001 - what could not be looked up is not read, and not known
            return None

    def _found_collections(self, account, ids: list[str]) -> dict[str, bool]:
        """Whether *account* finds each of *ids* on this dataflow as a
        collection, as its own runs find one before they read its files: for
        each id the lookup answered, found or not found; none for a lookup
        that failed."""
        if account is None:
            return {dataset_id: False for dataset_id in ids}
        try:
            from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound
            from utk_curio.backend.app.discovery.service import DiscoveryService

            service = DiscoveryService(key_of(account), user=account, dataflow_id=self.dataflow_id)
        except Exception:  # noqa: BLE001 - what could not be looked up is not read, and not known
            return {}
        found: dict[str, bool] = {}
        for dataset_id in ids:
            try:
                service.collection(dataset_id)
            except ResourceNotFound:
                found[dataset_id] = False
                continue
            except Exception:  # noqa: BLE001 - a lookup that failed is not known
                continue
            found[dataset_id] = True
        return found
