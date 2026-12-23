"""The e2e suite splits between the utk GPU runner and the CPU runners (runner_split).

Two things must hold for the split to be safe. The WebGPU tests land on utk,
the only runner with hardware WebGPU. And no test is lost: every collected test
runs on exactly one runner, and within the CPU runners on exactly one shard. The
last class checks that on the real suite, through pytest's own collection, with
the options CI runs it with: the parts add up to the suite, what shares a
session stays on one part, a part holds only tests that will run, and what a
kind of stack leaves out (stacks.py) is recorded, and run by another or known
to run nowhere.
"""

import importlib.util
import json
import re
import sys
import tempfile
import unittest.mock
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

from utk_curio.backend.tests import parts
from utk_curio.backend.tests._support import collection
from utk_curio.backend.tests.test_frontend import fixtures, runner_split, stacks

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "utk_curio" / "backend"
EXAMPLES = REPO / "docs" / "examples"
DATAFLOWS = EXAMPLES / "dataflows"
E2E = Path(__file__).resolve().parent / "test_frontend"


class ClassificationTest(unittest.TestCase):
    def test_an_autark_dataflow_needs_webgpu(self):
        self.assertTrue(runner_split.dataflow_needs_webgpu(str(DATAFLOWS / "autk-map.json")))
        self.assertTrue(runner_split.dataflow_needs_webgpu(
            str(EXAMPLES / "07-autark-gpu-shader.json")))

    def test_a_packages_autark_node_needs_webgpu_with_no_word_of_it_in_the_dataflow(self):
        """Media's Mosaic Map is an Autark node by what its template declares:
        neither its type nor its document names Autark or WebGPU. Mosaic
        Rasters, a code node of the same package, needs neither."""
        document = (REPO / "packages" / "curio.media@1" / "sources" / "mosaic-map.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            def dataflow(name, node_type):
                path = Path(folder) / name
                nodes = [{"id": "map", "type": node_type, "content": document}]
                path.write_text(json.dumps({"dataflow": {"nodes": nodes}}), encoding="utf-8")
                self.assertIsNone(runner_split.WEBGPU_RE.search(path.read_text(encoding="utf-8")))
                return str(path)

            for name, node_type in (("bare.json", "curio.media/mosaic-map"), ("major.json", "curio.media/mosaic-map@1")):
                self.assertTrue(runner_split.dataflow_needs_webgpu(dataflow(name, node_type)), node_type)
            self.assertFalse(runner_split.dataflow_needs_webgpu(dataflow("code.json", "curio.media/mosaic-rasters@1")))
        self.assertTrue(runner_split.dataflow_needs_webgpu(
            str(EXAMPLES / "18-storage-orthorectified-imagery.json")))

    def test_a_vega_dataflow_does_not(self):
        self.assertFalse(runner_split.dataflow_needs_webgpu(str(DATAFLOWS / "vega.json")))
        self.assertFalse(runner_split.dataflow_needs_webgpu(
            str(EXAMPLES / "01-vega-lite-chained-transforms.json")))

    def test_an_unreadable_dataflow_stays_on_utk(self):
        self.assertTrue(runner_split.dataflow_needs_webgpu(str(DATAFLOWS / "missing.json")))
        self.assertTrue(runner_split.dataflow_runs_torch(str(DATAFLOWS / "missing.json")))

    def test_a_dataflow_whose_code_runs_torch_needs_the_gpu_runner(self):
        """Its torch runs on CUDA in the GPU runner's container, and on the CPU
        anywhere else, whether or not the dataflow has an Autark node."""
        for example in ("27-pytorch-shape-classifier.json", "28-pytorch-training-on-the-gpu.json",
                        "29-pytorch-street-photos.json", "30-pytorch-sidewalk-clusters.json"):
            self.assertTrue(runner_split.dataflow_runs_torch(str(EXAMPLES / example)), example)
            self.assertTrue(runner_split.dataflow_needs_the_gpu(str(EXAMPLES / example)), example)
        self.assertFalse(runner_split.dataflow_needs_webgpu(str(EXAMPLES / "28-pytorch-training-on-the-gpu.json")))
        self.assertFalse(runner_split.dataflow_runs_torch(str(EXAMPLES / "10-street-vision-cv-analysis.json")))
        self.assertFalse(runner_split.dataflow_needs_the_gpu(str(DATAFLOWS / "vega.json")))

    def test_the_import_is_what_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            def dataflow(name, code):
                path = Path(folder) / name
                path.write_text('{"dataflow": {"nodes": [{"content": %s}]}}' % json.dumps(code), encoding="utf-8")
                return str(path)

            self.assertTrue(runner_split.dataflow_runs_torch(dataflow("a.json", "import torch\nreturn 1")))
            self.assertTrue(runner_split.dataflow_runs_torch(
                dataflow("b.json", "import torch.nn.functional as F\nreturn 1")))
            self.assertTrue(runner_split.dataflow_runs_torch(dataflow("c.json", "from torchvision import io")))
            self.assertFalse(runner_split.dataflow_runs_torch(dataflow("d.json", "# a torch lit the way\nreturn 1")))
            self.assertFalse(runner_split.dataflow_runs_torch(dataflow("e.json", "import torchaudio_like")))

    def test_a_torch_workflow_runs_on_utk(self):
        def case(workflow):
            return SimpleNamespace(
                get_closest_marker=lambda name: None,
                module=SimpleNamespace(__name__="utk_curio.backend.tests.test_frontend.test_workflows"),
                callspec=SimpleNamespace(params={"loaded_workflow": str(EXAMPLES / workflow)}),
            )

        self.assertTrue(runner_split.item_needs_webgpu(case("29-pytorch-street-photos.json")))
        self.assertFalse(runner_split.item_needs_webgpu(case("16-simple-view-tables-and-images.json")))

    def test_the_sam3_examples_run_on_the_gpu_runner_and_not_on_the_isolated_stack(self):
        """Examples 31 and 33 run SAM 3 in its package's modules, Track Objects
        and Segment Images, so no node's code imports torch itself: their
        Autark maps are what put them on the GPU runner, where SAM 3 runs on
        CUDA. The isolated stack, a CPU runner's, whose browser has no WebGPU,
        does not run them: its list is the workflow's alone, which the unit
        suites' container does not hold, so the Jest suite checks it
        (ciIsolatedWorkflows.test.ts)."""
        for name in ("31-sideseeing-objects-along-a-walk.json", "33-sideseeing-frames-segments-blocks.json"):
            with self.subTest(example=name):
                example = EXAMPLES / name
                self.assertTrue(runner_split.dataflow_needs_webgpu(str(example)))
                self.assertFalse(runner_split.dataflow_runs_torch(str(example)))
                item = SimpleNamespace(
                    get_closest_marker=lambda name: None,
                    module=SimpleNamespace(__name__="utk_curio.backend.tests.test_frontend.test_workflows"),
                    callspec=SimpleNamespace(params={"loaded_workflow": str(example)}),
                )
                self.assertTrue(runner_split.item_needs_webgpu(item))

    def test_a_walk_needs_webgpu_through_its_example_or_its_script(self):
        def plain(ctx):
            ctx.capture("canvas")

        def drives_the_gpu(ctx):
            ctx.page.evaluate("() => navigator.gpu")

        self.assertTrue(runner_split.walk_needs_webgpu(
            SimpleNamespace(example="07-autark-gpu-shader.json", run=plain)))
        self.assertTrue(runner_split.walk_needs_webgpu(
            SimpleNamespace(example=None, run=drives_the_gpu)))
        self.assertFalse(runner_split.walk_needs_webgpu(
            SimpleNamespace(example="01-vega-lite-chained-transforms.json", run=plain)))

    def test_a_shipped_scenario_drop_runs_where_its_dataflow_needs(self):
        def drop(dataflow):
            return SimpleNamespace(
                get_closest_marker=lambda name: None,
                module=SimpleNamespace(
                    __name__="utk_curio.backend.tests.test_frontend.test_shipped_scenario_drops_e2e"),
                callspec=SimpleNamespace(params={"dataflow": dataflow, "scenario": "s"}),
            )

        self.assertTrue(runner_split.item_needs_webgpu(
            drop("docs/examples/06-back-bay-road-sunlight.json")))
        # Each quad-cities-flood-vulnerability scenario maps its depth on an Autark map.
        self.assertTrue(runner_split.item_needs_webgpu(
            drop("docs/examples/dataflows/quad-cities-flood-vulnerability.json")))
        self.assertFalse(runner_split.item_needs_webgpu(
            drop("docs/examples/dataflows/scenarios.json")))

    def test_a_test_that_needs_the_parallel_stack_is_on_utk(self):
        marked = SimpleNamespace(
            get_closest_marker=lambda name: object() if name == "needs_parallel" else None)
        self.assertTrue(runner_split.item_needs_webgpu(marked))

    def test_the_shipped_autark_walks_are_on_utk(self):
        from utk_curio.backend.tests.test_frontend.walkthroughs import WALKTHROUGHS

        by_slug = {w.slug: w for w in WALKTHROUGHS}
        self.assertTrue(runner_split.walk_needs_webgpu(by_slug["autark-without-webgpu-says-so"]))


class SelectionTest(unittest.TestCase):
    @staticmethod
    def items(*groups_and_gpu):
        made = []
        for group, gpu in groups_and_gpu:
            item = SimpleNamespace(nodeid=group, group=group, gpu=gpu)
            made.append(item)
        return made

    def setUp(self):
        patches = [
            unittest.mock.patch.object(runner_split, "item_needs_webgpu", lambda i: i.gpu),
            unittest.mock.patch.object(runner_split, "part_key", lambda i: i.group),
            unittest.mock.patch.object(runner_split, "item_key", lambda i: i.nodeid),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_runners_partition_the_suite(self):
        items = self.items(("a", True), ("b", False), ("c", False), ("d", True))
        utk, _ = runner_split.select(items, "utk", None)
        desktop, _ = runner_split.select(items, "desktop", None)
        self.assertEqual({i.group for i in utk}, {"a", "d"})
        self.assertEqual({i.group for i in desktop}, {"b", "c"})

    def test_shards_partition_a_runner_and_balance_it(self):
        items = self.items(*[(f"g{n}", False) for n in range(10)])
        durations = {f"g{n}": float(10 - n) for n in range(10)}
        seen, loads = [], []
        for k in range(1, 4):
            kept, _ = runner_split.select(items, "desktop", f"{k}/3", durations)
            seen += [i.group for i in kept]
            loads.append(sum(durations[i.group] for i in kept))
        self.assertEqual(sorted(seen), sorted(i.group for i in items))
        self.assertLessEqual(max(loads) - min(loads), max(durations.values()))

    def test_a_group_of_tests_costs_their_sum_on_one_part(self):
        """Three short tests that share a group outweigh one longer test."""
        items = [SimpleNamespace(nodeid=f"t{n}", group="shared", gpu=False) for n in range(3)]
        items += [SimpleNamespace(nodeid="long", group="long", gpu=False),
                  SimpleNamespace(nodeid="short", group="short", gpu=False)]
        durations = {"t0": 5.0, "t1": 5.0, "t2": 5.0, "long": 12.0, "short": 2.0}
        first, _ = runner_split.select(items, "desktop", "1/2", durations)
        second, _ = runner_split.select(items, "desktop", "2/2", durations)
        self.assertEqual([i.nodeid for i in first], ["t0", "t1", "t2"])
        self.assertEqual([i.nodeid for i in second], ["long", "short"])

    def test_a_bad_setting_is_refused(self):
        with self.assertRaises(ValueError):
            runner_split.select([], "gpu", None)
        # Every stack serves collaboration, so no runner of its own is left.
        with self.assertRaises(ValueError):
            runner_split.select([], "collab", None)
        with self.assertRaises(ValueError):
            runner_split.parse_shard("4/3")
        with self.assertRaises(ValueError):
            runner_split.parse_shard("two")


def _item(module_file, name, cls=None, fixturenames=(), group=None):
    """A collected e2e item as part_key reads it."""
    module = Path(module_file).stem
    marker = SimpleNamespace(kwargs={}, args=(group or module,))
    nodeid = f"tests/test_frontend/{module}.py::" + (f"{cls.__name__}::" if cls else "") + name
    return SimpleNamespace(
        nodeid=nodeid, cls=cls, fixturenames=list(fixturenames),
        module=SimpleNamespace(__name__=f"utk_curio.backend.tests.test_frontend.{module}",
                               __file__=str(module_file)),
        get_closest_marker=lambda marker_name: marker if marker_name == "xdist_group" else None)


class PartKeyTest(unittest.TestCase):
    """What a CPU part keeps together: one test, unless it shares a session or a server."""

    PLAIN = E2E / "test_monitor_page_e2e.py"

    def test_a_test_that_gets_the_reset_is_a_group_of_its_own(self):
        item = _item(self.PLAIN, "test_polls[chromium]")
        self.assertEqual(runner_split.part_key(item),
                         "tests.test_frontend.test_monitor_page_e2e::test_polls[chromium]")
        self.assertEqual(runner_split.part_key(item), parts.item_key(item))

    def test_a_shared_session_class_keeps_its_xdist_group(self):
        for name in fixtures._SHARED_SESSION_CLASSES:
            shared = type(name, (), {})
            item = _item(self.PLAIN, "test_one[chromium]", cls=shared, group="its-group")
            self.assertEqual(runner_split.part_key(item), "its-group", name)

    def test_a_workflow_class_keeps_its_workflow_group(self):
        plain = type("TestOther", (), {})
        for fixture in ("loaded_workflow", "workflow_page"):
            item = _item(self.PLAIN, "test_one[vega.json-chromium]", cls=plain,
                         fixturenames=["page", fixture], group="wf-vega.json")
            self.assertEqual(runner_split.part_key(item), "wf-vega.json", fixture)

    def test_a_module_with_a_fixture_of_its_own_stays_whole(self):
        for module in ("test_dashboard_standalone_e2e", "test_spa_deep_link_e2e"):
            item = _item(E2E / f"{module}.py", "test_one[chromium]", group="anything")
            self.assertEqual(runner_split.part_key(item), module)

    def test_a_fixture_that_outlives_one_test_is_read_from_the_source(self):
        self.assertTrue(runner_split.module_keeps_a_fixture(str(E2E / "test_dashboard_standalone_e2e.py")))
        self.assertTrue(runner_split.module_keeps_a_fixture(str(E2E / "test_spa_deep_link_e2e.py")))
        self.assertFalse(runner_split.module_keeps_a_fixture(str(self.PLAIN)))
        with tempfile.TemporaryDirectory() as folder:
            cases = {
                "in_a_class": ("class TestX:\n    @pytest.fixture(scope='class')\n"
                               "    def session(self):\n        return 1\n", True),
                "session": "@fixture(scope='session')\ndef server():\n    return 1\n",
                "function": ("@pytest.fixture(scope='function')\ndef page():\n    return 1\n"
                             "@pytest.fixture\ndef other():\n    return 2\n", False),
            }
            for name, case in cases.items():
                source, expected = case if isinstance(case, tuple) else (case, True)
                path = Path(folder) / f"test_{name}.py"
                path.write_text("import pytest\nfrom pytest import fixture\n" + source, encoding="utf-8")
                self.assertIs(runner_split.module_keeps_a_fixture(str(path)), expected, name)


#: A workflow test's parameter: the dataflow's file name, then the browser.
WORKFLOW_ID = re.compile(r"\[(?P<workflow>[^\[\]]+\.json)-chromium\]$")


def _never_run():
    """scripts/ci_never_run.py, for the tests it knows run nowhere."""
    spec = importlib.util.spec_from_file_location("_scripts_ci_never_run", REPO / "scripts" / "ci_never_run.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class NoTestIsLostTest(unittest.TestCase):
    """The real e2e suite: every test on exactly one runner and one shard.

    Collected as CI runs it (scripts/test.sh passes --with-examples), in as
    many desktop parts as CI's matrix has, against a stack with accounts and
    against test-isolated's, without them, with no opt-in suite (stacks.py).
    """

    SHARDS = parts.E2E_DESKTOP_PARTS

    #: What a filtered listing's -k names: a test that exists once, and that no
    #: marker keeps from a stack with accounts.
    FILTER = "test_share_link_opens_read_only"

    #: The test only test-isolated's stack runs (marked no_accounts).
    ISOLATED_ONLY = "test_share_link_save_fork"

    #: A -k that selects both of those tests, as the start of each name.
    BOTH = "test_share_link"

    @staticmethod
    def command(*args, **env):
        """The collection of the CI job whose environment adds *env*, as (argv, env).

        PYTEST_ADDOPTS cleared: CI's points at the unit suite's own JUnit
        file, beside which a collection would write its record of what it
        deselected (stacks.py).
        """
        return ([sys.executable, "-m", "pytest", "tests/test_frontend", "--collect-only", "-q",
                 "-p", "no:cacheprovider", "--with-examples", *args],
                {"PYTHONPATH": str(REPO), "PYTEST_ADDOPTS": "",
                 "CURIO_E2E_RUNNER": "", "CURIO_E2E_PART": "", "CURIO_UNIT_PART": "",
                 stacks.STACK: "", **{variable: "" for variable in stacks.OPT_IN.values()}, **env})

    @classmethod
    def collect(cls, *args, **env):
        argv, environ = cls.command(*args, **env)
        return collection.collect(argv, BACKEND, environ)

    @classmethod
    def setUpClass(cls):
        # The whole suite, utk's share, the suite on test-isolated's stack,
        # every desktop part, and the listing of every job a filtered CI run
        # makes (CURIO_LIST_PARTS, both runners at once), without a -k and with
        # two (a re-mint's filter, and one that also selects the test only
        # test-isolated runs), several at once (_support/collection.py).
        # The whole suite's run and test-isolated's write beside their JUnit
        # what they deselected, and why.
        with tempfile.TemporaryDirectory() as folder:
            junit = {kind: Path(folder) / kind / "e2e.xml" for kind in ("accounts", "isolated")}
            everything, utk, isolated, *shards, listed, filtered, with_fork = collection.collect_each(
                [cls.command("--junitxml", str(junit["accounts"])),
                 cls.command(CURIO_E2E_RUNNER="utk"),
                 cls.command("--junitxml", str(junit["isolated"]), **{stacks.STACK: "isolated"})]
                + [cls.command(CURIO_E2E_RUNNER="desktop", CURIO_E2E_PART=f"{k}/{cls.SHARDS}")
                   for k in range(1, cls.SHARDS + 1)],
                BACKEND, listings=[cls.command(), cls.command("-k", cls.FILTER), cls.command("-k", cls.BOTH)])
            cls.records = {kind: json.loads(path.with_name("e2e.deselected.json").read_text(encoding="utf-8"))
                           for kind, path in junit.items()}
        cls.everything, cls.utk, cls.isolated, cls.shards = everything, utk, isolated, shards
        cls.listed, cls.filtered, cls.with_fork = listed, filtered, with_fork

    @staticmethod
    def keys(nodeids):
        return sorted(parts.case_key(*parts.nodeid_address(nodeid)) for nodeid in nodeids)

    def test_the_listing_names_what_each_job_runs(self):
        """What build-image lists for a filtered run is what test-gpu and each
        desktop part then run, and, under test-isolated, the tests that only
        test-isolated's stack runs."""
        jobs = ["test-gpu", "test-isolated", *(f"e2e-desktop-{k}" for k in range(1, self.SHARDS + 1))]
        self.assertEqual(sorted(self.listed), sorted(jobs))
        self.assertEqual(sorted(self.listed["test-gpu"]), self.keys(self.utk))
        for k, shard in enumerate(self.shards, 1):
            self.assertEqual(sorted(self.listed[f"e2e-desktop-{k}"]), self.keys(shard), k)
        self.assertTrue(self.isolated, "nothing selected on test-isolated's stack")
        self.assertEqual(sorted(self.listed["test-isolated"]),
                         sorted(set(self.keys(self.isolated)) - set(self.keys(self.everything))))

    def test_a_listing_with_a_keyword_names_no_test_under_test_isolated(self):
        """A filtered re-mint starts no test-isolated, and the plugin draws its
        list of the tests only that stack runs from the tests as collected,
        before pytest applies its -k (stacks.py), so the listing a -k makes
        names none there, whether or not the filter would select one (the next
        test): a test the filter never chose would fail the report. The other
        jobs' lists follow the filter, and the listing without a -k names the
        test only test-isolated runs."""
        self.assertTrue(any(self.ISOLATED_ONLY in key for key in self.listed["test-isolated"]),
                        "the listing without a -k does not name the test only test-isolated runs")
        named = [nodeid for nodeid in self.everything if self.FILTER in nodeid]
        self.assertEqual(len(named), 1, f"{self.FILTER} is not the name of exactly one e2e test")
        self.assertEqual(sorted(self.filtered), sorted(self.listed), "the listing with a -k lists other jobs")
        self.assertEqual(self.filtered["test-isolated"], [])
        chosen = sorted(key for job, keys in self.filtered.items() if job != "test-isolated" for key in keys)
        self.assertEqual(chosen, self.keys(named), "the other jobs' lists do not follow the -k")

    def test_a_keyword_that_selects_the_test_only_test_isolated_runs_lists_it_in_no_job(self):
        """A -k that selects the test only test-isolated runs, and another, lists
        the other in a job and the first in none.

        A re-mint starts no test-isolated, so nothing is expected of a selected
        test only that stack runs: the check passes such a filter, and one that
        selects only that test selects no test (scripts/ci_selected_tests.py).
        Listing the test would fail every broad filter, such as "not vega", on a
        test no re-mint can run.
        """
        self.assertIn(self.BOTH, self.ISOLATED_ONLY)
        self.assertIn(self.BOTH, self.FILTER)
        fork = [key for key in self.listed["test-isolated"] if self.ISOLATED_ONLY in key]
        self.assertEqual(len(fork), 1, f"the listing without a -k does not name {self.ISOLATED_ONLY} once")
        named = [nodeid for nodeid in self.everything if self.FILTER in nodeid]
        self.assertEqual(len(named), 1, f"{self.FILTER} is not the name of exactly one e2e test")
        self.assertEqual(sorted(self.with_fork), sorted(self.listed), "the listing with a -k lists other jobs")
        self.assertEqual(self.with_fork["test-isolated"], [])
        chosen = [key for keys in self.with_fork.values() for key in keys]
        self.assertNotIn(fork[0], chosen, "the listing names a test no re-mint can run")
        self.assertIn(self.keys(named)[0], chosen, "the listing does not name the other test the -k selects")

    def test_what_a_run_leaves_out_is_recorded_and_runs_elsewhere_or_is_known(self):
        """Beside its JUnit a run writes every e2e test it deselected, each with
        its reasons (stacks.py), which scripts/ci_never_run.py reads. Both kinds
        of stack select and record the same whole suite, and the tests neither
        runs, but those outside every CI run (NOT_APPLICABLE), are the e2e tests
        ci_never_run.py knows run nowhere."""
        accounts, isolated = self.records["accounts"], self.records["isolated"]
        self.assertEqual((accounts["stack"], isolated["stack"]), ("", "isolated"))
        suites = []
        for nodeids, record in ((self.everything, accounts), (self.isolated, isolated)):
            ran, left_out = set(self.keys(nodeids)), record["deselected"]
            self.assertFalse(ran & set(left_out), "a test both selected and recorded as deselected")
            # Neither collection passes a -k, a runner or a part, so every test
            # it drops has a named reason. "other" is how a drop that the
            # plugin cannot name is recorded (Selection.reasons).
            unnamed = sorted(test for test, reasons in left_out.items() if reasons == ["other"])
            self.assertEqual(unnamed, [], "tests left out by something the plugin cannot name")
            suites.append(ran | set(left_out))
        self.assertEqual(suites[0], suites[1], "the two kinds of stack collect different suites")
        nowhere = sorted(test for test in set(accounts["deselected"]) & set(isolated["deselected"])
                         if not all(set(record["deselected"][test]) & set(stacks.NOT_APPLICABLE)
                                    for record in (accounts, isolated)))
        known = sorted(test for test in _never_run().KNOWN if test.startswith("tests.test_frontend."))
        self.assertEqual(nowhere, known)

    def test_a_listing_of_one_runner_names_only_its_job(self):
        """test-gpu lists its own share before it starts a stack (CURIO_E2E_RUNNER=utk)."""
        argv, env = self.command(CURIO_E2E_RUNNER="utk")
        listed = collection.list_parts(argv, BACKEND, env)
        self.assertEqual(listed, {"test-gpu": self.listed["test-gpu"]})

    def test_every_test_runs_on_exactly_one_runner_and_shard(self):
        everything, utk, shards = self.everything, self.utk, self.shards
        placed = utk + [nodeid for shard in shards for nodeid in shard]
        self.assertEqual(sorted(placed), sorted(everything),
                         "the runners and shards do not add up to the whole suite")
        self.assertEqual(len(placed), len(set(placed)), "a test would run twice")
        self.assertTrue(utk, "nothing selected for the GPU runner")
        self.assertTrue(all(shards), "an empty desktop shard")
        # Every stack serves collaboration: its e2e runs on the desktop parts.
        desktop = [nodeid for shard in shards for nodeid in shard]
        for module in ("test_collaboration_editors_e2e.py::", "test_collaboration_doc_e2e.py::",
                       "test_people_in_the_dock_e2e.py::"):
            self.assertTrue(any(module in nodeid for nodeid in desktop),
                            f"no desktop part runs {module.rstrip(':')}")
        # The modules --with-examples adds are in the check.
        self.assertTrue(any("test_shipped_scenario_drops_e2e.py::" in nodeid for nodeid in placed))

    def test_what_shares_a_session_stays_on_one_part(self):
        """A shared-session class, a workflow's class-scoped page (wf-*) and a
        module with a fixture of its own each run whole on one desktop part."""
        where = defaultdict(set)
        for k, shard in enumerate(self.shards, 1):
            for nodeid in shard:
                path, *names = nodeid.split("::")
                module = Path(path).stem
                workflow = WORKFLOW_ID.search(nodeid)
                if len(names) > 1 and names[0] in fixtures._SHARED_SESSION_CLASSES:
                    if workflow:
                        where[("workflow", workflow["workflow"])].add(k)
                    else:
                        where[("class", module, names[0])].add(k)
                if runner_split.module_keeps_a_fixture(str(E2E / f"{module}.py")):
                    where[("module", module)].add(k)
        spread = {unit: sorted(ks) for unit, ks in where.items() if len(ks) > 1}
        self.assertEqual(spread, {}, "split across desktop parts")
        kinds = {unit[0] for unit in where}
        self.assertEqual(kinds, {"workflow", "class", "module"}, "a kind of group the check never saw")
        self.assertIn(("module", "test_dashboard_standalone_e2e"), where)
        self.assertIn(("module", "test_spa_deep_link_e2e"), where)

    def test_a_part_holds_only_tests_that_will_run(self):
        """The split comes after pytest's -k and -m deselection.

        A test the whole-suite split puts in the last part, selected alone by
        -k, is then the whole run, so the first part holds it. Split before
        deselection, it would stay in the last part and the first would be empty.
        """
        last = self.shards[-1]
        candidates = []
        for nodeid in last:
            name = nodeid.split("::")[-1].split("[")[0]
            if re.fullmatch(r"test_\w+", name) and sum(name in other for other in self.everything) == 1:
                candidates.append((nodeid, name))
        self.assertTrue(candidates, "no test in the last part has a name of its own")
        nodeid, name = candidates[0]
        first = self.collect("-k", name, CURIO_E2E_RUNNER="desktop", CURIO_E2E_PART=f"1/{self.SHARDS}")
        self.assertEqual(first, [nodeid])


if __name__ == "__main__":
    unittest.main()
