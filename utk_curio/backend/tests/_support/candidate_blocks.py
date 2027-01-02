"""The forms a model writes its list of data in, for the tests of both its readers.

A Dataset Finder offers data as one JSON object, ``datasetCandidates``. Two
readers take it from a reply: a chat's, whose card it is
(``content.extract_content``), and that of an agent that handed its search on
(``delegates._extract_candidates_reply``). They read the same forms,
:data:`READ`, wherever the list stands among the reply's words (:func:`said`),
and neither reads those of :data:`UNREAD`.

Each form is a function of the list's JSON, whose last row ends with its
``fit``, as :func:`listed` writes it.
"""

from __future__ import annotations

import json

#: The words of a reply around its list.
BEFORE, AFTER = "Two photos cover Manhattan.", "Which one do you want to add?"
#: Where the list stands among them.
PLACES = ("alone", "last", "first", "between")


def listed(*names: str, lane: str = "external") -> str:
    """The JSON of a list of the data *names*, a row each of *lane*, each
    whole under the contract (``content._parse_candidate_row``)."""
    more = {"datasetId": "data.test.photo"} if lane == "catalog" else {
        "sourceId": "source.test.photos@1", "resourceId": "photo", "requirement": ""}
    return json.dumps({"datasetCandidates": {"lanes": {lane: [
        {"name": name, "sourceType": "catalog" if lane == "catalog" else "discovery", **more,
         "fit": {"score": 90, "rationale": "Covers [all of] Manhattan"}}
        for name in names
    ]}}})


def fenced(body: str, tag: str = "curio.v1") -> str:
    return f"```{tag}\n{body}\n```"


def said(block: str, place: str) -> tuple[str, str]:
    """A reply that holds *block* at *place* (:data:`PLACES`), and its words."""
    words = [*([BEFORE] if place in ("last", "between") else []), *([AFTER] if place in ("first", "between") else [])]
    whole = [*words[:1], block, *words[1:]] if place == "between" else [*words, block] if place == "last" else [block, *words]
    return "\n\n".join(whole), "\n\n".join(words)


#: The forms both readers read, by name.
READ = {
    "curio-fence": fenced,
    "json-fence": lambda body: fenced(body, "json"),
    "fence-with-no-tag": lambda body: fenced(body, ""),
    "fence-with-more-than-a-tag": lambda body: fenced(body, "curio.v1 json"),
    "fence-that-closes-on-the-last-line": lambda body: f"```curio.v1\n{body}```",
    "fence-that-never-closes": lambda body: f"```curio.v1\n{body}",
    "no-fence": lambda body: body,
    "no-fence-on-many-lines": lambda body: json.dumps(json.loads(body), indent=2),
    "no-last-bracket": lambda body: fenced(body[:-1]),
    "no-last-bracket-on-many-lines": lambda body: fenced(json.dumps(json.loads(body), indent=2)[:-2], "json"),
    "no-closing-bracket": lambda body: fenced(body.rstrip("]}")),
}
#: The forms neither reads, by name, each with what the Finder asked again is
#: told of it.
UNREAD = {
    "one-bracket-too-many": (lambda body: fenced(body + "}"), "Extra data"),
    "a-row-that-never-closes": (lambda body: fenced(body.replace('"}}]', '"}]')), "Expecting ',' delimiter"),
    "a-comma-before-a-bracket": (lambda body: fenced(body.replace("}}]", "}},]")), "near"),
    "cut-before-it-closes": (lambda body: f"```curio.v1\n{body[:-3]}", "cut off before its closing fence"),
    "in-a-sentence": (lambda body: f"I offer {body} to you.", "no JSON object on lines of its own"),
    "no-datasetCandidates-around-it": (
        lambda body: fenced(json.dumps(json.loads(body)["datasetCandidates"])), "no JSON object on lines of its own"),
    "no-lanes-around-the-rows": (
        lambda body: fenced(json.dumps({"datasetCandidates": json.loads(body)["datasetCandidates"]["lanes"]})),
        "holds no lanes object"),
    "as-xml": (lambda body: "<datasetCandidates><row><name>A photo</name></row></datasetCandidates>",
               "no JSON object on lines of its own"),
}
#: Each of them where it may stand: no word comes after a reply cut inside it.
UNREAD_PLACES = [(form, place) for form in UNREAD for place in PLACES
                 if form != "cut-before-it-closes" or place in ("alone", "last")]
