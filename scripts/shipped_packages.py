#!/usr/bin/env python3
"""Write packages/SHIPPED.md, the list of the packages that ship with Curio, or check that it is current.

    python scripts/shipped_packages.py          # write it
    python scripts/shipped_packages.py --check  # exit 1 when it is stale

The list names each package git holds in packages/, which is also where a
package published on this machine goes. Curio reads it to find a package's
tool or skill that an agent's manifest names (``shipped_packages.py`` in
utk_curio/backend/app/packages/repositories/). Run it once a new package is
added to git, or one is taken out.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIST = REPO / "packages" / "SHIPPED.md"
HEADER = """# Packages that ship with Curio

An agent whose manifest names a tool or a skill of a package holds it from the package listed here.
`python scripts/shipped_packages.py` writes this list from the packages git holds in this folder.

"""


def in_git() -> list[str]:
    """The packages git holds in packages/, ``<packageId>@<major>`` each."""
    listed = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "--", "packages"], check=True, capture_output=True, text=True,
    ).stdout.splitlines()
    paths = [path.split("/") for path in listed]
    return sorted(path[1] for path in paths if len(path) == 3 and path[2] == "manifest.json")


def text(names) -> str:
    """The list's text for the packages *names*."""
    return HEADER + "".join(f"- {name}\n" for name in sorted(names))


def main(argv: list[str]) -> int:
    if argv not in ([], ["--check"]):
        print(__doc__, file=sys.stderr)
        return 2
    expected = text(in_git())
    if argv:
        if LIST.is_file() and LIST.read_text(encoding="utf-8") == expected:
            print(f"{LIST.relative_to(REPO)} is current")
            return 0
        print(f"{LIST.relative_to(REPO)} is stale: run python scripts/shipped_packages.py", file=sys.stderr)
        return 1
    LIST.write_text(expected, encoding="utf-8")
    print(f"wrote {LIST.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
