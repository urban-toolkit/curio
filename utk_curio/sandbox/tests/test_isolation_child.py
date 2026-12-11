"""The isolated child's execution logic, minus the confinement.

``child.confine()`` needs Linux and cannot run here. Everything *else* the
child does can: rebuilding the input, running the node, serializing the output,
and shaping the manifest are all plain Python. Those are also where the bugs
that would silently corrupt a user's data live, as opposed to the bugs that
merely fail loudly, so they are worth pinning on every platform.

The most valuable test in the file is
``test_every_serialized_output_passes_the_parents_validator``: the child writes
descriptors and the parent validates them, and if the two halves disagree every
node fails. Checking them against each other catches that here rather than in
CI.
"""

import json
import os
import sys
import tempfile
import types
import unittest.mock
import uuid
import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from utk_curio.sandbox.isolation import child, protocol


def namespace_factory():
    """A minimal seeded namespace, standing in for the zygote's warm template."""
    import math

    import numpy as np

    return {
        "__builtins__": __builtins__,
        "pd": pd,
        "gpd": gpd,
        "np": np,
        "math": math,
        "os": os,
        "json": json,
    }


def request(code, scratch, **extra):
    """Build an exec request the way the supervisor would."""
    payload = {
        "code": code,
        "node_type": "curio.builtin/python-computation",
        "data_type": "",
        "scratch_dir": str(scratch),
        "input": {"kind": "none"},
        "dataset_paths": {},
        "session_imports": [],
        "limits": {},
    }
    payload.update(extra)
    return payload


class ChildTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.scratch = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_code(self, code, **extra):
        return child.run_node(request(code, self.scratch, **extra), namespace_factory)


class TestSuccessfulRuns(ChildTestCase):

    def test_scalar_return(self):
        result = self.run_code("    return 1 + 1\n")
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"], {"kind": "int", "value": 2})
        self.assertEqual(result["stderr"], "")

    def test_bool_is_not_flattened_to_int(self):
        result = self.run_code("    return True\n")
        self.assertEqual(result["output"]["kind"], "bool")
        self.assertIs(result["output"]["value"], True)

    def test_stdout_is_captured_line_by_line(self):
        result = self.run_code("    print('one')\n    print('two')\n    return 1\n")
        self.assertEqual(result["stdout"], ["one", "two"])

    def test_blank_stdout_lines_are_dropped(self):
        """Matches execute_code, which filters empty lines out of stdout."""
        result = self.run_code("    print()\n    print('x')\n    return 1\n")
        self.assertEqual(result["stdout"], ["x"])

    def test_dataframe_is_written_to_scratch(self):
        result = self.run_code(
            "    return pd.DataFrame({'a': [1, 2], 'b': ['x', 'y']})\n"
        )
        self.assertTrue(result["ok"], result["stderr"])
        descriptor = result["output"]
        self.assertEqual(descriptor["kind"], "dataframe")
        written = self.scratch / descriptor["file"]
        self.assertTrue(written.exists())
        pd.testing.assert_frame_equal(
            pd.read_parquet(written), pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        )

    def test_geodataframe_keeps_geometry_and_crs(self):
        result = self.run_code(
            "    from shapely.geometry import Point\n"
            "    return gpd.GeoDataFrame({'a': [1]}, geometry=[Point(0, 0)], crs='EPSG:4326')\n"
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["kind"], "geodataframe")
        restored = gpd.read_parquet(self.scratch / result["output"]["file"])
        self.assertEqual(restored.crs, "EPSG:4326")

    def test_tuple_becomes_an_outputs_bundle(self):
        result = self.run_code("    return (1, 'two')\n")
        self.assertEqual(result["output"]["kind"], "outputs")
        kinds = [item["kind"] for item in result["output"]["items"]]
        self.assertEqual(kinds, ["int", "str"])

    def test_list_and_dict_go_to_a_json_file(self):
        for code, kind in (("    return [1, 2]\n", "list"),
                           ("    return {'a': 1}\n", "dict")):
            with self.subTest(kind=kind):
                result = self.run_code(code)
                self.assertEqual(result["output"]["kind"], kind)
                path = self.scratch / result["output"]["file"]
                self.assertTrue(path.exists())

    def test_non_finite_floats_are_scrubbed_not_crashed(self):
        """json.dumps(allow_nan=False) on the manifest would otherwise raise."""
        result = self.run_code("    return float('nan')\n")
        self.assertTrue(result["ok"], result["stderr"])
        self.assertIsNone(result["output"]["value"])

    def test_a_list_nested_deeper_than_python_recurses_goes_to_its_json_file_whole(self):
        """A list nested 5,000 levels deep, which Python's parser reads and
        its recursion does not reach, is written whole, its NaN scrubbed."""
        result = self.run_code("    return json.loads('[' * 5000 + 'NaN' + ']' * 5000)\n")
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["kind"], "list")
        written = (self.scratch / result["output"]["file"]).read_text(encoding="utf-8")
        self.assertEqual(written, "[" * 5000 + "null" + "]" * 5000)


class TestFailures(ChildTestCase):

    def test_an_exception_is_reported_not_raised(self):
        result = self.run_code("    raise ValueError('boom')\n")
        self.assertFalse(result["ok"])
        self.assertIsNone(result["output"])
        self.assertIn("ValueError", result["stderr"])
        self.assertIn("boom", result["stderr"])

    def test_stdout_before_a_failure_is_kept(self):
        """Print-debugging is the main tool here, so it must survive the failure."""
        result = self.run_code("    print('got here')\n    raise RuntimeError('x')\n")
        self.assertFalse(result["ok"])
        self.assertEqual(result["stdout"], ["got here"])

    def test_a_syntax_error_is_reported(self):
        result = self.run_code("    return (\n")
        self.assertFalse(result["ok"])
        self.assertIn("SyntaxError", result["stderr"])

    def test_an_unstorable_return_value_is_reported(self):
        result = self.run_code("    return object()\n")
        self.assertFalse(result["ok"])
        self.assertIn("A node cannot hand on an object. Return a table", result["stderr"])

    def test_the_tripwire_fires_when_nothing_is_wired(self):
        result = self.run_code("    return input_0['x']\n")
        self.assertFalse(result["ok"])
        self.assertIn("reads `input_0`, but nothing arrived on input circle 0", result["stderr"])

    def test_code_that_reads_the_old_name_is_told_the_new_one(self):
        result = self.run_code("    return arg['x']\n")
        self.assertFalse(result["ok"])
        self.assertIn("reads `arg`, which Curio no longer defines", result["stderr"])

    def test_a_system_exit_in_node_code_does_not_escape(self):
        """BaseException, so a bare `except Exception` would miss it."""
        result = self.run_code("    raise SystemExit(1)\n")
        self.assertFalse(result["ok"])


class TestInputRebuilding(ChildTestCase):

    def test_no_input_gives_none(self):
        self.assertIsNone(child.rebuild_input({"kind": "none"}, self.scratch))

    def test_scalars_round_trip(self):
        for spec, expected in (
            ({"kind": "null"}, None),
            ({"kind": "bool", "value": True}, True),
            ({"kind": "int", "value": 5}, 5),
            ({"kind": "float", "value": 1.5}, 1.5),
            ({"kind": "str", "value": "s"}, "s"),
        ):
            with self.subTest(kind=spec["kind"]):
                self.assertEqual(child.rebuild_input(spec, self.scratch), expected)

    def test_json_input(self):
        (self.scratch / "in.json").write_text('{"a": 1}', encoding="utf-8")
        value = child.rebuild_input({"kind": "json", "file": "in.json"}, self.scratch)
        self.assertEqual(value, {"a": 1})

    def test_dataframe_input_reaches_user_code(self):
        frame = pd.DataFrame({"a": [1, 2, 3]})
        frame.to_parquet(self.scratch / "in.parquet")
        result = self.run_code(
            "    return int(input_0['a'].sum())\n",
            input={"kind": "dataframe", "file": "in.parquet",
                   "encoded_object_columns": []},
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["value"], 6)

    def test_geodataframe_input_keeps_geometry(self):
        gdf = gpd.GeoDataFrame(
            {"a": [1]}, geometry=[Point(1, 2)], crs="EPSG:4326"
        )
        gdf.to_parquet(self.scratch / "in.parquet")
        rebuilt = child.rebuild_input(
            {"kind": "geodataframe", "file": "in.parquet",
             "encoded_object_columns": []},
            self.scratch,
        )
        self.assertIsInstance(rebuilt, gpd.GeoDataFrame)
        self.assertEqual(rebuilt.crs, "EPSG:4326")

    def test_sequence_container_is_honoured(self):
        tuple_spec = {"kind": "sequence", "container": "tuple",
                      "items": [{"kind": "int", "value": 1}]}
        list_spec = {"kind": "sequence", "container": "list",
                     "items": [{"kind": "int", "value": 1}]}
        self.assertIsInstance(child.rebuild_input(tuple_spec, self.scratch), tuple)
        self.assertIsInstance(child.rebuild_input(list_spec, self.scratch), list)

    def test_mapping_input(self):
        spec = {"kind": "mapping", "items": {"k": {"kind": "int", "value": 2}}}
        self.assertEqual(child.rebuild_input(spec, self.scratch), {"k": 2})

    def test_two_circles_arrive_as_input_0_and_input_1(self):
        for name, values in (("in_0.parquet", [1]), ("in_1.parquet", [2])):
            pd.DataFrame({"a": values}).to_parquet(self.scratch / name)
        result = self.run_code(
            "    return int(input_0['a'][0]) + 10 * int(input_1['a'][0])\n",
            data_type="outputs",
            input_slots=[0, 1],
            input={
                "kind": "sequence", "container": "tuple",
                "items": [
                    {"kind": "dataframe", "file": "in_0.parquet",
                     "encoded_object_columns": []},
                    {"kind": "dataframe", "file": "in_1.parquet",
                     "encoded_object_columns": []},
                ],
            },
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["value"], 21)

    def test_a_tuple_on_one_circle_is_that_circles_input(self):
        result = self.run_code(
            "    return input_0[1]\n",
            input_slots=[0],
            input={"kind": "sequence", "container": "tuple",
                   "items": [{"kind": "int", "value": 1}, {"kind": "int", "value": 2}]},
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["value"], 2)


class TestCrossValidation(ChildTestCase):
    """The child writes descriptors; the parent validates them.

    If these two drift, every isolated node fails at the last step. Checking
    the child's real output against the parent's real validator is the cheapest
    way to catch that.
    """

    CASES = [
        "    return None\n",
        "    return True\n",
        "    return 7\n",
        "    return 1.5\n",
        "    return 'text'\n",
        "    return [1, 2]\n",
        "    return {'a': 1}\n",
        "    return pd.DataFrame({'a': [1]})\n",
        "    return (1, pd.DataFrame({'a': [1]}))\n",
    ]

    def test_every_serialized_output_passes_the_parents_validator(self):
        for code in self.CASES:
            with self.subTest(code=code.strip()):
                result = self.run_code(code)
                self.assertTrue(result["ok"], result["stderr"])
                # Must not raise: this is exactly what the supervisor does.
                validated = protocol.validate_payload(result["output"])
                self.assertEqual(validated["kind"], result["output"]["kind"])

    def test_the_whole_manifest_survives_a_json_round_trip(self):
        """The manifest is written with allow_nan=False, so this must hold."""
        for code in self.CASES:
            with self.subTest(code=code.strip()):
                manifest = self.run_code(code)
                raw = json.dumps(manifest, allow_nan=False)
                parsed = protocol.parse_child_result(raw, scratch_dir=self.scratch)
                self.assertTrue(parsed["ok"])

    def test_written_manifest_is_read_back_by_the_supervisor(self):
        from utk_curio.sandbox.isolation import supervisor

        manifest = self.run_code("    return 42\n")
        child.write_result(manifest, self.scratch)
        parsed = supervisor.read_child_manifest(self.scratch)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["output"]["value"], 42)

    def test_a_missing_manifest_is_a_clear_error(self):
        from utk_curio.sandbox.isolation import supervisor

        with self.assertRaises(supervisor.IsolatedExecutionError) as caught:
            supervisor.read_child_manifest(self.scratch)
        self.assertIn("killed", str(caught.exception))


class TestSessionImports(ChildTestCase):
    """Cross-node imports (#158) survive as replayed statements."""

    def test_top_level_imports_are_reported(self):
        result = self.run_code("    import math\n    return math.floor(2.7)\n")
        self.assertTrue(result["ok"], result["stderr"])
        self.assertIn("import math", result["imports"])

    def test_aliased_and_from_imports_are_reported_faithfully(self):
        result = self.run_code(
            "    import numpy as np\n"
            "    from shapely import wkt\n"
            "    return 1\n"
        )
        self.assertIn("import numpy as np", result["imports"])
        self.assertIn("from shapely import wkt", result["imports"])

    def test_a_failing_import_is_not_reported(self):
        """Only imports that actually worked may be replayed downstream."""
        result = self.run_code(
            "    try:\n"
            "        import definitely_not_a_real_module\n"
            "    except ImportError:\n"
            "        pass\n"
            "    return 1\n"
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["imports"], [])

    def test_a_guarded_import_is_not_hoisted(self):
        """Nested imports are conditional by intent; hoisting breaks that."""
        statements = child._hoisted_import_statements(
            "try:\n    import optional_thing\nexcept ImportError:\n    pass\n"
        )
        self.assertEqual(statements, [])

    def test_replayed_imports_are_visible_to_node_code(self):
        result = self.run_code(
            "    return int(np.mean([1, 2, 3]))\n",
            session_imports=["import numpy as np"],
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["value"], 2)

    def test_a_replayed_import_that_no_longer_resolves_is_skipped(self):
        """Recorded because it once worked; failing the node now would surprise."""
        result = self.run_code(
            "    return 1\n",
            session_imports=["import definitely_not_a_real_module"],
        )
        self.assertTrue(result["ok"], result["stderr"])

    def test_a_replayed_import_cannot_change_the_nodes_warning_filters(self):
        """A library that turns every warning on when it is imported
        (pythermalcomfort 3.9 calls ``warnings.simplefilter("always")`` in its
        utilities) is replayed into every later node of the session. Its filter
        must stay with the replay: the node keeps the filters it was forked
        with, here the zygote's ``ignore`` (#749)."""
        stub = "curio_stub_always_" + uuid.uuid4().hex
        stubs = self.scratch / "stubs"
        stubs.mkdir()
        (stubs / f"{stub}.py").write_text(
            "import warnings\nwarnings.simplefilter('always')\nREPLAYED = True\n", encoding="utf-8"
        )
        sys.path.insert(0, str(stubs))
        self.addCleanup(sys.path.remove, str(stubs))
        self.addCleanup(sys.modules.pop, stub, None)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            before = list(warnings.filters)
            result = self.run_code(
                "    import warnings\n"
                "    with warnings.catch_warnings(record=True) as caught:\n"
                "        warnings.warn('numpy.ndarray size changed, may indicate binary incompatibility',"
                " RuntimeWarning)\n"
                f"    return '%s %d' % ({stub}.REPLAYED, len(caught))\n",
                session_imports=[f"import {stub}"],
            )
            after = list(warnings.filters)
        self.assertTrue(result["ok"], result["stderr"])
        # The stub was replayed (its module reached the node), and the warning
        # it would have let through was not recorded.
        self.assertEqual(result["output"]["value"], "True 0")
        # Nor did its filter stay behind. (A library imported for the first
        # time while the node ran, numpy for one, may add filters of its own.)
        added = [f for f in after if f not in before]
        self.assertNotIn(("always", None, Warning, None, 0), added)

    def test_reported_imports_satisfy_the_protocol_validator(self):
        """They are replayed as code, so the validator must accept them."""
        result = self.run_code(
            "    import math\n    import numpy as np\n    return 1\n"
        )
        parsed = protocol.parse_child_result(json.dumps(result))
        self.assertEqual(sorted(parsed["imports"]), sorted(result["imports"]))


class TestDatasetPaths(ChildTestCase):

    def test_a_staged_dataset_resolves_to_the_scratch_copy(self):
        (self.scratch / "ds_0.parquet").write_bytes(b"payload")
        result = self.run_code(
            "    p = curio_data_path('my.dataset')\n"
            "    return open(p, 'rb').read().decode()\n",
            dataset_paths={"my.dataset": "ds_0.parquet"},
        )
        self.assertTrue(result["ok"], result["stderr"])
        self.assertEqual(result["output"]["value"], "payload")

    def test_an_unknown_dataset_id_raises_an_actionable_error(self):
        result = self.run_code(
            "    return curio_data_path('nope')\n", dataset_paths={}
        )
        self.assertFalse(result["ok"])
        self.assertIn("Data Catalog", result["stderr"])


class TestStoreHelpersAreNotReachable(unittest.TestCase):
    """Node code gets no store helper: an isolated node's namespace has none
    of them, so its code cannot read or write the artifact store by name,
    other sessions' artifacts among them. Nodes exchange data through their
    inputs and return values.
    """

    def test_no_store_helper_is_in_the_namespace(self):
        from utk_curio.sandbox.isolation import zygote

        template = zygote.build_namespace_template()
        for name in ("load_from_duckdb", "save_to_duckdb", "save_dataset_parquet"):
            self.assertNotIn(name, template)


class TestDeathDescriptions(unittest.TestCase):
    """An abnormal exit must produce something a data scientist can act on."""

    LIMITS = {"memory_mb": 4096, "cpu_seconds": 300}

    def describe(self, **kwargs):
        from utk_curio.sandbox.isolation import supervisor

        return supervisor.describe_child_death(
            wall_timeout=300, limits=self.LIMITS, **kwargs
        )

    def test_timeout_names_the_flag_to_raise(self):
        message = self.describe(exit_code=None, signal_number=9, timed_out=True)
        self.assertIn("--exec-timeout", message)
        self.assertIn("300s", message)

    def test_sigkill_points_at_memory(self):
        # The literal 9, not signal.SIGKILL: Windows has no such constant, and
        # a status reported by the zygote is a Linux signal number regardless
        # of what the parent platform happens to define.
        message = self.describe(exit_code=None, signal_number=9, timed_out=False)
        self.assertIn("memory", message)
        self.assertIn("4096", message)

    def test_sigxcpu_points_at_the_cpu_allowance(self):
        message = self.describe(exit_code=None, signal_number=24, timed_out=False)
        self.assertIn("CPU", message)

    def test_confinement_failure_is_explained(self):
        message = self.describe(exit_code=3, signal_number=None, timed_out=False)
        self.assertIn("confine", message)

    def test_an_unexpected_exit_code_still_says_something(self):
        message = self.describe(exit_code=42, signal_number=None, timed_out=False)
        self.assertIn("42", message)


class TestNoInputTripwire(unittest.TestCase):
    """The isolated path asks what the in-process one asks, through one module
    (``util/input_names.py``), by an AST walk (#273).

    #273 was fixed in ``worker.py`` but not here, so a node that merely spelled
    the letters of its input's name in a comment, a URL or an identifier was
    still refused on every deployment that runs isolated - which is the
    shipped image and any Linux ``--deploy`` instance. These guard the AST walk
    itself, so they run everywhere rather than only where a fork can be taken.
    """

    def test_a_loader_that_never_reads_an_input_is_not_refused(self):
        from utk_curio.sandbox.util.input_names import input_names_read, legacy_name_read

        code = (
            "    # pull the target layer, large extent, no upstream input needed\n"
            "    import geopandas as gpd\n"
            "    return gpd.read_file('https://example.org/x?margin=2&args=1&input_0=1')\n"
        )
        self.assertEqual(input_names_read(code), [])
        self.assertIsNone(legacy_name_read(code))

    def test_reading_an_input_or_an_old_name_is_caught(self):
        from utk_curio.sandbox.util.input_names import input_names_read, legacy_name_read

        self.assertEqual(input_names_read("    return input_0\n"), [0])
        self.assertEqual(legacy_name_read("    return arg\n"), "arg")
        self.assertEqual(legacy_name_read("    return input.head()\n"), "input")

    def test_binding_a_name_without_reading_it_is_not_refused(self):
        from utk_curio.sandbox.util.input_names import input_names_read, legacy_name_read

        self.assertEqual(input_names_read("    input_0 = 1\n    return 2\n"), [])
        self.assertIsNone(legacy_name_read("    arg = 1\n    return arg\n"))
        self.assertIsNone(legacy_name_read("    for arg in [1]:\n        pass\n    return 2\n"))

    def test_it_is_the_in_process_implementation(self):
        from utk_curio.sandbox.util import input_names

        self.assertIs(child.input_names, input_names)


class TestNoInputMessage(ChildTestCase):
    """Both paths say the same thing when a node reads an input and has none (#603).

    The in-process message was rewritten to name the likely causes and what
    to do about each; the isolated child kept the old sentence, so the same
    dataflow explained the same failure two different ways depending on how
    the server was started.
    """

    def test_the_isolated_message_is_the_in_process_one(self):
        from utk_curio.sandbox.app import worker

        worker._worker_init()
        code = "    return input_0['sp_units']\n"

        isolated = self.run_code(code)
        in_process = worker.execute_code(
            code,
            file_path='',
            node_type='PYTHON_COMPUTATION',
            data_type='',
            session_id=None,
        )

        self.assertFalse(isolated["ok"])
        isolated_line = isolated["stderr"].strip().splitlines()[-1]
        in_process_line = in_process["stderr"].strip().splitlines()[-1]
        self.assertTrue(in_process_line.startswith("RuntimeError: "), in_process_line)
        self.assertEqual(isolated_line, in_process_line)


class TestNumbaCachesInTheScratchDirectory(unittest.TestCase):
    """A forked child points numba's cache at its own scratch directory.

    numba refuses to import a library that compiles with ``cache=True`` when it
    can write neither beside the library nor under HOME, which is where an
    execution user stands. ``live/test_exec_user_boundary.py`` imports such a
    library, pythermalcomfort, as that user.
    """

    def setUp(self):
        # Whether or not this process has imported numba, a test sees no numba
        # config unless it plants one, and a real one keeps its CACHE_DIR.
        for patch in (unittest.mock.patch.dict(sys.modules), unittest.mock.patch.dict(os.environ)):
            patch.start()
            self.addCleanup(patch.stop)
        sys.modules.pop("numba.core.config", None)
        os.environ.pop("NUMBA_CACHE_DIR", None)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = scratch.name
        self.cache_dir = os.path.join(self.scratch, "numba-cache")

    def test_the_cache_folder_is_in_the_scratch_directory(self):
        child.point_numba_at_scratch(self.scratch)
        self.assertEqual(os.environ["NUMBA_CACHE_DIR"], self.cache_dir)

    def test_a_numba_already_imported_is_told_too(self):
        config = types.SimpleNamespace(CACHE_DIR="")
        sys.modules["numba.core.config"] = config
        child.point_numba_at_scratch(self.scratch)
        self.assertEqual(config.CACHE_DIR, self.cache_dir)

    def test_main_points_it_there_before_the_node_runs(self):
        seen = []

        def run_node(request, namespace_factory):
            seen.append(os.environ.get("NUMBA_CACHE_DIR"))
            return {"ok": True, "stdout": [], "stderr": "", "output": None, "imports": []}

        with unittest.mock.patch.object(child, "confine"), \
                unittest.mock.patch.object(child, "run_node", side_effect=run_node), \
                unittest.mock.patch.object(child, "write_result"), \
                unittest.mock.patch.object(child.os, "_exit", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                child.main({"scratch_dir": self.scratch, "code": ""}, dict)
        self.assertEqual(seen, [self.cache_dir])


if __name__ == "__main__":
    unittest.main()
