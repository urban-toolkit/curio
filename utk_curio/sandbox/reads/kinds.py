"""The kinds of read ``reads.read`` makes, by name: each a function
``(values, options, folder)`` that runs in a read's child, or in the server's
process when its isolation is off, the same function either way.

*values* are the read's inputs as its child rebuilt them (``reads.artifact``,
``reads.node_input``, ``reads.file``), *options* the read's plain JSON, and
*folder* the read's own folder, where it writes its files. Each returns
``(answer, files)``: the JSON the read answers with, and each file it wrote
in *folder* as ``(name, media type)``. A refusal is raised as
``rasters.RasterRefused`` or ``reads.ReadRefused``, with the status a route
answers.
"""
from __future__ import annotations

import os


def artifact_raster(values, options, folder):
    """What ``/raster`` answers: the raster a stored value is, or holds at
    ``part``, written as a GeoTIFF by GDAL with its nodata in the file, and
    what the route's header says of it (``rasters.raster_meta``). A raster
    larger than ``maxCells`` or ``maxSide`` is refused with that description
    before any of it is written."""
    from utk_curio.sandbox.reads import RASTER_FILE
    from utk_curio.sandbox.util import rasters

    dataset = rasters.raster_part(values[0], options.get("part"), options.get("name"))
    try:
        meta = rasters.checked_meta(dataset, max_cells=options.get("maxCells"), max_side=options.get("maxSide"))
        rasters.write_geotiff(dataset, os.path.join(folder, RASTER_FILE))
    finally:
        dataset.close()
    return meta, [(RASTER_FILE, "image/tiff")]


def artifact_envelope(values, options, folder):
    """What ``/get`` answers for a stored value that holds a raster: the
    envelope ``parsers.parseOutput`` makes of it, with the artifact's name
    (``filename``), written as the route writes JSON
    (``envelopes.envelope_json``). Each raster is named by the file its
    output names, as a read in the server names it
    (``envelopes.with_stored_names``)."""
    from utk_curio.sandbox.reads import ENVELOPE_FILE
    from utk_curio.sandbox.util import envelopes
    from utk_curio.sandbox.util.parsers import parseOutput

    data = parseOutput(values[0])
    envelopes.with_stored_names(data, options.get("names") or {}, folder)
    data["filename"] = options.get("filename")
    with open(os.path.join(folder, ENVELOPE_FILE), "w", encoding="utf-8") as handle:
        handle.write(envelopes.envelope_json(data))
    return None, [(ENVELOPE_FILE, "application/json")]


def js_inputs(values, options, folder):
    """What a JavaScript node's run hands Node of its input: the input,
    read as an isolated Python node's is, split over the node's circles
    (``input_names.split_inputs``, *options*' ``slots`` and ``dataType``),
    as JSON (``js_inputs.inputs_json``), each raster named as the sandbox
    names it when it reads the input itself."""
    from utk_curio.sandbox.reads import INPUTS_FILE
    from utk_curio.sandbox.util import input_names
    from utk_curio.sandbox.util import js_inputs as inputs_of_js

    inputs = input_names.split_inputs(values[0], options.get("slots"), options.get("dataType") or "")
    text = inputs_of_js.inputs_json(inputs, names=options.get("names") or {}, folder=folder)
    with open(os.path.join(folder, INPUTS_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return None, [(INPUTS_FILE, "application/json")]


#: Each kind of read by its name.
KINDS = {
    "artifact.raster": artifact_raster,
    "artifact.envelope": artifact_envelope,
    "js.inputs": js_inputs,
}
