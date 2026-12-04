"""Every scene the recorder can record, by name (SCENES), in the order a
dispatch that names several records them: scenes.py's own eight, then batch
A's, B's, C's, D's and E's, each in its module's order, and last each scene
that resets the stack's database, every account (Scene.resets_stack:
signup), so that it runs after every other scene of its run.

This module imports scenes.py and the batch modules (scenes_a.py to
scenes_e.py); none of them imports it, and scenes.py imports no batch
module, so no import goes round in a circle. Like them, it imports only the
standard library at its top, so a dry run's collection reads it without the
recorder's image.

Each module hands over its scenes as a tuple of classes (OWN_SCENES,
SCENES_A to SCENES_E). A scene name two classes hold, or a class with no
name, is refused here, naming the module and class of each: a scene never
replaces another silently.
"""

from __future__ import annotations

from . import scenes, scenes_a, scenes_b, scenes_c, scenes_d, scenes_e


def where(scene) -> str:
    """A scene's place: its module and class."""
    return f"{scene.__module__}.{scene.__qualname__}"


def registered(*groups) -> dict:
    """``{name: scene}`` from *groups*, each a tuple of scene classes, in
    their order, each scene that resets the stack moved after the others. A
    class with no name, or a name met twice, raises ValueError naming its
    places."""
    found: dict = {}
    for group in groups:
        for scene in group:
            if not scene.name:
                raise ValueError(f"{where(scene)} has no scene name")
            if scene.name in found:
                raise ValueError(f"the scene name {scene.name!r} is registered twice: by "
                                 f"{where(found[scene.name])} and by {where(scene)}")
            found[scene.name] = scene
    # sorted keeps the order of scenes that sort equal.
    return {scene.name: scene for scene in sorted(found.values(), key=lambda scene: bool(scene.resets_stack))}


SCENES = registered(scenes.OWN_SCENES, scenes_a.SCENES_A, scenes_b.SCENES_B, scenes_c.SCENES_C, scenes_d.SCENES_D,
                    scenes_e.SCENES_E)
