# Authoring nodes

How to build your own Curio node, from a fresh clone to a package you can hand
to someone else.

Curio's palette is not a fixed list. Every node, the built-ins included, comes
from a **package**: a folder with a `manifest.json` declaring one or more node
templates. Adding a node means adding a package, and you can do that without
touching Curio's own source.

There are two kinds of node, and they are very different amounts of work:

| | Tier 1: Python node | Tier 2: custom UI node |
|---|---|---|
| What the user sees | Curio's code editor | Controls you design |
| You write | Python | A React hook (TypeScript) |
| Build step | none | `npm run build:packages` |
| Authored from | the canvas, no restart | files in `packages/`, rebuild + reload |
| Example | [`curio.weather@1`](../packages/curio.weather@1/) | the scaffold: `python scripts/new_package.py <id> --with-ui` |

Start with Tier 1 even if you know you want Tier 2. It gets you a working
package in ten minutes and teaches the manifest, which Tier 2 also needs.

**Contents**

- [Setup](#setup)
- [Tier 1: a Python node](#tier-1-a-python-node)
- [Tier 2: a node with its own interface](#tier-2-a-node-with-its-own-interface)
- [Reading upstream data](#reading-upstream-data)
- [Things that will trip you up](#things-that-will-trip-you-up)
- [Submitting your package](#submitting-your-package)
- [Where to go next](#where-to-go-next)

---

## Setup

**Install from a git clone.** Not pip. The pip package ships a pre-built
frontend that cannot be rebuilt, which rules out Tier 2 entirely, and it has no
writable `packages/` directory to author in.

```bash
conda create -n curio python=3.12
conda activate curio

git clone https://github.com/urban-toolkit/curio.git
cd curio

pip install -r requirements.txt
conda install -c conda-forge nodejs=26

python curio.py start
```

The first start takes 10 to 15 minutes: it installs frontend dependencies, runs a
webpack build, and pip-installs the Python dependencies every installed
package's manifest declares. Later starts are fast. When it finishes, Curio is
at <http://localhost:8080>.

Full installation notes, including Docker, are in [USAGE.md](USAGE.md).

---

## Tier 1: a Python node

A Python node reuses Curio's built-in `code` behavior: Curio renders its
standard editor, and your Python runs in the sandbox. You never write any
JavaScript, and you can do the whole thing from the canvas. An agent's
**Solve** runs your node's code in the sandbox to verify it, as it does for the
built-in nodes, with nothing extra to declare.

### From the canvas

1. Drop a **Python Computation** node on the canvas and write your Python in
   the **Code** view. What the edge on input circle 0 delivers is `input_0`, on
   circle 1 `input_1`, and so on (see [Input names](USAGE.md#input-names)).
   Whatever you `return` becomes this node's output. Run it until it does what
   you want.
2. Open **Node settings** in the node's menu, which the **...** in its header
   opens. Set the label, the port types, and the editor mode, and say in the
   **Summary** what the node does, which it shows on a
   [zoomed-out](USAGE.md#zoomed-out) canvas.
3. Click **Save as package node…**, pick **New package…** as the destination
   package, and give it a name.
4. The canvas node rebinds to your new package's kind. It is now in the palette,
   and it survives a restart.

Your code calls Curio's functions by name, with no import: `curio_load_data("<id>")`
reads a dataset of your Data Catalog, `curio_load_model("<id>")` loads a model of
your Model Catalog, and `curio_secret("<name>")` gives a key you saved for node
code. [Functions node code calls](../skills/node-functions/SKILL.md)
lists every one, with its arguments.

Your package lands in your user store, not in the repo:

```
.curio/users/<user-key>/packages/<id>@<major>/
├── manifest.json
└── sources/<template-id>.py
```

Edit its metadata later (name, description, publisher, license, README) with
the **pencil** button on the package's row in the **Node Catalog** dropdown.

Python dependencies are detected from your source: `import geopandas` in the
node body puts `geopandas` in `manifest.dependencies.python`, and the catalog
install pip-installs it for whoever installs your package.

### From the scaffold

If you would rather start from files, which you will need for Tier 2 anyway:

```bash
python scripts/new_package.py me.rolling-stats
```

That writes a valid `packages/me.rolling-stats@1/` with a manifest, a Python
starter, a README, a LICENSE and an `integrity.json`. Install it from the canvas
via **Node Catalog → Browse Node Catalog + → Browse all → Add to project**.

### Widgets in a template

A template's starter can read values the user sets in the node's **Widgets** tab
([Widgets](USAGE.md#widgets)). Declare them in the template's `widgets`, and
place each one in the source as `[!! name !!]`:

```json
{
  "id": "rolling-stats",
  "source": "sources/rolling-stats.py",
  "hasWidgets": true,
  "widgets": [
    { "name": "window", "type": "number", "label": "Window size", "default": 5 },
    { "name": "method", "type": "choice", "default": "std", "options": { "choices": ["std", "range"] } }
  ]
}
```

```python
return input_0.rolling([!! window !!]).agg([!! method !!])
```

A node dropped from the palette starts with these widgets and their defaults,
and so does a node an agent creates from the template. An agent sets a value
by the widget's name, and the widget keeps its type, its default, its choices
and its minimum, maximum and step. **Save as package
node…** writes the node's widgets into the template, with the values it had as
the defaults. The shape of each entry is the `widget` definition in
[docs/schemas/node-package.v4.json](schemas/node-package.v4.json).

A `dataset` widget holds a Data Catalog dataset: a file or a dataset dropped on
the node, or a file picked with its **Choose file**, sets it, and its reference
is the dataset's id. Data Loading's starter reads one:

```python
data = curio_load_data([!! data !!])
return data
```

An input can pick a `dataset` widget's dataset instead: its `options` name the
input in `pickedBy` and give in `choices` the dataset each of its texts picks
([Inside a node](USAGE.md#inside-a-node)).

A `choice` widget of a Python node can take its choices from an input: its
`options` name that input in `choicesFrom`, in place of `choices`. Whoever uses
the node connects one that returns the list of texts
([Choices that follow the data](USAGE.md#choices-that-follow-the-data)):

```json
{ "name": "scheme", "type": "choice", "label": "Scheme", "options": { "choicesFrom": "input_0" } }
```

To have the node's **Widgets** tab show only its controls, add
`"opensOnControls": true`, as Data Loading and Data Export do: a label and a
control for each widget, as on a dashboard tile, with no tags, **Edit**,
**Delete**, **Add widget** or selections. The node opens there while its code
reads one of its widgets, and the code stays on the **Code** tab. So does a node
with a spec, such as Shade's Measure Shade, its spec on the **Grammar** tab. A
node whose code reads none of its widgets opens on its code. A node with neither code nor
a spec opens on what its behavior shows, as Simple View opens on its cards.

When the starter is the node's whole content and only its widgets change from
one use to the next, add `"starterIsContent": true` beside `source`. A node the
**Dataflow Builder**'s plan creates from the template then starts with the
starter and the template's widgets, each widget the plan declares set over the
one of its name, and **Solve** leaves its content as it is. Without it, a planned
node is created with the template's widgets and no content, and Solve writes its
content.

A starter that each use edits leaves the flag out, as Rasterization's Raster
Calculator does: its starter,
[`sources/raster-calculator.py`](../packages/curio.rasterization@1/sources/raster-calculator.py),
returns one operation and lists the others, so a dropped calculator opens with
it and Solve writes the operation each planned one needs.

A node made from a template can also read a view's selection through a
selection tag, `[!! selection name !!]` ([Selection tags](USAGE.md#selection-tags)).
A template does not declare selection tags: each names a view of one dataflow,
so it is added on the canvas, in the node's **Widgets** tab.

The source can also read its input through input chips
([Several inputs](USAGE.md#several-inputs)): `[!! input_0 !!]` is the input,
`[!! input_0.height !!]` a column's name, and `[!! input_0:table_osm_roads !!]`
one layer of the several an Autark node hands on, as a GeoDataFrame in Python
and a FeatureCollection in JavaScript:

```python
roads = [!! input_0:table_osm_roads !!]
return roads[roads["highway"] == "primary"]
```

This code also takes a single roads GeoDataFrame, from a Python node or Data
Loading: an input that is one frame with no layer name is the layer. The same
holds in a Vega-Lite or Autark spec, where the chip becomes the name the frame
is read by, `"input_0"`.

### Modules beside your template

A node's logic is functions of Python modules that ship in the package's
`sources/` folder. Its template's source holds the node's settings, imports
one function with an ordinary `import` statement and returns its call:

```
packages/me.heights@1/
├── manifest.json                  # "source": "sources/caller.py"
└── sources/
    ├── caller.py
    └── building_height/
        ├── __init__.py
        └── convert_to_raster.py
```

```python
from building_height.convert_to_raster import convert_raster

return convert_raster(input_0, zoom=[!! zoom !!])
```

- A node's logic is in its package's functions
  ([Extending](EXTENDING.md#a-nodes-logic-is-in-its-packages-functions)). The
  template's source holds the node's settings, as widgets or constants, and a
  short call: Media's Sample Video Frames returns a call of
  `sample_video_frames`, from Media's `media_collections`, which reads its
  `every_seconds` widget as `float([!! every_seconds !!])`.
- A module's `__all__` names what it offers, and each function it offers says
  what it does in the first paragraph of its docstring. That is what users and
  agents read of it: the header above a node's code lists those functions
  under **Functions**
  ([Node Catalog](NODE-CATALOG.md#functions-a-node-can-call)), with each one's
  call and that paragraph, **View details** lists them under **Modules**,
  **New node from a Python function** offers them, and an agent that writes a
  node's code reads them. A module with no `__all__` offers every function
  whose name does not start with `_`.
- Write that paragraph as reST: ``` ``name`` ``` or ``` :func:`name` ``` for
  code and `*name*` for a parameter. The views show the code in the code font
  and the parameter in italics, never the marks, and a node made from the
  function has the paragraph's words, without them, as its description.
- A folder's `__init__.py` can offer what its other modules define, and the
  modules offer nothing of their own:

  ```python
  # sources/building_height/__init__.py
  from .convert_to_raster import convert_raster

  __all__ = ["convert_raster"]
  ```

  ```python
  # sources/building_height/convert_to_raster.py
  __all__ = []
  ```

  Functions then lists `convert_raster` under `building_height`, and a click
  on it writes `from building_height import convert_raster`.
- A module is a `.py` file, or a folder of `.py` files, directly in `sources/`,
  named like a Python identifier. The files your templates name as their
  `source` are not modules.
- Modules import each other by name or relatively (`from .scale import FACTOR`).
- They are importable while a node of your package runs, or a node of a
  package that names yours in `manifest.dependencies.packages`, and by no
  other node. A new version of the package takes effect on the next run.
- **New node from a Python function** in the Node Catalog drawer writes a
  template that calls one of their functions
  ([Node Catalog](NODE-CATALOG.md#new-node-from-a-python-function)).
- **One name, one package.** Two installed packages cannot ship a module of the
  same name: installing the second is refused, and the message names both
  packages and the module. Name a module after your package
  (`heights_raster/`), not `scripts/` or `utils/`. Two majors of one package may
  keep the same names.
- A module named like a library the node already has loaded (`json`, `pandas`)
  is refused when the node runs.
- Imports inside your modules are not detected: list the libraries they need in
  `manifest.dependencies.python`.

### A document of your own

A node of your package can hold a document in your package's own words in place
of code: the plan of a garden, or every run of a model with its settings, as in
[Weather Simulations](../packages/curio.weather-simulations@1/README.md), which
ships with Curio. Your package brings the document's **grammar**, a file of rules
and a Python function that takes the document:

```
packages/me.garden@1/
├── manifest.json
├── grammars/
│   └── garden-plan.schema.json    # the rules
└── sources/
    ├── garden-plan.json           # the document a new node opens with
    └── garden_plan.py             # the function that takes it
```

The manifest names the two under `grammars`, which holds up to eight, and a
template names the grammar in `grammarId`. Such a template has
`"editor": "grammar"`, `"behavior": "code"` and `"engine": "python"`:

```json
{
  "id": "me.garden",
  "grammars": {
    "garden-plan": {
      "schema": "grammars/garden-plan.schema.json",
      "run": "garden_plan:plan"
    }
  },
  "templates": [
    {
      "id": "garden-plan",
      "label": "Garden Plan",
      "category": "computation",
      "engine": "python",
      "editor": "grammar",
      "grammarId": "garden-plan",
      "behavior": "code",
      "hasWidgets": true,
      "inputPorts": [],
      "outputPorts": [{ "types": ["DATAFRAME"], "cardinality": "1" }],
      "source": "sources/garden-plan.json"
    }
  ]
}
```

The rules, `grammars/garden-plan.schema.json`, are a
[JSON Schema](https://json-schema.org/):

```json
{
  "type": "object",
  "required": ["season", "beds"],
  "additionalProperties": false,
  "properties": {
    "season": {
      "enum": ["spring", "summer", "fall"],
      "description": "When the beds are planted"
    },
    "beds": { "type": "array", "items": { "$ref": "#/$defs/bed" } }
  },
  "$defs": {
    "bed": {
      "type": "object",
      "required": ["name", "crop"],
      "additionalProperties": false,
      "properties": {
        "name": { "type": "string" },
        "crop": {
          "enum": ["Beans", "Maize", "Onions"],
          "enumDescriptions": [
            "climb on maize, and feed the soil",
            "tall, in the middle of a bed",
            "keep the flies away, but not beside beans"
          ]
        },
        "beside": { "type": "string", "description": "The name of a bed next to it" }
      }
    }
  }
}
```

The function, in `sources/garden_plan.py`, gets the document as a dict, and
what it returns is the node's output:

```python
"""The plan of a garden, from one document."""
import pandas as pd

__all__ = ["plan"]


class DoesNotGrow(ValueError):
    """A plan that no garden can have."""


def plan(document):
    """One row for each bed of a garden: its crop, its season and the bed beside it."""
    crops = {bed["name"]: bed["crop"] for bed in document["beds"]}
    for bed in document["beds"]:
        if {bed["crop"], crops.get(bed.get("beside"))} == {"Beans", "Onions"}:
            raise DoesNotGrow(f"{bed['name']}: beans do not grow beside onions")
    return pd.DataFrame(document["beds"]).assign(season=document["season"])
```

And `sources/garden-plan.json` is a document, JSON with chips:

```json
{
  "season": "spring",
  "beds": [
    { "name": "north", "crop": "Maize" },
    { "name": "south", "crop": "Beans", "beside": "north" }
  ]
}
```

As the node runs, Curio writes the document as the argument of the function,
`return plan({...})`. The node then runs, keeps its result and goes out of
date as a node with code does.

**What the editor does with the rules.** On the node's **Grammar** tab it
suggests the names an object takes and the choices of an `enum`, in the order
of the file, each with its text from `description` or `enumDescriptions`. It
underlines what the rules do not take, and its tooltip says what was meant:
`'Bean' is not one of its choices. Did you mean Beans? It takes Beans, Maize,
Onions`.

**What a run does with them.** It checks the document before your function
gets it, and stops with every mistake at once, each with its place:

```
season: 'sprng' is not one of its choices. Did you mean spring? It takes spring, summer, fall
beds[1]: 'crop' is missing
```

So your function gets a document that fits the rules. What the rules cannot
say, such as two crops that do not go together, the function says: it raises an
error whose class one of your package's modules defines, and the node shows
that error's message alone. Any other error shows with its whole traceback.

**Chips.** A chip that is a whole value is that value, with quotes or without:
`"beds": "[!! input_0 !!]"` hands your function the table, the layer or the
list on `input_0`. The rules are asked about a list, an object, a number or a
text that an input brings, and not about a table, a layer or a raster. A
widget's chip between quotes is the widget's text, so `"season": "[!! season !!]"`
gives the node, and its tile on a dashboard, a menu of seasons.

**What the rules are written in.**

- JSON Schema 2020-12, in one file of at most 256 KB, in these keywords: `type`,
  `enum`, `const`, `required`, `dependentRequired`, `properties`,
  `patternProperties`, `additionalProperties`, `propertyNames`,
  `minProperties`, `maxProperties`, `items`, `prefixItems`, `minItems`,
  `maxItems`, `uniqueItems`, `minimum`, `maximum`, `exclusiveMinimum`,
  `exclusiveMaximum`, `multipleOf`, `minLength`, `maxLength`, `pattern`,
  `allOf`, `anyOf`, `oneOf`, `not`, `if`, `then`, `else`, `$ref`, `$defs`,
  `definitions`, `title`, `description`, `default`, `examples`, `$comment`,
  `$schema`, `$id`, and `enumDescriptions`, a text for each choice of the `enum`
  beside it.
- `$ref` leads to rules in the same file, such as `#/$defs/bed`, through at most
  40 references one after the other. A keyword beside it is one that the rules
  it leads to do not have.
- A `pattern` is one that JavaScript and Python both read. The `description`
  beside it says how the text is written, and a run that refuses a text quotes
  that description.

**What the function is.** `run` names it as `<module>:<name>`, a module in
`sources/` and a name its `__all__` lists. The document is its first parameter,
and every other one has a default. The first paragraph of its docstring says
what the node does: the row of chips above the document shows the function
under **Functions**, and agents read it.

An install refuses a package whose manifest, rules or function break these
rules, and the message names each problem. A Garden Plan node saved with **Save
as package node** stays in its package, whose function its document needs.

Agents write such a document by the same rules: one that writes the node reads
the file, up to 24,000 characters of it, and the function's docstring, and
corrects what the run names.

### Tags and data types

The **Projects** page files each dataflow under tags and data types
([Finding a dataflow](USAGE.md#finding-a-dataflow)). Curio finds most of them in
the dataflow itself: the libraries its code imports, the files it names, its
Vega-Lite and Autark nodes, its models and its datasets. For what your nodes
bring that their code does not show, declare `dataflowCategories` at the top of
the manifest, for every node of the package, or in one template:

```json
{
  "id": "me.flood",
  "dataflowCategories": { "tags": ["Hydrology"] },
  "templates": [
    { "id": "flood-depth", "dataflowCategories": { "dataTypes": ["Rasters"] } }
  ]
}
```

A dataflow with a `flood-depth` node is then under Hydrology and Rasters. A name
the page already lists, such as Rasters, files the dataflow there; a new name,
such as Hydrology, adds an entry. A list holds up to 20 names, each up to 40
characters.

### Skills for the agents

Curio's agents know each of your nodes by its manifest, its starter and its
modules' docstrings. To tell them how to do a task with your nodes, such as which
node does what and the rules its code follows, add a skill: a folder of the
package's `skills/`, named as the skill, that holds a `SKILL.md`.

```
packages/me.flood@1/
├── manifest.json
├── sources/
└── skills/
    └── flood/
        └── SKILL.md
```

```markdown
---
name: flood
description: >-
  Use this skill when a task writes or wires a flood-depth node, such as the
  depth of a flood under each scenario's rainfall.
license: MIT
metadata:
  author: me
  version: "1.0.0"
  curio-templates: flood-depth
---
## Flood depth

A flood-depth node takes ...
```

- The file is in the [Agent Skills format](https://agentskills.io/specification):
  `name`, the folder's name, and `description`, which says when to use the
  skill, then the body the agents read, as you wrote it.
  [EXTENDING §9](EXTENDING.md#9-writing-a-skill) has every rule.
- Every agent on a dataflow that uses your package lists your skills, and
  loads one when a task matches its description. The
  [Skill Catalog](SKILL-CATALOG.md#skills-from-packages) lists them with your
  package's name, for every account that can add the package.
- `curio-templates` names your templates, by their `id`: a run that writes a
  node of one of them is handed the skill.
- `curio-asks` may name words of a person's chat message, a comma between
  each, such as `curio-asks: flood depth, flooding`: a chat message that
  holds one as a whole word, on a dataflow that uses your package, hands the
  chat the skill.
- Name a skill after your package: a skill whose name one of Curio's skills
  already has is left out.
- An import of a package whose skill breaks the format is refused, and the
  message names the file. After editing a skill in place, run
  `python scripts/regen_integrity.py packages/me.flood@1`, as after any other
  file.

---

## Tier 2: a node with its own interface

A custom-UI node replaces the code editor with controls you write: a React hook
that renders JSX inside the node body, reads upstream data, and pushes results
downstream. When you port a paper's interface, look for one of Curio's views
first ([PORTING.md, Turn the interface into views](PORTING.md#6-turn-the-interface-into-views)).

> [!IMPORTANT]
> **Save as package node cannot do this.** A new package it builds carries
> `manifest.json` and `sources/`, never the compiled bundle a custom UI needs.
> So the in-canvas flow always produces a node Curio itself draws: one of code,
> or of the kind you saved (a chart, a map, a Simple View, a Note), and forking
> a custom-UI package that way loses its interface. Saving into an existing
> package keeps its bundle. Tier 2 has to be authored from files.

### The loop

```bash
# once per package
python scripts/new_package.py me.mynode --with-ui

# after every edit to sources/
cd utk_curio/frontend/urban-workflows
npm run build:packages          # seconds, not the full app build

# then, in the browser
#   first time:  Node Catalog -> Browse Node Catalog + -> Browse all -> Add to project
#   after that:  reload the page
```

Curio serves your node's bundle from your *installed copy* in the user store,
not from `packages/`. Opening a dataflow, which a page reload does, replaces
that copy with the one in `packages/` when the files there changed and you have
not edited the installed copy yourself.

### What the scaffold gives you

```
packages/me.mynode@1/
├── manifest.json                  behaviorScript: "scripts/behaviors.js"
├── sources/
│   ├── index.tsx                  registerBehavior('my-node', useMyNodeBehavior)
│   └── myNodeBehavior.tsx         your node
└── scripts/behaviors.js           built by npm run build:packages
```

Three things have to agree, and this is the most common source of a node that
renders as an empty code box:

1. the template's `behavior` key in `manifest.json`,
2. the key passed to `registerBehavior` in `sources/index.tsx`,
3. the manifest's top-level `behaviorScript` path, pointing at the built bundle.

### The hook

A behavior hook is a React custom hook. It receives the node's runtime `data`
and the shared `nodeState`, and returns the parts of the node it wants to
override:

```tsx
export const useMyNodeBehavior: NodeBehaviorHook = (data, nodeState) => {
  const [value, setValue] = useState('');

  const contentComponent = (
    <div>
      <input value={value} onChange={(e) => setValue(e.target.value)} />
      <button onClick={async () => {
        const stored = await window.curio.storeOutput(data.nodeId, { data: result, dataType: 'dataframe' });
        data.outputCallback(data.nodeId, stored);
        nodeState.setOutput({ code: 'success', content: '' });
      }}>
        Send downstream
      </button>
    </div>
  );

  return { contentComponent };
};
```

`window.curio.storeOutput` keeps the rows as an output, a `dataframe` or a
`geodataframe`, and answers the reference to hand on, as every node hands on
its output. Python and JavaScript nodes read only stored outputs, and a save
records only those.

`contentComponent` is the usual one. The full set (`sendCodeOverride`,
`dynamicHandles`, `handlesOverride`, `defaultValueOverride` and the rest) is
documented in [ARCHITECTURE.md § Behavior Hooks](ARCHITECTURE.md#behavior-hooks)
and typed in
[`registry/types.ts`](../utk_curio/frontend/urban-workflows/src/registry/types.ts).

---

## Reading upstream data

`data.input` usually holds a **reference** to a sandbox artifact, not the data:

```js
{ path: 'art-12', dataType: 'dataframe' }   // from any Python or JS node
{ data: {...},    dataType: 'dataframe' }   // from another custom-UI node
```

Python and JS nodes store their output in the sandbox and hand you an id. To get
the actual rows, read it with `window.curio.fetchData`, the function Curio's
canvas reads outputs with:

```ts
const output = await (window as any).curio.fetchData(ref);
// { data: {...}, dataType: 'dataframe' }
```

It reads the output wherever the canvas does: on the open dataflow's route,
which also reads the outputs the dataflow saved after a new sign-in. Look it up
when you read, not when your bundle loads, because your bundle can load before
Curio publishes it.

A node that only handles the inline shape appears to work when you wire it to
another custom-UI node, then does nothing at all behind a Data Loading node.
`resolveInput` in the hook the `--with-ui` scaffold writes
(`sources/<name>Behavior.tsx`) handles both shapes plus the generic envelopes
the sandbox sometimes wraps around an artifact; keep it.

When your node calls the backend itself, read its address from
`window.curio.backendUrl`, not `process.env.BACKEND_URL`. The env var is
inlined at *your* build time, so a bundle built that way points at your machine
for everyone who installs it.

A `dataframe` payload is column-oriented. Curio's sandbox serialises with
`DataFrame.to_dict(orient='list')`, so **each column is an array** and the row
index is its position:

```js
{ "population": [2746, 8804], "name": ["Chicago", "…"] }
```

Hand-written specs and a bare `DataFrame.to_dict()` produce the row-map form
instead, where each column is an object keyed by row index:

```js
{ "population": { "0": 2746, "1": 8804 }, "name": { "0": "Chicago", "1": "…" } }
```

**Accept both.** A node that requires the row-map form silently sees no data
from any real Curio DataFrame: it has nothing to render and nothing to throw,
so it shows its "connect something upstream" hint forever. Read a cell
through a helper rather than indexing directly:

```js
const cell = (column, key) => (Array.isArray(column) ? column[Number(key)] : column[key]);
```

A `geodataframe` payload is a GeoJSON `FeatureCollection` with three extra
keys the sandbox adds, and one rule about `properties` that is easy to miss:

```js
{
  "type": "FeatureCollection",
  "features": [
    { "type": "Feature",
      "geometry": { "type": "Polygon", "coordinates": [...] },   // the ACTIVE column
      "properties": { "zip": "60601",
                      "centroid": { "type": "Point", ... } } }   // everything else
  ],
  "crs": { "type": "name", "properties": { "name": "urn:ogc:def:crs:EPSG::4326" } },
  "geometry_name": "geom"     // the active geometry column's pandas name, or null
}
```

- **`geometry_name`** is the active geometry column's real name. It is not
  always `"geometry"` - `gdf.rename_geometry("geom")` is legal and common - so
  read this rather than assuming. It is `null` when the frame has no active
  geometry column at all.
- **The active column is excluded from `properties`.** geopandas puts it in
  `feature.geometry` instead, which is why a geometry column can keep its own
  name without ever colliding with a real property of the same name.
- **Secondary geometry columns are ordinary properties**, carrying a GeoJSON
  geometry *object* (the `__geo_interface__` mapping), not a `Feature` and not
  WKT. A frame with `gdf["centroid"] = gdf.centroid` has two geometry columns
  and only the first is in `feature.geometry`.
- **`crs`** is absent when the frame has no CRS.

Both payload kinds also carry a top-level **`schema`** alongside `dataType`:
a `{column: dtype}` map straight from `df.dtypes`, e.g.
`{"zip": "str", "pop": "int64", "geom": "geometry"}`. Read it rather than
sniffing values. pandas 3 reports a string column as `"str"` where pandas 2
said `"object"`, so accept both.

A GeoDataFrame with **no active geometry column** arrives as a `dataframe`,
not an empty `geodataframe`.

---

### Pre-filling your editor from the input

A grammar node can offer a starter spec once it knows what the data looks like.
The hook is `defaultValueOverride` in your behavior, which
[`UniversalNode`](../utk_curio/frontend/urban-workflows/src/components/UniversalNode.tsx)
gives top priority in the `defaultValue` chain.
[`useStarterSpec`](../utk_curio/frontend/urban-workflows/src/hook/useStarterSpec.ts)
does the gating for you: it fills only an empty editor, at most
once, only after an input has arrived, and never over `data.defaultCode`. Give
it a reader and a ladder; `vegaBehavior.ts` and `autkGrammarBehavior.tsx` are
the worked examples. It gives the `starter` and whether the node is still
`choosing` one. Return `defaultValueIsStarter: true` beside the starter, as they
do: the editor shows it, and the dataflow keeps it as the node's spec only once
someone edits it, so an agent's write still lands. Return `choosingStarter: true`
while it is choosing: a run that reaches the node before its starter waits for it
and draws it.

## Things that will trip you up

All of these are real, and none of them produce an obvious error message.

- **Your edit did nothing.** You rebuilt but did not reload the page, or you
  edited the installed copy in the user store, which Curio then keeps as yours.
  See [the loop](#the-loop).
- **Your node renders an empty code editor.** The bundle failed to load or the
  behavior key does not match, so Curio fell back to the generic editor. Open
  the browser console, where a failed bundle logs a warning.
- **`npm run build:packages`, not `npm run build`.** The package target takes
  seconds; the full app build takes minutes and you do not need it. You never
  need `--force-rebuild` for a package change.
- **Hooks live in your package's `sources/`.** The behaviors under
  `utk_curio/frontend/.../adapters/node/` are Curio's own built-ins, registered
  in `builtinBehaviors.ts`. That is a different mechanism, for behaviors that
  must exist before any package is installed. You do not need it.
- **Never bundle your own React.** React, ReactDOM and ReactFlow are
  externalised to `window`; a second copy breaks every hook with an error that
  does not mention React copies at all.
- **`iconRef` takes any Font Awesome solid or brands icon**, as
  `fa-solid:<name>` or `fa-brands:<name>`, with the name
  [fontawesome.com](https://fontawesome.com/icons) gives it. A name Font
  Awesome does not have is not an error: the node shows a cube, with one
  console warning.
- **`integrity.json` goes stale.** Regenerate it with
  `python scripts/regen_integrity.py packages/<id>@<major>`. Nothing verifies
  these hashes today, so a stale file will not break your node, but keep it
  honest anyway. On Windows, expect every file to show as changed; that is a
  line-ending artifact, not a real diff.
- **Restart Curio for a new backend blueprint.** Only relevant if your node adds
  Flask endpoints; a frontend-only change never needs a restart, just a page
  reload.

---

## Submitting your package

Export it as a single file. In the left **Tools panel**, open the **Node
Catalog** dropdown (cube icon), find your package's row, and click the
**download** icon ("Export package"). You get `<packageId>@<major>.curio.zip`.

The export button is on that dropdown's package rows, not in the Node Catalog
drawer, which handles adding and removing rather than export.

The archive contains everything on disk except `integrity.json`, which the
installer regenerates on the recipient's machine. That includes `scripts/`, so a
Tier 2 submission carries its compiled bundle and the recipient needs no build
step.

Before you submit, check that the archive works from a clean state: uninstall
your package (**Remove from project** on its **In project** card), then re-import the archive
(**Import package** in the drawer footer) and confirm the node still behaves.
That catches the most common packaging mistake: a node that only works because
of a file that never made it into the manifest.

To open someone else's submission: **Import package** in the drawer footer. An
archive whose `<packageId>@<major>` you already have is refused.

---

## Where to go next

- [BRINGING-MODELS.md](BRINGING-MODELS.md): a node that runs a model you
  trained, in a model package with its weights.
- [PORTING.md](PORTING.md): a paper's method and views, brought to Curio as
  nodes and a dataflow.
- [NODE-CATALOG.md](NODE-CATALOG.md): how packages are stored, installed,
  versioned, forked, published and shared.
- [EXTENDING.md](EXTENDING.md): the reference for backend blueprints, calling
  external APIs, API-key handling, long-running jobs, dependency declaration.
- [ARCHITECTURE.md](ARCHITECTURE.md): how nodes, descriptors, behaviors and the
  execution pipeline fit together.
- [`docs/schemas/node-package.v4.json`](schemas/node-package.v4.json): every
  field a manifest can declare.
- [QUICK-START.md](QUICK-START.md): if you have not built a dataflow yet, start
  here instead.
