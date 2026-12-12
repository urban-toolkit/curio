"""What an install of a node's output writes in its dataset's folder: taken
back when the install fails, and put in place once it has written the whole
output.

A new output goes in beside the one the folder holds, and the old output's
files go only once the folder names the new one
(``installer.install_computed_file_for_node``,
``bundle.install_computed_bundle_for_node``). A file of a name the folder
holds, a data file or a bundle's part of the old output's name, or a
bundle's ``bundle.json``, is written under a name of its own beside it, with
the files named after it (:meth:`Written.beside`), and the output's record
of the runs' folders its rows name, its data file's or its bundle's, under a
name no read that opens those folders takes (:meth:`Written.held_back`);
each is moved over the old one only once the install has written the whole
output and its manifest names it (:meth:`Written.put_in_place`), the record
after every other file of the output: each file a move replaces or removes,
and the manifest the folder held, keeps a second name until every move is
made (:meth:`Written.set_aside`), and a move that fails puts back each one
made (:meth:`Written.put_back`), takes back what a move put where the
folder held no file (:meth:`Written.take_back`) and fails the install. The
second names go through an ``exec_folders.Sweep`` as the take-back does
(:meth:`Written._removed`). Once every move is made, the install has
succeeded, and only then are the runs' folders its record names opened to
the editors the account invited
(:meth:`Written.open_once_done`, :meth:`Written.finish`). An install that
fails, rows that cannot be read now among the reasons
(``media_records.write_record``, 503), takes back what it made there that
the folder did not hold (:func:`taken_back_if_it_fails`), so the folder
holds the old output's files as they were, byte for byte, but for a file it
cannot put back, which the log names
(``test_an_install_refused_as_its_rows_cannot_be_read_takes_back_what_it_wrote``,
``test_an_install_that_fails_takes_back_the_parts_it_wrote``,
``test_an_install_that_fails_at_each_step_keeps_the_old_output_of_its_name_as_it_was``,
``test_a_bundle_whose_manifest_fails_keeps_the_old_bundle_as_it_was``,
``test_an_install_whose_move_into_place_fails_keeps_the_old_output_as_it_was``,
``test_a_bundles_moves_into_place_that_fail_at_each_one_keep_the_old_bundle_as_it_was``).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

logger = logging.getLogger(__name__)

#: The names of the files an install works on in a dataset's folder: a file
#: written under a name of its own and an old file's second name,
#: ``.<12 hex>-<name>`` (:meth:`Written.beside`, :meth:`Written.set_aside`),
#: a record held back, ``.<name>.held`` (``media_records.held_path``), and a
#: file being written whole, ``.<name>.<32 hex>.part``
#: (``installer.write_whole``).
_WORKING_NAME = re.compile(r"\.(?:[0-9a-f]{12}-.+|.+\.held|.+\.[0-9a-f]{32}\.part)")


def working_file(name) -> bool:
    """Whether *name*, an entry of a dataset's folder, is the name of a
    file an install works on (:data:`_WORKING_NAME`), not one of an output:
    every copy of a dataset's files leaves those out (``carry.copy_folder``,
    ``test_a_copy_made_while_an_install_is_under_way_leaves_out_the_files_it_works_on``)."""
    return _WORKING_NAME.fullmatch(str(name)) is not None


class Written:
    """What an install writes in the dataset folder *dest*: each path it
    notes before it writes it that the folder did not hold (:meth:`note`),
    taken back when the install fails (:meth:`take_back`), and each file it
    writes beside one of a name the folder holds (:meth:`beside`), and each
    record (:meth:`held_back`), put in its place once the install has
    written the whole output (:meth:`put_in_place`), and each old file put
    back when a move fails (:meth:`put_back`), with the runs' folders its
    records name opened once every file is in place (:meth:`open_once_done`,
    :meth:`finish`)."""

    def __init__(self, dest):
        self.dest = Path(dest)
        #: Each entry noted, by its names below the folder that holds *dest*,
        #: the store's folder of datasets.
        self.made: list[tuple[str, ...]] = []
        #: Each move :meth:`put_in_place` makes, in the order the install
        #: wrote the files: the file written under a name of its own, the
        #: name it goes to, and whether it is always there; one that is not
        #: (a file named after a data file, a record of rows that name no
        #: run's folder) takes the file of the name it goes to away.
        self.moves: list[tuple[Path, Path, bool]] = []
        #: Each record's move (:meth:`held_back`), as :attr:`moves`, made
        #: after every move there.
        self.records: list[tuple[Path, Path, bool]] = []
        #: Each file of the folder the install replaced or removed, in the
        #: order it did, the manifest first, with the second name its old
        #: file keeps (:meth:`set_aside`), None where no file was there.
        self.placed: list[tuple[Path, Path | None]] = []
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
        the install has written the whole output, :meth:`put_in_place` moves
        it over *path*, and each file a function of *named_after* names
        after it (``installer._decode_sidecar_path``) over the one it names
        after *path*."""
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
        account invited does (``media_grants._look``), so a look opens
        nothing an install names while it writes the output, nor anything of
        one that fails then
        (``test_a_look_while_an_install_is_under_way_opens_nothing_of_it``).
        Once the install has written the whole output, :meth:`put_in_place`
        moves it over *path* once every file of the output but the records
        is in place, so a look reads it only then, or removes *path* when
        the install wrote none, its rows naming no run's folder. An install
        holds back one record, its data file's, or a bundle's for all its
        parts (``media_records.write_folders``), so that record's move is the
        install's last, and a look opens nothing of an install that fails as
        it writes or moves its files
        (``test_a_look_between_a_bundles_moves_into_place_opens_nothing_of_one_that_fails``)."""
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

    def set_aside(self, path) -> Path | None:
        """A second name of the file *path* of the folder, which the install
        replaces or removes, beside it: ``.<12 hex>-<name>.held``, which
        keeps the old file until every file is in place (:meth:`finish`) or
        puts it back (:meth:`put_back`). The reads that keep runs' folders
        read an old record under it, and no look does
        (``media_records.HELD_SUFFIX``), so the folders an old record names
        stay while the install goes in. A hard link, which follows no link,
        so the file of the name stays all the while; where the filesystem
        makes none, a copy, made whole or not at all
        (``installer.write_whole``). None where no file is there."""
        from utk_curio.backend.app.datasets.install.installer import write_whole
        from utk_curio.backend.app.datasets.install.media_records import HELD_SUFFIX

        path = Path(path)
        second = path.with_name(f".{uuid.uuid4().hex[:12]}-{path.name}{HELD_SUFFIX}")
        try:
            os.link(path, second, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError:
            write_whole(second, lambda partial: shutil.copy2(path, partial, follow_symlinks=False))
        return second

    def put_in_place(self) -> None:
        """Once the install has written the whole output, move each file
        :meth:`beside` wrote under a name of its own over the file of the
        name it goes to, in the order they were written, each data file
        before the files named after it (:meth:`beside`'s *named_after*),
        and then each record :meth:`held_back` held; a file named after the
        old one, or a record, that the install did not write for the new
        one goes. Each file a move replaces or removes first keeps a second
        name (:meth:`set_aside`), and a name where the folder holds no file
        is noted (:meth:`note`), so what the move puts there is taken back
        with what the install wrote (:meth:`take_back`). A move that fails
        is named in the log and raises, and :func:`taken_back_if_it_fails`
        puts back each file the install replaced or removed, the manifest
        among them (:meth:`put_back`,
        ``test_an_install_whose_move_into_place_fails_keeps_the_old_output_as_it_was``),
        and takes back what it moved where the folder held none
        (``test_a_failed_install_takes_back_what_it_moved_where_the_folder_held_none``)."""
        for source, target, there in [*self.moves, *self.records]:
            try:
                second = self.set_aside(target)
                if second is None:
                    self.note(target)  # no file there: what the move puts there is taken back (take_back)
                self.placed.append((target, second))
                if there or os.path.lexists(source):
                    os.replace(source, target)
                else:
                    target.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning(
                    "An install into %s could not put its %s in place, so it puts back what it put in place: %s",
                    self.dest, target.name, exc,
                )
                raise

    def put_back(self) -> int:
        """Put back each file of the folder the install replaced or removed
        (:attr:`placed`), the last first and the manifest last: the second
        name its old file keeps (:meth:`set_aside`) moved back over it; a
        name where no file was there is left to :meth:`take_back`, which
        removes what the install put there with what it noted. Then the
        second names left go (:meth:`_drop_second_names`). How many it could
        not put back: the log names each, with the second name an old file
        stays under, and the next install of a new output into the folder
        puts the folder right (``installer.drop_other_files``,
        ``test_an_install_that_cannot_put_back_a_file_names_it_and_the_next_install_puts_the_folder_right``)."""
        stays, kept = 0, []
        for path, second in reversed(self.placed):
            if second is None:
                continue  # no file was there: what the install put there is noted, for take_back
            try:
                # Does nothing where both are names of one file, the old one never replaced.
                os.replace(second, path)
            except OSError as exc:
                stays += 1
                kept.append(second)
                logger.warning(
                    "An install into %s that failed could not put back its old %s, which stays as %s beside the "
                    "output until the next install of a new output into the folder: %s",
                    self.dest, path.name, second.name, exc,
                )
        self._drop_second_names(kept)
        return stays

    def _drop_second_names(self, kept=()) -> None:
        """Remove each second name :meth:`set_aside` made that is still
        there, but those of the old files in *kept*, which could not be put
        back, through one ``exec_folders.Sweep`` (:meth:`_removed`). One
        that stays is counted in the log, and the next install of a new
        output into the folder removes it (``installer.drop_other_files``)."""
        stays = self._removed([
            second.relative_to(self.dest.parent).parts
            for _path, second in self.placed if second is not None and second not in kept
        ])
        if stays:
            logger.warning(
                "An install into %s could not remove %d old file(s) it kept beside the output while it put the new "
                "ones in place; they stay until the next install of a new output into the folder removes them",
                self.dest, stays,
            )

    def finish(self) -> None:
        """Once every file is in place (:meth:`put_in_place`), remove the
        second names the old files kept (:meth:`_drop_second_names`), then
        open the runs' folders :meth:`open_once_done` was given."""
        from utk_curio.backend.app.datasets.install import media_grants

        self._drop_second_names()
        for path, folders in self.to_open:
            media_grants.open_to_invited_editors(path, folders)

    def take_back(self) -> int:
        """Remove what :meth:`note` noted, the last first, each with what is
        in it, through one ``exec_folders.Sweep`` (:meth:`_removed`). How
        many stay: the log names how many, and they go with the next install
        of a new output into the folder (``installer.drop_other_files``,
        ``test_an_install_that_cannot_take_back_what_it_wrote_counts_it_and_the_next_install_removes_it``)."""
        stays = self._removed(list(reversed(self.made)))
        if stays:
            logger.warning(
                "An install into %s that failed could not take back %d of the entries it wrote there; they stay "
                "beside the output the folder holds until the next install of a new output into it removes them",
                self.dest, stays,
            )
        return stays

    def _removed(self, entries) -> int:
        """Remove each entry of *entries*, by its names below the store's
        folder of datasets, in that order, each with what is in it, through
        one ``exec_folders.Sweep``, by descriptor from that folder. How many
        stay: each the sweep does not find gone once removed, as one it
        could not reach."""
        from utk_curio.sandbox.isolation import exec_folders

        if not entries:
            return 0
        sweep = exec_folders.Sweep()
        base = sweep.opened(exec_folders.open_base, self.dest.parent)
        if not base:
            return 0 if base is exec_folders.GONE else len(entries)
        stays = 0
        with base:
            for names in entries:
                folder = sweep.reached(base, names[:-1])
                if not folder:
                    if folder is exec_folders.NOT_READ:
                        stays += 1
                    continue  # gone, with what was in it, or not reached
                with folder:
                    if not sweep.removed(folder, names[-1]):
                        stays += 1
        return stays


@contextmanager
def taken_back_if_it_fails(dest) -> Iterator[Written]:
    """A :class:`Written` for an install into the dataset folder *dest*,
    whose manifest keeps a second name first (:meth:`Written.set_aside`),
    or, where the folder holds none, is noted (:meth:`Written.note`). Once
    the block ends without an error, what it wrote under names of its own
    goes in place (:meth:`Written.put_in_place`), and once every file is,
    the install has succeeded (:meth:`Written.finish`). When the block
    raises, or a move into place fails, each file the install replaced or
    removed is put back, the manifest the block replaced among them
    (:meth:`Written.put_back`), what it noted is taken back
    (:meth:`Written.take_back`), and the error goes on."""
    written = Written(dest)
    try:
        manifest = written.dest / "manifest.json"
        second = written.set_aside(manifest)
        if second is None:
            written.note(manifest)  # none there: the manifest the block writes is taken back (take_back)
        written.placed.append((manifest, second))
        yield written
        written.put_in_place()
    except BaseException:
        written.put_back()
        written.take_back()
        raise
    written.finish()
