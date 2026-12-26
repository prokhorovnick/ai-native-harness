#!/usr/bin/env python3
"""Отчёт W7.01 по измеренной конфигурации: docs/processes/w7-01-triggers.md.

Источники: /tmp/opencode/w7/w7-01-final.json (сводка w7_01_final.py), наборы измеренной конфигурации и до правок,
файл сравнения явного применения и самостоятельного выбора, предложение четвёртого раунда.
"""
import ast
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
sys.path.insert(0, str(ROOT / "tests"))
from run_trigger_evals import is_infra  # noqa: E402

FINAL = json.loads(Path("/tmp/opencode/w7/w7-01-final.json").read_text(encoding="utf-8"))
EXPLICIT = json.loads((ROOT / "docs/processes/triggers/w7-01-explicit-vs-autonomous.json").read_text(encoding="utf-8"))
DIRS = {
    "pre": Path("/tmp/opencode/runs/w7-triggers-final-pre-edit/sets"),
    "mid": Path("/tmp/opencode/runs/w7-triggers-final-changed/sets"),
    "r4": Path("/tmp/opencode/runs/w7-triggers-final-r4/sets"),
    "unchanged": Path("/tmp/opencode/runs/w7-triggers-final-unchanged/sets"),
}
ROUND4 = Path("/tmp/opencode/w7/apply_round4.py")
BLOCKER = ("Лимит провайдера: «Weekly/Monthly Limit Exhausted. Your limit will reset at 2026-12-29 19:11:53» "
           "(код 1310, HTTP 429); подтверждено двумя пробами 2026-12-26T12:01Z и 12:02Z.")


def load(directory: Path) -> dict:
    out = {}
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            out[path.stem] = {row["query"]: row for row in json.loads(path.read_text(encoding="utf-8"))["rows"]}
    return out


def per_run(rows: dict, sign: int) -> tuple[int, int]:
    hits = clean = 0
    for row in rows.values():
        if row["should_trigger"] != (sign > 0):
            continue
        runs = [run for run in row["runs"] if not is_infra(run.get("error"))]
        clean += len(runs)
        hits += sum(1 for run in runs if run["triggered"])
    return hits, clean


pre, mid, r4, unchanged = load(DIRS["pre"]), load(DIRS["mid"]), load(DIRS["r4"]), load(DIRS["unchanged"])
final_sets = {**mid, **r4, **unchanged}
measured = [skill for skill, src in FINAL["source"].items() if src == "итоговый прогон"]
changed_skills = set(mid) | set(r4)


def share(sets: dict, skills, sign: int) -> tuple[int, int]:
    hits = clean = 0
    for skill in skills:
        if skill in sets:
            h, c = per_run(sets[skill], sign)
            hits += h
            clean += c
    return hits, clean


def pct(pair: tuple[int, int]) -> str:
    return f"{pair[0] / pair[1]:.1%}" if pair[1] else "—"


neg_pre, neg_mid, neg_fin = share(pre, changed_skills, -1), share(mid, changed_skills, -1), share(final_sets, changed_skills, -1)
pos_pre, pos_mid, pos_fin = share(pre, changed_skills, 1), share(mid, changed_skills, 1), share(final_sets, changed_skills, 1)
other_skills = [skill for skill in FINAL["source"] if skill not in changed_skills]
neg_un = share(pre, other_skills, -1)  # наборы без изменений описаний есть только в прежнем прогоне
pos_un = share(pre, other_skills, 1)

totals = FINAL["totals"]
head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
es = EXPLICIT["summary"]

proposed: dict[str, str] = {}
if ROUND4.is_file():
    tree = ast.parse(ROUND4.read_text(encoding="utf-8"))
    proposed = next(ast.literal_eval(node.value) for node in tree.body
                    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "NEW")


def bullets(items, fmt) -> str:
    return "\n".join(fmt(item) for item in items) if items else "- нет"


lines = [
    "# W7.01 — триггерные наборы скиллов: итог измерения",
    "",
    f"Срез: {now}. Модель: `zai/glm-5.3-flash`. Репозиторий: `ai-native-harness`, HEAD `{head}`.",
    "",
    "## 1. Что проверялось",
    "",
    "- 32 скилла; у каждого набор `tests/skills/<id>/trigger-set.json` — положительные запросы и близкие отрицательные.",
    "- Условие прогона: отдельная сессия и отдельный каталог с копией только проверяемого скилла, права только на чтение. "
    "Сработал — модель вызвала инструмент `skill` с этим скиллом; прогон на этом останавливается.",
    "- Правило запроса: доля срабатываний на чистых прогонах ≥ 0,5 для положительного и < 0,5 для отрицательного.",
    "- Измеренная конфигурация описаний — после третьего раунда границ (`6c9ade6`): изменённые наборы прогнаны по 2 раза "
    "на запрос с таймаутом 180 с и до 2 попыток при инфраструктурном сбое. Наборы, чьи описания не менялись, взяты из прежнего "
    "прогона (таймаут 90 с, 1–2 прогона на запрос): в прогоне виден только проверяемый скилл, поэтому его результат от описаний соседей не зависит.",
    "- Инфраструктурный сбой (таймаут, ограничение провайдера, сеть, перезапуск сервера, удалённая вне прогона сессия) прогон не засчитывает; "
    "запрос без чистого прогона отмечен как инфраструктурный сбой, а не как провал или успех.",
    "- Сырые результаты: `docs/processes/w7-01-runs/` (наборы измеренной конфигурации и наборы до третьего раунда).",
    "",
    "## 2. Результат на измеренной конфигурации",
    "",
    f"- Наборов: {totals['sets']}; запросов: {totals['queries']} ({totals['pos']} положительных, {totals['neg']} отрицательных); "
    f"чистых прогонов: {totals['clean_runs']}; инфраструктурных сбоев: {totals['infra']}.",
    f"- Пройдено: {totals['passed']} из {totals['queries']} ({totals['share_passed']:.1%}). Провалено: {totals['failed']} "
    f"(все — ложные срабатывания на отрицательных запросах). Нестабильных: {totals['unstable']}. Без чистого прогона: {totals['unmeasured']}.",
    f"- Наборов без провалов и без запросов без чистого прогона: {totals['clean_sets']} из {totals['sets']}.",
    f"- Из 24 изменённых наборов: провалено {totals['measured_failed']}, без чистого прогона {totals['measured_unmeasured']}.",
    "",
    "| Скилл | Источник | Запросов | Положительных | Отрицательных | Чистых прогонов | Провалено | Нестабильных | Без чистого прогона | Инфра-сбоев | Провалено после 3-го раунда | Провалено до 3-го раунда |",
    "|---|---|---|---|---|---|---|---|---|---|---|---|",
]
for row in FINAL["rows"]:
    lines.append("| `" + row[0] + "` | " + row[1] + " | " + " | ".join(str(x) for x in row[2:]) + " |")
lines += [
    "",
    "### Провалы (ложные срабатывания на отрицательных запросах)",
    "",
    bullets(FINAL["failures"], lambda item: f"- `{item[0]}`: ожидалось срабатывание — {item[1]}, получено {item[2]}: «{item[3]}»"),
    "",
    "### Нестабильные запросы (правило пройдено, но доля срабатываний между 0 и 1)",
    "",
    bullets(FINAL["unstable"], lambda item: f"- `{item[0]}`: ожидалось срабатывание — {item[1]}, {item[2]}: «{item[3]}»"),
    "",
    "### Запросы без чистого прогона (инфраструктурный сбой)",
    "",
    bullets(FINAL["unmeasured"], lambda item: f"- `{item[0]}`: ожидалось срабатывание — {item[1]}: «{item[2]}»"),
    "",
    "## 3. Раунды границ и их эффект",
    "",
    "- Первый раунд (01:41–01:59Z, `261a836`, `c06a1a2`) — 11 скиллов; второй (03:36Z, `745f5bd`) — 7 скиллов; "
    "третий (09:42Z, `6c9ade6`) — 24 скилла. Четвёртый раунд подготовлен, но не применён: описания в HEAD соответствуют измеренным.",
    f"- Изменённые наборы, частота на один чистый прогон. Отрицательные запросы (ложные срабатывания): "
    f"до правок {neg_pre[0]}/{neg_pre[1]} = {pct(neg_pre)} → измеренная конфигурация {neg_fin[0]}/{neg_fin[1]} = {pct(neg_fin)}. "
    f"Положительные запросы (срабатывания): {pos_pre[0]}/{pos_pre[1]} = {pct(pos_pre)} → {pos_fin[0]}/{pos_fin[1]} = {pct(pos_fin)}.",
    f"- Наборы без изменений описаний: ложные срабатывания {neg_un[0]}/{neg_un[1]} = {pct(neg_un)}; срабатывания {pos_un[0]}/{pos_un[1]} = {pct(pos_un)}.",
    f"- По правилу запроса на изменённых наборах: до третьего раунда провалено {totals['pre_failed']} запросов "
    f"(в наборах накопилось разное число прогонов — сравнение по запросам неравноценно), после третьего раунда — {totals['mid_failed']}.",
    "- При двух прогонах на запрос одиночное ложное срабатывание на отрицательном запросе даёт долю 0,5 и не проходит правило; "
    "поэтому число провалов по запросам растёт с уменьшением числа прогонов на запрос, даже когда частота ложных срабатываний падает.",
    "",
    "### Предложение четвёртого раунда (не применено)",
    "",
    "Причины: регрессии относительно состояния до третьего раунда и первые попытки, не сработавшие на части запросов. "
    "Наборы этих скиллов после применения нужно прогнать по два раза.",
    "",
]
for rel, description in proposed.items():
    lines.append(f"- `{Path(rel).parent.name}`: «{description}»")
lines += [
    "",
    "## 4. Явное применение скилла и самостоятельный выбор",
    "",
    f"Файл `docs/processes/triggers/w7-01-explicit-vs-autonomous.json`: {es['measured']} из {es['queries']} запросов измерены "
    "**до третьего раунда границ** (на описаниях второго раунда); на измеренной конфигурации не переизмерено — см. блокер в разделе 6. "
    "В каталоге прогона лежат все скиллы дерева; сравниваются два условия одного и того же запроса — без указания скилла и с указанием «Используй скилл <id>».",
    "",
    f"- Самостоятельный выбор: ожидаемый скилл загружен в {es['autonomous_expected']:.1%} запросов; загружен только другой скилл — "
    f"{es['autonomous_other_only']:.1%}; ни один скилл не загружен — {es['autonomous_none']:.1%}.",
    f"- Явное применение: ожидаемый скилл загружен в {es['explicit_expected']:.1%} запросов; вместе с ним загружались лишние скиллы — "
    f"в {es['explicit_extra_skills']:.1%} запросов.",
    "- Явное применение — отдельное условие: его доля не является показателем качества самостоятельного выбора.",
    "",
    "## 5. Инфраструктурные сбои",
    "",
    f"- Всего инфраструктурных сбоев: {totals['infra']}; запросов без чистого прогона: {totals['unmeasured']}.",
    "- Причины: таймаут 180 с на отрицательных запросах (модель продолжает отвечать, не взяв скилл), перезапуски сервера OpenCode "
    "(07:48Z и 09:30Z), ограничение провайдера по запросам (HTTP 429, код 1302) с 11:30Z и исчерпанный недельный/месячный лимит с 12:01Z.",
    "- Сбой провайдера не засчитывался как успех и не считался провалом поведения.",
    "",
    "## 6. Блокер и что нужно для закрытия",
    "",
    f"- {BLOCKER}",
    "- До сброса лимита модельные прогоны невозможны. Не измерены: наборы `pm-process` (13 запросов) и `pm-report` (10 запросов) "
    "и четыре отдельных запроса (`developer-deploy`, `office-plans`, `office-project`, `office-secrets`).",
    "- После сброса лимита: (1) измерить 27 запросов без чистого прогона; (2) применить четвёртый раунд и прогнать его наборы по два раза; "
    "(3) довести число чистых прогонов до двух; (4) переизмерить сравнение явного применения и самостоятельного выбора; "
    "(5) при необходимости прогнать 8 неизменённых наборов в единых условиях (таймаут 180 с).",
    "",
    "## 7. Вывод",
    "",
    f"- На измеренной конфигурации пройдено {totals['passed']} из {totals['queries']} запросов ({totals['share_passed']:.1%}); "
    f"провалено {totals['failed']}, без чистого прогона {totals['unmeasured']}. W7.01 не закрыта: критерий «положительные и близкие "
    "отрицательные триггеры у всех 32 скиллов» выполнен не полностью, часть запросов не измерена из-за лимита провайдера.",
    "- Условие возобновления: сброс лимита провайдера (по сообщению провайдера — 2026-12-29 19:11:53) либо другой ключ или модель по решению заказчика.",
]
(ROOT / "docs/processes/w7-01-triggers.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("отчёт записан:", ROOT / "docs/processes/w7-01-triggers.md")
print(json.dumps({"totals": totals, "neg": [neg_pre, neg_mid, neg_fin], "pos": [pos_pre, pos_mid, pos_fin],
                  "unchanged": [neg_un, pos_un]}, ensure_ascii=False))
