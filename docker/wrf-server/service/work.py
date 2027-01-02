"""The work on the runs: what the queue does, the hours that the model has finished, the forecasts and the disk.

The database says what should be, and each step brings the queue, the small files or the disk to it, again and again, in a
thread of its own (:meth:`Work.forever`). So what was cut off in the middle is made good by the next round, and a queue that
was started anew and forgot its jobs gets those on hold again.

What the queue's container writes is read as data: no link of it is followed, and the model's files are read in a process of
its own.
"""
import collections
import concurrent.futures
import hashlib
import json
import math
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from document import forecast_of, outputs_of, points_of
from store import DONE, FAILED, ON_HOLD, RUNNING, STOPPED, WAITS

GB = 10 ** 9
#: The free disk for a run to be taken, the one below which the model's files of ended runs go early, and the least.
FOR_NEW_RUNS, CLEAR_BELOW, LEAST = 80 * GB, 60 * GB, 30 * GB
#: What a run needs on disk: a file of its forecast, what it prepares for each of these, and each point and level of an output.
FORECAST_FILE, PREPARED, OUTPUT_POINT = int(0.6 * GB), int(0.9 * GB), 120
DAY = 86400
KEEP_MODEL_FILES, KEEP_FORECASTS, KEEP_ON_HOLD = 7 * DAY, 2 * DAY, 30 * DAY
EVERY = 20  # seconds from one round of a step to the next
#: The public archive of GFS, where it begins, and the hours after which a forecast is whole there.
ARCHIVE, FIRST_DAY, WHOLE_AFTER = "https://noaa-gfs-bdp-pds.s3.amazonaws.com", datetime(2021, 1, 1), 8
HOUR = Path(__file__).with_name("hour.py")
#: The seconds that reading an hour may take, and how often one is tried for a run that has ended.
SECONDS_AN_HOUR, TRIES = 180, 5
MOST_SAID = 2000
#: The states of a job that has not ended, in Slurm's words.
LIVE = ("PENDING", "CONFIGURING", "RUNNING", "COMPLETING", "SUSPENDED")
STAMP = re.compile(r"^\d\d-\d\d \d\d:\d\d:\d\dZ ", re.M)
#: How a log tells that the kernel ended a program, which it does when the model's container has no memory left.
KILLED = re.compile(r"failed with code (?:137|-9)\b|on signal 9 \(Killed\)")
ID = re.compile(r"[0-9a-f]{16}")


class QueueSilent(OSError):
    """The queue's container does not answer, or refuses."""


class NoForecast(OSError):
    """The archive has no file of this name."""


# --- Texts ----------------------------------------------------------------------------------------


def one_line(text, most=MOST_SAID):
    """*text* for people: on one line, without control characters, and with its middle left out when it is too long."""
    text = " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())
    return text if len(text) <= most else f"{text[:most // 4]} ... {text[len(text) - (most - most // 4 - 5):]}"


def lines_of(text, most=MOST_SAID):
    """*text* for people line by line, without control characters. Of a text that is too long its first line and its end stay."""
    text = "\n".join(filter(None, (one_line(line, most) for line in text.splitlines())))
    if len(text) <= most:
        return text
    first = text.partition("\n")[0][:most // 4]
    return f"{first}\n...\n{text[len(text) - (most - len(first) - 5):]}"


def tail(path, most=65536):
    """The end of a text that the queue's container writes, or nothing when a link or something else stands in its place."""
    try:
        with open(path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as text:
            about = os.fstat(text.fileno())
            if not stat.S_ISREG(about.st_mode):
                return ""
            text.seek(max(0, about.st_size - most))
            return text.read(most).decode(errors="replace")
    except OSError:
        return ""


def step_of(log):
    """The program of a run that started last, by its log."""
    started = re.findall(r"^(?:\d\d-\d\d \d\d:\d\d:\d\dZ )?(\w{1,20}): started", log, re.M)
    return started[-1] if started else None


def last_words(log):
    """What the script of a run said last: what failed in the first line, and then what it quotes of the program."""
    said = [match.end() for match in STAMP.finditer(log)]
    return lines_of(log[said[-1]:] if said else log[-MOST_SAID:])


def in_gb(forecast, folder):
    """What a run needs on disk, in words."""
    forecast, folder = math.ceil(forecast / GB), math.ceil(folder / GB)
    return f"{forecast + folder} GB on disk, {forecast} for its forecast and {folder} for its folder"


def released(job):
    """Whether a person has released a job, and it has not ended."""
    return job is not None and job["state"] in LIVE and not job["why"].startswith("JobHeld")


def gmt(moment):
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%d %H:%M GMT")


# --- A run's outputs ------------------------------------------------------------------------------


def outputs(run):
    """Each output of a run, in the order that the model writes them: the hours since its start, its domain, the name of the
    small file, and those of the model's file, of the one before it and of the one after it."""
    about = run["about"]
    start = datetime.strptime(about["start"], "%Y-%m-%dT%H:%MZ")
    times = [start + timedelta(hours=about["everyHours"] * index) for index in range(outputs_of(about))]
    for index, time in enumerate(times):
        for domain in range(1, len(about["domains"]) + 1):
            files = [f"{run['id']}_d{domain:02d}_{one:%Y-%m-%d_%H:%M:%S}.nc" for one in times[max(index - 1, 0):index + 2]]
            before, after = files[0] if index else None, files[-1] if time != times[-1] else None
            yield about["everyHours"] * index, domain, f"d{domain:02d}/{time:%Y%m%dT%H%MZ}.tif", files[1 if index else 0], before, after


def hours_done(run):
    """Up to which hour since its start a run has the small files of every domain."""
    about = run["about"]
    if run["state"] == DONE:
        return about["hours"]
    domains = collections.Counter(file["name"][:3] for file in run["small"])
    each = [domains[f"d{domain:02d}"] for domain in range(1, len(about["domains"]) + 1)]
    return max(0, min(each) - 1) * about["everyHours"]


def forecast_begins(about):
    return datetime.strptime(forecast_of(about).partition("-")[0], "%Y%m%d/%H")


def forecast_problem(about, now):
    """Why the archive has no forecast for a run, or None."""
    day = forecast_begins(about)
    if day < FIRST_DAY:
        return f"the public archive has no GFS forecast of {day:%Y-%m-%d}. It begins on {FIRST_DAY:%Y-%m-%d}."
    newest = datetime.fromtimestamp(now, timezone.utc).replace(tzinfo=None) - timedelta(hours=WHOLE_AFTER)
    newest = newest.replace(hour=newest.hour // 6 * 6, minute=0, second=0, microsecond=0)
    if day > newest:
        return f"the public archive has no GFS forecast of {day:%Y-%m-%d %H:%M} GMT yet. Its newest is of {newest:%Y-%m-%d %H:%M} GMT."
    return None


class Work:
    def __init__(self, place, store, archive=ARCHIVE):
        self.place, self.store, self.archive = Path(place), store, archive
        #: One thread at a time speaks with the queue.
        self.hands = threading.Lock()
        self.tries, self.troubles = collections.Counter(), {}
        self.rounds = {step: threading.Event() for step in (self.look, self.read_hours, self.fetch, self.tidy)}
        self.queue_says = None

    def free(self):
        return shutil.disk_usage(self.place / "runs").free

    def folder(self, run):
        """The folder of a run, which is no link and lies below none."""
        folder = self.place / "runs/shared" / run["id"]
        if folder.resolve() != folder:
            raise OSError(f"{folder} leads to {folder.resolve()}")
        return folder

    def forever(self):
        for step in self.rounds:
            threading.Thread(target=self._again, args=(step,), daemon=True, name=step.__name__).start()

    def _again(self, step):
        before = None
        while True:
            self.rounds[step].clear()
            try:
                step()
                trouble = None
            except Exception as error:  # a round that fails is made good by the next
                trouble = f"{step.__name__}: {type(error).__name__}: {one_line(str(error), 500)}"
            if trouble != before and trouble:
                print(trouble, flush=True)
            before = trouble
            self.rounds[step].wait(EVERY)

    def _each(self, runs, do):
        """Do something for each of *runs*. One that it fails for is left for the next round, and the others get their turn."""
        for run in runs:
            try:
                do(run)
            except QueueSilent:
                raise
            except (OSError, ValueError) as error:
                trouble = f"run {run['number']}: {type(error).__name__}: {one_line(str(error), 300)}"
                if self.troubles.get(run["id"]) != trouble:
                    print(trouble, flush=True)
                self.troubles[run["id"]] = trouble

    # --- The queue ---

    def door(self, line):
        """Make one request of the queue's door, and return the newest job of each run."""
        try:
            with socket.socket(socket.AF_UNIX) as door:
                door.settimeout(90)
                door.connect(str(self.place / "door/door.sock"))
                door.sendall(line.encode() + b"\n")
                with door.makefile("rb") as lines:
                    said = json.loads(lines.readline(4_000_000))
            if "refused" in said:
                raise ValueError(said["refused"])
            jobs = sorted(said["jobs"], key=lambda job: job["job"])
            self.queue_says = None
            return {job["run"]: {"job": int(job["job"]), "state": str(job["state"]), "why": str(job["why"])} for job in jobs if ID.fullmatch(job["run"])}
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.queue_says = one_line(str(error), 300) or type(error).__name__
            raise QueueSilent(f"the queue does not answer: {self.queue_says}") from error

    def look(self):
        """Bring the queue's jobs and the states of the runs together."""
        with self.hands:
            jobs = self.door("states")
            live = self.store.live()
            self._each([run for run in live if run["state"] != ON_HOLD and not run["whole"]], lambda run: self._told(run, jobs.get(run["id"])))
            self._each([run for run in live if run["state"] == ON_HOLD], lambda run: self._held(run, jobs.get(run["id"])))
            for run in {run for run, job in jobs.items() if job["state"] in LIVE} - {run["id"] for run in live}:
                self.door(f"stop {run}")
                if not self.store.found([run]):
                    shutil.rmtree(self.place / "runs/shared" / run, ignore_errors=True)

    def ahead(self):
        """The runs that the model still has to run or is running, in the order they were started."""
        return [run for run in self.store.live() if run["state"] != ON_HOLD and not run["whole"]]

    def hand_over(self, run):
        """Write the files of a run into its folder, and give the queue its job, on hold. Returns the job's number."""
        folder = self.folder(run)
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in json.loads(run["files"]).items():
            new = folder / f"{name}.new"
            new.unlink(missing_ok=True)
            with new.open("x", encoding="utf-8") as out:  # a file of its own, and never what a link there leads to
                out.write(text)
            new.replace(folder / name)
        job = self.door(f"submit {run['id']}").get(run["id"])
        if job is None:
            raise QueueSilent("the queue took no job")
        return job["job"]

    def _held(self, run, job):
        """Hand a run on hold over, unless the queue has its job. Once that is released all the same, the run counts as started."""
        if job is None or job["state"] not in LIVE:
            self.hand_over(run)
        elif released(job):
            self.store.update(run, state=WAITS, started=self.store.clock(), ended=None, job=job["job"], whole=0, unread=1, heavy=1)

    def log(self, run):
        """The end of the log of a run's last start."""
        try:
            return tail(self.folder(run) / f"job-{run['job']}.log")
        except OSError:
            return ""

    def _told(self, run, job):
        """Write down what the queue says of a run that was started. Its newest job can be one of an earlier start: a queue that
        was cut off forgets its last seconds. Then the run's log alone tells whether it came to its end."""
        now, log = self.store.clock(), self.log(run)
        if job is None or job["job"] != run["job"]:
            state = "COMPLETED" if "the run is whole" in log else "LOST"
        else:
            state = job["state"]
        ended = {"ended": run["ended"] or now, "step": None, "left_s": None}
        if state == "PENDING" and not released(job) and now - run["started"] > 60:
            news = {"state": ON_HOLD, "started": None, "ended": now, "unread": 0}  # it was marked as started, and then not released
        elif state == "PENDING":
            news = {"state": WAITS}
        elif state in LIVE:
            news = {"state": RUNNING, "step": step_of(log), "left_s": self._seconds_left(run, now)}
        elif state == "COMPLETED":
            news = {**ended, "state": RUNNING, "step": "its last hours", "whole": 1}
        elif state == "CANCELLED":
            news = {**ended, "state": STOPPED, "says": f"It was stopped on {self.store.address}."}
        elif state in ("LOST", "NODE_FAIL", "BOOT_FAIL"):
            news = {**ended, "state": FAILED, "says": f"{self.store.address} lost this run as its queue was started anew. Its owner can start it again."}
        elif state == "TIMEOUT":
            news = {**ended, "state": FAILED, "says": "It took longer than the two days that a run may take."}
        else:
            news = {**ended, "state": FAILED, "says": self._why_failed(log, state)}
        self.store.update(run, **news)

    def _why_failed(self, log, state):
        """Why a run failed, for people: what its script said last, after the words for a run that was too large."""
        said = last_words(log)
        if state == "OUT_OF_MEMORY" or KILLED.search(said):
            return lines_of(f"It ran out of memory on {self.store.address}. Smaller boxes, larger cells or fewer levels take less.\n{said}")
        return said or f"Its job ended with {one_line(state, 40)}, and says nothing."

    def _seconds_left(self, run, now):
        """About how long the model still takes, by the pace of its files of the first domain. None before the second."""
        folder, written = self.place / "runs/shared" / run["id"], []
        for hour, domain, _name, file, _before, _after in outputs(run):
            if domain == 1 and (folder / file).exists():
                written.append((hour, (folder / file).lstat().st_mtime))
        if len(written) < 2:
            return None
        (first, began), (last, wrote) = written[0], written[-1]
        return max(0, round((wrote - began) / (last - first) * (run["about"]["hours"] - last) - (now - wrote)))

    # --- The hours ---

    def finished(self, run):
        """The outputs of a run that are whole and not read yet. One is whole when the model has begun the next of its domain,
        or when the script of the run said that all are there. So the last one before a crash is never read."""
        here, read = set(os.listdir(self.folder(run))), self.store.files_of(run["id"])
        return [(name, file, before) for _hour, _domain, name, file, before, after in outputs(run)
                if file in here and (after in here or run["whole"]) and read.get(name) != run["attempt"]]

    def read_hours(self):
        """Read each hour that the model has finished. A run is done once all of them are read."""
        self._each(self.store.rows("SELECT * FROM runs WHERE unread = 1 ORDER BY started"), self._read_finished)

    def _read_finished(self, run):
        """Read what is finished of one run. When an hour of a run that has ended cannot be read, time and again, the run has
        failed. The tries made while the model still went do not count."""
        has_ended, trouble, name = run["whole"] or run["state"] in (FAILED, STOPPED), None, ""
        try:
            for name, file, before in self.finished(run):
                self.read(run, name, file, before)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            trouble = one_line(f"The hour {name} could not be read: {error}", 400)
        if trouble is None:
            if has_ended:
                self.store.update(run, unread=0, **({"state": DONE, "step": None} if run["whole"] else {}))
            return
        if has_ended:
            self.tries[run["id"], run["attempt"]] += 1
        if self.tries[run["id"], run["attempt"]] >= TRIES:
            says = f"{trouble}\nWhile the model's files are there, wrf start {run['number']} reads the hours again, and nothing is computed anew."
            self.store.update(run, unread=0, step=None, **({"state": FAILED, "says": says} if run["whole"] else {}))
        raise ValueError(trouble)

    def read(self, run, name, file, before):
        """One output of the model as a small file, by a process of its own (hour.py)."""
        folder, small = self.folder(run), self.place / "results" / run["id"] / name
        small.parent.mkdir(parents=True, exist_ok=True)
        part = small.with_suffix(".part")
        done = subprocess.run([sys.executable, "-I", HOUR, folder / file, folder / before if before else "-", str(run["about"]["everyHours"]), part],
                              capture_output=True, text=True, timeout=SECONDS_AN_HOUR)
        if done.returncode:
            raise ValueError((done.stderr.strip().splitlines() or [f"the process ended with {done.returncode}"])[-1])
        content = part.read_bytes()
        part.replace(small)
        self.store.add_file(run["id"], name, hashlib.sha256(content).hexdigest(), len(content), run["attempt"])

    # --- The forecasts ---

    def fetch(self):
        """Download the forecasts of the runs that were started."""
        self._each(self.ahead(), self._bring)

    def _bring(self, run):
        """The forecast of a run, and then its .ready file, for which the run's job waits."""
        forecast = forecast_of(run["about"])
        ready = self.place / "gfs" / f"{forecast}.ready"
        if ready.exists():
            return
        try:
            self._fetch(forecast)
            ready.touch()
        except NoForecast as error:
            begins = datetime.strptime(run["about"]["start"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
            if self.store.clock() - begins.timestamp() < DAY:
                raise  # it may still come
            self.store.update(run, state=FAILED, says=str(error), ended=self.store.clock(), step=None)
            self.rounds[self.look].set()

    def _fetch(self, forecast):
        cycle, _, last = forecast.partition("-")
        day, hour = cycle.split("/")
        (self.place / "gfs" / day).mkdir(parents=True, exist_ok=True)
        with concurrent.futures.ThreadPoolExecutor(4) as four:
            files = [four.submit(self._fetch_file, day, hour, after) for after in range(0, int(last) + 1, 3)]
            try:
                for file in files:
                    file.result()
            finally:
                four.shutdown(cancel_futures=True)

    def _fetch_file(self, day, hour, after):
        """One file of a forecast. A whole one ends in 7777."""
        name = f"gfs.t{hour}z.pgrb2.0p25.f{after:03d}"
        file = self.place / "gfs" / day / name
        if file.exists():
            return
        if self.free() < LEAST + FORECAST_FILE:
            raise OSError("the disk is too full for a forecast")
        atmos = "/atmos" if f"{day}{hour}" >= "2021032212" else ""  # the archive has one level more since then
        part = file.with_name(f"{name}.part")
        try:
            with urllib.request.urlopen(f"{self.archive}/gfs.{day}/{hour}{atmos}/{name}", timeout=60) as source, part.open("wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
                size = int(source.headers.get("Content-Length") or -1)
        except urllib.error.HTTPError as error:
            raise NoForecast(f"The public archive has no {name} of {day}.") if error.code == 404 else error
        with part.open("rb") as whole:
            whole.seek(-4, os.SEEK_END)
            if whole.read() != b"7777" or size not in (-1, part.stat().st_size):
                raise OSError(f"{name} of {day} came cut off")
        part.replace(file)

    # --- The disk ---

    def tidy(self):
        """Take away what is old, sooner when the disk gets full, and stop the run that goes when nothing else helps."""
        now = self.store.clock()
        for run in self.store.rows("SELECT * FROM runs WHERE state = 'on hold' AND asked < ?", (now - KEEP_ON_HOLD,)):
            self.store.drop(run["id"])
        self._drop_forecasts(now)
        # The files of a failed run that is whole are kept the longest, as its hours can be read again. A run on hold has some when
        # it was started before.
        old = self.store.rows("SELECT *, state = 'failed' AND whole AS last FROM runs WHERE heavy = 1 AND unread = 0 "
                              "AND state IN ('done', 'failed', 'stopped', 'on hold') ORDER BY last, state = 'on hold', ended")
        self._each(old, lambda run: self._clear(run) if run["ended"] < now - KEEP_MODEL_FILES or self.free() < (LEAST if run["last"] else CLEAR_BELOW) else None)
        if self.free() < LEAST:
            for run in self.ahead():
                if run["state"] == RUNNING:
                    self.stop(run, f"It was stopped, as the disk of {self.store.address} was almost full.")

    def _clear(self, run):
        """Take the model's own files of a run away. What tells of the run stays: its settings and its logs."""
        with self.hands:  # so that nobody starts it meanwhile
            now = self.store.numbered(run["number"])
            if (now["state"], now["attempt"]) != (run["state"], run["attempt"]):
                return
            if run["state"] == ON_HOLD and released(self.door("states").get(run["id"])):
                return
            folder, settings = self.folder(run), json.loads(run["files"])
            if folder.is_dir():
                (folder / "prepared.json").unlink(missing_ok=True)  # first, as another run takes only what is written down there
                for path in folder.iterdir():
                    if path.is_dir() and not path.is_symlink():
                        shutil.rmtree(path)
                    elif path.name not in settings and path.suffix != ".log":
                        path.unlink()
            self.store.update(run, heavy=0)

    def _drop_forecasts(self, now):
        """A forecast goes two days after the last run that needed it has ended. One that no run has needed stays: a person
        brought it."""
        runs = [(forecast_of(run["about"]).partition("-")[0], run["ended"]) for run in self.store.rows("SELECT * FROM runs WHERE started IS NOT NULL")]
        old = {cycle for cycle, _ended in runs} - {cycle for cycle, ended in runs if ended is None or ended > now - KEEP_FORECASTS}
        files = sorted((self.place / "gfs").glob("*/*"), key=lambda path: path.suffix != ".ready")  # a .ready file goes first
        for path in files:
            hour = re.match(r"gfs\.t(\d\d)z|(\d\d)-", path.name)
            if hour and f"{path.parent.name}/{hour[1] or hour[2]}" in old:
                path.unlink()

    # --- What a person asks of a run ---

    def needs(self, run):
        """What a run still needs on disk, in bytes: of its forecast what is not here, and its folder."""
        about, forecast = run["about"], forecast_of(run["about"])
        cycle, _, last = forecast.partition("-")
        day, hour = cycle.split("/")
        missing = [after for after in range(0, int(last) + 1, 3) if not (self.place / "gfs" / day / f"gfs.t{hour}z.pgrb2.0p25.f{after:03d}").exists()]
        folder = (about["hours"] // 3 + 1) * PREPARED + outputs_of(about) * sum(points_of(about)) * about["levels"] * OUTPUT_POINT
        return len(missing) * FORECAST_FILE, folder

    def start(self, run):
        """Mark a run as started, which brings its forecast. The person's command then releases its job. Returns when it
        starts. Raises ValueError with the reason why it cannot start."""
        if run["state"] not in (ON_HOLD, FAILED, STOPPED):
            raise ValueError("is done" if run["state"] == DONE else "is started already")
        forecast, folder = self.needs(run)
        left = self.free() - forecast - folder
        if left < LEAST:
            raise ValueError(f"needs {in_gb(forecast, folder)}. That leaves {max(left, 0) // GB:.0f} GB free, and {LEAST // GB} is the least")
        before = self.ahead()
        with self.hands:
            for path in self.folder(run).glob(f"{run['id']}_d[0-9][0-9]_*.nc"):  # so that each output there is of this start
                path.unlink()
            job = self.hand_over(run)
            if not self.store.update(run, state=WAITS, started=self.store.clock(), ended=None, says=None, step=None, left_s=None,
                                     attempt=run["attempt"] + 1, job=job, whole=0, unread=1, heavy=1):
                raise ValueError("has changed just now. Look at it again")
        self.rounds[self.fetch].set()
        return self._when(run, before)

    def read_again(self, run):
        """Read the hours again of a run that the model finished, when one could not be read. Returns whether that is what it
        needs, and the model's files are still there."""
        if not (run["state"] == FAILED and run["whole"] and run["heavy"]):
            return False
        self.tries.pop((run["id"], run["attempt"]), None)
        self.store.update(run, state=RUNNING, step="its last hours", says=None, unread=1)
        self.rounds[self.read_hours].set()
        return True

    def _when(self, run, before):
        """When a run starts, and whose weather data it takes."""
        words = f"starts after {before[-1]['number']}" if before else "starts now"
        parents = self.store.found([run["parent"]]) if run["parent"] else {}
        parent = parents.get(run["parent"])
        same = parent and all(parent["about"][word] == run["about"][word] for word in ("start", "end", "boundaryData"))
        if not same or not parent["heavy"]:
            return words
        return words + (", and takes its weather data" if before and before[-1]["id"] == parent["id"] else f", and takes the weather data of {parent['number']}")

    def stop(self, run, says=None):
        """End the job of a run. Raises ValueError when it came to its end before."""
        with self.hands:
            job = self.door(f"stop {run['id']}").get(run["id"])
            if job and job["state"] == "COMPLETED":
                raise ValueError("has just come to its end")
            self.store.update(self.store.numbered(run["number"]), state=STOPPED, says=says or f"It was stopped on {self.store.address}.",
                              ended=self.store.clock(), step=None, left_s=None)
