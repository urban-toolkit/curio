"""dev/133: the loop's empty-result round, and the owner's join.

`e72c7080` is the shape: two frames whose key sets are disjoint by
construction, a merge that runs clean, and a dataflow built on nothing. The
loop must call that a failed round, tell the child what the inputs actually
hold, and write nothing when no round can produce rows.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.application.solve import rounds as services_mod
from utk_curio.backend.tests.test_agents.test_verified_rounds import CA, KEY, _Exec, _rounds

REPO = Path(__file__).resolve().parents[4]
#: Example 01, whose loader reads Project Sidewalk's labels whole.
EXAMPLE_01 = REPO / "docs" / "examples" / "01-vega-lite-chained-transforms.json"
LABELS = "data.projectsidewalk.chicago-labels"
LABELS_FILE = REPO / "datasets" / f"{LABELS}@1" / "data" / "chicago-labels.parquet"

BOUNDARIES = {
    "kind": "geotable", "rowCount": 2,
    "columns": [{"name": "community", "dtype": "str"},
                {"name": "area_numbe", "dtype": "int"}],
    "sampleRows": [{"community": "Loop", "area_numbe": 32}],
}
POPULATION = {
    "kind": "table", "rowCount": 3,
    "columns": [{"name": "tract_id", "dtype": "str"},
                {"name": "population", "dtype": "int"}],
    "sampleRows": [{"tract_id": "17031010100", "population": 4521}],
}
UPSTREAMS = [
    {"goal": "Chicago Boundaries", "circle": 0, "outputDataType": "geodataframe",
     "schema": BOUNDARIES},
    {"goal": "Population Data", "circle": 1, "outputDataType": "dataframe",
     "schema": POPULATION},
]

#: The owner's join, verbatim in shape: the keys cannot match.
BAD_JOIN = ("joined = input_0.merge(input_1, left_on='area_numbe', "
            "right_on='tract_id')\nreturn joined")
#: A join on values of the same kind.
GOOD_JOIN = ("joined = input_0.merge(input_1, left_on='community', "
             "right_on='community')\nreturn joined")


def _summaries(empty_markers=("area_numbe", )):
    """Describe an artifact as EMPTY when the code that produced it joined on
    the mismatched key — the sandbox stores one artifact per call, so the fake
    keys off the call order the loop makes."""
    produced: list = []

    class _Exec2(_Exec):
        def __call__(self, endpoint, payload):
            code = payload["code"]
            produced.append(any(m in code for m in empty_markers))
            return {"stdout": [], "stderr": "",
                    "output": {"path": f"art-{len(produced)}", "dataType": "geodataframe"}}

    def _summary(artifact_id: str):
        index = int(str(artifact_id).rsplit("-", 1)[-1]) - 1
        was_empty = produced[index] if 0 <= index < len(produced) else False
        return {
            "kind": "geotable",
            "rowCount": 0 if was_empty else 2,
            "columns": [{"name": "community", "dtype": "str"}],
            "sampleRows": [] if was_empty else [{"community": "Loop"}],
        }

    return _Exec2(), _summary


class TestAnEmptyResultIsAFailedRound:
    def _node(self, content=""):
        return {"id": "n1", "type": CA, "goal": "Join density to geo", "content": content}

    def test_the_owners_join_fails_the_round_and_the_diagnosis_reaches_the_child(
        self, app, tmp_curio
    ):
        exec_fn, summary_fn = _summaries()
        events, outcome, inputs = _rounds(
            app, self._node(), replies=[BAD_JOIN, GOOD_JOIN], exec_fn=exec_fn,
            result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        kinds = [a["kind"] for a in outcome["attempts"]]
        assert kinds[0] == "empty-result"
        assert outcome["verdict"] == "pass"        # the second join produced rows
        assert outcome["candidate"] == GOOD_JOIN
        # The child was told what the inputs hold, with their VALUES.
        error = inputs[1]["validationError"]
        assert "EMPTY result" in error
        assert "area_numbe int e.g. 32" in error
        assert "tract_id str e.g. '17031010100'" in error
        assert inputs[1]["previousAttempt"].startswith("joined = input_0.merge")

    def test_when_no_round_produces_rows_nothing_is_written(self, app, tmp_curio):
        exec_fn, summary_fn = _summaries()
        events, outcome, inputs = _rounds(
            app, self._node(),
            # Every candidate joins on the mismatched key (the suite pins the
            # attempt ceiling to three).
            replies=[BAD_JOIN, BAD_JOIN.replace("joined", "j2"),
                     BAD_JOIN.replace("joined", "j3")],
            exec_fn=exec_fn, result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["verdict"] == "fail"
        assert {a["kind"] for a in outcome["attempts"]} == {"empty-result"}
        assert outcome["candidate"] != ""  # the last candidate is reported…
        assert all(a["verdict"] == "fail" for a in outcome["attempts"])  # …never as a pass

    def test_a_result_with_rows_costs_no_extra_round(self, app, tmp_curio):
        exec_fn, summary_fn = _summaries()
        events, outcome, inputs = _rounds(
            app, self._node(), replies=[GOOD_JOIN], exec_fn=exec_fn,
            result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 1
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"]

    def test_an_empty_INPUT_never_blames_this_node(self, app, tmp_curio):
        exec_fn, summary_fn = _summaries()
        upstreams = [
            dict(UPSTREAMS[0], schema={**BOUNDARIES, "rowCount": 0, "sampleRows": []}),
            UPSTREAMS[1],
        ]
        events, outcome, inputs = _rounds(
            app, self._node(), replies=[BAD_JOIN], exec_fn=exec_fn,
            result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": upstreams},
        )
        # Nothing this node could do would produce rows: dev/118 reports the
        # upstream, and this node is not corrected for someone else's failure.
        assert outcome["verdict"] == "pass"
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"]

    def test_an_undescribable_artifact_leaves_the_verdict_alone(self, app, tmp_curio):
        exec_fn, _ = _summaries()
        events, outcome, inputs = _rounds(
            app, self._node(), replies=[BAD_JOIN], exec_fn=exec_fn,
            result_summary_fn=lambda artifact_id: None,   # no preview, no claim
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["verdict"] == "pass"

    def test_without_a_summary_reader_the_loop_is_exactly_as_before(self, app, tmp_curio):
        exec_fn, _ = _summaries()
        events, outcome, inputs = _rounds(
            app, self._node(), replies=[BAD_JOIN], exec_fn=exec_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["verdict"] == "pass"

    def test_the_check_is_carried_forward_as_the_error_not_as_code_to_ignore(
        self, app, tmp_curio
    ):
        """dev/131's carry-forward and dev/133's verdict compose: an empty
        result IS about the code, so a later pass starts from it."""
        carry = services_mod._carry_forward_error({
            "attempts": [{"verdict": "fail", "kind": "empty-result",
                          "detail": "the code ran but produced an EMPTY result — 0 rows",
                          "code": BAD_JOIN}],
        })
        assert carry is not None
        assert carry["kind"] == "empty-result"
        assert carry["code"] == BAD_JOIN


class TestAJoinThatProducedNullsIsEmptyToo:
    """dev/137: the owner's `7a27b702`, end to end in the loop.

    Its transformation node said out loud what it did — *"The current datasets
    have mismatched keys… To allow the dataflow to proceed and be tested, we
    perform a join… this will likely result in an empty GDF"* — and used
    ``how="left"``, so two rows of nulls passed dev/133's row count and both
    plots below were empty.
    """

    LEFT_JOIN = ("joined = input_0.merge(input_1, left_on='area_numbe', "
                 "right_on='tract_id', how='left')\nreturn joined")
    REAL_JOIN = ("joined = input_0.merge(input_1, left_on='community', "
                 "right_on='community')\nreturn joined")

    def _summaries(self):
        """A fake sandbox + describer: the left join yields rows of NULLS, the
        real one yields rows with values."""
        produced: list = []

        class _Exec2(_Exec):
            def __call__(self, endpoint, payload):
                produced.append("how='left'" in payload["code"])
                return {"stdout": [], "stderr": "",
                        "output": {"path": f"art-{len(produced)}", "dataType": "geodataframe"}}

        def _summary(artifact_id: str):
            index = int(str(artifact_id).rsplit("-", 1)[-1]) - 1
            nulls = produced[index] if 0 <= index < len(produced) else False
            return {
                "kind": "geotable", "rowCount": 2,
                "columns": [{"name": "community", "dtype": "str"},
                            {"name": "population", "dtype": "unknown" if nulls else "int"}],
                "sampleRows": [
                    {"community": "Loop", "population": None if nulls else 4521},
                    {"community": "Hyde Park", "population": None if nulls else 3890},
                ],
            }

        return _Exec2(), _summary

    def test_rows_of_nulls_fail_the_round_and_name_the_columns(self, app, tmp_curio):
        exec_fn, summary_fn = self._summaries()
        events, outcome, inputs = _rounds(
            app, {"id": "n1", "type": CA, "goal": "Join density", "content": ""},
            replies=[self.LEFT_JOIN, self.REAL_JOIN], exec_fn=exec_fn,
            result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["attempts"][0]["kind"] == "empty-result"
        error = inputs[1]["validationError"]
        assert "every sampled value of population is NULL" in error
        assert 'how="left"' in error
        assert "say so in one line and return no code" in error
        # The real join has values, so it passes and is written.
        assert outcome["verdict"] == "pass"
        assert outcome["candidate"] == self.REAL_JOIN

    def test_a_column_that_arrived_null_is_not_this_nodes_fault(self, app, tmp_curio):
        exec_fn, summary_fn = self._summaries()
        upstream_nulls = [
            UPSTREAMS[0],
            {"goal": "Population Data", "circle": 1, "schema": {
                "kind": "table", "rowCount": 3,
                "columns": [{"name": "population", "dtype": "unknown"}],
                "sampleRows": [{"population": None}],
            }},
        ]
        events, outcome, inputs = _rounds(
            app, {"id": "n1", "type": CA, "goal": "Join density", "content": ""},
            replies=[self.LEFT_JOIN], exec_fn=exec_fn, result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": upstream_nulls},
        )
        # `population` came in null: dev/133's attribution rule says the blame
        # is upstream, so this node is not corrected for it.
        assert outcome["verdict"] == "pass"
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"]


class TestReturnNoneIsNotAnOutput:
    """dev/138: the owner's `edd71e67`, verbatim.

    Its Python node was a correct diagnosis followed by `return None` — and the
    sandbox typed the artifact "null", which read as success in the journal, in
    the consumer type check and (honestly) in the shape check. The round passed
    and everything below the node was empty.
    """

    OWNERS_NODE = """import pandas as pd
import geopandas as gpd

# Access inputs by circle based on inputContract
gdf_boundaries = input_0
df_population = input_1

# These IDs do not match in type or scale (area_numbe is small int, tract_id is long census id).
# A join is not possible with the provided columns.

return None"""
    REAL = "joined = input_0.merge(input_1, on='community')\nreturn joined"

    def _exec_typing_none(self):
        produced: list = []

        class _Exec2(_Exec):
            def __call__(self, endpoint, payload):
                none = "return None" in payload["code"]
                produced.append(none)
                return {"stdout": [], "stderr": "",
                        "output": {"path": f"art-{len(produced)}",
                                   "dataType": "null" if none else "geodataframe"}}

        def _summary(artifact_id: str):
            return {"kind": "geotable", "rowCount": 2,
                    "columns": [{"name": "community", "dtype": "str"},
                                {"name": "population", "dtype": "int"}],
                    "sampleRows": [{"community": "Loop", "population": 4521}]}

        return _Exec2(), _summary

    def test_it_fails_the_round_and_quotes_the_nodes_own_conclusion(self, app, tmp_curio):
        exec_fn, summary_fn = self._exec_typing_none()
        events, outcome, inputs = _rounds(
            app, {"id": "n1", "type": CA, "goal": "Join density", "content": ""},
            replies=[self.OWNERS_NODE, self.REAL], exec_fn=exec_fn,
            result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["attempts"][0]["kind"] == "empty-result"
        error = inputs[1]["validationError"]
        assert "returned NO output" in error
        assert "'null'" in error
        # Its own words, quoted back — the correction is not news to it.
        assert "A join is not possible with the provided columns." in error
        # And the path that exists is named.
        assert "return that sentence as your whole answer, with no code at all" in error
        # The real join passes and is written.
        assert outcome["verdict"] == "pass"
        assert outcome["candidate"] == self.REAL

    def test_without_a_comment_the_refusal_still_names_the_decline(self, app, tmp_curio):
        exec_fn, summary_fn = self._exec_typing_none()
        events, outcome, inputs = _rounds(
            app, {"id": "n1", "type": CA, "goal": "Join density", "content": ""},
            replies=["return None", self.REAL], exec_fn=exec_fn,
            result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        error = inputs[1]["validationError"]
        assert "say so in one line with no code" in error
        assert "What you were given:" in error

    def test_a_real_output_is_untouched(self, app, tmp_curio):
        exec_fn, summary_fn = self._exec_typing_none()
        events, outcome, inputs = _rounds(
            app, {"id": "n1", "type": CA, "goal": "Join density", "content": ""},
            replies=[self.REAL], exec_fn=exec_fn, result_summary_fn=summary_fn,
            extra_inputs={"upstreamOutputs": UPSTREAMS},
        )
        assert outcome["verdict"] == "pass" and outcome["rounds"] == 1
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"]


def _example_01_loader() -> str:
    """Example 01's loader, as the example holds it: every column of the labels."""
    spec = json.loads(EXAMPLE_01.read_text(encoding="utf-8"))
    return next(
        node["content"] for node in spec["dataflow"]["nodes"]
        if f'curio_data_path("{LABELS}")' in str(node.get("content") or "")
    )


def _first_rows_of(path: Path, count: int = 5) -> list[dict]:
    """The first *count* rows of the Parquet file at *path*, as the loader's
    output holds them: the rows the sandbox's preview of its output shows."""
    import pyarrow.parquet as pq

    return next(pq.ParquetFile(path).iter_batches(batch_size=count)).to_pylist()


def _described(rows: list[dict]) -> dict:
    """What a Solve reads of a loader's output that holds *rows* as a
    GeoDataFrame: the sandbox's GeoJSON preview of it, described by
    ``upstream_schema.summarize`` as the batch's preview reader does."""
    from utk_curio.backend.app.agents.domain import upstream_schema

    features = [
        {"type": "Feature", "properties": {name: value for name, value in row.items() if name != "geometry"},
         "geometry": {"type": "Point", "coordinates": [-87.6, 41.9]}}
        for row in rows
    ]
    return upstream_schema.summarize(
        {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": features}}
    )


def _grounding_with(dataset_id: str, fmt: str) -> dict:
    """A grounding base whose Data Catalog holds the dataset *dataset_id*,
    read as *fmt*, in the dataflow, so a round's code may read it."""
    from utk_curio.backend.app.agents.application import source_grounding

    ref = source_grounding.CatalogRef(dataset_id=dataset_id, title="Labels", format=fmt, path="", installed=True)
    return {"keys": KEY, "catalog_paths": {}, "catalog_ids": {dataset_id: ref}, "texts": [], "verified": {},
            "secrets": {}, "models": {}, "package_modules": {}}


def _a_loader_round(app, code: str, *, dataset_id: str, path: Path, fmt: str, output: dict):
    """One round of a node that holds *code*, which reads the dataset
    *dataset_id* stored at *path*, run as Solve this node runs it from the
    node's own code, its output described as *output*."""
    return _rounds(
        app, {"id": "n1", "type": CA, "goal": "load the labels", "content": code},
        replies=[], exec_fn=_Exec(), start_from_current=True,
        dataset_paths_fn=lambda codes, formats: {dataset_id: str(path)},
        grounding_base=_grounding_with(dataset_id, fmt),
        result_summary_fn=lambda artifact_id: output,
    )


class TestADatasetsOwnEmptyColumnsAreNotItsLoadersDoing:
    """Step 5.17 of the agent chat plan, from #1668's review: dev/137's check
    refused a loader for an all-null column of its output whenever no input
    was described, so a loader was blamed for the columns its dataset holds
    empty. Example 01's own loader returns every column of Project Sidewalk's
    labels, whose ``description`` and ``camera_roll`` are empty in the rows a
    Solve samples, and since #1668 a builder that repeats a refused loader
    leaves the plan below it unbuilt. A column the data holds null in its own
    first rows is not the code's doing; one the code empties still is."""

    def test_example_01s_loader_passes_on_its_datasets_own_empty_columns(self, app, tmp_curio):
        loader = _example_01_loader()
        rows = _first_rows_of(LABELS_FILE)
        # The premise: the dataset itself holds both columns empty there.
        assert all(row["description"] is None and row["camera_roll"] is None for row in rows), rows
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id=LABELS, path=LABELS_FILE, fmt="parquet", output=_described(rows),
        )
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]
        assert outcome["verdict"] == "pass" and outcome["candidate"] == loader

    def test_a_loader_that_empties_a_column_its_dataset_fills_is_refused_for_that_column_alone(
        self, app, tmp_curio
    ):
        loader = _example_01_loader().replace("return gdf", "gdf['severity'] = None\n\nreturn gdf")
        rows = [dict(row, severity=None) for row in _first_rows_of(LABELS_FILE)]
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id=LABELS, path=LABELS_FILE, fmt="parquet", output=_described(rows),
        )
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of severity is NULL" in first["detail"], first["detail"]

    def test_a_column_a_loader_adds_empty_is_still_refused(self, app, tmp_curio):
        """A guard, which passes on main: the dataset has no such column, so
        the code made it null."""
        loader = _example_01_loader().replace("return gdf", "gdf['population'] = None\n\nreturn gdf")
        rows = [dict(row, population=None) for row in _first_rows_of(LABELS_FILE)]
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id=LABELS, path=LABELS_FILE, fmt="parquet", output=_described(rows),
        )
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "population" in first["detail"], first["detail"]

    def test_the_empty_cells_of_a_csv_dataset_are_its_own(self, app, tmp_curio, tmp_path):
        """A CSV dataset whose ``notes`` are empty or ``NA`` in its first rows,
        which pandas reads as missing, as the loader reads them."""
        data = tmp_path / "notes.csv"
        data.write_text("name,notes,count\nLoop,,1\nPilsen,,2\nHyde Park,NA,3\nBridgeport,open late,4\n",
                        encoding="utf-8")
        loader = 'import pandas as pd\nreturn pd.read_csv(curio_data_path("imported.xnotes"))'
        output = {
            "kind": "table", "rowCount": 4,
            "columns": [{"name": "name", "dtype": "str"}, {"name": "notes", "dtype": "unknown"},
                        {"name": "count", "dtype": "int"}],
            "sampleRows": [{"name": "Loop", "notes": None, "count": 1}, {"name": "Pilsen", "notes": None, "count": 2},
                           {"name": "Hyde Park", "notes": None, "count": 3}],
        }
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id="imported.xnotes", path=data, fmt="csv", output=output,
        )
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]
        assert outcome["verdict"] == "pass"

    def test_a_column_its_dataset_fills_from_its_fourth_row_on_is_not_its_own(self, app, tmp_curio, tmp_path):
        """The dataset's rows are read as far as the loader's result is: three
        of them excused a column the code blanked."""
        from utk_curio.backend.app.agents.domain import upstream_schema

        data = tmp_path / "notes.csv"
        data.write_text("name,notes,count\nLoop,,1\nPilsen,,2\nHyde Park,,3\nBridgeport,open late,4\n", encoding="utf-8")
        loader = ('import pandas as pd\nshops = pd.read_csv(curio_data_path("imported.xnotes"))\n'
                  'shops["notes"] = None\nreturn shops')
        output = upstream_schema.summarize({"dataType": "dataframe", "data": {
            "name": ["Loop", "Pilsen", "Hyde Park", "Bridgeport"], "notes": [None] * 4, "count": [1, 2, 3, 4]}})
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id="imported.xnotes", path=data, fmt="csv", output=output,
        )
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of notes is NULL" in first["detail"], first["detail"]

    def test_a_column_its_dataset_holds_empty_is_its_own_whatever_its_name(
        self, app, tmp_curio, tmp_path, monkeypatch,
    ):
        """The dataset's first rows are read as a Solve reads the loader's
        result: a column the data holds empty is the data's, though its name
        holds a saved key of whoever asked."""
        from utk_curio.backend.app.agents.application.solve.batch import SolveBatch
        from utk_curio.backend.app.execution import runner
        from utk_curio.backend.app.users.connection_keys import default_store
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT

        default_store().put(KEY, "pin", "api.example.org", PLAIN_SHORT)
        data = tmp_path / "keyed.csv"
        data.write_text(f"name,{PLAIN_SHORT},count\nLoop,,1\nPilsen,,2\nHyde Park,,3\n", encoding="utf-8")
        loader = 'import pandas as pd\nreturn pd.read_csv(curio_data_path("imported.xkeyed"))'
        monkeypatch.setattr(runner, "load_artifact_preview", lambda artifact_id, *args, **kwargs: {
            "dataType": "dataframe",
            "data": {"name": ["Loop", "Pilsen", "Hyde Park"], PLAIN_SHORT: [None, None, None], "count": [1, 2, 3]},
        })
        batch = object.__new__(SolveBatch)
        batch.schema_cache, batch.solve_ground, batch.user_key, batch.acting_user = {}, {"keys": KEY}, KEY, None
        batch.project_id = "p-loader"
        with app.test_request_context():
            output = batch.schema_of_artifact("art-loader")
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id="imported.xkeyed", path=data, fmt="csv", output=output,
        )
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]
        assert outcome["verdict"] == "pass"


#: The Chicago Loop's layers, four files in one dataset, its trees among them.
LOOP = "data.curio.chicago-loop-layers"
LOOP_FILES = REPO / "datasets" / f"{LOOP}@1" / "data"


class TestABlankColumnALoaderOnlyReadCameWithItsData:
    """Solve refused the loader of the Chicago Loop's trees ten times: their
    ``genus``, ``species`` and ``leaf_type`` are empty in the source, which is
    one file of several, whose first rows no check reads. A loader answers for
    the columns its code writes, or may have emptied, and for rows that hold
    nothing at all."""

    def _trees(self) -> list[dict]:
        rows = _first_rows_of(LOOP_FILES / "trees.parquet")
        # The premise: the source itself holds the three empty there.
        assert all(row[name] is None for row in rows for name in ("genus", "species", "leaf_type")), rows
        assert all(row["osm_id"] for row in rows), rows
        return rows

    def _round(self, app, code: str, rows: list[dict]):
        return _a_loader_round(
            app, code, dataset_id=LOOP, path=LOOP_FILES / "bundle.json", fmt="bundle", output=_described(rows),
        )

    def test_the_chicago_loops_trees_pass(self, app, tmp_curio):
        loader = f'trees = curio_load_data("{LOOP}", part="trees.parquet")\n\nreturn trees'
        events, outcome, inputs = self._round(app, loader, self._trees())
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]
        assert outcome["verdict"] == "pass" and outcome["candidate"] == loader

    def test_a_column_the_loader_itself_leaves_empty_is_refused_alone(self, app, tmp_curio):
        loader = (f'trees = curio_load_data("{LOOP}", part="trees.parquet")\n'
                  'trees["height"] = None\n\nreturn trees')
        events, outcome, inputs = self._round(app, loader, [dict(row, height=None) for row in self._trees()])
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of height is NULL" in first["detail"], first["detail"]

    def test_a_loaders_left_join_that_matched_nothing_is_refused(self, app, tmp_curio):
        loader = (f'tracts = curio_load_data("{LOOP}", part="tracts.geojson")\n'
                  f'trees = curio_load_data("{LOOP}", part="trees.parquet").drop(columns="geometry")\n'
                  'return tracts.merge(trees, left_on="FIPS", right_on="osm_id", how="left")')
        joined = [
            {"FIPS": f"1703108390{n}", "osm_id": None, "genus": None, "species": None, "leaf_type": None}
            for n in range(3)
        ]
        events, outcome, inputs = self._round(app, loader, joined)
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of osm_id, genus, species, leaf_type is NULL" in first["detail"], first["detail"]

    def test_rows_that_are_empty_in_every_column_are_refused_whatever_their_source_holds(
        self, app, tmp_curio, tmp_path,
    ):
        data = tmp_path / "blank.csv"
        data.write_text("name,count\n,\n,\n,\nLoop,1\n", encoding="utf-8")
        loader = 'import pandas as pd\nreturn pd.read_csv(curio_data_path("imported.xblank"))'
        output = {
            "kind": "table", "rowCount": 4,
            "columns": [{"name": "name", "dtype": "unknown"}, {"name": "count", "dtype": "unknown"}],
            "sampleRows": [{"name": None, "count": None}] * 3,
        }
        events, outcome, inputs = _a_loader_round(
            app, loader, dataset_id="imported.xblank", path=data, fmt="csv", output=output,
        )
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of name, count is NULL" in first["detail"], first["detail"]


class TestABlankColumnOfTheNodesInputIsNotItsDoingInSolveThisNode:
    """Solve this node hands its rounds no rows of the node's inputs, so each
    column that arrived empty counted against the node. Its own run made the
    inputs, which say what they hold."""

    LOADER = {"id": "up", "type": CA, "goal": "load the trees", "content": "return load_the_trees()"}

    def _solve_this_node(self, app, code: str, *, species_above, made: dict | None = None):
        """One round of a node below a loader, from the code it holds; the
        loader's output holds *species_above* in every row, the node's none,
        and the columns it *made*."""
        node = {"id": "n1", "type": CA, "goal": "trees of the Loop", "content": code}
        spec = {"dataflow": {
            "nodes": [dict(self.LOADER), node], "name": "wf", "task": "trees",
            "edges": [{"id": "e1", "source": "up", "target": "n1", "sourceHandle": "out", "targetHandle": "in"}],
        }}

        class _Exec2(_Exec):
            def __call__(self, endpoint, payload):
                self.calls.append(payload)
                above = "load_the_trees" in payload["code"]
                return {"stdout": [], "stderr": "",
                        "output": {"path": "art-up" if above else "art-n1", "dataType": "dataframe"}}

        def _summary(artifact_id: str):
            held = {"species": species_above} if artifact_id == "art-up" else {"species": None, **(made or {})}
            return {"kind": "table", "rowCount": 2, "columns": [{"name": name} for name in ("osm_id", *held)],
                    "sampleRows": [{"osm_id": 1, **held}, {"osm_id": 2, **held}]}

        return _rounds(
            app, node, replies=[], exec_fn=_Exec2(), start_from_current=True, spec=spec, result_summary_fn=_summary,
        )

    def test_a_column_that_arrived_blank_passes(self, app, tmp_curio):
        code = "return input_0[input_0.osm_id > 0]"
        events, outcome, inputs = self._solve_this_node(app, code, species_above=None)
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]
        assert outcome["verdict"] == "pass" and outcome["candidate"] == code

    def test_a_packages_own_code_passes_on_the_error_column_of_photos_that_did_not_fail(self, app, tmp_curio):
        """Image Segmentation's, which a whole build wrote ten times over and
        never kept: refused for its blank ``segment_error``."""
        code = "return segment_images(input_0, curio_derived_file)"
        made = {"sky_pct": 31.5, "overlay_url": "a.png", "segment_error": None}
        events, outcome, inputs = self._solve_this_node(app, code, species_above=None, made=made)
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]

    def test_a_left_join_that_blanks_a_column_its_input_fills_is_refused(self, app, tmp_curio):
        code = 'return input_0[["osm_id"]].merge(input_0, left_on="osm_id", right_on="species", how="left")'
        events, outcome, inputs = self._solve_this_node(app, code, species_above="Acer rubrum")
        first = outcome["attempts"][0]
        assert first["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of species is NULL" in first["detail"], first["detail"]


    def test_an_input_that_arrived_with_no_rows_is_not_its_doing(self, app, tmp_curio):
        """Its own run made that input, which a Solve's rows say of the nodes
        it ran: a filter of no rows was refused, try after try."""
        node = {"id": "n1", "type": CA, "goal": "the oaks", "content": "return input_0[input_0.osm_id > 0]"}
        spec = {"dataflow": {
            "nodes": [dict(self.LOADER), node], "name": "wf", "task": "trees",
            "edges": [{"id": "e1", "source": "up", "target": "n1", "sourceHandle": "out", "targetHandle": "in"}],
        }}
        none = {"kind": "table", "rowCount": 0, "columns": [{"name": "osm_id", "dtype": "unknown"}], "sampleRows": []}
        events, outcome, inputs = _rounds(
            app, node, replies=[], exec_fn=_Exec(), start_from_current=True, spec=spec,
            result_summary_fn=lambda _artifact: none,
        )
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]


#: A step's tables and, below it, one that joins them, by what its code does.
JOINS = {
    "matched none": ('return input_0.merge(input_0, left_on="area", right_on="tract")', {"area": [], "density": []},
                     "EMPTY result"),
    "left blank": ('return input_0.merge(input_0, left_on="area", right_on="tract", how="left")',
                   {"area": [32, 41], "density": [None, None]}, "every sampled value of density is NULL"),
}
MATCHED = 'return input_0.merge(input_0, on="area")'
JOIN_PLAN = {"goal": "compare densities", "nodes": [
    {"ref": "areas", "nodeType": CA, "title": "Areas", "intent": "the areas with their densities"},
    {"ref": "joined", "nodeType": CA, "title": "Joined", "intent": "set each area beside its density"},
], "edges": [{"from": "areas", "to": "joined"}]}


@pytest.mark.parametrize("way", ["solve", "build", "node"])
@pytest.mark.parametrize("join", list(JOINS))
def test_every_way_to_fill_a_node_refuses_what_holds_nothing(
    client, user_and_token, tmp_curio, monkeypatch, way, join,
):
    """A Solve, a row's Solve, which Build & validate runs for each row, and
    Solve this node. Build & validate called such a join built, as it handed
    its rounds no reader of what they made."""
    from utk_curio.backend.app.execution import runner
    from utk_curio.backend.tests.test_agents.test_solve_loads_autark_data import _Flow

    code, held, said = JOINS[join]
    made = {"art-areas": {"area": [32, 41], "density": [1.5, 2.5]}, "art-none": held}
    asked_for = set()

    def run(_endpoint, payload):
        return {"stdout": [], "stderr": "", "output": {
            "path": "art-none" if "tract" in payload["code"] else "art-areas", "dataType": "dataframe"}}

    def first_rows(artifact, **how):
        asked_for.add(how.get("account"))
        return {"dataType": "dataframe", "data": made[artifact]}

    monkeypatch.setattr(runner, "load_artifact_preview", first_rows)
    user, token = user_and_token
    flow = _Flow(client, user, token, monkeypatch, plan=JOIN_PLAN, sandbox=run,
                 documents={"Areas": "return areas()", "Joined": [code, MATCHED]})
    assert flow.fill(way, "Areas")["verdict"] == "pass"

    filled = flow.fill(way, "Joined")

    assert [(a["verdict"], a["kind"]) for a in filled["attempts"]] == [
        ("fail", "empty-result"), ("pass", "executed")], filled
    told = [frame for frame in flow.asked if '"intent": "Joined: ' in frame][1]
    assert said in told and "area int e.g. 32" in told, "the next try is told neither why nor what it joined"
    assert flow.held("Joined") == MATCHED
    assert asked_for == {flow.key}, "an output is read for the account whose run made it"


class TestABlankColumnOfAnInputTooLargeToDescribe:
    """What an Autark node loads is one list of layers, more than a preview
    holds, so nothing says what a layer's columns held. Of an OpenStreetMap
    layer most are blank in its first rows: code that hands them on emptied
    none, and code that brings two tables together may have."""

    CITY = json.dumps({"data": [{
        "type": "osm", "outputTableName": "table_osm", "pbfFileUrl": "docs/examples/data/lower_mnt.osm.pbf",
        "queryArea": {"bbox": [-74.0125, 40.7032, -74.005, 40.7085]}, "autoLoadLayers": {"layers": ["roads"]},
    }]})
    HANDS_ON = 'streets = curio_layer(input_0, "table_osm_roads")\nreturn streets[["osm_id", "name"]]'
    JOINS = HANDS_ON.replace("return streets", "return input_1.merge(streets, on='osm_id', how='left')")

    def _round(self, app, code: str, *, handed: bool):
        """One round of a node below such a load, its inputs' rows *handed*
        to the loop, as a Solve of a plan does, or read by it, as Solve this
        node leaves it to."""
        node = {"id": "n1", "type": CA, "goal": "name the streets", "content": code}
        spec = {"dataflow": {
            "nodes": [{"id": "up", "type": "curio.builtin/autk-grammar", "goal": "the city", "content": self.CITY}, node],
            "name": "wf", "task": "streets",
            "edges": [{"id": "e1", "source": "up", "target": "n1", "sourceHandle": "out", "targetHandle": "in"}],
        }}
        result = {"kind": "table", "rowCount": 3, "columns": [{"name": "osm_id"}, {"name": "name"}],
                  "sampleRows": [{"osm_id": n, "name": None} for n in range(3)]}

        class _Exec2(_Exec):
            def __call__(self, endpoint, payload):
                above = endpoint == "/execJs"  # the load, which the page's compiler writes
                return {"stdout": [], "stderr": "", "output": {
                    "path": "art-up" if above else "art-n1", "dataType": "list" if above else "dataframe"}}

        rows = [{"upstreamNodeId": "up", "goal": "the city", "circle": 0, "outputDataType": "list"}]
        return _rounds(
            app, node, replies=[], exec_fn=_Exec2(), start_from_current=True, spec=spec,
            result_summary_fn=lambda artifact: result if artifact == "art-n1" else None,
            **({"extra_inputs": {"upstreamOutputs": rows}} if handed else {}),
        )[1]

    @pytest.mark.parametrize("handed", [True, False])
    def test_code_that_hands_a_layer_on_passes(self, app, tmp_curio, handed):
        outcome = self._round(app, self.HANDS_ON, handed=handed)
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"], outcome["attempts"]

    @pytest.mark.parametrize("handed", [True, False])
    def test_a_left_join_that_matched_nothing_is_refused(self, app, tmp_curio, handed):
        outcome = self._round(app, self.JOINS, handed=handed)
        assert outcome["attempts"][0]["kind"] == "empty-result", outcome["attempts"]
        assert "every sampled value of name is NULL" in outcome["attempts"][0]["detail"]

    def test_beside_a_table_each_column_is_asked_of_what_may_have_held_it(self):
        """Of the load's columns the code answers; of the table's, which its
        summary says it held values under, the node does, as it did."""
        from utk_curio.backend.app.agents.domain import result_shape

        table = {"kind": "table", "rowCount": 3, "columns": [{"name": "osm_id"}, {"name": "score"}],
                 "sampleRows": [{"osm_id": 1, "score": 0.5}]}
        result = {"kind": "geotable", "rowCount": 3, "columns": [{"name": n} for n in ("osm_id", "name", "score")],
                  "sampleRows": [{"osm_id": 1, "name": None, "score": None}]}
        code = 'return scored(curio_layer(input_0, "table_osm_roads"), input_1)'
        rows = [{"schema": None}, {"schema": table}]
        assert result_shape.created_null_columns(result, rows, code=code) == ["score"]

    @pytest.mark.parametrize("schema, says", [
        (None, False), ({"kind": "list"}, False), ({"kind": "parts", "parts": [{"kind": "dict"}]}, False),
        ({"kind": "raster"}, True), ({"kind": "int"}, True), (BOUNDARIES, True),
        ({"kind": "parts", "parts": [BOUNDARIES]}, True), ({"kind": "list", "texts": ["a"], "count": 1}, True),
    ])
    def test_an_input_that_has_no_columns_says_so(self, schema, says):
        """A raster brings none, so the means a zonal node leaves blank are
        its own doing, as before."""
        from utk_curio.backend.app.agents.domain import result_shape

        assert result_shape.says_its_columns(schema) is says
