# `model.curio.tile2net@1`: Tile2Net (sidewalks from aerial photos)

Tile2Net, by VIDA-NYU, finds the sidewalks, crosswalks and roads in an aerial
photo of about 0.3 m a pixel and draws the pedestrian network from them: a
line for each sidewalk and crosswalk, and the short lines that join them.
Curio runs its network, HRNet-OCR, with PyTorch on the trained weights
Tile2Net's authors publish.

Paper: Maryam Hosseini, Andres Sevtsuk, Fabio Miranda, Roberto M. Cesar Jr., Claudio T. Silva. [Mapping the walk: A scalable computer vision approach for generating sidewalk network datasets from aerial imagery](https://doi.org/10.1016/j.compenvurbsys.2023.101950). Computers, Environment and Urban Systems, 2023.

This is a model package: the model's two nodes, the module that holds their
logic, and where the model's weights come from. The
[Model Catalog](../../docs/MODEL-CATALOG.md) lists it, and its card, dropped on
the canvas, offers both nodes. Its skill, `tile2net`, tells Curio's agents on a
dataflow that uses it how to wire, review and analyze what it returns.

| Part | What it is | License |
|---|---|---|
| `models/tile2net/satellite_2021.pth` | The weights, Tile2Net's authors' trained checkpoint, 578 MB, which Curio downloads from their files on figshare ([10.6084/m9.figshare.33315570.v1](https://doi.org/10.6084/m9.figshare.33315570.v1)). Never shipped | No license stated on figshare |
| `sources/extract-sidewalks.py` | The Extract Sidewalks node's code: the photo's tiles, its setting and one call of `run_tile2net` | MIT |
| `sources/screen-tiles.py` | The Screen Tiles node's code: the photo's tiles, its settings and one call of `screen_tiles` | MIT |
| `sources/tile2net_sidewalks/` | The module both nodes call, from Luiza Melo's work: the photo read on the map's tiles, the network run on each window, the polygons and lines, their ids, and the screen | MIT |
| `sources/tile2net_sidewalks/network/` | Tile2Net's HRNet-OCR network code, at commit `c737a4e` of its repository, which `SOURCE.json` records file by file with what was changed | BSD-3-Clause (`LICENSE.tile2net`, `LICENSE.tileseg`) and MIT (`LICENSE.hrnet`) |
| `sources/tile2net_sidewalks/pednet/` | Tile2Net's code that turns the masks into polygons and the pedestrian network, at commit `beeda45`, recorded in its `SOURCE.json`, with momepy's shape measures | BSD-3-Clause (`LICENSE.tile2net`, and momepy's notice in `shapes.py`) |

## Nodes

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `model.curio.tile2net/extract-sidewalks` | Extract Sidewalks | An aerial photo a Data Loading node gives, as map tiles or as an RGB GeoTIFF | The class and confidence rasters, the sidewalk and crosswalk polygons, the network's lines, one row per map tile and the run's recipe, each by its key |
| `model.curio.tile2net/screen-tiles` | Screen Tiles | The same photo on its first circle, Extract Sidewalks on its second | The screen's tiles, its candidates and its status, each by its key |

**Extract Sidewalks** reads the photo on the zoom-19 map tiles, in windows of
4 by 4 tiles, 1,024 pixels a side, about 230 m at Chicago's latitude. It runs
the network on each window, joins the windows' classes, and draws the
polygons and the network as Tile2Net does. Its code names the photo's tiles in
one line, then makes one call of `run_tile2net`, the function of the package's
module `tile2net_sidewalks`, which the header above the code lists:

```python
from tile2net_sidewalks import run_tile2net

model = curio_load_model("model.curio.tile2net")
photo = curio_load_tiles(input_0, tiles=None, zoom=19, most=16 * [!! max_windows !!])
return run_tile2net(photo, model, curio_output_file, max_windows=int([!! max_windows !!]))
```

| Widget | Default | What it sets |
|---|---|---|
| **Maximum windows per run** (`max_windows`) | 48 | The most windows one run reads. The code asks for at most 16 tiles a window. Tiles that fall in more windows than this, or a GeoTIFF that needs more, stop the node before the network loads, with a message naming how many. A window takes about ten seconds on a CPU. |

The photo is one of two kinds:

- **A photo of tiles**, which its service gives as map tiles. The Discovery
  Catalog has aerial photos of several places, each added on its source's
  page. An Autark map draws the whole photo, and this node reads the tiles its
  code names. Select them on that map, and put the selection's tag in place of
  `None`, `tiles=[!! selection tiles !!]`, as
  [Select tiles on a map](../../docs/USAGE.md#select-tiles-on-a-map) says. Or
  write their ids there, such as
  `tiles=["17/33632/48716", "17/33633/48716"]`: an id of zoom 17 names the 16
  tiles of a window, and one of zoom 19, such as `19/134528/194864`, a single
  tile. Or give a box instead of `tiles`, its west, south, east and north in
  degrees, such as `bounds=(-87.6269, 41.8758, -87.6243, 41.8777)`. Curio
  downloads the tiles before the node runs. Tile2Net reads zoom 19, so it needs
  a photo that has it.
- **An RGB GeoTIFF**, with 8-bit red, green and blue bands, a coordinate
  system and a georeferencing transform. The line of tiles hands it on as it
  is, so the code needs no change.

A photo of tiles is read as a GeoTIFF of the same pixels is, but for these:

- **Windows.** A window is one tile of zoom 17, whichever of its tiles the
  code names. A GeoTIFF's windows start at the tile of its northwest corner.
- **Gaps.** The tiles may lie apart, in a box of at most 768 windows, about
  40 km² at Chicago's latitude. Only the windows that hold a picture are run
  and counted, and `coverage` has one row per tile the code names.
- **Tiles with no picture.** Where the service has no picture, or gives one
  that is transparent or of one color, there is no photo: `classes` is 255
  there. A tile the photo's edge crosses stays as it is, and the white a
  service puts beyond the edge is read as ground.
- **Windows in part.** Tile2Net draws no polygon and no line in a window when
  more than a quarter of it is black or has no picture, so name whole windows,
  by their ids of zoom 17, and make a box about a window wider than the area
  on each side. The run prints how many windows drew nothing for want of
  pictures.

A photo coarser than 0.35 m a pixel runs, and the run prints a note: narrow
sidewalks may be missed. The node runs on the GPU when the machine has one
(CUDA), else on the CPU, in float32 either way.

It returns a dict, each part read by its key with a chip such as
`[!! input_0:pedestrian_network !!]`:

| Key | What it holds |
|---|---|
| `pedestrian_network` | The network's lines in longitude and latitude, each with `segment_id`, `f_type` (`sidewalk`, `crosswalk` or `sidewalk_connection`) and `length_m`, its length on the ground |
| `pedestrian_network_map` | The same lines in Autark's map coordinates (EPSG:3395), with `segment_id` and `f_type`: the ones a map draws and a Map Editor edits |
| `sidewalk_polygons`, `crossing_polygons` | The areas the network found, in longitude and latitude, each with `sidewalk_id` or `crossing_id` and `f_type`. Their corners are on the grid a page keeps, 1e-7 of a degree or about a centimeter, so a map draws them as they are: an area pinched thinner than that can be in several parts, and a sliver nowhere 6 cm wide in Autark's map coordinates is left out |
| `coverage` | One row per map tile: `tile_id` (`19/x/y`), `tile_x`, `tile_y`, `zoom`, `coverage_fraction`, `sidewalk_pixels`, `vectorized_context` and its square |
| `classes` | A GeoTIFF of each pixel's class: 0 sidewalk, 1 road, 2 crosswalk, 3 background, 255 where the photo has none |
| `confidence` | A GeoTIFF of 255 times the probability of that class, 0 where the photo has none |
| `provenance` | One row: `run_id` and `recipe`, the photo, the weights and every setting of the run as JSON text |

In both networks, a line that ends on another shares a corner with it there, so
a route can go from one to the other. `run_city_tile2net` hands a city's
baseline back as it was prepared: in one prepared before the package gave lines
these corners, or rounded the areas for a map, they stay as they were until it
is prepared again.

Each id comes from its feature's shape, so a rerun gives each feature the id it
had on the same photo with the same torch build and device, and a Map Editor's
edits find their features again. On another build or device, a pixel near a
tie between two classes can move a line, and a Map Editor then reports an edit
of it as matching no feature, never applying it to another line.

**Screen Tiles** screens each tile of an extraction for places where the
sidewalk mask and its lines disagree. It measures each tile at one seeded
point on its mask: what the photo shows there, and whether more than a fifth
of the mask within 5 m of it lies over 2 m from a sidewalk line. Looks that
come with that disagreement more often than without it, in at least three of
its blocks of 3 by 3 tiles, become candidates for a person to check. Its code
names the photo's tiles, then makes one call of `screen_tiles`:

```python
from tile2net_sidewalks import screen_tiles

photo = curio_load_tiles(input_0, tiles=None, zoom=19)
return screen_tiles(photo, input_1, seed=int([!! seed !!]), excluded=[!! excluded !!])
```

Name the same tiles, or the same box, as in Extract Sidewalks, or give this
node a tag of the same map's selection: the node stops on a photo, or on tiles,
that the extraction did not read. A GeoTIFF needs none named.

| Widget | Default | What it sets |
|---|---|---|
| **Seed** (`seed`) | 709 | Fixes every draw, so a rerun gives the same screen. |
| **Tiles left out** (`excluded`) | none | Tiles kept out of the screen with their neighbors, each by its `tile_id`, such as tiles already reviewed. |

It returns `tiles`, one row per tile the photo covers, in Autark's map
coordinates, with its pixels, its strip's, whether it could be measured and
one column per candidate; `candidates`, one row per candidate; and `screen`,
the run's status. The screen is exploratory: a disagreement is between the
mask and its lines, not a verified error, and its status says so.

## A dataflow

```
Data Loading (the photo) → Autark (the map its tiles are selected on) → Extract Sidewalks → Python Computation (its network for the map) → Map Editor → Autark (map and plot)
Data Loading (the photo) and Extract Sidewalks → Screen Tiles (the same selection) → Python Computation (its tiles) → the same Map Editor
```

With a box or ids in the code, or with a GeoTIFF, it needs no first map.

The Map Editor keeps a person's judgments of the tiles in a layer of its own,
and the Autark node draws the tiles, the network and the judgments on a map
beside a parallel coordinates plot of the tiles. The package's skill gives the
nodes' code.

A Python Computation node wired from Extract Sidewalks reads the network by
its key:

```python
lines = [!! input_0:pedestrian_network !!]

return lines.groupby("f_type", as_index=False).agg(lines=("segment_id", "size"), length_m=("length_m", "sum"))
```

## The weights

The weights are Tile2Net's authors' trained checkpoint, `satellite_2021.pth`,
578 MB, so they are in neither the Curio repository nor the pip package. The
first time a node runs the model, or when it starts with `--with-examples`,
Curio downloads them from the URL the manifest names, the authors' file on
figshare, and checks the file against the size and SHA-256 digest the manifest
names. figshare states no license for them. Later runs read them where they
were placed, as
[DEPLOYMENT.md](../../docs/DEPLOYMENT.md#model-weights-a-package-fetches) says.

The module checks the file's size and digest again before it loads it, and
loads it with torch's weights-only load, which builds tensors and nothing
else, but for the checkpoint's one float32 score, which a reader of float32
numbers builds in place of numpy's.

## Setup

Curio installs the package's Python libraries with it: `torch`, which runs
the network, `centerline`, `geopandas`, `numpy`, `pandas`, `pyarrow`, `pyproj`,
`rasterio`, `scipy`, `shapely` and `tqdm`, which draw the polygons and the
lines, and `networkx`, which the skill's analyses of the network use. It asks
for no version of torch: Curio's images hold torch built for CUDA, so adding
the model there installs no other. The module needs torch 2.6 or later, for
its weights-only load, and stops with a message naming the torch it found
when it is older.
