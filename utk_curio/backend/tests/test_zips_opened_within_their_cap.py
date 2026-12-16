"""A node package's archive the backend installs, publishes or checks for
the package builder, and a skill's zip it imports, are opened through
``safe_archive.open_zip``: one whose list of members (its central directory)
takes more than ``safe_archive.MAX_ZIP_DIRECTORY_BYTES`` is refused in its
words before ``zipfile`` reads that list. That cap, 1 MiB, holds the records
of the 1,000 files a data archive holds at most when each takes 1,048 bytes,
and not when each takes a byte more."""

from __future__ import annotations

import io
import struct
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


def _files_whose_records_take(size: int) -> bytes:
    """A zip of 1,000 empty files whose records in its list of members take
    *size* bytes each: 46 of their own, an extended timestamp of 9 bytes in
    extra fields, and the rest of name."""
    stamp = b"UT\x05\x00\x01" + struct.pack("<I", 0)
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w") as archive:
        for index in range(1_000):
            info = zipfile.ZipInfo(f"{index:04d}".ljust(size - 46 - len(stamp), "n"))
            info.extra = stamp
            archive.writestr(info, b"")
    return sink.getvalue()


def test_the_cap_holds_the_records_of_1000_files_of_1048_bytes_each():
    """The 1,000 files a data archive holds at most, each record with its
    own 46 bytes and 1,002 of name and extra fields: their list takes
    1,048,000 bytes and is opened. A byte more a record is past the cap."""
    from utk_curio.backend.app.discovery.application import archives

    at, past = _files_whose_records_take(1_048), _files_whose_records_take(1_049)

    with safe_archive.open_zip(io.BytesIO(at)) as opened:
        listed = opened.infolist()
    with pytest.raises(safe_archive.ArchiveRefused) as caught:
        safe_archive.open_zip(io.BytesIO(past))

    assert archives.MAX_ARCHIVE_MEMBERS == len(listed) == 1_000
    assert {46 + len(info.filename) + len(info.extra) + len(info.comment) for info in listed} == {1_048}
    assert str(caught.value) == REFUSED
