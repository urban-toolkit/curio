---
name: shade
description: >-
  Use this skill when a dataflow uses Shade (curio.shade@1) and a task asks how long buildings shade
  a park, a street, a window or the walls and roofs of buildings, how much sun a place gets, which
  buildings cast the shade, where the sun stands through a day, a season or a year, or what a new or
  taller building changes in any of it. It gives the nodes Sun Steps, Measure Shade and Shade
  Casters, how to wire their circles, how to choose the days, the hours, the cells and the
  tolerance, how to read each column, how to compare two scenarios, and what each of their stops
  means, also when nobody names the package.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Shade package, curio.shade@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: sun-steps measure-shade shade-casters
---
## Shade

| The question | The node |
|---|---|
| Where does the sun stand, step by step, on these days? | **Sun Steps**, `curio.shade/sun-steps` |
| How long is this area, street, point or building in shade? How much sun does it get? | **Measure Shade**, `curio.shade/measure-shade`, after a Sun Steps |
| Which buildings shade this area, and how much each? | **Shade Casters**, `curio.shade/shade-casters`, after a Sun Steps |

The place, its clock and its buildings come with the layers that are wired in, so the same nodes serve any city. Write no Python that casts shadows: its answers would differ from these.

A node's content is whole as it comes. A plan or a node.create leaves it empty and names only the widgets whose values differ from the defaults below. node.settings.write changes them later.

### Who runs them

Sun Steps runs on the server. **A person runs Measure Shade and Shade Casters:** they compute on the graphics card of a browser, and the server has none.

- Once you add one of the two, or change a widget of it, ask the person to run it. A run or a try on the server leaves both out.
- node.runtime.read says how the last run went, in the node's own words.
- node.output.read and node.check answer `browser-only` for both, after a run too. For their numbers, add a Python Computation node after one that returns the rows you need, and ask the person to turn on its **Save output dataset** and run it: that node's rows you can read. view.picture shows the map or the chart after them as the person sees it.
- A visitor of a dashboard can change every widget of the two but the id column. Their browser needs WebGPU: without it the tile says so, and what was saved stays.

### Wire the circles

| Circle | What | It needs |
|---|---|---|
| 0, the top one | the buildings | footprints with a `height` in meters, and `min_height` for a part above the ground. One with no height stands 6 m tall |
| 1 | the sun's steps | a Sun Steps node |
| 2, the bottom one | where to measure: areas, lines, points, or buildings for their walls and roofs. Shade Casters takes areas | open ground, for areas |

- **Bring more buildings than stand in the area.** Those around it shade it too: under a low sun, a shadow is several times as long as its building is tall.
- **Ids.** `id_column` names the column of a building's id, and rows that share one are the pieces of one building. When the buildings have none, set it to `""`, and each row is a building. Shade Casters and `surfaces` cannot go without ids.
- **An input that brings several layers** needs the tag of the one to use, in the node's document: `[!! input_2:parks !!]` in place of `[!! input_2 !!]`. Read the document with node.read, change that tag alone, and write it back whole: the other tags, and the drops at its end, stay. One node can feed circles 0 and 2.
- **An area drawn in a new layer of a Map Editor** is one of those: until its tag is there, the node takes the layer the Map Editor was given, and says so. A building to try out is drawn in the buildings' own layer, with an id and a `height`.
- Each input can be in a coordinate system of its own, in degrees, meters or feet.
- **Sun Steps** takes a layer of the place, and stands the sun over the middle of its box. A column `time_zone` of that layer names the place's clock, as the tz database calls the zone, and the node that loads the layer sets it. Without it, hours are counted by the sun, which is highest at 12:00.

### Choose the days and the hours

| Sun Steps widget | Type | Default | What it holds |
|---|---|---|---|
| `period` | choice | `June solstice` | `March equinox`, `June solstice`, `September equinox`, `December solstice`, `90 days from the` and one of those, `Whole year`, or `From the first day` |
| `first_day` | date | `2027-01-01` | the day to start from. The other choices take its year |
| `days` | number | 1 | how many days, with `From the first day` |
| `hours` | choice | `By the clock` | or `Sunrise to sunset` |
| `start`, `length` | text, number | `08:00`, 8 | the same hours each day, by the clock |
| `margin` | number | 1.5 | the hours left out after sunrise and before sunset |
| `step` | number | 15 | the minutes of a step |

- Shadows are longest on the solstice of the place's winter, December north of the equator and June south of it, and shortest on the other. The part of the day in shade is largest then. Its minutes need not be, since the day is short.
- Take the hours people use the place. To compare days of different lengths, take `Sunrise to sunset` and read `shade_share`.
- A year needs no short steps: 30 or 60 minutes.
- Say which days and hours were counted beside every number: 340 minutes of shade are two fifths of a day of 14 hours, and nearly all of one of 6.

### Choose how to measure

| Measure Shade widget | Type | Default | What it holds |
|---|---|---|---|
| `measure_on` | choice | `cells` | the table below |
| `spacing` | number | 4 | in meters: the side of a cell, the longest piece of a line, about the size of the pieces of a wall |
| `by` | choice | `period` | `period` counts all steps together. `month`, `day` or `time` gives a result for each |
| `measures` | checkbox-group | `["shade_minutes", "shade_share"]` | those, and `longest_shade_minutes` and `sun_minutes` |
| `as_one` | number | 2 | the degrees within which directions of the sun count as one |
| `height_factor` | number | 1 | makes every building that many times as tall |
| `id_column` | text | `building_id` | as above |

| `measure_on` | Circle 2 brings | It gives |
|---|---|---|
| `cells` | areas | a raster of their open ground, for a map of one place |
| `inside` | areas | the areas, each with the mean of its open ground, to rank or chart many |
| `along` | lines | the lines, such as the sides of a street |
| `points` | points | the points, each at its own height, facing up. Windows face their own way once `"normal"`, beside `spacing` in the document, names the column of it |
| `surfaces` | buildings | a row for each building, for its walls and roofs together |

- 2 to 4 m suit a park, 1 m a yard. A smaller cell takes longer and changes a mean little.
- **What counts as one direction.** The node takes a picture of the city from each direction of the sun, and a year has thousands. With those within 2 degrees as one, a place is about 2 minutes a day off, and within 5 about 8. Take 0 for a single day, and 2 for a season or a year.
- **`surfaces` measures every building it is given.** Hand circle 2 the buildings of the area, never all those of a city: past about 4 million points the node stops.
- With `by`, `cells` gives a band for each value, for 31 at most, and anything else a row for each place and value.

Shade Casters has `credit` (choice, `overlap`: where several buildings stand between a place and the sun, each counts; or `nearest`: the first alone), `points` (2000, the most places on the open ground it asks from), `spacing` (4), `as_one` (2) and `id_column`.

### Read the columns

- `shade_minutes`: the minutes a day in shade, on average over the days. `sun_minutes`: the other minutes the sun is up. `longest_shade_minutes`: the longest shade without a break on any one day.
- `shade_share`, 0 to 1: the part in shade of **the minutes the sun is up**. The night does not count.
- `open_ground`: the square meters measured of an area, without its buildings. An area that is all buildings has 0, and no minutes. `faces`: those of a building's walls and roofs.
- **A wall that stands against a neighbor's counts as in shade all day.** So a house in a row has more shade than one that stands alone: say it wherever you rank buildings.
- `sun_tolerance`: the `as_one` it was measured with.
- Of Shade Casters: `shade_area`, the square meters in a building's shade, on average while the sun is up; `shade_minutes`; `share`, its part of all the shade there; and `rank`. With `overlap` two buildings can shade one place at once, so the shares can add up to more than 1: never add them, and take `nearest` to split the shade up.

### Draw it

- A map draws the raster by the name of a band, `{"dataRef": "[!! input_0 !!]", "getFnv": "shade_minutes"}`, or by month `shade_minutes_7`, which is July. It colors areas, lines and buildings by the column of the same name.
- Rows by `month`, `day` or `time` have no shape, since they would lie over one another. A chart draws them, such as a line of `shade_share` over `time` for each area.
- Each node hands on one table alone, so a chart or a Python Computation node reads it with no code between.

### Compare two scenarios

- Give each scenario its own buildings and its own Measure Shade, both fed by one Sun Steps and one layer of places. All else is the same: `measure_on`, `spacing`, `by`, and above all `as_one`. **Only results with the same `sun_tolerance` compare:** another one moves a place by minutes by itself.
- Two tables: join them by the area's own id in a Python Computation node, and subtract. Two rasters of the same areas: the Raster Calculator of the Rasterization package, `subtract`, in colors centered on 0.
- A difference of about 2 minutes a day, at 2 degrees, can come from the tolerance alone.
- For what a new building adds, take the Shade Casters of its scenario and read the row with its id.

### When a node stops

- *carries several layers*: name one by its tag. *On input_2 it took ...*: a layer drawn in a Map Editor is there, and its tag is not.
- *holds the buildings themselves*, or *buildings stand on all the ground of*: circle 2 needs areas with open ground. For walls and roofs, set `measure_on` to `surfaces`.
- *holds no areas*, *no lines* or *no points*: `measure_on` is not for what circle 2 brings.
- *have no "building_id"*: name the right column in `id_column`, or set it to `""`. *set objectIdProperty*: this one needs ids, so give the buildings a column of them.
- *has no such column*, of `period`, `month`, `day` or `time`: circle 1 holds another table than a Sun Steps node's.
- *the sun is never up*: the hours of Sun Steps are at night there. Look at the place's clock too.
- *finds no point to measure*: the areas are smaller than a cell. Take a smaller `spacing`. *a pass takes*: there are too many. Take a larger one, or fewer places.
- *a system Curio cannot move to metres here*: the layer names no coordinate system with a code. Set it in the node that makes the layer.
