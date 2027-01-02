# Usage

- [Installation overview](#installation-overview)
- [Installation from pip](#installation-from-pip)
- [Installation from git](#installation-from-git)
  - [Installing via Docker](#installing-via-docker)
  - [Installing manually (with `curio.py`)](#installing-manually-with-curiopy)
- [LLM configurations](#llm-configurations)
  - [Your configurations](#your-configurations)
  - [Keys for node code](#keys-for-node-code)
  - [Guest users](#guest-users)
- [The Tools panel](#the-tools-panel)
- [Inside a node](#inside-a-node)
- [Notes](#notes)
- [Running a dataflow](#running-a-dataflow)
- [Widgets](#widgets)
- [Scenarios](#scenarios)
  - [Comparing scenarios](#comparing-scenarios)
- [Node Catalog](#node-catalog)
- [Vega-Lite node](#vega-lite-node)
- [Autark node](#autark-node)
- [Rasters](#rasters)
- [Notebook view](#notebook-view)
- [Dashboards](#dashboards)
- [Data Catalog](#data-catalog)
- [Discovery Catalog](#discovery-catalog)
- [Model Catalog](#model-catalog)
- [Agent Catalog](#agent-catalog)
- [Skill Catalog](#skill-catalog)
- [Real-time collaboration](#real-time-collaboration)
- [Quick start](#quick-start)

> [!NOTE]
> This guide covers running Curio locally for development or single-user use. To host a multi-user instance on a server with HTTPS, see the [deployment guide](DEPLOYMENT.md).

## Installation overview

Curio includes a multi-server management tool that orchestrates three key components: the **Backend** for user management, projects and the catalogs, the **Sandbox** for executing code modules, and the **Frontend** for building visual workflows.

The `curio` launcher is a unified command-line tool for starting, stopping, and rebuilding the various Curio servers. If Curio is installed via pip (see instructions [here](#installation-from-pip)), the tool is accessed using the `curio` command, which can be run from any directory; this command internally maps to the installed `curio.py` script. If Curio is installed from the Git repository (see instructions [here](#installation-from-git)), the tool should be executed using `python curio.py` from within the cloned project folder.

You can inspect its help message by running:

```bash
curio --help
```

If installed from Git:

```bash
python curio.py --help
```

There are four commands. `start` launches the servers (running `setup` first automatically); `setup` installs the framework and every installed package's Python dependencies for the current interpreter, then exits without starting anything, which is useful for warming a container image or a CI job; `test` runs the test suite (`test --help` lists the suites); `dataflow` builds and runs dataflows from the terminal (see [CLI.md](CLI.md)).

```bash
curio start                  # all three servers
curio start backend          # one server: all | frontend | backend | sandbox
curio setup                  # install deps and exit
```

**Startup mode**

| Flag | Effect |
|---|---|
| *(none)* | Auto sign-in as shared guest, projects page shown |
| `--no-project` | Skip both login and projects; open the canvas directly |
| `--deploy` | Auth **and** projects on, and isolated node execution, which it requires. The only way to turn auth on, so use it locally too when you need the login page |

**Frontend**

| Flag | Default | Effect |
|---|---|---|
| `--dev` | off | Serve the frontend from the webpack dev server, with hot reload and a development bundle. Use it when you are editing frontend source |
| `--base-path PATH` | the root | The URL path the web app is served under, such as `/app` behind a reverse proxy. Applies to the built bundle, so not with `--dev`. See [DEPLOYMENT.md](DEPLOYMENT.md) |
| `--backend-url URL` | `http://<backend-host>:<backend-port>` | The address the browser reaches the backend at, such as `https://example.org/app/api` behind a reverse proxy |

Without `--dev`, Curio serves the built bundle in `utk_curio/frontend/urban-workflows/dist/`. That bundle is a production webpack build, roughly a third the size of the development one, so the page loads much faster; the trade is that frontend edits need a rebuild to appear. A pip install and the Docker image ship a built `dist/` and never compile anything.

`curio.py start` builds the frontend when there is no build to serve, or when the existing build is a development build. The first build on a fresh clone takes a few minutes. Source edits do not trigger a build, so use `--dev` while working on the frontend, or `--force-rebuild` to force one.

Curio needs Node.js 26 and refuses to start on an earlier version, naming the one to install. Switching to another Node major reinstalls `node_modules/` on the next start; the frontend build is kept unless one of the rules above calls for a new one.

**Catalogs**

| Flag | Default | Effect |
|---|---|---|
| `--catalog-root PATH` | `<repo_root>/datasets/` | Where the shared Data Catalog is read from and published to |
| `--discovery-root PATH` | `<repo_root>/discovery/` | Where the shipped Discovery Catalog sources are read from. Your own sources stay in `.curio/discovery/` |
| `--discovery-max-download-mb MB` | `1024` | The largest file the Discovery Catalog downloads, or adds from a bucket. A source's manifest may set a lower limit for itself |
| `--media-cache-max-gb GB` | `20` | How much each account may hold in cached bucket files and downloaded street-level images |
| `--media-cache-max-file-gb GB` | `4` | The largest file **Cache files** copies from a bucket. A collection holding a larger file is refused before any file is copied |
| `--packages-root PATH` | `<repo_root>/packages/` | Where the shared Node Catalog is read from and published to. Start it from a copy of `packages/`: the built-in nodes are installed from it |
| `--model-weights-dir PATH` | `~/.curio/model-weights`; with `--deploy`, the model packages' own folders | Where the weights that Curio downloads for models are kept. The default is one folder for all your clones and installs. See [DEPLOYMENT.md](DEPLOYMENT.md#model-weights-a-package-fetches) |
| `--save-node-outputs` / `--no-save-node-outputs` | off | Whether a new node's **Save output** starts on. Users can still change it on each node |
| `--allow-publish` / `--no-allow-publish` | on | Whether the node, model, data, agent and skill catalogs allow Publish/Unpublish |
| `--testing` | off | Run against the dedicated test database under `.curio/test/` and mount the test-only `/api/testing/*` routes. Also the one exemption to `--deploy` requiring isolated execution. Never for a real instance: those routes reset the database and sign in as any user without a password |
| `--with-examples` | off | Add the use cases, examples and tests of `docs/examples/` as Curio's own dataflows, which everyone opens and copies ([Finding a dataflow](#finding-a-dataflow)), and download what the examples need that this machine does not have, their models' weights included |
| `--reseed` | off | Force re-seeding catalog packages into the guest package store |
| `--exec-memory-mb` / `--exec-timeout` / `--exec-parallelism` | 4096 / 300 / half the host's cores, from 2 to 8 | Limits for isolated execution. `exec-memory-mb` is the memory a node and the processes it starts may use together, the files they read included and the GPU's memory not, with a floor of 64: past it the node is stopped and says so. Where Curio's container cannot give each node a cgroup, it is instead what a node may allocate on top of the interpreter its child starts with. The real host memory ceiling is `exec-memory-mb x exec-parallelism` |

`--deploy` turns on node-execution isolation, and refuses to start on a host that cannot provide it: isolation needs Linux and an unprivileged execution account, which the Docker image creates as `curio-exec`. Two environment variables override that, for test stacks and for an operator who wants it off: `CURIO_ISOLATION=off|fork` and `CURIO_EXEC_USER=<account>` (empty means none). `CURIO_ISOLATION=fork` is fail-closed: a host that cannot provide isolation refuses to start. See [ARCHITECTURE.md](ARCHITECTURE.md#isolated-node-execution-opt-in-linux-only).

`--with-examples` downloads the weights of the models the examples run, about 4 GB for SAM 3 and Tile2Net together, and, in a pip install, the files [the pip package leaves out](#installation-from-pip). Curio starts first and works while they come, the smallest model first, and its output marks each line about them `[Examples]`. A run that needs a model still coming waits for it, and the node says how much has come. A model that would leave less than 2 GB of the disk free is left for the first run that needs it. The weights go to `~/.curio/model-weights`, one folder for all your clones and installs, so each model downloads once. Delete that folder to free the space: the next run that needs a model gets it again.

**Server**

| Flag | Default | Effect |
|---|---|---|
| `--monitor-dir PATH` | `.curio/monitor/` | Where the monitor page keeps its histories, the Usage tab's figures and the open files of the last 90 days, across restarts, readable by the backend's own account alone. Name a folder outside `.curio` when your deploys delete it. See [DEPLOYMENT.md](DEPLOYMENT.md#the-monitor-page) |
| `--backend-processes N` | 1 | How many backend processes serve, each keeping the dataflows it owns. Above 1 they serve behind nginx on the backend's host and port, which sends each request to the process that owns its dataflow; nginx must be on `PATH`, and `--dev` runs one. See [DEPLOYMENT.md](DEPLOYMENT.md#3-build-and-run) |
| `--js-parallelism N` | half the host's cores, from 2 to 16 | How many JavaScript nodes the sandbox runs at once |
| `--read-parallelism N` | the CPUs the sandbox can use, from 2 to 8 | With isolation on, how many reads the sandbox makes at once: stored rasters, geo tables and lists and dicts for the page and for JavaScript nodes' inputs, the outputs a dict of more than 1 MiB that spells `outputs` names, the table a JavaScript node's list or dict saves, a JavaScript node's result of more than 1 MiB that its code writes in a layout of its own, a dataset's extent, zip exports, Parquet files' and JSON and GeoJSON datasets' previews, Parquet files' GeoJSON or CSV exports, the first rows the agents read of a Parquet dataset, the count of a CSV, JSON or GeoJSON dataset's rows, the media URLs a saved output's rows hold, a copy's table with its paths pointed at the account it goes into, GeoPackage, OSM PBF and shapefile imports, a Discovery job's reads (a source's files combined into one table, JSON Lines files, GTFS feeds, a collection's metadata tables, OpenStreetMap layers, and remote GeoParquet files and the areas placed on them), thumbnails, and the details of a collection's files. Each read runs in a process of its own with a memory budget of 1024 MB, but the read of the outputs a node's input names, of a saved output's media URLs, of a copy's paths and a Discovery job's reads, which have the node run's (`--exec-memory-mb`). The reads of a collection's files and a Discovery job's, which adds make several at once, take every slot but one, at least one, so with two slots or more they leave one that they never take, for any other read, a view's among them. The reads that draw map tiles share the places of those, at most half of the slots, each with a memory budget of 512 MB. The smaller copies of a large raster that map tiles are drawn from are made outside the slots, each within 1024 MB: one at a time for accounts, two with 8 slots or more, and one for dashboard visitors and hosted guests together. The tools of node packages that agents call run outside the slots too, each call within 1024 MB: two at a time for accounts, never two of one account, and one for hosted guests together, with twice as many of each with 8 slots or more |
| `--map-tiles-max-gb GB` | `10` | How much disk the map tiles Curio makes of large rasters and of collections' raster files may take together in `.curio/data/map-tiles/`, for every account. Past it, those of the rasters shown longest ago go first, and are made again when a map asks for them. See [DEPLOYMENT.md](DEPLOYMENT.md#security-checklist) |
| `--package-workers N` | half the host's cores, from 2 to 8 | How many package backend handlers run at once |
| `--js-registry-url URL` | none | The npm registry a package build fetches JavaScript dependencies from: every request, and every redirect the registry answers with, stays at this URL or under it. Without one, a build that needs a JavaScript dependency is refused |
| `--js-block-unpinned` / `--no-js-block-unpinned` | off | Whether a package build refuses a JavaScript dependency without a pinned version, rather than warning |
| `--db-pool-size N` / `--db-pool-overflow N` / `--db-pool-timeout SECONDS` | 64 / 128 / 30 | The backend's database connections: how many it keeps open, how many more it may open while those are all in use, and how long a request waits for one |
| `--proxy-hops N` | 0 | How many reverse proxies in front of the backend add the visitor's address to `X-Forwarded-For`. The limits per address (sign-in attempts, error reports, a dashboard's runs, map tiles, the tiles nodes download of aerial photos) then read it there. See [DEPLOYMENT.md](DEPLOYMENT.md#security-checklist) |
| `--shared-guest-name NAME` / `--shared-guest-username NAME` | `Shared Guest` / `guest_shared` | The shared guest, the one account every guest sign-in uses. A new username gives guests a new, empty account |
| `--guest-packages PACKAGES` | none | The catalog packages every guest has, by folder name with commas between them, such as `model.curio.sam3@1`. Each start adds them, with the packages they need, to the shared guest's account, installs their libraries with the examples', and takes off what an earlier start added that the list no longer names. A name that is not a package of the catalog stops the start. See [DEPLOYMENT.md](DEPLOYMENT.md#packages-every-guest-has) |
| `--log-to-stdout` / `--no-log-to-stdout` | on | Whether the backend and sandbox write their logs to their output, which the launcher keeps in its own log, or to `utk_curio/logs/` |
| `--collab-origins ORIGINS` / `--collab-namespace NAMESPACE` | `*` / `/collab` | The origins whose pages may connect to the backend's Socket.IO, which [real-time collaboration](#real-time-collaboration) travels over, and its namespace. See [COLLABORATION.md](COLLABORATION.md) |

**Hosts, ports, and diagnostics**

`--backend-host` / `--backend-port` (127.0.0.1:5002), `--sandbox-host` / `--sandbox-port` (127.0.0.1:2000), `--frontend-host` / `--frontend-port` (localhost:8080), and `--verbose N` (0=silent, 1=normal, 2=debug).

Each server listens on its own host alone, so with the defaults only this machine reaches Curio. In a container, start Curio with `--backend-host 0.0.0.0` and `--frontend-host 0.0.0.0`, as Curio's Dockerfile and compose files do.

Without `--deploy`, Curio's page signs in by itself on this machine, at the host `--backend-url` names, and at the addresses `--collab-origins` lists (list every address you open Curio at).

> [!WARNING]
> Leave `--sandbox-host` at `127.0.0.1` unless you are genuinely running the backend on another machine. The sandbox executes arbitrary node code and, while it requires a shared secret, there is no reason to offer that surface to the network.

> [!NOTE]
> `--force-rebuild` deletes `node_modules/`, `dist/` and `build/` and rebuilds from source, so it needs the frontend sources and a working npm. A pip install carries no frontend source: there `--dev` and `--force-rebuild` stop with an error and leave the built `dist/` as it is.

Some flags set their variable on every start, passed or not: the backend and sandbox host and port flags, `--backend-url`, `--dev`, `--with-examples`, `--reseed`, `--allow-publish`, `--save-node-outputs`, `--guest-packages`, `--deploy` and `--no-project`. For those, the matching variable in a `.env` has no effect when you launch through `curio.py`; use the flag. Every other flag sets its variable only when it is passed.

`CURIO_BACKEND_DEBUG=1` turns on Flask's debug mode for the backend, which is off by default. It has no flag of its own, so, unlike the variables above, setting it in a `.env` does work when you launch through `curio.py`. Auto-reload is a separate switch (`FLASK_USE_RELOADER`) and is unaffected.

The three startup modes control which pages are shown when a user first opens Curio:

| Mode | Login page | Project page | Typical use |
|------|-----------|--------------|-------------|
| *(default)* | No (auto sign-in as shared guest) | Yes | Local single-user development |
| `--deploy` | Yes | Yes | Multi-user instance, locally or on a server |
| `--no-project` | No (auto sign-in as shared guest) | No, opens the canvas directly | Demos or embedding Curio in a kiosk |

> [!NOTE]
> When reading files from inside Curio's dataflow nodes, paths are resolved relative to the directory where you started Curio. If you see a "No such file or directory" error while loading a file, double-check the folder you're running Curio from, because the file path you provide is interpreted relative to that location. A path written out as `docs/examples/data/...` that this folder does not hold reads the example data Curio ships.

## Installation from pip

Curio can be installed either via pip for a quick setup or from source for more customization:

```bash
pip install utk-curio
```

This will install Curio’s CLI and required components. After installation, simply run:

```bash
curio start
```

This will start the backend, sandbox, and frontend servers. You can also start components individually:


```bash
curio start backend
curio start sandbox
curio start frontend
```

Curio's frontend will be available at http://localhost:8080 by default.

> [!NOTE]
> The pip installation includes a pre-built frontend and does not support rebuilding it. If you need to modify or rebuild the frontend, please use the manual installation method described below.

A pip install keeps the datasets, Discovery sources, models and node packages that Curio's catalogs ship, its scripts, DuckDB's extensions, and the example dataflows, the example data they read and the Example storage folder from `docs/` in `utk_curio/_shipped/` in site-packages. It puts nothing in site-packages but `utk_curio/` and its metadata.

Autark data nodes and OpenStreetMap downloads need Node.js 26 and npm (`conda install -c conda-forge nodejs=26`). On every start, `curio start` installs their Node.js packages with `npm install` into `.curio/nodejs/` in the folder you start Curio from. An agent or a program needs Node.js too, to remove an edge when a chart, a map or a Data Export below it calls a table by its number, such as `input_1`, or a Map Editor below it has edits.

The pip package leaves out eighteen files that Curio downloads on first use: the data of fourteen Data Catalog datasets (Milan Mean Radiant Temperature, Project Sidewalk Chicago Labels, Chicago Red-Light Violations, Chicago Speed Camera Violations, New York yellow taxi trips, SCOUT's seven flood rasters, and the rain and the K-index of x-weather's 160 runs), the Model Catalog's Deep Umbra model, the two files of its DDRNet23-Slim model, and the map tiles of the Discovery Catalog's Cook County Aerial Imagery 2025 that come with Curio. Curio downloads each one from GitHub the first time something reads it: a preview in the Data Catalog, adding the dataset to a dataflow, or a node that loads it. A start with `--with-examples` downloads all eighteen. Downloaded files go to `.curio/fetched/` in the folder you start Curio from. When the map tiles cannot be downloaded from GitHub, a node gets the ones it reads from the photo's own service.

Offline, reading one of the other files fails with a message that gives its address on GitHub and the path to save it to. Download the file from that address on a machine that is online and copy it to that path, or install Curio from git, which holds every file.

## Installation from git



Begin by cloning Curio's repository:

```bash
git clone https://github.com/urban-toolkit/curio.git
cd curio
```

Curio consists of three core components:

* **Backend**: user management, projects and the catalogs.
* **Sandbox**: Python execution environment for code modules.
* **Frontend**: user interface for composing workflows and interacting with modules.

Curio requires **Python 3.12**. It has been tested on Windows 11, macOS Sonoma 14.5, and Ubuntu. It is recommended to install the environment using [Anaconda](https://anaconda.org):

```bash
conda create -n curio python=3.12
conda activate curio
```

There are two main ways to install Curio from the Git repository: [using Docker](#installing-via-docker) for a containerized setup, or [manually installing and running each component](#installing-manually-with-curiopy).


### Installing via Docker

Docker simplifies installation by orchestrating all components.

Prerequisites: [Docker](https://docs.docker.com/get-started/get-docker/)

After cloning the repository (see above), run the full Curio stack with:

```bash
docker compose -f docker/docker-compose.yml up
```

This will build and start all required servers. Curio's frontend will be available at http://localhost:8080. The container starts with the examples, and downloads their models' weights, about 4 GB, into the checkout's `.curio/model-weights/` while Curio runs.

⚠️ **Note:** Initial builds can take time. Use `--build` to rebuild if needed.

### Installing manually (with `curio.py`)

To install all requirements, inside the root folder:

```console
pip install -r requirements.txt
conda install -c conda-forge nodejs=26
```

You can now use `curio.py` to start everything:

```bash
python curio.py start             # Starts backend, sandbox, and frontend
```

This will build and start all required servers. The installation of all required packages might take a few minutes. When finished, Curio's frontend will be available at http://localhost:8080.

You can also start individual servers:

```bash
python curio.py start backend
python curio.py start sandbox
python curio.py start frontend
```

To force the rebuild of the frontend:

```bash
python curio.py start --force-rebuild
```

This will delete and reinstall frontend dependencies and rerun the frontend build process.

To apply the backend database migrations without starting a server:

```bash
python curio.py --force-db-init
```

This applies the migrations that the database does not have yet, then exits. It does not delete the database or its data. It first stops the process that listens on the backend port (5002, or `--backend-port`), so stop a running Curio before you use it. Every `python curio.py start` that starts the backend also applies the migrations.

If you want to manually perform `npm install`, you should then:

```bash
cd utk_curio/frontend/urban-workflows
npm install
npm run build
```


## LLM configurations

Curio's AI surfaces (the Agent Catalog's agents, the node-authoring assistants, and chat) answer with an **LLM configuration** set up in **API Settings**: the one chosen for the agent, else your default.

Curio ships no endpoint of its own. Until you add a configuration, or the operator of your Curio names an endpoint file, the AI surfaces report that no LLM configuration answers.

### Your configurations

**API Settings** is in the top bar. On the **Projects page**, the catalog pages and **Monitor** it opens the settings page, `/settings`; on the canvas and the dashboard it opens on the right side, and the dataflow stays open. It has two tabs:

- **API keys** lists every key your account uses in one table, with the columns **Name**, **Kind** and **Details**. Your LLM configurations are of kind **Language model**, the keys the Discovery Catalog sends to data sources are of kind **Data source**, and the keys your node code reads are of kind **Node code**. The **+** at the end of the table's header (**Add configuration**) adds any of them. Under a row's name is whether its key is saved, and a row of yours ends with **x** (**Remove**) and a pencil (**Edit**).
- **Agent configuration** chooses what your agents run on: **Default for my agents**, and each agent's own under **Each agent**.

When the operator of your Curio offers models of its own, the **API keys** tab starts with one **Curio** row for each of the operator's endpoints, read-only, with **Provided by** and the endpoint's name under it, and the endpoint's models in its **Details**. The model every account answers on until it picks another carries the **Curio default** badge.

A button elsewhere that opens API Settings, such as **Add key for** a host or **Change in API Settings**, opens it on one form or row: from the Projects page or a catalog page it goes to the settings page, and on the canvas it opens API Settings on the right side.

To add an LLM configuration:

1. Get an API key from the provider (the table below links to the OpenAI, Anthropic and Gemini key pages).
2. Open **API Settings** from the top bar (on the canvas it opens on the right).
3. On the **API keys** tab, click **+** (**Add configuration**) at the end of the table's header.
4. In **Kind**, choose **Language model**.
5. Type a **Label**, choose the **Provider**, paste the **API key**, and type the **Model** (the provider's default model is shown in grey), or click **Fetch models** and pick one. **Custom** also asks for the **Base URL**.
6. Click **Add configuration**. The configuration's row shows in the list, with **Key saved** under its name when you gave a key.

To answer on one of the models this Curio offers instead, no configuration is needed:

1. Open **API Settings** from the top bar (on the canvas it opens on the right).
2. Click the **Agent configuration** tab.
3. In **Default for my agents**, pick a model under **Curio ·** and the endpoint's name. **Curio's default**, first in the list, follows whatever model the operator lists first.
4. To give one agent a model of its own, pick it in that agent's list under **Each agent**. **Follows my default** puts the agent back on your default.
5. The choice is saved at once. **Answering now** names the endpoint and the model, for example **Curio · Lab gateway · gpt-4o**, and each agent's line under **Each agent** says what it runs on.

A model the operator no longer offers shows **(no longer offered)** in the list, and runs that would use it stop and say what is offered: pick another.

Configurations and choices belong to your account and apply to all of your projects; the fields, the row actions and which configuration answers a run are in [AGENT-CATALOG.md part 4](AGENT-CATALOG.md#4-llm-configurations).

Keys are write-only: once saved, a key is never shown again, and the table says only whether one is saved. Keys are kept per account in a file readable by the server only; they are not encrypted at rest.

The following providers are supported:

| Provider | Notes |
|---|---|
| **OpenAI** | Uses the standard OpenAI API. Requires an OpenAI API key from [platform.openai.com/api-keys](https://platform.openai.com/api-keys). |
| **Anthropic** | Uses the Anthropic API. Requires an API key from [console.anthropic.com/keys](https://console.anthropic.com/keys). |
| **Gemini** | Uses the Gemini API. Requires an API key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey). |
| **Custom** | Any OpenAI-compatible endpoint. Covers self-hosted models (Ollama, LM Studio, vLLM), Groq, Azure OpenAI, and others. Provide the base URL of the endpoint; the API key is optional for keyless local servers. |

With OpenAI and Custom, an agent's turn waits up to five minutes for a reply to begin, and ends when a reply that has begun sends nothing for two minutes; its error then says that the model's server stopped sending.

A **Data source** key is one the Discovery Catalog sends to a source: the Socrata app token, the Hugging Face token, the Google Maps API key or the Mapillary access token. In **Add configuration**, the **Kind** list offers each one you have not saved, under **Data source**. A saved one ends with **x** (**Remove**) and the pencil (**Edit**), and its **Details** say which sources use it. A key whoever runs this Curio set for everyone is listed with **Set by this Curio** under its name; adding the same key in **Add configuration** saves your own. [DISCOVERY-CATALOG.md part 5](DISCOVERY-CATALOG.md#5-api-tokens) walks through setting one, step by step.

### Keys for node code

A **Node code** key is an API key a node's code reaches by name. It holds a
name, the host it is for, how the API expects it (in the code, as a query
parameter, or as an HTTP header), and the key itself, in a masked field that is
never read back. To save one:

1. Get the key from the API's provider.
2. Open **API Settings** from the top bar (on the canvas it opens on the right).
3. On the **API keys** tab, click **+** (**Add configuration**) at the end of the table's header.
4. In **Kind**, choose **Another API, for node code**.
5. Type a **Name** (for example `census`) and the **Host** (for example
   `api.census.gov`), choose how it is **Sent as** (with the **Parameter name**
   or **Header name** when it is not sent in the code), and paste the **Key**.
6. Click **Save key**. The key's row shows in the list, with **Key saved**
   under its name; its **Details** show the host, how the key is sent and when
   it was last used. When the name is already saved for another host, the form
   offers **Replace the host binding**.

Then write, in the node's code:

```python
api_key = curio_secret("census")
```

`curio_secret` is one of the functions Curio gives node code, listed with their
arguments in [Functions node code calls](../skills/node-functions/SKILL.md).

Curio resolves the name when the node runs, and when an agent's Solve
runs it, and hands the value to the sandbox for that run only. The key never
appears in your saved dataflow, in an agent's changes, in the chat or in the run log, and
a key the code prints is redacted. A node that names a key you have not saved
fails with one sentence naming the key. When an agent's Solve reaches an
endpoint that wants a key you have not saved, the failure offers **Add key for
<host>**, which opens this form with the host filled in.

Keys are stored per account in a file readable by the server only; they are not
encrypted at rest. A dataflow you publish carries the key names, and whoever
installs it saves their own key under the same name. When authentication is
off, every guest shares one key store.

If the code you type or paste holds something shaped like an API key (a long
token assigned to a name like `api_key`, `token` or `Authorization`), a bar
above the editor names the line and offers **Save as API key**, which
opens this form with the host from the code filled in. It is a hint: the node
still runs and saves, the code is never changed for you, and the detected text
never leaves your browser. Dismiss it if the value is not a key.

### Guest users

On a Curio started with `--deploy`, guests cannot add LLM configurations or pick a model: every guest answers with the **guest configuration** the operator sets, and sees the **Curio** rows. They cannot save data source or node code keys either, and **Add key for** and **Save as API key** do not appear for them. Without `--deploy`, Curio signs you in as the shared guest, which adds configurations, picks models and saves its tokens in API Settings like any account; they are shared by everyone using that Curio.

The guest configuration is Curio's default: the first model of the first endpoint in the file `--llm-endpoint-file` names (see the [deployment guide](DEPLOYMENT.md#llm-configurations)). Without that file, guests get no AI, and agents refuse guest runs and say so.

A guest on a Curio started with `--deploy` can change the examples and make dataflows of its own. What a guest changes on an example, by hand or through its agents, is kept in that guest's own copy of it, which its agents read and no other guest sees. A node the guest has not changed shows the example's stored result, which the guest's runs use, and what the guest computes is kept for 7 days. A dataflow it starts with **File > New** is its own the same way: the first action that needs it, such as dropping an agent on the canvas or adding an agent or a dataset, makes it, and the gallery lists it first, marked **Kept for this visit**. Its dashboard (**Share** > **Open dashboard**) shows it and runs its code, for that guest alone. The top bar reads **Kept for this visit**. What a guest keeps lasts for that browser's sign-in, until a sign-out, an expired session or a restart of the server; **File > Save**, **Save a copy** and the gallery's **Duplicate** and **Copy to my account** ask the guest to sign in. To keep what it changed on an example, a guest presses **Create an account** in the message at the top of its canvas: once it has signed up, or signed in from there, Curio copies the dataflow to the account, with the changes and their results, and opens it. A guest's own runs stay in the browser, and its agents' **Solve** and node runs run its own dataflow on the server.

**Example:** a file with an OpenAI-compatible gateway, a local Ollama server (it takes any key, so give it a placeholder) and Anthropic, here `llm-endpoints`, readable by its owner only (`chmod 600 llm-endpoints`):

```ini
[Lab gateway]
base_url=https://llm.example.org/v1
api_key=sk-proj-abc123...
models=gpt-4o-mini,gpt-4o

[Local Ollama]
base_url=http://localhost:11434/v1
api_key=ollama
models=llama3.2

[Anthropic]
provider=anthropic
api_key=sk-ant-...
models=claude-haiku-4-5
```

```bash
python curio.py start --deploy --llm-endpoint-file llm-endpoints
```

Guests then answer on `gpt-4o-mini` at the lab gateway. Signed-in users see three **Curio** rows on the **API keys** tab (**Provided by Lab gateway**, **Provided by Local Ollama** and **Provided by Anthropic**), and can pick any of the four models on the **Agent configuration** tab.

## The Tools panel

The Tools panel on the left edge of the canvas holds five buttons: **Built-in**,
**Node Catalog**, **Data Catalog**, **Agent Catalog** and **Model Catalog**,
with **Run All** at its foot. Each button opens its palette beside the panel and
closes the one that was open; click it again to close it. The canvas opens with
every palette closed.

**Built-in** holds Curio's own nodes, from **Data Loading** to **Note**, in three
groups: data, computation, and views. Hover over a tile to see its name, and
drag it onto the canvas to add the node. Each catalog's palette is described
with its catalog: [Node Catalog](#node-catalog), [Data Catalog](#data-catalog),
[Agent Catalog](#agent-catalog) and [Model Catalog](#model-catalog).

## Inside a node

A node's header shows its run button, **Run this node**, at its left, then the
node's icon and its name. Under the name is what the node is, whatever you call
it: its kind and the package it comes from, such as "Donuts · Vega-Lite". Hover
over that line or the icon to read what the node does. The name starts as the
node's kind, such as "Python Computation", and the line under it then shows the
package alone, or the node's category for one of Curio's own. The icon has a
green check while the node's result is up to date, and a word at the right says
how its last run went: **Done**, **Running**, **Error**, or **Stale** when
something its result was made from has changed since. While the node runs, a
spinner goes around its run button.

While the pointer is over a node, or the node is selected, its buttons take that
word's place: a pencil, which renames the node, the editor's tabs (code, widgets,
grammar, output), **Minimize**, the node's menu (**...**) and, in red, **Delete
node**. A click anywhere else on the header selects the node. A new name is what
the node is called everywhere: in scenario boxes, input chips, its computed
dataset and the saved dataflow.

The node's menu opens from **...**, or with a right-click on the header:

- **Run this node**, **Rename**, **Node settings**, and **About**, which describes
  the node.
- **Show in Node Catalog** opens the palette the node comes from and marks its row
  there. It reads **Show in Model Catalog** for a model's node, and **Show in
  Built-in nodes** for one of Curio's own.
- **Provenance** lists the node's runs (see [Provenance](#provenance)).
- **Save output** keeps what each run of the node returns in your Data Catalog
  (see [Computed datasets](DATA-CATALOG.md#4-computed-datasets-node-outputs)).
- **Pin to dashboard** makes the node a tile of the dataflow's
  [dashboard](#dashboards). A pinned node has a pin in its header.
- **Minimize** folds the node to its icon and name, **Open** opens it again, and
  **Delete node** removes it.

On a narrow node, the menu also has the buttons its header has no room for.

Deleting a node takes its connections with it, and the **Delete** and
**Backspace** keys delete every node you selected. A message says what went, such
as `Deleted "Parks"`, with **Undo**, which brings back the nodes, their
connections, the code of the nodes they fed, their scenarios and their results,
and runs nothing. The message stays until something on the canvas changes, by
you or by anyone else. After that, the version before the delete is in
[Provenance](#provenance). Undo does not bring back the agents attached to a
node, so Curio asks before it deletes a node whose agent has a chat.

Code and specs sit in a gray box, and a code node's output is below its code.
A node's table, such as a Data Pool's, wraps a long text over about three lines.
A cell that ends in `…` holds more, such as a longer text or a shape's
coordinates, and hovering it shows the rest, as far as the screen holds it.
The table shows a duration column (`timedelta64`)
in days, hours, minutes and seconds, such as `25 min 30 s`, and hovering a cell
shows the count it holds and its unit, such as `1530000000 microseconds`, which
is what charts and the next node read.
A node's table shows its index as its first columns, under the index's name,
such as `borough` for a table from `groupby('borough')`. An index with no name
shows as `index`, or `level_0`, `level_1`, ... when it has several levels, as
`reset_index` names them. A level whose name a column has shows as
`level_<n>`, for level n. Row numbers do not show: an index with no name
whose labels are integers, such as 0, 1, 2, ... or what a filter, a sort or a
slice leaves of them. An index with a name always shows. The next Python node
gets the index as the index, but row numbers start again from 0. A CSV export
writes the table as it shows. A level of periods, intervals, complex numbers or
geometries reads back as the text of each value, such as `2024-01`, `(0, 2]`
or `POINT (0 0)`. A level of integers with a missing value reads back as
floats, as a column of such integers does.
The next Python node gets each column under its own label, such as the number
`0`, a tuple from `pivot_table`, or `status` beside `Status`, and two columns
of one label stay two columns. Labels that read back as one label, such as
`1` and `1.0`, reach the next node as their text, `"1"` and `"1.0"`. The table
shows each label as its text. It adds `_1`, `_2`, ... to a name that a column
before it has, compared with no case in the letters A to Z, such as `status_1`
beside `Status`, and shows an empty label as `C<n>`, for column n. A CSV export
has one header row, with the names that the table shows.
A column of periods (`dt.to_period('M')`) reads back as periods. A column of
intervals of numbers, or of times in milliseconds, microseconds or nanoseconds,
reads back as intervals. A column of intervals of times in seconds, of zoned
times in milliseconds or of durations reads back as the text of each interval,
and so does one of zoned times in any unit with pyarrow 24.
The table, the map's GeoJSON and a JavaScript node show the text of each
period and interval, such as `2024-01` or `(0, 2]`, and a missing one as
`null`.
In the code or spec, **Ctrl+Z** (Cmd+Z on a Mac) undoes your own typing in that
node, and **Ctrl+Shift+Z** or **Ctrl+Y** redoes it. When others have the
dataflow open, their typing shows as they type, with each person's cursor in
their color and their name over it ([Real-time collaboration](#real-time-collaboration)).
A node from a package can hold a document in the package's own words in place of
code, such as the plan of a garden, on its **Grammar** tab. Type a quote to see
the names and the choices that fit there, each with what it means. A wrong word
is underlined in red: hover it to read what was meant. **Run this node** runs the
document as it runs code, with the output below it, and a document with mistakes
stops with each one and its place, such as `beds[1].crop: 'Bean' is not one of
its choices. Did you mean Beans?`. Any value in it can be a chip, of an input or
of a widget, so a menu on the node's **Widgets** tab or on a dashboard can set it.

A Data Loading node opens on its **Widgets** tab, which holds only its **Data**
box: drop a file or a Data Catalog dataset on the node, or click **Choose file**
to pick a file, and its code, on the **Code** tab, loads it ([Data Catalog](#data-catalog)).

An input can pick the dataset the **Data** box holds, as the camera of example
32's Settings node picks the collections its **Records** and **Snapshots** nodes
load. The widget names that input in `pickedBy`, `input_0` for the text on
circle 0 or `input_0.camera` for the text under the key `camera` of the dict on
it, and maps each text the input may hold to a dataset in `choices`:

```json
{"name": "data", "type": "dataset", "label": "Data",
 "options": {"pickedBy": "input_0.camera",
             "choices": {"W042": "data.sage.idot-w042-records-2025-08",
                         "W065": "data.sage.idot-w065-records-2025-08"}}}
```

The box then shows the dataset the input picks, and takes no drop or file. A run
reads the input first and loads the dataset it picks; a text no choice names
stops the run, which names the text and the choices. When you delete the
connection above it, `pickedBy` follows its input to its new circle. When you
delete its own, with another below, `pickedBy` reads `input_?.camera`, and the
run stops until it names a circle that has a connection.

A Data Export node opens on its **Widgets** tab, which holds only its
**File name** and its **Download** button, and its **Part** dropdown when its
input holds several parts. Its code, on the
**Code** tab, `return curio_export(input_0, [!! file_name !!], part=[!! part !!])`,
writes the data wired into it to a file: a table as CSV, a GeoDataFrame as
GeoJSON or a raster as GeoTIFF. A bundle, or several values that hold a table
or a raster (a node's tuple, list or dict, or a Data Pool's tabs), is one zip: a
file per part, named after the part's label, and a `bundle.json`, the zip the
Data Catalog's
[Export](DATA-CATALOG.md#5-previews-schema-and-export) gives for the same
parts. Once the node has run, the button names the file,
and **Download** saves it. When the node's result is out of date,
**Download** first runs the node and the nodes above it.

- The file ends in its format's extension: **File name** `trees` gives
  `trees.csv` for a table, and `trees.csv` gives `trees.geojson` for a
  GeoDataFrame. Several values give `trees.zip`.
- With **File name** empty, the file is named after the node or dataset wired
  into it.
- For a GeoDataFrame, a **File name** that ends in `.pmtiles`, such as
  `streets.pmtiles`, saves [vector map tiles](#save-a-layer-as-vector-map-tiles)
  for other map tools and web pages.
- **Part** appears once the node above has run and its result holds several
  parts. It lists **All parts**, then each part by the label its file has in
  the zip (`Trees (OpenStreetMap)`); a long label is cut, and shows whole on
  hover. Pick one part to write it alone, in its own format. A part picked
  earlier that the input no longer holds stays shown, marked
  *(not in the input)*, and the run stops naming it. In code, `part=` takes a
  part's label, its key in a dict or its position from `0`.
- A table or a raster inside a part, or a value JSON cannot hold, stops the
  node with a message naming it.
- To write another format, write it in the code to a file of the node's and
  return that file:

  ```python
  path = curio_output_file("trees.parquet")
  input_0.to_parquet(path)
  return path
  ```

Above the code or spec, one row lists every chip the node can use, and above
code the functions it can call, by category: **Inputs**, **Functions**,
**Scenarios**, **Widgets** and **Selections**, each with its count, and each
only when it has something. The categories start closed. Click
one to list its chips under the row, which closes the one open, and click it
again to close it. A category stays open on that node while the dataflow is
open. On the canvas the header takes at most half of the node's editor, and the
open chips scroll inside it. Drag a chip's tag into the code or spec, or click
it to insert the chip at the cursor. Hover a tag, or its chip in the code or
spec, to preview what it holds: an input's source, size and first rows, a
raster's size in cells, its bands and its CRS, a column's first values and its
range or distinct count, a widget's value, a scenario box's color. An input
whose node has not run says which node to run.

- **Inputs**: a line for each input, with its tag and what it holds, whose
  chevron lists its columns under the line (see [Several inputs](#several-inputs)),
  and in a Vega-Lite spec the line of the **inputs** tag
  ([Every input in one dataset](#every-input-in-one-dataset)).
- **Functions**, above code: what the code can call, a line for each module
  that offers a function: the modules of the node's package, then those of the
  packages it depends on, then Curio's own, which need no import. An
  Accumulated Shadow node lists `accumulated_shadow` and `season_factor` under
  `deep_umbra`, Rasterization's functions under its modules, and Curio's. Hover
  a function to read its call and the first paragraph of its docstring; click
  it to write its call at the cursor, with its import line when the code lacks
  it ([Node Catalog](NODE-CATALOG.md#functions-a-node-can-call)). Above a
  package's document, it is the one function that takes the document.
- **Scenarios**: in a Vega-Lite or Autark spec whose node has an input from a
  scenario box, the chips of the boxes' colors and names
  ([Scenario colors and order](#scenario-colors-and-order)).
- **Widgets** and **Selections**: the node's widgets and its selection tags
  ([Widgets](#widgets)).

Drag a node's bottom-right corner to resize it. For someone who watches a dataflow,
nodes keep their names and sizes and have no delete. A minimized node is a small chip with
its icon, its title and, under it, what the node is. The title is wrapped to the
chip and cut short when it still doesn't fit; hover it to read it whole. Drag the chip's bottom-right corner to resize
the chip alone: a larger chip shows more of the title, and the node opens back at its own size. The
dataflow keeps it a chip at its size; click it to open the node again. Double-click a node where you
would drag it, such as its header, to zoom the view onto it.

### Zoomed out

Under 50% zoom each node shows a summary in place of its header and its editor. Its
text and its icon keep one size on screen, so a large dataflow can be read whole, and
the farther out you zoom the less a node shows: its icon and its name stay last.

- **Most nodes** show their icon, their name, what they are and how their last run went,
  with one large **Run this node** button. Between them, a node says what it does, or its
  first settings and what it gives. For a node you save as your own, you write what it
  does in the **Summary** of its **Node settings**.
- **A node that loads data** shows the type of its data, the dataset and where it is
  from ([Data Catalog](DATA-CATALOG.md#what-a-loader-loads)).
- **A chart, a map, a table or images** keep their output once it is drawn, which you
  can still brush, select in or pan, with their name above the card, or on its top
  edge when another node stands close above. A long name goes on over the free canvas
  beside the card.
- **A note** shows its heading and its first lines. A small one shows its heading alone,
  which goes on over the free canvas beside the card, as a chart's name does.
- **A minimized node** shows its icon.
- **A scenario's** name and its **Collapse** go under 25% zoom, where they are too small
  to read. Its frame stays.

A mark on the icon says how the last run went at every zoom: a check, a spinner while it
runs, a clock for a stale result, a cross for an error, with a red ring around the
node, and an exclamation mark for a package it needs.

Click a summary, or the name above a chart, to select the node, drag it to move the node,
double-click it to zoom onto the node, and right-click it for the node's menu, which runs,
renames and deletes it from there. A node you are typing in stays whole until you leave it.

### Save a layer as vector map tiles

Vector map tiles are a layer cut into pieces, in one file, of which another map
tool or a web page reads only those it shows. Wire a node that returns a
GeoDataFrame into a Data Export node, end its **File name** in `.pmtiles`, such
as `streets.pmtiles`, and click **Download**. The tools that read
[PMTiles](https://docs.protomaps.com/pmtiles/) open the file. Curio does not.

**What it holds.**

- One layer, named as the file is: `streets`. A web map asks for the layer by
  that name.
- The zooms from the one where the layer fits on a tile or two to 15, whose
  tiles a map draws larger past it. At zoom 15 a corner lies within about 0.2 m
  of its place; at each zoom before it, twice as far.
- Every column: numbers, text, and true or false as they are, a time as text
  (`2024-01-05T10:30:00`), a list or a dict as JSON. An empty value, or an
  infinite number, is left out.
- The number of each row, from `0`, as the id of its shape. A row that lies on
  several tiles has the same id on each.

**What it leaves out.** Heights, and rows too small to draw at zoom 15, such as a
line of a few centimeters. The node's output says how many.

**What it needs.** A coordinate system, and a row that has a shape. Without one
the node stops and says what to do. A table or a raster is saved in its own
format, whatever its name ends in, and a bundle as a zip, with GeoJSON inside:
pick a layer in **Part** to save it as tiles.

**How long it takes.** 28,600 street lines take about 6 seconds, 114,400 about 30
and 257,400 about 70. Areas take longer the more ground they cover. A hosted
Curio stops a node after 5 minutes, unless its operator sets another limit
(`--exec-timeout`): save a larger layer in parts, such as a district each.

## Notes

A **Note** node holds a title and a short text on a color, to explain a part of
the dataflow. Its title shows in its header. Drag **Note** from the **Built-in** palette onto the canvas, write
its title and text, pick its color and click **Save**. **Edit** on the note
opens them again.

- The text is simple markdown: `#` headings, `-` lists, `**bold**`,
  `*italics*`, `` `code` `` and links. Only an `https` link is a link, and it
  opens in a new tab. HTML in the text is not shown, and an image shows its alt
  text.
- A note has no inputs or outputs, and a run skips it.
- The **Researcher** answers questions from the web with notes (see
  [Agent Catalog](#agent-catalog)).
- On the dashboard and on a dataflow you watch, a note shows its text and cannot
  be edited.

## Running a dataflow

**Run All** runs every node. **Run this node**, at the left of a node's header,
or Ctrl+Enter (Cmd+Enter on a Mac), runs that node and the nodes above it whose
output is out of date. An output is out of date once something that made it
changed: the code, a widget value, a selection or a connection of its node or of
a node above it.

A run uses the stored result of a code node that nothing changed, instead of
running its code again. Its code, inputs, packages, the datasets it reads and
the [folders it names](#a-folder-that-something-else-writes) are those of its
last result, however old, or of another from the last 7 days, on
the same version of Curio, whether you, the dataflow's owner or an editor they
invited made it. The node's output panel says when the result was made.

**Shift+click** on **Run this node** runs the node's code again though nothing
changed. Use it on a node whose code reads what can change by itself, such as a
web API, the clock, random numbers or a file by its URL. For a file or a folder
on the computer Curio runs on, name it as
[below](#a-folder-that-something-else-writes) instead. The outputs below the
node stay in use until the next **Run All**, which runs those nodes again.

On a dataflow you only watch, a node of a package that the dataflow's owner has
and you do not never runs its code: **Run this node** shows its stored result, or
says which package it needs
([Node Catalog](NODE-CATALOG.md#on-a-dataflow-you-only-watch)).

What a node writes elsewhere, such as an export, is written again only when its
code runs. A node that uses a module only a node above it imports fails when
that node's stored result is used in a new sign-in: import the module in the
node itself.

On your own dataflow, and on one whose owner invited you to edit it, a run is
made on the server, so it goes on when you close the tab. A dataflow you never
saved is saved under its title by its first run.

- Charts, maps and the other nodes that draw in the browser draw while the
  dataflow is open.
- An Autark node that only loads data (a `data` section, with no map, plot or
  compute step) runs on the server, like a code node.
- A Data Export node writes its file and downloads nothing: its **Download**
  button saves the file.
- A node that needs data only the browser makes (an Autark compute node, or an
  Autark map or plot that also loads data or runs a pass) runs, with the nodes
  below it, in a tab. The tab that started the run runs them by itself;
  otherwise opening the dataflow offers **Finish run**.
- While a run goes, **Run All** stops it. The run ends before its next node
  starts; a node already running finishes, and the next **Run All** shows its
  result.

A dataflow opened while it runs shows the run going on. Opened afterwards, in
any browser and after signing in again, it shows what was left: each node its
last result, and the charts and maps drawn from those results. An Autark map or
plot that also loads data or runs a pass draws its own last result. No node
runs. One whose code, inputs, packages, datasets or folders changed since it ran
shows its last result without the check mark on its icon, and the next run
that needs it makes it again. A node with no such result shows its saved output, if
its **Save output** is on, and otherwise waits for a run. A
[dashboard](#dashboards) shows its saved outputs.

A dataflow has one last result of each node, whether its owner or an invited
editor ran the node, and shows it to everyone who opens the dataflow, by its
link too. What a node made with a [key of yours](#keys-for-node-code), and what
was made from it, shows to you alone. The dataflow's saved outputs are those of
the owner's runs.

Guests, anyone who watches another account's dataflow, and a Curio started with
`--no-project` run dataflows in the browser, and a run stops when its tab
closes.

### A folder that something else writes

A simulation, sensors or a nightly export can write files while the dataflow is
closed. A Python node that names their folder, or one file, is out of date once
something there changed:

```python
folder = curio_data_path("/data/wrf/records")
folder = curio_data_path([!! folder !!])   # the same, from a Text widget
```

`curio_data_path` gives the path back, and the node's code reads what is there.
Curio looks at the folder as the dataflow opens, and in a run when the node's
turn comes, before its code starts. A file in the folder, or in a folder inside
it, that is new, gone, or has another size or time takes the check mark off the
node. **Run All** then runs it and the nodes below it. When nothing changed,
**Run All** uses their stored results.

- Give the whole path, as text in the call or from a Text widget. A path that
  the code puts together stops the node, with a message that says so.
- A folder that is not there, or that holds more than 10,000 files, stops the
  node before its code runs.
- Curio runs nothing by itself. While the dataflow stays open, **Run All** looks
  at the folder each time, and so does **Run this node** on the node that names
  it.
- A link inside the folder counts by its own size and time, and is not
  followed. A folder inside it that Curio may not open counts the same way.
- When the disk takes more than two seconds to answer, the dataflow opens with
  the node out of date. A run waits for the disk, and the node says so.
- The folder is on the computer Curio runs on. A Curio started with `--deploy`
  reads files through the [Data Catalog](DATA-CATALOG.md) instead, and the call
  says so.

### Running stale nodes automatically

**View > Run stale nodes automatically** turns on running after a change. A
change to a widget's value then runs the node that holds it and the nodes below
it, half a second after the last change, as a run
on the server. Moving a slider runs them once, after it stops. A change made
during a run waits for it to end, then runs once. **Run All** shows a small
bolt while it is on.

- The setting is saved with the dataflow and is off for a new one.
- Code you type, a new connection, and a selection in a chart do not start a
  run: the nodes they change wait for **Run** or **Run All**.
- It is offered where a run goes on the server: not to guests, anyone who
  watches another account's dataflow, a Curio started with `--no-project`, or a
  dashboard, which runs a changed control on its own ([Dashboards](#dashboards)).

## Provenance

**View > Provenance** opens the dataflow's version history in a drawer on the
right. Each node or connection added or removed makes a version, and so do
each person's typing in a node once they pause or leave its editor ("Ana
edited"), an agent's change ("Node Builder, asked by Ana") and its **Undo**
("Undid Dataflow Builder's change"), each **File > Save** and each version
put back, as **Undo** puts back the one before a delete. A plan's **Undo anyway** that takes away lines someone typed first
keeps the dataflow as it is ("Kept before the Undo") when no version holds it
yet.

- The versions are listed in the order they were made, on a line that leads to
  the newest. Versions made from an earlier one you went back to fold under the
  version they left from; click the fold to show them.
- A pinned drawer stays open while the canvas and the top bar keep working, and
  Escape leaves it open.

Click a version to open it: its thumbnail, when it was recorded and by whom,
and its nodes and connections. **Put this version on the canvas** goes back to
it; putting it back is a version of its own, made from the one you went back
to, so the next change branches from there.

A saved dataflow's history is kept by Curio, the same for you and the editors
you invited, and it shows each change as it is made. Putting a version back
changes everyone's canvas, and the dataflow keeps its name, its categories,
**Run stale nodes automatically**, and the packages and datasets installed in
it. Only the owner sees **Clear history before this
version**, which removes the versions before it; someone who only watches the
dataflow sees no history. A dataflow not saved yet keeps its history in its
tab: putting a version back there leaves the dataflow **Unsaved**, and its
first save keeps the history.

**Provenance**, in a node's menu, lists the node's runs in the same
drawer, with the same folds. Each run reads what it took in and gave back
("In: DATAFRAME | Out: GEODATAFRAME", or ERROR for a run that failed). Click a
run to open it: when it ran, for how long, and its code. **Put this code back in
the node** puts that code in the node without running it, and the node's next
run branches from that run. On a saved dataflow it does so only if the node
still holds the code you saw: if someone changed it meanwhile, nothing changes,
and Curio says who did. A Map Editor node's **Undo** and **Redo** work the same
way.

A chart, a map, a Data Pool and a Simple View draw their data by themselves. That
is a run in their list when a run or a connection you made brought new data. It
is none when the dataflow opens, when **Undo** or a version put back brings the
node or its data back, or when someone else changes or runs something.

Your typing in a node is an entry too, named after you, and so is a change an
agent made to the node's code, named after the agent, such as **Node Builder**;
a node an agent added with its code starts with one. Deleting a node or a
connection renumbers the inputs in the code below it, which is an entry there,
**Node deleted** or **Connection deleted**. Open one to see when it was
made and the code it left, and put that code back as you would a run's. The Node
Builder and the Dataflow Builder read these histories, so you can ask either
what changed in a node since a run.

## Widgets

A widget is a value a node's code reads that you set in a form, without editing
the code: a threshold, a season, a list of years. Python, Vega-Lite and Autark
nodes have them. A Data Loading, Data Export or Spatial Join node keeps the
widgets it comes with: its **Widgets** tab shows only their controls.

1. Open the node's **Widgets** tab and click **Add widget**.
2. Give it a name (letters, digits and underscores), a type, a label, and a
   default. A **Choice**, **Checkbox group** or **Multi-select** also takes its
   choices, separated by commas, and a **Choice** shows as a dropdown or as
   radio buttons, and can take its choices from another node
   ([Choices that follow the data](#choices-that-follow-the-data)). A **Number** can take a minimum, a maximum, a step and units;
   a **Slider** needs the minimum and the maximum.
3. Open **Widgets** above the code or spec and drag the widget's tag into it,
   or click the tag to insert it at the cursor. It appears as a chip; hover it
   to see the value it stands for.
4. Set the value in the **Widgets** tab and run the node.

| Type | Control | Value in Python |
|---|---|---|
| Number | a number field | a number, such as `2.5` |
| Slider | a slider between its minimum and maximum | a number |
| Text | a text field | a text, such as `"winter"` |
| Choice | a dropdown, or radio buttons | one of its choices |
| Checkbox | a checkbox | `True` or `False` |
| Checkbox group | a checkbox for each choice | the checked choices, such as `["water", "forest"]` |
| Multi-select | a list to add choices from | the chosen choices, as for a checkbox group |
| Date and time | a date and time field | a text, such as `"2026-06-21T12:00:00"` (local time) |
| Date | a date field, with a calendar | a text, such as `"2026-06-21"` |
| Location | a latitude and a longitude, or a place search | `{"lat": 41.8781, "lon": -87.6298}` |
| List of numbers | a field, such as `[1, 2.5]` | a list of numbers |
| List of texts | a field, such as `["a", "b"]` | a list of texts |
| Range | two numbers, the first not larger than the second | `[0, 5]` |
| Text file | a file you pick (up to 1,000,000 characters) | the file's text |
| Dataset | a box you drop a file or a Data Catalog dataset on, with **Choose file** | the dataset's id, such as `"data.utk.trees"`, which `curio_load_data` loads |

A checkbox group and a multi-select list their choices in the order the choices
are given. A location's place search finds a place by name, on Enter or
**Search**, through OpenStreetMap's Nominatim, and takes the center of the
place's box; only the coordinates are kept.

In the code, a widget is written `[!! name !!]`. When the node runs, each one is
replaced by its value:

- On its own, it becomes a value of the code's language: `season = [!! season !!]`
  runs as `season = "winter"` in Python, and `"opacity": [!! opacity !!]` as
  `"opacity": 0.5` in a Vega-Lite spec.
- Inside a quoted text, it becomes the value's text: `"Season: [!! season !!]"`
  runs as `"Season: winter"`.

Values are saved with the dataflow. Changing one marks the node as needing a
new run, so **Run** and **Run All** run it again, or the change runs it (see
[Running stale nodes automatically](#running-stale-nodes-automatically)). A name the node has no widget
for, or a marker in the older `[!! name$TYPE$default !!]` form, stops the run
with a message naming it; the **Widgets** tab lists them too.

Widgets are not connections: a value you set is not data from another node. Data
from the node's inputs reaches its code as `input_0`, `input_1`, and so on, one
variable per input circle, or through input chips (see
[Several inputs](#several-inputs)).

To give several nodes one value, such as a season, put its widget on one Python
node whose code returns it, `return [!! season !!]`, and connect that node to
each node that reads it.

### Choices that follow the data

A **Choice** on a Python node can list what another node hands on, such as the
blocks of a borough, in place of choices you type:

1. Have a node return the list, each choice a text, in the order the menu shows
   them, and run it:

   ```python
   blocks = sorted(input_0["block"].unique(), key=len)
   return ["the one that changed the most", *blocks]
   ```

2. Connect it to a Python node. In that node's **Widgets** tab, add a **Choice**
   and set its **Choices** to **From input_0**. A list under a key of a dict is
   offered by its key, such as **From input_0.blocks**, and the dict can hold a
   table of any size beside it.
3. Place the widget in the node's code, such as `return [!! block !!]`, and pick
   a block in the menu.

With other data, the menu lists other blocks, and no setting changes.

- Before the node above has run, the menu shows the saved value and says which
  node to run. After a change above it, the menu keeps the list of the last run,
  and says so.
- When the value is not in the list, the menu marks it **(not in the list
  now)** and asks for another, on a dashboard too, and the node stops before its
  code runs. Pick one, or put the data back.
- A text of your own at the start of the list, such as `all of them`, is right
  with any data, so it makes a good default. The node's code says what it means.
- The list holds texts: write a number or a date as you want it read, such as
  `str(year)`. Empty texts are left out, and a list holds at most 5,000.
- Connect the node that returns the list itself. A **Data Pool** of several inputs
  gives a menu no list, and the node says so.
- When you delete the connection above the list's, the menu follows its list to
  its new circle. When you delete the list's own, with another below, the node
  stops until you **Edit** the widget and give it another input.

### Selection tags

A selection tag gives a node's code what you selected in a view: a brush or a
click in a Vega-Lite chart, or a pick or a brush in an Autark map or plot. The
code gets the ids of the selected rows, or of the map tiles you selected (see
[Select tiles on a map](#select-tiles-on-a-map)). A selection of key values (see
[Linking charts](#linking-charts)) selects every row that holds them.

1. Run the view, so its rows are known. A map whose tiles you select needs no
   run first.
2. In the node's **Widgets** tab, under **Selections**, click **Add selection**.
   Pick the view (an Autark node of several views is listed whole, its newest
   selection, then each of its views with an `id`, as `Node · heights`), and
   the column whose values identify its rows: `osm_id` or
   `building_id` when the rows have them, or any column whose values differ
   from row to row. A view whose rows have no such column is refused. A map's
   tiles are identified by `tile_id`. Give the tag a name and click
   **Add selection tag**.
3. Open **Selections** above the code or spec and drag the tag,
   **selection name**, into it, or click it to insert it at the cursor. In the
   code it is written `[!! selection name !!]` and drawn as a peach chip.
4. Select in the view and run the node.

The reference becomes the list of the selected rows' ids, each once:

```python
picked = [!! selection buildings !!]
return input_0[input_0["osm_id"].isin(picked)]
```

runs as `picked = [101, 104]` when two buildings are selected, and as
`picked = []` when nothing is. The **Widgets** tab shows how many ids each tag
holds. A new selection in the view marks the node as needing a new run, and the
ids are saved with the dataflow. A tag holds at most 10,000 ids: a larger
selection stops the run with a message saying so.

A view is drawn again when it runs again and when the dataflow is opened. The
selection its tags hold then shows in it again, or the tags are emptied, so the
view and its tags agree:

- A Vega-Lite chart selects the rows that hold the tags' ids again with its
  point selection, as clicks on them would.
- A brush cannot be drawn again from ids. A chart whose selection is a brush,
  or that has a brush beside a point selection, empties its tags, and so does
  a chart none of whose rows holds the ids.
- An Autark map shows the tiles its tags hold as selected again. An Autark node
  empties its other tags each time it draws, except as the dataflow opens with
  the node's own last result: its tags then stay as they are.

A node that reads an emptied tag needs a new run, which reads `[]`. A run that
started before the view was drawn again reads the ids the tag held when it
started.

In a shared dataflow, a view drawn again in your tab leaves a tag as it is when
another person's selection wrote it and their tab is still open on the
dataflow, so your view may show part of that selection or none of it. The tabs
of the shared guest account count as one person here.

### An agent's selection

Ask the View Analyst to select rows in a Vega-Lite chart or in an Autark map or
plot, such as "Select the 20 tallest buildings in the chart", and it selects
them for everyone in the dataflow. The view needs a key field: a point
selection over `fields` in a Vega-Lite chart (`"select": {"type": "point",
"fields": ["building_id"]}`), or `selectFields` in an Autark map's layer or in
an Autark plot. Its chat shows
the change, "Selected 20 buildings in Building heights", with **Undo**.

On a map whose tiles you select (see
[Select tiles on a map](#select-tiles-on-a-map)), it selects tiles by their ids,
of any zoom: `17/33632/48716` stands for the 16 tiles of zoom 19 inside it. Its
chat shows the change as "Selected 16 tiles in Aerial photo".

Every tab shows the selection in that view as the view's own, over the rows the
view holds in that tab, and the views linked to it light the same rows. A badge
below the view says who made it, who asked, and how many of its values the view
holds in your tab: "View Analyst, asked by Ana: 20 buildings, 15 here". The tab
of the person who asked leaves the count out while the view holds them all. On a
map's tiles, the badge counts tiles of the zoom the map selects at: 16 for
`17/33632/48716` on a map that selects at zoom 19.

- A click or a brush of your own replaces it in your tab alone, and the view's
  selection tags take your click, for everyone, as they take any click. The
  badge then offers **Show**, which brings the agent's selection back in your
  tab.
- **Clear** takes it off the view for everyone. Ctrl+Z does not bring it back.
- After **Undo** or **Clear**, each tab's view goes back to the selection it
  showed before.
- The view's selection tags take its ids in the tab of the person who asked,
  once, and the nodes that read them need a new run.
- A view drawn again, and the dataflow opened again, show it again. When the
  tags on a map hold other tiles, which someone selected there since, the
  dataflow opened again shows those, as its next run reads them, and the badge
  offers **Show**.
- A view that no longer has the key field shows none, and its badge says so.
- The dashboard page shows none.

### Checking a network of lines

Ask the Network Fixer whether the lines of an Autark map join up, such as "Check
the sidewalk network", and it finds the places where they do not. Its reply shows
a card, such as "Network check: 19 problems in 39 lines", with how many there are
of each of five kinds:

- **Ends that stop short**: a line ends within 3 m of another, does not reach it,
  and is joined to it nowhere within 6 m.
- **Crossings with no shared corner**: two lines cross and have no corner in
  common there, so no route turns from one to the other.
- **Ends on a line with no corner there**: a line ends on another that has no
  corner at that point. They look joined, and no route passes. It counts once
  for the line ended on, however many end on it.
- **Lines drawn twice**: a line runs beside another all the way, within 1.5 m of
  it.
- **Parts cut off from the rest**: lines joined to each other and to nothing
  else.

The details of the `network-fixes` skill, in the [Skill Catalog](SKILL-CATALOG.md),
show a drawing of each, as it is and mended.

It then selects those lines on the map for everyone in the dataflow, as
[an agent's selection](#an-agents-selection), and says which places are no
mistake, such as a path that ends at a wall. A check changes no line: ask the
Network Fixer to [fix them](#fixing-a-network-of-lines), or mend an end that stops
short, a line drawn twice or a part cut off from the rest yourself, with the tools
of the [Map Editor](#the-map-editor-node), then ask it to check again. Only the
Network Fixer gives two lines one corner where they cross, or where one ends on
the other.

- It selects every line in a problem, or those of the kinds you name: "Select
  only the lines drawn twice".
- It checks the lines as the map draws them, with the edits its Map Editor
  holds, committed or not.
- It sets aside the places where two lines are on different levels, such as a
  bridge and the street below it, and its reply says how many. The columns
  `bridge` and `tunnel` tell it, and so do OpenStreetMap's `layer` and `level` on
  lines with an `osm_id`.
- It reads what the lines of a place say in words, such as a `note` that one is a
  footbridge over the other, and leaves a place they explain.
- Ask for another distance than 3 m, from 0.5 to 10 m, when the lines are coarse
  or run close together: "Check it again with 5 metres". Below 3 m, a line drawn
  twice runs within half the distance you ask for.
- The lines need a column that gives each its own id, such as `segment_id`, and
  a coordinate system with a code, such as `EPSG:26916` or `ESRI:102003`. To be
  selected, their layer names that column in `selectFields`.
- A check takes at most 10,000 lines.

### Fixing a network of lines

Ask the Network Fixer to fix what it found, such as "Fix them, but leave the paths
that end at a wall". Its fixes are edits in the list of the
[Map Editor](#the-map-editor-node) that feeds the map, which draws them at once for
everyone in the dataflow. A map with no Map Editor above it needs one first,
between it and the node that loads the lines.

- An end that stops short moves onto the line it stops short of.
- Two lines that cross with no shared corner are both split there, and their parts
  meet at one corner.
- A line that others end on gets a corner where each of them ends.
- Of a line drawn twice, one copy goes, and the lines that ended on it end on the
  other.
- A part cut off from the rest is joined to it over a gap of at most 15 m (five
  times the check's distance, never more than 25 m), or removed when it is shorter
  than 200 m. A dead end that short can be removed too.

Ask for all of them, or for some of the kinds, such as "Fix the crossings", and it
mends every place of them in one go, those that come up as the lines change among
them, with at most 250 fixes. When places are left to mend, it says how many and
asks whether to go on, or, once the Map Editor's list is full, says to run that node
and to put a second Map Editor between it and the map. A place it cannot mend stays
as it is, and its reply names the lines and says why: two lines share an id, for
one, or a line that another crosses has several pieces. Say of a part cut off from
the rest whether to join it or to remove it.

In all, it removes at most a tenth of the network's length, or 3 lines when those
are more. Remove others yourself, in the Map Editor.

Its reply shows the fixes on a card, such as "7 fixes in Sidewalk network, fixed",
with a row for each, then the lines it left as they are, with why. **Commit
edits** in the Map Editor runs the nodes below with them.

- **Undo** in a row takes that fix out of the list, and **Undo all** takes out
  every one that is left.
- A fix that a later one builds on stays, and so does one whose lines were edited
  after it, or whose own edits were changed in the list. Its row says what to undo
  or take out first.
- In the Map Editor's list, each edit of a fix starts with *Network Fixer*. Switch
  one off or delete it there as you do your own.

Ask it to save the network, such as "Save the fixed network", and it turns on the
Map Editor's **Save output**. Each run of the node then keeps the
network in the Data Catalog, under **Saved outputs**, by the node's name. The card
in its reply says so, and **Undo** there turns it off again.

- To use the network in another dataflow, open that dataflow, find it by its name
  with **Browse Data Catalog +** in the Tools panel's **Data Catalog** dropdown, add
  it, then drag it onto the canvas.
- To get a GeoJSON file, connect a [Data Export node](#inside-a-node) below the Map
  Editor, run it and click **Download**, or click **Export** in the network's details
  in the Data Catalog.
- An invited editor can ask too. The network then goes to the owner's Data Catalog,
  at the owner's next run of the node.
- A guest on a Curio started with `--deploy` saves nothing in the Data Catalog, so
  the agent leaves the toggle as it is and says how to get the GeoJSON file.

## Several inputs

Data Loading, Python Computation, JS Computation, Data Pool, Simple View,
Vega-Lite and Autark nodes take several input edges, and so does a package node whose
input port allows more than one. Connect an edge to the node's input circle and a new
empty circle appears below it; each new edge takes the next circle. Circles are
numbered from 0, top to bottom. A Data Loading node needs no input: wire a node into
it when its code reads a value that node returns, such as the area several loaders
read. A Data Pool shows each input as a tab, and each frame or raster of
an input that holds several (a Python tuple, a list, a dict of frames or
rasters, or the tables an Autark node hands on) as a tab too: a dict's tab is
named after its key, and an Autark node's table after its name. A raster's tab
says it is a raster, then, as an input chip's hover says them, its size in
cells, its bands and its CRS, for a raster an Autark node hands on or one a
Python node's tuple, list or dict holds; the pool passes the raster on as it
came. A table with no rows shows no tab and keeps its number: with three tables,
the second is **Tab 2**, and `input_1` in the nodes below, whether the first has
rows or not. A map, a chart, an edit or an export that names the empty one says
that it has no rows. A Simple View shows the same tabs, the first one open, and no
strip when there is only one. A frame's tab is a table, or a card per row when
its rows carry images: Track Objects' `videos` tab plays its overlays and its
`tracks` tab lists the objects. A raster's tab says what it is, as the pool's
does, and any other value shows as its text.

In code and in a Vega-Lite or Autark spec, each input is a chip:

1. Open **Inputs** above the code or spec: it shows a line for each input, in
   circle order, with its tag, **input_0**, **input_1**, and so on. The line
   says where the input comes from, its scenario box or else the kind the
   header of the node that feeds it shows, and, once that node has run, what it
   holds: **from Data Loading: 5 columns**, **a raster**, or **no columns** for
   an input that is neither a table nor a raster.
2. Drag a tag into the code, or click it to insert it at the cursor. It appears
   as a green chip, written `[!! input_1 !!]`.
3. Click the chevron at the start of an input's line to list its columns. The
   list opens under the line, and the lines below it move down. Several lists
   can be open at once, and each stays open on that node while the dataflow is
   open, with its input when the circles above it close up. Drag a
   column's tag where a column name goes; it is written
   `[!! input_1.population !!]`. Click the chevron again to close the list.
   In a Python node, an index level, such as `borough` and `mode` after
   `groupby(['borough', 'mode'])`, has a key mark before its name, on its tag
   and on its chip, and so does an index level of a frame in a dict of frames.
   The node holds it as its index, not as a column. Its tooltip says to read
   it after `input_1.reset_index()`, or, when `reset_index()` makes no column
   of that name, with `input_1.index.get_level_values(0)`, by its place in
   the index. In a JavaScript node and in a spec, it is a column like the
   others.
4. An input that carries several layers (an upstream Autark node's tables and
   rasters, or a Python node's dict of frames or rasters) lists a line for each layer:
   the layer's tag, `[!! input_1:table_osm_roads !!]`, then that layer's
   columns, `[!! input_1:table_osm_roads.lanes !!]`, or **a raster** for a
   raster, which has no columns. A layer is named as the Autark node names its
   table, and a frame or raster of a dict after its key.
5. An input that is a tuple, such as a Python node's `return means, peaks` or
   `return means, 3`, says how many values it holds:
   **from Python Computation: 2 values, a tuple**. In code, read them as
   `input_1[0]` and `input_1[1]`.
6. A Vega-Lite spec with an input also lists the line of **inputs**,
   `[!! inputs !!]`, the dataset that stacks its inputs
   ([Every input in one dataset](#every-input-in-one-dataset)). The color of the
   scenario box an input comes from is under **Scenarios**
   ([Scenario colors and order](#scenario-colors-and-order)).

When the node runs:

- In Python and JavaScript, an input chip becomes the variable that holds that
  circle's input: `[!! input_1 !!]` runs as `input_1` (see
  [Input names](#input-names)).
- In Python and JavaScript, a layer chip becomes that layer of the input:
  `roads = [!! input_0:table_osm_roads !!]` runs as
  `roads = curio_layer(input_0, "table_osm_roads", 0)`
  ([Functions node code calls](../skills/node-functions/SKILL.md)),
  which gives a GeoDataFrame
  in Python and a GeoJSON FeatureCollection in JavaScript. A raster layer, such
  as the heatmap an Autark node hands on, `[!! input_0:park_access !!]`, gives
  a `rasterio` dataset in Python. On a Python node's dict of frames or rasters,
  a layer chip gives the frame or raster under its key. An input that is one frame or
  one raster with no layer name, such as a GeoDataFrame a Python node returns,
  is that layer. An input with several frames needs one of that name; if it has
  none, the node fails with a message naming the input and the layers it has.
- In a Vega-Lite or Autark spec, an input chip becomes the name the input is read
  by, `"input_1"`: a Vega-Lite dataset or an Autark table (see
  [Vega-Lite node](#vega-lite-node) and [Autark node](#autark-node)). A layer
  chip becomes the layer's name. On an input that is one frame or one raster
  with no layer name, such as a GeoDataFrame a Python node returns, it is that
  frame, as in code: `"dataRef": [!! input_0:roads !!]` becomes
  `"dataRef": "input_0"`. A GeoDataFrame that names its layer only in
  `gdf.metadata` is that frame too, whatever the chip names. In an Autark
  document, `[!! input_1:*roads !!]` asks for a layer by its kind (see
  [Layers by their kind](#layers-by-their-kind)).
- A column chip becomes the column's name: `df[[!! input_0.population !!]]` runs
  as `df["population"]`, `"field": [!! input_0.population !!]` as
  `"field": "population"`, and inside a quoted text it is the plain name. In a
  Vega-Lite spec, a name with a `.` or a `[` in it is escaped where Vega-Lite
  reads a field: `"field": [!! input_0.rain.mm !!]` runs as
  `"field": "rain\\.mm"` (see [Vega-Lite node](#vega-lite-node)).
- In Python and JavaScript you can also type an input's name instead of
  dragging its chip: `input_0`, `input_1`, and so on, the names a Vega-Lite or
  Autark spec reads its inputs by too. `roads = input_1.to_crs(3857)` reads
  the input on circle 1. Because `input_0` names an input, no widget can take
  that name, nor `inputs`, which names every input's rows stacked
  ([Every input in one dataset](#every-input-in-one-dataset)).

A node with several inputs runs once every one of them has a value. Deleting an
edge closes the gap: the circles below it move up one, and their chips in the
code are renumbered, and so are typed names such as `input_2`, in code and where
a Vega-Lite or Autark spec names an input. A chip or typed
name for the deleted input becomes `[!! input_? !!]` and stops the run until
you replace it. Deleting the edge of a node's only input, or of its last, moves
no circle, so the code is kept as written, and the next edge into that circle
is read by it. A chip for a circle with no edge, or for a column its input does
not have, is drawn in red and stops the run with a message naming it.

The nodes below follow too. An edge deleted into a Data Pool, a Simple View or
a map renumbers the tables after it, and what names one of those by its number
in a node below, through further pools and views, keeps that table: a Vega-Lite
or Autark spec, a Map Editor's edits and a Data Export's **Part**. What named
the deleted table reads `input_?` there, and stops the run until you replace it.
So can a name after an input that has not run yet, which may hold several tables.
Python and JavaScript code that reads a pool's list by place, such as
`input_0[1]`, is kept as written.

An agent or a program that removes an edge moves no circle, so code is kept as
written. A Vega-Lite or Autark spec counts the inputs that are connected, and a
Data Pool its tables, so there the names follow as they do when you delete the
edge. After a Python tuple, list or dict, or the layers of an Autark node, a name
can read `input_?` though its table is still there. Name the table again then.

### Input names

In Python and JavaScript, each input circle is its own variable, named after the
circle:

| Circle | Variable | Holds |
|---|---|---|
| 0 (`in`) | `input_0` | what the edge on circle 0 delivers |
| 1 (`in_1`) | `input_1` | what the edge on circle 1 delivers |
| k (`in_k`) | `input_k` | and so on |

A circle's variable keeps its name when another edge is connected, so code that
reads `input_0.crs` keeps working beside a second input. A circle with no edge
is `None` (`undefined` in JavaScript), which lets a node take an optional
input, such as the mask on circle 1 of a Raster Calculator's statistics. Code that reads
its inputs when none has arrived stops with a message naming the circle.

A tuple a Python node returns leaves by its one output circle, so it is one
input: on circle 1 it is `input_1`, and `input_1[0]` is its first item. Several
edges into one circle, as a port that takes many has, are that circle's list,
in edge order.

In JavaScript, a table's dates and timestamps read as ISO text, such as
`"2024-05-01"` and `"2024-05-01T08:30:00"`, and its durations as counts of
their unit, such as microseconds for a `timedelta64[us]` column; a missing
timestamp reads as `"NaT"`, and a missing date or duration as `null`. A
table's index reads as its first columns, and each column under its name, as
the node's table shows them. A period or an interval reads as its text.

[Example 26](examples/26-several-inputs.md) wires several inputs into each of
these node kinds, with a tuple on one of them.

## Scenarios

A scenario is a named selection of a dataflow's nodes, used to compare
alternatives: the same analysis with buildings twice as tall, say. It splits the
dataflow into three parts:

- **Scenario-specific nodes:** the nodes unique to it, in its box, which is what
  an alternative changes: its data loaders, widget values, code and specs, and the
  features it removes or changes by hand (see [The Map Editor node](#the-map-editor-node)).
- **Shared context:** every node upstream of it, outside every box, that it uses.
  The scenario takes their outputs as given.
- **Shared outcomes:** every node downstream of it, outside every box, that it
  feeds: the maps, charts and tables the alternatives are compared on.

Every scenario is in a **scenario set**: the scenarios that answer one question,
compared on the same shared context and shared outcomes. Scenarios of different
sets never mix. A node of a set's shared context or shared outcomes can belong to
some of its scenarios only.

A node belongs to one scenario at most.

To define one:

1. Choose **View → Define scenario**. Define scenario opens in a drawer at the
   side of the canvas, and the nodes on the canvas stay selectable while it is
   open. Its first step asks for the scenario-specific nodes: select them on the
   canvas (click one, or hold Shift and drag a box around several) and click
   **+ Add selected node**; **×** takes one out. Nodes selected before are listed
   already.
2. **Next** lists the shared context and shared outcomes Curio found by following
   the edges, marked on the canvas. In a dataflow that has scenarios, each list
   marks its nodes **Already in the set** or **New to the set**, for the set the
   last step picks. Confirm them, remove a node with **×**, or select one on the
   canvas and click **+ Add selected node**. The shared outcomes hold only nodes
   the scenario feeds: **+ Add selected node** adds none it does not feed, and
   when that leaves nothing to add, a message names the node to connect first;
   each save drops one it does not feed, and fills them with every node the
   scenario feeds when they are empty.
3. **Next** asks for its name, its color and its scenario set: name a new set, or
   pick one of this dataflow's. **Save scenario** saves it; nothing changes before.

A drawer opened meanwhile, such as Provenance or a catalog, opens over Define
scenario, and closing it brings Define scenario back with what you picked.

To build an alternative, click **Duplicate scenario** on the scenario's card in
the **In project** tab. Its nodes are copied below themselves with the edges
between them, and every edge entering them feeds the copy too. The copy becomes
a scenario of the same set, with the next color and the same shared context, and
Define scenario opens on it at **Name & set**: rename it, recolor it, or put it
in another set. Nothing reads the copy yet, so it has no shared outcomes: wire
its nodes into a comparison, and the nodes the copy feeds become its shared
outcomes.
**View → Duplicate selection** copies the selected nodes without making a
scenario.

Then change the copy's nodes: a widget value, a line of code. Each copy remembers
the node it was copied from.

The **Dataflow Builder** builds an alternative the same way when you ask it, as in
*add a scenario where the proposed building is twice as tall*: it copies the
scenario as **Duplicate scenario** does, with the widget values you ask for, then
plans the changes in the copy, such as a step in the copy's box with a widget for
the value, and connects the copy to the set's shared outcomes. The step can be a
node already on the canvas in no box, which keeps its code and connections and
moves into the copy's box. A new scenario the Builder plans that feeds a set's
shared outcomes joins that set, and until **Solve** writes the code of its new
nodes, the set's outcomes show nothing of it. A chart that stacks
its inputs draws the new scenario beside the others; for a node whose code reads
its inputs by position, the Builder names it and offers to rewrite it. **Undo** in
its chat takes back the copy, and the plan, each on its own.

The dataflow's scenarios are in the Scenario Catalog drawer's **In project** tab:
click **Scenario** in the top bar, then **In project**, which shows how many the
dataflow has. The tab lists them in a panel per scenario set, headed by the set's
name and how many scenarios it holds; the pencil beside the name renames the set,
and no two sets of a dataflow share a name. On top of the tab is **Define
scenario**, and each scenario's card offers:

- **Run scenario**: run its nodes, and of the nodes feeding it only those that have not
  run or have changed since;
- **Edit scenario**: Define scenario, on what the scenario keeps: its nodes are listed,
  and its context, outcomes, name, color and set are filled in. Change any step;
  **Save** changes it in place;
- **Duplicate scenario**: a copy of it, as above;
- **Delete**, which asks first. Its nodes stay on the canvas.

**View details** on a card renames, recolors and describes the scenario, and
lists its shared context, its scenario-specific nodes and its shared outcomes.
Pointing at a card marks the scenario's context and outcomes on the canvas. In a
dataflow you watch, the tab lists the scenarios without these controls.

On the canvas, each scenario set is outlined, under its name: **Scenario set:**
and the set's name. An expanded scenario's nodes wear its color inside a frame,
with its name and a **Collapse** button above. A collapsed scenario is one box
tinted in its color, with a card for each of its nodes: the node's kind, its title
and its latest output. The edges into and out of the scenario are drawn to the
cards they enter and leave, and dragging the box moves it. Double-click the box to
expand it. A collapsed scenario's nodes still run with **Run All**, and the
context they share runs once.

A set's shared context and shared outcomes are framed in gray, under a **Shared
context** or **Shared outcomes** pill with a **Collapse** button. Under each of
their nodes is a row of circles, one per scenario of the set, filled where that
scenario uses the node; point at the circles to read which scenarios do.
Collapsed, a group is one gray box with a card for each node and the set's
circles on it; double-click it to expand it. In a dataflow you watch, scenarios
and groups stay collapsed or expanded as they are.

Defining a scenario saves to your Data Catalog the outputs of the shared context
nodes that feed it, of its own last nodes (those whose output nothing else in it
reads, or a node outside it reads) and of its shared outcomes, whatever their
**Save output** setting, as pinning a dashboard tile does. A chart or a Data Pool saves nothing
itself: the node feeding it does. Scenarios and their sets, colors, descriptions,
context and outcomes, collapsed state and box positions, and whether each set's
shared context and shared outcomes are collapsed and where, are saved with the
dataflow. Deleting a node removes it from its scenario.

### The Map Editor node

The **Map Editor** node edits a map's layers on the map. It removes features,
changes their values, reshapes or moves them, draws new ones, and adds
properties and layers.

1. Connect the nodes that load your layers to Map Editor, and Map Editor to an
   Autark map.
2. Link them with an interaction edge, from the dot on top of Map Editor to the
   dot on top of the map, so a feature picked on the map is picked in Map Editor.
   On a node of several views, link it to the dot of the map it edits.
3. Pick a layer, then **Add**, **Edit**, **Remove** or **Add a property**. Pick
   features on the map with a click (shift-click adds more), or by a rule such
   as `height > 100`.
4. The map draws again after each edit, and stays as it was until the new one is
   ready. **Commit edits** runs the nodes below with your edits.

Map Editor takes every input its map draws, such as a dict of tables, or a raster
beside the layers. A raster stays on the map while you edit, and the nodes below
get it as it came. Below a Map Editor fed a dict, a Python node reads
`input_0["roads"]` with your edits and `input_0["elevation"]` as it was. A map
below, on a dashboard too, reads each table by the name the edited map has for
it, and one its document calls `input_0` keeps that name when you draw a new
layer. When you delete one of the connections into Map Editor, each edit stays on
its own input's layer, and an edit of the input that went stops the run, which
says so. The run stops too when one connection is left and its input may hold
several layers. In the node's code, write `input_0` in place of the list, take
`by_input=True` out, and name each edit's layer as the map shows it.

Each edit is an entry in the node's list and in its Provenance drawer: switch it
off, delete it, or **Undo** and **Redo** it (Ctrl+Z and Shift+Ctrl+Z, Cmd on a
Mac). Edits find features by a column whose values differ in every feature, such
as `osm_id` or `building_id`, and an edit by `building_id` changes every part of
a building. On the map, a building's shape changes one part at a time: moving a
corner or adding a part changes that part alone, named by its own `osm_id`, and
moving the building moves every part. A building whose parts have no `osm_id` of
their own keeps its shape there. A change on the map that would make a shape's
outline cross itself, or its parts overlap, is refused: the shape goes back as
it was, and the node says why. An edit in the node's code that would do the same
is skipped: the map keeps the shape as it was, and the run's output says why.
Agents read these edits, and the edits an agent makes show as entries named
after it.

In **Edit**, the form of a building of several parts is for all of them: a
property its parts differ in is empty, with their values beside it, and a value
typed there goes to every part. Its **Parts** menu picks one part, by its
`osm_id`, and the form then shows and changes that part's values alone. A
building part with no height shows the height a map draws it at, 6 m above its
base, marked: `6 (default)`. Its height stays empty until one is typed. A
scale, an offset, an expression or a rule on `height` reads the height a part
holds: a part with none, or with only its levels, keeps none, and a rule on
`height` does not pick it.

A layer of lines, such as a sidewalk network, has tools for fixing its lines:

- **Split**, a **Shape** of **Edit**: pick a line, choose **Split**, then click
  the line on the map where it should split. The line keeps its part up to the
  click, and the rest becomes a new line with the same values and the layer's
  next id. A value that is a list or an object is not copied: the node names its
  column. A line in several pieces, or a click within 10 px of one of its ends,
  is not split, and the node says why. Zoom in to split nearer an end.
- **Snap ends to corners**, in **Add**, on from the start: an end clicked within
  10 px of a corner of the layer's lines ends on that corner. Switch it off to
  end a line beside a corner without joining it.
- **At a point** and **In a box**, in **Remove**'s **Pick by**: a click on a
  corner picks every line that meets there (shift-click adds the lines of
  another corner), and a drag with Shift held picks every line with a corner in
  the box. **Click** goes back to picking by a click and keeps the lines picked.

The Network Fixer agent finds the places to fix in such a layer, and fixes them as
edits in this list when you ask ([Fixing a network of lines](#fixing-a-network-of-lines)).

The heading of the node's list counts what its edits removed, changed,
restored, redrew and added, in all its layers together.

A rule or an expression reads a feature's columns by name (`height`, or
`` `Mean Acc shadow` `` in backticks). It takes numbers, quoted texts, `true`,
`false`, `null`, `+ - * / %`, `== != < <= > >=`, `and`, `or`, `not`,
parentheses, `abs`, `round`, `min` and `max`. An index level that has a name,
such as `street` after `dissolve(by="street")`, is a column here too: rules and
expressions read it, and a value set on it becomes the row's label. A
`RangeIndex`, which only numbers the rows, is none, even with a name.

In a scenario, a Map Editor node is one of its scenario-specific nodes: its edits
are what that scenario changes.

### Comparing scenarios

To compare scenarios, connect the node in each scenario's box that the comparison
reads to an input circle of its own on a node outside the boxes, which becomes a
shared outcome of their set. Each edge takes the next circle, as on any node with
several inputs.

- **A chart.** A Vega-Lite node whose spec reads its inputs as the dataset its chip
  `[!! inputs !!]` names ([Every input in one dataset](#every-input-in-one-dataset)) draws every input's
  rows, each named by the scenario box its input comes from, and its scenario chips
  draw them in the boxes' colors and order
  ([Scenario colors and order](#scenario-colors-and-order)). The Vega-Lite package's
  charts, below, are such nodes.
- **The difference of two rasters.** A [Raster Calculator](#rasters) subtracts them
  cell by cell: `raster_calculate("subtract", [input_1, input_0],
  output_file=curio_output_file)` gives input_1 minus input_0, and with
  `absolute=True` the size of that difference, 0 where nothing changed. A cell that
  has no value in either raster has none in the difference, and the two rasters must
  lie on one grid.
- **The difference of two tables or layers.** A Python node joins the two inputs'
  rows on a column both have, such as `osm_id` or `building_id`, and subtracts their
  numbers:

  ```python
  before, after = input_0.set_index("osm_id"), input_1.set_index("osm_id")
  change = after[["sunlight"]] - before[["sunlight"]]
  return after.drop(columns=["sunlight"]).join(change).reset_index()
  ```

A raster's difference is a raster, which a Python node reads as a `rasterio`
dataset, and a layer's difference is a layer. To draw either on a map, connect the
node's output to an [Autark node](#autark-node), whose spec picks what the map colors
by, its scale and its legend's `title`. A signed difference of rasters reads best on a
diverging scheme centered on 0, and an absolute one on a sequential scheme:

```json
{
  "map": {
    "layerRefs": [
      {
        "dataRef": "[!! input_0 !!]",
        "getFnv": "band_1",
        "colorMapInterpolator": "interpolateRdBu",
        "colorMapCenter": 0,
        "title": "Shadow change (minutes)"
      }
    ]
  }
}
```

The Vega-Lite package (`curio.vega-lite@1`) has fifteen charts that compare scenarios:
**Lines with a band**, **Curves by group**, **Bars with error bars**, **Ensemble
strips**, **Stacked bars with totals**, **Donuts**, **Weighted matrix**, **Dots with a
range**, **Bars**, **Grouped bars**, **Lines**, **Points**, **Pie**, **Lollipops** and
**Table**. Each is a Vega-Lite node that takes one input per scenario: connect a node of
each scenario's box to one of its circles. Its spec reads its inputs as the dataset
`[!! inputs !!]` ([Every input in one dataset](#every-input-in-one-dataset)), every row named by
the scenario box its input comes from, and its scenario chips draw each scenario in its
box's color, in the order the dataflow lists the boxes. Set the columns it plots in its **Widgets** tab,
and the Vega-Lite aggregate Bars, Grouped bars, Lines, Pie and Lollipops combine a
scenario's rows with (**Combine**: `mean`, `sum`, `median`, `min`, `max` or `count`). A
new node's widgets hold their own names (`y`, `part`), so the chart says which column
its inputs lack until you set them. A new chart opens with its template's spec,
which you can edit. The [package's README](../packages/curio.vega-lite@1/README.md) lists
each chart's widgets. Add the package to a dataflow from the Node Catalog drawer; the
charts are then under **Vega-Lite** in the Tools panel's **Node Catalog** dropdown.

The **Scenario Catalog** lists the scenarios of all your projects, each with its
shared context, its scenario-specific nodes and its shared outcomes, and the results
its project saved. Open it from **Scenario Catalog** in the top bar of the Projects
page and the catalog pages, or from the **Scenario** button in the canvas's top bar.
Drag a scenario's card from the **Scenario** drawer's **Browse all** tab onto the
canvas to bring a copy of it into the open dataflow: it arrives collapsed, with its
results, and the nodes feeding it arrive as Data Loading nodes that read copies of
what its project saved. Another scenario of the same set dragged in after it joins
its set and reads the same context. See [docs/SCENARIO-CATALOG.md](SCENARIO-CATALOG.md#4-using-a-scenario-in-a-dataflow).

## Node Catalog

Curio's nodes ship as **packages**: small, self-contained folders with a `manifest.json` declaring the node kinds inside. The built-in nodes (Data Loading, Vega-Lite, Autark, etc.) live in a pre-installed package called `curio.builtin@1`; you can install more via the **Node Catalog** drawer.

One Autark-specific note: an Autark node's document references incoming data by name. Each input is the table `input_0`, `input_1`, and so on, while a layer array from an upstream Autark node exposes each layer under its own table name. See [Autark node](#autark-node).

To open the drawer: in the **Tools panel** on the left edge of the canvas, find the **Node Catalog** dropdown (cube icon) and open it; the **Browse Node Catalog +** button sits in the dropdown's footer. From there you can:

- Browse the catalog and install new packages.
- See the packages added to this dataflow in the **In project** tab, and remove them there. One that neither your account nor the catalog has says so.
- Import a `.curio.zip` archive from the footer.
- Author your own package directly from the canvas: build the node, open **Node settings** in its menu, then **Save as package node…**. Edit per-package metadata later via the pencil button next to the export icon in the **Node Catalog** dropdown.

For the full guide, covering the storage layers, the action matrix, **Save as package node**, the metadata editor, exporting and importing, publishing, and versions, see [docs/NODE-CATALOG.md](NODE-CATALOG.md). The manifest format is specified in [docs/schemas/node-package.v4.json](schemas/node-package.v4.json), and the committed package catalog lives at `<repo_root>/packages/`.

## Vega-Lite node

The `Vega-Lite` node takes the rows of an upstream `DataFrame` or `GeoDataFrame`
and renders a spec against them. Columns are addressed by their bare pandas
names: a column `pop` is `{"field": "pop"}`. Vega-Lite reads a `.` or a `[` in a
field as a path into the row, so a column such as `rain.mm` is
`{"field": "rain\\.mm"}`, a backslash before each `.`, `[` and `]`. A widget or
column chip writes a name so where Vega-Lite reads a field: a `field`, a
`fold`, `groupby` or `flatten` list, the field a transform reads, a lookup's
`key` and `fields`, a selection's `fields` and a `repeat`'s lists. In a title,
a sort, an expression such as `datum['rain.mm']`, a name a transform writes
(`as`), or a row of `data` or `datasets`, it writes the name as it is. A
widget that holds the escaped name, `rain\.mm`, is written as it is.

### Several inputs

With one input, the spec draws it with no `data` block of its own. With several,
each input is the dataset `input_0`, `input_1`, and so on, in circle order. The
spec draws `input_0` unless it names another, and a layer, a concatenated view or
a lookup draws another input by naming it, written with that input's chip:

```json
{
  "layer": [
    {"mark": "bar", "encoding": {"x": {"field": "month"}, "y": {"field": "rain", "type": "quantitative"}}},
    {"data": {"name": [!! input_1 !!]}, "mark": "rule",
     "encoding": {"y": {"field": "normal", "type": "quantitative"}}}
  ]
}
```

A Python tuple arrives the same way, one dataset per frame, and so do the tabs of
a Data Pool, where a table with no rows keeps its number. A chart that draws only
such a table says so, and names the inputs that have rows. An input the chart
cannot read, such as a raster, stops it with a message naming its position.

Each input's geometry is handled in the views that draw it. A selection, a Data
Pool link and a direct link between charts cover the rows of `input_0`, and, in
a spec that reads `inputs`, that input's rows there, also when the spec reads
nothing else.

### Every input in one dataset

A spec that names the dataset `inputs` by its chip, `[!! inputs !!]`, in its own
`data`, a layer's, a concatenated view's or a lookup's, also reads every input's
rows in one table, in circle order. The chip writes the name `inputs`. It is for
a spec, not for Python or JavaScript code, and on a node with no input it is red
until you connect one. Each row has three more columns:

- `__input__`, the circle its input came in on;
- `scenario`, the id of the scenario box the node feeding that input is in,
  empty for a node in no box;
- `scenario_name`, that box's name, or the node's name for a node in no box.

```json
{
  "data": {"name": "[!! inputs !!]"},
  "mark": "bar",
  "encoding": {
    "x": {"field": "scenario_name", "type": "nominal", "sort": [!! scenario order !!]},
    "y": {"field": "sunlight", "type": "quantitative", "aggregate": "mean"},
    "color": {"field": "scenario_name", "type": "nominal", "scale": [!! scenario colors !!]}
  }
}
```

Over two inputs, one from a box named Baseline and one from a box named Twice
as tall, the rows read:

| `__input__` | `scenario` | `scenario_name` | `segment` | `sunlight` |
|---|---|---|---|---|
| 0 | s-base | Baseline | r1 | 6 |
| 0 | s-base | Baseline | r2 | 5 |
| 1 | s-tall | Twice as tall | r1 | 3 |

On a Vega-Lite node with an input, **Inputs** above the spec ends with the line
of **inputs**, after the lines of `input_0`, `input_1`. Its tag drags the
dataset's chip, `[!! inputs !!]`, and the line names the inputs it stacks and,
once they have run, how many fields these rows carry:
**input_0 and input_1, stacked: 5 fields**. Its chevron lists the fields under
the line: `scenario_name`, `scenario` and `__input__`, then every column of the
inputs but a GeoDataFrame's geometry, each with its type in its tooltip. An
input that carries layers adds no field. A field's chip,
`[!! inputs.sunlight !!]`, writes its name.

The inputs stack this way: a table keeps its rows, and a column one input
lacks is empty in its rows; a table with no rows is still a
table; a value (a number, a text, true or false, or a list of them) is one row
each under `value`, which only a spec that reads `inputs` takes, and a number
that is none (NaN) is a row with no value. The rows never carry geometry: a
GeoDataFrame's rows are its other columns, so it stacks beside a plain table
and in any coordinate system. Draw a map from the input's own dataset,
`input_<k>`. A table beside a value, an input with no value, an input that
already has a `scenario` or `scenario_name` column, and one input that carries
several tables (a tuple, or a list of DataFrames) or an Autark node's several
layers stop the chart, with a message naming the input: with one input wired,
everything that input carries is its own. A spec that does not name `inputs`
stacks nothing, and reads a tuple as before, one dataset per frame.

A notebook exported from the dataflow writes the same rows with
`stack_inputs` and `input_rows` from `utk_curio.sandbox.util.scenario_stack`,
so it runs where Curio is installed, and the spec with its scenario chips
written as the canvas writes them.

### Scenario colors and order

A chart draws exactly its spec. The scenario chips write the boxes' colors and
names into it, from the boxes its inputs come from:

| Chip | Writes | For |
|---|---|---|
| `[!! scenario colors !!]` | `{"domain": [names], "range": [colors]}` | the `scale` of a color, fill or stroke on `scenario_name` |
| `[!! scenario text_colors !!]` | the same scale, each color in its shade that reads on white | the `scale` of a text mark's color |
| `[!! scenario order !!]` | `[names]` | the `sort` of an axis, an offset or a facet on `scenario_name` |
| `[!! scenario input_1 !!]` | the color of input_1 in that scale | a map layer's `color`, or a mark's, inside quotes or standing on its own |

The boxes come in the order the dataflow lists them, each once, and each input
from no box comes after them, named by its node, in a gray of its own, so two
of them stay apart. Two boxes named alike, or untitled nodes of one kind in no
box, are one name. When no input comes from a box, `[!! scenario colors !!]`
and `[!! scenario text_colors !!]` write the names alone, `{"domain": [names]}`,
and the chart's own palette colors them.

The chips' tags are under **Scenarios** above the spec, on a node with an input
from a scenario box:

- In a Vega-Lite spec, first one tag that inserts `[!! scenario colors !!]`: a
  swatch with its name for each box, then each input from no box in its gray.
  Then **text colors** and **order** for the other two.
- In a Vega-Lite or an Autark spec, a tag for each input, such as
  **input_1 ■ Twice as tall**, which inserts `[!! scenario input_1 !!]`. Its
  swatch is the color the chip writes: its box's, or the gray of an input from
  no box.
- An Autark spec lists the inputs' tags alone, each a layer's color.

Dropped or clicked where a value goes, an input's tag under **Scenarios** writes
its chip in quotes, `"[!! scenario input_1 !!]"`, as the **inputs** tag and a
field of it do, so the spec stays JSON. The tag of an input itself, under
**Inputs**, writes `[!! input_1 !!]` with no quotes. A node with no input from
a box has no **Scenarios**, and the hover of a scenario chip in its spec says
what the chip writes there.

Renaming or recoloring a box, or drawing one around a node that feeds the chart,
draws the chart again with what its chips write then, with no run. A map takes
the new colors at its next run. A spec without the chips draws in Vega-Lite's or
Autark's own colors, and the chips are for a spec: Python and JavaScript code
does not take them.

### Drawing a GeoDataFrame

Return a `GeoDataFrame` from a Python node and draw it with `mark: "geoshape"`.
No conversion step is needed:

```python
import geopandas as gpd

gdf = gpd.read_file(curio_data_path("data.utk.chicago-boundary"))
return gdf
```

```json
{
  "mark": "geoshape",
  "encoding": { "color": { "field": "zip", "type": "nominal" } }
}
```

Two things are filled in for you, and only when you have not written them
yourself:

- **`encoding.shape`** is wired to the frame's *active* geometry column.
- **`projection`** is added and fitted to the data: `mercator` for lon/lat
  coordinates, `{"type": "identity", "reflectY": true}` for a projected CRS
  such as EPSG:3395. An explicit `projection` of your own is never replaced.

### Several geometry columns

A `GeoDataFrame` can hold more than one geometry column, each under its own
pandas name. The active column is wired automatically; name any other
explicitly:

```json
{ "shape": { "field": "centroid", "type": "geojson" } }
```

A `geoshape` mark draws a `Point` as a small filled circle. If a spec asks for
`geoshape` and the node cannot tell which column to draw, it says so in the node
body and lists the candidates.

If you paste a spec into a vanilla Vega editor, add the projection yourself.

Geometry is attached only when the spec draws it; a bar chart over a
`GeoDataFrame` sees its non-geometry columns.

Worked example: [GeoDataFrame maps in Vega-Lite](examples/12-vega-lite-geodataframe-maps.md).

### The starter spec

A newly dropped `Vega-Lite` node opens **empty**. When an input arrives, and
only while the spec buffer is still empty, the editor fills with a complete
starter spec chosen from the input's column types. It never overwrites anything
you have typed or anything written into the node for you (by an agent, or by
dropping a dataset on it), and it never runs the node: you still run it, alone
or with **Run All**. You may do so before the starter shows, such as right after
you wire the node to one that has not run yet: the chart then draws the starter
as soon as it is chosen. Until you edit it, the starter is not the node's saved
spec: an agent that writes the node, Solve included, replaces it. A dataflow you
open again draws the starter from the node's input, as it draws a spec you wrote.

Connecting an edge is not enough on its own. An edge carries no column types
until the upstream node has actually produced output, so a connected-but-unrun
node stays empty and says *"Run the node feeding this one"*. The spec appears
the moment that run finishes.

Columns are classified by pandas dtype:

| pandas dtype | role |
|---|---|
| `geometry`, the frame's active geometry column, or the one `DataFrame` column that holds geometries | geometry |
| `datetime64[*]`, `period[*]` | temporal |
| `int*`, `uint*`, `float*`, `timedelta64[*]` (a count of its unit) | quantitative |
| `bool`, `object`, `str`, `string`, `category` | nominal |
| `__row_index__`, `interacted`, and nominal columns with one distinct value per row (identifiers) | ignored |

The first matching rule wins:

| the input has | you get |
|---|---|
| geometry + at least one quantitative | `geoshape` choropleth, coloured by the first quantitative column |
| geometry only | `geoshape`, no colour |
| temporal + quantitative | `line`, time on x |
| nominal + quantitative | `bar`, **explicitly aggregated** with `mean` |
| two or more quantitative | `point` scatter of the first two |
| one quantitative | `bar` histogram: binned x, `count` y |
| a nominal column | `bar` of counts |
| nothing usable | the editor stays empty |

### Linking charts

An interaction edge carries selections between two views, never data. Draw one between the top handles of two charts, maps or plots, and a selection in either highlights the matching rows in both. A linked Vega-Lite chart marks each of its rows in a column named `interacted`, `"1"` when the newest selection picks the row, made in the chart or in a view linked to it, and `"0"` otherwise, and styles the marked rows through its spec, for example `"color": {"condition": {"test": "datum.interacted === '1'", "value": "red"}, "value": "blue"}`. A selection only restyles the rows; the view is not redrawn, and a brush in it stays where it is. A chart with no link styles its own selection by the selection's name, for example `{"param": "brush", "empty": false, "value": "red"}`. In a linked chart, put that condition before the one on `interacted` to give the chart's own selection another color.

To share one selection among three or more views, draw an interaction edge between every two of them: three edges for three views, six for four. A view shows the selection made last, in it or in any view linked to it, also after another of them runs again. When a chart has both a click and a highlight under the pointer, the clicked rows show again once the pointer leaves the marks.

Link the views through a Data Pool to combine their selections with Merge (AND) or Merge (OR). Draw an interaction edge from each view to the pool, and feed the views from the pool: the pool marks the rows the selections pick, and every view it feeds receives the marked rows, one with no interaction edge too.

A chart that filters its rows by `interacted` shows the selected rows alone. Linked to another view, it shows the rows selected there; behind a Data Pool, those of its own brush too, once you release it. Double-click the brush to clear it. A chart as tall as its rows, such as one with a facet for each, grows and shrinks with them, and its node scrolls.

A Simple View linked to a chart or a map highlights the rows the selection picks among those it shows: a table tints them, and image cards take a red border, the card you click among them. It hands on the rows it received, whatever is selected.

Removing an interaction edge, or a node at either end, removes the highlight it gave.

A Vega-Lite brush stays on the data it covers when its chart is resized or a linked selection filters its rows, and goes when its axis shows none of its categories any more.

A point selection over fields (`"select": {"type": "point", "fields": ["unit_id"]}`) sends the values of the points picked, such as `{"unit_id": 103}`, and the receiving chart marks every row that holds them, in whatever order it holds its rows. A point selection without fields matches rows by position, so both charts must read the same rows in the same order. An interval selection matches by column name, so the receiving chart needs the columns the interval names.

A Simple View's player is a selection too, an interval on its **Time column**, the time in seconds. Draw an interaction edge from the Simple View to a chart or a map: while a video or a recording plays in one of its cards, the view at the other end marks the rows whose value in that column lies between the file's start and where the player stands, such as a walk's points up to where the walker is. The marks follow the player as it plays and when you seek, and stay where it stands when you pause. They go when another card plays, when the Simple View's rows change or another tab of its frames opens, or when the edge or either node is removed. Time column, on the Simple View's Widgets tab, names the column the linked rows keep their seconds in: `t_s`, the time in the video as Sample Video Frames and Split Audio write it, until you set another. A table that holds clock times gets a column of seconds in a Python node before it is linked. A file cut from a longer one, such as Track Objects' overlay, Split Audio's clip or Split Video's block, holds where it starts in its own `t_s`, and its player's range is then in the longer file's time.

When several selections reach a Data Pool, the two selects at the top of the pool decide which rows it marks. **Conflict inside visualization** combines the selections of one chart, and **Conflict between visualizations** combines the latest selection of each linked chart:

- **Overwrite**: the most recent selection alone.
- **Merge (AND)**: the rows every selection picked. A chart with nothing selected is left out.
- **Merge (OR)**: the rows any selection picked.

The chosen modes are saved with the dataflow.

An Autark map takes part the same way: a selection highlights its features, and a pick on the map, or a selection in an Autark plot, is a selection the others receive. A person picks on the layer marked `"isPick": true`. A selection from a chart or a Simple View highlights the features of that layer. With none marked, it highlights those of the first table that reaches the node, if the map draws that table, or else those of the map's first layer. It is matched with the rows that reach the node, so link a chart of what a node computes, such as a [change of view](#view-impact), to a map in the node after it. On an Autark node of several views, it highlights the features of the table they all show, as a map does beside a plot of the layer marked `"isPick": true`, or those of the first table that reaches the node where the views show different ones.

An Autark node of several views (see [Several views](#several-views)) has a dot of its own for each view with an `id`, beside the node's own dot along its top edge, in the order of its panes. Hovering one names the view and outlines its pane. An interaction edge on a view's dot sends that view's selection alone, and a selection it brings reaches that view alone, as if it were made there: the node's `links` carry it on to the views they join. An edge on the node's own dot sends every view's selections and reaches every view. To a Data Pool, each view linked by its own dot is a visualization of its own. A node of one view has its own dot alone, and a view without an `id` has no dot.

A Map Editor node and the map it edits on are linked the same way, by an interaction edge that carries selections both ways: a feature picked on the map is picked in the node, and what the node picks lights up on the map. What another view selected stays lit meanwhile, on every layer but the one you pick on with the node. On a node of several views, the Map Editor node edits the map whose dot the edge joins, else the node's first map.

An Autark view names the columns that identify its rows with `selectFields`, on the pickable map layer or on the plot. A pick or a brush on it then sends their values, as a point selection over fields does, and a feature that holds none selects nothing. Without `selectFields`, it matches rows by position. A view that shows several tables then lights the one the document names, such as `buildings`, and any other that holds the same rows in the same order. With no table of that name, as when the document says `input_0`, it lights the row at that position in each of its tables.

```json
{"map": {"layerRefs": [{"dataRef": "input_0", "isPick": true, "selectFields": ["unit_id"]}]}}
```

The values are read from the node's input, so the table must come from an input, not from the document's own `data` section, and each column must be one its features have; otherwise the run fails and says which. The map highlights the feature picked, while a Vega-Lite chart highlights every mark that holds the value picked.

Tiles picked on a map (see [Select tiles on a map](#select-tiles-on-a-map)) are sent as a point selection over the field `tile_id`: a view of a table with a `tile_id` column marks the rows of the tiles picked, and its own selection by `tile_id` lights those tiles on the map.


## Autark node

The `Autark` node draws every map and plot an Autark document writes, and
runs its compute passes over tables: GPGPU and render passes on the GPU,
windows and clusters passes on the CPU. A table comes from the document's own
`data` section (an OSM extract, a GeoJSON or CSV file, a GeoTIFF) or from the
node's input. The document writes no `data` entry for its input; it names the
tables the input provides.

Each feature of an OpenStreetMap layer the node hands on has its OpenStreetMap
id in `osm_id`, and a building's parts share its `building_id`.

Its numeric tags are numbers: the lengths `height`, `min_height`,
`building:height`, `roof:height`, `width`, `est_width`, `maxheight`,
`maxwidth`, `maxlength`, `ele` and `depth`, in metres; the speeds `maxspeed`,
`maxspeed:forward`, `maxspeed:backward` and `minspeed`, in km/h; and the
counts `building:levels`, `building:min_level`, `building:levels:underground`,
`roof:levels`, `levels`, `min_level`, `lanes`, `lanes:forward`,
`lanes:backward`, `lanes:both_ways`, `layer`, `capacity`, `seats`, `beds`,
`rooms` and `building:flats`. A value written with its unit is converted:
`86 m` and `86 metres` are 86, `282 ft` is 85.95, `16'6"` is 5.03 and
`30 mph` is 48.28; a speed with no unit is in km/h. Any other value, such as
`7-7`, `4.0;11.6`, `tall`, `none` or a count written with a word beside its
number (`4 floors`), is handed on with no value. A Discovery Catalog download
of OpenStreetMap writes the same numbers. A Map Editor's rule such as
`height > 100`, its expressions and a Python node read these tags as numbers.

A building part with no height, none of `height`, `building:height`, `levels`
and `building:levels` holding a number, is handed on with none: a Python node
reads no value (NaN) in its `height`. Where an Autark node uses a height, such a part is 6 m
tall above its base: a map draws it and colors it by that height, and a
compute pass reads it. A plot shows the heights its table holds.

### Several views

A node draws every map and plot its document writes, each in a pane of its
own: the maps in the order of `map`, then the plots in the order of `plot`.
`layout` arranges the panes: `"vertical"` stacks them, as they stack without a
`layout`, `"horizontal"` puts them side by side, and `"grid"` fills `columns`
columns (2 by default), row by row; `gap` is the space between panes, in
pixels. The node keeps its size, and its views share it.

```json
{"layout": {"type": "horizontal", "gap": 8},
 "map": {"id": "buildings", "layerRefs": [{"dataRef": "table_osm_buildings", "isPick": true, "getFnv": "height"}]},
 "plot": {"id": "heights", "dataRef": "table_osm_buildings", "mark": "bar", "axis": ["height", "@transform"],
          "transform": {"preset": "binning-1d"}, "events": ["brushX"]},
 "links": [{"source": "heights", "target": "buildings"}]}
```

An `id` names a map or a plot, and no two views share one. A plot without an
`id` is known by its `dataRef`, so two plots of one table each need an `id`.
`links` joins a plot to a layer of a map: a brush on the plot lights the same
features on the layer, and a pick on the layer selects them in the plot. With
`"hover"` among the plot's `events`, what the pointer is over on either one
lights on the other too, until the pointer leaves it; a hover selects nothing
and reaches no other node. A link's `source` is the plot (its `id`, else its
`dataRef`), its `target` is the map's `id`, and its `layer` is the layer's
`title` or `dataRef`, by default the layer that draws the plot's table. A link
to another plot, and a link whose `action` is `"filter"`, do not run. A
document whose ids or links break these rules does not run, and the node's
error says which.

Each map has its own menu, legend and R key, which reframes the map last
clicked. Each view's selection reaches the nodes linked to the node by an
interaction edge, on its own table. Each view with an `id` also has an
interaction dot of its own, which links that view alone (see
[Linking charts](#linking-charts)).

### Its input

- Each input is the table `input_0`, `input_1`, and so on, in the order of the
  node's input circles: a `GeoDataFrame`, a GeoJSON FeatureCollection, or a
  `DataFrame` with a geometry column. An input chip, `[!! input_1 !!]`, writes
  the name for you. A frame that arrives under its own name (a Data Pool tab, a
  compute step's layer) keeps that name, and `input_<k>` also names it.
- With several inputs, each number names what that circle brings, whatever the
  node above called it. A node that writes onto its own `input_0`, such as one
  with a `join` or a `nearby` source, hands the table on under that name: on
  circle 1 it is `input_1` here. When circle 1 brings other layers beside it, it
  is `input_1_input_0`, which its tag, `[!! input_1:input_0 !!]`, writes.
- Several layers keep their own names: a Python tuple, a Python dict of frames
  or rasters (each named after its key), a Data Pool with tabs, or the tables of an
  upstream Autark node. A layer without a name is named after its position,
  `input_0`, `input_1`, and so on, those with no rows counted. When two inputs
  bring a layer of one name, the name means the first input's layer. The second
  input's layer is still its `input_<k>` when it is the only layer that input
  brings, and is left out otherwise; the node's message says which.
- Of its input, the node loads only the tables its document names: its map's
  layers and the one its map's lens starts at, its plot's table and the map the
  plot links to, and the tables its compute blocks read. A layer of an
  OpenStreetMap load (`table_osm_roads`)
  brings that load's surface (`table_osm_surface`) when the input has it,
  loaded first, whether or not the document draws it. The layers of an
  OpenStreetMap download from the Discovery Catalog, named `parks`, `roads` and
  so on, bring its `surface` the same way.
- Autark clips every table after the first to the box around the first, and to
  the first's outline when it holds polygons. So a map of OpenStreetMap layers
  is cut to its load's area, and the tables one map draws lie in one area. A
  raster has no shapes, so it never is the first, also on the first input. A row
  that touches nothing of the first is not drawn, such as a tree between
  buildings when the buildings are the node's first input. To draw every row,
  connect a layer that covers them all to the node's first input, and name it in
  the map, with `"isSkip": true` on its layer when it should not show. The
  `surface` of an OpenStreetMap load still goes before it, so a map with a layer
  of that load stays cut to the load's area.
  Load another area in a workspace of its own (see [Workspaces](#workspaces)).
  A node that measures what is seen from places or the shade on them, or stands
  at a place or draws windows, clips none (see [View impact](#view-impact) and
  [Shade](#shade)).
- A table an upstream Autark node hands on from a workspace stays in it: name
  that `workspace` on the map, plot or compute pass that reads it. In a node that
  only computes, a pass can leave it out (see [Workspaces](#workspaces)).
- A map draws up to 3.3 million corners in a layer of lines or buildings, such
  as 900,000 streets of three corners each. A layer that has to pass through
  Autark's database takes at most 100 MB as GeoJSON, about 280,000 streets with
  their columns: a layer of a document that also loads or computes data or draws
  a raster, one that is clipped to the first table, lines and areas over areas
  among them, and one in a coordinate system such as `EPSG:26971`. The node says
  which layer is too large, and why. Filter its rows or keep fewer of its
  columns in the node above, or draw it in a map of its own, in `EPSG:4326`.
- A map draws tables with geometry, and a raster by one of its bands. A
  `DataFrame` is read through the one column that holds geometries; with none,
  or with several, the node draws nothing and says which. Return a
  `GeoDataFrame` with its active geometry set.
- A `GeoDataFrame` whose `metadata` names one of Autark's layer types loads as
  that layer: `gdf.metadata = {"layerType": "buildings"}` draws its rows as
  buildings, raised to their height. A building's height comes from `height`,
  else `building:height`, else 3.4 m a level of `levels`, else of
  `building:levels`; one with none of them is 6 m tall above its base. The
  loader of an OpenStreetMap layer downloaded from the Discovery Catalog sets it.
- Coordinates are read in the CRS the frame declares, by its code: EPSG's, as
  `EPSG:26916`, or another authority's, as `ESRI:102003`. A CRS written as a
  PROJ text or as WKT is read by the code PROJ finds for it, as
  `+proj=utm +zone=16 +datum=WGS84 +units=m` by `EPSG:32616`, and a CRS with
  heights by its horizontal part. PROJ finds no code for some texts, such as one
  whose `+towgs84` shifts its datum. A frame in a projected CRS with no code,
  that one or a weather model's own, is not drawn and the node says so:
  reproject it with `to_crs(4326)` in the node that makes it. A frame with no
  CRS is read as EPSG:4326 when its coordinates look like longitude and
  latitude, and as EPSG:3395 otherwise, so declare a projected CRS to place it
  correctly.
- A row without a geometry stays in the table and draws nothing; a selection
  still lands on the row it names.
- A raster is a table too: a `rasterio` dataset from a Python node, or a raster
  another Autark node hands on. A map draws it as a raster layer coloured by one
  band, `{"dataRef": "input_0", "getFnv": "band_1"}`; its bands are `band_1`,
  `band_2`, and so on. A `getFnv` that names none of the bands of a raster of
  several fails the node, and a raster of one band draws it whatever `getFnv`
  names. Every cell with a value is drawn opaque, 0 included, in
  the layerRef's `colorMapInterpolator` (reds without one) from the band's lowest
  value to its highest, and a cell with no value is clear: the raster's nodata,
  or 0 when the GeoTIFF names no nodata. The layers listed after a raster in
  `layerRefs`, parks and roads included, are drawn over it. A raster shows its
  legend when it sets `"legend": true` or a key of its scale
  (`colorMapInterpolator`, `colorMapRange`, `colorMapCenter`,
  `colorMapReverse` or `colorMapDomain`);
  `"isColorMap": false` hides the legend and keeps the colours. It is drawn at
  its own size, cell for cell, up to 4096 by 4096 cells and 8192 on a side. A
  larger one is not drawn and the node says so:
  crop it in the node that makes it, for example with a rasterio window read or
  the `bounds` of `curio_load_data` (see the [Data Catalog](DATA-CATALOG.md)),
  or, when it is an image, draw it as map tiles (see
  [Large rasters as map tiles](#large-rasters-as-map-tiles)).
  It needs a CRS with an EPSG code and a north-up grid. A map of a raster in a
  zone of UTM opens in that zone, so each cell is drawn where it was measured,
  unless [`workspaces`](#workspaces) names another system or the map's node also
  computes, other than shade. A plot or a compute step does not read a raster,
  and a document whose compute pass names one, in the pass's own workspace, does
  not run: the node's error names the pass and the raster. Compute over a
  raster's cells in a Python node.
- A raster the node hands on reaches a Python node as a `rasterio` dataset on
  the same grid: its bands, origin, cell size and CRS. It keeps its table's
  name in its `metadata`, as a table does, so a layer chip names it, as in
  `[!! input_0:park_access !!]`.
- A `heatmap`, a `join`, a `nearby`, a `streets`, a `corners`, an `update` or a
  `drop` of the document's `data` reads the input's tables too, named as a map
  names them: a table no source of the `data` loads is one of the input's. The
  node loads it into that entry's workspace just before the first entry that
  reads it, so the `data`'s own sources keep their order, and a heatmap that
  comes first in the `data` covers the input table's area. A table neither the
  `data` loads nor the input carries fails the node, and the error names it. The
  node hands on what its `data` loads and makes, and an input table only when a
  `join` or a `nearby` wrote its columns onto it or an `update` changed it.
- A `csv` or `json` source loaded without `geometryColumns`, and a `sql`
  source without `layerType`, make a table with no geometry. The node hands it
  on as its rows, each with no geometry: a Python node reads them as a table, a
  plot keeps them, and a map draws nothing for them.

### Layers by their kind

A map can ask an input for a layer by its kind, whatever the city is called:
`[!! input_1:*roads !!]` is the layer of input_1 named `roads`, or whose name
ends in `_roads`, such as `table_osm_roads`. Of several, it is the one with the
shortest name, and the first of those.

```json
{"map": {"layerRefs": [
  {"dataRef": "[!! input_1:*surface !!]"}, {"dataRef": "[!! input_1:*roads !!]"}, {"dataRef": "[!! input_0 !!]"}
]}}
```

Only the layers of a map ask so. Code, a plot, a pass and a source name their
layer. An input with no layer of that kind fails the node, and the error names
the layers it has.

A package's node can have a circle that may stay empty. Its map leaves out each
layer it asks of that input and does not find, or finds with no row, and draws
the others. With nothing connected it draws without them. When something is
connected and the map draws nothing of it, the node says so, with the layers
that are there.

### Workspaces

A workspace is a set of tables with its own area: Autark clips the tables of
one workspace to its first table alone. A source's `workspace` loads its table
there, and the `workspace` of a map, a plot or a compute pass is where it reads
its tables. Without one, a table is in the default workspace. Two workspaces
can hold tables of one name, so one document can load two areas, neither
clipping the other:

```json
{
  "data": [
    {
      "type": "osm",
      "pbfFileUrl": "docs/examples/data/back_bay.osm.pbf",
      "queryArea": {"geocodeArea": "Boston", "areas": ["Back Bay"]},
      "outputTableName": "area",
      "autoLoadLayers": {"layers": ["roads"]},
      "workspace": "boston"
    },
    {
      "type": "osm",
      "pbfFileUrl": "docs/examples/data/chicago_loop.osm.pbf",
      "queryArea": {"geocodeArea": "Chicago", "areas": ["Loop"]},
      "outputTableName": "area",
      "autoLoadLayers": {"layers": ["roads"]},
      "workspace": "chicago"
    }
  ]
}
```

This node hands on `area_roads` twice, once from each workspace. A map in the
node it feeds draws one of them by naming its workspace:

```json
{"map": {"workspace": "chicago", "layerRefs": [{"dataRef": "area_roads"}]}}
```

In a node that only computes, a pass that names no workspace runs in the one its
input's tables came in, when a single workspace holds every table it reads and
the default one holds none. Its new table stays there, and a source after
compute, such as a `drop`, follows the same rule. So the document of a package's
node, such as Measure Shade, is the same for each of two cities: see
[example 38](examples/38-autark-solstice-sun-two-cities.md).

`workspaces` sets how a workspace stores its tables, one entry per workspace,
before the first source loads: `coordinateFormat` is the CRS its tables are
kept in, its maps draw in, and its lengths are measured in, such as a
heatmap's `near.distance`, and `precisionGrid` is the grid every coordinate is
rounded to, in that CRS's units. An entry with no `name` sets the default
workspace. A workspace without an entry keeps EPSG:3395, World Mercator, and a
grid of 0.01 m, but where the node measures what is seen from places or the
shade on them, its map stands at a place, or its map draws a raster in a zone of
UTM: there it works in meters by itself (see [View impact](#view-impact),
[Shade](#shade) and [Its input](#its-input)). The node hands each table on in
its workspace's CRS.

```json
{
  "workspaces": [
    {"coordinateFormat": "EPSG:3857", "precisionGrid": 1},
    {"name": "chicago", "coordinateFormat": "EPSG:3395", "precisionGrid": 0.01}
  ]
}
```

A table keeps its workspace through a compute step, a Map Editor node and a
Data Pool, and a Map Editor node makes its new layers in the workspace its
input's layers share. A Python node reads it as `workspace`: in each layer
record a data section's tables arrive as (`{"name", "type", "geojson",
"workspace"}`), and in the `metadata` of a frame read from another Autark
node's layers or through a layer chip, beside its `name`, which a frame the
node returns hands on. In code, a layer chip names a table by its name when
one layer has that name, whatever its workspace. When two workspaces hold
tables of one name, the name names neither, the node says so with their keys,
and the chip names one by its key, `<workspace>/<table>`:
`[!! input_0:east/lines !!]` reads east's `lines`, and
`[!! input_0:autk/lines !!]` the default workspace's. A map that names a table
of another workspace than its own draws nothing and says which tables it has,
each in another workspace written as `<workspace>/<table>`.

Before it runs, a node that reads its input says what a `Vega-Lite` node says:
connect a node, run the node feeding this one, the node feeding this one
failed, or what this input lacks. A node whose document loads everything it
draws only says it has not run yet. A run that ends on an input the node
cannot draw names the reason in the node body and in its error.

A map opens framed on what its layers draw: it looks down on their middle,
with all of them in view and a little room around them, straight down unless
its `camera` turns it (see [The map's camera](#the-maps-camera)). Pressing R on
the map gives it that view again.

A map or a plot redraws on its own when new data reaches it, as a `Vega-Lite`
chart does: when a project opens with its input restored, and when the node
feeding it runs again. As a project opens, one that also loads data or runs a
pass draws its own last result. It does not redraw while it is being wired up or
while a run is going, and a selection only highlights it (see
[Linking charts](#linking-charts)). A data or compute step runs only when you
run the node or the dataflow. Without WebGPU nothing is drawn on its own;
running the node says why.

### Compute passes

Each entry of `compute` is a pass, run in order: a GPGPU pass, a render pass,
an impact pass and a shade pass on the GPU, a windows pass and a clusters pass
on the CPU. A pass of another `type` fails the node, which names the type. A
GPGPU pass, one with no `type`, runs a WGSL function over every feature of the table its
`dataRef` names, and writes the result to each feature as `compute.<column>`,
under the names `outputColumnName` or `outputColumns` give. A pass writes into
that table, unless it names a new one:

```json
{"dataRef": "input_0", "attributes": {"v": "value"}, "wgslFunction": "return v * 2.0;",
 "outputColumnName": "twice", "outputTableName": "doubled", "layerType": "points"}
```

- With `outputTableName`, the pass writes a new table of that name and leaves
  its `dataRef` table as it was. Later passes, the map and the plot read the
  new table by its name: `{"dataRef": "doubled", "getFnv": "compute.twice"}`.
  A pick on it, and a selection that lights it, name the rows of the table it
  was computed from.
- `layerType` is the type the new table is drawn and handed on as; without
  it, the new table has the type of the table it was computed from. A pass
  without `outputTableName` keeps its table's type.
- A document with no map or plot is a compute step: it hands on every table it
  holds, each as its passes left it, with the new tables after them, each with
  its name and type. Each computed column is also a column of its own, `twice`
  beside `compute.twice`.
- A compute step with a `data` section of its own runs its passes on the tables
  it loads, and on its input's tables when a pass names one.
- A document that draws a map or a plot and also loads data or runs passes
  hands on what a compute step would: its input's tables when a view or a
  pass names one, then the tables it loads, then each new table. A Python node
  after one whose pass writes the table `loop_road_sun` reads it as
  `loop = [!! input_0:loop_road_sun !!]`. A document that only draws its input
  hands that input on as it came.
- A pass over a table with no rows does not run, and the table it would write
  has no rows. Nor does a compute step's pass over a table the step does not
  have, or a pass under a map of a basemap alone. The line under the node names
  each pass left out, and why.
- A pass the GPU cannot run fails the node, and the node's error names the
  table the pass writes.
- In a compute step without [writeBack](#writeback) or [after](#after), a pass
  that reads the shapes of tables in different coordinate systems fails the node, and the
  node's error names each table with its system: bring them into one, in
  metres, with `to_crs` in the Python node that makes a table, or with
  [`workspaces`](#workspaces) in the Autark node that loads it. A
  [shade](#shade) pass takes each in its own.

**A shader that reads another table.** A GPGPU pass runs its function once for
each row of its `dataRef` table. `fromFeature` gives the function the rows of
another table too: a number of each in `uniforms`, and a shape of each in
`uniformMatrices`. This pass gives each road the hours of a June day in which no
building's box shades it. It is the pass of a dataflow under **Tests** on the
projects page, *Autark grammar: a WGSL pass over every building*:

```json
{"compute": [{
  "dataRef": "table_osm_roads",
  "attributes": {"seg": "geometry"},
  "uniforms": {
    "bld_height": {"fromFeature": {"layer": "table_osm_buildings", "iterate": "batched",
                                   "path": "properties.height", "required": true}},
    "doy": 172
  },
  "uniformMatrices": {
    "ring": {"fromFeature": {"layer": "table_osm_buildings", "iterate": "batched",
                             "path": "geometry.coordinates.0"}, "cols": 2}
  },
  "outputColumnName": "sunlight",
  "wgslFunction": ["...the shader below, a line in each text..."]
}]}
```

- With `"iterate": "batched"`, the runtime stacks every source feature's values
  into arrays, `bld_height` and `ring`, and runs the shader once. The shader
  loops over `num_features` of them, and combines them as the question asks:
  here, whether *any* building shades the road at an hour.
- With `"iterate": "all"`, the runtime runs the shader once for each source
  feature and sums what the runs write. It is shorter to write and slower, and
  two buildings that shade one road at noon both add their 60 minutes.
- A shape arrives as its box, four corners of two numbers each, so 8 numbers
  for each polygon. A part of several polygons gives a box for each, with its
  height beside each. A box is a rough stand-in for a building that is turned
  or bent.
- `"required": true` leaves out a feature whose value is not a number. Curio
  gives every building part a height: its OSM `height`, else its
  `building:height`, else its `levels` at 3.4 m each, else its
  `building:levels` at 3.4 m each, or 6 m above its base, so none is dropped
  here.
- An attribute bound to `geometry` brings the row's own shape: `seg.kind`, and
  its points in `seg_points`, from `seg.pointStart` to `seg.pointEnd`.

```wgsl
let dec_rad = -0.40928 * cos(2.0 * pi / 365.0 * (doy + 10.0));
// the road's first two points: those of its line, of its lines one after another, or of its points
var pa = vec2f(0.0); var pb = vec2f(0.0);
if seg.kind >= 2u && seg.kind <= 4u {
    if seg.pointStart < seg.pointEnd { pa = seg_points[seg.pointStart].xy; }
    if seg.pointStart + 1u < seg.pointEnd { pb = seg_points[seg.pointStart + 1u].xy; }
}
// every coordinate is measured from the road's first point: World Mercator's are near
// 10 million meters, where an f32 is good to about one meter
let ox = pa.x; let oy = pa.y;
let ax = pa.x - ox; let ay = pa.y - oy;
let bx = pb.x - ox; let by = pb.y - oy;

var sunlight: f32 = 0.0;
for (var hour = 7i; hour <= 19i; hour++) {
    // ... the sun's altitude and azimuth at this hour, from dec_rad and the city's place ...
    if alt_rad <= 0.0 { continue; }  // the sun is below the horizon
    let sdx = -sin(az_rad); let sdy = -cos(az_rad);  // the way a shadow falls
    let perp_x = sdy; let perp_y = -sdx;             // and across it

    // the two points, across the shadow and along it
    let au = ax * perp_x + ay * perp_y; let av = ax * sdx + ay * sdy;
    let bu = bx * perp_x + by * perp_y; let bv = bx * sdx + by * sdy;

    var any_hit = false;
    for (var bi = 0u; bi < u32(num_features); bi++) {
        let shadow_len = bld_height[bi] / tan(alt_rad);
        // this building's box across the shadow and along it
        var u_lo = 1e30; var u_hi = -1e30;
        var v_lo = 1e30; var v_hi = -1e30;
        for (var ci = 0u; ci < 4u; ci++) {
            let rx = ring[bi * 8u + ci * 2u] - ox;
            let ry = ring[bi * 8u + ci * 2u + 1u] - oy;
            u_lo = min(u_lo, rx * perp_x + ry * perp_y); u_hi = max(u_hi, rx * perp_x + ry * perp_y);
            v_lo = min(v_lo, rx * sdx + ry * sdy); v_hi = max(v_hi, rx * sdx + ry * sdy);
        }
        // ... hit: the line from (au, av) to (bu, bv) meets [u_lo, u_hi] by [v_lo, v_hi + shadow_len] ...
        if hit { any_hit = true; break; }
    }
    if !any_hit { sunlight += 60.0; }
}
return sunlight;
```

To measure sunlight, use the [Shade package](../packages/curio.shade@1/README.md)
in place of this shader. Its nodes follow each building's own shape: they give a
road of the Chicago Loop 375 minutes of sun on average
([example 7](examples/07-autark-gpu-shader.md)), where these boxes leave it 243.

### Render passes

A pass with `"type": "render"` draws the tables its `layers` name on the GPU,
from each feature of its `viewpoints` table, and counts what the frames show.
It writes a new table, `outputTableName`: the viewpoints' features, each with
what it saw in `compute.render`. This one colors each street by the share of
sky it sees through the buildings:

```json
{
  "compute": [{
    "type": "render", "outputTableName": "street_sky",
    "layers": [{"id": "buildings", "dataRef": "table_osm_buildings", "type": "buildings"}],
    "viewpoints": {"dataRef": "table_osm_roads", "sampling": {"directions": 4, "pitchDeg": 45}},
    "aggregation": {"type": "classes", "includeBackground": true, "backgroundLayerType": "sky"}
  }],
  "map": {"layerRefs": [{"dataRef": "street_sky", "getFnv": "compute.render.classes.sky"}]}
}
```

- Each layer names the `type` it is drawn as: `surface`, `parks`, `water`,
  `roads`, `buildings`, `polygons` or `polylines`, and a building rises to its
  height. A layer of another type, such as `points`, fails the node, which
  names the layer. A layer whose table has no rows draws nothing, and the pass
  runs without it.
- A viewpoint looks out from its feature's centroid, on the ground, or from a
  point's own height when its coordinates hold one, in the
  directions `sampling` sets: `directions` around it and `pitchDeg` above the
  horizon. With `"strategy": {"type": "building-windows", "floors": 3}`, the
  viewpoints are windows along each building's facades instead, three rows of
  them, and the table holds one point per window.
- `direction`, in place of `sampling`, has each viewpoint look its own way:
  `bearing` names the column of its compass heading, in degrees clockwise from
  north, and `pitch` the column of its tilt above the horizon; or `vector` the
  column of a direction `[x, y, z]`, such as a window's `normal`. `turns`,
  such as `[-30, 0, 30]`, is a look turned by each of those angles, and a
  viewpoint's counts are over all its looks.
- With `"aggregation": {"type": "classes"}`, each feature gets in
  `compute.render.classes` the share of its frames each layer type covers,
  from 0 to 1. `includeBackground` counts what no layer covers as one more
  class, named by `backgroundLayerType`. With `{"type": "objects"}`, each
  feature gets in `compute.render.objects` the share of its frames that show
  each object of a layer that names its `objectIdProperty`.
- With `"by": "class"`, a count of classes goes by a column in place of the
  layers' types: `classProperty` on a layer names the column of its rows'
  classes, and a layer without it counts under its `id`:

  ```json
  {
    "type": "render", "outputTableName": "views",
    "layers": [
      {"id": "city", "dataRef": "city", "type": "buildings", "classProperty": "use"},
      {"id": "water", "dataRef": "water", "type": "water"}
    ],
    "viewpoints": {"dataRef": "windows", "direction": {"vector": "normal", "turns": [-30, 0, 30]}},
    "aggregation": {"type": "classes", "by": "class", "includeBackground": true, "backgroundLayerType": "sky"}
  }
  ```
- `camera` sets each frame's field of view and how near and far it draws, and
  `tileSize` the frames' size in pixels.
- The new table has the type of its viewpoints' table, or `points` for
  windows, unless `layerType` says another. A pick on it names the rows of the
  viewpoints' table; a pick on windows names the windows.
- A compute step hands the new table on after the tables it holds.

### View impact

A pass with `"type": "impact"` draws two cities from the same places and
measures what changes between them: what each place sees of the sky, the water
or the buildings with a design and without it, or how much of each building is
seen. Each layer's `dataRef` is its table in the first city, and `afterRef` the
one that takes its place in the second. A layer without `afterRef` stands in
both:

```json
{
  "compute": [{
    "type": "impact", "outputTableName": "view_change",
    "layers": [
      {"id": "buildings", "dataRef": "city", "afterRef": "city_with_design", "type": "buildings"},
      {"id": "ground", "dataRef": "ground", "type": "polygons"}
    ],
    "viewpoints": {"dataRef": "eyes", "direction": {"bearing": "bearing", "pitch": "pitch"}},
    "aggregation": {"type": "classes", "includeBackground": true, "backgroundLayerType": "sky"}
  }],
  "map": {"layerRefs": [{"dataRef": "city_with_design"}, {"dataRef": "view_change", "getFnv": "compute.change_sky"}]}
}
```

- It takes a [render pass](#render-passes)'s keys, `direction` and `"by":
  "class"` among them.
- Counting classes, its table holds a row for each viewpoint. Of each class,
  such as `sky`, `before_sky` and `after_sky` are its share of the view in each
  city, from 0 to 1, `change_sky` the change in percentage points, and
  `result_sky` is `loss`, `gain` or `same`.
- Counting objects, `"aggregation": {"type": "objects"}`, it holds a row for
  each building of either city, of the layers whose `objectIdProperty` names
  the column of their ids. Rows of one id are the pieces of one building. The
  same four columns say its `looks`, the share of all looks that show it, and
  its `pixels`, its share of all their pixels: `before_looks`,
  `change_pixels`. `stands` says whether it is in `both` cities, or only
  `before` or `after`, and `layer` names its layer. A row holds the building
  with every piece at its own height, as the second city has it, or as the
  first had one that is gone, so a map draws it.
- `limit` is how far a measure may change, in percentage points, and stay the
  `same`: `{"classes": 5}`, or `{"looks": 2, "pixels": 0}`. Unless it says,
  1 point for classes and looks, and 0.001 for pixels.
- A layer of one city alone has `null` in place of its other table:
  `{"id": "tower", "dataRef": null, "afterRef": "tower", "type": "buildings"}`.
  A table with no rows is read so.
- Each of these columns is at the top of the rows the node hands on,
  `change_sky` beside `compute.change_sky`. A building that has a `layer`
  column of its own keeps it.
- In `buildings` layers, a piece with no height stands 6 m tall.

An impact pass, a render pass with `direction` or `"by": "class"`, and a map
whose camera [stands at a place](#the-maps-camera) work in meters:

- A compute step reads its tables as they come: in one coordinate system, in
  meters. Tables in degrees, in feet or in several systems fail it, and a
  country's own grid in meters, such as EPSG:25832, does not. A file its own
  `data` loads comes in its own system when that is a zone of UTM, World
  Mercator or Web Mercator, and else in degrees, unless the step's
  [`workspaces`](#workspaces) name a system: name a zone of UTM there.
- A node that draws a map or a plot, and a compute step with
  [writeBack](#writeback) or [after](#after), works in the system the table of
  the places came in, or, when that is in degrees, in the zone of UTM of the
  middle one of the places, or of the one its map stands at. An entry of
  [`workspaces`](#workspaces) names another for its workspace, and one in feet
  or in degrees fails the node: name a zone of UTM. So does a node whose places
  are in a system Autark does not know to be in meters, which says what to
  write.
- OpenStreetMap layers, and every table an Autark node before this one loaded,
  come in World Mercator, which widens the ground and not the heights, 1.3
  times at New York, as Web Mercator, EPSG:3857, does. Set the `workspaces` of
  the node that loads them to a zone of UTM. Without that, a compute step over
  them, and a node that draws whose places are among them, measures over the
  wider ground.
- Autark clips none of the tables such a node reads, nor the files its own
  `data` loads. A table that another source of its `data` joins onto, updates
  or queries can be clipped there, unless it is loaded first: the node fails,
  and names it. A node that only loads data clips every table to its first, so
  load each of two cities in a node of its own, or both in the node that
  compares them.
- So does a map in the node after the one that compares, which can leave the
  change out. Draw the change in the node that compares; or draw it over the
  ground without the buildings; or, for all three, have the ground first among
  the tables the step is given and in the map. The order that counts is that of
  the tables that reach the step, not that of `layerRefs`, and a map loads only
  the tables it names.
- The node fails, and says why, when it does not have a table that the pass or
  the map's camera names, when such a table cannot be read, or when the one that
  holds the places has no rows.

### Shade

A pass with `"type": "shade"` measures where buildings cast shade and for how
long: on the ground of a park, along a street, at a window, or on walls and
roofs. It needs three tables: the buildings, a list of where the sun stands
step by step, and what to measure. For each step it looks at the city from the
sun, and a place that a building hides is in shade for as long as the step is.

You need not write one: **Measure Shade** and **Shade Casters**, two nodes of the
[Shade package](../packages/curio.shade@1/README.md), hold such a pass, and their
widgets set it. Write your own to draw the shade in the node that measures it, or
to use a key they leave out.

This document runs as it is, in an `Autark` node with nothing connected to it.
It loads the southern tip of Manhattan and colors each 2 m square of its parks
by its minutes in shade between 9 AM and 3 PM on December 21:

```json
{
  "data": [
    {"type": "osm", "pbfFileUrl": "docs/examples/data/lower_mnt.osm.pbf", "outputTableName": "tip",
     "queryArea": {"bbox": [-74.0194, 40.7, -74.0085, 40.7085]},
     "autoLoadLayers": {"layers": ["surface", "parks", "buildings"]}},
    {"type": "json", "outputTableName": "sun", "jsonObject": [
      {"hour": 9.5, "azimuth": 145.5, "elevation": 17.7, "minutes": 60, "day": "December 21"},
      {"hour": 10.5, "azimuth": 159, "elevation": 23, "minutes": 60, "day": "December 21"},
      {"hour": 11.5, "azimuth": 173.8, "elevation": 25.6, "minutes": 60, "day": "December 21"},
      {"hour": 12.5, "azimuth": 189.1, "elevation": 25.3, "minutes": 60, "day": "December 21"},
      {"hour": 13.5, "azimuth": 203.7, "elevation": 22.1, "minutes": 60, "day": "December 21"},
      {"hour": 14.5, "azimuth": 216.9, "elevation": 16.4, "minutes": 60, "day": "December 21"}
    ]}
  ],
  "compute": [{
    "type": "shade", "outputTableName": "park_shade",
    "layers": [{"id": "buildings", "dataRef": "tip_buildings", "type": "buildings", "objectIdProperty": "building_id"}],
    "sun": {"dataRef": "sun"},
    "receivers": {"dataRef": "tip_parks", "strategy": {"type": "cells", "spacing": 2}}
  }],
  "map": {"layerRefs": [
    {"dataRef": "park_shade", "getFnv": "shade_minutes", "title": "Minutes in shade, 9 AM to 3 PM", "legend": true},
    {"dataRef": "tip_buildings"}
  ]}
}
```

**The sun.** The table `sun` names has a row for each step, in the order of
time. It needs no shapes, so a plain table will do:

| Column | Holds |
|---|---|
| `azimuth` | Where the sun stands at the middle of the step, in degrees clockwise from north: 180 is south |
| `elevation` | How high it stands above the horizon, in degrees. At 0 or below it is down, and the step is neither shade nor sun |
| `minutes` | How long the step is |
| `day` | The day it is on, a text or a number |

**Sun Steps**, a third node of the [Shade package](../packages/curio.shade@1/README.md),
makes this table for a place, over the days and hours you pick. A column with
another name is named in `sun`, as in `{"dataRef": "sun", "day": "date"}`.

**What to measure.** `receivers` names a table, and `strategy` how its rows are
measured. `spacing` is in meters:

| `strategy` | Measures | The new table |
|---|---|---|
| `{"type": "cells", "spacing": 2}` | The open ground of areas, in squares | A raster |
| `{"type": "inside", "spacing": 2}` | The same squares, area by area | The areas, each with the mean of its squares |
| `{"type": "along", "spacing": 5}` | Lines, in pieces no longer than that | The lines |
| `{"type": "points"}` | Points, at their own height | The points |
| `{"type": "surfaces", "spacing": 5}` | The walls and roofs of buildings | A row for each building. `"objectIdProperty": "building_id"`, beside `strategy`, names the column of their ids |

A point faces up, unless `normal` in its `strategy` names a column of the way
it faces, such as the `normal` of a window (see
[Windows and clusters passes](#windows-and-clusters-passes)): it is then in
shade while the sun is behind it.

**What it gives.** Each row of the new table has these columns, also at the top
of the rows the node hands on, `shade_minutes` beside `compute.shade_minutes`:

- `shade_minutes`, the minutes in shade a day, on average over the days;
- `longest_shade_minutes`, the longest shade without a break on any one day;
- `sun_minutes`, the other minutes the sun is up;
- `shade_share`, the part of the time the sun is up that is in shade, from 0
  to 1;
- `open_ground`, the square meters measured of an area, or `faces`, those of a
  building's walls and roofs.

A raster has a band named after each measure, `shade_minutes` and
`longest_shade_minutes` unless the pass lists other `measures`. A map colors it
by one, `"getFnv": "shade_minutes"`, and a Python node finds the names in the
`descriptions` of its `rasterio` dataset.

- `"by": "month"` measures the steps of each month apart, or of each value of
  any other column of the sun's table, such as an hour. A raster gets a band for
  each (`shade_minutes_7`), and any other table a row for each place and value.
  Those rows have no shape, since they would lie over one another: a chart, or a
  plot of the same node, draws them, and a map does not, which the node says.
- `"aggregation": {"type": "casters"}`, with `inside`, tells who casts the
  shade: a row for each building that shades the areas, the most first, with its
  `shade_minutes`, the `shade_area` it covers in square meters and its `share`
  of all the shade there. Where several buildings stand between a place and the
  sun, each counts, or with `"rule": "nearest"` the first one alone.
- `objectIdProperty` on a layer names the column of a building's id: rows that
  share one are the pieces of one building. Without it, or with an empty text,
  each row is a building of its own.
- `heightScale` on a layer changes its buildings' heights: `2` is twice as tall.
- `tolerance` in `sun` counts directions of the sun that are that close, in
  degrees, as one. A year of steps has thousands: within 2 degrees a place is
  about 2 minutes a day off. Each row says the tolerance it was measured with,
  `sun_tolerance`, so compare only results of the same one.
- In `buildings` layers, a piece with no height stands 6 m tall.

The pass measures in meters whatever its tables come in:

- Each can be in any coordinate system that has a code, in degrees, in meters or
  in feet, whatever the others are in. The node says what to do about one Curio
  does not know.
- A raster's cells are square in the zone of UTM of the areas. A map of it opens
  in that zone, in the node that measured it and in the next one. When the
  document's own [`workspaces`](#workspaces) puts the map in another system, the
  node fails and says which one to write.
- Autark clips none of the tables such a node reads, nor the files its own
  `data` loads, so a tower outside the areas still shades them. A node that only
  loads data clips every table to its first (see [Its input](#its-input)): load
  first one that reaches over every building whose shade can fall on the areas.
- The node fails, and says why, when it does not have a table the pass names,
  when none of its layers has a building, and when the sun's table is empty, is
  out of the order of time or never has the sun up. A compute step also fails
  when buildings stand on all the ground of its areas, or when its areas are the
  buildings themselves.
- A layer drawn in a [Map Editor](#the-map-editor-node) is measured only when the
  document names it, by its tag. A compute step that measured the table beside
  one says so.

A compute step that only measures hands on its new table alone when it drops
the others once the pass has run:
`{"type": "drop", "dataRef": "input_0", "after": "compute"}` (see
[after](#after)). Of an input that brings several layers, such a drop takes them
all.

### Windows and clusters passes

A pass with `"type": "windows"` places the windows of a buildings table in a
new table, `outputTableName`, one point a window: `floors` rows of them up
each facade, where a render pass's `building-windows` viewpoints stand, or as
many rows as `rowHeight`, in meters, fits best into each. A pass
with `"type": "clusters"` writes each row's cluster in
`compute.<outputColumnName>`: rows whose geometries touch, directly or through
other rows, share one, numbered from 0 in the order of each cluster's first
row, and a row without a geometry is in none. It writes into its table, or
into a new one, `outputTableName`.

```json
{
  "compute": [
    {"type": "windows", "dataRef": "table_osm_buildings", "floors": 4, "outputTableName": "windows"},
    {"type": "clusters", "dataRef": "table_osm_buildings", "outputColumnName": "block", "outputTableName": "blocks"}
  ],
  "map": {"layerRefs": [{"dataRef": "blocks", "getFnv": "compute.block"}, {"dataRef": "windows"}]}
}
```

- Each window's properties name its building, `sourceFeatureIndex`, its floor,
  `floorIndex`, from 0 at the bottom, the way it faces, `normal`, and its size.
  `columns` lists columns of the building each of its windows carries too, and
  `indexColumnName` names one that numbers the windows from 0. The windows
  table is drawn and handed on as points, unless `layerType` says another.
- A map layer with `"layerType": "windows"` draws the table upright on the
  walls, each window at its own size and in its value's color, with a roof over
  them. `replaces` names a column the windows and the map's buildings share,
  such as one `columns` carried, and those buildings are hidden. A double-click
  picks the window under it, and one on a roof clears the picks. The roofs need
  the five columns that name each window's wall, `sourceFeatureIndex`,
  `geometryIndex`, `polygonIndex`, `ringIndex` and `edgeIndex`: a node between
  the pass and the map keeps them too, or the buildings are drawn hollow:

  ```json
  {
    "compute": [{"type": "windows", "dataRef": "city", "rowHeight": 3.5, "columns": ["building_id"],
                 "outputTableName": "facades"}],
    "map": {"layerRefs": [{"dataRef": "city"}, {"dataRef": "facades", "layerType": "windows",
                                                "replaces": "building_id", "isPick": true, "getFnv": "floorIndex"}]}
  }
  ```
- A compute step hands both tables on after the tables it holds, the cluster
  ids also as a column of their own, `block` beside `compute.block`.

### writeBack

A pass of any type with `"writeBack": true` also keeps the table it writes in
autk-db, the node's database: its `outputTableName`, or its own table in
place. The sources that run after compute read it there (see
[after](#after)). Later passes, the map and the plot read the pass's table as
they do without it.

- autk-db keeps every row of it, each coordinate on the workspace's precision
  grid.
- `writeBack` on a pass over a raster, or on a new table whose layer type is
  not known, fails the node: set the pass's `layerType`.
- A table a pass changes in place and keeps in autk-db is read row by row,
  `osmElements` or not (see [OpenStreetMap elements](#openstreetmap-elements)).

### after

A source with `"after": "compute"` runs once every pass has run, after the
sources without it, in the order of `data`, wherever it stands there. It reads
what the passes kept in autk-db with `writeBack`: a join or a heatmap of a
pass's table, a SQL query of it, an update or a drop. Every type of source
takes it. This one counts the buildings of each block a clusters pass finds:

```json
{
  "data": [
    {"type": "sql", "outputTableName": "block_sizes", "after": "compute",
     "query": "SELECT CAST(properties->'compute'->>'block' AS INTEGER) AS block, CAST(count(*) AS INTEGER) AS buildings FROM blocks GROUP BY block ORDER BY buildings DESC LIMIT 10"}
  ],
  "compute": [{"type": "clusters", "dataRef": "table_osm_buildings", "outputColumnName": "block",
               "outputTableName": "blocks", "writeBack": true}],
  "plot": {"dataRef": "block_sizes", "mark": "bar", "axis": ["block", "buildings"]}
}
```

- A source after compute that reads a table a pass writes without `writeBack`
  fails the node before anything runs, and the error names the source and the
  pass. So does an `after` other than `"compute"`.
- A join's or a heatmap's `groupBy` reads a pass's column by its path,
  `{"column": "compute.block", "aggregateFn": "max"}`, and a layer's `getFnv`
  names what a join wrote of it, `"sjoin.max.blocks.compute.block"`.
- A node whose document has no compute pass runs its sources after compute
  after its other sources, and hands their tables on with the others.
- A compute step hands on the tables its sources after compute make after the
  tables it holds and the tables its passes write, a table one of them changes
  as it left it, and none they drop.
- A node that draws a map or a plot hands them on in the same order, as a
  compute step does.

### Layer titles and colors

A `layerRef`'s `title` names its layer in the legend. Without one, the legend
reads the layer's table: `input_0` for the node's input, `table_osm_roads` for
a table the document loads. Two layers of one map cannot have the same title.

```json
{
  "map": {
    "layerRefs": [
      {
        "dataRef": "input_0",
        "title": "Building height (m)",
        "getFnv": "height",
        "getFnvType": "quantitative",
        "colorMapInterpolator": "interpolateViridis"
      }
    ]
  }
}
```

A layer can also be drawn in one `color` (`"#d62728"`), with no legend. A
line layer takes a `width` in the map's planar units, about three quarters of
a meter on the ground at Chicago, and a polygon layer a `stroke` color, or
`"stroke": false` for no outline. A points layer takes a `pointSize`, the
radius of each point in meters on the ground: `"pointSize": 2` draws each
point as a disc 4 m across, where without it a point is a disc 64 planar units
in radius, about 96 m across at Chicago. With `"pointSizeUnits": "planar"`,
`pointSize` is in the map's planar units. A raster layer takes
`colorMapReverse` to run its scheme from its highest value to its lowest,
`colorMapCenter` to put a value at the middle of its scheme, and
`transferFunction` for how opaque its cells are; every cell with a value is
opaque unless it says otherwise. A
layer colored by a number takes `colorMapRange`, `[low, high]`, to color from
`low` to `high` instead of from its own lowest value to its highest, so maps
that set the same range color a value alike.

A map draws its layers as its document writes them. To draw a layer in the
color of the scenario box its input comes from, write that input's scenario
chip as its color, which its tag under **Scenarios** above the spec drags in
([Scenario colors and order](#scenario-colors-and-order)):

```json
{"dataRef": "[!! input_1 !!]", "width": 80, "title": "Fastest route", "color": "[!! scenario input_1 !!]"}
```

The chip writes the box's color, and for an input from no box a gray of its
own. A box recolored gives the layer its new color on the map's next run.

### Layer types, widths, legend, hidden and picked features

```json
{
  "map": {
    "layerRefs": [
      {"dataRef": "segments", "layerType": "roads", "widthBy": "lane_width"},
      {"dataRef": "parcels", "getFnv": "value", "legend": true, "skippedComps": [2, 5]},
      {"dataRef": "sites", "isPick": true, "pickedComps": [0, 4]},
      {"dataRef": "table_osm_buildings", "buildingsZeroHeight": true}
    ]
  }
}
```

- `layerType` draws a layer's table as another type of its kind of geometry:
  polygons as `polygons`, `surface`, `parks`, `water` or `buildings`, lines as
  `polylines` or `roads`. A type of another kind of geometry fails the node.
  The map draws `surface`, `parks`, `water` and `roads` layers below its other
  layers.
- `widthBy` is the path to each line's own width in a roads layer, in the
  map's planar units. A line without a positive number there keeps its kind of
  road's width. A layer sets `width` or `widthBy`, not both, and a polylines
  layer takes no `widthBy`: draw its table as roads.
- `widthScale` multiplies the widths a roads layer gives each kind of road:
  `2` draws them twice as wide. A layer with it takes no `width` and no
  `widthBy`.
- `"legend": true` puts the layer's color scale in the map's legend, which
  otherwise shows the last layer colored by value. One layer of a map sets it,
  a layer colored by value or a raster, on a map that shows its legend. A Map
  Editor node's edit that draws the map again keeps the legend on the layer it
  showed.
- `skippedComps` hides features of the layer, by their positions among those
  it draws, from 0. A Map Editor node's drawing tools hide the feature they
  draw too, and show it again when they stop, on a layer of points as on any
  other.
- `pickedComps` draws features as picked as the map opens, in the map's
  highlight color, by their positions; the layer sets `"isPick": true`. They
  stay lit until a selection reaches the node, from its input or over an
  interaction edge, which takes their place, and are lit again when it
  clears. They reach no other node.
- `"buildingsZeroHeight": true` draws each part of a buildings layer that has
  no height at a random 3 to 7 floors, 10.2 to 23.8 m, drawn again at each
  run, and the node's compute passes read no height for such a part, so a pass
  that requires one leaves it out. Without it, a part with no height is drawn
  6 m tall, and a pass reads it so.

### Map styles, colors and controls

A map's `style` names one of autk-map's styles, such as `light`, or gives the
nine colors of a style of its own, each `#rrggbb`: `background`, `surface`,
`parks`, `water`, `roads`, `buildings`, `points`, `polylines` and `polygons`.
`highlightColor` colors the features the map draws as picked, `#5dade2` by
default, and the drawing tools of a Map Editor node that edits it;
`invalidValueColor` colors the features whose value the map cannot color,
`#ffffff` by default. Each map has its own. A picked area is as see-through as
its layer's `opacity` makes it, up to one half. `"showUi": false` hides the
map's menu of layers and its legend, and an object sets each apart:
`{"legend": false}` hides the legend alone.

```json
{"map": {"style": "light", "highlightColor": "#ff7f0e", "showUi": false, "layerRefs": [{"dataRef": "input_0"}]}}
```

A map's `basemap` draws web map tiles under its layers, fetched as the view
moves. Its `source` is a preset, `esriWorldImagery` for aerial imagery,
`openStreetMap`, or `osmLight` and `osmDark`, OpenStreetMap's tiles muted
light or dark, or a source of your own: a `urlTemplate` and the `attribution`
its provider asks for. The attribution shows on the map, and each provider sets
its own terms of use. `opacity` runs from 0 to 1, and `title`, `Basemap` by
default, names the tiles in the map's menu of layers, where they can be hidden.
`"isPick": true` lets you select the tiles (see
[Select tiles on a map](#select-tiles-on-a-map)).

```json
{"map": {"basemap": {"source": "osmLight", "opacity": 0.8}, "layerRefs": [{"dataRef": "input_0"}]}}
```

A `urlTemplate` names a tile by its zoom, column and row, `{z}`, `{x}` and
`{y}`, or by its four edges in Web Mercator meters, `{bbox-epsg-3857}`, as a WMS
and an ArcGIS image service take them:

```json
{"map": {
  "basemap": {"source": {
    "urlTemplate": "https://maps.example.org/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=photo&STYLES=&CRS=EPSG:3857&BBOX={bbox-epsg-3857}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg",
    "attribution": "The city's aerial photo"
  }},
  "layerRefs": [{"dataRef": "input_0"}]
}}
```

### Large rasters as map tiles

A `basemap` also draws a large image of the node's input, such as the
orthophoto of a city, at its full resolution: Curio's server sends the map
tiles of the part a view shows, as the view moves. Its `urlTemplate` names the
input, `input_0` or its chip `[!! input_0 !!]`, where the address of a tile
service stands otherwise:

```json
{"map": {
  "basemap": {"source": {"urlTemplate": "input_0", "attribution": "Cook County"}, "title": "Orthophoto"},
  "layerRefs": [{"dataRef": "input_1", "getFnv": "width"}]
}}
```

The image lies under all the map's layers, and the map opens framed on both. To
draw the image alone, write `"layerRefs": []`; the **Mosaic Map** node of the
[Media package](../packages/curio.media@1/README.md) opens with that map
written. The input is one of:

- a raster a node returns, as a `rasterio` dataset;
- a GeoTIFF of the Data Catalog, from its Data Loading node;
- a raster collection of the Data Catalog, from its Data Loading node, or some
  of its rows, such as one year's from a Python node:
  `return input_0[input_0["year"] == 2022]`. The files its rows name, by their
  `dataset_id` and `file_id`, draw side by side as one image.

An endpoint of the Discovery Catalog, such as an aerial photo, draws by the same
form, straight from its service: see
[Map tiles from an endpoint](#map-tiles-from-an-endpoint).

**Colors.** The image draws the raster's red, green and blue bands, by the
colors its file names, else its first three. A raster of one or two bands draws
its first, in grays. Values from 0 to 255 draw as they are; in a raster that
holds others, the lowest draws black and the highest white. A cell with no
value is clear. In a file of four 8-bit bands, the fourth is read as an alpha
band unless the file says otherwise: of a photo whose fourth band is infrared,
return the first three.

**Credit.** The map shows the `attribution`. When it is `""`, the map shows the
credit the raster's file holds, or the source its collection was added from,
and *Imagery from this dataflow* when there is neither.

**First draw.** Curio prepares a large raster the first time a map draws it,
which takes seconds, or up to 5 minutes for the largest. Meanwhile the node
shows that it is running, and a dashboard's tile says *Computing...*. After that
the image opens at once, for everyone who draws the same file.

**Who sees it.** The image shows to everyone who opens the dataflow or, with the
map pinned, its dashboard. An editor's own collection shows there to the editor
alone until the dataflow's owner adds it to the dataflow. Anyone else sees the
map's other layers, and a message that says so.

**Limits.**

- A map draws one image this way.
- It is an image only: it has no color map or legend, and shows no value under
  the pointer, though you can [select its tiles](#select-tiles-on-a-map). Draw a
  raster you color by value as a layer (see [Its input](#its-input)).
- The bands drawn hold at most 6 GB uncompressed, such as 44,000 by 44,000
  cells of three 8-bit bands. Crop a larger raster, or keep fewer rows of a
  collection, in a node before the map.
- A collection draws up to 10,000 files, each north up and on Curio's machine
  (see [Collections](DATA-CATALOG.md#collections)). They share their CRS, cell
  size, bands, number type and no-data value. Each draws from its own file
  alone, so a mask kept in a file beside it, such as a `.msk`, is not read.
- A raster an Autark node makes, such as a heatmap, draws as a layer.

An image of up to 4096 by 4096 cells also draws as a layer in true color, with
`rgbBands` (see [GeoTIFF rasters](#geotiff-rasters)). Use that layer for an
image that goes between the map's other layers, or whose colors each mark a
class and need a legend.

### Map tiles from an endpoint

A `basemap` also draws an endpoint of the Discovery Catalog, such as the aerial
photo of a city ([Request sources](DISCOVERY-CATALOG.md#request-sources)). Add
the endpoint to your Data Catalog. In the dataflow, open **Data Catalog** in the
top bar and click **Add to project** on it, then drag it from the left panel's
**Data Catalog** onto the canvas for a Data Loading node that loads it. Connect
an Autark node, which starts with this document:

```json
{"map": {
  "basemap": {
    "source": {"urlTemplate": "input_0", "attribution": ""},
    "isPick": true,
    "pickZoom": 19
  },
  "layerRefs": []
}}
```

The map streams the tiles in view straight from the endpoint's service, in the
browser of whoever opens it. It opens on its layers and the tiles selected on it
(see [Select tiles on a map](#select-tiles-on-a-map)), or on the whole photo when
it has neither. When the `attribution` is `""`, it shows the credit the photo's
publisher asks for. Where the service gives no tile, the map shows a gap, and it
asks again for the tiles in view after a timeout or a server error. A map draws
one endpoint this way.

To draw the photo on a map that does not have it as an input, open its details in
the Data Catalog, copy its **Address for maps**, and write it as the map's
`urlTemplate`, with the `attribution` its publisher asks for and the photo's
**Zooms** as the source's `minZoom` and `maxZoom`.

Once the owner of the dataflow has added the endpoint to it with **Add to
project**, everyone who may open the dataflow sees the photo. With the map
pinned, everyone who opens the dashboard does.

### Select tiles on a map

`"isPick": true` on a map's `basemap` lets you select its tiles, so that a node
reads only the part of a photo you select. A photo's map starts with it (see
[Map tiles from an endpoint](#map-tiles-from-an-endpoint)), and any `basemap`
takes it. `pickZoom` is the zoom of the tiles you select, the image's finest
zoom when you leave it out.

- **Select.** A double-click selects every tile of `pickZoom` inside the tile
  the map draws under the pointer, and the map marks them in its
  `highlightColor`. When some of them are selected already, it selects the
  rest. When all of them are, it drops them.
- **Large areas.** Select from farther out, then zoom in and add or drop single
  tiles. From more than ten zooms farther out than `pickZoom`, a double-click
  changes nothing.
- **Clear.** Switch **Click** off for the tiles in the map's menu of layers. One
  layer of a map has **Click** at a time, so giving it to another layer clears
  the tiles too.
- **Layers over the photo.** Draw a result, such as the sidewalks found in the
  photo, as a layer without `isPick`. A layer with `"isPick": true`, or the
  layer a plot is linked to, takes the double-clicks in place of the tiles.

A node's code gets the selected tiles from a [selection tag](#selection-tags).
In the **Widgets** tab of the node that loads them, click **Add selection** and
pick the map, which may still be undrawn. The form identifies the tiles by
`tile_id` and names the tag `tiles`. Then put the tag after `tiles=`:

```python
return curio_load_tiles(input_0, tiles=[!! selection tiles !!])
```

Tile2Net's nodes, **Extract Sidewalks** and **Screen Tiles**
([MODEL-CATALOG.md](MODEL-CATALOG.md)), start with such a line: put the tag in
place of its `None`.

`curio_load_tiles` returns one row per tile of the photo in `input_0`, with the
tile's id, its outline and the path of its image. A tile's id is its zoom, its
column from the west and its row from the north, such as `19/134528/194864`.

Selecting starts no run. It marks the nodes that read the selection as needing
one, so select all your tiles first, then run the node. The tag's tiles are
saved with the dataflow. They show on the map again when it is drawn again and
when the dataflow is opened, and Run All, a run on the server and the dashboard
read them.

A tag holds at most 10,000 tiles. A larger selection shows on the map until the
map is drawn again, and a run that reads it stops with a message that says how
many it holds.

In a node of several views, give the map an `id` and add the tag to that view.
A tag on the whole node holds the newest selection of any of its views.

Tiles cannot be selected on a map with [terrain](#terrain). The node draws no
map, and its error says to take out `terrain`, or `isPick` from the `basemap`.

### Regions, trips and buildings

A map's `regions` are named areas drawn on the map, each with a `name` no
other region has, a `color` and a `ring` of `[longitude, latitude]` points in
degrees, the last equal to the first.

`flowData` draws the trips of a table that start or end in a region, as points
at their origins and destinations, in two layers of their own, `flow-origins`
and `flow-destinations`. The table is one the document loads or one of the
node's input, such as a DataFrame a Python node returns, which needs no
geometry; trips from a table a compute pass writes do not run. `origin` and
`destination` name the columns of each trip's `[longitude, latitude]`, in
degrees. The map draws the first `limit` of those trips, 2500 by default.

`flows` draws arrows between the regions. Each has a `name` no region or other
flow has, a `color`, the names of the region it leaves and the one it enters
(`from` and `to`), and the points its arrow starts and ends at (`a` and `b`),
each a `[longitude, latitude]`. With `flows`, `flowData` draws only the trips
that start in a flow's `from` region and end in its `to` region.

The map's own editor of regions (`"showUi": {"selection": true}`) and a trip
summary's charts (`tripSummary`) do not run.

```json
{
  "data": [{"type": "csv", "outputTableName": "trips", "csvFileUrl": "data/trips.csv"}],
  "map": {
    "regions": [
      {"name": "West", "color": "#126a82",
       "ring": [[-87.64, 41.875], [-87.63, 41.875], [-87.63, 41.885], [-87.64, 41.885], [-87.64, 41.875]]},
      {"name": "East", "color": "#ad501f",
       "ring": [[-87.62, 41.875], [-87.61, 41.875], [-87.61, 41.885], [-87.62, 41.885], [-87.62, 41.875]]}
    ],
    "flows": [
      {"name": "West to east", "color": "#d4148c", "from": "West", "to": "East",
       "a": [-87.635, 41.88], "b": [-87.615, 41.88]}
    ],
    "flowData": {"dataRef": "trips", "origin": ["ox", "oy"], "destination": ["dx", "dy"]},
    "layerRefs": [{"dataRef": "input_0"}]
  }
}
```

`buildingAnalysis` measures the buildings you pick by double-click on a
`buildings` layer with `"isPick": true`, which its `buildings` names by the
layer's `title`, else its `dataRef`. `visibility` colors every other building
by the share of the views from the picked one, up its height, that see it.
`viewScore` draws the picked building's windows, on 10 floors, colored by what
each sees of the sky and of the `parks` and `water` layers it names. `summary`
names each building and its height as the pointer rests on it.

```json
{"map": {"buildingAnalysis": {"type": "visibility", "buildings": "Towers"},
         "layerRefs": [{"dataRef": "input_0", "title": "Towers", "layerType": "buildings", "isPick": true}]}}
```

### Plot marks, rows and scales

A plot's `mark` is `bar`, `scatter`, `line`, `table`, `heatmatrix`,
`parallel-coordinates`, `hexbin`, `boxplot`, `bubble`, `density`, `pie` or
`donut`. `filter` keeps the rows that meet every condition it lists, such as
`{"attribute": "kind", "op": "==", "value": "rail"}`, before the plot's
transform runs. `series` names a column whose values each draw a series of a
scatter, bubble or bar plot without a `transform`, or of a line plot of a
`reduce-series` transform, on the same axes, each series in a color of its
own: a plot with it takes no `color`. `topK` keeps the `k` bars or slices of
highest value of a bar, pie or donut plot without `series`. `scales` sets an
axis's domain in place of the one its rows give, and `annotations` draws
reference lines and points, with their labels, over a bar, scatter, bubble or
line plot. A table's `columnFormats` gives columns of its `axis` a d3-format
specifier each.

An entry of the `axis` of a `parallel-coordinates` plot or a `table` can be a
group of columns, every one whose name starts with a text, in the table's
order, each titled by what follows it:
`"axis": ["view_id", {"startsWith": "change_", "except": ["ground"]}]`.
`except` leaves columns out by what follows the text. In parallel coordinates,
`domain` gives every axis of the group the same ends, such as `[0, 1]`.

```json
{
  "plot": {
    "dataRef": "rides", "mark": "bar", "axis": ["zone", "riders"],
    "filter": [{"attribute": "kind", "op": "==", "value": "rail"}],
    "scales": {"y": {"domain": [0, 200]}},
    "annotations": [{"id": "target", "type": "line", "y": 150, "label": "Target"}]
  }
}
```

### Plot colors, ticks, titles and selection

A plot colors its marks by the column `color` names. Numbers take
`colorMapInterpolator`'s scheme, `interpolateReds` by default, from the lowest
value to the highest, over `colorMapRange`, `[low, high]`, when it is given,
or between the percentiles `normalization` names, such as
`{"mode": "percentile", "lowerPercentile": 5, "upperPercentile": 95}`.
Categories take `categoricalColorMapInterpolator`'s scheme,
`schemeObservable10` by default, in the order of `colorMapDomain` when it is
given. `tickFormats` holds the d3-format specifiers of the x and y tick
labels, `axisLabels` the axes' titles in the order of `axis`, and `selection`
the rows drawn selected, by their positions among the rows the plot draws,
from 0; the map layers the plot links to light the same rows. A `density` plot
of groups, whose `axis` names the groups first, takes the titles of its values
and of its density, such as `["Riders", "Density"]`.

```json
{
  "plot": {
    "dataRef": "busy", "mark": "bar", "axis": ["zone", "riders"], "color": "riders",
    "colorMapInterpolator": "interpolateViridis", "colorMapRange": [0, 100],
    "tickFormats": [",d", ".1f"], "axisLabels": ["Zone", "Riders"], "selection": [3]
  }
}
```

A selection that reaches the node over an interaction edge takes the place of
`selection`, and with none the plot shows its `selection`.

`markColor` colors the marks no value colors, `#bfbfbf` by default, and
`highlightColor` the selected ones, `#5dade2` by default. A page holds one of
each for every Autark plot on it: each node's run sets them, back to the
defaults when its plots set none, and every plot draws in the last ones set.
Give every plot of a dataflow the same `markColor` and `highlightColor`, or
none. Two plots of one node that set different ones fail the node.

### The map's camera

A map's `camera` turns the view the map opens framed at, around the point it
looks at. `pitch` tilts the view from straight down, at least 0 and less than
90 degrees, and `bearing` turns it to face a compass heading, in degrees
clockwise from north, which is then up on the screen. A map whose `pitch` is
90, which would set its eye on the ground, does not run, and the node's error
says why. The eye stays as far from that point as the
framing put it, unless `zoom` sets the distance as a web map's zoom level sets
its scale: at the point the view looks at, each pixel of the map's height spans
what a pixel of a 256-pixel web map tile spans at that zoom, about 4.8 of the
map's planar units at zoom 15, 3.6 m on the ground in Chicago. Each step up
halves the distance, and a taller node shows more ground at the same zoom.
`center`, `[longitude, latitude]` in degrees, is the point the view looks at,
in place of the middle of the framed layers. `"fitBounds": true` frames the
map on its layers, as it opens without it; a camera with it and a `center`, a
`zoom` or a `route` does not run, and nor does one on a map with a `terrain`.

`motion` is a tour the map plays once it opens, from the view the rest of the
camera sets: steps one after another, each easing in and out over its
`seconds`. A `zoom` step's `amount` is in zoom levels, a `pitch` step's in
degrees of tilt, with a `pan` in planar units that moves the point the view
turns around toward the top of the view, and a `bearing` or `roll` step's in
degrees, clockwise. A drag, a scroll or a key on the map stops the tour, where
it is.

```json
{
  "map": {
    "camera": {
      "center": [-87.6298, 41.8781], "zoom": 15, "pitch": 50, "bearing": 30,
      "motion": [{"type": "bearing", "amount": 90, "seconds": 4}]
    },
    "layerRefs": [
      {"dataRef": "table_osm_buildings", "getFnv": "height", "getFnvType": "quantitative"}
    ]
  }
}
```

Pressing R on the map frames it, turns it by its camera and plays its tour
again. A map a Map Editor node feeds keeps the view you zoomed or panned to
when an edit draws it again, and plays no tour; a change to its `camera`, its
center, its tour or its route shows that camera's view and plays its tour, or
drives its route.

`route` drives along a street in place of every other field of the camera:
the eye follows `path`, two or more `[longitude, latitude]` points in driving
order, `eyeHeight` planar units above the ground, 12 by default, looking
`lookAhead` units ahead, 45 by default, over `driveSeconds`, 42 by default.
At its end it turns toward the middle of `bbox`, `[west, south, east, north]`
in degrees, the extent of the map's first layer by default, over
`turnSeconds`, 8 by default, and rises to an overview of that box, looking
north at its middle, over `riseSeconds`, 20 by default. A drag, a scroll or a
key on the map stops it. A map with a route and a `terrain` does not run.

```json
{
  "map": {
    "camera": {"route": {"path": [[-87.638, 41.878], [-87.63, 41.88], [-87.622, 41.882]],
                         "bbox": [-87.64, 41.876, -87.62, 41.884], "driveSeconds": 20}},
    "layerRefs": [{"dataRef": "input_0"}]
  }
}
```

`standAt` puts the eye at a row of a table, in place of every other field of
the camera: at the row's point, as high in meters as the point's third
coordinate, looking the way `direction` names, as a render pass's `direction`
does, without `turns`. `key` names a column and `picked` the value there of the
row to stand at, or a list, whose first value counts: with a
[selection tag](#selection-tags), `"picked": [!! selection views !!]`, a new run
of the map stands at the row you picked in a chart. Without `picked`, or with an
empty list, it stands at the first row.
`fov` is the angle the map's height spans, 45 degrees by default: with the
`fov` of a pass's `camera`, the square in the middle of the map is the picture
that pass counted. The mouse moves on from there, and R stands there again.
A value no row has, a point with no height and a map with a `terrain` fail the
node.

```json
{
  "map": {
    "camera": {"standAt": {"dataRef": "views", "key": "view_id", "picked": ["v12"],
                           "direction": {"bearing": "bearing", "pitch": "pitch"}, "fov": 60}},
    "layerRefs": [{"dataRef": "ground"}, {"dataRef": "city"}]
  }
}
```

### A lens

A map's `lens` is a rectangle that shows other layers than the map around it.
Drag it by its inside to move it, and by a side or a corner to resize it.
Escape puts it back while you drag. The layers with `"isLens": true` are drawn
inside it alone, over the layers below them, so you read a second variable in
its place. A drag runs nothing.

```json
{
  "layout": {"type": "horizontal", "gap": 8},
  "map": [
    {
      "id": "before", "lens": {"dataRef": "study_area"},
      "layerRefs": [{"dataRef": "input_0"}, {"dataRef": "input_1", "isLens": true}]
    },
    {"lens": "before", "layerRefs": [{"dataRef": "input_2"}, {"dataRef": "input_3", "isLens": true}]}
  ]
}
```

- **Where it starts.** `{"dataRef": "study_area"}` is the extent of a table,
  such as a region drawn in a Map Editor node, or a raster. No layer needs to
  draw the table. Connect it to any of the node's inputs: it cuts no layer, and
  the lens starts at the whole of it.
  `{"bbox": [west, south, east, north]}` is a box in degrees.
- **Where it stays.** The lens stays where you left it when the node runs
  again. When the place it starts at moves, as a region does that you edit, the
  lens goes there.
- **One lens on several maps.** The maps of a node share a lens when one of
  them has it and an `id`, and the `lens` of the others is that `id`. Drag it on
  any of them, and it moves on all.
- **Hidden.** `"isSkip": true` beside `dataRef` or `bbox` leaves out the lens
  and the layers in it, so a checkbox widget there hides it. The legend then
  shows the last layer outside the lens that is colored by value.

A raster, areas, lines and points can be in a lens. A layer of buildings or
windows cannot, since they stand up, and the node's error says so. Where a
raster has no value, the layers below it show through: put a plain area under
it, in the lens too, to tell the two apart. A table with no rows, or with no
shape in them, gives the map no lens, which the node says.

[Example 49](examples/49-x-weather-heavy-rain.md) has one lens on three maps.

### Marks along streets

A map layer with a `mark` draws marks in place of its table's rows: bars,
bristles, dashes, waves, grids and small charts along pieces of street, and
circles and rings at their corners (see [Street tables](#street-tables)). You
need not write one: seven nodes of the
[Street Marks package](../packages/curio.street-marks@1/README.md) hold such a
map, and their widgets fill it in.

```json
{"map": {"basemap": {"source": "osmLight"}, "layerRefs": [
  {"dataRef": "input_0", "title": "Labels", "color": "#54278f", "isPick": true,
   "mark": {"orientation": "perpendicular", "alignment": "left", "height": "labels"}},
  {"dataRef": "input_0", "title": "Calls", "color": "#e6550d", "isPick": true, "selectFields": ["piece_id"],
   "mark": {"method": "rect", "orientation": "perpendicular", "alignment": "right",
            "height": {"column": "calls", "range": [0, 22]}}}
]}}
```

- **Sizes** are in meters on the ground: a number, a column, or a column with a
  `domain` and the `range` its values become. A row with no value, or with 0,
  has no mark.
- **Colors** are those of any layer. `color` can also name a column.
- **Other layers.** Marks lie above them. A map that draws marks clips none of
  its tables, so the streets stay whole beside a city that is smaller.
- **Selections.** One layer takes the picks: the last with `"isPick": true`
  that draws a mark. A double-click on a mark selects its row, and the
  `selectFields` of its layer name the row to the linked views. A row selected
  in another view lights its marks in every layer.
- **Nothing to draw.** A layer whose mark names no column, as a widget left
  empty writes it, is left out. When a map draws no mark at all, the node says
  so.

Two layers of one table need a `title` each. The
[grammar's guide](https://autarkjs.org/grammar/) lists every kind of mark and
its keys.

### Terrain

A map's `terrain` raises its ground to the heights of a raster's band:
`{"dataRef": "elevation", "band": "band_1"}`, a raster of the map's workspace,
a `geotiff` the document loads or a raster of the node's input, its band by
id or label, the first band without one. The map's flat layers are draped
over the ground, its buildings stand on it, and a cell with no value lies at
height 0. The map opens fitted to the raster and turned by its `camera`;
pressing R fits and turns it again. A band that names none of a raster's
several bands fails the node, as a raster layer's `getFnv` does, and so does
`"isPick": true` on the map's `basemap` (see
[Select tiles on a map](#select-tiles-on-a-map)).

```json
{
  "data": [{"type": "geotiff", "outputTableName": "elevation", "geotiffFileUrl": "data/dem.tif"}],
  "map": {
    "terrain": {"dataRef": "elevation"},
    "camera": {"pitch": 60, "bearing": 30},
    "layerRefs": [{"dataRef": "input_0"}, {"dataRef": "elevation", "colorMapInterpolator": "interpolateYlGn"}]
  }
}
```

`{"tileSource": "awsTerrarium"}` raises the ground on elevation tiles instead,
the Terrarium tiles of AWS's open elevation data, in meters, fetched as the
view moves. Such a map is not fitted to its layers: it opens from high above
the middle of its first layer, turned by its `camera`, whose `zoom` brings it
as near as you want and whose `center` looks at another point. Pressing R fits
the ground the map has loaded in most detail, and turns it by its `camera`
again.

### GeoTIFF rasters

A `geotiff` source loads a raster from a GeoTIFF file. `geotiffFileUrl` is the
file's path from the folder Curio was started from, as a Python node opens a
file (`docs/examples/data/...` reads the example data Curio ships), or a URL.
With isolated node execution (`--deploy`, or `CURIO_ISOLATION=fork`), a path
reads only the example data Curio ships; any other file is read by its URL.
The file's first image is read, its bands named `band_1`, `band_2`, and so on,
and a cell holding the file's no-data value has no value. `coordinateFormat`
is the file's CRS, EPSG:4326 unless the source says otherwise. A file of more
than `maxRasterCells` cells, one million unless the source says otherwise, is
shrunk to fit: with `"resampleMethod": "nearest"` each cell keeps a value of
the file, and with `"bilinear"`, the default, neighboring cells are blended. A
rotated or sheared grid is refused.

```json
{
  "data": [
    {"type": "osm", "pbfFileUrl": "docs/examples/data/niteroi.osm.pbf", "outputTableName": "table_osm",
     "queryArea": {"geocodeArea": "Rio de Janeiro", "areas": ["Niterói"]},
     "autoLoadLayers": {"layers": ["parks"]}},
    {"type": "geotiff", "geotiffFileUrl": "docs/examples/data/niteroi_lst_verao_2001_2024.tif",
     "outputTableName": "lst", "resampleMethod": "nearest"}
  ],
  "map": {
    "layerRefs": [
      {"dataRef": "lst", "getFnv": "band_24", "colorMapInterpolator": "interpolateYlOrRd",
       "title": "Summer surface temperature, 2024 (°C)"},
      {"dataRef": "table_osm_parks", "color": "#2ca02c"}
    ]
  }
}
```

A map draws it as it draws any raster, by one band or in true color by three,
cell for cell, up to 4096 by 4096 cells and 8192 on a side; for a larger one,
the node says to give the source a lower `maxRasterCells`. To draw a larger
image at its full resolution, bring its file in on the node's input, and draw
that as map tiles (see [Large rasters as map tiles](#large-rasters-as-map-tiles)).

A layer's `rgbBands`, in place of `getFnv`, names three bands by id or label,
red, green and blue in that order, and the layer draws them as one true color
image, such as an aerial photo. Such a layer has no color scale: with a
`legend` or `"isColorMap": true` it does not run. An image whose colors each
mark a class, such as a land cover map, takes `colorMapDomain`, the classes,
and `colorMapCategoryColors`, the color of each in the image, in the same
order: the layer draws each class in its color, and its legend lists the
classes. Load such an image with `"resampleMethod": "nearest"`, since a shrunk
one blends neighboring classes into colors that match none of them.

```json
{
  "data": [
    {"type": "geotiff", "geotiffFileUrl": "data/aerial.tif", "coordinateFormat": "EPSG:32616",
     "outputTableName": "photo"},
    {"type": "geotiff", "geotiffFileUrl": "data/land_cover.tif", "coordinateFormat": "EPSG:32616",
     "outputTableName": "cover", "resampleMethod": "nearest"}
  ],
  "map": {
    "layerRefs": [
      {"dataRef": "photo", "rgbBands": ["band_1", "band_2", "band_3"]},
      {"dataRef": "cover", "rgbBands": ["band_1", "band_2", "band_3"], "legend": true,
       "colorMapDomain": ["water", "park", "road"],
       "colorMapCategoryColors": ["#1f78b4", "#33a02c", "#e31a1c"]}
    ]
  }
}
```

A node that only loads data hands it on after
its layers: an `Autark` node draws it by its table's name, and a Python node
receives it as a `rasterio` dataset in EPSG:3395, holding the file's cells
over the file's extent, where the map draws them. A Python node that opens the
file by its path reads it on the file's own grid. A GeoTIFF in a workspace is
loaded there and handed on with it, as a table is. A raster of the Data Catalog
comes in on the node's input, from its Data Loading node.

### Heatmaps

A `heatmap` source bins a table of the document's `data` into a grid over the
area the document loads. Each cell takes the rows of `joinDataRef` within
`near.distance` of its center. The distance is in the map's planar units
(EPSG:3395), as a line's `width` is: 200 reaches about 150 m on the ground in
Chicago or New York. It is measured to each row's center, or with
`"useCentroid": false` to the nearest point of its shape, so a long road
counts in every cell it passes near. `grid` sets the rows and columns.

Each `groupBy` entry is a band, labelled `<aggregateFn>_<table>`:

- `count` counts the rows, and `weighted` adds 1 / (distance + 1) for each,
  so a row near the center weighs more; both take `"column": "*"`;
- `sum`, `avg`, `min` and `max` aggregate the rows' `column`, such as
  `{"column": "db", "aggregateFn": "avg"}`, over the rows that have a value
  in it.

Every entry names its `aggregateFn`: an entry without one fails the node, and
the error names the heatmap and the column. An entry with `"normalize": true`
rescales its band from 0 at its least cell to 1 at its greatest, and its label
ends in `_norm`. Bands of one aggregate over different columns each name their
column too, such as `avg_<table>_db` and `avg_<table>_peak`, so every label
names one band. A cell no row reaches holds 0 in every band, and so does a
`sum`, `avg`, `min` or `max` band in a cell whose rows have no value in its
column. A heatmap without `groupBy` has one band, `count_<table>`, which counts
the rows near each cell. `smoothingSigma`, up to 32, then blurs each band by a
Gaussian whose standard deviation is that many cells, spreading each cell's
value over the cells around it.

The table a heatmap bins is one its `data` section loads before it, into the
heatmap's own workspace, or a table of the node's input, such as the points a
Python node returns, `"joinDataRef": "input_0"`, which the node loads there
(see [Its input](#its-input)). A heatmap of any other table fails the node
with an error that names it, by its key (`<workspace>/<table>`) in another
workspace than the default. A heatmap in a workspace is handed on with it, as
a table is.

```json
{
  "data": [
    {"type": "osm", "pbfFileUrl": "docs/examples/data/lower_mnt.osm.pbf", "outputTableName": "tip",
     "queryArea": {"bbox": [-74.0194, 40.7, -74.0085, 40.7085]},
     "autoLoadLayers": {"layers": ["surface", "parks", "roads"]}},
    {"type": "heatmap", "joinDataRef": "tip_parks", "outputTableName": "park_access",
     "near": {"distance": 200, "useCentroid": false}, "grid": {"rows": 30, "columns": 30},
     "groupBy": [{"column": "*", "aggregateFn": "count"}]}
  ],
  "map": {
    "layerRefs": [
      {"dataRef": "tip_roads"},
      {"dataRef": "park_access", "getFnv": "count.tip_parks", "title": "Parks within about 150 m", "opacity": 0.6, "legend": true}
    ]
  }
}
```

A heatmap is a raster. A map draws it as it draws any raster, by one band:
`"getFnv": "band_1"`, or its label written with dots for its underscores, such
as `"count.tip_parks"` for `count_tip_parks`. Every cell is drawn opaque unless
the layer writes an `opacity` or a `transferFunction`. A node that only loads
data hands its heatmaps on after its layers: an `Autark` node draws one by its
table's name, and a Python node receives it as a `rasterio` dataset on the
same grid, in the list of the node's tables, each band described by its label
(`count_tip_parks`). In either, a layer chip names it by its table's name,
`[!! input_0:park_access !!]`.

### Street tables

Three sources work on streets: lines, such as the roads of an OpenStreetMap
load or those a Python node returns. Their lengths are in meters on the ground.
**Cut Streets**, **Add Nearby** and **Street Corners**, three nodes of the
[Street Marks package](../packages/curio.street-marks@1/README.md), hold one
each.

- `streets` cuts the lines of its `dataRef` into pieces, a new table
  `outputTableName`, where two streets meet. `"at": "bends"` cuts them at each
  of their own points too, and a `density`, a number or a column, into so many
  pieces for each 200 m. `"middle": 0.6` keeps the pieces to the middle of each
  block. A piece has the columns of its street, a `piece_id`, a `street_id`,
  its `bearing` and its `length`.
- `nearby` adds up what lies near each row of its `dataRef`, and writes it
  there. Of the points of `joinDataRef` within `distance`, or of the `nearest`
  few, it takes the `sum`, `mean`, `min` or `max` of the columns you list, each
  under its own name. One of these four has to name a column. It measures from
  the middle of a street, or with `"around": "street"` from all of it.
- `corners` makes a point for each corner where pieces meet, a new table
  `outputTableName`, with how many `pieces` meet there and the `mean` of the
  columns you list. It needs pieces as long as their block, cut with no
  `middle`.

```json
{
  "data": [
    {"type": "streets", "dataRef": "input_0", "outputTableName": "pieces"},
    {"type": "nearby", "dataRef": "pieces", "joinDataRef": "input_1", "distance": 20, "around": "street", "sum": ["calls"]},
    {"type": "corners", "dataRef": "pieces", "outputTableName": "corners", "mean": ["calls"]}
  ]
}
```

In a list of columns, `2020_*` is every column with numbers whose name starts
with `2020_`.

### SQL, updates and drops

A `sql` source saves the rows of its `query` as a new table, `outputTableName`:
a `SELECT`, or a `WITH` query that ends in one, in DuckDB's SQL, over the
tables loaded before it in its workspace. A query in which `insert`, `update`,
`delete`, `create`, `alter`, `drop`, `truncate` or `replace` appears as a
word, even inside a string, does not run. Without `layerType`, the new table is
rows with no geometry. With it, the new table is a layer of that type, its
geometry the column named `geometry`; a layer's columns are its `properties`,
read as JSON, and its `geometry`, so over a layer `zones` a `geojson` source
loads:

```json
{"type": "sql", "outputTableName": "busy", "layerType": "polygons",
 "query": "SELECT properties->>'zone' AS zone, geometry FROM zones WHERE CAST(properties->>'riders' AS INTEGER) > 5"}
```

An `update` source changes a table loaded before it. `"strategy": "replace"`
swaps every row for the rows it gives, and `"strategy": "update"` changes the
rows whose `idColumn` value a given row has: a column such as `month`, or a
layer's property as `properties.zone`. Its rows go in `jsonObject` for a table
without geometry and in `geojsonObject` for a layer, in the workspace's CRS. A
`drop` source removes the table its `dataRef` names: the sources, passes, maps
and plots after it do not find it, and the node does not hand it on. An
`update` or a `drop` that fails fails the node.

```json
{
  "data": [
    {"type": "csv", "outputTableName": "sales", "csvObject": [["month", "total"], ["Jan", 3], ["Feb", 5]]},
    {"type": "update", "dataRef": "sales", "strategy": "update", "idColumn": "month",
     "jsonObject": [{"month": "Jan", "total": 4}]},
    {"type": "sql", "outputTableName": "months", "query": "SELECT month, total FROM sales ORDER BY month"},
    {"type": "drop", "dataRef": "sales"}
  ]
}
```

This node hands on `months` alone: Feb with 5, then Jan with 4.

### OpenStreetMap tag sets

An `osm` source takes up to 8 `tagSets`: features chosen by their tags, read
from the Overpass API or from the extract its `pbfFileUrl` names, each set a
table of its own, `<outputTableName>_<name>_<type>`, cut to the area. A set's
`type` is `points`, `polylines` or `polygons`, and a feature is in it when it
has any one of its `tags`, each a `key` with the `value` it must have, or with
any value when it gives none. A set that matches nothing in the area makes no
table.

```json
{"type": "osm", "outputTableName": "downtown", "queryArea": {"bbox": [-74.0125, 40.705, -74.008, 40.7085]},
 "tagSets": [{"name": "cafes", "type": "points", "tags": [{"key": "amenity", "value": "cafe"}]}]}
```

This source makes `downtown_cafes_points`. A browser keeps the Overpass API's
answer for an area for 24 hours, and `"forceRefresh": true` asks the API
again; a source with `pbfFileUrl` reads its file each time. `autoLoadLayers`
takes `coordinateFormat`, the CRS of the OpenStreetMap data's coordinates:
EPSG:4326 by default, the degrees the Overpass API and OpenStreetMap's
extracts give.

### OpenStreetMap elements

A map layer or a plot with `"osmElements": true` reads an OpenStreetMap layer
table the document's own `osm` source loads as one feature per OpenStreetMap
element it was built from, each with the element's tags, `osm_type` and
`osm_id` (and `building_id` in a buildings table) as its properties. A table
of the node's input, a surface, a table an `update` changed and a table a
compute pass changes in place and keeps in autk-db (`writeBack`) are read row
by row. Every view of the node that reads one table writes `osmElements` alike: a
document where one view of a table writes it and another does not, does not
run, and the node's error names the table. Nor does a document whose view
reads a table as elements while a compute pass changes that table in place
without `writeBack`: the node's error names the table and the pass.

### The starter document

A newly dropped `Autark` node opens **empty**, like a `Vega-Lite` node, and
fills itself the same way: when an input arrives, and only while the editor is
still empty, it fills with a complete starter document. It never overwrites
anything you have typed or anything written into the node for you, and it
never runs the node. The map draws it when you run the node, alone or with
**Run All**, and the first time you run a node it feeds, which you may do before
the starter shows. A dataflow you open again draws the starter from the node's
input, as it draws a document you wrote. Columns are classified as for the
Vega-Lite starter.

The first matching rule wins:

| the input has | you get |
|---|---|
| a photo its service gives as map tiles: a layer of one row whose `ext` is `tiles` | a map of that photo: a basemap that names the input, with its tiles to select (see [Select tiles on a map](#select-tiles-on-a-map)). The input's other layers lie over it, drawn as the rules below say. Of several photos, the first |
| two or more layers with geometry | a map with one layer per table |
| one layer with a quantitative column | a map coloured by the first quantitative column, `interpolateViridis`, its legend titled with the column |
| one layer with a nominal column | a map coloured by the first nominal column, `schemeTableau10`, its legend titled with the column |
| one layer with geometry only | a plain map |
| no geometry, or only rasters | the editor stays empty |

## Spatial Join node

The `Spatial Join` node pairs the rows of two GeoDataFrames whose shapes meet.
It has two input circles: **input_0**, the upper one, and **input_1**, the
lower one. input_0 is the left side of the join and input_1 the right, each
by its circle, whatever order they arrive in. Either circle takes points,
lines or polygons, and one node can feed both.

It opens on its two controls, **Operation** and **Output**. Its code, on the
Code tab, is the call they set:

```python
from spatial_join import spatial_join

return spatial_join(input_0, input_1, operation=[!! operation !!], output=[!! output !!])
```

`spatial_join` is a function of the built-in package, listed under
**Functions** above the code of every built-in Python node. Run this node, Run
All, a run on the server and a dashboard's runs all join. **Operation** pairs
each input_0 row with the input_1 rows it meets. A point on an edge follows
[shapely](https://shapely.readthedocs.io/)'s rule for each:

| Operation | Pairs input_0's shape with input_1's when | A point on a polygon's edge |
|---|---|---|
| intersects (the default) | they share at least one point | pairs |
| within | input_0's lies inside input_1's | does not pair |
| contains | input_0's holds input_1's | is not contained |
| touches | they meet only along their edges | pairs |
| overlaps | two shapes of one kind share part of themselves, and neither holds the other | |
| crosses | a line runs through the other shape, partly inside and partly outside it | |
| nearest | input_1's is the closest to input_0's, ties included | |

**Output** is one of:
- **pairs**, the default: one row per pair, input_0's row and shape, with
  input_1's columns added. A column whose name input_0 already has comes in as
  `<column>_right`. A row with no pair is left out. `nearest` also adds
  `distance`, in meters.
- **counts**: input_1's rows, each with `point_count`, the number of input_0
  rows paired with it.

The node prints how many rows it paired, such as *359 pairs: 359 of 359
input_0 rows matched.* When an operation can never match the shapes given,
such as polygons within points, it prints that too and names the operation or
the swap that would. Example 25 runs every operation, one flow each
([Spatial Join operations](examples/25-spatial-join-operations.md)). A join
saved before it had code opens with its code and its saved operation and
output in its two controls.

## Rasters

The **Raster Calculator** works on rasters: a `rasterio` dataset from a Python
node or the Data Catalog, or a raster an Autark node hands on. It is a node of
Rasterization (`curio.rasterization@1`), a package that ships with Curio: once the
package is in the dataflow (**Add to project** in the Node Catalog drawer), the
node is under **Rasterization** in the Tools panel's **Node Catalog** dropdown.
It is a Python node whose code is written for it when it
is dropped: input_0 minus input_1, with its other operations listed above it,
statistics among them. Return another call to change what it does. Connect the
rasters to its input circles, in order. The code imports the operations from
the package:

```python
from scout_rasters.raster_algebra import raster_calculate, raster_statistics

return raster_calculate("subtract", [input_0, input_1], output_file=curio_output_file)
```

A Python node of no package has no raster operations, so a raster step is a
Raster Calculator node. A node of another package uses them when its package
names Rasterization in `dependencies.packages` (see the
[package's README](../packages/curio.rasterization@1/README.md#raster-math-in-another-package)).

**Cell by cell**, an operation over rasters on one grid gives a raster, which
`output_file=curio_output_file` writes where the node writes its files:

| operation | result |
|---|---|
| `raster_calculate("add", [input_0, input_1], output_file=curio_output_file)` | input_0 plus input_1 |
| `raster_calculate("subtract", [input_0, input_1], output_file=curio_output_file)` | input_0 minus input_1 |
| `raster_calculate("multiply", [input_0, input_1], output_file=curio_output_file)` | input_0 times input_1 |
| `raster_calculate("divide", [input_0, input_1], output_file=curio_output_file)` | input_0 over input_1; a cell divided by 0 has no value |
| `raster_calculate("choose", [input_0, input_1, input_2], codes=[21, 31], output_file=curio_output_file)` | input_1 where input_0's class is one of the codes, input_2 elsewhere |
| `raster_calculate("subtract", [input_1, input_0], absolute=True, output_file=curio_output_file)` | the size of input_1 minus input_0: how much each cell changed, 0 where it did not |

- `absolute=True` gives the size of any operation's result; a cell with no
  value keeps none.
- A cell with no value (the raster's nodata, or a number that is not finite) in
  an input the operation reads there has no value in the result. In `choose`, a
  class with no value is no class, so its cell takes input_2.
- The rasters must share their size, origin, cell size and CRS; otherwise the
  node stops and describes both grids. Bands are computed one by one; a class
  raster of one band applies to every band.
- The result keeps the inputs' number type, at least float32, so a float64
  raster keeps every digit. Its cells with no value are NaN.

**Statistics** give a raster's `mean`, `median`, `min`, `max` and `count` over
its cells with a value, as a table of one row, for example for a chart that
compares scenarios. `raster_statistics(input_0, band=2)` reads another
band. A condition keeps only some cells:

| call | counts |
|---|---|
| `raster_statistics(input_0, where=lambda value: value < 1.08)` | the cells whose value is under 1.08 |
| `raster_statistics(input_0, where=lambda value: (value >= 2) & (value < 5))` | the cells from 2 up to 5 |
| `raster_statistics(input_0, mask=input_1, mask_values=[0])` | with a second raster on input_1, on the same grid: the cells where its value is 0 |
| `raster_statistics(input_0, mask=input_1, where=lambda height: height < 1.08)` | with a second raster on input_1: the cells where its value is under 1.08 |

`where` receives the values as an array, with NaN for a cell with no value, and
a cell with no value is never counted.

**A layer** (a GeoDataFrame) on an input circle is no raster: the node's code
reads it as zones or a mask, for example with `rasterio.features.rasterize` on a
raster's grid. The Quad Cities flood test dataflow's Average depth by period
reads the riverside tracts and the waterways that way. **A JSON value** on an
input circle is read as it is: the same node reads its region's corners on its
third circle, from the Python node that holds them.

**The mean under each polygon** of a layer, such as the heat of each census
tract, is another node of the package, **Zonal Mean**. Connect a raster and the
polygons to its two input circles, in either order: it hands on the polygons
with their columns and `mean`.

## Notebook view

The **Canvas | Notebook** switch, at the right of the canvas bar beside **Monitor**, shows a dataflow two ways. **Notebook**
lists the same nodes as a column of cells across the page, one under the other, and the
page scrolls.

- **Order.** A cell comes after every cell it reads from, in the order **File → Export as
  notebook** writes: each cell is followed by the cells it feeds, the most recently
  connected first, before the next cell that reads from nothing.
- **Cells** grow with their code and output, and cannot be resized, minimized or
  deleted. A cell's header and its other buttons are its node's (see
  [Inside a node](#inside-a-node)). A code cell shows its code with its output below;
  a Vega-Lite or Autark cell shows its spec above its chart or map. An editor is as tall
  as its lines, from three lines up to 400 pixels for code and 240 for a spec, and
  scrolls inside past that. A chart is 320 pixels tall and an Autark map or plot 400. A
  code output takes its own height up to 320 pixels, a table or a summary up to 360,
  and scrolls inside past it.
- **Connections** run in the bar to the right of the cells. Each cell has its dots on its
  right edge: its inputs at the top, numbered as their chips are (dot 0 is
  `[!! input_0 !!]`), its interaction dot halfway down, with each view's dot of an Autark
  node of several views under it, and its output at the bottom.
  The dots follow their cell as it grows. Hover a dot to see what feeds it. Selecting
  a cell rings it in its kind's color and darkens its connections.
- **Editing.** Nodes and connections are added and removed on the canvas: the notebook
  view has no node rail, takes no drop, its dots do not connect, and Delete removes
  neither a cell nor a connection there. In it, edit and run a cell's code. **Run all**
  sits at the top right of the page.
- **Nothing is saved** about the view: the dataflow keeps its canvas layout, and
  **Canvas** shows it as it was. The address carries the view (`?view=notebook`), so a
  reload, or the address copied from the browser, opens it the same way.

## Dashboards

A dataflow's dashboard is a page of its own at `/dashboard/<dataflow id>`: the nodes you
pinned, and nothing else. Anyone with the link can open it. The tiles draw the outputs
saved with the dataflow, and a tile with none runs the nodes before it on the server when
the page opens. A node there whose last result **Run All** would show again
([Running a dataflow](#running-a-dataflow)) shows it without running.

- **Pin** the nodes to show, with **Pin to dashboard** in each node's menu. Pinning saves
  the outputs feeding those nodes to your Data Catalog, which is what the page draws
  from later.
- **Open** it from **Share → Open dashboard**, which opens a new tab. The same menu
  copies either link, and invites editors to the dataflow
  ([Real-time collaboration](#real-time-collaboration)).
- **Controls**: a pinned node's widgets show on its tile, above a chart or map and in
  place of a code node's code, and anyone viewing the page can change them. A chart or
  map draws again with a new value of its own widget.
  Any other change runs the nodes it reaches on the server, with your datasets, models and
  packages and none of your keys, and the tiles below show the result. A viewer never
  changes the dataflow, its saved outputs or your Data Catalog, and putting the value back
  shows the saved outputs. Text, text list, file and dataset widgets keep their saved
  value, and a node that reads a connection key stops with a message. A code node without widgets shows
  its code, read-only.
- **What a run makes**, on opening the page or after a change, is kept for 7 days and
  shown to every later viewer with the same values, without running again. A frame or
  overlay it draws is kept apart from the ones your own runs draw, which it never
  changes. After 7 days it is deleted, and the next viewer who needs it runs the nodes
  again.
- **A node only a browser runs**, such as an Autark compute on the GPU, runs in each
  viewer's own browser, which needs WebGPU for it. What it makes there, and what the
  nodes below make from it, serve that viewer's page alone, for an hour. A **Choice**
  below it that lists what another node hands on keeps its saved value: a viewer who
  picks another sees its node stop.
- **Edit layout** (the owner, signed in on this browser) unlocks the tiles to drag by
  their title band and resize, and **Save layout** records where they sit, without
  touching the canvas positions.
- **The View Analyst** pins and unpins nodes when you ask it, and places and sizes tiles
  when the dataflow's owner asks; a pin it makes at your ask saves the outputs feeding the
  tile, as your own pin does. It and the Evaluator also try the controls: each runs the
  dashboard with values it picks, as a viewer's change does, and reads the rows each tile
  then draws from. A try draws nothing, so the agent tells you what those rows hold, never
  how a tile would look. A try changes and keeps nothing, and like a viewer's run it uses
  none of your keys
  ([AGENT-CATALOG.md](AGENT-CATALOG.md#dashboards)).
- **Scenarios** each get a column, framed under a header in the scenario's color. The
  tiles they share (their shared context, and any other tile no scenario feeds) come
  first, and the tiles of their shared outcomes, such as a comparison, come last. Tiles
  without a saved place are laid out this way when the page opens; while editing the
  layout, **Arrange by scenario** puts every tile back in its column.
- **Sharing**: the page is served with its data inside it, whether `--backend-url` is an
  address or a path such as `/api`, so a viewer needs no account and the saved tiles draw
  even when the server is unreachable; a change to a control needs the server. The images
  and videos a Simple View tile shows come from the server, to a viewer with no account
  too: the page reads each through a link to that one file, and no other file of yours.
  So do the [map tiles](#large-rasters-as-map-tiles) of a large raster, through a link to
  that image alone. A Python node's raster that reaches a map through an Autark node that
  loads or computes comes from the server too, so that raster does not draw while the
  server is unreachable. When the dataflow no longer has that raster, the page first draws
  what it has, then runs those nodes again and draws the raster too. With a chart on the page that reads the same Autark node, nothing
  runs and the chart keeps its saved rows: the map goes without the raster until you run
  the nodes on the canvas and save. An [endpoint's map tiles](#map-tiles-from-an-endpoint)
  come straight from its service. Only its owner edits its layout.

Two dashboards cannot be served this way: one whose data is too large to travel with the
page (25 MB), and one with a pinned Autark tile that loads its own data. Opening either
shows why, naming the nodes to change, and draws nothing. For the second, move the tile's
`data` section into its own node upstream so its output is saved.

A pinned Autark map draws in the viewer's browser, so it needs WebGPU there. A map over a
raster draws too: the raster travels with the page, and its size counts toward the 25 MB.
A raster the dashboard draws only as [map tiles](#large-rasters-as-map-tiles) stays on the
server, outside that limit, and so does a Python node's raster that reaches the map
through an Autark node that loads or computes. So do the inputs of a code node pinned for
its controls, which its tile does not draw, but for one that a menu lists its choices from.
A code node's console output does not show on a dashboard.

## Finding a dataflow

The **Projects** page lists your dataflows next to the ones that ship with Curio, and
the rail on its left filters them. Pick one entry in each section; the sections
combine, and **All dataflows** clears them.

The ones that ship with Curio are Curio's own. You can open and run them, and a
change you make to one is not kept. To keep your changes, copy it to your account:
the copy brings its results, and is yours to change, share and delete.

| Section | What it holds |
|---|---|
| **By user** | **Curio**: the dataflows that ship with Curio. Your name: the ones you created, imported or copied |
| **By source** | Use cases, Examples and Tests that ship with Curio |
| **Tags** | the tools a dataflow uses, such as Autark, Vega-Lite, GeoPandas, Pandas, GPU compute, Computer vision and SCOUT, plus tags you add |
| **Data type** | the data it works on, such as Tables, Geometries, Imagery, OpenStreetMap, Rasters, Video and Audio |
| **City**, **Topic**, **Complexity** | what you or Curio set for the dataflow |

A card of Curio's says **By Curio**. Its right-click menu and its details offer **Open
dataflow** and **Copy to my account**, which copies the dataflow and opens the copy. One
of yours shows its revision, and can also be renamed, duplicated and deleted there.

A message at the top of the canvas says when the open dataflow is Curio's. Its **Copy to
my account** does what **File → Save dataflow** does there: the copy has the changes you
made in your tab and their results, and opens in place of Curio's.

A dataflow file opened with **File → Load dataflow** is a new dataflow: saving it adds it to
your dataflows under its own name, and the dataflow that was open stays as it was.

Tags and data types come from the dataflow and from what it uses: the libraries its code
imports and the files it names, the grammar each node draws with, the format of each
dataset (a GeoTIFF gives Rasters) and the kind of each collection, and the tags and data
types its packages, models and datasets declare in their manifests' `dataflowCategories`
(SCOUT's give SCOUT, a segmentation model Computer vision and Imagery). A package, model
or dataset of your own can declare them too ([Authoring nodes](AUTHORING-NODES.md#tags-and-data-types),
[Data Catalog](DATA-CATALOG.md#7-the-manifest)), and a new name adds an entry to the
rail. They follow the dataflow's changes within a few seconds, in every tab that has it
open, and cannot be removed by hand. Add a tag, a
city, a topic or a complexity with **+ Category** under the dataflow's title on the
canvas, which saves with the dataflow, or with **Edit categories** on the Projects page.

## Data Catalog

Datasets have their own catalog, built on the same model as the Node Catalog: a **dataset** is a folder with a `manifest.json` and its data file, identified as `<datasetId>@<major>` (e.g. `data.utk.chicago-boundary@1`). Curio ships twenty datasets in the committed catalog at `<repo_root>/datasets/`.

Three surfaces manage datasets:

- The **Data Catalog drawer** inside the canvas. Open it from the **Data Catalog** button in the top bar, or from the **Data Catalog** dropdown in the left Tools panel via **Browse Data Catalog +**. Add datasets to the open dataflow, import files from your machine, or delete. Pinned, the drawer stays open while the canvas and the top bar keep working.
- The **Data Catalog** dropdown in the Tools panel, listing the datasets added to the open dataflow and, under **Saved outputs**, the outputs its nodes saved. Drag one onto the canvas to create a Data Loading node that loads it, or onto a node to load it there.

A file from your computer, dropped on the canvas or on a Data Loading node, or picked with a Data Loading node's **Choose file**, is imported into your account and added to the open dataflow, then loaded as a dataset dragged there is.
- The **`/catalog/data`** page, the library view for your whole account, reached from **Data Catalog** in the top bar of `/projects` and every catalog page. **Add to all projects** there adds a dataset to every dataflow you have.

A node can also save its output as a **computed dataset** in your account (**Save output**, in the node's menu), so its result can be reused as an input elsewhere.

The shared catalog root defaults to the `datasets/` folder Curio ships, which a pip install keeps inside `site-packages`, so pip installs should set **`CURIO_CATALOG_ROOT`** (or `--catalog-root`) to a writable, persistent path.

> [!NOTE]
> `CURIO_CATALOG_ROOT` relocates the **dataset** catalog only. The shared *node
> package* catalog is the `packages/` folder Curio ships, relocated with `--packages-root`.
> On a pip install that folder is inside `site-packages`, so author node packages
> from a git checkout (see [Authoring nodes](AUTHORING-NODES.md)).

For the full guide, covering the storage layers, the action matrix, computed datasets and lineage, previews, OSM PBF and GeoPackage imports, and publishing, see [docs/DATA-CATALOG.md](DATA-CATALOG.md).

## Discovery Catalog

The Data Catalog holds datasets you already have; the **Discovery Catalog** holds the places you can get more. It lists the open data portals this install can reach (Chicago's Socrata portal, data.gov.uk, ArcGIS Hub, São Paulo's GeoSampa, and a direct-link fallback), so you can search them and download a dataset into your Data Catalog instead of writing fetch code. The Dataset Finder uses it too: a candidate row it can download has a **Download** button that runs the same download. It also lists **storage sources**: folders on the Curio machine, public S3 buckets and Hugging Face dataset repositories, whose manifests declare how their files are organized. A folder of CSV files adds as one table; a folder of orthoimagery, video frames, photos and videos, or audio adds as one **collection** whose files stay where they are. And it lists **services**: OpenStreetMap downloads buildings, roads, parks, water and land surface for an area you give, as a box or as named areas, loaded by Autark; Mapillary and Google Street View download street-level images for a box, with your own key. Its **endpoints** are aerial photos of several places: you add a whole photo in one click, an Autark map streams it straight from its service, and a node downloads the map tiles of it that it reads. **Hugging Face models** lists image segmentation models, and adding one puts it in your Model Catalog.

Sources are JSON manifests under `<repo_root>/discovery/`, relocated with **`--discovery-root`** the same way `--catalog-root` relocates the dataset catalog, and under `.curio/discovery/` for your own. Users cannot import one from the app.

A Docker deployment can also run a mount service for buckets beside Curio, `docker-compose.bucket-mounts.yml` ([DEPLOYMENT.md § Bucket mounts](DEPLOYMENT.md#bucket-mounts)). Curio then starts with **`--bucket-mounts-dir`**, the folder where the service's mounts appear in Curio's container (`/bucket-mounts`), and **`--bucket-mount-socket`**, the service's control socket (`/run/curio-bucket-mounts/rc.sock`): both, or neither. Curio tests the service as it starts, and `/monitor` shows the outcome under Deployment, as **Bucket mounts**. A public S3 bucket's files are then read in place, through its mount, with no **Cache files**.

For the full guide, covering searching, downloading, storage sources, collections, street-level images, aerial photos, models, API tokens step by step, and the Dataset Finder, see [docs/DISCOVERY-CATALOG.md](DISCOVERY-CATALOG.md).

## Model Catalog

The **Model Catalog** holds the trained models your nodes can run. A model is a package: its weights and the node that runs it. DDRNet23-Slim, which labels street photos with the 19 Cityscapes classes, ships with Curio, with an **Image Segmentation** node; models you add from the Discovery Catalog's **Hugging Face models** land here too, each with an Image Segmentation node of its own. Each such node's Widgets tab holds its settings, and its code one call of `segment_images`, the function the **Segmentation** package holds, which the header above the code lists under **Functions**; adding the model adds the package. A node runs the model its code names with `curio_load_model("<id>")`. Drag a model's card from the Model Catalog drawer onto the canvas to add its node, or onto a node to change the node's model for another of the same type. **Model Catalog** in the left Tools panel lists the models added to this dataflow, to drag the same way. **Save as package node…** on a node that loads a model makes a model package of your own, a copy of the model.

A node runs a model once the model's package is in your account: added from the Model Catalog (**Add to project** in its canvas drawer, **Add to all projects** on its page), or brought by a dataflow that names it, such as example 10. Shipped models are packages under `<repo_root>/packages/`, relocated with **`--packages-root`**; models you add from the Discovery Catalog are yours, in your package store.

For the full guide, covering runtimes, libraries, the manifest, and sharing a dataflow that names a model, see [docs/MODEL-CATALOG.md](MODEL-CATALOG.md).

## Agent Catalog

Agents are AI assistants you attach to your dataflow. The catalog lists seven:

- **Researcher**: explains a node or the whole dataflow, diagnoses errors,
  helps you define what to build, answers questions from the web as
  [notes](#notes), and checks facts.
- **Node Builder**: builds a node or rewrites one's content, suggests nodes for
  a connection, and finds or writes the node packages your nodes need.
- **Dataset Finder**: finds datasets in the Data Catalog and in portals.
- **Dataflow Builder**: plans a whole dataflow, then solves its nodes.
- **Evaluator**: judges what a node or the dataflow made against its goal,
  testing it first: runs each node it judges as it is and at its widgets'
  ends with checks on what it makes, tries the dashboard's controls, reads
  outputs, sees charts, maps and the images nodes made, and reports each
  finding with its evidence. It changes nothing.
- **View Analyst**: looks at what the dataflow made: reads outputs, sees
  charts, maps and the images nodes made, selects in charts and maps for
  everyone, and reads, changes and tries the dashboard.
- **Network Fixer**: checks the network of lines a map draws, such as
  sidewalks, streets or trails: finds where its lines do not join up and selects
  them on the map for everyone
  ([Checking a network of lines](#checking-a-network-of-lines)), then fixes them
  as edits of the map's Map Editor and saves the network when you ask
  ([Fixing a network of lines](#fixing-a-network-of-lines)).

Every dataflow you have or make starts with all seven, in the left Tools panel's
**Agent Catalog** dropdown.

When the Node Builder or the Dataflow Builder hands the Evaluator the code it
wrote for a node, Curio first runs that node's own code once, as you, on what
its inputs show on your canvas, and keeps nothing; no node above it runs. The
check judges what the run made, then the code. A chart's or a map's spec is
not run: the check judges it against the columns its inputs hand it. When an
input shows no output yet, or the code handed to the check is not the node's
code on the canvas, nothing runs, and the check judges the code alone and says
why.

The builder's chat says so as it goes: *Asking the Evaluator to check Grid's
code …*, then, while the node runs, *Running Grid once for the Evaluator's
check. Nothing it makes is kept.*, with a status that counts the run's own time
(*Running Grid for the check… · 0:50*), then how the run ended, such as *Grid
ran in 58s. The Evaluator checks what it made, then its code …*. **Stop**, or
the message's 15 minutes, ends the message at once while the node runs or while
the check reads what it made: nothing the run makes is used or kept, the node's
code stays as the builder wrote it, and the reply says so. The node's run ends
too, and its place among the Solves and tries you may run at once is free
again. On a Curio started without isolated node execution (`--deploy` turns it
on), a Python node already running finishes first, and holds that place until
then.

What each does in chat, the tools it uses, the modes other agents ask it for
and the skills it reads are in [AGENT-CATALOG.md](AGENT-CATALOG.md#the-agents).
In an agent's details you add a skill to it or remove one, for your account.
Each agent answers
with the LLM configuration chosen for it on the **Agent configuration** tab of
**API Settings** (above), else your default.

There are two scopes:

- **`/catalog/agents`**, the **Agent Catalog** page, is your **account**.
  **Add to all projects** there adds an agent to every dataflow you have, and
  to every new one; **Remove from all projects** takes one out of them all,
  and it stays out.
- **The Agent Catalog drawer**, opened on the canvas from the **Agent
  Catalog** button in the top bar or the **Agent Catalog** dropdown in the left Tools panel, adds an
  agent to **this dataflow**.

### Catalog settings

**Settings** on `/catalog/agents` holds values agents work with that are yours
to decide, such as the keyword types used to describe a dataflow. They belong
to your account and apply in every project. See
[Catalog settings](AGENT-CATALOG.md#catalog-settings).

### Attaching an agent

Drag an agent from the left rail's agents palette onto the canvas. Where you
drop it is what it attaches to:

- **a node**, for agents that reason about one node's content or output,
- **a connection**, for agents that reason about an edge between two nodes,
- **the canvas**, for agents that work over the whole dataflow.

An agent only accepts the targets its manifest declares, so dropping one
somewhere it does not belong is refused. Node
agents appear as a badge on their node; canvas and connection agents appear in
the dock at the top of the canvas.

### Working with an agent

Click an agent to open its chat panel, on the window's right under the top bar.
Down its left side, the agents rail lists every agent on the dataflow by name,
with what it is attached to under it, the open one marked, one at work with a
dot, and one that waits for you with a dot of its own, as its badge on the
canvas has, to pick a node's source or, its Dataset Finder having found no
usable source, to ask for another search or add a dataset: click one to open
its chat, and hover it to see its conversation, what it is attached to and
what it waits for you to do. An agent attached to three nodes or more is one entry, which
lists its nodes. The header names the conversation, as *Node Builder: Heat
colors* once it has a title, which Curio gives it from your first message; on
the rail, two of one agent on one place whose conversations read the same are
numbered. The header also says what the agent is
attached to: *on the canvas*, *on* a node, or *from* one node *to* another for a
connection. Its **More** menu renames the conversation, edits the initial intent
the agent starts from, clears the conversation, and says how many tokens it
used. **Show run details**, in the same menu, is your own setting for every
chat in this browser: under each reply, one line with the skills its run used,
its time and tokens and the tools it called, and the cards of its run's trace.
A tool call an agent writes into its reply as a request that did not run does not
show in it, and the reply says so; a call it quotes as an example shows. A reply that
suggests what to ask next offers **Suggestions**: a pick puts one in the
message box for you to edit or send. A change an agent makes to
your dataflow (a node's code or settings, a new node, a plan, the dashboard's
pins) lands at once, for
everyone on the dataflow, as your own edit does; it waits while someone else is
working in the node it changes. A new node is dragged in from its tile in the
tool rail, and lands as the drop ends. Its card in the chat says what it did to
which node, such as *Replaced the code of CPL branches*, how the code was
checked, and every round under **Verification**. The card has **Undo**, which puts
back what it replaced, unless someone changed it after: then the card says who,
until you act on it again or someone else undoes it, and nothing changes. The
fixes of a network of lines have an **Undo** each
([Fixing a network of lines](#fixing-a-network-of-lines)). An
install (a package, a dataset, a download, an agent) waits for your review:
nothing installs until you apply it, and an **Apply** or **Dismiss** Curio
refuses says why on its card, until you act on it again or someone else
applies or dismisses it.

Each message runs on the server: close or reload the tab and the agent goes on,
its reply in the chat when you come back. Everyone who edits the dataflow sees
it as it runs, and sees what Curio writes into the chat outside a message, such
as a pick its card says *Recorded* or the turns of **Solve**, as it lands, with
no reload. One message of a chat runs at a time: one you send while another
runs waits its turn (*Waiting its turn*), and **Withdraw** takes it back before
it starts. A message Curio refuses stays in your chat with the reason under
it, until you or someone else clears the chat. While a message runs and the
box is empty, **Stop** is in **Send**'s place: it stops the message at its next
step, within seconds while the model is still writing, and at once while the
agent waits on nodes it runs on the server, keeping what it said and changed so
far. The agent works on a message until it answers, calling its tools as
many times as it needs. A message also ends after 15 minutes, after 4 rounds in
a row that change nothing, or when the conversation, its older tool results
left out, still grows past what the model can read at once: what it did until
then stays, a line says why it ended, and you can ask again to go on. A reply
the model's server stops at its own limit ends with a line that says it was cut
off.

Type `/` at the start of a message to list the agent's
[skills](SKILL-CATALOG.md#3-using-a-skill). Pick one with the arrow keys and Enter, or a
click, or keep typing its name, then write the rest of your message: the skill
goes to the agent with it, as in `/map-edits remove the two tallest towers`.
Escape closes the list. With **Show run details**, the line under each reply
names the skills its run used; hover a name to see how the run came to hold it.

The **Dataflow Builder** is the composite agent that plans a whole dataflow. Its
plan lands as one change you can undo: first the nodes and connections it
removes, then its nodes, dragged in from their tiles one after another, then its
connections. When someone removes a node the plan connects while it lands, the
plan stops there, and its card says what was left undone. When the plan's
nodes hold lines someone typed into them after it landed, its **Undo** asks
first, naming those nodes and who typed: **Keep** changes nothing, and **Undo
anyway** takes the plan away with what was typed, which stays in
[Provenance](#provenance), in the version before the Undo. The plan's card
lists its nodes, one row each, with where the node stands (a tick once a check
ran on the code it holds, *Not checked* when none did, *Building…*, *Needs a
source*, which goes to that node's sources, *Failed* and why, or *after* the
node it waits for), its **Solve** while it can be built and its **Run** once it
is; its **Details** hold the rest of the plan. Its plan line, under the Goal,
then says where the plan stands, such as *Planned · 3 nodes* or *Paused · CPL
branches needs a source*, and holds one action: **Solve**, **Stop** while a
Solve or a build runs, **Show its sources** while the plan waits for your pick
of a source (its tooltip says whether the sources are in this chat or in the
node's Dataset Finder's chat), **Resume** when a build paused on anything
else, or **Run workflow** once every node is built. While a build or a Solve runs over the
plan, in your tab or another, no row offers **Solve** and **Solve this node**
waits, and the node at work reads *Building…*. A key to add stays under the
line. Beside its action, **More plan actions** holds **Build & validate
plan**, which fills the plan's nodes in order: each node's code is run in the
sandbox, and code that passes lands, with its **Undo**, before the next node;
the first failure pauses the build with nothing written after it, and
**Resume** continues from there; once that node is built another way, by its
row's **Solve** among them, the pause ends. **Step** does one action at a time.
**Stop** ends a build within seconds while the node's agent writes its code or
the node's Dataset Finder looks for its source,
else once the round of the node it is building ends, and that node is left as
it was unless that round passed. A build
that leaves every node built ends with one sentence that says how each node's
code was checked. The line's **Solve** fills in the planned
nodes in one batch: it runs each node's code in the sandbox, corrects it when
the run fails, and writes only code that ran. Why it left a node pending,
skipped or failed is on the node's row, and its own reason on the line's
tooltip, in every tab and after a reload. Before any plan, its empty chat
offers planning templates, which fill the message box for you to send. A plan
also gives every created node a **Node Builder**, and every
data-loading node a **Dataset Finder**, which Solve or **Build & validate plan**
asks for candidates when the node's source is not settled. The candidates
appear in the Dataflow Builder's chat, as the same card the Finder's chat
holds, one list with the source you can use most directly first: each row
says where it comes from, why it fits the node and what keeps it from being
used as it is, and a portal download's **How to get it** opens its steps and
**Import dataset**. **None fits? Ask its Dataset Finder** opens the Finder's
chat. **Use this source** on either card records your pick, and the card you
picked on says *Recorded* in both, with the pick, where it comes from and what
comes of it: the Dataflow Builder goes on with its plan by itself as you were
going, one **Step** after a Step, building the loader from that source. A
source that downloads into the Data Catalog, or waits for its install, is
built once it is there and you press **Resume**. A card of older candidates,
or one whose Finder or node is gone, closes and says why. See
[Solve](AGENT-CATALOG.md#solve) in the Agent Catalog guide.
A plan can also declare the widgets each node's code reads, and save
[scenarios](#scenarios), including a copy of one with a widget value changed;
see [Widgets and scenarios](AGENT-CATALOG.md#widgets-and-scenarios).

Every agent's chat shows the dataflow's **Goal** under its header. Write what
the dataflow is for there, with **Add what this dataflow is for** or the edit
button: Enter or **Save** keeps it, Escape or **Cancel** leaves it as it was.
The agents on the dataflow read it, and several of them, the Dataflow Builder
most of all, are written around knowing what the dataflow is for. It is saved
with the dataflow, and every agent's chat shows the same goal. When the goal is
empty, a plan the Dataflow Builder lands fills it with the plan's goal, and the
plan card's **Details** say *Goal set to* with it. The plan's **Undo** takes that goal
back while it still reads the plan's goal, and leaves any other goal as it is.

### What an agent may reach

Agents run under a default-deny egress policy. Web fetches are restricted to
http and https, refused when a host resolves to a non-public address, capped in
body size and redirect count, and bounded per run. A refused fetch shows its
reason under the agent's reply.

The agents' web-search tool defaults to DuckDuckGo's keyless Instant Answer API.
Operators who would rather not send queries to a third party can point
`--agent-search-url` at their own provider, or elsewhere entirely. The keyless
API can stop answering for a while when one server searches often, and the
agent is then told the status it answered with; a Curio many people use points
`--agent-search-url` at a provider with a key, or at its own SearXNG
([Web search](DEPLOYMENT.md#web-search)).

For the full guide, covering the roster, the storage layers, attaching, the
provider, publishing, and writing your own, see [docs/AGENT-CATALOG.md](AGENT-CATALOG.md).

## Skill Catalog

Skills tell Curio's agents how to do a specific task, such as writing a Map Editor node's edits, in the open [Agent Skills](https://agentskills.io/specification) format. Curio ships its own, a node package can ship more, such as Rasterization's `rasterization`, and you can import a skill written for any Agent Skills tool.

- **`/catalog/skills`**, the **Skill Catalog** page, lists every skill you see: Curio's, your own, the published ones and those of the packages you can add. A card's drawer names the agents that use the skill, and **View details** shows what an agent reads. **Import skill**, in the header, takes a skill's folder, its files or a `.zip` of it, and shows a review before anything is kept. **Publish** offers a skill you imported to everyone on the install.
- **An agent's details**, in the Agent Catalog, list its skills, and **Add skill**, **Remove** and **Restore** change them for your account. On the canvas, open them from the Agent Catalog drawer.

In a chat, `/` lists the agent's skills, and a line under each reply names the skills its run used ([Working with an agent](#working-with-an-agent)).

For the full guide, covering how a call holds its skills, your own skills and their names, importing, publishing and the skill format, see [docs/SKILL-CATALOG.md](SKILL-CATALOG.md).

## Real-time collaboration

Every tab that opens a saved dataflow while signed in holds one shared copy of it, which the server keeps as each change is made. A change in one tab shows in every other tab that has the dataflow open: code and specs as they are typed, with each person's cursor, and nodes, connections, widgets, scenarios and drags at once. Each person's pointer shows on the others' canvases too, in their color with their name, and fades while it rests. A tab that opens the dataflow later finds every change. A hosted guest's canvas of an example is its own copy of it, and a dataflow its File > New made is its own too, which only that guest's tabs share (see [Guest users](#guest-users)).

Who is here shows in the dock at the top of the canvas, beside the canvas agents: a chip for each other person, with their initials in their color, a guest's with G and the number the room gives its tab (G2). Hover one for their name, their role and the node they are editing, and click it to move your view to where they point on the canvas. The **Activity** button at the end of the row lists who joined, who left and whose role changed. A node someone is in shows the same letters in its corner.

The owner decides who edits. **Share → Invite editors**, shown to the owner of a saved dataflow, adds an account by its username and lists the editors, each with a button that removes it. An editor opens the dataflow's link (**Share → Copy dataflow link**) and edits it with the owner, and the editor's runs go to the server as the owner's do ([Running a dataflow](#running-a-dataflow)). Anyone else signed in who opens the link watches it, read-only, and a guest on a Curio started with `--deploy` only watches. A dataflow that ships with Curio is shared with nobody: whoever has it open works alone, and a copy of it in your account is yours to share.

When two people change the same thing:

- Removing a node someone else is typing in asks first.
- A node someone removes while you type in it goes, with a message that names who removed it and **Put it back**.
- A connection you draw to a node someone removes at the same moment is not kept, and a message says so.
- A widget, and a node's place, end on one value in every tab.

See [COLLABORATION.md](COLLABORATION.md) for the full architecture, security model, setup instructions, and current limitations.

## Quick start

For a simple introductory example check [this](QUICK-START.md) tutorial. See [here](README.md) for more examples.

![Tutorial](images/final_result.png?raw=true)

