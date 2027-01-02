# `curio.street-marks@1`: Street Marks

Ten nodes that cut streets, count what lies along them, and draw it on Autark's map.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its nodes are under **Street Marks** in the Tools panel's **Node
Catalog** dropdown.

## Nodes

Three work on streets, and each gives a table:

| Canonical id | Label | What it does |
|---|---|---|
| `curio.street-marks/cut-streets` | Cut Streets | Cuts streets where they meet, then into pieces as long as you ask, or shorter where a column is higher. |
| `curio.street-marks/add-nearby` | Add Nearby | Gives each piece the sum, the mean, the least or the greatest of what lies within so many meters of it. |
| `curio.street-marks/street-corners` | Street Corners | Makes a point for each corner, with the mean of the streets that meet there. |

Seven draw such a table on a map:

| Canonical id | Label | What it does |
|---|---|---|
| `curio.street-marks/street-lines` | Street Lines | A line in the middle of the street, at its left and at its right, each as wide as a column of yours. |
| `curio.street-marks/street-bristles` | Street Bristles | A short stroke on each piece, longer where a column is higher. Cut finer, they stand closer together. |
| `curio.street-marks/street-bars` | Street Bars | Bars at one side, in the color of a second column. Bristles at the other side if you want them. |
| `curio.street-marks/street-patterns` | Street Patterns | Dashes that are longer, or waves that are denser, where a column is higher. Good for how sure a number is. |
| `curio.street-marks/street-grid` | Street Grid | Each block as a band of cells, one cell for each column you pick. |
| `curio.street-marks/street-charts` | Street Charts | A small chart on each block: a line for each series, such as the months of five years. |
| `curio.street-marks/corner-rings` | Corner Rings | A ring at each corner, with a part for each column. Or a circle, as wide as one. |

```
[ Streets ] ──► [ Cut Streets ] ──► ○ [ Add Nearby ] ──► ○ [ Street Bars ]
[ Points ] ───────────────────────► ○                ┌─► ○
[ A city, if you like ] ─────────────────────────────┘

[ Add Nearby ] ──► [ Street Corners ] ──► ○ [ Corner Rings ]
[ A city, if you like ] ────────────────► ○
```

The streets can come from any node that gives lines, such as Data Loading or an
Autark node that loads OpenStreetMap, and the points from any that gives points.
Each table can be in a coordinate system of its own. The three that work on
streets run on the server. The seven maps draw in your browser, so they need
[WebGPU](../../docs/USAGE.md#autark-node).

Every size is in meters on the ground, so marks grow and shrink with the map as
you zoom.

## Cut Streets

| Widget | Default | What it holds |
|---|---|---|
| Pieces for each 200 m (`density`) | empty | Empty, each block is one piece. A number makes so many pieces for each 200 m. The name of a column makes more where it is higher: 100 where it is greatest, and none where it is 0 or has no value |
| Share of each block (`middle`) | 1 | How much of each block its pieces take, around its middle, from 0.1 to 1. With 0.6, what is drawn on them keeps off the corners |
| Cut at (`at`) | `corners` | `corners` cuts a street where it meets another, so a piece keeps its bends. `bends` cuts it at each of its own points too |

It gives one table, `pieces`: a line for each, with the columns of its street
and four of its own.

| Column | What it holds |
|---|---|
| `piece_id` | The piece's own id |
| `street_id` | The id of the street it was cut from |
| `bearing` | The way it runs, in degrees clockwise from north |
| `length` | Its length in meters |

- **Two streets meet where they share a point.** A bridge over a street does not
  cut it, and streets that only cross on the map, with no point in common, do not
  cut each other.
- **All pieces of a block are equally long:** the whole number of them that comes
  nearest to what you ask for.
- **Pieces can be cut again,** such as by what Add Nearby found along each block:
  cut into blocks, add up, and cut them once more with that column as the
  density. Where there is more, the pieces stand closer together.
- **A city brings several layers,** and the node needs the name of its roads. On
  the **Grammar** tab, open **Inputs** and put the layer's tag where the input's
  stands: `[!! input_0:table_osm_roads !!]` in place of `[!! input_0 !!]`.

## Add Nearby

Connect the pieces or the corners to the top circle, and the points to the
bottom one: complaints, trees, sensors, a row for each, with its numbers in
columns. To count them, give them a column of ones.

| Widget | Default | What it holds |
|---|---|---|
| Take the points by (`take`) | `distance` | `distance` takes all points that are near enough. `nearest` takes the same number of them for each street, however far they are |
| Meters, or how many points (`amount`) | 20 | The meters of `distance`, or the number of `nearest` |
| Measure from (`around`) | `street` | `street` measures from the whole length of the piece. `middle` measures from the place halfway along it |
| Sum of these columns (`sum`) | empty | The columns to add up |
| Mean of these columns (`mean`) | empty | The columns to average |
| Least of these columns (`min`) | empty | The columns to take the least of |
| Greatest of these columns (`max`) | empty | The columns to take the greatest of |

At least one of the last four names a column. Each is a list, such as
`["potholes", "cracks"]`. A name that ends in a star is every column with numbers
that starts so: `["2020_*"]` takes `2020_jan`, `2020_feb` and all the others.

It gives the table of the top circle back, each row with a column of the same
name for every one taken. A piece with no point near it gets a sum of 0, and no
value for the other three.

- **A point near two streets counts for both.** So the sums of all pieces add up
  to more than there are points, and the more so the farther the distance
  reaches.
- **A column can be taken in one way only,** since both results would have its
  name. For its sum and its mean, give the points the column twice, under two
  names.
- **A line or an area counts by its middle,** as if it were a point.

## Street Corners

| Widget | Default | What it holds |
|---|---|---|
| Columns to average (`mean`) | empty | The columns of the pieces to average at each corner. A name can end in a star, as above |

It gives one table, `corners`: a point wherever pieces meet or one ends.

| Column | What it holds |
|---|---|
| `corner_id` | The corner's own id |
| `pieces` | How many pieces meet there |
| the columns you named | The mean of the pieces that meet there and have a value |

- **Corners need whole blocks.** Give the node what Cut Streets makes with no
  number of pieces and a share of 1. Pieces that take less than all of their block
  do not reach its corners, so they meet at none.
- **To count what lies near a corner itself,** connect the corners to the top
  circle of an Add Nearby, in place of the means.

## The seven maps

Connect the pieces, or the corners for Corner Rings, to the top circle. Each map
draws something at once, or says which columns it waits for.

**A city.** Connect an Autark node that loads OpenStreetMap to the bottom
circle, and its ground, parks, water, roads and buildings lie under the marks. The
map finds them by their kind, whatever the city is called, and leaves out what it
lacks. Left empty, the map shows tiles. The layers of an OpenStreetMap download
from the Discovery Catalog do as well, and so do those of a Python node that
returns a dict with keys such as `roads` and `buildings`.

**A size** takes the name of a column or a number of meters, and empty is none.
What has no size is not drawn. A column runs from 0 to its greatest value, which
gets the widest, longest or highest mark. To hold two maps to one scale, give both
the same **Value of the widest**, or of the longest or the highest: that value then
gets the full size, and one above it goes past.

**A color** takes `#rrggbb` or the name of a column. A column of numbers runs from
light to dark red. A column of words needs its words, where the node has the two
lists: **Kinds in the color column**, such as `["broken", "blocked"]`, and, if you
like, **Colors of the kinds**, one for each in the same order.

Three widgets are on every map:

| Widget | Default | What it holds |
|---|---|---|
| Columns that link other views (`link_by`) | empty | The columns that name a street in the other charts and maps, such as `["street_id"]`. A double-click on a mark lights up the rows with the same values there. Empty, rows are matched by their place in the table, so both have to read the same one |
| Tilt of the map (`tilt`) | 0 degrees | How far the map leans as it opens, up to 75 degrees. 0 looks straight down |
| Draw the city's buildings as (`buildings_as`) | `buildings` | `buildings` stand in 3D, and `polygons` lie flat |

To link two views, draw an edge between the dots on top of them
([Linking charts](../../docs/USAGE.md#linking-charts)). When a map has several
marks for a street, a double-click picks the one drawn last, and every mark of
that street lights up in the views linked to it.

**Where nothing is drawn.** A line, a bristle, a bar, a circle or a part of a ring
has no size where the value is 0, nor where there is none. Those are not the same:
a street with no complaint can be one where nobody complained, and one where
nobody looked. Street Lines tells the two apart with a thin gray line under the
others: give it a column of ones where somebody looked. Patterns, grids and charts
draw a 0, and leave out only what has no value.

### Street Lines

| Widget | Default | What it holds |
|---|---|---|
| Width of the middle line (`middle`) | `4` | The size of the line in the middle of the street |
| Color of the middle line (`middle_color`) | `#0072b2` | Its color |
| Width of the left line (`left`) | empty | The size of the line at the left |
| Color of the left line (`left_color`) | `#d55e00` | Its color |
| Width of the right line (`right`) | empty | The size of the line at the right |
| Color of the right line (`right_color`) | `#882255` | Its color |
| Gray line under the others (`under`) | empty | The size of a gray line in the middle, under the others and at most 4 m wide |
| Widest line (`widest`) | 12 m | How wide the greatest value of a column is drawn |
| Value of the widest (`full`) | 0 | The value that gets that width. 0 is the greatest of each column |
| From the middle to a side line (`apart`) | 15 m | How far the two side lines lie from the middle of the street |

The left of a street that runs north and south is its west, and the left of one
that runs east and west is its north.

### Street Bristles

| Widget | Default | What it holds |
|---|---|---|
| Length of the bristles (`length`) | `10` | Their size |
| Longest bristle (`longest`) | 15 m | How long the greatest value of a column is drawn |
| Value of the longest (`full`) | 0 | The value that gets that length. 0 is the greatest of the column |
| Side of the street (`side`) | `left` | `left`, `center` or `right`. In the center, a bristle reaches as far to both sides |
| Orientation (`stand`) | `perpendicular` | `perpendicular` lies across the street, and `upright` stands up as a post |
| Color of the bristles (`color`) | `#882255` | Their color |
| Kinds in the color column (`kinds`) | empty | The words of a color column, as above |
| Colors of the kinds (`colors`) | empty | A color for each of them |

There is one bristle for each piece, so cut the streets into pieces first, such as
15 for each 200 m. Cut by a column, bristles show that one by how close they stand
and another by their length.

### Street Bars

| Widget | Default | What it holds |
|---|---|---|
| Height of the bars (`height`) | `10` | Their size |
| Highest bar (`highest`) | 22 m | How high the greatest value of a column is drawn, of the bristles too |
| Value of the highest (`full`) | 0 | The value that gets that height. 0 is the greatest of each column |
| Side of the bars (`side`) | `right` | `left`, `center` or `right` |
| Orientation (`stand`) | `perpendicular` | `perpendicular` lies beside the street, and `upright` stands up as a wall, for a city in 3D |
| Color of the bars (`color`) | `#d55e00` | Their color |
| Kinds in the color column (`kinds`) | empty | The words of a color column, as above |
| Colors of the kinds (`colors`) | empty | A color for each of them |
| Length of the bristles (`bristles`) | empty | The size of a bristle on each piece |
| Side of the bristles (`bristles_side`) | `left` | `left`, `center` or `right` |
| Color of the bristles (`bristles_color`) | `#0072b2` | Their color |

A bar is as long as its piece, so cut the streets into pieces first, such as 15 for
each 200 m. With a share of 0.6 to 0.8 in Cut Streets, bars keep off the corners.
Among 3D buildings a high bar that lies flat goes under them: set **Orientation** to
`upright` there.

### Street Patterns

| Widget | Default | What it holds |
|---|---|---|
| Pattern (`pattern`) | `dash` | `dash` has three lengths of dashes, longer for higher values. `squiggle` has four waves, denser for higher values |
| Column to show (`column`) | `length` | The column that sets the pattern. It takes no number |
| Width of the line (`width`) | 1.5 m | How thick the line is |
| Color of the line (`color`) | `#882255` | Its color |

### Street Grid

| Widget | Default | What it holds |
|---|---|---|
| Columns, one for each cell (`cells`) | empty | The columns, in order along the street, such as `["2020_*"]` |
| Rows of cells (`rows`) | 1 | How many rows the cells fill across the street |
| Height of the band (`height`) | 10 m | How wide the band is across the street |

A cell is darker the closer its value is to the greatest of its own column, so
columns of different units can stand side by side. Compare one cell from street to
street, and not two cells of one street.

### Street Charts

| Widget | Default | What it holds |
|---|---|---|
| Draw as (`draw`) | `lines` | `lines` draws a line for each series, and `dots` a dot for each of its values |
| Lines, such as 2020_* (`lines`) | empty | The series, each a name that ends in a star: `["2020_*", "2021_*"]` is two, called 2020 and 2021, each of all the columns that start so, in the order of the table |
| Colors of the lines (`colors`) | empty | A color for each series, in the same order |
| Side of the street (`side`) | `center` | `left`, `center` or `right` |
| Length of a chart (`length`) | 55 m | How long it is along the street |
| Height of a chart (`height`) | 18 m | How high it is |

Every series has as many columns as the first, two at least. All charts of a map
have one scale, from 0 to the greatest value of them all. They read from west to
east, or from north to south.

### Corner Rings

| Widget | Default | What it holds |
|---|---|---|
| Columns, one for each part (`parts`) | empty | The columns, clockwise from north |
| Colors of the parts (`colors`) | empty | A color for each of them, in the same order |
| Inner radius (`inner`) | 8 m | From the corner to where the ring begins |
| Outer radius (`outer`) | 20 m | From the corner to where its longest part ends |
| Outer radius is the most of (`scale`) | `all` | `all` rings share one scale, so they compare. With `each`, the longest part of every ring reaches the outer radius |
| Width of the circle (`circle`) | `10` | The size of a circle at the corner |
| Color of the circle (`circle_color`) | `#882255` | Its color |
| Widest circle (`widest`) | 16 m | How wide the greatest value of a column is drawn |

A part is as wide as its share of the ring's sum, and reaches out with its value.
A column with a value of 0 or less has no part.

## Two tables on one map

A node of this package draws one table. Two cuts of one street, or corners and
streets together, are two tables: connect them to one
[Autark node](../../docs/USAGE.md#autark-node), and give its map a layer with a
`mark` for each. The documents of these nodes, on their **Grammar** tab, show what
a layer holds.

Bristles cut fine at the left, and bars cut coarse at the right:

```json
{"map": {
  "basemap": {"source": "osmLight"},
  "layerRefs": [
    {"dataRef": "[!! input_0 !!]", "title": "Bristles: cracks", "color": "#882255",
     "mark": {"orientation": "perpendicular", "alignment": "left", "height": {"column": "cracks", "range": [0, 15]}}},
    {"dataRef": "[!! input_1 !!]", "title": "Bars: potholes", "color": "#d55e00", "isPick": true,
     "mark": {"method": "rect", "orientation": "perpendicular", "alignment": "right", "height": {"column": "potholes", "range": [0, 22]}}}
  ]
}}
```

Rings at the corners, and a chart of months on each block:

```json
{"map": {
  "basemap": {"source": "osmLight"},
  "layerRefs": [
    {"dataRef": "[!! input_0 !!]", "title": "Charts of months", "getFnv": "series",
     "mark": {"chart": {"type": "lines", "series": ["2020_*", "2021_*"]}}},
    {"dataRef": "[!! input_1 !!]", "title": "Rings of seasons", "getFnv": "column",
     "mark": {"chart": {"type": "ring", "columns": ["summer", "winter"], "inner": 8, "outer": 20}}}
  ]
}}
```

Each layer has a `title` of its own.

## On a dashboard

Pin the maps alone: a dashboard with one of the three that work on streets on it
does not open. A visitor can change a map's numbers, its menus and its tilt. The
texts and the lists, which name columns and colors, keep their values.

## Where it comes from

The marks and their words are those of StreetWeave, a grammar for data laid over
streets:

Paper: Sanjana Srabanti, G. Elisabeta Marai, Fabio Miranda. [StreetWeave: A Declarative Grammar for Street-Overlaid Visualization of Multivariate Data](https://doi.org/10.1109/TVCG.2025.3634647). IEEE Transactions on Visualization and Computer Graphics.

[autk-streets](https://github.com/urban-toolkit/autk-streets) rebuilds its method
on Autark: it cuts the streets, adds up what lies near them and gives the marks
their shapes. [Autark's grammar](https://github.com/urban-toolkit/autk-grammar)
takes it in, as the sources and the `mark` that the documents of these nodes hold.

## Skill

The package ships one skill for Curio's agents,
[`skills/street-marks/SKILL.md`](skills/street-marks/SKILL.md): which node answers
which question, how to wire them, what each widget takes, what each refusal asks
for, and what a picture of marks does not say. Every agent on a dataflow that uses
Street Marks lists it, and a run that writes one of its nodes is handed it
([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

The package has no Python code and needs no library. Add it from the Node Catalog.
