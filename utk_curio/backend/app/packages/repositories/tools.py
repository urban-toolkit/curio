"""The files behind the tools a package defines for Curio's agents: its ``tools.md`` and the functions its modules offer.

Repositories layer of the packages package: reads one package directory. What
a manifest may say of a tool is ``domain/tools.py``. What an agent is told of
each tool is the package's ``tools.md``, in the form of Curio's own and read by
the same parser (``agents/domain/tool_pages.py``), and what answers a call is a
function of the package's modules, which is read and never imported here
(``module_functions.py``). An install, a publish and a build refuse a package
these files do not hold the tools of (:func:`refusal`); a run reads the page
with :func:`page_texts` (``agents/application/run_tools.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from utk_curio.backend.app.agents.domain import agent_text, tool_pages
from utk_curio.backend.app.packages.domain.function_nodes import (
    POSITIONAL_ONLY,
    KEYWORD_ONLY,
    FunctionSignature,
    FunctionSourceError,
)
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.domain.tools import ToolManifest
from utk_curio.backend.app.packages.repositories.module_functions import PackageModules

#: What the agents are told of the package's tools, one section each.
TOOLS_FILE = "tools.md"
#: The most bytes of it: every run that holds the tools is told what it says.
MAX_PAGE_BYTES = 64 * 1024


def page_texts(package_root: Path) -> Mapping[str, tool_pages.ToolText]:
    """What the ``tools.md`` of the package at *package_root* says of each
    tool, by the tool's id, and the texts several tools share
    (``tool_pages.SHARED_PARAMETERS``). No marker of it is filled. Raises
    ``agent_text.AgentTextError`` when the package has no such page, or one
    that is too large, is not UTF-8 text or breaks the form."""
    page = Path(package_root) / TOOLS_FILE
    if page.is_symlink() or not page.is_file():
        raise agent_text.AgentTextError(f"{TOOLS_FILE} is missing: it tells an agent what each tool does")
    if page.stat().st_size > MAX_PAGE_BYTES:
        raise agent_text.AgentTextError(f"{TOOLS_FILE} is larger than {MAX_PAGE_BYTES // 1024} KiB")
    try:
        text = page.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise agent_text.AgentTextError(f"{TOOLS_FILE} is not UTF-8 text") from None
    return tool_pages.read(text, TOOLS_FILE)


def refusal(package_root: Path, manifest: PackageManifest) -> str | None:
    """Why the tools *manifest* defines cannot be used with the files of the
    package at *package_root*, every problem named; None when they can, and
    for a package that defines none and has no ``tools.md``."""
    problems = _problems(package_root, manifest)
    return "the package's tools for agents cannot be used: " + "; ".join(problems) if problems else None


def _problems(package_root: Path, manifest: PackageManifest) -> list[str]:
    page = Path(package_root) / TOOLS_FILE
    if not manifest.tools:
        there = page.is_symlink() or page.exists()
        return [f"{TOOLS_FILE} tells agents of tools, and manifest.json defines none"] if there else []
    try:
        texts = page_texts(package_root)
    except (agent_text.AgentTextError, OSError) as exc:
        problems = [str(exc)]
    else:
        problems = _page_problems(texts, manifest.tools)
    modules = PackageModules(package_root, manifest)
    for tool in manifest.tools:
        problems += _function_problems(modules, tool)
    return problems


def _page_problems(texts: Mapping[str, tool_pages.ToolText], tools: tuple[ToolManifest, ...]) -> list[str]:
    """What the page *texts* leaves out of *tools*, or says of what they are not."""
    problems = [
        f"{TOOLS_FILE} has a section {name}, which is no tool of manifest.json"
        for name in texts if name != tool_pages.SHARED_PARAMETERS and all(name != tool.tool_id for tool in tools)
    ]
    shared = texts[tool_pages.SHARED_PARAMETERS].parameters if tool_pages.SHARED_PARAMETERS in texts else {}
    taken: set[str] = set()
    for tool in tools:
        if tool.tool_id == tool_pages.SHARED_PARAMETERS:
            problems.append(f"no tool can be called {tool.tool_id}, the section of {TOOLS_FILE} with the texts "
                            "several tools share")
            continue
        paths = tool_pages.paths_of(tool.offered) | set(tool.added)
        taken |= paths
        if tool.tool_id not in texts:
            problems.append(f"{TOOLS_FILE} has no section {tool.tool_id}")
            continue
        text, where = texts[tool.tool_id], f"{TOOLS_FILE}, section {tool.tool_id}"
        told = text.native_description or text.description
        if not text.description:
            problems.append(f"{where} says nothing of what the tool does")
        elif len(told) > tool_pages.NATIVE_DESCRIPTION_MAX:
            problems.append(
                f"{where}: a model that calls tools natively takes a description of at most "
                f"{tool_pages.NATIVE_DESCRIPTION_MAX:,} characters, and this one has {len(told):,}: "
                "a shorter one goes under ### Native"
            )
        problems += [f"{where} tells of the parameter {path}, which the tool does not take"
                     for path in text.parameters if path not in paths]
        problems += [f"{where} tells nothing of the parameter {name}"
                     for name in tool.parameters if name not in text.parameters and name not in shared]
        problems += [f"{where}: {problem}" for problem in _message_problems(text.messages)]
    problems += [f"{TOOLS_FILE}, section {tool_pages.SHARED_PARAMETERS} tells of the parameter {path}, "
                 "which no tool takes" for path in shared if path not in taken]
    return problems


def _message_problems(messages: Mapping[str, str]) -> list[str]:
    """Why Curio could not say *messages*, a tool's own words by the id of the
    message of Curio's they take the place of: it has no such message, or no
    value for a place they name."""
    curios = agent_text.sections(agent_text.MESSAGES_PAGE)
    problems = []
    for name, text in messages.items():
        if name not in curios:
            problems.append(f"Curio has no message {name}")
        elif unknown := sorted(agent_text.places(text) - agent_text.places(curios[name])):
            problems.append(f"the message {name} has no value for {', '.join('{' + place + '}' for place in unknown)}")
    return problems


def _function_problems(modules: PackageModules, tool: ToolManifest) -> list[str]:
    """Why Curio cannot call the function *tool* names."""
    where = f"the tool {tool.tool_id} names {tool.module}:{tool.function}"
    if tool.module not in modules:
        return [f"{where}, and the package ships no module {tool.module} in sources/"]
    try:
        if tool.function not in (modules.listed(tool.module) or ()):
            return [f"{where}, which the module's __all__ does not list"]
        signature = modules.function(tool.module, tool.function)
    except (FunctionSourceError, OSError) as exc:
        return [f"{where}: {exc}"]
    return [f"{where}, {problem}" for problem in _call_problems(signature, tool)]


def _call_problems(signature: FunctionSignature, tool: ToolManifest) -> list[str]:
    """Why a call of *tool* does not fit *signature*: Curio gives the function
    what the tool takes first, then each parameter of the call by its name."""
    if not signature.parameters or signature.parameters[0].kind == KEYWORD_ONLY:
        return [f"which has no first parameter for the {tool.takes} the tool takes"]
    first, *others = signature.parameters
    if first.name in tool.parameters:
        return [f"whose first parameter, {first.name}, is for the {tool.takes} the tool takes"]
    by_name = {param.name: param for param in others if param.kind != POSITIONAL_ONLY}
    problems = [f"which takes no parameter {name} by its name" for name in tool.parameters if name not in by_name]
    problems += [f"which cannot be called without {param.name}, and the tool's required does not list it"
                 for param in others if not param.has_default and param.name not in tool.required]
    return problems
