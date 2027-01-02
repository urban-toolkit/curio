"""What a server answers about the runs of a setup, and where its files lie, for
the code both of Curio's servers run.

A *setup* is what a node's input holds under ``server``, the address a person
typed, and ``ensemble``, a document in plain JSON. The backend asks that server
about it (``backend/app/execution/run_servers.py``), and the sandbox gives the
node's code a folder with the answer, the document and the files of the runs
(``sandbox/util/staging.py``), which ``curio_load_runs`` finds by the setup's
digest (``sandbox/util/loaded_runs.py``).

An answer comes from another machine, so it is data: :func:`checked` takes what
it knows of one, each word of its own kind and within its limit, and refuses the
rest whole. The sandbox checks what it is handed the same way
(:func:`handed`). Neither knows what a run computes.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from utk_curio.common.state_folder import state_folder

#: The function of node code that loads a setup's runs.
FUNCTION = "curio_load_runs"

#: What an input holds of a setup.
SETUP = ("server", "ensemble")

#: The words of an exchange with a server, the same on both sides.
PROTOCOL = 1

#: The limits both sides hold: of a request and an answer in bytes, of an
#: answer's runs and files, of one file in bytes and of all of them together.
MOST_REQUEST = 512 * 1024
MOST_ANSWER = 4 * 1024 * 1024
MOST_RUNS = 40
MOST_FILES = 20_000
MOST_FILE = 32 * 1024 * 1024
MOST_BYTES = 2 * 1024 * 1024 * 1024

#: The most characters of what an answer says of a run, of why a server refuses
#: a document, which can be a line for each run, and of an answer's shorter words.
MOST_SAYS = 2_000
MOST_REFUSED = 5_000
_MOST_WORD = 200

#: What a run can be. ``unknown`` is one the server does not have.
UNKNOWN = "unknown"
STATES = (UNKNOWN, "on hold", "waits its turn", "running", "done", "failed", "stopped")

#: What a person reads when a call of the function has no setup to ask about.
NO_SERVER = "The node above names no server. Write the server's address there, in the field Server."
NO_INPUT = (
    f"Give {FUNCTION} an input of the node, such as input_0. Curio asks the server before the node runs."
)

_ID_RE = re.compile(r"[0-9a-f]{16}")
_DIGEST_RE = re.compile(r"[0-9a-f]{64}")
_PART = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_NAME_RE = re.compile(rf"{_PART}(?:/{_PART}){{0,3}}")
#: The control characters but a tab and a line's end, and the halves of
#: characters that no text can be written with.
_CONTROL_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")


class Unreadable(ValueError):
    """An answer that Curio does not take."""


def digest(server: str, ensemble: dict) -> str:
    """What stands for a setup: the SHA-256 of its JSON, written one way."""
    told = json.dumps({"server": server, "ensemble": ensemble}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(told.encode("ascii")).hexdigest()


def root() -> Path:
    """The folder Curio keeps of its servers' runs, in its state folder."""
    return state_folder() / "server-runs"


def file_at(sha256: str) -> Path:
    """Where the file of a run with this digest lies."""
    return root() / "files" / sha256[:2] / sha256


def words(text: str, most: int = MOST_SAYS) -> str:
    """What a server wrote for people, without control characters and cut to
    *most* characters."""
    return _CONTROL_RE.sub("", text)[:most]


def checked(answer: object) -> dict:
    """A server's *answer*, parsed, as Curio takes it. :class:`Unreadable` for
    any other."""
    if not isinstance(answer, dict) or answer.get("protocol") != PROTOCOL:
        raise Unreadable
    told = answer.get("runs")
    if not isinstance(told, list) or len(told) > MOST_RUNS:
        raise Unreadable
    runs = [_run(run) for run in told]
    once = {run["id"]: run["files"] for run in runs}
    files = [file for of_a_run in once.values() for file in of_a_run]
    sizes = {file["sha256"]: file["size"] for file in files}
    if (
        any(once[run["id"]] != run["files"] for run in runs)
        or any(sizes[file["sha256"]] != file["size"] for file in files)
        or len(files) > MOST_FILES or sum(file["size"] for file in files) > MOST_BYTES
    ):
        raise Unreadable
    return {"protocol": PROTOCOL, "version": _word(answer.get("version")), "runs": runs}


def files_of(answer: dict) -> dict[str, dict[str, str]]:
    """The files of a checked *answer*: by each run's id, the digest of each by
    its name."""
    return {run["id"]: {file["name"]: file["sha256"] for file in run["files"]} for run in answer["runs"]}


def handed(server_runs: object) -> dict[str, dict]:
    """What a run's request hands the sandbox of the servers' answers, checked:
    by the digest of each setup its ``answer``, with the ``server`` it came
    from, its ``document`` and its ``files``. :class:`Unreadable` for any
    other."""
    if not isinstance(server_runs, dict):
        raise Unreadable
    found = {}
    for key, held in server_runs.items():
        answer, document = (held.get("answer"), held.get("document")) if isinstance(held, dict) else (None, None)
        server = answer.get("server") if isinstance(answer, dict) else None
        if not isinstance(server, str) or not isinstance(document, dict) or digest(server, document) != key:
            raise Unreadable
        answer = {**checked(answer), "server": server}
        if held.get("files") != files_of(answer):
            raise Unreadable
        found[key] = {"answer": answer, "document": document, "files": files_of(answer)}
    return found


def _run(run: object) -> dict:
    if not isinstance(run, dict) or run.get("state") not in STATES or not _fits(_ID_RE, run.get("id")):
        raise Unreadable
    new = run.get("new", False)
    if not isinstance(run.get("name"), str) or not isinstance(new, bool):
        raise Unreadable
    return {
        "name": _word(run["name"]), "from": _word(run.get("from")), "id": run["id"], "state": run["state"],
        "new": new, "step": _word(run.get("step")), "hours": _number(run.get("hours")), "done": _number(run.get("done")),
        "left_s": _number(run.get("left_s")), "says": _word(run.get("says"), MOST_SAYS),
        "files": _files(run.get("files", [])),
    }


def _files(files: object) -> list[dict]:
    if not isinstance(files, list) or len(files) > MOST_FILES:
        raise Unreadable
    kept = []
    for file in files:
        if not isinstance(file, dict):
            raise Unreadable
        name, sha256, size = file.get("name"), file.get("sha256"), file.get("size")
        if (
            not _fits(_NAME_RE, name) or len(name) > _MOST_WORD or not _fits(_DIGEST_RE, sha256)
            or type(size) is not int or not 0 < size <= MOST_FILE
        ):
            raise Unreadable
        kept.append({"name": name, "sha256": sha256, "size": size})
    # Each name is a place of its own, also where a disk takes two cases for one.
    names = {file["name"].lower() for file in kept}
    folders = {name[:at] for name in names for at in range(len(name)) if name[at] == "/"}
    if len(names) < len(kept) or names & folders:
        raise Unreadable
    return kept


def _fits(pattern: re.Pattern, text: object) -> bool:
    return isinstance(text, str) and pattern.fullmatch(text) is not None


def _word(text: object, most: int = _MOST_WORD) -> str | None:
    if text is None:
        return None
    if not isinstance(text, str):
        raise Unreadable
    return words(text, most)


def _number(value: object) -> int | float | None:
    if value is None or (type(value) in (int, float) and 0 <= value <= 1e9):
        return value
    raise Unreadable
