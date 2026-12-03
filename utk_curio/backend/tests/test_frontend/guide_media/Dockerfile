# The guide recorder's image: the stack's CI image (BASE, which the compose
# build names curio-ci-curio) with a real X display for headed Chrome and the
# tools that record it, so test_guide_media.py runs with the e2e harness and
# the image's own Python packages (Playwright, pytest, NumPy and Pillow come
# with requirements.txt). The guide-media job of
# .github/workflows/docker-compose.yml builds it with this folder as its
# context under a tag of its run, runs the test module in it as root with the
# GPU, and removes it; nothing is installed on the runner.
ARG BASE=curio-ci-curio
FROM ${BASE}

ENV DEBIAN_FRONTEND=noninteractive

# Chrome from Google's repository; Xvfb and the X tools; picom, the
# compositing manager under which Chrome on X11 draws its drag image; ffmpeg,
# whose x11grab records the screen; the Vulkan loader and vulkaninfo; a font
# for fallback text; libatomic1, which Chrome's GPU path loads; two cursor
# themes, the recording's default among them.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
 && install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /etc/apt/keyrings/google.gpg \
 && echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/google.gpg] http://dl.google.com/linux/chrome/deb/ stable main" \
      > /etc/apt/sources.list.d/google-chrome.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      google-chrome-stable \
      xvfb x11-utils x11-xserver-utils picom \
      ffmpeg libatomic1 libvulkan1 vulkan-tools \
      fonts-dejavu-core \
      adwaita-icon-theme dmz-cursor-theme \
 && rm -rf /var/lib/apt/lists/*

# More X cursor themes for the cursor sheet, each package alone, so one this
# Debian lacks leaves the rest; the two lists say which installed and which
# did not (cursors.py reads them).
RUN mkdir -p /etc/guide-media \
 && printf '%s\n' adwaita-icon-theme dmz-cursor-theme > /etc/guide-media/cursor-packages-installed.txt \
 && : > /etc/guide-media/cursor-packages-missing.txt \
 && apt-get update \
 && for package in breeze-cursor-theme xcursor-themes oxygen-cursor-theme chameleon-cursor-theme \
      bibata-cursor-theme yaru-theme-icon volantes-cursors comixcursors-righthanded; do \
      if apt-get install -y --no-install-recommends "$package"; then \
        echo "$package" >> /etc/guide-media/cursor-packages-installed.txt; \
      else \
        echo "$package" >> /etc/guide-media/cursor-packages-missing.txt; \
      fi; \
    done \
 && rm -rf /var/lib/apt/lists/*

# XTest, for every move, press, release and key on camera, into the image's
# own Python.
RUN pip install --no-cache-dir python-xlib==0.33

# NVIDIA's Vulkan driver through its EGL library, as the arcade runner image
# has it (uic-evl/evl-github-runners): the manifest the NVIDIA Container
# Toolkit installs names libGLX_nvidia.so.0, which finds no device without
# NVIDIA's own X server. chrome.py points Vulkan here when the library is in
# the container. Then the X sockets' folder, and Chrome's own policy that
# keeps its warning bar for command-line flags (it names --no-sandbox, which
# Playwright passes as root) off the screen, so the page is all the window
# shows.
RUN printf '%s\n' '{"file_format_version": "1.0.0", "ICD": {"library_path": "libEGL_nvidia.so.0", "api_version": "1.3.277"}}' \
      > /etc/guide-media/nvidia_egl_icd.json \
 && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix \
 && mkdir -p /etc/opt/chrome/policies/managed \
 && printf '%s\n' '{"CommandLineFlagSecurityWarningsEnabled": false}' \
      > /etc/opt/chrome/policies/managed/guide-media.json
