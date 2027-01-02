"""One run as the two files that WRF is set by: ``namelist.wps`` for its preparation, ``namelist.input`` for the model.

What they say for every run is what ProWis writes for its own, and what the
five options write is of WRF 4.8.1: a newer WRF changes the tables here, and no
document. ``settings.json`` beside this file holds every setting that version
lists for itself, by which a document's ``namelist`` is checked.
"""
from __future__ import annotations

import copy
import json
from difflib import get_close_matches
from fractions import Fraction
from pathlib import Path

from .domains import RATIO, middle

__all__: list[str] = []

#: ``{section: {setting: [kind, how many values]}}``, the version's own list: ``one`` value, one
#: for each of the ``domains``, or a ``list``.
KNOWN: dict[str, dict[str, list[str]]] = json.loads(
    Path(__file__).with_name("settings.json").read_text(encoding="utf-8"))["settings"]

#: What each scheme writes into ``physics``, by the option it is a choice of.
SCHEMES = {
    "microphysics": {
        "Kessler": {"mp_physics": 1}, "WSM3": {"mp_physics": 3}, "Eta (Ferrier)": {"mp_physics": 5},
        "WSM6": {"mp_physics": 6}, "Goddard": {"mp_physics": 7}, "Thompson": {"mp_physics": 8},
    },
    "cumulus": {
        "Kain-Fritsch": {"cu_physics": 1}, "BMJ": {"cu_physics": 2}, "Grell-Freitas": {"cu_physics": 3},
        "Grell-3D": {"cu_physics": 5}, "Grell-Devenyi": {"cu_physics": 93},
    },
    "boundaryLayer": {
        "MYNN3": {"bl_pbl_physics": 5, "bl_mynn_closure": 3.0}, "YSU": {"bl_pbl_physics": 1},
        "MYJ": {"bl_pbl_physics": 2}, "MRF": {"bl_pbl_physics": 99}, "BouLac": {"bl_pbl_physics": 8},
    },
    "surfaceLayer": {
        "MM5": {"sf_sfclay_physics": 1}, "MM5 Old": {"sf_sfclay_physics": 91}, "Janjic": {"sf_sfclay_physics": 2},
    },
    # WRF stops when the 5-layer soil comes with fractional sea ice.
    "landSurface": {
        "Noah-MP": {"sf_surface_physics": 4, "fractional_seaice": 1},
        "5-layer": {"sf_surface_physics": 1, "fractional_seaice": 0},
    },
}
#: The microphysics that have no snow of their own. WRF 4.8.1 reads it all the same in the code of MYNN, from memory that
#: nothing has set, and crashes at random, unless a line is added to that code (the README).
NO_SNOW = ("Kessler", "WSM3", "Eta (Ferrier)")
#: The surface layers that WRF runs each boundary layer with (``phys/module_physics_init.F``).
SURFACE_LAYERS = {
    "MYNN3": ("MM5", "MM5 Old", "Janjic"), "YSU": ("MM5", "MM5 Old"), "MRF": ("MM5", "MM5 Old"),
    "BouLac": ("MM5", "MM5 Old", "Janjic"), "MYJ": ("Janjic",),
}
#: How far apart the times of the boundary data are, in hours, the last one of a forecast, and how far apart forecasts begin.
BOUNDARY_HOURS = 3
LAST_HOUR = 384
FORECAST_HOURS = 6

#: What ``namelist.input`` says for every run. A document's ``namelist`` changes any of it.
ALWAYS = {
    "time_control": {
        "interval_seconds": BOUNDARY_HOURS * 3600, "input_from_file": True, "frames_per_outfile": 1,
        "adjust_output_times": True,  # a file has the name of its hour, also when no step of the model ends on that hour
        "restart": False,
        "restart_interval": 7200, "io_form_history": 2, "io_form_restart": 2, "io_form_input": 2, "io_form_boundary": 2,
    },
    "domains": {
        "dzstretch_s": 1.1, "p_top_requested": 5000, "num_metgrid_levels": 34, "num_metgrid_soil_levels": 4,
        "feedback": 1, "smooth_option": 0,
    },
    "physics": {
        "physics_suite": "CONUS", "ra_lw_physics": 1, "ra_sw_physics": 1, "radt": 30, "bldt": 0, "cudt": 5, "icloud": 1,
        "num_land_cat": 21, "sf_urban_physics": 0,
    },
    "fdda": {},
    "dynamics": {
        "hybrid_opt": 2, "w_damping": 0, "diff_opt": 2, "km_opt": 4, "diff_6th_opt": 0, "diff_6th_factor": 0.12,
        "base_temp": 290.0, "damp_opt": 3, "zdamp": 5000.0, "dampcoef": 0.2, "khdif": 0, "kvdif": 0,
        "non_hydrostatic": True, "moist_adv_opt": 1, "scalar_adv_opt": 1, "gwd_opt": [1, 0, 0],
    },
    "bdy_control": {"spec_bdy_width": 5, "specified": [True, False, False]},
    "grib2": {},
    "namelist_quilt": {"nio_tasks_per_group": 0, "nio_groups": 1},
}

_UNITS = ("year", "month", "day", "hour", "minute", "second")
#: The settings that another word of the document writes, by that word.
SAID_BY = {
    "period": [*(f"run_{unit}s" for unit in _UNITS[2:]), *(f"{end}_{unit}" for end in ("start", "end") for unit in _UNITS)],
    "domains.boxes": ["max_dom", "grid_id", "parent_id", "parent_grid_ratio", "i_parent_start", "j_parent_start", "e_we", "e_sn"],
    "domains.cellSize": ["dx", "dy"],
    "domains.levels": ["e_vert"],
    "output.everyHours": ["history_interval", *(f"history_interval_{unit}" for unit in "dhms")],
    "physics.microphysics": ["mp_physics"],
    "physics.cumulus": ["cu_physics"],
    "physics.boundaryLayer": ["bl_pbl_physics", "bl_mynn_closure"],
    "physics.surfaceLayer": ["sf_sfclay_physics"],
    "physics.landSurface": ["sf_surface_physics"],
}
_SAID_BY = {setting: word for word, settings in SAID_BY.items() for setting in settings}
#: The settings that stay as they are, and why.
FIXED = {
    **dict.fromkeys(
        ["frames_per_outfile", "adjust_output_times", "history_outname", "io_form_history", "nocolons",
         *(name for name in KNOWN["time_control"] if name.startswith(("history_begin", "history_end")))],
        "it says how the output files are written, and the nodes that read them count on a whole file for each hour"),
    "interval_seconds": f"the boundary data comes every {BOUNDARY_HOURS} hours",
    "num_metgrid_levels": "the run's script reads it from the boundary data",
}
_KINDS = {"integer": "a whole number", "real": "a number", "logical": "true or false", "character": "a text"}


def near(word: str, words) -> str:
    """" Did you mean <one of *words*>?" for the one nearest to *word*, else nothing."""
    found = get_close_matches(str(word), [str(other) for other in words], 1, 0.6)
    return f" Did you mean {found[0]}?" if found else ""


def _fits(value, kind: str) -> bool:
    if kind == "logical":
        return isinstance(value, bool)
    if kind == "character":
        return isinstance(value, str) and value.isprintable()
    numbers = int if kind == "integer" else (int, float)
    return isinstance(value, numbers) and not isinstance(value, bool)


def problems_of(namelist: dict, domains: int) -> list[str]:
    """Why WRF, or a run of this package, would not take the settings of a document's *namelist*."""
    found = []
    for section, settings in namelist.items():
        known = KNOWN[section]
        for name, value in settings.items():
            if name in _SAID_BY:
                found.append(f"{name} is written by {_SAID_BY[name]}. Say it there")
            elif name in FIXED:
                found.append(f"{name} cannot be changed: {FIXED[name]}")
            elif name not in known:
                other = next((s for s in KNOWN if name in KNOWN[s]), None)
                found.append(f"WRF has no setting {name!r} in {section}." + (f" It is in {other}" if other else near(name, known)))
            else:
                found += _value_problem(name, value, *known[name], domains)
    return found


def _value_problem(name: str, value, kind: str, count: str, domains: int) -> list[str]:
    values = value if isinstance(value, list) else [value]
    if not values or not all(_fits(one, kind) for one in values):
        return [f"{name} takes {_KINDS[kind]}, and not {json.dumps(value, ensure_ascii=False)}"]
    if count == "one" and isinstance(value, list):
        return [f"{name} takes one value, and not a list"]
    if count == "domains" and isinstance(value, list) and len(value) != domains:
        return [f"{name} takes one value for all the domains, or one for each of the {domains}, and not {len(value)}"]
    return []


def settings_files(run, domains) -> dict[str, str]:
    """The texts of both files of *run* (``ensemble.Run``) on *domains* (``domains.Domain``), by name."""
    return {"namelist.wps": _text(_preparation(run, domains)), "namelist.input": _text(_model(run, domains))}


def _nesting(domains) -> dict:
    """How the domains lie in each other, as both files say it."""
    return {
        "parent_id": [d.parent for d in domains], "parent_grid_ratio": [1 if d.number == 1 else RATIO for d in domains],
        "i_parent_start": [d.i_parent_start for d in domains], "j_parent_start": [d.j_parent_start for d in domains],
        "e_we": [d.e_we for d in domains], "e_sn": [d.e_sn for d in domains],
    }


def _number(value):
    """A cell's size as WRF's files have it: 18000 and not 18000.0."""
    return int(value) if float(value).is_integer() else float(value)


def _preparation(run, domains) -> dict:
    count, first = len(domains), domains[0]
    (lon, lat), (start, end) = middle(first.outline), run.gmt
    return {
        "share": {
            "wrf_core": "ARW", "max_dom": count, "start_date": [f"{start:%Y-%m-%d_%H:%M:%S}"] * count,
            "end_date": [f"{end:%Y-%m-%d_%H:%M:%S}"] * count, "interval_seconds": BOUNDARY_HOURS * 3600, "io_form_geogrid": 2,
            "debug_level": 0,
        },
        # The script links WPS_GEOG in the run's folder to the cluster's own, so that no file here names a cluster.
        "geogrid": {
            **_nesting(domains), "geog_data_res": ["30s"] * count, "dx": _number(first.resolution), "dy": _number(first.resolution),
            "map_proj": "mercator", "ref_lat": lat, "ref_lon": lon, "truelat1": lat, "truelat2": 0, "stand_lon": lon,
            "geog_data_path": "./WPS_GEOG", "opt_geogrid_tbl_path": "./geogrid", "ref_x": first.e_we / 2, "ref_y": first.e_sn / 2,
        },
        "ungrib": {"out_format": "WPS", "prefix": "FILE"},
        "metgrid": {"fg_name": "FILE", "io_form_metgrid": 2, "opt_metgrid_tbl_path": "./metgrid"},
    }


def _time_step(cell: float) -> dict:
    """The longest step that WRF takes for a coarsest cell of *cell* m, 6 s for each km, in whole seconds, or in hundredths
    below one. WRF stops at more, and works it out in single precision, so a step that is not just 6 s keeps below it."""
    most = Fraction(str(_number(cell))) * 6 / 1000
    if most.denominator > 1:
        most *= 1 - Fraction(1, 10 ** 6)
    whole, parts = (int(most), 0) if most >= 1 else (0, int(most * 100))
    return {"time_step": whole, "time_step_fract_num": parts, "time_step_fract_den": 100 if parts else 1}


def _model(run, domains) -> dict:
    count, cell = len(domains), domains[0].resolution
    start, end = run.gmt
    said = {
        "time_control": {
            "run_days": 0, "run_hours": run.hours, "run_minutes": 0, "run_seconds": 0,
            **{f"{which}_{unit}": getattr(time, unit) for which, time in (("start", start), ("end", end)) for unit in _UNITS[:4]},
            "history_interval": 60 * run.every_hours, "history_outname": f"{run.name}_d<domain>_<date>.nc",
        },
        "domains": {
            **_time_step(cell), "max_dom": count, "e_vert": run.levels, "dx": _number(cell), "dy": _number(cell),
            "grid_id": [d.number for d in domains], "parent_time_step_ratio": [1 if d.number == 1 else RATIO for d in domains],
            **_nesting(domains),
        },
        "physics": {name: value for option, scheme in run.physics.items() for name, value in SCHEMES[option][scheme].items()},
    }
    own = copy.deepcopy(run.namelist)
    if "time_step" in own.get("domains", {}):  # a run's own time step, without what is left of the other
        own["domains"] = {"time_step_fract_num": 0, "time_step_fract_den": 1, **own["domains"]}
    out: dict[str, dict] = {}
    for part in (ALWAYS, said, own):
        for section, settings in part.items():
            out.setdefault(section, {}).update(settings)
    return {section: {name: _by_domain(section, name, value, count) for name, value in settings.items()}
            for section, settings in out.items()}


def _by_domain(section: str, name: str, value, count: int):
    """*value* as WRF takes the setting: one for each domain where it asks for that. It divides ``dx`` and ``dy`` itself."""
    if name in ("dx", "dy") or KNOWN.get(section, {}).get(name, ("", "one"))[1] != "domains":
        return value
    return value[:count] if isinstance(value, list) else [value] * count


def _text(namelist: dict) -> str:
    def one(value) -> str:
        if isinstance(value, bool):
            return ".true." if value else ".false."
        return "'" + value.replace("'", "''") + "'" if isinstance(value, str) else str(value)

    lines = []
    for section, settings in namelist.items():
        lines.append(f"&{section}")
        for name, value in settings.items():
            lines.append(f" {name:<24}= {', '.join(one(v) for v in (value if isinstance(value, list) else [value]))},")
        lines.append("/\n")
    return "\n".join(lines)
