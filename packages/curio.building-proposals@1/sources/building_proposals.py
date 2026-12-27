"""Building Proposals' one operation, which its Stack Blocks node calls: a
design of one to six blocks on each outline a column marks (``stack_blocks``).

The design is the one ``buildMassingFeature`` makes in Autark's use cases
(``usecases/src/shared/building-massing.ts`` of urban-toolkit/autark, at commit
12fb678011d), whose pages of Urbane and Shadow Accrual Maps share it: blocks of
1 to 500 m, none wider or deeper than the one below it, and, for sizes in
percent, the same shapes. What differs from it:

- It takes the whole layer, a row for each part of a building, and gives it
  back. The original takes one building and leaves its other columns out. Here
  a block's row keeps them, but for those of a roof (``roof:shape`` and the
  like), which a map would draw on top of every block.
- The parts of a building on the ground are joined to one outline, so its
  first block is one row. The original keeps each part when that block is as
  wide and as deep as the outline.
- Sizes may be meters along the outline's own sides.
- A first block may keep the outline's own height.
- It gives the design's floor area, or the heights that make one.
- A block a map could not draw, once it rounds the block's corners to a
  centimeter, comes with its corners rounded and without what is thinner.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer

#: What node code calls.
__all__ = ["stack_blocks"]

#: The most blocks of a design, and the least and the most height of a block, in meters.
MOST_BLOCKS = 6
LOWEST, HIGHEST = 1, 500
#: What widths and depths may be in, each with the least and the most it takes.
SIZES = {"percent": (10, 100), "meters": (1, float("inf"))}
#: The words for each of the two sizes: what a block is, and what the one above it may not be.
WORDS = {"width": ("wide", "wider"), "depth": ("deep", "deeper")}
#: The columns a block's row gains: its place in its design, from 1 on the ground, and the
#: design's total height, in meters, and floor area, in square meters.
BLOCK, TOTAL_HEIGHT, FLOOR_AREA = "design_block", "design_height", "design_floor_area"
#: The columns that say a part's base in levels. A map reads them where the base in meters is 0 or
#: missing, so a part they raise does not stand on the ground, and its row is no block's.
BASE_LEVELS = ("min_level", "building:min_level")
#: What the names of a roof's columns start with. A map draws that roof above a part's height.
ROOF = "roof:"
#: The texts that mark no outline, in any case.
NO_MARK = ("", "0", "false", "no", "off")
#: The kinds of shape that are areas.
AREAS = ("Polygon", "MultiPolygon")
#: The most designs a run tells of, a line each.
MOST_TOLD = 10


def stack_blocks(
    layer, heights, widths=(), depths=(), *, sizes="percent", floor_height=3.4, floor_area=0,
    mark_column="design", id_column="building_id", height_column="height", base_column="min_height",
):
    """The layer of buildings with a design of one to six blocks in place of
    each outline *mark_column* marks: a row for each block, with its own base
    and top, and every other row as it came.

    *layer* is a GeoDataFrame in any coordinate system, a row for each part of
    a building, and the result is in the same one. A cell marks its row when it
    is true, a number but 0, or a text but 0, false, no or off. The marked rows
    of one *id_column* value are one building. Those that stand on the ground,
    with no base above it in *base_column* or in levels (``min_level``,
    ``building:min_level``), are its outline, and the blocks replace them all,
    in the place of the first on the ground, whose other columns each block's
    row keeps, but for those of its roof (``roof:``): a block is flat.

    *heights* holds the height of each block in meters, from the ground up,
    each from 1 to 500. A first height of 0 keeps the outline's own, from
    *height_column*. *widths* and *depths* hold the size of each block, none
    above the one before it. A shorter list goes on with its last size, and an
    empty one leaves the blocks as wide, or as deep, as the outline. With
    *sizes* ``percent``, each is from 10 to 100 percent of the outline's box
    along the layer's axes, the width along x. With ``meters``, each is 1 or
    more along the sides of the smallest box around the outline, the width
    along the side nearest to the x axis. A block stands in the middle of that
    box, cut to the outline, so a courtyard stays open.

    Each block's row also says its place in the design, from 1 on the ground
    (``design_block``), and the design's total height (``design_height``) and
    floor area (``design_floor_area``): the area of each block times its height
    over *floor_height*, a part of a floor counted as a part. With a
    *floor_area* above 0, the heights given are stretched by one factor, for
    each outline, until its design holds that many square meters. Meters are
    those of the UTM zone the layer lies in. It prints a line for each design.
    """
    layer = _layer(layer)
    heights = _heights(heights)
    widths = _sizes("width", widths, len(heights), sizes)
    depths = _sizes("depth", depths, len(heights), sizes)
    if not floor_height > 0:
        raise ValueError(f"A floor is {floor_height:g} m high. Give it a height above 0 m, such as 3.4.")
    if floor_area and heights == [0]:
        raise ValueError(
            "The one block keeps the outline's own height, so none can follow from a floor area. "
            "Give block 1 a height, or a second block above it."
        )
    to_mark = "to 1 on each outline to build on"
    marks = _column(
        layer, mark_column, "which marks the outlines to build on",
        f"In a Map Editor above this node, add the property {mark_column} and set it {to_mark}",
    )
    marked = np.array([_is_mark(value) for value in marks], dtype=bool)
    if not marked.any():
        raise ValueError(
            f"No outline is marked in the column {mark_column}. In a Map Editor above this node, set {mark_column} {to_mark}."
        )
    ids = _column(layer, id_column, "the id of each building", "Add it in the node above")
    if ids[marked].isna().any():
        raise ValueError(
            f"A marked outline has no {id_column}, the id its blocks carry. Give it one in the node above, or name another "
            "column in this node's settings."
        )

    to_meters = Transformer.from_crs(layer.crs, layer.estimate_utm_crs(), always_xy=True)
    buildings = {}
    for place in np.flatnonzero(marked):
        buildings.setdefault(ids.iat[place], []).append(place)
    shapes, cells = {}, {}
    for told, (building, places) in enumerate(buildings.items()):
        name = f"{id_column} {int(building) if isinstance(building, float) and building.is_integer() else building}"
        ground, outline = _outline(layer, places, base_column, name)
        blocks = _blocks(outline, widths, depths, sizes, to_meters, layer.crs.is_geographic)
        for number, block in enumerate(blocks, start=1):
            if block.is_empty:
                raise ValueError(
                    f"Block {number} has nothing to stand on: at its width and depth it lies outside the outline of "
                    f"{name}, such as in its courtyard. Make it wider or deeper."
                )
        # What a meter of each block's height holds of floor, in square meters.
        floors = shapely.area(shapely.transform(blocks, to_meters.transform, interleaved=False)) / floor_height
        own = None if heights[0] else _own_height(layer, ground, height_column, name)
        tall = _stretched(heights, own, floors, floor_area, name)
        tops = np.cumsum(tall)
        held = float((tall * floors).sum())
        shapes[ground[0]] = blocks
        cells[ground[0]] = {
            height_column: tops,
            base_column: np.concatenate([[0], tops[:-1]]),
            BLOCK: np.arange(1, len(tall) + 1),
            TOTAL_HEIGHT: np.full(len(tall), tops[-1]),
            FLOOR_AREA: np.full(len(tall), held),
        }
        if told < MOST_TOLD:
            print(f"{name}: {_count(len(tall), 'block')}, {round(tops[-1], 2):g} m tall, "
                  f"{held:,.0f} square meters of floor.")
    if len(buildings) > MOST_TOLD:
        print(f"And {_count(len(buildings) - MOST_TOLD, 'more design')}.")
    return _with_blocks(layer, marked, shapes, cells)


# ---------------------------------------------------------------------------
# What it is given
# ---------------------------------------------------------------------------

def _layer(value):
    """*value* when it is one layer with a coordinate system; else a message that says what to do."""
    several = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else ()
    if any(isinstance(item, gpd.GeoDataFrame) or (isinstance(item, dict) and "geojson" in item) for item in several):
        told = (item if isinstance(item, dict) else getattr(item, "__dict__", {}).get("metadata") or {} for item in several)
        names = value if isinstance(value, dict) else [item.get("name") for item in told]
        names = [str(name) for name in names if name] or ["<layer>"]
        raise ValueError(
            f"The input holds several layers: {', '.join(names)}. Stack Blocks takes the one with the buildings: in the "
            f"node's code, write its chip, such as [!! input_0:{names[0]} !!], in place of input_0."
        )
    if not isinstance(value, gpd.GeoDataFrame) or not isinstance(getattr(value, "geometry", None), gpd.GeoSeries):
        raise ValueError(
            "The input is no layer. Connect a node that gives the buildings as a GeoDataFrame, such as a Map Editor."
        )
    if value.crs is None:
        raise ValueError(
            "The layer names no coordinate system, so nothing says how long a meter is in it. Set it in the node that "
            "makes the layer, for example with set_crs(4326) for longitude and latitude."
        )
    return value


def _column(layer, name, what, how):
    """The column *name* of *layer*, *what* it holds; else a message that says *how* to add it and names those there are."""
    if name not in layer.columns:
        there = ", ".join(str(column) for column in layer.columns if column != layer.geometry.name)
        raise ValueError(
            f"The layer has no column {name}, {what}. {how}, or name another column in this node's settings. "
            f"The layer's columns: {there or 'none'}."
        )
    return layer[name]


def _is_mark(value):
    """Whether a cell of the mark's column marks its row."""
    if isinstance(value, str):
        return value.strip().lower() not in NO_MARK
    return pd.notna(value) is not False and bool(value)


def _heights(given):
    """The height of each block, checked: the first may be 0, for the outline's own."""
    heights = [float(height or 0) for height in given]
    if not heights:
        raise ValueError("There is no block to stack. Give a height for each, from the ground up, such as [40, 25].")
    if len(heights) > MOST_BLOCKS:
        raise ValueError(
            f"A design has at most {MOST_BLOCKS} blocks, and there are {len(heights)} heights. "
            f"Take {len(heights) - MOST_BLOCKS} out."
        )
    for number, height in enumerate(heights, start=1):
        if not LOWEST <= height <= HIGHEST and (height or number > 1):
            only = "" if height else " Only block 1 can take 0, which keeps the outline's own height."
            raise ValueError(f"Block {number} is {height:g} m high. Give it a height from {LOWEST} to {HIGHEST} m.{only}")
    return heights


def _sizes(kind, given, count, unit):
    """The *kind* of size, width or depth, of each of *count* blocks, in
    *unit*, checked: none above the one before it."""
    if unit not in SIZES:
        raise ValueError(f"Widths and depths are in {' or in '.join(SIZES)}, and not in {unit}.")
    least, most = SIZES[unit]
    wide, wider = WORDS[kind]
    sizes = [float(size) for size in given]
    if len(sizes) > count:
        raise ValueError(
            f"There are {len(sizes)} {kind}s for {_count(count, 'height')}. "
            f"Take {len(sizes) - count} out, or give each block a height."
        )
    sizes += [sizes[-1] if sizes else most] * (count - len(sizes))
    for number, size in enumerate(sizes, start=1):
        if not least <= size <= most:
            allowed = f"from {least} to {most} percent" if unit == "percent" else f"of {least} m or more"
            raise ValueError(f"Block {number} is {size:g} {unit} {wide}. Give it a {kind} {allowed}.")
        if number > 1 and size > sizes[number - 2]:
            raise ValueError(
                f"Block {number} is {wider} than the block below it, {size:g} against {sizes[number - 2]:g} {unit}. "
                f"Make it {sizes[number - 2]:g} or less, or block {number - 1} {wider}."
            )
    return sizes


# ---------------------------------------------------------------------------
# The shapes
# ---------------------------------------------------------------------------

def _outline(layer, places, base_column, name):
    """The outline of a building whose marked rows are at *places*: the places
    of those that stand on the ground, and their areas as one shape."""
    bases = [column for column in (base_column, *BASE_LEVELS) if column in layer.columns]
    ground, areas = [], []
    for place in places:
        shape = layer.geometry.iat[place]
        if shape is None or any(pd.to_numeric(layer[column].iat[place], errors="coerce") > 0 for column in bases):
            continue
        shape = _areas(shape if shape.is_valid else shapely.make_valid(shape))
        if shape.area > 0:
            ground.append(place)
            areas.append(shape)
    if not ground:
        raise ValueError(
            f"{name} is marked, and no area of it stands on the ground, so there is nothing to build on. Mark its parts "
            f"whose {base_column} is 0 too, or draw its outline as an area in the node above."
        )
    return ground, areas[0] if len(areas) == 1 else shapely.union_all(areas)


def _areas(shape):
    """*shape* without the lines and points a cut can leave beside its areas."""
    if shape.geom_type in AREAS:
        return shape
    return shapely.union_all([part for part in shapely.get_parts(shape) if part.geom_type in AREAS])


def _blocks(outline, widths, depths, sizes, to_meters, in_degrees):
    """The shape of each block: *outline* cut to the middle of its box, as wide
    and as deep as the block. Each lies in the one before it, whose box holds
    its own. The box of a size in meters is made in meters, and only its
    corners come back into the layer, so the outline's own stay as they are."""
    if sizes == "percent":
        left, bottom, right, top = outline.bounds
        corners = np.array([(left, bottom), (right, bottom), (right, top), (left, top)])
    else:
        corners = _own_box(shapely.transform(outline, to_meters.transform, interleaved=False))
    across, along = corners[1] - corners[0], corners[3] - corners[0]
    whole = (100, 100) if sizes == "percent" else (np.hypot(*across), np.hypot(*along))
    blocks = []
    for size in zip(widths, depths):
        # Half of each side, as a share of the box's. A block as wide as the
        # outline, to a hundred thousandth, reaches past it: nothing is cut there.
        half = [part / side / 2 if part < side * (1 - 1e-5) else 0.51 for part, side in zip(size, whole)]
        block = outline
        if min(half) < 0.5:
            cut = np.array([
                corners[0] + (0.5 + x * half[0]) * across + (0.5 + y * half[1]) * along
                for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))
            ])
            if sizes == "meters":
                cut = np.column_stack(to_meters.transform(*cut.T, direction="INVERSE"))
            block = _areas(shapely.intersection(outline, shapely.polygons(cut)))
        blocks.append(_drawable(block, in_degrees))
    return blocks


def _own_box(outline):
    """The corners of the smallest box around *outline*, turned as it is. The
    side from the first to the second is its width: the one nearest to the x
    axis, and in a box turned by 45 degrees the one that rises to the right."""
    # Around its middle: far from the origin, Shapely's box is a little too large.
    middle = shapely.get_coordinates(outline.centroid)[0]
    with np.errstate(divide="ignore", invalid="ignore"):  # what Shapely says of a box along the axes
        box = shapely.oriented_envelope(shapely.transform(outline, lambda corners: corners - middle))
    corners = shapely.get_coordinates(box)[:4]
    turn = np.arctan2(*(corners[1] - corners[0])[::-1])
    turn -= np.round(turn / (np.pi / 2)) * np.pi / 2
    axes = _axes(turn + np.pi / 2 if turn < 1e-6 - np.pi / 4 else turn)
    (left, bottom), (right, top) = (edge(corners @ axes, axis=0) for edge in (np.min, np.max))
    return np.array([(left, bottom), (right, bottom), (right, top), (left, top)]) @ axes.T + middle


def _axes(turn):
    """The two axes of a box turned by *turn*, in radians, a column each."""
    return np.array([(np.cos(turn), -np.sin(turn)), (np.sin(turn), np.cos(turn))])


def _drawable(shape, in_degrees):
    """*shape* as it is when a map can draw it, else with its corners on the
    map's grid, a centimeter or 1e-7 of a degree, and without what is thinner:
    a map rounds each corner to that grid, and draws none of a layer that then
    holds a shape that crosses itself or has nothing left."""
    scale = 1e7 if in_degrees else 100
    if shapely.transform(shape, lambda corners: np.floor(corners * scale + 0.5) / scale).is_valid:
        return shape
    return _areas(shapely.set_precision(shape, 1 / scale))


# ---------------------------------------------------------------------------
# The heights, and the rows
# ---------------------------------------------------------------------------

def _own_height(layer, ground, height_column, name):
    """The one height the rows of *layer* at *ground* have."""
    tops = ()
    if height_column in layer.columns:
        tops = pd.to_numeric(layer[height_column].iloc[ground], errors="coerce").dropna().unique()
    if len(tops) != 1 or not tops[0] > 0:
        raise ValueError(
            f"Block 1 is to keep the outline's own height, and on the ground {name} has "
            f"{' and '.join(f'{top:g}' for top in tops) or 'none'} in the column {height_column}. "
            f"Give block 1 a height from {LOWEST} to {HIGHEST} m."
        )
    return float(tops[0])


def _stretched(heights, own, floors, floor_area, name):
    """The height of each block: *heights*, the first *own* when it keeps the
    outline's. With a *floor_area*, the others are stretched by one factor until
    the design holds it. *floors* is what a meter of each block holds of it."""
    first = 0 if own is None else 1
    tall = np.array(heights if own is None else [own, *heights[1:]])
    if floor_area:
        held = tall * floors
        tall[first:] *= (floor_area - held[:first].sum()) / held[first:].sum()
        for number, height in enumerate(tall[first:], start=first + 1):
            if not LOWEST <= height <= HIGHEST:
                low = height < LOWEST
                raise ValueError(
                    f"To hold {floor_area:,.0f} square meters of floor on {name}, block {number} would be "
                    f"{f'less than {LOWEST}' if low else f'{height:,.0f}'} m high, and a block is from {LOWEST} to "
                    f"{HIGHEST} m. Ask for {'more' if low else 'less'} floor area, or make the blocks "
                    f"{'narrower or shallower' if low else 'wider or deeper'}."
                )
    return tall


def _with_blocks(layer, marked, shapes, cells):
    """*layer* without its *marked* rows, and with the blocks of each design,
    their *shapes* and their *cells* by column, at the place they are keyed by.
    A block has none of the roof of the building it replaces."""
    times = np.where(marked, 0, 1)
    for place, blocks in shapes.items():
        times[place] = len(blocks)
    places = np.repeat(np.arange(len(layer)), times)
    out = layer.iloc[places].copy()
    rows = np.flatnonzero(marked[places])
    in_order = sorted(shapes)
    given = {column: np.nan for column in out.columns if str(column).startswith(ROOF)}
    for column in cells[in_order[0]]:
        given[column] = np.concatenate([cells[place][column] for place in in_order])
    for column, cell in given.items():
        held = out[column] if column in out.columns else pd.Series(np.nan, index=out.index)
        values = held.astype(float if pd.api.types.is_numeric_dtype(held) else object).to_numpy(copy=True)
        values[rows] = cell
        out[column] = values
    areas = np.array(out.geometry)
    areas[rows] = [block for place in in_order for block in shapes[place]]
    out[out.geometry.name] = gpd.array.from_shapely(areas, crs=layer.crs)
    if out.index.names == [None] and pd.api.types.is_integer_dtype(out.index):
        out = out.reset_index(drop=True)
    # What the layer is called and drawn as, which a table keeps beside its columns.
    if isinstance(vars(layer).get("metadata"), dict):
        vars(out)["metadata"] = dict(vars(layer)["metadata"])
    return out


def _count(number, word):
    return f"{number:,} {word}{'' if number == 1 else 's'}"
