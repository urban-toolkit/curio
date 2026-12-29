# Example: Which place in San Francisco keeps the rhythm of Rockefeller Center?

Some places are busy all day, some only at night, some only in summer. Urban Pulse finds the places of a
city that stand out, its **pulses**, and when each does, its **beats**. Two places whose beats agree keep
the same rhythm, even in two cities. Here the beats come from the places and times of 903,477 photos on
Flickr, taken in New York and San Francisco from 2010 to 2014.

The answer is a short list: **Alcatraz** first, then **Oracle Park** and **City Hall**. The paper opens on
the same pair, Rockefeller Center and Alcatraz.

Paper: Miranda, Doraiswamy, Lage, Zhao, Gonçalves, Wilson, Hsieh, Silva. [Urban Pulse: Capturing the Rhythm of Cities](https://doi.org/10.1109/TVCG.2016.2598585). IEEE Transactions on Visualization and Computer Graphics 23(1), 791-800, 2017.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

The photos come with Curio, so nothing is downloaded but the maps' tiles. The dataflow takes about a minute.
Finding the pulses is the longest step, about ten seconds for each city.

## Pipeline overview

```mermaid
flowchart LR
  G[pulse-guide · Note<br/>what the dataflow shows]
  T[chosen-time · Python<br/>the hour, weekday or month to show]
  subgraph New York
    A1[new-york-photos · Data Loading<br/>photos, with their local times] --> A2[new-york-activity · Activity Grids<br/>how much goes on around each place]
    A2 --> A3[new-york-pulses · Find Pulses<br/>the places that stand out, and when]
    A4[new-york-places · Data Loading<br/>known places, and the one asked about] --> A5[new-york-names · Python<br/>each pulse's name]
    A3 --> A5
    A5 --> A6[new-york-regions · Map Editor<br/>the regions asked about]
    A2 --> A7[new-york-now · Python<br/>one grid, at the time chosen]
    A6 --> A8[new-york-map · autk-grammar<br/>the pulses over the activity]
    A7 --> A8
    A6 <-.-> A8
  end
  subgraph San Francisco
    B1[san-francisco-photos · Data Loading<br/>photos, with their local times] --> B2[san-francisco-activity · Activity Grids<br/>how much goes on around each place]
    B2 --> B3[san-francisco-pulses · Find Pulses<br/>the places that stand out, and when]
    B4[san-francisco-places · Data Loading<br/>known places, and the one asked about] --> B5[san-francisco-names · Python<br/>each pulse's name]
    B3 --> B5
    B5 --> B6[san-francisco-regions · Map Editor<br/>the regions asked about]
    B2 --> B7[san-francisco-now · Python<br/>one grid, at the time chosen]
    B6 --> B8[san-francisco-map · autk-grammar<br/>the pulses over the activity]
    B7 --> B8
    B6 <-.-> B8
  end
  T --> A7
  T --> B7
  A6 --> S[similar-rhythms · Similar Pulses<br/>how far each rhythm is from the reference's]
  B6 --> S
  S --> R[rank-panes · Vega-Lite<br/>each pulse's ranks, to brush]
  S --> D[distance-chart · Vega-Lite<br/>each pulse's distance]
  S --> W[beat-rows · Python<br/>the beats at the kind of time chosen]
  T --> W
  W --> E[beat-chart · Vega-Lite<br/>when each pulse beats]
  R <-.-> E
  D <-.-> E
  R <-.-> A8
  R <-.-> B8
  D <-.-> A8
  D <-.-> B8
  E <-.-> A8
  E <-.-> B8
```

The dotted edges are interaction edges: they carry what a person picks, brushes or points at from one view
to another, never data.

## Data

- `data.urban-pulse.new-york-photos` and `data.urban-pulse.san-francisco-photos`, in the Data Catalog: the
  place and time of 496,675 photos in New York and 406,802 in San Francisco, taken from January 2010 to
  April 2014 but for one photo in each city. They are the photos that the paper's first code published, in the
  boxes the paper studies.
- Each is a bundle of three tables: `events`, the photos with their `time`; `area`, the box, with its
  `name`; and `places`, some places people know.
- **The hours are local**, on the clock of each camera. The files say UTC, but both cities are quietest at
  4:00 and 5:00, and they lie three hours apart.

## Ask and look

1. Open the dataflow, click **Run All**, and open the dashboard from **Share → Open dashboard**.
2. **Similarity** has one point for each pulse of San Francisco, by how far its beats are from Rockefeller
   Center's. 0 would be the same rhythm. The nearest are named: Alcatraz at 4.19, Oracle Park at 4.32, City
   Hall at 4.34, Moscone Center at 4.62 and the Academy of Sciences at 5.15.
3. **Beats** shows why. Each row is a pulse. The line is how much goes on there at each hour, and the circle
   under it says whether the place is a maximum then: dark green for a significant one, which stands out from
   what lies around it, light green for any other, white for none. Rockefeller Center is significant at 21 of
   the 24 hours, and Alcatraz at 16.
4. Change **Time** to another hour, a weekday or a month. The maps show how much goes on then, and Beats
   turns to that kind of time.
5. Drag a brush in **Ranks** over some points, or click a point of Similarity. Beats shows those pulses, and
   the maps light them. Point at a row of Beats to light that pulse alone. To take a pick back, click an empty
   place in the same chart.
6. In New York's **Known places**, ask about another place. For Times Square, too, Alcatraz comes first, at
   4.35. For Washington Square Park it is Coit Tower, at 3.75.

To ask about a place that has no name, draw a region around it. On the canvas, pick the layer `drawn` in
**Regions**, choose **Add**, draw a polygon around a pulse on the map, and click **Commit edits**. The
pulses inside every region are the references. Up to four have a row each in Similarity. More of them share
one, which names the five nearest pairs.

## Step 1: Load a city (`new-york-photos`, `new-york-places`)

These two nodes, and San Francisco's two, are the only ones that know a city. `new-york-photos` loads the
photos and the area.

```python
# The photos with their local times, the area they cover, and its known places.
return curio_load_data("data.urban-pulse.new-york-photos")
```

`new-york-places` loads the known places, and hands on a region of 200 m around the one that its **Ask
about** menu names. San Francisco asks about none.

```python
places = curio_load_data("data.urban-pulse.new-york-photos", part="places.geojson")

# The place asked about, as a region of 200 m around it. None asks about no place.
asked = places[places["name"] == [!! asked !!]]
around = asked.to_crs(places.estimate_utm_crs()).buffer(200).to_crs(4326)
return {"places": places, "regions": asked.set_geometry(around)}
```

## Step 2: Find the pulses (`new-york-activity`, `new-york-pulses`, `new-york-names`)

**Activity Grids** counts the photos around each cell of a grid of 50 m, once for all of them and once for
each hour, weekday and month: 44 grids. A photo weighs 1 at its own place and 0.37 at 100 m.

**Find Pulses** looks for peaks in each grid. The ten that stand out most at each time are significant, and
significant peaks at neighboring cells are one pulse. It finds 95 in each city, ranked by how often they
peak and how much goes on there. Its two tables are `pulses`, a row for each, and `beats`, a row for each
pulse and time.

`new-york-names` names each pulse after the known place nearest to it, within 250 m. A place names one pulse,
the nearest, and the others keep their number, such as nyc-16.

## Step 3: Set the rhythms side by side (`new-york-regions`, `similar-rhythms`)

`new-york-regions` is a **Map Editor**. It hands on the pulses, their beats and the region of the place asked
about, and has an empty layer for regions that people draw.

```python
return curio_edit_features(input_0, [
], key="name", layer="regions", new_layers=[{"name": "drawn", "geometry": "Polygon", "properties": []}], crs="EPSG:4326")
```

**Similar Pulses** takes both cities. For each pulse it sets its beats beside the reference's: at how many
times one is significant, or a maximum, and the other is not, and how far apart their values are. Only the
times that every city has count. **Look in** says where the matches come from, and **Compare by** which kinds
of time count:

| Compare by | The nearest to Rockefeller Center |
|---|---|
| all four | Alcatraz 4.19, Oracle Park 4.32, City Hall 4.34 |
| `hour` | Oracle Park 2.52, Moscone Center 3.23, City Hall 3.46 |
| `weekday` | Alcatraz 1.08, City Hall 1.43, Academy of Sciences 1.45 |
| `month` | Alcatraz 2.04, City Hall 2.16, Academy of Sciences 2.47 |

A distance compares only with others made the same way: the more kinds of time count, the larger they are.

## Step 4: Draw the maps and the charts

`new-york-now` takes one of the 44 grids, at the time chosen, as a share of the greatest value at any time of
its kind. So the same green is the same share at every hour, and in both cities. Few places come near the
greatest: at 14:00, half of those that show at all lie under 0.03. So the green is at its darkest from 0.2 up.
`new-york-map` draws it under the pulses.

```json
{
  "map": {
    "basemap": { "source": "osmLight" },
    "layerRefs": [
      { "dataRef": "[!! input_1 !!]", "getFnv": "band_1", "colorMapInterpolator": "interpolateGreens", "colorMapRange": [0, 0.2], "legend": true },
      { "dataRef": "pulses", "color": "[!! scenario input_0 !!]", "pointSize": 100, "isPick": true, "selectFields": ["pulse_id"] }
    ]
  }
}
```

A pulse is all that lies within 100 m of its cells, as in the paper, so its points have a radius of 100 m.
They take the color of their city's scenario, and so do the charts.

`beat-rows` takes the beats and marks the kind of time chosen. Beats draws the picked pulses, or what its
**Show** menu says when none is picked: the references and their five nearest, the references alone, or the
five strongest pulses of each city. Other menus set the order and the values, and keep only the pulses that
are significant, a maximum or neither at some times, of any kind. Ask for those that are **Significant
there** at `hour 02` and `hour 03`, with **The strongest**, and the places that never sleep are left.

## What the method gets wrong

These are findings of this port, not the paper's.

- **It counts photos, not people.** 11,581 rows in New York and 11,750 in San Francisco repeat the place and
  the second of another one.
- **A city's own tag makes a pulse.** 2,963 of New York's photos stand at one exact point beside City Hall,
  which looks like the place given to a photo tagged only "New York". Without them the pulse there falls from
  fifth to eleventh, and from 15 significant hours to 3.
- **The answer is a short list, not a winner.** Alcatraz, Oracle Park and City Hall lie within 0.15 of each
  other. By hour alone, Alcatraz is fourth.
- **It depends on what you keep.** On weekends alone, Coit Tower comes first, at 4.14, and Alcatraz fourth. By
  the paper's own rule for a peak, below, Union Square comes first, at 3.73, and Alcatraz second.
- **The names are ours.** The paper writes some by hand on its figures. Here a pulse takes the name of the
  nearest known place, and most have none.

## What differs from the paper

- **Which peaks are significant.** The paper's text says those of a persistence of 0.2 or more, with no limit
  on how many. Its code and its figures take the ten that stand out most at each time, from 0.01 up, and so
  does this example. To try the text's rule, set **At most** to 0 and **Persistence from** to 0.2 in both
  **Pulses** nodes: they find 50 pulses in New York and 54 in San Francisco.
- **The peaks come from a library,** [GUDHI](https://gudhi.inria.fr). Its pulses are those that the paper's
  code finds on the same photos, cell for cell.
- **Conditions are whole.** The menu **Only** of an **Activity** node keeps the photos of weekdays, weekends, a
  season or a part of the day. The first code leaves out the last day or month of each.
- **The maps show the grids that the pulses were found on,** on one scale for every time and both cities.

[`SOURCE.json`](../../packages/curio.activity-pulses@1/sources/activity_pulses/SOURCE.json) has the full list,
and the [package's README](../../packages/curio.activity-pulses@1/README.md) each node's settings and tables.

## Another city

1. Copy a scenario with **Duplicate scenario** on its card. The copy takes the next of Curio's scenario
   colors, and the charts use the same ones in the order of *Similar*'s inputs.
2. Change the copy's two loading nodes, and none of its others. *Photos* hands on the events, with their local
   times, and the area, with a name and a short name of its own. *Known places* hands on some places, and the
   region of the one asked about.
3. Connect the copy's *Regions* to *Similar*, and add `input_2` to the list in *Similar*'s code.
4. Link the copy's map to the three charts with interaction edges, so that a brush lights it too.
