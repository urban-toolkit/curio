"""What example 43 learns, and from what, in a real browser on a graphics card.

Its own scenes (``test_view_field_e2e.py``) run on one recorded training. Here
the node trains for real, and the dataflow that ships beside the example,
``docs/examples/dataflows/views-of-a-city.json``, measures the views it learns
from and finds those of the dataset.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from .test_dashboard_page_e2e import _enter
from .test_view_field_e2e import CLASSES, EXAMPLES, FIELD, RUN_MS, _run_from
from .test_workflows import _OUTPUT_ARTIFACT_JS, _stored_rows
from .utils import INTERACTION_VIEWPORT, REPO_ROOT, require_webgpu, run_all_and_wait, snapshot_artifact

pytestmark = pytest.mark.accounts

VIEWS = json.loads((EXAMPLES / "dataflows" / "views-of-a-city.json").read_text(encoding="utf-8"))


def test_the_training_itself_learns_on_the_graphics_card(app_frontend, current_server, page):
    """With nothing in its place: the errors are those of the recorded training within a point, below the nearest views' for
    every class, and the device is the graphics card where the stack has one."""
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _enter(page, app_frontend, current_server, prefix="view_field_trains", spec=FIELD)
    _run_from(page, "class-errors")
    errors = {(row["class"], row["who"]): row["error"] for row in _stored_rows(page, "class-errors")}
    assert errors["all", "the field"] == pytest.approx(0.077, abs=0.006)
    for name in (*CLASSES, "all"):
        assert errors[name, "the field"] < errors[name, "the nearest views"] * 1.05, (name, errors)
    (held,) = _stored_rows(page, "field-training", "settings")
    device = json.loads(held["settings"])["device"]
    assert device == "cuda" or os.environ.get("CURIO_E2E_REQUIRE_CUDA") != "1", f"the training ran on the {device}"


def test_the_dataflow_of_the_views_makes_those_of_the_dataset(app_frontend, current_server, page, record_property):
    """In the open and from the street the same places and directions, and of each view the same shares, but for a few pixels
    that another graphics card fills otherwise. Out of the walls the draw may be another one (``test_view_field_examples.py``),
    which sees as much of each class."""
    import geopandas as gpd
    import numpy as np

    kept = gpd.read_parquet(Path(REPO_ROOT, "datasets", "data.curio.lower-manhattan-views@1", "data", "views.parquet"))
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _enter(page, app_frontend, current_server, prefix="views_of_a_city", spec=VIEWS)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    made = snapshot_artifact(page.evaluate(_OUTPUT_ARTIFACT_JS, "named-shares"))["table"].to_pandas()
    assert list(made["view_id"]) == list(kept["view_id"]) and (made["place_id"].to_numpy() == kept["place_id"].to_numpy()).all()
    on_a_wall = kept["place_id"].str.startswith("w").to_numpy(bool)
    turned = np.abs(made[["bearing", "pitch"]].to_numpy(float) - kept[["bearing", "pitch"]].to_numpy())[~on_a_wall]
    assert on_a_wall.sum() == 10_000 and turned.max() < 1e-6
    shares = [f"share_{name}" for name in CLASSES]
    now, before = (table[shares].to_numpy(float) for table in (made, kept))
    off, walls = np.abs(now - before)[~on_a_wall], np.abs(now[on_a_wall].mean(0) - before[on_a_wall].mean(0))
    record_property("shares_off_by", json.dumps({"mean": float(off.mean()), "most": float(off.max()), "walls": float(walls.max())}))
    worst = np.argsort(-off.max(axis=1))[:5]
    assert off.mean() < 5e-4 and np.quantile(off, 0.999) < 0.02 and walls.max() < 0.02, (
        off.mean(), np.quantile(off, 0.999), dict(zip(shares, walls.round(4))),
        [(kept["place_id"][~on_a_wall].iloc[i], now[~on_a_wall][i].round(2).tolist(), before[~on_a_wall][i].round(2).tolist()) for i in worst])
