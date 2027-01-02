#!/bin/bash
# Brings the land data that every run needs into the server's folder: 2.8 GB, and 29 GB unpacked. The server itself downloads
# the forecasts. Run this again after a break: it goes on where it stopped.
# Usage: get_data.sh
set -euo pipefail
LAND=$(bash "$(dirname "$0")/place.sh")/land
mkdir -p "$LAND"
if [ ! -e "$LAND/ready" ]; then
  if [ ! -e "$LAND/land.tar.gz" ]; then
    curl -fsSL --retry 3 -C - -o "$LAND/land.part" https://www2.mmm.ucar.edu/wrf/src/wps_files/geog_high_res_mandatory.tar.gz
    mv "$LAND/land.part" "$LAND/land.tar.gz"
  fi
  tar xzf "$LAND/land.tar.gz" -C "$LAND" --exclude='._*'
  test -d "$LAND/WPS_GEOG/topo_gmted2010_30s"
  rm "$LAND/land.tar.gz"
  touch "$LAND/ready"
fi
echo "The land data is here."
