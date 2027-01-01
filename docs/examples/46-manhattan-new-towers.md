# Example: Where would a new tower go in Manhattan, and what would it take from the city?

The lot at 113 Greenwich Street, in the Financial District, has built 45% of what it may. Here are two towers for it with
the same floor area, 220,000 square feet. One is wide, 80 by 120 feet, and one is slender, 65 by 65. **Which takes more
from the views of One World Trade Center, and from the sky over the streets?** The slender one, of both:

| | Wide tower | Slender tower |
|---|---|---|
| Height, in m | 73 | 160 |
| **Buildings that lose view of the landmark** | 1 | 3 |
| Of these, seen in fewer looks from it | 0 | 0 |
| **Pieces of street that lose more than 1 point of sky**, of 211 near the lot | 3 | 11 |
| Mean change of the sky over them | -0.2% | -0.5% |

**Which neighborhood suits a new tower?** That depends on what one cares about. With eight measures that count the same,
from arrests and noise to subway stations and sky, SoHo, Little Italy and Hudson Square come first of 32 neighborhoods,
and the Financial District fourth.

This follows the paper of Urbane, on the city's open data and on OpenStreetMap as it stood on December 30, 2026.

Paper: Nivan Ferreira, Marcos Lage, Harish Doraiswamy, Huy Vo, Luc Wilson, Heidi Werner, Muchan Park, Cláudio Silva. [Urbane: A 3D framework to support data driven decision making in urban development](https://doi.org/10.1109/VAST.2015.7347636). IEEE Conference on Visual Analytics Science and Technology, 2015.

> [!NOTE]
> **WebGPU required**
> The maps, and the nodes that measure views and sky, run on your computer's graphics card. Run this example in a
> Chromium-based browser (Chrome / Edge) on a machine with a working GPU stack.

Its data comes with Curio, so nothing is downloaded but the maps' tiles. A run takes about a minute.

## Pipeline overview

```mermaid
flowchart LR
  Q[Where to build in Manhattan · Note]
  subgraph Loading
    C[City · autk-grammar<br/>the ground] --> G[Buildings and ground · Python<br/>in meters, a height for every piece]
    B[Manhattan's buildings · OpenStreetMap Buildings] --> G
    N[Manhattan's neighborhoods and points · Data Loading]
    S[Streets and their sky · Data Loading]
    O[Own points · Data Loading<br/>a CSV file of yours]
  end
  subgraph Neighborhoods
    N --> M[Neighborhood measures · Python]
    S --> M
    O --> M
    M --> W[Weights · Python] --> V[Measures · Vega-Lite]
    M --> R[Neighborhood score · Python]
    W --> R
    R --> NM[Neighborhood map · autk-grammar]
    R --> NT[Neighborhood table · autk-grammar]
    R --> K[Ranking · Vega-Lite]
    M --> D[Density · Python] --> DM[Density map · autk-grammar]
    K <-.-> NM <-.-> NT
  end
  subgraph Buildings of one neighborhood
    G --> P[Picked buildings · Python]
    M --> P
    P --> BM[Building measures · Python] --> BS[Building score · Python]
    W --> BS
    BS --> BP[Building map · autk-grammar]
    BS --> BT[Building table · autk-grammar]
    BS --> L[Landmarks · Vega-Lite]
    L <-.-> BP <-.-> BT
  end
  subgraph Around the landmark
    G --> A[Around the landmark · Python]
    BM --> A
    A --> E[Site · Map Editor<br/>marks the lot]
    E --> X[Existing · autk-grammar]
    E <-.-> X
    E --> Y[Cameras · Python]
  end
  subgraph Wide tower
    E --> T1[Tower · Stack Blocks] --> I1[Impact · autk-grammar] --> H1[What changes · autk-grammar]
  end
  subgraph Slender tower
    E --> T2[Tower · Stack Blocks] --> I2[Impact · autk-grammar] --> H2[What changes · autk-grammar]
  end
  Y --> I1
  Y --> I2
  I1 --> Z[Changes · Python]
  I2 --> Z
  Z --> F[Designs side by side · Vega-Lite]
  Z --> J[Changes by row · autk-grammar]
  J <-.-> H1
  J <-.-> H2
```

The dotted edges are interaction edges: they carry what a person picks from one view to another, never data. The drawing
leaves out what many nodes share. **Manhattan's neighborhoods and points**, **Streets and their sky** and **Own points**
also go to **Building measures**, the first and the third to **Density**, and the second to **Cameras**. **City** goes to
**Neighborhood map** and **Density map**, and **Site** to each **Impact**.

## Step 1: Load the city

| Node | What it loads |
|---|---|
| **City** | The ground of Manhattan |
| **Manhattan's buildings** | 46,321 buildings in 58,864 pieces, from `docs/examples/data/manhattan.osm.pbf` (© OpenStreetMap contributors) |
| **Buildings and ground** | Both in meters. 1,083 pieces have no height in OpenStreetMap: each stands 6 m above its base |
| **Manhattan's neighborhoods and points** | 32 neighborhoods, and arrests, noise complaints, restaurants, schools, subway stations, street trees, new buildings and lots, from NYC Open Data and the MTA |
| **Streets and their sky** | 20,533 pieces of street, each with the share of the sky seen from its middle |
| **Own points** | Nothing, until you give it a CSV file with a longitude and a latitude in each row |

The sky comes from a dataflow of its own, **A city's streets and the sky over them** (`docs/examples/dataflows/streets-and-their-sky.json`).
It cuts a city's streets where they meet, into pieces of about 125 m, and looks straight up from 1.5 m above the middle of
each. It measures any city whose map you give it.

## Step 2: Score the neighborhoods

**Neighborhood measures** counts what each neighborhood has, for each square kilometer, and takes the mean of what is no
count: how much of the allowed floor area is built, the year of the buildings, and the sky. **Weights** says how much each
measure counts. It opens with one eighth for each of the eight that are good or bad: more is better for restaurants,
schools, subway stations, trees, new buildings and sky, and less is better for arrests and noise. What is built and the
year are shown and not scored. **Measures** draws the weights in their order.

**Neighborhood score** puts each measure between 0 and 1, from the neighborhood with the least of it to the one with the
most, and adds them up by their weights.

## Step 3: Look into one neighborhood

**Picked buildings** keeps the buildings of the neighborhood that its menu names, the Financial District as it opens: 759
of them. **Building measures** counts what is within 300 m of each, and **Building score** adds that up by the same
weights. In **Landmarks** are its 20 tallest buildings.

## Step 4: Put two towers on one lot

**Around the landmark** keeps the 2,996 buildings within 1,500 m of One World Trade Center, the tallest. **Site**, a Map
Editor, marks the lot. Each scenario then has the same three nodes:

- **Tower** stands blocks on the lot, a base of 5 m that fills it and a tower above, stretched until they hold the floor
  area.
- **Impact** draws the city as it is and with the tower, and counts pixels in both. From the landmark it looks out at eight
  heights in 36 directions, and counts how much of all it sees each building fills. From 211 pieces of street within 300 m
  of the lot it looks straight up, and counts the sky.
- **What changes** draws what loses in red and what gains in blue. The new building is yellow and the landmark green, and
  the map opens on the lot.

## Step 5: Read the views

Run the dataflow with **Run All**, and open its dashboard from **Share → Open dashboard**.

- **Neighborhood map** and **Building map** each stand above a plot with an axis for each measure and a line for each
  place, the average in blue. Drag along an axis, and its places light up on the map and in the table, which lists the
  measures themselves from the best score down.
- **Ranking** orders the neighborhoods by their score, and **Landmarks** the tallest buildings by height. Click a bar, and
  its place lights up on the map and in the table.
- **Density map**, on the canvas alone, shows where the subway stations are, spread over a quarter mile.
- **Designs side by side** puts the two towers against each other, number by number.
- **Changes by row** lists what each tower changes, the buildings and then the pieces of street, the largest changes first.
  Trinity Commons loses the most view: it fills 0.21% of what the landmark sees, and 0.14% behind the slender tower. It
  still shows in 11.5% of the looks, so only the pixels tell. Click the row of a building, and it lights up on both maps.

## Step 6: Ask something else

- **Other weights:** write ten numbers in **Weights**, in the order of **Measures**, such as
  `[0, 0, 0, 0, 0.5, 0, 0, 0, 0, 0.5]` for the subway and the sky alone. Below 0, less is better. A measure with a weight
  of 0 leaves the plots, and `[]` is equal weights again.
- **One measure on the map:** pick it in **Neighborhood score** or in **Building score**, in place of the score.
- **Another neighborhood:** pick it in **Picked buildings**. The landmark is then its tallest building, or the one that
  you pick in **Around the landmark**, and no building there is marked as the lot yet. In **Site**, pick the layer
  `around` and **Edit**, click a building on **Existing**, set its `design` to 1, and click **Commit edits**.
- **Another tower:** shape it in **Tower**: up to six blocks, each with a height, a width and a depth.
- **Your own points:** give **Own points** a CSV file, and say whether more of them is better. They become one more
  measure, in every view.

On the dashboard, a visitor with no account can change the weights, the measure on each map, the landmark and both towers.
A new landmark or a new tower is measured in the visitor's own browser, which needs WebGPU for it. The neighborhood stays
the one that the lot is in, since a visitor cannot mark another.

What a tower takes from the windows around it, one by one, is the question of [example 44](44-views-a-tower-takes.md).

## How it differs from the paper

| In the paper | Here |
|---|---|
| People brush the axes to keep the places they want. There is no score | A brush does that too, and a score ranks the places by weights, as on [Autark's page of the paper](https://github.com/urban-toolkit/autark/tree/12fb678011d/usecases/src/urbane) |
| A click on the map picks the neighborhood and the landmark | A menu picks each by its name |
| A new building is a model made elsewhere | Blocks stacked on the lot |
| Jobs, people, prices, taxi trips, parks, flood zones and the quality of schools are measured too | They are not in this dataset. **Own points** adds one |
| A building's view is what it fills of the pictures taken from the landmark | The same decides what loses view. Beside it stands the share of the looks that show the building at all, as on Autark's page |

**What the method gets wrong:** one look straight up through a lens of 90 degrees is a cone, and not the whole sky. Six of
the city's 38 areas are parks, islands or the United Nations, where nobody could build, so the ranking leaves them out.

**How exact the numbers are:** a loss of view counts from a thousandth of a point on, which is 27 of the 2.7 million pixels
in the pictures from the landmark, and a loss of sky from 1 point on. On the data that Autark's page uses, these nodes give
that page's own numbers: the same counts in all 38 areas and the same ranking, but for 3 of its 8,988 restaurants, which
its database leaves out.
