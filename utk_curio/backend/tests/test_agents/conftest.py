"""Shared fixtures for agent tests - reuses the common app/DB/auth fixtures."""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.tests._support.agent_routes import _auth, _record_defaults_removed
from utk_curio.backend.tests._unit_fixtures import (  # noqa: F401
    app,
    client,
    db,
    guest_user_and_token,
    tmp_curio,
)
from utk_curio.backend.tests.test_agents._solve_session import _bound_session_by_passes


@pytest.fixture()
def new_account_and_token(app, db):
    """Alice as she signs up, and her session token: her first agent listing
    or dataflow gives her account the agents Curio adds by default."""
    from utk_curio.backend.app.users.models import User, UserSession

    u = User(username="alice", name="Alice", email="alice@test.com")
    db.session.add(u)
    db.session.flush()
    db.session.add(UserSession(user_id=u.id, token="alice-token-123"))
    db.session.commit()
    return u, "alice-token-123"


@pytest.fixture()
def user_and_token(new_account_and_token):
    """Alice, as Remove from all projects leaves her for every agent Curio
    adds by default, before she makes any dataflow. Each dataflow a test
    makes holds only the agents the test adds, so a test is about those
    agents; ``new_account_and_token`` is Alice with the defaults."""
    user, _token = new_account_and_token
    _record_defaults_removed(user)
    return new_account_and_token


@pytest.hookimpl(tryfirst=True)
def pytest_pycollect_makeitem(collector, name, obj):
    """The route test files (test_routes_*.py) import each other's test
    classes to call their helpers, such as
    ``TestNodeCreate()._write_builtin_package``. pytest would otherwise run an
    imported class again in every file that imports it, so in those files a
    class runs only where it is defined. Other files keep pytest's default."""
    if (
        isinstance(obj, type)
        and isinstance(collector, pytest.Module)
        and collector.path.name.startswith("test_routes_")
        and obj.__module__ != collector.obj.__name__
    ):
        return []
    return None


#: The test module whose failures show their own message alone (below).
_MESSAGE_ALONE = "test_key_sinks.py"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """A test of ``test_key_sinks.py`` that fails shows its own message
    alone, which names a sink and a reading: what it captured of the log and
    of the output can hold the keys it makes up, and CI's log is public."""
    outcome = yield
    if item.path.name == _MESSAGE_ALONE:
        report = outcome.get_result()
        report.sections = [section for section in report.sections if not section[0].startswith("Captured ")]


@pytest.fixture()
def alice_project(client, user_and_token):
    _, token = user_and_token
    body = {"name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
    resp = client.post("/api/projects", json=body, headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


@pytest.fixture(autouse=True)
def _default_provider(monkeypatch):
    """Give the suite a deployment-configured default LLM provider.

    Almost every test here drives a route that resolves a provider before it
    validates anything else, so with no default configured they all fail at
    that first step with a 400 instead of exercising what they are about.

    Curio ships no built-in endpoint (see ``config.DEFAULT_LLM_ENDPOINTS``),
    which is deliberate: an instance whose operator configured nothing must not
    send prompts to a third party. The tests therefore stand in for the
    operator's endpoint file rather than leaning on a shipped default. The URL
    is unroutable on purpose - anything that actually reaches out is stubbed,
    and a test that forgot to stub should fail loudly rather than make a real
    call.
    """
    # provider_config reads the endpoints at call time, so patching the config
    # module is what every resolution sees.
    from utk_curio.backend.tests._support import llm_deployment

    llm_deployment.offer(monkeypatch, llm_deployment.TEST_ENDPOINT)


@pytest.fixture(autouse=True)
def _endpoint_not_asked_about_tools(monkeypatch):
    """The suite's endpoint is never asked whether it calls tools natively.

    A run with tools asks an OpenAI-compatible endpoint once per model
    (``chat_capabilities``, through ``providers.probe_native_tools``). The
    endpoint above is unroutable, so the answer here is the one an endpoint
    that cannot be asked gets: the fenced protocol, which every scripted fake
    in the suite speaks. The trial's own tests restore the real probe.
    """
    from utk_curio.backend.app.agents.infrastructure import providers

    monkeypatch.setattr(
        providers, "probe_native_tools",
        lambda config, usage_out=None: (None, "not asked in the test suite", "unanswered"),
    )


@pytest.fixture(autouse=True)
def _endpoint_not_asked_about_pictures(monkeypatch):
    """The suite's endpoint is never asked whether its model sees pictures.

    A run that would send a picture asks once per model
    (``chat_capabilities.picture_capability``, through
    ``providers.probe_pictures``). The answer here is the one an endpoint that
    cannot be asked gets: text, and asked again next time. The trial's own
    tests restore the real probe (``test_view_pictures.py``).
    """
    from utk_curio.backend.app.agents.infrastructure import providers

    monkeypatch.setattr(
        providers, "probe_pictures",
        lambda config, usage_out=None: (None, "not asked in the test suite", "unanswered"),
    )


@pytest.fixture(autouse=True)
def _no_endpoint_seen_thinking():
    """Every test starts as a fresh process does: no endpoint seen thinking,
    none spared, and no Anthropic model's longest reply read, or its listing
    failed, yet.

    The provider port remembers, for the process, the endpoints whose model
    it saw thinking and those whose server refused room for it (``providers``,
    its "A model that thinks"), by base URL, each Anthropic model's longest
    reply as the Models API listed it, or when its listing failed (its "An
    Anthropic turn's limit"), and the endpoints asked for nothing a turn can
    do without, with how many such requests in a row each left with no answer
    (its "An endpoint that is spared"). A stub server's port can come back in
    a later test, whose model may not think, and a test's listing is its own.
    A checkout without that memory has nothing to forget.
    """
    from utk_curio.backend.app.agents.infrastructure import providers

    for name in ("_thinking_endpoints", "_room_refused", "_anthropic_maxima", "_anthropic_failed_at",
                 "_spared_at", "_missed"):
        seen = getattr(providers, name, None)
        if seen is not None:
            seen.clear()


@pytest.fixture(autouse=True)
def _every_portals_requests_unspent():
    """Every test starts with each portal's requests of the minute unspent, as
    the Discovery Catalog's tests do. The limiter counts them for the process,
    by account and portal, and every test's accounts have the same ids, so
    what the tests before searched decided whether a portal answered a test's
    search or was rate limited in the middle of it."""
    from utk_curio.backend.app.discovery.infrastructure import ratelimit

    ratelimit.limiter.reset()


@pytest.fixture(autouse=True)
def _pinned_repair_budget(monkeypatch):
    """dev/127: pin the repair loop to the historical THREE attempts.

    Every test written before dev/127 scripts a fixed number of provider
    replies and asserts on "three attempts" — the cap that existed when it was
    written. dev/127 raises the DEFAULT to five corrections and adds a
    wall-clock budget, which would silently change what those scripts mean (a
    fourth round reads a reply nobody wrote). Pinning it here keeps each of
    those tests about its own subject; the new budget has its own tests, which
    delete this variable and assert the shipped default instead.
    """
    monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "3")
    # dev/131: Solve became a SESSION that keeps making passes until the user
    # stops it or fifteen minutes pass. Every test written before it asserts on
    # ONE pass, and a session that waits for a user who is not there would hang
    # the suite. The session here used to last one second, so how many passes
    # it made depended on the runner (issue #583), and so did how many rounds a
    # pass got, because the batch gives each node what is left of the session
    # as its repair budget (issue #729). So every session is bounded by turns
    # instead, with a time budget no runner spends: two turns, the first pass
    # and one more, which finds nothing left, retries what failed, or waits one
    # second for the user. A test that needs more passes raises the bound with
    # ``_bound_session_by_passes`` (_solve_session.py). A test about the time
    # budget itself sets that budget; the batch's check of it is not patched.
    _bound_session_by_passes(monkeypatch, 2)
    monkeypatch.setenv("CURIO_SOLVE_SESSION_WAIT", "1")


@pytest.fixture(autouse=True)
def _fresh_agent_jobs(monkeypatch):
    """dev/115: the detached-job registry is process state — every test starts
    with none and leaves none behind (a leaked live job would hit the
    per-attachment guard or the per-user cap in an unrelated test). A chat
    turn is a job too: a test's turns are stopped and waited for before its
    patches are undone, so none takes the next test's scripted replies."""
    try:
        from utk_curio.backend.app.agents.application.turns import turn_jobs
    except ImportError:  # a checkout whose turns run in their request
        turn_jobs = None

    agent_jobs.reset_registry()
    if turn_jobs is not None:
        turn_jobs.forget_all()
    yield
    if turn_jobs is not None:
        for job in turn_jobs.stop_all():
            if job.thread is not None:
                job.thread.join(30)
        turn_jobs.forget_all()
    agent_jobs.reset_registry()
