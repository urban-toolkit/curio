"""What an install of a node's output writes in its dataset's folder: taken
back when the install fails, and put in place once it has succeeded.

A new output goes in beside the one the folder holds, and the old output's
files go only once the folder names the new one
(``installer.install_computed_file_for_node``,
``bundle.install_computed_bundle_for_node``). A file of a name the folder
holds, a data file or a bundle's part of the old output's name, or a
bundle's ``bundle.json``, is written under a name of its own beside it, with
the files named after it (:meth:`Written.beside`), and each data file's
record of the runs' folders its rows name under a name no read that opens
those folders takes (:meth:`Written.held_back`); each is moved over the old
one only once the install has succeeded (:meth:`Written.finish`), the
records after every other file, and only then are the runs' folders its
records name opened to the editors the account invited
(:meth:`Written.open_once_done`). An install
that fails before then, rows that cannot be read now among the reasons
(``media_records.write_record``, 503), takes back what it made there that the
folder did not hold (:func:`taken_back_if_it_fails`), so the folder holds the
old output's files as they were, byte for byte
(``test_an_install_refused_as_its_rows_cannot_be_read_takes_back_what_it_wrote``,
``test_an_install_that_fails_takes_back_the_parts_it_wrote``,
``test_an_install_that_fails_at_each_step_keeps_the_old_output_of_its_name_as_it_was``,
``test_a_bundle_whose_manifest_fails_keeps_the_old_bundle_as_it_was``).
"""
from __future__ import annotations

import logging
import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

logger = logging.getLogger(__name__)


class Written:
    """What an install writes in the dataset folder *dest*: each path it
    notes before it writes it that the folder did not hold (:meth:`note`),
    taken back when the install fails (:meth:`take_back`), and each file it
    writes beside one of a name the folder holds (:meth:`beside`), and each
    record (:meth:`held_back`), put in its place once the install has
    succeeded (:meth:`finish`), with the runs' folders its records name
    opened then (:meth:`open_once_done`)."""

    def __init__(self, dest):
        self.dest = Path(dest)
        #: Each entry noted, by its names below the folder that holds *dest*,
        #: the store's folder of datasets.
        self.made: list[tuple[str, ...]] = []
        #: Each move :meth:`finish` makes, in the order the install wrote the
        #: files: the file written under a name of its own, the name it goes
        #: to, and whether it is always there; one that is not (a file named
        #: after a data file, a record of rows that name no run's folder)
        #: takes the file of the name it goes to away.
        self.moves: list[tuple[Path, Path, bool]] = []
        #: Each record's move (:meth:`held_back`), as :attr:`moves`, made
        #: after every move there.
        self.records: list[tuple[Path, Path, bool]] = []
        #: Each data file with the runs' folders its record names, opened
        #: once the install has succeeded (:meth:`open_once_done`).
        self.to_open: list[tuple[Path, set[str]]] = []

    def note(self, path) -> bool:
        """Note the first entry on the way from the store's folder of
        datasets down to *path* that is not there, before the install writes
        *path*. Whether *path* is new: not there, or in what was noted."""
        names = Path(path).relative_to(self.dest.parent).parts
        for end in range(1, len(names) + 1):
            if names[:end] in self.made:
                return True
            if not os.path.lexists(self.dest.parent.joinpath(*names[:end])):
                self.made.append(names[:end])
                return True
        return False

    def beside(self, path, *named_after: Callable[[Path], Path]) -> Path:
        """Where the install writes the file *path* of the dataset's folder:
        *path* itself when it is new (:meth:`note`); else a name of its own
        beside it, noted, with a dot first and *path*'s name last, so it is
        read as a file of its kind, and no read of the output names it. Once
        the install has succeeded, :meth:`finish` moves it over *path*, and
        each file a function of *named_after* names after it
        (``installer._decode_sidecar_path``) over the one it names after
        *path*."""
        path = Path(path)
        if self.note(path):
            return path
        own = path.with_name(f".{uuid.uuid4().hex[:12]}-{path.name}")
        self.note(own)
        self.moves += [(own, path, True), *((name(own), name(path), False) for name in named_after)]
        return own

    def held_back(self, path) -> Path:
        """Where the install writes the record *path* of the runs' folders a
        data file's rows name (``media_records.write_record``): a name of
        its own beside it (``media_records.held_path``), noted, which only
        the reads that keep runs' folders read (``kept._saved_folders``,
        ``kept.folders_named_by``), so the folders its rows name stay while
        the install goes in, and no read that opens them to the editors an
        account invited does (``media_grants._look``), so none opens what an
        install still under way names, one that fails among them
        (``test_a_look_while_an_install_is_under_way_opens_nothing_of_it``).
        Once the install has succeeded, :meth:`finish` moves it over *path*
        after every other file the install puts in place, so a look reads
        it only once the rest of the output is there, or removes *path* when
        the install wrote none, its rows naming no run's folder."""
        from utk_curio.backend.app.datasets.install import media_records

        path = Path(path)
        held = media_records.held_path(path)
        self.note(held)
        self.records.append((held, path, False))
        return held

    def open_once_done(self, path, folders) -> None:
        """Open the runs' folders *folders* the record of the data file
        *path* names to the editors its account invited
        (``media_grants.open_to_invited_editors``) once the install has
        succeeded (:meth:`finish`): an install that fails opens none of them
        (``test_an_install_opens_its_outputs_runs_folders_only_once_it_has_succeeded``)."""
        if folders:
            self.to_open.append((Path(path), set(folders)))

    def finish(self) -> None:
        """Once the install has succeeded, move each file :meth:`beside`
        wrote under a name of its own over the file of the name it goes to,
        in the order they were written, each data file before the files
        named after it (:meth:`beside`'s *named_after*), and then each
        record :meth:`held_back` held; a file named after the old one, or a
        record, that the install did not write for the new one goes. A move
        that fails stops there, is named in the log and raises: what it has
        not moved stays under its own name beside the output until the next
        install of a new output into the folder removes it
        (``installer.drop_other_files``), and nothing is opened. Then the
        runs' folders :meth:`open_once_done` was given are opened."""
        from utk_curio.backend.app.datasets.install import media_grants

        for source, target, there in [*self.moves, *self.records]:
            try:
                if there or os.path.lexists(source):
                    os.replace(source, target)
                else:
                    target.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning(
                    "An install into %s could not put its %s in place, written as %s: %s. What it has not put in "
                    "place stays beside the output until the next install of a new output into the folder "
                    "removes it", self.dest, target.name, source.name, exc,
                )
                raise
        for path, folders in self.to_open:
            media_grants.open_to_invited_editors(path, folders)

    def take_back(self) -> int:
        """Remove what :meth:`note` noted, the last first, each with what is
        in it, through one ``exec_folders.Sweep``, by descriptor from the
        store's folder of datasets. How many stay: each the sweep does not
        find gone once removed, as one it could not reach. The log names how
        many, and they go with the next install of a new output into the
        folder (``installer.drop_other_files``,
        ``test_an_install_that_cannot_take_back_what_it_wrote_counts_it_and_the_next_install_removes_it``)."""
        from utk_curio.sandbox.isolation import exec_folders

        if not self.made:
            return 0
        sweep = exec_folders.Sweep()
        stays = 0
        base = sweep.opened(exec_folders.open_base, self.dest.parent)
        if not base:
            stays = 0 if base is exec_folders.GONE else len(self.made)
        else:
            with base:
                for names in reversed(self.made):
                    folder = sweep.reached(base, names[:-1])
                    if not folder:
                        if folder is exec_folders.NOT_READ:
                            stays += 1
                        continue  # gone, with what was in it, or not reached
                    with folder:
                        if not sweep.removed(folder, names[-1]):
                            stays += 1
        if stays:
            logger.warning(
                "An install into %s that failed could not take back %d of the entries it wrote there; they stay "
                "beside the output the folder holds until the next install of a new output into it removes them",
                self.dest, stays,
            )
        return stays


@contextmanager
def taken_back_if_it_fails(dest) -> Iterator[Written]:
    """A :class:`Written` for an install into the dataset folder *dest*:
    when the block raises, what it noted is taken back
    (:meth:`Written.take_back`), and the error goes on; once the block ends
    without one, the install has succeeded, and what it wrote under names of
    its own goes in place (:meth:`Written.finish`)."""
    written = Written(dest)
    try:
        yield written
    except BaseException:
        written.take_back()
        raise
    written.finish()
