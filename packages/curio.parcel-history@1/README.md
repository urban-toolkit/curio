# `curio.parcel-history@1`: Parcel History

Which lots of a city split, which merged, and which only took a new number?
A city publishes its lots as they are each year, and says nothing of what a lot
was before. This package finds it out from their shapes: it links the lots that
cover the same ground from one year to the next.

It has one node, **Link Lots Across Years**, `curio.parcel-history/link-lots`.
It works on the lots of any city.

Paper: Claudio Santos, Maryam Hosseini, João Rulff, Fabio Miranda, Luc Wilson, Claudio Silva, Nivan Ferreira, Marcos Lage. [Visual Analytics for Profiling Land Use Changes](https://doi.org/10.1109/SIBGRAPI59091.2023.10347138). SIBGRAPI, 2023. A longer version came out first: [A Visual Analytics System for Profiling Urban Land Use Evolution](https://doi.org/10.48550/arXiv.2112.06122). arXiv, 2021.

The paper calls the genealogy of the lots "a challenging task" and leaves it
open. The rule here is that of Autark's Urban Chronicles, which rebuilds the
paper's system. [`sources/SOURCE.json`](sources/SOURCE.json) names its files
and commit, and what is different here.

## What the node takes

One table with a row for each lot and year, and with the lot's shape in that
year. Its widgets name the columns and set the rule:

| Widget | Default | What it sets |
|---|---|---|
| **Number** (`number`) | `lot` | The column with the lot's number, which tells it from every other lot of its year. Where numbers begin again in each block, join the block and the number into one column first |
| **Year** (`year`) | `year` | The column with the year, a whole number. A lot is linked to the next year the table has, so releases can be several years apart |
| **Block** (`block`) | `block` | The column with the block. A lot is only linked to lots of its own block |
| **Least share of the smaller lot** (`least_share`) | 25% | Two lots of consecutive years are linked when they share at least this much of the smaller one |
| **Outline moves by at most** (`tolerance`) | 1 cm | A lot whose outline moves by no more than this keeps its shape |
| **Area the same shape keeps** (`same_area`) | 99.9% | and so does it only if the two share this much of the larger one |

Distances and areas are measured in the UTM zone of wherever the lots are.

## What it returns

Two tables, each under its name.

**`lots`**, the rows it was given, each with six more columns:

| Column | What it holds |
|---|---|
| `lot_year` | The row's own id: the year and the number, such as `2013/3002080101` |
| `shape_id` | The id of its shape, the same in every year the lot keeps it |
| `came_from` | The number of the lot it came from. A lot keeps the one it got when it split or merged |
| `lineage` | The id of the lots that links join to it, when they have more than one number: the `lot_year` of the earliest |
| `became` | What became of it by that year: `as it was` in the first year of the table, `merged` from several lots, `split` off a larger one, or the same with a `new number`. A lot of a later year whose block had no lot on that ground the year before reads `no lot before` |
| `lineage_became` | The same of the whole lineage: `merged or split`, `new number`, `as it was` or `no lot before` |

**`links`**, a row for each link: `from` and `to`, the ids of its two rows,
their `block` and `lineage`, the ground they share in square metres
(`overlap`), and its `share` of the smaller lot, from 0 to 1.

Read one in the next node as `[!! input_0:lots !!]` or `[!! input_0:links !!]`.

## What it does not say

- A link says that two lots cover the same ground. It is no proof of a legal
  split or merger.
- A merger across a street that was closed is not found, since lots link inside
  their own block.
- A boundary that moves by a quarter of a lot counts as a split and a merger.
- A new number alone is often a building that became a condominium.
- `no lot before` can be a street that became a lot. It can also be a block that
  was given another number, a release that leaves the lot out, or one that has
  no shape for it.
- Lots drawn over one another, such as the units of a condominium, are linked to
  one another, and share a lineage. Each keeps its own word.

## Functions

The node's code holds its settings and one call:

| Function | Module | What it does |
|---|---|---|
| `link_lots(lots, number="lot", year="year", block="block", least_share=25, tolerance=1, same_area=99.9)` | `parcel_history` | Follows each lot from one year to the next and gives the two tables above |

A Python Computation node cannot call it: use a Link Lots Across Years node.

## Size

The 61,974 rows of two neighborhoods of Brooklyn over 15 years, 4,411 lots, take
about 3 seconds and 300 MB. [Example 52](../../docs/examples/52-downtown-brooklyn-lots.md)
runs it on them.
