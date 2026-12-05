"""Node code loads a model with no code fetched from the Hugging Face Hub.

Transformers 5.25 and later kernelize a model as they load it unless
``USE_HUB_KERNELS`` says not to: for the model's layers on a GPU they fetch
compiled kernels from the Hub, such as ``kernels-community/activation`` for
BERT's GELU, and run them. A node that loads a model onto a GPU would then
fail on a stack without internet access, and anywhere run code Curio never
checked. So every process node code runs in starts with
``USE_HUB_KERNELS=NO``, whatever the environment it starts from held: the
sandbox server, which runs every node itself when isolation is off, as the
launcher starts it and as it is started by hand; the zygote, whose
environment every isolated node inherits (``test_isolation_linux.py`` reads
it inside one); and a JavaScript run's Node.

Then a model loads in a fresh interpreter started with the sandbox server's
environment, and in one started with the zygote's, and Transformers asks the
Hub for no kernel. The interpreter installs the network guard, has
Transformers find the kernels library, which 5.25 and later require, and
stands in for the calls through which Transformers hands its kernels to that
library: each stand-in notes what was asked and fails as the guard would, with
no socket opened. On a CPU no kernel Transformers maps by default replaces a
layer, so the guard alone would see nothing. The same load with the switch
turned on asks, which shows the stand-ins catch what they are meant to.
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import textwrap
import time

import pytest

from utk_curio.sandbox.isolation import node_cgroups

from .test_sandbox_llm_environment import REPO_ROOT, _sandbox_launch_environment

#: Transformers' switch for kernels from the Hugging Face Hub, and the value
#: every process node code runs in starts with.
SWITCH = "USE_HUB_KERNELS"
OFF = "NO"


def _holding(monkeypatch, held):
    """The launcher's own environment holding *held* for the switch, or
    nothing for None."""
    if held is None:
        monkeypatch.delenv(SWITCH, raising=False)
    else:
        monkeypatch.setenv(SWITCH, held)


@pytest.mark.parametrize("held", [None, "YES"], ids=["unset", "YES"])
def test_the_sandbox_server_starts_with_no_kernels_from_the_hub(monkeypatch, held):
    """The sandbox server runs every node itself when isolation is off, a
    local launch's default, and its zygote and each JavaScript run's Node
    start from its environment. The launcher starts it with the switch off,
    whatever the launcher's own environment held: the switch is no setting."""
    _holding(monkeypatch, held)

    env = _sandbox_launch_environment(monkeypatch)

    assert env.get(SWITCH) == OFF, (
        f"the launcher starts the sandbox server with {SWITCH}={env.get(SWITCH)!r} when its own "
        f"environment holds {held!r}; Transformers 5.25 and later then fetch kernels from the "
        "Hugging Face Hub for a model a node loads onto a GPU"
    )


#: Node code that prints what it reads of the switch, and of
#: ``WERKZEUG_RUN_MAIN``, which only the worker of Werkzeug's reloader holds.
READS_THE_SWITCH = (
    "import os\n"
    "print('SWITCH ' + str(os.environ.get('USE_HUB_KERNELS')))\n"
    "print('WORKER ' + str(os.environ.get('WERKZEUG_RUN_MAIN')))\n"
    "return 0\n"
)

#: What the server says as it exits when another process holds the port it
#: was given, with Werkzeug's reloader on or off.
PORT_TAKEN = "Address already in use"


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _log_tail(path, lines=40):
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def _stop(server):
    """Stop *server*, which with the reloader on kills its worker as it
    exits."""
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=10)


def _answers(server, url, log_path):
    """Whether *server* comes to answer ``/live`` at *url*: False once it
    exits. Fails, and stops it, when it has not answered after 180 s."""
    import requests

    deadline = time.monotonic() + 180
    while server.poll() is None:
        with contextlib.suppress(requests.RequestException):
            if requests.get(f"{url}/live", timeout=2).ok:
                return True
        if time.monotonic() > deadline:
            _stop(server)
            pytest.fail(f"the sandbox never answered /live:\n{_log_tail(log_path)}")
        time.sleep(0.25)
    return False


def _start(env, cwd, *, again=False):
    """``python -m utk_curio.sandbox.server`` started in *cwd*, from a shell
    holding *env* and a free port, its output added to ``sandbox.log``
    there: the server and its URL, once it answers ``/live``.

    ``_free_port`` lets the port go before the server binds it, so another
    process may take it in between: the server then exits saying the address
    is in use. A first start then gives ``(None, None)``, for the caller to
    start the server *again*, on another port; any other exit fails."""
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    log_path = cwd / "sandbox.log"
    with open(log_path, "ab") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "utk_curio.sandbox.server"],
            cwd=cwd, env={**env, "FLASK_SANDBOX_PORT": str(port)}, stdout=log, stderr=subprocess.STDOUT,
        )
    answered = _answers(server, url, log_path)
    port_taken = not answered and not again and PORT_TAKEN in log_path.read_text(errors="replace")
    started = " again, after another process took its first start's port" if again else ""
    assert answered or port_taken, (
        f"the sandbox exited with {server.returncode} as it started{started}:\n{_log_tail(log_path)}")
    return (server, url) if answered else (None, None)


@contextlib.contextmanager
def _started_by_hand(env, cwd):
    """A sandbox server started by hand in *cwd*, from a shell holding *env*
    (:func:`_start`): its URL, once it answers ``/live``. It is stopped at
    the end."""
    server, url = _start(env, cwd)
    if server is None:
        server, url = _start(env, cwd, again=True)
    try:
        yield url
    finally:
        _stop(server)


@pytest.mark.parametrize("held", [None, "YES"], ids=["unset", "YES"])
@pytest.mark.parametrize("reloader", ["0", "1"], ids=["reloader off", "reloader on"])
def test_a_sandbox_started_by_hand_runs_its_nodes_with_no_kernels_from_the_hub(reloader, held, tmp_path):
    """A sandbox started by hand, as ``python -m utk_curio.sandbox.server``
    (``docs/ONBOARDING.md``), runs every node itself when isolation is off, a
    local start's default, in the environment its shell gave it. Node code
    run there reads the switch off, whatever the shell held: the server turns
    it off as it starts when run as its entry point (``python -m``, by the
    launcher or by hand).

    A start by hand runs Werkzeug's reloader unless ``FLASK_USE_RELOADER=0``
    says not to, and its nodes then run in the reloader's worker, a process
    the server starts from its own environment, which alone holds
    ``WERKZEUG_RUN_MAIN``. The test starts the server with the reloader off
    and on, and the node says whether it ran in the worker.

    The server runs in the test's own folder, so nothing it writes there,
    such as Flask-Caching's ``flask_cache/``, lands in the checkout. It finds
    Curio through ``PYTHONPATH``, as CI's image holds Curio's source, not an
    install of it.

    Before, only the launcher turned it off, in the environment it starts
    the server with, so a sandbox started by hand ran its nodes with the
    shell's switch: unset, on which Transformers 5.25 and later kernelize a
    model as they load it, or ``YES``."""
    import requests

    # Werkzeug's own variables are its reloader's to set, and the environment
    # may hold FLASK_USE_RELOADER=0, as CI's container does, which each case
    # sets as it says.
    env = {name: value for name, value in os.environ.items()
           if name not in (SWITCH, "CURIO_SANDBOX_TOKEN") and not name.startswith("WERKZEUG_")}
    if held is not None:
        env[SWITCH] = held
    env.update({
        "FLASK_SANDBOX_HOST": "127.0.0.1", "FLASK_USE_RELOADER": reloader,
        "CURIO_ISOLATION": "off", "CURIO_NO_AUTH": "1",
        "CURIO_LAUNCH_CWD": str(tmp_path), "CURIO_SHARED_DATA": str(tmp_path / "data"),
        "PYTHONPATH": REPO_ROOT, "PYTHONUNBUFFERED": "1",
    })

    with _started_by_hand(env, tmp_path) as url:
        answer = requests.post(f"{url}/exec", json={
            "code": textwrap.indent(READS_THE_SWITCH, "    "), "file_path": "", "nodeType": "PYTHON_COMPUTATION",
            "dataType": "", "session_id": "no-hub-kernels", "save_dataset": False,
        }, timeout=300)

    assert answer.status_code == 200, f"/exec answered {answer.status_code}: {answer.text[-2000:]}"
    ran = answer.json()
    assert ran.get("stderr") == "", f"the node failed: {ran.get('stderr')}"
    printed = [line.strip() for line in ran.get("stdout") or []]
    in_the_worker = reloader == "1"
    where = "the reloader's worker" if in_the_worker else "the process started by hand"
    worker = [line[len("WORKER "):] for line in printed if line.startswith("WORKER ")]
    assert worker == ["true" if in_the_worker else "None"], (
        f"with FLASK_USE_RELOADER={reloader}, node code read WERKZEUG_RUN_MAIN as {worker}: it did not run in "
        f"{where}, so this case tests another process than it names"
    )
    read = [line[len("SWITCH "):] for line in printed if line.startswith("SWITCH ")]
    assert read == [OFF], (
        f"node code in {where} of a sandbox started by hand, from a shell holding {SWITCH}={held!r}, reads "
        f"{read}, not [{OFF!r}]: Transformers 5.25 and later then fetch kernels from the Hugging Face Hub for a "
        "model it loads onto a GPU"
    )


@pytest.mark.parametrize("held", [None, "YES"], ids=["unset", "YES"])
@pytest.mark.parametrize("limits, memory_limit", [
    pytest.param({"memory_mb": 4096}, node_cgroups.ADDRESS_SPACE, id="under the address-space cap"),
    pytest.param({"memory_mb": 4096}, node_cgroups.CGROUP, id="in a cgroup"),
    pytest.param({"memory_mb": None}, None, id="with no budget"),
])
def test_the_zygote_gives_every_isolated_node_no_kernels_from_the_hub(limits, memory_limit, held):
    """Every isolated node inherits the zygote's environment, whatever memory
    limit the nodes run under and whatever the sandbox's environment held."""
    from utk_curio.sandbox.isolation import lifecycle

    inherited = {"PATH": "/bin"} if held is None else {"PATH": "/bin", SWITCH: held}

    env = lifecycle.zygote_environment(limits, inherited, memory_limit=memory_limit)

    assert env.get(SWITCH) == OFF, (
        f"the zygote starts with {SWITCH}={env.get(SWITCH)!r} from an environment holding "
        f"{held!r}, and every isolated node inherits it"
    )


def test_a_javascript_runs_node_starts_with_no_kernels_from_the_hub(tmp_path):
    """A JavaScript node's code runs in Node, which starts from the sandbox's
    environment as the zygote does, and may start other processes."""
    from utk_curio.sandbox.util.node_runtime import node_env

    env = node_env({"PATH": "/bin", SWITCH: "YES"}, node_modules=tmp_path)

    assert env.get(SWITCH) == OFF, f"a JavaScript run's Node starts with {SWITCH}={env.get(SWITCH)!r}"


#: Run in a fresh interpreter, its argument a folder to save a model in: a
#: kernel looked up by name, then a tiny BERT made, saved and loaded back, as
#: Transformers 5.25 and later load. Prints one ``RESULT`` line whatever
#: happens: what was asked of the Hub, Transformers' reading of the switch,
#: the class of the model loaded, and what the script raised, if anything.
LOAD_A_MODEL = textwrap.dedent('''
    import json
    import sys

    from utk_curio.backend.tests import netguard

    netguard.install()
    asked = []
    said = {"asked": asked}


    def the_hub(name):
        """A stand-in for *name*, through which Transformers hands its
        kernels to the kernels library, which fetches them from the Hub: it
        notes the call, then fails as the network guard would."""
        def asks(*args, **kwargs):
            asked.append(name)
            raise netguard.NetworkAccessDenied(f"Transformers asked the Hugging Face Hub for kernels: {name}")
        return asks


    try:
        import transformers.integrations.hub_kernels as hub_kernels
        import transformers.modeling_utils as modeling_utils
        from transformers import BertConfig, BertModel

        # As in an image with Transformers 5.25 or later, which require the
        # kernels library, whatever this image holds.
        modeling_utils.is_kernels_available = hub_kernels.is_kernels_available = lambda *args, **kwargs: True
        hub_kernels.get_kernel = the_hub("get_kernel")
        hub_kernels.register_kernel_mapping_transformers = the_hub("register_kernel_mapping_transformers")
        modeling_utils.kernelize = the_hub("kernelize")

        enabled = hub_kernels._kernels_enabled
        if callable(enabled):
            # 5.25 and later read the switch at each call, and kernelize a
            # model as they load it unless the switch says not to.
            said["switch"] = enabled()
            load = {}
        else:
            # Before 5.25 Transformers read the switch once, as it was
            # imported, took it as off when it found no kernels library, and
            # kernelized a model only when asked. As 5.25 and later run, with
            # the library: the switch as Transformers read it at its import,
            # and the load asked by that reading.
            said["switch"] = hub_kernels._kernels_enabled = (
                hub_kernels._TRANSFORMERS_USE_HUB_KERNELS in hub_kernels.ENV_VARS_TRUE_VALUES)
            load = {"use_kernels": said["switch"]}

        # A kernel looked up by name, as Transformers does for a model
        # quantized to fp8: the switch gates it in every version.
        try:
            hub_kernels.lazy_load_kernel("finegrained-fp8", mapping={})
        except netguard.NetworkAccessDenied:
            pass

        folder = sys.argv[1]
        config = BertConfig(vocab_size=32, hidden_size=8, num_hidden_layers=1, num_attention_heads=2,
                            intermediate_size=16, max_position_embeddings=16)
        BertModel(config).save_pretrained(folder)
        model = BertModel.from_pretrained(folder, local_files_only=True, **load)
        said["loaded"] = type(model).__name__
    except BaseException as error:
        said["raised"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        print("RESULT " + json.dumps(said), flush=True)
''')


def _load_a_model(env, folder):
    """What :data:`LOAD_A_MODEL` said in a fresh interpreter started with
    *env*, and how the interpreter ended."""
    done = subprocess.run(
        [sys.executable, "-c", LOAD_A_MODEL, str(folder)],
        cwd=REPO_ROOT, env={**env, "PYTHONPATH": REPO_ROOT},
        capture_output=True, text=True, timeout=600,
    )
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert lines, f"exit {done.returncode}\n{done.stdout[-2000:]}\n{done.stderr[-4000:]}"
    return json.loads(lines[-1][len("RESULT "):]), done


def _node_process_environment(process, monkeypatch):
    """The environment of *process*: the sandbox server's, as the launcher
    starts it, or an isolated node's, the zygote's, as the sandbox starts it."""
    if process == "the sandbox server":
        return _sandbox_launch_environment(monkeypatch)
    from utk_curio.sandbox.isolation import lifecycle

    return lifecycle.zygote_environment({"memory_mb": 4096}, dict(os.environ))


@pytest.mark.parametrize("process", ["the sandbox server", "an isolated node"])
def test_a_node_loads_a_model_with_no_kernel_from_the_hub(process, monkeypatch, tmp_path):
    """Transformers 5.25 and later kernelize a model as they load it unless
    the switch says not to, and look a kernel up by name unless it says not
    to. In a node process neither asks the Hugging Face Hub for anything, and
    the model loads, without the Hub's kernels."""
    monkeypatch.delenv(SWITCH, raising=False)
    env = _node_process_environment(process, monkeypatch)

    said, done = _load_a_model(env, tmp_path / "bert")

    assert said["asked"] == [], (
        f"in {process}'s environment ({SWITCH}={env.get(SWITCH)!r}) Transformers asked the Hugging "
        f"Face Hub for kernels through {said['asked']}, which on a GPU it fetches and runs: {said}\n"
        f"{done.stderr[-4000:]}"
    )
    assert said.get("switch") is False, (
        f"Transformers reads {SWITCH}={env.get(SWITCH)!r} in {process}'s environment as "
        f"{said.get('switch')!r}, not as off: {said}\n{done.stderr[-4000:]}"
    )
    assert done.returncode == 0 and said.get("loaded") == "BertModel", (
        f"the model did not load in {process}'s environment: exit {done.returncode}, {said}\n"
        f"{done.stderr[-4000:]}"
    )


def test_node_code_that_turns_the_switch_on_asks_the_hub_for_kernels(monkeypatch, tmp_path):
    """The control for the test above: the same load, in the sandbox server's
    environment with the switch turned on before Transformers reads it, as
    node code that wants the Hub's kernels turns it on. Transformers then
    looks a kernel up by name and kernelizes the model as it loads, through
    the stand-ins, so the test above would see a load that asks."""
    monkeypatch.delenv(SWITCH, raising=False)
    env = {**_sandbox_launch_environment(monkeypatch), SWITCH: "YES"}

    said, done = _load_a_model(env, tmp_path / "bert")

    assert said.get("switch") is True, (
        f"Transformers reads {SWITCH}=YES as {said.get('switch')!r}: {said}\n{done.stderr[-4000:]}"
    )
    assert "get_kernel" in said["asked"], (
        f"a kernel looked up by name never reached the stand-in: {said}\n{done.stderr[-4000:]}"
    )
    assert {"register_kernel_mapping_transformers", "kernelize"} & set(said["asked"]), (
        f"the load never kernelized the model through the stand-ins: {said}\n{done.stderr[-4000:]}"
    )
