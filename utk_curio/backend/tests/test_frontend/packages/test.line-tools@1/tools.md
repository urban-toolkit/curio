# Tools

What an agent is told of each tool of this package, one section per tool by its id.

## count

Count the rows of what a node gave. Params: {"nodeId": "..."}, the node, which defaults to the one this agent is attached to. Returns summary, a sentence for the user. It changes nothing.

## short-lines

Find the lines of a layer a map draws that are shorter than a length. Params, each optional: {"nodeId": "...", "layer": "...", "key": "...", "under": 5, "kind": "short", "from": 1}. nodeId is the map and defaults to the node this agent is attached to. Returns summary, a sentence for the user, and found, one row a line with its kind, short, or tiny for one under a tenth of the length, its id and its metres. It changes nothing.

### Native

Find the lines of a layer a map draws that are shorter than a length. nodeId is the map. Returns summary, a sentence for the user, and found, one row a line with its kind, short, or tiny for one under a tenth of the length, its id and its metres. It changes nothing.

### Parameters

- under: The length in metres, from 0.5 to 100. 5 when left out.

## drop-short

Take the lines of a layer a map draws that are shorter than a length out of it. Params: {"nodeId": "...", "layer": "...", "key": "...", "under": 5, "keep": ["<id>", ...]}, or {"nodeId": "...", "save": true}. nodeId is the map and defaults to the node this agent is attached to. Returns summary, for the user, left, the short lines kept, and next, what you do then, when there are more. The change lands at once, and the user can undo it from the chat.

### Native

Take the lines of a layer a map draws that are shorter than a length out of it. nodeId is the map. Returns summary, for the user, left, the short lines kept, and next, what you do then, when there are more. The change lands at once, and the user can undo it from the chat.

### Parameters

- keep: Lines to leave as they are, by their ids, up to 20.

## set-to-count

Set a widget of a node to how many rows the node gave. Params: {"nodeId": "...", "widget": "<name>"}. nodeId is the node and defaults to the one this agent is attached to. Returns summary, a sentence for the user. The change lands at once, and the user can undo it from the chat.

### Parameters

- widget: The widget of the node, by its name, one that takes a number.

## pick-short

Select the lines of a layer a map draws that are shorter than a length, for everyone in the dataflow. Params: {"nodeId": "...", "layer": "...", "key": "...", "under": 5}. nodeId is the map and defaults to the node this agent is attached to. Returns summary, a sentence for the user. The change lands at once, and the user can undo it from the chat.

## parameters

- under: The length in metres, from 0.5 to 100.
