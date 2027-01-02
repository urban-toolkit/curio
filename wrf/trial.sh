#!/bin/bash
# Hands each run of runs/trial over, releases it, waits for its end, and says what it took. Of a run that fails, what each
# process wrote last.
# Usage: trial.sh PLACE RUN...
set -uo pipefail
PLACE=$1 FAILED=0
shift
for run in "$@"; do
  echo "::group::$run"
  folder=$PLACE/runs/trial/$run
  bash "$PLACE/setup/hand_over.sh" "trial/$run" | tee over.txt
  number=$(grep -oE 'job [0-9]+' over.txt | grep -oE '[0-9]+')
  log=$folder/job-$number.log
  "$PLACE/bin/scontrol" release "$number"
  : > "memory-$run.tsv"
  began=$SECONDS
  while "$PLACE/bin/squeue" -h -j "$number" 2> /dev/null | grep -q .; do
    step=$(grep -oE '[a-z]+: started' "$log" 2> /dev/null | tail -1 | cut -d: -f1)
    docker exec wrf awk -v step="${step:-waiting}" '$1 == "anon" || $1 == "shmem" { sum += $2 } END { printf "%s\t%.2f\n", step, sum / 1e9 }' /sys/fs/cgroup/memory.stat >> "memory-$run.tsv"
    sleep 3
    if [ -n "${MOST_MINUTES:-}" ] && [ $((SECONDS - began)) -gt $((MOST_MINUTES * 60)) ]; then
      echo "STOPPED after $MOST_MINUTES minutes, at $(grep -h 'Timing for main' "$folder"/rsl.error.0000 | tail -1)"
      "$PLACE/bin/scancel" "$number"
      sleep 8
    fi
  done
  grep -v 'Timing for main' "$log"
  echo "the most memory in use, in GB, by step:"
  awk -F'\t' '$2 > most[$1] { most[$1] = $2 } END { for (step in most) printf "  %s %.2f\n", step, most[step] }' "memory-$run.tsv"
  if ! grep -q "the run is whole" "$log"; then
    FAILED=1
    echo "RESULT $run FAILED"
    grep -h 'Timing for main' "$folder"/rsl.error.0000 | tail -1
    for one in "$folder"/rsl.error.*; do
      echo "== $(basename "$one"): $(grep -ciE 'cfl' "$one") lines on cfl"
      grep -iE 'cfl' "$one" | sed -n '1,3p'
      grep -v 'Timing for' "$one" | tail -n 14
    done
  else
    echo "RESULT $run WHOLE"
    grep -hciE 'cfl' "$folder"/rsl.error.* "$folder"/wrf.log 2> /dev/null | paste -sd' ' | sed 's/^/lines on cfl, by process: /'
  fi
  ls -l "$folder" | grep -E '_d0[1-9]_' | awk '{ print $5, $9 }'
  du -sh "$folder"
  echo "::endgroup::"
done
exit "$FAILED"
