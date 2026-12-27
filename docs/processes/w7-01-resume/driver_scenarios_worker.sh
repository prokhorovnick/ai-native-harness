#!/bin/bash
# Прогон сценариев поведения на итоговом дереве: один работник — свой общий каталог и своя сессия-владелец.
# Использование: driver_scenarios_worker.sh <каталог владельца> <id владельца> <каталог результатов> <список id> [прогонов] [метка]
set -u
cd /data/projects/ai-native-harness || exit 1
ROOT_DIR="$1"; OWNER="$2"; OUT="$3"; LIST="$4"; RUNS="${5:-1}"; MARK="${6:-$(basename "$OUT")}"
export HARNESS_RUN_PARENT_ID="$OWNER" HARNESS_RUN_ROOT="$ROOT_DIR"
MODEL="${HARNESS_MODEL:-minimax/MiniMax-M3.1-Flash}"
LOG=/tmp/opencode/runs/w7-driver.log
mkdir -p "$(dirname "$LOG")"
say() { echo "[$(date -u +%H:%M:%SZ)] $*" >> "$LOG"; }
quota_hit() { python3 -B docs/processes/w7-01-resume/quota_check.py "$1" "$2"; }
step() {
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only "$LIST" --exact --jobs 1 --runs "$RUNS" --resume --out "$OUT" > "$OUT.log" 2>&1
}
for attempt in $(seq 1 40); do
  touch "/tmp/opencode/w7/stamp-$MARK"
  step
  rc=$?
  if quota_hit "/tmp/opencode/w7/stamp-$MARK" "$OUT"; then
    say "$MARK: ограничение провайдера (попытка $attempt), ждём 10 минут"
    sleep 600
    continue
  fi
  say "${MARK}_DONE: завершён rc=$rc"
  exit 0
done
say "$MARK: ограничение провайдера не снялось за 40 попыток"
exit 1
