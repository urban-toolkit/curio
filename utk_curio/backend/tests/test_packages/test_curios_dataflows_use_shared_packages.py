"""Every package and model Curio's dataflows use is in the shared catalog.

Curio's account owns the dataflows it ships, and everyone else opens them as
another account's (#1868). A node saved from such a dataflow as a package node
is refused when only the dataflow's owner has a package it needs, with "ask
them to export the package", and a copy of the dataflow takes its packages
from the shared catalog. Nobody can ask Curio's account."""

from __future__ import annotations

import json

from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code
from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root
from utk_curio.backend.app.projects.shipped import shipped_dataflows


def _used_by(dataflow: dict) -> set:
    """The packages and models *dataflow* uses: those its lockfile names, each
    ``<id>@<major>``, and that of each node's type and of each model its code
    loads, by its id, with the major it names."""
    named = {name for name in dataflow.get("packages") or [] if isinstance(name, str)}
    for node in dataflow.get("nodes") or []:
        template, _, major = str(node.get("type") or "").partition("@")
        package = template.rpartition("/")[0]
        if package:
            named.add(f"{package}@{major}" if major else package)
        named.update(model_ids_in_code(node.get("content")))
    return named


def test_every_package_and_model_curios_dataflows_use_is_in_the_shared_catalog():
    held = {folder.name for folder in catalog_root().iterdir() if (folder / "manifest.json").is_file()}
    in_any_major = {name.rpartition("@")[0] for name in held}
    missing, used = {}, set()
    for each in shipped_dataflows():
        needs = _used_by(json.loads(each.path.read_text(encoding="utf-8"))["dataflow"])
        used |= needs
        gone = sorted(name for name in needs if name not in held and name not in in_any_major)
        if gone:
            missing[each.key] = gone

    assert missing == {}, "a dataflow of Curio's uses a package only its owner has"
    assert len({name.partition("@")[0] for name in used}) >= 10, sorted(used)
