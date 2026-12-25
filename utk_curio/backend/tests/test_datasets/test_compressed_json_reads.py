"""A dict or list output is kept compressed, as ``<id>.json.zlib``.

- Each read that decompresses one for the Data Catalog reads at most
  ``file_meta``'s limit of its JSON, and refuses one that holds more in words
  that name the limit: the install of an output's part, a preview, and the
  Export of a zip of an output's parts, as the install, the publish and the
  Export of a whole output do.
- Publish and install refuse one whose compressed JSON is cut short, or is
  not zlib's, in words, each with its own error, as Export does, and each
  answers 500 for it, the zip of an output's parts among them.

The tests set the limit to 1 MiB, and their large output holds more JSON.
"""
from __future__ import annotations

import base64
import json

import pytest

#: The limit the tests read with, and the words a refusal names it in.
LIMIT = 1024 * 1024
LIMIT_WORDS = "1 MiB"

#: A list whose JSON is about 2 MB, more than :data:`LIMIT`.
LARGE = list(range(300_000))

#: A dict output's value.
VALUE = {"zone": "North", "pm25": 12.1}

#: The account and the dataflow an output is installed for.
USER = "1"
DATAFLOW = "df-compressed-json"


def _raised(call):
    """What *call* raised, or None when it returned."""
    try:
        call()
    except Exception as exc:  # noqa: BLE001 - what it raised is what a test reads
        return exc
    return None


def _install(art_id, data_type):
    """The install of the output *art_id* into the account's store."""
    from utk_curio.backend.app.datasets.install.bundle import install_node_output

    return install_node_output(
        USER, node_id="py-1", path_ref=art_id, data_type=data_type, dataflow_id=DATAFLOW,
        node_type="curio.builtin/python-computation",
    )


def _live(node_id, art_id, data_type):
    """The ``liveOutputs`` a request names one live output by."""
    entry = {"node_id": node_id, "filename": art_id, "data_type": data_type}
    return base64.b64encode(json.dumps([entry]).encode()).decode()


def _cut(path):
    """The compressed JSON at *path*, cut short."""
    path.write_bytes(path.read_bytes()[:-8])


def _not_zlib(path):
    """Bytes that are not zlib's in place of the compressed JSON at *path*."""
    path.write_bytes(json.dumps(VALUE).encode("utf-8"))


#: The two ways a kept ``.json.zlib`` cannot be read.
DAMAGES = [pytest.param(_cut, id="cut_short"), pytest.param(_not_zlib, id="not_zlib")]


def test_an_install_of_an_outputs_part_holding_more_json_than_its_limit_is_refused_naming_the_limit(
    app, monkeypatch,
):
    """A tuple output whose list part holds more JSON than the most an
    install decompresses, here 1 MiB, is refused in words that name it."""
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import store_sandbox_artifact

    monkeypatch.setattr(file_meta, "MAX_PARSED_COUNT_BYTES", LIMIT)
    art_id = store_sandbox_artifact((LARGE, 1), node_id="py-1")

    raised = _raised(lambda: _install(art_id, "outputs"))

    assert (type(raised).__name__, LIMIT_WORDS in str(raised)) == ("InstallerError", True), repr(raised)


@pytest.mark.parametrize("damage", DAMAGES)
@pytest.mark.parametrize("shape", ["an_output", "a_part"])
def test_an_install_of_compressed_json_that_cannot_be_read_is_refused_in_words(app, shape, damage):
    """A dict output, or a dict part of a tuple output, whose compressed
    JSON is cut short or is not zlib's, is refused by its install with an
    install's error, in words that say it could not be decompressed."""
    from utk_curio.backend.app.datasets.install.bundle import resolve_output_bundle_parts
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        store_sandbox_artifact,
        stored_artifact_file,
    )

    if shape == "an_output":
        art_id = store_sandbox_artifact(VALUE, node_id="py-1")
        damage(stored_artifact_file(art_id))
    else:
        art_id = store_sandbox_artifact((VALUE, 1), node_id="py-1")
        damage(resolve_output_bundle_parts(art_id, None)[0].source_path)

    raised = _raised(lambda: _install(art_id, "dict" if shape == "an_output" else "outputs"))

    assert (type(raised).__name__, str(raised).startswith("Could not decompress")) == (
        "InstallerError", True,
    ), repr(raised)


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_publish_of_compressed_json_that_cannot_be_read_is_refused_in_words(
    client, user_and_token, tmp_path, monkeypatch, damage,
):
    """A live dict output whose compressed JSON is cut short, or is not
    zlib's, is not published: the publish is refused in words that say it
    could not be decompressed, and nothing is written to the catalog."""
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, stored_artifact_file
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    token = user_and_token[1]
    art_id = save_to_duckdb(VALUE, node_id="n", session_id=token)
    damage(stored_artifact_file(art_id))

    resp = client.post("/api/datasets/publish", data=json.dumps({
        "datasetId": "computed.n", "liveOutputs": [{"node_id": "n", "filename": art_id, "data_type": "dict"}],
    }), headers=auth_headers(token))

    error = str((resp.get_json() or {}).get("error"))
    assert (resp.status_code, error.startswith("Could not decompress")) == (500, True), error
    assert not catalog.exists() or not any(catalog.rglob("*")), sorted(catalog.rglob("*"))


@pytest.mark.parametrize("damage", DAMAGES)
def test_an_install_from_the_catalog_of_compressed_json_that_cannot_be_read_answers_500_in_words(
    client, user_and_token, damage,
):
    """The Data Catalog's install of a live dict output whose compressed JSON
    is cut short, or is not zlib's, answers 500, as its publish and its
    Export do, in words that say it could not be decompressed."""
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        store_sandbox_artifact,
        stored_artifact_file,
    )

    token = user_and_token[1]
    project_id = create_project(client, token, name="Unreadable output")
    art_id = store_sandbox_artifact(VALUE, node_id="py-1")
    damage(stored_artifact_file(art_id))
    dataset_id = computed_dataset_id("py-1", project_id)

    resp = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({
        "datasetId": dataset_id,
        "sourceItem": {
            "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
            "producerNodeId": "py-1", "format": "json", "title": "Values",
        },
    }), headers=auth_headers(token))

    error = str((resp.get_json() or {}).get("error"))
    assert (resp.status_code, error.startswith("Could not decompress")) == (500, True), error


def test_a_preview_of_more_json_than_its_limit_shows_no_rows_and_names_the_limit(
    client, user_and_token, monkeypatch,
):
    """A live list output whose JSON is larger than the most a preview
    decompresses, here 1 MiB, previews no rows, and says so in words that
    name that limit."""
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    monkeypatch.setattr(file_meta, "MAX_PARSED_COUNT_BYTES", LIMIT)
    token = user_and_token[1]
    art_id = save_to_duckdb(LARGE, node_id="n", session_id=token)

    resp = client.get(
        "/api/datasets/computed.n/preview", headers=auth_headers(token),
        query_string={"liveOutputs": _live("n", art_id, "list")},
    )

    payload = resp.get_json() or {}
    assert (resp.status_code, payload.get("rows"), LIMIT_WORDS in str(payload.get("message"))) == (
        200, [], True,
    ), str(payload)[:300]


def test_a_zip_of_an_outputs_part_holding_more_json_than_its_limit_is_refused_naming_the_limit(
    client, user_and_token, monkeypatch,
):
    """The Export of a tuple output whose list part holds more JSON than the
    most Export decompresses, here 1 MiB, sends no zip: it is refused in
    words that name that limit."""
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setattr(file_meta, "MAX_PARSED_COUNT_BYTES", LIMIT)
    token = user_and_token[1]
    art_id = save_to_duckdb((LARGE, 1), node_id="n", session_id=token)

    resp = client.get(
        "/api/datasets/computed.n/download", headers=auth_headers(token),
        query_string={"liveOutputs": _live("n", art_id, "outputs")},
    )

    answer = resp.data.decode("utf-8", "replace")
    assert (resp.status_code, LIMIT_WORDS in answer) == (400, True), answer[:300]


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_zip_of_an_outputs_part_whose_compressed_json_cannot_be_read_is_refused_in_words(
    client, user_and_token, monkeypatch, damage,
):
    """The Export of a tuple output whose dict part's compressed JSON is cut
    short, or is not zlib's, sends no zip: it answers 500, as the Export of a
    whole output does, in words that say a part could not be decompressed."""
    from utk_curio.backend.app.datasets.install.bundle import resolve_output_bundle_parts
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    token = user_and_token[1]
    art_id = save_to_duckdb((VALUE, 1), node_id="n", session_id=token)
    damage(resolve_output_bundle_parts(art_id, token)[0].source_path)

    resp = client.get(
        "/api/datasets/computed.n/download", headers=auth_headers(token),
        query_string={"liveOutputs": _live("n", art_id, "outputs")},
    )

    answer = resp.data.decode("utf-8", "replace")
    assert (resp.status_code, "Could not decompress a part of this dataset" in answer) == (500, True), answer[:300]
