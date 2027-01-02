"""Playwright E2E: weather runs on a server, from the address a person types to
the hours that come back.

WRF Settings holds an ensemble of three runs, and WRF Runs below it sends them to
a server. A Simple View shows how far each run is, and a chart below an Ensemble
Over Time the rain of its finished hours. The server is the tests' own
(``_support/run_server.py``), which computes nothing: the test says how far its
runs are, and makes their hours, a map of a few cells each. It is one trip:

1. Ana types the server's address and presses Run All. Each run is at the server
   once and waits on hold there, and WRF Runs says which are new, and where.
2. Her next Run All sends nothing, and uses the stored result.
3. She leaves. One run comes to its end, the next one is on its way and the last
   one waits its turn. As she opens the dataflow WRF Runs alone is out of date,
   and nothing runs by itself. Her Run All says that nothing was restarted, and
   shows how far each run is, and its rain so far.
4. She comes back with nothing new at the server, and all is up to date.
5. Curio is emptied while the server goes on. She signs in anew and loads the file
   of her dataflow. Her Run All finds the same three runs, with their hours.

Who else sends runs is in ``test_runs/test_who_sends_weather_runs.py``, and what
WRF Runs makes of an answer in ``test_packages/test_weather_simulations_package.py``.
"""

from __future__ import annotations

import base64
import json
import math
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from playwright.sync_api import expect

from utk_curio.backend.app.testing.in_flight import RESET_WAIT_SECONDS

from .test_package_documents_e2e import _output
from .test_widget_tags_e2e import _open_tab, _panel
from .utils import (
    REPO_ROOT,
    SandboxRuns,
    api_json,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    require_owner_view,
    run_all_and_wait,
    save_workflow_test_screenshot,
    stub_login_and_enter_workflow,
    upload_workflow,
    wait_for_node_settled,
)

pytestmark = pytest.mark.accounts

NAME = "Weather runs on a server"
WEATHER, ENSEMBLES = (Path(REPO_ROOT, "packages", name) for name in ("curio.weather-simulations@1", "curio.ensembles@1"))
SETTINGS, RUNS, STATE, OVER_TIME, RAIN, CHART = (
    "wrf-settings", "wrf-runs", "state-of-the-runs", "ensemble-over-time", "rain", "chart")
START, HOURS = datetime(2030, 1, 31), 6
DOCUMENT = {
    "server": "[!! server !!]",
    "period": {"start": f"{START:%Y-%m-%dT%H:%M}Z", "hours": HOURS},
    "domains": {"cellSize": 12000, "boxes": [[-45, -24, -42, -22]]},
    "boundaryData": "GFS",
    "physics": {"microphysics": "Kessler", "cumulus": "Kain-Fritsch", "boundaryLayer": "MYNN3", "surfaceLayer": "MM5",
                "landSurface": "Noah-MP"},
    "runs": [
        {"name": "root"},
        {"name": "wsm6", "from": "root", "physics": {"microphysics": "WSM6"}},
        {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}},
    ],
}
#: A node that hands on the rain of each run, and prints it hour by hour.
OF_THE_RAIN = """import json

rows = [!! input_0:runs !!]
rain = rows[rows["variable"] == "rain"]
print(json.dumps({run: its["value"].round(2).tolist() for run, its in rain.groupby("run")}))
return rain"""
LINES = {
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json", "width": "container", "height": "container",
    "mark": {"type": "line", "point": True},
    "encoding": {
        "x": {"field": "time", "type": "temporal", "title": None},
        "y": {"field": "value", "type": "quantitative", "title": "mm in the hour"},
        "color": {"field": "run", "type": "nominal"},
    },
}

#: What State of the runs shows of each: run, from, state, hours and says.
ON_HOLD = [(run, parent, "on hold", "0 of 6", "waits for its start")
           for run, parent in (("root", "null"), ("wsm6", "root"), ("bmj", "root"))]
HOURS_LATER = [
    ("root", "null", "done", "6 of 6", "null"),
    ("wsm6", "root", "running", "3 of 6", "about 25 minutes left"),
    ("bmj", "root", "waits its turn", "0 of 6", "starts after wsm6"),
]
#: The same at the server.
AT_THE_SERVER = [{"name": run, "state": state} for run, _parent, state, *_more in HOURS_LATER]
NOT_RESTARTED = "Nothing was restarted on localhost: 1 run is done, 1 is running, 1 waits its turn."
#: The rain in the hours of each run that has some.
RAINED = json.dumps({"root": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0], "wsm6": [0.0, 2.0, 4.0, 6.0]})


def _dataflow() -> dict:
    """The dataflow, with new nodes of both packages. WRF Settings holds :data:`DOCUMENT`, and Ensemble Over Time
    takes the runs as the package's README has it."""
    def node(node_id: str, x: int, y: int, node_type: str, content: str = "", widgets=(), **more) -> dict:
        return {"id": node_id, "type": node_type, "x": x, "y": y, "content": content, "goal": "", "in": "DEFAULT",
                "out": "DEFAULT", "metadata": {"keywords": [], "widgets": list(widgets)}, **more}

    def of_a_package(node_id: str, x: int, y: int, package: Path, change=lambda content: content) -> dict:
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        [new] = [template for template in manifest["templates"] if template["id"] == node_id]
        content = change((package / new["source"]).read_text(encoding="utf-8"))
        return node(node_id, x, y, f"{manifest['id']}/{node_id}", content, new["widgets"])

    def takes_the_fields(code: str) -> str:
        assert code.count("runs=input_0,") == 1, code
        return code.replace("runs=input_0,", 'runs=input_0["fields"],')

    nodes = [
        of_a_package(SETTINGS, 0, 0, WEATHER, lambda _new: json.dumps(DOCUMENT, indent=2)),
        of_a_package(RUNS, 620, 0, WEATHER),
        node(STATE, 620, 430, "curio.builtin/vis-simple", title="State of the runs", width=600),
        of_a_package(OVER_TIME, 1320, 0, ENSEMBLES, takes_the_fields),
        node(RAIN, 1940, 0, "curio.builtin/python-computation", OF_THE_RAIN, title="Rain of each run"),
        node(CHART, 1320, 430, "curio.builtin/vis-vega", json.dumps(LINES, indent=2), title="Rain over the area"),
    ]
    feeds = ((SETTINGS, RUNS), (RUNS, STATE), (RUNS, OVER_TIME), (OVER_TIME, RAIN), (RAIN, CHART))
    return {"dataflow": {
        "name": NAME, "task": "", "packages": [WEATHER.name, ENSEMBLES.name], "datasets": [], "nodes": nodes,
        "edges": [{"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
                   "sourceHandle": "out", "targetHandle": "in"} for source, target in feeds],
    }}


def _files(hours: int, rain: float) -> dict[str, str]:
    """What the server has of a run that came *hours* far: a file for its start and for each hour, by name and in
    base64. A few cells hold the same rain, *rain* mm more in each hour than in the one before, and a temperature."""
    import numpy as np
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    a_few_cells = {
        "driver": "GTiff", "width": 4, "height": 3, "count": 2, "dtype": "float32", "nodata": math.nan,
        "crs": "EPSG:3857", "transform": from_origin(-4_900_000, -2_600_000, 12_000, 12_000), "compress": "deflate",
    }
    files = {}
    for hour in range(hours + 1):
        with MemoryFile() as memory:
            with memory.open(**a_few_cells) as made:
                bands = (("rain", "mm", hour * rain), ("temperature", "degC", 20))
                for band, (name, unit, value) in enumerate(bands, start=1):
                    made.write(np.full((3, 4), value, "float32"), band)
                    made.set_band_description(band, name)
                    made.update_tags(band, unit=unit)
            time = START + timedelta(hours=hour)
            files[f"d01/{time:%Y%m%dT%H%MZ}.tif"] = base64.b64encode(memory.read()).decode("ascii")
    return files


@pytest.fixture()
def server(current_server):
    """``server(**told)``: the tests' server of runs, told how its runs stand now, and what it says of itself
    (``/api/testing/run-server``)."""
    def call(method: str = "POST", **told) -> dict:
        return api_json(f"{current_server}/api/testing/run-server", "", method=method, payload=told)

    call()
    yield call
    call("DELETE")


def _senders(told: dict) -> list[str]:
    """Who sent runs, once for each time."""
    return [asked["asker"]["name"] for asked in told["asked"] if asked["send"]]


def _prints(page, node_id: str, text: str) -> None:
    expect(_output(page, node_id)).to_contain_text(text, timeout=30000)


def _shows(page, rows: list[tuple]) -> None:
    """State of the runs shows *rows*, in the first of its two tabs."""
    expect(node_locator(page, STATE).locator("tbody tr")).to_contain_text(["".join(row) for row in rows], timeout=60000)


def _says(page, node_id: str, word: str) -> None:
    """The header of a node says *word* of its result, and has the check mark of one that holds only with Done."""
    header = node_locator(page, node_id)
    expect(header.locator("[data-curio-node-status-word]")).to_have_text(word, timeout=60000)
    expect(header.locator('[data-curio-node-icon] [data-tooltip="Executed"]')).to_have_count(int(word == "Done"))


def _nodes_are_here(page) -> None:
    """The nodes of both packages, which a new account gets as the dataflow opens, have their editors."""
    for node_id in (SETTINGS, RUNS, OVER_TIME):
        node_locator(page, node_id).locator("[data-curio-node-output]").wait_for(state="attached", timeout=120000)
    dismiss_toasts(page)


def _run_all(page, token: str, project_id: str) -> set[str]:
    """Run All, to its end: the nodes that the sandbox computed."""
    runs = SandboxRuns(page, token, project_id)
    run_all_and_wait(page, timeout_ms=300000)
    return set(runs.stop())


def _leaves_and_opens(
    page, base: str, token: str, project_id: str, word: str, rows: list[tuple], meanwhile=lambda: None,
) -> None:
    """Ana leaves the dataflow, *meanwhile* goes on elsewhere, and she opens it again. WRF Runs then says *word* of its
    result, and WRF Settings above it that its own holds. State of the runs shows *rows*, and nothing runs by itself."""
    page.goto(f"{base}/projects")
    page.wait_for_load_state("domcontentloaded")
    meanwhile()
    runs = SandboxRuns(page, token, project_id)
    page.goto(f"{base}/dataflow/{project_id}")
    _says(page, SETTINGS, "Done")
    _says(page, RUNS, word)
    _shows(page, rows)
    assert runs.stop() == [], "a node ran as the dataflow was opened"


def _picture(page, name: str, *node_ids: str) -> None:
    """A picture of the nodes, with what WRF Runs printed, which stands under its code."""
    _open_tab(page, RUNS, "code")
    frame_nodes(page, node_ids)
    save_workflow_test_screenshot(page, "wrf-runs", test_name=name, fit_reactflow=False, sweep_toasts=True)


def test_runs_go_to_the_server_once_and_their_hours_come_back(app_frontend, current_server, server, page, tmp_path):
    ana, base, flow = f"ana_{uuid.uuid4().hex[:8]}", app_frontend.base_url, _dataflow()

    def signs_in(**more) -> tuple[str, str]:
        session = stub_login_and_enter_workflow(
            page, frontend_url=base, backend_url=current_server, name="Ana", username=ana, **more)
        return session["token"], session["project"]["id"]

    # 1. She types the address, and Run All sends the runs.
    token, project_id = signs_in(project_name=NAME, project_spec=flow)
    require_owner_view(page)
    _nodes_are_here(page)
    _open_tab(page, SETTINGS, "widgets")
    address = _panel(page, SETTINGS).get_by_label("Server", exact=True)
    address.click()
    page.keyboard.type(server()["address"])
    expect(address).to_have_value("localhost")

    assert _run_all(page, token, project_id) == {SETTINGS, RUNS, OVER_TIME}
    _prints(page, RUNS, "3 runs are new on localhost, and on hold there: root, wsm6, bmj.")
    _shows(page, ON_HOLD)
    tabs = node_locator(page, STATE).locator('[data-testid="simple-view-tabs"] .nav-link')
    expect(tabs).to_have_text(["runs", "fields"])
    assert wait_for_node_settled(page, OVER_TIME) == "error"
    _prints(page, OVER_TIME, "The runs have no raster yet")
    told = server()
    assert told["runs"] == [{"name": run, "state": "on hold"} for run in ("root", "wsm6", "bmj")]
    assert _senders(told) == [ana]
    frame_nodes(page, (SETTINGS, RUNS, STATE))
    save_workflow_test_screenshot(page, "wrf-runs", test_name="look-sent-near", fit_reactflow=False, sweep_toasts=True)
    save_workflow_test_screenshot(page, "wrf-runs", test_name="look-sent-whole")
    _picture(page, "sent", SETTINGS, RUNS, STATE)

    # 2. Once more, and nothing is sent. Only the node that found no hour tries again.
    assert _run_all(page, token, project_id) == {OVER_TIME}
    _says(page, RUNS, "Done")
    _prints(page, RUNS, "Reused the result of")
    assert server()["runs"] == told["runs"] and _senders(server()) == [ana]

    # 3. Hours later.
    def the_server_goes_on() -> None:
        server(runs={
            "root": {"state": "done", "hours": HOURS, "done": 6, "files": _files(6, rain=1)},
            "wsm6": {"state": "running", "hours": HOURS, "done": 3, "left_s": 1500, "files": _files(3, rain=2)},
            "bmj": {"state": "waits its turn", "hours": HOURS, "says": "starts after wsm6"},
        })

    _leaves_and_opens(page, base, token, project_id, "Stale", ON_HOLD, the_server_goes_on)
    frame_nodes(page, (RUNS, STATE, CHART))
    save_workflow_test_screenshot(page, "wrf-runs", test_name="look-as-it-opens-near", fit_reactflow=False, sweep_toasts=True)
    save_workflow_test_screenshot(page, "wrf-runs", test_name="look-as-it-opens-whole")
    assert _run_all(page, token, project_id) == {RUNS, OVER_TIME, RAIN}
    _says(page, RUNS, "Done")
    _prints(page, RUNS, NOT_RESTARTED)
    _shows(page, HOURS_LATER)
    _prints(page, RAIN, RAINED)
    assert_vega_canvas_rendered(page, CHART)
    told = server()
    assert told["runs"] == AT_THE_SERVER and _senders(told) == [ana] * 2
    frame_nodes(page, (RUNS, STATE, CHART))
    save_workflow_test_screenshot(page, "wrf-runs", test_name="look-after-run-all-near", fit_reactflow=False, sweep_toasts=True)
    save_workflow_test_screenshot(page, "wrf-runs", test_name="look-after-run-all-whole")
    _picture(page, "hours-later", RUNS, STATE, CHART)

    # 4. Nothing new.
    _leaves_and_opens(page, base, token, project_id, "Done", HOURS_LATER)

    # 5. Curio is emptied, and the server goes on.
    spec = api_json(f"{current_server}/api/projects/{project_id}", token)["spec"]
    [settings] = [node for node in spec["dataflow"]["nodes"] if node["id"] == SETTINGS]
    assert [widget["value"] for widget in settings["metadata"]["widgets"]] == ["localhost"], settings["metadata"]
    file = tmp_path / "weather.json"
    file.write_text(json.dumps(spec), encoding="utf-8")
    page.goto("about:blank")
    emptied = api_json(f"{current_server}/api/testing/reset-db", "", method="POST", payload={"run_server": False},
                       timeout=RESET_WAIT_SECONDS + 30)
    assert "server-runs" in emptied["stores_cleared"], emptied

    signs_in(project_name="Empty")
    upload_workflow(page, app_frontend, str(file), len(flow["dataflow"]["nodes"]))
    _nodes_are_here(page)
    run_all_and_wait(page, timeout_ms=300000)
    _says(page, RUNS, "Done")
    _prints(page, RUNS, NOT_RESTARTED)
    _shows(page, HOURS_LATER)
    _prints(page, RAIN, RAINED)
    told = server()
    assert told["runs"] == AT_THE_SERVER and _senders(told) == [ana] * 3
