"""The parent must not trust anything an isolated child sends back.

A child manifest is written by a process that just ran hostile-by-assumption
user code. These tests are the adversarial half of the boundary: each one is
something a malicious child would actually try.

Runs on every platform. The manifest format has no POSIX dependency, and this
is the security-critical logic, so it must not be gated behind a Linux-only
skip that never runs on the developer's machine.
"""

import json
import os
import pickle
import tempfile
import unittest
from pathlib import Path

from utk_curio.sandbox.isolation import protocol
from utk_curio.sandbox.isolation.protocol import ProtocolError


def manifest(**overrides):
    """A minimal well-formed successful manifest."""
    base = {
        "ok": True,
        "stdout": [],
        "stderr": "",
        "output": {"kind": "int", "value": 7},
        "imports": [],
    }
    base.update(overrides)
    return json.dumps(base)


class TestFilenameEscapes(unittest.TestCase):
    """A child naming a file outside its scratch dir would turn the parent's
    own store-write into an arbitrary file read."""

    ESCAPES = [
        "../../instance/urban_workflow.db",
        "../secret.parquet",
        "..",
        ".",
        "/etc/passwd",
        "C:\\Windows\\System32\\config\\SAM",
        "sub/dir.parquet",
        "sub\\dir.parquet",
        "with\x00nul.parquet",
        ".hidden",
        "",
        "x" * 200,
    ]

    def test_unsafe_filenames_are_rejected(self):
        for name in self.ESCAPES:
            with self.subTest(name=name):
                with self.assertRaises(ProtocolError):
                    protocol.validate_scratch_filename(name)

    def test_non_string_filenames_are_rejected(self):
        for name in (None, 1, ["a"], {"a": 1}):
            with self.subTest(name=name):
                with self.assertRaises(ProtocolError):
                    protocol.validate_scratch_filename(name)

    def test_ordinary_filenames_are_accepted(self):
        for name in ("out.parquet", "out_0.json", "a-b.tif", "A1.parquet"):
            with self.subTest(name=name):
                self.assertEqual(protocol.validate_scratch_filename(name), name)

    def test_escape_via_file_field_is_rejected(self):
        payload = {"kind": "dataframe", "file": "../../etc/passwd"}
        with self.assertRaises(ProtocolError):
            protocol.validate_payload(payload)


class TestSymlinkContainment(unittest.TestCase):
    """The filename check alone cannot see a symlink the child planted."""

    def test_a_symlink_out_of_scratch_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp) / "scratch"
            scratch.mkdir()
            outside = Path(tmp) / "outside.txt"
            outside.write_text("secret", encoding="utf-8")

            link = scratch / "out.parquet"
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks not permitted on this machine")

            with self.assertRaises(ProtocolError):
                protocol.resolve_in_scratch(scratch, "out.parquet")

    def test_a_real_file_inside_scratch_resolves(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "out.parquet").write_bytes(b"x")
            resolved = protocol.resolve_in_scratch(tmp, "out.parquet")
            self.assertTrue(os.path.exists(resolved))
            self.assertTrue(
                os.path.realpath(resolved).startswith(os.path.realpath(tmp))
            )


class TestPickleIsNeverAccepted(unittest.TestCase):
    """Regression guard.

    Returning a DataFrame by pickle is the obvious implementation and a direct
    path back to arbitrary code execution in the parent. If someone swaps the
    transport for pickle later, these fail.
    """

    def test_a_pickle_payload_is_rejected(self):
        blob = pickle.dumps({"ok": True, "output": {"kind": "int", "value": 1}})
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(blob)

    def test_a_pickle_of_a_dangerous_reduce_is_rejected(self):
        class Exploit:
            def __reduce__(self):
                return (os.system, ("echo pwned",))

        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(pickle.dumps(Exploit()))

    def test_the_parser_never_calls_a_code_executing_deserializer(self):
        """Checks for real usage, not mentions.

        The module deliberately talks about pickle in its comments; what must
        never appear is an import of, or call into, a deserializer that can
        execute code.

        Nor does any module of the sandbox or the backend call ``eval``: a
        bundled input is read as a literal (``ast.literal_eval``), never as an
        expression.
        """
        import ast

        tree = ast.parse(Path(protocol.__file__).read_text(encoding="utf-8"))

        imported = set()
        bare_calls = set()      # eval(...)      -> the builtin
        attr_calls = set()      # re.compile(...) -> a method, qualified below
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    bare_calls.add(func.id)
                elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    attr_calls.add(f"{func.value.id}.{func.attr}")

        for module in ("pickle", "marshal", "shelve", "dill"):
            self.assertNotIn(module, imported, f"{module} must not be imported")
        # Bare names only: re.compile is a regex, not the compile() builtin.
        for builtin in ("eval", "exec", "compile", "__import__"):
            self.assertNotIn(builtin, bare_calls, f"{builtin}() must not be called")
        for qualified in ("pickle.loads", "marshal.loads", "os.system"):
            self.assertNotIn(qualified, attr_calls, f"{qualified} must not be called")

        # Every module of the sandbox and of the backend's app, each parsed:
        # a bare eval(...) call in any of them fails, wherever it is.
        # ast.literal_eval is an attribute call, and is allowed.
        root = Path(protocol.__file__).resolve().parents[2]
        modules = sorted([*(root / "sandbox").rglob("*.py"), *(root / "backend" / "app").rglob("*.py")])
        scanned = {path.relative_to(root).as_posix() for path in modules}
        for reader in ("sandbox/app/worker.py", "sandbox/isolation/runner.py",
                       "backend/app/execution/node_exec.py"):
            self.assertIn(reader, scanned, "the scan must reach the modules that read a node's input")
        self.assertGreater(len(modules), 300, "the scan found too few modules to cover the sandbox and the backend")
        eval_calls = []
        for path in modules:
            module_tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for call in ast.walk(module_tree):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "eval":
                    eval_calls.append(f"{path.relative_to(root).as_posix()}:{call.lineno}")
        self.assertEqual(eval_calls, [], "eval() must not be called; read a literal with ast.literal_eval")


class TestMalformedManifests(unittest.TestCase):

    def test_not_json(self):
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result("not json at all")

    def test_json_but_not_an_object(self):
        for raw in ("[]", '"a string"', "42", "null"):
            with self.subTest(raw=raw):
                with self.assertRaises(ProtocolError):
                    protocol.parse_child_result(raw)

    def test_oversized_manifest(self):
        raw = "x" * (protocol.MAX_MANIFEST_BYTES + 1)
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(raw)

    def test_success_without_an_output(self):
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(json.dumps({"ok": True, "stderr": ""}))

    def test_unknown_kind(self):
        for kind in ("unknown", "pickle", "bytes", None, 5, "DataFrame"):
            with self.subTest(kind=kind):
                with self.assertRaises(ProtocolError):
                    protocol.validate_payload({"kind": kind})

    def test_non_object_descriptor(self):
        with self.assertRaises(ProtocolError):
            protocol.validate_payload(["kind", "int"])

    def test_stdout_must_be_strings(self):
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(manifest(stdout=[1, 2]))

    def test_stderr_must_be_a_string(self):
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(manifest(stderr={"a": 1}))


class TestKindTypeConfusion(unittest.TestCase):
    """A mislabelled scalar would be stored in the wrong DuckDB column."""

    def test_bool_may_not_masquerade_as_int(self):
        with self.assertRaises(ProtocolError):
            protocol.validate_payload({"kind": "int", "value": True})

    def test_int_kind_rejects_a_string(self):
        with self.assertRaises(ProtocolError):
            protocol.validate_payload({"kind": "int", "value": "7"})

    def test_null_kind_rejects_a_value(self):
        with self.assertRaises(ProtocolError):
            protocol.validate_payload({"kind": "null", "value": 1})

    def test_str_kind_rejects_an_object(self):
        with self.assertRaises(ProtocolError):
            protocol.validate_payload({"kind": "str", "value": {"a": 1}})

    def test_file_backed_kinds_require_a_file(self):
        for kind in ("dataframe", "geodataframe", "raster"):
            with self.subTest(kind=kind):
                with self.assertRaises(ProtocolError):
                    protocol.validate_payload({"kind": kind})

    def test_scalar_kinds_round_trip(self):
        cases = [
            ({"kind": "null", "value": None}, None),
            ({"kind": "bool", "value": True}, True),
            ({"kind": "int", "value": 7}, 7),
            ({"kind": "float", "value": 1.5}, 1.5),
            ({"kind": "str", "value": "hi"}, "hi"),
        ]
        for payload, expected in cases:
            with self.subTest(kind=payload["kind"]):
                self.assertEqual(protocol.validate_payload(payload)["value"], expected)


class TestOutputsBundles(unittest.TestCase):

    def test_a_valid_bundle_round_trips(self):
        payload = {
            "kind": "outputs",
            "items": [
                {"kind": "int", "value": 1},
                {"kind": "dataframe", "file": "out_1.parquet"},
            ],
        }
        validated = protocol.validate_payload(payload)
        self.assertEqual(len(validated["items"]), 2)
        self.assertEqual(validated["items"][1]["file"], "out_1.parquet")

    def test_items_must_be_a_list(self):
        with self.assertRaises(ProtocolError):
            protocol.validate_payload({"kind": "outputs", "items": {"a": 1}})

    def test_an_escape_nested_in_a_bundle_is_caught(self):
        payload = {
            "kind": "outputs",
            "items": [{"kind": "dataframe", "file": "../../etc/passwd"}],
        }
        with self.assertRaises(ProtocolError):
            protocol.validate_payload(payload)

    def test_too_many_items(self):
        payload = {
            "kind": "outputs",
            "items": [{"kind": "int", "value": 1}] * (protocol.MAX_OUTPUTS_ITEMS + 1),
        }
        with self.assertRaises(ProtocolError):
            protocol.validate_payload(payload)

    def test_nesting_is_bounded(self):
        payload = {"kind": "outputs", "items": [{"kind": "int", "value": 1}]}
        for _ in range(5):
            payload = {"kind": "outputs", "items": [payload]}
        with self.assertRaises(ProtocolError):
            protocol.validate_payload(payload)


class TestListsAndDictsOfItems(unittest.TestCase):
    """A list or dict holding frames or rasters, which JSON cannot carry,
    names each of its items as an output of its own: a dict by its keys, a
    list in order. Anything else of that shape is refused."""

    def test_each_item_is_an_output_of_its_own_and_nothing_else_is_taken(self):
        frame = {"kind": "dataframe", "file": "out_0.parquet"}
        layers = protocol.validate_payload({"kind": "dict", "items": {"roads": frame, "count": {"kind": "int", "value": 2}}})
        self.assertEqual(layers, {"kind": "dict", "items": {"roads": frame, "count": {"kind": "int", "value": 2}}})
        frames = protocol.validate_payload({"kind": "list", "items": [frame]})
        self.assertEqual(frames, {"kind": "list", "items": [frame]})
        too_many = [{"kind": "int", "value": 1}] * (protocol.MAX_OUTPUTS_ITEMS + 1)
        for refused in (
            {"kind": "dict"},
            {"kind": "dict", "items": [frame]},
            {"kind": "list", "items": {"roads": frame}},
            {"kind": "dict", "items": {1: frame}},
            {"kind": "dict", "items": {"roads": {"kind": "dataframe", "file": "../../etc/passwd"}}},
            {"kind": "list", "items": too_many},
            {"kind": "dict", "file": "out.json", "items": {"roads": frame}},
        ):
            with self.subTest(refused=str(refused)[:80]):
                with self.assertRaises(ProtocolError):
                    protocol.validate_payload(refused)

    def test_a_dict_of_a_table_and_a_list_of_dicts_of_rasters_is_taken_and_one_level_more_is_not(self):
        raster = {"kind": "raster", "file": "out_1_0_1.tif"}
        row = {"kind": "dict", "file": "out_1_0_0.json"}

        def an_output(of_a_run):
            runs = {"kind": "list", "items": [{"kind": "dict", "items": {"about": row, "rain": of_a_run}}]}
            return {"kind": "dict", "items": {"runs": {"kind": "dataframe", "file": "out_0.parquet"}, "fields": runs}}

        self.assertEqual(protocol.validate_payload(an_output(raster)), an_output(raster))
        for deeper in ("list", "outputs"):
            with self.subTest(deeper=deeper):
                with self.assertRaisesRegex(ProtocolError, "nesting is too deep"):
                    protocol.validate_payload(an_output({"kind": deeper, "items": [raster]}))

    def test_the_items_of_one_output_are_counted_over_every_level(self):
        """No list here is over its own cap, and no output too deep."""
        def nested(in_each, more=0):
            """8 lists of 32 lists, each of *in_each* nulls, one of *more*, and 248 nulls beside the 8."""
            nothing = {"kind": "null", "value": None}
            inner = [{"kind": "list", "items": [nothing] * in_each} for _ in range(8 * 32 - 1)]
            inner.append({"kind": "list", "items": [nothing] * (in_each + more)})
            outer = [{"kind": "list", "items": inner[at:at + 32]} for at in range(0, 8 * 32, 32)]
            return {"kind": "list", "items": outer + [nothing] * 248}

        self.assertEqual(256 + 256 + 256 * 254, 65_536)
        self.assertEqual(protocol.validate_payload(nested(254)), nested(254))
        for kind in ("list", "outputs"):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ProtocolError, "output has more than 65,536 items in all"):
                    protocol.validate_payload({**nested(254, more=1), "kind": kind})
        by_name = {"kind": "dict", "items": {str(at): item for at, item in enumerate(nested(254, more=1)["items"])}}
        with self.assertRaisesRegex(ProtocolError, "65,536 items in all"):
            protocol.validate_payload(by_name)


class TestImportReplay(unittest.TestCase):
    """Reported imports are replayed as code in a later child's prologue."""

    def test_valid_imports_pass(self):
        result = protocol.parse_child_result(
            manifest(imports=["import numpy as np", "from shapely import wkt"])
        )
        self.assertEqual(
            result["imports"], ["import numpy as np", "from shapely import wkt"]
        )

    def test_a_smuggled_second_statement_is_rejected(self):
        for statement in (
            "import os; os.system('rm -rf /')",
            "import os\nos.system('id')",
            "import os\rprint(1)",
        ):
            with self.subTest(statement=statement):
                with self.assertRaises(ProtocolError):
                    protocol.parse_child_result(manifest(imports=[statement]))

    def test_non_import_statements_are_rejected(self):
        for statement in ("print('hi')", "os.system('id')", "__import__('os')", ""):
            with self.subTest(statement=statement):
                with self.assertRaises(ProtocolError):
                    protocol.parse_child_result(manifest(imports=[statement]))

    def test_oversized_statement_is_rejected(self):
        with self.assertRaises(ProtocolError):
            protocol.parse_child_result(
                manifest(imports=["import " + "a" * 600])
            )


class TestFailureManifests(unittest.TestCase):
    """A failed run carries stderr and no output, and must parse cleanly."""

    def test_failure_needs_no_output(self):
        result = protocol.parse_child_result(
            json.dumps({"ok": False, "stderr": "Traceback...", "stdout": ["before"]})
        )
        self.assertFalse(result["ok"])
        self.assertIsNone(result["output"])
        self.assertEqual(result["stdout"], ["before"])
        self.assertIn("Traceback", result["stderr"])

    def test_oversized_stderr_is_truncated_not_rejected(self):
        result = protocol.parse_child_result(
            json.dumps({"ok": False, "stderr": "x" * (protocol.MAX_STDERR_CHARS + 500)})
        )
        self.assertEqual(len(result["stderr"]), protocol.MAX_STDERR_CHARS)

    def test_too_many_stdout_lines_are_truncated_not_rejected(self):
        lines = ["line"] * (protocol.MAX_STDOUT_LINES + 10)
        result = protocol.parse_child_result(json.dumps({"ok": False, "stdout": lines}))
        self.assertEqual(len(result["stdout"]), protocol.MAX_STDOUT_LINES)


class TestRequestEncoding(unittest.TestCase):

    def test_request_round_trips(self):
        request = protocol.build_exec_request(
            code="    return 1\n",
            node_type="curio.builtin/python-computation",
            data_type="",
            scratch_dir="/tmp/scratch",
            input_spec={"kind": "none"},
            dataset_paths={"ds": "staged.parquet"},
            session_imports=["import numpy as np"],
            limits={"memory_mb": 512},
        )
        decoded = protocol.decode_request(protocol.encode_request(request))
        self.assertEqual(decoded["code"], "    return 1\n")
        self.assertEqual(decoded["dataset_paths"], {"ds": "staged.parquet"})
        self.assertEqual(decoded["limits"], {"memory_mb": 512})

    def test_encoding_is_single_line_utf8(self):
        raw = protocol.encode_request(
            protocol.build_exec_request(
                code="    return 'ünï'\n", node_type="n", data_type="",
                scratch_dir="/s", input_spec={"kind": "none"},
            )
        )
        self.assertIsInstance(raw, bytes)
        self.assertNotIn(b"\n", raw)
        raw.decode("utf-8")


def read_manifest(**overrides):
    """A well-formed manifest of a read that wrote one file."""
    base = {"ok": True, "json": {"width": 4}, "files": [{"name": "raster.tif", "size": 12, "media_type": "image/tiff"}]}
    base.update(overrides)
    return json.dumps(base)


def read_file(name="a.tif", size=1, media_type="image/tiff"):
    return {"name": name, "size": size, "media_type": media_type}


class TestReadManifests(unittest.TestCase):
    """A read's child (``sandbox/reads``) names each file it wrote in its
    folder once, with its size, or says why it refused; the parent takes
    nothing else."""

    def test_a_well_formed_read_manifest_is_taken_as_written(self):
        self.assertEqual(protocol.parse_read_result(read_manifest()), {
            "ok": True, "json": {"width": 4}, "files": [read_file("raster.tif", 12)],
        })
        self.assertEqual(protocol.parse_read_result(read_manifest(files=[])), {
            "ok": True, "json": {"width": 4}, "files": [],
        })

    def test_a_read_names_only_flat_files_of_its_folder(self):
        for name in [*TestFilenameEscapes.ESCAPES, None, 1]:
            with self.subTest(name=name):
                with self.assertRaises(ProtocolError):
                    protocol.parse_read_result(read_manifest(files=[read_file(name)]))

    def test_a_read_names_each_file_once_with_its_size_and_type(self):
        cases = {
            "a file named twice": [read_file(), read_file()],
            "too many files": [read_file(f"f{index}.tif") for index in range(protocol.MAX_READ_FILES + 1)],
            "files not in a list": {"name": "a.tif"},
            "a file not an object": ["a.tif"],
            "a negative size": [read_file(size=-1)],
            "true as a size": [read_file(size=True)],
            "a size as text": [read_file(size="1")],
            "a size with a fraction": [read_file(size=1.5)],
            "no media type": [{"name": "a.tif", "size": 1}],
            "a long media type": [read_file(media_type="x" * (protocol.MAX_READ_WORD_CHARS + 1))],
        }
        for case, files in cases.items():
            with self.subTest(case=case):
                with self.assertRaises(ProtocolError):
                    protocol.parse_read_result(read_manifest(files=files))

    def test_a_read_that_refused_says_why_with_an_http_error_status(self):
        refused = {"status": 422, "code": "unreadable", "message": "This raster could not be read.", "meta": None}
        self.assertEqual(
            protocol.parse_read_result(json.dumps({"ok": False, "refused": refused})),
            {"ok": False, "refused": refused},
        )
        with self.assertRaises(ProtocolError):
            protocol.parse_read_result(json.dumps({"ok": "true", "json": {}, "files": []}))
        cases = {
            "no refusal": None,
            "a refusal as text": "unreadable",
            "a status that is not an error": {**refused, "status": 200},
            "a status past the HTTP errors": {**refused, "status": 600},
            "true as a status": {**refused, "status": True},
            "no code": {**refused, "code": ""},
            "a long code": {**refused, "code": "x" * (protocol.MAX_READ_WORD_CHARS + 1)},
            "words not as text": {**refused, "message": ["unreadable"]},
            "meta as a list": {**refused, "meta": [1]},
        }
        for case, value in cases.items():
            with self.subTest(case=case):
                with self.assertRaises(ProtocolError):
                    protocol.parse_read_result(json.dumps({"ok": False, "refused": value}))

    def test_a_refusals_words_are_cut_to_the_cap(self):
        refused = {"status": 500, "code": "MemoryError", "message": "x" * (protocol.MAX_STDERR_CHARS + 10)}
        parsed = protocol.parse_read_result(json.dumps({"ok": False, "refused": refused}))
        self.assertEqual(len(parsed["refused"]["message"]), protocol.MAX_STDERR_CHARS)

    def test_a_read_manifest_that_is_not_a_json_object_is_refused(self):
        for raw in ("", "[]", "not json", b"\xff\xfe", 7):
            with self.subTest(raw=raw):
                with self.assertRaises(ProtocolError):
                    protocol.parse_read_result(raw)


class TestReadFiles(unittest.TestCase):
    """The parent opens a file a read's child left only as a regular file of
    the read's folder, never through a link, and no larger than the
    manifest said (``reads.ReadResult``, ``reads.read_result``)."""

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.top = Path(self._folder.name)
        self.folder = self.top / "read"
        self.folder.mkdir()
        self.elsewhere = self.top / "elsewhere.json"
        self.elsewhere.write_text(json.dumps({"ok": True, "json": None, "files": []}), encoding="utf-8")

    def tearDown(self):
        self._folder.cleanup()

    def test_a_file_the_read_wrote_is_read_up_to_its_size(self):
        from utk_curio.sandbox import reads

        (self.folder / "raster.tif").write_bytes(b"cells")
        result = reads.ReadResult(str(self.folder), {}, [read_file("raster.tif", 5)])
        with result.open("raster.tif") as handle:
            self.assertEqual(handle.read(), b"cells")
        self.assertEqual(b"".join(result.stream("raster.tif")), b"cells")

    def test_a_file_that_is_a_link_is_not_opened(self):
        from utk_curio.sandbox import reads

        os.symlink(self.elsewhere, self.folder / "raster.tif")
        result = reads.ReadResult(str(self.folder), {}, [read_file("raster.tif", 5)])
        with self.assertRaises(OSError), result.open("raster.tif"):
            pass

    def test_a_manifest_that_is_a_link_fails_the_read(self):
        from utk_curio.sandbox import reads
        from utk_curio.sandbox.isolation.child import RESULT_FILENAME

        os.symlink(self.elsewhere, self.folder / RESULT_FILENAME)
        with self.assertRaises(reads.ReadFailed):
            reads.read_result(str(self.folder))

    def test_a_file_larger_than_the_manifest_said_is_not_opened(self):
        from utk_curio.sandbox import reads

        (self.folder / "raster.tif").write_bytes(b"cells")
        result = reads.ReadResult(str(self.folder), {}, [read_file("raster.tif", 4)])
        with self.assertRaises(reads.ReadFailed), result.open("raster.tif"):
            pass

    def test_a_file_the_manifest_did_not_name_is_not_opened(self):
        from utk_curio.sandbox import reads

        (self.folder / "other.tif").write_bytes(b"cells")
        result = reads.ReadResult(str(self.folder), {}, [read_file("raster.tif", 5)])
        with self.assertRaises(reads.ReadFailed), result.open("other.tif"):
            pass


if __name__ == "__main__":
    unittest.main()


class NprocScalesWithParallelismTest(unittest.TestCase):
    """The process budget is shared, so it has to grow with the slot count.

    RLIMIT_NPROC counts every process and thread belonging to the real UID,
    and all isolated children run as the same execution user. A per-child
    number is therefore a budget they share: raising parallelism without
    raising it starved ordinary library code, which failed nodes with
    "can't start new thread" in the 100-user stress run.
    """

    def _config(self, parallelism: str):
        from utk_curio.sandbox.isolation.runner import IsolationConfig

        env = {"CURIO_EXEC_PARALLELISM": parallelism}
        return IsolationConfig.from_environment(env)

    def test_more_slots_means_more_processes(self):
        """A JavaScript node's Node runs as the same account, and so does
        each read's child, those that make a large raster ready for map tiles
        in places of their own among them, and each call of a package's tool,
        in places of their own too, so the budget also holds the allowance of
        each Node slot, each read slot and each of those places (here the
        defaults')."""
        from utk_curio.common.exec_pool import js_parallelism, map_tile_builds, read_parallelism, tool_places
        from utk_curio.sandbox.isolation import supervisor

        per_child = supervisor.DEFAULT_LIMITS["nproc"]
        node_slots = js_parallelism({})
        read_slots = read_parallelism({})
        builds, tools = sum(map_tile_builds(read_slots)), sum(tool_places(read_slots))
        self.assertGreaterEqual(builds, 2)
        self.assertGreaterEqual(tools, 3)
        others = node_slots + read_slots + builds + tools
        self.assertEqual(self._config("2").limits["nproc"], per_child * (2 + others))
        self.assertEqual(self._config("8").limits["nproc"], per_child * (8 + others))

    def test_an_operator_can_still_pin_it(self):
        from utk_curio.sandbox.isolation.runner import IsolationConfig

        config = IsolationConfig.from_environment(
            {"CURIO_EXEC_PARALLELISM": "8", "CURIO_EXEC_NPROC": "300"}
        )
        self.assertEqual(config.limits["nproc"], 300)


class CpuAllowanceCountsEveryCpuTest(unittest.TestCase):
    """RLIMIT_CPU counts the CPU time of all a process's threads.

    A node whose library runs a thread per core spends CPU time that many
    times faster than wall time: example 10's Image Segmentation spent 399
    CPU-seconds in 11 s on the 64-CPU deploy host, and an allowance equal to
    the 300 s wall allowance killed it after 9 s.
    """

    def test_the_cpu_allowance_is_the_wall_allowance_on_every_cpu(self):
        from utk_curio.sandbox.isolation.runner import IsolationConfig

        affinity = getattr(os, "sched_getaffinity", None)
        cpus = len(affinity(0)) if affinity else (os.cpu_count() or 1)
        config = IsolationConfig.from_environment({"CURIO_EXEC_TIMEOUT": "20"})
        self.assertEqual(config.wall_timeout, 20)
        self.assertEqual(config.limits["cpu_seconds"], 20 * cpus)
