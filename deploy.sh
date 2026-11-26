#!/usr/bin/env bash
# Copy the code to the Pi and restart the services.
# Usage: ./deploy.sh [ssh-host] [--setup]   (default host: rpi2)
set -euo pipefail

HOST="${1:-rpi2}"
cd "$(dirname "$0")"

rsync -a --exclude __pycache__ --exclude '.lgd-*' AlphaBot2/ "$HOST:AlphaBot2/"
rsync -a setup.sh systemd "$HOST:alphabot2-setup/"

if [ "${2:-}" = "--setup" ]; then
    ssh -t "$HOST" 'bash ~/alphabot2-setup/setup.sh'
else
    ssh "$HOST" 'sudo systemctl restart alphabot2-camera alphabot2-web && systemctl is-active alphabot2-camera alphabot2-web'
fi
