"""``manifest.json`` on disk: read one from a package directory and hand it to the domain
validator; stamp a missing ``createdAt``. (Memo dev/143, B2: the file read left ``domain/manifest.py``.)
"""

from __future__ import annotations

import json
from pathlib import Path

from utk_curio.backend.app.agents.domain import tool_names
from utk_curio.backend.app.common.record_clock import utc_now
from utk_curio.backend.app.execution.code_references import check_widget_def, widget_with_default
from utk_curio.backend.app.packages.domain.manifest import (
    ManifestError,
    package_manifest_from_dict,
    PackageManifest,
    _parse_created_at_from_manifest,
)
from utk_curio.backend.app.packages.repositories.python_modules import module_names


def load_package_manifest(package_dir_path: Path, *, sources_from: Path | None = None) -> PackageManifest:
    """Read ``<package_dir>/manifest.json`` and validate the supported subset.

    Cross-checks the directory name against the manifest's ``id`` and
    ``compatibility.major`` (the on-disk dir is authoritative for which
    package is being loaded; the manifest must agree). *sources_from* is the
    folder whose ``sources/`` the package ships, when the manifest was copied
    away from it to be checked (``archive.load_package_manifest_from_dir``).
    """
    manifest_path = package_dir_path / "manifest.json"
    if not manifest_path.is_file():
        raise ManifestError(f"missing manifest.json in {package_dir_path}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{manifest_path}: invalid JSON: {exc}") from exc
    except RecursionError as exc:
        raise ManifestError(f"{manifest_path}: invalid JSON: it is nested too deep to read") from exc
    manifest = package_manifest_from_dict(
        raw, manifest_path=manifest_path, dir_name=package_dir_path.name,
    )
    if not manifest.templates and not module_names(Path(sources_from or package_dir_path), manifest):
        # A package with no node is a library, such as Segmentation, whose
        # modules the packages that name it in ``dependencies.packages``
        # import. One that ships no module either is refused.
        raise ManifestError(f"{manifest_path}.templates must be a non-empty list")
    _refuse_widgets_the_widgets_tab_refuses(manifest, manifest_path)
    _refuse_a_tool_no_provider_names(manifest, manifest_path)
    return manifest


def _refuse_a_tool_no_provider_names(manifest: PackageManifest, manifest_path: Path) -> None:
    """Refuse a tool whose name, as an agent calls it
    (``agents.domain.tool_names.wire_name``, made of the package's id and the
    tool's), is longer than a provider takes. It is checked here for the
    reason the widgets are: the domain imports no other feature."""
    for i, tool in enumerate(manifest.tools):
        name = tool_names.wire_name(f"{manifest.package_id}/{tool.tool_id}")
        if len(name) > tool_names.WIRE_NAME_MAX:
            raise ManifestError(
                f"{manifest_path}.tools[{i}].id {tool.tool_id!r} is too long beside the package's id: an agent "
                f"calls the tool {name}, {len(name)} characters, and a name takes at most {tool_names.WIRE_NAME_MAX}"
            )


def _refuse_widgets_the_widgets_tab_refuses(manifest: PackageManifest, manifest_path: Path) -> None:
    """Refuse a template widget the Widgets tab refuses, with its words. The
    widget is checked as the canvas makes it, with its kind's default when it
    gives none (``widget_with_default``), by ``check_widget_def``, the twin of
    the Widgets tab's ``checkWidgetDef``, beside the template's earlier
    widgets: its name (the schema's widget name ``pattern``, not an input's
    name such as ``input_0``, not an earlier widget's), its type (the schema's
    widget ``type`` enum), its options (choices for a choice kind, each once;
    a slider's bounds; a minimum below the maximum; a step above 0) and its
    default. The manifest keeps the widget as written. It is checked here and
    not in ``domain/manifest.py`` because the domain imports no other feature
    (``tests/test_packages/test_layering.py``); every install, listing and
    build reads its manifest through this function."""
    for i, template in enumerate(manifest.templates):
        widgets = template.widgets or []
        for j, widget in enumerate(widgets):
            if problem := check_widget_def(widget_with_default(widget), widgets[:j]):
                raise ManifestError(f"{manifest_path}.templates[{i}].widgets[{j}]: {problem}")


def merge_missing_manifest_created_at(package_root: Path) -> bool:
    """Persist ``manifest.json`` ``createdAt`` (UTC ISO) when absent or unparsable as zero-ms.

    Returns ``True`` if the manifest file was rewritten. Intended for installers
    so older archives without canonical ordering timestamps still serialize a
    stable ``createdAt`` on disk once. It is rewritten as compact JSON, as a
    bundle zip's values are kept (``bundle_zip.unpack``), so its nesting adds
    no bytes, and one that would then take more than the most an install
    extracts of a manifest (``archive._MAX_FILE_BYTES``, 32 MiB) is refused
    in words, ``archive.InstallerError``, before it is written.
    """
    from utk_curio.backend.app.packages.repositories.archive import _MAX_FILE_BYTES, InstallerError
    from utk_curio.common.json_zlib import limit_in_words

    manifest_path = package_root / "manifest.json"
    if not manifest_path.is_file():
        return False
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, RecursionError):
        # JSON nested too deep to read is left as JSON that does not parse
        # is. What parses here, the compact dump and the read below take as
        # deep: Python's C encoder and its parser stop at the same depth.
        return False
    if not isinstance(raw, dict):
        return False
    _, existing_ms = _parse_created_at_from_manifest(
        raw.get("createdAt"), where=str(manifest_path)
    )
    if existing_ms > 0:
        return False
    raw["createdAt"] = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
    # Indented, a manifest nested deep would take many times the bytes it
    # was extracted in.
    text = json.dumps(raw, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(text) > _MAX_FILE_BYTES:
        raise InstallerError(
            f"manifest.json, as Curio keeps it, would be larger than {limit_in_words(_MAX_FILE_BYTES)}"
        )
    manifest_path.write_bytes(text)
    _, check = _parse_created_at_from_manifest(
        json.loads(manifest_path.read_text(encoding="utf-8")).get("createdAt"),
        where=str(manifest_path),
    )
    if check <= 0:
        raise ManifestError(f"{manifest_path}: failed to stamp canonical createdAt")
    return True
