"""Running one node in the sandbox, the way Play does.

The body of the ``/processPythonCode`` and ``/processJavaScriptCode`` routes,
moved here so that a caller with no request (a run on a thread of its own)
runs a node exactly as the browser's Play does: the same dataset paths,
collections, connection keys and models, the same auto-install of the output,
the same runtime journal record and monitor counters. Every function takes the
account and the session token explicitly instead of reading them from the
request.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from dataclasses import dataclass, field, replace

from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.datasets.domain.code_refs import (
    MAX_DATASET_IDS as MAX_EXEC_DATASET_IDS,
    dataset_ids_in_code,
)
from utk_curio.backend.app.discovery.application.exec_collections import (
    read_account,
    resolve_exec_collections,
    visitor_field,
)
from utk_curio.backend.app.execution import named_paths, run_servers, run_tiles
from utk_curio.backend.app.execution.run_stop import RunStop
from utk_curio.backend.app.execution.run_tiles import Brought, Looked
from utk_curio.backend.app.execution.sandbox_client import sandbox_request
from utk_curio.backend.app.monitor import counters as _monitor_counters
from utk_curio.backend.app.monitor import errors as _monitor_errors
from utk_curio.backend.app.monitor import usage as _monitor_usage
from utk_curio.backend.config import CURIO_DEFAULT_SAVE_NODE_OUTPUT
from utk_curio.common import server_runs
from utk_curio.sandbox import run_place
from utk_curio.sandbox.util.stored_inputs import LISTS_INPUTS, OF_A_POOL

# The sandbox round trip for one node run, in seconds. It was 120 historically;
# bumped so legitimate long-running nodes (large CSV loads, heavy spatial ops,
# GPU compute) don't hit the request library's deadline before the sandbox has
# had a chance to respond.
SANDBOX_EXEC_TIMEOUT = 600

# The route each language's runs were served by, kept as the log label.
_LABELS = {"python": "/processPythonCode", "javascript": "/processJavaScriptCode"}


@dataclass(frozen=True)
class NodeRun:
    """One node execution, as the browser's Play sends it."""

    code: str
    node_type: str
    node_id: str | None = None
    input: dict | None = None
    dataflow_id: str | None = None
    node_name: str | None = None
    save_output_dataset: bool = bool(CURIO_DEFAULT_SAVE_NODE_OUTPUT)
    # The wired circles, in circle order: the value on circle k is the code's
    # input_k (sandbox/util/input_names.py).
    input_slots: tuple[int, ...] | None = None
    # The dataflow whose kept outputs the run reads as its dataflow's, when
    # they are not *dataflow_id*'s: a hosted guest's own copy of it, which a
    # dashboard viewer's step on that guest's dashboard runs (runs/viewer.py).
    kept_on: str | None = None
    # A dashboard viewer's step's own media folder (media_dirs.kept_media_name),
    # in the account's media folder, or in the own folder there of the hosted
    # guest it serves (runs/viewer.py). Any other run is given a folder of its
    # own by _execute.
    kept_media: str | None = None
    # What the browser says in every request of its runs but one told to run its
    # node again (``reuseKept``; Shift+click): a node whose key holds an output
    # the dataflow's runs kept of it answers with it and runs nothing, as a
    # dashboard viewer's step does, for the owner and her editors
    # (:func:`_reused`) and for whoever only has the dataflow's link
    # (:func:`_shown_by_link`).
    reuse_kept: bool = False
    # Step 5.11: what the runs that made the outputs this run reads had read,
    # by output name, as a run on the server knows them of its own steps,
    # which no journal may hold (:func:`_what_it_read`).
    input_reads: dict | None = None
    # A dashboard viewer's step, or the read of a value one of its inputs
    # holds (runs/viewer.py): the steps of a dataflow's own dashboard run as
    # the account that owns it, Curio's for an example, whoever views it, and
    # those of a dataflow the shared guest's account owns as that account
    # itself (_visitors_terms).
    viewers_step: bool = False
    # The most seconds the sandbox may take to answer the run: an agent's try
    # of other values gives each node the validation's limit
    # (``runner.exec_timeout_s``, agents/application/dataflow_tries.py); any
    # other run, :data:`SANDBOX_EXEC_TIMEOUT`.
    timeout_s: int | None = None
    # The stop of an agent's try, which this run is a step of: set, the run
    # is not sent, and the sandbox ends one it has (``run_stop.py``). None for
    # any other run.
    stop: RunStop | None = field(default=None, repr=False, compare=False)
    # The flag that cancels the run on the server that this is a step of
    # (runs/service.py). A step whose code runs goes on to its end; one that
    # still gets the files of a server's runs ends between two of them, and its
    # code never starts. None for any other run.
    cancelled: threading.Event | None = field(default=None, repr=False, compare=False)
    # Who started the run, whose turn and whose day it takes at a service every
    # account shares (``run_starter.py``): set by the place that makes the run,
    # never read from a request's body. None when nobody is known.
    started_by: Asker | None = field(default=None, repr=False, compare=False)
    # What came of the map tiles the run's code asks for, when who makes the run
    # brought them ahead of its turn (:func:`with_its_tiles`, runs/viewer.py).
    # None for any other run, which brings its own.
    map_tiles: Brought | None = field(default=None, repr=False, compare=False)
    # The same of the runs its code loads from a server (:func:`with_its_runs`).
    its_runs: run_servers.Brought | None = field(default=None, repr=False, compare=False)
    # Whether a server may take the runs it does not have yet for this run
    # (:func:`sends_runs`): only for one a person starts, a node's own or a run on
    # the server. Set by the place that makes the run, never read from a
    # request's body, and off for whatever an agent or a dashboard's viewer runs.
    may_send: bool = field(default=False, repr=False, compare=False)
    # Whether the page that asked for the run keeps that right for it (``send``
    # in its request, :func:`keeps_sending`). One that the page starts by itself
    # after an agent's change says it does not. It never gives the right.
    send: bool = field(default=True, repr=False, compare=False)
    # The step a browser ran, an Autark node's on its GPU, when this run stores
    # what it made (``resultOf``). The run reads no input of its own: whose the
    # result is comes from that step's input, and what made it from that step
    # (:func:`_step_key_of`). None for any other run.
    result_of: "NodeRun | None" = None
    # The output that holds that result already, when the browser made the same
    # rows again (``resultOf.storedAs``) and so sends none: the run only says
    # what makes them now, and runs nothing. It is answered with that output, or
    # with none when the browser must send the rows (:func:`_execute`).
    stored_as: str | None = None
    # The runs the page says its tab made above the node, by the output each
    # gave (:func:`parse_ran_here`), for a node of a package only the
    # dataflow's owner has (``link_package_nodes.py``).
    ran_here: dict = field(default_factory=dict, repr=False, compare=False)
    # The document an Autark node that only loads data ran, when the page of
    # someone who only has the dataflow's link, or of a hosted guest, compiled
    # it to ``code``: that text is never the server's compiler's, by which the
    # dataflow's results are told (:func:`as_compiled_here`). None for any
    # other run.
    loads: str | None = field(default=None, repr=False)

    @classmethod
    def from_request_json(cls, body: dict, *, started_by: Asker | None = None) -> "NodeRun":
        save_output_dataset = body.get('saveOutputDataset', CURIO_DEFAULT_SAVE_NODE_OUTPUT)
        if isinstance(save_output_dataset, str):
            save_output_dataset = save_output_dataset.strip().lower() not in ('0', 'false', 'no', 'off')
        loads = body.get('loads')
        run = cls(
            code=body['code'],
            node_type=body['nodeType'],
            node_id=body.get('nodeId') or None,
            input=body.get('input'),
            dataflow_id=body.get('dataflowId') or None,
            node_name=body.get('nodeName') or None,
            save_output_dataset=bool(save_output_dataset),
            input_slots=parse_input_slots(body.get('inputSlots')),
            reuse_kept=body.get('reuseKept') is True,
            started_by=started_by,
            ran_here=parse_ran_here(body.get('ranHere')),
            loads=loads if isinstance(loads, str) else None,
            send=keeps_sending(body),
        )
        step = body.get('resultOf')
        if not isinstance(step, dict) or not isinstance(step.get('code'), str):
            return run
        stored_as = step.get('storedAs')
        return replace(run, stored_as=stored_as if isinstance(stored_as, str) else None, result_of=replace(
            run, code=step['code'], node_type=step.get('nodeType') or run.node_type,
            input=step.get('input'), input_slots=parse_input_slots(step.get('inputSlots')),
        ))


def keeps_sending(body: dict) -> bool:
    """Whether the request *body* of a run leaves it the right to have a server
    take new runs: with no ``send``, or with true. Anything else takes the right
    away, and nothing that a request says gives it (:func:`sends_runs`)."""
    return body.get("send", True) is True


def parse_input_slots(raw) -> tuple[int, ...] | None:
    """A request's ``inputSlots``: the wired circles, or None when absent or malformed."""
    if not isinstance(raw, (list, tuple)) or not raw:
        return None
    try:
        slots = tuple(int(s) for s in raw)
    except (TypeError, ValueError):
        return None
    return slots if all(0 <= s <= 255 for s in slots) else None


#: The most runs of a request's ``ranHere`` that are read, the most a page
#: sends (``MAX_RAN_HERE`` in ``utils/nodeRunRequest.ts``).
MAX_RAN_HERE = 200
#: What such a run was asked for with, as its own request said it.
_ASKED_WITH = ('code', 'nodeType', 'nodeId', 'input', 'inputSlots', 'resultOf', 'loads')


def parse_ran_here(raw) -> dict:
    """A request's ``ranHere`` as ``{output name: (language, run)}``: the first
    :data:`MAX_RAN_HERE` of it, without what does not read as a run."""
    ran: dict = {}
    for told in raw[:MAX_RAN_HERE] if isinstance(raw, list) else []:
        if not isinstance(told, dict) or not all(
            isinstance(told.get(key), str) for key in ('output', 'language', 'code', 'nodeType')
        ):
            continue
        if told['language'] in _LABELS:
            asked = {key: told[key] for key in _ASKED_WITH if key in told}
            ran[told['output']] = told['language'], NodeRun.from_request_json(asked)
    return ran


def _named_output(req_input: dict) -> str | None:
    """The stored output *req_input* names it was read from: its
    ``filename``, else its ``path``, the first that is not blank, as
    ``executionInputRef`` (``utils/flowOutputRef.ts``) tells one; None when
    it names none."""
    for key in ('filename', 'path'):
        name = req_input.get(key)
        if isinstance(name, str) and name.strip():
            return name
    return None


def _one_of_a_pool(raw) -> dict | None:
    """The one input of *raw*, what a Data Pool gathered of one for a node that
    goes by its tabs (``stored_inputs.OF_A_POOL``); None for anything else."""
    if not isinstance(raw, dict) or raw.get('dataType') not in OF_A_POOL or not isinstance(raw.get('data'), list):
        return None
    return raw['data'][0] if len(raw['data']) == 1 and isinstance(raw['data'][0], dict) else None


def _element_ref(element):
    """An element of an ``outputs`` bundle as a run reads it: one that names
    its stored output only by a ``filename``, as a Data Pool of one layer
    read from one artifact hands it on to one circle of several, is read by
    that name, as a run on the server hands it on (``{path}``); one that is a
    bundle itself, the inputs a Data Pool or a view of several gathered on
    one circle, holds each of them read by the same rule; any other element
    is read as it is."""
    if not isinstance(element, dict):
        return element
    path = element.get('path')
    if isinstance(path, str) and path.strip():
        return element
    name = element.get('filename')
    if isinstance(name, str) and name.strip():
        return {'path': name, **({'dataType': element['dataType']} if 'dataType' in element else {})}
    if element.get('dataType') in LISTS_INPUTS and isinstance(element.get('data'), list):
        return {'dataType': element['dataType'], 'data': [_element_ref(each) for each in element['data']]}
    return element


def parse_input_ref(req_input: dict | None) -> dict:
    """Normalize the input reference field from execution requests.

    An input that names its stored output is read by that name, whatever it
    also holds inline, as a play posts it (``executionInputRef``): a Data
    Pool's several layers read from one artifact name it, and a run on the
    server that reuses the pool's output hands them on inline beside it. A
    ``filename`` names it before a ``path``, unless it is blank. An
    ``outputs`` bundle that names none is its ``data``, read element by
    element, which must be a list (:func:`outputs_data_problem`), each element
    by the same rule (:func:`_element_ref`); one that gathers inputs no run
    reads (``stored_inputs.gathered_problem``) is read as none. What a Data
    Pool gathered for a node that goes by its tabs (``stored_inputs.OF_A_POOL``)
    is the one input of such a bundle, and one that names its one stored output
    is read by that name, as that type. A reference
    that names no type (an output a dataflow saved before outputs carried
    theirs restores as its path alone) is read by its path, as any is."""
    from utk_curio.sandbox.util.stored_inputs import gathered_problem

    result = {'path': '', 'dataType': ''}
    if not req_input:
        return result
    data_type = req_input.get('dataType') or ''
    name = _named_output(req_input) or _named_output(_one_of_a_pool(req_input) or {})
    if name is not None:
        result['path'] = name
        result['dataType'] = data_type if data_type != 'outputs' else 'file'
    elif data_type in LISTS_INPUTS and 'data' in req_input:
        data = req_input['data']
        if data_type in OF_A_POOL and isinstance(data, list):
            data = [req_input]
        if isinstance(data, list):
            data = '' if gathered_problem(data) else [_element_ref(element) for element in data]
        result['path'] = data
        result['dataType'] = 'outputs'
    elif 'filename' in req_input:
        result['path'] = req_input['filename']
        result['dataType'] = data_type if data_type != 'outputs' else 'file'
    elif 'path' in req_input:
        result['path'] = req_input['path']
        result['dataType'] = data_type if data_type != 'outputs' else 'file'
    return result


#: The most of a run's inputs that are found for it (the sandbox's
#: ``parsers.MAX_SAVED_PATHS``).
MAX_SAVED_INPUTS = 1000


def _elements(input_ref: dict) -> list:
    """The inputs of a run's ``outputs`` input ref, as the sandbox reads the
    list it is sent (``stored_inputs.request_list``): those gathered on one
    circle are a ``Gathered`` list of their own. No inputs for any other
    ref, nor for a list no run reads, whose run the sandbox fails."""
    from utk_curio.sandbox.util.stored_inputs import gathered_problem, request_list

    path = (input_ref or {}).get('path')
    return request_list(path) if isinstance(path, (list, tuple)) and not gathered_problem(path) else []


def _name_of(element) -> str | None:
    """The output *element*, one of :func:`_elements`, is read by, or None."""
    name = element.get('path') if isinstance(element, dict) else element
    return name if isinstance(name, str) and name else None


def input_names(input_ref: dict) -> list[str]:
    """The output names a run's input ref reads: its one name, or, for a node
    with several inputs (``outputs``), each element's, once, with those of
    the inputs gathered on one circle."""
    from utk_curio.sandbox.util.stored_inputs import leaves

    path = (input_ref or {}).get('path')
    if isinstance(path, str):
        return [path] if path else []
    return list(dict.fromkeys(filter(None, map(_name_of, leaves(_elements(input_ref))))))


def element_names(input_ref: dict) -> list:
    """The output name each element of a run's ``outputs`` input ref reads,
    in its place: a name two elements read is there twice, inputs gathered on
    one circle are the list of theirs, which says first when the node reads a
    Data Pool's tabs of them, and an element that names none adds none."""
    from utk_curio.sandbox.util.stored_inputs import Gathered, PoolInputs

    def names(elements) -> list:
        read = [names(element) if isinstance(element, Gathered) else _name_of(element) for element in elements]
        by_tabs = [elements.container] if isinstance(elements, PoolInputs) else []
        return by_tabs + [name for name in read if name is not None]

    return names(_elements(input_ref))


def inline_raster_names(input_ref: dict) -> list[str]:
    """The outputs the elements a run's ``outputs`` input holds inline read a
    raster from: the ``artifact`` each Python node's raster among them names
    (``stored_inputs.python_rasters``), as a Data Pool hands one on. The
    raster is read from that output (``staging.stage_outputs_list``), so the
    run reads it as one of its inputs."""
    from utk_curio.sandbox.util.stored_inputs import is_ref, leaves, python_rasters

    names = []
    for elem in leaves(_elements(input_ref)):
        for envelope in [] if is_ref(elem) else python_rasters(elem):
            name = envelope.get('artifact')
            if isinstance(name, str) and name and name not in names:
                names.append(name)
    return names


#: What the sandbox calls an output a persisted ``outputs`` wrapper can be
#: stored as (``codec.detect_kind``); empty when nothing says.
WRAPPER_KINDS = frozenset({"dict", "list", "outputs", ""})


def _kept_as_a_wrapper(dataflow_id: str | None, name: str, member: str | None = None) -> bool:
    """Whether the runs of *dataflow_id* kept *name*, for *member*
    (:func:`_reader_on`) to read, as an output the sandbox called a kind a
    wrapper is stored as. *dataflow_id* is the one the caller's runs keep on
    (:func:`_hosted_guests_play`), with the results it shows of another
    (``kept.shown_entry``); None keeps nothing."""
    from utk_curio.backend.app.runs import kept

    if not dataflow_id:
        return False
    entry = kept.shown_entry(dataflow_id, name, member)
    if entry is None:
        return False
    try:
        kind = (json.loads(entry.output or "{}") or {}).get("dataType")
    except (TypeError, ValueError):
        return True
    return str(kind or "") in WRAPPER_KINDS


def wrapped_input_names(
    user, run: "NodeRun", input_ref: dict, saved_inputs: dict, *, kept_on: str | None,
) -> list[str] | None:
    """The outputs a run's one input names when that input is a persisted
    ``outputs`` wrapper, which the sandbox reads for the run as well
    (``worker._expand_outputs_wrapper``): from its row, under the session that
    kept it when a run of the dataflow did, or from its saved file once the row
    is gone, as the run reads it (*saved_inputs*, :func:`_found_inputs`). []
    for any other input; None when the sandbox cannot say. Asked of the sandbox
    only for an input that can be one: one the request calls a wrapper's kind,
    a saved output, whose kind a save names, or one the dataflow's runs kept as
    such a kind on *kept_on*, the dataflow the caller's runs keep on
    (:func:`_hosted_guests_play`)."""
    path = (input_ref or {}).get('path')
    if user is None or not run.dataflow_id or not isinstance(path, str) or not path:
        return []
    one = _one_of_a_pool(run.input) or run.input
    declared = str((one or {}).get('dataType') or '') if isinstance(one, dict) else ''
    found = saved_inputs.get(path) or {}
    try:
        if (declared not in WRAPPER_KINDS and not found.get("path")
                and not _kept_as_a_wrapper(kept_on, path, _reader_on(user, run.dataflow_id))):
            return []
    except Exception:  # noqa: BLE001 - asked of the sandbox instead
        pass
    from utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts import wrapped_names

    return wrapped_names(path, found.get("session"), found.get("path"))


#: What a run in a kept session that is not the owner's, a dashboard viewer's
#: step, answers when a wrapper among its inputs names an output that is not
#: its dataflow's (:func:`_foreign_wrapped`).
FOREIGN_WRAPPER_MESSAGE = (
    "This step's input names an output that is not its dataflow's, so it does not run."
)

#: What a run answers when its code reads an input that arrived as rows handed
#: on as they are, which no run reads: only a stored output reaches node code.
INLINE_ROWS_MESSAGE = (
    "This node's code reads `{name}`, but the node feeding it handed on its rows "
    "without storing them, so this node cannot read them. That node must store its "
    "output first, with window.curio.storeOutput, and hand on the reference it answers."
)


def inline_rows_problem(run: "NodeRun", *, language: str) -> str | None:
    """:data:`INLINE_ROWS_MESSAGE` when *run*'s code reads an input that is
    rows handed on as they are: ``data`` with no ``filename`` or ``path``
    naming a stored output, and not a bundle of several inputs, whose
    elements the sandbox reads either way. None otherwise."""
    from utk_curio.sandbox.util.input_names import input_name, input_names_read, input_names_read_js

    raw = run.input
    if not isinstance(raw, dict) or 'data' not in raw or raw.get('dataType') in LISTS_INPUTS:
        return None
    if _named_output(raw) is not None:
        return None
    read = (input_names_read if language == 'python' else input_names_read_js)(run.code or '')
    return INLINE_ROWS_MESSAGE.format(name=input_name(read[0])) if read else None


#: What a run answers when its input says it holds several inputs but its
#: ``data`` is no list of them (:func:`outputs_data_problem`).
OUTPUTS_DATA_MESSAGE = (
    "This node's input says it holds several inputs, but its data is not a list of them, "
    "so this node does not run."
)


def outputs_data_problem(raw) -> str | None:
    """:data:`OUTPUTS_DATA_MESSAGE` when *raw*, a run's input, is an
    ``outputs`` bundle that names no stored output and whose ``data`` is no
    list, which no run reads as several inputs; the words that say why when
    what it gathers on one circle cannot be read
    (``stored_inputs.gathered_problem``); None otherwise."""
    from utk_curio.sandbox.util.stored_inputs import InputNotLoaded, gathered_problem

    if not isinstance(raw, dict) or raw.get('dataType') not in LISTS_INPUTS or 'data' not in raw:
        return None
    if _named_output(raw) is not None:
        return None
    if not isinstance(raw['data'], list):
        return OUTPUTS_DATA_MESSAGE
    problem = gathered_problem(raw['data'])
    return None if problem is None else str(InputNotLoaded(problem))


def _foreign_wrapped(dataflow_id: str | None, wrapped: list[str] | None, saved_inputs: dict) -> bool:
    """Whether a run in a kept session of its own, a dashboard viewer's step
    (``runs/viewer.py``), would read an output that is not its dataflow's
    through a wrapper among its inputs: one *wrapped* names that is neither
    a saved output of the dataflow nor held by any output kept on
    *dataflow_id* (``kept.project_entry``), the dataflow the step keeps on: a
    hosted guest's own copy on that guest's dashboard (``NodeRun.kept_on``).
    Such a session reads what any other like it made, another dashboard's
    step, and has no other session to run in. A wrapper the sandbox could not
    describe (*wrapped* None) is not held against the step: the dataflow's
    owner wrote the code, and cannot make the sandbox leave a question
    unanswered."""
    if not wrapped:
        return False
    from utk_curio.backend.app.runs import kept

    try:
        return any(
            name not in saved_inputs and kept.project_entry(dataflow_id, name) is None
            for name in wrapped
        )
    except Exception:  # noqa: BLE001 - an unanswered lookup refuses
        return True


def resolve_saved_inputs(names: list[str], dataflow_id: str | None) -> dict:
    """``{name: {"path", "dataType"}}`` for each of *names*, the outputs a
    run reads, that is a saved output of its dataflow: the file its owner's
    store holds (``projects/services.saved_output_of``). The sandbox reads it
    in place when it finds no row of that name for the run, as once the result
    it was saved from is gone.

    Fail-open like dataset paths: a name that does not resolve reads as the
    store answers it. Nothing else holds a saved output, so a resolution that
    fails, or inputs past ``MAX_SAVED_INPUTS``, are said in the log, where the
    node's "No artifact with id" can be traced to them.
    """
    if not dataflow_id or not names:
        return {}
    try:
        from utk_curio.backend.app.projects.services import saved_output_of

        if len(names) > MAX_SAVED_INPUTS:
            print(
                f"[node_exec] a run names {len(names)} inputs; only the first "
                f"{MAX_SAVED_INPUTS} are found for it",
                flush=True,
            )
        resolved = {}
        for name in names[:MAX_SAVED_INPUTS]:
            saved = saved_output_of(dataflow_id, name)
            if saved is not None:
                resolved[name] = {"path": str(saved.path), "dataType": saved.data_type or ""}
        return resolved
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[node_exec] saved input resolution failed: {e.__class__.__name__}", flush=True)
        return {}


def _dataflow_row(user, dataflow_id: str):
    """The row of the dataflow *dataflow_id*, or, for a hosted guest, what
    their runs on it keep what they make on, as an owner's do, read as a row:
    their own copy of a dataflow every guest opens, once they have one
    (``visitor_copies.own_copy``), which their agents name by its own id, or
    their own new dataflow. Neither has a row of its own
    (``visitor_copies.own_copy_source``)."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, dataflow_id)
    if project is None:
        own = visitor_copies.own_copy_source(user, dataflow_id) is not None
        return visitor_copies.as_row(dataflow_id) if own else None
    return visitor_copies.own_copy(user, project) or project


def _copied_from(user, dataflow_id: str | None) -> str | None:
    """The dataflow whose saved outputs a run of *user* on *dataflow_id* reads,
    and whose members made the files its results name: itself, or, for a
    hosted guest's own copy, which their agents name by its own id, the one it
    copies (``visitor_copies.own_copy_source``)."""
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.own_copy_source(user, dataflow_id) or dataflow_id


def _reader_on(user, dataflow_id: str | None, *, keeps: bool = False) -> str | None:
    """Who a run of *user* on the dataflow *dataflow_id* is to its kept
    outputs (``kept.reader_of``): it reads what whoever opens the dataflow
    does, and what is theirs alone. None for no one signed in, for a dataflow
    that is not there and, with *keeps*, for anyone but its owner and the
    editors she invited, whose run stays in their own session."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import kept

    project = _dataflow_row(user, dataflow_id) if user is not None and dataflow_id else None
    if project is None or (keeps and access.agents_role(user, project) not in access.EDIT_ROLES):
        return None
    return kept.reader_of(user, project)


def _only_by_its_link(user, dataflow_id: str | None) -> bool:
    """Whether *user* reads the dataflow *dataflow_id* by its link alone,
    being neither its owner nor an editor she invited (:func:`_reader_on`).
    False where that cannot be asked."""
    try:
        return _reader_on(user, dataflow_id) is not None and _reader_on(user, dataflow_id, keeps=True) is None
    except Exception as e:  # noqa: BLE001 - a run never fails on this lookup
        print(f"[node_exec] who runs on dataflow {dataflow_id} could not be told: {e.__class__.__name__}", flush=True)
        return False


def resolve_kept_inputs(user, names: list[str], dataflow_id: str | None, *, kept_on: str | None) -> dict:
    """``{name: {"session"}}`` for each of *names*, the outputs a run reads,
    that its dataflow's runs kept for the caller to read
    (``kept.dataflow_entry``), whoever ran them and whoever the caller is: the
    kept session that made it, which is where it is, and which no other
    session reads. They are kept on *kept_on*: the dataflow, or a hosted
    guest's own copy of it (:func:`_hosted_guests_play`), which reads the
    dataflow's too, where they are (``kept.shown_entry``). Fail-open, as saved
    inputs are."""
    from utk_curio.backend.app.runs import kept

    try:
        member = _reader_on(user, dataflow_id)
        if member is None or not kept_on:
            return {}
        entries = {name: kept.shown_entry(kept_on, name, member) for name in names[:MAX_SAVED_INPUTS]}
        return {name: {"session": entry.session_id} for name, entry in entries.items() if entry is not None}
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[node_exec] kept input resolution failed: {e.__class__.__name__}", flush=True)
        return {}


def _found_inputs(user, names: list[str], dataflow_id: str | None, *, kept_on: str | None) -> dict:
    """``{name: {"session", "path", "dataType"}}``: where the sandbox finds
    each of *names*, the outputs a run on *dataflow_id* reads: under the
    session that kept it (:func:`resolve_kept_inputs`), and in the file a save
    keeps it in (:func:`resolve_saved_inputs`), when there is one or the other.
    It reads the first that answers."""
    saved = resolve_saved_inputs(names, _copied_from(user, dataflow_id))
    for name, kept_input in resolve_kept_inputs(user, names, dataflow_id, kept_on=kept_on).items():
        saved[name] = {**saved.get(name, {}), **kept_input}
    return saved


def resolve_dataset_paths(code: str, dataflow_id: str | None, user, formats: dict | None = None) -> dict:
    """Resolve the dataset ids referenced by *code* to absolute file paths.

    Best-effort and fail-open: an empty mapping never blocks execution - the
    sandbox's injected ``curio_load_data`` / ``curio_data_path`` raise a clear
    per-id error for anything missing. Only ids appearing as literal calls are
    found; a dynamically built id simply won't be in the mapping. *formats*, when
    given, is filled with how ``curio_load_data`` reads each resolved id.
    """
    return resolve_dataset_ids(dataset_ids_in_code(code, limit=MAX_EXEC_DATASET_IDS), dataflow_id, user, formats)


def resolve_dataset_ids(ids: list, dataflow_id: str | None, user, formats: dict | None = None) -> dict:
    """:func:`resolve_dataset_paths` for the dataset *ids* a code names,
    already found: one pass for every id, fail-open alike."""
    if not ids:
        return {}
    try:
        from utk_curio.backend.app.datasets.service import DatasetCatalogService

        service = DatasetCatalogService(user)
        if formats is None:
            return service.resolve_execution_paths(ids, dataflow_id=dataflow_id)
        return service.resolve_execution_paths(ids, dataflow_id=dataflow_id, formats=formats)
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[processPythonCode] dataset path resolution failed: {e}", flush=True)
        return {}


def resolve_members_datasets(ids: list, dataflow_id: str | None, user, formats: dict) -> dict:
    """:func:`resolve_dataset_ids`, to tell a result by the datasets its run
    read (``kept.datasets_read``), never to hand them to a run: an id *user*
    cannot load, such as a dataset of the owner's that the dataflow does not
    list, resolves as the owner loads it, or else as the first editor who can,
    since the run that made the result was one of theirs."""
    from utk_curio.backend.app.projects import repositories as projects
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    def left() -> list:
        return [dataset_id for dataset_id in ids if dataset_id not in paths and dataset_id not in formats]

    paths = resolve_dataset_ids(ids, dataflow_id, user, formats)
    project = db.session.get(Project, dataflow_id) if dataflow_id and left() else None
    if project is not None:
        for member in (project.owner, *(editor.user for editor in projects.editors_of(project.id))):
            if left() and member.id != getattr(user, "id", None):
                paths.update(resolve_dataset_ids(left(), dataflow_id, member, formats))
    return paths


def resolve_models_for(code: str, user_key: str | None, *, owners=None) -> dict:
    """``{model id: folder}`` for the models *code* runs as
    ``curio_load_model("<id>")`` that the store of *user_key* holds: models
    behave like nodes, so a model package never added gives none
    (``packages.service.resolve_model_dirs``). With *owners*
    (:func:`owners_packages_for`), a model the dataflow uses comes from its
    owner's store. Fail-open like dataset paths: the sandbox's
    ``curio_load_model`` names a model that is not there."""
    from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code

    ids = model_ids_in_code(code)
    if not ids:
        return {}
    try:
        from utk_curio.backend.app.packages.service import resolve_model_dirs

        if owners is None:
            return resolve_model_dirs(user_key, ids)
        return resolve_model_dirs(user_key, ids, owners=owners)
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[processPythonCode] model resolution failed: {e}", flush=True)
        return {}


def resolve_models(code: str, user, dataflow_id: str | None = None) -> dict:
    """:func:`resolve_models_for` the account *user* runs as, on the dataflow
    *dataflow_id*: one whose owner invited *user* to edit it gives the models
    it uses from her store (:func:`owners_packages_for`)."""
    owners = owners_packages_for(user, dataflow_id) if "curio_load_model" in code else None
    return resolve_models_for(code, exec_user_key(user), owners=owners)


def resolve_fetched_weights_for(code: str, user_key: str | None, *, owners=None) -> dict:
    """``{model id: folder}`` for the models of :func:`resolve_models_for`
    whose weights a ``fetch`` names, kept under ``--model-weights-dir``: the
    folder whose entry holds them, which the sandbox reads in place and never
    stages (``packages.service.resolve_model_weights``). Asked after
    :func:`resolve_models_for`, which downloads them on their first use.
    Fail-open like the models: without it, ``curio_load_model`` says the
    weights are not here."""
    from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code

    ids = model_ids_in_code(code)
    if not ids:
        return {}
    try:
        from utk_curio.backend.app.packages.service import resolve_model_weights

        if owners is None:
            return resolve_model_weights(user_key, ids)
        return resolve_model_weights(user_key, ids, owners=owners)
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[processPythonCode] model weights resolution failed: {e}", flush=True)
        return {}


def resolve_fetched_weights(code: str, user, dataflow_id: str | None = None) -> dict:
    """:func:`resolve_fetched_weights_for` the account *user* runs as, on the
    dataflow *dataflow_id*, as :func:`resolve_models` resolves its models."""
    owners = owners_packages_for(user, dataflow_id) if "curio_load_model" in code else None
    return resolve_fetched_weights_for(code, exec_user_key(user), owners=owners)


def resolve_package_modules(
    node_type: str, user_key: str | None, dataflow_id: str | None = None, *, owners=None,
) -> dict | list | None:
    """The modules the node's package ships beside its templates, and those of
    the packages it depends on, which the sandbox makes importable for this
    run (#468): ``{"root", "names"}``, a list of them, or None for a node
    whose package ships none and depends on none. With *owners*
    (:func:`owners_packages_for`), a node of a package the dataflow uses gets
    those of its owner's copy. Fail-open like dataset paths."""
    from utk_curio.backend.app.packages.service import modules_for_node

    if owners is None:
        return modules_for_node(user_key, node_type, dataflow_id)
    return modules_for_node(user_key, node_type, dataflow_id, owners=owners)


def resolve_document_rules(
    node_type: str, user_key: str | None, dataflow_id: str | None = None, *, owners=None,
) -> dict | None:
    """The rules by which the sandbox checks the document a node holds, when
    a function of its package takes it: from the copy of the package
    :func:`resolve_package_modules` hands the run its modules from. None for
    any other node."""
    from utk_curio.backend.app.packages.service import document_rules_for_node

    return document_rules_for_node(user_key, node_type, dataflow_id, owners=owners)


def owners_packages_for(user, dataflow_id: str | None):
    """What a run of *user* on the dataflow *dataflow_id* reads from its
    owner's store when she invited *user* to edit it: the packages and models
    the dataflow uses (``packages.service.OwnersPackages``). Who edits it is
    ``access.agents_role``, and her store is ``_owner_user_dir_key``, as the
    datasets such a run loads are read (``InstalledDatasetRepository``). None
    for her own run, for anyone she did not invite, and for a run that names
    no dataflow, whose packages and models are all the runner's own. Asks the
    database, so it is called in a request or an app context. Fail-open."""
    if user is None or not dataflow_id:
        return None
    try:
        from utk_curio.backend.app.packages.service import OwnersPackages
        from utk_curio.backend.app.projects import access
        from utk_curio.backend.app.projects.models import Project
        from utk_curio.backend.app.projects.services import _owner_user_dir_key, _user_dir_key
        from utk_curio.backend.extensions import db

        project = db.session.get(Project, dataflow_id)
        if project is None or access.agents_role(user, project) not in access.EDIT_ROLES:
            return None
        store_key = _owner_user_dir_key(project)
        if store_key == _user_dir_key(user):
            return None
        return OwnersPackages(store_key, project.id)
    except Exception as e:  # noqa: BLE001 - the run's own packages still answer
        print(f"[node_exec] the dataflow owner's packages could not be read: {e.__class__.__name__}", flush=True)
        return None


def library_keys_of(owners, others=()) -> dict:
    """``{"library_keys": [<storage keys>]}``: the accounts, beside its
    runner's, whose node libraries and files a run reads: the dataflow
    owner's, for a run of an editor she invited (*owners*,
    :func:`owners_packages_for`), and *others*, the members whose files its
    inputs name (:func:`_whose_files_it_reads`); nothing when there is none.
    Under fork isolation each account's node libraries are a
    folder of their own, and the sandbox puts these on the run's import
    path, read-only, after its runner's own (``sandbox/isolation/runner.py``),
    so a node of her packages imports the libraries she installed for them.
    Without isolation every run shares one interpreter and this is ignored."""
    keys = list(dict.fromkeys([*([owners.store_key] if owners is not None else ()), *others]))
    return {"library_keys": keys} if keys else {}


def resolve_secrets(code: str, user, *, touch: bool = True) -> dict:
    """Resolve the connection keys *code* reaches as ``curio_secret("<name>")``
    (memo dev/116) to their values: the ``dataset_paths`` twin, minus the disk.

    Best-effort and fail-open like ``resolve_dataset_paths``: an empty
    mapping never blocks execution; the sandbox's injected ``curio_secret``
    names the missing key. Values leave this function only inside the sandbox
    request body, or to keep a text without them; they are never logged and
    never echoed to the browser. A look-up that only keeps a text without
    them (*touch* false) marks no key used (``ConnectionKeyStore.resolve``).
    """
    from utk_curio.backend.app.users.connection_keys import secret_names

    names = secret_names(code)
    if not names:
        return {}
    try:
        from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

        user_key = storage_key_for(user)
        return default_store().resolve(user_key, names, touch=touch)
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[processPythonCode] connection-key resolution skipped: {e.__class__.__name__}", flush=True)
        return {}


def exec_user_key(user):
    """The user's on-disk storage key, or None when there is no user.

    Matches the key ``auto_install_node_output`` files a node's output under,
    so a user's work directory and their computed datasets agree about who they
    belong to. Returns None rather than raising: an unauthenticated launch
    (``CURIO_NO_AUTH=1``) has no user. A run with no key works in the launch
    directory, and does not run where each account's node code runs as a
    system account of its own (the sandbox's ``runner.NO_ACCOUNT_WORDS``).
    """
    try:
        from utk_curio.backend.app.projects.services import _user_dir_key

        return _user_dir_key(user) if user is not None else None
    except Exception:  # noqa: BLE001 - a work directory is a convenience
        return None


def record_runtime_outcome(
    user, *, node_id, dataflow_id, code, stdout, stderr, output, duration_ms, reads=None, secrets=None,
):
    """Per-node runtime journal write (memo dev/67-2, DEC-052).

    Best-effort and observational: agents read this to answer "what ran, what
    failed, and why"; an execution response is never delayed or failed over
    it. Skipped when the run has no node/project identity (unsaved canvas).
    The record is *user*'s run, and *reads* is what it read
    (:func:`_what_it_read`), which decide who else reads what it printed.
    *secrets* are the keys the run was handed, which the record keeps the
    ends of what it printed without."""
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.projects.services import _user_dir_key

    if not node_id or not dataflow_id or user is None:
        return
    with contextlib.suppress(Exception):
        runtime_journal.record_execution(
            _user_dir_key(user), dataflow_id, node_id,
            code=code, stdout=stdout, stderr=stderr, output=output,
            started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            duration_ms=duration_ms, reads=reads, secrets=secrets,
        )


def _what_it_read(user, run: NodeRun, names, *, owners, journal_on, dataset_ids=(), collection_ids=()):
    """What *run* read (step 5.11, ``run_text.reads``): the datasets and the
    collections it was handed, with what the runs that made the outputs it
    reads (*names*) had read, as the run on the server it is a step of knows
    them (``NodeRun.input_reads``), else as the dataflow's journal records
    them, its owner's store's (*owners*' for an editor she invited), or the
    output kept of it does, on the dataflow or a hosted guest's copy of it
    (*journal_on*). None, not known, when an output it reads was made by a run
    that says nothing of it."""
    from utk_curio.backend.app.execution import run_text, runtime_journal

    store = owners.store_key if owners is not None else exec_user_key(user)
    upstream = runtime_journal.reads_of_outputs(
        store, journal_on or run.dataflow_id, names, given=run.input_reads,
    ) if names else []
    return run_text.reads(dataset_ids, collection_ids, upstream=upstream)


def for_the_page(answer: tuple[dict, int]) -> tuple[dict, int]:
    """A Play's reply as its page reads it: what the run read stays on the
    server, which keeps it with the run's record and its step (step 5.11)."""
    reply, status = answer
    if isinstance(reply, dict) and "reads" in reply:
        reply = {key: value for key, value in reply.items() if key != "reads"}
    return reply, status


def execute_python_node(user, session_token: str | None, run: NodeRun) -> tuple[dict, int]:
    """Run one Python node as *user*, its artifacts tagged with *session_token*.

    Returns the ``/processPythonCode`` reply body and its status. Raises
    :class:`~utk_curio.backend.app.execution.sandbox_client.SandboxTransportError`
    when the sandbox could not be asked.
    """
    return _execute(user, session_token, run, language="python")


def execute_js_node(user, session_token: str | None, run: NodeRun) -> tuple[dict, int]:
    """:func:`execute_python_node` for a JavaScript node (``/processJavaScriptCode``)."""
    return _execute(user, session_token, run, language="javascript")


@dataclass(frozen=True)
class _KeptRun:
    """The kept session a run of a saved dataflow runs in, whose run it is
    (*made_by*: its owner's, or an invited editor's, ``kept.reader_of``),
    whether anything it reads is that person's alone, as their saved keys
    made it, the dataflow its output is kept on: the run's,
    or a hosted guest's own copy of it (:func:`_hosted_guests_play`), what
    made each output it reads that a kept run made, by name
    (``kept.made_from``), and whether it reads its inputs in the caller's own
    session, only its output going to the kept one."""

    session_id: str
    private: bool
    made_by: str = "owner"
    kept_on: str = ""
    made: dict = field(default_factory=dict)
    reads_as_caller: bool = False


#: Why a hosted guest's play saves no dataset (``datasetDiagnostic``).
VISITOR_OUTPUT_REASON = (
    "a hosted guest's output stays in their own copy of the dataflow, out of the "
    "Data Catalog every guest shares"
)
#: Why the local user's run of a node of Curio's as it is stored saves none.
CURIOS_OUTPUT_REASON = (
    "the output is stored with Curio's dataflow - copy the dataflow to your account to "
    "save its outputs in your Data Catalog"
)


@dataclass(frozen=True)
class _Visitor:
    """A hosted guest's play of a dataflow every guest opens, one of Curio's,
    and the guest's own copy of it (``projects/visitor_copies.py``), or None
    when none could be made; or of the guest's own new dataflow, itself. Or, on
    a Curio of one local user, that user's run of a node of one of Curio's as
    it is stored, and that dataflow (:func:`_as_curio`). Its output joins no
    Data Catalog, for *reason*."""

    copy: str | None
    reason: str = VISITOR_OUTPUT_REASON


def _hosted_guests_play(user, session_token: str | None, run: NodeRun) -> _Visitor | None:
    """The play of a hosted guest, signed in as *session_token*, of a
    dataflow every hosted guest opens as its own, one of Curio's
    (``visitor_copies.every_guest_opens``): its output is kept on the guest's
    own copy of the dataflow, made now, and its outcome recorded in the copy's
    runtime journal, which the guest's agents read; it joins no Data Catalog,
    which every guest's lists. None for any other run: a viewer's step in a
    kept session of its own, a run that names no node or dataflow, anyone but
    a hosted guest, and a hosted guest's run of another account's dataflow,
    which keeps nothing anyway.
    The play of a hosted guest's own new dataflow, which no other guest
    opens, keeps on that dataflow and records in its journal, and joins no
    Data Catalog either. One that names a dataflow with no row that is not
    the guest's own, another guest's copy or new dataflow or one a start
    dropped, keeps and records nothing, and joins no Data Catalog. The
    sign-in is the one the route was asked with, never read here from a
    request: a run on a thread of its own has none."""
    if user is None or not run.dataflow_id or not run.node_id or not session_token:
        return None
    from utk_curio.common.kept_sessions import is_kept_session

    if is_kept_session(session_token):
        return None
    from utk_curio.backend.app.projects import visitor_copies

    try:
        from utk_curio.backend.app.projects.models import Project
        from utk_curio.backend.extensions import db

        if not visitor_copies.copies_for(user):
            return None
        if visitor_copies.own_new(user, run.dataflow_id, sign_in=session_token) is not None:
            return _Visitor(copy=run.dataflow_id)
        project = db.session.get(Project, run.dataflow_id)
        if project is None:
            return _Visitor(copy=None)
        if not visitor_copies.every_guest_opens(project):
            return None
    except Exception:  # noqa: BLE001 - a run never fails on this lookup
        return None
    try:
        own = visitor_copies.for_request(user, run.dataflow_id, make=True, sign_in=session_token)
    except Exception as e:  # noqa: BLE001 - such a play then keeps and records nothing
        print(f"[node_exec] no copy of dataflow {run.dataflow_id} for a hosted guest: "
              f"{e.__class__.__name__}", flush=True)
        own = run.dataflow_id
    return _Visitor(copy=own if own != run.dataflow_id else None)


def _kept_run(
    user, run: NodeRun, names: list[str], saved_inputs: dict, *, kept_on: str | None,
) -> _KeptRun | None:
    """A kept session for this run (``common/kept_sessions.py``) when it is
    the run of a saved dataflow by its owner, or by an editor she invited,
    that reads only that dataflow's outputs: those its runs kept, whoever of
    them ran it (``kept.dataflow_entry``), and those it saved.
    *names* are what it reads: its inputs, and what a wrapper among them
    names (:func:`wrapped_input_names`), which a node's code may have written
    to name any output. Its output is then kept too (``runs/kept.py``), and
    whoever opens the dataflow reads it through the dataflow's routes, for
    as long as it is kept. The session names the account the output goes in
    (:func:`_goes_in`).

    Anything else runs in the caller's own session, as before: the play of
    someone she did not invite, an unsaved canvas, and a run whose input is
    not the dataflow's, such as one made before its first save, which reads
    the dataflow's kept outputs among its inputs under the sessions that made
    them (:func:`resolve_kept_inputs`). Only this dataflow's names that the
    caller may read reach a kept session. A saved output is read from the
    store first, so a name its manifest records that a kept run made there,
    and that is none of the dataflow's kept outputs the caller reads, is not
    one. A run that reads one reads in the caller's own session, that output
    from its saved file (``reads_as_caller``).

    The dataflow's kept outputs are those kept on *kept_on*: the dataflow, or a
    hosted guest's own copy of it (:func:`_hosted_guests_play`), and those that
    copy shows of the dataflow (``kept.shown_entry``). None, for a
    hosted guest whose copy could not be made, keeps nothing.
    """
    if user is None or not run.dataflow_id or not run.node_id or not kept_on:
        return None
    from utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts import made_by_a_kept_run
    from utk_curio.backend.app.runs import kept
    from utk_curio.common.kept_sessions import new_session_id

    try:
        maker = _reader_on(user, run.dataflow_id, keeps=True)
    except Exception:  # noqa: BLE001 - a run never fails on this lookup
        return None
    if maker is None:
        return None
    if len(names) > MAX_SAVED_INPUTS:
        return None
    private, made, as_caller = False, {}, False
    for name in names:
        entry = kept.shown_entry(kept_on, name, maker)
        if entry is not None:
            private = private or entry.private_to is not None
        elif name not in saved_inputs:
            return None
        else:
            as_caller = as_caller or made_by_a_kept_run(name)
        made[name] = entry.made_from if entry is not None else None
    return _KeptRun(session_id=new_session_id(_goes_in(user, run, private, maker, kept_on)), private=private,
                    made_by=maker, kept_on=kept_on, made=made, reads_as_caller=as_caller)


def _goes_in(user, run: NodeRun, private: bool, maker: str, kept_on: str) -> str:
    """The storage key of the account whose folder the output of *run*, a kept
    run of *user*'s, goes in: that of the dataflow it is kept on, *kept_on*,
    whoever of its owner and her editors, *maker*, runs it. But one that is an
    editor's alone, as his saved keys make it or made what it reads
    (*private*), goes in his."""
    from utk_curio.backend.app.runs import kept

    if maker != kept.OWNER_ONLY and (private or resolve_secrets(run.code, user, touch=False)):
        return exec_user_key(user)
    return kept.owner_key(kept_on)


def _writes_dataflow_id(user, run: NodeRun) -> str | None:
    """The dataflow *run*'s output joins the Data Catalog of, and its outcome
    the runtime journal of, in *user*'s store: the run's, unless another
    account owns that dataflow, as :func:`_kept_run` tells an owner. The run
    of an editor the owner invited reads the dataflow's saved outputs and
    datasets, and writes neither, as a run that names no dataflow."""
    if user is None or not run.dataflow_id:
        return run.dataflow_id
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    try:
        project = db.session.get(Project, run.dataflow_id)
    except Exception:  # noqa: BLE001 - a run never fails on this lookup
        return run.dataflow_id
    if project is not None and project.user_id != getattr(user, "id", None):
        return None
    return run.dataflow_id


def _journal_on(user, run: NodeRun, visitor: _Visitor | None) -> str | None:
    """The dataflow whose runtime journal *run*'s outcome is recorded in: for
    a hosted guest's play, their own copy (:func:`_hosted_guests_play`), or
    none when it could not be made; else :func:`_writes_dataflow_id`'s."""
    if visitor is not None:
        return visitor.copy
    return _writes_dataflow_id(user, run)


def _forget_kept_run(kept_run: _KeptRun | None) -> None:
    """Forget what a kept run that failed made, if it made anything."""
    if kept_run is not None:
        from utk_curio.backend.app.runs import kept

        kept.forget_sessions([kept_run.session_id])


def _forget_run_folder(run: NodeRun, user_key: str | None, media_dir: str | None) -> None:
    """Remove the run's own folder, *media_dir*, with what it derived, when
    the run failed or made no output: no row names its files. A dashboard
    viewer's step's folder is its step's to remove (``runs/viewer.py``)."""
    from utk_curio.sandbox.util.collections import kept_of

    name = kept_of(media_dir)
    if run.kept_media is None and user_key and name:
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        media_dirs.forget_kept(user_key, [name])


def what_made(run: NodeRun, *, language: str) -> tuple[NodeRun, object]:
    """The step that made *run*'s output, and its call (``kept.StepCall``):
    *run* itself, in *language*, or, when it stores what a browser made
    (``NodeRun.result_of``), the step the browser ran."""
    from utk_curio.backend.app.runs import kept

    if run.result_of is not None:
        step = run.result_of
        return step, kept.browser_call(step.code, step.input, step.input_slots)
    return run, kept.StepCall(code=run.code, engine=language, input=run.input, slots=run.input_slots)


def as_compiled_here(run: NodeRun) -> NodeRun:
    """*run* with the code the dataflow's own runs post of it: the document it
    loads (``NodeRun.loads``) as the server compiles it (``kept.step_call``),
    or *run* itself when it names none. To look a result up, and what a run
    that is kept runs (:func:`_execute`): any other runs the code the page
    posted. Raises ``AutkCompileError``."""
    from utk_curio.common.autk_data_compiler import compile_data_spec

    return run if run.loads is None else replace(run, code=compile_data_spec(run.loads))


def _step_key_of(
    user, run: NodeRun, *, language: str, owners=None, datasets: dict | None = None, made: dict | None = None,
    kept_on: str | None = None, stores=(), found: dict | None = None,
) -> tuple[str, str]:
    """The key *run*'s output is kept under, built as a dashboard viewer's
    step builds it (``runs/viewer.py``, ``kept.call_key``): the call it makes
    (its code, its engine, its input and its wired circles); the packages of
    the dataflow's owner, with those an editor she invited runs the step with
    of his own (``kept.packages_key``, *owners* :func:`owners_packages_for`);
    and the datasets its code reads (``kept.datasets_read``), *datasets* when
    its run told them, on *kept_on*, the dataflow the run keeps on: *run*'s,
    unless it is given, a hosted guest's own copy of it.
    So the owner's run and an editor's of one step share a key.
    The one key a kept run keeps under (:func:`_keep_run_output`) and a
    request that may reuse looks up (:func:`_reused`). With it, what makes
    that output (``kept.made_from``), *made* what made its inputs, and the
    packages it names those of *stores*, else the owner's and *user*'s. A run
    that stores what a browser made (``NodeRun.result_of``) is keyed by that
    alone, its own code, whatever the packages and datasets there are, so it
    is stored once in a copy of the dataflow too, and told by the step that
    made it (:func:`what_made`). *found* holds what servers told the lookups of
    one run (``run_servers.seen``)."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.runs import kept

    runner = _user_dir_key(user)
    owner = owners.store_key if owners is not None else runner
    call = kept.StepCall(code=run.code, engine=language, input=run.input, slots=run.input_slots)
    step, made_by = what_made(run, language=language)
    if datasets is None:
        datasets = kept.datasets_read(made_by.code, kept_on or run.dataflow_id, user, runs=run_servers.seen(
            made_by.code, made_by.input, made_by.slots, {} if found is None else found,
            sends=run.may_send, within=run_servers.OPEN_S,
        ))
    text = f"{step.node_type} {made_by.code}"
    packages = kept.packages_key(kept.packages_fingerprint(owner), kept.own_packages(text, runner, owners))
    reads = {"packages": packages, "datasets": datasets} if step is run else {"packages": "", "datasets": {}}
    return (
        kept.call_key(call, node_type=step.node_type, **reads),
        kept.made_from(
            made_by, packages=kept.packages_named(text, *(stores or (owner, runner))),
            node_type=step.node_type, datasets=datasets, made=made,
        ),
    )


def _keep_run_output(user, run: NodeRun, kept_run: _KeptRun, output, *,
                     language: str, used_keys: bool, datasets: dict | None,
                     names=(), saved=None, media_dir: str | None = None, owners=None, reads=None) -> None:
    """Keep the output of a kept run (:func:`_kept_run`) on the dataflow it
    keeps on, under the key a viewer's run of the same step computes
    (:func:`_step_key_of`), or forget its session when it made none. *datasets*
    is what its code was about to read, told before it ran, and None when that
    could not be told: no output is then kept. Whoever opens
    the dataflow reads it, but one the runner's saved keys made, or
    anything it read, which is the runner's alone. It says what its run read
    (*reads*, :func:`_what_it_read`). It names its
    run's own folder, *media_dir*, whose files count in its size, and the
    folders the outputs it read name (*names*, the saved ones among them
    *saved*, ``kept.folders_named_by``), since its rows may hand on theirs.
    When the record of a saved output it read cannot be read now, those
    folders are not known, and it keeps no output
    (``test_no_output_is_kept_that_hands_on_a_saved_outputs_rows_while_its_record_cannot_be_read``).
    The files an editor's shared output names go in the owner's account, as it
    does (:func:`_goes_in`): where they cannot, the owner's runs on it are given
    his (:func:`_whose_files_it_reads`)."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.util.collections import kept_of

    if not (isinstance(output, dict) and output.get("path")):
        _forget_kept_run(kept_run)
        return
    if datasets is None:
        return
    private_to = kept_run.made_by if (kept_run.private or used_keys) else None
    kept_on = kept_run.kept_on or run.dataflow_id
    try:
        folders = kept.folders_named_by(kept_on, names, saved=saved)
        if folders is None:
            print(f"[node_exec] kept no output of node {run.node_id}: the record of a saved output it read "
                  "could not be read now", flush=True)
            return
        key, made_from = _step_key_of(
            user, run, language=language, owners=owners, datasets=datasets, made=kept_run.made, kept_on=kept_on,
        )
        if private_to is None and kept_run.made_by != kept.OWNER_ONLY:
            named = folders.union(filter(None, [kept_of(media_dir)]))
            _bring_files(run, [exec_user_key(user)], kept.owner_key(kept_on), named)
        kept.keep(
            kept_on, run.node_id, key, kept_run.session_id, output,
            private_to=private_to, made_by=kept_run.made_by, made_from=made_from,
            media_folders=folders,
            media_bytes=_run_folder_bytes(user, media_dir), reads=reads,
        )
    except Exception as e:  # noqa: BLE001 - the run's reply goes out either way
        print(f"[node_exec] could not keep the output of node {run.node_id}: "
              f"{e.__class__.__name__}: {e}", flush=True)


def _run_folder_bytes(user, media_dir: str | None) -> int | None:
    """The bytes of the files a run derived in its own folder, *media_dir*,
    reached by its names in the media folder it was made in
    (``exec_collections.media_dir_for``, ``media_dirs.kept_bytes``): 0 for
    a run with no such folder, a JavaScript run's."""
    from utk_curio.backend.app.discovery.application.exec_collections import run_visitor
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import kept_of

    name = kept_of(media_dir)
    if name is None:
        return 0
    user_key = exec_user_key(user)
    return media_dirs.kept_bytes(user_key, media_dirs.derived_names(run_visitor(user_key), kept=name))


@dataclass(frozen=True)
class _InputAccess:
    """How a run reads its inputs (:func:`_input_access`): the hosted guest
    it is the play of, the dataflow its outputs are kept on, the names it
    reads, the saved and kept outputs among them by name, what a wrapper
    among them names, the kept session it runs in, if any, and the session of
    its own a dashboard viewer's step on a copy reads in (*alone*)."""

    visitor: _Visitor | None
    kept_on: str | None
    names: list
    saved_inputs: dict
    wrapped: list | None
    kept_run: _KeptRun | None
    alone: str | None = None

    def session(self, session_token):
        """The session the run reads its inputs in: *alone*, its kept one, or
        the caller's, *session_token*."""
        if self.alone is not None:
            return self.alone
        kept_run = self.kept_run
        return session_token if kept_run is None or kept_run.reads_as_caller else kept_run.session_id


def _input_access(user, session_token, run: NodeRun, input_ref: dict) -> _InputAccess:
    """How *run*, as *user* signed in as *session_token*, reads its inputs:
    the one rule its run on the sandbox reads them by (:func:`_execute`) and a
    read of a value on one of its circles (:func:`input_value`) follows."""
    from utk_curio.backend.app.projects.output_reads import read_alone
    from utk_curio.backend.app.runs import kept

    # A hosted guest's play keeps what it makes on their own copy of the
    # dataflow, made before anything is written (the spec lock comes before
    # the database, #909); a viewer's step on that guest's dashboard reads
    # what is kept on the copy (``run.kept_on``); every other run keeps on its
    # dataflow.
    visitor = _hosted_guests_play(user, session_token, run)
    kept_on = (run.kept_on or run.dataflow_id) if visitor is None else visitor.copy
    with kept.each_once():
        # The outputs a raster held inline is read from count among the inputs:
        # resolved and checked as they are.
        names = input_names(input_ref)
        names += [name for name in inline_raster_names(input_ref) if name not in names]
        saved_inputs = _found_inputs(user, names, run.dataflow_id, kept_on=kept_on)
        # What a wrapper among the inputs names is read for the run too, so it is
        # resolved and checked as the inputs are. A run whose wrapper the sandbox
        # cannot describe is not kept, nor is one whose input holds a value of its
        # own, which its key does not hold (``kept.holds_inline``).
        wrapped = wrapped_input_names(user, run, input_ref, saved_inputs, kept_on=kept_on)
        names += [name for name in wrapped or [] if name not in names]
        if wrapped:
            saved_inputs = {**_found_inputs(user, wrapped, run.dataflow_id, kept_on=kept_on), **saved_inputs}
        kept_run = (
            None if wrapped is None or kept.holds_inline(run.input)
            else _kept_run(user, run, names, saved_inputs, kept_on=kept_on)
        )
        access = _InputAccess(visitor, kept_on, names, saved_inputs, wrapped, kept_run)
        if _reads_what_a_copy_came_with(session_token, access):
            # Each saved output from the copy's own file, as its page shows it,
            # and the others, all this dataflow's, in the step's own session.
            others = {name: {"session": session_token} for name in names}
            return replace(access, alone=read_alone(), saved_inputs={**others, **saved_inputs})
        return access


def _reads_a_foreign_wrapper(session_token, access: _InputAccess) -> bool:
    """Whether a run in a kept session of its own that is not kept, a
    dashboard viewer's step, reads an output that is not its dataflow's
    through a wrapper among its inputs (:func:`_foreign_wrapped`)."""
    from utk_curio.common.kept_sessions import is_kept_session

    return (
        access.kept_run is None and is_kept_session(session_token)
        and _foreign_wrapped(access.kept_on, access.wrapped, access.saved_inputs)
    )


def _reads_what_a_copy_came_with(session_token, access: _InputAccess) -> bool:
    """Whether a run in a kept session of its own that is not kept, a
    dashboard viewer's step or an agent's try, reads a saved output its
    dataflow came with as a copy, under the name the original's run gave it:
    it then reads each of those from the copy's own file
    (:func:`_input_access`). A run :func:`_reads_a_foreign_wrapper` is for is
    not one, nor is one of more inputs than a request resolves."""
    from utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts import made_by_a_kept_run
    from utk_curio.backend.app.runs import kept
    from utk_curio.common.kept_sessions import is_kept_session

    return (
        access.kept_run is None and is_kept_session(session_token)
        and access.wrapped is not None and len(access.names) <= MAX_SAVED_INPUTS
        and not _reads_a_foreign_wrapper(session_token, access)
        and any(
            saved.get("path") and kept.shown_entry(access.kept_on, name, kept.OWNER_ONLY) is None
            and made_by_a_kept_run(name)
            for name, saved in access.saved_inputs.items()
        )
    )


class InputReadError(Exception):
    """A value on a node's circle could not be read (:func:`input_value`)."""


#: How long a read of a value on a node's circle may take, in seconds.
INPUT_VALUE_TIMEOUT = 60
#: The most bytes a read of a value on a node's circle holds: a picked
#: dataset widget reads a text, or a dict that holds one.
INPUT_VALUE_MAX_BYTES = 512_000


def plain_value(envelope):
    """A value as node code reads it back from its envelope (``parseOutput``):
    a list's and a bundle's items each unwrapped too, a dict of envelopes'
    values too, and a float that is no number as NaN. ``plainOf`` in
    ``utils/references/inputScope.ts``."""
    if not isinstance(envelope, dict) or not isinstance(envelope.get("dataType"), str) or "data" not in envelope:
        return envelope
    kind, data = envelope["dataType"], envelope["data"]
    if kind in ("list", "outputs") and isinstance(data, list):
        return [plain_value(item) for item in data]
    if kind == "dict" and isinstance(data, dict):
        return {key: plain_value(cell) for key, cell in data.items()}
    if kind == "float" and data is None:
        return float("nan")
    return data


def read_artifact_value(name: str, *, account: str | None, **reads):
    """The value the artifact *name* holds, read for *account* with *reads* as
    :func:`_read_envelope` reads one. Each table inside a dict or a list is its
    columns alone, with no rows. Raises :class:`InputReadError`, also when it
    holds more than :data:`INPUT_VALUE_MAX_BYTES`."""
    return plain_value(_read_envelope(name, {"withoutRows": 1}, INPUT_VALUE_MAX_BYTES, account=account, **reads))


#: The most bytes of a setup that a run reads of its input.
SETUP_MAX_BYTES = 256 * 1024


def read_setup(name: str, *, account: str | None, **reads) -> dict:
    """What the artifact *name* holds of a setup to ask a server about
    (``server_runs.SETUP``), and nothing else of it, read for *account* with
    *reads* as :func:`_read_envelope` reads one. Raises
    ``run_servers.NoAnswer``, whose words the node says, when it cannot be
    read."""
    asks = {"only": ",".join(server_runs.SETUP), "maxRows": 1}
    try:
        body = _read_envelope(name, asks, SETUP_MAX_BYTES, account=account, **reads)
    except InputReadError as problem:
        raise run_servers.NoAnswer(f"Curio could not read the setup of the node above: {problem}.") from None
    return body["data"] if isinstance(body, dict) and isinstance(body.get("data"), dict) else {}


def _read_envelope(
    name: str, asks: dict, most: int, *, session_id: str | None, saved_path: str | None = None,
    account: str | None, owners=(),
):
    """The envelope of the artifact *name*, read by the sandbox as *asks* says,
    under *session_id*, else from the saved output's file *saved_path*, as a run
    reads an input (``parsers.load_artifact``), for the account *account* and the
    accounts whose files it reads for it, *owners*, as the run that reads that
    input is made (``sandbox_client.sandbox_request``). Raises
    :class:`InputReadError` when the sandbox refuses it, or it holds more than
    *most* bytes."""
    params = {"fileName": name, "sessionId": session_id, **asks}
    if saved_path:
        params["savedPath"] = str(saved_path)
    response = sandbox_request(
        "get", "/get", label="/get input value", timeout=INPUT_VALUE_TIMEOUT, params=params, stream=True,
        account=account, owners=owners,
    )
    try:
        chunks, total = [], 0
        for chunk in response.iter_content(chunk_size=32_768):
            total += len(chunk or b"")
            if total > most:
                raise InputReadError(f"it holds more than {most:,} bytes")
            chunks.append(chunk or b"")
    finally:
        response.close()
    try:
        body = json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except (ValueError, RecursionError) as exc:
        raise InputReadError("the sandbox's answer is no JSON") from exc
    if not response.ok:
        message = body.get("message") if isinstance(body, dict) else None
        raise InputReadError(str(message or f"the sandbox answered {response.status_code}"))
    return body


def _input_on(run: NodeRun, slot: int) -> dict | None:
    """The reference *run*'s input holds on circle *slot*, or None when no
    edge reaches it: one upstream's output, or one item of an ``outputs``
    bundle, in circle order (``input_slots``)."""
    raw = run.input if isinstance(run.input, dict) else {}
    slots = list(run.input_slots or (0,))
    refs = raw.get("data") if raw.get("dataType") in LISTS_INPUTS and isinstance(raw.get("data"), list) else [raw]
    if slot not in slots or slots.index(slot) >= len(refs):
        return None
    ref = refs[slots.index(slot)]
    return (_one_of_a_pool(ref) or ref) if isinstance(ref, dict) else None


def _whose_files_it_reads(user, user_key: str | None, run: NodeRun, access: _InputAccess) -> list:
    """The members whose runs derived files the rows of *run*'s inputs name,
    opened to it (:func:`_opened_to`)."""
    return _opened_to(user, user_key, run.dataflow_id, access.names, kept_on=access.kept_on,
                      saved=access.saved_inputs, what=f"the inputs of node {run.node_id}")


def _opened_to(user, user_key: str | None, dataflow_id: str | None, names, *, kept_on: str | None, saved: dict,
               what: str) -> list:
    """The members of the dataflow *dataflow_id*, beside the account
    *user_key* that code runs as, whose runs derived files the rows of the
    outputs *names*, kept on *kept_on*, name, as those of a result the
    owner's run made and an editor's reuses do, where each account's node
    code runs as a system account of its own: their runs' folders opened to
    this run (``media_grants.open_to_a_run``), so its code opens those files
    by their paths; but the folders its own account holds, as the owner's does
    those of an editor's result (:func:`_keep_run_output`). None for a run of
    someone, *user*, who neither owns the dataflow nor edits it. Fail-open: the
    run then says what of *what* it cannot open."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    try:
        if not (user_key and names and kept_on) or media_dirs.account_uid_of(user_key) is None:
            return []
        if _reader_on(user, dataflow_id, keeps=True) is None:
            return []
        members = [key for key in kept.members_keys(kept_on) if key != user_key]
        folders = kept.folders_named_by(kept_on, names, saved=saved) if members else None
        if folders:
            folders -= set(media_dirs.holders([user_key], folders).get(user_key, ()))
        return media_grants.open_to_a_run(members, folders) if folders else []
    except Exception as e:  # noqa: BLE001 - a run never fails on this lookup
        print(f"[node_exec] the files {what} name could not be opened to its run: "
              f"{e.__class__.__name__}", flush=True)
        return []


def runs_as(user, dataflow_id: str | None, reads, *, kept_on: str | None) -> dict:
    """Whom the code of a call of a package's tool runs for: *user*, on the
    dataflow *dataflow_id*, as the body of a run of theirs says it
    (:func:`_execute`): the account, for an editor the dataflow owner's, whose
    node libraries it reads too (``library_keys``), and a hosted guest's mark;
    and the members whose runs derived the files that the rows it reads name,
    which it opens (``files_of``, :func:`_opened_to`): *reads* are the reads of
    its inputs (``output_reads.OutputRead``), kept on *kept_on*."""
    user_key = exec_user_key(user)
    opened = _opened_to(
        user, user_key, dataflow_id, [read.file_name for read in reads], kept_on=kept_on,
        saved={read.file_name: {"path": read.saved_path} for read in reads if read.saved_path},
        what="the inputs of a package's tool",
    )
    return {
        "user_key": user_key, **library_keys_of(owners_packages_for(user, dataflow_id)),
        **visitor_field(user_key, dataflow_id=dataflow_id), "files_of": opened,
    }


def input_value(user, session_token: str | None, run: NodeRun, slot: int):
    """The value on circle *slot* of *run*'s input, read as the run's own code
    would read that input (:func:`_input_access`): under the kept session
    that made it, the saved output's file, or the session the run runs in. A
    value *run* could not read is not read: :class:`InputReadError`. What a
    run reads before it writes a node's code, for a dataset widget the value
    picks (``code_references._picked``). Read for *user*'s account, and for
    an editor the owner of *run*'s dataflow invited, hers after his, as
    the run itself is made (:func:`owners_packages_for`)."""
    ref = _input_on(run, slot)
    name = (ref or {}).get("filename") or (ref or {}).get("path")
    if not isinstance(name, str) or not name:
        raise InputReadError("no stored output reaches it")
    access = _input_access(user, session_token, run, parse_input_ref(run.input))
    if _reads_a_foreign_wrapper(session_token, access):
        raise InputReadError(FOREIGN_WRAPPER_MESSAGE)
    return read_artifact_value(name, **_read_as(user, session_token, run, access, name))


def _read_as(user, session_token: str | None, run: NodeRun, access: _InputAccess, name: str) -> dict:
    """How a read made for *run* names the stored output *name*, one of its
    inputs, as its run reads it (*access*): the session, the saved output's
    file, the account and the accounts whose files it reads for it."""
    entry = access.saved_inputs.get(name) or {}
    return {
        "session_id": entry.get("session") or access.session(session_token),
        "saved_path": entry.get("path"),
        # A hosted guest's run reads for the hosted guests' account, as it runs.
        "account": read_account(exec_user_key(user), **_visitors_terms(run)),
        "owners": library_keys_of(owners_packages_for(user, run.dataflow_id)).get("library_keys", []),
    }


def _visitors_terms(run: NodeRun) -> dict:
    """What, beside its account, decides whether *run* is a hosted guest's
    (``exec_collections.visitors_run``): the dataflow whose kept outputs it
    reads as its own, and whether it is a dashboard viewer's step. Its mark
    (:func:`_execute`) and the reads made for it (:func:`_read_as`) take
    the same."""
    return {"dataflow_id": run.kept_on or run.dataflow_id, "viewers_step": run.viewers_step}


def look_at_tiles(user, session_token: str | None, run: NodeRun, access: _InputAccess | None = None) -> Looked:
    """The map tiles that *run*'s code, a Python node's, asks for, looked at as
    for any run (``run_tiles.look``): *user* reads the photos, and what comes in
    on a circle is read as *run* reads it (*access*, looked up here for a run
    that is not under way). Code that asks for none reads nothing."""
    input_ref = parse_input_ref(run.input)

    def first_row(slot: int):
        name = run_tiles.stored_on(slot, input_ref["path"], input_ref["dataType"], run.input_slots)
        if name is None:
            return None
        reads = access or _input_access(user, session_token, run, input_ref)
        if _reads_a_foreign_wrapper(session_token, reads):
            return None  # the run is refused for it before anything else
        return run_tiles.read_first_row(name, **_read_as(user, session_token, run, reads, name))

    photos = run_tiles.photos_for(user, run.dataflow_id, run.started_by)
    return run_tiles.look(run.code, first_row=first_row, photos=photos)


def with_its_tiles(user, session_token: str | None, run: NodeRun) -> NodeRun:
    """*run*, a Python node's, with what came of its map tiles
    (``NodeRun.map_tiles``), which are brought here, ahead of the run: for one
    that waits for a place among others, and so takes none while they download.
    Their progress is told as the run's own downloads are (:func:`_execute`)."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    with left_out_files.downloading():
        return replace(run, map_tiles=look_at_tiles(user, session_token, run).bring(lambda: _stopped(run)))


#: What is said of each run that a server does not have, to who does not send it:
#: on a canvas that is not saved, to a guest or a dashboard's visitor, to
#: somebody with an account who only watches the dataflow, and to who could send
#: it, in a run that the page started by itself after an agent's change.
SAVE_FIRST = "Save the dataflow first. Curio sends the runs of a saved dataflow."
SIGN_IN = "To send runs, sign in with an account of your own."
WATCHES = "Only the owner and the editors of this dataflow send its runs."
AGENTS_CHANGE = "An agent's change sends no runs. Press Run All to send them."


def sends_runs(user, run: NodeRun) -> tuple[bool, str | None]:
    """Whether a server is to take the runs it does not have yet for *run*, and,
    where it is not, what tells the person who started *run* why: None for a run
    that nobody started by hand.

    It takes them from the owner of a saved dataflow and the editors she invited,
    in a run that may (``NodeRun.may_send``) and whose page does not say
    otherwise (``NodeRun.send``). Not from a guest on a Curio with
    accounts, asked first since each is the owner of their own copy
    (``access.agents_role``) and every visitor is that guest, nor from Curio's
    own account, which runs the dataflows it ships."""
    from utk_curio.backend.app.users.capabilities import is_curio, is_hosted_guest

    if not run.may_send or server_runs.FUNCTION not in run.code or user is None or is_curio(user):
        return False, None
    if is_hosted_guest(user):
        return False, SIGN_IN
    if not run.node_id or not run.dataflow_id or _dataflow_row(user, run.dataflow_id) is None:
        return False, SAVE_FIRST
    if _reader_on(user, run.dataflow_id, keeps=True) is None:
        return False, WATCHES
    return (True, None) if run.send else (False, AGENTS_CHANGE)


def bring_its_runs(
    user, session_token: str | None, run: NodeRun, access: _InputAccess | None = None, *, unsent: str | None = None,
) -> run_servers.Brought:
    """What servers have of the runs *run*'s code, a Python node's, loads, with
    their files here (``run_servers.bring``). The setup on a circle is read as
    *run* reads its input (*access*, looked up here for a run that is not under
    way). *unsent* is said of each run a server does not have and was not sent
    (:func:`sends_runs`). Code that loads none asks nobody."""
    from utk_curio.backend.app.packages.service import package_of_node

    if server_runs.FUNCTION not in run.code:
        return run_servers.Brought()
    input_ref = parse_input_ref(run.input)

    def read(circle: int) -> tuple[str | None, dict]:
        name = run_tiles.stored_on(circle, input_ref["path"], input_ref["dataType"], run.input_slots)
        reads = access or _input_access(user, session_token, run, input_ref)
        if name is None or _reads_a_foreign_wrapper(session_token, reads):
            return None, {}  # the run is refused for a foreign wrapper before anything else
        return name, read_setup(name, **_read_as(user, session_token, run, reads, name))

    return run_servers.bring(
        run.code, read, unsent=unsent, stopped=lambda: _stopped(run) or _cancelled(run),
        asker=run_servers.asked_by(user, run.dataflow_id, run.node_id) if run.may_send else None,
        **package_of_node(
            exec_user_key(user), run.node_type, run.dataflow_id, owners=owners_packages_for(user, run.dataflow_id),
        ),
    )


def with_its_runs(user, session_token: str | None, run: NodeRun, *, unsent: str | None = None) -> NodeRun:
    """*run*, a Python node's, with what came of the runs its code loads from a
    server (``NodeRun.its_runs``), brought here as :func:`with_its_tiles` brings
    its map tiles. Such a run sends none, and *unsent* is said of those the
    server does not have (:func:`bring_its_runs`)."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    with left_out_files.downloading():
        return replace(run, its_runs=bring_its_runs(user, session_token, run, unsent=unsent))


def _install_output(user, run: NodeRun, visitor: _Visitor | None, output, *, tag: str, made_in: str | None = None):
    """``(installed dataset, diagnostic)`` of *output*, *run*'s, made in the
    session *made_in*: installed in
    the account's Data Catalog when the run saves its output (not the public
    Data Catalog), as a computed dataset of the dataflow its writes are of
    (:func:`_writes_dataflow_id`); a hosted guest's skipped, since the guests'
    Data Catalog is every hosted guest's. A run that reuses a kept output
    installs it the same way (:func:`answer_from_kept`)."""
    from utk_curio.backend.app.datasets.application.auto_install import (
        auto_install_node_output,
        skipped_diagnostic,
    )

    installed_dataset = None
    dataset_diagnostic = None
    if visitor is not None and run.save_output_dataset and isinstance(output, dict):
        dataset_diagnostic = skipped_diagnostic(
            node_id=run.node_id, sandbox_output=output, reason=visitor.reason,
        )
    elif run.save_output_dataset and isinstance(output, dict) and run.node_id:
        dataset_diagnostic = auto_install_node_output(
            user=user,
            node_id=run.node_id,
            sandbox_output=output,
            dataflow_id=_writes_dataflow_id(user, run),
            node_name=run.node_name,
            node_type=run.node_type,
            session_id=made_in,
        )
        if dataset_diagnostic.get("status") == "installed":
            installed_dataset = dataset_diagnostic.get("dataset")
            print(
                f"[{tag}] auto-installed dataset "
                f"{installed_dataset.get('id')} for node {run.node_id}",
                flush=True,
            )
        else:
            print(
                f"[{tag}] node {run.node_id} produced no computed dataset: "
                f"{dataset_diagnostic.get('status')} - {dataset_diagnostic.get('reason')}",
                flush=True,
            )
    return installed_dataset, dataset_diagnostic


def answer_from_kept(user, run: NodeRun, reply: dict, *, language: str,
                     visitor: _Visitor | None = None) -> dict | None:
    """*reply*, of an output the dataflow's runs kept (``kept.kept_reply``), as
    the reply of *run* when it reuses that output and runs nothing, as a
    dashboard viewer's step answers: what a run's reply holds besides, its
    input as the run reads it, and the Data Catalog install a run that saves
    makes (:func:`_install_output`). It counts no node run and writes no
    runtime journal entry: the node did not run. A run that sends
    (:func:`sends_runs`) tells its servers that it points at the runs of that
    output (``run_servers.point``). None when *run* must run
    all the same: a JavaScript run that saves, whose kept output its run did
    not save (``kept.serves_its_save``). A step of a run on the server answers
    through it too (``runs/service.py``)."""
    from utk_curio.backend.app.runs import kept

    output = reply.get("output") if isinstance(reply.get("output"), dict) else {}
    if not kept.serves_its_save(output, engine=language, saves=run.save_output_dataset):
        return None
    if sends_runs(user, run)[0]:
        run_servers.point(
            run.code, run.input, run.input_slots, run_servers.asked_by(user, run.dataflow_id, run.node_id),
        )
    installed, diagnostic = _install_output(user, run, visitor, output, tag=_LABELS[language].lstrip("/"))
    answer = {**reply, "input": parse_input_ref(run.input), "installedDataset": installed,
              "datasetDiagnostic": diagnostic}
    if language == "python":
        answer["missingModule"] = None
    return answer


def _reused(user, run: NodeRun, access: _InputAccess, *, language: str, owners=None, found=None) -> dict | None:
    """The reply of a request that may reuse (``NodeRun.reuse_kept``), or of one
    that stores what a browser made (``NodeRun.result_of``), a kept
    run (:func:`_kept_run`), whose key (:func:`_step_key_of`) holds an output
    a run of the owner's or of an editor's kept of its node on the dataflow it
    keeps on, looked up as a dashboard viewer's step looks one up
    (``kept.kept_reply``); None when it must run.
    A lookup that fails runs the node. The rows a browser made again, whatever
    changed above them, are what the step it ran now makes."""
    from utk_curio.backend.app.runs import kept

    kept_run = access.kept_run
    try:
        key, made_from = _step_key_of(
            user, run, language=language, owners=owners, made=kept_run.made, kept_on=kept_run.kept_on, found=found,
        )
        if run.stored_as:
            entry = kept.dataflow_entry(kept_run.kept_on, run.stored_as, kept_run.made_by)
            key = entry.step_key if entry is not None else None
        reply = kept.kept_reply(
            kept_run.kept_on or run.dataflow_id, key, kept_run.made_by,
            node_id=run.node_id, made_from=made_from if run.result_of else None,
        )
        if reply is None:
            return None
        return answer_from_kept(user, run, reply, language=language, visitor=access.visitor)
    except Exception as e:  # noqa: BLE001 - such a request runs its node
        print(f"[node_exec] reused no kept output of node {run.node_id}: {e.__class__.__name__}", flush=True)
        return None


def _shown_by_link(user, run: NodeRun, *, language: str, made: dict | None = None, found=None) -> dict | None:
    """:func:`_reused` for someone who only has the dataflow's link
    (:func:`_only_by_its_link`), whose own runs keep nothing, and for a hosted
    guest on a dataflow every guest opens, where their own copy holds nothing
    under the node's key: the output a run of its owner's or of an editor's
    kept of the node under the key the owner's run of it has, which whoever
    opens the dataflow reads. It is left as it was found, so their run never
    decides which result the dataflow opens with, and one that saves its
    output saves none here, as no run of theirs on the dataflow does. A run of
    theirs on it opens the files its rows name (:func:`_bring_what_it_reads`).

    The rows a browser made again are the dataflow's when the step it ran is
    the one that made those: *made* is what made each of its inputs, by name,
    else what the dataflow's own say. None when the node must run: when nothing
    is kept so, for an input that holds a value of its own, which no key holds,
    and for an Autark document that does not compile (:func:`as_compiled_here`)."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.extensions import db

    step = run.result_of or run
    try:
        if not run.node_id or kept.holds_inline(step.input):
            return None
        project = db.session.get(Project, run.dataflow_id)

        def its(name):
            return kept.dataflow_entry(project.id, name)

        if made is None:
            read = {name: its(name) for name in input_names(parse_input_ref(step.input))}
            made = {name: entry.made_from for name, entry in read.items() if entry is not None}
        key, made_from = _step_key_of(project.owner, as_compiled_here(run), language=language, made=made, found=found)
        if run.stored_as:
            held = its(run.stored_as)
            key = held.step_key if held is not None else None
        reply = kept.kept_reply(project.id, key, node_id=run.node_id, touch=False)
        if reply is None:
            return None
        if step is not run and kept.changed(its(reply["output"].get("path")).made_from, made_from):
            return None
        visitor = _Visitor(copy=None) if visitor_copies.own_copy_id(user, project) is not None else None
        return answer_from_kept(user, run, reply, language=language, visitor=visitor)
    except Exception as e:  # noqa: BLE001 - such a request runs its node
        print(f"[node_exec] showed no kept output of node {run.node_id}: {e.__class__.__name__}", flush=True)
        return None


def _as_curio(user, session_token, run: NodeRun, *, language: str) -> tuple | None:
    """Curio's own account and *run* as its own run of the node posts it, when
    *run* is the local user's, on a Curio started without ``--deploy``, of a
    node of one of Curio's dataflows as it is stored (``reopen.as_stored``):
    with the code its run there sends, or, for a step the browser ran, its
    document. The local user's runs are what stores the results of Curio's
    dataflows there, so such a run is made as Curio's own is, from its packages
    and its datasets, and keeps its output on the dataflow, when every input is
    one of the dataflow's own (:func:`_kept_run`). None for any other run, one
    whose code reads a saved key among them, and always on a Curio started with
    ``--deploy``, where nobody's run but Curio's own is Curio's."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import reopen
    from utk_curio.backend.app.users.capabilities import runs_as_curio
    from utk_curio.backend.app.users.connection_keys import secret_names
    from utk_curio.backend.extensions import db

    if not run.dataflow_id or not run.node_id:
        return None
    step = run.result_of or run
    try:
        project = db.session.get(Project, run.dataflow_id)
        if project is None or not runs_as_curio(user, project.owner) or secret_names(step.code):
            return None
        code = reopen.as_stored(
            project, run.node_id, step.node_type, what_made(run, language=language)[1], loads=run.loads,
            read=lambda _step, _input, slot: input_value(user, session_token, step, slot),
        )
        if code is None:
            return None
        return project.owner, replace(run, code=code) if step is run else run
    except Exception as e:  # noqa: BLE001 - the run is then the user's own
        print(f"[node_exec] node {run.node_id} could not be told from Curio's: {e.__class__.__name__}", flush=True)
        return None


def _bring_what_it_reads(user, run: NodeRun, access: _InputAccess) -> None:
    """Bring the files the rows of *run*'s inputs name into the account it runs
    as, for someone who only has the dataflow's link
    (:func:`_only_by_its_link`), and for a run on a hosted guest's own copy,
    which reads the results of the dataflow it copies where they are: where
    each account's node code runs as a system account of its own, no other
    account's are opened to theirs, as they are to a member's
    (:func:`_whose_files_it_reads`). The hosted guests share one account, whose
    files are opened to their runs, which run as an account beside it
    (``accounts.visitors``)."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.discovery.application.exec_collections import visitors_run
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    try:
        user_key = exec_user_key(user)
        if not (user_key and access.names and access.kept_on) or media_dirs.account_uid_of(user_key) is None:
            return
        folders = kept.folders_named_by(access.kept_on, access.names, saved=access.saved_inputs)
        came = bool(folders) and _bring_files(
            run, kept.members_keys(_copied_from(user, run.dataflow_id)), user_key, folders,
        )
        if came and visitors_run(user_key, **_visitors_terms(run)):
            media_grants.open_to_a_run([user_key], folders)
    except Exception as e:  # noqa: BLE001 - a run never fails on this lookup
        print(f"[node_exec] the files the inputs of node {run.node_id} name could not be told: "
              f"{e.__class__.__name__}", flush=True)


def _bring_files(run: NodeRun, sources: list, into: str, folders) -> bool:
    """Copy into the account *into* the runs' folders *folders* that the
    accounts *sources* hold, as a copy of a dataflow gets them
    (``carry.bring``), and say whether it could: the runs and the reads of that
    account find there the files the rows name (``sandbox/util/own_files.py``).
    *run*, which reads or made those rows, goes on either way."""
    from utk_curio.backend.app.datasets.install import carry

    try:
        carry.bring(sources, into, [], name=run.node_name or run.node_id or "a node", runs=folders)
        return True
    except Exception as e:  # noqa: BLE001 - the rows still name the files where they are
        print(f"[node_exec] the files the rows of node {run.node_id} name could not be copied: "
              f"{e.__class__.__name__}: {e}", flush=True)
        return False


def _stopped(run: NodeRun) -> bool:
    """Whether *run* was stopped (``NodeRun.stop``). That decides, whatever
    the sandbox replies: a run it could not end, or one that ended by itself
    as the stop came, was stopped all the same."""
    return run.stop is not None and run.stop.is_set()


def _cancelled(run: NodeRun) -> bool:
    """Whether the run on the server that *run* is a step of was cancelled
    (``NodeRun.cancelled``)."""
    return run.cancelled is not None and run.cancelled.is_set()


def _stopped_answer(
    run: NodeRun, input_ref: dict, *, kept_run: _KeptRun | None = None,
    user_key: str | None = None, media_dir: str | None = None,
) -> tuple[dict, int]:
    """The reply of *run*, which was stopped (:func:`_stopped`), and its
    status: ``run_place.stopped_reply``, with no output. A run that was
    stopped is no outcome of its node: no journal, count or error list takes
    it, and what it made is forgotten, its kept session (*kept_run*) and its
    own folder (*media_dir*, of *user_key*'s media folder)."""
    _forget_kept_run(kept_run)
    _forget_run_folder(run, user_key, media_dir)
    return {**run_place.stopped_reply(), 'input': input_ref}, 200


def _execute(user, session_token, run: NodeRun, *, language: str) -> tuple[dict, int]:
    from utk_curio.backend.app.runs import kept

    t0 = time.perf_counter()
    label = _LABELS[language]
    tag = label.lstrip('/')
    # The step whose input decides what is read and whose the output is: the
    # one a browser ran, when this run stores what that made and reads nothing.
    step = run.result_of or run
    if step is not run:
        run = replace(run, input=None, input_slots=None)
    input_ref = parse_input_ref(run.input)
    if _stopped(run):
        # Its turn came after the Stop: it reads and downloads nothing.
        return _stopped_answer(run, input_ref)
    # Told once, of who asked, before the run may become another account's or
    # leave its dataflow below: from here on what the run may send is what it
    # sends. *found* is what servers tell its lookups, never what it sends.
    sends, unsent = sends_runs(user, run)
    if sends != run.may_send:
        run = replace(run, may_send=sends)
        step = run.result_of or run
    found: dict = {}
    from utk_curio.backend.app.execution import link_package_nodes

    answered = link_package_nodes.answer(user, run, language=language)
    if answered is not None:
        return answered, 200
    refused = outputs_data_problem(run.input) or inline_rows_problem(run, language=language)
    if refused:
        return {
            'stdout': [], 'stderr': refused, 'input': input_ref,
            'output': {'path': '', 'dataType': 'str'},
        }, 200
    # A request that may reuse, or one that would store again the rows a browser
    # made before.
    asks = run.reuse_kept or run.result_of
    by_link = _only_by_its_link(user, run.dataflow_id)
    as_curio, access = _as_curio(user, session_token, run, language=language) if by_link else None, None
    if as_curio is not None:
        curio, its_run = as_curio
        access = _input_access(curio, session_token, step, parse_input_ref(step.input))
        if access.kept_run is not None:
            user, by_link, run = curio, False, its_run
            step = run.result_of or run
            access = replace(access, visitor=_Visitor(copy=run.dataflow_id, reason=CURIOS_OUTPUT_REASON))
    if by_link and asks:
        # Before a hosted guest's copy is made, which only a run that computes needs.
        reused = _shown_by_link(user, run, language=language, found=found)
        if reused is not None:
            return reused, 200
    if access is None or by_link:
        access = _input_access(user, session_token, step, parse_input_ref(step.input))
    visitor, saved_inputs, kept_run = access.visitor, access.saved_inputs, access.kept_run
    if _reads_a_foreign_wrapper(session_token, access):
        return {
            'stdout': [], 'stderr': FOREIGN_WRAPPER_MESSAGE, 'input': input_ref,
            'output': {'path': '', 'dataType': 'str'},
        }, 200
    if kept_run is not None and run.loads is not None:
        # A hosted guest's load of a document they changed: kept under the
        # page's text of it, it would open out of date.
        from utk_curio.common.autk_data_compiler import AutkCompileError

        with contextlib.suppress(AutkCompileError):
            step = run = as_compiled_here(run)
    # What a run of an editor the owner invited reads from her store: her
    # packages, which its key holds (:func:`_step_key_of`).
    owners = owners_packages_for(user, run.dataflow_id)
    # One whose key holds what the dataflow's runs kept is answered with it, as
    # a dashboard viewer's step is (:func:`_reused`): a hosted guest's with what
    # their own copy holds, else with what the dataflow it copies does, asked
    # above for a guest whose copy was made just now.
    if asks and kept_run is not None:
        reused = _reused(user, run, access, language=language, owners=owners, found=found)
        if reused is None and not by_link and kept.copied_dataflow(access.kept_on) is not None:
            reused = _shown_by_link(user, run, language=language, made=kept_run.made, found=found)
        if reused is not None:
            return reused, 200
    by_link = by_link and visitor is None
    if step is run and (by_link or kept.copied_dataflow(access.kept_on) is not None):
        _bring_what_it_reads(user, run, access)
    if by_link:
        # What it computes is theirs and of no dataflow: beside its inputs,
        # found above, it reads what any run of theirs does.
        run = replace(run, dataflow_id=None)
        step = run.result_of or run
    if run.stored_as:
        # There are no rows here to store. A run that is not kept, as one below
        # a node that ran before the dataflow's first save, stored them under
        # the caller's sign-in, which may still read them.
        from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts

        held = kept_run is None and sandbox_artifacts.readable({run.stored_as: session_token})
        return {
            'stdout': [], 'stderr': '', 'input': input_ref,
            'output': {'path': run.stored_as if held else '', 'dataType': 'str'},
        }, 200
    # The run's own folder for what it derives (media_dirs.derived_root): a
    # viewer's step's, named by its step; a kept run's, after its kept
    # session; any other run's, after a session made for it alone.
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import kept_media_name
    from utk_curio.common.kept_sessions import new_session_id

    kept_media = run.kept_media or kept_media_name(kept_run.session_id if kept_run is not None else new_session_id())

    body = {
        "code": run.code,
        "file_path": input_ref['path'],
        "nodeType": run.node_type,
        "dataType": input_ref['dataType'],
        "session_id": access.session(session_token),
        # The imports a node's code ran stay the caller's, so an upstream
        # node's `import numpy as np` reaches a downstream one (#158), kept
        # session or not.
        "imports_session": session_token,
        "save_dataset": run.save_output_dataset,
    }
    if run.input_slots:
        body["input_slots"] = list(run.input_slots)
    made_in = kept_run.session_id if kept_run is not None else session_token
    if body["session_id"] != made_in:
        body["output_session"] = made_in
    if saved_inputs and step is run:
        body["saved_paths"] = saved_inputs
    dataset_paths = None
    # What is at the folders and files outside Curio the code names, by path.
    seen = None
    # What servers have of the runs the code loads.
    its_runs = run_servers.Brought()
    collections = None
    exec_secrets = None
    user_key = None
    media_dir = None
    # The dataflow whose runtime journal the run's outcome is recorded in,
    # whose records also say what the outputs it reads were made of: none for
    # what a browser made, whose code here is its rows.
    journal_on = _journal_on(user, run, visitor) if step is run else None
    if language == "python":
        from utk_curio.backend.app.datasets.infrastructure import left_out_files

        endpoint = '/exec'
        dataset_formats: dict = {}
        exec_models: dict = {}
        exec_model_weights: dict = {}
        # The map tiles the code asks for are looked at before anything is
        # downloaded for the run, so one refused for what its code asks has
        # downloaded nothing. They come last. A run whose tiles were brought
        # ahead of it (:func:`with_its_tiles`) has both behind it.
        looked = look_at_tiles(user, session_token, run, access) if run.map_tiles is None else None
        map_tiles = Brought(refused=looked.refused) if looked is not None else run.map_tiles
        # On a pip install, a dataset or model file its package leaves out is
        # downloaded as it resolves, as are the weights a shipped model
        # package's fetch names on their first use, before the sandbox runs
        # the node and its time limit starts. A download that fails ends the
        # run here, with its own error, where the sandbox would only say "not
        # available". A run on the server shows how far each has come on the
        # node, and that they are over once this block ends. The folders and
        # files the code names are looked at after them, as the code is about
        # to start: what a node above wrote is there by then.
        with left_out_files.failures() as unavailable, left_out_files.downloading():
            if map_tiles.refused is None:
                dataset_paths = resolve_dataset_paths(run.code, run.dataflow_id, user, dataset_formats)
                exec_models = resolve_models(run.code, user, run.dataflow_id)
                if exec_models:
                    exec_model_weights = resolve_fetched_weights(run.code, user, run.dataflow_id)
                if looked is not None and not unavailable:
                    map_tiles = looked.bring(lambda: _stopped(run))
                if run.its_runs is not None:
                    its_runs = run.its_runs
                elif map_tiles.refused is None and not unavailable and not _stopped(run):
                    its_runs = bring_its_runs(user, session_token, run, access, unsent=unsent)
            no_tiles = map_tiles.refused is not None
            seen = {} if no_tiles or unavailable else named_paths.look(named_paths.in_code(run.code))
        if _cancelled(run) and server_runs.FUNCTION in run.code:
            return _stopped_answer(run, input_ref, kept_run=kept_run)
        words = [*unavailable.values(), *named_paths.problems(seen)]
        if no_tiles:
            words.append(str(map_tiles.refused))
        if its_runs.refused is not None:
            words.append(its_runs.refused)
        if words and _stopped(run):
            return _stopped_answer(run, input_ref, kept_run=kept_run)
        if words:
            return _unavailable_reply(
                user, run, input_ref, words, started=t0, journal_on=journal_on,
                summary=FILE_NOT_DOWNLOADED if unavailable else TILES_NOT_BROUGHT if no_tiles
                else RUNS_NOT_BROUGHT if its_runs.refused is not None else PATH_NOT_READ,
                reads=_what_it_read(user, run, access.names, owners=owners, journal_on=journal_on,
                                    dataset_ids=list(dataset_paths or {})),
            ), 200
        # Under isolation the sandbox gives each user a persistent work directory,
        # so a node's relative reads and writes land somewhere that belongs to
        # them instead of the launch tree. The storage key, not a name, and only
        # the backend knows it: the sandbox has no notion of who is logged in, and
        # the in-process path ignores it entirely.
        user_key = exec_user_key(user)
        # The dataflow's collections, as its datasets above: for its owner and
        # an editor she invited, those it lists, from her store. The run
        # derives into its own folder, in the account's media folder or in
        # the own folder there of the hosted guest it serves.
        collections, media_dir = resolve_exec_collections(
            run.code, user_key, user=user, dataflow_id=run.dataflow_id, kept=kept_media,
        )
        exec_secrets = resolve_secrets(run.code, user)
        package_modules = resolve_package_modules(run.node_type, user_key, run.dataflow_id, owners=owners)
        document_rules = resolve_document_rules(run.node_type, user_key, run.dataflow_id, owners=owners)
        body.update({
            # A path the code names is given as it is, and is no dataset's id:
            # what the run read (:func:`_what_it_read`) leaves it out.
            "dataset_paths": {**(dataset_paths or {}), **{path: path for path in seen}},
            "dataset_formats": dataset_formats,
            "user_key": user_key,
            "collections": collections,
            "media_dir": media_dir,
            # dev/116: present only when the code names a saved key; the
            # request body is otherwise byte-identical to before.
            **({"secrets": exec_secrets} if exec_secrets else {}),
            # Likewise only when the code runs a model, and only for weights
            # a fetch names, kept under --model-weights-dir: read in place.
            **({"models": exec_models} if exec_models else {}),
            **({"model_weights": exec_model_weights} if exec_model_weights else {}),
            # And only when it asks for the tiles of a photo of map tiles.
            **({"tiles": map_tiles.tiles} if map_tiles.tiles else {}),
            # And only when it loads the runs of a server.
            **({"server_runs": its_runs.handed} if its_runs.handed else {}),
            # And only when the node's package ships modules beside its templates.
            **({"package_modules": package_modules} if package_modules else {}),
            # And only when a function among them takes the node's document.
            **({"document_rules": document_rules} if document_rules is not None else {}),
        })
    else:
        endpoint = '/execJs'
        # The account the run is for, as a Python node's run names it: under
        # fork isolation Node runs as that account's system account, and the
        # node's input is read for it.
        user_key = exec_user_key(user)
        body["user_key"] = user_key
    # And only for an editor's run of the owner's dataflow, her account after
    # his, and for a run whose inputs name files another member's run derived,
    # that member's: whose node libraries and files an isolated run reads.
    body.update(library_keys_of(owners, _whose_files_it_reads(user, user_key, run, access) if step is run else ()))
    # A hosted guest's run, in either language, whoever it serves, is marked
    # theirs, for the sandbox to run as the hosted guests' own system account.
    # A step of an example's own dashboard is Curio's, and is not.
    body.update(visitor_field(exec_user_key(user), **_visitors_terms(run)))
    if run.stop is not None:
        # What the sandbox ends the run by (/stop), for a run that has a stop.
        body["stop_key"] = run.stop.key
    # What the output is kept by, told before the code runs: a file that
    # changes while it runs is new the next time.
    datasets = None
    if kept_run is not None:
        try:
            datasets = kept.datasets_read(
                what_made(run, language=language)[1].code, kept_run.kept_on, user, paths=dataset_paths, seen=seen,
                runs=its_runs.stamps,
            )
        except Exception as e:  # noqa: BLE001 - the run goes on, and its output is not kept
            print(f"[node_exec] what node {run.node_id} reads could not be told: {e.__class__.__name__}", flush=True)
    t1 = time.perf_counter()
    # The gauge wraps only the sandbox round trip, which is where a node
    # actually spends its time. Counting the surrounding parse and JSON work
    # would report nodes as "running" that are really just being serialised.
    # The round trip includes a wait for the node's place in the sandbox, which
    # the timeout does not count: the sandbox keeps the connection busy until
    # the node runs (#889).
    #
    # A run stopped before its request goes is never sent, and a stop that comes
    # later reaches the sandbox (RunStop.in_the_sandbox).
    response = None
    sending = run.stop.in_the_sandbox() if run.stop is not None else contextlib.nullcontext(True)
    with sending as goes:
        if goes:
            with _monitor_counters.in_flight():
                try:
                    response = sandbox_request(
                        'post', endpoint,
                        label=label, timeout=run.timeout_s or SANDBOX_EXEC_TIMEOUT,
                        data=json.dumps(body),
                        headers={"Content-Type": "application/json"},
                    )
                except Exception:
                    if not _stopped(run):
                        _forget_run_folder(run, user_key, media_dir)
                        raise
                except BaseException:
                    _forget_run_folder(run, user_key, media_dir)
                    raise
    if _stopped(run):
        # Whatever the sandbox answered, or failed to: a run that ended by
        # itself as the stop came is stopped too.
        return _stopped_answer(run, input_ref, kept_run=kept_run, user_key=user_key, media_dir=media_dir)
    t2 = time.perf_counter()
    # What the run returns, without the keys it was handed or any of the
    # dataflow's members', whole, before anything cuts it.
    sent_keys = sink_keys.keys(dataflow=run.dataflow_id, accounts=(sink_keys.account_of(user),), also=exec_secrets)

    try:
        response_json = sent_keys(response.json())
    except Exception as e:
        print(f"[{tag}] sandbox {endpoint} returned non-JSON: "
              f"status={response.status_code} "
              f"body={sent_keys(response.text)[:500]!r}", flush=True)
        _forget_kept_run(kept_run)
        _forget_run_folder(run, user_key, media_dir)
        return {
            'stdout': '',
            'stderr': sent_keys(f'Sandbox error: {e}'),
            'input': input_ref,
            'output': {}
        }, 500
    if response_json.get('error'):
        # The sandbox failed the run itself, after its status had gone out (#889).
        print(f"[{tag}] sandbox {endpoint} failed: "
              f"{response_json['error']}: {response_json.get('message')}", flush=True)
        _forget_kept_run(kept_run)
        _forget_run_folder(run, user_key, media_dir)
        return {
            'stdout': '',
            'stderr': f"Sandbox error: {response_json['error']}: {response_json.get('message')}",
            'input': input_ref,
            'output': {}
        }, 500

    stdout = response_json['stdout']
    stderr = response_json['stderr']
    output = response_json['output']
    # The sandbox refused the run before any of the node's code ran. The page
    # reads why on its stderr, as for a failed run, but it is no outcome of
    # the node's: neither its journal, the error list nor the monitor's
    # counts of runs take it, and the sandbox recorded why.
    sandbox_refused = bool(response_json.get(run_place.REFUSED))
    if not (isinstance(output, dict) and output.get("path")):
        # No output: no row names what the run derived.
        _forget_run_folder(run, user_key, media_dir)
    # What the run read, which decides who else reads what it printed. A run
    # handed a saved key of its runner's read what only they may: not known.
    run_reads = None if exec_secrets else _what_it_read(
        user, run, access.names, owners=owners, journal_on=journal_on,
        dataset_ids=list(dataset_paths or {}), collection_ids=list(collections or {}),
    )
    if kept_run is not None:
        _keep_run_output(
            user, run, kept_run, output, language=language,
            used_keys=bool(exec_secrets), datasets=datasets,
            names=access.names, saved=saved_inputs, media_dir=media_dir, owners=owners,
            # What a browser made rests on what its own code loads too, which
            # nothing here knows.
            reads=run_reads if step is run else None,
        )

    t3 = time.perf_counter()
    print(
        f"[backend {label}] parse={t1-t0:.3f}s"
        f"  sandbox_rtt={t2-t1:.3f}s"
        f"  json={t3-t2:.3f}s"
        f"  total={t3-t0:.3f}s"
        f"  node={run.node_type}",
        flush=True,
    )

    installed_dataset, dataset_diagnostic = _install_output(user, run, visitor, output, tag=tag, made_in=made_in)

    if not sandbox_refused:
        record_runtime_outcome(
            user,
            node_id=run.node_id,
            dataflow_id=journal_on,
            code=run.code, stdout=stdout, stderr=stderr, output=output,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            reads=run_reads, secrets=exec_secrets,
        )

    # Deliberately a SIBLING of the journal call, not a line inside it:
    # record_runtime_outcome returns early whenever node/dataflow/user is
    # missing, which is every execution from an unsaved canvas. Counters placed
    # in there would silently under-count exactly the runs a new user makes.
    # A run the sandbox refused ran none of the node's code: it is no run of
    # the node's language to count, and no failure of one.
    if not sandbox_refused:
        ok = bool(isinstance(output, dict) and output.get("path"))
        ran_ms = (time.perf_counter() - t0) * 1000.0
        _monitor_counters.record_execution(
            language=language,
            node_type=run.node_type,
            ok=ok,
            duration_ms=ran_ms,
        )
        # The same run in the Usage tab's history, kept across restarts.
        _monitor_usage.record(f"node.{language}", ms=ran_ms, failed=not ok)
    if not sandbox_refused and not (isinstance(output, dict) and output.get("path")):
        # Same canonical predicate as above: an EMPTY output path. A non-empty
        # stderr is NOT the predicate, because benign warnings land there too
        # and logging those as errors would bury the real ones.
        _monitor_errors.record(
            "node",
            summary=_monitor_errors.summarise_traceback(stderr) or "Node execution failed",
            detail=str(stderr or ""),
            context={"nodeType": run.node_type, "language": language},
        )

    reply = {
        'stdout': stdout,
        'stderr': stderr,
        'input': input_ref,
        'output': output,
        'installedDataset': installed_dataset,
        'datasetDiagnostic': dataset_diagnostic,
        # For a step of a run on the server, which keeps it with the step
        # (``runs/service.py``); a Play's page is never sent it (:func:`for_the_page`).
        'reads': run_reads,
    }
    if language == "python":
        reply['missingModule'] = _missing_module(
            user, output, stderr, dataflow_id=run.dataflow_id, owners=owners,
        )
    return reply, 200


#: What the error list says of a run that ends before its code runs
#: (:func:`_unavailable_reply`).
FILE_NOT_DOWNLOADED = "A file Curio downloads on first use could not be downloaded"
TILES_NOT_BROUGHT = "A node did not get the map tiles its code asks for"
RUNS_NOT_BROUGHT = "A node did not get the runs its code asks a server for"
PATH_NOT_READ = "A node names a folder or a file that Curio could not read"


def _unavailable_reply(
    user, run: NodeRun, input_ref: dict, words: list[str], *, started: float, journal_on: str | None,
    summary: str, reads=None,
) -> dict:
    """The reply of a Python run whose code reads what could not be
    downloaded for it: a file Curio downloads on first use, which the pip
    package leaves out, the weights a model package's ``fetch`` names,
    map tiles (:func:`look_at_tiles`) or a server's runs
    (:func:`bring_its_runs`). Or one whose code names a folder or a file outside
    Curio that cannot be read (``named_paths.problems``). A failed
    run whose error is *words*, the download's own or the look's, recorded as a
    failed run is, in the runtime journal of
    *journal_on* (:func:`_journal_on`), with what it read (*reads*), and in the
    error list as *summary*. The sandbox is not asked to run code that would
    fail at that read."""
    stderr = "\n\n".join(words)
    output = {'path': '', 'dataType': 'str'}
    duration_ms = (time.perf_counter() - started) * 1000.0
    record_runtime_outcome(
        user, node_id=run.node_id, dataflow_id=journal_on,
        code=run.code, stdout=[], stderr=stderr, output=output, duration_ms=duration_ms,
        reads=reads,
    )
    _monitor_counters.record_execution(
        language="python", node_type=run.node_type, ok=False, duration_ms=duration_ms,
    )
    _monitor_usage.record("node.python", ms=duration_ms, failed=True)
    _monitor_errors.record(
        "node",
        summary=summary,
        detail=stderr,
        context={"nodeType": run.node_type, "language": "python"},
    )
    return {
        'stdout': [],
        'stderr': stderr,
        'input': input_ref,
        'output': output,
        'installedDataset': None,
        'datasetDiagnostic': None,
        'missingModule': None,
        'reads': reads,
    }


def _missing_module(user, output, stderr, *, dataflow_id=None, owners=None):
    """Which library the run was missing, when that is why it failed (#299).

    Gated on the canonical failure contract - an EMPTY output path, not a
    non-empty stderr, because warnings land in stderr too. `detect` never
    raises: a diagnostic that turned one failure into two would be worse than
    none, and the traceback is reported either way.

    A module a package ships is read as the run of *user* on *dataflow_id*
    gets its modules (*owners*: :func:`owners_packages_for`), and is answered
    with the package, never an install. When that package is one to add or to
    update and *user* may not install packages, ``detail`` says why, as an
    install refusal does for a library (#309).
    """
    if not (isinstance(output, dict) and not output.get('path')):
        return None
    from utk_curio.backend.app.packages.application import missing_import
    from utk_curio.backend.app.users.capabilities import library_install_refusal, package_install_refusal

    missing_module = missing_import.detect(
        stderr, user_key=exec_user_key(user), project_id=dataflow_id, owners=owners,
    )
    if missing_module and missing_module.get("reason") in (
        missing_import.PACKAGE_NOT_ADDED, missing_import.PACKAGE_UPDATE,
    ):
        # Never point at an add or an update the package routes would refuse.
        refusal = package_install_refusal(user)
        if refusal:
            missing_module = {**missing_module, "detail": refusal}
    # Never offer an install the libraries route would refuse (#309).
    refusal = library_install_refusal(user)
    if missing_module and missing_module.get("installable") and refusal:
        missing_module = {
            **missing_module,
            "installable": False,
            "reason": "install-disabled",
            "detail": refusal,
        }
    return missing_module
