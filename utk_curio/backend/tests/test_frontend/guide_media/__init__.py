"""The guide clips' recorder: headed Chrome in kiosk mode on a real X display
under picom, recorded by ffmpeg's x11grab, every input on camera a real X
event, the scores its frames must pass (guide_media_gate.py), the probes of
what it can capture (probe_*.py, guide_media_probe.py), and the guide's
scenes, each in two takes or in one dry take that collects every problem it
meets (guide_media_scenes.py): the hand on camera (driver.py), the scenes
(scenes.py, with what the batch modules scenes_a.py to scenes_e.py share,
and those modules), the registry of every scene (registry.py), their takes
(takes.py), the scores of a take's frames (take_scores.py) and a dry take's
problems (problems.py).

Its modules need the recorder's image (Dockerfile), and the gate, probe and
scenes modules import them inside their tests, but for those that import
only the standard library at their top: driver.py, scenes.py, the batch
modules, registry.py and problems.py. The scenes module's collection reads
the registry (guide_media_scenes.SCENES), and the unit test
tests/test_guide_media_problems.py imports driver.py, problems.py and
scenes.py, the registry through guide_media_scenes, with take_scores.py,
which needs numpy and Pillow.
"""
