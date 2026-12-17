"""Self-contained five-channel preprocessing and ONNX candidate runner (also shipped with models)."""

import hashlib
import json
import numpy as np


__all__ = ["apply_model"]


def canonical_hash(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def apply_model(dataset, model):
    """Return local repair proposals for explicitly aligned and hashed tile resources."""
    from rasterio.features import shapes
    from rasterio.transform import from_bounds

    result = {
        "schema": "sidewalk-learning.prediction/v1",
        "modelPackageId": model.id,
        "datasetId": dataset["datasetId"],
        "datasetVersion": canonical_hash(dataset),
        "adopted": False,
        "tiles": [],
        "runtime": "onnx",
    }
    if not 1 <= len(dataset["tiles"]) <= 16:
        raise ValueError("Expected 1–16 explicit tiles")
    import onnxruntime as ort
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model.path), sess_options=options, providers=["CPUExecutionProvider"])
    for tile in dataset["tiles"]:
        g = tile["grid"]
        resources = tile["resources"]
        channels = []
        if (
            g["crs"] not in ("EPSG:4326", "EPSG:3857")
            or g.get("mapping") != "north-up-pixel-is-area"
        ):
            raise ValueError("Unsupported CRS/pixel mapping")
        if (
            canonical_hash({k: tile[k] for k in ("grid", "resources", "original")})
            != tile["sourceHash"]
        ):
            raise ValueError("Tile source hash mismatch")
        for key in ("image", "mask", "confidence"):
            r = resources[key]
            if (
                r["grid"] != g
                or r["tileId"] != tile["tileId"]
                or canonical_hash(r["values"]) != r["sha256"]
            ):
                raise ValueError("Resource/grid/hash mismatch")
            a = np.asarray(r["values"], dtype="float32")
            expected = (
                (g["height"], g["width"], 3)
                if key == "image"
                else (g["height"], g["width"])
            )
            if a.shape != expected or not np.isfinite(a).all():
                raise ValueError("Raster alignment mismatch")
            if key == "image":
                if (a < 0).any() or (a > 255).any():
                    raise ValueError("RGB values must be in [0,255]")
                a = a / 255.0
            else:
                if (
                    (a < 0).any()
                    or (a > 1).any()
                    or (key == "mask" and not np.isin(a, [0, 1]).all())
                ):
                    raise ValueError("Mask must be binary; confidence must be in [0,1]")
                a = a[..., None]
            channels.append(a)
        x = np.concatenate(channels, axis=2).transpose(2, 0, 1)[None].astype("float32")
        if g["width"] % 32 or g["height"] % 32 or min(g["width"], g["height"]) < 64:
            raise ValueError("Model needs explicit multiples-of-32 grids, minimum 64")
        output = np.asarray(session.run(["mask"], {"tiles": x})[0])
        if (
            output.shape != (1, 1, g["height"], g["width"])
            or not np.isfinite(output).all()
        ):
            raise ValueError("Model output grid mismatch")
        mask = (output[0, 0] > 0.5).astype("uint8")
        transform = from_bounds(*g["bounds"], g["width"], g["height"])
        features = [
            {
                "type": "Feature",
                "geometry": geom,
                "properties": {"tileId": tile["tileId"], "modelPackageId": model.id},
            }
            for geom, v in shapes(mask, mask=mask.astype(bool), transform=transform)
            if v == 1
        ]
        result["tiles"].append(
            {
                "tileId": tile["tileId"],
                "grid": g,
                "sourceHash": tile["sourceHash"],
                "mask": {"values": mask.tolist()},
                "polygons": {"type": "FeatureCollection", "features": features},
                "network": {"type": "FeatureCollection", "features": []},
                "networkStatus": "not-requested",
                "networkMethod": None,
            }
        )
    return result
