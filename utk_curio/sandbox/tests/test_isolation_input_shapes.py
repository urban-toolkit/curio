"""The isolated path accepts every input shape the in-process path does.

A bundle of several inputs (an ``outputs`` value) reaches a code node in two
shapes, both documented on ``worker._expand_outputs_wrapper``:

* **live** -- a list literal of ``{'path': id}`` dicts.
* **reloaded** -- when the upstream bundle was persisted (a project save,
  or the JS-node round trip through DuckDB), the node receives a single bare ref
  to the stored ``{'dataType': 'outputs', 'data': [refs]}`` envelope.

``_build_input_spec`` handled only the first. It read the second as Python,
so an artifact id like ``1787698132616_820e772c`` -- a decimal literal
followed by a name -- raised ``SyntaxError: invalid decimal literal`` and the
node failed before running. Found by the isolated CI job running Merge.json
(now multi-input.json), which no unit test covered.

Run:  pytest utk_curio/sandbox/tests/test_isolation_input_shapes.py -v
"""

import unittest.mock

from utk_curio.sandbox.isolation import runner

LIVE = "[{'path': 'a1'}, {'path': 'b2'}]"
RELOADED = "1787698132616_820e772c"


class TestParseOutputsRefs(unittest.TestCase):
    """Which shape is this? Answered without touching the store."""

    def test_a_list_literal_is_a_list_of_refs(self):
        self.assertEqual(
            runner._parse_outputs_refs(LIVE),
            [{"path": "a1"}, {"path": "b2"}],
        )

    def test_a_bare_artifact_id_is_not(self):
        """The regression: read as Python, this used to raise SyntaxError."""
        self.assertIsNone(runner._parse_outputs_refs(RELOADED))

    def test_an_id_that_looks_like_a_number_is_not_evaluated(self):
        """Ids are digits and underscores; Python reads those as literals."""
        for art_id in ("1787698132616_820e772c", "123_456", "1e5_abc"):
            with self.subTest(art_id=art_id):
                self.assertIsNone(runner._parse_outputs_refs(art_id))

    def test_whitespace_does_not_hide_a_list(self):
        self.assertEqual(runner._parse_outputs_refs("  ['a1']  "), ["a1"])

    def test_the_inputs_gathered_on_one_circle_are_a_list_in_the_list(self):
        """As a Data Pool or a Simple View of several hands them on, in the
        list a request carries and in its text."""
        gathered = [{"dataType": "outputs", "data": [{"path": "a1"}, {"path": "b2"}]}, {"path": "c3"}]
        for sent in (gathered, str(gathered)):
            with self.subTest(sent=type(sent).__name__):
                self.assertEqual(runner._parse_outputs_refs(sent), [[{"path": "a1"}, {"path": "b2"}], {"path": "c3"}])

    def test_empty_input_is_not_a_list(self):
        self.assertIsNone(runner._parse_outputs_refs(""))
        self.assertIsNone(runner._parse_outputs_refs(None))


class TestBuildInputSpec(unittest.TestCase):
    """Each shape reaches the staging call the in-process path would make."""

    def setUp(self):
        # Patch the attribute on the package, not sys.modules: the function
        # under test does `from utk_curio.sandbox.util import staging`, which
        # reads the attribute once the package is imported, so a sys.modules
        # entry is ignored whenever another test imported it first.
        from utk_curio.sandbox import util

        self.staging = unittest.mock.MagicMock()
        patcher = unittest.mock.patch.object(util, "staging", self.staging)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_live_shape_stages_the_list(self):
        runner._build_input_spec(LIVE, "outputs", "/scratch", "s1")

        self.staging.stage_outputs_list.assert_called_once_with(
            [{"path": "a1"}, {"path": "b2"}], "/scratch", session_id="s1", saved_paths=None
        )

    def test_the_saved_outputs_a_run_names_reach_staging(self):
        saved = {"a1": {"path": "/store/a1.parquet", "dataType": "dataframe"}}

        runner._build_input_spec(LIVE, "outputs", "/scratch", "s1", saved)

        self.staging.stage_outputs_list.assert_called_once_with(
            [{"path": "a1"}, {"path": "b2"}], "/scratch", session_id="s1", saved_paths=saved
        )

    def test_a_reloaded_ref_with_no_row_for_this_session_is_staged_as_a_saved_output(self):
        """After a reopen under a new sign-in the store has no row this session
        may read: the ref is a saved output, staged from its own file."""
        self.staging.read_outputs_wrapper.side_effect = KeyError(RELOADED)
        saved = {RELOADED: {"path": "/store/data/bundle.json", "dataType": "outputs"}}

        runner._build_input_spec(RELOADED, "outputs", "/scratch", "s1", saved)

        self.staging.stage_input.assert_called_once_with(
            RELOADED, "/scratch", session_id="s1", slot="in_0", saved_paths=saved
        )

    def test_the_reloaded_shape_is_expanded_then_staged(self):
        """The child must get the per-slot list, not the wrapper dict.

        Staging the envelope as a plain artifact would hand user code the
        wrapper object -- the exact bug _expand_outputs_wrapper prevents
        in-process ("input_0 is not iterable").
        """
        self.staging.read_outputs_wrapper.return_value = [{"path": "a1"}]

        runner._build_input_spec(RELOADED, "outputs", "/scratch", "s1")

        self.staging.read_outputs_wrapper.assert_called_once_with(
            RELOADED, session_id="s1"
        )
        self.staging.stage_outputs_list.assert_called_once_with(
            [{"path": "a1"}], "/scratch", session_id="s1", saved_paths=None
        )
        self.staging.stage_input.assert_not_called()

    def test_a_bundle_in_the_reloaded_shape_is_staged_as_it_is_stored(self):
        """Only the list a request carries gathers inputs: a bundle that a
        stored one holds stays the dict it is."""
        held = {"dataType": "outputs", "data": [{"path": "a1"}]}
        self.staging.read_outputs_wrapper.return_value = [held, {"path": "b2"}]

        runner._build_input_spec(RELOADED, "outputs", "/scratch", "s1")

        self.staging.stage_outputs_list.assert_called_once_with(
            [held, {"path": "b2"}], "/scratch", session_id="s1", saved_paths=None
        )

    def test_an_outputs_ref_holding_something_else_is_staged_as_it_is(self):
        """Permissive, like the in-process path: degrade, do not fail."""
        self.staging.read_outputs_wrapper.return_value = None

        runner._build_input_spec(RELOADED, "outputs", "/scratch", "s1")

        self.staging.stage_input.assert_called_once_with(
            RELOADED, "/scratch", session_id="s1", slot="in_0", saved_paths=None
        )

    def test_a_plain_input_is_unaffected(self):
        runner._build_input_spec("art-9", "dataframe", "/scratch", "s1")

        self.staging.stage_input.assert_called_once_with(
            "art-9", "/scratch", session_id="s1", slot="in_0", saved_paths=None
        )
        self.staging.stage_outputs_list.assert_not_called()

    def test_no_input_stages_nothing(self):
        spec = runner._build_input_spec("", "str", "/scratch", "s1")

        self.assertEqual(spec["kind"], "none")
        self.staging.stage_input.assert_not_called()


class TestTheChildRunsInTheLaunchDirectory(unittest.TestCase):
    """Relative paths in node code must resolve where they do in-process.

    The bundled examples read their data relatively
    (``gpd.read_file("docs/examples/data/access_score.geojson")``), and
    ``confine`` used to chdir into the scratch directory, so every one of them
    failed with "No such file or directory" -- not a permissions failure: the
    child could read the file, it was looking in the wrong place.
    """

    def test_the_request_carries_the_work_directory(self):
        from utk_curio.sandbox.isolation import protocol

        request = protocol.build_exec_request(
            code="pass",
            node_type="t",
            data_type="str",
            scratch_dir="/scratch/exec-1",
            input_spec={"kind": "none"},
            work_dir="/app",
        )
        self.assertEqual(request["work_dir"], "/app")
        self.assertEqual(request["scratch_dir"], "/scratch/exec-1")

    def test_a_request_without_one_is_still_valid(self):
        """An older parent, or a caller that has no launch dir to give."""
        from utk_curio.sandbox.isolation import protocol

        request = protocol.build_exec_request(
            code="pass",
            node_type="t",
            data_type="str",
            scratch_dir="/scratch/exec-1",
            input_spec={"kind": "none"},
        )
        self.assertIsNone(request["work_dir"])


if __name__ == "__main__":
    unittest.main()
