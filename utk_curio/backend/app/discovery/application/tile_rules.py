"""In what order, and how often, Curio asks a map tile service: the rules, with
no thread, no clock and no network of their own.

One :class:`Rules` stands for all of this Curio's asking, in its home process
(``tile_home.py``). What asks is a run (:class:`Run`), a node's load of many
tiles, which waits for each. Every call is given the time, in seconds that only
go up, and nothing waits here: the home asks what may be sent now
(:meth:`Rules.next`), says what came of it (:meth:`Rules.found`,
:meth:`Rules.back`), and asks when to look again (:meth:`Rules.look_again`).

Everything is counted by host, so two sources of one service share its places,
its minute and its pauses, each held to its own source's numbers
(:class:`Service`). A tile is one want however many runs ask for it, and is sent
for once.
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

#: Of a service's places, the most that visitors' runs hold together.
VISITOR_PLACES = 2

#: The most tiles of one run that wait at once: asked for, with no answer yet.
WAITING_OF_A_RUN = 16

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

#: How long after a request had no answer, a 429 or a 5xx it is sent again: once
#: after each, so three times in all. One that finds the service down is none of
#: the three: it is sent again after the pause.
AGAIN_AFTER_S = (5, 30)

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

#: A run waits out a pause with no more than this left, and ends for a longer
#: one. For a service that is down it waits once in its life, and ends at the
#: next such pause (:meth:`Run.waits_out`).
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

#: How a request ended: a tile that is now kept; a 404, no picture there; no
#: answer; any other answer; a tile that could not be written.
KEPT, NONE, UNANSWERED, REFUSED, NOT_KEPT = "kept", "none", "unanswered", "refused", "not kept"

#: Why a run is over, or does not start (:class:`Why`): the person's day is used
#: up; the service asked for a pause; it is down; the run's requests were out
#: too long; too many of its tiles are missing in a row; a tile could not be
#: written; nobody asked about the run; its caller ended it.
DAY, ASKED, DOWN, SILENT, MISSING, DISK, LEFT, ENDED = (
    "day", "asked", "down", "silent", "missing", "disk", "left", "ended",
)

#: Why the tiles of a run that goes on are held back (:meth:`Rules.held_back`),
#: beside the two pauses, :data:`ASKED` and :data:`DOWN`: the service's minute
#: is full; their requests failed and are sent again a little later.
FULL, AGAIN = "full", "again"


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
    """Why a run is over, does not start, or is held back, in a *code* and
    numbers. *words* are the service's own, or the system's for a tile that
    could not be written; *minutes* until it is worth asking again, rounded up,
    None when no wait helps or none is known. The day's: how many tiles were
    *needed*, how many are *left*, and how many the day has. The minute's: how
    many requests it takes."""

    code: str
    words: str = ""
    minutes: int | None = None
    needed: int | None = None
    left: int | None = None
    per_day: int | None = None
    per_minute: int | None = None


@dataclass(frozen=True)
class Answer:
    """What came of a tile: *how* its request ended, what the store holds of it
    now (*held*), or the *status* and the *words* of what came instead, with
    *wait_s*, how long its ``Retry-After`` asks to wait (:func:`asked_to_wait`),
    None without one."""

    how: str
    held: Any = None
    status: int | None = None
    words: str = ""
    wait_s: float | None = None

    @property
    def is_missing(self) -> bool:
        """Whether a run that gets no other goes on without the tile."""
        return self.how not in (KEPT, NONE)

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

    @property
    def asks_for_a_pause(self) -> bool:
        """Whether the service asks to be left alone for a while."""
        return self.how == REFUSED and (self.status == TOO_MANY or self.wait_s is not None)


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


def _nobody() -> None:
    """Whom to wake while nobody waits."""


class Run:
    """A load of many tiles. *came* is what came of them since the run was last
    asked about, each tile with its :class:`Answer`. *over* is why it ended,
    None before. *wake*, which whoever waits for either sets, is called when
    there is news."""

    def __init__(self, run_id: str, photo, asker: Asker, named: Iterable[Tile], new: Iterable[Tile],
                 now: float) -> None:
        self.id = run_id
        self.photo = photo
        self.asker = asker
        self.wake: Callable[[], None] = _nobody
        #: Every tile it is about, those that were here already too: the store
        #: keeps them while the run is open.
        self.named = frozenset(named)
        #: Its tiles that were not here and are not asked for yet.
        self.new = set(new)
        #: Those asked for with no answer yet, in the order they were.
        self.waiting: dict[Tile, Want] = {}
        self.came: list[tuple[Tile, Answer]] = []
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
        #: The one pause of a service that is down that it waits out, or did.
        self.waited_out: _Pause | None = None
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

    def waits_out(self, pause: _Pause, now: float) -> bool:
        """Whether the run, which needs a request, waits for the pause that is
        on to end. It does unless that is too long; for a service that is down,
        only at the first such pause it meets."""
        if pause.until - now > WAITED_OUT_S + _ROUNDING:
            return False
        if pause.code != DOWN:
            return True
        if self.waited_out is None:
            self.waited_out = pause
        return self.waited_out is pause


#: Where a want stands: it waits for its turn; it has a place, and the store is
#: looked at once more; its request is out.
WAITS, LOOKED_FOR, SENT = "waits", "looked for", "sent"


class Want:
    """One tile that is asked for, by *runs*, each with how many of its tries
    failed. *photo* is one of theirs: what its address is made with."""

    def __init__(self, photo, tile: Tile) -> None:
        self.photo = photo
        self.tile = tile
        self.runs: dict[Run, int] = {}
        self.state = WAITS
        #: The run whose turn it is sent on.
        self.by: Run | None = None
        self.sent_at = 0.0
        #: It is not sent for before then.
        self.not_before = 0.0

    @property
    def key(self) -> tuple[str, Tile]:
        return self.photo.digest, self.tile


@dataclass(frozen=True)
class _Pause:
    """A time a service is not asked: which of the two it is (:data:`ASKED`,
    :data:`DOWN`), the service's words, and its end."""

    code: str
    words: str
    until: float

    def why(self, now: float) -> Why:
        """Why a run that does not wait it out ends, or does not start."""
        return Why(self.code, words=self.words, minutes=_minutes(self.until - now))


class _Host:
    """One service: what waits for it, what is out, and how it does."""

    def __init__(self) -> None:
        self.wants: dict[tuple[str, Tile], Want] = {}
        self.runs: dict[str, Run] = {}
        #: The places taken: in all, by visitors, and those whose tile is still
        #: being looked for in the store.
        self.out = self.out_for_visitors = self.looked_for = 0
        #: When each request of the last minute was sent.
        self.sent: deque[float] = deque()
        self.pause: _Pause | None = None
        #: Whether no answer has come since a pause ended.
        self.after_a_pause = False
        #: The failures in a row, and when the first of them was sent.
        self.failures = 0
        self.failing_since = 0.0
        #: The turn each person was last given.
        self.served: OrderedDict[str, int] = OrderedDict()

    def is_paused(self, now: float) -> bool:
        return self.pause is not None and now < self.pause.until

    def is_down(self, now: float) -> bool:
        return self.is_paused(now) and self.pause.code == DOWN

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

    def has_room(self, run: Run, now: float) -> bool:
        """Whether a request may be sent now for *run*, by the numbers of the
        source it asks."""
        if self.out >= run.photo.service.at_once:
            return False
        if run.asker.visitor and self.out_for_visitors >= VISITOR_PLACES:
            return False
        return self.full_until(run.photo.service, now) is None


class Rules:
    """Who asks for which tiles, and what may be sent now. Not safe between
    threads: its caller holds one lock around each call, and none of them
    waits."""

    def __init__(self) -> None:
        self._hosts: dict[str, _Host] = {}
        self._runs: dict[str, Run] = {}
        self._over: OrderedDict[str, Run] = OrderedDict()
        self._days: dict[tuple[str, int, str], TokenBucket] = {}
        #: The tiles a service has no picture for, each until when it is not
        #: asked for again, the one known longest first.
        self._none: OrderedDict[tuple[str, Tile], float] = OrderedDict()
        #: How many turns were given.
        self._turns = 0

    # -- a run ----------------------------------------------------------------

    def without_a_picture(self, photo, tiles: Iterable[Tile], now: float) -> list[Tile]:
        """Those of *tiles* the service is known to have no picture for."""
        return [tile for tile in tiles if self._has_none((photo.digest, tile), now)]

    def begin(self, run_id: str, photo, asker: Asker, named: Iterable[Tile], new: Iterable[Tile],
              now: float) -> Run | Why:
        """A run about the tiles *named*, of which *new* are to be asked for:
        their whole number is taken from the person's day. Or why it does not
        start: the day has too few left, or the service is paused for longer
        than a run waits."""
        run = Run(run_id, photo, asker, named, new, now)
        host = self._host(photo)
        day = self._day(photo, asker, now)
        wait = day.seconds_until(now, run.taken)
        if wait != 0:
            return Why(
                DAY, minutes=None if wait is None else _minutes(wait), needed=run.taken, left=day.whole(now),
                per_day=photo.service.per_day,
            )
        if host.is_paused(now) and not run.waits_out(host.pause, now):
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
            if self._has_none((run.photo.digest, tile), now):
                self._tell(run, tile, Answer(NONE), now)
                continue
            want = self._want(run.photo, tile)
            want.runs[run] = 0
            run.waiting[tile] = want
            if want.state == SENT:
                run.one_out(now)

    def heard_from(self, run: Run, now: float) -> list[tuple[Tile, Answer]]:
        """What came of a run's tiles since this was last asked."""
        run.asked_at = now
        came, run.came = run.came, []
        return came

    def held_back(self, run: Run, now: float) -> Why | None:
        """Why none of the tiles a run waits for is on its way, while Curio
        holds them back by itself: the service is paused, its minute is full,
        or each is asked for again a little later, since its request failed.
        None while one is on its way, and for a run that waits for nothing, or
        only for its turn."""
        if run.out or not run.waiting:
            return None
        host, service = self._host(run.photo), run.photo.service
        if host.is_paused(now):
            return host.pause.why(now)
        if host.full_until(service, now) is not None:
            return Why(FULL, per_minute=service.per_minute)
        if all(want.not_before > now for want in run.waiting.values()):
            return Why(AGAIN)
        return None

    def end(self, run: Run, now: float) -> None:
        """A run's caller is done with it."""
        self._end(run, Why(ENDED), now)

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
        self._tell_all(want, Answer(KEPT, held=held), now)
        self._drop_if_left(want)

    def sent(self, want: Want, now: float) -> bool:
        """Whether the request for *want* goes out now. Not when the service was
        paused since its place was taken, nor when the run whose turn it was
        has ended."""
        host = self._host(want.photo)
        host.looked_for -= 1
        if host.is_paused(now) or want.by not in want.runs:
            self._leave_the_place(want)
            self._drop_if_left(want)
            return False
        want.state = SENT
        want.sent_at = now
        host.sent.append(now)
        # Only the run whose turn it was pays: the others' tile is brought by
        # this request too.
        want.by.paid.add(want.tile)
        for run in want.runs:
            run.one_out(now)
        return True

    def back(self, want: Want, answer: Answer, now: float) -> None:
        """The request that was sent for *want* ended with *answer*: what that
        says of the service, then what comes of the tile, then which runs the
        pause ends that is on."""
        host = self._leave_the_place(want)
        for run in want.runs:
            run.one_back(now)
        self._judge(host, want, answer, now)
        if not answer.is_missing:
            if answer.how == NONE:
                self._remember_none(want.key, now)
            self._tell_all(want, answer, now)
        elif answer.how == NOT_KEPT:
            for run in list(want.runs):
                self._end(run, Why(DISK, words=answer.words), now)
        elif not (answer.not_there and host.is_down(now)):
            self._try_again(want, answer, now)
        self._drop_if_left(want)
        if host.is_paused(now):
            for run in list(host.runs.values()):
                if run.needs_a_request() and not run.waits_out(host.pause, now):
                    self._end(run, host.pause.why(now), now)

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
            services = {run.photo.service for want in waiting for run in want.runs}
            times += [full for service in services if (full := host.full_until(service, now)) is not None]
        soonest = min(times, default=math.inf)
        return None if soonest == math.inf else soonest

    def names(self, digest: str, tile: Tile) -> bool:
        """Whether an open run is about a tile, which the store then keeps."""
        return any(run.photo.digest == digest and tile in run.named for run in self._runs.values())

    def close(self, now: float) -> None:
        """End every run."""
        for run in list(self._runs.values()):
            self.end(run, now)

    # -- whose turn it is -----------------------------------------------------

    def _turn(self, host: _Host, now: float) -> tuple[Want, Run] | None:
        """The tile that goes next at *host*, and the run whose turn it is: the
        person served longest ago goes first, one never served before all, then
        so among a person's runs, and a run's tiles in order. Of two that are
        even, the run that began first. None when nobody's may be sent."""
        ready = []
        for run in host.runs.values():
            first = next(
                (want for want in run.waiting.values() if want.state == WAITS and now >= want.not_before), None,
            )
            if first is not None:
                ready.append((first, run))
        # The runs are held in the order they began, which a sort keeps among the even
        ready.sort(key=lambda each: (host.served.get(each[1].asker.person, 0), each[1].served))
        return next((each for each in ready if host.has_room(each[1], now)), None)

    def _take_a_place(self, host: _Host, want: Want, run: Run) -> Want:
        person = run.asker.person
        self._turns += 1
        host.served.pop(person, None)
        host.served[person] = run.served = self._turns
        while len(host.served) > TURNS_KEPT:
            host.served.popitem(last=False)
        want.state, want.by = LOOKED_FOR, run
        host.looked_for += 1
        host.out += 1
        host.out_for_visitors += run.asker.visitor
        return want

    def _leave_the_place(self, want: Want) -> _Host:
        host = self._host(want.photo)
        host.out -= 1
        host.out_for_visitors -= want.by.asker.visitor
        want.state = WAITS
        return host

    # -- what an answer means -------------------------------------------------

    def _judge(self, host: _Host, want: Want, answer: Answer, now: float) -> None:
        """What an answer says of the service: it is there, it is down, or it
        asks for a pause. One that comes back during a pause says only the
        last."""
        if not host.is_paused(now):
            if answer.not_there:
                self._count_a_failure(host, want, answer, now)
            else:
                host.failures, host.after_a_pause = 0, False
        if answer.asks_for_a_pause:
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
        host.pause, host.after_a_pause = pause, True

    def _try_again(self, want: Want, answer: Answer, now: float) -> None:
        """A request failed: each run asks again a little later, or misses the
        tile when it is not worth it or was tried often enough."""
        again = []
        for run in list(want.runs):
            want.runs[run] += 1
            tried = want.runs[run]
            if answer.worth_again and tried <= len(AGAIN_AFTER_S):
                again.append(AGAIN_AFTER_S[tried - 1])
            else:
                self._tell(run, want.tile, answer, now)
        want.not_before = now + min(again, default=0)

    # -- telling, and leaving -------------------------------------------------

    def _tell_all(self, want: Want, answer: Answer, now: float) -> None:
        """Say to each run that asked for a tile what came of it."""
        for run in list(want.runs):
            self._tell(run, want.tile, answer, now)

    def _tell(self, run: Run, tile: Tile, answer: Answer, now: float) -> None:
        """Say to a run what came of one of its tiles."""
        want = run.waiting.pop(tile, None)
        if want is not None:
            want.runs.pop(run, None)
        run.came.append((tile, answer))
        if answer.is_missing:
            run.missing_in_a_row += 1
            if run.missing_in_a_row >= MISSING_IN_A_ROW:
                self._end(run, Why(MISSING, words=answer.words), now)
        else:
            run.missing_in_a_row = 0
            run.heard(now)
        run.wake()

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
        """Forget a want no run asks for any more, unless it has a place."""
        if want.state == WAITS and not want.runs:
            self._host(want.photo).wants.pop(want.key, None)

    # -- what is kept by host, by person and by tile --------------------------

    def _host(self, photo) -> _Host:
        name = photo.service.host
        if name not in self._hosts:
            self._hosts[name] = _Host()
        return self._hosts[name]

    def _want(self, photo, tile: Tile) -> Want:
        """The one want of a tile, made when nobody asks for it yet."""
        return self._host(photo).wants.setdefault((photo.digest, tile), Want(photo, tile))

    def _day(self, photo, asker: Asker, now: float) -> TokenBucket:
        """What is left of a person's day at a service, for that source's
        number."""
        service = photo.service
        key = (service.host, service.per_day, asker.person)
        if key not in self._days:
            if len(self._days) >= DAYS_KEPT:
                self._days = {
                    each: day for each, day in self._days.items() if day.refill(now) < day.capacity
                }
            self._days[key] = TokenBucket(service.per_day, service.per_day / DAY_S, now)
        return self._days[key]

    def _has_none(self, key: tuple[str, Tile], now: float) -> bool:
        """Whether the service is known to have no picture for a tile."""
        return now < self._none.get(key, now)

    def _remember_none(self, key: tuple[str, Tile], now: float) -> None:
        self._none.pop(key, None)
        self._none[key] = now + NONE_FOR_S
        while len(self._none) > NONES_KEPT:
            self._none.popitem(last=False)
