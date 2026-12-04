"""The guide clips' recorder: headed Chrome in kiosk mode on a real X display
under picom, recorded by ffmpeg's x11grab, every input on camera a real X
event, the scores its frames must pass (guide_media_gate.py), the probes of
what it can capture (probe_*.py, guide_media_probe.py), and the guide's
scenes, each in two takes or in one dry take that collects every problem it
meets (guide_media_scenes.py): the hand on camera (driver.py), the scenes
(scenes.py), their takes (takes.py), the scores of a take's frames
(take_scores.py) and a dry take's problems (problems.py).

Its modules need the recorder's image (Dockerfile), and the gate, probe and
scenes modules import them inside their tests, but for three that import
only the standard library: driver.py, scenes.py and problems.py. A dry run's
collection reads scenes.py's scenes (guide_media_scenes.dry_scenes), and the
unit test tests/test_guide_media_problems.py imports the three, with
take_scores.py, which needs numpy and Pillow.
"""
