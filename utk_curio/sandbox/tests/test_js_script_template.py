"""Node's script is the template ``util/js_wrapper.mjs`` with each of its
placeholders filled in (``worker.run_js_script``), so a JavaScript node gets
its inputs as they were written, whatever text a value holds.
"""
from __future__ import annotations

import json

#: Each placeholder of the template, as the template writes it.
PLACEHOLDERS = (
    "__DYNAMIC_IMPORTS__", "__INPUTS_JSON__", "__OWN_FILES__", "__INPUT_PARAMS__", "__INPUT_ARGS__",
    "__OVERPASS_USER_AGENT__", "__USER_CODE__",
)


def test_an_input_whose_value_holds_the_scripts_placeholders_reaches_the_node_as_written():
    """An input's value that holds the text of each placeholder, alone and
    within other text, reaches the node as written: filling the template
    reads no value for placeholders."""
    from utk_curio.sandbox.app.worker import run_js_script

    value = {"each": list(PLACEHOLDERS), "within": f"a {' b '.join(PLACEHOLDERS)} c"}

    ran = run_js_script("return input_0;", {"input_0": value}, cwd=".", node_type="curio.builtin/js-computation")

    result, stderr = ran[0], ran[2]
    assert result is not None, "Node returned no result:\n" + "\n".join(stderr)
    run = json.loads(result)
    assert run["success"], run.get("error")
    assert run["value"] == value, f"the node was handed {run['value']!r}"
