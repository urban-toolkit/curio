# Example: What does a new tower take from the windows around it?

A tower 100 m high goes up at Water Street and Peck Slip, beside the East River in Lower Manhattan. Whose
windows lose their sky, their water or their trees? This dataflow draws the tower on a map, looks out of each
window near it with the tower and without it, and measures what changes.

The answer: of the 3,335 windows within 80 m that have a view, 529 lose more than one point of sky, 426 of trees
and 90 of water. One point is 1% of the view. The window that loses most loses 28 points of sky. **100 Beekman
Street** is hit hardest: 119 of its 679 windows lose sky, 113 trees and 78 water.

It is the second question of the paper that [example 43](43-view-field-lower-manhattan.md) brings to Curio, which
asks what new developments do to the views around them. The paper answers with its trained network. Here every
view is drawn and counted, so the numbers are measured and no network is involved.

Paper: Cobeli, Omar, Valença, Ferreira, Miranda. [A Neural Field-Based Approach for View Computation & Data Exploration in 3D Urban Environments](https://doi.org/10.1109/tvcg.2025.3635528). IEEE Transactions on Visualization and Computer Graphics 32(2), 1540-1553, 2026.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

Everything comes with Curio, so nothing is downloaded. The dataflow takes about a minute. Looking out of the
windows is the longest step, about 20 seconds on a fast graphics card.

## Pipeline overview

```mermaid
flowchart LR
  N[what-is-lost · Note<br/>the question, and how to use the dashboard]
  C1[city-extract · autk-grammar<br/>ground, water, streets, trees, sidewalks] --> C3[city-shapes · Python<br/>each surface with its class]
  C2[extract-buildings · OpenStreetMap Buildings<br/>a row for each piece of a building] --> C3
  C3 --> T1[tower-proposal · Map Editor<br/>the tower, drawn or taken away]
  T1 --> T2[proposal-map · autk-grammar<br/>the map to draw it on]
  T1 <-.-> T2
  C3 --> T3[near-the-proposal · Python<br/>what changes, and what stands near it]
  T1 --> T3
  T3 --> W1[windows-around · autk-grammar<br/>windows on the walls near it]
  W1 --> W2[view-impact · autk-grammar<br/>a look out of each, in both cities]
  T3 --> W2
  W2 --> R1[loss-by-class · Python<br/>how many windows lose, by building]
  W2 --> R2[window-changes · Python<br/>what the map draws of each window]
  R2 --> M[lost-views · autk-grammar<br/>the windows by what they lose]
  T3 --> M
  R1 --> B[loss-chart · Vega-Lite<br/>the losses of each building]
  M <-.-> B
```

The dotted edges are interaction edges: they carry what a person picks from one view to another, never data.

## Data

`docs/examples/data/lower_mnt.osm.pbf`, OpenStreetMap from the tip of Manhattan up to Canal Street: 3,134 buildings
in 5,086 pieces, 8,530 trees, streets, sidewalks and water. It is loaded and shaped as in
[example 43](43-view-field-lower-manhattan.md#step-1-load-the-city-city-extract-extract-buildings-city-shapes).

## Ask and look

1. Open the dataflow, click **Run All**, and open the dashboard from **Share → Open dashboard**.
2. **What windows lose** colors the windows around the tower by how much sky it takes from them. Rust is a
   loss, and blue a gain. The brown buildings are more than 80 m away and are not measured.
3. **Loss by building** counts, for the 15 buildings that lose most, the windows that lose more than one point of
   each class. Click a bar to light its building's windows on the map, or a window to find its bar.
4. Choose `tree` or `water` in **Class to show**. They lose less than the sky does, so set **Colors, from and to
   (points)** to -10 and 10.

On the canvas you can ask about another building:

- **Draw one.** In **Proposal**, pick the layer `buildings` and **Add**, draw its outline on **City map**, give it a
  height, and click **Commit edits**. The tower is the first edit in the list: switch it off there, or delete it.
- **Take one away.** Pick **Remove**, double-click a building on the map, and commit. Its neighbors gain what stood
  behind it, and the bars say how many no longer see it.
- **Look farther.** Raise **Within** in **Around the proposal**. The next building out, 333 Pearl Street at 83 m, loses
  almost as much as 100 Beekman Street. Within 220 m, 20,454 windows are measured in one to two minutes, and 1,839
  of them lose more than a point of sky.

## Step 1: Draw the tower (`tower-proposal`, `proposal-map`)

A **Map Editor** adds the tower to the layer of the buildings, and hands the whole city on:

```python
return curio_edit_features(input_0, [
    {"op": "add", "layer": "buildings", "id": "new-1", "geometry": {"type": "Polygon", "coordinates": [[[584240, 4506840], [584285, 4506840], [584285, 4506885], [584240, 4506885], [584240, 4506840]]]}, "crs": "EPSG:32618", "values": {"building_id": "new-1", "name": "New tower", "height": 100, "min_height": 0, "class": "building"}},
], key="part_id", layer="buildings", keys={"trees": "tree_id"}, crs="EPSG:32618")
```

## Step 2: Tell the two cities apart (`near-the-proposal`)

It takes the city as loaded and as edited. A piece that stands in one alone, or in another shape, height or base, is
the proposal. The rest stands in both. A building near the proposal counts whole when any part of it is that near. Each
table has a name of its own, since of two tables with one name a node reads the first.

```python
import geopandas as gpd
import numpy as np
import shapely

# The city as loaded, and as edited. What stands in one alone, or in another shape, height or base, is the proposal.
before, after = [!! input_0:buildings !!], [!! input_1:buildings !!]
key = lambda rows: rows["part_id"].astype(str) + " " + rows["height"].astype(str) + " " + rows["min_height"].astype(str) + " " + rows.geometry.to_wkb(hex=True)
stays = key(before).isin(key(after))
stands, removed, added = before[stays], before[~stays], after[~key(after).isin(key(before))]
assert len(removed) + len(added), "The proposal changes nothing. Draw a building on the city map, or take one away."
# A building drawn with a shape and a height alone stands on the ground.
added = added.assign(**{"class": "building", "min_height": added["min_height"].fillna(0)})
site = shapely.union_all([*removed.geometry, *added.geometry])
# A building counts whole when any part of it is that near.
near = stands[stands["building_id"].isin(stands.loc[stands.distance(site) <= [!! distance !!], "building_id"])]
assert len(near), "No other building stands within [!! distance !!] m of the proposal. Raise Within, or draw it nearer to one."
print(f"{len(added)} new, {len(removed)} gone, {near['building_id'].nunique()} buildings within [!! distance !!] m")
city = {"ground": [!! input_0:ground !!], "beyond": [!! input_0:beyond !!], "trees": [!! input_0:trees !!]}
for name, rows in {"buildings": stands, "near": near, "removed": removed, "added": added}.items():
    city[name] = rows.reset_index(drop=True)
    city[name].metadata = {"layerType": "buildings"}
# Where the map of the losses opens: from the east, 38 degrees above the site, far enough to hold the buildings around it.
west, south, east, north = near.total_bounds
far, down, way = 1.6 * max(east - west, north - south), np.radians(38), np.radians(260)
eye = shapely.Point(site.centroid.x - far * np.cos(down) * np.sin(way), site.centroid.y - far * np.cos(down) * np.cos(way), 30 + far * np.sin(down))
city["eye"] = gpd.GeoDataFrame({"bearing": [260.0], "pitch": [-38.0]}, geometry=[eye], crs=stands.crs)
return city
```

## Step 3: Look out of each window (`windows-around`, `view-impact`)

A windows pass puts windows on the walls of the buildings near the tower, in rows of about 3.5 m. It puts them on every
wall, so 1,628 of the 4,963 have another building less than a meter in front of them, and no view to lose. Then an
`impact` pass looks out of each three times, straight ahead and 30 degrees to both sides, through a square lens of 35
degrees, in both cities. What stands in one city alone has no table in the other: `removed` has no `afterRef`,
and `added` no `dataRef`.

```json
{"compute": [{"type": "impact", "outputTableName": "change",
              "layers": [{"id": "removed", "dataRef": "[!! input_1:removed !!]", "afterRef": null, "type": "buildings", "classProperty": "class"},
                         {"id": "added", "dataRef": null, "afterRef": "[!! input_1:added !!]", "type": "buildings", "classProperty": "class"}],
              "viewpoints": {"dataRef": "[!! input_0:windows !!]", "direction": {"vector": "normal", "turns": [-30, 0, 30]}},
              "camera": {"fov": 35, "clip": {"near": 1, "far": 2500}}, "tileSize": 64,
              "aggregation": {"type": "classes", "by": "class", "includeBackground": true, "backgroundLayerType": "sky"}, "limit": {"classes": 1}}]}
```

It hands on a row for each window with, for each class, its share `before` and `after`, the `change` in points, and
a `result`: loss, gain or same. A change of one point or less counts as same.

## Step 4: Show the losses (`loss-by-class`, `loss-chart`, `window-changes`, `lost-views`)

`loss-by-class` counts the windows that lose, by building and class:

```python
import pandas as pd

change = [!! input_0:change !!]
rows = pd.DataFrame(change.drop(columns="geometry")).melt(["building_id", "name"], [c for c in change if c.startswith("result_")], "class", "result")
rows["class"] = rows["class"].str.removeprefix("result_")
# A building that loses nothing is in it too, with 0. So the chart has its rows when a proposal takes nothing from anyone.
lost = rows.assign(windows=rows["result"] == "loss").groupby(["building_id", "name", "class"])["windows"].sum().reset_index()
lost["total"] = lost.groupby("building_id")["windows"].transform("sum")
# The chart has a bar for each name, so buildings of one name get their number too.
twice = lost.groupby("name")["building_id"].transform("nunique") > 1
lost.loc[twice, "name"] += " (" + lost["building_id"].str.split("/").str[-1] + ")"
return lost.sort_values(["total", "building_id", "windows"], ascending=[False, True, False], ignore_index=True)
```

A kiosk in a park can take nothing from anyone. The chart then names the buildings around it, with no bar.

`window-changes` keeps what the map draws, so that the dashboard's page stays light, with the five columns that name
each window's wall: without them the map draws no roofs. `lost-views` colors the windows on a scale that you set, and
hides the buildings they stand on.

## What it does not say

- **It counts what is in the view, not what it is worth.** A point of river can matter more than ten of sky.
- **It stops at the distance you set.** The tower takes sky from windows farther away too.
- **OpenStreetMap is the city it sees.** Windows are put on walls by a rule, about 6 m wide and 3.5 m high, and not where
  the real ones are. 162 of the 5,086 pieces have no height and count as 6 m, and there are no hills.
- **A graphics card decides each pixel,** so another one can move a window over or under the limit of one point. The
  counts here change by a few windows.

## What differs from the paper

The paper's system takes a building away, draws the views near it again and trains its network a little more on
them. It hands on that network, and measures no difference. Here both cities are drawn and set side by side, for a
building added or taken away.

## Another city

Change the extract and the box in *City* and *Buildings of the area*, and the `coordinateFormat` to the zone of UTM the
city lies in. Then draw a proposal there. No other node names a place, and the map of the losses turns to the
proposal by itself.
