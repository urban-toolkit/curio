"""The guide clips' recorder: headed Chrome in kiosk mode on a real X display
under picom, recorded by ffmpeg's x11grab, every input on camera a real X
event, the scores its frames must pass (guide_media_gate.py), the probes of
what it can capture (probe_*.py, guide_media_probe.py), and the guide's
scenes, each in two takes (guide_media_scenes.py): the hand on camera
(driver.py), the scenes (scenes.py), their takes (takes.py) and the scores of
a take's frames (take_scores.py).

Nothing here is imported at collection: its modules need the recorder's
image (Dockerfile), and the gate, probe and scenes modules import them inside
their tests.
"""
