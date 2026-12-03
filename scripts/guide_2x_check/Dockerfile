# The guide 2x check's own image (diag/guide-2x only, never merged): a real X
# display for headed Chrome, so the recording shows Chrome's own drag and drop
# and nothing drawn over the page. .github/workflows/guide-2x-check.yml builds
# it under a tag of the run's own, runs check.py in it with the checkout
# mounted read-only, and removes it; nothing is installed on the runner.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# Chrome from Google's repository, as the arcade runner image has it; Xvfb and
# the X tools; two compositing managers (Chrome on X11 may draw a drag image
# only under one); xdotool; ffmpeg with x11grab; two cursor themes; the Vulkan
# loader and vulkaninfo; fonts for fallback text; Python.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
 && install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /etc/apt/keyrings/google.gpg \
 && echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/google.gpg] http://dl.google.com/linux/chrome/deb/ stable main" \
      > /etc/apt/sources.list.d/google-chrome.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      google-chrome-stable \
      xvfb x11-utils x11-xserver-utils xdotool xcompmgr picom \
      ffmpeg \
      adwaita-icon-theme dmz-cursor-theme \
      fonts-dejavu-core fonts-liberation \
      libvulkan1 vulkan-tools \
      python3 python3-venv \
      libatomic1 \
 && rm -rf /var/lib/apt/lists/*

# Playwright starts Chrome and reads the page's state, off camera only;
# python-xlib sends every on-camera move, press and release through XTest;
# NumPy and Pillow read the frames.
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir playwright numpy pillow python-xlib
ENV PATH=/opt/venv/bin:$PATH \
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1

# NVIDIA's Vulkan driver through its EGL library, as the arcade runner image
# has it (uic-evl/evl-github-runners): the manifest the NVIDIA Container Toolkit
# installs names libGLX_nvidia.so.0, which finds no device without NVIDIA's
# own X server. check.py points Vulkan here when the library is in the
# container.
RUN mkdir -p /etc/guide-2x \
 && printf '%s\n' '{"file_format_version": "1.0.0", "ICD": {"library_path": "libEGL_nvidia.so.0", "api_version": "1.3.277"}}' \
      > /etc/guide-2x/nvidia_egl_icd.json \
 && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix

# Chrome's own policy that keeps its warning bar for command-line flags (it
# names --no-sandbox, which Playwright passes as root) off the screen, so the
# page is all a headed window shows.
RUN mkdir -p /etc/opt/chrome/policies/managed \
 && printf '%s\n' '{"CommandLineFlagSecurityWarningsEnabled": false}' \
      > /etc/opt/chrome/policies/managed/guide-2x.json
