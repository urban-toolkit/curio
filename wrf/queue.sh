#!/bin/bash
# The queue alone, in two minutes: it starts, holds a run until it is released, starts eight processes as a run does,
# reaches nothing outside, and comes back after a restart. WRF is not in the image here.
# Usage: queue.sh PLACE
set -uo pipefail
PLACE=$1 FAILED=0
check() { if "${@:2}"; then echo "yes: $1"; else echo "NO: $1"; FAILED=1; fi; }
bash "$PLACE/setup/up.sh" || exit 1
"$PLACE/bin/sinfo"
folder=$PLACE/runs/trial/queue
mkdir -p "$folder" && echo '{}' > "$folder/run.json"
cat > "$folder/run_wrf.py" << 'END'
#!/usr/bin/env python3
#SBATCH --hold
#SBATCH --ntasks=8
#SBATCH --time=24:00:00
#SBATCH --no-requeue
#SBATCH --output=job-%j.log
import json, os, resource, subprocess
from pathlib import Path
print("job", os.environ["SLURM_JOB_ID"], "tasks", os.environ["SLURM_NTASKS"], "as", os.getuid(), "in", os.getcwd(), "home", os.environ.get("HOME"))
hard = resource.getrlimit(resource.RLIMIT_STACK)
print("stack", hard)
place = Path.cwd().parents[2]
mpirun = [word.replace("{processes}", "8") for word in json.loads((place / "site.json").read_text())["mpirun"]]
done = subprocess.run(mpirun + ["python3", "-c", "import os; print('rank', os.environ['OMPI_COMM_WORLD_RANK'])"], capture_output=True, text=True)
print(done.returncode, sorted(done.stdout.split("\n")), done.stderr[-1500:])
END
bash "$PLACE/setup/hand_over.sh" trial/queue | tee over.txt
number=$(grep -oE 'job [0-9]+' over.txt | grep -oE '[0-9]+')
"$PLACE/bin/squeue"
sleep 5
check "it waits on hold" bash -c "'$PLACE/bin/squeue' -h -j $number -o '%T %r' | grep -q 'PENDING JobHeldUser'"
"$PLACE/bin/scontrol" release "$number"
for _ in $(seq 40); do "$PLACE/bin/squeue" -h -j "$number" 2> /dev/null | grep -q . || break; sleep 1; done
cat "$folder/job-$number.log"
check "eight processes ran" grep -q "'rank 7'" "$folder/job-$number.log"
check "its log is mine" test -O "$folder/job-$number.log"
check "it reaches nothing outside" bash -c '! docker exec wrf curl -s -m 5 -o /dev/null https://github.com'
docker stop wrf > /dev/null && docker start wrf > /dev/null
for _ in $(seq 30); do "$PLACE/bin/sinfo" -h -o %T 2> /dev/null | grep -q idle && break; sleep 1; done
check "it comes back after a restart" bash -c "'$PLACE/bin/sinfo' -h -o %T | grep -q idle"
[ "$FAILED" = 0 ] || docker exec wrf tail -n 60 /var/log/slurm/slurmctld.log /var/log/slurm/slurmd.log
exit "$FAILED"
