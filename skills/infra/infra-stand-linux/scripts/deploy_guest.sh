#!/bin/bash
# Uploads guest/ to <product>-vm-linux and runs install.sh over SSH.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
KEY="${MANAGE_LINUX_KEY:-$HOME/.config/manage-linux/id_ed25519}"
KNOWN="${MANAGE_LINUX_KNOWN_HOSTS:-$HOME/.config/manage-linux/known_hosts}"
HOST="${MANAGE_LINUX_HOST:-}"
[ -n "$HOST" ] || { echo "deploy_guest.sh: задай MANAGE_LINUX_HOST — адрес стенда" >&2; exit 2; }
SSH_OPTS=(-i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KNOWN" -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3)
tar -C "$DIR" -czf - guest | ssh "${SSH_OPTS[@]}" "tester@$HOST" 'rm -rf /tmp/manage-linux-guest && mkdir -p /tmp/manage-linux-guest && tar -xzf - -C /tmp/manage-linux-guest && sudo bash /tmp/manage-linux-guest/guest/install.sh'
