#!/bin/bash
# Hands each run of runs/trial over, releases it, waits for its end, and says what it took.
# Usage: trial.sh PLACE RUN...
set -uo pipefail
PLACE=$1 FAILED=0
shift
for run in "$@"; do
  echo "::group::$run"
  bash "$PLACE/setup/hand_over.sh" "trial/$run" | tee over.txt
  number=$(grep -oE 'job [0-9]+' over.txt | grep -oE '[0-9]+')
  log=$PLACE/runs/trial/$run/job-$number.log
  echo "before its release:"; "$PLACE/bin/squeue"
  "$PLACE/bin/scontrol" release "$number"
  : > "memory-$run.tsv"
  while "$PLACE/bin/squeue" -h -j "$number" 2> /dev/null | grep -q .; do
    step=$(grep -oE '[a-z]+: started' "$log" 2> /dev/null | tail -1 | cut -d: -f1)
    docker exec wrf awk -v step="${step:-waiting}" '$1 == "anon" || $1 == "shmem" { sum += $2 } END { printf "%s\t%.2f\n", step, sum / 1e9 }' /sys/fs/cgroup/memory.stat >> "memory-$run.tsv"
    sleep 3
  done
  cat "$log"
  echo "the most memory in use, in GB, by step:"
  awk -F'\t' '$2 > most[$1] { most[$1] = $2 } END { for (step in most) printf "  %s %.2f\n", step, most[step] }' "memory-$run.tsv"
  grep -q "the run is whole" "$log" || { FAILED=1; tail -n 60 "$PLACE/runs/trial/$run"/*.out; }
  ls -l "$PLACE/runs/trial/$run" | grep -E '_d0[1-9]_'
  du -sh "$PLACE/runs/trial/$run"
  echo "::endgroup::"
done
exit "$FAILED"
