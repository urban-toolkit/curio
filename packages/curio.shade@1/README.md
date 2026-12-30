# `curio.shade@1`: Shade

Sun and shade in a city, wherever it lies. **Sun Steps** lists where the sun
stands over a place, step by step through the hours you pick, for a day, a
season or a year. **Measure Shade** says for how long buildings shade the ground
of an area, a street, points, or walls and roofs. **Shade Casters** says which
buildings shade an area, and how much each.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its nodes are under **Shade** in the Tools panel's **Node Catalog**
dropdown.

## Nodes

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.shade/sun-steps` | Sun Steps | A layer of the place, a GeoDataFrame in any coordinate system, or the layers an Autark node hands on | A GeoDataFrame, a row for each step, with the place as its shape |
| `curio.shade/measure-shade` | Measure Shade | The buildings, the sun's steps, and where to measure | One table, `shade`: a raster of the ground, or a row for each area, line, point or building |
| `curio.shade/shade-casters` | Shade Casters | The buildings, the sun's steps, and the areas | One table, `casters`: a row for each building that shades the areas |

```
[ Buildings ] ───────────────────────► ○
[ A layer of the place ] ► [ Sun Steps ] ► ○ [ Measure Shade ] ──► [ a map, a chart, Python ]
[ Where to measure ] ────────────────► ○
```

Measure Shade and Shade Casters take the three from the top circle to the bottom
one. Both run in your browser, on its graphics card, so they need
[WebGPU](../../docs/USAGE.md#autark-node). Each hands on its new table alone, so
a chart of several scenarios takes one from each.

## Sun Steps

1. Connect a layer of the place, such as the area you study. The sun is taken
   over the middle of its box.
2. Give the layer the place's clock: a column `time_zone`, in the node that
   loads it.
3. Pick the days, the hours and the step on the node's **Widgets** tab, where it
   opens.

Its code holds these settings and one call of `sun_steps`, from the package's
module of the same name.

### The place's clock

The clock comes with the data, so the node's settings stay the same from one
city to the next. A loader in Python sets one column, with the name the
[tz database](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones) has
for the place's time zone:

```python
area["time_zone"] = "America/Chicago"
```

An Autark node that loads a city adds one more source, after the others, since
the first one sets the extent:

```json
{"type": "geojson", "outputTableName": "place", "geojsonObject": {"type": "FeatureCollection", "features": [
  {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.63, 41.88]}, "properties": {"time_zone": "America/Chicago"}}
]}}
```

- Of several layers, Sun Steps reads the one with a column `time_zone`. When
  more than one has it, the node stops and says how to name one in its code,
  such as by the chip `[!! input_0:place !!]` in place of `input_0`.
- With no `time_zone` at all, hours are counted by the sun, which is then
  highest at 12:00, over the first layer that has a shape. The node's output
  says so.

### Settings

| Widget | Default | What it holds |
|---|---|---|
| Days (`period`) | June solstice | **March equinox**, **June solstice**, **September equinox** or **December solstice**, the day it falls on by the place's clock; the **90 days from** one of them; the **Whole year**; or **From the first day** |
| First day, or any of the year (`first_day`) | 2027-01-01 | The day to start from, with **From the first day**. The other choices take its year |
| Days from the first day (`days`) | 1 | How many days, from 1 to 366, with **From the first day** |
| Hours of each day (`hours`) | By the clock | **By the clock**, the same hours each day, or **Sunrise to sunset** |
| Start by the clock (`start`) | `08:00` | The hour and minutes a day's hours begin, from 00:00 to 23:59 |
| Length by the clock (`length`) | 8 h | How long they last, up to 24 hours. 0 is one moment, a single step of 1 minute a day |
| Left out at sunrise and sunset (`margin`) | 1.5 h | With **Sunrise to sunset**, the hours left out at each end, where shadows are longest |
| Step (`step`) | 15 min | The minutes of a step. The last one of a day is shorter where no whole one is left |

A visitor of a dashboard can change all of them but the start, which is a text.

### What it gives

A row for each step, in the order of time:

| Column | What it holds |
|---|---|
| `day` | The day the step belongs to, such as `2027-06-21`. Hours that run past midnight stay with the day they began on |
| `month` | That day's month, 1 to 12 |
| `period` | The days picked, in words, the same in every row, such as `June solstice` or `61 days from 2026-11-01` |
| `time` | The place's clock at the middle of the step, written as if in UTC, such as `2027-06-21T08:07:30Z`, so that a chart shows the same hours in a browser anywhere |
| `clock` | The same as a clock shows it, such as `8:08 AM EDT` |
| `minutes` | How long the step lasts |
| `azimuth` | The way to the sun, in degrees clockwise from true north |
| `elevation` | How high it stands, in degrees above the horizon, as the air bends its light. Below 0 at night |
| `counted_from`, `counted_to` | When that day's hours began and ended, as a clock shows it |

Steps at night stay in the table, so a step's place in its day never moves.

### The hours of a clock

- Hours last as long as they do in real life. When the clocks change during a
  day's hours, its last step is an hour earlier or later on the clock.
- Where daylight saving skips a time, it is read past the gap: 2:30 AM is
  3:30 AM on the day the clocks go from 2:00 to 3:00.
- Where a time comes twice, it is the first of the two. Their steps have the
  same `time`, and `clock` tells them apart by their letters.
- An equinox or a solstice is one moment for the whole Earth, so its day can be
  another in another time zone: in 2027 the June solstice falls on June 21 in
  New York and on June 22 in Sydney.
- Near a pole there are days with no sunrise or no sunset. **Sunrise to sunset**
  then stops and says on which. Count hours by the clock for those.

## Measure Shade

1. Connect the buildings to the top circle, Sun Steps to the middle one, and
   where to measure to the bottom one: a park, a street, points, or the
   buildings themselves.
2. On the node's **Widgets** tab, where it opens, pick what to **Measure on** and
   how fine.
3. Run it. Connect its output to a map, a chart or a Python node.

### Settings

| Widget | Default | What it holds |
|---|---|---|
| Measure on (`measure_on`) | `cells` | What the bottom circle brings, and how it is measured. The words are below |
| Spacing (`spacing`) | 4 m | How fine: the side of a cell of ground, the longest piece of a line, and about the size of the pieces of a wall. Points need none |
| A result for each (`by`) | `period` | `period` counts all the steps together. `month`, `day` and `time` give a result for each month, each day or each step |
| Measures to give (`measures`) | `shade_minutes`, `shade_share` | The columns to give, or the bands of the raster. At least one |
| Sun directions as one within (`as_one`) | 2 degrees | Directions of the sun this close count as one, so a year takes few pictures of the city. A place is then about 2 minutes a day off, and at 5 degrees about 8. At 0 each step has its own |
| Building heights times (`height_factor`) | 1 | Makes every building taller or lower: 2 is twice as tall, from the same base |
| Building id column, if any (`id_column`) | `building_id` | The column of a building's id. Rows that share one are the pieces of one building. **Leave it empty when your buildings have no id:** each row is then a building |

A visitor of a dashboard can change all of them but the id column, which is a
text. The change runs in the visitor's own browser. Without WebGPU, the tile says
so, and the charts and maps keep what was saved.

**Measure on** takes one word of the pass that measures:

| Word | Connect to the bottom circle | It measures | It gives |
|---|---|---|---|
| `cells` | Areas | Their open ground, in square cells | A raster over their box. A cell outside them, or under a building, has no value |
| `inside` | Areas | The same cells, area by area | The areas, each with the mean of its open ground |
| `along` | Lines, such as streets | The ground along them | The lines |
| `points` | Points | Each at its own height, facing up | The points |
| `surfaces` | Buildings, with their ids | Their walls and roofs | A row for each building |

### What it gives

| Column | What it holds |
|---|---|
| `shade_minutes` | Minutes in shade a day, on average over the days |
| `longest_shade_minutes` | The longest shade without a break on any one day. For a row of many places, their mean |
| `sun_minutes` | The other minutes the sun is up |
| `shade_share` | The part in shade of the time the sun is up, from 0 to 1. The night does not count |
| `open_ground` | With `inside`, the square meters measured of an area |
| `faces` | With `surfaces`, the square meters measured of a building's walls and roofs |
| `sun_tolerance` | The degrees within which directions of the sun counted as one |

Each row keeps its shape and its own columns, and has the columns of the sun's
steps that are the same for all of them, such as `period`. A raster has a band
for each measure, by its name, so a map colors it by
`"getFnv": "shade_minutes"`.

- **By month, day or time,** a raster has a band for each measure and value, such
  as `shade_minutes_7`, for 31 values at most. Any other table has a row for each
  place and value, with no shape: draw those in a chart.
- **A wall that stands against a neighbor's counts as in shade,** all day long.
  So a building in a row of houses has more shade than one that stands alone.
- **Compare two scenarios only at the same tolerance,** which each row and each
  raster says, and over the same places.
- `surfaces` measures every building it is given. Hand it those of the area you
  study, not a whole city: past about 4 million points the node stops and says so.
- A building with no height stands 6 m above its base, as on an Autark map.
- To measure windows, each facing its own way, add `"normal": "normal"` beside
  `spacing` on the **Grammar** tab, with `points`, where the second `normal` is
  the column of the way each point faces.

### What to connect

- **OpenStreetMap Buildings and Stack Blocks** give `building_id`, and an Autark
  node that loads OpenStreetMap does too.
- **Any coordinate system** that has a code will do, in degrees, in meters or in
  feet, and the three inputs need not share one. For a dashboard that people open
  without an account, hand the node degrees, a UTM zone of WGS 84 or World
  Mercator: the page asks Curio's server about any other, which takes a sign-in.
- **An input of several layers,** such as an Autark node that loads a city, needs
  the name of the one to use. On the **Grammar** tab, open **Inputs** and put the
  layer's tag where the input's stands: `[!! input_0:table_osm_buildings !!]` in
  place of `[!! input_0 !!]`, and `[!! input_2:table_osm_parks !!]` in place of
  `[!! input_2 !!]`. The same node can feed both circles.
- **Two cities that one node draws** go into a
  [workspace](../../docs/USAGE.md#workspaces) each, in the nodes that load them.
  Both nodes work in the workspace their layers came in and hand their table on
  there, so nothing changes in them, as in
  [example 38](../../docs/examples/38-autark-solstice-sun-two-cities.md).
- **An area you drew in a new layer of a Map Editor** is such a layer too. Put its
  tag in place of `[!! input_2 !!]`. Until then the node takes the layer the Map
  Editor was given, and says so.
- **A building you want to try out** goes into the buildings' own layer in the Map
  Editor, with an id and a `height`.
- **Areas need open ground.** Both nodes stop, and say so, where buildings stand
  on all of it, or where the buildings themselves come in as the areas, which
  `surfaces` alone takes.

To hand the city on beside the new table, take its line out of `data` on the
**Grammar** tab.

## Shade Casters

It takes the inputs of Measure Shade, with areas on the bottom circle, and asks
from places on their open ground which buildings stand between them and the sun.
The buildings need ids.

| Widget | Default | What it holds |
|---|---|---|
| Buildings that count (`credit`) | `overlap` | Where several buildings stand between a place and the sun, `overlap` counts each of them, and `nearest` the first one alone |
| Places to ask from, at most (`points`) | 2000 | How many cells of open ground are asked, spread evenly over them |
| Spacing (`spacing`) | 4 m | The side of a cell |
| Sun directions as one within (`as_one`) | 2 degrees | As in Measure Shade |
| Building id column (`id_column`) | `building_id` | The column of a building's id |

It gives a row for each building that shades the areas, the one that shades them
most first, with the building's shape and its columns:

| Column | What it holds |
|---|---|
| `shade_area` | The square meters of the areas in its shade, on average over the time the sun is up |
| `shade_minutes` | The minutes a day it shades the open ground, on average over that ground |
| `share` | Its part of all the shade there, from 0 to 1. With `overlap` the shares can add up to more than 1, since two buildings can shade one place |
| `rank` | 1 for the building that shades the most |
| `sun_tolerance` | The degrees within which directions of the sun counted as one |

## Where it comes from

The steps are those of Autark's page of Shadow Accrual Maps
([`solar.ts`](https://github.com/urban-toolkit/autark/blob/12fb678011d/usecases/src/shadows/src/solar.ts)):
the sun at the middle of each step, and each day from the same time of the
clock. Over 2,144 steps in New York and Sydney, both give the same times, and,
from half a degree above the horizon up, the sun within 0.02 degrees of the same
place in the sky.

Measure Shade and Shade Casters measure as that page does: they look at the city
from the sun, one picture a direction, and a place that a building hides is in
shade for as long as the step is. Their documents hold one
[`shade` pass](../../docs/USAGE.md#shade), which gives the page's own minutes on
the city it was recorded on.

Paper: Fabio Miranda, Harish Doraiswamy, Marcos Lage, Luc Wilson, Mondrian Hsieh, Cláudio T. Silva. [Shadow Accrual Maps: Efficient Accumulation of City-Scale Shadows Over Time](https://doi.org/10.1109/TVCG.2018.2802945). IEEE Transactions on Visualization and Computer Graphics, 2019.

[`astral`](https://pypi.org/project/astral/) gives the sun's place and its
equinoxes and solstices, to some minutes. [`suntime`](https://pypi.org/project/suntime/)
gives sunrise and sunset.

## Skill

The package ships one skill for Curio's agents,
[`skills/shade/SKILL.md`](skills/shade/SKILL.md): which node answers which
question, how to wire the three circles, how to choose dates, hours and cells,
and how to read each column. Every agent on a dataflow that uses Shade lists it,
and a run that writes one of its nodes is handed it
([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

Curio installs the package's Python libraries with it: `astral`, `geopandas`,
`shapely` and `suntime`, which Curio's own nodes use too. Add it from the Node
Catalog.
