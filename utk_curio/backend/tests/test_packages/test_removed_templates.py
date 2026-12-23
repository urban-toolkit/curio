"""``removed``: the templates a package no longer has, each with what its nodes say.

A node of such a template, in a dataflow saved while the package had it,
draws the canvas's "Removed node type" card, which ends with the sentence the
manifest gives here (``tests/components/unresolvedNode.test.tsx``). The server
reads the field with the manifest and lists it with the package.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from utk_curio.backend.app.packages.domain.manifest import ManifestError, package_manifest_from_dict
from utk_curio.backend.app.packages.schemas.responses import package_payload
from utk_curio.backend.tests.test_packages.conftest import _manifest_dict

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA = json.loads((REPO_ROOT / "docs/schemas/node-package.v4.json").read_text(encoding="utf-8"))
OLD = {"id": "old-kind", "message": "Use Demo instead."}


def _parse(manifest: dict):
    return package_manifest_from_dict(manifest, manifest_path=Path("manifest.json"), dir_name="ai.test.demo@1")


def _schema_errors(manifest: dict) -> list:
    return list(Draft202012Validator(SCHEMA).iter_errors(manifest))


def test_the_listing_carries_what_the_manifest_says():
    manifest = {**_manifest_dict(), "removed": [OLD]}
    assert not _schema_errors(manifest)
    assert package_payload(_parse(manifest))["removed"] == [OLD]
    assert "removed" not in package_payload(_parse(_manifest_dict()))


@pytest.mark.parametrize("removed", [
    pytest.param({"old-kind": "Use Demo instead."}, id="not-a-list"),
    pytest.param(["old-kind"], id="not-an-object"),
    pytest.param([{**OLD, "id": "Old kind"}], id="not-a-template-id"),
    pytest.param([{"id": "old-kind"}], id="no-message"),
    pytest.param([{**OLD, "message": "  "}], id="a-blank-message"),
])
def test_the_server_and_the_schema_refuse_an_entry_of_any_other_shape(removed):
    manifest = {**_manifest_dict(), "removed": removed}
    assert _schema_errors(manifest)
    with pytest.raises(ManifestError, match=r"manifest\.json\.removed"):
        _parse(manifest)


@pytest.mark.parametrize("removed", [
    pytest.param([{**OLD, "id": "demo-kind"}], id="a-template-of-the-package"),
    pytest.param([OLD, {**OLD, "message": "Use another."}], id="named-twice"),
])
def test_an_id_the_package_has_or_names_twice_is_refused(removed):
    with pytest.raises(ManifestError, match="one of the package's templates, or is named twice"):
        _parse({**_manifest_dict(), "removed": removed})
