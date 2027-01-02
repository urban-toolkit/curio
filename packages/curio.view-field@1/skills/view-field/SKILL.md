---
name: view-field
description: >-
  Use this skill when a task asks what can be seen from somewhere in a city, or from where something
  can be seen: how much sky, water or greenery the windows of a building have, what a person sees at
  a corner or from some height, or where to stand for a view of the river, trees or a monument. Use
  it too when a dataflow uses View Field (curio.view-field@1) and a task writes, wires, reads or
  fixes its Sample Views, Train View Field, Estimate Views or Find Views node. It gives the table of
  views they share, how the views are measured with a render pass, how the four nodes are wired, the
  columns they return, how a brush says what to look for, and how far to trust their numbers.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's View Field package, curio.view-field@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: sample-views train-view-field estimate-views find-views
---
## View Field

View Field holds the method of the neural view field (Cobeli and others, IEEE TVCG, 2026). A small network learns, for one area, how much of a view each class fills, from what was seen from some places of it. It then answers for any place, height and direction, and finds places with a view one asks for. A plan names each of the four nodes by its type, `curio.view-field/<id>`. A Python Computation node cannot import their functions, so each step is one of these nodes.

### A table of views

Each row is a look: a point whose third coordinate is the height of the eye in metres, with `view_id`, `place_id` (shared by the looks from one place), `bearing` in degrees clockwise from north, `pitch` in degrees above the horizon, and a column `share_<class>` from 0 to 1 for each class. The shares of a look add up to 1, so what no class names needs a column too, such as `share_other`. The classes are whatever these columns name.

### The nodes, in order

1. **Loading** hands on the city as layers: `buildings`, a row for each piece with `height` and `min_height`, and whatever else is to be told apart, such as trees and the ground, each with a column `class`. Only loading names the place.
2. **Sample Views**, `sample-views`, chooses where to look from. It reads the buildings and hands on the looks, without shares.
3. **An Autark node** measures them: a `render` pass whose `viewpoints` name the looks and have `"direction": {"bearing": "bearing", "pitch": "pitch"}`, whose layers each have `"classProperty": "class"`, and whose `aggregation` is `{"type": "classes", "by": "class", "includeBackground": true, "backgroundLayerType": "sky"}`. Its document draws nothing. It runs in the browser, on the reader's graphics card: about 1,500 looks a second. So the views are measured once, exported, and kept as a dataset.
4. **A Python step** takes each row's shares out of its column `compute` (a dict, or its JSON text: `["render"]["classes"]`) and names them `share_<class>`.
5. **Train View Field**, `train-view-field`, learns the views and hands on a dict: `views` (those held out), `errors`, `loss`, `classes`, `weights` and `settings`.
6. **Estimate Views**, `estimate-views`, takes that dict, places or windows, and the buildings, one circle each in that order. The windows come from a `windows` pass of an Autark node whose `outputTableName` is `windows`.
7. **Find Views**, `find-views`, takes the dict, a layer of areas or lines to look in, and the buildings, one circle each in that order.

- To ask about a field that is trained already, add the nodes of steps 6 and 7 to the same Train View Field node. Do not train twice.
- A chart reads one table, so a short Python step takes `errors` or `views` out of the dict first. An Autark plot names it with a chip, `[!! input_0:views !!]`.
- **A brush that says what to look for:** a plot of the field's `views` with an axis for each share and `"selectFields": ["view_id"]`, a selection tag of it on the Find Views node with `view_id` as its column, and one line more in that node's call: `brushed=[!! selection brushed !!],`. While something is brushed it takes the place of the menu and its range. The conditions hold with either.
- Windows drawn on a map as a layer need the pass's own columns `center`, `normal`, `width` and `height`, and for the roofs over them `sourceFeatureIndex`, `geometryIndex`, `polygonIndex`, `ringIndex` and `edgeIndex`. A step between that keeps fewer columns gives hollow buildings.
- Find Views' menu lists the classes of the field, so its first input must have run.

### The settings that matter most

| Node | Widget | Default | What it sets |
|---|---|---|---|
| Sample Views | `spacing` | 30 | Metres between places in the open. Halving it gives four times as many |
| Sample Views | `lowest` | 1.7 | The lowest height of the eye, a person's |
| Sample Views | `walls`, `street` | 10,000 each | Looks out of walls, and more at the lowest height, from anywhere outside the buildings |
| Train View Field | `passes` | 20 | More of them learn the views better and the places held out worse |
| Estimate Views | `points` | 10 | Points asked on each window |
| Find Views | `look_for`, `share` | none, 30 to 100% | The class, and how much of the view it fills |
| Find Views | `heights` | 1.7 to 1.7 | The eye's lowest and highest height |
| Find Views | `apart`, `count` | 10 m, 100 | How far apart the places are, and how many at most |
| Find Views | `margin` | 10 points | How far inside the range to aim |
| Find Views | `conditions` | none | More to ask for, as texts: `tree >= 0.1`, `tree / (road + sidewalk) > 1`. Shares here go from 0 to 1 |

### What they return

- Sample Views and Estimate Views: the table of views. Estimate Views adds the shares, which add up to 1. A window with a building less than a metre in front of it keeps its row and has no shares, so count only the rows that have some.
- `errors`: `class`, `field` and `nearest`, a row for each class and one for `all`. They are root mean squares over all the places held out: 0.08 means a share is off by about 8 points. At a person's height between buildings it is off by more.
- Find Views: places, the best first, with `view_id`, `bearing`, `pitch`, `eye` (the height), the estimated shares, `steps`, `latent_1` and `latent_2`, and `wanted`, the ranges asked for as JSON: `{"water": [0.3, null]}` is 30% or more.

### How to read them

- **They are estimates.** Say how far off the field is when you give a number, from `errors`.
- **A field knows its own area, heights and tilts alone, outside the buildings.** Estimate Views leaves other places out and says how many. When all are, it stops with what it knows. For another area, measure views there and train again. A search for a building's name gives a place inside it: ask from in front of its wall, or from a window.
- **A search ends where the field is too hopeful.** Check its places with a render pass and say how many it confirms. On Lower Manhattan nine in ten with a view of the river hold, and about half of those with a view of trees.
- When nothing is found, the node says by how much the nearest misses. Ask for less, for a larger area, or for other heights.
- Another machine trains another network, as good and not the same. Compare numbers of one training only.
- To say what a new building takes from the windows around it, do not train: an `impact` pass of an Autark node looks out of each in both cities, as in the dataflow "What a new tower takes".
