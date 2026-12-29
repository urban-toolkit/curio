"""What a check of an outside service found, in codes: the state the
monitor's status row shows, and why.

A check says its outcome in these codes alone, never in an exception's text,
which can carry an endpoint's address or a key: a state (:data:`ONLINE`,
:data:`OFFLINE` or :data:`QUERY_ISSUE`) and, for one that is not online, a
reason. ``/api/monitor`` hands them on as they are, and the page says them in
words (``pages/monitor/statusWords.ts``), so a word changes there alone.

The monitor checks Curio's own services (``monitor/checks.py``), and each
Discovery source's provider checks its own site
(``discovery/application/source_checks.py``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

#: Who Curio is to a site a check asks, as a site's usage policy asks of a
#: client.
USER_AGENT = "Curio (https://curio.urbantk.org) monitor"

#: The longest a check's requests take, with their redirects and the reads of
#: their answers, from when they may go: Nominatim's once its one-per-second
#: slot comes, and a Discovery item's for each of its sources in turn. A
#: check of an LLM endpoint or a model gives it to each wait of its SDK
#: instead, and reads timed out when not done in 20 seconds, this and a
#: grace together (``monitor/checks.py``).
CHECK_SECONDS = 15

#: The site answered as the check expects.
ONLINE = "online"
#: The site gave no answer the check could use: none, none in time, or an
#: HTTP error.
OFFLINE = "offline"
#: The site answered with a 2xx, but Curio cannot read the answer, or the
#: answer holds no entry where the check asks for one.
QUERY_ISSUE = "query_issue"

STATES = (ONLINE, OFFLINE, QUERY_ISSUE)

#: Offline: the site could not be reached.
NO_ANSWER = "no_answer"
#: Offline: no answer came in time: within :data:`CHECK_SECONDS`, or, for an
#: LLM endpoint or a model, before a wait of its SDK ran that long or before
#: its check's grace ran out, or its check of an earlier round still runs.
TIMED_OUT = "timed_out"
#: Offline: the site answered with an HTTP status that is no answer
#: (:attr:`Outcome.http_status`).
HTTP_STATUS = "http_status"
#: Offline: of several endpoints checked as one service, some are offline,
#: whether they gave no answer or an HTTP error (:attr:`Outcome.failed` of
#: :attr:`Outcome.of`).
ENDPOINTS = "endpoints"
#: Query issue: the answer is not one Curio can read.
UNREADABLE = "unreadable"
#: Query issue: the check asks for one entry, and the answer holds none.
NO_RESULTS = "no_results"

REASONS = (NO_ANSWER, TIMED_OUT, HTTP_STATUS, ENDPOINTS, UNREADABLE, NO_RESULTS)


@dataclass(frozen=True)
class Outcome:
    """One check's outcome: its state and, unless it is online, why."""

    state: str
    reason: str | None = None
    #: The status the site answered with, for :data:`HTTP_STATUS`.
    http_status: int | None = None
    #: For :data:`ENDPOINTS`: how many endpoints are offline, of how many.
    failed: int | None = None
    of: int | None = None


def online() -> Outcome:
    return Outcome(ONLINE)


def offline(reason: str, *, http_status: int | None = None, failed: int | None = None,
            of: int | None = None) -> Outcome:
    return Outcome(OFFLINE, reason, http_status=http_status, failed=failed, of=of)


def query_issue(reason: str) -> Outcome:
    return Outcome(QUERY_ISSUE, reason)


_RANK = {ONLINE: 0, QUERY_ISSUE: 1, OFFLINE: 2}


def worst(outcomes: Iterable[Outcome]) -> Outcome:
    """The worst of *outcomes*, Offline before Query issue before Online, and
    the first of them when several are as bad. Online when there are none."""
    found = online()
    for outcome in outcomes:
        if _RANK[outcome.state] > _RANK[found.state]:
            found = outcome
    return found


#: The words a kind of failure is named with when it says time ran out: a
#: timeout (``TimeoutError``, the timeouts of ``requests`` and of the HTTP
#: library an SDK is built on, ``httpx`` or ``httpx2``, an SDK's
#: ``APITimeoutError``) or a deadline (egress's ``EgressDeadlinePassed``,
#: Google's ``DeadlineExceeded``). Read by name, so no HTTP library is
#: imported here.
_TIME_RAN_OUT = ("Timeout", "Deadline")
#: urllib3's kind for a connection that could not be made: one refused, or a
#: name that does not resolve. It is one of its connect timeouts by its bases
#: alone: no time ran out.
_NOT_CONNECTED = "NewConnectionError"


def timed_out(exc: BaseException) -> bool:
    """Whether *exc*, or a failure it was raised from, says time ran out: read
    by the names of its kinds, never by its text."""
    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        kinds = [kind.__name__ for kind in type(cause).__mro__]
        if isinstance(cause, TimeoutError) or _NOT_CONNECTED not in kinds and any(
            word in kind for kind in kinds for word in _TIME_RAN_OUT
        ):
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def network_outcome(exc: BaseException) -> Outcome:
    """A request that raised *exc* before the site answered, as its outcome:
    Offline, timed out when time ran out (:func:`timed_out`), else no answer."""
    return offline(TIMED_OUT if timed_out(exc) else NO_ANSWER)
