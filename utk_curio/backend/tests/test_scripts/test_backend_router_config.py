"""The nginx config the launcher writes at each start of several backend
processes (``utk_curio/cli/backend_group.nginx_config``).

nginx sends each request and socket to the process that owns its dataflow, by
the rule the owner guard checks (``backend_processes.shard_of``): the key is
the ``X-Curio-Dataflow`` header, else the ``dataflow`` query argument (a
socket's handshake), else a dataflow id after ``/projects/`` or
``/dataflows/`` in the path; its first two hex digits name the process, and a
request with no key goes to the home process. It keeps the flows the backend
serves today: no cap on a body, nothing buffered either way, an hour for an
event stream or a run's keepalive, WebSocket upgrades, the 60 s deadline for
a request's head, the address it was reached from added to
``X-Forwarded-For``, and a buffer for an answer's head that holds a table's
column headers on the routes that pass its Arrow rows on, nginx's default
for every other request and socket. Calls between the backends never go
through it.

What the config says is read here as text, and real nginx checks each count's
config (``nginx -t``): the CI image installs nginx (Dockerfile), and the
backend suite runs inside it. How requests travel through it is
``test_backend_router_nginx.py``. The launcher's module is imported inside
each test, so a checkout without it fails each test on its own.
"""
from __future__ import annotations

import importlib
import re
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

#: Every two-hex-digit start of a dataflow id.
PREFIXES = [f"{lead:02x}" for lead in range(256)]
#: One line of the map from a key's first two hex digits to a process.
_MAP_LINE = re.compile(r'^\s*"~\*\^\(\?:([0-9a-f|]+)\)"\s+curio_backend_(\d+);\s*$', re.M)


def _backend_group():
    return importlib.import_module("utk_curio.cli.backend_group")


def _config(processes: int, folder: Path, *, host: str = "127.0.0.1", port: int = 5999):
    """The config of a start of *processes*, its processes on ports 7000 and
    up, and the ports."""
    ports = [7000 + number for number in range(processes)]
    folder.mkdir(parents=True, exist_ok=True)
    return _backend_group().nginx_config(host=host, port=port, ports=ports, folder=folder), ports


def _block(text: str, opening: str) -> str:
    """The block of *text* that starts at the line *opening*, braces matched."""
    at = text.index(opening)
    depth = 0
    for index in range(text.index("{", at), len(text)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth == 0:
            return text[at:index + 1]
    raise AssertionError(f"the block {opening!r} never closes")


@pytest.mark.parametrize("processes", [1, 2, 4, 8])
def test_every_two_digit_prefix_goes_to_the_process_shard_of_names(processes, tmp_path):
    from utk_curio.common.backend_processes import shard_of

    text, ports = _config(processes, tmp_path)

    routed: dict[str, int] = {}
    for prefixes, number in _MAP_LINE.findall(_block(text, "map $curio_key $curio_backend")):
        for prefix in prefixes.split("|"):
            assert prefix not in routed, f"the prefix {prefix} is mapped twice"
            routed[prefix] = int(number)
    expected = {prefix: shard_of(f"{prefix}000000-0000-4000-8000-000000000000", processes) for prefix in PREFIXES}
    assert routed == expected, "the router and the owner guard disagree on which process owns a dataflow"
    # A key whose first two characters are not hex digits, and no key, is home's.
    assert re.search(r"map \$curio_key \$curio_backend \{\s*default curio_backend_0;", text), (
        "a request with no dataflow must go to the home process"
    )
    for number, port in enumerate(ports):
        upstream = _block(text, f"upstream curio_backend_{number} ")
        assert f"server 127.0.0.1:{port};" in upstream
    assert "upstream curio_backend_" + str(processes) + " " not in text


def _routed(owners: str, key: str) -> int:
    """The process the map *owners* sends the key *key* to, as nginx reads a
    map: its regular expressions in order, case aside, the first that
    matches; with none, its default."""
    for prefixes, number in _MAP_LINE.findall(owners):
        if re.match(rf"(?:{prefixes})", key, re.IGNORECASE):
            return int(number)
    return int(re.search(r"default curio_backend_(\d+);", owners).group(1))


@pytest.mark.parametrize("processes", [1, 2, 4, 8])
def test_an_id_made_for_a_process_goes_to_that_process(processes, tmp_path):
    """A new dataflow's id is made for the process the placement of new
    dataflows picks (``backend_processes.dataflow_id_on``), and the router
    sends it there, as it sends every id."""
    from utk_curio.common.backend_processes import dataflow_id_on

    text, _ = _config(processes, tmp_path)
    owners = _block(text, "map $curio_key $curio_backend")

    wrong = {}
    for process in range(processes):
        for _ in range(16):
            made = dataflow_id_on(process, processes)
            if _routed(owners, made) != process:
                wrong[made] = (process, _routed(owners, made))
    assert wrong == {}, f"the router sends these ids elsewhere, (made for, sent to): {wrong}"


def test_the_key_is_the_header_else_the_query_else_a_dataflow_id_in_the_path(tmp_path):
    text, _ = _config(2, tmp_path)

    header = _block(text, "map $http_x_curio_dataflow $curio_key")
    query = _block(text, "map $arg_dataflow $curio_key_from_query")
    path = _block(text, "map $uri $curio_key_from_path")
    # A request that sends the header is routed by it; one that sends none
    # falls to the query, and one with neither to the path.
    assert re.search(r'^\s*""\s+\$curio_key_from_query;', header, re.M), header
    assert re.search(r"^\s*default\s+\$http_x_curio_dataflow;", header, re.M), header
    assert re.search(r'^\s*""\s+\$curio_key_from_path;', query, re.M), query
    assert re.search(r"^\s*default\s+\$arg_dataflow;", query, re.M), query
    assert re.search(r'^\s*default\s+"";', path, re.M), path
    # Only a whole dataflow id after /projects/ or /dataflows/ names one:
    # /api/projects/defaults starts with two hex digits too.
    assert "projects|dataflows" in path and "{8}-" in path and "{12}" in path, path


def test_the_router_keeps_the_flows_the_backend_serves_today(tmp_path):
    from utk_curio.common.request_deadline import REQUEST_START_TIMEOUT_S

    folder = tmp_path / "backend-router"
    text, ports = _config(4, folder)

    for line, why in (
        ("client_max_body_size 0;", "dataset imports and 2 GiB model packages have no cap"),
        ("proxy_request_buffering off;", "an upload reaches the backend as it comes"),
        ("proxy_buffering off;", "turn and run event streams reach the page as they come"),
        ("proxy_read_timeout 3600s;", "a run's stream and /processPythonCode's keepalive spaces"),
        ("proxy_send_timeout 3600s;", "a long upload to a backend that reads it as it goes"),
        ("send_timeout 3600s;", "a long download or stream to a slow page"),
        ("client_body_timeout 3600s;", "a long upload from a slow page"),
        (f"client_header_timeout {REQUEST_START_TIMEOUT_S}s;",
         "a connection that sends no request head goes at the backend's own deadline"),
        ("worker_rlimit_nofile 65536;", "nginx holds two open files a connection"),
        ("proxy_http_version 1.1;", "WebSockets and kept upstream connections"),
        ("proxy_set_header Upgrade $http_upgrade;", "a socket's WebSocket upgrade"),
        ("proxy_set_header Connection $curio_connection;", "a socket's WebSocket upgrade"),
        ("proxy_set_header Host $http_host;", "the backend sees the host the page asked for"),
        ("proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", "the limits per visitor address"),
        ("daemon off;", "the launcher holds nginx as one of its servers"),
    ):
        # Each a directive of its own: send_timeout is also the end of proxy_send_timeout.
        assert re.search(rf"^\s*{re.escape(line)}", text, re.M), f"the config lacks {line!r}: {why}"
    for number in range(4):
        upstream = _block(text, f"upstream curio_backend_{number} ")
        assert re.search(r"^\s*keepalive \d+;", upstream, re.M), f"no kept connections to process {number}"
        kept = re.search(r"^\s*keepalive_timeout (\d+)s;", upstream, re.M)
        # A kept connection nginx reuses after the backend closed it fails its
        # request: nginx lets go first.
        assert kept and int(kept.group(1)) < REQUEST_START_TIMEOUT_S, upstream
    # Every file nginx writes is in the router's own folder, whose path is
    # quoted: a state folder's path may hold a space.
    for directive in ("pid", "client_body_temp_path", "proxy_temp_path", "fastcgi_temp_path",
                      "uwsgi_temp_path", "scgi_temp_path"):
        found = re.search(rf'^\s*{directive} "([^"]+)";', text, re.M)
        assert found and Path(found.group(1)).parent == folder, f"{directive} is not in {folder}"
    assert "listen 127.0.0.1:5999" in text


def test_the_backends_calls_to_each_other_never_go_through_nginx(tmp_path):
    text, _ = _config(2, tmp_path)
    internal = _block(text, "location ^~ /internal/")
    assert re.search(r"^\s*return 404;", internal, re.M), internal
    assert "proxy_pass" not in internal, "nginx proxies /internal, the backends' route to each other"


#: A dataflow id, in the paths of a project's routes.
_A_DATAFLOW = "403a5c1e-0b4d-4c8e-9a7f-2d6b8e1c5a90"
#: The routes that pass a table's Arrow rows on to the page
#: (``api/routes.relay_artifact``), and routes beside them that do not.
ARROW_ROWS = ("/get", f"/api/projects/{_A_DATAFLOW}/outputs/get", f"/api/projects/{_A_DATAFLOW}/dashboard/outputs/get")
NOT_ARROW_ROWS = ("/", "/get-preview", "/getx", "/raster", "/socket.io/", f"/api/projects/{_A_DATAFLOW}",
                  f"/api/projects/{_A_DATAFLOW}/outputs/get-preview",
                  f"/api/projects/{_A_DATAFLOW}/dashboard/outputs/get-preview",
                  f"/api/projects/{_A_DATAFLOW}/x/outputs/get", f"/x/api/projects/{_A_DATAFLOW}/outputs/get")
#: The directives of the buffers nginx reads an answer's head and body in.
_BUFFERS = ("proxy_buffer_size", "proxy_buffers", "proxy_busy_buffers_size")


def test_only_the_routes_that_pass_a_tables_arrow_rows_on_take_a_buffer_for_its_column_headers(tmp_path):
    """An answer's head must fit in nginx's ``proxy_buffer_size``, and a
    table's Arrow rows come with four header lines of its columns of up to
    64 KiB each. With buffering off nginx holds one such buffer for each
    request it passes on and two for a WebSocket, so only the location of the
    routes that pass the rows on sets the buffers, and every other request and
    socket keeps nginx's default (``test_backend_router_nginx.py`` passes the
    rows on through each route)."""
    text, _ = _config(4, tmp_path)
    regexes = re.findall(r"^\s*location ~ (\S+) \{", text, re.M)
    assert len(regexes) == 1, f"the config has {len(regexes)} location(s) of a regex: {regexes}"
    arrow = _block(text, f"location ~ {regexes[0]} ")

    assert [route for route in ARROW_ROWS if not re.search(regexes[0], route)] == []
    assert [route for route in NOT_ARROW_ROWS if re.search(regexes[0], route)] == []
    assert [re.findall(rf"^\s*{name} ([^;]+);", arrow, re.M) for name in _BUFFERS] == [["260k"], ["2 260k"], ["260k"]]
    assert re.search(r"^\s*proxy_pass http://\$curio_backend;", arrow, re.M), arrow
    elsewhere = text.replace(arrow, "")
    assert [name for name in _BUFFERS if re.search(rf"^\s*{name}\s", elsewhere, re.M)] == [], (
        "a buffer of the Arrow rows' routes is set for every request and socket"
    )


@pytest.mark.parametrize("host, listen", [("0.0.0.0", "listen 0.0.0.0:5999"), ("::", "listen [::]:5999"),
                                          ("localhost", "listen localhost:5999")])
def test_nginx_listens_where_the_backend_would(tmp_path, host, listen):
    text, _ = _config(2, tmp_path, host=host)
    assert listen in text


def test_the_router_folder_is_in_the_state_folder():
    backend_group = _backend_group()
    assert backend_group.router_folder({"CURIO_STATE_DIR": "/state"}) == Path("/state/backend-router")
    assert backend_group.router_folder({"CURIO_LAUNCH_CWD": "/app"}) == Path("/app/.curio/backend-router")


def _a_free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.parametrize("processes, state", [(1, "state"), (2, "state"), (4, "state"), (8, "state"),
                                               (2, "a state folder")])
def test_nginx_takes_the_config(processes, state, tmp_path):
    nginx = shutil.which("nginx")
    assert nginx, "nginx is not on PATH; the Docker image installs it, and the backend suite runs in that image"
    folder = tmp_path / state / "backend-router"
    text, _ = _config(processes, folder, port=_a_free_port())
    config = folder / "nginx.conf"
    config.write_text(text, encoding="utf-8")

    checked = subprocess.run([nginx, "-t", "-c", str(config), "-e", "stderr"],
                             capture_output=True, text=True, timeout=60)

    assert checked.returncode == 0, f"nginx refused the config of {processes} process(es):\n{checked.stderr}\n{text}"
