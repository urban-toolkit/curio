#!/bin/bash
# Can utk open a port of this machine? For ten minutes this answers on port 8443 with one word, and with nothing else.
# Then, on utk: curl -m 5 http://utk-desktop-02.evl.uic.edu:8443/
# Usage: reach.sh
set -euo pipefail
docker run -d --rm --name wrf-reach --memory 256m -p 8443:8443 wrf:4.8.1 \
  bash -c 'mkdir /tmp/word && cd /tmp/word && echo reached > index.html && exec timeout 600 python3 -m http.server 8443' > /dev/null
sleep 2
[ "$(curl -s -m 5 http://127.0.0.1:8443/)" = reached ] || { echo "It does not answer on this machine itself. What it wrote:"; docker logs wrf-reach; exit 1; }
echo "Port 8443 answers here for ten minutes. Now ask for it from utk."
