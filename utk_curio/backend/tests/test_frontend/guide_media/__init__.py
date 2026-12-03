"""The guide clips' recorder: headed Chrome in kiosk mode on a real X display
under picom, recorded by ffmpeg's x11grab, every input on camera a real X
event, and the scores its frames must pass (test_guide_media.py).

Nothing here is imported at collection: its modules need the recorder's
image (Dockerfile), and the test module imports them inside its tests.
"""
