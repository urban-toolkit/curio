#!/bin/bash
# Downloads what a run needs: the land data (2.8 GB, 29 GB unpacked) and a GFS forecast, every 3 hours from its start.
# Without a date it is the forecast of 2022-03-31 00:00 GMT up to 48 hours (17 files, 9.4 GB), for the test runs.
# The public archive has every day since 2021-01-01. Run this again after a break: it keeps what is whole.
# Usage: get_data.sh [YYYYMMDD [00, 06, 12 or 18 [HOURS]]]
set -euo pipefail
DAY=${1:-20220331} CYCLE=${2:-00} HOURS=${3:-48}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$ROOT/land" "$ROOT/gfs/$DAY"
# The archive's folders have one more level since 2021-03-22 12:00 GMT.
FOLDER=gfs.$DAY/$CYCLE/atmos
[ "$DAY$CYCLE" -ge 2021032212 ] || FOLDER=gfs.$DAY/$CYCLE

land() {
  [ -e "$ROOT/land/ready" ] && return
  if [ ! -e "$ROOT/land/land.tar.gz" ]; then
    curl -fsSL --retry 3 -C - -o "$ROOT/land/land.part" https://www2.mmm.ucar.edu/wrf/src/wps_files/geog_high_res_mandatory.tar.gz
    mv "$ROOT/land/land.part" "$ROOT/land/land.tar.gz"
  fi
  tar xzf "$ROOT/land/land.tar.gz" -C "$ROOT/land" --exclude='._*'
  test -d "$ROOT/land/WPS_GEOG/topo_gmted2010_30s"
  rm "$ROOT/land/land.tar.gz"
  touch "$ROOT/land/ready"
}

hour() { # a whole GFS file ends in 7777
  local name=gfs.t${CYCLE}z.pgrb2.0p25.f$1 file
  file=$ROOT/gfs/$DAY/$name
  [ -e "$file" ] && return
  curl -fsSL --retry 3 -o "$file.part" "https://noaa-gfs-bdp-pds.s3.amazonaws.com/$FOLDER/$name"
  [ "$(tail -c 4 "$file.part")" = 7777 ] || { echo "$name came cut off: run this again"; return 1; }
  mv "$file.part" "$file"
  echo "$name"
}
export -f hour
export ROOT DAY CYCLE FOLDER

land & LAND=$!
seq -f %03g 0 3 "$HOURS" | xargs -P 4 -I{} bash -c 'set -euo pipefail; hour {}'
echo "The forecast is here. Waiting for the land data."
wait "$LAND"
echo "All data is here."
