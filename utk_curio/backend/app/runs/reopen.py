"""What a dataflow shows when its owner opens it, or an editor she invited:
the results it was left with.

Each node a run executes (``run_plan.node_role`` ``run``) shows the newest
output the owner's runs kept (``runs/kept.py``) under the key the saved
dataflow gives its step: its code as a run sends it, its input as the nodes
above it are restored, the owner's packages and the datasets its code reads.
An editor sees the newest his own runs kept, keyed as they keep them: with
the owner's packages and his own (``kept.packages_key``) and the datasets as
his runs read them. Her saved outputs are told by the ones her runs read.

A key names the inputs its run read, which a node above run again names anew,
and it holds Curio's version and every package, so a result nothing in the
dataflow changed can be under another key. Then what made it tells
(``kept.made_from``). A node with neither shows its saved output, and one
with no saved output either, or whose saved output a run made from something
else or before its last result, that last result, marked out of date
(``OutputRef.stale``). Each node's last result stays past the kept outputs'
days (``kept._lasting``).

The nodes are walked in a run's order (``run_engine.plan_run``), so a node's
input is what the nodes above it show: one a run forwards hands its input on.
One only the browser makes (an Autark compute node, or an Autark map or plot
that also loads data or runs a pass) shows, on a canvas alone, the last result
a browser stored of it (``node_exec.NodeRun.result_of``), told as any other,
or its saved output. Nothing runs and nothing is written.
"""
from __future__ import annotations

import json

from utk_curio.backend.app.runs import kept


def _datasets_by_node(codes: dict, project_id: str, owner) -> dict:
    """``{node id: dataset identities}`` (``kept.datasets_read``) for each
    code in *codes*, every dataset they name resolved in one pass, as a run
    resolves a node's (``node_exec.resolve_dataset_paths``): a layer group's
    id as its layers."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.datasets.domain.layer_group import ids_read
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.execution.node_exec import MAX_EXEC_DATASET_IDS, resolve_dataset_ids

    named = {node_id: dataset_ids_in_code(code, limit=MAX_EXEC_DATASET_IDS) for node_id, code in codes.items()}
    formats: dict = {}
    # A shipped dataset a pip install leaves out is fetched as it resolves;
    # one that cannot be is left out, as a run leaves it.
    with left_out_files.failures():
        paths = resolve_dataset_ids(
            sorted({dataset_id for ids in named.values() for dataset_id in ids}), project_id, owner, formats,
        )
    return {
        node_id: kept.datasets_read(
            codes[node_id], project_id, owner,
            paths={dataset_id: paths[dataset_id] for dataset_id in ids_read(ids, formats) if dataset_id in paths},
        )
        for node_id, ids in named.items()
    }


def _ran_since(last, saved, by_name: dict) -> bool:
    """Whether a node ran to *last*, its last result, or reused it, after its
    output *saved* was made, whose own kept output is gone from *by_name* with
    what made it."""
    from utk_curio.backend.app.projects.services import _is_newer, _produced_at
    from utk_curio.backend.app.runs.service import _iso

    return (
        last is not None and saved.filename not in by_name
        and _is_newer(_iso(last.used_at), _produced_at(saved.filename))
    )


def last_results(
    owner, user_key: str, project_id: str, spec: dict, saved: list, *, editor=None, editor_key=None,
    kept_on=None, stale: bool = False,
) -> list:
    """The outputs *project_id* opens with for its owner, as ``OutputRef``s:
    *saved*, each node that the owner's runs kept a result for under its key,
    or from what makes it now, showing the newest such result instead. With
    *editor*, an editor the owner invited whose store is *editor_key*, the
    results his runs kept stand in, keyed as his runs keep them; the dataflow
    is planned from the owner's store (*user_key*), as his runs plan it. With
    *kept_on*, a hosted guest's own copy of the dataflow
    (``projects/visitor_copies.py``), the results their plays kept on it stand
    in, keyed as those plays key them: with the dataflow's datasets.

    With *stale*, as a canvas opens, a node with none of these shows its last
    result, marked out of date, and the nodes below are told by that result:
    one made from it is not out of date itself, as on the canvas that was
    left. Without it, as an agent reads the dataflow and tries it, such a node
    shows nothing, nor does one whose result was made from what it showed, or
    from what only a browser makes."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_engine import (
        PlanError,
        node_input,
        passed_on,
        plan_run,
        reads_no_input,
        sent_code,
    )
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.schemas import OutputRef
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    entries = owners = kept.owner_outputs(kept_on or project_id)
    keyer, keyer_key = owner, user_key
    if editor is not None:
        entries, keyer, keyer_key = kept.editor_outputs(project_id, getattr(editor, "id", None)), editor, editor_key
    if not (entries or owners) or not isinstance(spec, dict):
        return list(saved)
    try:
        plan = plan_run(
            spec, templates=roster_templates(user_key, project_id),
            labels=template_labels(user_key, project_id),
            packages=TemplateGrammars.for_account(user_key),
        )
    except PlanError:
        return list(saved)

    sent, codes = {}, {}
    # What only a browser makes shows on a canvas alone.
    kinds = ("run", "browser") if stale else ("run",)
    for node_id, step in plan.steps.items():
        if step.role not in kinds:
            continue
        try:
            sent[node_id] = sent_code(plan, step)
            # An Autark document is keyed by the JavaScript it compiles to.
            codes[node_id] = kept.step_call(plan, step, sent[node_id], None).code
        except Exception:  # noqa: BLE001 - a node whose code does not resolve or compile is not keyed
            sent.pop(node_id, None)
    datasets = _datasets_by_node(codes, project_id, keyer)
    # An editor's runs key with the owner's packages and his own, as they run.
    packages = kept.packages_key(user_key, keyer_key)
    # The last made or reused of each, the entries being so ordered.
    by_key, by_made, last = {}, {}, {}
    for entry in entries:
        by_key.setdefault(entry.step_key, entry)
        by_made.setdefault(entry.made_from, entry)
        last.setdefault(entry.node_id, entry)
    # Every kept output by each name its run gave it, since a JavaScript node's saved output is its table: the
    # owner's too for an editor, whose dataflow opens with her saved ones.
    by_name = {
        name: entry for entry in (*owners, *entries)
        for name in (entry.output_path, *json.loads(entry.artifact_ids or "[]"))
    }
    made = {name: entry.made_from for name, entry in by_name.items()}
    # What tells what a run now would make: the package stores and the datasets it reads, and what made its inputs. The
    # keyer's run, and for an editor the owner's too, whose runs made her saved outputs.
    runs = [((user_key, keyer_key), datasets, made)]
    if editor is not None:
        runs.append(((user_key,), _datasets_by_node(codes, project_id, owner), dict(made)))
    saved_by_node = {ref.node_id: ref for ref in saved}
    outputs: dict = {}
    shown: dict = {}
    left_out: set = set()
    for level in plan.levels:
        for node_id in level:
            step, ref = plan.steps[node_id], saved_by_node.get(node_id)
            input_ref = None if reads_no_input(step) else node_input(plan.spec, node_id, outputs)
            if step.role == "forward":
                if input_ref is not None:
                    outputs[node_id] = input_ref
                continue
            entry, now = None, [None]
            # A node waiting on a missing input has nothing to key.
            if node_id in sent and (input_ref is not None or reads_no_input(step) or not plan.spec.upstream_nodes(node_id)):
                call = kept.step_call(plan, step, sent[node_id], input_ref)
                now = [
                    kept.made_from(
                        call, packages=kept.packages_named(f"{step.node_type} {call.code}", *stores),
                        node_type=step.node_type, datasets=read[node_id], made=known,
                    ) for stores, read, known in runs
                ]
                key = kept.call_key(call, packages=packages, node_type=step.node_type, datasets=datasets[node_id])
                entry = by_key.get(key) or by_made.get(now[0])
            if entry is None and ref is not None and not (
                all(kept.changed(made.get(ref.filename), by) for by in now)
                or (step.role in kinds and _ran_since(last.get(node_id), ref, by_name))
            ):
                if stale or step.role == "run":
                    outputs[node_id] = {"path": ref.filename, "dataType": ref.data_type or ""}
                continue
            old = entry is None
            if old and stale and step.role in kinds:
                entry = last.get(node_id) or (ref and by_name[ref.filename])
            if entry is None:
                # It shows nothing: the nodes below it are told by what a run of it now would make.
                left_out.add(node_id)
                if now[0]:
                    outputs[node_id] = {"path": now[0]}
                    for (_stores, _read, known), by in zip(runs, now):
                        known[now[0]] = by
                continue
            output = json.loads(entry.output or "{}")
            shown[node_id] = OutputRef(
                node_id=node_id, filename=entry.output_path, data_type=output.get("dataType") or "", stale=old,
            )
            outputs[node_id] = passed_on(output)
    restored = [shown.get(ref.node_id, ref) for ref in saved if ref.node_id not in left_out]
    return restored + [ref for node_id, ref in shown.items() if node_id not in saved_by_node]


def shown_outputs(
    owner, user_key: str, project_id: str, spec: dict, saved: list, *, editor=None, editor_key=None,
    kept_on=None, kept: bool = True, handing_on: str | None = None, fed: str | None = None,
) -> tuple[dict, dict]:
    """``({node id: the output it shows}, {node id: its role})``, the
    dataflow opened as :func:`last_results` opens it, with the same
    arguments, or with *saved* alone when *kept* is false, as it opens for
    anyone its owner did not invite to edit it. Each output is a reference
    ``{"path", "dataType"}``: a node a
    run executes shows its newest kept result or its saved output, and a
    node a run forwards, such as a chart, shows what it is given, the output
    of the node above it or an ``outputs`` bundle of several in circle order.
    Each role is the node's ``run_plan.node_role``, and ``browser`` for a
    node a run forwards whose input a browser makes too: a node only a
    browser runs (``browser``) shows none. The node *handing_on* names, when
    only a browser runs it, shows what reaches its input as a node a run
    forwards does, with the role ``forward``, unless a node above it is one
    only a browser runs. The node *fed* names, whatever runs it, shows its
    input alone, never what it made of it: with the role ``forward``, or none
    and the role ``browser`` when only a browser holds a part of it. A
    dataflow that cannot be planned gives the outputs :func:`last_results`
    gives, *fed*'s left out, and no role. Nothing runs and nothing is
    written."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_engine import PlanError, node_input, plan_run, reads_no_input
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    refs = last_results(
        owner, user_key, project_id, spec, saved, editor=editor, editor_key=editor_key, kept_on=kept_on,
    ) if kept else list(saved)
    outputs = {ref.node_id: {"path": ref.filename, "dataType": ref.data_type or ""} for ref in refs}
    try:
        plan = plan_run(
            spec, templates=roster_templates(user_key, project_id),
            labels=template_labels(user_key, project_id),
            packages=TemplateGrammars.for_account(user_key),
        )
    except PlanError:
        outputs.pop(fed, None)
        return outputs, {}
    roles = {node_id: step.role for node_id, step in plan.steps.items()}
    for level in plan.levels:
        for node_id in level:
            step = plan.steps[node_id]
            if step.role == "forward" and any(
                roles.get(upstream) == "browser" for upstream in plan.spec.upstream_nodes(node_id)
            ):
                roles[node_id] = "browser"
            if node_id == handing_on and step.role == "browser" and not any(
                roles.get(upstream) == "browser" for upstream in plan.spec.upstream_nodes(node_id)
            ):
                roles[node_id] = "forward"
            if roles[node_id] == "browser":
                outputs.pop(node_id, None)
            elif roles[node_id] == "forward" and not reads_no_input(step):
                given = node_input(plan.spec, node_id, outputs)
                if given is not None:
                    outputs[node_id] = given
    if fed in plan.steps:
        given = node_input(plan.spec, fed, outputs)
        outputs.pop(fed, None)
        roles[fed] = "browser" if any(
            roles.get(upstream) == "browser" for upstream in plan.spec.upstream_nodes(fed)
        ) else "forward"
        if given is not None and roles[fed] == "forward":
            outputs[fed] = given
    return outputs, roles
