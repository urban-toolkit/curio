"""The functions the modules of a package offer, read from its folder: a module is parsed, never imported or run (``domain/function_nodes.py``).

Repositories layer of the packages package. The Node Catalog's lists and
dialogs read it (``application/function_nodes.py``), and so does the check of
the functions a package's tools name (``repositories/tools.py``).
"""

from __future__ import annotations

from pathlib import Path

from utk_curio.backend.app.packages.domain.function_nodes import (
    FunctionSignature,
    FunctionSourceError,
    listed_names,
    read_function,
    read_functions,
)
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.repositories.python_modules import module_files

#: At most this many module files of one package are read.
MAX_MODULE_FILES = 200

#: A module file larger than this is not read.
MAX_SOURCE_BYTES = 1_000_000


def _read_source(path: Path, module: str) -> str:
    if path.stat().st_size > MAX_SOURCE_BYTES:
        raise FunctionSourceError(f"{module} is larger than {MAX_SOURCE_BYTES:,} bytes, so it is not read.")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise FunctionSourceError(f"{module} is not UTF-8 text.") from None


class PackageModules:
    """The modules of the package at *package_root*, read for the functions
    they offer: each module's source is read once, and a module follows the
    names its ``__all__`` imports from the package's other modules
    (``read_functions``'s lookup)."""

    def __init__(self, package_root: Path, manifest: PackageManifest):
        self.files = module_files(package_root, manifest)
        self._paths = dict(self.files)
        self._texts: dict[str, str | Exception] = {}

    def __contains__(self, module: str) -> bool:
        return module in self._paths

    def _text(self, module: str) -> str | Exception:
        if module not in self._texts:
            try:
                self._texts[module] = _read_source(self._paths[module], module)
            except (FunctionSourceError, OSError) as exc:
                self._texts[module] = exc
        return self._texts[module]

    def _is_package(self, module: str) -> bool:
        return self._paths[module].name == "__init__.py"

    def lookup(self, module: str) -> tuple[str, bool] | None:
        """``(source, is a package's __init__.py)`` of a module the package ships, else None."""
        if module not in self._paths:
            return None
        text = self._text(module)
        return None if isinstance(text, Exception) else (text, self._is_package(module))

    def listed(self, module: str) -> list[str] | None:
        """The names *module*'s ``__all__`` lists, None when it has none
        (``listed_names``). Raises as :meth:`functions` does."""
        text = self._text(module)
        if isinstance(text, Exception):
            raise text
        return listed_names(text, module)

    def functions(self, module: str) -> list[FunctionSignature]:
        """What *module* offers. Raises ``FunctionSourceError`` or ``OSError``
        when it cannot be read, as ``read_functions`` does on one that does not parse."""
        text = self._text(module)
        if isinstance(text, Exception):
            raise text
        return read_functions(text, module, package=self._is_package(module), lookup=self.lookup)

    def function(self, module: str, name: str) -> FunctionSignature:
        """The function *name* *module* offers, one a node can call (``read_function``)."""
        text = self._text(module)
        if isinstance(text, Exception):
            raise text
        return read_function(text, module, name, package=self._is_package(module), lookup=self.lookup)

    def offered(self, names: frozenset[str] | None = None) -> list[tuple[str, str | None, list[FunctionSignature]]]:
        """``(module, problem, functions)`` for each module, in module order, at
        most MAX_MODULE_FILES of them; with *names*, those whose top-level name
        is one of them. A module that cannot be read carries its problem and no
        functions."""
        out: list[tuple[str, str | None, list[FunctionSignature]]] = []
        for module, _path in self.files[:MAX_MODULE_FILES]:
            if names is not None and module.split(".", 1)[0] not in names:
                continue
            try:
                out.append((module, None, self.functions(module)))
            except (FunctionSourceError, OSError) as exc:
                out.append((module, str(exc), []))
        return out
