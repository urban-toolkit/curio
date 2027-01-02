"""What answers Curio, and the command wrf.

    server.py              answers on the port and on a socket inside this container
    server.py tell <JSON>  makes one request on that socket, as the command wrf does with docker exec

On the port there are two requests, over HTTPS: POST /runs says how far the runs of a document are, and puts the new ones on
hold when it is told to, and GET /files/<digest> gives one small file. Everything else that a person may do with a run is on
the socket, which nothing outside of this container reaches.
"""
import contextlib
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import socket
import socketserver
import sqlite3
import ssl
import sys
import threading
import time
from pathlib import Path

from document import PACKAGE, Checks, Refused
from store import FAILED, ON_HOLD, RUNNING, STOPPED, WAITS, Store
from work import FOR_NEW_RUNS, GB, QueueSilent, Work, forecast_begins, forecast_problem, gmt, hours_done, in_gb, lines_of, one_line

PROTOCOL = 1
PORT, COMMANDS = 8443, "/run/wrf/commands.sock"
#: The most bytes of a request and of an answer.
MOST_ASKED, MOST_ANSWERED = 512 * 1024, 4 * 2 ** 20
#: The most connections at once, and the most requests with a right key that are worked on at once.
MOST_CONNECTIONS, MOST_AT_WORK = 64, 16
#: The seconds a connection has for the handshake and its headers, for its body, and for its answer.
HELLO, BODY, ANSWER = 10, 30, 300
WRONG_KEY_WAITS = 1
SHORT = re.compile(r"[0-9a-f]{16}")
#: A line of secrets/keys: the name of a Curio and its key, as the command wrf key writes them.
KEY = re.compile(r"\s*([a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)\s+([0-9a-f]{64})\s*")


class Desk:
    """What the server knows and may say, whoever asks: Curio on the port, or its owner on the socket."""

    def __init__(self, place, address, allow, store, work, checks):
        self.place, self.address, self.store, self.work, self.checks = Path(place), address, store, work, checks
        self.allow = [ipaddress.ip_network(one.strip()) for one in allow.split(",") if one.strip()]
        manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
        self.package, self.version = manifest["id"], manifest["version"]
        #: The addresses that were turned away, with how often and when last.
        self.turned_away = {}

    def allows(self, address):
        """Whether this address may ask at all. Another is written down for the owner to see."""
        if any(ipaddress.ip_address(address) in network for network in self.allow):
            return True
        times, _last = self.turned_away.pop(address, (0, 0))
        self.turned_away[address] = (times + 1, time.time())
        while len(self.turned_away) > 20:
            self.turned_away.pop(next(iter(self.turned_away)))
        return False

    def curio(self, authorization):
        """The name of the Curio whose key a request has, or None. A line that is no name and key lets nobody in."""
        kind, _, key = authorization.partition(" ")
        found = None
        for line in (self.place / "secrets/keys").read_text(encoding="utf-8").splitlines():
            known = KEY.fullmatch(line)
            if known and hmac.compare_digest(known[2].encode(), key.strip().encode("latin-1", "replace")):
                found = known[1]
        return found if kind == "Bearer" else None

    # --- What Curio asks ---

    def ask(self, curio, request):
        """The answer to POST /runs: its status and what it says."""
        try:
            if request["package"] != self.package:
                raise Refused(f"{self.address} makes runs of {self.package} alone.")
            made = self.checks.of(request["document"])
            problems = [(line["name"], forecast_problem(made["runs"][line["id"]]["about"], self.store.clock())) for line in made["lines"]]
            if any(problem for _name, problem in problems):
                raise Refused("\n".join(f"{name}: {problem}" for name, problem in problems if problem))
        except Refused as refused:
            theirs = one_line(request["version"], 40)
            words = "" if theirs == self.version else (f"\n{self.address} has version {self.version} of Weather Simulations, and this Curio has {theirs}. "
                                                       "Its owner updates it.")
            return 422, {"refused": lines_of(str(refused), 4000) + words}
        except TimeoutError:
            return 503, {"refused": f"{self.address} is busy. Run this node again in a moment."}
        new, left_out = set(), {}
        if request["send"]:
            new, left_out = self.store.ask(curio, request["asker"], made, self.work.free() < FOR_NEW_RUNS)
            self.work.rounds[self.work.look].set()
            print(f"{request['asker']['name']}, {curio}, asks for runs: {len(made['lines'])}, of which new: {len(new)}", flush=True)
        here = self.store.found(made["runs"])
        return 200, {"protocol": PROTOCOL, "version": self.version, "runs": [self._run(line, made, here, new, left_out) for line in made["lines"]]}

    def _run(self, line, made, here, new, left_out):
        """One line of a document, as an answer has it."""
        said = {"name": line["name"], "from": line["from"], "id": line["id"], "state": "unknown", "new": line["id"] in new, "step": None,
                "hours": made["runs"][line["id"]]["about"]["hours"], "done": 0, "left_s": None, "says": None, "files": []}
        run = here.get(line["id"])
        if run is None:
            return {**said, "says": left_out.get(line["id"])}
        says = self._turn(run, made) if run["state"] == WAITS else run["says"] if run["state"] in (FAILED, STOPPED) else None
        return {**said, "state": run["state"], "step": run["step"], "done": hours_done(run), "left_s": run["left_s"], "says": says,
                "files": run["small"]}

    def _turn(self, run, made):
        """What is before a run that waits its turn: the run right before it by its name, when the same document has that one, or
        else how many there are. Of a run that somebody else asked for, nothing more is told."""
        before = [other for other in self.work.ahead() if other["started"] < run["started"]]
        if not before:
            return None
        name = next((line["name"] for line in made["lines"] if line["id"] == before[-1]["id"]), None)
        return f"starts after {name}" if name else "1 run is before it" if len(before) == 1 else f"{len(before)} runs are before it"

    def file(self, digest):
        """A small file by its digest, when it still has it, or None."""
        found = self.store.file(digest)
        if found is None:
            return None
        try:
            content = (self.place / "results" / found["id"] / found["name"]).read_bytes()
        except OSError:
            return None
        return content if hashlib.sha256(content).hexdigest() == digest else None

    # --- What the command wrf asks ---

    def tell(self, request):
        """The answer to one request on the socket: ``text``, and for a run to release its ``id``."""
        do, number = request.get("do"), request.get("number")
        if do == "list":
            return {"text": self._listing()}
        if do == "drop" and "of" in request:
            gone = self.store.drop_of(str(request["of"]))
            self.work.rounds[self.work.look].set()
            numbers = ", ".join(str(run["number"]) for run in gone)
            return {"text": f"{'Run' if len(gone) == 1 else 'Runs'} {numbers} {'is' if len(gone) == 1 else 'are'} gone." if gone else "There was none to go."}
        run = self.store.numbered(number) if isinstance(number, int) else None
        if run is None:
            return {"refused": f"There is no run {number}."}
        does = {"start": self._start, "stop": self._stop, "drop": self._drop, "show": self._show, "log": self._log}
        return does[do](run) if do in does else {"refused": "The command does not know this."}

    def _start(self, run):
        if self.work.read_again(run):
            return {"text": f" {run['number']:<4} {one_line(run['name'], 30)}   is whole, and its hours are read again"}
        try:
            return {"id": run["id"], "text": f" {run['number']:<4} {one_line(run['name'], 30)}   {self.work.start(run)}"}
        except ValueError as refused:
            return {"refused": f"Run {run['number']} {refused}."}

    def _stop(self, run):
        if run["state"] not in (WAITS, RUNNING) or run["whole"]:
            return {"refused": f"Run {run['number']} does not go." + (f" wrf drop {run['number']} takes it away." if run["state"] == ON_HOLD else "")}
        return self._end(run, "is stopped. Its finished hours stay")

    def _end(self, run, words):
        try:
            self.work.stop(run)
        except ValueError as refused:
            return {"refused": f"Run {run['number']} {refused}."}
        return {"text": f"Run {run['number']} {words}."}

    def _drop(self, run):
        if self.store.drop(run["id"]):
            self.work.rounds[self.work.look].set()
            return {"text": f"Run {run['number']} is gone."}
        if run["state"] != ON_HOLD:
            return {"refused": f"Run {run['number']} is not on hold."}
        return self._end(run, "has hours of an earlier start, which stay. It is out of the queue, and counts as stopped")

    def _show(self, run):
        about = run["about"]
        cells = ", ".join(f"{east - 1} by {north - 1}" for east, north in about["domains"])
        lines = [("run", f"{run['name']}" + (f", from {run['comes_from']}" if run["comes_from"] else "")),
                 ("asked by", f"{run['person']}, {run['curio']}, {gmt(run['asked'])}"), ("state", self._state(run)),
                 ("hours", f"{about['hours']} from {about['start']}, a file every {about['everyHours']}"),
                 ("forecast", f"GFS of {forecast_begins(about):%Y-%m-%d %H:%M} GMT"), ("domains", f"{cells} cells, {about['levels']} levels"),
                 ("schemes", ", ".join(about["physics"].values())), ("needs", in_gb(*self.work.needs(run))),
                 ("folder", str(self.place / "runs/shared" / run["id"]))]
        return {"text": "\n".join(f" {word:<9} {one_line(text)}" for word, text in lines)}

    def _log(self, run):
        log = self.work.log(run)
        return {"text": "\n".join(one_line(line, 400) for line in log.splitlines()[-40:]) or "It has no log yet."}

    def _state(self, run):
        words = run["state"]
        if run["state"] == RUNNING and run["step"]:
            words += f", {run['step']}" + (f", about {max(1, round(run['left_s'] / 60))} minutes left" if run["left_s"] is not None else "")
        return f"{words}. {run['says']}" if run["says"] else words

    def _listing(self):
        """Every run that waits or goes, and the last that ended."""
        ended = self.store.rows("SELECT * FROM runs WHERE state IN ('done', 'failed', 'stopped') ORDER BY ended DESC LIMIT 20")
        runs = sorted([*self.store.live(), *ended], key=lambda run: run["number"])
        small = self.store.found([run["id"] for run in runs])
        rows = [("no", "run", "from", "asked by", "hours", "state")]
        for run in runs:
            done = hours_done(small.get(run["id"], {**run, "small": []}))
            rows.append((str(run["number"]), one_line(run["name"], 24), one_line(run["comes_from"] or "", 24), one_line(f"{run['person']}, {run['curio']}", 48),
                         f"{done:>3} of {run['about']['hours']}", one_line(self._state(run), 90)))
        wide = [max(len(row[column]) for row in rows) for column in range(5)]
        lines = [" " + "   ".join([*(cell.ljust(width) for cell, width in zip(row, wide)), row[5]]) for row in rows] if runs else ["There are no runs."]
        lines += ["", f"{self.work.free() / GB:.0f} GB are free."]
        if self.work.queue_says:
            lines.append(f"The queue does not answer: {self.work.queue_says}")
        for address, (times, last) in list(self.turned_away.items()):
            often = "once" if times == 1 else f"{times:,} times"
            lines.append(f"{address} was turned away {often}, last on {gmt(last)}. up.sh --allow names the addresses that may ask.")
        return "\n".join(lines)


# --- The port -------------------------------------------------------------------------------------


def request_of(body):
    """A request for runs, read and looked at. Raises ValueError with the reason why it is none."""
    def no_number(name):
        raise ValueError(f"{name} is no number")

    try:
        request = json.loads(body, parse_constant=no_number)
    except RecursionError:
        raise ValueError("it nests too deep") from None
    if not isinstance(request, dict):
        raise ValueError("it is no object")
    if type(request.get("protocol")) is not int or request["protocol"] != PROTOCOL:
        raise ValueError(f"this server speaks protocol {PROTOCOL}")
    kinds = {"package": str, "version": str, "document": dict, "send": bool, **({"asker": dict} if request.get("send") is True else {})}
    for name, kind in kinds.items():
        if not isinstance(request.get(name), kind):
            raise ValueError(f"{name} is missing, or is of another kind")
    if request["send"]:
        name, dataflow, node = (request["asker"].get(word) for word in ("name", "dataflow", "node"))
        if not (isinstance(name, str) and 0 < len(name) <= 200 and name.isprintable()):
            raise ValueError("asker has no name")
        if not all(isinstance(one, str) and SHORT.fullmatch(one) for one in (dataflow, node)):
            raise ValueError("asker names no dataflow and node")
    return request


class Server(http.server.ThreadingHTTPServer):
    """Takes connections in plain TCP and looks at the caller's address first. All else, the handshake too, happens in the
    connection's own thread and within a time of its own, so that one who says nothing holds nobody else up."""

    daemon_threads = True
    request_queue_size = 128

    def __init__(self, address, desk, tls):
        self.desk, self.tls = desk, tls
        self.connections, self.at_work = threading.BoundedSemaphore(MOST_CONNECTIONS), threading.BoundedSemaphore(MOST_AT_WORK)
        #: When the time of each connection is up.
        self.ends = {}
        super().__init__(address, Handler)

    def verify_request(self, request, client_address):
        return self.desk.allows(client_address[0]) and self.connections.acquire(blocking=False)

    def process_request(self, request, client_address):
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()

    def finish_request(self, request, client_address):
        channel = self.tls.wrap_socket(request, server_side=True, do_handshake_on_connect=False)
        self.ends[channel] = time.monotonic() + HELLO
        try:
            channel.do_handshake()
            self.RequestHandlerClass(channel, client_address, self)
        finally:
            del self.ends[channel]
            channel.close()

    def service_actions(self):
        """Called at least twice a second by the thread that takes connections: ends each whose time is up."""
        now = time.monotonic()
        for channel, end in list(self.ends.items()):
            if end < now:
                with contextlib.suppress(OSError):  # it has just ended by itself
                    socket.socket.shutdown(channel, socket.SHUT_RDWR)

    def handle_error(self, request, client_address):
        error = sys.exc_info()[1]
        print(f"a connection ended: {type(error).__name__}: {one_line(str(error), 200)}", flush=True)


class Handler(http.server.BaseHTTPRequestHandler):
    """One request, and its answer."""

    protocol_version = "HTTP/1.1"
    server_version, sys_version = "wrf-server", ""

    def handle(self):
        self.handle_one_request()

    def log_message(self, *_words):
        """What is asked is told by the desk."""

    def do_POST(self):
        self._answer(self._runs if self.path == "/runs" else None)

    def do_GET(self):
        self._answer(self._file if re.fullmatch(r"/files/[0-9a-f]{64}", self.path) else None)

    def _answer(self, what):
        self._within(BODY)
        body = self._body()
        self._within(ANSWER)
        curio = self.server.desk.curio(self.headers.get("Authorization", ""))
        if curio is None:
            time.sleep(WRONG_KEY_WAITS)
            return self._say(401, {"refused": "This server does not know the key."})
        if what is None:
            return self._say(404, {"refused": "There is nothing here."})
        if not self.server.at_work.acquire(timeout=5):
            return self._say(503, {"refused": f"{self.server.desk.address} is busy. Run this node again in a moment."})
        try:
            return self._say(*what(curio, body))
        except (OSError, sqlite3.Error) as error:
            print(f"no answer: {type(error).__name__}: {one_line(str(error), 200)}", flush=True)
            return self._say(503, {"refused": f"{self.server.desk.address} cannot answer now."})
        finally:
            self.server.at_work.release()

    def _within(self, seconds):
        self.server.ends[self.connection] = time.monotonic() + seconds

    def _body(self):
        """The body of a request, or None for one that is too large. That is read all the same, so that its sender reads the answer."""
        said = self.headers.get("Content-Length", "0")
        length = int(said) if re.fullmatch(r"[0-9]{1,15}", said) else MOST_ASKED + 1
        if length <= MOST_ASKED:
            return self.rfile.read(length)
        while length > 0 and (part := self.rfile.read(min(length, 65536))):
            length -= len(part)
        return None

    def _runs(self, curio, body):
        if body is None:
            return 413, {"refused": f"A request has {MOST_ASKED // 1024} KiB at most."}
        try:
            request = request_of(body)
        except ValueError as error:
            return 400, {"refused": f"This is no request for runs: {one_line(str(error), 200)}."}
        return self.server.desk.ask(curio, request)

    def _file(self, _curio, _body):
        content = self.server.desk.file(self.path.rpartition("/")[2])
        return (404, {"refused": "There is no such file."}) if content is None else (200, content)

    def _say(self, status, what):
        content = what if isinstance(what, bytes) else json.dumps(what, ensure_ascii=False, separators=(",", ":")).encode()
        if len(content) > MOST_ANSWERED and not isinstance(what, bytes):
            status, content = 503, b'{"refused":"The answer would be too long. Ask for fewer runs, hours or domains."}'
        self.send_response(status)
        self.send_header("Content-Type", "image/tiff" if isinstance(what, bytes) else "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(content)


# --- The socket of the command wrf ----------------------------------------------------------------


class Commands(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, desk):
        self.desk = desk
        Path(path).unlink(missing_ok=True)
        super().__init__(path, Command)
        Path(path).chmod(0o600)


class Command(socketserver.StreamRequestHandler):
    timeout = 10

    def handle(self):
        try:
            said = self.server.desk.tell(json.loads(self.rfile.readline(65536)))
        except QueueSilent as error:
            said = {"refused": f"This needs the queue, and {error}."}
        except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error) as error:
            said = {"refused": f"It did not work: {type(error).__name__}: {one_line(str(error), 300)}"}
        self.wfile.write(json.dumps(said).encode() + b"\n")


def tell(request, path=COMMANDS):
    """Make one request on the socket of a server that runs, and return the line that it answers."""
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(120)
        channel.connect(path)
        channel.sendall(request.encode() + b"\n")
        with channel.makefile("r", encoding="utf-8") as lines:
            return lines.readline().rstrip("\n")


def certificate(place):
    """What the server shows of itself: its own certificate, made at the first start (up.sh)."""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_3
    tls.load_cert_chain(Path(place) / "secrets/server.crt", Path(place) / "secrets/server.key")
    return tls


def main():
    if sys.argv[1:2] == ["tell"]:
        print(tell(sys.argv[2]))
        return
    place, address = Path(os.environ["WRF_PLACE"]), os.environ["WRF_NAME"]
    store = Store(place / "state/runs.sqlite", address)
    work = Work(place, store)
    desk = Desk(place, address, os.environ["WRF_ALLOW"], store, work, Checks())
    server = Server(("0.0.0.0", PORT), desk, certificate(place))
    threading.Thread(target=Commands(COMMANDS, desk).serve_forever, daemon=True).start()
    work.forever()
    print(f"{address} answers {', '.join(map(str, desk.allow)) or 'nobody'}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
