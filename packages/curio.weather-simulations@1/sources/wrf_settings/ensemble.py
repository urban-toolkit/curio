"""The document of an ensemble: each run in full from its line, and what WRF would refuse of it, said before anything is handed over.

The rules of the document (``grammars/wrf-ensemble.schema.json``) are checked
before :func:`set_up` gets it. What they cannot say is said here: a run that
comes from no other, options that WRF does not run together, dates with no
boundary data, and what a table or a layer brings, which no rule is asked of.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .domains import FINEST, boxes_of, layer_of, placed, problems_of_boxes, problems_of_domains
from .levels import LAID_BY, problems_of_levels
from .namelists import ALWAYS, BOUNDARY_HOURS, FORECAST_HOURS, LAST_HOUR, NO_SNOW, SCHEMES, SURFACE_LAYERS, near, problems_of, settings_files

__all__: list[str] = []

#: The script of a run, which is a text here: its name is no module's.
SCRIPT = Path(__file__).with_name("run-wrf.py")
#: What a run has when its document does not say.
LEVELS, EVERY_HOURS = 45, 1
#: The most runs the printed line names.
MOST_NAMED = 12


class EnsembleRefused(ValueError):
    """A document that no ensemble can be made of: a line for each reason."""


@dataclass(frozen=True)
class Run:
    """One run in full."""

    name: str
    #: The run it comes from, or None.
    parent: str | None
    #: Its first and last hour, on the clock its document has.
    start: datetime
    end: datetime
    boundary_data: str
    physics: dict[str, str]
    levels: int
    every_hours: int
    namelist: dict[str, dict]
    description: str | None

    @property
    def hours(self) -> int:
        return round((self.end - self.start) / timedelta(hours=1))

    @property
    def gmt(self) -> tuple[datetime, datetime]:
        """Both ends on the model's clock."""
        return self.start.astimezone(timezone.utc), self.end.astimezone(timezone.utc)


@dataclass(frozen=True)
class Ensemble:
    """What a document says, read."""

    runs: list[Run]
    domains: list[Domain]
    #: The distance from GMT of the clock of its dates: of those that all runs share, or else of the first run's.
    clock: timezone
    #: The document again, with the dates and the boxes that its inputs brought written in. It is plain JSON and names no server.
    document: dict


def set_up(document):
    """Every run of an ensemble in full, its domains, and the files that WRF reads, from one document.

    Returns a dict. ``runs`` is a table with a row for each run and nothing left
    out, ``domains`` a layer with the outline of each domain where the model puts
    it, and ``files`` holds for each run its texts by name: ``namelist.wps`` and
    ``namelist.input``, WRF's settings, ``run.json``, the run in a few words, and
    ``run_wrf.py``, the script that prepares its data and runs the model on a
    cluster. When the document names a server, the dict also has that name under
    ``server``, and under ``ensemble`` the document with every input read in,
    which a WRF Runs node sends there. It starts nothing.
    """
    server = document.get("server", "")
    if not isinstance(server, str):
        raise EnsembleRefused(f"server: it takes a server's name, which is a text, and not {type(server).__name__}")
    ensemble, script = read(document), SCRIPT.read_text(encoding="utf-8")
    made = {
        "runs": pd.DataFrame([row_of(run) for run in ensemble.runs]),
        "domains": layer_of(ensemble.domains),
        "files": {run.name: {**settings_files(run, ensemble.domains), "run.json": _summary(run, ensemble.domains), "run_wrf.py": script}
                  for run in ensemble.runs},
    }
    print(_printed(ensemble.runs, server))
    return {**made, "server": server, "ensemble": ensemble.document} if server else made


def read(document: dict) -> Ensemble:
    """Every run of *document* in full, and the domains they share. What no runs can be made of stops here, with every reason."""
    _refuse(_problems_of_names(document["runs"]))
    shared, problems = _settings_of(document, "")
    lines = {}
    for index, line in enumerate(document["runs"]):
        lines[line["name"]], found = _settings_of(line, f"runs[{index}].")
        problems += found
    boxes, cell, found = _boxes(document["domains"])
    _refuse([*problems, *found])

    full = _in_full(document["runs"], shared, lines)
    domains = placed(boxes, cell)
    _refuse([f"domains.boxes: {problem}" for problem in problems_of_domains(domains)] + _of_runs(
        {name: _problems_of_run(settings, len(boxes)) for name, settings in full.items()}))

    runs = [_run(line, full[line["name"]]) for line in document["runs"]]
    return Ensemble(runs, domains, shared.get("period", {}).get("start", runs[0].start).tzinfo, {
        **_read_in(document, shared), "domains": {**document["domains"], "boxes": boxes, "cellSize": cell},
        "runs": [_read_in(line, lines[line["name"]]) for line in document["runs"]]})


# --- The lines ----------------------------------------------------------------------


def _problems_of_names(lines: list[dict]) -> list[str]:
    """Why no run can be told from another, or what it comes from."""
    found: list[str] = []
    seen: dict[str, str] = {}
    for index, line in enumerate(lines):
        name, other = line["name"], seen.setdefault(line["name"].casefold(), line["name"])
        if other != name:
            found.append(f"runs[{index}]: {name!r} and {other!r} differ in capitals alone, and not every computer tells such folders apart")
        elif [line["name"] for line in lines[:index]].count(name):
            found.append(f"runs[{index}]: there are two runs named {name!r}")
    comes_from = {line["name"]: line.get("from") for line in lines}
    for index, line in enumerate(lines):
        if line.get("from") is not None and line["from"] not in comes_from:
            found.append(f"runs[{index}].from: there is no run {line['from']!r}.{near(line['from'], comes_from)}")
    if found:
        return found
    for name in comes_from:
        way = [name]
        while (parent := comes_from[way[-1]]) is not None:
            if parent in way:
                first, *others = way[way.index(parent):]
                return [f"runs: {first} comes from {', which comes from '.join([*others, first])}, and that is a circle"]
            way.append(parent)
    return []


def _settings_of(part: dict, at: str) -> tuple[dict, list[str]]:
    """What the document, or a line of it, sets for a run, its dates read, and why they cannot be."""
    settings = {name: part[name] for name in ("boundaryData", "physics", "namelist") if name in part}
    if "levels" in part.get("domains", {}):
        settings["levels"] = int(part["domains"]["levels"])
    if "everyHours" in part.get("output", {}):
        settings["everyHours"] = int(part["output"]["everyHours"])
    found: list[str] = []
    if "period" in part:
        settings["period"], found = _period(part["period"])
    return settings, [f"{at}period{problem}" for problem in found]


def _read_in(part: dict, settings: dict) -> dict:
    """*part*, the document or a line of it, with its dates as *settings* read them, and without a server."""
    out = {word: value for word, value in part.items() if word != "server"}
    if "period" in settings:
        out["period"] = {word: value if word == "hours" else value.isoformat(timespec="minutes") for word, value in settings["period"].items()}
    return out


def _in_full(lines: list[dict], shared: dict, own: dict[str, dict]) -> dict[str, dict]:
    """The settings of each run by its name: what all share, then what the run it comes from changed, then its own."""
    full: dict[str, dict] = {}
    comes_from = {line["name"]: line.get("from") for line in lines}

    def settings(name: str) -> dict:
        if name not in full:
            parent = comes_from[name]
            full[name] = _changed(shared if parent is None else settings(parent), own[name])
        return full[name]

    return {name: settings(name) for name in comes_from}


def _changed(base: dict, change: dict) -> dict:
    """*base* with *change* over it. A length and an end say the same thing, so a run's own one takes the other's place."""
    out, own = _over(base, change), change.get("period", {})
    for said, before in (("hours", "end"), ("end", "hours")):
        if said in own:
            out["period"].pop(before, None)
    return out


def _over(base: dict, change: dict) -> dict:
    """*base* with the values of *change* in place of its own, a dict inside it word by word."""
    out = copy.deepcopy(base)
    for name, value in change.items():
        out[name] = _over(out[name], value) if isinstance(value, dict) and isinstance(out.get(name), dict) else copy.deepcopy(value)
    return out


# --- The dates ----------------------------------------------------------------------


def _period(given) -> tuple[dict, list[str]]:
    """``start``, and ``hours`` or ``end``, of a period typed in the document or brought as the one row of a table, and why
    it cannot be read, each with its place below ``period``."""
    if isinstance(given, pd.DataFrame):
        if len(given) != 1:
            return {}, [f": the table has {len(given) or 'no'} rows. It takes one, with start, and end or hours"]
        row = given.iloc[0]
        given = {name: row[name] for name in ("start", "end", "hours") if name in given.columns and not pd.isna(row[name])}
        if "end" in given:
            given.pop("hours", None)
        if "start" not in given or len(given) < 2:
            return {}, [f": the table has no {'start' if 'start' not in given else 'end and no hours'} in its row"]
    elif not isinstance(given, dict):
        return {}, [f": it takes start, and end or hours, or a table with them in one row, and not {type(given).__name__}"]
    period, found = {}, []
    for name in ("start", "end"):
        if name in given:
            period[name], problem = _time(given[name])
            found += [f".{name}: {problem}"] if problem else []
    if "hours" in given:
        try:
            period["hours"] = int(given["hours"])
            whole = period["hours"] == float(given["hours"])
        except (TypeError, ValueError, OverflowError):
            whole = False
        found += [] if whole else [f".hours: {given['hours']} is not a whole number"]
    return period, found


def _time(value) -> tuple[datetime | None, str | None]:
    """A time with its distance from GMT, or why it is none. One of a zone that puts its clock forward and back keeps the
    distance it has then, so that the hours from it are true ones."""
    if isinstance(value, str):
        try:
            time = datetime.fromisoformat(value.strip())
        except ValueError:
            return None, f"{value!r} is no time. Write it as 2030-01-31T00:00Z"
    elif isinstance(value, (datetime, pd.Timestamp)):
        time = pd.Timestamp(value).to_pydatetime(warn=False)
    else:
        return None, f"{value} is no time. Write it as 2030-01-31T00:00Z"
    if time.tzinfo is None:
        return None, f"{value} does not say how far its clock is from GMT. Write it as 2030-01-31T00:00Z, or 2030-01-31T01:00+01:00"
    return time.replace(tzinfo=timezone(time.utcoffset())), None


# --- The boxes ---------------------------------------------------------------------


def _boxes(domains: dict) -> tuple[list[list[float]], float, list[str]]:
    """The boxes and the cell of the first, typed in the document or brought by a layer, and why they cannot be used."""
    boxes, cell, found = domains["boxes"], None, []
    if not isinstance(boxes, list):
        boxes, cell, found = boxes_of(boxes)
    cell = domains.get("cellSize", cell)
    if not found:
        found = problems_of_boxes(boxes)
        if cell is not None and not cell >= FINEST:
            found.append(f"the column resolution gives a cell of {cell:g} m, and the smallest is {FINEST} m")
    problems = [f"domains.boxes: {problem}" for problem in found]
    if not found and cell is None:
        problems.append("domains: 'cellSize' is missing, and the boxes bring none in a column resolution")
    return boxes, cell, problems


# --- What no rule can say ------------------------------------------------------------


def _problems_of_run(settings: dict, domains: int) -> list[str]:
    """Why WRF would not run a run with *settings*."""
    physics, period = settings["physics"], settings.get("period", {})
    found = []
    fits = SURFACE_LAYERS[physics["boundaryLayer"]]
    if physics["surfaceLayer"] not in fits:
        found.append(f"WRF does not run {physics['boundaryLayer']} with the surface layer {physics['surfaceLayer']}. "
                     f"It runs with {' or '.join(fits)}")
    missing = [word for word, there in (("'start'", "start" in period), ("'hours' or 'end'", "hours" in period or "end" in period)) if not there]
    found += [f"period: {word} is missing" for word in missing] or _problems_of_dates(period)
    namelist = settings.get("namelist", {})
    found += [f"namelist: {problem}" for problem in problems_of(namelist, domains)]
    laid = {name: value for name, value in namelist.get("domains", {}).items() if name in LAID_BY}
    if not problems_of({"domains": laid}, domains):
        found += problems_of_levels(settings.get("levels", LEVELS), {**ALWAYS["domains"], **laid})
    return found


def _ends(period: dict) -> tuple[datetime, datetime]:
    start = period["start"]
    return start, period["end"].astimezone(start.tzinfo) if "end" in period else start + timedelta(hours=period["hours"])


def _problems_of_dates(period: dict) -> list[str]:
    try:
        start, end = (time.astimezone(timezone.utc) for time in _ends(period))
    except OverflowError:
        return ["period: it leaves the years 1 to 9999"]
    hours, longest = (end - start) / timedelta(hours=1), LAST_HOUR - start.hour % FORECAST_HOURS
    if hours <= 0:
        return ["period: the end is not after the start"]
    if hours > longest:
        return [f"period: {hours:g} hours are more than the {longest} that a forecast of boundary data has from {start:%H:%M} GMT on"]
    if start.hour % BOUNDARY_HOURS or start.minute or start.second:
        return [f"period: {start:%H:%M} GMT is not a time of the boundary data, which comes every {BOUNDARY_HOURS} hours"]
    if hours % BOUNDARY_HOURS:
        return [f"period: {hours:g} hours do not end on a time of the boundary data, which comes every {BOUNDARY_HOURS} hours"]
    return []


def _of_runs(problems: dict[str, list[str]]) -> list[str]:
    """A line for each problem, with the runs that have it."""
    having: dict[str, list[str]] = {}
    for name, found in problems.items():
        for problem in found:
            having.setdefault(problem, []).append(name)
    return [f"{'every run' if len(names) == len(problems) > 1 else ', '.join(names)}: {problem}" for problem, names in having.items()]


def _refuse(problems: list[str]) -> None:
    if problems:
        raise EnsembleRefused("\n".join(dict.fromkeys(problems)))


# --- What comes out ------------------------------------------------------------------


def _run(line: dict, settings: dict) -> Run:
    start, end = _ends(settings["period"])
    return Run(
        name=line["name"], parent=line.get("from"), start=start, end=end, boundary_data=settings["boundaryData"],
        physics={option: settings["physics"][option] for option in SCHEMES}, levels=settings.get("levels", LEVELS),
        every_hours=settings.get("everyHours", EVERY_HOURS), namelist=settings.get("namelist", {}), description=line.get("description"))


def row_of(run: Run) -> dict:
    """The run's row in the table ``runs``, under the document's own words."""
    return {
        "run": run.name, "from": run.parent, **run.physics, "start": run.start.isoformat(timespec="minutes"),
        "end": run.end.isoformat(timespec="minutes"), "hours": run.hours, "boundaryData": run.boundary_data, "levels": run.levels,
        "everyHours": run.every_hours, "namelist": json.dumps(run.namelist, ensure_ascii=False) if run.namelist else None,
        "description": run.description,
    }


def _summary(run: Run, domains) -> str:
    """``run.json``, which the run's script reads, and the script of every run that comes from it."""
    start, end = (f"{time:%Y-%m-%dT%H:%M}Z" for time in run.gmt)
    return json.dumps({
        "run": run.name, "from": run.parent, "start": start, "end": end, "hours": run.hours, "everyHours": run.every_hours,
        "boundaryData": run.boundary_data, "domains": [[d.e_we, d.e_sn] for d in domains], "physics": run.physics,
    }, indent=1, ensure_ascii=False) + "\n"


def named(runs: list[Run]) -> str:
    """The names of *runs*, and of many the first."""
    more = f" and {len(runs) - MOST_NAMED} more" if len(runs) > MOST_NAMED else ""
    return ", ".join(run.name for run in runs[:MOST_NAMED]) + more


def _printed(runs: list[Run], server: str) -> str:
    said = [f"{len(runs)} {'run' if len(runs) == 1 else 'runs'} set up: {named(runs)}. Nothing was started."]
    if waiting := [run for run in runs if run.boundary_data != "GFS"]:
        said.append(f"The script of a run prepares boundary data of GFS alone, and stops for {named(waiting)}.")
    unset = [run for run in runs if run.physics["boundaryLayer"] == "MYNN3" and run.physics["microphysics"] in NO_SNOW]
    if unset and not server:  # a server brings its own WRF
        said.append(f"WRF 4.8.1 can crash at random with MYNN3 and a microphysics that has no snow of its own: {named(unset)}. To fix it, add the line "
                    "sqs(k) = zero below sqi(k) = zero in its phys/MYNN-EDMF/WRF/module_bl_mynnedmf_driver.F90, and compile it again.")
    return "\n".join(said)
