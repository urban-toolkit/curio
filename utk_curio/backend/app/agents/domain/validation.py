"""Deterministic node validation over the headless runner (memo dev/67-7).

Three roles, never blurred: the RUNNER executes, THIS module decides with
boring deterministic checks, the model only corrects (services' round loop)
and the user approves. The goal/intent is reported as evidence for human
judgment — never machine-judged.

Verdicts:
- ``pass`` — the upstream slice ran through the target; the target produced
  an output whose runtime data type is compatible with every consumer's
  declared input types (fail-open when a consumer's template is out of scope).
- ``fail`` — the target (``execution-error``), an upstream node
  (``upstream-blocker``), a precondition (cycle/bound/missing node), or a
  ``type-mismatch`` with a named consumer.
- ``infrastructure`` (the sandbox could not run code) and ``not-executable``
  (dev/118 → dev/119: the target's template has no code the sandbox could
  run, so nothing executed and nothing is claimed): never a content failure;
  the caller leaves the node's state untouched.
"""

from __future__ import annotations

from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.execution import runner
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import labels
from utk_curio.common import redaction

# Sandbox runtime dataType → template port type vocabulary. Unmapped types
# skip the compatibility check (fail-open — honesty over false alarms).
_RUNTIME_TO_PORT_TYPE = {
    "dataframe": "DATAFRAME",
    "geodataframe": "GEODATAFRAME",
    "list": "LIST",
    "dict": "JSON",
    "json": "JSON",
    "int": "VALUE",
    "float": "VALUE",
    "str": "VALUE",
    "bool": "VALUE",
    "raster": "RASTER",
}


def _strip_type_version(node_type: str) -> str:
    return node_type.split("@", 1)[0] if isinstance(node_type, str) else node_type


def _consumer_type_mismatch(
    spec_dict: dict, node_id: str, output_data_type: str, available: dict | None
) -> str | None:
    """A named mismatch between the target's RUNTIME output type and a
    consumer's DECLARED input types (dev/67-3 arity metadata), or None."""
    if not available:
        return None
    from utk_curio.backend.app.execution import runtime_journal

    absent = (output_data_type or "").strip().lower() in runtime_journal.NULL_OUTPUT_TYPES
    port_type = _RUNTIME_TO_PORT_TYPE.get((output_data_type or "").lower())
    if port_type is None and not absent:
        return None  # unmapped runtime type: fail open
    # dev/138: an ABSENT output is not an unmapped one. `return None` types as
    # "null", which has no port — and taking the fail-open path for it let the
    # owner's `edd71e67` write a node that produced nothing and call it solved.
    # A type this build does not recognize still fails open, just above.
    dataflow = (spec_dict or {}).get("dataflow") or {}
    nodes = {n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict)}
    templates = node_names.labels_of(available.values())
    for edge in dataflow.get("edges") or []:
        if not isinstance(edge, dict) or edge.get("source") != node_id:
            continue
        if edge.get("type") == "Interaction":
            continue
        consumer = nodes.get(edge.get("target")) or {}
        entry = available.get(_strip_type_version(str(consumer.get("type") or "")))
        if entry is None:
            continue  # out-of-scope template: fail open
        declared: set[str] = set()
        for port in entry.get("inputs") or []:
            declared.update(t.upper() for t in port.get("types") or [])
        if not declared:
            continue
        if absent:
            label = labels.node_label(consumer, templates=templates) or edge.get("target") or "?"
            return agent_text.message(
                "result-shape.consumer-no-output", label=repr(str(label)), declared=', '.join(sorted(declared)),
            )
        if port_type not in declared:
            label = labels.node_label(consumer, templates=templates) or edge.get("target") or "?"
            return agent_text.message(
                "result-shape.consumer-type-mismatch", output_data_type=repr(output_data_type),
                label=repr(str(label)), declared=', '.join(sorted(declared)),
            )
    return None


def validate_candidate(
    user_key: str,
    project_id: str,
    spec_dict: dict,
    node_id: str,
    candidate_content: str,
    *,
    session_id: str | None = None,
    exec_fn=None,
    progress=None,
    available_templates: dict | None = None,
    dataset_paths: dict | None = None,
    dataset_formats: dict | None = None,
    dataset_problems: dict | None = None,
    exec_user_key: str | None = None,
    secrets: dict | None = None,
    prior_outputs: dict | None = None,
    templates: dict | None = None,
    acting_user=None,
    keep_stdout: bool = False,
    collections: dict | None = None,
    media_dir: str | None = None,
    downloads=None,
    download_failures: dict | None = None,
    photos=None,
    load_data: bool = False,
) -> dict:
    """Run the dataflow through *node_id* with the candidate overlaid and
    return ``{"verdict", "evidence"}`` (see module docstring). With
    *load_data*, the candidate is an Autark document, whose data section is
    loaded in place of code (``runner.run_through_node``): what it loads is a
    list of tables, which the nodes below read by their names, so their
    declared types say nothing of it. *downloads*
    rides through to the runner, which tells it how far each download on
    first use of what a node reads has come (``runner.run_through_node``),
    and a node that failed because what it reads could not be downloaded
    marks the evidence ``downloadFailed``. *download_failures*, a plan's
    Solve's record of the downloads that failed in its run, rides through
    too: a model's weights it holds are not downloaded again. dev/115:
    ``dataset_paths`` / ``dataset_formats`` / ``exec_user_key`` ride through
    to the runner so the Data Catalog's ``curio_data_path("<id>")`` loaders
    resolve exactly as on Play, and ``dataset_problems``, why each dataset
    whose file failed to download could not be had, fails the node that
    reads it with that reason, as on Play. ``acting_user`` (#485) is the account's
    ``User`` row, captured in
    the request: validation runs on a thread of its own, where the account's
    collections and added models cannot be found without it. With
    *keep_stdout*, a pass also holds ``stdout``, the target's whole output,
    for a check that reads what the run printed, and ``outputs``, the stored
    output of each node of the slice, for one that reads the target's inputs.

    *collections* and *media_dir* are the collections the run reads and
    where it writes what it derives, as the caller looked them up: a Solve
    looks them up on the thread that starts the attempt, since the thread
    that runs it holds no app context and serves no sign-in
    (``VerifiedRounds._round_collections``). Without *collections* they are
    looked up here, as Play's and an agent's Run node's are. *photos*, the
    photos of map tiles the run reads and who started it, are made on that
    thread too and ride through to the runner, which brings the tiles a
    node's code asks for."""
    from utk_curio.backend.app.discovery.application.exec_collections import (
        resolve_spec_collections,
    )
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.execution.code_references import node_run_code

    dataflow = (spec_dict or {}).get("dataflow") or {}
    node = next(
        (n for n in dataflow.get("nodes") or []
         if isinstance(n, dict) and n.get("id") == node_id),
        {},
    )
    if collections is None:
        # The candidate as the run writes it, with the node's widgets. Under
        # the key of the account the run is for, as Play's and an agent's Run
        # node's: what it derives goes to that account's media folder, and
        # the dataflow's collections are read from the store that holds them.
        collections, media_dir = resolve_spec_collections(
            spec_dict, node_exec.exec_user_key(acting_user) or exec_user_key or user_key,
            node_run_code({**node, "content": candidate_content}),
            user=acting_user, dataflow_id=project_id,
        )
    report = runner.run_through_node(
        user_key, project_id, spec_dict, node_id,
        candidate_content=candidate_content,
        session_id=session_id, exec_fn=exec_fn, progress=progress,
        dataset_paths=dataset_paths, dataset_formats=dataset_formats, dataset_problems=dataset_problems,
        exec_user_key=exec_user_key, secrets=secrets,
        collections=collections, media_dir=media_dir,
        prior_outputs=prior_outputs,
        strict_upstream=True,  # dev/118: an empty upstream is a blocker, never None downstream
        templates=templates,  # dev/119: the roster classifies executability
        acting_user=acting_user,
        keep_stdout=keep_stdout,
        downloads=downloads,
        download_failures=download_failures,
        photos=photos,
        load_data=load_data,
    )
    executed = [nid for nid, rec in report["nodes"].items() if rec.get("executed")]
    reused = [nid for nid, rec in report["nodes"].items() if rec.get("status") == "reused"]
    evidence: dict = {
        "order": report["order"],
        "executedNodes": executed,
        "goal": str(node.get("goal") or "")[:300],
    }
    if reused:
        # dev/118 commit 4: which ancestors stood in by their earlier output.
        evidence["reusedNodes"] = reused
    if report.get("infrastructure"):
        evidence.update({"kind": "infrastructure", "detail": report["infrastructure"]})
        return {"verdict": "infrastructure", "evidence": evidence}
    if report.get("notExecutable"):
        # dev/118 (DEC-075): a browser-rendered kind. Not a failure of the
        # content and not a pass — a labeled outcome with nothing executed.
        evidence.update({"kind": "not-executable", "detail": report.get("error")})
        if report.get("browserInput"):
            # Code that reads what only a browser makes: written, with no verdict.
            evidence["browserInput"] = True
        return {"verdict": "not-executable", "evidence": evidence}
    target_record = report["nodes"].get(node_id) or {}
    if not report["ok"]:
        blocker = report.get("blocker")
        if blocker and blocker != node_id:
            blocker_record = report["nodes"].get(blocker) or {}
            blocker_node = next(
                (n for n in dataflow.get("nodes") or []
                 if isinstance(n, dict) and n.get("id") == blocker),
                {},
            )
            evidence.update({
                "kind": "upstream-blocker",
                "blocker": blocker,
                "blockerLabel": labels.node_label(
                    blocker_node, templates=node_names.labels_of((available_templates or {}).values()),
                ) or str(blocker),
                "stderrTail": blocker_record.get("stderrTail", ""),
                "detail": report.get("error"),
            })
            if report.get("upstreamEmpty"):
                # dev/118: the upstream has no content — nothing to correct
                # here; the dependent waits for it.
                evidence["upstreamEmpty"] = True
        elif blocker == node_id:
            evidence.update({
                "kind": "execution-error",
                "stderrTail": target_record.get("stderrTail", ""),
                "detail": report.get("error"),
            })
        else:
            evidence.update({"kind": "precondition", "detail": report.get("error")})
        if blocker and (report["nodes"].get(blocker) or {}).get("downloadFailed"):
            # What the failed node reads could not be downloaded on its first
            # use: no correction of the code mends that.
            evidence["downloadFailed"] = True
        return {"verdict": "fail", "evidence": evidence}
    output_data_type = (target_record.get("output") or {}).get("dataType", "")
    evidence["outputDataType"] = output_data_type
    # dev/118 commit 4: the artifact record a dependent's validation may reuse
    # for this node within the same batch (an id in the sandbox store — plain
    # data, never content).
    if isinstance(target_record.get("output"), dict) and target_record["output"].get("path"):
        evidence["output"] = {"path": target_record["output"]["path"], "dataType": output_data_type}
    if target_record.get("durationMs") is not None:
        evidence["durationMs"] = target_record["durationMs"]
    # Successful runs may still carry benign warnings — evidence, not verdict.
    # Their end, holding none of the keys the run was handed (step 5.37).
    if target_record.get("stderrTail"):
        evidence["warnings"] = redaction.redact_tail(target_record["stderrTail"], secrets, 1000)
    mismatch = None if load_data else _consumer_type_mismatch(
        spec_dict, node_id, output_data_type, available_templates
    )
    if mismatch:
        evidence.update({"kind": "type-mismatch", "detail": mismatch})
        return {"verdict": "fail", "evidence": evidence}
    evidence["kind"] = "executed"
    passed = {"verdict": "pass", "evidence": evidence}
    if keep_stdout:
        passed["stdout"] = report.get("targetStdout") or ""
        passed["outputs"] = {nid: rec["output"] for nid, rec in report["nodes"].items() if rec.get("output")}
    return passed
