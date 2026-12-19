"""Run a fresh two-image MLX prompt per trial using a local Gemma checkpoint."""

import argparse
import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path

from calibration import PROMPT, SCHEMA, digest, fingerprint, seal, verify_inputs, write


def run(blind, model_dir, output, name):
    for key in (
        "HF_HUB_OFFLINE",
        "TRANSFORMERS_OFFLINE",
        "HF_HUB_DISABLE_TELEMETRY",
        "DO_NOT_TRACK",
    ):
        os.environ[key] = "1"
    os.environ["USE_HUB_KERNELS"] = "NO"
    order = verify_inputs(blind)
    if not model_dir.is_dir() or not list(model_dir.glob("*.safetensors")):
        raise ValueError("Supply a local MLX model directory with weights")
    import mlx.core as mx
    from mlx_vlm import generate, load
    from mlx_vlm.prompt_utils import apply_chat_template
    from mlx_vlm.structured import build_json_schema_logits_processor

    output.mkdir(mode=0o700)
    weights = {}
    for path in sorted(model_dir.glob("*.safetensors")):
        with path.open("rb") as f:
            weights[path.name] = hashlib.file_digest(f, "sha256").hexdigest()
    write(
        output / "settings.json",
        dict(
            model=name,
            weights=weights,
            mlx=version("mlx"),
            mlx_vlm=version("mlx-vlm"),
            seed=17041226,
            temperature=0,
            max_tokens=345,
            order=fingerprint(order),
            prompt=digest(PROMPT.read_bytes()),
        ),
    )
    mx.random.seed(17041226)
    model, proc = load(
        str(model_dir.resolve()), local_files_only=True, trust_remote_code=False
    )
    prompt = apply_chat_template(
        proc, model.config, PROMPT.read_text(), num_images=2, enable_thinking=False
    )
    for i, trial in enumerate(order, 1):
        token = trial["id"]
        views = [str(blind / f"{token}_{kind}.png") for kind in ("guided", "clean")]
        decoder = build_json_schema_logits_processor(proc.tokenizer, SCHEMA)
        result = generate(
            model,
            proc,
            prompt,
            views,
            temperature=0,
            top_k=0,
            top_p=1,
            max_tokens=345,
            verbose=False,
            enable_thinking=False,
            logits_processors=[decoder],
        )
        if result.prompt_tokens <= 550:
            raise RuntimeError("Check that both images reached the vision model")
        try:
            answers = json.loads(result.text)
        except ValueError:
            answers = None
        write(output / f"{token}.json", dict(trial, answers=answers, raw=result.text))
        mx.clear_cache()
        print(f"{i}/{len(order)} recorded", flush=True)
    seal(blind, output, name, output / "frozen.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("blind", "model_dir", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--name", default="Gemma 4 E2B")
    run(**vars(parser.parse_args()))
