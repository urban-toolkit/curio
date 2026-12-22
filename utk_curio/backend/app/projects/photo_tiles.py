"""Photos that come as map tiles: the address a map asks a tile service at.

A node's table may name a photo of map tiles
(``datasets/domain/manifest.py``'s ``is_photo_of_tiles``): a dataset of a
source whose service gives the photo's tiles to whoever asks. Curio makes no
tile of it for a map. The page gets the service's own address, with the
placeholders Autark fills for each tile, and its browser asks the service
itself. The address is public and the same for everyone, so it is signed for
nobody and never ends. Nothing is asked of the service here, and no tile is
kept or counted.

All a map gets is read from the source's manifest as it is when the page asks
(:func:`answer`): the dataset says only which photo of which source it is, and
neither its table nor a node's code says anything of its tiles. Whoever reads
a table that names a photo gets its address, someone who opens another's
shared dataflow among them (:func:`listed_photos`). ``map_tiles.py`` asks here
once it knows who reads what.

``tests/test_projects/test_map_tiles_photos.py`` holds who gets an address and
what it says.
"""
from __future__ import annotations

from typing import Optional

from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
from utk_curio.backend.app.discovery import providers
from utk_curio.backend.app.discovery.infrastructure.transport import build_transport


class OneAtATime(ValueError):
    """A table names a photo that comes as map tiles and something else to
    draw. Says so in words the page reads after "input_0 cannot be drawn: "."""

    def __init__(self, whose: str):
        super().__init__(
            f"its rows are of {whose}, and a map draws one of them at a time; "
            "keep the rows of one in a node before the map"
        )


def photo_of(collection):
    """The photo of map tiles that *collection*, an
    ``exec_collections.FoundCollection``, is, as its source's manifest
    describes it now: the ``ResourceSpec`` that holds its ``request``. None
    for any other collection, and for a photo its source has no more
    (:func:`is_gone`)."""
    block = collection.item.get("collection")
    photo = collection.manifest.resource(block.get("resource")) if is_photo_of_tiles(block) else None
    return photo if photo is not None and photo.request is not None else None


def is_gone(collection) -> bool:
    """Whether *collection* is a photo of map tiles that its source has no
    more."""
    return is_photo_of_tiles(collection.item.get("collection")) and photo_of(collection) is None


def listed_photos(owner, ids: list) -> Optional[dict]:
    """The datasets *ids* as the owner of a dataflow reads them, by id, when
    each is a photo of map tiles the dataflow lists; None when one is anything
    else. *owner* is the ``map_tiles.Reader`` of the account the dataflow it
    reads through belongs to.

    Such a photo has no file to open and its service's address is public, so
    whoever reads a table that names it may have it. But the owner reads every
    dataset of their account, and a table someone else made may name any of
    them. So each must be among the datasets the dataflow lists as it is now,
    put there by its owner (``installed.listed_by_the_owner``): one that only
    an editor's tab wrote there is not."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

    owner_key = owner.key
    spec = dataflow_docs.read(owner_key, owner.through)
    if not set(ids) <= listed_by_the_owner(owner_key, owner.through, spec=spec):
        return None
    photos = {dataset_id: each for dataset_id, each in owner.found(ids).items() if photo_of(each) is not None}
    return photos if set(photos) == set(ids) else None


def answer(ids: list, found: dict, *, credit: Optional[str]) -> Optional[dict]:
    """What a page gets for a table that names the collections *ids*, those of
    them its reader reads being *found*, by id: for a photo of map tiles, its
    service's address (``fromService``) with the photo's bounds in degrees,
    its zooms, the size of its tiles and *credit*, whose imagery it is. None
    when the table names no such photo. Raises :class:`OneAtATime` for a photo
    named beside anything else, even what its reader does not read."""
    photos = [found[dataset_id] for dataset_id in ids if dataset_id in found and photo_of(found[dataset_id])]
    if not photos:
        return None
    if len(photos) < len(ids):
        raise OneAtATime("a photo that comes as map tiles and of other images")
    if len(photos) > 1:
        raise OneAtATime(f"{len(photos)} photos that come as map tiles")
    manifest, photo = photos[0].manifest, photo_of(photos[0])
    tile = photo.request.tile
    return {
        "urlTemplate": providers.build_service(manifest, build_transport()).map_address(photo),
        "bounds": list(tile.bounds),
        "minZoom": tile.min_zoom,
        "maxZoom": tile.max_zoom,
        "tileSize": tile.size,
        "attribution": credit,
        "fromService": True,
    }
