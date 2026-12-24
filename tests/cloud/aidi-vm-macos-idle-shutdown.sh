#!/bin/bash
# Idle shutdown watchdog for aidi-vm-macos (started by LaunchDaemon, every 60 s).
PATH=/usr/bin:/bin:/usr/sbin:/sbin
CONF="/Library/Application Support/manage-macos/idle-shutdown.json"
[ -f "$CONF" ] || exit 0
get() { /usr/bin/plutil -extract "$1" raw -o - "$CONF" 2>/dev/null; }
idle_minutes="$(get idle_minutes)"; [ -n "$idle_minutes" ] || exit 0
threshold="$(get cpu_threshold_percent)"; [ -n "$threshold" ] || threshold=70
grace="$(get grace_seconds)"; [ -n "$grace" ] || grace=60
log="$(get log_file)"; [ -n "$log" ] || log="/var/log/manage-macos-idle-shutdown.log"
state="$(get state_file)"; [ -n "$state" ] || state="/var/tmp/manage-macos/shutdown-pending"
keepalive="$(get keepalive_file)"; [ -n "$keepalive" ] || keepalive="/var/tmp/manage-macos/keepalive"
mkdir -p /var/tmp/manage-macos/active 2>/dev/null
chmod 1777 /var/tmp/manage-macos /var/tmp/manage-macos/active 2>/dev/null
logf() { echo "[$(date '+%Y-%m-%dT%H:%M:%S%z')] $*" >> "$log" 2>/dev/null; }

now=$(date +%s)
idle_s=$(/usr/sbin/ioreg -c IOHIDSystem 2>/dev/null | /usr/bin/awk '/HIDIdleTime/ {print int($NF/1000000000); exit}')
[ -n "$idle_s" ] || idle_s=0
activity=$((now - idle_s))
if /usr/sbin/netstat -an 2>/dev/null | /usr/bin/grep -Eq '\.(22|5900) +.*ESTABLISHED'; then activity=$now; fi
if [ -n "$(ls -A /var/tmp/manage-macos/active 2>/dev/null)" ]; then activity=$now; fi
if [ -f "$keepalive" ]; then ka=$(/usr/bin/stat -f %m "$keepalive" 2>/dev/null); [ -n "$ka" ] && [ "$ka" -gt "$activity" ] && activity=$ka; fi
ncpu=$(/usr/sbin/sysctl -n hw.ncpu 2>/dev/null); [ -n "$ncpu" ] || ncpu=4
load=$(/usr/sbin/sysctl -n vm.loadavg 2>/dev/null | /usr/bin/awk '{print $2}')
limit=$(/usr/bin/awk -v c="$ncpu" -v p="$threshold" 'BEGIN{printf "%.2f", c*p/100}')
if [ -n "$load" ] && /usr/bin/awk -v l="$load" -v m="$limit" 'BEGIN{exit !(l>=m)}'; then activity=$now; fi
is_idle=$(/usr/bin/awk -v now="$now" -v a="$activity" -v m="$idle_minutes" 'BEGIN{print ((now-a)/60 >= m) ? 1 : 0}')

if [ "$is_idle" = "0" ]; then
  if [ -f "$state" ]; then
    rm -f "$state"
    logf "activity resumed; shutdown cancelled"
  fi
  exit 0
fi
if [ -f "$state" ]; then
  started=$(cat "$state" 2>/dev/null)
  [ -n "$started" ] || started=$now
  elapsed=$((now - started))
  if [ "$elapsed" -ge "$grace" ]; then
    logf "idle grace elapsed (${elapsed}s >= ${grace}s); Shutdown NOW!"
    rm -f "$state"
    /sbin/shutdown -h now
    exit 0
  fi
  exit 0
fi
logf "idle $(awk -v n="$now" -v a="$activity" 'BEGIN{printf "%.1f", (n-a)/60}') min >= $idle_minutes min; scheduling shutdown in ${grace}s"
echo "$now" > "$state"
exit 0
