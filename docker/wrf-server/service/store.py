"""What the server remembers, in one SQLite file: each run, who points at it, and its small files.

A lock goes around the database alone. Whoever holds it does nothing else, so no request waits for the queue, for an hour
that is being read or for a download.

A node points at the runs that it asked for last. A run on hold that no node points at any more goes, unless it has hours of
an earlier start. So a line that somebody changes leaves no old run behind, and nobody makes go what somebody else asked for.
"""
import contextlib
import json
import sqlite3
import threading
import time

ON_HOLD, WAITS, RUNNING, DONE, FAILED, STOPPED = "on hold", "waits its turn", "running", "done", "failed", "stopped"
#: The most runs on hold: of one person, and of all.
MOST_OF_ONE, MOST_OF_ALL = 20, 200
#: The most runs that the nodes of one person point at, the newest first.
MOST_POINTERS = 4000
#: The runs on hold that can go, as they have nothing to keep.
CAN_GO = "state = 'on hold' AND id NOT IN (SELECT id FROM files)"

TABLES = """
CREATE TABLE IF NOT EXISTS runs (
  number INTEGER PRIMARY KEY AUTOINCREMENT,  -- what a person types. It is given once and never again
  id TEXT NOT NULL UNIQUE,
  parent TEXT,                               -- the id of the run that it comes from
  name TEXT NOT NULL, comes_from TEXT,       -- as the first who asked calls them
  curio TEXT NOT NULL, person TEXT NOT NULL, -- who that was
  about TEXT NOT NULL,                       -- its run.json, with its levels
  files TEXT NOT NULL,                       -- the texts of its folder by name
  state TEXT NOT NULL DEFAULT 'on hold',
  step TEXT, says TEXT, left_s INTEGER,
  asked REAL NOT NULL, started REAL, ended REAL,
  attempt INTEGER NOT NULL DEFAULT 0,        -- how often it was started
  job INTEGER,                               -- the queue's number of the job of the last start
  whole INTEGER NOT NULL DEFAULT 0,          -- the model wrote every file
  unread INTEGER NOT NULL DEFAULT 0,         -- hours of it may still have to be read
  heavy INTEGER NOT NULL DEFAULT 0           -- the model's own files are in its folder
);
CREATE TABLE IF NOT EXISTS pointers (
  curio TEXT NOT NULL, person TEXT NOT NULL, dataflow TEXT NOT NULL, node TEXT NOT NULL, name TEXT NOT NULL,
  id TEXT NOT NULL, asked REAL NOT NULL,
  why_not TEXT,                              -- why the run was not taken
  PRIMARY KEY (curio, person, dataflow, node, name)
);
CREATE INDEX IF NOT EXISTS pointers_by_id ON pointers (id);
CREATE TABLE IF NOT EXISTS files (
  id TEXT NOT NULL, name TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL, attempt INTEGER NOT NULL,
  PRIMARY KEY (id, name)
);
CREATE INDEX IF NOT EXISTS files_by_digest ON files (sha256);
"""


class Store:
    def __init__(self, path, address, clock=time.time):
        self.address, self.clock, self.lock = address, clock, threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(TABLES)

    @contextlib.contextmanager
    def change(self):
        """The database, for statements that hold together or not at all."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def rows(self, query, values=()):
        with self.lock:
            return [_row(row) for row in self.db.execute(query, values)]

    # --- What Curio asks ---

    def ask(self, curio, asker, made, disk_is_low):
        """Points a node at the runs of its document (``document.made_of``), and puts on hold those that are not here, as far
        as there is room. Returns the ids of the ones that are new."""
        who, now = (curio, asker["name"]), self.clock()
        node, new = (*who, asker["dataflow"], asker["node"]), set()
        with self.change() as db:
            db.execute("DELETE FROM pointers WHERE curio = ? AND person = ? AND dataflow = ? AND node = ?", node)
            db.executemany("INSERT INTO pointers VALUES (?, ?, ?, ?, ?, ?, ?, NULL)", [(*node, line["name"], line["id"], now) for line in made["lines"]])
            db.execute("DELETE FROM pointers WHERE curio = ? AND person = ? AND rowid NOT IN "
                       "(SELECT rowid FROM pointers WHERE curio = ? AND person = ? ORDER BY asked DESC LIMIT ?)", (*who, *who, MOST_POINTERS))
            _let_go(db)
            for line in made["lines"]:
                if db.execute("SELECT 1 FROM runs WHERE id = ?", (line["id"],)).fetchone():
                    continue
                why_not = self._why_not(db, who, disk_is_low)
                if why_not:
                    db.execute("UPDATE pointers SET why_not = ? WHERE curio = ? AND person = ? AND dataflow = ? AND node = ? AND id = ?", (why_not, *node, line["id"]))
                else:
                    _put_on_hold(db, line, made["runs"][line["id"]], who, now)
                    new.add(line["id"])
        return new

    def _why_not(self, db, who, disk_is_low):
        """Why a run that is new is not taken, or None."""
        if disk_is_low:
            return f"{self.address} takes no new runs now: its disk is almost full."
        mine, = db.execute("SELECT COUNT(DISTINCT runs.id) FROM runs JOIN pointers ON pointers.id = runs.id "
                           "WHERE state = 'on hold' AND pointers.curio = ? AND pointers.person = ?", who).fetchone()
        if mine >= MOST_OF_ONE:
            return f"You have {mine} runs waiting on {self.address}. Ask its owner to start or drop some."
        everybodys, = db.execute("SELECT COUNT(*) FROM runs WHERE state = 'on hold'").fetchone()
        if everybodys >= MOST_OF_ALL:
            return f"{self.address} has {everybodys} runs waiting and takes no more. Ask its owner to start or drop some."
        return None

    def found(self, ids):
        """The runs of *ids* that are here, by id, each with its small files in order."""
        wanted = json.dumps(sorted(set(ids)))
        with self.lock:
            runs = {row["id"]: {**_row(row), "small": []} for row in self.db.execute("SELECT * FROM runs WHERE id IN (SELECT value FROM json_each(?))", (wanted,))}
            for row in self.db.execute("SELECT id, name, sha256, size FROM files WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id, name", (wanted,)):
                if row["id"] in runs:
                    runs[row["id"]]["small"].append({"name": row["name"], "sha256": row["sha256"], "size": row["size"]})
        return runs

    def why_not(self, run):
        """Why the run was not taken when it was asked for last, or None."""
        found = self.rows("SELECT why_not FROM pointers WHERE id = ? ORDER BY asked DESC LIMIT 1", (run,))
        return found[0]["why_not"] if found else None

    def file(self, digest):
        """A small file that has this digest: the id of its run, its name and its size, or None."""
        found = self.rows("SELECT id, name, size FROM files WHERE sha256 = ? LIMIT 1", (digest,))
        return found[0] if found else None

    # --- What the work on the runs reads and writes ---

    def live(self):
        """The runs that wait or run, in the order they were started, then those on hold."""
        return self.rows("SELECT * FROM runs WHERE state IN ('on hold', 'waits its turn', 'running') ORDER BY started IS NULL, started, number")

    def numbered(self, number):
        found = self.rows("SELECT * FROM runs WHERE number = ?", (number,))
        return found[0] if found else None

    def update(self, run, **columns):
        """New values for columns of *run*, a row as it was read. When somebody has changed its state since, or has started it
        anew, they are old news and nothing changes. Returns whether they were written."""
        with self.change() as db:
            done = db.execute(f"UPDATE runs SET {', '.join(f'{name} = ?' for name in columns)} WHERE id = ? AND attempt = ? AND state = ?",
                              (*columns.values(), run["id"], run["attempt"], run["state"]))
            return done.rowcount > 0

    def add_file(self, run, name, digest, size, attempt):
        with self.change() as db:
            db.execute("INSERT INTO files SELECT id, ?, ?, ?, ? FROM runs WHERE id = ? "
                       "ON CONFLICT (id, name) DO UPDATE SET sha256 = excluded.sha256, size = excluded.size, attempt = excluded.attempt",
                       (name, digest, size, attempt, run))

    def files_of(self, run):
        """The small files of a run: the number of the start that each comes from, by its name."""
        return {row["name"]: row["attempt"] for row in self.rows("SELECT name, attempt FROM files WHERE id = ?", (run,))}

    def drop(self, run):
        """Take a run on hold away, whoever points at it. Returns whether it was there."""
        with self.change() as db:
            gone = db.execute(f"DELETE FROM runs WHERE id = ? AND {CAN_GO}", (run,)).rowcount
            if gone:
                db.execute("DELETE FROM pointers WHERE id = ?", (run,))
            return gone > 0

    def drop_of(self, person):
        """Point no node of *person* at anything any more, on any Curio. Returns the runs on hold that went with that."""
        with self.change() as db:
            db.execute("DELETE FROM pointers WHERE person = ?", (person,))
            return _let_go(db)


def _row(row):
    row = dict(row)
    return {**row, "about": json.loads(row["about"])} if "about" in row else row


def _let_go(db):
    """Take away the runs on hold that no node points at, and return them."""
    nobodys = f"{CAN_GO} AND id NOT IN (SELECT id FROM pointers)"
    gone = [_row(row) for row in db.execute(f"SELECT * FROM runs WHERE {nobodys}")]
    db.execute(f"DELETE FROM runs WHERE {nobodys}")
    return gone


def _put_on_hold(db, line, run, who, now):
    about = run["about"]
    db.execute("INSERT INTO runs (id, parent, name, comes_from, curio, person, about, files, asked) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (line["id"], about["from"], line["name"], line["from"], *who, json.dumps(about), json.dumps(run["files"]), now))
