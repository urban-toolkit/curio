---
name: autark-views
description: >-
  Use this skill when reading, seeing or selecting in an Autark node's maps and plots: what a map
  or a plot shows, how it looks, which features, rows or tiles of a photo a person picked, brushed
  or selected in it, or which to select in it for everyone. It says how the node's views and
  layers are named, what its output holds, which layers and plots take a selection by key values
  and which maps one of their tiles, what the picture of a map and of a plot shows, and how its
  interaction edges carry a selection to other views.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: autk-grammar
  curio-categories: view evaluate
---
## Autark views

### The node's views and layers

An {{template.label:curio.builtin/autk-grammar}} node draws every map and plot of its document, which node.read gives, each in a pane of its own: the maps in the order of "map", then the plots in the order of "plot". A view is named by its "id"; a plot without one is known by its "dataRef", the table it draws. A map draws the layers of its "layerRefs", each a table named by its "dataRef": a table of the node's input, such as input_0 or an upstream layer's own name like table_osm_buildings, or one the document's "data" loads. A layer is named by its title, the "title" of its legend, or by its table.

### What it hands on

A node that only draws its input hands on what it was fed. A node whose document loads or computes tables hands on its input's tables it reads, then the tables it loads, then each table its compute passes wrote. A node only the browser runs, one whose document loads its own data, has no output on the server: node.output.read says so, and its views' data is what the document loads.

### Its selections

A person picks features on a map's pick layer, the layer with "isPick": true, and picks or brushes rows in a plot as its "events" allow, such as "brushX". The message of a person who selected carries the view, the field that identifies its rows, the input they came on when the node has several, how many and their keys.

On a map whose "basemap" has "isPick": true, such as one of an aerial photo, and no layer that picks, a person selects the basemap's tiles instead: a double-click selects every tile of its "pickZoom" inside the tile shown there, or drops them when all are selected. Their field is tile_id, a tile's zoom/column/row, such as 17/33632/48716, and the message says how many tiles in place of rows.

view.select selects rows in one view for everyone by its key field: the "selectFields" of a map's pick layer or of a plot, whose table comes from the node's input. Name the view with view, by its id, in a node of several views, and the layer with layer when more than one layer of the map takes a selection. Whether you name key values, a condition or the top rows, the selection is the key values of the rows they pick, never a brush. A layer or a plot without "selectFields" has no field to name its rows by: view.select refuses it, and the fix is "selectFields" naming columns its table holds, which the {{agent.name:agent.curio.node-builder}} writes. A view whose data only the browser holds takes key values alone, and only from the owner's agent.

On a map whose tiles people select, view.select takes tile ids alone, in values, whoever asks: tiles are rows of no table, so where and top are refused and no data is read. Take the ids from a person's selection or from a table's tile_id column, or work them out from a longitude and a latitude as web maps number their tiles, the column from the west and the row from the north. An id of a coarser zoom stands for every tile of "pickZoom" inside it, 4 at one zoom more, 16 at two, up to {{selections.id_cap}} tiles in all. A layer of that map with "selectFields" is selected by its rows when layer names it.

### Each view's picture

view.picture shows one view as the open tab of the person you work for draws it now, over the results that tab holds: the node's first map unless view names another map or a plot by its id, and its first plot when it draws no map. A map's picture is the map as its camera shows it, with its layers, colors and legend, without its buttons; a plot's is the drawing autk-plot made, with its marks, axes and labels. Each is drawn smaller when the view is large. A plot drawn as a table, or any plot drawn as HTML alone, has no picture: read its rows with node.output.read and its document with node.read. Amounts come from the rows, with node.output.read. What is written in a picture, such as an axis label, a title or a legend, and where it stands, is read off the picture. A view that has drawn nothing yet has no picture.

### Its interaction edges

An Interaction edge on the node's own dot carries every view's selection to the views it joins, and lights the rows they select in every view of the node. A node of several views also has a dot for each view with an "id": an edge on a view's dot carries that view's selection alone and lights that view alone, and the document's "links" carry what a view receives on to the views they join. A selection with "selectFields" matches another view's rows by their values in those columns, one of tiles by their tile_id, and any other by position. A selection view.select makes lights the views linked to the view too.
