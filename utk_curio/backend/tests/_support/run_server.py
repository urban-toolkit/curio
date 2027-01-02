"""A server of runs for a test: it speaks over TLS on a port of 127.0.0.1 as
``common/server_runs.py`` says, with a key and a certificate of its own, made as
it starts and never kept, and computes nothing.

Its model is made up. A document is ``{"hours": 3, "runs": [{"name": "wet",
"rain": 2}]}``: a run is what the document says for all and its own settings,
whatever it is called, and each hour of it is one small file. A run that somebody
sends waits on hold until the test starts it (:meth:`RunServer.start`), and has as
many hours as the test gives it (:meth:`RunServer.compute`), or stands as the test
says, with files of the test's own (:meth:`RunServer.stands`), so it takes the
document of any package. As a real one does, it keeps the runs that each asker's
last request named, by asker and run name, and drops a run on hold that no asker
names any more. :class:`RunServer` can be derived from.

``instead`` has it do something else than answer: :func:`silent`,
:func:`dripping`, :func:`in_single_bytes` or :func:`saying`. :func:`asked_by_this_curio` has this process
know it, and no other.
"""

from __future__ import annotations

import base64
import contextlib
import datetime
import hashlib
import json
import secrets
import ssl
import tempfile
import threading
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utk_curio.common import run_servers, server_runs


@contextlib.contextmanager
def asked_by_this_curio(monkeypatch, server: "RunServer | None" = None):
    """A server that listens, *server* or a new one, as the one this process may
    ask, with nothing known of any from before."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import run_servers as asking

    with server or RunServer() as listens:
        monkeypatch.setattr(config, "RUN_SERVERS", listens.servers())
        asking._silent.clear()
        yield listens
        asking._silent.clear()


@dataclass
class _Run:
    #: What it was called when it came.
    name: str
    settings: dict
    #: How many hours it takes, None when its document does not say.
    hours: int | None
    state: str = "on hold"
    done: int = 0
    left_s: int | None = None
    says: str | None = None
    #: Its files by name, or None for one of each finished hour (:meth:`RunServer.hour_of`).
    files: dict[str, bytes] | None = None


class RunServer:
    def __init__(self, name: str = "localhost") -> None:
        self.name = name
        self.key = secrets.token_hex(32)
        #: What each request about runs said, and each file that was asked for, in
        #: their order.
        self.asked: list[dict] = []
        self.sent: list[str] = []
        #: The version of the package it has, and how many runs may be on hold.
        self.version, self.room = "1.0.0", 20
        #: What it does in place of answering, and whether it shakes hands at all.
        self.instead = None
        self.shakes_hands = True
        #: Set once it stops, which ends what :attr:`instead` still does.
        self.over = threading.Event()
        self._runs: dict[str, _Run] = {}
        self._named: dict[tuple, dict] = {}
        self._files: dict[str, bytes] = {}
        self._lock = threading.Lock()
        self.certificate, self.tls = _made_for(name)
        self.port = run_servers.PORT

    # -- what a test tells it --------------------------------------------------

    def listen(self) -> "RunServer":
        self._httpd = _Httpd(("127.0.0.1", 0), _Talk)
        self._httpd.owner = self
        self.port = self._httpd.server_address[1]
        threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def close(self) -> None:
        self.over.set()
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "RunServer":
        return self.listen()

    def __exit__(self, *_exc) -> None:
        self.close()

    @property
    def section(self) -> str:
        """Its section of a servers' file."""
        certificate = base64.b64encode(self.certificate).decode("ascii")
        return f"[{self.name}]\nport={self.port}\nkey={self.key}\ncertificate={certificate}\n"

    def servers(self) -> dict[str, run_servers.Server]:
        """What a Curio started with such a file may ask."""
        return run_servers.parse_servers(self.section, "the test's servers file")

    def start(self) -> None:
        """Start every run that waits on hold."""
        with self._lock:
            for run in self._runs.values():
                run.state = "running"

    def compute(self, hours: int) -> None:
        """Have that many hours of every run that was started, the last of them
        its end."""
        with self._lock:
            for run in self._runs.values():
                if run.state == "running":
                    run.done = min(hours, run.hours)
                    run.state = "done" if run.done == run.hours else "running"

    def stands(self, name: str, **now) -> None:
        """Have the one run that came as *name* stand as the test says, by the
        words of :class:`_Run`."""
        with self._lock:
            [run] = [run for run, held in self._runs.items() if held.name == name]
            self._runs[run] = replace(self._runs[run], **now)

    def every_run(self) -> list[dict]:
        """Each run it has: what it was called when it came, and its state."""
        with self._lock:
            return [{"name": held.name, "state": held.state} for held in self._runs.values()]

    def has(self, document: dict) -> dict[str, str | None]:
        """The state of each run of *document* by its name, None for one that is
        not here."""
        with self._lock:
            return {name: self._runs[run].state if run in self._runs else None
                    for name, _, run, _, _ in self._told(document)}

    # -- its model -------------------------------------------------------------

    def hour_of(self, settings: dict, hour: int) -> tuple[str, bytes]:
        """The file of one hour of a run: its name and what it holds."""
        return f"d01/{hour:02d}.txt", json.dumps([settings, hour], sort_keys=True).encode("utf-8")

    def _told(self, document: dict) -> list[tuple[str, str | None, str, dict, int | None]]:
        """Each run of *document*: its name, the run it comes from, its id, its
        settings and its hours."""
        for_all, told = {word: document[word] for word in document if word != "runs"}, []
        for run in document["runs"]:
            settings = {word: run[word] for word in run if word not in ("name", "from")}
            said = json.dumps([settings, for_all], sort_keys=True).encode()
            told.append((
                run["name"], run.get("from"), hashlib.sha256(said).hexdigest()[:16], settings, document.get("hours"),
            ))
        return told

    # -- what it answers -------------------------------------------------------

    def answer(self, asked: dict) -> dict:
        told, new = self._told(asked["document"]), set()
        with self._lock:
            self.asked.append(asked)
            if asked["send"]:
                new = self._take(tuple(asked["asker"][word] for word in ("name", "dataflow", "node")), told)
            return {"protocol": 1, "version": self.version, "runs": [
                self._entry(name, come_from, run, sends=asked["send"], new=run in new)
                for name, come_from, run, _, _ in told
            ]}

    def _take(self, asker: tuple, told: list) -> set[str]:
        """Point *asker* at the runs it names now and at no other, drop those on
        hold that nobody points at, then take the new ones there is room for."""
        self._named[asker] = {name: run for name, _, run, _, _ in told}
        pointed = {run for named in self._named.values() for run in named.values()}
        for run in [run for run, held in self._runs.items() if held.state == "on hold" and run not in pointed]:
            del self._runs[run]
        new = set()
        for name, _, run, settings, hours in told:
            waiting = sum(held.state == "on hold" for held in self._runs.values())
            if run not in self._runs and waiting < self.room:
                self._runs[run] = _Run(name, settings, hours)
                new.add(run)
        return new

    def _entry(self, name: str, come_from: str | None, run: str, *, sends: bool, new: bool) -> dict:
        held, files = self._runs.get(run), []
        if held is None:
            says = f"You have {self.room} runs waiting on {self.name}." if sends else None
            return {"name": name, "from": come_from, "id": run, "state": "unknown", "new": False, "step": None,
                    "hours": None, "done": None, "left_s": None, "says": says, "files": []}
        hours = (self.hour_of(held.settings, hour) for hour in range(held.done))
        for called, data in hours if held.files is None else held.files.items():
            sha256 = hashlib.sha256(data).hexdigest()
            self._files[sha256] = data
            files.append({"name": called, "sha256": sha256, "size": len(data)})
        running, left_s = held.state == "running", held.left_s
        if running and left_s is None and held.hours is not None:
            left_s = 60 * (held.hours - held.done)
        return {"name": name, "from": come_from, "id": run, "state": held.state, "new": new,
                "step": "model" if running else None, "hours": held.hours, "done": held.done,
                "left_s": left_s, "says": held.says, "files": files}

    def file(self, sha256: str) -> bytes | None:
        with self._lock:
            self.sent.append(sha256)
            return self._files.get(sha256)


# -- what it may do in place of answering --------------------------------------


def silent(talk: "_Talk") -> None:
    """Take the request, and say nothing."""
    talk.server.owner.over.wait()


def dripping(every: float, *, body: bool = True):
    """Say a byte now and then, without an end: of the answer's *body*, or of
    its first line."""
    def drip(talk: "_Talk") -> None:
        if body:
            talk.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n")
        while not talk.server.owner.over.wait(every):
            talk.wfile.write(b" " if body else b"H")
            talk.wfile.flush()
    return drip


def in_single_bytes(body: bytes):
    """Answer *body*, each byte of it as a part of its own."""
    sent = b"".join(b"1\r\n%c\r\n" % byte for byte in body) + b"0\r\n\r\n"

    def send(talk: "_Talk") -> None:
        with contextlib.suppress(OSError):  # who asked may read no further
            talk.wfile.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + sent)
    return send


def saying(status: int, body: bytes | dict = b"", **headers: str):
    """Answer this, whatever was asked."""
    told = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body
    return lambda talk: talk.say(status, told, **headers)


class _Httpd(ThreadingHTTPServer):
    daemon_threads = True

    def finish_request(self, request, client_address) -> None:
        """Each connection shakes hands on a thread of its own."""
        if not self.owner.shakes_hands:
            self.owner.over.wait()
            return
        with self.owner.tls.wrap_socket(request, server_side=True) as told:
            super().finish_request(told, client_address)

    def handle_error(self, request, client_address) -> None:
        """A client that goes away in the middle is what some tests are about."""


class _Talk(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        owner = self._owner()
        if owner is not None:
            data = owner.file(self.path.removeprefix("/files/"))
            self.say(404) if data is None else self.say(200, data)

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(size, server_runs.MOST_REQUEST))
        owner = self._owner()
        if owner is not None:
            self.say(413) if size > len(body) else self.say(200, json.dumps(owner.answer(json.loads(body))).encode())

    def _owner(self) -> RunServer | None:
        """The server, when it is to answer and the key is its own."""
        owner = self.server.owner
        if owner.instead is not None:
            owner.instead(self)
        elif self.headers.get("Authorization") != f"Bearer {owner.key}":
            self.say(401)
        else:
            return owner
        return None

    def say(self, status: int, body: bytes = b"", **headers: str) -> None:
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), "Connection": "close", **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        with contextlib.suppress(OSError):  # who asked may read no further
            self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


def _made_for(name: str) -> tuple[bytes, ssl.SSLContext]:
    """A certificate for *name* that only itself vouches for, as DER, and the TLS
    of the server that shows it."""
    pair = ec.generate_private_key(ec.SECP256R1())
    own = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "a server of runs made for a test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    made = (
        x509.CertificateBuilder().subject_name(own).issuer_name(own).public_key(pair.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .sign(pair, hashes.SHA256())
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as folder:
        both = Path(folder) / "both.pem"
        both.write_bytes(made.public_bytes(serialization.Encoding.PEM) + pair.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        tls.load_cert_chain(both)
    return made.public_bytes(serialization.Encoding.DER), tls
