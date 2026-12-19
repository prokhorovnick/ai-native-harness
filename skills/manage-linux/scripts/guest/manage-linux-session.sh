#!/bin/bash
# Manage-linux graphical session: Xvfb :99 + openbox + session D-Bus.
set -u
export DISPLAY=:99
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
mkdir -p "$XDG_RUNTIME_DIR" /home/tester/work /home/tester/.manage-linux
chmod 700 "$XDG_RUNTIME_DIR" 2>/dev/null || true
touch /home/tester/.Xauthority
export XAUTHORITY=/home/tester/.Xauthority

log() { echo "$(date -u +%FT%TZ) $*" >> /home/tester/.manage-linux/session.log; }

# Session D-Bus: use systemd --user bus if dbus.socket created it, else start dbus-daemon.
if [ ! -S "$XDG_RUNTIME_DIR/bus" ]; then
    dbus-daemon --session --address="unix:path=$XDG_RUNTIME_DIR/bus" --fork --print-pid > "$XDG_RUNTIME_DIR/dbus.pid" 2>/dev/null || true
fi

log "starting Xvfb"
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp -ac >> /home/tester/.manage-linux/xvfb.log 2>&1 &
XVFB_PID=$!

X_READY=0
for i in $(seq 1 100); do
    if timeout 1 xdpyinfo -display :99 >/dev/null 2>&1; then X_READY=1; break; fi
    sleep 0.2
done
log "X ready=$X_READY after ${i} probes"

log "starting openbox"
openbox --sm-disable >> /home/tester/.manage-linux/openbox.log 2>&1 &
OB_PID=$!

cleanup() {
    kill "$OB_PID" 2>/dev/null || true
    kill "$XVFB_PID" 2>/dev/null || true
}
trap cleanup EXIT TERM INT

wait -n "$XVFB_PID" "$OB_PID"
