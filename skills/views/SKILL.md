---
name: views
description: >-
  Use this skill when a user asks what a chart, a map or a table shows, how a view looks, which
  rows they selected, or to select rows in a chart or a map for everyone in the dataflow. It says
  what node.output.read gives and which output it reads, how it finds rows by a condition, when to
  look at a view with view.picture and when at an image a node made with node.output.picture,
  what the selections a message carries hold, how view.select names rows by key values, a
  condition or the top rows, which data a selection picks from, and what it refuses, for every
  kind of view.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Views

A view is what a node draws: a chart, a map or a plot. Each kind of node that draws one has a skill of its own, handed when you work on such a node: how it names its views and layers, what it hands on, which of its selections take rows by key values, what its picture shows and how its interaction edges carry a selection. What follows holds for every view.

### Reading what a node made

node.output.read gives a node's output as the user's canvas shows it: its kind (a table, a geo table, a raster, a list or dict, a collection), its columns and their types, its row count, its coordinate system and its first rows, with saved keys taken out. It reads the node's last result, whoever in the dataflow ran it, and the dataflow's saved output when there is none, and its source says which: "last" or "saved". Say which one your answer reads when it matters. A view's output is the data it was given, so read a view's data with node.output.read and its spec with node.read. A node only the browser runs, such as a map that loads its own data, has no output on the server, and the tool says so.

To read rows past the first ones, name them one way:

- where: one condition on one column, with one of =, !=, <, <=, >, >= and in;
- top: the n rows with the largest or the smallest values of a column;
- values: the rows that hold any of a list of values in one column, named by column; on a view, its key field when column is left out;
- selected: true, the rows selected in the node's view, named by view on a node of several views: an agent's selection or, when none stands there, the user's own.

It answers how many rows match and at most 50 of them, each with its position in the output and its cells, long texts cut; notShown names the positions of the rows it left out. For one of the inputs a node of several hands on, as a chart or a pool does, add part, from 0; a list, a tuple or a dict a node returned is one output. Quote counts and values from these rows, never from the first rows alone.

### Seeing a view

view.picture shows you one view as the user's open tab draws it now: the node's view, or in a node of several views the one view names. Use it when the question is how a view looks: the pattern it shows, whether its marks, colors, labels and legend read well, or whether it draws what its data holds. Amounts come from the rows, with node.output.read. What is written in the picture, such as an axis label, a title or a legend, and where it stands, is read off the picture. The picture is of the user's tab, so only they see it on its card in the chat. A turn sees at most {{pictures.per_turn}} pictures, and only the latest of each view stays in it. A result with no picture says why, such as no tab of the user's open, a view not drawn yet, a view its node draws no picture of, or a model that takes no pictures, which gets the view's node as node.read gives it: then answer from its spec and its data, and say that you did not see the view.

view.picture sees a view as the user's tab draws it. A photo, a video's frame, a recording or a raster that a node's output holds is node.output.picture's: Curio's server draws it from the row node.output.read gives its position, with no tab, and the images skill says how to name it.

### The user's selections

A message carries what the user selected in charts and maps: for each view that holds a selection, its node, the view, the field that identifies its rows, how many rows, or tiles of a map's photo, and up to 200 of their keys. Read it as what they mean by "these", "the selected buildings" or "my selection". node.output.read with selected: true reads its rows, and its selection says whose they are and when they are not exactly the rows the user selected: say so too. A run with no message of its own reads the selection tags and the agents' selections that dataflow.read lists.

### Selecting in a chart or a map

view.select selects rows of one view for everyone in the dataflow, by the view's key field, the column its selections name rows by, which the node's views skill says where to find. Name the view with view for a node of several views, and the layer with layer when more than one can be selected. Name the rows one way:

- values: the key values, such as a list of building_id, or, the one way on a map whose tiles people select, the tiles' ids;
- where: one condition on one column of the view's data, with one of =, !=, <, <=, >, >= and in;
- top: the n rows with the largest or the smallest values of a column, such as the 20 tallest buildings;
- problems: for an agent that holds network.check, the lines in the problems it finds, as the network-fixes skill says;
- clear: take your selection off the view.

The selection lands at once, and the user can undo it from the chat. Every tab of the dataflow shows it, the views linked to it by interaction edges light the same rows, and a badge below the view names it. It is a list of key values, never a query each tab runs again: an open tab shows the results it opened with and those it ran since, so the same values can match fewer rows in another tab, and the result says how many the user's view holds. The selection tags on the view follow it, written from the user's tab.

where and top pick from the dataflow's last results, whoever ran them, else from its saved output; with neither, the tool refuses. A result made with a key the user saved is the user's alone, so it is not picked from unless the user owns the dataflow, since everyone in it sees a selection. values are checked against the same data. Say in your reply which data the rows came from, as the result says.

It refuses, saying why:

- a node that draws no view, or a view that takes no selection;
- a view whose selection has no field to name its rows by: the fix is a selection with fields, as the node's views skill says, which the {{agent.name:agent.curio.node-builder}} can write;
- more than {{selections.id_cap}} values, or values the data does not hold;
- where or top in a view whose data the server does not hold, such as a map that loads its own data: such a view takes values alone, and only from the owner's agent, since the server cannot check them.

dataflow.read and node.read show each agent selection's view, field and count, never its values.
