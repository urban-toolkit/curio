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

__all__ = ["runs_of"]

#: The states that a count of runs has another word for.
COUNTED = {"waits its turn": "waiting", "unknown": "not there"}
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
    on_it = [name for name, one in told.items() if one["state"] == "running"]

    rows, rasters = [], []
    for run in ensemble.runs:
        one = told.get(run.name, {"state": "unknown"})
        hours = _hours(folder, one, number)
        rows.append(_row(run, one, on_it))
        rasters.append(by_variable(hours, run.name, ensemble.clock, ensemble.domains[-1].outline if inner_box else None, output_file) if hours else {})
    print(_printed(ensemble.runs, told, answer.get("server")))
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


def _row(run: Run, one: dict, on_it: list[str]) -> dict:
    """A run's row: how far it is, by what the server says of it, *one*, and then its own settings."""
    row = {"run": run.name, "from": run.parent, "state": one["state"], "hours": f"{one.get('done') or 0} of {one.get('hours') or run.hours}",
           "says": one.get("says") or _words(one, on_it)}
    return {**row, **{word: value for word, value in row_of(run).items() if word not in row}}


def _about(row: dict) -> dict:
    """A run's row for what is drawn of it, where the last lines of a model that stopped would be too many."""
    return {**row, "says": row["says"] and row["says"].splitlines()[0]}


def _words(one: dict, on_it: list[str]) -> str | None:
    """What there is to say of a run that the server says nothing of, while the runs *on_it* are running."""
    state, left = one["state"], one.get("left_s")
    if state == "unknown":
        return "the server does not have it"
    if state == "on hold":
        return "waits for its start"
    if state == "waits its turn" and on_it:
        return f"starts after {on_it[0]}"
    if state == "running" and left is not None:
        return f"about {_long(left)} left"
    return f"now at {one['step']}" if state == "running" and one.get("step") else None


def _long(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 2:
        return "a minute"
    return f"{minutes} minutes" if minutes < 120 else f"{round(minutes / 60)} hours"


def _printed(runs: list[Run], told: dict[str, dict], server: str | None) -> str:
    """The runs that are new on the server, and how many of the others are how far."""
    new = [run for run in runs if told.get(run.name, {}).get("new")]
    states = Counter(told.get(run.name, {}).get("state", "unknown") for run in runs if run not in new)
    said = []
    if new:
        where = f" on {server}, and on hold there" if server else ", and on hold"
        said.append(f"{'1 run is' if len(new) == 1 else f'{len(new)} runs are'} new{where}: {named(new)}.")
    if states:
        counts = ", ".join(f"{count} {COUNTED.get(state, state)}" for state, count in states.items())
        said.append(f"{'The others' if new else f'On {server}' if server else 'The runs'}: {counts}.")
    return "\n".join(said)
