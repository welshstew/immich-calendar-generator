#!/bin/sh
# Unraid / linuxserver-style start-up: fix ownership of the volumes, then run
# the app as PUID:PGID (default 99:100 = nobody:users on Unraid), never as root.
set -e

PUID="${PUID:-99}"
PGID="${PGID:-100}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$CONFIG_DIR" "$OUTPUT_DIR"
    for d in "$CONFIG_DIR" "$OUTPUT_DIR"; do
        # Only walk the tree if something is owned by someone else (keeps restarts fast).
        if [ -n "$(find "$d" \( ! -user "$PUID" -o ! -group "$PGID" \) -print -quit)" ]; then
            chown -R "$PUID:$PGID" "$d"
        fi
    done
    echo "Starting as uid=$PUID gid=$PGID, TZ=$TZ, port $PORT"
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups --inh-caps=-all -- "$@"
fi

# Already started as a non-root user (e.g. docker run --user): just run.
exec "$@"
