"""The store keeps every run's output seven days, then sweeps it.

``parsers.forget_made_before``, behind ``/artifacts/sweep``, deletes what the
store made before a time that no kept run holds: an artifact with its row, a
part of a tuple, list or dict output by its whole output's age, and only what
is under ``artifacts/``. A file a remaining row names stays, and a file the
Data Catalog linked keeps its other name. It also removes the files at the
top of the shared data directory that nothing reads there, a table
``parsers.save_dataset_parquet`` writes among them, once they are old too,
and a folder DuckDB spilled in beside a table it wrote into the store or at
the top of the shared data directory, which a process stopped as DuckDB
wrote leaves, while no other thread holds the store's connection, as a
table's write does while DuckDB may spill.

Artifacts are written through the real ``save_to_duckdb``, with the time in
their ids set by hand. A file's age is the later of its own time and the
change of its entry, and a test can set only the first, so these tests sweep
at a time an hour ahead: every file is older than that unless its own time is
set past it. The route's test sweeps a week back, as the backend does.
"""

import contextlib
import itertools
import json
import os
import secrets
import shutil
import threading
import time
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from utk_curio.common.kept_sessions import new_session_id
from utk_curio.sandbox.app import app
from utk_curio.sandbox.util import codec, parsers
from utk_curio.sandbox.util.db import get_connection, init_db, release_connection

DAY_MS = 24 * 3600 * 1000
NOW_MS = int(time.time() * 1000)
#: The time the tests sweep at, a day before it, and a day after it.
CUTOFF = NOW_MS + 3600 * 1000
OLD = CUTOFF - DAY_MS
NEW = CUTOFF + DAY_MS
#: A file DuckDB 1.5.3 spills in, as its folder holds one.
SPILL_FILE = "duckdb_temp_storage_DEFAULT-0.tmp"


@contextlib.contextmanager
def made_at(*times):
    """Artifacts minted in this block are dated *times*, in turn; the last
    one for the rest."""
    stamps = itertools.chain(times, itertools.repeat(times[-1]))
    with unittest.mock.patch.object(parsers, "_make_id", lambda: f"{next(stamps):013d}_{secrets.token_hex(4)}"):
        yield


def used_at(path: Path, ms: int) -> Path:
    os.utime(path, (ms / 1000, ms / 1000))
    return path


class TheStoreSweepTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
        })
        env.start()
        self.addCleanup(env.stop)
        self.data = Path(self._tmp.name) / ".curio" / "data"
        self.artifacts = self.data / "artifacts"
        self.artifacts.mkdir(parents=True, exist_ok=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()
        self.frame = pd.DataFrame({"n": [1, 2, 3]})

    def store(self, value, *times, session_id=None):
        with made_at(*times):
            return parsers.save_to_duckdb(value, node_id="n", session_id=session_id)

    def raster_row(self, made, path: Path, session_id=None) -> str:
        """A raster artifact naming *path*, as ``save_to_duckdb`` stores one."""
        art_id = f"{made:013d}_{secrets.token_hex(4)}"
        get_connection().execute(
            "INSERT INTO artifacts (id, node_id, kind, session_id, value_str) VALUES (?, 'n', 'raster', ?, ?)",
            [art_id, session_id, str(path)],
        )
        return art_id

    def ids(self):
        return {row[0] for row in get_connection().execute("SELECT id FROM artifacts").fetchall()}

    def stored(self, art_id):
        return self.artifacts / f"{art_id}.parquet"

    def parts(self, parent):
        row = get_connection().execute("SELECT value_json FROM artifacts WHERE id = ?", [parent]).fetchone()
        return list(json.loads(row[0]))

    def spill_folder_left(self, art_id) -> Path:
        """The folder DuckDB spilled in beside *art_id*'s table, with a file it
        spilled there, as a process stopped while DuckDB wrote that table
        leaves it (``codec.spill_folder_beside``)."""
        folder = Path(codec.spill_folder_beside(self.stored(art_id)))
        folder.mkdir()
        (folder / SPILL_FILE).write_bytes(b"spilled")
        return folder

    def spill_folder_at_the_top_left(self, name) -> Path:
        """The folder DuckDB spilled in beside *name*, a table saved at the
        top of the shared data directory (``parsers.save_dataset_parquet``),
        with a file it spilled there, as a process stopped while DuckDB wrote
        that table leaves it. *name* may be a table a save wrote here, whose
        DuckDB made no folder or removed it as it closed."""
        folder = Path(codec.spill_folder_beside(self.data / name))
        folder.mkdir(exist_ok=True)
        (folder / SPILL_FILE).write_bytes(b"spilled")
        return folder

    def test_an_output_made_before_the_time_goes_with_its_file(self):
        old = self.store(self.frame, OLD)
        new = self.store(self.frame, NEW)

        self.assertEqual(parsers.forget_made_before(CUTOFF), 1)

        self.assertEqual(self.ids(), {new})
        self.assertFalse(self.stored(old).exists())
        self.assertTrue(self.stored(new).is_file())

    def test_a_kept_runs_output_is_left_to_its_entry(self):
        kept = self.store(self.frame, OLD, session_id=new_session_id())

        self.assertEqual(parsers.forget_made_before(CUTOFF), 0)

        self.assertEqual(self.ids(), {kept})
        self.assertTrue(self.stored(kept).is_file())

    def test_a_kept_runs_output_goes_a_day_after_any_entry_would_have(self):
        """A kept row a day older still, whose session the sweep is not told
        to keep, is one whose entry was never written, or whose forget
        failed."""
        orphaned = self.store(self.frame, OLD - DAY_MS, session_id=new_session_id())
        kept = self.store(self.frame, OLD, session_id=new_session_id())

        self.assertEqual(parsers.forget_made_before(CUTOFF), 1)

        self.assertEqual(self.ids(), {kept})
        self.assertFalse(self.stored(orphaned).exists())

    def test_a_kept_runs_output_that_lasts_stays_whole_whatever_its_age(self):
        """The route is told the sessions of each node's last result, which
        outlive the cutoff; another kept run's tuple as old goes."""
        week_ago, session = NOW_MS - 7 * DAY_MS, new_session_id()
        pair = (self.frame, self.frame)
        lasting = self.store(pair, week_ago - 30 * DAY_MS, session_id=session)
        self.store(pair, week_ago - 30 * DAY_MS, session_id=new_session_id())
        parts = self.parts(lasting)

        for refused in ("all", ["a-sign-in"], [session, None]):
            response = self.client.post("/artifacts/sweep", json={"madeBefore": week_ago, "keep": refused})
            self.assertEqual(response.status_code, 400, refused)
        response = self.client.post("/artifacts/sweep", json={"madeBefore": week_ago, "keep": [session]})

        self.assertEqual(response.get_json(), {"forgotten": 3, "mapTiles": 0})
        self.assertEqual(self.ids(), {lasting, *parts})
        self.assertTrue(all(self.stored(part).is_file() for part in parts))

    def test_a_tuple_goes_whole_by_its_own_age(self):
        """Its id is minted before its parts'."""
        recent = self.store((self.frame, self.frame), NEW, OLD)
        old = self.store((self.frame, self.frame), OLD, NEW)
        recent_parts, old_parts = self.parts(recent), self.parts(old)

        self.assertEqual(parsers.forget_made_before(CUTOFF), 3)

        self.assertEqual(self.ids(), {recent, *recent_parts})
        self.assertTrue(all(self.stored(part).is_file() for part in recent_parts))
        self.assertFalse(any(self.stored(part).exists() for part in old_parts))

    def test_a_saved_outputs_linked_file_keeps_its_table(self):
        old = self.store(self.frame, OLD)
        saved = Path(self._tmp.name) / "catalog.parquet"
        os.link(self.stored(old), saved)

        parsers.forget_made_before(CUTOFF)

        self.assertFalse(self.stored(old).exists())
        pd.testing.assert_frame_equal(pd.read_parquet(saved), self.frame)

    def test_only_a_rasters_file_under_artifacts_goes(self):
        inside = self.artifacts / "made-by-a-node.tif"
        outside = Path(self._tmp.name) / "docs-raster.tif"
        for path in (inside, outside):
            path.write_bytes(b"II*\x00")
        self.raster_row(OLD, inside)
        self.raster_row(OLD, outside)

        self.assertEqual(parsers.forget_made_before(CUTOFF), 2)

        self.assertFalse(inside.exists())
        self.assertTrue(outside.is_file())

    def test_a_raster_a_newer_row_returned_too_stays(self):
        """An in-process run writes a raster it rebuilds once, by its content,
        and every row that returns it names that one file."""
        shared = self.artifacts / "autark-raster-shared.tif"
        shared.write_bytes(b"II*\x00")
        self.raster_row(OLD, shared)
        newer = self.raster_row(NEW, shared)

        self.assertEqual(parsers.forget_made_before(CUTOFF), 1)

        self.assertEqual(self.ids(), {newer})
        self.assertTrue(shared.is_file())

    def test_a_raster_a_kept_run_returned_too_stays(self):
        shared = self.artifacts / "autark-raster-kept.tif"
        shared.write_bytes(b"II*\x00")
        self.raster_row(OLD, shared)
        kept = self.raster_row(OLD, shared, session_id=new_session_id())

        self.assertEqual(parsers.forget_made_before(CUTOFF), 1)

        self.assertEqual(self.ids(), {kept})
        self.assertTrue(shared.is_file())

    def test_a_file_under_artifacts_no_row_names_goes_once_nothing_used_it(self):
        unused = self.artifacts / "autark-raster-unused.tif"
        used = self.artifacts / "autark-raster-used.tif"
        for path in (unused, used):
            path.write_bytes(b"II*\x00")
        used_at(used, NEW)
        new = self.store(self.frame, NEW)
        used_at(self.stored(new), OLD)

        parsers.forget_made_before(CUTOFF)

        self.assertFalse(unused.exists())
        self.assertTrue(used.is_file())
        self.assertTrue(self.stored(new).is_file(), "a file its row names stays, whatever its time")

    def test_what_earlier_versions_left_at_the_top_goes_once_old(self):
        stamp = f"{OLD:013d}_0123abcd"
        left = [
            self.data / f"{stamp}_output.parquet",
            self.data / f"{stamp}_output.parquet.decode.json",
            self.data / f"{stamp}_output.parquet.meta.json",
            self.data / stamp,
        ]
        recent = self.data / f"{NEW:013d}_4567cdef_output.parquet"
        other = self.data / "notes.txt"
        for path in (*left, recent, other):
            path.write_bytes(b"x")
        used_at(recent, NEW)
        bundle = self.data / "bundles" / stamp
        bundle.mkdir(parents=True)
        (bundle / "00_dataframe.parquet").write_bytes(b"x")

        parsers.forget_made_before(CUTOFF)

        self.assertEqual([path for path in left if path.exists()], [])
        self.assertFalse((self.data / "bundles").exists())
        self.assertTrue(recent.is_file())
        self.assertTrue(other.is_file())
        self.assertTrue((self.data / "curio_data.duckdb").is_file())

    def test_a_table_saved_at_the_top_goes_with_its_sidecar_once_its_time_is_past_the_cutoff(self):
        """What ``parsers.save_dataset_parquet`` writes at the top of the
        shared data directory, a table and the sidecar that decodes its
        object columns, is read by nothing there: every reader of a saved
        output reads the Data Catalog's file. It lives as the store's own
        files do: it goes once its time is past the cutoff, and one used
        since stays."""
        frame = pd.DataFrame({"n": [1, 2], "tags": [{"a": 1}, {"b": 2}]})
        names = [parsers.save_dataset_parquet(frame, "dataframe") for _ in range(2)]
        self.assertNotIn(None, names)
        old, recent = (
            [self.data / name, self.data / f"{name}{codec.PARQUET_DECODE_SIDECAR_SUFFIX}"] for name in names
        )
        for path in recent:
            used_at(path, NEW)
        self.assertTrue(all(path.is_file() for path in old + recent))

        parsers.forget_made_before(CUTOFF)

        self.assertEqual([path for path in old if path.exists()], [])
        self.assertTrue(all(path.is_file() for path in recent))

    def test_the_route_sweeps_a_week_back_and_never_the_last_day(self):
        week_ago = NOW_MS - 7 * DAY_MS
        old = self.store(self.frame, week_ago - DAY_MS)
        recent = self.store(self.frame, NOW_MS - 3600 * 1000)

        for refused in ({"madeBefore": NOW_MS}, {"madeBefore": "soon"}, {"madeBefore": True}, {}):
            response = self.client.post("/artifacts/sweep", json=refused)
            self.assertEqual(response.status_code, 400, refused)
        self.assertEqual(self.ids(), {old, recent})

        response = self.client.post("/artifacts/sweep", json={"madeBefore": week_ago})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.get_json(), {"forgotten": 1, "mapTiles": 0})
        self.assertEqual(self.ids(), {recent})

    def test_a_spill_folder_a_stopped_write_left_goes_whatever_its_age(self):
        """No write holds it, and its table is not being written: it goes,
        though its time is past the cutoff, and what the store keeps stays."""
        kept = self.store(self.frame, NEW)
        left = used_at(self.spill_folder_left(f"{NEW:013d}_0123abcd"), NEW)

        parsers.forget_made_before(CUTOFF)

        self.assertFalse(left.exists())
        self.assertEqual(self.ids(), {kept})
        self.assertTrue(self.stored(kept).is_file())

    def test_the_route_removes_a_spill_folder_a_stopped_write_left(self):
        """The route holds the store's connection as it sweeps
        (``db.connection_in_use``): that hold is the sweep's own, and the
        folder goes."""
        left = self.spill_folder_left(f"{NOW_MS:013d}_0123abcd")

        response = self.client.post("/artifacts/sweep", json={"madeBefore": NOW_MS - 7 * DAY_MS})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(left.exists())

    def test_a_spill_folder_stays_while_a_tables_write_holds_the_stores_connection(self):
        """A table's write into the store holds the store's connection while
        DuckDB may spill beside its file (``save_to_duckdb``). While it does,
        the sweep leaves its spill folder, with what DuckDB spilled there, and
        the folder a stopped write left too; the write goes on to keep its
        table. A sweep once it is over removes the folder left."""
        real_write = parsers._write_dataframe_parquet
        spilling, swept = threading.Event(), threading.Event()
        seen = {}

        def write(frame, path, *, spill_folder):
            # DuckDB makes the folder at its first spill and removes it as it
            # closes.
            spill = Path(spill_folder)
            spill.mkdir()
            (spill / SPILL_FILE).write_bytes(b"spilling")
            spilling.set()
            swept.wait(60)
            seen["spilled"] = (spill / SPILL_FILE).read_bytes()
            real_write(frame, path, spill_folder=spill_folder)
            shutil.rmtree(spill, ignore_errors=True)

        def store():
            try:
                seen["id"] = self.store(self.frame, NEW)
            except BaseException as exc:  # noqa: BLE001 - asserted below
                seen["error"] = exc

        left = self.spill_folder_left(f"{OLD:013d}_0123abcd")
        with unittest.mock.patch.object(parsers, "_write_dataframe_parquet", write):
            writer = threading.Thread(target=store)
            writer.start()
            try:
                self.assertTrue(spilling.wait(60), "the write did not reach its spill")
                parsers.forget_made_before(CUTOFF)
                while_writing = sorted(path.name for path in self.artifacts.glob(f"*{codec.SPILL_SUFFIX}"))
            finally:
                swept.set()
                writer.join(60)

        self.assertNotIn("error", seen)
        self.assertEqual(seen["spilled"], b"spilling")
        self.assertEqual(while_writing, sorted([left.name, f"{seen['id']}.parquet{codec.SPILL_SUFFIX}"]))
        self.assertTrue(self.stored(seen["id"]).is_file())

        parsers.forget_made_before(CUTOFF)

        self.assertFalse(left.exists())
        self.assertEqual(self.ids(), {seen["id"]})

    def test_a_spill_folder_a_stopped_save_left_at_the_top_goes_whatever_its_age(self):
        """A folder DuckDB spilled in beside a table saved at the top of the
        shared data directory, named after the table as such a save names it
        (``parsers.save_dataset_parquet``): no write holds the store's
        connection, and it goes, though its time is past the cutoff. A folder
        of another name there stays."""
        name = parsers.save_dataset_parquet(self.frame, "dataframe")
        self.assertIsNotNone(name)
        left = used_at(self.spill_folder_at_the_top_left(name), NEW)
        other = self.data / f"notes{codec.SPILL_SUFFIX}"
        other.mkdir()

        parsers.forget_made_before(CUTOFF)

        self.assertFalse(left.exists())
        self.assertTrue(other.is_dir())

    def test_a_spill_folder_at_the_top_stays_while_a_saves_write_holds_the_stores_connection(self):
        """A table saved at the top of the shared data directory holds the
        store's connection while DuckDB may spill beside its file
        (``parsers.save_dataset_parquet``). While it does, the sweep leaves
        its spill folder, with what DuckDB spilled there, and the folder a
        stopped write left too; the save goes on to write its table. A sweep
        once it is over removes the folder left."""
        real_write = parsers._write_dataframe_parquet
        spilling, swept = threading.Event(), threading.Event()
        seen = {}

        def write(frame, path, *, spill_folder):
            # DuckDB makes the folder at its first spill and removes it as it
            # closes.
            spill = Path(spill_folder)
            spill.mkdir()
            (spill / SPILL_FILE).write_bytes(b"spilling")
            spilling.set()
            swept.wait(60)
            seen["spilled"] = (spill / SPILL_FILE).read_bytes()
            real_write(frame, path, spill_folder=spill_folder)
            shutil.rmtree(spill, ignore_errors=True)

        def save():
            seen["name"] = parsers.save_dataset_parquet(self.frame, "dataframe")

        left = self.spill_folder_at_the_top_left(f"{OLD:013d}_0123abcd_output.parquet")
        with unittest.mock.patch.object(parsers, "_write_dataframe_parquet", write):
            writer = threading.Thread(target=save)
            writer.start()
            try:
                self.assertTrue(spilling.wait(60), "the write did not reach its spill")
                parsers.forget_made_before(CUTOFF)
                while_writing = sorted(path.name for path in self.data.glob(f"*{codec.SPILL_SUFFIX}"))
            finally:
                swept.set()
                writer.join(60)

        self.assertEqual(seen.get("spilled"), b"spilling")
        self.assertEqual(while_writing, sorted([left.name, f"{seen['name']}{codec.SPILL_SUFFIX}"]))
        self.assertTrue((self.data / seen["name"]).is_file())

        parsers.forget_made_before(CUTOFF)

        self.assertFalse(left.exists())


if __name__ == "__main__":
    unittest.main()
