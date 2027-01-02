# Autark grammar

The words of the `autark` skill's section on Autark documents, which the
prompt field `autk.grammar` puts in place. The runtime fills each `{name}` from the
vendored Autark schema
when it renders the section: the template's label and id, the schema's id, the
families a document names, what each part requires, and the schema's own
descriptions. One section per line of the section, by the name the runtime
reads it by; the runtime writes the list marks before each and the lines of
the schema's own choices between them. A section `source-<type>` ends the
line of the data source of that `type`, each `{name}` in it the schema's
words on one of that source's fields.

A section that `AUTK_NODE_WORDS` (`contracts.py`) names takes the place of the
schema's words on a key a node runs otherwise than they say, or not all of,
wherever an agent reads them: in the skill, in the reply schema and in what the
document check says. It holds no `{name}`.

## intro

{label} nodes ({template}) are controlled through grammar: their content is one JSON document that follows the Autark grammar's JSON Schema ({schema_id}). Keys the schema does not name are allowed. A document names at least one of {families}.

## inputs

In the document, the node's inputs are the layers named "{first}", "{second}", ... in the order of its input circles; the layers an upstream {label} node produces keep their table names, such as "table_osm_buildings". The document writes no "data" entry for its inputs. The first of these tables the document names, in the order of the circles, sets the area: Autark cuts every later table to the box around it, and to the outline of the first that holds areas. So the table that covers the whole place goes on the first circle, named in a layer of the map with "isSkip": true where it should not be drawn. A layer of an OpenStreetMap load brings the load's surface along when the input holds it, and that surface sets the area before any other table, whichever circle it is on. An input of several layers is named one layer at a time, by a layer chip such as "{{inputs.chip:0:table_osm_buildings}}": its input chip is refused. A layer of a map can ask for one by its kind, whatever the city is called: "{{inputs.chip:1:*roads}}" is the layer named "roads", or whose name ends in "_roads". A raster input is drawn on a map by one band, "getFnv": "band_1", "band_2" and so on, or in true color by three ("rgbBands"), and so are a "geotiff" the document's "data" loads and a "heatmap" it builds, whose bands are also named by their aggregate and table ("count.noise" counts the rows of the table "noise"). A large image input goes in the map's "basemap". A "geotiff" names its file by a URL, or by its path from the folder Curio was started from, as "pbfFileUrl" does; with isolated node execution, a path reads only the example data Curio ships. A "heatmap" bins, and a "join" reads, a table the document's own "data" loads before it, or a table of the node's input, named as above ("{first}", or a layer's own name), which the node loads into the entry's workspace and does not hand on again unless a "join" wrote its columns onto it; a heatmap's "near.distance" is in the map's planar units (EPSG:3395), about three quarters of a meter on the ground at Chicago, and each "groupBy" entry is a band that counts the rows near a cell ("count", or "weighted" by 1 / (distance + 1)) or aggregates their "column" ("sum", "avg", "min", "max"): every entry names its "aggregateFn", and a heatmap without "groupBy" has one band that counts the rows ("count.noise"); "normalize": true rescales a band from 0 to 1 across the grid's cells and ends its name in "_norm" ("count.noise_norm"), and bands of one aggregate over different columns add their column ("avg.noise.db"). A "nearby", a "streets", a "corners", an "update" and a "drop" read a table of the node's input as a "join" does, and the node hands on a table a "nearby" or an "update" changed; a "sql" query reads the tables the document's own "data" loads before it. No compute pass reads a raster: compute over a raster's cells in a Python node. "selectFields" reads a table from the node's input and names columns some feature of it holds, or the run fails.

## data

"data": {description} Each entry's "type" selects its fields:

## requires

Requires {fields}.

## after

Every source also takes "after": {after}

## source-osm

Its "tagSets": {tag_sets} Each set is written as {"name": "cafes", "type": "points", "tags": [{"key": "amenity", "value": "cafe"}]}, and a tag without a "value" matches its key with any value. Its "forceRefresh": {force_refresh} Its "autoLoadLayers" also takes "coordinateFormat": {coordinate_format}

## source-streets

Its "at": {at} Its "density": {density} Its "middle": {middle}

## source-nearby

Its "distance": {distance} Its "nearest": {nearest} Its "around": {around} Its "sum", "mean", "min" and "max" each list columns of the points, and one of them names one.

## source-corners

Its "mean": {mean}

## source-sql

Its "query": {query} Its "layerType": {layer_type}

## source-update

Its "strategy": {strategy} The rows go in "geojsonObject" or "jsonObject", and its "idColumn": {id_column}

## compute

"compute": {description} {pass_description} A GPGPU pass also requires {fields}.

## uniform

A uniform is written inline or as {"fromFeature": {...}}. {directive} Its "iterate": {iterate}

## render

"type": "render": {description} It requires {fields}.

## render-layers

Each entry of its "layers" requires {layer_fields}, with a "type" of {layer_types}, and its "viewpoints" requires {viewpoint_fields}.

## looks

Its "viewpoints" also take "direction", in place of "sampling": {"bearing": "bearing", "pitch": "pitch"} names the columns of each row's compass heading and tilt above the horizon, in degrees, or {"vector": "normal"} the column of a direction [x, y, z], such as a window's. With "turns": [-30, 0, 30] each row looks at those angles too, and its shares are the mean of its looks. With "aggregation": {"type": "classes", "by": "class"}, each layer counts by the column its "classProperty" names, or under its "id" without one.

## impact

"type": "impact": What changes in view between two cities, seen from the same places. It takes a render pass's keys and requires {fields}. Each layer's "dataRef" is its table in the first city and "afterRef" the one in its place in the second: null where nothing stands, and left out for a layer of both. Counting "classes", its table holds the rows of "viewpoints". Counting "objects", it holds a row for each building of the layers that name the column of their ids, "objectIdProperty": rows of one id are pieces of one building. For each class, such as "sky", or for "looks" and "pixels" of a building, a row holds "before_sky" and "after_sky" (0 to 1), "change_sky" (in percentage points) and "result_sky" ("loss", "gain" or "same"); a building's also "stands" ("both", "before" or "after"). "limit": {"classes": 1}, or {"looks": 1, "pixels": 0.001}, is how many points stay the "same". The node's own views read "compute.change_sky", and the nodes below "change_sky" too.

## shade

"type": "shade": Where buildings cast shade and for how long, over the steps of the sun. It requires {fields}. "layers" lists the buildings: {"id": "city", "dataRef": "input_0", "type": "buildings", "objectIdProperty": "building_id"}. "sun": {"dataRef": "input_1"} is a table of one row a step, in the order of time, with the sun's "azimuth" (degrees clockwise from north) and "elevation", the step's "minutes" and its "day". "receivers": {"dataRef": "input_2", "strategy": {"type": "inside", "spacing": 4}} measures the open ground inside each area every 4 meters; "cells" gives that ground as one raster instead, "along" measures lines, "points" the place of each row, facing up or the way the column "normal" names, and "surfaces" the walls and roofs of buildings, whose ids "objectIdProperty" beside "strategy" names. A row holds "shade_minutes" and "sun_minutes", a day on average, "longest_shade_minutes" on end and "shade_share" (0 to 1): the node's own views read "compute.shade_minutes", and the nodes below "shade_minutes" too. A raster has a band for each of the "measures" asked, by its name: "getFnv": "shade_minutes". "by": "month" measures each value of a column of the sun's table apart: for several, rows without shapes, which a chart draws and no map, or a band each ("shade_minutes_1"). "aggregation": {"type": "casters"} gives a row for each building that shades the ground "inside" the areas, the most first. Each table can be in degrees, in meters or in feet, whatever the others are in: the pass measures in meters itself, and a map opens in its raster's zone.

## window-keys

"rowHeight": 3.5, in place of "floors", gives each facade as many rows of about that many meters as it has room for. "columns": ["building_id"] carries columns of the building to its windows, and "indexColumnName" names one that numbers them from 0. A map draws the windows upright on their walls with "layerType": "windows", and its "replaces": "building_id" hides the buildings they stand for.

## places

An impact pass, a render pass with "direction" or "by": "class", and a map with "standAt" work in meters. Without a map or a plot, every table such a pass names is in one coordinate system in meters, or the run fails: move each to the places' UTM zone in a Python node, `to_crs(places.estimate_utm_crs())`, or name that zone in the "workspaces" of a document that loads them. A document that draws works in the system of the places, or in their UTM zone when that is degrees. OpenStreetMap layers, and tables an Autark node before this one loaded, come in World Mercator, whose ground is too wide for its heights: give the node that loads them that zone in its "workspaces". A node that only loads data cuts every table to its first: load both cities here, or each in a node of its own. So does the map of a node after this one: draw the change here; or there over the ground, without the buildings; or give the ground first to this node and in that map. An eye's height is its point's third coordinate, in meters. A table with no rows is a city without that layer; a table the node lacks, or no viewpoints, fail the run.

## pass

"type": "{kind}": {description} It requires {fields}.

## write-back

Every pass also takes "writeBack": {write_back}

## views

A node draws every map and plot of its document, each in a pane of its own: the maps in the order of "map", then the plots in the order of "plot", arranged by "layout" and stacked without it. An "id" names a map or a plot and is unique among them: a link in "links" names a plot by its "id" (else its "dataRef") and a map by its "id", and two plots of one table each need an "id". In a node of several views, each view with an "id" has an interaction dot of its own, which a plan's interaction edge names with "fromView" or "toView". A link joins a plot to a map: a node does not run yet a link from one plot to another, or one whose "action" is "filter".

## map

"map": {description} Requires {map_fields}, and each entry of "{layers}" requires {layer_fields}. "colorMapInterpolator" is one of {interpolators}. A layer that shows a legend names it with "title": {layer_title}

## camera-fit-bounds

Frame the map on all its layers, as it opens without this, before "pitch" and "bearing" turn it. A camera with it takes no "center", "zoom" or "route", and its map no "terrain".

## camera-stand-at

Stand at a row of a table and look its way, with no other key of the camera and no "terrain": {"dataRef": "views", "key": "view_id", "picked": ["v12"], "direction": {"bearing": "bearing", "pitch": "pitch"}, "fov": 60}. The eye is the row's point, its third coordinate the height in meters. "picked" is the row's value in the column "key", or a list, whose first counts, as a selection tag gives it; without it, the table's first row. "direction" is a render pass's, without "turns". "fov" is the angle the map's height spans, 45 without it: with the "fov" of a pass's "camera", the square in the middle of the map is the picture that pass counted.

## basemap

One set of map tiles under all the map's layers. Name the input of a large image raster, of a raster collection's table, or of an endpoint of map tiles, such as a city's aerial photo: {"source": {"urlTemplate": "{{inputs.chip:0}}", "attribution": ""}}; an empty "attribution" credits the input's source. "isPick": true beside "source" lets people select its tiles by a double-click, and "pickZoom" is the zoom of the tiles they select, the image's finest when left out; a map with "terrain" takes neither, and a layer with "isPick" takes the picks instead. Tiles show no values and take no hover or color map: draw a raster to color by value, or an image of up to 4096 x 4096 cells ("rgbBands"), as a layer. "source": "osmLight" draws streets, placed by a layer or a "camera" with "center" and "zoom". With a basemap, "layerRefs" may be [].

## basemap-source

Where the tiles come from: an input of the node, which "urlTemplate" names; a preset, "esriWorldImagery" for satellite and aerial imagery, "openStreetMap", or "osmLight" and "osmDark", its tiles muted light or dark; or a tile service of your own. Each service sets its own terms of use, and the credit stays visible on the map. A run refuses a basemap in a CRS autk-core does not support.

## basemap-preset

A ready-made tile source, by its name. An input of the node is not one: write {"urlTemplate": "{{inputs.chip:0}}", "attribution": ""}.

## basemap-url

The input to draw as map tiles, by its input chip, "{{inputs.chip:0}}". Or the URL of a tile service's tiles, which holds, in braces, z, x and y for a tile's zoom, column and row (reverseY for a row counted from the south), or bbox-epsg-3857 for its four edges, as a WMS takes them, and s for a subdomain.

## layer-keys

Each entry of "{layers}" also takes:

## mark

{mark} A layer of bars is {"dataRef": "input_0", "title": "Bars", "color": "#e6550d", "isPick": true, "selectFields": ["piece_id"], "mark": {"method": "rect", "orientation": "perpendicular", "alignment": "right", "height": "calls"}}. Two layers of one table need a "title" each. Of the layers with "isPick", the last that draws a mark takes the clicks, and its "selectFields" name the row of the mark to the linked views. Its keys:

## plot

"plot": {description} Every plot requires {plot_fields}; "mark" selects the rest:

## plot-keys

Every mark takes these: "color" names the column its marks are colored by. Numbers take "colorMapInterpolator", a sequential or diverging "interpolate" scheme of the map's list, from the lowest value to the highest, or over "colorMapRange" ([low, high]), or between percentiles with "normalization" ({"mode": "percentile", "lowerPercentile": 5, "upperPercentile": 95}). Categories take "categoricalColorMapInterpolator", a "scheme" of that list, in the order of "colorMapDomain" when it is given. "tickFormats" holds the d3-format specifiers of the x and y tick labels, such as [",d", ".1f"]; "axisLabels" titles the axes in the order of "axis", or, on a "density" plot, its numbers and then their density; "selection" lists the rows drawn selected, by their positions among the rows the plot draws, from 0. "markColor" and "highlightColor", as "#rrggbb", color the marks no value colors and the selected ones. Both hold for every plot of the page, as the last node's run set them: give every plot of a dataflow the same two, or none.

## elements

A map layer's or a plot's "osmElements": {elements} It reads a table the document's own "osm" source loads; a table of the node's input is drawn row by row. The views of one node that read the same table all write "osmElements": true, or none does.

## links

Links a plot to a layer of a map: a selection in the plot highlights the same rows on the layer, and a pick on the layer selects them in the plot. A document that draws a map and a plot of one table links them, unless the user asks for them apart: {"source": "heights", "target": "buildings"}, the plot's "id" and the "id" the map is given, with "events", such as ["brushX"], on the plot.

## links-action

"highlight", the default.

## links-target

The "id" of the map.

## regions

Named regions drawn on the map. With "flowData" and no "flows", a trip matches when either of its ends lies in a region, on its boundary included. A run refuses them in a CRS autk-core does not support.

## flow-color

Color of the flow's arrow, `#rrggbb`.

## flow-data

Trips of a table, drawn as points at the origins and destinations of the trips the map's "regions" and "flows" match, in two layers of the map, "flow-origins" and "flow-destinations", which no other layer may take. Without either it draws no points. A run refuses it in a CRS autk-core does not support.

## map-ui

The floating controls autk-map shows on a map, set apart: the menu and the legend, each shown unless it is set to false. The "made with autark" credit stays. A run refuses another key, and a value that is not true or false.

## lens

A rectangle that people drag over the map, by its inside to move it and by a side or a corner to resize it. It shows the layers with "isLens": true inside it alone, over those listed before them, so a second variable is read in its place, and a drag runs nothing. {"dataRef": "region"} starts it at the extent of a table, which no layer needs to draw, and {"bbox": [west, south, east, north]} at a box in degrees. "isSkip": true leaves it out, as a widget can. Maps share one lens when one of them has an "id" and the lens, and the "lens" of the others is that "id". The lens stays where a person left it when the node runs again, until the place it starts at moves.
