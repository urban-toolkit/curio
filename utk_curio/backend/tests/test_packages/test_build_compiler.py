"""Tests for :mod:`utk_curio.backend.app.packages.builder.compiler` (dev/89 commit 5):
pinned-toolchain resolution, the runtime-externals contract, offline
node_modules materialization from the verified cache (with tar-safety
refusals), deterministic bundling, and honest failure modes.

The "esbuild" here is a deterministic fake: it inlines each imported source's
CONTENT (in entry order), then records its alias names and materialized
modules — enough to prove ordering, aliasing, materialization, and
byte-reproducibility without a real Node toolchain on the test host.
"""

from __future__ import annotations

import gzip
import io
import tarfile

import pytest

from .conftest import write_fake_tool

from utk_curio.backend.app.packages.builder.compiler import (
    CompileError,
    compile_behavior_bundle,
    materialize_node_modules,
    toolchain_from_env,
)
from utk_curio.backend.app.packages.builder.models import parse_build_request
from utk_curio.backend.app.packages.infrastructure.workspace import (
    create_workspace,
    destroy_workspace,
    populate_inputs,
)

_FAKE_ESBUILD = r'''#!/usr/bin/env python3
import os, re, sys

argv = sys.argv[1:]
if "--version" in argv:
    print("0.99.9-test")
    raise SystemExit(0)

entry = argv[0]
outfile = next(a.split("=", 1)[1] for a in argv if a.startswith("--outfile="))
aliases = sorted(a.split(":", 1)[1].split("=", 1)[0] for a in argv if a.startswith("--alias:"))

sources = []
for line in open(entry, encoding="utf-8"):
    m = re.search(r'import "(.+)";', line)
    if m:
        sources.append(open(m.group(1), encoding="utf-8").read())

if any("//FAIL" in s for s in sources):
    sys.stderr.write("fake-esbuild: syntax error in behavior source\n")
    raise SystemExit(2)

modules = []
if os.path.isdir("node_modules"):
    for top in sorted(os.listdir("node_modules")):
        if top.startswith("@"):
            for child in sorted(os.listdir(os.path.join("node_modules", top))):
                modules.append(f"{top}/{child}")
        else:
            modules.append(top)

os.makedirs(os.path.dirname(outfile), exist_ok=True)
with open(outfile, "w", encoding="utf-8") as fh:
    fh.write("FAKEBUNDLE format=iife target=es2020\n")
    for name in aliases:
        fh.write(f"alias:{name}\n")
    for name in modules:
        fh.write(f"module:{name}\n")
    fh.write("".join(sources))

if any("//EXTRA" in s for s in sources):
    with open(os.path.join(os.path.dirname(outfile), "stray.txt"), "w") as fh:
        fh.write("stray")
'''


@pytest.fixture()
def toolchain(tmp_path, monkeypatch):
    tool = write_fake_tool(tmp_path, "fake-esbuild", _FAKE_ESBUILD)
    monkeypatch.setenv("CURIO_BUILD_ESBUILD", str(tool))
    resolved = toolchain_from_env()
    assert resolved is not None
    return resolved


def _request(sources: dict[str, str], entries: list[str]):
    return parse_build_request({
        "mode": "create",
        "target": "ai.test.demo@1",
        "manifest": {"id": "ai.test.demo", "compatibility": {"major": 1},
                     "templates": [{"id": "note-kind"}]},
        "files": {path: {"text": body} for path, body in sources.items()},
        "behaviorEntries": entries,
    })


def _compile(request, js_lock=None, *, toolchain, populate=True):
    ws = create_workspace("test")
    try:
        if populate:
            populate_inputs(ws, request.files)
        for name, entry in (js_lock or {}).items():
            if "cached" in entry:
                target = ws.cache_dir / entry["cached"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(entry.pop("_tgz"))
        return compile_behavior_bundle(ws, request, js_lock or {}, toolchain=toolchain)
    finally:
        destroy_workspace(ws)


def _tgz(files: dict[str, bytes], **member_kwargs) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            for key, value in member_kwargs.items():
                setattr(info, key, value)
            tf.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def _tar(members, fmt: int = tarfile.USTAR_FORMAT) -> tuple[bytes, int]:
    """A tar of *members*, ``(name, body, pax_headers)`` each, in the
    format *fmt*, ending with its end-of-archive marker, and where that
    marker starts."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=fmt) as tf:
        for name, body, pax_headers in members:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.pax_headers = pax_headers
            tf.addfile(info, io.BytesIO(body))
        end = tf.offset
    return buf.getvalue(), end


def _a_tar_with_a_header_it_cannot_read(how: str, index: int) -> tuple[bytes, int]:
    """A tar of two files, ``package/index.js`` and a second, whose member
    *index* has a header the listing of a dependency's tarball cannot read,
    as *how* says: ``bad``, its own header, the block before its data, with
    a byte of its name changed, so that its checksum fails; the same with
    its long name before it in a GNU long name or a PAX header
    (``bad-after-a-gnu-long-name``, ``bad-after-a-pax-header``); or a PAX
    header whose sparse size is no number
    (``a-pax-sparse-size-that-is-no-number``). Returns the tar and where the
    header with a changed byte starts, 0 where no byte changed."""
    names = ["package/index.js", "package/two.js"]
    fmt, pax_headers = tarfile.USTAR_FORMAT, {}
    if how in ("bad-after-a-gnu-long-name", "bad-after-a-pax-header"):
        names[index] = "package/" + "d" * 120 + ".js"
        fmt = tarfile.GNU_FORMAT if how == "bad-after-a-gnu-long-name" else tarfile.PAX_FORMAT
    elif how == "a-pax-sparse-size-that-is-no-number":
        fmt, pax_headers = tarfile.PAX_FORMAT, {"GNU.sparse.size": "x"}
    tar = _tar(
        [(name, f"module.exports = {at};\n".encode(), pax_headers if at == index else {})
         for at, name in enumerate(names)],
        fmt,
    )[0]
    if not how.startswith("bad"):
        return tar, 0
    with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as tf:
        header = tf.getmembers()[index].offset_data - tarfile.BLOCKSIZE
    spoiled = bytearray(tar)
    spoiled[header] ^= 0x20
    return bytes(spoiled), header


#: How the tar of a dependency's tarball has a header its listing cannot
#: read (:func:`_a_tar_with_a_header_it_cannot_read`), with what tarfile
#: does at it: the error it raises, as it opens the tar, at the first
#: header, or as it lists the members after the first, or None where it
#: ends the listing there with no error.
UNREADABLE_HEADERS = [
    pytest.param("bad", 0, tarfile.ReadError, id="its-first-header-bad"),
    pytest.param("bad", 1, None, id="a-later-header-bad-ending-the-listing"),
    pytest.param("bad-after-a-gnu-long-name", 1, tarfile.ReadError, id="a-later-header-bad-after-a-gnu-long-name"),
    pytest.param("bad-after-a-pax-header", 1, tarfile.ReadError, id="a-later-header-bad-after-a-pax-header"),
    pytest.param("a-pax-sparse-size-that-is-no-number", 0, ValueError, id="its-first-pax-sparse-size-no-number"),
    pytest.param("a-pax-sparse-size-that-is-no-number", 1, ValueError, id="a-later-pax-sparse-size-no-number"),
]


class TestToolchain:
    def test_unconfigured_is_none(self, monkeypatch):
        monkeypatch.delenv("CURIO_BUILD_ESBUILD", raising=False)
        assert toolchain_from_env() is None

    def test_probe_records_version(self, toolchain):
        assert toolchain.version == "esbuild/0.99.9-test"

    def test_unrunnable_binary_is_none(self, monkeypatch, tmp_path):
        monkeypatch.setenv("CURIO_BUILD_ESBUILD", str(tmp_path / "missing"))
        assert toolchain_from_env() is None

    def test_no_toolchain_fails_honestly(self):
        request = _request({"sources/a.tsx": "export const a = 1\n"}, ["sources/a.tsx"])
        ws = create_workspace("t")
        try:
            populate_inputs(ws, request.files)
            result = compile_behavior_bundle(ws, request, {}, toolchain=None)
        finally:
            destroy_workspace(ws)
        assert result.status == "failed"
        assert "not configured" in result.log_tail or "no pinned compiler" in result.log_tail
        assert "ambient Node installation is never used" in result.log_tail


class TestCompile:
    def test_happy_bundle_in_declared_entry_order(self, toolchain):
        request = _request(
            {"sources/b.tsx": "//SECOND\n", "sources/a.tsx": "//FIRST\n"},
            ["sources/a.tsx", "sources/b.tsx"],
        )
        result = _compile(request, toolchain=toolchain)
        assert result.status == "ok"
        text = result.bundle.decode()
        assert text.index("//FIRST") < text.index("//SECOND")
        assert result.toolchain_version == "esbuild/0.99.9-test"

    def test_externals_aliased_to_host_shims(self, toolchain):
        request = _request({"sources/a.tsx": "//A\n"}, ["sources/a.tsx"])
        result = _compile(request, toolchain=toolchain)
        text = result.bundle.decode()
        for name in ("react", "react-dom", "reactflow", "@curio/package-runtime"):
            assert f"alias:{name}" in text

    def test_deterministic_across_workspaces(self, toolchain):
        def _once():
            request = _request(
                {"sources/a.tsx": "//A\n", "sources/b.tsx": "//B\n"},
                ["sources/a.tsx", "sources/b.tsx"],
            )
            lock = {"marked": {"cached": "js/marked/12.0.0.tgz",
                               "_tgz": _tgz({"package/index.js": b"marked-src"})}}
            return _compile(request, lock, toolchain=toolchain).bundle

        assert _once() == _once()

    def test_node_modules_materialized_from_verified_cache(self, toolchain):
        request = _request({"sources/a.tsx": "//A\n"}, ["sources/a.tsx"])
        lock = {
            "marked": {"cached": "js/marked/12.0.0.tgz",
                       "_tgz": _tgz({"package/index.js": b"marked-src"})},
            "@scope/tiny": {"cached": "js/@scope__tiny/1.0.0.tgz",
                            "_tgz": _tgz({"package/index.js": b"tiny-src"})},
        }
        result = _compile(request, lock, toolchain=toolchain)
        assert result.status == "ok"
        text = result.bundle.decode()
        assert "module:marked" in text
        assert "module:@scope/tiny" in text

    def test_compiler_failure_is_data(self, toolchain):
        request = _request({"sources/a.tsx": "//FAIL\n"}, ["sources/a.tsx"])
        result = _compile(request, toolchain=toolchain)
        assert result.status == "failed" and result.bundle is None
        assert "syntax error" in result.log_tail

    def test_unexpected_outputs_refused(self, toolchain):
        request = _request({"sources/a.tsx": "//EXTRA\n"}, ["sources/a.tsx"])
        result = _compile(request, toolchain=toolchain)
        assert result.status == "failed"
        assert "unexpected outputs" in result.log_tail

    def test_no_entries_is_misuse(self, toolchain):
        request = _request({"sources/a.tsx": "//A\n"}, [])
        ws = create_workspace("t")
        try:
            with pytest.raises(CompileError, match="no behavior entries"):
                compile_behavior_bundle(ws, request, {}, toolchain=toolchain)
        finally:
            destroy_workspace(ws)


class TestWhereNodeCodeRunsConfined:
    def test_no_compiler_starts(self, toolchain, node_code_runs_as, processes_started):
        """Where node code runs confined as an execution account, a draft's
        compile starts no process and says why."""
        request = _request({"sources/a.tsx": "//A\n"}, ["sources/a.tsx"])
        started = processes_started()
        node_code_runs_as(4242)

        result = _compile(request, toolchain=toolchain)

        assert started == []
        assert result.status == "failed" and result.bundle is None
        assert "does not run a package's server code" in result.log_tail

    def test_a_refused_compile_says_why_in_the_refusals_words_alone(self, toolchain, node_code_runs_as):
        from utk_curio.backend.app.packages.infrastructure import server_code

        request = _request({"sources/a.tsx": "//A\n"}, ["sources/a.tsx"])
        node_code_runs_as(4242)

        result = _compile(request, toolchain=toolchain)

        assert result.log_tail == server_code.NOT_HERE


class TestMaterializationSafety:
    def _workspace_with_cache(self, name: str, tgz: bytes, cached: str):
        ws = create_workspace("t")
        target = ws.cache_dir / cached
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(tgz)
        return ws, {name: {"cached": cached}}

    def test_runtime_external_in_lock_refused(self):
        ws = create_workspace("t")
        try:
            with pytest.raises(CompileError, match="runtime external"):
                materialize_node_modules(ws, {"react": {"cached": "js/react/18.tgz"}})
        finally:
            destroy_workspace(ws)

    def test_lock_without_cached_tarball_refused(self):
        ws = create_workspace("t")
        try:
            with pytest.raises(CompileError, match="no verified cached tarball"):
                materialize_node_modules(ws, {"marked": {"version": "12.0.0"}})
        finally:
            destroy_workspace(ws)

    def test_missing_cache_file_refused(self):
        ws = create_workspace("t")
        try:
            with pytest.raises(CompileError, match="missing"):
                materialize_node_modules(ws, {"marked": {"cached": "js/marked/x.tgz"}})
        finally:
            destroy_workspace(ws)

    def test_traversal_member_refused(self):
        ws, lock = self._workspace_with_cache(
            "evil", _tgz({"package/../../evil.js": b"x"}), "js/evil/1.tgz")
        try:
            with pytest.raises(CompileError, match="unsafe"):
                materialize_node_modules(ws, lock)
        finally:
            destroy_workspace(ws)

    def test_link_member_refused(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            info = tarfile.TarInfo("package/link.js")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
        ws, lock = self._workspace_with_cache("evil", buf.getvalue(), "js/evil/1.tgz")
        try:
            with pytest.raises(CompileError, match="not a regular"):
                materialize_node_modules(ws, lock)
        finally:
            destroy_workspace(ws)

    def test_oversized_member_refused(self):
        from utk_curio.backend.app.packages.builder import compiler as build_compiler

        big = b"x" * (build_compiler._MAX_TAR_MEMBER_BYTES + 1)
        ws, lock = self._workspace_with_cache(
            "big", _tgz({"package/big.js": big}), "js/big/1.tgz")
        try:
            with pytest.raises(CompileError, match="size cap"):
                materialize_node_modules(ws, lock)
        finally:
            destroy_workspace(ws)

    def test_a_tarball_whose_tar_runs_past_its_bound_once_decompressed_is_refused(self, monkeypatch):
        """A dependency tarball whose gzip decompresses to more than
        ``_MAX_TAR_STREAM_BYTES`` is refused before its tar is read, as one
        whose one small file carries a PAX header far bigger than it: the tar
        reader would hold that header whole in memory."""
        from utk_curio.backend.app.packages.builder import compiler as build_compiler

        monkeypatch.setattr(build_compiler, "_MAX_TAR_STREAM_BYTES", 64 * 1024, raising=False)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
            info = tarfile.TarInfo("package/index.js")
            info.pax_headers = {"comment": "x" * (256 * 1024)}
            body = b"module.exports = 1;\n"
            info.size = len(body)
            tf.addfile(info, io.BytesIO(body))
        ws, lock = self._workspace_with_cache("padded", buf.getvalue(), "js/padded/1.tgz")
        try:
            with pytest.raises(CompileError, match="unpacks to more than 65,536 bytes"):
                materialize_node_modules(ws, lock)
            assert not (ws.work_dir / "node_modules" / "padded" / "index.js").exists()
            assert sorted(path.name for path in ws.work_dir.iterdir()) == ["node_modules"]
        finally:
            destroy_workspace(ws)

    def test_a_tarball_of_more_members_than_its_cap_is_refused_before_any_is_written(self, monkeypatch):
        """A dependency tarball whose tar holds more members than
        ``_MAX_TAR_MEMBERS`` is refused in words that name the cap, before
        any of its files is written, as one of many empty files, each of
        which takes only its header in the tar. One that holds that many is
        written whole."""
        from utk_curio.backend.app.packages.builder import compiler as build_compiler

        monkeypatch.setattr(build_compiler, "_MAX_TAR_MEMBERS", 3, raising=False)
        many = _tgz({f"package/empty-{index}.js": b"" for index in range(4)})
        ws, lock = self._workspace_with_cache("many", many, "js/many/1.tgz")
        try:
            with pytest.raises(CompileError, match=r"^dependency tarball holds more than 3 members$"):
                materialize_node_modules(ws, lock)
            assert list((ws.work_dir / "node_modules" / "many").iterdir()) == []
            assert sorted(path.name for path in ws.work_dir.iterdir()) == ["node_modules"]
        finally:
            destroy_workspace(ws)

        few = _tgz({f"package/empty-{index}.js": b"" for index in range(3)})
        ws, lock = self._workspace_with_cache("few", few, "js/few/1.tgz")
        try:
            assert materialize_node_modules(ws, lock) == ["few"]
            assert sorted(path.name for path in (ws.work_dir / "node_modules" / "few").iterdir()) == [
                "empty-0.js", "empty-1.js", "empty-2.js",
            ]
        finally:
            destroy_workspace(ws)

    @pytest.mark.parametrize("how, index, raised", UNREADABLE_HEADERS)
    def test_a_tarball_with_a_header_it_cannot_list_is_refused_naming_it_before_any_file_is_written(
        self, how, index, raised,
    ):
        """A dependency tarball whose tar has a header its open or its
        listing cannot read is refused in words that name the dependency,
        before any of its files is written: one tarfile raises for, in its
        words, and one at which tarfile ends the listing with no error, in
        words that say where that header starts, since the 512 bytes there
        are neither zeros nor past the end of the tar."""
        tar, header = _a_tar_with_a_header_it_cannot_read(how, index)
        ws, lock = self._workspace_with_cache("spoiled", gzip.compress(tar, mtime=0), "js/spoiled/1.tgz")
        try:
            with pytest.raises(CompileError) as refused:
                materialize_node_modules(ws, lock)
            if raised is None:
                assert refused.value.__cause__ is None
                why = f"the header at byte {header:,} could not be read"
            else:
                assert isinstance(refused.value.__cause__, raised)
                why = str(refused.value.__cause__)
            assert str(refused.value) == (
                f"cached dependency tarball is unreadable: 'spoiled' could not be read as tar ({why})"
            )
            assert list((ws.work_dir / "node_modules" / "spoiled").iterdir()) == []
            assert sorted(path.name for path in ws.work_dir.iterdir()) == ["node_modules"]
        finally:
            destroy_workspace(ws)

    @pytest.mark.parametrize("marked", [True, False], ids=["with-its-end-of-archive-marker", "without-a-marker"])
    def test_a_tarball_whose_tar_ends_with_or_without_its_end_of_archive_marker_is_written_whole(self, marked):
        """A dependency tarball whose tar ends with its end-of-archive marker,
        two blocks of zeros, as npm writes one, or with no marker, right after
        its last file's data, is written whole: its listing ends at zeros or
        past the end of the tar, where no header went unread."""
        files = {"package/package.json": b'{"name": "whole"}\n', "package/index.js": b"module.exports = 1;\n"}
        tar, end = _tar([(name, body, {}) for name, body in files.items()])
        assert tar[end:end + 2 * tarfile.BLOCKSIZE] == bytes(2 * tarfile.BLOCKSIZE)
        if not marked:
            tar = tar[:end]
        ws, lock = self._workspace_with_cache("whole", gzip.compress(tar, mtime=0), "js/whole/1.tgz")
        try:
            assert materialize_node_modules(ws, lock) == ["whole"]
            assert {path.name: path.read_bytes() for path in (ws.work_dir / "node_modules" / "whole").iterdir()} == {
                "package.json": files["package/package.json"], "index.js": files["package/index.js"],
            }
        finally:
            destroy_workspace(ws)
