"""Tile2Net's session on recorded answers: it knows a window of a photo by its
picture, and says of it what the model did.

This text goes at the end of the package's ``segmentation.py``
(``tile2net_answers.sources``), so it imports what it uses."""

import io
import zipfile

import numpy as np
from PIL import Image

#: The farthest a window may be from a recorded one and still be that window:
#: how far the colors of their pictures are apart, from 0 to 1, on average.
FARTHEST = 0.02
#: The score of a pixel's class for each of the 16 levels its confidence is
#: recorded in, where the three other classes score 0: their softmax gives the
#: level again.
_SHARES = np.clip(np.arange(16) * 17 + 8, 66, 255 - 1e-6) / 255
SCORES = np.log(3 * _SHARES / (1 - _SHARES)).astype(np.float32)


class RecordedSession:
    """``run(["logits"], {"rgb": ...})``, as Tile2Net's own session has it, from
    the zip of recorded answers at *path*."""

    device = "recorded"

    def __init__(self, path):
        self._answers = zipfile.ZipFile(path)
        self._pictures = {
            name.removesuffix("/photo.png"): self._pixels(name) / 255
            for name in self._answers.namelist() if name.endswith("/photo.png")
        }

    def _pixels(self, name):
        return np.asarray(Image.open(io.BytesIO(self._answers.read(name))))

    def run(self, outputs, inputs):
        shown = inputs["rgb"][0].reshape(3, 16, 64, 16, 64).mean(axis=(2, 4)).transpose(1, 2, 0)
        away, window = min((np.abs(picture - shown).mean(), window) for window, picture in self._pictures.items())
        if away > FARTHEST:
            raise ValueError(
                f"Tile2Net's answer for this window was not recorded: the nearest recorded window, {window}, is "
                f"{away:.3f} away, and {FARTHEST} is the farthest. The windows of a recorded area are known by the "
                "tiles a run of the tests reads there. utk_curio/backend/tests/_support/tile2net_answers/record.py "
                "says how to record another."
            )
        classes, confidence = self._pixels(f"{window}/classes.png"), self._pixels(f"{window}/confidence.png")
        side = len(classes) // len(confidence)
        logits = np.zeros((1, 4, *classes.shape), dtype=np.float32)
        scores = SCORES[confidence.repeat(side, axis=0).repeat(side, axis=1)]
        np.put_along_axis(logits[0], classes[None].astype(np.intp), scores[None], axis=0)
        return [logits]
