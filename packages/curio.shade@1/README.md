# `curio.shade@1`: Shade

Sun and shade in a city, wherever it lies. **Sun Steps** lists where the sun
stands over a place, step by step through the hours you pick, for a day, a
season or a year.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its node is under **Shade** in the Tools panel's **Node Catalog**
dropdown.

## Node

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.shade/sun-steps` | Sun Steps | A layer of the place, a GeoDataFrame in any coordinate system, or the layers an Autark node hands on | A GeoDataFrame, a row for each step, with the place as its shape |

## Sun Steps

```
[ A layer of the place ] ──► [ Sun Steps ] ──► [ what needs the sun ]
```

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

## Where it comes from

The steps are those of Autark's page of Shadow Accrual Maps
([`solar.ts`](https://github.com/urban-toolkit/autark/blob/12fb678011d/usecases/src/shadows/src/solar.ts)):
the sun at the middle of each step, and each day from the same time of the
clock. Over 2,144 steps in New York and Sydney, both give the same times, and,
from half a degree above the horizon up, the sun within 0.02 degrees of the same
place in the sky.

Paper: Fabio Miranda, Harish Doraiswamy, Marcos Lage, Luc Wilson, Mondrian Hsieh, Cláudio T. Silva. [Shadow Accrual Maps: Efficient Accumulation of City-Scale Shadows Over Time](https://doi.org/10.1109/TVCG.2018.2802945). IEEE Transactions on Visualization and Computer Graphics, 2019.

[`astral`](https://pypi.org/project/astral/) gives the sun's place and its
equinoxes and solstices, to some minutes. [`suntime`](https://pypi.org/project/suntime/)
gives sunrise and sunset.

## Setup

Curio installs the package's Python libraries with it: `astral`, `geopandas`,
`shapely` and `suntime`, which Curio's own nodes use too. Add it from the Node
Catalog.
