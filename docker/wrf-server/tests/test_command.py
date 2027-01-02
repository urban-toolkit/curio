"""The command wrf on the machine itself, with a docker that is none: what of the server's answer reaches another command."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

WRF = Path(__file__).resolve().parents[1] / "wrf"
RUN = "0123456789abcdef"


@pytest.fixture
def machine(tmp_path):
    """A machine whose docker writes down what it is asked, and gives the answers that a test sets for each container."""
    docker = tmp_path / "docker"
    docker.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
here = Path({str(tmp_path)!r})
with (here / "asked").open("a") as out:
    out.write(json.dumps(sys.argv[1:]) + "\\n")
answers = json.loads((here / "answers").read_text())
word = next(word for word in ("tell", "squeue", "release", "inspect") if word in sys.argv)
said = answers.get(word, "")
sys.stderr.write(answers.get("error", "Error response from daemon: No such container: wrf-service") + "\\n" if said is None else "")
sys.stdout.write(said or "")
sys.exit(said is None)
""")
    docker.chmod(0o755)
    place = tmp_path / "wrf"
    (place / "land").mkdir(parents=True)
    (place / "land/ready").touch()
    (place / "secrets").mkdir()
    (place / "secrets/keys").touch(mode=0o600)
    (place / "secrets/server.crt").write_text("-----BEGIN CERTIFICATE-----\nMIIB\nAAAA\n-----END CERTIFICATE-----\n")
    (place / "settings").write_text("NAME=weather.example.edu\nALLOW=192.0.2.10\nPORT=8443\n")

    def run(*words, named=True, command=(sys.executable, WRF), **answers):
        (tmp_path / "answers").write_text(json.dumps({word: said if isinstance(said, str | None) else json.dumps(said) for word, said in answers.items()}))
        (tmp_path / "asked").write_text("")
        done = subprocess.run([*command, *words], capture_output=True, text=True,
                              env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"), **({"WRF_PLACE": str(place)} if named else {})})
        return done, [json.loads(line) for line in (tmp_path / "asked").read_text().splitlines()]

    run.place, run.home = place, tmp_path / "home/wrf"
    return run


def test_a_start_releases_the_one_job_of_the_run_that_the_server_named(machine):
    done, asked = machine("start", "12", tell={"id": RUN, "text": " 12   root   starts now"}, squeue="7\n")

    me = ["exec", "--user", f"{os.getuid()}:{os.getgid()}", "wrf-queue"]
    assert (done.returncode, done.stdout) == (0, " 12   root   starts now\n")
    assert asked == [["exec", "wrf-service", "python3", "/app/server.py", "tell", '{"do": "start", "number": 12}'],
                     [*me, "squeue", "--noheader", "--states=PENDING", f"--name={RUN}", "--format=%i"], [*me, "scontrol", "release", "7"]]


@pytest.mark.parametrize("run", ["../../door", "0123456789abcdeg", RUN + "\n", "--all", "", None, 12, [RUN], "0" * 17])
def test_an_id_that_is_none_reaches_no_other_command(machine, run):
    done, asked = machine("start", "12", tell={"id": run, "text": "starts now"}, squeue="7\n")
    assert done.returncode and "starts now" not in done.stdout and len(asked) == 1


def test_a_run_that_needs_no_job_releases_none(machine):
    done, asked = machine("start", "12", tell={"text": " 12   root   is whole, and its hours are read again"}, squeue="7\n")
    assert (done.returncode, done.stdout, len(asked)) == (0, " 12   root   is whole, and its hours are read again\n", 1)


@pytest.mark.parametrize("jobs", ["", "7\n8\n", "7;reboot\n", "--all\n", "jobname=x\n"])
def test_what_is_no_number_of_one_job_is_not_released(machine, jobs):
    done, asked = machine("start", "12", tell={"id": RUN, "text": "starts now"}, squeue=jobs)
    assert done.returncode and done.stdout.startswith("Run 12 is not released.") and not any("release" in words for words in asked)


def test_no_control_character_of_an_answer_reaches_the_terminal(machine):
    done, _asked = machine(tell={"text": "a\x1b]0;title\x07b\x9b2J\rc\u202e\nnext line"})
    assert done.stdout == "a ]0;title b 2J c \nnext line\n"
    done, _asked = machine("show", "1", tell={"refused": "\x1b[2Jno"})
    assert (done.returncode, done.stdout) == (1, " [2Jno\n")


@pytest.mark.parametrize("words", [("start",), ("start", "all"), ("start", "-1"), ("stop", "12;reboot"), ("drop", "--of"), ("explode", "1"), ("key",),
                                   ("start", "1" * 10)])
def test_what_it_does_not_know_it_asks_nobody(machine, words):
    done, asked = machine(*words, tell={"text": "yes"})
    assert done.returncode and asked == [] and "wrf start 12 13" in done.stderr


def test_a_server_that_does_not_answer_is_said_to_be_silent(machine):
    for said in (None, "no json", "[]"):
        done, _asked = machine(tell=said)
        assert done.returncode and done.stderr.startswith("The server does not answer.")


def test_no_run_starts_without_the_land_data(machine):
    (machine.place / "land/ready").unlink()
    done, asked = machine("start", "12", tell={"id": RUN, "text": "starts now"}, squeue="7\n")
    assert done.returncode and asked == [] and "get_data.sh brings it" in done.stderr


def test_the_server_that_is_here_tells_its_folder_when_nobody_names_it(machine):
    shutil.copytree(machine.place, machine.home)  # a folder that no server uses
    (machine.place / "land/ready").unlink()
    about = f"PATH=/usr/bin\nWRF_NAME=weather.example.edu\nWRF_PLACE={machine.place}\n"

    done, asked = machine("start", "12", named=False, inspect=about, tell={"id": RUN, "text": "starts now"}, squeue="7\n")
    assert done.returncode and "get_data.sh brings it" in done.stderr and [words[:2] for words in asked] == [["container", "inspect"]]
    (machine.place / "land/ready").touch()
    assert machine("start", "12", named=False, inspect=about, tell={"id": RUN, "text": "starts now"}, squeue="7\n")[0].returncode == 0
    assert machine("key", "dev.example.org", named=False, inspect=about)[0].returncode == 0
    assert (machine.place / "secrets/keys").read_text().startswith("dev.example.org ") and (machine.home / "secrets/keys").read_text() == ""


def test_the_land_data_comes_to_the_folder_of_the_server_that_is_here(machine):
    command, about = ("bash", WRF.with_name("get_data.sh")), f"WRF_PLACE={machine.place}\n"
    done, _asked = machine(command=command, named=False, inspect=about)
    assert (done.returncode, done.stdout) == (0, "The land data is here.\n") and not machine.home.exists()


def test_without_a_server_the_folder_is_the_one_in_the_home_and_a_silent_docker_names_none(machine):
    command = ("bash", WRF.with_name("place.sh"))
    assert machine(command=command, named=False, inspect=None)[0].stdout == f"{machine.home}\n"
    assert machine(command=command, named=False, inspect="PATH=/usr/bin\n")[0].stdout == f"{machine.home}\n"
    assert machine(command=command)[0].stdout == f"{machine.place}\n"
    done, _asked = machine("key", "dev.example.org", named=False, inspect=None, error="Cannot connect to the Docker daemon")
    assert done.returncode and done.stderr == "Docker does not say where the server's folder is. Cannot connect to the Docker daemon\n"


def test_a_key_is_made_once_and_printed_as_a_section_of_the_servers_file(machine):
    first, asked = machine("key", "dev.example.org")
    again, _asked = machine("key", "dev.example.org")
    flow, _asked = machine("key", "flow.example.org")

    found = re.fullmatch(r"\[weather\.example\.edu\]\nport=8443\nkey=([0-9a-f]{64})\ncertificate=MIIBAAAA\n", first.stdout)
    assert found and again.stdout == first.stdout and flow.stdout != first.stdout and asked == []
    lines = (machine.place / "secrets/keys").read_text().splitlines()
    assert lines[0] == f"dev.example.org {found[1]}" and [line.split()[0] for line in lines] == ["dev.example.org", "flow.example.org"]
    for name in ("Dev.example.org", "dev example", "dev\nflow", "-dev", ""):
        assert machine("key", name)[0].returncode


def test_a_new_key_gets_a_line_of_its_own_when_the_last_one_has_no_end(machine):
    keys = machine.place / "secrets/keys"
    keys.write_text(f"dev.example.org {'5' * 64}")
    flow, _asked = machine("key", "flow.example.org")

    made = re.search(r"^key=(.*)$", flow.stdout, re.M)[1]
    assert keys.read_text() == f"dev.example.org {'5' * 64}\nflow.example.org {made}\n"


@pytest.mark.parametrize("line", ["flow.example.org", "flow.example.org  ", "flow.example.org " + "6" * 63, "6" * 64, f"flow.example.org {'6' * 64} dev", f"# flow.example.org {'6' * 64}",
                                  f"#flow.example.org {'6' * 64}", f"flow.example.org {'G' * 64}", f"flow.example.org {'6' * 64}dev.example.net {'7' * 64}"])
def test_a_line_that_is_no_name_and_key_stops_the_command_which_names_it_and_not_the_key(machine, line):
    keys = machine.place / "secrets/keys"
    text = f"dev.example.org {'5' * 64}\n\n{line}\n"
    keys.write_text(text)
    done, _asked = machine("key", "new.example.org")

    assert done.returncode and done.stderr == f"Line 3 of {keys} is not the name of a Curio and its key. Mend it, or take it out.\n"
    assert done.stdout == "" and keys.read_text() == text
