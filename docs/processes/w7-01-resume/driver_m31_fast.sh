#!/bin/bash
# Быстрый проход: оставшиеся наборы первого прохода на итоговой конфигурации — тремя параллельными
# экземплярами без пересборки скиллов общего каталога, затем добор чистых прогонов до двух.
cd /data/projects/ai-native-harness || exit 1
export HARNESS_RUN_PARENT_ID=ses_d4c21a842ffeGwtNu5cgl9HX8r HARNESS_RUN_ROOT=/tmp/opencode/w7/root
LOG=/tmp/opencode/runs/w7-driver.log
MODEL=minimax/MiniMax-M3.1-Flash
BASE=/tmp/opencode/runs/w7-triggers-m31-all
FINAL=/tmp/opencode/runs/w7-triggers-m31-final
. /tmp/opencode/w7/fast-groups.env
say() { echo "[$(date -u +%H:%M:%SZ)] $*" >> "$LOG"; }
quota_hit() { python3 -B /tmp/opencode/w7/quota_check.py "$1" "$2"; }

run_until_ok() {  # имя_шага каталог_проверки команда...
  local name="$1"; local dir="$2"; shift 2
  for attempt in $(seq 1 40); do
    touch "/tmp/opencode/w7/stamp-$name"
    "$@"
    local rc=$?
    if quota_hit "/tmp/opencode/w7/stamp-$name" "$dir"; then
      say "$name: ограничение провайдера (попытка $attempt), ждём 10 минут"
      sleep 600
      continue
    fi
    say "$name: завершён rc=$rc"
    return 0
  done
  say "$name: ограничение провайдера не снялось за 40 попыток"
  return 1
}

pass() {  # список_наборов
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out "$FINAL" --root "$HARNESS_RUN_ROOT" --context all --profile skill-only \
    --jobs 16 --runs 2 --timeout 180 --attempts 2 --stop-after-skills 1 --no-prepare --only "$1" --exact >> "$FINAL.log" 2>&1
}
pass_parallel() {
  pass "$G1" & local p1=$!
  pass "$G2" & local p2=$!
  pass "$G3" & local p3=$!
  wait $p1 $p2 $p3
}
topup() {
  HARNESS_TOPUP_BASE="$BASE" HARNESS_TOPUP_R4="$FINAL" python3 -B /tmp/opencode/w7/topup_runs.py >> /tmp/opencode/runs/w7-topup.log 2>&1
}

say "M31_RESUME_START: быстрый проход оставшихся наборов (3 экземпляра по 16 потоков, без пересборки скиллов)"
run_until_ok "fast-pass" "$FINAL" pass_parallel
say "M31_PASS1_DONE"
say "добор чистых прогонов: старт"
run_until_ok "fast-topup" "$FINAL" topup
say "M31_RESUME_DONE"
