#!/bin/bash
# What the queue says of a job that a restart of its container cuts.
set -uo pipefail
PLACE=$HOME/wrf; mkdir -p "$PLACE"/{runs/shared,door,gfs,land}
docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated inside > /dev/null
docker run -d --name wrf-queue --hostname queue --network inside --init --cpus 4 --memory 9g --ulimit stack=-1:-1 -e WRF_PLACE="$PLACE" -e WRF_UID="$(id -u)" -e WRF_GID="$(id -g)" \
  -v "$PLACE/runs:$PLACE/runs" -v "$PLACE/door:$PLACE/door" -v "$PLACE/gfs:$PLACE/gfs:ro" -v "$PLACE/land:$PLACE/land:ro" wrf-queue > /dev/null
q() { docker exec -u "$(id -u):$(id -g)" wrf-queue "$@"; }
ready() { for _ in $(seq 40); do q sinfo -h -o %T 2> /dev/null | grep -Eq "$1" && break; sleep 1; done; }
ask() { python3 -c 'import socket, sys; s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall(sys.argv[2].encode() + b"\n"); print(s.makefile().readline())' "$PLACE/door/door.sock" "$1"; }
ready idle
ID=0123456789abcdef; mkdir -p "$PLACE/runs/shared/$ID"; echo 20220331/00-3 > "$PLACE/runs/shared/$ID/forecast.txt"
for round in 1 2; do
  echo "== round $round"
  ask "submit $ID" > /dev/null; number=$(q squeue -h -t PENDING -o %i); q scontrol release "$number"; sleep 12; q squeue --states=all -o '%i %T %r'
  docker restart -t 5 wrf-queue > /dev/null
  for _ in 1 2 3 4; do sleep 4; q squeue --states=all -o '%i %T %r' | tail -n +2; q sinfo -h; echo -; done
  docker exec wrf-queue grep -vE 'debug|recovered_TRIG' /var/log/slurm/slurmctld.log | tail -n 30
  cat "$PLACE/runs/shared/$ID"/job-"$number".log
done
