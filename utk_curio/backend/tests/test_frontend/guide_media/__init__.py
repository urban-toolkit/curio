"""The guide clips' recorder: headed Chrome in kiosk mode on a real X display
under picom, recorded by ffmpeg's x11grab, every input on camera a real X
event, and the scores its frames must pass (guide_media_gate.py).

Nothing here is imported at collection: its modules need the recorder's
image (Dockerfile), and the gate module imports them inside its tests.
"""
