#!/bin/bash
# Прогон 32 наборов на модели minimax/MiniMax-M3.1-Flash со всеми скиллами в общем каталоге сессии-владельца:
# измеряется выбор скилла среди всех, профиль прав — только загрузка скиллов. 2 прогона на запрос, таймаут 180 с.
cd /data/projects/ai-native-harness || exit 1
export HARNESS_RUN_PARENT_ID=ses_d4d708ccbffe6oepXbs9DS87Wa HARNESS_RUN_ROOT=/tmp/opencode/w7/root
LOG=/tmp/opencode/runs/w7-driver.log
MODEL=minimax/MiniMax-M3.1-Flash
OUT=/tmp/opencode/runs/w7-triggers-m31-all
say() { echo "[$(date -u +%H:%M:%SZ)] $*" >> "$LOG"; }
quota_hit() { python3 -B /tmp/opencode/w7/quota_check.py "$1" "$2"; }

sets_pass() {
  local flags=""
  [ "$ATTEMPT" = "1" ] || flags="--rerun-failed"
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out "$OUT" --root "$HARNESS_RUN_ROOT" --context all --profile skill-only \
    --jobs 16 --runs 2 --timeout 180 --attempts 2 --stop-after-skills 1 $flags >> "$OUT.log" 2>&1
}

say "модель $MODEL: прогон наборов со всеми скиллами, профиль skill-only (32 набора, 2 прогона, таймаут 180 с, jobs 8)"
for attempt in $(seq 1 40); do
  touch /tmp/opencode/w7/stamp-m31all
  ATTEMPT=$attempt sets_pass
  rc=$?
  if quota_hit /tmp/opencode/w7/stamp-m31all "$OUT"; then
    say "m31all: ограничение провайдера (попытка $attempt), ждём 10 минут"
    sleep 600
    continue
  fi
  say "m31all: завершён rc=$rc"
  break
done
say "M31_ALL_DONE"
