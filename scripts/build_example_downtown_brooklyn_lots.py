#!/usr/bin/env python3
"""Write example 52, how the lots of Downtown Brooklyn split, merged and
changed use, from its parts.

    python scripts/build_example_downtown_brooklyn_lots.py [--out <file>]

It is the port of Urban Chronicles (issue #1891): the system of Santos and
others, as Autark rebuilt it. Loading, computing and drawing are apart. The two
loading nodes alone know New York. No other node names a place, a source's
column or a year, so another city's tables in them change nothing else
(``test_downtown_brooklyn_lots.py`` runs a made-up city through them).

The three nodes in view, of neighborhoods, of blocks and of lots, show one
measure of a place in each year, or its change, in the same way. That part of
their code is written once here, ``HISTORY``, so the three cannot drift apart,
and so is the chart that draws it, ``history_chart``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "52-downtown-brooklyn-lots.json"
PACKAGE = REPO / "packages" / "curio.parcel-history@1"
LOTS_DATA = "data.nyc.downtown-brooklyn-lots"
PLACES_DATA = "data.nyc.neighborhood-land-use"
STAMP = "2026-12-27T00:00:00Z"
NAME = "Downtown Brooklyn: lots that split, merged and changed use"

#: What became of a lot, in the package's words, and its color, the same on
#: the map and in every chart.
BECAME = {"as it was": "#c3cad1", "new number": "#00b894", "merged": "#257de0", "split": "#f47230", "no lot before": "#8a5a2b"}
#: The same of a whole lineage.
LINEAGE_BECAME = {"as it was": "#c3cad1", "new number": "#00b894", "merged or split": "#7b61c9", "no lot before": "#8a5a2b"}
#: A place with no value, in a chart. A map draws the darker gray over the place at 40%, which gives the first, so that a
#: place lit from another view shows through it.
NO_VALUE, NO_VALUE_OVER = "#d5dade", "#a3b0b9"
#: What is clicked, or lit from another view.
LIT = "#111827"

# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

LOTS_CODE = """\
# The lots of a city, a row for each lot and year. Drop another city's table here to follow its lots.
data = curio_load_data([!! data !!])

# A lot's number and its block are names, not amounts, and a year is a whole number.
return data.astype({"lot": str, "block": str, "year": int})
"""

NEIGHBORHOODS_CODE = """\
# The neighborhoods of a city, a row for each one and year, with the totals of its lots. Drop another city's table here.
data = curio_load_data([!! data !!])

# A neighborhood goes by its name, and a year is a whole number.
data = data.astype({"area": str, "year": int})

# The part of the city that the map colors. The others are drawn in gray.
data["in_study"] = data["group"] == "Brooklyn"
return data
"""

# ---------------------------------------------------------------------------
# What is shown
# ---------------------------------------------------------------------------

SETTINGS_CODE = """\
# What the maps and the history charts show. The three nodes in view read it.
measures = {
    "floor area of homes": ("home_area", "m²"),
    "floor area of offices": ("office_area", "m²"),
    "land": ("land_area", "m²"),
    "buildings": ("buildings", ""),
    "lots": ("lots", ""),
    "assessed value of the land": ("land_value", "money"),
    "assessed value in all": ("total_value", "money"),
    "assessed value of a square metre": ("value_of_a_square_metre", "money per m²"),
}
column, unit = measures[[!! measure !!]]
return {
    "measure": [!! measure !!], "column": column, "unit": unit,
    "mean": [!! of !!] == "mean of a lot",
    "show": [!! show !!], "since": [!! since !!], "years": int([!! years !!]),
    "map_year": int([!! map_year !!]),
    "order": [!! order !!], "rows": int([!! rows !!]), "percentiles": [!! percentiles !!],
}
"""
SETTINGS_WIDGETS = [
    {"name": "measure", "type": "choice", "label": "Measure", "default": "floor area of homes", "options": {"display": "dropdown", "choices": [
        "floor area of homes", "floor area of offices", "land", "buildings", "lots", "assessed value of the land",
        "assessed value in all", "assessed value of a square metre"]}},
    {"name": "of", "type": "choice", "label": "Of a neighborhood or a block", "default": "sum",
     "options": {"display": "radio", "choices": ["sum", "mean of a lot"]}},
    {"name": "show", "type": "choice", "label": "Maps and matrices show its", "default": "change",
     "options": {"display": "radio", "choices": ["change", "value"]}},
    {"name": "since", "type": "choice", "label": "Change since", "default": "the first year", "options": {"display": "dropdown", "choices": [
        "the first year", "the year before", "some years before", "one year for all"]}},
    {"name": "years", "type": "number", "label": "Years back, for the last two", "default": 5, "options": {"min": 1, "step": 1}},
    {"name": "map_year", "type": "number", "label": "Year of the maps, back from the last", "default": 0, "options": {"min": 0, "step": 1}},
    {"name": "order", "type": "choice", "label": "Order of the rows", "default": "how much they changed", "options": {"display": "dropdown", "choices": [
        "how much they changed", "name", "value in the year of the maps"]}},
    {"name": "rows", "type": "number", "label": "Rows, those that changed the most", "default": 25, "options": {"min": 1, "step": 1}},
    {"name": "percentiles", "type": "checkbox", "label": "Colors end at percentiles, not at the largest", "default": True},
]

#: The part that the three nodes in view share. It starts from ``value``, a row
#: for each place and a column for each year, and gives what a map and a chart
#: draw of it.
HISTORY = """\
# Each year beside the one it is compared with. With no value in one of the two there is no change.
years, ago = list(value.columns), settings["years"]
fixed = max([year for year in years if year <= years[-1] - ago], default=years[0])
compared = {
    "the first year": [years[0]] * len(years),
    "the year before": [years[0] - 1, *years[:-1]],
    "some years before": [year - ago for year in years],
    "one year for all": [fixed] * len(years),
}[settings["since"]]
change = value - value.reindex(columns=compared).set_axis(years, axis=1)
showing_change = settings["show"] == "change"
shown = change if showing_change else value

# The colors, from -1 to 1. A gain and a loss of one size are as far from 0, and a value runs from 0 to 1.
drawn = shown.stack().dropna()
if showing_change:
    drawn = drawn[drawn != 0].abs()
low, high = drawn.quantile([0.02, 0.98] if settings["percentiles"] else [0, 1]) if len(drawn) else (0, 1)
low = 0 if showing_change else low
shade = ((shown - low) / ((high - low) or 1)).clip(-1 if showing_change else 0, 1)

# The rows of the chart: the places that changed the most, or, with no change to tell, that have the most.
map_year = years[max(len(years) - 1 - settings["map_year"], 0)]
most = value.max(axis=1)
moved = pd.DataFrame({"by": change.abs().max(axis=1).fillna(most), "most": most}).fillna(0)
moved = moved.sort_values(["by", "most"], ascending=False, kind="stable")
listed = moved.index[moved.index.isin(candidates)][:settings["rows"]]
if settings["order"] == "name":
    listed = sorted(listed, key=lambda name: (len(name) if name.isdigit() else 99, name))
elif settings["order"] == "value in the year of the maps":
    listed = value.loc[listed, map_year].sort_values(ascending=False, kind="stable").index
parts = {"value": value, "change": change, "other": value if showing_change else change, "shade": shade}
history = pd.concat({name: part.loc[listed].stack(future_stack=True) for name, part in parts.items()}, axis=1)
history = history.rename_axis([PLACE, "year"]).reset_index()
history.insert(0, "cell", history["year"].astype(str) + "/" + history[PLACE])
history["order"] = history[PLACE].map({name: order for order, name in enumerate(listed)})

# What the chart says above its two parts.
since = {"the first year": years[0], "one year for all": fixed, "some years before": f"{ago} years before"}
since = since.get(settings["since"], settings["since"])
unit = settings["unit"] if pd.isna(currency) else settings["unit"].replace("money", currency)
measure = settings["measure"] + (", mean of a lot" if averaged else "") + (f" ({unit})" if unit else "")
said = {True: f"{measure}, change since {since}", False: f"{measure}"}
digits = ",.0f" if high >= 10 else ".3g"
limit = f"a gain or a loss of {high:{digits}}" if showing_change else f"{low:{digits}} at one end and {high:{digits}} at the other"
history = history.assign(title=f"{WHAT}: {said[showing_change]}", limit=f"The colors reach their limit at {limit}. The map shows {map_year}.",
                         other_title=f"The rows you click, or the first three: {said[not showing_change]}")
"""

NEIGHBORHOODS_VIEW_CODE = """\
import pandas as pd

rows, settings = [!! input_0 !!], [!! input_1 !!]
PLACE, WHAT = "area", "Neighborhoods"
if not rows["in_study"].any():
    groups = ", ".join(sorted(rows["group"].dropna().unique()))
    raise ValueError(f"No neighborhood is in the study. In the node that loads them, choose one of these groups: {groups}.")

# The measure of each neighborhood of the study in each year.
column, currency = settings["column"], rows["currency"].iloc[0]
study = rows[rows["in_study"]].set_index(["area", "year"])
averaged = settings["mean"] and column not in ("lots", "value_of_a_square_metre")
if column == "value_of_a_square_metre":
    value = study["total_value"] / study["land_area"].where(study["land_area"] > 0)
else:
    value = study[column] / (study["lots"] if averaged else 1)
value = value.unstack("year")
candidates = value.index

""" + HISTORY + """
# The map: every neighborhood in the year of the maps. Those with no value, and the rest of the city, are gray.
places = rows[rows["year"] == map_year][["area", "group", "in_study", "geometry"]]
places = places.assign(shade=places["area"].map(shade[map_year]), shown=places["area"].map(shown[map_year]))
# The rows of the chart, the places of the map, and those of them with no value.
return history, places, places[places["shade"].isna()]
"""

BLOCKS_VIEW_CODE = """\
import pandas as pd

lots, settings = [!! input_0 !!], [!! input_1 !!]
PLACE, WHAT = "block", "Blocks"

# The measure of each block in each year, over the lots that pass the filters. Where no lot's is known, neither is the
# block's. The value of a square metre is of the lots whose land is known.
column, currency = settings["column"], lots["currency"].iloc[0]
lots = lots.assign(value_on_land=lots["total_value"].where(lots["land_area"] > 0))
passing = lots[lots["passes"]].groupby(["block", "year"])
totals = passing[["land_area", "office_area", "home_area", "buildings", "land_value", "total_value", "value_on_land"]].sum(min_count=1)
totals["lots"] = passing.size()
averaged = settings["mean"] and column not in ("lots", "value_of_a_square_metre")
if column == "value_of_a_square_metre":
    value = totals["value_on_land"] / totals["land_area"].where(totals["land_area"] > 0)
else:
    value = totals[column] / (totals["lots"] if averaged else 1)
value = value.unstack("year").reindex(index=lots["block"].unique(), columns=sorted(lots["year"].unique()))
candidates = value.index

""" + HISTORY + """
# The map: each block's outline, the last shape of each of its lots, with gaps of less than 60 cm between them closed.
last = lots[lots.geometry.notna()].sort_values("year", kind="stable").drop_duplicates("lot", keep="last")
last = last.to_crs(last.estimate_utm_crs())
places = last.set_geometry(last.make_valid()).dissolve("block")[["geometry", "area"]]
places["geometry"] = places.buffer(0.3, join_style="mitre").buffer(-0.3, join_style="mitre")
places = places.to_crs(lots.crs).reset_index()
places = places.assign(shade=places["block"].map(shade[map_year]), shown=places["block"].map(shown[map_year]))
# The rows of the chart, the places of the map, and those of them with no value.
return history, places, places[places["shade"].isna()]
"""

LOTS_VIEW_CODE = """\
import pandas as pd

lots, settings, (points, _) = [!! input_0 !!], [!! input_1 !!], [!! input_2 !!]
block = points["block"].iloc[0]
PLACE, WHAT = "lot", f"Lots of block {block}"
# A lot with no other number is a lineage of its own, so a click on one lights it alone.
lots = lots.assign(lineage=lots["lineage"].fillna(lots["lot"]))

# The measure of each lot in each year, where it passes the filters. An age is a value, whatever the settings show.
column, currency, averaged = settings["column"], lots["currency"].iloc[0], False
if [!! age !!]:
    settings = {**settings, "measure": "years since its number was first used", "unit": "", "show": "value"}
    value = lots["year"] - lots.groupby("lot")["year"].transform("min")
elif column == "value_of_a_square_metre":
    value = lots["total_value"] / lots["land_area"].where(lots["land_area"] > 0)
else:
    value = lots[column] if column != "lots" else pd.Series(1, lots.index)
value = value.where(lots["passes"]).set_axis(pd.MultiIndex.from_frame(lots[["lot", "year"]])).unstack("year")
candidates = lots.loc[lots["block"] == block, "lot"].unique()

""" + HISTORY + """
# What became of each lot by each year, and its lineage, which a click in Lineages names.
history = history.join(lots.set_index("lot_year")[["became", "lineage"]], on="cell")

# The map: every lot in the year of the maps.
places = lots[lots["year"] == map_year]
places = places[["lot", "block", "lineage", "became", "use", "building_kind", "bar", "x", "y", "passes", "geometry"]]
places = places.assign(shade=places["lot"].map(shade[map_year]), shown=places["lot"].map(shown[map_year]))
# The rows of the chart, the places of the map, and those of them with no value.
return history, places, places[places["shade"].isna()]
"""
LOTS_VIEW_WIDGETS = [
    {"name": "age", "type": "checkbox", "label": "Show the age of each lot's number in place of the measure", "default": False},
]

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------

#: What a chart of the lots can show: its words in a menu, and its column.
NUMBERS = {
    "land": "land_area", "floor area of homes": "home_area", "floor area of offices": "office_area", "buildings": "buildings",
    "assessed value of the land": "land_value", "assessed value in all": "total_value",
}
WORDS = {"use": "use", "kind of building": "building_kind", "special area": "special_area", "what became of the lot": "became"}
PLOTTED_CODE = """\
import numpy as np
import pandas as pd

lots, settings = [!! input_0:lots !!], [!! input_1 !!]
one, across, up = [!! one !!], [!! x !!], [!! y !!]
columns = {
    "land": "land_area", "floor area of homes": "home_area", "floor area of offices": "office_area", "buildings": "buildings",
    "assessed value of the land": "land_value", "assessed value in all": "total_value",
    "use": "use", "kind of building": "building_kind", "special area": "special_area", "what became of the lot": "became",
}
years = sorted(lots["year"].unique())
map_year = years[max(len(years) - 1 - settings["map_year"], 0)]
now = lots[lots["year"] == map_year]
table = now[["lot_year", "lot", "became"]].assign(year=map_year)

# One value: the bar that each lot is in.
values = now[columns[one]]
if pd.api.types.is_numeric_dtype(values):
    # Equal steps of the logarithm between the percentiles 2 and 98, one bar past each end, and one for 0.
    whole = (values.dropna() % 1 == 0).all()
    steps = np.geomspace(*values[values > 0].quantile([0.02, 0.98]), max(int([!! bars !!]) - 2, 2))
    edges = np.unique(np.ceil(steps) if whole else [float(f"{step:.2g}") for step in steps])
    names = [f"{a:,.0f}" if whole and b - a == 1 else f"{a:,.0f} to {b - whole:,.0f}" for a, b in zip(edges, edges[1:])]
    names = np.array(["0", f"under {edges[0]:,.0f}", *names, f"{edges[-1]:,.0f} or more"])
    order = np.where(values > 0, np.searchsorted(edges, values, side="right") + 1, 0)
    table = table.assign(bar=names[order], order=order, at_least=np.array([0, 0, *edges])[order], below=np.array([0, *edges, np.nan])[order])
    table.loc[values.isna(), "bar"] = None
else:
    # A bar for each word, the most common first.
    place = {word: order for order, word in enumerate(values.value_counts().index)}
    table = table.assign(bar=values, order=values.map(place), at_least=np.nan, below=np.nan)

# Two values: where they reach past twice their percentile 98, the typical range ends at that percentile.
far = pd.Series(False, now.index)
for axis, name in {"x": across, "y": up}.items():
    table[axis] = now[columns[name]].astype(float)
    end = np.ceil(table[axis][table[axis] > 0].quantile(0.98))
    far |= (table[axis] > end) & (table[axis].max() > 2 * end)
if [!! typical !!]:
    table.loc[far, ["x", "y"]] = np.nan

currency = "money" if pd.isna(now["currency"].iloc[0]) else now["currency"].iloc[0]
units = {**dict.fromkeys(["land", "floor area of homes", "floor area of offices"], " (m²)"),
         **dict.fromkeys(["assessed value of the land", "assessed value in all"], f" ({currency})")}
return table.assign(
    bar_column=columns[one], x_column=columns[across], y_column=columns[up],
    bar_title=f"Lots of {map_year} by {one}{units.get(one, '')}",
    two_title=f"Lots of {map_year}: {across}{units.get(across, '')} across, {up}{units.get(up, '')} up",
).reset_index(drop=True)
"""
PLOTTED_WIDGETS = [
    {"name": "one", "type": "choice", "label": "One value", "default": "use",
     "options": {"display": "dropdown", "choices": [*WORDS, *NUMBERS]}},
    {"name": "bars", "type": "number", "label": "Bars of a number", "default": 12, "options": {"min": 4, "max": 40, "step": 1}},
    {"name": "x", "type": "choice", "label": "Two values: across", "default": "land", "options": {"display": "dropdown", "choices": [*NUMBERS]}},
    {"name": "y", "type": "choice", "label": "Two values: up", "default": "floor area of homes",
     "options": {"display": "dropdown", "choices": [*NUMBERS]}},
    {"name": "typical", "type": "checkbox", "label": "Two values: the typical range only", "default": True},
]

USES = ["homes", "homes and shops", "offices and shops", "industry", "transport", "public", "open space", "parking", "vacant"]
FILTER_CODE = """\
import pandas as pd

lots, plotted = [!! input_0:lots !!], [!! input_1 !!]
uses, clicked, written = [!! uses !!], [!! selection bars !!], [!! written !!].strip()

# Where One value and Two values would put each lot in each year, so a click or a brush there lights the lots on the map.
first = plotted.iloc[0]
values = lots[first["bar_column"]]
bars = plotted.dropna(subset="bar").drop_duplicates("bar")
if bars["at_least"].isna().all():
    lots["bar"] = values.where(values.isin(bars["bar"]))
else:
    lots["bar"] = None
    for bar in bars.itertuples():
        inside = (values > 0) & (values >= bar.at_least) & ~(values >= bar.below) if bar.order else values == 0
        lots.loc[inside, "bar"] = bar.bar
lots["x"], lots["y"] = lots[first["x_column"]], lots[first["y_column"]]

# The filters that are set. They look at each lot in each year by itself, as the paper's do. With all nine uses checked
# there is none by use, and a click on a bar that One value no longer has is none.
filters = []
clicked = [bar for bar in clicked if bar in set(bars["bar"])]
if len(uses) < 9:
    filters.append(lots["use"].isin(uses))
if clicked:
    filters.append(lots["bar"].isin(clicked))
if written:
    filters.append(lots.drop(columns=lots.geometry.name).eval(written, engine="python").astype(bool))

# Every lot is kept, and marked: a block keeps its outline, and a lot that is left out is drawn in gray.
if not filters:
    lots["passes"] = True
elif [!! combine !!] == "all of the filters":
    lots["passes"] = pd.concat(filters, axis=1).all(axis=1)
else:
    lots["passes"] = pd.concat(filters, axis=1).any(axis=1)
return lots
"""
FILTER_WIDGETS = [
    {"name": "uses", "type": "checkbox-group", "label": "Uses", "default": USES, "options": {"choices": USES}},
    {"name": "written", "type": "text", "label": "Another filter, such as home_area > 0 and not became == 'split'", "default": ""},
    {"name": "combine", "type": "choice", "label": "A lot passes", "default": "all of the filters",
     "options": {"display": "radio", "choices": ["all of the filters", "any of the filters"]}},
]

# ---------------------------------------------------------------------------
# Lineages
# ---------------------------------------------------------------------------

LINEAGES_CODE = """\
import pandas as pd

lots, links = [!! input_0:lots !!], [!! input_0:links !!]
clicked, rank = [!! selection block !!], int([!! rank !!])

# How often lots merged or split in each block, over all the years.
merged, split = links[links.duplicated("to", keep=False)], links[links.duplicated("from", keep=False)]
events = merged.groupby("block")["to"].nunique().add(split.groupby("block")["from"].nunique(), fill_value=0)
events = events.reindex(lots["block"].unique(), fill_value=0).sort_values(ascending=False, kind="stable")

# The block clicked in Block history. With none, or one that these lots do not have, the block of this rank: 1 has the
# most mergers and splits.
clicked = [name for name in clicked if name in events.index]
block = clicked[0] if clicked else events.index[min(rank, len(events)) - 1]
points = lots[lots["block"] == block]
title = f"Block {block}: its lots that split, merged or took a new number"
if points["lineage"].notna().any():
    points = points[points["lineage"].notna()]
else:
    title = f"Block {block}: none of its lots split, merged or took a new number"

# The lots of a lineage follow each other, the earliest first, and the lineage with the most lots comes first. A lot with
# no other number is a lineage of its own, so a click on one lights it alone.
lineage = points["lineage"].fillna(points["lot"])
points = points.assign(
    lots=points.groupby(lineage)["lot"].transform("nunique"), lineage=lineage, since=points.groupby("lot")["year"].transform("min"),
    merged_from=points["lot_year"].map(links.groupby("to").size()).fillna(0).astype(int),
    splits_into=points["lot_year"].map(links.groupby("from").size()).fillna(0).astype(int), title=title)
points = points.sort_values(["lots", "lineage", "since", "lot", "year"], ascending=[False, True, True, True, True], kind="stable")
points["order"] = pd.factorize(points["lot"])[0]

# Each link, from a lot of one year to a lot of the next.
places = points.set_index("lot_year")[["lot", "year"]]
drawn = links[links["from"].isin(places.index) & links["to"].isin(places.index)]
return points, drawn.join(places, on="from").join(places.add_prefix("next_"), on="to")
"""
LINEAGES_WIDGETS = [
    {"name": "rank", "type": "number", "label": "Block, by its mergers and splits: 1 has the most", "default": 1, "options": {"min": 1, "step": 1}},
]

SHAPES_CODE = """\
import geopandas as gpd
import pandas as pd
from shapely.affinity import translate
from shapely.geometry import LineString

points, links = [!! input_0 !!]
clicked = [!! selection lineage !!]
points = points[points.geometry.notna()]
if points.empty:
    raise ValueError("None of these lots has a shape to draw.")

# The lineage clicked in Lineages. With none, or one of another block, the lineage with the most lots. A block where no
# lot has another number shows all its lots.
held = points[points["lot_year"].isin(clicked)]
if len(held) or points["lots"].max() > 1:
    points = points[points["lineage"] == (held if len(held) else points)["lineage"].iloc[0]]
points = points.to_crs(points.estimate_utm_crs()).sort_values(["year", "lot"])
points = points.set_geometry(points.make_valid())

# A period lasts for as long as the same lots keep the same shapes and come from the same lots.
told = points.assign(came_from=points["came_from"].fillna(points["lot"]))
told = told.groupby("year")[["lot", "shape_id", "came_from"]].apply(lambda rows: str(rows.to_numpy().tolist()))
points["period"] = points["year"].map((told != told.shift()).cumsum())
spans = points.groupby("period")["year"]
points["begins"], points["ends"] = spans.transform("min"), spans.transform("max")

# The shapes of each period, side by side at one scale, in metres.
west, south, east, north = points.total_bounds
apart = 1.15 * (east - west)
shapes = points[points["year"] == points["begins"]].copy()
shapes["ground"] = shapes.area
shapes["geometry"] = [translate(shape, (period - 1) * apart - west, -south) for shape, period in zip(shapes.geometry, shapes["period"])]
labels = shapes.drop_duplicates("period")
names = [str(a) if a == b else f"{a} to {b}" for a, b in zip(labels["begins"], labels["ends"])]
above = gpd.points_from_xy((labels["period"] - 1) * apart + (east - west) / 2, [1.08 * (north - south)] * len(labels))

# A line from each lot to what it became in the next period.
middle = {(row.lot, row.period): row.geometry.representative_point() for row in shapes.itertuples()}
held = points.set_index("lot_year")[["lot", "period"]].apply(tuple, axis=1)
crossed = links[links["from"].isin(held.index) & links["to"].isin(held.index)]
crossed = [(a, b) for a, b in dict.fromkeys(zip(crossed["from"].map(held), crossed["to"].map(held))) if a[1] != b[1]]
columns = ["lot", "shape_id", "lineage", "became", "came_from", "begins", "ends", "use", "ground", "geometry"]
drawn = pd.concat([
    shapes[columns].set_crs(None, allow_override=True).assign(kind="shape"),
    gpd.GeoDataFrame({"kind": "link", "lot": [a[0] for a, _ in crossed]}, geometry=[LineString([middle[a], middle[b]]) for a, b in crossed]),
    gpd.GeoDataFrame({"kind": "label", "label": names}, geometry=above),
], ignore_index=True)
drawn["x"], drawn["y"] = drawn.centroid.x, drawn.centroid.y
return drawn.assign(title=f"Block {points['block'].iloc[0]}: the shapes of these lots, {east - west:,.0f} m wide, period by period at one scale")
"""

# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------

ANSWER_CODE = """\
lots = [!! input_0:lots !!].fillna({"area": "no neighborhood given"})

# The floors of homes and of offices in each year, by what became of the lots: those that merged or split at some
# time, those that only took a new number, and the others. Where no lot's floors are known, neither is their sum.
totals = lots.groupby(["area", "year", "lineage_became"])[["home_area", "office_area"]].sum(min_count=1).reset_index()
totals = totals.rename(columns={"home_area": "homes", "office_area": "offices"})
return totals.melt(["area", "year", "lineage_became"], var_name="floors_of", value_name="floor_area")
"""

# ---------------------------------------------------------------------------
# The charts
# ---------------------------------------------------------------------------

VEGA = "https://vega.github.io/schema/vega-lite/v6.json"
#: A row that is clicked, or that a view linked to the chart lights.
IS_LIT = [{"param": "pick", "empty": False}, {"test": "datum.interacted === '1'"}]
YEAR = {"field": "year", "type": "ordinal", "title": None}


def said(field: str, y: int, **more) -> dict:
    """The text that the rows hold in *field*, the same in each, *y* pixels
    above the plot: a chart's title that follows the settings."""
    return {
        "transform": [{"aggregate": [{"op": "count", "as": "rows"}], "groupby": [field]}],
        "mark": {"type": "text", "align": "left", "baseline": "bottom", "clip": False, **more},
        "encoding": {"text": {"field": field, "type": "nominal"}, "x": {"value": 0}, "y": {"value": -y}},
    }


def colors(words: dict) -> dict:
    return {"domain": [*words], "range": [*words.values()]}


def history_chart(place: str, title: str, tips: list) -> dict:
    """A matrix of the places by the years, colored by value or by change, and
    under it the line of each row that is clicked, of the other of the two."""
    number = {"type": "quantitative", "format": ",.2~f"}
    tips = [{"field": place, "type": "nominal", "title": title}, *tips, {"field": "year", "type": "ordinal", "title": "Year"},
            {"field": "value", "title": "Value", **number}, {"field": "change", "title": "Change", **number}]
    lines = {"or": [
        {"param": "pick", "empty": False}, "datum.interacted === '1'",
        {"and": [{"param": "pick"}, {"not": {"param": "pick", "empty": False}}, "datum.order < 3"]},
    ]}
    return {
        "$schema": VEGA,
        "vconcat": [
            {
                "width": 560, "height": {"step": 15},
                "layer": [
                    {
                        "params": [{"name": "pick", "select": {"type": "point", "fields": [place]}}],
                        "mark": {"type": "rect", "cursor": "pointer", "invalid": None},
                        "encoding": {
                            "color": {
                                "condition": {"test": "!isValid(datum.shade)", "value": NO_VALUE},
                                "field": "shade", "type": "quantitative", "scale": {"scheme": "redblue", "domain": [-1, 1], "domainMid": 0},
                                "legend": {"title": None, "format": "+.0%", "labelExpr": "datum.value ? datum.label : '0'", "gradientLength": 110,
                                           "values": [-1, 0, 1], "orient": "right"},
                            },
                            "stroke": {"condition": [{**lit, "value": LIT} for lit in IS_LIT], "value": "white"},
                            "strokeWidth": {"condition": [{**lit, "value": 1.6} for lit in IS_LIT], "value": 0.6},
                            "tooltip": tips,
                        },
                    },
                    {**said("title", 38, fontSize=13, fontWeight=600)},
                    {**said("limit", 22, fontSize=11, color="#4b5563")},
                ],
                "encoding": {
                    "x": {**YEAR, "axis": {"orient": "top", "labelAngle": 0, "ticks": False, "domain": False}},
                    "y": {"field": place, "type": "nominal", "sort": {"field": "order", "op": "min"},
                          "title": None, "axis": {"ticks": False, "domain": False, "labelLimit": 190}},
                },
            },
            {
                "width": 560, "height": 130,
                "layer": [
                    {
                        "transform": [{"filter": lines}],
                        "mark": {"type": "line", "strokeWidth": 2, "point": {"size": 36}},
                        "encoding": {
                            "color": {"field": place, "type": "nominal", "title": None, "sort": {"field": "order", "op": "min"},
                                      "legend": {"orient": "right", "labelLimit": 150, "symbolLimit": 8}},
                            "y": {"field": "other", "type": "quantitative", "title": None, "axis": {"format": "~s", "tickCount": 4}},
                            "tooltip": tips,
                        },
                    },
                    {**said("other_title", 8, fontSize=11, color="#4b5563")},
                ],
                "encoding": {"x": {**YEAR, "axis": {"labelAngle": 0}}},
            },
        ],
        "resolve": {"scale": {"color": "independent"}},
        "config": {"view": {"stroke": None}},
    }


LINEAGES_CHART = {
    "$schema": VEGA,
    "layer": [
        {
            "data": {"name": "input_1"},
            "mark": {"type": "rule", "strokeWidth": 1.5, "color": "#8a94a0"},
            "encoding": {"x2": {"field": "next_year"}, "y2": {"field": "next_lot"}},
        },
        {
            "params": [{"name": "pick", "select": {"type": "point", "fields": ["lineage"]}}],
            "mark": {"type": "point", "filled": True, "opacity": 1, "cursor": "pointer"},
            "encoding": {
                "color": {"field": "became", "type": "nominal", "title": "By that year", "scale": colors(BECAME), "legend": {"orient": "bottom"}},
                "size": {"condition": [{**lit, "value": 130} for lit in IS_LIT], "value": 70},
                "stroke": {"condition": [{**lit, "value": LIT} for lit in IS_LIT], "value": "white"},
                "tooltip": [
                    {"field": "lot", "title": "Lot"}, {"field": "year", "title": "Year"}, {"field": "became", "title": "By that year"},
                    {"field": "came_from", "title": "Came from lot"}, {"field": "merged_from", "title": "Lots of the year before in it"},
                    {"field": "splits_into", "title": "Lots of the year after from it"}, {"field": "use", "title": "Use"},
                ],
            },
        },
        said("title", 10, fontSize=13, fontWeight=600),
    ],
    "encoding": {
        "x": {"field": "year", "type": "quantitative", "title": None, "scale": {"zero": False, "nice": False, "padding": 14},
              "axis": {"format": "d", "tickMinStep": 1, "grid": False}},
        "y": {"field": "lot", "type": "nominal", "sort": {"field": "order", "op": "min"}, "title": None,
              "axis": {"grid": True, "ticks": False, "domain": False, "labelOverlap": True}},
    },
    "config": {"view": {"stroke": None}},
}

SHAPES_CHART = {
    "$schema": VEGA,
    "projection": {"type": "identity", "reflectY": True},
    "layer": [
        {"transform": [{"filter": "datum.kind === 'link'"}],
         "mark": {"type": "geoshape", "filled": False, "stroke": "#8a94a0", "strokeWidth": 1.2}},
        {
            "transform": [{"filter": "datum.kind === 'shape'"}],
            "params": [{"name": "pick", "select": {"type": "point", "fields": ["lot"]}}],
            "mark": {"type": "geoshape", "strokeWidth": 1.4, "opacity": 0.92, "cursor": "pointer"},
            "encoding": {
                "color": {"field": "became", "type": "nominal", "title": "By that period", "scale": colors(BECAME), "legend": {"orient": "bottom"}},
                "stroke": {"condition": {"param": "pick", "empty": False, "value": LIT}, "value": "white"},
                "tooltip": [
                    {"field": "lot", "title": "Lot"}, {"field": "begins", "title": "From"}, {"field": "ends", "title": "To"},
                    {"field": "became", "title": "By then"}, {"field": "came_from", "title": "Came from lot"},
                    {"field": "ground", "title": "Ground (m²)", "type": "quantitative", "format": ",.0f"}, {"field": "use", "title": "Use"},
                ],
            },
        },
        {"transform": [{"filter": "datum.kind === 'label'"}],
         "mark": {"type": "text", "fontSize": 12},
         "encoding": {"longitude": {"field": "x", "type": "quantitative"}, "latitude": {"field": "y", "type": "quantitative"},
                      "text": {"field": "label"}}},
        said("title", 20, fontSize=13, fontWeight=600),
    ],
    "config": {"view": {"stroke": None}},
}

ONE_VALUE_CHART = {
    "$schema": VEGA,
    "height": {"step": 19},
    "layer": [
        {
            "params": [{"name": "pick", "select": {"type": "point", "fields": ["bar"]}}],
            "transform": [{"filter": "isValid(datum.bar)"}],
            "mark": {"type": "bar", "cursor": "pointer"},
            "encoding": {
                "x": {"aggregate": "count", "type": "quantitative", "title": "Lots"},
                "y": {"field": "bar", "type": "nominal", "sort": {"field": "order", "op": "min"}, "title": None, "axis": {"labelLimit": 230}},
                "color": {"condition": {"param": "pick", "empty": False, "value": LIT}, "value": "#5b8fc7"},
                "tooltip": [{"field": "bar", "type": "nominal", "title": "Value"}, {"aggregate": "count", "type": "quantitative", "title": "Lots", "format": ","}],
            },
        },
        said("bar_title", 10, fontSize=13, fontWeight=600),
    ],
    "config": {"view": {"stroke": None}},
}

TWO_VALUES_CHART = {
    "$schema": VEGA,
    "layer": [
        {
            "params": [{"name": "box", "select": {"type": "interval"}}],
            "transform": [{"filter": "isValid(datum.x) && isValid(datum.y)"}],
            "mark": {"type": "point", "filled": True, "size": 18, "opacity": 0.6},
            "encoding": {
                "x": {"field": "x", "type": "quantitative", "title": None, "scale": {"type": "pow", "exponent": 0.4}, "axis": {"format": "~s", "tickCount": 6}},
                "y": {"field": "y", "type": "quantitative", "title": None, "scale": {"type": "pow", "exponent": 0.4}, "axis": {"format": "~s", "tickCount": 6}},
                "color": {"field": "became", "type": "nominal", "title": "By that year", "scale": colors(BECAME), "legend": {"orient": "bottom"}},
                "tooltip": [{"field": "lot", "title": "Lot"}, {"field": "x", "title": "Across", "format": ",.0f"},
                            {"field": "y", "title": "Up", "format": ",.0f"}, {"field": "became", "title": "By that year"}],
            },
        },
        said("two_title", 10, fontSize=13, fontWeight=600),
    ],
}

ANSWER_CHART = {
    "$schema": VEGA,
    "title": {"text": "Floor area by what became of the lot (m²)", "anchor": "start", "fontSize": 13},
    "width": 285, "height": 235,
    "mark": {"type": "bar", "width": {"band": 0.86}},
    "encoding": {
        "column": {"field": "area", "type": "nominal", "title": None, "header": {"labelLimit": 300, "labelFontSize": 11}},
        "row": {"field": "floors_of", "type": "nominal", "title": None, "header": {"labelFontSize": 12}},
        "x": {**YEAR, "axis": {"labelAngle": -90}},
        "y": {"field": "floor_area", "type": "quantitative", "title": None, "axis": {"format": "~s"}},
        "color": {"field": "lineage_became", "type": "nominal", "title": "The lot, at some time", "scale": colors(LINEAGE_BECAME),
                  "legend": {"orient": "bottom"}},
        "order": {"field": "lineage_became", "sort": "ascending"},
        "tooltip": [
            {"field": "area", "title": "Neighborhood"}, {"field": "year", "type": "ordinal", "title": "Year"}, {"field": "floors_of", "title": "Floors of"},
            {"field": "lineage_became", "title": "The lot"}, {"field": "floor_area", "type": "quantitative", "title": "Floor area (m²)", "format": ",.0f"},
        ],
    },
}

# ---------------------------------------------------------------------------
# The maps
# ---------------------------------------------------------------------------


def value_map(place: str, chart: str, **more) -> dict:
    """The places colored by the measure, all of them, so that a click and a
    link reach each one, and over them in gray those with no value, which the
    colors would draw as 0. The node before hands on the chart's rows first
    (``input_0`` of its tuple), then the places and those with no value. The
    legend is of shares, and names the *chart* whose title holds the measure,
    its unit, the years and the limit: a map's own title cannot follow them."""
    return {
        **more,
        "basemap": {"source": "osmLight"},
        "highlightColor": LIT,
        "layerRefs": [
            {"dataRef": "[!! input_0:input_1 !!]", "title": f"Share of {chart}'s limit", "getFnv": "shade", "getFnvType": "quantitative",
             "colorMapInterpolator": "interpolateRdBu", "colorMapRange": [-1, 1], "opacity": 0.85, "stroke": "#ffffff",
             "isPick": True, "selectFields": [place], "legend": True},
            {"dataRef": "[!! input_0:input_2 !!]", "title": "No value", "color": NO_VALUE_OVER, "opacity": 0.4, "stroke": "#ffffff"},
        ],
    }


LOT_MAPS = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": [
        {
            "id": "became",
            "basemap": {"source": "osmLight"},
            "highlightColor": LIT,
            "layerRefs": [{
                "dataRef": "[!! input_0:input_1 !!]", "title": "What became of the lot", "getFnv": "became", "getFnvType": "categorical",
                "colorMapDomain": [*BECAME], "colorMapCategoryColors": [*BECAME.values()], "opacity": 0.85, "stroke": "#ffffff",
                "isPick": True, "selectFields": ["lot"], "legend": True,
            }],
        },
        value_map("lot", "Lot history", id="measure"),
    ],
}


def text(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

LOADING, PYTHON = "curio.builtin/data-loading", "curio.builtin/python-computation"
VEGA_LITE, AUTARK = "curio.builtin/vis-vega", "curio.builtin/autk-grammar"


def dataset(value: str) -> list:
    return [{"name": "data", "type": "dataset", "label": "Data", "default": "", "value": value}]


def link_template() -> tuple[dict, str]:
    """Link Lots Across Years, as its package has it, and its code."""
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = manifest["templates"]
    return template, (PACKAGE / template["source"]).read_text(encoding="utf-8")


LINK, LINK_CODE = link_template()
BLOCK, LOT = {"field": "area", "type": "nominal", "title": "Neighborhood"}, {"field": "became", "type": "nominal", "title": "By that year"}
#: id, type, title, goal, content, x, y, width, height, and what its metadata holds.
NODES = [
    ("yearly-neighborhoods", LOADING, "Neighborhoods", "Load the yearly totals of the city's neighborhoods, and say which ones the map colors.",
     NEIGHBORHOODS_CODE, 0, 2722, None, None, {"widgets": dataset(PLACES_DATA)}),
    ("yearly-lots", LOADING, "Lots", "Load the lots of a part of a city, a row for each lot and year with its shape.",
     LOTS_CODE, 0, 2292, None, None, {"widgets": dataset(LOTS_DATA)}),
    ("study-settings", PYTHON, "Study settings", "Choose what the maps and the history charts show, and of which years.",
     SETTINGS_CODE, 0, 3152, None, 780, {"widgets": SETTINGS_WIDGETS}),
    ("linked-lots", f"curio.parcel-history/{LINK['id']}", "Linked lots",
     "Link the lots of each block that cover the same ground from one year to the next, and say what became of each.",
     LINK_CODE, 645, 2292, None, None, {"widgets": LINK["widgets"]}),
    ("lots-to-plot", PYTHON, "Lots to plot", "Put each lot of the maps' year in a bar of One value and at a place in Two values.",
     PLOTTED_CODE, 1532, 1808, None, None, {"widgets": PLOTTED_WIDGETS}),
    ("filter-lots", PYTHON, "Filter lots", "Mark the lots that pass the filters, in each year.",
     FILTER_CODE, 2552, 1380, None, None, {"widgets": FILTER_WIDGETS, "selections": [{"name": "bars", "node": "one-value", "column": "bar", "ids": []}]}),
    ("neighborhoods-in-view", PYTHON, "Neighborhoods in view", "Work out what the map and the chart of the neighborhoods draw.",
     NEIGHBORHOODS_VIEW_CODE, 645, 2722, None, None, {}),
    ("blocks-in-view", PYTHON, "Blocks in view", "Add up the lots of each block that pass, and work out what its map and its chart draw.",
     BLOCKS_VIEW_CODE, 3918, 1720, None, None, {}),
    ("block-lineages", PYTHON, "Lineages of a block", "Take the lots of one block that split, merged or took a new number, and their links.",
     LINEAGES_CODE, 1532, 1378, None, None, {"widgets": LINEAGES_WIDGETS, "selections": [{"name": "block", "node": "block-history", "column": "block", "ids": []}]}),
    ("lots-in-view", PYTHON, "Lots in view", "Work out what the map of all the lots and the chart of one block's lots draw.",
     LOTS_VIEW_CODE, 3918, 1290, None, None, {"widgets": LOTS_VIEW_WIDGETS}),
    ("shapes-by-period", PYTHON, "Shapes by period", "Lay out the shapes of one lineage, period by period.",
     SHAPES_CODE, 2552, 950, None, None, {"selections": [{"name": "lineage", "node": "lineage-chart", "column": "lot_year", "ids": []}]}),
    ("floor-area", PYTHON, "Floor area by what became of the lot", "Add up the floors of homes and offices by what became of the lots.",
     ANSWER_CODE, 1532, 3958, None, None, {}),
    ("neighborhood-map", AUTARK, "Neighborhood map", "Color the neighborhoods by the measure.",
     text({"map": value_map("area", "Neighborhood history")}), 1485, 2238, 620, 780, {}),
    ("neighborhood-history", VEGA_LITE, "Neighborhood history", "Show the neighborhoods by year, and a line for each one clicked.",
     text(history_chart("area", "Neighborhood", [])), 1290, 3098, 1010, 780, {}),
    ("block-map", AUTARK, "Block map", "Color the blocks by the measure.",
     text({"map": value_map("block", "Block history")}), 5550, 860, 900, 780, {}),
    ("block-history", VEGA_LITE, "Block history", "Show the blocks by year, and a line for each one clicked.",
     text(history_chart("block", "Block", [])), 5605, 1720, 790, 780, {}),
    ("lot-map", AUTARK, "Lot map", "Color the lots by what became of them, and by the measure.",
     text(LOT_MAPS), 5150, 2580, 1700, 780, {}),
    ("lot-history", VEGA_LITE, "Lot history", "Show the lots of one block by year, and a line for each one clicked.",
     text(history_chart("lot", "Lot", [LOT])), 5605, 0, 790, 780, {}),
    ("lineage-chart", VEGA_LITE, "Lineages", "Show the lots of the block year by year, with a line from each lot to what it became.",
     text(LINEAGES_CHART), 2420, 1810, 790, 520, {}),
    ("shapes-over-time", VEGA_LITE, "Shapes over time", "Show the shapes of one lineage, period by period.",
     text(SHAPES_CHART), 3330, 790, 1700, 420, {}),
    ("one-value", VEGA_LITE, "One value", "Count the lots by one value, for a click on a bar to filter them.",
     text(ONE_VALUE_CHART), 2552, 2410, None, None, {}),
    ("two-values", VEGA_LITE, "Two values", "Place the lots by two values, for a box over some to light them on the map.",
     text(TWO_VALUES_CHART), 2552, 2840, None, None, {}),
    ("homes-and-offices", VEGA_LITE, "Where homes and offices went", "Show the floors of homes and offices over the years, by what became of the lots.",
     text(ANSWER_CHART), 2435, 3270, 760, 690, {}),
]
#: source, target, in the order of the target's inputs: the first is input_0.
EDGES = [
    ("yearly-neighborhoods", "neighborhoods-in-view"), ("study-settings", "neighborhoods-in-view"),
    ("neighborhoods-in-view", "neighborhood-map"), ("neighborhoods-in-view", "neighborhood-history"),
    ("yearly-lots", "linked-lots"),
    ("linked-lots", "lots-to-plot"), ("study-settings", "lots-to-plot"), ("lots-to-plot", "one-value"), ("lots-to-plot", "two-values"),
    ("linked-lots", "filter-lots"), ("lots-to-plot", "filter-lots"),
    ("filter-lots", "blocks-in-view"), ("study-settings", "blocks-in-view"),
    ("blocks-in-view", "block-map"), ("blocks-in-view", "block-history"),
    ("linked-lots", "block-lineages"), ("block-lineages", "lineage-chart"),
    ("filter-lots", "lots-in-view"), ("study-settings", "lots-in-view"), ("block-lineages", "lots-in-view"),
    ("lots-in-view", "lot-map"), ("lots-in-view", "lot-history"),
    ("block-lineages", "shapes-by-period"), ("shapes-by-period", "shapes-over-time"),
    ("linked-lots", "floor-area"), ("floor-area", "homes-and-offices"),
]
#: The views that light each other.
LINKED = [
    ("neighborhood-map", "neighborhood-history"), ("block-map", "block-history"),
    ("lot-map", "lot-history"), ("lot-map", "lineage-chart"), ("lot-history", "lineage-chart"),
    ("one-value", "lot-map"), ("two-values", "lot-map"),
]
#: The dashboard: where each pinned view stands, x, y, width and height. All the
#: lots and what was built on them, and under them one block, in three charts.
LAYOUT = {
    "lot-map": (0, 0, 1600, 690),
    "homes-and-offices": (1610, 0, 790, 690),
    "lineage-chart": (0, 700, 640, 520),
    "shapes-over-time": (650, 700, 950, 520),
    "lot-history": (1610, 700, 790, 520),
}


def build() -> dict:
    nodes = []
    for node_id, typ, title, goal, content, x, y, width, height, held in NODES:
        size = {**({"width": width} if width else {}), **({"height": height} if height else {})}
        pinned = {}
        if node_id in LAYOUT:
            left, top, wide, high = LAYOUT[node_id]
            pinned = {"dashboardPinned": True, "dashboardX": left, "dashboardY": top, "dashboardWidth": wide, "dashboardHeight": high}
        nodes.append({"id": node_id, "type": typ, "x": x, "y": y, **size, "content": content, "out": "DEFAULT", "in": "DEFAULT",
                      "goal": goal, "metadata": {"keywords": [], **held}, "title": title, **pinned})
    edges, inputs = [], {}
    for source, target in EDGES:
        at = inputs[target] = inputs.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out",
                      "target": target, "targetHandle": circle})
    for source, target in LINKED:
        edges.append({"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source,
                      "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"})
    return {"dataflow": {
        "categories": {"city": ["New York"], "topic": ["Land use"], "complexity": ["Advanced"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "How the lots of Downtown Brooklyn, and of Brooklyn Heights and Cobble Hill beside it, split, merged and changed use from "
            "2011 to 2025, and what was built where they did. Link Lots Across Years, the node of the Parcel History package, links the "
            "lots of a block that cover the same ground from one year to the next. A chart follows the lots of one block, another shows "
            "their shapes, and maps and matrices show what was built, neighborhood by neighborhood, block by block and lot by lot. It is a "
            "port of Urban Chronicles, a system by Santos and others that Autark rebuilt. The maps of the lots, the floors of homes and "
            "offices, and the lineages, the shapes and the matrix of one block's lots are pinned to the dashboard."
        ),
        "task": "Show how the lots of Downtown Brooklyn split, merged and changed use, and what was built where they did.",
        "timestamp": 0,
        "provenance_id": "downtown-brooklyn-lots",
        "packages": [PACKAGE.name],
        "datasets": [{"datasetId": held, "dirName": f"{held}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [],
                      "installedAt": STAMP} for held in (LOTS_DATA, PLACES_DATA)],
    }}


#: What a save on the canvas sets on a node: kept from the shipped file.
CANVAS_KEYS = ("x", "y", "width", "height")


def keep_canvas(flow: dict) -> dict:
    """Keep the layout arranged on the canvas and saved into the shipped file
    (each node's place and size). A node the file does not have keeps its own
    place."""
    if not OUT.exists():
        return flow
    old = {n["id"]: n for n in json.loads(OUT.read_text(encoding="utf-8"))["dataflow"].get("nodes") or []}
    for n in flow["dataflow"]["nodes"]:
        if n["id"] not in old:
            continue
        for key in CANVAS_KEYS:
            if key in old[n["id"]]:
                n[key] = old[n["id"]][key]
            else:
                n.pop(key, None)
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 52.")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    parser.add_argument("--own-layout", action="store_true", help="place the nodes as this script does, not as the shipped file")
    args = parser.parse_args()
    flow = build()
    args.out.write_text(json.dumps(flow if args.own_layout else keep_canvas(flow), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
