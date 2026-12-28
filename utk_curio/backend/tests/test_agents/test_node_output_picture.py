"""``node.output.picture``: the View Analyst sees an image a node made, drawn on the server.

alice's dataflow is ``test_view_select.py``'s, with bob invited to edit it;
its Python node's results stand for photos here: each row names a photo by
a collection's media link, beside its thumbnail's link to the same file, two
more photos in a list, and when it was taken. A call names a row by its
position, as node.output.read gives it, and a column, an item of a list or a
video's time. The file is found for the person who asked, in the dataflow's
last result of the node, whoever ran it, else in its saved output; it
is drawn at most 1,600 pixels on a side, and its picture comes with the
call's result, kept for the asker alone as a JPEG and shown on their chat's
card, which names the row and a video's time. A raster the node returned is
drawn within the canvas's bounds. A row past the end, a row of -1, a list
with no index, an item past its end and a time that is no number are
refused, and nothing is drawn. A model that takes no pictures gets what the
file says of itself, and nothing is drawn. A turn draws at most six
pictures, with view.picture's; after a refused picture a call answers at
once. The tool asks no tab, and no turn's answer, event or ask and no
stored chat holds a picture's bytes. The View Analyst's chat is on the
canvas, so its first picture of a file the chart's rows name hands it the
chart's skills, as its first result on any view does.

The sandbox is ``test_view_select.py``'s fake, whose answer to a match the
sandbox's own read makes, a row by its position among them. The file a cell
names and its draw are stand-ins, tested on their own
(``test_cell_files.py``, ``test_discovery/test_media_pictures.py``): a cell
names its file as ``cell_files`` reads it, the file is found for the asker,
and a draw answers a real JPEG.
"""
from __future__ import annotations

import base64
import io
import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_node_output_read import _dataflow, _play, _record_as_saved
from utk_curio.backend.tests.test_agents.test_view_select import (  # noqa: F401 - fixtures
    BOB_TOKEN,
    CODE,
    _last_execution,
    _message,
    flow,
    sandbox,
    script,
)

TOOL = "node.output.picture"
#: The collection the photos are files of, and the first two hex digits of
#: each person's files and of the saved output's.
COLLECTION = "imported.photos"
FILES_OF = {"alice": "a1", "bob": "b0", "saved": "5a"}
#: What a photo says of itself, to a model that takes no pictures.
DETAILS = {"kind": "image", "width": 4032, "height": 3024}


def _file(who: str, number: int) -> str:
    return f"{FILES_OF[who]}{number:014x}"


def _link(file_id: str) -> str:
    return f"/api/datasets/{COLLECTION}/media/{file_id}?variant=thumb"


def _photos(who: str):
    """Three photos of *who*'s: each row's photo and its thumbnail, one file;
    two more in a list; and when each was taken."""
    import pandas as pd

    return pd.DataFrame({
        "photo": [_link(_file(who, row)) for row in range(3)],
        "thumb": [_link(_file(who, row)) for row in range(3)],
        "more": [[_link(_file(who, 10 + row)), _link(_file(who, 20 + row))] for row in range(3)],
        "taken_at": ["2026-06-01T09:00", "2026-06-01T09:05", "2026-06-01T09:10"],
    })


def _jpeg() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 30), (30, 120, 200)).save(out, "JPEG")
    return out.getvalue()


@pytest.fixture()
def seen(flow, monkeypatch):
    """The model takes pictures while ``pictures`` says so. The file a cell
    names is the cell itself, found for the asker, once ``cell_files`` reads
    it as a media link; each is noted in ``cells``. A draw answers ``jpeg``
    and is noted in ``draws``, and what a file says of itself in ``details``."""
    from utk_curio.backend.app.agents.application import cell_files
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities
    from utk_curio.backend.app.discovery.application import media

    state = {"pictures": True, "jpeg": _jpeg(), "cells": [], "draws": [], "details": []}

    def picture_capability(config, user_key):
        return chat_capabilities.PictureCapability(state["pictures"], "test")

    def file_of_cell(asker, dataflow_id, cell):
        state["cells"].append({"asker": getattr(asker, "username", None), "dataflow": dataflow_id, "cell": cell})
        named = cell_files._named(cell)
        if isinstance(named, cell_files.CellRefused):
            return named
        return cell_files.CellFile(found=cell, service=getattr(asker, "username", None))

    def picture(service, found, *, at=None, max_side, max_bytes, **part):
        state["draws"].append({"for": service, "file": found, "at": at, "maxSide": max_side, "maxBytes": max_bytes,
                               **part})
        return state["jpeg"]

    def details(service, found):
        state["details"].append({"for": service, "file": found})
        return dict(DETAILS)

    monkeypatch.setattr(chat_capabilities, "picture_capability", picture_capability)
    monkeypatch.setattr(cell_files, "file_of_cell", file_of_cell)
    monkeypatch.setattr(media, "picture", picture)
    monkeypatch.setattr(media, "details", details)
    return state


def _photos_of(client, flow, who: str) -> str:
    """*who*'s play of the node, its result *who*'s photos: its output's name."""
    name = _play(client, flow.token if who == "alice" else BOB_TOKEN, flow.pid, "heights")
    flow.sandbox["frames"][name] = _photos(who)
    return name


def _turn(client, flow, token, script, *calls) -> dict:
    """One turn of the View Analyst, asked by *token*'s account, whose model
    makes *calls*, each ``(tool, params)``, one a reply, then answers."""
    replies = ["```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}) + "\n```"
               for tool, params in calls]
    # The script answers by how many calls it holds: each turn starts from none.
    script.calls.clear()
    script.replies[:] = [*replies, "Done."]
    ran = client.post(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/run",
                      json={"message": "What do the photos show?"}, headers=_auth(token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return ran.get_json()


def _results(script, tool=TOOL) -> list[dict]:
    """The results of *tool*'s calls in the model's last request, in order."""
    _config, messages = script.calls[-1]
    return [message for message in messages if message.get("role") == "user"
            and (message.get("content") or "").startswith(f"[tool result] {tool}:")]


def _said(result: dict) -> tuple[str, str]:
    """A call's status and what it answered."""
    head, _line, text = result["content"].partition("\n")
    return head.split(": ", 1)[1], text


def _parts(body) -> list[dict]:
    return [part for part in body["content"] if part["type"] == "picture"]


def _noted(monkeypatch) -> list:
    """What each call of a tool from here on leaves on its turn of what the
    server did not find or draw (``NOT_DRAWN``), or None, in order."""
    from utk_curio.backend.app.agents.application import output_pictures, tool_rounds

    execute, noted = tool_rounds._execute_tool_request, []

    def _execute(user_key, project_id, loop_ctx, *given, **more):
        answer = execute(user_key, project_id, loop_ctx, *given, **more)
        noted.append(loop_ctx.get(output_pictures.NOT_DRAWN))
        return answer

    monkeypatch.setattr(tool_rounds, "_execute_tool_request", _execute)
    return noted


def _picture(client, flow, token, picture_id):
    return client.get(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/pictures/{picture_id}",
                      headers=_auth(token))


def test_the_asker_sees_the_photo_a_row_of_the_last_result_names_with_the_calls_result(client, flow, script, seen):
    from utk_curio.backend.app.agents.domain import pictures
    from utk_curio.backend.app.agents.infrastructure.providers import Picture

    _photos_of(client, flow, "alice")

    body = _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "row": 1, "column": "photo"}))

    assert seen["cells"] == [{"asker": "alice", "dataflow": flow.pid, "cell": _link(_file("alice", 1))}]
    assert seen["draws"] == [{"for": "alice", "file": _link(_file("alice", 1)), "at": None, "maxSide": 1600,
                              "maxBytes": pictures.MAX_BYTES}]
    (result,) = _results(script)
    what = _message("output-picture.a-rows-file", row=1, column=repr("photo"))
    assert _said(result) == ("ok", _message("output-picture.taken", what=what, width=40, height=30,
                                            whose=_message("output-picture.last-results")))
    assert result["pictures"] == [Picture(seen["jpeg"], pictures.JPEG_TYPE)]
    (part,) = _parts(body)
    assert part == {"type": "picture", "pictureId": part["pictureId"], "nodeId": "heights", "tool": TOOL, "row": 1,
                    "title": "Heights", "width": 40, "height": 30,
                    "askedBy": {"account": str(flow.alice.id), "name": "Alice"}}
    read = _picture(client, flow, flow.token, part["pictureId"])
    assert read.status_code == 200, read.get_data(as_text=True)
    assert read.data == seen["jpeg"] and read.mimetype == pictures.JPEG_TYPE
    assert _picture(client, flow, BOB_TOKEN, part["pictureId"]).status_code == 403


def test_each_asker_sees_the_file_the_last_result_names_else_the_saved_outputs(client, flow, script, seen):
    """bob, an editor, sees the saved output's photo before anyone ran the
    node; once he ran it he and alice see his, and hers once she ran it
    after. Each is found and drawn for who asks."""
    _record_as_saved(flow.key, flow.pid, {"heights": "art-saved"})
    flow.sandbox["frames"]["art-saved"] = _photos("saved")
    first = (TOOL, {"nodeId": "heights", "row": 0})

    _turn(client, flow, BOB_TOKEN, script, first)
    (before,) = _results(script)
    for who in ("bob", "alice"):
        _photos_of(client, flow, who)
        for token in (BOB_TOKEN, flow.token):
            _turn(client, flow, token, script, first)

    assert [(cell["asker"], cell["dataflow"], cell["cell"]) for cell in seen["cells"]] == [
        ("bob", flow.pid, _link(_file("saved", 0))),
        ("bob", flow.pid, _link(_file("bob", 0))),
        ("alice", flow.pid, _link(_file("bob", 0))),
        ("bob", flow.pid, _link(_file("alice", 0))),
        ("alice", flow.pid, _link(_file("alice", 0))),
    ]
    assert [draw["for"] for draw in seen["draws"]] == ["bob", "bob", "alice", "bob", "alice"]
    assert _message("output-picture.saved-output") in _said(before)[1]


def test_a_videos_frame_at_a_time_an_item_of_a_list_and_the_one_file_a_row_names(client, flow, script, seen):
    _photos_of(client, flow, "alice")

    body = _turn(client, flow, flow.token, script,
                 (TOOL, {"nodeId": "heights", "row": 2, "column": "photo", "at": 2.5}),
                 (TOOL, {"nodeId": "heights", "row": 0, "column": "more", "index": 1}),
                 (TOOL, {"nodeId": "heights", "row": 1}))

    assert [(draw["file"], draw["at"]) for draw in seen["draws"]] == [
        (_link(_file("alice", 2)), 2.5), (_link(_file("alice", 20)), None), (_link(_file("alice", 1)), None)]
    at_a_time, item, one_file = (_said(result)[1] for result in _results(script))
    file = _message("output-picture.a-rows-file", row=2, column=repr("photo"))
    assert _message("output-picture.at-a-time", file=file, at="2.5") in at_a_time
    assert _message("output-picture.a-rows-item", index=1, row=0, column=repr("more")) in item
    # The photo and its thumbnail name one file, so the call names no column.
    assert _message("output-picture.a-rows-file", row=1, column=repr("photo")) in one_file
    assert [(part.get("row"), part.get("at")) for part in _parts(body)] == [(2, 2.5), (0, None), (1, None)]


def test_an_evaluation_credits_a_photo_to_whom_its_row_names(client, flow):
    """The skill evaluations' report shows a photo an agent saw, so the worker
    of a visual run keeps who made it, as its row's ``creator`` says, when it
    says so (``skill_eval_worker.VisualWorker``)."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.tools import skill_eval_worker

    worker = skill_eval_worker.VisualWorker.__new__(skill_eval_worker.VisualWorker)
    worker.user_key = flow.key
    name = _play(client, flow.token, flow.pid, "heights")
    flow.sandbox["frames"][name] = _photos("alice").assign(creator=["ana", None, " "])
    spec = dataflow_docs.read(flow.key, flow.pid)

    def credit(card, **asked):
        return worker._credit(spec, flow.pid, flow.alice, {"nodeId": "heights", **card}, asked)

    assert [credit({"row": row}, column="photo") for row in range(3)] == ["ana", None, None]
    assert credit({}) is None, "a raster, or a view, names no row"


def test_a_raster_the_node_returned_is_drawn_within_the_canvas_bounds(client, flow, script, seen, monkeypatch):
    """A raster output names no file: the call names no row, and the raster
    is drawn as the canvas reads it, for the account whose run made it,
    whoever asks."""
    from utk_curio.backend.app.agents.application import node_outputs
    from utk_curio.backend.app.agents.domain import pictures
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.app.projects import output_reads

    parts = node_outputs.output_parts
    monkeypatch.setattr(node_outputs, "output_parts",
                        lambda ref: [(name, {**part, "dataType": "raster"}) for name, part in parts(ref)])
    asked = []

    def raster_picture(file_name, session_id, saved_path=None, *, account, owners=(), part=None, max_cells,
                       max_side, picture_side, picture_bytes, **area):
        asked.append({"name": file_name, "account": account, "maxCells": max_cells, "maxSide": max_side,
                      "pictureSide": picture_side, "pictureBytes": picture_bytes, **area})
        return seen["jpeg"], None

    monkeypatch.setattr(api_routes, "raster_picture", raster_picture)
    name = _play(client, flow.token, flow.pid, "heights")

    body = _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights"}))

    assert asked == [{"name": name, "account": output_reads.reader_account(flow.alice, flow.pid),
                      "maxCells": pictures.RASTER_MAX_CELLS, "maxSide": pictures.RASTER_MAX_SIDE,
                      "pictureSide": 1600, "pictureBytes": pictures.MAX_BYTES}]
    assert seen["cells"] == [] and seen["draws"] == [] and flow.sandbox["matches"] == []
    (result,) = _results(script)
    assert _message("output-picture.the-raster", node_id=repr("heights")) in _said(result)[1]
    (part,) = _parts(body)
    assert part["tool"] == TOOL and "row" not in part

    _turn(client, flow, BOB_TOKEN, script, (TOOL, {"nodeId": "heights"}))
    assert asked[1:] == asked[:1]

    # A closer look at a part of it, which takes no row either.
    closer = _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "area": [0.5, 0, 1, 0.5]}))
    assert asked[-1] == {**asked[0], "area": (0.5, 0, 1, 0.5)}
    assert [(part.get("row"), part["area"]) for part in _parts(closer)] == [(None, [0.5, 0, 1, 0.5])]


def test_a_closer_look_draws_the_part_and_stays_in_the_turn_beside_the_whole_picture(client, flow, script, seen):
    """The file is drawn again, the part the call names alone, and the model
    keeps both pictures; the whole seen again, and the same part, take the
    place of the ones before. Each look counts toward the turn's six, and the
    chat's card says which part it shows."""
    _photos_of(client, flow, "alice")
    whole = {"nodeId": "heights", "row": 1, "column": "photo"}
    left, right = [0, 0.25, 0.5, 0.75], [0.5, 0.25, 1, 0.75]

    body = _turn(client, flow, flow.token, script, (TOOL, whole), (TOOL, {**whole, "area": left}),
                 (TOOL, {**whole, "area": right}), (TOOL, {**whole, "area": left}), (TOOL, {**whole, "area": [0, 0, 1, 1]}),
                 (TOOL, {**whole, "area": []}), (TOOL, {**whole, "area": left}))

    assert [draw.get("area") for draw in seen["draws"]] == [None, tuple(left), tuple(right), tuple(left), None, None]
    assert {draw["file"] for draw in seen["draws"]} == {_link(_file("alice", 1))}
    results = _results(script)
    # The newest look at each part, and at the whole, holds its picture still.
    assert [bool(result.get("pictures")) for result in results] == [False, False, True, True, False, True, False]
    file = _message("output-picture.a-rows-file", row=1, column=repr("photo"))
    what = _message("output-picture.a-part", file=file, area="0.5, 0.25, 1, 0.75")
    assert _said(results[2]) == ("ok", _message("output-picture.taken", what=what, width=40, height=30,
                                                whose=_message("output-picture.last-results")))
    assert _said(results[-1]) == ("error", _message("view-picture.turn-cap", count=6))
    assert [(part["row"], part.get("area")) for part in _parts(body)] == [
        (1, None), (1, left), (1, right), (1, left), (1, None), (1, None)]


@pytest.mark.parametrize("area", [
    [10, 20, 50, 60], [0, 0, 1], [0.5, 0, 0.5, 1], [0, 0.8, 1, 0.2], ["0", "0", "1", "1"], "the left half",
    {"left": 0, "top": 0, "right": 1, "bottom": 1},
])
def test_an_area_that_names_no_part_is_refused_with_the_form_to_use(client, flow, script, seen, area):
    _photos_of(client, flow, "alice")

    body = _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "row": 1, "area": area}))

    (result,) = _results(script)
    assert _said(result) == ("refused", _message("output-picture.area-invalid"))
    assert "[0, 0.25, 0.5, 0.75]" in _said(result)[1]
    assert seen["draws"] == [] and _parts(body) == []


def test_a_row_past_the_end_a_row_of_minus_one_and_a_list_with_no_index_are_refused_and_nothing_is_drawn(
    client, flow, script, seen,
):
    _photos_of(client, flow, "alice")

    body = _turn(client, flow, flow.token, script,
                 (TOOL, {"nodeId": "heights", "row": 3}),
                 (TOOL, {"nodeId": "heights", "row": -1}),
                 (TOOL, {"nodeId": "heights", "row": 0, "column": "more"}),
                 (TOOL, {"nodeId": "heights", "row": 0, "column": "more", "index": 2}),
                 (TOOL, {"nodeId": "heights", "row": 0, "at": "soon"}))

    assert [_said(result) for result in _results(script)] == [
        ("refused", _message("output-picture.no-row", count=3, row=3)),
        ("refused", _message("output-picture.row-invalid")),
        ("error", _message("cell-file.a-list", count=2)),
        ("refused", _message("output-picture.no-item", count=2, index=2)),
        ("refused", _message("output-picture.at-invalid")),
    ]
    assert seen["draws"] == [] and _parts(body) == []


def test_a_call_notes_what_the_server_did_not_draw_and_never_its_own_mistake(client, flow, script, seen, monkeypatch):
    """A photo or a raster the server fails to draw, and a row it cannot
    read, are answered in words that start as those of a row past the end do.
    The skill evaluations, whose test failed then and not its agent, tell them
    apart by what the call notes on its turn (``NOT_DRAWN``), which the tool's
    next call clears."""
    from utk_curio.backend.app.agents.application import node_outputs
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.app.discovery.application import media

    down, noted = "the sandbox did not answer", _noted(monkeypatch)
    draw, parts = media.picture, node_outputs.output_parts

    def picture(service, found, **asked):
        if found == _link(_file("alice", 1)):
            raise media.DrawingUnavailable(down)
        return draw(service, found, **asked)

    def raster_picture(*_given, **_asked):
        raise api_routes.PictureNotDrawn(503, down)

    monkeypatch.setattr(media, "picture", picture)
    name = _photos_of(client, flow, "alice")
    undrawn = _message("output-picture.not-drawn", why=down)

    body = _turn(client, flow, flow.token, script,
                 *((TOOL, {"nodeId": "heights", "row": row, "column": "photo"}) for row in (1, 3, 2)))
    failed, past_the_end, drawn = (_said(result) for result in _results(script))
    assert failed == ("error", undrawn)
    assert past_the_end == ("refused", _message("output-picture.no-row", count=3, row=3))
    assert drawn[0] == "ok" and [part["row"] for part in _parts(body)] == [2]
    assert noted == [undrawn, None, None]

    # A row the sandbox no longer reads, then a raster it does not draw.
    del flow.sandbox["frames"][name]
    _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "row": 0}))
    monkeypatch.setattr(node_outputs, "output_parts",
                        lambda ref: [(name, {**part, "dataType": "raster"}) for name, part in parts(ref)])
    monkeypatch.setattr(api_routes, "raster_picture", raster_picture)
    _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights"}))
    assert noted[3:] == [_message("output-picture.not-drawn", why=""), undrawn]


def test_a_call_notes_a_file_the_server_does_not_find_or_serve_and_no_cell_that_names_none(
    client, flow, script, seen, monkeypatch,
):
    """A cell's refusal answers the call in its own words, whatever its
    status. The note alone tells a file the server does not find or serve
    from a cell that names none, and from a turn no one is known to have
    asked for."""
    from utk_curio.backend.app.agents.application import cell_files

    _photos_of(client, flow, "alice")
    noted, answers = _noted(monkeypatch), []
    statuses = (404, 415, 503, cell_files.NOT_A_FILE, cell_files.NO_ASKER)
    for status in statuses:
        monkeypatch.setattr(cell_files, "file_of_cell", lambda *_given, status=status: (
            cell_files.CellRefused(f"no file: {status}", status)))
        _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "row": 0, "column": "photo"}))
        answers.append(_said(_results(script)[-1]))

    assert answers == [("error", f"no file: {status}") for status in statuses]
    assert noted == ["no file: 404", "no file: 415", "no file: 503", None, None]
    assert seen["draws"] == []


def test_a_node_of_another_dataflow_is_not_in_this_one(client, flow, script, seen):
    _dataflow(client, flow.token, "Elsewhere", [{"id": "elsewhere", "type": CODE, "content": "return 1"}])

    _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "elsewhere", "row": 0}))

    (result,) = _results(script)
    assert _said(result) == ("error", _message("tools.node-not-in-spec", node_id=repr("elsewhere")))
    assert seen["cells"] == [] and seen["draws"] == []


def test_a_model_that_takes_no_pictures_gets_what_the_file_says_of_itself_and_nothing_is_drawn(
    client, flow, script, seen,
):
    seen["pictures"] = False
    _photos_of(client, flow, "alice")

    body = _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "row": 1}))

    what = _message("output-picture.a-rows-file", row=1, column=repr("photo"))
    (result,) = _results(script)
    assert _said(result) == ("ok", _message("output-picture.text-instead", what=what,
                                            details=json.dumps(DETAILS, ensure_ascii=False, default=str)))
    assert not result.get("pictures")
    assert seen["draws"] == [] and seen["details"] == [{"for": "alice", "file": _link(_file("alice", 1))}]
    assert _parts(body) == []


def test_a_turn_draws_at_most_six_pictures_with_view_pictures(client, flow, script, seen):
    from utk_curio.backend.app.agents.domain import pictures

    _photos_of(client, flow, "alice")
    looks = [(TOOL, {"nodeId": "heights", "row": row, "column": "photo"}) for row in range(3)]
    looks += [(TOOL, {"nodeId": "heights", "row": row, "column": "more", "index": 0}) for row in range(3)]

    body = _turn(client, flow, flow.token, script, *looks,
                 (TOOL, {"nodeId": "heights", "row": 0, "column": "more", "index": 1}),
                 ("view.picture", {"nodeId": "chart"}))

    assert len(seen["draws"]) == pictures.MAX_PER_TURN == 6
    capped = ("error", _message("view-picture.turn-cap", count=6))
    assert _said(_results(script)[-1]) == capped
    assert [_said(result) for result in _results(script, "view.picture")] == [capped]
    assert len(_parts(body)) == 6


def test_no_answer_event_ask_or_stored_chat_holds_a_pictures_bytes(client, flow, script, seen, monkeypatch):
    """The tool asks no tab: the turn tells no picture ask, and its ask, as a
    tab that opens while it runs reads it (``turn_jobs.asks_of``), holds the
    call's result and no picture ask. The turn's answer, its events, its ask
    and the stored chat name the picture by its id, never its bytes."""
    from utk_curio.backend.app.agents.application import view_pictures
    from utk_curio.backend.app.agents.application.turns import titles, turn_jobs
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.backend.app.agents.repositories import view_pictures as picture_store
    from utk_curio.backend.app.collaboration import roles

    _photos_of(client, flow, "alice")
    # Each event the turn tells the room, and the asks as they stand at each of its model's requests.
    told, asks = [], []
    telling = roles.tell_editors

    def tell_editors(project_id, event, payload, *, app=None):
        if event == turn_jobs.EVENT and project_id == flow.pid:
            told.append(payload)
        return telling(project_id, event, payload, app=app)

    def asked_then_scripted(config, messages, **kwargs):
        if not (messages and messages[0].get("content") == titles.title_prompt()):
            asks.append(turn_jobs.asks_of(flow.key, flow.pid, flow.att))
        return script(config, messages, **kwargs)

    monkeypatch.setattr(roles, "tell_editors", tell_editors)
    monkeypatch.setattr(providers, "run_chat_turn", asked_then_scripted)

    body = _turn(client, flow, flow.token, script, (TOOL, {"nodeId": "heights", "row": 0}))

    (part,) = _parts(body)
    # The request after the call's: the ask still runs, its call answered, and no tab was asked.
    (running,) = asks[-1]
    held = [(event["event"], event["data"]) for event in running["events"]]
    assert running["state"] == turn_jobs.RUNNING
    assert [data for name, data in held if name == "tool_result"] == [{"tool": TOOL, "status": "ok"}]
    events = [envelope["event"] for envelope in told]
    assert "tool_result" in events and events[-1] == "done"
    assert view_pictures.EVENT not in events and view_pictures.EVENT not in [name for name, _data in held]
    session = client.get(f"/api/agents/projects/{flow.pid}/attachments/{flow.att}/session",
                         headers=_auth(flow.token))
    assert session.status_code == 200, session.get_data(as_text=True)
    said = json.dumps({"turn": body, "events": told, "asks": asks, "session": session.get_json()})
    # How every JPEG starts in base64, as a data URL or a JSON field would hold it.
    jpeg_in_base64 = base64.b64encode(seen["jpeg"][:3]).decode("ascii")
    assert part["pictureId"] in said and part["pictureId"] in json.dumps(told) and jpeg_in_base64 not in said
    folder = picture_store.pictures_dir(flow.key, flow.pid)
    assert (folder / f"{part['pictureId']}.jpg").read_bytes() == seen["jpeg"]
    record = (folder / f"{part['pictureId']}.json").read_bytes()
    assert seen["jpeg"][:3] not in record and jpeg_in_base64.encode("ascii") not in record


def test_after_a_refused_picture_a_call_answers_at_once_and_draws_nothing(app, flow, seen):
    """Once the model's server refused a request that carried a picture, a
    call of the tool in that turn is not run: it names the read that tells
    of the output without a picture, and finds and draws nothing."""
    from utk_curio.backend.app.agents.application import output_pictures, tool_rounds, view_pictures

    loop_ctx = {"granted": ["node.output.read", TOOL], "target": None}
    view_pictures.withhold(loop_ctx)
    minted: list = []

    output_pictures.ready(flow.key, flow.pid, loop_ctx, {"tool": TOOL, "params": {"nodeId": "heights", "row": 0}},
                          None)
    status, text = output_pictures.see(flow.key, flow.pid, loop_ctx, minted)

    assert (status, text) == ("error", _message("output-picture.withheld-read-instead", tools="node.output.read"))
    assert isinstance(text, tool_rounds.NotRun)
    assert minted == [] and seen["cells"] == [] and seen["draws"] == []


def test_a_chat_on_the_canvas_is_handed_a_views_skills_with_its_first_picture_of_the_views_output(
    client, flow, script, seen,
):
    """The View Analyst's chat is on the canvas and holds none of a node's
    skills. A picture of a file the Python node's rows name comes with none,
    since that node draws no view; its first picture of a file the chart's
    rows name, the rows the chart is given, comes with the chart's skills
    after its own words, as skill.read loads them, and its turn records them
    as loaded; its next picture of the chart's comes with none."""
    _photos_of(client, flow, "alice")
    on_the_chart = ["widgets", "selection-chips", "vega-lite-starter", "vega-lite-maps", "vega-lite-views"]
    handed = _message("skills.handed-with-a-view", node_id=repr("chart"), names=", ".join(on_the_chart))

    body = _turn(client, flow, flow.token, script,
                 (TOOL, {"nodeId": "heights", "row": 0, "column": "photo"}),
                 (TOOL, {"nodeId": "chart", "row": 1, "column": "photo"}),
                 (TOOL, {"nodeId": "chart", "row": 2, "column": "photo"}))

    of_heights, first, second = _results(script)
    assert "<skill_content" not in of_heights["content"] and handed not in of_heights["content"]
    status, said = _said(first)
    what = _message("output-picture.a-rows-file", row=1, column=repr("photo"))
    taken = _message("output-picture.taken", what=what, width=40, height=30,
                     whose=_message("output-picture.last-results"))
    assert status == "ok" and said.startswith(f"{taken}\n\n{handed}"), said[:400]
    assert [said.count(f'<skill_content name="{name}">') for name in on_the_chart] == [1] * len(on_the_chart)
    assert "<skill_content" not in second["content"] and handed not in second["content"]
    assert len(_parts(body)) == 3 and all(result.get("pictures") for result in (of_heights, first, second))
    assert _last_execution(client, flow)["skillsLoaded"] == on_the_chart
