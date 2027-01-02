#!/bin/bash
# Builds the two images of a WRF server and starts its containers (README.md). Run it again after an update of the checkout,
# or with an option to change that setting.
#
# Usage: up.sh [--name NAME] [--allow ADDRESS[,ADDRESS]] [--port PORT]
#   --name   the name that people type in WRF Settings, such as weather.your-uni.edu. The first start needs it
#   --allow  the addresses that may ask, such as 192.0.2.10 or 192.0.2.0/28. The first start needs them
#   --port   the port of this machine: 8443 unless you name another
#
# Everything that the server keeps is in ~/wrf, or in the folder that WRF_PLACE names at the first start.
set -euo pipefail
stop() { echo "$*" >&2; exit 1; }

HERE=$(cd "$(dirname "$0")" && pwd -P)
[ "$(id -u)" != 0 ] || stop "Run this as yourself and not as root: the files of the runs are yours."
DOCKER=$(docker version --format '{{.Server.Version}}') || stop "Docker does not answer."
PLACE=$(bash "$HERE/place.sh")
if [ "$(docker inspect -f '{{.State.Running}} {{.Config.Image}}' wrf 2> /dev/null)" = "true wrf:4.8.1" ]; then
  stop "The container wrf runs here, a queue for WRF that was set up by hand, and this machine's memory is for one of the two.
When none of its runs goes, take it away, then run this again. Every file in $PLACE stays:
  docker rm -f wrf && docker network rm wrf-inside"
fi
[ "${DOCKER%%.*}" -ge 28 ] || stop "This needs Docker 28 or newer, for a network on which the model cannot reach this machine. Here is $DOCKER."
mkdir -p "$PLACE"/{runs/shared,results,state,gfs,land,door,secrets}
chmod 700 "$PLACE/secrets" "$PLACE/state" "$PLACE/door"
PLACE=$(cd "$PLACE" && pwd -P)
[[ $PLACE =~ ^[A-Za-z0-9_./-]+$ ]] || stop "The path of the server's folder may have letters, digits, dots, - and _ alone: $PLACE"

# --- The settings, kept in the folder from one start to the next ---
NAME='' ALLOW='' PORT=8443
if [ -e "$PLACE/settings" ]; then
  while IFS='=' read -r word value; do
    case $word in NAME) NAME=$value ;; ALLOW) ALLOW=$value ;; PORT) PORT=$value ;; esac
  done < "$PLACE/settings"
fi
WAS=$NAME
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || stop "$1 needs a value."
  case $1 in
    --name) NAME=$2 ;;
    --allow) ALLOW=$2 ;;
    --port) PORT=$2 ;;
    *) stop "There is no option $1. The options are --name, --allow and --port." ;;
  esac
  shift 2
done
PART='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
[[ $NAME =~ ^$PART(\.$PART)*$ ]] || stop "--name takes the name of this machine, in lower case and without a port."
[[ $ALLOW =~ ^[0-9./,]+$ ]] || stop "--allow takes the addresses that may ask, with a comma between two."
[[ $PORT =~ ^[0-9]{1,5}$ ]] || stop "--port takes a number."
if [ -n "$WAS" ] && [ "$WAS" != "$NAME" ] && [ -e "$PLACE/secrets/server.key" ]; then
  stop "This server is $WAS, and its certificate says so. To rename it, take $PLACE/secrets/server.key away first. Each Curio then needs the section of wrf key anew."
fi
printf 'NAME=%s\nALLOW=%s\nPORT=%s\n' "$NAME" "$ALLOW" "$PORT" > "$PLACE/settings"

PROCESSORS=$(nproc)
[ "$PROCESSORS" -le 10 ] || PROCESSORS=10
WRF_UID=$(id -u) WRF_GID=$(id -g)
export WRF_PLACE=$PLACE WRF_NAME=$NAME WRF_ALLOW=$ALLOW WRF_PORT=$PORT WRF_PROCESSORS=$PROCESSORS WRF_MODEL=${WRF_MODEL:-wrf} WRF_UID WRF_GID
export COMPOSE_FILE=${COMPOSE_FILE:-$HERE/docker-compose.yml}
# An image that is built again from the same files stays the same image, and its container stays as it is.
export BUILDX_NO_DEFAULT_ATTESTATIONS=1

# --- The images, and the server's own certificate ---
echo "Building the images. The first time takes 15 to 30 minutes, most of it for WRF."
docker compose build
if [ ! -e "$PLACE/secrets/server.key" ]; then
  docker run --rm --network none --user "$WRF_UID:$WRF_GID" -v "$PLACE/secrets:/secrets" wrf-service sh /app/certificate.sh "$NAME" /secrets
fi
(umask 077 && touch "$PLACE/secrets/keys")

# --- The containers ---
# A queue that runs and has not answered for 30 seconds does not come back by itself.
if [ "$(docker container inspect -f '{{.State.Running}}' wrf-queue 2> /dev/null)" = true ] &&
  ! docker exec wrf-queue timeout 30 sh -c 'until squeue -h; do sleep 1; done' > /dev/null 2>&1; then
  echo "The queue runs and does not answer, so it is started anew. A run that went is lost."
  docker restart wrf-queue > /dev/null
fi
anew() { # whether the queue's container would be made anew
  [ "$(docker inspect -f '{{.Image}}' wrf-queue)" != "$(docker image inspect -f '{{.Id}}' wrf-queue)" ] ||
    [ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.config-hash"}}' wrf-queue)" != "$(docker compose config --hash queue | cut -d' ' -f2)" ]
}
if docker inspect wrf-queue > /dev/null 2>&1 && [ -n "$(docker exec wrf-queue squeue -h -t RUNNING 2> /dev/null)" ] && anew; then
  stop "A run goes, and this update starts the queue anew, which would end it. Come back when it is done, or end it with wrf stop."
fi
docker compose up --detach --quiet-pull
UP='' END=$((SECONDS + 90))
while [ "$SECONDS" -lt "$END" ]; do  # Slurm's own commands wait 10 seconds and more for a controller that is not there
  docker exec wrf-queue timeout 20 sinfo -h -o %T 2> /dev/null | grep -Eq 'idle|mixed|allocated' &&
    docker exec wrf-service python3 /app/server.py tell '{"do": "list"}' > /dev/null 2>&1 && UP=yes && break
  sleep 1
done
if [ -z "$UP" ]; then
  docker compose logs --tail 30
  stop "The server did not come up. Above is what it wrote."
fi

# --- The model's container reaches nothing: not the world, and no port of this machine that is open ---
OWN=$(hostname -I | tr ' ' '\n' | grep -v : || true)
for to in 1.1.1.1/443 $(printf '%s/22 ' $OWN) $(printf "%s/$PORT " $OWN); do
  if docker exec wrf-queue timeout 3 bash -c "exec 3<> /dev/tcp/$to" 2> /dev/null; then
    docker compose stop
    stop "The model's container reaches $to, and it has to reach nothing. Both containers are stopped."
  fi
done

echo "The server is up, as $NAME on port $PORT, for $ALLOW."
[ -e "$PLACE/land/ready" ] || echo "Before the first run: $HERE/get_data.sh brings the land data."
[ -s "$PLACE/secrets/keys" ] || echo "For each Curio: $HERE/wrf key curio.your-uni.edu prints the section for its servers' file."
echo "The runs: $HERE/wrf"
