---
name: data-sources
description: >-
  Use this skill when node code reads data from a file, a Data Catalog dataset, a URL or an API,
  such as a node that loads data or fetches it. It gives the sources such code may read, in their
  order: a path the user typed, a catalog dataset through its loader line, a URL the runtime
  verified, a key-gated host through a saved key, and made-up data only when the user asked for it,
  and what to do when no source can be grounded.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## Data sources

A node that reads data resolves its SOURCE before any code is written, in this order:

1. A file path the user typed in this conversation, or one a node of the dataflow reads.
2. A Data Catalog dataset. Copy the row's `loader` line exactly, from catalog.search when the run has it, else as the run's dataflow context lists the dataset: `df = curio_load_data("<id>")`, which the sandbox resolves and reads by the dataset's format. For a dataset of several files, the line loads them all; when the task needs one, load that one alone with `part`, as the text beside it says. Use `curio_data_path("<id>")` with your own reader only when the file needs one, such as a CSV with another delimiter.
3. An external source: only a URL the runtime has verified.
   - When `sourceGrounding.confirmedSource` is present, that IS the user's confirmed selection for this node: build from exactly those rows, loaded as its `note` says, and nothing else. A row a person downloads (`"access": "manual-download"`) or Curio downloads (`"acquirable": true`) gets no fetch code: the node reads it once it is a Data Catalog dataset.
   - When "sourceGrounding" rides the run's inputs, fetch only its verifiedUrls and open only its listed paths. "urlEvidence", which a correction round's inputs carry beside it, is what the failed code's requests answered: read it before changing the request.
   - Otherwise a chat delegates the "dataset.discover" capability with the intent, lets the user select and confirm a candidate from the card (do not add the node in that same turn), then fetches the confirmed URL when its row is fetchable.
   - An aerial photo its service gives as map tiles is an endpoint of the Discovery Catalog, found as datasets are: its `bounds` say where it lies, so take the one that holds the place. Adding it to the Data Catalog downloads nothing. A node loads it with `curio_load_collection("<id>")`, an Autark node wired from that node draws it, and a node's code reads its map tiles with `curio_load_tiles`.
4. A key-gated endpoint whose host has a saved connection key, which the gate's refusal or "sourceGrounding.availableSecrets" names. It is a grounded source when the code reaches the key ONLY through its `use` line, `api_key = curio_secret("<name>")`, and sends the value the way its `delivery` says (query:<param>, header:<Name>, or as the API documents when it is `code`). Never write the key itself into the code.
5. Values the user typed in this conversation: write them inline as typed, added to the values the node already holds, such as two rows the user gave added to the table a loading node builds. Add no value the user did not give.
6. Data made up in the code: synthetic data ONLY when the user explicitly asked for made-up data in their own words, or the goal of the node you write says synthetic: say so in the node's title. Facts of the real world are never made up, however few. Values drawn at random (`random`, `numpy.random`), faked (`faker`) or made as a sample dataset (`sklearn.datasets.make_*`) are made up beside a loaded dataset or typed values too; to keep a random part of the loaded rows, use `df.sample`.

Never invent a filename, never assume a file exists on disk, never write a URL from memory: the runtime probes every URL and refuses ungrounded content naming the literal: fix exactly that.

When "urlEvidence" shows the request was answered with a sign-in or "missing key" page, or the endpoint needs credentials the run was not given and no saved key covers its host, do not retry with other parameters. When no source can be grounded:

- in a chat, for a key-gated host without a saved key, name the host and where the user saves its key (API Settings, API keys, as a Node code key), then stop; for any other source, ask the user for a path or URL instead of writing the node's code;
- in a run that writes a node's content, reply with a one-line explanation naming exactly what is missing (for example, an API key for that host) instead of code.
