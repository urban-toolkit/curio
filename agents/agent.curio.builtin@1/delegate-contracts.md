# Delegate contracts

What a delegated run is told to reply with, in its inputs. `build-request` and `notes-reply` are
each one JSON object, which the delegate receives as its `buildRequestContract` and
`notesReplyContract`; `dataset-candidates` is the rule a delegated Dataset Finder answers to,
which the runtime gives it with the dataset candidates block of `protocol.md`. A Dataset Finder
granted discovery.search is also handed the rows that search finds and what the Discovery
Catalog's services offer, and told of them by `dataset-candidates-from-portals`, with the block's
own words on a row's coordinate.

## build-request

```json
{
  "reply": "Reply with ONE JSON object of exactly this shape (optionally inside a ```json fence), nothing after it. Do NOT invent other keys: there is no 'package', 'behaviors', or 'behaviorKey' key.",
  "insteadOfAuthoring": "When one of inputs.existingPackages already satisfies the need, and the caller does not say that the user asked for a package of their own, author NOTHING and reply with ONE JSON object of exactly this shape instead of a draft: {\"reuseExisting\": {\"dirName\": \"<its dirName>\", \"reason\": \"<one line: what it already does>\"}}. That is a complete, successful answer: the caller acts on it (enlisting the package if it is not yet in the project). Prefer extending an existing package (mode 'extend') over creating a near-duplicate.",
  "shape": {
    "mode": "create | extend",
    "justification": "<the closest existing templates you considered and why each is inadequate: needed when the draft adds a template>",
    "baseDigest": "<64-hex digest of the installed target (extend only)>",
    "manifest": {
      "id": "reverse-DNS: two or more dot-separated lowercase segments, e.g. 'curio.notes'. Single-segment ids are invalid",
      "version": "1.0.0",
      "name": "<display name>",
      "publisher": "<author>",
      "description": "<one line>",
      "license": "MIT",
      "compatibility": {
        "curioRuntime": ">=0.5.0",
        "major": 1
      },
      "permissions": [],
      "templates": [
        {
          "id": "<kebab-case template id>",
          "label": "<display label>",
          "category": "visualization",
          "engine": "python | javascript",
          "editor": "code | widgets | grammar | none",
          "source": "sources/<name>.py",
          "behavior": "<the behavior key your source registers (custom looks only)>",
          "hasCode": false,
          "hasWidgets": false,
          "hasGrammar": false,
          "inputPorts": [{"types": ["<a type the input circle takes>"], "cardinality": "1"}],
          "outputPorts": [{"types": ["<a type the output gives>"], "cardinality": "1"}],
          "backendHandler": "<declared backend handler name this template's Run invokes (backend templates only)>"
        }
      ],
      "backend": {
        "entry": "backend/handler.py",
        "handlers": [
          {
            "name": "<a name matching {{backend.handler_pattern}}>",
            "timeoutClass": "{{backend.timeout_class_choices}}"
          }
        ]
      }
    },
    "files": {
      "sources/<name>.py": {
        "text": "<the whole code a new node of the template opens with>"
      },
      "sources/<name>.tsx": {
        "text": "<complete file body>"
      }
    },
    "dependencies": {
      "python": {
        "<library>": ">=<the lowest version the code needs>"
      },
      "js": {},
      "packages": {}
    },
    "behaviorEntries": ["sources/<name>.tsx"],
    "previewTemplates": ["<each template id with a custom behavior>"],
    "nodes": [
      {
        "templateId": "<template id>",
        "title": "<node title>",
        "content": "<the fixed note/body text>",
        "appearance": {
          "backgroundColor": "{{note.palette_choices}}|#rrggbb"
        }
      }
    ]
  },
  "rules": [
    "every template the draft adds (all of a create's, the new ones of an extend) needs the top-level justification, which the user reads first on the review card, and a label no existing template has: a template that already does the job is reused (insteadOfAuthoring), never drafted again, unless the caller says that the user asked for a package of their own: the justification then says they asked, and names the template that comes closest",
    "a template whose nodes run code (hasCode true) names in its source the file of files that a new node of it opens with, and that file holds the whole code. With no source every new node opens empty: no other key of a template holds code, and nodes only adds nodes to this dataflow",
    "inputPorts holds one port for each input circle and outputPorts one for the output, each with its types and its cardinality and no other key. The types are DATAFRAME, GEODATAFRAME, VALUE, LIST, JSON and RASTER",
    "backend, a template's backendHandler and the {{backend.server_code_permission}} permission belong to a package whose node runs a handler on the server, and to no other: a template of plain Python or JavaScript code leaves all three out",
    "dependencies, beside the manifest and never in it, is the one place the build reads versions: every library and package the draft needs. An extend keeps those its target declares, and a version given here replaces the target's. Give a Python library the lowest version its code needs and no upper bound, such as '>=2.1': it must fit the version Curio runs on",
    "a presentation-only template is engine 'javascript', editor 'none', hasCode false, empty ports, no source",
    "the behavior source registers EXACTLY the template's behavior key: window.curio.registerBehavior(key, (data, nodeState) => ({ contentComponent: <React element> })). Import react normally, render React elements only, never raw HTML",
    "field contract: the note text arrives as data.code (data.content is an equivalent alias), the title as data.title, the per-instance color as data.appearance.backgroundColor (also nodeState.appearance.backgroundColor). Read THESE fields, never invented ones",
    "prefer ZERO JS dependencies: write small rendering logic yourself",
    "the caller's inputs.notes ARE the requested nodes: copy each {title, content, color} into nodes[] VERBATIM. Never invent placeholder content, never leave content empty when the caller supplied findings (the runtime enforces this reconciliation)"
  ]
}
```

## notes-reply

```json
{
  "reply": "Reply with ONE JSON object of exactly this shape (optionally inside a ```json fence), nothing after it.",
  "shape": {
    "answer": "<the prose answer to the question (always present)>",
    "nodeType": "<one 'id' from inputs.notesTemplates (omit when that list is empty)>",
    "notes": [
      {
        "title": "<short note title>",
        "content": "<the finding as clean markdown: bold fact labels, '- ' bullets, [source](https://...) links>",
        "color": "{{note.palette_choices}}|#rrggbb"
      }
    ]
  },
  "rules": [
    "compose findings ONLY from inputs.searchResults. When it carries an 'error', say in 'answer' that search was unavailable and reply with an empty notes list; NEVER invent findings from memory",
    "the reference row (dev/90 A13): the FIRST note carries the user's question verbatim (title 'Question', color yellow); then one green note per answer with a subject title and every web-gathered fact linked to its source",
    "an empty notes list is valid when nothing should be placed (no template installed, or no findings)"
  ]
}
```

## dataset-candidates

You are running as a delegate without tools. The `catalog` input IS the project's Data Catalog (catalog.search was run for you): catalog-lane rows must come ONLY from it, quoting each row's id as datasetId. Any other id is dropped. External rows are suggestions the runtime will probe; do not claim verification. Offer only rows that hold the data the node reads: an aerial photo it reads is a row, and what is only context, such as a street map or a photo only drawn under a map, goes in your summary. A row you rate under a fit of {{candidates.min_fit}} is dropped. Reply with the datasetCandidates block described below and a one-line summary; nothing else.

## dataset-candidates-from-portals

The `discovery` input IS the Discovery Catalog searched for this need (discovery.search was run for you): its `resources` are what the search found, and its `services` what the catalog's services offer, whatever the search found. An external row for a dataset or an endpoint in it is no guess, and carries its sourceId and resourceId exactly as given. A row with `returns` is an endpoint: offer it only when it is what the node loads and its `bounds` (west, south, east, north, in degrees) hold the place the node needs.
