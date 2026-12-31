# Example: How much sun do the new towers take from Central Park?

Seven towers of 238 to 472 m stand south of Central Park. In November and December, from 8 AM to 4 PM, they put
23.7 ha of the park in shade for more than half an hour a day longer, out of the 129.5 ha of open ground south of 79th
Street. For 5.9 ha it is more than an hour.

**Would shorter towers with the same floor area take less?** In the park, much less. On the streets around it, in
summer, a little more:

| Ground that gets that much more shade a day | Towers as built | Half as tall |
|---|---|---|
| **The park, November and December:** more than 30 minutes, in ha | 23.7 | 4.9 |
| More than 60 minutes | 5.9 | 1.4 |
| **The streets around it, June and July:** more than 30 minutes, in ha | 4.8 | 3.9 |
| More than 60 minutes | 2.0 | 2.4 |

**Which buildings shade the park most?** Central Park Tower, One57 and 220 Central Park South, all three among the
seven. Then come two older ones, the Solow Building and Deutsche Bank Center.

This is the study that the paper of Shadow Accrual Maps closes with, on OpenStreetMap as it stood on December 30, 2026.

Paper: Fabio Miranda, Harish Doraiswamy, Marcos Lage, Luc Wilson, Mondrian Hsieh, Cláudio T. Silva. [Shadow Accrual Maps: Efficient Accumulation of City-Scale Shadows Over Time](https://doi.org/10.1109/TVCG.2018.2802945). IEEE Transactions on Visualization and Computer Graphics, 2019.

> [!NOTE]
> **WebGPU required**
> The Shade nodes and the maps run on your computer's graphics card. Run this example in a Chromium-based browser
> (Chrome / Edge) on a machine with a working GPU stack.

Its data comes with Curio, so nothing is downloaded but the maps' tiles. A run takes about a minute.

## Pipeline overview

```mermaid
flowchart LR
  Q[The shade of the seven towers · Note]
  subgraph Loading
    A[Area · Python<br/>the ground to measure, and its clock]
    C[City · autk-grammar<br/>parks, water and streets]
    B[Buildings · OpenStreetMap Buildings] --> L[City layers · Python<br/>a height for every piece]
    S[Study area · Map Editor<br/>the park, drawn on the map]
    W[Month weights · Python]
  end
  A --> S
  A --> D[Days and hours · Sun Steps]
  A --> Y[Twelve months · Sun Steps]
  subgraph Without the seven towers
    P1[Proposal · Map Editor<br/>takes them out] --> V1[Proposed city · autk-grammar]
    P1 --> M1[Shade in the period · Measure Shade]
    P1 <-.-> V1
  end
  subgraph As built
    M2[Shade in the period · Measure Shade] --> H1[Shade to show · Python]
    O[Buildings on the area · Python] --> F[Shade on the buildings · Measure Shade<br/>walls and roofs]
    F --> H1 --> X1[Shade · autk-grammar]
  end
  subgraph Half as tall
    P3[Proposal · Map Editor<br/>draws them again, half as tall] --> V3[Proposed city · autk-grammar]
    P3 --> T3[Tower · Stack Blocks] --> M3[Shade in the period · Measure Shade]
    P3 <-.-> V3
  end
  L --> P1
  L --> M2
  L --> P3
  L --> O
  A --> O
  S <-.-> X1
  M1 --> R[Study area shade · Python]
  M2 --> R
  M3 --> R
  S --> R
  R --> K[Change in shade · Python]
  M1 --> K
  M2 --> K
  M3 --> K
  K --> H2[Shade to show · Python] --> X2[Shade added and removed · autk-grammar]
  R --> Z[Totals · Simple View]
  K --> Z
  L --> E[Who casts it · Shade Casters]
  S --> E
  E --> X3[Who shades the area · autk-grammar]
  E --> G1[Top buildings · Vega-Lite]
  G1 <-.-> X3
  L --> M4[Shade each month · Measure Shade]
  Y --> M4
  S --> M4
  M4 --> N1[Month by month · Python]
  W --> N1
  N1 --> G2[Shade by month · Vega-Lite]
  N1 --> G3[Weighted shade · Vega-Lite]
  M4 --> N2[Score · Python]
  W --> N2
  N2 --> X4[Score of each spot · autk-grammar]
```

The dotted edges are interaction edges: they carry what a person picks from one view to another, never data. The
drawing leaves out what many nodes share. **Days and hours** goes to every Measure Shade but the one of the months, and
to **Who casts it**. **Area** goes to the bottom circle of each **Shade in the period**, and **Area**, **City** and
**Study area** to the maps.

## Step 1: Load the city

| Node | What it loads |
|---|---|
| **Area** | The ground to measure, 1,920 by 2,200 m from 53rd to 79th Street, with the time zone that its hours are counted in |
| **City** | Parks, water and streets, for the maps |
| **Buildings** | The 9,787 buildings on that ground and within 700 m of it, whose shade can reach there, from `docs/examples/data/central_park_south.osm.pbf` (© OpenStreetMap contributors) |
| **City layers** | The same buildings, each piece with a height. 155 of the 13,832 pieces have none in OpenStreetMap: each gets the mean of the others, moved from building to building by at most a quarter of it |
| **Study area** | The park south of 79th Street, drawn on the map of the shade |
| **Month weights** | How welcome shade is in each month, from -1 to 1: not at all in winter, and most in summer |

## Step 2: Three cities that differ in seven towers

Each scenario takes the buildings of **City layers** and changes the towers alone:

- **Without the seven towers:** its **Proposal**, a Map Editor, takes out Central Park Tower, 111 West 57th Street, 432
  Park Avenue, 53 West 53, One57, 220 Central Park South and 520 Park Avenue.
- **As built** changes nothing. It also measures the walls and roofs of the buildings on the area, for the map **Shade**.
- **Half as tall:** its **Proposal** takes the same seven out and draws each again. Its outline has the tower's shape,
  at the size that holds the tower's floor area at half its height. **Tower** then stands the tallest one's blocks on
  its outline, so you can shape them: up to six, each with a height, a width and a depth.

**Shade in the period** is the same node in all three. It measures the open ground in squares of 4 m, for the hours that
**Days and hours** sets once.

## Step 3: Read the views

Run the dataflow with **Run All**, and open its dashboard from **Share → Open dashboard**.

- **Totals** has two tables, each under its own tab. **scenarios** is the shade in each of the three: on average, a spot of
  the park is in shade for 117 minutes a day without the towers, 135 as built and 124 with the shorter ones. **changes** is
  what changes from one of them to another, with the hectares above.
- **Shade added and removed** shows where. The towers' shade falls on the park's south-west corner, by Columbus Circle,
  and fans out as far as the lake. It leaves out ground that changes by less than half an hour a day.
- **Shade** colors the ground, the walls and the roofs of the city as built, on one scale.
- **Who shades the area** colors each building by the minutes of shade it casts on the park, and **Top buildings** ranks
  eight of them. Central Park Tower casts 9.0 minutes a day on average over the open ground, One57 8.2 and 220 Central
  Park South 7.7. Click a bar, and its building lights up on the map.
- **Shade by month** says when: on average 40 ha of the park are in shade in December, and 3 in June.
- **Weighted shade** and **Score of each spot** weigh each month's shade by how welcome it is. The southern edge scores
  lowest, since its shade falls in winter.

## Step 4: Ask something else

- **Summer:** on the Widgets tab of **Days and hours**, set **First day** to June 1, 2026, and click **Run All**.
  Under **changes** in **Totals**, the rest of the ground then has the streets' numbers of the table above.
- **Shorter towers:** in **Change in shade**, compare scenario 1 with scenario 3. They are numbered in the order of the
  three above.
- **The longest shade without a break:** in both **Shade to show** nodes, pick **Continuous** in place of **Gross**. For
  a map of it, set **Sun directions as one within** to 0 in the three **Shade in the period**: one wrong step breaks a
  long shade in two.
- **Another area:** in **Study area**, pick the layer `study_area`, choose **Add**, draw it on the map **Shade**, and
  click **Commit edits**. **Totals** gets a row for each area, and one for the rest of the ground.
- **Another building:** in a **Proposal**, pick a building on its **Proposed city** and set its `height`, remove it, or
  draw an outline and give it a `height`. The brown ground on that map is what the scenario cleared.
- **Other weights:** set the twelve numbers of **Month weights**.

On the dashboard, a visitor with no account can change the days, the measures, the scenarios to compare and the weights.
New days run the Shade nodes in the visitor's own browser, which needs WebGPU for them. Without it, the charts and tables
keep what was saved. The two maps of the proposed cities are on the canvas alone.

## How it differs from the paper

| In the paper | Here |
|---|---|
| Two ways to add shadows up fast, the shadow accrual maps that give it its name | Neither. Each direction of the sun gets a picture of its own, as on [Autark's page of the paper](https://github.com/urban-toolkit/autark/tree/12fb678011d/usecases/src/shadows). By the paper's own theorem the shade is the same, and only the time it takes differs |
| The sun at every minute | At the middle of every 15 minutes, a setting of **Days and hours**, and directions within 2 degrees of each other as one, a setting of each Shade node |
| A building counts as one of the three nearest that block a spot | Every building in the way counts, or the nearest one alone, a setting of **Who casts it** |
| Shorter towers fitted to their lots | Each is one block around the middle of the tower it stands for, whatever its lot is |

**The paper finds that shorter, wider towers put more ground in shade for over an hour a day.** Here that holds on the
streets in summer, and not in the park in winter. The difference may come from the lots: some of them did not take the
whole floor area at half the height, so the paper's shorter towers were not half as tall.

**How exact the numbers are:** counting directions of the sun within 2 degrees as one makes a run quick, and moves a spot
of the park by 3 minutes a day on average. With each direction by itself, the 23.7 ha become 23.1 and the 5.9 become 6.1.
Exact rays through the same buildings then give 408 spots spread over the park the same minutes within one.

## Put in another city

Only the loading nodes and the two **Proposal** nodes change:

1. **Area:** the box, in the meters of your place's UTM zone, and its time zone.
2. **City** and **Buildings:** the path of your extract. Let it reach about 700 m past the area.
   [`build_example_pbfs.py`](../../scripts/build_example_pbfs.py) cuts one.
3. **Study area** and each **Proposal:** drawn on your city's map.
4. **Month weights:** south of the equator, summer is in December.

Every other node keeps its code and its settings. A much larger or smaller area needs another `zoom` in the maps, on
their **Grammar** tab.

## What it leaves out

- **Only buildings cast shade,** on flat ground: no trees, no hills, no clouds, and no light thrown back by glass.
- **What stood on the seven sites before.** "Without the towers" is the city of 2026 with seven buildings taken out.
- **A wall that stands against a neighbor's counts as in shade,** all day long. It adds about 25 minutes a day to a
  building here.
- **Heights that nobody has mapped** are estimates.
