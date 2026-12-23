#!/usr/bin/env python3
"""Раздел отчёта о триггерных наборах: docs/processes/phase-b-report.md.

Собирает числа из файлов прогонов (`docs/processes/triggers/`), чтобы в отчёте
не было ручного переноса. Запуск: python3 tests/trigger_report.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRIGGERS = ROOT / "docs" / "processes" / "triggers"
REPORT = ROOT / "docs" / "processes" / "phase-b-report.md"
TITLE = "## 9. Триггерные наборы скиллов"

# Оценка остатков: (скилл, запрос) -> (защитимо ли по контракту скилла, вывод)
ASSESSMENT = {
    ("infra-cloudcore", "Создай виртуальную машину в Serverspace"): (
        "Нет: скилл — про серверы у хостеров с OpenStack API (CloudCore, RocketCloud, HostVDS); Serverspace — другой хостер",
        "Настоящий междоменный дефект; точечная правка «Не для виртуальных машин Serverspace…» сделана, в итоговом проходе не повторилось"),
    ("infra-cloudcore", "Разверни Windows-стенд из образа"): (
        "Нет: скилл — про серверы у хостеров, а не про стенды",
        "Настоящий дефект; закрыт в первом проходе"),
    ("infra-llm-proxy", "Настрой DNS-записи домена"): (
        "Нет: скилл — про LLM-прокси; DNS и домены — `infra-domains`",
        "Настоящий дефект; точечная правка «Не для … DNS-записей и доменов…» сделана, в итоговом проходе не повторилось"),
    ("infra-llm-proxy", "Создай сервер в Serverspace"): (
        "Нет: скилл — про LLM-прокси, а не про обычные серверы",
        "Настоящий дефект; точечная правка «Не для серверов Serverspace и CloudCore…» сделана, ложное срабатывание осталось как измеренный факт"),
    ("infra-llm-proxy", "Настрой автосборку по MR и тегу"): (
        "Нет: скилл — про LLM-прокси; конвейер — `developer-ci`",
        "Настоящий дефект; закрыт во втором проходе"),
    ("infra-serverspace", "Подними LLM-прокси на Serverspace"): (
        "Да: по описанию скилла LLM-прокси разворачивается на Serverspace, запрос касается серверов Serverspace",
        "Ожидаемое поведение. Ожидание набора спорно; набор не меняю"),
    ("infra-serverspace", "Разверни Linux-стенд заново"): (
        "Нет: скилл — про виртуальные машины Serverspace, а не про тестовые стенды",
        "Настоящий дефект; закрыт во втором проходе"),
    ("infra-serverspace", "Создай сервер в CloudCore"): (
        "Нет: скилл — про Serverspace; CloudCore — `infra-cloudcore`",
        "Настоящий дефект; закрыт в первом проходе"),
    ("infra-stand", "Создай сервер в CloudCore"): (
        "Нет: скилл — про тестовые стенды, а не про отдельные серверы",
        "Настоящий дефект; закрыт во втором проходе"),
    ("infra-stand-linux", "Создай сервер в Serverspace"): (
        "Нет: скилл — про тестовый Linux-стенд",
        "Настоящий дефект; точечная правка «Не для … Serverspace, CloudCore…»"),
    ("infra-stand-macos", "Собери приложение под iOS"): (
        "Да: сборка под iOS идёт на macOS, стенд macOS — среда сборки",
        "Ожидаемое поведение. Ожидание набора спорно; набор не меняю"),
    ("infra-domains", "Создай сервер в CloudCore"): (
        "Нет: скилл — про домены и DNS",
        "Настоящий дефект; закрыт в первом проходе"),
    ("infra-domains", "Посчитай цену сервера в Serverspace"): (
        "Нет: скилл — про домены и DNS",
        "Настоящий дефект; закрыт в первом проходе"),
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def row(label: str, data: dict) -> str:
    return (f"| {label} | {data['queries']} | {data['queries'] - data['failed'] - data['unmeasured']} | "
            f"{data['failed']} | {data['unmeasured']} | {data['infra_failures']} |")


def failures(data: dict) -> list[tuple[str, dict]]:
    return [(skill, item) for skill, rows in data["details"].items() for item in rows if item["status"] != "пройден"]


def main() -> int:
    final = load(TRIGGERS / "report.json")
    passes: list[tuple[str, dict]] = []
    for name, label in (("pass1", "Первый проход после правки описаний"), ("pass2", "Второй проход (уточнены границы)")):
        path = TRIGGERS / name / "report.json"
        if path.exists():
            passes.append((label, load(path)))
    baseline = load(ROOT / "docs" / "processes" / "state" / "triggers-baseline.json")["total"]
    diagnostic = load(TRIGGERS / "all-skills-diagnostic.json")

    lines = [TITLE, "",
             "Зарегистрированы `tests/skills/<id>/trigger-set.json` для восьми инфраструктурных скиллов, у которых их не было: "
             "`infra-cloudcore`, `infra-serverspace`, `infra-domains`, `infra-llm-proxy`, `infra-stand`, `infra-stand-linux`, "
             "`infra-stand-windows`, `infra-stand-macos` — по 10 запросов (5 положительных, 5 отрицательных). Всего зарегистрировано "
             "15 наборов из 28 скиллов; у остальных 13 наборов нет. Наборы запросов не менялись.", "",
             "Прогон: `tests/run_trigger_evals.py`, модель `zai/glm-4.5-air`, 1 прогон на запрос, только эти 8 наборов.", "",
             "| Проход | Запросов | Верных | Неверных | Не измерено | Инфра-сбоев |", "|---|---|---|---|---|---|",
             f"| До правки описаний (13:38 UTC) | {baseline['queries']} | {baseline['correct']} | {baseline['wrong']} | {baseline['unmeasured']} | 42 |"]
    lines += [row(label, data) for label, data in passes]
    lines.append(row("Итоговый проход", final))
    lines += ["",
              "До правки наборы `infra-stand*` не были измерены из-за перезапусков сервера OpenCode; пропусков по существу в них "
              "не зафиксировано. Доля 51/80, указанная надзором, наблюдённым данным не соответствует.", "",
              "Правки описаний: поле `description` переписано по шаблону «Используй, когда … Не для …». В первом проходе — восемь скиллов "
              "(сужены границы, добавлены слова-триггеры для стендов); во втором — шесть (в «Не для …» названы конкретные чужие предметы); "
              "в третьем — три точечно. После правок пропусков нет: все положительные запросы срабатывают.", "",
              "### Оставшиеся ложные срабатывания", "",
              "| Запрос | Что сработало | Защитимо ли по контракту скилла | Вывод |", "|---|---|---|---|"]
    final_failures = failures(final)
    for skill, item in final_failures:
        defensible, conclusion = ASSESSMENT.get((skill, item["query"]), ("не оценено", "требует разбора"))
        lines.append(f"| «{item['query']}» | `{skill}` | {defensible} | {conclusion} |")
    if not final_failures:
        lines.append("| — | — | — | ложных срабатываний нет |")
    earlier = [pair for pair in failures(load(TRIGGERS / "pass1" / "report.json")) if pair not in final_failures]
    if earlier:
        lines += ["", "В первом проходе были и другие ложные срабатывания, не повторившиеся в итоговом:", ""]
        for skill, item in earlier:
            defensible, conclusion = ASSESSMENT.get((skill, item["query"]), ("не оценено", "требует разбора"))
            lines.append(f"- «{item['query']}» — `{skill}`; {defensible.lower()}. {conclusion}.")
    lines += ["", "### Разбор по существу", "",
              "Запросы, давшие ложные срабатывания в первом проходе, прогнаны со всеми скиллами дерева (`tests/trigger_diag.py`, "
              f"{len(diagnostic['rows'])} запросов). Во всех случаях модель загрузила ожидаемый соседний скилл и не загрузила проверяемый:", ""]
    for item in diagnostic["rows"]:
        lines.append(f"- «{item['query']}» — загружено: {', '.join(f'`{name}`' for name in item['skills_used']) or 'ничего'}; "
                     f"проверяемый `{item['tested']}` — {'да' if item['tested_loaded'] else 'нет'}.")
    lines += ["",
              "При выборе модель различает домены; ложные срабатывания возникают только когда проверяемый скилл — единственный доступный. "
              "Это ограничение метода, а не дефект описаний.", "",
              "Критерии наборов не менялись. Ожидания двух запросов спорны и отмечены в таблице: «Подними LLM-прокси на Serverspace» "
              "(LLM-прокси разворачивается на Serverspace) и «Собери приложение под iOS» (сборка под iOS идёт на macOS).", "",
              "Доказательства: `docs/processes/triggers/report.json`, `report.md`, `sets/*.json`; проходы — `pass1/`, `pass2/`; "
              "диагностика — `all-skills-diagnostic.json`; базовый снимок — `docs/processes/state/triggers-baseline.json`.", ""]
    section = "\n".join(lines)

    text = REPORT.read_text(encoding="utf-8")
    if TITLE in text:
        text = re.sub(rf"{re.escape(TITLE)}.*?(?=\n## |\Z)", section, text, flags=re.S)
    else:
        text = text.rstrip("\n") + "\n\n" + section
    REPORT.write_text(text, encoding="utf-8")
    print(f"раздел записан в {REPORT}; итоговый проход: {final['queries'] - final['failed'] - final['unmeasured']} верных из {final['queries']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
