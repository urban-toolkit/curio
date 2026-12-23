# Agent tools

**Tools** are one of the four words [The agents](AGENT-CATALOG.md#the-agents) defines for what an agent does and knows, beside in chat, modes and skills. This page lists every tool Curio defines: what it does, whether it reads, changes your dataflow or proposes something for your review, and which of Curio's agents use it. An agent's manifest names the tools it uses, and Curio grants only the tools on this page ([Tools in an agent you write](#tools-in-an-agent-you-write)).

## Reads, changes and proposals

- **A read** changes nothing: it gives the agent what it asked for, such as a node's last run or the rows of a search.
- **A change** lands at once, for everyone on the dataflow, as your own edit does. The chat shows it as a card with **Undo** ([3. Using an agent in a dataflow](AGENT-CATALOG.md#3-using-an-agent-in-a-dataflow)).
- **A proposal** waits for your review: nothing is installed or downloaded until you apply it. On a dataflow you edit at its owner's invitation, the owner reviews it ([Invited editors](AGENT-CATALOG.md#invited-editors)).

## The tools

Reads come first, then changes, then proposals, as an agent's details list them. **Tool** is the id that **Show run details** prints under a reply, and **In an agent's details** is what an agent's details window prints for it.

| Tool | In an agent's details | What it does | Kind | Used by |
|---|---|---|---|---|
| `dataflow.read` | Read the dataflow | Reads the dataflow: its nodes, their connections, each node's last run and the scenarios, with the nodes' code left out unless the agent asks for it, and how many rows an agent selected in each view but not which | Reads | Researcher, Node Builder, Dataset Finder, Dataflow Builder, Evaluator, View Analyst, Network Fixer |
| `node.read` | Read a node | Reads one node whole, its code included, with how many rows an agent selected in each of its views but not which | Reads | Researcher, Node Builder, Dataflow Builder, Evaluator, View Analyst, Network Fixer |
| `node.runtime.read` | Read a node's last run | Reads how a node's last run ended: its status, the end of its error and of what it printed, and whether its code changed since | Reads | Researcher, Node Builder, Dataflow Builder, Evaluator, View Analyst, Network Fixer |
| `node.history.read` | Read a node's history | Lists a node's runs and edits, newest first, as its Provenance drawer does, and reads one entry's code | Reads | Node Builder, Dataflow Builder |
| `dashboard.read` | Read the dashboard | Reads the dataflow's dashboard: each tile with its controls and their values, whether a visitor may change each, its place and size, the nodes whose outputs it draws, each saved with the dataflow or computed as the page opens, and why the page cannot carry a tile, when it cannot | Reads | Evaluator, View Analyst |
| `dashboard.try` | Try the dashboard's controls | Runs the dashboard with control values the agent picks, as a visitor's change of a control on the page does, and reads the rows each tile then draws from, naming each tile only the page can compute. It draws nothing, changes and keeps nothing, and like any visitor's run uses no API key | Reads | Evaluator, View Analyst |
| `node.output.read` | Read a node's output | Reads what a node made as your canvas shows it, your own last result or else the dataflow's saved output: its kind, columns, row count, coordinate system and first rows, with your saved keys taken out. It also finds rows: those a condition on a column holds, those with the largest or the smallest values of a column, those holding a list of values, or those an agent selected in the node's view, giving how many match and at most 50 of them, each with its position. A chart's or a map's output is the data it was given | Reads | Evaluator, View Analyst, Network Fixer |
| `view.picture` | See a chart or map | Sees one chart or map as your open tab shows it now: your tab draws it, and a model that takes pictures gets the picture, any other the view's spec as `node.read` reads it | Reads | Evaluator, View Analyst, Network Fixer |
| `node.output.picture` | See an image a node made | Sees one photo, video frame or recording that a row of a node's output names, or a raster the node returned, from the output your canvas shows: Curio's server draws it, and a model that takes pictures gets the picture, any other what the file says of itself | Reads | Evaluator, View Analyst |
| `dataflow.try` | Try other values | Runs the nodes it names on the server with widget values it picks laid over the dataflow's, as a run of your own that keeps nothing, and reads what each made, with the checks it asks of each named node | Reads | Evaluator |
| `node.check` | Check a node's output | Checks all of what a node made as your canvas shows it, your own last result or else the dataflow's saved output: a column is there, its type, no empty values, values unique, within bounds or among a list, the row count within bounds. Each check passes or fails with how many rows fail it and up to 5 of them, with your saved keys taken out | Reads | Evaluator |
| `network.check` | Check a network of lines | Checks a layer of lines a map draws, such as sidewalks or streets, with the edits its Map Editor holds, for five kinds of problem: ends that stop short, crossings with no shared corner, ends on a line with no corner there, lines drawn twice and parts cut off from the rest. It gives each place's lines by their ids, and how many there are of each kind | Reads | Network Fixer |
| `catalog.search` | Search the Data Catalog | Searches the datasets of your Data Catalog, each with the line node code loads it by | Reads | Node Builder, Dataset Finder |
| `models.search` | Search the Model Catalog | Searches the models of your Model Catalog, each with the line node code loads it by | Reads | Node Builder |
| `scenarios.search` | Search the Scenario Catalog | Searches the scenarios saved in your projects, this dataflow's among them | Reads | Dataflow Builder |
| `packages.catalog` | Search the Node Catalog | Lists the Node Catalog's packages, each with whether this dataflow has it | Reads | Node Builder |
| `packages.resolve` | Check a package's dependencies and permissions | Reads what a package asks for: its permissions, its libraries, the packages it needs and the functions its modules give node code, with any conflict with what you have | Reads | Node Builder |
| `examples.read` | Read worked examples | Lists the example dataflows Curio ships, and reads one's nodes, code and connections | Reads | Dataflow Builder |
| `skill.read` | Read a skill | Loads one of the agent's skills, or a file the skill names, when a task needs it. Of a picture the skill holds, a model that takes pictures gets the picture, and any other is told that none was sent | Reads | Every agent's chat |
| `web.search` | Search the web | Searches the web through the search provider the operator set | Reads | Researcher |
| `web.fetch` | Read a web page | Reads one public https page: its status, its type and the start of its text | Reads | Researcher |
| `discovery.sources` | List the data portals | Lists the portals and storage of the Discovery Catalog, each with what it delivers and whether you saved the key it needs | Reads | Dataset Finder |
| `discovery.search` | Search the data portals | Searches one portal of the Discovery Catalog, or all of them | Reads | Dataset Finder |
| `dashboard.write` | Change the dashboard | Pins and unpins nodes, each pinned node a tile of the dataflow's dashboard, as the pin in a node's header does, and places and sizes tiles, as the dashboard's **Save layout** does, only when the dataflow's owner asks. A node that loads its own data is never pinned | Changes | View Analyst |
| `view.select` | Select in a chart or map | Selects rows in a chart, a map or another node's view for everyone on the dataflow, by the view's own key field: a list of values, the rows a condition on a column holds, or those with the largest or the smallest values of a column. It picks them from your own results when the dataflow's owner can read every dataset they read, else from the dataflow's saved output, and says which and why. Each person's view shows the selection over its own rows, marked as the agent's, until **Clear** or **Undo** takes it off | Changes | View Analyst, Network Fixer |
| `network.fix` | Fix a network of lines | Mends the lines a map draws, such as sidewalks or streets, as edits in the Map Editor that feeds the map: an end moves onto the line it stops short of, a line gets a corner where another ends on it, two lines are cut at one shared corner where they cross, a missing piece is drawn, and a line drawn twice, a short part cut off from the rest or a short dead end is removed. It also saves the network, by turning on that Map Editor's **Save output dataset** | Changes | Network Fixer |
| `node.content.write` | Write a node's content | Replaces a node's code or spec | Changes | Node Builder |
| `node.settings.write` | Change a node's settings | Sets a node's settings, such as a widget's value, a Data Pool's modes or a Simple View's image column, as the node's own controls do | Changes | Node Builder, Dataflow Builder |
| `node.create` | Add a node | Adds one node to the canvas, a note among them | Changes | Researcher, Node Builder, Dataflow Builder |
| `dataflow.plan.write` | Write a plan | Changes the dataflow by a plan, which adds nodes, connections and scenarios, can put its new nodes in a scenario already on the canvas, and removes nodes and connections, checked whole and landing as one change | Changes | Dataflow Builder |
| `scenario.duplicate` | Duplicate a scenario | Copies one scenario of the dataflow as a new scenario of its set, as Duplicate scenario on its card does: its nodes with their code, widgets and settings, and their connections, with any widget values the agent gives the copies | Changes | Dataflow Builder |
| `dataset.install` | Propose adding a dataset | Proposes adding a dataset of your Data Catalog to this dataflow | Proposes | Dataset Finder |
| `package.install` | Propose a package install | Proposes adding a Node Catalog package to this dataflow, through the package's install review | Proposes | Researcher, Node Builder |
| `package.draft.apply` | Propose a package draft | Proposes a new node package, or a change to one, built and shown for review with its code, its libraries and a preview | Proposes | Researcher, Node Builder, Dataflow Builder |
| `discovery.acquire` | Propose a download | Proposes downloading one resource of a data portal into your Data Catalog | Proposes | Dataset Finder |

`skill.read` is held by every chat that lists skills, whatever the agent's manifest names ([3. Using a skill](SKILL-CATALOG.md#3-using-a-skill)). A skill's picture it reads shows on no card in the chat: the skill's details show it.

`view.picture` and `view.select` work on a node whose template declares a view ([Anatomy of a package](EXTENDING.md#1-anatomy-of-a-package)): a Vega-Lite chart, one map or plot of an Autark node, or the view of a package's node. `view.picture` has your tab draw it as the node's behavior draws pictures, a plot from its own drawing; a view its behavior draws no picture of, such as a plot that is only a table, gets none, and the agent is told which reads tell of it instead. `view.select` keys a selection in a package's view by the field its document names where its template says, over the rows that reach the node; a view whose template names no such field takes no selection, and the agent says so. A chat attached to the canvas also gets, with its first result of `view.picture`, `view.select`, `node.output.read` or `node.output.picture` on a node that draws a view, a refusal's among them, the skills of the node it does not hold, as if it had loaded them with `skill.read`.

`view.picture` needs a tab of yours open on the dataflow: without one, the agent is told so. The picture shows your own results, so only you see it on its card in the chat; the dataflow's other members see the card without it. When the model's server refuses a request that holds a picture, the agent is told that no picture was sent, and it gets no picture for the rest of that turn: a later `view.picture` or `node.output.picture` call in that turn, or a `skill.read` of a picture, is answered at once that no picture can be sent, and nothing is drawn for it. A picture goes after 30 days, when the chat is cleared, or when the agent or the dataflow is removed. Whether a model takes pictures is Curio's own check of it, made the first time an agent would send it one ([Default and each agent](AGENT-CATALOG.md#default-and-each-agent)).

`node.output.picture` needs no tab of yours open: Curio's server draws the picture, at most 1,600 pixels on a side, from the output your canvas shows of the node, your own last result or else the dataflow's saved output. It sees a file a row names through a collection's media link, the file your Simple View shows for that row; a collection's file kept in a bucket or on Hugging Face is seen once the collection's files are cached on the server. Its pictures count with `view.picture`'s and the skills' pictures `skill.read` reads, at most 6 in a turn, and show on `view.picture`'s card, which names the row and a video's time; only you see them.

`dataflow.try` runs as you: your saved keys and the datasets your runs may read. It runs the code nodes it names, with values or without; the nodes above them that its values do not reach hand on the outputs your canvas shows, and nothing above those runs. A named chart or map is not run: it reads what its inputs hand on, as `node.output.read` reads it. A chart or map handed what the try made by some inputs and what your canvas shows by others is not read, and the try says so; naming the nodes above it that the try did not run runs those it can run. It writes no run to the dataflow's runs, no node's last run and no dataset: the widgets keep their values, the saved outputs stay as they were, and what its nodes made is gone once the agent has read it. A try runs at most as many nodes as a validation run, each within the same time limit, and while it runs it counts among the Solves and tries you may run in the background at once. A node only a browser runs is named, not run. The checks a try asks of a node run on what the try made, as `node.check` runs them, and a node that made nothing says its checks did not run. **Stop**, or the turn's 15 minutes, ends the turn at once while a try's nodes run: nothing the try made is read or kept, and the nodes still running end too, which frees the try's place among your Solves and tries. On a Curio started without isolated node execution, a Python node already running finishes first, and the try holds its place until then.

`node.check` runs its checks on every row of the output, not on its first rows: a column named exactly as the output names it, and each value compared as a value. An empty value, one missing, not a number or blank, fails "no empty values" alone; the other checks leave it out. A node only a browser runs, and a node with no output yet, are named and not checked.

`network.check` reads the lines as their map draws them: what the Map Editor was last given, with the edits it holds now, committed or not, or what the map was last given when no Map Editor feeds it. It reads your own last result when the dataflow's owner can read every dataset that result read, else the dataflow's saved output. It measures in metres, so the layer needs a coordinate system with a code, such as `EPSG:26916` or `ESRI:102003`, and it needs a column that gives each line an id. An end within 3 m of a line it does not reach counts as short of it, or within another distance you ask for, from 0.5 to 10 m. A check takes at most 10,000 lines with 185,000 corners in all. Its card in the chat shows the counts alone, and it changes nothing.

`network.fix` writes its fixes into the Map Editor that feeds the map directly. The map shows them at once, and the nodes below take them at the Map Editor's next run or with **Commit edits**. With no Map Editor there it changes nothing, and a card in the chat says what to do. A call makes 1 to 50 fixes, in the order the agent gives them, and one that does not fit the lines as they are now refuses them all. An end moves onto a line within the distance of the check, and a missing piece is drawn over at most 5 times that distance, 25 m at the longest. The agent's removals in a network, those of its earlier calls among them, take at most 3 lines, or more while they stay within a tenth of its length. Its card lists the fixes, each with an **Undo** of its own, and the places the agent left as they are. Asked to save, it turns on the Map Editor's **Save output dataset**: from its next run on, each run of that node by the dataflow's owner keeps the network in the owner's Data Catalog.

## Tools that reach outside Curio

Four tools send requests outside Curio while a chat runs:

- `web.search` asks the search provider the operator set with `--agent-search-url`, DuckDuckGo when none is set ([Operator notes](AGENT-CATALOG.md#operator-notes)).
- `web.fetch` reads the page it names. A private or internal address is refused.
- `discovery.search` asks the portals it searches.
- `discovery.acquire` asks the portal to describe the resource before it proposes the download.

The other tools work on what Curio holds.

## Seeing the tools an agent uses

- An agent's details, in the Agent Catalog, list its tools under **Tools** in the words of the second column ([2. Surfaces and workflows](AGENT-CATALOG.md#2-surfaces-and-workflows)).
- With **Show run details**, in a chat's **More** menu, the last line under a reply names the tools its run called, by their ids, as in *tools dataflow.read, catalog.search* ([3. Using an agent in a dataflow](AGENT-CATALOG.md#3-using-an-agent-in-a-dataflow)).

## Tools in an agent you write

An agent's manifest names its tools in `tools`, by the ids on this page ([6. The manifest](AGENT-CATALOG.md#6-the-manifest)). A tool Curio does not define is never granted, and the agent's details leave it out. An agent asks another agent for one of its modes when its manifest's `delegatesTo` names that agent; that takes no tool on this page ([Modes](AGENT-CATALOG.md#modes)).

---

## See also

- [`docs/AGENT-CATALOG.md`](AGENT-CATALOG.md): the agents, what each does in chat, its tools, modes and skills, and writing your own.
- [`docs/SKILL-CATALOG.md`](SKILL-CATALOG.md): the skills agents read, and how a chat loads one with `skill.read`.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#agent-prompt-composition): how a run is told of the tools it is granted.
- [`agents/agent.curio.builtin@1/tools.md`](../agents/agent.curio.builtin@1/tools.md): what a run is told of each tool.
