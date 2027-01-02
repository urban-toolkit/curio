#!/bin/bash
# Hands a run over, releases it, and waits for its end, or until a step of it is done when one is named.
# Usage: rehearse.sh PLACE ENSEMBLE/RUN [STEP]
set -uo pipefail
PLACE=$1 RUN=$2 STEP=${3:-}
bash "$PLACE/setup/hand_over.sh" "$RUN" | tee over.txt
number=$(grep -oE 'job [0-9]+' over.txt | grep -oE '[0-9]+')
log=$PLACE/runs/$RUN/job-$number.log
"$PLACE/bin/squeue"
"$PLACE/bin/scontrol" release "$number"
: > memory.tsv
while "$PLACE/bin/squeue" -h -j "$number" 2> /dev/null | grep -q .; do
  docker exec wrf awk '$1 == "anon" || $1 == "shmem" { sum += $2 } END { printf "%.2f\n", sum / 1e9 }' /sys/fs/cgroup/memory.stat >> memory.tsv
  if [ -n "$STEP" ] && grep -q "$STEP: done" "$log" 2> /dev/null; then
    "$PLACE/bin/scancel" "$number"
    cat "$log"
    echo "RESULT $RUN came past $STEP, and was stopped there"
    exit 0
  fi
  sleep 10
done
cat "$log"
echo "the most memory in use, in GB: $(sort -n memory.tsv | tail -1)"
ls "$PLACE/runs/$RUN" | grep -cE '_d0[1-9]_' | sed 's/^/files of output: /'
if grep -q "the run is whole" "$log"; then echo "RESULT $RUN WHOLE"; else echo "RESULT $RUN FAILED"; exit 1; fi
