# Node Catalog

The Node Catalog is where Curio's nodes live. Every node you can drop on the canvas, whether a built-in that ships with the app or an extra you install, comes from a **package**: a small, self-contained folder with a `manifest.json` describing the nodes inside it.

Curio has seven catalogs: the Node Catalog holds the nodes you drop on the canvas, the [Data Catalog](DATA-CATALOG.md) the datasets they read, the [Model Catalog](MODEL-CATALOG.md) the models they run, the [Agent Catalog](AGENT-CATALOG.md) the assistants you attach to them, the [Skill Catalog](SKILL-CATALOG.md) the skills those assistants read, the [Discovery Catalog](DISCOVERY-CATALOG.md) the portals, storage, services and models you take datasets and models from, and the [Scenario Catalog](SCENARIO-CATALOG.md) the scenarios saved in your projects.

This guide is in six parts, plus operator notes:

- [1. What is the Node Catalog?](#1-what-is-the-node-catalog): packages, what ships, and the four storage layers.
- [2. Surfaces and workflows](#2-surfaces-and-workflows): the canvas drawer and the `/catalog/nodes` page, the action matrix, and walkthroughs.
- [3. Using a node in a dataflow](#3-using-a-node-in-a-dataflow): the palette.
- [4. Creating a package from a canvas node](#4-creating-a-package-from-a-canvas-node): **Save as package node** and the metadata editor.
- [5. Importing, publishing, and sharing](#5-importing-publishing-and-sharing): archives, publishing, and versions.
- [6. The manifest](#6-the-manifest): the schema, and where packages live on disk.
- [Operator notes](#operator-notes): the publish switch, and what an operator can repair.

---

## 1. What is the Node Catalog?

### Concept

Every node Curio knows about belongs to a **package**, identified by a reverse-domain id and a major version:

```
<packageId>@<major>     e.g.   curio.builtin@1
                               curio.weather@1
```

A node package that ships with Curio is `curio.<name>`, named for what its nodes do.

A package is a folder with a `manifest.json` (the contract), an optional `sources/` directory (one starter file per node kind, and the Python modules those starters import), an optional `skills/` directory (what the package tells Curio's agents, see [the manifest](#6-the-manifest)), and a few small sibling files (`README.md`, `LICENSE`, `integrity.json`, and `tools.md` when it defines tools for the agents). The manifest declares the **kinds** the package provides, and each kind becomes a draggable node in the palette.

### What ships with Curio

| Package | What it provides |
|---|---|
| `curio.builtin@1` | The 14 default node kinds (Data Loading, Python/JS Computation, Vega-Lite, Autark, Note, Map Editor, which edits an Autark map's layers on the map, and so on). Installed for every user, **read-only** (you can save edits as a new package but cannot overwrite the originals), and cannot be uninstalled. |
| `curio.weather@1` | Weather Analysis, thermal comfort from any city's weather data: **UTCI from raster + weather**, the Universal Thermal Climate Index of each cell of a raster under an hour's weather; and **UTCI Zonal Mean**, its mean over polygons such as census tracts. Both are plain Python nodes, the ones to read and fork for a node of your own. Installed when Curio starts with `--with-examples`; you can still uninstall it. See its [README](../packages/curio.weather@1/README.md). |
| `curio.rasterization@1` | Rasterization, raster nodes: SCOUT's **Raster Calculator**, one operation over rasters on one grid, cell by cell (such as the difference of two scenarios' rasters) or a raster's statistics as a table of one row ([Rasters](USAGE.md#rasters)); **Rasterize Buildings**, SCOUT's building rasterizer ported from [SCOUT](https://github.com/urban-toolkit/scout), which turns a buildings layer into the height tiles SCOUT's Deep Umbra shadow model reads, side by side in one raster an Autark map draws; and **Zonal Mean**, the mean of a raster under each polygon of a layer, such as the heat of each census tract. Read-only, depends on `datashader`, `spatialpandas`, `dask`, `rasterio`, `rasterstats`, `geopandas`, `numpy`, `pandas`, `pillow`, `pyarrow`, `pyproj` and `shapely`, and installed when Curio starts with `--with-examples`. Its skill, `rasterization`, tells the agents how to use its nodes. See its [README](../packages/curio.rasterization@1/README.md). |
| `curio.ensembles@1` | Ensembles, statistics over the runs of a simulation, such as a weather forecast made with every mix of a model's options: **Ensemble Map**, for each cell of the grid at one time, a measure over a group of runs, such as their mean or the share of them that reaches a limit; and **Ensemble Over Time**, the same for an area at each time, by run, by group and by interval of values. Both take any grid, variable and number of runs and times. Read-only, depends on `geopandas`, `numpy`, `pandas`, `rasterio` and `shapely`, and installed when Curio starts with `--with-examples`. Its skill, `ensembles`, tells the agents how to use its nodes, and what a share of some runs can and cannot say. See its [README](../packages/curio.ensembles@1/README.md). |
| `curio.parcel-history@1` | Parcel History, the lots of a city followed from one year to the next: **Link Lots Across Years** takes a table with a row for each lot and year, links the lots of a block that cover the same ground, and says which split, which merged and which only took a new number, by the rule of Autark's Urban Chronicles. Read-only, depends on `geopandas`, `numpy`, `pandas`, `scipy` and `shapely`, and installed when Curio starts with `--with-examples`. Its skill, `parcel-history`, tells the agents how to use its node. See its [README](../packages/curio.parcel-history@1/README.md). |
| `curio.vega-lite@1` | Vega-Lite, fifteen Vega-Lite charts that compare scenarios, each taking one input per scenario: **Lines with a band**, **Curves by group**, **Bars with error bars**, **Ensemble strips**, **Stacked bars with totals**, **Donuts**, **Weighted matrix**, **Dots with a range**, **Bars**, **Grouped bars**, **Lines**, **Points**, **Pie**, **Lollipops** and **Table**. Each chart reads its inputs stacked, as the dataset its chip `[!! inputs !!]` names, and draws its scenarios in their boxes' colors through its scenario chips, and the columns it plots and how it combines them are widgets ([Comparing scenarios](USAGE.md#comparing-scenarios)). Read-only, with no Python libraries, and installed when Curio starts with `--with-examples`. Its skill, `vega-lite-charts`, tells the agents how to use its charts. See its [README](../packages/curio.vega-lite@1/README.md). |
| `curio.view-field@1` | View Field, what can be seen from anywhere in an area, learned by a small network from what was seen from some places of it: **Sample Views** chooses where to look from, in the open, out of walls and at a person's height; **Train View Field** learns how much of a view each class fills, such as sky, water or trees, and says how far off it is at places it never saw; **Estimate Views** says what is seen from a place or out of a window; and **Find Views** finds the places in an area from which such a view can be had. It is the method of the paper *A Neural Field-Based Approach for View Computation & Data Exploration in 3D Urban Environments*. Read-only, depends on `torch`, `scipy`, `shapely`, `geopandas`, `pandas` and `numpy`, and installed when Curio starts with `--with-examples`. Its skill, `view-field`, tells the agents how to use its nodes. See its [README](../packages/curio.view-field@1/README.md). |
| `curio.segmentation@1` | Segmentation, the code a segmentation model's node runs and no node of its own: `segment_images`, in its module `semantic_segmentation`, labels every pixel of a collection's images with a Model Catalog model and gives each image its classes' shares and an overlay. DDRNet23-Slim's Image Segmentation calls it, and so does the node of a segmentation model added from the Discovery Catalog; their packages name it, so adding either adds it. Read-only, depends on `numpy`, `pandas` and `pillow`, and installed when Curio starts with `--with-examples`. See its [README](../packages/curio.segmentation@1/README.md). |
| `curio.activity-pulses@1` | Activity Pulses, the method of the paper Urban Pulse for any events with a place and a time: **Activity Grids** counts the events around each cell of a grid, once for each hour, weekday and month; **Find Pulses** finds the places that stand out in those grids, and when each does; and **Similar Pulses** finds the places that keep the same rhythm as those in a drawn region, in the same area or in another. Read-only, depends on `gudhi`, `scipy`, `rasterio`, `geopandas`, `shapely`, `numpy` and `pandas`, and installed when Curio starts with `--with-examples`. Its skill, `activity-pulses`, tells the agents how to load events for it and how to use its nodes. See its [README](../packages/curio.activity-pulses@1/README.md). |
| `curio.building-proposals@1` | Building Proposals, designs for new buildings: **Stack Blocks** stands one to six blocks on each outline a column marks in a layer of buildings, such as one drawn in a [Map Editor](USAGE.md#the-map-editor-node), and gives the layer back with them, and with each design's total height and floor area. Read-only, depends on `geopandas`, `numpy`, `pandas`, `pyproj` and `shapely`, and installed when Curio starts with `--with-examples`. Its skill, `building-proposals`, tells the agents how to use its node. See its [README](../packages/curio.building-proposals@1/README.md). |
| `curio.openstreetmap@1` | OpenStreetMap, data from an OpenStreetMap extract, an `.osm.pbf` file: **OpenStreetMap Buildings** loads its buildings with one id for each and a row for each piece a building stands as, with the piece's top and base in meters, for nodes that count, measure or edit one building at a time, such as a [Map Editor](USAGE.md#the-map-editor-node). A height that OpenStreetMap does not give is left empty. Read-only, depends on `osmium`, `geopandas`, `numpy`, `pandas` and `shapely`, and installed when Curio starts with `--with-examples`. Its skill, `openstreetmap`, tells the agents how to use its node. See its [README](../packages/curio.openstreetmap@1/README.md). |
| `curio.shade@1` | Shade, sun and shade in a city: **Sun Steps** lists where the sun stands over a place, step by step through the hours of a day, a season or a year, by the place's own clock; **Measure Shade** says for how long buildings shade the open ground of areas, streets, points, or walls and roofs, as a raster or as a row for each; and **Shade Casters** says which buildings shade an area, and how much each. The last two are [Autark](USAGE.md#autark-node) nodes that widgets set, and run in the browser, on its graphics card. Read-only, depends on `astral`, `geopandas`, `shapely` and `suntime`, and installed when Curio starts with `--with-examples`. Its skill, `shade`, tells the agents how to use its nodes. See its [README](../packages/curio.shade@1/README.md). |
| `curio.trips@1` | Trips, taxi rides, shared bikes or flights asked for by their two ends: **Match Trips** takes a table of trips and layers of shapes, and gives the trips that start in a place, end in it, or go from one place to another, for each query that the layers name. A place can be a neighborhood, a station or a region drawn in a [Map Editor](USAGE.md#the-map-editor-node), and several can be one query. The rule is that of TaxiVis, as Autark rebuilt it. Read-only, depends on `geopandas`, `numpy`, `pandas` and `shapely`, and installed when Curio starts with `--with-examples`. Its skill, `trips`, tells the agents how to use its node. See its [README](../packages/curio.trips@1/README.md). |
| `curio.weather-simulations@1` | Weather Simulations, runs of the weather model WRF set up from one document: in **WRF Settings** each run of an ensemble is a line, with the run it comes from and only what it changes, be it schemes, dates, levels or any other setting of WRF. The node gives every run in full, the model's domains on the map, and for each run WRF's settings files with a script for a cluster. It starts nothing. Its editor suggests the schemes, and what WRF would refuse stops the node. The method is that of ProWis. Read-only, depends on `geopandas`, `pandas` and `shapely`. No dataflow that ships uses it: add it from the Node Catalog. See its [README](../packages/curio.weather-simulations@1/README.md). |
| `curio.street-marks@1` | Street Marks, what lies along the streets of a city, such as complaints, trees or noise: **Cut Streets** cuts streets where they meet and into pieces; **Add Nearby** gives each piece the sum, the mean, the least or the greatest of what lies near it; **Street Corners** makes a point for each corner; and **Street Lines**, **Street Bristles**, **Street Bars**, **Street Patterns**, **Street Grid**, **Street Charts** and **Corner Rings** draw it, over map tiles or in a city, flat or in 3D. All ten are [Autark](USAGE.md#autark-node) nodes that widgets set: the first three run on the server, and the maps draw in the browser. The marks are those of the paper *StreetWeave: A Declarative Grammar for Street-Overlaid Visualization of Multivariate Data*. Read-only, with no Python libraries. No dataflow that ships uses it: add it from the Node Catalog. Its skill, `street-marks`, tells the agents how to use its nodes. See its [README](../packages/curio.street-marks@1/README.md). |

The Node Catalog's drawer and page list node packages only. Model packages (kind `model`), such as the `model.curio.ddrnet23-slim@1`, `model.scout.deep-umbra@1`, `model.scout.weather-gnn@1`, `model.curio.sam3@1` and `model.curio.tile2net@1` that ship with Curio, are the [Model Catalog](MODEL-CATALOG.md)'s: you add, remove and publish them there, the same way. Their nodes are not in the Node Catalog dropdown either: a model's node comes from dropping its card from the Model Catalog drawer onto the canvas.

You can install any number of other packages, your own or archives shared by others.

### Storage layers

Package state lives in four places. Knowing which one an action writes is the key to predicting what happens after **Add to project**, **Add to all projects**, or **Remove from project**:

| Layer | On disk | Written by |
|---|---|---|
| **Shared catalog**, what every user browses | `<repo_root>/packages/<packageId>@<major>/` | **Publish**, when the operator allows it (see [Operator notes](#operator-notes)). Read-only otherwise. |
| **Per-user package store**, your installed copies | `.curio/users/<user-key>/packages/<packageId>@<major>/` | Managed for you. Adding copies a package in; removing it from the last project that uses it deletes the copy, unless another package in your store needs it. |
| **Per-user defaults**, what new projects start with | `.curio/users/<user-key>/default-packages.json` | **Add to all projects** adds an entry. Removing the package from the last project that uses it drops the entry, unless a package with an entry needs it. |
| **Per-project lockfile**, what one project needs | `dataflow.packages` in the project's `spec.trill.json` | **Add to project** and **Remove from project** in the drawer. **Add to all projects** also patches every existing project. |

The palette reads the open project's lockfile, so two projects open in different tabs can show different palettes even though they share one package store.

---

## 2. Surfaces and workflows

There are two places you manage node packages:

- **The drawer**, inside the canvas, works on the open project only. Open it from the **Node Catalog** button in the top bar, or from the **Node Catalog** dropdown in the left Tools panel and **Browse Node Catalog +**. Its two tabs are **Browse all** and **In project**.
- **The `/catalog/nodes` page**, reached from **Node Catalog** in the top bar of `/projects` and every catalog page, works on your whole account: a package added here goes into every project you have and every new one. It has status and category filters and a details drawer. The **Data Catalog**, **Agent Catalog**, **Skill Catalog**, **Discovery Catalog**, **Model Catalog** and **Scenario Catalog** beside it in the top bar are the other catalogs.

### Action matrix

| Action | Where | What it changes | What you see |
|---|---|---|---|
| **Add to project** | Drawer | This project's lockfile, plus your package store if the package is not there yet | The package's nodes appear in this project's palette only. |
| **Install** | Drawer, on a package of the shared catalog that this project lists and your account does not have, such as one that could not be installed when the project opened | Your package store | The same review as **Add to project**, then the package's nodes draw. |
| **Drag a card onto the canvas** | Drawer | What **Add to project** changes, when the project does not have the package yet | The package's node appears where you drop it. For a package with several nodes, a menu of them opens there first, and the node you pick appears. |
| **Add to all projects** | `/catalog/nodes` | Your defaults and every project's lockfile, plus your package store | The package appears in every project's palette, and new projects start with it. |
| **Update** (drawer), **Update all projects** (`/catalog/nodes`) | Shown when the shared catalog has a higher version than your copy | Your store copy, replaced by the catalog's version; Python libraries Curio installed for the old version alone may be uninstalled from your environment | Every project that uses the package gets the new version. A package with its own interface runs the new one after you reload the page. |
| **Remove from project** | Drawer | This project's lockfile. When no other project uses the package, also your store copy, unless another package needs it, and your defaults entry, unless a package with an entry needs it. With the store copy, Python libraries Curio installed for it alone may be uninstalled from your environment | A confirmation first, then the package leaves this project's palette. Refused while a node of the package is on the canvas, and while another package in the project needs it: the message names the one to remove first. |
| **Remove from account** | The `/catalog/nodes` details drawer, for a package of your own that no project uses and no other package needs | Your store copy and defaults entry; Python libraries Curio installed for it alone may be uninstalled from your environment | A confirmation first, then the package leaves your account. |
| **New node from a Python function** | Drawer | A new package, or one of yours, and this project's lockfile; on someone else's dataflow, the package alone | A node that calls the function appears in this project's palette ([part 4](#new-node-from-a-python-function)); on someone else's dataflow, a message says where it is ([part 4](#on-someone-elses-dataflow)). |
| **Publish** | The Tools panel's **Node Catalog** dropdown, or the `/catalog/nodes` details drawer | The shared catalog | Every user on this install can browse the package. The button is hidden when the operator turns publishing off. |

### Workflows

**I want to add a package to one project.** Open the project, click **Node Catalog → Browse Node Catalog +** to open the drawer, find the package, and click **Add to project**. Its nodes appear in this project's palette only; your other projects are unaffected.

**I want a package in all my projects, present and future.** On `/catalog/nodes`, find the package and click **Add to all projects**. It appears in every existing project's palette at once, and every project you create from then on starts with it.

**I want to remove a package.** Open each project that has the package and use **Remove from project** in the drawer. When you remove it from the last one, Curio deletes your installed copy and drops the package from your defaults, so new projects stop getting it. A package that another one needs stays while that one does ([part 6](#6-the-manifest)): remove that one first.

**I want other users on this install to be able to add a package I built.** Build it with **Save as package node** ([part 4](#4-creating-a-package-from-a-canvas-node)), then click **Publish** on it in the Tools panel's **Node Catalog** dropdown or in the `/catalog/nodes` details drawer.

**I edit someone else's dataflow and want to add a package of mine.** On a dataflow whose owner invited you to edit it ([Collaboration](COLLABORATION.md#who-edits-owner-editors-and-watchers)), a package reaches the dataflow through the owner's review. **Add to project** in the drawer asks the owner to add it, once you confirm, a card you drop on the canvas makes its node at once and asks too, and **Import package** puts an archive's package in your own account and asks. The node has a **WAITING** pill until the owner reviews it. The owner's drawer lists your request under **Waiting for review**, with your name, the package's version and publisher and the permissions it asks for. **Apply** opens the review the owner's own **Add to project** opens; confirming there copies the package into the owner's account, its files checked against the record its install wrote, installs its libraries there and adds it to the dataflow, and your runs then use the owner's copy. **Dismiss** leaves nothing behind. A package of the shared catalog asks the owner too, and the owner's **Apply** installs it from the catalog.

**I want a node of someone else's dataflow in a package of my own.** Save it with **Save as package node**: the package goes into your account, and the node on the dataflow stays as it is ([part 4](#on-someone-elses-dataflow)).

---

## 3. Using a node in a dataflow

Once a package is in the open project, its nodes are in the palette: the built-in nodes under the left Tools panel's **Built-in** button, and nodes from other packages in its **Node Catalog** dropdown. Drag one onto the canvas.

A package can also be dragged onto the canvas by its card in the drawer. For a package with one node, its node appears where you drop it. For a package with several nodes, a menu of its nodes opens where you drop it: pick one and it appears there, or press Escape or click outside the menu to make none. If the project does not have the package yet, picking a node, or dropping a package with one node, first opens the same review as **Add to project**, and the node appears once the package and its Python libraries are installed. On a hosted deployment, a guest's drop of a package neither the project nor the guest account has is refused.

Opening one of your projects, or a dataflow file, installs the packages it lists that the shared catalog has and your account does not, one at a time. Until a package is in, its nodes read **Installing**, with its name, and its card in the drawer reads **Installing…**. A package that neither your account nor the shared catalog has stays under **In project** in the drawer, where its row says so and **Remove from project** takes it off the project.

A node your account cannot draw shows a card that says why:

- **Missing node package**: your account does not have the node's package. When the shared catalog has it, **Install**, with the package's name, opens its catalog on it. When it does not, the card says so: [import](#importing) the package's file, if you have it. The card has no button on a dataflow you only watch, and a guest's on a hosted deployment says that adding a package takes an account.
- **Outdated node package**: your copy of the package is too old to have the node, and the shared catalog has a version that does. **Update**, with the package's name, opens its catalog on it, and the node draws once you update the package there.
- **Unrecognized node type**: there is nothing to install or to update. The card names the type the dataflow asks for, and your version of its package when you have one.

When a Python node's run stops at `ModuleNotFoundError`, a notice under the traceback says what the node could not import:

- A library: **Install** with the library's name installs it.
- A module a package ships: the package and the catalog to add it from, with no install. A Track Objects node in an account without SAM 3 reads *sam3_tracking is a module of SAM 3 (objects found by name). Add SAM 3 (objects found by name) to this project from the Model Catalog, then run the node again.* For a guest, the second sentence says that guests cannot install packages.
- A module of the catalog's copy of a package your account has, which your copy does not ship: the catalog's version, with no install. When that version is newer than yours, the notice says to update the package to it from its catalog.
- A module of a package your account has: the nodes that import it, which are the nodes of that package and of the packages that depend on it.

A Python node that calls a key-gated API reads the key by name, never as a literal: `api_key = curio_secret("<name>")` returns the key saved under that name as a **Node code** key on the **API keys** tab of **API Settings** (see [USAGE.md](USAGE.md#keys-for-node-code)). Like `curio_data_path("<id>")`, the name travels with the dataflow, and the value reaches the sandbox for the run only.

On a dataflow you edit at its owner's invitation ([COLLABORATION.md](COLLABORATION.md#who-edits-owner-editors-and-watchers)), a run of yours of a node of a package the owner added to the dataflow, from your tab, on the server or one its agents make, takes the package's Python modules from the owner's copy, as the owner's runs do. A node of any other package runs with your own copy. Nothing is added to your account, and the owner's packages stay the owner's to publish, export and remove.

Your canvas of such a dataflow draws the nodes of a package the owner added to it that you do not have from the owner's copy. Your palette lists that package too, without the buttons that act on your own copy (details, export, metadata, publish), and a node you drag from it opens with the package's code and widgets. The drawer lists the dataflow's packages under **In project** without **Remove from project**, which is the owner's, and a row there says when neither the owner nor the shared catalog has a package. A node whose package runs code on the server calls the owner's copy of it. Under fork isolation your runs also import the Python libraries the owner installed, after your own, so a library you installed yourself comes first.

### On a dataflow you only watch

When you have only a dataflow's link, its canvas draws the nodes of a package the owner added to it that you do not have from the owner's copy too. That copy never runs for you, and none of its code reaches you:

- A chart, a map, a Simple View or a Data Pool draws its input as the built-in one does.
- On a node with code, **Run this node** shows the node's stored result while nothing that made it changed, after an update of Curio too. The node's output panel says when the result was made. **Save output** adds nothing to your Data Catalog.
- When the node's code or something above it changed, or no result is stored, its header reads **Needs a package**. Its last result stays, grayed, and the node says which package it needs and how to get it.

How to get the package:

- When the shared catalog has it, add it on the Node Catalog page, or on the Model Catalog page for a model's, which a button in the node opens in a new tab. Then run the node again: it runs with your own copy.
- When only the owner has it, ask them to invite you to edit the dataflow, or to export the package for you to import.
- As a guest on a hosted deployment, sign in with an account to add it.

A run leaves out the nodes below one that needs a package. Each reads **Not run** and names the node above it that needs the package. The other nodes run. A node whose package runs code on the server has no stored result, so it always needs its package.

### Functions a node can call

The header above a node's code lists, under **Functions**, what its code can call: the functions the modules of its package offer, then those of the packages in its `dependencies.packages`, but not of the packages those name in turn, then Curio's own, which need no import ([USAGE.md](USAGE.md#inside-a-node)). A module offers the functions its `__all__` names, else every public function it defines ([Modules beside your template](AUTHORING-NODES.md#modules-beside-your-template)). An Accumulated Shadow node lists `accumulated_shadow(value, season, model, output_file)` and `season_factor(season)` under `deep_umbra`, then Rasterization's under its `scout_rasters` modules. Hover a function to read its call and the first paragraph of its docstring; click it to write its call at the cursor, with its import line when the code lacks it. Above a document in a package's own words, it lists the one function that takes the document. On a dataflow you edit at its owner's invitation, a node of a package the owner added lists the functions of the owner's copy, which your runs import. **View details** on a package lists the same functions under **Modules**, with what each one does.

---

## 4. Creating a package from a canvas node

The flow is **Save as package node**: build the node on the canvas, then save it into a new or existing package. **New node from a Python function** writes a node from a function in a package's module instead. Package metadata is edited per package from the **Node Catalog** dropdown.

### Save as package node

1. Drop a node onto the canvas, either a built-in or one from an installed package, and edit its code as usual.
2. Open **Node settings** in the node's menu, which the **...** in its header opens. Change the label, the description, the summary, the ports, or the editor mode if you want. The **Summary** is what the node says it does on a [zoomed-out](USAGE.md#zoomed-out) canvas, in place of its settings; empty, it shows its settings. A node that loads data, a chart or a map, and a note have no such field: they show what they load, their output and their own words.
3. Click **Save as package node…**. A picker appears.
4. Choose **New package…** (a fresh package containing this kind) or an installed package as the target. Read-only packages, including `curio.builtin@1`, are not offered; the way to change a read-only package is to fork it into a new one.
5. After the save, the canvas node is rebound to the new package's kind. A node on someone else's dataflow stays as it is ([below](#on-someone-elses-dataflow)).

The copy is a node of the kind you saved: a chart or a map draws its document, and a copy of a Simple View, a Data Pool, a Map Editor, a Data Summary, a Note or a JavaScript node works as that node does. A new node of the saved kind opens with the code, the document or the words the node held, and with its widgets' values as defaults, a Simple View's Time column among them. A Note's color, the image column picked in a Simple View and the two **Conflict** choices of a Data Pool are not saved with it.

A node that holds a document in its package's own words is saved into that package only: its rules and the function that takes it are there.

A new package from a node whose code loads one of your models (`curio_load_model("<id>")`) is a model package: it holds a copy of that model's weights and its `model` block, it is in the [Model Catalog](MODEL-CATALOG.md) rather than the Node Catalog, and its node names the new package's id.

Saving into a package you added from the catalog makes that copy your own. Curio keeps it as you saved it when the shared catalog's copy changes, and **Update** replaces it with the catalog's version when the catalog has a higher one. The same holds after you edit the package's metadata or import an archive over it.

> [!IMPORTANT]
> **Save as package node cannot produce a custom-UI node.** A new package it
> builds carries `manifest.json` and `sources/`, never a `scripts/` or
> `skills/` directory, so **forking a custom-UI package this way drops its
> interface**, and a fork of a package with skills starts without them.
> Saving into an existing package keeps every file it already has.
>
> To author a node with its own React interface, work from a checkout and build
> the bundle: see [Authoring nodes](AUTHORING-NODES.md) and
> [EXTENDING.md §6](EXTENDING.md).

### New node from a Python function

A package that ships Python modules in its `sources/` folder ([Modules beside your template](AUTHORING-NODES.md#modules-beside-your-template)) can give you a node for any of their functions without writing its code:

1. Open the Node Catalog drawer and click **New node from a Python function** in its footer.
2. Pick the function. The list holds the functions every module your installed packages ship offers, its `__all__` or else its public functions, as `module.function(parameters)`. A function that takes `*args` or `**kwargs`, or is `async`, is listed but cannot be picked, and says why; so is a module that does not parse.
3. For each parameter, choose what it is given:
   - **A widget**: a tag in the node's **Widgets** tab ([Widgets](USAGE.md#widgets)). Curio suggests its type from the parameter's annotation or default: `bool` is a checkbox, `int` and `float` a number, `str` a text, `Literal["a", "b"]` a choice, a list of texts or numbers a list, `datetime` a date and time, `date` a date. **Edit widget** changes its type, label, default and options.
   - **A fixed value**, written as Python writes it: `2`, `'winter'`, `[1, 2]`.
   - **An input**: the node gets one input per parameter given one, in parameter order.
   - **Its default**, when the parameter has one: the call leaves it out.
4. Name the node, choose the destination package as for **Save as package node**, and click **Create node**.

The node joins this project's palette, or, on someone else's dataflow, your account alone ([below](#on-someone-elses-dataflow)). Its code imports the function and returns its call, with the widgets and inputs as references:

```python
from deep_umbra import season_factor

return season_factor(season=[!! season !!])
```

The function's parameters are read from the module's source; the module is not imported or run until the node runs. A node saved into another package than the function's names the function's package in `dependencies.packages`, which lets its code import that package's modules. When the function's package itself depends on the package you save into, the save is refused, and the message says to save the node into a new package.

### On someone else's dataflow

On a dataflow you were invited to edit, or that you opened with only its link, **Save as package node** and **New node from a Python function** put the package in your own account and leave the dataflow as it is. A message says so:

- For a saved node: *Saved "Depth" to My tools, in your account. The node on this dataflow stays as it is.*
- For a new node from a function, when you edit the dataflow: *Added "Depth" to My tools, in your account. To use it on this dataflow, press Add to project in the Node Catalog, which asks the owner.* With only the link, it says that the dataflow does not have the package, and on one that ships with Curio, to copy the dataflow to your account to use the node on it.

A node there can call functions of a package, or load a model, that the dataflow's owner has and you do not. Its copy needs that package, and holds none of its functions and no weights of the model:

- When the shared catalog has the package, the save adds it to your account too, with its Python libraries: *Saved "Depth" to My tools, in your account, with Flood tools, which it needs. The node on this dataflow stays as it is.*
- When only the owner has it, nothing is saved, and the dialog stays open and says what to do: *This node calls functions of Flood tools, which only this dataflow's owner has, so a copy would not run. Ask them to export the package for you, import it on the Node Catalog page, then save again.*

**Export** in the same dialog downloads the copy in both cases. An account that imports it needs the package ([Importing](#importing)).

### Dependencies are detected from the source

`dependencies.python` and `dependencies.js` in the manifest are filled in from each kind's source file when you save. They are not entered by hand:

- Each top-level `import` or `from … import` in a `.py` source is collected, leaving out the standard library, Curio's own modules, and the modules the package and the packages in its `dependencies.packages` ship. A source that reads its inputs, widgets or tags through `[!! … !!]` references is read with each reference as a plain name. The common cases where the import name differs from the install name are mapped (`cv2` → `opencv-python`, `sklearn` → `scikit-learn`, `PIL` → `pillow`, `yaml` → `pyyaml`, `bs4` → `beautifulsoup4`, `skimage` → `scikit-image`); anything else passes through unchanged.
- In `.js`, `.mjs` and `.cjs` sources, `import … from "X"`, dynamic `import("X")` and `require("X")` are collected. Relative paths are skipped, subpaths collapse to the package (`lodash/fp` → `lodash`), and scoped packages keep their scope (`@scope/pkg`).
- Detected names are written with `*` as the version range. The UI does not offer version pins.
- Saving into an existing package keeps every dependency it already declares, with its range, and adds newly detected names. It drops a library named like a module the package, or one in its `dependencies.packages`, ships.
- A node whose code imports a module its package ships, as a Spatial Join's does, or one its package has from another, as a Mosaic Rasters' does, adds the package that ships the module to `dependencies.packages` of the package you save it into, and the copy imports the module from there. When that package itself depends on the package you save into, the save is refused, and the message says to save the node into a new package.
- Imported archives and catalog installs are not re-scanned: their dependencies are what the package author declared.

### Editing package metadata

Open the **Node Catalog** dropdown in the Tools panel, expand an installed package, and click the **pencil** next to the export icon in its header. A modal lets you edit:

- Name, description, publisher, license
- Permissions (comma-separated, e.g. `filesystem.read, network.fetch`)
- Curio runtime range (advisory)
- README contents

Read-only packages have no pencil. The detected `python` and `js` dependencies are shown below the editable fields, read-only, so you can check what the scanner found.

---

## 5. Importing, publishing, and sharing

A package is portable: you can export it, send it, and the recipient can import it.

### Exporting

Open the **Node Catalog** dropdown in the Tools panel and click the **download** icon on your package's row (**Export package**). It saves the package as `<packageId>@<major>.curio.zip`.

The archive holds `manifest.json`, `sources/`, `skills/`, `tools.md`, `README.md`, `LICENSE`, and `scripts/`, so a custom-UI package's compiled `behaviors.js` travels with it and the recipient needs no build step. `integrity.json` is left out; the recipient's install regenerates it.

Files sit at the **root of the zip**, not inside a `<packageId>@<major>/` folder, which matters if you zip a package by hand. The installer ignores the archive's own name and takes the destination from the manifest.

### Importing

1. Open the catalog drawer (Tools panel → **Node Catalog** → **Browse Node Catalog +**).
2. Click **Import package** in the footer.
3. Pick the archive.

The `/catalog/nodes` page has the same **Import package** button in its header.

The manifest is validated before the package is installed, and so is each of its skills and its tools. An archive whose `<packageId>@<major>` you already have is refused, and so is one that ships a Python module another installed package ships ([Modules beside your template](AUTHORING-NODES.md#modules-beside-your-template)) or a skill that breaks the [Agent Skills format](https://agentskills.io/specification), or a tool its files do not hold as the manifest says; the message names the file or the tool and what is wrong with it. **Publish** checks the same.

The packages the archive's package needs ([`dependencies.packages`](#6-the-manifest)) that your account lacks come with it from the shared catalog. When one is in neither your account nor the catalog, the archive is refused and the message names it: import that one first.

### Publishing

**Publish** adds a package from your store to the shared catalog at `<repo_root>/packages/`, where every user on this install can browse and add it. **Unpublish** removes it from there. Both buttons are hidden when the operator turns publishing off (see [Operator notes](#operator-notes)).

### Versioning

- **Versioning.** Bump the `version` string for patch and minor releases; bump `compatibility.major` (and the folder name's suffix) for breaking changes. Two majors of one package install side by side.
- **Node types.** A node type without a version, `<packageId>/<kindId>`, resolves to whatever major is installed; `<packageId>/<kindId>@<major>` names one.

### Read-only packages

A manifest with `"readOnly": true` at the top level marks its package read-only. Nothing can be saved into it: **Save as package node** does not offer it as a target, and **Node settings** shows a **Read-only** badge on its nodes, with **Save as package node…** as the way forward.

`curio.builtin@1` is read-only, and the same flag suits org-curated packages you distribute without letting users overwrite their kinds. A fork of a read-only package starts without the flag.

### Caveats

- There is no hosted package registry. Sharing is by archive (email, Slack, S3, whatever fits), or through a deployment's shared catalog at `<repo_root>/packages/`.
- To check your saved projects, run `python scripts/validate_trill.py --all --resolve`. It reports every dataflow that does not match [`docs/schemas/trill.v1.json`](schemas/trill.v1.json), and `--resolve` also flags node types with no template under `<repo_root>/packages/`. See [TRILL-SPEC.md](TRILL-SPEC.md).

---

## 6. The manifest

[`docs/schemas/node-package.v4.json`](schemas/node-package.v4.json) (JSON Schema Draft 2020-12) is the reference for what a package can declare. The catalog packages in `<repo_root>/packages/` are the canonical examples, starting with [`packages/curio.builtin@1/manifest.json`](../packages/curio.builtin@1/manifest.json). To write a package by hand, follow [Authoring nodes](AUTHORING-NODES.md).

A template that declares `"opensOnControls": true` shows only its controls on its **Widgets** tab and opens there, as Data Loading opens on its **Data** box, where a file or a Data Catalog dataset is dropped, and Data Export on its **File name** and **Download** button, with a **Part** dropdown when its input holds several parts; its code is on the **Code** tab, or its spec on the **Grammar** tab ([Authoring nodes](AUTHORING-NODES.md#widgets-in-a-template)). Simple View, which has no code, opens on its cards, with its **Time column** on its **Widgets** tab.

A template whose nodes load a dataset into the dataflow declares `"loadsDataset": true`, as Data Loading does. An agent whose node target requires `loadsDataset`, such as the Dataset Finder, attaches to its nodes, and Solve finds such a node a source before it writes its code ([Agent Catalog](AGENT-CATALOG.md#solve)). In the [Data Catalog](DATA-CATALOG.md#lineage), such a node carries the dataset it names, and the nodes after it are the dataset's consumers. A template that does not declare it is none of these, whatever its category and ports, and a node saved with **Save as package node** keeps its template's flag.

A template whose nodes draw a view, a chart, a map or a plot, declares `"view"`, as the Vega-Lite and Autark nodes, the Vega-Lite package's charts and Media's Mosaic Map do, with `keyFields`, where the node's document names the fields a selection of the view is keyed by. The agents see such a node's view with `view.picture` and select in it with `view.select`, by the first of those fields, or in a Vega-Lite or Autark node as its grammar's selections name it ([Agent tools](AGENT-TOOLS.md#the-tools)); a view that names none takes no selection. The package ships a views skill for a view its own behavior draws; Curio's own skills serve one a built-in behavior draws ([Extending Curio](EXTENDING.md#9-writing-a-skill)).

A package can bring **grammars** of its own, in `grammars`: documents in its own words, which its nodes hold in place of code. Each names a file of rules in the package's `grammars/` folder, a JSON Schema, and the function of the package's modules that takes such a document as the node runs. The node's editor suggests and underlines by the rules, and a run checks the document by them ([A document of your own](AUTHORING-NODES.md#a-document-of-your-own)).

A template's `"iconRef"` names its icon, any solid or brands icon of Font Awesome, as `fa-solid:<name>` or `fa-brands:<name>`. The palette and the node show it. A template whose nodes load a dataset can also name an icon for each type of data with `"dataIconRefs"`, as Data Loading does, and a node's icon carries the one of its data as a small badge:

```json
"iconRef": "fa-solid:upload",
"dataIconRefs": { "csv": "fa-solid:file-csv", "geojson": "fa-solid:draw-polygon" }
```

A template can say in one short text, of at most 80 characters, what its nodes do. On a canvas that is [zoomed out](USAGE.md#zoomed-out), they show it under their name, in the place of their first two settings and of what they give. Leave it out where the settings say more. For a node you [save from the canvas](#save-as-package-node), **Node settings** writes it.

```json
"summary": "Trips that start or end in each place"
```

A package, or one of its templates, can name the tags and data types a dataflow that uses it is filed under on the **Projects** page, beside those Curio finds in the dataflow itself:

```json
"dataflowCategories": { "tags": ["SCOUT"], "dataTypes": ["Rasters"] }
```

At the top level of the manifest it covers every node of the package; in a template, that template's nodes. A list holds up to 20 names, each up to 40 characters.

A package can name the packages it needs in `dependencies.packages`, each as `<packageId>@<major>`, or a bare `<packageId>` for any major, with the versions it takes (`*`, `^1.2`, `>=1.2,<2.0`):

```json
"dependencies": { "packages": { "ai.example.shared@1": "^1.2" }, "python": {}, "js": {} }
```

A node of the package can import the Python modules those packages ship in their `sources/`. Adding the package adds them too, and the packages they name in turn: **Add to project**, **Add to all projects**, a card dropped on the canvas, **Import package**, and opening a dataflow whose lockfile names the package. **Update** brings the ones the catalog's new version names that your account lacks. Each one comes from the shared catalog at the highest version its entry allows, unless your account holds a copy the entry allows, which stays as it is. They go in the dataflow's lockfile beside the package, and the review before an add lists them under **Dependencies**. When a package it needs is in neither your account nor the catalog at a version its entry allows, the add is refused and nothing is added: the message names the missing package and the package that needs it. A copy in your account that the entry does not allow is not replaced: when the catalog's copy is one it allows, the message says to update it first.

A package stays while another one needs it. **Remove from project** refuses it while the package that needs it is in the project, and **Remove from account** is not offered for it while your account holds that package. Of two packages that need each other, you can remove either one.

A package needed this way may be modules alone, with no node of its own (`"templates": []`) and at least one Python module in `sources/`, as the Segmentation package is for the segmentation models' Image Segmentation nodes: its card lists no node, and dragging it onto the canvas makes none. Curio refuses a package with neither a node nor a module, and a model package always defines the node that runs its model.

Agents read a template the way its manifest and its sources describe it. An agent that writes the code of a node of the template reads its whole `description`, its `source` file, the starter a new node opens with, and the functions the node's code can import: those the package's modules offer, and those of the modules of the packages in `dependencies.packages`, each module's `__all__` or else its public functions, by their signatures and the first paragraph of their docstrings. The header above the node's code lists the same functions under **Functions** ([Functions a node can call](#functions-a-node-can-call)). An agent that checks a package before adding it reads the same functions. So the description, the starter, the `__all__` lists and the docstrings are what an agent knows of the template.

A package can also tell the agents how to use its nodes, in **skills**: the folders of its `skills/`, one per skill, each holding a `SKILL.md` in the [Agent Skills format](https://agentskills.io/specification), with any files it reads beside it, such as `references/` ([EXTENDING §9](EXTENDING.md#9-writing-a-skill) says how to write one). Every agent on a dataflow that uses the package reads them, and the [Skill Catalog](SKILL-CATALOG.md#skills-from-packages) lists them with the package. Its chat lists them after the skills its own manifest names, and loads one when a task matches its description. A run that writes one of the package's nodes is handed, from its first message, each skill whose `metadata` names that node's template in `curio-templates`, by the template's `id` in the package's manifest:

```yaml
metadata:
  curio-templates: raster-calculator rasterize-buildings zonal-mean
```

A skill names only its own package's templates, and an agent reads it as its author wrote it. A skill can also name, in `curio-asks`, words of a person's chat message that hand it to the chat ([EXTENDING §9](EXTENDING.md#9-writing-a-skill)). Name your skills after your package: a skill named like one of Curio's, or like one that a package before it in the dataflow's lockfile ships, is left out, with a warning in the backend's log. Rasterization's skill, [`rasterization`](../packages/curio.rasterization@1/skills/rasterization/SKILL.md), and the Vega-Lite package's, [`vega-lite-charts`](../packages/curio.vega-lite@1/skills/vega-lite-charts/SKILL.md), are examples.

A package can also define up to 8 **tools** the agents call, in `tools`, each a function of the modules in its `sources/` that reads or changes the dataflow. `tools.md`, beside the manifest, tells agents what each tool does. [EXTENDING §10](EXTENDING.md#10-defining-a-tool) says how to write one, field by field, and [Tools from packages](AGENT-TOOLS.md#tools-from-packages) which agents hold it.

**View details** on a package lists its tools and its skills under **For agents**, each with what it does and a chip: **Reads**, **Changes** or **Skill**. The review before a package is added lists them too.

A package you save or import lands in your package store:

```
<CURIO_LAUNCH_CWD>/.curio/users/<user-key>/packages/<packageId>@<major>/
  manifest.json
  sources/
    <template-id>.{py,js,...}
  grammars/
    <name>.json                  ← when the package brings grammars
  skills/
    <name>/SKILL.md
  tools.md                       ← when the package defines tools
  integrity.json                 ← SHA-256 of every shipped file
```

---

## Operator notes

| Variable | Flag | Effect |
|---|---|---|
| `CURIO_ALLOW_FACTORY_CATALOG_PUBLISH` | `--allow-publish` (default), `--no-allow-publish` | Allows or forbids **Publish** and **Unpublish** of node packages, model packages among them, as it does for datasets, agents and skills. When forbidden, both are refused and their buttons are hidden. |
| `CURIO_PACKAGES_ROOT` | `--packages-root` | Reads and publishes the shared catalog in this directory instead of `<repo_root>/packages/`. Start it from a copy of `packages/`: the built-in nodes are installed from it. |
| `CURIO_MODEL_WEIGHTS_DIR` | `--model-weights-dir` | Downloads the weights a model package fetches into `<dir>/<package id>@<major>/<key>/`, the key the revision its `fetch` names or a digest of the files it names by URL, and reads them there, as `scripts/fetch_model_weights.py --into <dir>` writes them too. Defaults to `~/.curio/model-weights`, one folder for all your clones and installs, and, where nodes run isolated, as with `--deploy`, to each package's own folder. The server writes it, and every account reads it ([DEPLOYMENT.md](DEPLOYMENT.md#model-weights-a-package-fetches)). |

**`curio.py start` sets the publish variable on every start**, so `--no-allow-publish` is the way to turn publishing off. A `CURIO_ALLOW_FACTORY_CATALOG_PUBLISH=0` in `.env` has no effect when you start through `curio.py`. See [USAGE.md](USAGE.md) for the launcher reference.

**On a multi-user install, start with `--no-allow-publish`.** Any signed-in user can publish, and publishing can replace a package already in the shared catalog. Only a package's publisher can remove it. Treat `<repo_root>/packages/` as operator-managed. On a single-user local install this does not arise.

**Who may install a package.** A local run installs freely. On a hosted deployment installing can be restricted, and the UI says so where it is: see [DEPLOYMENT.md § Security checklist](DEPLOYMENT.md#security-checklist). Installing a package runs its setup code, so install packages you trust, as with any other dependency.

**Detaching a package from a user's defaults.** `DELETE /api/packages/defaults/<dirName>` removes one entry from that user's `default-packages.json` and touches nothing else: no lockfile changes and nothing is uninstalled. It has no UI, and is meant for scripted installs and repair.

---

### Where the code lives

The catalog is layered like the Data Catalog. The backend is `utk_curio/backend/app/packages/{domain,schemas,repositories,infrastructure,application,builder,routes}` behind the one `service.py` facade, and the agents feature is layered the same way, `utk_curio/backend/app/agents/{domain,repositories,infrastructure,application,routes}` behind its `service.py`, with `src/services/agents/` + `src/providers/agents/` on the frontend (`builder/` is the package build pipeline beside the layers; dependency rule `domain ← schemas ← repositories ← infrastructure ← application ← routes`, enforced by `tests/test_packages/test_layering.py`). The frontend is `src/services/packages/`, holding the transport (`packagesApi`, `packagesBlobTransport`, `packageBackendApi`), `usePackageCatalog` (the one hook both the canvas drawer and the `/catalog/nodes` page render, scoped per project or to the account defaults) and the pure logic and types they share (import it from its barrel, `services/packages`), and `src/providers/packages/` (the drawer provider, the palette context, and the two hooks that also refresh the node-kind registry: `usePackageArchiveImport`, the one sideload pathway, and `useEnsureWorkflowDeps`). The surfaces (`components/packages/`, `pages/catalog/`, the palette dropdown under `components/menus/nodes/`) only render: `tests/packages/servicesBarrel.test.ts` refuses transport there and refuses any runtime import of `registry/` inside the layer (see [ARCHITECTURE.md](ARCHITECTURE.md)).

## See also

- [`docs/DATA-CATALOG.md`](DATA-CATALOG.md): datasets, installed and published with the same model.
- [`docs/AGENT-CATALOG.md`](AGENT-CATALOG.md): the agents you attach to nodes.
- [`docs/DISCOVERY-CATALOG.md`](DISCOVERY-CATALOG.md): the data portals you download datasets from.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#node-packages-and-manifests): how packages load, and how to add a built-in behavior or grammar adapter.
- [`docs/USAGE.md`](USAGE.md): installing and running Curio, including the [Vega-Lite node](USAGE.md#vega-lite-node).
- [`docs/schemas/node-package.v4.json`](schemas/node-package.v4.json): the manifest JSON Schema.
- [`docs/schemas/trill.v1.json`](schemas/trill.v1.json): the dataflow JSON Schema. A node's `type` points into a manifest's `templates[].id`.
