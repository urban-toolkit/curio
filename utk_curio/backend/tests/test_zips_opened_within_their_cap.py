"""A node package's archive the backend installs, publishes or checks for
the package builder, and a skill's zip it imports, are opened through
``safe_archive.open_zip``: one whose list of members (its central directory)
takes more than ``safe_archive.MAX_ZIP_DIRECTORY_BYTES`` is refused in its
words before ``zipfile`` reads that list."""

from __future__ import annotations

import zipfile

import pytest

from utk_curio.backend.app.common import safe_archive
from utk_curio.backend.tests._support.padded_zips import padded_zip

#: The words ``safe_archive.open_zip`` refuses such a zip in.
REFUSED = "the zip archive lists its files in more than 1 MiB, more than Curio reads"


@pytest.fixture
def past_the_cap(monkeypatch) -> bytes:
    """A zip whose list of members takes a byte more than the cap, made
    before ``zipfile.ZipFile`` fails the test as it reads a list."""
    body = padded_zip({"manifest.json": "{}"}, safe_archive.MAX_ZIP_DIRECTORY_BYTES + 1)
    monkeypatch.setattr(zipfile, "ZipFile", lambda *args, **kwargs: pytest.fail("zipfile read the list of members"))
    return body


def test_a_package_install_refuses_a_zip_whose_list_of_members_is_past_the_cap(past_the_cap):
    from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
    from utk_curio.backend.app.packages.repositories.archive import InstallerError

    with pytest.raises(InstallerError) as caught:
        install_package_from_archive("guest", past_the_cap)

    assert str(caught.value) == REFUSED


def test_a_package_publish_refuses_a_zip_whose_list_of_members_is_past_the_cap(past_the_cap, tmp_path):
    from utk_curio.backend.app.packages.repositories.archive import InstallerError
    from utk_curio.backend.app.packages.repositories.catalog_dir import publish_package_archive_to_catalog_dir

    with pytest.raises(InstallerError) as caught:
        publish_package_archive_to_catalog_dir(past_the_cap, tmp_path / "catalog")

    assert str(caught.value) == REFUSED
    assert not (tmp_path / "catalog").exists()


def test_the_package_builders_check_refuses_a_zip_whose_list_of_members_is_past_the_cap(past_the_cap):
    from utk_curio.backend.app.packages.builder.packager import PackagerError, validate_archive

    with pytest.raises(PackagerError) as caught:
        validate_archive(past_the_cap)

    assert str(caught.value) == f"built archive failed install validation: {REFUSED}"


def test_a_skill_import_refuses_a_zip_whose_list_of_members_is_past_the_cap(past_the_cap):
    from utk_curio.backend.app.agents.application.errors import AgentServiceError
    from utk_curio.backend.app.agents.application.skill_lifecycle import read_upload

    with pytest.raises(AgentServiceError) as caught:
        read_upload([("skill.zip", past_the_cap)])

    assert (str(caught.value), caught.value.status) == (REFUSED, 413)
