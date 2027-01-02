#!/usr/bin/env python3
"""Write the list of settings that the WRF Settings node knows, from the registry WRF is built from.

The list, ``settings.json`` of the node's module, holds each setting of
``namelist.input`` by its section: what kind of value it is, and whether it
takes one value, one for each domain, or a list. The node checks a document's
``namelist`` by it.

    python scripts/build_wrf_settings.py <settings.json>            # the version the list is of
    python scripts/build_wrf_settings.py <settings.json> v4.8.1     # another one

It reads the files of https://github.com/wrf-model/WRF at that tag,
``Registry/``, beginning with ``Registry.EM``, as WRF's own build does. One of
them, the settings of the further streams of input and output, is no file there:
the build writes it, by ``tools/gen_streams.c``, and so does this. Standard
library only.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

SOURCES = "https://raw.githubusercontent.com/wrf-model/WRF/{version}/{name}"
#: ``rconfig <kind> <name> namelist,<section> <how many> <default> ...``.
SETTING_RE = re.compile(r"\s*rconfig\s+(\S+)\s+(\S+)\s+namelist,(\S+)\s+(\S+)", re.IGNORECASE)
INCLUDE_RE = re.compile(r"\s*include\s+(\S+)")
#: The file that WRF's build writes, and how its program writes one setting, and one of each stream.
STREAMS = "io_boilerplate_temporary.inc"
ONCE_RE = re.compile(r'fprintf\(fp,"(rconfig [^"%]*)\\n"\)')
STREAM_RE = re.compile(r'fprintf\(fp,"rconfig (\w+) (\w*%s%d\w*) +%s %s[^"]*(?:\\"[^"]*)*\\n",streamtype,i,howset,(maxd|"1")')


def fetched(version: str, name: str) -> str | None:
    """A file of WRF's sources in *version*, or None when it has no such file."""
    try:
        with urllib.request.urlopen(SOURCES.format(version=version, name=name), timeout=60) as reply:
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


def streams(read) -> str:
    """The settings that WRF's build adds, those of each further stream of output and input, as the registry writes one."""
    program = read("tools/gen_streams.c") or ""
    writes = STREAM_RE.findall(program)
    count = re.search(r"MAX_HISTORY\s*=\s*(\d+)", read("arch/preamble") or "")
    if not writes or count is None:
        sys.exit("WRF writes the settings of its further streams in another way now: see tools/gen_streams.c")
    return "\n".join([*ONCE_RE.findall(program), *(
        f"rconfig {kind} {name.replace('%s', stream).replace('%d', str(number))} namelist,time_control {'max_domains' if many == 'maxd' else 1} 0"
        for stream in ("hist", "input") for number in range(1, int(count[1])) for kind, name, many in writes)])


def settings(read, first: str = "Registry.EM") -> dict[str, dict[str, list[str]]]:
    """Each section's settings as ``{name: [kind, how many]}``, from the file *first* and those it
    includes. *read* gives the text of a file of WRF's by its name, or None."""
    found: dict[str, dict[str, list[str]]] = {}
    seen: set[str] = set()

    def walk(name: str) -> None:
        text = "" if name in seen else streams(read) if name == STREAMS else read(f"Registry/{name}")
        if text is None:
            sys.exit(f"the registry includes {name}, which is no file there")
        seen.add(name)
        for line in text.replace("\\\n", " ").splitlines():
            if included := INCLUDE_RE.match(line):
                walk(included[1])
            elif setting := SETTING_RE.match(line):
                kind, name_, section, count = (word.lower() for word in setting.groups())
                found.setdefault(section, {}).setdefault(name_, [kind, how_many(count)])

    walk(first)
    return found


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    target = Path(sys.argv[1])
    version = sys.argv[2] if len(sys.argv) > 2 else f"v{json.loads(target.read_text(encoding='utf-8'))['wrf']}"
    found = settings(lambda name: fetched(version, name))
    lines = [f'  {json.dumps(section)}: {{\n' + ",\n".join(f"    {json.dumps(name)}: {json.dumps(what)}" for name, what in names.items()) + "\n  }"
             for section, names in found.items()]
    target.write_text(f'{{\n"wrf": {json.dumps(version.removeprefix("v"))},\n"settings": {{\n' + ",\n".join(lines) + "\n}\n}\n", encoding="utf-8")
    print(f"WRF {version}: {sum(map(len, found.values()))} settings in {len(found)} sections, in {target}")


if __name__ == "__main__":
    main()
