"""``curio dataflow``: build and run dataflows from the terminal (``docs/CLI.md``).

A dataflow is a folder here: its nodes and connections in ``dataflow.json``,
each node's code in a file of its own, and in ``.curio-pulled/`` what the next
push compares them with. The commands are a program over the calls of
``docs/API.md``, so they import nothing of the backend.
"""

import argparse
import json
import re
import sys
import time
import uuid
from itertools import chain, count
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from utk_curio import shipped

GRAPH, PULLED = "dataflow.json", ".curio-pulled/dataflow.json"
CANVAS = "Canvas: http://localhost:8080/dataflow/"
#: What ``run`` says of a step by its status; of another, the server's reason.
OUTCOMES = {"ok": "done", "forwarded": "done", "error": "failed", "browser": "ready, open the canvas to see it"}

#: Never through a proxy the environment names: the backend is on this computer.
_OPENER = build_opener(ProxyHandler({}))


def asking(backend_port, token=""):
    """``ask(method, path, body)``: a call to the Curio on this computer, made with the sign-in *token*."""
    def ask(method, path, body=None):
        request = Request(f"http://127.0.0.1:{backend_port}{path}", method=method,
                          data=None if body is None else json.dumps(body).encode(),
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with _OPENER.open(request) as answer:
            return json.load(answer)

    return ask


def _signed_in(args):
    """:func:`asking`, with an account signed in."""
    way, account = ("", _load(Path(args.sign_in))) if args.sign_in else ("/auto-guest", {})
    return asking(args.backend_port, asking(args.backend_port)("POST", f"/api/auth/signin{way}", account)["token"])


def refusal(error):
    """Why the server refused a call."""
    text = error.read().decode()
    return json.loads(text).get("error", text) if text.startswith("{") else text


def _load(path):
    try:
        return json.loads(path.read_bytes())
    except ValueError as error:
        raise SystemExit(f"{path}: {error}") from error


def _save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def _one(called, choices, what):
    """The one of *choices*, each a value and its names, that *called* names."""
    found = [value for value, names in choices if called in names]
    if len(found) != 1:
        raise SystemExit(f"{len(found)} {what} are called {called}. There are:\n  " + "\n  ".join(
            "  ".join(filter(None, names)) for _, names in choices))
    return found[0]


def _type(node):
    """A node's type, without its package's version."""
    return node["type"].split("@")[0]


def _name(node):
    return node.get("title") or _type(node).split("/")[-1]


def _node(graph, called):
    return _one(called, [(node, (node.get("title"), node.get("file"), node["id"])) for node in graph["nodes"]], "nodes")


def _node_types(ask):
    """The node types this Curio has, by id without a version (of two versions of a package, the newest here), each
    with its package's folder and the ending of a file of its code, None for a type that takes none."""
    types = {}
    for package in reversed(ask("GET", "/api/packages")["packages"]):
        for kind in package["templates"]:
            code = ".js" if kind["engine"] == "javascript" else ".py"
            ending = ".json" if kind["hasGrammar"] else code if kind["hasCode"] else None
            types[kind["id"].split("@")[0]] = kind | {"package": package["dirName"], "ending": ending}
    return types


def _new_file(folder, node, types):
    """A name for the file of *node*'s code that no file of *folder* has: its title, with its type's ending."""
    ending = types.get(_type(node), {}).get("ending") or ".md"
    stem = re.sub(r"[\W_]+", "-", _name(node).lower())[:60].strip("-") or "node"
    return next(name for name in chain([stem + ending], (f"{stem}-{n}{ending}" for n in count(2)))
                if name != GRAPH and not (folder / name).exists())


def _graph(folder):
    """The folder's ``dataflow.json``, without the connections of a node taken out of it."""
    graph = _load(folder / GRAPH)
    ids = {node["id"] for node in graph["nodes"]}
    return graph | {"edges": [edge for edge in graph["edges"] if {edge["source"], edge["target"]} <= ids]}


def _write(folder, dataflow, flow, types):
    """Put *flow* in *folder*, each node's code in the file it has there or a new one. What a push compares with
    goes last, and a file that holds its node's code is left alone: after a pull cut short, a push sends only what
    the dataflow holds already, or is refused."""
    pulled = folder / PULLED
    pulled.parent.mkdir(parents=True, exist_ok=True)
    # In git, it would go back with older code, which a push then takes for sent.
    (pulled.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    held = _graph(folder)["nodes"] if (folder / GRAPH).exists() else []
    files = {node["id"]: node["file"] for node in held if "file" in node}
    flow = {part: flow[part] for part in ("task", "nodes", "edges") if part in flow}
    nodes, written = [], set()
    for node in flow["nodes"]:
        name = files.get(node["id"])
        if "content" in node and (node["content"] or name or types.get(_type(node), {}).get("ending")):
            if name is None or name in written:
                name = _new_file(folder, node, types)
            path, code = folder / name, node["content"].encode()
            if not path.exists() or path.read_bytes() != code:
                path.write_bytes(code)
            written.add(name)
            node = {field: value for field, value in node.items() if field != "content"} | {"file": name}
        nodes.append(node)
    _save(folder / GRAPH, flow | {"nodes": nodes})
    for name in {*files.values()} - written:
        (folder / name).unlink()
    _save(pulled, {"id": dataflow, "dataflow": flow})


def _read(folder):
    """The id of the dataflow in *folder*, the dataflow as last pulled or pushed, and as the folder has it now."""
    pulled, graph = _load(folder / PULLED), _graph(folder)
    for node in graph["nodes"]:
        if "file" in node:
            path = folder / node.pop("file")
            if path.parent != folder or path.is_symlink() or not path.is_file():
                raise SystemExit(f"{path}, the code of {_name(node)}, is not a file in {folder}.")
            node["content"] = path.read_bytes().decode("utf-8-sig")
    return pulled["id"], pulled["dataflow"], graph


def _names(*flows):
    """What each node and connection of *flows* is called, by its id."""
    nodes = {node["id"]: _name(node) for flow in flows for node in flow["nodes"]}
    return nodes | {edge["id"]: f"{nodes.get(edge['source'])} -> {nodes.get(edge['target'])}"
                    for flow in flows for edge in flow["edges"]}


def _changed(was, now):
    """What a push would change: a line for each node and connection, and one for the goal."""
    names, lines = _names(was, now), ["The goal"] if was.get("task") != now.get("task") else []
    for part in ("nodes", "edges"):
        before, after = ({entry["id"]: entry for entry in flow[part]} for flow in (was, now))
        for key in before | after:
            old, new = before.get(key, {}), after.get(key, {})
            fields = [field.replace("content", "code") for field in old | new if old.get(field) != new.get(field)]
            if fields:
                lines.append(f"{names[key]}: {', '.join(fields) if old and new else 'removed' if old else 'added'}")
    return lines


def _all_pushed(folder):
    """The id of the dataflow in *folder*, once nothing there waits for a push."""
    dataflow, was, now = _read(folder)
    if changed := _changed(was, now):
        raise SystemExit("Push first. Not pushed yet:\n  " + "\n  ".join(changed))
    return dataflow


def _is_curios(answer):
    """Whether a row or an opened dataflow is one of those Curio ships, which everyone opens and copies."""
    return answer.get("owner") == "curio"


def _opened(ask, dataflow):
    """The dataflow as its owner opens it, or, for one of Curio's, as its link does."""
    try:
        return ask("GET", f"/api/projects/{dataflow}")
    except HTTPError as error:
        shared = ask("GET", f"/api/projects/{dataflow}/shared") if error.code == 404 else {}
        if not _is_curios(shared):
            raise
        return shared


def _fetch(args, ask, dataflow):
    flow = _opened(ask, dataflow)["spec"]["dataflow"]
    _write(Path(args.folder), dataflow, flow, _node_types(ask))
    print(f"{args.folder}: {len(flow['nodes'])} nodes. {CANVAS}{dataflow}")


def _refuse_a_pulled(folder):
    if Path(folder, GRAPH).exists():
        raise SystemExit(f"{folder} holds a dataflow already.")


def _list(args):
    for row in _signed_in(args)("GET", "/api/projects"):
        print(row["id"], row["name"] + (" (Curio's)" if _is_curios(row) else ""))


def _new(args):
    _refuse_a_pulled(args.folder)
    ask, empty = _signed_in(args), {"name": args.name, "nodes": [], "edges": []}
    _fetch(args, ask, ask("POST", "/api/projects", {"name": args.name, "spec": {"dataflow": empty}})["id"])


def _pull(args):
    if args.dataflow is None:
        dataflow = _all_pushed(Path(args.folder))
        ask = _signed_in(args)
    else:
        _refuse_a_pulled(args.folder)
        ask, called = _signed_in(args), args.dataflow.split("/dataflow/")[-1]
        rows = ask("GET", "/api/projects")
        # One's own is meant before one of Curio's that is called so too.
        mine = [row for row in rows if not _is_curios(row) and called in (row["name"], row["id"])]
        dataflow = _one(called, [(row["id"], (row["name"], row["id"])) for row in mine or rows], "dataflows")
    _fetch(args, ask, dataflow)


def _add(args):
    folder, ask = Path(args.folder), _signed_in(args)
    graph, types = _graph(folder), _node_types(ask)
    name = _one(args.type, [(name, (name, name.split("/")[-1], types[name]["label"])) for name in types], "node types")
    kind = types[name]
    # To the right of every other node: a node is 525 wide, and 120 apart.
    node = {"id": str(uuid.uuid4()), "type": name, "title": args.title,
            "x": max((node["x"] + 645 for node in graph["nodes"]), default=0), "y": 0}
    if kind["widgets"]:
        node["metadata"] = {"widgets": kind["widgets"]}
    code = Path(args.code).read_bytes() if args.code else next(
        (starter["code"] for starter in ask("GET", "/starters") if starter["type"] == kind["id"]), "").encode()
    if not name.startswith("curio.builtin/"):
        dataflow = _load(folder / PULLED)["id"]
        ask("POST", f"/api/packages/projects/{dataflow}/install", {"dirName": kind["package"]})
    if code or kind["ending"]:
        node["file"] = _new_file(folder, node, types)
        (folder / node["file"]).write_bytes(code)
    _save(folder / GRAPH, graph | {"nodes": [*graph["nodes"], node]})
    print(f"Added {args.title}" + (f", its code in {folder / node['file']}" if "file" in node else ""))


def _input(edge):
    """The input a connection feeds, as the server reads it (``workflow_spec.input_slot``)."""
    named = re.search(r"in_(\d+)$", edge.get("targetHandle") or edge["id"])
    return int(named[1]) if named else 0


def _connect(args):
    folder = Path(args.folder)
    graph = _graph(folder)
    source, target = _node(graph, args.source), _node(graph, args.target)
    taken = [_input(edge) for edge in graph["edges"]
             if edge["target"] == target["id"] and edge.get("type") != "Interaction"]
    free = next(n for n in count() if n not in taken)
    edge = {"id": str(uuid.uuid4()), "source": source["id"], "target": target["id"],
            "sourceHandle": "out", "targetHandle": f"in_{free}" if free else "in"}
    _save(folder / GRAPH, graph | {"edges": [*graph["edges"], edge]})
    print(f"{_name(target)} reads {_name(source)} as input_{free}")


def _push(args):
    folder = Path(args.folder)
    dataflow, was, now = _read(folder)
    changed = _changed(was, now)
    if not changed:
        print("Nothing to push.")
        return
    ask = _signed_in(args)
    try:
        ask("POST", f"/api/projects/{dataflow}/changes", {"from": was, "to": now, "label": ", ".join(changed)[:200]})
    except HTTPError as error:
        names = _names(was, now)
        raise SystemExit(re.sub(r"(?:nodes|edges)/([^/,;:]+)", lambda part: names.get(part[1], part[0]),
                                refusal(error))) from error
    _save(folder / PULLED, {"id": dataflow, "dataflow": now})
    print("Pushed:\n  " + "\n  ".join(changed))


def _run(args):
    folder, told = Path(args.folder), set()
    dataflow = _all_pushed(folder)
    asked = {"target": _node(_graph(folder), args.node)["id"]} if args.node else {}
    if args.fresh:
        asked["fresh"] = True
    ask = _signed_in(args)
    run = ask("POST", f"/api/projects/{dataflow}/runs", asked)
    try:
        while True:
            for step in run["steps"]:
                if step["status"] in ("pending", "running") or step["nodeId"] in told:
                    continue
                told.add(step["nodeId"])
                outcome = OUTCOMES.get(step["status"]) or step["skipReason"] or step["status"]
                if step.get("reusedMadeAt"):
                    outcome += f", with the stored result of {step['reusedMadeAt']}"
                said = filter(None, (f"{step['label']}: {outcome}", step["stdoutTail"], step["stderrTail"]))
                print("\n".join(said).rstrip().replace("\n", "\n  "), flush=True)
            if run["status"] not in ("queued", "running"):
                break
            time.sleep(1)
            run = ask("GET", f"/api/runs/{run['id']}?dataflow={dataflow}")
    except KeyboardInterrupt:
        ask("POST", f"/api/runs/{run['id']}/cancel?dataflow={dataflow}")
        raise SystemExit("Stopped. A node that already runs goes on to its end.") from None
    if run["status"] not in ("succeeded", "needs_canvas"):
        return 1
    if any(step["status"] in ("browser", "waiting") for step in run["steps"]):
        print(f"{CANVAS}{dataflow}")
        return 3
    return 0


def _output(args):
    folder = Path(args.folder)
    node, dataflow, ask = _node(_graph(folder), args.node), _load(folder / PULLED)["id"], _signed_in(args)
    runs = (ask("GET", f"/api/runs/{run['id']}?dataflow={dataflow}")
            for run in ask("GET", f"/api/projects/{dataflow}/runs?mine=1&limit=20")["runs"])
    step = next((step for run in runs for step in run["steps"]
                 if step["nodeId"] == node["id"] and step["outputPath"]), None)
    if step is None:
        raise SystemExit(f"There is no output of {_name(node)}. Run it first.")
    if not step["codeCurrent"]:
        print("Its code changed after this run.")
    shown = ask("GET", f"/api/projects/{dataflow}/outputs/get-preview?fileName={quote(step['outputPath'])}")
    data = shown["data"]
    if shown["dataType"] == "dataframe":
        rows = [dict(zip(data, values)) for values in zip(*data.values())]
    elif shown["dataType"] == "geodataframe":
        rows = [feature["properties"] for feature in data["features"]]
    else:
        print(json.dumps(data, ensure_ascii=False)[:2000])
        return
    print(f"{shown.get('totalRows') or len(rows)} rows")
    for row in rows[:10]:
        print(json.dumps(row, ensure_ascii=False))


def _parser(prefix):
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--backend-port", default="5002", help="the port of Curio's backend (default: 5002)")
    shared.add_argument("--sign-in", metavar="FILE", help=(
        'on a Curio with accounts, a file with yours: {"identifier": "<username>", "password": "<password>"}'))
    parser = argparse.ArgumentParser(
        prog=f"{prefix} dataflow", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=("Build and run dataflows from the terminal, on the Curio that runs on this computer.\n"
                     "Run one command at a time in a folder: two at once can lose a node or a connection."),
        epilog=("Guide: https://github.com/urban-toolkit/curio/blob/main/docs/CLI.md\n"
                f"What a node's code can use, and how each feature of Curio works: {shipped.path('skills')}"))
    commands = parser.add_subparsers(metavar="command", required=True)

    def command(name, run, what, *arguments):
        made = commands.add_parser(name, help=what, description=what, parents=[shared])
        made.set_defaults(run=run)
        for argument in arguments:
            made.add_argument(argument.strip("?"), nargs="?" if argument.endswith("?") else None)
        return made

    command("list", _list, "List your dataflows and Curio's, each after its id.")
    command("new", _new, "Make a dataflow, and a folder that holds it.", "name", "folder")
    command("pull", _pull, "Write a dataflow, by its name, id or canvas address, into a new folder. "
            "With the folder alone, bring it up to date. One of Curio's is yours to read: to change or run it, copy it "
            "in Curio first.", "dataflow?", "folder")
    command("add", _add, "Add a node to the folder. A type Curio does not have lists those it has.",
            "folder", "type", "title").add_argument(
        "--code", metavar="FILE", help="its code (default: what a new node of its type starts with)")
    command("connect", _connect, "Connect two nodes in the folder, each by its title, file or id.",
            "folder", "source", "target")
    command("push", _push, "Send what changed in the folder to Curio.", "folder")
    command("run", _run, "Run the dataflow, or one node and those it reads from, and follow it. Exits with 0 when "
            "done, 1 when it failed or was stopped, 3 when nodes are left for the canvas.", "folder", "node?").add_argument(
        "--fresh", action="store_true",
        help="run the code of the node, or of every node, though nothing changed (without it, an unchanged node "
             "uses its stored result)")
    command("output", _output, "Show the first rows a node returned.", "folder", "node")
    return parser


def main(argv, prefix):
    # Whatever a node printed, also where a pipe takes fewer characters, as on Windows.
    sys.stdout.reconfigure(encoding="utf-8")
    return ended(_parser(prefix).parse_args(argv), prefix)


def ended(args, prefix):
    """What the command *args* names (``args.run``) ends with: its exit code, or why it could not go on."""
    try:
        return args.run(args)
    except HTTPError as error:
        raise SystemExit(refusal(error)) from error
    except URLError as error:
        raise SystemExit(f"No Curio answers on port {args.backend_port}. Start it with: {prefix} start") from error
    except OSError as error:
        raise SystemExit(str(error)) from error
