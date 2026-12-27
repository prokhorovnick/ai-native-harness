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

NEW = Path(os.environ.get("HARNESS_TRIGGERS_NEW", "/tmp/opencode/runs/w11-triggers-r6")) / "sets"
PREV = Path(os.environ.get("HARNESS_TRIGGERS_PREV", "/tmp/opencode/runs/w11-triggers-m31")) / "sets"
OLD_BASE = ROOT / "docs/processes/w7-01-runs/minimax-m31-all/sets"
OLD_FINAL = ROOT / "docs/processes/w7-01-runs/minimax-m31-final/sets"
MODEL = os.environ.get("HARNESS_MODEL", "minimax/MiniMax-M3.1-Flash")
EXPLICIT_CANDIDATES = [ROOT / "docs/processes/triggers/w7-01-explicit-vs-autonomous-m31-r6.json",
                       ROOT / "docs/processes/triggers/w7-01-explicit-vs-autonomous-m31-final.json"]
EXPLICIT = Path(os.environ["HARNESS_TRIGGERS_EXPLICIT"]) if os.environ.get("HARNESS_TRIGGERS_EXPLICIT") \
    else next((path for path in EXPLICIT_CANDIDATES if path.is_file()), EXPLICIT_CANDIDATES[-1])


def load(directory: Path, limit_runs: int | None = None) -> dict:
    out = {}
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
            if limit_runs is not None:
                rows = [{**row, "runs": row["runs"][:limit_runs]} for row in rows]
            out[path.stem] = {row["query"]: row for row in rows}
    return out


def load_descriptions(directory: Path) -> dict:
    out = {}
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            out[data["id"]] = data.get("description", "")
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
              "skills_total": 0, "first_skills": [], "loaded_not_first": 0, "status": "", "verdict": ""}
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
    result["first_skills"] = [(run.get("skills_used") or [None])[0] for run in clean]
    result["loaded_not_first"] = sum(1 for run in clean if skill in (run.get("skills_used") or [])
                                      and (run.get("skills_used") or [None])[0] != skill)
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
              "loaded_false_positive": 0, "skills_total": 0, "pos_runs": 0, "pos_hits": 0, "neg_runs": 0, "neg_hits": 0,
              "first_all": 0, "loaded_not_first": 0}
    clean_histogram: dict[int, int] = {}
    rows_table, false_positives, misses, unstable, infra_rows, per_skill = [], [], [], [], [], {}
    alternatives: list[tuple] = []
    row_verdicts: dict[str, dict[str, str]] = {}
    for skill in sorted(sets):
        queries = sets[skill]
        verdicts: dict[str, str] = {}
        counts = {key: 0 for key in ("clean_measured", "not_measured", "infra_only", "false_positive", "miss",
                                    "unstable", "passed", "runs", "clean", "infra", "loaded_false_positive", "skills_total",
                                    "loaded_not_first")}
        for query, row in queries.items():
            info = classify(row, skill)
            clean_histogram[info["clean"]] = clean_histogram.get(info["clean"], 0) + 1
            verdicts[query] = {"пройден": "пройден", "нестабилен": "нестабилен",
                                "ложное срабатывание": "нарушение", "пропуск": "нарушение"}.get(
                info["verdict"], "не измерено")
            for key in ("runs", "clean", "infra", "skills_total", "loaded_not_first"):
                counts[key] += info[key]
            totals["first_all"] += info["first"]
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
                alternatives.append(("ложное срабатывание", skill, f"{info['first']}/{info['clean']}", query,
                                     info["first_skills"]))
            elif info["verdict"] == "пропуск":
                counts["miss"] += 1
                misses.append((skill, f"{info['first']}/{info['clean']}", query))
                alternatives.append(("пропуск", skill, f"{info['first']}/{info['clean']}", query, info["first_skills"]))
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
        row_verdicts[skill] = verdicts
    return {"totals": totals, "table": rows_table, "false_positives": false_positives, "misses": misses,
            "unstable": unstable, "infra_rows": infra_rows, "per_skill": per_skill, "alternatives": alternatives,
            "row_verdicts": row_verdicts, "clean_histogram": clean_histogram}


def pct(pair) -> str:
    return f"{pair[0] / pair[1]:.1%}" if pair[1] else "—"


def mean(value: int, count: int) -> str:
    return f"{value / count:.1f}" if count else "—"


def bullets(items, fmt) -> str:
    return "\n".join(fmt(item) for item in items) if items else "- нет"


new_sets = load(NEW)
new_sets2 = load(NEW, 2)
prev_sets = load(PREV, 2)
old_sets = {**load(OLD_BASE), **load(OLD_FINAL)}
new, new2, prev, old = summarize(new_sets), summarize(new_sets2), summarize(prev_sets), summarize(old_sets)
head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
t, t2, p, o = new["totals"], new2["totals"], prev["totals"], old["totals"]
common = sorted(set(new_sets) & set(prev_sets))
added = sorted(set(new_sets) - set(prev_sets))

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
    f"- Первый выбор по всем прогонам (положительные и отрицательные): {t['first_all']} из {t['clean']} ({pct((t['first_all'], t['clean']))}); целевой скилл загружен, но не первым — {t['loaded_not_first']} прогонов.",
    f"- Нагрузка на контекст: скиллов на прогон в среднем {mean(t['skills_total'], t['clean'])}, из них лишних после первого — {mean(t['skills_total'] - t['clean'], t['clean'])}.",
    "- Число чистых прогонов на строку: "
    + ", ".join(f"{count} строк по {value}" for value, count in sorted(new["clean_histogram"].items())) + ".",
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
    "### Что брала модель вместо целевого скилла (первый загруженный по каждому прогону)",
    "",
    bullets(new["alternatives"],
            lambda item: f"- {item[0]}, `{item[1]}` {item[2]}: первым брали "
                         f"{', '.join('`' + str(name) + '`' for name in item[4])} — «{item[3]}»"),
    "",
    "### Нестабильные запросы (правило пройдено, доля первого выбора между 0 и 1)",
    "",
    bullets(new["unstable"], lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Инфраструктурный сбой без чистого прогона",
    "",
    bullets(new["infra_rows"], lambda item: f"- `{item[0]}`: «{item[1]}»"),
    "",
    "## 3. Эффект последнего раунда границ",
    "",
    f"- Прошлое измерение на этой же конфигурации (37 скиллов, до последнего раунда): пройдено {p['passed']} из {p['queries']}; ложных срабатываний {p['false_positive']}, пропусков {p['miss']}, нестабильных {p['unstable']}; первый выбор — положительные {p['pos_hits']} из {p['pos_runs']} ({pct((p['pos_hits'], p['pos_runs']))}), отрицательные ложно {p['neg_hits']} из {p['neg_runs']} ({pct((p['neg_hits'], p['neg_runs']))}).",
    f"- Итоговое измерение (37 скиллов, после последнего раунда; для сравнения взяты те же два прогона на строку): пройдено {t2['passed']} из {t2['queries']}; ложных срабатываний {t2['false_positive']}, пропусков {t2['miss']}, нестабильных {t2['unstable']}; первый выбор — положительные {t2['pos_hits']} из {t2['pos_runs']} ({pct((t2['pos_hits'], t2['pos_runs']))}), отрицательные ложно {t2['neg_hits']} из {t2['neg_runs']} ({pct((t2['neg_hits'], t2['neg_runs']))}).",
    f"- Наборы, измеренные в обоих случаях: {len(common)}; новых наборов: {len(added)} ({', '.join('`' + item + '`' for item in added) or 'нет'}).",
    f"- Для справки: измерение 32 скиллов (до пятого раунда): пройдено {o['passed']} из {o['queries']}; ложных срабатываний {o['false_positive']}, пропусков {o['miss']}, нестабильных {o['unstable']}.",
    "",
    "| Скилл | Пройдено строк: было → стало | Ложных: было → стало | Пропусков: было → стало | Нестабильных: было → стало |",
    "|---|---|---|---|---|",
]
for skill in common:
    a, b = prev["per_skill"][skill], new2["per_skill"][skill]
    if (a["passed"], a["false_positive"], a["miss"], a["unstable"]) != (b["passed"], b["false_positive"], b["miss"], b["unstable"]):
        lines.append(f"| `{skill}` | {a['passed']} → {b['passed']} | {a['false_positive']} → {b['false_positive']} | {a['miss']} → {b['miss']} | {a['unstable']} → {b['unstable']} |")
lines += [
    "",
    "В таблице — только наборы, где что-то изменилось.",
    "",
]

# Отделение эффекта раунда от шума измерения: у неизменённых описаний любой сдвиг — шум.
prev_desc = load_descriptions(PREV)
new_desc = load_descriptions(NEW)
changed = sorted(skill for skill in new_sets
                 if skill in prev_desc and prev_desc[skill] != new_desc.get(skill))
groups: dict[str, list[tuple[str, str]]] = {"изменённые": [], "неизменённые": []}
transitions: dict[str, int] = {}
for skill in sorted(new_sets):
    if skill not in prev["row_verdicts"]:
        continue
    bucket = "изменённые" if skill in changed else "неизменённые"
    for query, verdict in new2["row_verdicts"][skill].items():
        before = prev["row_verdicts"][skill].get(query, verdict)
        groups[bucket].append((before, verdict))
        if before != verdict:
            key = f"{before} → {verdict}"
            transitions[key] = transitions.get(key, 0) + 1
lines += [
    "### Отделение эффекта раунда от шума измерения",
    "",
    f"- Изменены описания {len(changed)} скиллов: {', '.join('`' + item + '`' for item in changed) or 'нет'}.",
    "",
    "| Группа | Строк | Правило выполнено: было → стало | Нарушений: было → стало | Строго пройдено: было → стало |",
    "|---|---|---|---|---|",
]
for bucket, label in (("изменённые", "Изменённые описания"), ("неизменённые", "Неизменённые описания")):
    rows = groups[bucket]
    ok_before = sum(1 for before, after in rows if before in ("пройден", "нестабилен"))
    ok_after = sum(1 for before, after in rows if after in ("пройден", "нестабилен"))
    bad_before = sum(1 for before, after in rows if before == "нарушение")
    bad_after = sum(1 for before, after in rows if after == "нарушение")
    pass_before = sum(1 for before, after in rows if before == "пройден")
    pass_after = sum(1 for before, after in rows if after == "пройден")
    lines.append(f"| {label} | {len(rows)} | {ok_before} → {ok_after} | {bad_before} → {bad_after} | "
                 f"{pass_before} → {pass_after} |")
lines += [
    "",
    "- У неизменённых скиллов описания те же, поэтому любой сдвиг по ним — шум измерения: два прогона на запрос "
    "не отличают «2 из 2» от «1 из 2», а вердикт проходит по порогу 0,5.",
    "- Переходы вердиктов по всем строкам: "
    + ", ".join(f"{key} — {value}" for key, value in sorted(transitions.items())) + ".",
    "- Следствие: раунд границ оценивается по изменённым скиллам; расхождение меньше шума измерения этим протоколом не отличить.",
]

# Добор прогонов: вердикт по двум прогонам против вердикта по шести.
deep: list[tuple] = []
for skill in sorted(new_sets):
    for query, row in new_sets[skill].items():
        clean = [run for run in row["runs"] if not is_infra(run.get("error"))]
        if len(clean) <= 2:
            continue
        first = sum(1 for run in clean if first_choice(run, skill))
        ok = (first / len(clean) >= 0.5) == row["should_trigger"]
        verdict6 = "нарушение" if not ok else ("нестабилен" if 0 < first < len(clean) else "пройден")
        verdict2 = new2["row_verdicts"][skill].get(query, verdict6)
        deep.append((skill, query, verdict2, verdict6, first, len(clean)))
moved = [item for item in deep if item[2] != item[3]]
lines += [
    "",
    "### Спорные строки под шестью прогонами",
    "",
    f"- Строк с шестью чистыми прогонами: {len(deep)}; вердикт изменился у {len(moved)}; "
    f"подтверждённых нарушений по шести прогонам: {sum(1 for item in deep if item[3] == 'нарушение')}.",
    "",
    "| Скилл | По двум прогонам | По шести | Первый выбор | Запрос |",
    "|---|---|---|---|---|",
]
for skill, query, verdict2, verdict6, first, clean in deep:
    if verdict2 != verdict6:
        lines.append(f"| `{skill}` | {verdict2} | {verdict6} | {first}/{clean} | «{query[:70]}» |")
if not moved:
    lines.append("| — | — | — | — | вердикт не изменился ни у одной строки |")
lines += [
    "",
    "- Подтверждённые нарушения (шесть прогонов): "
    + ", ".join(f"`{skill}` ({first}/{clean})" for skill, query, verdict2, verdict6, first, clean in deep
                if verdict6 == "нарушение")
    + ".",
]

lines += [
    "",
    "## 4. Явное применение скилла и самостоятельный выбор",
    "",
]
if EXPLICIT.is_file():
    explicit = json.loads(EXPLICIT.read_text(encoding="utf-8"))
    summary = explicit["summary"]
    on_current = "r6" in EXPLICIT.name
    scope = "итоговой конфигурации" if on_current else "конфигурации предыдущего раунда (описания до последнего раунда границ)"
    lines += [
        f"- Сравнение на {scope} ({explicit['skills']} скиллов), модель `{explicit['model']}`: "
        f"самостоятельный выбор — ожидаемый скилл загружен в {summary['autonomous_expected']:.1%} запросов, "
        f"в {summary['autonomous_other_only']:.1%} загружены только другие скиллы; явное применение — "
        f"в {summary['explicit_expected']:.1%}.",
        f"- Измерено {summary['measured']} из {summary['queries']} запросов; лишние скиллы при явном применении — "
        f"{summary['explicit_extra_skills']:.1%} запросов.",
        "- Прежнее сравнение (`zai/glm-5.3-flash`, 32 скилла): самостоятельный выбор — 93,8 %; явное применение — 100 %; "
        "лишние скиллы при явном применении — 12,5 % "
        "(`docs/processes/triggers/w7-01-explicit-vs-autonomous-glm-5.3-flash.json`).",
        "- Оговорка по метрике: «ожидаемый скилл» здесь означает его наличие в списке загруженных, а не первый выбор; "
        "первый выбор измерен в разделе 2 отдельно.",
    ]
    if not on_current:
        lines.append("- Чтобы сравнение отражало последний раунд границ, его нужно перепрогнать на новых описаниях.")
    unmeasured = [row for row in explicit["rows"] if row.get("autonomous_error") or row.get("explicit_error")]
    if unmeasured:
        lines += ["", "Прогоны без зачёта:", ""]
        for row in unmeasured:
            reason = row.get("autonomous_error") or row.get("explicit_error")
            lines.append(f"- `{row['skill']}`: {reason}")
else:
    lines += [
        "- На этой конфигурации сравнение не выполнялось. Прежний результат (`zai/glm-5.3-flash`, 32 скилла): "
        "самостоятельный выбор — ожидаемый скилл в 93,8 % запросов; явное применение — в 100 %; лишние скиллы "
        "при явном применении — в 12,5 % (`docs/processes/triggers/w7-01-explicit-vs-autonomous-glm-5.3-flash.json`).",
    ]
lines += [
    "",
    "## 5. Вывод",
    "",
]
if t["false_positive"] == 0 and t["miss"] == 0 and t["not_measured"] == 0 and t["infra_only"] == 0:
    lines.append(f"- По основной метрике (первый выбор) все {t['queries']} запросов пройдены на итоговой конфигурации. Оговорка: модель загружает в среднем {mean(t['skills_total'], t['clean'])} скилла на прогон, и по второй метрике целевой скилл попадает в список загруженных у {t['loaded_false_positive']} отрицательных запросов из {t['neg']}.")
else:
    overlaps: dict[tuple[str, str], int] = {}
    for kind, skill, ratio, query, firsts in new["alternatives"]:
        for name in firsts:
            if name and name != skill:
                overlaps[(skill, name)] = overlaps.get((skill, name), 0) + 1
    listed = ", ".join(f"`{skill}` → `{name}` ({count})" for (skill, name), count in
                       sorted(overlaps.items(), key=lambda item: -item[1]))
    lines += [
        f"- По основной метрике (первый выбор) пройдено {t['passed']} из {t['queries']} запросов; ложных срабатываний {t['false_positive']}, пропусков {t['miss']}, без чистого прогона {t['not_measured'] + t['infra_only']}. Критерий «положительные и близкие отрицательные триггеры у всех скиллов» выполнен не полностью.",
        "- Перечень — в разделе 2. Условие возобновления: следующий раунд границ по перечисленным строкам с перепрогоном изменённых наборов либо решение заказчика принять с перечнем исключений.",
    ]
    if listed:
        lines.append(f"- Пересечения, видные по пропускам (целевой скилл → кто взят вместо него): {listed}.")
    if changed:
        noise = len(groups["неизменённые"]) and sum(1 for before, after in groups["неизменённые"]
                                                    if before != after)
        lines.append(f"- Порог разрешения протокола (2 прогона на запрос): у неизменённых описаний сменили вердикт "
                     f"{noise} строк из {len(groups['неизменённые'])} — это шум, а не эффект. Раунд оценивается по "
                     f"{len(groups['изменённые'])} изменённым строкам: правило выполнено {sum(1 for before, after in groups['изменённые'] if before in ('пройден', 'нестабилен'))} → "
                     f"{sum(1 for before, after in groups['изменённые'] if after in ('пройден', 'нестабилен'))}.")
        lines.append("- Строки с провалом или нестабильным вердиктом при двух прогонах доведены до шести чистых "
                     "прогонов (`extra_runs.py`): вердикт в разделе 2 — по всем чистым прогонам строки. "
                     "Оставшиеся строки — исключения; следующий раунд границ по ним не отличить от шума двух прогонов.")
(ROOT / (os.environ.get("HARNESS_TRIGGERS_REPORT") or "docs/processes/w11-triggers.md")).write_text(
    "\n".join(lines) + "\n", encoding="utf-8")
print("отчёт записан:", ROOT / (os.environ.get("HARNESS_TRIGGERS_REPORT") or "docs/processes/w11-triggers.md"))
print(json.dumps({"new": {k: t[k] for k in ("sets", "queries", "runs", "clean", "infra", "passed", "false_positive", "miss", "unstable", "not_measured", "infra_only")},
                  "old": {k: o[k] for k in ("sets", "queries", "passed", "false_positive", "miss", "unstable")}}, ensure_ascii=False))
