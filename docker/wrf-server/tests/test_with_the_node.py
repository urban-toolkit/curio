"""What the server gives is what the node WRF Runs reads: the folder that Curio makes of an answer, and the node's own function."""
import json
import sys

import numpy as np
from conftest import ensemble

sys.path.insert(0, "/package/sources")


def test_the_node_reads_the_hours_that_the_server_gives(place, port, tmp_path):
    from wrf_runs import runs_of

    document = ensemble("root", {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}})
    root = port.ask(document)[1]["runs"][0]
    place.work.look()
    place.start(root)
    place.model(root, outputs=3)
    place.round()
    answer = {**port.ask(document)[1], "server": "weather.example.edu"}
    (tmp_path / "answer.json").write_text(json.dumps(answer))
    (tmp_path / "document.json").write_text(json.dumps(document))
    for run in answer["runs"]:
        for file in run["files"]:
            path = tmp_path / run["id"] / file["name"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(port.request("GET", f"/files/{file['sha256']}")[2])

    out = runs_of(tmp_path, output_file=lambda name: str(tmp_path / name))
    assert out["runs"][["run", "state", "hours", "says"]].values.tolist()[1] == ["bmj", "on hold", "0 of 3", "waits for its start"]
    assert out["runs"]["state"][0] == "running" and out["runs"]["hours"][0] == "1 of 3"
    fields = out["fields"][0]
    assert fields["variables"]["variable"].tolist()[:2] == ["rain", "temperature"] and fields["rain"].count == 2
    temperature = fields["temperature_500"].read(2) * fields["temperature_500"].scales[1]
    assert np.allclose(temperature, 288.0 - 0.09 * 500 - 273.15, atol=0.02)
    assert fields["rain"].tags(2)["time"].startswith("2022-03-31T01:00") and fields["rain"].units[0] == "mm"
    assert (fields["rain"].width, fields["rain"].height) == (12, 11)
