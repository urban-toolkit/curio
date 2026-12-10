"""memo dev/98: the reference preview runner (REAL Playwright/Chromium; the
A9 real-toolchain rule), never a faked browser.

The tests that drive the runner are marked ``preview_runner``: they need
Chromium, React's UMD build and esbuild, which CI's ``preview-runner`` job
installs on Linux. A run in the CI image (``CURIO_TEST_PLACE=image``, the unit
job's) leaves them out (utk_curio/backend/tests/places.py), and where they
run, a missing browser, React build or esbuild fails the test, naming what to
install."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.builder import preview as builder_preview
from utk_curio.backend.app.packages.builder.models import parse_build_request
from utk_curio.backend.app.packages.builder.preview import (
    run_preview,
    runner_from_env,
)
from utk_curio.backend.app.packages.infrastructure.workspace import (
    create_workspace,
    destroy_workspace,
)
from utk_curio.tools import install_preview_runner as installer

#: The preview worker's own bounds. Chromium startup dominates; generous wall,
#: honest CPU.
PREVIEW_LIMITS = replace(builder_preview.PREVIEW_LIMITS, wall_time_seconds=90.0, cpu_seconds=60)


def _missing(reason: str) -> None:
    """Fail for want of a tool, naming the marker that leaves the test out of
    a run without it."""
    pytest.fail(f"{reason}. A run without the preview runner's toolchain leaves out "
                "the tests marked preview_runner (CURIO_TEST_PLACE=image, or -m 'not preview_runner')",
                pytrace=False)


def _require_browser() -> None:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        _missing("the reference preview runner needs the playwright package")
    try:
        installer._browsers_path()
    except SystemExit as exc:
        _missing(f"the reference preview runner needs Chromium: {exc}")


@pytest.fixture()
def wrapper(tmp_path) -> Path:
    _require_browser()
    return installer.generate(tmp_path / "preview-runner")


def _preview_request():
    return parse_build_request({
        "mode": "create",
        "manifest": {
            "id": "ai.test.preview", "version": "1.0.0", "name": "P",
            "publisher": "t", "description": "d", "compatibility": {"major": 1},
            "permissions": [], "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "note-kind", "label": "Note", "category": "visualization",
                "engine": "javascript", "editor": "none", "hasCode": False,
                "behavior": "note-behavior", "inputPorts": [], "outputPorts": [],
            }],
        },
        "files": {"sources/note.tsx": {"text": "// source\n"}},
        "behaviorEntries": ["sources/note.tsx"],
        "previewTemplates": ["note-kind"],
    })


_GOOD_BUNDLE = b"""
(function(){
  var R = window.React;
  window.curio.registerBehavior('note-behavior', function(data, nodeState){
    var text = data && (data.content !== undefined ? data.content : data.code);
    if (data && data.loading) text = 'loading...';
    else if (data && data.error) text = 'error: ' + data.error;
    else if (text === null || text === undefined || text === '') text = 'empty note';
    else text = String(text);
    var color = (nodeState && nodeState.appearance
                 && nodeState.appearance.backgroundColor) || '#fef3c0';
    return {contentComponent: R.createElement('div',
      {style: {padding: '16px', width: '280px', background: color}}, text)};
  });
})();
"""

#: Explodes exactly in the 'error' contract state — the failure twin.
_THROWING_BUNDLE = b"""
(function(){
  var R = window.React;
  window.curio.registerBehavior('note-behavior', function(data, nodeState){
    if (data && data.error) { throw new Error('render exploded'); }
    return {contentComponent: R.createElement('div',
      {style: {padding: '16px'}}, 'fine')};
  });
})();
"""


class TestToolchainGuard:
    """#362: the guard itself, which nothing asserted.

    ``_require_browser`` is what makes the tests marked ``preview_runner``
    fail with the remedy on a machine without chromium (#278), rather than
    error deep in the installer. Drop it, or narrow its ``except``, and they
    error without saying what to install. These tests fail in that world.
    """

    def test_an_empty_browser_cache_fails_naming_the_install_instead_of_erroring(
            self, tmp_path, monkeypatch):
        import playwright.sync_api  # noqa: F401

        # A run once skipped here unless CURIO_REQUIRE_PREVIEW_RUNNER=1 said
        # it needed the runner: without that variable it fails all the same.
        monkeypatch.delenv("CURIO_REQUIRE_PREVIEW_RUNNER", raising=False)
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
        # Failed derives from BaseException, so pytest.raises(Exception)
        # would NOT catch this; pytest.fail.Exception is the public handle.
        with pytest.raises(pytest.fail.Exception) as exc:
            _require_browser()
        # The failure has to carry the remedy, not just the fact, and be
        # reported as that alone, with no traceback into the installer.
        assert "playwright install chromium" in str(exc.value)
        assert exc.value.pytrace is False

    def test_a_run_that_requires_the_runner_fails_instead_of_skipping(
            self, tmp_path, monkeypatch):
        """CI's preview-runner job: a browser that is not there fails the
        test, so the job cannot go green on skips, and the failure names the
        marker a run without the browser leaves out."""
        import playwright.sync_api  # noqa: F401

        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
        with pytest.raises(pytest.fail.Exception) as exc:
            _require_browser()
        assert "playwright install chromium" in str(exc.value)
        assert "preview_runner" in str(exc.value)

    def test_the_refusal_stays_a_systemexit_subclass(self):
        """``_require_browser`` catches ``SystemExit``. Rebase GenerationError
        on Exception and every guarded test errors with the installer's
        traceback instead of failing with the remedy, with nothing else in the
        suite noticing."""
        assert issubclass(installer.GenerationError, SystemExit)


class TestGenerator:
    @pytest.mark.preview_runner
    def test_wrapper_bakes_every_path_and_probes(self, wrapper):
        text = wrapper.read_text(encoding="utf-8")
        assert "PLAYWRIGHT_BROWSERS_PATH=" in text
        assert "react.production.min.js" in text
        assert "react-dom.production.min.js" in text
        assert sys.executable in text
        assert os.access(wrapper, os.X_OK)
        # The scrubbed-env probe — exactly what runner_from_env runs.
        probe = subprocess.run(
            [str(wrapper), "--version"], capture_output=True, text=True,
            timeout=30, env={"PATH": "/usr/bin:/bin"})
        assert probe.returncode == 0
        assert "curio-preview-runner/1 playwright/" in probe.stdout

    def test_missing_umd_refuses_naming_the_fix(self, tmp_path, monkeypatch):
        # generate() resolves the React UMD files before the browser cache, so
        # this refusal needs the playwright package and no browser.
        monkeypatch.setattr(installer, "_node_modules", lambda: tmp_path / "ghost")
        with pytest.raises(SystemExit) as exc:
            installer.generate(tmp_path / "w")
        assert "React's UMD build" in str(exc.value)
        assert "npm install" in str(exc.value)
        assert not (tmp_path / "w").exists()  # never a wrapper that lies later

    def test_missing_browser_cache_refuses_naming_the_install(
            self, tmp_path, monkeypatch):
        import playwright.sync_api  # noqa: F401

        # generate() resolves the React UMD files BEFORE the browser cache, so
        # without a node_modules this reaches the wrong refusal and asserts on
        # a message about npm install. That is not hypothetical: CI runs this
        # suite inside the container image, which ships the built dist/ and
        # never node_modules. Stage just enough for the UMD gate to pass --
        # the UMD branch is test_missing_umd_refuses_naming_the_fix's subject,
        # not this one's.
        node_modules = tmp_path / "node_modules"
        for pkg, umd in (("react", "react.production.min.js"),
                         ("react-dom", "react-dom.production.min.js")):
            path = node_modules / pkg / "umd" / umd
            path.parent.mkdir(parents=True)
            path.write_text("// stub\n", encoding="utf-8")
        monkeypatch.setattr(installer, "_node_modules", lambda: node_modules)

        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
        with pytest.raises(SystemExit) as exc:
            installer.generate(tmp_path / "w")
        assert "playwright install chromium" in str(exc.value)

    @pytest.mark.preview_runner
    def test_runner_from_env_probes_the_wrapper(self, wrapper, monkeypatch):
        monkeypatch.setenv("CURIO_BUILD_PREVIEW_RUNNER", str(wrapper))
        runner = runner_from_env()
        assert runner is not None
        assert "curio-preview-runner/1" in runner.version


@pytest.mark.preview_runner
class TestRealPreview:
    def _run(self, wrapper, bundle, monkeypatch):
        monkeypatch.setenv("CURIO_BUILD_PREVIEW_RUNNER", str(wrapper))
        workspace = create_workspace("ref-runner-test")
        try:
            return run_preview(workspace, _preview_request(), bundle,
                               runner=runner_from_env(), limits=PREVIEW_LIMITS)
        finally:
            destroy_workspace(workspace)

    def test_five_states_render_with_real_dimensions_and_screenshots(
            self, wrapper, monkeypatch):
        result = self._run(wrapper, _GOOD_BUNDLE, monkeypatch)
        assert result.status == "ok", result.reasons
        assert result.registered == {"note-kind": ("note-behavior",)}
        states = result.states["note-kind"]
        assert sorted(states) == ["empty", "error", "loading",
                                  "malformed-input", "success"]
        for state, payload in states.items():
            assert payload["consoleErrors"] == [], (state, payload)
            assert payload["width"] >= 1 and payload["height"] >= 1  # MEASURED
        # Real PNGs, one per state, collected through the validator.
        assert sorted(result.screenshots) == [
            f"note-kind/{s}" for s in sorted(states)]
        for shot in result.screenshots.values():
            assert shot.startswith(b"\x89PNG")
        assert "curio-preview-runner/1" in result.runner_version

    def test_a_state_that_throws_fails_the_preview_naming_it(
            self, wrapper, monkeypatch):
        result = self._run(wrapper, _THROWING_BUNDLE, monkeypatch)
        assert result.status == "failed"
        joined = " | ".join(result.reasons)
        assert "note-kind/error" in joined
        assert "render exploded" in joined
        # The healthy states still rendered honestly.
        assert result.states["note-kind"]["success"]["consoleErrors"] == []

    def test_unregistered_behavior_key_fails(self, wrapper, monkeypatch):
        result = self._run(wrapper, b"// registers nothing\n", monkeypatch)
        assert result.status == "failed"
        assert any("never registered" in r for r in result.reasons)


@pytest.mark.preview_runner
class TestSchemaAgreementWithTheFake:
    def test_reference_report_satisfies_the_fake_pinned_shape(
            self, wrapper, monkeypatch, tmp_path):
        # One schema, two runners (the A15 rule): drive the REAL runner over
        # a plan directly and assert the report parses under the exact keys
        # the test fake (_FAKE_RUNNER) encodes.
        _ = monkeypatch
        workspace = create_workspace("ref-schema-test")
        try:
            from utk_curio.backend.app.packages.builder.preview import build_preview_document

            request = _preview_request()
            preview_dir = workspace.work_dir / "preview"
            preview_dir.mkdir(parents=True)
            (preview_dir / "note-kind.html").write_text(
                build_preview_document(request, _GOOD_BUNDLE, "note-kind"),
                encoding="utf-8")
            plan = {"contract": "1", "templates": [{
                "templateId": "note-kind", "behaviorKey": "note-behavior",
                "document": "preview/note-kind.html",
                "states": ["empty", "success"],
            }], "report": "preview/report.json"}
            (preview_dir / "plan.json").write_text(json.dumps(plan),
                                                   encoding="utf-8")
            from utk_curio.backend.app.packages.infrastructure.workspace import run_worker

            worker = run_worker(
                workspace,
                [str(wrapper), str(preview_dir / "plan.json")],
                limits=PREVIEW_LIMITS)
            assert worker.status == "ok", (worker.stderr_tail, worker.stdout_tail)
            report = json.loads(
                (workspace.output_dir / "preview" / "report.json").read_text())
            entry = report["templates"]["note-kind"]
            assert entry["registered"] == ["note-behavior"]
            for state in ("empty", "success"):
                s = entry["states"][state]
                assert set(s) >= {"consoleErrors", "width", "height", "screenshot"}
                assert s["screenshot"].startswith("preview/")
                assert (workspace.output_dir / s["screenshot"]).is_file()
        finally:
            destroy_workspace(workspace)


#: The deployment's pinned esbuild when one is set (CI's preview-runner job
#: sets it), else the one a developer machine keeps in its conda env.
_REAL_ESBUILD = Path(os.environ.get("CURIO_BUILD_ESBUILD")
                     or "/opt/anaconda3/envs/curio-feat/bin/esbuild")


@pytest.mark.preview_runner
class TestFullPipelineWithRealPreview:
    """dev/98 commit 2: the WHOLE stack, real: real esbuild compiles the
    behavior source, the real reference runner renders it in Chromium, and
    run_build's provenance carries the runner's verdict. Fails, naming the
    tool, when either pinned tool is absent."""

    def _require_toolchain(self, monkeypatch):
        _require_browser()
        if not _REAL_ESBUILD.is_file():
            _missing(f"the full-stack preview needs esbuild, and there is none at {_REAL_ESBUILD}: "
                     "set CURIO_BUILD_ESBUILD to one")
        monkeypatch.setenv("CURIO_BUILD_ESBUILD", str(_REAL_ESBUILD))

    def _behavior_request(self, source: str):
        return parse_build_request({
            "mode": "create",
            "manifest": {
                "id": "ai.test.fullpreview", "version": "1.0.0", "name": "FP",
                "publisher": "t", "description": "d", "compatibility": {"major": 1},
                "permissions": [],
                "dependencies": {"packages": {}, "python": {}, "js": {}},
                "templates": [{
                    "id": "note-kind", "label": "Note", "category": "visualization",
                    "engine": "javascript", "editor": "none", "hasCode": False,
                    "behavior": "note-behavior", "inputPorts": [], "outputPorts": [],
                }],
            },
            "files": {"sources/note.tsx": {"text": source}},
            "behaviorEntries": ["sources/note.tsx"],
            "previewTemplates": ["note-kind"],
        })

    _GOOD_SOURCE = (
        'import * as React from "react";\n'
        'declare global { interface Window { curio: any } }\n'
        'window.curio.registerBehavior("note-behavior",\n'
        '  (data: any, nodeState: any) => ({\n'
        '    contentComponent: React.createElement("div",\n'
        '      {style: {padding: "16px", width: "280px"}},\n'
        '      String((data && (data.content ?? data.code)) || "empty note")),\n'
        "  }));\n"
        "export {};\n"
    )

    def test_draft_builds_compiles_and_previews_ok(self, wrapper, monkeypatch,
                                                   tmp_curio):
        from utk_curio.backend.app.packages.builder import jobs as build_jobs
        from utk_curio.backend.app.packages.builder.compiler import toolchain_from_env
        from utk_curio.backend.app.packages.builder.pipeline import run_build

        self._require_toolchain(monkeypatch)
        monkeypatch.setenv("CURIO_BUILD_PREVIEW_RUNNER", str(wrapper))
        monkeypatch.delenv("CURIO_BUILD_PREVIEW_POLICY", raising=False)
        build_jobs.reset_registry()
        job = run_build("guest", self._behavior_request(self._GOOD_SOURCE),
                        toolchain=toolchain_from_env(),
                        preview_runner=runner_from_env())
        assert job.phase == "ready", job.to_payload()
        preview = job.result.preview
        assert preview["status"] == "ok"
        assert "curio-preview-runner/1" in preview["runnerVersion"]
        assert sorted(preview["states"]["note-kind"]) == [
            "empty", "error", "loading", "malformed-input", "success"]
        # Screenshots ride provenance as digest+size only (dev/96 posture).
        shots = preview["screenshots"]
        assert len(shots) == 5
        for meta in shots.values():
            assert set(meta) == {"sha256", "bytes"} and meta["bytes"] > 0

    def test_wrong_behavior_key_fails_the_build_at_preview(
            self, wrapper, monkeypatch, tmp_curio):
        from utk_curio.backend.app.packages.builder import jobs as build_jobs
        from utk_curio.backend.app.packages.builder.compiler import toolchain_from_env
        from utk_curio.backend.app.packages.builder.pipeline import run_build

        self._require_toolchain(monkeypatch)
        monkeypatch.setenv("CURIO_BUILD_PREVIEW_RUNNER", str(wrapper))
        build_jobs.reset_registry()
        source = self._GOOD_SOURCE.replace('"note-behavior"', '"wrong-key"')
        job = run_build("guest", self._behavior_request(source),
                        toolchain=toolchain_from_env(),
                        preview_runner=runner_from_env())
        assert job.phase == "failed"
        failures = " | ".join(e["message"] for e in job.events
                              if e["phase"] == "failed")
        assert "never registered" in failures
        assert job.result.status == "failed"
        assert job.result.artifact_digest is None  # unpreviewed never stages
