# Building dataflows from the terminal

With `curio dataflow`, a dataflow is a folder on your computer and each node's code is a file in it. Write the code in your own editor, keep the folder in git, or let a coding agent work in it. A canvas that has the dataflow open shows what you send as it lands.

Run the commands on the computer Curio runs on, with Curio started. From a clone, type `python curio.py dataflow` for `curio dataflow`.

## Add nodes and code

Put a node's code in a file, as you would type it in the node. `roofs.py` loads a dataset of the Data Catalog:

```python
return curio_load_data("data.cityofchicago.green-roofs")
```

`largest.py` works on what the first node returns:

```python
return input_0.nlargest(10, "VEGETATED_SQFT")
```

Make a dataflow in a new folder, `roofs`, add a node for each file and connect them. Then send the dataflow to Curio, run it, and see what a node returned:

```bash
curio dataflow new "Largest green roofs" roofs
curio dataflow add roofs data-loading "Green roofs" --code roofs.py
curio dataflow add roofs python-computation "Largest roofs" --code largest.py
curio dataflow connect roofs "Green roofs" "Largest roofs"
curio dataflow push roofs
curio dataflow run roofs
curio dataflow output roofs "Largest roofs"
```

## Change code

`add` copied the code into the folder, in a file named for the node. Edit `roofs/largest-roofs.py`, then send it and run again:

```bash
curio dataflow push roofs
curio dataflow run roofs
```

## Work on a dataflow you have

```bash
curio dataflow pull "Largest green roofs" again
```

This writes the dataflow into a new folder, `again`. Later, `curio dataflow pull again` brings the folder up to date with what changed on the canvas.

A push sends only what you changed, so what others changed meanwhile stays. When you both changed the same part, nothing is sent and the command names the part. Pull the dataflow into another folder, make your change there, and push that one.

## The folder

- `dataflow.json` holds the goal (`task`), the nodes and the connections, in [the dataflow format](TRILL-SPEC.md), with the name of a node's file in `file` in place of its code. Edit it to change a title, a widget's value or a connection, or to remove a node.
- A node's file ends in `.py`, `.js`, `.json` for a chart or a map, or `.md` for a note's text. It keeps its name when the node's title changes.
- `.curio-pulled/` holds what the next push compares the folder with. Leave it as it is: it stays out of git by itself. When you go back to an older commit, the next push sends its older code and removes the nodes the folder got since. A clone of the folder has no `.curio-pulled/`, so it cannot push: pull the dataflow into another folder and make your change there.

## The commands

| Command | What it does |
|---|---|
| `list` | Lists your dataflows and Curio's, each after its id |
| `new "<name>" <folder>` | Makes a dataflow, and a folder that holds it |
| `pull <dataflow> <folder>` | Writes a dataflow, by its name, id or canvas address, into a new folder |
| `pull <folder>` | Brings a folder up to date, once its changes are pushed |
| `add <folder> <type> "<title>"` | Adds a node. Without `--code <file>`, it starts with the code a new node of its type has on the canvas |
| `connect <folder> "<from>" "<to>"` | Connects two nodes, and says which input the second reads the first as |
| `push <folder>` | Sends what changed in the folder |
| `run <folder>` | Runs the dataflow and prints each step as it ends. Ctrl+C stops it |
| `run <folder> "<node>"` | Runs one node and those it reads from |
| `run <folder> "<node>" --fresh` | Runs the node's code though nothing changed. Without a node, the code of every node |
| `output <folder> "<node>"` | Prints the first rows a node returned |

- Run one command at a time in a folder. Two at once can lose a node or a connection.
- One of Curio's dataflows, which `list` marks `(Curio's)`, is yours to `pull` and read, and to `run` on a Curio without accounts. To change it, or to run it on a Curio with accounts, copy it to your account in Curio and pull the copy. A name that one of yours has too means yours.
- A node goes by its title, its file or its id.
- `add` with a type Curio does not have lists those it has. For a node of another package, add the package in the [Node Catalog](NODE-CATALOG.md) first.
- `run` uses the stored result of a node that nothing changed since its last run, as [the canvas does](USAGE.md#running-a-dataflow), and says when that result was made. Add `--fresh` for a node that reads what Curio cannot see change, such as a web API. A [folder that the node names](USAGE.md#a-folder-that-something-else-writes) needs none: `run` looks at it each time.
- `run` ends with exit code 0 when it is done, 1 when it failed or was stopped, and 3 when nodes are left that only a browser runs: open the canvas at the address it prints.
- The addresses printed start with `http://localhost:8080`. For a Curio on a server, put the address you open it at in its place.
- When Curio's backend is on another port than 5002, add `--backend-port <port>`.
- On a Curio with accounts, add `--sign-in <file>`, a file that holds `{"identifier": "<username>", "password": "<password>"}`.

## With a coding agent

Start the agent in an empty folder and ask it for a dataflow, made with `curio dataflow`. `curio dataflow --help` tells it the commands, this guide, and where Curio's [skills](SKILL-CATALOG.md) are on your computer, which say what a node's code can use.
