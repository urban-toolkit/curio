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
    ASKED, DAY, DISK, DOWN, ENDED, FAILED, LATE, LEFT, MANY, MISSING, NONE, SILENT, Answer, Why,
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

    def show(self, a_photo, asker, tile):
        return self.rules.show(a_photo, asker, tile, self.now)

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
        """What a page is told whose picture's request ends with *answer*, so
        many seconds after it was sent."""
        tile = Tile(18, next(self._ids), 9)
        ask = self.show(photo(), person("m"), tile)
        assert self.send() == [tile], ask.answer
        self.now += takes
        self.back(tile, answer)
        return ask.answer

    def one_after_another(self, count):
        """The next so many tiles, each sent once the one before it came."""
        tiles = []
        for _ in range(count):
            (tile,) = self.send()
            tiles.append(tile)
            self.back(tile)
        return tiles

    def whole_day(self, a_photo, asker, use=rules.RUNS):
        """How many tiles are left of a person's day."""
        return self.rules._day(a_photo, asker, use, self.now).whole(self.now)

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
    def test_runs_hold_all_places_but_one(self):
        desk = Desk()
        desk.run(photo(at_once=4), person("a"), row(16))
        assert desk.send() == row(3)
        desk.show(photo(at_once=4), person("b"), Tile(18, 0, 9))
        assert desk.send() == [Tile(18, 0, 9)]

    def test_a_run_holds_the_one_place_of_a_service_that_takes_one_request(self):
        desk = Desk()
        desk.run(photo(at_once=1), person("a"), row(16))
        assert desk.send() == row(1)

    def test_two_sources_of_one_service_share_its_places_each_by_its_own_number(self):
        wide, narrow = photo("wide", at_once=8), photo("narrow", at_once=4)
        desk = Desk()
        desk.run(narrow, person("a"), row(16))
        assert len(desk.send()) == 3
        desk.run(wide, person("b"), row(16, y=1))
        assert len(desk.send()) == 4  # runs hold 7 of the wide one's 8
        desk.back(Tile(18, 0, 0))
        assert desk.send() == [Tile(18, 4, 1)]  # 6 are out, more than the narrow one's 4

    def test_another_service_has_its_own_places(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(16))
        desk.run(photo("elsewhere", host="tiles.example.org"), person("a"), row(16))
        assert len(desk.send()) == 6

    def test_visitors_never_hold_more_than_two_places(self):
        desk = Desk()
        for number in range(4):
            desk.run(photo(at_once=8), visitor(number), row(4, y=number))
            desk.show(photo(at_once=8), visitor(number), Tile(18, number, 9))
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
        assert desk.send() == row(1, y=1)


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
        for x in range(4):
            desk.show(few, person("a"), Tile(18, x, 0))
        assert len(desk.send()) == 2
        for x in range(4):
            desk.show(many, person("b"), Tile(18, x, 1))
        assert desk.send() == [Tile(18, 0, 1)]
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
    def test_a_picture_goes_first_and_after_three_the_fourth_turn_is_a_runs(self):
        desk = Desk()
        desk.run(photo(at_once=1), person("a"), row(16))
        for x in range(9):
            desk.show(photo(at_once=1), person("b"), Tile(18, x, 9))
        order = [tile.y for tile in desk.one_after_another(12)]
        assert order == [9, 9, 9, 0] * 3

    def test_pictures_with_no_run_that_waits_use_up_no_turn_of_theirs(self):
        desk = Desk()
        for x in range(10):
            desk.show(photo(at_once=1), person("b"), Tile(18, x, 9))
        desk.one_after_another(5)
        desk.run(photo(at_once=1), person("a"), row(16))
        order = [tile.y for tile in desk.one_after_another(4)]
        assert order == [9, 9, 9, 0]

    def test_runs_that_keep_coming_leave_pictures_a_place(self):
        desk = Desk()
        for y, name in enumerate("abcd"):
            desk.run(photo(), person(name), row(16, y=y))
        for turn in range(12):
            desk.send()
            assert len(desk.out) == 3
            asked = Tile(18, turn, 9)
            desk.show(photo(), person("m"), asked)
            assert desk.send() == [asked]
            desk.back(asked)
            desk.back(desk.out[0].tile)

    def test_the_person_served_longest_ago_goes_next_and_one_never_served_first(self):
        desk = Desk()
        desk.run(photo(at_once=1), person("a"), row(16))
        desk.run(photo(at_once=1), person("b"), row(16, y=1))
        assert [tile.y for tile in desk.one_after_another(3)] == [0, 1, 0]
        desk.run(photo(at_once=1), person("c"), row(16, y=2))
        assert [tile.y for tile in desk.one_after_another(5)] == [2, 1, 0, 2, 1]

    def test_pictures_take_turns_by_person_too(self):
        desk = Desk()
        for x in range(3):
            desk.show(photo(at_once=1), person("a"), Tile(18, x, 0))
        for x in range(3):
            desk.show(photo(at_once=1), person("b"), Tile(18, x, 1))
        order = desk.one_after_another(6)
        assert [tile.y for tile in order] == [0, 1, 0, 1, 0, 1]
        assert [tile.x for tile in order] == [0, 0, 1, 1, 2, 2]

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
        assert loads[3].came == [(Tile(18, 0, 3), HELD)]


class TestOnceEach:
    def test_a_tile_several_ask_for_is_sent_for_once(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        runs = [desk.run(photo(), person(name), [tile]) for name in "ab"]
        pictures = [desk.show(photo(), person("c"), tile)]
        assert desk.send() == [tile]
        runs.append(desk.run(photo(), person("d"), [tile]))
        pictures.append(desk.show(photo(), person("d"), tile))
        assert desk.send() == []
        desk.back(tile)
        assert [run.came for run in runs] == [[(tile, HELD)]] * 3
        assert [ask.answer for ask in pictures] == [HELD, HELD]
        assert len(desk.sent) == 1

    def test_one_that_waits_in_a_runs_list_goes_ahead_when_a_page_asks_for_it(self):
        tiles = row(16)
        desk = Desk()
        run = desk.run(photo(at_once=1), person("a"), tiles)
        assert desk.send() == tiles[:1]
        desk.show(photo(at_once=1), person("b"), tiles[9])
        desk.back(tiles[0])
        assert desk.one_after_another(2) == [tiles[9], tiles[1]]
        assert [tile for tile, _ in run.came] == [tiles[0], tiles[9], tiles[1]]

    def test_one_whose_askers_have_all_left_is_dropped_unless_it_was_sent(self):
        shown, waiting = Tile(18, 0, 9), Tile(18, 1, 9)
        desk = Desk()
        run = desk.run(photo(at_once=1), person("a"), row(3))
        asks = [desk.show(photo(at_once=1), person("b"), tile) for tile in (shown, waiting)]
        assert desk.send() == [shown]
        desk.rules.end(run, desk.now)
        for ask in asks:
            desk.rules.leave(ask, desk.now)
        desk.back(shown)
        assert desk.send() == []
        assert not desk.rules._host(photo()).wants

    def test_the_store_is_looked_at_once_more_before_a_tile_is_sent(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(per_day=10), person("a"), [tile])
        ask = desk.show(photo(per_day=10), person("b"), tile)
        desk.rules.found(desk.rules.next(desk.now), HELD, desk.now)
        assert run.came == [(tile, HELD)] and ask.answer == HELD
        assert desk.send() == []
        desk.rules.end(run, desk.now)
        assert desk.whole_day(photo(per_day=10), person("a")) == 10
        assert desk.whole_day(photo(per_day=10), person("b"), rules.PICTURES) == 10

    def test_one_whose_askers_leave_while_the_store_is_looked_at_is_not_sent(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(1))
        want = desk.rules.next(desk.now)
        desk.rules.end(run, desk.now)
        assert desk.rules.sent(want, desk.now) is False
        assert desk.rules._host(photo()).out == 0 and not desk.rules._host(photo()).wants


class TestAPicturesWait:
    def test_at_most_32_pictures_of_one_person_wait_and_256_in_all(self):
        slow = photo(at_once=1)
        desk = Desk()
        desk.show(slow, person("first"), Tile(18, 0, 0))
        assert len(desk.send()) == 1  # sent, it waits no more
        asks = [desk.show(slow, person("a"), tile) for tile in row(33, y=1)]
        assert [ask.answer for ask in asks] == [None] * 32 + [Why(MANY)]
        for y in range(2, 9):
            asks = [desk.show(slow, person(y), tile) for tile in row(32, y=y)]
            assert not any(ask.answer for ask in asks)
        assert desk.show(slow, person("last"), Tile(18, 0, 99)).answer == Why(MANY)
        desk.back(Tile(18, 0, 0))
        assert desk.send() == [Tile(18, 0, 1)]
        assert desk.show(slow, person("last"), Tile(18, 0, 99)).answer is None

    def test_a_runs_tiles_do_not_count_toward_them(self):
        desk = Desk()
        for y in range(20):
            desk.run(photo(at_once=1), person("a"), row(16, y=y))
        assert desk.show(photo(at_once=1), person("a"), Tile(18, 0, 99)).answer is None

    def test_a_page_that_leaves_is_told_late_and_its_tile_is_finished(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        ask = desk.show(photo(), person("a"), tile)
        desk.send()
        desk.now = 13
        desk.rules.leave(ask, desk.now)
        assert ask.answer == Why(LATE)
        desk.back(tile)
        assert ask.answer == Why(LATE)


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
        few = photo(at_once=3, per_day=100)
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

    def test_a_picture_takes_one_and_gives_it_back_when_no_request_was_sent_for_it(self):
        few = photo(at_once=1, per_day=2)
        sent, waits, third = row(3)
        desk = Desk()
        desk.show(few, person("a"), sent)
        ask = desk.show(few, person("a"), waits)
        assert desk.send() == [sent]
        assert desk.show(few, person("a"), third).answer == Why(DAY, minutes=720, needed=1, left=0, per_day=2)
        desk.rules.leave(ask, desk.now)
        assert desk.show(few, person("a"), third).answer is None

    def test_a_page_pays_nothing_for_a_tile_anothers_request_brings(self):
        few = photo(per_day=10)
        by_a_run, by_a_page = row(2)
        desk = Desk()
        desk.run(few, person("a"), [by_a_run])
        want = desk.rules.next(desk.now)
        desk.show(few, person("b"), by_a_run)  # while the store is looked at
        assert desk.rules.sent(want, desk.now)
        for name in "cb":
            desk.show(few, person(name), by_a_page)
        assert desk.send() == [by_a_page]
        desk.show(few, person("d"), by_a_page)
        left = [desk.whole_day(few, person(name), rules.PICTURES) for name in "bcd"]
        assert left == [10, 9, 10]

    def test_the_day_is_counted_by_service_person_and_use(self):
        few = photo(per_day=2)
        desk = Desk()
        desk.begin(few, person("a"), row(2))
        assert desk.begin(few, person("a"), row(1, y=1)).code == DAY
        assert desk.begin(photo("another", per_day=2), person("a"), row(1, y=1)).code == DAY
        assert desk.show(few, person("a"), Tile(18, 0, 2)).answer is None
        assert not isinstance(desk.begin(few, person("b"), row(1, y=1)), Why)
        assert not isinstance(desk.begin(photo(host="tiles.example.org", per_day=2), person("a"), row(1)), Why)


class TestA404:
    def test_it_is_an_answer_remembered_for_an_hour(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(), person("a"), [tile])
        ask = desk.show(photo(), person("b"), tile)
        desk.send()
        desk.back(tile, NOT_FOUND)
        assert run.came == [(tile, NONE)] and ask.answer == NONE
        desk.now = 3_599
        assert desk.show(photo(), person("b"), tile).answer == NONE
        assert desk.rules.without_a_picture(photo(), row(2), desk.now) == [tile]
        assert desk.send() == []
        desk.now = 3_600
        assert desk.rules.without_a_picture(photo(), row(2), desk.now) == []
        assert desk.show(photo(), person("b"), tile).answer is None
        assert desk.send() == [tile]

    def test_a_run_that_asks_later_is_told_with_no_request(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        later = desk.begin(photo(per_day=10), person("a"), [tile])
        desk.show(photo(per_day=10), person("b"), tile)
        desk.send()
        desk.back(tile, NOT_FOUND)
        desk.rules.ask(later, [tile], desk.now)
        assert later.came == [(tile, NONE)] and desk.send() == []

    def test_the_ones_known_longest_are_forgotten_first(self):
        known = rules._Remembered(60, most=2)
        for tile in row(3):
            known.put(tile, True, 0)
        assert [known.get(tile, 1) for tile in row(3)] == [None, True, True]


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
        assert run.came == [(tile, Why(FAILED, words=answer.words))]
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
        assert run.came == [(tile, HELD)]

    @pytest.mark.parametrize("answer", [FORBIDDEN, refused(408), refused(302), refused(None, "it sent text/xml")])
    def test_anything_else_is_missing_at_once(self, answer):
        tile = Tile(18, 0, 0)
        desk = Desk()
        run = desk.run(photo(), person("a"), row(2))
        desk.send()
        desk.back(tile, answer)
        assert run.came == [(tile, Why(FAILED, words=answer.words))] and run.over is None
        desk.now = 100
        assert desk.send() == []

    @pytest.mark.parametrize("between, seen", [(TILE, HELD), (NOT_FOUND, NONE)])
    def test_five_missing_in_a_row_end_a_run_and_a_tile_or_a_404_starts_anew(self, between, seen):
        desk = Desk()
        run = desk.run(photo(at_once=2), person("a"), row(16))
        for answer in [FORBIDDEN] * 4 + [between] + [FORBIDDEN] * 4:
            (tile,) = desk.send()
            desk.back(tile, answer)
        assert run.over is None and run.came[4] == (Tile(18, 4, 0), seen)
        (tile,) = desk.send()
        desk.back(tile, FORBIDDEN)
        assert run.over == Why(MISSING, words="403 Forbidden")
        assert desk.send() == []


class TestAPicturesFailure:
    def test_a_tile_that_failed_says_so_for_30_s_without_a_request(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        ask = desk.show(photo(), person("a"), tile)
        desk.send()
        desk.back(tile, BROKEN)
        assert ask.answer == Why(FAILED, words="500 Internal Server Error")
        desk.now = 29.5
        assert desk.show(photo(), person("b"), tile).answer == ask.answer
        assert desk.send() == []
        desk.now = 30
        assert desk.show(photo(), person("b"), tile).answer is None
        assert desk.send() == [tile]

    def test_a_runs_own_tries_do_not_look_at_it(self):
        tile = Tile(18, 0, 0)
        desk = Desk()
        desk.run(photo(), person("a"), [tile])
        desk.send()
        desk.back(tile, BROKEN)
        desk.now = 5
        assert desk.show(photo(), person("b"), tile).answer == Why(FAILED, words="500 Internal Server Error")
        assert desk.send() == [tile]
        # Now that it is sent for again, a page waits for it
        assert desk.show(photo(), person("b"), tile).answer is None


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
        desk.send()
        desk.back(Tile(18, 0, 0), answer)
        desk.back(Tile(18, 1, 0))
        assert desk.show(photo(), person("b"), Tile(18, 0, 9)).answer.code == ASKED
        desk.now = seconds - 0.5
        assert desk.send() == []
        desk.now = seconds
        assert len(desk.send()) == 2
        assert all(tile.y == 0 for _, tile, _ in desk.sent[4:])

    def test_a_refusal_that_names_none_starts_none(self):
        desk = Desk()
        desk.run(photo(), person("a"), row(16))
        desk.send()
        desk.back(Tile(18, 0, 0), FORBIDDEN)
        assert desk.send() == [Tile(18, 3, 0)]

    def test_one_that_ends_sooner_does_not_shorten_the_one_that_is_on(self):
        desk = Desk()
        for x in range(3):
            desk.show(photo(), person("a"), Tile(18, x, 0))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, "wait", wait_s=600))
        desk.back(Tile(18, 1, 0), refused(429, "wait a little", wait_s=10))
        assert desk.show(photo(), person("a"), Tile(18, 9, 0)).answer == Why(ASKED, words="wait", minutes=10)
        desk.back(Tile(18, 2, 0), refused(429, "wait longer", wait_s=900))
        assert desk.show(photo(), person("a"), Tile(18, 9, 0)).answer == Why(ASKED, words="wait longer", minutes=15)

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
        assert desk.send() == row(3)

    def test_a_page_that_waits_when_it_starts_is_answered_at_once(self):
        desk = Desk()
        desk.show(photo(at_once=1), person("a"), Tile(18, 0, 0))
        waits = desk.show(photo(at_once=1), person("b"), Tile(18, 1, 0))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, "429 Too Many Requests", wait_s=90))
        assert waits.answer == Why(ASKED, words="429 Too Many Requests", minutes=2)
        assert desk.whole_day(photo(), person("b"), rules.PICTURES) == 20_000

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
        desk = Desk()
        desk.now = 1_000
        for _ in range(8):
            assert desk.fail().code == FAILED
        desk.now = 1_029
        assert desk.fail(takes=0.5).code == FAILED
        assert desk.fail(takes=0.5) == Why(DOWN, words="503 Service Unavailable", minutes=2)
        for desk.now, minutes in ((1_030, 2), (1_091, 1), (1_149.5, 1)):
            assert desk.show(photo(), person("a"), Tile(18, 0, 0)).answer == Why(
                DOWN, words="503 Service Unavailable", minutes=minutes)
            assert desk.send() == []
        desk.now = 1_150
        desk.show(photo(), person("a"), Tile(18, 0, 0))
        assert desk.send() == row(1)

    @pytest.mark.parametrize("answer", [NO_ANSWER, refused(502), refused(503), refused(504)])
    def test_no_answer_and_a_502_503_or_504_count(self, answer):
        desk = Desk()
        for _ in range(4):
            assert desk.fail(answer, takes=10).code == FAILED
        assert desk.fail(answer).code == DOWN

    @pytest.mark.parametrize("answer", [TILE, NOT_FOUND, BROKEN, FORBIDDEN, refused(None, "it sent text/xml")])
    def test_any_other_answer_starts_the_row_anew(self, answer):
        desk = Desk()
        for _ in range(4):
            desk.fail(takes=10)
        desk.fail(answer)
        for _ in range(4):
            assert desk.fail(takes=10).code == FAILED
        assert desk.fail().code == DOWN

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
        assert desk.fail().code == FAILED

    @pytest.mark.parametrize("answer", [BUSY, TILE])
    def test_what_comes_back_during_a_pause_neither_prolongs_nor_undoes_it(self, answer):
        desk = Desk()
        for x in range(2):
            desk.show(photo(), person("a"), Tile(18, x, 0))
        desk.send()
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
        for x in range(2):
            desk.show(photo(), person("a"), Tile(18, x, 0))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, wait_s=10))
        desk.now = 14
        desk.back(Tile(18, 1, 0), NO_ANSWER)
        assert desk.show(photo(), person("a"), Tile(18, 5, 0)).answer is None

    def test_a_run_ends_with_the_minutes_and_what_the_service_said(self):
        desk = Desk()
        load = Load(desk, photo(), person("a"), row(200))
        desk.work(60, load, takes=0.1, answer=lambda tile: BUSY)
        assert load.run.over == Why(DOWN, words="503 Service Unavailable", minutes=2)
        assert 30 <= load.took < 40


class TestInAPause:
    def paused(self, seconds):
        """A service that asked to wait so long, at 0 s."""
        desk = Desk()
        desk.show(photo(), person("m"), Tile(18, 0, 9))
        desk.send()
        desk.back(Tile(18, 0, 9), refused(429, "429 Too Many Requests", wait_s=seconds))
        return desk

    def test_a_page_is_told_at_once_which_it_is_and_the_minutes_left(self):
        desk = self.paused(900)
        for desk.now, minutes in ((0, 15), (59, 15), (61, 14), (899, 1)):
            assert desk.show(photo(), person("a"), Tile(18, 1, 9)).answer == Why(
                ASKED, words="429 Too Many Requests", minutes=minutes)

    def test_a_run_waits_when_less_than_two_minutes_are_left(self):
        desk = self.paused(200)
        desk.now = 81
        run = desk.run(photo(), person("a"), row(16))
        assert desk.send() == []
        desk.now = 200
        assert len(desk.send()) == 3 and run.over is None

    def test_a_run_does_not_start_when_two_minutes_or_more_are(self):
        desk = self.paused(200)
        desk.now = 80
        assert desk.begin(photo(per_day=100), person("a"), row(16)) == Why(
            ASKED, words="429 Too Many Requests", minutes=2)
        assert desk.whole_day(photo(per_day=100), person("a")) == 100

    @pytest.mark.parametrize("seconds, over", [
        (119, None),
        (120, Why(ASKED, words="its own words", minutes=2)),
        (601, Why(ASKED, words="its own words", minutes=11)),
    ])
    def test_a_run_that_was_going_ends_when_the_pause_is_a_long_one(self, seconds, over):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(100))
        desk.send()
        desk.back(Tile(18, 0, 0), refused(429, wait_s=seconds))
        assert run.over == over

    def test_a_run_whose_last_tiles_are_all_on_their_way_does_not_end_unless_one_fails(self):
        desk = Desk()
        runs = [desk.run(photo(at_once=8), person(name), row(1, y=y)) for y, name in enumerate("ab")]
        desk.show(photo(at_once=8), person("m"), Tile(18, 0, 9))
        desk.send()
        desk.back(Tile(18, 0, 9), refused(429, wait_s=600))
        desk.back(Tile(18, 0, 0))
        assert runs[0].came == [(Tile(18, 0, 0), HELD)] and runs[0].over is None
        assert runs[1].over is None
        desk.back(Tile(18, 0, 1), BROKEN)
        assert runs[1].over == Why(ASKED, words="its own words", minutes=10)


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
        desk.show(photo(), person("m"), Tile(18, 0, 0))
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
        assert len(desk.send()) == 3
        desk.now = 40
        desk.rules.heard_from(run, desk.now)
        desk.now = 99.5
        desk.rules.tick(desk.now)
        assert run.over is None
        desk.now = 100
        desk.rules.tick(desk.now)
        assert run.over == Why(LEFT)
        assert desk.whole_day(few, person("a")) == 97

    def test_a_tile_that_cannot_be_written_ends_it_with_the_systems_words(self):
        full = Answer(rules.NOT_KEPT, words="No space left on device")
        desk = Desk()
        run = desk.run(photo(), person("a"), row(50))
        desk.send()
        ask = desk.show(photo(), person("b"), Tile(18, 0, 0))
        desk.back(Tile(18, 0, 0), full)
        assert run.over == Why(DISK, words="No space left on device")
        assert ask.answer == Why(DISK, words="No space left on device")
        assert desk.send() == []

    def test_what_waited_is_dropped_and_what_is_on_its_way_is_finished(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(16))
        assert desk.send() == row(3)
        desk.rules.end(run, desk.now)
        assert run.over == Why(ENDED)
        assert desk.send() == []
        ask = desk.show(photo(), person("b"), Tile(18, 2, 0))
        assert desk.send() == []  # it is on its way
        for tile in row(3):
            desk.back(tile)
        assert ask.answer == HELD and run.came == []

    def test_a_late_call_learns_why_and_an_unknown_run_is_none(self):
        desk = Desk()
        run = desk.run(photo(), person("a"), row(16))
        desk.now = 60
        desk.rules.tick(desk.now)
        assert desk.rules.run(run.id) is run and run.over == Why(LEFT)
        desk.rules.ask(run, row(16), desk.now)
        assert desk.send() == []
        assert desk.rules.run("another") is None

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
            desk.show(many, person("a"), Tile(18, desk.now, 0))
            desk.send()
        desk.show(few, person("b"), Tile(18, 0, 1))
        assert desk.send() == []
        assert desk.rules.look_again(desk.now) == 61  # when one of the three is left
