"""The vendored Autark schema is the file its record names.

``scripts/sync_autk_schema.py`` copies the JSON Schema autk-grammar publishes,
byte for byte, from its npm release, and records where it came from.
These tests check the copy against that record offline, and run the script
on a tarball built in the test where it would ask npm; the scheduled
``autk-schema`` workflow runs the script's ``--check``, which fetches the
recorded release again from npm.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tarfile
import urllib.error
from pathlib import Path

import jsonschema
import pytest

from utk_curio.backend.app.agents.domain import contracts

REPO_ROOT = Path(__file__).resolve().parents[4]
RECORD = contracts.AUTK_SCHEMA_PATH.with_name("autk-grammar.v1.source.json")
FRONTEND = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows"


def _load_script():
    path = REPO_ROOT / "scripts" / "sync_autk_schema.py"
    spec = importlib.util.spec_from_file_location("_scripts_sync_autk_schema", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


sync = _load_script()


def _npm_tarball(path: Path, members: dict) -> bytes:
    """A gzipped tarball at *path*, as npm packs a release, and its bytes: each
    of *members* by its name, a file of its bytes, or a folder for None."""
    with tarfile.open(path, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return path.read_bytes()


def test_the_copy_is_the_file_the_record_names():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    data = contracts.AUTK_SCHEMA_PATH.read_bytes()
    assert record["package"] == "@urban-toolkit/autk-grammar"
    assert hashlib.sha256(data).hexdigest() == record["sha256"]
    assert json.loads(data)["$id"] == record["id"]


def test_the_record_is_what_the_script_writes():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    data = contracts.AUTK_SCHEMA_PATH.read_bytes()
    assert sync.record_for(data, record["version"], record["source"]) == record
    assert sync.SCHEMA == contracts.AUTK_SCHEMA_PATH


def test_the_copy_is_the_schema_of_the_grammar_the_frontend_installs():
    """The record names the autk-grammar the frontend's lockfile installs, its
    release on npm. Moving the grammar without its schema fails here."""
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    lockfile = json.loads((FRONTEND / "package-lock.json").read_text(encoding="utf-8"))
    installed = lockfile["packages"]["node_modules/@urban-toolkit/autk-grammar"]
    assert installed["version"] == record["version"]
    assert record["source"] == "npm"
    assert installed["resolved"] == sync.tarball_url(record["version"])


def test_the_schema_is_a_valid_draft_07_schema():
    schema = contracts.load_autk_schema()
    validator = jsonschema.validators.validator_for(schema, default=jsonschema.Draft7Validator)
    validator.check_schema(schema)
    assert validator is jsonschema.Draft7Validator


def test_the_version_in_the_id_is_the_version_in_the_file_name():
    schema = contracts.load_autk_schema()
    # https://autarkjs.org/schema/autk-grammar/v1.json <-> autk-grammar.v1.json
    assert "/".join(schema["$id"].rsplit("/", 2)[-2:]) == contracts.AUTK_SCHEMA_PATH.name.replace(".", "/", 1)


class TestTheScript:
    @pytest.fixture
    def in_tmp(self, tmp_path, monkeypatch):
        """The script writing its copy and record in *tmp_path*, its repository."""
        monkeypatch.setattr(sync, "SCHEMA", tmp_path / "out" / "autk-grammar.v1.json")
        monkeypatch.setattr(sync, "RECORD", tmp_path / "out" / "autk-grammar.v1.source.json")
        monkeypatch.setattr(sync, "REPO_ROOT", tmp_path)
        return tmp_path

    @pytest.fixture
    def npm_copy(self, in_tmp):
        """The vendored schema with a record that names a release on npm."""
        data = contracts.AUTK_SCHEMA_PATH.read_bytes()
        sync.SCHEMA.parent.mkdir(parents=True)
        sync.SCHEMA.write_bytes(data)
        sync.RECORD.write_text(json.dumps(sync.record_for(data, "9.9.9", "npm")), encoding="utf-8")
        return data

    def test_check_passes_when_the_release_matches(self, npm_copy, monkeypatch, capsys):
        asked = []
        monkeypatch.setattr(sync, "fetch_release", lambda version: asked.append(version) or npm_copy)
        assert sync.main(["--check"]) == 0
        assert asked == ["9.9.9"]
        assert "matches @urban-toolkit/autk-grammar@9.9.9 on npm" in capsys.readouterr().out

    def test_check_fails_and_names_the_fix_when_it_differs(self, npm_copy, monkeypatch, capsys):
        monkeypatch.setattr(sync, "fetch_release", lambda version: b"{}")
        assert sync.main(["--check"]) == 1
        assert "sync_autk_schema.py --version 9.9.9" in capsys.readouterr().out

    def test_a_local_build_is_vendored_with_its_record(self, tmp_path, monkeypatch):
        built = tmp_path / "autk-grammar-schema.json"
        built.write_bytes(b'{"$id": "https://example.test/v1.json"}')
        monkeypatch.setattr(sync, "SCHEMA", tmp_path / "out" / "autk-grammar.v1.json")
        monkeypatch.setattr(sync, "RECORD", tmp_path / "out" / "autk-grammar.v1.source.json")
        monkeypatch.setattr(sync, "REPO_ROOT", tmp_path)
        assert sync.main(["--from", str(built), "--version", "9.9.9"]) == 0
        assert sync.SCHEMA.read_bytes() == built.read_bytes()
        record = json.loads(sync.RECORD.read_text(encoding="utf-8"))
        assert record["version"] == "9.9.9" and record["source"] == "local build"
        assert record["id"] == "https://example.test/v1.json"

    def test_a_release_missing_from_npm_is_named(self, monkeypatch):
        def _not_found(url, timeout):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

        monkeypatch.setattr(sync.urllib.request, "urlopen", _not_found)
        with pytest.raises(SystemExit, match="autk-grammar@0.0.0 could not be fetched from npm: HTTP 404"):
            sync.fetch_release("0.0.0")

    def test_a_release_is_vendored_from_its_npm_tarball_with_its_record(self, in_tmp, monkeypatch, capsys):
        """The script asks npm for the release's tarball and copies the schema
        it ships, byte for byte, with a record that names the release."""
        schema = contracts.AUTK_SCHEMA_PATH.read_bytes()
        archive = _npm_tarball(in_tmp / "autk-grammar-9.9.9.tgz", {
            "package/package.json": b'{"name": "@urban-toolkit/autk-grammar", "version": "9.9.9"}',
            sync.MEMBER: schema,
        })
        asked = []

        def _npm(url, timeout):
            asked.append((url, timeout))
            return io.BytesIO(archive)

        monkeypatch.setattr(sync.urllib.request, "urlopen", _npm)
        assert sync.main(["--version", "9.9.9"]) == 0
        assert asked == [(sync.tarball_url("9.9.9"), 60)]
        assert sync.SCHEMA.read_bytes() == schema
        assert json.loads(sync.RECORD.read_text(encoding="utf-8")) == sync.record_for(schema, "9.9.9", "npm")
        assert "from npm (@urban-toolkit/autk-grammar@9.9.9)" in capsys.readouterr().out

    @pytest.mark.parametrize("members", [
        {"package/package.json": b"{}"},
        {"package/package.json": b"{}", "package/build/autk-grammar-schema.json": None},
    ], ids=["no schema", "a folder in its place"])
    def test_a_release_that_does_not_ship_the_schema_is_named(self, tmp_path, monkeypatch, members):
        archive = _npm_tarball(tmp_path / "autk-grammar-9.9.9.tgz", members)
        monkeypatch.setattr(sync.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(archive))
        with pytest.raises(SystemExit, match="autk-grammar@9.9.9 does not ship package/build/autk-grammar-schema.json"):
            sync.fetch_release("9.9.9")
