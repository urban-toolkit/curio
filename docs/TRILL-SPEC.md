# The Trill dataflow specification

A Curio dataflow is a single JSON document called a **trill**. This page
describes that format. Every trill is validated against
[`docs/schemas/trill.v1.json`](schemas/trill.v1.json) (JSON Schema Draft 2020-12),
and the schema is the source of truth for what fields a dataflow can carry.

Trills live in two places:

| Where | What |
|---|---|
| `.curio/users/<userKey>/projects/<projectId>/` | a user's saved projects: `spec.trill.json`, with the dataflow's history beside it in `history/`, into which the server imports `nodeProvenance` and `dataflowProvenance` once |
| `docs/examples/*.json`, `docs/examples/dataflows/*.json` | the examples shipped in-repo |

## Structure

```
spec
├── dataflow                    required
│   ├── nodes[]                 required - the boxes on the canvas
│   ├── edges[]                 required - the wires between them
│   ├── name, task,             required - always written by the canvas
│   │   timestamp,
│   │   provenance_id
│   ├── packages[]              node-package lockfile      (backend-owned on update)
│   ├── datasets[]              Data Catalog references    (backend-owned on update)
│   ├── description
│   ├── categories              tags, city, topic, complexity set by hand
│   ├── scenarios[]             named selections of the nodes
│   ├── scenarioSets[]          the sets the scenarios are in
│   ├── agents[]                agent lockfile             (backend-owned, stripped on share)
│   └── agentAttachments[]      live agent bindings        (backend-owned, stripped on share)
├── nodeProvenance              per-node history of runs and edits (written by a canvas of an unsaved dataflow)
└── dataflowProvenance          version history of the whole dataflow (the same)
```

### A node

`id`, `type`, `x` and `y` are required. Everything else is optional, including
`in`, `out`, `goal` and `metadata`: a node an agent adds can hold only
`{id, type, content, x, y}`.

`content` holds the node's payload: Python or JavaScript source, or a grammar
document. A Note (`curio.builtin/note`) holds its text there, in simple
markdown; the other presentation-only templates have no `content`. A Note's
`title` is its heading, shown in its header; its text is on the color in
`metadata.appearance`;
`appearance.backgroundColor` accepts a palette name *or* a `#rrggbb` value,
because agents are instructed to supply either.

`title` is the node's one name, the one its header shows and every other view
names it by. A node starts with its template's label and keeps it until the user
renames the header or an agent names it; a save writes it for every node that
has one, and a Note has none until its author gives it one.

`width` and `height` are the size of a node resized on the canvas, each written
on its own. `minimized` is `true` while the node is folded to its chip, and
`minimizedWidth` and `minimizedHeight` are the chip's size once its corner
handle resizes it, 250 by 40 when absent; the node opens back at `width` and
`height`.

`metadata.packageTemplateConfig` is what the node settings modal saved for the
node: its title, description, summary, editor mode, engine, which editor tabs it
shows, and its ports. It is absent until the modal saves. It does not repeat the
node's code, which is `content`, and its ports carry no ids. Its `summary` is
absent while the node says what its template does.

`metadata.dataPool` holds a Data Pool's two conflict modes,
`{insideChart, betweenCharts}`, each `OVERWRITE`, `MERGE_AND` or `MERGE_OR`.
Only a mode other than `OVERWRITE` is written; an absent member, or an absent
`dataPool`, means `OVERWRITE`.

`metadata.widgets` lists the node's widgets, written only when it has any. Each
entry is `{name, type, label?, default, value?, options?}`, where `type` is one
of `number`, `slider`, `text`, `choice`, `checkbox`, `checkbox-group`,
`multi-select`, `datetime`, `date`, `location`, `number-list`, `text-list`,
`range`, `file` and `dataset`. `options.choices` lists the options of a choice, checkbox group or
multi-select widget, and `options.display` is `radio` for a choice drawn as
radio buttons. A number or slider widget takes `options.min`, `max`, `step` and
`units`; a slider needs `min` and `max`. A checkbox group or multi-select holds a
list of its choices, a datetime `YYYY-MM-DDTHH:mm:ss` in local time, a date
`YYYY-MM-DD`, and a location `{"lat": ..., "lon": ...}` in WGS84. A widget without a `default` takes
its type's: `min` or 0 for a number or slider, `false` for a checkbox, the first
of a choice's `options.choices`, `[]` for the list types, `[0, 1]` for a range,
`1970-01-01T00:00:00` for a datetime, `1970-01-01` for a date,
`{"lat": 0, "lon": 0}` for a location, and
`""` otherwise. The node's
`content` places a widget as `[!! name !!]`; a run replaces it with `value` when
set, else `default`. A reference on its own becomes a literal of the code's
language (quoted text, a number, a list, a boolean, an object); one inside a string literal
becomes the value's text, escaped for that string. In a Vega-Lite node's spec,
a reference where Vega-Lite reads a field name writes each name with a
backslash before each `.`, `[` and `]` (`rain.mm` as `rain\.mm`), and a name
that already holds a backslash as it is. An old
`[!! name$TYPE$default !!]` marker, or a name the node has no widget for, fails
the run with a message naming it.

A `dataset` widget holds the id of a Data Catalog dataset, layer group or
collection, or `""` until one is dropped on its node; code that reads an empty
one fails the run. `metadata.datasetWidgets` records, by widget name, what a drop
set each one to: `{id, title, format, refs}`, where `refs` are the ids the drop
added to `metadata.datasetRefs` (a layer group's member layers), which the next
drop on that widget replaces.

A `choice` widget of a Python node can name an input in `options.choicesFrom`, in
place of `options.choices`: `input_0`, whose value is the list of its choices, or
`input_0.<key>`, the list under a key of the dict on that input. The choices are
texts, at most 5,000. The file holds the text picked and not the list: a run
reads the list before the node's code runs, and stops the node when the text is
not in it. The number follows its input when a connection above it is deleted;
`input_?` names an input whose own connection was deleted, which a run refuses.

`metadata.selections` lists the node's selection tags, written only when it has
any. Each entry is `{name, node, column, ids}`: `node` is the id of a Vega-Lite
or Autark node, and `ids` the values of `column` in the rows that view's latest
selection picks, each once, in row order. On an Autark map whose tiles people
select, `column` is `tile_id`, and `ids` are those of the tiles selected, each
`zoom/column/row`. The node's `content` places a tag as
`[!! selection name !!]`; a run replaces it with `ids`, written as a list. A tag
holds at most 10,000 ids; for a larger selection it holds `count` in place of
`ids`, and a run that reads it fails with a message saying so, as it does for a
name the node has no tag for. A tag written by a tab in the dataflow's room
also holds `tab`, that tab's id in the room; an emptied tag holds none. A view
drawn again in a tab of another account leaves the tag as it is while the tab
it names is in the room.

`metadata.sharedSelections` holds the agents' selections in the node's views,
written only when it has any: one entry by view, `*` for the node's one view (a
Vega-Lite chart, an Autark node of one view), else the `id` of a map or plot of
an Autark node of several views. Each entry is `{field, values}`, the values of
`field` in the rows the agent picked, each once, each a text of at most 256
characters or a finite number, at most 10,000 of them, with the agent's `agent`
name, `coord`, `attachmentId`, `changeId`, `asker` `{account, name}` and `at`,
and `layer` for a layer of an Autark view. On an Autark map whose tiles people
select, `field` is `tile_id`, `values` are the ids of tiles of any zoom, and
there is no `layer`. Every tab of the dataflow shows it in that view. Only an
agent adds or changes one, a version put back brings back those it held, and a
person's Clear takes it off for everyone. A dataflow a person makes, imports,
saves as a copy or duplicates starts with none.

`metadata.copiedFrom` is written only on a copy: one made by Duplicate selection
or Duplicate scenario, a plan's duplicate, or a scenario dragged in from the
Scenario Catalog. It lists the ids of the nodes the copy descends from, oldest
first, ending with the node it was copied from. Two scenarios' nodes pair when
their ids and these lists meet.

A node's history in `nodeProvenance` also holds an entry, `kind` `edit`, with
the code it left, for each change an agent made to its code, its `label`
naming the agent, and a node an agent added with its code starts with one. A Map Editor node's history holds one for each change made in
its body too, its `label` saying what it changed.

### An edge

`id`, `source` and `target` are required. `type` is present only on an interaction
edge, where its single legal value is `"Interaction"`; absence means a plain data
edge. There is no `"Data"` value.

`sourceHandle` and `targetHandle` name the concrete ports. A node whose one input
port takes several edges has a circle per edge: `in` is the first, then `in_1`,
`in_2`, and so on. Its code reads circle N as `input_N`, or through its chip
`[!! input_N !!]`. When the handles are absent, the reader infers a
circle from an `in_N` suffix of `edge.id`, which cannot recover a named port such as
the ones a package template declares.

### Categories

`categories` holds what a person said the dataflow is about, each section a list
of short labels: `tags`, `city`, `topic`, and `complexity` (one of Beginner,
Intermediate or Advanced). The Projects page filters by these, and by two things
this document does not store: where the dataflow came from (a use case, an
example or a test that ships with Curio), and the tags and data types its nodes
imply (an Autark node, `import geopandas`, a raster dataset). A save that leaves
`categories` out keeps the ones already saved.

### Scenarios

`scenarios` lists named selections of the dataflow's nodes. Each one is
`{id, name, color, description?, nodes, set, context, outcomes, collapsed?, box?, source?}`:

- `id` is unique among the scenarios, `color` a hex color such as `#2a9d8f`, and
  `nodes` the ids of its scenario-specific nodes, the nodes in its box: what it
  changes.
- `set` is the `id` of its scenario set in `scenarioSets`.
- `context` is its shared context: the ids of the nodes upstream of it, outside
  every box, that it uses. `outcomes` is its shared outcomes: the ids of the nodes
  downstream of it, outside every box, that it feeds. Both list their nodes in
  the dataflow's order, and a node in them can belong to some of a set's
  scenarios only.
- `collapsed` and `box` say whether the canvas draws it as one box, and where.
- `source` names the project and scenario it was dragged in from.

`scenarioSets` lists the scenario sets, each `{id, name, description?, shared?, source?}`:
the scenarios that answer one question, compared on the same shared context and
shared outcomes. Scenarios of different sets never mix.

- `id` is unique among the sets, and `name` is what the canvas and the Scenario
  Catalog call the set; no two sets of a dataflow share a name.
- `shared` says how the canvas draws the set's shared context and shared
  outcomes: `shared.context` and `shared.outcomes` each hold `collapsed: true`
  when that group is drawn as one box, and `box`, `{x, y}`, where that box sits.
  It is written only when a group is collapsed or its box was moved.
- `source`, `{project, set}`, names the project and the set a set dragged in
  from the Scenario Catalog copies. A later scenario of that set dragged into
  the dataflow joins this set.

A node belongs to at most one scenario: a save that puts a node in two, or gives
two scenarios one id, is refused. A save drops ids that are not nodes of the
dataflow, so deleting a node removes it from its scenario, its context and its
outcomes. A scenario whose last node was deleted keeps its name and color until
it is deleted itself.

Every write of a dataflow puts each scenario in a set. A scenario written
without `context` or `outcomes` gets the nodes found by following the edges up
and down from its nodes, never into a box and never along an interaction edge.
An `outcomes` list keeps only the nodes found by following the edges down, and
one that holds none of them, an empty one among them, gets them all.
Scenarios written without a `set`, or with one `scenarioSets` does not list, go
in new sets, those that share a context or outcome node in the same one. A new
set's `id` is `set-` and its first scenario's id, with `-2`, `-3` and so on when
that is taken, and its `name` is the dataflow's when it is the only set, else
its scenarios' names joined by " vs ". A set no scenario names is dropped.

The canvas writes `scenarios` and `scenarioSets` on every save, and an empty
list clears them. A save that leaves the keys out keeps the ones already saved,
and a dataflow without scenarios has neither key. Version snapshots and an
agent's view of the dataflow carry them only when there are some.

### Ownership

Three sections are **backend-owned on update**, so the server overwrites whatever
a client sends and a stale browser tab cannot clobber them: `packages`,
`datasets`, and the agent sections. Two are additionally **stripped on share**: `agents` and
`agentAttachments` are removed from the copy served behind a share link, so a
shared dataflow never carries them and they can never be required.

## What lives in the manifest, not here

**Nodes are defined by package manifests.** A node's `type` is a coordinate
(`<packageId>/<templateId>` or `…@<major>`) into a manifest's `templates[].id`,
and `dataflow.packages` is the lockfile naming which manifests must be installed
for those coordinates to resolve. The trill schema validates the *shape* of that
coordinate and stops there.

Everything a template decides is therefore out of scope here, because it depends
on which packages are installed:

| Constraint | Lives in |
|---|---|
| Whether a `node.type` exists at all | `templates[].id` |
| Which `targetHandle` ids are legal | `template.inputPorts` |
| Whether `node.in`/`out` are *compatible* | `port.types`, `port.cardinality` |
| Whether a node has code at all | `template.editor` (`none` means it does not) |
| Whether an interaction edge is legal | `template.bidirectional` |
| What language `content` is written in | `template.engine` |

See [`docs/NODE-CATALOG.md`](NODE-CATALOG.md) and
[`docs/schemas/node-package.v4.json`](schemas/node-package.v4.json). Two details
where the two schemas nearly agree:

- The **port-type enums differ by exactly one value**. A manifest port declares a
  *capability* and lists the six `SupportedType` members; `node.in` and `node.out`
  record *what a node is currently set to* and add `DEFAULT`.
- `node.type`'s template half uses the same grammar as `templates[].id`. A test
  asserts they stay equal, since the two schemas version separately.

The trill schema does **not** enum `node.type`, because packages are
user-installable.

## Checking a dataflow

```bash
python scripts/validate_trill.py docs/examples/           # a file or a directory
python scripts/validate_trill.py --all                    # every corpus, including .curio
python scripts/validate_trill.py --all --resolve          # also check types resolve
```

`--resolve` adds the manifest check the schema cannot do: every node type must
correspond to a template under `packages/`. Every check also refuses a node in
two scenarios and a scenario member that is not a node.

Snapshots inside `dataflowProvenance.versions` are held to a **relaxed** version
of the same shape, requiring only `nodes` and `edges`.

## Laying a dataflow out

The schema says nothing about where a node sits, so a spec can be perfectly valid
and still draw its boxes on top of each other. That is a layout question, and it
has its own tool:

```bash
python scripts/tidy_example_layout.py --all            # check, exit 1 on drift
python scripts/tidy_example_layout.py --all --write    # apply
```

It rewrites nothing but `x` and `y` on `dataflow.nodes[]`, and it refuses a file
it cannot reproduce byte-for-byte rather than reformatting it. Scope is the
curated gallery examples only: `docs/examples/dataflows/` is hand-tuned fixture
material, and `.curio/` is your own work.

CI validates the committed examples on every push. It cannot see your own
projects, since `.curio/` is gitignored, which is what the CLI is for.
