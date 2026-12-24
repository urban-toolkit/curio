"""What Tile2Net's model said of areas of the photos Curio ships, recorded, which
the e2e suite runs in the model's place.

Tile2Net's weights are its authors', 578 MB on figshare: a node's first run
downloads them, and no test fetches them. A shipped example runs on the model's
own answers instead. Each area has a zip here, ``<area>.zip``, whose comment
names the photo's source in ``discovery/``, with three PNGs of each window of
1,024 pixels the model read, in a folder named after the window's tile of zoom
17 (``17/33632/48718/``):

- ``photo.png``: the window's picture in 16 by 16 pixels, by which it is known,
  made from the tiles a run of the tests reads there (``PhotoService.of_a_run``);
- ``classes.png``: the class of each pixel, in 2 bits;
- ``confidence.png``: the model's confidence in 16 levels, in 128 by 128 pixels.

``test_frontend/utils/stand_ins.py`` plants them in the backend's catalog: the
answers of every area as one file, where the weights go (:func:`files`), and the
package's module with ``session.py`` at its end, which reads them in the place
of the network (:func:`sources`). ``record.py`` says how an area is recorded.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from utk_curio.backend.tests._support.tiny_tile2net import MODULE, PACKAGE

HERE = Path(__file__).resolve().parent
#: The package's module that runs the network.
SEGMENTATION = f"sources/{MODULE}/segmentation.py"

#: What that module ends with here, after ``session.py``: its network, in a
#: definition that comes after the module's own.
_IN_PLACE = '''

def _session(model_path):
    return RecordedSession(Path(model_path) / MODEL_FILE)
'''


def areas() -> list[Path]:
    """The zip of each recorded area."""
    return sorted(HERE.glob("*.zip"))


def files() -> dict[str, bytes]:
    """The answers of every area in one zip, by the name of the package's
    weights in its entry folder."""
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    [weights] = manifest["model"]["fetch"]["files"]
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as every:
        for area in areas():
            with zipfile.ZipFile(area) as answers:
                for name in answers.namelist():
                    every.writestr(zipfile.ZipInfo(name), answers.read(name))
    return {weights["path"]: held.getvalue()}


def sources() -> dict[str, str]:
    """The text of the package's module that runs the network, with the recorded
    answers in the network's place, by its path in the package."""
    texts = (PACKAGE / SEGMENTATION, HERE / "session.py")
    return {SEGMENTATION: "\n\n".join(path.read_text(encoding="utf-8") for path in texts) + _IN_PLACE}
