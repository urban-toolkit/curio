"""``acme.mine@1``: a package of an account's own, which holds an Autark node.

Its one template is the Autark node's own, under the package's id, as Save as
package node writes it. No package Curio ships has it: only what the manifest
in the account's store declares says that a node of it is an Autark node.
"""

from __future__ import annotations

import json
from pathlib import Path

from utk_curio import shipped

#: The package's folder, ``<id>@<major>``.
OWN_PACKAGE = "acme.mine@1"
#: Its one node: ``<package id>/<template id>@<major>``.
OWN_AUTARK = "acme.mine/autk-grammar@1"


def write_own_package(store: Path, document: str | None = None) -> None:
    """Write the package into the package store *store*. Its template ships
    *document*, as one saved from a node with that document does, or none."""
    builtin = json.loads((shipped.path("packages") / "curio.builtin@1" / "manifest.json").read_text(encoding="utf-8"))
    template = next(template for template in builtin["templates"] if template["id"] == "autk-grammar")
    folder = Path(store) / OWN_PACKAGE
    (folder / "sources").mkdir(parents=True)
    if document is not None:
        template["source"] = "sources/autk-grammar.json"
        (folder / template["source"]).write_text(document, encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({
        "id": "acme.mine",
        "name": "My nodes",
        "version": "1.0.0",
        "publisher": "alice",
        "license": "MIT",
        "description": "Nodes saved from a dataflow.",
        "createdAt": "2026-12-24T00:00:00Z",
        "compatibility": {"major": 1},
        "permissions": [],
        "dependencies": {"python": {}, "js": {}, "packages": {}},
        "templates": [template],
    }), encoding="utf-8")


def hold_own_package(user, document: str | None = None) -> None:
    """Put the package in *user*'s own store, and nowhere else."""
    from utk_curio.backend.app.packages import service as packages_service
    from utk_curio.backend.app.projects.services import _user_dir_key

    write_own_package(packages_service.user_packages_dir(_user_dir_key(user)), document)
