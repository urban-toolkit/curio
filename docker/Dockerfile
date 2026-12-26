# 1 in CI's builds only: build-image's, and the jobs that build their own image
# through the CI compose overlays. The image then also holds what
# `curio.py setup --with-examples` installs, so a CI stack boots without
# installing anything and the jobs copy the packages out for the pytest they
# run on the runner. Every other build, the deploy's among them, leaves it at
# 0 and builds the image as before. Declared before the first FROM, so the
# FROM lines below can name a stage with it.
ARG CURIO_CI_SETUP=0

# -----------------------------------------------------------------------------
# Stage 1: Unified Python service (no Node required)
# -----------------------------------------------------------------------------
# Both base images are pinned by digest. A new image under the same tag
# otherwise changes every layer below with no change here: on 11-08 one left
# main's layer cache unused and gave each commit an image with no layer in
# common with the last. A bump is an edit of the digest, and the Dockerfile is
# one of build-image's early inputs, so main then builds and its layer cache
# gets the new layers.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS python_base

ENV PYTHONUNBUFFERED=1 LOG_TO_STDOUT=true
WORKDIR /app

# Node 26, not 24: from 24.17 on, Node 24's bundled undici crashes the sandbox's
# PBF downloads with assert(!this.paused) (nodejs/undici#5360, fixed in undici
# 8.6; see utk_curio/sandbox/app/worker.py). Node 26 bundles undici 8.
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl gdal-bin libsm6 libxext6 ffmpeg \
    && curl -fsSL https://deb.nodesource.com/setup_26.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# PyTorch and torchvision, so node code runs torch models with nothing to
# install, on the GPU when it can reach one. On x86_64 they are the CUDA 12.9
# builds, whose wheels are the image's CUDA: NVIDIA's pip packages of the
# CUDA 12.9 runtime libraries (cudart, cuBLAS, cuFFT, cuRAND, cuSOLVER,
# cuSPARSE, nvJitLink, NVRTC), cuDNN and NCCL. CUDA 12.9 runs on an R525 or
# newer driver, so on arcade's R550 too, where CUDA 13 does not; torch 2.13.0
# is the newest torch with a 12.9 build, and 12.8 and later builds cover the
# RTX PRO 6000's sm_120. Exact local versions, so pip never takes PyPI's
# CUDA 13 wheel of the same number; PyPI is there for the dependencies only it
# has. Elsewhere (a Mac's arm64, which has no NVIDIA GPU) the CPU builds. The
# driver's libcuda.so.1 and the GPU come from the host, through its NVIDIA
# Container Toolkit, to a container that asks for a GPU
# (docker-compose.ci-shards.yml), so the build stops on a copy of it anywhere
# in the image, which would hide the host's. CURIO_TORCH=cpu takes the CPU
# builds on x86_64 too: build-image's image, which only jobs that never reach
# a GPU pull. Unpacked, this layer is 7.5 GB of CI's 11.6 GB image with the
# CUDA builds and 1 GB with the CPU builds (11-08), and up to 44 arcade
# runners hold a copy at once.
ARG CURIO_TORCH=cuda
RUN set -eu; \
    case "$CURIO_TORCH/$(dpkg --print-architecture)" in \
      cuda/amd64) build=cu129 ;; \
      cuda/*|cpu/*) build=cpu ;; \
      *) echo "CURIO_TORCH is cuda or cpu, not $CURIO_TORCH" >&2; exit 1 ;; \
    esac; \
    pip install --no-cache-dir \
      --index-url "https://download.pytorch.org/whl/$build" --extra-index-url https://pypi.org/simple \
      "torch==2.13.0+$build" "torchvision==0.28.0+$build"; \
    if find / -xdev -name 'libcuda.so.1' -not -path '*/stubs/*' | grep .; then \
      echo "The image holds a CUDA driver library, which would hide the host's." >&2; \
      exit 1; \
    fi

# Repo-root node_modules for the sandbox's Node.js subprocess
# (@urban-toolkit/autk-db, see utk_curio/sandbox/app/worker.py), whose
# package.json installs autk-db from the tarball the frontend vendors
# (utk_curio/frontend/urban-workflows/vendor/autark/README.md), so that folder
# comes first too. Early layer: only rebuilds when the root package.json, its
# lockfile or that folder changes; the npm install in
# utk_curio/cli/dependencies.py::_ensure_root_node_modules at container start
# then becomes a fast idempotent no-op.
COPY package.json package-lock.json ./
COPY utk_curio/frontend/urban-workflows/vendor/autark/ utk_curio/frontend/urban-workflows/vendor/autark/
RUN npm ci --no-audit --no-fund

# Before the source, so a code change reuses this layer: pip needs nothing but
# the requirements file, and reinstalling everything on every commit was most
# of a build.
COPY requirements.txt ./
RUN pip install --upgrade pip setuptools wheel && \
    pip install --prefer-binary --no-cache-dir -r requirements.txt

FROM python_base AS ci_deps_0

# CI only. The libraries setup installs from the package manifests, as setup's
# own walk lists them, with those of every other package Curio ships, whose
# code the suites run too (scripts/ci_requirements.py writes the file),
# installed before the source is copied. COPY keys its cache on the file's content, so a
# commit that changes no dependency reuses this layer. The pip command is the
# launcher's (install_python_deps). No browser: the e2e suite drives each
# runner's own Chrome (browser_type_launch_args in the tests' conftest).
FROM python_base AS ci_deps_1
# qemu-user, for its qemu-x86_64: test_packages/test_ddrnet_on_every_cpu.py
# runs DDRNet23-Slim under it on an emulated AVX2 CPU without VNNI (-cpu
# Haswell), whose scores must equal this CPU's. The package brings an emulator
# for each of about thirty architectures, 476 MB in all, so only x86_64's
# stays, and the build stops if it does not run. Before the requirements, so a
# change to them reuses this layer.
RUN apt-get update && apt-get install -y --no-install-recommends qemu-user \
    && find /usr/bin -name 'qemu-*' ! -name 'qemu-x86_64*' -delete \
    && qemu-x86_64 --version && ls -l /usr/bin/qemu-x86_64* \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/ci-requirements.txt /ci-requirements.txt
RUN pip install --no-input --no-cache-dir -r /ci-requirements.txt

FROM ci_deps_${CURIO_CI_SETUP} AS runtime_base

COPY curio.py ./
# pyproject.toml / MANIFEST.in / setup.py are what carry agents/ and skills/,
# every file of every folder in them, into an sdist and a wheel, and setup.py copies the
# package.json and package-lock.json above into the wheel.
# tests/test_agents/test_prompt_assets.py and
# tests/test_scripts/test_launcher_sandbox_nodejs.py assert against these
# files, and CI runs the backend suite INSIDE this image, so without them here
# the packaging assertions cannot run where they matter.
COPY pyproject.toml MANIFEST.in setup.py ./
COPY scripts/ scripts/
# The Agent Catalog Curio ships, one folder each: the agents, with their own
# prompts, and the base entry, with the pages they share. Beside it, the
# skills the agents read, one folder each.
COPY agents/ agents/
COPY skills/ skills/
COPY packages/ packages/
COPY datasets/ datasets/
# The Discovery Catalog's source manifests. Needed for the same reason
# datasets/ is: the catalog root is read from the image, and without this the
# roster is empty and every source is a 404.
COPY discovery/ discovery/
COPY docs/examples/ docs/examples/
COPY docs/schemas/ docs/schemas/
# Local Relief, the example model package beside the guide that brings a model
# to Curio, which the tests run; the wheel leaves it out.
COPY docs/bring-your-own-model/ docs/bring-your-own-model/
# DuckDB's spatial and json extensions, which the backend seeds into
# ~/.duckdb for node runs and serves to the browser worker (#318). Without
# them here every fresh database reaches extensions.duckdb.org. Before the
# source, which changes on nearly every commit, so this layer is reused.
COPY vendor/ vendor/
COPY utk_curio/ utk_curio/

# -----------------------------------------------------------------------------
# Stage 2: Build frontends with Node (avoids NodeSource on slim in CI)
# -----------------------------------------------------------------------------
FROM node:26-bookworm-slim@sha256:add5c17c14752c54d2f3d519ec46a3815684d41c33f198bcb09fb998f7dcbf68 AS frontend_builder
# The dependencies first, from the manifests and the vendored tarballs they
# name (vendor/autark/README.md), so a source change reuses the npm layer and
# only rebuilds.
WORKDIR /src/utk_curio/frontend/urban-workflows
COPY utk_curio/frontend/urban-workflows/package.json utk_curio/frontend/urban-workflows/package-lock.json ./
COPY utk_curio/frontend/urban-workflows/vendor/ vendor/
RUN npm install

COPY utk_curio/frontend/ /src/utk_curio/frontend/
# Every step of package.json's build script except build:packages, with
# node_modules/.bin on PATH as npm run sets it. build:packages writes
# packages/*/scripts/behaviors.js, which the image never takes from this
# stage: its packages/ are the committed files runtime_base copies. So this
# stage needs no packages/, and a change there no longer rebuilds the bundle.
# The steps are read from the script, so a step added there runs here too,
# and the build stops if build:packages is no longer one of them.
# webpack's filesystem cache (node_modules/.cache) is deleted in the same
# step: no build reads it from this layer again, and it made up most of the
# layer that CI exports to its layer cache.
RUN steps=$(node -e "const all=require('./package.json').scripts.build.split('&&').map(s=>s.trim());const rest=all.filter(s=>s!=='npm run build:packages');if(rest.length!==all.length-1){console.error('no npm run build:packages step to leave out of: '+all.join(' && '));process.exit(1)}console.log(rest.join(' && '))") \
    && PATH="$PWD/node_modules/.bin:$PATH" sh -c "$steps" \
    && rm -rf node_modules/.cache

# The build stops when the main script, which every page loads whole, or the
# canvas's part passes its limit. A step of its own, not one of `npm run
# build`: a clone runs that when Curio starts, and does not start when it fails.
RUN node scripts/check-script-sizes.cjs

# Record the webpack mode the bundle was built in, in the file curio.py's
# launcher reads (utk_curio/cli/frontend_build.py::_build_stamp_reason). The launcher writes
# this stamp itself, but only when IT runs the build; this stage runs webpack
# directly, and a dist/ with no stamp reads as "built in an unrecorded mode",
# which rebuilds the bundle on every container start. The mode is parsed
# from package.json the same way _frontend_build_mode does, so the two cannot
# drift.
RUN node -e "const s=require('./package.json').scripts.build||'';const m=/--mode\s+(\S+)/.exec(s);require('fs').writeFileSync('dist/.curio-build',(m?m[1]:'unknown')+'\n')"

# CI only, beside the frontend build: setup on the whole source. It finds the
# libraries above installed and reports any that does not import. One a stale
# scripts/ci-requirements.txt left out (a unit test reports that too) it
# installs here. Its log folder is removed after it.
FROM runtime_base AS checked_1
RUN PYTHONDONTWRITEBYTECODE=1 python curio.py setup --with-examples && rm -rf .curio

FROM runtime_base AS checked_0

# -----------------------------------------------------------------------------
# Stage 3: Final image: Python runtime + built frontend assets
# -----------------------------------------------------------------------------
FROM checked_${CURIO_CI_SETUP} AS runtime

# Production mode: serve built frontend with Python http.server on 8080
ENV CURIO_DEV=0

# Unprivileged account for isolated node execution
# (utk_curio/sandbox/isolation/). Creating it changes nothing on its own: the
# container still runs as root and no process uses this account unless a launch
# turns isolation on, which --deploy does by discovering this very account. It exists here because
# isolation needs it in the image: it turns on a system account for each of
# Curio's accounts, which node code runs as, and every run of node code carries
# its group.
#
# Deliberately NOT adding a `USER` directive or chowning anything. CI depends on
# the container running as root and works around bind-mount ownership with
# `umask 000` (see docker-compose.ci.yml), and the live deployments bind-mount
# ./instance, ./.curio and ./datasets from the host. Tightening those globally
# would break both for the sake of a feature that is off by default. The
# permissions that isolation needs are applied at runtime, only when isolation
# is actually enabled, by utk_curio/sandbox/isolation/hardening.py.
RUN groupadd --system curio-exec \
    && useradd --system --gid curio-exec --no-create-home \
        --shell /usr/sbin/nologin curio-exec

# nginx, which `curio.py start --backend-processes N` puts in front of the N
# backend processes (utk_curio/cli/backend_group.py). A layer of its own in
# this last stage, so the large layers above stay cached.
RUN apt-get update && apt-get install -y --no-install-recommends nginx \
    && rm -rf /var/lib/apt/lists/* \
    && nginx -v

# Adjust these COPY paths if your build outputs to "build/" instead of "dist/"
COPY --from=frontend_builder /src/utk_curio/frontend/urban-workflows/dist \
    /app/utk_curio/frontend/urban-workflows/dist

# Expose necessary ports. The sandbox (2000) is deliberately NOT exposed: it
# runs arbitrary user code and is reached only by the backend over loopback
# inside this container.
EXPOSE 5002 8080

# Dockerfile with Health Check
HEALTHCHECK --start-period=180s --interval=30s --timeout=60s --retries=20 CMD \
  curl -sf http://localhost:2000/health && \
  curl -sf http://localhost:5002/health && \
  curl -sf http://localhost:8080

# RUN chmod +x curio.py && ln -s /app/curio.py /usr/local/bin/curio
# The sandbox binds 127.0.0.1 (the default) rather than 0.0.0.0. Backend and
# sandbox share this container, so loopback is all the backend needs, and
# binding the wider interface published an unauthenticated code-execution API
# to anything that could reach the container.
# The frontend listens on --frontend-host (localhost by default), and the port
# Docker publishes reaches only the container's own address, so it asks for
# 0.0.0.0, as the backend does.
# The weights of the examples' models download into .curio, which
# docker-compose.yml mounts from the host, so the next container finds them.
CMD ["python", "curio.py", "start", "all", "--backend-host", "0.0.0.0", "--backend-port", "5002", "--frontend-host", "0.0.0.0", "--sandbox-port", "2000", "--with-examples", "--model-weights-dir", "/app/.curio/model-weights"]