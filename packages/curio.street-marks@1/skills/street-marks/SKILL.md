---
name: street-marks
description: >-
  Use this skill when a dataflow uses Street Marks (curio.street-marks@1) and a task asks what lies
  along streets or at their corners, such as complaints, crimes, trees or noise, which blocks have
  the most of it, how several numbers compare street by street or year by year, or how to show them
  on a map as lines, bristles, bars, dashes, waves, grids, small charts or rings, flat or among 3D
  buildings. It says which of the ten nodes answers which question, how to wire them and a city
  under them, what each widget takes, how a pick links two views, what each of their stops asks
  for, and what a map of marks does not say, also when nobody names the package.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Street Marks package, curio.street-marks@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: cut-streets add-nearby street-corners street-lines street-bristles street-bars street-patterns street-grid street-charts corner-rings
---
## Street Marks

Three nodes make tables of streets, and seven draw them. Cut the streets, add up what is near each piece, then draw.

| The question | The node, `curio.street-marks/...` |
|---|---|
| Where does one block end and the next begin? How do I get short pieces? | **Cut Streets**, `cut-streets` |
| How much of something lies along each street, or at each corner? | **Add Nearby**, `add-nearby` |
| What about the corners? | **Street Corners**, `street-corners` |
| How do up to three numbers compare on each street? | **Street Lines**, `street-lines` |
| Where along a street is there more, in fine steps? | **Street Bristles**, `street-bristles` |
| How high is one number, and what is a second one, or which kind? | **Street Bars**, `street-bars` |
| How sure is a number? | **Street Patterns**, `street-patterns` |
| How do many columns look at once, whatever their units? | **Street Grid**, `street-grid` |
| How did it change over months, and from year to year? | **Street Charts**, `street-charts` |
| What is the mix at each corner? | **Corner Rings**, `corner-rings`, after a Street Corners |

Write no Python that cuts streets or joins points to them: its numbers would differ from these. To rank streets, put a chart after Add Nearby, beside the map.

A node's content is whole as it comes. A plan or a node.create leaves it empty and names only the widgets whose values differ from the defaults below. node.settings.write changes them later.

### Wire them

| Node | Circle 0, the top one | Circle 1 |
|---|---|---|
| Cut Streets | streets: lines | |
| Add Nearby | the pieces, or the corners | the points, a row for each, with numbers in columns |
| Street Corners | whole blocks | |
| Street Lines to Street Charts | the pieces, from Cut Streets or Add Nearby | a city, or nothing |
| Corner Rings | the corners, from Street Corners or Add Nearby | a city, or nothing |

- **To count things, give the points a column of ones** in the node that loads them, and for kinds a column of 0 and 1 for each: `for kind in ["broken", "blocked"]: points[kind] = (points["kind"] == kind).astype(int)`.
- **A city brings several layers,** and Cut Streets needs its roads: in the node's document put the tag of that layer, such as `[!! input_0:table_osm_roads !!]`, in place of `[!! input_0 !!]`, and change nothing else. node.output.read of the city names its layers.
- **Under a map, a city needs no name:** connect any Autark node that loads OpenStreetMap to circle 1, and the map finds its ground, parks, water, roads and buildings by their kind. With circle 1 empty, the map shows tiles.
- **Corners need whole blocks:** a Cut Streets with `density` empty and `middle` 1. Shorter pieces do not reach their corners.
- **To cut by what is near,** use Cut Streets twice: blocks, then Add Nearby, then a second Cut Streets whose `density` is the column that was added. Each cut gives new `piece_id`s and keeps `street_id`.
- **Two tables on one map,** such as bristles of one cut and bars of another, or rings over charts, need Curio's Autark node with both connected and a layer with a `mark` for each. No node of this package draws two.

Cut Streets, Add Nearby and Street Corners run on the server, so a run or a try makes them and node.output.read gives their rows. The seven maps draw in the browser of the person, whose page view.picture shows.

### The widgets

**A size or a density is a text:** the name of a column, a number in quotes such as `"15"`, or `""` for none. **A color is a text** too: `#rrggbb` or a column's name. **Columns go in lists,** such as `["crimes"]`, and `"2020_*"` is every column with numbers whose name starts with `2020_`.

| Node | Widgets, with their defaults |
|---|---|
| Cut Streets | `density` `""`, the pieces for each 200 m, where empty is whole blocks and a column gives 100 where it is greatest; `middle` 1, the share of each block the pieces take (0.1 to 1); `at` `corners` or `bends` |
| Add Nearby | `take` `distance` or `nearest`; `amount` 20, in meters or a number of points; `around` `street` (its whole length) or `middle` (the place halfway along it); `sum`, `mean`, `min`, `max` `[]`. One of the four names a column, and no column is in two of them |
| Street Corners | `mean` `[]`, the columns to average |
| Street Lines | `middle` `"4"`, `left` `""`, `right` `""`, `under` `""` (a thin gray line); `middle_color`, `left_color`, `right_color`; `widest` 12 m, `full` 0, `apart` 15 m |
| Street Bristles | `length` `"10"`, `longest` 15 m, `full` 0, `side` `left`, `stand`, `color`, `kinds` `[]`, `colors` `[]` |
| Street Bars | `height` `"10"`, `highest` 22 m, `full` 0, `side` `right`, `stand`, `color`, `kinds` `[]`, `colors` `[]`; `bristles` `""`, `bristles_side` `left`, `bristles_color` |
| Street Patterns | `pattern` `dash` or `squiggle`, `column` `"length"`, `width` 1.5 m, `color` |
| Street Grid | `cells` `[]`, `rows` 1, `height` 10 m |
| Street Charts | `draw` `lines` or `dots`, `lines` `[]`, `colors` `[]`, `side` `center`, `length` 55 m, `height` 18 m |
| Corner Rings | `parts` `[]`, `colors` `[]`, `inner` 8 m, `outer` 20 m, `scale` `all` or `each`, `circle` `"10"`, `circle_color`, `widest` 16 m |
| all seven maps | `link_by` `[]`, `tilt` 0 (to 75 degrees), `buildings_as` `buildings` (in 3D) or `polygons` (flat) |

- **`full` is the value that gets the full size,** and 0 is the greatest of each column, so each column has a scale of its own. Give it a number to compare two columns of a map by their size, and the same number in two maps to compare those.
- **`stand`** is `perpendicular`, flat on the ground, or `upright`, for a city in 3D, where flat bars go under the buildings.
- **`kinds` and `colors`** go with a `color` that is a column of words: the words, and a color for each in the same order. In Street Charts `colors` pairs with `lines`, and in Corner Rings with `parts`.
- **Each entry of Street Charts' `lines` ends in a star** and is one line: `["2020_*", "2021_*"]` is two, 2020 and 2021, each with as many columns as the other, in the order of the table.
- Bristles and bars take one mark for each piece: give them pieces, such as 15 for each 200 m with a `middle` of 0.6 to 0.8, which keeps off the corners. Grids and charts read best on whole blocks.
- Sizes are meters on the ground. A mark larger than half the way to the next street covers that one's.

### Link them

- A double-click on a mark lights up the same rows in every view joined by an interaction edge. Set `link_by` on each map to the column both tables have: `["piece_id"]` over one table of pieces, `["street_id"]` for the whole street over different cuts, `["corner_id"]` at corners.
- To link blocks with pieces cut from them, give the blocks a column of their own in between, such as `blocks["block"] = blocks["piece_id"]`, which the next cut carries on.
- view.select takes the column that `link_by` names, so set it before you select in a map.

### What a map of marks does not say

- **A street without a line, a bristle or a bar has the value 0, or none at all,** and so has a corner without a circle or a part of a ring. Patterns, grids and charts draw a 0 too. A sum of 0 can mean that nobody looked. Say it, and where the data tells who looked, show it in `under`: a column of ones where somebody did.
- **A longer piece has more beside it.** To compare blocks, divide a sum by `length`, or cut pieces of one length.
- **A point near two streets counts for both,** so the sums of all streets add up to more than there are points. Count the points themselves for a total.
- **Left and right are places for a line,** and do not say on which side of the street something lies.
- **Two widths, or two cells of a grid, compare only within one column,** unless `full` holds them to one scale.
- Few people can make many records. Look at who made them before you call a street the worst.

### When one stops

- *Name a column to take from the points*: put one in `sum`, `mean`, `min` or `max`. *is taken twice*: take it out of one, or give the points that column twice, under two names.
- *No row has a number in*, or *No row of table ... has a number in*: no such column reached the node, or it holds words. The message lists those there are. After an Add Nearby these are the columns of its pieces and those it was told to take, and none of the other columns of its points.
- *fits no column with numbers of*: no column starts so. The message lists them.
- *Streets are lines, and ... is a table of points*: the circles are swapped. Streets and pieces go on top.
- *carries several layers*: circle 0 holds a city. Name its layer of roads, as above.
- *A ring is a mark for corners*: put a Street Corners before Corner Rings. *A corner takes a circle ... or a ring*: this map draws pieces of street, and corners came.
- *needs colorMapDomain*: `colors` has no `kinds` to go with. *they pair one to one*: the two lists differ in length.
- *color must be a color written #rrggbb, or a column of the marks*: the name is not among those it lists.
- *such as "2020_\*"*: an entry of `lines` has no star. *two or more*, or *have as many points*: a series has one column, or fewer than another.
- *draws no mark*: what the map shows is empty, such as `cells`, `lines` or `parts`, or the column is 0 everywhere. Look at the rows that came with node.output.read.
- *a whole number above 0*: of `amount`, when `take` is `nearest`, and of `rows`.
