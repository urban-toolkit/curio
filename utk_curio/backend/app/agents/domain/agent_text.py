"""Agent text: the pages and prompts Curio's agents read, rendered once.

Everything an agent Curio ships reads lives in ``agents/``, the Agent
Catalog's folder:

- The base entry, the folder whose manifest says ``kind: base``
  (``agents/agent.curio.builtin@1``), holds the pages every agent Curio ships
  reads: the preamble, the rules the agents' prompts include, and the index
  of the worked examples. Its manifest lists them (``pages``). Any agent, a
  user's included, names a page as ``curio:<path>``. The base entry is no
  agent: no catalog lists it and no agent delegates to it.
- Each agent Curio ships keeps its own prompts in its folder,
  ``agents/<id>@<major>/prompts/``, named by its manifest.

What the agents know of each feature of Curio is a skill, in the root
``skills/`` folder (``skills.py`` reads them): a skill's text is its
``SKILL.md`` without its frontmatter, its body.

Each file is a hand-written source. A fact the code owns is a marker in it,
``{{field}}`` or ``{{field:argument}}``, which ``contracts.render_template``
fills from ``contracts.PROMPT_FIELDS``. ``{{include:<path>}}`` puts another
page of the base entry there whole, and ``{{skill:<name>}}`` the body of a
skill Curio ships. Nothing is generated or committed.

When the backend starts (``create_app``), :func:`render_at_start` renders
every page, skill and prompt once, and a read returns that render. That a
page's file stays inside the base entry is checked once per page, too
(:func:`page_file`). Under ``curio.py start --dev`` (``CURIO_DEV=1``) a read
renders the file again, and checks it again, so an edit shows on the next run.

The texts the runtime composes a run's turns from (the tools, the reply
protocol, the frames around what a run is given) are sections of pages: a
``## <name>`` line, then the text, which :func:`section` reads by name from
the page's render. A value only the run knows, such as a node's id, has its
place in a section as ``{name}``, which :func:`fill` fills. What a check tells
a model when it refuses or corrects what the model wrote is a section of
``messages.md``, read by its id with its values filled (:func:`message`). A
JSON value an agent is given, such as a delegated run's reply contract, is a
block fenced as ``json`` (:func:`json_block`).

A user's agent is never rendered: its own prompts are read as written, and
only the pages it names as ``curio:<path>`` are Curio's renders.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from utk_curio import shipped
from utk_curio.backend.app.agents.domain import contracts, skills

log = logging.getLogger(__name__)

#: The Agent Catalog's folder, by its repository path (``utk_curio/shipped.py``
#: finds it).
AGENTS_DIR = "agents"
#: What the base entry's manifest says it is (``kind``).
KIND_BASE = "base"
#: The field of the base entry's manifest that lists its pages.
PAGES_FIELD = "pages"
#: How a manifest names a page of the base entry: this, then the page's path.
PAGE_PREFIX = "curio:"
#: How the renders around a marker name a skill being rendered: this, then
#: its name, as ``{{skill:<name>}}`` names it.
SKILL_PREFIX = "skill:"
#: A page's path in the base entry: segments of letters, digits, ``_``, ``.``
#: and ``-``, none starting with a dot, ending in a ``.md`` file.
_PAGE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*\.md$")
#: What ``curio.py start --dev`` sets for the processes it starts.
_DEV_ENV = "CURIO_DEV"
#: A section's heading: ``## `` and its name, on a line of its own outside a
#: fenced block.
_SECTION_RE = re.compile(r"^## (\S.*?)\s*$")
#: What opens and closes a fenced block.
_FENCE = "```"
#: A block fenced as ``json``, its fences on lines of their own.
_JSON_BLOCK_RE = re.compile(r"^```json[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
#: The place of a value the code fills when it reads a section: the value's
#: name in braces, ``{name}``.
_VALUE_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
#: The page of the base entry that holds what a check tells a model when it
#: refuses or corrects what the model wrote, one section per message.
MESSAGES_PAGE = "messages.md"

#: Every render a read returns, by file: the start-up render, and each file
#: read since that the start-up render did not cover.
_TEXTS: dict[Path, str] = {}
#: Whether this process has rendered every page and prompt at start.
_STARTED = False


class AgentTextError(ValueError):
    """A ``curio:`` path that names no page of the base entry, or leads out of it."""


# --- The base entry ------------------------------------------------------------


def base_dir() -> Path | None:
    """The base entry Curio ships: the folder in ``agents/`` whose manifest
    says ``kind: base``. None, logged, when there is none."""
    return _base_in(shipped.path(AGENTS_DIR))


@lru_cache(maxsize=8)
def _base_in(root: Path) -> Path | None:
    found = [folder for folder in sorted(root.iterdir()) if is_base(folder)] if root.is_dir() else []
    if len(found) > 1:
        raise AgentTextError(
            f"{root} holds {len(found)} folders whose manifest says kind 'base' "
            f"({', '.join(folder.name for folder in found)}); Curio ships one"
        )
    if not found:
        log.error(
            "Curio ships no base entry in %s (a folder whose manifest says kind 'base'), so its "
            "agents run without the pages they share. If this is an installed Curio, the package "
            "is missing its agents/ folder (see MANIFEST.in).", root,
        )
        return None
    return found[0]


def is_base(folder: Path) -> bool:
    """Whether *folder* is a base entry: its manifest says ``kind: base``."""
    try:
        raw = json.loads((Path(folder) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(raw, dict) and raw.get("kind") == KIND_BASE


def pages() -> tuple[str, ...]:
    """The base entry's pages, by their paths in its folder, as its manifest
    lists them: what ``curio:<path>`` may name. Empty when there is no base."""
    base = base_dir()
    return _pages_of(base) if base is not None else ()


@lru_cache(maxsize=8)
def _pages_of(base: Path) -> tuple[str, ...]:
    where = base / "manifest.json"
    listed = json.loads(where.read_text(encoding="utf-8")).get(PAGES_FIELD)
    if (
        not isinstance(listed, list)
        or not listed
        or not all(isinstance(page, str) and _PAGE_RE.match(page) for page in listed)
        or len(set(listed)) != len(listed)
    ):
        raise AgentTextError(
            f"{where}: {PAGES_FIELD} lists each page of the base entry once, by its path in the "
            f"folder, a .md file inside it, not {listed!r}"
        )
    return tuple(listed)


def page_file(page: str) -> Path:
    """The file of *page*, a page of the base entry named by its path there,
    as ``curio:<page>`` names it.

    Raises :class:`AgentTextError` when *page* leads out of the base entry
    (``..``, an absolute path, a symbolic link to a file outside it) or is no
    page its manifest lists."""
    if not isinstance(page, str) or not _PAGE_RE.match(page):
        raise AgentTextError(
            f"{PAGE_PREFIX}{page} leads out of Curio's agent text: a curio: path names a page by "
            f"its path inside the base entry, such as {PAGE_PREFIX}default_preamble.md"
        )
    base = base_dir()
    if base is None:
        raise AgentTextError(f"{PAGE_PREFIX}{page} names a page of Curio's agent text, which this Curio lacks")
    listed = _pages_of(base)
    if page not in listed:
        raise AgentTextError(
            f"{PAGE_PREFIX}{page} names no page of Curio's agent text; a curio: path is one of: "
            + ", ".join(PAGE_PREFIX + name for name in listed)
        )
    outside = _leads_out(base, page) if os.environ.get(_DEV_ENV) == "1" else _leads_out_once(base, page)
    if outside is not None:
        raise AgentTextError(f"{PAGE_PREFIX}{page} leads out of Curio's agent text, to {outside}")
    return base / page


def _leads_out(base: Path, page: str) -> Path | None:
    """Where the file of *page* leads, when that is out of the base entry
    *base* (a symbolic link to a file outside it), else None."""
    file = (base / page).resolve()
    return None if file.is_relative_to(base.resolve()) else file


@lru_cache(maxsize=64)
def _leads_out_once(base: Path, page: str) -> Path | None:
    """:func:`_leads_out`, once per base entry and page. A resolve walks every
    component of a path with an lstat, letting the GIL go at each one, and
    every lookup of an agent's manifest and every section a run reads asks
    :func:`page_file`. The base entry is a folder Curio ships, rendered when
    the backend starts and read as it was then (:func:`read`); under
    ``curio.py start --dev`` a page is checked again at each read, as it is
    rendered again."""
    return _leads_out(base, page)


def _page_of(file: Path) -> str | None:
    """*file*'s path in the base entry, when it is a page's, else None."""
    base = base_dir()
    if base is None:
        return None
    try:
        return Path(file).relative_to(base).as_posix()
    except ValueError:
        return None


def _skill_of(file: Path) -> str | None:
    """The name of the skill Curio ships whose ``SKILL.md`` *file* is, else None."""
    file = Path(file)
    if file.name != skills.SKILL_FILE or file.parent.parent != skills.skills_dir():
        return None
    return file.parent.name


def _skill_where(name: str) -> str:
    """How an error names the skill Curio ships as *name*: its file's path."""
    return f"{skills.SKILLS_DIR}/{name}/{skills.SKILL_FILE}"


def _named(entry: str) -> str:
    """An entry of the renders around a marker as an error names it: a skill
    as ``skill:<name>``, a page as ``curio:<path>``."""
    return entry if entry.startswith(SKILL_PREFIX) else PAGE_PREFIX + entry


# --- Rendering -----------------------------------------------------------------


def _source(file: Path) -> str:
    """The hand-written text of *file*."""
    return Path(file).read_text(encoding="utf-8")


def render(file: Path) -> str:
    """*file*, a page of the base entry, a skill Curio ships or a prompt of an
    agent Curio ships, rendered now: every marker filled
    (``contracts.render_template``). A skill renders as its body, without its
    frontmatter.

    Raises ``contracts.PromptTemplateError`` on a marker no field defines, on
    a page or a skill that includes itself, and on a skill whose ``SKILL.md``
    breaks the format's rules (``skills.parse``)."""
    page = _page_of(file)
    if page is not None:
        return contracts.render_template(_source(file), PAGE_PREFIX + page, including=(page,))
    skill = _skill_of(file)
    if skill is not None:
        return _render_skill(Path(file), ())
    return contracts.render_template(_source(file), str(file))


def _render_skill(file: Path, including: tuple[str, ...]) -> str:
    """The body of the skill whose ``SKILL.md`` is *file*, read strictly and
    rendered, its final line breaks kept. *including* holds the pages and
    skills being rendered around it, outermost first."""
    name = file.parent.name
    try:
        skill = skills.parse(file.parent, text=_source(file))
    except (skills.SkillError, OSError) as exc:
        raise contracts.PromptTemplateError(f"{_skill_where(name)} cannot be read: {exc}") from None
    return contracts.render_template(skill.body, _skill_where(name), including=(*including, SKILL_PREFIX + name))


def include(page: str, including: tuple[str, ...]) -> str:
    """The page *page* names, rendered, without its final line breaks: what
    ``{{include:<page>}}`` puts in place. *including* holds the pages and
    skills being rendered around it, outermost first, so a page that
    includes itself raises ``contracts.PromptTemplateError``."""
    if page in including:
        chain = " includes ".join(_named(name) for name in (*including, page))
        raise contracts.PromptTemplateError(f"{chain}: a page cannot include itself")
    try:
        file = page_file(page)
        text = _source(file)
    except (AgentTextError, OSError) as exc:
        raise contracts.PromptTemplateError(f"{{{{include:{page}}}}} cannot be read: {exc}") from None
    return contracts.render_template(text, PAGE_PREFIX + page, including=(*including, page)).rstrip("\n")


def skill_text(name: str, including: tuple[str, ...] = ()) -> str:
    """The skill Curio ships as *name* as an agent reads it, without its final
    line breaks: what ``{{skill:<name>}}`` puts in place. It is the skill's
    body, its frontmatter left out, rendered once and kept, as a page is
    (:func:`read`), and under ``curio.py start --dev`` rendered at each read.
    *including* holds the pages and skills being rendered around it,
    outermost first, so a skill that includes itself raises
    ``contracts.PromptTemplateError``, as does a name of no skill Curio
    ships."""
    entry = SKILL_PREFIX + name
    if entry in including:
        chain = " includes ".join(_named(item) for item in (*including, entry))
        raise contracts.PromptTemplateError(f"{chain}: a skill cannot include itself")
    try:
        file = skills.shipped_skill_file(name)
    except skills.SkillError as exc:
        raise contracts.PromptTemplateError(f"{{{{skill:{name}}}}} cannot be read: {exc}") from None
    if os.environ.get(_DEV_ENV) == "1":
        return _render_skill(file, including).rstrip("\n")
    text = _TEXTS.get(file)
    if text is None:
        text = _TEXTS[file] = _render_skill(file, including)
    return text.rstrip("\n")


def read(file: Path) -> str:
    """What an agent reads of *file*, a page of the base entry, a skill Curio
    ships or a prompt of an agent Curio ships: its start-up render. Under
    ``curio.py start --dev`` it is rendered at each read, so an edit shows on
    the next run. A file the start-up render did not cover is rendered now
    and kept."""
    if os.environ.get(_DEV_ENV) == "1":
        return render(file)
    text = _TEXTS.get(file)
    if text is None:
        text = _TEXTS[file] = render(file)
    return text


def page_text(page: str) -> str:
    """*page*, a page of the base entry named by its path there, as an agent
    reads it (:func:`read`). Raises :class:`AgentTextError` when it is no page
    or its file is missing: the runtime composes a run's turns from it."""
    file = page_file(page)
    if not file.is_file():
        raise AgentTextError(
            f"{PAGE_PREFIX}{page} is missing at {file}. If this is an installed Curio, the package "
            "is missing its agents/ folder (see MANIFEST.in)."
        )
    return read(file)


# --- Sections and JSON blocks --------------------------------------------------


def sections(page: str) -> Mapping[str, str]:
    """The sections of *page*, a page of the base entry, as an agent reads it:
    by name, the text under each ``## <name>`` line up to the next, without the
    blank lines around it. What comes before the first section is for whoever
    edits the page, and a ``## `` line inside a fenced block is text. Raises
    :class:`AgentTextError` on a name given twice."""
    return split_sections(page_text(page), PAGE_PREFIX + page)


@lru_cache(maxsize=32)
def split_sections(text: str, where: str) -> Mapping[str, str]:
    """The sections of *text*, a page as an agent reads it, by name
    (:func:`sections`); *where* names the page in an error."""
    found: dict[str, list[str]] = {}
    current = None
    fenced = False
    for line in text.splitlines():
        heading = None if fenced else _SECTION_RE.match(line)
        if heading:
            current = heading.group(1)
            if current in found:
                raise AgentTextError(f"{where} has two sections named {current!r}")
            found[current] = []
            continue
        if line.lstrip().startswith(_FENCE):
            fenced = not fenced
        if current is not None:
            found[current].append(line)
    return MappingProxyType({name: "\n".join(lines).strip("\n") for name, lines in found.items()})


def section(page: str, name: str) -> str:
    """The text of the section *name* of *page*, a page of the base entry, as
    an agent reads it (:func:`sections`). Raises :class:`AgentTextError`
    naming both when the page has no such section."""
    found = sections(page)
    if name not in found:
        raise AgentTextError(
            f"{PAGE_PREFIX}{page} has no section {name!r}; its sections are: {', '.join(found) or 'none'}"
        )
    return found[name]


def places(text: str) -> frozenset[str]:
    """The names of the places *text* holds for values, ``{name}`` each."""
    return frozenset(_VALUE_RE.findall(text))


def fill(text: str, values: Mapping[str, str], where: str) -> str:
    """*text*, a section as an agent reads it, with each ``{name}`` it holds
    replaced by ``values[name]``, in one pass, so a value is never read as the
    place of another. Raises :class:`AgentTextError`, naming *where*, when the
    text holds a place no value fills or a value has no place in it: a section
    that lost a place would drop what the code knows."""
    named = places(text)
    missing = sorted(named - set(values))
    unplaced = sorted(set(values) - named)
    if missing or unplaced:
        problems = []
        if missing:
            problems.append("names " + ", ".join("{" + name + "}" for name in missing) + ", which nothing fills")
        if unplaced:
            problems.append("has no place for " + ", ".join("{" + name + "}" for name in unplaced))
        raise AgentTextError(f"{where} " + " and ".join(problems))
    return _VALUE_RE.sub(lambda match: values[match.group(1)], text)


def message(message_id: str, /, **values: object) -> str:
    """What a check tells a model when it refuses or corrects what the model
    wrote, or a line an agent's chat says that people read and the agent
    reads again as its own words, such as a Dataset Finder's when no card
    shows its candidates: the section *message_id* of the base entry's
    ``messages.md`` as an agent reads it, each ``{name}`` filled with
    ``values[name]`` as an f-string writes it. Raises :class:`AgentTextError`,
    naming the section, when the page has no such message or its places and
    *values* differ. In a block of :func:`in_the_words_of` it is said in the
    words that block gives it."""
    where = f"{PAGE_PREFIX}{MESSAGES_PAGE}, section {message_id}"
    filled = {name: format(value, "") for name, value in values.items()}
    for words in _WORDS.get():
        text = words.get(message_id)
        if text is not None and (named := places(text)) <= filled.keys():
            return fill(text, {name: filled[name] for name in named}, where)
    return fill(section(MESSAGES_PAGE, message_id), filled, where)


#: The words of the block of :func:`in_the_words_of` that runs, the first first.
_WORDS: ContextVar[tuple[Mapping[str, str], ...]] = ContextVar("agent_text_words", default=())


@contextmanager
def in_the_words_of(*words: Mapping[str, str]):
    """A block in which each message is said in the first of *words*, texts by
    message id, that has one for it: a call of a package's tool says Curio's
    refusals in the tool's own words (``tool_pages.ToolText.messages``). A text
    names those of the message's values it needs. One that names a value the
    message has none of is passed over."""
    token = _WORDS.set(words)
    try:
        yield
    finally:
        _WORDS.reset(token)


def json_block(text: str, where: str):
    """The one block of *text* fenced as ``json``, parsed: a fresh value on
    every call. Raises :class:`AgentTextError`, naming *where*, when *text*
    holds no such block, several, or one that is not JSON."""
    blocks = _JSON_BLOCK_RE.findall(text)
    if len(blocks) != 1:
        raise AgentTextError(f"{where} holds {len(blocks)} blocks fenced as json, where it holds one")
    try:
        return json.loads(blocks[0])
    except ValueError as exc:
        raise AgentTextError(f"{where}: its block fenced as json is not JSON ({exc})") from None


def shipped_files() -> list[Path]:
    """Every file :func:`render_at_start` renders: each page the base entry
    lists, each skill Curio ships, then each prompt each agent Curio ships
    names in its own folder, each once. A listed file that is missing is left
    out and logged, as a read of it is."""
    from utk_curio.backend.app.agents.domain import builtin

    files: list[Path] = []
    if base_dir() is not None:
        files += [page_file(page) for page in pages()]
    files += [folder / skills.SKILL_FILE for folder in skills.shipped_folders()]
    for m in builtin.list_builtin_manifests():
        folder = builtin.agents_dir() / m.dir_name
        files += [folder / asset.path for asset in m.prompts.values() if asset.shared is None]
    present = []
    for file in dict.fromkeys(files):
        if file.is_file():
            present.append(file)
        else:
            log.error(
                "%s is missing, so the agents that read it run without it. If this is an installed "
                "Curio, the package is missing its agents/ folder (see MANIFEST.in).", file,
            )
    return present


def render_at_start() -> dict[Path, str]:
    """Render every page of the base entry, every skill Curio ships and every
    prompt of every agent Curio ships, and keep the renders for every read:
    the backend calls this when it starts. Once per process: another app in
    the same process reads the same renders. Raises
    ``contracts.PromptTemplateError`` on a marker no field defines or a skill
    that breaks the format's rules, so broken text stops the start, not a
    run, and keeps none of the start's renders: not even a page or a skill
    another page read while it rendered, as the ``autark`` skill's section
    reads ``autark-grammar.md`` and the preamble its skills."""
    global _STARTED
    if not _STARTED:
        before = dict(_TEXTS)
        try:
            renders = {file: render(file) for file in shipped_files()}
        except BaseException:
            _TEXTS.clear()
            _TEXTS.update(before)
            raise
        _TEXTS.update(renders)
        _STARTED = True
    return rendered()


def rendered() -> dict[Path, str]:
    """Every render a read returns now, by file."""
    return dict(_TEXTS)
