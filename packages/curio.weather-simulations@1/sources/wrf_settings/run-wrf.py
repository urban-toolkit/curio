#!/usr/bin/env python3
#SBATCH --ignore-pbs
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

PLACE is three folders above the run. A queue that names it in the variable WRF_PLACE has the script stop unless the
run lies just there, with every link followed.

What this run, or the one it comes from, has prepared already is not prepared again: prepared.json in a run's folder
says what lies ready there, and for which settings. What differs from one cluster to another stands in PLACE/site.json.
Here are its lines with what each is when it is left out:

    {"wrf": "/opt/WRF", "wps": "/opt/WPS", "land": "PLACE/land/WPS_GEOG",
     "boundaryData": {"GFS": "PLACE/gfs/%Y%m%d/gfs.t%Hz.pgrb2.0p25.f{hour:03d}"},
     "mpirun": ["mpirun", "-np", "{processes}"]}

It needs Python 3.6 and nothing beside it.
"""
import itertools
import json
import os
import re
import resource
import shutil
import string
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Where each kind of queue says the number of the job and how many processes it has: Slurm, PBS, LSF, Grid Engine.
QUEUES = (("SLURM_JOB_ID", "SLURM_NTASKS"), ("PBS_JOBID", "PBS_NP"), ("LSB_JOBID", "LSB_DJOB_NUMPROC"), ("JOB_ID", "NSLOTS"))
PREPARED = "Successful completion of"
RECORD = "prepared.json"
EVERY = 3  # hours from one time of the boundary data to the next
BEGINS = 6  # hours from one forecast of GFS to the next
POINTS = 10  # the fewest points of a domain, each way, that WRF gives a process
# The words of a log whose process broke off: of WRF, WPS, the compilers GNU and Intel, mpirun and srun. Not those of a
# process that the others took along, which was ended by SIGTERM.
BROKE = re.compile(r"FATAL|ERROR:|SIG(?!TERM)[A-Z]{3}|signal \d|forrtl: (?!error \(78\))|runtime error|srun: error")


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


def read(file, done):
    """Of a log: whether it has the words of a good end, whether those of a process that broke off, and its last lines."""
    text = text_of(file)
    return done in text, BROKE.search(text) is not None, "\n".join(text.splitlines()[-25:])


def program(name, command, logs, done):
    """Run a program, and stop unless it or one of its logs says the words that it ends with when all went well."""
    say("{}: started".format(name))
    for log in list(Path().glob(logs)):  # of an earlier start, which may have ended well
        remove(log)
    began, out = time.monotonic(), Path(name + ".out")
    with out.open("w") as said:
        try:
            code = subprocess.run([str(word) for word in command], stdout=said, stderr=subprocess.STDOUT).returncode
        except OSError as error:
            stop("{}: {}".format(name, error))
    texts = [(file.name,) + read(file, done) for file in sorted(Path().glob(logs)) + [out]]
    if not any(well for _file, well, _broke, _last in texts):
        # Each process of the model has a log, and the first one's just ends when another process broke off.
        told = [one for one in texts if one[2]] + [one for one in texts if one[3].strip()] + [(out.name, False, False, "nothing")]
        stop("{}: failed with code {}. The last lines of {}:\n{}".format(name, code, told[0][0], told[0][3]))
    say("{}: done in {:.1f} minutes".format(name, (time.monotonic() - began) / 60))


# --- What is left to do ---------------------------------------------------------------


def times(run, every):
    """The run's first hour in GMT, and every *every* hours from it to its end."""
    start = datetime.strptime(run["start"], "%Y-%m-%dT%H:%MZ")
    return [start + timedelta(hours=hour) for hour in range(0, run["hours"] + 1, every)]


def files_of(run):
    """The files that each program of the preparation leaves for a run, the programs in order."""
    domains, hours = range(1, len(run["domains"]) + 1), times(run, EVERY)
    return {
        "geogrid": ["geo_em.d{:02d}.nc".format(domain) for domain in domains],
        "ungrib": ["FILE:{:%Y-%m-%d_%H}".format(hour) for hour in hours],
        "metgrid": ["met_em.d{:02d}.{:%Y-%m-%d_%H:%M:%S}.nc".format(domain, hour) for domain in domains for hour in hours],
    }


def asks_of(folder, run):
    """What a run asks of each program: the domains, with the lines that place them on the land, and the dates with the
    source of the boundary data, which no settings file names."""
    land = [run["domains"], re.search(r"&geogrid\b.*?\n/", (folder / "namelist.wps").read_text(), re.S).group()]
    weather = [run["start"], run["end"], run["boundaryData"]]
    return {"geogrid": land, "ungrib": weather, "metgrid": land + weather}


def ready(folder, asks, files):
    """The programs whose files all lie ready in a run's folder, made for just what is asked."""
    made = json.loads(text_of(folder / RECORD) or "{}")
    return [name for name in files if made.get(name) == asks[name] and all((folder / file).exists() for file in files[name])]


def write_down(folder, asks, have):
    """Say in a run's folder what lies ready there, in one move, as another run may be reading it."""
    new = folder / (RECORD + ".new")
    new.write_text(json.dumps({name: asks[name] for name in have}, indent=1))
    new.replace(folder / RECORD)


def steps_left(have):
    """The programs that a run still has to run."""
    return [] if "metgrid" in have else [name for name in ("geogrid", "ungrib", "metgrid") if name not in have]


def take(parent, here, asks, files, names):
    """Take what lies ready of the programs *names* with the run that this one comes from, and say of which. A file gets a
    second name here, by which it stays when the other run makes its own anew, or is copied from another disk."""
    takes = [name for name in ready(parent, asks, files) if name in names]
    # What lies here for other settings changes file by file: no run that comes from this one may take it meanwhile.
    write_down(here, asks, [name for name in ready(here, asks, files) if name not in names])
    try:
        for file in [file for name in takes for file in files[name]]:
            remove(here / file)
            try:
                os.link(str(parent / file), str(here / file))
            except OSError:
                shutil.copy(str(parent / file), str(here / file))
    except OSError:
        return []
    return [name for name in ready(parent, asks, files) if name in takes]  # without what it began to make anew meanwhile


# --- The preparation ------------------------------------------------------------------


def boundary_files(pattern, run):
    """The files of the forecast that the run begins with, or that began right before it."""
    start = times(run, EVERY)[0]
    first = start.hour % BEGINS
    began = start - timedelta(hours=first)
    return [Path(began.strftime(pattern).format(hour=first + hour)) for hour in range(0, run["hours"] + 1, EVERY)]


def link_boundary_data(here, run, site):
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


def prepare(here, run, site):
    """Bring the land and the weather into the run's folder: what lies ready stays or is taken, and the rest is made."""
    wps, asks, files = Path(site["wps"]), asks_of(here, run), files_of(run)
    have = ready(here, asks, files)
    if have:
        say("ready from before: {}. Delete {} to have it made or taken anew".format(", ".join(have), RECORD))
    if run["from"] and steps_left(have):
        takes = take(here.parent / run["from"], here, asks, files, steps_left(have))
        say("taken from {}: {}".format(run["from"], ", ".join(takes) or "nothing, since its data is another or not prepared yet"))
        have += takes
    write_down(here, asks, have)
    steps = steps_left(have)
    if "ungrib" in steps:
        link_boundary_data(here, run, site)
        link(wps / "ungrib/Variable_Tables/Vtable.GFS", here / "Vtable")
    link(Path(site["land"]), here / "WPS_GEOG")
    link(wps / "geogrid/GEOGRID.TBL.ARW", here / "geogrid/GEOGRID.TBL")
    link(wps / "metgrid/METGRID.TBL.ARW", here / "metgrid/METGRID.TBL")
    for name in steps:
        for file in files[name]:
            remove(here / file)  # it can be another run's too, and the program would write into it
        program(name, [wps / (name + ".exe")], name + ".log", PREPARED)
        missing = [file for file in files[name] if not (here / file).exists()]
        if missing:
            stop("{} left out {} of its {} files, the first {}".format(name, len(missing), len(files[name]), missing[0]))
        have.append(name)
        write_down(here, asks, have)
    return here / files["metgrid"][0]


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
            for domain in range(1, len(run["domains"]) + 1) for hour in times(run, run["everyHours"])]


def mesh(processes):
    """How WRF lays processes over a domain, west to east and south to north: as near to a square as their number goes."""
    sides = [(east, processes // east) for east in range(1, processes + 1) if processes % east == 0]
    return min(sides, key=lambda side: abs(side[0] - side[1]))


def most_processes(run, tasks):
    """The most of a job's processes that WRF takes for the run's domains."""
    for processes in range(tasks, 1, -1):
        east, north = mesh(processes)
        if all(e_we // east >= POINTS and e_sn // north >= POINTS for e_we, e_sn in run["domains"]):
            return processes
    return 1


def command_of(mpirun, run, tasks, settings):
    """The command that starts a program of the model, with the number of its processes where the site says {processes}."""
    mpirun = mpirun.split() if isinstance(mpirun, str) else [str(word) for word in mpirun]
    if not any("{processes}" in word for word in mpirun):
        return mpirun
    if tasks is None:
        stop("The queue does not say how many processes the job has: write a number for {processes} in site.json's mpirun")
    own = re.search(r"^\s*nproc_[xy]\s*=", settings, re.M)  # the run's settings lay them in a way of their own
    processes = tasks if own else most_processes(run, tasks)
    if processes < tasks:
        say("processes: {} of the job's {}, as WRF gives each one {} points of every domain at least, both ways".format(
            processes, tasks, POINTS))
    return [word.replace("{processes}", str(processes)) for word in mpirun]


def model(here, wrf, mpirun, name, done):
    log = here / "rsl.error.0000"
    program(name, mpirun + [wrf / "main" / (name + ".exe")], "rsl.error.[0-9][0-9][0-9][0-9]", done)
    if log.exists():
        log.rename(here / (name + ".log"))


def main():
    job, tasks = next(((os.environ[job], os.environ.get(tasks)) for job, tasks in QUEUES if os.environ.get(job)), (None, None))
    if job is None:
        stop("A queue starts this script, and not a person: hand it over from the run's folder, with sbatch run_wrf.py on Slurm")
    here = Path(os.environ.get("PBS_O_WORKDIR") or os.getcwd())
    place = Path(os.environ["WRF_PLACE"]).resolve() if os.environ.get("WRF_PLACE") else None
    if place:  # asked before anything in the folder is read, which others may write
        here = here.resolve()
        if here.parent.parent != (place / "runs").resolve():
            stop("{} is not a run's folder: with WRF_PLACE set, one lies two folders deep in {}".format(here, place / "runs"))
    os.chdir(str(here))
    if not (here / "run.json").exists():
        stop("There is no run.json in {}: hand the script over from the run's folder".format(here))
    run, place = json.loads((here / "run.json").read_text()), place or here.parents[2]
    site = {"wrf": "/opt/WRF", "wps": "/opt/WPS", "land": str(place / "land/WPS_GEOG"),
            "boundaryData": {"GFS": str(place / "gfs/%Y%m%d/gfs.t%Hz.pgrb2.0p25.f{hour:03d}")},
            "mpirun": ["mpirun"] + (["-np", "{processes}"] if tasks else [])}
    if (place / "site.json").exists():
        site.update(json.loads((place / "site.json").read_text()))
    say("job {}: {}/{}, {} hours from {}, {}".format(job, here.parent.name, run["run"], run["hours"], run["start"],
                                              ", ".join(run["physics"].values())))
    try:  # WRF needs all the stack that it may have
        hard = resource.getrlimit(resource.RLIMIT_STACK)[1]
        resource.setrlimit(resource.RLIMIT_STACK, (hard, hard))
    except (OSError, ValueError):
        say("the stack keeps its limit")

    wrf, settings = Path(site["wrf"]), here / "namelist.input"
    mpirun = command_of(site["mpirun"], run, int(tasks) if tasks else None, settings.read_text())
    correct_levels(prepare(here, run, site), settings)
    for file in (wrf / "run").iterdir():  # the tables of the model, and nothing that a run there has left
        if file.suffix != ".exe" and not file.name.startswith(("namelist", "met_em", "wrf", "rsl")):
            link(file, here / file.name)
    model(here, wrf, mpirun, "real", "SUCCESS COMPLETE REAL_EM INIT")
    files = output_files(here, run)
    before = {file: file.stat().st_mtime_ns for file in files if file.exists()}  # of an earlier start
    model(here, wrf, mpirun, "wrf", "SUCCESS COMPLETE WRF")

    missing = [file.name for file in files if not file.exists() or file.stat().st_mtime_ns == before.get(file)]
    if missing:
        stop("the model left out {} of its {} files, the first {}".format(len(missing), len(files), missing[0]))
    say("the run is whole: {} files, {:.2f} GB".format(len(files), sum(file.stat().st_size for file in files) / 1e9))


if __name__ == "__main__":
    main()
