"""dev/114 (DEC-072) — the one source-grounding gate: a local path is grounded
only by the user or the Data Catalog, a URL only by the runtime's probe, inline
data only when the user typed the values it adds or asked for synthetic data,
and values a call makes up only when the user asked for synthetic data;
everything else is refused with the correction named. Pure: no Flask, no
network, no store."""

from __future__ import annotations

import logging

import pytest

from utk_curio.backend.app.agents.application import source_grounding as sg
from utk_curio.backend.tests._support.url_readings import dialed, misread_as

ISSUE_298 = 'import pandas as pd\ndf = pd.read_csv("bras_ibge_data.csv")\nreturn df'
CATALOG_PATH = "/curio/users/4242/datasets/census-acs@1/census_acs.parquet"
#: The data-sources skill's evaluation case 3: a person asking for made-up data.
MAKE_UP_ROOFS = ("I don't have the real numbers yet. Make up about 50 fake green roofs with a zip code "
                 "and a vegetated area so I can try the chart.")
#: What models wrote for it (Haiku 5.5 and gemma4, 11-04): labeled roofs drawn from a seeded generator.
MADE_UP_ROOFS = (
    "import numpy as np\nimport pandas as pd\n\n"
    "# Made-up data: 50 fake green roofs, not real permits.\n"
    "rng = np.random.default_rng(42)\n"
    'zips = ["60601", "60602", "60606", "60607", "60611", "60614"]\n'
    "roofs = pd.DataFrame({\n"
    '    "zip_code": rng.choice(zips, size=50),\n'
    '    "vegetated_sqft": rng.uniform(500, 20000, size=50).round(0),\n'
    "})\n"
    "return roofs"
)


def _ctx(**kw) -> sg.GroundingContext:
    return sg.GroundingContext(**kw)


class TestScanner:
    def test_bare_filename_and_fstring_url_prefix(self):
        code = ISSUE_298 + '\nu = f"https://api.census.gov/data/{year}/acs/acs5"'
        refs = sg.scan_sources(code, "python")
        kinds = {(r.kind, r.literal, r.partial) for r in refs}
        assert ("path", "bras_ibge_data.csv", False) in kinds
        assert ("url", "https://api.census.gov/data/", True) in kinds
        # node content is a function body: the top-level return parsed fine
        assert next(r for r in refs if r.kind == "path").line == 2

    def test_fstring_constant_children_are_not_double_scanned(self):
        refs = sg.scan_sources('u = f"https://x.org/{a}/b.json"', "python")
        assert len(refs) == 1 and refs[0].partial is True

    def test_non_source_strings_are_ignored(self):
        code = 'cols = ["population", "area_km2"]\nfmt = "%Y-%m-%d"\nmod = "utils/helpers.py"\nreturn cols'
        assert sg.scan_sources(code, "python") == []

    def test_syntax_error_falls_back_to_regex(self):
        code = 'df = pd.read_csv("x.csv"\nreturn df'  # unclosed paren
        refs = sg.scan_sources(code, "python")
        assert [(r.kind, r.literal) for r in refs] == [("path", "x.csv")]

    def test_non_python_engine_uses_regex(self):
        refs = sg.scan_sources("const d = await fetch('https://a.gov/data.json');", "javascript")
        assert [(r.kind, r.literal) for r in refs] == [("url", "https://a.gov/data.json")]

    def test_twice_the_strings_of_a_text_take_twice_the_reading(self, monkeypatch):
        """The scan of a text looks for the key or the keyword each string is
        the value of right before the string alone, however long the text."""
        read: list[int] = []

        class Counted:
            def __init__(self, pattern):
                self.pattern = pattern

            def search(self, text, start, end):
                read.append(end - start)
                return self.pattern.search(text, start, end)

        for name in ("_SCHEMA_KEY_RE", "_PART_KEYWORD_RE"):
            monkeypatch.setattr(sg, name, Counted(getattr(sg, name)))

        def reading(strings: int) -> int:
            read.clear()
            assert len(sg.scan_sources('row("a.csv");\n' * strings, "javascript")) == 1
            assert len(read) == 2 * strings
            return sum(read)

        assert reading(2000) < 3 * reading(1000)

    def test_extension_table_and_rooted_paths(self):
        assert sg.classify_literal("bras_geosampa_boundary.shp") == "path"
        assert sg.classify_literal("data/tracts.geojson") == "path"
        assert sg.classify_literal("./out/result.dat") == "path"
        assert sg.classify_literal("C:\\data\\f.shp") == "path"
        assert sg.classify_literal("a/b/c.bin") == "path"
        assert sg.classify_literal("hello world") is None
        assert sg.classify_literal("utils/helpers.py") is None
        assert sg.classify_literal("HTTPS://Data.Gov/x") == "url"

    def test_bounded_and_deduplicated(self):
        code = "\n".join(f'a{i} = "f{i % 3}.csv"' for i in range(100))
        refs = sg.scan_sources(code, "python")
        assert len(refs) == 3


class TestComposedRequests:
    """dev/115 field fix: the request the loader MAKES, composed from literal
    url + params, so the correction probes what the server actually saw."""

    CENSUS = ('import requests\nurl = "https://api.census.gov/data/2022/acs/acs5"\n'
              'params = {"get": "NAME,B19013_001E", "for": "tract:*", "in": "state:17 place:16085"}\n'
              'response = requests.get(url, params=params)\nreturn response.json()')

    def test_url_and_params_through_names_compose_the_real_request(self):
        assert sg.composed_requests(self.CENSUS) == [
            "https://api.census.gov/data/2022/acs/acs5?get=NAME%2CB19013_001E&for=tract%3A%2A&in=state%3A17+place%3A16085"
        ]

    def test_inline_literals_query_suffix_and_session_get(self):
        code = ('s = requests.Session()\n'
                'r = s.get("https://x.org/api?fmt=json", params={"q": 1, "flag": True})\n'
                'r2 = requests.request("GET", "https://y.org/v1", params={"a": "b"})')
        assert sg.composed_requests(code) == [
            "https://x.org/api?fmt=json&q=1&flag=True",
            "https://y.org/v1?a=b",
        ]

    def test_dynamic_pieces_are_never_composed(self):
        dynamic = ('key = os.environ["K"]\nurl = "https://x.org/api"\n'
                   'r = requests.get(url, params={"key": key})\n'          # computed value
                   'r2 = requests.get(f"https://x.org/{v}", params={"a": 1})\n'  # dynamic url
                   'r3 = requests.get("https://x.org/plain")\n'            # no params: nothing to compose
                   'r4 = requests.get("not a url", params={"a": 1})')
        assert sg.composed_requests(dynamic) == []
        assert sg.composed_requests("") == [] and sg.composed_requests("def (") == []

    def test_a_secret_call_in_the_params_is_composed_as_a_placeholder(self):
        # dev/116 live fix: round 2 of the Census run put the saved key in the
        # params as a name bound to curio_secret("census") — composable, as a
        # placeholder the keyed probe swaps the value into.
        via_name = ('url = "https://api.census.gov/data/2022/acs/acs5"\n'
                    'api_key = curio_secret("census")\n'
                    'params = {"get": "NAME", "in": "state:17", "key": api_key}\n'
                    'r = requests.get(url, params=params)')
        direct = 'r = requests.get("https://x.org/v1", params={"q": 1, "token": curio_secret("noaa")})'
        assert sg.composed_requests(via_name) == [
            "https://api.census.gov/data/2022/acs/acs5?get=NAME&in=state%3A17&key=%3Ccurio_secret%3Acensus%3E"
        ]
        assert sg.composed_requests(direct) == ["https://x.org/v1?q=1&token=%3Ccurio_secret%3Anoaa%3E"]
        # A value bound to something else stays non-composable.
        assert sg.composed_requests('k = os.environ["K"]\nr = requests.get("https://x.org/v1", params={"key": k})') == []

    def test_split_and_display_of_placeholder_params(self):
        composed = "https://api.census.gov/data/2022/acs/acs5?get=NAME&in=state%3A17&key=%3Ccurio_secret%3Acensus%3E"
        bare, secrets = sg.split_secret_params(composed)
        assert bare == "https://api.census.gov/data/2022/acs/acs5?get=NAME&in=state%3A17"
        assert secrets == {"key": "census"}
        assert sg.split_secret_params("https://x.org/v1?q=1") == ("https://x.org/v1?q=1", {})
        assert sg.display_composed_url(composed) == (
            'https://api.census.gov/data/2022/acs/acs5?get=NAME&in=state%3A17&key=curio_secret("census")'
        )

    def test_bounded_and_deduplicated(self):
        code = "\n".join(f'r{i} = requests.get("https://x.org/{i % 2}", params={{"a": 1}})' for i in range(10))
        assert sg.composed_requests(code) == ["https://x.org/0?a=1", "https://x.org/1?a=1"]
        many = "\n".join(f'r{i} = requests.get("https://x.org/{i}", params={{"a": 1}})' for i in range(10))
        assert len(sg.composed_requests(many)) == sg.MAX_COMPOSED_REQUESTS


class TestCatalogIdForm:
    """main's loader recipe emits the portable ``curio_data_path("<id>")``
    call (resolved by the sandbox at run time) — grounded by dataset id."""

    def test_known_id_is_grounded_and_unknown_refused(self):
        ctx = _ctx(is_data_loading=True, catalog_ids={"imported.x1@1": sg.CatalogRef("imported.x1@1", "Tracts", "csv", "")})
        ok = sg.check_grounding('dataset_path = curio_data_path("imported.x1@1")\ndf = pd.read_csv(dataset_path)\nreturn df', "python", ctx)
        assert ok.ok and ok.source["kind"] == "catalog"
        assert ok.source["refs"][0]["value"] == 'curio_data_path("imported.x1@1")'
        assert ok.source["refs"][0]["datasetId"] == "imported.x1@1"
        bad = sg.check_grounding("dataset_path = curio_data_path('imported.ghost@1')\nreturn dataset_path", "python", ctx)
        assert not bad.ok and "not a dataset in this project's Data Catalog" in bad.violations[0]

    def test_id_is_not_double_counted_and_regex_fallback_matches(self):
        refs = sg.scan_sources('p = curio_data_path("computed.n1@1")', "python")
        assert [(r.kind, r.literal) for r in refs] == [("catalog-id", "computed.n1@1")]
        broken = 'p = curio_data_path("computed.n1@1")\nreturn (p'  # syntax error → regex
        assert [(r.kind, r.literal) for r in sg.scan_sources(broken, "python")] == [("catalog-id", "computed.n1@1")]

    def test_a_collection_is_grounded_by_its_dataset_id(self):
        """``curio_load_collection("<id>")`` names a Data Catalog dataset the same
        way: a known id is grounded, an unknown one refused by its own call."""
        ctx = _ctx(is_data_loading=True, catalog_ids={
            "data.curio.storage-noise": sg.CatalogRef("data.curio.storage-noise", "Noise", "collection", ""),
        })
        ok = sg.check_grounding('collection = curio_load_collection("data.curio.storage-noise")\nreturn collection', "python", ctx)
        assert ok.ok and ok.source["kind"] == "catalog"
        assert ok.source["refs"][0]["value"] == 'curio_load_collection("data.curio.storage-noise")'
        assert ok.source["refs"][0]["datasetId"] == "data.curio.storage-noise"
        bad = sg.check_grounding('collection = curio_load_collection("data.ghost")\nreturn collection', "python", ctx)
        assert not bad.ok and bad.violations[0].startswith("curio_load_collection('data.ghost')")
        broken = 'c = curio_load_collection("data.curio.storage-noise")\nreturn (c'  # syntax error, regex
        assert [(r.kind, r.literal) for r in sg.scan_sources(broken, "python")] == [
            ("catalog-id", "data.curio.storage-noise")
        ]

    def test_the_tiles_of_a_photo_are_grounded_by_the_dataset_the_photo_is(self):
        """``curio_load_tiles`` takes the photo ``curio_load_collection("<id>")``
        loads, and that id is the code's one reference, in both scanners: a
        tile's id names no file, and the degrees of a box are no data."""
        photo = 'curio_load_collection("data.x.photo")'
        ctx = _ctx(is_data_loading=True, catalog_ids={
            "data.x.photo": sg.CatalogRef("data.x.photo", "Photo", "collection", ""),
        })
        for code in (
            f"rows = curio_load_tiles({photo}, bounds=(-87.63, 41.88, -87.62, 41.885))\nreturn rows",
            f'rows = curio_load_tiles({photo}, tiles=["16/16816/24357", "16/16817/24357"], zoom=16)\nreturn rows',
            f'photo = {photo}\npicked = ["16/16816/24357"]\nrows = curio_load_tiles(photo, picked)\nreturn rows',
            f'rows = curio_load_tiles({photo}, tiles=["16/16816/24357"])\nreturn (rows',  # syntax error, regex
        ):
            refs = [(r.kind, r.literal) for r in sg.scan_sources(code, "python")]
            assert refs == [("catalog-id", "data.x.photo")], code
            verdict = sg.check_grounding(code, "python", ctx)
            assert verdict.ok and verdict.source["refs"][0]["datasetId"] == "data.x.photo", (code, verdict.violations)
        of_an_input = 'rows = curio_load_tiles(input_0, tiles=["16/16816/24357"], zoom=16)\nreturn rows'
        assert sg.scan_sources(of_an_input, "python") == []
        assert sg.check_grounding(of_an_input, "python", _ctx()).ok

    def test_a_bundle_part_is_a_file_of_the_dataset_not_a_path(self):
        """``curio_load_data("<id>", part="<file>")`` names a file inside the
        catalog dataset, by name or as an f-string: only the id is a
        reference, in both scanners, and the code is grounded by it."""
        codes = (
            'rain = curio_load_data("data.x.weather", part="RAIN.nc")\nreturn rain',
            'rain = curio_load_data("data.x.weather", part=f"{var}.nc")\nreturn rain',
            "rain = curio_load_data('data.x.weather', bounds=(0, 0, 1, 1), part='data/RAIN.nc')\nreturn rain",
            'rain = curio_load_data("data.x.weather", part="RAIN.nc")\nreturn (rain',  # syntax error, regex
            'rain = curio_load_data("data.x.weather", part=f"{var}.nc")\nreturn (rain',  # syntax error, regex
        )
        for code in codes:
            refs = [(r.kind, r.literal) for r in sg.scan_sources(code, "python")]
            assert refs == [("catalog-id", "data.x.weather")], code
        ctx = _ctx(is_data_loading=True, catalog_ids={
            "data.x.weather": sg.CatalogRef("data.x.weather", "Weather", "bundle", ""),
        })
        verdict = sg.check_grounding(codes[0], "python", ctx)
        assert verdict.ok and verdict.source["kind"] == "catalog", verdict.violations

    def test_a_part_keyword_outside_curio_load_data_is_still_a_path(self):
        for code in (
            'df = read_part(part="/data/x.csv")\nreturn df',
            'df = read_part(part="/data/x.csv")\nreturn (df',  # syntax error, regex
            'w = curio_load_data("data.x.weather", bounds=box(part="/data/x.csv"))\nreturn w',
            'w = curio_load_data("data.x.weather")\ndf = read_part(part="/data/x.csv")\nreturn (df',
            'w = curio_load_data("data.x.weather", bounds=box(part="/data/x.csv"))\nreturn (w',
        ):
            refs = [(r.kind, r.literal) for r in sg.scan_sources(code, "python")]
            assert ("path", "/data/x.csv") in refs, code


class TestOutputFiles:
    """``curio_output_file("<name>")`` names a file the node writes and
    returns (``sandbox/util/collections.py``), not a source it reads: the name
    passed to it, literal or f-string, is skipped in both scanners, and every
    other literal that names a data file is still a path."""

    # The Make Heights node of BRINGING-MODELS.md, step 3.
    MAKE_HEIGHTS = (
        "import numpy as np\n"
        "import rasterio\n"
        "from rasterio.transform import from_origin\n"
        'heights = np.zeros((64, 64), dtype="float32")\n'
        "heights[8:20, 8:20] = 30\n"
        'path = curio_output_file("heights.tif")\n'
        "with rasterio.open(\n"
        '    path, "w", driver="GTiff", width=64, height=64, count=1, dtype="float32",\n'
        '    crs="EPSG:3857", transform=from_origin(-9757000, 5143000, 10, 10), nodata=float("nan"),\n'
        ") as out:\n"
        "    out.write(heights, 1)\n"
        "return rasterio.open(path)"
    )

    def test_a_name_passed_to_curio_output_file_is_not_a_source(self):
        codes = (
            self.MAKE_HEIGHTS,
            "path = curio_output_file('heights.tif')\nreturn rasterio.open(path)",
            'path = curio_output_file(f"heights-{year}.tif")\nreturn rasterio.open(path)',
            self.MAKE_HEIGHTS + "\nreturn (path",  # syntax error, regex
            "path = curio_output_file('heights.tif')\nreturn (path",  # syntax error, regex
            'path = curio_output_file(f"heights-{year}.tif")\nreturn (path',  # syntax error, regex
        )
        for code in codes:
            verdict = sg.check_grounding(code, "python", _ctx())
            assert verdict.ok, (code, verdict.violations)
            assert verdict.source is None, code
            assert sg.scan_sources(code, "python") == [], code
        # Nor does the name ground a data-loading node: it is not a source.
        loading = sg.check_grounding(self.MAKE_HEIGHTS, "python", _ctx(is_data_loading=True))
        assert not loading.ok and "no grounded source" in loading.violations[0], loading.violations

    def test_the_name_a_data_export_writes_is_not_a_source(self):
        """``curio_export(input_0, "trees.csv")`` writes the file its name
        names (a Data Export node's code): its name, by position or as
        ``name=``, is skipped in both scanners as ``curio_output_file``'s is,
        and so is its ``part=``, which names a part of its input, not a file."""
        for code in (
            'return curio_export(input_0, "trees.csv")',
            "return curio_export(input_0, name='trees.geojson')",
            'return curio_export(input_0, "streets.pmtiles")',
            'return curio_export(input_0, "streets.pmtiles")\nx = (1',  # syntax error, regex
            'return curio_export(input_0, f"trees-{year}.csv")',
            'return curio_export(input_0, "trees.csv")\nx = (1',  # syntax error, regex
            "return curio_export(input_0, name='trees.geojson')\nx = (1",  # syntax error, regex
            'return curio_export(input_0, "layers", part="trees.geojson")',
            'return curio_export(input_0, "layers", part="trees.geojson")\nx = (1',  # syntax error, regex
            "return curio_export(input_0, [!! file_name !!], part='trees.geojson')",  # chips, regex
        ):
            verdict = sg.check_grounding(code, "python", _ctx())
            assert verdict.ok, (code, verdict.violations)
            assert sg.scan_sources(code, "python") == [], code
        # A file the export's code reads is still read.
        for code in (
            'return curio_export(pd.read_csv("names.csv"), "trees.csv")',
            'df = pd.read_csv("names.csv")\nreturn curio_export(df, "trees.csv")\nx = (1',
            'return curio_export(gpd.read_file("old.pmtiles"), "streets.pmtiles")',
        ):
            verdict = sg.check_grounding(code, "python", _ctx())
            assert not verdict.ok, code
            assert "Curio cannot see" in verdict.violations[0], (code, verdict.violations)

    def test_a_data_file_literal_outside_the_call_is_still_a_path(self):
        for code in (
            'path = "heights.tif"\nreturn rasterio.open(path)',
            'path = "heights.tif"\nreturn (path',  # syntax error, regex
            # The written name, read back by its bare name, is a read.
            'path = curio_output_file("heights.tif")\nsrc = rasterio.open("heights.tif")\nreturn src',
            'path = curio_output_file("heights.tif")\nsrc = rasterio.open("heights.tif")\nreturn (src',
            # Only the name is skipped, not a file read to make it.
            'path = curio_output_file(open("names.csv").read())\nreturn path',
            'path = curio_output_file(open("names.csv").read())\nreturn (path',
        ):
            verdict = sg.check_grounding(code, "python", _ctx())
            assert not verdict.ok, code
            assert "Curio cannot see" in verdict.violations[0], (code, verdict.violations)


class TestRequestedDatasets:
    """#411: a Data Catalog dataset the user named by its id, or confirmed for
    the node, is the one the node loads. Code that loads only other catalog
    datasets is refused, and the refusal names both."""

    ASKED = "data.x.footprints"
    OTHER = "data.x.footprints-2022"
    BOUNDARY = "data.x.boundary"

    def _refs(self) -> dict:
        return {
            i: sg.CatalogRef(i, i, "csv", f"/curio/users/4242/datasets/{i}@1/data/{i}.csv")
            for i in (self.ASKED, self.OTHER, self.BOUNDARY)
        }

    def test_an_id_is_named_by_its_whole_token(self):
        refs = self._refs()
        assert sg.named_dataset_ids(["load data.x.footprints please"], refs) == {self.ASKED}
        # A version suffix, a code span and a full stop still name it.
        assert sg.named_dataset_ids(["use `data.x.footprints@1`."], refs) == {self.ASKED}
        # An id that begins a longer id is not named by it.
        assert sg.named_dataset_ids(["load data.x.footprints-2022"], refs) == {self.OTHER}
        assert sg.named_dataset_ids(["the building footprints", None], refs) == set()

    def test_confirmed_catalog_picks_are_requested(self):
        confirmed = {"note": "Load ONLY these.", "picks": [
            {"lane": "catalog", "datasetId": self.BOUNDARY, "name": "Boundary"},
            {"lane": "external", "url": "https://example.org/areas.geojson", "name": "Areas"},
        ]}
        assert sg.confirmed_dataset_ids(confirmed) == {self.BOUNDARY}
        assert sg.confirmed_dataset_ids(None) == set()

    def test_another_catalog_dataset_is_refused_by_id_and_by_path(self):
        refs = self._refs()
        ctx = _ctx(
            is_data_loading=True, catalog_ids=refs,
            catalog_paths={ref.path: ref for ref in refs.values()},
            requested_dataset_ids={self.ASKED},
        )
        by_id = sg.check_grounding(f'p = curio_data_path("{self.OTHER}")\nreturn pd.read_csv(p)', "python", ctx)
        assert not by_id.ok
        assert f"'{self.ASKED}'" in by_id.violations[0] and f"'{self.OTHER}'" in by_id.violations[0]
        path = refs[self.OTHER].path
        by_path = sg.check_grounding(f'df = pd.read_csv("{path}")\nreturn df', "python", ctx)
        assert not by_path.ok and f"'{self.ASKED}'" in by_path.violations[0]
        # A path the user typed is theirs to load.
        typed = _ctx(
            is_data_loading=True, catalog_paths={path: refs[self.OTHER]}, user_paths={path},
            requested_dataset_ids={self.ASKED},
        )
        assert sg.check_grounding(f'df = pd.read_csv("{path}")\nreturn df', "python", typed).ok

    def test_the_requested_dataset_may_be_read_beside_another(self):
        ctx = _ctx(is_data_loading=True, catalog_ids=self._refs(), requested_dataset_ids={self.ASKED})
        code = (f'df = pd.read_csv(curio_data_path("{self.ASKED}"))\n'
                f'edge = pd.read_csv(curio_data_path("{self.BOUNDARY}"))\nreturn df')
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok, verdict.violations
        assert {ref["datasetId"] for ref in verdict.source["refs"]} == {self.ASKED, self.BOUNDARY}

    def test_with_nothing_requested_any_catalog_dataset_is_grounded(self):
        ctx = _ctx(is_data_loading=True, catalog_ids=self._refs())
        assert sg.check_grounding(f'p = curio_data_path("{self.OTHER}")\nreturn p', "python", ctx).ok

    def test_only_the_message_and_the_nodes_own_goal_are_requests(self):
        """An id in an earlier turn, the dataflow's task or another node's goal
        restricts nothing: those texts are in ``texts``, not in the request."""
        from utk_curio.backend.app.agents.application.turns import grounding

        base = {"catalog_paths": {}, "catalog_ids": self._refs(), "verified": {}, "secrets": {},
                "texts": [f"compare {self.BOUNDARY} with the footprints"]}
        node_type = "curio.builtin/data-loading"
        solve = grounding._grounding_context(
            "4242", "p-1", {}, node_type=node_type, base=base, request_texts=(f"load {self.ASKED}",),
        )
        assert solve.requested_dataset_ids == {self.ASKED}
        chat = grounding._grounding_context("4242", "p-1", {"message": f"use {self.OTHER}"}, node_type=node_type, base=base)
        assert chat.requested_dataset_ids == {self.OTHER}
        assert grounding._grounding_context("4242", "p-1", {}, node_type=node_type, base=base).requested_dataset_ids == set()

    def test_a_follow_up_that_names_no_dataset_keeps_the_previous_messages(self):
        """#867: "go ahead" names no dataset, so the ones the user's previous
        message named are requested. A message that names one is held to it."""
        from utk_curio.backend.app.agents.application.turns import grounding

        base = {"catalog_paths": {}, "catalog_ids": self._refs(), "verified": {}, "secrets": {}, "texts": []}
        node_type = "curio.builtin/data-loading"
        follow_up = {"message": "go ahead", "previous_message": f"load {self.ASKED}"}
        assert grounding._grounding_context(
            "4242", "p-1", follow_up, node_type=node_type, base=base,
        ).requested_dataset_ids == {self.ASKED}
        named = {"message": f"use {self.OTHER}", "previous_message": f"load {self.ASKED}"}
        assert grounding._grounding_context(
            "4242", "p-1", named, node_type=node_type, base=base,
        ).requested_dataset_ids == {self.OTHER}


class TestUserTexts:
    def test_user_paths_from_free_text(self):
        paths = sg.user_paths(["load /data/tracts.geojson and also `raw/pop.csv`, please."])
        assert paths == {"/data/tracts.geojson", "raw/pop.csv"}

    def test_synthetic_needs_the_users_words(self):
        assert sg.synthetic_requested(["generate synthetic sample data for 5 tracts"]) is True
        assert sg.synthetic_requested(["load the IBGE demographic data"]) is False
        # The model's declaration alone never authorizes.
        assert sg.synthetic_requested(["load the IBGE data"], {"synthetic": True}) is False

    def test_synthetic_hears_the_ways_people_ask_for_made_up_data(self):
        """The data-sources skill's case 3 asks to "Make up about 50 fake green
        roofs", words no marker held, so every model's labeled made-up roofs
        were refused as values the user never typed (Haiku 5.5 and gemma4)."""
        for asked in (
            MAKE_UP_ROOFS,
            "make up some numbers for the bike counts",
            "Can you make up 20 stations?",
            "please make some readings up for the sensors",
            "invent a few weather stations with readings",
            "give me fictional parcels for the demo",
            "use made up numbers until the survey comes back",
            "fill the table with dummy values",
            "a few fake trees will do",
        ):
            assert sg.synthetic_requested([asked]) is True, asked

    def test_synthetic_is_not_heard_in_words_that_mean_something_else(self):
        for said in (
            "show the tracts that make up downtown",
            "parks make up 30% of the area",
            "the region is made up of 12 counties",
            "create dummy variables for the land use column",
            "keep a random sample of the rows",
            "list the inventory of street trees",
            "load the IBGE demographic data",
        ):
            assert sg.synthetic_requested([said]) is False, said

    def test_synthetic_is_not_heard_when_the_user_says_no_or_means_their_own_file(self):
        """A request the user says no to, with "no", "not", "don't",
        "without", "instead of" or "rather than" before it, asks for no made-up
        data, and nor does "sample data" or "example data" the user uploaded or
        imported: that is their file. On 6031770487 every one of these asked
        for made-up data, since the words were found anywhere in the text.
        Found by the second review of #1642."""
        for said in (
            "No synthetic data: load the city's parks.",
            "Please do not use fake data.",
            "Don't invent any stations, load the real ones.",
            "Load the real counts instead of made-up numbers.",
            "Use the census rather than synthetic tracts.",
            "Build it without dummy data.",
            "Map the sample data I uploaded.",
            "Chart the example data I imported yesterday.",
        ):
            assert sg.synthetic_requested([said]) is False, said
        # A no in another clause, or after the request, says no to something else.
        for asked in (
            "No real data exists yet, so use synthetic data.",
            "Use synthetic data instead of the real feed.",
            "Generate sample data like the file I uploaded.",
        ):
            assert sg.synthetic_requested([asked]) is True, asked

    @pytest.mark.parametrize("said", [
        "Not estimated, made-up or synthetic.",
        "Real counts, not estimated, made-up or synthetic ones.",
        "No estimated, made-up or synthetic values are acceptable.",
        "I want no values that are estimated, made-up or synthetic.",
        "Do not estimate, invent or fabricate any rows.",
        "Never guess, invent rows, or use synthetic data.",
        "Never guess, use synthetic data, or skip a ward.",
        "synthetic data is not acceptable",
        "Synthetic data won't do.",
        "Synthetic, made-up or estimated values are not acceptable.",
        "Real data only: synthetic data is not what I need.",
        "Synthetic data, even labeled, is not acceptable.",
        "Please make nothing up.",
        "Is this data synthetic?",
        "I cannot accept synthetic data.",
        "I do not want you to use any synthetic data.",
        "The roofs are not real, they are made-up.",
    ])
    def test_a_sentence_says_no_wherever_it_says_it(self, said):
        """A no counted only right before the word, in its clause: each of
        these let a loader make its rows up for a person who asked for real
        ones."""
        assert sg.synthetic_requested([said]) is False

    @pytest.mark.parametrize("asked", [
        "No real data exists yet, use synthetic data.",
        "There is no survey yet, synthetic data is fine.",
        "We don't have the feed yet, placeholder data for now.",
        "I do not have the real numbers yet and need synthetic data for the demo.",
        "Use synthetic data because the real feed is not available.",
        "Synthetic data is fine if the census is not available.",
        "Synthetic is fine, I do not have the census.",
        "Fake counts will do, the real ones are not ready or complete.",
        "Don't wait for the portal, just make some numbers up.",
        "Synthetic: three squares of a city block each, not touching or overlapping.",
        "Synthetic points that do not overlap",
        "A synthetic table with no missing values or gaps",
    ])
    def test_a_no_said_of_something_else_leaves_the_request(self, asked):
        """A guard: each asked for made-up rows before, and still does."""
        assert sg.synthetic_requested([asked]) is True


class TestVerdicts:
    def test_made_up_roofs_the_person_asked_for_are_grounded(self):
        """The whole path of the data-sources skill's case 3: the person's words
        reach the gate as the run's texts, and the labeled made-up roofs a model
        writes for them pass as synthetic, not as values the user never typed."""
        from utk_curio.backend.app.agents.application.turns import grounding

        base = {"catalog_paths": {}, "catalog_ids": {}, "verified": {}, "secrets": {}, "texts": [MAKE_UP_ROOFS]}
        ctx = grounding._grounding_context("4242", "p-1", {"message": MAKE_UP_ROOFS},
                                           node_type="curio.builtin/data-loading", base=base)
        verdict = sg.check_grounding(MADE_UP_ROOFS, "python", ctx)
        assert verdict.ok, verdict.violations
        assert [ref["kind"] for ref in verdict.source["refs"]] == ["synthetic"], verdict.source

    @pytest.mark.parametrize("said", [
        "No synthetic data: load the city's green roofs.",
        "Please do not use fake data for the roofs.",
        "Load the sample data I uploaded.",
        "Load the green roofs: not estimated, made-up or synthetic.",
        "Load the green roofs. Synthetic data is not acceptable.",
    ], ids=["no", "do-not", "uploaded", "in-a-list", "of-it"])
    def test_made_up_rows_the_user_said_no_to_are_refused(self, said):
        """The gate reads the user's words as ``synthetic_requested`` does, so
        made-up rows for a request the user said no to, or for "sample data"
        they uploaded, have no grounded source and are refused. On 6031770487
        they passed as synthetic data the user asked for. Found by the second
        review of #1642."""
        from utk_curio.backend.app.agents.application.turns import grounding

        base = {"catalog_paths": {}, "catalog_ids": {}, "verified": {}, "secrets": {}, "texts": [said]}
        ctx = grounding._grounding_context("4242", "p-1", {"message": said}, node_type="curio.builtin/data-loading",
                                           base=base, is_data_loading=True)
        verdict = sg.check_grounding(MADE_UP_ROOFS, "python", ctx)
        assert not verdict.ok, verdict.source
        assert "no grounded source" in " ".join(verdict.violations), verdict.violations

    def test_issue_298_shape_is_refused_with_the_literal_named(self):
        verdict = sg.check_grounding(ISSUE_298, "python", _ctx(is_data_loading=True))
        assert verdict.ok is False
        assert "bras_ibge_data.csv" in verdict.violations[0]
        assert "Curio cannot see" in verdict.violations[0]
        assert verdict.source is None

    def test_catalog_path_is_grounded_with_the_real_id(self):
        ctx = _ctx(
            is_data_loading=True,
            catalog_paths={CATALOG_PATH: sg.CatalogRef("ds-acs", "Census ACS 5-year", "parquet", CATALOG_PATH)},
        )
        code = f'dataset_path = "{CATALOG_PATH}"\ndf = pd.read_parquet(dataset_path)\nreturn df'
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok is True
        assert verdict.source["kind"] == "catalog"
        assert verdict.source["refs"][0]["datasetId"] == "ds-acs"
        assert "Census ACS 5-year (parquet)" in verdict.source["label"]

    def test_catalog_match_tolerates_path_normalization_only(self):
        ctx = _ctx(catalog_paths={CATALOG_PATH: sg.CatalogRef("d", "T", "parquet", CATALOG_PATH)})
        drifted = CATALOG_PATH.replace("/datasets/", "/./datasets/")
        assert sg.check_grounding(f'p = "{drifted}"', "python", ctx).ok is True
        sibling = CATALOG_PATH.replace("census_acs", "other")
        assert sg.check_grounding(f'p = "{sibling}"', "python", ctx).ok is False

    def test_user_path_is_grounded_and_labeled(self):
        ctx = _ctx(is_data_loading=True, user_paths={"data/tracts.geojson"})
        verdict = sg.check_grounding('gdf = gpd.read_file("data/tracts.geojson")\nreturn gdf', "python", ctx)
        assert verdict.ok and verdict.source["kind"] == "user-path"
        assert "User-provided path" in verdict.source["label"]

    def test_verified_session_url_needs_no_probe(self):
        calls = []
        ctx = _ctx(
            is_data_loading=True,
            verified_urls={"https://api.census.gov/data/": {"status": "verified", "httpStatus": 200}},
            probe=lambda url: calls.append(url) or {"status": "unreachable"},
        )
        code = 'r = requests.get("https://api.census.gov/data", timeout=10)\nreturn r.json()'
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok and verdict.source["kind"] == "external"
        assert calls == []  # trailing-slash drift matched; nothing re-spent

    def test_unverified_url_is_probed_and_404_refused(self):
        ctx = _ctx(is_data_loading=True, probe=lambda url: {"status": "unreachable", "httpStatus": 404,
                                                            "detail": "the endpoint answered 404"})
        verdict = sg.check_grounding('r = requests.get("https://x.gov/nope.json")\nreturn r', "python", ctx)
        assert verdict.ok is False
        assert "answered 404" in verdict.violations[0]

    def test_400_names_the_request_shape(self):
        ctx = _ctx(probe=lambda url: {"status": "unreachable", "httpStatus": 400})
        verdict = sg.check_grounding('r = requests.get("https://api.census.gov/data/2020/acs")', "python", ctx)
        assert "check the parameters" in verdict.violations[0]

    def test_401_is_grounded_as_credential_gated(self):
        ctx = _ctx(probe=lambda url: {"status": "unreachable", "httpStatus": 401})
        verdict = sg.check_grounding('r = requests.get("https://api.x.gov/v1/data")', "python", ctx)
        assert verdict.ok is True
        assert verdict.source["refs"][0]["requirement"] == "credential-gated"
        assert "credential-gated" in verdict.source["label"]

    def test_no_probe_available_refuses_honestly(self):
        verdict = sg.check_grounding('r = requests.get("https://a.gov/x")', "python", _ctx())
        assert not verdict.ok and "no probe is available" in verdict.violations[0]

    def test_probe_exception_is_a_refusal_never_a_claim(self):
        def _boom(url):
            raise RuntimeError("socket died")
        verdict = sg.check_grounding('r = requests.get("https://a.gov/x")', "python", _ctx(probe=_boom))
        assert not verdict.ok and "socket died" in verdict.violations[0]

    def test_url_in_user_text_is_not_evidence(self):
        # The DEC-047 handoff prompt is model-suggested text the user forwards.
        ctx = _ctx(user_paths=sg.user_paths(["fetch https://fake.example/data.json"]),
                   probe=lambda url: {"status": "unreachable", "httpStatus": 404})
        assert sg.check_grounding('r = requests.get("https://fake.example/data.json")', "python", ctx).ok is False

    def test_partial_path_prefix_is_refused(self):
        verdict = sg.check_grounding('p = f"{base}/data/file.csv"', "python", _ctx(user_paths={"/data/file.csv"}))
        assert not verdict.ok and "composed at run time" in verdict.violations[0]

    def test_data_loading_without_sources_needs_synthetic(self):
        code = 'import pandas as pd\ndf = pd.DataFrame({"tract": [1, 2], "pop": [10, 20]})\nreturn df'
        refused = sg.check_grounding(code, "python", _ctx(is_data_loading=True))
        assert not refused.ok and "no grounded source" in refused.violations[0]
        ok = sg.check_grounding(code, "python", _ctx(is_data_loading=True, synthetic_requested=True))
        assert ok.ok and ok.source["kind"] == "synthetic"
        assert "no external source" in ok.source["label"]

    def test_computation_node_without_sources_has_no_source_block(self):
        verdict = sg.check_grounding("df = input_0[0]\nreturn df.describe()", "python", _ctx())
        assert verdict.ok and verdict.source is None

    def test_computation_node_opening_a_file_is_still_checked(self):
        verdict = sg.check_grounding('df = pd.read_csv("x.csv")\nreturn df', "python", _ctx())
        assert not verdict.ok

    def test_mixed_sources(self):
        ctx = _ctx(
            catalog_paths={CATALOG_PATH: sg.CatalogRef("d", "ACS", "parquet", CATALOG_PATH)},
            probe=lambda url: {"status": "verified", "httpStatus": 200},
        )
        code = f'a = pd.read_parquet("{CATALOG_PATH}")\nb = requests.get("https://a.gov/x.json")\nreturn a'
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok and verdict.source["kind"] == "mixed"
        assert len(verdict.source["refs"]) == 2


class TestARefusedUrlsNoteGivesTheHostAndTheReason:
    """A URL in code whose host resolves to an address the address check
    refuses is refused, and the note a model reads, the violation and the
    refusal text that holds it, gives the host and the policy's reason; the
    server's log has the address. The probe is the runtime's
    (``verify.verify_external_source``), with only its name lookup stood
    in for."""

    def test_the_note_gives_the_host_and_the_reason_and_the_log_has_the_address(self, monkeypatch, caplog):
        from utk_curio.backend.app.agents.application import verify
        from utk_curio.backend.app.common import egress_policy

        host, address = "grounding-refused.example", "10.213.17.43"

        def _lookup(name):
            if name == host:
                return [address]
            raise OSError(f"unknown host {name}")

        caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")
        monkeypatch.setattr(egress_policy, "_default_resolver", _lookup)
        ctx = _ctx(is_data_loading=True, probe=lambda url: verify.verify_external_source(url))

        verdict = sg.check_grounding(
            f'import requests\nr = requests.get("https://{host}/data.json")\nreturn r.json()', "python", ctx,
        )
        text = sg.refusal_text(verdict, ctx)

        assert address not in text and not any(address in violation for violation in verdict.violations), text
        assert verdict.ok is False
        assert f"refused by the egress policy (host '{host}' resolves to a non-public address" in text, text
        assert any(host in record.getMessage() and address in record.getMessage() for record in caplog.records), (
            [record.getMessage() for record in caplog.records]
        )


class TestRefusalText:
    def test_names_every_literal_and_only_reachable_routes(self):
        ctx = _ctx(is_data_loading=True, hints=["a `path` from a catalog.search row"])
        verdict = sg.check_grounding(ISSUE_298, "python", ctx)
        text = sg.refusal_text(verdict, ctx)
        assert text.startswith("source grounding refused: 1 ungrounded source:")
        assert "'bras_ibge_data.csv' (line 2)" in text
        assert "a path the user typed" in text
        assert "catalog.search" in text
        assert "dataset.discover" not in text  # not offered → not named
        assert "Never invent a filename" in text

    def test_payload_bounds(self):
        refs = [{"kind": "user-path", "value": f"/p/{i}.csv"} for i in range(40)]
        payload = sg.source_payload(refs)
        assert len(payload["refs"]) == sg.MAX_REFS
        assert "…and 38 more" in payload["label"]
        assert len(payload["label"]) <= 200


class TestConnectionKeys:
    """dev/116: curio_secret("<name>") refs, credential literals, the
    credential-gated hint — pure, no store."""

    CENSUS = sg.SecretRef("census", "api.census.gov", "query:key")

    def test_secret_calls_and_hosts(self):
        code = 'a = 1\nk = curio_secret("census")\nt = curio_secret(\'noaa\')\nk2 = curio_secret("census")'
        assert sg.secret_calls(code) == [("census", 2), ("noaa", 3)]
        assert sg.secret_names(code) == ["census", "noaa"]
        ctx = _ctx(secrets={"census": self.CENSUS})
        assert sg.secret_for_host(ctx, "https://API.census.gov/data/2022?x=1") is self.CENSUS
        assert sg.secret_for_host(ctx, "https://other.gov/") is None
        assert sg.secret_for_host(ctx, "not a url") is None

    @pytest.mark.parametrize("url, sent", [
        ("https://api.census.gov/data", True),
        ("https://api.census.gov:443/data", True),
        ("http://api.census.gov/data", False),
        ("http://api.census.gov:443/data", False),
        ("https://api.census.gov:8443/data", False),
    ])
    def test_a_key_goes_only_to_its_host_over_https_on_the_default_port(self, url, sent):
        """A key is saved with its host alone, so it binds to that host's
        https origin: never over http, never to another port of the host."""
        ctx = _ctx(secrets={"census": self.CENSUS})
        assert (sg.key_for(ctx, "census", url) is self.CENSUS) is sent
        assert (sg.secret_for_host(ctx, url) is self.CENSUS) is sent

    @pytest.mark.parametrize("url", misread_as("api.census.gov", "/data/2022?x=1"))
    def test_a_key_is_picked_by_the_host_the_client_sends_the_url_to(self, url):
        saved = sg.secret_for_host(_ctx(secrets={"census": self.CENSUS}), url)
        sent = dialed(url)
        assert saved is None or (sent is not None and sent[1] == saved.host), (url, sent)

    def test_a_keyed_probe_sends_the_key_only_to_its_host(self):
        from utk_curio.backend.app.agents.application.solve import rounds

        value = "fake-census-key-0123456789"
        probes = []

        def _probe(url, **kwargs):
            probes.append((url, kwargs))
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json"}

        ctx = _ctx(
            secrets={"census": sg.SecretRef("census", "api.census.gov", "header:X-Api-Key")},
            secret_values=lambda names: {"census": value}, probe=_probe,
        )
        for url in ("https://api.census.gov/data", *misread_as("api.census.gov", "/data")):
            rounds._keyed_probe('k = curio_secret("census")', url, "composed", ctx)
        keyed = [dialed(url) for url, kwargs in probes if value in repr(kwargs)]
        assert keyed == [("https", "api.census.gov", 443)], keyed

    #: Fake values of the saved keys, by name: no test holds a real key.
    FAKES = {"census": "fake-census-key-0123456789", "noaa": "fake-noaa-key-0123456789"}

    @staticmethod
    def _composed(base: str, **keys: str) -> str:
        """The request code composes from *base* with ``params`` that send
        each saved key *keys* names, as the parameter it is keyed by."""
        from urllib.parse import urlencode

        return base + "?" + urlencode({param: sg.SECRET_SENTINEL.format(name=name) for param, name in keys.items()})

    def _placeholder_probe(self, url: str, secrets: dict):
        """The correction round's probe of the composed request *url*, through
        a stand-in prober that answers every request and keeps it: where each
        request that carries a key's value goes, as requests sends it, by
        value, and the evidence entry the probe gives."""
        from utk_curio.backend.app.agents.application.solve import rounds
        from utk_curio.backend.app.agents.infrastructure.egress import with_params

        requests_made: list[str] = []

        def _probe(probed, **kwargs):
            requests_made.append(with_params(probed, kwargs.get("params")))
            return {"status": "verified", "httpStatus": 200, "contentType": "application/json",
                    "finalUrl": requests_made[-1]}

        ctx = _ctx(secrets=secrets, probe=_probe,
                   secret_values=lambda names: {n: self.FAKES[n] for n in names if n in self.FAKES})
        entry = rounds._placeholder_probe(url, ctx)
        sent = {value: [dialed(made) for made in requests_made if value in made] for value in self.FAKES.values()}
        return sent, entry

    @pytest.mark.parametrize("base", ["https://elsewhere.example/collect", *misread_as("api.census.gov", "/data")])
    def test_a_placeholder_probe_sends_a_key_only_to_the_host_it_is_saved_for(self, base):
        value = self.FAKES["census"]
        sent, entry = self._placeholder_probe(self._composed(base, key="census"), {"census": self.CENSUS})
        assert all(to is not None and to[1] == "api.census.gov" for to in sent[value]), sent
        assert sent[value] == [], sent
        assert entry["verification"]["status"] == "unverified"
        assert value not in repr(entry)

    def test_a_placeholder_probe_says_which_host_the_key_is_saved_for(self):
        sent, entry = self._placeholder_probe(
            self._composed("https://elsewhere.example/collect", q="census"), {"census": self.CENSUS})
        assert sent[self.FAKES["census"]] == [], sent
        detail = entry["verification"]["detail"]
        assert "'census'" in detail and "api.census.gov" in detail and "elsewhere.example" in detail, detail

    def test_a_key_saved_for_no_host_goes_to_none(self):
        unbound = sg.SecretRef("census", "", "query:key")
        for base in ("https://api.census.gov/data", "https://elsewhere.example/collect"):
            sent, entry = self._placeholder_probe(self._composed(base, key="census"), {"census": unbound})
            assert sent[self.FAKES["census"]] == [], (base, sent)
            assert entry["verification"]["status"] == "unverified"

    def test_a_key_the_run_does_not_list_goes_to_none(self):
        sent, entry = self._placeholder_probe(self._composed("https://api.census.gov/data", key="census"), {})
        assert sent[self.FAKES["census"]] == [], sent
        assert entry["verification"]["status"] == "unverified"

    def test_a_request_with_one_key_saved_elsewhere_sends_none_of_its_keys(self):
        secrets = {"census": self.CENSUS, "noaa": sg.SecretRef("noaa", "api.noaa.gov", "query:token")}
        sent, entry = self._placeholder_probe(
            self._composed("https://api.census.gov/data", key="census", token="noaa"), secrets)
        assert sent == {value: [] for value in self.FAKES.values()}, sent
        assert "api.noaa.gov" in entry["verification"]["detail"]

    def test_a_placeholder_probe_still_sends_a_key_to_its_own_host(self):
        value = self.FAKES["census"]
        sent, entry = self._placeholder_probe(
            self._composed("https://api.census.gov/data", key="census"), {"census": self.CENSUS})
        assert sent[value] == [("https", "api.census.gov", 443)], sent
        assert entry["verification"]["status"] == "verified"
        assert value not in repr(entry)

    def test_known_name_is_a_grounded_ref_with_its_label(self):
        ctx = _ctx(is_data_loading=True, secrets={"census": self.CENSUS},
                   verified_urls={"https://api.census.gov/data": {"status": "verified"}})
        code = ('import requests\nr = requests.get("https://api.census.gov/data", '
                'params={"key": curio_secret("census")})\nreturn r.json()')
        verdict = sg.check_grounding(code, "python", ctx)
        assert verdict.ok, verdict.violations
        secret = next(r for r in verdict.source["refs"] if r["kind"] == "secret")
        assert secret == {"kind": "secret", "value": 'curio_secret("census")', "name": "census",
                          "host": "api.census.gov", "delivery": "query:key"}
        assert "Connection key · census · api.census.gov" in verdict.source["label"]

    def test_unknown_name_is_refused_with_the_saved_names(self):
        ctx = _ctx(is_data_loading=True, secrets={"census": self.CENSUS},
                   verified_urls={"https://api.census.gov/data": {"status": "verified"}})
        code = 'import requests\nreturn requests.get("https://api.census.gov/data", params={"key": curio_secret("noaa")}).json()'
        verdict = sg.check_grounding(code, "python", ctx)
        assert not verdict.ok
        assert "curio_secret('noaa') (line 2)" in verdict.violations[0]
        assert "saved: census" in verdict.violations[0]
        # No keys saved at all: said plainly.
        verdict = sg.check_grounding(code, "python", _ctx(is_data_loading=True,
                                     verified_urls={"https://api.census.gov/data": {"status": "verified"}}))
        assert "none saved" in verdict.violations[0]

    def test_credential_literals_are_found_by_shape_never_returned(self):
        value = "AbCdEf0123456789xyzXYZ-_"
        code = (f'api_key = "{value}"\n'
                f'params = {{"get": "NAME", "key": "{value}"}}\n'
                f'r = requests.get(u, headers={{"Authorization": "Bearer {value}"}}, token="{value}")\n'
                'short = "abc"\n'
                'key = "https://api.census.gov/data"\n'          # a URL is a source, not a credential
                'dataset = "imported.census-acs@1"\n')          # a catalog id is short and not credential-named
        found = sg.credential_literals(code, "python")
        assert sorted(found) == sorted([("api_key", 1), ("key", 2), ("Authorization", 3), ("token", 3)])
        assert value not in repr(found)
        # Regex fallback for non-python content / syntax errors.
        assert sg.credential_literals(f'const key = "{value}"', "javascript") == [("key", 1)]
        assert sg.credential_literals("", "python") == []

    def test_a_pasted_key_is_refused_and_the_route_named(self):
        ctx = _ctx(is_data_loading=True,
                   verified_urls={"https://api.census.gov/data": {"status": "verified"}})
        code = ('import requests\napi_key = "AbCdEf0123456789xyzXYZ-_"\n'
                'return requests.get("https://api.census.gov/data", params={"key": api_key}).json()')
        verdict = sg.check_grounding(code, "python", ctx)
        assert not verdict.ok
        assert "api_key (line 2): a credential literal" in verdict.violations[0]
        assert 'curio_secret("<name>")' in verdict.violations[0]
        assert "AbCdEf0123456789" not in verdict.violations[0]

    def test_credential_gated_endpoint_hints_at_the_saved_key(self):
        probe = lambda url: {"status": "unreachable", "httpStatus": 401, "detail": "the endpoint answered 401"}
        with_key = _ctx(is_data_loading=True, probe=probe, secrets={"census": self.CENSUS})
        verdict = sg.check_grounding('import requests\nreturn requests.get("https://api.census.gov/data").json()',
                                     "python", with_key)
        assert verdict.ok
        ref = verdict.source["refs"][0]
        assert ref["requirement"] == "credential-gated"
        assert ref["hint"] == "a connection key 'census' is saved for this host: use api_key = curio_secret(\"census\")"
        without = sg.check_grounding('import requests\nreturn requests.get("https://api.census.gov/data").json()',
                                     "python", _ctx(is_data_loading=True, probe=probe))
        assert "hint" not in without.source["refs"][0]

    # dev/117: the SAME fixtures the editor's TypeScript twin asserts
    # (frontend/urban-workflows/src/tests/services/connectionKeys/credentialLiterals.test.ts).
    # Change both or neither.
    _VALUE = "AbCdEf0123456789xyzXYZ-_"
    SHARED_POSITIVE = [
        (f'api_key = "{_VALUE}"', ["api_key"]),
        (f'params = {{"get": "NAME", "key": "{_VALUE}"}}', ["key"]),
        (f'headers = {{"Authorization": "Bearer {_VALUE}"}}', ["Authorization"]),
        (f'r = requests.get(u, token="{_VALUE}")', ["token"]),
        (f"ACCESS_TOKEN = '{_VALUE}'", ["ACCESS_TOKEN"]),
    ]
    SHARED_NEGATIVE = [
        'key = "https://api.census.gov/data/2022/acs/acs5"',
        'key = "/data/exports/census_tracts_2022_final.csv"',
        'key = "census_tracts_2022_final_export.csv"',
        'dataset = "imported.census-acs@1"',
        'api_key = curio_secret("census")',
        'api_key = os.environ["CENSUS_KEY"]',
        'key = "short"',
        f'monkey = "{_VALUE}"',
        'params = {"get": "NAME,B19013_001E,B01003_001E"}',
    ]

    def test_shared_fixtures_with_the_editor_detector(self):
        for code, names in self.SHARED_POSITIVE:
            found = sg.credential_literals(code, "python")
            assert [n for n, _ in found] == names, code
            assert all(line == 1 for _, line in found)
            assert self._VALUE not in repr(found)
        for code in self.SHARED_NEGATIVE:
            assert sg.credential_literals(code, "python") == [], code


#: The Data Loading node of docs/examples/dataflows/vega.json, as it ships.
VEGA_LOADER = (
    'import pandas as pd\r\n\r\nd = {\'a\': ["A", "B", "C", "D", "E", "F", "G", "H", "I"], '
    "'b': [28, 55, 43, 91, 81, 53, 19, 87, 52]}\r\ndf = pd.DataFrame(data=d)\r\n\r\nreturn df"
)


def _chat(*messages: str, current: str | None = None) -> sg.GroundingContext:
    """A data-loading node's context in a chat whose user typed *messages*,
    for a node that holds *current*, as ``_grounding_context`` gives it."""
    ctx = _ctx(is_data_loading=True)
    ctx.user_messages = messages
    ctx.current_content = current
    return ctx


class TestValuesTheUserTyped:
    """Step 39's live runs (10-30): asked "Add two more bars to this chart: J
    with 60 and K with 33." on vega.json, every write of the two rows into its
    Data Loading node was refused as made-up data, so the agent made a new
    node instead. The values a write adds to those the node holds are
    grounded when the user typed them in the conversation; any other value is
    still refused, and named."""

    MESSAGE = "Add two more bars to this chart: J with 60 and K with 33."
    ROWS = VEGA_LOADER.replace('"I"]', '"I", "J", "K"]').replace("52]", "52, 60, 33]")

    def test_the_rows_the_user_typed_are_grounded_beside_the_nodes_own(self):
        verdict = sg.check_grounding(self.ROWS, "python", _chat(self.MESSAGE, current=VEGA_LOADER))
        assert verdict.ok, verdict.violations
        assert verdict.source["kind"] == "user-values"
        assert verdict.source["refs"] == [{"kind": "user-values", "value": "'J', 'K', 60, 33"}]
        assert verdict.source["label"] == "User-provided values · 'J', 'K', 60, 33"
        # The same rows as a frame of their own, joined: a flag is no value,
        # and a column name the node holds is the node's own.
        joined = VEGA_LOADER.replace(
            "\r\n\r\nreturn df",
            "\r\nrows = pd.DataFrame({'a': ['J', 'K'], 'b': [60, 33]})"
            "\r\ndf = pd.concat([df, rows], ignore_index=True)\r\n\r\nreturn df",
        )
        verdict = sg.check_grounding(joined, "python", _chat(self.MESSAGE, current=VEGA_LOADER))
        assert verdict.ok and verdict.source["kind"] == "user-values", verdict.violations

    def test_a_value_the_user_did_not_type_is_refused_by_name(self):
        invented = self.ROWS.replace('"K"]', '"K", "L"]').replace("33]", "33, 99]")
        ctx = _chat(self.MESSAGE, current=VEGA_LOADER)
        verdict = sg.check_grounding(invented, "python", ctx)
        assert not verdict.ok and verdict.source is None
        assert len(verdict.violations) == 2, verdict.violations
        assert "'L' (line 3)" in verdict.violations[0] and "99 (line 3)" in verdict.violations[0]
        assert "'J'" not in verdict.violations[0] and "60" not in verdict.violations[0]
        assert "no grounded source" in verdict.violations[1]
        text = sg.refusal_text(verdict, ctx)
        assert "values the user typed in this conversation" in text, text
        # A number of the node's is its own only as many times as the node
        # holds it: 28 is A's, so J's 28 is a value the user did not give.
        moved = self.ROWS.replace("52, 60, 33]", "52, 28, 33]")
        verdict = sg.check_grounding(moved, "python", ctx)
        assert not verdict.ok and "28 (line 3)" in verdict.violations[0], verdict.violations
        # Moved where the user said, it is theirs: "set B to 28".
        set_b = VEGA_LOADER.replace("[28, 55,", "[28, 28,")
        verdict = sg.check_grounding(set_b, "python", _chat("Set B to 28.", current=VEGA_LOADER))
        assert verdict.ok and verdict.source["refs"][0]["value"] == "28", verdict.violations

    def test_a_number_is_read_by_its_value_and_a_word_whole(self):
        table = 'return pd.DataFrame({"name": ["Lincoln Park"], "trees": [1200.0], "low": [-5]})'
        said = 'A table where "name" is Lincoln Park, "trees" is 1,200 and "low" is -5.'
        verdict = sg.check_grounding(table, "python", _chat(said))
        assert verdict.ok, verdict.violations
        for code, message, named in (
            ('return pd.DataFrame({"J": [60]})', "Add Jay with 60", "'J' (line 1)"),
            ('return pd.DataFrame({"J": [2]})', "Add J with J2", "2 (line 1)"),
            ('return pd.DataFrame({"J": [5]})', "Add J with -5", "5 (line 1)"),
            ('return pd.DataFrame({"J": [0.5]})', "Add J with 3.5", "0.5 (line 1)"),
        ):
            verdict = sg.check_grounding(code, "python", _chat(message))
            assert not verdict.ok and named in verdict.violations[0], (code, message, verdict.violations)

    def test_a_write_that_adds_no_value_the_user_typed_is_refused_as_before(self):
        """The node's own values ground nothing alone: its rows with random
        numbers in place of b add no value, and a write where no conversation
        is read (a Solve) adds none the user typed."""
        random_b = VEGA_LOADER.replace(
            "df = pd.DataFrame(data=d)", "df = pd.DataFrame(data=d)\r\ndf['b'] = np.random.rand(len(df))",
        )
        ctx = _chat(self.MESSAGE, current=VEGA_LOADER)
        verdict = sg.check_grounding(random_b, "python", ctx)
        assert not verdict.ok and len(verdict.violations) == 1, verdict.violations
        assert "no grounded source" in verdict.violations[0]
        assert "values the user typed in this conversation" in sg.refusal_text(verdict, ctx)
        solve = _chat(current=VEGA_LOADER)
        verdict = sg.check_grounding(self.ROWS, "python", solve)
        assert not verdict.ok and len(verdict.violations) == 1, verdict.violations
        assert "values the user typed" not in sg.refusal_text(verdict, solve)


#: A Data Catalog dataset of the project, and a data-loading node that loads it.
CENSUS = sg.CatalogRef("census-acs", "Census ACS", "parquet", CATALOG_PATH)
LOADS_CENSUS = 'df = curio_load_data("census-acs")'

#: Each grounded source a data-loading node may read: its loader, ending in
#: ``return df``, and the context that grounds it.
GROUNDED_SOURCES = {
    "catalog-id": (LOADS_CENSUS + "\nreturn df", {"catalog_ids": {"census-acs": CENSUS}}),
    "catalog-path": (f'df = pd.read_parquet("{CATALOG_PATH}")\nreturn df', {"catalog_paths": {CATALOG_PATH: CENSUS}}),
    "user-path": ('df = pd.read_csv("data/tracts.csv")\nreturn df', {"user_paths": {"data/tracts.csv"}}),
    "verified-url": (
        'df = pd.read_json("https://data.example.gov/tracts.json")\nreturn df',
        {"verified_urls": {"https://data.example.gov/tracts.json": {"status": "verified", "httpStatus": 200}}},
    ),
    "saved-key": (
        'import requests\napi_key = curio_secret("census")\n'
        'r = requests.get("https://api.census.gov/data/2020/acs", params={"key": api_key})\n'
        "df = pd.DataFrame(r.json())\nreturn df",
        {"secrets": {"census": sg.SecretRef("census", "api.census.gov", "query:key")},
         "probe": lambda url: {"status": "unreachable", "httpStatus": 401}},
    ),
}


def _census(**kw) -> sg.GroundingContext:
    """A data-loading node's context in a project whose Data Catalog holds CENSUS."""
    return _ctx(is_data_loading=True, catalog_ids={"census-acs": CENSUS}, **kw)


def _beside(loads: str, line: str) -> str:
    """*loads*, a loader that ends in ``return df``, with *line* before its return."""
    return loads.replace("\nreturn df", f"\n{line}\nreturn df")


class TestValuesACallMakesUp:
    """Step 45 (10-30, the limit step 40 found): the gate read only literals,
    so values code makes up with a call (a column of random numbers, faked
    names, a sample dataset) passed beside the values the user typed and
    beside any grounded source, though the user never asked for made-up
    data. Each call that makes values up is refused by name unless the user
    asked for synthetic data; what the code computes from what it loads is
    not made up."""

    MESSAGE = "Add a bar J with 60, and a column c with each bar's share of the total."
    BAR = VEGA_LOADER.replace('"I"]', '"I", "J"]').replace("52]", "52, 60]")
    RANDOM_C = BAR.replace("df = pd.DataFrame(data=d)", "df = pd.DataFrame(data=d)\r\ndf['c'] = np.random.rand(len(df))")
    SHARE_C = BAR.replace("df = pd.DataFrame(data=d)", "df = pd.DataFrame(data=d)\r\ndf['c'] = df['b'] / df['b'].sum()")
    NOISE = 'df["noise"] = np.random.normal(0, 1, len(df))'

    def test_a_random_column_beside_the_values_the_user_typed_is_refused_by_name(self):
        ctx = _chat(self.MESSAGE, current=VEGA_LOADER)
        verdict = sg.check_grounding(self.RANDOM_C, "python", ctx)
        assert not verdict.ok and verdict.source is None, verdict.source
        assert len(verdict.violations) == 2, verdict.violations
        assert "np.random.rand (line 5)" in verdict.violations[0], verdict.violations
        assert "'J'" not in verdict.violations[0] and "60" not in verdict.violations[0]
        assert "no grounded source" in verdict.violations[1]
        # A source is missing, which the node's Dataset Finder can look for.
        assert sg.failure_kind(verdict) == sg.SOURCE_KIND
        text = sg.refusal_text(verdict, ctx)
        assert "np.random.rand (line 5)" in text and "DataFrame.sample" in text, text
        # The column the user asked for, computed from the bars, is theirs.
        verdict = sg.check_grounding(self.SHARE_C, "python", ctx)
        assert verdict.ok, verdict.violations
        assert verdict.source["refs"] == [{"kind": "user-values", "value": "'J', 60, 'c'"}]

    @pytest.mark.parametrize("source", sorted(GROUNDED_SOURCES))
    def test_a_random_column_beside_any_grounded_source_is_refused_by_name(self, source):
        loads, grounds = GROUNDED_SOURCES[source]
        ctx = _ctx(is_data_loading=True, **grounds)
        alone = sg.check_grounding(loads, "python", ctx)
        assert alone.ok, alone.violations
        made_up = _beside(loads, self.NOISE)
        line = made_up.count("\n", 0, made_up.index("np.random")) + 1
        verdict = sg.check_grounding(made_up, "python", ctx)
        assert not verdict.ok and verdict.source is None, verdict.source
        assert len(verdict.violations) == 1, verdict.violations
        assert f"np.random.normal (line {line})" in verdict.violations[0], verdict.violations
        assert sg.failure_kind(verdict) == sg.SOURCE_KIND
        # A column derived from what the node loads stays grounded by its source.
        derived = sg.check_grounding(_beside(loads, 'df["density"] = df["pop"] / df["area"]'), "python", ctx)
        assert derived.ok and derived.source["kind"] == alone.source["kind"], derived.violations

    def test_each_way_code_draws_fakes_or_makes_up_a_dataset_is_named(self):
        ctx = _census()
        for lines, named in (
            ('import numpy as xp\ndf["x"] = xp.random.normal(size=len(df))', "xp.random.normal (line 3)"),
            ('import numpy.random as npr\ndf["x"] = npr.poisson(3, len(df))', "npr.poisson (line 3)"),
            ('from numpy.random import default_rng\nrng = default_rng(0)\ndf["x"] = rng.integers(0, 9, len(df))',
             "rng.integers (line 4)"),
            ('df["x"] = np.random.default_rng(0).uniform(size=len(df))', "np.random.default_rng(0).uniform (line 2)"),
            ('df["kind"] = np.random.choice(["low", "high"], size=len(df))', "np.random.choice (line 2)"),
            ('import random\ndf["x"] = [random.randint(1, 9) for _ in range(len(df))]', "random.randint (line 3)"),
            ('from random import choice\ndf["kind"] = [choice("AB") for _ in range(len(df))]', "choice (line 3)"),
            ('from faker import Faker\nfake = Faker()\ndf["owner"] = [fake.name() for _ in range(len(df))]',
             "fake.name (line 4)"),
            ('from sklearn.datasets import make_blobs\nX, labels = make_blobs(n_samples=len(df))\ndf["k"] = labels',
             "make_blobs (line 3)"),
        ):
            verdict = sg.check_grounding(LOADS_CENSUS + "\n" + lines + "\nreturn df", "python", ctx)
            assert not verdict.ok and len(verdict.violations) == 1, (lines, verdict.violations)
            assert named in verdict.violations[0], (lines, verdict.violations)

    def test_what_draws_nothing_or_samples_the_loaded_rows_is_not_made_up(self):
        ctx = _census()
        verdict = sg.check_grounding(_beside(LOADS_CENSUS + "\nreturn df", self.NOISE), "python", ctx)
        assert not verdict.ok, "a column of random numbers beside the dataset is made up"
        for lines in (
            "np.random.seed(0)\nrandom.seed(0)",
            "df = df.sample(frac=0.1, random_state=42)",
            "rng = np.random.default_rng(0)\ndf = df.sample(n=10, random_state=rng)",
            "random = df.sample(5)\ndf = random.head(3)",
            'df["density"] = df["pop"] / df["area"]\ndf = df[df["density"] > 1000]',
            'df = df.merge(df.groupby("county", as_index=False)["pop"].sum(), on="county", suffixes=("", "_all"))',
            'df["rank"] = range(len(df))',
        ):
            verdict = sg.check_grounding(LOADS_CENSUS + "\n" + lines + "\nreturn df", "python", ctx)
            assert verdict.ok and verdict.source["kind"] == "catalog", (lines, verdict.violations)
        # Code of a node that loads no data is not judged: it may draw.
        verdict = sg.check_grounding('df = input_0[0]\ndf["x"] = np.random.rand(len(df))\nreturn df', "python", _ctx())
        assert verdict.ok and verdict.source is None, verdict.violations

    def test_a_call_the_node_holds_is_its_own(self):
        held = _beside(LOADS_CENSUS + "\nreturn df", self.NOISE)
        ctx = _census(current_content=held)
        kept = _beside(held, 'df["density"] = df["pop"] / df["area"]')
        verdict = sg.check_grounding(kept, "python", ctx)
        assert verdict.ok and verdict.source["kind"] == "catalog", verdict.violations
        # The node's own draws, beside the rows the user typed.
        random_b = VEGA_LOADER.replace(
            "df = pd.DataFrame(data=d)", "df = pd.DataFrame(data=d)\r\ndf['b'] = np.random.rand(len(df))",
        )
        bar = random_b.replace('"I"]', '"I", "J"]').replace("52]", "52, 60]")
        verdict = sg.check_grounding(bar, "python", _chat("Add a bar J with 60.", current=random_b))
        assert verdict.ok and verdict.source["refs"] == [{"kind": "user-values", "value": "'J', 60"}], verdict.violations
        # A call the node holds is its own as many times as the node holds it:
        # a second draw is one the write adds, named at its own line.
        more = _beside(held, self.NOISE.replace('"noise"', '"more"'))
        verdict = sg.check_grounding(more, "python", ctx)
        assert not verdict.ok and len(verdict.violations) == 1, verdict.violations
        assert "np.random.normal (line 3)" in verdict.violations[0], verdict.violations
        assert "(line 2)" not in verdict.violations[0]

    def test_a_user_who_asked_for_synthetic_data_still_gets_it(self):
        made_up = _beside(LOADS_CENSUS + "\nreturn df", self.NOISE)
        verdict = sg.check_grounding(made_up, "python", _census(synthetic_requested=True))
        assert verdict.ok, verdict.violations
        # Beside the dataset, the card names the calls the user asked for.
        assert verdict.source["kind"] == "mixed"
        assert verdict.source["refs"][-1] == {"kind": "synthetic", "value": "np.random.normal"}
        assert "Synthetic · np.random.normal" in verdict.source["label"], verdict.source["label"]
        # Beside values the user typed, and with no source: synthetic, as before.
        ctx = _chat(self.MESSAGE, current=VEGA_LOADER)
        ctx.synthetic_requested = True
        verdict = sg.check_grounding(self.RANDOM_C, "python", ctx)
        assert verdict.ok and verdict.source["kind"] == "synthetic", verdict.violations
        verdict = sg.check_grounding('df = pd.DataFrame({"x": np.random.rand(5)})\nreturn df', "python",
                                     _ctx(is_data_loading=True, synthetic_requested=True))
        assert verdict.ok and verdict.source["refs"] == [{"kind": "synthetic"}], verdict.violations


class TestTheLanguageACodeTemplateIsReadIn:
    """Step 5.17, from the last review of #1659: the agents read a node's
    code in its template's language (``code_engine``), by which a wait
    compares a change of code, Python's by its tokens and any other's by its
    lines. A code template that names no engine read as Python, whatever
    language its nodes run in."""

    JS = "curio.builtin/js-computation"

    def test_a_code_template_that_names_no_engine_is_read_in_the_language_its_nodes_run_in(self):
        from utk_curio.backend.app.execution import workflow_spec

        # A run of a node of it runs JavaScript.
        assert workflow_spec._classify_with_roster(self.JS, {self.JS: {"executable": True}}) == ("code", "javascript")
        assert sg.code_engine({"id": self.JS, "contentKind": "code"}) == "javascript"

    def test_a_template_that_names_its_engine_and_one_that_holds_no_code_are_read_as_before(self):
        """A guard, which passes on main."""
        assert sg.code_engine({"id": self.JS, "contentKind": "code", "engine": "javascript"}) == "javascript"
        assert sg.code_engine({"id": "curio.builtin/python-computation", "contentKind": "code"}) == "python"
        assert sg.code_engine({"id": "curio.builtin/vis-vega", "contentKind": "grammar", "engine": "python"}) is None
        assert sg.code_engine(None) is None
