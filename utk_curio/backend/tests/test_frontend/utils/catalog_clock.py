"""The fixed date that catalog captures run on.

The catalogs show how long ago each item was made ("2d ago", "Updated 141d
ago"), measured against the browser's clock. Shipped items carry fixed dates,
so on the real clock those ages grow by a day every day, and so does every
frame that shows one. A test marked ``catalog_calendar`` (conftest.py) runs
its browser on :data:`CATALOG_CALENDAR` through Playwright's clock, and the
backend stamps the records the test makes on the same date
(``/api/testing/clock``), so they still read "1m ago". Both clocks run on from
that date at the real pace.

A test whose captures show those times to the second, such as a node's runs in
its provenance drawer, is marked ``catalog_calendar(stopped=True)``: the
backend's clock then stands at the calendar's time for the whole test, so
everything it stamps, the start and end of each node a run on the server runs
among them, reads that one time.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.request import Request, urlopen

#: Two weeks after the newest shipped catalog item (the SideSeeing walk's two
#: listings, dated 2026-11-17), so every shipped age reads in days, items the
#: next weeks ship among them, and at 06:00 UTC, six hours or more from the
#: hour at which a shipped age rounds up to the next day.
#: ``test_catalog_calendar_e2e.py`` fails when an item dated later ships: move
#: this date past it, then re-mint the frames of the tests marked
#: ``catalog_calendar``.
CATALOG_CALENDAR = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def _set_record_clock(backend_url: str, method: str, body: dict | None = None) -> dict:
    request = Request(
        f"{backend_url}/api/testing/clock",
        data=json.dumps(body or {}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urlopen(request, timeout=10) as response:  # noqa: S310 - the test's own backend
        return json.loads(response.read().decode("utf-8"))


def start_catalog_calendar(context, backend_url: str, *, stopped: bool = False) -> None:
    """Run *context*'s pages, and the backend's record clock, on the calendar.

    The page clock is set first, so the backend's never runs ahead of it: what
    the test makes is never newer than the page's "now". With *stopped*, the
    backend's clock stands at the calendar's time until the test ends; the
    page's still runs on.
    """
    context.clock.set_system_time(CATALOG_CALENDAR)
    body: dict = {"now": CATALOG_CALENDAR.isoformat()}
    if stopped:
        body["stopped"] = True
    _set_record_clock(backend_url, "POST", body)


def stand_record_clock_at(backend_url: str, moment: datetime) -> None:
    """Make the backend's record clock stand at *moment*, for a test marked
    ``catalog_calendar`` that makes several records, each at a time it says."""
    _set_record_clock(backend_url, "POST", {"now": moment.isoformat(), "stopped": True})


def stop_catalog_calendar(backend_url: str) -> None:
    """Put the backend's record clock back on the system clock."""
    _set_record_clock(backend_url, "DELETE")
