"""The rules a map tile service is asked by, each on a clock moved by hand:
no thread, no wait and no request."""

from __future__ import annotations

import itertools
from email.utils import formatdate
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application import tile_rules as rules
from utk_curio.backend.app.discovery.application.tile_rules import (
    ASKED, DAY, DISK, DOWN, ENDED, LEFT, MISSING, NONE, SILENT, Answer, Why,
)
from utk_curio.common.tile_grid import Tile

#: What the store holds of a tile that came.
HELD = "held"

TILE = Answer(rules.KEPT, held=HELD)
NOT_FOUND = Answer(NONE)
NO_ANSWER = Answer(rules.UNANSWERED, words="no answer in 15 seconds")


def refused(status, words="its own words", wait_s=None):
    return Answer(rules.REFUSED, status=status, words=words, wait_s=wait_s)


BUSY = refused(503, "503 Service Unavailable")
BROKEN = refused(500, "500 Internal Server Error")
FORBIDDEN = refused(403, "403 Forbidden")


def photo(name="photo", *, host="maps.example.org", at_once=4, per_minute=600, per_day=20_000):
    return SimpleNamespace(digest=name, service=rules.Service(host, at_once, per_minute, per_day))


def person(name):
    return Asker(f"account:{name}", False)


def visitor(address):
    return Asker(f"address:{address}", True)


def row(count, y=0):
    """So many tiles side by side, on the row *y*."""
    return [Tile(18, x, y) for x in range(count)]


class Desk:
    """The rules, a clock that stands until it is moved, and the requests that
    are out."""

    def __init__(self):
        self.rules = rules.Rules()
        self.now = 0.0
        self.out = []
        #: Each request as it was sent: when, which tile, for whom.
        self.sent = []
        self._ids = itertools.count(1)

    def begin(self, a_photo, asker, tiles):
        return self.rules.begin(f"run {next(self._ids)}", a_photo, asker, tiles, tiles, self.now)

    def run(self, a_photo, asker, tiles):
        """A run that asks for the first of its tiles, as many as may wait."""
        run = self.begin(a_photo, asker, tiles)
        self.rules.ask(run, tiles[:rules.WAITING_OF_A_RUN], self.now)
        return run

    def send(self):
        """Send all that may be sent now: the tiles, in that order."""
        tiles = []
        while (want := self.rules.next(self.now)) is not None:
            if self.rules.sent(want, self.now):
                self.out.append(want)
                tiles.append(want.tile)
                self.sent.append((self.now, want.tile, want.by.asker.person))
        return tiles

    def back(self, tile, answer=TILE):
        """The request that is out for *tile* ends."""
        want = next(want for want in self.out if want.tile == tile)
        self.out.remove(want)
        self.rules.back(want, answer, self.now)

    def fail(self, answer=BUSY, *, takes=0):
        """Have a run's one request end with *answer*, so many seconds after it
        was sent, and say why the run is over then, None when it is not. It is
        ended after that. It waited out a service that was down before, so it
        does not wait for one that now is."""
        tile = Tile(18, next(self._ids), 9)
        run = self.run(photo(), person("m"), [tile])
        run.waited_out = "another pause"
        assert self.send() == [tile]
        self.now += takes
        self.back(tile, answer)
        over = run.over
        self.rules.end(run, self.now)
        return over

    def one_after_another(self, count):
        """The next so many tiles, each sent once the one before it came."""
        tiles = []
        for _ in range(count):
            (tile,) = self.send()
            tiles.append(tile)
            self.back(tile)
        return tiles

    def whole_day(self, a_photo, asker):
        """How many tiles are left of a person's day."""
        return self.rules._day(a_photo, asker, self.now).whole(self.now)

    def work(self, until, *loads, takes=0.6, answer=lambda tile: TILE):
        """Let the time pass until then, each request answered after *takes*
        seconds, and each load going on as its tiles come."""
        while True:
            for load in loads:
                load.turn()
            self.send()
            again = self.rules.look_again(self.now)
            times = [until, self.now + 5] + [want.sent_at + takes for want in self.out]
            self.now = min(times if again is None else [*times, again])
            self.rules.tick(self.now)
            for want in [want for want in self.out if want.sent_at + takes <= self.now]:
                self.back(want.tile, answer(want.tile))
            if self.now == until:
                return


class Load:
    """A node's load of many tiles: it keeps as many waiting as may, looks at
    least every 5 s at what came, and ends its run when all did."""

    def __init__(self, desk, a_photo, asker, tiles):
        self.desk = desk
        self.began_at = desk.now
        self.run = desk.begin(a_photo, asker, tiles)
        self.left = list(tiles)
        self.came = []
        self.took = None

    def turn(self):
        if self.took is not None:
            return
        self.came += self.desk.rules.heard_from(self.run, self.desk.now)
        if self.run.over is None and self.left:
            room = rules.WAITING_OF_A_RUN - len(self.run.waiting)
            more, self.left = self.left[:room], self.left[room:]
            self.desk.rules.ask(self.run, more, self.desk.now)
        if not self.run.waiting:
            self.took = self.desk.now - self.began_at
            self.desk.rules.end(self.run, self.desk.now)


class TestAtOnce:
    @pytest.mark.parametrize("at_once", [1, 4])
    def test_runs_hold_all_the_places_and_never_more(self, at_once):
        desk = Desk()
        desk.run(photo(at_once=at_once), person("a"), row(16))
        assert desk.send() == row(at_once)
        desk.run(photo(at_once=at_once), person("b"), row(16, y=1))
        assert desk.send() == []
        desk.back(Tile(18, 0, 0))
        assert desk.send() == row(1, y=1)

    def test_two_sources_of_one_service_share_its_places_each_by_its_own_number(self):
        wide, narrow = photo("wide", at_once=8), photo("narrow", at_once=4)
        desk = Desk()
        desk.run(narrow, person("a"), row(16))
        assert desk.send() == row(4)
        desk.run(wide, person("b"), row(16, y=1))
        assert desk.send() == row(4, y=1)
        desk.back(Tile(18, 0, 0))
        assert desk.send() == [Tile(18, 4, 1)]  # 7 are out, more than the narrow one's 4

    def test_another_service_has_its_own_places(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(16))
        desk.run(photo("elsewhere", host="tiles.example.org"), person("a"), row(16))
        assert len(desk.send()) == 8

    def test_visitors_never_hold_more_than_two_places(self):
        desk = Desk()
        for number in range(4):
            desk.run(photo(at_once=8), visitor(number), row(5, y=number))
        for _ in range(19):
            desk.send()
            assert len(desk.out) == 2
            desk.back(desk.out[0].tile)
        assert len(desk.sent) == 20

    def test_nobody_is_passed_over_because_the_visitors_places_are_taken(self):
        desk = Desk()
        desk.run(photo(), visitor("1"), row(4))
        assert len(desk.send()) == 2
        desk.run(photo(), person("a"), row(4, y=1))
        assert desk.send() == row(2, y=1)

    def test_an_accounts_places_are_none_of_the_visitors_two(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(2))
        assert desk.send() == row(2)
        desk.run(photo(), visitor("1"), row(4, y=1))
        assert desk.send() == row(2, y=1)


class TestAMinute:
    def test_no_sixty_seconds_hold_more_requests_than_the_minute_from_the_first_on(self):
        desk = Desk()
        loads = [Load(desk, photo(), person(name), row(1_000, y=y)) for y, name in enumerate("abc")]
        desk.work(180, *loads, takes=0.05)
        times = [when for when, *_ in desk.sent]
        assert len([when for when in times if when < 60]) == 600
        # The 601st after any request comes a minute later, to the rounding of a sum
        assert all(later - sooner > 59.999 for sooner, later in zip(times, times[600:]))
        assert len(times) > 1_700  # and the minute is used

    def test_two_sources_of_one_service_share_its_minute_each_by_its_own_number(self):
        few, many = photo("few", per_minute=2), photo("many", per_minute=3)
        desk = Desk()
        desk.run(few, person("a"), row(4))
        assert desk.send() == row(2)
        desk.run(many, person("b"), row(4, y=1))
        assert desk.send() == row(1, y=1)
        desk.now = 59.5
        for tile in [want.tile for want in desk.out]:
            desk.back(tile)
        assert desk.send() == []
        desk.now = 60
        assert len(desk.send()) == 3

    def test_a_tile_still_looked_for_in_the_store_has_its_place_in_the_minute(self):
        desk = Desk()
        desk.run(photo(per_minute=1), person("a"), row(3))
        want = desk.rules.next(desk.now)
        assert desk.rules.next(desk.now) is None
        desk.rules.found(want, HELD, desk.now)
        assert desk.send() == [Tile(18, 1, 0)]


class TestTurns:
    def test_the_person_served_longest_ago_goes_next_and_one_never_served_first(self):
        desk = Desk()
        desk.run(photo(at_once=1), person("a"), row(16))
        desk.run(photo(at_once=1), person("b"), row(16, y=1))
        assert [tile.y for tile in desk.one_after_another(3)] == [0, 1, 0]
        desk.run(photo(at_once=1), person("c"), row(16, y=2))
        assert [tile.y for tile in desk.one_after_another(5)] == [2, 1, 0, 2, 1]

    def test_a_persons_runs_take_turns_tile_by_tile_each_in_its_own_order(self):
        desk = Desk()
        desk.run(photo(at_once=1), person("a"), row(3))
        desk.run(photo(at_once=1), person("a"), row(3, y=1))
        desk.run(photo(at_once=1), person("b"), row(3, y=2))
        assert desk.one_after_another(7) == [
            Tile(18, 0, 0), Tile(18, 0, 2), Tile(18, 0, 1), Tile(18, 1, 2),
            Tile(18, 1, 0), Tile(18, 2, 2), Tile(18, 1, 1),
        ]

    def test_ten_tiles_come_soon_beside_another_accounts_two_thousand(self):
        desk = Desk()
        many = Load(desk, photo(), person("a"), row(2_000))
        desk.work(30, many)
        few = Load(desk, photo(), person("b"), row(10, y=1))
        desk.work(60, many, few)
        assert few.took is not None and few.took < 20
        assert many.took is None

    def test_only_the_turns_of_the_last_people_served_are_remembered(self, monkeypatch):
        monkeypatch.setattr(rules, "TURNS_KEPT", 2)
        desk = Desk()
        for y, name in enumerate("abac"):
            desk.run(photo(), person(name), row(1, y=y))
            desk.one_after_another(1)
        assert list(desk.rules._host(photo()).served) == ["account:a", "account:c"]

    def test_two_runs_of_768_tiles_started_together_both_finish(self):
        desk = Desk()
        loads = [Load(desk, photo(), person("a"), row(768, y=y)) for y in range(2)]
        desk.work(600, *loads)
        assert [len(load.came) for load in loads] == [768, 768]
        assert all(load.run.over == Why(ENDED) for load in loads)

    def test_a_run_that_waits_three_minutes_for_its_turn_is_not_ended(self):
        desk = Desk()
        slow = photo(per_minute=1)
        loads = [Load(desk, slow, person(name), row(1, y=y)) for y, name in enumerate("abcd")]
        desk.work(200, *loads)
        assert loads[3].took > 180
        assert loads[3].came == [(Tile(18, 0, 3), TILE)]


class TestOnceEach:
    def test_a_tile_several_ask_for_is_sent_for_once(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        runs = [desk.run(photo(), person(name), [tile]) for name in "ab"]
        assert desk.send() == [tile]
        runs.append(desk.run(photo(), person("c"), [tile]))
        assert desk.send() == []
        desk.back(tile)
        assert [run.came for run in runs] == [[(tile, TILE)]] * 3
        assert len(desk.sent) == 1

    def test_one_that_waits_in_a_runs_list_goes_ahead_on_the_turn_of_another_that_asks_for_it(self):
        tiles = row(16)
        desk = Desk()
        run = desk.run(photo(at_once=1), person("a"), tiles)
        assert desk.send() == tiles[:1]
        desk.run(photo(at_once=1), person("b"), [tiles[9]])
        desk.back(tiles[0])
        assert desk.one_after_another(2) == [tiles[9], tiles[1]]
        assert [tile for tile, _ in run.came] == [tiles[0], tiles[9], tiles[1]]

    def test_one_is_dropped_once_all_who_asked_have_left_unless_it_was_sent(self):
        sent, wanted_by_both, wanted_by_one = row(3)
        desk = Desk()
        first = desk.run(photo(at_once=1), person("a"), [sent, wanted_by_both, wanted_by_one])
        second = desk.run(photo(at_once=1), person("b"), [wanted_by_both])
        assert desk.send() == [sent]
        desk.rules.end(first, desk.now)
        desk.back(sent)
        assert desk.send() == [wanted_by_both]
        desk.rules.end(second, desk.now)
        desk.back(wanted_by_both)
        assert desk.send() == []
        assert not desk.rules._host(photo()).wants

    def test_the_store_is_looked_at_once_more_before_a_tile_is_sent(self):
        tile, few = Tile(18, 0, 0), photo(per_day=10)
        desk = Desk()
        runs = [desk.run(few, person(name), [tile]) for name in "ab"]
        desk.rules.found(desk.rules.next(desk.now), HELD, desk.now)
        assert [run.came for run in runs] == [[(tile, TILE)]] * 2
        assert desk.send() == []
        for run in runs:
            desk.rules.end(run, desk.now)
        assert [desk.whole_day(few, person(name)) for name in "ab"] == [10, 10]

    def test_one_whose_askers_leave_while_the_store_is_looked_at_is_not_sent(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        want = desk.rules.next(desk.now)
        desk.rules.end(run, desk.now)
        assert desk.rules.sent(want, desk.now) is False
        assert desk.rules._host(photo()).out == 0 and not desk.rules._host(photo()).wants

    def test_one_whose_run_ends_while_the_store_is_looked_at_goes_on_anothers_turn(self):
        (tile,), few = row(1), photo(per_day=10)
        desk = Desk()
        run = desk.run(few, person("a"), [tile])
        want = desk.rules.next(desk.now)
        other = desk.run(few, person("b"), [tile])
        desk.rules.end(run, desk.now)
        assert desk.rules.sent(want, desk.now) is False
        assert desk.send() == [tile]
        desk.rules.end(other, desk.now)
        assert [desk.whole_day(few, person(name)) for name in "ab"] == [10, 9]


class TestTheDay:
    def test_a_run_takes_its_whole_number_before_its_first_request(self):
        few = photo(per_day=10)
        desk = Desk()
        first = desk.begin(few, person("a"), row(6))
        second = desk.begin(few, person("a"), row(6, y=1))
        assert second == Why(DAY, minutes=288, needed=6, left=4, per_day=10)
        desk.rules.end(first, desk.now)
        assert not isinstance(desk.begin(few, person("a"), row(6, y=1)), Why)

    def test_the_eleventh_new_tile_waits_a_tenth_of_a_day(self):
        few = photo(per_day=10)
        desk = Desk()
        load = Load(desk, few, person("a"), row(10))
        desk.work(60, load)
        assert len(desk.sent) == 10 and load.took is not None
        eleventh = row(1, y=1)
        assert desk.begin(few, person("a"), eleventh) == Why(DAY, minutes=143, needed=1, left=0, per_day=10)
        desk.now = 8_639
        assert isinstance(desk.begin(few, person("a"), eleventh), Why)
        desk.now = 8_640
        desk.run(few, person("a"), eleventh)
        assert desk.send() == eleventh

    def test_a_refusal_says_the_minutes_rounded_up_and_none_when_it_never_will_be(self):
        desk = Desk()
        desk.begin(photo(), person("a"), row(19_600))
        assert desk.begin(photo(), person("a"), row(768)) == Why(DAY, minutes=27, needed=768, left=400, per_day=20_000)
        never = desk.begin(photo(per_day=10), person("a"), row(11))
        assert never == Why(DAY, minutes=None, needed=11, left=10, per_day=10)

    def test_a_run_pays_once_for_each_tile_sent_on_its_turn_and_for_no_other(self):
        twice, gone, brought, unsent = row(4)
        few = photo(at_once=2, per_day=100)
        desk = Desk()
        other = desk.run(few, person("b"), [brought])
        desk.send()
        run = desk.run(few, person("a"), [brought, twice, gone, unsent])
        assert desk.send() == [twice]
        desk.back(twice, BROKEN)
        assert desk.send() == [gone]
        desk.back(brought)
        desk.now = 5
        assert desk.send() == [twice]
        desk.back(gone, NOT_FOUND)
        desk.back(twice)
        desk.rules.end(run, desk.now)
        assert desk.whole_day(few, person("a")) == 98
        desk.rules.end(other, desk.now)
        assert desk.whole_day(few, person("b")) == 99

    def test_a_tile_several_ask_for_is_paid_for_once_whenever_the_others_asked(self):
        (tile,), few = row(1), photo(per_day=10)
        desk = Desk()
        runs = [desk.run(few, person(name), [tile]) for name in "ab"]
        want = desk.rules.next(desk.now)
        runs.append(desk.run(few, person("c"), [tile]))  # while the store is looked at
        assert desk.rules.sent(want, desk.now)
        runs.append(desk.run(few, person("d"), [tile]))  # while the request is out
        desk.rules.back(want, TILE, desk.now)
        for run in runs:
            assert run.came == [(tile, TILE)]
            desk.rules.end(run, desk.now)
        assert [desk.whole_day(few, person(name)) for name in "abcd"] == [9, 10, 10, 10]

    def test_the_day_is_counted_by_service_number_and_person(self):
        few = photo(per_day=2)
        desk = Desk()
        desk.begin(few, person("a"), row(2))
        assert desk.begin(few, person("a"), row(1, y=1)).code == DAY
        assert desk.begin(photo("another", per_day=2), person("a"), row(1, y=1)).code == DAY
        for a_photo, asker in (
            (few, person("b")), (photo(per_day=3), person("a")),
            (photo(host="tiles.example.org", per_day=2), person("a")),
        ):
            assert not isinstance(desk.begin(a_photo, asker, row(1, y=1)), Why)

    def test_only_days_that_are_whole_again_are_let_go(self, monkeypatch):
        monkeypatch.setattr(rules, "DAYS_KEPT", 2)
        few = photo(per_day=10)
        desk = Desk()
        desk.begin(few, person("a"), row(6))
        for name in "bcde":
            assert desk.whole_day(few, person(name)) == 10
        assert desk.whole_day(few, person("a")) == 4
        assert len(desk.rules._days) == 2


class TestA404:
    def test_it_is_an_answer_remembered_for_an_hour(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        runs = [desk.run(photo(), person(name), [tile]) for name in "ab"]
        desk.send()
        desk.back(tile, NOT_FOUND)
        assert [run.came for run in runs] == [[(tile, NOT_FOUND)]] * 2
        desk.now = 3_599
        assert desk.rules.without_a_picture(photo(), row(2), desk.now) == [tile]
        assert desk.run(photo(), person("a"), [tile]).came == [(tile, NOT_FOUND)]
        assert desk.send() == []
        desk.now = 3_600
        assert desk.rules.without_a_picture(photo(), row(2), desk.now) == []
        desk.run(photo(), person("a"), [tile])
        assert desk.send() == [tile]

    def test_a_run_that_asks_later_is_told_with_no_request(self):
        tile, few = Tile(18, 0, 0), photo(per_day=10)
        desk = Desk()
        later = desk.begin(few, person("a"), [tile])
        desk.run(few, person("b"), [tile])
        desk.send()
        desk.back(tile, NOT_FOUND)
        desk.rules.ask(later, [tile], desk.now)
        assert later.came == [(tile, NOT_FOUND)] and desk.send() == []
        desk.rules.end(later, desk.now)
        assert desk.whole_day(few, person("a")) == 10

    def test_the_ones_known_longest_are_forgotten_first(self, monkeypatch):
        monkeypatch.setattr(rules, "NONES_KEPT", 2)
        desk = Desk()
        desk.run(photo(), person("a"), row(3))
        for tile in desk.send():
            desk.back(tile, NOT_FOUND)
        assert desk.rules.without_a_picture(photo(), row(3), desk.now) == row(3)[1:]

    def test_one_that_is_answered_again_after_its_hour_is_known_from_then_on(self, monkeypatch):
        monkeypatch.setattr(rules, "NONES_KEPT", 2)
        first, second, third = row(3)
        desk = Desk()
        for desk.now, tile in ((0, first), (10, second), (3_600, first), (3_601, third)):
            desk.run(photo(), person("a"), [tile])
            assert desk.send() == [tile]
            desk.back(tile, NOT_FOUND)
        assert desk.rules.without_a_picture(photo(), row(3), desk.now) == [first, third]


class TestTriedAgain:
    @pytest.mark.parametrize("answer", [NO_ANSWER, BROKEN, BUSY])
    def test_a_run_asks_again_5_s_and_30_s_later_three_times_in_all(self, answer):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(), person("a"), [tile])
        for wait in (5, 30):
            assert desk.send() == [tile]
            desk.back(tile, answer)
            desk.now += wait - 0.5
            assert desk.send() == []
            desk.now += 0.5
        assert desk.send() == [tile]
        desk.back(tile, answer)
        assert run.came == [(tile, answer)]
        assert run.over is None and not run.waiting

    def test_a_429_is_tried_again_after_the_pause_it_asks_for(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(), person("a"), [tile])
        for _ in range(2):
            assert desk.send() == [tile]
            desk.back(tile, refused(429, wait_s=60))
            desk.now += 59.5
            assert desk.send() == []
            desk.now += 0.5
        assert desk.send() == [tile]
        desk.back(tile)
        assert run.came == [(tile, TILE)]

    @pytest.mark.parametrize("answer", [FORBIDDEN, refused(408), refused(302), refused(None, "it sent text/xml")])
    def test_anything_else_is_missing_at_once(self, answer):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(), person("a"), row(2))
        desk.send()
        desk.back(tile, answer)
        assert run.came == [(tile, answer)] and run.over is None
        desk.now = 100
        assert desk.send() == []

    def test_each_run_has_its_own_three_tries_and_the_first_that_is_due_sends(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(), person("a"), [tile])
        desk.send()
        desk.back(tile, BROKEN)
        later = desk.run(photo(), person("b"), [tile])
        for due in (5, 10, 40):  # the first run's 5 s, then the later one's 5 and 30
            desk.now = due - 0.5
            assert desk.send() == []
            desk.now = due
            assert desk.send() == [tile]
            desk.back(tile, BROKEN)
        assert run.came == later.came == [(tile, BROKEN)] and not desk.rules._host(photo()).wants

    def test_a_tile_one_run_misses_is_asked_for_again_by_the_next(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        desk.run(photo(), person("a"), [tile])
        desk.send()
        desk.back(tile, FORBIDDEN)
        run = desk.run(photo(), person("b"), [tile])
        assert desk.send() == [tile]
        desk.back(tile)
        assert run.came == [(tile, TILE)]

    @pytest.mark.parametrize("between", [TILE, NOT_FOUND])
    def test_five_missing_in_a_row_end_a_run_and_a_tile_or_a_404_starts_anew(self, between):
        desk = Desk()
        run = desk.run(photo(at_once=1), person("a"), row(16))
        for answer in [FORBIDDEN] * 4 + [between] + [FORBIDDEN] * 4:
            (tile,) = desk.send()
            desk.back(tile, answer)
        assert run.over is None and run.came[4] == (Tile(18, 4, 0), between)
        (tile,) = desk.send()
        desk.back(tile, FORBIDDEN)
        assert run.over == Why(MISSING, words="403 Forbidden")
        assert desk.send() == []


#: The time of day a ``Retry-After`` is read at.
WALL = 1_700_000_000


def date(seconds):
    """The date so many seconds after :data:`WALL`, as an answer says it."""
    return formatdate(WALL + seconds, usegmt=True)


class TestAPause:
    @pytest.mark.parametrize("words, seconds", [
        ("60", 60), ("1.5", 1.5), ("86400", 900), ("inf", 900), (date(60), 60), (date(7_200), 900),
        # and those that name no time to come
        ("0", 30), ("-5", 30), ("nan", 30), ("", 30), ("soon", 30), (date(-60), 30),
    ])
    def test_a_retry_after_asks_for_its_time_at_most_15_minutes_or_for_30_s(self, words, seconds):
        assert rules.asked_to_wait(words, WALL) == seconds

    @pytest.mark.parametrize("answer, seconds", [
        (refused(429), 30), (refused(429, wait_s=60), 60), (refused(403, wait_s=60), 60), (refused(503, wait_s=60), 60),
    ])
    def test_a_429_or_a_refusal_that_names_a_time_stops_every_request_at_once(self, answer, seconds):
        desk = Desk()
        desk.run(photo(), person("a"), row(16))
        desk.run(photo("another", host="tiles.example.org"), person("a"), row(1, y=7))
        assert len(desk.send()) == 5
        desk.back(Tile(18, 0, 0), answer)
        desk.back(Tile(18, 1, 0))
        assert desk.send() == []
        desk.now = seconds - 0.5
        assert desk.send() == []
        desk.back(Tile(18, 0, 7))
        desk.run(photo("another", host="tiles.example.org"), person("b"), row(1, y=8))
        assert desk.send() == row(1, y=8), "another service was not asked"
        desk.now = seconds
        assert len(desk.send()) == 2

    def test_a_refusal_that_names_none_starts_none(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(16))
        desk.send()
        desk.back(Tile(18, 0, 0), FORBIDDEN)
        assert desk.send() == [Tile(18, 4, 0)]

    def test_one_that_ends_sooner_does_not_shorten_the_one_that_is_on(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(3))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, "wait", wait_s=600))
        desk.back(Tile(18, 1, 0), refused(429, "wait a little", wait_s=10))
        assert desk.begin(photo(), person("a"), row(1, y=9)) == Why(ASKED, words="wait", minutes=10)
        desk.back(Tile(18, 2, 0), refused(429, "wait longer", wait_s=900))
        assert desk.begin(photo(), person("a"), row(1, y=9)) == Why(ASKED, words="wait longer", minutes=15)

    def test_one_that_starts_between_a_place_and_its_request_stops_the_request(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(16))
        first, second = desk.rules.next(0), desk.rules.next(0)
        assert desk.rules.sent(first, 0)
        desk.rules.back(first, refused(429, wait_s=60), 0)
        assert desk.rules.sent(second, 0) is False
        assert desk.rules._host(photo()).out == 0
        assert second.tile in run.waiting
        desk.now = 60
        assert desk.send() == row(4)

    def test_a_429_that_says_60_s_is_waited_out_by_a_run_that_then_finishes(self):
        answers = {Tile(18, 40, 0): [refused(429, wait_s=60)]}
        desk = Desk()
        load = Load(desk, photo(), person("a"), row(100))
        desk.work(300, load, answer=lambda tile: answers[tile].pop() if answers.get(tile) else TILE)
        assert len(load.came) == 100 and load.run.over == Why(ENDED)
        times = [when for when, *_ in desk.sent]
        gaps = [later - sooner for sooner, later in zip(times, times[1:])]
        assert 60 <= max(gaps) < 61 and sorted(gaps)[-2] < 1


class TestDown:
    def test_five_quick_failures_are_not_down_and_the_same_over_30_s_are(self):
        words = "503 Service Unavailable"
        desk = Desk()
        desk.now = 1_000
        for _ in range(8):
            assert desk.fail() is None
        desk.now = 1_029
        assert desk.fail(takes=0.5) is None
        assert desk.fail(takes=0.5) == Why(DOWN, words=words, minutes=2)
        assert desk.now == 1_030
        desk.run(photo(), person("a"), row(1))
        for desk.now in (1_030, 1_149.5):
            assert desk.send() == []
        desk.now = 1_150
        assert desk.send() == row(1)

    def test_the_30_s_are_from_the_first_that_was_sent_though_it_ends_last(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(1))
        assert desk.send() == row(1)
        desk.now = 20
        for _ in range(4):
            assert desk.fail() is None
        desk.now = 30
        desk.back(Tile(18, 0, 0), BUSY)
        for desk.now in (30, 149.5):
            assert desk.send() == []
        desk.now = 150
        assert desk.send() == row(1)

    @pytest.mark.parametrize("answer", [NO_ANSWER, refused(502), refused(503), refused(504)])
    def test_no_answer_and_a_502_503_or_504_count(self, answer):
        desk = Desk()
        for _ in range(4):
            assert desk.fail(answer, takes=10) is None
        assert desk.fail(answer).code == DOWN

    @pytest.mark.parametrize("answer", [TILE, NOT_FOUND, BROKEN, FORBIDDEN, refused(None, "it sent text/xml")])
    def test_any_other_answer_starts_the_row_anew(self, answer):
        desk = Desk()
        for _ in range(4):
            desk.fail(takes=10)
        desk.fail(answer)
        for _ in range(4):
            assert desk.fail(takes=10) is None
        assert desk.fail().code == DOWN

    def test_a_short_pause_the_service_asks_for_does_not_start_the_row_anew(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(1))
        assert desk.send() == row(1)
        for _ in range(3):
            assert desk.fail(takes=10) is None
        assert desk.fail(refused(503, wait_s=5)) is None
        desk.now = 36  # that pause is over, and the request sent before it is the fifth to fail
        desk.back(Tile(18, 0, 0), NO_ANSWER)
        for desk.now in (36, 155.5):
            assert desk.send() == []
        desk.now = 156
        assert desk.send() == row(1)

    @pytest.mark.parametrize("first", [None, refused(429, wait_s=60)])
    def test_after_a_pause_one_more_failure_is_enough(self, first):
        desk = Desk()
        for _ in range(4 if first is None else 0):
            desk.fail(takes=10)
        desk.fail(first or BUSY)
        desk.now += 120
        assert desk.fail().code == DOWN
        desk.now += 120
        desk.fail(TILE)
        assert desk.fail() is None

    @pytest.mark.parametrize("answer", [BUSY, TILE])
    def test_what_comes_back_during_a_pause_neither_prolongs_nor_undoes_it(self, answer):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(2))
        assert desk.send() == row(2)
        desk.rules.end(run, desk.now)
        for _ in range(3):
            desk.fail(takes=10)
        desk.back(Tile(18, 0, 0), BUSY)
        assert desk.fail().code == DOWN  # at 30 s, for 2 minutes
        desk.now = 40
        desk.back(Tile(18, 1, 0), answer)
        desk.now = 150
        assert desk.fail().code == DOWN

    def test_a_failure_of_a_request_sent_before_the_pause_is_not_that_one(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(2))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, wait_s=10))
        desk.now = 14
        desk.back(Tile(18, 1, 0), NO_ANSWER)
        assert desk.send() == [Tile(18, 0, 0)]

    def test_failures_that_come_back_during_a_pause_do_not_start_another(self):
        desk = Desk()
        run = desk.run(photo(at_once=16), person("a"), row(16))
        assert desk.send() == row(16)
        desk.now = 30
        for tile in row(16)[:5]:
            desk.back(tile, NO_ANSWER)
        desk.now = 40
        for tile in row(16)[5:]:
            desk.back(tile, NO_ANSWER)
        desk.now = 149.5
        assert desk.send() == []
        desk.now = 150
        assert desk.send() == row(16) and run.over is None


class TestARunAndAServiceThatIsDown:
    """One pause of 2 minutes is waited out in a run's life."""

    @pytest.mark.parametrize("count", [2, 200])
    @pytest.mark.parametrize("answer, takes", [(NO_ANSWER, 15), (BUSY, 0.1)])
    def test_a_run_lives_through_100_s_of_no_service_and_gets_all_its_tiles(self, answer, takes, count):
        desk = Desk()
        load = Load(desk, photo(), person("a"), row(count))
        desk.work(100, load, takes=takes, answer=lambda tile: answer)
        assert load.came == [] and load.run.over is None
        desk.work(400, load)
        assert load.run.over == Why(ENDED)
        assert len(load.came) == count and dict(load.came) == dict.fromkeys(row(count), TILE)

    @pytest.mark.parametrize("count", [2, 200])
    @pytest.mark.parametrize("answer, takes", [(NO_ANSWER, 15), (BUSY, 0.1)])
    def test_a_run_ends_at_the_second_pause_with_the_minutes_and_what_the_service_said(self, answer, takes, count):
        desk = Desk()
        load = Load(desk, photo(), person("a"), row(count))
        desk.work(600, load, takes=takes, answer=lambda tile: answer)
        assert load.run.over == Why(DOWN, words=answer.words, minutes=2)
        assert load.came == [] and 150 < load.took < 220

    def test_it_is_one_in_a_runs_life_whether_the_run_or_the_pause_began_first(self):
        down = Why(DOWN, words="503 Service Unavailable", minutes=2)
        desk = Desk()
        before = desk.begin(photo(), person("a"), row(100))
        for _ in range(4):
            desk.fail(takes=10)
        assert desk.fail() == down  # at 40 s, until 160 s
        desk.now = 159
        during = desk.begin(photo(), person("b"), row(100, y=1))
        desk.now = 160
        after = desk.begin(photo(), person("c"), row(100, y=2))
        desk.fail(TILE)
        for _ in range(4):
            desk.fail(takes=10)
        assert [run.over for run in (before, during, after)] == [None] * 3
        assert desk.fail() == down
        assert [run.over for run in (before, during, after)] == [down, down, None]

    def test_a_failure_that_finds_it_down_is_none_of_a_tiles_three_tries(self):
        first, second = row(2)
        desk = Desk()
        run = desk.run(photo(), person("a"), [first, second])
        for desk.now in (0, 5):
            assert desk.send() == [first, second]
            desk.back(first, BUSY)
            desk.back(second, BUSY)
        desk.now = 35
        assert desk.send() == [first, second]
        desk.back(first, BUSY)  # the fifth in a row
        desk.back(second, BROKEN)  # any other answer is about the tile
        assert run.came == [(second, BROKEN)]
        desk.now = 155
        assert desk.send() == [first]
        desk.back(first)
        assert run.came == [(second, BROKEN), (first, TILE)] and run.over is None


class TestInAPause:
    def paused(self, seconds):
        """A service that asked to wait so long, at 0 s."""
        desk = Desk()
        desk.fail(refused(429, "429 Too Many Requests", wait_s=seconds))
        return desk

    def test_a_run_waits_when_no_more_than_two_minutes_are_left(self):
        desk = self.paused(200)
        desk.now = 80
        run = desk.run(photo(), person("a"), row(16))
        for desk.now in (80, 199.5):
            assert desk.send() == []
        desk.now = 200
        assert desk.send() == row(4) and run.over is None

    def test_a_run_does_not_start_when_more_are_and_is_told_the_minutes(self):
        few = photo(per_day=100)
        desk = self.paused(900)
        for desk.now, minutes in ((0, 15), (59, 15), (61, 14), (779, 3)):
            assert desk.begin(few, person("a"), row(16)) == Why(
                ASKED, words="429 Too Many Requests", minutes=minutes)
        assert desk.whole_day(few, person("a")) == 100

    def test_a_run_waits_out_two_minutes_as_often_as_the_service_asks(self):
        desk = Desk()
        run = desk.run(photo(at_once=1), person("a"), row(16))
        for desk.now in (0, 120, 240, 360):
            (tile,) = desk.send()
            desk.back(tile, refused(429, wait_s=120))
            assert desk.send() == [] and run.over is None

    @pytest.mark.parametrize("seconds, minutes", [(121, 3), (601, 11)])
    def test_a_run_that_was_going_ends_when_it_asks_for_more(self, seconds, minutes):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(100))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, wait_s=seconds))
        assert run.over == Why(ASKED, words="its own words", minutes=minutes)

    def test_a_try_that_fails_in_a_pause_the_service_asked_for_is_one_of_the_three(self):
        first, second = row(2)
        desk = Desk()
        run = desk.run(photo(), person("a"), [first, second])
        for desk.now in (0, 5):
            assert desk.send() == [first, second]
            desk.back(first, BROKEN)
            desk.back(second, BROKEN)
        desk.now = 35
        assert desk.send() == [first, second]
        desk.back(second, refused(429, wait_s=60))
        desk.back(first, NO_ANSWER)
        assert [tile for tile, _ in run.came] == [second, first] and run.over is None

    def test_a_run_whose_last_tile_went_missing_needs_no_request_and_does_not_end(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        for desk.now, answer in ((0, BROKEN), (5, BROKEN), (35, refused(429, wait_s=600))):
            assert desk.send() == row(1) and run.came == []
            desk.back(Tile(18, 0, 0), answer)
        assert run.came == [(Tile(18, 0, 0), answer)] and run.over is None

    def test_a_run_whose_last_tiles_are_all_on_their_way_does_not_end_unless_one_fails(self):
        over = Why(ASKED, words="its own words", minutes=10)
        desk = Desk()
        runs = [desk.run(photo(), person(name), row(1, y=y)) for y, name in enumerate("abc")]
        desk.send()
        desk.back(Tile(18, 0, 2), refused(429, wait_s=600))
        assert [run.over for run in runs] == [None, None, over]
        desk.back(Tile(18, 0, 0))
        assert runs[0].came == [(Tile(18, 0, 0), TILE)] and runs[0].over is None
        assert runs[1].over is None
        desk.back(Tile(18, 0, 1), BROKEN)
        assert runs[1].over == over


class TestHeldBack:
    """Why none of a run's tiles is on its way, while Curio holds them back."""

    def test_a_minute_that_is_full_with_its_number(self):
        desk = Desk()
        run = desk.run(photo(per_minute=2), person("a"), row(3))
        assert desk.send() == row(2)
        assert desk.rules.held_back(run, desk.now) is None  # two are on their way
        for tile in row(2):
            desk.back(tile)
        for desk.now in (0, 59.5):
            assert desk.rules.held_back(run, desk.now) == Why(rules.FULL, per_minute=2)
        desk.now = 60
        assert desk.rules.held_back(run, desk.now) is None

    def test_a_pause_with_the_services_words_and_the_minutes_that_are_left(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, "429 Too Many Requests", wait_s=90))
        for desk.now, minutes in ((0, 2), (29, 2), (31, 1), (89.5, 1)):
            assert desk.rules.held_back(run, desk.now) == Why(ASKED, words="429 Too Many Requests", minutes=minutes)
        desk.now = 90
        assert desk.rules.held_back(run, desk.now) is None

    def test_a_service_that_is_down_with_what_it_answered(self):
        desk = Desk()
        for _ in range(4):
            desk.fail(takes=10)
        down = desk.fail()
        run = desk.run(photo(), person("a"), row(1))
        assert desk.rules.held_back(run, desk.now) == down == Why(DOWN, words="503 Service Unavailable", minutes=2)

    def test_tiles_that_are_all_asked_for_again_a_little_later(self):
        first, second = row(2)
        desk = Desk()
        run = desk.run(photo(at_once=1), person("a"), [first, second])
        assert desk.send() == [first]
        desk.back(first, BROKEN)
        assert desk.rules.held_back(run, desk.now) is None  # the other may go
        assert desk.send() == [second]
        desk.back(second, BROKEN)
        for desk.now in (0, 4.5):
            assert desk.rules.held_back(run, desk.now) == Why(rules.AGAIN)
        desk.now = 5
        assert desk.rules.held_back(run, desk.now) is None

    def test_a_run_that_waits_for_its_turn_or_for_nothing_is_not(self):
        desk = Desk()
        desk.run(photo(at_once=1), person("a"), row(1))
        assert desk.send() == row(1)
        run = desk.run(photo(at_once=1), person("b"), row(1, y=1))
        assert desk.send() == []
        assert desk.rules.held_back(run, desk.now) is None
        desk.rules.end(run, desk.now)
        assert desk.rules.held_back(run, desk.now) is None


class TestTwoMinutesOut:
    def test_only_the_time_with_a_request_out_counts(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        desk.send()
        desk.now = 100
        desk.back(Tile(18, 0, 0), BROKEN)
        desk.now = 300  # its next try is long due: it waited for its turn
        desk.rules.heard_from(run, desk.now)
        desk.send()
        desk.now = 319.5
        desk.rules.tick(desk.now)
        assert run.over is None
        desk.now = 320
        desk.rules.tick(desk.now)
        assert run.over == Why(SILENT)

    @pytest.mark.parametrize("answer", [TILE, NOT_FOUND])
    def test_a_tile_or_a_404_starts_the_count_anew(self, answer):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(2))
        desk.send()
        desk.now = 100
        desk.back(Tile(18, 0, 0), answer)
        for desk.now in (150, 200, 219.5):
            desk.rules.heard_from(run, desk.now)
            desk.rules.tick(desk.now)
            assert run.over is None
        desk.now = 220
        desk.rules.tick(desk.now)
        assert run.over == Why(SILENT)

    def test_a_tile_that_was_sent_for_another_counts_from_when_the_run_asked(self):
        desk = Desk()
        desk.run(photo(), person("m"), row(1))
        desk.send()
        desk.now = 10
        run = desk.run(photo(), person("a"), row(1))
        for desk.now in (60, 110, 129.5):
            desk.rules.heard_from(run, desk.now)
            desk.rules.tick(desk.now)
            assert run.over is None
        desk.now = 130
        desk.rules.tick(desk.now)
        assert run.over == Why(SILENT)

    def test_a_missing_tile_does_not(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(2))
        desk.send()
        desk.now = 60
        desk.back(Tile(18, 0, 0), FORBIDDEN)
        desk.rules.heard_from(run, desk.now)
        desk.now = 119.5
        desk.rules.heard_from(run, desk.now)
        desk.rules.tick(desk.now)
        assert run.over is None
        desk.now = 120
        desk.rules.tick(desk.now)
        assert run.over == Why(SILENT)


class TestTheEndOfARun:
    def test_one_nobody_asks_about_for_a_minute_ends_and_gives_back(self):
        few = photo(per_day=100)
        desk = Desk()
        run = desk.run(few, person("a"), row(50))
        assert len(desk.send()) == 4
        desk.now = 20
        desk.rules.ask(run, [], desk.now)
        desk.now = 79.5
        desk.rules.tick(desk.now)
        assert run.over is None
        desk.rules.heard_from(run, desk.now)
        for tile in row(4):
            desk.back(tile, NO_ANSWER)  # so that none is out for 2 minutes
        desk.now = 139
        desk.rules.tick(desk.now)
        assert run.over is None
        desk.now = 139.5
        desk.rules.tick(desk.now)
        assert run.over == Why(LEFT)
        assert desk.whole_day(few, person("a")) == 96

    def test_a_tile_that_cannot_be_written_ends_all_who_asked_with_the_systems_words(self):
        full = Answer(rules.NOT_KEPT, words="No space left on device")
        desk = Desk()
        runs = [desk.run(photo(), person(name), row(50)) for name in "ab"]
        desk.send()
        desk.back(Tile(18, 0, 0), full)
        assert [run.over for run in runs] == [Why(DISK, words="No space left on device")] * 2
        assert desk.send() == []

    def test_what_waited_is_dropped_and_what_is_on_its_way_is_finished(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(16))
        assert desk.send() == row(4)
        desk.rules.end(run, desk.now)
        assert run.over == Why(ENDED)
        assert desk.send() == []
        another = desk.run(photo(), person("b"), [Tile(18, 2, 0)])
        assert desk.send() == []  # it is on its way
        for tile in row(4):
            desk.back(tile)
        assert another.came == [(Tile(18, 2, 0), TILE)] and run.came == []

    def test_a_late_call_learns_why_and_an_unknown_run_is_none(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(16))
        desk.now = 60
        desk.rules.tick(desk.now)
        assert desk.rules.run(run.id) is run and run.over == Why(LEFT)
        desk.rules.ask(run, row(16), desk.now)
        assert desk.send() == []
        assert desk.rules.run("another") is None

    def test_only_the_last_runs_that_ended_are_remembered(self, monkeypatch):
        monkeypatch.setattr(rules, "OVER_KEPT", 2)
        desk = Desk()
        runs = [desk.run(photo(), person("a"), row(1)) for _ in range(3)]
        for run in runs:
            desk.rules.end(run, desk.now)
        assert [desk.rules.run(run.id) for run in runs] == [None, *runs[1:]]

    def test_an_open_run_names_its_tiles_those_that_were_here_too(self):
        here, new, another = row(3)
        desk = Desk()
        run = desk.rules.begin("a run", photo(), person("a"), [here, new], [new], desk.now)
        assert [desk.rules.names("photo", tile) for tile in (here, new, another)] == [True, True, False]
        assert not desk.rules.names("another photo", here)
        desk.rules.end(run, desk.now)
        assert not desk.rules.names("photo", here)

    def test_a_run_has_at_most_16_waiting_and_asks_only_for_its_own_new_tiles_once(self):
        desk = Desk()
        run = desk.begin(photo(), person("a"), row(40))
        for tiles in (row(17), row(1, y=9), row(1) * 2):
            with pytest.raises(ValueError):
                desk.rules.ask(run, tiles, desk.now)
        assert not run.waiting
        desk.rules.ask(run, row(16), desk.now)
        with pytest.raises(ValueError):
            desk.rules.ask(run, [Tile(18, 20, 0)], desk.now)
        desk.send()
        desk.back(Tile(18, 0, 0))
        desk.rules.ask(run, [Tile(18, 20, 0)], desk.now)
        with pytest.raises(ValueError):
            desk.rules.ask(run, [Tile(18, 0, 0)], desk.now)


class TestWhenToLookAgain:
    def test_never_when_nothing_waits(self):
        assert Desk().rules.look_again(0) is None

    def test_at_a_runs_minute_a_try_a_pauses_end_or_room_in_the_minute(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        assert desk.rules.look_again(desk.now) == 60  # nobody asks about it
        desk.send()
        desk.now = 10
        desk.rules.heard_from(run, desk.now)
        assert desk.rules.look_again(desk.now) == 70
        desk.back(Tile(18, 0, 0), BROKEN)
        assert desk.rules.look_again(desk.now) == 15  # its next try
        desk.now = 15
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, wait_s=40))
        assert desk.rules.look_again(desk.now) == 55  # the pause ends

    def test_at_the_end_of_a_runs_two_minutes(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        desk.send()
        desk.now = 100
        desk.rules.heard_from(run, desk.now)
        assert desk.rules.look_again(desk.now) == 120

    def test_when_the_minute_has_room_by_the_number_of_the_one_that_waits(self):
        many, few = photo("many", at_once=8, per_minute=600), photo("few", at_once=8, per_minute=2)
        desk = Desk()
        for desk.now in (0, 1, 2):
            run = desk.run(many, person("a"), [Tile(18, desk.now, 0)])
            desk.send()
            desk.rules.end(run, desk.now)
        desk.run(few, person("b"), row(1, y=1))
        assert desk.send() == []
        assert desk.rules.look_again(desk.now) == 61  # when one of the three is left
