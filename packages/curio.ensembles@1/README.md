# `curio.ensembles@1`: Ensembles

Statistics over the runs of a simulation: many runs of one model, each set up
another way, such as a weather forecast made with every mix of the model's
options. **Ensemble Map** looks at each cell of the grid at one time, over a
group of the runs. **Ensemble Over Time** looks at an area at every time, run by
run and group by group.

Both work on any place, grid, variable and number of runs and times. They take
all of that from the data they are handed.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its two nodes are under **Ensembles** in the Tools panel's **Node
Catalog** dropdown.

## Nodes

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.ensembles/ensemble-map` | Ensemble Map | The runs, and optionally the table of the runs, an area and the runs of another variable | A RASTER of two bands: a measure over a group of runs in each cell, and how many runs it stands on |
| `curio.ensembles/ensemble-over-time` | Ensemble Over Time | The runs, and optionally the table of the runs and an area | A dict of three tables: `runs`, `groups` and `intervals` |

## The runs

A run is a raster, or several, whose bands say in their tags what they hold:

| Tag | What | |
|---|---|---|
| `run` | The run's name or number | Needed, unless the run's own row names it |
| `time` | The time of the band, on the clock the data is to be read by, such as `2001-01-01T03:00:00+05:30` | Left out for a band that has none, such as a total |

The file gives the scale of its numbers, its value for a gap, its grid and its
coordinate system. Both nodes apply the scale. Input circle 0 takes the runs in
one of three forms:

- **A raster** of any number of runs and times.
- **A dict of rasters,** one for each variable, such as `{"rain": ..., "wind": ...}`.
  Ensemble Map then gives a dict of rasters under the same keys, and Ensemble
  Over Time stacks the rows of all the variables, told apart by the column
  `variable`.
- **A list of runs,** each a raster or a dict of rasters. A run's dict may also
  hold `about`, a row about the run (a dict, or a table of one row), whose `run`
  names it. The rows of all the runs are then the table of the runs.

**Gather runs with a Simple View.** When each run comes from a node of its own,
such as one in each scenario, connect them all to a **Simple View**, and the
Simple View to the nodes of this package. An edge adds a run or takes one away,
with no code. A **Data Pool** will not do: unless the whole dataflow runs on the
server, it takes each run apart and hands the parts on as one flat list. The
nodes then stop with a message that says so. When `about` is a table, what they
say is `Mixing dicts with non-Series`.

Runs can be of different lengths. At a time that a run lacks, it is left out,
and the counts say how many runs are left. A run whose dict holds `about` and no
raster yet, such as one that has not begun, is left out altogether. So a list can
hold runs that are done, that still grow and that wait.

### The table of the runs

A row for each run: its name in `run`, and a column for each thing the runs
differ in, under any name. Its columns are what runs are grouped by. Only the
runs in the table count, so a table of some of the runs is a choice of them.

### The table of the variables

A variable's name, unit, lowest value and intervals are settings of the nodes.
Any setting can come from another node, as the column of a table of one row, such
as `limit=input_1["limit"]`. These four can also come with the data, as a table
with the columns `variable`, `unit`, `lowest` and `intervals`, given to the call
as `variables`, or held by a run's dict under `variables`. A setting wins over the
table.

### An example

A Data Loading node hands on the runs with their tables:

```python
return {
    "rain": curio_load_data("data.x-weather.rain-2011"),
    "runs": curio_load_data("data.x-weather.runs-2011"),
    "variables": curio_load_data("data.x-weather.variables-2011"),
}
```

An Ensemble Map wired to it reads each by its key. Only the first line of the
call changes:

```python
from ensembles import ensemble_map

return ensemble_map(
    runs=input_0["rain"], table=input_0["runs"], variables=input_0["variables"],
    output_file=curio_output_file,
    group_by=[!! group_by !!], group=[!! group !!], time=[!! time !!],
    measure=[!! measure !!], quantile=float([!! quantile !!]), limit=[!! limit !!], spread=[!! spread !!],
    condition_limit=[!! condition_limit !!], variable=[!! variable !!], unit=[!! unit !!],
)
```

With **Group by** at `Cloud Microphysics`, **Group** at `Kessler`, **Time** at
`2011-01-12T01:00:00-02:00`, **Measure** at `share`, **Limit** at `10` and
**Variable** at `Rain`, each cell holds the share of the 40 Kessler runs with
10 mm of rain or more in the 3 hours to 1 am.

## Ensemble Map

| Setting | What it is |
|---|---|
| Group by, and Group | A column of the table of the runs, and one of its values. With neither, all the runs. `run` is a column too, so one run is a group |
| Time | One of the times the bands name. Not needed when they name one or none |
| Measure | `mean`, `quantile`, `maximum`, or `share`, the share of the runs that reach the limit |
| Quantile | From 0 to 100, for `quantile` |
| Limit | A number in the variable's unit, for `share`. For several variables, a dict by variable in the code |
| Spread around the measure | The raster then gives how far the runs lie from the measure, in its place. A share has none |
| Condition's limit | With the runs of another variable on circle 3: only the runs in which it reaches this limit, in that cell and at that time, count |
| Variable, and Unit | What the values are, for the words on the raster |

The raster has two bands on the grid of the runs. The first is the measure, in
the variable's unit, or in % for a share. The second is how many runs it stands
on in each cell: a share of 2 runs and one of 40 then look different. Its bands'
descriptions say what each holds. A cell outside the area, or where no run is
left to count, has no value.

## Ensemble Over Time

Its settings are Group by, Measure, Quantile, Limit, Variable and Unit, as
above, and two more:

| Setting | What it is |
|---|---|
| Intervals part at | The numbers that part one interval of values from the next, such as `[5, 10, 15]` |
| Lowest value | What the variable cannot go under, so that a band stops there |

It returns three tables:

| Key | A row for | Columns |
|---|---|---|
| `runs` | Each run and time | `run`, `group`, `about`, `time`, `hour`, `value`, `spread`, `cells`, `reached` |
| `groups` | Each group and time, and all the runs together as `All` | `group`, `time`, `hour`, `value`, `spread`, `low`, `high`, `runs`, `cells`, `runs_reached` |
| `intervals` | Each group, time and interval | `group`, `time`, `hour`, `interval`, `from`, `to`, `share` |

- All three also have `variable`, `measure` and `unit`, the same in every row of
  a variable, so that a chart can say what it shows.
- All three have an `id`, such as `Rain, Kessler, 2011-01-12 01:00:00-02:00`, which no
  other row has. A chart is picked from by it, for a selection tag or a linked view.
- `time` is on the clock of the bands, without its distance from GMT, so a chart
  shows the same hour in a browser anywhere. `hour` counts from the first time.
- `about` holds the run's row of the table of the runs in words.
- `low` and `high` are the value less and plus twice the spread.
- `cells` and `runs` say how many were counted. `reached` says whether any cell
  reaches the limit in that run, and `runs_reached` counts such runs.
- A Vega-Lite chart draws one table. Put a Python Computation node between that
  hands one on: `return [!! input_0:groups !!]`.

## The rules both follow

1. A cell with no value is left out of everything, and where nothing is left to
   count, the result has no value, and never 0.
2. An area counts the cells whose center lies in it, in any coordinate system. A
   point stands for the cell that holds it. A layer with no shape is the whole
   grid.
3. To reach a limit is to be equal to it or above it.
4. A quantile is interpolated in a straight line between the two nearest values.
5. A group over an area pools every cell of every run. Its quantile is not the
   average of its runs' quantiles.
6. The spread is the root of the mean squared distance to the measure. Around
   the mean, it is the standard deviation. Around anything else it is larger.
7. A share has no spread, and so no `low` and `high`.
8. An interval holds its lower end and not its upper one, and a group's shares
   at one time add up to 100.
9. Values are compared in the variable's unit, as finely as the file holds them.
10. What cannot be done, such as a group the table does not have, a time the
    bands do not name or two grids that differ, stops the node with a message
    that names what there is.

## The method, and where this differs from it

The method is that of x-weather, whose interface shows these statistics for 160
runs of a weather model. ProWis builds on it.

Paper: Carolina Veiga Ferreira de Souza, Priscila da Cunha Luz Barcellos, Lhaylla Crissaff, Marcio Cataldi, Fabio Miranda, Marcos Lage. [Visualizing simulation ensembles of extreme weather events](https://doi.org/10.1016/j.cag.2022.01.007). Computers & Graphics 104, 162-172, 2022.

Paper: Carolina Veiga Ferreira de Souza, Suzanna Maria Bonnet, Daniel de Oliveira, Marcio Cataldi, Fabio Miranda, Marcos Lage. [ProWis: A Visual Approach for Building, Managing, and Analyzing Weather Simulation Ensembles at Runtime](https://doi.org/10.1109/TVCG.2023.3326514). IEEE Transactions on Visualization and Computer Graphics 30(1), 738-747, 2024.

The package's tests run it on recorded input of both and hold it to what their
own code returned. It differs in this:

- **Missing values.** Both store a missing value as 0 and count it as 0. Here it
  is left out.
- **A condition that no run meets.** x-weather gives a chance of 0% there. Here
  the cell has no value.
- **The band.** The paper of x-weather describes twice the standard deviation.
  Its code takes twice the spread around the measure shown, and so does this.
- **The lowest value.** x-weather stops a band at 0 for rain alone. Here a band
  stops at the lowest value of any variable that has one.
- **A limit on rain.** ProWis's maps ask for more than the limit, and its other
  views for the limit or more. Here it is the limit or more everywhere.

## Data to try it on

The Data Catalog holds x-weather's 160 runs for the storm of January 2011 in the
mountains of Rio de Janeiro: `data.x-weather.rain-2011` and
`data.x-weather.k-index-2011`, with the tables `data.x-weather.runs-2011` and
`data.x-weather.variables-2011`. The two rasters hold scaled whole numbers. A map
wired straight to one shows those numbers, and not millimeters.

## Skills

The package ships one skill for Curio's agents,
[`skills/ensembles/SKILL.md`](skills/ensembles/SKILL.md): how to wire both nodes,
how to choose a measure, a group and a limit, and what a share of some runs can
and cannot say. Every agent on a dataflow that uses Ensembles lists it, and a run
that writes one of its two nodes is handed it
([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

Curio installs the package's Python libraries with it: `rasterio`, `geopandas`,
`numpy`, `pandas` and `shapely`. Add the package from the Node Catalog.
