#!/bin/bash
# Возобновление после восстановления доступа к модели minimax/MiniMax-M3.1-Flash.
# Порядок: сценарии (C01 ×3, пять сценариев PM, S01 ×3) → приоритетные наборы триггеров на итоговой
# конфигурации (после четвёртого раунда границ) → добор чистых прогонов → сравнение явного применения →
# остальные наборы → добор. Всё в общем каталоге сессии-владельца, только дочерние сессии.
cd /data/projects/ai-native-harness || exit 1
export HARNESS_RUN_PARENT_ID=ses_d4c21a842ffeGwtNu5cgl9HX8r HARNESS_RUN_ROOT=/tmp/opencode/w7/root
LOG=/tmp/opencode/runs/w7-driver.log
MODEL=minimax/MiniMax-M3.1-Flash
BASE=/tmp/opencode/runs/w7-triggers-m31-all
FINAL=/tmp/opencode/runs/w7-triggers-m31-final
PASS1="infra-stand-macos,infra-stand-windows,methodologist-harness-guard,methodologist-process-tests,methodologist-skill-creator,office-knowledge,office-plans,office-process,office-project,office-secrets,pm-process,pm-report,design-enterprise,design-research,developer-ci,developer-deploy,developer-git"
PASS2="design-component-specs,design-solution-arch,design-ui,developer-implement,developer-release,developer-reverse-engineering,developer-test,infra-build-android,infra-build-ios,infra-cloudcore,infra-domains,infra-llm-proxy,infra-serverspace,infra-stand,infra-stand-linux"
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

c01() {
  # --resume: прогоны 1 и 2 уже имеют трассы (прогон 2 собран после исправления чтения сообщений)
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only C01-full-chain --exact --runs 3 --jobs 1 --resume --out /tmp/opencode/runs/w7-02-c01-m31 > /tmp/opencode/runs/w7-02-c01-m31.log 2>&1
}
pm() {
  rm -rf /tmp/opencode/runs/w7-02-pm-m31
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only P01-03-no-questions,P01-06-continue-project,P07-03-limit-exhausted,P07-04-hypothesis-rename,P08-01-no-evidence --exact --jobs 1 --out /tmp/opencode/runs/w7-02-pm-m31 > /tmp/opencode/runs/w7-02-pm-m31.log 2>&1
}
s01() {
  rm -rf /tmp/opencode/runs/w7-02-s01-m31
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only S01-tools-blocked --exact --runs 3 --jobs 1 --out /tmp/opencode/runs/w7-02-s01-m31 > /tmp/opencode/runs/w7-02-s01-m31.log 2>&1
}
triggers() {  # список_наборов
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out "$FINAL" --root "$HARNESS_RUN_ROOT" --context all --profile skill-only \
    --jobs 16 --runs 2 --timeout 180 --attempts 2 --stop-after-skills 1 --only "$1" --exact >> "$FINAL.log" 2>&1
}
pass1() { triggers "$PASS1"; }
pass2() { triggers "$PASS2"; }
topup() {
  HARNESS_TOPUP_BASE="$BASE" HARNESS_TOPUP_R4="$FINAL" python3 -B /tmp/opencode/w7/topup_runs.py >> /tmp/opencode/runs/w7-topup.log 2>&1
}
explicit() {
  python3 -B tests/trigger_explicit.py --model "$MODEL" --out docs/processes/triggers/w7-01-explicit-vs-autonomous.json --jobs 8 --timeout 180 > /tmp/opencode/runs/w7-explicit.log 2>&1
}

say "M31_RESUME_START: сценарии C01 ×3 (jobs 1)"
run_until_ok "resume-c01" /tmp/opencode/runs/w7-02-c01-m31 c01
say "M31_C01_DONE"
say "сценарии PM: старт (jobs 1)"
run_until_ok "resume-pm" /tmp/opencode/runs/w7-02-pm-m31 pm
say "M31_PM_DONE"
say "S01 ×3: старт (jobs 1)"
run_until_ok "resume-s01" /tmp/opencode/runs/w7-02-s01-m31 s01
say "M31_S01_DONE"
say "триггеры, приоритетные наборы (17): старт (jobs 16)"
run_until_ok "resume-pass1" "$FINAL" pass1
say "M31_PASS1_DONE"
say "добор чистых прогонов: старт"
run_until_ok "resume-topup1" "$FINAL" topup
say "M31_TOPUP1_DONE"
say "явное применение: старт (32 скилла, jobs 8)"
run_until_ok "resume-explicit" docs/processes/triggers explicit
say "M31_EXPLICIT_DONE"
say "триггеры, остальные наборы (15): старт (jobs 16)"
run_until_ok "resume-pass2" "$FINAL" pass2
say "M31_PASS2_DONE"
say "добор чистых прогонов: старт"
run_until_ok "resume-topup2" "$FINAL" topup
say "M31_RESUME_DONE"
