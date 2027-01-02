"""The check of a document, and the runs that it says.

What costs nothing comes first (:func:`refuse_early`). Then the package's own check makes the runs, in a process of its own
that is ended after 10 seconds: that process is this file, which reads a document and writes what came of it. So a document
can cost the server little, and costs it once: what came of the last 200 is kept (:class:`Checks`).

A run is known by what it computes. Its id is made of its two settings files, the source of its boundary data and the build
of WRF, and not of its name, of who asks for it or of the script that runs it.
"""
import collections
import contextlib
import hashlib
import io
import json
import math
import resource
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

PACKAGE = Path("/package")
#: WRF's version, with the number of its build in the Dockerfile.
MODEL = "4.8.1-1"
#: The most of one document: its runs, the settings of WRF that it changes, the values of these, each this long at most, and
#: all the values that it holds anywhere.
MOST_RUNS, MOST_SETTINGS, MOST_VALUES, LONGEST_VALUE, MOST_PARTS = 40, 200, 2000, 32, 10_000
#: The most points times levels over the domains of a run. With the microphysics that takes the most memory, Thompson, they come
#: to about 8.3 GB, and the model's container has 9.
MOST_CELLS = 2_300_000
#: The most that the small files of a document come to, before they are compressed: how many, and how many bytes.
MOST_FILES, MOST_BYTES = 20_000, 2 * 2 ** 30
#: What a cell of a small file weighs, 12 bands of 4 bytes, and what the file says beside its cells.
CELL_BYTES, FILE_BYTES = 48, 16_384
#: The seconds, the memory and the length of the answer of the process that checks a document.
SECONDS, MEMORY, LONGEST_ANSWER = 10, 10 ** 9, 500_000
#: How many documents are kept with what came of them, and the seconds after which one that took too long is tried again: a busy
#: machine can have been the reason.
KEPT, TRY_AGAIN = 200, 600


class Refused(ValueError):
    """A document that this server makes no runs of. Its words are for people."""


# --- What costs nothing ---------------------------------------------------------------------------


def settings_of_wrf():
    """The names of WRF's settings by their section, as the package lists them."""
    listed = json.loads((PACKAGE / "sources/wrf_settings/settings.json").read_text(encoding="utf-8"))["settings"]
    return {section: set(names) for section, names in listed.items()}


def refuse_early(document, known):
    """Refuse a document by what it holds too much of, and by the settings of WRF that no run may change here."""
    runs = document.get("runs")
    if not isinstance(runs, list):
        raise Refused("The document has no list of runs.")
    if len(runs) > MOST_RUNS:
        raise Refused(f"The document has {len(runs):,} runs, and this server takes {MOST_RUNS} at most.")
    sections = [section for part in (document, *runs) if isinstance(part, dict) and isinstance(part.get("namelist"), dict)
                for section in part["namelist"].items() if isinstance(section[1], dict)]
    count = sum(len(settings) for _section, settings in sections)
    if count > MOST_SETTINGS:
        raise Refused(f"The document changes {count:,} settings of WRF, and this server takes {MOST_SETTINGS} at most.")
    values = 0
    for section, settings in sections:
        for name, value in settings.items():
            _refuse_setting(section, name, known)
            values += _values_of(name, value)
    if values > MOST_VALUES:
        raise Refused(f"The settings of WRF in the document have {values:,} values, and this server takes {MOST_VALUES:,} at most.")
    if _parts_of(document) > MOST_PARTS:
        raise Refused(f"The document holds more than {MOST_PARTS:,} values, the most that this server takes.")


def _parts_of(document):
    """How many values a document holds at any depth, counted to one more than the most."""
    count, left = 0, [document]
    while left and count <= MOST_PARTS:
        one = left.pop()
        count += 1
        left += one.values() if isinstance(one, dict) else one if isinstance(one, list) else ()
    return count


def _refuse_setting(section, name, known):
    if section == "time_control":
        raise Refused("namelist: this server takes no setting of time_control, which says what files a run reads and writes.")
    if name not in known.get(section, ()):
        raise Refused(f"namelist: WRF has no setting {name[:60]!r} in {section[:60]!r}.")


def _values_of(name, value):
    """How many values a setting has. None of them is a text, as a text can name a file."""
    values = value if isinstance(value, list) else [value]
    for one in values:
        if isinstance(one, str):
            raise Refused(f"namelist: {name} is a text here, and this server takes numbers, true and false alone.")
        if isinstance(one, (int, float)) and len(repr(one)) > LONGEST_VALUE:
            raise Refused(f"namelist: {name} has a number of {len(repr(one)):,} digits.")
    return len(values)


# --- What the package makes of it, asked in a process of its own ----------------------------------


class Checks:
    """What came of the last documents, by their digest. One is checked at a time, and the others wait for it a while."""

    def __init__(self, known=None, command=(sys.executable, "-I", __file__), seconds=SECONDS):
        self.known, self.command, self.seconds = known or settings_of_wrf(), command, seconds
        self.kept = collections.OrderedDict()
        self.lock, self.one_at_a_time = threading.Lock(), threading.Lock()

    def of(self, document):
        """The runs of *document*, as :func:`made_of` gives them. Raises Refused, or TimeoutError when it cannot be checked now."""
        refuse_early(document, self.known)
        text = json.dumps(document, sort_keys=True)
        digest = hashlib.sha256(text.encode()).hexdigest()
        made = self._kept(digest)
        if made is None:
            if not self.one_at_a_time.acquire(timeout=1.5 * self.seconds):
                raise TimeoutError("other documents are being checked")
            try:
                made = self._kept(digest) or self._keep(digest, self._ask(text))
            finally:
                self.one_at_a_time.release()
        if "refused" in made:
            raise Refused(made["refused"])
        return made

    def _kept(self, digest):
        with self.lock:
            made = self.kept.get(digest)
            if made is None or time.monotonic() > made.get("until", math.inf):
                return None
            self.kept.move_to_end(digest)
            return made

    def _keep(self, digest, made):
        with self.lock:
            self.kept[digest] = made
            while len(self.kept) > KEPT:
                self.kept.popitem(last=False)
        return made

    def _ask(self, text):
        try:
            done = subprocess.run(self.command, input=text.encode(), capture_output=True, timeout=self.seconds)
        except subprocess.TimeoutExpired:
            return {"refused": "This document takes too long to check.", "until": time.monotonic() + TRY_AGAIN}
        if done.returncode < 0:
            raise TimeoutError("the check was ended from outside, as when memory runs out")
        if done.returncode:
            print("a document could not be checked:", ascii(done.stderr.decode(errors="replace").strip()[-500:]), flush=True)
            return {"refused": "This server cannot check the document."}
        if len(done.stdout) > LONGEST_ANSWER:
            return {"refused": "The settings files of these runs are too long."}
        return json.loads(done.stdout)


# --- The process ----------------------------------------------------------------------------------


def id_of(files, source):
    """The id of a run: 16 hex digits of what its two settings files say, whatever its name, and of what it is computed from."""
    said = []
    for file in ("namelist.wps", "namelist.input"):
        section = ""
        for line in files[file].splitlines():
            name, equals, value = line.partition("=")
            if line.startswith("&"):
                section = line
            elif equals and name.strip() != "history_outname":  # which has the run's name
                said.append(f"{file}{section}{name}={value}".replace(" ", "").rstrip(","))
    return hashlib.sha256("\n".join([*sorted(said), source, MODEL]).encode()).hexdigest()[:16]


def _in_full(row, name, parent):
    """The line of a run with nothing left to be taken from another, under the name *name*."""
    line = {"name": name, "period": {"start": row["start"], "end": row["end"]}, "boundaryData": row["boundaryData"],
            "physics": {kind: row[kind] for kind in ("microphysics", "cumulus", "boundaryLayer", "surfaceLayer", "landSurface")},
            "domains": {"levels": int(row["levels"])}, "output": {"everyHours": int(row["everyHours"])}}
    if isinstance(row["namelist"], str):
        line["namelist"] = json.loads(row["namelist"])
    return line if parent is None else {**line, "from": parent}


def _under_their_ids(document, out):
    """The id of each run by its name, and the files of each id with the ids in the place of the names."""
    rows = {row["run"]: row for row in out["runs"].to_dict("records")}
    parent = {name: row["from"] if isinstance(row["from"], str) else None for name, row in rows.items()}
    ids = {name: id_of(out["files"][name], row["boundaryData"]) for name, row in rows.items()}

    def depth(name):
        return 0 if parent[name] is None else 1 + depth(parent[name])

    # Of runs with the same settings, the one that comes from the fewest others stands for all. So no id comes from itself.
    first = {}
    for name in sorted(rows, key=depth):
        first.setdefault(ids[name], name)
    lines = [_in_full(rows[name], run, ids.get(parent[name])) for run, name in first.items()]
    files = _set_up({**document, "runs": lines})["files"]
    if any(id_of(files[run], rows[name]["boundaryData"]) != run for run, name in first.items()):
        raise AssertionError("a run has other settings under its id than under its name")
    return ids, {run: {name: text for name, text in files[run].items() if name != "run_wrf.py"} for run in first}


def _set_up(document):
    from wrf_settings import set_up

    with contextlib.redirect_stdout(io.StringIO()):
        return set_up(document)


def _mistakes(document):
    """What the package's rules for a document find in it."""
    from jsonschema import Draft202012Validator

    rules = json.loads((PACKAGE / "grammars/wrf-ensemble.schema.json").read_text(encoding="utf-8"))
    found = sorted(Draft202012Validator(rules).iter_errors(document), key=lambda error: [str(step) for step in error.absolute_path])
    return [f"{'.'.join(str(step) for step in error.absolute_path) or 'the document'}: {error.message[:300]}" for error in found[:10]]


def made_of(document):
    """The runs of a document: ``lines``, the name, the run it comes from and the id of each in the document's order, and
    ``runs``, by id, the files of each, and from ``run.json`` what it is about. Raises Refused."""
    mistakes = _mistakes(document)
    if mistakes:
        raise Refused("\n".join(mistakes))
    out = _set_up(document)
    ids, files = _under_their_ids(document, out)
    levels = {ids[row["run"]]: int(row["levels"]) for row in out["runs"].to_dict("records")}
    runs = {run: {"about": {**json.loads(texts["run.json"]), "levels": levels[run]}, "files": texts} for run, texts in files.items()}
    lines = [{"name": line["name"], "from": line.get("from"), "id": ids[line["name"]]} for line in document["runs"]]
    for run in runs.values():
        run["files"]["forecast.txt"] = forecast_of(run["about"]) + "\n"
    _refuse_large(lines, runs)
    return {"lines": lines, "runs": runs}


def points_of(about):
    return [east * north for east, north in about["domains"]]


def outputs_of(about):
    """How many times the model writes each domain."""
    return about["hours"] // about["everyHours"] + 1


def forecast_of(about):
    """The forecast of a run, as its .ready file is named: its day, the hour it begins at, and the last hour the run needs."""
    start = datetime.strptime(about["start"], "%Y-%m-%dT%H:%MZ")
    into = start.hour % 6  # a forecast begins every 6 hours, and a run every 3
    return f"{start - timedelta(hours=into):%Y%m%d/%H}-{into + about['hours']}"


def _refuse_large(lines, runs):
    """Refuse what this server cannot compute, and what Curio does not take."""
    names = {run: ", ".join(line["name"] for line in lines if line["id"] == run) for run in runs}
    for run, one in runs.items():
        if one["about"]["boundaryData"] != "GFS":
            raise Refused(f"{names[run]}: this server has boundary data of GFS alone.")
        cells = sum(points_of(one["about"])) * one["about"]["levels"]
        if cells > MOST_CELLS:
            raise Refused(f"{names[run]}: its domains have {cells / 1e6:.1f} million cells, and this server takes {MOST_CELLS / 1e6:.1f} million. "
                          "Make the boxes smaller or the cells larger.")
    each = [(outputs_of(about) * len(about["domains"]), outputs_of(about) * sum(CELL_BYTES * points + FILE_BYTES for points in points_of(about)))
            for about in (runs[line["id"]]["about"] for line in lines)]
    files, size = (sum(column) for column in zip(*each))
    if files > MOST_FILES:
        raise Refused(f"These runs would leave {files:,} files, and Curio takes {MOST_FILES:,} of one node. Ask for fewer runs, hours or domains.")
    if size > MOST_BYTES:
        raise Refused(f"These runs would leave {size / 2 ** 30:.1f} GB of files, and Curio takes {MOST_BYTES // 2 ** 30} GB of one node. "
                      "Ask for fewer runs, hours or domains.")


def main():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    Path("/proc/self/oom_score_adj").write_text("1000")  # when the container's memory runs out, this process goes, and not the server
    sys.path.insert(0, str(PACKAGE / "sources"))
    from wrf_settings.ensemble import EnsembleRefused

    try:
        said = made_of(json.load(sys.stdin))
    except (Refused, EnsembleRefused) as error:
        said = {"refused": str(error)[:4000]}
    json.dump(said, sys.stdout)


if __name__ == "__main__":
    main()
