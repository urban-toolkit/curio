"""Lots followed from one year to the next: which split, which merged, and
which only took a new number.

The Link Lots Across Years node calls :func:`link_lots`. The rule is that of
Autark's Urban Chronicles (urban-toolkit/autark), which rebuilds the system of
Santos and others; ``SOURCE.json`` names its files and commit. Each step here
is one of its functions:

- ``register_geometry``: a lot keeps one shape for as long as it does not
  change (:func:`_shapes_kept`);
- ``queryParcelLinks``: two lots of one block and of consecutive years are
  linked when they share enough of the smaller one (:func:`_links`);
- ``parentLots``: the lot each one came from (:func:`_parents`);
- ``parcelLineages``: the lots that links join, when they have more than one
  number (:func:`_first_of_each_group`).

What differs from it:

- the shapes are measured in the metric system of wherever they lie, the UTM
  zone of their extent, where Autark measures in New York's own feet;
- the years are those of the table, and a lot is linked to the next one there,
  so releases can be two or five years apart;
- what became of each lot is said in words, in two columns;
- where a lot shares as much ground with two lots of the year before, it came
  from the one with its own number, where Autark takes the lower number.

A link says that two lots cover the same ground. It is no proof of a legal
split or merger, and a lot is linked to no lot of another block.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components

#: What node code calls.
__all__ = ["link_lots"]

#: What became of a lot, in the column ``became``.
AS_IT_WAS, NEW_NUMBER, MERGED, SPLIT = "as it was", "new number", "merged", "split"
#: The same of a lot of a later year with nothing before it.
NO_LOT_BEFORE = "no lot before"
#: The same of a whole lineage with a merger or a split, in ``lineage_became``.
MERGED_OR_SPLIT = "merged or split"


def link_lots(lots, number="lot", year="year", block="block", least_share=25, tolerance=1, same_area=99.9):
    """Follow each lot of a city from one year to the next: the lots of its
    block that cover the same ground, the one it came from, and whether it
    split, merged or only took a new number.

    *lots* is a GeoDataFrame with a row for each lot and year, and with the
    lot's shape in that year. *number*, *year* and *block* name its columns:
    the number that tells a lot from every other of its year, the year, as a
    whole number, and the block the lot is in.

    Two lots of consecutive years are linked when they share at least
    *least_share* percent of the smaller one. A lot's shape is the same as long
    as its outline moves by no more than *tolerance* centimetres, it keeps its
    holes, and the two share at least *same_area* percent of the larger one.

    It gives two tables. ``lots`` holds the rows it was given, each with

    - ``lot_year``: the row's own id, such as ``2013/3002080101``;
    - ``shape_id``: the id of its shape, the same in every year it keeps it;
    - ``came_from``: the number of the lot it came from. A lot keeps the one it
      got when it split or merged;
    - ``lineage``: the id of the lots that links join to it, when they have
      more than one number: the ``lot_year`` of the earliest;
    - ``became``: what became of the ground by that year: ``as it was`` in the
      first year of the table, ``merged`` from several lots, ``split`` off a
      larger one, or the same with a ``new number``. A number that comes after
      a merger or a split changes nothing. It is ``no lot before`` for a lot
      of a later year when no lot of its block was on its ground the year
      before, until it merges, splits or takes a new number;
    - ``lineage_became``: the same of the lineage as a whole: ``merged or
      split``, ``new number``, ``as it was`` or ``no lot before``.

    ``links`` holds a row for each link: the ids of its two rows, ``from`` and
    ``to``, their ``block`` and ``lineage``, the ground they share in square
    metres, ``overlap``, and its ``share`` of the smaller lot, 0 to 1.

    A lot that keeps its number and its shape takes no part in what happens to
    the lots drawn over it, such as the other units of a condominium. A row
    with no shape is linked to nothing, so its lot has no lot before it in the
    year after.
    """
    for name, value in (("least_share", least_share), ("same_area", same_area)):
        if not 0 < value <= 100:
            raise ValueError(f"{name} is a percentage above 0 and up to 100, and is {value}.")
    if tolerance < 0:
        raise ValueError(f"tolerance is a distance in centimetres, 0 or more, and is {tolerance}.")
    numbers, years, blocks = _columns(lots, number, year, block)
    # The place of each row's year among the years of the table.
    steps = np.unique(years, return_inverse=True)[1]
    # By year and then by number, as Autark sorts its keys: the first row of a
    # lineage names it, and a lot comes after the ones before it.
    order = np.lexsort((numbers, steps))
    numbers, years, blocks, steps = numbers[order], years[order], blocks[order], steps[order]
    shapes = _shapes_in_metres(lots)[order]

    begins = _shapes_kept(numbers, steps, shapes, tolerance / 100, same_area / 100)
    links = _links(shapes, begins, steps, blocks, least_share / 100)
    before, after = links["from"].to_numpy(), links["to"].to_numpy()
    first = _first_of_each_group(len(numbers), before, after)
    many = pd.Series(numbers).groupby(first).transform("nunique").to_numpy() > 1
    became = _became(numbers, begins, before, after, steps == 0)
    branched, renumbered = (pd.Series(np.isin(became, words)).groupby(first).transform("any").to_numpy()
                            for words in ([MERGED, SPLIT], [NEW_NUMBER]))

    ids = np.array([f"{a}/{b}" for a, b in zip(years, numbers)], dtype=object)
    lineage = np.where(many, ids[first], None)
    of_lineage = np.where(branched, MERGED_OR_SPLIT, np.where(renumbered, NEW_NUMBER, became))
    columns = {
        "lot_year": ids,
        "shape_id": np.array([None if row < 0 else f"{numbers[row]}-{years[row]}" for row in begins], dtype=object),
        "came_from": _parents(numbers, links),
        "lineage": lineage,
        "became": became,
        "lineage_became": of_lineage,
    }
    # Back in the order the rows came in.
    back = np.argsort(order)
    followed = lots.assign(**{name: values[back] for name, values in columns.items()})
    links = links.assign(**{"from": ids[before], "to": ids[after], "block": lots[block].iloc[order[after]].array, "lineage": lineage[after]})
    groups = pd.Series(of_lineage[many]).groupby(first[many]).first()
    print(f"Links between lots, over {len(np.unique(years))} years: {len(links):,}. Lineages of more than one number: {len(groups):,}, "
          f"{(groups == MERGED_OR_SPLIT).sum():,} of them with a merger or a split and {(groups == NEW_NUMBER).sum():,} with new numbers alone.")
    return {"lots": followed, "links": links[["from", "to", "block", "lineage", "overlap", "share"]]}


def _columns(lots, number, year, block):
    """The number, the year and the block of each row, or a message that says
    what to mend."""
    if not isinstance(lots, gpd.GeoDataFrame):
        raise TypeError(f"The lots come as one table with the shape of each lot, a GeoDataFrame, and not as {type(lots).__name__}.")
    absent = [name for name in (number, year, block) if name not in lots.columns]
    if absent:
        raise ValueError(f"The lots have no column {', '.join(map(repr, absent))}. Their columns are {', '.join(map(str, lots.columns))}: "
                         "name the ones with the number, the year and the block in the node's widgets.")
    if lots.crs is None:
        raise ValueError("The lots have no coordinate system, so nothing can be measured on the ground. Set it where they are loaded.")
    empty = [name for name in (number, year, block) if lots[name].isna().any()]
    if empty:
        raise ValueError(f"The column {', '.join(map(repr, empty))} is empty in some rows. Every lot needs a number, a year and a block.")
    years = pd.to_numeric(lots[year], errors="coerce")
    if pd.api.types.is_datetime64_any_dtype(lots[year]) or years.isna().any() or (years % 1 != 0).any():
        raise ValueError(f"The column {year!r} must hold whole years, such as 2013.")
    numbers, blocks, years = _text(lots[number]), _text(lots[block]), years.to_numpy().astype(int)
    twice = pd.DataFrame({"number": numbers, "year": years}).duplicated().to_numpy()
    if twice.any():
        raise ValueError(f"Two rows of {years[twice][0]} have the number {numbers[twice][0]}: a lot has one row for each year. Join its parts "
                         "where the lots are loaded, or put the block in the number where numbers begin again in each block.")
    return numbers, years, blocks


def _text(column):
    """A column's values as text, whole numbers without a fraction."""
    if pd.api.types.is_float_dtype(column) and (column % 1 == 0).all():
        column = column.astype("int64")
    return column.astype(str).to_numpy().astype(str)


def _shapes_in_metres(lots):
    """The lots' shapes in the UTM zone of their extent, each one whole and
    its points in one order; None for a lot with no shape."""
    shapes = np.array(lots.geometry.array, dtype=object)
    there = ~(shapely.is_missing(shapes) | shapely.is_empty(shapes))
    shapes[~there] = None
    if not there.any():
        return shapes
    if (shapely.get_dimensions(shapes[there]) != 2).any():
        raise ValueError("Every lot is an area, and some shapes here are points or lines.")
    shapes = np.array(lots.geometry.to_crs(lots.estimate_utm_crs()).array, dtype=object)
    # Of a collection, which mending or cutting an outline can leave, the areas are the lot.
    for row in np.flatnonzero(shapely.get_type_id(shapes) == shapely.GeometryType.GEOMETRYCOLLECTION):
        shapes[row] = shapely.union_all([part for part in shapely.get_parts(shapes[row]) if shapely.get_dimensions(part) == 2])
    broken = there & ~shapely.is_valid(shapes)
    shapes[broken] = shapely.make_valid(shapes[broken], method="structure", keep_collapsed=False)
    shapes[~(shapely.area(shapes) > 0)] = None
    return shapely.normalize(shapes)


def _shapes_kept(numbers, steps, shapes, tolerance, same_area):
    """Autark's ``register_geometry``: for each row, the one at which its lot
    began to have its shape, -1 for a row with none.

    A row is compared with the shape its lot has kept, not with last year's,
    so a shape that drifts by less than *tolerance* a year is a new one once it
    has drifted by more. A lot that is missing for a year begins a new shape.
    """
    begins = np.full(len(numbers), -1)
    previous = None
    for row in np.lexsort((steps, numbers)):
        shape = shapes[row]
        if shape is None:
            continue
        follows = previous is not None and numbers[previous] == numbers[row] and steps[previous] + 1 == steps[row]
        if follows and (shapely.equals_identical(shapes[previous], shape)
                        or _same_shape(shapes[begins[previous]], shape, tolerance, same_area)):
            begins[row] = begins[previous]
        else:
            begins[row] = row
        previous = row
    return begins


def _same_shape(old, new, tolerance, same_area):
    """Autark's ``reusable``: whether *new* is *old* but for *tolerance*."""
    if shapely.hausdorff_distance(old.boundary, new.boundary) > tolerance:
        return False
    if _holes(old) != _holes(new):
        return False
    if not shapely.equals_exact(old, new, tolerance):
        near_old, near_new = (shapely.buffer(shape.boundary, tolerance, quad_segs=12) for shape in (old, new))
        if not (shapely.covered_by(old.boundary, near_new) and shapely.covered_by(new.boundary, near_old)):
            return False
    return shapely.area(shapely.intersection(old, new)) >= same_area * max(old.area, new.area)


def _holes(shape):
    """How many holes each part of a shape has."""
    return sorted(len(part.interiors) for part in shapely.get_parts(shape))


def _links(shapes, begins, steps, blocks, least_share):
    """Autark's ``queryParcelLinks``: the rows of one year and of the next in
    one block whose shapes share *least_share* of the smaller one."""
    rows = pd.DataFrame({"row": np.arange(len(begins)), "shape": begins, "step": steps, "block": blocks})[begins >= 0]
    kept = np.unique(rows["shape"])
    old, new = shapely.STRtree(shapes[kept]).query(shapes[kept], predicate="intersects").reshape(2, -1)
    # The shapes that meet, the one in a year and the other in the next.
    links = pd.DataFrame({"old": kept[old], "new": kept[new]}).merge(rows, left_on="old", right_on="shape").merge(
        rows.assign(step=rows["step"] - 1), left_on=["new", "step", "block"], right_on=["shape", "step", "block"], suffixes=("", "_next"))
    pairs = links[["old", "new"]].drop_duplicates(ignore_index=True)
    one, other = shapes[pairs["old"]], shapes[pairs["new"]]
    smaller = np.minimum(shapely.area(one), shapely.area(other))
    # A shape that stays is linked by all of its ground.
    overlap = np.where(pairs["old"] == pairs["new"], smaller, shapely.area(shapely.intersection(one, other)))
    pairs = pairs.assign(overlap=overlap, share=overlap / smaller)[(overlap > 0) & (overlap >= least_share * smaller)]
    links = links.merge(pairs, on=["old", "new"])
    return links[["row", "row_next", "overlap", "share"]].rename(columns={"row": "from", "row_next": "to"}).sort_values(
        ["to", "from"], ignore_index=True)


def _first_of_each_group(count, before, after):
    """For each of *count* rows, the first row of those that links join to it."""
    joined = coo_array((np.ones(len(before)), (before, after)), shape=(count, count))
    group = connected_components(joined, directed=False)[1]
    return np.unique(group, return_index=True)[1][group]


def _parents(numbers, links):
    """Autark's ``parentLots``: the number of the lot each row came from.

    It is the lot it shares the most ground with the year before. Where two
    share as much, to a hundredth of a square metre, it is the one with its own
    number, or else with the lower one. A lot that keeps its number and is the
    only one to come from last year's keeps the parent that one had.
    """
    ranked = links.assign(overlap=links["overlap"].round(2), own=numbers[links["from"]] == numbers[links["to"]])
    strongest = ranked.sort_values(["overlap", "own"], ascending=False, kind="stable").drop_duplicates("to").sort_values("to")
    children = np.bincount(strongest["from"], minlength=len(numbers))
    parents = np.full(len(numbers), None, dtype=object)
    for origin, row in zip(strongest["from"], strongest["to"]):
        goes_on = numbers[origin] == numbers[row] and children[origin] == 1
        parents[row] = (goes_on and parents[origin]) or numbers[origin]
    return parents


def _became(numbers, begins, before, after, at_first):
    """What became of each row's ground by its year, by the links from the
    rows *before* to the rows *after*, and with the rows *at_first* as they
    were. A row that goes on with its number and its shape is linked, for
    this, to nothing else."""
    goes_on = (numbers[before] == numbers[after]) & (begins[before] == begins[after])
    counts = goes_on | ~(np.isin(before, before[goes_on]) | np.isin(after, after[goes_on]))
    before, after = before[counts], after[counts]
    several_before = np.bincount(after, minlength=len(numbers)) > 1
    several_after = np.bincount(before, minlength=len(numbers)) > 1
    origin = np.full(len(numbers), -1)
    origin[after] = before
    became = np.where(at_first, AS_IT_WAS, NO_LOT_BEFORE).astype(object)
    # Every row comes after the rows before it.
    for row in np.flatnonzero(origin >= 0):
        earlier = became[origin[row]]
        if several_before[row]:
            became[row] = MERGED
        elif several_after[origin[row]]:
            became[row] = SPLIT
        elif numbers[origin[row]] != numbers[row] and earlier not in (MERGED, SPLIT):
            became[row] = NEW_NUMBER
        else:
            became[row] = earlier
    return became
