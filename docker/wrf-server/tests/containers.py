"""Both containers of the server on this machine, as up.sh starts them, and the command wrf. It needs Docker, and a machine on
which no WRF server runs: a runner of GitHub's.

    containers.py containers  the whole trip of a run, and what neither container can do. In the place of WRF stands a
                              program that leaves its files, and nothing is downloaded
    containers.py model       WRF itself: three hours of weather, from the request to the small files
"""
import base64
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent
PLACE, MADE = Path.home() / "data/wrf", Path.home() / "stand-in"
SHARED = PLACE / "runs/shared"
ENV = {**os.environ, "WRF_PLACE": str(PLACE)}
wrong = []


def say(title):
    print(f"\n== {title}", flush=True)


def check(what, holds, told=""):
    print(("yes  " if holds else "NO   ") + what + ("" if holds or not told else f"\n     {str(told)[-1500:]}"), flush=True)
    if not holds:
        wrong.append(what)


def run(*words, **more):
    return subprocess.run([str(word) for word in words], capture_output=True, text=True, errors="replace", env={**ENV, **more})


def up(*options, **more):
    began = time.monotonic()
    done = run(SERVER / "up.sh", *options, **more)
    if done.returncode == 0:
        ENV.pop("WRF_PLACE", None)  # the folder is named at the first start alone
    print("".join(f"     | {line}\n" for line in (done.stdout + done.stderr).splitlines()[-6:]) + f"     up.sh took {time.monotonic() - began:.0f} s", flush=True)
    return done


def wrf(*words):
    return run(SERVER / "wrf", *words)


def until(what, seconds, holds):
    """Wait until *holds* gives something, and return it. A wait in vain shows what the queue and the service say."""
    end, told = time.monotonic() + seconds, None
    while time.monotonic() < end:
        if told := holds():
            break
        time.sleep(1)
    check(f"{what}, within {seconds} s", told)
    if not told:
        print(wrf().stdout, run("docker", "exec", "wrf-queue", "squeue", "--states=all", "--format=%i %j %T %r %V %S").stdout,
              run("docker", "exec", "wrf-queue", "tail", "-n", "40", "/var/log/slurm/slurmctld.log").stdout,
              *(run("docker", "logs", "--tail", "25", name).stdout for name in ("wrf-service", "wrf-queue")), sep="\n", flush=True)
    return told


def container(name):
    return run("docker", "inspect", "-f", "{{.Id}} {{.State.StartedAt}}", name).stdout


class Curio:
    """A Curio at the other end, which has the section that wrf key prints, and trusts that certificate alone."""

    def __init__(self, name):
        section = dict(line.split("=", 1) for line in wrf("key", name).stdout.splitlines() if "=" in line)
        self.port, self.key = int(section["port"]), section["key"]
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.tls.load_verify_locations(cadata=base64.b64decode(section["certificate"]))

    def request(self, method, path, body=None):
        connection = http.client.HTTPSConnection("localhost", self.port, timeout=30, context=self.tls)
        try:
            connection.request(method, path, body, {"Authorization": f"Bearer {self.key}"})
            answer = connection.getresponse()
            return answer.status, answer.read()
        except OSError as error:
            return None, error
        finally:
            connection.close()

    def ask(self, document, send=False, node="b" * 16):
        """The runs of an answer by their names, or what came in the place of one."""
        request = {"protocol": 1, "package": "curio.weather-simulations", "version": "1.0.0", "document": document, "send": send,
                   **({"asker": {"name": "ana", "dataflow": "a" * 16, "node": node}} if send else {})}
        status, body = self.request("POST", "/runs", json.dumps(request))
        return {one["name"]: one for one in json.loads(body)["runs"]} if status == 200 else f"{status}: {body}"


def document(*runs, boxes=((-45, -24.3, -42.9, -22.5),)):
    return {"period": {"start": "2022-03-31T00:00Z", "hours": 3}, "domains": {"boxes": [list(box) for box in boxes], "cellSize": 18000},
            "boundaryData": "GFS",
            "physics": {"microphysics": "Kessler", "cumulus": "Kain-Fritsch", "boundaryLayer": "MYNN3", "surfaceLayer": "MM5", "landSurface": "Noah-MP"},
            "runs": list(runs)}


def line(name, number=None, **more):
    return {"name": name, **({"namelist": {"dynamics": {"khdif": number}}} if number else {}), **more}


# --- The stand-in for the model -------------------------------------------------------------------


def stand_in():
    """The programs of WRF and WPS, the files that the model will copy, and a forecast that is here already."""
    program = (HERE / "stand_in_model.py").read_text()
    for path in ("WRF/main/real.exe", "WRF/main/wrf.exe", "WPS/geogrid.exe", "WPS/ungrib.exe", "WPS/metgrid.exe"):
        (MADE / path).parent.mkdir(parents=True, exist_ok=True)
        (MADE / path).write_text(program)
        (MADE / path).chmod(0o755)
    (MADE / "WRF/run").mkdir()
    (MADE / "WRF/run/LANDUSE.TBL").touch()
    (MADE / "made").mkdir()
    pace(1)
    (MADE / "made/run.json").write_text(json.dumps({"run": "made", "start": "2022-03-31T00:00Z", "hours": 3, "everyHours": 1, "domains": [[13, 12]]}))
    done = run("docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{MADE}/made:/made", "wrf-tests",
               "python3", "/checkout/tests/model_output.py", "/made", "/made/run.json")
    check("the model's output is made", len(list((MADE / "made").glob("*.nc"))) == 4, done.stderr)
    forecast = PLACE / "gfs/20220331"
    forecast.mkdir(parents=True)
    for hour in (0, 3):
        (forecast / f"gfs.t00z.pgrb2.0p25.f{hour:03d}").write_bytes(b"GRIB7777")


def pace(seconds):
    (MADE / "made/pace").write_text(str(seconds))


# --- What is checked ------------------------------------------------------------------------------


def set_up_by_hand():
    say("A folder that somebody has used by hand, and a queue that still runs in it")
    theirs = {"setup/up.sh": "echo", "bin/sbatch": "echo", "site.json": "{}", "runs/rio-2022/root/run.json": "{}"}
    for path, text in theirs.items():
        (PLACE / path).parent.mkdir(parents=True, exist_ok=True)
        (PLACE / path).write_text(text)
    run("docker", "tag", "wrf-tests", "wrf:4.8.1")
    run("docker", "run", "-d", "--name", "wrf", "wrf:4.8.1", "sleep", "3600")
    done = up("--name", "localhost", "--allow", "192.0.2.1")
    check("up.sh says what it is and how to take it away", done.returncode and "docker rm -f wrf && docker network rm wrf-inside" in done.stderr, done.stderr)
    check("and leaves it as it is", run("docker", "inspect", "-f", "{{.State.Running}}", "wrf").stdout == "true\n")
    run("docker", "rm", "-f", "wrf")
    run("docker", "image", "rm", "wrf:4.8.1")
    return theirs


def first_start():
    say("The first start")
    check("a start without a name is refused", up("--allow", "192.0.2.1").returncode != 0)
    done = up("--name", "localhost", "--allow", "192.0.2.1")
    check("up.sh starts both containers", done.returncode == 0, done.stderr)
    check("the private key and the Curios' keys are for their owner alone",
          all((PLACE / "secrets" / name).stat().st_mode & 0o077 == 0 for name in ("server.key", "keys")) and (PLACE / "secrets").stat().st_mode & 0o077 == 0)
    return Curio("dev.example.org")


def turned_away(curio):
    say("Who is answered")
    status, error = curio.request("POST", "/runs", "{}")
    check("an address that --allow does not name gets no answer", status is None, error)
    found = re.search(r"(\S+) was turned away", wrf().stdout)
    check("and wrf shows it", found, wrf().stdout)
    queue, service = container("wrf-queue"), container("wrf-service")
    check("up.sh --allow takes that address", up("--allow", found[1]).returncode == 0)
    check("the queue stayed as it was, and the service is a new one", container("wrf-queue") == queue and container("wrf-service") != service)
    check("now it is answered", isinstance(curio.ask(document(line("root"))), dict), curio.ask(document(line("root"))))
    key, curio.key = curio.key, "0" * 64
    check("with a wrong key it is not", curio.request("POST", "/runs", "{}")[0] == 401)
    curio.key = key
    said = curio.ask({**document(line("root")), "namelist": {"time_control": {"restart": True}}}, send=True)
    check("a setting that says what files a run writes is refused", "422" in said and "time_control" in said, said)


def reaches(name, to):
    """Whether a container gets a connection to an address and port."""
    host, _, port = to.partition("/")
    code = f"import socket; socket.create_connection(({host!r}, {port}), 4)"
    return run("docker", "exec", name, "python3", "-c", code).returncode == 0


def two_containers():
    say("The model's container reaches nothing, and the one on the network runs no model")
    own = [address for address in run("hostname", "-I").stdout.split() if ":" not in address]
    everywhere = ["1.1.1.1/443", *(f"{address}/{port}" for address in own for port in (22, 8443))]
    gateway = run("docker", "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Gateway}} {{end}}", "wrf-server_inside").stdout.split()
    everywhere += [f"{address}/{port}" for address in gateway if re.fullmatch(r"[\d.]+", address) for port in (22, 8443)]
    found = [to for to in everywhere if reaches("wrf-queue", to)]
    check(f"the queue reaches none of {len(everywhere)} addresses outside and on this machine", not found, found)
    check("the same look finds the way out of the service's container", reaches("wrf-service", "1.1.1.1/443") and reaches("wrf-service", f"{own[0]}/22"))
    check("neither finds the other by its name", not reaches("wrf-service", "queue/6817") and not reaches("wrf-queue", "service/8443"))
    programs = "for name in mpirun sbatch squeue scontrol gfortran; do command -v $name; done; ls -d /opt/W* /setup 2> /dev/null"
    check("the service has no model, no queue and no compiler", run("docker", "exec", "wrf-service", "sh", "-c", programs).stdout == "")
    check("the same look finds them in the queue", len(run("docker", "exec", "wrf-queue", "sh", "-c", programs).stdout.split()) == 8)
    for name in ("wrf-service", "wrf-queue"):
        check(f"{name} has no way to Docker", run("docker", "exec", name, "sh", "-c", "ls /var/run/docker.sock /run/docker.sock 2> /dev/null").stdout == "")
    owner = f"{os.getuid()}:{os.getgid()}"
    check("the service runs under its owner's number, and its own files cannot be changed",
          run("docker", "exec", "wrf-service", "sh", "-c", "echo $(id -u):$(id -g); touch /app/x /package/x /etc/x 2> /dev/null || echo no").stdout.split() == [owner, "no"])
    mine = run("docker", "exec", "--user", owner, "wrf-queue", "sh", "-c",
               f"for path in /setup/job.sh /setup/run_wrf.py {PLACE}/site.json {PLACE}/x {PLACE}/gfs/x {PLACE}/land/x /etc/slurm/slurm.conf; do (echo x >> $path) 2> /dev/null && echo $path; done; "
               f"ls {PLACE}; id -G").stdout.split()
    check("a job can change neither its script, nor site.json, nor the forecasts, and sees no secrets",
          mine == ["door", "gfs", "land", "runs", "site.json", str(os.getgid())], mine)
    runs_as = run("docker", "exec", "wrf-queue", "sh", "-c", "ps -o uid,args -C python3 | grep door.py").stdout
    check("the door runs under its owner's number", runs_as.split()[:1] == [str(os.getuid())], runs_as)


def door(words):
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(70)
        channel.connect(str(PLACE / "door/door.sock"))
        channel.sendall(words.encode() + b"\n")
        return json.loads(channel.makefile().readline())


def a_run(curio):
    say("A run, from its request to its end")
    ensemble = document(line("root"), line("bmj", physics={"cumulus": "BMJ"}, **{"from": "root"}))
    said = curio.ask(ensemble, send=True)
    check("both runs are new, and on hold", [(one["state"], one["new"]) for one in said.values()] == [("on hold", True)] * 2, said)
    check("asked again, they are not new", not any(one["new"] for one in curio.ask(ensemble, send=True).values()))
    root = said["root"]["id"]
    until("the queue holds their jobs", 40, lambda: [job["why"] for job in door("states")["jobs"]] == ["JobHeldUser"] * 2)
    others = (f"release {root}", f"submit {root} --hold", "submit ../../../etc", "states ", "", f"start {root}", f"stop {root};reboot")
    refused = [door(words) for words in others]
    check("the door takes no other request, and none that releases a job", all("refused" in one for one in refused), refused)
    check("and a run that it has a job for gets no second one", len(door(f"submit {root}")["jobs"]) == 2)
    time.sleep(5)
    check("nothing has started by itself", [job["state"] for job in door("states")["jobs"]] == ["PENDING"] * 2)

    check("no run starts without the land data", "get_data.sh" in wrf("start", "1").stderr)
    (PLACE / "land/ready").touch()
    (SHARED / root / "run_wrf.py").write_text("import pathlib; pathlib.Path('ran').touch()\n")
    (SHARED / root / "json.py").write_text("import pathlib; pathlib.Path('ran').touch()\n")
    done = wrf("start", "1", "2")
    check("wrf start says when each starts", done.stdout == " 1    root   starts now\n 2    bmj   starts after 1, and takes its weather data\n", done.stdout + done.stderr)
    until("the run is done", 180, lambda: (now := curio.ask(ensemble))["root"]["state"] == "done" and now["root"])
    log = wrf("log", "1").stdout
    check("a script in the folder of the run was not run", not (SHARED / root / "ran").exists() and "the run is whole" in log, log)
    until("so is the one after it", 180, lambda: curio.ask(ensemble)["bmj"]["state"] == "done")
    check("which took the weather data of the first", "taken from" in wrf("log", "2").stdout and "ungrib" in wrf("log", "2").stdout, wrf("log", "2").stdout)
    files = curio.ask(ensemble)["root"]["files"]
    whole = [hashlib.sha256(curio.request("GET", f"/files/{file['sha256']}")[1]).hexdigest() == file["sha256"] for file in files]
    check("its four small files come, each as its digest says", whole == [True] * 4 and [file["name"][:3] for file in files] == ["d01"] * 4, files)
    print(wrf().stdout)


LARGEST = """
import sys
sys.path.insert(0, "/checkout/tests")
from datetime import datetime
import model_output
for hour in (0, 1):
    model_output.write(f"/made/{hour}.nc", time=datetime(2022, 3, 31, hour), hour=hour, west=-60, south=-35, cell=9000, rows=479, columns=479, levels=10)
"""
READ = """
import runpy, sys
sys.argv[0] = "/app/hour.py"
runpy.run_path(sys.argv[0], run_name="__main__")
said = dict(line.split(":", 1) for line in open("/proc/self/status"))
print(*(int(said[peak].split()[0]) * 1024 // 10 ** 6 for peak in ("VmPeak", "VmHWM")))
"""


def the_largest_run():
    say("An hour of the largest domain that the server takes, in the service's own container")
    large = PLACE / "runs/large"
    large.mkdir()
    made = run("docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{large}:/made", "wrf-tests", "python3", "-c", LARGEST)
    began = time.monotonic()
    done = run("docker", "exec", "wrf-service", "python3", "-I", "-c", READ, large / "1.nc", large / "0.nc", 1, large / "small.tif")
    took, peaks = time.monotonic() - began, [int(one) for one in done.stdout.split()]
    print(f"     {took:.1f} s, and at most {peaks} MB of address space and of memory")
    check("it takes less than 80 % of the 1,200 MB that it may ask for, and of the 2,147 MB of the container",
          len(peaks) == 2 and peaks[0] < 0.8 * 1200 and peaks[1] < 0.8 * 2147, made.stderr + done.stdout + done.stderr)
    shutil.rmtree(large)


def job_of(run_id):
    """The newest job that the queue has of a run, or one without a number when it has none or does not answer."""
    try:
        jobs = door("states").get("jobs", ())
    except (OSError, ValueError):
        jobs = ()
    return max((job for job in jobs if job["run"] == run_id), key=lambda job: job["job"], default={"job": None, "state": None, "why": None})


def release(run_id):
    """Release the job of a run as wrf start does, without a word to the service. Returns the log that it writes."""
    job = job_of(run_id)["job"]
    run("docker", "exec", "--user", f"{os.getuid()}:{os.getgid()}", "wrf-queue", "scontrol", "release", job)
    return f"job-{job}.log"


def program_of_its_own(folder):
    """What a service that was taken over would lay beside the folder of a run, to have the queue run a program of its choice."""
    (folder / "geogrid.exe").write_text(f"#!/bin/sh\ntouch {folder}/ran\n")
    (folder / "geogrid.exe").chmod(0o755)
    (folder / "site.json").write_text(json.dumps({"wps": str(folder), "mpirun": [str(folder / "geogrid.exe")]}))


def a_link_in_the_folders_place(curio):
    say("A link in the place of a run's folder, put there between the handing over and the start")
    ensemble = document(line("root", 1))
    run_id, number = curio.ask(ensemble, send=True)["root"]["id"], 3
    until("the queue holds its job", 40, lambda: job_of(run_id)["why"] == "JobHeldUser")
    run("docker", "pause", "wrf-service")  # from here on this does what the service could do
    evil = PLACE / "runs/evil"
    (evil / "x/y").mkdir(parents=True)
    shutil.move(SHARED / run_id, evil / "x/y" / run_id)
    (SHARED / run_id).symlink_to(evil / "x/y" / run_id)
    program_of_its_own(evil)
    (PLACE / "gfs/20220331/00-3.ready").touch()
    check("the door does not hand such a folder over", "refused" in door(f"submit {run_id}"))
    log = release(run_id)
    until("its job ends", 30, lambda: job_of(run_id)["state"] == "FAILED")
    log = (evil / "x/y" / run_id / log).read_text()
    check("it stops at once, and runs nothing that lies behind the link", "and the folder of its run is" in log and not (evil / "ran").exists(), log)
    print("     |", log.strip())
    (SHARED / run_id).unlink()
    shutil.rmtree(evil)
    run("docker", "unpause", "wrf-service")
    check("the run can go", wrf("drop", number).returncode == 0, wrf("drop", number).stdout)


def a_folder_that_moves(curio):
    say("The folder of a run, moved away while its job waits for the forecast, with another in its place")
    ensemble = document(line("moved", 5))
    run_id = curio.ask(ensemble, send=True, node="f" * 16)["moved"]["id"]
    until("the queue holds its job", 40, lambda: job_of(run_id)["why"] == "JobHeldUser")
    number = re.search(r"(\d+)\s+moved", wrf().stdout)[1]
    run("docker", "pause", "wrf-service")
    runs, ready = PLACE / "runs", PLACE / "gfs/20220331/00-3.ready"
    ready.unlink()
    log = release(run_id)
    until("its job waits for the forecast", 30, lambda: (SHARED / run_id / log).exists() and "forecast: started" in (SHARED / run_id / log).read_text())
    (runs / "x/y").mkdir(parents=True)
    shutil.move(SHARED / run_id, runs / "x/y" / run_id)
    shutil.copytree(runs / "x/y" / run_id, SHARED / run_id)
    program_of_its_own(runs)
    ready.touch()
    until("its job ends", 30, lambda: job_of(run_id)["state"] == "FAILED")
    log = (runs / "x/y" / run_id / log).read_text()
    check("it stops before the script, and runs nothing that lies beside the folder", "and the folder of its run is" in log and not (runs / "ran").exists(), log)
    print("     |", log.strip().replace("\n", "\n     | "))
    shutil.rmtree(runs / "x")
    for name in ("geogrid.exe", "site.json"):
        (runs / name).unlink()
    run("docker", "unpause", "wrf-service")
    check("the run can go", wrf("drop", number).returncode == 0, wrf("drop", number).stdout)


def stopped_and_lost(curio):
    say("A run that is stopped, and one that the machine loses")
    pace(20)
    ensemble = document(line("slow", 2))
    slow = curio.ask(ensemble, send=True, node="c" * 16)["slow"]
    until("the queue holds its job", 40, lambda: any(job["run"] == slow["id"] for job in door("states")["jobs"]))
    number = re.search(r"(\d+)\s+slow", wrf().stdout)[1]
    check("it starts", wrf("start", number).returncode == 0)
    until("a first hour is there while it goes", 90, lambda: curio.ask(ensemble)["slow"]["files"])
    other = MADE / "changed.yml"  # by which the queue's container would be another
    other.write_text('services: { queue: { labels: { changed: "yes" } } }\n')
    check("an update that starts the queue anew is refused meanwhile", "A run goes" in up(COMPOSE_FILE=f"{ENV['COMPOSE_FILE']}:{other}").stderr)
    before = container("wrf-queue")
    check("and one that does not goes through", up().returncode == 0 and container("wrf-queue") == before)
    check("wrf stop stops it", "is stopped" in wrf("stop", number).stdout)
    now = curio.ask(ensemble)["slow"]
    check("its finished hours stay", now["state"] == "stopped" and now["files"], now)
    check("it starts again", wrf("start", number).returncode == 0)
    until("it goes again", 60, lambda: curio.ask(ensemble)["slow"]["step"] == "wrf")
    run("docker", "restart", "-t", "5", "wrf-queue")
    lost = until("a run that goes as its container is started anew is lost, and says so", 90, lambda: (now := curio.ask(ensemble)["slow"])["state"] == "failed" and now)
    check("in words", lost and "lost this run as its queue was started anew" in lost["says"], lost)
    pace(1)
    check("the same command starts it again", wrf("start", number).returncode == 0, wrf("start", number).stdout)
    until("and it gets to its end", 180, lambda: curio.ask(ensemble)["slow"]["state"] == "done")


def out_of_memory(curio):
    say("A run that asks for more memory than the model's container has")
    ensemble = document(line("greedy", 4))
    greedy = curio.ask(ensemble, send=True, node="e" * 16)["greedy"]["id"]
    until("the queue holds its job", 40, lambda: any(job["run"] == greedy for job in door("states")["jobs"]))
    number = re.search(r"(\d+)\s+greedy", wrf().stdout)[1]
    (MADE / "made/hungry").touch()
    check("it starts", wrf("start", number).returncode == 0)
    ended = until("it fails", 120, lambda: (now := curio.ask(ensemble)["greedy"])["state"] == "failed" and now)
    check("and says that it ran out of memory on the server", ended and ended["says"].startswith("It ran out of memory on localhost."), ended)
    print("     |", (ended or {"says": ""})["says"].replace("\n", "\n     | "))
    (MADE / "made/hungry").unlink()
    check("with less to ask for, it starts again", wrf("start", number).returncode == 0)
    until("and the queue, which outlived it, brings it to its end", 120, lambda: curio.ask(ensemble)["greedy"]["state"] == "done")


def controller(signal):
    """Send Slurm's controller a signal."""
    run("docker", "exec", "wrf-queue", "pkill", f"-{signal}", "slurmctld")


def a_queue_without_its_slurm(curio):
    say("Slurm's controller ends while a run goes, and then it hangs")
    pace(20)
    ensemble = document(line("goes", 6), line("held", 7))
    goes, held = (curio.ask(ensemble, send=True, node="9" * 16)[name]["id"] for name in ("goes", "held"))
    until("the queue holds their jobs", 40, lambda: job_of(goes)["why"] == job_of(held)["why"] == "JobHeldUser")
    number = re.search(r"(\d+)\s+goes", wrf().stdout)[1]
    check("one starts", wrf("start", number).returncode == 0)
    until("its first hour is there", 90, lambda: curio.ask(ensemble)["goes"]["files"])
    job = job_of(goes)
    controller("KILL")
    until("the controller that was killed is back, and the run goes on in the same job", 40, lambda: job["state"] == "RUNNING" and job_of(goes) == job)
    check("the other job is still on hold", job_of(held)["why"] == "JobHeldUser", job_of(held))
    until("the run gets to its end", 180, lambda: curio.ask(ensemble)["goes"]["state"] == "done")
    now = curio.ask(ensemble)
    check("with every hour, and the other run is on hold", len(now["goes"]["files"]) == 4 and now["held"]["state"] == "on hold", now)
    logs = run("docker", "logs", "wrf-queue")
    check("the container's log has what Slurm wrote", "slurmctld: " in logs.stdout + logs.stderr, (logs.stdout + logs.stderr)[-1000:])
    pace(1)

    before = container("wrf-queue")
    controller("STOP")
    check("up.sh starts a queue anew that runs and does not answer", up().returncode == 0 and container("wrf-queue") != before)
    until("which answers again, and has the other job on hold", 40, lambda: job_of(held)["why"] == "JobHeldUser")
    check("the other run can go", wrf("drop", re.search(r"(\d+)\s+held", wrf().stdout)[1]).returncode == 0)


def a_queue_that_cannot_start():
    say("Slurm cannot start")
    run("docker", "exec", "wrf-queue", "sh", "-c", "echo another > /var/spool/slurmctld/clustername")
    controller("KILL")
    done = up()
    check("up.sh says so, with the reason that Slurm gives", done.returncode and "CLUSTER NAME MISMATCH" in done.stdout, done.stdout + done.stderr)


def a_new_queue(curio):
    say("A queue that forgot its jobs")
    ensemble = document(line("waits", 3))
    waits = curio.ask(ensemble, send=True, node="d" * 16)["waits"]["id"]
    until("the queue holds its job", 40, lambda: any(job["run"] == waits for job in door("states")["jobs"]))
    run("docker", "rm", "-f", "wrf-queue")
    check("the service answers without the queue", curio.ask(ensemble)["waits"]["state"] == "on hold")
    until("and says that the queue is silent", 60, lambda: "The queue does not answer" in wrf().stdout)
    check("up.sh makes a new one", up().returncode == 0)
    until("which gets the run on hold again, by itself", 60, lambda: [(job["run"], job["why"]) for job in door("states")["jobs"]] == [(waits, "JobHeldUser")])
    check("the finished runs are still known", curio.ask(document(line("root")))["root"]["state"] == "done")


# --- WRF itself -----------------------------------------------------------------------------------

LOOK = """
import numpy, rasterio
from pathlib import Path
from rasterio.warp import transform_bounds
for path in sorted(Path("/small").glob("*.tif")):
    with rasterio.open(path) as small:
        bands = dict(zip(small.descriptions, small.read()))
        print(path.name, small.tags()["time"], small.width, small.height,
              " ".join(f"{name}={numpy.nanmin(band):.1f}..{numpy.nanmax(band):.1f}" for name, band in bands.items()))
        west, south, east, north = transform_bounds(small.crs, 4326, *small.bounds)
        assert -51 < west < east < -37 and -28.5 < south < north < -16, (west, south, east, north)
        assert numpy.nanmin(bands["rain"]) == 0 and numpy.nanmax(bands["rain"]) < 200
        assert -10 < numpy.nanmin(bands["temperature"]) < numpy.nanmax(bands["temperature"]) < 45
        assert -25 < numpy.nanmean(bands["temperature_500"]) < 5 and 0 <= numpy.nanmin(bands["humidity_850"]) and numpy.nanmax(bands["humidity_850"]) <= 100
        assert numpy.nanmax(abs(bands["wind_east_300"])) < 120 and numpy.isfinite(bands["temperature"]).all()
"""


def model():
    say("WRF itself: three hours over Rio de Janeiro")
    check("up.sh builds WRF, and starts both containers", up("--name", "localhost", "--allow", "172.16.0.0/12").returncode == 0)
    curio = Curio("dev.example.org")
    boxes = ((-49.7767, -27.6107, -38.2233, -17.0869), (-47.1509, -24.9376, -40.674, -20.2434), (-44.5835, -23.6053, -41.6076, -21.88))
    ensemble = document(line("test_3h"), boxes=boxes)
    said = curio.ask(ensemble, send=True)
    check("the run is on hold", isinstance(said, dict) and said["test_3h"]["state"] == "on hold", said)
    done = run(SERVER / "get_data.sh")
    check("get_data.sh brings the land data", done.returncode == 0, done.stderr)
    until("the queue holds its job", 60, lambda: door("states")["jobs"])
    print(wrf("show", "1").stdout)
    check("wrf start starts it", wrf("start", "1").returncode == 0)
    told, took = [], []

    def state():
        began = time.monotonic()
        now = curio.ask(ensemble)["test_3h"]
        if now["state"] == "running":
            took.append(time.monotonic() - began)
        if (now["state"], now["step"], now["done"]) not in told:
            told.append((now["state"], now["step"], now["done"]))
            print("    ", *told[-1], f"{now['left_s']} s left" if now["left_s"] is not None else "", flush=True)
        return now["state"] in ("done", "failed", "stopped") and now

    ended = until("the run ends", 60 * 60, state)
    check(f"each of {len(took)} asks was answered within two seconds while the model ran, {max(took, default=0):.2f} s at most", took and max(took) < 2)
    print(wrf("log", "1").stdout)
    check("it is done, with the files of four hours and three domains", ended and ended["state"] == "done" and len(ended["files"]) == 12, ended)
    small = MADE / "small"
    small.mkdir(parents=True)
    for file in ended["files"] if ended else ():
        (small / file["name"].replace("/", "_")).write_bytes(curio.request("GET", f"/files/{file['sha256']}")[1])
    look = run("docker", "run", "--rm", "--network", "none", "-v", f"{small}:/small:ro", "wrf-tests", "python3", "-c", LOOK)
    print(look.stdout)
    check("their values are weather, and lie where the boxes are", look.returncode == 0 and look.stdout.count("\n") == 12, look.stderr)
    print(run("du", "-sh", *PLACE.glob("runs/shared/*"), PLACE / "results", PLACE / "gfs").stdout, run("docker", "stats", "--no-stream").stdout)


def main(what):
    if what == "model":
        ENV["COMPOSE_FILE"] = str(SERVER / "docker-compose.yml")
        model()
    else:
        ENV.update(WRF_MODEL="tools", STAND_IN=str(MADE), COMPOSE_FILE=f"{SERVER / 'docker-compose.yml'}:{HERE / 'stand-in.yml'}")
        stand_in()
        theirs = set_up_by_hand()
        curio = first_start()
        turned_away(curio)
        two_containers()
        the_largest_run()
        a_run(curio)
        a_link_in_the_folders_place(curio)
        a_folder_that_moves(curio)
        stopped_and_lost(curio)
        out_of_memory(curio)
        a_queue_without_its_slurm(curio)
        a_new_queue(curio)
        a_queue_that_cannot_start()
        check("the folder that was named at the first start is the only one", not (Path.home() / "wrf").exists())
        check("what was in the folder before is as it was", all((PLACE / path).read_text() == text for path, text in theirs.items()))
    if wrong:
        print(wrf().stdout, *(run("docker", "logs", "--tail", "40", name).stdout for name in ("wrf-service", "wrf-queue")), sep="\n")
    sys.exit("\nWrong: " + "; ".join(wrong) if wrong else print("\nEverything holds."))


if __name__ == "__main__":
    main(sys.argv[1])
