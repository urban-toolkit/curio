# `curio.view-field@1`: View Field

What can be seen from a window, a corner or a roof, and from where could you see
the river? This package holds a **view field**: a small neural network that
learns, for one area, how much of a view is building, tree, water or sky, or any
other classes, from what was seen from some places of it. It then says it for
any place, height and direction, and finds places with a view you ask for.

Paper: Cobeli, Omar, Valença, Ferreira, Miranda. [A Neural Field-Based Approach for View Computation & Data Exploration in 3D Urban Environments](https://doi.org/10.1109/tvcg.2025.3635528). IEEE Transactions on Visualization and Computer Graphics 32(2), 1540-1553, 2026.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its four nodes are under **View Field** in the Tools panel's **Node
Catalog** dropdown.

## Nodes

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.view-field/sample-views` | Sample Views | The area's buildings | Places and directions to look from |
| `curio.view-field/train-view-field` | Train View Field | Views, with the share of each that each class fills | The field, the views held out, and how far off it is |
| `curio.view-field/estimate-views` | Estimate Views | The field, places or windows, and the buildings | The same rows, with a share for each class |
| `curio.view-field/find-views` | Find Views | The field, an area to look in, and the buildings | Places with such a view, the best first |

Nothing in them names a city or a class. The place comes with the buildings, and
the classes are whatever the views' columns name.

## A table of views

A row is one look from one place. Lengths are in metres.

| Column | What it holds |
|---|---|
| geometry | A point whose third coordinate is the height of the eye |
| `view_id`, `place_id` | A name for the look, and one that the looks from the same place share |
| `bearing` | Where it looks, in degrees clockwise from north |
| `pitch` | How far up, in degrees above the horizon |
| `share_<class>` | How much of the view that class fills, from 0 to 1, a column for each class. Those of a view add up to 1 |

**Sample Views** gives all of these but the shares. What is seen is measured by a
render pass of an [Autark node](../../docs/USAGE.md#autark-node), on the graphics
card of whoever runs it. The dataflow
[Views of a city](../../docs/examples/dataflows/views-of-a-city.json) has the
three nodes between, for any city.

## Sample Views

It reads the buildings as a layer, or as the table `buildings` of what a node
hands on: a row for each piece, with `height` and `min_height` above the ground.
A piece with no height counts as 6 m, as an Autark map draws it. The looks come
out in the buildings' own coordinate system when it measures in metres, and else
in the area's zone of UTM.

| Widget | Default | What it sets |
|---|---|---|
| Between places (`spacing`) | 30 m | How far apart the places in the open are |
| From a building (`distance`) | 2 m | How near a building they may be |
| Lowest height (`lowest`) | 1.7 m | A person's eyes |
| Heights, up to the tallest roof (`heights`) | 10 | How many heights each place looks from |
| Looks at each height (`looks`) | 2 | In random directions |
| Looks out of walls (`walls`) | 10,000 | From random points on the walls that face the open |
| More looks from the lowest height (`street`) | 10,000 | From anywhere outside the buildings, a river included |
| Seed (`seed`) | 1 | The same seed gives the same looks again. On another machine, those out of walls may be others |

## Train View Field

It holds a tenth of the places out, learns the rest, and says how far off a share
is at the places it never saw. Views in degrees are moved to the area's zone of
UTM. Shares that do not add up to 1 are refused: give what is missing a column of
its own, such as `share_other`.

| Widget | Default | What it sets |
|---|---|---|
| Passes (`passes`) | 20 | How often it goes over all the views. More of them learn the views better and the places held out worse |
| Seed (`seed`) | 0 | Which places are held out, and where the network starts |

It learns on a graphics card where there is one: 67,000 views in under half a
minute, and in about a minute on a laptop's processor. One machine learns the
same network each time. Another learns one that is as good and not the same.

| Key | What it holds |
|---|---|
| `views` | The views held out, with `latent_1` and `latent_2`, their place on a map where views that look alike lie near each other, and `sample`, a random order: a plot of the rows with a `sample` under 1,000 shows a thousand of them |
| `errors` | `class`, `field` and `nearest`: how far off a share is for each class, and for `all`, as a root mean square, beside the mean of the ten nearest views |
| `loss` | `pass`, `views` (learned or held out) and `error` |
| `classes` | The classes, as a list that a [menu can follow](../../docs/USAGE.md#choices-that-follow-the-data) |
| `weights`, `settings` | The field, for the two nodes below |

## Estimate Views

Its second input is a table of places with a `bearing`, in any coordinate system,
or the windows of a [windows pass](../../docs/USAGE.md#windows-and-clusters-passes)
whose table is named `windows`. A window counts as the mean of a few random
points on it, looking straight out (**Points a window**, `points`, 10). Its third
input is the buildings, as Sample Views reads them.

A field knows nothing past the area, the heights and the tilts of the views it
learned, nor inside a building. A place there is left out, and the run says how
many were. When every place is, the node stops and says what the field knows.

A window there keeps its row and has no shares, and so does one with a building
less than a metre in front of it, as on the walls where two pieces of a building
touch. A map draws a roof only over walls whose windows it has.

## Find Views

It asks the field backwards. Ten times as many starts as places asked for walk
down the slope of what their view misses, place and direction together. They
stay in the area, which can be areas or lines, and out of the buildings.

| Widget | Default | What it sets |
|---|---|---|
| Look for (`look_for`) | | A class the field learned |
| Its share of the view (`share`) | 30 to 100% | |
| Height of the eye (`heights`) | 1.7 to 1.7 m | |
| Tilt of the look, at most (`tilt`) | 0 degrees | A person looks level |
| Places to find (`count`) | 100 | At most |
| Between places (`apart`) | 10 m | So that one good spot is not handed on many times |
| Aim inside the range by (`margin`) | 10 points | The field is an estimate, and a search ends where it is too hopeful. A range less than twice as wide is aimed at in its middle |
| Seed (`seed`) | 1 | |
| And (`conditions`) | | More to ask for, such as `tree >= 0.1` or `tree / (road + sidewalk) > 1`. A share goes from 0 to 1 here |

**To look for what a brush picked,** plot the field's views with an axis for each
share, add a selection tag to this node with `view_id` as its column, and hand it
on in the node's code: `brushed=[!! selection brushed !!],`. The views brushed say
which axes the brush is on and how far. The menu counts again once nothing is
brushed. Another seed or other views hold others out, so brush again after them.

**Check what it finds.** Feed the places to a render pass and compare. On Lower
Manhattan, over five trainings, Autark confirmed 85 to 91% of the places found
with a view of the river from the street, and 48 to 56% of those with a view of
trees.

## Examples

[Example 43](../../docs/examples/43-view-field-lower-manhattan.md) asks what the
windows of a building see, and where else one could stand to see the river. The
views it learns from are the dataset `data.curio.lower-manhattan-views`.

## What differs from the paper and its code

[`SOURCE.json`](sources/view_field/SOURCE.json) lists it, with the commit and the
digests of the files. `test_view_field_package.py` holds the package to what the
original's own network and search gave.

## Skills

The package ships one skill for Curio's agents,
[`skills/view-field/SKILL.md`](skills/view-field/SKILL.md): how to measure the
views, how to wire its nodes, and how to read what they return. Every agent on a
dataflow that uses the package lists it, and a run that writes one of its nodes is
handed it ([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

Curio installs the package's Python libraries with it: `torch`, `scipy`,
`shapely`, `geopandas`, `pandas` and `numpy`. The package is installed for you
when Curio starts with `--with-examples`; otherwise add it from the Node Catalog.
