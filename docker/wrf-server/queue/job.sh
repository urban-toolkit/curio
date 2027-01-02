#!/bin/bash
# What the queue runs for a run: job.sh <the run's id>. The door hands it over, and names every option of the job.
# It runs nothing of the run's folder: the script is the one that the image holds of the package.
set -euo pipefail
FOLDER=$WRF_PLACE/runs/shared/$1

# Days can lie between the handing over and this moment, and hours more until the forecast is here. The folder can be another by
# then. The system is asked where the job works, as the shell's own pwd can name a place that the folder has left.
in_its_folder() {
  local here
  here=$(/bin/pwd -P)
  if [ "$here" != "$FOLDER" ]; then
    echo "This job works in $here, and the folder of its run is $FOLDER"
    exit 1
  fi
}

in_its_folder
# The service downloads the forecast, and puts an empty file beside it once it is whole. forecast.txt names that file, as
# 20220331/00-48: the day, the hour that the forecast begins at, and the last of its hours that the run needs.
read -r FORECAST < forecast.txt
if [[ ! $FORECAST =~ ^[0-9]{8}/[0-9]{2}-[0-9]{1,3}$ ]]; then
  echo "forecast.txt names no forecast"
  exit 1
fi
echo "forecast: started"
for ((waited = 0; waited < 7200; waited += 5)); do
  [ -e "$WRF_PLACE/gfs/$FORECAST.ready" ] && break
  sleep 5
done
if [ ! -e "$WRF_PLACE/gfs/$FORECAST.ready" ]; then
  echo "The forecast $FORECAST did not come within two hours"
  exit 1
fi

in_its_folder
exec python3 -I /setup/run_wrf.py
