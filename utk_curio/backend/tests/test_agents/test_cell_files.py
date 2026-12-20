"""Which file a cell of a node's output names, for an agent that sees it.

Only a link of the media route names a file (``collections.media_ref``),
looked up for the person who asked for the turn, with their own storage key,
through the turn's dataflow. A cell that holds anything else names none: the
refusal says what it holds, never the cell itself, and nothing is looked up
or fetched. With no asker known, a cell names no file.

Where the asker's canvas finds a file, and where it finds none, the tests
beside the canvases say: an editor's (``test_datasets/test_editor_datasets.py``),
a hosted guest's (``test_projects/test_guest_own_imports.py``), and a
collection's file that is not cached (``test_discovery/test_storage_buckets.py``).

Names main lacks are imported inside the tests, so the module imports there
and each test fails on its own.
"""
from __future__ import annotations

import base64
import io
from types import SimpleNamespace

import pytest

#: A collection, one of its files, and the folders of two runs.
COLLECTION = "imported.xtrees"
FILE_ID = "0123456789abcdef"
RUN = "k" + "0" * 32
OTHER_RUN = "k" + "1" * 32
#: A row's link to the file, and to a picture a run derived from it.
LINK = f"/api/datasets/{COLLECTION}/media/{FILE_ID}?variant=thumb"
PICTURE = f"{FILE_ID}@1000.png"
DERIVED = f"/api/datasets/{COLLECTION}/media/{PICTURE}?variant=thumb&kept={RUN}"


def _png_as_base64() -> str:
    from utk_curio.backend.app.agents.domain import pictures

    return base64.b64encode(pictures.drawn_number("47")).decode("ascii")


def _jpeg_as_base64() -> str:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (16, 16), (200, 30, 30)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode("ascii")


#: Each cell that names no file, by what it holds: the cell, the message its
#: refusal says, and that message's values.
HOLDS = {
    "nothing": (lambda: None, "cell-file.empty", {}),
    "blank-text": (lambda: "   ", "cell-file.empty", {}),
    "a-list": (lambda: [LINK, DERIVED], "cell-file.a-list", {"count": 2}),
    "a-number": (lambda: 42, "cell-file.not-text", {}),
    "true": (lambda: True, "cell-file.not-text", {}),
    "a-dictionary": (lambda: {"url": LINK}, "cell-file.not-text", {}),
    "a-path-from-the-root": (lambda: "/srv/curio/media/frames/0001.png", "cell-file.server-path", {}),
    "a-path-in-a-home-folder": (lambda: "~/frames/0001.png", "cell-file.server-path", {}),
    "a-path-below-the-folder-in-hand": (lambda: "frames/0001.png", "cell-file.server-path", {}),
    "a-file-url": (lambda: "file:///srv/frames/0001.png", "cell-file.server-path", {}),
    "a-windows-path": (lambda: "C:\\frames\\0001.png", "cell-file.server-path", {}),
    "a-data-url": (lambda: f"data:image/png;base64,{_png_as_base64()}", "cell-file.data-url", {}),
    "a-png-as-base64": (_png_as_base64, "cell-file.base64", {}),
    "a-jpeg-as-base64": (_jpeg_as_base64, "cell-file.base64", {}),
    "a-signed-link": (lambda: f"/api/media/{'a1' * 40}?variant=thumb", "cell-file.signed-link", {}),
    "a-sources-thumbnail": (
        lambda: "/api/discovery/sources/source.example.bucket@1/thumbnails/0/tiles", "cell-file.other-api", {},
    ),
    "a-web-address": (lambda: "https://example.com/frames/0001.png", "cell-file.web-address", {}),
    "an-address-with-no-scheme": (lambda: "//example.com/frames/0001.png", "cell-file.web-address", {}),
    "a-media-link-to-no-file": (
        lambda: f"/api/datasets/{COLLECTION}/media/frame-one?variant=thumb", "cell-file.not-a-file", {},
    ),
    "a-media-link-with-a-fragment": (lambda: f"{LINK}#top", "cell-file.not-a-file", {}),
    "a-media-link-of-two-runs": (lambda: f"{DERIVED}&kept={OTHER_RUN}", "cell-file.two-folders", {}),
    "a-media-link-of-a-blank-run-then-one": (
        lambda: f"/api/datasets/{COLLECTION}/media/{PICTURE}?kept=&kept={RUN}", "cell-file.two-folders", {},
    ),
    "words": (lambda: "a red car parked by the curb", "cell-file.other-text", {}),
}


@pytest.fixture()
def looked_up(monkeypatch) -> list:
    """Each look-up of a collection's file (``media.locate``), which a cell
    that names no file never makes."""
    from utk_curio.backend.app.discovery.application import media

    made: list = []

    def locate(*args, **kwargs):
        made.append((args, kwargs))
        raise AssertionError("a cell that names no file was looked up")

    monkeypatch.setattr(media, "locate", locate)
    return made


@pytest.mark.parametrize("held", list(HOLDS))
def test_a_cell_that_holds_no_media_link_names_no_file_and_says_what_it_holds(
    app, user_and_token, looked_up, held,
):
    from utk_curio.backend.app.agents.application import cell_files
    from utk_curio.backend.app.agents.domain import agent_text

    make, message_id, values = HOLDS[held]
    cell = make()
    asker, _token = user_and_token

    refused = cell_files.file_of_cell(asker, "the-turns-dataflow", cell)

    assert refused == cell_files.CellRefused(agent_text.message(message_id, **values), cell_files.NOT_A_FILE)
    assert looked_up == []
    if isinstance(cell, str) and len(cell.strip()) > 12:
        assert cell.strip() not in refused.text, refused.text


def test_with_no_asker_known_a_media_link_names_no_file(app, looked_up):
    from utk_curio.backend.app.agents.application import cell_files
    from utk_curio.backend.app.agents.domain import agent_text

    refused = cell_files.file_of_cell(None, "the-turns-dataflow", LINK)

    assert refused == cell_files.CellRefused(agent_text.message("cell-file.no-asker"), cell_files.NO_ASKER)
    assert looked_up == []


def test_a_media_link_is_looked_up_for_the_asker_through_the_turns_dataflow_whatever_it_names(
    app, user_and_token, monkeypatch,
):
    """The reader is built for the asker, with the asker's own storage key,
    and reads through the turn's dataflow, never a ``dataflowId`` the link
    names; the link's run folder names the folder the file is looked for in,
    and its kind is what the look-up found, the collection's index's."""
    from utk_curio.backend.app.agents.application import cell_files
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.projects.services import _user_dir_key

    asked = []

    def locate(service, dataset_id, file_id, *, kept=None, to_draw=False):
        asked.append((service.user_key, service.user, service.dataflow_id, dataset_id, file_id, kept, to_draw))
        return SimpleNamespace(held=("a-store", ("kept", kept)), local=None, row=SimpleNamespace(kind="image"))

    monkeypatch.setattr(media, "locate", locate)
    asker, _token = user_and_token

    found = cell_files.file_of_cell(asker, "the-turns-dataflow", f"{DERIVED}&dataflowId=another-dataflow")

    assert asked == [(_user_dir_key(asker), asker, "the-turns-dataflow", COLLECTION, PICTURE, RUN, True)]
    assert isinstance(found, cell_files.CellFile) and found.kind == "image", found
