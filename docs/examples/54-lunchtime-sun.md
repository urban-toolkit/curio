# Example: Where is it sunny at lunchtime?

At City Hall Park in Lower Manhattan, from 11 AM to 2 PM on the March equinox:

- **On a bench beside Tweed Courthouse,** in the north of the park. 12 of the park's 47 benches are in the sun all three
  hours, and 43 for at least an hour and a half.
- **On Chambers Street,** along the park's north side. It gets the most sun of the streets around: 112 of the 180
  minutes, on average along it.
- **What takes it away** is 8 Spruce Street, a tower south-east of the park. It casts 35% of all the shade there.

Another day gives other answers:

| 11 AM to 2 PM | March equinox | June solstice | December solstice |
|---|---|---|---|
| Benches in the sun all three hours | 12 of 47 | 37 | 0 |
| Benches in the sun at least an hour and a half | 43 | 47 | 7 |
| The sunniest street, and its minutes in the sun | Chambers Street, 112 | Broadway, 163 | Centre Street, 58 |
| The building that shades the park most, and its part of the shade | 8 Spruce Street, 35% | 25 Park Row, 35% | 25 Park Row, 24% |

This dataflow measures them with the nodes of the [Shade](../../packages/curio.shade@1/README.md) package, on five
kinds of place. Use it to see what to connect to those nodes for a park, a street, a bench or a wall of your own.

Paper: Fabio Miranda, Harish Doraiswamy, Marcos Lage, Luc Wilson, Mondrian Hsieh, Cláudio T. Silva. [Shadow Accrual Maps: Efficient Accumulation of City-Scale Shadows Over Time](https://doi.org/10.1109/TVCG.2018.2802945). IEEE Transactions on Visualization and Computer Graphics, 2019.

> [!NOTE]
> **WebGPU required**
> The Shade nodes and the maps run on your computer's graphics card. Run this example in a Chromium-based browser
> (Chrome / Edge) on a machine with a working GPU stack.

Its data comes with Curio, so nothing is downloaded. The slowest node, **Buildings**, takes about 2 seconds.

## Pipeline overview

```mermaid
flowchart LR
  Q[Where is it sunny at lunchtime? · Note]
  subgraph Loading
    B[Buildings · OpenStreetMap Buildings]
    P[The park · Data Loading<br/>with its clock]
    T[Streets · Data Loading]
    K[Benches · Data Loading]
  end
  P --> S[Day and hours · Sun Steps]
  P --> A[Around the park · Python<br/>the ground within 100 m]
  B --> N[Buildings around the park · Python]
  A --> N
  T --> R[Streets around the park · Python]
  A --> R
  K --> C[Benches in the park · Python]
  P --> C
  P --> F[Far around the park · Python]
  subgraph C1[Case 1, a park · Note]
    M1[Shade on the ground · Measure Shade] --> V1[The park, square by square · autk-grammar]
  end
  subgraph C2[Case 2, streets · Note]
    M2[Shade along the streets · Measure Shade] --> V2[The sunniest streets · Vega-Lite]
    M2 --> W2[Streets on the map · autk-grammar]
    V2 <-. Interaction .-> W2
  end
  subgraph C3[Case 3, a few spots · Note]
    M3[Shade on the benches, step by step · Measure Shade] --> V3[Benches through the hours · Vega-Lite]
    M4[Shade on the benches · Measure Shade] --> V4[Benches on the map · autk-grammar]
    V3 <-. Interaction .-> V4
  end
  subgraph C4[Case 4, buildings · Note]
    M5[Shade on walls and roofs · Measure Shade] --> V5[Walls and roofs in 3D · autk-grammar]
  end
  subgraph C5[Case 5, who causes it · Note]
    M6[Who shades the park · Shade Casters] --> V6[The buildings that shade it most · Vega-Lite]
    M6 --> W6[Those buildings on the map · autk-grammar]
    V6 <-. Interaction .-> W6
  end
  P --> M1
  R --> M2
  C --> M3
  C --> M4
  N --> M5
  P --> M6
  F --> W6
```

Each case stands under a note of its own, which the drawing writes as the name of its box. The drawing leaves out what
all six Shade nodes share: **Buildings** goes to the top circle of each, and **Day and hours** to the middle one. It also
leaves out what the maps draw around what they measure.

## Step 1: Load the buildings and the places

Four nodes know the city, and no other does. Each loads one layer, so whatever reads it needs nothing but the
connection.

| Node | What it loads from `docs/examples/data/lower_mnt.osm.pbf` (© OpenStreetMap contributors) |
|---|---|
| **Buildings** | The 3,038 buildings within about 900 m of the park, in 5,033 pieces, each with its height. Two widgets name the file and the box |
| **The park** | City Hall Park, by its name |
| **Streets** | The named streets that lie on the ground |
| **Benches** | The benches |

**The buildings reach far past the park,** since a tower's shadow does. All the buildings of the file give the same
minutes here.

**The park brings its clock.** Its loader sets one column, `park["time_zone"] = "America/New_York"`, which **Sun Steps**
reads.

**Around the park** is the ground within 100 m of it, a distance its widget sets, and the maps show it. Three short
Python nodes keep what lies there: the 14 streets in it, a row for each, the 74 buildings that reach into it, and the 47
benches in the park itself. **Far around the park** is the same code at 900 m, for the map of case 5.

## Step 2: Set the day and the hours once

**Day and hours** is a **Sun Steps** node. It lists where the sun stands over the park, every 15 minutes, and all six
Shade nodes read it:

| Widget | Here |
|---|---|
| **Days** | March equinox |
| **Start by the clock** | `11:00` |
| **Length by the clock** | 3 h |

The others stay as they are. The year is 2027, from **First day, or any of the year**.

## Step 3: Measure each kind of place

Every case is the same three connections. Only the bottom circle and a widget change:

```
[ Buildings ] ─────► ○
[ Day and hours ] ─► ○ [ a Shade node ] ──► [ a map or a chart ]
[ The place ] ─────► ○
```

| Case | The bottom circle gets | The node, and **Measure on** | It gives |
|---|---|---|---|
| 1. A park | **The park** | Measure Shade, `cells` | The minutes in shade of each 2 m square of open ground |
| 2. Streets | **Streets around the park** | Measure Shade, `along` | The streets, each with its minutes, on average along it |
| 3. A few spots | **Benches in the park** | Measure Shade, `points` | The benches, each with its minutes |
| 4. Buildings | **Buildings around the park** | Measure Shade, `surfaces` | The buildings, each with the share of the time its walls and roof are in shade |
| 5. Who causes it | **The park** | Shade Casters | The buildings that shade the park, the one that does most first |

In every view, yellow is sun and blue is shade.

### 1. A park

**The park, square by square** colors each square by its minutes in shade. The sun stays longest in the corner by Tweed
Courthouse. The southern tip is in shade for two hours at least.

The scale runs from the fewest minutes found to the most, so read its two ends: in December the brightest square is in
shade for 45 minutes.

### 2. Streets

**The sunniest streets** ranks them, and **Streets on the map** colors each by the share of the time it is in shade.
Click a bar, and its street lights up on the map. A double-click beside the bars takes that back. Double-click a street
on the map, and its bar gets an outline. Another street picked there is added to it.

### 3. A few spots

**Benches through the hours** has a row for each bench: when it is in the sun, and when in shade. After 12:45 PM the
shadow of 8 Spruce Street comes over them. From 1:15 to 1:30 PM, 22 of the 47 are in the sun. Click a row, and its bench
lights up on **Benches on the map**.

The case has two Measure Shade nodes, since **A result for each** decides what comes out:

- `time` gives a row for each bench and step, for a chart. Such rows have no shape, because they would lie over one
  another on a map.
- `period` counts all the steps together. Each bench keeps its place, for a map.

### 4. Buildings

**Walls and roofs in 3D** colors each building by the share of the time its walls and roof are in shade, on average over
them. Of the 74, Tweed Courthouse gets the most sun: it is in shade for 35% of the time.

- `surfaces` measures every building it is given, so give it those of the place you study, as **Buildings around the
  park** does, and not a whole city.
- A wall that stands against a neighbor's counts as in shade, all day long.

### 5. Who causes it

**Shade Casters** gives a row for each building that shades the park's open ground. **The buildings that shade it most**
ranks ten, each with its part of all the shade there. The parts can add up to more than 100%, since two buildings can
shade one place. **Those buildings on the map** looks south over the park at them. Click a bar, and its building lights
up there.

## Step 4: Change the day

1. On the **Widgets** tab of **Day and hours**, set **Days** to **December solstice**.
2. Click **Run All**. The five cases follow.

No bench is in the sun all three hours now, and 6 of the 47 never are. Centre Street, on the park's east side, is the
sunniest, with 58 minutes. The sun is low, so buildings farther south reach the park too, such as 28 Liberty, 420 m
away. 25 Park Row leads, with 24% of the shade.

Try another hour too, such as `15:00` in **Start by the clock** on the June solstice.

**Days** also takes **From the first day**, for up to a week. The minutes are then those of a mean day, and **Benches
through the hours** shows on how many of the days a bench is in shade. A new Sun Steps offers a season and the whole year
too. This one stops at more than a week, since that chart's node gives a row for each bench, day and step: 205,860 for a
year, which no dashboard could carry.

## Dashboard

**Day and hours** and the eight views are pinned to the dataflow's dashboard. A visitor needs no account to change the
day, the length of lunch or the step. **Day and hours** then runs on Curio's server, and the Shade nodes in the
visitor's own browser. Without WebGPU they cannot, and say so: the charts keep what was saved, and the maps do not draw.

A chart writes the day and the hours above it. A map's legend is a fixed text, so it names **Day and hours**, the tile
that says when.

## Put in another place

Only the four loading nodes change:

1. **Buildings:** the path of your extract, and a box that reaches about 900 m past your place.
2. **The park:** the file, the name of your place, and its time zone.
3. **Streets** and **Benches:** the file.

Every other node keeps its code and its settings, but for how the two maps in 3D open.

- **A place much larger or smaller than this park** needs another `zoom` in those two maps, on their **Grammar** tab.
  South of the equator, where the sun stands in the north, set the `bearing` of **Those buildings on the map** to 0.
- **A place of another source,** such as a layer of your Data Catalog, works too, in any coordinate system that has a
  code. For a dashboard that people open without an account, keep degrees, a UTM zone of WGS 84 or World Mercator.
- **One node that loads several layers,** such as an Autark node that loads a city, can feed all three circles. Each
  Shade node then has to name the layer it takes, by its tag: see
  [What to connect](../../packages/curio.shade@1/README.md#what-to-connect).
- **In a map,** list the ground around your place first, as here. Autark cuts every later layer to the first one's
  outline. Then name what was measured as its node does, `shade` or `casters`.

## What it leaves out

- **Only buildings cast shade.** Trees, awnings, bridges and clouds do not. In March the park's trees are bare. In June
  they shade benches that this counts as sunny.
- **A building with no height stands 6 m tall,** which is too low for most, so its neighbors look sunnier than they are.
  132 of the 5,033 pieces have none, 5 of them within 100 m of the park.
- **The ground is flat,** and a bench is a point on it.
- **A street is the middle of its roadway,** not its sidewalks. One with less than 40 m in the area is left out, and so
  are bridges and tunnels.
- **A low sun reaches farther.** The box of **Buildings** is wide enough for lunch on any day. For the first and the
  last hours of a day, widen it: a tower's shadow is then longer than 900 m.
- One building is not whole in the file, so **Buildings** leaves it out and says so. It is 37 m tall and 590 m away.

At the edge of a shadow, a place can go either way. Exact rays through the same buildings give each of these streets the
same minutes within 2, and every bench the same at each step but one bench at one step in March, and one in June: there
38 benches are in the sun all three hours, not 37. Another graphics card can differ as little.
