#!/bin/bash
# После третьего раунда границ: изменённые наборы (2 прогона, таймаут 180 с), неизменённые наборы (1 прогон),
# затем ожидание четвёртого раунда границ и сравнения явного применения (W7.01), после них — C01, сценарии PM и S01
# на итоговом дереве. Базовые сценарии W7.05 в эту цепочку не входят: сравнение с W0 закрыто раньше.
# Шаг, упёршийся в квоту провайдера, ждёт и повторяется. Параллельность наборов — 10 потоков.
cd /data/projects/ai-native-harness || exit 1
LOG=/tmp/opencode/runs/w7-driver.log
MODEL=zai/glm-5.3-flash
JOBS=10
say() { echo "[$(date -u +%H:%M:%SZ)] $*" >> "$LOG"; }

CHANGED=design-enterprise,design-research,design-solution-arch,design-ui,developer-ci,developer-deploy,developer-implement,developer-git,developer-release,developer-reverse-engineering,infra-serverspace,infra-llm-proxy,infra-stand-macos,infra-stand-windows,methodologist-harness-guard,methodologist-skill-creator,methodologist-process-tests,office-knowledge,office-plans,office-process,office-project,office-secrets,pm-process,pm-report
UNCHANGED=design-component-specs,developer-test,infra-build-android,infra-build-ios,infra-cloudcore,infra-domains,infra-stand,infra-stand-linux

quota_hit() {
  python3 -B /tmp/opencode/w7/quota_check.py "$1" "$2"
}

# Первая попытка шага наборов не трогает готовые файлы; повтор после квоты добавляет прогоны проваленным и не измеренным.
run_step() {
  local name="$1"; local dir="$2"; shift 2
  local stamp="/tmp/opencode/w7/stamp-$name"
  for attempt in $(seq 1 40); do
    touch "$stamp"
    ATTEMPT=$attempt "$@"
    local rc=$?
    if quota_hit "$stamp" "$dir"; then
      say "$name: квота провайдера исчерпана (попытка $attempt), ждём 10 минут"
      sleep 600
      continue
    fi
    say "$name: завершён rc=$rc"
    return $rc
  done
  say "$name: квота не восстановилась за 40 попыток"
  return 1
}

changed_sets() {
  local flags=""
  [ "$ATTEMPT" = "1" ] || flags="--rerun-failed"
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out /tmp/opencode/runs/w7-triggers-final-changed --jobs "$JOBS" --runs 2 --timeout 180 --attempts 2 $flags \
    --only "$CHANGED" --exact >> /tmp/opencode/runs/w7-triggers-final-changed.log 2>&1
}
unchanged_sets() {
  local flags=""
  [ "$ATTEMPT" = "1" ] || flags="--rerun-failed"
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out /tmp/opencode/runs/w7-triggers-final-unchanged --jobs "$JOBS" --runs 1 --timeout 180 --attempts 2 $flags \
    --only "$UNCHANGED" --exact >> /tmp/opencode/runs/w7-triggers-final-unchanged.log 2>&1
}
c01_rerun() {
  rm -rf /tmp/opencode/runs/w7-02-c01-rerun2
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only C01-full-chain --exact --jobs 1 --out /tmp/opencode/runs/w7-02-c01-rerun2 > /tmp/opencode/runs/w7-02-c01-rerun2.log 2>&1
}
pm_rerun() {
  rm -rf /tmp/opencode/runs/w7-02-pm-rerun2
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only P01-03-no-questions,P01-06-continue-project,P07-03-limit-exhausted,P07-04-hypothesis-rename,P08-01-no-evidence --exact --jobs 2 --out /tmp/opencode/runs/w7-02-pm-rerun2 > /tmp/opencode/runs/w7-02-pm-rerun2.log 2>&1
}
s01_runs() {
  rm -rf /tmp/opencode/runs/w7-02-s01
  python3 -B tests/run_scenarios.py --tree current --model "$MODEL" --only S01-tools-blocked --exact --runs 2 --jobs 1 --out /tmp/opencode/runs/w7-02-s01 > /tmp/opencode/runs/w7-02-s01.log 2>&1
}

say "драйвер-продолжение: перезапуск (порядок: наборы → четвёртый раунд → явное применение → сценарии)"
say "изменённые наборы: старт (24 набора, 2 прогона, таймаут 180 с, jobs $JOBS)"
run_step "changed" /tmp/opencode/runs/w7-triggers-final-changed changed_sets
say "неизменённые наборы: старт (8 наборов, 1 прогон, таймаут 180 с, jobs $JOBS)"
run_step "unchanged" /tmp/opencode/runs/w7-triggers-final-unchanged unchanged_sets
say "ожидание четвёртого раунда границ"
until [ -f /tmp/opencode/w7/round4-applied ]; do sleep 15; done
say "ожидание сравнения явного применения"
until [ -f /tmp/opencode/w7/explicit-done ]; do sleep 15; done
say "сценарии на итоговом дереве"
say "C01 повтор: старт (jobs 1)"
run_step "c01" /tmp/opencode/runs/w7-02-c01-rerun2 c01_rerun
say "сценарии PM: старт (jobs 2)"
run_step "pm" /tmp/opencode/runs/w7-02-pm-rerun2 pm_rerun
say "S01 два прогона: старт (jobs 1)"
run_step "s01" /tmp/opencode/runs/w7-02-s01 s01_runs
say "TAKEOVER_DONE"
