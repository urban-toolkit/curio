"""What a run derives, in a folder of its own, as the deploy runs it.

The stack the exec-user job boots is the deploy's shape: fork isolation with
the curio-exec account, and sign-in on (``docker-compose.ci-exec-user.yml``).
An account's Python node, Draw, pinned with its own Shade, draws an overlay of
the committed street survey's first photo, as Image Segmentation does
(``curio_derived_file``), and the Simple View it feeds is pinned too. The
owner's play draws it red, in a folder of the play's own in the account's
media folder. A dashboard viewer with no account picks green, and the run's
step, which runs as the owner's system account, as her play does, draws its
overlay in a folder of the step's own (``media/kept/<name>/``), which its row
names. The viewer reads the green
overlay through the link the dashboard gives for that row, and the owner's
red one is as it was.

A second account saves a copy of the owner's dataflow from its link: a node of
the copy that opens the file Draw's row names opens the one that came into the
second account's own media folder, as that account's system account, and goes on
doing so once the original is deleted.

A hosted guest's two plays of a node of an example, red then green, run as
the hosted guests' own system account, 18,777,216, and each draws the photo's
overlay, of one id, in a folder of the play's own inside the guest's own folder
(``media/visitors/<visitor>/kept/<name>/``), which its row names: both are as
their plays drew them, and the guest reads each.

A dashboard viewer's step, a hosted guest's play and a play of the dashboard's
owner also read a map tile, each of a photo in the Data Catalog it reads, and add
it to no account.

Everything goes over HTTP to the stack's backend, as a browser's requests do:
nothing here imports from the project, and the job installs only pytest.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import pytest

BACKEND_URL = os.environ.get("CURIO_E2E_BACKEND_URL", "").rstrip("/")

#: The exec-user stack, which a run leaves out unless CURIO_LIVE_SANDBOX_URL
#: names its sandbox (utk_curio/backend/tests/places.py).
pytestmark = pytest.mark.exec_user_stack


@pytest.fixture(autouse=True)
def _the_stacks_backend():
    """Every test here calls the stack's backend: one that runs without
    ``CURIO_E2E_BACKEND_URL`` fails, naming it."""
    if not BACKEND_URL:
        pytest.fail("CURIO_E2E_BACKEND_URL is unset: these tests call the exec-user stack's backend",
                    pytrace=False)


SURVEY = "data.curio.storage-survey"
CODE = "curio.builtin/python-computation"
VIEW = "curio.builtin/vis-simple"
RUN_TOKEN_HEADER = "X-Curio-Run-Token"

#: Draw's code: one overlay of the survey's first photo, in the shade picked,
#: and a row naming it, with what was written and who wrote it.
DRAW_CODE = '''import hashlib
import io
import os

import pandas as pd
from PIL import Image

shade = [!! shade !!]
photos = curio_load_collection("data.curio.storage-survey")
photo = photos[photos["kind"] == "image"].iloc[0]
derived = curio_derived_file(photo["dataset_id"], photo["file_id"], 0, "png", kind="image", tag="seg")
buffer = io.BytesIO()
Image.new("RGB", (8, 8), {"red": (200, 30, 30), "green": (30, 200, 30)}[shade]).save(buffer, "PNG")
with open(derived["path"], "wb") as handle:
    handle.write(buffer.getvalue())
return pd.DataFrame([{
    "shade": shade, "sha256": hashlib.sha256(buffer.getvalue()).hexdigest(), "uid": os.getuid(),
    "dataset_id": derived["dataset_id"], "file_id": derived["file_id"], "kind": derived["kind"],
    "path": derived["path"], "thumbnail": derived["thumbnail"], "image_url": derived["image_url"],
}])
'''


def _call(method: str, path: str, body=None, headers=None, *, timeout: float = 600):
    """``(status, body bytes)`` of one request to the stack's backend."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        BACKEND_URL + path, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _json(method: str, path: str, body=None, headers=None, *, expect: int = 200):
    status, raw = _call(method, path, body, headers)
    assert status == expect, f"{method} {path} answered {status}: {raw[:500]!r}"
    return json.loads(raw)


def _first_row(envelope: dict) -> dict:
    """The first row of a table as ``/get`` sends it: one list per column."""
    assert envelope.get("dataType") == "dataframe", str(envelope)[:500]
    return {column: values[0] for column, values in envelope["data"].items()}


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _shade_widget() -> dict:
    return {
        "name": "shade", "type": "choice", "label": "Shade", "default": "red",
        "options": {"choices": ["red", "green"], "display": "radio"},
    }


def _node(node_id: str, node_type: str, x: int, content: str, widgets: list) -> dict:
    """A pinned node as the canvas saves it (``TrillGenerator``)."""
    return {
        "id": node_id, "type": node_type, "x": x, "y": 0, "in": "DEFAULT", "out": "DEFAULT",
        "goal": "", "content": content, "dashboardPinned": True,
        "metadata": {"keywords": [], "widgets": widgets},
    }


def _dashboard(token: str, node_id: str, code: str, widgets: list) -> str:
    """The account's dataflow: the Python node *node_id* with *code*, pinned
    with its *widgets*, feeding a pinned Simple View. Its id."""
    spec = {"dataflow": {
        "name": "Viewer media as the owner's account", "task": "", "description": "",
        "packages": [], "datasets": [],
        "nodes": [_node(node_id, CODE, 0, code, widgets), _node("view", VIEW, 700, "", [])],
        "edges": [{"id": f"reactflow__edge-{node_id}out-viewin", "source": node_id, "target": "view"}],
    }}
    created = _json("POST", "/api/projects", {"name": "Viewer media as the owner's account", "spec": spec},
                    {"Authorization": f"Bearer {token}"}, expect=201)
    return created["id"]


def _sign_up() -> str:
    name = f"viewer_media_{uuid.uuid4().hex[:10]}"
    body = _json("POST", "/api/auth/signup", {
        "name": name, "username": name, "password": f"Curio-live-{uuid.uuid4().hex}",
        "email": f"{name}@ci.invalid",
    }, expect=201)
    assert body.get("token"), body
    return body["token"]


def _as_played(code: str) -> str:
    """*code* as the canvas posts a Play of it (``PythonInterpreter.ts``,
    ``run_engine.play_indent``): every line indented as a function's body."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


def _play(headers: dict, project_id: str, node_id: str, code: str) -> dict:
    """The reply to a Play of the Python node *node_id* with *code*, as the
    canvas of whoever signs in with *headers* sends it."""
    reply = _json("POST", "/processPythonCode", {
        "code": _as_played(code), "nodeType": CODE, "nodeId": node_id, "dataflowId": project_id, "input": None,
    }, headers)
    assert reply.get("output", {}).get("path"), f"the play made nothing: {str(reply)[:1500]}"
    return reply


def _owners_play(token: str, project_id: str) -> dict:
    """The owner's Play of Draw, red: the row it made."""
    owner = {"Authorization": f"Bearer {token}"}
    reply = _play(owner, project_id, "draw", DRAW_CODE.replace("[!! shade !!]", '"red"'))
    query = urllib.parse.urlencode({"fileName": reply["output"]["path"]})
    return _first_row(_json("GET", f"/get?{query}", headers=owner))


def _viewers_run(project_id: str, node_id: str, values: dict) -> str:
    """A viewer with no account opens the dashboard with *values* picked: the
    output the run's step of *node_id* made."""
    started = _json("POST", f"/api/projects/{project_id}/dashboard/runs", {"values": values}, expect=202)
    status, stream = _call(
        "GET", f"/api/projects/{project_id}/dashboard/runs/{started['runId']}/stream",
        headers={RUN_TOKEN_HEADER: started["token"]},
    )
    assert status == 200, stream[:500]
    events = []
    for block in stream.decode("utf-8").strip().split("\n\n"):
        kind = block.split("\n", 1)[0].removeprefix("event: ")
        events.append((kind, json.loads(block.split("data: ", 1)[1])))
    finished = [payload for kind, payload in events if kind == "step_finished" and payload.get("nodeId") == node_id]
    assert finished and finished[0].get("output", {}).get("path"), f"the viewer's run made nothing: {events}"
    return finished[0]["output"]["path"]


def _viewers_row(project_id: str, made: str) -> dict:
    """The first row of *made*, an output of a viewer's run, as the dashboard
    gives it to the viewer."""
    query = urllib.parse.urlencode({"fileName": made})
    return _first_row(_json("GET", f"/api/projects/{project_id}/dashboard/outputs/get?{query}"))


def test_a_viewers_step_as_the_owners_account_derives_in_its_own_folder_and_the_owners_file_stays():
    token = _sign_up()
    project_id = _dashboard(token, "draw", DRAW_CODE, [_shade_widget()])
    owners = _owners_play(token, project_id)

    made = _viewers_run(project_id, "draw", {"draw": {"shade": "green"}})

    row = _viewers_row(project_id, made)
    kept = urllib.parse.parse_qs(urllib.parse.urlsplit(row["image_url"]).query).get("kept", [None])[0]
    assert row["shade"] == "green" and row["file_id"] == owners["file_id"], row
    assert kept, f"the viewer's row names no folder of its step: {row['image_url']}"
    assert f"/media/kept/{kept}/" in row["path"], f"the viewer's step wrote outside its folder: {row['path']}"
    assert row["uid"] != 0 and row["uid"] == owners["uid"], (
        f"the viewer's step did not run as the owner's system account, as her play did: {row}")

    links = _json("POST", f"/api/projects/{project_id}/dashboard/media", {
        "fileName": made, "files": [{"datasetId": row["dataset_id"], "fileId": row["file_id"], "kept": kept}],
    })["links"]
    assert len(links) == 1, links
    status, viewers = _call("GET", f"{links[0]['url']}?variant=original")
    assert status == 200 and _sha256(viewers) == row["sha256"], (status, viewers[:200])

    status, theirs = _call("GET", owners["image_url"], headers={"Authorization": f"Bearer {token}"})
    assert status == 200, theirs[:200]
    assert _sha256(theirs) == owners["sha256"] != row["sha256"], "the viewer's run wrote over the owner's overlay"


#: A node that opens the file the first row of its input names, at the path the
#: row gives its code, and prints what it read and who read it.
READS_CODE = '''import hashlib
import json
import os

path = input_0["path"].iloc[0]
with open(path, "rb") as handle:
    row = {"path": path, "sha256": hashlib.sha256(handle.read()).hexdigest(), "uid": os.getuid()}
print("ROW " + json.dumps(row))
return row
'''

#: The same, in JavaScript.
READS_JAVASCRIPT = '''const path = input_0[0].path;
const held = require('crypto').createHash('sha256').update(require('fs').readFileSync(path)).digest('hex');
const row = { path, sha256: held, uid: process.getuid() };
console.log('ROW ' + JSON.stringify(row));
return row;
'''


@pytest.mark.parametrize("route, node_type, code", [
    ("/processPythonCode", CODE, _as_played(READS_CODE)),
    ("/processJavaScriptCode", "curio.builtin/js-computation", READS_JAVASCRIPT),
], ids=["python", "javascript"])
def test_a_run_on_a_copy_opens_the_file_that_came_with_it_as_the_system_account_of_its_owner(route, node_type, code):
    owner, other = ({"Authorization": f"Bearer {_sign_up()}"} for _ in range(2))
    project_id = _dashboard(owner["Authorization"].removeprefix("Bearer "), "draw", DRAW_CODE, [_shade_widget()])
    made = _play(owner, project_id, "draw", DRAW_CODE.replace("[!! shade !!]", '"red"'))["output"]["path"]
    query = urllib.parse.urlencode({"fileName": made})
    drawn = _first_row(_json("GET", f"/get?{query}", headers=owner))

    shown = _json("GET", f"/api/projects/{project_id}/shared", headers=other)
    copy_id = _json("POST", "/api/projects", {
        "name": "Viewer media (copy)", "spec": shown["spec"], "outputs": [], "copy_of": project_id,
    }, other, expect=201)["id"]
    opened = _json("GET", f"/api/projects/{copy_id}?results=last", headers=other)["outputs"]
    assert [(output["node_id"], output["filename"]) for output in opened] == [("draw", made)], opened

    def reads() -> dict:
        return _the_row_printed(_json("POST", route, {
            "code": code, "nodeType": node_type, "nodeId": "reads", "dataflowId": copy_id,
            "input": {"path": made, "dataType": "dataframe"},
        }, other))

    read = reads()
    assert read["sha256"] == drawn["sha256"]
    assert read["path"] != drawn["path"], "the run on the copy was given the path in the original owner's folder"
    assert read["path"].split("/media/")[1] == drawn["path"].split("/media/")[1]
    assert read["uid"] not in (0, drawn["uid"]), f"the run did not run as its own account: {read}"

    status, answer = _call("DELETE", f"/api/projects/{project_id}", headers=owner)
    assert status in (200, 204), answer[:300]
    assert reads() == read, "the copy's file went with the original"
    status, picture = _call("GET", f"{drawn['image_url']}&dataflowId={copy_id}", headers=other)
    assert status == 200 and _sha256(picture) == drawn["sha256"], (status, picture[:200])


#: The system account every hosted guest's run switches to
#: (``isolation/accounts.py``'s ``VISITORS``).
HOSTED_GUESTS = 18_777_216


#: A hosted guest's node: Draw's overlay in the shade it names, its row
#: printed as one line of JSON, so the play's reply says what it wrote.
GUEST_DRAW_CODE = '''import hashlib
import io
import json
import os

from PIL import Image

shade = "%s"
photos = curio_load_collection("data.curio.storage-survey")
photo = photos[photos["kind"] == "image"].iloc[0]
derived = curio_derived_file(photo["dataset_id"], photo["file_id"], 0, "png", kind="image", tag="seg")
buffer = io.BytesIO()
Image.new("RGB", (8, 8), {"red": (200, 30, 30), "green": (30, 200, 30)}[shade]).save(buffer, "PNG")
with open(derived["path"], "wb") as handle:
    handle.write(buffer.getvalue())
row = {"shade": shade, "sha256": hashlib.sha256(buffer.getvalue()).hexdigest(), "uid": os.getuid(), **derived}
print("ROW " + json.dumps(row))
return row
'''


def _the_row_printed(reply: dict) -> dict:
    """The row a play printed as one line of JSON, from its reply."""
    printed = reply.get("stdout")
    text = "".join(printed) if isinstance(printed, list) else str(printed or "")
    lines = [line for line in text.splitlines() if line.startswith("ROW ")]
    assert len(lines) == 1, f"the play printed no row: {str(reply)[:1500]}"
    return json.loads(lines[0][len("ROW "):])


def _a_hosted_guest() -> tuple[dict, str]:
    """The headers a new hosted guest signs in with, and an example of their
    gallery, by its id."""
    body = _json("POST", "/api/auth/signin/guest", {})
    assert body.get("token"), body
    guest = {"Authorization": f"Bearer {body['token']}"}
    gallery = _json("GET", "/api/projects", headers=guest)
    examples = [entry["id"] for entry in gallery if isinstance(entry, dict) and entry.get("id")]
    assert examples, f"the hosted guests' gallery lists no example: {str(gallery)[:500]}"
    return guest, examples[0]


def test_a_hosted_guests_two_plays_as_their_own_account_derive_each_in_a_folder_of_its_own():
    guest, example = _a_hosted_guest()

    rows = [_the_row_printed(_play(guest, example, "derived-files-per-run", GUEST_DRAW_CODE % shade))
            for shade in ("red", "green")]

    red, green = rows
    folders = [urllib.parse.parse_qs(urllib.parse.urlsplit(row["image_url"]).query).get("kept", [None])[0]
               for row in rows]
    assert all(folders) and folders[0] != folders[1], f"the two plays name no folders of their own: {folders}"
    assert red["file_id"] == green["file_id"], rows
    for row, folder in zip(rows, folders):
        assert "/media/visitors/" in row["path"] and f"/kept/{folder}/" in row["path"], (
            f"a guest's play wrote outside a folder of its own in the guest's: {row['path']}")
    assert red["uid"] == green["uid"] == HOSTED_GUESTS, f"the plays did not run as the hosted guests' account: {rows}"
    for row in rows:
        status, drawn = _call("GET", row["image_url"], headers=guest)
        assert status == 200 and _sha256(drawn) == row["sha256"], (row["shade"], status, drawn[:200])


#: The photo kept as map tiles that the job's seed step plants, and the one
#: tile of it the server has, with what it holds (``plant_a_photo.py``). No
#: other tile of it can come: no lookup finds its service.
PHOTO = "source.ci.photo@1"
TILE_ID = "16/16816/24357"
TILE_HOLDS = "a tile of the stack's own photo"

#: A node that reads the tile. A run reads the server's file of it by a name of
#: its own, and an account that kept the tile would give the file one more, so
#: the row, returned and printed as one line of JSON, says how many it has.
TILE_CODE = '''import json
import os

import pandas as pd

photo = curio_load_collection("%s")
tile = curio_load_tiles(photo, tiles=["%s"])["path"].iloc[0]
with open(tile) as handle:
    row = {"holds": handle.read().strip(), "names": os.stat(tile).st_nlink}
print("ROW " + json.dumps(row))
return pd.DataFrame([row])
'''


def _loads_a_tile_of_its_own_photo(headers: dict) -> str:
    """The code of a node that reads the tile of the photo, which is first
    added to the Data Catalog of whoever signs in with *headers*, as the
    Discovery Catalog adds it."""
    job = _json("POST", f"/api/discovery/sources/{PHOTO}/resources/photo/acquire", {}, headers, expect=202)
    until = time.monotonic() + 60
    while job["status"] not in ("completed", "failed", "refused", "cancelled") and time.monotonic() < until:
        time.sleep(0.1)
        job = _json("GET", f"/api/discovery/jobs/{job['jobId']}", headers=headers)
    assert job["status"] == "completed", job
    return TILE_CODE % (job["dataset"]["id"], TILE_ID)


def test_a_run_adds_its_map_tile_to_no_account_whoever_started_it():
    token = _sign_up()
    owner = {"Authorization": f"Bearer {token}"}
    guest, example = _a_hosted_guest()
    code = _loads_a_tile_of_its_own_photo(owner)
    project_id = _dashboard(token, "tiles", code, [])

    rows = {
        "a viewer's step": _viewers_row(project_id, _viewers_run(project_id, "tiles", {})),
        "a hosted guest's play": _the_row_printed(
            _play(guest, example, "tiles", _loads_a_tile_of_its_own_photo(guest))),
        "the owner's play": _the_row_printed(_play(owner, project_id, "tiles", code)),
    }

    assert {run: row["holds"] for run, row in rows.items()} == dict.fromkeys(rows, TILE_HOLDS)
    # The server's own name for the file, and the one the run reads it by.
    assert {run: row["names"] for run, row in rows.items()} == dict.fromkeys(rows, 2)
