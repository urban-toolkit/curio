---
name: autark-starter
description: >-
  Use this skill when writing an Autark document for a node whose input has already run. It gives
  the ladder Curio follows to write a starter document from the input's layers and their columns,
  so the document agrees with what the node would draw unless the user asks for something else,
  and says which inputs a map can draw.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: autk-grammar
---
## The starter document an Autark node suggests

First look whether any layer the map would draw has geometry. When none does,
and none is a raster, write no document and delegate none: tell the user that a
map draws only shapes, and which node should return a GeoDataFrame, its points
built from the table's longitude and latitude columns when it has them.

When an Autark node is connected to a node that has already run, and its
editor is still empty, Curio fills it with a starter document chosen from the
input's layers, the same way a Vega-Lite node fills itself. Until someone edits
it, the starter is not the node's saved document: a document you write replaces
it. Generate documents that agree with this ladder unless the user asks for
something else. Each rule names the layers with geometry it needs, the row it
asks for, if any, and the column roles each of them needs (at least one column
of each), then the family the document writes and what it draws. First match
wins:

{{autk.starter_ladder}}

Column roles come from pandas dtypes: {{starter.dtype_roles}}.

A map draws a raster by one band, though the ladder leaves rasters out. A
DataFrame input is read through its one geometry column; one with several cannot
be drawn either, so have its node return a GeoDataFrame with its active geometry
set.
