"""The search rule Curio applies where it filters rows itself
(``app/common/text_match.py``): its catalogs' searches, a WFS server's layer
list, storage and service rows, and the source roster.

The searches the page answers itself match by the same rule, written again in
``src/contracts/textMatch.ts``. ``src/contracts/textMatch.cases.json`` holds
the two alike: ``src/tests/contracts/textMatchCases.test.ts`` runs it there,
and ``test_a_search_finds_what_the_page_finds`` here."""

from __future__ import annotations

import json

import pytest

from utk_curio.common import shared_constants

CASES = json.loads((shared_constants.CONTRACTS_DIR / "textMatch.cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.fixture()
def tm():
    from utk_curio.backend.app.common import text_match

    return text_match


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_a_search_finds_what_the_page_finds(tm, case):
    assert tm.matches(case["query"], *case["texts"]) is case["found"]


class TestFold:
    def test_case_and_accents_are_dropped(self, tm):
        assert tm.fold("Pontos de Ônibus") == "pontos de onibus"
        assert tm.fold("São Paulo, Ação, Über, crème") == "sao paulo, acao, uber, creme"

    def test_nothing_folds_to_nothing(self, tm):
        assert tm.fold(None) == ""
        assert tm.query_words("   ") == ()


class TestMatches:
    def test_an_empty_search_matches_every_row(self, tm):
        assert tm.matches("", "anything")
        assert tm.matches("   ", "")
        assert tm.matches(None, None)

    def test_each_word_matches_on_its_own_in_any_order(self, tm):
        assert tm.matches("distrito municipal", "geoportal:distrito_municipal")
        assert tm.matches("municipal distrito", "geoportal:distrito_municipal")
        assert tm.matches("ponto onibus", "Pontos de ônibus")

    def test_every_word_has_to_be_found(self, tm):
        assert not tm.matches("ponto metro", "Pontos de ônibus")

    def test_a_word_may_be_part_of_a_longer_one(self, tm):
        assert tm.matches("ciclo", "geoportal:bicicletario_paraciclo")

    def test_accents_and_case_are_ignored_on_both_sides(self, tm):
        assert tm.matches("ônibus", "geoportal:ponto_onibus")
        assert tm.matches("onibus", "Pontos de ônibus")
        assert tm.matches("ACAO", "Ação social")

    def test_the_words_may_be_spread_over_the_texts_given(self, tm):
        assert tm.matches("distrito lei", "Distrito", None, "", "criados mediante a Lei")

    def test_a_dataset_is_found_by_its_words_as_a_person_puts_them(self, tm):
        """No dataset says *Chicago neighborhood boundaries* in a row, and one
        says each word of it, a plural by its singular."""
        says = ("Chicago Neighborhoods", "Boundary polygons for Chicago's 98 neighborhoods")
        assert tm.matches("Chicago neighborhood boundaries", *says)
        assert tm.matches("boundaries Chicago", *says)
        assert not tm.matches("Chicago neighborhood crimes", *says)
        # Every word counts: a photo of another place is no answer.
        assert not tm.matches("Nairobi aerial photo", "Cook County aerial photo 2025", "Cook County, in Illinois")


class TestPlurals:
    @pytest.mark.parametrize(
        "query,text",
        [
            ("distritos", "Distrito"),
            ("pontos", "geoportal:ponto_onibus"),
            ("flores", "flor"),
            ("luzes", "luz"),
            ("países", "pais"),
            ("buses", "bus stop"),
            ("boxes", "box"),
            ("churches", "church"),
            ("boundaries", "Boundary"),
            ("movies", "movie theaters"),
        ],
    )
    def test_a_plural_finds_its_singular(self, tm, query, text):
        assert tm.matches(query, text)

    def test_a_singular_finds_its_plural(self, tm):
        assert tm.matches("ponto", "Pontos de ônibus")

    @pytest.mark.parametrize(
        "query,text",
        [
            ("redes", "red line"),  # rede plus s: "red" is another word
            ("lines", "lin"),
            ("bus", "bu"),  # under four letters: no singular is tried
            ("gas", "ga"),
            ("ties", "city"),  # under five: no singular in -y is tried
        ],
    )
    def test_only_a_plural_ending_is_taken_off(self, tm, query, text):
        assert not tm.matches(query, text)


#: What a source declares, and what the source says of itself.
DECLARED = (
    ("Noise levels", "Decibels by hour"),
    ("Air quality", "Fine particles by hour"),
    ("Stations", "Where each noise and air sensor stands"),
    ("Files", None),
)
SOURCE = ("Riverton Sensing", "Noise, air and traffic readings of the city.", "são-raimundo", None)


def _found(tm, query, shared=SOURCE):
    return [name for name, _about in tm.matching(query, DECLARED, own=lambda row: row, shared=shared)]


class TestMatching:
    """A search among what one source declares, where the source's words count too."""

    @pytest.mark.parametrize("query", ["riverton", "Traffic", "city readings", "sao raimundo"])
    def test_words_only_the_source_says_find_every_row(self, tm, query):
        assert _found(tm, query) == ["Noise levels", "Air quality", "Stations", "Files"]
        assert _found(tm, query, shared=()) == []

    @pytest.mark.parametrize("query", ["noise", "air", "noise hour", "station", "noise air", "files"])
    def test_words_a_row_says_find_what_they_find_without_the_source(self, tm, query):
        assert _found(tm, query) == _found(tm, query, shared=()) != []

    def test_the_source_says_the_words_a_row_does_not(self, tm):
        assert _found(tm, "riverton noise") == ["Noise levels", "Stations"]
        assert _found(tm, "hour riverton") == ["Noise levels", "Air quality"]
        assert _found(tm, "riverton noise hour") == ["Noise levels"]

    @pytest.mark.parametrize("query, found", [
        ("river", True), ("reading", True), ("raimundos", True),
        # Inside "Riverton", "traffic" and "readings".
        ("ton", False), ("raffic", False), ("eading", False),
    ])
    def test_a_word_of_the_source_is_met_from_its_start(self, tm, query, found):
        """The source's words stand for every row, so a short word that only
        happens to be inside one of them finds none."""
        assert bool(_found(tm, query)) is found

    @pytest.mark.parametrize("query", ["parking", "riverton parking", "noise parking"])
    def test_a_word_neither_says_finds_nothing(self, tm, query):
        assert _found(tm, query) == []

    @pytest.mark.parametrize("query", ["", "  ", None])
    def test_no_words_find_every_row(self, tm, query):
        assert _found(tm, query) == ["Noise levels", "Air quality", "Stations", "Files"]


def _rows(tm, *pairs):
    return [{"name": name, "head": tm.fold(f"{name} {title}")} for name, title in pairs]


def _ranked(tm, rows, query):
    return [
        r["name"]
        for r in tm.rank(rows, tm.query_words(query), head=lambda r: r["head"], name=lambda r: r["name"])
    ]


class TestRank:
    def test_more_words_in_the_name_or_title_come_first(self, tm):
        rows = _rows(
            tm,
            ("ws:abrigo", "Abrigos"),
            ("ws:linha_onibus", "Linhas"),
            ("ws:ponto_onibus", "Pontos de ônibus"),
        )
        assert _ranked(tm, rows, "ponto onibus") == ["ws:ponto_onibus", "ws:linha_onibus", "ws:abrigo"]

    def test_a_plural_word_counts_for_its_singular_in_the_name(self, tm):
        rows = _rows(tm, ("ws:zona", "Zonas"), ("ws:distrito_municipal", "Distrito"))
        assert _ranked(tm, rows, "distritos") == ["ws:distrito_municipal", "ws:zona"]

    def test_the_shorter_name_wins_a_tie(self, tm):
        rows = _rows(tm, ("ws:sac_remanejamento_ponto_onibus", ""), ("ws:ponto_onibus", ""))
        assert _ranked(tm, rows, "ponto onibus") == ["ws:ponto_onibus", "ws:sac_remanejamento_ponto_onibus"]

    def test_rows_that_tie_keep_their_order(self, tm):
        rows = _rows(tm, ("ws:faixa_onibus", ""), ("ws:linha_onibus", ""), ("ws:ponto_onibus", ""))
        assert _ranked(tm, rows, "onibus") == ["ws:faixa_onibus", "ws:linha_onibus", "ws:ponto_onibus"]
        assert _ranked(tm, rows[::-1], "onibus") == ["ws:ponto_onibus", "ws:linha_onibus", "ws:faixa_onibus"]

    def test_with_no_words_every_row_keeps_its_place(self, tm):
        rows = _rows(tm, ("ws:a_long_layer_name", ""), ("ws:a", ""))
        assert _ranked(tm, rows, "  ") == ["ws:a_long_layer_name", "ws:a"]
