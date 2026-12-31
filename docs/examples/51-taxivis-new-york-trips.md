# Example: Where do New York's taxis drop people off but rarely pick anyone up?

In Harlem, among other places. In January 2013, for every 100 taxi trips that ended in Harlem and East Harlem, 45
started there. In Midtown it was 103. The gap is widest at night: from 22:00 to 5:00 Harlem's number is 28, and from
7:00 to 10:00 in the morning it is 83. Harlem does not stand alone. Washington Heights has 20, Bedford-Stuyvesant 10 and
Bushwick 8, and in 24 of the 60 neighborhoods with enough trips to say, fewer than half as many trips start as end.

This dataflow asks for trips by their two ends, with **Match Trips**, the node of the
[Trips](../../packages/curio.trips@1/README.md) package. A query is a neighborhood, a region you draw, or an arrow from
one place to another. Maps and charts then show where its trips go, at which hours, and what they are like.

It is a port of TaxiVis, a system for exploring taxi trips, which Autark rebuilt.

Paper: Nivan Ferreira, Jorge Poco, Huy T. Vo, Juliana Freire, Cláudio T. Silva. [Visual Exploration of Big Spatio-Temporal Urban Data: A Study of New York City Taxi Trips](https://doi.org/10.1109/TVCG.2013.226). IEEE Transactions on Visualization and Computer Graphics, 2013.

The question is that of the paper's first case study, which looks at the first week of May 2011 and finds that taxis
serve Harlem poorly. The trips here are of another month, so this is the same question and not the same figures. The
rules that match a trip to a query are those of Autark's version
([urban-toolkit/autark](https://github.com/urban-toolkit/autark/tree/12fb678011d/usecases/src/taxivis)).

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack. The charts draw without it.

- **Downloaded on a pip install.** A pip install downloads the trips, 3.5 MB, from GitHub when Curio starts with
  `--with-examples`, or the first time the dataflow runs
  ([Installation from pip](../USAGE.md#installation-from-pip)). A clone has them already.
- **A run** takes about 20 seconds.

## Pipeline overview

```mermaid
flowchart LR
  subgraph Loading
    T[taxi-records · Data Loading<br/>the trips, each with its two ends]
    P[city-places · Data Loading<br/>the neighborhoods, and the area of the maps]
  end
  T --> L[menu-lists · Python<br/>the days and the names, for the menus]
  P --> L
  T --> W[trips-that-pass · Python<br/>some days, hours and amounts]
  L --> W
  P --> Q[drawn-queries · Map Editor<br/>regions and arrows to ask with]
  Q --> D[query-map · autk-grammar]
  Q --> A[asked-about · Python<br/>one more place, or the way to another]
  L --> A
  W --> M[matched-trips · Match Trips<br/>the trips that each query takes]
  A --> M
  M --> B[counts-by-place · Python<br/>starts and ends of each place]
  A --> B
  B --> D
  B --> E[place-maps · autk-grammar]
  A --> E
  B --> F[places-compared · Vega-Lite]
  M --> H[counts-by-time · Python<br/>the trips and their amounts, hour by hour]
  H --> I[hours-of-the-day · Vega-Lite]
  H --> J[through-the-days · Vega-Lite]
  M --> K[amounts-of-trips · Python<br/>what each trip is like]
  K --> N[amount-panes · Vega-Lite]
  M --> R[trip-ends · Python<br/>trips in each cell, and a sample of dots]
  A --> R
  R --> S[end-maps · autk-grammar]
  M --> U[small-map-cells · Python<br/>a map for each part of the day]
  A --> U
  U --> V[small-maps · Vega-Lite]
  M --> X[matched-trips-file · Data Export]
  O[taxi-note · Note<br/>what the dataflow asks, and how to use it]
```

Interaction edges, which the drawing leaves out, light the same things in two views at once: **Places compared** and
both maps of **Place map**, **What trips are like** and both maps of **Where trips start and end**, and **Queries** and
the map it is drawn on.

## Data

| Dataset | What it holds |
|---|---|
| `data.nyc.yellow-taxi-trips-2013-01` | 144,897 trips of yellow taxis in January 2013, one in 100 of all, with their two ends, times, distance, fare, tip and passengers |
| `data.taxivis.new-york-neighborhoods` | The outlines of 132 neighborhoods that came with TaxiVis |

[`scripts/build_taxivis_datasets.py`](../../scripts/build_taxivis_datasets.py) makes both from the files of Autark's
version. A trip in the file stands for 100, so the views show estimates for all trips.

## Step 1: Load the trips and the places (`taxi-records`, `city-places`)

The two Data Loading nodes are the only ones that know New York. **Trips** loads a row for each trip:

| Column | What it holds |
|---|---|
| `trip` | The trip's id |
| `started`, `ended` | When it started and ended, on the local clock |
| `start_lon`, `start_lat`, `end_lon`, `end_lat` | Its two ends, in degrees |
| `distance` | How far it went, in kilometres |
| `fare`, `tip`, `currency` | Its amounts, and the money they are in |
| `passengers` | How many people were in the taxi |
| `share` | The share of all trips that the file holds, 0.01 here |

**Places** hands on two layers. `places` has the outline of each neighborhood, its name in `place`, and in `query` the
name of the query it is part of as the dataflow opens. These are the four groups of the paper's Figure 8: Harlem with
East Harlem, Midtown, the Upper East Side, and the three Villages. `area` is a line around the part of the city that the
maps show.

## Step 2: Find the trips of each query (`matched-trips`)

**Trips of each query** takes the trips and the layers of shapes, and finds the trips that each query asks for:

```python
"""Match Trips.

Inputs: a table of trips, and layers of shapes: places, each with its name in
the column place, and what asks for trips, each row with the name of its query
in the column query. A shape asks for the trips with an end in it, at the end
that counts says, and a line for those from its start to its end. The widgets
name the trips' columns. Returns `trips`, each with the place it starts in and
the one it ends in, `matches`, a row for each trip that a query takes, and
`queries`, a row for each query.
"""

from match_trips import match_trips

return match_trips(input_0, input_1, trip=[!! trip !!], start=[!! start !!], end=[!! end !!])
```

The query for Harlem takes 2,718 trips of the file. They are in two parts, those that start in its places and those that
end there, and the views keep the two apart. A trip that starts in Midtown and ends in Harlem is in both queries, so the
four take 104,304 rows of 91,591 trips. The package's [README](../../packages/curio.trips@1/README.md) says what each
column of the layers does.

## Step 3: Read the answer (`counts-by-time`, `hours-of-the-day`, `counts-by-place`, `place-maps`, `places-compared`)

**By hour of the day** has a pane for each query, blue for the trips that start there and orange for those that end
there:

| Query | Start there | End there | Starts for every 100 ends | 7:00 to 10:00 | 10:00 to 22:00 | 22:00 to 5:00 |
|---|---|---|---|---|---|---|
| Harlem, East Harlem | 91,000 | 201,000 | 45 | 83 | 46 | 28 |
| Midtown | 2,433,000 | 2,363,600 | 103 | 52 | 115 | 152 |
| Upper East Side | 2,012,100 | 1,914,800 | 105 | 153 | 101 | 78 |
| The Villages | 1,589,200 | 1,343,800 | 118 | 178 | 95 | 153 |

In Midtown the balance turns over within a day: taxis bring people in the morning and take them away at night. In Harlem
they bring more people than they take in every hour of the day. It comes closest at 7:00, with 90.

**Place map** asks the same of all 132 neighborhoods. The left map shows how many of the trips of a place start there. At
50% as many start as end. Red is under it and blue is over it, and a place with half as many starts as ends is as red as
one with twice as many is blue. Harlem and East Harlem have 31%, which is 45 starts for every 100 ends. Gray is a place
with fewer than 50 ends in the file, too few to say. The airports lead the blue ones: JFK Airport has 71%, or 246 starts
for every 100 ends, and LaGuardia 62%, or 162. On the right, the darkest places are where the trips of the place asked
about go: 15.9% of those from Harlem and East Harlem stay in Harlem, 14.8% go to the Upper East Side and 11.3% to the
Upper West Side. Its menu has six other measures. The whole map is gray where the measure you choose has no number.

The menus of a node are on its **Widgets** tab, the toolbox in its header. On the dashboard they are on its tile.

**Places compared** ranks the 40 places where most trips end, those with the fewest starts for their ends first. Its menu
ranks every place by its trips instead, and says "too few" of one with fewer than 50 ends in the file. Click a
bar, and its place lights up on both maps. Double-click a place on a map to add it: its row lights up here too, and the
line below the rows gives the number of each. A second double click takes a place back, and one beside them all lets go
of every place on that map.

## Step 4: See where trips start and end, and light some (`trip-ends`, `end-maps`, `amounts-of-trips`, `amount-panes`)

**Where trips start and end** counts the trips in cells of 46 metres, on one color scale for both maps. Harlem is pale on
the map of starts and stronger on the map of ends. The maps open over all that is asked about. Turn the wheel to see the
rest of the city.

**What trips are like** shows one amount of the trips as a histogram and two of them against each other. Its menus choose
the amounts. A drag over either pane keeps those trips in the other one, and lights them in black on both maps:

1. Drag over the histogram from 20 to 32 minutes. 13% of Harlem's trips take that long, and 8% of the others'.
2. Compare the two maps: about 140 of the lit trips end in Harlem or East Harlem, and about 50 start there.
3. Double-click the pane to let go of them.

The maps light a sample, up to 1,500 trips of each query. To see its trips as dots, open the menu at the top left of a map
and click the eye beside **Dots: up to 1,500 trips of each query**. The eye beside **Trips that start in a cell**, or
**Trips that end in a cell**, hides the heat map.

## Step 5: Ask about another place and other trips (`menu-lists`, `asked-about`, `trips-that-pass`)

**Ask about** adds one more query to those of the map. It opens on the first of them, Harlem.

| Widget | What it asks |
|---|---|
| **Place** | The first query, all trips, or a neighborhood by its name. One that was taken off the map in **Queries** takes no trip, and the query's name says so |
| **Its trips** | Those that start or end there, that start there, or that end there |
| **Going to** | Only the trips from there to this other place. A first query that is an arrow has no place to go from, so this is left out |
| **Beside the others** | Off, it leaves the other queries out |

With **end there**, the trips that start there are not asked for, so no view gives a number for them. **Place map** and
**Small maps** open on where the trips go: the map is then gray and the small maps are empty. Choose where they come from in
both.

Choose JFK Airport under **Place**. The charts get a fifth query, **Small maps** shows its trips, and the maps of trip
ends draw back to show the airport too.

**Which trips** keeps some of the trips, for every query and every view:

- a day, a week or two from a day on;
- weekdays, weekends, or the days you tick;
- rush hours, nights, or the hours you tick;
- trips with one or two amounts in a range, such as 0 to 10 minutes.

When no trip passes, the views are empty and say so. At **nights**, 508 trips start at LaGuardia Airport for every 100 that
end there, and JFK Airport has too few to say.

The days and the names in these menus come from the data, by way of **Menus**.

## Step 6: Draw a region or an arrow (`drawn-queries`, `query-map`)

**Queries** is a Map Editor on **Query map**. To ask for the trips from Harlem to a part of the city that is no
neighborhood:

1. Choose the `regions` layer, then **Add areas**. Click the corners of the area on **Query map**, and double-click the
   last one.
2. Leave **query** empty, so that the region asks for nothing by itself, and click **Add area**.
3. Choose the `arrows` layer, then **Add lines**. Click in Harlem, then double-click in your region.
4. Give it a name in **query**, such as `Harlem to the region`, and click **Add line**.
5. **Commit edits** runs the nodes below, and the arrow gets a color, a pane and lines of its own.

A region with a name of its own asks for the trips with an end in it, and its **counts** says which end. Shapes with the
same name ask together. Draw it in `regions`: an area added to `places` gets only the ends that no other place has.

To move a neighborhood into one of the four groups, choose the `places` layer, then **Edit areas**. Click the neighborhood
on the map, pick the group in **query**, and click **Apply changes**. Pick **(empty)** to take one out of its group.

## Step 7: Set small maps side by side, and keep the trips (`small-map-cells`, `small-maps`, `through-the-days`, `matched-trips-file`)

**Small maps** draws a map for each part of the day, each of the first 14 days, each weekday or each query, with the
trips by the hour below it. It shows where the trips of the place asked about go, or where they come from.

**Through the days** shows the trips of each query over the month, or one of eleven other amounts, such as the fare for a
kilometre, in steps of an hour to a day. A mean divides by the trips that have the amount on record. **Trips under way**
counts a trip in each hour from the one it starts in to the one it ends in, and a longer step shows the mean of its hours.

**Export** writes the trips of every query to a file, with the query of each row.

To set two choices beside each other, such as two weeks, make a scenario of **Which trips**, **Trips of each query** and
the nodes after them, with **View → Define scenario**. Then click **Duplicate scenario** on its card, and change **From**
and **For** in the copy. The guide says more on [scenarios](../USAGE.md#scenarios).

## Dashboard

Every view but **Query map** is pinned to the dataflow's dashboard, with the controls of **Ask about** and **Which trips**
beside them. A visitor can ask about another place, choose other days and hours, change what a view shows, and drag over
**What trips are like** to light those trips on the maps. To ask with a region or an arrow, open the dataflow.

## Put in another city

Only the two loading nodes change:

1. Drop your own trips on **Trips**, and give their columns the names of Step 1 there. An end is a longitude and a
   latitude. A trip that lacks one end counts by the other, and an amount can be empty. An end too far off for the
   city's map projection, such as 0, 0, is left out of the maps. Set `currency` to the name of
   your money, and `share` to 1 if you have every trip.
2. Drop your own areas on **Places**, each with its name in `place`. Give the ones to ask about as the dataflow opens a
   name in `query`, and set the box of `area` to the part of the city that the maps show.

Every other node keeps its code and its settings. Another number that comes with your trips, such as a toll, is in the
tables of **What trips are like** already: add its column's name to the choices of its menus to show it.

## What the numbers do not say

- They count trips. Few starts can mean few taxis, or few people who look for one. The paper reads them as too few taxis.
- These are yellow taxis alone. In the summer of 2013 the city began to license
  [green ones](https://en.wikipedia.org/wiki/Boro_taxi), which people can hail in northern Manhattan and in the other
  boroughs.
- They are estimates from a sample. Harlem's 45 is right to within 4. The number of a place with 100 ends and 50 starts
  in the file is right to about a third.
- The paper finds higher tips on trips from Harlem. Here that depends on how one counts. Over all trips that start there
  a tip is 1.03 dollars, less than from Midtown (1.14) or the Villages (1.20). Over the trips with a tip on record it is
  2.46, the most of the four. The city [does not record tips paid in cash](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf),
  and Harlem has the fewest trips with one: 42%, where the others have 47% to 56%.
- The paper's lower fare for the distance does hold: 2.49 dollars a kilometre on trips from Harlem, where the others have
  2.74 to 2.79.
- A trip counts at the hour it starts, also where it is counted by its end.
- The outlines are TaxiVis's own, not the city's.

## How it differs from the paper and from Autark's version

| Here | In the paper | In Autark's version |
|---|---|---|
| A trip is in a time window when it starts in it | When both its ends are | The same as here |
| Starts and ends of a place are counted apart, and compared | Set side by side as two queries | Added together |
| Regions and arrows are drawn in a Map Editor, and a menu asks for any place | They are drawn on the map | The same as in the paper |
| A brush lights trips on the maps, and the ranges of **Which trips** count again | Ranges in the histograms | A brush counts again |
| The fare for a kilometre is all fares over all kilometres | The same over time, and each trip's own on the map | Each trip's own |
| The heat map counts trips, and its busiest 3% of the cells share the darkest color | Rides in an hour | The square root of the count, up to the busiest cell |
| Up to 1,500 trips of each query as dots, the same ones each time | Up to a million dots | 20,000 of each query, drawn at random |

Given the neighborhood that Autark's file has for each end, **Match Trips** takes the same trips as Autark's version in
all 84 queries that a test compares. With the neighborhoods found from the coordinates, as here, 48 are the same and no
other is off by more than 29 trips. Trips that move along the streets are left out: the records have no routes.
[Issue #1930](https://github.com/urban-toolkit/curio/issues/1930) maps each step and view of the original to a node here,
and says what was left out.
