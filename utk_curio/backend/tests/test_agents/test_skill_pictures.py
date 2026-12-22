"""A skill's pictures: an agent that reads one sees it, and the Skill Catalog lists and serves them.

One of a skill's files is a picture when it is named ``.png``, ``.jpg`` or
``.jpeg``, is no link, is a PNG or a JPEG to its end and keeps the bounds of
every picture an agent sees (``skill_pictures.picture_at``). ``skill.read`` of
one hands it to the model with the call's result, as ``node.output.picture``
hands an image a node made: what the call does is decided before it runs, the
picture trial asked only for a picture that goes, and it counts with the
turn's other pictures. No card of the chat shows it, nothing is kept, and
nothing told of the turn holds its bytes. A model that takes no pictures, and
a turn whose server refused one, are told that none was sent and that the
skill's text may say what it shows. A picture the conversation no longer holds,
its result left out of one too long, is read again. The Skill Catalog gives a
skill's pictures with its text, each with its caption and its size, and serves
their bytes to whoever sees the skill, of each kind it lists.

Runs go through the scripted provider (``testing_provider``), on the account's
own skill ``street-trees``, imported with its pictures, but where a test names
another's. New names are read inside each test, so this module imports on a
checkout without them.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import struct
import zipfile
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from utk_curio.backend.app.agents.domain import pictures, skills
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import Picture
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_package_skills as package_skills
from utk_curio.backend.tests.test_agents import test_user_skills as user_skills
from utk_curio.backend.tests.test_agents.test_agent_skills import _tail
from utk_curio.backend.tests.test_agents.test_catalog_entry_parity import _make_user
from utk_curio.backend.tests.test_agents.test_turn_until_answer import (  # noqa: F401 - two of them are fixtures
    CA,
    CHART,
    NB,
    PATHS,
    TOO_LONG,
    VA,
    _ask,
    _attach,
    _call,
    _last_turn,
    _message,
    _run_calls,
    _tool_message,
    headers,
    project,
)

NAME = user_skills.NAME
PITS = "assets/pits.png"
OAK = "assets/oak.jpg"
SPECIES = "references/species.md"
#: What the skill's agents read of it: a link to one picture, then the other.
BODY = (
    "## Street trees\n\nCount trees by block. The [photo of an oak](assets/oak.jpg) shows one in leaf.\n\n"
    "![Five kinds of tree pit, one drawing each](assets/pits.png)\n\nA pit with no tree is drawn empty.\n"
)
#: What a text that holds a picture's bytes says: a PNG's or a JPEG's header
#: read as text, and how each starts in base64.
BYTES_AS_TEXT = ("IHDR", "JFIF", "iVBOR", "/9j/")


def _png() -> bytes:
    """A PNG of 90 x 110 pixels."""
    return pictures.drawn_number("5")


def _jpeg() -> bytes:
    """A JPEG of 40 x 30 pixels."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 30), (30, 120, 200)).save(out, "JPEG")
    return out.getvalue()


def _png_of(width: int, height: int) -> bytes:
    """How a PNG of *width* x *height* pixels starts, all its size is read from."""
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s", 13, b"IHDR") + struct.pack(">II", width, height)
            + b"\x08\x00\x00\x00\x00")


#: Each picture of the skill: its bytes, the type they say, its size and its caption.
PICTURES = {
    PITS: (_png, "image/png", 90, 110, "Five kinds of tree pit, one drawing each"),
    OAK: (_jpeg, "image/jpeg", 40, 30, "photo of an oak"),
}
#: Files named as pictures that are none: each its bytes, and the message an
#: agent that reads it gets.
NO_PICTURES = {
    "assets/wide.png": (lambda: _png_of(1601, 10), "skill-picture.too-large"),
    "assets/heavy.png": (lambda: _png() + bytes(1024 * 1024), "skill-picture.too-large"),
    "assets/words.png": (lambda: b"A pit with a stump in it.\n", "skill-picture.no-picture"),
    "assets/drawing.png": (lambda: b'<svg xmlns="http://www.w3.org/2000/svg"/>', "skill-picture.no-picture"),
    "assets/empty.jpg": (lambda: b"", "skill-picture.no-picture"),
    "assets/half-a-drawing.png": (lambda: _png()[:len(_png()) // 2], "skill-picture.no-picture"),
    "assets/half-a-photo.jpg": (lambda: _jpeg()[:-2], "skill-picture.no-picture"),
}


def _files(body: str = BODY) -> dict:
    return {"SKILL.md": user_skills._skill_md(body=body), SPECIES: "Oak, elm, maple.\n", PITS: _png(), OAK: _jpeg()}


def _write(folder, files: dict) -> None:
    """Write *files*, each its text or its bytes by its path, into *folder*."""
    for path, content in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def _picture(path: str) -> Picture:
    make, media_type, *_ = PICTURES[path]
    return Picture(make(), media_type)


def _taken(path: str) -> str:
    """What the call that reads the picture at *path* answers."""
    _make, _media_type, width, height, _caption = PICTURES[path]
    return _message("skill-picture.taken", name=NAME, path=path, width=width, height=height)


def _read(path: str | None = None, call_id: str = "c1") -> dict:
    """A reply whose native call reads the file of the skill at *path*, or the skill."""
    return {"toolCalls": [_call("skill.read", {"name": NAME, **({"path": path} if path else {})}, call_id)]}


def _pictures(messages: list) -> list:
    """The pictures the request *messages* holds, those of each message that holds any."""
    return [message["pictures"] for message in messages if message.get("pictures")]


def _imported(client, headers, files: dict, *agents) -> None:
    """The account's own skill, imported with *files* and given to *agents*."""
    made = client.post(user_skills.IMPORT, headers=headers, content_type="multipart/form-data",
                       data=user_skills._form(files, agents=list(agents)))
    assert made.status_code == 201, made.get_data(as_text=True)


@pytest.fixture()
def chat(client, user_and_token, headers, project):
    """The Node Builder's chat on a dataflow's canvas, whose model calls
    tools natively and takes pictures, and which holds the account's own
    skill, kept in ``folder``."""
    _imported(client, headers, _files(), NB)
    testing_provider.script_chat_capabilities(tools=True, pictures=True)
    user, _token = user_and_token
    return SimpleNamespace(client=client, headers=headers, project=project, key=_user_dir_key(user),
                           att=_attach(client, headers, project, NB), folder=user_skills._kept(user))


def _turn(chat, *replies, path: str = "run") -> list[list]:
    """The requests of one turn of *chat*, whose model makes *replies* and then answers."""
    before = len(_run_calls())
    testing_provider.push_replies(*replies, "Done.", attachment=chat.att)
    ended = _ask(chat.client, chat.headers, chat.project, chat.att, path)
    assert str(ended.get("reply")).endswith("Done.") and testing_provider.pending() == 0, ended
    return _run_calls()[before:]


def _calls(chat) -> list[tuple[str, str]]:
    """Each call of the chat's last turn, its tool and its status, as its record keeps them."""
    execution = _last_turn(chat.client, chat.headers, chat.project, chat.att)["execution"]
    return [(call["tool"], call["status"]) for call in execution["toolCalls"]]


# --- An agent that reads one sees it ---------------------------------------------------------


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("native", [True, False], ids=["native", "fenced"])
@pytest.mark.parametrize("file", [PITS, OAK], ids=["png", "jpeg"])
def test_the_request_after_the_call_holds_the_picture_and_none_of_its_bytes_as_text(chat, file, native, path):
    """The model reads a picture of the skill, a PNG or a JPEG, calling the
    tool natively or in a fenced block. Its next request holds the picture
    itself with the call's result, whose text gives its path and its size,
    and no text of the request holds its bytes."""
    testing_provider.script_chat_capabilities(tools=native, pictures=True)
    fenced = _tail({"toolRequest": {"tool": "skill.read", "params": {"name": NAME, "path": file}}})
    first, second = _turn(chat, _read(file) if native else fenced, path=path)
    assert _pictures(first) == []
    assert _pictures(second) == [[_picture(file)]] and second[-1]["pictures"] == [_picture(file)]
    said = _taken(file)
    assert said is not None and second[-1]["content"] == (said if native else f"[tool result] skill.read: ok\n{said}")
    texts = json.dumps([{key: value for key, value in message.items() if key != "pictures"} for message in second],
                       default=str)
    assert [sign for sign in BYTES_AS_TEXT if sign in texts] == []
    assert _calls(chat) == [("skill.read", "ok")]


@pytest.mark.parametrize("path", PATHS)
def test_no_card_shows_it_nothing_is_kept_and_nothing_told_of_the_turn_holds_its_bytes(chat, monkeypatch, path):
    """The turn's answer, each event it tells the room, its ask as a tab that
    opens while it runs reads it, and the stored chat hold no byte of the
    picture and no card of it, and no picture is kept beside the chats."""
    from utk_curio.backend.app.agents.application.turns import turn_jobs
    from utk_curio.backend.app.agents.repositories import view_pictures as picture_store
    from utk_curio.backend.app.collaboration import roles

    told, asks = [], []
    telling, answering = roles.tell_editors, testing_provider.run_scripted_turn

    def tell_editors(project_id, event, payload, *, app=None):
        told.append({"event": event, "payload": payload})
        return telling(project_id, event, payload, app=app)

    def noting_the_ask(messages, **asked):
        asks.append(turn_jobs.asks_of(chat.key, chat.project, chat.att))
        return answering(messages, **asked)

    monkeypatch.setattr(roles, "tell_editors", tell_editors)
    monkeypatch.setattr(testing_provider, "run_scripted_turn", noting_the_ask)
    testing_provider.push_replies(_read(PITS), "Five kinds of pit.", attachment=chat.att)
    ended = _ask(chat.client, chat.headers, chat.project, chat.att, path)

    stored = _last_turn(chat.client, chat.headers, chat.project, chat.att)
    said = json.dumps({"turn": ended, "events": told, "asks": asks, "stored": stored})
    # The call's result was told, and an ask was read while the turn ran.
    assert "tool_result" in json.dumps(told) and any(asks), said[:2000]
    assert [sign for sign in BYTES_AS_TEXT if sign in said] == []
    parts = [part.get("type") for turn in (ended, stored) for part in turn.get("content") or []]
    assert "picture" not in parts and not picture_store.pictures_dir(chat.key, chat.project).exists()


def test_a_model_that_takes_no_pictures_is_told_so_and_that_the_skills_text_says_what_it_shows(chat):
    """The call succeeds, sends no picture, and says each time that none was
    sent: the picture was not read, so no line says the conversation holds
    it."""
    testing_provider.script_chat_capabilities(tools=True, pictures=False)
    *_, last = _turn(chat, _read(PITS, "c1"), _read(PITS, "c2"))
    said = _message("skill-picture.text-instead", name=NAME, path=PITS)
    assert said is not None
    assert [(_tool_message(last, call)["content"], _tool_message(last, call)["is_error"]) for call in ("c1", "c2")] == [
        (said, False)] * 2
    assert _pictures(last) == [] and _calls(chat) == [("skill.read", "ok")] * 2


def test_the_picture_trial_is_asked_only_for_a_picture_that_would_go(chat, monkeypatch):
    """Whether the model takes pictures is asked of its endpoint in a charged
    request. Reading the skill, a text, an SVG, a file named as a picture
    that is none, one too large and one the skill does not hold asks none;
    reading a picture asks, and reading it again, which the conversation
    holds, does not."""
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities

    asked = []

    def picture_capability(config, user_key):
        asked.append(user_key)
        return chat_capabilities.PictureCapability(True, "test")

    monkeypatch.setattr(chat_capabilities, "picture_capability", picture_capability)
    _write(chat.folder, {"assets/drawing.svg": "<svg/>",
                         **{path: make() for path, (make, _why) in NO_PICTURES.items()}})
    *_, last = _turn(chat, _read(None, "c1"), _read("assets/words.png", "c2"), _read(SPECIES, "c3"),
                     _read("assets/wide.png", "c4"), _read("assets/drawing.svg", "c5"), _read("assets/none.png", "c6"))
    assert asked == [] and _pictures(last) == []
    # An SVG is read as the text it is.
    assert "<svg/>" in _tool_message(last, "c5")["content"]
    *_, last = _turn(chat, _read(PITS, "c7"), _read(PITS, "c8"))
    assert asked == [chat.key] and _pictures(last) == [[_picture(PITS)]]


@pytest.mark.parametrize("status", [400, 413, 422])
@pytest.mark.parametrize("native", [True, False], ids=["native", "fenced"])
def test_once_the_server_refused_a_picture_none_goes_in_that_turn_and_that_one_was_not_read(chat, native, status):
    """The model's server refuses the request that carries the picture. It is
    asked again without it, the call's result saying that none was sent. Read
    again in that turn, the picture is answered as withheld, never as one the
    conversation holds, as is another picture of the skill; a text file is
    read as ever. The next turn reads the picture and sends it."""
    testing_provider.script_chat_capabilities(tools=native, pictures=True)

    def read(path, call_id):
        return _read(path, call_id) if native else _tail(
            {"toolRequest": {"tool": "skill.read", "params": {"name": NAME, "path": path}}})

    requests = _turn(chat, read(PITS, "c1"), {"error": "This model takes no pictures.", "status": status},
                     read(PITS, "c2"), read(OAK, "c3"), read(SPECIES, "c4"))
    assert [bool(_pictures(messages)) for messages in requests] == [False, True, False, False, False, False]
    results = [message["content"] for message in requests[-1] if message.get("role") == "tool"
               or str(message.get("content")).startswith("[tool result]")]
    expected = [_message("skill-picture.not-sent", name=NAME, path=PITS),
                _message("skill-picture.withheld", name=NAME, path=PITS),
                _message("skill-picture.withheld", name=NAME, path=OAK), "Oak, elm, maple."]
    assert None not in expected and len(results) == 4, results
    assert [words in result for words, result in zip(expected, results)] == [True] * 4, results
    assert _taken(PITS) not in results[0]
    assert _calls(chat) == [("skill.read", status) for status in ("ok", "error", "error", "ok")]
    *_, later = _turn(chat, read(PITS, "c5"))
    assert _pictures(later) == [[_picture(PITS)]]


def test_a_turn_sees_at_most_six_pictures_and_a_later_turn_the_seventh(chat):
    """Six pictures of the skill go, and stay in the turn's requests; the
    seventh call says the turn saw its six and runs nothing, while a text is
    read as ever. The next turn sees the seventh."""
    seven = [f"assets/{number}.png" for number in range(1, 8)]
    _write(chat.folder, {path: pictures.drawn_number(path[7]) for path in seven})
    *_, last = _turn(chat, *(_read(path, f"c{at}") for at, path in enumerate(seven, 1)), _read(SPECIES, "c8"))
    assert _pictures(last) == [[Picture(pictures.drawn_number(path[7]), "image/png")] for path in seven[:6]]
    assert _tool_message(last, "c7")["content"] == f"error: {_message('view-picture.turn-cap', count=6)}"
    assert "Oak, elm, maple." in _tool_message(last, "c8")["content"]
    *_, later = _turn(chat, _read(seven[6], "c9"))
    assert _pictures(later) == [[Picture(pictures.drawn_number("7"), "image/png")]]


def test_a_skills_pictures_and_a_views_count_together(client, headers, user_and_token):
    """The View Analyst sees six pictures of the skill, then looks at the
    chart: that turn saw its six, so no tab is asked for one."""
    _imported(client, headers, _files(), VA)
    six = [f"assets/{number}.png" for number in range(1, 7)]
    _write(user_skills._kept(user_and_token[0]), {path: pictures.drawn_number(path[7]) for path in six})
    made = client.post("/api/projects", headers=headers, json={"name": "chart", "outputs": [], "spec": {"dataflow": {
        "nodes": [{"id": "chart", "type": CHART, "goal": "", "content": "{}", "x": 0, "y": 0}],
        "edges": [], "packages": []}}})
    assert made.status_code == 201, made.get_data(as_text=True)
    testing_provider.script_chat_capabilities(tools=True, pictures=True)
    here = SimpleNamespace(client=client, headers=headers, project=made.get_json()["id"],
                           att=_attach(client, headers, made.get_json()["id"], VA))
    *_, last = _turn(here, *(_read(path, f"c{at}") for at, path in enumerate(six, 1)),
                     {"toolCalls": [_call("view.picture", {"nodeId": "chart"}, "c7")]})
    assert len(_pictures(last)) == 6
    said = _tool_message(last, "c7")["content"]
    assert said.startswith(f"error: {_message('view-picture.turn-cap', count=6)}"), said[:300]


def test_a_picture_the_conversation_holds_is_not_sent_twice_and_a_later_turn_reads_it_again(chat):
    """Read twice in a turn, the picture goes once, and the second call says
    the conversation holds it. A picture stays in the turn that saw it, so
    the next turn starts with none and its call sends it."""
    *_, last = _turn(chat, _read(PITS, "c1"), _read(PITS, "c2"))
    assert _tool_message(last, "c1")["content"] == _taken(PITS)
    assert _tool_message(last, "c2")["content"] == _message("skills.file-already-read", name=NAME, path=PITS)
    assert _pictures(last) == [[_picture(PITS)]]
    first, second = _turn(chat, _read(PITS, "c3"))
    assert _pictures(first) == []
    assert _tool_message(second, "c3")["content"] == _taken(PITS) and _pictures(second) == [[_picture(PITS)]]


@pytest.mark.parametrize("file", [*NO_PICTURES, "assets/link.png"], ids=lambda file: file.split("/")[1].split(".")[0])
def test_a_file_named_as_a_picture_that_is_none_gets_words_of_its_own(chat, file):
    """One larger than a skill's picture may be, in pixels or in bytes; a
    text; an SVG; an empty file; a PNG and a JPEG cut short, with which a
    model's server can fail; and a link to a picture. The call fails, saying
    whether the file is too large or no picture, and sends neither a picture
    nor the file's bytes read as text."""
    if file in NO_PICTURES:
        make, why = NO_PICTURES[file]
        _write(chat.folder, {file: make()})
    else:
        why = "skill-picture.no-picture"
        (chat.folder / file).symlink_to(chat.folder / PITS)
    *_, last = _turn(chat, _read(file))
    values = {"side": "1,600", "bytes": "1,048,576"} if why == "skill-picture.too-large" else {}
    said = _message(why, name=NAME, path=file, **values)
    result = _tool_message(last, "c1")
    assert said is not None and (result["content"], result["is_error"]) == (f"error: {said}", True), result
    assert _pictures(last) == [] and _calls(chat) == [("skill.read", "error")]


def test_a_picture_named_in_capitals_is_one(chat):
    """How a name ends is read in any case: the skill lists the picture, and
    the model sees it."""
    named = "assets/STUMP.PNG"
    _write(chat.folder, {named: _png()})
    read = chat.client.get(f"/api/agents/skills/{NAME}", headers=chat.headers).get_json()
    assert named in [picture["path"] for picture in read["pictures"]]
    *_, last = _turn(chat, _read(named))
    assert _pictures(last) == [[_picture(PITS)]]


def test_a_picture_gone_since_the_skill_was_read_is_not_listed_and_its_call_fails(tmp_curio, tmp_path):
    """The file goes after the skill's files were read, as an import of the
    skill again can take it: the list holds the skill's other picture, and
    the call of an agent that holds the skill as it was fails, sending none."""
    from utk_curio.backend.app.agents.application import skill_pictures, skill_runs, view_pictures

    _write(tmp_path / NAME, _files())
    skill = skills.parse(tmp_path / NAME, strict=False)
    (tmp_path / NAME / PITS).unlink()
    assert [picture["path"] for picture in skill_pictures.listed(skill)] == [OAK]
    loop_ctx = {"skills": skill_runs.RunSkills(catalog=(skill,))}
    skill_pictures.ready("1", loop_ctx, {"tool": skill_runs.TOOL, "params": {"name": NAME, "path": PITS}}, None)
    status, _text = skill_pictures.see(loop_ctx)
    assert status == "error" and view_pictures.seen(loop_ctx) is None


def test_a_failure_that_repeats_the_request_puts_no_byte_of_the_picture_in_the_chat(chat):
    """The model's server fails on the request that carries the picture, and
    its error repeats that request. The turn ends with the error, which its
    answer and the stored chat hold without the picture's bytes."""
    repeated = f"cannot read data:image/jpeg;base64,{base64.b64encode(_jpeg()).decode('ascii')}"
    testing_provider.push_replies(_read(OAK), {"error": repeated, "status": 500}, attachment=chat.att)
    ended = chat.client.post(f"/api/agents/projects/{chat.project}/attachments/{chat.att}/run",
                             json={"message": "go"}, headers=chat.headers)
    stored = _last_turn(chat.client, chat.headers, chat.project, chat.att)
    assert _pictures(_run_calls()[-1]) == [[_picture(OAK)]] and ended.status_code == 502
    for said in (ended.get_data(as_text=True), json.dumps(stored)):
        assert "cannot read data:image/jpeg" in said and [sign for sign in BYTES_AS_TEXT if sign in said] == [], said


def test_a_path_outside_the_skill_is_refused_as_for_a_text(chat):
    """A path up and out of the skill, one that leads back in, an absolute
    one and one of its ``evals/`` name no file of the skill: the call is
    refused with the skill's files, as for a text, and sends no picture."""
    _write(chat.folder, {"evals/seen.png": _png()})
    _write(chat.folder.parent / "other", {PITS: _png()})
    outside = ["../other/assets/pits.png", "assets/../assets/pits.png", "/etc/pits.png", "evals/seen.png"]
    files = ", ".join(sorted([OAK, PITS, SPECIES]))
    for path in outside:
        *_, last = _turn(chat, _read(path))
        said = _message("skills.no-such-file", name=NAME, path=repr(path), files=files)
        assert _tool_message(last, "c1")["content"] == f"refused: {said}", path
        assert _pictures(last) == [], path


# --- A conversation too long for the model ---------------------------------------------------


def test_a_picture_left_out_of_a_too_long_conversation_is_read_and_sent_again(tmp_curio, tmp_path, monkeypatch):
    """The results of the calls before the last round are left out, a
    picture's among them, and with it its picture. The same call made again
    sends it, as another of the turn's pictures, never saying that the
    conversation holds it; read once more, it does."""
    from utk_curio.backend.app.agents.application import skill_runs, tool_rounds, tools, view_pictures
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities
    from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn, ToolCall

    monkeypatch.setattr(chat_capabilities, "picture_capability",
                        lambda config, user_key: chat_capabilities.PictureCapability(True, "test"))
    _write(tmp_path / NAME, _files())
    run = skill_runs.RunSkills(catalog=(skills.parse(tmp_path / NAME, strict=False),))
    loop_ctx = {"skills": run, "granted": [skill_runs.TOOL], "attachment_id": "a1",
                "native_tools": [{"name": tools.wire_name(skill_runs.TOOL)}]}
    conversation = tool_rounds._RunConversation(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "go"}], loop_ctx)

    def read(path, call_id) -> str:
        """One round that reads *path*, as the turn's loop makes it (``turn_loop._tool_round``): what it says."""
        req = {"type": "toolRequest", "tool": skill_runs.TOOL, "params": {"name": NAME, "path": path}}
        view_pictures.ask("1", "p1", loop_ctx, req, None)
        status, text = tool_rounds._execute_tool_request("1", "p1", loop_ctx, req, [], [])
        assert status == "ok", text
        call = ToolCall(id=call_id, name=tools.wire_name(skill_runs.TOOL), arguments=req["params"])
        conversation.add_call_round(ChatTurn(text="", tool_calls=(call,)), req, status, text,
                                    fenced_feedback=tool_rounds._tool_result_message(skill_runs.TOOL, status, text))
        conversation.show_picture(view_pictures.seen(loop_ctx))
        return text

    assert read(PITS, "c1") == _taken(PITS) and _pictures(conversation.messages) == [[_picture(PITS)]]
    read(SPECIES, "c2")
    assert conversation.shrink()
    assert _pictures(conversation.messages) == []
    assert _taken(PITS) not in _tool_message(conversation.messages, "c1")["content"]
    assert read(PITS, "c3") == _taken(PITS) and _pictures(conversation.messages) == [[_picture(PITS)]]
    assert loop_ctx[view_pictures._TAKEN] == 2
    assert read(PITS, "c4") == _message("skills.file-already-read", name=NAME, path=PITS)
    assert _pictures(conversation.messages) == [[_picture(PITS)]]


@pytest.mark.parametrize("path", PATHS)
def test_a_picture_refused_with_a_conversation_too_long_is_withheld_never_said_to_be_held(chat, path):
    """A server's refusal of a request that carries a picture takes the
    pictures out first: here it refuses that one too, and the older results
    are left out. The call made again is answered as withheld, which is true,
    never that the conversation holds the picture."""
    requests = _turn(chat, _read(PITS, "c1"), {"toolCalls": [_call("node.read", {"nodeId": "n1"}, "c2")]},
                     TOO_LONG, TOO_LONG, _read(PITS, "c3"), path=path)
    assert [bool(_pictures(messages)) for messages in requests] == [False, True, True, False, False, False]
    left_out = _message("tool-round.result-left-out",
                        call=f"skill.read {json.dumps({'name': NAME, 'path': PITS}, separators=(',', ':'))}")
    assert _tool_message(requests[-1], "c1")["content"] == left_out
    withheld = _message("skill-picture.withheld", name=NAME, path=PITS)
    assert withheld is not None and _tool_message(requests[-1], "c3")["content"] == f"error: {withheld}"


# --- Each kind of skill, in a run and in the Skill Catalog -------------------------------------


@pytest.fixture(params=["own", "published", "package", "curio"])
def held(request, client, db, user_and_token, headers, tmp_path, monkeypatch):
    """The skill as alice sees one of each kind: her own, one bob published,
    one of a package in her store, and one Curio ships. ``folder`` is where
    it lies, and ``dataflow()`` a dataflow whose Node Builder holds it."""
    user, _token = user_and_token
    key, packages = _user_dir_key(user), []
    # A package's skill and Curio's are read strictly.
    strict = {**_files(), "SKILL.md": package_skills._skill(NAME, BODY)}
    if request.param == "own":
        _imported(client, headers, _files())
        folder = user_skills._kept(user)
    elif request.param == "published":
        from utk_curio.backend.app.agents.repositories.publications import SKILLS

        _make_user(db, "bob", "bob-token")
        _imported(client, _auth("bob-token"), _files())
        shared = client.post("/api/agents/skills/publications", json={"name": NAME}, headers=_auth("bob-token"))
        assert shared.status_code == 201, shared.get_data(as_text=True)
        folder = SKILLS.entry_dir(NAME)
    elif request.param == "package":
        from utk_curio.backend.app.packages.repositories.store import user_packages_dir

        packages = [package_skills._store_package(key, "acme.trees", {NAME: strict["SKILL.md"]})]
        folder = user_packages_dir(key) / packages[0] / "skills" / NAME
        _write(folder, strict)
    else:
        root = tmp_path / "skills"
        shutil.copytree(skills.skills_dir(), root)
        folder = root / NAME
        _write(folder, strict)
        monkeypatch.setattr(skills, "skills_dir", lambda: root)

    def dataflow() -> str:
        if not packages:
            added = client.post(f"/api/agents/definitions/{NB}/skills", json={"skill": NAME}, headers=headers)
            assert added.status_code == 200, added.get_data(as_text=True)
        return package_skills._project(client, headers, packages=packages,
                                       nodes=[{"id": "n1", "type": CA, "content": "return 1", "x": 0, "y": 0}])

    return SimpleNamespace(folder=folder, dataflow=dataflow)


def test_an_agent_sees_a_picture_of_each_kind_of_skill(client, headers, held):
    dataflow = held.dataflow()
    testing_provider.script_chat_capabilities(tools=True, pictures=True)
    here = SimpleNamespace(client=client, headers=headers, project=dataflow,
                           att=_attach(client, headers, dataflow, NB))
    *_, last = _turn(here, _read(PITS, "c1"), _read(OAK, "c2"))
    assert _pictures(last) == [[_picture(PITS)], [_picture(OAK)]]
    assert [_tool_message(last, call)["content"] for call in ("c1", "c2")] == [_taken(PITS), _taken(OAK)]


def test_the_skill_catalog_gives_each_kind_of_skill_its_pictures_and_serves_them(client, headers, held):
    """A skill's text comes with its pictures: those its body names in the
    body's order, each under that image's or link's words, then the others
    by path, each under its path. Its files are listed as ever, pictures or
    not. Each picture is served as the type its bytes say, whatever its name
    says, and never cached."""
    _write(held.folder, {"assets/a pit.png": _jpeg(), "assets/words.png": b"A pit with a stump in it.\n"})
    read = client.get(f"/api/agents/skills/{NAME}", headers=headers).get_json()
    named = [{"path": path, "caption": PICTURES[path][4], "width": PICTURES[path][2], "height": PICTURES[path][3]}
             for path in (OAK, PITS)]
    assert read["pictures"] == [
        *named, {"path": "assets/a pit.png", "caption": "assets/a pit.png", "width": 40, "height": 30}]
    assert read["files"] == sorted([OAK, PITS, SPECIES, "assets/a pit.png", "assets/words.png"])
    for path, data, media_type in ((PITS, _png(), "image/png"), (OAK, _jpeg(), "image/jpeg"),
                                   ("assets/a pit.png", _jpeg(), "image/jpeg")):
        served = client.get(f"/api/agents/skills/{NAME}/pictures/{quote(path)}", headers=headers)
        assert (served.status_code, served.mimetype, served.data == data) == (200, media_type, True), path
        assert served.headers["X-Content-Type-Options"] == "nosniff"
        assert served.headers["Cache-Control"] == "private, no-store"


@pytest.mark.parametrize("path", [
    "SKILL.md", SPECIES, "evals/seen.png", "assets/none.png", "../other/assets/pits.png", "assets/../assets/pits.png",
    "%2e%2e/other/assets/pits.png", "assets/drawing.svg", "assets/link.png", *NO_PICTURES,
])
def test_a_path_that_is_no_picture_of_the_skill_is_not_found(client, user_and_token, headers, path):
    """Its text, a text file, an evaluation's picture, a file it does not
    hold, a way out of its folder, an SVG, a link, and each file named as a
    picture that is none."""
    _imported(client, headers, _files())
    folder = user_skills._kept(user_and_token[0])
    _write(folder, {"evals/seen.png": _png(), "assets/drawing.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>',
                    **{file: make() for file, (make, _why) in NO_PICTURES.items()}})
    _write(folder.parent / "other", {PITS: _png()})
    (folder / "assets/link.png").symlink_to(folder / PITS)
    served = client.get(f"/api/agents/skills/{NAME}/pictures/{path}", headers=headers)
    assert served.status_code == 404 and "holds no picture" in served.get_json()["error"], served.get_data(as_text=True)
    # The skill's own picture is served all the same.
    assert client.get(f"/api/agents/skills/{NAME}/pictures/{PITS}", headers=headers).data == _png()


def test_a_picture_is_served_only_signed_in_and_to_who_sees_the_skill(client, db, user_and_token, headers):
    """bob's own skill, which he has not published, is his alone: alice reads
    neither it nor its picture. No one reads one signed out."""
    _make_user(db, "bob", "bob-token")
    _imported(client, _auth("bob-token"), _files())
    url = f"/api/agents/skills/{NAME}/pictures/{PITS}"
    assert client.get(url, headers=_auth("bob-token")).data == _png()
    assert client.get(url, headers=headers).status_code == 404
    assert client.get(url).status_code == 401


# --- What one is called, and how it travels -----------------------------------------------------


@pytest.mark.parametrize("body, caption", [
    ("![The pits](assets/pits.png)", "The pits"),
    ("See [the pits](assets/pits.png).", "the pits"),
    ("![The pits](./assets/pits.png \"A title\")", "The pits"),
    ("![The pits](<assets/pits.png>)", "The pits"),
    ("![The pits](assets/%70its.png)", "The pits"),
    ("![The\n  pits](assets/pits.png)", "The pits"),
    ("[the first](assets/pits.png) and ![the second](assets/pits.png)", "the first"),
    ("[![The pits](assets/pits.png)](https://example.org/pits)", "The pits"),
    ("![](assets/pits.png)", PITS),
    ("![Another's](../other/assets/pits.png) ![A copy](https://example.org/assets/pits.png)", PITS),
    ("assets/pits.png shows them.", PITS),
], ids=["image", "link", "title", "brackets", "percent", "two-lines", "first", "in-a-link", "no-words", "elsewhere",
        "no-link"])
def test_a_caption_is_the_words_of_the_first_image_or_link_that_leads_to_it_else_its_path(tmp_path, body, caption):
    from utk_curio.backend.app.agents.application import skill_pictures

    _write(tmp_path / NAME, {"SKILL.md": user_skills._skill_md(body=body + "\n"), PITS: _png()})
    found = skill_pictures.listed(skills.parse(tmp_path / NAME, strict=False))
    assert found == [{"path": PITS, "caption": caption, "width": 90, "height": 110}]


def test_an_agent_can_see_every_picture_a_shipped_skill_holds_and_its_text_captions_each():
    """Each file named as a picture in the folder of a skill Curio ships, its
    own or a package's, is one of the skill's pictures, and an image in the
    skill's text gives it its caption. ``network-fixes`` holds one."""
    from utk_curio.backend.app.agents.application import skill_pictures
    from utk_curio.backend.app.agents.evaluation import skill_evals

    captions = {}
    for folder in skill_evals.skill_folders():
        skill = skills.parse(folder)
        named = [path for path in skill.files if path.lower().endswith((".png", ".jpg", ".jpeg"))]
        found = {picture["path"]: picture["caption"] for picture in skill_pictures.listed(skill)}
        assert sorted(found) == sorted(named), f"no agent can see {sorted({*named} - {*found})} of {skill.name}"
        captions.update({(skill.name, path): caption for path, caption in found.items()})
    uncaptioned = [found for found, caption in captions.items() if caption == found[1]]
    assert not uncaptioned, f"no image in its skill's text leads to {uncaptioned}"
    assert ("network-fixes", "assets/kinds.png") in captions


@pytest.mark.parametrize("sent", ["folder", "zip"])
def test_an_import_and_an_export_keep_a_pictures_bytes(client, db, user_and_token, headers, tmp_path, sent):
    """Sent as a picked folder or as a zip, the skill is kept with its
    pictures as they came, its export holds them, and another account that
    imports the export has the same bytes."""
    user, token = user_and_token
    form = (user_skills._form(_files()) if sent == "folder"
            else user_skills._zip_form({f"{NAME}/{path}": content for path, content in _files().items()}))
    made = user_skills._post(client, token, user_skills.IMPORT, form)
    assert made.status_code == 201, made.get_data(as_text=True)
    exported = user_skills._exported(client, token, NAME, tmp_path)
    bob = _make_user(db, "bob", "bob-token")
    zipped = client.get(f"/api/agents/skills/{NAME}/export", headers=headers).get_data()
    with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
        assert archive.read(f"{NAME}/{PITS}") == _png() and archive.read(f"{NAME}/{OAK}") == _jpeg()
    taken_in = user_skills._post(client, "bob-token", user_skills.IMPORT, {
        "files": [(io.BytesIO(zipped), "skill.zip")], "paths": json.dumps(["skill.zip"])})
    assert taken_in.status_code == 201, taken_in.get_data(as_text=True)
    for folder in (user_skills._kept(user), exported, user_skills._kept(bob)):
        assert (folder / PITS).read_bytes() == _png() and (folder / OAK).read_bytes() == _jpeg(), folder
