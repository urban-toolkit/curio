#!/bin/bash
# Prints the server's folder: the one that WRF_PLACE names, or that of the server that is here, or ~/wrf when there is none yet.
set -euo pipefail
if [ -z "${WRF_PLACE:-}" ]; then
  if ABOUT=$(docker container inspect -f '{{range .Config.Env}}{{println .}}{{end}}' wrf-service 2>&1); then
    WRF_PLACE=$(sed -n 's/^WRF_PLACE=//p' <<< "$ABOUT")
  elif [[ $ABOUT != *"o such container"* ]]; then
    echo "Docker does not say where the server's folder is. $ABOUT" >&2
    exit 1
  fi
fi
echo "${WRF_PLACE:-$HOME/wrf}"
