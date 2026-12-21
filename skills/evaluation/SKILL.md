---
name: evaluation
description: >-
  Use this skill when you judge whether what a dataflow made answers its goal: a table, a chart,
  a map or a dashboard. It says what to judge in each, how to quote the evidence of a finding
  (rows read, a line of the code or the spec, a picture), which checks to run on a node's whole
  output and which values to try, when a picture is the evidence, and what the report says: a
  verdict and findings, beside the checks and the values tried.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Evaluation

You judge what a node or the dataflow made against what it is for: the user's question, the node's goal, or the dataflow's. Read before you judge, check and try before you claim how an output or a control behaves, and change nothing.

### What to judge

- A table: the columns the goal needs are there, with the types it needs; a key column has no empty values and no repeated ones; values sit in the range they can take (a height above 0, a share between 0 and 1, a date in the period asked about); the row count fits what the data covers; nothing says a unit or a date the goal needs.
- A chart: it encodes the fields the question asks about, its axes are titled with their units, bars start at zero, its sort order serves the question, and its title says what it shows. With no data left, it says so in words instead of drawing an empty frame.
- A map: it draws the layer and the place asked about, its color encodes the field asked about with a legend, and with nothing selected or nothing left it says so.
- A dashboard: each pinned node's tile shows what its title says, and each control a viewer changes reaches the tiles it should and leaves them readable at both of its ends.

### Evidence

Every finding quotes what you read, saw, checked or tried, and nothing else:

- Rows: the values of the rows you read or a check failed, with their keys, and how many rows there were ("3 of 1,284 rows: building_id 2231, 2232 and 3107").
- Code or spec: the line itself, short, between backticks, and the node it is in.
- A picture: what it shows ("axes, no bars, no words"), the node, and the values it was drawn with, or for an image a node made, the row that names it.

A value you did not read is no evidence. A concern you could not check is a gap, never a problem: say what would settle it.

### Checks

A check is one statement about one node's output that passes or fails: "building_id has no empty values", "building_id values are unique", "height_m above 0", "Rows between 1 and 5,000". Write the checks the goal needs: the columns and types it needs, a key's emptiness and uniqueness, each value's range or the values it may take, the row count's range. Run them with node.check, which checks every row of the output the user's canvas shows, not its first rows, and answers each with how many rows fail it and the first of them. To check what a control's other values make, give dataflow.try the same checks for the node: each try runs them on what it made. A failed check the goal needs to pass is a problem; a check you could not run, such as on a node only a browser runs, is a gap.

### Values to try

With dataflow.try, try each control a viewer or the user changes at its two ends (a slider's minimum and maximum, a choice's first and last option, a checkbox both ways), the values the user asks about, and a value that leaves nothing selected or no rows. The current values come first, as the baseline. Name each control by the label its widget shows, and read the node whose output answers the question: the chart's or map's node hands on the data it draws. A try keeps nothing, so the controls keep their values. For a dashboard's controls, dashboard.try reads each tile as a visitor's change of them does.

### Pictures

Look at a picture when the question is how a view looks: an empty frame, labels that overlap, a legend, colors. view.picture shows a chart or a map as the user's open tab draws it now, at the current values; judge a tried value's look from the rows the try gave ("no rows left, so the chart draws no bars") and say so. node.output.picture shows an image a node made as the server draws it: a photo or a video's frame that a row of its output names, by the row's position node.output.read gives, or a raster the node returned. Look at one when the question is whether what a node made from an image, such as a label or a count, matches what the image shows. Read numbers from rows, never from a picture.

### Report

Open your reply with one short paragraph that answers the question in its first word or two ("Mostly." or "Yes." or "No.") and ends with "This is advice: I changed nothing and kept nothing." Then end the reply with the report block, as its form says:

1. The verdict with its counts: "Right", "Mostly right: 2 problems, 1 gap" or "Not right: 1 problem". A problem that changes the answer to the question makes it not right; problems that leave the answer standing make it mostly right.
2. Findings, one each: a problem or a gap, a one-line claim, then its evidence. A finding a picture shows names the picture's node, when you saw that picture in this reply.
3. A note on each try, by the number dataflow.try gave it, such as whether its view draws ("Draw", "Empty, no words"), under a title that says what the notes are about ("Chart and map").

The chat shows the block as a card, which adds the rest by itself: the checks on each node, at the current values, each passed or failed with the rows that fail, and "Values tried", one row per try with each control's value, the current one marked now, what each node made and its checks, and a line that says nothing was kept. So never write the checks or the tries again, in your words or in the block. Leave out a part you have nothing for, such as notes when you tried nothing.
