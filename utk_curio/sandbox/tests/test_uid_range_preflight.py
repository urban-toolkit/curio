"""Diagnostic only, on tmp/uid-range-preflight (step 18.4's pre-flight; never
merged): what a process whose uid has no passwd entry meets, before 18.4.3
runs each account's node code, Node and pip as a uid of its own, 2,000,000
plus the user id.

As root in the CI image, the test:

1. reads the kernel's uid map and the runner, and forks a child per uid at
   the range's ends that only drops to it;
2. forks a child that drops to uid and gid 2000041 with ``setgroups([])``,
   ``setgid`` and ``setuid`` (``seccomp_filter.drop_privileges``' calls, each
   checked after). The child runs each probe in a subprocess of its own, at
   most 60 s each, three ways:

   - ``no-home``: no HOME, USER, LOGNAME or TMPDIR;
   - ``home``: HOME a fresh folder the test made and handed to that uid;
   - ``design-env``: what a child would hold under 18.4.3: HOME and TMPDIR
     folders of its own, USER and LOGNAME ``curio-<uid>``, and the
     NUMBA_CACHE_DIR ``child.point_numba_at_scratch`` sets today;
3. models the zygote: a root process warms up as the zygote does
   (``Zygote.warm_up``), then drops in-process, takes ``design-env``'s values
   and probes in-process, so what the zygote resolved as root before its
   first fork shows;
4. scans the image's site-packages and node_modules for lookups of the user;
5. runs step 2 as curio-exec, which has a passwd entry: the control.

The unit job's run step stops at 25 minutes, and a stopped step prints
nothing pytest captured, so the phases run in that order and each takes only
what is left of 16 minutes; one that is not reached says so.

It ends with ``pytest.fail`` carrying every result, so the job's log and JUnit
keep them. Nothing reaches an outside site, nothing is installed, and every
folder and file it makes is removed.
"""

import contextlib
import json
import mmap
import os
import pwd
import re
import select
import shutil
import signal
import site
import subprocess
import sys
import tempfile
import time
import traceback

import pytest

MARK = "UID_PREFLIGHT"
PROBE_MARK = "PROBE_RESULT "
RANGE_UID = 2_000_041
# 18.4's range: the guest account, the first account's uid, the reserved uid,
# the first visitor's and the last visitor's.
RANGE_ENDS = (2_000_000, 2_000_041, 18_777_215, 18_777_216, 35_554_431)
RANGE_LOW, RANGE_HIGH = 2_000_000, 35_554_431
EXEC_USER = "curio-exec"
PROBE_TIMEOUT = 60
MODEL_TIMEOUT = 180
TOTAL_S = 16 * 60
CHILD_MAX_S = 8 * 60
SWITCH_MAX_S = 30
SCAN_MAX_S = 4 * 60
VARIANTS = ("no-home", "home", "design-env")
PYTHON_PROBES = ("identity", "torch", "matplotlib", "huggingface_hub", "numba", "duckdb")
# child.NUMBA_CACHE_DIRNAME, the folder point_numba_at_scratch names.
NUMBA_CACHE_DIRNAME = "numba-cache"
KEY_PYTHON = ("torch", "transformers", "huggingface_hub", "matplotlib", "geopandas", "pyproj",
              "rasterio", "duckdb", "sklearn")
KEY_NODE_PREFIX = "@urban-toolkit/"
KEY_FILES_CAP = 80


# ---------------------------------------------------------------------------
# What each probe runs, as a program of its own
# ---------------------------------------------------------------------------

PROBE_PROGRAM = r'''
import importlib
import json
import os
import sys
import time


def kind(exc):
    cls = type(exc)
    if cls.__module__ == "builtins":
        return cls.__qualname__
    return cls.__module__ + "." + cls.__qualname__


def attempt(results, name, call):
    began = time.perf_counter()
    try:
        value = call()
    except BaseException as exc:  # a probe records whatever it raised
        entry = {"error": kind(exc) + ": " + str(exc)[:500]}
    else:
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            value = repr(value)
        entry = {"ok": value}
    entry["s"] = round(time.perf_counter() - began, 3)
    results[name] = entry


def identity(results, module_folder):
    import getpass
    import pwd
    import tempfile
    from pathlib import Path

    def entry():
        found = pwd.getpwuid(os.getuid())
        return [found.pw_name, found.pw_dir]

    attempt(results, "getpass.getuser()", getpass.getuser)
    attempt(results, "pwd.getpwuid(os.getuid())", entry)
    attempt(results, "os.getlogin()", os.getlogin)
    attempt(results, "Path.home()", lambda: str(Path.home()))
    attempt(results, "os.path.expanduser('~')", lambda: os.path.expanduser("~"))
    attempt(results, "tempfile.tempdir, as held", lambda: tempfile.tempdir)
    attempt(results, "tempfile.gettempdir()", tempfile.gettempdir)


def torch_probe(results, module_folder):
    attempt(results, "import torch", lambda: importlib.import_module("torch").__version__)
    found = None
    for name in ("torch._inductor.runtime.cache_dir_utils", "torch._inductor.runtime.runtime_utils",
                 "torch._inductor.utils", "torch._inductor.codecache"):
        try:
            module = importlib.import_module(name)
        except BaseException:  # the next place is tried
            continue
        if callable(getattr(module, "cache_dir", None)):
            found = module
            break
    results["inductor's cache_dir"] = {"ok": None if found is None else found.__name__ + ".cache_dir"}
    if found is not None:
        if callable(getattr(found, "default_cache_dir", None)):
            attempt(results, "inductor default_cache_dir()", found.default_cache_dir)
        attempt(results, "inductor cache_dir()", found.cache_dir)
    attempt(results, "torch.hub.get_dir()", lambda: importlib.import_module("torch.hub").get_dir())


def matplotlib_probe(results, module_folder):
    attempt(results, "import matplotlib", lambda: importlib.import_module("matplotlib").__version__)
    attempt(results, "matplotlib.get_configdir()", lambda: importlib.import_module("matplotlib").get_configdir())
    attempt(results, "matplotlib.get_cachedir()", lambda: importlib.import_module("matplotlib").get_cachedir())
    attempt(results, "import matplotlib.font_manager",
            lambda: importlib.import_module("matplotlib.font_manager").__name__)
    attempt(results, "MPLCONFIGDIR afterwards", lambda: os.environ.get("MPLCONFIGDIR"))


def huggingface_probe(results, module_folder):
    attempt(results, "import huggingface_hub", lambda: importlib.import_module("huggingface_hub").__version__)
    for name in ("HF_HOME", "HF_HUB_CACHE", "HF_TOKEN_PATH"):
        attempt(results, "constants." + name,
                lambda name=name: getattr(importlib.import_module("huggingface_hub.constants"), name))
    attempt(results, "HF_HUB_CACHE, absolute",
            lambda: os.path.abspath(importlib.import_module("huggingface_hub.constants").HF_HUB_CACHE))


def numba_probe(results, module_folder):
    attempt(results, "import numba", lambda: importlib.import_module("numba").__version__)
    attempt(results, "numba.config.CACHE_DIR", lambda: importlib.import_module("numba").config.CACHE_DIR)
    attempt(results, "numba's user-wide cache folder",
            lambda: importlib.import_module("numba.misc.appdirs").AppDirs(
                appname="numba", appauthor=False).user_cache_dir)

    def cached():
        if module_folder not in sys.path:
            sys.path.insert(0, module_folder)
        module = importlib.import_module("uid_preflight_numba")
        module.plus_one(1)
        cache = module.plus_one._cache
        path = getattr(cache, "cache_path", None) or getattr(cache, "_cache_path", None)
        return os.path.abspath(path) if path else repr(cache)

    attempt(results, "a cached njit's cache folder, its source in a folder it cannot write", cached)


def duckdb_probe(results, module_folder):
    attempt(results, "import duckdb", lambda: importlib.import_module("duckdb").__version__)

    def query(sql):
        def run():
            connection = importlib.import_module("duckdb").connect()
            try:
                return connection.execute(sql).fetchall()[0][0]
            finally:
                connection.close()
        return run

    attempt(results, 'duckdb.connect().execute("select 1")', query("select 1"))
    attempt(results, "home_directory", query("select current_setting('home_directory')"))
    attempt(results, "extension_directory", query("select current_setting('extension_directory')"))


PROBES = {
    "identity": identity,
    "torch": torch_probe,
    "matplotlib": matplotlib_probe,
    "huggingface_hub": huggingface_probe,
    "numba": numba_probe,
    "duckdb": duckdb_probe,
}


def ran_as():
    return {"uid": os.getuid(), "euid": os.geteuid(), "gid": os.getgid(), "groups": os.getgroups()}


if __name__ == "__main__":
    found = {}
    PROBES[sys.argv[1]](found, sys.argv[2])
    print("PROBE_RESULT " + json.dumps({"ran_as": ran_as(), "results": found}), flush=True)
'''

# The zygote, modelled: a root process that warms up as Zygote.warm_up does,
# drops in-process as a child does, takes the values 18.4.3's confine would
# set, and runs every probe in-process. Its arguments: uid, HOME, TMPDIR, the
# work folder, the numba module's folder, and PROBE_PROGRAM's source.
ZYGOTE_MODEL = r'''
import json
import os
import sys
import tempfile

uid, home, tmp, work, module_folder, probes_source = (
    int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6])
watched = ("torch", "matplotlib", "huggingface_hub", "numba", "duckdb", "transformers",
           "rasterio", "pyproj", "geopandas", "sklearn")

from utk_curio.sandbox.isolation import child, zygote

zygote.Zygote("unused.sock").warm_up()
report = {"before the drop": {
    "HOME": os.environ.get("HOME"),
    "USER": os.environ.get("USER"),
    "tempfile.tempdir": tempfile.tempdir,
    "imported by the warm-up": [name for name in watched if name in sys.modules],
}}
step = "setgroups([])"
try:
    os.setgroups([])
    step = "setgid"
    os.setgid(uid)
    step = "setuid"
    os.setuid(uid)
except OSError as exc:
    report["drop"] = {"took": False, "failed_at": step, "error": repr(exc)}
else:
    report["drop"] = {"took": os.getresuid() == (uid,) * 3 and not os.getgroups(),
                      "resuid": list(os.getresuid()), "groups": os.getgroups()}
    os.environ.update(HOME=home, TMPDIR=tmp, USER="curio-%d" % uid, LOGNAME="curio-%d" % uid)
    os.chdir(work)
    child.point_numba_at_scratch(tmp)
    namespace = {"__name__": "uid_preflight_probes"}
    exec(compile(probes_source, "<uid-preflight-probes>", "exec"), namespace)
    results = {}
    for name, probe in namespace["PROBES"].items():
        results[name] = {}
        probe(results[name], module_folder)
    report["ran_as"] = namespace["ran_as"]()
    report["results"] = results
print("PROBE_RESULT " + json.dumps(report, default=str), flush=True)
'''

# The brief's line, as written, then one that catches each call.
NODE_BRIEF = (
    "console.log(JSON.stringify([require('os').homedir(), "
    "(()=>{try{return require('os').userInfo()}catch(e){return String(e)}})()]))"
)
NODE_CAUGHT = (
    "const os=require('os');"
    "const t=f=>{try{return f()}catch(e){return 'threw: '+String(e)}};"
    "console.log(JSON.stringify({uid:process.getuid(),gid:process.getgid(),"
    "homedir:t(()=>os.homedir()),userInfo:t(()=>os.userInfo()),tmpdir:t(()=>os.tmpdir())}))"
)

# A library function numba caches, kept in a folder the uid can read but not
# write, so numba looks past the folder beside its source.
NUMBA_MODULE = (
    "import numba\n"
    "\n"
    "\n"
    "@numba.njit(cache=True)\n"
    "def plus_one(x):\n"
    "    return x + 1\n"
)


# ---------------------------------------------------------------------------
# Time, processes and the drop
# ---------------------------------------------------------------------------

class _Clock:
    def __init__(self, total):
        self.end = time.monotonic() + total

    def left(self):
        return self.end - time.monotonic()


def _phase(results, name, clock, needs, run):
    """Put *run()*'s result in *results* under *name* when at least *needs*
    seconds are left, else say it was not reached."""
    if clock.left() < needs:
        results[name] = {"not_reached": f"{round(clock.left())} s left of the test's {TOTAL_S}"}
        return
    try:
        results[name] = run()
    except Exception:  # noqa: BLE001 - one phase's failure keeps the others' results
        results[name] = {"error": traceback.format_exc()[-2000:]}


def _run(argv, env, cwd, timeout):
    """Run *argv* in a session of its own for at most *timeout* seconds: its
    exit, time and output."""
    began = time.monotonic()
    try:
        proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
    except OSError as exc:
        return {"started": False, "error": f"{type(exc).__name__}: {exc}"}
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
            with contextlib.suppress(OSError):
                proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=5)
    return {"exit": proc.returncode, "timed_out": timed_out, "s": round(time.monotonic() - began, 2),
            "stdout": out.decode("utf-8", "replace"), "stderr": err.decode("utf-8", "replace")}


def _summary(raw):
    summary = {key: raw[key] for key in ("started", "error", "exit", "timed_out", "s") if key in raw}
    if raw.get("stdout", "").strip():
        summary["stdout"] = raw["stdout"].strip()[-1500:]
    if raw.get("stderr", "").strip():
        summary["stderr_tail"] = raw["stderr"].strip()[-1200:]
    return summary


def _python_summary(raw):
    summary = {key: raw[key] for key in ("started", "error", "exit", "timed_out", "s") if key in raw}
    found = None
    for line in raw.get("stdout", "").splitlines():
        if line.startswith(PROBE_MARK):
            with contextlib.suppress(ValueError):
                found = json.loads(line[len(PROBE_MARK):])
    if found is None:
        summary["stdout"] = raw.get("stdout", "").strip()[-1000:]
    else:
        summary.update(found)
    if raw.get("stderr", "").strip():
        summary["stderr_tail"] = raw["stderr"].strip()[-800:]
    return summary


def _ids():
    return {"resuid": list(os.getresuid()), "resgid": list(os.getresgid()), "groups": os.getgroups()}


def _drop(uid, gid):
    """``seccomp_filter.drop_privileges``' calls, one at a time so a refusal
    names its call, then its check."""
    step = "setgroups([])"
    try:
        os.setgroups([])
        step = f"setgid({gid})"
        os.setgid(gid)
        step = f"setuid({uid})"
        os.setuid(uid)
    except OSError as exc:
        return {"took": False, "failed_at": step, "error": f"{type(exc).__name__}: {exc}",
                "errno": exc.errno}
    ids = _ids()
    ids["took"] = ids["resuid"] == [uid] * 3 and ids["resgid"] == [gid] * 3 and not ids["groups"]
    return ids


def _send(fd, record):
    data = (json.dumps(record, separators=(",", ":"), default=str) + "\n").encode("utf-8")
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def _as(uid, gid, work, deadline):
    """Fork a child that drops to *uid* and *gid* with no other group, then
    sends its drop and each record *work()* yields as a line of JSON. The
    parent reads them for at most *deadline* seconds, then kills the child.
    Returns the records and how the child ended."""
    read_end, write_end = os.pipe()
    pid = os.fork()
    if pid == 0:
        code = 0
        try:
            os.close(read_end)
            drop = _drop(uid, gid)
            _send(write_end, {"drop": drop})
            if drop["took"]:
                for record in work():
                    _send(write_end, record)
        except BaseException:  # noqa: BLE001 - the child reports and leaves
            code = 1
            with contextlib.suppress(BaseException):
                _send(write_end, {"child_error": traceback.format_exc()[-1500:]})
        finally:
            os._exit(code)
    os.close(write_end)
    received = bytearray()
    timed_out = False
    end = time.monotonic() + deadline
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                timed_out = True
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
                break
            ready, _, _ = select.select([read_end], [], [], min(left, 5.0))
            if not ready:
                continue
            chunk = os.read(read_end, 1 << 16)
            if not chunk:
                break
            received.extend(chunk)
    finally:
        os.close(read_end)
    _, status = os.waitpid(pid, 0)
    records = []
    for line in received.decode("utf-8", "replace").splitlines():
        with contextlib.suppress(ValueError):
            records.append(json.loads(line))
    return records, {"exit": os.waitstatus_to_exitcode(status), "timed_out": timed_out}


# ---------------------------------------------------------------------------
# Folders, environments and the probes
# ---------------------------------------------------------------------------

def _places(uid, gid, made, variants=VARIANTS):
    """A fresh folder per variant, each with work, home and tmp folders, all
    0700 and handed to *uid* and *gid*."""
    places = {}
    for variant in variants:
        base = tempfile.mkdtemp(prefix=f"uid-preflight-{uid}-{variant}-", dir="/tmp")
        made.append(base)
        place = {}
        for part in ("work", "home", "tmp"):
            path = os.path.join(base, part)
            os.mkdir(path, 0o700)
            os.chown(path, uid, gid)
            place[part] = path
        os.chown(base, uid, gid)
        places[variant] = place
    return places


def _numba_folder(made):
    folder = tempfile.mkdtemp(prefix="uid-preflight-numba-", dir="/tmp")
    made.append(folder)
    path = os.path.join(folder, "uid_preflight_numba.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(NUMBA_MODULE)
    os.chmod(path, 0o644)
    os.chmod(folder, 0o755)
    return folder


def _environment(variant, uid, place):
    env = {"PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
    if variant != "no-home":
        env["HOME"] = place["home"]
    if variant == "design-env":
        env["TMPDIR"] = place["tmp"]
        env["USER"] = env["LOGNAME"] = f"curio-{uid}"
        env["NUMBA_CACHE_DIR"] = os.path.join(place["tmp"], NUMBA_CACHE_DIRNAME)
    return env


def _owned_in_tmp(uid):
    found = []
    with contextlib.suppress(OSError):
        for name in os.listdir("/tmp"):
            with contextlib.suppress(OSError):
                if os.lstat(os.path.join("/tmp", name)).st_uid == uid:
                    found.append(name)
    return found


def _tree(root, depth=4, limit=40):
    """The entries under *root*, *depth* levels down, at most *limit*."""
    found = []
    for current, dirs, files in os.walk(root):
        relative = os.path.relpath(current, root)
        level = 0 if relative == "." else relative.count(os.sep) + 1
        dirs.sort()
        for name in [entry + "/" for entry in dirs] + sorted(files):
            found.append(name if relative == "." else os.path.join(relative, name))
            if len(found) >= limit:
                return found + ["..."]
        if level + 1 >= depth:
            dirs[:] = []
    return found


def _probes(uid, places, numba_folder, node, stop_at):
    """The child's work, once it is *uid*: every probe in each variant, a
    record per variant."""
    for variant in VARIANTS:
        place = places[variant]
        env = _environment(variant, uid, place)
        before = set(_owned_in_tmp(uid))
        commands = [(name, [sys.executable, "-c", PROBE_PROGRAM, name, numba_folder], True)
                    for name in PYTHON_PROBES]
        if node is not None:
            commands.append(("node, the brief's line", [node, "-e", NODE_BRIEF], False))
            commands.append(("node, each call caught", [node, "-e", NODE_CAUGHT], False))
        commands.append(("python -m pip --version", [sys.executable, "-m", "pip", "--version"], False))
        probes = {}
        for name, argv, is_python in commands:
            if time.monotonic() > stop_at:
                probes[name] = {"not_reached": "the child's time ran out"}
                continue
            raw = _run(argv, env, place["work"], PROBE_TIMEOUT)
            probes[name] = _python_summary(raw) if is_python else _summary(raw)
        if node is None:
            probes["node"] = {"error": "no node on the PATH"}
        yield {"variant": variant, "child_ids": _ids(),
               "env": {key: value for key, value in env.items() if key != "PATH"},
               "probes": probes, "new_in_tmp": sorted(set(_owned_in_tmp(uid)) - before)}


def _probe_account(uid, gid, made, numba_folder, node, clock):
    places = _places(uid, gid, made)
    deadline = max(1.0, min(CHILD_MAX_S, clock.left() - 5))
    stop_at = time.monotonic() + deadline - (PROBE_TIMEOUT + 15)
    records, ended = _as(uid, gid, lambda: _probes(uid, places, numba_folder, node, stop_at), deadline)
    run = {"child": ended}
    for record in records:
        variant = record.pop("variant", None)
        if variant is None:
            run.update(record)
            continue
        record["left_in_its_folders"] = {part: _tree(places[variant][part])
                                         for part in ("work", "home", "tmp")}
        run[variant] = record
    return run


def _zygote_model(uid, made, numba_folder, clock):
    place = _places(uid, uid, made, ("zygote-model",))["zygote-model"]
    raw = _run([sys.executable, "-c", ZYGOTE_MODEL, str(uid), place["home"], place["tmp"], place["work"],
                numba_folder, PROBE_PROGRAM],
               dict(os.environ), os.getcwd(), max(1.0, min(MODEL_TIMEOUT, clock.left() - 5)))
    summary = _python_summary(raw)
    summary["left_in_its_folders"] = {part: _tree(place[part]) for part in ("work", "home", "tmp")}
    return summary


def _switch(uid, clock):
    records, ended = _as(uid, uid, lambda: iter(()), max(1.0, min(SWITCH_MAX_S, clock.left() - 5)))
    drop = next((record["drop"] for record in records if "drop" in record), None)
    return {"drop": drop, "child": ended}


def _clear_tmp(uids, before, made):
    """Remove what the uids left in /tmp outside the test's folders, and say what."""
    left = {}
    for uid in uids:
        new = sorted(name for name in _owned_in_tmp(uid)
                     if name not in before[uid] and os.path.join("/tmp", name) not in made)
        left[str(uid)] = new
        for name in new:
            path = os.path.join("/tmp", name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                with contextlib.suppress(OSError):
                    os.unlink(path)
    return left


# ---------------------------------------------------------------------------
# The host
# ---------------------------------------------------------------------------

def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError as exc:
        return f"unreadable: {exc}"


def _lines(path):
    return [" ".join(line.split()) for line in _text(path).splitlines()]


def _exec_account():
    try:
        entry = pwd.getpwnam(EXEC_USER)
    except KeyError:
        return None
    return entry.pw_uid, entry.pw_gid, entry.pw_dir


def _host(node):
    status = {}
    for line in _text("/proc/self/status").splitlines():
        key, _, value = line.partition(":")
        if key in ("CapPrm", "CapEff", "CapBnd", "NoNewPrivs", "Seccomp", "Seccomp_filters"):
            status[key] = value.strip()
    release = {}
    for line in _text("/etc/os-release").splitlines():
        key, _, value = line.partition("=")
        if key in ("PRETTY_NAME", "VERSION_ID"):
            release[key] = value.strip('"')
    node_version = None
    if node is not None:
        node_version = _summary(_run([node, "--version"], dict(os.environ), "/", 30)).get("stdout")
    return {
        "uname": list(os.uname()),
        "uid_map": _lines("/proc/self/uid_map"),
        "gid_map": _lines("/proc/self/gid_map"),
        "setgroups": _text("/proc/self/setgroups"),
        "status": status,
        "protected_hardlinks": _text("/proc/sys/fs/protected_hardlinks"),
        "os_release": release,
        "python": sys.version.split()[0],
        "node": [node, node_version],
        "uid": os.getuid(),
        "runner": {name: os.environ.get(name) for name in (
            "RUNNER_NAME", "RUNNER_ENVIRONMENT", "RUNNER_OS", "ImageOS", "GITHUB_RUN_ID", "HOSTNAME")},
        "passwd_entries_in_range": sorted([entry.pw_name, entry.pw_uid] for entry in pwd.getpwall()
                                          if RANGE_LOW <= entry.pw_uid <= RANGE_HIGH),
        "curio_exec": _exec_account(),
    }


# ---------------------------------------------------------------------------
# The scan of the image's libraries
# ---------------------------------------------------------------------------

_TEXT_PATTERNS = (
    ("getpass.getuser", re.compile(rb"getpass\.getuser\b")),
    ("getuser imported from getpass", re.compile(rb"from\s+getpass\s+import\b[^\n]*\bgetuser\b")),
    ("getpwuid", re.compile(rb"getpwuid")),
    ("os.getlogin", re.compile(rb"os\.getlogin\b")),
    ("userInfo(", re.compile(rb"userInfo\(")),
)
_FIRST_LOOK = (b"getuser", b"getpwuid", b"getlogin", b"userInfo(")
_SYMBOLS = (b"getpwuid", b"getlogin")


def _scan_roots():
    roots = [("python", path) for path in site.getsitepackages()]
    node = shutil.which("node")
    if node:
        prefix = os.path.dirname(os.path.dirname(os.path.realpath(node)))
        roots.append(("node", os.path.join(prefix, "lib", "node_modules")))
    from utk_curio.sandbox.util import node_runtime

    roots.append(("node", str(node_runtime.node_modules_dir())))
    seen, kept = set(), []
    for kind, path in roots:
        real = os.path.realpath(path)
        if os.path.isdir(real) and real not in seen:
            seen.add(real)
            kept.append((kind, real))
    return kept


def _package_of(relative, kind):
    parts = relative.split(os.sep)
    top = parts[0]
    if kind == "python":
        if top == "__pycache__" or top.endswith((".dist-info", ".egg-info")):
            return None
        return top[:-3] if top.endswith(".py") else top
    if top.startswith("."):
        return None
    if top.startswith("@") and len(parts) > 2:
        return top + "/" + parts[1]
    return top


def _text_hits(path):
    with open(path, "rb") as handle:
        data = handle.read()
    if not any(word in data for word in _FIRST_LOOK):
        return []
    found = []
    for number, line in enumerate(data.split(b"\n"), 1):
        for name, pattern in _TEXT_PATTERNS:
            if pattern.search(line):
                found.append((number, name))
    return found


def _symbols_in(path):
    if os.path.getsize(path) == 0:
        return []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as view:
        return [symbol.decode() for symbol in _SYMBOLS if view.find(symbol) != -1]


def _is_key(package, kind):
    return package in KEY_PYTHON if kind == "python" else package.startswith(KEY_NODE_PREFIX)


def _scan_root(kind, root, stop_at):
    texts = (".py",) if kind == "python" else (".js", ".mjs", ".cjs")
    lines, binaries, key_files = {}, {}, {}
    if kind == "python":
        for key in KEY_PYTHON:
            if os.path.isdir(os.path.join(root, key)):
                key_files[key] = []
    else:
        scope = os.path.join(root, KEY_NODE_PREFIX.rstrip("/"))
        if os.path.isdir(scope):
            for name in sorted(os.listdir(scope)):
                key_files[KEY_NODE_PREFIX + name] = []
    counted = {"text_files": 0, "binary_files": 0, "unreadable": 0}
    truncated = False
    for current, dirs, files in os.walk(root):
        if time.monotonic() > stop_at:
            truncated = True
            break
        dirs.sort()
        for name in sorted(files):
            is_text = name.endswith(texts)
            is_binary = not is_text and (name.endswith((".so", ".node")) or ".so." in name)
            path = os.path.join(current, name)
            if not (is_text or is_binary) or os.path.islink(path):
                continue
            relative = os.path.relpath(path, root)
            package = _package_of(relative, kind)
            if package is None:
                continue
            try:
                found = _text_hits(path) if is_text else _symbols_in(path)
            except (OSError, ValueError):
                counted["unreadable"] += 1
                continue
            counted["text_files" if is_text else "binary_files"] += 1
            if not found:
                continue
            if is_text:
                tally = lines.setdefault(package, {})
                for _, pattern in found:
                    tally[pattern] = tally.get(pattern, 0) + 1
                entries = [f"{relative}:{number}: {pattern}" for number, pattern in found]
            else:
                tally = binaries.setdefault(package, {})
                for symbol in found:
                    tally[symbol] = tally.get(symbol, 0) + 1
                entries = [f"{relative} (binary: {', '.join(found)})"]
            if _is_key(package, kind):
                kept = key_files.setdefault(package, [])
                kept.extend(entries[:max(0, KEY_FILES_CAP - len(kept))])
    totals = {}
    for tally in lines.values():
        for pattern, count in tally.items():
            total = totals.setdefault(pattern, {"lines": 0, "packages": 0})
            total["lines"] += count
            total["packages"] += 1
    return {"kind": kind, **counted, "truncated": truncated, "text_totals": totals,
            "text_lines_by_package": lines, "binary_files_by_package": binaries,
            "key_package_files": key_files}


def _scan(roots, budget):
    began = time.monotonic()
    stop_at = began + budget
    report = {"roots": {}}
    for kind, root in roots:
        if time.monotonic() > stop_at:
            report["roots"][root] = {"not_reached": True}
            continue
        report["roots"][root] = _scan_root(kind, root, stop_at)
    report["seconds"] = round(time.monotonic() - began, 1)
    return report


# ---------------------------------------------------------------------------
# The test
# ---------------------------------------------------------------------------

def test_what_a_uid_with_no_passwd_entry_meets():
    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("the preflight drops from root on Linux: it runs in the unit job's sandbox suite on CI")
    clock = _Clock(TOTAL_S)
    node = shutil.which("node")
    control = _exec_account()
    uids = [RANGE_UID] + ([control[0]] if control else [])
    before = {uid: set(_owned_in_tmp(uid)) for uid in uids}
    results = {}
    made = []
    try:
        _phase(results, "host", clock, 0, lambda: _host(node))
        _phase(results, "switch", clock, 10,
               lambda: {str(uid): _switch(uid, clock) for uid in RANGE_ENDS})
        numba_folder = _numba_folder(made)
        _phase(results, f"as {RANGE_UID}", clock, 90,
               lambda: _probe_account(RANGE_UID, RANGE_UID, made, numba_folder, node, clock))
        _phase(results, f"zygote model, as {RANGE_UID}", clock, 60,
               lambda: _zygote_model(RANGE_UID, made, numba_folder, clock))
        _phase(results, "scan", clock, 30,
               lambda: _scan(_scan_roots(), max(10.0, min(SCAN_MAX_S, clock.left() - 10))))
        if control is None:
            results["control"] = f"no {EXEC_USER} account in the image"
        else:
            _phase(results, f"as {control[0]} ({EXEC_USER}, the control)", clock, 90,
                   lambda: _probe_account(control[0], control[1], made, numba_folder, node, clock))
    finally:
        results["left_in_tmp_outside_its_folders"] = _clear_tmp(uids, before, made)
        for path in made:
            shutil.rmtree(path, ignore_errors=True)
    results["seconds"] = round(TOTAL_S - clock.left(), 1)
    line = MARK + " " + json.dumps(results, separators=(",", ":"), default=str)
    print(line, flush=True)
    pytest.fail(line)
