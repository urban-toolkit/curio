# Tools

What a run is told of each tool it is granted, one section per tool by its id. A section's first
paragraph is the tool's description; `### Native` replaces it for a run that calls tools natively;
`### Parameters` gives the text of each parameter, by its path in the tool's parameters (`nodes.ref`
is the `ref` of each entry of `nodes`, and `widgets[]` an entry of `widgets`). The section
`parameters` holds the texts of the parameters several tools take. A tool a node package defines is
told in the `tools.md` of its package, in this same form, and the section `package-tool` holds the
texts of the parameters Curio adds to it. `### Messages` gives a tool's own words for messages of
`messages.md`, by their ids. A message that speaks of a check of a network or of its fixes is said in
those of `package-tool` for a package's tool that has no words of its own for it.

## dataflow.read

Read the dataflow as it is now, structure-first: every node (id, type, title, goal, content length, widgets, selection tags, agentSelections with each view's field and count but never its values, what a Data Pool or a Simple View is set to when it is not its default, and "pinned": true for a tile of the dataflow's dashboard) and ALL edges, plus each node's last runtime status and the dataflow's scenarios, each with its scenario set, its scenario-specific nodes, its shared context and its shared outcomes. A scenario the user dragged in from another project names its source: that project's and that scenario's names, or the status "project-gone" or "scenario-gone" when that project, or that scenario in it, no longer exists. Node content is elided: use node.read for one node's content, or params {"include": ["content"]} for the full spec (large).

### Parameters

- include: Pass ["content"] for the full spec, node content included (large).

## web.fetch

Fetch one public https URL and return its status, content type, and a bounded body preview. Params: {"url": "https://..."}. Use it to VERIFY endpoints, dataset ids, and API shapes, never to crawl. Private/internal addresses are refused; at most {{egress.calls_per_run}} web calls per run.

### Parameters

- url: One public https URL.

## web.search

Search the web for factual verification. Params: {"q": "<query>"}. Returns bounded {title, url, snippet} rows from this deployment's search provider (DuckDuckGo unless the operator named another), or an error that says why it could not search. At most {{egress.calls_per_run}} web calls per run.

### Parameters

- q: The search query.

## node.runtime.read

Read one node's LAST execution outcome: status, error traceback tail, stdout tail, output metadata, and whether the node's content changed since that run. Params: {"nodeId": "..."} (defaults to the node this agent is attached to). A node that never ran reports status "never-executed". A run of another member's that read a dataset the person you work for cannot read, or used that member's saved key, gives its status and times, empty tails and "textWithheld": true: never guess what it printed.

## node.read

Read one node whole, its code included, from the dataflow as it is now, an agent's selection in one of its views given as agentSelections: its view, field and count, never its values. Params: {"nodeId": "..."} (defaults to the node this agent is attached to). A chart or a map whose content is empty is not blank: once run, or once its dataflow is opened again, it draws the document Curio starts it with for its input, which is its content only after someone edits it.

## node.history.read

Read one node's history as Curio keeps it and its Provenance drawer lists it: each run of the node and each edit of it, newest first. Params: {"nodeId": "..."} (defaults to the node this agent is attached to). Each entry gives its id, the entry it descends from (parentId), its kind ("run" or "edit"), an edit's label (the agent or person that made it, or what it changed), who made it (by), when it started and ended, the kinds of data a run read and returned, and the length of its code (codeChars). Add "entryId": <an entry's id> for that entry's code and, for an edit that holds it, the code it replaced (before). A list or a code cut to fit says how much it left out (entriesElided, codeElided). Compare an entry's code with another entry's, or with the node's code now (node.read), to say what changed.

### Parameters

- entryId: An entry's id from this tool's list, for that entry's code. Omit it for the list.

## node.content.write

Replace one node's content. Params: {"nodeId": "...", "content": "..."}. The change lands at once, for everyone in the dataflow, and the user can undo it from the chat. A node someone changed while you worked keeps its own code, and the result says so.

### Parameters

- content: The node's complete new content.

## node.settings.write

Change the settings of ONE node already on the canvas, as picking them in the node does: a Data Pool's conflict modes, a Simple View's image column, or the values of its widgets. Params: {"nodeId": "...", "dataPool": {...}, "simpleVis": {...}, "widgets": {"<widget name>": <value>}}, each optional, at least one given. Each key a setting gives is picked and each key it leaves out stays as it is; {} puts the whole setting back to its default. The node's code, and every setting the request does not name, are left as they are. Never make a new node or rewrite content for a change these take. The change lands at once, for everyone in the dataflow, and the user can undo it from the chat.

### Parameters

- dataPool: The Data Pool's conflict modes to change: each mode given is picked, one left out stays, and {} puts both back to OVERWRITE.
- simpleVis: The Simple View's image column: {"imageColumn": "<column>"} shows that column alone, any one that holds images, image_url beside a thumbnail too, and {} shows again what the view shows by itself.
- widgets: A new value for each widget named, {"<widget name>": <value>}: a widget the node has, and a value its type and options take, as JSON.

## catalog.search

Search the project's Data Catalog. Params (all optional): {"q": "<text>", "format": "<fmt>", "origin": "<origin>"}. Returns dataset rows with id, name, format, origin, `installed`, and description. `installed` says whether this project uses the dataset: a row that says false is in the user's Data Catalog all the same. Catalog-lane candidates must come from these results only. Rows whose data file is resolved also carry `loader`: node content loads the dataset by that line, by its id, which the sandbox resolves when the node runs. For a dataset of several files it loads them all; when the node needs one, load that one alone with `part`, as `files` says.

### Parameters

- q: Text to search for.
- format: A dataset format.
- origin: A dataset origin.

## models.search

Search the Model Catalog: the trained models node code can run. Params (all optional): {"q": "<text>", "limit": <1 to {{models.search_max_rows}}>}; q matches a model's name, id, description and publisher. Returns model rows with id, name, task, runtime, origin, description, labels (the classes it answers, at most {{models.max_labels}}) and loader. Every row is a model this account has added, and so can run: origin "shipped" comes with Curio, "downloaded" is one of its own, added from the Discovery Catalog or imported. Copy the row's `loader` line into the node's code exactly as given (model = curio_load_model("<id>")); a model id that is not in these results does not run until the user adds it in the Model Catalog. Reads no network.

### Parameters

- q: Text to search for.
- limit: The most rows to return, 1 to {{models.search_max_rows}}.

## examples.read

Read Curio's worked examples: shipped dataflows that show how nodes, code and specs fit together. Params (optional): {"key": "<key from the list>"}. With no key, returns the list: each example's key, title and one line on what it shows. With a key, returns that example's line and its Trill (name, task, every node with its type and content, every edge), without layout. An unknown key is an error; call with no key for the keys. The datasets and node types a plan uses come from this project, not from an example. Reads no network.

### Parameters

- key: An example's key, from the list this tool returns with no key. Omit it for the list.

## scenarios.search

Search the Scenario Catalog: the scenarios saved in this account's projects, this dataflow's own among them. Params (optional): {"q": "<text>"}; q matches a scenario's name, its description and its project's name. Returns scenario rows with key, name, description, project (the name of the project it is saved in), nodeCount and inThisDataflow (true for this dataflow's own scenarios); when it stops short, scenariosElided says how many rows it left out. A scenario of another project comes into this dataflow, with its saved results, when the user drags its card in from Scenario, Browse all: name the scenario and its project and tell the user so, rather than rebuilding it. Reads no network.

### Parameters

- q: Text a scenario's name, its description or its project's name contains.

## discovery.sources

List the data portals this deployment connects to, then the services that hold something to add with nothing for the user to fill in. Params: none. Returns rows with sourceId, name, provider, publisher, the formats it can deliver, whether it can be searched, and `credential`, in words and never the credential itself: `none needed`, `in place`, or `missing` when the source needs one that this account does not hold. Speak of a credential to the user only when it is `missing`. A service's row lists those `resources`, each with its resourceId and name. One with `returns`, what each request of it answers with, is an endpoint, and `bounds` says where it lies: west, south, east, north, in degrees. Reads no network and costs no web budget. External-lane dataset candidates must name a sourceId from these results.

## discovery.search

Search connected data portals LIVE. Params: {"q": "<text>", "sourceId": "<sourceId@major from discovery.sources, optional>", "format": "<fmt, optional>"}. PREFER naming a sourceId: without one this searches every portal at once and is charged one web call PER PORTAL, which can spend the whole per-run budget of {{egress.calls_per_run}} in a single request. Returns resource rows with sourceId, resourceId, name, publisher, formats and last-updated date - candidates must carry the sourceId and resourceId these results returned, never an invented one. What a service lists in discovery.sources is found too, and a search of that service alone costs no web call. A row with `returns` is an endpoint: search for one by what it is, such as "aerial photo", not by a city, and pick one whose `bounds` (west, south, east, north, in degrees) hold the place the user needs.

### Parameters

- q: Text to search for.
- sourceId: A sourceId@major from discovery.sources. Without one, every portal is searched and each is charged one web call.
- format: A format the resource must offer.

## discovery.acquire

Propose downloading ONE resource from a connected data portal into the Data Catalog, where it becomes an ordinary dataset, or adding ONE endpoint (a row with `returns`) to it, which downloads nothing. Params: {"sourceId": "<sourceId@major>", "resourceId": "<id from discovery.search results>", "format": "<one of the formats that result listed, optional>"}. The user reviews the proposal; nothing is downloaded and nothing is added to the catalog without their approval. This never writes fetch code, and it never installs a dataset into a dataflow - that is dataset.install.

### Parameters

- sourceId: The source's sourceId@major.
- resourceId: A resourceId from discovery.search or discovery.sources results.
- format: One of the formats that result listed. An endpoint takes none.

## packages.catalog

List the Nodes Catalog's node packages with this project's install state. Params (optional): {"q": "<text>"} substring filter. Returns rows with dirName, packageId, name, description, installed, and builtin. Recommendation candidates must come from these results only; builtin packages are always present and are never proposed.

### Parameters

- q: Text a package's name or description must contain.

## packages.resolve

Resolve one or more catalog packages against this account's installed set. Params: {"dirNames": ["<dirName from packages.catalog>", ...]}. Returns each package's requested permissions, its python/js dependencies, the packages it names in dependencies.packages (packageDeps), which adding it adds, and the public functions its modules define (functions: by module, each with its call and its docstring's first paragraph), which a template of the package, or of a package that names it in dependencies.packages, imports; plus any version conflicts. Use it to enrich an identify/recommend answer before proposing an install, and to find the functions a node's code can import.

### Parameters

- dirNames: dirNames from packages.catalog results.

## dataflow.plan.write

Change the dataflow graph with a plan, by ending a reply with a dataflowPlan block (not a toolRequest). The plan is checked whole, then lands step by step for everyone in the dataflow, its nodes with no code, and the user can undo it from the chat as one change; when someone removes a node it joins meanwhile, it stops there and its result says what was left undone: {"dataflowPlan": {"goal": "...", "nodes": [{"ref": "n1", "nodeType": "<packageId>/<templateId>", "title": "...", "intent": "...", "widgets": [...], "dataPool": {...}, "simpleVis": {...}}], "edges": [{"from": "n1", "to": "<ref or existing node id>", "kind": "data"|"interaction"}], "scenarios": [...], "removeNodes": ["<existing node id>"], "removeEdges": ["<existing edge id>"]}}. {{include:rules/plan-rules.md}}

### Native

Change the dataflow graph: the arguments are the plan, which lands step by step; the user can undo it. {{include:rules/plan-rules.md}}

### Parameters

- goal: What the plan achieves, in one line.
- nodes.ref: A short id, unique in this plan, that edges name.
- nodes.nodeType: A <packageId>/<templateId> id from the Available node templates list.
- nodes.title: The node's name, a short one, shown in its header; no two of the plan's nodes share one, nor one of them and a node the dataflow keeps, unless they sit in different scenarios, the kept node both in the one it is in now and in the one the plan moves it into.
- nodes.intent: One line: what this step does and produces.
- nodes.expects: The input or output this step expects, in one line.
- edges.from: A ref from this plan, or an existing node's id.
- edges.to: A ref from this plan, or an existing node's id.
- edges.toHandle: The target's input circle: in, in_1, in_2, ... Data edges only. A circle takes one connection, so one that holds a connection is named only once removeEdges frees it; an edge that names none takes the next free one.
- edges.fromView: Interaction edges only: the id of the map or plot of the from node, an Autark node of several views, whose selection alone the edge carries; leave it out for the whole node.
- edges.toView: Interaction edges only: the id of the map or plot of the to node, an Autark node of several views, that alone receives the selection; leave it out for the whole node.
- scenarios.name: A new scenario's name. One that feeds the shared outcomes of a set on the canvas joins that set.
- scenarios.nodes: A selection's nodes: refs of this plan or existing node ids. With scenario, the nodes to put in that scenario: the plan's new nodes, by ref, and nodes on the canvas in no box, by id, which keep their code and connections. No box takes a node another scenario lists in its shared context or outcomes.
- scenarios.scenario: A scenario of the dataflow, by its id or its name, whose box takes the nodes this entry lists; give it with nodes alone.
- scenarios.duplicateOf: A duplicate: the name of a scenario earlier in this list, whose nodes it copies.
- scenarios.copies: A duplicate: each node of that scenario to the ref its copy takes.
- scenarios.values: A duplicate: a copy's ref to the widget values it changes, {name: value}, each as JSON.
- scenarios.description: What it changes, in one line.
- scenarios.color: A #RRGGBB color; the next free one when absent.
- removeNodes: Existing node ids to remove.
- removeEdges: Existing edge ids to remove.

## dataset.install

Propose installing ONE dataset from the Data Catalog into this project. Params: {"datasetId": "<id from catalog.search results>"}. The user reviews the proposal; nothing is installed without their approval, and this never installs an agent.

### Parameters

- datasetId: A dataset id from catalog.search results.

## package.install

Propose installing ONE node package from the Nodes Catalog into this project. Params: {"dirName": "<the versioned dirName, e.g. curio.notes@1, from packages.catalog results or the one that follows 'package' in the parentheses that end its line of the 'Installed but NOT enlisted in this project' list>", "reason": "why this work needs it", "notes": [{"title": "...", "content": "<one finding>", "color": "<palette name or #RRGGBB>"}]}. The notes are optional: at most {{notes.max}} findings, each in a few sentences, that become notes once the package is enlisted; keep dirName and reason short. The user reviews the proposal through the package install dialog (permissions, dependencies, conflicts); nothing is installed without their approval. Built-in packages are always present and must never be proposed.

### Parameters

- dirName: The versioned dirName, such as curio.notes@1, from packages.catalog results or the 'Installed but NOT enlisted in this project' list.
- reason: Why this work needs the package.
- notes: Findings to add as notes once the package is enlisted: at most {{notes.max}}, each in a few sentences.
- notes.title: The note's title.
- notes.content: The finding the note states.
- notes.color: A palette name or #RRGGBB.

## node.create

Add ONE new node to the canvas, connected to the nodes that feed it. Params: {"nodeType": "<packageId>/<templateId>", "content": "...", "inputs": ["<node id>", ...], "title": "<the node's name, shown in its header>", "goal": "<one-line purpose>", "appearance": {"backgroundColor": "<palette name or #RRGGBB>"}, "widgets": [...], "dataPool": {...}, "simpleVis": {...}}: all but nodeType are optional; a note template renders title and backgroundColor, so give both for notes. inputs are the nodes that feed it, in order: the first is its input_0. When you cannot tell which feed it, leave inputs out and say in your reply which to connect. Leave content out and the node starts from the code its template comes with, as a package's does; a template whose starter is a node's whole content, such as a chart of the Vega-Lite package, takes no other. Set the template's widgets by name in "widgets", in a plan or a node.create alike. nodeType must be an id from the "Available node templates" list, never invented. The node lands at once with its connections, for everyone in the dataflow, and the user can undo it from the chat.

### Native

Add ONE new node to the canvas, connected to the nodes that feed it. A note template renders title and backgroundColor, so give both for notes. When you cannot tell which nodes feed it, leave inputs out and say in your reply which to connect. Leave content out and the node starts from the code its template comes with, as a package's does; a template whose starter is a node's whole content, such as a chart of the Vega-Lite package, takes no other. Set the template's widgets by name in widgets, in a plan or a node.create alike. The node lands at once with its connections, for everyone in the dataflow, and the user can undo it from the chat.

### Parameters

- nodeType: A <packageId>/<templateId> id from the Available node templates list, never invented.
- content: The node's content. Leave it out to start from the code the template comes with, and for a node that holds none, such as a {{template.label:curio.builtin/data-pool}}.
- inputs: The ids of the nodes that feed the new one, in the order of its input circles, input_0 first. Leave it out when you cannot tell which feed it.
- title: The node's name, shown in its header; without one, it is its template's label. A note's title is its heading.
- goal: The node's purpose, in one line.

## scenario.duplicate

Duplicate ONE scenario of the dataflow, as Duplicate scenario on its card does: its nodes are copied below them with their code, widgets and settings, each connection between them is copied, and each one into them from the shared context is wired into the copy too. The copy is a new scenario of the same set with the same shared context, named "Scenario N" in the next free color unless you name it, and it feeds no node yet. Params: {"scenario": "<id or name>", "name": "<new name>", "values": {"<original node id>": {"<widget name>": <value>}}}: name and values are optional. The copy lands at once, for everyone in the dataflow, and the user can undo it from the chat. The result gives the new scenario's id, and the id of each copy and of each copied connection by its original's id, for a plan that changes the copy: each copy holds its original's code, which there is no need to read.

### Parameters

- scenario: The scenario to copy: its id, or its name as dataflow.read lists it.
- name: The copy's name, one no scenario of the dataflow has; "Scenario N" when absent.
- values: The copies' new widget values, {"<original node id>": {"<widget name>": <value>}}: a widget the node has, and a value its type and options take, as JSON.

## package.draft.apply

Propose ONE built node package as a reviewed draft. Params: the typed build request, {"mode": "create"|"extend", "baseDigest": "<64-hex, extend only>", "manifest": {...}, "files": {"<path>": {"text"|"base64": "..."}}, The draft's identity is manifest.id + compatibility.major; the package id MUST be reverse-DNS (two or more dot-separated segments, e.g. curio.notes, never a single segment like curio-notes). An optional "target": "<packageId>@<major>" may restate it but must agree. Other params: "behaviorEntries": ["sources/<entry>.tsx", ...], "dependencies": {"python"|"js"|"packages": {name: constraint}}, "previewTemplates": [...], "nodes": [{"templateId": "...", "title": "...", "content": "...", "appearance": {"backgroundColor": "<palette name or #RRGGBB>"}}], "justification": "<the closest existing templates and why each is inadequate>"}. A draft that adds a template (every template of a create, a new one in an extend) needs the justification, which the user judges during review, and gives each new template a label no existing template has: one that already does the job is reused, not drafted again. The build service compiles/validates/previews the draft; the user reviews the diff, dependencies, and preview before anything installs. Never claim the package exists before the user applies it.

### Native

Propose ONE built node package as a reviewed draft, from the typed build request in the params. Its identity is manifest.id + compatibility.major; the id MUST be reverse-DNS (two or more dot-separated segments: curio.notes, never curio-notes), and an optional "target": "<packageId>@<major>" must agree with it. A draft that adds a template (every template of a create, a new one in an extend) needs the "justification" and gives each new template a label no existing template has: one that already does the job is reused, not drafted again. The user reviews the built draft's diff, dependencies and preview before anything installs. Never claim the package exists before the user applies it.

### Parameters

- baseDigest: The installed target's 64-hex digest. Extend only.
- target: <packageId>@<major>, which must agree with the manifest.
- manifest: The package manifest, as JSON.
- files: Each file path mapped to {"text": ...} or {"base64": ...}.
- behaviorEntries: The behavior sources, such as sources/<entry>.tsx.
- dependencies: {"python"|"js"|"packages": {name: constraint}}.
- previewTemplates: The ids of the templates to preview.
- nodes: Nodes to add once the package is applied.
- nodes.templateId: A template id from the manifest.
- nodes.title: The node's title.
- nodes.content: The node's content.
- justification: The closest existing templates, and why each is inadequate. Needed when the draft adds a template.

## dashboard.read

Read the dataflow's dashboard as it is now: the page anyone with its link opens, where each pinned node is a tile. Params: none. Returns the tiles in the dataflow's order, each with its nodeId, title and kind; its controls, the widgets the tile shows, each with its value and viewersChange, whether a visitor may change it on the page; its place (x, y) and size (width, height), each "automatic" where the page lays the tile out; drawsFrom, the nodes whose outputs it draws, each "saved" with the dataflow, "computed on the server" or "computed in the browser" as the page opens; and cannotCarry, why the page is refused while the tile is pinned, when it is. No tiles means no node is pinned. Never guess what a tile shows beyond what this returns.

## dashboard.write

Change the dataflow's dashboard as the pin in a node's header and the dashboard's Save layout do: pin nodes, each a tile of the page, unpin them, and place and size tiles. Params: {"pin": ["<node id>", ...], "unpin": ["<node id>", ...], "place": [{"node": "<node id>", "x": <number>, "y": <number>, "width": <number>, "height": <number>}, ...]}, each optional, at least one given. A tile with no place or size is laid out by the page, 880 wide and 560 high, and the page scales every tile to fit the window. An unpinned node keeps its place for when it is pinned again. Only the dataflow's owner places and sizes tiles: when someone else asks, pin or unpin what they ask and leave place out. A node whose spec loads its own data cannot be a tile. The change lands at once, for everyone in the dataflow, and the user can undo it from the chat.

### Parameters

- pin: The ids of the nodes to pin, each a tile from then on.
- unpin: The ids of the nodes to unpin, which leave the dashboard.
- place: Each tile's place and size, one item per tile: node, its node's id; x and y, its top left corner; width and height; each pair given whole, as dashboard.read gives them. A node placed is pinned already or pinned in the same call.

## dashboard.try

Try the dashboard's controls as a visitor of its page does: run the dataflow with control values you pick, then read the rows each tile draws from. Params: {"values": {"<node id>": {"<widget name>": <value>}}}. Returns the tiles, each with its nodeId, title and drawsFrom: each node whose output the tile draws, with what the run made, as node.output.read gives it but with up to 20 first rows, or its status: "unchanged", which the values do not reach, so it shows its saved output; "computed in the browser", which only the page runs, the tile named in needTheBrowser; "failed", with its error; or "skipped", with why. A try draws nothing, so tell what its rows hold and never guess how a tile would look, such as a chart's axes or a map's zoom. A try changes nothing and keeps nothing: not the controls' values, not the dataflow. It runs as a visitor's run does, with no API key, so a node that reads one fails and says so. Each person has a few tries a minute.

### Parameters

- values: The values to try, {"<node id>": {"<widget name>": <value>}}: each a control dashboard.read lists with viewersChange true, and a value its kind takes, as JSON.

## node.output.read

Read what one node made, as the canvas of the person you work for shows it: its last result, whoever in the dataflow ran it, else the dataflow's saved output. A chart's or a map's output is the data it was given; read its spec with node.read. Params: {"nodeId": "..."} (defaults to the node this agent is attached to). Returns source ("last" for its last result, "saved" for the dataflow's saved output) and output: its kind, its columns and their types (at most 60), its row count, its coordinate system and its first rows, with saved keys taken out. A node only a browser runs, such as a map that loads its own data, reports status "browser-only"; a node with no output yet, "no-output"; an output whose first rows are too large to read, "too-large". For rows by a condition, add one of "where": {"column": "...", "op": ">", "value": <value>} (op one of =, !=, <, <=, >, >=, in), "top": {"column": "...", "n": <n>, "order": "largest"}, "values": [<value>, ...] with "column", or "selected": true, the rows selected in the node's view, an agent's selection or else the user's own, which selection then says; add "part": <n> for one of the inputs a node of several hands on, as a chart or a pool does. Returns count, how many rows match, and rows, at most 50, each its position in the output (row) and its cells, long ones cut; notShown lists the positions of those left out; tie, when a top's cut falls in a tie: the value there (at), how many rows past the cut hold it too (count) and the first of their positions. Never guess what an output holds beyond what this returns.

### Native

Read what one node made, as the canvas of the person you work for shows it: its last result, whoever in the dataflow ran it, else the dataflow's saved output; a chart's or a map's output is the data it was given. Returns source ("last" or "saved") and output: its kind, its columns and their types, its row count, its coordinate system and its first rows, saved keys taken out; or status "browser-only", "no-output" or "too-large". Give one of where, top, values or selected for rows by a condition: count, how many rows match, and rows, at most 50, each its position in the output (row) and its cells, long ones cut; notShown lists the positions of those left out; tie, when a top's cut falls in a tie: the value there (at), how many rows past the cut hold it too (count) and the first of their positions. Never guess what an output holds beyond what this returns.

### Parameters

- where: One condition on a column of the output: column, op and value; for in, a list of values.
- top: The n rows with the largest or the smallest values of a column: column, n and order.
- values: Values to find in one column, each as JSON, as the column holds them.
- column: The column values are found in. On a view, its key field when left out.
- selected: true reads the rows selected in the node's view: an agent's selection, which node.read counts, or, when none stands there, the one the user's message carries. selection says when it is the user's, and when these are not exactly the rows they selected.
- view: The Autark view whose selection selected reads, by its id, for a node of several views.
- part: One of the inputs a node of several hands on, as a chart or a pool does, from 0, in their order. A list, a tuple or a dict a node returned is one output.

## node.output.picture

See one image a node made: a photo, a video's frame or a recording's spectrogram that a row of its output names, or a raster the node returned, drawn on the server at most 1,600 pixels on a side; its picture comes with the result. The output is the one node.output.read reads. Params: {"nodeId": "...", "row": <position>} (nodeId defaults to the node this agent is attached to), row being the position node.output.read gives each row, from 0. Add "column" when the row names more than one file, "index" for an item of a cell that holds a list, "at": <seconds> for a video's frame shown at that time (else the frame its poster shows), "area": [<left>, <top>, <right>, <bottom>], each a fraction from 0 to 1, for a closer look at a part of the picture (a raster's in shades of its own, which do not compare with the whole's), "part" for one of the inputs a node of several hands on; a raster takes area and part alone. Only a collection's media link names a file, and a file not cached on this machine is not fetched. At most {{pictures.per_turn}} pictures a turn, with view.picture's. A model that takes no pictures gets what the file says of itself instead, and a result that brings no picture says why.

### Native

See one image a node made: a photo, a video's frame or a recording's spectrogram that a row of its output names, or a raster the node returned, drawn on the server at most 1,600 pixels on a side; its picture comes with the result. The output is the one node.output.read reads. A raster takes only nodeId, area and part. Only a collection's media link names a file, and a file not cached on this machine is not fetched. At most {{pictures.per_turn}} pictures a turn, with view.picture's. A model that takes no pictures gets what the file says of itself instead, and a result that brings no picture says why.

### Parameters

- area: A closer look at a part of the picture, drawn as large as the whole: its left, top, right and bottom sides, each a fraction from 0 to 1 of the picture's width or height, such as [0, 0.25, 0.5, 0.75] for the middle of its left half. A raster's part has shades of its own, which do not compare with the whole's. Leave it out for the whole.
- row: The row's position in the output, from 0, as node.output.read gives it.
- column: The column whose file to see, when the row names more than one.
- index: One item of a cell that holds a list, from 0.
- at: A video's time in seconds, from 0, for the frame shown at that time. Leave it out for the frame its poster shows.
- part: One of the inputs a node of several hands on, as a chart or a pool does, from 0, in their order. A list, a tuple or a dict a node returned is one output.

## view.select

Select rows in a chart, a map or any other view for everyone in the dataflow, by the view's own key field: a Vega-Lite point selection's fields, an Autark view's selectFields, or the field any other view's document names where its template declares, as its node's views skill says. Params: {"nodeId": "...", "view": "<Autark view id>", "layer": "<map layer>"} with exactly one of "values": [<key value>, ...], "where": {"column": "...", "op": "=", "value": <value>} (op one of =, !=, <, <=, >, >=, in), "top": {"column": "...", "n": <n>, "order": "largest"}, "problems": {"tolerance": 3, "key": "<the check's key>"} and "clear": true, which takes the agent's selection off. problems selects the lines in the problems network.check finds in the map's network, however many: Curio finds them again, so no id is written. "kinds" inside it, a list of some of end, crossing, touch, duplicate and part, takes those kinds alone. where and top read the dataflow's last results, whoever ran them, else its saved output; values must be values that data holds; at most {{selections.id_cap}}. A view whose data only a browser holds takes values alone, from the owner's agent. A map whose basemap has "isPick" selects its tiles, which are rows of no table: values alone, each a tile's zoom/column/row, such as "17/33632/48716", at most {{selections.id_cap}} tiles of its "pickZoom". Returns which data it read and how many the user's view shows, or how many tiles. The change lands at once, and the user can undo it from the chat.

### Native

Select rows in a chart, a map or any other view for everyone in the dataflow, by the view's own key field: a Vega-Lite point selection's fields, an Autark view's selectFields, or the field any other view's document names where its template declares, as its node's views skill says. Give exactly one of values, where, top, problems and clear. where and top read the dataflow's last results, whoever ran them, else its saved output; values must be values that data holds; at most {{selections.id_cap}}. A view whose data only a browser holds takes values alone, from the owner's agent. A map whose basemap has "isPick" selects its tiles, which are rows of no table: values alone, each a tile's zoom/column/row, such as "17/33632/48716", at most {{selections.id_cap}} tiles of its "pickZoom". Returns which data it read and how many the user's view shows, or how many tiles. The change lands at once, and the user can undo it from the chat.

### Parameters

- view: The id of the Autark view to select in, for a node of several views.
- layer: The map's layer to select in, by its title or its table, when more than one takes a selection, or the map's tiles do.
- values: The key values to select, each as JSON, as the view's key field holds them, or the ids of a map's tiles.
- where: One condition on a column of the view's data: column, op and value; for in, a list of values.
- top: The n rows with the largest or the smallest values of a column: column, n and order.
- problems: The lines in the problems that network.check finds, however many, so no id is written. kinds: which kinds, every one when left out; tolerance and key: the check's.
- clear: true takes the agent's selection off the view.

## view.picture

See one chart, map or plot as the person you work for sees it now: their open tab draws the view, and its picture comes with the result. Params: {"nodeId": "..."} (defaults to the node this agent is attached to) for a node whose template declares a view, such as a Vega-Lite chart, or an Autark node's first map (its first plot when it draws no map); add "view": "<a view's id>" for another map or plot of an Autark node. The picture shows the results that person's canvas holds, and only they see it. At most {{pictures.per_turn}} pictures a turn. A model that takes no pictures gets the view's node as text instead, and a result that brings no picture says why: no tab of theirs open, a view that has drawn nothing yet, a node that draws no view, or a view its node draws no picture of.

### Parameters

- view: The id of one map or plot of an Autark node, as its document names it. Leave it out for a chart, or for the node's first map (its first plot when it draws no map).

## dataflow.try

Run the nodes you name on the server with widget values you pick laid over the dataflow's own, and read what each made. Params: {"nodeIds": ["<node id>", ...], "values": {"<node id>": {"<widget name>": <value>}}}. nodeIds defaults to the node this agent is attached to; each value is tried on a widget of a named node or of a node above one, in a run that keeps nothing, and without values the nodes run as they are. Nodes above that the values do not reach hand on what the canvas of the person you work for shows; the rest run as that person, with their saved keys and the datasets their runs may read. The result gives the try's number in this turn, how each planned node ended and each named node's output: its kind, columns and types, row count and up to 20 first rows. Add "checks": {"<node id>": [<check>, ...]} to run node.check's checks on all of what a named node made in the try; its entry then holds checks, each answered as node.check answers it. A chart hands on the data it draws; a node only a browser runs is named, not run. Nothing is kept: the widgets, the dataflow and its saved outputs stay as they were. A try runs a bounded number of nodes, each within a time limit; a refusal says what to change.

### Native

Run the nodes you name on the server with widget values you pick laid over the dataflow's own, and read what each made. nodeIds defaults to the node this agent is attached to; values are tried on widgets of named nodes or of nodes above them in a run that keeps nothing; without values the nodes run as they are. Nodes above that the values do not reach hand on what the canvas of the person you work for shows; the rest run as that person. checks runs node.check's checks on all of what a named node made. Returns the try's number, how each node ended, and each named node's output (kind, columns, row count, up to 20 first rows) and checks. A node only a browser runs is named, not run. Nothing is kept: the widgets, the dataflow and its saved outputs stay as they were. A refusal says what to change.

### Parameters

- nodeIds: The ids of the nodes to run and read. Defaults to the node this agent is attached to.
- values: The widget values to try, {"<node id>": {"<widget name>": <value>}}: a widget the node has that takes a value, and a value its type and options take, as JSON.
- checks: The checks to run on what named nodes make in the try, {"<node id>": [<check>, ...]}, each list as node.check's checks, as JSON.

## node.check

Check all of what one node made, as the canvas of the person you work for shows it: its last result, whoever in the dataflow ran it, else the dataflow's saved output. Params: {"nodeId": "...", "checks": [<check>, ...]} (nodeId defaults to the node this agent is attached to), 1 to 10 checks, each one of: {"check": "column", "column": "<name>"}, the column is there; {"check": "type", "column": "<name>", "type": "number"}, its values are numbers, or text, boolean, date, time or geometry; {"check": "notEmpty", "column": "<name>"}, no value is missing, NaN or blank; {"check": "unique", "column": "<name>"}, no value twice; {"check": "range", "column": "<name>", "min": <value>, "max": <value>}, each value at least min and at most max, with "above" or "below" for a bound the value may not equal, one bound or two, a date or a time as its text; {"check": "among", "column": "<name>", "values": [<value>, ...]}, each value one of them; {"check": "rows", "min": <n>, "max": <n>}, the row count, one bound or two. A column is named exactly as the output names it. An empty value fails notEmpty alone: the other checks leave it out. Add "part": <n> for a node that shows several outputs, from 0. Returns source ("last" or "saved"), rows (the output's row count), and each check in the order given: check, what it checked in words; passed; failing, how many rows fail it, with failingRows, the first 5 of them with saved keys taken out; holds, the kind a type check found; count, a rows check's count; and why, when its column could not be read. A node only a browser runs reports status "browser-only"; a node with no output yet, "no-output". A check changes nothing and keeps nothing.

### Native

Check all of what one node made, as the canvas of the person you work for shows it: its last result, whoever in the dataflow ran it, else the dataflow's saved output. Give 1 to 10 checks, each named by check: column, the column is there; type, its values are of the type given (number, text, boolean, date, time or geometry); notEmpty, no value is missing, NaN or blank; unique, no value twice; range, each value at least min and at most max, or above and below for a bound it may not equal, a date as its text; among, each value one of values; rows, the row count within min and max. An empty value fails notEmpty alone. Returns source, rows, and each check: what it checked in words, passed, failing with failingRows (the first 5 rows that fail, saved keys taken out), holds, count or why. A node only a browser runs reports status "browser-only"; one with no output yet, "no-output".

### Parameters

- checks: The checks to run, 1 to 10, each an object whose check names it (column, type, notEmpty, unique, range, among or rows) with what that check takes.
- part: Which of the node's outputs to check, from 0, for a node that shows several.

## network.check

Check the network of lines a map draws, such as sidewalks or streets, for the places where its lines do not join, with the edits its {{template.label:curio.builtin/edit-features}} holds now, before any run. Params, each optional: {"nodeId": "...", "layer": "...", "key": "...", "tolerance": 3, "kind": "end", "from": 101}. nodeId is the map, or the {{template.label:curio.builtin/edit-features}} that feeds it, and defaults to the node this agent is attached to. Returns summary, the one part written to the user, whose numbers stand as they are: how many problems the whole network has, in how many lines and of which kinds, and which results were read. The rest is for your calls: nodeId, the map, with view, the map's id in a node of several; editor, the {{template.label:curio.builtin/edit-features}} read; layer; key, the column whose values name the lines; selects, the field view.select's values name in that layer, null when it takes no selection; and problems, at most 100, each with its number n, its kind, the ids of its lines and its place (at: longitude, latitude): end, metres short of to; crossing, with to; touch, lines end on to; duplicate, within metres of to; part, lines cut off, metres from to, its length in metres and whether it reaches the edge of the data. lines stop at about 4,000 characters; count is their number. notes, on a problem whose lines say something in words, such as a note, holds up to 3 such values a line, by line id, then column, of line, to and the first 5 of lines. A place they explain, as a street's name or a date does not, is no mistake: leave it, named in network.fix's left, and tell the user why. next is the from that goes on. It changes nothing.

### Native

Check the network of lines a map draws, such as sidewalks or streets, for the places where its lines do not join, with the edits its {{template.label:curio.builtin/edit-features}} holds now. nodeId is the map, or the {{template.label:curio.builtin/edit-features}} that feeds it. Returns summary, the one part written to the user, whose numbers stand as they are: how many problems the whole network has, in how many lines and of which kinds, and which results were read. The rest is for your calls: problems, at most 100, each with its lines' ids and its place: end, metres short of to; crossing, with to; touch, lines end on to; duplicate, within metres of to; part, lines cut off, metres from to. lines stop at about 4,000 characters; count is their number. notes, some of what its lines say in words, by line id, then column: a place they explain is no mistake, so leave it, named in network.fix's left, and tell the user why. key is the column of the ids; selects, the field view.select's values name in that layer, null when it takes none; next, the from that goes on. It changes nothing.

### Parameters

- layer: The layer of lines to check, by its title or its table, when the map draws several.
- key: The column that names each line, when neither the map nor its {{template.label:curio.builtin/edit-features}} names one.
- tolerance: How near a line an end that stops short of it is, in metres, from 0.5 to 10. 3 when left out.
- kind: The one kind of problem to list. The summary is of every kind.
- from: The number of the first problem to list: next, in an earlier answer.

## network.fix

Mend the network of lines a map draws, where network.check found that its lines do not join, or save it. Each fix becomes edits in the list of the {{template.label:curio.builtin/edit-features}} that feeds the map, labelled with the agent's name, as a person's edits there. Params: {"nodeId": "...", "layer": "...", "key": "...", "tolerance": 3, "kinds": ["end", ...], "left": [<place>, ...]}, with "fixes": [<fix>, ...] in place of kinds, or {"nodeId": "...", "save": true}. nodeId is the map, or the {{template.label:curio.builtin/edit-features}} that feeds it, and defaults to the node this agent is attached to; layer, key and tolerance are the check's. kinds, some of end, crossing, touch and duplicate, mends every place of them but those in left, at most 250 fixes; a place it cannot mend stays. fixes, 1 to 50, each one of: {"fix": "snap", "line": "<id>", "to": "<id>"}, the ends of line that stop within the tolerance of to move onto it; {"fix": "snap", "to": "<id>"}, to, the line that others end on, gets a corner at each end that lies on it; {"fix": "split", "line": "<id>", "to": "<id>"}, both are cut wherever they cross; {"fix": "join", "line": "<id>", "to": "<id>"}, the end of line nearest to goes on to it, over at most 5 times the tolerance and 25 metres; {"fix": "remove", "line": "<id>", "to": "<id>"}, line goes, drawn twice with to, and the ends that met it move onto to; {"fix": "remove", "line": "<id>", "shorterThan": <metres, at most 200>}, the cut-off part line is in goes, or line alone when it is a dead end. Give ids and metres alone. They are made in order, and one that does not fit refuses them all, with each reason. left names single places you leave as they are, up to 20: {"lines": ["<id>", ...], "why": "ends at a wall"}, lines one or two ids, however many lines a cut-off part has, and why a phrase that goes on from the ids, at most 120 characters. Returns what was mended and what is left: for kinds, summary for the user, and next and left for you. save turns on the {{template.label:curio.builtin/edit-features}}'s Save output dataset, so that its next run keeps the network in the Data Catalog, and returns whose Data Catalog it goes to, and when. The change lands at once, for everyone in the dataflow: the maps draw it, and the nodes below take it at the {{template.label:curio.builtin/edit-features}}'s next run. The user can undo it from the chat, a fix at a time or all at once.

### Native

Mend the network of lines a map draws, where network.check found that its lines do not join, or save it. Each fix becomes edits in the list of the {{template.label:curio.builtin/edit-features}} that feeds the map. Give kinds, fixes, or save alone. nodeId is the map, or the {{template.label:curio.builtin/edit-features}} that feeds it. Returns what was mended and what is left: for kinds, summary for the user, and next and left for you. The change lands at once, for everyone in the dataflow: the maps draw it, and the nodes below take it at that node's next run. The user can undo it from the chat, a fix at a time or all at once.

### Parameters

- layer: The layer of lines, as the check answered it.
- key: The column that names each line, as the check answered it.
- tolerance: The check's tolerance, in metres, from 0.5 to 10. 3 when left out.
- kinds: The kinds of problem to mend every place of but those in left, at most 250 fixes. A place it cannot mend stays.
- fixes: 1 to 50 fixes in place of kinds, by ids and metres alone, made in order, or none when one does not fit: snap with line and to, the ends of line that stop within the tolerance of to move onto it; snap with to alone: to, the line that others end on, gets a corner at each end that lies on it; split with line and to, both are cut wherever they cross; join with line and to, the end of line nearest to goes on to it, over at most 5 times the tolerance and 25 metres; remove with line and to, line goes, drawn twice with to; remove with line and shorterThan, in metres, at most 200, the cut-off part line is in goes, or line alone when it is a dead end.
- left: Single places left as they are, up to 20, each by one or two ids, however many lines a cut-off part has, and why, a phrase that goes on from them, such as ends at a wall.
- save: true turns on the {{template.label:curio.builtin/edit-features}}'s Save output dataset, so that its next run keeps the network in the Data Catalog. Give it alone.

## skill.read

Load the full instructions of one of this run's skills, listed in available_skills, before a task its description matches. Params: {"name": "<skill name>"}. Add "path": "<file path>" for one of the files its instructions name. A skill already in this conversation is not loaded again.

### Native

Load the full instructions of one of this run's skills, listed in available_skills, before a task its description matches. Give a path for one of the files its instructions name. A skill already in this conversation is not loaded again.

### Parameters

- name: The skill's name, as available_skills lists it.
- path: One of the skill's files, by its path in the skill, as its instructions or its list of files name it. Leave it out for the skill's instructions.

## delegate

Delegate one specialized capability to the agent that handles it, and receive its result. The capabilities you may delegate, and who handles each, are listed in your instructions.

### Parameters

- capability: The capability to delegate.
- inputs: What the delegate needs for the task, as a JSON object.

## package-tool

### Parameters

- view: The view, by its id, in a node of several.
- layer: The layer, by its title or its table, when the map draws several.
- key: The column that names each line, when neither the map nor its {{template.label:curio.builtin/edit-features}} names one.
- kind: The one kind of row to list. Every kind when left out.
- from: The number of the first row to list: next, in an earlier answer.
- save: true turns on the {{template.label:curio.builtin/edit-features}}'s Save output dataset, so that its next run keeps the edited layer in the Data Catalog. Give it alone.
- problems.tool: With "tool" inside problems, view.select selects the lines in the rows that tool lists, however many. tool is the id of one of your tools of a package that list rows of the lines a map draws. kinds are then that tool's, for rows that have some. key is the column that names each line, and every other key is that tool's own parameter.

### Messages

- network.which-editor: not run: {node} draws the edits of several {{template.label:curio.builtin/edit-features}} nodes. Give layer, the one of lines you mean, or nodeId, one of {editors}.
- network.no-lines: no layer that {node} draws is made of lines alone, so this tool has none to work on. Give nodeId, another map that draws the lines, or tell the user to give them a layer of their own.
- network.nothing-feeds: no node feeds {node}, so the server holds no lines of it. Tell the user to connect the node that gives the lines.
- network.no-input: the server holds no output of what feeds {node}, so there are no lines to read. Tell the user to run {above}, then call this tool again.
- network.no-editor-either: If the user wants lines changed here, tell them this too: such a change goes into a {{template.label:curio.builtin/edit-features}}, and none feeds {node} its lines. The {{agent.name:agent.curio.node-builder}} can add one, connected to what feeds {node}, and the user connects it to {node}.
- network.browser-only: only a browser holds what feeds {node}, so its lines cannot be read here. Tell the user to give it the lines from a node that runs on the server, such as {{template.label:curio.builtin/data-loading}}.
- network.private-no-saved: a key {name} saved made the results {name} sees, so only {name} reads them, and everyone in this dataflow reads what this tool answers. The dataflow has no other output to read instead. Tell {name} that once {owner} runs and saves the dataflow, you can call this tool on its saved output.
- network.unreadable-editor: {editor} cannot read its own code, so its edits are not known. Tell the user to put the code right, or to ask the {{agent.name:agent.curio.node-builder}} to, then call this tool again. The node says: {problem}
- network.edits-failed: the edits of {editor} do not apply to what feeds it, so its lines are not known. Tell the user to put that right in the node, then call this tool again. Its next run would say: {why}
- network.too-large: {node} draws {lines} lines of {corners} corners, and a tool takes at most {most_lines} lines and {most_corners} corners. Tell the user to keep a smaller area in the node that makes them.
- network.summary-results: Read from {results}.
- network.summary-with-edits: Read from {results}, with the edits switched on in {editor} ({edits}).
- network-fix.no-editor: nothing changed. The lines go from {above} straight into {node}, and this tool writes its changes only into a {{template.label:curio.builtin/edit-features}} between the two. The chat shows the user how to put one there: say so in a sentence, and that they can ask you again then.
- network-fix.other-key: nothing changed: the edits {editor} holds of this layer name its lines by {editor_key}, not by {key}. Call this tool again with key {editor_key}, and with ids of that column. When it does not take {editor_key} as the key, tell the user that those edits have to leave the list before you can write here.
- network-fix.not-applied: nothing changed: after the edits {editor} holds already, what this tool gave does not come out as it was worked out, as after an edit that changes a line's id. Tell the user to look for such an edit in its list.
- network-fix.not-composed: nothing changed: {editor} does not take the edits this tool gave. Tell the user that they cannot be written there.
- network-fix.changed-meanwhile: {editor} took other edits while you worked, so it keeps them and nothing changed: call this tool again
- network-fix.input-changed: what feeds {editor} changed while you worked, so nothing changed: call this tool again
- network-fix.private-no-saved: a key {name} saved made the results {name} sees, so only {name} reads them, and everyone in this dataflow reads what this tool writes, so nothing changed. The dataflow has no other output to work on instead. Tell {name} that once {owner} runs and saves the dataflow, you can call this tool on its saved output.
- network-fix.landed: Everyone in the dataflow sees the changes, and each can be undone from this chat, or all at once.
- network-fix.drawn-already: The changes are drawn already in {nodes}.
- network-fix.saves: each run of the node by the user keeps its lines in the user's Data Catalog, under Saved outputs, by the node's name. {run}
- network-fix.saves-for-owner: each run of the node by {owner}, who owns this dataflow, keeps its lines in {owner}'s Data Catalog, under Saved outputs, by the node's name. A run of {name}'s own saves nothing. {file}
- network-fix.file: Each run of {node} writes the lines to a file, which its Download button saves.
- change.settings-written: The settings of node {node_id} changed, for everyone in the dataflow; the user can undo it from this chat
- change.changed-meanwhile: node {node_id} was edited while you worked, so nothing was selected in it: call this tool again
- view-select.not-a-view: {node} draws no view, so nothing changed: this tool selects rows in a node that draws them, such as a Vega-Lite chart. Give nodeId, one that does.
- view-select.no-point-selection: {view} has no point selection, so it takes no selection and nothing changed. Tell the user to add a point selection over the column that names each row to its params, such as {"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}.
- view-select.problems-values: Values of {field} the rows hold: {count}. A row that holds none is not selected, and rows that share one are selected together.

## parameters

- nodeId: The node's id. Defaults to the node this agent is attached to.
- appearance.backgroundColor: A palette name or #RRGGBB.
- widgets: The node's widgets: values the user sets in its Widgets tab, which its code reads. A node whose type has no Widgets tab, such as a {{template.label:curio.builtin/edit-features}}, holds none.
- widgets[]: A widget: name, type, label, default, value, and options (choices, display, min, max, step, units).
- widgets.name: Letters, digits and underscores: the code places it as {{widgets.reference:name}}.
- widgets.label: What the Widgets tab shows beside the control.
- widgets.default: The value until one is set, as JSON: 2.5, true, [1, 5] or "north".
- widgets.value: The value it holds over its default, as JSON.
- dataPool: A Data Pool node's conflict modes, each OVERWRITE when absent; it holds no content.
- dataPool.insideChart: How the selects of one chart combine.
- dataPool.betweenCharts: How the latest selections of the charts linked to the pool combine.
- simpleVis: A Simple View node's image column; it holds no content.
- simpleVis.imageColumn: The one image column it shows, by name, any that holds images; when absent, every image column but an image_url beside a thumbnail.
