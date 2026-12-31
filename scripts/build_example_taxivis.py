#!/usr/bin/env python3
"""Write example 51, TaxiVis on New York's taxi trips: where do taxis drop
off but rarely pick up?

    python scripts/build_example_taxivis.py [--out <file>]

It is the port of the system of Ferreira and others, as Autark rebuilt it
(issue #1930 maps each step and view). Loading, computing and drawing are apart:

- *Trips* and *Places* alone know the city. No other node names a place, a date,
  a money or a zone of it, so another city's trips and areas in the two change
  nothing else.
- *Trips of each query* is the Trips package's own node, its code and widgets
  read from ``packages/curio.trips@1``.
- A chart's brush reaches a map by the name of the brushed column and its range.
  So the menus of *What trips are like* are widgets whose choices are columns, by
  their own names, and the dots of *Where trips start and end* carry the same
  columns. The code that makes both is written once here, ``SAMPLE``, so the two
  nodes draw the same trips with the same values.

AUTHORING-ONLY tooling. The output is deterministic.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts")]

from tidy_example_layout import _template_index, tidy_layout  # noqa: E402

OUT = REPO / "docs" / "examples" / "51-taxivis-new-york-trips.json"
NAME = "TaxiVis: where taxis drop off but rarely pick up"
PACKAGE = REPO / "packages" / "curio.trips@1"
TRIPS_DATA, PLACES_DATA = "data.nyc.yellow-taxi-trips-2013-01", "data.taxivis.new-york-neighborhoods"
STAMP = "2026-12-31T00:00:00Z"

LOADING, PYTHON, EDITOR, AUTARK, VEGA_LITE, EXPORT, NOTE = (
    "curio.builtin/" + kind for kind in ("data-loading", "python-computation", "edit-features", "autk-grammar", "vis-vega", "data-export", "note"))

#: Where a trip starts, blue, and where it ends, orange, as in the paper.
STARTS, ENDS = "#257de0", "#f47230"
#: The colors of the queries, by their numbers, the same in every chart and on every map. Blue and orange are kept for the two ends.
QUERIES = ["#6a4ce2", "#008a17", "#ee7fac", "#f2a600", "#00959c", "#a8123d", "#5fae00", "#9b2fae"]
#: What is picked, or lit from another view.
LIT = "#111827"
INK, SOFT = "#1e1f23", "#5b5b66"


def menu(name: str, label: str, default: str, choices: list | str) -> dict:
    """A dropdown of *choices*, or of the list that an input hands on, by its name."""
    held = {"choicesFrom": choices} if isinstance(choices, str) else {"choices": choices}
    return {"name": name, "type": "choice", "label": label, "default": default, "options": {**held, "display": "dropdown"}}


def ticks(name: str, label: str, choices: list) -> dict:
    return {"name": name, "type": "checkbox-group", "label": label, "default": [], "options": {"choices": choices}}


# ---------------------------------------------------------------------------
# Loading: the only nodes that know the city
# ---------------------------------------------------------------------------

TRIPS = """\
# A row for each trip. Drop another city's trips here, and give their columns these names.
trips = curio_load_data([!! data !!]).rename(columns={
    "id": "trip", "pickup_t": "started", "dropoff_t": "ended",
    "px": "start_lon", "py": "start_lat", "dx": "end_lon", "dy": "end_lat",
})
trips = trips.astype({"started": "datetime64[us]", "ended": "datetime64[us]"})

# Its miles in kilometres, the money of its fares and tips, and the share of all trips that the file holds.
trips["distance"] = trips["distance"] * 1.609344
trips["currency"] = "US dollars"
trips["share"] = 0.01

# What follows from the two times is left out.
return trips.drop(columns=["duration", "dow", "hour"], errors="ignore")
"""

PLACES = """\
import geopandas as gpd
import shapely

# The areas that a trip can start or end in, a row for each one. Drop another city's areas here.
places = curio_load_data([!! data !!]).rename(columns={"name": "place"})
places["place"] = places["place"].replace({
    "LGA": "LaGuardia Airport", "JFK": "JFK Airport", "EWR": "Newark Airport", "Fort Green": "Fort Greene",
    "Kings Bridge": "Kingsbridge", "Nkew Gardens": "Kew Gardens", "Saintalbans": "St. Albans",
})

# What the dataflow asks about as it opens: the name of each place's query. Their rows go first, so the queries are
# numbered in this order.
asked = {
    "Harlem": "Harlem, East Harlem", "East Harlem": "Harlem, East Harlem", "Midtown": "Midtown", "Upper East Side": "Upper East Side",
    "East Village": "The Villages", "West Village": "The Villages", "Greenwich Village": "The Villages",
}
places["query"] = places["place"].map(asked)
turn = places["place"].map({place: turn for turn, place in enumerate(asked)}).fillna(len(asked))
places = places.iloc[turn.argsort(kind="stable")]

# A line around the part of the city that the maps show.
area = gpd.GeoDataFrame({"name": ["New York"]}, geometry=[shapely.box(-74.05, 40.62, -73.75, 40.88).boundary], crs=4326)
return {"area": area, "places": places[["place", "query", "geometry"]]}
"""


def dataset(value: str) -> list:
    return [{"name": "data", "type": "dataset", "label": "Data", "default": "", "value": value}]


# ---------------------------------------------------------------------------
# Which trips, and what is asked of them
# ---------------------------------------------------------------------------

FIRST, EVERY, ANYWHERE, FIRST_DAY = "the first one asked about", "all trips", "anywhere", "the first day"
#: A name as Match Trips reads it, written into each node that compares names.
AS_TEXT = """\
# A name is a text, with no blanks around it: 12, 12.0 and " 12" are one.
def as_text(name):
    return None if pd.isna(name) else str(int(name) if isinstance(name, float) and name.is_integer() else name).strip() or None
"""
MENUS = f"""\
import pandas as pd

{AS_TEXT}

trips, places = [!! input_0 !!], [!! input_1:places !!]

# What the menus of Which trips and of Ask about list: the days of the trips, and the names of the places.
days = pd.date_range(trips["started"].min().normalize(), trips["started"].max().normalize())
names = sorted(places["place"].map(as_text).dropna().unique())
return {{
    "days": ["{FIRST_DAY}", *(f"{{day:%A}} {{day.day}} {{day:%B %Y}}" for day in days)],
    "places": ["{FIRST}", "{EVERY}", *names],
    "going_to": ["{ANYWHERE}", *names],
}}
"""

WEEKDAYS, HOURS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], [str(hour) for hour in range(24)]
RANGED = ["any amount", "minutes", "kilometres", "fare", "tip"]
WHICH_TRIPS = """\
import json

import pandas as pd

trips = [!! input_0 !!]
started = trips["started"]

# The window. A trip is in it when it starts in it.
first, last = started.min().normalize(), started.max().normalize()
if [!! first !!] != "the first day":
    first = pd.to_datetime([!! first !!], format="%A %d %B %Y")
days = {"a day": 1, "two days": 2, "a week": 7, "two weeks": 14}.get([!! span !!])
if days:
    last = min(last, first + pd.Timedelta(days=days - 1))
keep = started.between(first, last + pd.Timedelta(days=1), inclusive="left")
said = [f"{first.day} {first:%B %Y}"]
if first != last:
    years, months = first.year != last.year, first.to_period("M") != last.to_period("M")
    said = [f"{first.day}{f' {first:%B}' if months else ''}{f' {first.year}' if years else ''} to {last.day} {last:%B %Y}"]

# The weekdays, from 0 for a Monday, and the hours. With none ticked, every one counts.
ticked = [["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].index(day) for day in [!! ticked_days !!]] or range(7)
weekdays = {"every day": range(7), "weekdays": range(5), "weekends": [5, 6]}.get([!! days !!], ticked)
ticked = [int(hour) for hour in [!! ticked_hours !!]] or range(24)
hours = {"all day": range(24), "rush hours": [7, 8, 9, 16, 17, 18], "nights": [22, 23, 0, 1, 2, 3, 4]}.get([!! hours !!], ticked)
keep &= started.dt.dayofweek.isin(weekdays) & started.dt.hour.isin(hours)
if len(weekdays) < 7:
    said.append({"the ticked days": ", ".join([!! ticked_days !!])}.get([!! days !!], [!! days !!]))
if len(hours) < 24:
    said.append({"the ticked hours": "from " + ", ".join(f"{hour}:00" for hour in hours)}.get([!! hours !!], [!! hours !!]))

# The ranges of two amounts, both of their ends in.
amounts = {"minutes": (trips["ended"] - started).dt.total_seconds() / 60, "kilometres": trips["distance"], "fare": trips["fare"], "tip": trips["tip"]}
for amount, (low, high) in (([!! amount !!], [!! range !!]), ([!! and_amount !!], [!! and_range !!])):
    if amount in amounts:
        keep &= amounts[amount].between(low, high)
        said.append(f"{amount} from {low:g} to {high:g}")

if not keep.any():
    print(f"No trip passes: {', '.join(said)}. Choose more days or hours, or a wider range.")
# What passes: in words, for the titles of the charts, and as days and hours, for By time. An hour of them counts though no
# trip starts in it.
window = {"first": str(first.date()), "last": str(last.date())}
if len(weekdays) < 7:
    window["weekdays"] = list(weekdays)
if len(hours) < 24:
    window["hours"] = list(hours)
return trips[keep].assign(shown=", ".join(said), window=json.dumps(window))
"""
#: What the titles say in place of the days and hours when no trip passes.
NONE_PASSES = "no trip passes: choose more days or hours, or a wider range"
WHICH_TRIPS_WIDGETS = [
    menu("first", "From", FIRST_DAY, "input_1.days"),
    menu("span", "For", "to the last day", ["to the last day", "a day", "two days", "a week", "two weeks"]),
    menu("days", "Days", "every day", ["every day", "weekdays", "weekends", "the ticked days"]),
    ticks("ticked_days", "The ticked days (none: every one)", WEEKDAYS),
    menu("hours", "Hours (rush: 7 to 9 and 16 to 18, nights: 22 to 4)", "all day", ["all day", "rush hours", "nights", "the ticked hours"]),
    ticks("ticked_hours", "The ticked hours (none: every one)", HOURS),
    menu("amount", "Only trips by", "any amount", RANGED),
    {"name": "range", "type": "range", "label": "from, to", "default": [0, 60]},
    menu("and_amount", "and by", "any amount", RANGED),
    {"name": "and_range", "type": "range", "label": "from, to", "default": [0, 60]},
]

#: The Map Editor's call. Each place gets the value ``counts``, as each region drawn has it, and the two layers to draw in are empty.
DRAWN = """\
return curio_edit_features(input_0, [
    {"op": "add_column", "layer": "places", "column": "counts", "value": "either"},
], key="place", layer="places", new_layers=[
    {"name": "regions", "geometry": "Polygon", "properties": [
        {"name": "query", "type": "text"},
        {"name": "counts", "type": "choice", "choices": ["either", "start", "end"], "default": "either"},
    ]},
    {"name": "arrows", "geometry": "LineString", "properties": [{"name": "query", "type": "text"}]},
], crs="EPSG:4326")
"""

ASK_ABOUT = f"""\
import pandas as pd

{AS_TEXT}
layers, place, going_to = dict([!! input_0 !!]), as_text([!! place !!]), as_text([!! going_to !!])
end = {{"start or end there": "either", "start there": "start", "end there": "end"}}[[!! end !!]]

# The rows of the layers that ask for trips already, in the order of their queries. One that does not say which end counts
# asks for either.
asking = {{name: layer.assign(query=layer["query"].map(as_text), counts=layer["counts"].map(as_text).fillna("either") if "counts" in layer.columns else "either")
          for name, layer in layers.items() if "query" in layer.columns}}
rows, places = pd.concat([layer[layer["query"].notna()] for layer in asking.values()]), layers["places"]
if place == "{FIRST}" and rows.empty:
    place = "{EVERY}"
if place == "{EVERY}" and going_to != "{ANYWHERE}":
    place, end, going_to = going_to, "end", "{ANYWHERE}"  # from anywhere to a place

# A place that the menus list can be gone from the map. Its query takes no trip, and says so.
there = {{"{FIRST}", "{EVERY}", "{ANYWHERE}", *places["place"].map(as_text)}}
gone = [name for name in (place, going_to) if name not in there]

# The query asked about, by its name, and the row or the rows that add it to the others.
added = None
if gone:
    print(f"{{' and '.join(gone)}} is no place of the map in Queries, so this query takes no trip. Pick another here, or undo there what took it off.")
    name = f"{{gone[0]}}, no place here"
    added = pd.DataFrame({{"query": [name], "place": [name]}})
elif place == "{EVERY}":
    name, added = "All trips", pd.DataFrame({{"query": ["All trips"], "counts": ["all"]}})
else:
    # What it holds: the places, regions and arrows of the first query, or the one place picked.
    if place == "{FIRST}":
        name, own = rows["query"].iloc[0], rows[rows["query"] == rows["query"].iloc[0]]
    else:
        name, own = place, places[places["place"].map(as_text) == place]
    asked_for = rows[rows["query"] == name]
    starts = own["place"].map(as_text).notna() | own.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
    if going_to != "{ANYWHERE}" and not starts.any():
        print(f"{{name}} has no place and no region to go from, so Going to is left out. Pick a place under Place, or draw an arrow in Queries.")
        going_to = "{ANYWHERE}"
    if going_to != "{ANYWHERE}":
        if not starts.all():
            print(f"The arrows of {{name}} are left out: Going to starts from its places and regions.")
        name = f"{{name}} to {{going_to}}"
        added = own[starts].assign(query=name, counts="either", start_place=None, end_place=going_to)
    elif end != "either":
        name = f"{{'From' if end == 'start' else 'To'}} {{name}}"
        added = own.assign(query=name, counts=end)
    elif place != "{FIRST}" and not (len(asked_for) and asked_for["place"].map(as_text).tolist() == own["place"].map(as_text).tolist() and asked_for["counts"].eq("either").all()):
        name = f"{{name}} alone" if len(asked_for) else name
        added = own.assign(query=name, counts=end)

# Without the others, their rows ask for nothing.
if not [!! others !!]:
    asking = {{layer: held.assign(query=held["query"].where(held["query"] == name)) for layer, held in asking.items()}}
layers.update(asking)
if added is not None:
    layers["asked"] = added
return {{**layers, "about": pd.DataFrame({{"name": [name]}})}}
"""
ASK_ABOUT_WIDGETS = [
    menu("place", "Place", FIRST, "input_1.places"),
    menu("end", "Its trips", "start or end there", ["start or end there", "start there", "end there"]),
    menu("going_to", "Going to", ANYWHERE, "input_1.going_to"),
    {"name": "others", "type": "checkbox", "label": "Beside the others", "default": True},
]


def match_trips() -> tuple[str, str, list]:
    """Match Trips, as its package has it: its type, its code and its widgets."""
    (template,) = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]
    return f"curio.trips/{template['id']}", (PACKAGE / template["source"]).read_text(encoding="utf-8"), template["widgets"]


MATCH, MATCH_CODE, MATCH_WIDGETS = match_trips()

# ---------------------------------------------------------------------------
# What the views draw
# ---------------------------------------------------------------------------

#: The measures of the second map of *Place map*, each a column of this name.
GOING, COMING = "where trips from the place asked about go (%)", "where trips to the place asked about come from (%)"
MEASURES = [GOING, COMING, "trips that start", "trips that end", "fare a km", "tip a trip", "minutes a trip"]
BALANCE = "starts for every 100 ends"
#: The same as a share of the trips that start or end in a place, which a map colors: half as many starts as ends and twice as many
#: then lie as far from 50 on either side.
START_SHARE = "of its trips, start there (%)"
BY_PLACE = f"""\
import pandas as pd

{AS_TEXT}
trips, matches, queries = [!! input_0:trips !!], [!! input_0:matches !!], [!! input_0:queries !!]
places, about = [!! input_1:places !!], [!! input_1:about !!]["name"].iloc[0]

# Every trip that passes, by the place it starts in and by the one it ends in. One in the file stands for several.
share = trips["share"].iloc[0] if len(trips) else 1
places = places[["place", "geometry"]].assign(name=places["place"].map(as_text)).drop_duplicates("name").set_index("name")
ends_in = {{end: matches[end].map(as_text) for end in ("start_place", "end_place")}}
trips = trips.assign(minutes=(trips["ended"] - trips["started"]).dt.total_seconds() / 60, start_place=trips["start_place"].map(as_text), end_place=trips["end_place"].map(as_text))
starting, ending = trips.groupby("start_place"), trips.groupby("end_place")
starts, ends = (count.size().reindex(places.index).fillna(0) for count in (starting, ending))
places["trips that start"] = (starts / share).round()
places["trips that end"] = (ends / share).round()
# With fewer than 50 ends in the file, there are too few trips to say. The map colors those as if in balance, under a gray. It
# colors by the starts among all the trips of a place: 50 when as many start as end, and as far from it either way.
places["{BALANCE}"] = (100 * starts / ends.where(ends >= 50)).round(2)
places["{START_SHARE}"] = (100 * starts / (starts + ends).where(ends >= 50)).round(2).fillna(50)
# Of the trips that start there: all fares over all kilometres, of those with both on record, and two means.
both = trips[trips["fare"].notna() & trips["distance"].notna()].groupby("start_place")[["fare", "distance"]].sum()
places["fare a km"] = (both["fare"] / both["distance"].where(both["distance"] > 0)).round(2)
places["tip a trip"] = starting["tip"].mean().round(2)
places["minutes a trip"] = starting["minutes"].mean().round(1)

# Of the trips of the place asked about, how many of a hundred go to each place, and come from it. A share of no trip, or of
# trips that are not asked for, is no number: the map is gray then.
for measure, here, there in (("{GOING}", "starts_here", "end_place"), ("{COMING}", "ends_here", "start_place")):
    its = ends_in[there][(matches["query"] == about) & matches[here]]
    places[measure] = (100 * its.value_counts() / len(its)).reindex(places.index).fillna(0).round(1) if len(its) else float("nan")

# The places, those with too few trips to say, and the outlines of what is asked about.
return places.reset_index(drop=True), places[ends < 50][["place", "geometry"]].reset_index(drop=True), queries.loc[queries.geometry.notna(), ["query", "number", "geometry"]]
"""

BY_TIME = f"""\
import json

import pandas as pd

trips, matches, queries = [!! input_0:trips !!], [!! input_0:matches !!], [!! input_0:queries !!]
# What each trip says of all of them: the days and hours that pass, the money, and the share that the file holds.
told = trips[["shown", "window", "currency", "share"]].iloc[0] if len(trips) else {{"shown": "{NONE_PASSES}", "currency": "", "share": 1}}
at = pd.DatetimeIndex([])
if len(trips):
    window = json.loads(told["window"])
    at = pd.date_range(window["first"], pd.Timestamp(window["last"]) + pd.Timedelta(days=1), freq="h", inclusive="left")
    at = at[at.dayofweek.isin(window.get("weekdays", range(7))) & at.hour.isin(window.get("hours", range(24)))]

# The trips of each query that start in its places, and those that end there. A trip counts at the hour it starts.
matches = matches.assign(at=matches["started"].dt.floor("h"), minutes=(matches["ended"] - matches["started"]).dt.total_seconds() / 60)
rows = pd.concat([matches[matches["starts_here"]].assign(of="start there"), matches[matches["ends_here"]].assign(of="end there")], ignore_index=True)
fare, tip, kilometres, minutes = (rows[name].astype(float) for name in ("fare", "tip", "distance", "minutes"))
keys = ["number", "of", "at"]
# The sums of each hour. A mean divides by the trips that have the amount, and a ratio takes those that have both.
rows = rows[keys].assign(**{{
    "fares": fare, "tips": tip, "kilometres": kilometres, "minutes": minutes, "with a fare": fare.notna(), "with a tip": tip.notna(), "with a distance": kilometres.notna(), "with a time": minutes.notna(),
    "fares by distance": fare.where(kilometres.notna()), "kilometres by fare": kilometres.where(fare.notna()), "tips by distance": tip.where(kilometres.notna()), "kilometres by tip": kilometres.where(tip.notna()),
    "kilometres by time": kilometres.where(minutes.notna()), "minutes by distance": minutes.where(kilometres.notna()),
}}, ended=rows["ended"])
series = rows.drop(columns="ended").groupby(keys).sum(min_count=1)
series.insert(0, "trips", rows.groupby(keys).size())
# A trip is under way in each hour from the one it starts in to the one it ends in.
spans = ((rows["ended"].dt.floor("h") - rows["at"]) // pd.Timedelta(hours=1)).fillna(0).clip(lower=0).astype(int) + 1
under = rows.loc[rows.index.repeat(spans), keys]
under["at"] += pd.to_timedelta(under.groupby(level=0).cumcount(), unit="h")
series = series.join(under.groupby(keys).size().rename("under way"), how="outer")

# Every hour of the window, for each end that a query asks about. An amount that no trip of an hour has on record stays empty.
# One trip in the file stands for several.
asks = [(number, end) for number, counts in zip(queries["number"], queries["counts"]) for end in ("start there", "end there") if counts in ("either", end.split()[0])]
grid = pd.DataFrame(asks, columns=["number", "of"]).merge(pd.DataFrame({{"at": at}}), how="cross")
series = grid.merge(series.reset_index(), on=keys, how="left").set_index(keys)
series[["trips", "under way"]] = series[["trips", "under way"]].fillna(0)
series = (series.where(series["trips"] > 0, series.fillna(0)).astype(float) / told["share"]).reset_index()

# By the hour of the day. An hour that no trip of the file starts in has no value, and an end that is not asked about has none.
hours = series.groupby(["number", "of", series["at"].dt.hour.rename("hour")])["trips"].sum()
hours = hours.reindex(pd.MultiIndex.from_product([queries["number"], ["start there", "end there"], range(24)], names=["number", "of", "hour"])).reset_index()
hours["trips"] = hours["trips"].where(hours["hour"].isin(trips["started"].dt.hour))

# Each query, with how many of its trips start there and how many end there, and what the charts say above them.
totals = series.groupby(["number", "of"])["trips"].sum().reindex(pd.MultiIndex.from_tuples(asks, names=["number", "of"]), fill_value=0.0).unstack().reindex(columns=["start there", "end there"])
def says(row):
    starts, ends = row["start there"], row["end there"]
    if pd.isna(starts) or pd.isna(ends):
        return (f"{{ends:,.0f}} end", "only its ends are asked for") if pd.isna(starts) else (f"{{starts:,.0f}} start", "only its starts are asked for")
    return f"{{starts:,.0f}} start, {{ends:,.0f}} end", f"{{100 * starts / ends:.0f}} for every 100 that end" if ends else "none ends there"
totals[["says", "balance"]] = [says(row) for _, row in totals.iterrows()]
queries = queries[["number", "query"]].assign(shown=told["shown"], currency=told["currency"], share=told["share"])
return hours.merge(queries.join(totals, on="number"), on="number"), series, queries
"""

#: The amounts of a trip that *What trips are like* can show, each a column of this name.
AMOUNTS = ["minutes", "kilometres", "km an hour", "fare", "tip", "fare a km", "passengers", "hour of the day"]
SAMPLE = """\
# The amounts of each trip that a query takes, by the names that the menus of What trips are like show, in an order drawn
# at random, the same each time. A trip under 160 metres has no fare for a kilometre.
rides = matches.sample(frac=1, random_state=42).reset_index(drop=True)
minutes = (rides["ended"] - rides["started"]).dt.total_seconds() / 60
amounts = pd.DataFrame({
    "minutes": minutes.round(1),
    "kilometres": rides["distance"].round(2),
    "km an hour": (60 * rides["distance"] / minutes.where(minutes > 0)).round(1),
    "fare": rides["fare"],
    "tip": rides["tip"],
    "fare a km": (rides["fare"] / rides["distance"].where(rides["distance"] >= 0.16)).round(2),
    "passengers": rides["passengers"],
    "hour of the day": (rides["started"].dt.hour + rides["started"].dt.minute / 60).round(2),
})
# Any other number that the trips came with, such as a toll, is here too. Add its column's name to the menus to show it.
known = ["number", "trip", "start_lon", "start_lat", "end_lon", "end_lat", "distance", "fare", "tip", "passengers", "share", "start_place", "end_place"]
amounts = amounts.join(rides.select_dtypes("number", exclude="timedelta").drop(columns=[*known, *amounts.columns], errors="ignore"))
# The farthest 1% of each amount is left out, or a few trips would squeeze the others into one bar.
farthest = amounts.drop(columns="hour of the day").quantile(0.99)
amounts = amounts.mask(amounts > farthest.reindex(amounts.columns))
turn = rides.groupby("number").cumcount()
"""

EACH_TRIP = """\
import pandas as pd

trips, matches, queries = [!! input_0:trips !!], [!! input_0:matches !!], [!! input_0:queries !!]

""" + SAMPLE + """
# The trips that the scatter plot draws, 1,500 of each query, those that the histogram counts, up to 50,000 of each, and
# the queries.
rows = amounts.assign(number=rides["number"])
dots = rows.assign(match=rides["match"])[turn < 1500]
return dots, rows[turn < 50_000], queries[["query", "number"]].assign(currency=trips["currency"].iloc[0] if len(trips) else "")
"""

TRIP_ENDS = """\
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

matches, queries, area = [!! input_0:matches !!], [!! input_0:queries !!], [!! input_1:area !!]

# How many trips start, and how many end, in each cell of a grid of 640 cells along the longer side of the area, each trip
# once. One in the file stands for several. An end that the city's zone has no place for is left out, as one nobody recorded.
crs = area.estimate_utm_crs()
west, south, east, north = area.to_crs(crs).total_bounds
size = max(east - west, north - south) / 640
shape = int(np.ceil((north - south) / size)), int(np.ceil((east - west) / size))
trips, cells, points = matches.drop_duplicates("trip"), np.zeros((2, *shape), "float32"), []
for band, end in zip(cells, ("start", "end")):
    lon, lat = trips[[f"{end}_lon", f"{end}_lat"]].dropna().to_numpy().T
    points.append(gpd.GeoSeries(gpd.points_from_xy(lon, lat), crs=4326).to_crs(crs).get_coordinates().replace([np.inf, -np.inf], np.nan).dropna())
    row, column = ((north - points[-1]["y"]) // size).astype(int), ((points[-1]["x"] - west) // size).astype(int)
    there = row.between(0, shape[0] - 1) & column.between(0, shape[1] - 1)
    np.add.at(band, (row[there], column[there]), 1)
# The busiest 3% of the cells share the darkest color. It stands for as many trips on both maps: for the fewer of the two.
most = min((np.quantile(band[band > 0], 0.97, method="higher") for band in cells if band.any()), default=1)
path = curio_output_file("where-trips-start-and-end.tif")
with rasterio.open(path, "w", driver="GTiff", height=shape[0], width=shape[1], count=2, dtype="float32", nodata=0, compress="deflate",
                   crs=crs, transform=rasterio.transform.from_origin(west, north, size, size)) as raster:
    raster.write((cells.clip(0, most) / (matches["share"].max() if len(matches) else 1)).astype("float32"))

# Where both maps open: over all that is asked about, and over the trips' ends but for the farthest 2% on each side. A map
# of Autark can stand at a row of a table and look its way. This row is over the middle and looks down, as high as a view of
# 45 degrees needs on a map three quarters as wide as high.
corners = [queries.to_crs(crs).total_bounds, pd.concat(points).quantile([0.02, 0.98]).to_numpy().ravel()]
if np.isnan(corners).all():
    corners = [[west, south, east, north]]
(west, south), (east, north) = np.nanmin(corners, axis=0)[:2], np.nanmax(corners, axis=0)[2:]
high = 1.08 * max(north - south, (east - west) / 0.75, 1000) / (2 * np.tan(np.pi / 8))
seen_from = gpd.GeoDataFrame({"bearing": [0], "pitch": [-90]}, geometry=gpd.points_from_xy([(west + east) / 2], [(south + north) / 2], [high]), crs=crs)

""" + SAMPLE + """
# The two ends of the trips that the scatter plot draws, with the same amounts, by which a brush there lights them here.
dots, ends = amounts.assign(match=rides["match"])[turn < 1500], {}
for end in ("start", "end"):
    points = gpd.GeoSeries(gpd.points_from_xy(rides.loc[dots.index, f"{end}_lon"], rides.loc[dots.index, f"{end}_lat"]), index=dots.index, crs=4326)
    ends[f"{end}s"] = gpd.GeoDataFrame(dots, geometry=points)[np.isfinite(points.to_crs(crs).get_coordinates()).all(axis=1)]
return {"area": area, "seen_from": seen_from, "density": rasterio.open(path), "queries": queries[queries.geometry.notna()], **ends}
"""

#: What *Small maps* can have a map for, and what each map can show.
SPLITS = ["part of the day", "day", "weekday", "query"]
SHOWS = ["where its trips go", "where its trips come from"]
SIDE_BY_SIDE = f"""\
import geopandas as gpd
import numpy as np
import pandas as pd

trips, matches, queries = [!! input_0:trips !!], [!! input_0:matches !!], [!! input_0:queries !!]
places, area, about = [!! input_1:places !!], [!! input_1:area !!], [!! input_1:about !!]["name"].iloc[0]
crs = area.estimate_utm_crs()
for end in ("start", "end"):
    points = gpd.GeoSeries(gpd.points_from_xy(matches[f"{{end}}_lon"], matches[f"{{end}}_lat"]), crs=4326).to_crs(crs).get_coordinates()
    points = points.where(np.isfinite(points))  # the city's zone has no place for some
    matches = matches.assign(**{{f"{{end}}_x": points["x"].to_numpy(), f"{{end}}_y": points["y"].to_numpy()}})
asked = matches[matches["query"] == about]

# One grid for every small map, a square of 120 by 120 cells. It holds the ends of the trips asked about and those of every
# query, but for the farthest 2% on each side.
corners = []
for held in (asked, matches):
    if len(held):
        corners.append([np.nanquantile(np.r_[held[f"start_{{axis}}"], held[f"end_{{axis}}"]], share) for share in (0.02, 0.98) for axis in "xy"])
corners = np.array(corners or [area.to_crs(crs).total_bounds])
low, high = corners[:, :2].min(axis=0), corners[:, 2:].max(axis=0)
side = max(*(high - low), 1000)
(west, south), size = (low + high - side) / 2, side / 120

# What there is a map for: each part of the day, each of the first 14 days, each weekday, and each query.
first_day = trips["started"].dt.normalize().min()
days = pd.date_range(first_day, min(trips["started"].max(), first_day + pd.Timedelta(days=13))) if len(trips) else []
more = len(trips) > 0 and trips["started"].max() >= first_day + pd.Timedelta(days=14)
splits = {{
    "part of the day": (asked, asked["started"].dt.hour // 4, [f"{{hour}}:00 to {{hour + 3}}:59" for hour in range(0, 24, 4)]),
    "day": (asked, (asked["started"].dt.normalize() - first_day).dt.days, [f"{{day:%a}} {{day.day}} {{day:%b}}" for day in days]),
    "weekday": (asked, asked["started"].dt.dayofweek, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]),
    "query": (matches, matches["number"] - 1, queries["query"].tolist()),
}}

# For each map, the cells that hold trips, and how many of its trips start in each hour. The trips that start in the place
# are counted where they end, and those that end there where they start. An end that a query does not ask about has no number.
share, shown = (trips["share"].iloc[0], trips["shown"].iloc[0]) if len(trips) else (1, "{NONE_PASSES}")
asks = queries.set_index("query")["counts"]
maps, cells, hours, number = [], [], [], 0
for split, (held, of, names) in splits.items():
    for show, here, end, of_one, other in (("where its trips go", "starts_here", "end", "start", "where its trips come from"), ("where its trips come from", "ends_here", "start", "end", "where its trips go")):
        rows = held.assign(map=of + number, hour=held["started"].dt.hour)[held[here] & (of < len(names))]
        rows["x"], rows["y"] = (rows[f"{{end}}_x"] - west) // size, (rows[f"{{end}}_y"] - south) // size
        inside = rows["x"].between(0, 119) & rows["y"].between(0, 119)
        cells.append(rows[inside].groupby(["map", "x", "y"], as_index=False).size().astype(int))
        first = pd.Series([4 * part if split == "part of the day" else 0 for part in range(len(names))])
        last = first + (3 if split == "part of the day" else 23)
        every = pd.MultiIndex.from_tuples([(number + at, hour) for at in range(len(names)) for hour in range(first[at], last[at] + 1)], names=["map", "hour"])
        asked_for = asks.loc[names if split == "query" else [about] * len(names)].isin(["either", of_one]).to_numpy()
        counts = rows.groupby(["map", "hour"]).size().reindex(every, fill_value=0).rename("trips").reset_index()
        hours.append(counts[counts["map"].isin(number + np.flatnonzero(asked_for))])
        whose = "Each query" if split == "query" else about
        says = f"{{whose}}: where the trips that {{of_one}} there {{end}}, and how many by the hour they start, {{shown}}{{', the first 14 days' if split == 'day' and more else ''}}"
        if not asked_for.any():
            says = f"{{whose}}: only the trips that {{end}} there are asked for. Under Show, choose {{other}}"
        maps.append(pd.DataFrame({{"map": range(number, number + len(names)), "split": split, "show": show, "place": range(len(names)), "of": len(names), "name": names, "first": first, "last": last, "says": says}}))
        number += len(names)

# One trip in the file stands for several.
maps, cells, hours = (pd.concat(rows, ignore_index=True) for rows in (maps, cells, hours))
maps["trips"] = (maps["map"].map(hours.groupby("map")["trips"].sum()) / share).round()
hours["trips"] = (hours["trips"] / share).round().astype(int)
maps = maps.assign(key=maps["split"] + ", " + maps["show"] + ", " + maps["place"].astype(str), about=about, shown=shown)

# The outlines of the places, to 20 metres, in cells.
shapes = places.to_crs(crs).geometry.dropna().make_valid().clip_by_rect(west, south, west + side, south + side)
shapes = shapes[~shapes.is_empty].simplify(20).explode(ignore_index=True)
outlines = shapes[shapes.geom_type == "Polygon"].exterior.get_coordinates().rename_axis("shape").reset_index()
outlines["x"], outlines["y"] = ((outlines["x"] - west) / size).round(1), ((outlines["y"] - south) / size).round(1)
return maps, cells.rename(columns={{"size": "count"}}), hours, outlines.assign(order=outlines.groupby("shape").cumcount())
"""

# ---------------------------------------------------------------------------
# The maps
# ---------------------------------------------------------------------------

#: The line around the area goes first and does not show: a map keeps of its other layers what lies in the box of the first one.
AREA = {"dataRef": "area", "isSkip": True, "title": "The area shown"}
#: The queries' colors on a map, by their numbers, as text.
BY_QUERY = {"getFnv": "number", "getFnvType": "categorical", "colorMapDomain": [str(n) for n in range(1, len(QUERIES) + 1)], "colorMapCategoryColors": QUERIES}
SIDE_BY_SIDE_MAPS = {"type": "horizontal", "gap": 8}


def a_map(layers: list, **more) -> dict:
    return {**more, "basemap": {"source": "osmLight"}, "highlightColor": LIT, "layerRefs": [AREA, *layers]}


QUERY_MAP = {"map": a_map([
    {"dataRef": "places", "title": "Places", "color": "#8fa3b8", "opacity": 0.25, "stroke": "#5f7387", "isPick": True, "selectFields": ["place"]},
    {"dataRef": "regions", "title": "Regions", "color": LIT, "opacity": 0.15, "stroke": LIT},
    {"dataRef": "arrows", "title": "Arrows", "color": LIT, "width": 60},
    # From *By place*, on the second circle: what the last run asked about. A legend would name the queries by their numbers.
    {"dataRef": "input_1_2", "title": "What is asked about", **BY_QUERY, "width": 130},
], showUi={"legend": False})}


#: The color of a place with no number.
NO_NUMBER = "#8d98a5"


def place_map(view: str, layer: dict, outlines: dict) -> dict:
    """The places by one number. *By place* comes in on the second circle: the places, those with too few trips, and the
    outlines of what is asked about, which are the second and the third table of that circle."""
    return a_map([
        {"dataRef": "[!! input_1 !!]", **layer, "getFnvType": "quantitative", "opacity": 0.8, "stroke": "#ffffff", "isPick": True, "selectFields": ["place"]},
        {"dataRef": "input_1_1", "title": "Too few trips to say", "color": NO_NUMBER, "opacity": 0.45, "stroke": "#ffffff"},
        {"dataRef": "input_1_2", "title": "What is asked about", **outlines, "width": 70},
    ], id=view)


PLACE_MAPS = {
    "layout": SIDE_BY_SIDE_MAPS,
    "map": [
        place_map("balance", {"title": "Its trips that start there (%). 50: as many end there", "getFnv": START_SHARE, "colorMapInterpolator": "interpolateRdBu", "colorMapRange": [0, 100], "legend": True}, BY_QUERY),
        # A measure can have no number at all, such as the tips of a city that records none. Autark then draws the layer in its
        # own color, and refuses one that has the legend. A map shows the legend of its last layer colored by value, so this
        # layer is the only one, and the outlines are in one color.
        place_map("measure", {"title": "[!! measure !!]", "getFnv": "[!! measure !!]", "colorMapInterpolator": "interpolateOranges", "isColorMap": True, "color": NO_NUMBER}, {"color": LIT}),
    ],
}


def ends_map(table: str, band: int, title: str, color: str) -> dict:
    """One of the two maps: a band of the raster, which has every trip, and one end of the sampled trips as dots, twice. Over
    the raster the dots would tint its colors, so they are off until the map's own menu of layers shows them, with the raster
    or without it. A brush lights the last layer, which draws nothing else. A map opens on all that its layers hold, and from
    there what is asked about would be a fifth of it. So both open where *Starts and ends* says."""
    dots = {"dataRef": table, "pointSize": 45, "selectFields": ["match"]}
    return a_map([
        {"dataRef": "density", "title": title, "getFnv": f"band_{band}", "colorMapInterpolator": "interpolateYlOrRd", "legend": True},
        {"dataRef": "queries", "title": "What is asked about", **BY_QUERY, "width": 60},
        {**dots, "title": "Dots: up to 1,500 trips of each query", "color": color, "opacity": 0.5, "isSkip": True},
        {**dots, "title": "Trips lit from a chart", "color": LIT, "opacity": 0, "isPick": True},
    ], id=table, camera={"standAt": {"dataRef": "seen_from", "direction": {"bearing": "bearing", "pitch": "pitch"}}})


END_MAPS = {
    "layout": SIDE_BY_SIDE_MAPS,
    "map": [ends_map("starts", 1, "Trips that start in a cell. Darkest: that many or more", STARTS), ends_map("ends", 2, "Trips that end in a cell. Darkest: that many or more", ENDS)],
}

# ---------------------------------------------------------------------------
# The charts. A dashboard shows their text at about two thirds of its size.
# ---------------------------------------------------------------------------

VEGA = "https://vega.github.io/schema/vega-lite/v6.json"
CONFIG = {
    "view": {"stroke": None},
    "axis": {"labelFontSize": 13, "titleFontSize": 13, "titleFontWeight": 400, "labelColor": SOFT, "titleColor": SOFT, "gridColor": "#ececee", "domainColor": "#c9c9cf", "tickColor": "#c9c9cf"},
}
QUERY_COLOR = {"field": "number", "type": "nominal", "legend": None, "scale": {"domain": list(range(1, len(QUERIES) + 1)), "range": QUERIES}}
END_COLOR = {"field": "of", "type": "nominal", "legend": None, "scale": {"domain": ["start there", "end there"], "range": [STARTS, ENDS]}}


def at(field: str) -> dict:
    """A place on a chart, in pixels, that its rows hold."""
    return {"field": field, "type": "quantitative", "scale": None, "axis": None}


def key(table: str, width: int, columns: int = 0, height: int = 16, left: int = 0) -> dict:
    """The queries' names beside their colors, from the table that holds them, from *left* of the plot below: in *columns*, or
    in one row, where each has the room its name needs, or its share of it. It stands in for a legend, whose colors would
    follow the queries that a brush leaves."""
    if columns:
        places = [
            {"joinaggregate": [{"op": "count", "as": "queries"}]}, {"calculate": f"{width} / {columns}", "as": "room"},
            {"calculate": f"((datum.number - 1) % {columns}) * datum.room - {left}", "as": "left"},
            {"calculate": f"8 + min(17, {height} / ceil(datum.queries / {columns})) * floor((datum.number - 1) / {columns})", "as": "top"},
        ]
    else:
        places = [
            {"calculate": "36 + 7 * length(datum.query)", "as": "needs"}, {"joinaggregate": [{"op": "sum", "field": "needs", "as": "all"}]},
            {"calculate": f"datum.needs * min(1, {width} / datum.all)", "as": "room"},
            {"window": [{"op": "sum", "field": "room", "as": "right"}], "sort": [{"field": "number"}]},
            {"calculate": f"datum.right - datum.room - {left}", "as": "left"}, {"calculate": "8", "as": "top"},
        ]
    return {
        "data": {"name": table}, "width": width - left, "height": height, "transform": places,
        "encoding": {"x": at("left"), "y": at("top"), "tooltip": {"field": "query", "type": "nominal", "title": "Query"}},
        "layer": [
            {"mark": {"type": "square", "size": 110, "opacity": 1, "xOffset": 6}, "encoding": {"color": QUERY_COLOR}},
            {"mark": {"type": "text", "align": "left", "dx": 17, "fontSize": 13, "color": INK, "limit": {"expr": "datum.room - 20"}}, "encoding": {"text": {"field": "query", "type": "nominal"}}},
        ],
    }


def says(expression: str, table: str, width: int, *before: dict, left: int = 0, **mark) -> dict:
    """A line of text over a chart, from *left* of the plot below, made from the first row of a table by an *expression*."""
    return {
        "data": {"name": table}, "width": width - left, "height": 15,
        "transform": [*before, {"window": [{"op": "row_number", "as": "row"}]}, {"filter": "datum.row === 1"}, {"calculate": expression, "as": "says"}],
        "mark": {"type": "text", "align": "left", "fontSize": 12, "color": SOFT, "limit": width, **mark},
        "encoding": {"x": {"value": -left}, "text": {"field": "says", "type": "nominal"}},
    }


HEADING = {"fontSize": 14, "fontWeight": 600, "color": INK}
#: An axis of amounts: thousands as 20k, and what is under one as it is, never as 500m. One with no value would write 0.000000.
AMOUNT_LABELS = "!datum.value ? '0' : abs(datum.value) < 1000 ? format(datum.value, ',~f') : format(datum.value, '~s')"


def lone_points(x: str, y: str, groups: list, *after: dict, **mark) -> dict:
    """A dot for each value of a line that has none beside it, which a line does not show. *after* goes on from the lines' own rows."""
    beside = [{"op": op, "field": y, "as": side} for op, side in (("lag", "before"), ("lead", "after"))]
    return {
        "transform": [*after, {"window": beside, "sort": [{"field": x}], "groupby": groups}, {"filter": f"isValid(datum['{y}']) && !isValid(datum.before) && !isValid(datum.after)"}],
        "mark": {"type": "point", "filled": True, "size": 45, "opacity": 1, **mark},
    }

# --- What trips are like -----------------------------------------------------

#: The menus of the chart, as its document names them: each is a column's own name.
AMOUNT, ACROSS, UP = "[!! amount !!]", "[!! across !!]", "[!! up !!]"
PANE_WIDTH, PANE_HEIGHT, PANES_WIDTH = 246, 139, 594
#: An upright axis has its title over it, from left to right.
OVER = {"titleAngle": 0, "titleAlign": "left", "titleAnchor": "end", "titleBaseline": "bottom", "titleX": -34, "titleY": -7}
#: How many trips of a query each bar has, as a share of those of the query that are counted.
SHARES = [
    {"aggregate": [{"op": "count", "as": "trips"}], "groupby": ["number", "from", "to"]},
    {"joinaggregate": [{"op": "sum", "field": "trips", "as": "of"}], "groupby": ["number"]},
    {"calculate": "datum.trips / datum.of", "as": "share"},
    {"calculate": "(datum.from + datum.to) / 2", "as": "middle"},
    {"impute": "share", "key": "middle", "value": 0, "groupby": ["number"]},
]
BARS = {
    "data": {"name": "input_1"}, "width": PANE_WIDTH, "height": PANE_HEIGHT,
    "transform": [{"filter": f"isValid(datum['{AMOUNT}'])"}, {"bin": {"maxbins": "[!! bars !!]"}, "field": AMOUNT, "as": ["from", "to"]}],
    "encoding": {
        "x": {"field": "middle", "type": "quantitative"},
        "y": {"field": "share", "type": "quantitative", "title": "share of each query's trips", "axis": {"format": "~%", "tickCount": 4, **OVER}},
        "color": QUERY_COLOR,
    },
    "layer": [
        {
            "data": {"name": "input_0"},
            "transform": [{"aggregate": [{"op": "max", "field": AMOUNT, "as": AMOUNT}]}],
            "params": [{"name": "stretch", "select": {"type": "interval", "encodings": ["x"]}}],
            "mark": {"type": "rule", "opacity": 0},
            "encoding": {"x": {"field": AMOUNT, "type": "quantitative", "title": AMOUNT, "axis": {"format": ",~f"}}, "y": {"value": 0}, "color": {"value": INK}},
        },
        {"transform": SHARES, "mark": {"type": "line", "interpolate": "step", "strokeWidth": 1.5, "opacity": 0.25}},
        {"transform": [{"filter": {"param": "box"}}, *SHARES], "mark": {"type": "line", "interpolate": "step", "strokeWidth": 2}},
    ],
}
POINTS = {
    "data": {"name": "input_0"}, "width": PANE_WIDTH, "height": PANE_HEIGHT,
    "transform": [{"filter": f"isValid(datum['{ACROSS}']) && isValid(datum['{UP}'])"}],
    "encoding": {
        "x": {"field": ACROSS, "type": "quantitative", "title": ACROSS, "axis": {"format": ",~f"}},
        "y": {"field": UP, "type": "quantitative", "title": UP, "axis": {"format": ",~f", "tickCount": 5, **OVER}},
    },
    "layer": [
        {"params": [{"name": "box", "select": {"type": "interval"}}], "mark": {"type": "circle", "size": 10, "opacity": 0.12, "color": "#8b8b95"}},
        {"transform": [{"filter": {"param": "stretch"}}], "mark": {"type": "circle", "size": 14, "opacity": 0.5}, "encoding": {"color": QUERY_COLOR}},
    ],
}
AMOUNT_PANES = {
    "$schema": VEGA,
    "vconcat": [
        key("input_2", PANES_WIDTH, left=34),
        {"hconcat": [BARS, POINTS], "spacing": 26},
        says(f"'Drag over either to light those trips on the maps. The farthest 1% is left out.' + (test(/fare|tip/, '{AMOUNT} {ACROSS} {UP}') && datum.currency ? ' Money: ' + datum.currency + '.' : '')",
             "input_2", PANES_WIDTH, left=34),
    ],
    "spacing": 8,
    "config": CONFIG,
}
AMOUNT_MENUS = [
    menu("amount", "Amount, on the left", "minutes", AMOUNTS),
    {"name": "bars", "type": "number", "label": "Bars, at the most", "default": 30, "options": {"min": 2, "max": 200, "step": 1}},
    menu("across", "Across, on the right", "hour of the day", AMOUNTS),
    menu("up", "Up, on the right", "minutes", AMOUNTS),
]

# --- Places compared ---------------------------------------------------------

ORDERS = ["the fewest starts for 100 ends", "the most trips"]
MOST_TRIPS = f"order === '{ORDERS[1]}'"
SHOWN_PLACES, ROW = 19, 17
RATIO_WIDTH, COUNT_WIDTH, NAMES_WIDTH, PLACES_WIDTH = 110, 66, 134, 326
LIT_ROW = {"test": "datum.interacted === '1'"}
SHORT = f"!isValid(datum['{BALANCE}']) || datum['{BALANCE}'] < 75"
PLACE_ROW = {"field": "place", "type": "nominal", "sort": {"field": "by", "op": "min"}, "title": None}
#: The places that the chart ranks, and their order: by their trips all that have one, or by their number the 40 of those with one
#: where most trips end.
RANKED = [
    {"filter": f"{MOST_TRIPS} ? datum['trips that start'] + datum['trips that end'] > 0 : isValid(datum['{BALANCE}'])"},
    {"window": [{"op": "rank", "as": "busy"}], "sort": [{"field": "trips that end", "order": "descending"}]},
    {"calculate": f"{MOST_TRIPS} ? -(datum['trips that start'] + datum['trips that end']) : datum['{BALANCE}']", "as": "by"},
    {"filter": f"{MOST_TRIPS} || datum.busy <= 40"},
    {"window": [{"op": "row_number", "as": "row"}], "sort": [{"field": "by"}]},
    {"filter": f"datum.row <= {SHOWN_PLACES}"},
]
#: The places that are lit, in one row, or any one of them while none is: a double click on a map adds a place to those it has lit.
PICKED_PLACES = [
    {"calculate": "datum.interacted === '1' ? 1 : 0", "as": "lit"},
    {"joinaggregate": [{"op": "sum", "field": "lit", "as": "picked"}]},
    {"window": [{"op": "row_number", "as": "turn"}]},
    {"filter": "datum.lit || (datum.picked === 0 && datum.turn === 1)"},
    {"calculate": f"datum.place + ': ' + format(datum['trips that start'], ',.0f') + ' start, ' + format(datum['trips that end'], ',.0f') + ' end, ' + (isValid(datum['{BALANCE}']) ? format(datum['{BALANCE}'], '.0f') + ' for every 100' : 'too few to say')", "as": "alone"},
    {"calculate": f"datum.place + ' ' + (isValid(datum['{BALANCE}']) ? format(datum['{BALANCE}'], '.0f') : '(too few)')", "as": "beside"},
    {"aggregate": [{"op": "values", "as": "places"}]},
]
PLACE_TIPS = [
    {"field": "place", "type": "nominal", "title": "Place"},
    {"field": "trips that start", "type": "quantitative", "title": "Trips that start there", "format": ",.0f"},
    {"field": "trips that end", "type": "quantitative", "title": "Trips that end there", "format": ",.0f"},
    {"field": BALANCE, "type": "quantitative", "title": "Starts for every 100 ends", "format": ".0f"},
]


def pick_a_row(name: str) -> dict:
    """What takes a click on a row, as high as the row and as wide as the pane."""
    return {
        "name": name,
        "mark": {"type": "rect", "opacity": 0, "cursor": "pointer"},
        "encoding": {"x": {"value": 0}, "x2": {"value": "width"}, "tooltip": PLACE_TIPS},
    }


PLACES_COMPARED = {
    "$schema": VEGA,
    "params": [
        {"name": "order", "value": "[!! order !!]"},
        {"name": "pick", "select": {"type": "point", "fields": ["place"]}, "views": ["ratios", "counts"]},
    ],
    "vconcat": [
        says("'Trips that start for every 100 that end'", "input_0", PLACES_WIDTH, left=NAMES_WIDTH, **HEADING),
        says(f"{MOST_TRIPS} && datum.busiest > 0 ? 'The places with the most trips' : !datum.known ? 'No place has enough trips to say' : datum.known > 40 ? 'The lowest of the 40 places where most trips ended' : (datum.known > {SHOWN_PLACES} ? 'The lowest of the ' : 'The ') + datum.known + (datum.known === 1 ? ' place' : ' places') + ' with enough trips to say'", "input_0", PLACES_WIDTH,
             {"calculate": "datum['trips that start'] + datum['trips that end']", "as": "either"}, {"joinaggregate": [{"op": "valid", "field": BALANCE, "as": "known"}, {"op": "max", "field": "either", "as": "busiest"}]}, left=NAMES_WIDTH),
        {
            "spacing": 14,
            "hconcat": [
                {
                    "width": RATIO_WIDTH, "height": {"step": ROW}, "transform": RANKED,
                    "encoding": {"y": {**PLACE_ROW, "axis": {"labelLimit": 128, "ticks": False, "domain": False, "labelFontSize": 12, "labelPadding": 6}}},
                    "layer": [
                        {
                            "mark": {"type": "bar", "height": 11, "cornerRadiusEnd": 3},
                            "encoding": {
                                "x": {"field": BALANCE, "type": "quantitative", "title": None, "axis": {"tickCount": 3, "labelFontSize": 12, "labelOverlap": True}},
                                "color": {"condition": {**LIT_ROW, "value": LIT}, "value": STARTS},
                            },
                        },
                        {"mark": {"type": "rule", "strokeDash": [6, 4], "strokeWidth": 1.5, "color": SOFT}, "encoding": {"x": {"datum": 100}, "y": {"value": 0}, "y2": {"value": "height"}}},
                        # The number stands at the end of a short bar, and at the foot of a long one, where the line at 100 leaves it free.
                        {
                            "transform": [{"calculate": f"{SHORT} ? datum['{BALANCE}'] || 0 : 0", "as": "stands"}, {"calculate": f"isValid(datum['{BALANCE}']) ? format(datum['{BALANCE}'], '.0f') : 'too few'", "as": "told"}],
                            "mark": {"type": "text", "fontSize": 12, "align": "left", "dx": 4},
                            "encoding": {
                                "x": {"field": "stands", "type": "quantitative"}, "text": {"field": "told", "type": "nominal"},
                                "color": {"condition": {"test": SHORT, "value": INK}, "value": "#ffffff"},
                            },
                        },
                        pick_a_row("ratios"),
                    ],
                },
                {
                    "width": COUNT_WIDTH, "height": {"step": ROW}, "transform": RANKED,
                    "encoding": {"y": {**PLACE_ROW, "axis": None}},
                    "layer": [
                        {"mark": {"type": "rule", "strokeWidth": 2, "color": "#c9c9cf"}, "encoding": {"x": {"field": "trips that start", "type": "quantitative", "title": None, "axis": {"tickCount": 2, "labelExpr": AMOUNT_LABELS, "labelFontSize": 12, "labelOverlap": True, "labelSeparation": 10}}, "x2": {"field": "trips that end"}}},
                        *(
                            {"mark": {"type": "circle", "size": 55, "opacity": 1, "color": color}, "encoding": {"x": {"field": field, "type": "quantitative"}}}
                            for field, color in (("trips that start", STARTS), ("trips that end", ENDS))
                        ),
                        *(
                            {"transform": [{"filter": "datum.row === 1"}], "mark": {"clip": False, **mark}, "encoding": {"x": {"value": x}, "y": {"value": -9}}}
                            for word, color, x in (("start", STARTS, 0), ("end", ENDS, 40))
                            for mark, x in (({"type": "circle", "size": 55, "opacity": 1, "color": color}, x), ({"type": "text", "align": "left", "fontSize": 12, "color": SOFT, "text": word}, x + 7))
                        ),
                        pick_a_row("counts"),
                    ],
                },
            ],
        },
        says("datum.places[0].picked === 0 ? 'Click a bar, or double-click a map, to find a place.' : length(datum.places) === 1 ? datum.places[0].alone : join(pluck(datum.places, 'beside'), ', ') + ' for every 100'",
             "input_0", PLACES_WIDTH, *PICKED_PLACES, left=NAMES_WIDTH, color=INK),
    ],
    "spacing": 4,
    "config": CONFIG,
}

# --- By hour of the day ------------------------------------------------------

HOUR_PANE, HOUR_HEIGHT, HOUR_COLUMNS = 228, 90, 5


def said_above(column: str, y: int, **mark) -> dict:
    """A line of text over a pane of By hour of the day, from a column of its rows."""
    return {
        "transform": [{"filter": "datum.hour === 0 && datum.of === 'start there'"}],
        "mark": {"type": "text", "align": "left", "baseline": "bottom", "clip": False, "dx": 14, "fontSize": 12.5, "color": SOFT, "limit": HOUR_PANE - 14, **mark},
        "encoding": {"x": {"value": 0}, "y": {"value": y}, "text": {"field": column, "type": "nominal"}},
    }


BY_HOUR = {
    "$schema": VEGA,
    "vconcat": [
        {
            "width": 1300, "height": 16, "data": {"name": "input_2"},
            "transform": [{"filter": "datum.number === 1"}],
            "encoding": {"y": {"value": 8}},
            "layer": [
                {"transform": [{"calculate": "'Trips by the hour they start, ' + datum.shown + (datum.share < 1 ? ', estimated from 1 trip in ' + format(1 / datum.share, ',.3~r') : '')", "as": "says"}], "mark": {"type": "text", "align": "left", "limit": 1060, **HEADING}, "encoding": {"x": {"value": 0}, "text": {"field": "says", "type": "nominal"}}},
                *(layer for word, color, x in (("start there", STARTS, 1080), ("end there", ENDS, 1190)) for layer in (
                    {"mark": {"type": "square", "size": 110, "opacity": 1, "color": color}, "encoding": {"x": {"value": x}}},
                    {"mark": {"type": "text", "align": "left", "fontSize": 13, "color": INK, "text": word}, "encoding": {"x": {"value": x + 11}}},
                )),
            ],
        },
        {
            "facet": {"field": "query", "type": "nominal", "sort": {"field": "number", "op": "min"},
                      "header": {"title": None, "labelAnchor": "start", "labelFontSize": 13.5, "labelFontWeight": 600, "labelColor": INK, "labelLimit": HOUR_PANE, "labelPadding": 2}}, "columns": HOUR_COLUMNS, "spacing": {"row": 14, "column": 10},
            "resolve": {"scale": {"y": "independent"}, "axis": {"x": "independent"}},
            "spec": {
                "width": HOUR_PANE, "height": HOUR_HEIGHT,
                "encoding": {"x": {"field": "hour", "type": "quantitative", "title": None, "scale": {"domain": [0, 23]}, "axis": {"values": [0, 6, 12, 18, 23], "grid": False}}},
                "layer": [
                    {"mark": {"type": "line", "strokeWidth": 2}, "encoding": {"y": {"field": "trips", "type": "quantitative", "title": None, "axis": {"tickCount": 3, "labelExpr": AMOUNT_LABELS}}, "color": END_COLOR}},
                    {**lone_points("hour", "trips", ["number", "of"]), "encoding": {"y": {"field": "trips", "type": "quantitative"}, "color": END_COLOR}},
                    {
                        "transform": [{"pivot": "of", "value": "trips", "groupby": ["hour", "query"]}],
                        "mark": {"type": "rule", "strokeWidth": 8, "opacity": 0},
                        "encoding": {"tooltip": [
                            {"field": "query", "type": "nominal", "title": "Query"}, {"field": "hour", "type": "quantitative", "title": "Hour"},
                            {"field": "start there", "type": "quantitative", "title": "Trips that start there", "format": ",.0f"}, {"field": "end there", "type": "quantitative", "title": "Trips that end there", "format": ",.0f"}]},
                    },
                    {"transform": [{"filter": "datum.hour === 0 && datum.of === 'start there'"}], "mark": {"type": "square", "size": 90, "opacity": 1, "clip": False}, "encoding": {"x": {"value": 5}, "y": {"value": -27}, "color": QUERY_COLOR}},
                    said_above("says", -20),
                    said_above("balance", -5),
                ],
                "resolve": {"scale": {"color": "independent"}},
            },
        },
    ],
    "spacing": 6,
    "config": CONFIG,
}

# --- Through the days --------------------------------------------------------

#: What the series can show: how it is worked out from the sums of a step, and whether it is money. What no trip has on record is no
#: zero.
SERIES = {
    "trips": ("datum.trips", False), "trips under way": ("datum['under way'] / datum.hours", False),
    "fares": ("datum.trips && !datum['with a fare'] ? null : datum.fares", True), "tips": ("datum.trips && !datum['with a tip'] ? null : datum.tips", True),
    "fares and tips": ("datum.trips && !datum['with a fare'] && !datum['with a tip'] ? null : datum.fares + datum.tips", True),
    "fare a trip": ("datum.fares / datum['with a fare']", True), "tip a trip": ("datum.tips / datum['with a tip']", True),
    "fare a km": ("datum['fares by distance'] / datum['kilometres by fare']", True), "tip a km": ("datum['tips by distance'] / datum['kilometres by tip']", True),
    "km a trip": ("datum.kilometres / datum['with a distance']", False), "minutes a trip": ("datum.minutes / datum['with a time']", False),
    "km an hour": ("60 * datum['kilometres by time'] / datum['minutes by distance']", False),
}
#: The sums of each hour that *By time* hands on.
SUMS = ["trips", "under way", "fares", "tips", "kilometres", "minutes", "with a fare", "with a tip", "with a distance", "with a time",
        "fares by distance", "kilometres by fare", "tips by distance", "kilometres by tip", "kilometres by time", "minutes by distance"]
STEPS = {"hour": 1, "3 hours": 3, "6 hours": 6, "day": 24}
DAYS_PANE, DAYS_HEIGHT, DAYS_WIDTH = 246, 95, 286
MONEY = " || ".join(f"show === '{name}'" for name, (_, money) in SERIES.items() if money)
THROUGH_THE_DAYS = {
    "$schema": VEGA,
    "params": [
        {"name": "show", "value": "[!! show !!]"}, {"name": "step", "value": "[!! step !!]"},
        {"name": "long", "expr": f"{{{', '.join(f'{name!r}: {hours}' for name, hours in STEPS.items())}}}[step]"},
    ],
    "vconcat": [
        says(f"show === 'trips under way' && step !== 'hour' ? 'Under way an hour, mean of each ' + step : upper(slice(show, 0, 1)) + slice(show, 1) + ' in each ' + step + (({MONEY}) && datum.currency ? ', ' + datum.currency : '')", "input_2", DAYS_WIDTH, left=36, **HEADING),
        key("input_2", DAYS_WIDTH, columns=2, height=50, left=36),
        {
            "data": {"name": "input_1"},
            "transform": [
                {"calculate": "toDate(datum.at)", "as": "when"},
                {"calculate": "datetime(year(datum.when), month(datum.when), date(datum.when), floor(hours(datum.when) / long) * long)", "as": "from"},
                {"aggregate": [{"op": "count", "as": "hours"}, *({"op": "sum", "field": name, "as": name} for name in SUMS)], "groupby": ["number", "of", "from"]},
                {"calculate": " : ".join(f"show === '{name}' ? {how}" for name, (how, _) in SERIES.items()) + " : null", "as": "value"},
                {"calculate": "isFinite(datum.value) ? datum.value : null", "as": "value"},
                {"lookup": "number", "from": {"data": {"name": "input_2"}, "key": "number", "fields": ["query"]}},
            ],
            "facet": {"field": "of", "type": "nominal", "sort": ["start there", "end there"], "header": {"title": None, "labelFontSize": 13, "labelFontWeight": 600, "labelColor": INK, "labelAnchor": "start", "labelPadding": 3}},
            "columns": 1, "spacing": 8,
            "spec": {
                "width": DAYS_PANE, "height": DAYS_HEIGHT,
                "layer": [{"mark": {"type": "line", "strokeWidth": 1.8, "invalid": "break-paths-show-path-domains"}}, lone_points("from", "value", ["number", "of"])],
                "encoding": {
                    "x": {"field": "from", "type": "temporal", "title": "when the trip starts", "axis": {"tickCount": 4, "format": "%-d %b", "grid": False, "labelOverlap": True}},
                    "y": {"field": "value", "type": "quantitative", "title": None, "axis": {"tickCount": 4, "labelExpr": AMOUNT_LABELS}},
                    "color": QUERY_COLOR,
                    "tooltip": [{"field": "query", "type": "nominal", "title": "Query"}, {"field": "from", "type": "temporal", "title": "From", "format": "%a %-d %b, %-H:%M"}, {"field": "value", "type": "quantitative", "title": "[!! show !!]", "format": ",.4~r"}],
                },
            },
        },
    ],
    "spacing": 8,
    "config": CONFIG,
}
SERIES_MENUS = [menu("show", "Show", "trips", [*SERIES]), menu("step", "In each", "day", [*STEPS])]

# --- Small maps --------------------------------------------------------------

#: Where each small map lies: in one row or in two, whichever draws them larger, its name above it and its hours below, as tall as
#: the room there lets them be.
IN_PLACE = [
    {"filter": "datum.split === '[!! split !!]' && datum.show === '[!! show !!]'"},
    {"calculate": "min(width / datum.of - 14, height - 93)", "as": "one"},
    {"calculate": "min(width / ceil(datum.of / 2) - 14, height / 2 - 82)", "as": "two"},
    {"calculate": "datum.one >= datum.two ? 1 : 2", "as": "rows"},
    {"calculate": "max(datum.one, datum.two)", "as": "side"},
    {"calculate": "datum.side / 120", "as": "cell"},
    {"calculate": "min((height - 22) / datum.rows - datum.side - 39, 110)", "as": "tall"},
    {"calculate": "ceil(datum.of / datum.rows)", "as": "columns"},
    {"calculate": "(datum.place % datum.columns) * width / datum.columns", "as": "left"},
    {"calculate": "40 + floor(datum.place / datum.columns) * (height - 22) / 2", "as": "top"},
    {"calculate": "datum.left + datum.side", "as": "right"},
    {"calculate": "datum.top + datum.side", "as": "bottom"},
]
#: What a table of cells, of hours or of outlines takes from the table of the maps, by the number of a map or by its key.
OF_A_MAP = ["split", "show", "place", "of", "first", "last"]


def of_a_map(key: str) -> dict:
    return {"lookup": key, "from": {"data": {"name": "input_0"}, "key": key, "fields": OF_A_MAP}}


def written(field: str, x: str, y: str, **mark) -> dict:
    return {"mark": {"type": "text", "align": "left", "fontSize": 12.5, "color": SOFT, **mark}, "encoding": {"x": at(x), "y": at(y), "text": {"field": field, "type": "nominal"}}}


SMALL_MAPS = {
    "$schema": VEGA,
    "layer": [
        {
            "transform": IN_PLACE,
            "layer": [
                {"mark": {"type": "rect", "color": "#eef1f5"}, "encoding": {"x": at("left"), "x2": {"field": "right"}, "y": at("top"), "y2": {"field": "bottom"}}},
                {"transform": [{"calculate": "datum.top - 9", "as": "above"}], **written("name", "left", "above", fontWeight=600, color=INK, limit={"expr": "width / datum.columns - 8"})},
                {"transform": [{"calculate": "datum.bottom + 15 + datum.tall", "as": "below"}, {"calculate": "(datum.left + datum.right) / 2", "as": "middle"}, {"calculate": "isValid(datum.trips) ? format(datum.trips, ',.0f') + (datum.of > 7 ? '' : ' trips') : datum.of > 7 ? '' : 'not asked for'", "as": "count"}],
                 **written("count", "middle", "below", align="center", fontSize=11.5)},
                *(
                    {"transform": [{"calculate": "datum.bottom + 15 + datum.tall", "as": "below"}], **written(hour, side, "below", align=align, fontSize=11.5)}
                    for hour, side, align in (("first", "left", "left"), ("last", "right", "right"))
                ),
            ],
        },
        {
            "transform": [
                {"filter": "datum.show === '[!! show !!]'"}, {"calculate": "datum.split === '[!! split !!]' ? 0 : 1", "as": "other"},
                {"window": [{"op": "row_number", "as": "turn"}], "sort": [{"field": "other"}]}, {"filter": "datum.turn === 1"},
                {"calculate": "0", "as": "x"}, {"calculate": "9", "as": "y"},
            ],
            **written("says", "x", "y", **HEADING),
        },
        {
            "data": {"name": "input_3"},
            "transform": [
                {"calculate": "sequence(0, 14)", "as": "place"}, {"flatten": ["place"]}, {"calculate": "'[!! split !!], [!! show !!], ' + datum.place", "as": "key"},
                of_a_map("key"), *IN_PLACE, {"calculate": "datum.left + datum.x * datum.cell", "as": "px"}, {"calculate": "datum.bottom - datum.y * datum.cell", "as": "py"},
            ],
            "mark": {"type": "line", "strokeWidth": 0.7, "color": "#c5cbd3", "interpolate": "linear-closed"},
            "encoding": {"x": at("px"), "y": at("py"), "detail": [{"field": "place", "type": "nominal"}, {"field": "shape", "type": "nominal"}], "order": {"field": "order", "type": "quantitative"}},
        },
        {
            "data": {"name": "input_1"},
            "transform": [
                of_a_map("map"), *IN_PLACE, {"calculate": "datum.left + datum.x * datum.cell - 0.3", "as": "px"}, {"calculate": "datum.bottom - (datum.y + 1) * datum.cell - 0.3", "as": "py"},
                {"calculate": "datum.px + datum.cell + 0.6", "as": "px2"}, {"calculate": "datum.py + datum.cell + 0.6", "as": "py2"},
                {"calculate": "sqrt(datum.count)", "as": "depth"},
            ],
            "mark": {"type": "rect", "strokeWidth": 0},
            "encoding": {
                "x": at("px"), "x2": {"field": "px2"}, "y": at("py"), "y2": {"field": "py2"},
                "color": {"field": "depth", "type": "quantitative", "legend": None, "scale": {"scheme": {"name": "yelloworangered", "extent": [0.12, 1]}, "domainMin": 0}},
            },
        },
        {
            "data": {"name": "input_2"},
            "transform": [
                of_a_map("map"), *IN_PLACE, {"joinaggregate": [{"op": "max", "field": "trips", "as": "most"}]},
                {"calculate": "datum.left + (datum.hour - datum.first) / (datum.last - datum.first) * (datum.right - datum.left)", "as": "px"},
                {"calculate": "datum.bottom + 6 + datum.tall * (1 - datum.trips / max(datum.most, 1))", "as": "py"},
            ],
            "encoding": {"x": at("px"), "y": at("py")},
            "layer": [
                {"mark": {"type": "line", "strokeWidth": 1.8}, "encoding": {"detail": {"field": "map", "type": "nominal"}, "color": {"field": "show", "type": "nominal", "legend": None, "scale": {"domain": SHOWS, "range": [STARTS, ENDS]}}}},
                {"mark": {"type": "circle", "size": 160, "opacity": 0}, "encoding": {"tooltip": [{"field": "hour", "type": "quantitative", "title": "Hour"}, {"field": "trips", "type": "quantitative", "title": "Trips", "format": ",.0f"}]}},
            ],
        },
    ],
    "resolve": {"scale": {"color": "independent"}},
    "config": CONFIG,
}
SMALL_MENUS = [menu("split", "A map for each", "part of the day", SPLITS), menu("show", "Show", SHOWS[0], SHOWS)]

# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

GUIDE = """\
**For every 100 trips that end in a place, how many start there?** Under 100, taxis bring more people than they take away.

- **Ask about** another place.
- **Which trips**: pick days, hours or amounts.
- Drag in **What trips are like** to light those trips on the maps.
- Gray places: too few trips to say.
"""

#: The widgets that stand for a whole value of a document, written without quotes.
ALONE = ["bars"]


def document(spec: dict) -> str:
    text = json.dumps(spec, indent=2, ensure_ascii=False)
    for name in ALONE:
        text = text.replace(f'"[!! {name} !!]"', f"[!! {name} !!]")
    return text


EXPORT_CODE = "return curio_export(input_0, [!! file_name !!], part=[!! part !!])\n"
EXPORT_WIDGETS = [
    {"name": "file_name", "type": "text", "label": "File name", "default": "", "value": "trips-of-each-query.csv"},
    {"name": "part", "type": "text", "label": "Part", "default": "", "value": "matches"},
]
#: id, type, title, goal, content, its widgets.
NODES = [
    ("taxi-note", NOTE, "Where taxis start and stop", "Say what the dataflow asks and how to use it.", GUIDE, []),
    ("taxi-records", LOADING, "Trips", "Load the trips, each with its two ends, its times and its amounts.", TRIPS, dataset(TRIPS_DATA)),
    ("city-places", LOADING, "Places", "Load the places that a trip can start or end in, those asked about first, and the area that the maps show.", PLACES, dataset(PLACES_DATA)),
    ("menu-lists", PYTHON, "Menus", "List the days of the trips and the names of the places, for the menus.", MENUS, []),
    ("trips-that-pass", PYTHON, "Which trips", "Keep the trips of some days, hours and amounts.", WHICH_TRIPS, WHICH_TRIPS_WIDGETS),
    ("drawn-queries", EDITOR, "Queries", "Add to each place which end of a trip counts. Ask for trips on the map: by a place, by a region drawn on it, or by an arrow from one to another.", DRAWN, []),
    ("query-map", AUTARK, "Query map", "Draw the places, the regions and the arrows, to edit them on.", document(QUERY_MAP), []),
    ("asked-about", PYTHON, "Ask about", "Ask about one more place, or about the trips from it to another.", ASK_ABOUT, ASK_ABOUT_WIDGETS),
    ("matched-trips", MATCH, "Trips of each query", "Find the trips that each query takes, by where they start and end.", MATCH_CODE, MATCH_WIDGETS),
    ("counts-by-place", PYTHON, "By place", "Count the trips that start and that end in each place, and work out its measures.", BY_PLACE, []),
    ("place-maps", AUTARK, "Place map", "Color the places by how many of their trips start there, and by a measure of your choice.", document(PLACE_MAPS), [menu("measure", "Second map", MEASURES[0], MEASURES)]),
    ("places-compared", VEGA_LITE, "Places compared", "Rank the places by how many trips start there for every 100 that end, or by their trips.", document(PLACES_COMPARED), [menu("order", "First, the places with", ORDERS[0], ORDERS)]),
    ("counts-by-time", PYTHON, "By time", "Add up the trips of each query and their amounts, hour by hour.", BY_TIME, []),
    ("hours-of-the-day", VEGA_LITE, "By hour of the day", "Show the trips that start in each query's places beside those that end there.", document(BY_HOUR), []),
    ("through-the-days", VEGA_LITE, "Through the days", "Show the trips of each query, or their amounts, over the days.", document(THROUGH_THE_DAYS), SERIES_MENUS),
    ("amounts-of-trips", PYTHON, "Each trip", "Work out the amounts of each trip, and draw a sample of each query.", EACH_TRIP, []),
    ("amount-panes", VEGA_LITE, "What trips are like", "Show one amount of the trips as a histogram, and two of them against each other.", document(AMOUNT_PANES), AMOUNT_MENUS),
    ("trip-ends", PYTHON, "Starts and ends", "Count the trips that start and that end in each cell of a grid, and take the ends of the sample.", TRIP_ENDS, []),
    ("end-maps", AUTARK, "Where trips start and end", "Draw where the trips start beside where they end.", document(END_MAPS), []),
    ("small-map-cells", PYTHON, "Side by side", "Count the trips of each small map, cell by cell and hour by hour.", SIDE_BY_SIDE, []),
    ("small-maps", VEGA_LITE, "Small maps", "Set small maps side by side, for each part of the day, day, weekday or query.", document(SMALL_MAPS), SMALL_MENUS),
    ("matched-trips-file", EXPORT, "Export", "Write the trips of each query to a file.", EXPORT_CODE, EXPORT_WIDGETS),
]
#: From, to, in the order of each node's circles from the top: the first is input_0.
EDGES = [
    ("taxi-records", "menu-lists"), ("city-places", "menu-lists"),
    ("taxi-records", "trips-that-pass"), ("menu-lists", "trips-that-pass"),
    ("city-places", "drawn-queries"), ("drawn-queries", "query-map"), ("counts-by-place", "query-map"),
    ("drawn-queries", "asked-about"), ("menu-lists", "asked-about"),
    ("trips-that-pass", "matched-trips"), ("asked-about", "matched-trips"),
    ("matched-trips", "counts-by-place"), ("asked-about", "counts-by-place"),
    ("asked-about", "place-maps"), ("counts-by-place", "place-maps"), ("counts-by-place", "places-compared"),
    ("matched-trips", "counts-by-time"), ("counts-by-time", "hours-of-the-day"), ("counts-by-time", "through-the-days"),
    ("matched-trips", "amounts-of-trips"), ("amounts-of-trips", "amount-panes"),
    ("matched-trips", "trip-ends"), ("asked-about", "trip-ends"), ("trip-ends", "end-maps"),
    ("matched-trips", "small-map-cells"), ("asked-about", "small-map-cells"), ("small-map-cells", "small-maps"),
    ("matched-trips", "matched-trips-file"),
]
#: The views that light each other: a node, or one map of it, by its id.
LINKED = [
    ("drawn-queries", "query-map"), ("places-compared", "place-maps@balance"), ("places-compared", "place-maps@measure"),
    ("amount-panes", "end-maps@starts"), ("amount-panes", "end-maps@ends"),
]
#: The dashboard: where each pinned node stands, x, y, width and height. The page fits it into the window, so it is twice as wide as
#: high, as a window is: the note and the controls, the two pairs of maps, then the charts.
LAYOUT = {
    "taxi-note": (0, 0, 350, 262), "asked-about": (0, 272, 350, 306), "trips-that-pass": (0, 588, 350, 746),
    "place-maps": (360, 0, 1010, 662), "end-maps": (360, 672, 1010, 662),
    "hours-of-the-day": (1380, 0, 1450, 254),
    "places-compared": (1380, 264, 400, 560), "through-the-days": (1790, 264, 360, 560), "amount-panes": (2160, 264, 670, 560),
    "small-maps": (1380, 834, 1450, 500),
}
#: The size on the canvas of the nodes that the dashboard does not have, where it is not the default.
SIZES = {"drawn-queries": (640, 560), "query-map": (900, 780)}


def on_the_canvas(node_id: str, typ: str, menus: int) -> tuple:
    """A view is as large on the canvas as on its tile, less what its menus take there, 57 each: a node has them on a tab."""
    if node_id not in LAYOUT or typ not in (AUTARK, VEGA_LITE, NOTE):
        return ()
    wide, high = LAYOUT[node_id][2:]
    return wide, high - (57 * menus + 16 if menus else 0)


def build() -> dict:
    nodes = []
    for node_id, typ, title, goal, content, widgets in NODES:
        ports = {} if typ == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}
        pinned = dict(zip(("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"), LAYOUT[node_id]), dashboardPinned=True) if node_id in LAYOUT else {}
        size = SIZES.get(node_id) or on_the_canvas(node_id, typ, len(widgets))
        nodes.append({"id": node_id, "type": typ, "x": 0, "y": 0, **dict(zip(("width", "height"), size)), "content": content, **ports,
                      "goal": goal, "metadata": {"keywords": [], **({"widgets": widgets} if widgets else {})}, "title": title, **pinned})
    edges, circles = [], {}
    for source, target in EDGES:
        slot = circles[target] = circles.get(target, -1) + 1
        circle = f"in_{slot}" if slot else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    for ends in LINKED:
        (source, _, one), (target, _, other) = (end.partition("@") for end in ends)
        handles = [f"in/out@{view}" if view else "in/out" for view in (one, other)]
        edges.append({"id": f"reactflow__edge-{source}{handles[0]}-{target}{handles[1]}", "type": "Interaction", "source": source, "sourceHandle": handles[0],
                      "target": target, "targetHandle": handles[1]})
    flow = {"dataflow": {
        "categories": {"city": ["New York"], "topic": ["Mobility and streets"], "complexity": ["Advanced"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "Where do New York's taxis drop people off but rarely pick anyone up? Match Trips, the node of the Trips package, takes the trips that start or end "
            "in a place, in a region drawn on the map, or that go from one to another, and the views show where they go, at which hours, and what they are like. It is "
            "a port of TaxiVis, the system of Ferreira and others that Autark rebuilt, on a sample of the trips of January 2013. Its maps, its charts and their "
            "controls are on the dashboard: ask about another place, other days or hours, or drag over the trips of a chart to find them on the maps."
        ),
        "task": "Find where taxis drop people off but rarely pick anyone up.",
        "timestamp": 0,
        "provenance_id": "taxivis-new-york-trips",
        "packages": [PACKAGE.name],
        "datasets": [{"datasetId": held, "dirName": f"{held}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [], "installedAt": STAMP}
                     for held in (TRIPS_DATA, PLACES_DATA)],
    }}
    places, report = tidy_layout(flow["dataflow"], _template_index())
    assert not report["overlaps"], report
    for node in nodes:
        node["x"], node["y"] = places[node["id"]]
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 51.")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    out = parser.parse_args().out
    out.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
