#!/bin/bash
# Starts the queue: one run at a time, on 8 processors and in at most 10 GB of memory. The queue needs an address of its
# own, so the container has a network, but one that leads nowhere outside.
# A run writes into runs/ alone: it sees the setup, the land data and the weather data, and cannot change them.
# The runs of setup/runs come along, if they are new.
# Usage: up.sh
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PROCESSORS=$(nproc)
[ "$PROCESSORS" -le 10 ] || PROCESSORS=10
mkdir -p "$ROOT/bin" "$ROOT/runs" "$ROOT/land" "$ROOT/gfs"
for name in sbatch squeue scontrol scancel sinfo; do ln -sf ../setup/slurm "$ROOT/bin/$name"; done
cp "$ROOT/setup/site.json" "$ROOT/site.json"
for run in "$ROOT"/setup/runs/*/*; do
  new=$ROOT/runs/${run#"$ROOT/setup/runs/"}
  [ -e "$new" ] || { mkdir -p "$(dirname "$new")"; cp -R "$run" "$new"; }
done
chmod +x "$ROOT/setup/slurm"
docker network inspect wrf-inside > /dev/null 2>&1 || docker network create --internal wrf-inside > /dev/null
docker run -d --name wrf --hostname wrf --init --restart unless-stopped --network wrf-inside \
  --cpus "$PROCESSORS" --cpu-shares 512 --memory 10g --memory-swap 10g --pids-limit 4096 \
  --shm-size 1g --ulimit stack=-1:-1 \
  -e WRF_ROOT="$ROOT" -e WRF_UID="$(id -u)" -e WRF_GID="$(id -g)" \
  -v "$ROOT/runs:$ROOT/runs" -v "$ROOT/setup:$ROOT/setup:ro" -v "$ROOT/setup/slurm.conf:/etc/slurm/slurm.conf:ro" \
  -v "$ROOT/land:$ROOT/land:ro" -v "$ROOT/gfs:$ROOT/gfs:ro" -v "$ROOT/site.json:$ROOT/site.json:ro" \
  wrf:4.8.1 bash "$ROOT/setup/start.sh"
for _ in $(seq 30); do
  if "$ROOT/bin/sinfo" -h -o %T 2> /dev/null | grep -q idle; then echo "The queue is ready."; exit 0; fi
  sleep 1
done
echo "The queue did not come up. What it wrote:"
docker logs --tail 30 wrf
docker exec wrf tail -n 30 /var/log/slurm/slurmctld.log /var/log/slurm/slurmd.log
exit 1
