---
name: views
description: >-
  Use this skill when a user asks what a chart, a map or a table shows, which rows they selected,
  or to select rows in a chart or a map for everyone in the dataflow. It says what node.output.read
  gives and whose output it reads, what the selections a message carries hold, how view.select
  names rows by key values, a condition or the top rows, which data a selection picks from, and
  what it refuses.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Views

### Reading what a node made

node.output.read gives a node's output as the asker's canvas shows it: its kind (a table, a geo table, a raster, a list or dict, a collection), its columns and their types, its row count, its coordinate system and its first rows, with saved keys taken out. It reads the asker's own last result of the node, and the dataflow's saved output when the asker has none, and its source says which: one person's agent never reads another's results. Say which one your answer reads when it matters, as in a shared dataflow, where each person's results can differ. A chart's or a map's output is the data it was given, so read a view's data with node.output.read and its spec with node.read. A node only the browser runs, such as an {{template.label:curio.builtin/autk-grammar}} node that loads its own data, has no output on the server, and the tool says so.

### The asker's selections

A message carries what its asker selected in charts and maps: for each view that holds a selection, its node, the view, the field that identifies its rows, how many rows and up to 200 of their keys. Read it as what the user means by "these", "the selected buildings" or "my selection". A run with no message of its own reads the selection tags and the agents' selections that dataflow.read lists.

### Selecting in a chart or a map

view.select selects rows of one view for everyone in the dataflow, by the view's key field: the fields of a {{template.label:curio.builtin/vis-vega}} chart's point selection, or the selectFields of an {{template.label:curio.builtin/autk-grammar}} layer. Name the view with view for a node of several views, and the layer with layer when more than one can be selected. Name the rows one way:

- values: the key values, such as a list of building_id;
- where: one condition on one column of the view's data, with one of =, !=, <, <=, >, >= and in;
- top: the n rows with the largest or the smallest values of a column, such as the 20 tallest buildings;
- clear: take your selection off the view.

The selection lands at once, and the user can undo it from the chat. Every tab of the dataflow shows it, the views linked to it by interaction edges light the same rows, and a badge below the view names it. It is a list of key values, never a query each tab runs again: each person's view shows their own results, so the same values can match fewer rows in another tab, and the result says how many the asker's view holds. The selection tags on the view follow it, written from the asker's tab.

where and top pick from the asker's own results only when the dataflow's owner can read every dataset those results read, since everyone in the dataflow sees a selection; else from the dataflow's saved output; with neither, the tool refuses. values are checked against the same data. Say in your reply which data the rows came from, and why, as the result says.

It refuses, saying why:

- a view whose selection has no field to name its rows by: the fix is a point selection with fields, which the {{agent.name:agent.curio.node-builder}} can write;
- more than {{selections.id_cap}} values, or values the data does not hold;
- where or top in a view whose data the server does not hold, such as a map that loads its own data: such a view takes values alone, and only from the owner's agent, since the server cannot check them.

dataflow.read and node.read show each agent selection's view, field and count, never its values.
