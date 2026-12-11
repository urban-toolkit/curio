"""What an install of a node's output writes in its dataset's folder, taken
back when the install fails before the folder names it.

A new output goes in beside the one the folder holds, and the old output's
files go only once the folder names the new one
(``installer.install_computed_file_for_node``,
``bundle.install_computed_bundle_for_node``). An install that fails before
then, rows that cannot be read now among the reasons
(``media_records.write_record``, 503), takes back what it made there that the
folder did not hold (:func:`taken_back_if_it_fails`), so the folder holds the
old output's files as they were
(``test_an_install_refused_as_its_rows_cannot_be_read_takes_back_what_it_wrote``,
``test_an_install_that_fails_takes_back_the_parts_it_wrote``).
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)


class Written:
    """What an install writes in the dataset folder *dest* that the folder
    did not hold: each path it notes before it writes it (:meth:`note`),
    taken back when the install fails (:meth:`take_back`)."""

    def __init__(self, dest):
        self.dest = Path(dest)
        #: Each entry noted, by its names below the folder that holds *dest*,
        #: the store's folder of datasets.
        self.made: list[tuple[str, ...]] = []
        #: Set once the folder names what was written, a bundle's parts once
        #: its ``bundle.json`` replaced the old bundle's: :meth:`take_back`
        #: then removes nothing
        #: (``test_a_bundle_whose_manifest_fails_after_its_bundle_json_names_its_parts_keeps_them``).
        self.named = False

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

    def take_back(self) -> int:
        """Remove what :meth:`note` noted, the last first, each with what is
        in it, through one ``exec_folders.Sweep``, by descriptor from the
        store's folder of datasets; nothing once :attr:`named` is set. How
        many stay: each the sweep does not find gone once removed, as one it
        could not reach. The log names how many, and they go with the next
        install of a new output into the folder
        (``installer.drop_other_files``,
        ``test_an_install_that_cannot_take_back_what_it_wrote_counts_it_and_the_next_install_removes_it``)."""
        from utk_curio.sandbox.isolation import exec_folders

        if self.named or not self.made:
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
    (:meth:`Written.take_back`), and the error goes on."""
    written = Written(dest)
    try:
        yield written
    except BaseException:
        written.take_back()
        raise
