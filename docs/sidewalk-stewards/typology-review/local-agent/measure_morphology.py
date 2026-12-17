"""Measure prospective SAM 3 morphology descriptors for a local West Loop packet.

The seven Sidewalk Stewards prompts reuse the same aerial image encoding for
each z18 parent. The metrics are fractions of the full 512 × 512 parent image
covered by the union of the prompt's retained SAM 3 masks. Tile2Net confidence
is measured independently on each original z19 case tile. The confidence
counts describe the baseline model's confidence. They do not measure errors
against ground truth or establish the presence of a confirmed type.

Prompt masks can overlap across descriptors. These are new measurements
on the West Loop imagery using the published prompt names and a specified
score threshold. No Dorchester percentages or human judgments are inputs.

Use a locally installed Transformers SAM 3 checkpoint. No imagery, prompts,
weights, or results are sent to a service. Positional inputs are the review
config, baseline provenance JSON, original RGB GeoTIFF, original confidence
GeoTIFF, checkpoint directory, and output JSON. Repeat the same command to
resume an interrupted run. Use --limit to benchmark a few new parents. The
default device uses MPS when available and otherwise CPU. Use --device cpu
to continue if the installed PyTorch runtime cannot execute the model on MPS.
"""

import argparse
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import tempfile
import time

import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import from_origin
from rasterio.windows import Window


PROMPTS = {
    "plaza": "paved plaza surface",
    "walkway": "isolated walkway",
    "meander": "meandering sidewalk",
    "fragmented": "fragmented sidewalk",
    "roadway": "isolated roadway",
    "vegetation": "vegetated ground surface",
    "roadMark": "road marking surface",
}
SCHEMA = "sidewalk-typology-morphology-v1"
TILE_PIXELS = 256
CASE_ZOOM = 19
CONFIDENCE_CUTOFF = 200
SECONDARY_CONFIDENCE_CUTOFF = 128
MASK_THRESHOLD = 0.5
WORLD_HALF_WIDTH = math.pi * 6378137.0
SAM3_CHECKPOINT_FILES = (
    "config.json",
    "merges.txt",
    "model.safetensors",
    "processor_config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
)


def _json_hash(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _file_hash(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _validate_inputs(aerial, confidence, recipe):
    expected_image = recipe["imagery"]
    expected_grid = recipe["grid"]
    image_bounds = expected_grid["tile_bounds"]
    padded_bounds = expected_grid["padded_tile_bounds"]
    if (image_bounds[:2] != padded_bounds[:2] or expected_grid["zoom"] != CASE_ZOOM
            or expected_grid["tile_pixels"] != TILE_PIXELS or expected_grid["crs"] != "EPSG:3857"):
        raise ValueError("The baseline does not describe a supported z19 Web Mercator grid.")
    x0, y0, x1, y1 = image_bounds
    tile_span = 2 * WORLD_HALF_WIDTH / 2**CASE_ZOOM
    pixel_span = tile_span / TILE_PIXELS
    grid = from_origin(x0 * tile_span - WORLD_HALF_WIDTH, WORLD_HALF_WIDTH - y0 * tile_span,
                       pixel_span, pixel_span)
    if (aerial.crs != rasterio.CRS.from_epsg(3857) or not aerial.transform.almost_equals(grid, 1e-7)
            or aerial.shape != ((y1 - y0) * TILE_PIXELS, (x1 - x0) * TILE_PIXELS)):
        raise ValueError("The orthophoto must be on the baseline's native aligned z19 grid.")
    if (confidence.crs != aerial.crs or not confidence.transform.almost_equals(grid, 1e-7)
            or confidence.shape != ((padded_bounds[3] - y0) * TILE_PIXELS,
                                    (padded_bounds[2] - x0) * TILE_PIXELS)
            or confidence.count != 1 or confidence.dtypes != ("uint8",)
            or confidence.nodata != recipe["inference"]["confidence_nodata"]
            or confidence.tags().get("confidence") != recipe["inference"]["confidence"]):
        raise ValueError("The confidence raster does not match the baseline's grid and confidence encoding.")
    bands = expected_image["rgb_bands"]
    tags = aerial.tags()
    if (list(aerial.transform)[:6] != expected_image["transform"]
            or list(aerial.bounds) != expected_image["bounds"]
            or aerial.width != expected_image["width"] or aerial.height != expected_image["height"]
            or aerial.crs.to_string() != expected_image["crs"]
            or (tags.get("ACQUISITION_DATE") or tags.get("DATE_ACQUIRED")) != expected_image["acquisition_date"]
            or (tags.get("SOURCE") or tags.get("IMAGERY_SOURCE")) != expected_image["source"]
            or len(bands) != 3 or any(aerial.dtypes[i - 1] != "uint8" for i in bands)
            or expected_image["hash_recipe"] !=
            "RGB values, dataset mask and source metadata in 512-pixel row-major windows"):
        raise ValueError("The supplied RGB orthophoto metadata does not match the baseline recipe.")
    metadata = {key: value for key, value in expected_image.items() if key not in {"sha256", "hash_recipe"}}
    digest = sha256(json.dumps(metadata, sort_keys=True).encode())
    for row in range(0, aerial.height, 512):
        for column in range(0, aerial.width, 512):
            window = Window(column, row, min(512, aerial.width - column), min(512, aerial.height - row))
            digest.update(aerial.read(bands, window=window).tobytes())
            digest.update(aerial.dataset_mask(window=window).tobytes())
    if digest.hexdigest() != expected_image["sha256"]:
        raise ValueError("The supplied RGB values or imagery coverage differ from the baseline recipe.")
    return x0, y0, x1, y1


def _read_cases(packet, aerial, confidence, bounds):
    x0, y0, x1, y1 = bounds
    cases, contexts = [], {}
    for item in packet["cases"]:
        x, y = map(int, item["tileId"].split("_"))
        parent_x, parent_y = x // 2, y // 2
        context_id = f"{CASE_ZOOM - 1}/{parent_x}/{parent_y}"
        case_window = Window((x - x0) * TILE_PIXELS, (y - y0) * TILE_PIXELS, TILE_PIXELS, TILE_PIXELS)
        context_window = Window((2 * parent_x - x0) * TILE_PIXELS, (2 * parent_y - y0) * TILE_PIXELS,
                                2 * TILE_PIXELS, 2 * TILE_PIXELS)
        counts = {"uncertainPixels": None, "uncertainStewardsPixels": None, "confidenceValidPixels": 0}
        if x0 <= x < x1 and y0 <= y < y1:
            pixels = confidence.read(1, window=case_window, masked=True).compressed()
            counts["confidenceValidPixels"] = int(pixels.size)
            if pixels.size == TILE_PIXELS**2:
                counts.update(
                    uncertainPixels=int(np.count_nonzero(pixels < CONFIDENCE_CUTOFF)),
                    uncertainStewardsPixels=int(np.count_nonzero(pixels < SECONDARY_CONFIDENCE_CUTOFF)),
                )
        if context_id not in contexts:
            inside = x0 <= 2 * parent_x < x1 - 1 and y0 <= 2 * parent_y < y1 - 1
            coverage = int(np.count_nonzero(aerial.dataset_mask(window=context_window))) if inside else 0
            contexts[context_id] = (
                context_window if coverage == (2 * TILE_PIXELS)**2 else None,
                coverage,
            )
        cases.append({"caseId": item["id"], "tileId": item["tileId"], "contextId": context_id, **counts})

    if len({case["caseId"] for case in cases}) != len(cases):
        raise ValueError("Review cases must have distinct IDs.")
    return cases, contexts


class _Detector:
    def __init__(self, checkpoint, device, threshold, chunk_size, cpu_threads):
        import torch
        from transformers import Sam3Model, Sam3Processor
        from transformers.modeling_outputs import BaseModelOutputWithPooling
        from transformers.utils import logging as transformers_logging

        if device == "mps" and not torch.backends.mps.is_available():
            raise ValueError("The active Python process has no MPS device. Use --device cpu or --device auto.")
        self.device = "mps" if device == "auto" and torch.backends.mps.is_available() else device
        if self.device == "auto":
            self.device = "cpu"
        torch.set_num_threads(cpu_threads)
        self.torch = torch
        self.output_type = BaseModelOutputWithPooling
        self.threshold = threshold
        self.chunk_size = chunk_size
        transformers_logging.disable_progress_bar()
        self.processor = Sam3Processor.from_pretrained(checkpoint, local_files_only=True)
        self.model = Sam3Model.from_pretrained(
            checkpoint, local_files_only=True, dtype=torch.float32,
        ).to(self.device).eval()
        with torch.inference_mode():
            words = self.processor(text=list(PROMPTS.values()), return_tensors="pt")
            self.word_mask = words["attention_mask"].to(self.device)
            self.words = self.model.get_text_features(
                input_ids=words["input_ids"].to(self.device), attention_mask=self.word_mask,
            ).pooler_output

    def _repeat_vision(self, value, size):
        if self.torch.is_tensor(value):
            return value.expand(size, *value.shape[1:])
        if isinstance(value, tuple):
            return tuple(self._repeat_vision(item, size) for item in value)
        return value

    def measure(self, image):
        coverage = {}
        with self.torch.inference_mode():
            pixels = self.processor(images=image, return_tensors="pt")["pixel_values"].to(self.device)
            vision = self.model.get_vision_features(pixel_values=pixels)
            labels = list(PROMPTS)
            for start in range(0, len(labels), self.chunk_size):
                end = min(start + self.chunk_size, len(labels))
                size = end - start
                features = type(vision)(**{key: self._repeat_vision(value, size) for key, value in vision.items()})
                outputs = self.model(
                    vision_embeds=features,
                    text_embeds=self.output_type(pooler_output=self.words[start:end]),
                    attention_mask=self.word_mask[start:end],
                )
                # Filter by detection score, resize the retained masks, and
                # binarize on CPU so postprocessing uses a single backend.
                outputs.pred_logits = outputs.pred_logits.cpu()
                outputs.pred_masks = outputs.pred_masks.cpu()
                outputs.pred_boxes = outputs.pred_boxes.cpu()
                if outputs.presence_logits is not None:
                    outputs.presence_logits = outputs.presence_logits.cpu()
                results = self.processor.post_process_instance_segmentation(
                    outputs, threshold=self.threshold, mask_threshold=MASK_THRESHOLD,
                    target_sizes=[(image.height, image.width)] * size,
                )
                for label, result in zip(labels[start:end], results, strict=True):
                    masks = result["masks"]
                    pixels_covered = int(masks.bool().any(dim=0).sum()) if len(masks) else 0
                    coverage[label] = round(pixels_covered / (image.width * image.height), 6)
        return coverage


def _write_output(path, identity, cases, contexts, measured):
    completed, diagnostics = [], []
    for case in cases:
        context_id = case["contextId"]
        window, valid_pixels = contexts[context_id]
        masks = measured.get(context_id)
        row = {**case, **(masks["fractions"] if masks else dict.fromkeys(PROMPTS))}
        if masks is not None and case["uncertainPixels"] is not None:
            completed.append(row)
        else:
            diagnostics.append({
                **row,
                "contextStatus": "measured" if masks else "pending" if window else "unavailable",
                "contextValidPixels": valid_pixels,
            })
    payload = {**identity, "cases": completed, "diagnostics": diagnostics, "contexts": measured}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        try:
            json.dump(payload, output, indent=2, allow_nan=False)
            output.write("\n")
            output.close()
            os.replace(output.name, path)
        finally:
            Path(output.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("review_config", "baseline_provenance", "aerial", "confidence", "checkpoint", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--model", default="SAM 3")
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--limit", type=int, help="maximum newly measured parents this run")
    parser.add_argument("--device", choices=("auto", "mps", "cpu"), default="auto")
    parser.add_argument("--prompt-batch", type=int, default=2)
    parser.add_argument("--cpu-threads", type=int, default=4)
    options = parser.parse_args()
    if (not 0 < options.threshold < 1 or not 1 <= options.prompt_batch <= len(PROMPTS)
            or options.cpu_threads < 1 or (options.limit is not None and options.limit < 0)):
        parser.error("Use a score threshold between 0 and 1, and valid limits for threads, batching and parents.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["USE_HUB_KERNELS"] = "NO"

    config = json.loads(options.review_config.read_text())
    baseline = json.loads(options.baseline_provenance.read_text())
    recipe = baseline["recipe"]
    if baseline["run_id"] != config["expectedRunId"] or baseline["run_id"] != _json_hash(recipe):
        raise ValueError("The review packet and Tile2Net baseline do not have the same valid run ID.")
    packet = config["packet"]
    identity = {
        "schema": SCHEMA, "packet": packet["packet"], "packetSha256": _json_hash(packet),
        "baselineRunId": baseline["run_id"], "model": options.model, "threshold": options.threshold,
        "method": {
            "morphology": "union of SAM 3 prompt masks on fully covered RGB z18 parents",
            "contextZoom": CASE_ZOOM - 1, "contextPixels": (2 * TILE_PIXELS)**2,
            "prompts": PROMPTS, "maskThreshold": MASK_THRESHOLD,
            "checkpointSha256": {name: _file_hash(options.checkpoint / name) for name in SAM3_CHECKPOINT_FILES},
            "imageryContentSha256": recipe["imagery"]["sha256"],
            "confidenceRasterSha256": _file_hash(options.confidence),
            "confidenceMaximumByteExclusive": CONFIDENCE_CUTOFF,
            "secondaryConfidenceMaximumByteExclusive": SECONDARY_CONFIDENCE_CUTOFF,
            "transformers": version("transformers"), "torch": version("torch"),
        },
    }
    measured = {}
    if options.output.exists():
        previous = json.loads(options.output.read_text())
        if any(previous.get(key) != value for key, value in identity.items()):
            raise ValueError("This output belongs to another input or method. Choose a different output path.")
        measured = previous["contexts"]

    with rasterio.open(options.aerial) as aerial, rasterio.open(options.confidence) as confidence:
        bounds = _validate_inputs(aerial, confidence, recipe)
        cases, contexts = _read_cases(packet, aerial, confidence, bounds)
        _write_output(options.output, identity, cases, contexts, measured)
        pending = [
            (key, window) for key, (window, _) in contexts.items() if key not in measured and window is not None
        ][:options.limit]
        if not pending:
            return
        started = time.monotonic()
        detector = _Detector(
            options.checkpoint, options.device, options.threshold, options.prompt_batch, options.cpu_threads,
        )
        print(f"SAM 3 ready on {detector.device} after {time.monotonic() - started:.1f}s", flush=True)
        for key, window in pending:
            started = time.monotonic()
            pixels = aerial.read(recipe["imagery"]["rgb_bands"], window=window).transpose(1, 2, 0)
            fractions = detector.measure(Image.fromarray(pixels))
            measured[key] = {"fractions": fractions, "device": detector.device}
            _write_output(options.output, identity, cases, contexts, measured)
            print(f"{key} {time.monotonic() - started:.1f}s {fractions}", flush=True)


if __name__ == "__main__":
    main()
