"""The environment of every process node code runs in: what it starts with
(:data:`NODE_CODE_ENVIRONMENT`), and what it may not hold
(:data:`NOT_FOR_NODE_CODE` and ``llm_endpoint.BACKEND_ONLY_VARIABLES``).

Shared by the launcher (``cli/services.py``), which starts the sandbox server
with :data:`NODE_CODE_ENVIRONMENT`, and the sandbox, whose server sets it in
its own environment as it starts when run as its entry point (``python -m``,
by the launcher or by hand; ``sandbox/server.py``), and which starts the
zygote, whose environment every isolated child inherits, and each JavaScript
run's Node in the environment :func:`for_node_code` makes of its own.
"""

from __future__ import annotations

from typing import Mapping

from utk_curio.common.llm_endpoint import BACKEND_ONLY_VARIABLES

#: What the sandbox server holds and node code may not: the token every
#: sandbox route asks for. With it, node code could call the sandbox as the
#: backend does, and ``/exec`` stages any absolute path it is sent.
NOT_FOR_NODE_CODE = ("CURIO_SANDBOX_TOKEN",)

#: What every process node code runs in starts with, whatever the environment
#: it starts from held: the sandbox server, which the launcher starts with it
#: (``cli/services.py``) and which sets it as it starts, started by hand too
#: (``sandbox/server.py``), and through :func:`for_node_code` the zygote, which
#: every isolated child inherits its environment from, and a JavaScript run's
#: Node. Not a setting.
#:
#: ``USE_HUB_KERNELS=NO``: Transformers loads a model with no kernels fetched
#: from the Hugging Face Hub. From 5.25 it kernelizes a model as it loads it
#: unless this says not to: for a model on a GPU it fetches compiled kernels
#: from the Hub, such as ``kernels-community/activation`` for a GELU, and runs
#: them, which fails with no internet access and runs code Curio never
#: checked. With it off the model keeps Transformers' own layers. 5.25 and
#: later read it at each load and before each kernel they look up by name,
#: earlier versions once, as Transformers is imported. It does not reach the
#: few lookups that fetch a kernel without asking it, such as SAM 3's video
#: model's for cv-utils. Node code that wants the Hub's kernels sets it to
#: ``YES`` before it loads a model. With isolation off the sandbox puts the
#: variable back after the run, though a kernel Transformers looked up by name
#: meanwhile stays loaded for the nodes after it; an isolated node, which has
#: no network, cannot fetch one.
NODE_CODE_ENVIRONMENT = {"USE_HUB_KERNELS": "NO"}


def for_node_code(environ: Mapping[str, str]) -> dict:
    """*environ* without :data:`BACKEND_ONLY_VARIABLES` or
    :data:`NOT_FOR_NODE_CODE`, and with :data:`NODE_CODE_ENVIRONMENT`, for a
    process node code runs in: the zygote, which every isolated child
    inherits its environment from (``sandbox/isolation/lifecycle.py``), and a
    JavaScript run's Node (``sandbox/util/node_runtime.py``)."""
    withheld = (*BACKEND_ONLY_VARIABLES, *NOT_FOR_NODE_CODE)
    kept = {name: value for name, value in environ.items() if name not in withheld}
    return {**kept, **NODE_CODE_ENVIRONMENT}
