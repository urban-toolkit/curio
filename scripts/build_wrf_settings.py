#!/usr/bin/env python3
"""Write the list of settings that WRF Settings knows, from the registry WRF is built from.

``packages/curio.weather-simulations@1/sources/wrf_settings/settings.json``
holds each setting of ``namelist.input`` by its section: what kind of value it
is, and whether it takes one value, one for each domain, or a list. The node
checks a document's ``namelist`` by it.

    python scripts/build_wrf_settings.py            # the version the list is of
    python scripts/build_wrf_settings.py v4.8.1     # another one

It reads the files of https://github.com/wrf-model/WRF at that tag, ``Registry/``,
beginning with ``Registry.EM``, as WRF's own build does. Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "packages/curio.weather-simulations@1/sources/wrf_settings/settings.json"
REGISTRY = "https://raw.githubusercontent.com/wrf-model/WRF/{version}/Registry/{name}"
#: ``rconfig <kind> <name> namelist,<section> <how many> <default> ...``.
SETTING_RE = re.compile(r"\s*rconfig\s+(\S+)\s+(\S+)\s+namelist,(\S+)\s+(\S+)", re.IGNORECASE)
INCLUDE_RE = re.compile(r"\s*include\s+(\S+)")


def fetched(version: str, name: str) -> str | None:
    """A file of the registry of *version*, or None when it has no such file."""
    try:
        with urllib.request.urlopen(REGISTRY.format(version=version, name=name), timeout=60) as reply:
            return reply.read().decode(errors="replace")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def how_many(count: str) -> str:
    """What the registry's *count* means: ``one`` value, one for each of the ``domains``, or a ``list``."""
    if "max_dom" in count.lower():
        return "domains"
    return "one" if count == "1" else "list"


def settings(read, first: str = "Registry.EM") -> dict[str, dict[str, list[str]]]:
    """Each section's settings as ``{name: [kind, how many]}``, from the file *first* and those it
    includes. *read* gives the text of a file by its name, or None."""
    found: dict[str, dict[str, list[str]]] = {}
    seen: set[str] = set()

    def walk(name: str) -> None:
        text = None if name in seen else read(name)
        seen.add(name)
        for line in (text or "").replace("\\\n", " ").splitlines():
            if included := INCLUDE_RE.match(line):
                walk(included[1])
            elif setting := SETTING_RE.match(line):
                kind, name_, section, count = (word.lower() for word in setting.groups())
                found.setdefault(section, {})[name_] = [kind, how_many(count)]

    walk(first)
    return found


def main() -> None:
    version = sys.argv[1] if len(sys.argv) > 1 else f"v{json.loads(TARGET.read_text(encoding='utf-8'))['wrf']}"
    found = settings(lambda name: fetched(version, name))
    if not found:
        sys.exit(f"WRF has no {version}, or its registry no settings")
    lines = [f'  {json.dumps(section)}: {{\n' + ",\n".join(f"    {json.dumps(name)}: {json.dumps(what)}" for name, what in names.items()) + "\n  }"
             for section, names in found.items()]
    TARGET.write_text(f'{{\n"wrf": {json.dumps(version.removeprefix("v"))},\n"settings": {{\n' + ",\n".join(lines) + "\n}\n}\n", encoding="utf-8")
    print(f"WRF {version}: {sum(map(len, found.values()))} settings in {len(found)} sections, in {TARGET}")


if __name__ == "__main__":
    main()
