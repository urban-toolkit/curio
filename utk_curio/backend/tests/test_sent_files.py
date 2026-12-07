"""A response of a file written for it alone, in a folder of its own
(``utk_curio/common/sent_files.py``), which the sandbox's reads and the
backend's zip downloads send: the folder goes as soon as the response holds
its file open (their own tests, ``test_confined_reads.py``,
``test_bundle_zip.py`` and ``test_packages/test_routes.py``), and where an
open file cannot be removed, once the response ends."""
from __future__ import annotations

import shutil


def test_where_an_open_file_cannot_be_removed_the_folder_goes_when_its_response_ends(tmp_path):
    """Where the folder cannot be removed while the response holds its file
    open, it goes when the response ends, once the file is closed: a
    response of ``send_file``, whose body Werkzeug passes through to the
    server as it is, among them. The response sends the whole file."""
    from flask import Flask, send_file

    from utk_curio.common.sent_files import folder_removed_once_open

    folder = tmp_path / "download"
    folder.mkdir()
    content = bytes(range(256)) * 4096
    (folder / "export.zip").write_bytes(content)
    files, tries = [], []

    def remove():
        # Refused while the file is open, as where an open file cannot be removed.
        tries.append(all(file.closed for file in files))
        if tries[-1]:
            shutil.rmtree(folder)

    def download():
        response = send_file(folder / "export.zip", mimetype="application/zip")
        files.append(response.response.file)
        return folder_removed_once_open(response, remove)

    app = Flask(__name__)
    app.add_url_rule("/download", view_func=download)

    with app.test_client().get("/download", buffered=False) as response:
        assert tries == [False], tries
        assert folder.exists()
        assert response.get_data() == content
    # Closed as a server closes a response it has sent whole.
    assert tries == [False, True], tries
    assert not folder.exists()
