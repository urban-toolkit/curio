"""The servers' file that ``--run-servers-file`` names: one section for each server
this Curio may ask for runs (``utk_curio/common/run_servers.py``).

Every refusal names the file and the section, the line or the word, never a
value. The keys and certificates are made for each run of the tests.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.tests._support.run_server import RunServer
from utk_curio.common import run_servers
from utk_curio.common.run_servers import ServersFileError

NAME = "runs.example.test"


@pytest.fixture(scope="module")
def server():
    """A server that listens nowhere: its section, its key and its certificate."""
    made = RunServer(NAME)
    made.port = 8443
    return made


def _read(tmp_path, text):
    path = tmp_path / "run-servers"
    path.write_text(text, encoding="utf-8")
    return run_servers.read_servers_file(path)


class TestWhatTheFileHolds:
    def test_each_section_is_a_server_by_its_name(self, tmp_path, server):
        other = RunServer("192.0.2.7")

        found = _read(tmp_path, f"# Whom this Curio may ask.\n{server.section}\n; Another.\n{other.section}")

        assert list(found) == [NAME, "192.0.2.7"]
        assert (found[NAME].name, found[NAME].port) == (NAME, 8443)
        assert (found[NAME].key, found[NAME].certificate) == (server.key, server.certificate)
        assert found["192.0.2.7"].key == other.key != server.key

    def test_a_section_with_no_port_is_a_server_on_443(self, tmp_path, server):
        assert _read(tmp_path, server.section.replace("port=8443\n", ""))[NAME].port == 443

    def test_the_key_and_the_certificate_stay_out_of_the_repr(self, tmp_path, server):
        said = repr(_read(tmp_path, server.section))

        assert NAME in said and server.key not in said and repr(server.certificate) not in said


#: What a file may not say: how each departs from a right one, and what the
#: refusal says of it. ``KEY`` and ``CERTIFICATE`` stand for the server's own.
WRONG = {
    "no section": (lambda text: text.partition("\n")[2], "line 1 of the run servers file"),
    "nothing": (lambda text: "", "names no server"),
    "a section twice": (lambda text: text * 2, f"has the section [{NAME}] twice"),
    "a word twice": (lambda text: text + "port=8444\n", "gives port twice"),
    "another word": (lambda text: text + "url=KEY\n", "has 'url', which is not one of port, key, certificate"),
    "a default section": (lambda text: "[DEFAULT]\nport=1\n" + text, "which is not a server"),
    "a name in capitals": (lambda text: text.replace("[runs", "[Runs"), "is not named by a host's name in lower case"),
    "a name with its port": (lambda text: text.replace("test]", "test:8443]"), "is not named by a host's name"),
    "a URL for a name": (lambda text: text.replace("[", "[https://"), "is not named by a host's name"),
    "a name with a space": (lambda text: text.replace("[runs", "[runs "), "is not named by a host's name"),
    "no name": (lambda text: text.replace(NAME, " "), "has no name"),
    "port 0": (lambda text: text.replace("8443", "0"), "has a port that is no number from 1 to 65535"),
    "port 65536": (lambda text: text.replace("8443", "65536"), "has a port that is no number"),
    "an empty port": (lambda text: text.replace("8443", ""), "has a port that is no number"),
    "no key": (lambda text: text.replace("key=KEY\n", ""), "has no key of 64 hex digits"),
    "a short key": (lambda text: text.replace("KEY", "ab" * 31), "has no key of 64 hex digits"),
    "no certificate": (lambda text: text.partition("certificate=")[0], "has no certificate that is DER in base64"),
    "a certificate that is none": (lambda text: text.replace("CERTIFICATE", "bm9uZQ=="), "has no certificate"),
    "one that is no base64": (lambda text: text.replace("CERTIFICATE", "*CERTIFICATE"), "has no certificate"),
}


class TestWhatStopsTheStart:
    @pytest.mark.parametrize("harm, said", WRONG.values(), ids=WRONG)
    def test_a_file_it_cannot_use_says_why_without_a_value(self, tmp_path, server, harm, said):
        certificate = server.section.partition("certificate=")[2].strip()
        right = server.section.replace(server.key, "KEY").replace(certificate, "CERTIFICATE")

        with pytest.raises(ServersFileError) as refused:
            _read(tmp_path, harm(right).replace("KEY", server.key).replace("CERTIFICATE", certificate))

        message = str(refused.value)
        assert said in message and str(tmp_path / "run-servers") in message, message
        assert server.key not in message and certificate[:20] not in message, message

    def test_a_certificate_on_two_lines_is_not_repeated(self, tmp_path, server):
        """The second line of a value, with an = in it, reads as another word."""
        first, second = server.section.strip()[:-80], server.section.strip()[-80:]

        with pytest.raises(ServersFileError) as refused:
            _read(tmp_path, f"{first}\n{second}==\n")

        assert second.lower()[:20] not in str(refused.value).lower()

    def test_a_missing_or_unreadable_file(self, tmp_path):
        with pytest.raises(ServersFileError, match="does not exist"):
            run_servers.read_servers_file(tmp_path / "no-such-file")
        # A directory cannot be read as a file, even by root, which CI runs as.
        with pytest.raises(ServersFileError, match="cannot be read"):
            run_servers.read_servers_file(tmp_path)


class TestWhatAPersonTypes:
    @pytest.mark.parametrize("address", [
        NAME, NAME.upper(), f"  {NAME} ", f"https://{NAME}", f"HTTPS://{NAME}/", f"{NAME}/", f"\t{NAME}/\n",
    ])
    def test_a_servers_name_stands_for_it(self, server, address):
        found = server.servers()

        assert run_servers.typed(address, found) is found[NAME]

    @pytest.mark.parametrize("address", [
        "", " ", "https://", "/", f"{NAME}:8443", f"{NAME}.", f"http://{NAME}", f"{NAME}/runs", f"{NAME}//",
        f"https://https://{NAME}", f"someone@{NAME}", f"{NAME}?a", f"{NAME}#a", f"{NAME}\x00", f"x.{NAME}",
        "localhost", "127.0.0.1", "[::1]", "169.254.169.254", "file:///etc/passwd", "runs", NAME.replace("x", "х"),
    ])
    def test_anything_else_stands_for_none(self, server, address):
        assert run_servers.typed(address, server.servers()) is None
