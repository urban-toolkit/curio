---
name: network-fixes
description: >-
  Use this skill when a user asks whether the lines of a map join up, such as sidewalks, streets,
  trails or bike lanes: where they stop short, cross without meeting, run double or are cut off
  from the rest, why no route passes between two of them, or how to mend them and keep the result.
  It says what a sound network is, how to check one with network.check and select what it finds
  with view.select, which places are no mistake, such as a path that ends at a wall or a bridge
  over a street, and what a person can mend with the Map Editor's own tools.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-asks: network, networks, topology, dangling, snap
---
## Networks of lines

### What a sound network is

A network is a layer of lines that something travels along: sidewalks, streets, trails, pipes. Where two of its lines meet, both hold a corner at that very point, a line's ends counting as corners. A route passes from one line to another only through a corner they share, so two lines can look joined on the map and not be.

network.check finds five kinds of problem:

- end: an end of one line stops short of another, within the tolerance of it. Two ends that face each other count once.
- crossing: two lines cross, with no corner of both there.
- touch: other lines end on a line that has no corner there. It counts once for that line, however many end on it.
- duplicate: a line runs along another all the way, within 1.5 metres of it, or within half the tolerance when that is less. The shorter is named, and its other places are left out while it is there.
- part: lines joined to each other and to nothing else, apart from the longest group, once the places above are mended.

openEnds counts the ends near no line, which can be real dead ends or places where a line is missing. Those at the edge of the network are left out, since the data stops there.

### Checking

network.check reads the lines as their map draws them, with the edits its {{template.label:curio.builtin/edit-features}} holds now, before any run. It changes nothing.

- Name the map, or the {{template.label:curio.builtin/edit-features}} that feeds it, and the layer when the map draws several layers of lines.
- Start with a tolerance of 3 metres. Lower it where paths run close together, such as the two sides of a narrow alley: lines more than half the tolerance apart are no duplicates. Raise it, to 10 at most, for coarse data.
- An answer lists at most 100 problems, while its counts and linesInProblems are of the whole network. While next is a number, call again with from set to it. kind lists one kind alone.
- Then select the lines with view.select, on the map, in the view and the layer the answer names. They are the ids in line, to and lines, but not a part's to, which is only the line nearest to it. A problem's lines stop at about 4,000 characters, and its count says how many there are: when that is more than it lists, say how many of them you selected. When selects is the answer's key, give them as values; when it is another column, use where on key with in. Name all of them in one call, since a selection replaces your last one there. When selects is null, the layer takes no selection: name the lines, and say that the {{agent.name:agent.curio.node-builder}} can add "selectFields" with the key to the layer.
- Then say how many problems of each kind there are, in how many of the lines, at which tolerance, and that only the selection changed. Say which results were read: source "own" is the user's own, "saved" the dataflow's saved output. Say when editsUnmatched is above 0, since a run skips that many edits, and when sharedIds is, since a selection or an edit by an id reaches every line that has it.

A later message no longer holds the answer, and the lines may have changed: check again before you name or select any.

### When a problem is no mistake

A path can end at a door or a wall. Lines can cross on a bridge or in a tunnel and never meet. A part with atEdge true may go on outside the data. Two sidewalks can run a narrow alley apart. Tell these by:

- the lines' own values, such as a column that says bridge, tunnel or level: node.output.read finds the rows by their ids. It reads the last run, so a line drawn since is not there, and a value changed since reads as it was;
- the map, with view.picture, when it draws a photo or the buildings under the lines. The picture shows the map only as the user's open tab stands, so a place outside it, or too small in it, cannot be judged from it;
- what the user says of the place.

Name each place that is no mistake, and why. Where nothing tells, say so, select those lines alone, and ask the user to zoom in on them and ask again.

### Mending by hand

A person mends lines with the {{template.label:curio.builtin/edit-features}}'s own tools, on the map it feeds:

- an end that stops short: in Add, with Snap ends to corners on, draw a short line from that end to a corner of the other line. Where that line has no corner near, use Split on it there first, a Shape of Edit: both its parts then end where the user clicked.
- a near-duplicate, or a cut-off part that is a mistake: in Remove, pick its lines with a click, At a point or In a box, and remove them.
- a cut-off part to keep: in Add, draw the line that is missing, each end on a corner.

Each edit shows on the map at once and in the node's list, where the user can undo it or switch it off, and Commit edits runs the nodes below with it. A check reads the edits at once too, so check again after them.

These tools cannot give two lines one corner where they cross or touch: a Split falls where the user clicks, so two of them make two points. Never send the user there for a crossing or a touch. Say instead that an analysis of routes splits the lines where they meet first, in a {{template.label:curio.builtin/python-computation}} node, which the {{agent.name:agent.curio.node-builder}} can write.

When editor is null, no {{template.label:curio.builtin/edit-features}} feeds the map: the user connects one between the node that gives the lines and the map, and links it to the map with an interaction edge.

### Keeping the result

- In another dataflow: Save output dataset, the database button in the {{template.label:curio.builtin/edit-features}}'s header. While it is on, each run of the node by the dataflow's owner saves its output in the owner's Data Catalog, and Add to project, in the Computed tab there, adds it to another dataflow. An invited editor's runs save nothing: the copy comes with the owner's next run.
- As a file: a {{template.label:curio.builtin/data-export}} node connected to the {{template.label:curio.builtin/edit-features}} writes the lines as GeoJSON, and its Download button saves the file.

### Without network.check

An agent that does not hold network.check says that the {{agent.name:agent.curio.view-analyst}} checks networks. One that writes a node's content writes edits of lines as the map-edits skill says.
