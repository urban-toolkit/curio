#!/bin/bash
# What a first look at the queue has to settle: a network that leads nowhere, releasing a job by its name, what Slurm says of a
# job that a restart cut, and which address a container sees of a caller.
set -uo pipefail
docker version --format 'docker {{.Server.Version}}, client {{.Client.Version}}'; docker compose version; nproc; id
PLACE=$HOME/wrf
mkdir -p "$PLACE"/{runs/shared,door,gfs,land}
docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated wrf-inside
docker run -d --name wrf-queue --hostname queue --network wrf-inside --init --cpus 4 --memory 9g --memory-swap 9g --pids-limit 4096 --shm-size 1g \
  --ulimit stack=-1:-1 --security-opt no-new-privileges:true -e WRF_PLACE="$PLACE" -e WRF_UID="$(id -u)" -e WRF_GID="$(id -g)" \
  -v "$PLACE/runs:$PLACE/runs" -v "$PLACE/door:$PLACE/door" -v "$PLACE/gfs:$PLACE/gfs:ro" -v "$PLACE/land:$PLACE/land:ro" wrf-queue
q() { docker exec -u "$(id -u):$(id -g)" wrf-queue "$@"; }
ready() { for _ in $(seq 40); do q sinfo -h -o %T 2> /dev/null | grep -q idle && break; sleep 1; done; }
ready
q sinfo; docker logs wrf-queue; ls -la "$PLACE/door"
docker exec wrf-queue sh -c 'cat /etc/hosts; ls /sys/class/net; ls -ld '"$PLACE"' ; cat '"$PLACE"'/site.json; ps aux | grep -E "door|slurm|munge" | grep -v grep'
ask() { python3 -c 'import socket, sys; s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall(sys.argv[2].encode() + b"\n"); print(s.makefile().readline())' "$PLACE/door/door.sock" "$1"; }
ID=0123456789abcdef
mkdir -p "$PLACE/runs/shared/$ID" "$PLACE/gfs/20220331"
echo '{}' > "$PLACE/runs/shared/$ID/run.json"; echo 20220331/00-3 > "$PLACE/runs/shared/$ID/forecast.txt"
echo "== submit, twice"; ask "submit $ID"; ask "submit $ID"
echo "== other requests"; for line in "release $ID" "submit ../../etc" "submit 0123456789abcdeg" "states " ""; do ask "$line"; done
q squeue --states=all
echo "== release by its name"; q scontrol release "jobname=$ID"; echo "ended with $?"; sleep 2; q squeue --states=all
echo "== it waits for its forecast, then runs the package's script"; sleep 3; cat "$PLACE/runs/shared/$ID"/job-*.log
touch "$PLACE/gfs/20220331/00-3.ready"; sleep 8; cat "$PLACE/runs/shared/$ID"/job-*.log; ask states
echo "== a job that a restart cuts"
rm "$PLACE/gfs/20220331/00-3.ready"; ask "submit $ID"; q scontrol release "jobname=$ID"; sleep 3; ask states
docker restart -t 10 wrf-queue; ready
ask states; sleep 20; ask states; ask "submit $ID"; q sinfo; docker logs --tail 5 wrf-queue
echo "== a job on hold outlives a restart"; docker restart -t 10 wrf-queue; ready; ask states
echo "== stop"; ask "stop $ID"
echo "== the order is that of the releases"
for one in aaaaaaaaaaaaaaaa bbbbbbbbbbbbbbbb cccccccccccccccc; do mkdir -p "$PLACE/runs/shared/$one"; echo 20220331/00-3 > "$PLACE/runs/shared/$one/forecast.txt"; ask "submit $one" > /dev/null; done
for one in cccccccccccccccc aaaaaaaaaaaaaaaa bbbbbbbbbbbbbbbb; do q scontrol release "jobname=$one"; sleep 1; done; sleep 2; q squeue -o '%i %j %T %r %Q'
touch "$PLACE/gfs/20220331/00-3.ready"; sleep 25; q squeue --states=all -o '%i %j %T %r %S'
echo "== eight processes, in a job"
cat > "$PLACE/runs/eight.sh" << 'END'
#!/bin/bash
ulimit -s; id; env | sort | grep -vE 'SLURM'
mpirun --mca ras ^slurm --mca plm ^slurm --bind-to none --oversubscribe -np 8 python3 -c "import os; print('rank', os.environ['OMPI_COMM_WORLD_RANK'])"
END
docker exec -u "$(id -u):$(id -g)" -w "$PLACE/runs" wrf-queue sbatch --ntasks=8 --output="$PLACE/runs/eight.log" "$PLACE/runs/eight.sh"; sleep 8; cat "$PLACE/runs/eight.log"
echo "== which address a container sees"
docker run -d --name look -p 8443:8443 python:3.12-slim python3 -u -m http.server 8443 > /dev/null 2>&1; sleep 3
addresses=$(hostname -I | tr ' ' '\n' | grep -v :)
for host in 127.0.0.1 $addresses; do curl -s -m 5 -o /dev/null -w "$host %{http_code}\n" "http://$host:8443/"; done
docker logs look
echo "== where the queue can go"
docker exec wrf-queue sh -c 'cat /proc/net/route; cat /etc/resolv.conf'
for to in 1.1.1.1/443 $(printf '%s/8443 ' $addresses) $(printf '%s/22 ' $addresses); do
  echo "$to from the queue: $(docker exec wrf-queue timeout 5 bash -c "echo > /dev/tcp/$to && echo REACHED" 2>&1 | tail -1)"
  echo "$to from the other: $(docker exec look timeout 5 bash -c "echo > /dev/tcp/$to && echo REACHED" 2>&1 | tail -1)"
done
echo "== the same with a network that is internal alone"
docker network create --internal wrf-plain > /dev/null; docker run -d --name plain --network wrf-plain python:3.12-slim sleep 300 > /dev/null
gateway=$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' wrf-plain)
for to in $gateway/8443 $gateway/22 $(printf '%s/8443 ' $addresses); do echo "$to: $(docker exec plain timeout 5 bash -c "echo > /dev/tcp/$to && echo REACHED" 2>&1 | tail -1)"; done
docker exec wrf-queue tail -n 20 /var/log/slurm/slurmctld.log
true
