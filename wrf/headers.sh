#!/bin/bash
# What sbatch makes of the lines at the top of a run's script, in three versions of Slurm, with no queue behind it: it
# reads them first and looks for its queue after that, so "no queue" means that it took them all.
# Usage: headers.sh SCRIPT
set -uo pipefail
SCRIPT=$1 FAILED=0
printf 'ClusterName=none\nSlurmctldHost=localhost\nAuthType=auth/munge\nMessageTimeout=2\nSlurmctldTimeout=2\n' > slurm-none.conf
grep -v 'ignore-pbs' "$SCRIPT" > without.py
for image in ubuntu:22.04 ubuntu:24.04 debian:trixie; do
  docker run --rm -v "$PWD:/here:ro" "$image" bash -c '
    apt-get update -qq > /dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends slurm-client python3 > /dev/null 2>&1
    mkdir -p /etc/slurm && cp /here/slurm-none.conf /etc/slurm/slurm.conf
    sbatch --version
    for script in without.py '"$(basename "$SCRIPT")"'; do echo "== $script"; timeout 60 sbatch "/here/$script" 2>&1 | head -4; done' | tee said.txt
  sed -n "/== $(basename "$SCRIPT")/,\$p" said.txt | grep -qiE 'invalid option|unrecognized' && { echo "NO: $image does not take the script"; FAILED=1; }
done
exit "$FAILED"
