#!/usr/bin/env python3
#SBATCH --hold
#SBATCH --ntasks=8
#SBATCH --time=24:00:00
#SBATCH --no-requeue
#SBATCH --output=job-%j.log
#PBS -h
#PBS -j oe
#BSUB -H
#$ -h
#$ -cwd
#$ -j y
"""One run of WRF, in the run's own folder: its land and weather data first, then the model.

A queue starts it, and the lines above put it on hold there until a person releases it. Hand it over from the run's
folder, PLACE/runs/ENSEMBLE/RUN, which holds run.json, namelist.wps and namelist.input beside this file:

    sbatch run_wrf.py                      Slurm
    qsub run_wrf.py                        PBS
    bsub < run_wrf.py                      LSF, which may leave those lines unread without the <
    qsub -S /usr/bin/python3 run_wrf.py    Grid Engine, which starts a script in a shell otherwise

What the run it comes from has prepared already is not prepared again. What differs from one cluster to another stands
in PLACE/site.json. Here are its lines with what each is when it is left out:

    {"wrf": "/opt/WRF", "wps": "/opt/WPS", "land": "PLACE/land/WPS_GEOG",
     "boundaryData": {"GFS": "PLACE/gfs/%Y%m%d/gfs.t%Hz.pgrb2.0p25.f{hour:03d}"},
     "mpirun": ["mpirun", "-np", "8"]}

It needs Python 3.6 and nothing beside it.
"""
import itertools
import json
import os
import re
import resource
import string
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Where each kind of queue says the number of the job and how many processes it has: Slurm, PBS, LSF, Grid Engine.
QUEUES = (("SLURM_JOB_ID", "SLURM_NTASKS"), ("PBS_JOBID", "PBS_NP"), ("LSB_JOBID", "LSB_DJOB_NUMPROC"), ("JOB_ID", "NSLOTS"))
# The programs of the preparation, in order, and what each leaves, which a run that comes from this one can take.
LEAVES = {name: [files, name + ".log", name + ".out"]
          for name, files in (("geogrid", "geo_em.d*"), ("ungrib", "FILE:*"), ("metgrid", "met_em.d*"))}
PREPARED = "Successful completion of"
EVERY = 3  # hours from one time of the boundary data to the next
BEGINS = 6  # hours from one forecast of GFS to the next


def say(text):
    print("{:%m-%d %H:%M:%S}Z {}".format(datetime.now(timezone.utc), text), flush=True)


def stop(text):
    say(text)
    sys.exit(1)


def remove(path):
    if path.is_symlink() or path.exists():
        path.unlink()


def link(target, name):
    name.parent.mkdir(parents=True, exist_ok=True)
    remove(name)
    name.symlink_to(target)


def text_of(path):
    return path.read_text(errors="replace") if path.exists() else ""


def program(name, command, log, done):
    """Run a program, and stop unless it or its log says the words that it ends with when all went well."""
    say("{}: started".format(name))
    began, out = time.monotonic(), Path(name + ".out")
    with out.open("w") as said:
        try:
            code = subprocess.run([str(word) for word in command], stdout=said, stderr=subprocess.STDOUT).returncode
        except OSError as error:
            stop("{}: {}".format(name, error))
    texts = [text_of(Path(log)), text_of(out)]
    if not any(done in text for text in texts):
        last = next((text for text in texts if text.strip()), "nothing")
        stop("{}: failed with code {}. Its last lines:\n{}".format(name, code, "\n".join(last.splitlines()[-25:])))
    say("{}: done in {:.1f} minutes".format(name, (time.monotonic() - began) / 60))


# --- What is left to do ---------------------------------------------------------------


def settings_of(folder):
    """What decides which steps two runs share: the domains, and the dates with the source of the boundary data, which no
    settings file names."""
    run = json.loads((folder / "run.json").read_text())
    land = re.search(r"&geogrid\b.*?\n/", (folder / "namelist.wps").read_text(), re.S).group()
    return {"land": [run["domains"], land], "weather": [run["start"], run["end"], run["boundaryData"]]}


def steps_left(run, parent, ready):
    """The programs that *run* still has to run, and those whose output it takes from *parent*, the run it comes from.
    Both are given by their ``settings_of``, a first run with None for a parent. *ready* are the programs that came to
    their end there."""
    land = parent is not None and run["land"] == parent["land"]
    weather = parent is not None and run["weather"] == parent["weather"]
    same = {"geogrid": land, "ungrib": weather, "metgrid": land and weather}
    takes = [name for name in LEAVES if same[name] and name in ready]
    return [] if "metgrid" in takes else [name for name in LEAVES if name not in takes], takes


def finished(folder):
    """The programs of the preparation that came to their end in *folder*, or whose output it took from a run where they did."""
    return [name for name in LEAVES if any(PREPARED in text_of(folder / (name + ending)) for ending in (".log", ".out"))]


def taken_from(here, run):
    """The programs left to run, once what the run this one comes from has prepared alike is linked here."""
    parent = here.parent / run["from"] if run["from"] else None
    if parent is None or not (parent / "run.json").exists():
        return list(LEAVES)
    left, takes = steps_left(settings_of(here), settings_of(parent), finished(parent))
    for name in takes:
        for file in sorted(file for pattern in LEAVES[name] for file in parent.glob(pattern)):
            link(file, here / file.name)
    say("taken from {}: {}".format(run["from"], ", ".join(takes) or "nothing, since its data is another or not prepared yet"))
    return left


# --- The preparation ------------------------------------------------------------------


def times(run, every):
    """The run's first hour in GMT, and every *every* hours from it to its end."""
    start = datetime.strptime(run["start"], "%Y-%m-%dT%H:%MZ")
    return [start + timedelta(hours=hour) for hour in range(0, run["hours"] + 1, every)]


def boundary_files(pattern, run):
    """The files of the forecast that the run begins with, or that began right before it."""
    start = times(run, EVERY)[0]
    first = start.hour % BEGINS
    began = start - timedelta(hours=first)
    return [Path(began.strftime(pattern).format(hour=first + hour)) for hour in range(0, run["hours"] + 1, EVERY)]


def prepare(here, run, site, steps):
    wps = Path(site["wps"])
    if "ungrib" in steps:
        if run["boundaryData"] != "GFS":
            stop("this script prepares boundary data of GFS alone, and the run asks for {}".format(run["boundaryData"]))
        files = boundary_files(site["boundaryData"]["GFS"], run)
        missing = [file for file in files if not file.exists()]
        if missing:
            stop("{} of the {} files of boundary data are not there, the first {}. Bring them, then hand the run over again".format(
                len(missing), len(files), missing[0]))
        for old in list(here.glob("GRIBFILE.*")):
            old.unlink()
        for file, ending in zip(files, itertools.product(string.ascii_uppercase, repeat=3)):
            link(file, here / ("GRIBFILE." + "".join(ending)))
        link(wps / "ungrib/Variable_Tables/Vtable.GFS", here / "Vtable")
    link(Path(site["land"]), here / "WPS_GEOG")
    link(wps / "geogrid/GEOGRID.TBL.ARW", here / "geogrid/GEOGRID.TBL")
    link(wps / "metgrid/METGRID.TBL.ARW", here / "metgrid/METGRID.TBL")
    for name in steps:
        for old in [file for pattern in LEAVES[name] for file in here.glob(pattern)]:
            old.unlink()  # a link among them leads to another run's file, which the program would write into
        program(name, [wps / (name + ".exe")], name + ".log", PREPARED)


def prepared_files(here, run):
    """The prepared data of a run: a file for each domain and each time of the boundary data."""
    return [here / "met_em.d{:02d}.{:%Y-%m-%d_%H:%M:%S}.nc".format(domain, hour)
            for domain in range(1, run["domains"] + 1) for hour in times(run, EVERY)]


def correct_levels(file, settings):
    """real.exe stops when the settings name another number of levels than the prepared data has."""
    try:
        header = subprocess.run(["ncdump", "-h", str(file)], stdout=subprocess.PIPE, universal_newlines=True).stdout
    except OSError:
        header = ""
    found = re.search(r"num_metgrid_levels = (\d+)", header)
    if found is None:
        say("levels: ncdump does not say how many the data has, so the settings keep their number")
        return
    text = settings.read_text()
    corrected = re.sub(r"(num_metgrid_levels\s*=\s*)\d+", r"\g<1>" + found.group(1), text)
    say("levels: the data has {}{}".format(found.group(1), "" if corrected == text else ", and the settings now say so"))
    settings.write_text(corrected)


# --- The model ------------------------------------------------------------------------


def output_files(here, run):
    """The files the model leaves: one for each domain and each hour it writes."""
    return [here / "{}_d{:02d}_{:%Y-%m-%d_%H:%M:%S}.nc".format(run["run"], domain, hour)
            for domain in range(1, run["domains"] + 1) for hour in times(run, run["everyHours"])]


def model(here, wrf, mpirun, name, done):
    log = here / "rsl.error.0000"
    remove(log)
    program(name, mpirun + [wrf / "main" / (name + ".exe")], str(log), done)
    if log.exists():
        log.rename(here / (name + ".log"))


def main():
    job, tasks = next(((os.environ[job], os.environ.get(tasks)) for job, tasks in QUEUES if os.environ.get(job)), (None, None))
    if job is None:
        stop("A queue starts this script, and not a person: hand it over from the run's folder, with sbatch run_wrf.py on Slurm")
    here = Path(os.environ.get("PBS_O_WORKDIR") or os.getcwd())
    os.chdir(str(here))
    if not (here / "run.json").exists():
        stop("There is no run.json in {}: hand the script over from the run's folder".format(here))
    run, place = json.loads((here / "run.json").read_text()), here.parents[2]
    site = {"wrf": "/opt/WRF", "wps": "/opt/WPS", "land": str(place / "land/WPS_GEOG"),
            "boundaryData": {"GFS": str(place / "gfs/%Y%m%d/gfs.t%Hz.pgrb2.0p25.f{hour:03d}")},
            "mpirun": ["mpirun"] + (["-np", tasks] if tasks else [])}
    if (place / "site.json").exists():
        site.update(json.loads((place / "site.json").read_text()))
    say("job {}: {}/{}, {} hours from {}, {}".format(job, here.parent.name, run["run"], run["hours"], run["start"],
                                              ", ".join(run["physics"].values())))
    try:  # WRF needs all the stack that it may have
        hard = resource.getrlimit(resource.RLIMIT_STACK)[1]
        resource.setrlimit(resource.RLIMIT_STACK, (hard, hard))
    except (OSError, ValueError):
        say("the stack keeps its limit")

    prepare(here, run, site, taken_from(here, run))
    missing = [file.name for file in prepared_files(here, run) if not file.exists()]
    if missing:
        stop("the preparation left out {} files, the first {}".format(len(missing), missing[0]))
    correct_levels(prepared_files(here, run)[0], here / "namelist.input")

    wrf = Path(site["wrf"])
    for file in (wrf / "run").iterdir():  # the tables of the model
        if file.name != "namelist.input" and file.suffix != ".exe" and not file.name.startswith(("met_em", "wrf", "rsl")):
            link(file, here / file.name)
    model(here, wrf, site["mpirun"], "real", "SUCCESS COMPLETE REAL_EM INIT")
    model(here, wrf, site["mpirun"], "wrf", "SUCCESS COMPLETE WRF")

    files = output_files(here, run)
    missing = [file.name for file in files if not file.exists()]
    if missing:
        stop("the model left out {} of its {} files, the first {}".format(len(missing), len(files), missing[0]))
    say("the run is whole: {} files, {:.2f} GB".format(len(files), sum(file.stat().st_size for file in files) / 1e9))


if __name__ == "__main__":
    main()
