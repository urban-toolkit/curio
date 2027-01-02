"""Whether a typed search matches a row's text, and which matches come first.

Used wherever Curio filters rows itself rather than asking a portal to: the
Data and Scenario Catalogs' searches, what agents search of the Data,
Scenario, Node and Model Catalogs, and in the Discovery Catalog a WFS server's
layer list, a storage or service source's declared resources, and the source
roster. The searches the page answers itself match by the twin of
:func:`matches`, ``src/contracts/textMatch.ts``: change both, with the cases
both run, ``textMatch.cases.json``.

A search is a handful of words. A row matches when every word appears
somewhere in its text, in any order, as a whole word or inside a longer one.
Case and accents are ignored on both sides, so ``onibus`` finds "Pontos de
ônibus", and so is punctuation at either end of a word of the search, so
``Chicago,`` finds "Chicago". A word of four letters or more ending in ``s``
also finds the word without the ``s``, so ``distritos`` finds "Distrito". One
of five or more ending in ``es`` after r, s, z, x, ch or sh also finds the
word without the ``es``, so ``flores`` finds "flor" and ``buses`` finds "bus",
and one of five or more ending in ``ies`` also finds the word ending in ``y``,
so ``boundaries`` finds "Boundary"; one of three or more ending in ``y`` finds
the word ending in ``ies``, so ``boundary`` finds "Boundaries". A form made so
is met from the start of a word alone, so ``trees`` finds "street_tree" and
"treetop", and not "street". Irregular plurals, such as ``-ões`` for ``-ão``
or ``-ais`` for ``-al``, are not recognised.

What a source's manifest declares is found by the source's own words too: its
name, its description and its tags, each met from a word's start alone
(:func:`matching`).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Callable, Iterable, Sequence, TypeVar

Row = TypeVar("Row")

#: How a word ends when its plural adds ``es`` rather than ``s``: flor, luz,
#: país; bus, box, church, bush. Any other ``-es`` word is a ``-e`` word plus
#: ``s`` (redes, lines), whose stem without ``es`` would be a different word.
_ES_PLURAL_ENDINGS = ("r", "s", "z", "x", "ch", "sh")


def fold(text: str | None) -> str:
    """*text* without case or accents: ``"Ônibus"`` becomes ``"onibus"``."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _bare(word: str) -> str:
    """*word* without the punctuation at its ends: ``"(chicago),"`` is ``"chicago"``."""
    ends = [at for at, char in enumerate(word) if not unicodedata.category(char).startswith("P")]
    return word[ends[0]:ends[-1] + 1] if ends else ""


def query_words(query: str | None) -> tuple[str, ...]:
    """The folded words of a search, without the punctuation at their ends.
    No words means it matches every row."""
    return tuple(filter(None, map(_bare, fold(query).split())))


def _made_forms(word: str) -> tuple[str, ...]:
    """The singulars *word* could be the plural of, or its plural in ``-ies``."""
    if len(word) >= 3 and word.endswith("y"):
        return (f"{word[:-1]}ies",)
    if len(word) < 4 or not word.endswith("s"):
        return ()
    stem = word[:-2]
    if len(word) >= 5 and word.endswith("es") and stem.endswith(_ES_PLURAL_ENDINGS):
        return (word[:-1], stem)
    if len(word) >= 5 and word.endswith("ies"):
        return (word[:-1], f"{word[:-3]}y")
    return (word[:-1],)


def has_word(folded_text: str, word: str) -> bool:
    """Whether *word* is in already folded text, or a form made of it
    (:func:`_made_forms`) begins a word of it: a letter or a digit before one
    is the same word, and an underscore is not."""
    return word in folded_text or any(
        re.search(rf"(?<![^\W_]){re.escape(form)}", folded_text) for form in _made_forms(word))


def begins_word(folded_text: str, word: str) -> bool:
    """Whether a word of already folded text begins with *word*, or with a
    form made of it: ``rio`` does in "rio de janeiro", and not in "curio"."""
    return any(re.search(rf"(?<!\w){re.escape(form)}", folded_text) for form in (word, *_made_forms(word)))


def matches_folded(folded_text: str, words: Sequence[str]) -> bool:
    """Whether every one of *words* is in already folded text."""
    return all(has_word(folded_text, word) for word in words)


def matches(query: str | None, *texts: str | None) -> bool:
    """Whether every word of *query* is in one of *texts*."""
    words = query_words(query)
    if not words:
        return True
    return matches_folded(fold(" ".join(t for t in texts if t)), words)


def matching(
    query: str | None,
    rows: Iterable[Row],
    *,
    own: Callable[[Row], Iterable[str | None]],
    shared: Iterable[str | None],
) -> list[Row]:
    """Those of one source's *rows* a search finds, in their order.

    Each word must be in the row's *own* texts or begin a word of the *shared*
    ones, the source's (:func:`begins_word`). Of the rows that match, those
    with the most of the words in their own texts are the ones found. So the
    source's words find a row where no row says them itself, and add none
    where one does: ``roads`` finds the roads of a source that says it has
    roads, buildings and parks, and the name of its city finds all three.
    """
    rows = list(rows)
    words = query_words(query)
    if not words:
        return rows
    said_of_all = fold(" ".join(t for t in shared if t))
    left = [word for word in words if not begins_word(said_of_all, word)]
    found = []
    for row in rows:
        text = fold(" ".join(t for t in own(row) if t))
        if matches_folded(text, left):
            found.append((sum(has_word(text, word) for word in words), row))
    most = max((count for count, _row in found), default=0)
    return [row for count, row in found if count == most]


def rank(
    rows: Iterable[Row],
    words: Sequence[str],
    *,
    head: Callable[[Row], str],
    name: Callable[[Row], str],
) -> list[Row]:
    """*rows*, best first: more of *words* in a row's folded *head* (its name
    and title) first, then the shorter *name*. Rows that tie keep their order,
    and with no words every row keeps its place."""
    rows = list(rows)
    if not words:
        return rows
    return sorted(
        rows,
        key=lambda row: (-sum(has_word(head(row), word) for word in words), len(name(row))),
    )
