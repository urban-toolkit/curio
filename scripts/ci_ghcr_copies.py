"""GHCR copies of the Docker Hub images CI runs beside Curio, at their pinned
digests, so the jobs that run them pull nothing from Docker Hub. Docker Hub
refused pulls of alpine in two jobs on 12-16, one with a 502 and one asking
an anonymous pull for a password.

Each copy is in the CI image's own package, ghcr.io/<owner>/<repo>-ci, tagged
copy-<name>-<tag>-<first 12 hex of the digest>, at the digest of its pin:

* the bucket mount service's rclone, and the web search's SearXNG, at the
  digests the deploy pins, read from the one ``image:`` line of
  docker/docker-compose.bucket-mounts.yml and docker/docker-compose.searxng.yml
  as deploy.yml reads them, so a new pin there is a new copy here;
* python:3.12-alpine at PYTHON's digest: the bucket-mounts job's stand-in for
  Curio's container (docker/docker-compose.ci-bucket-mounts.yml), the
  container its web search check runs in, and the image the reclaim-hand-back
  job's root-owned file is written with.

    python3 scripts/ci_ghcr_copies.py copy
    python3 scripts/ci_ghcr_copies.py env

copy is the copy-images job's, the one job that may write the package. A copy
already there at its digest stays as it is, and Docker Hub is not asked. One
not there yet is copied whole, every platform, by ``docker buildx imagetools
create``, which copies a single source as it is, and then looked up at its
digest, so a copy at any other digest fails the job. Docker Hub is read once
per pin, by the first run after it changes.

env prints, for $GITHUB_ENV, the variable that names each copy by its digest:
CURIO_CI_RCLONE_IMAGE, CURIO_CI_SEARXNG_IMAGE and CURIO_CI_PYTHON_IMAGE, which
the CI compose overlays (docker-compose.ci-bucket-mounts.yml,
docker-compose.ci-searxng.yml) and the jobs read. It reads no registry.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: python:3.12-alpine at the digest Docker Hub gave that tag on 12-17: its
#: index, every platform.
PYTHON = "python:3.12-alpine@sha256:cacea6413405af7efdaae645a67f890109dc8a3b5f138162491a2e56e87306a8"

#: Each copy: the variable that names it, and its pin, a compose file of the
#: deploy whose one image line pins it, or the pin itself.
COPIES = (
    ("CURIO_CI_RCLONE_IMAGE", "docker/docker-compose.bucket-mounts.yml"),
    ("CURIO_CI_SEARXNG_IMAGE", "docker/docker-compose.searxng.yml"),
    ("CURIO_CI_PYTHON_IMAGE", PYTHON),
)

#: A pin: a Docker Hub name, a tag and a digest.
PIN = re.compile(r"^(?P<name>[a-z0-9]+(?:[._/-][a-z0-9]+)*):(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]*)"
                 r"@(?P<digest>sha256:[0-9a-f]{64})$")

USAGE = "usage: ci_ghcr_copies.py copy | env"


def say(line: str) -> None:
    print(line, flush=True)


def pinned(where: str) -> str:
    """The pin *where* names: itself, or the one image line of a compose file
    of the checkout, read as deploy.yml reads it (sed -n 's/^    image: //p')."""
    if PIN.match(where):
        return where
    lines = (ROOT / where).read_text(encoding="utf-8").splitlines()
    images = [line[len("    image: "):].strip() for line in lines if line.startswith("    image: ")]
    if len(images) != 1:
        raise SystemExit(f"{where} has {len(images)} image lines, not one")
    if not PIN.match(images[0]):
        raise SystemExit(f"{where} pins {images[0]}, not a name, a tag and a digest")
    return images[0]


def package() -> str:
    """The CI image's package, where the copies are."""
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if not repository:
        raise SystemExit("GITHUB_REPOSITORY is not set")
    return f"ghcr.io/{repository.lower()}-ci"


def copies() -> list[tuple[str, str, str, str, str]]:
    """(variable, pin, its source on Docker Hub by its digest, the copy's
    tag, the copy by its digest) of each copy."""
    found = []
    for variable, where in COPIES:
        pin = pinned(where)
        parts = PIN.match(pin)
        name = parts["name"].rsplit("/", 1)[-1]
        digest = parts["digest"]
        tag = f"{package()}:copy-{name}-{parts['tag']}-{digest[len('sha256:'):][:12]}"
        found.append((variable, pin, f"docker.io/{parts['name']}@{digest}", tag, f"{package()}@{digest}"))
    return found


def there(reference: str) -> bool:
    """Whether the registry has *reference*, an image by its digest."""
    done = subprocess.run(["docker", "buildx", "imagetools", "inspect", reference],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return done.returncode == 0


def copy() -> int:
    for _, pin, source, tag, by_digest in copies():
        if there(by_digest):
            say(f"{pin}: copied before, {by_digest}")
            continue
        say(f"{pin}: copying {source} to {tag}")
        made = subprocess.run(["docker", "buildx", "imagetools", "create", "--tag", tag, source], check=False)
        if made.returncode != 0:
            say(f"::error::the copy of {pin} to {tag} failed with exit {made.returncode}")
            return made.returncode
        if not there(by_digest):
            say(f"::error::the copy of {pin} at {tag} is not at the pin's digest: no {by_digest}")
            return 1
        say(f"{pin}: copied, {by_digest}")
    return 0


def env() -> int:
    for variable, _, _, _, by_digest in copies():
        print(f"{variable}={by_digest}")
    return 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["copy"]:
        return copy()
    if argv[1:] == ["env"]:
        return env()
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
