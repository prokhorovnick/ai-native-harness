#!/bin/bash
# Idle watchdog for the macOS test VM. Runs as root from a LaunchDaemon every 60 s.
# Paths and the power-off command are overridable through environment variables, and the
# probes (ioreg, netstat, sysctl, stat, plutil, wall) through exported shell functions,
# only for fixture tests.
set -u
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH

CONFIG="${MANAGE_MACOS_IDLE_CONFIG:-/Library/Application Support/manage-macos/idle-shutdown.json}"
STATE_DIR="${MANAGE_MACOS_STATE_DIR:-/var/tmp/manage-macos}"
POWER_OFF="${MANAGE_MACOS_POWER_OFF:-/sbin/shutdown -h now}"
ACTIVE_DIR="$STATE_DIR/active"
KEEPALIVE="$STATE_DIR/keepalive"
LAST_ACTIVITY="$STATE_DIR/last-activity"
PENDING="$STATE_DIR/shutdown-pending"

log() { echo "[$(date '+%Y-%m-%dT%H:%M:%S%z')] $*"; }

if [ ! -f "$CONFIG" ]; then
    log "config $CONFIG not found: watchdog idle"
    exit 0
fi

mkdir -p "$STATE_DIR" "$ACTIVE_DIR" 2>/dev/null
chmod 1777 "$STATE_DIR" "$ACTIVE_DIR" 2>/dev/null || true
# The keepalive file is touched by the bridge (tester) and by runner hooks (ci): it must be writable for them.
if [ ! -f "$KEEPALIVE" ]; then
    : > "$KEEPALIVE" 2>/dev/null && chmod 666 "$KEEPALIVE" 2>/dev/null
fi

get() { plutil -extract "$1" raw -o - "$CONFIG" 2>/dev/null; }
number() {
    local value
    value="$(get "$1")"
    case "$value" in ''|*[!0-9]*) value="$2" ;; esac
    echo "$value"
}
IDLE_MINUTES="$(number idle_minutes 30)"
CPU_THRESHOLD="$(number cpu_threshold_percent 70)"
GRACE_SECONDS="$(number grace_seconds 60)"
KEEPALIVE_FRESH="$(number keepalive_fresh_seconds 180)"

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

# 1. HID idle time below 60 seconds: keyboard, mouse or Screen Sharing input.
hid=$(ioreg -c IOHIDSystem 2>/dev/null | awk '/HIDIdleTime/ {print int($NF/1000000000); exit}')
case "$hid" in
    ''|*[!0-9]*) : ;; # no HID device: the signal is ignored
    *)
        if [ "$hid" -lt 60 ]; then
            active=1
            live=1
            why="$why hid-idle(${hid}s)"
        fi
        ;;
esac

# 2. Established TCP connection to SSH (22) or Screen Sharing (5900).
if netstat -an -p tcp 2>/dev/null | grep -Eq '\.(22|5900) +.*ESTABLISHED'; then
    active=1
    live=1
    why="$why ssh-vnc-tcp"
fi

# 3. Active files of manage-macos-run: the PID in the file is alive. Stale files are removed.
if [ -d "$ACTIVE_DIR" ]; then
    for f in "$ACTIVE_DIR"/*; do
        [ -f "$f" ] || continue
        pid=$(cat "$f" 2>/dev/null || true)
        case "$pid" in ''|*[!0-9]*) pid="" ;; esac
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            active=1
            live=1
            why="$why run-lock($(basename "$f"))"
        else
            rm -f -- "$f"
        fi
    done
fi

# 4. Свежий файл keepalive: изменён не раньше keepalive_fresh_seconds назад (цикл «сердцебиения»
# обновляет его раз в минуту). Время активности — время изменения файла, а не текущий момент:
# иначе простой считался бы от конца окна свежести и выключение задерживалось до двух порогов.
# Само по себе касание не считается текущей активностью (порог простоя проверяется сразу),
# но отменяет уже назначенное выключение: задание ещё выполняется.
if [ -f "$KEEPALIVE" ]; then
    ka=$(stat -f %m "$KEEPALIVE" 2>/dev/null || echo 0)
    case "$ka" in ''|*[!0-9]*) ka=0 ;; esac
    if [ "$ka" -gt 0 ] && [ $((now - ka)) -lt "$KEEPALIVE_FRESH" ]; then
        why="$why keepalive"
        [ "$ka" -gt "$last" ] && last=$ka
        if [ -f "$PENDING" ]; then
            active=1
        fi
    fi
fi

# 5. Рабочая нагрузка: суммарная загрузка процессов пользователей ci (раннер) и tester (сессия агента)
#    >= cpu_threshold_percent от числа ядер. Системные демоны (tccd, apfsd, sandboxd, diagnosticd)
#    в расчёт не входят: после сборок они держат среднюю загрузку системы выше порога часами,
#    хотя работа не идёт, и стенд не выключился бы никогда. Порог не меняется — меняется величина:
#    считается нагрузка рабочих процессов, а не всей системы.
WORK_USERS="${MANAGE_MACOS_WORK_USERS:-ci tester}"
cores=$(sysctl -n hw.ncpu 2>/dev/null)
case "$cores" in ''|*[!0-9]*) cores=4 ;; esac
work_cpu=$(ps -A -o user=,pcpu= 2>/dev/null | awk -v users="$WORK_USERS" 'BEGIN { n = split(users, list, " "); for (i = 1; i <= n; i++) want[list[i]] = 1 }
    want[$1] { total += $2 } END { printf "%.2f", total + 0 }')
case "$work_cpu" in ''|*[!0-9.]*) work_cpu="" ;; esac
# work_cpu — в процентах одного ядра (pcpu), порог — cores * cpu_threshold_percent.
if [ -n "$work_cpu" ] && awk -v l="$work_cpu" -v c="$cores" -v t="$CPU_THRESHOLD" 'BEGIN { exit !(l >= c * t) }'; then
    active=1
    live=1
    why="$why work-cpu($work_cpu>=$(awk -v c="$cores" -v t="$CPU_THRESHOLD" 'BEGIN{printf "%.2f", c*t}'))"
fi

if [ "$active" = 1 ]; then
    # Живая активность (SSH, ввод, запуск, нагрузка) фиксируется текущим временем,
    # свежий keepalive — временем его последнего изменения.
    [ "$live" = 1 ] && last=$now
    echo "$last" > "$LAST_ACTIVITY"
    if [ -f "$PENDING" ]; then
        rm -f "$PENDING"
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
wall "manage-macos: no activity for ${IDLE_MINUTES} minutes, shutting down in ${GRACE_SECONDS} seconds unless activity appears" 2>/dev/null || true
date +%s > "$PENDING"
exit 0
