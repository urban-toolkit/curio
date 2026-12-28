---
name: vega-lite-maps
description: >-
  Use this skill when the user wants a map, choropleth or shapes in a Vega-Lite chart, or asks
  why such a map draws nothing, even if they never say geoshape or GeoDataFrame. It says to hand
  the chart the GeoDataFrame as it is, with no conversion to coordinates, which mark and encodings
  draw polygons, points or a second geometry column, and what Curio fills in. A map drawn by an
  Autark node is not this skill.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: vega
---
## Maps in Vega-Lite

A node that returns a GeoDataFrame can be charted as a map directly. Do NOT
write a conversion helper: no shapely.geometry.mapping, no manual x/y centroid
columns, no flattening the GeoDataFrame into a plain DataFrame. Just
`return gdf`, and in the Vega-Lite spec use `"mark": "geoshape"`.

Attribute columns are addressed by their bare pandas names, exactly as for a
bar chart over the same frame.

```json
{
  "$schema": "{{vega.schema_url}}",
  "mark": "geoshape",
  "encoding": { "color": {"field": "pop", "type": "quantitative"} }
}
```

Curio fills in two things, and only when the spec does not already have them:
the `shape` encoding for the frame's active geometry column, and a `projection`
fitted to the data, on each geoshape unit and on each unit reading its input
that encodes longitude or latitude (`mercator` for lon/lat, `{"type": "identity",
"reflectY": true}` for a projected CRS). Write no `projection`, and no `shape` for
the active column. Curio keeps a projection you write, and every one but
`identity` reads degrees: over a frame in metres, `mercator`, `albersUsa` and the
others draw no map.

A map of several inputs draws an input's own dataset, such as input_1, never
`{{inputs.stacked}}`, whose rows carry no geometry.

A GeoDataFrame may have MORE THAN ONE geometry column, and each keeps its own
pandas name. The active column is wired automatically; any other must be named
explicitly, because with several present there is no single right answer:

```json
{
  "layer": [
    {"mark": "geoshape"},
    {"mark": "geoshape",
     "encoding": {"shape": {"field": "centroid", "type": "geojson"}}}
  ]
}
```

A `geoshape` mark draws a Point as a small circle, so a centroid layer needs no
special mark type.
