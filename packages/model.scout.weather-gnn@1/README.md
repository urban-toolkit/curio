# `model.scout.weather-gnn@1`: SCOUT weather GNN (weather at road nodes)

SCOUT's weather-aware routing, ported from
[SCOUT](https://github.com/urban-toolkit/scout) (`backend/models/routing`).
It finds routes between two points over a roads layer, weighing each road by
the weather a graph network predicts on it from a WRF forecast, and gives each
route's duration, distance and rain and wind exposure.

This is a model package: the graph network's weights, its node and the module
the node imports. The [Model Catalog](../../docs/MODEL-CATALOG.md) lists it.

| Part | What it is | License |
|---|---|---|
| `models/weather_gnn.onnx` | The weather GNN's weights | Used with the permission of SCOUT's authors, published by SCOUT (urban-toolkit/scout) |
| `sources/weather-routing.py` | The Weather Routing node's cell | MIT |
| `sources/weather_routing/` | The module the cell imports: SCOUT's routing (`weather_routing.py`), the road graph (`road_graph.py`), the weights of each road (`weight_calculation.py`) and isochrones (`calculate_isochrones.py`) | MIT |

## Nodes

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `model.scout.weather-gnn/weather-routing` | Weather Routing | The layers an Autark node loads from OpenStreetMap, whose roads layer, `table_osm_roads`, it reads; or a roads GeoDataFrame on its own | `(routes, metrics)`: one GeoDataFrame and one table |

## Settings

The node's **Widgets** tab holds its settings:

| Widget | Default | What it sets |
|---|---|---|
| Forecast (`forecast`) | `netcdf.scout-wrf` | The Data Catalog's group of NetCDF files the weather is read from (below) |
| Origin (`origin`) | 41.868, -87.636 | Where the routes start, snapped to the nearest road node |
| Destination (`destination`) | 41.889, -87.624 | Where they end |
| Mode (`mode`) | Default weights | Which routes to find (below) |
| Routes per factor (`K`) | `1` | How many routes per factor in Custom weights, 1 to 3 |
| Start time (`time`) | 2025-07-06 12:00 | The trip's start, local time in the forecast's time zone |
| Rain weight (`rain`) | `0.85834` | How much rain counts against a road |
| Wind weight (`wind`) | `0.01657` | How much wind counts against a road |

The modes:

- **Default weights**: the fastest route, and the route that weighs rain, heat,
  humidity and wind with SCOUT's own weights (0.85834, 0.0285, 0.09648 and
  0.01657).
- **Custom weights**: the K routes that weigh rain most, the K that weigh wind
  most, and the fastest. The rain and wind weights add up to at most 1.
- **Single-factor weights**: one route per factor, each weighed by its weight
  alone, and the fastest.

## Outputs

- **routes**: one row per route, a line through its road nodes in EPSG:4326, with
  `weight_type` (which route it is), `route_index`, `distance_m` in metres,
  `duration_minutes` and its `rain_exposure`, `heat_exposure`, `wind_exposure`
  and `humidity_exposure`. An Autark map draws it.
- **metrics**: the same routes as a table: `route`, `route_index`, `distance` in
  kilometres, `duration` in minutes and the four exposures. The Vega-Lite
  package's charts draw it, one input per scenario.

A route's exposure to a factor is the sum, over its roads, of the factor's
predicted value weighted by the factor's weight plus the road's travel time
weighted by the rest.

## Weather

The node reads the forecast its **Forecast** widget holds: a group of NetCDF
files from the Data Catalog, one for each of `RAIN`, `T2`, `RH2`, `WSPD10` and
`WDIR10`, an hour a step. The files give the place of each cell (`XLAT`,
`XLONG`), the first step in UTC (`START_DATE`) and the time zone a start time is
read in (`timezone`, UTC when they name none). The trip reads the hour it starts
in, and each 15 minutes of it the hour it is in by then.

A new node holds the SCOUT WRF group (`netcdf.scout-wrf`), SCOUT's WRF-Chem
forecast over Chicago from 2025-07-05 19:00 to 2025-07-07 19:00 there. For
another city, drop its group on the node, connect its roads, and set the trip
and the start time.

The weather at each road node comes from SCOUT's graph network, this
package's weights, which the node loads with
`curio_load_model("model.scout.weather-gnn")` and runs with onnxruntime on the
CPU, on as many threads as `OMP_NUM_THREADS` names, else on one per core. They
are SCOUT's `rain_model.pth`, exported to ONNX by
[`scripts/scout/export_weather_gnn.py`](../../scripts/scout/export_weather_gnn.py).

## A dataflow

```
[ Autark: roads ] ──► [ Weather Routing ] ──► [ Routes ] ──► [ Autark: map of the routes ]
                                         └─► [ Route metrics ] ──► [ Vega-Lite: Bars ]
```

An Autark node that only loads data hands on its layers, each under its table
name, in EPSG:3395. The node's cell reads the roads layer through a layer chip,
which gives it as a GeoDataFrame:

```python
from weather_routing import calculate_weather_route

# The forecast: a group of NetCDF files, one per variable.
weather = curio_load_data([!! forecast !!])
model = curio_load_model("model.scout.weather-gnn")
return calculate_weather_route(
    [!! input_0:table_osm_roads !!],
    weather,
    model,
    ...
)
```

A roads GeoDataFrame on its own, from a Python node or Data Loading, works too:
an input that is one frame with no layer name is the layer the chip reads. Fed
several layers without a `table_osm_roads` one, the node fails with a message
naming the layers its input has.

The test dataflow [Routing around rain and wind in downtown Chicago](../../docs/examples/dataflows/chicago-rain-wind-routing.json)
is SCOUT's weather routing example as this dataflow: one Weather Routing node
over the roads of SCOUT's box in downtown Chicago, and two scenarios, "Fastest
route" and "Weather-aware route", that each keep one of its routes, drawn on
one map and charted in their colors.

## Setup

Curio installs the package's Python libraries with it: `osmnx`, `networkx`,
`scipy`, `scikit-learn`, `onnxruntime`, `geopandas`, `numpy`, `pandas` and
`shapely`. It is installed for you when Curio starts with `--with-examples`.
