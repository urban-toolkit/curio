"""The runs of an ensemble on a server: how far each one is, and what it has finished, for maps and charts.

``curio_load_runs`` gives a folder with ``answer.json``, what the server says of
each run, ``document.json``, the ensemble that it was asked about, and the files
of each run, ``<its id>/d<domain>/<hour in GMT>.tif``. The answer says nothing of
a run's settings, its dates or its boxes: ``wrf_settings`` reads them from the
document, as it does for WRF Settings.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from wrf_settings.ensemble import Run, named, read, row_of

from .hours import by_variable

__all__: list[str] = []

#: The states of a run that is on the server, in the order that they are counted in, with the words for one run and for several.
COUNTED = {
    "done": ("is done", "are done"), "running": ("is running", "are running"), "waits its turn": ("waits its turn", "wait their turn"),
    "on hold": ("is on hold", "are on hold"), "failed": ("failed", "failed"), "stopped": ("was stopped", "were stopped"),
}
#: The variables that do not go under a value.
LOWEST = {"rain": 0, "humidity_850": 0, "humidity_700": 0}


class RunsNotRead(ValueError):
    """Why nothing can be made of what the server sent, or of what was asked for."""


def runs_of(folder, *, domain="finest", inner_box=False, output_file):
    """How far each run of an ensemble is on its server, and the hours that it has finished, for maps and charts.

    *folder* is what ``curio_load_runs`` gives. *domain* is the domain of the
    model to hand on: ``finest``, or its number, which is 1 for the first box.
    With *inner_box* it is cut to the innermost one, where the model puts it.
    *output_file* is ``curio_output_file``.

    Returns a dict. ``runs`` is a table with a row for each run: ``run``,
    ``from``, ``state``, ``hours``, such as "31 of 48", ``says``, what there is to
    say of it, and then its own settings. ``fields`` is a list with a dict for
    each run, as Ensemble Map and Ensemble Over Time read them: ``about``, the
    run's row, ``variables``, a table with the unit and the lowest value of each,
    and for a run with a finished hour a raster under the name of each variable. A
    band is one hour, with the ``run`` and its ``time`` in its tags.
    """
    folder = Path(folder)
    answer, document = (json.loads((folder / f"{name}.json").read_text(encoding="utf-8")) for name in ("answer", "document"))
    ensemble = read(document)
    number = _number(domain, len(ensemble.domains))
    told = {one["name"]: one for one in answer["runs"]}
    said = [(run, told.get(run.name, {"state": "unknown"})) for run in ensemble.runs]

    rows, rasters = [], []
    for run, one in said:
        hours = _hours(folder, one, number)
        rows.append(_row(run, one))
        rasters.append(by_variable(hours, run.name, ensemble.clock, ensemble.domains[-1].outline if inner_box else None, output_file) if hours else {})
    print(_printed(said, answer.get("server")))
    units = {name: raster.units[0] for held in rasters for name, raster in held.items()}
    variables = pd.DataFrame([{"variable": name, "unit": unit, "lowest": LOWEST.get(name)} for name, unit in units.items()])
    return {"runs": pd.DataFrame(rows), "fields": [
        {"about": _about(row), **({"variables": variables} if units else {}), **held} for row, held in zip(rows, rasters)]}


def _number(domain, domains: int) -> int:
    """The number of the domain that *domain* asks for, of as many as there are."""
    numbers = [str(number) for number in range(1, domains + 1)]
    if str(domain) not in ("finest", *numbers):
        raise RunsNotRead(f"These runs have no domain {domain}. Take {', '.join(numbers)} or finest.")
    return domains if domain == "finest" else int(domain)


def _hours(folder: Path, one: dict, number: int) -> dict[datetime, Path]:
    """The files of the finished hours of a run in the domain *number*, by their time and in its order."""
    found = {}
    for file in one.get("files") or []:
        place, _, hour = file["name"].partition("/")
        if place == f"d{number:02d}":
            path = folder / one["id"] / file["name"]
            if not path.is_file():
                raise RunsNotRead(f"The server's answer names {file['name']} of {one['name']}, and that file did not come with it. Run this node again.")
            found[datetime.strptime(hour, "%Y%m%dT%H%MZ.tif").replace(tzinfo=timezone.utc)] = path
    return dict(sorted(found.items()))


def _row(run: Run, one: dict) -> dict:
    """A run's row: how far it is, by what the server says of it, *one*, and then its own settings. A cell with nothing to say is blank."""
    row = {"run": run.name, "from": run.parent or "", "state": one["state"], "hours": f"{one.get('done') or 0} of {one.get('hours') or run.hours}",
           "says": one.get("says") or _words(one) or ""}
    return {**row, **{word: value for word, value in row_of(run).items() if word not in row}}


def _about(row: dict) -> dict:
    """A run's row for what is drawn of it, where the last lines of a model that stopped would be too many."""
    return {**row, "says": "".join(row["says"].splitlines()[:1])}


def _words(one: dict) -> str | None:
    """What there is to say of a run of which the server says nothing itself."""
    if one["state"] == "unknown":
        return "the server does not have it"
    if one["state"] == "on hold":
        return "waits for its start"
    if one["state"] != "running":
        return None
    if one.get("left_s") is None:
        return f"now at {one['step']}" if one.get("step") else None
    minutes = round(one["left_s"] / 60)
    if one["left_s"] < 60:
        return "less than a minute left"
    return f"about {minutes} {'minute' if minutes == 1 else 'minutes'} left" if minutes < 90 else f"about {round(minutes / 60)} hours left"


def _printed(said: list[tuple[Run, dict]], server: str | None) -> str:
    """Which runs are new on the server, how far those are that were there, of which none begins again, and how many it does not have."""
    new, others = [run for run, one in said if one.get("new")], [one for _run, one in said if not one.get("new")]
    states, lines = Counter(one["state"] for one in others), []
    counts = [(states[state], words) for state, words in COUNTED.items() if states[state]]
    if new:
        lines.append(f"{_many(len(new), 'run is', 'runs are')} new{f' on {server}, and on hold there' if server else ', and on hold'}: {named(new)}.")
        if [number for number, _words in counts] == [1]:
            lines.append(f"The other one was not restarted: it {counts[0][1][0]}.")
        elif counts:
            lines.append(f"The others were not restarted: {', '.join(_many(number, *words) for number, words in counts)}.")
    elif counts:
        (number, (one, several)), *more = counts
        counted = [_many(number, f"run {one}", f"runs {several}"), *(_many(number, *words) for number, words in more)]
        lines.append(f"Nothing was restarted{f' on {server}' if server else ''}: {', '.join(counted)}.")
    if states["unknown"]:
        why = {one.get("says") for one in others if one["state"] == "unknown"}
        lines.append(" ".join([f"{_many(states['unknown'], 'run is', 'runs are')} not on {server or 'the server'}.", *(why if len(why) == 1 and None not in why else [])]))
    return "\n".join(lines)


def _many(number: int, one: str, several: str) -> str:
    return f"{number} {one if number == 1 else several}"
