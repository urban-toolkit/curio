"""The storage walk: its cache, its caps, what it cannot read, and its refusal
to leak a store name.

The cache is the load-bearing part. Without it a page polling every few seconds
would re-walk the whole state tree on every request, on a public route, which
is a denial of service anybody could trigger with a browser tab.
"""

import errno
import os

import pytest

from utk_curio.backend.app.monitor import storage
from utk_curio.backend.tests._support import folder_links


class TestCache:
    def test_repeated_requests_inside_the_ttl_walk_once(self, client, monkeypatch):
        calls = []
        monkeypatch.setattr(storage, "_walk_everything",
                            lambda: calls.append(1) or _fake_walk())

        for _ in range(12):
            assert client.get("/api/monitor/storage").status_code == 200

        assert len(calls) == 1, "the walk ran more than once inside its TTL"

    def test_the_walk_reruns_once_the_ttl_expires(self, client, monkeypatch):
        calls = []
        monkeypatch.setattr(storage, "_walk_everything",
                            lambda: calls.append(1) or _fake_walk())

        clock = [1000.0]
        monkeypatch.setattr(storage.time, "monotonic", lambda: clock[0])

        client.get("/api/monitor/storage")
        clock[0] += storage.TTL_SECONDS + 1
        client.get("/api/monitor/storage")

        assert len(calls) == 2

    def test_the_response_reports_its_own_staleness(self, client, monkeypatch):
        monkeypatch.setattr(storage, "_walk_everything", _fake_walk)
        clock = [1000.0]
        monkeypatch.setattr(storage.time, "monotonic", lambda: clock[0])

        client.get("/api/monitor/storage")
        clock[0] += 31
        body = client.get("/api/monitor/storage").get_json()

        assert body["ageSeconds"] == 31
        assert body["ttlSeconds"] == storage.TTL_SECONDS


class TestPayload:
    def test_the_documented_shape(self, client):
        body = client.get("/api/monitor/storage").get_json()

        assert isinstance(body["computedAt"], str)
        assert isinstance(body["walkMs"], int)
        assert isinstance(body["truncated"], bool)
        assert set(body["disk"]) == {"totalBytes", "freeBytes"}

        stores = body["userStores"]
        for key in ("count", "totalBytes", "largestBytes", "medianBytes"):
            assert isinstance(stores[key], int), key
        assert len(stores["buckets"]) == 6
        assert stores["buckets"][-1]["leBytes"] is None

    def test_the_breakdown_is_a_fixed_four_row_vocabulary(self, client):
        rows = client.get("/api/monitor/storage").get_json()["breakdown"]
        assert [row["area"] for row in rows] == list(storage.AREAS)

    def test_no_store_name_or_size_vector_reaches_the_payload(self, client,
                                                              state_root):
        """Stores are a histogram, never a list and never a name.

        A sorted size vector would be a per-user row with the label removed:
        anyone holding another ordering of the same users could line them up.
        """
        for name in ("zqxprobe", "alice"):
            store = state_root / "users" / name
            store.mkdir(parents=True)
            (store / "data.bin").write_bytes(b"x" * 2048)
        storage.reset()

        raw = client.get("/api/monitor/storage").get_data(as_text=True)
        assert "zqxprobe" not in raw
        assert "alice" not in raw
        assert "sizesBytes" not in raw

        stores = client.get("/api/monitor/storage").get_json()["userStores"]
        assert stores["count"] == 2


class TestResilience:
    def test_a_missing_area_is_zero_rather_than_an_error(self, client, state_root, monkeypatch):
        # No exec-overlays directory exists unless isolation ran. That is the
        # ordinary case on a laptop, not a failure. It is beside the shared
        # data folder, here a fresh one.
        monkeypatch.setenv("CURIO_SHARED_DATA", str(state_root / "data"))
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()
        assert body["userStores"]["count"] == 0
        overlays = [r for r in body["breakdown"] if r["area"] == "exec-overlays"][0]
        assert overlays["bytes"] == 0

    def test_an_unreadable_directory_does_not_fail_the_response(self, client,
                                                                state_root):
        locked = state_root / "users" / "locked"
        locked.mkdir(parents=True)
        (locked / "file.bin").write_bytes(b"x" * 10)
        os.chmod(locked, 0o000)
        storage.reset()

        try:
            assert client.get("/api/monitor/storage").status_code == 200
        finally:
            os.chmod(locked, 0o755)

    def test_the_entry_cap_truncates_rather_than_hanging(self, client, state_root,
                                                         monkeypatch):
        store = state_root / "users" / "big"
        store.mkdir(parents=True)
        for i in range(10):
            (store / f"f{i}.bin").write_bytes(b"x")
        monkeypatch.setattr(storage, "MAX_ENTRIES", 2)
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()
        assert body["truncated"] is True

    @pytest.mark.parametrize("where", ["a-stores-open", "a-folders-listing", "a-files-details"])
    def test_a_folder_or_a_file_the_walk_cannot_read_marks_the_measurement_truncated(
        self, client, state_root, monkeypatch, where,
    ):
        """Two stores read whole are measured whole, and the measurement is
        not truncated. Measured while one store's folder cannot be opened, a
        folder in it cannot be listed, or the details of its file cannot be
        read, each refused, the response still answers, with the other store
        counted and nothing of the one it could not read, and says its
        measurement is truncated, as it does past the walk's cap of entries."""
        for name, folder, size in (("alice", "datasets", 2048), ("zqxunread", "zqxfolder", 1024)):
            inside = state_root / "users" / name / folder
            inside.mkdir(parents=True)
            (inside / f"{name}.bin").write_bytes(b"x" * size)
        storage.reset()
        whole = client.get("/api/monitor/storage").get_json()
        assert (whole["truncated"], whole["userStores"]["totalBytes"]) == (False, 2048 + 1024), whole
        if where == "a-stores-open":
            met = folder_links.cannot_open(monkeypatch, "zqxunread", errno.EACCES)
        elif where == "a-folders-listing":
            met = folder_links.cannot_list(monkeypatch, "zqxfolder", errno.EACCES)
        else:
            met = folder_links.unreadable(monkeypatch, "zqxunread.bin")
        storage.reset()

        response = client.get("/api/monitor/storage")

        body = response.get_json()
        assert met, "the walk met no folder or file it could not read"
        assert response.status_code == 200
        assert (body["userStores"]["count"], body["userStores"]["totalBytes"]) == (2, 2048), body["userStores"]
        assert body["truncated"] is True, "a measurement that left out what it could not read was not marked truncated"

    def test_a_store_deeper_than_the_walk_goes_leaves_the_others_counted(self, client, state_root):
        """A store whose file lies deeper than a walk goes
        (``exec_folders.DEPTH``) is counted as far as the walk goes, and
        spends none of the budget the stores share: the walk is not cut
        short, and every other store counts whole."""
        from utk_curio.sandbox.isolation import exec_folders

        deepest = (state_root / "users" / "deep").joinpath(*["d"] * (exec_folders.DEPTH + 2))
        deepest.mkdir(parents=True)
        (deepest / "far.bin").write_bytes(b"x" * 10)
        for name in ("alice", "bob", "zed"):
            store = state_root / "users" / name
            store.mkdir(parents=True)
            (store / "data.bin").write_bytes(b"x" * 2048)
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()
        assert body["truncated"] is False
        assert body["userStores"]["count"] == 4
        assert body["userStores"]["totalBytes"] >= 3 * 2048


class TestLinkedFiles:
    """A saved output is the store's file linked into its owner's Data
    Catalog: one file with two names, whose bytes are on disk once."""

    def test_a_file_named_in_two_areas_counts_once_under_users(self, client, state_root,
                                                              monkeypatch):
        data = state_root / "data"
        monkeypatch.setenv("CURIO_SHARED_DATA", str(data))
        saved = state_root / "users" / "alice" / "datasets" / "computed.df.node@1" / "data" / "out.parquet"
        saved.parent.mkdir(parents=True)
        saved.write_bytes(b"x" * 4096)
        (data / "artifacts").mkdir(parents=True)
        os.link(saved, data / "artifacts" / "out.parquet")
        (data / "artifacts" / "unsaved.parquet").write_bytes(b"y" * 100)
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()
        rows = {row["area"]: row for row in body["breakdown"]}
        assert (rows["users"]["bytes"], rows["users"]["files"]) == (4096, 1)
        assert (rows["data"]["bytes"], rows["data"]["files"]) == (100, 1)
        assert body["userStores"]["totalBytes"] == 4096

    def test_two_names_in_one_store_count_once(self, client, state_root):
        store = state_root / "users" / "alice" / "datasets"
        store.mkdir(parents=True)
        (store / "a.parquet").write_bytes(b"x" * 4096)
        os.link(store / "a.parquet", store / "b.parquet")
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()
        rows = {row["area"]: row for row in body["breakdown"]}
        assert (rows["users"]["bytes"], rows["users"]["files"]) == (4096, 1)
        assert body["userStores"]["totalBytes"] == 4096


class TestWhereTheAreasAre:
    """Each area is measured where the rest of Curio reads it: the shared
    data folder named from the launch folder, ``exec-scratch`` and the
    accounts' node libraries (``exec-overlays``) beside it."""

    def test_a_relative_shared_data_folder_is_read_from_the_launch_folder(
        self, client, state_root, tmp_path, monkeypatch,
    ):
        """A relative ``CURIO_SHARED_DATA`` names a folder of the launch
        folder (``CURIO_LAUNCH_CWD``), whatever the backend's working folder:
        the tab measures that folder and the ``exec-scratch`` beside it, and
        nothing of the working folder's folders of the same names."""
        launch = tmp_path / "launch"
        (launch / "shared" / "data" / "artifacts").mkdir(parents=True)
        (launch / "shared" / "data" / "artifacts" / "a.parquet").write_bytes(b"x" * 300)
        (launch / "shared" / "exec-scratch" / "users" / "7").mkdir(parents=True)
        (launch / "shared" / "exec-scratch" / "users" / "7" / "f.bin").write_bytes(b"y" * 70)
        working = tmp_path / "working"
        (working / "shared" / "data").mkdir(parents=True)
        (working / "shared" / "data" / "w.bin").write_bytes(b"z" * 5)
        (working / "shared" / "exec-scratch").mkdir()
        (working / "shared" / "exec-scratch" / "w.bin").write_bytes(b"z" * 5)
        monkeypatch.setenv("CURIO_LAUNCH_CWD", str(launch))
        monkeypatch.setenv("CURIO_SHARED_DATA", os.path.join("shared", "data"))
        monkeypatch.chdir(working)
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()

        rows = {row["area"]: row for row in body["breakdown"]}
        assert (rows["data"]["bytes"], rows["data"]["files"]) == (300, 1), rows["data"]
        assert (rows["exec-scratch"]["bytes"], rows["exec-scratch"]["files"]) == (70, 1), rows["exec-scratch"]

    def test_the_node_libraries_beside_a_shared_data_folder_outside_the_curio_folder_are_measured(
        self, client, state_root, tmp_path, monkeypatch,
    ):
        """The accounts' node libraries (``exec-overlays``) are beside the
        shared data folder, wherever it is: with the shared data folder
        outside the Curio folder, the tab measures the libraries beside it,
        and nothing of a folder of that name in the Curio folder."""
        data = tmp_path / "elsewhere" / "data"
        data.mkdir(parents=True)
        library = tmp_path / "elsewhere" / "exec-overlays" / "users" / "7" / "lib"
        library.mkdir(parents=True)
        (library / "module.py").write_bytes(b"x" * 120)
        (state_root / "exec-overlays").mkdir()
        (state_root / "exec-overlays" / "other.bin").write_bytes(b"y" * 9)
        monkeypatch.setenv("CURIO_SHARED_DATA", str(data))
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()

        rows = {row["area"]: row for row in body["breakdown"]}
        assert (rows["exec-overlays"]["bytes"], rows["exec-overlays"]["files"]) == (120, 1), rows["exec-overlays"]


class TestFoldersReplacedByLinks:
    """What node code writes can change while the walk reads it."""

    def test_the_storage_tab_walks_no_link_into_another_folder(self, client, state_root, tmp_path, monkeypatch):
        """A folder replaced by a link right after the folder that holds it is
        listed is not walked: the files of the folder the link leads to count
        nothing."""
        data = tmp_path / "shared" / "data"
        data.mkdir(parents=True)
        monkeypatch.setenv("CURIO_SHARED_DATA", str(data))
        runs = tmp_path / "shared" / "exec-scratch" / "users" / "7" / "media" / "kept"
        run = runs / ("k" + "0" * 31 + "2")
        run.mkdir(parents=True)
        (run / "frame.png").write_bytes(b"x" * 10)
        other = tmp_path / "other"
        other.mkdir()
        (other / "big.bin").write_bytes(b"y" * 4096)
        _replace_after_listing(monkeypatch, runs, run, other)
        storage.reset()

        body = client.get("/api/monitor/storage").get_json()

        rows = {row["area"]: row for row in body["breakdown"]}
        assert (rows["exec-scratch"]["bytes"], rows["exec-scratch"]["files"]) == (0, 0), (
            "the walk counted the files of a folder a link leads to"
        )


class _Listed:
    """What ``os.scandir`` listed of a folder, read in full before the
    folder changed."""

    def __init__(self, entries):
        self._entries = entries

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def __iter__(self):
        return iter(self._entries)

    def close(self):
        return None


def _replace_after_listing(monkeypatch, parent, folder, to):
    """Each ``os.scandir`` of the folder *parent*, by path or by descriptor,
    read in full, and then, once, its folder *folder* replaced by a link to
    the folder *to*."""
    real_scandir, real_stat, real_fstat = os.scandir, os.stat, os.fstat
    held = real_stat(parent)
    done = []

    def scandir(path="."):
        listing = real_scandir(path)
        try:
            status = real_fstat(path) if isinstance(path, int) else real_stat(path)
        except (OSError, TypeError, ValueError):
            return listing
        if done or (status.st_dev, status.st_ino) != (held.st_dev, held.st_ino):
            return listing
        with listing:
            entries = list(listing)
        os.rename(folder, folder.with_name("moved"))
        os.symlink(to, folder, target_is_directory=True)
        done.append(folder)
        return _Listed(entries)

    monkeypatch.setattr(os, "scandir", scandir)


def _fake_walk():
    return {
        "computedAt": "2026-09-22T00:00:00Z",
        "walkMs": 1,
        "truncated": False,
        "userStores": storage._summarise_stores([]),
        "breakdown": [{"area": a, "bytes": 0, "files": 0} for a in storage.AREAS],
        "disk": {"totalBytes": 1, "freeBytes": 1},
    }
