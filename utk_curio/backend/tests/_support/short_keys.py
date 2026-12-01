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
#: name HTML reads as a character (``&copy``); two are a query value of a
#: URL that a query value holds, as a sign-in page's ``next=`` holds the
#: request it was sent from.
WHOLE = [
    f"https://cdn.example.net/{SHORT}",
    f"https://cdn.example.net/a/{quote(SHORT, safe='')}/b",
    f"https://cdn.example.net/a?k={SHORT}",
    f"https://cdn.example.net/a?x=1&k={quote(quote(SHORT, safe=''), safe='')}",
    f"https://cdn.example.net/a?x=1&copy={quote(quote(SHORT, safe=''), safe='')}",
    f"https://cdn.example.net/login?next={quote('/a?k=' + quote(SHORT, safe=''), safe='')}",
    f"https://cdn.example.net/login?to={quote('https://api.example.org/a?k=' + SHORT + '&x=1', safe='')}",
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


def forms(value: str) -> set[str]:
    """*value* as written, and as a URL writes it once or twice (``quote``
    with nothing safe, its escapes in capitals and in small letters)."""
    out = set()
    for encoded in (value, quote(value, safe=""), quote(quote(value, safe=""), safe="")):
        head, *escapes = encoded.split("%")
        out |= {encoded, head + "".join("%" + escape[:2].lower() + escape[2:] for escape in escapes)}
    return out
