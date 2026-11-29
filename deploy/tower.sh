#!/bin/sh
# Deploy the freshly built image on the Docker host the CI runner talks to
# (tower), pointed at the Immich server container running there.
#
# Required env:  DEPLOY_IMAGE      image to run (built earlier in the same CI run)
#                IMMICH_API_KEY    from the Gitea Actions secret of the same name
# Optional env:  DEPLOY_NAME       container name        (immich-family-calendar)
#                DEPLOY_PORT       host port for the UI  (8095)
#                DEPLOY_APPDATA    host folder for /config and /output
#                                  (/mnt/user/appdata/immich-family-calendar)
#                IMMICH_URL        skip auto-detection and use this address
#                IMMICH_CONTAINER  name of the Immich server container to use
#                DEPLOY_ICON / DEPLOY_SOURCE   Unraid Docker-tab icon / project URL
set -eu

NAME="${DEPLOY_NAME:-immich-family-calendar}"
PORT="${DEPLOY_PORT:-8095}"
APPDATA="${DEPLOY_APPDATA:-/mnt/user/appdata/immich-family-calendar}"
: "${DEPLOY_IMAGE:?DEPLOY_IMAGE is not set}"
if [ -z "${IMMICH_API_KEY:-}" ]; then
  echo "IMMICH_API_KEY secret is not set in the Gitea repository (Settings > Actions > Secrets)." >&2
  exit 1
fi

NET_ARGS=""
if [ -z "${IMMICH_URL:-}" ]; then
  C="${IMMICH_CONTAINER:-}"
  if [ -z "$C" ]; then
    # The Immich server container (official image, or imagegenius' all-in-one).
    C=$(docker ps --format '{{.Names}} {{.Image}}' \
        | awk '$2 ~ /immich-server|imagegenius\/immich/ && $2 !~ /machine-learning/ {print $1; exit}')
  fi
  if [ -z "$C" ]; then
    echo "No running Immich server container found. Set IMMICH_URL or IMMICH_CONTAINER in the deploy job." >&2
    exit 1
  fi
  NET=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{"\n"}}{{end}}' "$C" | head -1)
  CPORT=$(docker inspect -f '{{range $p, $v := .Config.ExposedPorts}}{{$p}}{{"\n"}}{{end}}' "$C" \
          | grep '/tcp' | head -1 | cut -d/ -f1)
  CPORT="${CPORT:-2283}"
  case "$NET" in
    bridge|host|"")
      # Default bridge has no container-name DNS: go through the published port on the host.
      HPORT=$(docker inspect -f "{{with index .NetworkSettings.Ports \"$CPORT/tcp\"}}{{(index . 0).HostPort}}{{end}}" "$C" 2>/dev/null || true)
      IMMICH_URL="http://host.docker.internal:${HPORT:-$CPORT}"
      NET_ARGS="--add-host host.docker.internal:host-gateway"
      ;;
    *)
      IMMICH_URL="http://$C:$CPORT"
      NET_ARGS="--network $NET"
      ;;
  esac
  echo "Immich: container '$C' on network '${NET:-?}' -> $IMMICH_URL"
else
  echo "Immich: using IMMICH_URL=$IMMICH_URL"
fi

echo "Deploying $DEPLOY_IMAGE as '$NAME' on port $PORT (appdata $APPDATA)"
docker rm -f "$NAME" >/dev/null 2>&1 || true
HOLDER=$(docker ps --format '{{.Names}} {{.Ports}}' | grep -E "[:.]$PORT->" | awk '{print $1}' | head -1)
if [ -n "$HOLDER" ]; then
  echo "Port $PORT on tower is already used by the '$HOLDER' container. Set DEPLOY_PORT in .gitea/workflows/ci.yml to a free port." >&2
  exit 1
fi
# shellcheck disable=SC2086  # NET_ARGS is intentionally word-split
docker run -d --name "$NAME" --restart unless-stopped $NET_ARGS \
  -p "$PORT:8080" \
  -e PUID=99 -e PGID=100 -e TZ="${TZ:-Europe/London}" \
  -e IMMICH_URL="$IMMICH_URL" -e IMMICH_API_KEY \
  -v "$APPDATA:/config" -v "$APPDATA/output:/output" \
  --label "net.unraid.docker.webui=http://[IP]:[PORT:8080]/" \
  --label "net.unraid.docker.icon=${DEPLOY_ICON:-}" \
  --label "org.opencontainers.image.source=${DEPLOY_SOURCE:-}" \
  "$DEPLOY_IMAGE" >/dev/null

echo "Waiting for the container to become healthy..."
i=0
until [ "$(docker inspect -f '{{.State.Health.Status}}' "$NAME" 2>/dev/null)" = "healthy" ]; do
  i=$((i + 1))
  if [ "$i" -gt 45 ] || [ "$(docker inspect -f '{{.State.Running}}' "$NAME")" != "true" ]; then
    echo "Container did not become healthy:" >&2
    docker logs --tail 40 "$NAME" >&2
    exit 1
  fi
  sleep 2
done

echo "Checking the connection to Immich from inside the container..."
docker exec "$NAME" python -c '
import json, sys, urllib.request
req = urllib.request.Request("http://127.0.0.1:8080/api/settings/test", data=b"{}",
                             headers={"Content-Type": "application/json"}, method="POST")
try:
    r = json.load(urllib.request.urlopen(req, timeout=30))
    print("Connected to", r["server"], "as", r["user"], "-", r["named_people"], "named people")
except urllib.error.HTTPError as e:
    print("Immich connection failed:", json.load(e).get("error"), file=sys.stderr)
    sys.exit(1)
'
echo "Deployed: http://<tower>:$PORT/"
