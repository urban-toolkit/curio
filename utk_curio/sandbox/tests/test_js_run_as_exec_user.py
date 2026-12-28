"""A JavaScript node's Node runs as the system account of the account its run is for, as an isolated Python child does.

``worker.run_js_script`` starts Node through the exec wrapper of
``isolation/seccomp_filter.py``. Node switches exactly when an isolated
Python child does: under ``CURIO_ISOLATION=fork``, with ``CURIO_EXEC_USER``
naming an account and a sandbox that can switch accounts. ``/execJs`` names
the account a run is for, and the wrapper drops Node to that account's
system account (``isolation/accounts.py``) in the child's order before its
exec (``PR_SET_NO_NEW_PRIVS``, the filter, then groups, gid and uid), and execs
Node only once all three ids are that account's and its groups are the
execution account's and those of the accounts whose files the run reads;
where that fails, or the run names no account, Node never starts. Its HOME
and TMPDIR are a folder of the run's own, 0700 and the account's, which
holds DuckDB's extensions as links into Curio's copy and ends with the run.

These run in the unit (sandbox) job, started by the system's first account
in the CI image, which carries ``curio-exec``. A fixture sets the two
variables, runs Node for the account ``41``, and gives each run a folder
that account's system account owns, under folders it can traverse, as
``test_isolation_linux.py``'s ``isolated_dropped`` does. The kill-at-return
scenarios of ``test_js_run_kills_at_return.py`` run again here, with Node as
that system account: the owner rule holds whoever Node runs as. That file
stays as it is.
"""

import functools
import inspect
import json
import os
import stat
import sys
import types

import pytest

from utk_curio.sandbox.tests import test_js_run_kills_at_return as kills

#: Created by the Dockerfile. Only exists inside the image.
EXEC_USER = "curio-exec"

#: The account the runs here are for, by its storage key, and its system
#: account (``accounts.uid_of``), whose group is the same number.
ACCOUNT_KEY = "41"
ACCOUNT_UID = 2_000_041

#: An account that invited :data:`ACCOUNT_KEY` to edit, and her system account.
EDITOR_KEY = "42"
EDITOR_UID = 2_000_042

#: An account no host has.
MISSING_ACCOUNT = "curio-exec-no-such-account"

#: ``(uid_t) -1``, which names no one: the kernel refuses setgid and setuid
#: to it with EINVAL.
REFUSED_ID = 4294967295

#: Node code that returns the lines of its ``/proc/self/status``, by name.
_READS_ITS_STATUS = r"""
const fs = await import('node:fs');
const status = {};
for (const line of fs.readFileSync('/proc/self/status', 'utf8').split('\n')) {
  const at = line.indexOf(':');
  if (at > 0) status[line.slice(0, at)] = line.slice(at + 1).trim();
}
return status;
"""

#: Node code that returns its HOME and TMPDIR, the mode and owner of the folder
#: HOME names, and what it holds where duckdb-wasm looks for DuckDB's
#: extensions: each file there, by its path under that folder, with the file a
#: link there resolves to, or null for a file that is no link. It makes and
#: removes a folder in TMPDIR, as a node that writes its own files does.
_READS_ITS_HOME = r"""
const fs = await import('node:fs');
const os = await import('node:os');
const path = await import('node:path');
const home = os.homedir();
const info = fs.statSync(home);
const looks = path.join(home, '.duckdb', 'extensions', 'extensions.duckdb.org');
const extensions = {};
if (fs.existsSync(looks)) {
  for (const name of fs.readdirSync(looks, { recursive: true }).map(String)) {
    const at = path.join(looks, name);
    if (!fs.statSync(at).isFile()) continue;
    extensions[name.split(path.sep).join('/')] = fs.lstatSync(at).isSymbolicLink() ? fs.realpathSync(at) : null;
  }
}
fs.rmSync(fs.mkdtempSync(path.join(os.tmpdir(), 'written-by-the-node-')), { recursive: true });
return {
  home, tmp: os.tmpdir(), HOME: process.env.HOME ?? null, TMPDIR: process.env.TMPDIR ?? null,
  mode: info.mode & 0o777, uid: info.uid, extensions,
};
"""


#: Node code that writes the lines of its ``/proc/self/status``, by name, as
#: JSON, to the file ``__AT__`` names.
_WRITES_ITS_STATUS = r"""
const fs = await import('node:fs');
const status = {};
for (const line of fs.readFileSync('/proc/self/status', 'utf8').split('\n')) {
  const at = line.indexOf(':');
  if (at > 0) status[line.slice(0, at)] = line.slice(at + 1).trim();
}
fs.writeFileSync(__AT__, JSON.stringify(status));
return 1;
"""

#: Node code that writes, as JSON, to the file ``__AT__`` names: its USER and
#: LOGNAME, the modes of a folder and of a file it makes in its TMPDIR, and
#: the limit on its processes, soft and hard, from ``/proc/self/limits``.
_WRITES_HOW_IT_LIVES = r"""
const fs = await import('node:fs');
const os = await import('node:os');
const path = await import('node:path');
const folder = path.join(os.tmpdir(), 'made-by-the-node');
fs.mkdirSync(folder);
const file = path.join(folder, 'made.txt');
fs.writeFileSync(file, 'made');
const limit = fs.readFileSync('/proc/self/limits', 'utf8').split('\n').find((line) => line.startsWith('Max processes'));
fs.writeFileSync(__AT__, JSON.stringify({
  USER: process.env.USER ?? null, LOGNAME: process.env.LOGNAME ?? null,
  folder: fs.statSync(folder).mode & 0o777, file: fs.statSync(file).mode & 0o777,
  processes: limit ? limit.trim().split(/\s+/).slice(2, 4) : null,
}));
return 1;
"""


@pytest.fixture
def as_the_account(tmp_path_factory, monkeypatch):
    """Node run as the sandbox runs it under fork isolation with an execution
    user, for the account :data:`ACCOUNT_KEY` (``worker.run_js_script`` is
    given its key; *real_run* is the function itself), with a folder that
    account's system account owns for its working directory, where the
    scenarios write their records, and *drop*, a folder every account may
    write in. The folders above them gain execute for everyone where they
    lack it, so the account reaches its own without listing any of them.
    Fails, never skips, where it cannot run so: the unit job's image runs
    it."""
    import pwd

    if not sys.platform.startswith("linux"):
        pytest.fail("Node drops to the execution account only on Linux")
    if os.getuid() != 0:
        pytest.fail("dropping to the execution account requires a root sandbox")
    try:
        account = pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account does not exist on this host")

    root = tmp_path_factory.mktemp("js-as-the-account", numbered=True)
    current = root
    while str(current) != os.path.dirname(str(current)):
        mode = stat.S_IMODE(os.stat(current).st_mode)
        if not mode & stat.S_IXOTH:
            os.chmod(current, mode | 0o011)
        current = current.parent
    work = root / "work"
    work.mkdir()
    os.chown(work, ACCOUNT_UID, ACCOUNT_UID)
    os.chmod(work, 0o700)
    drop = root / "drop"
    drop.mkdir()
    os.chmod(drop, 0o1777)

    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(root))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(root / "data"))
    from utk_curio.sandbox.app import worker

    real_run = worker.run_js_script
    monkeypatch.setattr(worker, "run_js_script", functools.partial(real_run, user_key=ACCOUNT_KEY))
    return types.SimpleNamespace(account=account, work=work, drop=drop, real_run=real_run)


def _posted(code, node_type, **account):
    """The sandbox's reply to *code* posted to ``/execJs`` as the backend
    posts a JavaScript node's run, with *account*'s ``user_key`` and
    ``library_keys``."""
    from utk_curio.sandbox.app import app

    response = app.test_client().post("/execJs", json={
        "code": code, "file_path": "", "nodeType": node_type, "dataType": "", "save_dataset": False, **account,
    })
    try:
        return response.get_json()
    finally:
        response.close()


def _ran(code, cwd, node_type):
    """Run *code* as a JavaScript node, as ``execute_js_code`` does, and return
    ``(value, stderr)``: the value it returned, or None when the run gave no
    result, and its stderr lines."""
    run = kills._Run(code, cwd, node_type)
    assert run.ended_within(kills.WAIT), f"the run has not returned {kills.WAIT} s after it started"
    result, _logs, stderr = run.result()
    if result is None:
        return None, stderr
    outcome = json.loads(result)
    assert outcome["success"], outcome
    return outcome["value"], stderr


def _writes_then_returns(marker):
    """Node code whose first act is to write *marker*: a Node that started
    leaves it, with its uid."""
    return (
        "const fs = await import('node:fs');\n"
        f"fs.writeFileSync({json.dumps(str(marker))}, String(process.getuid()));\n"
        "return 1;\n"
    )


def test_node_runs_as_its_accounts_own_system_account(as_the_account):
    """All four of Node's uids are the system account's of the account the
    run is for and all four gids its group's, its one supplementary group is
    the execution account's, it holds no effective, permitted or ambient
    capability, and nothing it runs can gain privileges. Node's
    ``process.getgroups()`` always adds the effective gid, so the groups are
    read from ``/proc/self/status``."""
    status, stderr = _ran(_READS_ITS_STATUS, as_the_account.work, "READS_ITS_IDS")
    assert status is not None, "\n".join(stderr)
    assert status["Uid"].split() == [str(ACCOUNT_UID)] * 4, (
        f"Node ran with the uids {status['Uid'].split()}, not the system account {ACCOUNT_UID} of {ACCOUNT_KEY}"
    )
    assert status["Gid"].split() == [str(ACCOUNT_UID)] * 4, (
        f"Node ran with the gids {status['Gid'].split()}, not the system account {ACCOUNT_UID} of {ACCOUNT_KEY}"
    )
    assert status["Groups"].split() == [str(as_the_account.account.pw_gid)], (
        f"Node's supplementary groups are {status['Groups']!r}, not {EXEC_USER}'s group alone"
    )
    for name in ("CapEff", "CapPrm", "CapAmb"):
        assert int(status[name], 16) == 0, f"Node holds capabilities: {name} {status[name]}"
    assert status["NoNewPrivs"] == "1", "nothing Node runs is kept from gaining privileges"


def test_a_javascript_node_runs_as_the_system_account_its_request_names(as_the_account, monkeypatch):
    """``/execJs`` takes the account a run is for as ``/exec`` takes it: Node
    runs as that account's own system account, all four uids and gids, with
    the execution account's group and the group of each account whose files
    the run reads by name (``library_keys``: here an invited editor's run of
    the owner's dataflow), and no other group."""
    from utk_curio.sandbox.app import worker

    monkeypatch.setattr(worker, "run_js_script", as_the_account.real_run)
    seen = as_the_account.drop / "status.json"
    reply = _posted(_WRITES_ITS_STATUS.replace("__AT__", json.dumps(str(seen))), "READS_ITS_IDS_FROM_ITS_REQUEST",
                    user_key=EDITOR_KEY, library_keys=[ACCOUNT_KEY])
    assert seen.exists(), f"Node did not run: {reply}"
    status = json.loads(seen.read_text())
    assert status["Uid"].split() == [str(EDITOR_UID)] * 4, (
        f"Node ran with the uids {status['Uid'].split()}, not the system account {EDITOR_UID} of {EDITOR_KEY}"
    )
    assert status["Gid"].split() == [str(EDITOR_UID)] * 4, f"Node ran with the gids {status['Gid'].split()}"
    assert sorted(status["Groups"].split(), key=int) == sorted(
        [str(as_the_account.account.pw_gid), str(ACCOUNT_UID)], key=int,
    ), f"Node's groups are {status['Groups']!r}"


def test_a_javascript_run_that_names_no_account_is_refused_before_node_starts(as_the_account, monkeypatch):
    """Where each account runs as a system account of its own, a JavaScript
    run whose request names no account does not start Node, and says so in
    the words a Python node's run says it: Node never runs for no account."""
    from utk_curio.sandbox.app import worker

    monkeypatch.setattr(worker, "run_js_script", as_the_account.real_run)
    marker = as_the_account.drop / "node-started"
    reply = _posted(_writes_then_returns(marker), "WITH_NO_ACCOUNT")
    assert not marker.exists(), f"Node started, as uid {marker.read_text()}, for a run that names no account"
    from utk_curio.sandbox.isolation import runner

    assert reply["stderr"] == runner.NO_ACCOUNT_WORDS, reply


def test_node_lives_as_an_isolated_child_of_its_account_does(as_the_account, monkeypatch):
    """Node is given the USER and LOGNAME of the system account it runs as,
    makes its folders and files under the mask an isolated child of that
    account makes them under, 0700 and 0600, and may start as many
    processes as that account's runs share, ``CURIO_EXEC_NPROC``, the limit
    an isolated child of it runs under."""
    from utk_curio.sandbox.app import worker

    monkeypatch.setattr(worker, "run_js_script", as_the_account.real_run)
    monkeypatch.setenv("CURIO_EXEC_NPROC", "1234")
    seen = as_the_account.drop / "lives.json"
    reply = _posted(_WRITES_HOW_IT_LIVES.replace("__AT__", json.dumps(str(seen))), "SAYS_HOW_IT_LIVES",
                    user_key=ACCOUNT_KEY)
    assert seen.exists(), f"Node did not run: {reply}"
    assert json.loads(seen.read_text()) == {
        "USER": f"curio-{ACCOUNT_UID}", "LOGNAME": f"curio-{ACCOUNT_UID}", "folder": 0o700, "file": 0o600,
        "processes": ["1234", "1234"],
    }


def test_home_and_tmpdir_are_a_folder_of_the_runs_own_that_ends_with_it(as_the_account):
    """HOME and TMPDIR name one folder, the run's own: 0700, the system
    account's of the account the run is for, and gone once the run has
    ended, so no other run's files are in it and nothing of it outlives the
    run. It holds, where duckdb-wasm's Node worker looks, a link to each of
    Curio's DuckDB extensions, so a node finds them as the sandbox's own
    Node does and downloads nothing."""
    from utk_curio.sandbox.util import node_runtime

    copy = node_runtime.duckdb_extensions_dir()
    vendored = {
        path.relative_to(copy).as_posix(): os.path.realpath(path) for path in sorted(copy.rglob("*.wasm"))
    }
    assert vendored, f"Curio's copy of DuckDB's extensions at {copy} holds none, so this proves nothing"
    folders = []
    for run in ("FIRST", "SECOND"):
        seen, stderr = _ran(_READS_ITS_HOME, as_the_account.work, f"READS_ITS_HOME_{run}")
        assert seen is not None, "\n".join(stderr)
        assert seen["home"] == seen["tmp"] == seen["HOME"] == seen["TMPDIR"], (
            f"HOME and TMPDIR are not one folder of the run's own: {seen}"
        )
        assert (seen["mode"], seen["uid"]) == (0o700, ACCOUNT_UID), (
            f"the run's folder {seen['home']} is 0o{seen['mode']:03o}, owned by uid {seen['uid']}, "
            f"not 0o700 and the system account {ACCOUNT_UID}'s"
        )
        assert seen["extensions"] == vendored, (
            f"where duckdb-wasm looks, the run's folder holds {seen['extensions']}, "
            f"not a link to each of Curio's extensions {vendored}"
        )
        assert not os.path.exists(seen["home"]), f"the run's folder {seen['home']} outlived the run"
        folders.append(seen["home"])
    assert folders[0] != folders[1], f"two runs had the same folder: {folders[0]}"


def test_a_missing_account_stops_the_run_before_node_starts(as_the_account, monkeypatch):
    """As the zygote does not start for an execution user that does not exist,
    a JavaScript run does not start Node, and says why, naming the account.
    Node never runs as the sandbox in its place."""
    monkeypatch.setenv("CURIO_EXEC_USER", MISSING_ACCOUNT)
    marker = as_the_account.work / "node-started"
    value, stderr = _ran(_writes_then_returns(marker), as_the_account.work, "WITH_A_MISSING_ACCOUNT")
    assert not marker.exists(), (
        f"Node started, as uid {marker.read_text()}, although the account {MISSING_ACCOUNT} does not exist"
    )
    assert value is None, f"the run gave a result: {value}"
    assert any(MISSING_ACCOUNT in line for line in stderr), f"the run did not say which account is missing: {stderr}"


def test_a_uid_the_kernel_refuses_stops_the_run_before_node_starts(as_the_account, monkeypatch):
    """Ids the kernel refuses, here a system account whose ids are
    ``(uid_t) -1``, are outside the accounts' range too: the run stops
    before Node's wrapper starts, with one line that names the id, so Node
    never starts and never runs as the sandbox's account in the account's
    place (``accounts.uid_of`` is made here to give that id). The wrapper's
    own refusal of such a drop, exit 1 and one line, is
    ``test_pyseccomp_import.py``'s."""
    from utk_curio.sandbox.isolation import accounts

    real = accounts.uid_of
    monkeypatch.setattr(accounts, "uid_of", lambda key: REFUSED_ID if key == ACCOUNT_KEY else real(key))
    marker = as_the_account.work / "node-started"
    value, stderr = _ran(_writes_then_returns(marker), as_the_account.work, "WITH_A_REFUSED_UID")
    assert not marker.exists(), (
        f"Node started, as uid {marker.read_text()}, although the kernel refuses the account's ids"
    )
    assert value is None, f"the run gave a result: {value}"
    assert len(stderr) == 1 and str(REFUSED_ID) in stderr[0], (
        f"the run did not say in one line which id it could not start Node as: {stderr}"
    )


@pytest.mark.parametrize("given", ["outside the range", "the execution account's",
                                   "the execution account's, of the range"])
def test_node_never_starts_as_ids_the_zygote_would_refuse_a_run(as_the_account, monkeypatch, given):
    """The ids a JavaScript run is given are checked as the zygote checks a
    run's (``accounts.refusal``): a uid the kernel takes, but outside the
    accounts' range, or the execution account's own, starts no Node, and
    the run says why in one line that names the uid. Node's run gets them
    from ``accounts.uid_of``, made here to give them for the account. The
    execution account's own uid is outside the range too, so its last case
    has the system report the execution account with the uid of the account
    the run is for (``pwd.getpwnam``), one of the range, which only the
    check that the uid is not the execution account's refuses."""
    import pwd

    from utk_curio.sandbox.isolation import accounts

    uid = 4242 if given == "outside the range" else as_the_account.account.pw_uid
    if given == "the execution account's, of the range":
        uid = ACCOUNT_UID
        execution = as_the_account.account
        reported = pwd.struct_passwd((execution.pw_name, execution.pw_passwd, uid, execution.pw_gid,
                                      execution.pw_gecos, execution.pw_dir, execution.pw_shell))
        real_entry = pwd.getpwnam
        monkeypatch.setattr(pwd, "getpwnam", lambda name: reported if name == EXEC_USER else real_entry(name))
    real = accounts.uid_of
    monkeypatch.setattr(accounts, "uid_of", lambda key: uid if key == ACCOUNT_KEY else real(key))
    marker = as_the_account.drop / "node-started"
    value, stderr = _ran(_writes_then_returns(marker), as_the_account.drop, "WITH_IDS_THE_ZYGOTE_REFUSES")
    assert not marker.exists(), (
        f"Node started, as uid {marker.read_text()}, with ids the zygote would refuse a run"
    )
    assert value is None, f"the run gave a result: {value}"
    assert len(stderr) == 1 and str(uid) in stderr[0], (
        f"the run did not say in one line which uid it would not start Node as: {stderr}"
    )
    if given == "the execution account's, of the range":
        assert f"the run's uid {uid} is the execution account's" in stderr[0], (
            f"the run did not say the uid is the execution account's: {stderr}"
        )


@pytest.mark.parametrize("isolation, user", [("off", EXEC_USER), ("fork", None)],
                         ids=["isolation off", "no execution user"])
def test_node_stays_the_sandboxs_account_where_an_isolated_child_would(isolation, user, as_the_account,
                                                                       monkeypatch):
    """Node drops only when an isolated child would: not with isolation off,
    the in-process CI stacks' case, whose launcher names the account all the
    same, and not without an execution user. There it runs as the sandbox
    does, here root."""
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    if user is None:
        monkeypatch.delenv("CURIO_EXEC_USER", raising=False)
    else:
        monkeypatch.setenv("CURIO_EXEC_USER", user)
    status, stderr = _ran(_READS_ITS_STATUS, as_the_account.work, f"STAYS_WITH_ISOLATION_{isolation.upper()}")
    assert status is not None, "\n".join(stderr)
    assert status["Uid"].split() == ["0"] * 4, f"Node dropped to the uids {status['Uid'].split()}"


def test_the_shared_thread_budget_counts_the_node_slots(monkeypatch):
    """Each isolated child's ``RLIMIT_NPROC`` counts every thread of its
    account's system account, and Node runs as that account under the same
    limit, so Node's threads count against it too, as do those of each
    read's child, in a read slot or in a place where a large raster is made
    ready for map tiles: beside four read slots there are two, one for
    accounts and one for visitors; and those of each call of a package's
    tool, which has three places there, two for accounts and one for hosted
    guests. The budget an account's runs share is 256 for each isolated slot,
    for each Node slot, for each read slot and for each of those places: each
    child keeps its 256, and no thread count changes."""
    from utk_curio.sandbox.isolation import runner, supervisor

    monkeypatch.delenv("CURIO_EXEC_NPROC", raising=False)
    monkeypatch.setenv("CURIO_EXEC_PARALLELISM", "3")
    monkeypatch.setenv("CURIO_JS_PARALLELISM", "5")
    monkeypatch.setenv("CURIO_READ_PARALLELISM", "4")
    config = runner.IsolationConfig.from_environment()
    assert config.parallelism == 3
    assert config.limits["nproc"] == supervisor.DEFAULT_LIMITS["nproc"] * (3 + 5 + 4 + 2 + 3), (
        f"the shared thread budget is {config.limits['nproc']}, not 256 for each of the 3 isolated slots, "
        f"the 5 Node slots, the 4 read slots, the 2 places for map tiles and the 3 for tools, whose threads "
        f"all count against it"
    )


#: The scenarios of ``test_js_run_kills_at_return.py``, run here with Node as
#: the system account of the account the run is for, each by its own code.
KILL_SCENARIOS = (
    "test_every_process_a_javascript_node_starts_ends_when_it_returns",
    "test_a_process_holding_a_javascript_nodes_output_ends_when_the_node_returns",
    "test_every_process_a_javascript_node_starts_ends_when_it_throws",
    "test_every_process_a_javascript_node_starts_ends_when_it_times_out",
    "test_every_process_a_javascript_node_starts_ends_when_it_returns_without_the_runs_mark",
    "test_no_process_a_javascript_node_starts_can_leave_nodes_process_group",
    "test_a_detached_child_of_a_javascript_node_starts_in_nodes_process_group",
)


@pytest.mark.parametrize("scenario", KILL_SCENARIOS)
def test_every_process_a_javascript_node_starts_ends_with_it_as_its_accounts_system_account(scenario, as_the_account,
                                                                                           monkeypatch):
    # Owner rule, 11-07: every process a node starts ends when the node returns. Never weaken, skip or remove these tests.
    """Each scenario of ``test_js_run_kills_at_return.py``, run by its own code
    with Node as the system account of the account the run is for: what Node
    starts is that account's too, none can leave Node's process group, and
    the run still kills it all when Node ends."""
    record = kills._Record(as_the_account.work / "started.json")
    given = {"record": record, "tmp_path": as_the_account.work, "monkeypatch": monkeypatch}
    scenario_test = getattr(kills, scenario)
    try:
        scenario_test(**{name: given[name] for name in inspect.signature(scenario_test).parameters})
    finally:
        record.kill_the_rest()


#: The system account every hosted guest's run runs as (``accounts.VISITORS``),
#: and the shared guest account's, whose group its runs hold.
HOSTED_GUESTS = 18_777_216
GUEST_ACCOUNT = 2_000_000


@pytest.fixture
def as_hosted_guests(as_the_account, monkeypatch):
    """:func:`as_the_account`, with Node run for a hosted guest: a run of the
    shared guest account that the backend marks theirs (``visitor``), in a
    folder the hosted guests' account owns."""
    from utk_curio.sandbox.app import worker

    os.chown(as_the_account.work, HOSTED_GUESTS, HOSTED_GUESTS)
    monkeypatch.setattr(
        worker, "run_js_script", functools.partial(as_the_account.real_run, user_key="guest", visitor=True),
    )
    return as_the_account


def test_a_hosted_guests_node_runs_as_the_hosted_guests_system_account(as_hosted_guests):
    status, stderr = _ran(_READS_ITS_STATUS, as_hosted_guests.work, "READS_A_HOSTED_GUESTS_IDS")
    assert status is not None, "\n".join(stderr)
    assert status["Uid"].split() == [str(HOSTED_GUESTS)] * 4, status["Uid"]
    assert status["Gid"].split() == [str(HOSTED_GUESTS)] * 4, status["Gid"]
    assert sorted(status["Groups"].split(), key=int) == sorted(
        [str(as_hosted_guests.account.pw_gid), str(GUEST_ACCOUNT)], key=int,
    ), status["Groups"]


@pytest.mark.parametrize("scenario", KILL_SCENARIOS)
def test_every_process_a_javascript_node_starts_ends_with_it_as_the_hosted_guests_system_account(
    scenario, as_hosted_guests, monkeypatch,
):
    # Owner rule, 11-07: every process a node starts ends when the node returns. Never weaken, skip or remove these tests.
    """Each scenario of ``test_js_run_kills_at_return.py``, run by its own code
    with Node as the hosted guests' system account, for a hosted guest's run:
    what Node starts is that account's too, none can leave Node's process
    group, and the run still kills it all when Node ends."""
    record = kills._Record(as_hosted_guests.work / "started.json")
    given = {"record": record, "tmp_path": as_hosted_guests.work, "monkeypatch": monkeypatch}
    scenario_test = getattr(kills, scenario)
    try:
        scenario_test(**{name: given[name] for name in inspect.signature(scenario_test).parameters})
    finally:
        record.kill_the_rest()
