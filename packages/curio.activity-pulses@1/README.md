# `curio.activity-pulses@1`: Activity Pulses

Where and when is an area busy, and which places keep the same rhythm? This
package holds the method of Urban Pulse for any events with a place and a time,
such as photos, trips or calls. A **pulse** is a place that stands out from what
lies around it, at some hour, weekday or month. Its **beats** say when.

Paper: Miranda, Doraiswamy, Lage, Zhao, Gonçalves, Wilson, Hsieh, Silva. [Urban Pulse: Capturing the Rhythm of Cities](https://doi.org/10.1109/TVCG.2016.2598585). IEEE Transactions on Visualization and Computer Graphics 23(1), 791-800, 2017.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its three nodes are under **Activity Pulses** in the Tools panel's
**Node Catalog** dropdown.

## Nodes

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.activity-pulses/activity-grids` | Activity Grids | What a loading node hands on: `{"events": ..., "area": ...}`, or a layer of points alone | A raster with a band for each time step |
| `curio.activity-pulses/find-pulses` | Find Pulses | A raster with a band for each time step | `{"pulses": ..., "beats": ...}` |
| `curio.activity-pulses/similar-pulses` | Similar Pulses | For each area, one circle each, what Find Pulses gives, with any layers of regions beside it | Two tables, `(pulses, beats)`, every area's together |

## What the node that loads hands on

No node of the package knows a city, a time zone or a source. The node that
loads the events does, and hands on two tables:

| Key | What it holds |
|---|---|
| `events` | A point for each event, and `time`, its date and time on the local clock, with no time zone |
| `area` | One shape, the area to cover, with its `name` and a `short` name, which starts the id of each of its pulses |

Without an area, the events' own box is the area. Times in UTC go on the local
clock there:

```python
events["time"] = events["time"].dt.tz_convert("America/Chicago").dt.tz_localize(None)
```

What the method needs of the place it takes from the area: how much a map unit
stretches there, and on which side of the equator it lies, for the seasons.

## Activity Grids

It spreads the events over a grid: once for all of them, once for each hour of
the day, each day of the week and each month of the year. An event weighs 1 at
its own place and less the farther a cell lies from it, by a Gaussian.

| Widget | Default | What it sets |
|---|---|---|
| Size of a cell (`cell`) | 50 m | The grid has at most 1,000,000 cells |
| Reach of an event (`reach`) | 100 m | How far from its place an event weighs 1/e |
| Only (`only`) | All | Weekdays, Weekend, a season or a part of the day keep those events alone, and leave out the bands of the kind of time they split |

The raster is in EPSG:3857. Each band is named by its kind and its step, such as
`hour 14`, `weekday Mon` or `month Jan`, and the first is `all`. A band's tag
`events` says how many events it counts.

## Find Pulses

It finds the peaks of each band and how far each stands out before it runs into
a higher one, its persistence, with [GUDHI](https://gudhi.inria.fr). The peaks
that stand out are significant, and those at neighboring cells are one pulse.

| Widget | Default | What it sets |
|---|---|---|
| At most (`most`) | 10 | How many peaks of each time step count, those that stand out most. 0 sets no limit |
| Persistence from (`least`) | 0.01 | How far a peak has to stand out, as a share of the greatest value of its kind of time |

The paper's text says 0.2, with no limit on how many. Its first code and its
figures take ten, from 0.01 up, and so does the node.

| Table | A row for each | Columns |
|---|---|---|
| `pulses` | Pulse, by rank | `pulse_id`, `pulse`, `number`, `area`, `cells`, `rank`, `rank_all`, `rank_hour`, `rank_weekday`, `rank_month`, and the middles of its cells |
| `beats` | Pulse and time step | `pulse_id`, `pulse`, `resolution`, `step`, `label`, `events`, `significant`, `maximum`, `share`, `activity` |

Any raster with a band for each time step will do, if its values are 0 or more
and its bands are named the same way.

## Similar Pulses

The pulses inside a region are the references. Each other pulse goes to the
reference whose beats are nearest to its own: a distance of 0 is the same
rhythm. The regions are any layer of polygons in the dict it reads, such as one
drawn in a [Map Editor](../../docs/USAGE.md#the-map-editor-node).

| Widget | Default | What it sets |
|---|---|---|
| Look in (`look_in`) | Other areas | Where matches come from: other areas, the same one, or all |
| Compare by (`compare_by`) | `all`, `hour`, `weekday`, `month` | The kinds of time whose beats count |

It returns two tables, `(pulses, beats)`, so a Vega-Lite chart wired from it reads
the pulses as `input_0`. They have these columns too: `name`, the one the dataflow
gives a pulse or else its label, `area_number`, the place of its area among the
inputs, from 1, `is_reference`, `reference`, `reference_id`, `distance` and
`nearness`, a pulse's place in its reference's order, from 1.
The time steps that count are those that every area has, by their names, so all
distances add up over the same ones.
Its code lists its inputs, `[input_0, input_1]`: for a third area, add
`input_2`.

## A dataflow

```
Data Loading (events and area) → Activity Grids → Find Pulses → Map Editor (regions) → Similar Pulses → charts
```

[Example 48](../../docs/examples/48-urban-pulse-city-rhythms.md) asks which place
in San Francisco keeps the rhythm of Rockefeller Center.

## What differs from the paper and its code

[`SOURCE.json`](sources/activity_pulses/SOURCE.json) lists it, with the commits
and the digests of the files. `test_activity_pulses_package.py` holds the
package to what both originals gave on the photos of two cities.

## Skills

The package ships one skill for Curio's agents,
[`skills/activity-pulses/SKILL.md`](skills/activity-pulses/SKILL.md): how to load
events for it, how to wire its nodes, and how to read what they return. Every
agent on a dataflow that uses the package lists it, and a run that writes one of
its nodes is handed it
([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

Curio installs the package's Python libraries with it: `gudhi`, `scipy`,
`rasterio`, `geopandas`, `shapely`, `numpy` and `pandas`. GUDHI has builds for
Linux and Windows on x86-64 and for both kinds of Mac, and none for Linux on
ARM. The package is installed for you when Curio starts with `--with-examples`;
otherwise add it from the Node Catalog.
