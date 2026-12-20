#!/usr/bin/env python3
"""Validate dataflow (``.trill``) JSON files against ``docs/schemas/trill.v1.json``.

WHY
---
The trill format had no written contract until ``docs/schemas/trill.v1.json``.
``projects/storage.py`` reads and writes a spec as opaque JSON, and every reader
downstream is deliberately forgiving — a malformed node is skipped, not
reported. That tolerance is right for a running app and useless for finding out
which of your saved projects are stale.

CI covers the 31 specs committed under ``docs/examples/``. It cannot see your own
projects: ``.curio/`` is gitignored, so those 18-odd files exist only on your
machine. This script is the half that reaches them, which is what makes "all
dataflow jsons are checked against the schema" true rather than aspirational.

What this does NOT check is whether a node's ``type`` resolves to a template
that actually exists. Nodes are defined by package manifests, so resolution
depends on which packages are installed; the schema validates only the shape of
the coordinate. Pass ``--resolve`` to additionally check every node type against
the manifests under ``packages/``.

HOW
---
    python scripts/validate_trill.py docs/examples/01-vega-lite-chained-transforms.json
    python scripts/validate_trill.py docs/examples/           # a directory, recursively
    python scripts/validate_trill.py --all                    # examples + your .curio projects
    python scripts/validate_trill.py --all --resolve          # also check node types resolve
    python scripts/validate_trill.py --all --quiet            # exit code only

Exit code is 0 when every file validated, 1 when any file failed, and 2 on a
usage problem such as an unreadable path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from jsonschema import Draft202012Validator  # noqa: E402

from utk_curio.backend.app.collaboration import shared_selections
from utk_curio.backend.app.packages.service import unversioned_node_type
from utk_curio.backend.app.projects import storage as project_storage
from utk_curio.backend.app.projects.scenarios import scenario_problems

SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "trill.v1.json"
DEFAULT_MAX_ERRORS = 5


def _load_schema() -> Draft202012Validator:
    with SCHEMA_PATH.open(encoding="utf-8") as fh:
        return Draft202012Validator(json.load(fh))


def _template_index() -> dict[str, dict]:
    """Map ``<packageId>/<templateId>`` to its template, from ``packages/``.

    The in-repo catalog, not a user store: that is what makes a bundled
    package resolvable before any user store holds it.
    """
    index: dict[str, dict] = {}
    for manifest_path in sorted((REPO_ROOT / "packages").glob("*/manifest.json")):
        try:
            with manifest_path.open(encoding="utf-8") as fh:
                manifest = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        package_id = manifest.get("id")
        if not isinstance(package_id, str):
            continue
        for template in manifest.get("templates") or []:
            if isinstance(template, dict) and isinstance(template.get("id"), str):
                index[f"{package_id}/{template['id']}"] = template
    return index


# ---------------------------------------------------------------------------
# Corpora
# ---------------------------------------------------------------------------

def _corpora() -> list[tuple[str, list[Path]]]:
    """The three places trill files live, in the order worth reporting them."""
    examples = REPO_ROOT / "docs" / "examples"
    return [
        ("docs/examples", sorted(p for p in examples.glob("*.json") if p.name not in _NOT_TRILL)),
        ("docs/examples/dataflows", sorted((examples / "dataflows").glob("*.json"))),
        (
            ".curio user projects",
            sorted((REPO_ROOT / ".curio" / "users").glob("*/projects/*/spec.trill.json")),
        ),
    ]


# Filenames under .curio/, packages/ and docs/examples/ that are JSON but
# emphatically not dataflows. Without this list, pointing the script at .curio/
# reports every package, agent, and dataset manifest as "missing 'dataflow'",
# noise that buries the real findings. ``use-cases.json`` is the index beside
# the numbered examples that names the use cases among them
# (``projects/shipped.py``).
_NOT_TRILL = {
    "manifest.json",
    "integrity.json",
    "default-packages.json",
    ".seed-state.json",
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "use-cases.json",
}


def _looks_like_trill(path: Path) -> bool:
    """Is this file worth validating as a dataflow?

    A named file is always validated — asking about a specific path deserves a
    verdict, including "this is not a dataflow at all". Directory scans need a
    filter, so a file qualifies on its name (``*.trill.json``) or on carrying a
    top-level ``dataflow`` key. Deliberately not "has a dataflow key" alone: a
    trill file broken badly enough to have lost that key is exactly what someone
    running this wants told about, and the name still identifies it.
    """
    if path.name in _NOT_TRILL:
        return False
    if path.name.endswith(".trill.json"):
        return True
    try:
        with path.open(encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return False
    return isinstance(doc, dict) and "dataflow" in doc


def _files_under(target: Path) -> list[Path]:
    if not target.is_dir():
        return [target]
    # Skip docs/examples/data — dataset fixtures, not dataflows.
    return sorted(
        p
        for p in target.rglob("*.json")
        if p.parent.name != "data" and _looks_like_trill(p)
    )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _describe(error) -> str:
    where = ".".join(str(part) for part in error.absolute_path) or "(root)"
    return f"{where}: {error.message}"


def _shared_selection_problems(nodes) -> list[str]:
    """What the schema cannot say about the agents' selections of *nodes*:
    an entry holds each value once and each number finite, as a write keeps
    it, and its JSON within ``shared_selections.MAX_ENTRY_BYTES``."""
    problems = []
    for index, node in enumerate(nodes if isinstance(nodes, list) else ()):
        metadata = node.get("metadata") if isinstance(node, dict) else None
        held = metadata.get(shared_selections.KEY) if isinstance(metadata, dict) else None
        for view, entry in held.items() if isinstance(held, dict) else ():
            where = f"dataflow.nodes.{index}.metadata.{shared_selections.KEY}.{view}"
            values = entry.get("values") if isinstance(entry, dict) else None
            seen: set = set()
            for value in values if isinstance(values, list) else ():
                if isinstance(value, float) and not shared_selections.is_value(value):
                    problems.append(f"{where}: holds a number that is not finite")
                    break
                if not shared_selections.is_value(value):
                    continue  # the schema says what is wrong with it
                key = (type(value) is str, value)
                if key in seen:
                    problems.append(f"{where}: holds the value {value!r} more than once")
                    break
                seen.add(key)
            size = len(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
            if size > shared_selections.MAX_ENTRY_BYTES:
                problems.append(f"{where}: holds {size} bytes of JSON, more than "
                                f"{shared_selections.MAX_ENTRY_BYTES}")
    return problems


def _validate_one(
    path: Path,
    validator: Draft202012Validator,
    templates: dict[str, dict] | None,
    max_errors: int,
    quiet: bool,
) -> int:
    """Report on one file. Returns 0 when it validated, 1 otherwise.

    A project's ``spec.trill.json`` is read with the history its project
    keeps beside it, so the whole document is validated."""
    try:
        if path.name == project_storage.SPEC_FILE:
            doc = project_storage.read_spec_in(path.parent)
            if doc is None:
                raise FileNotFoundError(path)
        else:
            with path.open(encoding="utf-8") as fh:
                doc = json.load(fh)
    except json.JSONDecodeError as exc:
        if not quiet:
            print(f"  FAIL {_rel(path)}\n    not valid JSON: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        if not quiet:
            print(f"  FAIL {_rel(path)}\n    unreadable: {exc}", file=sys.stderr)
        return 1

    problems = [
        _describe(err)
        for err in sorted(
            validator.iter_errors(doc),
            key=lambda e: [str(p) for p in e.absolute_path],
        )
    ]

    if templates is not None:
        flow = doc.get("dataflow") if isinstance(doc, dict) else None
        nodes = (flow or {}).get("nodes") or []
        unresolved = sorted(
            {
                node.get("type")
                for node in nodes
                if isinstance(node, dict)
                and unversioned_node_type(node.get("type", "")) not in templates
            }
        )
        problems += [
            f"dataflow.nodes: node type {t!r} has no template under packages/"
            for t in unresolved
        ]

    # The lockfile has to cover the node types, or nothing downstream can tell
    # what the dataflow needs. `10-street-vision-cv-analysis.json` once shipped
    # `packages: []` while its nodes referenced the Image Segmentation package's
    # types, and because those types are UNVERSIONED the backend's backfill
    # could only resolve them through packages that were ALREADY installed -
    # which that package, by design, then never was. So three nodes sat on
    # "Loading node…" forever and every edge touching them vanished (#233).
    #
    # Not behind `--resolve`: that flag exists because resolution needs the
    # package catalog on disk, whereas this needs only the document. A guard
    # nobody remembers to switch on is not a guard - and note `--resolve`
    # passed example 10 happily, because the types DO resolve against the repo
    # catalog. Declaring them is the part that was missing.
    flow = doc.get("dataflow") if isinstance(doc, dict) else None
    nodes = (flow or {}).get("nodes") or []
    declared_ids = {
        dir_name.split("@", 1)[0]
        for dir_name in ((flow or {}).get("packages") or [])
        if isinstance(dir_name, str) and "@" in dir_name
    }
    referenced_ids = set()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_type = unversioned_node_type(node.get("type", ""))
        if isinstance(node_type, str) and "/" in node_type:
            referenced_ids.add(node_type.split("/", 1)[0])
    # builtin is always installed and is never a declared dependency.
    undeclared = sorted(referenced_ids - declared_ids - {"curio.builtin"})
    problems += [
        f"dataflow.packages: does not declare {pkg!r}, which dataflow.nodes "
        f"references"
        for pkg in undeclared
    ]

    # What the schema cannot say about scenarios: a node in at most one, and
    # every member a node of this dataflow.
    problems += [f"dataflow.scenarios: {p}" for p in scenario_problems(doc)]

    # Nor about the agents' selections.
    problems += _shared_selection_problems(nodes)

    if not problems:
        if not quiet:
            print(f"  ok   {_rel(path)}")
        return 0

    if not quiet:
        print(f"  FAIL {_rel(path)}  ({len(problems)} problem(s))", file=sys.stderr)
        for line in problems[:max_errors]:
            print(f"    {line}", file=sys.stderr)
        if len(problems) > max_errors:
            print(
                f"    ... and {len(problems) - max_errors} more "
                f"(raise --max-errors to see them)",
                file=sys.stderr,
            )
    return 1


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate trill dataflow JSON against docs/schemas/trill.v1.json.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="A .json file, or a directory to search recursively.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Check docs/examples, docs/examples/dataflows, and .curio user projects.",
    )
    parser.add_argument(
        "--resolve",
        action="store_true",
        help="Also check that every node type resolves to a template under packages/.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Print nothing; communicate through the exit code alone.",
    )
    parser.add_argument(
        "--max-errors",
        type=int,
        default=DEFAULT_MAX_ERRORS,
        metavar="N",
        help=f"Problems to print per file (default {DEFAULT_MAX_ERRORS}).",
    )
    args = parser.parse_args(argv)

    if not SCHEMA_PATH.is_file():
        print(f"Schema not found at {SCHEMA_PATH}", file=sys.stderr)
        return 2
    if args.all and args.paths:
        parser.error("pass either --all or explicit paths, not both")
    if not args.all and not args.paths:
        parser.error("pass one or more paths, or --all")

    validator = _load_schema()
    templates = _template_index() if args.resolve else None
    if args.resolve and not templates:
        print(f"No package manifests found under {REPO_ROOT / 'packages'}", file=sys.stderr)
        return 2

    if args.all:
        groups = _corpora()
    else:
        collected: list[Path] = []
        for raw in args.paths:
            target = Path(raw)
            if not target.exists():
                print(f"No such path: {raw}", file=sys.stderr)
                return 2
            collected += _files_under(target)
        groups = [("selected paths", collected)]

    status = 0
    checked = failed = 0
    for label, files in groups:
        if not args.quiet:
            if not files:
                print(f"\n{label}: none found")
                continue
            print(f"\n{label}: {len(files)} file(s)")
        for path in files:
            result = _validate_one(path, validator, templates, args.max_errors, args.quiet)
            status |= result
            checked += 1
            failed += result

    if not args.quiet:
        if checked == 0:
            print("\nNo trill files found to check.", file=sys.stderr)
            return 2
        print(f"\n{checked - failed}/{checked} file(s) validated against {_rel(SCHEMA_PATH)}")
        if failed:
            print(f"{failed} file(s) did not validate.", file=sys.stderr)
    elif checked == 0:
        return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
