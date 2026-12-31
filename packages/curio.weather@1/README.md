# `curio.weather@1`: Weather Analysis

Thermal comfort from weather data: the Universal Thermal Climate Index (UTCI) of
each cell of a raster, computed with `pythermalcomfort`, and its mean over
polygons, with `rasterstats`. The nodes take any city's data: a dataflow loads
its own.

The [Heterogeneous data + linked views](../../docs/examples/09-heterogeneous-data-linked-views.md)
example (Milan urban heat exposure) uses both nodes. The package is auto-seeded
when Curio starts with `--with-examples`, because that seeded workflow uses its
nodes and their Python dependencies.

## Kinds

| Canonical id | Category | Label | Purpose |
|---|---|---|---|
| `curio.weather/utci-compute` | computation | UTCI from raster + weather | Per-pixel Universal Thermal Climate Index via `pythermalcomfort`. |
| `curio.weather/utci-zonal` | computation | UTCI Zonal Mean | `rasterstats.zonal_stats` of the UTCI grid over polygons, such as census tracts. |

## Inputs

- **The raster** holds mean radiant temperature in °C, such as one that SOLWEIG
  computes.
- **The weather table** has a row per hour in the columns of
  [UMEP's weather files](https://umep-docs.readthedocs.io/en/latest/pre-processor/Meteorological%20Data%20MetPreprocessor.html):
  `it` the hour, `Td` the air temperature (°C), `Wind` the wind speed (m/s) and
  `RH` the relative humidity (%). Other columns are not read.
- **The polygons** can be in any coordinate system. They keep it, and their
  columns.

## Functions

The code of each node is its settings and the call of one function, which does
the node's work:

| Function | Module | What it does |
|---|---|---|
| `utci_grid(raster, weather, *, timestamp=12, upscale_factor=1.0)` | `weather_utci` | The Universal Thermal Climate Index of each cell of a mean radiant temperature raster, under the weather of the hour `timestamp`: `(grid, shape)` |
| `utci_zonal_mean(raster, utci, polygons)` | `weather_zones` | The polygons with their columns and `mean`, the mean UTCI of each |

UTCI from raster + weather's code, for one:

```python
from weather_utci import utci_grid

return utci_grid(
    [!! input_0 !!], [!! input_1 !!],
    timestamp=int([!! timestamp !!]),
    upscale_factor=float([!! upscale_factor !!]),
)
```

## Settings

UTCI from raster + weather's settings are its widgets, which you set in its
Widgets tab, pin to a dashboard or vary in a scenario; its code reads each by
its chip:

| Widget | Default | What it sets |
|---|---|---|
| **Hour** (`timestamp`) | 12, from 0 to 23 | The hour, the weather table's `it`, whose weather is used |
| **Upscale factor** (`upscale_factor`) | 1 | How many times its width and height the raster is read at |

## Demo wiring

As example 09 wires them, the circle each input arrives on in brackets:

```
[ Data Loading: raster ] ──raster─► input_0 [ UTCI from raster + weather ]
[ Data Loading: weather ] ──df────► input_1 [ UTCI from raster + weather ]

[ Data Loading: raster ] ──raster─────────────► input_0 [ UTCI Zonal Mean ]
[ UTCI from raster + weather ] ──(grid, shape)─► input_1 [ UTCI Zonal Mean ]
[ Data Loading: polygons ] ──gdf──────────────► input_2 [ UTCI Zonal Mean ]
```

Multi-input nodes read their input circles in order (`[!! input_0 !!]`,
`[!! input_1 !!]`, …), so **wiring order matters**. `utci-compute` expects
(raster, weather DataFrame); `utci-zonal` expects (raster, UTCI tuple, polygons).

## Setup

Install the package from the [Node Catalog](../../docs/NODE-CATALOG.md). The drawer
inside the canvas (**Node Catalog → Browse Node Catalog +**) or the **Nodes** tab on
`/catalog`. Curio installs the declared Python dependencies automatically:

- `geopandas >=1.1.3`
- `numpy >=1.26`
- `pandas >=3.0.2`
- `pythermalcomfort ^3.9`
- `rasterio >=1.5.0`
- `rasterstats ^0.20`
