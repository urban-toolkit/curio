# Example: What does a window see, and where else could you stand to see the river?

How much sky does a window see? How much water, how many trees? One can draw the view from a place and count
its pixels, place by place. The neural view field learns it once for a whole area: a small network reads
74,020 looks around Lower Manhattan, and then says for any place, height and direction how much of the view
is building, tree, water or sky. It also works backwards. Ask for a view, and it finds where to stand.

The answers here: the windows of One World Trade Center below 60 m see 8% sky, and those above 250 m see 68%.
And along the East River there are 23 places on the street, at least 10 m from each other, where the river
fills 30 to 60% of what a person sees. Autark looks from each of them and confirms 21.

Paper: Cobeli, Omar, Valença, Ferreira, Miranda. [A Neural Field-Based Approach for View Computation & Data Exploration in 3D Urban Environments](https://doi.org/10.1109/tvcg.2025.3635528). IEEE Transactions on Visualization and Computer Graphics 32(2), 1540-1553, 2026.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

Everything comes with Curio, so nothing is downloaded. The dataflow takes one to two minutes. Training is the
longest step: half a minute where Curio runs on a machine with a graphics card, a minute or more without one.

## Pipeline overview

```mermaid
flowchart LR
  N0[what-is-seen · Note<br/>the question, and how to use the dashboard]
  subgraph The city
    C1[city-extract · autk-grammar<br/>ground, water, streets, trees, sidewalks] --> C3[city-shapes · Python<br/>each surface with its class]
    C2[extract-buildings · OpenStreetMap Buildings<br/>a row for each piece of a building] --> C3
  end
  subgraph 1. Learn
    N1[part-learning · Note<br/>what this part shows]
    L1[kept-views · Data Loading<br/>74,020 looks] --> L2[field-training · Train View Field<br/>what can be seen from anywhere]
    L2 --> L3[class-errors · Python<br/>the errors in one table]
    L3 --> L4[field-closeness · Vega-Lite<br/>how far off a share is]
    L2 --> L5[index-formulas · Python<br/>greenness, openness and others]
    L2 --> L6[view-shares · autk-grammar<br/>what each view held out sees]
    L5 --> L7[index-plot · autk-grammar<br/>its indices]
    L6 <-.-> L7
  end
  subgraph 2. Ask about a building
    N2[part-windows · Note<br/>what this part shows]
    C3 --> W1[city-map · autk-grammar<br/>the city, to pick a building]
    C3 --> W2[chosen-buildings · Python<br/>the buildings picked]
    W2 --> W3[facade-windows · autk-grammar<br/>windows on their walls]
    L2 --> W4[window-estimates · Estimate Views<br/>what each window sees]
    W3 --> W4
    C3 --> W4
    W4 --> W5[window-facades · autk-grammar<br/>the windows by what they see]
    C3 --> W5
    W2 --> W5
  end
  subgraph 3. Ask about one place
    N3[part-place · Note<br/>what this part shows]
    C3 --> P1[one-place · Python<br/>a place, a height, a direction]
    P1 --> P2[one-estimate · Estimate Views<br/>what is seen from there]
    L2 --> P2
    C3 --> P2
    P2 --> P3[one-answer · Vega-Lite<br/>each class's share]
  end
  subgraph 4. Ask backwards
    N4[part-search · Note<br/>what this part shows]
    C3 --> S1[search-area · Map Editor<br/>the area to look in]
    S1 --> S2[search-map · autk-grammar<br/>the map to draw it on]
    S1 <-.-> S2
    S1 --> S3[ground-to-stand · Python<br/>its ground one can stand on]
    L2 --> S4[view-search · Find Views<br/>places with such a view]
    S3 --> S4
    C3 --> S4
    S4 --> S5[search-check · autk-grammar<br/>what Autark sees from each]
    C3 --> S5
    S5 --> S6[estimate-and-truth · Python<br/>said and seen, side by side]
    S6 --> S7[found-places · autk-grammar<br/>the places on a map]
    C3 --> S7
    S6 --> S8[found-table · autk-grammar<br/>the places in a table]
    S6 --> S9[standing-view · autk-grammar<br/>the view from the one picked]
    C3 --> S9
    S6 --> S10[stored-and-found · Python<br/>both kinds of view in one table]
    L2 --> S10
    S10 --> S11[latent-map · Vega-Lite<br/>views that look alike lie near each other]
    S7 <-.-> S8
    S7 <-.-> S11
    S8 <-.-> S11
    L6 <-.-> S11
    L7 <-.-> S11
  end
```

The dotted edges are interaction edges: they carry what a person picks or brushes from one view to another,
never data.

## Data

- `docs/examples/data/lower_mnt.osm.pbf`, OpenStreetMap from the tip of Manhattan up to Canal Street: 3,134
  buildings in 5,086 pieces, 8,530 trees, streets, sidewalks and water.
- `data.curio.lower-manhattan-views`, in the Data Catalog: what is seen from 22,701 places there, in 74,020
  looks through a square lens of 35 degrees. 2,701 places in the open, 30 m apart, have two looks at each of
  ten heights, from 1.7 m to the tallest roof, 541 m. 10,000 looks go out of walls. 10,000 more are at 1.7 m,
  a person's height, from anywhere outside the buildings: 56% of them stand on land, and the others over the
  river or past the data. For each look, eight columns say how much of the view is building, tree, water, road,
  sidewalk, surface (the rest of the ground), sky, or beyond, which is what lies past the data.
- Autark drew and counted those views in the dataflow
  [Views of a city](dataflows/views-of-a-city.json), in about a minute. It runs in a browser alone, so its
  result is kept.

## Ask and look

1. Open the dataflow, click **Run All**, and open the dashboard from **Share → Open dashboard**.
2. **Facades** has the windows of the city's tallest building, colored by how much sky they see. Choose
   another class in **Class to show**.
3. **Look from here** asks about one place: 80 m over Peck Slip, toward the East River, half of the view is
   sky and a third is water. Change the height or the direction, and **What is seen from here** answers.
   Search for a building by its name, and you look out of its wall.
4. **Find Views** looks for the river: 30 to 60% of the view, from a person's height. **Views found** lists the
   places, the best first, with what the field says (`field_water`) and what Autark sees (`autark_water`).
   **Places found** shows them on the map, and **Look from a view** stands at the first.
5. Choose `tree` in **Look for**. The search runs again, and Autark looks from the new places in your browser.
   Of 100 places it confirms about half: see [What the method gets wrong](#what-the-method-gets-wrong).

On the canvas there is more:

- **Pick a building** with a double-click on **City map**, and run **Facades**. The steps between run with it, and
  the map turns to the building.
- **Brush an axis of Facades' plot** to light the windows inside it, such as those that see some water.
- **Say what to look for with a brush.** Drag along an axis of **Shares**, say from 35 to 60% of water, and run
  **Find Views**: it takes the brush in the place of its menu. **Indices** and **Latent map** light the same
  views. A click beside the brush clears it.
- **Search elsewhere.** In **Where to look**, pick the layer `area`, draw another area on **Search map**, or
  remove the one that is there, and click **Commit edits**.
- **Stand at another place.** Click a row of **Views found** and run **Look from a view**.

## Step 1: Load the city (`city-extract`, `extract-buildings`, `city-shapes`)

These three nodes, the views, the place asked about and the area to search are all that knows this is
Manhattan. An Autark node loads the ground, the water, the streets, the trees and the sidewalks, in meters.

```json
{
  "workspaces": [{"coordinateFormat": "EPSG:32618", "precisionGrid": 0.01}],
  "data": [{"type": "osm", "pbfFileUrl": "docs/examples/data/lower_mnt.osm.pbf", "queryArea": {"bbox": [-74.0194, 40.6988, -73.99, 40.719]},
            "outputTableName": "city", "autoLoadLayers": {"layers": ["surface", "water", "roads"]},
            "tagSets": [{"name": "trees", "type": "points", "tags": [{"key": "natural", "value": "tree"}]},
                        {"name": "sidewalks", "type": "polylines", "tags": [{"key": "footway", "value": "sidewalk"}]}]}]
}
```

**OpenStreetMap Buildings** loads the buildings, a row for each piece, with one `building_id` for each building.
`city-shapes` gives each surface its class. A tree is a point there and a sidewalk a line, so it gives a crown
7 m and a sidewalk 3 m, and a road the width Autark draws its kind with. It cuts the ground so that no piece
lies on another: Autark counts what a view shows, and would count such a place twice. What lies past the data,
up to 2.6 km around it, is a table of its own, `beyond`, so that Autark tells it from the sky.

## Step 2: Learn the views (`kept-views`, `field-training`)

```python
# 74,020 looks from 22,701 places, as the dataflow "Views of a city" makes them.
return curio_load_data("data.curio.lower-manhattan-views")
```

**Train View Field** holds a tenth of the places out and learns the others: 66,677 looks, 20 times over. **How
close the field comes** shows how far off a share is at the places it never saw. Over all classes it is 7.7
points. The mean of the ten nearest looks, the simplest answer one could give, is off by 9.9. Buildings are the
hardest, at 14.5 points, and sidewalks and water the easiest.

`index-formulas` works out six indices of each view from its shares, by the formulas of the paper's interface.
Each line of its **Indices** is a name and a formula, and you can add your own:

```python
import re

import pandas as pd

views = [!! input_0:views !!].copy()
shares = pd.DataFrame(views.filter(like="share_")).rename(columns=lambda name: name.removeprefix("share_"))
# Each line is a name and a formula of the shares. Nothing over nothing counts as 0, and so does a class that no view shows.
for line in [!! formulas !!]:
    name, _, formula = line.partition("=")
    assert formula.strip(), f"Write each index as a name and a formula, such as: openness = sky. This line has none: {line}"
    absent = sorted(set(re.findall(r"[A-Za-z_]\w*", formula)) - set(shares))
    if absent:
        print(f"{name.strip()}: no view shows {', '.join(absent)}, which counts as 0.")
    views[f"index_{name.strip()}"] = shares.assign(**dict.fromkeys(absent, 0.0)).eval(formula).fillna(0).round(4)
return views
```

## Step 3: Ask about a building (`chosen-buildings`, `facade-windows`, `window-estimates`, `window-facades`)

`chosen-buildings` takes what is picked on **City map**, or the tallest building until someone picks. It also
says where the map of it opens. A windows pass puts windows on its walls, in rows of about 3.5 m:

```json
{"compute": [{"type": "windows", "dataRef": "[!! input_0:picked !!]", "rowHeight": 3.5, "columns": ["building_id", "name"], "outputTableName": "windows"}]}
```

**Estimate Views** asks the field for ten points on each window, looking straight out, and takes their mean, in about
three seconds. **Facades** draws them as a layer of windows, in the place of the building.

The tower is seven pieces on the map, and 6,664 of its 12,166 windows stand on walls where two of them touch. Nobody
looks out there, and the field never did. So Estimate Views reads the city's buildings too, and gives a window with
one right in front of it no shares. Its row stays, since a map draws a roof only over walls whose windows it has. The
plot and the numbers of this page are of the other 5,502.

## Step 4: Ask about one place (`one-place`, `one-estimate`, `one-answer`)

A search for a building's name gives the middle of it. From a place in a building one looks out of its wall, so the
eye goes ahead until it stands a meter in front of it.

```python
import geopandas as gpd
import numpy as np
import shapely

buildings, here, height, toward = [!! input_0:buildings !!], [!! place !!], float([!! height !!]), float([!! bearing !!])
eye = gpd.GeoSeries.from_xy([here["lon"]], [here["lat"]], crs=4326).to_crs(buildings.crs).iloc[0]
# A search for a building's name gives a place inside it. From there one looks out of its wall: the eye goes ahead to a meter in front of it.
there = buildings[(buildings["min_height"] <= height) & (buildings["height"] >= height)]
if there.contains(eye).any():
    ahead = shapely.LineString([eye, (eye.x + 9999 * np.sin(np.radians(toward)), eye.y + 9999 * np.cos(np.radians(toward)))])
    walls = there[there.intersects(ahead)].buffer(1).union_all()
    eye = shapely.get_point(shapely.shortest_line(ahead.difference(walls), eye), 0)
    print("This place lies in a building, so the eye stands a meter in front of its wall.")
return gpd.GeoDataFrame({"view_id": ["here"], "bearing": [toward], "pitch": [float([!! pitch !!])]}, geometry=[shapely.force_3d(eye, height)], crs=buildings.crs)
```

A second **Estimate Views** answers. It takes places in any coordinate system.

## Step 5: Ask backwards (`search-area`, `ground-to-stand`, `view-search`)

`search-area` is a **Map Editor** with the shore of the East River drawn in it. `ground-to-stand` keeps the ground in
it that one can stand on, so no place lies in the river:

```python
ground, area = [!! input_0:ground !!], [!! input_0:area !!].union_all()
ground = ground[ground["class"].isin([!! standing !!]) & ground.intersects(area)].reset_index(drop=True)
return ground.set_geometry(ground.intersection(area))
```

**Find Views** starts from 1,000 random places and directions there. Each walks down the slope of what its view
misses, place and direction together, until it is 10 points inside the range asked for. It hands on those that
fit and stand in no building, at least 10 m apart.

The field is an estimate, and a search ends where it is too hopeful. So `search-check` looks from each place
found, through the same lens, and counts:

```json
{"compute": [{"type": "render", "outputTableName": "seen", "viewpoints": {"dataRef": "[!! input_0 !!]", "direction": {"bearing": "bearing", "pitch": "pitch"}},
              "camera": {"fov": 35, "clip": {"near": 1, "far": 2500}}, "tileSize": 64,
              "aggregation": {"type": "classes", "by": "class", "includeBackground": true, "backgroundLayerType": "sky"}}]}
```

`estimate-and-truth` sets both answers side by side and sorts the places by how well they fit what Autark sees.

## What the method gets wrong

These are findings of this port, not the paper's.

- **It is an estimate, and the street is the hardest.** The 7.7 points above are a root mean square over all the looks
  held out. Half of those are over the river or higher than 100 m, where little stands in the way. Out of a window it is
  8.0 points, and at street level on land 11.4, with buildings off by 20 and trees by 14.
- **Between tall buildings it can miss the view at the end of the street.** Look down Wall Street toward the river, from
  60 m up at 40.7050, -74.0070 to the southeast. In five trainings the field said each time that buildings fill about 90%
  of the view. Autark sees 22%, and sky and river at the end of the street.
- **It finds rivers well and trees badly.** Over five trainings, Autark confirmed 85 to 91% of the places found on
  the street with a view of the river, and 48 to 56% of those with a view of trees. One search swings more:
  of its 23 to 27 places by the river, 19 to 23 were confirmed. A crown is 7 m wide, and a step aside changes
  the view.
- **It has a seam due south.** The network reads a direction as a number from -180 to 180 degrees, so the two sides of due
  south are far apart for it. At one place in five, a turn of a fifth of a degree across it moves some class by more than
  10 points. Toward the north, the east or the west such a turn moves nothing.
- **It learns this area alone.** Asked about a place outside the views it read, or higher up, it says that it knows
  nothing there. Another city needs a training of its own.
- **Another machine learns another network,** as good and not the same. So the numbers of the search differ a
  little from those here, and the places found are others. The same network finds the same places on a Mac and on
  Linux. The views made again on a Mac are the same but for the 10,000 out of walls, which are another draw.
- **OpenStreetMap is the city it sees.** 162 of the 5,086 pieces have no height and count as 6 m, few trees have a
  height or a width, and there are no hills. Bridges and viaducts lie flat on the ground, and a motorway is a road like
  any other. So 2 of the 23 places stand in the roadway of FDR Drive, the 2 that Autark does not confirm, and 3 more
  under its viaduct.

## What differs from the paper

- **The city.** The paper reads 18 detailed 3D models of Lower Manhattan. Here it is OpenStreetMap, which works for
  any city.
- **Where it looks from.** The paper starts 10 m from a building and 5 m up. Here the looks start 2 m from one and
  at 1.7 m, and there are looks out of walls and more at a person's height, since that is what one asks about.
- **What is held out.** Whole places, and not single looks whose neighbors were learned.
- **The training.** 20 passes of 256 looks a step in place of 100 of 8. On the paper's own data it learns in a tenth
  of the time and is off by 8.3 points at places held out, where the paper's network is off by 9.1.
- **The search.** It ends inside the range asked for, as the paper says, where the paper's code aims at its middle. It
  leaves the classes nobody asked for free, looks level as a person does, and keeps to the ground of the area.
- **The check.** The paper shows live pictures of the places found. Here Autark counts what is seen from each.

[`SOURCE.json`](../../packages/curio.view-field@1/sources/view_field/SOURCE.json) has the full list,
and the [package's README](../../packages/curio.view-field@1/README.md) each node's settings and tables.

## Another city

1. In [Views of a city](dataflows/views-of-a-city.json), change the extract and the box in *City* and *Buildings of the
   area*, and the `coordinateFormat` to the zone of UTM the city lies in. Run it, and export *Views*.
2. Import the file into the Data Catalog, and load it in *Views of the city* here.
3. Make the same change in this dataflow's *City* and *Buildings of the area*, and give *Look from here* and *Where to
   look* a place and an area there.

No other node names a place. Views measured with other classes, such as brick and glass, work too: the field, its
menu and the plots take whatever the columns `share_<class>` name. The menus of *Facades* and *Shares*, the
formulas of *View indices* and the chart *What is seen from here* list the classes by hand.
