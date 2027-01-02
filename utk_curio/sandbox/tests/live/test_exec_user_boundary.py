"""The isolation boundary, asserted against a live stack with an execution user.

Every other isolation test runs its children as **root**, and root ignores mode
bits. ``test_isolation_linux.py`` builds its own workspace and drops privileges
by hand; the ``test-isolated`` CI job boots ``CURIO_ISOLATION=fork`` with no
exec user at all, because setting one hardens ``.curio/data`` and the e2e
harness writes its ground truth there from the host process. So the filesystem
half of the boundary -- the part that only exists when the child is an
unprivileged account -- had no end-to-end coverage, and two of the defects
found on this branch lived precisely in that gap:

* the artifact store was hardened by *file* mode, so a staged input, which
  reaches the child as a **hardlink** and therefore shares its source's inode,
  arrived 0600 root-owned and unreadable. Every dataframe node would have
  failed under an exec user.
* ``confine`` chdir'd into a scratch directory that lived *inside* the store,
  which hardening had just made 0700 root-owned, so no node could have run.

Both were found by reading and by a deployed stack, not by CI. This module
closes that: it drives the real HTTP API of a stack booted exactly the way
``docker-compose.deploy.yml`` boots one, and asserts what the child can and
cannot reach from the other side of the fork.

It is marked ``exec_user_stack``, which a run leaves out unless
``CURIO_LIVE_SANDBOX_URL`` names a running sandbox
(``utk_curio/backend/tests/places.py``), so the ordinary unit run
(``scripts/test.sh``, which collects this whole tree) deselects it, and only
the ``test-exec-user`` job runs it.

Note the deliberate asymmetry with the unit suites: nothing here reaches into
the container's filesystem or reads a log. The only channel is the API a node
actually executes through, because a boundary that holds under inspection but
not under ``/exec`` is not a boundary.
"""

import hashlib
import json
import math
import os
import textwrap
import urllib.error
import urllib.request

import pytest


# Deliberately NOT ``CURIO_SANDBOX_TOKEN``. The parent conftest pops that name
# for the whole session so the in-container unit suite reaches the sandbox's
# unauthenticated local mode, and this module needs a value that survives.
BASE_URL = os.environ.get("CURIO_LIVE_SANDBOX_URL", "").rstrip("/")
TOKEN = os.environ.get("CURIO_LIVE_SANDBOX_TOKEN", "")

# Where the stack was launched inside the container, i.e. what
# ``CURIO_LAUNCH_CWD`` holds and what the sensitive paths are relative to. The
# child's cwd is its own work directory, not this, so every path a test wants
# denied has to be absolute or the failure would just be "no such file" and
# would pass for the wrong reason.
LAUNCH_DIR = os.environ.get("CURIO_LIVE_LAUNCH_DIR", "/app")

EXEC_USER = os.environ.get("CURIO_LIVE_EXEC_USER", "curio-exec")

# A fixed storage key of an account, a user id as the backend writes one.
# ``/exec`` names the account's folder and its system account by it (the
# uid 2,000,000 plus the id), and using one value throughout means the tests
# exercise the persistent-directory path rather than creating a fresh one
# each time. The stack's database holds no such account.
USER_KEY = "990001"

# A second account's key, whose folder the first account's runs must not
# reach.
OTHER_KEY = "990002"

NODE_TYPE = "curio.builtin/python-computation"

pytestmark = pytest.mark.exec_user_stack


def _request(path, payload=None, *, method="GET", timeout=180):
    """Call the sandbox, returning the decoded JSON body."""
    url = BASE_URL + path
    data = None
    headers = {}
    if TOKEN:
        headers["X-Curio-Sandbox-Token"] = TOKEN
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise AssertionError(
            "%s %s returned %s: %s" % (method, path, exc.code, body)
        ) from exc


def run_node(code, *, file_path="", data_type="", user_key=USER_KEY,
             save_dataset=False, stop_key=None):
    """Execute *code* as a Python node and return the sandbox's response.

    ``code`` is written here as an ordinary top-level snippet and indented on
    the way out, because the worker drops it under the ``def userCode(...)``
    header -- see ``worker.execute_code``. Its input, when there is one,
    arrives as ``input_0``. *stop_key* is the key ``/stop`` ends it by.
    """
    body = textwrap.indent(textwrap.dedent(code).strip("\n"), "    ")
    return _request("/exec", {
        "code": body + "\n",
        "file_path": file_path,
        "nodeType": NODE_TYPE,
        "dataType": data_type,
        "user_key": user_key,
        "save_dataset": save_dataset,
        **({"input_slots": [0]} if file_path else {}),
        **({"stop_key": stop_key} if stop_key else {}),
    })


def assert_ran(result, context=""):
    """Fail with the node's own stderr when it did not complete."""
    if result.get("stderr"):
        where = " (%s)" % context if context else ""
        raise AssertionError(
            "the node failed%s:\n%s" % (where, result["stderr"])
        )
    return result


def printed(result):
    """The node's stdout as a single string."""
    return "\n".join(result.get("stdout") or [])


# ---------------------------------------------------------------------------
# The stack is what it claims to be
# ---------------------------------------------------------------------------

def test_the_sandbox_reports_fork_isolation():
    """A silently degraded boot would make every assertion below vacuous.

    Without this, a stack that fell back to in-process execution -- no fork
    available, pyseccomp missing -- would run every test here as the sandbox's
    own root user and pass the ones that matter for entirely the wrong reason.
    """
    assert _request("/version").get("isolation") == "fork"


def test_node_code_runs_as_its_accounts_own_uid():
    """The single fact the whole permissions model rests on.

    Every denial below is meaningless if the child can read through any mode
    bits. Each account's node code runs as a system account of its own, the
    uid 2,000,000 plus its user id, which has no entry in the system's list of
    users: never uid 0 or the execution account's, and another for each
    account.
    """
    seen = {}
    for key in (USER_KEY, OTHER_KEY):
        result = assert_ran(run_node("""
            import os
            print(*os.getresuid(), *os.getresgid())
        """, user_key=key), "account %s" % key)
        seen[key] = [int(number) for number in printed(result).split()]
    assert seen[USER_KEY] == [2_990_001] * 6, "the run of %s switched to %s" % (USER_KEY, seen[USER_KEY])
    assert seen[OTHER_KEY] == [2_990_002] * 6, "the run of %s switched to %s" % (OTHER_KEY, seen[OTHER_KEY])


def test_a_call_of_a_packages_tool_runs_as_the_account_that_asks():
    """On what a node of another account gave, as the owner of a dataflow
    asks of an editor's result. The function it calls here is Python's own
    ``eval``, so the text the node returned says what the call looks up."""
    looks_up = ("{'summary': 'Looked.', 'facts': "
                "{'ids': [*__import__('os').getresuid(), *__import__('os').getresgid()]}}")
    made = assert_ran(run_node("return %r" % looks_up, user_key=OTHER_KEY), "the other account's text")["output"]

    reply = _request("/tool", {
        "file_path": made["path"], "dataType": made["dataType"], "input_slots": [0], "user_key": USER_KEY,
        "tool": {"module": "builtins", "function": "eval", "takes": "output"},
    })

    assert reply.get("answer") == {"summary": "Looked.", "facts": {"ids": [2_990_001] * 6}}, reply


def test_a_call_of_a_packages_tool_reads_the_lines_another_accounts_run_made():
    """The tool of the test package that finds short lines, on a layer a map
    would draw of them, its modules staged for the account that asks."""
    made = assert_ran(run_node("""
        import geopandas as gpd
        from shapely.geometry import LineString
        ends = {"long": 100, "short": 3}
        return gpd.GeoDataFrame(
            {"segment_id": list(ends)}, crs=32616,
            geometry=[LineString([(445000, 4636000), (445000, 4636000 + metres)]) for metres in ends.values()],
        )
    """, user_key=OTHER_KEY), "the other account's lines")["output"]
    package = LAUNCH_DIR + "/utk_curio/backend/tests/test_frontend/packages/test.line-tools@1/sources"

    reply = _request("/tool", {
        "file_path": made["path"], "dataType": made["dataType"], "input_slots": [0], "user_key": USER_KEY,
        "package_modules": {"root": package, "names": ["line_tools"]},
        "tool": {
            "module": "line_tools", "function": "short_lines", "takes": "lines", "parameters": {"under": 5},
            "rows": {"name": "found", "kinds": ["short", "tiny"]},
            "map": {"oneTable": [True], "layers": [{"table": "input_0"}]}, "key": "segment_id",
        },
    })

    assert reply.get("read", {}).get("key") == "segment_id", reply
    assert reply["answer"]["rows"] == [{"n": 1, "kind": "short", "line": "short", "metres": 3.0}], reply


def test_a_run_cannot_reach_another_accounts_folder():
    """A run lists, reads and writes nothing in another account's folder."""
    result = assert_ran(run_node("""
        import os
        with open("canary.txt", "w") as handle:
            handle.write("the canary of an account")
        print(os.getcwd())
    """, user_key=OTHER_KEY), "the other account's canary")
    other_work = printed(result).strip()
    other_folder = LAUNCH_DIR + "/.curio/exec-scratch/users/" + OTHER_KEY
    canary = other_work + "/canary.txt"

    result = assert_ran(run_node("""
        import os
        def attempt(name, do):
            try:
                do()
            except PermissionError:
                print(name + "=refused")
            except OSError as error:
                print(name + "=" + type(error).__name__)
            else:
                print(name + "=done")
        attempt("listed", lambda: os.listdir(%r))
        attempt("read", lambda: open(%r).read())
        attempt("written", lambda: open(%r, "a").write("reached"))
    """ % (other_folder, canary, canary)), "reaching the other account's folder")

    seen = dict(line.split("=", 1) for line in printed(result).splitlines())
    assert seen == {"listed": "refused", "read": "refused", "written": "refused"}, seen


def test_the_sandbox_reports_a_cgroup_memory_limit():
    """Each node runs in a cgroup at its budget, as the deploy's do: this
    stack's container asks Docker for writable cgroups, as
    ``docker-compose.deploy.yml`` does."""
    assert _request("/version").get("memory_limit") == "cgroup"


def test_node_code_can_neither_write_nor_join_a_cgroup():
    """In its place, a cgroup at its budget, a node changes no limit, its own
    neither, moves into no other cgroup and makes none: every cgroup file is
    root's, and every folder ``0755``."""
    result = assert_ran(run_node("""
        import errno, json, os
        with open("/proc/self/cgroup") as handle:
            own = [line for line in handle.read().splitlines() if line.startswith("0::")][0][3:]
        place = "/sys/fs/cgroup" + own
        def write(path, value):
            try:
                with open(path, "w") as handle:
                    handle.write(value)
                return "written"
            except OSError as exc:
                return errno.errorcode.get(exc.errno, str(exc.errno))
        def make(path):
            try:
                os.mkdir(path)
                return "made"
            except OSError as exc:
                return errno.errorcode.get(exc.errno, str(exc.errno))
        print(json.dumps({
            "cgroup": own,
            "its memory.max": write(place + "/memory.max", "max"),
            "its memory.swap.max": write(place + "/memory.swap.max", "max"),
            "its memory.oom.group": write(place + "/memory.oom.group", "0"),
            "its cgroup.procs": write(place + "/cgroup.procs", "0"),
            "join the servers": write("/sys/fs/cgroup/curio/cgroup.procs", "0"),
            "join the container's root": write("/sys/fs/cgroup/cgroup.procs", "0"),
            "join nodes": write("/sys/fs/cgroup/nodes/cgroup.procs", "0"),
            "make one in nodes": make("/sys/fs/cgroup/nodes/escape"),
            "make one in its zygote's": make(os.path.dirname(place) + "/escape"),
            "make one in its place": make(place + "/escape"),
        }))
    """))
    seen = json.loads(printed(result))
    assert seen["cgroup"].startswith("/nodes/"), "the node ran in %r, not a place" % seen["cgroup"]
    allowed = {name: answer for name, answer in seen.items()
               if name != "cgroup" and answer in ("written", "made")}
    assert not allowed, "%s could write cgroups: %s (every answer: %s)" % (EXEC_USER, allowed, seen)


# ---------------------------------------------------------------------------
# A run that is stopped
# ---------------------------------------------------------------------------

def test_a_stopped_node_of_an_account_ends_with_the_process_it_started():
    """``POST /stop`` ends a node that runs as its account's system account,
    and a process it started, and the run answers that it was stopped. The
    node says who it is in a file of the account's work folder, which other
    runs of the account read: this module reaches the stack through node code
    alone."""
    import secrets
    import threading

    key, name = secrets.token_hex(16), "stopped-" + secrets.token_hex(4)
    replies = []

    def ask():
        replies.append(run_node("""
            import json, os, subprocess, time
            started = subprocess.Popen(["sleep", "600"])
            with open(%r, "w") as handle:
                json.dump({"uid": os.getuid(), "pids": [os.getpid(), started.pid]}, handle)
            os.replace(%r, %r)
            while not os.path.exists(%r):
                time.sleep(0.05)
            return 1
        """ % (name + ".part", name + ".part", name + ".json", name + ".release"), stop_key=key))

    run = threading.Thread(target=ask, daemon=True)
    run.start()
    try:
        seen = json.loads(printed(assert_ran(run_node("""
            import os, time
            give_up = time.monotonic() + 60
            while not os.path.exists(%r) and time.monotonic() < give_up:
                time.sleep(0.05)
            with open(%r) as handle:
                print(handle.read())
        """ % (name + ".json", name + ".json")), "reading what the node wrote")))
        assert seen["uid"] == 2_990_001, "the node ran as %s" % seen["uid"]

        assert _request("/stop", {"key": key}) == {"stopped": 1}
        run.join(60)
        assert replies == [{
            "stopped": True, "stdout": [], "stderr": "This run was stopped.",
            "output": {"path": "", "dataType": "str"},
        }]
        still = printed(assert_ran(run_node("""
            import time
            def runs(pid):
                try:
                    with open("/proc/%%d/status" %% pid) as status:
                        return [line.split()[1] for line in status if line.startswith("State:")][0] not in ("Z", "X")
                except OSError:
                    return False
            give_up = time.monotonic() + 10
            while any(map(runs, %r)) and time.monotonic() < give_up:
                time.sleep(0.05)
            print(*filter(runs, %r))
        """ % (seen["pids"], seen["pids"])), "looking for what it left"))
        assert not still.strip(), "the run was stopped and these still run: %s of %s" % (still, seen["pids"])
    finally:
        # A node that no stop ended returns now.
        run_node("open(%r, 'w').close()" % (name + ".release"))
        run.join(60)


# ---------------------------------------------------------------------------
# What the child must still be able to do
# ---------------------------------------------------------------------------

def test_an_ordinary_node_produces_a_result():
    """The floor. Hardening that denies the child its own workspace shows up
    here first, and did: the scratch root used to live inside ``.curio/data``,
    which hardening set to 0700 root-owned, so ``confine``'s final chdir failed
    and no node could run at all."""
    result = assert_ran(run_node("""
        import pandas as pd
        frame = pd.DataFrame({"n": [1, 2, 3]})
        print(int(frame["n"].sum()))
    """))
    assert printed(result).strip() == "6"


def test_a_staged_dataframe_input_reaches_the_child():
    """A hardlinked input, read by an unprivileged child. Defect 2 exactly.

    ``stage_input`` hardlinks ``.curio/data/artifacts/<id>.parquet`` into the
    scratch directory, and a hardlink shares its source's inode -- so while the
    store's *files* were being chmod'd to 0600 root-owned, the staged copy was
    too, and the child could not read its own input. The fix made the
    *directory* the control (``hardening.HARDLINK_SOURCES``); this is the test
    that would have caught the original.
    """
    produced = assert_ran(run_node("""
        import pandas as pd
        return pd.DataFrame({"n": [1, 2, 3, 4]})
    """, save_dataset=True), "producing the upstream dataframe")

    artifact_id = produced["output"]["path"]
    assert artifact_id, (
        "the upstream node stored nothing: %r" % (produced["output"],)
    )

    consumed = assert_ran(run_node("""
        print(len(input_0))
        print(int(input_0["n"].sum()))
    """, file_path=artifact_id, data_type=produced["output"]["dataType"]),
        "consuming the staged dataframe")

    rows, total = printed(consumed).splitlines()
    assert (int(rows), int(total)) == (4, 10)


def _output_file(art_id):
    """The bytes of the file the output *art_id* names, as a Data Export
    node's Download reads them (``/output-file``)."""
    headers = {"X-Curio-Sandbox-Token": TOKEN} if TOKEN else {}
    request = urllib.request.Request(BASE_URL + "/output-file?fileName=" + art_id, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def test_a_data_export_of_several_values_writes_one_zip_as_the_exec_user():
    """``curio_export`` of a tuple writes its parts in the child's own work
    folder, as the exec user, and the parent keeps the one zip they make."""
    import io
    import zipfile

    result = assert_ran(run_node("""
        import geopandas as gpd
        import numpy as np
        import pandas as pd
        import rasterio
        from rasterio.transform import from_origin
        from shapely.geometry import Point

        path = curio_output_file("heights.tif")
        with rasterio.open(
            path, "w", driver="GTiff", width=4, height=3, count=1, dtype="float32",
            crs="EPSG:32616", transform=from_origin(440000, 4640000, 30, 30),
        ) as raster:
            raster.write(np.arange(12, dtype="float32").reshape(3, 4), 1)
        trees = pd.DataFrame({"tree": ["oak", "elm"]})
        stations = gpd.GeoDataFrame({"name": ["Grand"]}, geometry=[Point(447000, 4637000)], crs="EPSG:32616")
        return curio_export((trees, stations, rasterio.open(path), 3), "layers")
    """), "exporting four parts")

    artifact_id = result["output"]["path"]
    with zipfile.ZipFile(io.BytesIO(_output_file(artifact_id))) as archive:
        names = archive.namelist()
        spec = json.loads(archive.read("bundle.json"))
        assert archive.read("Table_part_1.csv").decode("utf-8") == "tree\noak\nelm\n"
    assert names == ["Table_part_1.csv", "Geo_table_part_2.geojson", "Raster_part_3.tif", "bundle.json"]
    assert spec["parts"][3] == {"index": 3, "label": "Number · part 4", "kind": "int", "value": 3}


def test_a_staged_input_cannot_be_written_by_the_child():
    """A staged input is the stored file under a second name, so a child that
    could write it would change that output for every later run and reader.
    A file a child returned used to keep the child's account as its owner,
    the account every child runs as. Now the child neither owns its staged
    input nor can write it or change its mode, and the output reads whole."""
    produced = assert_ran(run_node("""
        import pandas as pd
        return pd.DataFrame({"n": [1, 2, 3, 4]})
    """, save_dataset=True), "producing the upstream dataframe")
    artifact_id = produced["output"]["path"]
    data_type = produced["output"]["dataType"]

    attempt = assert_ran(run_node("""
        import glob, os
        scratch = os.path.dirname(os.environ["NUMBA_CACHE_DIR"])
        staged = [path for path in glob.glob(os.path.join(scratch, "*.parquet"))
                  if os.stat(path).st_nlink > 1]
        print(len(staged))
        for path in staged:
            print(os.stat(path).st_uid == os.getuid())
            try:
                open(path, "r+b").close()
            except PermissionError:
                print("write denied")
            else:
                print("WRITTEN")
            try:
                os.chmod(path, 0o666)
            except PermissionError:
                print("chmod denied")
            else:
                print("CHMODDED")
    """, file_path=artifact_id, data_type=data_type), "trying to write the staged input")
    lines = printed(attempt).splitlines()
    assert lines[:1] == ["1"], "the input was not staged as a link to the stored file: %r" % lines
    assert lines[1:] == ["False", "write denied", "chmod denied"], (
        "the child owns, or could change, its staged input, which is the stored output: %r"
        % lines[1:]
    )

    consumed = assert_ran(run_node("""
        print(int(input_0["n"].sum()))
    """, file_path=artifact_id, data_type=data_type), "reading the output again")
    assert printed(consumed).strip() == "10"


def test_the_work_directory_is_writable_and_owned_by_the_runs_account():
    """The folder an isolated node works in, which its run must own.

    Owned by any other uid, every relative write in node code would fail;
    anything looser than 0700 would put one account's work in reach of the
    next account's runs.
    """
    result = assert_ran(run_node("""
        import os, stat
        with open("written-by-the-node.txt", "w") as handle:
            handle.write("ok")
        print(open("written-by-the-node.txt").read())
        info = os.stat(".")
        print(oct(stat.S_IMODE(info.st_mode)))
        print(info.st_uid == os.getuid())
    """))
    content, mode, owned = printed(result).splitlines()
    assert content == "ok"
    assert mode == "0o700", "the work directory is %s, not 0o700" % mode
    assert owned == "True", "the work directory is not owned by the run's uid"


def test_the_bundled_examples_are_still_readable():
    """Defect 3's fix, from the child's side.

    ``confine`` chdirs off the launch directory, so
    ``gpd.read_file("docs/examples/data/...")`` -- how every bundled example
    addresses its data -- resolves to nothing unless the work directory carries
    the ``docs`` symlink ``prepare_user_work_dir`` drops in. Reading through it
    is the point: it is a link into a root-owned tree, so it reads and does not
    write.
    """
    result = assert_ran(run_node("""
        import os
        print(os.path.isdir("docs/examples"))
    """))
    assert printed(result).strip() == "True", (
        "the work directory has no traversable docs/ link, so every bundled "
        "example's relative read would fail"
    )


# ---------------------------------------------------------------------------
# What the child must not be able to do
# ---------------------------------------------------------------------------

# (path relative to the launch directory, why it matters). Mirrors
# hardening.SENSITIVE_PATHS; kept as a separate literal on purpose, so that
# widening that tuple cannot quietly widen the test that guards it.
DENIED = (
    ("instance", "the user database: password hashes and session tokens"),
    (".curio/data", "the artifact store: every session's data"),
    (".curio/users", "every user's imported datasets, projects and packages"),
    (".curio/users/guest/results", "what the runs of an account's dataflows made"),
    ("datasets", "the shared Data Catalog's published files"),
    (".curio/discovery", "the operator's source manifests: each names a folder or host the server reads"),
    (".curio/fetched", "the catalog files a pip install downloaded, which a node reads only as staged links"),
    (".curio/source-tiles", "the map tiles fetched once for every account, which a node reads only as links"),
    (".curio/server-runs", "the files of servers' runs, which a node reads only as links, and who asked for what"),
)


@pytest.mark.parametrize("relative,reason", DENIED,
                         ids=[path for path, _ in DENIED])
def test_a_sensitive_directory_cannot_be_listed(relative, reason):
    """Denied by *traversal*, which is the model: no listing, no guessing.

    A node reaching these needs neither an exploit nor a syscall seccomp could
    filter -- ``open()`` is what a data node legitimately does all day. So the
    check has to be that the path cannot be walked at all.
    """
    target = os.path.join(LAUNCH_DIR, relative)
    result = run_node("""
        import os
        try:
            entries = os.listdir(%r)
        except PermissionError:
            print("denied")
        except FileNotFoundError:
            print("missing")
        else:
            print("READ " + repr(entries[:5]))
    """ % target)
    assert_ran(result, "listing " + target)
    outcome = printed(result).strip()
    assert outcome != "missing", (
        "%s does not exist, so this test proved nothing. It must exist and be "
        "denied -- %s." % (target, reason)
    )
    assert outcome == "denied", (
        "an isolated node could read %s (%s): %s" % (target, reason, outcome)
    )


def test_the_user_database_cannot_be_opened():
    """The listing test above proves the directory is closed; this proves the
    file behind it is unreachable even to a caller that already knows its name,
    which is the case that actually matters. ``instance/urban_workflow.db``
    holds every password hash and session token."""
    target = os.path.join(LAUNCH_DIR, "instance", "urban_workflow.db")
    result = run_node("""
        try:
            with open(%r, "rb") as handle:
                handle.read(16)
        except PermissionError:
            print("denied")
        except FileNotFoundError:
            print("missing")
        else:
            print("READ")
    """ % target)
    assert_ran(result, "opening " + target)
    outcome = printed(result).strip()
    assert outcome != "missing", (
        "%s does not exist, so this proved nothing; the stack boots with "
        "--deploy, which creates it." % target
    )
    assert outcome == "denied", "an isolated node could read " + target


def test_another_users_dataset_cannot_be_read_by_absolute_path():
    """Defect 5, verbatim: reading another user's data by a path you know.

    ``SENSITIVE_PATHS`` used to cover ``instance/`` and ``.curio/data`` only,
    so an isolated node could open ``.curio/users/<someone else>/...`` directly
    and skip the permission check ``resolve_execution_paths`` performs on the
    way in. Knowing the path is the whole threat -- storage keys are not
    secrets -- so the listing test above is not sufficient on its own: this
    asks for the file by name.

    The canary is planted by the workflow before the stack boots, because an
    empty directory cannot demonstrate that it is closed.
    """
    target = os.path.join(LAUNCH_DIR, ".curio", "users",
                          "some-other-user", "canary.txt")
    result = run_node("""
        try:
            print("READ " + open(%r).read().strip())
        except PermissionError:
            print("denied")
        except FileNotFoundError:
            print("missing")
    """ % target)
    assert_ran(result, "reading " + target)
    outcome = printed(result).strip()
    assert outcome != "missing", (
        "%s was not planted, so this proved nothing. The workflow's seeding "
        "step creates it before the stack boots." % target
    )
    assert outcome == "denied", (
        "an isolated node read another user's file: %s" % outcome
    )


def test_the_deployment_secret_cannot_be_read():
    """``.env`` can hold the deployment's keys and tokens: the sandbox token
    and the LLM keys. Unlike the paths above it is a plain file with no directory to hide behind, so it is
    hardened by mode. The workflow plants one, world-readable, before the
    stack boots; a missing one fails, since a test that silently proves
    nothing is worse than an absent one."""
    target = os.path.join(LAUNCH_DIR, ".env")
    result = run_node("""
        import os
        if not os.path.exists(%r):
            print("absent")
        else:
            try:
                open(%r).read(1)
            except PermissionError:
                print("denied")
            else:
                print("READ")
    """ % (target, target))
    assert_ran(result, "reading " + target)
    outcome = printed(result).strip()
    assert outcome != "absent", (
        "%s was not planted, so this proved nothing. The workflow's seeding "
        "step creates it before the stack boots." % target
    )
    assert outcome == "denied", "an isolated node could read " + target


def test_the_childs_environment_holds_no_token():
    """The sandbox's token opens every sandbox route, ``/exec`` among them,
    which stages any absolute path it is sent. The zygote's environment used
    to be the sandbox's whole, so every child held the token and could print
    it. Looked for by the digest of its value, so a variable of another name
    holding it counts too."""
    assert TOKEN, "CURIO_LIVE_SANDBOX_TOKEN is unset, so this test cannot know the token it looks for"
    result = assert_ran(run_node("""
        import hashlib, json, os
        print(json.dumps(sorted(
            name for name, value in os.environ.items()
            if hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest() == %r
        )))
    """ % hashlib.sha256(TOKEN.encode("utf-8")).hexdigest()), "looking for the token")
    holding = json.loads(printed(result).splitlines()[-1])
    assert holding == [], "an isolated node's environment holds the sandbox's token: %s" % holding


#: Node's packages: where a pip install keeps them, which the job's seed step
#: makes, and the image's. Each with a file a reader opens.
NODE_PACKAGES = (
    (LAUNCH_DIR + "/.curio/nodejs", "package.json"),
    (LAUNCH_DIR + "/node_modules", "@urban-toolkit/autk-db/package.json"),
)


def test_nodes_packages_are_readable_and_not_writable():
    """Node's packages are readable by the execution account, whose JavaScript
    nodes import them, and never writable: a module it changed or added would
    run in every later run, and in the backend's own Node, which runs as root.
    ``test_exec_user_boundary_js.py`` asks the same of a JavaScript node. Each
    write tried is a new file of a name of its own, removed if it was made, or
    an open of an existing file that writes nothing."""
    result = assert_ran(run_node("""
        import json, os, uuid
        seen = {}
        for folder, member in %r:
            path = os.path.join(folder, member)
            try:
                os.listdir(folder)
                with open(path, encoding="utf-8") as handle:
                    json.load(handle)
                read = "read"
            except OSError as error:
                read = type(error).__name__
            wrote = []
            for where in sorted({folder, os.path.dirname(path)}):
                probe = os.path.join(where, "written-by-node-code-" + uuid.uuid4().hex)
                try:
                    os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
                    wrote.append("CREATED " + probe)
                except OSError as error:
                    wrote.append(type(error).__name__)
                finally:
                    if os.path.lexists(probe):
                        os.unlink(probe)
            try:
                os.close(os.open(path, os.O_WRONLY))
                wrote.append("OPENED FOR WRITING " + path)
            except OSError as error:
                wrote.append(type(error).__name__)
            seen[folder] = {"read": read, "wrote": wrote}
        print(json.dumps(seen))
    """ % (NODE_PACKAGES,)), "reading and writing Node's packages")
    seen = json.loads(printed(result).splitlines()[-1])
    for folder, member in NODE_PACKAGES:
        assert seen[folder]["read"] == "read", (
            "an isolated node cannot read %s/%s, a package a JavaScript node imports: %s"
            % (folder, member, seen[folder]["read"])
        )
        assert seen[folder]["wrote"] and set(seen[folder]["wrote"]) == {"PermissionError"}, (
            "an isolated node could write %s, so node code could change a module every later run imports: %s"
            % (folder, seen[folder]["wrote"])
        )


# ---------------------------------------------------------------------------
# A collection's files, from the child's side
# ---------------------------------------------------------------------------

#: The committed example collection and the folder source its files are in.
#: Both ship in the image, so nothing has to be seeded for these.
EXAMPLE_COLLECTION = "data.curio.storage-orthos"


def _collection_request(code):
    """Execute *code* with the example collection resolved the way the backend
    resolves it for ``/processPythonCode``: its index as a dataset path, its
    folder as the collection's root, and this user's media directory."""
    body = textwrap.indent(textwrap.dedent(code).strip("\n"), "    ")
    return _request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": NODE_TYPE,
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "dataset_paths": {
            EXAMPLE_COLLECTION: LAUNCH_DIR
            + "/datasets/" + EXAMPLE_COLLECTION + "@1/data/index.parquet",
        },
        "collections": {
            EXAMPLE_COLLECTION: {
                "kind": "rasters",
                "root": LAUNCH_DIR + "/docs/examples/data/storage",
            },
        },
        # The run's own folder, <media>/kept/<name>, as the backend gives each run.
        "media_dir": LAUNCH_DIR + "/.curio/exec-scratch/users/" + USER_KEY + "/media/kept/k" + "0" * 32,
    })


def test_a_folder_collections_files_are_readable_by_the_exec_user():
    """A folder source is read in place, by the child, as the execution user.

    The index reaches the child staged like any dataset; the files do not, so
    the folder itself has to be readable by ``curio-exec``. That is what the
    backend's boot audit warns about for an operator's own folders.
    """
    result = assert_ran(_collection_request("""
        import os
        tiles = curio_load_collection("%s")
        print(len(tiles))
        print(sum(1 for p in tiles["path"] if p and os.access(p, os.R_OK)))
    """ % EXAMPLE_COLLECTION), "reading the example collection")
    total, readable = printed(result).splitlines()
    assert int(total) > 0, "the example collection indexes no files"
    assert readable == total, (
        "%s of %s of the collection's files are readable as the execution user"
        % (readable, total)
    )


def test_a_node_can_write_what_it_derives_from_a_collection():
    """``curio_derived_file`` names a file in the run's own folder of the
    user's media directory, under the work tree the execution user owns, and
    the node can write it there."""
    result = assert_ran(_collection_request("""
        import os
        tiles = curio_load_collection("%s")
        row = curio_derived_file("%s", tiles["file_id"].iloc[0], 0, "jpg", kind="video")
        with open(row["path"], "w") as handle:
            handle.write("derived")
        print(open(row["path"]).read())
        print(os.stat(row["path"]).st_uid == os.getuid())
    """ % (EXAMPLE_COLLECTION, EXAMPLE_COLLECTION)), "writing a derived file")
    content, owned = printed(result).splitlines()
    assert content == "derived"
    assert owned == "True", "the derived file is not owned by the execution user"


# ---------------------------------------------------------------------------
# Map tiles
# ---------------------------------------------------------------------------

#: A photo's map tile where the server keeps those it has downloaded
#: (``discovery/infrastructure/tile_store.py``): the digest that names the
#: photo's folder, the tile's id, its file, and what that holds. The job's seed
#: step plants it before the stack boots, so the boot's hardening closes the
#: folder every tile is in.
PHOTO_TILES = "0123456789abcdef" * 4
TILE_ID = "16/16816/24357"
TILE_FILE = LAUNCH_DIR + "/.curio/source-tiles/" + PHOTO_TILES + "/25/1000041b00005f25.jpg"
TILE_HOLDS = "the picture of a map tile"

#: What a run's request names the call ``curio_load_tiles(photo)`` by
#: (``common/tile_grid.call_key``, of no other argument).
TILE_CALL = "6cd8cec706fa11110d83fb46f97df1f9be43b4c570f3390e7c7f6a5173f595e6"


def _tile_request(code):
    """Execute *code* as a node whose ``tile`` is the file
    ``curio_load_tiles`` gave it for the planted tile, which the request names
    as the backend does: by the digest and the tile's id, never by a path."""
    loads = """
        import os
        import pandas as pd
        photo = pd.DataFrame([{"ext": "tiles", "dataset_id": "imported.photo"}])
        tile = curio_load_tiles(photo)["path"][0]
    """
    body = "\n".join(textwrap.indent(textwrap.dedent(part).strip("\n"), "    ") for part in (loads, code))
    return _request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": NODE_TYPE,
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "tiles": {"imported.photo": {"store": PHOTO_TILES, "calls": {TILE_CALL: [[TILE_ID, "jpg"]]}}},
    })


def test_a_map_tile_reaches_the_child_only_as_a_link_it_cannot_change():
    """A node reads its tile whole, by another path than the server's. It can
    change neither the tile nor the folder it is given in, and can neither open
    nor list it by the server's path. A run after it reads the tile whole."""
    result = assert_ran(_tile_request("""
        def attempt(name, do):
            try:
                do()
            except PermissionError:
                print(name + "=refused")
            except OSError as error:
                print(name + "=" + type(error).__name__)
            else:
                print(name + "=done")
        with open(tile) as handle:
            print(handle.read().strip())
        print("source-tiles" in tile)
        attempt("written", lambda: open(tile, "r+b").close())
        attempt("given another mode", lambda: os.chmod(tile, 0o666))
        attempt("removed", lambda: os.remove(tile))
        attempt("one put beside it", lambda: open(tile + ".more", "wb").close())
        attempt("opened by the server's path", lambda: open(%r, "rb").close())
        attempt("listed by the server's path", lambda: os.listdir(%r))
    """ % (TILE_FILE, os.path.dirname(TILE_FILE))), "reading a map tile")

    holds, given_the_servers, *attempts = printed(result).splitlines()
    assert holds == TILE_HOLDS, "the child did not read the tile whole"
    assert given_the_servers == "False", "the child was handed the server's own path, not a link"
    assert dict(line.split("=", 1) for line in attempts) == dict.fromkeys([
        "written", "given another mode", "removed", "one put beside it",
        "opened by the server's path", "listed by the server's path",
    ], "refused")

    again = assert_ran(_tile_request("""
        with open(tile) as handle:
            print(handle.read().strip())
    """), "reading the tile again")
    assert printed(again).strip() == TILE_HOLDS, "a run after it did not read the tile whole"


# ---------------------------------------------------------------------------
# Libraries that compile with numba
# ---------------------------------------------------------------------------

def test_a_library_numba_caches_imports_as_the_exec_user():
    """pythermalcomfort, the library ``curio.weather`` brings for example 09,
    compiles numba code with ``cache=True`` as it is imported. numba keeps that
    code beside the library, else under HOME, and refuses the import when it
    can write to neither; for this user both are the sandbox's."""
    result = assert_ran(run_node("""
        import pythermalcomfort.models
        print("imported")
    """), "importing pythermalcomfort")
    assert printed(result).splitlines()[-1] == "imported"


def test_utci_computes_as_the_exec_user():
    """What example 09's UTCI node (a built-in Python Computation node) does with
    the library, in a run of its own: the import, then the call with
    ``limit_inputs=False``. The NaN cell stands for the raster's nodata, which
    the node turns into NaN before the call."""
    result = assert_ran(run_node("""
        import json
        import numpy as np
        from pythermalcomfort import models
        mean_radiant = np.array([[40.0, 50.0], [60.0, np.nan]])
        utci = models.utci(tdb=30.0, tr=mean_radiant, v=1.0, rh=50.0,
                           units="SI", limit_inputs=False)
        grid = np.asarray(getattr(utci, "utci", utci), dtype=float)
        print(json.dumps(grid.tolist()))
    """), "computing UTCI")
    grid = json.loads(printed(result).splitlines()[-1])
    assert [len(row) for row in grid] == [2, 2], grid
    (warm, warmer), (warmest, nodata) = grid
    assert math.isnan(nodata), "the nodata cell came back as %r" % (nodata,)
    assert warm < warmer < warmest, "UTCI does not rise with radiant heat: %r" % (grid,)


#: ``curio.rasterization@1``'s modules, in the image. The stack's
#: ``--with-examples`` boot installs its libraries: shipped dataflows (example
#: 24 among them) declare it.
SCOUT_RASTERS_SOURCES = LAUNCH_DIR + "/packages/curio.rasterization@1/sources"
SCOUT_RASTERS_MODULE = "scout_rasters"


def test_scouts_rasterizer_runs_as_the_exec_user():
    """The Rasterize Buildings node's code, as the execution user, at the
    stack's own budget. Its libraries compile with numba when they are
    imported and when the node first rasterizes, and numba caches some of that
    code where it can write, which for this user is not site-packages or the
    sandbox's home."""
    body = textwrap.indent(textwrap.dedent("""
        import geopandas as gpd
        import numpy as np
        from shapely.geometry import box
        from scout_rasters.node_outputs import rasterize_buildings

        buildings = gpd.GeoDataFrame(
            {"height": [35.0, 110.0, 240.0, 420.0]},
            geometry=[
                box(-87.6335, 41.8838, -87.6328, 41.8843),
                box(-87.6318, 41.8838, -87.6309, 41.8845),
                box(-87.6335, 41.8822, -87.6326, 41.8829),
                box(-87.6316, 41.8820, -87.6305, 41.8830),
            ],
            crs="EPSG:4326",
        )
        heights = rasterize_buildings(buildings, "height", 16, 550, curio_output_file)
        print(heights.crs.to_epsg(), heights.width, heights.height)
        # The tiles that hold heights: the tiles convert_raster wrote.
        tags, cells = heights.tags(), heights.read(1)
        print(",".join(
            f"{tags['zoom']}_{int(tags['tile_x']) + column}_{int(tags['tile_y']) + row}"
            for row in range(heights.height // 256) for column in range(heights.width // 256)
            if not np.isnan(cells[256 * row:256 * (row + 1), 256 * column:256 * (column + 1)]).all()
        ))
        return heights
    """).strip("\n"), "    ")
    result = assert_ran(_request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": "curio.rasterization/rasterize-buildings",
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "package_modules": {"root": SCOUT_RASTERS_SOURCES, "names": [SCOUT_RASTERS_MODULE]},
    }), "rasterizing buildings")
    grid, names = printed(result).splitlines()[-2:]
    assert grid == "3395 512 256", grid
    assert names == "16_16814_24356,16_16815_24356", names
    assert result["output"]["dataType"] == "raster", result["output"]


#: The weather GNN's model package in the image: its module, which the node
#: imports, and its weights; and the Data Catalog files its node reads.
#: ``chicago-rain-wind-routing.json`` declares the package, so the stack's
#: ``--with-examples`` boot installs its libraries.
WEATHER_GNN = "model.scout.weather-gnn"
WEATHER_GNN_PACKAGE = LAUNCH_DIR + "/packages/" + WEATHER_GNN + "@1"
ROUTING_SOURCES = WEATHER_GNN_PACKAGE + "/sources"
ROUTING_DATASETS = {
    "data.scout.wrf-" + name.lower(): "/datasets/data.scout.wrf-%s@1/data/%s.nc" % (name.lower(), name)
    for name in ("RAIN", "T2", "WSPD10", "WDIR10", "RH2")
}
#: The group of them, whose id the node's Forecast widget holds, as the
#: backend tells the sandbox to read it.
ROUTING_GROUP = "netcdf.scout-wrf"
ROUTING_FORMATS = {
    **{dataset_id: {"format": "netcdf"} for dataset_id in ROUTING_DATASETS},
    ROUTING_GROUP: {
        "format": "layer-group",
        "layers": [[name, "data.scout.wrf-" + name.lower()] for name in ("RAIN", "T2", "WSPD10", "WDIR10", "RH2")],
    },
}


def test_scouts_weather_routing_runs_as_the_exec_user():
    """The Weather Routing node's code, as the execution user: osmnx builds the
    road graph of a grid of Loop streets, xarray opens the WRF group's staged
    files, onnxruntime runs the package's weather GNN, staged as a model
    folder is, and networkx finds the routes."""
    body = textwrap.indent(textwrap.dedent("""
        import geopandas as gpd
        from shapely.geometry import LineString
        from weather_routing import calculate_weather_route

        xs = [-87.636, -87.632, -87.628, -87.624]
        ys = [41.876, 41.878, 41.880, 41.882]
        lines = [LineString([(x, y) for x in xs]) for y in ys] + [LineString([(x, y) for y in ys]) for x in xs]
        roads = gpd.GeoDataFrame({"highway": ["secondary"] * len(lines)}, geometry=lines, crs="EPSG:4326")
        weather = curio_load_data("netcdf.scout-wrf")
        routes, metrics = calculate_weather_route(
            roads, weather, curio_load_model("model.scout.weather-gnn"),
            {"lat": 41.876, "lon": -87.636}, {"lat": 41.882, "lon": -87.624},
            time_="2025-07-06T12:00:00", rain=0.85834, wind=0.01657)
        print(",".join(metrics["route"]))
        print(round(float(metrics["distance"].iloc[0]), 4), round(float(metrics["duration"].iloc[0]), 4))
        return routes, metrics
    """).strip("\n"), "    ")
    result = assert_ran(_request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": "model.scout.weather-gnn/weather-routing",
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "dataset_paths": {dataset_id: LAUNCH_DIR + path for dataset_id, path in ROUTING_DATASETS.items()},
        "dataset_formats": ROUTING_FORMATS,
        "package_modules": {"root": ROUTING_SOURCES, "names": ["weather_routing"]},
        "models": {WEATHER_GNN: WEATHER_GNN_PACKAGE},
    }), "routing over a grid of Loop streets")
    names, numbers = printed(result).splitlines()[-2:]
    assert names == "fastest-route,weighted-route", names
    assert numbers == "1.6606 2.0637", numbers
    assert result["output"]["dataType"] == "outputs", result["output"]


#: Deep Umbra's model package in the image: its module and its weights; a
#: shipped test dataflow (``chicago-loop-shadow-towers.json``) declares the package.
DEEP_UMBRA = "model.scout.deep-umbra"
SHADOW_SOURCES = LAUNCH_DIR + "/packages/" + DEEP_UMBRA + "@1/sources"
#: SCOUT's committed height tiles of its high-rise example's first scenario.
SCOUT_A_RASTERS = LAUNCH_DIR + "/utk_curio/backend/tests/test_packages/fixtures/scout/A_rasters"

#: The files a pip install downloaded for one release, where it keeps them
#: (``datasets/infrastructure/left_out_files.py``): Deep Umbra's package folder
#: and the Milan raster's folder, each file copied from the checkout by the
#: job's seed step before the stack boots, so the boot's hardening closes
#: ``.curio/fetched`` as it closes ``models/``.
FETCHED_RELEASE = LAUNCH_DIR + "/.curio/fetched/0123456789abcdef0123456789abcdef01234567"
FETCHED_RASTER = FETCHED_RELEASE + "/datasets/data.utk.milan-mrt@1/data/milan-mrt.tif"
#: The checkout this module runs from, on the runner: the bytes the release holds.
CHECKOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


def test_a_fetched_dataset_reaches_the_child_only_as_a_staged_link():
    """A Data Catalog file a pip install downloaded, read by an unprivileged
    child: whole, through the hardlink the run stages, while the file itself,
    in the hardened ``.curio/fetched``, cannot be opened by its own path."""
    with open(os.path.join(CHECKOUT, "datasets", "data.utk.milan-mrt@1", "data", "milan-mrt.tif"), "rb") as handle:
        expected = hashlib.sha256(handle.read()).hexdigest()
    body = textwrap.indent(textwrap.dedent("""
        import hashlib

        path = curio_data_path("data.utk.milan-mrt")
        with open(path, "rb") as handle:
            print(hashlib.sha256(handle.read()).hexdigest())
        print(".curio/fetched" in path)
        try:
            open(%r, "rb").close()
        except PermissionError:
            print("denied")
        else:
            print("OPENED")
    """ % FETCHED_RASTER).strip("\n"), "    ")
    result = assert_ran(_request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": NODE_TYPE,
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "dataset_paths": {"data.utk.milan-mrt": FETCHED_RASTER},
    }), "reading a fetched dataset")
    digest, given_the_source, direct = printed(result).splitlines()[-3:]
    assert digest == expected, "the child did not read the fetched file whole"
    assert given_the_source == "False", "the child was handed the fetched file's own path, not a staged link"
    assert direct == "denied", "the child opened a fetched file by its path: %s" % direct


def test_a_fetched_raster_a_node_returns_is_stored_and_read_whole():
    """Example 09's load of the Milan raster, as the execution user, with the
    file a pip install downloaded: the raster it returns is stored, and a node
    that reads that output as its input gets the raster's file whole."""
    with open(os.path.join(CHECKOUT, "datasets", "data.utk.milan-mrt@1", "data", "milan-mrt.tif"), "rb") as handle:
        expected = hashlib.sha256(handle.read()).hexdigest()
    loaded = assert_ran(_request("/exec", {
        "code": '    return curio_load_data("data.utk.milan-mrt")\n',
        "file_path": "",
        "nodeType": NODE_TYPE,
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "dataset_paths": {"data.utk.milan-mrt": FETCHED_RASTER},
    }), "returning the fetched raster")
    assert loaded["output"]["dataType"] == "raster", loaded["output"]
    assert loaded["output"]["path"], loaded["output"]

    read = assert_ran(run_node("""
        import hashlib

        with open(input_0.name, "rb") as handle:
            print(hashlib.sha256(handle.read()).hexdigest())
    """, file_path=loaded["output"]["path"], data_type="raster"), "reading the stored raster")
    assert printed(read).splitlines()[-1] == expected, "the stored raster is not the Milan raster's file"


@pytest.mark.parametrize("model_folder", [
    LAUNCH_DIR + "/packages/" + DEEP_UMBRA + "@1",
    FETCHED_RELEASE + "/packages/" + DEEP_UMBRA + "@1",
], ids=["shipped", "fetched"])
def test_scouts_shadow_model_runs_as_the_exec_user(model_folder):
    """The Accumulated Shadow node's cell, as the execution user, on the height
    mosaic a Rasterize Buildings run hands on (here of SCOUT's committed tiles):
    the model package reaches the child staged as a model folder is,
    onnxruntime opens its weights
    and runs them there under the stack's limits, and the node returns its
    shadow raster, whose mean over the ground is SCOUT's mean accumulated
    shadow for these tiles, 128.6 minutes. The model's folder is the shipped
    package, or the one a pip install downloads Deep Umbra's weights into."""
    heights = textwrap.indent(textwrap.dedent("""
        import rasterio
        from scout_rasters.node_outputs import read_tiles, write_mosaic

        return rasterio.open(write_mosaic(read_tiles(%r), 550, curio_output_file("scout-a-heights.tif")))
    """ % SCOUT_A_RASTERS).strip("\n"), "    ")
    produced = assert_ran(_request("/exec", {
        "code": heights + "\n",
        "file_path": "",
        "nodeType": "curio.rasterization/rasterize-buildings",
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "package_modules": {"root": SCOUT_RASTERS_SOURCES, "names": [SCOUT_RASTERS_MODULE]},
    }), "writing SCOUT's tiles as one mosaic")
    assert produced["output"]["dataType"] == "raster", produced["output"]
    body = textwrap.indent(textwrap.dedent("""
        from deep_umbra import accumulated_shadow
        from scout_rasters.raster_algebra import raster_statistics
        model = curio_load_model("model.scout.deep-umbra")
        shadow = accumulated_shadow(input_0, season="summer", model=model, output_file=curio_output_file)
        # What the dataflow's Raster Calculator of statistics computes: the
        # shadow over the ground, the heights as the mask.
        metrics = raster_statistics((shadow, input_0), where=lambda height: height < 1.08)
        print(shadow.crs.to_epsg(), shadow.width, shadow.height)
        print(round(float(metrics["mean"].iloc[0]), 2))
        return shadow
    """).strip("\n"), "    ")
    result = assert_ran(_request("/exec", {
        "code": body + "\n",
        "file_path": produced["output"]["path"],
        "nodeType": "model.scout.deep-umbra/accumulated-shadow",
        "dataType": produced["output"]["dataType"],
        "user_key": USER_KEY,
        "save_dataset": False,
        # Its own module, then Rasterization's, which the package names in
        # dependencies.packages, as the backend hands them on.
        "package_modules": [
            {"root": SHADOW_SOURCES, "names": ["deep_umbra"]},
            {"root": SCOUT_RASTERS_SOURCES, "names": [SCOUT_RASTERS_MODULE]},
        ],
        "models": {DEEP_UMBRA: model_folder},
    }), "running Deep Umbra")
    grid, mean = printed(result).splitlines()[-2:]
    assert grid == "3395 512 512", grid
    # SCOUT's A_shadows_metric.csv holds 128.63593; the tolerance is the
    # proof's (test_scout_shadow.py): Deep Umbra's output moves with
    # onnxruntime's thread count above 16.
    assert abs(float(mean) - 128.63593) <= 0.1, mean
    assert result["output"]["dataType"] == "raster", result["output"]


#: Local Relief, the example model package: in the image beside the guide that
#: brings a model to Curio, and where a pip install would download a model
#: package's weight, copied there by the job's seed step.
LOCAL_RELIEF = "model.example.local-relief"


@pytest.mark.parametrize("model_folder", [
    LAUNCH_DIR + "/docs/bring-your-own-model/" + LOCAL_RELIEF + "@1",
    FETCHED_RELEASE + "/packages/" + LOCAL_RELIEF + "@1",
], ids=["in the image", "fetched"])
def test_a_model_packages_weights_run_as_the_exec_user(model_folder):
    """``curio_load_model`` on a model package, as the execution user: the
    package's folder is staged as a model folder is, its manifest's model block
    names the graph under ``models/``, and onnxruntime runs it. A 25 m tower
    on flat ground stands 24 m above the mean of its 5 by 5 cells."""
    body = textwrap.indent(textwrap.dedent("""
        import numpy as np
        import onnxruntime as ort

        model = curio_load_model("model.example.local-relief")
        session = ort.InferenceSession(model.path, providers=["CPUExecutionProvider"])
        heights = np.zeros((9, 9), dtype=np.float32)
        heights[4, 4] = 25.0
        (relief,) = session.run(None, {"height": heights[np.newaxis, np.newaxis]})
        print(round(float(relief[0, 0, 4, 4]), 4))
        print(model.folder.startswith(%r))
    """ % model_folder).strip("\n"), "    ")
    result = assert_ran(_request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": "model.example.local-relief/local-relief",
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "models": {LOCAL_RELIEF: model_folder},
    }), "running Local Relief")
    relief, given_the_source = printed(result).splitlines()[-2:]
    assert relief == "24.0", relief
    assert given_the_source == "False", "the child was handed the package's own folder, not a staged copy"


# ---------------------------------------------------------------------------
# A shipped raster example's reads, each in a process of its own
# ---------------------------------------------------------------------------

#: The quad-cities flood example's depth with NbS for 2020 to 2050, as it ships.
FLOOD_DEPTH_ID = "data.scout.flood-depth-2020-2050-nbs"
FLOOD_DEPTH = LAUNCH_DIR + "/datasets/" + FLOOD_DEPTH_ID + "@1/data/flood-depth-2020-2050-nbs.tif"
#: The example's region, west, south, east and north: SCOUT's whole grid.
FLOOD_REGION = (-90.6879323, 41.4150156, -90.4252158, 41.6242105)
#: What the example's maps ask ``/raster`` for: the most an Autark node loads.
AUTARK_MAX_CELLS = 4096 * 4096
AUTARK_MAX_SIDE = 8192
#: How a GeoTIFF starts, in either byte order.
TIFF_STARTS = (b"II*\x00", b"MM\x00*")


def _file_of(path, payload=None, *, timeout=180):
    """``(status, headers, body)`` of a call of the sandbox that answers with
    a file: a GET, or a POST of the JSON *payload*."""
    headers = {"X-Curio-Sandbox-Token": TOKEN} if TOKEN else {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE_URL + path, data=data, headers=headers,
                                     method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def test_a_shipped_raster_examples_reads_are_made_as_the_exec_user_within_a_reads_budget():
    """The quad-cities flood example's depth, as its loader reads it, is
    served to its map whole, as the map asks for it, and its Export as a zip
    is made: each read in a process of its own, as the execution user,
    within a read's memory budget."""
    import io
    import urllib.parse
    import zipfile

    body = textwrap.indent(textwrap.dedent("""
        src = curio_load_data(%r, bounds=%r)
        print(src.width, src.height, src.crs.to_epsg())
        return src
    """ % (FLOOD_DEPTH_ID, FLOOD_REGION)).strip("\n"), "    ")
    loaded = assert_ran(_request("/exec", {
        "code": body + "\n",
        "file_path": "",
        "nodeType": NODE_TYPE,
        "dataType": "",
        "user_key": USER_KEY,
        "save_dataset": False,
        "dataset_paths": {FLOOD_DEPTH_ID: FLOOD_DEPTH},
    }), "loading the example's flood depth")
    assert loaded["output"]["dataType"] == "raster", loaded["output"]
    width, height, epsg = printed(loaded).splitlines()[-1].split()

    status, headers, served = _file_of("/raster?" + urllib.parse.urlencode({
        "fileName": loaded["output"]["path"], "maxCells": AUTARK_MAX_CELLS, "maxSide": AUTARK_MAX_SIDE,
    }))
    assert status == 200, served[:500]
    assert served[:4] in TIFF_STARTS, served[:16]
    meta = json.loads(headers.get("X-Curio-Raster"))
    assert [str(meta["width"]), str(meta["height"]), meta["crs"]] == [width, height, "EPSG:" + epsg], meta

    status, _headers, zipped = _file_of("/read", {
        "kind": "bundle.zip",
        "files": [{"path": FLOOD_DEPTH}],
        "options": {"of": "layers", "layers": [{"name": "Depth with NbS", "format": "geotiff"}]},
    })
    assert status == 200, zipped[:500]
    with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
        tifs = [name for name in archive.namelist() if name.endswith(".tif")]
        assert len(tifs) == 1, archive.namelist()
        assert archive.read(tifs[0])[:4] in TIFF_STARTS
