#!/bin/bash
# Параллельный прогон триггерных наборов на итоговой конфигурации.
#
# Использование:
#   driver_triggers_parallel.sh <каталог сессии-владельца> <id сессии-владельца> <каталог результатов> [экземпляров]
#
# Скиллы общего каталога готовятся один раз; наборы делятся на группы по числу прогонов и идут
# параллельными экземплярами без пересборки скиллов (--no-prepare). После прохода — добор чистых
# прогонов до двух. Сессии — только дочерние сессии владельца.
set -u
cd /data/projects/ai-native-harness || exit 1
ROOT_DIR="$1"; OWNER="$2"; OUT="$3"; INSTANCES="${4:-4}"
export HARNESS_RUN_PARENT_ID="$OWNER" HARNESS_RUN_ROOT="$ROOT_DIR"
MODEL="${HARNESS_MODEL:-minimax/MiniMax-M3.1-Flash}"
LOG=/tmp/opencode/runs/w7-driver.log
mkdir -p "$(dirname "$LOG")" "$OUT"
say() { echo "[$(date -u +%H:%M:%SZ)] $*" >> "$LOG"; }
quota_hit() { python3 -B docs/processes/w7-01-resume/quota_check.py "$1" "$2"; }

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

# Подготовка общего каталога и группы наборов: только наборы без файла результата.
python3 -B - "$OUT" "$INSTANCES" <<'PY'
import json, sys
from pathlib import Path
ROOT = Path("/data/projects/ai-native-harness")
sys.path.insert(0, str(ROOT / "tests"))
import run_trigger_evals as evals  # noqa: E402

out, instances = Path(sys.argv[1]), int(sys.argv[2])
root = Path(__import__("os").environ["HARNESS_RUN_ROOT"])
evals.prepare_root(root, sorted(item.parent for item in (ROOT / "skills").rglob("SKILL.md")))
done = {path.stem for path in (out / "sets").glob("*.json")} if (out / "sets").is_dir() else set()
sets = sorted(path.parent.name for path in (ROOT / "tests" / "skills").glob("*/trigger-set.json") if path.parent.name not in done)
runs = {name: 2 * len(json.loads((ROOT / "tests" / "skills" / name / "trigger-set.json").read_text(encoding="utf-8"))) for name in sets}
groups = [[] for _ in range(max(1, min(instances, len(sets))))]
load = [0] * len(groups)
for name in sorted(sets, key=lambda item: -runs[item]):
    index = load.index(min(load))
    groups[index].append(name)
    load[index] += runs[name]
lines = [f"G{i + 1}=\"{','.join(sorted(group))}\"" for i, group in enumerate(groups)]
(out / "groups.env").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"наборов к прогону: {len(sets)}, прогоны по группам: {load}")
PY
[ -s "$OUT/groups.env" ] || { say "нет наборов к прогону"; exit 0; }
. "$OUT/groups.env"

pass_group() {  # список_наборов
  python3 -B tests/run_trigger_evals.py --model "$MODEL" --out "$OUT" --root "$HARNESS_RUN_ROOT" --context all --profile skill-only \
    --jobs 16 --runs 2 --timeout 180 --attempts 2 --stop-after-skills 1 --no-prepare --only "$1" --exact >> "$OUT.log" 2>&1
}
pass_parallel() {
  local pids=()
  for variable in $(compgen -A variable G); do
    pass_group "${!variable}" &
    pids+=($!)
  done
  wait "${pids[@]}"
}
topup() {
  HARNESS_TOPUP_R4="$OUT" python3 -B docs/processes/w7-01-resume/topup_runs.py >> "$OUT.topup.log" 2>&1
}

say "M31_RESUME_START: триггерные наборы, $INSTANCES экземпляров по 16 потоков, $OUT"
run_until_ok "trig-pass" "$OUT" pass_parallel
say "M31_PASS_DONE"
run_until_ok "trig-topup" "$OUT" topup
say "M31_RESUME_DONE"
