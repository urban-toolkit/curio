"""The guide clips' recorder: headed Chrome in kiosk mode on a real X display
under picom, recorded by ffmpeg's x11grab, every input on camera a real X
event, the scores its frames must pass (guide_media_gate.py), and the
probes of what it can capture (probe_*.py, guide_media_probe.py).

Nothing here is imported at collection: its modules need the recorder's
image (Dockerfile), and the gate and probe modules import them inside their
tests.
"""
