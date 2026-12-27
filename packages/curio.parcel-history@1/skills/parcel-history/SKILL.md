---
name: parcel-history
description: >-
  Use this skill when a dataflow uses Parcel History (curio.parcel-history@1) and a task writes,
  wires, sets or fixes its Link Lots Across Years node, which finds the lots of a city that split,
  merged or took a new number from one year to the next, or reads, maps, charts or adds up what it
  returns, even if the user only asks what became of a lot, where a lot came from or how to follow
  the lots of a city of their own. It gives the table the node takes, its settings, the columns of
  its two tables and what each word in them means, how the next node, a map and a chart read them,
  what each of its messages asks for, and what its links do not prove.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Parcel History package, curio.parcel-history@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: link-lots
  curio-asks: parcel, parcels, lineage, lineages
---
## Parcel History and Link Lots Across Years

Its one node, `curio.parcel-history/link-lots`, takes the lots of a city, year by year, and links those of one block that cover the same ground from a year to the next. So it finds which lots split, which merged, and which only took a new number. It knows no city. A Python Computation node cannot call its function, `link_lots`: the step is always a Link Lots Across Years node.

### What it needs

One input: a GeoDataFrame with a row for each lot and year, its geometry the lot's shape in that year.

- Three of its columns are named by the widgets `number`, `year` and `block`, which start as `lot`, `year` and `block`. Set the widgets to the table's own names rather than rename its columns.
- The number tells a lot from every other lot of its year. Where numbers begin again in each block, a step before it joins the block and the number into one column.
- The year is a whole number. A lot is linked to the next year the table has, so releases can be years apart.
- The block is the same in every year. A lot is linked to lots of its own block alone, so a merger across a street that was closed is not found.
- The table has a coordinate system. The node measures in metres, in the UTM zone of the lots.
- A lot has one row for each year. Join the parts of one that comes in several rows with `dissolve` first.

### Its settings

| Widget | Default | What it sets |
|---|---|---|
| `least_share` | 25 | Two lots are linked when they share at least this percent of the smaller one. Higher finds fewer splits and mergers, and drops boundaries that only moved |
| `tolerance` | 1 | A lot whose outline moves by no more than this many centimetres keeps its shape. For a map that was redrawn or shifted between two years, raise it and lower `same_area` too: one of them alone changes little |
| `same_area` | 99.9 | and only when the two shapes share this percent of the larger one |

Keep the node's call as it is and change it through its widgets, with node.settings.write.

### What it returns

A dict of two tables. The next node reads one by its key: `[!! input_0:lots !!]` or `[!! input_0:links !!]`.

`lots` holds the rows it was given, and six more columns:

- `lot_year`: the row's own id, the year and the number, such as `2013/3002080101`. It is unique, so a selection tag can name rows by it;
- `shape_id`: the same in every year the lot keeps its shape;
- `came_from`: the number of the lot it came from;
- `lineage`: the id of the lots that links join to it, empty when they all have one number;
- `became`: what became of the ground by that year, one of `as it was`, `merged`, `split`, `new number` and `no lot before`;
- `lineage_became`: the same of the lineage over all the years: `as it was`, `merged or split`, `new number` or `no lot before`.

`links` holds a row for each link: `from` and `to`, two values of `lot_year`, their `block` and `lineage`, `overlap`, the ground they share in square metres, and `share`, that ground as a part of the smaller lot, 0 to 1. Most links are of a lot to itself a year later.

Which of the two words to use:

- to color a year, or to say what a lot is in it, use `became`;
- to compare one group of lots over the years, such as the homes built on the lots that merged or split, use `lineage_became`. With `became`, a lot changes group in the year it merges, so a total mixes what was built with what moved.

A lot of a later year reads `no lot before` when no lot of its block covered that ground the year before, or when that year's row has no shape. That is no error. In a city's data it is often a street that became a lot, a block that was given another number, or a year that a file leaves out.

### Reading it

Totals by what became of the lots, for each year:

```python
lots = [!! input_0:lots !!]

return lots.groupby(["year", "lineage_became"], as_index=False)["home_area"].sum()
```

The mergers and the splits of each year: a lot with several links into it merged that year, and one with several links out of it was split by the next.

```python
links = [!! input_0:links !!]

merged = links[links.duplicated("to", keep=False)].drop_duplicates("to")
years = merged["to"].str.split("/").str[0].rename("year")
return merged.groupby(years).size().reset_index(name="mergers")
```

The history of one lot is its lineage: the rows of `lots` that share its `lineage`, by year.

An Autark map colors the lots of one year by `became` as categories: `"getFnv": "became"` with `"colorMapDomain": ["as it was", "new number", "merged", "split"]` and four `colorMapCategoryColors`. A Vega-Lite chart gives the same words the same colors with a scale's `domain` and `range`. Give `no lot before` a color too when the table has such lots. Link the two by an interaction edge, both by `lot`, or by `lineage` so that one click lights every lot of it: `"selectFields": ["lineage"]` on the map and `"fields": ["lineage"]` in the chart's point selection. `lineage` is empty for a lot with no other number, and a click on one would light every such lot, so fill it first, in the node before the view: `lots["lineage"] = lots["lineage"].fillna(lots["lot"])`.

### What a link does not prove

- It says that two lots cover the same ground. It is no proof of a legal subdivision or merger.
- `new number` alone means that nothing was joined or cut. It is often a building that became a condominium.
- A boundary that moved by a quarter of the smaller lot or more counts as a merger and a split.
- Lots drawn over one another, such as the units of a condominium, are linked to one another and share a lineage. Each keeps its own word.
- The rule is that of Autark's Urban Chronicles, not of the paper of that name, which finds mergers by counting lots.

### Its messages

- *The lots have no column ...*: set `number`, `year` and `block` to the names the message lists.
- *Two rows of ... have the number ...*: join the parts of one lot, or put the block in the number, in a step before it.
- *The lots have no coordinate system*: set it where they are loaded, with `set_crs`.
- *... is empty in some rows*: drop or fill those rows in a step before it, and say how many there were.
- *Every lot is an area*: the table holds points or lines, such as the lots' centers.
