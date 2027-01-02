#!/bin/bash
# What the queue's container does as it starts: a user with the owner's number, what the script of a run has to know of this
# place, the queue, and the door, which has the owner's number from its first moment.
set -euo pipefail
getent group "$WRF_GID" > /dev/null || groupadd -g "$WRF_GID" wrfuser
getent passwd "$WRF_UID" > /dev/null || useradd -u "$WRF_UID" -g "$WRF_GID" -M -d "$WRF_PLACE" -s /bin/bash wrfuser
cp /setup/site.json "$WRF_PLACE/site.json"
install -d -o munge -g munge -m 755 /run/munge
install -d -o slurm -g slurm -m 755 /var/spool/slurmctld /var/log/slurm
install -d -m 755 /var/spool/slurmd
runuser -u munge -- /usr/sbin/munged --force
# When Slurm's controller ends it is started again, and finds its jobs in its own folder. What it writes is in the container's log.
while true; do
  slurmctld -D || echo "slurmctld ended with $?"
  sleep 2
done &
# No job outlives its container. One that the queue still takes for running is lost, and is told so to whoever asks.
until scontrol update NodeName=queue State=DOWN Reason=start 2> /dev/null; do sleep 1; done
while true; do
  setpriv --reuid "$WRF_UID" --regid "$WRF_GID" --clear-groups python3 -I /setup/door.py || true
  sleep 2
done &
exec slurmd -D
