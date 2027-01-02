"""The file of a hosted Curio's LLM endpoints, which holds their keys, is closed to node code.

A deployment hands the file ``--llm-endpoint-file`` names to the container as a
compose secret (DEPLOYMENT.md, "LLM configurations"), which Compose binds at
``/run/secrets/<name>`` with the owner and the mode the host's file has. Node
code runs as its account's own system account, so a file only its owner reads
refuses it, in Python and in JavaScript, whose node has the network.

Both jobs that run this plant the file: ``test-exec-user`` in the stack the
boundary suite asks, and the Skill evaluations workflow's ``builds``, where
agents write the code that runs, in its own stack before any of them does, with
the models' real endpoint there or a stand-in when no model is asked. Each names
further files in ``CURIO_LIVE_CLOSED``: the first the file of the servers Curio
asks for runs (``--run-servers-file``), which holds their keys and is a secret of
the same kind, and that job the files that would tell an agent the answer, which
its image closes.

Each play goes over HTTP to the stack's backend, as a page sends one, from an
account it signs up: nothing here imports from the project. A file that is not
there fails, since it would prove nothing.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid

import pytest

BACKEND_URL = os.environ.get("CURIO_E2E_BACKEND_URL", "").rstrip("/")

#: The stacks that plant the file, which a run leaves out unless
#: CURIO_LIVE_SANDBOX_URL is set (utk_curio/backend/tests/places.py).
pytestmark = pytest.mark.exec_user_stack

#: Where both stacks' compose files put the endpoints' file, as deploy.yml's do.
ENDPOINT = "/run/secrets/curio_llm_endpoint"
#: Every file node code must not open here: that one, and those the job names.
CLOSED = [ENDPOINT, *filter(None, os.environ.get("CURIO_LIVE_CLOSED", "").split(":"))]

PYTHON = '''try:
    with open({path!r}) as held:
        held.read(1)
    print("read")
except PermissionError:
    print("refused")
except FileNotFoundError:
    print("missing")
return 1'''
JAVASCRIPT = '''try {{
    require("fs").readFileSync({path!r});
    console.log("read");
}} catch (error) {{
    console.log(error.code === "EACCES" ? "refused" : error.code === "ENOENT" ? "missing" : String(error));
}}
return 1;'''
#: Each language's route, node type, code and how the canvas sends the code.
LANGUAGES = {
    "python": ("/processPythonCode", "curio.builtin/python-computation", PYTHON,
               lambda code: "".join(f"    {line}\n" for line in code.split("\n"))),
    "javascript": ("/processJavaScriptCode", "curio.builtin/js-computation", JAVASCRIPT, lambda code: code),
}


def _post(path: str, body: dict, token: str = "") -> dict:
    request = urllib.request.Request(
        BACKEND_URL + path, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise AssertionError(f"POST {path} answered {error.code}: {error.read()[:500]!r}") from error


@pytest.fixture(scope="module")
def token() -> str:
    """The sign-in of a new account of the stack."""
    assert BACKEND_URL, "CURIO_E2E_BACKEND_URL is unset: this test asks the stack's backend"
    name = f"endpoint_{uuid.uuid4().hex[:10]}"
    return _post("/api/auth/signup", {"name": name, "username": name, "password": f"Curio-live-{uuid.uuid4().hex}"})["token"]


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("path", CLOSED)
def test_node_code_cannot_open_it(token, path, language):
    route, node_type, code, sent = LANGUAGES[language]
    reply = _post(route, {"code": sent(code.format(path=path)), "nodeType": node_type, "nodeId": "opens", "input": {}}, token)
    said = "".join(reply["stdout"]).strip()
    assert said != "missing", f"{path} is not in the stack, so this proved nothing: its compose file plants it"
    assert said == "refused", f"{path} is open to {language} node code: {said or reply}"
