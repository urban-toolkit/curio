"""The monitor routes.

All seven are public and unauthenticated, like ``/version`` and
``/api/config/public``, and all seven exist on every instance. There is no
deploy gate: a laptop benefits from the error log as much as a server does, and
a page that only appears in one posture is a page nobody remembers exists.

Read ``errors.py``'s module docstring before changing what the errors route
returns. It is deliberately exempt from the anonymity rule the other five GETs
are tested against. The LLM route's model names, this Curio's own, the
versions of Curio the usage and open-files routes mark their deploys with, and
on ``/api/monitor`` the host and port of the search provider the agents ask,
the status row's Discovery items, each named by the host of the sources Curio
ships on it, its source's name and its sources' names, and the AI row's
models, named as the LLM route names them, are the only free text those five
carry (``llm_performance.py``, ``usage.py``, ``agents/application/tools.py``'s
``search_provider``, ``status.py``).

``/api/monitor`` also begins the status checks the first time it is asked
after a start, of any kind (``status.mark_visit``).

In a start of several backend processes nginx sends these routes to the home
process, and they answer for the whole backend. ``/api/monitor`` (its node
runs and memory) and ``/errors`` ask every other process for its part and
merge it with this one's, and say which processes answered in
``backendProcesses`` (``processes.py``); the parts each process answers with
are registered here. ``/llm``, ``/usage`` and ``/open-files`` read the
monitor's history files, which every process writes (``history.py``). With
one process nothing is asked.
"""

from __future__ import annotations

import os
import platform
import time

from flask import Blueprint, jsonify, request

from utk_curio.backend.app.common.address_limiter import AddressLimiter
from utk_curio.backend.app.monitor import (
    counters,
    errors,
    hardware,
    llm_performance,
    open_files,
    processes,
    stats,
    status,
    storage,
    usage,
)
from utk_curio.common import json_text

monitor_bp = Blueprint("monitor", __name__, url_prefix="/api/monitor")

# Shorter than the version badge's 5s. The page polls every 5s, so a deadline
# at or above the poll interval would let requests stack up against a hung
# sandbox instead of failing fast and rendering "unreachable".
SANDBOX_MONITOR_TIMEOUT = 3

# A browser error report is a few hundred bytes. Anything approaching this is
# either a bug or an attempt to fill the window with one request.
MAX_CLIENT_REPORT_BYTES = 16 * 1024
MAX_CLIENT_MESSAGE_CHARS = 2000
MAX_CLIENT_STACK_CHARS = 8000

_PER_IP_PER_MINUTE = 10
_GLOBAL_PER_MINUTE = 100


def _sandbox_monitor():
    """The sandbox's counters, or None when it cannot be reached.

    Degrades rather than failing, for the same reason ``/version`` does: a
    monitor page that 502s because the sandbox is the thing being monitored is
    the exact failure mode to avoid.

    A sandbox that is merely DOWN is an expected outcome and returns None
    quietly. ``_sandbox_call`` signals that by returning a Flask
    ``(response, status)`` TUPLE rather than a ``requests.Response``, so the
    isinstance check below is how "down" is recognised. Without it a tuple
    still degrades, but only by raising AttributeError into the catch-all,
    which would make an ordinary restart indistinguishable from a bug in this
    function. Anything that reaches the catch-all is therefore genuinely
    unexpected, and is logged so it is not silent. (The log dedups, so a
    persistent fault on a 5s poll collapses to one entry with a count.)
    """
    from utk_curio.backend.app.api.routes import _sandbox_call

    try:
        response = _sandbox_call(
            "get", "/monitor",
            label="/api/monitor", timeout=SANDBOX_MONITOR_TIMEOUT,
        )
        if isinstance(response, tuple):
            return None
        if response.status_code != 200:
            return None
        payload = json_text.reply(response)
        return payload if isinstance(payload, dict) else None
    except ValueError:
        # A 200 whose body is not JSON. Odd but not actionable, and not a
        # fault in this process.
        return None
    except Exception as exc:  # noqa: BLE001 - a monitor never fails over its subject
        errors.record(
            "backend",
            summary=f"Monitor could not read the sandbox: {type(exc).__name__}",
            detail=str(exc),
        )
        return None


def _unreachable_sandbox() -> dict:
    return {
        "reachable": False,
        "isolation": None, "isolationActive": None, "zygoteRunning": None,
        "parallelism": None, "slotsInUse": None,
        "memoryLimitMb": None, "cpuSecondsLimit": None,
        "wallTimeoutSeconds": None,
        "total": None, "isolated": None, "inProcess": None,
        "childDeaths": None, "execLock": None,
    }


def _sandbox_section(payload) -> dict:
    if not payload:
        return _unreachable_sandbox()
    return {
        "reachable": True,
        "isolation": payload.get("isolation"),
        "isolationActive": payload.get("isolation_active"),
        "zygoteRunning": payload.get("zygote_running"),
        "parallelism": payload.get("parallelism"),
        "slotsInUse": payload.get("slotsInUse"),
        "memoryLimitMb": payload.get("memory_limit_mb"),
        "cpuSecondsLimit": payload.get("cpu_seconds_limit"),
        "wallTimeoutSeconds": payload.get("wall_timeout_seconds"),
        "total": payload.get("total"),
        "isolated": payload.get("isolated"),
        "inProcess": payload.get("inProcess"),
        "childDeaths": payload.get("childDeaths") or {},
        # Per-call-site wait and hold time on the sandbox's process-wide
        # execution lock. Cumulative since the sandbox started: the stress
        # harness diffs two readings to get one tier's contention.
        "execLock": payload.get("exec_lock"),
    }


def _deployment_llm_configured() -> bool:
    from utk_curio.backend.app.agents.infrastructure.provider_config import deployment_config

    return deployment_config("", guest=False) is not None


#: The words ``hardLinkProtection`` says, by the value of the host's
#: ``fs.protected_hardlinks``; any other value, or none, is ``unknown``.
HARD_LINK_PROTECTION = {1: "on", 0: "off"}
HARD_LINK_PROTECTION_UNKNOWN = "unknown"


def _hard_link_protection() -> str:
    """Whether the host's hard link protection is on, read by the sandbox
    start's own check (``exec_folders.protected_hardlinks``)."""
    from utk_curio.sandbox.isolation import exec_folders

    return HARD_LINK_PROTECTION.get(exec_folders.protected_hardlinks(), HARD_LINK_PROTECTION_UNKNOWN)


def _deployment(sandbox) -> dict:
    """Configuration facts. Booleans and closed vocabularies only, but for
    the search provider's host and port.

    Every setting that has a value a person chose (the exec account name, the
    LLM base URL, model and key) is reported as "configured: true/false". The
    question an operator has is whether it is set, and the value itself would
    be the leak. The models of this Curio's own endpoint that answered
    requests are named on the LLM route instead (``llm_performance.py``).
    The search provider is the exception: which provider the agents' search
    asks is the question there, so ``searchProvider`` names the host and port
    of its URL, and nothing else of it, where a provider's key can be.
    """
    from utk_curio import __version__
    from utk_curio.backend import config
    from utk_curio.backend.app.agents import service as agents_service
    from utk_curio.backend.app.discovery import service as discovery_service
    from utk_curio.backend.app.packages.routes import common as packages_routes_common

    bucket_mounts = discovery_service.bucket_mounts_status()
    return {
        "version": __version__,
        "isolation": (sandbox or {}).get("isolation") or "unknown",
        "isolationActive": (sandbox or {}).get("isolation_active") or "unknown",
        # The limit isolated nodes run under: cgroup, address space (and why
        # not a cgroup, in words from a closed list), or none.
        "memoryLimit": (sandbox or {}).get("memory_limit") or "unknown",
        "memoryLimitReason": (sandbox or {}).get("memory_limit_reason"),
        "execUserConfigured": bool(os.environ.get("CURIO_EXEC_USER", "").strip()),
        # The host's fs.protected_hardlinks: on, off, or unknown where it
        # cannot be read.
        "hardLinkProtection": _hard_link_protection(),
        "authEnabled": not config.CURIO_NO_AUTH,
        "projectsEnabled": not config.CURIO_NO_PROJECT,
        "guestLoginAllowed": bool(config.ALLOW_GUEST_LOGIN),
        # The switch the package and dataset catalog routes obey.
        "factoryPublishAllowed": bool(packages_routes_common.CURIO_ALLOW_FACTORY_CATALOG_PUBLISH),
        "saveNodeOutputDefault": bool(config.CURIO_DEFAULT_SAVE_NODE_OUTPUT),
        # Curio's default, which a signed-in user falls back to: the operator's
        # endpoint with a model (``provider_config.deployment_config``).
        "llmProviderConfigured": _deployment_llm_configured(),
        # Whether the operator named a search provider (--agent-search-url);
        # web.search reads the same variable and has a keyless default.
        "searchToolConfigured": bool(os.environ.get("CURIO_SEARCH_URL", "").strip()),
        # The host and port web.search asks, that URL's or its default's:
        # searxng:8080 on the hosted stacks, api.duckduckgo.com unset.
        "searchProvider": agents_service.search_provider(),
        # The bucket mount service's self-test (--bucket-mounts-dir): none,
        # pending, passed or unavailable, and why it is unavailable, in words
        # from a closed list. What went wrong, with its paths, is in the errors.
        "bucketMounts": bucket_mounts["state"],
        "bucketMountsProblem": bucket_mounts["problem"],
        "env": config.CURIO_ENV,
        "platform": platform.platform(),
        "pythonVersion": platform.python_version(),
    }


@monitor_bp.route("", methods=["GET"])
@monitor_bp.route("/", methods=["GET"])
def monitor_route():
    """The outside services' status row with the AI row of this Curio's own
    models, deployment config, execution health, accounts and content.
    Aggregates. In a start of several backend
    processes, the node runs and the backend's memory are every process's
    that answered."""
    # At the first request of a start, the status row's first round runs now
    # (status.py).
    status.mark_visit()
    asking = processes.ask("backend")
    sandbox = _sandbox_monitor()
    payload = {
        "generatedAt": _iso_now(),
        "uptimeSeconds": counters.uptime_seconds(),
        # What the last checks found, read from the monitor folder.
        "status": status.payload(),
        "deployment": _deployment(sandbox),
        "hardware": hardware.snapshot(
            sandbox_rss=(sandbox or {}).get("rss_bytes"),
        ),
        "execution": {
            "sandbox": _sandbox_section(sandbox),
        },
        "accounts": stats.accounts(),
        "content": stats.content(),
    }
    if asking is None:
        payload["execution"]["backend"] = counters.snapshot()
        return jsonify(payload)
    asked = asking.wait()
    parts = [_backend_part({}), *asked.parts.values()]
    payload["execution"]["backend"] = counters.merged([each.get("execution") for each in parts])
    payload["hardware"]["processes"]["backendRssBytes"] = _sum_of(each.get("rssBytes") for each in parts)
    payload["backendProcesses"] = asked.line()
    return jsonify(payload)


@monitor_bp.route("/storage", methods=["GET"])
def monitor_storage_route():
    """Disk usage across the state tree, from a cached walk. Aggregates."""
    return jsonify(storage.snapshot())


@monitor_bp.route("/llm", methods=["GET"])
def monitor_llm_route():
    """The performance of this Curio's own LLM models over the last 24 hours,
    7 days and 90 days, from the history file every backend process writes:
    requests, failures, response times, time to the first token and output
    tokens per second. Aggregates, naming models (``llm_performance.py``)."""
    return jsonify(llm_performance.snapshot())


@monitor_bp.route("/usage", methods=["GET"])
def monitor_usage_route():
    """What this Curio did for the people using it over the last 24 hours, 7
    days and 90 days, from the history files every backend process writes:
    node runs, Run All runs, agent turns and requests, each with its count,
    failures, average and 95th percentile time, the sessions seen, and the
    deploys. Aggregates, naming only versions (``usage.py``)."""
    return jsonify(usage.snapshot())


@monitor_bp.route("/open-files", methods=["GET"])
def monitor_open_files_route():
    """The backend's and the sandbox's open files and limits, sampled every
    hour, over the last 90 days, from the history file every backend process
    writes. Timestamps and numbers only (``open_files.py``). In a start of
    several backend processes, each hour shows its busiest process, against
    its own limit."""
    return jsonify(open_files.snapshot())


@monitor_bp.route("/errors", methods=["GET"])
def monitor_errors_route():
    """Recent failures, RAW. See errors.py for what this exposes and why. In
    a start of several backend processes, every process's that answered,
    each entry naming its process."""
    asking = processes.ask("errors")
    sandbox = _sandbox_monitor()
    sandbox_entries = (sandbox or {}).get("errors") if sandbox else None
    if asking is None:
        payload = errors.snapshot(sandbox_entries=sandbox_entries)
    else:
        asked = asking.wait()
        payload = errors.merged({asked.here: errors.part(), **asked.parts}, sandbox_entries=sandbox_entries)
        payload["backendProcesses"] = asked.line()
    payload["generatedAt"] = _iso_now()
    payload["sandboxWindow"] = (sandbox or {}).get("errorWindow")
    return jsonify(payload)


# -- each process's part, which the home process of a start of several asks for

@processes.part("backend")
def _backend_part(_arguments: dict) -> dict:
    """This process's node runs and its memory: its part of ``/api/monitor``."""
    return {"execution": counters.part(), "rssBytes": hardware.process_rss_bytes()}


@processes.part("errors")
def _errors_part(_arguments: dict) -> dict:
    """This process's error log."""
    return errors.part()


def _sum_of(values) -> int | None:
    """The sum of the whole numbers among *values*; None when there is none."""
    numbers = [value for value in values if isinstance(value, int) and not isinstance(value, bool)]
    return sum(numbers) if numbers else None


@monitor_bp.route("/errors/client", methods=["POST"])
def monitor_client_error_route():
    """Accept one browser error report.

    Always answers 204, whatever happens. This endpoint is called from a
    window error handler, so any status a caller might retry on, or any body a
    caller might parse, risks turning one broken render into a request loop.
    A refused report is counted, not reported.
    """
    if request.content_length and request.content_length > MAX_CLIENT_REPORT_BYTES:
        errors.record_dropped_client()
        return "", 204

    if not _allow_client_report(request.remote_addr or "unknown"):
        errors.record_dropped_client()
        return "", 204

    try:
        body = request.get_json(silent=True) or {}
        message = str(body.get("message") or "").strip()[:MAX_CLIENT_MESSAGE_CHARS]
        stack = str(body.get("stack") or "")[:MAX_CLIENT_STACK_CHARS]
        page = str(body.get("url") or "")[:500]
        agent = str(body.get("userAgent") or "")[:300]
        if not message and not stack:
            errors.record_dropped_client()
            return "", 204
        errors.record(
            "client",
            summary=message or "Browser error",
            detail=stack,
            context={"url": page, "userAgent": agent},
        )
    except Exception:  # noqa: BLE001
        errors.record_dropped_client()
    return "", 204


def _allow_client_report(key: str) -> bool:
    """Token bucket per address plus a global ceiling. In-process, no store.

    Both buckets matter: the per-address one stops a single browser in a render
    loop, the global one stops a spread-out flood from filling the window.
    """
    try:
        return _client_reports.allow(key, time.monotonic())
    except Exception:  # noqa: BLE001
        return False


# The buckets behind :func:`_allow_client_report`: a report spends a token
# from both or from neither (``common/address_limiter.py``).
_client_reports = AddressLimiter(_PER_IP_PER_MINUTE, _GLOBAL_PER_MINUTE)


def reset_rate_limit() -> None:
    """For tests only."""
    _client_reports.reset()


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
