"""In what order, and how often, Curio asks a map tile service: the rules, with
no thread, no clock and no network of their own.

One :class:`Rules` stands for all of this Curio's asking, in its home process
(``tile_home.py``). Two kinds of work ask it for tiles. A run (:class:`Run`) is
a node's load of many tiles, which waits for each. A picture
(:class:`PictureAsk`) is one tile a page shows, for someone who waits to see it.
Every call is given the time, in seconds that only go up, and nothing waits
here: the home asks what may be sent now (:meth:`Rules.next`), says what came of
it (:meth:`Rules.found`, :meth:`Rules.back`), and asks when to look again
(:meth:`Rules.look_again`).

Everything is counted by host, so two sources of one service share its places,
its minute and its pauses, each held to its own source's numbers
(:class:`Service`). A tile is one want however many ask for it, and is sent for
once.
"""

from __future__ import annotations

import math
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Iterable

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.common.token_bucket import TokenBucket
from utk_curio.common.tile_grid import Tile

# -- how much is asked at once ------------------------------------------------

#: The time a source's ``tilesPerMinute`` is counted over: any so many seconds.
MINUTE_S = 60

#: Of a service's places, those runs leave to pictures, though a run always has
#: one.
PLACES_LEFT_TO_PICTURES = 1

#: The most places visitors' requests hold together.
VISITOR_PLACES = 2

#: How many pictures in a row go before a run's tile that waits.
PICTURES_IN_A_ROW = 3

# -- how much may wait --------------------------------------------------------

#: The most tiles of one run that wait at once: asked for, with no answer yet.
WAITING_OF_A_RUN = 16

#: The most pictures of one person, and of everyone, that wait to be sent for.
WAITING_OF_A_PERSON = 32
WAITING_OF_ALL_PICTURES = 256

# -- the day ------------------------------------------------------------------

#: The time a source's ``tilesPerDay`` comes back over.
DAY_S = 86_400

#: How many people's days are kept before those that are whole again are let go.
DAYS_KEPT = 10_000

# -- what failed --------------------------------------------------------------

#: How long a tile the service has no picture for is not asked for again, and
#: how many of them are remembered.
NONE_FOR_S = 60 * 60
NONES_KEPT = 50_000

#: How long after a run's request had no answer, a 429 or a 5xx it is sent
#: again: once after each, so three times in all.
AGAIN_AFTER_S = (5, 30)

#: How long a page is told that a tile failed before it is asked for again, and
#: how many failures are remembered.
FAILED_FOR_S = 30
FAILURES_KEPT = 10_000

#: How many tiles in a row a run misses, with none that comes between, before
#: it ends.
MISSING_IN_A_ROW = 5

# -- pauses -------------------------------------------------------------------

#: The status that says too many requests, and those of a service that is not
#: there behind its door.
TOO_MANY = 429
NOT_THERE = (502, 503, 504)

#: How long a service that asks for a pause gets when it names no time, and the
#: most it gets.
ASKED_FOR_S = 30
ASKED_AT_MOST_S = 15 * 60

#: A service is down when so many requests in a row fail, over so many seconds
#: from the first one's sending to the last one's end.
DOWN_REQUESTS = 5
DOWN_OVER_S = 30

#: How long a service that is down is not asked.
DOWN_FOR_S = 2 * 60

#: A run waits out a pause with less than this left, and ends for a longer one.
WAITED_OUT_S = 2 * 60

# -- a run's end --------------------------------------------------------------

#: How long a run's requests may be out, in all, since anything last came.
SILENT_S = 2 * 60

#: How long nobody may ask about a run before it is taken for left behind.
LEFT_BEHIND_S = 60

#: How many runs that are over are remembered, for a late call to learn why.
OVER_KEPT = 1_000

#: How many people a service's turns are remembered for.
TURNS_KEPT = 10_000

#: How far two sums of the same seconds may differ.
_ROUNDING = 1e-6

# -- the words of an answer ---------------------------------------------------

#: The two kinds of work that ask.
RUNS, PICTURES = "runs", "pictures"

#: How a request ended: a tile that is now kept; a 404, no picture there; no
#: answer; any other answer; a tile that could not be written.
KEPT, NONE, UNANSWERED, REFUSED, NOT_KEPT = "kept", "none", "unanswered", "refused", "not kept"

#: Why a run is over, or a page gets no picture now (:class:`Why`): the person's
#: day is used up; the service asked for a pause; it is down; the run's requests
#: were out too long; too many of its tiles are missing in a row; a tile could
#: not be written; nobody asked about the run; its caller ended it; the tile
#: failed; too many pictures wait; the tile did not come in time.
DAY, ASKED, DOWN, SILENT, MISSING, DISK, LEFT, ENDED, FAILED, MANY, LATE = (
    "day", "asked", "down", "silent", "missing", "disk", "left", "ended", "failed", "many", "late",
)


@dataclass(frozen=True)
class Service:
    """The service a photo's tiles are asked of, as the photo's source has it:
    its *host*, and how many requests it takes at once, in a minute, and in a
    day for one person."""

    host: str
    at_once: int
    per_minute: int
    per_day: int


@dataclass(frozen=True)
class Why:
    """Why a run is over, or a tile is not to be had now, in a *code* and
    numbers. *words* are the service's own, or the system's for a tile that
    could not be written; *minutes* until it is worth asking again, rounded up,
    None when no wait helps or none is known. The day's: how many tiles were
    *needed*, how many are *left*, and how many the day has."""

    code: str
    words: str = ""
    minutes: int | None = None
    needed: int | None = None
    left: int | None = None
    per_day: int | None = None


@dataclass(frozen=True)
class Answer:
    """What came of a request: *how* it ended, the tile that is *held* now, or
    the *status* and the *words* of what came instead, with *wait_s*, how long
    its ``Retry-After`` asks to wait (:func:`asked_to_wait`), None without one."""

    how: str
    held: Any = None
    status: int | None = None
    words: str = ""
    wait_s: float | None = None

    @property
    def worth_again(self) -> bool:
        """Whether a run asks again: another time it may well come."""
        return self.how == UNANSWERED or (
            self.how == REFUSED and self.status is not None and (self.status == TOO_MANY or self.status >= 500)
        )

    @property
    def not_there(self) -> bool:
        """Whether it counts toward a service that is down."""
        return self.how == UNANSWERED or (self.how == REFUSED and self.status in NOT_THERE)


def asked_to_wait(said: str, wall: float) -> float:
    """How long a ``Retry-After`` asks to wait, in seconds: the seconds it
    says, or those from *wall*, the time of day, to the date it says, at most
    :data:`ASKED_AT_MOST_S`. One that names no time to come asks for
    :data:`ASKED_FOR_S`."""
    try:
        seconds = float(said)
    except ValueError:
        try:
            date = parsedate_to_datetime(said)
            seconds = (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp() - wall
        except (ValueError, TypeError, IndexError, OverflowError):
            seconds = 0.0
    return min(seconds, ASKED_AT_MOST_S) if seconds > 0 else ASKED_FOR_S


def _minutes(seconds: float) -> int:
    """*seconds* as the whole minutes a person is told to wait: enough, and at
    least one."""
    return max(1, math.ceil(seconds / 60 - _ROUNDING))


class _Remembered:
    """What is known of a tile, for so many seconds, and of at most so many
    tiles: the ones known longest are forgotten first."""

    def __init__(self, seconds: float, most: int) -> None:
        self.seconds = seconds
        self.most = most
        self._kept: OrderedDict = OrderedDict()

    def put(self, key, value, now: float) -> None:
        self._kept.pop(key, None)
        self._kept[key] = (now + self.seconds, value)
        while len(self._kept) > self.most:
            self._kept.popitem(last=False)

    def get(self, key, now: float):
        until, value = self._kept.get(key, (now, None))
        if now >= until:
            self._kept.pop(key, None)
            return None
        return value


def _nobody() -> None:
    """Whom to wake while nobody waits."""


class PictureAsk:
    """A page's ask for the picture of one tile. *answer* is what the store
    holds of the tile, :data:`NONE` or a :class:`Why`; None while it waits, and
    *wake* is called when it is there."""

    def __init__(self, photo, asker: Asker, order: int, wake: Callable[[], None]) -> None:
        self.photo = photo
        self.asker = asker
        self.order = order
        self.wake = wake
        self.answer: Any = None
        self.want: Want | None = None
        #: The day its tile was taken from, until a request is sent for it.
        self.day: TokenBucket | None = None


class Run:
    """A load of many tiles. *came* is what came of them since the run was last
    asked about, each tile with what the store holds of it, :data:`NONE` or, for
    one that is missing, a :class:`Why`. *over* is why it ended, None before.
    *wake*, which whoever waits for either sets, is called when there is news."""

    def __init__(self, run_id: str, photo, asker: Asker, named: Iterable[Tile], new: Iterable[Tile],
                 order: int, now: float) -> None:
        self.id = run_id
        self.photo = photo
        self.asker = asker
        self.order = order
        self.wake: Callable[[], None] = _nobody
        #: Every tile it is about, those that were here already too: the store
        #: keeps them while the run is open.
        self.named = frozenset(named)
        #: Its tiles that were not here and are not asked for yet.
        self.new = set(new)
        #: Those asked for with no answer yet, in the order they were.
        self.waiting: dict[Tile, Want] = {}
        self.came: list[tuple[Tile, Any]] = []
        self.over: Why | None = None
        self.asked_at = now
        #: The day its new tiles were taken from, how many, and those a request
        #: was sent for on its behalf.
        self.day: TokenBucket | None = None
        self.taken = len(self.new)
        self.paid: set[Tile] = set()
        #: The turn it was last given.
        self.served = 0
        self.missing_in_a_row = 0
        #: Its requests that are out, since when, and for how long they were out
        #: before that since anything last came.
        self.out = 0
        self._out_since = now
        self._out_before = 0.0

    def one_out(self, now: float) -> None:
        """One more of its tiles is on its way."""
        if not self.out:
            self._out_since = now
        self.out += 1

    def one_back(self, now: float) -> None:
        """One of its tiles is no longer on its way."""
        self.out -= 1
        if not self.out:
            self._out_before += now - self._out_since

    def heard(self, now: float) -> None:
        """A tile came, or a 404: the count of the time out starts anew."""
        self._out_since, self._out_before = now, 0.0

    def silent_at(self) -> float | None:
        """When its requests will have been out for :data:`SILENT_S`; None while
        none is."""
        return self._out_since + (SILENT_S - self._out_before) if self.out else None

    def needs_a_request(self) -> bool:
        """Whether a tile of it is still to be sent for."""
        return bool(self.new) or any(want.state != SENT for want in self.waiting.values())


#: Where a want stands: it waits for its turn; it has a place, and the store is
#: looked at once more; its request is out.
WAITS, LOOKED_FOR, SENT = "waits", "looked for", "sent"


class Want:
    """One tile that is asked for, by *runs*, each with how often a request for
    it failed, and for *pictures*. *photo* is one of its askers': what its
    address is made with."""

    def __init__(self, photo, tile: Tile) -> None:
        self.photo = photo
        self.tile = tile
        self.runs: dict[Run, int] = {}
        self.pictures: list[PictureAsk] = []
        self.state = WAITS
        #: The kind of work whose turn it is sent on, and the run or the picture.
        self.use = ""
        self.by: Any = None
        self.sent_at = 0.0
        #: No run sends for it before then.
        self.not_before = 0.0

    @property
    def key(self) -> tuple[str, Tile]:
        return self.photo.digest, self.tile

    @property
    def is_asked_for(self) -> bool:
        return bool(self.runs or self.pictures)


@dataclass(frozen=True)
class _Pause:
    """A time a service is not asked: which of the two it is (:data:`ASKED`,
    :data:`DOWN`), the service's words, and its end."""

    code: str
    words: str
    until: float

    def why(self, now: float) -> Why:
        return Why(self.code, words=self.words, minutes=_minutes(self.until - now))

    def is_too_long(self, now: float) -> bool:
        """Whether a run ends rather than wait it out."""
        return self.until - now >= WAITED_OUT_S - _ROUNDING


class _Host:
    """One service: what waits for it, what is out, and how it does."""

    def __init__(self) -> None:
        self.wants: dict[tuple[str, Tile], Want] = {}
        self.runs: dict[str, Run] = {}
        #: The places taken: in all, by runs, by visitors, and those whose tile
        #: is still being looked for in the store.
        self.out = self.out_for_runs = self.out_for_visitors = self.looked_for = 0
        #: When each request of the last minute was sent.
        self.sent: deque[float] = deque()
        self.pause: _Pause | None = None
        #: Whether no answer has come since a pause ended.
        self.after_a_pause = False
        #: The failures in a row, and when the first of them was sent.
        self.failures = 0
        self.failing_since = 0.0
        self.pictures_in_a_row = 0
        #: The turn each person was last given, by kind of work.
        self.served: OrderedDict[tuple[str, str], int] = OrderedDict()

    def is_paused(self, now: float) -> bool:
        return self.pause is not None and now < self.pause.until

    def full_until(self, service: Service, now: float) -> float | None:
        """Until when the minute has no room for one more request, by a
        source's own number: None when it has, and a time past the end of time
        when only a look that ends can make some."""
        while self.sent and now >= self.sent[0] + MINUTE_S:
            self.sent.popleft()
        over = len(self.sent) + self.looked_for - service.per_minute
        if over < 0:
            return None
        return self.sent[over] + MINUTE_S if over < len(self.sent) else math.inf

    def has_room(self, service: Service, asker: Asker, use: str, now: float) -> bool:
        """Whether a request may be sent now for *asker*'s work, of the kind
        *use*, by the numbers of the source it asks."""
        if self.out >= service.at_once:
            return False
        if use == RUNS and self.out_for_runs >= max(1, service.at_once - PLACES_LEFT_TO_PICTURES):
            return False
        if asker.visitor and self.out_for_visitors >= VISITOR_PLACES:
            return False
        return self.full_until(service, now) is None


class Rules:
    """Who asks for which tiles, and what may be sent now. Not safe between
    threads: its caller holds one lock around each call, and none of them
    waits."""

    def __init__(self) -> None:
        self._hosts: dict[str, _Host] = {}
        self._runs: dict[str, Run] = {}
        self._over: OrderedDict[str, Run] = OrderedDict()
        self._days: dict[tuple[str, int, str, str], TokenBucket] = {}
        self._none = _Remembered(NONE_FOR_S, NONES_KEPT)
        self._failed = _Remembered(FAILED_FOR_S, FAILURES_KEPT)
        self._count = 0

    # -- a run ----------------------------------------------------------------

    def without_a_picture(self, photo, tiles: Iterable[Tile], now: float) -> list[Tile]:
        """Those of *tiles* the service is known to have no picture for."""
        return [tile for tile in tiles if self._none.get((photo.digest, tile), now)]

    def begin(self, run_id: str, photo, asker: Asker, named: Iterable[Tile], new: Iterable[Tile],
              now: float) -> Run | Why:
        """A run about the tiles *named*, of which *new* are to be asked for:
        their whole number is taken from the person's day. Or why it does not
        start: the day has too few left, or the service is paused for longer
        than a run waits."""
        run = Run(run_id, photo, asker, named, new, self._next_count(), now)
        host = self._host(photo)
        day = self._day(photo, asker, RUNS, now)
        wait = day.seconds_until(now, run.taken)
        if wait != 0:
            return self._day_is_used_up(photo, day, run.taken, wait, now)
        if host.is_paused(now) and host.pause.is_too_long(now):
            return host.pause.why(now)
        day.take(now, run.taken)
        run.day = day
        self._runs[run.id] = host.runs[run.id] = run
        return run

    def run(self, run_id: str) -> Run | None:
        """The run of that id, over or not; None for one nothing is known of."""
        return self._runs.get(run_id) or self._over.get(run_id)

    def ask(self, run: Run, tiles: Iterable[Tile], now: float) -> None:
        """Ask for a few more of a run's tiles. ``ValueError``, with nothing
        asked, for more than may wait at once or a tile that was not to be asked
        for, or was already. A run that is over asks for nothing."""
        run.asked_at = now
        if run.over is not None:
            return
        tiles = list(tiles)
        if len(run.waiting) + len(tiles) > WAITING_OF_A_RUN:
            raise ValueError(f"a run has at most {WAITING_OF_A_RUN} tiles waiting at once")
        if len(set(tiles)) != len(tiles) or not run.new.issuperset(tiles):
            raise ValueError("a run asks once for each of the tiles it began with that were not here")
        for tile in tiles:
            run.new.discard(tile)
            if self._none.get((run.photo.digest, tile), now):
                self._tell_run(run, tile, NONE, now)
                continue
            want = self._want(run.photo, tile)
            want.runs[run] = 0
            run.waiting[tile] = want
            if want.state == SENT:
                run.one_out(now)

    def heard_from(self, run: Run, now: float) -> list[tuple[Tile, Any]]:
        """What came of a run's tiles since this was last asked."""
        run.asked_at = now
        came, run.came = run.came, []
        return came

    def end(self, run: Run, now: float) -> None:
        """A run's caller is done with it."""
        self._end(run, Why(ENDED), now)

    # -- a picture ------------------------------------------------------------

    def show(self, photo, asker: Asker, tile: Tile, now: float, wake: Callable[[], None] = _nobody) -> PictureAsk:
        """A page's ask for the picture of a tile that is not here. Its answer
        is there at once when nothing is sent for it."""
        ask = PictureAsk(photo, asker, self._next_count(), wake)
        key = (photo.digest, tile)
        host = self._host(photo)
        want = host.wants.get(key)
        if self._none.get(key, now):
            ask.answer = NONE
        elif want is not None and want.state == SENT:
            self._join(ask, want)
        elif host.is_paused(now):
            ask.answer = host.pause.why(now)
        elif (failed := self._failed.get(key, now)) is not None:
            ask.answer = failed
        elif self._too_many_wait(asker.person):
            ask.answer = Why(MANY)
        else:
            day = self._day(photo, asker, PICTURES, now)
            if day.take(now):
                ask.day = day
                self._join(ask, self._want(photo, tile))
            else:
                ask.answer = self._day_is_used_up(photo, day, 1, day.seconds_until(now, 1), now)
        return ask

    def leave(self, ask: PictureAsk, now: float) -> None:
        """A page waited long enough: the tile is kept if it comes later."""
        if ask.answer is None:
            self._tell_picture(ask, Why(LATE), now)
            self._drop_if_left(ask.want)

    # -- what is sent ---------------------------------------------------------

    def next(self, now: float) -> Want | None:
        """The next tile to send for, with a place taken for it, or None when
        nothing may be sent now. Its caller looks in the store once more, then
        says :meth:`found` or asks :meth:`sent`."""
        for host in self._hosts.values():
            if host.is_paused(now):
                continue
            turn = self._turn(host, now)
            if turn is not None:
                return self._take_a_place(host, *turn)
        return None

    def found(self, want: Want, held: Any, now: float) -> None:
        """The tile a place was taken for is here already: nothing is sent, and
        no day pays for it."""
        host = self._leave_the_place(want)
        host.looked_for -= 1
        self._deliver(host, want, held, now)

    def sent(self, want: Want, now: float) -> bool:
        """Whether the request for *want* goes out now. Not when the service was
        paused since its place was taken, nor when the one whose turn it was
        has left."""
        host = self._host(want.photo)
        host.looked_for -= 1
        by = want.by
        still_asked = by in want.runs if want.use == RUNS else by in want.pictures
        if host.is_paused(now) or not still_asked:
            self._leave_the_place(want)
            want.state = WAITS
            self._drop_if_left(want)
            return False
        want.state = SENT
        want.sent_at = now
        host.sent.append(now)
        if want.use == RUNS:
            by.paid.add(want.tile)
        for ask in want.pictures:
            # Only the one whose turn it was pays: the others' tile is brought
            # by this request too.
            if ask is not by:
                self._give_back(ask, now)
            ask.day = None
        for run in want.runs:
            run.one_out(now)
        return True

    def back(self, want: Want, answer: Answer, now: float) -> None:
        """The request that was sent for *want* ended with *answer*."""
        host = self._leave_the_place(want)
        want.state = WAITS
        for run in want.runs:
            run.one_back(now)
        if answer.how == KEPT:
            self._judge(host, want, answer, now)
            self._deliver(host, want, answer.held, now)
        elif answer.how == NONE:
            self._none.put(want.key, True, now)
            self._judge(host, want, answer, now)
            self._deliver(host, want, NONE, now)
        else:
            why = Why(DISK if answer.how == NOT_KEPT else FAILED, words=answer.words)
            self._failed.put(want.key, why, now)
            if answer.how == NOT_KEPT:
                for run in list(want.runs):
                    self._end(run, why, now)
            else:
                self._try_again(host, want, answer, why, now)
            self._judge(host, want, answer, now)
            for ask in list(want.pictures):
                self._tell_picture(ask, host.pause.why(now) if host.is_paused(now) else why, now)
        self._drop_if_left(want)

    # -- time that passes -----------------------------------------------------

    def tick(self, now: float) -> None:
        """End the runs whose time is up: nobody asks about them, or nothing
        came for too long while their requests were out."""
        for run in list(self._runs.values()):
            silent_at = run.silent_at()
            if now >= run.asked_at + LEFT_BEHIND_S:
                self._end(run, Why(LEFT), now)
            elif silent_at is not None and now >= silent_at:
                self._end(run, Why(SILENT), now)

    def look_again(self, now: float) -> float | None:
        """When time alone may next change what :meth:`next` or :meth:`tick`
        does, if nothing else happens before. None when it will not."""
        times = [run.asked_at + LEFT_BEHIND_S for run in self._runs.values()]
        times += [silent for run in self._runs.values() if (silent := run.silent_at()) is not None]
        for host in self._hosts.values():
            waiting = [want for want in host.wants.values() if want.state == WAITS]
            if waiting and host.is_paused(now):
                times.append(host.pause.until)
                continue
            times += [want.not_before for want in waiting if want.not_before > now]
            services = {asker.photo.service for want in waiting for asker in (*want.runs, *want.pictures)}
            times += [full for service in services if (full := host.full_until(service, now)) is not None]
        soonest = min(times, default=math.inf)
        return None if soonest == math.inf else soonest

    def names(self, digest: str, tile: Tile) -> bool:
        """Whether an open run is about a tile, which the store then keeps."""
        return any(run.photo.digest == digest and tile in run.named for run in self._runs.values())

    def close(self, now: float) -> None:
        """End every run and answer every page that waits for a picture."""
        for run in list(self._runs.values()):
            self._end(run, Why(ENDED), now)
        for host in self._hosts.values():
            for want in list(host.wants.values()):
                for ask in list(want.pictures):
                    self._tell_picture(ask, Why(LATE), now)

    # -- whose turn it is -----------------------------------------------------

    def _turn(self, host: _Host, now: float) -> tuple[Want, str, Any, bool] | None:
        """Whose tile goes next at *host*: the want, the kind of work and the
        run or the picture it goes for, and whether a run's tile waits. None
        when nobody's may."""
        runs = []
        for run in host.runs.values():
            ready = next(
                (want for want in run.waiting.values() if want.state == WAITS and now >= want.not_before), None,
            )
            if ready is not None:
                runs.append((run, ready))
        runs.sort(key=lambda each: (self._served(host, RUNS, each[0]), each[0].served, each[0].order))
        pictures = [(ask, want) for want in host.wants.values() if want.state == WAITS for ask in want.pictures]
        pictures.sort(key=lambda each: (self._served(host, PICTURES, each[0]), each[0].order))
        kinds = [(PICTURES, pictures), (RUNS, runs)]
        if host.pictures_in_a_row >= PICTURES_IN_A_ROW:
            kinds.reverse()
        for use, waiting in kinds:
            for by, want in waiting:
                if host.has_room(by.photo.service, by.asker, use, now):
                    return want, use, by, bool(runs)
        return None

    @staticmethod
    def _served(host: _Host, use: str, by) -> int:
        """The turn a person was last given for that kind of work: 0 for one
        never served."""
        return host.served.get((use, by.asker.person), 0)

    def _take_a_place(self, host: _Host, want: Want, use: str, by, a_run_waits: bool) -> Want:
        turn = self._next_count()
        person = (use, by.asker.person)
        host.served.pop(person, None)
        host.served[person] = turn
        while len(host.served) > TURNS_KEPT:
            host.served.popitem(last=False)
        if use == RUNS:
            by.served = turn
            host.pictures_in_a_row = 0
        else:
            host.pictures_in_a_row = host.pictures_in_a_row + 1 if a_run_waits else 0
        want.state, want.use, want.by = LOOKED_FOR, use, by
        host.looked_for += 1
        host.out += 1
        host.out_for_runs += use == RUNS
        host.out_for_visitors += by.asker.visitor
        return want

    def _leave_the_place(self, want: Want) -> _Host:
        host = self._host(want.photo)
        host.out -= 1
        host.out_for_runs -= want.use == RUNS
        host.out_for_visitors -= want.by.asker.visitor
        return host

    # -- what an answer means -------------------------------------------------

    def _deliver(self, host: _Host, want: Want, answer: Any, now: float) -> None:
        """Hand a tile, or that there is no picture, to all who asked for it."""
        for run in list(want.runs):
            self._tell_run(run, want.tile, answer, now)
        for ask in list(want.pictures):
            self._tell_picture(ask, answer, now)
        host.wants.pop(want.key, None)

    def _try_again(self, host: _Host, want: Want, answer: Answer, why: Why, now: float) -> None:
        """A request failed: each run asks again a little later, or misses the
        tile when it is not worth it or was tried often enough."""
        again = []
        for run in list(want.runs):
            want.runs[run] += 1
            tried = want.runs[run]
            if answer.worth_again and tried <= len(AGAIN_AFTER_S):
                again.append(AGAIN_AFTER_S[tried - 1])
            else:
                self._tell_run(run, want.tile, why, now)
        want.not_before = now + min(again, default=0)
        if host.is_paused(now) and host.pause.is_too_long(now):
            for run in list(want.runs):
                self._end(run, host.pause.why(now), now)

    def _judge(self, host: _Host, want: Want, answer: Answer, now: float) -> None:
        """What an answer says of the service: it asks for a pause, it is down,
        or it is there."""
        if answer.not_there:
            self._count_a_failure(host, want, answer, now)
        else:
            host.failures = 0
            if not host.is_paused(now):
                host.after_a_pause = False
        if answer.how == REFUSED and (answer.status == TOO_MANY or answer.wait_s is not None):
            wait = ASKED_FOR_S if answer.wait_s is None else answer.wait_s
            self._pause(host, _Pause(ASKED, answer.words, now + wait), now)

    def _count_a_failure(self, host: _Host, want: Want, answer: Answer, now: float) -> None:
        """One more failure in a row. The service is down when they are enough,
        or when the first request sent after a pause fails so too."""
        host.failing_since = min(host.failing_since, want.sent_at) if host.failures else want.sent_at
        host.failures += 1
        enough = host.failures >= DOWN_REQUESTS and now - host.failing_since >= DOWN_OVER_S
        if enough or (host.after_a_pause and want.sent_at >= host.pause.until):
            self._pause(host, _Pause(DOWN, answer.words, now + DOWN_FOR_S), now)

    def _pause(self, host: _Host, pause: _Pause, now: float) -> None:
        """Ask *host* nothing until the pause ends. One that ends sooner than
        the one that is on changes nothing."""
        if host.is_paused(now) and host.pause.until >= pause.until:
            return
        host.pause = pause
        host.after_a_pause = True
        host.failures = 0
        for want in list(host.wants.values()):
            if want.state != SENT:
                for ask in list(want.pictures):
                    self._tell_picture(ask, pause.why(now), now)
                self._drop_if_left(want)
        if pause.is_too_long(now):
            for run in list(host.runs.values()):
                if run.needs_a_request():
                    self._end(run, pause.why(now), now)

    # -- telling, and leaving -------------------------------------------------

    def _tell_run(self, run: Run, tile: Tile, answer: Any, now: float) -> None:
        want = run.waiting.pop(tile, None)
        if want is not None:
            want.runs.pop(run, None)
        run.came.append((tile, answer))
        if isinstance(answer, Why):
            run.missing_in_a_row += 1
            if run.missing_in_a_row >= MISSING_IN_A_ROW:
                self._end(run, Why(MISSING, words=answer.words), now)
        else:
            run.missing_in_a_row = 0
            run.heard(now)
        run.wake()

    def _tell_picture(self, ask: PictureAsk, answer: Any, now: float) -> None:
        """Answer a page's ask. The day gets its tile back when no request was
        sent for it."""
        self._give_back(ask, now)
        ask.want.pictures.remove(ask)
        ask.answer = answer
        ask.wake()

    @staticmethod
    def _give_back(ask: PictureAsk, now: float) -> None:
        if ask.day is not None:
            ask.day.give_back(now)
            ask.day = None

    def _end(self, run: Run, why: Why, now: float) -> None:
        """End a run: what it had waiting is dropped, and its day gets back the
        tiles no request was sent for on its behalf."""
        if run.over is not None:
            return
        run.over = why
        for want in run.waiting.values():
            want.runs.pop(run, None)
            self._drop_if_left(want)
        run.day.give_back(now, run.taken - len(run.paid))
        run.waiting, run.new, run.paid, run.named = {}, set(), set(), frozenset()
        run.out = 0
        del self._runs[run.id], self._host(run.photo).runs[run.id]
        self._over[run.id] = run
        while len(self._over) > OVER_KEPT:
            self._over.popitem(last=False)
        run.wake()

    def _drop_if_left(self, want: Want) -> None:
        """Forget a want nobody asks for any more, unless it has a place."""
        if want.state == WAITS and not want.is_asked_for:
            self._host(want.photo).wants.pop(want.key, None)

    # -- what is kept by host and by person -----------------------------------

    def _host(self, photo) -> _Host:
        name = photo.service.host
        if name not in self._hosts:
            self._hosts[name] = _Host()
        return self._hosts[name]

    def _want(self, photo, tile: Tile) -> Want:
        """The one want of a tile, made when nobody asks for it yet."""
        return self._host(photo).wants.setdefault((photo.digest, tile), Want(photo, tile))

    @staticmethod
    def _join(ask: PictureAsk, want: Want) -> None:
        ask.want = want
        want.pictures.append(ask)

    def _too_many_wait(self, person: str) -> bool:
        """Whether one more picture for *person* would be more than may wait to
        be sent for."""
        waiting = [
            ask.asker.person for host in self._hosts.values() for want in host.wants.values()
            if want.state != SENT for ask in want.pictures
        ]
        return len(waiting) >= WAITING_OF_ALL_PICTURES or waiting.count(person) >= WAITING_OF_A_PERSON

    def _day(self, photo, asker: Asker, use: str, now: float) -> TokenBucket:
        """What is left of a person's day at a service, for that kind of work
        and that source's number."""
        service = photo.service
        key = (service.host, service.per_day, asker.person, use)
        if key not in self._days:
            if len(self._days) >= DAYS_KEPT:
                self._days = {
                    each: day for each, day in self._days.items() if day.refill(now) < day.capacity
                }
            self._days[key] = TokenBucket(service.per_day, service.per_day / DAY_S, now)
        return self._days[key]

    @staticmethod
    def _day_is_used_up(photo, day: TokenBucket, needed: int, wait: float | None, now: float) -> Why:
        return Why(
            DAY, minutes=None if wait is None else _minutes(wait), needed=needed, left=day.whole(now),
            per_day=photo.service.per_day,
        )

    def _next_count(self) -> int:
        self._count += 1
        return self._count
