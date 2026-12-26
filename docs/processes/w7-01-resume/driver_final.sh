#!/bin/bash
# После четвёртого раунда границ: перепрогон его наборов (2 прогона, таймаут 180 с) → доведение чистых прогонов
# до двух → сравнение явного применения скилла и самостоятельного выбора. Завершение — маркер explicit-done.
cd /data/projects/ai-native-harness || exit 1
LOG=/tmp/opencode/runs/w7-driver.log
say() { echo "[$(date -u +%H:%M:%SZ)] $*" >> "$LOG"; }

until [ -f /tmp/opencode/w7/round4-applied ]; do sleep 15; done
if [ -s /tmp/opencode/w7/r4-sets.txt ]; then
  R4=$(tr '\n' ',' < /tmp/opencode/w7/r4-sets.txt | sed 's/,$//')
  say "четвёртый раунд: старт ($R4; 2 прогона, таймаут 180 с, jobs 10)"
  for attempt in $(seq 1 40); do
    touch /tmp/opencode/w7/stamp-r4
    python3 -B tests/run_trigger_evals.py --model zai/glm-5.3-flash --out /tmp/opencode/runs/w7-triggers-final-r4 --jobs 10 --runs 2 --timeout 180 --attempts 2 --rerun-failed \
      --only "$R4" --exact > /tmp/opencode/runs/w7-triggers-final-r4.log 2>&1
    rc=$?
    if python3 -B /tmp/opencode/w7/quota_check.py /tmp/opencode/w7/stamp-r4 /tmp/opencode/runs/w7-triggers-final-r4; then
      say "четвёртый раунд: квота провайдера исчерпана (попытка $attempt), ждём 10 минут"
      sleep 600
      continue
    fi
    say "четвёртый раунд: завершён rc=$rc"
    break
  done
fi
say "ROUND4_DONE"
say "доведение прогонов: старт"
for attempt in $(seq 1 40); do
  touch /tmp/opencode/w7/stamp-topup
  python3 -B /tmp/opencode/w7/topup_runs.py >> /tmp/opencode/runs/w7-topup.log 2>&1
  rc=$?
  if python3 -B /tmp/opencode/w7/quota_check.py /tmp/opencode/w7/stamp-topup /tmp/opencode/runs/w7-triggers-final-changed \
     || python3 -B /tmp/opencode/w7/quota_check.py /tmp/opencode/w7/stamp-topup /tmp/opencode/runs/w7-triggers-final-r4; then
    say "доведение прогонов: квота провайдера исчерпана (попытка $attempt), ждём 10 минут"
    sleep 600
    continue
  fi
  say "доведение прогонов: завершено rc=$rc"
  break
done
say "TOPUP_DONE"
say "явное применение: старт (32 скилла, jobs 4, таймаут 180 с)"
for attempt in $(seq 1 40); do
  touch /tmp/opencode/w7/stamp-explicit
  python3 -B tests/trigger_explicit.py --model zai/glm-5.3-flash --out docs/processes/triggers/w7-01-explicit-vs-autonomous.json --jobs 4 --timeout 180 > /tmp/opencode/runs/w7-explicit.log 2>&1
  rc=$?
  if python3 -B /tmp/opencode/w7/quota_check.py /tmp/opencode/w7/stamp-explicit docs/processes/triggers; then
    say "явное применение: квота провайдера исчерпана (попытка $attempt), ждём 10 минут"
    sleep 600
    continue
  fi
  say "явное применение: завершено rc=$rc"
  break
done
touch /tmp/opencode/w7/explicit-done
say "EXPLICIT_DONE"
