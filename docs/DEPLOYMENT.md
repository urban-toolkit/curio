# Deployment

How to deploy Curio on a server you already have, behind HTTPS. For local development see [USAGE.md](USAGE.md) instead.

This guide deploys Curio under a `/curio` path prefix on a hostname you already control (e.g. `https://lab-name.your-uni.edu/curio/`). The path prefix lets you share the hostname with other apps. Replace `lab-name.your-uni.edu` with whatever hostname your server uses, the rest of the steps don't change.

Assumed setup: a Linux server with the hostname already pointing at it, Docker Engine 28 or newer and Compose installed, and [Caddy](https://caddyserver.com) installed as the reverse proxy.

## Contents

- [1. Configure the stack](#1-configure-the-stack)
  - [LLM configurations](#llm-configurations)
  - [Model weights a package fetches](#model-weights-a-package-fetches)
  - [Packages every guest has](#packages-every-guest-has)
  - [Curio's dataflows](#curios-dataflows)
  - [Bucket mounts](#bucket-mounts)
  - [Web search](#web-search)
  - [Servers for long runs](#servers-for-long-runs)
- [2. Configure Caddy](#2-configure-caddy)
- [3. Build and run](#3-build-and-run)
  - [The GPU](#the-gpu)
- [Updating](#updating)
- [Optional: dev stack alongside stable](#optional-dev-stack-alongside-stable)
- [Optional: CI/CD with GitHub Actions + Tailscale](#optional-cicd-with-github-actions--tailscale)
- [Cutting a release](#cutting-a-release)
- [The monitor page](#the-monitor-page)
- [Troubleshooting](#troubleshooting)
- [Security checklist](#security-checklist)

## 1. Configure the stack

This step lays down the source tree and `/srv/curio/docker/docker-compose.site.yml`, the file that holds this site's settings.

Clone and create the data directories:

```bash
git clone https://github.com/urban-toolkit/curio.git /srv/curio
cd /srv/curio
mkdir -p instance .curio datasets
```

Create `/srv/curio/docker/docker-compose.site.yml`, beside the repository's compose files, with Curio's arguments for this site: the address the browser reaches the backend at, the path the app is served under, and the memory each node may use. The address and the path must match the Caddy paths in step 2. `--exec-memory-mb 24576` gives a node room to run PyTorch models on the GPU. The `ports` line publishes the backend and the frontend on loopback only, so they are reached through Caddy (`!override` needs Docker Compose 2.24.4 or newer). Compose reads a relative path in any of these files from `docker/`, so `../` is the checkout.

```yaml
services:
  curio:
    ports: !override ["127.0.0.1:5002:5002", "127.0.0.1:8080:8080"]
    command: ["--backend-url", "https://lab-name.your-uni.edu/curio/api", "--base-path", "/curio", "--exec-memory-mb", "24576"]
```

The three directories you created, `instance/`, `datasets/` and `.curio/`, are bind-mounted into the container and persist across recreates, and so is `model-weights/`, which Docker creates:

| Directory | Holds | Back up? |
|---|---|---|
| `instance/` | The SQLite DB: users, projects, sessions | **Yes** |
| `datasets/` | The shared Data Catalog: every dataset your users publish | **Yes** |
| `discovery/` | The Discovery Catalog's shipped sources: one manifest per portal or storage source. Ships with the image | No |
| `.curio/` | Per-user stores, logs, sandbox artifacts, each account's agent imports, catalog settings and LLM configurations, and your own sources in `.curio/discovery/` | Yes, if users' imported datasets, computed outputs and settings matter |
| `model-weights/` | The weights of the models whose files Curio downloads, about 4 GB for the examples' ([Model weights a package fetches](#model-weights-a-package-fetches)) | No, they download again |

`packages/` is **not** mounted: the node catalog, with the Model Catalog's
shipped models as model packages, is baked into the image, so it always
matches the deployed commit. Neither is `discovery/`, whose shipped sources
match the deployed commit too. Pass `--packages-root` or `--discovery-root` to
`curio.py start` if you need them elsewhere. Models your users add live in their stores under `.curio/`. Sources of your own go in `.curio/discovery/`; see
[Storage sources](#storage-sources).

### Outbound requests

Four features make outbound requests on a user's behalf: the Discovery
Catalog, JavaScript nodes, a user's own LLM configurations and nodes that load
the runs of a [server](#servers-for-long-runs). A JavaScript node's Node.js has
the network the container has, with no address policy, loopback included;
isolated Python node code has no network. Every Discovery Catalog URL - search,
describe, download, and each redirect hop - passes the same default-deny
address policy the agent tools use: https/http only, private, loopback,
link-local and reserved addresses refused *after* DNS resolution, each
connection, but one through a SOCKS proxy, made only to an address the policy
passed, and the connected peer re-checked before any response body is read. A
download started from the Dataset Finder's card, or from an agent's approved
proposal, is the same download under the same policy.

A user's own LLM configuration is not checked: an OpenAI-compatible one's
requests, API Settings' model list among them, go to the server its base URL
names, wherever that server is, as the requests of `--llm-endpoint-file`'s
endpoints do.

A node that loads the runs of a server reaches the servers of
`--run-servers-file` and no other, wherever they are: each at the address and
port of its section, over TLS, while it shows the certificate the section
holds.

What a deployment should know:

- **A source manifest can never exempt a host from that policy.** The one
  exemption in the codebase is the web search provider's origin: the one
  `--agent-search-url` names, or DuckDuckGo's API when none is set. This
  catalog does not use it.
- **A connection goes only to an address the policy passed.** Each
  connection, but one to the web search provider's origin or through a
  SOCKS proxy, looks its host up again and is made only when every address
  that lookup gives is public, to one of those addresses. Otherwise nothing
  is sent, and the request is refused with the policy's reason. Through an
  HTTP proxy the environment names, the proxy looks the host up: the
  connection goes to the proxy, whose address is checked the same way, and
  the target's addresses are checked only by the policy's check of the URL,
  since the peer re-check reads the proxy's address. A connection through a
  SOCKS proxy is made by urllib3's SOCKS support, which this check does not
  cover: the peer re-check alone reads where its answer came from, once its
  request line and headers have gone out.
- **A refusal of an address gives the host and the policy's reason.** The
  server's log names the address.
- **A user's key goes only to its source.** A key sent in a header goes to the
  host of the source's `baseUrl` and to nothing else: not to the image hosts
  Mapillary's photos come from, and not on a redirect to another origin. Google
  Street View's key, a query parameter, is added when each request is sent; the
  URLs a dataset, a job or the audit log records never hold it.
- **Hugging Face models** download up to 2 GB each, from the Hub's file
  storage after a redirect, through the same policy.
- **A start downloads the weights of the examples' models** this server does
  not have, about 4 GB from Hugging Face and figshare, through the same policy
  ([Model weights a package fetches](#model-weights-a-package-fetches)).
- **A download, or a table added from a bucket,** takes one file of up to
  `--discovery-max-download-mb` (1024 by default). **Cache files** copies a
  bucket collection's files one at a time, each of up to
  `--media-cache-max-file-gb` (4 by default) and all of an account's together
  up to `--media-cache-max-gb` (20 by default), both checked against the
  bucket's listing before a byte is fetched, and a file that sends more than
  its listing said is stopped. Raising either lets one user's click fetch that
  much from the bucket and keep it on this machine's disk.
- **The tiles of a [photo of tiles](DISCOVERY-CATALOG.md#aerial-photos-as-map-tiles)**
  are downloaded as nodes read them, a request a tile. The whole deployment
  sends one service at most 4 requests at once and 600 a minute, whoever asks,
  and hosted guests and dashboard visitors take at most 2 of those 4 together.
  A source's manifest may lower the first two
  ([Request sources](DISCOVERY-CATALOG.md#request-sources)). A map that draws
  the photo, and a page that shows a tile Curio does not hold, have the browser
  ask the service: the deployment sends it nothing and keeps nothing for them.
- **A bucket mount reaches only the hosts of the sources being mounted,
  through the backend.** The [mount service](#bucket-mounts) has no network
  of its own: the backend tunnels its HTTPS to the host of a source it mounts,
  after the policy above, and to an address the policy passed.

Two sources reach OpenStreetMap:

- **Place search**, for the area of a download, asks Nominatim
  (`https://nominatim.openstreetmap.org`) through the same policy: at most one
  request a second for the whole server, each answer kept for a day, with a
  User-Agent naming Curio.
- **OpenStreetMap downloads** run Node.js from the backend, with autk-db from
  the sandbox's Node.js packages (see [Build and run](#3-build-and-run)), and autk-db sends its requests to
  `https://overpass-api.de` itself. They do not pass the address policy above.
  No value a user types becomes part of a URL: the area and the layers go in the
  request body, and a name with a quote, bracket, backslash or line break is
  refused. One
  download runs for at most 15 minutes and writes at most 512 MiB.

The [monitor page](#the-monitor-page)'s status row asks each outside service
it shows once an hour, from the home process, with a User-Agent naming Curio:
one request each, one per bucket for a host of two bucket sources, and one per
endpoint for the language models. With the sources Curio ships and one LLM
endpoint, that is 13 requests an hour. The Discovery sources, Overpass,
Nominatim and Hugging Face are asked through the address policy above, web
search as the agents ask it, and the language models at the endpoints of
`--llm-endpoint-file`. The AI row then asks each model of that file for one
short reply an hour, with at most 32 output tokens: 24 replies and under
2,000 tokens a day for each model, and one more reply at each start, whose
first round runs at its first `/api/monitor`, which `deploy.yml` asks after
every deploy. No check counts against a user's rate
limit. GeoSampa's capabilities document is up to about 0.4 MB; the other
answers are smaller. A start sends none of these until `/api/monitor` is
first asked, as the monitor page does when opened.

Rate limiting is per user and per source, each budget shared by all backend
processes; requests to buckets and repositories are not counted, an
OpenStreetMap download counts once, and a photo's map tiles have the limits
above instead. It is a politeness mechanism toward portals you do not own and a
brake on accidental loops, not a guarantee you can make to a third party.

### LLM configurations

Curio ships no LLM endpoint. Users add their own LLM configurations in API
Settings; the deployment can offer endpoints of its own on top, in an
endpoint file that only the backend reads, named by `--llm-endpoint-file`.
It is the one LLM setting.

The file holds one section per endpoint. The section's name is what users
see in API Settings, under **Curio**: a section named `[Lab gateway]` reads
**Provided by Lab gateway**.

```ini
[Lab gateway]
base_url=https://llm.example.org/v1
api_key=<the gateway's key>
models=model-a,model-b

[Local Ollama]
base_url=http://localhost:11434/v1
api_key=ollama
models=llama3.2

[Anthropic]
provider=anthropic
api_key=<an Anthropic key>
models=claude-haiku-4-5
```

| Line | What it sets |
|---|---|
| `api_key` | The endpoint's key. Required; a keyless server such as Ollama takes any placeholder. |
| `models` | The models it offers, comma-separated. Required. |
| `base_url` | Its URL. Leave it out for the provider's own endpoint. For `anthropic` and `gemini`, the API's root, without `/v1` or `/v1beta`, which each SDK adds after any path the URL holds; the section's agent turns, /monitor's checks and the listing of its models all go there. |
| `provider` | `openai_compatible` (the default), `anthropic` or `gemini`. |

Lines starting with `#` or `;` are comments. Each section is a read-only
**Curio** row on the **API keys** tab of every user's API Settings, listing
its models, and a signed-in user can pick any of them, as their default or for
one agent, on the **Agent configuration** tab. The first section's first model
is **Curio's default**: it answers for any user who has not chosen a default
of their own, and it is the **guest configuration** every guest answers with.
To change it for everyone, reorder the file and recreate the stack. No
endpoint's key or address reaches a browser.

Under `--deploy`, guests are not offered API Settings' model list.

To set it up on a server:

1. Write the file outside the checkout, or in a folder git and Docker ignore,
   readable by its owner only: `chmod 600 llm-endpoints`. A `--deploy` start
   refuses a file node code could read: one the execution account can read,
   and, where each account's node code runs as a system account of its own,
   one owned by an id of the range Curio keeps for those accounts, 2,000,000
   to 35,554,431 (`accounts.BASE` to `accounts.LAST`, the hosted guests' part
   included; the ids above the hosted guests' are kept, not run as), one its
   group may read when that group is one of those ids or the execution
   account's, and one every user of the system may read.
2. Mount it read-only into the container and pass its path in the `command:`
   of `docker-compose.site.yml`:

   ```yaml
   services:
     curio:
       secrets:
         - llm_endpoints
       command: ["--llm-endpoint-file", "/run/secrets/llm_endpoints"]
   secrets:
     llm_endpoints:
       file: /srv/secrets/llm-endpoints
   ```

3. Recreate the stack. Signed-in users then see one **Curio** row per section
   on the **API keys** tab, the first model marked **Curio default**, and the
   **Agent configuration** tab offers every model under **Curio ·** and the
   section's name.

The start stops with a message naming the section when the file is missing
or cannot be read, when a section lacks `api_key` or `models`, names an
unknown provider or line, or repeats a model, a line or a section, and, under
`--deploy`, when the execution account could read the file. The frontend,
the sandbox and node code never see the file, its path or its values.

Each user's configurations, keys included, are kept in
`.curio/users/<user>/llm-configs.json`, a 0600 file in a 0700 directory. The
keys are not encrypted at rest, and the file is backed up with `.curio/`.

> [!TIP]
> `datasets/` lives inside the git checkout, so publishing a dataset dirties your
> working tree. To avoid that, point the catalog at a path outside the checkout
> with `CURIO_CATALOG_ROOT` (or `--catalog-root`) and mount that path instead.

### Storage sources

A storage source lists a folder, a public S3 bucket or a Hugging Face dataset
repository in the Discovery Catalog. The manifest format is in
[DISCOVERY-CATALOG.md § The manifest](DISCOVERY-CATALOG.md#8-the-manifest).

- **Your own sources** go in
  `.curio/discovery/<sourceId>@<major>/manifest.json`, which the `./.curio`
  mount keeps across image rebuilds. A source whose folder name a shipped one
  uses is not listed, and the log says so. A `folder` source's `root` must be
  absolute. Under `--deploy`, node code cannot write to this directory.
- **Mount a folder read-only.** Curio never writes to one. Add the mount in a
  compose override and give the manifest the path inside the container:

  ```yaml
  services:
    curio:
      volumes:
        - /srv/media/urban-sensing:/data/urban-sensing:ro
  ```

  ```json
  { "provider": { "type": "folder", "root": "/data/urban-sensing" } }
  ```

- **Node code must be able to read it.** Under `--deploy`, each account's node
  code runs as a system account of its own with `curio-exec`'s group, so every
  directory on the way to the files needs `o+x` and the files `o+r` (or
  `curio-exec`'s group).
  At boot the backend logs each folder source it cannot read, with the folder
  or file that stops it.
- **Buckets and repositories** are read through the same outbound policy as the
  portals: public S3 buckets, and Hugging Face dataset repositories, with the
  account's token for one that needs it. `limits.requestsPerMinute` does not
  apply to them.
- **Disk.** A bucket collection's files are cached per account on request,
  under `.curio/exec-scratch/users/<key>/media/objects/` with isolation on and
  `.curio/users/<key>/media/objects/` without. `--media-cache-max-gb`
  (default 20) caps each account, and `--media-cache-max-file-gb` (default 4)
  each file; a collection over either is refused before any file is copied.
  Thumbnails, posters and spectrograms are
  cached under `.curio/users/<key>/media-cache/`, and a storage row's sample
  thumbnails under `.curio/discovery-cache/`. Deleting a collection removes
  its caches, never the source's files. With isolation on, the cached files
  and the frames, videos, clips, tables and mosaics nodes derive are in the
  account's media folder, which only the account's own runs list or write;
  the runs of the editors it invited read its cached files, and the files its
  saved outputs name, by name, and the runs of a dataflow's owner and editors
  the files the dataflow's results name (see the
  [security checklist](#security-checklist)).
  The frames, videos, clips and overlays a run derives are in a folder of the
  run's own, `media/kept/<name>/`, which goes with the run's kept output: after
  7 days, but a node's last result only once the node ran again, or the node or
  its dataflow is deleted. When a saved output names it, it goes once that
  output is deleted from the Data Catalog.
  Size the disk for a week of runs and each node's last. Curio writes no
  `frames`, `overlays`, `videos` or `clips` folder at the top of an account's
  media folder, and no row names a file in one. From the stack's folder, this
  removes them:

  ```bash
  sudo rm -rf .curio/users/*/media/{frames,overlays,videos,clips} .curio/exec-scratch/users/*/media/{frames,overlays,videos,clips}
  ```
- **Libraries.** The sandbox's reads of a collection's files and its thumbnails use `av` (PyAV) and `rasterio`, which
  are dependencies of `curio.builtin@1`. Curio installs them when it starts,
  and so does `python curio.py setup`.

### Model weights a package fetches

A model package whose manifest has a `model.fetch` block ships without its
weights ([MODEL-CATALOG.md § The manifest](MODEL-CATALOG.md#6-the-manifest)).
The server downloads them the first time a node runs the model. Those of the
models the examples run, SAM 3 and Tile2Net, it downloads as it starts, since
`docker-compose.deploy.yml` passes `--with-examples`: Curio serves while they
come, and its log marks each line about them `[Examples]`. A model that would
leave less than 2 GB of the disk free, or whose download fails, is left for
the first run that needs it.

They download with no token, from the repository and commit the block names,
or from the URL it names for each file, each request and each redirect
through the address policy of [Outbound requests](#outbound-requests). The
server checks each file against the digest the manifest names, a file a URL
names by the size the manifest names first, before it places the file where a
node reads it; a file that does not match is never placed. A file a URL names
downloads up to that size, and the files a block names by URL add up to 2 GiB
at most. The node runs once they are in place, and later runs read them there.
Until then the model's details in the Model Catalog say *Downloads on first
use*. SAM 3's 3.4 GB come from an identical copy of Meta's files, and
Tile2Net's 578 MB from its authors' figshare, `ndownloader.figshare.com`,
which today redirects to figshare's storage on
`44c1cec316ec56bca76dfd65d2882b20.r2.cloudflarestorage.com`, a host that may
change. A node that needs them while they download waits, and says how far they
have come. A download a restart cut, such as a deploy's, goes on from where it
stopped, at the next start or the next time a node needs the model, and the
whole file is checked.

Each placed file is stamped with its digest, in `.<file>.digest` beside it,
and is in place only while its stamp names the digest the manifest names. So
a later Curio whose manifest names other files downloads them in turn, and a
file placed with no stamp, by hand or by an older Curio, is checked once:
stamped when it matches, downloaded again when it does not.

`docker-compose.deploy.yml` mounts the checkout's `model-weights/` at
`/model-weights` and passes `--model-weights-dir /model-weights`, so the
weights go to a folder a recreated container finds again, which isolated node
code reads in place. Each set of a package's weights has a folder of its own
in it, `<dir>/<package id>@<major>/<key>/models/<name>/`, its key the
revision the block names or, for files the block names by URL, 40 hexadecimal
digits of a digest of their names, sizes and digests. Stacks that share the
folder and run different versions of a package keep their own files, and
stacks on the same version share one download. A file that two keys' blocks
name with one digest is linked into the second one's folder, not downloaded
again. A key's folder that no stack reads any more can be removed by hand.

1. To keep the weights in another host folder, such as one that two stacks
   share, mount it there in `docker-compose.site.yml`:

   ```yaml
       volumes: ["/srv/curio-model-weights:/model-weights"]
   ```
2. Give the folder to the account the container's server runs as, root, so
   the server writes it and node code only reads it. For the checkout's
   `model-weights/`, or the host folder your site file mounts instead:

   ```bash
   sudo mkdir -p model-weights
   sudo chown -R 0:0 model-weights
   sudo chmod -R u+rwX,go+rX,go-w model-weights
   ```
3. Recreate the stack (`docker compose up -d --force-recreate`).

- **The server must be able to write the folder**, and every account read
  it. The download makes its folders `755` and its files and their stamps
  `644`, its own. Isolated node code reads the weights in place, as its
  account's system account, and a stack started with `--deploy` refuses to
  start while `curio-exec` or one of those accounts could write a file or a
  folder there. A folder the server
  cannot write fails the node's first run, saying so, unless every file
  there is stamped: the script below, run on that folder, stamps the files
  it finds in place.
- **Fetching ahead is optional**: for a server that cannot reach
  huggingface.co, or the host each URL a manifest names and the hosts it
  redirects to, or a repository that asks for a token. Run the script in
  the stack's container, which writes the mounted folder as root, with a
  token in that one command's environment when the repository asks for one:

  ```bash
  read -rs HF_TOKEN
  HF_TOKEN="$HF_TOKEN" docker compose exec -e HF_TOKEN curio python scripts/fetch_model_weights.py <package id> --into /model-weights
  unset HF_TOKEN
  ```

  `read -rs` takes the token without showing it or keeping it in the shell's
  history. The script prints each file's name and size as it lands, checks
  each against the digest the manifest names, a file a URL names by its size
  first, and stamps it, as the server does. It skips a file whose stamp names
  that digest, checks once a file with no stamp, and fetches any other again.
  Each request, and each of at most 5 redirects, passes the address policy
  first: the script looks up each host's name before it connects, Hugging
  Face's included, so it needs name lookups even behind a proxy. The token
  is read from `HF_TOKEN` alone, sent only to huggingface.co, and never
  printed or saved.
- **Without `--model-weights-dir`**, a stack started with `--deploy` keeps
  the weights in the package's own folder,
  `packages/<package id>@<major>/models/`, where the script puts them without
  `--into`. A Curio on your own computer, started without `--deploy`, keeps
  them in `~/.curio/model-weights`, one folder for all your clones and
  installs. A file that the package's own folder holds already is linked in
  from there, not downloaded again, when both are on one disk.
- Git, the image and the pip package hold none of these weights, and
  **Export**, **Publish** and **Save as package node** refuse such a model.

### Packages every guest has

A guest adds no package and installs no library. Its nodes are those of the
built-in package, of the examples' packages with `--with-examples`, and of the
packages `--guest-packages` names, each by its folder in the catalog, with
commas between them. To give every guest SAM 3, add to the `command` in
`docker-compose.site.yml`:

```yaml
    command: ["--backend-url", "https://lab-name.your-uni.edu/curio/api", "--base-path", "/curio", "--exec-memory-mb", "24576", "--guest-packages", "model.curio.sam3@1"]
```

- Each start adds the packages, with the packages they need, to the shared
  guest's account. The Node Catalog and Model Catalog pages show them in all
  projects, a dataflow a guest makes with **File > New** starts with them, and
  a guest adds them to an example from the catalog drawer, or by dropping one
  of their cards on the canvas.
- Their libraries install with the examples' as the stack starts.
- A start takes off what an earlier start added that the list no longer
  names, unless an example uses it or another package of the guest's account
  needs it, and the libraries only it asked for go with it.
- A name that is not a package of the catalog stops the start.

### Curio's dataflows

`docker-compose.deploy.yml` passes `--with-examples`, which gives the dataflows
Curio ships, its examples, use cases and tests, to an account named Curio.
Everyone's **Projects** page lists them, an account's and a guest's alike, and
nobody gets copies of them at sign-up: an account copies the ones it wants to
change.

- Nobody signs in to that account, which has no password. Sign-up refuses the
  name `curio` as a taken one; a person's account that already has it goes on
  working.
- Each start adds the dataflows the release brings and writes again the ones it
  changed. The others stay as they are, with their results. A link to one of
  them, or to its dashboard, stays the same.
- The account's files are in `.curio/users/<id>/`, as every account's are.
- An account that got copies of the examples when it signed up keeps them, as
  dataflows of its own that it can change and delete.

Curio's dataflows show results once they have run. After the first start, and
after each update, run them in Curio's container:

```bash
docker compose exec curio python curio.py examples run
```

The command runs every one of them as Curio's account, two at a time, and says
how each ended, with the node that failed and what it said. A node that nothing
changed uses its stored result, so a second run computes only what is missing.
An update computes them all again, and people see the earlier results until the
new ones are in. `examples run "<name>"` runs the dataflows you name. The
command ends with exit code 1 when a dataflow failed.

Three read files of a public bucket, which the [bucket mount
service](#bucket-mounts) brings, and fail without it: "SideSeeing: frames,
segments and blocks", "SideSeeing: objects tracked along a walk" and "SAGE-IDOT
rail crossings".

What only a browser runs, such as an Autark node that computes on the GPU, is
left, and the command says how many nodes of each dataflow are. On a server with
a GPU, Google Chrome and Playwright (`pip install playwright`), run them from
the checkout, with the address people open Curio at:

```bash
docker compose exec -T curio python curio.py examples sign-in \
  | python3 scripts/examples_in_browser.py --page https://lab-name.your-uni.edu/curio
```

`examples sign-in` prints a sign-in of Curio's account, good for 6 hours, which
the script ends when it is done. Pass it on as above rather than print it.

### Bucket mounts

`docker-compose.bucket-mounts.yml` runs a mount service for buckets beside
Curio: rclone in a container of its own, `bucket-mounts`, which mounts buckets
read-only with FUSE. It is the one container with FUSE's privileges:
`/dev/fuse`, `SYS_ADMIN`, and an AppArmor profile of its own, Docker's default
profile for containers with FUSE mounts and unmounts allowed under the
service's `/mounts` alone.

Before a stack starts with it, the host needs three things, set up once:

1. **The FUSE device.** This prints a line that starts with `c`:

   ```bash
   ls -l /dev/fuse
   ```

2. **A shared mount where the mounts live**, as systemd makes `/`. For a
   folder under `/srv`, this prints `shared`:

   ```bash
   findmnt -n -o PROPAGATION -T /srv
   ```

3. **The service's AppArmor profile, loaded.** Docker refuses to start the
   service until the kernel has it. Install and load it as root, then check:

   ```bash
   cd /srv/curio
   sudo install -m 644 scripts/bucket-mounts/curio-bucket-mounts.apparmor /etc/apparmor.d/curio-bucket-mounts
   sudo apparmor_parser -r -W /etc/apparmor.d/curio-bucket-mounts
   sudo aa-status | grep curio-bucket-mounts
   ```

   The last command prints `curio-bucket-mounts`. The profile loads again at
   every boot. When an update changes
   `scripts/bucket-mounts/curio-bucket-mounts.apparmor`, run the `install` and
   `apparmor_parser` lines again. Every stack on the host uses this one
   profile, the [dev stack](#optional-dev-stack-alongside-stable) too.

To start a stack with the service:

1. Add the overlay to `COMPOSE_FILE`, after `docker-compose.deploy.yml` and
   before `docker-compose.site.yml`, and keep it there for every later
   command, [Updating](#updating)'s too:

   ```bash
   export COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.deploy.yml:docker/docker-compose.bucket-mounts.yml:docker/docker-compose.site.yml
   ```

2. In `docker-compose.site.yml`, beside its other lines, bind a host folder
   outside the checkout into both services, and add the folder and the
   service's socket to Curio's `command`. Write each bind in full: Compose
   replaces the overlay's bind of the same target with yours, and without its
   `propagation` the mounts do not reach Curio.

   ```yaml
   services:
     curio:
       command: ["--backend-url", "https://lab-name.your-uni.edu/curio/api", "--base-path", "/curio", "--exec-memory-mb", "24576", "--bucket-mounts-dir", "/bucket-mounts", "--bucket-mount-socket", "/run/curio-bucket-mounts/rc.sock"]
       volumes:
         - type: bind
           source: /srv/curio-bucket-mounts
           target: /bucket-mounts
           read_only: true
           bind:
             propagation: rslave
             create_host_path: true
     bucket-mounts:
       volumes:
         - type: bind
           source: /srv/curio-bucket-mounts
           target: /mounts
           bind:
             propagation: rshared
             create_host_path: true
   ```

   Docker makes the folder, root's, when the stack starts. A folder you make
   yourself must be root's too: the service writes in it as root with
   `SYS_ADMIN` its only capability. Each stack on the host needs a folder of
   its own.
   Without these binds the overlay mounts buckets in the checkout's
   `bucket-mounts/`, where a backup of the checkout walks into every mounted
   bucket.

3. Recreate the stack: `docker compose up -d --force-recreate`.

It works when `docker compose ps` shows `bucket-mounts` as `(healthy)` and
`/monitor`'s **Deployment** shows **Bucket mounts** *on, self-test passed*.
The self-test passes when the service mounts a test folder, node code's
account reads it in Curio's container, and the service reaches Curio's proxy,
its one way out to the buckets. While Curio tests the service after a start,
the line says *on, self-test running*.

### Web search

Curio's agents search the web through the URL that `--agent-search-url`
names, with `{q}` where the query goes. `docker-compose.searxng.yml` runs
[SearXNG](https://docs.searxng.org), a metasearch engine, beside Curio, in a
container of its own, `searxng`, that publishes no port: only the containers
on the stack's network reach it. Its settings are
`scripts/searxng/settings.yml`, SearXNG's defaults with answers in JSON.

To start a stack with it:

1. Make its secret key, in a file only you read, in the checkout's `.secrets/`,
   which git and Docker leave out. Every `docker compose` command reads it.

   ```bash
   cd /srv/curio
   (umask 077 && mkdir -p .secrets && printf 'SEARXNG_SECRET=%s\n' "$(openssl rand -hex 32)" > .secrets/searxng.env)
   ```

2. Add the overlay to `COMPOSE_FILE`, after `docker-compose.deploy.yml` and
   before `docker-compose.site.yml`, and keep it there for every later
   command, [Updating](#updating)'s too:

   ```bash
   export COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.deploy.yml:docker/docker-compose.searxng.yml:docker/docker-compose.site.yml
   ```

3. Add the service's URL to Curio's `command` in `docker-compose.site.yml`:

   ```yaml
       command: ["--backend-url", "https://lab-name.your-uni.edu/curio/api", "--base-path", "/curio", "--exec-memory-mb", "24576", "--agent-search-url", "http://searxng:8080/search?q={q}&format=json"]
   ```

4. Recreate the stack: `docker compose up -d --force-recreate`.

It works when `docker compose ps` shows `searxng` as `(healthy)`, this
prints `results:` with a count and the answer's size:

```bash
docker compose exec -T curio python scripts/searxng/check.py 'http://searxng:8080/search?q={q}&format=json'
```

and this prints `searxng:8080`, the host and port Curio's agents search,
which `/api/monitor` names as `searchProvider`:

```bash
docker compose exec -T curio python -c 'import json, urllib.request; print(json.load(urllib.request.urlopen("http://127.0.0.1:5002/api/monitor"))["deployment"]["searchProvider"])'
```

SearXNG asks public search engines from the server's address. An engine that
refuses it for a while answers nothing, and the others answer meanwhile; with
`results: 0` the line names the engines that did not answer.

To search elsewhere, give `--agent-search-url` another provider's URL
template, with `{q}` where the query goes and any key in the URL, that answers
in JSON of at most 256 KiB. Without `--agent-search-url`, agents search
DuckDuckGo's keyless Instant Answer API, and `searchProvider` reads
`api.duckduckgo.com`.

### Servers for long runs

A model that takes hours can run on a server of its own, on another machine. A
node then loads what its runs have made so far: Curio asks the server about
them, downloads their files, and puts the node out of date once there is more
([USAGE.md](USAGE.md#runs-on-another-machine)).
[`docker/wrf-server/`](../docker/wrf-server/README.md) makes such a server of a
machine of yours, for the weather model WRF.

Curio asks only the servers in the file that `--run-servers-file` names, and
none without the flag. The file holds one section per server, named by the
address people type for it, in lower case and with no port. Whoever runs the
server gives you the section, with the key it has for this Curio:

```ini
[runs.example.org]
port=8443
key=<64 hex digits>
certificate=<the server's certificate, DER in base64, on one line>
```

| Line | What it sets |
|---|---|
| `key` | What the server knows this Curio by. Required. |
| `certificate` | The one certificate the server shows, made for the section's name. Required. Curio speaks with nobody who shows another, whoever signed it. |
| `port` | The port the server answers at, 443 when left out. |

Lines starting with `#` or `;` are comments.

On the machine of a server made with `docker/wrf-server/`,
`docker/wrf-server/wrf key <this Curio's host>` prints the section. Such a server
answers only the addresses that its owner allowed: this Curio's requests come
from the address of the machine it runs on.

To set it up on a server:

1. Write the file as you write the [LLM endpoint file](#llm-configurations):
   outside the checkout, or in a folder git and Docker ignore, readable by its
   owner only. A `--deploy` start refuses a file node code could read, by the
   same rules.
2. Mount it read-only into the container and pass its path. A stack with both
   files names both in one `secrets:` list:

   ```yaml
   services:
     curio:
       secrets:
         - llm_endpoints
         - run_servers
       command: ["--llm-endpoint-file", "/run/secrets/llm_endpoints", "--run-servers-file", "/run/secrets/run_servers"]
   secrets:
     llm_endpoints:
       file: /srv/secrets/llm-endpoints
     run_servers:
       file: /srv/secrets/run-servers
   ```

3. Recreate the stack.

The start stops with a message that names the section, and holds none of its
values, when a section is not named by a host's name, lacks `key` or
`certificate`, holds a line that is unknown or that does not read, or repeats,
when the file is missing or cannot be read, and, under `--deploy`, when the
execution account could read it. The frontend, the sandbox and node code never
see the file, its path or its values.

What a deployment should know:

- **A server is asked** each time such a node runs, whoever runs it, and each
  time its dataflow opens. It gets the settings of the runs, and the id and
  version of the node's package.
- **It is sent new runs** by people signed in with an account of their own,
  from a saved dataflow that they own or were invited to edit. It is then told
  the account's username too, with a word each that stands for the dataflow and
  the node. Guests, a dashboard's visitors, people who only watch a dataflow,
  Curio's own account and agents send none.
- **Nobody waits long for a server that does not answer.** An ask ends after 20
  seconds, all the downloads of one run of a node after 10 minutes, and the asks
  of a dataflow that opens after 2 seconds.
- **One answer brings** at most 40 runs, with 20,000 files of up to 32 MiB each
  and 2 GiB together. A file is kept only when it has the digest the server named.
- **The files are on this machine's disk**, in `.curio/server-runs/`, at most
  10 GiB ([Security checklist](#security-checklist)).

## 2. Configure Caddy

Caddy terminates HTTPS and forwards traffic into the Docker container. The two `handle_path` blocks below split incoming requests by URL prefix: anything under `/curio/api/` goes to the backend on port 5002, everything else under `/curio/` goes to the frontend on port 8080. The `handle_path` directive strips the prefix before forwarding, so your backend code sees normal paths like `/live` and `/upload`.

The backend's WebSocket connections, which collaboration travels over, are at the backend's address plus `/socket.io` (here `/curio/api/socket.io/`). Caddy's `reverse_proxy` passes their upgrade as it is. Another reverse proxy must forward the `Upgrade` and `Connection` headers on that path.

A reverse proxy in front of Curio must pass response headers of up to 260 KiB on the backend's `/get`, `/api/projects/<id>/outputs/get` and `/api/projects/<id>/dashboard/outputs/get`, which send a table's rows to the page, and of up to 68 KiB on its `/raster`, `/api/projects/<id>/outputs/raster` and `/api/projects/<id>/dashboard/outputs/raster`, which send a raster; Caddy's `reverse_proxy` does.

You have two TLS options depending on what your IT department provides. Pick one.

**Path A: Let's Encrypt** (port 80 reachable from the public internet, no institutional cert):

```caddy
lab-name.your-uni.edu {
    encode zstd gzip
    handle_path /curio/api/* { reverse_proxy localhost:5002 }
    handle_path /curio/* { reverse_proxy localhost:8080 }
    redir /curio /curio/ 301
}
```

**Path B: institutional cert** (port 80 blocked, or IT issues a cert for the hostname):

```caddy
lab-name.your-uni.edu {
    encode zstd gzip
    tls /etc/ssl/certs/lab-name.crt /etc/ssl/private/lab-name.key
    handle_path /curio/api/* { reverse_proxy localhost:5002 }
    handle_path /curio/* { reverse_proxy localhost:8080 }
    redir /curio /curio/ 301
}
```

For Path B, make sure the `caddy` system user can read the key. Otherwise Caddy fails to start with `permission denied`:

```bash
sudo chgrp caddy /etc/ssl/private/lab-name.key
sudo chmod 640 /etc/ssl/private/lab-name.key
# If /etc/ssl/private itself is mode 700:
sudo chmod 750 /etc/ssl/private
sudo chgrp caddy /etc/ssl/private
```

Apply:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

## 3. Build and run

This is where the frontend bundle gets compiled. The first build takes 10-15 minutes because it has to install Python and Node dependencies and run the full webpack build, subsequent builds are faster thanks to layer caching.

The build also installs the sandbox's Node.js packages (autk-db and autk-grammar) into `node_modules/` beside the repository's `package.json`; `curio.py start` runs `npm install` there on every start.

> [!WARNING]
> **Always deploy with both compose files.** `docker-compose.yml` alone starts
> Curio the way a local dev instance starts: the image's default command has no
> `--deploy`, so [`cli/environment.py`](../utk_curio/cli/environment.py) sets `CURIO_NO_AUTH=1` and
> **anyone who can reach the URL gets straight in with no login**. The
> [`docker-compose.deploy.yml`](../docker/docker-compose.deploy.yml) overlay is what adds
> `--deploy` (auth + projects on), `--no-allow-publish` (locks the author-only
> catalog mutators), and `restart: unless-stopped`, and `docker-compose.site.yml`
> adds the site's own arguments. Exporting `COMPOSE_FILE` once
> per shell applies it to every later `docker compose` command.

The overlay also lets the container arrange the cgroups below its own (`cgroup: private` and `security_opt: [writable-cgroups=true]`), so that each isolated node runs in a cgroup at its memory budget. Docker Engine 28 or newer grants this; an older Docker refuses the option, and the stack does not start. Root in the container can make cgroups below its own and set their limits, never the container's own limits, and node code can write no cgroup at all.

The overlay also holds the stack to 32768 processes and threads in all (`pids_limit`), its servers' and every node's together.

```bash
cd /srv/curio
export COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.deploy.yml:docker/docker-compose.site.yml
docker compose build
docker compose up -d
```

Confirm auth actually came up before you hand out the URL. The container logs
the resolved flags on boot:

```bash
docker compose logs curio | grep CURIO_NO_AUTH   # must print CURIO_NO_AUTH=0
```

Verify from outside the server:

```bash
curl https://lab-name.your-uni.edu/curio/api/live
```

Then load `https://lab-name.your-uni.edu/curio/` in a browser. If something looks off, `docker compose logs -f` shows the running container's output.

If one of Curio's servers exits by itself (a backend process, the sandbox or the page server), Curio stops the others and exits with status 1, and Docker starts the container again.

**One backend process for each dataflow.** The backend keeps each open dataflow's live copy, the one everyone editing it shares, in its own memory. So one backend process serves each dataflow: never run a second Curio, worker or replica on a deployment's data directories, where each would keep its own copy of a dataflow and the two would drift apart.

`--backend-processes N` runs N backend processes in the one container, each keeping the dataflows it owns, behind nginx on the backend's port, which sends each request to the process that owns its dataflow. The Docker image has nginx. A desktop runs one, the default, with no nginx; a hosted stack adds `"--backend-processes", "N"` to the `command` of its `docker-compose.site.yml`, and Caddy needs no change. Each process holds its own memory, so N processes take about N times what one idle backend does. Limits stay those of one process at any N: a dashboard's visitors, an account, a portal and Nominatim are allowed what one backend allows them.

### The GPU

On x86_64 the image carries PyTorch and torchvision built for CUDA 12.9, with CUDA 12.9's runtime libraries and NVRTC, which node code uses with nothing to install. A container gets the GPU from the host, which needs:

- an NVIDIA driver, 525 or newer (`nvidia-smi` prints its version);
- the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), set up for Docker. Restarting Docker stops every container on the host until it is back:

```bash
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

This lists the GPU when a container can get it:

```bash
docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,utility python:3.12-slim nvidia-smi -L
```

`docker-compose.deploy.yml` asks Docker for the host's GPUs, and Docker refuses to start the stack on a host that cannot hand them over. On a host with no NVIDIA GPU, add this line to the `curio` service in `docker-compose.site.yml`, which takes the request back:

```yaml
    deploy: !reset {}
```

## Updating

Pull the new code, then rebuild and recreate:

```bash
cd /srv/curio
export COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.deploy.yml:docker/docker-compose.site.yml
git pull
docker compose build --no-cache
docker compose up -d --force-recreate
```

`--force-recreate` matters: without it Compose reuses a container whose image
digest has not changed in its view, and the deploy silently keeps serving the old
build.

If `packages/` is dirty from a package published through the UI, `git pull`
refuses to fast-forward. Discard the change:

```bash
git checkout -- packages/ && git clean -fdq packages/
```

## Optional: dev stack alongside stable

A second checkout running on different ports under a different path lets you test changes without disrupting users. The two stacks share the hostname but live at separate URLs (`/curio/` for stable, `/curio-dev/` for dev) and run as separate Docker containers.

| | Stable | Dev |
|---|---|---|
| Path on server | `/srv/curio` | `/srv/curio-dev` |
| Compose project | `curio` | `curio-dev` |
| Published ports | 5002 / 8080 | 5012 / 8090 |
| Public URL | `lab-name.your-uni.edu/curio/` | `lab-name.your-uni.edu/curio-dev/` |

Clone into `/srv/curio-dev` and write its `docker/docker-compose.site.yml`, which also moves the stack to host ports of its own:

```yaml
services:
  curio:
    ports: !override ["127.0.0.1:5012:5002", "127.0.0.1:8090:8080"]
    command: ["--backend-url", "https://lab-name.your-uni.edu/curio-dev/api", "--base-path", "/curio-dev", "--exec-memory-mb", "24576"]
```

Add two more `handle_path` blocks to the same Caddy site (`/curio-dev/api/*` → 5012, `/curio-dev/*` → 8090). Then:

```bash
cd /srv/curio-dev
export COMPOSE_FILE=docker/docker-compose.yml:docker/docker-compose.deploy.yml:docker/docker-compose.site.yml
docker compose -p curio-dev build
docker compose -p curio-dev up -d --force-recreate
```

The `-p curio-dev` flag isolates this stack's Compose project so it doesn't conflict with stable.

**Every dev deploy starts the dev stack empty.** When [`deploy.yml`](#optional-cicd-with-github-actions--tailscale) deploys to `/srv/curio-dev`, it deletes `instance/`, `.curio/` and the datasets accounts published into `datasets/`. Accounts, projects and every stored file are gone after each deploy. The stable deploy keeps all three.

## Optional: CI/CD with GitHub Actions + Tailscale

The repo includes [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml) for push-to-deploy via Tailscale, so the GitHub Actions runner can reach your server without exposing public SSH. This is overkill for a one-person deployment but useful when multiple people merge to `main` and you want each merge automatically reflected on the dev stack.

To adapt it: install Tailscale on the server (`sudo tailscale up --advertise-tags=tag:curio-server --ssh`), create a Tailscale OAuth client with the `auth_keys` scope and tag `tag:ci`, add an ACL allowing `tag:ci -> tag:curio-server:22`, create a `deploy` user on the server with the `docker` group, and set three GitHub secrets: `TS_OAUTH_CLIENT_ID`, `TS_OAUTH_SECRET`, `DEPLOY_SSH_KEY` (private key whose pubkey is in `~deploy/.ssh/authorized_keys`). Then update the hostname (`utk` → your Tailscale machine name) and the `--backend-url` addresses the workflow writes into each stack's `docker-compose.site.yml`.

To give both stacks an LLM endpoint of their own (the **Curio** rows and Curio's default in [LLM configurations](#llm-configurations)):

1. In the repository's **Settings → Environments**, open `dev` and add the secrets `CURIO_DEPLOY_API_KEY` (the endpoint's key) and `CURIO_DEPLOY_BASE_URL` (its OpenAI-compatible base URL). Do the same for `stable`.
2. In **Settings → Secrets and variables → Actions → Variables**, add the repository variable `CURIO_DEPLOY_MODELS`, a JSON list of the endpoint's model names, such as `["model-a", "model-b"]`. The first is Curio's default.
3. Deploy. Each deploy writes the two secrets and the models as one endpoint, the section `[Electronic Visualization Lab]`, to `.secrets/llm-endpoint` in the stack's checkout, a file only the `deploy` user reads, and starts the stack with `--llm-endpoint-file`. The job's log masks the URL and its host.
4. Sign in to the stack and open **API Settings**: the **API keys** tab shows the **Curio** row, **Provided by Electronic Visualization Lab**, with the first model marked **Curio default**.

Without both secrets, the deploy removes `.secrets/llm-endpoint` and the stack has no endpoint of its own.

To give a stack [servers for long runs](#servers-for-long-runs), open its environment in **Settings → Environments** and add the secret `CURIO_DEPLOY_RUN_SERVERS`: the whole text of its servers' file, with the key each server has for this stack. Each deploy writes it to `.secrets/run-servers` in the stack's checkout, a file only the `deploy` user reads, and starts the stack with `--run-servers-file`. Without the secret, the deploy removes the file and the stack asks no server.

Both stacks mount `/srv/curio-model-weights` at `/model-weights` and start with `--model-weights-dir /model-weights`, so a model's weights download there once for each set of files its `model.fetch` names, at a start of either stack for a model the examples run and on the first node that runs any other, into a folder of that set's key: a stack on another version of the package never downloads over the other's ([Model weights a package fetches](#model-weights-a-package-fetches)). Each deploy gives the folder to root, the account both containers' servers run as, readable by every account and writable by no other.

Each stack keeps the [monitor page](#the-monitor-page)'s histories across deploys, in a folder of its own outside its checkout, `/srv/curio-monitor/dev` or `/srv/curio-monitor/stable`, which Docker makes, mounted at `/monitor` and named with `--monitor-dir /monitor`.

Both stacks also start with `--media-cache-max-file-gb 8`, so **Cache files** copies the SideSeeing walks, videos of up to 7 GiB, from data.urbantk.org. Each account still holds at most 20 GB of cached files.

They also start with `--discovery-max-download-mb 2048`, so a download, or a file of a bucket table, may be up to 2 GiB on them: a month of detections in data.urbantk.org's `idot` bucket is a JSON Lines file of up to 1.7 GB.

Both stacks start with `--guest-packages model.curio.sam3@1,model.curio.tile2net@1`, so every guest runs SAM 3's **Track Objects** and **Segment Images** and Tile2Net's **Extract Sidewalks** on the host's GPU ([Packages every guest has](#packages-every-guest-has)). A release that does not ship Tile2Net starts with SAM 3 alone.

Each stack runs its own [bucket mount service](#bucket-mounts) when the deployed release has it, mounting in `/srv/curio-bucket-mounts/dev` or `/srv/curio-bucket-mounts/stable`. Before a deploy stops the running stack, it checks the host: `/dev/fuse`, a shared mount at `/srv`, and the AppArmor profile, loaded and with `/etc/apparmor.d/curio-bucket-mounts` the same as the checkout's `scripts/bucket-mounts/curio-bucket-mounts.apparmor`. A failed check fails the deploy with the command to run. Once the new stack is up, the deploy fails unless `bucket-mounts` is healthy and **Bucket mounts** says *on, self-test passed*.

Each stack runs its own [web search service](#web-search) when the deployed release has it, with a key the deploy makes once in the checkout's `.secrets/searxng.env`, and starts Curio with `--agent-search-url` naming it. Once the new stack is up, the deploy fails unless `/api/monitor` says Curio has the URL and the URL answers from Curio's container with JSON; an answer with no results is a warning. When the deployed release's `/api/monitor` reports the search provider Curio's agents ask, the deploy also fails unless that provider is `searxng:8080`.

Before a deploy stops the running stack, it also checks that Docker Engine is 28 or newer, and once the new stack is up, it fails unless `/version` says `"memory_limit": "cgroup"`. When the deployed release's sandbox reads the host's `fs.protected_hardlinks`, the deploy also fails before it stops the running stack while that setting is 0, with the command to run on the host, `sysctl -w fs.protected_hardlinks=1`, and a file in `/etc/sysctl.d` to keep it.

Both stacks start with `--backend-processes 16` when the deployed release has the flag, so each serves on 16 backend processes behind nginx ([Build and run](#3-build-and-run)). Once the new stack is up, the deploy fails unless all 16 answer `/api/monitor`.

Once a stack is up, the deploy runs [Curio's dataflows](#curios-dataflows) on it, those steps only a browser runs included, in a job of its own (`examples-dev`, `examples-stable`) on the self-hosted GPU runner of the stacks' host, which runs as the `deploy` user and needs Google Chrome. A dataflow that fails turns the deploy red, and the job's page names it, its node and what the node said. The new version stays up either way. When a later deploy has replaced the stack, that deploy's own job runs them, and the earlier job ends with a notice.

A merge to `main` deploys the dev stack once: Bump version bumps the patch version and dispatches the dev deploy of that commit. Stable runs manually via Actions → Deploy → Run workflow.

`deploy.yml` takes two inputs: `ref` (branch, tag, or SHA; empty deploys the latest `v*` tag) and `target` (`both` / `dev` / `stable`). Both jobs check out the requested ref and rebuild with `--no-cache --force-recreate`.

## Cutting a release

Version bumps are automated by [`.github/workflows/bump-version.yml`](../.github/workflows/bump-version.yml), which owns `utk_curio/__init__.py`. The bump type is explicit:

| You do | Bump | Tag | Deploys |
|---|---|---|---|
| Push to `main` (touching anything the deployed image holds) | patch | none | dev only |
| Actions → Bump version → Run workflow, `bump: minor` | minor | `vX.Y.0` | dev **and** stable |
| Actions → Bump version → Run workflow, `bump: major` | major | `vX.0.0` | dev **and** stable |

So a routine merge quietly ships to `curio-dev` and nothing else. Cutting a stable release is a manual step: dispatch the workflow with `minor` or `major`, and it bumps the version, tags the bump commit, and dispatches `deploy.yml` with `target: both` to put that exact tag on both stacks.

> [!NOTE]
> Pushes made with `GITHUB_TOKEN` never trigger workflows, which is why the bump job dispatches `deploy.yml` over the API rather than relying on its own commit to set things off. `workflow_dispatch` events are exempt from that recursion guard, so no PAT is needed.

## The monitor page

Every instance serves `/monitor`, a page that reports what the deployment is
doing, what it did over the last 90 days, and what has recently gone wrong. It
exists on a laptop and on a server alike; there is no flag to turn it on. The
top bar's **Monitor** opens it; on the canvas and the dashboard it opens the
same content on the right side, and the dataflow stays open.

It has two tabs. **Status**, `/monitor`, shows:

- **Status** - whether each outside service Curio relies on answers, in two
  cards: **Curio's services** (Language models, Web search, OpenStreetMap
  Overpass, OpenStreetMap Nominatim, Hugging Face) and **Discovery sources**,
  one item for each host of the Discovery sources Curio ships, but those that
  need a key and the aerial photos, named by its source, or by its host when
  it serves several. Each item reads **Online**;
  **Offline**, with when it was last online; **Query issue**, when the site
  answers but Curio cannot read the answer or it sends no results, with when
  it last worked; **Waiting for the first check**; or **Not set up**
  (Language models with no `--llm-endpoint-file`, Web search with no URL it
  can ask). An item's hover card gives the reason (no answer, timed out, the
  HTTP status, how many endpoints are offline), when it was last checked,
  and what Curio uses it for.
- **AI** - each model of `--llm-endpoint-file`, in the file's order, the
  first one marked **Curio default**: whether it answers, in the status
  row's words and with its hover card, and its input tokens, output tokens,
  requests and failed requests over the last 7 days. Not shown without
  `--llm-endpoint-file`.
- **Deployment** - version, the requested and active isolation mode, the
  memory limit isolated nodes run under (**Node memory**: a cgroup limit, or
  the address-space cap and why), whether the host's hard link protection is
  on (**Hard link protection**: on, off, or unknown where it cannot be read),
  and which optional features are configured. Settings that have a value somebody chose
  (the execution account, and whether Curio offers LLM models of its own) are
  reported only as "configured" or "none", never as their value.
- **Hardware** - CPU model and core count, memory, swap, load average (raw and
  per core), and the resident memory of the backend and sandbox processes. The
  hostname is not reported. Under it, **Open files** charts the files,
  sockets and pipes the backend and the sandbox hold open, sampled every hour
  over the last 90 days, against their limit as a dashed line (one per
  server when the two differ), on a log scale, each deploy marked as on the
  Usage tab. A sample above 80% of a
  server's limit adds an entry to Recent errors, and the next one comes only
  after that server's count has fallen below 70%. Past its limit, each file or
  connection a server opens fails with `[Errno 24] Too many open files`.
- **Execution** - node runs since launch, failures, a duration histogram, how
  many isolated slots are busy, and a tally of how child processes died
  (timeout, OOM, CPU limit, refused confinement).
- **Accounts and content** - account, session, sign-in, project and dataset
  counts.
- **Storage** - disk usage across the `.curio` tree, as a distribution over
  user stores plus a per-area breakdown. A file with several names counts
  once, in the first area that holds it (users, then data). When the walk
  reaches its cap of entries, or meets a folder it cannot open or list or a
  file whose details it cannot read, it counts the rest, and the user
  stores' caption says **measurement truncated**.
- **Recent errors** - the last failures from node executions, the sandbox, the
  backend, and the browser.

The home process checks the status row's items and the AI row's models once
an hour:

- **Language models**: each endpoint of `--llm-endpoint-file` lists its
  models with its key, which spends no tokens, at the section's `base_url`
  (an `anthropic` or `gemini` section's included), else at the provider's own
  API.
- **Web search**: one search, as the agents' web search asks it.
- **OpenStreetMap Overpass**: its status page.
- **OpenStreetMap Nominatim**: its status endpoint, in the place search's
  slot of one request a second.
- **Hugging Face**: a `HEAD` of one file of a model package Curio ships, with
  no token. A gated repository's 401 or 403 reads Online.
- **Each Discovery source**: its cheapest real request, such as a search for
  one result or a listing of one key, read by the source's own code. A host
  of several sources reads Online only when every one does.
- **Each model of the AI row**: one reply to "Reply with OK.", with at most
  32 output tokens, asked as an agent's turn asks it and sent once. Each read
  of the reply waits at most 15 seconds, and a check not done in 20 seconds
  reads Offline, timed out. A reply the cap cut reads Online; a reply that
  stops before the model finished, or that the provider withholds, reads
  Query issue; an error a gateway sends inside its answer reads Offline,
  with the HTTP status the error names when it names one. These replies
  count in none of the page's figures.

An endpoint's listing and a model's reply wait at most 15 seconds at each
step, and one not done in 20 seconds reads Offline, timed out. Each request
of the other checks ends within 15 seconds from when it may go: a host of
several Discovery sources asks them one after another, and Nominatim's waits
for its slot first.

A start sends nothing until `/api/monitor` is first asked, then checks every
hour from then on. The monitor page asks it when opened, and so do the
[CI/CD](#optional-cicd-with-github-actions--tailscale) workflow's checks once
a hosted stack is up. [Outbound requests](#outbound-requests) has the traffic.

**Usage**, `/monitor/usage`, shows what this Curio did for the people using
it, so a slowdown shows as it comes. A switch shows every chart and table of
the tab over the last 24 hours in 5-minute steps, the last 7 days hour by hour
(shown first) or the last 90 days day by day.

- **Activity** - over the last 24 hours, the sessions seen, of accounts and of
  guests, and how many node runs, agent turns, Run All runs and requests there
  were, with their average time. Then charts of the sessions seen at each
  step, and of each measure's count, average time and 95th percentile time at
  each step, on a log scale, and a table of each measure's count, failures,
  average and 95th percentile time. The measures:
  - **Python node runs** and **JavaScript node runs**: a node's code run
    from a tab or by a run on the server, from the backend's call to its reply;
    failed when its output names no file. A node that shows the result its
    last run kept, without running, is no node run.
  - **Run All runs**: a dataflow's run on the server (Run All, a run up to a
    node, an automatic run, a dashboard viewer's run), from its start to its
    end; failed when it ends failed or stops on an error. A cancelled run did
    not fail.
  - **Agent turns**: an agent's chat turn, from its start to its end; failed
    when it ends with an error. A Solve is not a turn.
  - **Requests**: the backend's answer to a request, from before it is
    handled to its response; failed with a 5xx. Left out: the monitor's own
    routes, `/version`, `/health` and `/live`, the backend processes' calls to
    each other, streamed answers (event streams, the artifacts and files it
    passes on as they come) and Socket.IO.
- **LLM performance** - the requests of this Curio's own models, those of the
  file `--llm-endpoint-file` names: over the last 24 hours, their number, their
  average response time and their output tokens per second; then a chart of
  each model's average response time and a table of each model's requests,
  failed requests, average and 95th percentile response time, time to the
  first token and output tokens per second. A request on a key a user set for
  their own is not counted.

The charts of 24 hours and 7 days mark each deploy, a start of the backend
with another version than the start before it, with a dashed vertical line
whose tooltip names the version.

"Copy diagnostics" puts the whole picture on the clipboard as markdown, ready
to paste into an issue; "Download" saves the same thing as JSON. Each holds
what the page read: the shown tab's figures, and the other tab's once it was
opened.

The execution figures and the error log are since the process started, which
is why uptime is on the page, and a restart resets them. The Usage tab's
figures and the open files are kept across restarts: the last 90 days, counted
back from the current hour, one file each (`usage.json`, `sessions.json`,
`starts.json`, `llm.json`, `open-files.json`) in the folder `--monitor-dir`
names, `.curio/monitor` by default, readable by the backend's own account
alone. Each backend process writes what it counted there at most a minute
later, and when it stops. The home process counts the sessions seen after
every 5 minutes, from the time each sign-in was last seen, and writes each
start with its version. The status row's and the AI row's states and times
are kept there too, in `status.json`, so "last online" outlives a restart and
a deploy; one that
does not parse is set aside as `status.json.unreadable-<time>`, named in
Recent errors, and a new one begun. A
deployment whose deploys delete `.curio` names a
folder outside it with `--monitor-dir`, as both hosted stacks do
([CI/CD](#optional-cicd-with-github-actions--tailscale)).

With `--backend-processes N` the page shows the whole backend: node runs,
backend memory and errors of every process, the work and the LLM requests
every process counted, and in each hour the open files of the busiest process
against its own limit. A process that does not answer is named at the top of
the page, and its node runs, memory and errors are left out.

### What the page exposes, and who can read it

**`/monitor` and its seven routes are public and unauthenticated**, like
`/version`. On a deployment, anyone who can reach the URL can read them.

The statistics are aggregates: no route reports a username, an email address,
a visitor's IP address, or a per-user row. The LLM performance section names this
Curio's own models that answered, and the deploy marks the versions of Curio.
A model name that looks like a URL, a host, an email address, an IP address or
a key, or that has spaces, shows as `other`. `/api/monitor` names the search
provider Curio's agents ask (`searchProvider`) by the host and port of
`--agent-search-url`'s URL, an IP address when the URL names one, and never by
the rest of the URL, which can hold a key.

The status row names Curio's own services, and the Discovery sources Curio
ships with their hosts, each with its state, its reason in fixed words and its
times. It never shows the LLM endpoint's address, name or key, the search URL,
or an error's text. Discovery sources an operator adds under
`.curio/discovery/` are not in it. The AI row names this Curio's own models
as LLM performance names them, each with its state, its reason in fixed
words, its times and its 7 days' figures, and shows no more of an endpoint
or an error than the status row.

**The error log is the exception.** `GET /api/monitor/errors` returns raw
failures. Those
entries will contain absolute server paths including the home directory of the
account Curio runs as, fragments of other users' node code, and any values
their tracebacks interpolated. An address that opens a map tile or a
collection's file with no sign-in is written there without its token.

There is no redaction setting. If that exposure is not acceptable for your
deployment, block the page and its API at the reverse proxy. In the Caddy site
of step 2, add:

```caddyfile
handle /curio/monitor* { respond 404 }
handle /curio/api/api/monitor* { respond 404 }
```

Browser error reports arrive on `POST /api/monitor/errors/client`, which is
also public. It is rate limited per address and globally, caps what it stores,
and keeps browser reports in a separate window from server-side failures, so
flooding it cannot push real errors out of the log.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Caddy: `permission denied` on key | `caddy` user can't read the private key. Fix perms (see Path B above). |
| `Loading failed for the <script> .../main.<hash>.js` | `--base-path` in `docker-compose.site.yml` does not match the Caddy path. Fix it and run `docker compose up -d --force-recreate`. |
| `SSL_ERROR_INTERNAL_ERROR_ALERT` | Caddy has no cert for that hostname. Check the Caddyfile block exists, DNS resolves, and (Path A) port 80 is reachable from the public internet. |
| `systemctl reload caddy` hangs | Caddy stuck in cert-fetch retry. Use `restart` instead, then check `journalctl -u caddy`. |
| Mixed-content errors in browser console | `--backend-url` in `docker-compose.site.yml` is an `http://` address. Use the `https://` one and run `docker compose up -d --force-recreate`. |
| `could not select device driver "nvidia"` when the stack starts | The host has no NVIDIA Container Toolkit, or no NVIDIA GPU. Set up the toolkit ([The GPU](#the-gpu)), or add `deploy: !reset {}` to the `curio` service in `docker-compose.site.yml`. |
| `/monitor`'s **Node memory** says *address-space cap* | If the line says the cgroups *could not be laid out* or *could not be made*, play a Python node: each run tries again, and the line says *cgroup limit* once a node ran in one. Otherwise the container's cgroups are not writable, for the reason the line gives: start it with `docker-compose.deploy.yml`, on Docker Engine 28 or newer. |
| The stack does not start, and Docker's error names `writable-cgroups` | Docker Engine is older than 28. Upgrade it. |
| A node that imports torch fails with `failed to map segment from shared object` | Its nodes run under the address-space cap (**Node memory** on `/monitor`), and its memory budget is too small for PyTorch's CUDA libraries. Give the container writable cgroups, or pass `--exec-memory-mb 24576` in `docker-compose.site.yml`. |
| `docker events` shows an `oom` event for the container, or a stopped container's `docker inspect` says `"OOMKilled": true` | A node used more than its memory budget and was stopped, with every process it started; the node's error says so. The container and its servers kept running. |
| A node, or a line of the log marked `[Examples]`, says *Curio could not download ..., a file of the weights of ...* | The model's weights could not be downloaded, for the reason the message gives. When the server cannot reach huggingface.co or the hosts its manifest's URLs name, or the repository asks for a token, fetch them ahead with the script the message names ([Model weights a package fetches](#model-weights-a-package-fetches)). |
| A node, or a line of the log marked `[Examples]`, says *Curio could not write the weights of ...* | The server cannot write the folder the weights download into: give the folder `--model-weights-dir` names to the container's root ([Model weights a package fetches](#model-weights-a-package-fetches)). |
| `docker compose up` cannot start `bucket-mounts` | The host lacks one of the three things [Bucket mounts](#bucket-mounts) checks: `/dev/fuse`, a shared mount where the mounts live, or the loaded AppArmor profile. |
| `/monitor` shows **Bucket mounts** *unavailable* | Curio's test of the mount service failed, for the reason the line gives. Recent errors holds the details, and `docker compose logs bucket-mounts` the service's side. |
| **Bucket mounts** says the mount service *could not reach Curio's proxy on port 3128*, or adding a bucket's files says it *cannot reach* it | The service's container does not reach port 3128 of Curio's container, where Curio's proxy listens on the backend's `--backend-host`. Keep both containers on the overlay's `bucket-mounts` network, and the backend on `--backend-host 0.0.0.0`, as `docker-compose.deploy.yml` starts it. |
| Adding a bucket's files says *Curio's bucket mount proxy refused the requests to the bucket* | Curio's proxy refused the bucket's host, for the reason that follows: an address that is not public, a host that takes no connection, or 64 tunnels open at once. The bucket is tried again a minute later. |
| A `docker compose` command stops on `env file .../.secrets/searxng.env not found` | The [web search](#web-search) overlay is in `COMPOSE_FILE` and the checkout has no key for it: make it (step 1). |
| Nodes fail and you cannot see why | Open `/monitor`. The error log there holds the last failures with their tracebacks, and survives longer than `.curio/messages.log`, which is truncated on every launch. |
| `/monitor` says the sandbox is unreachable | The sandbox process is down or not answering within 3s. The rest of the page stays current; check `docker compose logs curio`. |
| `/monitor`'s status row says a service is **Offline** | It did not answer the last hourly check in time (15 seconds a request; for Language models, 15 seconds at each step of an endpoint's listing, or 20 in all), or answered with the HTTP status its hover card gives. Check that the server reaches the service; the row changes at the next check. For Language models, the card says how many endpoints of `--llm-endpoint-file` are offline, and an endpoint whose listing from an earlier check has not returned yet reads as timed out until it does. |
| `/monitor`'s status row says a service has a **Query issue** | The service answers, but in a shape Curio cannot read, or with no results; for Language models, the endpoint lists no models. For a Discovery source, re-record the contract answers (`scripts/record_discovery_fixtures.py --only contracts`) and read the diff: its provider needs the change. |
| `/monitor`'s AI row says a model is **Offline** | The model did not reply at the last hourly check: no answer, timed out (a read of the reply waited 15 seconds, or the check was not done in 20), or the HTTP status its hover card gives, which behind a gateway is the status the gateway's error for the model's server named. Language models can read Online meanwhile, as a gateway lists the models its settings name whether or not their servers answer. Check the server that serves the model; the row changes at the next check. |
| `/monitor`'s AI row says a model has a **Query issue** | The model replied, but its reply stopped before the model finished, or the provider withheld it. Agent runs on that model can fail the same way. |
| An agent says the model's server failed, refused the request, is busy or could not be reached | A model of `--llm-endpoint-file` failed the reply. The chat says how it failed; what the server answered is in the container's log, on the line that names the turn (`docker compose logs curio`). |

## Security checklist

- **Decide who may read `/monitor`.** It is public and unauthenticated on every instance, and its error log carries raw tracebacks including server paths and fragments of user node code. Block it at the reverse proxy if that is not acceptable; see [The monitor page](#the-monitor-page).
- **Anyone with a dashboard link can start runs**, whatever the guest setting. A tile with no saved output runs the nodes before it when the page opens, and a viewer who changes a pinned control runs the dataflow again, on the server, with its owner's data, models and packages and never the owner's keys; a viewer never changes the dataflow. The limits are fixed: 10 runs a minute per visitor address of the values visitors try and 120 overall (opening the page costs nothing), two runs at once per dashboard, and half the isolated pool (`--exec-parallelism`) for every viewer's nodes together. What a run makes is kept 7 days, at most 2 GiB of viewers' runs per dashboard, and made again by the next visit that needs it. To refuse such runs, block the backend's `/api/projects/<id>/dashboard/runs` at the reverse proxy.
- **Guests' work is kept until the backend starts again.** Every guest signs in to one shared account. What a guest changes in an example, and each dataflow it makes with File > New, is a folder of its own under `.curio/users/guest/projects/` that only that guest's sign-in opens, and the files it uploads and the datasets it downloads go to that account's store, listed for that guest alone. The frames, clips and overlays its nodes derive from a collection's files go to a media folder of its own, which only that guest's pages and links read. The results its nodes compute are kept 7 days in that account's folder; a node it has not changed shows the stored result of Curio's account instead, which stays when the guest's go. Each start of the backend deletes them all, a guest's uploads and downloads only once a start finds the shared account's folder handed over (below), and there is no quota between two starts. Until the backend starts again, the node code of every guest runs as one system account, its Python in the folder that holds every guest's media folder, so it can read and change any guest's derived files and reach the other guests' running nodes. A guest's agents run its own dataflows on the server, under the limits of isolated node execution below.
- **Say how many proxies add `X-Forwarded-For`.** The limits per visitor address (sign-in attempts, the monitor's error reports, a dashboard's runs, map tiles, the tiles nodes download of aerial photos) read the address there when `--proxy-hops N` names the proxies in front of the backend that add it; the overlay passes 1, for the site's Caddy. Pass one more for each other proxy that adds it, such as a CDN in front of Caddy, and keep the backend reachable only through them. The nginx of `--backend-processes` is not one to count: the backend processes count it themselves. Without the flag the header is not read, and each request counts as the address it came from.
- **Verify auth is on**: `docker compose logs curio | grep CURIO_NO_AUTH` must print `CURIO_NO_AUTH=0`. If it prints `1`, you started without the `docker-compose.deploy.yml` overlay and the instance is open to anyone.
- Keep `--no-allow-publish` (the overlay supplies it). Without it, any signed-in user can publish into the shared node catalog, including over a package already there. See [NODE-CATALOG.md § Operator notes](NODE-CATALOG.md#operator-notes).
- `--no-allow-publish` covers the shared Data Catalog too. Without it, any signed-in user other than a guest can publish a dataset there; only the original publisher can unpublish or delete it. See [DATA-CATALOG.md](DATA-CATALOG.md#operator-notes).
- `--no-allow-publish` covers the shared Agent Catalog as well. Without it, any signed-in user can publish an agent they imported there. See [AGENT-CATALOG.md](AGENT-CATALOG.md#operator-notes).
- `--no-allow-publish` covers the skills the Skill Catalog shares too. Without it, any signed-in user other than a guest can publish a skill they imported there; only its publisher can publish over it or unpublish it. See [SKILL-CATALOG.md](SKILL-CATALOG.md#operator-notes).
- **Library installs are on, and scoped per user.** With isolation on (below), an install goes to `.curio/exec-overlays/users/<key>/` rather than the interpreter every user's nodes share. Three limits: a user's tree is the server's and every account's node code reads it, so other users' node code can read it by its path; there is no size quota, so disk is the operator's to watch; and the shared guest cannot install at all.
- **Keys saved without `--deploy` are not used with it.** Without `--deploy`, Curio signs everyone in as the shared guest, which saves data source keys and node code keys like any account. Started with `--deploy` on the same `.curio/` and database, Curio sends none of them, and guests cannot save new ones. The keys stay where they are, and a later run without `--deploy` uses them again.
- **A deployment that cannot isolate does not start.** `--deploy` needs Linux, fork, setrlimit, pyseccomp and the `curio-exec` account; without them it exits with what is missing instead of serving accounts that share one interpreter, unless `CURIO_ISOLATION=off` turns isolation off (below). Run the Docker image, which has all of it, or drop `--deploy` and run Curio as the single-user tool it then is.
- **The first start after the deploy hands the accounts' folders over.** Before any run, the sandbox's start gives each folder of `.curio/exec-scratch/users/` and what it holds to its account's system account, moves what the account's runs left at its top into its `work` folder, so relative paths keep working, removes what past runs left in `exec-scratch` and at the top of `/tmp` and `/dev/shm`, and logs what it did. The sandbox serves only once that pass ends, so no node's code runs meanwhile; the backend serves. The pass reads each file and folder of the accounts' folders once, about 35 to 50 seconds per million on a local NVMe disk the system has cached, 2 to 3 minutes on a local SSD it has not, and up to 15 to 20 minutes on a cloud volume, and copies each file several accounts' folders name, about 1 second per GB on a local NVMe disk, 2 to 4 on a local SSD and 4 to 10 on a cloud volume. Each copy needs as much free room on that disk as its file, and a full disk is one reason an account's folder cannot be handed over. A start stopped partway, by a new deploy among other ways, leaves the accounts it finished as they are, and the next start walks every other account's folder again from the top: each becomes its account's only once all are walked, but a folder of the server's own that holds nothing, which the first run or request that opens it hands over. While it runs, `.curio/exec-scratch/.accounts-progress` says how far it has come, written again about every 30 seconds and removed at its end, and each line it logs is added to `.curio/exec-scratch/.accounts.log`, which no start empties. The deploy workflow's wait for a healthy stack goes on while that line changes, until 7 minutes pass with no change or 3 hours in all, prints it every minute, and prints the end of that log when it gives up. Once a pass runs longer than about 13 minutes, Docker marks the stack unhealthy, and healthy at its first check after the pass; the wait does not stop on that, and ends only when the stack is healthy, has exited, or reaches those limits. A request that needs an account's files before its folder is handed over, such as an add, Save a copy, a dataset's delete or a collection's files, says an account's files are not ready yet and that the server hands each account its files as it starts. The folder of an account that cannot be handed over stays its earlier owner's, the execution account's, the server's or another's, and its runs are refused until a later start hands it over, unless it is the server's own and holds nothing; the rest go on. The log names each account and each entry of past runs that keeps the hand-over from being over, and why, and each folder where the pass could not read or remove all that past runs left, so an operator can find them; each start tries them again, and once none is left, `exec-scratch/.accounts` says so and later starts do nothing. As soon as an account's folder is its own, the home backend opens the runs' folders its saved outputs record to the editors it invited: it looks as it starts, then every 2 seconds for up to a day, and once that look is over, again at each sweep of the kept outputs, which come a minute after the start and then every 6 hours. `.curio/.saved-outputs-opened` names the accounts it has opened. The folders keep their new owners. The look logs how many folders or files it could not read, and each removal of the runs' folders no output names any more, a failed run's own folder among them, how many it could not read or remove; both name each link, or anything else they do not follow, that they meet where a saved output's `.media.json` record, or a folder on the way to it from `.curio/users/<key>/`, belongs, and the look each one where an account's folder of `exec-scratch/users/` belongs, so an operator can find it and remove it: the look opens nothing through it, and while one is in an account's store, the removals keep every one of that account's runs' folders, as a record behind it could name any of them.
- **Verify the sandbox is not exposed**: `docker compose ps` must not list a published port for 2000. The sandbox executes arbitrary node code; only the backend inside the container should reach it. The image binds it to `127.0.0.1` and publishes nothing, so a published 2000 means a local override added one.
- **Verify the sandbox token is set**: `docker compose logs curio | grep CURIO_SANDBOX_TOKEN` must print `CURIO_SANDBOX_TOKEN=<set>` (the value itself is never logged). A deployment with auth on refuses to start without it.
- **Isolated node execution is on.** `--deploy` turns it on: Linux, plus the unprivileged `curio-exec` account the image creates, which turns on a system account for each of Curio's accounts. Each node's Python then runs in a confined child process, as the system account of the account it runs for, with `curio-exec`'s group: memory and CPU capped, network, `ptrace` and new sessions or process groups denied by seccomp, and no read access to `instance/`, `.curio/data` or `.curio/users`. Its memory is a cgroup at `--exec-memory-mb`, for the node and every process it starts together, the files they read included and the GPU's memory not. Past it the node stops with all it started and says so, and Docker records an `oom` event for the container, and `"OOMKilled": true` once the container stops, though only the node stopped. Where the container's cgroups are not writable, each node has an address-space cap instead, its interpreter's footprint plus the budget, and **Node memory** on `/monitor` says why. A JavaScript node's Node.js runs as the same system account as its account's Python nodes, under the same seccomp denials but the network's, with a home folder of its own that ends with the node, and reads none of them. Every process a node starts ends when the node does: when it returns, fails, reaches its time limit or is stopped. `docker-compose.deploy.yml` also passes `CURIO_ISOLATION=fork`, which makes the sandbox **fail-closed** too: if it cannot confine, it refuses to start. With isolation on and an execution account, Curio does not start while a folder on the way to `.curio/exec-scratch` is that account's or an account's system account's, or can be written by one of them; the message names the folder. Nor does it start while the host's `fs.protected_hardlinks` reads 0; the message names the setting. `exec-scratch` and `exec-overlays` are on the filesystem of `.curio`. Node code must be able to enter `.curio` (`0755` or `0711`): node libraries are installed and read through it. The deploy workflow checks the result over `/version` and fails the deployment if it is not `fork`, or if its nodes have no cgroup. To check a running instance yourself:

  ```bash
  docker compose -p curio exec -T curio curl -sf http://127.0.0.1:2000/version
  ```

  The `isolation` field must read `fork`, and `memory_limit` `cgroup`. The version badge in the UI shows the same isolation.
- **Every process a JavaScript node starts ends when the node does**: when it returns, fails, reaches its time limit or is stopped, a `detached` one too. On Linux, seccomp denies Node and every process it starts a new session or process group: `setsid` and `setpgid` fail with `EPERM`, and a `detached` child starts in Node's process group. With `CURIO_ISOLATION=fork`, a JavaScript node fails instead of running where that filter cannot be installed. On Windows, only Node itself is stopped.
- **Isolation chmods several paths on the host, permanently.** At every boot the sandbox tightens the bind-mounted `./instance` to `0700` with its files at `0600`, the three stores `./.curio/data`, `./.curio/users` and `./datasets` to `0700`. It changes **modes only, never ownership**, so each path keeps whatever user created it. The three stores keep their *file* modes because a staged input reaches the child as a hardlink, which shares its source's inode. The one file the sandbox gives an owner is a node's output: once it moves into `./.curio/data`, or into its account's `results` folder in `./.curio/users`, it belongs to the account the sandbox runs as, at `0644`, so no later node can write it. Any other host process that reads these paths, such as a backup job or an operator shell as a third user, loses access and needs to run as root or as the owning account. The folder `--model-weights-dir` names goes the other way: every folder in it opens to `0755` and every file to `0644`, with no group or other write.
- **Each account's node code runs as a system account of its own.** Python and JavaScript alike, an account's nodes, and the reads made for it, run as a uid of their own from a fixed range, with no entry in the system's list of users, and with `curio-exec`'s group; every hosted guest's runs run as one account of the hosted guests' own. An account's folders are its own: no run of another account lists or writes them, and the runs of the editors it invited read its cached files and the files its saved outputs name, by name; so do the runs of a dataflow's owner and editors the files the dataflow's results name, whichever of them ran it. A run that names no account does not run. What keeps two users' stored artifacts apart is session scoping in the parent process, which no child can reach, with one exception: the outputs a dataflow saved and the results its owner's and editors' runs keep are readable by anyone who can open the dataflow, because that is what a shared dataflow or dashboard link shows. A result made with someone's saved key stays with that person. The runs of one account share its uid, so two of them running at once can reach each other's scratch directories and find each other through `/proc`.
- **Relative writes from node code land in the account's `work` folder**, `.curio/exec-scratch/users/<key>/work/`, `0700`, in the account's folder, `0710`, both its system account's. It persists between runs and, with the account's media folder, the run's own scratch folder and, as for any process, the top of `/tmp` and `/dev/shm`, which every account's runs share, is where a node may write; what a run writes in those two is its own, at `0600`. A relative write anywhere else fails, because the launch tree belongs to uid 0. Node output still reaches the user's store, but through the parent's validated persist step rather than the child's filesystem access. Nothing cleans this folder automatically, so include it when you size the disk. A JavaScript node works in the folder Curio started from, which it cannot write; its own files go to `os.tmpdir()`, a folder of the node's own, removed when the node ends.
- **Each account's folder holds a week of its dataflows' results, and each node's last.** What a dataflow's owner and the editors it invites run is kept in `.curio/users/<user>/results/`, in the owner's folder, for 7 days, and a sweep every 6 hours removes what is older, but the last result of each node, which stays while the dataflow has the node. What anyone else runs, a dashboard's visitors among them, and what runs on a canvas not saved yet, is kept in `.curio/data` for 7 days. A copy of a dataflow has results of its own in the folder of whoever copied it: they stay when the original goes, and share its room on the disk while it is there. Deleting a dataflow removes its results at once. A saved output stays in its account's Data Catalog under `.curio/users`, which keeps it. Size the disk for a week of runs and one result of each node of every dataflow, plus the saved outputs and the map tiles.
- **Map tiles have a disk budget and memory of their own.** What a map draws of a large raster, or of a collection's raster files, is kept in `.curio/data/map-tiles/`, the tiles and the smaller copies they are drawn from, for every account together up to `--map-tiles-max-gb` (10 by default). Past it, those of the rasters shown longest ago go first, and are made again when a map asks for them. Each sweep, every 6 hours, removes those of a raster no map showed for 7 days, and those of one whose file is gone or has changed. Making the smaller copies of one large raster takes up to 1 GB of memory and 5 minutes, beside the reads of `--read-parallelism`: one raster at a time for accounts, two where Curio makes 8 reads or more at once, and one for dashboard visitors and hosted guests together. Count 1 GB for each when you size the memory. Each backend process answers at most 3,000 map tiles a minute for one address, and 30,000 for all of them; a map asks again for the rest.
- **Tools from node packages have memory of their own.** Each call an agent makes of a [package's tool](AGENT-TOOLS.md#tools-from-packages) runs confined as a node does, with up to 1 GB of memory and a node's time (`--exec-timeout`), beside the nodes and the reads of `--read-parallelism`: two calls at a time for accounts, never two of one account, and one for hosted guests together, with twice as many of each where Curio makes 8 reads or more at once. Count 1 GB for each when you size the memory.
- **The tiles of aerial photos are in another folder.** `.curio/source-tiles/` holds the map tiles nodes download of the Discovery Catalog's [photos of tiles](DISCOVERY-CATALOG.md#aerial-photos-as-map-tiles), one file a tile for every account. A tile is kept for 7 days after its download, used or not, then the sweep every 6 hours removes it, and a node that reads it again downloads it again. Nothing else bounds the folder. A person who downloads the most one service allows, 20,000 tiles a day, fills about 2 GB of it in those 7 days. Everyone together downloads at most 600 tiles a minute from one service, about 90 GB in 7 days. You may delete the folder while Curio is stopped.
- **The files of runs on other machines are in one folder.** `.curio/server-runs/` holds what nodes load from [servers for long runs](#servers-for-long-runs), each file once for every account. The sweep every 6 hours removes the files no run read for 7 days and, past 10 GiB in all, those unread the longest; the next run that needs one downloads it again. Node code reads the files its own run loads and no other. You may delete the folder while Curio is stopped: each node that loads runs is then out of date until it runs again.
- **Node authoring is still close to shell access.** A node author cannot read `instance/urban_workflow.db` or another session's artifacts, cannot open a socket, and cannot start a process in a new session or process group (`subprocess.Popen(start_new_session=True)` raises `PermissionError`), but can run arbitrary Python within the child's limits, and writes are bounded by ownership and `RLIMIT_FSIZE` rather than confined to a directory. Give accounts accordingly. See [ARCHITECTURE.md § Sandbox Isolation](ARCHITECTURE.md#sandbox-isolation).
- **To turn it off** (an incident, or a host where it cannot work), set `CURIO_ISOLATION=off` in `docker-compose.deploy.yml`'s environment and redeploy. Remove the `CURIO_ISOLATION=fork` line at the same time, or the fail-closed setting will keep winning. The permission changes above are not reverted by that; `chmod` them back by hand if something else needs them.
- `docker-compose.site.yml` is gitignored, but verify with `git status` after creating it.
- Back up `instance/urban_workflow.db`, `datasets/`, and `.curio/` regularly.
  `discovery/` ships with the image and holds no user data, so it needs none;
  your own sources are in `.curio/discovery/`, and a folder source's files are
  wherever you mounted them from.
- **A folder source is readable by every signed-in user**, through its source
  rows and the collections they add. Mount only what all of them may see.
- **Fetched model weights are readable by every node, and writable by none.**
  Isolated node code reads the folder `--model-weights-dir` names in place, so
  any node code can open the weights there by their path, not only the nodes
  of an account that added the model. The server writes the folder; each boot
  takes group and other writes away there, and a stack started with
  `--deploy` refuses to start while `curio-exec`, or an account's system
  account, could still write in it.
- **Only `bucket-mounts` holds FUSE's privileges** ([Bucket mounts](#bucket-mounts)).
  Its control socket is in a folder only root may enter, and node code,
  Python and JavaScript, runs as the system account of its account, so no
  node reaches it. A mounted bucket
  is readable by every node, as a folder source is: node code opens its files
  by their path under `--bucket-mounts-dir`.

