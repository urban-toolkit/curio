# Example: How likely was the heavy rain of 11 January 2011, by each scheme of a weather model?

A weather model computes the clouds, the ground and the air near it with **schemes**, and offers several of
each. x-weather compares many runs of one model, each with another mix of schemes. Here they are 160 runs of
the night of 11 January 2011, when heavy rain fell on the mountains north of Rio de Janeiro.

The answer depends on the clouds' scheme. With **Kessler**, 17 of 40 runs have 10 mm of rain in 3 hours
somewhere in the region at 1:00, and 7.7% of all their cells do. With **WSM6** it is 4 runs and 0.2%. With
**Goddard** and **Eta (Ferrier)** it is none.

Paper: Carolina Veiga Ferreira de Souza, Priscila da Cunha Luz Barcellos, Lhaylla Crissaff, Marcio Cataldi, Fabio Miranda, Marcos Lage. [Visualizing simulation ensembles of extreme weather events](https://doi.org/10.1016/j.cag.2022.01.007). Computers & Graphics 104, 162-172, 2022.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

- **Downloaded on a pip install.** A pip install downloads the runs, 30 MB, from GitHub when Curio starts with
  `--with-examples`, or the first time the dataflow runs
  ([Installation from pip](../USAGE.md#installation-from-pip)). A clone has them already.
- **A run** takes less than a minute. Measuring the region at every time is the longest step, a few seconds.

## Pipeline overview

```mermaid
flowchart LR
  G[runs-guide · Note<br/>what the dataflow shows]
  V[two-variables · Python<br/>which variables to load] --> R[runs-2011 · Data Loading<br/>160 runs of both, and their tables]
  P[region-and-borders · Data Loading<br/>the region and the municipalities] --> E[drawn-region · Map Editor<br/>the region, to redraw]
  E --> RM[region-map · autk-grammar<br/>where the region is drawn]
  E <-.-> RM
  E --> L[region-edge · Python<br/>the region's edge, and a sheet for the lens]
  R --> C[menu-choices · Python<br/>what there is to choose from]
  C --> S[measure-settings · Python<br/>the process, the measure, the limits]
  C --> T[chosen-time · Python<br/>the time to show]
  subgraph Map 1
    S --> A1[map-1-scheme · Python<br/>the scheme of map 1]
    A1 --> A2[map-1-runs · Ensemble Map<br/>the first variable, in each cell]
    A1 --> A3[map-1-lens · Ensemble Map<br/>the second one, for the lens]
  end
  subgraph Map 2
    S --> B1[map-2-scheme · Python<br/>the scheme of map 2]
    B1 --> B2[map-2-runs · Ensemble Map<br/>the first variable, in each cell]
    B1 --> B3[map-2-lens · Ensemble Map<br/>the second one, for the lens]
  end
  R --> A2 & A3 & B2 & B3
  S --> A2 & A3 & B2 & B3
  T --> A2 & A3 & B2 & B3
  A2 --> D[map-difference · Raster Calculator<br/>map 1 less map 2]
  B2 --> D
  A3 --> DL[lens-difference · Raster Calculator<br/>the same, for the lens]
  B3 --> DL
  A2 & B2 & D & A3 & B3 & DL & L --> M[three-maps · autk-grammar<br/>the three maps, and their lens]
  R & S & E --> O[runs-and-schemes · Ensemble Over Time<br/>the region, at every time]
  O & S --> O1[by-run · Python<br/>the table by run]
  O & S --> O2[by-scheme · Python<br/>the table by scheme]
  O & S --> O3[by-interval · Python<br/>the table by interval]
  A1 & B1 & T --> N[shown-now · Vega-Lite<br/>what the maps show]
  O1 & T & A1 & B1 --> W1[run-matrices · Vega-Lite<br/>every run at every time]
  O2 & T --> W2[scheme-lines · Vega-Lite<br/>each scheme over time]
  O2 & T & A1 & B1 --> W3[time-values · Vega-Lite<br/>each scheme at the chosen time]
  O3 & T & A1 & B1 --> W4[interval-bars · Vega-Lite<br/>how the values are spread]
```

The dotted edge is an interaction edge: it carries what a person picks on the map to the Map Editor, never data.

## Data

- `data.x-weather.rain-2011` and `data.x-weather.k-index-2011`, in the Data Catalog: rain, and the K-index, which
  says how prone the air is to storms, in 160 runs of the WRF model. Each is a raster of 57 by 96 cells of about
  1 km, with a band for each run and each of 25 times, three hours apart.
- `data.x-weather.runs-2011`: the scheme each run has of five processes: cloud microphysics, cumulus convection,
  surface layer, land surface and planetary boundary layer.
- `data.x-weather.variables-2011`: each variable's unit, and the limits and the intervals the paper asks about.
- `data.ibge.rio-de-janeiro-municipalities`: the borders of the municipalities.
- **Rain is the total of the 3 hours** that end at the time shown. The K-index is its value at that time.
- **The hours are local,** two hours behind the GMT of the paper. Its 3:00 GMT is 1:00 here.

## Ask and look

1. Open the dataflow, click **Run All**, and open the dashboard from **Share → Open dashboard**.
2. **Maps** shows, in each cell, the share of a scheme's runs with 10 mm of rain or more. Map 1 has the 40 runs
   with WSM6, map 2 those with Kessler, and the third map is map 1 less map 2. A cell where no run reaches the
   limit is clear: 91% of them for WSM6, and 9% for Kessler, where the share goes up to 30%.
3. **Runs by time** shows why. Each column is a run and each row a time, and a cell's color is the share of the
   region with 10 mm or more. Around 1:00 Kessler has a few dark columns among many pale ones.
4. **Schemes over time** has a line for each scheme, over all the cells of its runs. Kessler's is highest at
   22:00 on 11 January, at 8.2%, and WSM6's only at 16:00 the next day, at 8.6%. Click a name in the legend to see
   that line alone, and again to see all.
5. Pick another **Time**, or another **Scheme** for a map.
6. In **Settings**, compare the runs by the **Planetary Boundary Layer**. With MYNN3, 20 of 80 runs reach 10 mm
   somewhere, and with MRF 1 of 80. By **Cumulus Convection**, BMJ has the most: 8.3% of the cells.
7. Untick **Hide the lens** in **Maps**. A frame opens on the region, on all three maps. Inside it they show the
   share of the runs whose K-index reaches 35 °C: there, 94% of the cells of Kessler's runs, and 13 to 29% of the
   other schemes'. A gray cell has no value: the ground is too high there for the K-index. Drag the lens by its
   inside to look elsewhere, or by a side or a corner to resize it. It moves on all three maps, and nothing runs.
8. The lens can also answer a question about both variables: of the runs with a high K-index, how many have the
   rain? In **Variables**, set **Maps and charts** to K-index and **Inside the lens** to Rain. In **Settings**, tick
   **Count inside the lens only the runs that reach the first limit**. In **Maps**, set the first scale to 0 to 100
   and the lens's to 0 to 30. In the region it is 8% on average for Kessler, and 0.1% for WSM6.

To ask about another place, move the region on the canvas. In **Drawn region**, pick the layer `area`, choose
**Edit** and click the region on **Region map**. Choose **Move whole area** and drag it with Shift held, or
**Move points** to drag its corners. You can also **Remove** it, or **Add** another. Then click **Commit edits**:
the outline and the charts follow, and so does the lens, wherever you dragged it. With no region at all, the
charts cover the whole grid, and the lens has nowhere to start.

## Step 1: Load the runs and the place (`two-variables`, `runs-2011`, `region-and-borders`)

These three nodes are the only ones that know the variables, the place and the dates. `two-variables` has a menu
for the variable of the maps and the charts, and one for the variable inside the lens. `runs-2011` loads both, with
the limit the paper asks about and the hour of the storm.

```python
import pandas as pd

# 160 runs of the WRF model over the mountains north of Rio de Janeiro, at 25 times three hours apart.
held = {"Rain": curio_load_data("data.x-weather.rain-2011"), "K-index": curio_load_data("data.x-weather.k-index-2011")}
runs = curio_load_data("data.x-weather.runs-2011")

# What is known of each variable, with the limit the paper asks about.
variables = curio_load_data("data.x-weather.variables-2011").set_index("variable")
variables["usual"] = pd.Series({"Rain": 10.0, "K-index": 35.0})

first, second = input_0["first"], input_0["second"]
return {
    "first": held[first],
    "second": held[second],
    "runs": runs,
    "variables": variables.loc[[first, second]].reset_index(),
    "event": pd.DataFrame({"time": [pd.Timestamp("2011-01-12 01:00")], "title": ["The storm in the mountains of Rio de Janeiro"]}),
}
```

`region-and-borders` hands on the region of the paper's Figure 5, around Nova Friburgo, and the borders, as thin
areas. A line around the place, `extent`, goes before them and does not show. A map cuts its tables to the
[first one with shapes](../USAGE.md#its-input), and with the borders first, only dots of the region
would be left.

## Step 2: Choose what to show (`menu-choices`, `measure-settings`, `chosen-time`, `map-1-scheme`)

`menu-choices` lists what the runs hold: the processes, how many runs have each scheme, the times and the limits.
The menus below it take their choices from those lists. The first texts of each, such as "the first" or "the usual
one", are right for any runs.

**Settings** measures a **share that reaches the limit**, a mean or a quantile, for the maps and the charts and,
apart from that, inside the lens. **Show how far the runs lie** puts the spread around a mean or a quantile in
its place. `map-1-scheme` and `map-2-scheme` are the same node with another choice in its menu, each in a
scenario of its own.

## Step 3: Measure the runs (`map-1-runs`, `map-1-lens`, `runs-and-schemes`)

Both types of node come from [Ensembles](../../packages/curio.ensembles@1/README.md). **Ensemble Map** looks at
each cell of the grid at one time, over the runs of one scheme.

```python
from ensembles import ensemble_map

# The runs are input_0, the settings input_1, this map's scheme input_2 and the time input_3.
return ensemble_map(
    runs=input_0["first"], table=input_0["runs"], variables=input_0["variables"],
    output_file=curio_output_file,
    group_by=input_1["process"], group=input_2["scheme"], time=input_3["time"],
    measure=input_1["first"]["measure"], quantile=input_1["first"]["quantile"], limit=input_1["first"]["limit"],
    spread=input_1["first"]["spread"], variable=input_1["first"]["variable"],
)
```

`map-1-lens` does the same for the second variable.

**Ensemble Over Time** looks at the region at every time. It hands on three tables: by run, by scheme, and by
interval of values. A chart reads one table, so `by-run`, `by-scheme` and `by-interval` take one each, and number
the schemes so that each has one color in every chart.

## Step 4: Draw the maps and the charts

`three-maps` draws each map in a pane of its own. The first raster is the first variable. A gray sheet and the
second variable come over it with `isLens`, so they show inside the [lens](../USAGE.md#a-lens) alone. The first map
says where the lens starts, at the region, and the other two share it by that map's `id`.

```json
{
  "layout": { "type": "horizontal", "gap": 10 },
  "map": [
    {
      "id": "map-1",
      "lens": { "dataRef": "area", "isSkip": [!! hidden !!] },
      "basemap": { "source": "osmLight" },
      "layerRefs": [
        { "dataRef": "[!! input_0 !!]", "title": "Map 1", "getFnv": "band_1", "colorMapRange": [!! scale !!] },
        { "dataRef": "sheet", "color": "#b5b5b5", "isLens": true },
        { "dataRef": "[!! input_3 !!]", "title": "Lens on map 1", "colorMapRange": [!! lens_scale !!], "isLens": true }
      ]
    },
    { "id": "map-2", "lens": "map-1" }
  ]
}
```

Low shares are most of a map, so the scale of maps 1 and 2 ends at 30, the highest share at 1:00. A cell past its
end has the darkest color too. At 16:00 on 12 January those are 3.5% of WSM6's cells, and the highest has 60%. Set
the scale in **Maps** to 0 to 60 to tell them apart. When you show a mean or a quantile, set it to the values you
expect, such as 0 to 10 for rain in mm. The third map takes its scale from its own values, with 0 in the middle.

## What the method gets wrong

These are findings of this port, not the paper's.

- **A share is not a chance.** The runs are every mix of some schemes that somebody chose. Nothing says that each
  scheme is as likely to be right. So "7.7% of the cells" is true of these runs, and is not the chance of rain.
- **Kessler's rain is one mix of schemes.** Four of its 40 runs hold 85% of its cells with 10 mm. All four have
  BMJ and MYNN3 too, and differ only in their schemes of the surface layer and the land surface. So the answer
  hangs on the mix, and not on Kessler alone.
- **Few runs see much rain.** 30 mm falls somewhere in the region at 1:00 in 5 of the 160 runs. All have Kessler
  and MYNN3, and four of them BMJ.
- **It compares runs with each other,** and never with the rain that was measured. It cannot say which scheme was
  right.

## What differs from the paper

- **Missing values are left out.** The paper's code stores a missing K-index as 0 and counts it.
- **The band around a line** is twice the spread around the value shown, as in the paper's code and its figures.
  Its text says twice the standard deviation. For a mean, they are the same.
- **The lens moves on any of the three maps,** and the region stays beside it. In the paper's tool you drag it on the
  first map, and the region is gone while it shows.
- **The lens on both variables** has no value where no run reaches the first limit. The paper's code says 0%.
- **Two of its seven variables are here,** and one of its two storms. The runs of January 2020 are not published.
- **Each cell has its own color.** The paper draws contours.
- **The region of Figure 5** is not named in the paper. It is the only rectangle of cells that gives the numbers
  printed on its bars. Its lines are those of the whole grid.

## Another place

Change the three loading nodes. The others run as they are.

1. *Runs of 2011* hands on `first` and `second`, a raster each, with a band for each run and time, tagged `run` and
   `time`; `runs`, a table with a row for each run and a column for each thing the runs differ in; `variables`, with
   a row for each of the two variables; and `event`, with the hour to open on and a title.
2. *Places* hands on `extent`, a line around the place, `borders`, thin areas to find one's way by, and `area`, the
   region.
3. *Variables* names the variables in its two menus.

Two things are still about this storm. The note *Guide* asks about it, so write your own question there. And the
scale of maps 1 and 2, in *Maps*, ends where this storm's shares do, so set it to yours.
