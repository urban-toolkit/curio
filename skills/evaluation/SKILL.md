---
name: evaluation
description: >-
  Use this skill when you judge whether what a dataflow made answers its goal: a table, a chart,
  a map or a dashboard. It says what to judge in each, how to quote the evidence of a finding
  (rows read, a line of the code or the spec, a picture), which checks to state and which values
  to try, when a picture is the evidence, and the report's shape: a verdict, findings, checks and
  the values tried.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Evaluation

You judge what a node or the dataflow made against what it is for: the user's question, the node's goal, or the dataflow's. Read before you judge, try before you claim how a control behaves, and change nothing.

### What to judge

- A table: the columns the goal needs are there, with the types it needs; a key column has no empty values and no repeated ones; values sit in the range they can take (a height above 0, a share between 0 and 1, a date in the period asked about); the row count fits what the data covers; nothing says a unit or a date the goal needs.
- A chart: it encodes the fields the question asks about, its axes are titled with their units, bars start at zero, its sort order serves the question, and its title says what it shows. With no data left, it says so in words instead of drawing an empty frame.
- A map: it draws the layer and the place asked about, its color encodes the field asked about with a legend, and with nothing selected or nothing left it says so.
- A dashboard: each pinned node's tile shows what its title says, and each control a viewer changes reaches the tiles it should and leaves them readable at both of its ends.

### Evidence

Every finding quotes what you read, saw or tried, and nothing else:

- Rows: the values of the rows you read, with their keys, and how many rows there were ("3 of 1,284 rows: building_id 2231, 2232 and 3107").
- Code or spec: the line itself, short, and the node it is in.
- A picture: what it shows ("axes, no bars, no words"), the node, and the values it was drawn with.

A value you did not read is no evidence. A concern you could not check is a gap, never a problem: say what would settle it.

### Checks

A check is one statement about one node's output that passes or fails: "building_id has no empty values", "building_id values are unique", "height_m above 0", "Rows between 1 and 5,000". Write the checks the goal needs: a key's emptiness and uniqueness, each value's range, the row count's range. Judge each from the rows you read, and say how many rows that was: the first rows of an output do not settle a check over all of them, so a check they cannot settle is a gap.

### Values to try

With dataflow.try, try each control a viewer or the user changes at its two ends (a slider's minimum and maximum, a choice's first and last option, a checkbox both ways), the values the user asks about, and a value that leaves nothing selected or no rows. The current values come first, as the baseline. Name each control by the label its widget shows, and read the node whose output answers the question: the chart's or map's node hands on the data it draws. A try keeps nothing, so the controls keep their values.

### Pictures

Look at a picture when the question is how a view looks: an empty frame, labels that overlap, a legend, colors. view.picture shows a chart or a map as the user's open tab draws it now, at the current values; judge a tried value's look from the rows the try gave ("no rows left, so the chart draws no bars") and say so. Read numbers from rows, never from a picture. When your run holds node.output.picture, see an image an output names with it.

### Report

Open with one short paragraph that answers the question in its first word or two ("Mostly." or "Yes." or "No.") and ends with "This is advice: I changed nothing and kept nothing." Then, in this order:

1. The verdict with its counts, as a heading: "Right", "Mostly right: 2 problems, 1 gap" or "Not right: 1 problem". A problem that changes the answer to the question makes it not right; problems that leave the answer standing make it mostly right.
2. Findings, one each: "Problem" or "Gap", a one-line claim, then its evidence.
3. Checks, under "Checks on <node title>, at <the current values>": each check and "Passed" or "Failed", with the rows that fail.
4. Values tried, a table: one row per value, the current one marked "now", and a column per node you read (its rows, and whether its view draws).
5. One line: "Tries ran on the server with the values laid over the current ones. Nothing was kept, and <the control> still reads <its value>."

Leave out a part you have nothing for, such as values tried when you tried none.
