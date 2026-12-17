"""A dataset's manifest.json nested deeper than Curio writes it is refused in words.

Curio writes a dataset's manifest.json indented (``manifest.manifest_json``),
which Python does about 1,000 levels deep, though its parser reads JSON about
10,000 levels deep. A manifest that would nest deeper is refused in words
(``ManifestError``): an add from the Discovery Catalog, whose collection and
source blocks go into the manifest as the add passes them
(``install_imported_path``), is refused, 400, and leaves the account's store as
it was.
"""

from __future__ import annotations

import pytest

#: How deep the add's value nests: well past what Python writes indented, well
#: within what its parser reads.
DEEP = 5_000


def test_an_add_whose_collection_block_nests_too_deep_to_write_is_refused_and_leaves_the_store_as_it_was(
    app, user_and_token, tmp_path,
):
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.install.installer import InstallerError, install_imported_path
    from utk_curio.backend.app.projects.services import _user_dir_key

    deep: list = []
    for _ in range(DEEP - 1):
        deep = [deep]
    index = tmp_path / "index.parquet"
    index.write_bytes(b"PAR1")
    user, _bearer = user_and_token
    with app.app_context():
        user_key = _user_dir_key(user)
        store = user_datasets_dir(user_key)
        before = sorted(path.name for path in store.iterdir()) if store.is_dir() else []

        with pytest.raises(InstallerError) as refused:
            install_imported_path(
                user_key, index, "index.parquet", "collection", title="Photos",
                discovery_source={"sourceId": "photos-source", "resourceId": "photos"},
                collection={"kind": "images", "sourceId": "photos-source", "deep": deep},
            )

        after = sorted(path.name for path in store.iterdir()) if store.is_dir() else []
    assert (str(refused.value), refused.value.status) == (
        "Failed to create imported dataset manifest: manifest.json would be nested too deep to write", 400,
    )
    assert after == before
