"""A photo kept as map tiles for the live tests of the exec-user stack, and one
of its tiles.

That stack asks no tile service, so the job's seed step runs this in the
stack's image before it boots, on the state folder it boots with::

    python -m utk_curio.sandbox.tests.live.plant_a_photo /w/.curio

The photo's source goes where an operator adds their own, and names a service
on a host no lookup finds. The tile goes where the server keeps those it has
downloaded, put there by the server's own code.
``test_exec_user_dashboard_media.py`` adds the photo to two accounts and has
their nodes read the tile. It runs outside the image and imports nothing from
the project, so it writes down the names it uses of these.
"""

from __future__ import annotations

import json
import os
import sys

from utk_curio.backend.tests._support.tile_sources import a_request, a_tile, photo_source

SOURCE = "source.ci.photo"
#: At the zoom nodes read the photo at.
TILE = "16/16816/24357"
HOLDS = b"a tile of the stack's own photo\n"


def plant(state: str) -> None:
    """Put the photo's source and its tile in the state folder *state*."""
    os.environ["CURIO_STATE_DIR"] = state
    from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
    from utk_curio.backend.app.discovery.domain.request_form import request_digest
    from utk_curio.backend.app.discovery.infrastructure import storage, tile_store
    from utk_curio.common.tile_grid import tile_of_id

    tile = tile_of_id(TILE)
    written = photo_source(
        a_request(tile=a_tile(zoom=tile.z)), id=SOURCE, name="The stack's own photo",
        provider={"type": "request", "baseUrl": "https://tiles.ci.invalid"},
    )
    folder = storage.instance_root() / f"{SOURCE}@1"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps(written, indent=2), encoding="utf-8")

    read = DiscoveryCatalog().get_manifest(folder.name)
    digest = request_digest(read.provider.base_url, read.resource("photo").request)
    kept = tile_store.keep(digest, tile, HOLDS, "jpg")
    print(f"planted {folder.name} and its tile {TILE}, {kept.size} bytes")


if __name__ == "__main__":
    plant(sys.argv[1])
