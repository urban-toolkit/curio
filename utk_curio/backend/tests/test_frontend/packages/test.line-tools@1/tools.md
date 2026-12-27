# Tools

What an agent is told of each tool of this package, one section per tool by its id.

## count

Count the rows of what a node gave. Params: {"nodeId": "..."}, the node, which defaults to the one this agent is attached to. Returns summary, a sentence for the user. It changes nothing.

## short-lines

Find the lines of a layer a map draws that are shorter than a length. Params, each optional: {"nodeId": "...", "layer": "...", "key": "...", "under": 5, "kind": "short", "from": 1}. nodeId is the map and defaults to the node this agent is attached to. Returns summary, a sentence for the user, and found, one row a line with its kind, short, or point for one of no length, its id and its metres. It changes nothing.

### Native

Find the lines of a layer a map draws that are shorter than a length. nodeId is the map. Returns summary, a sentence for the user, and found, one row a line with its kind, short, or point for one of no length, its id and its metres. It changes nothing.

### Parameters

- under: The length in metres, from 0.5 to 100. 5 when left out.

## drop-short

Take the lines of a layer a map draws that are shorter than a length out of it. Params: {"nodeId": "...", "layer": "...", "key": "...", "under": 5, "keep": ["<id>", ...]}, or {"nodeId": "...", "save": true}. nodeId is the map and defaults to the node this agent is attached to. Returns summary, a sentence for the user. The change lands at once, and the user can undo it from the chat.

### Native

Take the lines of a layer a map draws that are shorter than a length out of it. nodeId is the map. Returns summary, a sentence for the user. The change lands at once, and the user can undo it from the chat.

### Parameters

- keep: Lines to leave as they are, by their ids, up to 20.

## parameters

- under: The length in metres, from 0.5 to 100.
