"""A dataset of several files tells an agent what reads each of them.

Chicago Loop Layers holds four files. Asked for its trees, agents wrote the
line Curio gave them, which loads all four as a tuple, then
``bundle["trees.parquet"]``, which no run takes: nothing they read named the
files. Beside that line they now read, for each file, what reads it from what
the line loads, and the call that loads one alone by its name. The four places
say the same: the row catalog.search answers with, which a Dataset Finder is
handed too, the dataflow block a run that writes code gets, and the datasets a
loader's builder is handed. A node's saved result of several parts is such a
dataset, whole a tuple, a list or a dict.

What an agent is told is run here by the loader the sandbox gives node code.
What a checkout without this lacks is read as a value, so each test fails there
at an assertion.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from utk_curio import shipped
from utk_curio.backend.app.agents.application import dataflow_block, source_grounding, tools
from utk_curio.backend.app.agents.application.turns import grounding
from utk_curio.backend.app.agents.domain import dataflow_block as block
from utk_curio.backend.app.datasets.domain.catalog_item import item_from_manifest
from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (  # noqa: F401 - project is a fixture
    DF,
    NB,
    _attach,
    _candidates_reply,
    _create_tail,
    _delegate_tail,
    _install,
    _rows_from_search_result,
    _run,
    _script,
    _the_change,
    project,
)

CHICAGO = "data.curio.chicago-loop-layers"
CROWN_HEIGHTS = "data.nyc.crown-heights-1550-bedford"
#: What is said of one file: what reads it, its name and its label.
FILE = re.compile(r"(bundle\[[^\]]+\]) (\S+) \((.+?)\)(?=; bundle\[|\. To load)")


def _shipped(dataset_id: str) -> dict:
    """The dataset *dataset_id* Curio ships, as the Data Catalog lists it."""
    root = shipped.path("datasets") / f"{dataset_id}@1"
    return {**item_from_manifest(load_dataset_manifest(root), root), "installed": True}


@pytest.fixture()
def saved(app, tmp_path, monkeypatch):
    """Saves a node's result of *count* tables, in a *container*, and gives its
    row of the Data Catalog with the tables."""
    import pandas as pd

    from utk_curio.backend.app.datasets.install.bundle import BundlePart, install_computed_bundle_for_node

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    def save(container: str, count: int = 2) -> tuple[dict, list]:
        tables, parts = [pd.DataFrame({"count": [n, n + 1]}) for n in range(count)], []
        for n, table in enumerate(tables):
            file = tmp_path / f"made-{n}.parquet"
            table.to_parquet(file)
            parts.append(BundlePart(
                index=n, artifact_id=f"made-{n}", kind="dataframe", format="parquet", label=f"Table {n}",
                source_path=file, key=f"ward {n}" if container == "dict" else None,
            ))
        result = install_computed_bundle_for_node(
            "1", parts, node_id="n1", parent_artifact_id="made", dataflow_id="flow-1", container=container)
        return {**item_from_manifest(result.manifest, result.dest, origin="computed"), "installed": True}, tables

    return save


def _told(item: dict) -> dict[str, tuple[str, str]]:
    """The line that loads *item*, and what is said of its files, in each place
    an agent reads the two."""
    [row] = tools._catalog_rows_of([item])
    [held] = dataflow_block.datasets_in([item])
    [listed] = [line for line in block.layout(datasets=[held]).splitlines() if item["id"] in line]
    ref = source_grounding.CatalogRef(item["id"], item["title"], item["format"], item["path"])
    handed = grounding._source_grounding_inputs(source_grounding.GroundingContext(catalog_ids={item["id"]: ref}))
    [dataset] = handed["catalogDatasets"]
    return {
        "the search's row": (row["loader"], row.get("files", "")),
        "the dataflow block": (held.loader, listed.partition(held.loader)[2].removeprefix(". ")),
        "a loader's builder": (dataset["use"], dataset.get("files", "")),
    }


def _ran(item: dict, code: str) -> dict:
    """The names *code* leaves, run with the loader the sandbox gives node code."""
    from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers

    names: dict = {}
    install_catalog_helpers(
        names, data_path={item["id"]: item["path"]}.__getitem__, formats={item["id"]: {"format": item["format"]}},
        collections=None, media_dir=None, models=None,
    )
    exec(code, names)  # noqa: S102 - the line an agent is given is what is tested
    return names


def _read_as_told(item: dict, container: str) -> list[tuple[str, str, object]]:
    """The name, the label and the value of each file of *item*, read as an
    agent is told to in every place: the line loads them all in a *container*,
    what is said to read a file reads it there, and ``part`` loads the same
    file alone."""
    told = _told(item)
    assert all(said for _line, said in told.values()), f"no file of it is named: {told}"
    assert len(set(told.values())) == 1, told
    line, said = told["the search's row"]
    held = _ran(item, line)
    assert type(held["bundle"]).__name__ == container and f"a {container} of these files" in said, said
    alone, files = re.search(r"curio_load_data\(.+\)$", said)[0], []
    for expression, name, label in FILE.findall(said):
        value = eval(expression, held)  # noqa: S307 - as above
        one = _ran(item, "one = " + re.sub(r'part="[^"]+"', f'part="{name}"', alone))["one"]
        assert one.equals(value), f"{name} loaded alone is not {expression}"
        files.append((name, label, value))
    assert len(files) == len(held["bundle"]), said
    return files


@pytest.mark.parametrize("dataset_id", [CHICAGO, CROWN_HEIGHTS])
def test_an_agent_is_told_what_reads_each_file_of_a_shipped_dataset(dataset_id):
    item = _shipped(dataset_id)
    files = json.loads(Path(item["path"]).read_text(encoding="utf-8"))["parts"]
    read = [(name, label) for name, label, _value in _read_as_told(item, "tuple")]
    assert read == [(Path(file["file"]).name, file["label"]) for file in files]


@pytest.mark.parametrize("container", ["tuple", "list", "dict"])
def test_an_agent_is_told_what_reads_each_part_of_a_saved_result(saved, container):
    item, tables = saved(container)
    read = _read_as_told(item, container)
    assert [label for _name, label, _value in read] == ["Table 0", "Table 1"]
    assert all(value.equals(table) for (_name, _label, value), table in zip(read, tables)), read


def test_a_dataset_of_many_files_names_the_first_ten_and_counts_the_rest(saved):
    item, _tables = saved("list", count=14)
    for place, (_line, said) in _told(item).items():
        assert len(set(re.findall(r"\d+_dataframe\.parquet", said))) == 10 and "4 more" in said, (place, said)


def test_the_files_of_one_dataset_push_no_other_out_of_the_block(saved):
    """Ten saved results of ten tables and ten tables of the user's: the block
    lists the twenty, then the files of as many results as it has room for, and
    says of how many it left them out."""
    result, _tables = saved("tuple", count=10)
    items = [{**result, "id": f"{result['id']}.{n}"} for n in range(10)] + [
        {"id": f"imported.wards-{n}", "title": f"Wards {n}", "format": "csv", "installed": True} for n in range(10)]
    text = block.layout(datasets=dataflow_block.datasets_in(items), tools=["catalog.search"])
    assert len(text) <= block.MAX_CHARS and [one["id"] for one in items if f"- {one['id']} (" not in text] == []
    told = text.count("bundle[9]")
    assert 0 < told < 10 and f"the files of {10 - told} datasets; catalog.search lists them" in text, text


def test_a_list_of_files_no_load_takes_names_none_and_fails_no_search(saved):
    item, _tables = saved("tuple")
    held = json.loads(Path(item["path"]).read_text(encoding="utf-8"))
    held["parts"][0]["index"] = None
    Path(item["path"]).write_text(json.dumps(held), encoding="utf-8")
    odd, chicago = tools._catalog_rows_of([item, _shipped(CHICAGO)])
    assert "files" not in odd and odd["loader"] == f'bundle = curio_load_data("{item["id"]}")', odd
    assert "trees.parquet" in chicago.get("files", ""), chicago


def test_the_gate_takes_the_names_of_the_files_of_a_dataset_the_code_loads():
    """Read from a list, as code that loads two of the files has them. A name
    the dataset does not hold is refused, and so is a file's of a dataset the
    code does not load."""
    item = _shipped(CHICAGO)
    ref = source_grounding.CatalogRef(item["id"], item["title"], item["format"], item["path"])
    ctx = source_grounding.GroundingContext(
        catalog_ids={item["id"]: ref}, catalog_paths={item["path"]: ref}, is_data_loading=True, code_engine="python")

    def refused(*names, load=f'curio_load_data("{CHICAGO}", part=name)') -> list[str]:
        code = f"names = {list(names)!r}\nreturn [{load} for name in names]"
        return source_grounding.check_grounding(code, "python", ctx).violations

    assert refused("trees.parquet", "cta_stations.geojson") == []
    [violation] = refused("trees.parquet", "parks.parquet")
    assert "'parks.parquet'" in violation, violation
    assert refused("trees.parquet", load="open(name)"), "a file of a dataset the code does not load is grounded"


def test_a_chat_that_loads_one_file_alone_as_its_row_says_lands_the_node(
    client, user_and_token, tmp_curio, project, monkeypatch,  # noqa: F811
):
    """The Node Builder searches, reads the row's files and loads the trees
    alone: the gate that holds a node to the Data Catalog takes it as that
    dataset, and the name of the file as no path of a disk."""
    _user, token = user_and_token
    _install(client, token, project, NB)
    att = _attach(client, token, project, NB)

    def _the_trees(calls):
        [row] = [row for row in _rows_from_search_result(calls[-1]) if row["id"] == CHICAGO]
        alone = re.search(r"curio_load_data\([^()]+\)$", row.get("files") or row["loader"])[0]
        return _create_tail("trees = " + re.sub(r'part="[^"]+"', 'part="trees.parquet"', alone) + "\nreturn trees")

    search = {"toolRequest": {"tool": "catalog.search", "params": {"q": "Loop Layers"}}}
    _script(monkeypatch, ["```curio.v1\n" + json.dumps(search) + "\n```", _the_trees, "Added."])
    card = _the_change(_run(client, token, project, att, "load the trees of the Chicago Loop"))
    assert f'curio_load_data("{CHICAGO}", part="trees.parquet")' in card["preview"], card["preview"]
    assert (card["source"]["kind"], card["source"]["refs"][0]["datasetId"]) == ("catalog", CHICAGO), card["source"]


def test_a_dataset_finder_told_of_the_files_still_answers_with_the_datasets_id(
    client, user_and_token, tmp_curio, project, monkeypatch,  # noqa: F811
):
    _user, token = user_and_token
    monkeypatch.setattr(tools, "_CATALOG_SEARCH_MAX_ROWS", 1000)
    _install(client, token, project, NB, DF)
    att = _attach(client, token, project, NB)
    calls = _script(monkeypatch, [
        _delegate_tail("dataset.discover", {"intent": "the trees of the Chicago Loop"}),
        _candidates_reply(external=[], catalog=[{"name": "Trees", "sourceType": "catalog", "datasetId": CHICAGO,
                                                 "fit": {"score": 95, "rationale": "its file trees.parquet"}}]),
        "Pick the source you want.",
    ])
    body = _run(client, token, project, att, "load the trees of the Chicago Loop")
    asked = calls[1][-1]["content"]
    rows = json.JSONDecoder().raw_decode(asked, asked.index("{"))[0]["catalog"]["rows"]
    [row] = [row for row in rows if row["id"] == CHICAGO]
    assert "trees.parquet (Trees (OpenStreetMap))" in row.get("files", ""), row
    [card] = [part for part in body["content"] if part["type"] == "datasetCandidates"]
    assert [candidate["datasetId"] for candidate in card["lanes"]["catalog"]] == [CHICAGO], card
