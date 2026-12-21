---
name: interaction-edges
description: >-
  Use this skill when linking views so a selection in one shows in another, when a table or
  several views must show a selection, or when selections must be merged. It says when two views
  link directly by an Interaction edge and when a Data Pool goes between them, how a pool combines
  selections, how a chart shows the rows it receives as selected, and how a point or an interval
  selection matches rows.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: data-pool
  curio-features: interaction-edges
---
## Interactions

An edge of type: "Interaction" (in the Trill specification) carries selections between two visualizations, never data, and node code reads a selection through a selection tag, never through an edge. Link two visualizations directly when at least one of them is a {{template.label:curio.builtin/vis-vega}} or an {{template.label:curio.builtin/autk-grammar}} node: each of those highlights the rows the other one selects, and a {{template.label:curio.builtin/vis-vega}} node marks them in a column called "interacted", "1" for a selected row and "0" otherwise.

A selection goes on along a chain of linked visualizations: with a chart of units linked to a chart of readings, and the readings chart linked to a second chart of readings, a click on a unit lights its readings in both readings charts. Every visualization along the chain matches the selection of the one it was made in against its own rows, so a selection over key columns needs those columns in each of them. A chain goes on only through nodes that use the selections they receive, such as {{template.label:curio.builtin/vis-vega}} charts, {{template.label:curio.builtin/autk-grammar}} nodes and a {{template.label:curio.builtin/edit-features}}, so it stops at a {{template.label:curio.builtin/data-pool}} and at a {{template.label:curio.builtin/vis-simple}}: the pool takes only the selections made in the visualizations linked to it, and passes none of them on over its Interaction edges, and a {{template.label:curio.builtin/vis-simple}} passes on none of the selections it receives.

A visualization lights the latest selection that reaches it. A selection made or cleared in a visualization replaces what the visualizations linked straight to it lit. Further along a chain it replaces only that visualization's earlier selection, so a cleared selection, or a chart that draws again, leaves the selections the others made there. When an Interaction edge drawn or removed changes which selections reach a visualization, it lights the latest one that reaches it after the change.

A {{template.label:curio.builtin/data-pool}} goes between visualizations only when a {{template.label:curio.builtin/vis-simple}} must show the selection, when selections are merged (AND or OR), or when a {{template.label:curio.builtin/vis-vega}} chart colors its own selection through "interacted". Each visualization is then linked to the {{template.label:curio.builtin/data-pool}}, which marks the selected rows in its column "interacted", and the visualizations it feeds receive the marked rows. Two linked pools exchange no selection: each passes a row's mark to the rows of the other that the row's column "linked" lists by position.

A {{template.label:curio.builtin/data-pool}} starts at OVERWRITE, keeping the newest selection only. A plan or a node.create sets how the selections combine in the pool's "dataPool", shaped as a node's "metadata"."dataPool" in the Trill schema: "insideChart" combines the selects of one chart, and "betweenCharts" the latest selection of each chart linked to the pool. MERGE_AND keeps the rows every active selection picked, MERGE_OR the rows any of them picked, and OVERWRITE the newest selection's. So a pool that shows the rows selected in both charts has "betweenCharts": "MERGE_AND". A pool already on the canvas changes its modes through node.settings.write: its "dataPool" names each mode to pick, and a mode it leaves out stays.

A visualization shows a selection it receives through the column "interacted", and a chart shows its own through its selection's name. For example, this Vega-Lite specification defines a scatterplot with an interval selection that colors red the points it selects and the points another visualization selects.

```json
{ 
  "$schema": "{{vega.schema_url}}", 
  "params": [ {"name": "clickSelect", "select": "interval"} ], 
  "mark": { "type": "point", "cursor": "pointer" }, 
  "encoding": { 
    "x": {"field": "gt_65", "type": "quantitative"},
    "y": {"field": "mean", "type": "quantitative"},
    "opacity": {
        "condition": {"param": "clickSelect", "value": 0.7},
        "value": 0.3 
    }, 
    "color": {
      "condition": [
        {"param": "clickSelect", "empty": false, "value": "red"},
        {"test": "datum.interacted === '1'", "value": "red"}
      ],
      "value": "blue" }
  }
} 
```

A point selection over key columns matches rows by their values, so the two visualizations may read different rows that share those columns: a Vega-Lite point select with "fields": ["unit_id"], or an Autark map layer (the one with "isPick": true) or plot with "selectFields": ["unit_id"], whose table must come from the node's input. A point selection without them matches rows by position, so both visualizations must read the same rows in the same order; an interval selection matches by column name. A {{template.label:curio.builtin/vis-vega}} chart with several inputs sends and highlights rows of its first input only.

An agent's selection in a view (view.select) travels along the view's interaction edges as a person's does: in every tab, the views linked to it light the same rows, matched by the view's key field. node.output.read with selected: true reads its rows.

A {{template.label:curio.builtin/vis-simple}} playing a video or audio sends an interval on the column its "time_column" widget names ("t_s" by default), seconds from the file's start to where its player stands, and a linked view marks rows whose value there lies in it. Set the widget in a plan or a node.create, or with node.settings.write's widgets; clock times need seconds from a {{template.label:curio.builtin/python-computation}} node. An {{template.label:curio.builtin/autk-grammar}} map marks such a selection, or a chart's, on its first input table, on the layer with "isPick": true.

An {{template.label:curio.builtin/autk-grammar}} node of several views (maps and plots, each with an "id") has a dot per view with an "id" beside its own. An Interaction edge on a view's dot carries that view's selection alone and lights that view alone, and the node's "links" carry what the view receives on to the views they join; an edge on the node's own dot carries every view's selection to every view. A plan names a view by its id: "fromView" at the edge's "from" node, "toView" at its "to" node, on interaction edges only. A node of one view has its own dot alone, and a view without an "id" has no dot of its own. When the plan adds the Autark node, its intent names the ids its edges use.

A {{template.label:curio.builtin/edit-features}} node feeds the {{template.label:curio.builtin/autk-grammar}} map it edits on, and an Interaction edge links the two, so features picked on the map reach it. On a node of several views it edits the map whose dot the Interaction edge joins, else the node's first map. Its code, one `curio_edit_features(...)` call, is written by the node from its edits.

Nodes that can have interaction connection edge:

{{builtin.interaction}}
