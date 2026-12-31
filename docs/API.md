# Building dataflows from a program

A script, a notebook or a coding agent can build a dataflow: make it, add nodes and their code, connect them, run them and read what they return. A canvas that has the dataflow open shows each change as it is made. [`curio dataflow`](CLI.md) does the same from the terminal, over the same calls.

Run this guide's code on the computer Curio runs on, your own or a server. It is Python and needs nothing installed. Run the parts in order.

## Connect

```python
import copy, json, time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CURIO = "http://localhost:5002"
token = ""

def ask(method, path, body=None):
    request = Request(CURIO + path, None if body is None else json.dumps(body).encode(), method=method,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urlopen(request) as answer:
            return json.loads(answer.read() or "null")
    except HTTPError as error:
        raise SystemExit(f"{error.code}: {error.read().decode()}")

token = ask("POST", "/api/auth/signin/auto-guest", {})["token"]
```

5002 is the port of Curio's backend (`--backend-port`).

On a Curio with accounts, sign in with yours: in the last line, ask `/api/auth/signin` with `{"identifier": "<username>", "password": "<password>"}`.

## Make a dataflow

```python
made = ask("POST", "/api/projects", {
    "name": "Green roofs",
    "spec": {"dataflow": {"name": "Green roofs", "nodes": [], "edges": []}},
})
dataflow = made["id"]
print(f"http://localhost:8080/dataflow/{dataflow}")
```

Open the address it prints to follow the rest on the canvas. For a Curio on a server, put the address you open it at in place of `http://localhost:8080`.

## Add nodes and code

Read the dataflow, change your copy of it, and send both: what you read as `from`, what you want as `to`.

```python
was = ask("GET", f"/api/projects/{dataflow}")["spec"]["dataflow"]
now = copy.deepcopy(was)
now["nodes"] += [
    {"id": "roofs", "type": "curio.builtin/python-computation", "title": "Roofs", "x": 0, "y": 0,
     "content": "import pandas as pd\nreturn pd.DataFrame({'roof': ['A', 'B', 'C'], 'area': [120, 340, 90]})"},
    {"id": "largest", "type": "curio.builtin/python-computation", "title": "Largest roofs", "x": 700, "y": 0,
     "content": "return input_0.nlargest(2, 'area')"},
]
now["edges"] += [{"id": "roofs-largest", "source": "roofs", "target": "largest",
                  "sourceHandle": "out", "targetHandle": "in"}]
ask("POST", f"/api/projects/{dataflow}/changes", {"from": was, "to": now, "label": "Added the largest roofs"})
```

A node's code is its `content`. It can come from a file you keep, as `open("largest.py").read()`.

`from` and `to` can also hold only the parts you change, each node and connection with its `id`:

```python
ask("POST", f"/api/projects/{dataflow}/changes", {
    "from": {"nodes": [{"id": "largest", "content": "return input_0.nlargest(2, 'area')"}]},
    "to": {"nodes": [{"id": "largest", "content": "return input_0.nlargest(1, 'area')"}]},
    "label": "Only the largest roof",
})
```

## Run it

```python
run = ask("POST", f"/api/projects/{dataflow}/runs", {})
while run["status"] in ("queued", "running"):
    time.sleep(1)
    run = ask("GET", f"/api/runs/{run['id']}")
for step in run["steps"]:
    print(step["label"], step["status"], step["stderrTail"] or "")

output = next(step["outputPath"] for step in run["steps"] if step["nodeId"] == "largest")
rows = ask("GET", f"/api/projects/{dataflow}/outputs/get-preview?fileName={output}")["data"]
print(rows)  # {'roof': ['B'], 'area': [340]}
```

Your open canvas shows the run as it goes. A node that nothing changed since its last run uses its stored result, and its step says when that was made, in `reusedMadeAt`. A step only a browser can run, such as a map that loads its own data, ends as `browser`: click **Run this node** on it on the canvas. When other steps wait for it, the run ends as `needs_canvas`: open the dataflow and click **Finish run**.

## What a change does

- Only the parts `to` holds can change. Curio makes what differs between them and `from` on the dataflow as it is now, so what someone else changed meanwhile stays.
- A node or a connection that `from` holds and the `nodes` or `edges` of `to` leaves out is removed, and a node's connections go with it. So to change one node, send only that node in both. To remove one, send it in `from` whole, as you read it.
- Removing a connection renumbers the inputs after it for a chart, a map and the nodes below a Data Pool. A name one of them has for such an input follows it, but in a text that `to` changes, and a name for the input that went reads `input_?` ([Several inputs](USAGE.md#several-inputs)).
- A change is made whole or not at all. The answer holds the dataflow after it, or an `error` that says why it was not made: status 409 when someone changed the same part after you read it, so read the dataflow again, and 400 when a dataflow cannot take it.
- Each change is a version in the dataflow's [Provenance](USAGE.md#provenance), named by its `label`.
- The dataflow's name, categories, packages, datasets, agents and **Run stale nodes automatically** setting stay as they are.

## Nodes and connections

- You choose each `id`. The other fields are those of [the dataflow format](TRILL-SPEC.md): a node's widgets are in `metadata.widgets`, and the dataflow's goal is `task`. To see how a node is written, draw it on the canvas and read the dataflow.
- A `type` is a package's id and one of its templates' ids. The built-in nodes are the templates of [`curio.builtin`](../packages/curio.builtin@1/manifest.json).
- A node's first input is `in`, which its code reads as `input_0`. The next ones are `in_1`, read as `input_1`, and so on.

## The calls

| Call | What it does |
|---|---|
| `GET /api/projects` | Lists your dataflows and those Curio ships, each with its `owner`, `you` or `curio` |
| `POST /api/projects` | Makes one: `{"name", "spec"}` |
| `GET /api/projects/<id>` | Reads one, in `spec.dataflow` |
| `GET /api/projects/<id>/shared` | Reads one you were invited to edit, or one of Curio's |
| `POST /api/projects/<id>/duplicate` | Copies one of yours, or one of Curio's, into your account |
| `POST /api/projects/<id>/changes` | Changes it: `{"from", "to", "label"}` |
| `PUT /api/projects/<id>` | Renames it: `{"name"}` |
| `DELETE /api/projects/<id>` | Deletes it |
| `POST /api/packages/projects/<id>/install` | Adds a package: `{"dirName": "<package id>@<major>"}` |
| `POST /api/dataflows/<id>/datasets/install` | Adds a dataset: `{"datasetId"}` |
| `POST /api/projects/<id>/runs` | Runs it, or with `{"target": "<node id>"}` a node and those it reads from. With `"fresh": true`, that node, or every node, runs its code though nothing changed |
| `GET /api/runs/<run id>` | Reads a run and its steps |
| `POST /api/runs/<run id>/cancel?dataflow=<id>` | Stops a run |
| `GET /api/projects/<id>/outputs/get-preview?fileName=<outputPath>` | Reads what a step returned: the first 100 rows of a table, or of each table in a dict, a list or a tuple, with how many it has in `totalRows` |

They are the calls Curio's own canvas makes, and a new release can change them.
