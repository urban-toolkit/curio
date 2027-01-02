"""The port: who is answered at all, what a request may be, and what an answer holds."""
import hashlib
import json
import re
import ssl
import threading
import time

import pytest
import server as service
from conftest import KEY, NAME, ensemble, other


def reads_nothing(channel, seconds):
    """Whether the other end closes *channel* within *seconds*, with no word."""
    channel.settimeout(seconds)
    try:
        return channel.recv(1) == b""
    except ConnectionResetError:
        return True
    except TimeoutError:
        return False


# --- Who is answered (rule 4) ---------------------------------------------------------------------


def test_another_address_is_closed_before_the_handshake_and_its_owner_sees_it(place, port):
    place.desk.allow = []
    for _ in range(2):
        with port.connect() as channel:  # it has not said a word yet
            assert reads_nothing(channel, 2)
    assert "127.0.0.1 was turned away 2 times, last on 20" in place.tell("list")["text"]


def test_an_address_is_allowed_alone_or_as_a_part_of_a_network(place, checks):
    for allow, here in (("192.0.2.10", ["192.0.2.10"]), ("192.0.2.0/29, 198.51.100.7", ["192.0.2.1", "192.0.2.6", "198.51.100.7"])):
        desk = service.Desk(place.path, NAME, allow, place.store, place.work, checks)
        assert [address for address in ("192.0.2.1", "192.0.2.6", "192.0.2.10", "198.51.100.7", "203.0.113.1") if desk.allows(address)] == here
    for number in range(50):
        desk.allows(f"203.0.113.{number}")
    assert len(desk.turned_away) == 20


@pytest.mark.parametrize("sent", [{}, {"Authorization": "Bearer " + "4" * 64}, {"Authorization": KEY}, {"Authorization": "Basic " + KEY}, {"Authorization": "Bearer "},
                                  {"Authorization": "Bearer dev.example.org"}])
def test_without_a_right_key_there_is_no_answer(place, port, sent):
    for method, path, body in (("POST", "/runs", json.dumps({"protocol": 1})), ("GET", "/files/" + "0" * 64, None)):
        began = time.monotonic()
        status, _headers, said = port.request(method, path, body, key=None, **sent)
        assert (status, json.loads(said)) == (401, {"refused": "This server does not know the key."})
        assert time.monotonic() - began >= 1  # a wrong key waits
    assert place.store.rows("SELECT * FROM runs") == []


def test_each_curio_is_known_by_its_own_key_and_cut_off_by_its_line(place, port):
    assert [place.desk.curio(f"Bearer {key}") for key in (KEY, "6" * 64)] == ["dev.example.org", "flow.example.org"]
    (place.path / "secrets/keys").write_text(f"flow.example.org {'6' * 64}\n")
    assert port.request("GET", "/files/" + "0" * 64)[0] == 401
    assert port.request("GET", "/files/" + "0" * 64, key="6" * 64)[0] == 404


@pytest.mark.parametrize("line, sent", [("old.example.org  ", ""), ("old.example.org \t", " "), ("old.example.org short", "short"), ("old.example.org " + "4" * 63, "4" * 63),
                                        ("old.example.org", "old.example.org"), ("# old.example.org " + "4" * 64, "old.example.org " + "4" * 64), ("#old.example.org " + "4" * 64, "4" * 64)])
def test_a_line_that_is_no_name_and_key_lets_nobody_in(place, port, line, sent):
    keys = place.path / "secrets/keys"
    keys.write_text(f"{line}\n\n{keys.read_text()}")

    assert place.desk.curio(f"Bearer {sent}") is None and port.request("GET", "/files/" + "0" * 64, key=None, Authorization=f"Bearer {sent}")[0] == 401
    assert place.desk.curio(f"Bearer {KEY}") == "dev.example.org"


def test_twenty_connections_that_say_nothing_hold_nobody_up(port, monkeypatch):
    monkeypatch.setattr(service, "HELLO", 4)
    silent = [port.connect() for _ in range(20)]
    half = [port.connect() for _ in range(5)]
    for channel in half:
        channel.sendall(b"\x16\x03\x01")  # the first bytes of a handshake, and no more
    began = time.monotonic()
    assert port.ask(ensemble("root"), send=False)[0] == 200
    assert time.monotonic() - began < 3

    assert all(reads_nothing(channel, 6) for channel in silent + half)
    for channel in silent + half:
        channel.close()


def test_a_connection_that_sends_a_byte_now_and_then_is_ended_at_its_time(port, monkeypatch):
    monkeypatch.setattr(service, "HELLO", 2)
    monkeypatch.setattr(service, "BODY", 2)
    for start in (b"POST /runs HTTP/1.1\r\nX-Slow: ", b"POST /runs HTTP/1.1\r\nAuthorization: Bearer " + KEY.encode() + b"\r\nContent-Length: 1000\r\n\r\n{"):
        channel = port.tls.wrap_socket(port.connect(), server_hostname=NAME)
        began = time.monotonic()
        channel.sendall(start)
        with pytest.raises(OSError):
            while time.monotonic() - began < 20:
                time.sleep(0.2)
                channel.sendall(b"x")
        assert time.monotonic() - began < 6
        channel.close()


def test_the_port_speaks_the_newest_tls_alone_and_shows_its_own_certificate(port):
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.check_hostname, old.verify_mode, old.maximum_version = False, ssl.CERT_NONE, ssl.TLSVersion.TLSv1_2
    with pytest.raises(OSError):
        old.wrap_socket(port.connect()).close()
    strict = port.tls
    strict.verify_flags |= ssl.VERIFY_X509_STRICT
    with strict.wrap_socket(port.connect(), server_hostname=NAME) as channel:
        assert channel.version() == "TLSv1.3"
    with pytest.raises(ssl.SSLCertVerificationError):
        strict.wrap_socket(port.connect(), server_hostname="another.example.edu")


# --- What a request may be ------------------------------------------------------------------------


@pytest.mark.parametrize("body, words", [
    (b"no json", "This is no request for runs"), (b"\xff\xfe", "This is no request for runs"), (b"[" * 200_000, "it nests too deep"), (b"[]", "it is no object"),
    (b'{"protocol": 1, "document": {"a": NaN}}', "NaN is no number"), (b'{"protocol": ' + b"9" * 5000 + b"}", "This is no request for runs"),
    (b'{"protocol": 2}', "this server speaks protocol 1"), (b'{"protocol": true}', "this server speaks protocol 1"), (b'{"protocol": 1}', "package is missing"),
])
def test_what_is_no_request_is_refused_as_such(port, body, words):
    status, _headers, said = port.request("POST", "/runs", body)
    assert status == 400 and words in json.loads(said)["refused"]


@pytest.mark.parametrize("change", [
    {"package": 1}, {"version": None}, {"document": []}, {"send": "yes"}, {"asker": None}, {"asker": {"name": "", "dataflow": "a" * 16, "node": "b" * 16}},
    {"asker": {"name": "ana\x1b[2J", "dataflow": "a" * 16, "node": "b" * 16}}, {"asker": {"name": "a" * 201, "dataflow": "a" * 16, "node": "b" * 16}},
    {"asker": {"name": "ana", "dataflow": "../../door", "node": "b" * 16}}, {"asker": {"name": "ana", "dataflow": "a" * 16}},
])
def test_a_request_of_another_shape_is_refused_and_adds_nothing(place, port, change):
    status, said = port.ask(ensemble("root"), **change)
    assert status == 400 and said["refused"].startswith("This is no request for runs: ")
    assert place.store.rows("SELECT * FROM runs") == []


def test_a_request_that_is_too_large_is_read_no_further_and_says_so(port):
    status, _headers, said = port.request("POST", "/runs", b"x" * (service.MOST_ASKED + 1))
    assert (status, json.loads(said)) == (413, {"refused": "A request has 512 KiB at most."})
    document = ensemble("root", description="x" * (service.MOST_ASKED - 2000))
    assert port.ask(document, send=False)[0] == 200


def test_there_are_two_requests_and_no_other(place, port):
    for method, path in (("GET", "/runs"), ("POST", "/files/" + "0" * 64), ("GET", "/"), ("GET", "/files/../secrets/keys"), ("GET", "/files/" + "0" * 63),
                         ("GET", "/files/" + "0" * 64 + "/..%2f..%2fsecrets%2fkeys"), ("GET", f"{place.path}/secrets/keys"), ("POST", "/start")):
        assert port.request(method, path)[0] == 404, path
    assert port.request("DELETE", "/runs")[0] == 501


@pytest.mark.parametrize("top, words", [
    ({"run_wrf.py": "import os"}, "'run_wrf.py' was unexpected"), ({"runs": [{"name": "../../door"}]}, "does not match"),
    ({"namelist": {"fdda": {"gfdda_inname": "/setup/job.sh"}}}, "gfdda_inname is a text"),
    ({"namelist": {"time_control": {"restart": True}}}, "no setting of time_control"),
])
def test_what_names_a_program_a_file_or_a_folder_is_refused(place, port, top, words):
    status, said = port.ask(ensemble("root", **top))
    assert status == 422 and words in said["refused"]
    assert place.store.rows("SELECT * FROM runs") == [] and list((place.path / "runs/shared").iterdir()) == []


def test_a_document_for_another_package_is_refused(port):
    status, said = port.ask(ensemble("root"), package="curio.tides")
    assert (status, said) == (422, {"refused": f"{NAME} makes runs of curio.weather-simulations alone."})


# --- What an answer holds (rule 8) ----------------------------------------------------------------


def test_an_answer_has_the_shape_that_was_agreed(place, port):
    document = ensemble("root", {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}})
    run = port.ask(document)[1]["runs"][0]
    place.work.look()
    place.start(run)
    place.model(run, outputs=4)
    place.ends(run)
    place.round()
    status, said = port.ask(document)

    assert status == 200 and (said["protocol"], said["version"]) == (1, place.desk.version) and list(said) == ["protocol", "version", "runs"]
    for run in said["runs"]:
        assert list(run) == ["name", "from", "id", "state", "new", "step", "hours", "done", "left_s", "says", "files"]
        assert re.fullmatch(r"[0-9a-f]{16}", run["id"]) and run["state"] in ("unknown", "on hold", "waits its turn", "running", "done", "failed", "stopped")
        assert type(run["new"]) is bool and type(run["hours"]) is int and type(run["done"]) is int
        for file in run["files"]:
            assert list(file) == ["name", "sha256", "size"] and re.fullmatch(r"d\d\d/\d{8}T\d{4}Z\.tif", file["name"])
            status, headers, content = port.request("GET", f"/files/{file['sha256']}")
            assert status == 200 and len(content) == file["size"] == int(headers["Content-Length"]) and hashlib.sha256(content).hexdigest() == file["sha256"]
            assert headers["Connection"] == "close" and headers["Content-Type"] == "image/tiff"
    assert [len(run["files"]) for run in said["runs"]] == [4, 0]


def test_a_file_that_is_not_what_its_digest_says_is_not_given(place, port):
    run = port.ask(ensemble("root"))[1]["runs"][0]
    small = place.path / "results" / run["id"] / "d01/20220331T0000Z.tif"
    small.parent.mkdir(parents=True)
    small.write_bytes(b"whole")
    digest = hashlib.sha256(b"whole").hexdigest()
    place.store.add_file(run["id"], "d01/20220331T0000Z.tif", digest, 5, 1)
    assert port.request("GET", f"/files/{digest}")[::2] == (200, b"whole")

    small.write_bytes(b"other")
    assert port.request("GET", f"/files/{digest}")[0] == 404
    small.unlink()
    assert port.request("GET", f"/files/{digest}")[0] == 404


def test_no_file_but_one_of_an_answer_is_given(place, port):
    """Not one of the server's own that somebody knows the digest of."""
    for path in ("secrets/keys", "state/runs.sqlite", "secrets/server.key"):
        digest = hashlib.sha256((place.path / path).read_bytes()).hexdigest()
        assert port.request("GET", f"/files/{digest}")[0] == 404


def test_a_refusal_that_quotes_a_broken_letter_still_comes(port):
    document = ensemble("root")
    document["physics"]["cumulus"] = "Kane\ud800\x1b[2J"
    status, said = port.ask(document)
    assert status == 422 and "is not one of" in said["refused"] and said["refused"].replace("\n", "").isprintable()


def test_what_a_log_says_comes_as_plain_text_cut_short(place, port):
    run = port.ask(ensemble("root"))[1]["runs"][0]
    place.work.look()
    place.start(run)
    place.model(run, outputs=1)
    place.ends(run, "FAILED", "wrf: failed with code 1. Its last lines:\n<script>alert(1)</script>\r\n\x1b]0;title\x07\x00\x9b2J\u2028" + "line of the model\n" * 400)
    place.work.look()
    says = port.ask(ensemble("root"))[1]["runs"][0]["says"]

    assert len(says) <= 2000 and says.replace("\n", "").isprintable() and says.endswith("line of the model\nline of the model")
    assert says.splitlines()[:2] == ["wrf: failed with code 1. Its last lines:", "..."]
    place.start(run)
    place.ends(run, "FAILED", "wrf: failed with code 1. Its last lines:\n<script>alert(1)</script>\r\n\x1b]0;title\x07\x00\x9b2J")
    place.work.look()
    assert port.ask(ensemble("root"))[1]["runs"][0]["says"] == "wrf: failed with code 1. Its last lines:\n<script>alert(1)</script>\n]0;title 2J"


def test_an_answer_that_would_be_too_long_is_none(place, port, monkeypatch):
    document = ensemble(*[other(f"r{number}", number) for number in range(3)])
    assert port.ask(document)[0] == 200
    monkeypatch.setattr(service, "MOST_ANSWERED", 300)
    assert port.ask(document) == (503, {"refused": "The answer would be too long. Ask for fewer runs, hours or domains."})


def test_a_server_that_cannot_write_says_so_in_words(place, port):
    place.store.db.execute("DROP TABLE pointers")
    assert port.ask(ensemble("root")) == (503, {"refused": f"{NAME} cannot answer now."})
    place.desk.checks = type("Full", (), {"of": lambda *_: (_ for _ in ()).throw(TimeoutError())})()
    assert port.ask(ensemble("root"), send=False) == (503, {"refused": f"{NAME} is busy. Run this node again in a moment."})


def test_so_many_requests_are_worked_on_at_once_and_no_more(port, monkeypatch):
    for _ in range(service.MOST_AT_WORK):
        assert port.server.at_work.acquire(blocking=False)
    began = time.monotonic()
    assert port.ask(ensemble("root"), send=False)[0] == 503 and time.monotonic() - began < 10


def test_no_key_stands_in_what_the_server_prints(place, port, capfd):
    port.ask(ensemble("root"))
    port.request("GET", "/files/" + "0" * 64, key="4" * 64)
    with port.connect() as channel:
        channel.sendall(b"GET /files/" + KEY.encode() + b" HTTP/1.1\r\nAuthorization: Bearer " + KEY.encode() + b"\r\n\r\n")
        reads_nothing(channel, 2)
    said = "".join(capfd.readouterr())
    assert "ana, dev.example.org, asks for runs: 1, of which new: 1" in said and KEY not in said and "4" * 64 not in said


# --- The command's socket -------------------------------------------------------------------------


def test_the_command_reaches_the_server_on_a_socket_that_only_its_owner_may_open(place):
    commands = service.Commands(str(place.path / "commands.sock"), place.desk)
    threading.Thread(target=commands.serve_forever, args=(0.05,), daemon=True).start()
    place.ask(ensemble("root"))
    place.queue.refuses = "slurmctld is away"

    assert (place.path / "commands.sock").stat().st_mode & 0o777 == 0o600
    said = {line: json.loads(service.tell(line, str(place.path / "commands.sock"))) for line in ('{"do": "list"}', '{"do": "start", "number": 1}', "nonsense", "[]")}
    assert "1    root" in said['{"do": "list"}']["text"]
    assert said['{"do": "start", "number": 1}'] == {"refused": "This needs the queue, and the queue does not answer: slurmctld is away."}
    assert all("refused" in said[line] for line in ("nonsense", "[]"))
    commands.shutdown()
    commands.server_close()
