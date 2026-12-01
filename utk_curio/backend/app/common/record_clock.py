"""The clock catalog records are stamped with.

Datasets, node packages and models record when they were made or changed
(``createdAt``, ``updatedAt``), and the catalogs show those stamps as ages:
"3d ago", "Updated 141d ago". The dataflow's history dates its versions and
entries by the same clock, and a run on the server the start and end of each
node it runs (``execution/run_engine.py``), which a node's provenance shows.
Every such stamp reads :func:`utc_now`.

It is the system clock. The one exception is an e2e test that photographs those
stamps: ``/api/testing/clock`` (mounted only under ``CURIO_TESTING``) sets it to
the date the test's browser runs on, so what the test makes reads "1m ago" on
that date, beside the shipped items' fixed dates. A test whose captures show
those times to the second stops the clock there instead, so everything it
makes reads that one time.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

_offset = timedelta(0)
#: The time the clock stands at while a test holds it still; None while it runs.
_stopped: Optional[datetime] = None


def utc_now() -> datetime:
    """The current time on the record clock, in UTC."""
    if _stopped is not None:
        return _stopped
    return datetime.now(timezone.utc) + _offset


def set_now(moment: datetime | None, *, stopped: bool = False) -> None:
    """Make :func:`utc_now` read *moment* now and run on from there, or, when
    *stopped*, read *moment* until the clock is set again.

    ``None`` puts it back on the system clock. Only the testing routes call
    this.
    """
    global _offset, _stopped
    if moment is None:
        _offset, _stopped = timedelta(0), None
    elif stopped:
        _offset, _stopped = timedelta(0), moment.astimezone(timezone.utc)
    else:
        _offset, _stopped = moment - datetime.now(timezone.utc), None


def offset() -> timedelta:
    """How far the record clock is from the system clock now."""
    if _stopped is not None:
        return _stopped - datetime.now(timezone.utc)
    return _offset


def set_offset(delta: timedelta) -> None:
    """Put the record clock *delta* from the system clock, running: what
    another backend process of the start set, so both read the same time.
    Only the testing routes call this."""
    global _offset, _stopped
    _offset, _stopped = delta, None
