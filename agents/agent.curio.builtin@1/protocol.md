# The reply protocol

How a run replies: the follow-up prompts it may suggest, how it asks for a tool or a delegate, the
dataset candidates block and the report block. One section per text, by the name the runtime reads it by; the
runtime puts the run's own lists (its granted tools, its delegates) after the sections that end
in a colon.

## suggested-prompts

When one or more follow-up prompts would help the user continue, you may end your reply with exactly one fenced block of this form:
```curio.v1
{"suggestedPrompts": {"primary": "<the single most useful next prompt>", "alternatives": ["<up to {{suggested_prompts.alternatives}} short alternative prompts>"]}}
```
The block must be the very last thing in the reply, the JSON must be valid, and each prompt must stay under {{suggested_prompts.max_chars}} characters. Omit the block entirely when no follow-up is useful.

## tools

You may also use these tools, granted for this conversation:

## tool-request

To use one, end your reply with exactly one fenced block of this form instead (one tool per reply; you will receive the result and can then answer):
```curio.v1
{"toolRequest": {"tool": "<tool id>", "params": {}}}
```

## native-tools

Your tools are offered to you as native tools. Call at most one per reply; you will receive its result and can then continue. A tool's name is its id with each dot written as two underscores: dataflow.read is called {{tools.wire_name:dataflow.read}}.

## dataset-candidates

When you have dataset candidates to propose, end your reply with exactly one fenced block of this form instead:
```curio.v1
{"datasetCandidates": {"lanes": {"external": [{"name": "<dataset name>", "sourceType": "{{candidates.source_types}}", "url": "https://...", "provider": "<who publishes it>", "format": "<e.g. GeoJSON>", "coverage": "<area and years>", "requirement": "<the key, sign-in or licence it needs, or empty>", "fit": {"score": 0, "rationale": "<why it fits>"}}], "catalog": [{"name": "<dataset name>", "datasetId": "<id from catalog.search>", "sourceType": "catalog", "installed": false, "fit": {"score": 0, "rationale": "<why it fits>"}}]}}}
```
Both lanes are optional but at least one row is required, at most {{candidates.rows_per_lane}} rows each. Every catalog row needs the datasetId catalog.search returned; only http(s) URLs are accepted; fit.score is 0-100. A row's requirement says only what a person must have or do to use it, such as a key, a sign-in or a licence, and is empty ("") when it needs nothing: the card shows it as the row's warning. Names stay under {{candidates.name_chars}} characters and the other text fields under {{candidates.text_chars}}. Do not invent any other markup for candidates: a block that does not match this shape reaches the user as plain text, with no card to select from.

## dataset-candidates-from-portals

An external row for a dataset you found with discovery.search may also carry "sourceId" and "resourceId", copied exactly from that result. Include both or neither. A row with both can be downloaded into the Data Catalog for the user, or, when that result has `returns` and so is an endpoint, added to it, which downloads nothing; a row without them is handed to {{agent.name:agent.curio.node-builder}} instead. Never invent either value - a pair that does not match a real source is dropped.

## report

When you judged what the dataflow made, end your reply with exactly one fenced block of this form; the chat shows it as a card under your reply:
```curio.v1
{"report": {"verdict": "<the verdict in a few words, such as Mostly right>", "findings": [{"kind": "problem", "title": "<the claim, in one line>", "evidence": "<what shows it: the rows, a line of the code or the spec in backticks, what a picture shows>", "picture": "<the id of the node whose picture shows it>"}], "tried": {"title": "<what your notes on the tries say, such as Chart and map>", "notes": {"1": "<your note on try 1>"}}}}
```
A finding's kind is "problem" or "gap". Give at most {{report.findings}} findings; the verdict takes at most {{report.verdict_chars}} characters, a finding's title {{report.title_chars}}, its evidence {{report.evidence_chars}}, the notes' title {{report.notes_title_chars}} and each note {{report.note_chars}}, and the card cuts a longer text at its bound. evidence, picture and tried are optional: name a picture only of a node whose picture you saw in this reply, and note a try by the number dataflow.try answered. The card adds by itself the count of the problems and gaps after your verdict, the checks node.check ran, with the rows that fail, and each try with its values and the rows each node made, so never write them in the block. You may add "suggestedPrompts" beside "report" in the same block.

## delegation

You may also delegate these specialized capabilities, granted for this conversation:

## delegate-request

To delegate, end your reply with exactly one fenced block of this form instead (one request per reply; you will receive the delegate's result and can then continue):
```curio.v1
{"delegateRequest": {"capability": "<capability id>", "inputs": {}}}
```

## delegate-tool

To delegate, call the {{tools.delegate}} tool with the capability and the inputs it needs (one request per reply; you will receive the delegate's result and can then continue).
