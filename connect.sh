#!/usr/bin/env bash
# Open the control panel through an SSH tunnel, so it runs on http://localhost
# (browsers only allow the Gamepad API on secure pages, and localhost counts as one).
# Usage: ./connect.sh [ssh-host]   (default: rpi2). Ctrl-C closes the tunnel.
set -euo pipefail

HOST="${1:-rpi2}"

for port in 8000 8080; do
    if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
        echo "Port $port is already in use on this computer. Close the other tunnel or app first." >&2
        exit 1
    fi
done

ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=5 \
    -L 8000:localhost:8000 -L 8080:localhost:8080 "$HOST" &
TUNNEL=$!
trap 'kill $TUNNEL 2>/dev/null' EXIT INT TERM

for _ in $(seq 1 20); do
    curl -s -o /dev/null -m 1 http://localhost:8000/ && break
    sleep 0.5
done

open http://localhost:8000
echo "Tunnel open. Press any button on the controller in the browser tab. Ctrl-C to close."
wait $TUNNEL
