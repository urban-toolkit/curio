"""A stand-in Tile2Net, which the tests run in place of its authors' weights, and the photos they run it on.

Tile2Net's trained checkpoint is its authors', 578 MB on figshare: no clone,
image or pip install holds it, a node's first run downloads it, and no test
fetches it. The unit tests of ``model.curio.tile2net@1`` use two stand-ins:

- :class:`FixtureSession` takes the place of the network behind the
  package's session seam (``segmentation._session``), for the tests of the
  tiles, the lines and the screen: it calls a pixel a sidewalk where its red
  is over half, and background elsewhere, so a test draws its sidewalks in
  red;
- :func:`narrow` sets the package's network settings to a few channels a
  branch and one block a stage, and :func:`save_checkpoint` saves that
  network, with random weights, as Tile2Net's authors saved theirs, for the
  tests of the load: its weights under ``state_dict``, each name after
  ``module.``, beside a float32 score.

torch is imported inside the functions, so a checkout without it fails each
test that builds the network on its own.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "model.curio.tile2net@1"
SOURCES = PACKAGE / "sources"
MODULE = "tile2net_sidewalks"
#: The trained checkpoint's weights as names and shapes: the SHA-256 of one
#: line ``<name> <shape>`` a weight, sorted by name, its ``module.`` taken
#: off, and how many weights and numbers it holds. The network the package's
#: settings build has the same, which is what loads the checkpoint strictly.
STATE_DIGEST = "5864af0c86d9a9244df380b34d503e8f43e36c14d9fb6834ba4479d0da27af8f"
STATE_ENTRIES = 1903
STATE_NUMBERS = 72_217_428


class FixtureSession:
    """Tile2Net's session as the package runs it, ``run(["logits"], {"rgb":
    ...})``, with no network: a sidewalk where the red is over half."""

    device = "cpu"

    def __init__(self):
        self.calls = 0

    def run(self, outputs, inputs):
        import numpy as np

        rgb = inputs["rgb"]
        assert outputs == ["logits"]
        assert rgb.shape == (1, 3, 1024, 1024)
        assert rgb.dtype == np.float32
        self.calls += 1
        sidewalk = rgb[0, 0] > 0.5
        logits = np.zeros((1, 4, 1024, 1024), dtype=np.float32)
        logits[0, 0, sidewalk] = 10
        logits[0, 3, ~sidewalk] = 10
        return [logits]


def state_digest(state) -> tuple[str, int, int]:
    """``(digest, weights, numbers)`` of a state dict, as :data:`STATE_DIGEST` is made."""
    import hashlib

    lines = "".join(f"{name} {tuple(value.shape)}\n" for name, value in sorted(state.items()))
    return hashlib.sha256(lines.encode()).hexdigest(), len(state), sum(value.numel() for value in state.values())


def narrow(monkeypatch, cfg) -> None:
    """Set *cfg*, the package's network settings, to a network of a few
    channels a branch and one block a stage, for the length of a test."""
    settings = type(cfg)

    def stage(branches, channels):
        return settings(
            NUM_MODULES=1, NUM_BRANCHES=branches, BLOCK="BASIC",
            NUM_BLOCKS=[1] * branches, NUM_CHANNELS=channels, FUSE_METHOD="SUM",
        )

    monkeypatch.setitem(cfg.MODEL, "OCR", settings(MID_CHANNELS=8, KEY_CHANNELS=4))
    monkeypatch.setitem(cfg.MODEL, "SEGATTN_BOT_CH", 8)
    monkeypatch.setitem(cfg.MODEL, "OCR_EXTRA", settings(
        FINAL_CONV_KERNEL=1,
        STAGE1=settings(
            NUM_MODULES=1, NUM_RANCHES=1, BLOCK="BOTTLENECK", NUM_BLOCKS=[1], NUM_CHANNELS=[4], FUSE_METHOD="SUM",
        ),
        STAGE2=stage(2, [4, 8]),
        STAGE3=stage(3, [4, 8, 16]),
        STAGE4=stage(4, [4, 8, 16, 32]),
    ))


def save_checkpoint(path: Path, network, **entries) -> Path:
    """Save *network* at *path* as Tile2Net's authors saved theirs, with
    *entries* added or put in place of theirs."""
    import numpy as np
    import torch

    snapshot = {
        "arch": "ocrnet.HRNet_Mscale",
        "epoch": 1,
        "num_classes": 4,
        "__metric": np.float32(0.5),
        "mean_iu": np.float32(0.5),
        "state_dict": {f"module.{name}": value for name, value in network.state_dict().items()},
        **entries,
    }
    torch.save(snapshot, path)
    return path


def grid_transform(segmentation, tile_x: int, tile_y: int):
    """The transform of a raster on the package's zoom-19 grid whose top left
    is tile *tile_x*, *tile_y*."""
    from rasterio.transform import from_origin

    return from_origin(
        tile_x * segmentation.TILE_SPAN - segmentation.WORLD_HALF_WIDTH,
        segmentation.WORLD_HALF_WIDTH - tile_y * segmentation.TILE_SPAN,
        segmentation.PIXEL_SPAN, segmentation.PIXEL_SPAN,
    )


def write_imagery(path: Path, transform, rgb, valid, crs="EPSG:3857") -> Path:
    """An RGB GeoTIFF of *rgb*, 3 by height by width, with *valid* as its mask."""
    import rasterio

    with rasterio.open(
        path, "w", driver="GTiff", count=3, dtype="uint8", crs=crs,
        transform=transform, width=rgb.shape[2], height=rgb.shape[1],
    ) as dataset:
        dataset.write(rgb)
        dataset.write_mask(valid)
    return path
