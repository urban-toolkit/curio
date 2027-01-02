"""The door between the service and the queue. It takes three requests on its socket, a line each, and no other:

    submit <id>    hands the queue its own job for that run, on hold
    states         tells what the queue says of each job
    stop <id>      ends that run's job

It runs in the queue's container, under the number of the person whose runs they are. It cannot release a job: that person
does, with the command wrf. The answer is a line of JSON: {"jobs": [...]}, or {"refused": "<words>"}.
"""
import json
import os
import re
import socket
import subprocess
from pathlib import Path

PLACE = Path(os.environ["WRF_PLACE"])
SOCKET = PLACE / "door/door.sock"
JOB = "/setup/job.sh"
#: All that a job and the programs it starts find in their environment, beside what Slurm says of the job.
CLEAN = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(PLACE), "LANG": "C.UTF-8", "WRF_PLACE": str(PLACE)}
ID = re.compile(r"[0-9a-f]{16}")
#: The states of a job that has not ended, in Slurm's words.
LIVE = ("PENDING", "CONFIGURING", "RUNNING", "COMPLETING", "SUSPENDED")


def slurm(*words):
    done = subprocess.run(words, capture_output=True, text=True, timeout=60, env=CLEAN, cwd="/")
    if done.returncode:
        raise ValueError(f"{words[0]} ended with {done.returncode}: {done.stderr.strip()[-500:]}")
    return done.stdout


def states():
    """Each job of a run: its number, its run, its state, and why it waits or how it ended."""
    lines = slurm("squeue", "--noheader", "--states=all", "--format=%i|%j|%T|%r").splitlines()
    rows = (line.split("|", 3) for line in lines)
    return [{"job": int(number), "run": run, "state": state, "why": why} for number, run, state, why in rows if ID.fullmatch(run)]


def submit(run):
    """Hand over the job of *run*, on hold, unless the queue has one that has not ended."""
    folder = PLACE / "runs/shared" / run
    if folder.resolve() != folder or not folder.is_dir():
        raise ValueError(f"{folder} is no folder of a run")
    if not any(job["run"] == run and job["state"] in LIVE for job in states()):
        slurm("sbatch", "--hold", "--ntasks=8", "--time=2-00:00:00", "--no-requeue", "--output=job-%j.log", f"--job-name={run}",
              f"--chdir={folder}", JOB, run)


def stop(run):
    slurm("scancel", f"--name={run}")


def answer(line):
    """What the door says to one line. Each request has one way to be written."""
    verb, _, run = line.partition(" ")
    if verb in ("submit", "stop") and ID.fullmatch(run):
        submit(run) if verb == "submit" else stop(run)
    elif line != "states":
        raise ValueError("the door takes submit <id>, states and stop <id>")
    return {"jobs": states()}


def serve(visitor):
    visitor.settimeout(10)
    with visitor.makefile("rb") as lines:
        line = lines.readline(100).decode("ascii", "replace").rstrip("\n")
    try:
        said = answer(line)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        said = {"refused": str(error)}
    if line != "states" or "refused" in said:
        print(line, said.get("refused", "done"), flush=True)
    visitor.sendall(json.dumps(said).encode() + b"\n")


def main():
    SOCKET.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as door:
        door.bind(str(SOCKET))
        SOCKET.chmod(0o600)
        door.listen(8)
        while True:
            visitor, _ = door.accept()
            with visitor:
                try:
                    serve(visitor)
                except OSError as error:
                    print(f"a request was dropped: {error}", flush=True)


if __name__ == "__main__":
    main()
