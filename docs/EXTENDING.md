# Extending Curio with new node packages

Curio nodes are defined by **packages**, not by code. A package is a directory under [`packages/`](../packages/) that ships a `manifest.json` declaring one or more node *templates*. Each template references a **behavior key** that resolves to a React hook implementing the node's behaviour. Optionally, a behavior hook calls a backend route in Curio for work the browser and the sandbox cannot do.

This guide walks through adding a new node package end-to-end. Its examples are code in this repository: the package `python scripts/new_package.py <id> --with-ui` writes for a node with its own React interface (manifest, behavior hook, `behaviorScript` bundle), [`model.scout.deep-umbra@1`](../packages/model.scout.deep-umbra@1/) for a code node with Python dependencies declared in `manifest.dependencies.python`, a module of its own and sandbox helpers, the built-in Spatial Join for a node with two input ports whose code calls its package's function, and the [Discovery Catalog](DISCOVERY-CATALOG.md) for third-party APIs, per-account keys and long downloads. Easier packages can skip several of the steps below.

> [!TIP]
> **Writing your first package?** Start with [`docs/AUTHORING-NODES.md`](AUTHORING-NODES.md), a task-ordered walkthrough from `git clone` to a working node, including the edit → rebuild → reload loop. Scaffold with `python scripts/new_package.py <id> [--with-ui]`; with `--with-ui` it writes a minimal custom-UI node with no API keys or heavy dependencies. Come back here for the reference detail: backend blueprints, external services, dependency declaration, and the manifest's finer points.
>
> **Bringing a paper's method?** Start with [`docs/PORTING.md`](PORTING.md): it says which of the paper's steps become node types of a package, and which are nodes of types Curio has.

## Every catalog is a folder of manifests

Each catalog lists folders, one per item, each with a `manifest.json` that declares what the item is and brings. The catalog's guide describes its manifest.

| Catalog | Shipped folder | Schema | Its manifest |
|---|---|---|---|
| Node | [`packages/`](../packages/) | [`node-package.v4.json`](schemas/node-package.v4.json) | [NODE-CATALOG §6](NODE-CATALOG.md#6-the-manifest) |
| Model | [`packages/`](../packages/), packages of kind `model` | [`node-package.v4.json`](schemas/node-package.v4.json) | [MODEL-CATALOG §6](MODEL-CATALOG.md#6-the-manifest) |
| Data | [`datasets/`](../datasets/) | [`dataset.v1.json`](schemas/dataset.v1.json) | [DATA-CATALOG §7](DATA-CATALOG.md#7-the-manifest) |
| Discovery | [`discovery/`](../discovery/) | [`discovery-source.v1.json`](schemas/discovery-source.v1.json) | [DISCOVERY-CATALOG §8](DISCOVERY-CATALOG.md#8-the-manifest) |
| Agent | [`agents/`](../agents/) | [`agent-package.v1.json`](schemas/agent-package.v1.json) | [AGENT-CATALOG §6](AGENT-CATALOG.md#6-the-manifest) |
| Skill | [`skills/`](../skills/), and a package's `skills/` | The frontmatter of the [Agent Skills format](https://agentskills.io/specification) | [SKILL-CATALOG §6](SKILL-CATALOG.md#6-the-skill-format), and [§9 Writing a skill](#9-writing-a-skill) |

The Scenario Catalog has no manifests: it lists the scenarios saved in your projects. A skill's folder holds a `SKILL.md` in place of a `manifest.json`, and its frontmatter says what the skill is.

Curio's code names no artifact these folders ship: it reads what each one brings off its manifest, so yours gets what Curio's own get. [`test_no_artifact_ids_in_core.py`](../utk_curio/backend/tests/test_no_artifact_ids_in_core.py) fails on a shipped id in Curio's code, outside its short list of exceptions.

## A node's logic is in its package's functions

What a package's node does is a function of a module of its package. The node's code holds its settings and a short call of that function.

- A module's `__all__` names what it offers, and each function it offers says what it does in the first paragraph of its docstring ([Modules beside your template](AUTHORING-NODES.md#modules-beside-your-template)). The header above a node's code lists those functions under **Functions**, with Curio's own, as agents read them, so a package's nodes list their own package's functions ([NODE-CATALOG](NODE-CATALOG.md#functions-a-node-can-call)). [`test_functions_on_the_node.py`](../utk_curio/backend/tests/test_packages/test_functions_on_the_node.py) fails on a name a shipped module's `__all__` lists that the module neither offers nor defines, and on a function it offers with no docstring.
- A node's code, its template's source, holds its settings, as widgets or constants, and returns one call. Media's Sample Video Frames ([`packages/curio.media@1/sources/video-frames.py`](../packages/curio.media@1/sources/video-frames.py)) returns `sample_video_frames(input_0, curio_derived_file, every_seconds=float([!! every_seconds !!]), max_frames_per_video=int([!! max_frames_per_video !!]))`, from Media's module `media_collections`: its two settings are widgets its template declares, which the call reads by chip, each under a plain cast, `int`, `float`, `str` or `bool`, as Rasterize Buildings' `zoom=int([!! zoom !!])`. A setting no widget holds, such as Track Objects' `TO_SECONDS`, which may be None, is a constant its code sets. An argument may also be a call of one of Curio's catalog functions with its item's id written in it, as Track Objects' `curio_load_model("model.curio.sam3")`. A node that reads a photo's map tiles has one line more, as Extract Sidewalks' `photo = curio_load_tiles(input_0, tiles=None, zoom=19, most=16 * [!! max_windows !!])`: Curio downloads the tiles before the node runs, so the function is given an input, and each other argument is a constant, a widget's chip, a plain cast of one, or a whole number times one of these. A node that takes what a server has so far of a model's runs hands it to its function as `curio_load_runs(input_0)`, as WRF Runs' `return runs_of(curio_load_runs(input_0), domain=[!! domain !!], ...)`: Curio asks the server before the node runs, so the function is given an input, written as it is, and the call is an argument of the returned one, not a line or an item of a list ([§3.9](#39-runs-that-take-hours-on-a-server)).
- A node that loads holds one read of the Data Catalog and its return, and nothing else: of the dataset its widget holds, such as `return curio_load_data([!! raster !!])`. [`test_package_node_code_rule.py`](../utk_curio/backend/tests/test_packages/test_package_node_code_rule.py) fails on a shipped package's node, the built-in package's aside, whose code is more than these rules allow, or names a dataset.
- A package names no city. Its nodes take any city's data, so their code names no dataset, place, coordinate or time zone of one. What a node needs of a place is a widget's value, as Weather Routing's forecast, origin and destination are, or comes with the data, as the forecast's time zone does. A node that reads data in a standard form reads that form's names, as Weather's UTCI reads the columns of UMEP's weather files. A dataflow loads its own data with Data Loading.
- A node can hold a document of a grammar its package brings in place of code ([A document of your own](AUTHORING-NODES.md#a-document-of-your-own)). The document is the node's settings, and the manifest names the function that takes it, so nobody writes the call. [`test_package_node_code_rule.py`](../utk_curio/backend/tests/test_packages/test_package_node_code_rule.py) fails on a shipped node whose first document does not fit its own rules.
- A node calls another package's functions when its package names that package in `dependencies.packages`: Media's Mosaic Rasters returns Rasterization's `mosaic_collection(input_0, curio_output_file)`, from `scout_rasters.mosaic`, and DDRNet23-Slim's Image Segmentation returns the Segmentation package's `segment_images(input_0, model, curio_derived_file, classes=[!! classes !!])`, from `semantic_segmentation`. A package of modules alone, such as Segmentation, defines no node (`"templates": []`) and ships at least one module in `sources/`; the nodes of the packages that name it call it. Curio refuses a package with neither a node nor a module.
- Curio gives node code a function only for what that code cannot do on its own, or must do exactly as Curio's own code does: reach a catalog's item by the id the code names, a photo's map tiles, what a server has of an input's runs, a saved key, a file Curio serves or keeps after the run, Curio's own file formats, the Map Editor's edits and a layer chip. [`skills/node-functions/SKILL.md`](../skills/node-functions/SKILL.md) lists them. [`test_node_functions_sandbox.py`](../utk_curio/backend/tests/test_node_functions_sandbox.py) fails on a `curio_` function that page does not list, and [`test_sandbox_namespace.py`](../utk_curio/backend/tests/test_sandbox_namespace.py) on any other name in node code's namespace but the libraries it pins.
- Package sources and the nodes of the shipped examples import nothing from `utk_curio`. [`test_node_code_imports_no_curio.py`](../utk_curio/backend/tests/test_node_code_imports_no_curio.py) fails on such an import.
- A node that does something new comes in a package, with its functions in the package's modules. Curio adds no built-in node type for it.

## 1. Anatomy of a package

```
packages/<packageId>@<major>/
├── manifest.json   ← declares templates, ports, behavior keys, deps
├── integrity.json  ← sha256 of every other file (regen with scripts/regen_integrity.py)
├── README.md       ← shown in the catalog UI
├── LICENSE         ← optional
├── sources/        ← Python / JS starters, or the TSX behavior hooks
├── scripts/        ← REQUIRED for custom UI: the compiled behaviors.js bundle
├── grammars/       ← optional: the rules of the documents its nodes hold in place of code
├── skills/         ← optional: what the package tells Curio's agents, one folder per skill (§9)
├── tools.md        ← what agents are told of the tools the manifest defines for them (§10)
└── starters/       ← optional per-template starter snippets
```

A `template` inside `manifest.json` declares one node kind. It carries:

- `id` + `label` + `description` + `iconRef`: how the palette and the node's own header show it. `iconRef` names any Font Awesome solid or brands icon, as `fa-solid:<name>` or `fa-brands:<name>` (`fa-solid:tree`, `fa-brands:github`)
- `category` (`data` | `computation` | `vis_grammar` | `vis_simple` | `flow`): palette sectioning, and the node's color: its border on the canvas, and its box in a dataflow's thumbnail on the **Projects** page, in the Scenario Catalog and in the provenance drawer
- `inputPorts` + `outputPorts`: port types and cardinalities (see [`docs/schemas/node-package.v4.json`](schemas/node-package.v4.json))
- `editor` (`code` | `widgets` | `grammar` | `none`): what editor surface to mount
- `grammarId`, with `editor: grammar`: the grammar of the document a node holds. `vega-lite` and `autk-grammar` are Curio's, which draw it. One of the manifest's own `grammars` is run: a function of the package takes the document, with `behavior: code` and `engine: python` ([Authoring nodes](AUTHORING-NODES.md#a-document-of-your-own))
- `behavior`: string key resolved through [`registry/behaviorRegistry`](../utk_curio/frontend/urban-workflows/src/registry/behaviorRegistry.ts) to the React hook that implements the node's behaviour
- `engine` (`python` | `javascript`): if the node runs user code, which sandbox executes it. A template with `hasCode`, an `engine` and no `backendHandler` is one an agent's Solve runs in the sandbox to verify what it writes
- `source` + `starterIsContent`: the starter a fresh node opens with, and whether it is the node's whole content, set through the template's `widgets`. With `starterIsContent`, a node an agent's plan creates starts with the starter too, and Solve leaves it as it is ([Authoring nodes](AUTHORING-NODES.md#widgets-in-a-template))
- `widgets` + `opensOnControls`: the widgets a fresh node starts with, a node an agent creates included, and whether the node's Widgets tab shows only their controls and the node opens there ([Authoring nodes](AUTHORING-NODES.md#widgets-in-a-template))
- `loadsDataset`: a node of this template loads a dataset into the dataflow. The Dataset Finder attaches to it, Solve finds it a source before writing its code ([Agent Catalog](AGENT-CATALOG.md#solve)), and the Data Catalog counts the nodes after it as the dataset's consumers ([Data Catalog](DATA-CATALOG.md#lineage))
- `summary`: what a node of this template does, in at most 80 characters, such as `"Trips that start or end in each place"`. [Zoomed out](USAGE.md#zoomed-out), its nodes show it under their name, in the place of their first two settings and of what they give. It goes over as many lines as the node has room for, three at most, and is cut after them. About 45 characters fit on two lines, for which most nodes have room from 30% zoom on. Leave it out where the settings say more. On the canvas, it is the **Summary** in **Node settings** ([Node Catalog](NODE-CATALOG.md#save-as-package-node))
- `dataIconRefs`: with `loadsDataset`, the icon of each type of data a node of this template can load, such as `{"csv": "fa-solid:file-csv"}`, named as `iconRef` names one. The node's icon carries it as a small badge
- `view` (`{"keyFields": [...]}`): a node of this template draws a view, such as a chart, a map or a plot, which the agents see with `view.picture` and select in with `view.select` ([Agent tools](AGENT-TOOLS.md#the-tools)). `keyFields` names where the node's document names the fields a selection of the view is keyed by: paths into the document, each step after a `/`, with `*` for each item of a list (a value that is no list stands for itself), as the built-in Vega-Lite template's `/params/*/select/fields`. In a view of any grammar but Vega-Lite and Autark, `view.select` keys its selection by the first field the document names there, over the rows that reach the node's first input; a Vega-Lite or Autark node keys it as its grammar's selections name it. A view whose template names no key fields takes no selection. The template's behavior registers how its tab draws a picture of the view and puts an agent's selection back in it (§4.4), and the template ships a views skill ([§9](#9-writing-a-skill))
- `dataflowCategories` (`{"tags": [...], "dataTypes": [...]}`): the tags and data types a dataflow with a node of this template is filed under on the **Projects** page. At the top level of the manifest it covers every template of the package. Curio finds the rest in the dataflow itself, such as Pandas for code that imports it, so declare only what a node's code does not show ([Authoring nodes](AUTHORING-NODES.md#tags-and-data-types))

The frontend's package loader at [`registry/packagesClient.ts`](../utk_curio/frontend/urban-workflows/src/registry/packagesClient.ts) reads every installed package, calls `buildDescriptor()` per template, and registers them in the canvas's node-type registry. Adding a node is therefore *adding a manifest entry plus a behavior hook*; there is no monolithic switch-case anywhere.

## 2. When you need a backend blueprint, and when you don't

Three patterns cover essentially every node Curio ships:

| Pattern | Examples | Backend? |
|---|---|---|
| **Pure-frontend** | `vis-vega`, `vis-simple`, `autk-grammar`, `mosaic-map` (`curio.media@1`: the built-in `autk-grammar` behavior, opened with a document of its own), `measure-shade` and `shade-casters` (`curio.shade@1`: the same, with widgets that write the document), a node made with `scripts/new_package.py --with-ui` | None. The behavior hook does its work in the browser. |
| **Sandbox-Python** | `data-loading`, `python-computation`, `data-summary`, `spatial-join` (geopandas `sjoin`, in its package's `spatial_join`), `accumulated-shadow` (`model.scout.deep-umbra@1`), `image-segmentation` (`model.curio.ddrnet23-slim@1`) | Reuses Curio's existing code sandbox at [`utk_curio/sandbox/`](../utk_curio/sandbox/) via the `code` behavior. User-provided Python runs out-of-process. A package template does the same with its own starter file and Python dependencies (§4.2). |
| **Backend route** | `/storeOutput`, which the scaffold's node calls through `window.curio.storeOutput` | A route in Curio's backend that the behavior hook calls: `/storeOutput` is one handler in [`api/routes.py`](../utk_curio/backend/app/api/routes.py), which hands the rows a node made in the browser to the sandbox to keep as an output. A feature with several routes gets its own Flask blueprint under [`utk_curio/backend/app/<feature>/`](../utk_curio/backend/app/) (§5). Right call when the node needs server-side work the sandbox can't reasonably do. |

Pure-frontend is the right default; reach for the sandbox before a blueprint, and only stand up a blueprint when neither covers it. Third-party data and models come in through the Discovery Catalog (§3), and a node reads them from the Data or Model Catalog.

## 3. Connecting to external services

A third-party API reaches Curio as a **source** in the [Discovery Catalog](DISCOVERY-CATALOG.md): a manifest at `discovery/<sourceId>@<major>/manifest.json` names the host, the key it sends and what it offers, and a provider module under [`utk_curio/backend/app/discovery/providers/`](../utk_curio/backend/app/discovery/providers/) speaks the API. Street-level photos arrive this way, from [`source.mapillary.imagery@1`](../discovery/source.mapillary.imagery@1/manifest.json) ([`providers/mapillary.py`](../utk_curio/backend/app/discovery/providers/mapillary.py)) and [`source.google.street-view@1`](../discovery/source.google.street-view@1/manifest.json) ([`providers/google_streetview.py`](../utk_curio/backend/app/discovery/providers/google_streetview.py)), and image segmentation models from [`source.huggingface.models@1`](../discovery/source.huggingface.models@1/manifest.json) ([`providers/huggingface_models.py`](../utk_curio/backend/app/discovery/providers/huggingface_models.py)). An aerial photo that its service gives as map tiles needs a manifest and no code: its resource describes the request for one tile, as [`source.cookcounty.aerial-imagery-2025@1`](../discovery/source.cookcounty.aerial-imagery-2025@1/manifest.json) does for Cook County's ([`providers/request.py`](../utk_curio/backend/app/discovery/providers/request.py), [DISCOVERY-CATALOG.md, Request sources](DISCOVERY-CATALOG.md#request-sources)). Another photo is another manifest: a source of its own, or the next version of its source, never a change to the request of one that people use. Before writing it, check that the photo's license lets people keep its pictures, that the service gives tiles of the web's map grid (EPSG:3857) with no key and lets browsers read them (its answers carry `Access-Control-Allow-Origin`), and which zooms it has. What is downloaded or added lands in the Data Catalog (a model, in the Model Catalog), and a node reads it from there with `curio_load_collection("<id>")`, `curio_load_tiles` for a photo's map tiles, `curio_data_path("<id>")` or `curio_load_model("<id>")`. The patterns below are the conventions that code follows; [ARCHITECTURE.md, Providers](ARCHITECTURE.md#providers) lists the steps to add a provider.

A source whose publisher asks to be credited says how in `credit`: one line of at most 300 characters, in the publisher's own words.

### 3.1 Always proxy through the backend

Never call third-party APIs from the browser directly:

1. **API keys leak.** Anything built into the frontend bundle, even read-at-runtime values, is visible in DevTools' network tab.
2. **CORS.** Most public APIs (Google, Nominatim) reject browser-origin requests.
3. **Rate-limit hygiene.** Centralising in the backend lets you add caching, retries, and per-user quota in one place.

**Map tiles are the exception.** A page asks a tile service itself, from the browser of whoever opens it: for the tiles in view of a map whose `basemap` is a preset, an address typed in its document or an endpoint of the Discovery Catalog, and for the picture of a photo's tile that Curio does not hold ([ARCHITECTURE.md, Photos of map tiles](ARCHITECTURE.md#photos-of-map-tiles)). Everyone who sees the page can read the address, so write no key in it, nor in the `request` of an endpoint's manifest.

Every Discovery request leaves the backend through one transport, [`discovery/infrastructure/transport.py`](../utk_curio/backend/app/discovery/infrastructure/transport.py): `HttpDiscoveryTransport` sends it under the egress policy with a timeout (`METADATA_TIMEOUT_S`) and a size bound, and refuses an answer that is not a 2xx. A source's `limits.requestsPerMinute` bounds each account's requests to it. A behavior hook that needs the backend calls a Curio route, as the scaffold's hook keeps its rows with `window.curio.storeOutput`, which posts them to `${backendUrl()}/storeOutput` ([`services/api.ts`](../utk_curio/frontend/urban-workflows/src/services/api.ts)).

### 3.2 API keys: a row in API Settings

Pick the pattern by who the key belongs to:

- **Per-account keys** (a Mapillary access token, a Google Maps API key, a Hugging Face token) are **Data source** keys on the **API keys** tab of **API Settings**, never a node input, a line of node code or a field of the dataflow spec. A new key needs only its source manifest's `auth` block (§3.4): no column, migration or list in Curio's code.
  - `secretId` names the key, and the sources that send one key name the same id.
  - `label` is what API Settings calls it (the `secretId` when absent), `helpUrl` where a person gets one, `placeholder` what the empty field shows, and `note` a sentence under the field. Sources that send one key declare these the same way.
  - `"operatorDefault": true` lets whoever runs Curio set one key every account inherits until it saves its own, in the variable `CURIO_DEFAULT_` followed by the `secretId` in capitals, with every other character as `_` (`CURIO_DEFAULT_SOCRATA_APP_TOKEN` for `socrata.app-token`). A manifest never names a variable, and a manifest whose `secretId` would read one of Curio's own settings under that prefix (`CURIO_DEFAULT_LLM_*`, `CURIO_DEFAULT_SAVE_NODE_OUTPUT`) with `operatorDefault` fails to load.
  - API Settings lists one row per `secretId` (`key_rows` in [`discovery/infrastructure/credentials.py`](../utk_curio/backend/app/discovery/infrastructure/credentials.py)): it offers each key without a saved one in the **Kind** list of **Add configuration**, and lists a key once one is saved or the operator supplies one.
  - `PATCH /api/auth/me` saves an account's keys by `secretId` under `source_keys`, in an owner-only file beside its other per-user stores ([`users/source_keys.py`](../utk_curio/backend/app/users/source_keys.py)), and refuses a `secretId` no source declares.

- **Several named secrets per account** (node code keys, LLM configurations) go in an owner-only per-user file written through [`common/owner_only_file.py`](../utk_curio/backend/app/common/owner_only_file.py), as [`users/connection_keys.py`](../utk_curio/backend/app/users/connection_keys.py) and [`agents/infrastructure/llm_configs.py`](../utk_curio/backend/app/agents/infrastructure/llm_configs.py) do.

- **Genuinely operator-wide secrets** that no user should override (an internal data-source token) -> `os.environ.get(...)` at the backend, read at request time so editing `.env` + restart picks it up without rebuilding. Prefer a documented `curio.py start` flag that names the variable, so the knob is discoverable.

Three rules the per-account pattern follows:

**The key goes only to its source's origin.** `_transport_for` in
[`discovery/service.py`](../utk_curio/backend/app/discovery/service.py) wraps
the transport in `CredentialedTransport` with the source's `provider.baseUrl`;
a request to any other scheme, host or port, such as a Mapillary photo on its
CDN, goes without the key. `credential_header` turns the key into a header
(`auth.headerName` plus `auth.valuePrefix`) or, for `auth.scheme: "query"`, a
query parameter (`auth.paramName`). The transport is the only code that adds
it: providers never see the value, and a query key is taken out of every URL
and message the transport hands back (`_keyed`, `_redact`).

**A worker thread loads the user itself.** A download runs on a worker thread,
where `g` is gone. `start_acquire` hands the worker the user's id, never the ORM
row, and the worker loads the user in its own app context before any key is
resolved. A storage scan's transport, key included, is built on the request
thread (`_storage_builder`) and only called from the scan thread.

**What a key fetches stays with its account.** A storage source's listing is
shared by every user when the source sends no key, and kept per account when it
does (`_listing_scope`).

Report presence, never the value. `GET /api/discovery/keys` (`key_rows`) lists
every key with booleans only: `present` (this account saved one) and
`inherited` (the deployment supplies one). The user payload's
`has_source_keys` maps the `secretId` of each key the account saved to `true`.

A package whose backend needs to know *who* is calling must send the bearer
token: send `window.curio.requestHeaders()` as its call's headers. It holds
the token as an `Authorization` header and the dataflow the page shows, which
a Curio started with several backend processes routes the call by. It is a
function, because a package bundle evaluates once, whoever signs in after.
Never check secrets into git.

### 3.3 Public APIs without auth

Nominatim, OpenStreetMap's geocoder, is free and public; it answers the place search of every source's area field. [`discovery/application/places.py`](../utk_curio/backend/app/discovery/application/places.py) follows its usage policy: a `User-Agent` that names Curio, at most one request a second from the server (`MIN_INTERVAL_S`), and answers kept for a day (`CACHE_TTL_S`). A search takes the next free second under the lock and waits for it outside, so a cached answer never waits on Nominatim:

```python
# places.py
with _lock:
    hit = _cache.get(key)
    if hit is not None and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    slot = _take_slot()
wait = slot - time.monotonic()
if wait > 0:
    time.sleep(wait)
payload = transport.json_get(
    search_url(text),
    headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
)
```

Read a public API's usage policy before shipping a source that calls it in a loop, and **cache aggressively** (a single user might re-search the same place a dozen times in one session). Code that calls `requests` itself sets a **timeout** (`requests`'s default is "wait forever") and checks the response status; the Discovery transport does both.

### 3.4 APIs with API keys

A source declares its key in the manifest's `auth` block, which is also its row in API Settings (§3.2). Mapillary sends its token as a header:

```json
"auth": {
  "mode": "required-token",
  "secretId": "mapillary.token",
  "headerName": "Authorization",
  "valuePrefix": "OAuth ",
  "label": "Mapillary access token",
  "helpUrl": "https://www.mapillary.com/dashboard/developers",
  "placeholder": "MLY|...",
  "note": "Mapillary images are CC BY-SA 4.0: each one keeps its creator for attribution."
}
```

Google Street View sends its key as a query parameter:

```json
"auth": {
  "mode": "required-token",
  "secretId": "google.maps-key",
  "scheme": "query",
  "paramName": "key",
  "label": "Google Maps API key",
  "helpUrl": "https://developers.google.com/maps/documentation/streetview/get-api-key",
  "placeholder": "AIza..."
}
```

An `optional-token` source (Hugging Face models) sends the key when the account has one and asks without it otherwise. A `required-token` source the account holds no key for is refused before any job exists: `start_acquire` raises `CredentialRequired` (a `428`) naming the key's `secretId` and the help link, and a search leg reports `needs-token`. A missing key is a message naming what to do, never a stacktrace.

### 3.5 Long-running calls and job-id polling

A batch download, or any external call that takes more than a few seconds, shouldn't hold a connection open. It runs as a Discovery job ([`discovery/application/jobs.py`](../utk_curio/backend/app/discovery/application/jobs.py)):

1. `POST /api/discovery/sources/<source>/resources/<id>/acquire` answers `202` with the job's row (`jobId`, `status`) at once, and starts a daemon thread (`run_in_background`) that does the work and writes its progress onto the job (`bytes_read`, `total_bytes`, `items_done`, `items_total`, `stage_message`). When the account already holds what was asked for, it answers `200` with that and starts no job.
2. The page polls `GET /api/discovery/jobs/<job_id>` and renders `bytesRead`, `totalBytes`, `itemsDone`, `itemsTotal` and `stageMessage` as progress.
3. `DELETE /api/discovery/jobs/<job_id>` asks the job to stop; the worker checks `job.cancelled` between chunks.
4. A job ends in one of the `TERMINAL` states (`completed`, `failed`, `refused`, `cancelled`), carrying the dataset (`dataset`, `datasetId`) or the model (`model`) on success and `error` otherwise.

The store (`JobStore`) is keyed by `(user, job)`, so another account's job id reads as unknown, and a finished job is swept `TTL_SECONDS` (15 minutes) after it ends. It is in memory: restarting Curio loses any job in flight.

### 3.6 Caching expensive responses

The Discovery Catalog's patterns:

- **Key the cache on the request's inputs.** A download already held, by `(sourceId, resourceId, format, parametersHash)`, answers `200` and contacts no portal; the place search keys on the query text.
- **Expire what changes.** A downloaded file stays until its dataset is deleted; a place answer lasts a day (`CACHE_TTL_S` in `places.py`), and a WFS server's capabilities document 15 minutes (`CAPABILITIES_TTL_S` in `providers/wfs.py`).
- **Store per user, serve by id.** A bucket collection's files are cached under the account's own media directory (`media_work_root` in [`discovery/infrastructure/media_dirs.py`](../utk_curio/backend/app/discovery/infrastructure/media_dirs.py)) by [`application/cache_collection.py`](../utk_curio/backend/app/discovery/application/cache_collection.py), capped by `--media-cache-max-file-gb` (`CURIO_MEDIA_CACHE_MAX_FILE_GB`) per file and `--media-cache-max-gb` (`CURIO_MEDIA_CACHE_MAX_GB`) per account, and the files a node derives with `curio_derived_file` go beside them, in a folder of each run's own. Both are served by id from `@require_auth` routes in [`discovery/media_routes.py`](../utk_curio/backend/app/discovery/media_routes.py) (`/api/datasets/<dataset_id>/media/<file_id>`), which look the file up in the caller's own dataset and never take a path from the request.

### 3.7 The error contract back to the frontend

| HTTP | Meaning | Behavior reaction |
|---|---|---|
| `200` | OK | Render the result |
| `400` | Bad input (missing field, malformed body) | Surface inline message |
| `403` | Refused (not yours, or not permitted) | Surface the reason; do not retry |
| `404` | No such route or resource | Surface "not found"; do not retry |
| `405` | Wrong method for this route | A client bug; surface it in development |
| `503` | Service / extras unavailable | Show "install hint" / "backend offline" banner |
| `5xx` | Unhandled backend error | Generic "Lost connection to backend" toast |

`403`, `404` and `405` are what `abort()` and werkzeug's own routing errors
produce; `create_app` registers an `HTTPException` handler alongside the
catch-all, so only genuine unhandled exceptions are `500`.

Always return JSON bodies with `{ "error": "...", "hint": "..." }` for non-200 responses; the frontend reads `hint` to give the user an actionable next step. Don't return plain-text 500s.

### 3.8 Per-package Python dependencies

Curio's `requirements.txt` / `pyproject.toml::dependencies` carries **only** the framework: what the backend and sandbox Flask apps need at module load (Flask, SQLAlchemy, requests, the LLM SDKs, etc.). **Every node package** ships its own data-ops libs in its manifest's `dependencies.python`, including the bundled `curio.builtin@1` (pandas, geopandas, etc.) and optional packages like `curio.weather@1` (rasterio, pythermalcomfort, rasterstats) and the model package `model.curio.ddrnet23-slim@1` (onnxruntime). The `curio start` launcher walks every installed manifest at startup, merges them into a single conflict-aware union, and pip-installs the result before booting the subprocesses. See [`cli/dependencies.py::install_manifest_dependencies`](../utk_curio/cli/dependencies.py) for the walker.

Declare your package's deps in `manifest.dependencies.python`:

```json
{
  "id": "model.curio.ddrnet23-slim",
  "dependencies": {
    "js": {},
    "packages": {},
    "python": {
      "onnxruntime": ">=1.17"
    }
  }
}
```

Accepted spec syntax: PEP 440 comparators (`>=2.0`, `~=4.30`, `==1.5.0`, `!=2.0`), bare versions (`1.2.3` → treated as `==1.2.3`), npm-style carets (`^0.14` → rewritten to `~=0.14`), or empty string for "latest".

A model in the Model Catalog is a model package, so it declares its runtime's libraries the same way, and they install when the model is added, by the path every package takes. A model added from the Discovery Catalog declares `onnxruntime` for an ONNX graph, or `torch`, `transformers` and `safetensors` for a Transformers checkpoint (`RUNTIME_DEPS` in [`discovery/application/model_acquire.py`](../utk_curio/backend/app/discovery/application/model_acquire.py)).

#### How the install/uninstall flow handles them

- **Adding a package from the catalog** copies the package files, then runs `pip install` (via [`utk_curio/backend/app/packages/infrastructure/pip_runner.py`](../utk_curio/backend/app/packages/infrastructure/pip_runner.py)) for every dep that isn't already importable. Already-satisfied deps are skipped, so re-adding the same package is near-instant. The request blocks until pip finishes (v1 sync UX); the confirm button stays busy. Under fork isolation the deps go to the account's own tree, in front of the image's libraries, which win wherever they meet the range: only what neither holds at a version the package and what it needs accept goes into the tree, so a package declaring `torch>=2.6` runs on the image's CUDA torch, and each start installs nothing the tree or the image already has.
- **Removing a package** (Remove from project on its last project, Remove from account, any install over your copy of it, for the copy it replaces: an Update, an archive imported with `replace`, Save as package node into it, a model downloaded again, an agent's build applied over it once the canvas has made its nodes, and Curio's refresh of a copy of a catalog package you never changed once the catalog moves on; and a start's take-off of a package `--guest-packages` no longer names) uninstalls the python deps it declared that **nothing else asks for**: no other installed package declares them and no Installed libraries list names them. They leave from where they were installed: under fork isolation the account's own tree, and nothing else; otherwise the shared interpreter, and there only the ones Curio's pip installed since Curio started. A library that was installed already, such as the image's `torch`, stays. Under fork isolation a library another package still declares stays too, and its copy in the account's tree goes when the image's copy meets every range left, so nodes import the image's. Removing a library in Installed libraries follows the same rule.
- A failed pip install rolls back the package's user-store copy so the user can retry cleanly. The Flask response carries the tail of pip's stderr so the user knows what failed (network error, version conflict, missing wheel, etc.).

#### Packages a package needs

A package whose code imports another package's modules names that package in `dependencies.packages`, as `"<packageId>@<major>": "<version range>"`, or a bare `"<packageId>"` for any major:

```json
"dependencies": {
  "js": {},
  "packages": { "ai.example.shared@1": "*" },
  "python": {}
}
```

Its nodes can import the modules the named package ships in `sources/`, and those of the packages that one names in turn ([`packages/application/python_modules.py`](../utk_curio/backend/app/packages/application/python_modules.py)). Adding the package adds them all, the same way on every path: **Add to project** and a card dropped on the canvas, **Add to all projects**, **Import package**, opening a dataflow whose lockfile names the package, and the examples' seeding at launch (`--with-examples`).

- One function resolves what an add brings: `required_packages` in [`packages/domain/package_closure.py`](../utk_curio/backend/app/packages/domain/package_closure.py), the package and every package it needs, transitively, each once, a cycle included. An entry takes the account's copy when its range allows that copy's version, and an add never replaces a copy in the account. Otherwise it takes the shared catalog's copy at the highest major the range allows.
- Everything is resolved before anything is copied. A package that neither the account nor the catalog holds at an allowed version refuses the add and names that package and the one that needs it. The packages it needs are copied first, each with its Python libraries, and a failure part way takes back every copy the add made. An import checks the same before the archive's package lands and then brings them (`store_install.install_what_it_needs`): when one of them does not install, the archive's package stays and the answer says why.
- The dataflow's lockfile records each package. A bare `<packageId>` entry with several majors in the account takes the major the lockfile names, as a node's own package does.
- The review before an add lists them under **Dependencies**, and its conflict probe (`POST /api/packages/resolve`) resolves them from the catalog with the package, their libraries included.
- A package stays while another one needs it, as a run of that one's node finds it (`needs_of_each` and `needed_by` in [`packages/application/package_dependencies.py`](../utk_curio/backend/app/packages/application/package_dependencies.py)). **Remove from project** is refused while the dataflow's lockfile holds what needs it, and **Remove from account** while the account does. Removed from its last dataflow, it keeps its copy in the account while another package there needs it, and so does a package `--guest-packages` gave and no longer names. Of two packages that need each other, either can go first.
- A node saved into a package is refused when its code calls functions of a package that needs that one (`factory_install.refuse_a_need_both_ways`), since neither could then be added before the other. An agent's build of a package that names such a one is blocked (`review_package_dependencies` in [`packages/builder/deps.py`](../utk_curio/backend/app/packages/builder/deps.py)).
- A node saved from someone else's dataflow can need a package that only its owner has. The save brings it from the shared catalog, or is refused before anything is written (`factory_install.refuse_what_only_the_owner_has`).

#### When to still lazy-import

Even though deps are installed up front, lazy-import expensive libraries inside the code that needs them so a broken install fails per-request with a clean error instead of crashing the backend on startup. The GeoPackage reader of the Data Catalog's installer imports geopandas and pyogrio inside the function that needs them, and turns a failed import into an error that says what the server lacks:

```python
# datasets/install/gpkg.py
def _import_geo():
    try:
        import geopandas as gpd
        import pandas as pd
        import pyogrio
    except Exception as exc:
        raise GpkgError(
            "Importing GeoPackage files requires the geospatial extras "
            "(geopandas / pyogrio), which aren't available on this server."
        ) from exc
    # ...
```

Package modules follow the same rule: the Spatial Join's `spatial_join` imports geopandas inside its functions ([`sources/spatial_join.py`](../packages/curio.builtin@1/sources/spatial_join.py)).

A package's module follows the same rule: the Segmentation package's `segment_images` imports `onnxruntime`, or `torch` and `transformers`, only when it runs a model of that runtime, and a missing library stops that node's run with a `RuntimeError` saying which runtime is missing (`_OnnxRunner` and `_TransformersRunner` in [`semantic_segmentation.py`](../packages/curio.segmentation@1/sources/semantic_segmentation.py)). The model's package declares the runtime, so adding the model installs it.

### 3.9 Runs that take hours on a server

Node code runs for minutes, and on a deployment it has no network. A model that takes hours runs on a server of its own, on another machine, and a package brings two nodes for it, as [`curio.weather-simulations@1`](../packages/curio.weather-simulations@1/README.md) does for the weather model WRF, whose server is [`docker/wrf-server/`](../docker/wrf-server/README.md):

1. **The node of the settings** returns a dict that holds `server`, the address a person typed into its widget **Server**, and `ensemble`, a document in plain JSON that says everything there is to say of the runs. What else the dict holds is the node's own.
2. **The node of the runs**, below it, gives a function of its package `curio_load_runs(input_0)`, the path of a folder:

   ```
   <folder>/answer.json       what the server answered, with the address as it was typed under "server"
   <folder>/document.json     the document it was asked about
   <folder>/<run id>/<name>   each file of each run so far
   ```

Curio asks the server and downloads the files before the code runs, and the node is out of date once the server has more ([ARCHITECTURE.md](ARCHITECTURE.md#runs-on-another-machine)). It asks the servers that the [deployment's file](DEPLOYMENT.md#servers-for-long-runs) names.

A server answers two requests, over HTTPS, in JSON, under a certificate of its own. Each request shows the key that the server made for the Curio that asks, as `Authorization: Bearer <key>`.

**`POST /runs`** asks about the runs of a document:

```json
{"protocol": 1, "package": "curio.weather-simulations", "version": "1.1.0", "document": {"runs": []},
 "send": true, "asker": {"name": "ana", "dataflow": "<16 hex digits>", "node": "<16 hex digits>"}}
```

The answer has an entry for each run of the document, in its order:

```json
{"protocol": 1, "version": "1.1.0", "runs": [
  {"name": "root", "from": null, "id": "3f9a1c22b0d4e6f8", "state": "running", "new": false, "step": "wrf",
   "hours": 48, "done": 31, "left_s": 1500, "says": null,
   "files": [{"name": "d03/20220331T0000Z.tif", "sha256": "<64 hex digits>", "size": 412345}]}]}
```

| Word | What it says |
|---|---|
| `package`, `version` | Of the node that asks, as its manifest has them. In the answer, the version the server goes by |
| `send` | Whether the server is to take the runs it does not have. Only then is there an `asker`: the account's username, a word that stands for the dataflow, and one for the node and the circle of its input. The server drops a run on hold that no asker names any more |
| `id` | 16 hex digits. Runs with the same settings have the same one, and the same files |
| `state` | `unknown`, for a run the server does not have, `on hold`, `waits its turn`, `running`, `done`, `failed` or `stopped` |
| `new` | Whether this request brought the run |
| `hours`, `done`, `left_s` | How many hours the run covers, how many of them are done, and the seconds it still takes, or null |
| `step`, `says` | For people: what the run does now, and why it failed or was not taken, in at most 2,000 characters |
| `files` | A name has up to four parts with `/` between them, each of letters, digits, `.`, `_` and `-`, the first of them a letter or a digit |

**`GET /files/<sha256>`** gives a file that an answer named.

- A request has at most 512 KiB, an answer 4 MiB, 40 runs and 20,000 files, a file 32 MiB, and the files of one answer 2 GiB.
- The node stops with the words of `{"refused": "<words>"}`, which a server sends with 422 for a document it does not take and with 503 when it cannot answer now. It shows 5,000 characters of them.
- Asking twice changes nothing.

For a test, [`tests/_support/run_server.py`](../utk_curio/backend/tests/_support/run_server.py) is such a server, with a model that is made up.

## 4. Walked example: three nodes

One node per pattern in §2: My Node, the node `python scripts/new_package.py me.my-node --with-ui` writes, renders its own interface and keeps its rows through a backend route, Accumulated Shadow (`model.scout.deep-umbra@1`) is a code node in a package, and Spatial Join (`curio.builtin@1`) is a built-in code node with two input ports whose code calls its package's function.

### 4.1 A custom-UI template in the scaffold's `packages/me.my-node@1/manifest.json`

```jsonc
"behaviorScript": "scripts/behaviors.js",
"templates": [
  { "id": "my-node", "behavior": "my-node", "editor": "none",
    "inputPorts":  [{"cardinality":"1","types":["DATAFRAME"]}],
    "outputPorts": [{"cardinality":"1","types":["DATAFRAME"]}] }
]
```

Each entry names a *behavior key* (a string), not a JS module path. The same key can be implemented by an entirely different package and still work, which is how forks and overrides happen. `behaviorScript` names the bundle that registers the key (§4.7).

### 4.2 A code template in [`packages/model.scout.deep-umbra@1/manifest.json`](../packages/model.scout.deep-umbra@1/manifest.json)

```jsonc
"kind": "model",
"dependencies": { "js": {}, "packages": { "curio.rasterization@1": "*" },
                  "python": { "numpy": "", "onnxruntime": ">=1.17", "pyproj": ">=3.7.2", "rasterio": ">=1.4" } },
"model": { "type": "image-to-image", "runtime": "onnx", "entry": "models/deep_umbra.onnx", ... },
"templates": [
  { "id": "accumulated-shadow", "behavior": "code", "editor": "code", "engine": "python",
    "source": "sources/accumulated-shadow.py",
    "widgets": [{ "name": "season", "type": "choice", "default": "summer",
                  "options": { "choices": ["spring", "summer", "winter"], "display": "radio" } }],
    "inputPorts":  [{"cardinality":"1","types":["RASTER"]}],
    "outputPorts": [{"cardinality":"1","types":["RASTER"]}] }
]
```

An input port's `cardinality` sets how many edges the node takes. `"1"` takes one. A single port whose maximum is more than one (`"[1,2]"`, `"[1,n]"`) gives the node a new input circle for each edge, up to that maximum; its code receives them as a list in circle order and reads each through an input chip, `[!! input_1 !!]` (USAGE.md, "Several inputs"). Several input ports take one edge each, each port its fixed circle, `in`, `in_1` and so on, as Spatial Join's input_0 and input_1: its code reads each input by its port, whatever order the inputs arrive in, and an edge taken out empties its own circle and moves no other.

The template reuses the built-in `code` behavior, so the package ships no JavaScript and no `behaviorScript`. `source` is the starter a new node opens with, [`sources/accumulated-shadow.py`](../packages/model.scout.deep-umbra@1/sources/accumulated-shadow.py); it imports the package's own module, `deep_umbra` (`sources/deep_umbra/`), and reads the Season widget through its chip:

```python
from deep_umbra import accumulated_shadow
model = curio_load_model("model.scout.deep-umbra")
return accumulated_shadow(input_0, season=[!! season !!], model=model, output_file=curio_output_file)
```

`deep_umbra` imports `tile_bounds` and `mosaic_rasters` from `scout_rasters`, the module of the Rasterization package, which Deep Umbra names in `dependencies.packages`. Adding Deep Umbra adds Rasterization too (§3.8, "Packages a package needs").

Agents read the same files. A run that writes an Accumulated Shadow node's code gets the template's whole `description`, this starter, and the functions `deep_umbra` and the `scout_rasters` modules offer (their `__all__`), each by its signature and the first paragraph of its docstring, the functions the starter imports first. The header above the node's code lists the same under **Functions**. They are read from the sources with `ast`, never imported (`read_functions` in [`packages/domain/function_nodes.py`](../utk_curio/backend/app/packages/domain/function_nodes.py)), from the modules the sandbox makes importable for the node (`modules_for_node`), in the run's dataflow block ([ARCHITECTURE.md, Agent Prompt Composition](ARCHITECTURE.md#agent-prompt-composition)). `packages.resolve` gives an agent a package's functions and its `dependencies.packages` too. The preamble names no package's templates or functions, so a package documents its functions in their docstrings and shows their use in its starters: that is what an agent knows of them.

A node may call the module of another package its package names in `dependencies.packages`. DDRNet23-Slim's Image Segmentation ([`packages/model.curio.ddrnet23-slim@1`](../packages/model.curio.ddrnet23-slim@1/manifest.json)) names the Segmentation package ([`packages/curio.segmentation@1`](../packages/curio.segmentation@1/README.md)), a package of one module and no node, and its starter, [`sources/image-segmentation.py`](../packages/model.curio.ddrnet23-slim@1/sources/image-segmentation.py), is its settings and one call, its `classes` a text-list widget that, empty as it starts, asks for every class the model names:

```python
from semantic_segmentation import segment_images

model = curio_load_model("model.curio.ddrnet23-slim")

return segment_images(input_0, model, curio_derived_file, classes=[!! classes !!])
```

A model downloaded from the Discovery Catalog gets the same node, its code naming the model, and the same entry in `dependencies.packages`: the node the source's manifest names (`provider.options.node`). A model package's template that ships no `source` opens with the onnxruntime session and `session.run` skeleton the backend writes for any model (`model_default_cell` in [`packages/application/model_packages.py`](../utk_curio/backend/app/packages/application/model_packages.py), served with the starters); a new type of model's node is its package's own source, never a cell of the backend's.

These helpers are in the sandbox's namespace for every Python node, with the other functions node code calls, each given with its arguments in [the functions page](../skills/node-functions/SKILL.md):

- `curio_load_model("<model id>")` ([`sandbox/util/catalog_helpers.py`](../utk_curio/sandbox/util/catalog_helpers.py)) loads a model package's model: its `id`, its `folder`, its `manifest` (the classes a segmentation model names among it, in `labels`) and its `path` (the `.onnx` file or the checkpoint folder its entry names, which the node's code, or its package's module, opens itself: an ONNX model in an onnxruntime session, `ort.InferenceSession(model.path, providers=["CPUExecutionProvider"])`, a checkpoint with the library its package declares). Before the run the backend resolves every id a node's code names to the folder of a model package in the account's store (`resolve_models` in [`execution/node_exec.py`](../utk_curio/backend/app/execution/node_exec.py), over `packages.service.resolve_model_dirs`); a model the store does not hold gets none, and the call says to add it. Models ship as model packages under [`packages/`](../packages/), or are added from the Discovery Catalog's Hugging Face models source (§3).
- A model package may ship without its weights and name them in its `model` block's `fetch`: a Hugging Face repository, the commit to read it at, and each file with its digest, or each file's URL with its size and digest ([MODEL-CATALOG §6](MODEL-CATALOG.md#6-the-manifest), [`packages/domain/model_fetch.py`](../utk_curio/backend/app/packages/domain/model_fetch.py)). For a package that ships with Curio, a node's first run downloads them ([`packages/infrastructure/fetched_weights.py`](../utk_curio/backend/app/packages/infrastructure/fetched_weights.py)), or, when a shipped dataflow declares the package, a start with `--with-examples`, into the folder `--model-weights-dir` names, `~/.curio/model-weights` by default, or, on an isolated server with no such flag, the package's entry folder, and a node reads them in place (`resolve_model_weights` beside `resolve_model_dirs`); [`scripts/fetch_model_weights.py`](../scripts/fetch_model_weights.py) fetches them there ahead. While they are not there, `curio_load_model` stops, naming the script.
- `curio_derived_file(...)` ([`sandbox/util/collections.py`](../utk_curio/sandbox/util/collections.py)) names where an image, a video or a recording derived from a collection's file of any kind goes, such as a photo's overlay (kind `"image"`), in a folder of its run's own that the row's URLs name, which the media route serves back (§3.6); a table is the node's output, and any other file it returns goes where `curio_output_file` says. `segment_images(images, model, derived_file, *, classes=None, overlays=True)`, the Segmentation package's, takes it whole: it runs a loaded segmentation model the way its manifest describes (a `runtime` of `onnx` on onnxruntime, `transformers` on Transformers) over every row's `path`, writes each overlay where `derived_file` says, and returns the rows with `dominant_class`, `dominant_pct`, a `<class>_pct` per class, `overlay_url` and `segment_error` first. `curio_segment`, which did this inside Curio, is a retired name: a call of it raises, naming `segment_images`.

### 4.3 A built-in template in [`packages/curio.builtin@1/manifest.json`](../packages/curio.builtin@1/manifest.json)

A generic Spatial Join that pairs the rows of two inputs whose shapes meet, by an operation picked on the node (or emits input_1's rows with a count of their pairs):

```jsonc
{ "id": "spatial-join", "behavior": "code", "editor": "code", "engine": "python",
  "source": "sources/spatial-join.py", "starterIsContent": true, "opensOnControls": true,
  "widgets": [
    {"name": "operation", "type": "choice", "label": "Operation", "default": "intersects", "options": {"choices": ["intersects", "within", "..."]}},
    {"name": "output", "type": "choice", "label": "Output", "default": "pairs", "options": {"choices": ["pairs", "counts"]}}
  ],
  "inputPorts": [
    {"types":["GEODATAFRAME"]},   // input_0, the left side (circle `in`, top of node)
    {"types":["GEODATAFRAME"]}    // input_1, the right side (circle `in_1`, bottom of node)
  ],
  "outputPorts": [{"types":["GEODATAFRAME"]}]
}
```

Its code, `sources/spatial-join.py`, is its settings and a short call, `return spatial_join(input_0, input_1, operation=[!! operation !!], output=[!! output !!])`, of the function of the package's module [`sources/spatial_join.py`](../packages/curio.builtin@1/sources/spatial_join.py), which holds the join, on geopandas `sjoin`. A run hands the built-in package's modules to every built-in Python node, which lists `spatial_join` under Functions. This one belongs in `curio.builtin@1`, not in a model package, because it's reusable for any spatial workflow. Generally: if a capability is reusable outside the package's narrow theme, factor it out into builtin.

The agents' prompts describe every `curio.builtin@1` template from this manifest: the shared preamble gives its label, description, control, port types, how many connections its inputs accept, and interaction support, and other prompts name templates by label. The backend reads them from the manifest when it starts, so those lists follow a built-in template you add or change with no other edit (see [CONTRIBUTING.md, Agent Text](CONTRIBUTING.md#agent-text)).

A new feature of Curio, a built-in template among them, also gets a skill in [`skills/`](../skills/), in the same change: what the feature does, written for the agents, in a skill the agents that work with it name in their manifests ([§9](#9-writing-a-skill)). A built-in template is in a skill when a skill names it as `{{template.label:curio.builtin/<id>}}`, a kind of chip when a skill shows one through its marker, and a function node code calls when [the functions page](../skills/node-functions/SKILL.md) gives it, in that page's fixed line shapes (`agents/domain/node_functions.py` reads them). `test_feature_skills.py` fails while one is in no skill, and `test_node_functions_sandbox.py` while the functions page and what node code gets in each engine differ.

### 4.4 Behavior hooks

My Node's hook ships inside its package, in `sources/`; the built-ins' live in [`utk_curio/frontend/urban-workflows/src/adapters/node/`](../utk_curio/frontend/urban-workflows/src/adapters/node/). Accumulated Shadow and Spatial Join run on the built-in `code` behavior and need no hook of their own.

- `sources/myNodeBehavior.tsx`, the hook the scaffold writes: reads `data.input` with `resolveInput`, which reads a sandbox artifact reference with `window.curio.fetchData` and passes an inline payload through; keeps the column picked in its body in `useState`; keeps that column as an output with `window.curio.storeOutput`, hands on the reference it answers with `data.outputCallback` and reports through `nodeState.setOutput`. It returns only `contentComponent`.
- A template with several input ports, as Spatial Join's two, needs no hook for them: it gets one fixed circle per port (`buildDescriptor` in [`registry/packagesClient.ts`](../utk_curio/frontend/urban-workflows/src/registry/packagesClient.ts)), keeps what each port holds apart (`data.portInputs`), and its code reads them, port k as `input_k` (`nodeInputFromPorts` in [`utils/inputSlots.ts`](../utk_curio/frontend/urban-workflows/src/utils/inputSlots.ts)).

The package's hook registers from its bundle entry point, `sources/index.tsx`, through `window.curio`:

```tsx
function registerAll(curio: CurioGlobal) {
  curio.registerBehavior('my-node', useMyNodeBehavior);
}
```

The built-in one registers in [`registry/builtinBehaviors.ts`](../utk_curio/frontend/urban-workflows/src/registry/builtinBehaviors.ts):

```typescript
registerBehavior('data-export', useDataExportBehavior);
```

Both land in one global registry; packages reference behavior keys by name, not by import.

A behavior whose template declares a view (§1) registers beside its hook what its tab does for the agents in the view, in the third argument of `registerBehavior`:

- `picture`, how it draws a picture of the view: a function of the node's id and the view's id (null for the node's first view) that answers a PNG of at most 1,600 pixels a side and 1 MB, or why it drew none. The built-in Vega-Lite and Autark behaviors register `pictureOfTheMountedView`, which asks the drawer the node's view hands `providePicture` once it is drawn; an Autark plot draws from its own SVG (`svgPicture`).
- `select`, how it puts an agent's selection back in the view, which the **Show** of the badge below the view asks: a function of the node's id and the view's key (`*` for a node of one view). The built-in behaviors register `selectionInTheMountedView`, which calls what the node's view handed `onShowAgentSelection`. The view's hook reads the agents' selections its node holds (`agentSelectionEntries`), shows each over the rows that hold its values (`rowsOfAgentSelection`), marks the selection it reports with the change it shows (`AGENT_CHANGE`), and tells the badge what it shows (`setAgentSelectionStatus`).

`window.curio` holds `providePicture`, `pictureOfTheMountedView`, `pictureWithinBounds`, `svgPicture`, `selectionInTheMountedView`, `onShowAgentSelection`, `agentSelectionEntries`, `rowsOfAgentSelection`, `setAgentSelectionStatus` and `AGENT_CHANGE` for a package's behavior:

```tsx
curio.registerBehavior('ring-chart', useRingChartBehavior, {
  picture: curio.pictureOfTheMountedView,
  select: curio.selectionInTheMountedView,
});
```

A view whose behavior registers no picture gets none: the agent is told so, and reads it with `node.output.read` instead. A view whose behavior registers no `select` still takes the agents' selections, which its badge names and **Clear** takes off, but its badge offers no **Show**.

A node's UI draws in Curio's two fonts: Rubik for words, the page's own font, which text inherits, and Source Code Pro for code. A style names a font only through their tokens, `var(--curio-font-family)` and `var(--curio-font-mono)` ([`styles/curioTokens.css`](../utk_curio/frontend/urban-workflows/src/styles/curioTokens.css)), or `inherit`; Curio's own code is held to that by [`oneFont.test.ts`](../utk_curio/frontend/urban-workflows/src/tests/styles/oneFont.test.ts). Something that cannot read a CSS variable, such as a chart drawn on a canvas, reads a token with `fontToken` ([`styles/fontTokens.ts`](../utk_curio/frontend/urban-workflows/src/styles/fontTokens.ts)). Text in the code font sits in a `code` or `pre` element, or in one marked `data-curio-code`. A user's chart keeps the fonts it draws in, not Curio's: the text of an Autark plot and the inputs a Vega-Lite chart binds stay in the system font (`system-ui, sans-serif`, in [`components/Node.css`](../utk_curio/frontend/urban-workflows/src/components/Node.css)).

### 4.5 The backend route

My Node's route is a single handler in [`api/routes.py`](../utk_curio/backend/app/api/routes.py) (`POST /storeOutput`), which hands the rows the node made in the browser to the sandbox (`/artifacts/store`), and answers the output reference the node hands on: a Python or JavaScript node reads only a stored output. Reusable utilities a route calls belong under `common/`, not in any specific blueprint. Accumulated Shadow and Spatial Join have no route of their own: their work runs in the sandbox, in their packages' functions.

### 4.6 Shipping the package

Deep Umbra and Spatial Join's package are bundled in-repo under [`packages/`](../packages/); a package of your own goes there too. Seeding covers `curio.builtin@1` plus, when Curio starts with `--with-examples`, whatever the shipped example dataflows declare as dependencies (`example_dep_package_ids` in [`backend/app/packages/application/seeding.py`](../utk_curio/backend/app/packages/application/seeding.py)). Example 24 declares `model.scout.deep-umbra@1`, so Deep Umbra is installed with the examples. A package in neither set is one users opt in to by clicking **Add to project** in the catalog. Generally:

- **Bundled-and-auto-installed** → `curio.builtin@1`, which every user must have, and, with `--with-examples`, the packages a shipped dataflow declares (`curio.activity-pulses@1`, `curio.building-proposals@1`, `curio.ensembles@1`, `curio.weather@1`, `curio.media@1`, `curio.openstreetmap@1`, `curio.parcel-history@1`, `curio.rasterization@1`, `curio.segmentation@1`, `curio.shade@1`, `curio.trips@1`, `curio.vega-lite@1`, `curio.view-field@1`, and the model packages `model.curio.ddrnet23-slim@1`, `model.curio.sam3@1`, `model.curio.tile2net@1`, `model.scout.deep-umbra@1` and `model.scout.weather-gnn@1`).
- **Bundled-and-installable** → optional first-party packages. Visible in the catalog without a remote registry roundtrip.
- **Remote** → publishing through Curio's catalog endpoint, for third-party packages. Same manifest schema.

### 4.7 How behavior distribution works (and why)

When you install a package that ships its own custom node UIs, Curio needs to find a way to load the behavior JavaScript without rebuilding the main app. The mechanism in place today:

1. **The package directory contains both the manifest *and* a pre-built `scripts/behaviors.js`.** For first-party packages (in-repo), `npm run build` produces that JS via [`webpack.packages.config.js`](../utk_curio/frontend/urban-workflows/webpack.packages.config.js). Third-party authors compile their own. The bundle lives under `scripts/` because that subdirectory is one of the archive validator's allowed top-level dirs (see [`archive.py::_ALLOWED_TOP_DIRS`](../utk_curio/backend/app/packages/repositories/archive.py)), so the bundle survives the catalog install round-trip.
2. **The manifest declares the bundle via `behaviorScript: "scripts/behaviors.js"`** (a top-level field, not per-template). The path is relative to the package directory; any allowed-subdirectory location works.
3. **As the canvas or a dashboard opens, the frontend's `loadInstalledPackages` fetches `/api/packages/<dirName>/file/scripts/behaviors.js` with the user's Bearer token and injects the response body as an inline `<script>` BEFORE building descriptors**. (A plain `<script src>` can't carry an `Authorization` header, so Firefox's OpaqueResponseBlocking would reject the `require_auth` 401 response, and the inline-injection path bypasses that.) The bundle's top-level side-effect calls `window.curio.registerBehavior(...)` for each behavior hook it ships. By the time `buildDescriptor` looks up `getBehavior('my-node')`, the key is registered.

   The bundle reads an upstream output with `window.curio.fetchData`, the function the canvas reads outputs with, which reads on the open dataflow's route. It reads its backend URL at runtime from `window.curio.backendUrl`, never from a build-time `process.env.BACKEND_URL`. Curio exposes the first in [`src/registry/index.ts`](../utk_curio/frontend/urban-workflows/src/registry/index.ts) and the second in [`src/registry/pageGlobals.ts`](../utk_curio/frontend/urban-workflows/src/registry/pageGlobals.ts).
4. **The behavior bundle externalises React, ReactDOM, ReactFlow, and `registerBehavior`** so it shares Curio's instances at runtime. Curio exposes them as `window.React`, `window.ReactDOM`, `window.ReactFlow`, `window.curio.registerBehavior` ([`src/registry/index.ts`](../utk_curio/frontend/urban-workflows/src/registry/index.ts)). Without this, distinct React copies would break rules-of-hooks.
5. **If the bundle fails to load** (network error, hash mismatch, parse error), the package's templates fall back to `usePackageNodeBehavior` (a generic code-editor). The palette still renders; the user just gets the default UI instead of the package's custom UI.

This means *adding a new package to a running Curio instance does not require rebuilding Curio*, because the package's `scripts/behaviors.js` is loaded dynamically. Authors bundle once; deployments stay decoupled.

The behaviors in `curio.builtin@1` (`code`, `vega`, `data-export`, `data-pool`, …) are an exception: they are part of Curio's own code, because they must be registered before *any* package registry exists.

## 5. Recipe: add a Flask blueprint

When your node needs server-side capabilities the sandbox can't provide, add a route. A single route can join an existing blueprint, as `/storeOutput` joins the `api` blueprint (§4.5). A feature with several routes gets its own blueprint under `utk_curio/backend/app/<feature>/`, as the Scenario Catalog does ([`scenario_catalog/routes.py`](../utk_curio/backend/app/scenario_catalog/routes.py): `scenarios_bp`, under `/api/scenarios`). Third-party APIs and long downloads are Discovery Catalog sources and jobs (§3).

1. **Create the directory + entry-point.** `utk_curio/backend/app/<feature>/__init__.py`:
   ```python
   from flask import Blueprint
   bp = Blueprint("<feature>", __name__)
   from . import routes  # noqa: E402,F401 (handlers register on import)
   ```

2. **Author the handlers.** `utk_curio/backend/app/<feature>/routes.py`:
   ```python
   import os
   from flask import jsonify, request
   from . import bp

   @bp.get("/health")
   def health():
       return jsonify({
           "status": "healthy",
           "has_my_api_key": bool(os.environ.get("MY_API_KEY")),
       })

   @bp.post("/do-thing")
   def do_thing():
       body = request.get_json(silent=True) or {}
       # ... validate, return jsonify({...}) or jsonify({"error": "..."}), 400
   ```
   Surface API-key presence in `/health` (§3.2). Validate `body` against `request.get_json(silent=True) or {}` and return `{ error, hint }` with appropriate status codes (§3.7). Keep route handlers thin, pushing real work into a sibling `services/` package so handlers stay testable.

3. **Lazy-import heavy deps** inside the handler that needs them so a broken install doesn't crash the whole backend on startup (§3.8):
   ```python
   @bp.post("/run-inference")
   def run_inference():
       try:
           from .services.inference import run  # heavy lazy import
       except ImportError as e:
           return jsonify({"error": f"<feature> dependency unavailable: {e}",
                           "hint": "Reinstall Curio"}), 503
       # ...
   ```

4. **Register the blueprint** next to the others in [`utk_curio/backend/app/__init__.py`](../utk_curio/backend/app/__init__.py):
   ```python
   from utk_curio.backend.app.<feature> import bp as <feature>_bp
   app.register_blueprint(<feature>_bp, url_prefix="/api/<feature>")
   ```

5. **Declare any Python deps your blueprint needs in the *package's* `manifest.dependencies.python`** (see §3.8). The catalog install pip-installs them automatically. Only put a library in Curio's core `pyproject.toml` if *every* install needs it.

6. **Verify the blueprint is mounted** by booting the app and checking the URL map:
   ```bash
   python -c "
   from utk_curio.backend.app import create_app
   app = create_app()
   for r in sorted(str(r) for r in app.url_map.iter_rules() if '/api/<feature>/' in str(r)):
       print(r)
   "
   ```
   Every route handler you wrote should show up.

## 6. Recipe: ship a node package

The smallest possible package adds one template plus its behavior hook. Use this when you have a new node kind to introduce.

1. **Create the package directory.** `packages/<publisher>.<name>@<major>/`. Pick a `major` integer; bump it on breaking changes to existing templates (behavior keys, port types). Additive changes (new templates, new fields) don't need a bump.

2. **Author the manifest.** `packages/<publisher>.<name>@<major>/manifest.json`. The schema is at [`docs/schemas/node-package.v4.json`](schemas/node-package.v4.json). Minimum viable:
   ```json
   {
     "$schema": "https://raw.githubusercontent.com/urban-toolkit/curio/main/docs/schemas/node-package.v4.json",
     "id": "<publisher>.<name>",
     "name": "Human-readable Package Name",
     "publisher": "Your Org",
     "version": "1.0.0",
     "compatibility": { "curioRuntime": ">=0.5.0", "major": 1 },
     "createdAt": "2026-05-26T00:00:00Z",
     "license": "MIT",
     "dependencies": { "js": {}, "packages": {}, "python": {} },
     "templates": [
       {
         "id": "my-node",
         "label": "My Node",
         "description": "What this node does; shown in the palette tooltip.",
         "category": "computation",
         "editor": "none",
         "behavior": "my-node",
         "iconRef": "fa-solid:cube",
         "inputPorts":  [{ "cardinality": "1", "types": ["GEODATAFRAME"] }],
         "outputPorts": [{ "cardinality": "1", "types": ["GEODATAFRAME"] }],
         "hasCode": false, "hasGrammar": false, "hasWidgets": false
       }
     ]
   }
   ```

3. **Write the behavior hook inside the package directory.** Put it under `packages/<publisher>.<name>@<major>/sources/myNodeBehavior.tsx`. The hook must satisfy `NodeBehaviorHook` from `registry/types`:
   ```tsx
   import { NodeBehaviorHook } from '../../../utk_curio/frontend/urban-workflows/src/registry/types';
   export const useMyNodeBehavior: NodeBehaviorHook = (data, nodeState) => {
     // Read `data.input` from upstream. To push rows downstream, keep them with
     //   `window.curio.storeOutput(data.nodeId, { data, dataType })` and hand the
     //   reference it answers to `data.outputCallback`.
     // Return `{ contentComponent: <YourUI /> }` to render a body, or omit for
     //   icon-only nodes (also set `containerStyle.noContent: true` in the
     //   manifest; see §4.4 for My Node's hook).
     return { /* contentComponent: ..., dynamicHandles?, handlesOverride? */ };
   };
   ```
   The import path back to Curio's `registry/types` resolves at build time only. Types are erased at runtime, so the runtime bundle stays decoupled from Curio's internal source tree.

4. **Add a registration entry-point** at `packages/<publisher>.<name>@<major>/sources/index.tsx`:
   ```tsx
   import { useMyNodeBehavior } from './myNodeBehavior';

   type CurioGlobal = { registerBehavior: (key: string, hook: any) => void };
   function registerAll(curio: CurioGlobal) {
     curio.registerBehavior('my-node', useMyNodeBehavior);
   }
   if (typeof window !== 'undefined') {
     const w = window as any;
     if (w.curio?.registerBehavior) registerAll(w.curio);
     else (w.__curioPendingPackages__ ??= []).push(registerAll);
   }
   ```
   This file is what gets compiled into the package's runtime bundle. Its side-effect is calling `window.curio.registerBehavior(...)` for each behavior the package ships. The pending-callbacks fallback handles the race where the bundle loads before Curio's main bundle finishes initialising the global registry.

5. **Declare the bundle in the manifest** so Curio knows to load it. Add at the top-level (not per-template):
   ```json
   {
     "id": "<publisher>.<name>",
     "behaviorScript": "scripts/behaviors.js",
     ...
   }
   ```
   `behaviorScript` is a path relative to the package directory. The archive validator only accepts a small set of top-level dirs (see [`archive.py::_ALLOWED_TOP_DIRS`](../utk_curio/backend/app/packages/repositories/archive.py): `sources`, `starters`, `grammars`, `widgets`, `icons`, `scripts`, `backend`, and `models` in a model package); the bundle goes under `scripts/` so it survives the catalog round-trip. Curio's package registry bootstrap fetches the file with the user's Bearer token and injects the response body as an inline `<script>` BEFORE building descriptors, so the behavior keys are registered by the time `getBehavior('my-node')` looks them up.

6. **Build the bundle.** `npm run build:packages` compiles `sources/index.tsx` into the file `behaviorScript` names, `<package-dir>/scripts/behaviors.js`, as UMD output, externalizing React / ReactDOM / ReactFlow so the bundle shares Curio's instances at runtime (essential for rules-of-hooks). Its config, [`webpack.packages.config.js`](../utk_curio/frontend/urban-workflows/webpack.packages.config.js), bundles every package under `packages/` whose manifest declares `behaviorScript` and that holds `sources/index.tsx`. That target takes a couple of seconds and is all you need for a package-only change; `npm run build` chains it after the much slower full app build.

   Rebuilding the bundle is only half of it: the frontend loads `behaviorScript` from your **installed** copy in the user store, so after every rebuild reload the page: opening a dataflow replaces the installed copy with the rebuilt one, unless you edited the installed copy yourself. See [`docs/AUTHORING-NODES.md`](AUTHORING-NODES.md) for the whole loop.

   **Packages built outside this repo** ship their own pre-built `scripts/behaviors.js`, with no `sources/index.tsx`, since Curio loads any `behaviorScript` it finds in an installed package regardless of who built it. There is no separate toolchain for that case: the practical route is to author inside a Curio checkout (where `registry/types` resolves and this build config exists), then distribute the resulting `.curio.zip`.

7. **Pick an icon**, one for each node of your package, since a node people rename is told by its icon and the line under its name. A template's `iconRef` names any icon of Font Awesome's free solid or brands set, by the name [fontawesome.com](https://fontawesome.com/icons) gives it: `"iconRef": "fa-solid:tree"` or `"iconRef": "fa-brands:github"`. Curio loads it when it builds the palette; nothing in Curio needs editing. A name Font Awesome does not have shows a cube, with a one-time console warning.

8. **Regenerate `integrity.json`**, the sha256 of every shipped file, keyed by
   its POSIX path *relative to the package root* (so `sources/foo.py` and
   `scripts/behaviors.js` are included, not just the top-level files). The
   installer writes it for you on install / import; a package you edit in place
   needs it refreshed:
   ```bash
   python scripts/regen_integrity.py packages/<publisher>.<name>@<major>
   ```
   That calls the same `refresh_package_integrity` the installer uses, so the
   result is byte-identical to a fresh install's. It also re-validates the
   manifest and tells you if it broke.

   Nothing in Curio currently *verifies* these hashes at load time, so a stale
   `integrity.json` will not stop your package from working, but keep it
   current anyway so an archive you hand to someone else carries an honest inventory of
   its own contents. (Note that hashes are line-ending sensitive: re-hashing on
   Windows a package committed from a Unix machine reports every file as
   changed. Expected, and harmless.)

9. **Write `README.md`** in the package directory. The catalog UI shows it inline when users browse for packages to install. Cover Python deps the catalog install will auto-fetch from `manifest.dependencies.python` (size, GPU recommendation, etc.), any env vars or API Settings keys the node needs at runtime (§3.2), costs (paid APIs), and limitations.

10. **Validate end-to-end** by booting Curio and checking that:
   - The package shows up in `/catalog` for installation.
   - After install, your node appears in the palette under its declared `category`.
   - Dragging it to the canvas mounts your behavior hook (open dev tools → check for warnings).

## 7. Checklist for a new node package

`python scripts/new_package.py <id> [--with-ui]` produces the first group for
you. See [`docs/AUTHORING-NODES.md`](AUTHORING-NODES.md) for the walkthrough.

**Every package**

- [ ] `packages/<id>@<major>/manifest.json`: templates with behavior keys, port shapes, palette ordering, and an `iconRef` naming any Font Awesome solid or brands icon (§6 step 7).
- [ ] `packages/<id>@<major>/README.md`: shown in the catalog. Cover setup, env vars, costs.
- [ ] `packages/<id>@<major>/integrity.json`: regenerate after every edit with `python scripts/regen_integrity.py packages/<id>@<major>` (§6 step 8).
- [ ] `packages/SHIPPED.md`: once the package is added to git, run `python scripts/shipped_packages.py`, which lists the packages git holds.
- [ ] *(If a dataflow that uses it belongs under a tag or a data type its code does not show)* `dataflowCategories` in the manifest (§1).
- [ ] *(If a template draws a view)* `view` in the template (§1), the behavior's `picture` and `select` registered beside its hook (§4.4), and a views skill (§9).
- [ ] *(If agents have to ask its method something, or to change something with it)* `tools` in the manifest, and their page, `tools.md` (§10).

**Behavior hooks in the package** (the normal case: no Curio rebuild needed)

- [ ] Hook at `packages/<id>@<major>/sources/<name>Behavior.tsx` (§6 step 3).
- [ ] Registration entry point at `packages/<id>@<major>/sources/index.tsx`, calling `window.curio.registerBehavior(...)` (§6 step 4).
- [ ] `"behaviorScript": "scripts/behaviors.js"` at the top level of the manifest (§6 step 5).
- [ ] `npm run build:packages`, which writes the bundle `behaviorScript` names (§6 step 6).

**Behavior hooks built into Curio** (core contributors only; for behaviors
every install must have before any package registry exists)

- [ ] Hook under `utk_curio/frontend/urban-workflows/src/adapters/node/`.
- [ ] Export it from [`adapters/node/index.ts`](../utk_curio/frontend/urban-workflows/src/adapters/node/index.ts).
- [ ] Register the key in [`registry/builtinBehaviors.ts`](../utk_curio/frontend/urban-workflows/src/registry/builtinBehaviors.ts).

**If it needs a backend or new dependencies**

- [ ] *(If backend)* New Flask blueprint under `utk_curio/backend/app/<feature>/`.
- [ ] *(If backend)* Register the blueprint in [`utk_curio/backend/app/__init__.py`](../utk_curio/backend/app/__init__.py).
- [ ] *(If new Python deps)* Add them to the package's `manifest.dependencies.python` (catalog install pip-installs them automatically; see §3.8); lazy-import in the route layer so a broken install returns 503 instead of crashing startup.
- [ ] User-facing docs example in `docs/examples/<NN>-<name>.md`, linked from [`docs/README.md`](README.md).

Skip any group that doesn't apply. A Python code-node needs only the first
group, because it reuses the built-in `code` behavior and ships no JavaScript at all.
The two behavior-hook groups are alternatives, not steps: pick the in-package
one unless you are adding a behavior to Curio itself.

## 8. Agent-authored packages

Everything above describes hand-authoring. Packages can also be **authored by
agents**: the **Node Builder** (`agent.curio.node-builder`) writes them in its package-writing mode
(`package.build`, `package.extend`, `node.kind.author`), which its own chat, the Researcher
and the Dataflow Builder ask for. The mode turns a described need into one reviewed draft
through the `package.draft.apply` contract, and an **isolated build service**
does what `npm run build:packages` does for first-party packages - without ever touching this
repo's build list:

1. The typed draft (manifest, sources, behavior entries, dependencies, requested nodes) is
   validated under the same rules as §6 - installer path safety, `node-package.v4`, the works.
   `scripts/` is builder-owned: agents ship behavior **source**; the service compiles it.
   Every template the draft adds needs the draft's `justification` (the closest existing
   templates and why each is inadequate) and a label no template of the dataflow has, and
   when its nodes hold code, a `source` that names the file they open with, whose code reads
   only sources Curio can ground. A draft that misses one of these is refused before it is
   built, with what to change.
2. JS dependencies resolve against the operator's approved registry only (pinned versions,
   SRI-verified, SBOM'd); the deployment-pinned compiler (`CURIO_BUILD_ESBUILD`) bundles them
   offline and externalizes React/ReactDOM/ReactFlow to the §5 host globals - the same
   externals contract as the webpack config, enforced rather than configured.
3. The bundle renders in a sandboxed preview (`CURIO_BUILD_PREVIEW_RUNNER`) across five contract
   states - empty, loading, success, malformed-input, error - and a failed preview blocks Apply.
   **Curio ships a reference runner** (Playwright driving headless Chromium, real
   measured dimensions and real screenshots, the host React globals injected exactly as the
   live runtime provides them): generate its pinned wrapper with
   `python -m utk_curio.tools.install_preview_runner` and export the printed
   `CURIO_BUILD_PREVIEW_RUNNER=…` line (prerequisites are named loudly at generation:
   `python -m playwright install chromium` and the frontend's `node_modules`).
   `CURIO_BUILD_PREVIEW_POLICY=skip` remains the fallback it was meant to be -
   for deployments that genuinely cannot run a browser, the draft reaches review unpreviewed
   with the skip recorded in its provenance and stated verbatim on the review card. Drop the
   stale skip once a runner is configured. Every package worker (the compiler, the preview,
   a backend probe or call) is bounded in CPU time, wall time, file size and open files, and
   on Windows in process count. On Linux all but the preview are also bounded in address
   space.
4. The user reviews the justification, the diff, dependencies, and preview; Apply promotes
   the **exact reviewed artifact digest** through the normal installer (backup held,
   journaled, rollback honest). An extension's prior copy keeps its libraries until the
   build's nodes are made; then those only it asked for are taken back, as an Update
   takes back the old version's.

**Looks are prompt-driven, never repo fixtures**: the package-writing mode's prompt
carries one generic authoring contract (register exactly the manifest's behavior keys; hook
`(data, nodeState) => { contentComponent }`; React elements only - never raw HTML; per-instance
color via `data.appearance.backgroundColor` with derived ink; self-contained, no network). The
scenario - e.g. the Researcher's post-it notes - lives in the CALLING agent's instruction as
requirements, and two runs may legitimately generate different code for the same look.

**Generated backend code runs in the package backend sandbox**: a package may declare `backend: { entry: "backend/<file>.py", handlers:
[{ name, timeoutClass }] }` plus the `server-code` permission (`server-network` too when its
code reaches the network - both are shown to the user at review), and link a template's Run
to a handler via `backendHandler`. The entry exposes `def handle(payload)` (or a `HANDLERS`
dict); a node run delivers `{"content": <editor text>, "input": <upstream JSON or null>}`
through `POST /api/packages/<dir>/backend/<handler>` - the ONLY caller surface. The code
never runs inside Curio's host process: each invocation spawns a short-lived worker with a
scrubbed from-scratch env (no secrets exist to steal), rlimits, wall-clock kill, and capped
I/O, speaking the versioned `curio.pkgbackend.v1` envelope; a capped persistent directory
rides `CURIO_PKG_DATA_DIR`. At build time a policy scan blocks the escape-hatch families
(subprocess/ctypes/dynamic code/resident frameworks; undeclared network) and a **probing
phase** loads every declared handler in a real sandbox worker - a failed probe blocks Apply
exactly as a failed preview. Every install pins the entry's digest; invocation
verify-on-read refuses drift with reinstall guidance. Every invocation appends an audit row
(sizes and outcomes, never payloads) under `package-backend-ledger/`, archived by the
operator pruning it; nothing expires it automatically.
A hosted Curio, where node code runs isolated, each account's as a system account of its own, refuses packages with a
backend part: at install, at Apply, in an agent's draft, at a handler's call and at a publish
to the shared catalog.
Operator seams: `CURIO_BACKEND_SANDBOX_PYTHON` pins the worker interpreter, and
`CURIO_BACKEND_OVERLAY_MAX_MB` (default 512) caps the per-package dependency overlay.
**Handler dependencies are isolated**: a backend-bearing package's declared python
deps install at Apply into `.curio/users/<key>/package-backend-overlays/<pkg>/` via
`pip --target` - the shared interpreter is touched only when the manifest also carries
warm-sandbox python templates, so a handler's dependencies cannot disturb the shared
interpreter, and the restart notice fires only for the shared-interpreter portion. Workers
receive the overlay on `PYTHONPATH` automatically; a post-Apply probe with the real overlay
gates activation (rollback on failure). Handlers therefore import declared dependencies
LAZILY inside `handle()` - they do not exist at build time, and the probe's refusal names
exactly that fix when an author forgets. Uninstall sweeps the overlay, data dir, and entry
pin; the invocation ledger survives for retention. An install over a copy, an Update or an
Apply among them, takes back the replaced copy's overlay, so the new version's handlers
import only from the overlay its own install builds, and from none when it declares no
library.

**Activation lifecycle**: invocations and
promotes serialize on one per-target lock, so an Apply and a node Run never interleave
observably; an install whose pip step *actually changed* shared Python libraries says
"Restart Curio to pick up <libs>" on its success surfaces (running nodes keep the previously
loaded versions until then - nothing is inferred, pip's own report is the truth); and a
handler whose sandbox workers fail three times in a row at the infrastructure level is
quarantined for 120s with an honest 503 (handler-level errors never count; a reinstall clears
it immediately). **Resident services, background jobs, and secret mediation remain out of
scope** - and a draft
needing them is refused with a finding naming exactly that.

## 9. Writing a skill

A skill tells Curio's agents how to do a specific task: instructions, procedural knowledge and reference facts, written for an agent. Curio's skills are in [`skills/`](../skills/), one folder each, in the open [Agent Skills format](https://agentskills.io/specification), and a package's in its own `skills/` (below).

**The folder.** A skill is `skills/<name>/SKILL.md`, in a folder named as the skill: YAML frontmatter between two `---` lines, then the body, the Markdown an agent reads. Files a skill keeps beside its `SKILL.md`, such as `references/REFERENCE.md`, sit one level below its folder, as the format asks; a run reads the body of `SKILL.md`, and a chat reads one of those files with skill.read when the body names it. The skill's evaluations, in its `evals/` folder, are never among them ([Evaluating a skill](#evaluating-a-skill)).

**Its pictures.** A file of the folder named `.png`, `.jpg` or `.jpeg` is one of the skill's pictures when it is a whole PNG or JPEG file of at most 1,600 pixels on a side and 1 MiB; an SVG is none. An agent whose model takes pictures sees one when it reads it with skill.read, and the skill's details show each. Name a picture in the body as a Markdown image, by its path in the folder, with its caption as the image's words: `![Five kinds of tree pit, a drawing of each](assets/pits.png)`. The caption is also its alt text in the details; a picture the body does not lead to has its path for a caption. Say in the body, in words, what the picture shows: a model that takes no pictures is told that none was sent, and reads those words alone.

**The frontmatter** holds the format's fields and no other:

```yaml
---
name: widgets
description: >-
  Use this skill when a node declares, places or changes a widget, such as a threshold, a year or
  a dataset the user sets without editing code, or when several nodes share one value.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: code data-export data-summary edit-features vega autk-grammar
---
```

- `name`: the folder's name, 1 to 64 lowercase letters, digits and hyphens, with no hyphen first or last and none twice in a row.
- `description`: when to use the skill, in 1 to 1,024 characters. Start it with "Use this skill when", name the task in the words a user types for it, not in the words of the skill's own mechanics, including requests that never name the skill's subject ("even if they never say catalog"), and say what the skill gives beyond the tools that could answer alone. Where a near task belongs to another skill, say so. In the format, the description is what an agent reads of a skill before it loads it, so it says when to use the skill, not only what the skill is ([optimizing descriptions](https://agentskills.io/skill-creation/optimizing-descriptions)).
- `license`, `compatibility` (at most 500 characters) and `metadata`, strings by string keys, which holds Curio's facts about the skill: Curio's skills give `MIT`, the compatibility above, and `author` and `version`, the version quoted so YAML reads it as a string. Three more keys say what the skill serves, each a list of names with a space between each: `curio-behaviors`, the node behaviors (a template's `behavior`, such as `code`, `vega`, `autk-grammar` or `edit-features`) whose nodes a run writing one is handed the skill for; `curio-features`, the features of a dataflow (`scenario-boxes`, `interaction-edges`, `pinned-tiles`) a run reading one with them, or writing a node that takes part in one, is handed it for; and `curio-refusals`, the kinds a Solve check records when it refuses an attempt, whose next attempt is handed the skill. A package's skill can name a fourth, `curio-templates` (below). `curio-categories` names the categories of the agents the skill is for, as an agent's manifest names its `category`: a run of an agent of another category is never handed it, though its chat lists it when the agent holds it, and a skill without it is for every agent. `curio-asks` names the words of a person's chat message that hand the skill to that turn, the way `/<name>` does: words or phrases, a comma between each, as `scenarios` gives `curio-asks: scenario, scenarios, what if, what-if`. Each counts whole and in any case, never inside a longer word, and only in a message a person typed, never in a task one agent hands another; the rest of the conversation keeps the skill. Each word a chat matches adds the skill's body to that turn and every later one, so name only words that mean the skill's task. A package's skill and a user's skill may name `curio-asks` too. The format's `allowed-tools` is allowed too, and Curio's skills leave it out.
- A value that holds `: ` or ` #` goes in a folded block (`>-`), as the description above does, or in quotes: YAML reads those as a field's end and a comment.

**The body** starts on the line after the closing `---`. It may hold Curio's markers wherever it states a fact the code owns, as the pages of the base entry do ([its README](../agents/agent.curio.builtin@1/README.md#editing-a-page)), and the backend fills them when it starts. A page or a prompt places a skill as `{{skill:<name>}}`, its body rendered without its frontmatter; the preamble places the core skills, `nodes`, `node-control` and `compatibility`, so every agent reads them. Keep `SKILL.md` under 500 lines.

**Who reads it.** An agent reads a skill its manifest names in `skills` ([SKILL-CATALOG § Using a skill](SKILL-CATALOG.md#3-using-a-skill)): its chat lists the skill and loads it when a task matches the description, and its modes are handed it when what they work on is what the skill serves. Add a new skill to the `skills` of each agent in `agents/` that should read it; an agent of a user's that names no skills reads every skill Curio ships. A skill that holds a procedure a prompt follows, such as `reuse-first`, serves no behavior or feature: the prompt's runs are handed it by name, a mode's in its capability's `skills` and a chat's in its instruction's (`prompts.instruction.skills`), and the prompt keeps its role and its rules, not the procedure's text.

**A user's skills.** A user's skill is kept in their account, not in `skills/`: **Import skill**, on the Skill Catalog page ([SKILL-CATALOG §5](SKILL-CATALOG.md#5-importing-publishing-and-sharing)), reads it leniently and keeps it in the format, and an agent of theirs holds it when the agent's manifest names it in `skills`, as the agents in `agents/` name Curio's. The worked example of [Add skills and agents](AGENT-CATALOG.md#add-skills-and-agents) is such a skill and an agent that names it: [`docs/examples/skills/street-trees/`](examples/skills/street-trees/SKILL.md) and [`docs/examples/agents/agent.you.tree-counter@1/`](examples/agents/agent.you.tree-counter@1/manifest.json). `test_skill_and_agent_example.py` imports both as a user does and loads the skill in a chat, and `test_user_skills_e2e.py` imports the same skill through the Skill Catalog page.

**A package's skills.** A package keeps its skills in its own `skills/`, as `packages/<packageId>@<major>/skills/<name>/SKILL.md`, in the same format and held to the same rules: an install, an import or a publish of a package whose skill breaks one is refused, and the message names the file. A package's skill is read as written, so it holds no marker: nothing fills one. Every agent on a dataflow that uses the package holds the package's skills, whatever the agent's manifest names: its chat lists them after the agent's own, and a run is handed the ones that serve what it works on, as Curio's are. A package's templates often share their behaviors with Curio's nodes (Rasterization's Raster Calculator is `code` and the Vega-Lite package's charts `vega`, like Curio's Python and Vega-Lite nodes), so `curio-behaviors` would hand a package's skill to every Python node or chart. `curio-templates` names templates of the skill's own package instead, by their `id` in its manifest, and a run that writes or checks a node of one of them is handed the skill. A name means one skill: Curio's skills come first, then the account's own skills the agent holds ([SKILL-CATALOG §4](SKILL-CATALOG.md#4-your-own-skills)), then the packages' in the order of the dataflow's lockfile (`dataflow.packages`), and a skill whose name an earlier one has is left out, with a warning in the backend's log. The Skill Catalog lists a package's skills with their package, read-only ([Skills from packages](SKILL-CATALOG.md#skills-from-packages)). [Rasterization's skill](../packages/curio.rasterization@1/skills/rasterization/SKILL.md) and [the Vega-Lite package's](../packages/curio.vega-lite@1/skills/vega-lite-charts/SKILL.md) are examples.

**A views skill.** A template that declares a view ([§1](#1-anatomy-of-a-package)) ships a views skill, one whose `curio-categories` names `view`, for reading, seeing and selecting in its node's views: what the node shows and how its views and layers are named, what its output holds, which selections it takes and by which fields, what its picture shows, and its interaction edges. A template drawn by a built-in behavior has it in `skills/`, naming the behavior in `curio-behaviors`, as [`vega-lite-views`](../skills/vega-lite-views/SKILL.md) and [`autark-views`](../skills/autark-views/SKILL.md) do; any other template has it in its package's own `skills/`, naming the template in `curio-templates`. `test_template_views.py` holds every shipped package to it. A chat attached to the canvas whose view tool (`view.picture`, `view.select`, `node.output.read` or `node.output.picture`) reaches a node for the first time gets with the result the skills of the node's view it does not hold, as skill.read loads them.

**The checks.** The backend reads each skill in `skills/` strictly when it starts ([`agents/domain/skills.py`](../utk_curio/backend/app/agents/domain/skills.py)), so a skill that breaks the format's rules, or names a marker no field defines, stops the start and names its file. In the backend suite, `test_skills.py` and `test_agent_text.py` hold every skill to the format's rules, `test_skills_ref.py` runs agentskills.io's reference validator on each and on each skill a shipped package ships, `test_skill_listing.py` lists the skills each agent's runs hold and fails on a skill no agent's run reaches and on a run of a prompt that no longer holds a procedure's text and is not handed its skill, and `test_package_skills.py` holds a package's skills in runs to the rules above. To run the validator yourself, `pip install skills-ref==0.1.1`, then `agentskills validate skills/<name>`.

### Evaluating a skill

Each skill Curio ships holds its evaluations in `evals/evals.json`, as agentskills.io's guide on [evaluating skills](https://agentskills.io/skill-creation/evaluating-skills) lays them out. A skill's listing leaves that folder out, so no run is offered it and no export carries it.

- `skill_name`, and `evals`: test cases, each an `id`, a `prompt` a user would type, an `expected_output` and its `assertions`, which a grader checks each answer against.
- `trigger_queries`, for a skill a chat loads: about twenty, each a `query` and whether it `should_trigger` the skill, eight to ten of each ([optimizing descriptions](https://agentskills.io/skill-creation/optimizing-descriptions)). A skill the preamble holds, or one an instruction hands to every chat, has none.
- Curio's fields, at the top level or on a test case: `agent`, whose chat runs it; `dataflow`, the dataflow its project starts as (a shipped example, or a file under the skill's `evals/`); `target`, the canvas (the default, and where trigger queries run) or `{"kind": "node", "node": "<id>"}`.
- `models`, at the top level or on a test case: the Model Catalog's model packages its evaluation account holds, such as `["model.curio.ddrnet23-slim@1"]`; each run adds them to its account first, as the Model Catalog's Add does, so `models.search` lists them and node code may load them.
- `projects`, at the top level or on a test case: the other dataflows its evaluation account holds, each a path as `dataflow`'s is, such as `["docs/examples/06-back-bay-road-sunlight.json"]`; each run saves them in its account first, under their own names, so `scenarios.search` finds their scenarios.
- `checks`, on a test case: assertions its run's own record decides, with no model ([`checks.py`](../utk_curio/backend/app/agents/evaluation/checks.py)).
  - Each check names its assertion by its place, from 1, and one kind:
    - `tool`, a call that landed, on a `node`, with `args`. Its `tool` can list several tools, a call of any of which counts, such as `["dataflow.try", "dashboard.try"]` where either one tries the widget;
    - `delegate`;
    - `node-added`;
    - `edge-added`;
    - `code` and `spec`, what a written node holds;
    - `tile`, a `node`'s tile placed on the dashboard over no other tile, with every other tile left pinned, where it was and at its size;
    - `offered`, what the run asked the user to approve: an install that waits for their review, or a row of its candidates card. `args` are dotted paths into it and the value at each, such as `{"datasetId": "data.cityofchicago.neighborhoods"}`, and `pattern` matches the code a new node type of a package draft opens with: the file its template's `source` names, and nothing else of the draft. With a `tool`, such as `package.install`, it reads the installs that tool asked for alone;
    - `unchanged`;
    - `reply`.
  - `"absent": true` turns any of them into "the run did not". For example, `{"assertion": 2, "kind": "tool", "tool": "node.create", "absent": true}` decides "The answer creates no node".
  - Check only an assertion that is exactly what its check reads. A judgment, such as "explains why", stays with the grader.

`agent_eval.py skills` runs them against an OpenAI-compatible endpoint you name in three variables, from a Python environment with Curio's requirements (`pip install -r requirements.txt`). It needs no running Curio: each worker is a backend of its own, and no node runs. Each run, and each try of it, starts in a new account, which holds no model, package or dataflow another run's case added. Each run's message gets the context a browser's chat gets beside it, as the agent's reads say: the node its agent is attached to, or the dataflow's graph. Its agents' web.search asks `CURIO_SEARCH_URL`, as a Curio started with `--agent-search-url` does, or DuckDuckGo's Instant Answer API when it is unset, and each run's `run.json` names that search by its host (`search`), after the words `CURIO_EVAL_SEARCH` gives it.

The data portals of the Discovery Catalog answer a run from a recorded copy, the one CI's tests read (`utk_curio/backend/tests/test_discovery/fixtures`, through [`skill_eval_portals.py`](../utk_curio/tools/skill_eval_portals.py)), so every model finds the same data and no portal is asked:

- A search finds what the copy holds of that portal when its words hold the recorded search's: `Chicago crimes since 2001` finds what `crimes` found.
- A link to a portal, on a candidates card or in a node's code, is checked in the copy too.
- Any other request to a portal gets no answer, as from one that is down, and the agent reads that.
- The aerial photos and the other services Curio's sources declare need no request to be found.

Only web.fetch and web.search ask the web, a portal's page among it. Write a question about a portal's data against what the copy holds, or add its search to the `PLAN` of `scripts/record_discovery_fixtures.py` and record it.

```bash
CURIO_EVAL_BASE_URL='<base URL>' CURIO_EVAL_API_KEY='<key>' CURIO_EVAL_MODEL='<model>' \
  python utk_curio/tools/agent_eval.py skills --pilot --out ../skill-evals
```

- Each trigger query runs three times (`--runs`). Its trigger rate is the share of its runs that loaded the skill with skill.read, and it passes above one half when it should trigger, below it when it should not. A trigger run stops once its chat loads the skill, or once it delegates its work, before loading it, to a run Curio hands the skill, such as a node's content writer: that run did not load it, and `triggers.json` counts it as handed off. Any other delegation runs on. `--full-trigger-runs` lets every run finish. Reading the file refuses a trigger query that hands the chat the skill as a person's message does, through `/<name>` before its first other word or a word the skill's `curio-asks` names, and names what hands it. A test case's prompt may hold such a word: its runs with the skill then hold the skill without `--hand`.
- A run whose own model call its server failed (a 5xx, 408 or 429 it answered, or a connection lost, refused or timed out, a reply it ended before the model finished among them) runs again, up to twice, after 15 and 45 seconds; its `run.json` counts the attempts. A run that Curio's own error failed, a request the HTTP library would not send as Curio built it among them, or whose model's server stopped sending, is not run again. A run that still fails is an error, which no rate counts.
- Each test case runs three times with the skill, as Curio ships it, and three times without it: the same agent, with the skill taken out of the skills its run lists, of what it is handed and of its preamble. The same model grades each answer, with the words of [`skill-evals.md`](../agents/agent.curio.builtin@1/skill-evals.md). A grade its server cut off at its own limit is asked for again, and one that never comes whole is an error that says so, and whether the grader was still thinking. A grade its server failed, as a run's call fails above, is asked for again after the same waits, 3 tries in all; one that Curio's own error failed, or whose server stopped sending, is an error at once. Each `grading.json` records the grader's input and output tokens. `--hand` hands the skill over as `/<name>` in the runs with it.
- `--pilot` runs one skill (the first, or the one it names) and says how long the whole run would take. `--skills a,b` picks skills, `--only trigger`, `--only task` or `--only grade` one kind of run, `--jobs` the workers that run at once (4), and `--resume <folder>` goes on with an interrupted run.
- Under `--out`, a run writes one folder: for each skill, `triggers.json`, `benchmark.json` and a folder per run with its reply, what it changed in its dataflow and the installs it asked for, a package draft's with the files it holds, the rows of its candidates card when it has one (`candidates.json`, which the checks read and its grader is shown under the reply), the tools it called as the grader reads them (`calls.json`: each call's tool and status, and the arguments of each call whose change landed; each task it delegated is a call of `delegate` in its place, with the capability it asked for, the agent that took it, its status and the inputs it wrote for that agent), its transcript, each reply of an agent it handed work to (`delegates.json`, for people alone), `timing.json` and `grading.json`; then `summary.md`. A run's `run.json` lists each of its model calls (`modelCalls`): its output tokens, the limit it was asked with when it carried one, whether the model's thinking came apart from its reply, whether its server cut it, and whether the server refused the room for thinking. The endpoint's key and base URL come from the variables alone: nothing written holds them or its host, and the tool reads every file again at the end and fails if one does. The words of a failed model call, and each line of `logs/`, name no other host either: `«redacted:host»` stands in its place.
- `--scope <file>` runs each skill a scope names as its measure says: its trigger queries, its test cases, how many runs and which conditions.
- **The benchmark** ([`benchmark.py`](../utk_curio/backend/app/agents/evaluation/benchmark.py)) scores each run into its folder's `benchmark.json`.
  - **Its set:** every skill's `evals/evals.json` and the grader's words, versioned by their hash. Numbers compare only within one version.
  - **Its metrics,** per skill and over every case:
    - success with the skill and without, the lift, and the share of runs that passed every assertion;
    - reach, the share of runs with the skill whose model it reached: loaded, handed, in the preamble, or handed with a view tool's result;
    - trigger recall and false triggers;
    - errors, cut and refused calls, and native turns;
    - cost.
  - **Each rate** carries a 95% interval, bootstrapped over cases and runs. A checked assertion's result comes from its checks; every other one comes from the grader.
  - **The commands:**
    - `agent_eval.py benchmark score <folder>` scores a run again.
    - `benchmark compare <a> <b>` pairs two runs of one version, one model and one grader case by case, and says per skill whether `b` is better, worse or not shown different.
    - `benchmark run` runs every skill whole.
  - **One grader for every model:** `CURIO_EVAL_GRADER_MODEL` names it, on the same endpoint. Without it, each model grades its own answers.
    - On GitHub, the repository variable `CURIO_EVAL_GRADER` names one grader, or a JSON list of them with the best first.
    - Each model is graded by the first that is not itself, so the best grader's own answers go to the next one.
  - **The grader truth:** a skill's `evals/truth.json` holds prepared answers of its test cases, each with the example or the test it was built from. A golden answer meets every assertion of its case, and a mutant fails exactly the ones its `fails` names.
    - One that offers a candidates card holds its rows in `candidates`. `test_skill_eval_goldens.py` makes the calls of the golden answers that find data, ask for a package or read what Curio ships, and each run must record its golden answer. When one does not, the test's failure prints what the run recorded.
    - `--only grade` grades each of them with the model measured, with no run of the agent. That model's grades are what is measured, so `CURIO_EVAL_GRADER_MODEL` does not apply.
    - `benchmark.json`'s `as_grader` counts how often the model's grades agree with the truth, with its false passes and false fails, apart for the assertions checks decide, where no grader's verdict reaches a score.
    - A model whose grades agree on at least 90% of the other assertions can be the one grader.
- **The visual set.** A skill about what a chart, a map or a result shows can also hold `evals/visual.json`: test cases whose dataflow has run, and is open in a Chrome tab signed in as the run's account, when their question is asked. Their agent reads its results, sees its views, selects in them and checks a network. The set is read, versioned, scored and compared apart from `evals/evals.json`, and its version also takes each dataflow it names and its grader's page.
  - **The file** has the fields above but `trigger_queries` and `projects`, and refuses any other. Each test case has a `dataflow` whose every node runs on the server, and can hold:
    - `selected`: what the person selected before asking, a list in the shape a tab tells it: each a `node`, its `view` when the node has several, the `field`, how many `rows` or `tiles`, and their `keys`;
    - `network`: `{"node": "<a map's id>", "layer": "<name>", "tolerance": <metres>}`, its `layer` optional: the map whose lines are checked again after the run, at a tolerance `network.check` takes, from 0.5 to 10.
  - **Who answers:** an agent whose manifest delegates to none and holds only tools that read, look, select, try or mend, or a shipped package's (`_looks` in [`skill_evals.py`](../utk_curio/backend/app/agents/evaluation/skill_evals.py)), so no model writes code that runs. The View Analyst, the Evaluator and the Network Fixer do.
  - **Its checks** are those above, a `tool` check's `args` reading the arguments of every call, a read's among them, and three more:
    - `selection`: a `view` of `node` holds exactly `values`, in any order, in `field` when named; `"values": []` is no agent's selection there;
    - `picture`: the model was sent a picture of `node`, of its `view` or its `row` when named. Its `node` can list several nodes, any of which counts, such as a Simple View and the node that feeds it, whose rows are the same;
    - `network`: what the new check of the case's `network` finds, either `left`, a `kind` and a `line` for each problem left, or `lines`, the ids of the lines the map draws.

    A check's `node` is one of the case's dataflow. A `view` names a view of a node of several, by its id; a node's only view is named by its `node` alone.
  - **Its grader** reads how to judge in [`visual-evals.md`](../agents/agent.curio.builtin@1/visual-evals.md): it is shown neither the results nor the pictures, so it holds what a reply says of them against the case's `expected_output`, which states what is true.
  - **To run it,** add `--set visual` to the command above. It needs the built page (`npm ci` and `npm run build` in `utk_curio/frontend/urban-workflows`) and Google Chrome with WebGPU; `python utk_curio/tools/skill_eval_tab.py` says whether that Chrome draws on a GPU. A dataflow with a JavaScript node, or an Autark node that loads data, also needs Node.js and the sandbox's packages (`npm ci` in the repository's root). Each worker has a sandbox and a browser of its own beside it.
  - **A fault of the test,** such as a node that failed, a view that did not draw, a tab that sent no picture or stopped answering, a photo the server did not find or draw, a tool that raised, or a network that could not be checked again, is no wrong answer. The run is tried once more in a new browser, then ends as an error whose `run.json` says why (`fault`), which no rate counts.
  - **What a run keeps besides,** in its `outputs/`, which its grader is not shown: `pictures/`, each picture the model was sent; `all-calls.json`, each call with its arguments; and `state.json`, the agents' selections, the chat's pictures and the network's new check.
  - **A model that takes no pictures:** each worker asks its model whether it does before the first question (`takesPictures` in `run.json`), up to three times while it misreads the picture it is shown. The scores of one that does not leave out the test cases with a `picture` check.
- **Whole builds.** `agent_eval.py run` measures the agents on a whole dataflow in place of one skill. The Dataflow Builder gets a request of [`docs/examples/prompts/`](examples/prompts/README.md), as a person would type it, on a running Curio; the dataflow it built then runs again and opens in Chrome, and the report says whether it works. [Evaluation](ARCHITECTURE.md#evaluation) has its rules and its commands.
- **On GitHub.** The Skill evaluations workflow ([`skill-evals.yml`](../.github/workflows/skill-evals.yml)) runs only when someone starts it, from the Actions tab or with `gh workflow run skill-evals.yml --ref <branch> -f scope=<scope>`, on the branch whose skills it measures.
  - **What it runs on:** every model the repository variable `CURIO_EVAL_MODELS` lists (a JSON list), or its `models` input, side by side. It reaches them through the endpoint of the secrets `CURIO_EVAL_BASE_URL` and `CURIO_EVAL_API_KEY`, on one runner labelled `skill-evals`, with the branch's own code.
  - **Its web search:** the agents search the web through SearXNG, the [web search service](DEPLOYMENT.md#web-search) of dev and stable, which the job starts beside the evaluations and checks before the first run. The report names it with its image, and a skill whose agents search, such as research-notes and fact-checking, compares only with runs of the same search.
  - **What it measures:** its `scope` input, `auto` by default, which is what the branch changes against main ([`ci_skill_eval_scope.py`](../scripts/ci_skill_eval_scope.py)):
    - a changed skill: its test cases, three runs both ways, and its trigger queries too when the skill is new or its description or its queries changed;
    - a core skill, or which core skills the preamble places: every skill's test cases, three runs both ways;
    - a page of the base entry a skill's body renders, by its `{{include:<page>}}` or a marker whose field reads it (autark's `{{autk.grammar}}` reads `autark-grammar.md`): that skill's test cases, three runs both ways;
    - anything else, agent text and code among it: nothing, since no skill changed.

    The other values are `smoke` (every skill's first test case, once, with the skill, a live check of agent code), `core`, `full`, `graders` (each model grades every skill's grader truth, once) and skill names.
  - **The visual set** has four values of its own, which run in a job of their own on a GPU runner, with the built page of main's newest image, once its Chrome draws on the GPU:
    - `visual`: every test case, three runs both ways;
    - `visual-smoke`: every test case, once, with the skill;
    - `visual-blind`: every test case with a `picture` check, once, of a model that is sent no picture. One it still answers right does not test seeing;
    - `visual-capture`: a picture of every view of each dataflow, and of each photo a `picture` check names by its row, with no model and no key.

    `auto` measures nothing of a change to `evals/visual.json`, or to a dataflow only it names.
  - **Whole builds** have four values too, which run in a job of their own on a GPU runner. Curio runs there in its container, started as a hosted one is, from main's newest image with the branch's own code: what agents write runs as each account's own system account, which reads neither the file that holds the key nor the dataflows Curio ships. Only the driver and Chrome are on the runner.
    - `builds`: every request that needs neither a GPU nor the open web, once;
    - `builds-smoke`: five of them: a chart, a map, widgets, files and several inputs;
    - `builds:<name>,<name>`: those named, such as `builds:widget,vega`;
    - `builds-capture`: the dataflows Curio ships for them, run and opened, with no model and no key. One that does not work fails it.

    Its page, `curio-builds-report.html`, has a row for each request and model: whether the dataflow works, was built, ran and drew, how close it is to the one Curio ships, and its minutes, tokens and dollars. Below is each request with the picture of what was built and the error of every node that failed. A build that does not work fails nothing; one that could not be judged does. Curio's own log is in the artifact `skill-evals-builds-logs`.
  - **Its other inputs:** `graders`, a JSON list in place of `CURIO_EVAL_GRADER`, and `jobs`, the workers each model runs, a number or a JSON object of a number per model, in place of the repository variable `CURIO_EVAL_JOBS`. With neither, a model runs 4 workers, and 2 of the visual set. Of whole builds it makes 2 at once, whatever that variable says.
  - **Its report:** its page, `curio-skill-evals-report.html`, is the run's artifact, and its tables are in the run's summary. It holds the benchmark's leaderboard, each skill's success per model, and each model compared with main's last run, which is what later runs compare with. A `graders` run holds each model's agreement with the grader truth and names the best usable grader; later runs do not compare with it. The repository variable `CURIO_EVAL_GRADER` names the graders. The visual set's page is `curio-skill-evals-visual-report.html`: it shows the pictures a run was sent beside the assertions it failed, a photo's with its photographer, lists the faults of the test apart from the model's errors, and compares with main's last run of the visual set.
  - **What fails it:**
    - a model that does not answer its probe;
    - a run left in an error after the retries, or one the test itself failed;
    - a file that holds the endpoint;
    - a skill shown worse than main's last run: the 95% interval of the paired difference lies below zero.

    Each skill's floor in [`skill_eval_floors.json`](../scripts/skill_eval_floors.json), 15 points under its baseline, shows on the report beside its pass rate and fails nothing.

  `test_skill_evals.py` holds every skill's `evals/evals.json` to the rules above, `test_visual_skill_evals.py` covers the visual set's file, checks and faults, `test_visual_answers.py` works out again what its answers and their assertions take from the data Curio ships, and `test_visual_skill_evals_e2e.py` runs it in Chrome.

## 10. Defining a tool

A skill tells Curio's agents how to use your package. A **tool** is a function of the package that they call: it answers them, or it gives a change of the dataflow, which Curio makes. Define one when an agent has to ask your method something, or change something, that [Curio's own tools](AGENT-TOOLS.md) cannot. [Tools from packages](AGENT-TOOLS.md#tools-from-packages) says which agents hold it and what people see of it.

The examples below are those of [`test.line-tools@1`](../utk_curio/backend/tests/test_frontend/packages/test.line-tools@1/), a test package with a tool of each kind.

**The smallest tool** counts the rows a node gave. It is three things:

1. a function, in a module of the package's `sources/`, which the module's `__all__` names:

   ```python
   def count_rows(value):
       """How many rows *value*, what a node gave, has."""
       return {"summary": f"{len(value):,} rows."}
   ```

2. an entry in the manifest's `tools`:

   ```json
   "tools": [
     {
       "id": "count",
       "label": "Count rows",
       "description": "Counts the rows of what a node gave",
       "effect": "read",
       "takes": "output",
       "function": "line_tools:count_rows"
     }
   ]
   ```

3. a section of `tools.md`, beside the manifest, named by the tool's id, which tells agents what it does:

   ```markdown
   ## count

   Count the rows of what a node gave. Params: {"nodeId": "..."}, the node, which defaults to the one this agent is attached to. Returns summary, a sentence for the user. It changes nothing.
   ```

An agent on a dataflow that uses the package calls `test.line-tools/count` with a node's id, and reads:

```json
{"summary": "1,204 rows. Read from the dataflow's last results.", "nodeId": "trees", "source": "last"}
```

**The manifest.** A package defines at most 8 tools, each with these fields ([`node-package.v4.json`](schemas/node-package.v4.json) is the full reference):

| Field | What it says |
|---|---|
| `id` | The tool's id, in a template's form, and none of the package's templates'. Agents call it as `<packageId>/<id>` |
| `label`, `description` | For people, a line each: its name, at most 60 characters, and what it does, at most 160 |
| `effect` | `read`, for a tool that answers, or `change`, for one that changes the dataflow |
| `takes` | What its function gets first. `output`: what a node gave, as a node below it gets it in `input_0`. `lines`: one layer of lines a map draws, such as streets, with the edits its Map Editor holds, run or not |
| `function` | `<module>:<name>`: a module the package ships, and a name its `__all__` lists |
| `parameters` | The function's other parameters, each a JSON Schema by its name: a `type` (`string`, `number`, `integer`, `boolean`, `array` or `object`) with its `enum`, its bounds (`minimum`, `maximum`, `minLength`, `maxItems` and the like), its `items` or its `properties` and their `required`, or `oneOf`, the shapes one object may have. Curio checks every call by them |
| `required` | The parameters every call gives, by name: each one the function has no default for |
| `rows` | For a read that lists what it found: `name`, what the answer calls the rows, and, when they have some, `kinds`, one of which a call may ask for |
| `saves` | For a change of lines: with `true`, a call may give `save`, which turns on the Map Editor's **Save output** |

Curio adds the parameters that say where a call works and what it lists, so a tool declares none of these:

| A call of | Gets |
|---|---|
| Any tool | `nodeId` |
| A tool on lines | `view`, `layer` and `key` |
| A change on an output | `view` and `layer`, for what it selects |
| A read that lists rows | `from`, and `kind` when its rows have kinds |
| A change that `saves` | `save` |

A tool that lists rows declares neither `tool` nor `kinds` either: `view.select` takes them to select its rows. A tool's own parameters take at most 8,000 characters in all, as JSON.

**The page.** A tool's section of `tools.md` starts with what it does, its params with their bounds, and what it returns. A model that calls tools by a block of text reads that text alone. Agents read the page as you wrote it. A section may hold three parts after it:

- `### Parameters`: a line `- <name>: <text>` for each parameter, with its bounds, since a model is offered the types alone. A parameter that several tools take has its line once, in a section `## parameters` of the page.
- `### Native`: a shorter description, for a model that calls tools natively and gets each parameter's text beside it. One over 1,024 characters needs it.
- `### Messages`: a line `- <id>: <text>` for each of Curio's [messages](../agents/agent.curio.builtin@1/messages.md) that the tool says in its own words, such as `network.no-input`. A text may hold the places its message has, such as `{above}`.

**What the function gets.** First what the tool takes, then each parameter of the call by its name. For `output`, that is the value itself. For `lines`, an object, of which a simple tool needs the table alone:

| | |
|---|---|
| `lines.table` | A GeoDataFrame, a row for each line that has a length, every column of it, in the layer's own coordinate system |
| `lines.key`, `lines.ids`, `lines.names` | The column that names each line, what it holds of each row, and the same as people read it |
| `lines.node`, `lines.editor` | The names of the map and of the Map Editor that feeds it, `None` when none does |
| `lines.find(id)` | The positions in `lines.table`, from 0, of the rows whose line *id* names, whether it is given as a number or a text |
| `lines.cut(text, most=120)` | A text of the data as an answer holds it, cut where white space stands |

And for a change:

| | |
|---|---|
| `lines.new_ids` | Ids no line has: `next(lines.new_ids)` is one |
| `lines.room`, `lines.size(edits, label)` | How many characters of edits the Map Editor's list has room for, and how many *edits* take of it |
| `lines.earlier` | The table as it would be with the lines this agent took out in earlier calls |
| `lines.made` | What the tool's calls changed there for the message so far, in order, each a dict: its `label`, how many `edits` it was, and how many lines it `added` and `removed` |

A layer has at most 10,000 lines with 185,000 corners.

**What a read returns** is a dict:

- `summary`: the sentence the agent writes to the user, at most 2,000 characters. Curio adds which results were read.
- `facts`: what the answer says beside it, each by a name of its own: none of `summary`, `nodeId`, `view`, `editor`, `layer`, `key`, `selects`, `source`, `note` and `next`, nor the name of its rows, which Curio answers.
- `rows`: all it found, each `{"kind", "places", "tell"}`: its kind, the positions of its lines in the table the function got, from 0, and a dict of what the answer says of it, or a function that gives that dict. Curio adds each row's number `n` and its `kind`, so the dict holds neither. It answers 100 rows at a time, and `view.select` selects their lines on the map, however many.
- `card`: what the chat shows: a `title`, at most 120 characters, and up to 8 `rows`, each a `name` of at most 60 characters, a `text` of at most 200 and a `value`, a number or a text of at most 40. The chat writes the number 2026 as 2,026, so give a year as a text.
- `later`: what a later turn of the chat reads in the answer's place, at most 500 characters. It goes on from "It found": `3 lines shorter than 5 metres, of 40`.

The facts and the rows of one answer take at most 28,000 characters together.

**What a change returns** is a dict with one of these:

- `changes`, from a tool on lines: edits for the list of the Map Editor that feeds the map, at most 250 changes, each a row on the card with an **Undo** of its own:

  ```python
  {"title": f"Took out {line}", "label": "short", "edits": [{"op": "remove", "ids": [line]}]}
  ```

  `title`, at most 2,000 characters, is the row, and `label`, at most 60, goes with the edits into the list, after the agent's name. An edit redraws a line, `{"op": "geometry", "ids": [id], "geometry": <GeoJSON>}`, adds one, `{"op": "add", "id": <a new id>, "geometry": <GeoJSON>}`, or removes some, as above. A shape is in the coordinate system of `lines.table`. A new line that is a part of one of `lines.table` names that one in `from`, and takes its values. A change that ends a line on another gives that other one's id in the list `on`, `"on": ["w17"]`, and one that redraws a line only to give it a corner gives its id in the list `cornered`. Each is of a line that is there once the change is made. By them Curio knows which change builds on which, and asks a person to undo the later one first.
- `settings`: settings of the node the call names, as `node.settings.write` takes them: `{"widgets": {"threshold": 4}}`.
- `select`: rows to select in the view the call names, by their positions in the table the function got, from 0. The table's own index may hold other numbers, so take them as `numpy.flatnonzero(value["height"] > 30).tolist()` does.

Beside it, `summary`, at most 8,000 characters; `title`, the card's, at most 120 characters, with `{node}` where the node's name goes, which `changes` need; and `next`, what the agent does then, at most 2,000. Beside `changes` also `later`, which a later turn reads in place of the titles, such as `3 short lines taken out`, `soFar`, a sentence of at most 1,000 characters that comes last, and `left`, up to 100 places left as they are, each `{"lines": [ids], "why": "kept, as asked"}` with at most 100 lines and, as `why`, a phrase that goes on from their ids, at most 120 characters. The places left take at most 16,000 characters in all, and the titles 150,000, or 20,000 when there is no `later`.

Curio makes a change whole or not at all, on the dataflow as it is once the function answered. One of something else than a line of that layer, a setting that node takes or a row that view draws is refused. So is one worked out on lines, rows or a view that a run or a person changed while the function worked. The agent reads which it was. Once a person stops the turn, nothing lands.

**A call it does not answer** returns `{"refused": "<why, in words for the agent>"}`, at most 2,000 characters, or 8,000 from a change, with `"parameters": True` when a call with other parameters would do.

**How a call runs.** On Curio's server, as the package's nodes do, with the package's modules and libraries, for whoever asked the agent. It has 1,024 MB of memory and the time of a node run (`--exec-timeout`), and what it returns takes at most 2 MB. Calls of one account run one after the other. It reads what everyone in the dataflow sees: the last results, whoever ran them, or else the saved output. What it prints is dropped. An error it raises reaches the agent, with the line of your module it came from.

**The checks.** Curio refuses a package whose tools break these rules when it is installed, imported, published or built, and says which tool and which field. [`test_package_tools.py`](../utk_curio/backend/tests/test_packages/test_package_tools.py) holds the rules, and [`test_package_tool_calls.py`](../utk_curio/backend/tests/test_agents/test_package_tool_calls.py) and [`test_package_tool_changes.py`](../utk_curio/backend/tests/test_agents/test_package_tool_changes.py) follow a call from the agent to its card. Test your own tool as the rest of your method, by calling its function: `types.SimpleNamespace(table=..., ids=..., names=...)` stands for the lines.
