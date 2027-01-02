"""dev/133: an empty result is a verdict.

Every shape below is the shape ``upstream_schema.summarize`` actually produces,
and the two frames in the join case are the owner's own — `e72c7080` merged
``area_numbe ∈ {32, 41}`` (community-area numbers) against
``tract_id ∈ {17031010100, …}`` (census tracts), ran clean, and returned zero
rows.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.domain import result_shape as rs
from utk_curio.backend.tests._support.short_keys import CUT_FORMS

BOUNDARIES = {
    "kind": "geotable",
    "rowCount": 2,
    "columns": [{"name": "community", "dtype": "str"},
                {"name": "area_numbe", "dtype": "int"}],
    "sampleRows": [{"community": "Loop", "area_numbe": 32}],
}
POPULATION = {
    "kind": "table",
    "rowCount": 3,
    "columns": [{"name": "tract_id", "dtype": "str"},
                {"name": "population", "dtype": "int"}],
    "sampleRows": [{"tract_id": "17031010100", "population": 4521}],
}
JOINED_EMPTY = {"kind": "geotable", "rowCount": 0, "columns": [
    {"name": "community", "dtype": "str"}, {"name": "density", "dtype": "float"},
], "sampleRows": []}


def _three(row: dict) -> dict:
    """What is said of a table of three rows, each like *row*."""
    return {"kind": "table", "rowCount": 3, "columns": [{"name": name} for name in row], "sampleRows": [row] * 3}


class TestRowCountAndEmptiness:
    def test_a_table_with_no_rows_is_empty(self):
        assert rs.is_empty({"kind": "table", "rowCount": 0}) is True
        assert rs.is_empty({"kind": "table", "rowCount": 5}) is False

    def test_a_geotable_with_no_features_is_empty(self):
        assert rs.is_empty(JOINED_EMPTY) is True
        assert rs.is_empty(BOUNDARIES) is False

    def test_parts_are_empty_only_when_every_part_is(self):
        empty = {"kind": "parts", "parts": [{"kind": "table", "rowCount": 0},
                                            {"kind": "table", "rowCount": 0}]}
        partly = {"kind": "parts", "parts": [{"kind": "table", "rowCount": 0},
                                             {"kind": "table", "rowCount": 4}]}
        assert rs.is_empty(empty) is True
        assert rs.is_empty(partly) is False
        assert rs.row_count(partly) == 4

    def test_a_dict_of_tables_is_empty_when_all_it_holds_is_known_to_be(self):
        none, some = {"kind": "table", "rowCount": 0}, {"kind": "geotable", "rowCount": 4}
        for parts, left_out, empty in (
            ([none, none], 0, True), ([none, some], 0, False), ([none, {"kind": "raster"}], 0, False),
            ([none, none], 1, False),
        ):
            summary = {"kind": "dict", "parts": parts, **({"partsElided": left_out} if left_out else {})}
            assert rs.is_empty(summary) is empty, summary

    def test_an_uncountable_shape_is_never_empty(self):
        for summary in ({"kind": "dict"}, {"kind": "raster"}, {"kind": "value"},
                        {"kind": "table"}, {"kind": "parts", "parts": []}):
            assert rs.is_empty(summary) is False, summary

    def test_an_unknown_shape_is_never_empty(self):
        assert rs.is_empty(None) is False
        assert rs.is_empty({}) is False
        assert rs.row_count(None) is None


class TestWhetherTheInputsHadRows:
    def _rows(self, *summaries):
        return [{"goal": f"input {i}", "schema": s} for i, s in enumerate(summaries)]

    def test_all_inputs_with_rows_is_true(self):
        assert rs.inputs_had_rows(self._rows(BOUNDARIES, POPULATION)) is True

    def test_any_empty_input_is_false_and_the_node_is_not_blamed(self):
        empty = {"kind": "table", "rowCount": 0}
        assert rs.inputs_had_rows(self._rows(BOUNDARIES, empty)) is False

    def test_unknown_is_none_so_nothing_is_attributed(self):
        assert rs.inputs_had_rows(None) is None
        assert rs.inputs_had_rows([]) is None
        assert rs.inputs_had_rows([{"goal": "no schema"}]) is None
        assert rs.inputs_had_rows(self._rows({"kind": "dict"})) is None


class TestTheDiagnosis:
    def test_it_names_the_row_counts_the_columns_and_their_VALUES(self):
        rows = [
            {"goal": "Chicago Boundaries", "circle": 0, "schema": BOUNDARIES},
            {"goal": "Population Data", "circle": 1, "schema": POPULATION},
        ]
        text = rs.refusal_text(
            summary=JOINED_EMPTY, upstream_outputs=rows, output_data_type="geodataframe",
        )
        assert text.startswith("the code ran but produced an EMPTY result: 0 rows")
        assert "geodataframe" in text
        assert "input_0 'Chicago Boundaries'" in text and "2 rows" in text
        assert "input_1 'Population Data'" in text and "3 rows" in text
        # Gathered by a pool on one circle, each is an item of that circle's list.
        gathered = rs.refusal_text(
            summary=JOINED_EMPTY, output_data_type="geodataframe",
            upstream_outputs=[dict(row, circle=0, argIndex=i) for i, row in enumerate(rows)],
        )
        assert "input_0[0] 'Chicago Boundaries'" in gathered
        assert "input_0[1] 'Population Data'" in gathered
        # The VALUES are the point: the column names looked joinable.
        assert "area_numbe int e.g. 32" in text
        assert "tract_id str e.g. '17031010100'" in text
        # The cause class and the honest alternative.
        assert "A join, merge or filter matched nothing" in text
        assert "cannot be joined" in text

    def test_it_is_bounded_and_survives_missing_pieces(self):
        text = rs.refusal_text(
            summary=None,
            upstream_outputs=[{"goal": "x" * 200}, {"schema": {"kind": "table"}}],
        )
        assert len(text) <= 900
        assert "shape unknown" in text
        text_no_inputs = rs.refusal_text(summary=JOINED_EMPTY, upstream_outputs=None)
        assert "inputs were NOT empty" not in text_no_inputs
        assert "matched nothing" in text_no_inputs

    def test_many_columns_are_summarized_not_dumped(self):
        wide = {
            "kind": "table", "rowCount": 1,
            "columns": [{"name": f"c{i}", "dtype": "int"} for i in range(20)],
            "sampleRows": [{f"c{i}": i for i in range(20)}],
        }
        text = rs.refusal_text(
            summary=JOINED_EMPTY, upstream_outputs=[{"goal": "wide", "schema": wide}],
        )
        assert "12 more" in text  # 20 columns, 8 named


class TestNullColumnsAreEmptinessToo:
    """dev/137, dev/133's own F1 arriving as a live defect.

    The owner's `7a27b702`: a `how="left"` join on keys that cannot match kept
    two rows and filled every population column with null. The row count
    passed, the chart's field check passed (the column exists) and both plots
    were empty — a result can be non-empty and still contain nothing.
    """

    JOINED = {
        "kind": "geotable", "rowCount": 2,
        "columns": [{"name": "community", "dtype": "str"},
                    {"name": "area_numbe", "dtype": "int"},
                    {"name": "population", "dtype": "unknown"},
                    {"name": "median_income", "dtype": "unknown"}],
        "sampleRows": [
            {"community": "Loop", "area_numbe": 32, "population": None,
             "median_income": None},
            {"community": "Hyde Park", "area_numbe": 41, "population": None,
             "median_income": None},
        ],
    }
    BOUNDARIES_IN = [{"goal": "Chicago Boundaries", "circle": 0, "schema": BOUNDARIES}]

    def test_the_owners_join_is_reported_by_its_null_columns(self):
        assert rs.null_columns(self.JOINED) == ["population", "median_income"]
        assert rs.is_empty(self.JOINED) is False      # it HAS rows
        assert rs.row_count(self.JOINED) == 2

    def test_a_partially_null_column_is_data_not_a_defect(self):
        partly = dict(self.JOINED, sampleRows=[
            {"community": "Loop", "population": 4521},
            {"community": "Hyde Park", "population": None},
        ])
        assert rs.null_columns(partly) == []

    def test_a_column_that_ARRIVED_null_is_not_this_nodes_doing(self):
        upstream = [{"goal": "Population", "schema": {
            "kind": "table", "rowCount": 3,
            "columns": [{"name": "population", "dtype": "unknown"}],
            "sampleRows": [{"population": None}],
        }}]
        # `population` came in null; only `median_income` is this node's.
        assert rs.created_null_columns(self.JOINED, upstream) == ["median_income"]

    def test_a_column_whose_NAME_exists_upstream_but_HAD_values_is_this_nodes_doing(self):
        """The owner's actual case: the population TABLE has values (4521,
        3890), and the joined frame's `population` is all null — so "the name
        exists upstream" would have excluded exactly the defect."""
        upstream = [{"goal": "Population Data", "schema": {
            "kind": "table", "rowCount": 3,
            "columns": [{"name": "population", "dtype": "int"},
                        {"name": "median_income", "dtype": "int"}],
            "sampleRows": [{"population": 4521, "median_income": 61200}],
        }}]
        assert rs.created_null_columns(self.JOINED, upstream) == [
            "population", "median_income",
        ]

    def test_with_no_upstream_described_every_null_column_counts(self):
        # A loader that read nothing useful is the loader's problem.
        assert rs.created_null_columns(self.JOINED, None) == [
            "population", "median_income",
        ]

    def test_a_column_its_datasets_own_first_rows_hold_null_is_not_this_nodes_doing(self):
        """A loader reads a dataset that holds the column empty, as example
        01's Project Sidewalk labels hold ``description`` and ``camera_roll``:
        the dataset's own first rows (*sources*) hold it null, so the data
        made it null, not the code."""
        source = {"kind": "table", "rowCount": 3,
                  "columns": [{"name": "population"}, {"name": "median_income"}],
                  "sampleRows": [{"population": None, "median_income": 61200},
                                 {"population": None, "median_income": 48100}]}
        assert rs.created_null_columns(self.JOINED, None, sources=[source]) == ["median_income"]

    def test_a_column_its_dataset_fills_is_still_this_nodes_doing(self):
        source = {"kind": "table", "rowCount": 3,
                  "columns": [{"name": "population"}, {"name": "median_income"}],
                  "sampleRows": [{"population": 4521, "median_income": 61200}]}
        assert rs.created_null_columns(self.JOINED, None, sources=[source]) == [
            "population", "median_income",
        ]

    def test_a_column_its_dataset_does_not_have_is_this_nodes_doing(self):
        source = {"kind": "table", "rowCount": 3,
                  "columns": [{"name": "community"}],
                  "sampleRows": [{"community": "Loop"}]}
        assert rs.created_null_columns(self.JOINED, None, sources=[source]) == [
            "population", "median_income",
        ]

    def test_a_dataset_whose_first_rows_are_unread_excuses_nothing(self):
        unread = {"kind": "table", "columns": [{"name": "population"}], "sampleRows": []}
        assert rs.created_null_columns(self.JOINED, None, sources=[unread, None]) == [
            "population", "median_income",
        ]

    @pytest.mark.parametrize("code", [
        'return curio_load_data("data.a", part="trees.parquet")',
        'return curio_load_collection("photos.a")',
        'import geopandas as gpd\nreturn gpd.read_parquet("a.parquet", columns=["population", "median_income"])',
        'df = curio_load_data("data.a")\nblank = [c for c in ["population"] if df[c].isna().all()]\nreturn df.drop(columns=blank)',
        'df = curio_load_data("data.a")\ndf["community"] = df["community"].map(str)\nreturn df[df["area_numbe"] > 1]',
        'import os\nreturn curio_load_data(", ".join(["data.a"]), part=os.path.join("a", "b"))',
        'import duckdb\nreturn duckdb.sql("SELECT * FROM t").df()',
    ])
    def test_a_null_column_a_loaders_code_only_read_came_so_with_its_data(self, code):
        assert rs.created_null_columns(self.JOINED, None, code=code) == []

    @pytest.mark.parametrize("code, its_doing", [
        ('df = curio_load_data("data.a")\ndf["population"] = df["tract"].map({})\nreturn df', ["population"]),
        ('df = curio_load_data("data.a")\ndf.population = None\nreturn df', ["population"]),
        ('return curio_load_data("data.a").assign(median_income=None)', ["median_income"]),
        ('import pandas as pd\nreturn pd.DataFrame([{"community": "Loop", "population": None}])', ["population"]),
        ('import pandas as pd\nreturn pd.DataFrame(rows, columns=["community", "median_income"])', ["median_income"]),
        ('import pandas as pd\nreturn pd.read_csv("a.csv", names=["community", "population"])', ["population"]),
        ('df = curio_load_data("data.a")\ndf.loc[df["median_income"] == "x", "population"] = None\nreturn df', ["population"]),
    ])
    def test_a_null_column_a_loaders_code_writes_is_its_doing(self, code, its_doing):
        assert rs.created_null_columns(self.JOINED, None, code=code) == its_doing

    @pytest.mark.parametrize("code", [
        'return curio_load_data("data.a").merge(curio_load_data("data.b"), on="tract", how="left")',
        'import geopandas as gpd\nreturn gpd.sjoin(curio_load_data("data.a"), curio_load_data("data.b"), how="left")',
        'import duckdb\nreturn duckdb.sql("SELECT a.*, b.*\\nFROM a LEFT JOIN b USING (tract)").df()',
        'import pandas as pd\ndf = curio_load_data("data.a")\nreturn df.apply(pd.to_numeric, errors="coerce")',
        'df = curio_load_data("data.a")\nfor name in df.columns:\n    df[name] = None\nreturn df',
        'import pandas as pd\nreturn pd.DataFrame([{name: row.get(name) for name in wanted} for row in rows])',
        'df = curio_load_data("data.a")\nfor name in wanted:\n    df[f"{name}_rate"] = None\nreturn df',
        'df = curio_load_data("data.a")\ndf[name + "_rate"] = None\nreturn df',
        'df = curio_load_data("data.a")\ndf.loc[df["community"] == "Loop", name] = None\nreturn df',
        'df = curio_load_data("data.a")\ndf.insert(0, name, None)\nreturn df',
        'return curio_load_data("data.a").assign(**blank)',
        'import duckdb\nreturn duckdb.sql(f"SELECT {wanted} FROM a LEFT JOIN b USING (tract)").df()',
        'const rows = [];\nreturn rows;',
    ])
    def test_a_loaders_code_that_may_have_emptied_any_column_answers_for_each(self, code):
        """It brings tables together, rewrites a whole one, computes a
        column's name or is no Python: nothing says that its data came so."""
        assert rs.created_null_columns(self.JOINED, None, code=code) == ["population", "median_income"]

    def test_a_loaders_rows_that_are_null_in_every_column_hold_nothing(self):
        blank = {"kind": "table", "rowCount": 3, "columns": [{"name": "a"}, {"name": "b"}],
                 "sampleRows": [{"a": None, "b": None}] * 3}
        code = 'return curio_load_data("data.a")'
        assert rs.created_null_columns(blank, None, sources=[blank], code=code) == ["a", "b"]
        # The geometry of a geotable is data, whatever its other columns hold.
        shapes = dict(blank, kind="geotable", sampleRows=[{"a": None, "b": None, "geometry": "<Point>"}] * 3)
        assert rs.created_null_columns(shapes, None, code=code) == []

    @pytest.mark.parametrize("made, its_doing", [
        ({"sky_pct": 31.5, "overlay_url": "a.png", "segment_error": None}, []),
        ({"sky_pct": None, "overlay_url": None, "segment_error": "could not be read"}, ["sky_pct", "overlay_url"]),
        ({"mean": None}, ["mean"]),
    ], ids=["no-photo-failed", "every-photo-failed", "no-zone-reached"])
    def test_a_blank_column_a_function_made_is_right_when_most_it_made_hold_data(self, made, its_doing):
        code = "return segment_images(input_0, model, curio_derived_file)"
        photos = {"path": "a.jpg", "audio_url": None}
        assert rs.created_null_columns(_three({**photos, **made}), [{"schema": _three(photos)}], code=code) == its_doing

    def test_a_function_answers_by_its_own_columns_not_by_those_the_code_adds(self):
        """Zones no raster reached, which the code ranks and names beside."""
        tracts = {"tract": 1, "population": 10}
        code = 'zones = zonal_mean(input_0, input_1)\nzones["rank"] = 1\nzones["band"] = "low"\nreturn zones'
        zones = _three({**tracts, "mean": None, "rank": 1, "band": "low"})
        inputs = [{"schema": _three(tracts)}, {"schema": {"kind": "raster"}}]
        assert rs.created_null_columns(zones, inputs, code=code) == ["mean"]

    @pytest.mark.parametrize("above, its_doing", [(41.9, ["gps_lat"]), (None, [])], ids=["filled-above", "blank-above"])
    def test_rows_that_are_null_in_every_column_hold_nothing_below_a_table_too(self, above, its_doing):
        """A filter may keep rows that are blank in the one column it returns.
        The node is not blamed for what was so above it."""
        code = 'return input_0[input_0["kind"] == "video"][["gps_lat"]]'
        survey = [{"schema": _three({"kind": "image", "gps_lat": above})}]
        assert rs.created_null_columns(_three({"gps_lat": None}), survey, code=code) == its_doing

    @pytest.mark.parametrize("left_out, its_doing", [(0, ["rate"]), (1, [])], ids=["told-whole", "one-left-out"])
    def test_a_blank_column_of_a_table_left_out_is_not_laid_on_the_code(self, left_out, its_doing):
        """A dict of tables told in part may have brought it."""
        tables = [{"key": "areas", **_three({"tract": 1})}]
        above = [{"schema": {"kind": "dict", "parts": tables, **({"partsElided": left_out} if left_out else {})}}]
        result = _three({"tract": 1, "rate": None})
        assert rs.created_null_columns(result, above, code="return rated(input_0)") == its_doing

    @pytest.mark.parametrize("code, tables, its_doing", [
        ("return sample_video_frames(input_0, curio_derived_file)", 1, []),
        ('return input_0[input_0["kind"] == "video"]', 1, []),
        ("return matched(input_0, input_1)", 2, ["gps_lat"]),
    ], ids=["a-function", "a-filter", "two-tables"])
    def test_the_rows_a_step_kept_of_its_one_table_may_hold_a_column_blank(self, code, tables, its_doing):
        """The photos of a survey say where they were taken, and its one video
        does not. Two tables a function may have joined, and matched none."""
        survey = [{"schema": _three({"kind": "image", "gps_lat": 41.9})}] * tables
        frames = _three({"kind": "frame", "gps_lat": None, "t_s": 0.25})
        assert rs.created_null_columns(frames, survey, code=code) == its_doing

    @pytest.mark.parametrize("held", ["dataframe", "geodataframe", "dict"])
    def test_a_column_filled_from_its_fourth_row_on_is_not_blank(self, held):
        """A mean of four rows has none for the first three, which is all a
        summary shows of the five a preview reads. It was refused."""
        from utk_curio.backend.app.agents.domain import upstream_schema as us

        rows = {"day": [1, 2, 3, 4, 5], "mean": [None, None, None, 2.5, 3.5], "gaps": [None] * 5}
        frame = {"dataType": "dataframe", "data": rows, "totalRows": 365}
        points = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": [
            {"geometry": {"type": "Point"}, "properties": {name: values[at] for name, values in rows.items()}}
            for at in range(5)]}}
        summary = us.summarize({"dataframe": frame, "geodataframe": points,
                                "dict": {"dataType": "dict", "data": {"daily": frame}}}[held])
        code = 'daily = load()\ndaily["mean"] = daily["day"].rolling(4).mean()\ndaily["gaps"] = None\nreturn daily'
        assert rs.null_columns(summary) == ["gaps"]
        assert rs.created_null_columns(summary, None, code=code) == ["gaps"]

    def test_rows_blank_in_the_first_three_alone_hold_something(self):
        """A table lagged by three rows, which its code returns whole."""
        from utk_curio.backend.app.agents.domain import upstream_schema as us

        lagged = us.summarize({"dataType": "dataframe", "data": {"rain": [None, None, None, 1.0, 2.0]}})
        assert rs.created_null_columns(lagged, None, code='return curio_load_data("data.a")') == []

    def test_no_sample_rows_means_no_claim(self):
        assert rs.null_columns(dict(self.JOINED, sampleRows=[])) == []
        assert rs.null_columns({"kind": "table", "rowCount": 5}) == []
        assert rs.null_columns(None) == []

    def test_parts_are_walked(self):
        merged = {"kind": "parts", "parts": [self.JOINED]}
        assert "population" in rs.null_columns(merged)

    def test_the_refusal_names_the_columns_the_rows_and_the_prohibition(self):
        text = rs.null_refusal_text(
            columns=["population", "median_income"], summary=self.JOINED,
            upstream_outputs=self.BOUNDARIES_IN,
        )
        assert "produced 2 rows" in text
        assert "every sampled value of population, median_income is NULL" in text
        assert "area_numbe int e.g. 32" in text          # what the input HAS
        assert 'how="left"' in text
        assert "say so in one line and return no code" in text
        assert len(text) <= 900


class TestTheAbsentOutputRefusal:
    """dev/138: quoting the node's own conclusion is what makes it land."""

    OWNERS = ("# These IDs do not match in type or scale.\n"
              "# A join is not possible with the provided columns.\n\nreturn None")

    def test_the_last_substantive_comment_is_the_conclusion(self):
        assert rs.declared_conclusion(self.OWNERS) == (
            "A join is not possible with the provided columns."
        )
        # Short markers ("# fix", "# TODO") are not conclusions.
        assert rs.declared_conclusion("# ok\nreturn None") == ""
        assert rs.declared_conclusion("return None") == ""
        assert rs.declared_conclusion(None) == ""

    def test_the_refusal_quotes_it_and_names_the_decline(self):
        text = rs.absent_output_refusal(
            code=self.OWNERS, output_data_type="null",
            upstream_outputs=[{"goal": "Boundaries", "schema": BOUNDARIES}],
        )
        assert text.startswith("the code ran and returned NO output")
        assert "'null'" in text
        assert "A join is not possible with the provided columns." in text
        assert "with no code at all" in text
        assert "What you were given:" in text
        assert len(text) <= 900

    def test_without_a_conclusion_it_still_names_the_decline(self):
        text = rs.absent_output_refusal(code="return None")
        assert "say so in one line with no code" in text


class TestARefusalKeptToItsBound:
    @pytest.mark.parametrize("form", CUT_FORMS)
    def test_an_empty_render_refusal_holds_no_key(self, form):
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, at_the_cut, holds_a_part
        from utk_curio.common import redaction

        at = rs.empty_render_refusal(message="MARK", cause="no-input-rows").index("MARK")
        message = at_the_cut(form, 1500, rs._DETAIL_CHARS - at)
        text = rs.empty_render_refusal(message=message, cause="no-input-rows")
        assert text and len(text) <= rs._DETAIL_CHARS
        assert not redaction.holds(text, [PLAIN_SHORT]), text[-40:]
        assert not holds_a_part(text, LONG), text[-40:]
