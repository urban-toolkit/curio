"""A key shorter than the redactor's floor of 8 characters, and the places a
URL holds it: whole, or only within a longer word.

The redirect check (``egress``), a probe's evidence (``verify``) and the
Discovery Catalog's transport read a short key by one rule, so their tests
share these places."""

from __future__ import annotations

from urllib.parse import quote

#: A fake key shorter than the redactor's floor of 8 characters, with a
#: character a URL escapes.
SHORT = "k3y+4"

#: URLs that hold :data:`SHORT` as a whole piece, as written or escaped: a
#: path segment or one of its parameters, a query piece, name or value, a
#: host label, a user name or a password. One is a query value behind a
#: name HTML reads as a character (``&copy``); three are a query value of a
#: URL, or of a query, that a query value holds, as a sign-in page's
#: ``next=`` holds the request it was sent from.
WHOLE = [
    f"https://cdn.example.net/{SHORT}",
    f"https://cdn.example.net/a/{quote(SHORT, safe='')}/b",
    f"https://cdn.example.net/a?k={SHORT}",
    f"https://cdn.example.net/a?x=1&k={quote(quote(SHORT, safe=''), safe='')}",
    f"https://cdn.example.net/a?x=1&copy={quote(quote(SHORT, safe=''), safe='')}",
    f"https://cdn.example.net/login?next={quote('/a?k=' + quote(SHORT, safe=''), safe='')}",
    f"https://cdn.example.net/login?to={quote('https://api.example.org/a?k=' + SHORT + '&x=1', safe='')}",
    f"https://cdn.example.net/login?state={quote('k=' + SHORT + '&x=1', safe='')}",
    f"https://u:{SHORT}@cdn.example.net/file",
    f"https://{SHORT}:p@cdn.example.net/file",
    f"https://{SHORT}.cdn.example.net/file",
    f"https://cdn.example.net/file?{SHORT}",
    f"https://cdn.example.net/file?{SHORT}=1",
    f"https://cdn.example.net/{SHORT};v=1/file",
    f"https://cdn.example.net/file;{SHORT}",
]

#: URLs that hold :data:`SHORT` only within a longer word.
WITHIN = [
    f"https://cdn.example.net/x{SHORT}y",
    f"https://cdn.example.net/files/{SHORT}.csv",
    f"https://cdn.example.net/a?k={SHORT}5",
    f"https://cdn.example.net/a?k=x{quote(SHORT, safe='')}",
]


#: A fake key shorter than the redactor's floor, with no character a URL
#: escapes.
PLAIN_SHORT = "k3y4"


def cut_on_it(size: int, *ends: int, key: str = PLAIN_SHORT) -> str:
    """A text of *size* characters that holds *key* only within longer
    words, and whose last *end* characters, for each of *ends*, start with
    it: a cut that keeps that end of the text leaves the key standing whole
    at its start."""
    chars = list(("filler " * size)[:size])
    for end in ends:
        at = size - end
        chars[at - 1] = "x"
        chars[at:at + len(key)] = key
        chars[at + len(key)] = " "
    return "".join(chars)


def cut_after_it(size: int, *heads: int, key: str = PLAIN_SHORT) -> str:
    """A text of *size* characters that holds *key* only within longer
    words, and whose first *head* characters, for each of *heads*, end with
    it: a cut that keeps that start of the text leaves the key standing
    whole at its end."""
    chars = list(("filler " * size)[:size])
    for head in heads:
        at = head - len(key)
        chars[at - 1] = " "
        chars[at:head] = key
        chars[head] = "x"
    return "".join(chars)


#: A fake key of the redactor's floor of 8 characters or more, made here so
#: no file holds one whole.
LONG = "-".join(("fake", "long", "k3y", "0123456789"))

#: The forms of a key :func:`at_the_cut` places where a cut falls.
CUT_FORMS = ("whole", "escaped", "url", "long")


def at_the_cut(form: str, size: int, limit: int, *, end: bool = False) -> str:
    """A text of *size* characters, words of ``filler`` but one, which holds
    a key in *form* where a cut to its first *limit* characters, or with
    *end* its last, falls: :data:`PLAIN_SHORT` within a longer word
    (``"whole"``), with a letter of it a JSON escape (``"escaped"``) or in a
    URL (``"url"``), or :data:`LONG` (``"long"``)."""
    if form == "whole":
        return cut_on_it(size, limit) if end else cut_after_it(size, limit)
    cut = size - limit if end else limit
    escape = chr(92) + "u006b" + PLAIN_SHORT[1:]
    if form == "long":
        piece, at = LONG, cut - len(LONG) // 2
    elif form == "escaped":
        piece = "a" + chr(92) + escape if end else escape + "z"
        at = cut - 2 if end else cut - len(escape)
    elif form == "url":
        piece = "x//" + PLAIN_SHORT + ".example/p" if end else "//" + PLAIN_SHORT + "x.example/p"
        at = cut - 1 if end else cut - 2 - len(PLAIN_SHORT)
    else:
        raise ValueError(form)
    chars = list(("filler " * size)[:size])
    chars[at - 1] = " "
    chars[at:at + len(piece)] = piece
    chars[at + len(piece)] = " "
    return "".join(chars)


def holds_a_part(text: str, key: str, *, at_least: int = 6) -> bool:
    """Whether *text* holds *at_least* characters of *key* in a row."""
    return any(key[at:at + at_least] in text for at in range(len(key) - at_least + 1))


def error_line_across(limit: int) -> str:
    """An exception's line of more than *limit* characters that holds
    :data:`LONG` across its first *limit*, its last white space before them
    well before it."""
    head = "ValueError: " + "a" * int(limit * 0.7) + " "
    return head + "q" * (limit - 1 - len(head) - len(LONG) // 2) + LONG + "q" * 60


def pieces_word(size: int = 64 * 1024) -> str:
    """A text of *size* characters that starts with :data:`SHORT` before a
    ``.`` and goes on as a URL of many pieces, each a nested one, then holds
    an escape 400 times deep: reading its whole pieces is much work, and its
    escapes have it read again and again."""
    deep = "%" + "25" * 400 + "41"
    return (f"{SHORT}./?" + "&/" * size)[:size - len(deep) - 1] + " " + deep


def forms(value: str) -> set[str]:
    """*value* as written, and as a URL writes it once or twice (``quote``
    with nothing safe, its escapes in capitals and in small letters)."""
    out = set()
    for encoded in (value, quote(value, safe=""), quote(quote(value, safe=""), safe="")):
        head, *escapes = encoded.split("%")
        out |= {encoded, head + "".join("%" + escape[:2].lower() + escape[2:] for escape in escapes)}
    return out
