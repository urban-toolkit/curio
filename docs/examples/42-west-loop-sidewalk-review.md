# Example: Which places of a sidewalk map should a person check first?

Tile2Net, by VIDA-NYU, finds the sidewalks in an aerial photo and draws the pedestrian network from
them. Here it draws 83 km of lines in Chicago's West Loop, on Cook County's photo of 2025, which the map
streams from the county's service. That is far more than a person can check line by line. So the **Screen
Tiles** node names the map tiles where the model's mask of the sidewalks and the lines drawn from it
disagree. A person brushes those tiles in a plot, sees them light up on the photo, writes down a judgment
of each place, mends the lines, and keeps the mended network for other dataflows. Four judgments are
written already. The map and the plot are pinned to the dataflow's dashboard.
[Example 41](41-tile2net-south-loop-sidewalks.md) shows what Tile2Net returns, and what such a network is
worth.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

Tile2Net itself runs on the server, and this example needs a GPU there. On dev.urbantk.org's, the whole
dataflow takes a little over a minute. Without one the 60 windows take the model about 10 minutes, and Curio
stops a node after 10, or after 5 when it was started with `--deploy`, whose `--exec-timeout` sets that limit.
The model's weights, 578 MB, download when Curio starts with `--with-examples`, or at the first run. The 960
tiles of the photo that the example reads come with Curio. The tiles of another box are downloaded from the
county's service, which sent 960 in a minute and a half, and can take many minutes on a slow day.

The numbers below are of a run on dev.urbantk.org. On another GPU, or with another build of PyTorch, the
model can answer a little differently. Most numbers then hardly change, but the flags can, since they follow
from the looks that the screen names (Step 2). With answers that differed a little, it named three looks on
the same photo and not five, and flagged 114 tiles and not 140, 108 of them the same.

## Pipeline overview

```mermaid
flowchart LR
  P[west-loop-photo · Data Loading<br/>Cook County's photo, an endpoint] --> S[west-loop-sidewalks · Extract Sidewalks<br/>Tile2Net on the West Loop]
  P --> T[tile-screen · Screen Tiles<br/>where the mask and its lines disagree]
  S --> T
  S --> N[drawn-network · Python<br/>the network's lines]
  S --> A[drawn-areas · Python<br/>the areas of the sidewalks and crosswalks]
  T --> M[screened-tiles · Python<br/>the tiles, with their measures]
  N --> E[fixed-network · Map Editor<br/>the judgments and the fixes]
  M --> E
  M --> O[tile-plot · autk-grammar<br/>the tiles' measures, to brush]
  E --> R[tile-review · autk-grammar<br/>the review map, on the photo]
  P --> R
  A --> R
  E <-.-> R
  O <-.-> R
  E --> F[fixed-lines · Python<br/>the fixed network alone]
  F --> X[network-file · Data Export<br/>a GeoJSON file]
```

The dotted edges are interaction edges: they carry what a person picks or brushes from one node to the
other, never data.

## Data

- `data.cookcounty.aerial-photo-2025`, in the Data Catalog: Cook County's aerial photo of 2025, an
  endpoint of the Discovery Catalog with pixels of 0.15 m. The dataset holds the photo's address and no
  picture: a map streams the tiles in view from the county's service, and Curio keeps as files only the
  tiles that Extract Sidewalks and Screen Tiles read. Credit: Cook County GIS 2025 Imagery.
- `model.curio.tile2net`, in the Model Catalog: Tile2Net with its authors' weights.

## Step 1: Draw the map to check (`west-loop-photo`, `west-loop-sidewalks`)

`west-loop-photo` loads the photo's dataset by its id.

```python
collection = curio_load_collection("data.cookcounty.aerial-photo-2025")

return collection
```

`west-loop-sidewalks` is Tile2Net's own node, **Extract Sidewalks**, with one change: where its code names
no tiles (`tiles=None`), this one names a box, its west, south, east and north in degrees, and reads the
photo's tiles of zoom 19 in it.

```python
from tile2net_sidewalks import run_tile2net

model = curio_load_model("model.curio.tile2net")
photo = curio_load_tiles(input_0, bounds=(-87.676, 41.8778, -87.644, 41.8879), zoom=19, most=16 * [!! max_windows !!])
return run_tile2net(photo, model, curio_output_file, max_windows=int([!! max_windows !!]))
```

The box goes from Damen Avenue to just past the Kennedy Expressway, and from the rail tracks north of Fulton
Street down to Jackson Boulevard. It holds 960 tiles of about 57 m a side, which the model reads in 60
windows of 4 by 4, so the node's **Maximum windows per run** is 60.

The model finds 774 areas of sidewalk and 491 of crosswalk, and draws 4,525 lines from them, 82.8 km:
71.9 km of sidewalks, 7.4 km of crosswalks, and the short lines that join the two. The lines fall into 159
parts that do not meet, and the longest holds 59% of their length.

To check another place, write its box in this node and, word for word, in the next one, raise **Maximum
windows per run** when the box holds more of them, and move the map's `camera` there (Step 3). Take the four
judgments of this area out of the Map Editor, with the red cross beside each, then **Commit edits** (Step 5).
Three things to know about the box:

- Curio downloads its tiles from the county's service in the first run, and keeps them for seven days.
- A window is one tile of zoom 17. Where the box cuts one, the model may draw no line in it, and the node
  says in how many. So take the box a little larger than the place.
- The screen of Step 2 needs many places to compare, so take a box about as large as this one. In a trial box
  of 400 tiles, 256 of them in whole windows, it had none to point out. A box this large can have none
  either: of 28 boxes of 960 tiles in and around the West Loop, 4 got no look, and so no flag.

## Step 2: Ask where the model disagrees with itself (`tile-screen`)

Tile2Net answers twice for each sidewalk: with its mask, the pixels it takes for one, and with the line it
draws from them. Where a piece of the mask has no line near it, one of the two may be wrong. **Screen
Tiles** looks for such places. It takes the photo first and what Extract Sidewalks returned second, and
its code names the same box.

```python
from tile2net_sidewalks import screen_tiles

photo = curio_load_tiles(input_0, bounds=(-87.676, 41.8778, -87.644, 41.8879), zoom=19)
return screen_tiles(photo, input_1, seed=int([!! seed !!]), excluded=[!! excluded !!])
```

In each tile the node picks one point of the mask and measures the strip around it: the mask that is joined
to that point, within 5 m of it. Its `tiles` table has a row for each tile, with these columns among others:

| Column | What it holds |
|---|---|
| `sidewalk_pixels` | The tile's pixels that the mask takes for a sidewalk. |
| `uncertain_pixels` | The tile's pixels, of any kind, that the model was less than 200 of 255 sure of. |
| `strip_pixels` | The strip's pixels. |
| `unsupported_pixels` | Those of the strip that lie more than 2 m from every sidewalk line; a crosswalk's line does not count. The tile disagrees when they are more than a fifth of the strip. |
| `flagged` | 1 when the tile disagrees and shows one of the looks the screen names. |

A flag is a disagreement between the mask and its lines, not a verified error. The node measures 727 of the
960 tiles; the others hold too little of the mask, or none. 181 tiles disagree, and 140 of those are flagged.

A look is what is around the point, in one word or two. `Green`, `Light` and `Gray` are pixels beside the
strip, `Dark` and `Mixed` pixels on it, `Road` and `Edge` a road close by, `Cross` a crosswalk close by, and
`Bend` and `Fork` the strip's shape. The screen names the looks whose places disagree more often than places
without them. They change with the photo and the area, so read them in your own run: connect a **Simple
View** to the node and open its `candidates` tab, which has a row for each look.

| Column | What it holds |
|---|---|
| `title` | The look: a word, or two joined by a plus sign. The `tiles` table has a column by that name: 1 where a tile shows the look, 0 where it does not, -1 where it could not be measured. |
| `tiles` | How many tiles show it. |
| `pairs` | How many places with the look the screen compared, each with one without it, in the same part of the area and about as uncertain. |
| `with_signal`, `without_signal` | In how many of those pairs the place with the look disagrees, and in how many the other one does. |

The farther `with_signal` is above `without_signal`, the more the look has to do with the disagreement.
Two counts close together, or a handful of pairs, say little.

Here the screen had 74 places to compare. It wants 108 before it searches further, so the `status` in its
`screen` table, of which a Simple View shows only the start, says `insufficient exploration blocks`. The looks
it names in this box rest on few places, then, and a box a little to the side can have others.

## Step 3: See the places on the photo (`drawn-network`, `drawn-areas`, `screened-tiles`, `tile-review`)

Three short Python nodes take the tables the map needs. `drawn-network` takes the lines in the map's own
coordinates.

```python
return [!! input_0:pedestrian_network_map !!]
```

`screened-tiles` takes the tiles of the screen.

```python
return [!! input_0:tiles !!]
```

`drawn-areas` puts the areas of the sidewalks and of the crosswalks in one table, in the map's coordinates
too.

```python
import pandas as pd

# The areas Tile2Net found, in the map's coordinates.
areas = pd.concat([[!! input_0:sidewalk_polygons !!], [!! input_0:crossing_polygons !!]], ignore_index=True)
return areas[["f_type", "geometry"]].to_crs(3395)
```

`tile-review`, **Review the tiles**, draws them all on the photo. Its first input is the Map Editor of Step
5, which hands on the network (`input_0`), the tiles (`input_1`) and the judgments (`findings`).

```json
"map": {
  "basemap": {
    "source": { "urlTemplate": "[!! input_1 !!]", "attribution": "" },
    "isPick": true,
    "pickZoom": 19
  },
  "camera": { "center": [-87.655989, 41.882854], "zoom": 15.2 },
  "highlightColor": "#2962ff",
  "layerRefs": [
    { "dataRef": "[!! input_0:input_1 !!]", "title": "Tiles", "opacity": 0.1 },
    { "dataRef": "[!! input_2 !!]", "title": "Areas", "getFnv": "f_type", "colorMapDomain": ["sidewalk", "crosswalk"],
      "colorMapCategoryColors": ["#1b9e77", "#d95f02"], "opacity": 0.6, "stroke": false, "legend": true },
    { "dataRef": "[!! input_0:findings !!]", "title": "Findings", "color": "#e7298a", "opacity": 0.5 },
    { "dataRef": "[!! input_0:input_0 !!]", "title": "Network", "selectFields": ["segment_id"], "color": "#ffe600", "width": 2 }
  ]
}
```

From the photo up, the map shows:

- **Tiles**, a thin outline around each tile of the screen, with next to no fill.
- **Areas**, the model's mask: sidewalks in green, crosswalks in orange.
- **Findings**, the places a person judged, in magenta.
- **Network**, the lines, in yellow.

Green with no yellow line near it is a sidewalk the lines left out. A yellow line where the photo shows no
walkway is one too many. The map opens on the whole area; zoom in with the mouse's wheel to see a place.

## Step 4: Brush the tiles to look at first (`tile-plot`)

**The tiles' measures** is a parallel coordinates plot: an axis for each of the five columns above, and a
line for each of the 727 tiles that were measured, amber when the tile is flagged. Its `filter` leaves out
the other tiles, which have no strip: their `unresolved` is 1.

```json
"plot": {
  "mark": "parallel-coordinates",
  "title": "Pixels of each map tile",
  "dataRef": "[!! input_0 !!]",
  "filter": [{ "attribute": "unresolved", "op": "==", "value": 0 }],
  "axis": ["sidewalk_pixels", "uncertain_pixels", "strip_pixels", "unsupported_pixels", "flagged"],
  "axisLabels": ["Sidewalk", "Uncertain", "Strip", "Unsupported", "Flagged"],
  "color": "flagged",
  "colorMapDomain": ["unused", "1"],
  "events": ["brushY"],
  "selectFields": ["tile_id"],
  "highlightColor": "#2962ff"
}
```

1. On the **Flagged** axis, press at about 0.9 and drag up past the top. The 140 flagged tiles turn blue in
   the plot and light up on the map.
2. On the **Unsupported** axis, press at about 400 and drag up past the top. A line now has to pass both
   brushes, so 23 tiles stay lit: the flagged ones with the most mask that no line follows. Look at those
   first.
3. Zoom in on one of them on the map, and compare its lines with the photo.

A brush holds every line within 10 px of its axis, so its lower end is soft: the 23 tiles have 386
unsupported pixels or more. Drag a brush to move it, and click its axis beside it to take it off.

A double-click on the map does the reverse: it lights a tile's line in the plot, and a second one drops it.
A tile that was not measured has no line to light. From far out a double-click takes several tiles at a
time, and one alone once a tile is about a sixth as wide as the map.

The two nodes know a tile by its `tile_id`: `selectFields` names it in the plot, and on the map `isPick`
and `pickZoom` make the photo's own tiles of zoom 19 the ones that light up. The squares of the **Tiles**
layer could light up in their place, but Autark fills a lit area with solid color, which would hide the
photo just where a person wants to look. The first word of `colorMapDomain` is one that no tile holds: it
takes the first of Autark's colors, a blue too much like that of a lit line.

To brush by a look, add its `title` from the `candidates` table as the last entry of `axis`, and run the
node. The plot gets an axis by that name: press near its top and drag up past it, and the tiles that show the
look light up. Brush **Flagged** too, and only its flagged tiles stay lit.

## Step 5: Write down what you find (`fixed-network`)

**Sidewalk network, fixed** is a Map Editor. It holds the network, the tiles, and a layer of its own,
`findings`, for the judgments. Four come with the example, each on a flagged tile:

| Tile | Where on the map | Judgment |
|---|---|---|
| `19/134500/194847` | Upper right, on the Kennedy Expressway just north of Lake Street | **Mapping issue**, extra mapping: "This is a sign bridge over the Kennedy Expressway, drawn as a crosswalk. Nobody walks here." |
| `19/134488/194861` | At the bottom, just right of the middle, on Adams Street just east of Aberdeen Street | **Mapping issue**, missing or broken, under a tree canopy: "The north sidewalk has no line for about 60 m from the corner, where street trees cover it." |
| `19/134457/194863` | In the lower left corner, below the round white roof of an arena | **Unclear**, on open paving: "Lines zigzag across a paved courtyard between two buildings. From above I cannot tell where people walk." |
| `19/134459/194859` | Lower left, along the edge of that roof | **Looks right**, on open paving: "A wide paved walk runs along the arena's south side, and one line follows it from end to end. Nothing to mend." |

Each judgment has one of three verdicts. **Mapping issue** says that the map is wrong. **Unclear** says that
the photo cannot tell. **Looks right** is for a flag that is no mistake: a wide sidewalk or a plaza can be
flagged for its width alone, since its edges lie more than 2 m from the line down its middle. Write that
down too, so that nobody has to look at the place again.

To judge a place yourself, take tile `19/134498/194855`, one of the 23 of Step 4, on the right beside the
Kennedy Expressway. It lies on Halsted Street just north of Madison Street, where the line of the east
sidewalk stops though the sidewalk goes on:

1. Zoom in on the place on the map.
2. In the Map Editor, choose the `findings` layer, then **Add areas**. When the node shows its code, as in a
   dataflow just opened, the **Output** button of its header brings up its layers.
3. On the map, click the corners of an area around the place, and double-click the last one.
4. Fill in the form: a verdict, then for a mapping issue what is wrong with the map and what the photo shows
   there, an observation in your own words, and the tile. Click **Add area**. The map goes blank for a few
   seconds, as after every edit, and draws again with the new finding, in blue while it is picked.
5. **Commit edits** runs the nodes below with it, in about five seconds.

To read a tile's id, choose the **Tiles** layer, then **Edit areas**, and click the tile on the map: the id
heads the form. While a tool is open a brush lights no tile, and the click takes the brush's place. To see the
brushed tiles again, go back with the arrow at the top of the node, and brush again.

## Step 6: Put the map right

The Map Editor mends the network too. Take the sign bridge out of it:

1. Zoom in on the finding on the Kennedy Expressway. A yellow line crosses all the lanes in the magenta
   area.
2. In the Map Editor, choose the **Network** layer, then **Remove lines**, and click that line on the map. It
   is a crosswalk of 56 m.
3. Click **Remove 1 line**. The map draws 4,521 lines, one fewer than before.
4. **Commit edits**. The file of the next step then holds 4,521 lines.

**Undo** in the node puts the line back, and **Commit edits** hands on all 4,522 again. The node's
**Provenance** drawer lists every edit and every run as well: open an earlier one, and **Put this code back
in the node**.

Other faults are too small to see from here: a line that stops a little short of the next one, or two lines
that cross and share no corner, so that no route turns from one into the other. Ask the **Network Fixer**,
one of Curio's agents, to "Check the sidewalk network". It finds 156 parts cut off from the rest, 31 ends on
a line with no corner there, 14 lines drawn twice, 9 crossings with no shared corner and 4 ends that stop
short, and selects such lines on the map. "Fix them, but leave the parts that are cut off" then mends them,
as edits in the list of **Sidewalk network, fixed**. The agent's card has a row for each fix, with its own
**Undo**, and **Commit edits** hands them on. The guide says what the agent
[finds](../USAGE.md#checking-a-network-of-lines) and how it
[mends](../USAGE.md#fixing-a-network-of-lines).

The example ships with no such fix. An edit finds its line by its `segment_id`, which on another GPU or
another build of PyTorch can be another.

## Step 7: Keep the mended network (`fixed-lines`, `network-file`)

`fixed-lines` takes the network alone out of what the Map Editor hands on, in longitude and latitude.

```python
return [!! input_0:input_0 !!].to_crs(4326)
```

`network-file` is a Data Export node: **Download west-loop-network.geojson** gives the lines, 1.2 MB, each
with its `segment_id` and its kind, `f_type`. They are 4,522 of the 4,525: three, each shorter than a
centimeter, are not drawn on a map.

The Map Editor's **Save output dataset** toggle, the database icon in its header, is on. Each run keeps the
network, the tiles and the judgments together in your Data Catalog, under **Saved outputs**, by the node's
name, in place of the ones kept before. To use them in another dataflow, find **Sidewalk network, fixed**
with **Browse Data Catalog +** in the Tools panel's **Data Catalog** dropdown, add it to the project, and
drag its icon onto the canvas. A node below the one it makes reads the network as `[!! input_0:input_0 !!]` and
the judgments as `[!! input_0:findings !!]`. A guest on a Curio started with `--deploy` saves nothing in the
Data Catalog, and keeps the file.

## The dashboard

**Share → Open dashboard** opens the map above the plot. A viewer brushes the plot and picks tiles on the
map as on the canvas, and sees the findings of the last run. The Map Editor is not on the dashboard, so a
viewer writes no judgment there and mends no line.

## What the review is worth

- **What it saves.** Two brushes bring 960 tiles down to 23 to look at first.
- **What a flag is worth.** All four places judged here were flagged. Two are mistakes of the map, one
  cannot be told from above, and one is right. So the number of flags is not a number of mistakes.
- **What it misses.** The screen measures one point of each tile, and only where the model saw a sidewalk. A
  sidewalk that the mask misses too raises no flag.
- **Whose judgments they are.** They are a person's, made from above on a photo of one day. What the photo
  cannot tell takes a picture from the street, or a visit.
