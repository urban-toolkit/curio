"""The packages that ship with Curio, by the list kept beside them.

Repositories layer of the packages package. The shipped ``packages/``
(``utk_curio/shipped.py``) also takes the packages people publish on this Curio
(``catalog_dir.py``). ``packages/SHIPPED.md``, which
``scripts/shipped_packages.py`` writes, lists those that ship, one
``- <packageId>@<major>`` line each. A tool or a skill of a package that an
agent's manifest names is read from one of these (:func:`folder_of`).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from utk_curio import shipped
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE

log = logging.getLogger(__name__)

#: The list, in the shipped ``packages/``.
LIST_FILE = "SHIPPED.md"
_ENTRY_RE = re.compile(r"^- (\S+)[ \t]*$", re.MULTILINE)


def folder() -> Path:
    """The folder the packages that ship with Curio are in."""
    return shipped.path("packages")


def listed() -> tuple[str, ...]:
    """The packages that ship with Curio, ``<packageId>@<major>`` each, as the
    list names them; none, logged, when the list cannot be read."""
    file = folder() / LIST_FILE
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.error("The list of the packages that ship with Curio cannot be read, so no agent holds a package's "
                  "tool or skill its manifest names: %s", exc)
        return ()
    return tuple(name for name in _ENTRY_RE.findall(text) if PACKAGE_DIR_RE.fullmatch(name))


def folder_of(package_id: str) -> Path | None:
    """The folder of the package *package_id* as it ships with Curio, of its
    highest major when several do; None when it is no package that ships."""
    majors = [int(name.rsplit("@", 1)[1]) for name in listed() if name.rsplit("@", 1)[0] == package_id]
    if not majors:
        return None
    found = folder() / f"{package_id}@{max(majors)}"
    return found if (found / "manifest.json").is_file() else None
