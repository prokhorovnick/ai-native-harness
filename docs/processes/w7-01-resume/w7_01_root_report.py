#!/usr/bin/env python3
"""Отчёт W7.01 на новой модели (все скиллы в общем каталоге): docs/processes/w7-01-triggers.md.

Основная метрика — первый загруженный скилл равен целевому (выбор модели). Вторая метрика — целевой скилл
загружен среди прочих (по ней видна перегрузка скиллов). Источники: наборы первого прогона (BASE), наборы
после правки границ (R4, заменяют первые для своих скиллов), история, сравнение явного применения, guard.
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

BASE = Path(os.environ.get("HARNESS_TOPUP_BASE", "/tmp/opencode/runs/w7-triggers-m31-all")) / "sets"
R4 = Path(os.environ.get("HARNESS_TOPUP_R4", "/tmp/opencode/runs/w7-triggers-m31-all-r4")) / "sets"
STRICT_ROOT = Path("/tmp/opencode/runs/w7-triggers-m31-root/sets")
STRICT_SEPARATE = Path("/tmp/opencode/runs/w7-triggers-m31/sets")
OLD = Path("/tmp/opencode/runs/w7-triggers-final-changed/sets")
EXPLICIT = ROOT / "docs/processes/triggers/w7-01-explicit-vs-autonomous.json"
LIMITATIONS = Path("/tmp/opencode/w7/limitations.json")
GUARD = Path("/tmp/opencode/w7/root-guard.json")
REGISTRY_NOTE = os.environ.get("HARNESS_REGISTRY_NOTE", "")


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


def rates(sets: dict, sign: int, metric: str) -> tuple[int, int, int]:
    hits = clean = skills = 0
    for skill, rows in sets.items():
        for row in rows.values():
            if row["should_trigger"] != (sign > 0):
                continue
            runs = [run for run in row["runs"] if not is_infra(run.get("error"))]
            clean += len(runs)
            skills += sum(len(run.get("skills_used") or []) for run in runs)
            if metric == "first":
                hits += sum(1 for run in runs if first_choice(run, skill))
            else:
                hits += sum(1 for run in runs if loaded(run, skill))
    return hits, clean, skills


def pct(pair: tuple[int, int]) -> str:
    return f"{pair[0] / pair[1]:.1%}" if pair[1] else "—"


def mean(value: int, count: int) -> str:
    return f"{value / count:.1f}" if count else "—"


base, r4 = load(BASE), load(R4)
final = {**base, **r4}
from_base = sorted(set(base) - set(r4))
limitations = json.loads(LIMITATIONS.read_text(encoding="utf-8")) if LIMITATIONS.is_file() else {}
guard = json.loads(GUARD.read_text(encoding="utf-8")) if GUARD.is_file() else {}
explicit = json.loads(EXPLICIT.read_text(encoding="utf-8")) if EXPLICIT.is_file() else {}

totals = {"sets": 0, "queries": 0, "pos": 0, "neg": 0, "runs": 0, "clean": 0, "infra": 0,
          "clean_measured": 0, "limited": 0, "not_measured": 0, "infra_only": 0,
          "false_positive": 0, "miss": 0, "unstable": 0, "passed": 0, "loaded_false_positive": 0, "skills_total": 0}
rows_table, false_positives, misses, unstable, limited_rows, infra_rows = [], [], [], [], [], []
for skill in sorted(final):
    queries = final[skill]
    counts = {key: 0 for key in ("clean_measured", "limited", "not_measured", "infra_only", "false_positive", "miss",
                                "unstable", "passed", "runs", "clean", "infra", "loaded_false_positive", "skills_total")}
    for query, row in queries.items():
        info = classify(row, skill)
        status = info["status"]
        if status == "измерено чисто" and skill in limitations:
            status = "измерено с ограничением"
        for key in ("runs", "clean", "infra", "skills_total"):
            counts[key] += info[key]
        if status == "не измерено":
            counts["not_measured"] += 1
        elif status == "инфраструктурный сбой":
            counts["infra_only"] += 1
            infra_rows.append((skill, query))
        elif status == "измерено с ограничением":
            counts["limited"] += 1
            limited_rows.append((skill, query, limitations[skill]))
        else:
            counts["clean_measured"] += 1
        if info["loaded"] and not row["should_trigger"]:
            counts["loaded_false_positive"] += 1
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
    totals["sets"] += 1; totals["queries"] += len(queries); totals["pos"] += pos; totals["neg"] += len(queries) - pos
    for key in counts:
        totals[key] += counts[key]
    rows_table.append((skill, len(queries), pos, len(queries) - pos, counts))

head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
neg_first_base, neg_first_final = rates(base, -1, "first"), rates(final, -1, "first")
pos_first_base, pos_first_final = rates(base, 1, "first"), rates(final, 1, "first")
neg_loaded_final = rates(final, -1, "loaded")
pos_loaded_final = rates(final, 1, "loaded")
strict_root_neg, strict_root_pos = rates(load(STRICT_ROOT), -1, "loaded"), rates(load(STRICT_ROOT), 1, "loaded")
strict_sep_neg, strict_sep_pos = rates(load(STRICT_SEPARATE), -1, "loaded"), rates(load(STRICT_SEPARATE), 1, "loaded")
old_neg, old_pos = rates(load(OLD), -1, "loaded"), rates(load(OLD), 1, "loaded")


def bullets(items, fmt) -> str:
    return "\n".join(fmt(item) for item in items) if items else "- нет"


lines = [
    "# W7.01 — триггерные наборы скиллов: итог измерения",
    "",
    f"Срез: {now}. Модель: `minimax/MiniMax-M3.1-Flash` (решение заказчика от 2026-12-26T12:17Z). Репозиторий: `ai-native-harness`, HEAD `{head}`.",
    "",
    "## 1. Условия прогона",
    "",
    "- Все сессии прогона — дочерние: сессия-владелец (дочерняя для сессии агента) создана в общем каталоге, прогоны — её дочерние сессии. Отдельные сессии не создаются.",
    "- Дочерняя сессия наследует каталог родителя, поэтому прогоны идут в общем каталоге владельца. В каталоге лежат все 32 скилла дерева: измеряется выбор скилла среди всех, как в работе агента. Кроме них модели видны четыре служебных скилла окружения (`opencode`, `report`, `openchamber-extensions`, `openchamber-themes`).",
    "- Профиль прав прогона — только загрузка скиллов (`skill-only`): модель не читает файлы и не вызывает инструменты, прогон заканчивается на решении о скилле. Офисные инструменты, создание сессий и `execute` запрещены.",
    "- **Основная метрика — первый загруженный скилл равен целевому** (выбор модели). Вторая метрика — целевой скилл загружен среди прочих: модель загружает скиллы пачками, и по второй метрике целевой скилл почти всегда оказывается в списке, поэтому она не различает запросы и приведена только как характеристика перегрузки.",
    "- Правило запроса: доля срабатываний на чистых прогонах ≥ 0,5 для положительного и < 0,5 для отрицательного. Два прогона на запрос, таймаут 180 с.",
    "- Инфраструктурный сбой (таймаут, ограничение провайдера, транспортная ошибка, сеть, перезапуск сервера, удалённая вне прогона сессия) прогон не засчитывает.",
    "- Строгий протокол (в каталоге лежит только проверяемый скилл) на этой модели неинформативен: модель берёт единственный доступный скилл независимо от отрицательной части описания. Его результаты приведены в разделе 3 как история.",
    "- Фактическая модель дочерних агентов: карточки `build`, `explore`, `general` в каталоге прогона поля `model` не содержат. Пока в глобальном реестре оператора `~/.config/opencode/agents/` у этих агентов закреплена модель, карточка каталога прогона её не снимает (проверено через `GET /api/agent`: поля сливаются поочерёдно). "
    + (REGISTRY_NOTE or "Состояние реестра на момент отчёта: см. журнал плана."),
    "- Guard `child_failures.py`: сессии `zai`, отдельные сессии (без родителя) и отказы по квоте в каталоге прогона — "
    + (f"сессий `zai`: {len(guard.get('zai_sessions_in_run_root', []))}, отдельных: {len(guard.get('separate_sessions_in_run_root', []))}, отказов по квоте: {guard.get('in_run_root', '—')}" if guard else "не запускался"),
    "",
    "## 2. Результат на итоговой конфигурации",
    "",
    f"- Наборов: {totals['sets']}; запросов: {totals['queries']} ({totals['pos']} положительных, {totals['neg']} отрицательных); прогонов: {totals['runs']}, чистых: {totals['clean']}, инфраструктурных сбоев: {totals['infra']}.",
    f"- Измерение: чисто — {totals['clean_measured']}; с ограничением — {totals['limited']}; не измерено — {totals['not_measured']}; инфраструктурный сбой без чистого прогона — {totals['infra_only']}.",
    f"- Поведение по основной метрике (первый выбор): пройдено {totals['passed']}; ложных срабатываний {totals['false_positive']}; пропусков {totals['miss']}; нестабильных {totals['unstable']}.",
    f"- На итоговой конфигурации (после четвёртого раунда границ) измерено наборов: {len(r4)}; измерены до четвёртого раунда и не перепрогонялись: {len(from_base)} ({', '.join('`' + item + '`' for item in from_base) or 'нет'}).",
    f"- Вторая метрика (целевой скилл загружен среди прочих): отрицательных запросов, где целевой скилл попал в список загруженных, — {totals['loaded_false_positive']} из {totals['neg']}; в среднем скиллов на прогон — {mean(totals['skills_total'], totals['clean'])}.",
    "",
    "| Скилл | Запросов | Положительных | Отрицательных | Чистых прогонов | Измерено чисто | С ограничением | Не измерено | Инфра-сбой | Ложных срабатываний | Пропусков | Нестабильных |",
    "|---|---|---|---|---|---|---|---|---|---|---|---|",
]
for skill, queries, pos, neg, counts in rows_table:
    lines.append(f"| `{skill}` | {queries} | {pos} | {neg} | {counts['clean']} | {counts['clean_measured']} | {counts['limited']} | {counts['not_measured']} | {counts['infra_only']} | {counts['false_positive']} | {counts['miss']} | {counts['unstable']} |")
lines += [
    "",
    "### Ложные срабатывания по первому выбору (отрицательный запрос, первым взят целевой скилл)",
    "",
    bullets(false_positives, lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Пропуски по первому выбору (положительный запрос, первым взят не целевой скилл)",
    "",
    bullets(misses, lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Нестабильные запросы (правило пройдено, доля первого выбора между 0 и 1)",
    "",
    bullets(unstable, lambda item: f"- `{item[0]}`: {item[1]}: «{item[2]}»"),
    "",
    "### Измерено с ограничением",
    "",
    bullets(limited_rows, lambda item: f"- `{item[0]}`: «{item[1]}» — {item[2]}"),
    "",
    "### Инфраструктурный сбой без чистого прогона",
    "",
    bullets(infra_rows, lambda item: f"- `{item[0]}`: «{item[1]}»"),
    "",
    "## 3. Границы и их эффект на новой модели",
    "",
    f"- Первый прогон на новой модели (описания третьего раунда), первый выбор: ложные срабатывания {neg_first_base[0]}/{neg_first_base[1]} = {pct(neg_first_base[:2])}, срабатывания {pos_first_base[0]}/{pos_first_base[1]} = {pct(pos_first_base[:2])}.",
    f"- Итоговая конфигурация, первый выбор: ложные срабатывания {neg_first_final[0]}/{neg_first_final[1]} = {pct(neg_first_final[:2])}, срабатывания {pos_first_final[0]}/{pos_first_final[1]} = {pct(pos_first_final[:2])}.",
    f"- Итоговая конфигурация, вторая метрика (загружен среди прочих): отрицательные {neg_loaded_final[0]}/{neg_loaded_final[1]} = {pct(neg_loaded_final[:2])}, положительные {pos_loaded_final[0]}/{pos_loaded_final[1]} = {pct(pos_loaded_final[:2])}; скиллов на прогон в среднем {mean(neg_loaded_final[2] + pos_loaded_final[2], neg_loaded_final[1] + pos_loaded_final[1])}.",
    f"- История, строгий протокол на новой модели (метрика «загружен»): общий каталог, 4 набора — ложные срабатывания {strict_root_neg[0]}/{strict_root_neg[1]} = {pct(strict_root_neg[:2])}, срабатывания {strict_root_pos[0]}/{strict_root_pos[1]} = {pct(strict_root_pos[:2])}; отдельные сессии, 6 наборов — {strict_sep_neg[0]}/{strict_sep_neg[1]} = {pct(strict_sep_neg[:2])} и {strict_sep_pos[0]}/{strict_sep_pos[1]} = {pct(strict_sep_pos[:2])}. Эти прогоны в итог не входят.",
    f"- История, прежняя модель `zai/glm-5.3-flash`, третий раунд, строгий протокол — ложные срабатывания {old_neg[0]}/{old_neg[1]} = {pct(old_neg[:2])}, срабатывания {old_pos[0]}/{old_pos[1]} = {pct(old_pos[:2])} (`w7-01-triggers-glm-5.3-flash.md`).",
    "",
    "## 4. Явное применение скилла и самостоятельный выбор",
    "",
]
if explicit and "MiniMax-M3.1-Flash" in str(explicit.get("model")):
    es = explicit["summary"]
    lines += [
        f"Файл `docs/processes/triggers/w7-01-explicit-vs-autonomous.json`: {es['measured']} из {es['queries']} запросов измерены на новой модели. В каталоге прогона — все скиллы дерева; сравниваются два условия одного запроса — без указания скилла и с указанием «Используй скилл <id>».",
        "",
        f"- Самостоятельный выбор: ожидаемый скилл загружен в {es['autonomous_expected']:.1%} запросов; только другой скилл — {es['autonomous_other_only']:.1%}; ни один — {es['autonomous_none']:.1%}.",
        f"- Явное применение: ожидаемый скилл загружен в {es['explicit_expected']:.1%}; вместе с ним лишние скиллы — в {es['explicit_extra_skills']:.1%}.",
        "- Явное применение — отдельное условие: его доля не является показателем качества самостоятельного выбора.",
    ]
elif explicit:
    es = explicit["summary"]
    lines.append(f"- На новой модели сравнение не выполнялось: приоритет отдан триггерным наборам. Прежняя модель `zai/glm-5.3-flash`, описания второго раунда: самостоятельный выбор — ожидаемый скилл в {es['autonomous_expected']:.1%} запросов, явное применение — в {es['explicit_expected']:.1%}, лишние скиллы при явном применении — в {es['explicit_extra_skills']:.1%} (`w7-01-explicit-vs-autonomous-glm-5.3-flash.json`).")
else:
    lines.append("- Сравнение не выполнялось.")
lines += [
    "",
    "## 5. Вывод",
    "",
]
if totals["false_positive"] == 0 and totals["miss"] == 0 and totals["not_measured"] == 0 and totals["infra_only"] == 0:
    lines.append(f"- По основной метрике (первый выбор) все {totals['queries']} запросов пройдены на итоговой конфигурации. W7.01 закрыта; оговорка: модель загружает в среднем {mean(totals['skills_total'], totals['clean'])} скилла на прогон, и по второй метрике целевой скилл попадает в список загруженных у {totals['loaded_false_positive']} отрицательных запросов из {totals['neg']}.")
else:
    lines += [
        f"- По основной метрике (первый выбор) пройдено {totals['passed']} из {totals['queries']} запросов; ложных срабатываний {totals['false_positive']}, пропусков {totals['miss']}, без чистого прогона {totals['not_measured'] + totals['infra_only']}. W7.01 не закрыта: критерий «положительные и близкие отрицательные триггеры у всех 32 скиллов» выполнен не полностью.",
        "- Перечень — в разделе 2. Наборы, измеренные до четвёртого раунда, в итоговую конфигурацию не входят: для полного зачёта их нужно перепрогнать.",
        "- Условие возобновления: пятый раунд границ по перечисленным строкам с перепрогоном изменённых наборов и перепрогон остальных наборов на итоговой конфигурации; либо решение заказчика принять с перечнем исключений.",
    ]
(ROOT / "docs/processes/w7-01-triggers.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("отчёт записан:", ROOT / "docs/processes/w7-01-triggers.md")
print(json.dumps({"totals": totals, "neg_first": [neg_first_base[:2], neg_first_final[:2]], "pos_first": [pos_first_base[:2], pos_first_final[:2]]}, ensure_ascii=False))
