"""Shade's Sun Steps: where the sun stands over a place, step by step through
the hours that count (``sun_steps``).

The hours of a day are cut into steps, and the sun is taken at the middle of
each. So does Autark's page of Shadow Accrual Maps
(``usecases/src/shadows/src/solar.ts`` of urban-toolkit/autark, at commit
12fb678011d), which starts each day at the same time of the place's clock, also
across daylight saving. What differs from it:

- The place and its clock come with the layer, where the page names its own.
- A time that daylight saving skips is read past the gap everywhere. The page
  reads it before the gap where clocks are ahead of UTC.
- Hours can also run from the sunrise to the sunset of each day.
- The last step of a day is shorter where its hours hold no whole number of
  steps, so the minutes add up to the hours.

astral gives the sun's place, and suntime its rising and setting.
"""

import datetime as dt
from bisect import bisect_left
from calendar import isleap
from collections import Counter
from zoneinfo import ZoneInfo

import geopandas as gpd
from astral import Observer
from astral.julian import julianday, julianday_to_juliancentury
from astral.sun import azimuth, elevation, noon, sun_apparent_long
from shapely.geometry import Point
from suntime import Sun, SunTimeException

#: What node code calls.
__all__ = ["sun_steps"]

#: The column of a layer that names the time zone of its place.
TIME_ZONE = "time_zone"
#: What a chip calls the workspace of an Autark node's table that names none.
DEFAULT_WORKSPACE = "autk"
#: Longitude and latitude, the one system that holds every place on Earth.
DEGREES = 4326

#: The turns of the year: the month of each, and the sun's longitude then, in degrees.
TURNS = {
    "March equinox": (3, 0),
    "June solstice": (6, 90),
    "September equinox": (9, 180),
    "December solstice": (12, 270),
}
#: What comes before a turn's name for the days that start on it, and how many those are.
SEASON, SEASON_DAYS = "90 days from the ", 90
WHOLE_YEAR, FROM_FIRST_DAY = "Whole year", "From the first day"
#: The days to choose from, and the hours of a day.
PERIODS = (*TURNS, *(SEASON + turn for turn in TURNS), WHOLE_YEAR, FROM_FIRST_DAY)
BY_THE_CLOCK, SUN_UP = "By the clock", "Sunrise to sunset"
HOURS = (BY_THE_CLOCK, SUN_UP)
#: The least and the most of each number, and its unit.
LIMITS = {
    "days": (1, 366, "days"),
    "length": (0, 24, "hours"),
    "margin": (0, 12, "hours"),
    "step": (1, 1440, "minutes"),
}

UTC, NOON = dt.timezone.utc, dt.time(12)
MINUTE, HOUR, DAY = dt.timedelta(minutes=1), dt.timedelta(hours=1), dt.timedelta(days=1)


def sun_steps(
    layer, period="June solstice", first_day="2027-01-01", days=1, hours="By the clock", start="08:00", length=8,
    margin=1.5, step=15,
):
    """Where the sun stands over the place of a layer, at the middle of each
    step of the hours that count, day by day: a row for each step, with its
    minutes.

    *layer* is a GeoDataFrame in any coordinate system, or several layers, as
    an Autark node hands them on, of which the one with a column ``time_zone``
    is read. The place is the middle of its box, and the column names its
    clock, as the tz database does. With no such column, hours are counted by
    the sun, which is highest at 12:00.

    *period* picks the days: ``March equinox``, ``June solstice``, ``September
    equinox`` or ``December solstice``, the day it falls on by the place's
    clock; ``90 days from the`` one or the other; ``Whole year``; or ``From the
    first day``, for *days* days, 1 to 366. The others are in the year of
    *first_day*.

    *hours* picks the hours of each day. ``By the clock``, they begin at
    *start*, such as ``08:00``, and last *length* hours. A time that daylight
    saving skips is read past the gap, and one that comes twice is the first.
    A *length* of 0 is one moment, a step of 1 minute. From ``Sunrise to
    sunset``, *margin* hours are left out at each end. *step* is the minutes
    of a step, and the last one of a day is shorter when no whole one is left.

    Each row has its ``day``, the one its hours began on, and ``month``; the
    ``period`` in words; its ``time`` on the place's clock, written as if in
    UTC so that a chart shows the same hours everywhere, and the same as a
    clock shows it (``clock``); its ``minutes``; the sun's ``azimuth``, in
    degrees clockwise from true north, and ``elevation``, in degrees above the
    horizon with the air's refraction, below 0 at night; and when the hours of
    its day began and ended (``counted_from``, ``counted_to``). Its shape is
    the place.
    """
    for name, value, choices in (("period", period, PERIODS), ("hours", hours, HOURS)):
        if value not in choices:
            raise ValueError(f"{name} is {value!r}. Choose one of these: {', '.join(choices)}.")
    for name, value in (("days", days), ("length", length), ("margin", margin), ("step", step)):
        least, most, unit = LIMITS[name]
        if not least <= value <= most:
            raise ValueError(f"{name} is {value:g}. Give it from {least} to {most} {unit}.")
    first_day = _date(first_day)

    shown, latitude, longitude, zone = _place(layer)
    observer = Observer(latitude=latitude, longitude=longitude)
    clock = _clock(zone, observer)
    dates, said = _days(period, first_day, days, clock)
    if hours == BY_THE_CLOCK:
        start = _time(start)
        counted = [_by_the_clock(day, start, length, clock) for day in dates]
    else:
        counted = _with_the_sun_up(dates, margin, clock, observer)

    rows = []
    for day, (begin, end) in zip(dates, counted):
        there = clock(day)
        began, ended = _shows(begin, there), _shows(end, there)
        for middle, lasts in _cut(begin, end, step * MINUTE):
            local = middle.astimezone(there)
            rows.append({
                "day": day.isoformat(),
                "month": day.month,
                "period": said,
                "time": local.replace(tzinfo=None).isoformat(timespec="seconds") + "Z",
                "clock": _shows(middle, there),
                "minutes": lasts / MINUTE,
                "azimuth": azimuth(observer, local),
                "elevation": elevation(observer, local),
                "counted_from": began,
                "counted_to": ended,
            })

    up = sum(row["elevation"] > 0 for row in rows)
    print(f"{_count(len(rows), 'step')} on {_count(len(dates), 'day')}, {dates[0]}{f' to {dates[-1]}' if dates[1:] else ''}, "
          f"{up:,} with the sun up over {_at(observer)}, the middle of {shown}.")
    if zone:
        print(f"Hours are those of the clock of {zone}.")
    else:
        print(f"No row names its time zone in a column {TIME_ZONE}, so hours are counted by the sun, which is highest at 12:00. "
              "For the hours of a clock, add that column in the node that makes the layer.")
    steps = gpd.GeoDataFrame(rows, geometry=[Point(longitude, latitude)] * len(rows), crs=DEGREES)
    # What a map draws the layer as, which a table keeps beside its columns.
    vars(steps)["metadata"] = {"layerType": "points"}
    return steps


# ---------------------------------------------------------------------------
# The place and its clock
# ---------------------------------------------------------------------------

def _place(value):
    """The place of the layer to read: what the layer is called, the latitude
    and longitude of its middle, and its time zone, None when it names none."""
    layers = [(name, layer, _zones(layer)) for name, layer in _by_chip(_layers(value))]
    if not layers:
        raise ValueError(
            "The input is no layer. Connect a node that gives a layer of the place, such as the area to study, as a "
            "GeoDataFrame, or an Autark node that loads one."
        )
    with_clocks = [found for found in layers if found[2]]
    if len(with_clocks) > 1:
        chips = [name for name, _layer, _named in with_clocks if name]
        if len(set(chips)) == len(with_clocks):
            told, pick = f": {', '.join(chips)}", f"write its chip, such as [!! input_0:{chips[0]} !!]"
        else:
            told, pick = "", "write its place in it, such as input_0[0]"
        raise ValueError(
            f"The input has {len(with_clocks)} layers with a column {TIME_ZONE}{told}. Sun Steps takes one place: in the node's "
            f"code, {pick}, in place of input_0."
        )
    # Where no layer names a clock, the first that has a shape.
    read = with_clocks or layers
    for name, layer, zones in read:
        if len(zones) > 1:
            raise ValueError(
                f"The rows of {name or 'the layer'} are in {len(zones)} time zones: {', '.join(zones)}. Sun Steps takes one "
                "place: keep the rows of one time zone in the node above."
            )
        middle = _middle(layer, name)
        if middle:
            return name or "the layer", *middle, _zone(zones[0]) if zones else None
    raise ValueError(
        f"{read[0][0] or 'The layer'} has no shape, so nothing says where it is. Connect a layer that has one, a point or "
        "an area of the place."
    )


def _layers(value, key=None):
    """Each layer *value* holds, as its name, its workspace and the layer: a
    table with shapes, or the GeoJSON of a layer an Autark node loaded. Rasters
    and tables without shapes are none."""
    if isinstance(value, gpd.GeoDataFrame):
        told = vars(value).get("metadata") or {}
        shaped = isinstance(getattr(value, "geometry", None), gpd.GeoSeries)
        return [(key or told.get("name"), told.get("workspace"), value)] if shaped else []
    if isinstance(value, dict) and isinstance(value.get("geojson"), dict):
        return [(value.get("name"), value.get("workspace"), value["geojson"])]
    if isinstance(value, dict):
        held = value.items()
    else:
        held = ((None, item) for item in value) if isinstance(value, (list, tuple)) else ()
    return [layer for name, item in held for layer in _layers(item, name)]


def _by_chip(layers):
    """Each of *layers* by what a chip calls it: its name, or, where another
    layer has that name too, the workspace before it."""
    names = Counter(name for name, _workspace, _layer in layers)
    return [
        (f"{workspace or DEFAULT_WORKSPACE}/{name}" if name and names[name] > 1 else name, layer)
        for name, workspace, layer in layers
    ]


def _zones(layer):
    """The time zones the rows of a layer name, each once."""
    if isinstance(layer, gpd.GeoDataFrame):
        named = layer[TIME_ZONE].dropna() if TIME_ZONE in layer.columns else ()
    else:
        named = ((feature.get("properties") or {}).get(TIME_ZONE) for feature in layer.get("features") or ())
    return sorted({str(zone).strip() for zone in named if zone is not None} - {""})


def _middle(layer, name):
    """The latitude and longitude of the middle of a layer's box, or None for
    a layer with no shape."""
    if isinstance(layer, dict):
        if not layer.get("features"):
            return None
        # GeoJSON that names no system is in longitude and latitude.
        system = ((layer.get("crs") or {}).get("properties") or {}).get("name") or DEGREES
        layer = gpd.GeoDataFrame.from_features(layer["features"], crs=system)
    if layer.crs is None:
        raise ValueError(
            f"{name or 'The layer'} names no coordinate system, so nothing says where on Earth it lies. Set it in the node "
            "that makes the layer, with set_crs."
        )
    box = layer.geometry.to_crs(DEGREES).bounds.dropna()
    if box.empty:
        return None
    sides = box[["minx", "maxx"]].to_numpy()
    if sides.max() - sides.min() > 180:  # The layer lies across the 180th meridian.
        sides = sides % 360
    latitude = float(box["miny"].min() + box["maxy"].max()) / 2
    longitude = float(sides.min() + sides.max()) / 2
    if 180 < longitude < 360:
        longitude -= 360
    if not (abs(latitude) <= 90 and abs(longitude) <= 180):
        raise ValueError(
            f"The middle of {name or 'the layer'} is at latitude {latitude:,.1f} and longitude {longitude:,.1f}, which is nowhere "
            "on Earth: its shapes are not in the coordinate system it names. Set the right one in the node that makes the "
            "layer, with set_crs."
        )
    return latitude, longitude


def _zone(name):
    """The time zone *name*, by the tz database."""
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        raise ValueError(
            f"There is no time zone {name!r}. In the node that makes the layer, write in {TIME_ZONE} the name the tz "
            "database has for it, in the form Area/City."
        ) from None


def _clock(zone, observer):
    """The place's clock: a function that gives, for a day, the time zone it
    keeps. With no *zone*, that is the sun's own time, 12:00 when it is
    highest."""
    if zone:
        return lambda day: zone
    return lambda day: dt.timezone(dt.datetime.combine(day, NOON, UTC) - noon(observer, day), "by the sun")


# ---------------------------------------------------------------------------
# The days and their hours
# ---------------------------------------------------------------------------

def _days(period, first, count, clock):
    """The days of *period*, and what they are called."""
    said = period
    if period == FROM_FIRST_DAY:
        said = f"{count} days from {first}" if count > 1 else str(first)
    elif period == WHOLE_YEAR:
        first, count = first.replace(month=1, day=1), 366 if isleap(first.year) else 365
    else:
        turn = period.removeprefix(SEASON)
        first, count = _day_of(turn, first.year, clock), 1 if turn == period else SEASON_DAYS
    return [first + n * DAY for n in range(count)], said


def _day_of(turn, year, clock):
    """The day of *turn* in *year* on the place's clock: the one on which the
    sun's longitude passes its angle, which astral knows to some minutes."""
    month, angle = TURNS[turn]
    before = dt.datetime(year, month, 17, tzinfo=UTC)

    def longitude(minutes):
        """The sun's longitude so many minutes on, turned so that the angle is at 180."""
        century = julianday_to_juliancentury(julianday(before + minutes * MINUTE))
        return (sun_apparent_long(century) - angle + 180) % 360

    moment = before + bisect_left(range(9 * DAY // MINUTE), 180, key=longitude) * MINUTE
    return moment.astimezone(clock(moment.date())).date()


def _by_the_clock(day, start, length, clock):
    """When the hours of *day* begin and end, *length* of them from *start* on
    the place's clock. zoneinfo reads a time that is skipped past the gap, and
    one that comes twice as the first."""
    begin = dt.datetime.combine(day, start, clock(day)).astimezone(UTC)
    return begin, begin + length * HOUR


def _with_the_sun_up(dates, margin, clock, observer):
    """When the hours of each day begin and end, *margin* hours after its
    sunrise and as many before its sunset."""
    sun, counted = Sun(observer.latitude, observer.longitude), []
    for day in dates:
        midday = dt.datetime.combine(day, NOON, clock(day)).astimezone(UTC)
        # suntime counts days by the sun's own date. Across the date line, the clock's is another.
        by_the_sun = (midday + observer.longitude / 15 * HOUR).date()
        try:
            rise, down = sun.get_sunrise_time(by_the_sun, UTC), sun.get_sunset_time(by_the_sun, UTC)
        except SunTimeException:
            never = "sets" if elevation(observer, midday) > 0 else "rises"
            raise ValueError(
                f"On {day} the sun never {never} at {_at(observer)}, so its hours have no sunrise and sunset to run between. "
                "Count hours by the clock, or take days on which it rises and sets."
            ) from None
        counted.append((rise + margin * HOUR, down - margin * HOUR))
    begin, end = min(counted, key=lambda hours: hours[1] - hours[0])
    if begin >= end:
        up = (end - begin) / HOUR + 2 * margin
        raise ValueError(
            f"On {dates[counted.index((begin, end))]} the sun is up for {up:.1f} hours at {_at(observer)}, and {margin:g} hours "
            "left out at each end leave nothing. Leave out less than half of that, or count hours by the clock."
        )
    return counted


def _cut(begin, end, step):
    """The steps from *begin* to *end*, each as its middle and its length. One
    moment is a step of a minute."""
    if begin == end:
        return [(begin, MINUTE)]
    steps = []
    while begin < end:
        length = min(step, end - begin)
        steps.append((begin + length / 2, length))
        begin += length
    return steps


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def _date(text):
    """The day a text such as 2027-06-21 names."""
    try:
        return dt.date.fromisoformat(str(text))
    except ValueError:
        raise ValueError(f"The first day, {text!r}, is no date. Write its year, month and day, such as 2027-06-21.") from None


def _time(text):
    """The time of day a text such as 08:00 names."""
    try:
        return dt.datetime.strptime(str(text).strip(), "%H:%M").time()
    except ValueError:
        raise ValueError(f"The start, {text!r}, is no time. Write its hour and minutes, 00:00 to 23:59, such as 08:00.") from None


def _shows(moment, zone):
    """What the clock of *zone* shows at *moment*, to the nearest minute, and
    the letters of its time."""
    local = (moment + MINUTE / 2).astimezone(zone)
    letters = local.tzname()
    # Some time zones have an offset such as -03 for letters.
    return (f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'} "
            f"{'UTC' if letters[0] in '+-' else ''}{letters}")


def _at(observer):
    """A place in words: its latitude and longitude."""
    north, east = observer.latitude, observer.longitude
    return f"{abs(north):.4f} {'N' if north >= 0 else 'S'}, {abs(east):.4f} {'E' if east >= 0 else 'W'}"


def _count(number, word):
    return f"{number:,} {word}{'' if number == 1 else 's'}"
