"""The headless dataflow runner (memo dev/67-7) — promoted from the Playwright
test utilities, generalized from raise-on-first-failure to accumulate-and-
report so agents can validate candidate content by ACTUALLY running the
dataflow through a node.

Execution semantics are byte-equivalent with the e2e runner (which imports
this module through a shim): topological order over data-flow edges,
``in_N`` input assembly, code-reference resolution, deterministic
seeding, pass-through for browser-only node types, and the canonical failure
predicate ``output.path == ""`` (benign warnings land in stderr on successful
runs — stderr-nonempty is NEVER the predicate).

``run_through_node`` adds the validation entry: the target's ancestor slice
only, an in-memory candidate-content overlay (the saved spec is never
mutated), per-node runtime-journal records (marked ``validation``), and
honest structured failure — including naming an UPSTREAM blocker instead of
blaming the node under validation.
"""

from __future__ import annotations

import contextlib
import os
import textwrap
import time

from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.execution import runtime_journal
from utk_curio.backend.app.execution.autk_spec_kind import (
    classify_autk_spec_string, is_autk_data_node, only_a_browser_makes, reads_input_tables,
)
from utk_curio.backend.app.execution.sandbox_auth import sandbox_headers
from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
from utk_curio.backend.app.execution.run_plan import goes_by_tabs, is_data_pool
from utk_curio.backend.app.execution.workflow_spec import (
    WorkflowSpec,
    bundled,
    input_by_tabs,
    parse_workflow_dict,
    picked_inputs,
    seed_node_code,
    several_inputs,
)
from utk_curio.backend.app.execution.code_references import CodeReferenceError
from utk_curio.common import autk_data_compiler
from utk_curio.common import redaction, server_runs
from utk_curio.sandbox import run_place

SANDBOX_CONNECT_TIMEOUT_S = 30
SANDBOX_GET_TIMEOUT_S = int(os.environ.get("CURIO_E2E_SANDBOX_GET_TIMEOUT", "300"))
# dev/115: ONE execution timeout for validation runs, aligned to the sandbox's
# own wall clock (supervisor DEFAULT_WALL_TIMEOUT_SECONDS = 300) — the old
# hardcoded 120 s cut every real data fetch short of the limit the sandbox
# itself would have enforced. Env-overridable; the interactive route's 600 s
# stays the upper reference.
DEFAULT_EXEC_TIMEOUT_S = 300


def exec_timeout_s() -> int:
    """The per-node sandbox execution timeout for validation runs, in seconds
    (``CURIO_VALIDATION_EXEC_TIMEOUT``; an unusable value falls back to the
    default rather than raising — a bad env var must not break every run)."""
    raw = os.environ.get("CURIO_VALIDATION_EXEC_TIMEOUT")
    if raw is None or not str(raw).strip():
        return DEFAULT_EXEC_TIMEOUT_S
    try:
        value = int(str(raw).strip())
    except ValueError:
        return DEFAULT_EXEC_TIMEOUT_S
    return value if value > 0 else DEFAULT_EXEC_TIMEOUT_S


class ExecutionTimeout(Exception):
    """dev/115: the sandbox did not answer within the execution timeout.

    Distinct from a transport failure on purpose: a node that hangs (a fetch
    without a timeout, an endpoint that never answers) is the CANDIDATE's
    behaviour and must be reported as the node's failure so the correction
    loop can fix it — never as ``infrastructure``, which leaves the node
    untouched and teaches nothing."""

    def __init__(self, seconds: int):
        super().__init__(f"the node did not finish within {seconds} s")
        self.seconds = seconds


# A validation run is a bounded, interactive slice, not a batch platform: at
# most this many nodes RUN in one (an ancestor whose earlier output is reused,
# and a pass-through node, run nothing). ``--validation-node-limit`` sets it.
VALIDATION_NODE_LIMIT = 25
_STDERR_TAIL_CHARS = 4000


def validation_node_limit() -> int:
    """How many nodes one validation run may execute
    (``CURIO_VALIDATION_NODE_LIMIT``, set by ``--validation-node-limit``); an
    unusable value falls back to the default, as ``exec_timeout_s`` does."""
    raw = os.environ.get("CURIO_VALIDATION_NODE_LIMIT")
    if raw is None or not str(raw).strip():
        return VALIDATION_NODE_LIMIT
    try:
        value = int(str(raw).strip())
    except ValueError:
        return VALIDATION_NODE_LIMIT
    return value if value > 0 else VALIDATION_NODE_LIMIT


def _sandbox_url() -> str:
    host = os.environ.get("FLASK_SANDBOX_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_SANDBOX_PORT", "2000"))
    return f"http://{host}:{port}"


def load_artifact_as_dict(artifact_id: str) -> dict:
    """Fetch a stored artifact from the sandbox and return its parsed representation."""
    import requests as _req

    resp = _req.get(
        f"{_sandbox_url()}/get",
        params={"fileName": artifact_id},
        headers=sandbox_headers(),
        timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
    )
    if resp.status_code == 401:
        raise RuntimeError(_SANDBOX_REJECTED.format(path="/get"))
    if not resp.ok:
        raise AssertionError(
            f"sandbox /get fileName={artifact_id} -> {resp.status_code}\n"
            f"{redaction.kept_line(resp.text, None, 2000)}"
        )
    result = resp.json()
    # No `json.loads(json.dumps(result, default=str))` round-trip: it is a no-op
    # that costs two extra copies of the whole artifact. `resp.json()` has
    # already parsed the body, so every value is JSON-native and `default` can
    # never fire. It matters here because this runs on the agent node-validation
    # path, against whatever a user's node produced - the e2e harness had the
    # same line and died with MemoryError on the largest example dataflow.
    result.pop("filename", None)  # artifact ID varies per execution run
    return result


#: dev/127: how much of a preview the BACKEND will hold. The sandbox bounds
#: rows; this bounds bytes, because a geodataframe's GeoJSON can be large even
#: at five rows and the comment on ``load_artifact_as_dict`` records what an
#: unbounded read once cost (MemoryError on the largest example dataflow).
ARTIFACT_PREVIEW_MAX_BYTES = 512_000
ARTIFACT_PREVIEW_MAX_ROWS = 5


def load_artifact_preview(
    artifact_id: str,
    *,
    max_rows: int = ARTIFACT_PREVIEW_MAX_ROWS,
    max_bytes: int = ARTIFACT_PREVIEW_MAX_BYTES,
    account: str | None = None,
    owners=(),
) -> dict | None:
    """A BOUNDED preview of a stored artifact, or None (memo dev/127).

    ``GET /get?fileName=…&maxRows=n`` is the sandbox's own preview path (it
    reads the row cap out of duckdb for tabular artifacts). The response is
    streamed and abandoned past *max_bytes*, so whatever the sandbox chooses to
    serialize cannot cost the backend its memory: an oversized preview is
    reported as no preview, which the caller states as an absent schema rather
    than as a guess.

    Read for the account *account* and the accounts whose files it reads for
    it, *owners*, as the run that made the artifact is made: the sandbox
    makes the read as that account's system account
    (``sandbox_client.sandbox_request``), and as no account's with None.

    Never raises: an unreachable sandbox, a 401, a 500 or a body that is not
    JSON all return None.
    """
    import json as _json

    import requests as _req

    from utk_curio.sandbox.isolation import accounts

    named = {accounts.ACCOUNT_HEADER: accounts.header_of(account, owners)} if account else None
    try:
        with _req.get(
            f"{_sandbox_url()}/get",
            params={"fileName": artifact_id, "maxRows": int(max_rows)},
            headers=sandbox_headers(named),
            timeout=(SANDBOX_CONNECT_TIMEOUT_S, SANDBOX_GET_TIMEOUT_S),
            stream=True,
        ) as resp:
            if not resp.ok:
                return None
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=32_768):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    return None  # too big to describe cheaply: no schema
                chunks.append(chunk)
        payload = _json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


#: The sandbox answered 401: the two processes disagree about the shared
#: secret. Named, so the infrastructure verdict tells the operator what to fix
#: instead of a bare ``401 Client Error``.
_SANDBOX_REJECTED = (
    "the sandbox rejected the backend on {path}: the two processes disagree "
    "about CURIO_SANDBOX_TOKEN, which usually means one of them was started "
    "outside 'curio start' or was restarted without the other"
)


def _http_exec(endpoint: str, payload: dict) -> dict:
    """POST one node execution to the sandbox; raises on transport failure
    (the caller maps that to an INFRASTRUCTURE outcome, never a node error).
    Carries the sandbox shared secret like the API bridge does.

    The sandbox keeps the connection busy while the run waits for its place,
    so the timeout covers the run and not the wait (#863, #889)."""
    import requests as _req

    from utk_curio.backend.app.execution.sandbox_client import read_timed_out

    seconds = exec_timeout_s()
    try:
        resp = _req.post(
            f"{_sandbox_url()}{endpoint}",
            json=payload,
            headers=sandbox_headers(),
            timeout=(SANDBOX_CONNECT_TIMEOUT_S, seconds),
        )
    except (_req.exceptions.Timeout, _req.exceptions.ConnectionError) as exc:
        if read_timed_out(exc):  # dev/115: the node's behaviour, not ours
            raise ExecutionTimeout(seconds) from exc
        raise
    if resp.status_code == 401:
        raise RuntimeError(_SANDBOX_REJECTED.format(path=endpoint))
    resp.raise_for_status()
    body = resp.json()
    if isinstance(body, dict) and body.get("error"):
        # The sandbox failed the run itself, after its status had gone out (#889).
        raise RuntimeError(f"the sandbox failed the run on {endpoint}: "
                           f"{body['error']}: {body.get('message')}")
    return body


def _resolve_input(spec: WorkflowSpec, node_id: str, outputs: dict, user_key: str | None = None) -> tuple[str | list, str]:
    """Mirror ``process_python_code``'s input resolution (single upstream =
    direct ref; fan-in = the outputs list itself, which the sandbox takes as
    it is, as Play sends it). One upstream that hands on a bundle sends the
    list a pass-through node gathered, or names the output that holds one (a
    tuple its node returned) by its id, as a file, as Play names a reference
    to a stored output (``node_exec.parse_input_ref``): the sandbox reads it
    by its id on every path, and an ``outputs`` wrapper it holds as the list
    it holds. A node that goes by the tabs of its input reads a Data Pool's, as
    in a run on the server (``run_engine.step_input``)."""
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    upstreams = spec.upstream_nodes(node_id)
    if not upstreams:
        return "", ""
    packages = TemplateGrammars.for_account(user_key)
    saved = {node.id: {"type": node.raw_type} for node in spec.nodes}
    how = goes_by_tabs(saved[node_id], packages)
    if how is not None:
        from utk_curio.backend.app.execution.node_exec import parse_input_ref

        forwards = {node.id for node in spec.nodes if node.category != "code"}
        ref = parse_input_ref(input_by_tabs(
            spec, node_id, {uid: bundled(ref) for uid, ref in outputs.items()},
            forwards=forwards, pools={uid for uid in forwards if is_data_pool(saved[uid], packages)}, how=how,
        ))
        return ref["path"], ref["dataType"]
    if len(upstreams) == 1:
        up = outputs.get(upstreams[0]) or {}
        if up.get("dataType") == "outputs":
            path = up.get("path")
            if isinstance(path, list):
                return path, "outputs"
            from utk_curio.backend.app.execution.node_exec import parse_input_ref

            ref = parse_input_ref({"path": path, "dataType": "outputs"})
            return ref["path"], ref["dataType"]
        return up.get("path", ""), up.get("dataType", "")
    several = several_inputs([outputs[uid] for uid in upstreams if uid in outputs])
    return several["path"], several["dataType"]


def _picked_values(
    spec: WorkflowSpec, node, outputs: dict, session_id: str | None, *, account: str | None, owners=(),
) -> dict:
    """What this run reads of the circles a dataset widget of *node* is
    picked by, before it writes the node's code (``workflow_spec.picked_inputs``):
    each upstream's output, read under the session this run runs its nodes
    in, for the account *account* and the *owners* its nodes are run for,
    as its nodes read their inputs."""
    from utk_curio.backend.app.execution.node_exec import read_artifact_value

    if not node.widgets:
        return {}
    refs = {
        slot: outputs.get(upstream)
        for slot, upstream in zip(spec.input_slots(node.id), spec.upstream_nodes(node.id))
    }
    return picked_inputs(
        node.widgets, refs,
        lambda _slot, ref: read_artifact_value(
            str(ref.get("filename") or ref.get("path") or ""), session_id=session_id,
            account=account, owners=owners,
        ),
    )


def _ancestor_slice(spec: WorkflowSpec, target_id: str) -> set[str]:
    """The target and every data-flow ancestor: the same slice a run up to a
    node takes (``run_plan.ancestors``)."""
    from utk_curio.backend.app.execution.run_plan import ancestors

    return ancestors(target_id, spec.edges)


def _acting_store(user_key: str, project_id: str, acting_user) -> tuple[str | None, object | None]:
    """The storage key of *acting_user*, the account a run is for, and, when
    that account is not the owner of the dataflow *project_id*, whose key
    *user_key* is, the owner's packages the dataflow uses
    (``packages.service.OwnersPackages``), as a Play of the account reads them
    (``node_exec.owners_packages_for``).

    The account is an editor the owner invited: the agents' routes, which
    start every run that names an acting account, admit only the owner and
    those editors (``access.agents_role``) and hand on the owner's key. So no
    database is asked here, and a run on a thread of its own resolves the
    same. ``(None, None)`` without an acting account."""
    if acting_user is None:
        return None, None
    from utk_curio.backend.app.execution.node_exec import exec_user_key
    from utk_curio.backend.app.packages.service import OwnersPackages

    acting_key = exec_user_key(acting_user)
    if not acting_key or not user_key or not project_id or acting_key == user_key:
        return acting_key, None
    return acting_key, OwnersPackages(user_key, project_id)


def run_account(user_key: str | None, project_id: str | None, acting_user) -> tuple[str | None, list]:
    """``(account, owners)``: the account a run through a node of the
    dataflow *project_id*, whose owner's key *user_key* is, is made for,
    *acting_user*'s when one acts, else *user_key*, and the owners whose files
    it reads for it, as :func:`run_through_node` names them to the sandbox
    (:func:`_acting_store`). What a read of that run's outputs is made for:
    for a hosted guest's run, the hosted guests' account, which it runs as
    (``exec_collections.read_account``)."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.execution.node_exec import library_keys_of

    acting_key, owners = _acting_store(user_key, project_id, acting_user)
    return read_account(acting_key or user_key), library_keys_of(owners).get("library_keys", [])


@contextlib.contextmanager
def _downloads_told(downloads, node_id: str):
    """Tell *downloads* how far each download on first use made inside the
    block, the resolution of *node_id*'s run, has come, and that they are
    over once they are (``left_out_files.reporting``, ``downloading``), in
    the fields a run's event says (``left_out_files.progress_fields``);
    nothing without *downloads*."""
    if downloads is None:
        yield
        return
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    def told(progress) -> None:
        downloads(node_id, left_out_files.progress_fields(progress))

    with left_out_files.reporting(told), left_out_files.downloading():
        yield


def _why_no_tiles(refused) -> tuple[str | None, str | None]:
    """Why a node does not get its map tiles (*refused*, a ``tile_asks.Refused``,
    or None when it does), as ``(the node's own problem, the download's)``: its
    own where other code would get them, so its author is asked for it."""
    if refused is None:
        return None, None
    return (str(refused), None) if refused.in_code else (None, str(refused))


def _reads_of_reused(user_key: str, project_id: str, ordered, node_id: str, prior_outputs: dict) -> list:
    """What the runs that made the outputs a slice reuses had read (step 5.11):
    one ``reads`` for each ancestor of *node_id* in *ordered* whose output in
    *prior_outputs* stands in for its run, from the dataflow's record whose
    output it is (``runtime_journal.reads_of_outputs``); None, not known, for
    an output with no name, one no record names, or one whose record says
    nothing of what it read."""
    reused = [
        prior_outputs[node.id] for node in ordered
        if node.id != node_id and isinstance(prior_outputs.get(node.id), dict)
    ]
    names = [output.get("path") for output in reused]
    if not all(isinstance(name, str) and name for name in names):
        return [None]
    return runtime_journal.reads_of_outputs(user_key, project_id, names)


def _autk_loads(ordered, target_id: str, user_key: str | None, load_data: bool) -> set[str]:
    """The Autark nodes of a slice whose data section its run loads, as a run
    on the server does (``run_engine.plan_run``): each one above the target
    whose document only loads data, and, with *load_data*, the target."""
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    others = [node for node in ordered if node.id != target_id and node.category != "code"]
    packages = TemplateGrammars.for_account(user_key) if others else None
    loads = {node.id for node in others
             if is_autk_data_node({"type": node.raw_type, "content": node.content}, packages)}
    return loads | {target_id} if load_data else loads


def _sandbox_unreachable(report: dict, exc: Exception, sent_keys, secrets: dict | None) -> dict:
    """*report*, ended by a sandbox that is down or did not answer (*exc*):
    infrastructure, never the node. Its words, kept by the one rule for a kept
    text, holding none of the run's keys, and never empty."""
    report["infrastructure"] = redaction.kept_line(sent_keys(str(exc)), secrets, 300).strip() or type(exc).__name__
    report["error"] = f"sandbox unreachable: {report['infrastructure']}"
    return report


def run_through_node(
    user_key: str,
    project_id: str,
    spec_dict: dict,
    node_id: str,
    *,
    candidate_content: str | None = None,
    seed: int = 42,
    session_id: str | None = None,
    exec_fn=None,
    node_limit: int | None = None,
    progress=None,
    as_validation: bool = True,
    dataset_paths: dict | None = None,
    dataset_formats: dict | None = None,
    dataset_problems: dict | None = None,
    exec_user_key: str | None = None,
    secrets: dict | None = None,
    collections: dict | None = None,
    media_dir: str | None = None,
    prior_outputs: dict | None = None,
    strict_upstream: bool = False,
    templates: dict | None = None,
    acting_user=None,
    keep_stdout: bool = False,
    downloads=None,
    download_failures: dict | None = None,
    photos=None,
    load_data: bool = False,
) -> dict:
    """Execute the dataflow's ancestor slice THROUGH *node_id* and report
    per-node outcomes (memo dev/67-7).

    An Autark node above the target whose document only loads data is run as
    its page has the server run it, the JavaScript its data section compiles
    to (``autk_data_compiler.compile_data_spec``), and the nodes below read
    the tables it loads. With *load_data*, the target is an Autark node, and
    its own data section is loaded so, its output being those tables; what
    it also draws or computes is not, so such a load leaves no record in the
    journal. Nodes above it run only when its data section reads what they
    hand on (``autk_spec_kind.reads_input_tables``).

    Nothing runs below an Autark node that computes, or draws and loads: only
    a browser makes what it hands on, and its own input in the place of that
    would fail a right step and pass a wrong one. The report is then
    ``notExecutable`` and ``browserInput``, unless *prior_outputs* holds it.

    *downloads*, when given, is told how far each download on first use of
    what a node of the slice reads has come, as ``downloads(node id,
    fields)``, the fields a run's event says (``left_out_files.progress_fields``:
    ``message``, ``done``, ``total``), and an empty message once that node's
    downloads are over, as a run on the server says its ``step_progress``.

    *download_failures*, when given, is a plan's Solve's record of the
    downloads on first use that failed in its run (``left_out_files.keeping``):
    a model's weights it holds are not downloaded again, the node that loads
    them failing at once with that failure, until they are in place, and a
    download of them that fails now joins it, under *node_id*.

    *photos* are the photos of map tiles the run reads and who started it
    (``run_tiles.Photos``), made for this thread by a caller that runs this on
    one of its own (``Photos.carried``). The tiles a Python node's code asks
    ``curio_load_tiles`` for are looked at before anything is downloaded for
    the node, and brought last, before the sandbox runs it, as on Play. When
    they do not come, the node fails with why: as any failure its code can
    mend, where the code asks for what it cannot have, else as a download that
    failed. Without *photos*, a node that needs tiles gets none: nobody is
    known to have started the run.

    With *keep_stdout*, the report also holds ``targetStdout``: everything
    the target printed, where its record keeps only the tail. It stays out of
    ``nodes``, which a run streams to the page.

    *media_dir* is the run's folder its caller resolved
    (``exec_collections``): each node of the slice derives in a folder of its
    own beside it (``media_dirs.run_folder_beside``), which the next node and
    a later attempt read by the rows' paths and the sweep removes once
    nothing has been written in it for the days a kept output lives.

    ``acting_user`` is the account's ``User`` row, captured in the request by
    a caller that runs this on a thread of its own: the models its nodes load
    are resolved from that account's store (else from *exec_user_key*'s, or
    *user_key*'s). When that account is an editor the owner of the dataflow,
    whose key *user_key* is, invited, the packages and models the dataflow
    uses come from her store, and any other from the editor's
    (:func:`_acting_store`). The sandbox is handed that account's key, in
    place of *exec_user_key*, as a play hands it, and for such an editor the
    owner's after it (``library_keys``): under fork isolation the run reads
    the account's node libraries, then hers.

    dev/115: ``dataset_paths`` (``{datasetId: absolutePath}`` for the code's
    ``curio_data_path("<id>")`` calls) and ``exec_user_key`` ride the
    payload exactly as the interactive ``/processPythonCode`` sends them —
    without them the Data Catalog's portable loader form failed under
    validation while working on Play. ``dataset_formats`` rides with them:
    how ``curio_load_data`` reads each, such as a layer group's entry naming
    its layers. ``dataset_problems`` (``{datasetId: message}``, from the
    same resolution's ``unavailable``) are the datasets whose file Curio
    downloads on first use and could not: a node whose code names one fails
    with the download's own message, and the sandbox is not asked, as on
    Play. A sandbox execution timeout is the
    NODE's failure (``ExecutionTimeout`` → error record, blocker), never
    infrastructure.

    - ``candidate_content`` overlays the target's content in memory — the
      saved spec is NEVER mutated here; only an approved Apply writes.
    - Every sandbox execution best-effort-writes the runtime journal with
      ``validation=True``.
    - Stops at the first failed node: downstream results would be
      meaningless. An upstream failure reports that node as ``blocker``.
    - Transport failures are INFRASTRUCTURE, never node errors: ``ok`` is
      False with ``infrastructure`` set and no node blamed.
    - A model's weights that fail to download on their first use (left out
      of a pip install, or named by a shipped package's ``fetch``) fail the
      node with the download's own error, and the sandbox is not asked, as
      on Play (``node_exec``). So does a folder or a file outside Curio that
      the node's code names and that cannot be read (``named_paths``).

    Returns ``{ok, target, order, nodes: {id: {status, stderrTail,
    stdoutTail, output, executed}}, blocker, infrastructure, error,
    notExecutable}``. ``notExecutable`` (dev/118): the TARGET's kind runs in
    the browser, not the sandbox — nothing was executed and nothing is
    claimed; the caller reports a labeled outcome, never a pass.
    """
    exec_fn = exec_fn or _http_exec
    spec = parse_workflow_dict(spec_dict, templates=templates)
    by_id = {n.id: n for n in spec.nodes}
    report: dict = {
        "ok": False,
        "target": node_id,
        "order": [],
        "nodes": {},
        "blocker": None,
        "infrastructure": None,
        "error": None,
        "notExecutable": False,
    }
    if node_id not in by_id:
        report["error"] = f"node {node_id!r} is not in the saved dataflow"
        return report
    target = by_id[node_id]
    target_content = target.content if candidate_content is None else candidate_content
    if target.category != "code" and not load_data:
        # dev/118: the overlay used to be computed and then skipped with the
        # rest of the pass-through handling, ending ``ok: True`` — a "pass" on
        # content nobody ran. Refuse first, by name.
        report["notExecutable"] = True
        report["error"] = (
            f"node {node_id!r} ({target.raw_type}) has no code the sandbox could run, as "
            "it works in the browser or through its own service; Run the dataflow to see it"
        )
        return report
    alone = load_data and not reads_input_tables({"content": target_content})
    wanted = {node_id} if alone else _ancestor_slice(spec, node_id)
    ordered = [n for n in spec.topo_sorted_nodes() if n.id in wanted]
    # Kahn appends cycle remnants at the end — a remnant with unexecuted
    # data dependencies means a cycle in the slice: refuse honestly.
    seen: set[str] = set()
    for node in ordered:
        for upstream in spec.upstream_nodes(node.id):
            if upstream in wanted and upstream not in seen:
                report["error"] = (
                    f"the upstream slice contains a cycle through {node.id!r}, and "
                    "validation needs an acyclic dataflow"
                )
                return report
        seen.add(node.id)
    prior_outputs = dict(prior_outputs or {})
    if any(n.id != node_id and n.category != "code" and only_a_browser_makes(n.content)
           and not isinstance(prior_outputs.get(n.id), dict) for n in ordered):
        report["notExecutable"] = report["browserInput"] = True
        report["error"] = "only a browser makes what it reads, so its code was not run; Run the dataflow to see it"
        return report
    limit = node_limit if node_limit is not None else validation_node_limit()
    loads = _autk_loads(ordered, node_id, user_key, load_data)
    # #467: the bound is on what the sandbox runs. An ancestor that reuses an
    # earlier output and a pass-through node run nothing; the target always runs.
    to_run = [
        n for n in ordered
        if (n.category == "code" or n.id in loads)
        and (n.id == node_id or not isinstance(prior_outputs.get(n.id), dict))
    ]
    if len(to_run) > limit:
        report["error"] = (
            f"the upstream slice has {len(to_run)} nodes to run (validation bound "
            f"{limit}); raise the bound with --validation-node-limit, or run the "
            "dataflow manually instead"
        )
        return report
    report["order"] = [n.id for n in ordered]
    outputs: dict[str, dict] = {}
    # For an editor the owner invited: the packages and models the dataflow
    # uses, read from the owner's store as the editor's Play reads them.
    acting_key, owners = _acting_store(user_key, project_id, acting_user)
    from utk_curio.backend.app.discovery.application.exec_collections import read_account, visitor_field
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.execution.node_exec import library_keys_of

    # Step 5.11: each record is the run of the account it is for, and its run
    # was handed every dataset and collection of the slice, whose nodes it
    # reads from, which decide who else reads what it printed. A slice handed
    # saved keys of its runner's read what only they may: not known. A slice
    # that reuses an ancestor's output in place of running it read what that
    # output was made of: the reads of the record of the run that made it,
    # found by the output's name, not the ancestor's code, which a person may
    # have changed since; an output no record names, or whose record says
    # nothing of what it read, is not known.
    ran_by = acting_key or exec_user_key or user_key
    # What each picked value is read for: the account each node's run below
    # is for (its ``sandbox_key``), the hosted guests' for a hosted guest's,
    # as it is marked, and for an editor the owner invited, hers after his
    # (``node_exec.library_keys_of``).
    read_key = read_account(acting_key or exec_user_key)
    read_owners = library_keys_of(owners).get("library_keys", [])
    slice_reads = None if secrets else run_text.reads(
        list(dataset_paths or {}), list(collections or {}),
        upstream=_reads_of_reused(user_key, project_id, ordered, node_id, prior_outputs),
    )

    def keys_now():
        """What takes out of a text a run returns or raises the keys it was
        handed and any of the dataflow's members', whole, before anything cuts
        it: made as the text is about to be told, with the keys saved by then."""
        return sink_keys.keys(dataflow=project_id, accounts=(user_key, acting_key, exec_user_key), also=secrets)

    for index, node in enumerate(ordered):
        if progress is not None:
            progress(node.id, index, len(ordered))
        if node.id != node_id and node.id in prior_outputs and isinstance(prior_outputs[node.id], dict):
            # dev/118 (DEC-075) commit 4: an ancestor that PASSED earlier in
            # this batch — its recorded output stands in for a re-run. The
            # target itself always runs. A vanished artifact surfaces on the
            # target's input load; the caller retries once without reuse.
            outputs[node.id] = dict(prior_outputs[node.id])
            report["nodes"][node.id] = {"status": "reused", "executed": False, "output": outputs[node.id]}
            continue
        content_text = node.content
        if candidate_content is not None and node.id == node_id:
            content_text = candidate_content
        is_load = node.id in loads
        is_code = node.category == "code" or is_load
        # dev/119: the template's engine routes the run; a load is JavaScript.
        is_py = not is_load and node.engine != "javascript"
        if strict_upstream and is_code and node.id != node_id and not (content_text or "").strip():
            # dev/118 live fix (2026-09-09), VALIDATION runs only: an upstream
            # code node with NO content used to run as a seed-only body, hand
            # None downstream, and let a dependent "pass" by coding around
            # None — a hollow pass. It is a blocker, by name, before anything
            # runs. A plain Run (dev/71) keeps Play's semantics: it runs what
            # is there.
            report["nodes"][node.id] = {"status": "empty", "executed": False}
            report["blocker"] = node.id
            report["upstreamEmpty"] = True
            report["error"] = (
                f"upstream node {node.id!r} has no content yet; solve or fill it first"
            )
            return report
        if not is_code:
            # Pass-through semantics (vis/pool), same as the e2e runner.
            upstreams = spec.upstream_nodes(node.id)
            if len(upstreams) == 1 and upstreams[0] in outputs:
                outputs[node.id] = outputs[upstreams[0]]
            elif len(upstreams) > 1:
                outputs[node.id] = several_inputs([outputs[uid] for uid in upstreams if uid in outputs])
            report["nodes"][node.id] = {"status": "pass-through", "executed": False}
            continue
        file_path, data_type = (
            _resolve_input(spec, node.id, outputs, user_key)
            if not is_load or reads_input_tables({"content": content_text}) else ("", "")
        )
        # #662: an unresolved reference is the node's own failure, reported
        # like a hang, without asking the sandbox.
        code_problem = None
        try:
            resolved = spec.node_code(
                node, "json" if is_load else "python" if is_py else "javascript", content_text,
                # A load's layer chips go by what each circle holds, as on its page.
                picked={slot: {"dataType": (outputs.get(source) or {}).get("dataType")} for slot, source in zip(
                    spec.input_slots(node.id), spec.upstream_nodes(node.id))} if is_load else _picked_values(
                    spec, node, outputs, session_id, account=read_key, owners=read_owners),
            )
            if is_load:
                resolved = autk_data_compiler.compile_data_spec(resolved)
        except CodeReferenceError as exc:
            resolved, code_problem = content_text, str(exc)
        except autk_data_compiler.AutkCompileError as exc:
            if not exc.refused:
                # No compiler or no Node here, or none in time: never the document.
                report["infrastructure"] = redaction.kept_line(keys_now()(str(exc)), secrets, 300).strip()
                report["error"] = f"an Autark node's data could not be loaded: {report['infrastructure']}"
                return report
            resolved, code_problem = content_text, str(exc)
        # The seed is written in Python: a JavaScript node's code goes as it is.
        seeded = seed_node_code(resolved, seed) if is_py else resolved
        payload = {
            # An import the sandbox makes dynamic starts its line.
            "code": textwrap.indent(seeded, "    ") if is_py else seeded,
            "file_path": file_path,
            "nodeType": node.raw_type,
            "dataType": data_type,
            # Validation runs never auto-install computed datasets.
            "save_dataset": False,
        }
        # Which input_k each value of the input is, as Play sends it.
        input_slots = [] if is_load else spec.input_slots(node.id)
        if input_slots:
            payload["input_slots"] = list(input_slots)
        if session_id:
            payload["session_id"] = session_id
        if dataset_paths:
            payload["dataset_paths"] = dict(dataset_paths)
        if dataset_formats:
            payload["dataset_formats"] = dict(dataset_formats)
        # The account the run is for, as a play names it: under fork isolation
        # the run reads that account's node libraries, and for an editor the
        # owner invited, hers after his (``node_exec.library_keys_of``); a
        # JavaScript node's Node runs as that account's system account, with
        # her group too.
        sandbox_key = acting_key or exec_user_key
        if sandbox_key:
            payload["user_key"] = sandbox_key
        # A hosted guest's run, in either language, on whatever thread it
        # runs, is marked theirs, for the sandbox to run as the hosted guests'
        # own system account.
        payload.update(visitor_field(sandbox_key))
        payload.update(library_keys_of(owners))
        if secrets:
            # dev/116: the connection keys the candidate names, resolved by the
            # caller in the request thread; the sandbox injects curio_secret().
            payload["secrets"] = dict(secrets)
        if collections:
            # Where each curio_load_collection("<id>") the slice reads keeps its
            # files, and where a node writes what it derives: the same
            # resolution /processPythonCode sends (discovery.application.exec_collections).
            payload["collections"] = dict(collections)
        if media_dir:
            # Each node a run's folder of its own, beside the one its caller
            # resolved, in the same account's or hosted guest's media folder:
            # no two nodes of the slice write one file.
            payload["media_dir"] = media_dirs.run_folder_beside(media_dir)
        download_problem = None
        if is_py and dataset_problems:
            # A dataset the node reads whose file failed to download on its
            # first use: the node fails with the download's own error, as
            # Play's does, where the sandbox would only say it is not here.
            from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code

            named = [dataset_problems[i] for i in dict.fromkeys(dataset_ids_in_code(seeded)) if i in dataset_problems]
            if named:
                download_problem = "\n\n".join(dict.fromkeys(named))
        looked = None
        if is_py and code_problem is None and download_problem is None:
            # The map tiles the node's code asks for are looked at before
            # anything is downloaded for it, as on Play (node_exec). A photo on
            # one of its circles is read as the node reads its inputs.
            from utk_curio.backend.app.execution import run_tiles

            def first_row(slot: int):
                name = run_tiles.stored_on(slot, file_path, data_type, input_slots)
                return name and run_tiles.read_first_row(
                    name, session_id=session_id, account=read_key, owners=read_owners,
                )

            try:
                looked = run_tiles.look(payload["code"], first_row=first_row, photos=photos)
            except SandboxTransportError as exc:
                return _sandbox_unreachable(report, exc, keys_now(), secrets)
            code_problem, download_problem = _why_no_tiles(looked.refused)
        if is_py and "curio_load_model" in seeded and (looked is None or looked.refused is None):
            # The model packages the node loads, as /processPythonCode
            # resolves them, from the acting account's store.
            from utk_curio.backend.app.datasets.infrastructure import left_out_files
            from utk_curio.backend.app.execution.node_exec import resolve_fetched_weights_for, resolve_models_for

            # On a pip install, weights its package leaves out download as
            # they resolve, as do the weights a shipped package's fetch names
            # on their first use, before the sandbox runs the node. A download
            # that fails ends the node's run here with its own error, as Play's
            # does (node_exec), where the sandbox would only say the model is
            # not here. How far each has come goes to *downloads*, and one
            # that failed in a plan's Solve's run is not asked for again.
            with (
                left_out_files.failures() as unavailable,
                left_out_files.keeping(download_failures, by=node_id),
                _downloads_told(downloads, node.id),
            ):
                if acting_user is not None:
                    models = resolve_models_for(seeded, acting_key, owners=owners)
                    model_weights = resolve_fetched_weights_for(seeded, acting_key, owners=owners) if models else {}
                else:
                    models = resolve_models_for(seeded, exec_user_key or user_key)
                    model_weights = resolve_fetched_weights_for(seeded, exec_user_key or user_key) if models else {}
            if unavailable:
                download_problem = "\n\n".join(
                    message for message in (download_problem, *unavailable.values()) if message
                )
            if models:
                payload["models"] = models
            if model_weights:
                # Weights a fetch names, kept under --model-weights-dir and
                # read where they are.
                payload["model_weights"] = model_weights
        if is_py:
            # The modules the node's package ships beside its templates, as
            # /processPythonCode resolves them (#468).
            from utk_curio.backend.app.execution.node_exec import resolve_document_rules, resolve_package_modules

            if owners is None:
                package_modules = resolve_package_modules(
                    node.raw_type, exec_user_key or user_key, project_id,
                )
            else:
                # An editor's run: a package the dataflow uses from the
                # owner's store, any other from the editor's own.
                package_modules = resolve_package_modules(
                    node.raw_type, acting_key, project_id, owners=owners,
                )
            if package_modules:
                payload["package_modules"] = package_modules
            if node.runs:
                # The rules of the document one of its functions takes, from
                # the same copy of the package.
                payload["document_rules"] = resolve_document_rules(
                    node.raw_type, acting_key if owners is not None else exec_user_key or user_key, project_id,
                    owners=owners,
                ) or {}
        endpoint = "/exec" if is_py else "/execJs"
        if looked is not None and code_problem is None and download_problem is None:
            # They come last: a node that fails before it runs asks for none.
            with _downloads_told(downloads, node.id):
                brought = looked.bring()
            if brought.tiles:
                payload["tiles"] = brought.tiles
            code_problem, download_problem = _why_no_tiles(brought.refused)
        if is_py and code_problem is None and download_problem is None and server_runs.FUNCTION in payload["code"]:
            # What a server has of the runs the node's code loads, as on Play,
            # but that it is sent none: nobody started this run to have it
            # compute anything.
            from utk_curio.backend.app.execution import run_servers
            from utk_curio.backend.app.execution.node_exec import read_setup
            from utk_curio.backend.app.packages.service import package_of_node

            def setup_on(circle: int):
                name = run_tiles.stored_on(circle, file_path, data_type, input_slots)
                return name, read_setup(name, session_id=session_id, account=read_key, owners=read_owners) if name else {}

            try:
                with _downloads_told(downloads, node.id):
                    runs = run_servers.bring(payload["code"], setup_on, asker=lambda circle: {
                        "name": "an agent", "dataflow": "0" * 16, "node": f"{circle:016x}",
                    }, **package_of_node(
                        acting_key if owners is not None else exec_user_key or user_key, node.raw_type, project_id,
                        owners=owners,
                    ))
            except SandboxTransportError as exc:
                return _sandbox_unreachable(report, exc, keys_now(), secrets)
            if runs.handed:
                payload["server_runs"] = runs.handed
            download_problem = runs.refused
        if is_py and code_problem is None and download_problem is None:
            # The folders and files outside Curio the node's code names, looked
            # at as it is about to run, as on Play: what a node above wrote is
            # there. Its own payload alone is given them, since no path is a
            # dataset's id (*slice_reads*).
            from utk_curio.backend.app.execution import named_paths

            with _downloads_told(downloads, node.id):
                there = named_paths.look(named_paths.in_code(payload["code"]))
            download_problem = "\n\n".join(named_paths.problems(there)) or None
            if there:
                payload["dataset_paths"] = {**(dataset_paths or {}), **{path: path for path in there}}
        started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.monotonic()
        sent_keys = keys_now()
        try:
            if code_problem is not None:
                result = {"stdout": [], "stderr": code_problem, "output": {"path": "", "dataType": ""}}
            elif download_problem is not None:
                result = {"stdout": [], "stderr": download_problem, "output": {"path": "", "dataType": ""}}
            else:
                result = sent_keys(exec_fn(endpoint, payload))
        except ExecutionTimeout as exc:
            # dev/115: a hang is the candidate's behaviour — reported as the
            # node's own failure so the correction loop sees it.
            result = {
                "stdout": [],
                "stderr": (
                    f"{exc} (sandbox execution timeout): the code hung or the "
                    "request has no timeout; add one and bound the fetch"
                ),
                "output": {"path": "", "dataType": ""},
            }
        except Exception as exc:
            return _sandbox_unreachable(report, exc, sent_keys, secrets)
        if result.get(run_place.REFUSED):
            # The sandbox refused the run before any of the node's code ran:
            # infrastructure too, never the node, and no outcome of the
            # node's for its journal. Why is on the reply's stderr.
            report["infrastructure"] = (
                redaction.kept_line(str(result.get("stderr") or ""), secrets, 300).strip()
                or str(result[run_place.REFUSED])
            )
            report["error"] = f"the sandbox refused the run: {report['infrastructure']}"
            return report
        duration_ms = int((time.monotonic() - t0) * 1000)
        out = result.get("output") or {}
        ok = bool(str(out.get("path") or ""))
        stderr_text = str(result.get("stderr") or "")
        stdout_raw = result.get("stdout")
        stdout_text = (
            "\n".join(str(line) for line in stdout_raw)
            if isinstance(stdout_raw, list)
            else str(stdout_raw or "")
        )
        record = {
            "status": "ok" if ok else "error",
            "executed": True,
            # The ends of what the node printed, holding none of the keys
            # its run was handed in a form the redactor reads (step 5.37).
            "stderrTail": redaction.redact_tail(stderr_text, secrets, _STDERR_TAIL_CHARS),
            "stdoutTail": redaction.redact_tail(stdout_text, secrets, 2000),
            "output": {
                "path": str(out.get("path") or ""),
                "dataType": str(out.get("dataType") or ""),
            },
            "durationMs": duration_ms,
        }
        if code_problem is None and download_problem is not None:
            # What the node reads could not be downloaded, or is not where its
            # code says: no change to its code mends that
            # (``validation.validate_candidate``).
            record["downloadFailed"] = True
        report["nodes"][node.id] = record
        if keep_stdout and node.id == node_id:
            report["targetStdout"] = stdout_text
        if not is_load or classify_autk_spec_string(content_text) == "data":
            runtime_journal.record_execution(
                user_key, project_id, node.id,
                code=content_text, stdout=stdout_raw, stderr=stderr_text, output=out,
                started_at=started_at,
                duration_ms=duration_ms, validation=as_validation,
                ran_by=ran_by, reads=slice_reads, secrets=secrets,
                made=runtime_journal.made_of(spec, node.id, {node_id: target_content}),
            )
        if not ok:
            report["blocker"] = node.id
            report["error"] = (
                f"node {node.id!r} failed"
                if node.id == node_id
                else f"upstream node {node.id!r} failed before the target ran"
            )
            return report
        outputs[node.id] = {"path": out["path"], "dataType": out["dataType"]}
    report["ok"] = True
    return report
