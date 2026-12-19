"""The local vision agent of the Sequential Discovery of Sidewalk Error Types
protocol (``LocalVisionAgent``): it describes the walking feature a window
locks and the visible urban conditions, assesses the saved Tile2Net mask and
derived network on that feature, and cites evidence for each condition–error
pair it proposes as new. It always may answer *unresolved*.

What it returns is checked against the assessment's shape
(``validate_assessment``) and turned into the coordinator's disposition
(``agent_disposition``): an unsupported proposal never counts as zero
novelty. The agent never sees the uncertainty band or the confidence raster
(``build_prompt`` takes only the blind view of a block).

The caller supplies a local backend implementing settings() and a callable
that receives a prompt and image bytes and returns a JSON string. The
included ScriptedBackend replays answers for the synthetic demonstration.
Each call records the prompt, image digests, raw output and elapsed time.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from sidewalk_config import canonical_hash

#: What node code calls (its classes are imported by name).
__all__ = [
    "PROMPT_VERSION",
    "SYSTEM_PROMPT",
    "build_prompt",
    "prompt_hash",
    "validate_assessment",
    "agent_disposition",
    "json_text",
]

PROMPT_VERSION = "sidewalk-typology-agent/1"

SYSTEM_PROMPT = """You review one focal window of aerial imagery for sidewalk mapping errors.
You see: the aerial image, the saved Tile2Net sidewalk mask over it, and the saved derived
pedestrian network over it, each as its own image. Context images show adjoining imagery.

Work in this order, all on ONE walking feature or transition, the one the window locks:
1. Locate and describe it from the aerial image first: its visible extent, curb and buffer
   context, and visibility limits (canopy, shadow, vehicles, image edge).
   List the visible urban conditions even when the outputs map the feature correctly.
2. Assess the mask along that feature: coverage, extra pixels, boundary placement; note
   registration limits and evidence that it is mapped correctly.
3. Assess the network along that feature: alignment, route continuity, spurious connections.
   A localized line break counts only when you can identify the same route on both sides.
4. Compare with the catalogue definitions below. Name known types that apply.
5. Propose a new condition-error pair ONLY with a specific feature, a visible or referenced
   discrepancy, cited evidence, and an explanation of why it falls outside every definition.
6. If the imagery cannot support a judgment, answer review_status "unresolved" with the
   reason. Unresolved is always an acceptable answer; never guess.

Answer with one JSON object and nothing else, with keys:
feature {feature_id, description, visible_extent, curb_buffer_context, visibility_limits},
conditions [strings], mask {status, findings, evidence}, network {status, findings, evidence},
reference (null or {source, date, coverage}), known_types [{type_id, layer, evidence}],
proposed_novelties [{feature_id, condition, discrepancy, layer, kind, same_route_both_sides,
why_outside_catalogue, evidence [{layer, location, note}]}],
review_status ("assessable" or "unresolved"), unresolved_reason (null or string).
status is one of correct, discrepancy, unavailable, unclear. layer is mask or network.
evidence layer is image, mask, network or reference."""

STATUSES = ("correct", "discrepancy", "unavailable", "unclear")
EVIDENCE_LAYERS = ("image", "mask", "network", "reference")
#: Network discrepancies that are localized breaks, which need the route seen on both sides.
BREAK_KINDS = ("continuity", "break", "gap")


def build_prompt(window: dict, catalogue_definitions: list[dict], *, context_note: str = "") -> dict:
    """The full prompt for one window: the frozen system text, the catalogue
    definitions and the window's blind view. Raises if the view still holds
    the uncertainty band or the confidence raster."""
    leaked = [k for k in ("band", "flagged_pixels", "confidence_path", "confidence_score") if k in window]
    if leaked:
        raise ValueError(f"the agent may not see {leaked}; pass the blind view")
    user = {
        "window": {k: window.get(k) for k in ("block_id", "feature_id", "sector", "neighborhood", "tiles")},
        "reference": window.get("reference"),
        "catalogue": catalogue_definitions,
        "note": context_note,
    }
    return {"version": PROMPT_VERSION, "system": SYSTEM_PROMPT, "user": json.dumps(user, sort_keys=True)}


def prompt_hash() -> str:
    """The SHA-256 of the frozen prompt text and version."""
    return canonical_hash({"version": PROMPT_VERSION, "system": SYSTEM_PROMPT})


def _layer_problems(name: str, block) -> list[str]:
    if not isinstance(block, dict):
        return [f"{name} must be an object"]
    if block.get("status") not in STATUSES:
        return [f"{name}.status must be one of {STATUSES}"]
    return []


def validate_assessment(data: dict) -> list[str]:
    """What is missing or malformed in an assessment, as sentences; empty when
    it has the required shape and every proposed novelty is supported."""
    problems: list[str] = []
    if not isinstance(data, dict):
        return ["the assessment must be a JSON object"]
    if data.get("review_status") not in ("assessable", "unresolved"):
        problems.append("review_status must be assessable or unresolved")
    if data.get("review_status") == "unresolved" and not data.get("unresolved_reason"):
        problems.append("an unresolved window needs its reason")
    feature = data.get("feature")
    if not isinstance(feature, dict) or not feature.get("description"):
        problems.append("feature.description is required")
    problems += _layer_problems("mask", data.get("mask"))
    problems += _layer_problems("network", data.get("network"))
    proposals = data.get("proposed_novelties", [])
    if not isinstance(proposals, list):
        return [*problems, "proposed_novelties must be a list"]
    if not problems and data.get("review_status") == "assessable" and all(
            data[layer]["status"] in ("unavailable", "unclear") for layer in ("mask", "network")):
        problems.append("an assessable verdict needs at least one assessable layer")
    for i, prop in enumerate(proposals):
        where = f"proposed_novelties[{i}]"
        if not isinstance(prop, dict):
            problems.append(f"{where} must be an object")
            continue
        for key in ("feature_id", "condition", "discrepancy", "why_outside_catalogue"):
            if not str(prop.get(key) or "").strip():
                problems.append(f"{where}.{key} is required")
        if prop.get("layer") not in ("mask", "network"):
            problems.append(f"{where}.layer must be mask or network")
        evidence = prop.get("evidence") or []
        if not isinstance(evidence, list) or any(not isinstance(e, dict) for e in evidence):
            problems.append(f"{where}.evidence must be a list of objects")
            continue
        if not evidence:
            problems.append(f"{where} cites no evidence")
        for ev in evidence:
            if ev.get("layer") not in EVIDENCE_LAYERS:
                problems.append(f"{where}: evidence layer must be one of {EVIDENCE_LAYERS}")
        if not any(ev.get("layer") == "image" for ev in evidence) and not any(
            ev.get("layer") == "reference" for ev in evidence
        ):
            problems.append(f"{where} needs visible (image) or referenced evidence of the discrepancy")
        if prop.get("layer") == "network" and str(prop.get("kind", "")).lower() in BREAK_KINDS:
            if prop.get("same_route_both_sides") is not True:
                problems.append(f"{where}: a localized break needs the same route identified on both sides")
    return problems


def agent_disposition(assessment: dict) -> dict:
    """The coordinator's reading of an assessment: ``unresolved`` (with its
    reason), ``proposed_novelty`` (with the proposals) or ``assessable``.

    A malformed assessment, or a proposal without the evidence the protocol
    requires, is ``unresolved``: it never advances the zero count.
    """
    problems = validate_assessment(assessment)
    if problems:
        return {"disposition": "unresolved", "reason": "invalid assessment: " + "; ".join(problems)}
    if assessment["review_status"] == "unresolved":
        return {"disposition": "unresolved", "reason": assessment["unresolved_reason"]}
    if assessment.get("proposed_novelties"):
        return {"disposition": "proposed_novelty", "proposals": assessment["proposed_novelties"]}
    return {"disposition": "assessable", "known_types": assessment.get("known_types") or []}


def json_text(raw: str) -> str:
    """The JSON object in a model's answer: the text from its first ``{`` to
    its last ``}``, which drops a fenced block's markers and any words around
    it; the whole answer when it holds no braces."""
    first, last = raw.find("{"), raw.rfind("}")
    return raw[first:last + 1] if 0 <= first < last else raw


@dataclass
class ScriptedBackend:
    """Replays answers: a dict per window id, or a function of the prompt."""

    answers: dict | Callable[[dict], dict]
    name: str = "scripted"

    def settings(self) -> dict:
        return {"backend": self.name, "model": self.name, "temperature": 0.0, "seed": 0}

    def __call__(self, prompt: dict, images: list[bytes]) -> str:
        user = json.loads(prompt["user"])
        if callable(self.answers):
            return json.dumps(self.answers(user))
        return json.dumps(self.answers[user["window"]["block_id"]])


class LocalVisionAgent:
    """Runs one backend on windows and keeps the full log of every call."""

    def __init__(self, backend, *, clock: Callable[[], float] = time.time) -> None:
        self.backend = backend
        self.clock = clock
        self.log: list[dict] = []

    def settings(self) -> dict:
        return {**self.backend.settings(), "prompt_version": PROMPT_VERSION, "prompt_hash": prompt_hash()}

    def assess(self, window: dict, catalogue_definitions: list[dict], image_paths: list[str] | None = None,
               *, context_note: str = "") -> dict:
        """Assess one window; returns the parsed assessment with its
        disposition. Images are read from local files only."""
        prompt = build_prompt(window, catalogue_definitions, context_note=context_note)
        images = [Path(p).read_bytes() for p in (image_paths or [])]
        started = self.clock()
        raw = self.backend(prompt, images)
        elapsed = self.clock() - started
        try:
            parsed = json.loads(json_text(raw))
        except json.JSONDecodeError:
            parsed = {"review_status": "invalid", "raw": raw}
        disposition = agent_disposition(parsed)
        self.log.append({
            "block_id": window.get("block_id"),
            "prompt": prompt,
            "images": [hashlib.sha256(b).hexdigest() for b in images],
            "settings": self.settings(),
            "raw_output": raw,
            "assessment": parsed,
            "disposition": disposition,
            "seconds": elapsed,
            "at": started,
        })
        return {"assessment": parsed, **disposition}
