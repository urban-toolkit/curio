"""What a dataflow shows whoever opens it: the results it was left with,
whoever ran them.

Each node a run executes (``run_plan.node_role`` ``run``), or one of a package
that is not installed here (``missing``), shows the newest
output the runs of its owner and of the editors she invited kept
(``runs/kept.py``) under the key the saved dataflow gives its step: its code
as a run sends it, its input as the nodes above it are restored, the owner's
packages and the datasets its code reads. One a person's saved keys made
shows for that person alone (``kept.reader_of``).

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

A copy of a dataflow is given a record of its own of each result the original
shows whoever copies it (:func:`copy_results`), told by the same walk, so it
opens with them and its runs use them; and of each their own page computed
since, that nothing changed. What each holds is copied into the copier's
account, so the two go apart.

A hosted guest's own copy (``projects/visitor_copies.py``) is given none. A node
the guest's plays kept no result of shows the original's, told as a run of the
original is (:class:`_Under`), so one the guest has not changed shows it, and
one they have shows it out of date, as the canvas they left did.
"""
from __future__ import annotations

import contextlib
import json
import logging
from dataclasses import replace
from typing import NamedTuple, Optional

from utk_curio.backend.app.runs import kept
from utk_curio.common import server_runs

log = logging.getLogger(__name__)

#: How a node's result was found (:func:`_results`): under the key a run of
#: the node now looks up, so that run uses it; by what made it, so nothing in
#: the dataflow changed, though a run makes it again; or as the node's last,
#: out of date.
BY_KEY, BY_MADE, LAST = "key", "made", "last"


def _datasets_by_node(codes: dict, project_id: str, owner, seen: Optional[dict] = None) -> dict:
    """``{node id: dataset identities}`` (``kept.datasets_read``) for each
    code in *codes*, every dataset they name resolved in one pass, as a run
    resolves a node's (``node_exec.resolve_dataset_paths``), a layer group's
    id as its layers: the owner's, or that of the editor who has it
    (``node_exec.resolve_members_datasets``). The folders and files they name
    by a path are looked at together, but those *seen* holds already."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.datasets.domain.layer_group import ids_read
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.execution import named_paths
    from utk_curio.backend.app.execution.node_exec import MAX_EXEC_DATASET_IDS, resolve_members_datasets

    seen = {} if seen is None else seen
    outside = {node_id: named_paths.in_code(code) for node_id, code in codes.items()}
    seen.update(named_paths.look({path for paths in outside.values() for path in paths}.difference(seen), waits=False))
    named = {node_id: dataset_ids_in_code(code, limit=MAX_EXEC_DATASET_IDS) for node_id, code in codes.items()}
    formats: dict = {}
    # A shipped dataset a pip install leaves out is fetched as it resolves;
    # one that cannot be is left out, as a run leaves it.
    with left_out_files.failures():
        paths = resolve_members_datasets(
            sorted({dataset_id for ids in named.values() for dataset_id in ids}), project_id, owner, formats,
        )
    return {
        node_id: kept.datasets_read(
            codes[node_id], project_id, owner,
            paths={dataset_id: paths[dataset_id] for dataset_id in ids_read(ids, formats) if dataset_id in paths},
            seen={path: seen[path] for path in outside[node_id]},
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


def _planned(user_key: str, project_id: str, spec: dict):
    """The plan of a run of the whole dataflow *project_id*, *spec*, from the
    store *user_key* (``run_engine.plan_run``). Nothing here says a node's
    name, so its steps have none of the templates' labels."""
    from utk_curio.backend.app.execution.run_engine import plan_run
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    return plan_run(
        spec, templates=roster_templates(user_key, project_id), packages=TemplateGrammars.for_account(user_key),
    )


def as_stored(
    project, node_id: str, node_type: str, call: kept.StepCall, read, *, loads: Optional[str] = None,
) -> Optional[str]:
    """The code a run of *node_id* posts as *project*'s dataflow is stored, when
    *call*, what a run of it, of *node_type*, makes, is that one: its code with
    the values written in, its engine and its wired circles. None when it is
    not. *read* reads the value on one of the circles, for a dataset widget it
    picks (``run_engine.picked_values``). *loads* is the document of an Autark
    loader, whose code a page compiles with a bundle of its own
    (``NodeRun.loads``), and which tells it then. What the input is made of is
    its caller's to tell."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.execution.run_engine import picked_values, sent_code
    from utk_curio.backend.app.packages.service import canonical_template_id
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.common.autk_data_compiler import compile_data_spec

    user_key = _owner_user_dir_key(project)
    plan = _planned(user_key, project.id, dataflow_docs.read(user_key, project.id))
    step = plan.steps.get(node_id)
    if step is None or step.role not in ("run", "browser"):
        return None
    sent = sent_code(plan, step, picked_values(plan, step, call.input, read))
    stored = kept.step_call(plan, step, sent, None)
    if step.autk_data and loads is not None:
        call = replace(call, code=stored.code if loads == sent else compile_data_spec(loads))
    same = canonical_template_id(node_type) == canonical_template_id(step.node_type) and (
        (call.engine, call.code, tuple(call.slots or ())) == (stored.engine, stored.code, tuple(stored.slots or ()))
    )
    return stored.code if same else None


def codes_sent_now(user_key: str, project_id: str, spec: dict, node_id: str) -> list[str]:
    """The code a run of *node_id* sends with the dataflow *project_id* as
    *spec* has it, from the store *user_key*: the node's own with the values of
    its chips written in, or the JavaScript of an Autark document that only
    loads data. Of a node whose data an input picks, the code of each choice,
    since nothing here reads an input. Empty for one whose code does not
    resolve, and for one that runs nothing."""
    from utk_curio.backend.app.execution.code_references import CodeReferenceError
    from utk_curio.backend.app.execution.run_engine import codes_to_pick, sent_code

    plan = _planned(user_key, project_id, spec)
    step = plan.steps.get(node_id)
    if step is None or step.role not in ("run", "missing"):
        return []
    try:
        codes = [sent_code(plan, step)]
    except CodeReferenceError:
        codes = codes_to_pick(plan, step)
    return [kept.step_call(plan, step, code, None).code for code in codes]


class _Steps:
    """The nodes of *project_id*'s dataflow, *spec*, that show a result, each
    told as a run of it now would be from *owner*'s store (*user_key*), those
    only a browser runs among them with *browser*. A node whose data an input
    picks (``options.pickedBy``) is told by *entries*, the outputs kept there,
    the last made or reused first: which of its choices a run takes, only the
    input's value says, which an open does not read (:meth:`keyed`), and a copy
    reads for a result a page made (:meth:`pick`). *seen* is what the walks of
    one open or one copy found at the folders and files the nodes name by their
    path (``named_paths.look``), each looked at once for all of them, and what
    servers have of the runs they load (``run_servers.seen``). Raises
    ``run_engine.PlanError`` for a dataflow that cannot be planned."""

    def __init__(
        self, owner, user_key: str, project_id: str, spec: dict, *, browser: bool, entries: list = (),
        seen: Optional[dict] = None,
    ):
        from utk_curio.backend.app.execution.run_engine import codes_to_pick, sent_code

        self.plan = _planned(user_key, project_id, spec)
        self.kinds = ("run", "missing", "browser") if browser else ("run", "missing")
        # The code of each node as a run sends it, and the call that run
        # makes, on no input yet: of a node whose data an input picks, the
        # call of each choice, and the place of the one it picks once told.
        self.sent, self.calls, self.picks, self.picked = {}, {}, {}, {}
        # What tells the outputs kept, with the place of the last one it does.
        self.known = {
            told: place for place, entry in reversed(list(enumerate(entries)))
            for told in (entry.step_key, entry.made_from)
        }
        for node_id, step in self.plan.steps.items():
            if step.role not in self.kinds:
                continue
            try:
                self.sent[node_id] = sent_code(self.plan, step)
                # An Autark document is keyed by the JavaScript it compiles to, once.
                self.calls[node_id] = kept.step_call(self.plan, step, self.sent[node_id], None)
            except Exception:  # noqa: BLE001 - a node whose code does not resolve or compile is not keyed
                self.sent.pop(node_id, None)
                self.picks[node_id] = [
                    kept.step_call(self.plan, step, code, None) for code in codes_to_pick(self.plan, step)
                ]
        codes = {node_id: call.code for node_id, call in self.calls.items()}
        codes.update({
            (node_id, place): call.code for node_id, calls in self.picks.items() for place, call in enumerate(calls)
        })
        self.seen = {} if seen is None else seen
        self.datasets = _datasets_by_node(codes, project_id, owner, self.seen)
        self.packages = kept.packages_key(kept.packages_fingerprint(user_key))
        # An editor's step may name packages of his own.
        self.stores = kept.members_keys(project_id)

    def told(self, outputs: dict, made: dict):
        """Each node in a run's order, ``(node id, step, key, made from)``:
        the key a run of it now looks up (``kept.call_key``), and what that
        run would make its output from (``kept.made_from``), both None for a
        node with nothing to key. Its input is what the nodes above it show
        when its turn comes, *outputs*, and *made* says what made each output
        by its name: whoever walks sets both for each node it is given, and a
        node a run forwards hands its input on by itself."""
        from utk_curio.backend.app.execution.run_engine import step_input

        for level in self.plan.levels:
            for node_id in level:
                step = self.plan.steps[node_id]
                if step.role == "forward":
                    input_ref = step_input(self.plan, node_id, outputs)
                    if input_ref is not None:
                        outputs[node_id] = input_ref
                    continue
                yield node_id, step, *self.keyed(node_id, outputs, made)

    def keyed(self, node_id: str, outputs: dict, made: dict) -> tuple[Optional[str], Optional[str]]:
        """The key and what makes the output of *node_id*, whose turn it is
        (:meth:`told`). One whose data an input picks is told by the choice a
        kept output was made with: one with the key of a choice on this very
        input was made with the choice it picks. With none, as after an update
        of Curio, the last one made from what makes this input tells: the
        input can have been made again since, and hold another value. Both None
        when no output does."""
        from utk_curio.backend.app.execution import run_servers
        from utk_curio.backend.app.execution.run_engine import reads_no_input, step_input

        step = self.plan.steps[node_id]
        input_ref = step_input(self.plan, node_id, outputs)
        # A node waiting on a missing input has nothing to key.
        if input_ref is None and not reads_no_input(step) and self.plan.spec.upstream_nodes(node_id):
            return None, None

        def key(call, read) -> str:
            return kept.call_key(
                replace(call, input=input_ref), packages=self.packages, node_type=step.node_type, datasets=read,
            )

        def now(call, read) -> str:
            return kept.made_from(
                replace(call, input=input_ref), node_type=step.node_type, datasets=read, made=made,
                packages=kept.packages_named(f"{step.node_type} {call.code}", *self.stores),
            )

        def reads(call, read) -> tuple:
            # What a server has of the runs it loads is told by its input, which
            # only the walk knows.
            return call, {**read, **run_servers.seen(
                call.code, input_ref, call.slots, self.seen, sends=False, within=run_servers.OPEN_S,
            )}

        if node_id in self.sent:
            self._with_its_chips(step, input_ref)
            chosen = reads(self.calls[node_id], self.datasets[node_id])
        else:
            choices = [
                reads(call, self.datasets[node_id, place]) for place, call in enumerate(self.picks.get(node_id, ()))
            ]
            for tell in (key, now):
                if node_id not in self.picked:
                    told = {self.known.get(tell(*choice)): place for place, choice in enumerate(choices)}
                    told.pop(None, None)
                    if told:
                        self.picked[node_id] = told[min(told)]
            if node_id not in self.picked:
                return None, None
            chosen = choices[self.picked[node_id]]
        return key(*chosen), now(*chosen)

    def _with_its_chips(self, step, input_ref) -> None:
        """Tell *step* by its document as its run writes it on *input_ref*,
        which its layer chips go by (``run_engine.document_inputs``)."""
        from utk_curio.backend.app.execution.run_engine import document_inputs, sent_code

        types = document_inputs(self.plan, step, input_ref)
        with contextlib.suppress(Exception):
            sent = sent_code(self.plan, step, types) if types else self.sent[step.node_id]
            if sent != self.sent[step.node_id]:
                self.calls[step.node_id] = kept.step_call(self.plan, step, sent, None)
                self.sent[step.node_id] = sent

    def pick(self, nodes, shown: dict, read) -> None:
        """Tell the choice each of *nodes* whose data an input picks was made
        with (:attr:`picked`) by the value on its circle, as its run did, what
        each node shows being in *shown*, ``{node id: output}``, and ``read(step,
        input, circle)`` reading one (``run_engine.picked_values``). One whose
        value cannot be read, or picks no choice, is left untold."""
        from utk_curio.backend.app.execution.run_engine import node_input, picked_values, sent_code

        for level in self.plan.levels:
            for node_id in level:
                step, input_ref = self.plan.steps[node_id], node_input(self.plan.spec, node_id, shown)
                if step.role == "forward" and input_ref is not None:
                    shown[node_id] = input_ref
                elif node_id in nodes and node_id in self.picks:
                    with contextlib.suppress(Exception):
                        code = sent_code(self.plan, step, picked_values(self.plan, step, input_ref, read))
                        self.picked[node_id] = [call.code for call in self.picks[node_id]].index(code)

    def on_a_key(self, private: set) -> set:
        """The nodes whose result may rest on a person's saved key: those
        *private*, those whose code reads one, whether or not it is still
        saved, and every node below one."""
        from utk_curio.backend.app.users.connection_keys import secret_names

        def reads_one(node_id: str) -> bool:
            codes = [self.sent.get(node_id), *(call.code for call in self.picks.get(node_id, ()))]
            return any(map(secret_names, codes))

        found = set(private)
        for level in self.plan.levels:
            found |= {
                node_id for node_id in level
                if reads_one(node_id) or found.intersection(self.plan.spec.upstream_nodes(node_id))
            }
        return found


def _names_of(output_path: str, artifact_ids: str) -> list:
    """Every name its run gave a kept output, since a JavaScript node's saved
    output is its table."""
    return [output_path, *json.loads(artifact_ids or "[]")]


class _Kept:
    """The outputs *entries* kept on one dataflow, the last made or reused
    first, as a walk looks them up. One of a node of *own* is no last result."""

    def __init__(self, entries: list, own=frozenset()):
        self.by_key, self.by_made, self.last = {}, {}, {}
        for entry in entries:
            self.by_key.setdefault(entry.step_key, entry)
            self.by_made.setdefault(entry.made_from, entry)
            if entry.node_id not in own:
                self.last.setdefault(entry.node_id, entry)

    def of(self, key: Optional[str], now: Optional[str]) -> tuple:
        """The one a run that looks up *key* uses, else the one made from
        *now*, and how it was found; None for neither."""
        entry = self.by_key.get(key)
        if entry is None and now is not None:
            return self.by_made.get(now), BY_MADE
        return entry, BY_KEY


class _Under(NamedTuple):
    """The results a hosted guest's own copy shows in place, those of the
    dataflow it copies (``kept.copied_dataflow``): *entries*, what whoever
    opens that one reads, and *steps*, the copy's nodes told as its runs are,
    from its owner's store. A node made as it is there has the key it has
    there. *steps* is None when nothing is kept there."""

    entries: list
    steps: Optional[_Steps]

    @classmethod
    def of(cls, project_id: str, spec: dict, *, browser: bool, seen: dict) -> Optional["_Under"]:
        """Those under *project_id*, whose dataflow is *spec*; None for one that
        is no such copy. *seen* is :class:`_Steps`'."""
        from utk_curio.backend.app.projects.services import _owner_user_dir_key

        copied = kept.copied_dataflow(project_id)
        if copied is None:
            return None
        entries = kept.dataflow_outputs(copied.id)
        return cls(entries, _Steps(
            copied.owner, _owner_user_dir_key(copied), copied.id, spec, browser=browser, entries=entries, seen=seen,
        ) if entries else None)


def _results(
    steps: _Steps, entries: list, saved: list, *, stale: bool, own=frozenset(), tab=(), under: Optional[_Under] = None,
) -> tuple[dict, set]:
    """``({node id: (kept output, how it was found)}, the nodes that show
    nothing)``: which of *entries*, the outputs kept on a dataflow, the last
    made or reused first, each of *steps* shows (:func:`last_results`). A
    node in neither shows its output in *saved*. For the nodes *own*, that
    one shows over their last result: another person's run made it
    (:func:`copy_results`). One of *tab*, ``{node id: output}``, shows that one
    over any other, and is in neither. *under* are the results a hosted guest's
    copy shows in place, each after what its own runs kept."""
    from utk_curio.backend.app.execution.run_engine import passed_on

    below = under.entries if under is not None else []
    mine, theirs = _Kept(entries, own), _Kept(below)
    # The saved outputs are the dataflow's own: under a copy, the one it copies.
    ran = mine.last if under is None else theirs.last
    by_name = {name: entry for entry in [*entries, *below] for name in _names_of(entry.output_path, entry.artifact_ids)}
    made = {name: entry.made_from for name, entry in by_name.items()}
    made_there = dict(made)  # as the runs of that one tell it
    saved_by_node = {ref.node_id: ref for ref in saved}
    outputs: dict = {}
    found: dict = {}
    left_out: set = set()
    for node_id, step, key, now in steps.told(outputs, made):
        if node_id in tab:
            ref = tab[node_id]
            outputs[node_id], made[ref.filename] = {"path": ref.filename, "dataType": ref.data_type or ""}, now
            continue
        ref = saved_by_node.get(node_id)
        entry, how = mine.of(key, now)
        there = now
        if below:
            key_there, there = under.steps.keyed(node_id, outputs, made_there)
            if entry is None:
                entry, how = theirs.of(key_there, there)
        if entry is None and ref is not None and not (
            kept.changed(made.get(ref.filename), there)
            or (step.role in steps.kinds and _ran_since(ran.get(node_id), ref, by_name))
        ):
            if stale or step.role != "browser":
                outputs[node_id] = {"path": ref.filename, "dataType": ref.data_type or ""}
            continue
        if entry is None and stale and step.role in steps.kinds:
            entry = mine.last.get(node_id) or theirs.last.get(node_id) or (ref and by_name[ref.filename])
            how = LAST
        if entry is None:
            # It shows nothing: the nodes below it are told by what a run of it now would make.
            left_out.add(node_id)
            if now:
                outputs[node_id] = {"path": now}
                made[now], made_there[now] = now, there
            continue
        found[node_id] = entry, how
        outputs[node_id] = passed_on(json.loads(entry.output or "{}"))
    return found, left_out


def last_results(
    owner, user_key: str, project_id: str, spec: dict, saved: list, *, member=None, kept_on=None,
    stale: bool = False,
) -> list:
    """The outputs *project_id* opens with, as ``OutputRef``s: *saved*, each
    node that a run of its owner's or of an editor's kept a result for under
    its key, or from what makes it now, showing the newest such result
    instead. Everyone gets the same, whoever ran them, and *member*
    (``kept.reader_of``) those their own saved keys made too. The dataflow is
    planned and its results are keyed from *owner*'s store (*user_key*), as
    every run of it is. *kept_on*, when given, is the dataflow they are kept on.
    One that is a hosted guest's own copy (``projects/visitor_copies.py``) shows
    what their plays kept on it, keyed as those plays key them, and in place
    those of the dataflow it copies (:class:`_Under`), whose saved outputs,
    *saved*, it shows for the nodes it makes as that one does
    (:func:`_saved_there`).

    With *stale*, as a canvas opens, a node with none of these shows its last
    result, marked out of date, and the nodes below are told by that result:
    one made from it is not out of date itself, as on the canvas that was
    left. Without it, as an agent reads the dataflow and tries it, such a node
    shows nothing, nor does one whose result was made from what it showed, or
    from what only a browser makes."""
    from utk_curio.backend.app.execution.run_engine import PlanError
    from utk_curio.backend.app.projects.schemas import OutputRef

    kept_on = kept_on or project_id
    if not isinstance(spec, dict):
        return list(saved)
    entries, saved = kept.dataflow_outputs(kept_on, member), _saved_there(kept_on, spec, saved)
    seen: dict = {}
    try:
        under = _Under.of(kept_on, spec, browser=stale, seen=seen)
        if not entries and not (under and under.entries):
            return list(saved)
        # What only a browser makes shows on a canvas alone.
        steps = _Steps(owner, user_key, project_id, spec, browser=stale, entries=entries, seen=seen)
    except PlanError:
        return list(saved)
    found, left_out = _results(steps, entries, saved, stale=stale, under=under)
    shown = {
        node_id: OutputRef(
            node_id=node_id, filename=entry.output_path,
            data_type=json.loads(entry.output or "{}").get("dataType") or "", stale=how == LAST,
        )
        for node_id, (entry, how) in found.items()
    }
    restored = [shown.get(ref.node_id, ref) for ref in saved if ref.node_id not in left_out]
    listed = {ref.node_id for ref in saved}
    return restored + [ref for node_id, ref in shown.items() if node_id not in listed]


def _saved_there(project_id: str, spec: dict, saved: list) -> list:
    """Those of *saved* that hold for *spec*, the dataflow *project_id*: all of
    them, or, for a hosted guest's own copy, whose saved outputs are those of
    the dataflow it copies, the ones of the nodes it makes as that one does
    (``viewer.made_as_saved``), as its dashboard shows them."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.app.runs.viewer import made_as_saved

    copied = kept.copied_dataflow(project_id) if saved else None
    if copied is None:
        return saved
    key = _owner_user_dir_key(copied)
    holding = made_as_saved(key, copied.id, dataflow_docs.read(key, copied.id), spec)
    return [ref for ref in saved if ref.node_id in holding]


def opened(
    owner, user_key: str, project_id: str, spec: dict, saved: list, entries: list,
) -> tuple[_Steps, dict]:
    """The dataflow as a canvas opens it (:func:`last_results` with *stale*,
    from its kept outputs *entries*), for whoever tells a run by it
    (``execution/link_package_nodes.py``): its steps, and ``{node id: (the
    result it shows, its names, whether it is out of date)}``, the result a
    kept output or the ``OutputRef`` of a saved one. Raises
    ``run_engine.PlanError`` for a dataflow that cannot be planned."""
    steps = _Steps(owner, user_key, project_id, spec, browser=True, entries=entries)
    found, left_out = _results(steps, entries, saved, stale=True)
    shown = {ref.node_id: (ref, [ref.filename], False) for ref in saved if ref.node_id not in left_out}
    shown.update({
        node_id: (entry, _names_of(entry.output_path, entry.artifact_ids), how == LAST)
        for node_id, (entry, how) in found.items()
    })
    return steps, shown


def copy_results(
    user, project, copy_id: str, spec: dict, saved: list, *, sent=frozenset(), tab=(), sign_in=None, bring, copier=None,
) -> bool:
    """Give *copy_id*, the dataflow *user* just made as a copy of *project*'s,
    a record of its own of each result *project* shows them
    (``kept.keep_copies``), and in *user*'s account a copy of its own of what
    each holds (``kept.copy_sessions``). *spec* is the copy's dataflow and
    *saved* its saved outputs. The nodes *sent* had theirs named by whoever
    copies: one *project* keeps no such result of shows *user*'s own run's,
    over its last result there. *tab* are the outputs *user*'s page, signed in
    as *sign_in*, shows as up to date: one that no run of *project*'s kept, but
    a run of theirs made for that page alone, comes in place of what *project*
    shows of its node (:func:`_tabs_results`). ``bring(<runs' folders>)`` puts
    the files the rows of a result name in *user*'s account, and says whether
    it could: a result whose files do not come is not recorded. *copier*, when
    given, is who *user* is to *project*'s results (``kept.reader_of``): the
    hosted guest whose own copy *project* is, which *user*, the account that
    guest now has, takes over with the results it shows in place. Whether every
    other one could be copied.

    Each is recorded as a run of the copy's would have made it, from *user*'s
    store: under the key that run looks up, and with what it would be made
    from. So the copy shows what *project* does, and its runs use it. One
    that *project*'s own run would make again keeps the key it has there, and
    one out of date there keeps what made it too: the copy's run makes them
    again as well."""
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.execution.run_engine import PlanError, passed_on
    from utk_curio.backend.app.projects.services import _owner_user_dir_key, _user_dir_key
    from utk_curio.common.kept_sessions import new_session_id

    copier, account = copier or kept.reader_of(user, project), _user_dir_key(user)
    entries = kept.dataflow_outputs(project.id, copier)
    # What each node shows in the page: what the page names, else its last result on *project*.
    on_page = {entry.node_id: passed_on(json.loads(entry.output or "{}")) for entry in reversed(entries)}
    on_page.update({ref.node_id: {"path": ref.filename, "dataType": ref.data_type or ""} for ref in tab})
    seen: dict = {}
    try:
        under = _Under.of(project.id, spec, browser=True, seen=seen)
        names = {
            name for entry in [*entries, *(under.entries if under else ())]
            for name in _names_of(entry.output_path, entry.artifact_ids)
        }
        tab = {ref.node_id: ref for ref in tab if ref.filename and ref.filename not in names}
        if not names and not tab:
            return True
        original = _Steps(
            project.owner, _owner_user_dir_key(project), project.id, spec, browser=True, entries=entries, seen=seen,
        )
        copy = _Steps(user, account, copy_id, spec, browser=True, seen=seen)
    except PlanError:
        return True

    def read(step, input_ref, slot):
        # The value on one of its circles, as its run from the page read it.
        return node_exec.input_value(user, sign_in, node_exec.NodeRun(
            code="", node_type=step.node_type, node_id=step.node_id, input=input_ref, dataflow_id=project.id,
            input_slots=tuple(copy.plan.spec.input_slots(step.node_id)),
        ), slot)

    copy.pick(tab, on_page, read)
    taken, every_one = _tabs_results(user, account, copy, {
        node_id: ref for node_id, ref in tab.items() if node_id in copy.sent or node_id in copy.picks
    }, sign_in, bring)
    tab = {node_id: tab[node_id] for node_id in taken}
    copied = [record["session_id"] for _how, _folders, record in taken.values()]
    try:
        own = {ref.node_id for ref in saved if ref.node_id in sent and ref.filename not in names}
        # Read whole now: what is written while the files come expires the rows.
        shown = {
            node_id: (how, kept.folders_of(entry), {
                **kept.taken_over(entry, copier if entry.project_id == project.id else kept.account_private(user.id)),
                "node_id": node_id, "step_key": entry.step_key, "made_from": entry.made_from,
                "session_id": new_session_id(account),
            }, entry.session_id)
            for node_id, (entry, how) in _results(
                original, entries, saved, stale=True, own=own, tab=tab, under=under,
            )[0].items()
        }
        copy.picked = {**(under.steps.picked if under and under.steps else {}), **original.picked, **copy.picked}
        private = {node_id for node_id, (_how, _folders, record, _from) in shown.items() if record["private_to"]}
        for node_id in copy.on_a_key(private).intersection(tab):
            taken[node_id][2]["private_to"] = kept.OWNER_ONLY
        shown = {node_id: each for node_id, each in shown.items() if bring(each[1])}
        came = kept.copy_sessions([
            (json.loads(record["artifact_ids"]), read_under, record["session_id"])
            for _how, _folders, record, read_under in shown.values()
        ])
        copied += came
        every_one = every_one and len(came) == len(shown)
        taken.update({
            node_id: (how, folders, record) for node_id, (how, folders, record, _from) in shown.items()
            if record["session_id"] in came
        })
        saved_by_node = {ref.node_id: ref for ref in saved}
        outputs: dict = {}
        made: dict = {}
        for node_id, _step, key, now in copy.told(outputs, made):
            if node_id in taken:
                how, _folders, record = taken[node_id]
                if how == BY_KEY and key:
                    record["step_key"] = key
                if how != LAST and now:
                    record["made_from"] = now
                outputs[node_id] = passed_on(json.loads(record["output"] or "{}"))
                made.update(dict.fromkeys(
                    _names_of(record["output_path"], record["artifact_ids"]), record["made_from"],
                ))
            elif node_id in saved_by_node:
                ref = saved_by_node[node_id]
                outputs[node_id] = {"path": ref.filename, "dataType": ref.data_type or ""}
            elif now:
                # The nodes below one that shows nothing, as :func:`_results` tells them.
                outputs[node_id] = {"path": now}
                made[now] = now
        kept.keep_copies(copy_id, [record for _how, _folders, record in taken.values()])
    except Exception:
        kept.forget_sessions(copied)
        raise
    # Once more: a folder *user* held for another copy alone may have gone
    # with that one before these records named it.
    bring(set().union(*(folders for _how, folders, _record in taken.values())))
    return every_one


def _tabs_results(user, account: str, copy: _Steps, tab: dict, sign_in, bring) -> tuple[dict, bool]:
    """``({node id: (how it was found, the runs' folders its rows name, its
    record)}, whether every one they may read came)`` of *tab*, ``{node id:
    output}`` as *user*'s page shows them (:func:`copy_results`), copied from
    the store into their *account*. No record tells which folders the rows of
    such an output name, so its rows are read for them. One that *user*, signed
    in as *sign_in*, may not read does not come (``kept.readable_by``), nor does
    one whose choice of data *copy* could not tell (:meth:`_Steps.pick`), nor
    any below one that did not: its node would show it as made from what the
    copy shows above it. The walk of the copy gives each its key: one it has
    none for shows out of date, and so does one whose code names a folder or a
    file by its path, or loads a server's runs, since nothing tells what its run
    saw there."""
    from utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts import artifact_row
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.execution import named_paths
    from utk_curio.backend.app.runs.models import naive_utc_now
    from utk_curio.common.kept_sessions import new_session_id

    readable = kept.readable_by(user.id, sign_in, [ref.filename for ref in tab.values()])
    going = {
        new_session_id(account): ref for node_id, ref in tab.items()
        if ref.filename in readable and (node_id in copy.sent or node_id in copy.picked)
    }
    came = kept.copy_sessions([
        ([ref.filename], kept.read_session(user.id, ref.filename, sign_in), to) for to, ref in going.items()
    ])
    found: dict = {}
    for to, held in came.items():
        ref, now = going[to], naive_utc_now()
        try:
            rows = [artifact_row(name, to) for name in held["ids"]]
            folders = set().union(*(
                media_records.folders_in_file(text, account=read_account(account))
                for kind, _int, _float, text, _json in rows if text and kind != "str"
            ))
            brought = bring(folders)
        except Exception:  # noqa: BLE001 - the others come all the same
            log.warning("the files the rows of a result name could not be told", exc_info=True)
            brought = False
        if not brought:
            kept.forget_sessions([to])
            continue
        # The codes of the choices of a picked one name the same paths.
        code = (copy.calls.get(ref.node_id) or copy.picks[ref.node_id][0]).code
        unseen = named_paths.in_code(code) or server_runs.FUNCTION in code
        found[ref.node_id] = LAST if unseen else BY_KEY, folders, {
            "node_id": ref.node_id, "step_key": "", "made_from": None, "session_id": to,
            "output": json.dumps({"path": ref.filename, "dataType": ref.data_type or ""}),
            "output_path": ref.filename, "artifact_ids": json.dumps(held["ids"]), "size_bytes": held["bytes"],
            "media_folders": json.dumps(sorted(folders)), "private_to": None, "made_by": kept.MADE_BY_COPIER,
            "reads": None, "created_at": now, "used_at": now,
        }
    lost = set(tab).difference(found)
    for level in copy.plan.levels:
        lost.update([node_id for node_id in level if lost.intersection(copy.plan.spec.upstream_nodes(node_id))])
    kept.forget_sessions([found.pop(node_id)[2]["session_id"] for node_id in lost.intersection(found)])
    for node_id in lost:
        copy.picked.pop(node_id, None)
    return found, all(node_id in found or ref.filename not in readable for node_id, ref in tab.items())


def shown_outputs(
    owner, user_key: str, project_id: str, spec: dict, saved: list, *, member=None, kept_on=None,
    handing_on: str | None = None, fed: str | None = None,
) -> tuple[dict, dict]:
    """``({node id: the output it shows}, {node id: its role})``, the
    dataflow opened as :func:`last_results` opens it, with the same
    arguments. Each output is a reference ``{"path", "dataType"}``: a node a
    run executes shows its newest kept result or its saved output, and a
    node a run forwards, such as a chart, shows what it is given, the output
    of the node above it or an ``outputs`` bundle of several in circle order.
    Each role is the node's ``run_plan.node_role``, and ``browser`` for a
    node a run forwards whose input a browser makes too: a node only a
    browser runs (``browser``) shows none. The node *handing_on* names, when
    only a browser runs it, shows what reaches its input as a node a run
    forwards does, with the role ``forward``, unless a node above it is one
    only a browser runs. The node *fed* names, whatever runs it, shows its
    input alone, never what it made of it, as its page shows it
    (``run_engine.tabs_input``): with the role ``forward``, or none
    and the role ``browser`` when only a browser holds a part of it. A
    dataflow that cannot be planned gives the outputs :func:`last_results`
    gives, *fed*'s left out, and no role. Nothing runs and nothing is
    written."""
    from utk_curio.backend.app.execution.run_engine import PlanError, node_input, reads_no_input, tabs_input

    refs = last_results(owner, user_key, project_id, spec, saved, member=member, kept_on=kept_on)
    outputs = {ref.node_id: {"path": ref.filename, "dataType": ref.data_type or ""} for ref in refs}
    try:
        plan = _planned(user_key, project_id, spec)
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
        given = tabs_input(plan, fed, outputs)
        outputs.pop(fed, None)
        roles[fed] = "browser" if any(
            roles.get(upstream) == "browser" for upstream in plan.spec.upstream_nodes(fed)
        ) else "forward"
        if given is not None and roles[fed] == "forward":
            outputs[fed] = given
    return outputs, roles
