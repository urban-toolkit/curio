"""Drift guards for the portable ``curio_data_path`` contract.

Three places decide on the same dataset-id grammar, whether a generated
loader snippet is safe, and two independent copies of the same cap bound how
many ids one execution may resolve. The grammar is one contract,
``src/contracts/catalogCode.json``, which each place reads; the caps sit in two
processes, so nothing but a test keeps them equal:

* the frontend generator decides whether to emit an id call at all;
* the backend generator makes the same decision server-side;
* the backend scanner decides which emitted calls it will resolve;
* the backend and the sandbox each independently truncate the id list.

A one-sided edit degrades quietly. Loosen the scanner alone and ids the
generators refuse to emit become resolvable; tighten it alone and legitimately
generated snippets stop resolving and fail at runtime instead. Raise one cap
alone and the extra ids are silently dropped by whichever side kept the lower
number. This module follows the precedent in ``test_sink_node_type_parity.py``
and regexes the TS source, the contract's id put in where it reads it, so
either side failing to move fails CI.
"""
from __future__ import annotations

import re
from pathlib import Path

from utk_curio.backend.app.datasets.domain.code_refs import (
    DATASET_PATH_CALL_RE as _DATASET_PATH_CALL_RE,
    MAX_DATASET_IDS as MAX_EXEC_DATASET_IDS,
)
from utk_curio.backend.app.datasets.domain.catalog_item import _SAFE_DATASET_ID_RE
from utk_curio.common import shared_constants

REPO_ROOT = Path(__file__).resolve().parents[4]
SNIPPETS_TS = (
    REPO_ROOT
    / "utk_curio/frontend/urban-workflows/src/services/datasetCatalog/datasetLoaderSnippets.ts"
)
SANDBOX_API = REPO_ROOT / "utk_curio/sandbox/app/api.py"

# The shared grammar, written once here. Every copy below must reduce to it.
ID_BODY = "[A-Za-z0-9][A-Za-z0-9._@-]{0,199}"

#: Where the TS source reads the contract's id.
CONTRACT_ID_IN_TS = "${catalogCode.itemId}"


def _snippets_source() -> str:
    """The frontend generator's source, which must read the shared contract."""
    src = SNIPPETS_TS.read_text(encoding="utf-8")
    assert 'import catalogCode from "../../contracts/catalogCode.json";' in src, (
        f"{SNIPPETS_TS} no longer reads contracts/catalogCode.json"
    )
    return src


def _with_the_contracts_id(pattern: str) -> str:
    assert CONTRACT_ID_IN_TS in pattern, pattern
    return pattern.replace(CONTRACT_ID_IN_TS, shared_constants.read("catalogCode")["itemId"])


def _frontend_id_regex() -> str:
    match = re.search(r"SAFE_DATASET_ID_RE\s*=\s*new RegExp\(`\^(.+?)\$`\)", _snippets_source())
    assert match, f"could not find SAFE_DATASET_ID_RE in {SNIPPETS_TS}"
    return _with_the_contracts_id(match.group(1))


def _frontend_scanner() -> str:
    """The pattern ``datasetIdsInCode`` scans with, its flags ``g``."""
    match = re.search(r'new RegExp\(\s*String\.raw`([^`]*)`,\s*"g",?\s*\)', _snippets_source())
    assert match, f"could not find the scanner's RegExp in {SNIPPETS_TS}"
    return _with_the_contracts_id(match.group(1))


def test_backend_generator_and_frontend_generator_share_the_id_grammar():
    backend = _SAFE_DATASET_ID_RE.pattern
    assert backend == f"^{ID_BODY}$", backend
    assert _frontend_id_regex() == ID_BODY, _frontend_id_regex()


def test_the_scanner_accepts_exactly_what_the_generators_emit():
    scanner_body = re.search(
        r"\(\[A-Za-z0-9\]\[A-Za-z0-9\._@-\]\{0,199\}\)", _DATASET_PATH_CALL_RE.pattern
    )
    assert scanner_body, _DATASET_PATH_CALL_RE.pattern

    # Behavioural check, not just textual: agreement on concrete ids.
    accepted = [
        "imported.cities",
        "computed.flow-1.node_2@1",
        "a",
        "A0._@-" + "x" * 100,
        "x" * 200,
    ]
    rejected = ["", ".leading", "-leading", "_leading", "has space", "quote\"id", "x" * 201]

    for dataset_id in accepted:
        assert _SAFE_DATASET_ID_RE.match(dataset_id), dataset_id
        assert _DATASET_PATH_CALL_RE.search(
            f'curio_data_path("{dataset_id}")'
        ), dataset_id

    for dataset_id in rejected:
        assert not _SAFE_DATASET_ID_RE.match(dataset_id), dataset_id
        assert not _DATASET_PATH_CALL_RE.search(
            f'curio_data_path("{dataset_id}")'
        ), dataset_id


def test_scanner_accepts_both_quote_styles():
    for quoted in ('"imported.x"', "'imported.x'"):
        assert _DATASET_PATH_CALL_RE.search(f"curio_data_path({quoted})")
    # Mismatched quotes are not a call.
    assert not _DATASET_PATH_CALL_RE.search("curio_data_path(\"imported.x')")


def test_the_scanner_finds_an_id_followed_by_options():
    """A raster's loader reads a window, ``curio_load_data("<id>", bounds=...)``,
    a bundle's one file is ``part=...``, and the generators emit
    ``bounds=None``: the id is still the whole first
    argument, so every scanner finds it, the frontend's included."""
    from utk_curio.backend.app.agents.application import source_grounding
    from utk_curio.backend.app.datasets.domain.code_refs import COLLECTION_CALL_RE

    catalog_calls = source_grounding._catalog_call_re(source_grounding.data_catalog_calls())
    for code in (
        'src = curio_load_data("data.scout.depth", bounds=None)',
        "src = curio_load_data( 'data.scout.depth' , bounds=(-90.48, 41.44, -90.46, 41.46))",
        'src = curio_load_data("data.scout.depth", part="2020_2040_NbS.tif", bounds=None)',
    ):
        assert [i for _q, i in _DATASET_PATH_CALL_RE.findall(code)] == ["data.scout.depth"], code
        assert [i for _q, i in COLLECTION_CALL_RE.findall(code)] == ["data.scout.depth"], code
        assert [m.group(3) for m in catalog_calls.finditer(code)] == ["data.scout.depth"], code
    # The id must be the whole first argument, not the start of an expression.
    assert not _DATASET_PATH_CALL_RE.search('curio_load_data("data.scout" + suffix)')
    assert _frontend_scanner() == _DATASET_PATH_CALL_RE.pattern, (
        "the frontend scanner must find and end the id the way DATASET_PATH_CALL_RE does"
    )


def test_a_photo_loaded_where_its_tiles_are_asked_for_is_a_use_of_its_dataset():
    """A node may load its photo in the call that asks for its tiles,
    ``curio_load_tiles(curio_load_collection("<id>"), ...)``. Every scanner
    finds the id there as it does on a line of its own, the frontend's
    included, and none takes a tile's id for a dataset's."""
    from utk_curio.backend.app.agents.application import source_grounding
    from utk_curio.backend.app.datasets.domain.code_refs import collection_ids_in_code, dataset_ids_in_code

    catalog_calls = source_grounding._catalog_call_re(source_grounding.data_catalog_calls())
    for code, named in (
        ('rows = curio_load_tiles(curio_load_collection("data.x.photo"), bounds=(1, 2, 3, 4))', ["data.x.photo"]),
        ("rows = curio_load_tiles( photo=curio_load_collection( 'data.x.photo' ), zoom=16)", ["data.x.photo"]),
        ('rows = curio_load_tiles(curio_load_collection("data.x.photo"), ["16/16816/24357"])', ["data.x.photo"]),
        ('rows = curio_load_tiles(input_0, tiles=["16/16816/24357"])', []),
    ):
        assert dataset_ids_in_code(code) == named, code
        assert collection_ids_in_code(code) == named, code
        assert [m.group(3) for m in catalog_calls.finditer(code)] == named, code
        assert [i for _q, i in re.findall(_frontend_scanner(), code)] == named, code


def test_sandbox_cap_matches_the_backend_cap():
    """The sandbox truncates ``dataset_paths`` independently of the backend.

    ``sandbox/app/api.py`` reshapes what the backend sends with
    ``catalog_helpers.dataset_refs``, which keeps the paths of at most
    ``MAX_NAMED_DATASETS`` ids the code names (and the layers of the layer
    groups among them), a number of its own: the sandbox does not import the
    backend. If the backend cap is raised without touching it, every id past the
    sandbox's limit is dropped and the node fails with a confusing per-id error.
    """
    from utk_curio.sandbox.util.catalog_helpers import MAX_NAMED_DATASETS, dataset_refs

    src = SANDBOX_API.read_text(encoding="utf-8")
    assert re.search(r"dataset_refs\(\s*request\.json\.get\('dataset_paths'\)", src), (
        f"{SANDBOX_API} no longer reshapes dataset_paths with catalog_helpers.dataset_refs"
    )
    assert MAX_NAMED_DATASETS == MAX_EXEC_DATASET_IDS, (
        f"sandbox truncates at {MAX_NAMED_DATASETS} but the backend cap is "
        f"{MAX_EXEC_DATASET_IDS}"
    )
    named = {f"imported.x{index:03d}": f"/data/{index}.csv" for index in range(MAX_EXEC_DATASET_IDS + 8)}
    kept, _formats = dataset_refs(named, {})
    assert list(kept) == list(named)[:MAX_EXEC_DATASET_IDS]


def _check_catalog_helper_ids(label: str, nodes: list[dict]) -> int:
    """Assert every catalog helper call in ``nodes`` names a bare id the
    scanner finds, and return how many ids were checked."""
    checked = 0
    for node in nodes:
        content = node.get("content") or ""
        # A call with a quoted argument; prose naming a helper is not one.
        if not re.search(r"""curio_(?:load_data|data_path|load_collection)\(\s*["']""", content):
            continue
        found = _DATASET_PATH_CALL_RE.findall(content)
        assert found, (
            f"{label} node {node['id']} calls a catalog helper but "
            f"the backend scanner finds no id in it; check the quoting and "
            f"that the id matches {ID_BODY}"
        )
        for _quote, dataset_id in found:
            assert _SAFE_DATASET_ID_RE.match(dataset_id), dataset_id
            # The call takes the bare manifest id. An ``@major`` suffix
            # passes the grammar but misses the by-id lookup in
            # ``resolve_execution_paths``, and the miss is swallowed.
            assert "@" not in dataset_id, (
                f"{label} node {node['id']}: {dataset_id!r} carries a "
                f"major version; curio_data_path takes the bare id "
                f"(the '@<major>' form is the dirName, used by "
                f"dataflow.datasets refs)"
            )
            checked += 1
    return checked


def test_the_scanner_finds_every_id_the_curated_examples_reference():
    """Third copy of the grammar, third chance to drift.

    The example specs are hand-edited JSON, not generator output, so nothing
    otherwise guarantees the ids they carry are ones ``_DATASET_PATH_CALL_RE``
    will actually find. An id the scanner misses is simply absent from
    ``dataset_paths``, and surfaces as the sandbox's runtime "not available in
    this environment" rather than as a test failure.
    """
    import json

    examples = sorted((REPO_ROOT / "docs" / "examples").glob("[0-9][0-9]-*.json"))
    assert examples, "no curated examples found; this test would be vacuous"

    checked = 0
    for path in examples:
        spec = json.loads(path.read_text(encoding="utf-8"))
        checked += _check_catalog_helper_ids(path.name, spec["dataflow"]["nodes"])
    assert checked, "no example resolves a dataset by id; expected several"


def test_the_scanner_finds_every_id_the_worked_examples_reference():
    """Agents are shown the "Used" dataflows of the base entry's ``examples.md`` as
    worked examples and copy them, so their ids follow the same rule as the
    curated examples'."""
    import json

    from utk_curio.backend.app.agents.application.turns import examples

    used = [entry for entry in examples.read_index() if entry.section == examples.USED]
    assert used, "the index lists no Used dataflow; this test would be vacuous"
    checked = 0
    for entry in used:
        spec = json.loads(entry.path.read_text(encoding="utf-8"))
        checked += _check_catalog_helper_ids(entry.target, spec["dataflow"]["nodes"])
    assert checked, "no worked example resolves a dataset by id; expected several"
