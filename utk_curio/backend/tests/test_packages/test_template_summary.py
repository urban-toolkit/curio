"""``summary``: what a template's nodes do, in a few words, which they show on a zoomed-out canvas.

The canvas shows it in the place of a node's first settings (NodeSummary.tsx),
over as many lines as it needs, so it is short.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from utk_curio.backend.app.packages.domain.manifest import MAX_SUMMARY, ManifestError, TemplateManifest, package_manifest_from_dict
from utk_curio.backend.app.packages.schemas.responses import package_payload
from utk_curio.backend.tests.test_packages.conftest import _manifest_dict

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA = json.loads((REPO_ROOT / "docs/schemas/node-package.v4.json").read_text(encoding="utf-8"))
SHIPPED = {
    f"{manifest['id']}/{template['id']}": template
    for path in sorted((REPO_ROOT / "packages").glob("*/manifest.json"))
    for manifest in [json.loads(path.read_text(encoding="utf-8"))]
    for template in manifest.get("templates") or []
}


def _node(**fields) -> dict:
    return {
        "id": "match", "label": "Match", "category": "computation", "engine": "python", "editor": "code",
        "inputPorts": [], "outputPorts": [], **fields,
    }


@pytest.mark.parametrize("summary, kept", [
    ("Trips that start or end in each place", "Trips that start or end in each place"),
    ("x" * MAX_SUMMARY, "x" * MAX_SUMMARY),
    ("", None),
])
def test_a_template_says_what_its_nodes_do(summary, kept):
    assert not list(Draft202012Validator(SCHEMA).iter_errors(_manifest_dict("test.nodes", kinds=[_node(summary=summary)])))
    assert TemplateManifest.from_json(_node(summary=summary), where="t").summary == kept


@pytest.mark.parametrize("summary", ["x" * (MAX_SUMMARY + 1), ["Trips"], 3])
def test_a_summary_too_long_or_no_text_is_refused(summary):
    assert list(Draft202012Validator(SCHEMA).iter_errors(_manifest_dict("test.nodes", kinds=[_node(summary=summary)])))
    with pytest.raises(ManifestError, match=rf"t\.summary must be a text of at most {MAX_SUMMARY} characters"):
        TemplateManifest.from_json(_node(summary=summary), where="t")


def test_the_listing_gives_the_page_each_templates_summary():
    path = REPO_ROOT / "packages" / "curio.trips@1" / "manifest.json"
    manifest = package_manifest_from_dict(json.loads(path.read_text(encoding="utf-8")), manifest_path=path, dir_name="curio.trips@1")
    (match,) = package_payload(manifest)["templates"]
    assert match["summary"] == SHIPPED["curio.trips/match-trips"]["summary"]
    assert TemplateManifest.from_json(_node(), where="t").summary is None


def test_each_shipped_summary_is_a_few_plain_words_its_label_does_not_say():
    said = {name: template["summary"] for name, template in SHIPPED.items() if template.get("summary")}
    assert said, "no shipped template says what its nodes do"
    for name, summary in said.items():
        assert summary == summary.strip() and not summary.endswith(".") and "\n" not in summary, (name, summary)
        assert summary.lower() != SHIPPED[name]["label"].lower(), name
    # What a loader loads and what a chart draws show in its place.
    assert not [name for name in said if SHIPPED[name].get("loadsDataset") or SHIPPED[name]["category"].startswith("vis_")]
