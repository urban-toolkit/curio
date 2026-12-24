---
name: network-fixes
description: >-
  Use this skill when a user asks whether the lines of a map join up, such as sidewalks, streets,
  trails or bike lanes: where they stop short, cross without meeting, run double or are cut off
  from the rest, or why no route passes between two of them, and when a user asks to mend them or
  to keep the result. It says what a sound network is, the five kinds of problem one can have and
  what mends each, how to check one with network.check and select what it finds with view.select,
  which places are no mistake, such as a path that ends at a wall or a bridge over a street, how to
  mend the others and save the network with network.fix, and what a person can mend with the Map
  Editor's own tools.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Networks of lines

### What a sound network is

A network is a layer of lines that something travels along: sidewalks, streets, trails, pipes. Where two of its lines meet, both hold a corner at that very point, a line's ends counting as corners. A route passes from one line to another only through a corner they share, so two lines can look joined on the map and not be.

### The five kinds of problem

![The five kinds of problem a check finds, each as it is and mended.](assets/kinds.png)

network.check finds five kinds of problem. Each has a name, the one you tell the user, and, in parentheses, its key in the tool's answer:

1. An end that stops short (`end`): one line's end lies within the tolerance of another line, not on it, and the two are joined nowhere within twice the tolerance of that end. Two ends that face each other count once. The missing piece mends it, drawn with both its ends on a corner.
2. A crossing with no shared corner (`crossing`): two lines cross and share no corner there, so no route turns from one to the other. A corner of both where they cross mends it.
3. An end on a line with no corner there (`touch`): it looks joined, and only the line that ends has a corner there, so no route passes. It counts once for the line ended on, however many end on it. A corner on that line at that very point mends it.
4. A line drawn twice (`duplicate`): a line runs along another all the way, within 1.5 metres of it, or within half the tolerance when that is less. The shorter is named, and its other places are left out while it is there. Removing the shorter mends it.
5. A part cut off from the rest (`part`): lines joined to each other and to nothing else, apart from the longest group, once the places above are mended. The line that joins it mends it, or its removal when it is a mistake.

openEnds counts the ends near no line but those they are joined to, which can be real dead ends or places where a line is missing. Those at the edge of the network are left out, since the data stops there.

### Checking

network.check reads the lines as their map draws them, with the edits its {{template.label:curio.builtin/edit-features}} holds now, before any run. It changes nothing.

- Name the map, or the {{template.label:curio.builtin/edit-features}} that feeds it, and the layer when the map draws several layers of lines.
- Start with a tolerance of 3 metres. Lower it where paths run close together, such as the two sides of a narrow alley: lines more than half the tolerance apart never count as a line drawn twice. Raise it, to 10 at most, for coarse data.
- An answer lists at most 100 problems, while its counts and linesInProblems are of the whole network. While next is a number, call again with from set to it, but only for places you name or fix: a selection needs no more than the first answer. kind lists one kind alone, by its key.
- Then select the lines with view.select, naming the node and the layer as you did in the check, with problems: the check's tolerance, its key when you gave one, and in kinds those the user asked for, or no kinds for every one. Curio finds the lines again itself, thousands of them too, so write no ids. Select in one call, since a selection replaces your last one there. For a few places alone, give the ids of their lines as values, on the map, in the view and the layer the answer names: those in line, to and lines, but not a part's to, which is only the line nearest to it. When selects is not the answer's key, use where on key with in for them. When selects is null, the layer takes no selection: name the first few lines, say how many there are, and say that the {{agent.name:agent.curio.node-builder}} can add "selectFields" with the key to the layer.
- Then say how many problems of each kind there are, in how many of the lines, at which tolerance, and that only the selection changed. Say which results were read: source "last" is the dataflow's last results, "saved" its saved output. Say when editsUnmatched is above 0, since a run skips that many edits, and when sharedIds is, since a selection or an edit by an id reaches every line that has it.

A later message no longer holds the answer, and the lines may have changed: check again before you name, select or fix any.

### When a problem is no mistake

A path can end at a door or a wall. Lines can cross on a bridge or in a tunnel and never meet. A part with atEdge true may go on outside the data. Two sidewalks can run a narrow alley apart. Tell these by:

- the lines' own values, such as a column that says bridge, tunnel or level: node.output.read finds the rows by their ids. It reads the last run, so a line drawn since is not there, and a value changed since reads as it was;
- the map, with view.picture, when it draws a photo or the buildings under the lines. The picture shows the map only as the user's open tab stands, so a place outside it, or too small in it, cannot be judged from it;
- what the user says of the place.

Name each place that is no mistake, and why. Where nothing tells, say so, select those lines alone, and ask the user to zoom in on them and ask again. When that is more than 20 places, name a few, say how many there are, and select their kinds with problems instead.

### Mending with network.fix

Each kind has its fix, with line and to as the check gives them:

1. An end that stops short: `snap`. The end moves onto the other line, to its nearest corner within the tolerance, else to the nearest place on it, which becomes a corner.
2. A crossing with no shared corner: `split`. One split cuts the two lines at every place they cross. The parts past the first are new lines, each with the whole line's values, its length among them, so a sum of lengths counts the line once for each part.
3. An end on a line with no corner there: `snap` with to alone, set to the check's line, the one the others end on. That line gets a corner at each end on it, and nothing moves.
4. A line drawn twice: `remove`.
5. A part cut off from the rest: `join`, when the piece between the two lines is missing, or `remove` with line and shorterThan, a little over the part's length, when the part is a mistake. Where nothing tells which, leave it and ask the user.

Ask for all of them in one call: the snaps, then the splits, the joins and the removals. A snap pulls back an end that went a little past a line, which a split would leave as a stub, and a line that an earlier fix removed takes no other. A call makes at most 50: with more, ask for the first 50 in that order, check again, since the lines and their ids have changed, and go on. After three such calls for one message, stop: select the lines of the places that are left with problems, say how many there are, and ask the user whether to go on.

In left, name each single place you leave and why, by one or two ids, however many lines a cut-off part has. A whole kind that the user asks you to leave stays out of the call: say in your answer how many places it has.

When one does not fit, none is made: change it as its reason says, or take it out, and ask for them all again. A join that is too far takes a larger tolerance, in a call of its own: 5 metres gives it 25, the longest there is. A line of several pieces cannot be cut: leave its crossing, and say so.

Your removals in a network, earlier calls' among them, may take 3 lines, or more while they stay within a tenth of its length. Name the others that should go, and say how the user removes them by hand.

Then check again, since the lines and their ids have changed, and select the lines of the places that are left with problems, or clear your selection when none is.

### Mending by hand

A person mends lines with the {{template.label:curio.builtin/edit-features}}'s own tools, on the map it feeds:

- An end that stops short: in Add, with Snap ends to corners on, draw a short line from that end to a corner of the other line. Where that line has no corner near, use Split on it there first, a Shape of Edit: both its parts then end where the user clicked.
- A line drawn twice: in Remove, pick the shorter with a click, and remove it.
- A part cut off from the rest: in Add, draw the line that is missing, each end on a corner. When the part is a mistake, pick its lines in Remove with a click, At a point or In a box, and remove them.

Each edit shows on the map at once and in the node's list, where the user can undo it or switch it off, and Commit edits runs the nodes below with it. A check reads the edits at once too, so check again after them.

These tools cannot give two lines one corner where they cross, or where one ends on the other: a Split falls where the user clicks, so two of them make two points. Never send the user there for a crossing with no shared corner or an end on a line with no corner there: offer network.fix, which gives both lines the one corner.

When editor is null, no {{template.label:curio.builtin/edit-features}} feeds the map: the user connects one between the node that gives the lines and the map, and links it to the map with an interaction edge.

### Keeping the result

- In another dataflow: Save output dataset, the database button in the {{template.label:curio.builtin/edit-features}}'s header, which network.fix turns on with save when the user asks. That saves nothing yet: from then on, each run of the node by the dataflow's owner saves its output in the owner's Data Catalog, and Add to project, in the Computed tab there, adds it to another dataflow. An invited editor's runs save nothing: the copy comes with the owner's next run.
- As a file: a {{template.label:curio.builtin/data-export}} node connected to the {{template.label:curio.builtin/edit-features}} writes the lines as GeoJSON, and its Download button saves the file.

### Without these tools

An agent that does not hold them says that the {{agent.name:agent.curio.network-fixer}} checks, mends and saves networks. One that writes a node's content writes edits of lines as the map-edits skill says.
