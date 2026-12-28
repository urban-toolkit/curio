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

network.check finds five kinds of problem. Each has a name, the one you tell the user, and, in parentheses, its key, which stays in your calls:

1. An end that stops short (`end`): one line's end lies within the tolerance of another line, not on it, and the two are joined nowhere within twice the tolerance of that end. Two ends that face each other count once. The missing piece mends it, drawn with both its ends on a corner.
2. A crossing with no shared corner (`crossing`): two lines cross and share no corner there, so no route turns from one to the other. A corner of both where they cross mends it.
3. An end on a line with no corner there (`touch`): it looks joined, and only the line that ends has a corner there, so no route passes. It counts once for the line ended on, however many end on it. A corner on that line at that very point mends it.
4. A line drawn twice (`duplicate`): a line runs along another all the way, within 1.5 metres of it, or within half the tolerance when that is less. The shorter is named, and its other places are left out while it is there. Removing the shorter mends it.
5. A part cut off from the rest (`part`): lines joined to each other and to nothing else, apart from the longest group, once the places above are mended. The line that joins it mends it, or its removal when it is a mistake.

The check also counts the ends near no line but those they are joined to, which can be real dead ends or places where a line is missing. Those at the edge of the network are left out, since the data stops there.

### Checking

network.check reads the lines as their map draws them, with the edits its {{template.label:curio.builtin/edit-features}} holds now, before any run. It changes nothing.

- Name the map, or the {{template.label:curio.builtin/edit-features}} that feeds it, and the layer when the map draws several layers of lines.
- Start with a tolerance of 3 metres. Lower it where paths run close together, such as the two sides of a narrow alley: lines more than half the tolerance apart never count as a line drawn twice. Raise it, to 10 at most, for coarse data.
- An answer lists at most 100 problems, while its summary counts the whole network. While next is a number, call again with from set to it, but only for places you name or fix: a selection needs no more than the first answer. kind lists one kind alone, by its key.
- Then select the lines with view.select, naming the node and the layer as you did in the check, with problems: the check's tolerance, its key when you gave one, and in kinds those the user asked for, or no kinds for every one. Curio finds the lines again, thousands of them too, so write no ids. Select in one call, since a selection replaces your last one there. For a few places alone, give the ids of their lines as values, on the map, in the view and the layer the answer names: those in line, to and lines, but not a part's to, which is only the line nearest to it. When selects is not the answer's key, use where on key with in for them. When selects is null, the layer takes no selection: name the first few lines, say how many there are, and say that the {{agent.name:agent.curio.node-builder}} can add "selectFields" with the key to the layer.
- Then tell the user all that summary says, and that only the selection changed. It is the one part of the answer written to them: its numbers stand as they are, none counted off the problems listed.

A later message no longer holds the answer, and the lines may have changed: check again before you name, select or fix any.

### When a problem is no mistake

A path can end at a door or a wall. Lines can cross on a bridge or in a tunnel and never meet: the check sets aside what OpenStreetMap's columns layer, level, bridge and tunnel tell, and you judge lines with other columns, or none. A part that reaches the edge of the data may go on outside it. Two sidewalks can run a narrow alley apart. Tell these by:

- the lines' own values: a problem's notes in the check's answer hold the first few of them in words, such as a note, and node.output.read finds the rest, in the rows of the lines' ids. It reads the last run, so nothing drawn or changed since. A street's name, an address or a date explains nothing;
- the map, with view.picture, when it draws a photo or the buildings under the lines. The picture is of the user's open tab, so judge no place outside it, or too small in it;
- what the user says of the place.

Name each place that is no mistake, and why. Where nothing tells, say so, select those lines alone, and ask the user to zoom in on them and ask again. When that is more than 20 places, name a few, say that there are more, and select their kinds with problems instead.

### Mending with network.fix

Make one call with kinds, the keys of the kinds asked for: Curio mends every place of them itself, on the lines as each fix leaves them, and you write no ids. A call with fixes asks for them one by one instead, with line and to as the check gives them. Each kind has its fix:

1. An end that stops short: `snap`. The end moves onto the other line, to its nearest corner within the tolerance, else to the nearest place on it, which becomes a corner.
2. A crossing with no shared corner: `split`. One split cuts the two lines at every place they cross. The parts past the first are new lines, each with the whole line's values, its length among them, so a sum of lengths counts the line once for each part.
3. An end on a line with no corner there: `snap` with to alone, set to the check's to, the line the others end on. That line gets a corner at each end on it, and nothing moves.
4. A line drawn twice: `remove`.
5. A part cut off from the rest: `join`, when the piece between the two lines is missing, or `remove` with line and shorterThan, a little over the part's length, when the part is a mistake. Where nothing tells which, leave it and ask the user.

A part goes with fixes, since a join or a removal is a choice, and so does a single place the user names. When one of them does not fit, none is made: change it as its reason says, or take it out, and ask for them all again. A join that is too far takes a larger tolerance, in a call of its own: 5 metres gives it 25, the longest there is.

In left, name each single place you leave and why, by one or two ids, however many lines a cut-off part has. A whole kind that the user asks you to leave stays out of kinds. So does one with more than 20 places to leave, the most that left takes: mend its mistakes with fixes.

In the answer to kinds, summary is written for the user: tell them all of it, its numbers as they stand. next, what you do now, and left, the places you left, by the ids their lines have now, are for you alone. A place that cannot be mended stays, and summary says why. Your removals in a network, earlier calls' among them, may take 3 lines, or more while they stay within a tenth of its length: say how the user removes the others by hand. A call stops at 250 fixes: when next says to, ask the user whether to go on. Once they say so, make the same call again, its left the places your last change there says are left as they are.

A call with kinds needs no check after it: select the lines of the places that are left with problems and their kinds, or clear your selection when none is.

### Mending by hand

A person mends lines with the {{template.label:curio.builtin/edit-features}}'s own tools, on the map it feeds:

- An end that stops short: in Add, with Snap ends to corners on, draw a short line from that end to a corner of the other line. Where that line has no corner near, use Split on it there first, a Shape of Edit: both its parts then end where the user clicked.
- A line drawn twice: in Remove, pick the shorter with a click, and remove it.
- A part cut off from the rest: in Add, draw the line that is missing, each end on a corner. When the part is a mistake, pick its lines in Remove with a click, At a point or In a box, and remove them.

Each edit shows on the map at once and in the node's list, where the user can undo it or switch it off, and Commit edits runs the nodes below with it. A check reads the edits at once too, so check again after them.

These tools cannot give two lines one corner where they cross, or where one ends on the other: a Split falls where the user clicks, so two of them make two points. Never send the user there for a crossing with no shared corner or an end on a line with no corner there: offer network.fix, which gives both lines the one corner.

When editor is null, no {{template.label:curio.builtin/edit-features}} feeds the map: the {{agent.name:agent.curio.node-builder}} can add one, fed the lines, and the user connects it to the map and links them with an interaction edge.

### Keeping the result

- In another dataflow: Save output dataset, the database button in the {{template.label:curio.builtin/edit-features}}'s header, which network.fix turns on with save when the user asks. That saves nothing yet: from then on, each run of the node by the dataflow's owner saves its output in the owner's Data Catalog, and Add to project, in the Computed tab there, adds it to another dataflow. An invited editor's runs save nothing: the copy comes with the owner's next run.
- As a file: a {{template.label:curio.builtin/data-export}} node connected to the {{template.label:curio.builtin/edit-features}} writes the lines as GeoJSON, and its Download button saves the file.

### Without these tools

An agent that does not hold them says that the {{agent.name:agent.curio.network-fixer}} checks, mends and saves networks. One that writes a node's content writes edits of lines as the map-edits skill says.
