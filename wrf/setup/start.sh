#!/bin/bash
# What the container does as it starts: a user with your number, so that you own every file of a run, then the queue.
set -euo pipefail
getent group "$WRF_GID" > /dev/null || groupadd -g "$WRF_GID" wrfuser
getent passwd "$WRF_UID" > /dev/null || useradd -u "$WRF_UID" -g "$WRF_GID" -M -d "$WRF_ROOT" -s /bin/bash wrfuser
install -d -o munge -g munge -m 755 /run/munge
install -d -o slurm -g slurm -m 755 /var/spool/slurmctld /var/log/slurm
install -d -m 755 /var/spool/slurmd
runuser -u munge -- /usr/sbin/munged --force
slurmctld
exec slurmd -D
