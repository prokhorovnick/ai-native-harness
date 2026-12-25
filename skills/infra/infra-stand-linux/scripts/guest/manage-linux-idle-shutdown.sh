#!/bin/bash
# Idle watchdog for the Linux desktop test VM. Runs as root from a systemd timer.
set -u

# Пути и команда выключения переопределяются переменными окружения только для проверок на фикстурах.
CONFIG="${MANAGE_LINUX_IDLE_CONFIG:-/etc/manage-linux/idle-shutdown.json}"
STATE_DIR="${MANAGE_LINUX_STATE_DIR:-/run/manage-linux}"
POWER_OFF="${MANAGE_LINUX_POWER_OFF:-systemctl poweroff}"
ACTIVE_DIR="$STATE_DIR/active"
KEEPALIVE="$STATE_DIR/keepalive"
LAST_ACTIVITY="$STATE_DIR/last-activity"
PENDING="$STATE_DIR/shutdown-pending"

log() { echo "[manage-linux-idle] $*"; }

mkdir -p "$STATE_DIR" "$ACTIVE_DIR"
chmod 1777 "$ACTIVE_DIR" 2>/dev/null || true

# Parse settings with python3 (installed by cloud-init on this image).
eval "$(python3 - "$CONFIG" <<'PY'
import json, shlex, sys
with open(sys.argv[1]) as f:
    c = json.load(f)
print("IDLE_MINUTES=%d" % int(c.get("idle_minutes", 30)))
print("CPU_THRESHOLD=%s" % shlex.quote(str(c.get("cpu_threshold_percent", 15))))
print("GRACE_SECONDS=%d" % int(c.get("grace_seconds", 60)))
print("KEEPALIVE_FRESH=%d" % int(c.get("keepalive_fresh_seconds", 180)))
print("CHECK_X_IDLE=%s" % ("1" if c.get("check_x_idle", True) else "0"))
PY
)" || { log "cannot read config $CONFIG"; exit 1; }

now=$(date +%s)
if [ -f "$LAST_ACTIVITY" ]; then
    last=$(cat "$LAST_ACTIVITY" 2>/dev/null || echo "$now")
    case "$last" in ''|*[!0-9]*) last=$now ;; esac
else
    last=$now
fi

active=0
live=0
why=""

# 1. Established TCP connection to SSH port 22 (any SSH session or bridge call).
ss_out=$(ss -tnH state established '( sport = :22 )' 2>/dev/null || true)
if [ -n "$ss_out" ]; then
    active=1
    live=1
    why="$why ssh-tcp"
fi

# 2. Active lock files: flock held by manage-linux-run. Stale unlocked files are removed.
if [ -d "$ACTIVE_DIR" ]; then
    shopt -s nullglob
    for f in "$ACTIVE_DIR"/*; do
        [ -f "$f" ] || continue
        if flock -n "$f" true 2>/dev/null; then
            rm -f -- "$f"
        else
            active=1
            live=1
            why="$why run-lock($(basename "$f"))"
        fi
    done
    shopt -u nullglob
fi

# 3. Свежий файл keepalive: изменён не раньше keepalive_fresh_seconds назад (цикл «сердцебиения»
# обновляет его раз в минуту). Время активности — время изменения файла, а не текущий момент:
# иначе простой считался бы от конца окна свежести и выключение задерживалось до двух порогов.
# Само по себе касание не считается текущей активностью (порог простоя проверяется сразу),
# но отменяет уже назначенное выключение: задание ещё выполняется.
if [ -f "$KEEPALIVE" ]; then
    ka=$(stat -c %Y "$KEEPALIVE" 2>/dev/null || echo 0)
    if [ "$ka" -gt 0 ] && [ $((now - ka)) -lt "$KEEPALIVE_FRESH" ]; then
        why="$why keepalive"
        [ "$ka" -gt "$last" ] && last=$ka
        if [ -f "$PENDING" ]; then
            active=1
        fi
    fi
fi

# 4. X session idle less than 60 seconds (xprintidle; synthetic XTEST input resets it).
if [ "$CHECK_X_IDLE" = 1 ] && command -v xprintidle >/dev/null 2>&1; then
    xidle=$(runuser -u tester -- /usr/local/bin/manage-linux-x xprintidle 2>/dev/null || true)
    case "$xidle" in
        ''|*[!0-9]*) : ;; # X session not ready or xprintidle unavailable: ignore this signal
        *)
            if [ "$xidle" -lt 60000 ]; then
                active=1
                live=1
                why="$why x-idle(${xidle}ms)"
            fi
            ;;
    esac
fi

# 5. CPU load average (1 minute) >= cpu_threshold_percent of the core count.
load1=$(cut -d' ' -f1 /proc/loadavg)
cores=$(nproc)
if awk -v l="$load1" -v c="$cores" -v t="$CPU_THRESHOLD" 'BEGIN { exit !(l >= c * t / 100.0) }'; then
    active=1
    live=1
    why="$why cpu-load($load1>=$(awk -v c="$cores" -v t="$CPU_THRESHOLD" 'BEGIN{printf "%.2f", c*t/100}'))"
fi

if [ "$active" = 1 ]; then
    # Живая активность (SSH, запуск, ввод, нагрузка) фиксируется текущим временем,
    # свежий keepalive — временем его последнего изменения.
    [ "$live" = 1 ] && last=$now
    echo "$last" > "$LAST_ACTIVITY"
    if [ -f "$PENDING" ]; then
        rm -f "$PENDING"
        shutdown -c 2>/dev/null || true
        log "activity detected ($why) - cancelling"
    else
        log "activity detected ($why)"
    fi
    exit 0
fi

echo "$last" > "$LAST_ACTIVITY"
idle=$((now - last))
log "idle ${idle}s / threshold $((IDLE_MINUTES * 60))s"

if [ -f "$PENDING" ]; then
    pending_ts=$(cat "$PENDING" 2>/dev/null || true)
    case "$pending_ts" in ''|*[!0-9]*) pending_ts=$now ;; esac
    elapsed=$((now - pending_ts))
    if [ "$elapsed" -ge "$GRACE_SECONDS" ]; then
        log "no activity in grace window: powering off"
        eval "$POWER_OFF"
        exit 0
    fi
    log "shutdown pending: ${elapsed}s of ${GRACE_SECONDS}s grace elapsed"
    exit 0
fi

if [ "$idle" -lt $((IDLE_MINUTES * 60)) ]; then
    exit 0
fi

log "idle threshold reached: shutdown in ${GRACE_SECONDS} s unless activity appears"
wall "manage-linux: no activity for ${IDLE_MINUTES} minutes, shutting down in ${GRACE_SECONDS} seconds unless activity appears" 2>/dev/null || true
date +%s > "$PENDING"
exit 0
