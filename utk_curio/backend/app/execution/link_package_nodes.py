"""A run of a node whose package only the dataflow's owner has, by someone who
has only the dataflow's link.

The owner's copy of a package never runs for them, and none of its code
reaches them. :func:`answer` answers such a run before the sandbox is asked
anything, however it was asked for: with the result the dataflow has stored of
the node when nothing it was made from changed, else with the package the node
needs (``missing_import.PACKAGE_NEEDED``), which the page puts in words
(``components/editing/MissingModuleNotice.tsx``). A check that fails counts as
a change.

Nothing changed when a run of the dataflow's made the result from the very
input this one has (:func:`_made_from_its_input`), or when this run is its node
as the dataflow opens (:class:`_AsItOpens`): each input is then what the node
above it opens with, or what a run of this tab made of that node as the
dataflow has it. The page tells of those runs (``NodeRun.ran_here``), of an
Autark loader by the document it loaded, since the page compiles that with a
bundle of its own (``NodeRun.loads``). That is text: it only chooses between a
result the person may read already and the package.
"""
from __future__ import annotations

from dataclasses import replace
from itertools import chain
from pathlib import Path

from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
from utk_curio.backend.app.execution import node_exec
from utk_curio.backend.app.execution.node_exec import NodeRun
from utk_curio.backend.app.execution.run_engine import reads_no_input
from utk_curio.backend.app.execution.run_plan import ancestors
from utk_curio.backend.app.runs import kept, reopen
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.common import server_runs

#: Curio's behaviors that draw a node, or hand its input on, in the page: a
#: node of a package that declares one runs with nothing of its package. The
#: twin of ``runsWithoutItsPackage`` in ``registry/declaredNodes.ts``.
DRAWN_IN_THE_PAGE = frozenset({"vega", "autk-grammar", "simple-vis", "data-pool"})
#: The most bytes of a dataset compared with another account's copy of it:
#: two larger files of one name and one size are the same.
MAX_COMPARED_BYTES = 64 * 1024 ** 2


def answer(user, run: NodeRun, *, language: str) -> dict | None:
    """The reply to *run*, of *user*'s, when its node is of a package only the
    owner of its dataflow has and *user* has the dataflow's link alone: the
    node's stored result, which nothing saves or marks as used, or the package
    it needs. None for any other run, which goes on."""
    needed = _needed_package(user, run)
    if needed is None:
        return None
    from utk_curio.backend.app.projects.services import _owner_user_dir_key, _saved_outputs

    why = "changed"
    try:
        project = node_exec._dataflow_row(user, run.dataflow_id)
        reader = kept.reader_of(user, project)
        entries = kept.dataflow_outputs(project.id, reader)
        spec, saved, _missing = _saved_outputs(_owner_user_dir_key(project), project.id)
        if not any(result.node_id == run.node_id for result in (*entries, *saved)):
            why = "no-result"
        elif not _holds_a_value(run.input):
            reply = _made_from_its_input(project, run, entries, reader, language=language)
            if reply is None:
                reply = _AsItOpens(user, project, run.ran_here, spec, saved, entries).reply_to(run, language)
            if reply is not None:
                return node_exec.answer_from_kept(
                    user, replace(run, save_output_dataset=False), reply, language=language,
                )
    except Exception as e:  # noqa: BLE001 - it cannot be told then whether anything changed
        print(f"[link_package_nodes] the stored result of node {run.node_id} could not be looked up: "
              f"{e.__class__.__name__}", flush=True)
    return {
        "stdout": [], "stderr": "", "input": node_exec.parse_input_ref(run.input),
        "output": {"path": "", "dataType": "str"}, "installedDataset": None, "datasetDiagnostic": None,
        "missingModule": {**needed, "why": why},
    }


def _needed_package(user, run: NodeRun) -> dict | None:
    """The ``missingModule`` of *run*'s reply, but for its ``why``, when
    :func:`answer` answers it. Once *user* is known to have the dataflow's link
    alone, a check that fails says the package is needed."""
    from utk_curio.backend.app.packages.application.missing_import import PACKAGE_NEEDED
    from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID
    from utk_curio.backend.app.packages.service import (
        OwnersPackages,
        canonical_template_id,
        is_package_node_type,
        package_a_link_lacks,
    )
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars, declares_behavior
    from utk_curio.backend.app.users.capabilities import is_hosted_guest

    package_id = canonical_template_id(run.node_type).partition("/")[0]
    if package_id == BUILTIN_PACKAGE_ID or not is_package_node_type(run.node_type):
        return None
    if not node_exec._only_by_its_link(user, run.dataflow_id):
        return None
    package = {"kind": "node", "name": package_id, "inCatalog": False}
    try:
        project = node_exec._dataflow_row(user, run.dataflow_id)
        store_key = _owner_user_dir_key(project)
        owners = OwnersPackages(store_key, project.id)
        package = package_a_link_lacks(node_exec.exec_user_key(user), run.node_type, owners)
        if package is None or declares_behavior(
            run.node_type, DRAWN_IN_THE_PAGE, (), TemplateGrammars.for_account(store_key),
        ):
            return None
    except Exception as e:  # noqa: BLE001 - a run whose package cannot be told does not go on
        print(f"[link_package_nodes] the package of node {run.node_id} could not be read: "
              f"{e.__class__.__name__}", flush=True)
    return {
        "module": "", "distribution": None, "installable": False, "reason": PACKAGE_NEEDED, "detail": None,
        "package": {"id": package_id, "kind": package["kind"], "name": package["name"]},
        "from": "guest" if is_hosted_guest(user) else "catalog" if package["inCatalog"] else "owner",
    }


def _holds_a_value(raw) -> bool:
    """Whether *raw*, a run's input, holds a value of its own, as the rows a
    Data Pool selects do, which nothing stored is told by."""
    return kept.holds_inline(raw) or (
        isinstance(raw, dict) and "data" in raw and not node_exec.input_names(node_exec.parse_input_ref(raw))
    )


def _made_from_its_input(project, run: NodeRun, entries: list, reader, *, language: str) -> dict | None:
    """The reply of the result a run of *project*'s owner or of an editor made
    of *run*'s node from the input *run* has: the one under the key the owner's
    run looks up, or, once a new version of Curio or another package moved that,
    the last of *entries* made from the same (``kept.made_from``)."""
    made = {}
    for name in node_exec.input_names(node_exec.parse_input_ref(run.input))[:node_exec.MAX_SAVED_INPUTS]:
        entry = kept.dataflow_entry(project.id, name, reader)
        made[name] = entry.made_from if entry is not None else None
    key, made_from = node_exec._step_key_of(
        project.owner, run, language=language, made=made, stores=kept.members_keys(project.id),
    )
    reply = kept.kept_reply(project.id, key, reader, node_id=run.node_id, touch=False)
    if reply is not None:
        return reply
    same = (entry for entry in entries if entry.node_id == run.node_id and entry.made_from == made_from)
    return next((kept.reply_of(entry) for entry in same), None)


class _AsItOpens:
    """*project*'s dataflow as it opens (``reopen.opened``), which a run of
    *user*'s is told by, with the runs their tab made (*ran_here*)."""

    def __init__(self, user, project, ran_here: dict, spec: dict, saved: list, entries: list):
        from utk_curio.backend.app.projects.services import _owner_user_dir_key

        self.user = user
        self.project = project
        self.ran_here = ran_here
        self.steps, self.shown = reopen.opened(
            project.owner, _owner_user_dir_key(project), project.id, spec, saved, entries,
        )
        plan = self.steps.plan
        # What reaches each node: the node that made it, or of several inputs
        # the list of them, in circle order, a node a run forwards handing on
        # what reaches it. An empty list for none, as in a cycle.
        self.feeders: dict = {}
        hands_on: dict = {}
        for node_id in chain.from_iterable(plan.levels):
            reaching = [hands_on.get(above, []) for above in plan.spec.upstream_nodes(node_id)]
            self.feeders[node_id] = reaching[0] if len(reaching) == 1 else reaching
            hands_on[node_id] = self.feeders[node_id] if plan.steps[node_id].role == "forward" else node_id
        self._held: dict = {}

    def reply_to(self, run: NodeRun, language: str) -> dict | None:
        """The reply of the result *run*'s node opens with, when *run* is that
        node as the dataflow opens and neither its result nor that of a node
        above it is out of date; else None."""
        from utk_curio.backend.app.projects.services import _produced_at

        result = self.shown.get(run.node_id, (None,))[0]
        if result is None or run.node_id not in self.feeders or any(
            self.shown[node_id][2] for node_id in ancestors(run.node_id, self.steps.plan.spec.edges)
            if node_id in self.shown
        ):
            return None
        if not (self._is_the_step(run.node_id, run, language) and self._inputs_hold(run.node_id, run)):
            return None
        if isinstance(result, KeptStepOutput):
            return kept.reply_of(result)
        # A saved output, whose run nothing is kept of.
        return {
            "stdout": [], "stderr": "",
            "output": {"path": result.filename, "dataType": result.data_type or ""},
            "artifactIds": [result.filename], "reused": {"madeAt": _produced_at(result.filename)},
        }

    def _is_the_step(self, node_id: str, run: NodeRun, language: str) -> bool:
        """Whether *run*, in *language*, was asked for as *node_id* is now: its
        type, its engine, its code with its values written in and its wired
        circles. An Autark loader's code is the one its document compiles to
        here (``node_exec.as_compiled_here``), the dataflow's own compiled
        already."""
        from utk_curio.backend.app.packages.service import canonical_template_id

        if node_id not in self.steps.sent:
            return False
        step, call = self.steps.plan.steps[node_id], self.steps.calls[node_id]
        if step.autk_data:
            own = run.loads == self.steps.sent[node_id]
            run = replace(run, code=call.code) if own else node_exec.as_compiled_here(run)
        ran, asked = node_exec.what_made(run, language=language)
        return canonical_template_id(ran.node_type) == canonical_template_id(step.node_type) and (
            (asked.engine, asked.code, tuple(asked.slots or ())) == (call.engine, call.code, tuple(call.slots or ()))
        )

    def _inputs_hold(self, node_id: str, run: NodeRun) -> bool:
        """Whether *run*, asked for as *node_id* is now, reads on each circle
        what the node above it there opens with, or the same made again."""
        if reads_no_input(self.steps.plan.steps[node_id]):
            return True
        read = kept.input_identity((run.result_of or run).input)["path"]
        return self._reached_by(self.feeders[node_id], read or [])

    def _reached_by(self, feeders, names) -> bool:
        """Whether *names*, the outputs a run reads in their places
        (``kept.input_identity``), are what *feeders*, one of
        :attr:`feeders`, hand on, each in the same place (:meth:`_holds`)."""
        if isinstance(feeders, list) and isinstance(names, list):
            return len(feeders) == len(names) and all(map(self._reached_by, feeders, names))
        return isinstance(feeders, str) and isinstance(names, str) and self._holds(feeders, names)

    def _holds(self, node_id: str, name: str) -> bool:
        """Whether the output *name* is what *node_id* opens with, or what a
        run of this tab made of it with nothing changed."""
        if (node_id, name) not in self._held:
            language, run = self.ran_here.get(name, (None, None))
            self._held[node_id, name] = name in self.shown.get(node_id, (None, ()))[1] or (
                run is not None and run.node_id == node_id and self._is_the_step(node_id, run, language)
                and self._inputs_hold(node_id, run) and self._reads_the_same(node_id)
            )
        return self._held[node_id, name]

    def _reads_the_same(self, node_id: str) -> bool:
        """Whether a run of *node_id* in *user*'s account reads what one of the
        dataflow's does: the packages its type and its code name, and the
        datasets it loads. An Autark node runs with nothing of the package its
        type names. A saved key is its account's own, and nothing tells what a
        server had of the runs it loads when it ran."""
        from utk_curio.backend.app.users.connection_keys import secret_names

        step, call = self.steps.plan.steps[node_id], self.steps.calls[node_id]
        text = call.code if step.autk_data or step.role == "browser" else f"{step.node_type} {call.code}"
        theirs = kept.packages_named(text, node_exec.exec_user_key(self.user))
        return (
            not secret_names(call.code) and server_runs.FUNCTION not in call.code
            and theirs == kept.packages_named(text, *self.steps.stores)
            and _same_datasets(call.code, self.user, self.project)
        )


def _same_datasets(code: str, user, project) -> bool:
    """Whether *code* loads the same datasets for a run of *user*'s own and for
    one of *project*'s: each one file, or two of one name and size that hold
    the same bytes. One that only one of the two can read is not the same."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.datasets.install.installer import _same_file

    ids = dataset_ids_in_code(code, limit=node_exec.MAX_EXEC_DATASET_IDS)
    found, formats = {}, {}
    with left_out_files.failures():
        theirs = node_exec.resolve_dataset_ids(ids, None, user, found)
        members = node_exec.resolve_members_datasets(ids, project.id, project.owner, formats)
    if theirs.keys() != members.keys() or not all(each in found and each in formats for each in ids):
        return False
    for each, path in theirs.items():
        one, other = Path(path), Path(members[each])
        size = one.stat().st_size
        if (one.name, size) != (other.name, other.stat().st_size):
            return False
        if size <= MAX_COMPARED_BYTES and not _same_file(one, other):
            return False
    return True
