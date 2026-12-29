"""``working_starter``: what a node starts with when an agent's ``node.create`` gives it no content.

A template comes with working code when its manifest names a ``source`` that
is more than a place to start writing. Python Computation names none; an onnx
model's template may name none, and the cell Curio writes for it is a skeleton
to fill in; a template saved from the package builder untouched holds the
builder's own opening text.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from utk_curio.backend.app.execution.code_references import normalize_widgets
from utk_curio.backend.app.projects import services as projects_services
from utk_curio.backend.tests.test_packages.conftest import _manifest_dict
from utk_curio.backend.tests.test_packages.test_model_packages import _model_manifest
from utk_curio.backend.tests.test_packages.test_starter_is_content import _auth

PACKAGES = Path(__file__).resolve().parents[4] / "packages"


@pytest.fixture()
def project(client, user_and_token):
    """``(key, id)``: Alice's store and a dataflow of hers."""
    user, token = user_and_token
    body = {"name": "starters", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
    created = client.post("/api/projects", json=body, headers=_auth(token))
    assert created.status_code == 201, created.get_data(as_text=True)
    return projects_services._user_dir_key(user), created.get_json()["id"]


def _enlist(key: str, project_id: str, dirs) -> None:
    from utk_curio.backend.app.packages.domain.spec_packages import set_project_packages
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(key, project_id)
    set_project_packages(spec, set(dirs))
    projects_storage.write_spec(key, project_id, spec)


def _write(key: str, dir_name: str, manifest: dict, sources: dict[str, str] | None = None) -> None:
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    folder = user_packages_dir(key) / dir_name
    (folder / "sources").mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name, text in (sources or {}).items():
        (folder / "sources" / name).write_text(text, encoding="utf-8")


def test_each_shipped_template_that_names_a_source_comes_with_working_code_and_no_other_does(project, tmp_curio):
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    key, project_id = project
    folders = sorted(path.parent for path in PACKAGES.glob("*/manifest.json"))
    for folder in folders:
        shutil.copytree(folder, user_packages_dir(key) / folder.name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("models", "skills"))
    _enlist(key, project_id, [folder.name for folder in folders])
    working, bare = [], []
    for folder in folders:
        for template in json.loads((folder / "manifest.json").read_text(encoding="utf-8")).get("templates") or []:
            node_type = f"{folder.name.split('@')[0]}/{template['id']}"
            starter = packages_services.working_starter(key, project_id, node_type)
            if not template.get("source"):
                assert starter is None, node_type
                bare.append(node_type)
                continue
            assert starter == {"content": (folder / template["source"]).read_text(encoding="utf-8"),
                               "widgets": normalize_widgets(template.get("widgets") or [])}, node_type
            working.append(node_type)
    assert working and "curio.builtin/python-computation" in bare, (working, bare)


#: What the package builder opened a new template with while node code read its input as ``arg``.
OLD_BUILDER = ("# `arg` holds the upstream input (a single value, or a list when\n"
               "# multiple input ports are wired). Return the value to send downstream.\n"
               "return arg\n")


@pytest.mark.parametrize("source", ["comments", "script", "builder", "old-builder", "return-arg", "blank"])
def test_a_source_that_is_only_a_place_to_start_writing_is_none(project, tmp_curio, source):
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.packages.builder.factory import _STARTER_CODE_SENTINEL

    text = {"comments": "# Read input_0 here.\n\n    # Return the table.\n", "script": "// Read input_0 here.\n",
            "builder": _STARTER_CODE_SENTINEL, "old-builder": OLD_BUILDER, "return-arg": "return arg\n", "blank": "\n"}[source]
    key, project_id = project
    template = {"id": "step", "label": "Step", "category": "computation", "engine": "python", "editor": "code",
                "inputPorts": [{"types": ["DATAFRAME"]}], "outputPorts": [{"types": ["DATAFRAME"]}],
                "source": "sources/step.py"}
    _write(key, "test.steps@1", _manifest_dict("test.steps", kinds=[template]), {"step.py": text})
    _enlist(key, project_id, ["test.steps@1"])
    assert packages_services.working_starter(key, project_id, "test.steps/step") is None

    # One statement, and it comes with working code.
    _write(key, "test.steps@1", _manifest_dict("test.steps", kinds=[template]), {"step.py": text + "return input_0.dropna()\n"})
    assert packages_services.working_starter(key, project_id, "test.steps/step") == {
        "content": text + "return input_0.dropna()\n", "widgets": [],
    }


def test_the_skeleton_curio_writes_for_a_model_is_none(project, tmp_curio):
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.packages.application.starters import template_starter

    key, project_id = project
    _write(key, "ai.test.tiny-model@1", _model_manifest())
    _enlist(key, project_id, ["ai.test.tiny-model@1"])
    skeleton, language = template_starter(key, project_id, "ai.test.tiny-model/tiny")
    assert language == "python" and "session.run(" in skeleton, skeleton
    assert packages_services.working_starter(key, project_id, "ai.test.tiny-model/tiny") is None


def test_a_package_the_project_does_not_hold_gives_none(project, tmp_curio):
    from utk_curio.backend.app.packages import service as packages_services

    key, project_id = project
    template = {"id": "step", "label": "Step", "category": "computation", "engine": "python", "editor": "code",
                "inputPorts": [{"types": ["DATAFRAME"]}], "outputPorts": [{"types": ["DATAFRAME"]}],
                "source": "sources/step.py"}
    _write(key, "test.steps@1", _manifest_dict("test.steps", kinds=[template]), {"step.py": "return input_0\n"})
    assert packages_services.working_starter(key, project_id, "test.steps/step") is None
    assert packages_services.working_starter(key, project_id, "") is None
