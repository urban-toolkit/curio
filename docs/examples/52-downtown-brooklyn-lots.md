# Example: Which lots split or merged, and what was built on them?

From 2011 to 2025, Downtown Brooklyn, with Brooklyn Heights and Cobble Hill beside it, gained 1.5 million
square metres of homes. More than half of them, 56%, stand on lots that merged or split. In 2011 those were
7% of the lots. The city's records do not say so: each year they list the lots as they are, with no word on
what a lot was before. This dataflow finds it out from the lots' shapes, with **Link Lots Across Years**, the
node of the [Parcel History](../../packages/curio.parcel-history@1/README.md) package. Then it shows where it
happened, block by block and lot by lot, and what was built there.

It is a port of Urban Chronicles, a system for looking at how land use changes, which Autark rebuilt.

Paper: Claudio Santos, Maryam Hosseini, João Rulff, Fabio Miranda, Luc Wilson, Claudio Silva, Nivan Ferreira, Marcos Lage. [Visual Analytics for Profiling Land Use Changes](https://doi.org/10.1109/SIBGRAPI59091.2023.10347138). SIBGRAPI, 2023. A longer version came out first: [A Visual Analytics System for Profiling Urban Land Use Evolution](https://doi.org/10.48550/arXiv.2112.06122). arXiv, 2021.

The paper calls the genealogy of the lots "a challenging task" and leaves it open. The rule that links them
here is that of Autark's version ([urban-toolkit/autark](https://github.com/urban-toolkit/autark/tree/12fb678011d/usecases/src/chronicles)).

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack. The charts draw without it.

Both datasets come with Curio. The maps ask OpenStreetMap for the streets under them. The slowest node, **Linked
lots**, takes about 3 seconds.

## Pipeline overview

```mermaid
flowchart LR
  subgraph Loading
    L[yearly-lots · Data Loading<br/>the lots, year by year]
    H[yearly-neighborhoods · Data Loading<br/>the city's neighborhoods, year by year]
  end
  S[study-settings · Python<br/>the measure, and the years to compare]
  L --> K[linked-lots · Link Lots Across Years<br/>which split, merged or took a new number]
  K --> B[block-lineages · Python<br/>the lots of one block and their links]
  B --> G[lineage-chart · Vega-Lite<br/>its lots, year by year]
  B --> P[shapes-by-period · Python<br/>the shapes of one lineage]
  P --> Q[shapes-over-time · Vega-Lite<br/>the shapes, period by period]
  K --> A[floor-area · Python<br/>floors, by what became of the lot]
  A --> W[homes-and-offices · Vega-Lite<br/>what was built, and on which lots]
  K --> O[lots-to-plot · Python<br/>one value and two values of each lot]
  O --> V[one-value · Vega-Lite<br/>bars of lots, to filter by]
  O --> T[two-values · Vega-Lite<br/>a dot for each lot]
  K --> F[filter-lots · Python<br/>marks the lots that pass]
  O --> F
  F --> X[blocks-in-view · Python<br/>the measure of each block]
  X --> Y[block-map · autk-grammar]
  X --> I[block-history · Vega-Lite]
  F --> Z[lots-in-view · Python<br/>the measure of each lot]
  B --> Z
  Z --> M[lot-map · autk-grammar]
  Z --> J[lot-history · Vega-Lite]
  H --> N[neighborhoods-in-view · Python<br/>the measure of each neighborhood]
  N --> R[neighborhood-map · autk-grammar]
  N --> U[neighborhood-history · Vega-Lite]
  S --> O
  S --> X
  S --> Z
  S --> N
  I -.->|a click on a block| B
  G -.->|a click on a lineage| P
  V -.->|a click on bars| F
```

A dotted edge is a click that a node reads through a selection tag: it takes effect at that node's next run.
Interaction edges, which the drawing leaves out, light the same places in two views at once. They join each
map to its chart, the lot map to **Lineages**, **One value** and **Two values**, and **Lineages** to **Lot
history**.

## Data

| Dataset | What it holds |
|---|---|
| `data.nyc.downtown-brooklyn-lots` | 61,974 rows: the 4,411 tax lots of two neighborhoods in each year they existed, with their shapes, from the city's MapPLUTO |
| `data.nyc.neighborhood-land-use` | 2,925 rows: the totals of all the lots of each of the city's 195 neighborhoods, year by year, with its outline |

[`scripts/build_brooklyn_lots_datasets.py`](../../scripts/build_brooklyn_lots_datasets.py) makes both from the files
of Autark's version, one release of MapPLUTO a year. It turns the city's codes into words, its square feet into square
metres, and names the columns in general terms, so that everything after the two loading nodes works on any
city.

## Step 1: Load the lots (`yearly-lots`, `yearly-neighborhoods`)

The two Data Loading nodes are the only ones that know New York. **Lots** loads a row for each lot and year:

| Column | What it holds |
|---|---|
| `lot`, `year`, `block`, `area` | The lot's number, the year, and the block and the neighborhood it is in |
| `use` | One of nine: homes, homes and shops, offices and shops, industry, transport, public, open space, parking, vacant |
| `building_kind`, `special_area` | The kind of its main building and its special planning area, in words |
| `land_area`, `office_area`, `home_area` | The lot, and the floors of offices and of homes, in square metres |
| `buildings` | How many buildings stand on it |
| `land_value`, `total_value`, `currency` | Its assessed values, in the money of that year |
| `geometry` | Its shape in that year |

**Neighborhoods** loads the totals of the same measures, and says which neighborhoods the map colors:

```python
# The neighborhoods of a city, a row for each one and year, with the totals of its lots. Drop another city's table here.
data = curio_load_data([!! data !!])

# A neighborhood goes by its name, and a year is a whole number.
data = data.astype({"area": str, "year": int})

# The part of the city that the map colors. The others are drawn in gray.
data["in_study"] = data["group"] == "Brooklyn"
return data
```

Write another borough there to look at its neighborhoods.

## Step 2: Link the lots across the years (`linked-lots`)

**Linked lots** looks at each block, a year and the next. Two lots are linked when they share at least 25% of the
smaller one. Lots joined by links, directly or through others, are one **lineage**.

```python
"""Link Lots Across Years.

Input: a table with a row for each lot and year, and the lot's shape in that
year. The widgets name its columns for the number, the year and the block, and
set how much two lots must share to be linked and how far an outline may move
and still be the same. Returns `lots`, the same rows with what became of each
one, and `links`, a row for each link between two years.
"""

from parcel_history import link_lots

return link_lots(
    input_0,
    number=[!! number !!], year=[!! year !!], block=[!! block !!],
    least_share=float([!! least_share !!]),
    tolerance=float([!! tolerance !!]),
    same_area=float([!! same_area !!]),
)
```

It finds 57,975 links. Most join a lot to itself a year later. The others make 212 lineages, in 115 of the 233
blocks: 108 with a merger or a split, and 104 in which a lot only took a new number, often because its building
became a condominium. Each row gets a word for what became of the lot by that year:

| Word | Color | Lots in 2025 |
|---|---|---|
| `as it was` | gray | 3,785 |
| `new number` | green | 104 |
| `merged`, from several lots | blue | 88 |
| `split`, off a larger lot | orange | 93 |
| `no lot before`, such as a street that became a lot | brown | 0 |

The package's [README](../../packages/curio.parcel-history@1/README.md) says what the node returns, column by column.

## Step 3: Follow the lots of one block (`block-lineages`, `lineage-chart`, `shapes-by-period`, `shapes-over-time`)

**Lineages of a block** opens on the block with the most mergers and splits, block 174. **Lineages** draws a row for
each of its lots and a dot for each year, with a line from each dot to what the lot became:

- until 2019, six lots stand side by side: a school, stores, three lots of offices and a loft;
- in 2020 the five beside the school become two larger lots and two slivers, all vacant;
- in 2022 the two larger lots take the numbers of condominiums, and one of them has 28,488 m² of homes;
- in 2024 the slivers join the school's lot, and in 2025 that lot is a condominium too, with 40,549 m² of homes.

**Shapes over time** shows the same lots on the ground, period by period and all at one scale. A period lasts for as
long as no lot changes.

To follow another block:

1. In **Block history**, click a cell of its row. The block lights up on the **Block map**.
2. Run **Lineages**, then **Lot history**. **Lineages of a block** reads the click through its selection tag,
   `[!! selection block !!]`.
3. Click a dot in **Lineages**. Its whole lineage lights up there, on the **Lot map**, and in **Lot history** for the
   lots that it lists.
4. Run **Shapes over time** to see the shapes of that lineage.

With nothing clicked, the widget of **Lineages of a block** picks the block by its rank: 1 has the most mergers and
splits, 2 the next.

## Step 4: See what was built, and where (`floor-area`, `homes-and-offices`, `lot-map`)

**Where homes and offices went** adds up the floors of homes and of offices in each year, by what became of the lots:
those that merged or split at some time, those that only took a new number, and the others. Here is what it says of
the homes, in both neighborhoods together:

| Lots | Homes in 2011 (m²) | Homes in 2025 (m²) | Share of what was added |
|---|---|---|---|
| Merged or split at some time | 138,000 | 984,000 | 56% |
| Only a new number | 76,000 | 498,000 | 28% |
| As they were | 2,710,000 | 2,955,000 | 16% |

In Brooklyn Heights and Cobble Hill the first share is 72%, of far fewer homes. Offices hardly moved: on the lots that
merged or split they went from 106,000 to 100,000 m².

Two losses in these numbers are the records', not the neighborhoods':

- The release of 2020 shows no homes on buildings whose lots were about to take a new number, and the next one shows
  them again.
- From 2015 to 2017 the city's files give less floor area to the same old houses. On 1,141 lots that nothing happened
  to, with the same buildings, 94,000 m² of homes go away, a quarter of the house in the middle case. With that given
  back, the first share is 53%, not 56%. Homes shrink in 41 of Brooklyn's 51 neighborhoods over those two years, which
  is the red that begins there in **Neighborhood history**.

The **Lot map** has two maps of all the lots in 2025: what became of each one on the left, and the measure of Step 5
on the right. The legend of such a map counts in shares of a limit, and names the chart that says what is measured, in
which unit, over which years, and how much the limit is.

## Step 5: Look at other measures and other years (`study-settings`)

**Study settings** chooses what the three maps and the three matrices show: neighborhoods, blocks, and the lots of the
block of Step 3. It opens on the floor area of homes and its change since the first year.

| Widget | What it sets |
|---|---|
| **Measure** | Floor area of homes or offices, land, buildings, lots, or assessed values |
| **Of a neighborhood or a block** | The sum over its lots, or the mean of a lot |
| **Maps and matrices show its** | Change, or value. The lines under each matrix show the other one |
| **Change since** | The first year, the year before, some years before, or one year for all. **Years back** says how many, for the last two |
| **Year of the maps, back from the last** | 0 is the last year, 1 the one before |
| **Order of the rows**, **Rows** | What a matrix lists, those that changed the most first |

Blue is a gain and red a loss. The colors run to the percentile 98 of all the changes, so that one large tower does not
wash out the rest, and the line under each title says how much that is. Gray is a place with no value. A lot that
got its number after the first year has no change since then: look at its value instead, or at its lineage.

Click a row of a matrix to draw its line below, and hold Shift to add another.

**Lots in view** has a check box of its own, which shows how old each lot's number is.

## Step 6: Keep some lots only (`lots-to-plot`, `one-value`, `two-values`, `filter-lots`)

**One value** counts the lots of 2025 by use, and **Two values** places them by their land and their floors of homes.
The widgets of **Lots to plot** choose other values. A click on a bar, or a box drawn over some dots, lights those
lots on the **Lot map** at once.

**Filter lots** then keeps some of them in the totals:

- the uses that are checked;
- the bars clicked in **One value**, with Shift for more;
- a filter you write, such as `home_area > 0 and not became == 'split'`, on any column of the lots.

Its last widget asks for lots that pass all of these, or any. Run **Block map** to see the blocks again.

Each year is filtered by itself, as in the paper. So to see lots turn into parks, check **open space** alone, set
**Measure** to **lots**, and have the maps and matrices show its **value**: a block is gray until the year one of its
lots became a park. 10 blocks had no park in 2011 and have one in 2025. Block 245, with its piers in the East River, has
none until 2022, one in 2023 and three from 2024 on. The city's files had them as vacant land and transport before. A block
keeps its outline, and the lots left out are gray.

## Dashboard

The **Lot map** and **Where homes and offices went** are pinned to the dataflow's dashboard, and under them the three
charts of one block: **Lineages**, **Shapes over time** and **Lot history**. A visitor sees them as they were last run.
A click on a dot of **Lineages** lights its lineage on the **Lot map** and in **Lot history**.

## Put in another city

Only the two loading nodes change:

1. Drop your own table on **Lots**, with a row for each lot and year, and give its columns the names of Step 1 there,
   as in `data = data.rename(columns={"parcela": "lot", "ano": "year", "quadra": "block"})`. Every row needs its lot, its
   year and its block, and a lot with no shape is linked to none. The other columns can be empty. The years need not
   follow one another: a lot is linked to the next year the table has, and **some years before** gives a change to each
   year that has another so many years before it.
2. In the same way, give **Neighborhoods** the yearly totals of your areas, with the columns `area`, `group`, `year` and
   `lots`, the measures, `currency` and `geometry`, and choose there which groups the map colors.

Every other node keeps its code and its settings.

## What the links do not say

- A link says that two lots cover the same ground. It is no proof of a legal split or merger.
- About half of the lineages, 104 of 212, are only new numbers.
- Lots are linked inside their own block, so a merger across a closed street is not found.
- A boundary that moves by a quarter of the smaller lot counts as a merger and a split.
- Assessed values are in the dollars of each year.
- The city's files give no land in 206 of the lots' rows. A block's value of a square metre leaves those lots out. A
  neighborhood's counts their value, which makes it up to 4.7% too high, in 2018.

These are findings of this port, but for the first, which is Autark's own note.

## How it differs from the paper and from Autark's version

| Here | In the paper | In Autark's version |
|---|---|---|
| Lots are linked by the ground they share | Mergers show as fewer lots in a block | The same rule |
| A filter changes the totals, each year by itself | The same | A filter hides places and keeps their totals |
| The value of a square metre is the sum of the values over the sum of the land | Each lot's ratio, added up | No such measure |
| Two neighborhoods of Brooklyn, side by side, 2011 to 2025 | Manhattan and Brooklyn, 2002 to 2017 | The five boroughs, one place at a time |
| A click, then a run | The click moves the page | The click moves the page |

The port gives the same links, lineages and yearly totals of blocks as Autark's version on these lots, and the same
shapes for every lineage but one. The city gave the number of that one's first lot to another lot years later. Autark
opens a history by the lot's number, so it shows both, while a click here follows the lineage that is clicked. It also
draws the first year as a period of its own, and gives a block 0 where the city gives the land of none of its lots. Here
the first period lasts until something changes, and such a block has no value.
[Issue #1891](https://github.com/urban-toolkit/curio/issues/1891) maps each step and view of the original to a node here,
and says what was left out.
