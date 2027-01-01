import json
import os

import pytest
from playwright.sync_api import Browser, BrowserType

from utk_curio.backend.tests import parts
from utk_curio.backend.tests._support.ui_test_package import UI_TEST_PACKAGE

from . import comparisons, diagnostics, runner_split, stacks
from .utils import REPO_ROOT, api_json, catalog_test_package, start_catalog_calendar, stop_catalog_calendar
from .utils import screenshots
from .fixtures import _clean_db


# ------------------------------------------------------------------ #
# Class-scoped browser override
# ------------------------------------------------------------------ #
#
# pytest-playwright ships a session-scoped ``browser`` fixture, so one
# Chromium process handles the whole run.  Over the ~25 parametrized
# workflow classes in this suite, Chromium's V8/GPU/renderer heaps don't
# fully reclaim across closed contexts; on a 16 GiB GH-hosted runner the
# host has leaked >7 GiB by the heavy linked-view workflow (#09), pushing
# the runner into OOM and "lost communication with the server" failures.
# Re-launching Chromium between workflow classes drops it back to baseline
# at the cost of ~5 s × workflow_count of startup overhead.

class _BackendUrlBrowser:
    """A ``Browser`` whose every new context knows this worker's backend.

    The bundle resolves the backend address at runtime from
    ``window.__CURIO_BACKEND_URL__`` (src/utils/backendUrl.ts), falling back to
    the value baked at build time. Injecting it per context is what lets ONE
    frontend build serve several backend+sandbox pairs at once under xdist.

    Wrapped at the browser, not the ``context`` fixture: sixteen tests call
    ``browser.new_context(...)`` themselves (two-user flows, share links, the
    video tours), and pytest-playwright's own ``context`` fixture goes through
    the same method. A context that missed the script would talk to whatever
    backend the bundle was built for -- under xdist, some OTHER worker's -- and
    pass against a stack the test does not own. ``__getattr__`` forwards
    everything else; Playwright's ``Browser`` has no public constructor to
    subclass.
    """

    def __init__(self, inner: "Browser", backend_url: str):
        self._inner = inner
        self._init_script = f"window.__CURIO_BACKEND_URL__ = {json.dumps(backend_url)};"

    def new_context(self, **kwargs):
        context = self._inner.new_context(**kwargs)
        context.add_init_script(self._init_script)
        return context

    def __getattr__(self, name):
        return getattr(self._inner, name)


@pytest.fixture(scope="class")
def browser(
    browser_type: "BrowserType",
    browser_type_launch_args: dict,
    current_server: str,
) -> "Browser":
    launched = browser_type.launch(**browser_type_launch_args)
    yield _BackendUrlBrowser(launched, current_server)
    launched.close()

# ------------------------------------------------------------------ #
# Workflow scenario discovery
# ------------------------------------------------------------------ #

#: Master list of workflow JSON filenames to test.
#: Comment out / add entries here to control the full test matrix.
WORKFLOW_FILES = [
    "docs/examples/dataflows/default-workflow.json",

    "docs/examples/dataflows/data-pool-dataframe.json",
    "docs/examples/dataflows/data-pool-geodataframe.json",

    "docs/examples/dataflows/data-pool-vega.json",
    "docs/examples/dataflows/data-pool-vega-2.json",
    "docs/examples/dataflows/data-pool-autk-map.json",

    "docs/examples/dataflows/image.json",
    "docs/examples/dataflows/simple-view.json",
    "docs/examples/dataflows/multi-input.json",
    "docs/examples/dataflows/multi-input-data-pool.json",

    "docs/examples/dataflows/js-computation.json",

    "docs/examples/dataflows/interaction-vega.json",
    "docs/examples/dataflows/interaction-vega-simple.json",
    "docs/examples/dataflows/interaction-autk-map.json",
    "docs/examples/dataflows/interaction-autark.json",
    "docs/examples/dataflows/interaction-vega-autark.json",

    "docs/examples/dataflows/widget.json",
    "docs/examples/dataflows/filter-rows-with-widgets.json",

    "docs/examples/dataflows/vega.json",
    "docs/examples/dataflows/autk-map.json",

    "docs/examples/dataflows/regression.json",

    # A NetCDF group from the Data Catalog, read whole by one loader; the
    # isolated stack runs it too (ISOLATED_WORKFLOWS in docker-compose.yml).
    "docs/examples/dataflows/netcdf-hourly-rain.json",

    # Downtown Chicago's layers, one of every kind an Autark map draws, through
    # a Map Editor node to the map it is linked to.
    "docs/examples/dataflows/chicago-loop-layers.json",

    # The WGSL passes examples 07, 06 and 38 had before the Shade package's
    # nodes: one dispatch that loops over every building part, the same with a
    # uniform that a widget sets, and one in each of two workspaces of one node,
    # which draws two maps and two linked histograms. They test the Autark
    # grammar, not shade.
    "docs/examples/dataflows/autark-grammar-wgsl-pass.json",
    "docs/examples/dataflows/autark-grammar-wgsl-widget.json",
    "docs/examples/dataflows/autark-grammar-two-workspaces.json",

    # Manhattan's streets cut into pieces, and the sky over each by a render pass:
    # what example 46 reads as a dataset. test-gpu runs it, on the whole borough.
    "docs/examples/dataflows/streets-and-their-sky.json",

    # Curated examples shown in docs/README.md. These are the showcase
    # workflows — including the modular autk-grammar GPU/compute chains — so
    # they belong in the browser matrix, not just the structural checks in
    # test_examples.py. The class-scoped ``browser`` fixture above re-launches
    # Chromium per workflow class to keep memory bounded across the suite.
    "docs/examples/01-vega-lite-chained-transforms.json",
    "docs/examples/02-vega-lite-spatial-density.json",
    "docs/examples/03-vega-lite-linked-temporal-charts.json",
    "docs/examples/04-vega-lite-multi-flow-dashboard.json",
    "docs/examples/05-vega-lite-multi-view-drilldown.json",
    "docs/examples/06-back-bay-road-sunlight.json",
    "docs/examples/07-autark-gpu-shader.json",
    "docs/examples/08-autark-spatial-join-regression.json",
    "docs/examples/09-heterogeneous-data-linked-views.json",
    "docs/examples/10-street-vision-cv-analysis.json",
    "docs/examples/11-autark-pbf-loading.json",
    "docs/examples/12-vega-lite-geodataframe-maps.json",
    "docs/examples/13-vega-lite-geometry-columns.json",
    "docs/examples/14-vega-lite-crs-and-geometry-types.json",
    "docs/examples/15-vega-lite-spec-forms-and-catalogs.json",
    "docs/examples/16-simple-view-tables-and-images.json",
    "docs/examples/17-autark-geodataframe-maps.json",
    # The storage examples read collections and tables added from the example
    # storage source, committed to datasets/ and resolved like any other.
    "docs/examples/18-storage-orthorectified-imagery.json",
    "docs/examples/19-storage-video-frames.json",
    "docs/examples/20-storage-folder-of-csv-files.json",
    "docs/examples/21-storage-photos-and-videos.json",
    "docs/examples/22-storage-audio-recordings.json",
    "docs/examples/23-storage-folder-of-different-files.json",
    # Package nodes: the stack installs curio.rasterization@1 and the
    # model package model.scout.deep-umbra@1 because the dataflow declares
    # them (--with-examples).
    "docs/examples/24-scout-shadow-model-chicago-loop.json",
    # One Spatial Join per operation (#576).
    "docs/examples/25-spatial-join-operations.json",
    # One node fed by several others, in every kind of node that takes several
    # inputs, one input a tuple (#819).
    "docs/examples/26-several-inputs.json",
    # PyTorch on the GPU: a node of each runs torch, so test-gpu runs them, in
    # the container that has the GPU (runner_split.py), and the isolated stack
    # runs 27 to 29 too (ISOLATED_WORKFLOWS in docker-compose.yml).
    "docs/examples/27-pytorch-shape-classifier.json",
    "docs/examples/28-pytorch-training-on-the-gpu.json",
    "docs/examples/29-pytorch-street-photos.json",
    "docs/examples/30-pytorch-sidewalk-clusters.json",
    # SAM 3 along the SideSeeing walk: test-gpu runs it, for its Autark map,
    # on a tiny SAM 3 planted as fetched and the walk's recorded stand-in,
    # cached first (utils/stand_ins.py, which loaded_workflow asks).
    "docs/examples/31-sideseeing-objects-along-a-walk.json",
    # A SAGE bucket's collections, cached from the recorded corpus before the
    # run, as a Curio that mounts no bucket reads them.
    "docs/examples/32-sage-idot-rail-crossings.json",
    # SAM 3's Segment Images on frames of the same walk, and the walk cut into
    # blocks by Split Video: test-gpu runs it, for its Autark maps, on the same
    # stand-ins as example 31.
    "docs/examples/33-sideseeing-frames-segments-blocks.json",
    # An Autark heatmap of park access over Lower Manhattan's tip, drawn on a
    # map and read by a Python step as a raster.
    "docs/examples/34-autark-park-access-heatmap.json",
    # An Autark render pass, the sky each street around Wall Street sees:
    # test-gpu runs it, for its map.
    "docs/examples/35-autark-sky-seen-from-the-street.json",
    # Niterói's summer surface temperature, a GeoTIFF, under its parks on a
    # map, and each cell's green share against its heat in Vega-Lite.
    "docs/examples/36-autark-green-share-summer-heat.json",
    # Niterói's park area within reach, a heatmap summing the areas of a
    # GeoJSON's parks, on a map, and each cell's park area against its heat
    # in Vega-Lite.
    "docs/examples/37-autark-park-area-summer-heat.json",
    # Back Bay's and the Loop's solstice sun, each measured by the Shade
    # package's nodes in a workspace of its own: one node draws two maps and two
    # linked histograms, arranged by its layout.
    "docs/examples/38-autark-solstice-sun-two-cities.json",
    # Project Sidewalk's problem labels in the Loop, binned as an Autark data
    # node's input into a heatmap, drawn on a map under the roads and listed
    # by cell by a Python step.
    "docs/examples/39-autark-sidewalk-problems-heatmap.json",
    # The Loop's tallest buildings, kept by a Python step at its slider's
    # minimum height, in a Vega-Lite chart and an Autark map linked by their
    # id, all three pinned to the dashboard.
    "docs/examples/40-loop-tallest-buildings-linked-views.json",
    # The South Loop's sidewalks, which Tile2Net finds on the tiles of the
    # county's aerial photo selected on an Autark map: test-gpu runs it, on the
    # model's recorded answers and the tiles of the photo that come with Curio
    # (utils/stand_ins.py).
    "docs/examples/41-tile2net-south-loop-sidewalks.json",
    # The West Loop's sidewalk map, reviewed by a person: the tiles where
    # Tile2Net's mask and its lines disagree in a plot linked to a map, and a
    # Map Editor that holds what the person found. test-gpu runs it as 41.
    "docs/examples/42-west-loop-sidewalk-review.json",
    # The neural view field on Lower Manhattan: the package's network learns
    # what is seen there, colors the windows of a building, and finds places
    # with a view, which Autark then looks from. test-gpu runs it, on a recorded
    # training (utils/stand_ins.py).
    "docs/examples/43-view-field-lower-manhattan.json",
    # What a new tower takes from the windows around it: an Autark pass looks
    # out of each in two cities, and a map and a chart, linked, show the loss.
    "docs/examples/44-views-a-tower-takes.json",
    # Where to build in Manhattan, and what two towers would take from the views of a
    # landmark and from the sky, each a scenario measured in the page: test-gpu runs
    # it, over a street map drawn for the tests.
    "docs/examples/46-manhattan-new-towers.json",
    # The shade that seven towers cast on Central Park, in three scenarios
    # measured by the Shade package's nodes in the page: test-gpu runs it, over a
    # street map drawn for the tests.
    "docs/examples/47-central-park-tower-shadows.json",
    # Urban Pulse on the photos of two cities, each a scenario: the package's
    # three nodes, a Map Editor and an Autark map in each, and three linked
    # Vega-Lite charts that both share.
    "docs/examples/48-urban-pulse-city-rhythms.json",
    # Heavy rain in 160 runs of a weather model: the Ensembles package's nodes in
    # two scenarios, one for each of two maps, three maps in one node, and five
    # charts. test-gpu runs it, over a street map drawn for the tests.
    "docs/examples/49-x-weather-heavy-rain.json",
    # New York's taxi trips by their two ends: a package's node matches them to
    # places, drawn regions and arrows, and five charts and three nodes of maps
    # show them. test-gpu runs it, over a street map drawn for the tests.
    "docs/examples/51-taxivis-new-york-trips.json",
    # The lots of Downtown Brooklyn that split, merged and changed use: a
    # package's node links them year by year, and eight charts and three maps
    # show one block's, all of them, and what was built. test-gpu runs it, over
    # a street map drawn for the tests (utils/street_tiles.py).
    "docs/examples/52-downtown-brooklyn-lots.json",
    # Lunchtime sun at five kinds of place around a park, measured by the Shade
    # package's nodes in the page: test-gpu runs it, for those and its maps.
    "docs/examples/54-lunchtime-sun.json",
    # The views that 43 learns from: the package's Sample Views, a render pass
    # that says what is seen from each, and a Data Export. test-gpu runs it.
    "docs/examples/dataflows/views-of-a-city.json",
]


def load_workflow_files_from_folder():
    """Return absolute paths for every workflow in WORKFLOW_FILES.

    Respects the ``CURIO_E2E_WORKFLOWS`` environment variable: when set
    to a comma-separated list of basenames (e.g.
    ``CURIO_E2E_WORKFLOWS=vega.json,autk-map.json``) only those workflows
    are included.  Basenames are resolved against ``WORKFLOW_FILES`` so
    callers don't need to know the ``docs/examples/dataflows/`` prefix.
    This makes it easy to run a quick subset during development or in CI
    smoke tests.
    """
    subset = os.environ.get("CURIO_E2E_WORKFLOWS")
    if not subset:
        return [os.path.join(REPO_ROOT, name) for name in WORKFLOW_FILES]
    requested = [n.strip() for n in subset.split(",") if n.strip()]
    by_basename = {os.path.basename(p): p for p in WORKFLOW_FILES}
    resolved: list[str] = []
    for name in requested:
        # Already a relative path that exists in WORKFLOW_FILES — use as-is.
        if name in WORKFLOW_FILES:
            resolved.append(name)
            continue
        # Bare basename — look it up in the master list.
        match = by_basename.get(os.path.basename(name))
        if match is None:
            raise ValueError(
                f"CURIO_E2E_WORKFLOWS entry {name!r} is not in WORKFLOW_FILES; "
                f"valid basenames: {sorted(by_basename)}"
            )
        resolved.append(match)
    return [os.path.join(REPO_ROOT, name) for name in resolved]


# ------------------------------------------------------------------ #
# Dynamic parametrization hook
# ------------------------------------------------------------------ #

@pytest.fixture(autouse=True)
def e2e_clean_db(request, test_db_paths):
    """Truncate mutable SQLAlchemy tables before and after each frontend test.

    Scoped to ``test_frontend/`` via this conftest so ``test_projects`` /
    ``test_users`` (their own ``app`` fixture) are not affected.  Uses HTTP
    ``/api/testing/reset-db`` when ``CURIO_E2E_USE_EXISTING=1`` so the
    running backend wipes its own sqlite file.
    """
    _clean_db(request, test_db_paths)
    yield
    _clean_db(request, test_db_paths)


@pytest.fixture(autouse=True)
def catalog_calendar(request, e2e_clean_db):
    """Run a test marked ``catalog_calendar`` on the fixed catalog date.

    Its captures show how long ago catalog items were made, so its browser
    context runs on ``CATALOG_CALENDAR`` and the backend stamps the records it
    makes on the same date (utils/catalog_clock.py), for this test only. One
    marked ``catalog_calendar(stopped=True)`` shows those times to the second,
    so the backend's clock stands at that date for it. Set up after
    ``e2e_clean_db``, whose reset puts the backend's clock back.
    """
    marker = request.node.get_closest_marker("catalog_calendar")
    if marker is None:
        yield
        return
    backend = request.getfixturevalue("current_server")
    if "workflow_page" in request.fixturenames:
        context = request.getfixturevalue("workflow_page").context
    else:
        context = request.getfixturevalue("context")
    start_catalog_calendar(context, backend, stopped=bool(marker.kwargs.get("stopped")))
    yield
    stop_catalog_calendar(backend)


@pytest.fixture()
def ui_node_in_catalog(current_server):
    """``test.ui-node@1`` in the backend's Node Catalog for this test, and out
    of it after: the package a test adds when any package will do, since it
    declares no Python libraries (``tests/_support/ui_test_package.py``)."""
    with catalog_test_package(current_server, UI_TEST_PACKAGE):
        yield UI_TEST_PACKAGE


@pytest.fixture()
def pip_behaviour(current_server: str):
    """Make this backend's pip fail on purpose, in one of the ways
    ``/api/testing/pip-behaviour`` names, and put it back afterwards."""
    def _set(mode: str) -> None:
        # The testing blueprint takes no auth; api_json always sends a token.
        api_json(
            f"{current_server}/api/testing/pip-behaviour", "unused",
            method="POST", payload={"mode": mode}, timeout=120.0,
        )

    yield _set
    _set("normal")


def pytest_generate_tests(metafunc):
    """Parametrize any test / fixture that requests ``loaded_workflow``.
    Ref: https://docs.pytest.org/en/stable/example/parametrize.html#a-quick-port-of-testscenarios
    This replaces the previous
    ``@pytest.mark.parametrize("loaded_workflow", ..., indirect=True)``
    on ``TestWorkflowCanvas``.  Because it lives in conftest.py, it
    applies to every module collected under ``test_frontend/``.
    """
    if "loaded_workflow" in metafunc.fixturenames:
        files = load_workflow_files_from_folder()
        params = []
        for f in files:
            basename = os.path.basename(f)
            # One xdist group per workflow. The four TestWorkflowCanvas
            # methods share a class-scoped browser, page and login, so they
            # must stay on one worker -- but different workflows are
            # independent, so ``--dist loadgroup`` can spread the ~30 groups
            # across workers instead of pinning the whole file to one.
            marks = [pytest.mark.xdist_group(f"wf-{basename}")]
            params.append(pytest.param(f, marks=marks, id=basename))
        metafunc.parametrize("loaded_workflow", params, indirect=True)


def pytest_itemcollected(item):
    """Default every item without an explicit xdist group to its module.

    Under ``--dist loadgroup`` a group runs on one worker in collection order,
    so a per-file group preserves every module-scoped fixture and every
    within-file ordering assumption a test may rely on. Only the workflow
    matrix above is split finer (see ``pytest_generate_tests``).

    This hook fires during collection, strictly before xdist's own
    ``pytest_collection_modifyitems`` appends the ``@group`` suffix to node
    ids -- doing it in that hook instead would race xdist's ``tryfirst``.
    """
    if item.get_closest_marker("xdist_group") is None:
        module = getattr(item, "module", None)
        walk = getattr(getattr(item, "callspec", None), "params", {}).get("walk")
        if walk is not None:
            # One group per walkthrough scene. Each opens its own page and
            # user, so they are independent, and as one module group they were
            # the floor of the whole parallel run: 31 scenes, 8.8 minutes, on
            # one worker.
            item.add_marker(pytest.mark.xdist_group(f"walk-{walk.slug}"))
        elif module is not None:
            item.add_marker(pytest.mark.xdist_group(module.__name__.rsplit(".", 1)[-1]))


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "webgpu: the browser runs WebGPU, or the dataflow's node code runs torch, "
        "so CI runs it on the utk GPU runner (set automatically, see runner_split.py)",
    )
    config.addinivalue_line(
        "markers",
        "needs_parallel: needs the sibling backends of --parallel, which only "
        "the utk job runs (runner_split.py); a run of one shard fails it (stacks.py)",
    )
    config.addinivalue_line(
        "markers",
        "only_workflows(*basenames): a test_workflows test deselected for every "
        "other workflow",
    )
    config.addinivalue_line(
        "markers",
        "catalog_calendar(stopped=False): the test's captures show how long ago "
        "catalog items were made, so it runs on one fixed date "
        "(utils/catalog_clock.py); stopped=True holds the backend's clock at that "
        "date, for captures that show times to the second",
    )
    config.pluginmanager.register(_OnlyWorkflows(), "curio-only-workflows")
    # The markers that say what a test needs of its stack, and the -m rule of
    # the kind of stack CURIO_E2E_STACK declares: a test its stack cannot run
    # is deselected, and fails if selected anyway, never skipped (stacks.py).
    stacks.register(config, not_applicable={"only_workflows": _OnlyWorkflows.drops})
    # This runner's share and part, chosen once every other plugin has
    # deselected (-m, -k, _OnlyWorkflows), so a part's load counts only the
    # tests that will run in it. With CURIO_LIST_PARTS, every CI job's share
    # is listed instead and nothing runs (tests/parts.py).
    config.pluginmanager.register(
        parts.after_deselection(runner_split.environment_part, runner_split.environment_listing),
        "curio-e2e-part")


class _OnlyWorkflows:
    """Deselects an ``only_workflows`` test for every workflow it does not name.

    After pytest has put the items in order, never by parametrizing the test
    over fewer workflows: pytest orders a test with fewer parameters than its
    class's others ahead of them, so test_node_interaction ran its gestures
    before test_node_type_and_content looked at the nodes unrun (CI run
    36794470794). Selecting the test alone still loads only those workflows.
    """

    @staticmethod
    def drops(item) -> bool:
        """Whether *item* is an ``only_workflows`` test of a workflow it does not name."""
        only = item.get_closest_marker("only_workflows")
        params = getattr(getattr(item, "callspec", None), "params", {}) or {}
        workflow = params.get("loaded_workflow")
        return only is not None and workflow is not None and os.path.basename(str(workflow)) not in only.args

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        kept, dropped = [], []
        for item in items:
            (dropped if self.drops(item) else kept).append(item)
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = kept


def pytest_terminal_summary(terminalreporter):
    """List the devices the dataflows' torch nodes ran on, as each
    ``test_node_execution`` recorded them (``torch_devices``), so the job's log
    says where they ran. The reports carry them from the xdist workers."""
    lines = sorted({
        value
        for reports in terminalreporter.stats.values()
        for report in reports
        for name, value in (getattr(report, "user_properties", None) or ())
        if name == "torch_devices"
    })
    if lines:
        terminalreporter.write_sep("-", "devices the torch nodes ran on")
        for line in lines:
            terminalreporter.write_line(line)


def pytest_collection_modifyitems(config, items):
    """Mark the WebGPU tests.

    Before pytest's own ``-m`` deselection, so ``-m webgpu`` / ``-m "not
    webgpu"`` work in any run. Keeping only this runner's share of the suite
    comes after every deselection (the ``curio-e2e-part`` plugin above), and
    only when CI asks for it through ``CURIO_E2E_RUNNER`` / ``CURIO_E2E_PART``
    (runner_split.py); a local run with neither set runs everything.
    """
    for item in items:
        if runner_split.item_needs_webgpu(item):
            item.add_marker(pytest.mark.webgpu)


# ------------------------------------------------------------------ #
# Failure diagnostics
# ------------------------------------------------------------------ #

@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """Start the test's trace chunk, once its page exists (see diagnostics.py).

    Also names the test its screenshot comparisons are recorded under
    (comparisons.py), since the capture helper is not handed its item, and,
    on a CI run that keeps candidate baselines, fails the test at its end for
    every frame over its budget or without a baseline
    (screenshots.frame_failures_at_the_end), so its later frames are captured
    too.
    """
    diagnostics.start_trace_chunk(item)
    comparisons.current_nodeid = item.nodeid
    try:
        with screenshots.frame_failures_at_the_end():
            return (yield)
    finally:
        comparisons.current_nodeid = None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Record screenshot, node states and browser log of a failed test.

    Here rather than in a fixture's teardown because the page is still open
    at this point; a function-scoped ``page`` is already closed by the time an
    autouse fixture tears down. A failed setup counts too: a class-scoped
    ``workflow_page`` may be up even though ``loaded_workflow`` failed.
    """
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" or (report.when == "setup" and report.failed):
        diagnostics.finish(item, failed=report.failed)
