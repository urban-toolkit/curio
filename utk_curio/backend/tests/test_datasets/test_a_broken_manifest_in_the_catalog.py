"""One broken manifest in the Data Catalog drops out of the listing alone.

A shipped dataset's manifest is written by hand. The registry skips a
dataset whose manifest the parser refuses with a ``ManifestError``
(``repositories/registry.py``), and every other caller of the parser
relies on that error too. A manifest that is not JSON, not UTF-8, nested
deeper than Python's JSON reader goes, or holds a field of the wrong type
made the parser raise another error, which the registry let through: the
whole catalog listing failed, for every account.

Here each such manifest is refused with a ``ManifestError`` that names
what is wrong, and a catalog of it beside a copy of a shipped manifest
lists the good dataset, through the registry and through the route.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.domain.manifest import (
    ManifestError,
    load_dataset_manifest,
    load_dataset_manifest_from_dir,
)
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

REPO = Path(__file__).resolve().parents[4]
#: A small shipped dataset: a manifest and a CSV of 16 rows.
SHIPPED = REPO / "datasets" / "data.curio.example-trips-by-mode@1"
GOOD_ID = "data.curio.example-trips-by-mode"
BROKEN_ID = "data.test.broken"


def _shipped() -> dict:
    return json.loads((SHIPPED / "manifest.json").read_text(encoding="utf-8"))


def _broken(**changes) -> bytes:
    """The shipped manifest under the broken dataset's id, with *changes*."""
    return json.dumps({**_shipped(), "id": BROKEN_ID, **changes}, indent=2).encode("utf-8")


#: A field of the wrong type, and the field its refusal names.
WRONG_TYPES = [
    ("compatibility", "1", "compatibility"),
    ("compatibility", [1], "compatibility"),
    ("compatibility", {"major": float("inf")}, "compatibility.major"),
    ("featureCount", "many", "featureCount"),
    ("featureCount", [3], "featureCount"),
    ("featureCount", {"count": 3}, "featureCount"),
    ("featureCount", float("inf"), "featureCount"),
    ("rowCount", "16 rows", "rowCount"),
    ("rowCount", [16], "rowCount"),
    ("rowCount", float("inf"), "rowCount"),
]
WRONG_TYPE_IDS = [f"{field}-{index}" for index, (field, _value, _named) in enumerate(WRONG_TYPES)]

#: A manifest.json that no JSON reader reads.
UNREADABLE = {
    "not-json": _broken()[:-3],
    "not-utf-8": json.dumps({**_shipped(), "id": BROKEN_ID, "name": "Bogotá"}, ensure_ascii=False).encode("latin-1"),
}

#: A manifest.json nested deeper than Python's JSON reader goes: it raises
#: RecursionError, not a JSON error.
NESTED_TOO_DEEP = (
    b'{"id": "' + BROKEN_ID.encode("ascii") + b'", "tags": '
    + b"[" * 100_000 + b"]" * 100_000 + b"}"
)

def _with_text(field: str, value: object, text: str) -> bytes:
    """The broken manifest with *field* set to *value*, in which the JSON
    string "__here__" is replaced by *text*, written as is."""
    return _broken(**{field: value}).decode("utf-8").replace('"__here__"', text).encode("utf-8")


#: A list nested deeper than Python's own calls go, though not as deep as its
#: JSON reader takes: the reader reads it, and the parser's walk of a
#: collection block or a download's parameters went past the limit.
DEEP_LIST = "[" * 1_200 + "]" * 1_200
DEEP_LISTS = {
    "collection": _with_text("collection", {"layout": "__here__"}, DEEP_LIST),
    "discoverySource": _with_text("discoverySource", {"parameters": {"area": "__here__"}}, DEEP_LIST),
}

#: A number longer than Python turns into an integer (4,300 digits).
TOO_MANY_DIGITS = _with_text("rowCount", "__here__", "1" + "0" * 5_000)

#: Each broken manifest, as the bytes of its file.
BROKEN = {
    **{
        name: _broken(**{field: value})
        for name, (field, value, _named) in zip(WRONG_TYPE_IDS, WRONG_TYPES)
    },
    **UNREADABLE,
    "nested-too-deep": NESTED_TOO_DEEP,
    **{f"deep-list-in-{field}": text for field, text in DEEP_LISTS.items()},
    "too-many-digits": TOO_MANY_DIGITS,
}


def _write(folder: Path, text: bytes) -> Path:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_bytes(text)
    return folder


def _catalog(root: Path, broken: bytes) -> Path:
    """A catalog of a copy of the shipped dataset and the broken one."""
    root.mkdir()
    shutil.copytree(SHIPPED, root / SHIPPED.name)
    _write(root / f"{BROKEN_ID}@1", broken)
    return root


@pytest.mark.parametrize("field, value, named", WRONG_TYPES, ids=WRONG_TYPE_IDS)
def test_a_field_of_the_wrong_type_is_refused_by_name(tmp_path, field, value, named):
    folder = _write(tmp_path / f"{BROKEN_ID}@1", _broken(**{field: value}))
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        with pytest.raises(ManifestError, match=re.escape(f"manifest.json.{named} must be")):
            load(folder)


@pytest.mark.parametrize("name", sorted(UNREADABLE))
def test_a_manifest_no_reader_reads_is_refused(tmp_path, name):
    folder = _write(tmp_path / f"{BROKEN_ID}@1", UNREADABLE[name])
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        with pytest.raises(ManifestError, match="manifest.json is not valid JSON"):
            load(folder)


def test_a_manifest_nested_too_deep_is_refused(tmp_path):
    folder = _write(tmp_path / f"{BROKEN_ID}@1", NESTED_TOO_DEEP)
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        with pytest.raises(ManifestError, match="manifest.json is nested too deep"):
            load(folder)


@pytest.mark.parametrize("field", sorted(DEEP_LISTS))
def test_a_list_nested_too_deep_for_the_parser_is_refused(tmp_path, field):
    assert json.loads(DEEP_LISTS[field]), "the JSON reader takes this nesting"
    folder = _write(tmp_path / f"{BROKEN_ID}@1", DEEP_LISTS[field])
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        with pytest.raises(ManifestError, match="manifest.json is nested too deep"):
            load(folder)


def test_a_number_too_long_for_python_is_refused(tmp_path):
    folder = _write(tmp_path / f"{BROKEN_ID}@1", TOO_MANY_DIGITS)
    for load in (load_dataset_manifest_from_dir, load_dataset_manifest):
        with pytest.raises(ManifestError, match="manifest.json is not valid JSON"):
            load(folder)


def test_the_shipped_copy_is_read():
    """The good dataset of each catalog below reads as it ships."""
    assert load_dataset_manifest(SHIPPED).id == GOOD_ID


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_the_registry_lists_the_good_dataset_beside_a_broken_one(tmp_path, monkeypatch, name):
    from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository

    root = _catalog(tmp_path / "catalog", BROKEN[name])
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))

    registry = DatasetRegistryRepository()
    assert [item["id"] for item in registry.list_items()] == [GOOD_ID]
    assert registry.get_catalog_dir(GOOD_ID) == (root / SHIPPED.name).resolve()
    assert registry.get_catalog_dir(BROKEN_ID) is None


@pytest.mark.parametrize(
    "name", ["compatibility-0", "featureCount-3", "not-json", "nested-too-deep", "deep-list-in-collection"],
)
def test_the_catalog_route_lists_the_good_dataset_beside_a_broken_one(
    client, user_and_token, tmp_path, monkeypatch, name,
):
    root = _catalog(tmp_path / "catalog", BROKEN[name])
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))
    _, token = user_and_token

    response = client.get("/api/datasets/catalog?includeHub=true", headers=auth_headers(token))

    assert response.status_code == 200, response.get_data(as_text=True)
    hub = [item["id"] for item in response.get_json()["items"] if item.get("origin") == "hub"]
    assert hub == [GOOD_ID]
