"""What the tests share: the server's folder, a queue that is none, an archive of forecasts of our own, and the server itself on
a port of this container alone. They run in the service's own image, with no network, and download nothing."""
import copy
import http.client
import http.server
import json
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

sys.path[:0] = ["/app", str(Path(__file__).resolve().parent)]
import model_output  # noqa: E402
import server as service  # noqa: E402
import work as working  # noqa: E402
from document import Checks  # noqa: E402
from store import Store  # noqa: E402

NAME, KEY = "weather.example.edu", "5" * 64
GB = working.GB


def ensemble(*runs, **top):
    """A document of one domain of 12 by 11 cells and 3 hours. A run is its line, or its name alone."""
    return {"period": {"start": "2022-03-31T00:00Z", "hours": 3}, "domains": {"boxes": [[-45, -24.3, -42.9, -22.5]], "cellSize": 18000},
            "boundaryData": "GFS",
            "physics": {"microphysics": "Kessler", "cumulus": "Kain-Fritsch", "boundaryLayer": "MYNN3", "surfaceLayer": "MM5", "landSurface": "Noah-MP"},
            "runs": [{"name": run} if isinstance(run, str) else run for run in runs or ("root",)], **copy.deepcopy(top)}


def other(name, number, **line):
    """The line of a run that no other number gives the settings of."""
    return {"name": name, "namelist": {"dynamics": {"khdif": number}}, **line}


class Queue:
    """The queue's door as the service sees it. The test itself releases the jobs, and says how they go on."""

    def __init__(self, place):
        self.jobs, self.asked, self.refuses = [], [], None
        queue = self

        class Door(socketserver.StreamRequestHandler):
            def handle(self):
                self.wfile.write(json.dumps(queue.answer(self.rfile.readline().decode().rstrip("\n"))).encode() + b"\n")

        self.door = socketserver.ThreadingUnixStreamServer(str(place / "door/door.sock"), Door)
        threading.Thread(target=self.door.serve_forever, args=(0.05,), daemon=True).start()

    def answer(self, line):
        self.asked.append(line)
        if self.refuses:
            return {"refused": self.refuses}
        verb, _, run = line.partition(" ")
        job = self.job(run)
        if verb == "submit" and (job is None or job["state"] not in working.LIVE):
            self.jobs.append({"job": len(self.jobs) + 1, "run": run, "state": "PENDING", "why": "JobHeldUser"})
        elif verb == "stop" and job and job["state"] in working.LIVE:
            job["state"] = "CANCELLED"
        return {"jobs": self.jobs}

    def job(self, run):
        return next((job for job in reversed(self.jobs) if job["run"] == run), None)

    def says(self, run, state, why="None"):
        self.job(run).update(state=state, why=why)


class Place:
    """A server's folder and everything of the service that stands on it, with a clock and a disk that a test sets."""

    def __init__(self, checks, allow="127.0.0.1"):
        self.path = Path(tempfile.mkdtemp(prefix="wrf-", dir="/tmp")).resolve()
        for name in ("runs/shared", "results", "state", "gfs", "door", "secrets"):
            (self.path / name).mkdir(parents=True)
        (self.path / "secrets/keys").write_text(f"dev.example.org {KEY}\nflow.example.org {'6' * 64}\n")
        self.ahead, self.disk = 0, 400 * GB
        self.queue = Queue(self.path)
        self.store = Store(self.path / "state/runs.sqlite", NAME, clock=lambda: time.time() + self.ahead)
        self.work = working.Work(self.path, self.store, archive="http://127.0.0.1:9")
        self.work.free = lambda: self.disk
        self.desk = service.Desk(self.path, NAME, allow, self.store, self.work, checks)

    def ask(self, document, send=True, person="ana", dataflow="a" * 16, node="b" * 16, curio="dev.example.org", version=None):
        """What Curio is answered: the status, and the runs by their names, or the words of a refusal."""
        request = {"package": self.desk.package, "version": version or self.desk.version, "document": document, "send": send,
                   "asker": {"name": person, "dataflow": dataflow, "node": node}}
        status, said = self.desk.ask(curio, request)
        return said["refused"] if status != 200 else {run["name"]: run for run in said["runs"]}

    def tell(self, do, number=None, **more):
        return self.desk.tell({"do": do, **({} if number is None else {"number": number}), **more})

    def folder(self, run):
        return self.path / "runs/shared" / run["id"]

    def start(self, run):
        """Start a run as the command wrf does: the server marks it, and then its job is released."""
        said = self.tell("start", self.store.rows("SELECT number FROM runs WHERE id = ?", (run["id"],))[0]["number"])
        if "refused" not in said:
            self.queue.says(run["id"], "PENDING", "Resources")
        return said

    def model(self, run, outputs, first=0):
        """What the model writes: the files of the outputs from *first* on, a few cells large, and the line of its log."""
        about = json.loads((self.folder(run) / "run.json").read_text())
        self.queue.says(run["id"], "RUNNING")
        number = self.queue.job(run["id"])["job"]
        with (self.folder(run) / f"job-{number}.log").open("a") as log:
            log.write("forecast: started\n03-31 00:00:00Z job 1: shared\n03-31 00:00:01Z geogrid: started\n03-31 00:00:02Z wrf: started\n")
        model_output.write_run(self.folder(run), about, outputs=range(first, first + outputs))

    def ends(self, run, state="COMPLETED", said="the run is whole: 4 files, 0.01 GB"):
        number = self.queue.job(run["id"])["job"]
        with (self.folder(run) / f"job-{number}.log").open("a") as log:
            log.write(f"03-31 00:10:00Z {said}\n")
        self.queue.says(run["id"], state)

    def round(self):
        """One round of the work, but for the forecasts."""
        self.work.look()
        self.work.read_hours()
        self.work.tidy()


@pytest.fixture(scope="session")
def checks():
    """One for all the tests, so that a document that several of them use is checked once."""
    return Checks()


@pytest.fixture
def place(checks):
    place = Place(checks)
    yield place
    place.queue.door.shutdown()
    place.queue.door.server_close()
    shutil.rmtree(place.path)


@pytest.fixture(scope="session")
def certificate(tmp_path_factory):
    """The server's own certificate, made as up.sh makes it."""
    folder = tmp_path_factory.mktemp("certificate")
    subprocess.run(["sh", "/app/certificate.sh", NAME, str(folder)], check=True, capture_output=True)
    return folder


class Port:
    """The server on a port, and Curio at its other end, which trusts the server's certificate alone."""

    def __init__(self, place, certificate):
        for name in ("server.crt", "server.key"):
            shutil.copy(certificate / name, place.path / "secrets" / name)
        self.place = place
        self.server = service.Server(("127.0.0.1", 0), place.desk, service.certificate(place.path))
        self.number = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        text = "".join(line for line in (certificate / "server.crt").read_text().splitlines() if "-----" not in line)
        self.tls.load_verify_locations(cadata=ssl.PEM_cert_to_DER_cert(f"-----BEGIN CERTIFICATE-----\n{text}\n-----END CERTIFICATE-----\n"))

    def connect(self, source="127.0.0.1"):
        return socket.create_connection(("127.0.0.1", self.number), timeout=30, source_address=(source, 0))

    def request(self, method, path, body=None, key=KEY, source="127.0.0.1", **headers):
        """One request of a Curio, and what it is answered: the status, the headers and the bytes."""
        connection = http.client.HTTPConnection(NAME)
        connection.sock = self.tls.wrap_socket(self.connect(source), server_hostname=NAME)
        try:
            connection.request(method, path, body, {**({"Authorization": f"Bearer {key}"} if key else {}), **headers})
            answer = connection.getresponse()
            return answer.status, answer.headers, answer.read()
        finally:
            connection.close()

    def ask(self, document, /, send=True, **other):
        request = {"protocol": 1, "package": self.place.desk.package, "version": self.place.desk.version, "document": document, "send": send,
                   **({"asker": {"name": "ana", "dataflow": "a" * 16, "node": "b" * 16}} if send else {}), **other}
        status, _headers, body = self.request("POST", "/runs", json.dumps(request))
        return status, json.loads(body)


@pytest.fixture
def port(place, certificate):
    port = Port(place, certificate)
    yield port
    port.server.shutdown()
    port.server.server_close()


@pytest.fixture
def archive(place):
    """The public archive of forecasts, with the files that a test puts there, by their path."""
    class Files(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            content = files.get(self.path)
            self.send_response(404 if content is None else 200)
            self.send_header("Content-Length", str(len(content or b"")))
            self.end_headers()
            self.wfile.write(content or b"")

        def log_message(self, *_words):
            asked.append(self.path)

    files, asked = {}, []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    place.work.archive = f"http://127.0.0.1:{server.server_address[1]}"
    server.files, server.asked = files, asked
    yield server
    server.shutdown()
    server.server_close()
