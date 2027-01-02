"""The reading of a file of sections that only the backend may hold, such as
this Curio's LLM endpoints (``llm_endpoint.py``) and the servers it may ask for
runs (``run_servers.py``)::

    [A name]
    word=value

Its values may be keys. So a refusal names the file, the section and the line
or the word, never a value, and only the file's path ever travels, to the
backend alone (``llm_endpoint.BACKEND_ONLY_VARIABLES``).
"""

from __future__ import annotations

import configparser
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

#: What a word of a section looks like, where a refusal repeats one.
_WORD_RE = re.compile(r"[a-z_-]{1,20}")


@dataclass(frozen=True)
class Kind:
    """What one such file is, as its refusals say it: the *file*, such as ``LLM
    endpoint file``, what a section of it stands for (*one*, with its article),
    and the *error* each refusal is raised as."""

    file: str
    one: str
    error: type[ValueError]


def read(path: str | Path, kind: Kind) -> str:
    """The text of the file at *path*."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise kind.error(f"the {kind.file} {path} does not exist") from None
    except (OSError, UnicodeDecodeError):
        raise kind.error(f"the {kind.file} {path} cannot be read") from None


def sections(text: str, where: str, kind: Kind, words: Iterable[str]) -> dict[str, dict[str, str]]:
    """The sections of a file's *text* in its order, each by its name with its
    values by their *words*; *where* names the file in a refusal. Every section
    has a name of its own and no word but one of *words*, each once."""
    parser = _parser()
    try:
        parser.read_string(text, source=where)
    except configparser.MissingSectionHeaderError as exc:
        raise kind.error(f"line {exc.lineno} of the {kind.file} {where} comes before any [section]") from None
    except configparser.DuplicateSectionError as exc:
        raise kind.error(f"the {kind.file} {where} has the section [{exc.section}] twice") from None
    except configparser.DuplicateOptionError as exc:
        raise kind.error(f"[{exc.section}] in the {kind.file} {where} gives {exc.option} twice") from None
    except configparser.ParsingError as exc:
        # Its own message quotes the line, which may be a key.
        line = exc.errors[0][0] if exc.errors else "?"
        raise kind.error(f"line {line} of the {kind.file} {where} is not name=value or a [section]") from None
    except configparser.Error:
        raise kind.error(f"the {kind.file} {where} cannot be parsed") from None
    if parser.defaults():
        raise kind.error(f"the {kind.file} {where} has a [{parser.default_section}] section, which is not {kind.one}")
    if not parser.sections():
        raise kind.error(f"the {kind.file} {where} names no {kind.one.partition(' ')[2]}")
    found, known = {}, tuple(words)
    for section in parser.sections():
        if not section.strip():
            raise kind.error(f"a section of the {kind.file} {where} has no name")
        values = dict(parser.items(section, raw=True))
        unknown = sorted(set(values) - set(known))
        if unknown:
            # The rest of a value that goes on below its line reads as a word too.
            named = repr(unknown[0]) if _WORD_RE.fullmatch(unknown[0]) else "a line"
            raise kind.error(
                f"[{section}] in the {kind.file} {where} has {named}, which is not one of {', '.join(known)}"
            )
        found[section] = {word: (value or "").strip() for word, value in values.items()}
    return found


def _parser() -> configparser.ConfigParser:
    # No interpolation: a key or a URL may hold "%". Only "=" separates a word
    # from its value, so a URL's ":" stays in it, and a section or word given
    # twice is refused.
    return configparser.ConfigParser(
        interpolation=None, delimiters=("=",), strict=True,
        comment_prefixes=("#", ";"), inline_comment_prefixes=None,
        empty_lines_in_values=False,
    )
