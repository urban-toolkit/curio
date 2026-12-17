"""scripts/ci_ghcr_copies.py: the GHCR copies of the Docker Hub images CI runs
beside Curio, each named by the digest of its pin, the deploy's pins read from
its compose files as deploy.yml reads them, and a copy made only when it is
not there yet, which must land at that digest."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
RCLONE = "rclone/rclone:1.76.0@sha256:" + "a" * 64
SEARXNG = "searxng/searxng:2026.11.11-626105eec@sha256:" + "b" * 64


def _load():
    path = REPO_ROOT / "scripts" / "ci_ghcr_copies.py"
    spec = importlib.util.spec_from_file_location("_scripts_ci_ghcr_copies", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


copies = _load()
PYTHON_DIGEST = copies.PYTHON.split("@", 1)[1]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A checkout whose deploy files pin RCLONE and SEARXNG as the real ones
    pin theirs, in the repository Owner/Curio: its docker folder."""
    docker = tmp_path / "docker"
    docker.mkdir()
    (docker / "docker-compose.bucket-mounts.yml").write_text(
        f"services:\n  bucket-mounts:\n    image: {RCLONE}\n    init: true\n\n  curio:\n    networks:\n      - default\n",
        encoding="utf-8",
    )
    (docker / "docker-compose.searxng.yml").write_text(f"services:\n  searxng:\n    image: {SEARXNG}\n", encoding="utf-8")
    monkeypatch.setattr(copies, "ROOT", tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "Owner/Curio")
    return docker


class _Registry:
    """``docker buildx imagetools`` as the package answers it: inspect finds
    what it holds, and create puts its source there, at the source's digest
    or at *lands*."""

    def __init__(self, held=(), lands=None):
        self.held = set(held)
        self.lands = lands
        self.calls = []

    def run(self, command, **_):
        self.calls.append(command)
        if command[:4] == ["docker", "buildx", "imagetools", "inspect"]:
            return subprocess.CompletedProcess(command, 0 if command[4] in self.held else 1)
        if command[:4] == ["docker", "buildx", "imagetools", "create"]:
            self.held.add(f"ghcr.io/owner/curio-ci@{self.lands or command[-1].split('@', 1)[1]}")
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(f"not a call of the registry: {command}")

    def created(self):
        return [command[4:] for command in self.calls if command[3] == "create"]


def test_env_names_each_copy_in_the_ci_images_package_by_the_digest_of_its_pin(checkout, capsys):
    assert copies.main(["ci_ghcr_copies.py", "env"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        f"CURIO_CI_RCLONE_IMAGE=ghcr.io/owner/curio-ci@sha256:{'a' * 64}",
        f"CURIO_CI_SEARXNG_IMAGE=ghcr.io/owner/curio-ci@sha256:{'b' * 64}",
        f"CURIO_CI_PYTHON_IMAGE=ghcr.io/owner/curio-ci@{PYTHON_DIGEST}",
    ]


def test_the_stand_ins_pin_is_python_3_12_alpine_at_a_digest():
    pin = copies.PIN.match(copies.PYTHON)

    assert (pin["name"], pin["tag"]) == ("python", "3.12-alpine")


@pytest.mark.parametrize(
    "image", ["rclone/rclone:1.76.0", f"rclone/rclone@sha256:{'a' * 64}", "rclone/rclone:latest", ""],
)
def test_a_deploy_file_whose_image_is_not_a_tag_at_a_digest_stops_the_job(checkout, image):
    (checkout / "docker-compose.bucket-mounts.yml").write_text(
        f"services:\n  bucket-mounts:\n    image: {image}\n", encoding="utf-8",
    )

    with pytest.raises(SystemExit, match="not a name, a tag and a digest"):
        copies.main(["ci_ghcr_copies.py", "env"])


def test_a_deploy_file_of_two_image_lines_stops_the_job(checkout):
    (checkout / "docker-compose.searxng.yml").write_text(
        f"services:\n  searxng:\n    image: {SEARXNG}\n  other:\n    image: {SEARXNG}\n", encoding="utf-8",
    )

    with pytest.raises(SystemExit, match="has 2 image lines, not one"):
        copies.main(["ci_ghcr_copies.py", "env"])


def test_a_copy_already_there_is_left_alone_and_one_not_there_yet_is_copied_from_its_digest(checkout, monkeypatch, capsys):
    registry = _Registry(held={f"ghcr.io/owner/curio-ci@sha256:{'a' * 64}"})
    monkeypatch.setattr(subprocess, "run", registry.run)

    assert copies.main(["ci_ghcr_copies.py", "copy"]) == 0

    assert registry.created() == [
        ["--tag", f"ghcr.io/owner/curio-ci:copy-searxng-2026.11.11-626105eec-{'b' * 12}",
         f"docker.io/searxng/searxng@sha256:{'b' * 64}"],
        ["--tag", f"ghcr.io/owner/curio-ci:copy-python-3.12-alpine-{PYTHON_DIGEST[len('sha256:'):][:12]}",
         f"docker.io/python@{PYTHON_DIGEST}"],
    ]
    said = capsys.readouterr().out
    assert f"{RCLONE}: copied before, ghcr.io/owner/curio-ci@sha256:{'a' * 64}" in said
    assert f"{SEARXNG}: copied, ghcr.io/owner/curio-ci@sha256:{'b' * 64}" in said


def test_a_copy_that_lands_at_another_digest_fails_the_job_and_copies_nothing_more(checkout, monkeypatch, capsys):
    registry = _Registry(lands="sha256:" + "c" * 64)
    monkeypatch.setattr(subprocess, "run", registry.run)

    assert copies.main(["ci_ghcr_copies.py", "copy"]) == 1

    assert len(registry.created()) == 1
    assert (f"::error::the copy of {RCLONE} at ghcr.io/owner/curio-ci:copy-rclone-1.76.0-{'a' * 12} "
            f"is not at the pin's digest: no ghcr.io/owner/curio-ci@sha256:{'a' * 64}") in capsys.readouterr().out


def test_a_copy_that_fails_fails_the_job_with_its_exit(checkout, monkeypatch, capsys):
    def run(command, **_):
        return subprocess.CompletedProcess(command, 1 if command[3] == "inspect" else 7)

    monkeypatch.setattr(subprocess, "run", run)

    assert copies.main(["ci_ghcr_copies.py", "copy"]) == 7
    assert "failed with exit 7" in capsys.readouterr().out


@pytest.mark.parametrize("args", [[], ["push"], ["env", "copy"]])
def test_a_call_it_does_not_know_says_how_to_call_it(args, capsys):
    assert copies.main(["ci_ghcr_copies.py", *args]) == 2
    assert capsys.readouterr().err.startswith("usage: ci_ghcr_copies.py copy | env")
