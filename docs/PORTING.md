# Porting a paper to Curio

You have a paper, and maybe its code, and you want what it does to run in Curio, where anyone can try it on another place, change it, and put other data beside it. This guide takes you from the paper to a use case that ships with Curio. It is for the paper's authors, for students, and for the coding agents they work with.

One port runs through it. **Tile2Net** is a model that draws a sidewalk network from aerial photos, and **Sidewalk Stewards** is Luiza Melo's tool for reviewing that network. They came to Curio as two pull requests ([#1784](https://github.com/urban-toolkit/curio/pull/1784) and [#1016](https://github.com/urban-toolkit/curio/pull/1016)). They are now [a model package](../packages/model.curio.tile2net@1/) and two use cases, [41](examples/41-tile2net-south-loop-sidewalks.md) and [42](examples/42-west-loop-sidewalk-review.md). The lines marked *Tile2Net* say what a rule meant there, and [section 15](#15-tile2net-and-sidewalk-stewards-step-by-step) maps each of its computing steps and views to a node.

A port is done when:

- every computing step and every view of the original has a row on its page: the Curio node it becomes, or the reason it is left out;
- its code gives the original's results on one recorded run, as closely as its test states;
- one dataflow answers one of the paper's questions, on data anyone can load;
- that dataflow is listed under **Use cases** on the Projects page, and its walkthrough cites the paper;
- it runs in a new account, opens for a guest, and its dashboard works for a visitor.

It does not have to look like the original, redraw the paper's figures or repeat its study.

## 1. See what kind of paper it is

| The paper brings | In Curio it becomes | One to look at |
|---|---|---|
| A trained model | A model package: where the weights are, the code around them, and one or two node types | [Tile2Net](../packages/model.curio.tile2net@1/), [Deep Umbra](../packages/model.scout.deep-umbra@1/) |
| A method: an index, a simulation, a statistic | A package with a node type or more, or a few Python Computation nodes when it is short | [Weather Analysis](../packages/curio.weather@1/), [rail crossings](examples/32-sage-idot-rail-crossings.md), [places with the same rhythm](examples/48-urban-pulse-city-rhythms.md) |
| A system with screens of its own | The questions it answers, as dataflows of Curio's nodes | [A review of a sidewalk map](examples/42-west-loop-sidewalk-review.md), [160 runs of a weather model](examples/49-x-weather-heavy-rain.md) |
| A system that Autark has rebuilt | The same, started from Autark's files ([section 8](#8-when-autark-has-the-paper-already)) | [Niterói's warming roads](examples/08-autark-spatial-join-regression.md), [the shade of seven towers](examples/47-central-park-tower-shadows.md), [towers for a lot in Manhattan](examples/46-manhattan-new-towers.md) |
| A way to draw | An option of Autark's grammar. A whole family of marks is a library of its own beside Autark, used through the grammar | |
| A dataset | A source of the Discovery Catalog, or a dataset of the Data Catalog | [SideSeeing's source](../discovery/source.sideseeing.street-captures@1/) |
| A survey, a user study, a framework | Nothing by itself. An analysis inside it can be a port of its own | |

Many papers are two of these. Port one at a time, the model or the method first.

A network that learns each place anew is a method, not a trained model. Its training is a node type, and the authors' weights serve the comparison alone.

*Tile2Net:* the model came first, as a package. The review of its map came on top of it.

## 2. Write one page before any code

Open an issue in [urban-toolkit/curio](https://github.com/urban-toolkit/curio/issues) with this page, and agree on it there before you write code. It decides most of the port: **every computing step and every view of the original, each with the Curio node it becomes, and what is new about it.**

Keep two words apart:

- A **node type** is a kind of node in the Node Catalog or the Model Catalog: Python Computation, Autark, Vega-Lite, Extract Sidewalks. The other guides call it a *kind*, or a *template* in a package's manifest.
- A **node** is one of them on a canvas, with its own code, document or settings.

Most of a port is new nodes, of types that Curio has. A new node type is the exception.

```md
# Port: <title>, <venue>, <year>, <DOI>

The question each dataflow answers:
Kind of paper:
The original it is compared with: <the paper, its first code, or a later version>
Code: <repository and commit>
Weights: <address and size>
Data: <address and size>

## What loading hands on

| Table or raster | Its columns or bands, with meaning and unit | Loading node: type, name |
|---|---|---|

## Computing steps, in the order they run

| What it computes: input, output, key numbers | In its code | Curio node: type, name | New | Note |
|---|---|---|---|---|

## Views and controls

| What it shows or does | In its code | Curio node, widget or link | New | Note |
|---|---|---|---|---|

## New node types

| Node type | What it takes and gives | Why a new node of a type Curio has will not do |
|---|---|---|

## What Curio lacks

| Feature | What it must take and give here |
|---|---|

## How the nodes connect

<node> -> <node> -> <node>

## Where the paper and its code differ

| The paper says | Its code does | The port does |
|---|---|---|

The run to compare with: <input, settings, output, how close>
Area and size of the dataflow:
Time and memory of one run at that size: <measured, or how you will measure them before the build>
```

What **New** says:

| New | What you have to make |
|---|---|
| **node** | One more node on the canvas, of a type that Curio has or that an earlier row adds: its code, its document or its settings. One that repeats in every scenario counts once |
| **node type** | A type that Curio does not have, with its first node. A package adds it to a catalog, and any dataflow can then use it |
| **feature** | Something that Curio or Autark cannot do yet ([section 7](#7-what-curio-lacks-comes-first)) |
| (empty) | Nothing: the row is a widget, a layer or a link of a node that another row names |

**Note** says what is **changed** (the same job, done another way) or **left out**, with the reason.

**Make a new node type when** the step is the paper's own method, so that others will want to run it on their data, or when two dataflows need it. For the rest write a new node: a Python Computation node that joins two tables, an Autark node with a map, a Vega-Lite node with a chart.

How to map:

- **Read the code, not only the paper.** A percentile that sets a color is a step. A check box, a legend and a hover text are controls. Each gets a row. So does each promise of the abstract, even one that the code keeps nowhere.
- **Loading, computing and drawing are separate nodes.** Only loading knows the city ([section 5](#keep-loading-computing-and-drawing-apart)).
- **One view is one node.** A step that several nodes read is a node of its own. Computing steps that nobody would look between can share a node.
- **A setting is a widget** on the node that reads it. When several nodes read it, it is a widget of one small Python Computation node that hands it on.
- **A selection that highlights is an interaction edge** between two views. Plots that light each other are nodes of their own, since plots inside one Autark node do not. Panes of one Vega-Lite chart can share a brush, so they are one node.
- **A chart can show what is picked in another view with no run:** it keeps the rows whose `interacted` is 1 ([Linking charts](USAGE.md#linking-charts)). Its table needs every column that a brush names.
- **A selection that sets what is computed is a selection tag,** and the person then runs the steps below it: a pick starts no run. A changed widget on a dashboard does. A brush that means a range is a tag too: it hands on the rows, and the code takes the range from them.
- **A pick that moves a map is a selection tag in its `camera`,** which then [stands at the picked row](USAGE.md#the-maps-camera).
- **Such a pick needs a view that keeps it:** a Vega-Lite chart with a point selection, whose clicks come back after a run, or a map that neither its results nor a Map Editor redraws. An Autark view forgets its pick each time it draws, unless the pick is [map tiles](USAGE.md#select-tiles-on-a-map). A default in the code covers the first opening and nothing more.
- **A Map Editor edits on an Autark map right below it,** one that the results of the edit do not feed.
- **What differs between two cases is a scenario.** A scenario for another city changes loading nodes alone.
- **A pass of an Autark node runs on the graphics card of whoever runs the dataflow,** a guest or a dashboard's visitor among them, and another card gives slightly other numbers. Do a long one once and keep its result as a dataset. The dataflow that made it goes beside yours, among the test dataflows.
- **Check each line between two nodes against what the second one reads,** before the page is agreed. A chart takes no dict, and when two inputs bring a table of one name, the name means the first input's.
- **The page around the views is left out:** panels, tabs, loading screens, phone layouts, and the state in the address. The canvas, the dashboard, the node's status and the saved dataflow do that.

Before you fill it in:

- **Look first.** Search the [Node](NODE-CATALOG.md), [Model](MODEL-CATALOG.md), [Data](DATA-CATALOG.md) and [Discovery](DISCOVERY-CATALOG.md) Catalogs, the [examples](README.md#examples), and the open pull requests of [Curio](https://github.com/urban-toolkit/curio/pulls), [Autark](https://github.com/urban-toolkit/autark/pulls) and [its grammar](https://github.com/urban-toolkit/autk-grammar/pulls). What Curio or Autark does is done with them: loading, joins, rasters, maps, charts, linked views, scenarios.
- **Leave out what only the study needed:** sampling protocols, interview tools, baselines, notebooks of figures.
- **Ask an author to read the page** if you are not one.

*Tile2Net:* 41 and 42 have 24 nodes. Three are of the two node types that the port added: Extract Sidewalks, in both, and Screen Tiles, in 42. The other 21 are of types that Curio had. [Section 15](#15-tile2net-and-sidewalk-stewards-step-by-step) has both tables, filled in.

## 3. Write down where everything comes from

| You bring | What to record | Where |
|---|---|---|
| Code | The repository, the commit, and what you changed, file by file | A `SOURCE.json` beside the code |
| Weights | The address of the file its authors publish, its size and its SHA-256 | The manifest's [model block](MODEL-CATALOG.md#6-the-manifest) |
| Data | Who publishes it, and its address | The dataset's or the source's manifest |
| Data made from other data, such as meshes or map images | What it was made from, and the script that made it | The same manifest |

- One repository can hold several trained networks and sets of data. Take the files that its running system loads, and run them once: the numbers that the paper prints may belong to others.
- For photos and videos of people, say on the page what was blurred.
- Put no key in code, a notebook or a file. A dataflow that ships needs none.

*Tile2Net:* [`SOURCE.json`](../packages/model.curio.tile2net@1/sources/tile2net_sidewalks/network/SOURCE.json) lists each file of the original with its digest, and each change. The manifest gives the address, the size and the digest of the weights on figshare.

## 4. Check the definitions, match the original, then mend it

1. For each number, write down what is counted, its unit, its time window and time zone, and the area. Show them where people read the number: in the title, on the axis, in the legend. When nothing says the time zone, look at the quietest hour: a city is quietest from about 3:00 to 5:00, local time.
2. Read the paper beside its code. List where they differ, and say which one you port. The marks and the numbers in the paper's figures show which rule drew them.
3. Match the original first, its quirks included, and test that.
4. Then mend a mistake you found, with a test of its own. List it in the module's docstring and in the walkthrough. A quirk you keep gets a test too.
5. Work out one case by hand and keep it as a test: a tower of 100 m under a sun at 45 degrees casts a shadow of 100 m.
6. Measure in metres. Lengths, areas and shadows need a projected coordinate system of the area, such as its UTM zone. A web map's own units stretch the ground away from the equator, by about a third in Chicago. An Autark node that loads hands its tables on in the system its [workspace](USAGE.md#workspaces) names as `coordinateFormat`, and an Autark node that only computes measures in it. One that also draws a map measures in its own workspace, which is stretched unless it says otherwise, so compute in a node of its own.
7. Cut the ground into pieces that do not overlap before a pass counts what is seen of it. With sidewalks, parks and water drawn over the land, parks came out as 4.7% of a view where 7.2% was right.

*Tile2Net:* on three windows of a photo, the port's classes are the original's, pixel for pixel ([#1809](https://github.com/urban-toolkit/curio/pull/1809)). The original drops the third of three joined lines, and a test holds that. It also ends a connection on a sidewalk without giving the sidewalk a corner there. The port adds the corner, and a test holds that too. Both are in [`test_tile2net_package.py`](../utk_curio/backend/tests/test_packages/test_tile2net_package.py).

## 5. Keep the method, change its edges

The method's functions keep their names and their arithmetic. What changes is how things get in and out.

| The original | The port | *Tile2Net* |
|---|---|---|
| Weights converted or packed by hand | The authors' own file, fetched by address and digest. Export to ONNX when Curio cannot run the framework, as for [Deep Umbra](BRINGING-MODELS.md#10-case-study-deep-umbra-tensorflow-image-to-image) | 578 MB from figshare, at the first run or at a start with the examples |
| Input in the form the authors stored it | Input in the form the method reads | The model reads map tiles, so the node takes map tiles |
| A place in its code, its name or its package | The place comes with the data, and the package is named for what it does | Tiles picked on a map, in 41 |
| One script, or commands with options | A node type for each step that others should run, with widgets for what a user sets | Two node types, Extract Sidewalks and Screen Tiles, with three widgets |
| Reads and writes files | Takes tables and rasters, and returns them, each under its key. What a chart reads is a table or a tuple of tables, since a chart takes no dict and no raster: a step that gives both is two nodes | `pedestrian_network`, `classes`, `coverage` and five more |
| Rows known by their order | An id made from the row's own content | `segment_id`, from the line's shape |
| Output made for a figure | Output the next node can use: shapes a map draws, lines that share corners, ids that never repeat | A route can turn wherever two lines meet |
| The paper's terms | The same terms, as columns and choices | A judgment is **Mapping issue**, **Unclear** or **Looks right** |
| Messages for its author | Messages that say what to do next | "Run it and Extract Sidewalks on a larger area." |
| Random draws | A seed | Screen Tiles' **Seed** |
| A known algorithm written by hand, or from a library that pip cannot install | An established library with the same definition, shown to give the original's output on the recorded run | |
| State in the browser or a database | State in the dataflow: widgets, selection tags, Map Editor edits | Judgments are a layer of the Map Editor |
| A server, routes | Nothing | |

### Keep loading, computing and drawing apart

| Part | It knows | Its code never names |
|---|---|---|
| Loading | The city, the source, the area and the dates. The source's column names, codes, units, clock and coordinate system. Local names, such as a list of known places | The method |
| Computing | The method and its settings | The city or the source: no place name, coordinate or time zone, no coordinate system of one place, no size of one grid, no column or code of one source |
| Drawing | Which columns to show, and how | How they were computed. It works out nothing that another node needs |

- **Loading hands on general tables.** It renames the source's columns, turns codes into names and units into metric ones, puts times on the local clock, and fills or drops what the source lacks. Your page lists what it hands on, and computing reads nothing else.
- **What computing needs of the place, it works out from the data,** such as the area's metric system from the layer's extent. What the data cannot say is a widget's value, such as the two ends of a trip.
- **A menu can name a city too.** The options you type for a Choice or a Checkbox group and the ends of a Slider are fixed, so a typed menu of one city's districts belongs to a loading node. A computing node takes a Choice that [lists what another node hands on](USAGE.md#choices-that-follow-the-data), a click through a selection tag, a rank, or years counted back from the last one in the data.
- **A map's camera can name a city too,** by its `center`. Without one, the map opens on its layers. To look at one building from one side, let a node work out an eye from the data, and let the map [stand there](USAGE.md#the-maps-camera).
- **A node type does one job.** A type that reads a format and also derives a measure from it is two.
- **To check it,** put another city's data in the loading nodes. No code of any other node changes, and no setting but a place that one asks for. Make that data as rough as a city's: whole numbers for names, a place with no shape, an amount nobody gave, a column with nothing in it, years that do not follow one another. Make it small as well: a method can lean on how much data the first city has.

*Tile2Net:* Extract Sidewalks works on the map tiles of any photo. In 41, a Data Loading node names the photo, and the place is picked on a map. 42 still has its box in the code of its two model nodes. It belongs in one loading node.

*Shadow Accrual Maps:* in [47](examples/47-central-park-tower-shadows.md), what a person draws on a city's map counts as loading: the area to study, and the towers that each scenario takes out or draws again. The clock comes with the area, in a column that Sun Steps reads.

*Urbane:* in [46](examples/46-manhattan-new-towers.md), the kinds of points, their units and whether more of one is better come with the data, so the axes, the tables and the menus follow whatever city is loaded. The sky over every street of the borough is the heaviest step, and no visitor should run it again: a [dataflow of its own](examples/dataflows/streets-and-their-sky.json) makes it for any city, and this one reads it as a dataset.

*Urban Pulse:* in [48](examples/48-urban-pulse-city-rhythms.md), each of two cities is a scenario of eight nodes, and their two Data Loading nodes alone differ. A third city is a copy with those two changed.

*Urban Chronicles:* in [52](examples/52-downtown-brooklyn-lots.md), the two Data Loading nodes alone name New York. Its years are counted back from the last one, and a block is a click or a rank. [`test_downtown_brooklyn_lots.py`](../utk_curio/backend/tests/test_downtown_brooklyn_lots.py) makes the check: it puts a made-up city in the south of Brazil in those two nodes, with other years and another money, and runs every other node as it is.

*Neural view field:* [43](examples/43-view-field-lower-manhattan.md), [44](examples/44-views-a-tower-takes.md) and the dataflow that measured 43's views begin with the same loading nodes. [`test_view_field_examples.py`](../utk_curio/backend/tests/test_packages/test_view_field_examples.py) puts a made-up quarter of a town in Chile there, and the real blocks around Praça da República in São Paulo. They found four faults that Manhattan had hidden: a training that came to nothing on 4,000 views, a map with nowhere to stand when no building is near, a step that stopped where the map has no water or no trees, and a building with two names.

*x-weather:* in [49](examples/49-x-weather-heavy-rain.md), the menus list the schemes, the limits and the times of whatever runs are loaded. Each opens on a text of its own at the head of its list, such as "the first" or "the usual one", so no setting names anything of this storm. [`test_x_weather_example.py`](../utk_curio/backend/tests/test_packages/test_x_weather_example.py) puts five made-up runs over some hills in Nepal in the three loading nodes.

### Give each step its package

**Why a step that others should run is a node type:** a package's functions can be called by the code of its own nodes, and of nodes of packages that name it. The code of a Python Computation node can call those of the built-in package alone, such as `spatial_join`.

**What is useful without your paper gets a package of its own.** [Rasterization](../packages/curio.rasterization@1/) came with SCOUT's shadow model. It is a package beside the model's, and other dataflows use it too.

For how the code is laid out, see [A node's logic is in its package's functions](EXTENDING.md#a-nodes-logic-is-in-its-packages-functions) and [Modules beside your template](AUTHORING-NODES.md#modules-beside-your-template). For a model, see [Bringing your own model](BRINGING-MODELS.md).

## 6. Turn the interface into views

| In the paper's system | In Curio |
|---|---|
| A map in 2D or 3D, its layers, an aerial photo under them | An Autark node |
| Charts | A Vega-Lite node, or a plot of an Autark node |
| A brush in one view that highlights in another | An interaction edge between every two views |
| A brush that sets what is computed | A [selection tag](USAGE.md#selection-tags) in the node's code |
| Sliders, menus, check boxes | [Widgets](USAGE.md#widgets), which the dashboard shows too |
| Drawing, moving or removing things on a map | The [Map Editor](USAGE.md#the-map-editor-node) |
| Designs or what-ifs side by side | [Scenarios](USAGE.md#scenarios) |
| A form or a file of settings that hang together, such as those of a model's runs | A node that holds [a document of your own](AUTHORING-NODES.md#a-document-of-your-own) |
| A table, a gallery of images, a video | Simple View |
| The whole screen | The dataflow's [dashboard](USAGE.md#dashboards) |
| Charts or glyphs placed on a map | A chart beside the map that follows what is picked, or shapes the map draws as a layer |

A port's views are new nodes of these types. It brings no page or screen of its own, and it lays nothing over an Autark map. A [node type with its own interface](AUTHORING-NODES.md#tier-2-a-node-with-its-own-interface) is for what none of these views can do: agree on it on the page first.

**Many cases of one step are lines of one document, and not scenarios.** When a method runs many times and only its settings differ, one node holds the cases in a document, each a line that says what it changes, and the views compare the rows it gives. A document also suits settings that nest, or that only go together in some ways, since its rules and the function that takes it say which. A few values are widgets. A scenario is a design or a what-if: it changes nodes of its own, and people look at it beside another.

**Before you call a view done:**

- **Look at how its values are spread** before you choose a color scale. In [48](examples/48-urban-pulse-city-rhythms.md), half of the places with photos lie under 0.03 of the greatest value, so a scale up to the greatest drew an empty map.
- **Try it with the most a person can pick.** A region drawn over half a city gave one chart 23 rows of names, one over the other. More than four now share a row. Then count what the picture shows, not what the chart holds: a brush over nine places once drew six.
- **Draw a plot of many rows before you settle on it.** In [43](examples/43-view-field-lower-manhattan.md), 6,000 lines in parallel coordinates were one solid block. A thousand of them, drawn at random, show the shape.
- **Look at the edge of the data.** What lies past it counts as the background, such as sky. In 43 that was 7% of all that is seen, so it has a class of its own.
- **Leave room on the dashboard.** Put what the scenarios share first, then each scenario's tiles side by side, with about 60 free above them for its frame and name. The frame goes around all of a scenario's tiles, so keep them together, with no other tile between. A tile under 200 by 150 opens at 525 by 350, over its neighbors. The page fits every tile into the window, so lay them out twice as wide as high, and make none larger than what it holds needs: about 530 by 470 for a map or a chart. The smaller they are together, the larger is their text.
- **Keep large data off the page.** A menu that lists its choices from a node takes that node's output to the dashboard's page, which holds at most 25 MB. In [49](examples/49-x-weather-heavy-rain.md) a small node lists the choices, so no menu reads the 30 MB of runs.
- **Say again what a layer is** when a Python node makes a new table of it: `table.metadata = {"layerType": "buildings"}`. An `assign` or a `merge` drops it, and a map then draws the buildings flat.
- **Give a map first a line around all it draws,** with `"isSkip": true` so that it does not show, since a map [cuts its layers to the box of the first](USAGE.md#its-input), and to its outlines when it holds areas. In [46](examples/46-manhattan-new-towers.md), the streets went first, and a museum on the shore stood 22 m past them.
- **A column that links two views has a value in every row.** A click on a row with nothing there lights every other row with nothing there.
- **A brush tells the name of a column and a range.** So a menu of amounts lists the columns by their own names, such as `fare a km`, and every table to light holds the same ones.
- **Put the small table first.** A linked chart marks each row of its first table at every move of a brush: 12 ms for the 6,000 dots of [51](examples/51-taxivis-new-york-trips.md), and 89 ms for the 104,000 trips behind its bars.
- **Lay nothing but what is lit over a heat map.** Faint dots tinted one, and two maps on one scale no longer matched. In 51 the dots wait in the map's own menu (`isSkip`), and a brush lights a layer whose `opacity` is 0.
- **A map opens on all that its layers hold.** To open nearer, let a Python node write a row over the middle of what counts, as high as shows it, and stand the camera there, looking down (`standAt`).
- **Round once, where the number is shown.** 10.49 kept as 10.5 in a table read 11 in the chart.
- **Let an empty choice through.** A visitor can ask for a range that no row has. Hand on the table with its columns and no row, and let a title say so. A node that stops leaves the old views under the new choice.
- **Search for a place as a visitor does.** The search gives the middle of a building, where a method that looks around knows nothing. In [43](examples/43-view-field-lower-manhattan.md), the eye then goes ahead to the wall, and looks out of it.
- **Count only what can have an answer.** A windows pass puts windows on every wall, also where two pieces of a building touch. In 43 that is over half of a tower's windows, and with them it saw less sky than it does.

**Agents can use what you bring.** They look at these views, select in them and try their controls with no work of yours. A package adds a [skill](EXTENDING.md#9-writing-a-skill) that says how to wire its nodes, how to read what they return, and how to do a job the paper gave to a person or a model.

Your package also [defines a tool](EXTENDING.md#10-defining-a-tool), when an agent has to ask your method something, or change something, that [Curio's own tools](AGENT-TOOLS.md) cannot. The manifest names it, a function of your package answers it, and Curio makes the change it gives back.

*Tile2Net:* Sidewalk Stewards had five screens. In Curio a plot linked to the map finds the suspect tiles, and one Map Editor holds each judgment and mends the lines. So a judgment is saved and shared with the dataflow, has an Undo, and can be read by an agent. The skill has the reviewer's job: put the flagged tiles in at most three groups, and give each a title.

## 7. What Curio lacks comes first

- **If other papers could use the missing part, it is a feature of Curio or Autark.** It gets a pull request of its own, with its own tests, before the port. If only yours could use it, look for a way without it.
- **It is general when a second case needs no code.** Try one before you call it done.
- **Where it goes.** Drawing and GPU work go into [Autark](https://github.com/urban-toolkit/autark) or [its grammar](https://github.com/urban-toolkit/autk-grammar), and a family of marks into a library beside them. A place to get data from is a [source's manifest](DISCOVERY-CATALOG.md#8-the-manifest). An operation is a node type of a package.
- **Then use it everywhere.** When a new package does what a shipped dataflow does with code of its own, that dataflow changes to use the package, unless that code is what the dataflow tests.
- **Not ways to fill a gap:** a new built-in node type, a new function for all node code, your package's name in Curio's own code, or a patch in Curio over what Autark draws.
- **No rules of your own.** Your files are kept, limited and deleted as everyone's are.
- **Mend what you meet.** A fault of Curio's is mended in Curio, for everyone, not worked around in your dataflow.
- **A change people will see starts with a picture** in the issue.

*Tile2Net:* an aerial photo is a manifest. Cook County's came first, and five more places followed with a manifest each. Splitting a line, snapping its ends, and removing lines at a corner or in a box are tools of the Map Editor for any layer of lines. Checking and mending a network is an agent's job for any network. Six faults that the review met were mended in [#1855](https://github.com/urban-toolkit/curio/pull/1855).

## 8. When Autark has the paper already

[Autark's use cases](https://github.com/urban-toolkit/autark/tree/main/usecases) rebuild several papers as web pages. Start from their files:

| In the use case | In Curio |
|---|---|
| `data.ts`, `db.ts`, `sql.ts` | The `data` section of an Autark node that only loads, or Data Loading |
| `compute.ts`, `*.wgsl` | A compute pass of an Autark node, or a node type of a package |
| `map.ts`, `plot.ts` | The `map` and `plot` sections of Autark nodes, or a chart |
| `ui.ts`, `app.ts` | Widgets, selection tags, scenarios and edges |

- Map the whole page, step by step and view by view, and open the dataflow on one question.
- **Look for the paper's first code too,** by the system's name and in its authors' repositories, even when neither the paper nor Autark's page links it. A use case is a second version, and one step can differ in all three. Map the steps of both codes.
- Say what you compare with. Autark's pages say where they differ from their papers, so choose one: the paper, its first code, or Autark's version. Compare with two when each has a part that you keep, and say which part.
- An analysis in a use case's own files is in no package of Autark. If others could use it, drawing and GPU work go into the grammar first, and an operation on tables becomes a node type of a package.
- Curio runs a release of Autark. Check that what you need is in that release, not only on Autark's main branch.

[Example 08](examples/08-autark-spatial-join-regression.md) is Autark's Niterói page as a dataflow. Its data section loads the roads, its regression is a compute pass, and its map and its scatter plot are two nodes linked by an interaction edge. The one step the grammar cannot express, averaging a raster around each road, is a JavaScript node. It needed no new node type.

[Example 46](examples/46-manhattan-new-towers.md) is Autark's page of Urbane as a dataflow. Its two scales and its view of an impact, one screen that switches, became three groups of nodes side by side. A click that chose a neighborhood or a landmark became a menu of the names in the data. Its shader that adds up a score became a few lines of Python, so that a visitor's new weights run on the server. Its code that draws the city before and after a design became a pass of the grammar, `impact`, which the port of another paper needs too.

[Example 47](examples/47-central-park-tower-shadows.md) is Autark's page of Shadow Accrual Maps as a dataflow. Its one screen with three modes became maps side by side with one `camera`, and its proposal became scenarios. The analysis in the page's own files became a package, [Shade](../packages/curio.shade@1/README.md), since other dataflows needed it too. The page never calls the two methods that give the paper its name, so the port leaves them out, and its walkthrough says so.

[Example 52](examples/52-downtown-brooklyn-lots.md) is Autark's Urban Chronicles as a dataflow, on two of its neighborhoods. The rule that links lots from one year to the next is Autark's own. It became one node type, Link Lots Across Years, in a package named for the job. A test compares it with Autark's run, link by link, and the walkthrough credits Autark. What a filter counts is the paper's: Autark hides a block with no lot that passes, while the paper and its first code add up the lots that pass.

[Example 51](examples/51-taxivis-new-york-trips.md) is Autark's TaxiVis as a dataflow. On its page a person asks by drawing on the map. Here a Map Editor draws, and a menu lists every place too, since a visitor of a dashboard cannot draw. The rule that finds a query's trips became one node type, Match Trips, which a test holds to 84 answers recorded from Autark's own code.

## 9. Choose the data and the size together

- **Take data anyone can load,** in this order: a dataset the Data Catalog has, a source the Discovery Catalog has, an OpenStreetMap extract, one of those in [`docs/examples/data/`](examples/data/) or a new one built with [`build_example_pbfs.py`](../scripts/build_example_pbfs.py), a new source.
- **Open with the data in place.** Big files are read where they are. The part that your dataflow's own run reads comes with Curio, and `downloadOnFirstUse` in the manifest keeps it out of the pip package.
- **Size has two ends:** the smallest area on which the method still says something, and the largest that fits a run. Try the area next to yours too. If the answer changes, the walkthrough says so.
- **Time a run before you settle.** A hosted Curio stops a node after 5 minutes unless its operator sets another limit (`--exec-timeout`), and a dashboard carries at most 25 MB of data, the inputs of a code node pinned for its controls not among them. Stay under three quarters of that time, since a busy server is slower.

*Tile2Net:* maps stream Cook County's photo, and the 1,216 tiles that 41 and 42 read come with Curio. Screen Tiles flags nothing in 400 tiles, and 140 of them in 960. Those 960 take about a minute on a GPU and ten minutes on a CPU, so the walkthrough says that it needs a GPU.

## 10. Prove it

- **Against the original.** Run the original once on a small input. Commit the input, its output, and the script that made them, which names the original's commit and environment. A test runs your code on that input and states how close it must come, as [`test_scout_routing.py`](../utk_curio/backend/tests/test_packages/test_scout_routing.py) and [`test_scout_shadow.py`](../utk_curio/backend/tests/test_packages/test_scout_shadow.py) do. If its data is too large to commit, record the run on made-up input of the same form. If the original does not run, compare with a number the paper prints or a case worked out by hand, and say so on the page. A printed number that will not come out again is most often in other units, or averaged another way: try those on the paper's own files first.
- **On the original's own data, quirks and all.** Hand it on as your loading nodes would, in the units the original takes it for, and change nothing after it. In [46](examples/46-manhattan-new-towers.md), the counts of all 38 neighborhoods then agree, and what is left apart is the original's: three restaurants its database drops, and a camera a few meters off by rounding.
- **Against an exact answer, with nothing approximated.** When a setting trades exactness for time, turn it off for this comparison, then say what it costs. In [47](examples/47-central-park-tower-shadows.md), the default moves a spot by 3 minutes a day. Without it, the graphics card and exact rays give the same minutes.
- **For a method that learns,** hold out what people will ask about, such as whole places, and set the simplest answer beside it, such as the mean of the nearest known ones. A search through what it learned ends where it is too hopeful, so let an exact step check each find, and say how many it confirms.
- **For a way to draw,** compare what lies behind the marks, not the picture: the value of each piece, and the place and length of each mark.
- **In another place.** A test runs the package on a small made-up area in another part of the world, with its code and settings unchanged. Add a few real blocks of a dense city, which are rougher than what one makes up.
- **Offline.** No test downloads anything. In tests, a tiny model with the same layers stands in for a large one, or its recorded answers do.
- **Twice on one machine.** Two runs give the same rows with the same ids. If another machine gives others, the walkthrough says how far apart they are. What a node trains is another network on each machine, so no saved picture can hang on it: the browser tests put one recorded training in its place ([`stand_ins.py`](../utk_curio/backend/tests/test_frontend/utils/stand_ins.py)).
- **What ships comes out of Curio.** When a step's result ships as a dataset, take the table from a run of its dataflow, never from a script that does nearly the same. A test then makes it again and sets both side by side. Ours came from a script at first, which read the map almost as Curio does. It kept 60 trees too many, and 6 views in 100 were off by more than a point.
- **In a browser.** A test does what the walkthrough tells the reader to do, and checks what the views then show. It checks for what came, not for what went: a map that is being drawn again shows neither the old picture nor the new one, and a place can still be lit from the step before.
- **As other people.** Run it in a new account, open it as a guest, and open its dashboard without signing in. Every number in the walkthrough comes from such a run, and a test holds the numbers.

*Tile2Net:* a tiny network stands in for the trained one in the package's tests, and its recorded answers in the tests of 41 and 42. On another GPU, Screen Tiles flagged 114 tiles and not 140, 108 of them the same, and the walkthrough says so.

## 11. Write it up

- The dataflow is `docs/examples/<number>-<name>.json`, with the next free number, or the one kept for your port. Its walkthrough is the `.md` beside it.
- The walkthrough opens with the question and cites the paper. It says what the port does differently, how long a run takes, what it downloads first, and whether it needs a GPU or WebGPU.
- **It says what the method gets wrong, and whose finding that is.**
- The citation is one line, the same in the walkthrough and in the package's README:

  `Paper: <authors>. [<title>](https://doi.org/<DOI>). <venue>, <year>.`

- To list it under **Use cases**, add its key to [`use-cases.json`](examples/use-cases.json). It also gets a row in the [examples table](README.md#examples).

*Tile2Net:* 41 asks "How good is a sidewalk map drawn from an aerial photo?". It answers that a gap of 5 m parts the network in two, and that a crosswalk drawn in two halves makes a walk of 121 m one of 423 m. It adds: "Those gaps are the model's, not the city's."

## 12. Open the pull requests in this order

1. The issue with the page.
2. What others can use too, each part in a pull request of its own: a feature that Curio or Autark lacks, a package that serves more than your paper, and with it the shipped dataflows that change to use it.
3. One pull request for the paper: its data, the package of its method with its test against the original, the dataflow, its walkthrough, its browser test and its place in the lists. When it does not fit in one, ask a maintainer before you split it.

Each one works without the next, and its description says what people can do once it is in. Leave out built files, notebook output, private data and copies of your own documentation. A small ONNX export goes in the package. A large checkpoint stays out, fetched by its address and digest.

CI does not run the test suites on a pull request from a fork. Run the ones you touch and put the results in the description ([Contributing](CONTRIBUTING.md#getting-started-step-by-step)). A maintainer then puts your commits on a branch of the repository, where the rest runs, and merges that.

*Tile2Net:* expect more work on Curio than on the port. Of 31 pull requests, three were the port: the package, and one for each of its two dataflows, which answer different questions. #1784's two commits are in Curio's history as Luiza Melo wrote them, with the changes on top ([#1809](https://github.com/urban-toolkit/curio/pull/1809)). #1016 was closed with a table of where each of its parts went.

## 13. Work with a coding agent

- Start it in a clone of Curio, whose [`AGENTS.md`](../AGENTS.md) maps the code. Give it this guide, the paper and the paper's repository.
- Give each paper a session of its own, and what several papers share another.
- Ask for the page of section 2 first, and for nothing else until the page is agreed.
- Have it run the original and save the output before it ports anything.
- Let it build the dataflow with [`curio dataflow`](CLI.md), so you see each step on the canvas.
- Read what it adds. Code for a part that is not on the page goes back to the page, or goes away. So does a node type that the page does not name.

## 14. Checklist

- [ ] The page is agreed in an issue. Every computing step and every view or control of the original has a row that names a Curio node, or says why it is left out.
- [ ] Each row says what is new: a node, a node type, a feature, or nothing. Each new node type is the paper's method or serves two dataflows.
- [ ] No shipped dataflow does with code of its own what the new package does, unless that code is what it tests.
- [ ] Code, weights and data each name where they come from: a commit, an address, a digest.
- [ ] Every number's unit, time window and area show in the view that draws it.
- [ ] The input comes in the form the method reads.
- [ ] Only loading nodes know the city and the source. With another city's data in them, every other node runs unchanged.
- [ ] The code of each new node type holds its settings and one call of the package's function (`test_package_node_code_rule.py`).
- [ ] The package imports nothing from Curio (`test_node_code_imports_no_curio.py`), and Curio's code does not name it (`test_no_artifact_ids_in_core.py`).
- [ ] Each output can be picked, edited, mapped and joined: ids that never repeat and shapes that a map draws.
- [ ] A test compares the port with the original's recorded output, with no download.
- [ ] A skill says how agents wire the package's nodes and read what they return. What agents have to ask the method, or to change with it, is a tool of the package.
- [ ] The package's `integrity.json` is made again with `scripts/regen_integrity.py`.
- [ ] `packages/SHIPPED.md` lists the package: `scripts/shipped_packages.py` writes it, once the package is added to git.
- [ ] Each node's run stays under three quarters of a hosted Curio's time limit.
- [ ] The dataflow opens with its data in place.
- [ ] The walkthrough says what the method gets wrong. It and the package's README cite the paper.
- [ ] The dataflow is in every list the newest example is in. `git grep -l <key of the newest example>` shows them. Five tests count or list examples without naming that one: `test_example_fixtures.py`, `test_reconstruction_export.py`, `test_categories.py`, `test_use_cases.py` and `test_dataflow_categories_e2e.py`. A number kept for a port is in `KEPT_FOR_PORTS` of `test_examples.py`: take yours out.
- [ ] It ran in a new account, as a guest, and for a visitor of its dashboard.

## 15. Tile2Net and Sidewalk Stewards, step by step

Nodes are named as [41](examples/41-tile2net-south-loop-sidewalks.md) and [42](examples/42-west-loop-sidewalk-review.md) name them. A type in **bold** was new. A node that stands in both is counted once.

**Computing steps**

| Step | As it came in | Curio node | New | Note |
|---|---|---|---|---|
| Get the photo | One GeoTIFF that a user uploads | Data Loading, *County's photo*: maps stream it | node, feature | Curio lacked aerial photos as map tiles |
| Choose the place | A package for each city | Autark, *Pick the blocks* (41), or a box in the code (42) | node, feature | Curio lacked picking tiles on a map |
| Run the network on windows of 4 by 4 tiles: classes and confidence | An ONNX export that each user builds | **Extract Sidewalks**, *Sidewalks*, on the authors' checkpoint | node type | |
| Turn the classes into areas and a network of lines | Functions that return tables | The same node, almost every line as it came in, with ids and shared corners | | |
| Name the tiles where the areas and the lines disagree | A command that writes files | **Screen Tiles**, *Screen the tiles* | node type | |
| Group the flagged tiles and title the groups | An agent on a local model server | The package's skill, for Curio's agents | | changed |
| Measure what a photo shows with SAM 3 | A script | None. Segment Images could do it | | left out: optional in the study |
| Propose repairs, or buildings, with another model | Two packages with their weights | None. A person or an agent mends the lines, and buildings come from OpenStreetMap | | left out |
| Train on corrections | A server beside Curio | None. Training can be a node's code, as in [example 28](examples/28-pytorch-training-on-the-gpu.md) | | left out |
| Draw a study's sample, calibrate pairs | Scripts | None | | left out: they stay in their own repository |
| Hand the lines, the tiles and the areas to the map | | Python Computation, *Network*, *Tiles* and *Areas* | 3 nodes | |
| Length by kind and by connected part | | Python Computation, *Kinds and parts* | node | |
| The lines that only one of the two maps has | | Autark, *OpenStreetMap*, then Python Computation, *Against OSM* | 2 nodes | |
| Labels of volunteers, by line | | Python Computation, *Labels by line* | node | |
| The shortest walk between two places | | Python Computation, *The walk*, with two Choice widgets | node | |
| Find and mend places where lines do not join | Warnings inside an editor | The Network Fixer, an agent, through the Map Editor | feature | Curio lacked it |
| Hand on the result | A private archive | Python Computation, *Fixed lines*, then Data Export, *Export* | 2 nodes | |

**Views and controls**

| View or control | As it came in | Curio node, widget or link | New | Note |
|---|---|---|---|---|
| Map of the photo, the areas, the lines and the tiles | An Autark map | Autark, *Review the tiles* | node | |
| What the model sees: classes and confidence | | Autark, *What the model sees, and the areas and lines it keeps*, two maps | node | |
| A plot of each tile's measures, brushed | An Autark plot | Autark, *The tiles' measures* | node | |
| Tiles that light up on the map | Drawn over the map by the screen | An interaction edge between the plot and the map | | |
| Cards that show a candidate's tiles, or the flagged ones only | A screen, Typology Studio | A brush on that candidate's axis, or on *Flagged* | | changed |
| Four picture crops for each case | The same screen | The map itself, zoomed to the tile | | changed |
| A judgment: verdict, discrepancy, condition, words, and a mark | The same screen, kept in the browser | Map Editor, *Sidewalk network, fixed*, a layer named `findings` | node | |
| Back up a review, go on with it later | A file | None: the dataflow is saved | | left out |
| Split a line, snap its ends, remove lines at a corner or in a box | A screen, Sidewalk Tile Edit | The same Map Editor: its tools | feature | Curio lacked them |
| Choose a tile, run a model on it, accept its proposals | A screen, Model Studio | None. A proposal would be an edit in the Map Editor | | left out: one model ships |
| Training and its history | The same screen | None | | left out |
| Prepare the input | A screen, Sidewalk Prepare | *County's photo* | | changed |
| Photos from the street | A screen, Street View Panorama | The Discovery Catalog's street photos, in a Simple View | | in neither dataflow: Curio has it for any |
| Most windows a run reads, the draw's seed, tiles to leave out | Constants and a command's options | Widgets of *Sidewalks* and *Screen the tiles* | | |
| Length by part | | Vega-Lite, *Length by part* | node | |
| Where the two maps differ | | Autark, *Only in Tile2Net, or only in OpenStreetMap* | node | |
| The network, its labels and a walk | | Autark, *The network, its labels and a walk*: a map and a linked plot | node | |

A row with nothing under "As it came in" is a step the question needed.
