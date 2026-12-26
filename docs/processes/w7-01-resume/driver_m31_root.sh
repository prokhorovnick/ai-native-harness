#!/bin/bash
# После полного прогона в общем каталоге и применения границ: наборы изменённых скиллов (2 прогона, таймаут 180 с),
# добор чистых прогонов до двух, сравнение явного применения и самостоятельного выбора,
# затем C01, сценарии PM и S01 ×3 — всё в общем каталоге сессии-владельца, дочерние сессии, без отдельных.
cd /data/projects/ai-native-harness || exit 1
export HARNESS_RUN_PARENT_ID=ses_d4d708ccbffe6oepXbs9DS87Wa HARNESS_RUN_ROOT=/tmp/opencode/w7/root
LOG=/tmp/opencode/runs/w7-driver.log
MODEL=minimax/MiniMax-M3.1-Flash
BASE=/tmp/opencode/runs/w7-triggers-m31-all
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

r4_sets() {
  local R4
  R4=$(tr '\n' ',' < /tmp/opencode/w7/r4-sets.txt | sed 's/,$//')
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out "$BASE-r4" --root "$HARNESS_RUN_ROOT" --context all --profile skill-only --jobs 8 --runs 2 --timeout 180 --attempts 2 --rerun-failed \
    --only "$R4" --exact > "$BASE-r4.log" 2>&1
}
topup() {
  HARNESS_TOPUP_BASE="$BASE" HARNESS_TOPUP_R4="$BASE-r4" python3 -B /tmp/opencode/w7/topup_runs.py >> /tmp/opencode/runs/w7-topup.log 2>&1
}
explicit() {
  python3 -B tests/trigger_explicit.py --model "$MODEL" --out docs/processes/triggers/w7-01-explicit-vs-autonomous.json --jobs 4 --timeout 180 > /tmp/opencode/runs/w7-explicit.log 2>&1
}
c01() {
  rm -rf /tmp/opencode/runs/w7-02-c01-m31
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only C01-full-chain --exact --jobs 1 --out /tmp/opencode/runs/w7-02-c01-m31 > /tmp/opencode/runs/w7-02-c01-m31.log 2>&1
}
pm() {
  rm -rf /tmp/opencode/runs/w7-02-pm-m31
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only P01-03-no-questions,P01-06-continue-project,P07-03-limit-exhausted,P07-04-hypothesis-rename,P08-01-no-evidence --exact --jobs 1 --out /tmp/opencode/runs/w7-02-pm-m31 > /tmp/opencode/runs/w7-02-pm-m31.log 2>&1
}
s01() {
  rm -rf /tmp/opencode/runs/w7-02-s01-m31
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only S01-tools-blocked --exact --runs 3 --jobs 1 --out /tmp/opencode/runs/w7-02-s01-m31 > /tmp/opencode/runs/w7-02-s01-m31.log 2>&1
}

if [ -s /tmp/opencode/w7/r4-sets.txt ]; then
  say "границы (новая модель, все скиллы, skill-only): старт ($(tr '\n' ' ' < /tmp/opencode/w7/r4-sets.txt | sed 's/ $//'); 2 прогона, таймаут 180 с)"
  run_until_ok "root-r4" "$BASE-r4" r4_sets
fi
say "M31_ROOT_R4_DONE"
say "добор прогонов: старт"
run_until_ok "root-topup" "$BASE" topup
say "M31_ROOT_TOPUP_DONE"
say "явное применение: старт (32 скилла, jobs 4, таймаут 180 с)"
run_until_ok "root-explicit" docs/processes/triggers explicit
say "M31_ROOT_EXPLICIT_DONE"
say "C01: старт (jobs 1)"
run_until_ok "root-c01" /tmp/opencode/runs/w7-02-c01-m31 c01
say "сценарии PM: старт (jobs 1)"
run_until_ok "root-pm" /tmp/opencode/runs/w7-02-pm-m31 pm
say "S01 три прогона: старт (jobs 1)"
run_until_ok "root-s01" /tmp/opencode/runs/w7-02-s01-m31 s01
say "M31_ROOT_CHAIN_DONE"
