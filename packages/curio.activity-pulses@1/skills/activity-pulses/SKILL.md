---
name: activity-pulses
description: >-
  Use this skill when a task asks where and when an area is busy, from events with a place and a
  time, such as photos, trips or calls: which places stand out by hour, weekday or month, which
  places keep the same rhythm as another, or how that differs on weekends, in a season or in
  another city. Use it too when a dataflow uses Activity Pulses (curio.activity-pulses@1) and a
  task writes, wires, reads or fixes its Activity Grids, Find Pulses or Similar Pulses node. It
  gives what the node that loads the events hands on, how the three nodes and a Map Editor are
  wired, the columns they return, and what a pulse, a beat, a rank and a distance mean.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Activity Pulses package, curio.activity-pulses@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: activity-grids find-pulses similar-pulses
---
## Activity Pulses

Activity Pulses holds the method of Urban Pulse (Miranda and others, IEEE TVCG, 2017) for any events with a place and a time. A pulse is a place that stands out from what lies around it, at some hour, weekday or month. Its beats say when. A plan names each of the three nodes by its type, `curio.activity-pulses/<id>`. A Python Computation node cannot import their functions, so each step is one of these nodes.

### The nodes, in order

1. **Loading** hands on a dict, `{"events": ..., "area": ...}`. `events` is a layer of points with a column `time`, dates and times on the local clock, with no time zone. `area` is one shape, the area to cover, with a `name` and a `short` name, which starts each pulse's id. An event outside the shape does not count.
2. **Activity Grids**, `activity-grids`, counts the events around each cell of a grid, once for all of them and once for each hour, weekday and month. It hands on one raster whose bands are named by kind and step, such as `hour 14`.
3. **Find Pulses**, `find-pulses`, hands on `{"pulses": ..., "beats": ...}`.
4. **Similar Pulses**, `similar-pulses`, takes what Find Pulses gives for each area, one input circle each, with layers of regions beside it. It hands on the same two tables for every area together, as a tuple, `(pulses, beats)`.

- **Only the node that loads knows the place.** Its bounds, its time zone, its file and its names are in the loading node, and in no other node's code or settings. Another place is another dataset there.
- Times in UTC are put on the local clock in the loading node: `events["time"].dt.tz_convert("America/Chicago").dt.tz_localize(None)`. When a file does not say, look at the quietest hour: a city is quietest from 3:00 to 5:00.
- One area under two conditions, such as its weekdays and its weekend, is two Activity Grids nodes with another value of `only`, each with a Find Pulses of its own, both wired into one Similar Pulses. A raster made under a condition has no bands of the kind the condition splits: a weekend has no weekdays.
- The regions that mark the references are any layer of polygons in the dict that Similar Pulses reads. Feed what Find Pulses gives to a Map Editor whose `new_layers` makes a polygon layer, and the Map Editor to Similar Pulses and to the map. The person draws a region around a pulse there and clicks Commit edits.
- Similar Pulses reads its inputs as the list in its code, `[input_0, input_1]`. For a third area, add `input_2`.
- A Vega-Lite chart reads a table or a tuple of tables, and no dict. Wire it from Similar Pulses, whose `pulses` it reads as `input_0`, or from a Python step that returns one of Find Pulses' tables.

### The settings

| Node | Widget | Default | What it sets |
|---|---|---|---|
| Activity Grids | `cell` | 50 | The size of a cell, in metres. At most 1,000,000 cells cover the area |
| Activity Grids | `reach` | 100 | How far from its place an event weighs 1/e, in metres |
| Activity Grids | `only` | All | All, Weekdays, Weekend, Spring, Summer, Fall, Winter, Morning, Afternoon, Evening or Night |
| Find Pulses | `most` | 10 | How many peaks of each time step count at most, and 0 for no limit |
| Find Pulses | `least` | 0.01 | How far a peak has to stand out, as a share of the greatest value. The paper's text says 0.2, with no limit on how many |
| Similar Pulses | `look_in` | Other areas | Other areas, The same area or All areas |
| Similar Pulses | `compare_by` | all four | The kinds of time whose beats count: `all`, `hour`, `weekday`, `month` |

### What they return

- `pulses`, a row for each pulse: `pulse_id`, which never repeats, `pulse`, its number by rank after the area's short name, `number`, `area`, `cells`, `rank` over every kind of time, `rank_all`, `rank_hour`, `rank_weekday` and `rank_month`, and the middles of its cells as its points. On an Autark map draw them with `"pointSize": 100`, the reach.
- `beats`, a row for each pulse and time step: `pulse_id`, `pulse`, `resolution` (`all`, `hour`, `weekday` or `month`), `step`, `label` (`14`, `Sat`, `Jul`), `events`, how many events the area has then, `significant` and `maximum`, whether the pulse is a peak that stands out, or any peak, `share`, its value as a share of the area's greatest for that kind of time, and `activity`, the value itself.
- Similar Pulses adds to `pulses`: `area_number`, the place of the area among its inputs, from 1, `is_reference`, `reference` and `reference_id`, the reference nearest to each pulse, `distance`, and `nearness`, its place in that reference's order, from 1. A column `name` that a Python step adds to `pulses` is the name its messages and `reference` use.

### How to read them

- A distance of 0 is the same rhythm. It adds up over the time steps that every area has, by their names: a weekend has no weekdays, so none count beside one. Distances compare only with others made with the same `compare_by`: the more kinds of time count, the larger they are. Say which kinds counted.
- The nearest few are often close together, so give a short list with its distances, not one winner.
- The method counts events, not people: many photos can be one visitor's.
- A rank says how often a place peaks and how much goes on there. It is no share and no count.
- Read numbers from the tables, with node.output.read, never off a map or a chart.
- A map draws one band of the raster. A Python step takes it with rasterio and hands it on, since all the bands together are too large for a dashboard.
