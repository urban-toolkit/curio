"""The page's own code that the server runs in Node.

An Autark node whose document only loads data runs, in the browser, as the
autk-db JavaScript ``compileDataSpecToAutkDbJs`` (``adapters/node/
autkDataCompile.ts``) writes for its ``data`` section. A run on the server
compiles it with that same TypeScript (:func:`compile_data_spec`). And the
names a dataflow's texts call tables by follow a connection an agent or a
program takes out as they follow one a person deletes on the canvas, by
``utils/references/followedNames.ts`` (:func:`follow_names`).
``webpack.autk-data.config.js`` bundles both into ``dist/autk-data-compile.cjs``,
built with the frontend and shipped beside it, which Node runs.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

#: The bundle's name in the built frontend's ``dist/``.
COMPILER_NAME = "autk-data-compile.cjs"

#: How long one compile may take, in seconds. It reads a document and writes
#: text; Node's start is most of it.
COMPILE_TIMEOUT = 60


class AutkCompileError(RuntimeError):
    """Node could not do what it was asked: the data section could not be
    compiled, or the names not followed. ``payload`` carries the message
    the run shows on the node, as a sandbox failure's does. ``refused``:
    whether the compiler ran and refused what it was given, where any other
    failure is this server's own."""

    def __init__(self, message: str, *, refused: bool = False):
        super().__init__(message)
        self.payload = {"message": message}
        self.refused = refused


def frontend_dir() -> Path:
    """``utk_curio/frontend/urban-workflows``, in a clone and in a pip install."""
    return Path(__file__).resolve().parent.parent / "frontend" / "urban-workflows"


def compiler_path(root: Path | str | None = None) -> Path:
    """Where the built frontend under *root* (default: :func:`frontend_dir`)
    keeps the compiler."""
    return Path(root or frontend_dir()) / "dist" / COMPILER_NAME


def is_here() -> bool:
    """Whether this server can compile: the built frontend's compiler and a
    Node to run it are here."""
    return compiler_path().is_file() and shutil.which("node") is not None


def compile_data_spec(spec_text: str) -> str:
    """The autk-db JavaScript the browser posts for the Autark document
    *spec_text*, whose references are already resolved: its data section's
    relative file URLs resolved against the sandbox's backend token, then
    compiled. Raises :class:`AutkCompileError`."""
    return _in_node(
        [], spec_text, needs="an Autark data node needs it to run on the server",
        slow="Compiling the Autark data section", failed="The Autark data section could not be compiled",
    )


def follow_names(before: dict, after: dict, tables: dict) -> dict:
    """The texts of *after* whose names followed the change from *before*, by
    node, each ``{"code"?, "widgets"?}``: ``followNames`` on two graphs of
    ``nodes`` and ``edges``. *tables* gives what the output each edge brings
    holds, by its id. Raises :class:`AutkCompileError`, for a frontend built
    before the bundle knew names too, which compiles whatever it is asked."""
    answer = _in_node(
        ["names"], json.dumps({"before": before, "after": after, "tables": tables}),
        needs="the names of a dataflow's tables need it to follow a connection",
        slow="Following the names of the tables", failed="The names of the tables could not follow the connection",
    )
    try:
        return json.loads(answer)
    except ValueError as exc:
        raise AutkCompileError(
            "The frontend was built before this version of Curio. Start Curio with --force-rebuild to build it again."
        ) from exc


def _in_node(args: list, asked: str, *, needs: str, slow: str, failed: str) -> str:
    """What the bundle answers *asked* in Node, called with *args*. *needs*,
    *slow* and *failed* are the words for what a failure keeps from being done."""
    bundle = compiler_path()
    if not bundle.is_file():
        raise AutkCompileError(
            f"The Autark data compiler is missing from the built frontend ({bundle}). "
            "Start Curio again to build the frontend."
        )
    node = shutil.which("node")
    if node is None:
        raise AutkCompileError(f"Node.js is not installed, and {needs}.")
    try:
        done = subprocess.run(
            [node, str(bundle), *args],
            input=asked, capture_output=True, text=True, encoding="utf-8",
            timeout=COMPILE_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        raise AutkCompileError(f"{slow} took more than {COMPILE_TIMEOUT} s.") from exc
    if done.returncode != 0 or not done.stdout.strip():
        # Node prints the stack, then its version: the error's own line says why.
        lines = [line.strip() for line in (done.stderr or "").splitlines() if line.strip()]
        reason = next((line for line in lines if "Error" in line.split(":", 1)[0]), None)
        raise AutkCompileError(
            f"{failed}: {reason or (lines[-1] if lines else 'no output')}", refused=done.returncode == 1)
    return done.stdout
