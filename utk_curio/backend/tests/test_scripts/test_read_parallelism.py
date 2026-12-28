"""How many reads the sandbox makes at once is a ``curio.py`` argument,
``--read-parallelism``, as ``--exec-parallelism`` and ``--js-parallelism`` are
for node runs."""
from __future__ import annotations

import os
import re
from pathlib import Path
from unittest import mock

BASE = dict(backend_host="127.0.0.1", backend_port=5002, sandbox_host="127.0.0.1", sandbox_port=2000)


def _parser_flags():
    """Every flag main()'s parser declares, as its source spells them."""
    import utk_curio.main as launcher

    source = Path(launcher.__file__).read_text(encoding="utf-8")
    return set(re.findall(r'add_argument\(\s*"(--[a-z0-9-]+)"', source))


def test_read_parallelism_is_a_curio_py_argument():
    """``--read-parallelism 3`` gives ``CURIO_READ_PARALLELISM=3`` and three
    read slots, and the execution account's process budget counts them
    beside the node runs' slots, Python's and JavaScript's, the two places, an
    account's and a visitor's, where the levels of map tiles are made, and the
    three, two for accounts and one for hosted guests, where the tools of node
    packages run: what runs in each is a process of an account's own."""
    from utk_curio.cli.environment import set_environment_variables
    from utk_curio.sandbox.isolation import runner, supervisor

    assert "--read-parallelism" in _parser_flags(), "curio.py has no --read-parallelism"
    with mock.patch.dict(os.environ):
        os.environ.pop("CURIO_READ_PARALLELISM", None)
        set_environment_variables(**BASE, read_parallelism=3)
        assert os.environ.get("CURIO_READ_PARALLELISM") == "3"

    config = runner.IsolationConfig.from_environment(
        {"CURIO_READ_PARALLELISM": "3", "CURIO_EXEC_PARALLELISM": "2", "CURIO_JS_PARALLELISM": "5"},
    )
    assert config.read_parallelism == 3
    python_runs, javascript_runs, reads, map_tile_levels, package_tools = 2, 5, 3, 1 + 1, 2 + 1
    places = python_runs + javascript_runs + reads + map_tile_levels + package_tools
    assert config.limits["nproc"] == supervisor.DEFAULT_LIMITS["nproc"] * places
