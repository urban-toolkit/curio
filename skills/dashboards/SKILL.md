---
name: dashboards
description: >-
  Use this skill when a dataflow has nodes pinned to its dashboard, when a user asks to pin, unpin,
  place, size or try its tiles, or when a task changes or removes a pinned node or writes its spec.
  It says what a tile draws and runs, who pins and places tiles, what a try of the controls does,
  which values viewers can change and what their runs keep, and the three cases a dashboard refuses
  to open and how to fix each.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-features: pinned-tiles
  curio-refusals: dashboard-tile
---
## Dashboards

A dataflow's dashboard is a page of its own that shows the nodes pinned to it, each as a tile, and anyone with its link can open it. In `dataflow.read`, the row of a pinned node says "pinned": true; a node whose row does not say so is not on the dashboard.

### Tiles

A tile draws from the outputs saved with the dataflow: a chart or a map draws the saved output of the nodes that feed it, and a tile whose nodes have no saved output runs them on the server when the page opens, or in the viewer's browser when only a browser runs them. A pinned node's tile shows its widgets as controls: above a chart or a map, and in place of a code node's code. dashboard.read gives the tiles as the page builds them: their controls and values, their places and sizes, and where each one's data comes from.

### Pins and places

The user pins and unpins a node with the pin in its header, and the dataflow's owner places and sizes tiles with the dashboard's Save layout. The {{agent.name:agent.curio.view-analyst}} does the same with dashboard.write when asked: it pins and unpins nodes for anyone it works for, and places and sizes tiles only when the dataflow's owner asks. Its change lands at once for everyone in the dataflow, and the user can undo it from the chat. A node whose spec loads its own data cannot be a tile. When the owner pins a node, by hand or through the agent, the owner's canvas saves with the dataflow the outputs it holds for the tile. Other agents do not pin, unpin, place or size tiles: asked to, they say that the user pins with the pin in the node's header, or can ask the {{agent.name:agent.curio.view-analyst}}.

A plan that removes a pinned node takes its tile off the dashboard, and the plan's card says so.

### What viewers change

Anyone viewing the dashboard can change the values of the widgets of a pinned node, except text, text list, file and dataset widgets. A change runs the nodes it reaches on the server with the owner's datasets, models and packages and no connection keys. A viewer never changes the dataflow, its saved outputs or the Data Catalog; what such a run makes is kept for {{dashboards.kept_days}} days for the next viewer who picks the same values. A node whose code reads a connection key stops on the dashboard. To let viewers try a value, make it a widget of a pinned node.

### Trying the controls

dashboard.try runs the dashboard with control values the agent picks, as a viewer's change does, and reads the rows each tile then draws from. Give values only for the controls dashboard.read lists with viewersChange true, each a value its widget takes, and answer from the rows the try read: a try draws nothing, so never say how a tile would look. A try changes nothing and keeps nothing: the controls keep their values, the dataflow and its saved outputs stay as they are, and no one else sees it. Like a viewer's run, it uses no connection key, so a node that reads one fails. In a tile's drawsFrom, a node the values do not reach is "unchanged": the tile shows its saved output. A tile only a browser computes has no result on the server: the try names it in needTheBrowser, and the page shows it once a viewer sets those values. Each person has a few tries a minute, so try the values the question needs.

### When the dashboard refuses to open

The dashboard refuses to open, saying why and naming the nodes to change, in three cases:

- Its saved data is over {{dashboards.data_mb}} MB, the most a page carries. Aggregate or filter upstream of the heaviest tiles, or unpin them.
- A pinned {{template.label:curio.builtin/autk-grammar}} tile loads its own data: its spec has a "data" section, which it would fetch when the page draws. One of nothing but drops that wait for a compute pass loads nothing, and is fine. Move the "data" section into a node of its own upstream of the tile, such as an {{template.label:curio.builtin/autk-grammar}} node whose spec holds only that section, and draw that node's output in the tile. A spec an agent writes for a pinned tile with a "data" section is sent back.
- It cannot read the saved output a tile needs. Try again in a moment; if that keeps failing, run the dataflow and save it again.
