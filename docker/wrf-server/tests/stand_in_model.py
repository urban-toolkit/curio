#!/usr/bin/env python3
"""Stands in for the programs of WRF and WPS in the queue's container, each by the name that it is started under.

It reads and leaves the files that they do. Most are empty. The model's output is copied from files that model_output.py made
beforehand, one hour after another, as many seconds apart as the file /opt/made/pace says. With a file /opt/made/hungry the
model asks for 10 GB of memory first.
"""
import json
import os
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

MADE = Path("/opt/made")
program = Path(sys.argv[0]).stem
run = json.loads(Path("run.json").read_text())
start = datetime.strptime(run["start"], "%Y-%m-%dT%H:%MZ")
domains = range(1, len(run["domains"]) + 1)


def times(every):
    return [start + timedelta(hours=hour) for hour in range(0, run["hours"] + 1, every)]


if program in ("geogrid", "ungrib", "metgrid"):
    if program == "ungrib" and not all(Path(f"GRIBFILE.AA{letter}").read_bytes().endswith(b"7777") for letter in "AB"):
        sys.exit("the forecast is not whole")
    for file in {"geogrid": [f"geo_em.d{domain:02d}.nc" for domain in domains], "ungrib": [f"FILE:{one:%Y-%m-%d_%H}" for one in times(3)],
                 "metgrid": [f"met_em.d{domain:02d}.{one:%Y-%m-%d_%H:%M:%S}.nc" for domain in domains for one in times(3)]}[program]:
        Path(file).touch()
    print(f"Successful completion of {program}.")
elif int(os.environ["OMPI_COMM_WORLD_RANK"]) == 0:  # real.exe and wrf.exe are started on several processes
    log = Path("rsl.error.0000")
    if program == "wrf":
        held = [b"x" * 2 ** 30 for _ in range(10)] if (MADE / "hungry").exists() else []
        for one in times(run["everyHours"]):
            for domain in domains:
                shutil.copyfile(MADE / f"made_d{domain:02d}_{one:%Y-%m-%d_%H:%M:%S}.nc", f"{run['run']}_d{domain:02d}_{one:%Y-%m-%d_%H:%M:%S}.nc")
            time.sleep(float((MADE / "pace").read_text()))
        del held
    log.write_text("SUCCESS COMPLETE WRF\n" if program == "wrf" else "SUCCESS COMPLETE REAL_EM INIT\n")
