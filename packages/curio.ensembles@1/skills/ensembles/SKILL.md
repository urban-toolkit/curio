---
name: ensembles
description: >-
  Use this skill when a dataflow uses Ensembles (curio.ensembles@1) and a task writes, wires, fixes
  or explains its Ensemble Map node, a measure over a group of a simulation's runs in each cell, or
  its Ensemble Over Time node, the same for an area at each time, by run, by group and by interval,
  such as the share of a forecast's runs with heavy rain. It gives the forms the runs come in and
  how to gather them, which input goes where, how to choose a measure, a group and a limit, how to
  draw what the nodes return, what each of their stops means, and what a share of some runs can and
  cannot say, also when nobody names the package.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Ensembles package, curio.ensembles@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: ensemble-map ensemble-over-time
---
## Ensembles

An ensemble is many runs of one simulation, each set up another way: other options of the model, other starting data. Two nodes measure them, and both take any place, grid, variable and number of runs and times.

- **Ensemble Map**, `curio.ensembles/ensemble-map`: one time, each cell of the grid, over a group of runs. For "where do the runs agree on heavy rain at 1 am?".
- **Ensemble Over Time**, `curio.ensembles/ensemble-over-time`: every time, an area, by run and by group of runs. For "when does it rain in the valley, in which runs, and how much do they differ?".

Both call the package's module, `ensembles`, which a Python Computation node cannot import: a statistic over runs is always one of these two nodes.

### What the runs are

A raster whose bands are tagged `run`, the run's name or number, and `time`, such as `2001-01-01T03:00:00+05:30`. A band with no time, such as a total, has no `time` tag. The nodes apply the scale the file stores, and skip its no-data cells. Circle 0 takes:

- one raster, of any number of runs and times;
- a dict of rasters, one for each variable;
- a list of runs, each a raster or a dict of rasters. A run's dict may hold `about`, a row about the run, whose `run` names it. A run with `about` and no raster yet is left out.

Tag the bands in the loading node, with rasterio's `update_tags(band, run=..., time=...)`, and give the time on the local clock with its distance from GMT.

### Wiring

| Circle | What | Needed |
|---|---|---|
| 0 | the runs | yes |
| 1 | the table of the runs: a row for each, its name in `run`, and a column for each thing they differ in | to choose or compare groups |
| 2 | the area: a layer of polygons or points, such as a Map Editor's | no: the whole grid |
| 3 | Ensemble Map alone: the runs of another variable, for its condition | no |

- **Gather runs with a Simple View.** When each run comes from a node of its own, such as one in each scenario, connect them all to one Simple View, and the Simple View to circle 0 of these nodes. An edge adds or removes a run, with no code. A Data Pool hands the runs on whole too, but for a few rare cases in which it takes them apart and the nodes stop.
- **The circles fill from the top,** so an area wired with no table lands on circle 1. Then the call says so: `table=None, area=input_1`.
- **One input can bring several things.** When the loading node returns a dict, the call reads each by its key: `runs=input_0["rain"], table=input_0["runs"]`.
- **Every setting is a widget that a new node already has.** Set the widgets' values, and change only the inputs in the code. A setting typed into the code leaves a widget that does nothing. Only a setting that another node gives takes a widget's place, such as `time=input_1["time"]`.
- **Names, units, lowest values and intervals** come with the data when there is a table of the variables, with the columns `variable`, `unit`, `lowest` and `intervals`: pass `variables=input_0["variables"]`, and set the widget Variable to the name of the one variable the runs hold. Rasters in a dict need no name: their keys are the names.
- Keep `output_file=curio_output_file` in every `ensemble_map` call.

An Ensemble Map whose first input is a loading node's dict, and whose second is an area. All but the first line of the call is as the template has it:

```python
from ensembles import ensemble_map

return ensemble_map(
    runs=input_0["rain"], table=input_0["runs"], area=input_1, variables=input_0["variables"],
    output_file=curio_output_file,
    group_by=[!! group_by !!], group=[!! group !!], time=[!! time !!],
    measure=[!! measure !!], quantile=float([!! quantile !!]), limit=[!! limit !!], spread=[!! spread !!],
    condition_limit=[!! condition_limit !!], variable=[!! variable !!], unit=[!! unit !!],
)
```

### Choosing the measure

| The question | Measure |
|---|---|
| What do the runs say on the whole? | `mean`, or `quantile` at 50 when a few runs are far from the rest |
| How bad could it get? | `quantile` at 90. `maximum` rests on one run and one cell: say so |
| How many runs agree that it gets this bad? | `share`, with a limit |
| How far apart are the runs? | Ensemble Map's `spread`; Ensemble Over Time gives `spread`, `low` and `high` beside each value |

Over an area, a group pools every cell of every run:

- Its quantile is not the average of its runs' quantiles.
- Its spread also holds how much the values differ from place to place. For the runs alone, take a point, or compare the runs' own values in the table `runs`.
- `low` and `high` are twice the spread on each side: most of the values, and not a confidence interval.

### Choosing the group

- `group_by` names a column of the table of the runs. Ensemble Map also needs `group`, one of its values; Ensemble Over Time gives every group, and all the runs together as `All`.
- Group by the one thing the question is about. In runs that hold every mix of the options, each group then has the same mix of the others, and a difference between two groups comes from that option.
- `group_by="run"` makes each run a group: the map of a single run.
- A table with only some of the runs counts only those.

### Choosing the limit

- A limit is in the variable's unit, and reached when equal or above. For several variables, give a dict: `limit={"rain": 10, "wind": 15}`.
- Take one that means something where the data is from, such as the level of a warning, or one of those the table of the variables lists. A share of 0 or of 100 everywhere says that the limit is too high or too low to tell the runs apart: try the next one.
- State what the value is a total or a reading of: 10 mm in 3 hours is another limit than 10 mm in a day.

### What a share can and cannot say

Three numbers are easily mixed up. Say which one you give:

- Ensemble Map's `share`: at one cell, the share of the group's **runs** that reach the limit;
- Ensemble Over Time's `share`: the share of the **cells**, of one run or of all the runs of a group;
- `runs_reached`: how many runs reach it in **at least one cell** of the area.
- `id`: names the row and no other, in all three tables. Pick from a chart by it, in a selection tag or a linked view.

Many runs can reach a limit somewhere while the map stays low everywhere: they agree that it happens, and not where.

- **It is a count of runs, not a probability.** Of 32 runs, each is 3 points: 12.5% is 4 runs, and 3% is one. Give the count beside the share, "4 of 32 runs", and never decimals.
- **The runs are not random draws.** They differ in options that someone chose, and nothing says that each option is as likely to be right. So "12.5% of these runs have it" is true, and "there is a 12.5% chance of it" is not.
- **None is not never.** No run of 32 reaching a limit does not make it impossible. Runs of one model share its faults.
- **A small difference is a run or two.** 5 of 40 against 3 of 40 is two runs. Name them, with the rows of `runs` where `reached` is true.
- **Agreement is not truth.** These nodes compare runs with each other, never with what happened. Only an observation can say which was right.
- With a condition, the share is among the runs that meet it, which can be two. The raster's second band says how many: show it, or hide the cells where it is small.

### What comes out

- Ensemble Map returns a raster of two bands: `band_1`, the measure or the spread, and `band_2`, how many runs it stands on. A cell with no value is outside the area, or no run was left to count there. An Autark map draws it as `{"dataRef": "input_0", "getFnv": "band_1"}`. Give the maps of one measure one color scale.
- The difference of two maps is a Raster Calculator node of the Rasterization package, `raster_calculate("subtract", [input_0, input_1], output_file=curio_output_file)`, in colors centered on 0.
- Ensemble Over Time returns a dict of three tables: `runs`, a row for each run and time; `groups`, a row for each group and time; and `intervals`, the share of each group's cells in each interval. A Vega-Lite chart reads one table and not a dict, so put a Python Computation node between, whose code is `return [!! input_0:groups !!]`.
- `groups` draws a line for each group with a band from `low` to `high`; `runs` a matrix of runs by time; `intervals` bars that add up to 100. Use `time` for the axis, and `measure` and `unit` for its title.
- With several variables, filter by the column `variable` first.

### When a node stops

Its message names what there is, so take the name from it:

- "is a table with a column run, and not": circle 1 holds something other than the table of the runs. When that is another run, gather all the runs with one Simple View, and connect it to circle 0. When it is a loading node's dict, read the table from it by its key.
- "one flat list", or "Mixing dicts with non-Series", which stands for the same when `about` is a table: a Data Pool took the runs apart. Put a Simple View in its place, which never does. Write no code that puts the parts together again.
- "does not say which run it holds": tag the bands with `run` in the loading node, or give each run `about` with its `run`.
- "have no raster yet": every run given is only a row about it. Nothing is wrong with the nodes: run them again once a run has output.
- "on another grid": bring the runs to one grid where they are loaded. These nodes resample nothing.
- "has no column", "has no group", "No run has a band at": the name or the time is not in the data. Use one it lists.
- "hold run ... at": two runs have one name. Give each its own in `about`, which happens after a scenario is duplicated.
- "holds the center of no cell": the area is smaller than a cell or beside the grid. Take a larger one, or a point.
