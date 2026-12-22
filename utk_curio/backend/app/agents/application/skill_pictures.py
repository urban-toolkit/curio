"""The pictures a skill holds: what one is, what ``skill.read`` of one does, and what the skill's window lists.

One of a skill's files (``skills.Skill.files``) is a picture when its name
ends in ``.png``, ``.jpg`` or ``.jpeg``, it is no link, it takes at most
``pictures.MAX_BYTES`` bytes, and they are a PNG's or a JPEG's from its start
to its end and give at most ``pictures.MAX_SIDE`` pixels on a side
(:func:`picture_at`). The bytes say which of the two it is, whatever its name
says, and nothing is decoded. No other file is one, among them an SVG, which
can hold a script, and a file cut short, with which a model's server can fail
the request that carries it, and so the turn.

Its caption is the words of the first Markdown image or link in the skill's
body that leads to it, else its path (:func:`listed`).

An agent sees one by ``skill.read`` with its path, as ``node.output.picture``
shows one (``output_pictures.py``). What the call does is decided before it
runs (:func:`ready`, which ``view_pictures.ask`` calls), the endpoint's
picture trial among it, which the read of a text never asks. The picture goes
to the model with the call's result (``view_pictures.seen``) and counts with
the turn's other pictures (``pictures.MAX_PER_TURN``). One the conversation
holds already is not sent again. A model that takes no pictures, and a turn
whose pictures are withheld (``view_pictures.withhold``), are told that none
was sent and that the skill's text may say what it shows. The turn's events
and its chat hold nothing of it, and nothing is kept.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import unquote

from utk_curio.backend.app.agents.application import skill_runs as agents_skill_runs
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import view_pictures as agents_view_pictures
from utk_curio.backend.app.agents.domain import agent_text, pictures
from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.agents.infrastructure import chat_capabilities
from utk_curio.backend.app.agents.infrastructure.providers import Picture

log = logging.getLogger(__name__)

#: How a picture's name ends, in any case.
_SUFFIXES = (".png", ".jpg", ".jpeg")
#: A Markdown image or link, ``![words](path)`` or ``[words](path "title")``:
#: its words and where it leads, in angle brackets when the path holds a
#: space. The words hold no bracket, so of an image inside a link the image
#: is found.
_LINK = re.compile(r"""\[([^\[\]]*)\]\(\s*(<[^<>\n]*>|[^\s()<>]+)(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)""")
#: Where a turn's loop context keeps what a call does, decided before it runs.
_PLAN = "skillPicturePlan"


# ── what a skill's picture is ────────────────────────────────────────────────

@dataclass(frozen=True)
class SkillPicture:
    """A picture a skill holds: its bytes, the media type they say, and its
    size in pixels."""

    data: bytes = field(repr=False)
    media_type: str
    width: int
    height: int


class NotAPicture(ValueError):
    """A file that is none of its skill's pictures: why, in the words an agent
    that reads it gets."""


def _named_as_one(path: str) -> bool:
    return path.lower().endswith(_SUFFIXES)


def picture_at(skill: skill_format.Skill, path: str) -> SkillPicture:
    """The picture *skill* holds at *path*. Raises :class:`NotAPicture` for a
    path at which it holds none: no file of the skill's, or no picture."""
    from utk_curio.backend.app.discovery.application import media

    file = skill.folder / path
    if path in skill.files and _named_as_one(path) and not file.is_symlink():
        too_large = file.stat().st_size > pictures.MAX_BYTES
        data = b"" if too_large else file.read_bytes()
        png = pictures.png_size(data)
        size = png or media.jpeg_size(data)
        if too_large or size and max(size) > pictures.MAX_SIDE:
            raise NotAPicture(agent_text.message("skill-picture.too-large", name=skill.name, path=path,
                                                 side=f"{pictures.MAX_SIDE:,}", bytes=f"{pictures.MAX_BYTES:,}"))
        whole = pictures.png_is_whole(data) if png else media.jpeg_is_whole(data)
        if size and min(size) > 0 and whole:
            return SkillPicture(data, pictures.MEDIA_TYPE if png else pictures.JPEG_TYPE, *size)
    raise NotAPicture(agent_text.message("skill-picture.no-picture", name=skill.name, path=path))


def _captions(skill: skill_format.Skill, paths: list[str]) -> dict[str, str]:
    """Those of *skill*'s files at *paths* its body leads to by a Markdown
    image or link, in its order, each with the words of the first that does.
    A path may be written with percent escapes and after ``./``."""
    found: dict[str, str] = {}
    for words, destination in _LINK.findall(agents_skill_runs.text_of(skill)):
        written = destination.strip("<>")
        for path in (written.removeprefix("./"), unquote(written).removeprefix("./")):
            if path in paths:
                found.setdefault(path, " ".join(words.split()))
    return found


def listed(skill: skill_format.Skill) -> list[dict]:
    """*skill*'s pictures, each its ``path``, ``caption``, ``width`` and
    ``height``: those its body leads to, in its order, then the others by
    path. One that cannot be read is left out and logged."""
    named = [path for path in skill.files if _named_as_one(path)]
    captions = _captions(skill, named) if named else {}
    found = []
    for path in dict.fromkeys((*captions, *named)):
        try:
            picture = picture_at(skill, path)
        except NotAPicture:
            continue
        except OSError as exc:
            log.warning("The picture %s of the skill in %s cannot be read: %s", path, skill.folder, exc)
            continue
        found.append({"path": path, "caption": captions.get(path) or path,
                      "width": picture.width, "height": picture.height})
    return found


# ── skill.read of one ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Plan:
    """What a call answers, decided before it runs (:func:`ready`): *status*
    and *text*, and the picture that goes to the model with them, if any, the
    file at *path* of the skill *name*."""

    status: str
    text: str
    picture: Optional[SkillPicture] = None
    name: str = ""
    path: str = ""


def ready(user_key: str, loop_ctx: dict, req: dict, config) -> None:
    """Decide what the call *req* of ``skill.read`` does before it runs, kept
    on *loop_ctx* for :func:`see`, when it asks for a file named as a picture.
    Any other call is ``skill_runs.read``'s: a skill, a text, and a name or a
    path the run's skills do not hold."""
    loop_ctx.pop(_PLAN, None)
    run, params = loop_ctx.get("skills"), req.get("params")
    if run is None or not isinstance(params, dict):
        return
    path = params.get("path")
    skill = next((skill for skill in run.catalog if skill.name == params.get("name")), None)
    if skill is None or path not in skill.files or not _named_as_one(path):
        return
    try:
        plan = _plan(user_key, loop_ctx, skill, path, config)
    except Exception as exc:  # noqa: BLE001 - a call that could not be readied answers with its failure
        plan = _Plan("error", agents_tool_rounds._tool_failure(agents_skill_runs.TOOL, loop_ctx, exc))
    loop_ctx[_PLAN] = plan


def _plan(user_key: str, loop_ctx: dict, skill: skill_format.Skill, path: str, config) -> _Plan:
    """What the read of *path*, named as a picture of *skill*, answers. The
    endpoint's picture trial is asked only for a picture it would send."""
    name = skill.name
    try:
        picture = picture_at(skill, path)
    except NotAPicture as why:
        return _Plan("error", str(why))
    # Asked first: once they are withheld, the conversation holds none of the pictures the turn read.
    if loop_ctx.get(agents_view_pictures._WITHHELD):
        return _Plan("error", agents_tool_rounds.NotRun(
            agent_text.message("skill-picture.withheld", name=name, path=path)))
    if (name, path) in loop_ctx["skills"].files_read:
        return _Plan("ok", agent_text.message("skills.file-already-read", name=name, path=path))
    if not chat_capabilities.picture_capability(config, user_key).pictures:
        return _Plan("ok", agent_text.message("skill-picture.text-instead", name=name, path=path))
    if loop_ctx.get(agents_view_pictures._TAKEN, 0) >= pictures.MAX_PER_TURN:
        return _Plan("error", agents_tool_rounds.NotRun(
            agent_text.message("view-picture.turn-cap", count=pictures.MAX_PER_TURN)))
    taken = agent_text.message("skill-picture.taken", name=name, path=path, width=picture.width, height=picture.height)
    return _Plan("ok", taken, picture, name, path)


def see(loop_ctx: dict) -> Optional[tuple[str, str]]:
    """Run the call as :func:`ready` decided, or None for one it left to
    ``skill_runs.read``. Its picture is left on *loop_ctx* for the model
    (``view_pictures.seen``), counted with the turn's others, and recorded as
    read until its result is left out (``_RunConversation.shrink``)."""
    plan = loop_ctx.pop(_PLAN, None)
    if plan is None:
        return None
    if plan.picture is not None:
        loop_ctx["skills"].take_in(plan.name, plan.path)
        loop_ctx[agents_view_pictures._TAKEN] = loop_ctx.get(agents_view_pictures._TAKEN, 0) + 1
        loop_ctx[agents_view_pictures._SEEN] = (
            pictures.skill_key(plan.name, plan.path), Picture(plan.picture.data, plan.picture.media_type), plan.text,
            agent_text.message("skill-picture.not-sent", name=plan.name, path=plan.path))
    return plan.status, plan.text
