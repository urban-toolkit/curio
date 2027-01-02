"""Curio's own code against the real server on this machine: the file of servers, the ask, the downloads, the folder of a node, and
the node's result. In the place of WRF stands the program of the tests. It needs what containers.py does, and Curio's libraries.

    seam.py
"""
import base64
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import containers as c

ROOT = c.SERVER.parents[1]
here = Path(tempfile.mkdtemp())
(here / "run").mkdir()
sys.path[:0] = [str(ROOT), str(ROOT / "packages/curio.weather-simulations@1/sources")]
os.environ.update(CURIO_STATE_DIR=str(here / "state"), CURIO_RUN_SERVERS_FILE=str(here / "servers"))

c.ENV.update(WRF_MODEL="tools", STAND_IN=str(c.MADE), COMPOSE_FILE=f"{c.SERVER / 'docker-compose.yml'}:{c.HERE / 'stand-in.yml'}")
c.stand_in()
c.turned_away(c.first_start())
(c.PLACE / "land/ready").touch()
(here / "servers").write_text(c.wrf("key", "curio.your-uni.edu").stdout)
(here / "servers").chmod(0o600)

from utk_curio.backend import config  # noqa: E402
from utk_curio.backend.app.execution import run_servers  # noqa: E402
from utk_curio.common import server_runs  # noqa: E402
from utk_curio.sandbox.util import staging  # noqa: E402
from utk_curio.sandbox.util.loaded_runs import make_load_runs  # noqa: E402
from wrf_runs import runs_of  # noqa: E402
from wrf_settings import set_up  # noqa: E402

c.say("Curio's own code against the server")
c.check("Curio reads the section that wrf key prints", list(config.RUN_SERVERS) == ["localhost"], config.RUN_SERVERS)
made = set_up({**c.document(c.line("root"), c.line("bmj", physics={"cumulus": "BMJ"}, **{"from": "root"})), "server": " https://LocalHost/ "})
setup = json.loads(json.dumps({"server": made["server"], "ensemble": made["ensemble"]}))
code = (ROOT / "packages/curio.weather-simulations@1/sources/wrf-runs.py").read_text().replace("[!! domain !!]", "'finest'").replace("[!! inner_box !!]", "False")
manifest = json.loads((ROOT / "packages/curio.weather-simulations@1/manifest.json").read_text())
NAME, PACKAGE = "1767380000000_0123abcd", {"package": manifest["id"], "version": manifest["version"]}
who = run_servers.asked_by(SimpleNamespace(username="ana"), "a dataflow", "a node")


def bring(sends=False):
    """What the backend hands a node that runs, and the runs of its answer by their names."""
    got = run_servers.bring(code, lambda circle: (NAME, setup), **PACKAGE, asker=who if sends else None, unsent=None if sends else "Only its owner sends.")
    runs = next(iter(got.handed.values()))["answer"]["runs"] if got.handed else []
    return got, {run["name"]: run for run in runs}


def seen(sends=False):
    return run_servers.seen(code, {"path": NAME, "dataType": "dict"}, None, {}, sends=sends, within=2.0)


def words(server, document, **more):
    """What a person reads when the server gives no runs."""
    run_servers._silent.clear()
    try:
        return f"an answer: {run_servers.ask(server, document, **PACKAGE, **more)}"
    except run_servers.NoAnswer as none:
        return str(none)


got, runs = bring()
c.check("who does not send is told so, and nothing is added",
        [(run["state"], run["says"]) for run in runs.values()] == [("unknown", "Only its owner sends.")] * 2 and "There are no runs" in c.wrf().stdout, (got, c.wrf().stdout))
c.check("to who may send, such a node is out of date, and to the others it is not", seen(True) != seen(True) and seen() == seen() == got.stamps, (seen(), got.stamps))
got, runs = bring(True)
c.check("sent, both runs are new and on hold", [(run["state"], run["new"], run["from"]) for run in runs.values()] == [("on hold", True, None), ("on hold", True, "root")], got)
c.check("sent again, neither is new, and the node is up to date", not any(run["new"] for run in bring(True)[1].values()) and seen(True) == got.stamps, (seen(True), got.stamps))
c.until("the queue holds their jobs", 40, lambda: [job["why"] for job in c.door("states")["jobs"]] == ["JobHeldUser"] * 2)
c.check("wrf shows who asks", "ana, curio.your-uni.edu" in c.wrf().stdout, c.wrf().stdout)
c.pace(15)  # a minute for each run, so that Curio sees it go on
c.wrf("start", "1", "2")
c.until("once started, the node is out of date", 30, lambda: seen(True) != got.stamps and bring()[1]["root"]["state"] == "running")
waiting = bring()[1]["bmj"]
c.check("the second run waits its turn, and says after which", (waiting["state"], waiting["says"]) == ("waits its turn", "starts after root"), waiting)
c.until("the first hours come while the model goes on", 90, lambda: 0 < bring()[1]["root"]["done"] < 3)
(here / "early").mkdir()
got, runs = bring()
early = runs_of(make_load_runs(staging.stage_server_runs(server_runs.handed(json.loads(json.dumps(got.handed))), here / "early"))(setup), output_file=lambda name: str(here / f"early-{name}"))
c.check("and the node shows them",
        early["runs"]["hours"].tolist() == [f"{runs['root']['done']} of 3", "0 of 3"] and early["fields"][0]["rain"].count == len(runs["root"]["files"]) and "rain" not in early["fields"][1],
        (early["runs"], runs))
c.until("the first run is done", 180, lambda: bring()[1]["root"]["state"] == "done")
c.until("and the second", 180, lambda: bring()[1]["bmj"]["state"] == "done")
got, runs = bring()
files = [file for run in runs.values() for file in run["files"]]
c.check("their eight files are in Curio's store, each as its digest says",
        len(files) == 8 and all(hashlib.sha256(server_runs.file_at(file["sha256"]).read_bytes()).hexdigest() == file["sha256"] for file in files), runs)
c.check("the node is up to date with them", seen() == seen(True) == got.stamps, (seen(), got.stamps))

folders = staging.stage_server_runs(server_runs.handed(json.loads(json.dumps(got.handed))), here / "run")
out = runs_of(make_load_runs(folders)(setup), domain="finest", inner_box=False, output_file=lambda name: str(here / name))
table = out["runs"][["run", "from", "state", "hours"]].astype(object).where(out["runs"][["run", "from", "state", "hours"]].notna(), None).values.tolist()
c.check("the node's table has both runs", table == [["root", None, "done", "3 of 3"], ["bmj", "root", "done", "3 of 3"]], table)
c.check("and its fields every hour of each variable", [(len(one["variables"]), one["temperature"].count, one["rain"].units[0]) for one in out["fields"]] == [(12, 4, "mm")] * 2,
        [(list(one), one.get("rain") and one["rain"].count) for one in out["fields"]])

server = config.RUN_SERVERS["localhost"]
c.check("with another key Curio says that it is not known", "does not know this Curio" in words(dataclasses.replace(server, key="0" * 64), setup["ensemble"]))
subprocess.run(["sh", str(c.SERVER / "service/certificate.sh"), "localhost", str(here)], check=True, capture_output=True)
other = base64.b64decode("".join(line for line in (here / "server.crt").read_text().splitlines() if "-----" not in line))
said = words(dataclasses.replace(server, certificate=other), setup["ensemble"])
c.check("who shows another certificate is not trusted", "it shows another certificate" in said, said)
said = words(server, {**setup["ensemble"], "namelist": {"time_control": {"restart": True}}})
c.check("what the server refuses comes in its words", said == "namelist: this server takes no setting of time_control, which says what files a run reads and writes.", said)
c.run("docker", "stop", "wrf-service")
said = bring()[0].refused
c.check("a server that is away is said to be silent", said == "localhost does not answer. Its runs go on without Curio. Run this node again later.", said)
c.check("and the node is out of date", seen() != seen())

if c.wrong:
    print(c.wrf().stdout, *(c.run("docker", "logs", "--tail", "40", name).stdout for name in ("wrf-service", "wrf-queue")), sep="\n")
sys.exit("\nWrong: " + "; ".join(c.wrong) if c.wrong else print("\nEverything holds."))
