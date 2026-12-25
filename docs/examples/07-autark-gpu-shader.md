# Example: Per-feature GPU shader with Autark

In this example an `autk-grammar` chain runs a WGSL sunlight-accumulation shader on the GPU and renders
the result as a thematic map linked to a brushable histogram. The driving question: *how many minutes of
sunlight does each Chicago Loop road segment receive over the course of a June day, given the shadows
cast by every building around it?* The shader answers it per road segment in **one** GPU dispatch; it
loops over all buildings inside WGSL so each daylight hour earns 60 minutes only when no building shades
the road. The `data`, `compute`, `map`, and `plot` blocks live in four connected nodes, and an
interaction edge between the histogram and the map lights up the roads a brush selects.

It is a translation of the upstream Autark shadow use case at
[github.com/urban-toolkit/autark/tree/main/usecases/src/shadows](https://github.com/urban-toolkit/autark/tree/main/usecases/src/shadows).

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

## Pipeline overview

```mermaid
flowchart LR
  D[sh-data<br/>Chicago Loop PBF] --> C[sh-compute<br/>WGSL sunlight shader<br/>batched over buildings]
  C --> M[sh-map<br/>roads by minutes of sunlight]
  C --> P[sh-plot<br/>brushable histogram]
  P <-. brush .-> M
```

`sh-data` loads OSM from a local PBF and emits the layers as a `{path, dataType}` artifact. `sh-compute`
runs the sunlight shader in a single dispatch, writes a `sunlight` column onto every road, and feeds the
augmented layers to both views. The interaction edge between `sh-plot` and `sh-map` carries the
histogram's brush to the matching roads.

## Data

`docs/examples/data/chicago_loop.osm.pbf` is an OpenStreetMap extract for the Chicago Loop (© OpenStreetMap
contributors, ODbL 1.0), built by `scripts/build_example_pbfs.py`.

## Step 1: Load OSM from a PBF (`sh-data`)

The `data` block loads the Chicago Loop layers from `docs/examples/data/chicago_loop.osm.pbf`. DuckDB-WASM
parses the PBF in Curio's sandbox, so there is no Overpass call at run time. autk-db materializes the layers in
EPSG:3395 (metric), which is what the shader's geometry math assumes. The downstream compute and render
nodes reference these layers by name (`table_osm_roads`, `table_osm_buildings`), the named-layer case of
[Referencing Upstream Data in Autark Nodes](../ARCHITECTURE.md#referencing-upstream-data-in-autark-nodes).

```json
"data": [{
  "type": "osm",
  "pbfFileUrl": "docs/examples/data/chicago_loop.osm.pbf",
  "queryArea": { "geocodeArea": "Chicago", "areas": ["Loop"] },
  "outputTableName": "table_osm",
  "autoLoadLayers": { "layers": ["surface", "parks", "water", "roads", "buildings"] }
}]
```

## Step 2: Batched GPU sunlight shader (`sh-compute`)

The `compute` block binds each road's geometry (`attributes.seg` = `geometry`), whose points the shader
reads from `seg_points`, and pulls every building's footprint and height from the
upstream `table_osm_buildings` layer via a `fromFeature` directive with `iterate: "batched"`. The runtime
packs the **AABB** of each polygon of each building part (4 corners × 2 floats = 8 f32 per polygon) into a
flat array exposed as `uniformArrays.ring`, packs the height array as `uniformArrays.bld_height`, a part's
height beside each of its polygons, and runs the shader **once**, not once per building. A part that
OpenStreetMap maps as one element of several polygons, such as the LaSalle/Van Buren CTA station's two,
packs a box for each, so every polygon casts its shadow. A `num_features` uniform tells the WGSL how many
boxes are in the pack. A road of several lines is read as one list of its points, from its first point.
`required: true` on `bld_height` tells the runtime to drop a building whose `properties.height` does not
resolve to a finite value. Curio gives every building part a height: its OSM `height`, else its
`building:height`, else its `levels` at 3.4 m each, else its `building:levels` at 3.4 m each, or 6 m above
its base when that gives it no height above its base, so none is dropped here.

```json
"compute": [{
  "dataRef": "table_osm_roads",
  "attributes": { "seg": "geometry" },
  "uniforms": {
    "bld_height": {
      "fromFeature": {
        "layer": "table_osm_buildings",
        "iterate": "batched",
        "path": "properties.height",
        "required": true
      }
    },
    "doy": 172
  },
  "uniformMatrices": {
    "ring": {
      "fromFeature": { "layer": "table_osm_buildings", "iterate": "batched", "path": "geometry.coordinates.0" },
      "cols": 2
    }
  },
  "outputColumnName": "sunlight",
  "wgslFunction": "... the batched sunlight shader ..."
}]
```

### `iterate: "batched"` vs `"all"`

Two iteration modes are supported on the same `fromFeature` shape:

- `"all"`: the runtime dispatches `ComputeGpgpu.run()` once per source feature and **sums** the per-run
  output columns. Trivial to write but it scales linearly in dispatch count and overcounts when multiple
  source features affect the same target row (e.g. two buildings shading the same road at noon both add 60).
- `"batched"`: the runtime stacks every source feature's values into uniform arrays and dispatches
  exactly once. The WGSL is responsible for looping over `num_features` and combining contributions
  however the analysis requires (here: per-hour union of shadows → boolean "any shadow", then accumulate
  sunlight only when none). One dispatch, correct semantics.

For the sunlight question, `"batched"` is the right mode, because the shader needs to answer "is *any* building
shading this road right now" per hour, which is a union the runtime can't compute by post-summation.

### AABB simplification

Each batched matrix entry is reduced to an AABB per polygon of a source feature before being packed (4
corners × 2 floats = 8 f32 per polygon), not the full polygon outline. AABBs project to a conservative shadow envelope
(correct for axis-aligned buildings, a slight over-estimate for rotated/irregular ones).

### Shader sketch

The WGSL the example ships is (formatted):

```wgsl
let dec_rad = -0.40928 * cos(2.0 * pi / 365.0 * (doy + 10.0));
// the road's first two points: those of its line, of its lines one after another, or of its points
var pa = vec2f(0.0); var pb = vec2f(0.0);
if seg.kind >= 2u && seg.kind <= 4u {
    if seg.pointStart < seg.pointEnd { pa = seg_points[seg.pointStart].xy; }
    if seg.pointStart + 1u < seg.pointEnd { pb = seg_points[seg.pointStart + 1u].xy; }
}
// every coordinate measured from the road's first point
let ox = pa.x; let oy = pa.y;
let ax = pa.x - ox; let ay = pa.y - oy;
let bx = pb.x - ox; let by = pb.y - oy;

var sunlight: f32 = 0.0;
for (var hour = 7i; hour <= 19i; hour++) {
    // solar altitude/azimuth for this hour in Chicago, June solstice
    let alt_rad = asin(clamp(sin_alt, -1.0, 1.0));
    if alt_rad <= 0.0 { continue; }  // sun below horizon

    let az_rad = atan2(...);
    let sdx = -sin(az_rad); let sdy = -cos(az_rad);  // shadow direction
    let perp_x = sdy; let perp_y = -sdx;             // perpendicular axis

    // project this road segment's endpoints into the (perp, shadow) basis
    let au = ax * perp_x + ay * perp_y; let av = ax * sdx + ay * sdy;
    let bu = bx * perp_x + by * perp_y; let bv = bx * sdx + by * sdy;

    let n_buildings: u32 = u32(num_features);
    var any_hit = false;
    for (var bi = 0u; bi < n_buildings; bi++) {
        let height     = bld_height[bi];
        let shadow_len = height / tan(alt_rad);
        let base       = bi * 8u;   // 4 AABB corners × 2 floats per building

        // project the four AABB corners into the (perp, shadow) basis and take
        // the min/max along each axis to get this building's projected bbox
        var u_lo = 1e30; var u_hi = -1e30;
        var v_lo = 1e30; var v_hi = -1e30;
        for (var ci = 0u; ci < 4u; ci++) {
            let rx = ring[base + ci * 2u] - ox;
            let ry = ring[base + ci * 2u + 1u] - oy;
            // ... update bbox ...
        }
        let v_hi_shadow = v_hi + shadow_len;

        // endpoint / segment intersection check against the bbox
        var hit = false;
        // ... if au/bu/av/bv inside [u_lo..u_hi, v_lo..v_hi_shadow], hit = true ...

        if hit { any_hit = true; break; }
    }
    if !any_hit { sunlight += 60.0; }
}
return sunlight;
```

Set `uniforms.doy` to `265` (September) or `355` (December) to change the season.

## Step 3: Thematic map (`sh-map`)

The `map` block renders the full layer stack and colours roads by `sunlight`. The runtime lifts the compute
output to both `properties.compute.sunlight` and top-level `properties.sunlight`, so `getFnv: "sunlight"`
resolves directly. `isPick` makes the roads the layer a double-click picks; `isColorMap` shows the colour
ramp at load.

```json
"map": { "layerRefs": [
  { "dataRef": "table_osm_surface" },
  { "dataRef": "table_osm_parks" },
  { "dataRef": "table_osm_water" },
  { "dataRef": "table_osm_buildings" },
  { "dataRef": "table_osm_roads", "isPick": true, "isColorMap": true,
    "getFnv": "sunlight", "getFnvType": "quantitative", "defaultFnv": 0,
    "title": "Sunlight (minutes)" }
]}
```

## Step 4: Brushable histogram (`sh-plot`)

The `plot` block bins `sunlight` into a 13-bucket histogram (0 to 780 minutes is the physical range). Brushing
the chart (`brushX`) selects roads, the table the plot reads, so the map highlights the matching roads and
leaves surface, parks, water and buildings as they are.

```json
"plot": {
  "dataRef": "table_osm_roads", "mark": "bar", "axis": ["sunlight", "@transform"],
  "title": "Minutes of sunlight per Chicago Loop road segment",
  "transform": { "preset": "binning-1d", "options": { "bins": 13 } },
  "events": ["brushX"]
}
```

## Going further

The upstream Autark example layers on more capability: picking-driven recompute against any clicked
building, monthly variants, and ground-truth baselines from a CSV: see
[main.ts](https://github.com/urban-toolkit/autark/blob/main/usecases/src/shadows/main.ts) and
[shadow.wgsl](https://github.com/urban-toolkit/autark/blob/main/usecases/src/shadows/shadow.wgsl) upstream.
