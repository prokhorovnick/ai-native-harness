#!/usr/bin/env python3
"""Отчёт W11 по триггерным наборам на итоговой конфигурации: docs/processes/w11-triggers.md.

Основная метрика — первый загруженный скилл равен целевому. Вторая метрика — целевой скилл загружен среди
прочих. Сравнение — с прежним измерением (32 скилла, до пятого раунда границ).
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
sys.path.insert(0, str(ROOT / "tests"))
from run_trigger_evals import is_infra  # noqa: E402

NEW = Path(os.environ.get("HARNESS_TRIGGERS_NEW", "/tmp/opencode/runs/w11-triggers-m31")) / "sets"
OLD_BASE = ROOT / "docs/processes/w7-01-runs/minimax-m31-all/sets"
OLD_FINAL = ROOT / "docs/processes/w7-01-runs/minimax-m31-final/sets"
MODEL = os.environ.get("HARNESS_MODEL", "minimax/MiniMax-M3.1-Flash")


def load(directory: Path) -> dict:
    out = {}
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            out[path.stem] = {row["query"]: row for row in json.loads(path.read_text(encoding="utf-8"))["rows"]}
    return out


def first_choice(run: dict, skill: str) -> bool:
    used = run.get("skills_used") or []
    return bool(used) and used[0] == skill


def loaded(run: dict, skill: str) -> bool:
    return bool(run.get("triggered")) or skill in (run.get("skills_used") or [])


def classify(row: dict, skill: str) -> dict:
    runs = row["runs"]
    clean = [run for run in runs if not is_infra(run.get("error"))]
    result = {"runs": len(runs), "clean": len(clean), "infra": len(runs) - len(clean), "first": 0, "loaded": 0,
              "skills_total": 0, "status": "", "verdict": ""}
    if not runs:
        result["status"] = "не измерено"
        return result
    if not clean:
        result["status"] = "инфраструктурный сбой"
        return result
    first = sum(1 for run in clean if first_choice(run, skill))
    result["first"] = first
    result["loaded"] = sum(1 for run in clean if loaded(run, skill))
    result["skills_total"] = sum(len(run.get("skills_used") or []) for run in clean)
    result["status"] = "измерено чисто"
    passed = (first / len(clean) >= 0.5) == row["should_trigger"]
    if not passed:
        result["verdict"] = "пропуск" if row["should_trigger"] else "ложное срабатывание"
    elif len(clean) > 1 and 0 < first < len(clean):
        result["verdict"] = "нестабилен"
    else:
        result["verdict"] = "пройден"
    return result


def summarize(sets: dict) -> dict:
    totals = {"sets": 0, "queries": 0, "pos": 0, "neg": 0, "runs": 0, "clean": 0, "infra": 0, "clean_measured": 0,
              "not_measured": 0, "infra_only": 0, "false_positive": 0, "miss": 0, "unstable": 0, "passed": 0,
              "loaded_false_positive": 0, "skills_total": 0, "pos_runs": 0, "pos_hits": 0, "neg_runs": 0, "neg_hits": 0}
    rows_table, false_positives, misses, unstable, infra_rows, per_skill = [], [], [], [], [], {}
    for skill in sorted(sets):
        queries = sets[skill]
        counts = {key: 0 for key in ("clean_measured", "not_measured", "infra_only", "false_positive", "miss",
                                    "unstable", "passed", "runs", "clean", "infra", "loaded_false_positive", "skills_total")}
        for query, row in queries.items():
            info = classify(row, skill)
            for key in ("runs", "clean", "infra", "skills_total"):
                counts[key] += info[key]
            if info["status"] == "не измерено":
                counts["not_measured"] += 1
            elif info["status"] == "инфраструктурный сбой":
                counts["infra_only"] += 1
                infra_rows.append((skill, query))
            else:
                counts["clean_measured"] += 1
            if info["loaded"] and not row["should_trigger"]:
                counts["loaded_false_positive"] += 1
            if row["should_trigger"]:
                totals["pos_runs"] += info["clean"]
                totals["pos_hits"] += info["first"]
            else:
                totals["neg_runs"] += info["clean"]
                totals["neg_hits"] += info["first"]
            if info["verdict"] == "ложное срабатывание":
                counts["false_positive"] += 1
                false_positives.append((skill, f"{info['first']}/{info['clean']}", query))
            elif info["verdict"] == "пропуск":
                counts["miss"] += 1
                misses.append((skill, f"{info['first']}/{info['clean']}", query))
            elif info["verdict"] == "нестабилен":
                counts["unstable"] += 1
                unstable.append((skill, f"{info['first']}/{info['clean']}", query))
            elif info["verdict"] == "пройден":
                counts["passed"] += 1
        pos = sum(1 for row in queries.values() if row["should_trigger"])
        totals["sets"] += 1
        totals["queries"] += len(queries)
        totals["pos"] += pos
        totals["neg"] += len(queries) - pos
        for key in counts:
            totals[key] += counts[key]
        rows_table.append((skill, len(queries), pos, len(queries) - pos, counts))
        per_skill[skill] = counts
    return {"totals": totals, "table": rows_table, "false_positives": false_positives, "misses": misses,
            "unstable": unstable, "infra_rows": infra_rows, "per_skill": per_skill}


def pct(pair) -> str:
    return f"{pair[0] / pair[1]:.1%}" if pair[1] else "—"


def mean(value: int, count: int) -> str:
    return f"{value / count:.1f}" if count else "—"


def bullets(items, fmt) -> str:
    return "\n".join(fmt(item) for item in items) if items else "- нет"


new_sets = load(NEW)
old_sets = {**load(OLD_BASE), **load(OLD_FINAL)}
new, old = summarize(new_sets), summarize(old_sets)
head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
t, o = new["totals"], old["totals"]
common = sorted(set(new_sets) & set(old_sets))
added = sorted(set(new_sets) - set(old_sets))

lines = [
    "# W11 — триггерные наборы на итоговой конфигурации",
    "",
    f"Срез: {now}. Модель: `{MODEL}`. Репозиторий: `ai-native-harness`, HEAD `{head}`.",
    "",
    "## 1. Условия прогона",
    "",
    "- В общем каталоге сессии-владельца лежат все активные скиллы дерева: измеряется выбор скилла среди всех, как в работе агента. Сессии прогона — только дочерние.",
    "- Профиль прав прогона — только загрузка скиллов (`skill-only`); прогон заканчивается на первом выборе скилла (`--stop-after-skills 1`).",
    "- **Основная метрика — первый загруженный скилл равен целевому.** Вторая метрика — целевой скилл загружен среди прочих: модель загружает скиллы пачками, поэтому вторая метрика не различает запросы и приведена как характеристика перегрузки.",
    "- Правило запроса: доля срабатываний на чистых прогонах ≥ 0,5 для положительного и < 0,5 для отрицательного. Два прогона на запрос, таймаут 180 с, три параллельных экземпляра по 16 потоков.",
    "- Инфраструктурный сбой (таймаут, ограничение провайдера, транспортная ошибка, сеть, перезапуск сервера, удалённая вне прогона сессия) прогон не засчитывает.",
    "- Модель дочерних агентов: карточки `build`, `explore`, `general` каталога прогона несут модель прогона; глобальный реестр оператора не менялся.",
    "",
    "## 2. Результат на итоговой конфигурации",
    "",
    f"- Наборов: {t['sets']}; запросов: {t['queries']} ({t['pos']} положительных, {t['neg']} отрицательных); прогонов: {t['runs']}, чистых: {t['clean']}, инфраструктурных сбоев: {t['infra']}.",
    f"- Измерение: чисто — {t['clean_measured']}; не измерено — {t['not_measured']}; инфраструктурный сбой без чистого прогона — {t['infra_only']}.",
    f"- Поведение по основной метрике (первый выбор): пройдено {t['passed']}; ложных срабатываний {t['false_positive']}; пропусков {t['miss']}; нестабильных {t['unstable']}.",
    f"- Первый выбор по прогонам: положительные {t['pos_hits']} из {t['pos_runs']} ({pct((t['pos_hits'], t['pos_runs']))}), отрицательные ложно {t['neg_hits']} из {t['neg_runs']} ({pct((t['neg_hits'], t['neg_runs']))}).",
    f"- Вторая метрика: отрицательных запросов, где целевой скилл попал в список загруженных, — {t['loaded_false_positive']} из {t['neg']}; в среднем скиллов на прогон — {mean(t['skills_total'], t['clean'])}.",
    "",
    "| Скилл | Запросов | Положительных | Отрицательных | Чистых прогонов | Измерено чисто | Не измерено | Инфра-сбой | Ложных срабатываний | Пропусков | Нестабильных |",
    "|---|---|---|---|---|---|---|---|---|---|---|",
]
for skill, queries, pos, neg, counts in new["table"]:
    lines.append(f"| `{skill}` | {queries} | {pos} | {neg} | {counts['clean']} | {counts['clean_measured']} | {counts['not_measured']} | {counts['infra_only']} | {counts['false_positive']} | {counts['miss']} | {counts['unstable']} |")
lines += [
    "",
    "### Ложные срабатывания по первому выбору (отрицательный запрос, первым взят целевой скилл)",
    "",
    bullets(new["false_positives"], lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Пропуски по первому выбору (положительный запрос, первым взят не целевой скилл)",
    "",
    bullets(new["misses"], lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Нестабильные запросы (правило пройдено, доля первого выбора между 0 и 1)",
    "",
    bullets(new["unstable"], lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Инфраструктурный сбой без чистого прогона",
    "",
    bullets(new["infra_rows"], lambda item: f"- `{item[0]}`: «{item[1]}»"),
    "",
    "## 3. Эффект пятого раунда границ",
    "",
    f"- Прежнее измерение (32 скилла, до пятого раунда): пройдено {o['passed']} из {o['queries']}; ложных срабатываний {o['false_positive']}, пропусков {o['miss']}, нестабильных {o['unstable']}; первый выбор — положительные {o['pos_hits']} из {o['pos_runs']} ({pct((o['pos_hits'], o['pos_runs']))}), отрицательные ложно {o['neg_hits']} из {o['neg_runs']} ({pct((o['neg_hits'], o['neg_runs']))}).",
    f"- Итоговая конфигурация (37 скиллов): пройдено {t['passed']} из {t['queries']}; ложных срабатываний {t['false_positive']}, пропусков {t['miss']}, нестабильных {t['unstable']}; первый выбор — положительные {t['pos_hits']} из {t['pos_runs']} ({pct((t['pos_hits'], t['pos_runs']))}), отрицательные ложно {t['neg_hits']} из {t['neg_runs']} ({pct((t['neg_hits'], t['neg_runs']))}).",
    f"- Наборы, измеренные в обоих случаях: {len(common)}; новых наборов: {len(added)} ({', '.join('`' + item + '`' for item in added) or 'нет'}).",
    "",
    "| Скилл | Пройдено строк: было → стало | Ложных: было → стало | Пропусков: было → стало | Нестабильных: было → стало |",
    "|---|---|---|---|---|",
]
for skill in common:
    a, b = old["per_skill"][skill], new["per_skill"][skill]
    if (a["passed"], a["false_positive"], a["miss"], a["unstable"]) != (b["passed"], b["false_positive"], b["miss"], b["unstable"]):
        lines.append(f"| `{skill}` | {a['passed']} → {b['passed']} | {a['false_positive']} → {b['false_positive']} | {a['miss']} → {b['miss']} | {a['unstable']} → {b['unstable']} |")
lines += [
    "",
    "В таблице — только наборы, где что-то изменилось.",
    "",
    "## 4. Явное применение скилла и самостоятельный выбор",
    "",
    "- На этой конфигурации сравнение не выполнялось. Прежний результат (`zai/glm-5.3-flash`, 32 скилла): самостоятельный выбор — ожидаемый скилл в 93,8 % запросов; явное применение — в 100 %; лишние скиллы при явном применении — в 12,5 % (`docs/processes/triggers/w7-01-explicit-vs-autonomous-glm-5.3-flash.json`).",
    "",
    "## 5. Вывод",
    "",
]
if t["false_positive"] == 0 and t["miss"] == 0 and t["not_measured"] == 0 and t["infra_only"] == 0:
    lines.append(f"- По основной метрике (первый выбор) все {t['queries']} запросов пройдены на итоговой конфигурации. Оговорка: модель загружает в среднем {mean(t['skills_total'], t['clean'])} скилла на прогон, и по второй метрике целевой скилл попадает в список загруженных у {t['loaded_false_positive']} отрицательных запросов из {t['neg']}.")
else:
    lines += [
        f"- По основной метрике (первый выбор) пройдено {t['passed']} из {t['queries']} запросов; ложных срабатываний {t['false_positive']}, пропусков {t['miss']}, без чистого прогона {t['not_measured'] + t['infra_only']}. Критерий «положительные и близкие отрицательные триггеры у всех скиллов» выполнен не полностью.",
        "- Перечень — в разделе 2. Условие возобновления: следующий раунд границ по перечисленным строкам с перепрогоном изменённых наборов либо решение заказчика принять с перечнем исключений.",
    ]
(ROOT / "docs/processes/w11-triggers.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("отчёт записан:", ROOT / "docs/processes/w11-triggers.md")
print(json.dumps({"new": {k: t[k] for k in ("sets", "queries", "runs", "clean", "infra", "passed", "false_positive", "miss", "unstable", "not_measured", "infra_only")},
                  "old": {k: o[k] for k in ("sets", "queries", "passed", "false_positive", "miss", "unstable")}}, ensure_ascii=False))
