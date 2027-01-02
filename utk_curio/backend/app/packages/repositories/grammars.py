"""The files behind the grammars a package brings: each one's rules in its ``grammars/``, and the function of its modules that takes a document.

Repositories layer of the packages package: reads one package directory. What
a manifest may say of a grammar, and how its rules are written, is
``domain/grammars.py``. An install, a publish and a build refuse a package
whose files do not hold its grammars (:func:`refusal`); a run of a node and
the page that edits its document get the rules with :func:`rules`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from utk_curio.backend.app.packages.domain.function_nodes import KEYWORD_ONLY, FunctionSourceError
from utk_curio.backend.app.packages.domain.grammars import (
    GRAMMARS_DIR,
    MAX_RULES_BYTES,
    GrammarManifest,
    GrammarsError,
    rules_problem,
)
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.repositories.module_functions import PackageModules


def _number(text: str) -> float:
    """A number of a file of rules, or a refusal of one that JSON cannot hold:
    ``1e999`` is no number to the page, and nor are ``Infinity`` and ``NaN``."""
    number = float(text)
    if not math.isfinite(number):
        raise ValueError(f"{text} is no number that JSON can hold")
    return number


def rules(package_root: Path, grammar: GrammarManifest) -> dict:
    """The rules of *grammar*, from the package at *package_root*, as parsed.
    Raises :class:`GrammarsError` when the file is missing, too large, no JSON
    or none that both readers work through (``rules_problem``)."""
    path = Path(package_root) / grammar.schema
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise GrammarsError(f"{grammar.schema} is missing")
    if path.stat().st_size > MAX_RULES_BYTES:
        raise GrammarsError(f"{grammar.schema} is larger than {MAX_RULES_BYTES // 1024} KB")
    try:
        found = json.loads(path.read_text(encoding="utf-8"), parse_float=_number, parse_constant=_number)
    except UnicodeDecodeError:
        raise GrammarsError(f"{grammar.schema} is not UTF-8 text") from None
    except (ValueError, RecursionError) as exc:
        raise GrammarsError(f"{grammar.schema} is no JSON: {exc}") from None
    problem = rules_problem(found)
    if problem is not None:
        raise GrammarsError(f"{grammar.schema}: {problem}")
    return found


def refusal(package_root: Path, manifest: PackageManifest) -> str | None:
    """Why the grammars *manifest* names cannot be used with the files of the
    package at *package_root*, every problem named; None when they can."""
    if not manifest.grammars:
        return None
    modules = PackageModules(package_root, manifest)
    problems: list[str] = []
    for grammar in manifest.grammars.values():
        try:
            rules(package_root, grammar)
        except (GrammarsError, OSError) as exc:
            problems.append(f"the grammar {grammar.grammar_id}: {exc}")
        problems += _function_problems(modules, grammar)
    return "the package's grammars cannot be used: " + "; ".join(problems) if problems else None


def _function_problems(modules: PackageModules, grammar: GrammarManifest) -> list[str]:
    """Why Curio cannot give a document to the function *grammar* names."""
    where = f"the grammar {grammar.grammar_id} names {grammar.run}"
    if grammar.module not in modules:
        return [f"{where}, and the package ships no module {grammar.module} in sources/"]
    try:
        if grammar.function not in (modules.listed(grammar.module) or ()):
            return [f"{where}, which the module's __all__ does not list"]
        signature = modules.function(grammar.module, grammar.function)
    except (FunctionSourceError, OSError) as exc:
        return [f"{where}: {exc}"]
    if not signature.parameters or signature.parameters[0].kind == KEYWORD_ONLY:
        return [f"{where}, which takes no document: its first parameter does"]
    needed = [param.name for param in signature.parameters[1:] if not param.has_default]
    if needed:
        return [f"{where}, which cannot be called with a document alone: it needs {', '.join(needed)} too"]
    return [] if signature.doc else [f"{where}, whose docstring is empty: it says what the node does"]


__all__ = ["GRAMMARS_DIR", "GrammarsError", "refusal", "rules"]
