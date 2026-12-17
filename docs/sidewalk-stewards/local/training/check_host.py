"""Check the companion backend's route declarations without running its code."""

import argparse
import ast
from pathlib import Path

PREFIX = "/api/sidewalk-learning"
REQUIRED = {
    "GET /datasets/<version>",
    "POST /resources/tile",
    "POST /resources/extend",
    "POST /reviews",
    "POST /models/validate",
    "POST /models/register",
    "GET /studios/<workspace>/history",
    "POST /studios/<workspace>/history",
    "POST /studios/<workspace>/train",
    "POST /jobs/<kind>",
    "GET /jobs/<run_id>",
}


def _routes(tree):
    """Inspect routes declared on the companion's bp with its endpoint guard."""
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        if not any(
            isinstance(d, ast.Name) and d.id == "endpoint" for d in fn.decorator_list
        ):
            continue
        for dec in fn.decorator_list:
            if not isinstance(dec, ast.Call) or not dec.args:
                continue
            if not isinstance(dec.func, ast.Attribute) or not isinstance(
                dec.func.value, ast.Name
            ):
                continue
            if dec.func.value.id != "bp":
                continue
            method = dec.func.attr
            methods = [method]
            if method == "route":
                methods = next(
                    (
                        ast.literal_eval(k.value)
                        for k in dec.keywords
                        if k.arg == "methods"
                    ),
                    [],
                )
            for verb in methods:
                yield f"{verb.upper()} {ast.literal_eval(dec.args[0])}"


def missing(checkout):
    """Report missing declarations for the reference companion layout."""
    app = checkout / "utk_curio/backend/app"
    if not (app / "__init__.py").is_file():
        raise ValueError("Expected the root directory of a Curio source checkout.")
    service = app / "sidewalk_learning"
    if not (service / "__init__.py").is_file():
        return ["Companion backend absent. Use the stock Studio build for inference."]
    problems = []
    if not (service / "worker.py").is_file():
        problems.append("Missing training and prediction worker.")
    host = ast.parse((app / "__init__.py").read_text())
    if not any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "register_blueprint"
        and call.args
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id == "sidewalk_learning_bp"
        for call in ast.walk(host)
    ):
        problems.append("Expected companion blueprint registration was not found.")
    tree = ast.parse((service / "__init__.py").read_text())
    if not any(
        isinstance(k, ast.keyword)
        and k.arg == "url_prefix"
        and isinstance(k.value, ast.Constant)
        and k.value.value == PREFIX
        for k in ast.walk(tree)
    ):
        problems.append(f"Expected prefix {PREFIX} was not found.")
    problems.extend(
        "Missing guarded route " + key for key in sorted(REQUIRED - set(_routes(tree)))
    )
    return problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    try:
        errors = missing(args.checkout)
    except (OSError, SyntaxError, ValueError) as exc:
        parser.error(str(exc))
    if errors:
        print(*errors, sep="\n")
        raise SystemExit(1)
    print(
        "Companion route declarations and worker found. Runtime checks are still required."
    )
