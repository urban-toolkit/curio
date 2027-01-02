#!/bin/bash
# Gives a run to the queue, on hold. The hold is a line of the run's own script, so this starts nothing: you release it.
# The run is a folder that WRF Settings wrote, in runs/ENSEMBLE/RUN.
# Usage: hand_over.sh ENSEMBLE/RUN
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN=${1:?Name the ensemble and the run, such as rio-2022/test_3h}
FOLDER=$ROOT/runs/$RUN
if [ ! -e "$FOLDER/run_wrf.py" ] || [ ! -e "$FOLDER/run.json" ]; then
  echo "$FOLDER is no run of WRF Settings: it has no run_wrf.py and run.json"
  exit 1
fi
NUMBER=$("$ROOT/bin/sbatch" --parsable --job-name "${RUN//\//.}" --chdir "$FOLDER" "$FOLDER/run_wrf.py")
NUMBER=${NUMBER%%;*}
echo "Run $RUN is job $NUMBER, on hold. To start it, and to see what it does:"
echo "  $ROOT/bin/scontrol release $NUMBER"
echo "  tail -F $FOLDER/job-$NUMBER.log"
