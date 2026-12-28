# Messages

What the runtime tells a model about what the model wrote: a tool call it does
not run, a change it makes to the dataflow or does not, an install it proposes
for the user's review, a plan, a request, code or a document it sends back for
another attempt, and the notes a next attempt is given. One section per message, by the id the check reads it
by. A `{name}` is a value the check fills when it says the message, such as a
node's id or the problems it found; a section names each value its check
gives, and only those.

A feature's own words are not here, even when a run reads them later: a
node's error in a run, the run journal's reason, a probe's verdict, a card or a
chat record stays with its feature. A line a chat keeps for the agents, which
they read again as their own words or as what came of the person's act, is
here: a Dataset Finder's line when no card shows its candidates, and what
comes of a pick on its card.

## tool-round.plan-fence

put the plan in a ```curio.v1 fenced block as the VERY LAST thing in your reply (not ```json)

## tool-round.plan-invalid-native

[plan validation] Your dataflowPlan was invalid and was NOT shown to the user. Fix exactly these problems and call {plan_tool} with the COMPLETE corrected plan (all nodes and edges):
{listed}

## tool-round.plan-invalid

[plan validation] Your dataflowPlan block was invalid and was NOT shown to the user. Fix exactly these problems and resend the COMPLETE corrected block (all nodes and edges, same fence syntax):
{listed}

## tool-round.tool-fence

put the request in a ```curio.v1 fenced block as the VERY LAST thing in your reply (not ```json, and with no text after it)

## tool-round.tool-invalid-native

[tool validation] Your request was invalid and was NOT shown to the user. Fix exactly these problems and call the tool with the COMPLETE corrected arguments:
{listed}

## tool-round.tool-invalid

[tool validation] Your request block was invalid and was NOT shown to the user. Fix exactly these problems and resend the COMPLETE corrected block (same fence syntax):
{listed}

## tool-round.not-granted

tool {tool} is not granted for this run

## tool-round.egress-spent

the egress budget is exhausted ({calls} web calls per run): report what you verified so far

## tool-round.not-available

tool {tool} is not available

## tool-round.result-left-out

{call}: its result was left out to fit the model's context window; make the call again if you still need it

## tool-round.not-run

not run: one tool call per reply, and this reply's first call was the one run. Call this one again on its own if you still need it.

## tool-round.no-such-tool

there is no tool named {name}

## tool-round.invalid-call

invalid call, not run. Fix exactly these problems and call it again:
{listed}

## tool-round.call-as-text

the call was written into the reply as text, in the model's own call syntax, which runs nothing and is never shown

## tool-round.empty-reply

your last reply was empty, with no text and no call: answer the user, or make the call you meant

## tool-round.made-again

not made again: this turn made this same call already, and nothing has changed since, so what it made is in the dataflow, or waits for the user's review. Answer the user, or make another call

## tool-round.checked-again

not run again: this turn asked this already and nothing changed since, so its result above still holds, and it changed nothing in the dataflow. Answer the user, or make another call

## package-tool.unknown-params

not run: {tool} takes {keys}, not {unknown}

## package-tool.missing-params

not run: {tool} needs {missing}

## package-tool.bad-param

not run: {name} does not fit what {tool} takes there, {schema}

## package-tool.bad-entries

not run: {name} holds entries that do not fit what {tool} takes of each, {schema}. Counted from 1, they are {numbers}.

## package-tool.no-output

{node} has no output on the server yet, so {tool} has nothing to read. Tell the user to run it, then call this tool again.

## package-tool.browser-output

only a browser runs {node}, so the server holds no output of it that {tool} can read. Give nodeId, a node that runs on the server.

## package-tool.output-changed

{node} gave something else while you worked, so nothing changed: call this tool again

## package-tool.raised

{tool}, of the package {package}, stopped on an error of its own, so it gave no answer and changed nothing. The error: {why}. Go on without this tool, and tell the user what its error says.

## package-tool.no-answer

{tool}, of the package {package}, gave what is no answer of a tool, so nothing changed: {why}. Go on without this tool, and tell the user what is wrong with what it gave.

## package-tool.too-much

{tool}, of the package {package}, answered more than the {megabytes} MB an answer may hold, so nothing changed. Go on without this tool, and tell the user.

## package-tool.out-of-time

{tool} took more than the {seconds} s a tool may run, so it was stopped and nothing changed. Tell the user, who can give it fewer rows, such as those of a smaller area, in the node that makes them.

## package-tool.out-of-memory

{tool} needed more memory than a tool may use, so it was stopped and nothing changed. Tell the user, who can give it fewer rows, such as those of a smaller area, in the node that makes them.

## package-tool.ended

{tool}, of the package {package}, ended without an answer, so nothing changed. Go on without this tool, and tell the user.

## package-tool.not-run

{tool} could not run just now (status {status}); try again in a moment

## package-tool.save-alone

not run: save goes with nothing but where the call works, and this call gives {others} too. Call {tool} with save alone, or without it.

## package-tool.outside

nothing changed: {tool}, of the package {package}, gave a change of something else than this call names: {why}. Go on without this tool, and tell the user.

## package-tool.id-taken

a line it adds takes the id {id}, which another line has

## package-tool.no-shape

the shape it gives {id} is no line with a length

## package-tool.other-settings

its settings hold {others}, and the settings of a node are {settings}

## package-tool.settings-not-taken

nothing changed: {node} does not take the settings that {tool} gave it. {why}

## package-tool.called-in-an-earlier-turn

[This turn called {tool} with {call}. It found {later}. No row it listed is kept here, and what it read may have changed since: call {tool} again before you name, select or change any.]

## tools.result-truncated

…[truncated: result exceeded the tool output bound]

## tools.example-key-invalid

params.key must be an example's key; call examples.read with no key to list the keys

## tools.dir-names-invalid

params.dirNames must be a non-empty list of package dirName strings

## tools.scenarios-no-account

no account is signed in to this run, so there is no Scenario Catalog to search

## tools.goals-shortened

node goals shortened to fit this graph's bound

## tools.lineage-left-out

the nodes each copy was copied from (copiedFrom) left out to fit this graph's bound; node.read gives a node's

## tools.goals-left-out

node goals left out to fit this graph's bound; node.read gives a node's goal

## tools.datasets-shortened

the dataflow's datasets cut to their ids to fit this graph's bound

## tools.values-left-out

node widgets, selection tags and settings left out to fit this graph's bound; node.read gives a node's

## tools.nodes-left-out

the nodes past this graph's bound left out, as many as nodesElided says; the edges name each, and node.read gives one

## mint.no-saved-spec

no saved project spec is available

## tools.unknown-read-tool

unknown read tool {tool_id}

## tools.tool-failed

tool failed: {exc}

## tools.egress-refused

refused by the egress policy

## tools.url-required

params.url must be a non-empty URL string

## tools.endpoint-unreachable

the endpoint is unreachable: {exc}

## tools.request-past-deadline

the request ran past its deadline with no answer in time; asking again later may get one

## tools.query-required

params.q must be a non-empty query string

## tools.search-not-configured

web search is not configured for this deployment: CURIO_SEARCH_URL (--agent-search-url) must be an http or https URL with {q} where the query goes - verify direct URLs with web.fetch instead

## tools.search-provider-failed

the search provider could not be reached, or broke off its answer: search again later, or read a page you know with web.fetch

## tools.search-provider-empty

the search provider answered HTTP {status} with an empty answer, not search results: search again later, or read a page you know with web.fetch

## tools.search-provider-not-json

the search provider answered HTTP {status} with a page that is not JSON, not search results: search again later, or read a page you know with web.fetch

## tools.search-provider-error

the search provider answered HTTP {status}, not search results: search again later, or read a page you know with web.fetch

## tools.no-node-id

no nodeId given and this agent is not attached to a node

## tools.node-not-in-spec

node {node_id} not found in the dataflow

## tools.node-history-none

the saved dataflow holds no history of node {node_id}: no run of it or edit to it is recorded yet

## tools.node-history-no-entry

node {node_id} has no history entry {entry_id}: call node.history.read without entryId to list its entries

## skills.not-listed

{name} is not one of this run's skills; skill.read loads one of these: {names}

## skills.already-loaded

the skill {name} is already in this conversation: follow its instructions above instead of loading it again

## skills.no-such-file

the skill {name} has no file {path}; its files are: {files}

## skills.file-already-read

{path} of the skill {name} is already in this conversation, above

## skills.handed-with-a-view

this chat now holds the skills of node {node_id}'s view that it did not hold, as skill.read loads them: {names}

## skill-picture.taken

{path} of the skill {name} is a picture, {width} × {height} pixels, and it comes with this result

## skill-picture.not-sent

no picture was sent: the model's server refused a request that carried a picture, so the rest of this turn sends none. The text of the skill {name} may say what {path} shows

## skill-picture.text-instead

this model takes no pictures, so no picture was sent. The text of the skill {name} may say what {path} shows

## skill-picture.withheld

not run: no picture can be sent in this turn, since the model's server refused a request that carried one. The text of the skill {name} may say what {path} shows

## skill-picture.too-large

no picture: {path} of the skill {name} is too large. A skill's picture is at most {side} pixels on a side and {bytes} bytes. The skill's text may say what it shows

## skill-picture.no-picture

no picture: {path} of the skill {name} is not a whole PNG or JPEG file, whatever its name says. The skill's text may say what it shows

## mint.dataset-id-required

params.datasetId must be a non-empty dataset id string

## mint.dataset-not-in-catalog

dataset {dataset_id} is not in this project's Data Catalog: propose only ids from catalog.search results

## mint.data-catalog-unavailable

the Data Catalog is unavailable: {exc}

## mint.dataset-already-installed

dataset {title} is already installed in this project: tell the user instead of proposing

## mint.dataset-install-proposed

proposal {proposal_id} created to install dataset {name}; it awaits the user's explicit review: do NOT assume it was installed

## mint.loader-write-waits-for-the-owner

the loader was not written: it reads {datasets}, which this dataflow does not hold, and only {owner}, who owns the dataflow, adds datasets to it. Curio asked {owner} to add them, and the loader waits for that review: once they are added, Solve this node in the loader's chat builds it. Tell the user so, and do NOT write the loader again

## mint.loader-create-waits-for-the-owner

the loader was not created: it reads {datasets}, which this dataflow does not hold, and only {owner}, who owns the dataflow, adds datasets to it. Curio asked {owner} to add them: once they are added, the loader can be created. Tell the user so, and do NOT create it again

## mint.package-miss-hint

use the dirName that follows 'package' in the parentheses that end its line of the 'Installed but NOT enlisted in this project' list

## mint.package-miss-hint-catalog

or a dirName from packages.catalog results

## mint.dir-name-required

params.dirName must be a non-empty package dirName string

## mint.nodes-catalog-unavailable

the Nodes Catalog is unavailable: {exc}

## mint.package-ambiguous-major

package {dir_name} names more than one major in the Nodes Catalog; propose exactly one of: {candidates}

## mint.package-not-in-catalog

package {dir_name} is not in the Nodes Catalog: {hint}

## mint.package-built-in

package {name} is built-in: always present, never proposed; tell the user it is already available

## mint.package-already-installed

package {name} is already installed in this project: tell the user instead of proposing

## mint.package-install-proposed

proposal {proposal_id} created to install package {name}; it awaits the user's explicit review through the package install dialog: do NOT assume it was installed

## mint.new-template-where-source

its source file {source}

## mint.draft-justification-required

the review needs your reasoning: this draft adds the new node type{s} {names}, so the build request needs a "justification" beside "mode" that names the closest existing templates you considered and why each is inadequate

## mint.draft-justification-too-long

the justification is {length} characters and the review card shows at most {max_chars}: name the closest existing templates and why each is inadequate, briefly

## mint.template-registry-unavailable

the node template registry is unavailable: {exc}

## mint.draft-template-duplicates

the new template {template_id} matches the existing template {twin_id} ({twin_label}): that is reuse territory. Use {twin_id} instead of a new node type; when it cannot do the job, give the new template a label no existing template has, and say in the justification why {twin_id} is inadequate

## mint.new-template-ungrounded

the new template {template_id}, {where}: {refusal}

## mint.draft-request-invalid

invalid build request: {exc}

## mint.draft-build-unavailable

the package build service failed to start: {exc}

## mint.draft-build-incomplete

the package build did not complete (phase {phase}): {details}. Revise the draft and request package.draft.apply again

## mint.draft-proposed

proposal {proposal_id} created: {summary} (artifact {digest}…). It awaits the user's explicit review of the diff, dependencies, and preview: do NOT claim the package or its nodes exist until the user applies it

## mint.no-conversation

changes and proposals need a persistent conversation; this attachment has none

## mint.no-proposal-flow

no proposal flow exists for tool {tool}

## mint.plan-params-invalid

your dataflowPlan was invalid: fix exactly these problems and resend the complete corrected request:
{listed}

## mint.content-required

params.content must be a non-empty string

## mint.no-code-to-start-from

the {label} template comes with no code of its own to start from: give the node's whole content in params.content

## mint.content-object-for-code

params.content is a JSON {json_type}, but a {label} node holds {engine} code: send the code itself in params.content, as one string. Only a chart's or a map's node takes a JSON document as its content.

## mint.content-too-large

params.content exceeds the content size bound

## mint.content-references

{problems}
Nothing was written. A value another node gives arrives on the input circle its edge reaches (input_0, input_1, ...): read it there, since a widget's chip names only a widget of this node. Otherwise use a widget or selection tag this node has, or ask the user to add one in the node's Widgets tab. A new widget also comes with the code its node's Solve writes, which declares it, or with a plan's or node.create's "widgets". A scenario chip goes in the spec of the chart or map that draws it.

## mint.content-references-no-widgets

{problems}
Nothing was written. A {label} node has no Widgets tab: it holds no widgets, so its code reads none. A value another node gives arrives on the input circle its edge reaches (input_0, input_1, ...): read it there, or write the value in the code. A scenario chip goes in the spec of the chart or map that draws it.

## mint.create-references

{problems}
No node was added. Declare in "widgets" each widget the code reads, and read a value another node gives from one of the template's input circles (input_0, input_1, ...), which the nodes in "inputs" feed in their order. A scenario chip goes in the spec of the chart or map that draws it.

## mint.create-references-no-widgets

{problems}
No node was added. A {label} node has no Widgets tab: it holds no widgets, so its code reads none. Read a value another node gives from one of the template's input circles (input_0, input_1, ...), which the nodes in "inputs" feed in their order, or write the value in the code. A scenario chip goes in the spec of the chart or map that draws it.

## mint.inputs-invalid

params.inputs must list the ids of the nodes that feed the new one, in the order of its input circles, such as ["<node id>"]: leave it out when you cannot tell which feed it

## mint.input-unknown

params.inputs[{i}] {node_id} is no node of this dataflow: give the node's id, as dataflow.read lists it

## mint.inputs-none-taken

params.inputs: a {label} node takes no input: leave inputs out

## mint.inputs-too-many

params.inputs: a {label} node takes at most {most} and you gave {count}: give no more than that, or first add a step that joins them and give that one

## mint.input-hands-nothing-on

params.inputs[{i}]: {source} hands nothing on, so it feeds no node: give the node that gives the data, such as the one that feeds {source}

## mint.input-not-read

params.inputs[{i}]: {source} hands on {hands}, and a {label} node reads {reads}: give a node that hands on one of those, or first add a step that turns what {source} gives into one

## change.content-written

node {node_id} now holds your code, for everyone in the dataflow; the user can undo it from this chat. Summarize the change in one or two sentences, and do NOT restate the code

## change.settings-written

the settings of node {node_id} changed as you gave them, for everyone in the dataflow; the user can undo it from this chat

## change.settings-runs-by-itself

Run stale nodes automatically is on in this dataflow, so the user's tab runs node {node_id} and the nodes below it again by itself: tell the user they update on their own, and do not ask them to run node {node_id} or the nodes below it.

## change.settings-waits-for-a-run

{why}, so node {node_id} and the nodes below it are stale: they wait for the node's Run or for Run All.

## change.settings-auto-run-off

Run stale nodes automatically is off in this dataflow

## change.settings-no-tab-runs-it

Run stale nodes automatically is on in this dataflow, but no open tab of the user's runs nodes by itself

## change.settings-guest-tab

a guest's tab runs nodes only when asked

## change.dashboard-written

the dashboard changed as you gave it, for everyone in the dataflow; the user can undo it from this chat: {tiles}

## change.selection-written

{view} holds this selection now, for everyone in the dataflow; it can be undone from this chat: {lines}

## change.selection-cleared

{view} holds no agent's selection now, for everyone in the dataflow; that can be undone from this chat: {lines}

## change.network-fixed

{summary}, labelled {by} in its list, for everyone in the dataflow; each can be undone from this chat, or all at once: {titles}. Before this change, {before}; after it, {after}.{more}

## change.network-saved

{summary}, for everyone in the dataflow; it can be undone from this chat. Nothing is saved yet: from the next one on, {saves}

## change.node-added

a new {label} node, {node_id}, is on the canvas, for everyone in the dataflow; the user can undo it from this chat

## change.node-input

{source} feeds its {circle}

## change.node-fed

It is connected already: {inputs}. Say so in your reply

## change.node-not-fed

Nothing feeds its {circles} yet: say in your reply which node the user connects there

## change.node-empty-data

Its {widgets} holds no dataset yet: give it one, or say in your reply that the user picks one there

## change.node-own-code

It starts from the code its template comes with, which you change when the user asked for something else:
{code}

## change.node-input-lost

{gone} was removed as the node landed, so that connection was not drawn: tell the user

## change.plan-landed

the plan is on the canvas, for everyone in the dataflow; the user can undo it from this chat: {result}

## change.plan-no-widgets

None of its new nodes holds a widget.

## change.plan-widgets

Its new nodes hold these widgets and no others: {widgets}.

## change.changed-meanwhile

node {node_id} took other code while you worked, so it keeps that code and nothing changed: read it again and write from what it holds now

## change.widget-taken-meanwhile

node {node_id} took a widget named {widget} while you worked, so it keeps that widget and nothing changed: read it again, and write code that reads that widget instead of declaring it

## change.node-removed-meanwhile

node {node_id} was removed while you worked, so nothing changed: read the dataflow again and write from what it holds now

## change.widget-gone-meanwhile

node {node_id} no longer holds the widget {widget}, so nothing changed: read the node again and set what it holds now

## change.turn-stopped

the turn was stopped before this change was made, so nothing changed

## change.person-editing

{name} is editing a node this change touches, so nothing changed: tell the user, who can ask again once {name} is done

## change.plan-victim-changed

a node the plan removes ({label}) changed after you read it, so nothing changed: read the dataflow again and plan from what it holds now

## change.plan-closes-a-cycle

a connection the plan draws would now close a cycle ({cycle}) through one drawn after you read the dataflow, so nothing changed: read the dataflow again and plan from what it holds now

## change.plan-scenario-taken

the scenario {name} the plan saves takes a name or a node of a scenario saved after you read the dataflow, so nothing changed: read the dataflow again and plan from what it holds now

## change.plan-scenario-gone

the scenario {name} the plan puts nodes in was removed after you read the dataflow, so nothing changed: read the dataflow again and plan from what it holds now

## change.plan-circle-taken

the circle {handle} of {target} that the plan connects to holds a connection drawn after you read the dataflow, so nothing changed: read the dataflow again and plan from what it holds now

## change.plan-stopped

someone removed {gone} while the plan landed, so the plan stopped there: {left} did not land, and what landed before stays. Tell the user what was left undone; they can undo the plan from this chat, or ask you again.

## change.plan-target-removed

someone removed {gone} before the plan could join it, so nothing changed: read the dataflow again and plan from what it holds now

## change.plan-set-joined

{name} joined the set {set}, whose outcomes it feeds.

## change.plan-set-joined-new-node

{name} joined the set {set}, whose outcomes it feeds: one new node in it holds no code yet, so the set's outcomes show nothing of it until Solve writes that code. Tell the user so.

## change.plan-set-joined-new-nodes

{name} joined the set {set}, whose outcomes it feeds: {count} new nodes in it hold no code yet, so the set's outcomes show nothing of it until Solve writes their code. Tell the user so.

## change.plan-set-joined-unfed

{name} joined the set {set}, but feeds none of its outcomes now.

## change.plan-took

It took {nodes}, on the canvas already, into the box of {scenario}; each keeps its code and connections.

## change.scenario-duplicated

the scenario {original} is copied as {name} ({scenario_id}), for everyone in the dataflow; the user can undo it from this chat. Its nodes, each copy's id by its original's: {nodes}. Its connections, each copy's id by its original's: {edges}. {feeds} Plan the changes in the copy with these ids

## change.scenario-feeds

{name} feeds these nodes outside every box, and no others, counting none it reaches only through another scenario's box: {nodes}.

## change.scenario-feeds-none

{name} feeds no node outside every box, counting none it reaches only through another scenario's box, so it has no shared outcomes.

## change.scenario-gone

the scenario {name}, or a node of it, went after you read the dataflow, so nothing changed: read the dataflow again and copy what it holds now

## mint.widgets-not-placeable

params.widgets: a {label} node cannot hold widgets; a widget is placed in a node's code or spec

## mint.widgets-not-declared

params.widgets: a {label} node holds only its template's widgets ({widgets}), which it reads itself; any other widget ({others}) is placed in a node's code or spec

## mint.widgets-not-held

params.widgets: a {label} node holds no widgets: it has no Widgets tab, so no one could change a widget's value there. Put the widget on a step of its own: a node of a type that holds widgets, whose code places it and changes the rows on their way into or out of this node

## mint.starter-is-content

params.content: a {label} node starts from its template's own content, which a node.create does not replace. Leave content empty, and put the values it shows in params.widgets, under the names of its template's widgets: {widgets}

## mint.appearance-invalid

params.appearance: {exc}

## mint.specialist-no-conversation

specialist {coord} is not installed and this attachment has no conversation to carry an install proposal: ask the user to install it

## mint.specialist-install-proposed

specialist {coord} is not installed in this project; an Install proposal ({proposal_id}) awaits the user's explicit review: do NOT assume it was installed or that the delegate ran

## plan.fanin-existing-note

(plus {existing_count} existing connection{s})

## plan.fanin-no-inputs

target {label} ({node_type}) accepts no inputs: remove the edge{s} from {src_list}

## plan.fanin-single-input

target {label} ({node_type}) accepts 1 input but the plan wires {total}{existing_note}: wire {src_list} into one node that takes several inputs (a code step that combines them), and connect that node to the target

## plan.fanin-too-many-inputs

target {label} ({node_type}) accepts at most {max_inputs} inputs but the plan wires {total}{existing_note}: reduce the fan-in

## plan.handle-invalid

edges[{i}].toHandle {handle}: this node's inputs are {circles}

## plan.circle-taken

edges[{i}].toHandle {handle}: the connection {edge} from {source} holds that circle of {target}, and a circle takes one connection: remove that connection in removeEdges, or name a free circle: {free}

## plan.circle-named-twice

edges[{i}].toHandle {handle}: edges[{j}] names that circle of {target} too, and a circle takes one connection: name a free circle for one of them: {free}

## plan.no-conversation

a plan needs a persistent conversation

## plan.nodes-carry-content

plan nodes must not carry content: plans describe intent; node content is generated and validated per node after creation. Remove the content from: {content_refs}

## plan.node-problem

plan node {ref}: {problem}

## plan.revision-targets-invalid

the plan's revision targets are invalid:

## plan.widgets-scenarios-invalid

the plan's widgets or scenarios are invalid:

## plan.fanin-invalid

the plan wires invalid fan-in:

## plan.node-settings-invalid

the plan's node settings are invalid:

## plan.remove-node-unknown

removeNodes: {node_id} is not a node in the saved dataflow; use real node ids (dataflow.read shows them)

## plan.remove-edge-unknown

removeEdges: {edge_id} is not an edge in the saved dataflow

## plan.edge-endpoint-unknown

edges[{i}].{label} {endpoint} is neither a plan ref nor an existing node id

## plan.interaction-edges-invalid

the plan wires invalid interaction edges:

## plan.interaction-views-invalid

the plan names views its interaction edges cannot join:

## plan.data-edges-invalid

the plan draws data connections that would carry nothing:

## plan.edge-hands-nothing-on

edges[{i}] {source} → {target}: {source} hands nothing on, so it feeds no node: connect {target} to the node that gives the data, such as the one that feeds {source}

## plan.edge-not-read

edges[{i}] {source} → {target}: {source} hands on {hands}, and {target} reads {reads}: connect a node that hands on one of those, or put a step between them that turns what {source} gives into one

## plan.edge-closes-cycle

edge {source} → {target} closes a cycle: {cycle}

## plan.creates-cycle

the plan creates a cycle in the dataflow (data edges must form a DAG):

## plan.cycle-remedy

remove one data edge of the loop, or, where it should carry selections between two views, make that edge "kind": "interaction"

## data-pool.not-object

{where} must be an object, such as {"betweenCharts": "MERGE_AND"}

## data-pool.unknown-keys

{where} has keys a Data Pool does not: {unknown} (it has {setting_keys})

## data-pool.not-a-mode

{where} must be one of {modes}; got {value}, which a Data Pool reads as {default}

## data-pool.not-a-pool

{where}: a {label} node has no conflict modes; only a Data Pool node takes {key}

## simple-vis.not-object

{where} must be an object, such as {"imageColumn": "overlay_url"}

## simple-vis.unknown-keys

{where} has keys a Simple View does not: {unknown} (it has {setting_keys})

## simple-vis.image-column-empty

{where} must name a column, such as "overlay_url"; got {value}, which a Simple View reads as every image column

## simple-vis.not-a-view

{where}: a {label} node has no image column; only a Simple View node takes {key}

## node-settings.unknown-params

params has keys node.settings.write does not take: {unknown} (it takes {keys})

## node-settings.nothing-given

params names no setting to change: give {keys}

## node-settings.widgets-not-map

{where} must map each widget's name to its new value, such as {"combine": "max"}

## node-settings.unknown-widget

{where}: the {label} node has no widget named {widget}; it has {widgets}

## node-settings.changes-nothing

params changes nothing: the {label} node already has {settings}

## node-settings.join-widgets

{where}: a Spatial Join keeps its operation and output in its widgets operation and output: set them by name in widgets in a plan or a node.create, such as {"name": "operation", "type": "choice", "value": "within"}

## plan.widgets-not-placeable

plan node {ref} ({label}) cannot hold widgets: a widget is placed in a node's code or spec

## plan.widgets-not-declared

plan node {ref} ({label}) holds only its template's widgets ({widgets}), which it reads itself; any other widget ({others}) is placed in a node's code or spec

## plan.widgets-not-held

plan node {ref} ({label}) holds no widgets: a {label} node has no Widgets tab, so no one could change a widget's value there. Put the widget on a step of its own: a node of a type that holds widgets, whose code places it and changes the rows on their way into or out of {ref}, with the connection it takes over moved onto it

## plan.scenario-name-taken

scenarios[{index}] {name}: the dataflow already has a scenario named {held}: each scenario needs its own name

## plan.scenario-member-unknown

scenarios[{index}] {name}: {member} is neither a ref of this plan nor an existing node id (dataflow.read shows them)

## plan.scenario-member-taken

scenarios[{index}] {name}: {member} is already in the scenario {owner}: a node belongs to one scenario

## plan.scenario-member-shared

scenarios[{index}] {name}: {member} is in the shared context or outcomes of {scenarios}: a node other scenarios list there stays outside every box

## plan.scenario-sets-many

scenarios[{index}] {name} feeds the shared outcomes of the sets {sets}, and a scenario joins one set: connect its nodes to the outcomes of one of them only

## plan.scenario-unknown

scenarios[{index}].scenario {scenario} names no one scenario of the dataflow; name one by its id or its name: {scenarios}

## plan.scenario-added-twice

scenarios[{index}].scenario {scenario} names {name}, which an earlier entry adds nodes to: give them all in one entry

## acquire.source-and-resource-required

a download needs both a sourceId and a resourceId

## acquire.unknown-source

there is no Discovery Catalog source {source_id} here; this deployment connects to {known}

## acquire.source-offers-no-downloads

{name} does not offer downloads

## acquire.storage-source-not-offered

{name} is a storage source; add its resources from its page in the Discovery Catalog

## acquire.service-source-not-offered

{name} downloads for an area set on its page in the Discovery Catalog

## acquire.model-source-not-datasets

{name} adds models to the Model Catalog, not datasets

## acquire.already-held

{title} is already in the user's Data Catalog from this resource - tell them instead of proposing a second copy

## acquire.credential-required

{exc} - ask the user to add the {secret_id} token in API Settings{help}. Never ask them to paste it to you.

## acquire.describe-failed

{name} could not describe {resource_id}: {exc}

## acquire.no-download

{name} has no download of {resource_id}: {reason}

## acquire.format-not-offered

that resource is not offered as {fmt}; it offers {offered}

## acquire.format-not-offered-none

nothing this catalog can ingest

## acquire.proposed

proposal {proposal_id} created to download {name} from {source}; it awaits the user's explicit review - do NOT assume it was downloaded

## acquire.proposed-endpoint

proposal {proposal_id} created to add the endpoint {name} from {source} to the Data Catalog, which downloads nothing; it awaits the user's explicit review - do NOT assume it was added

## acquire.applied

Applied: {name} is in your Data Catalog.

## acquire.applied-on-its-way

Applied: {name} is downloading into your Data Catalog.

## request.not-object

toolRequest must be an object

## request.tool-not-an-id

toolRequest.tool must be a tool id like node.create

## request.params-not-object

toolRequest.params must be an object

## request.content-too-long

{where} is {count} chars (max {proposal_content_max_chars})

## request.params-rest-too-big

the params other than {where} are {rest_bytes} bytes (max {max_bytes}): put the code in {where}, not in other fields

## request.params-too-big

toolRequest.params is {params_bytes} bytes (max {budget})

## request.notes-too-big

params.notes is {notes_bytes} bytes (max {max_bytes}): give at most {max_notes} notes, each a finding in a few sentences

## request.params-beside-notes-too-big

the params other than params.notes are {rest_bytes} bytes (max {max_bytes}): keep dirName and reason short, and put the findings in params.notes

## request.values-too-big

{lists} are {values_bytes} bytes together (max {max_bytes}): give fewer values, or name the rows by where or top

## request.params-beside-values-too-big

the params other than {lists} are {rest_bytes} bytes (max {max_bytes}): keep nodeId, view, layer and the column short

## request.checks-too-big

{lists} are {values_bytes} bytes together (max {max_bytes}): give fewer checks, or fewer values to an among check

## request.params-beside-checks-too-big

the params other than {lists} are {rest_bytes} bytes (max {max_bytes}): keep the node ids and the values tried short

## request.fixes-too-big

{lists} are {values_bytes} bytes together (max {max_bytes}): give fewer fixes, or fewer places left

## request.params-beside-fixes-too-big

the params other than {lists} are {rest_bytes} bytes (max {max_bytes}): keep nodeId, layer and key short

## request.lists-too-big

{lists} are {values_bytes} bytes together (max {max_bytes}): give fewer entries

## request.params-beside-lists-too-big

the params other than {lists} are {rest_bytes} bytes (max {max_bytes}): keep them short

## plan.field-not-string

{where} must be a string

## plan.field-empty

{where} must not be empty

## plan.field-too-long

{where} is {count} chars (max {max_chars})

## plan.removal-not-list

{key} must be a list of ids

## plan.removal-too-many

{key} has {count} entries (max {max_entries})

## plan.removal-duplicate

{key}[{i}] duplicates {entry}

## plan.not-object

dataflowPlan must be an object

## plan.changes-nothing

the plan changes nothing: add nodes, add edges (existing node ids allowed), make scenarios, or remove nodes/edges

## plan.too-many-nodes

nodes has {count} entries (max {max_nodes})

## plan.ref-reused

{where}.ref {ref} is used by an earlier node: refs must be unique

## plan.title-reused

{where}.title {title} reads as the title of {first}: give each node a title of its own, so the plan's card and the canvas tell them apart; two nodes in different scenarios may share one

## plan.titles-taken

the plan's new nodes read as nodes of the dataflow:

## plan.title-taken

{where}.title {title} reads as the name of the dataflow's node {node}: rename this new node; name that node in removeNodes only when this plan replaces it

## plan.node-content-not-string

{where}.content must be a string

## plan.node-content-too-long

{where}.content is {count} chars (max {proposal_content_max_chars})

## plan.edges-not-list

edges must be a list

## plan.too-many-edges

edges has {count} entries (max {max_edges})

## plan.edge-endpoint-removed

{where}.{label} references {value}, which this plan removes

## plan.edge-kind-unknown

{where}.kind {kind_raw} is not one of {plan_edge_kinds}

## plan.interaction-edge-to-handle

{where}: an interaction edge has no input circle: drop toHandle

## plan.data-edge-view

{where}: a data edge carries data to a node's input, never one view's selection: drop fromView and toView, or make it an interaction edge

## plan.edge-to-itself

{where} connects {src} to itself

## plan.edge-duplicate

{where} duplicates an earlier {src}→{dst} {kind} edge{on_handle}

## plan.interaction-edge-duplicate

{where} duplicates an earlier {src}→{dst} interaction edge on the same views (fromView {from_view}, toView {to_view})

## plan.too-big-with-copies

with its copies the plan has {nodes} nodes and {edges} edges (max {max_nodes} and {max_edges})

## plan.block-not-json

the block is not valid JSON: {exc}

## request.block-not-json

the block is not valid JSON: {exc}

## request.delegate-not-object

the delegate request must be an object

## request.delegate-capability-not-an-id

capability must be a capability id like node.content.generate

## request.delegate-inputs-not-object

inputs must be an object

## request.delegate-inputs-not-json

inputs is not JSON-serializable: {exc}

## request.delegate-inputs-too-big

inputs is {size} bytes (max {budget})

## request.params-not-json

toolRequest.params is not JSON-serializable: {exc}

## plan.node-not-object

{where} must be an object

## plan.edge-not-object

{where} must be an object

## scenario.nodes-missing

{where}.nodes must list the scenario's nodes: refs of this plan or existing node ids

## scenario.too-many-nodes

{where}.nodes has {count} entries (max {members_max})

## scenario.member-removed

{here} {member} is a node this plan removes

## scenario.member-taken

{here} {member} is already in the scenario {owner}: a node belongs to one scenario

## scenario.copies-missing

{where}.copies must name a ref for the copy of each node of {name}: {skeleton}

## scenario.copies-incomplete

{where}.copies names no copy for {missing}

## scenario.copies-extra

{where}.copies names {extra}, which {name} does not hold

## scenario.copy-ref-taken

{here} {ref} is already a ref of this plan: a copy needs a ref of its own

## scenario.values-not-map

{where}.values must map a copy's ref to its widget values

## scenario.values-not-a-copy

{here}: {ref} is not a copy this duplicate makes ({original_of})

## scenario.values-not-widget-map

{here} must map widget names to values

## scenario.values-unknown-widget

{here}.{name}: the node has no widget named {widget}{widgets_it_has}

## scenario.values-widgets-it-has

(it has {widgets})

## scenario.duplicate-unknown

{where}.duplicateOf {source_name} names no scenario earlier in this list

## scenario.duplicate-outside-plan

{where}: {source_name} holds {outside}, which is not a node this plan adds; a duplicate copies the nodes this plan adds, and scenario.duplicate copies a scenario on the canvas

## scenario.not-list

scenarios must be a list of scenarios

## scenario.too-many

scenarios has {count} entries (max {scenarios_max})

## scenario.not-object

{where} must be an object

## scenario.unknown-keys

{where} has keys a scenario does not: {unknown} (a scenario has {scenario_keys})

## scenario.name-taken

{where}.name {name} names an earlier scenario: each scenario needs its own name

## scenario.selection-or-duplicate

{where} must give either nodes (a selection) or duplicateOf (a duplicate)

## scenario.color-format

{where}.color {color} is not a #RRGGBB color

## scenario.values-need-copies

{where}.values needs copies: the refs the copies take

## scenario.addition-keys

{where} names a scenario on the canvas, so it takes scenario and nodes alone, not {extra}, which a new scenario takes

## scenario.added-twice

{where}.scenario {scenario} names a scenario an earlier entry adds nodes to: give them all in one entry

## scenario-duplicate.unknown-params

scenario.duplicate takes no {unknown}: it takes {keys}

## scenario-duplicate.scenario-missing

scenario must name the scenario to copy, by its id or its name; the dataflow's scenarios: {scenarios}

## scenario-duplicate.unknown

{scenario} names no scenario of the dataflow; its scenarios: {scenarios}

## scenario-duplicate.name-ambiguous

{scenario} is the name of several scenarios ({scenarios}): name the one to copy by its id

## scenario-duplicate.no-nodes

the scenario {name} holds no node on the canvas, so there is nothing to copy

## scenario-duplicate.name-invalid

name must be 1 to {name_max} characters, or left out for "Scenario N"

## scenario-duplicate.name-taken

the dataflow already has a scenario named {held}, so the copy cannot be named {name}: give it a name of its own, or leave name out

## scenario-duplicate.values-not-map

values must map a node of the scenario, by its id, to its widget values: {"<node id>": {"<widget name>": <value>}}

## scenario-duplicate.values-not-a-member

{where}: {node_id} is not a node of the scenario {name}, whose nodes are {members}

## widget.value-not-json

{where} is not a JSON value

## widget.value-too-long

{where} is {count} chars as JSON (max {value_max_chars})

## widget.options-not-object

{where} must be an object

## widget.options-unknown-keys

{where} has keys a widget's options do not: {unknown} (they are {option_keys})

## widget.choices-shape

{where}.choices must be a list of up to {choices_max} texts, or, for a dataset widget an input picks, an object of up to {choices_max} values of that input, each with the id of the dataset it picks

## widget.picked-by-shape

{where}.pickedBy must be a text naming an input circle, such as input_0, or a key of the dict on it, such as input_0.camera

## widget.picked

{where}: {widget} is picked by {by}, and a run reads no other value: leave this one out, and set what the node on that input returns

## widget.picked-by-widgets

{where}: {widget} of {node} is picked by {by}, from {source}: change {widgets} there instead (node {source_id})

## widget.picked-by-a-node

{where}: {widget} of {node} is picked by {by}, from {source}: change what that node returns instead (node {source_id})

## widget.picked-by-no-node

{where}: {widget} of {node} is picked by {by}, and no node is connected to that input: connect one that returns one of its choices there: {choices}

## widget.display-choice

{where}.display must be one of {choice_displays}

## widget.not-a-choice

{where} must be one of the {widget} widget's choices: {choices}; got {value}

## widget.template-choices

{where}: {widget} is the template's {kind} widget, and the node keeps its type and its choices, {choices}: write it with type {kind}, no other choices, and a value among them

## widget.template-bounds

{where}: {widget} is the template's {kind} widget, and the node keeps its type and its bounds ({bounds}): write it with type {kind}, no other min, max or step, and a value within them

## widget.template-type

{where}: {widget} is the template's {kind} widget, and the node keeps its type: write it with type {kind}

## widget.option-not-number

{where}.{key} must be a number

## widget.units-shape

{where}.units must be a text of up to {units_max_chars} chars

## widget.not-object

{where} must be an object

## widget.unknown-keys

{where} has keys a widget does not: {unknown} (a widget has {widget_keys})

## widget.label-shape

{where}.label must be a text of up to {text_max_chars} chars

## widget.not-list

{where} must be a list of widgets

## widget.too-many

{where} has {count} widgets (max {max_widgets})

## widget.field-not-text

{where}.{key} must be a text

## document.not-json

the document is not valid JSON: {exc}

## document.vega-not-object

a Vega-Lite document must be a JSON object

## document.vega-inputs-geometry

{where} reads {column}, a geometry column, but the dataset {inputs_dataset} stacks its inputs' rows without their geometry; a view that draws it reads one input's own dataset, input_0 for the first circle, input_1 for the second

## document.vega-unknown-field

{where} reads {field}, which is not a column of this node's input; available columns: {available} (plus {added}, added by Curio)

## document.vega-schema-mismatch

{error}: the document does not match the Vega-Lite schema

## document.autk-not-object

an Autark grammar document must be a JSON object

## document.autk-wrong-type

{where}: expected {types}, not {given}

## document.autk-one-of

one of {choices}

## document.autk-barred-value

{where}: "{key}" cannot be {value}

## document.root-name

the document

## document.autk-runs-nothing

the document has nothing for Autark to run; it must be {shape}

## document.autk-map-no-layers

"{where}.{layers}" is empty, and a map with no layers and no basemap renders nothing

## document.autk-shape-fallback

an Autark grammar JSON document

## document.vega-shape

a Vega-Lite JSON document: {"$schema": "{schema_url}", "mark": …, "encoding": …}. Do NOT include a "data" block: Curio injects this node's input as the data at render time; with several inputs, "data" names an input's dataset as the vega-lite-starter skill says

## document.json-shape

a JSON document

## document.no-document

there is no document here at all{reply}; this node's content must be {shape}

## document.no-document-reply

(the reply was {reply})

## document.prose-not-document

the reply is prose, not a document ({reply}…); this node's content must be {shape}

## document.refused

document refused: this node's content is a {what} document and it does not validate: {detail}. Fix exactly that and return the whole document; nothing is written to the node until it validates.

## document.autk-shape

an Autark grammar JSON document, such as the map {"map": {"{layers}": [{example_layer}]}}, where "{first}" is this node's first input. A document names at least one of {families}; a plot needs {plot_fields}; a compute pass needs {compute_fields}, plus {compute_one_of}{render_pass}; a loader is {"data": [{"type": "{source_type}", ...}]}

## document.autk-shape-render

, or, as "type": "render", {fields}

## result-shape.consumer-no-output

the code returned no output (None), which downstream node {label} cannot accept (it declares {declared}): return the data this node produces, or, if it cannot be produced (its source cannot be read, or its inputs cannot be joined), say so in one line instead of returning code

## result-shape.consumer-type-mismatch

the output type {output_data_type} is not accepted by downstream node {label} (declares {declared})

## context.content-truncated

…[truncated: content exceeds the context bound]

## result-shape.null

the code ran and produced {count} row{s}, but every sampled value of {named} is NULL: the result has rows and no data in them

## result-shape.null-inputs

Its inputs were: {described}

## result-shape.null-advice

A join that matched nothing with how="left" (or a fill) does exactly this: compare the key columns' VALUES, not their names, and join on columns whose values are the same kind of thing. Never keep rows of nulls, fabricate values, or let a join that matched nothing stand so the dataflow can proceed. If these inputs cannot be joined, say so in one line and return no code.

## result-shape.empty

the code ran but produced an EMPTY result: 0 rows{of}

## result-shape.empty-out-of

out of a {output_data_type}

## result-shape.empty-inputs

Its inputs were NOT empty: {described}

## result-shape.empty-advice

A join, merge or filter matched nothing: compare the key columns' VALUES, not their names, since two columns can both look like an id and describe different things (a community-area number is not a census tract id). Either join on columns whose values are the same kind of thing, or, if they cannot be joined, say so in one line with no code.

## result-shape.empty-render

the document is valid and its last render drew NOTHING: {message}

## result-shape.empty-render-inputs

This node's input holds: {described}

## result-shape.empty-render-advice

Encode fields that exist and hold values, and remove any filter or scale domain that excludes every row; return the whole document.

## result-shape.absent

the code ran and returned NO output{typed}: a node must return the data it produces, and nothing downstream can read an absent output

## result-shape.absent-typed

(the sandbox typed it {output_type})

## result-shape.absent-conclusion

Your code says: {conclusion}. If that is your conclusion, return that sentence as your whole answer, with no code at all, and it is recorded as this node's honest outcome

## result-shape.absent-decline

If this node cannot produce its data (its source cannot be read, or its inputs cannot be joined), say so in one line with no code, and it is recorded as this node's honest outcome

## result-shape.absent-given

What you were given: {described}

## input-contract.refused

input contract refused: {count} inputs reach this node on one circle, so `{circle}` is a LIST of them in order: {body}. Your code used `{used}`: a list has no attribute {attribute_name}. Read the input you need by its index ({chips}, ...): `{circle}` alone is the list itself.

## topology.edit-features-other-node

edges[{i}]: an interaction edge joins the {editor_type} node to an {map_type} map it feeds, and to no other node; {other} is {other_type}: use a data edge

## topology.edit-features-not-fed

edges[{i}]: an interaction edge joins the {editor_type} node to an {map_type} map it feeds, and {editor} does not feed {other}: add a data edge from {editor} to {other}, or link {editor} to the map it feeds

## topology.interaction-edge-refused

edges[{i}]: an interaction edge links two views when one of them highlights what it receives ({highlighters}), or links a view ({views}) or a {pool_names} to a {pool_names}; {offender} is {offender_type}: use a data edge, or end the interaction edge at a view that highlights or at a {pool_names}

## topology.view-not-on-views

edges[{i}].{field} {view}: {endpoint} is {node_type}, which has no view of its own to name; only an Autark node of several views has a dot per view: drop {field}

## topology.view-on-one-view

edges[{i}].{field} {view}: {endpoint} draws one view, which its own dot carries: drop {field}

## topology.view-unknown

edges[{i}].{field} {view}: no map or plot of {endpoint} has this id; its views with ids are {views}

## topology.view-no-ids

edges[{i}].{field} {view}: no map or plot of {endpoint} has an id; name the view by its id in the node's document, or drop {field}

## grounding.unrequested-dataset

{read_at}: loads the Data Catalog dataset {dataset}, but the user asked for {asked}; load the dataset the user asked for, or ask the user before using another one

## grounding.unrequested-file

{read_at}: a file the dataflow's nodes read, but the user asked for {asked}; load the dataset the user asked for, or ask the user before using this file in its place

## grounding.picks-left-out

this code does not load {left}, which the user picked for this loader; load every dataset the user picked for it, each by its id

## grounding.not-in-catalog

{call}({literal}) (line {line}): not a {kind} in this project's Data Catalog: use the id of a catalog.search row

## grounding.not-tied-to-the-loader

{read_at}: loads {dataset} ({title}), a dataset of the Data Catalog that this dataflow does not hold, that neither this loader's goal nor the dataflow's task names, and that nobody picked for this loader, whose Dataset Finder found nothing to pick; load a dataset of the dataflow, one the goal or the task names, or one picked for this loader, or say in one line which source this loader needs

## grounding.not-tied-to-the-picked-loader

{read_at}: loads {dataset} ({title}), a dataset of the Data Catalog that this dataflow does not hold, that neither this loader's goal nor the dataflow's task names, and that is not the source the user picked for this loader; load that source, and beside it only a dataset of the dataflow or one the goal or the task names

## grounding.not-tied-to-the-named-loader

{read_at}: loads {dataset} ({title}), a dataset of the Data Catalog that this loader does not name: its Data widget or its goal names {named}, and no other dataset may stand in for it; load {named}, or say in one line which source this loader needs

## grounding.path-from-prefix

{where}: the file name is composed at run time from a prefix; write the complete path as one literal so it can be grounded

## grounding.local-file-unseen

{where}: a local file Curio cannot see; the user gave no such path and no Data Catalog dataset resolves to it

## grounding.local-file-no-node-reads

{where}: a local file Curio cannot see; the user gave no such path, no node of the dataflow reads it by its whole path and no Data Catalog dataset resolves to it

## grounding.local-file-missing

{where}: a run of this code found no file there, though the dataflow names this path; the user gave no such path and no Data Catalog dataset resolves to it

## grounding.file-not-tied-to-the-loader

{where}: a file the dataflow's nodes read, which nobody gave this loader as its source; load the source the user picked for this loader or the dataset it names, or say in one line which source this loader needs

## grounding.url-unverified-no-probe

{where}: not verified this run and no probe is available; only a URL the runtime has verified may be fetched

## grounding.url-400

answered 400, so the endpoint exists but this request shape is wrong; check the parameters

## grounding.egress-refused-detail

refused by the egress policy ({detail})

## grounding.url-unchecked

could not be checked

## grounding.url-unverified

{where}: {why}. Only a URL the runtime verified may be fetched

## grounding.list-more

and {count} more

## grounding.unknown-function

{name} (line {line}): Curio gives node code no {name}, and this code neither defines nor imports one; the functions {engine} code has: {has}

## grounding.function-not-in-engine

{name} (line {line}): {engine} code has no {name}, only {engines} code does; the functions {engine} code has: {has}

## grounding.item-computed

{call} (line {line}): write its {argument} as a string in the call, such as {call}("<{argument}>"), since Curio reads {reads} from the code before the node runs

## grounding.model-none-added

none added

## grounding.model-added

added: {names}

## grounding.secret-saved

saved: {names}

## grounding.model-unknown

{call}({item}) (line {line}): no model {item} among this account's models ({models}); load one of those, or ask the user to add it with Add in the Model Catalog

## grounding.secret-none-saved

none saved

## grounding.secret-unknown

{call}({item}) (line {line}): no connection key named {item} ({saved}): save one in API Settings, API keys, then keep the call as written

## grounding.import-not-reachable

import {name} (line {line}): {name} is a module of the package {package}, and only these nodes import it: {nodes}

## grounding.import-package-not-added

import {name} (line {line}): {name} is a module of the package {package}, which this account has not added; once the user adds it, these nodes import it: {nodes}

## grounding.import-package-version

import {name} (line {line}): {name} is a module of the package {package} at version {version}, as the catalog has it, and this account's copy of that package does not ship it; only nodes of the catalog's copy import it: {nodes}

## grounding.code-refused

code refused, {count} problem{s} with what it calls or imports:

## grounding.code-change

Change the code as each one says; no data source is missing.

## grounding.credential-literal

{name} (line {line}): a credential literal in node code; save it as a connection key (API Settings, API keys) and write curio_secret("<name>") instead; a key value is never written into a node

## grounding.no-source

no grounded source: this data-loading node opens no file and fetches no URL, and data invented inline is fabricated evidence unless the user typed those values in this conversation or asked for synthetic data

## grounding.values-not-typed

{values}: values the user did not type in this conversation, which the node did not hold either (a number the node holds is its own only as many times as the node holds it); write only the values the user gave, as typed, or ask the user for the rest

## grounding.values-generated

{calls}: values made up in the code (drawn at random, faked or made as a sample dataset), which no source gives and the user did not ask for; keep only what the node loads and what the code computes from it (to keep a random part of the loaded rows, use DataFrame.sample), or ask the user whether they want synthetic data

## grounding.refused

source grounding refused: {count} ungrounded source{s}:

## grounding.allowed-user-path

a path the user typed in this conversation

## grounding.allowed-dataflow-path

a path a node of the dataflow reads, written the same way

## grounding.allowed-user-values

values the user typed in this conversation, as typed, added to the values the node holds

## grounding.allowed

Allowed sources: {sources}.

## grounding.never-invent

Never invent a filename, never assume a file exists, never write a URL from memory. If no source can be grounded, ask the user for a path or URL instead of writing the code.

## grounding.url-answered

answered {status}

## grounding.egress-refused

refused by the egress policy

## grounding.candidates-pending

dataset candidates are shown to the user to choose from: do not add a node in this turn; end your reply by asking the user to select and confirm a source, then build from the confirmed one on the next turn

## grounding.hint-catalog-search

a dataset's `loader` line from a catalog.search row, which loads it by its id (granted: search first)

## grounding.hint-discover

a URL the runtime verified: delegate the dataset.discover capability to find and verify candidates first, then build from the one the user confirms

## grounding.hint-verified-url

a URL already verified in this conversation

## grounding.probe-budget-spent

the egress budget was spent before this URL, so it was not checked

## grounding.hint-synthetic

data made up in the code, ONLY when the user asked for made-up data in their own words

## grounding.hint-connection-key

a saved connection key by name: {use_lines}

## grounding.source-rule

Load catalog datasets ONLY by their id, written as a string in {dataset_calls} (a collection's in {collection_calls}), as each row's `use` line does: the sandbox resolves it. Open ONLY the local paths the user typed (userPaths) and those the dataflow's nodes read (dataflowPaths), and fetch ONLY these URLs (verifiedUrls). Never invent a filename, never assume a file exists, never write a URL from memory: the runtime refuses ungrounded content. If none of these fits the intent, return a one-line explanation of what source is missing instead of code.{keyed_host}{synthetic}{typed_values}

## grounding.source-rule-keyed-host

A key-gated host is reachable ONLY through a saved connection key: copy its `use` line (curio_secret("<name>"), which the sandbox resolves) and send the value the way `delivery` says (query:<param> / header:<Name> / code = as the API documents). Never write a key value into the code; if the host needs a key and availableSecrets lists none for it, return the one-line explanation naming the host.

## grounding.source-rule-no-key

A key-gated host has no saved connection key here: do not invent one; return the one-line explanation naming the host that needs a key.

## grounding.source-rule-synthetic

The user asked for synthetic data: build it inline and say so.

## grounding.source-rule-typed-values

Values the user typed in the conversation, as the intent gives them, may be added inline to the values the node holds, as typed; add no other value: the runtime refuses a value the user did not type.

## dataset.candidates-finder-fallback

the agent asked for datasets

## dataset.candidates-unrecognized

{who} returned no recognizable datasetCandidates block; report that honestly, and do not invent candidates or a source

## dataset.candidates-block-unparsed

your previous reply's datasetCandidates block does not parse ({error}). Reply again with the whole block, as valid JSON with every object and list closed, and a one-line summary; nothing else

## dataset.finder-could-not-read

I offered no candidates{for_node}: Curio could not read a list of candidates in my reply.

## dataset.finder-found-nothing

I found no usable source{for_node}.

## dataset.finder-none-offered

I found {named} candidate{s}{for_node}, and none can be offered{why}.

## dataset.finder-not-in-the-catalog

{count} {verb} not in the Data Catalog

## dataset.finder-under-the-fit

{count} {verb} rated under a fit of {min_fit}

## dataset.candidates-none-usable-dropped

(dropped {dropped} catalog row{s} that the Data Catalog does not hold)

## dataset.candidates-none-usable

{who} returned no usable candidates{note}; report that honestly, and ask the user for a path or URL instead of guessing

## dataset.candidates-shown-dropped

Dropped {dropped} catalog row{s} that the Data Catalog does not hold.

## dataset.candidates-shown

The user is shown {total} dataset candidate{s} to choose from; Curio checked each external source itself, and its row says what it found.{note} Do NOT add a node in this turn: ask the user to select and confirm; you will build from the confirmed source on the next turn.

## dataset.candidates-unconfirmed

{unconfirmed} Discovery resource id{s} went unconfirmed, and a row whose id went unconfirmed is not marked downloadable.

## dataset.files

It loads as a {container} of these files: {files}. To load one alone, name it in part: {alone}

## dataset.catalog-listed

The project's Data Catalog as catalog.search returned it

## dataset.catalog-unavailable

The Data Catalog listing was empty or unavailable: the catalog lane must stay empty; say so.

## dataset.finder-named-not-listed

The node names {ids} by id, and the Data Catalog listing of the person this search is for holds no dataset by {that_id}: no row of that listing is {that_dataset}, whether you read the row in the catalog you are handed or in catalog.search's results, whatever its title, and whether or not this dataflow lists it. Never say that a row is what the node names, or that the node loads a row: rank each row by the data the node's goal describes, and say that the listing holds no dataset by {that_id}.

## dataset.discovery-searched

The Discovery Catalog's rows as discovery.search returned them for this need

## dataset.discovery-unavailable

The Discovery Catalog could not be searched for this need: say so, and name no dataset or endpoint of it you cannot ground.

## dataset.candidates-none-usable-under-the-fit-floor

(dropped {dropped} row{s} rated under a fit of {min_fit}: none of them holds the data the node loads)

## dataset.candidates-shown-under-the-fit-floor

Dropped {dropped} row{s} rated under a fit of {min_fit}: none of them holds the data the node loads.

## dataset.pick-next-step-builds

the {name}'s next Step builds {node} from it

## dataset.pick-goes-on-by-one-step

the {name} goes on with its plan by one Step, as you were stepping

## dataset.pick-builds

the {name} builds {node} from it

## dataset.pick-press-resume-after

once the Solve running on the plan ends, press Resume in the {name}'s chat to build {node} from it

## dataset.pick-press-row-solve-after

once the Solve running on the plan ends, press its row's Solve in the {name}'s chat to build {node} from it

## dataset.pick-press-row-solve

press its row's Solve in the {name}'s chat to build {node} from it

## dataset.pick-download-failed

{failed} Pick another row.

## delegate.in-words-alone

[This delegation changed nothing in the dataflow and put nothing up for the user's review: all it gave is the text above. Do not say that it made or changed anything. To put any of it in the dataflow, make a call of your own.{there}]

## delegate.ask-there

When the text proposes a change the user asked for and you cannot make, tell them what is proposed, and that the {agent} makes it when they ask for it in its own chat.

## delegate.content-not-written

the generated content could not be written into the node ({error}). Report this honestly: nothing was changed

## delegate.content-not-minted-unknown

unknown error

## delegate.content-minted-here

in this conversation

## delegate.content-minted-at-node

at the node's own {home_name} agent

## delegate.content-written

the generated content is in node {node_id} ({where}), for everyone in the dataflow; the user can undo it from that chat. Summarize the change in one or two sentences, and do NOT restate the code

## delegate.reuse-existing-enlisted

It is already in this project: use it directly.

## delegate.reuse-existing-not-enlisted

It is installed but NOT in this project: propose package.install for {dir_name} first, then use its template.

## delegate.reuse-existing

the authoring delegate reports that {dir_name} already does this{reason}. Nothing was authored, which is the correct outcome.{hint} Do NOT ask for a new package that duplicates it.

## delegate.search-no-question

no 'question' input was supplied to the delegation

## delegate.search-malformed

the search provider returned malformed JSON

## delegate.notes-contract-mismatch

the delegate's reply did not match the notes reply contract (ONE JSON object with 'answer' and a 'notes' list): nothing was placed; the reply was kept as text

## delegate.notes-empty

the delegate returned no answer and no notes

## delegate.notes-not-granted

{answer}the delegate composed notes but this agent is not granted node.create: the notes were kept as text only

## delegate.notes-skipped-template-error

the chosen notes template was not available ({err})

## delegate.notes-skipped-no-template

no installed notes template was available

## delegate.notes-skipped

{answer}notes skipped: {reason}. Ask the Researcher (attached to a node or the canvas) to enlist or author a notes package; its own runs hold the reuse ladder a delegate cannot reach

## delegate.notes-none-added

{answer}no notes could be added: {last_refusal}

## delegate.notes-added

{answer}Added {count} note{s} to the canvas{refusal}, for everyone in the dataflow; the user can undo each from this chat

## delegate.draft-empty

the delegate replied with no text at all

## delegate.draft-no-json

no JSON build request found in the reply: it must be ONE JSON object, either the whole reply or a single ```json fenced block. Prose describing the package is not a build request

## delegate.draft-not-object

the JSON is a {name}, not an object

## delegate.draft-not-build-request

the JSON parsed but is not a build request: it must carry "mode" ('create' or 'extend') and a "manifest" object (top-level keys were: {keys})

## delegate.draft-json-invalid

the JSON did not parse ({decode_errors}). If the reply was cut off mid-object, re-emit the COMPLETE build request and keep the file bodies short enough to finish

## delegate.draft-not-granted

the delegate produced a package draft but this agent is not granted package.draft.apply: the draft was kept as text only

## delegate.draft-renamed

this correction changed the package id from {pinned_package_id} to {draft_id}. Fix the SAME package: a rename does not resolve the error, it just creates a duplicate package

## delegate.draft-notes-reconciled

(the caller's findings are in the draft's {count} note{s} verbatim: runtime-reconciled from the delegation inputs)

## delegate.draft-corrected

(after {round_index} correction round{s})

## delegate.draft-rerun-failed

the authoring delegate could not be re-run to correct its draft ({attempt_text}); the last error was: {last_error}

## delegate.draft-rerun-failed-no-reply

no reply

## delegate.draft-unusable-attempts

after {rounds} attempts

## delegate.draft-unusable

the authoring delegate produced no usable package draft{spent}. The last error was: {last_error}. Fix THAT and keep the same package id, or tell the user plainly that authoring failed. Do NOT re-delegate under a different package name, and if a package that already does this job is listed as installed, use it instead of authoring one

## delegate.recommend-evidence

Packages that exist for this user: the only packages you may recommend. installedInProject false means the caller must enlist the package before its templates can be used; a need none of these rows meets is a finding, not a recommendation.

## delegate.reuse-evidence

Packages that already exist for this user. If one of these already satisfies the requested need, say so and author nothing: name its dirName so the caller can use it (installedInProject false means the caller must enlist it first). Extend one by name instead of creating a near-duplicate.

## delegate.no-delegates

this agent declares no delegates

## delegate.capability-undeclared

no delegate of this agent declares capability {capability}

## dataset.confirmed-source

The user confirmed these sources for this node. Load every one of them and ONLY these: a catalog row through curio_data_path("<datasetId>"), but a dataset of several files by its `use` line in catalogDatasets, which loads them all, or one of them alone with `part` when the node needs one; a collection's or an endpoint's (one with `returns`) through curio_load_collection("<datasetId>"); an external row from its exact url.

## delegate.result-truncated

…[truncated: delegate result exceeded the output bound]

## delegate.no-instruction

delegate {coord} has no instruction prompt available

## delegate.failed

delegate {coord} failed: {error}

## delegate.could-not-start

delegate {coord} could not start: {exc}

## delegate.cut-at-output-limit

delegate {coord} was cut off: its model's server stopped its reply at its limit of {limit} tokens, before it finished, so none of it was used

## delegate.cut-by-server

delegate {coord} was cut off: its model's server stopped its reply at its own limit, before it finished, so none of it was used

## delegate.cut-at-context-window

delegate {coord} was cut off: its model's context window filled before it finished its reply, so none of it was used

## delegate.cut-while-thinking

delegate {coord} was cut off: its model's server stopped it at its limit of {limit} tokens while it was still thinking, before it wrote its reply, so nothing was used

## delegate.cut-while-thinking-by-server

delegate {coord} was cut off: its model's server stopped it at its own limit while it was still thinking, before it wrote its reply, so nothing was used

## turn.example-unknown-key

no worked example has the key {key}; call examples.read with no key to list the keys

## turn.example-excluded

the worked example {key} is not available in this project; call examples.read with no key to list the ones that are

## turn.context-truncated

…[truncated: context exceeded the run-context bound]

## turn.graph-left-out

[the dataflow's graph is left out of this context, which has no room for even its connections, scenarios and run statuses; dataflow.read reads it]

## turn.cut-at-output-limit

*Cut off: the model's server stopped this reply at its limit of {limit} tokens, before the model finished it.*

## turn.cut-by-server

*Cut off: the model's server stopped this reply at its own limit, before the model finished it.*

## turn.cut-at-context-window

*Cut off: the model's context window filled before the model finished this reply.*

## turn.cut-while-thinking

*Cut off: the model's server stopped the model at its limit of {limit} tokens while it was still thinking, before it wrote this reply.*

## turn.cut-while-thinking-by-server

*Cut off: the model's server stopped the model at its own limit while it was still thinking, before it wrote this reply.*

## turn.ended-at-deadline

*Ended: this turn reached its limit of {minutes} minutes. What the agent did until then stays; ask again to go on.*

## turn.ended-unchanged

*Ended: the agent's last {rounds} rounds changed nothing. What it did until then stays; ask again, or ask another way, to go on.*

## turn.ended-context-full

*Ended: the conversation grew past what the model can read at once, even with its older tool results left out. What the agent did until then stays; ask again, or start a new chat, to go on.*

## turn.reply-cut-short

the model's server ended the reply before the model finished it, after {seconds} s; a proxy before the server may limit how long a request lasts

## turn.server-stopped-sending

the model's server stopped sending: nothing came for {seconds} s after the last piece of its reply, so Curio stopped waiting for the rest

## turn.server-sent-nothing

the model's server stopped sending: nothing came for {seconds} s after it was asked, so Curio stopped waiting for its reply

## turn.server-unreachable

the model's server could not be reached, or dropped the request; try again in a moment, or pick another model

## turn.server-too-slow

the model's server took too long to answer; try again in a moment, or pick another model

## turn.server-busy

the model's server is busy (HTTP 429); try again in a moment, or pick another model

## turn.server-failed

the model's server failed (HTTP {status}); try again in a moment, or pick another model

## turn.server-refused

the model's server refused the request (HTTP {status}); pick another model, or tell whoever runs this Curio

## turn.too-long-for-the-model

this is longer than the model can read at once; start a new chat, or pick another model

## turn.answer-unreadable

the model's server sent an answer Curio could not read; try again, or pick another model

## turn.not-finished

Curio could not finish this ({kind}); ask again, or tell whoever runs this Curio

## call.ended

the call to the model was ended before it answered: Stop was pressed, or the time this work had ran out

## turn.prompt-blocked

Gemini blocked the prompt ({reason}), so the model wrote no reply

## turn.reply-stopped

Gemini stopped the model's reply ({reason}) before the model finished it

## request.call-arguments-not-json

the arguments are not valid JSON: {exc}

## request.call-arguments-not-json-object

the arguments must be a JSON object

## request.call-arguments-not-object

the arguments must be an object

## egress.body-truncated

…[truncated: response exceeded the egress body bound]

## map-edits.call-truncated

…[truncated: the call exceeds the context bound]

## map-edits.unreadable

Map Editor cannot read this code: {problem}

## map-edits.would-fail

Map Editor: a run of this call would fail, so nothing changed. {reasons}

## map-edits.no-layer

No layer for edit {edits}: add layer="input_1", the one layer input_1 brings, or a layer's own name, as layer="table_osm_buildings".

## map-edits.no-key

No key for edit {edits}: add key="building_id" to the call, the column that identifies a feature.

## map-edits.made-up-ids

Map Editor: the run says these edits name ids no feature has, so they change nothing:
{lines}{more}
Name features the input holds, by their ids or by a where condition.

## map-edits.refused-areas

Map Editor: the run skips these edits, since the map cannot draw the areas they give:
{lines}{more}
Give each area an outline that encloses some area and does not cross or touch itself, holes inside their outline that do not overlap, touching it or each other only at single points that keep the area in one piece, and parts that do not overlap.

## map-edits.and-more

…and {more} more

## dashboards.tile-loads-own-data

This node is pinned to the dashboard, which carries only saved outputs, so its spec cannot load its own data. Move the "data" section into a node of its own upstream, and draw that node's output here.

## dashboard-read.loads-own-data

Its spec has data sources of its own, which it would fetch as the page draws, and the dashboard carries only saved outputs, so the page is refused while this tile is pinned. Move the "data" section into a node of its own upstream and draw that node's output here, or unpin the node.

## dashboard-write.unknown-params

dashboard.write takes no {unknown}: it takes {keys}

## dashboard-write.ids-not-list

{where} must list node ids, such as ["chart", "map"]

## dashboard-write.place-not-list

place must list each tile's node id with its place and size, such as [{"node": "chart", "x": 0, "y": 0, "width": 640, "height": 420}]

## dashboard-write.place-invalid

{where} names a tile by its node id and gives its place as x and y and its size as width and height, each pair whole, as numbers, width and height above 0, such as {"node": "chart", "x": 0, "y": 0, "width": 640, "height": 420}

## dashboard-write.place-twice

place names {nodes} more than once: give each tile's place and size in one item

## dashboard-write.nothing-given

params names no tile: give pin, unpin or place

## dashboard-write.pin-and-unpin

{nodes}: one call pins a node or unpins it, and places only a tile it leaves pinned

## dashboard-write.not-in-dataflow

the dataflow has no node {nodes}: read the dataflow and name nodes by their ids

## dashboard-write.place-not-pinned

{nodes} is not pinned: only a tile is placed and sized, so pin it in the same call

## dashboard-write.place-owners

Only {owner}, who owns this dataflow, places and sizes its dashboard's tiles, so nothing changed. Pin or unpin what the user asked, without place, and tell the user that {owner} places and sizes the tiles.

## dashboard-write.loads-own-data

{nodes}: its spec has data sources of its own, which it would fetch as the page draws, and the dashboard carries only saved outputs, so it cannot be a tile and nothing changed. Move the "data" section into a node of its own upstream, and pin the node that draws its output.

## dashboard-write.changes-nothing

params changes nothing: each tile already holds what it gives

## dashboard-try.no-request

dashboard.try runs the dashboard for the person who asked in a chat, and no one asked for this run, so nothing ran.

## dashboard-try.unknown-params

dashboard.try takes no {unknown}: it takes {keys}

## dashboard-try.values-not-map

values must map the node id of each control's tile to its widgets' values, such as {"chart": {"year": 2020}}

## dashboard-try.values-refused

{problems} Try only the controls dashboard.read lists with viewersChange true, each with a value its kind takes. Nothing ran.

## dashboard-try.too-many

The dashboard's tries for this person are spent for now: at most {tries} a minute, and fewer while many people use it. Nothing ran: say what the tries so far showed, or try again in a minute.

## dashboard-try.refused

{why} Nothing ran.

## dashboard-try.nothing-ran

These are the values the dashboard holds, and each tile shows its saved output, so nothing ran: node.output.read reads what a tile's nodes made.

## dashboard-try.out-of-time

The dashboard's run of these values did not end in the time this turn has, so it stopped, and nothing was kept. Tell the user the dashboard takes long to run them.

## view-select.unknown-params

view.select takes no {unknown}: it takes {keys}

## view-select.name-not-text

{where} names a view or a layer by its id or its title, as a text

## view-select.one-way

give exactly one of values, where, top, problems and clear (true), so nothing changed

## view-select.values-invalid

values must list the key values to select, each a number or a text of at most {chars} characters, such as [1142, 1207]

## view-select.too-many

{count} values would be selected, and a selection holds at most {most}, so nothing changed: narrow where, ask top for fewer, or list fewer values

## view-select.where-invalid

where is {"column": a column of the view's data, "op": one of =, !=, <, <=, >, >= and in, "value": a number, a text, or true or false, and for in a list of at most {most} of them}, such as {"column": "height_m", "op": ">", "value": 200}

## view-select.top-invalid

top is {"column": a column of the view's data, "n": a whole number from 1 to {most}, "order": "largest" or "smallest", largest when left out}, such as {"column": "height_m", "n": 20}

## view-select.problems-invalid

problems is {"kinds": a list of some of {kinds}, every kind when left out, "tolerance": the check's, a number of metres from {least} to {most}, "key": the check's, the column of the lines' ids}, each optional and each inside problems, such as {"problems": {"tolerance": 3}}

## view-select.which-tool

inside problems, tool is one of your tools of a package that list rows of the lines a map draws: {tools}

## view-select.no-such-tool

you hold no tool of a package that lists rows of the lines a map draws, so problems takes no tool and nothing changed: select by where, top or values

## view-select.kinds-of-a-tool

inside problems, kinds is a list of some of the kinds of row {tool} lists, {kinds}, every one when left out

## view-select.no-kinds-of-a-tool

the rows {tool} lists have no kinds: leave kinds out of problems

## view-select.not-a-view

{node} draws no view: view.select selects rows in a node whose template declares the view it draws, such as a Vega-Lite chart or an Autark view

## view-select.no-key-fields

{view} takes no selection, since its template declares no field a selection of it is keyed by, so nothing changed; the rows it draws are its own output, or, for a view drawn in the browser, the output of the node that feeds it, which node.output.read reads

## view-select.no-declared-field

{view} names no field at {paths}, where its selection names the column that names each row, so it takes no selection and nothing changed. Tell the user to name that column there.

## view-select.spec-unreadable

the spec of {node} does not read as JSON, so its views are not known and nothing changed

## view-select.no-point-selection

{view} has no point selection, so it takes no selection and nothing changed; view.select never draws a brush. Tell the user to add a point selection over the column that names each row to its params, such as {"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}.

## view-select.by-position

{view} names the rows it selects by their position, since its point selection names no fields, and a selection everyone sees names rows by a column, so nothing changed. Tell the user to give the selection its fields, the column that names each row, such as "fields": ["building_id"].

## view-select.no-views

{node} declares no map and no plot, so it has no view to select in

## view-select.which-view

{node} has several views: name one in view, by its id: {views}

## view-select.views-have-no-ids

{node} has several views and none has an id, so no view can be named and nothing changed. Tell the user to give each view an id.

## view-select.map-has-no-id

{node} has several views and its map of these lines has no id, so no selection in it can be kept and nothing changed. Tell the user to give that map an id.

## view-select.no-select-fields

{view} names no selectFields, the column that names each row, so it takes no selection and nothing changed. Tell the user to give it selectFields, such as ["building_id"], or, to select the tiles of a map's photo, isPick on its basemap.

## view-select.refused-again

{first} That alone is not enough, so do not promise the selection: once the view names its fields, this same call would still be refused. Tell the user why, too: {then}

## view-select.which-layer

{view} has more than one layer that takes a selection: name one in layer, by its title or its table: {layers}

## view-select.tiles-by-id

{view} selects the tiles of its map, which are rows of no table, so where and top have nothing to read and nothing changed: give the tiles' ids in values, such as ["17/33632/48716"]

## view-select.no-such-tile

{view} selects the tiles of its map, and these values name none, so nothing changed: {values}. A tile's id is zoom/column/row, such as 17/33632/48716: its zoom, its column from the west and its row from the north, both within that zoom's grid.

## view-select.too-many-tiles

{view} would select {count} tiles of zoom {zoom}, more than the {most} a selection holds, so nothing changed: give the ids of a smaller area

## view-select.no-data

{view} has no data on the server to select from, so nothing changed: once its node runs, select again

## view-select.private-no-saved

A key {name} saved made the results {name} sees in {view}, so only {name} reads them, and everyone in this dataflow sees a selection; it has no other output of {view} to select from instead, so nothing changed. Tell {name} that once {owner} runs and saves the dataflow, you can select in its saved output.

## view-select.browser-not-owner

{view} loads its data in the browser, so no selection in it can be checked or counted here, and everyone in this dataflow would see one: only {owner}'s agent selects there, and nothing changed. Tell the user they can click the rows themselves, and their clicks stay in their tab.

## view-select.browser-values-only

{view} loads its data in the browser, so where and top cannot read it and nothing changed: give the key values to select in values, which cannot be checked or counted

## view-select.no-key-column

{view} names its rows by {field}, and there is no column {field} in {source}, so nothing changed: node.output.read shows its columns

## view-select.no-column

there is no column {column} in {source}, so nothing changed: node.output.read shows its columns

## view-select.two-columns

more than one column is named {column} in {source}, so which one to read is not known and nothing changed

## view-select.not-comparable

what you gave does not compare with the column {column} in {source}, so nothing changed: give values of the column's own kind, which node.output.read shows; its geometry is never compared

## view-select.key-not-comparable

{view} names its rows by {field}, which holds neither numbers nor texts in {source}, so no selection can name them and nothing changed

## view-select.key-too-long

a value of {field} in {source} is longer than {chars} characters, which a selection never holds, so nothing changed

## view-select.not-a-table

{source} of {view} is not a table, so it has no rows to select and nothing changed

## view-select.read-failed

{source} of {view} could not be read just now (status {status}), so nothing changed: try again in a moment

## view-select.values-not-held

{count} of the values given are not values of {field} in {source}, such as {missing}, so nothing changed: give only values it holds, which node.output.read shows, or select with where

## view-select.none-match

no row of {source} of {view} matches, so nothing changed

## view-select.no-check

problems are what network.check finds, and you do not hold it, so nothing changed: tell the user that the {{agent.name:agent.curio.network-fixer}} checks a network and selects the lines in its problems

## view-select.no-problems

a check of {view} at {tolerance} metres finds none of these, so nothing changed: {kinds}. A selection you made there before stays until clear takes it off.

## view-select.no-rows-of-a-tool

{tool} lists none of these in {view}, so nothing changed: {kinds}. A selection you made there before stays until clear takes it off.

## view-select.nothing-to-clear

{view} holds no agent's selection, so there is nothing to clear

## view-select.entry-refused

the selection is more than one can hold, at most {most} values in {kb} kB, so nothing changed: select fewer rows

## view-select.and-more

{values} and {more} more

## view-select.source-last

the dataflow's last results

## view-select.source-saved

the dataflow's saved output

## view-select.source-lines

the lines it draws

## view-select.picked-where

{condition} in {source}, by {field}: {values}.

## view-select.picked-top

The {n} {order} {column} in {source}, by {field}: {values}.

## view-select.picked-top-tied

The cut falls in a tie at {column} {at}: the data's row order alone left out {count} more value{s} of {field} with that {column}: {values}.

## view-select.more-than

more than {most}

## view-select.and-many-more

{values} and more

## view-select.tied-too-long

each longer than {chars} characters, which a selection never holds

## view-select.tied-where

Selecting with where {column} {op} {at} takes the tie whole.

## view-select.tied-too-many

Taking the tie whole would select more than the {most} values a selection holds.

## view-select.tied-no-where

A where on {column} {at} would not take exactly the tie.

## view-select.picked-values

{count} given values of {field}, each found in {source}: {values}.

## view-select.picked-problems

Lines in problems: {count}, as a check at {tolerance} metres finds them in {source} ({counts}), by {field}: {values}.

## view-select.picked-rows-of-a-tool

Lines in the rows {tool} lists ({kinds}): {count}, in {source}, by {field}: {values}.

## view-select.picked-by-a-tool

Rows picked: {count}, in {source}, by {field}: {values}.

## view-select.draws-other-rows

the rows this tool picked are none that {view} draws there, so nothing changed: give the view or the layer that draws what {node} gave. When none does, tell the user that this tool cannot select in it.

## view-select.problems-values

Values of {field} they hold: {count}. A line that holds none is not selected, and lines that share one are selected together.

## view-select.picked-unchecked

{count} values of {field} as given: {values}. {view} loads its data in the browser, so they were not checked or counted.

## view-select.picked-tiles

{count} tile{s} of zoom {zoom}, by tile_id: {values}.

## view-select.picked-tiles-uncounted

The tiles as given, by tile_id: {values}. The document of {view} gives no pickZoom to count them at, so how many tiles of its map they stand for is not known here.

## view-select.why-private

Not picked from the results {name} sees: a key {name} saved made them, so only {name} reads them, and everyone in this dataflow sees a selection.

## view-select.shown-all

{name}'s view shows all {count}.

## view-select.shown-some

{name}'s view shows {shown} of the {count}.

## view-select.shown-unknown

How many of them {name}'s view shows could not be counted.

## view-select.tags-stay

No tab of {name}'s that edits this dataflow was open, so {name}'s selection tags stay as they are.

## view-select.summary

Selected {count} in {view}

## view-select.summary-tiles

Selected tiles in {view}

## view-select.summary-cleared

Cleared the selection in {view}

## view-select.cleared

Took {agent}'s selection of {count} values of {field} off {view}; each tab shows the selection it had before.

## solve.attempt-code-truncated

… [truncated: the attempt's code exceeded the trail's bound]

## solve.widgets-refused

{problems}
Nothing ran. Declare each widget the code reads that this node does not hold: answer with one JSON object whose "content" is the code and whose "widgets" lists each such widget as a plan declares one (name, type, label, default, options), and keep each [!! name !!] in the code. A widget this node holds is read by its name and never declared again.

## solve.widget-undeclared

[!! {widget} !!]: this node holds no widget named {widget}, and your reply declares none

## solve.widget-held

{where} ({widget}): this node holds a widget of that name already, which its code reads as [!! {widget} !!]; leave it out of "widgets"

## solve.widgets-not-held

widgets: a {label} node holds no widgets: it has no Widgets tab, so its code reads none. Answer with the code alone, and read a value it needs from one of its input circles or write it in the code

## solve.widgets-in-a-spec

widgets: a {label} node's spec declares no widgets: it reads only those its node holds, which a plan or its Widgets tab gives it. Answer with the spec alone, and write the value in it or read a widget its node holds

## solve.url-evidence-composed

the URL composed from the code's url + params

## solve.url-evidence-placeholder

the URL composed from the code's url + params; the saved key was sent in place of curio_secret(...)

## solve.key-not-saved

no connection key named {names} is saved; not probed

## solve.key-saved-for-another-origin

the connection key {name} is saved for {origin}, and this request goes to {target}: a saved key goes only to its host over https on the default port, so the probe sent nothing

## solve.key-saved-for-no-host

the connection key {name} is saved for no host, so it goes to none: the probe sent nothing

## solve.key-request-host-unread

HTTP clients read this request's host in different ways, so no saved key goes to it: the probe sent nothing

## solve.keyed-note-code-delivery

a connection key {name} is saved for this host{not_used}; the code decides how the API receives it

## solve.keyed-note-not-used

(the code does not use it yet: {use_line})

## solve.keyed-note-not-data

even with the saved key {name} sent {sent}, the request answered {content_type}{title}: the key or the way it is sent is wrong; say so instead of guessing parameters

## solve.keyed-note-answers-data

with the saved key {name} sent {sent} the request answers data, so the code must send it the same way: {use_line}{not_used}

## solve.keyed-note-not-used-yet

(the code does not use it yet)

## solve.keyed-note-outcome

with the saved key {name} sent {sent}: {status}{http_status}

## solve.after-redirect

after redirecting to {final_url}

## solve.html-page-titled

an HTML page titled "{title}"

## solve.endpoint-not-data

answered {what}{where}: not data. Read the page title: a key or sign-in requirement cannot be fixed by changing parameters; say what is missing.

## solve.endpoint-status

the request itself answered {http_status}{where}{said}

## solve.builder-declined

the content builder declined: {decline}

## solve.builder-answered

the content builder answered: {answer}

## solve.repeated-attempt

the correction repeated the previous attempt (only comments or spacing changed), not run again; change the request that failed: {previous_error}

## kept-text.unbroken

({chars} characters with no white space, not shown)

## solve.repeated-attempt-escalated

you have now returned the same code {repeats} times. Stop repeating it: change the APPROACH (a different library call, a different key or column, a different shape of the result), or say plainly what you cannot do. {detail}

## solve.document-references-unresolved

the document's references cannot be resolved: {exc}

## view-picture.after-the-results

The picture the tool result above describes.

## view-picture.taken

the user's tab drew the view as it shows it now, {width} × {height} pixels, and the picture comes with this result. It shows the results the user's canvas holds

## view-picture.not-sent

no picture was sent: the model's server refused a request that carried a picture, so the rest of this turn sends none. The user's tab drew the view, {width} × {height} pixels, and their chat shows it

## view-picture.text-instead

this model takes no pictures, so no picture was sent. The view as its node holds it:
{node}

## view-picture.view-not-text

params.view must be the id of one map or plot of the node, as text; leave it out for a chart, or for an Autark node's first map (its first plot when it draws no map)

## view-picture.not-a-view

node {node_id} draws no view: view.picture sees a node whose template declares a view, such as a Vega-Lite chart or an Autark node's maps and plots

## view-picture.turn-cap

not run: this turn has seen {count} pictures, the most one turn sees. Answer with what they showed

## view-picture.no-tab

no picture: the person who asked has no tab open on this dataflow to draw the view

## view-picture.no-tab-read-instead

no picture: the person who asked has no tab open on this dataflow to draw the view. These reads tell of it without a picture: {tools}

## view-picture.withheld

not run: no picture can be sent in this turn, since the model's server refused a request that carried one

## view-picture.withheld-read-instead

not run: no picture can be sent in this turn, since the model's server refused a request that carried one. These reads tell of the view without a picture: {tools}

## view-picture.no-answer

no picture: no tab of the person who asked drew the view within {seconds} seconds

## view-picture.stopped

no picture: the turn was stopped while it waited for the user's tab

## view-picture.not-drawn

no picture: the view has drawn nothing yet in the user's tab; it draws once its node runs there

## view-picture.no-view

no picture: the user's tab shows no such view of the node; name one of its maps or plots by its id, or leave the view out

## view-picture.no-picture

no picture: {behavior}, the behavior that draws node {node_id}, draws no picture of that view in the user's tab

## view-picture.no-picture-read-instead

no picture: {behavior}, the behavior that draws node {node_id}, draws no picture of that view in the user's tab. These reads tell of it without a picture: {tools}

## view-picture.draw-failed

no picture: the user's tab could not draw the view

## view-picture.replaced

[this picture was left out: a later result of this turn holds a newer picture of the same view or the same file]

## view-picture.seen-in-an-earlier-turn

[This turn saw a picture of node {node_id}. A picture stays in the turn that saw it: call view.picture again to see the view now.]

## report.said

[This turn ended with this report, shown as a card under the reply, here without the rows its failed checks found. To run its checks or tries again, call node.check and dataflow.try again, each try with the values and the checks it gives: {report}]

## dataflow-try.unknown-params

not run: dataflow.try takes {keys}, not {unknown}

## dataflow-try.node-ids-not-list

not run: nodeIds must be a list of the ids of the nodes to run

## dataflow-try.nothing-named

not run: name the nodes to run in nodeIds; this agent is attached to the canvas, not to a node

## dataflow-try.values-not-map

not run: values must map a node, by its id, to its widget values: {"<node id>": {"<widget name>": <value>}}

## dataflow-try.no-widget

node {node_id} has no widget {name}; its widgets: {widgets}

## dataflow-try.read-only-widget

{name} on node {node_id} only shows a value: try a widget that takes one

## dataflow-try.values-refused

not run: {problems}

## dataflow-try.values-reach-none

not run: the values of {nodes} reach none of the nodes named; name a node below them in nodeIds

## dataflow-try.too-many-nodes

not run: these values and nodes make {count} nodes run, and a try runs at most {limit}. Name fewer nodes, or change values nearer the nodes you name

## dataflow-try.no-asker

not run: a try runs as the person who asked, and this run was asked by no one

## dataflow-try.busy

not run: {count} Solves and tries are already running in the background, the most at once; try again once one ends

## dataflow-try.guests-busy

not run: this Curio's guests have {count} Solves and tries in the background running, the most at once; try again once one ends

## dataflow-try.not-now

not run: this dataflow cannot run a try now; try again in a moment

## dataflow-try.in-the-browser

only a browser runs this node, so the try did not run it; read what it is given from the node that feeds it

## dataflow-try.stopped

the turn was stopped before this node ran

## dataflow-try.output-unread

the try made an output here but could not read it

## dataflow-try.shown-unread

this node hands on what the canvas shows of the nodes above it, which the try could not read

## dataflow-try.kept-nothing

Nothing was kept: the widgets keep their values, and the dataflow and its saved outputs are as they were.

## dataflow-try.checks-not-map

not run: checks must map a node the try names, by its id, to its checks: {"<node id>": [{"check": ...}]}

## dataflow-try.checks-refused

not run, fix the checks of {node_id} and call again: {problems}

## dataflow-try.checks-not-named

not run: checks names {nodes}, which the try does not name; add each to nodeIds

## dataflow-try.checked-first-part

the checks ran on the first of the {count} outputs this node made

## dataflow-try.checks-no-output

the checks did not run: this node made no output in this try

## dataflow-try.view-partly-tried

this view is handed what the try made of some of its inputs and what the canvas shows of the others, so its output is not read; name in nodeIds the nodes above it that the try did not run, and the try runs those it can run

## dataflow-try.stopped-while-running

not run: the turn was stopped while the try ran its nodes, so nothing the try made was read or kept

## builders-check.busy

not run: no place for Solves and tries in the background was free for the person who asked, their own or one hosted guests share, so Curio did not run the node before this check

## builders-check.input-not-shown

not run: a run on the server reads no output yet of what feeds this node ({inputs}), and Curio runs no node above the one this check is about

## builders-check.keys-unread

not run: Curio could not read the saved keys of the person who asked, which it takes out of what a run shows, so it did not run the node

## builders-check.server-error

not run: an error on the server kept Curio from running the node before this check

## builders-check.not-the-nodes-code

not run: the code handed to this check is not the node's code on the canvas, so no run of the node tells what the handed code makes, and the handed code is judged on its lines alone

## builders-check.spec-not-run

not run: Curio runs no chart's or map's spec, nor a node only a browser runs, before a check; inputs gives the columns, their types and the row count of what each of the node's inputs hands it, as the canvas shows them

## builders-check.stopped-while-running

Stopped while {node} ran for the check. Nothing the run makes is kept, and {node}'s code stays as the builder wrote it.

## node-check.unknown-params

not run: node.check takes {keys}, not {unknown}

## node-check.checks-not-list

checks lists 1 to {most} checks, each {"check": "<one of {names}>", ...} with what that check takes

## node-check.part-not-a-number

not run: part names one output of a node that has several, by its place from 0

## node-check.checks-refused

not run, fix these checks and call again: {problems}

## node-check.not-a-check

check {index} names no check of the list; give "check": one of {names}

## node-check.unknown-fields

check {index}, {name}, takes {fields}, not {unknown}

## node-check.rows-bounds

check {index}, rows, gives min, max or both, each a whole number of rows

## node-check.no-column-named

check {index}, {name}, names the column it reads in column

## node-check.no-type

check {index}, type, gives type, one of {types}

## node-check.range-bounds

check {index}, range, gives min (at least) or above (more than), max (at most) or below (less than), or one of each, each a single value

## node-check.among-values

check {index}, among, gives values: a list of 1 to {most} values the column may hold

## node-check.which-part

not run: node {node_id} shows {count} outputs; give part, from 0 to {last}, to name the one to check

## node-check.not-a-table

node {node_id} shows an output that is no table, and the checks read the rows of a table

## node-check.no-longer-stored

the output node {node_id} shows is no longer stored; it is there again once the node runs

## node-check.refused

not run: {said}

## node-check.read-failed

the output of node {node_id} could not be read now (status {status}); try again in a moment

## node-check.said-column

{column} is a column

## node-check.said-type

{column} holds {kind}

## node-check.said-not-empty

{column} has no empty values

## node-check.said-unique

{column} values are unique

## node-check.said-range

{column} {bounds}

## node-check.said-among

{column} values among {values}

## node-check.said-rows-between

Rows between {min} and {max}

## node-check.said-rows-at-least

Rows at least {min}

## node-check.said-rows-at-most

Rows at most {max}

## node-check.bound-between

between {min} and {max}

## node-check.bound-at-least

at least {value}

## node-check.bound-above

above {value}

## node-check.bound-at-most

at most {value}

## node-check.bound-below

below {value}

## node-check.bounds-and

{lower} and {upper}

## node-check.kind-number

numbers

## node-check.kind-text

texts

## node-check.kind-boolean

true or false values

## node-check.kind-date

dates

## node-check.kind-time

times

## node-check.kind-geometry

shapes

## node-check.kind-empty

no values

## node-check.kind-mixed

values of several kinds

## node-check.kind-other

values of another kind

## node-check.why-no-column

the output has no column {column}

## node-check.why-two-columns

the output has more than one column {column}

## node-check.why-mixed

{column} mixes values of several kinds

## network.unknown-params

not run: network.check takes {keys}, not {unknown}

## network.name-not-text

not run: {name} is a text, the name of a layer or of a column

## network.bad-tolerance

not run: tolerance is a number of metres from {least} to {most}

## network.bad-kind

not run: kind is one of {kinds}

## network.bad-from

not run: from is a whole number, the next of an earlier answer

## network.not-a-map

not run: {node} draws no map and is no {{template.label:curio.builtin/edit-features}}. Give nodeId, the map that draws the lines or the {{template.label:curio.builtin/edit-features}} that feeds it.

## network.which-editor

not run: {node} draws the edits of several {{template.label:curio.builtin/edit-features}} nodes. Give layer, the layer to check, or nodeId, one of {editors}.

## network.which-layer

not run: {node} draws several layers. Give layer, the one of lines you mean, of {layers}.

## network.no-such-layer

not run: no layer of {node} is named {layer}. Give layer, the one of lines you mean, of {layers}.

## network.no-layer

not run: {node} draws no layer of lines named {layer}. Its layers of lines are {layers}.

## network.no-lines

no layer that {node} draws is made of lines alone, so there is no network to check. Give nodeId, another map that draws the lines, or tell the user to give them a layer of their own.

## network.nothing-feeds

no node feeds {node}, so the server holds no lines of it to check. Tell the user to connect the node that gives the lines.

## network.no-input

the server holds no output of what feeds {node}, so there are no lines to check. Tell the user to run {above}, then check again.

## network.no-editor-either

If the user wants lines mended here, tell them this too: network.fix writes its mends into a {{template.label:curio.builtin/edit-features}}, and none feeds {node} its lines. The {{agent.name:agent.curio.node-builder}} can add one, connected to what feeds {node}, and the user connects it to {node}.

## network.browser-only

only a browser holds what feeds {node}, so its lines cannot be checked here. Tell the user to give it the lines from a node that runs on the server, such as {{template.label:curio.builtin/data-loading}}.

## network.private-no-saved

a key {name} saved made the results {name} sees, so only {name} reads them, and everyone in this dataflow reads a check, so those results are not checked. The dataflow has no other output to check instead. Tell {name} that once {owner} runs and saves the dataflow, you can check its saved output.

## network.unreadable-editor

{editor} cannot read its own code, so its edits are not known. Tell the user to put the code right, or to ask the {{agent.name:agent.curio.node-builder}} to, then check again. The node says: {problem}

## network.edits-failed

the edits of {editor} do not apply to what feeds it, so its lines are not known. Tell the user to put that right in the node, then check again. Its next run would say: {why}

## network.no-coordinate-system

the lines of {node} are in no coordinate system, or in one with no code, so their lengths in metres are not known. Tell the user to put that right in the node that makes them: `set_crs` says which system their coordinates are in, and `to_crs(4326)` moves lines whose system has no code to degrees.

## network.misplaced

the lines of {node} do not lie where their coordinate system says, or lie past 84 degrees north or 80 degrees south, so their lengths in metres are not known. Tell the user to look at the coordinate system the node that makes them gives.

## network.too-dense

the lines of {node} lie on each other in too many places to compare, as two networks in one layer do. Tell the user to keep one network, or a smaller area, in the node that makes them.

## network.too-large

{node} draws {lines} lines of {corners} corners, and a check takes at most {most_lines} lines and {most_corners} corners. Tell the user to keep a smaller area in the node that makes them.

## network.no-key

not run: nothing says which column holds the lines' ids, so give key. {columns}

## network.no-key-column

not run: the lines have no column {key}. {columns}

## network.key-empty

not run: {key} holds no id for {count} of the lines. {columns}

## network.key-too-long

not run: {key} holds more than {most} characters for {count} of the lines, more than a selection can name. {columns}

## network.key-shared

not run: {count} of the {lines} lines share their {key} with another, so it does not tell the lines apart. {columns}

## network.columns-that-do

These columns tell each line apart: {columns}.

## network.no-column-does

No column of theirs tells each line apart. Tell the user to give each line an id in the node that makes them.

## network.read-failed

the lines of {node} could not be read just now (status {status}); try again in a moment

## network.no-map

{editor} feeds no map directly, so no map shows its edits before a run. Name the lines to the user, or select them in a map further on, by its id, once the nodes between have run.

## network.found

{count} problems in {in_problems} of the {lines} lines ({kinds})

## network.found-one

1 problem in {in_problems} of the {lines} lines ({kinds})

## network.found-none

no problem in the whole network (lines: {lines})

## network.summary

At a tolerance of {tolerance} m, the check found {found}.

## network.summary-ends-on-lines

A line that others end on counts once, however many ends lie on it: {ends} ends in all.

## network.summary-other-levels

Not counted, since the two lines are on different levels, such as a bridge over a street, by their {columns}: crossings: {crossings}, ends: {ends}, lines beside each other: {beside}.

## network.summary-parts-at-the-edge

Parts cut off from the rest that reach the edge of the data, where the network may go on outside it: {count} of {parts}.

## network.summary-open-ends

Ends near no other line, not at the network's edge: {count}.

## network.summary-results

Checked on {results}.

## network.summary-with-edits

Checked on {results}, with the edits switched on in {editor} ({edits}).

## network.summary-edits-skipped

A run skips {count} of those edits, whole or in part.

## network.summary-shared-ids

Lines whose id another line has: {count}. A selection or an edit by such an id reaches every line that has it.

## network.the-edge

the edge of the data

## network.kind-end

ends that stop short

## network.kind-crossing

crossings with no shared corner

## network.kind-touch

ends on a line with no corner there

## network.kind-duplicate

lines drawn twice

## network.kind-part

parts cut off from the rest

## network.checked-in-an-earlier-turn

[This turn called network.check with {call}. It found {found}, and {open_ends} more ends, not at the network's edge, near no line. No place it found is kept here, and the lines may have changed since: call network.check again before you name, select or fix any.]

## network-fix.unknown-params

not run: network.fix takes {keys}, not {unknown}

## network-fix.fixes-or-save

not run: give one of these: kinds, a list of the kinds of problem to mend every place of; fixes, a list of 1 to {most}; or save: true, with no left

## network-fix.bad-kinds

not run: kinds holds some of {kinds}, each once. A part cut off from the rest goes with fixes, since a join or a removal of it is a choice.

## network-fix.too-many

nothing changed: a call takes at most {most} fixes, and this one gives {count}. Name the kinds of problem in kinds, and Curio mends every place of them, or write the first {most}, check again, then go on.

## network-fix.bad-fix

nothing changed: these fixes of the call, by their place in it, are none that network.fix makes: {numbers}. Each is one of {"fix": "snap", "line": "<id>", "to": "<id>"}, {"fix": "snap", "to": "<id>"}, {"fix": "split", "line": "<id>", "to": "<id>"}, {"fix": "join", "line": "<id>", "to": "<id>"}, {"fix": "remove", "line": "<id>", "to": "<id>"} and {"fix": "remove", "line": "<id>", "shorterThan": <metres>}, with no other key: Curio works out the shapes and the places. An id is one the check gave, of at most {most_chars} characters, and shorterThan is over 0 and at most {most_metres}.

## network-fix.bad-left

not run: left is a list of at most {most} places, each {"lines": ["<id>", ...], "why": "ends at a wall"}, why a phrase of at most {most_chars} characters that goes on from the ids

## network-fix.no-editor

nothing changed. The network goes from {above} straight into {node}, and you write fixes only into a {{template.label:curio.builtin/edit-features}} between the two. The chat shows the user how to put one there: say so in a sentence, and that they can ask you again then.

## network-fix.card-title

What you can do

## network-fix.card-line

Put a {{template.label:curio.builtin/edit-features}} between {above} and {node}, then ask me again. The {{agent.name:agent.curio.node-builder}} can add it, connected to {above}, and you connect it to {node}.

## network-fix.misfits

nothing changed: {reasons}. Check the network again.

## network-fix.no-line

no line {id}

## network-fix.shared-id

{count} lines share the id {id}, and an edit would reach them all

## network-fix.gone

fix {by} of this call removes {id}

## network-fix.same-line

a fix names {line} as both its line and its to

## network-fix.already

{line} already meets {to} at a corner of both

## network-fix.meets

{line} and {to} meet or cross, and no end of {line} there can move

## network-fix.too-far

{line} is {metres} m from {to}; a {fix} reaches {reach} m

## network-fix.no-open-end

{line} has no end free to move

## network-fix.no-end-on-it

no end lies on {to} without a corner there

## network-fix.ends-on

{line} ends on {id}, which has no corner there: {"fix": "snap", "to": {to}} gives it one

## network-fix.do-not-cross

{line} and {to} do not cross

## network-fix.several-pieces

{id} is a line of {pieces} pieces, which no split cuts

## network-fix.not-a-duplicate

{line} is not drawn twice with {to}, within {within} m all along, or is the longer of the two

## network-fix.other-level

{line} and {to} are on different levels, such as a bridge and the street below it

## network-fix.not-loose

{line} is in the longest part of the network and is no dead end, so it stays

## network-fix.part-too-long

the part {line} is in is {metres} m long, not under {shorter_than} m

## network-fix.dead-end-too-long

the dead end {line} is {metres} m long, not under {shorter_than} m

## network-fix.id-too-large

{id} is a number too large for the node's code

## network-fix.cuts-off

nothing changed: the fixes would cut lines off that are joined to the rest now: {lines}. Leave out the one that takes away what they hang on, or ask in the same call, before it, for the snaps and splits that join them to the lines that stay.

## network-fix.removes-too-much

nothing changed: that would remove {percent}% of the network, counting what you removed before; the most is {most}%, or {most_lines} lines. The user can remove more with the {{template.label:curio.builtin/edit-features}}'s In a box.

## network-fix.other-key

nothing changed: the edits {editor} holds of this layer name its lines by {editor_key}, not by {key}. Check the network again with key {editor_key}, then give the ids it answers. When that check does not take {editor_key} as the key, tell the user that those edits have to leave the list before you can write here.

## network-fix.not-applied

nothing changed: after the edits {editor} holds already, these fixes do not come out as they were worked out, as after an edit that changes a line's id. Tell the user to look for such an edit in its list.

## network-fix.not-composed

nothing changed: {editor} does not take the edits these fixes came out as. Tell the user that they cannot be written there.

## network-fix.code-too-long

nothing changed: the code of {editor} would be {count} characters long, and the most is {most}. Tell the user to run the node, then to put a second {{template.label:curio.builtin/edit-features}} between it and the map, where you can go on.

## network-fix.holds-a-key

nothing changed: a key saved in Curio stands in an edit {editor} holds already, in a comment of its code, or in the id of a line, and what you write there cannot hold it. Tell the user to take it out, in the node's code or in the data.

## network-fix.changed-meanwhile

{editor} took other edits while you worked, so it keeps them and nothing changed: check the network again

## network-fix.input-changed

what feeds {editor} changed while you worked, so nothing changed: check the network again

## network-fix.private-no-saved

a key {name} saved made the results {name} sees, so only {name} reads them, and everyone in this dataflow reads what a fix writes, so nothing changed. The dataflow has no other output to mend instead. Tell {name} that once {owner} runs and saves the dataflow, you can mend its saved output.

## network-fix.new-line

{id} from {of}

## network-fix.new-lines

These lines are new, each a part of the line it was cut from: {ids}. Both parts of a line that was split keep the whole line's values, its length among them, so a sum of the lengths counts that line twice.

## network-fix.columns-left

The new lines have no value in {columns}, which an edit cannot carry.

## network-fix.left-out

Places that needed no fix of their own, since another one mended them too: {places}.

## network-fix.place-end

the end of {line} at {to}

## network-fix.place-ends

the ends on {to}

## network-fix.place-crossing

the crossing of {line} and {to}

## network-fix.place-join

the piece missing between {line} and {to}

## network-fix.place-duplicate

{line}, drawn twice with {to}

## network-fix.place-cuts-off

mending it would cut off lines that are joined to the rest now: {lines}

## network-fix.place-removes-too-much

with it the agent would have removed {percent}% of the network, and the most is {most}%, or {most_lines} lines

## network-fix.place-too-far

the end of {line} that can move is {metres} m from {to}, past the tolerance of {reach} m

## network-fix.place-ends-on

{line} ends on {id}, which has no corner there

## network-fix.place-gone

another fix removed {id}

## network-fix.by-kinds

{summary}, in {edits}: {kinds}.

## network-fix.mended

That mended {mended} places: the {found} of this sort that the check found, and {came_up} that came up as the fixes changed the lines.

## network-fix.mended-some

There were {places} places: the {found} of this sort that the check found, and {came_up} that came up as the fixes changed the lines. The fixes mended {mended} of them.

## network-fix.mended-found

That mended {mended} of the {places} of this sort that the check found.

## network-fix.mended-all

That mended the {places} of this sort that the check found.

## network-fix.needed-none

{count} of them needed no fix of their own, since others mended them too.

## network-fix.needed-none-one

One of them needed no fix of its own, since another one mended it too.

## network-fix.left-mended

{count} of the mended places were to be kept, and the fixes of others mended them too: {places}.

## network-fix.left-mended-one

One of the mended places was to be kept, and the fix of another mended it too: {place}.

## network-fix.lines-now

The network has {after} lines now, where it had {before}: {changes}.

## network-fix.lines-more

{count} more from the cuts

## network-fix.lines-fewer

{count} fewer from the removals

## network-fix.no-such-place

Nothing changed: the check finds no place of this sort.

## network-fix.none-mended

Nothing changed. The check finds {places} of this sort.

## network-fix.none-left

Nothing of this sort remains.

## network-fix.kept

Kept as they are: {places}.

## network-fix.not-mended

Not mended, {places}: {whys}.

## network-fix.waiting

Still to mend: {places}, since the mending stopped after {count} fixes.

## network-fix.stopped

Still to mend: {places}, since the mending stopped at those it could not mend.

## network-fix.no-room

Still to mend: {places}, and the list of {editor} is full. To go on, run the node, then put a second {{template.label:curio.builtin/edit-features}} between it and the map, where the rest can be mended.

## network-fix.other-kinds

Problems of other sorts that the check finds now: {kinds}.

## network-fix.parts-as-before

Cut off from the rest, as before: {parts}.

## network-fix.parts-joined

Cut off from the rest: {parts}, where there were {before}, since the fixes joined the others.

## network-fix.landed

Everyone in the dataflow sees the fixes, and each can be undone from this chat, or all at once.

## network-fix.drawn-already

The fixes are drawn already in {nodes}.

## network-fix.at-the-next-run

{nodes} will take them at the next run of {editor}, or with Commit edits on it.

## network-fix.go-on

Ask the user whether to go on. If so, make the same call again, with this answer's left, if it has one.

## network-fix.go-on-without

Make the same call again, with this answer's left, if it has one, and those not mended added to it, each by its lines and why.

## network-fix.unfit

The check finds no place for these entries of the left you gave, so name them to nobody: {places}.

## network-fix.summary

{count} fixes in {editor}

## network-fix.summary-one

1 fix in {editor}

## network-fix.so-far

Fixes made for this message so far in {editor}: {count} ({kinds}); their edits in its list: {edits}. Lines they added to the network, each a part of a line they cut: {added}; lines they removed from it: {removed}.

## network-fix.did-snap-end

{count} moved a line's end onto another line

## network-fix.did-corner

{count} gave a line a corner where others end

## network-fix.did-split

{count} cut two lines where they cross

## network-fix.did-join

{count} joined two lines across a gap

## network-fix.did-near-duplicate

{count} removed a line drawn twice

## network-fix.did-cut-off-part

{count} removed a part cut off from the rest

## network-fix.did-dead-end

{count} removed a dead end

## network-fix.snap-end

Snapped the end of {line} onto {to}

## network-fix.snap-end-label

{by}, snap end

## network-fix.corner

{to}: a corner where {count} lines end on it

## network-fix.corner-one

{to}: a corner where 1 line ends on it

## network-fix.corner-label

{by}, corner

## network-fix.split

Split {line} and {to} where they cross

## network-fix.split-label

{by}, split at a crossing

## network-fix.join

Joined {line} to {to}, {metres} m away

## network-fix.join-label

{by}, join ends

## network-fix.near-duplicate

Removed {line}, drawn twice with {to}

## network-fix.near-duplicate-end

Removed {line}, drawn twice with {to}, and snapped the end of {ended} onto {to}

## network-fix.near-duplicate-ends

Removed {line}, drawn twice with {to}, and snapped the ends of {ended} onto {to}

## network-fix.near-duplicate-label

{by}, drawn twice

## network-fix.cut-off-part

Removed {lines}, cut off from the rest ({metres} m)

## network-fix.cut-off-part-label

{by}, cut off from the rest

## network-fix.dead-end

Removed the dead end {line} ({metres} m)

## network-fix.dead-end-label

{by}, dead end

## network-fix.line-undone

{title} (undone)

## network-fix.line-undone-since

{count} of them undone since

## network-fix.line-left

left as they are: {lines} {why}

## network-fix.summary-save

Turned on Save output of {editor}

## network-fix.saves-already

nothing changed: Save output dataset is on already in {editor}, so {saves}

## network-fix.saves

each run of the node by the user keeps the network in the user's Data Catalog, under Saved outputs, by the node's name. {run}

## network-fix.saves-for-owner

each run of the node by {owner}, who owns this dataflow, keeps the network in {owner}'s Data Catalog, under Saved outputs, by the node's name. A run of {name}'s own saves nothing. {file}

## network-fix.run-commit

The user starts one with Commit edits on the node, which runs the nodes below it too.

## network-fix.run-play

The user starts one with Run this node on the node.

## network-fix.guest-save

nothing changed: {why}. {file}

## network-fix.file

Each run of {node} writes the network to a file, which its Download button saves.

## network-fix.file-to-connect

a {{template.label:curio.builtin/data-export}} node connected to {editor}

## cell-file.empty

no file: the cell is empty

## cell-file.a-list

no file: the cell holds a list, {count} long; name one of its items by its index, from 0

## cell-file.not-text

no file: the cell holds a number, a dictionary or another value that is no text, so it names no file

## cell-file.server-path

no file: the cell holds a path on the server, which is not read. Only a collection's media link, /api/datasets/<id>/media/<file id>, names a file

## cell-file.data-url

no file: the cell holds a picture written into it as a data: URL, which is not read

## cell-file.base64

no file: the cell holds base64 text, which is not read

## cell-file.signed-link

no file: the cell holds a signed media link, which is not read. Only a collection's media link, /api/datasets/<id>/media/<file id>, names a file

## cell-file.other-api

no file: the cell holds a path of Curio's that is no collection's media link, which is not read

## cell-file.web-address

no file: the cell holds a web address, which is not fetched

## cell-file.not-a-file

no file: the cell holds a media link that names no file of a collection

## cell-file.two-folders

no file: the cell's media link names more than one run's folder

## cell-file.other-text

no file: the cell's text names no file

## cell-file.no-asker

no file: no one is known to have asked for this turn, and a file is read only as the person who asked reads it

## cell-file.not-read

no file: {why}

## output-picture.row-invalid

row must be a whole number from 0: the position of one row of the output, as node.output.read gives each row it lists

## output-picture.no-row-given

row names the row whose file to see: a whole number from 0, the position node.output.read gives each row it lists

## output-picture.index-invalid

index must be a whole number from 0, naming one item of a cell that holds a list

## output-picture.at-invalid

at must be a number of seconds from 0, naming a frame of a video; leave it out for the frame its poster shows

## output-picture.area-invalid

area must be the left, top, right and bottom sides of a part of the picture, each a fraction from 0 to 1 of its width or height, such as [0, 0.25, 0.5, 0.75] for the middle of its left half; leave it out for the whole picture

## output-picture.name-not-text

column must be the name of one column of the output, as text

## output-picture.part-invalid

part must be a whole number from 0, naming one of the inputs a node of several hands on

## output-picture.which-part

node {node_id}'s output has {count} parts: name the one to see with part, from 0

## output-picture.no-part

node {node_id}'s output has {count} parts, counted from 0, so it has no part {part}

## output-picture.browser-only

no picture: node {node_id} runs only in a browser, so the server holds none of its output

## output-picture.no-output

no picture: node {node_id} has no output on the server yet; it has one once it runs

## output-picture.not-a-table

no picture: that output is no table and no raster, so it names no file

## output-picture.no-row

no picture: the output has {count} rows, counted from 0, so it has no row {row}

## output-picture.no-column

no picture: the output has no column {column}. Its columns are {columns}

## output-picture.which-column

no picture: row {row} names {count} files, in {columns}; name the one to see with column

## output-picture.no-file

no picture: no cell of row {row} holds a collection's media link; name the column whose file to see with column

## output-picture.no-list

no picture: the cell holds no list, so it takes no index; leave index out

## output-picture.no-item

no picture: the cell's list holds {count} items, counted from 0, so it has no item {index}

## output-picture.too-large

no picture: row {row} of the output holds more than {bytes} bytes, more than a read takes

## output-picture.not-drawn

no picture: {why}

## output-picture.taken

the server drew {what} from {whose}, {width} × {height} pixels, and the picture comes with this result

## output-picture.not-sent

no picture was sent: the model's server refused a request that carried a picture, so the rest of this turn sends none. The server drew {what}, {width} × {height} pixels, and the user's chat shows it

## output-picture.text-instead

this model takes no pictures, so no picture was sent. What {what} says of itself:
{details}

## output-picture.withheld-read-instead

not run: no picture can be sent in this turn, since the model's server refused a request that carried one. These reads tell of the output without a picture: {tools}

## output-picture.a-rows-file

row {row}'s file in {column}

## output-picture.a-rows-item

item {index} of row {row}'s {column}

## output-picture.at-a-time

{file}, its frame at {at} seconds

## output-picture.a-part

the part at {area} (left, top, right, bottom) of {file}

## output-picture.the-raster

the raster node {node_id} returned

## output-picture.last-results

the dataflow's last results

## output-picture.saved-output

the dataflow's saved output

## output-picture.seen-in-an-earlier-turn

[This turn saw a picture of a file node {node_id}'s output names. A picture stays in the turn that saw it: call node.output.picture again to see it now.]

## output-rows.one-way

give at most one of where, top, values and selected; with none of them, node.output.read gives the output's kind, columns and first rows

## output-rows.where-invalid

where is {"column": a column of the output, "op": one of =, !=, <, <=, >, >= and in, "value": a number, a text, or true or false, and for in a list of at most {most} of them}, such as {"column": "height_m", "op": ">", "value": 200}

## output-rows.top-invalid

top is {"column": a column of the output, "n": a whole number from 1 to {most}, "order": "largest" or "smallest", largest when left out}, such as {"column": "height_m", "n": 20}

## output-rows.values-invalid

values must list the values to find, at most {most} of them, each a number or a text of at most {chars} characters, such as [1142, 1207]

## output-rows.values-column

values are found in one column: name it with column, such as "building_id"

## output-rows.selected-invalid

selected must be true: it reads the rows selected in one view of the node, named by view when the node has several: an agent's selection or, when none stands there, that of the person you work for

## output-rows.name-not-text

{name} must be text

## output-rows.part-invalid

part must be a whole number from 0, naming one of the inputs a node of several hands on

## output-rows.which-part

node {node_id}'s output has {count} parts: name the one to read with part, from 0

## output-rows.no-part

node {node_id}'s output has {count} parts, counted from 0, so it has no part {part}

## output-rows.no-selection

nobody has selected rows in {view}: node.read lists each view's agent selection by its count, and the message you answer lists what the person you work for selected

## output-rows.no-selection-in-context

no agent has selected rows in {view}, and what the person you work for selected is not in your context: read it by its values, with column, when you know them, or ask which rows they mean

## output-rows.own-which-view

the person you work for has a selection in several views of {node}: name one with view: {views}

## output-rows.own-no-values

the person you work for has selected {count} in {view}, and their message names none of them, so they cannot be found here: ask which ones they mean

## output-rows.own-tiles

{view} selects the tiles of its map, which are rows of no table, so there are none to read. The person you work for has selected {count} there, by {field}: {values}.

## output-rows.own-selection

The person you work for selected these.

## output-rows.own-selection-not-exact

The person you work for selected {rows} rows here, and their message names them by {values} values of {field}, which {count} rows of this output hold: these are not exactly the rows they selected, so say so.

## output-rows.own-selection-in-a-part

The person you work for selected {rows} rows here, and their message names them by {values} values of {field}. These are the {count} rows of part {part} alone that hold one of those values. The node's other inputs may hold some too: read each with part. Never say that these are the rows they selected.

## output-rows.agents-and-own

An agent selected these. The person you work for has another selection there, of {count}, which their message lists.

## output-rows.not-on-the-server

the rows of {view} are not on the server: its document loads them in the browser

## output-rows.tiles

{view} selects the tiles of its map, which are rows of no table, so there are none to read. The agent's selection there, by {field}: {values}.

## output-rows.refused

{words}

## output-rows.too-large

the rows asked hold more than {bytes} bytes, more than a read takes: ask for fewer
