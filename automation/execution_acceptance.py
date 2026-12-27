#!/usr/bin/env python3
"""Единая проверка приёмки заказа: критерии, вердикты, доказательства и итоговое решение.

Модуль — единственный источник правил приёмки для `office-sdd` и `office-autonomy`: обе стороны вызывают
одни и те же функции, поэтому расхождение между механизмами приёмки невозможно.

Правила:
  * критерий объявлен, если его идентификатор есть в заполненном документе заказа;
  * критерий, найденный только в незаполненном документе, не исчезает молча, а попадает в `undeclared`;
  * вердикт читается из строки таблицы отчёта; строка с плейсхолдером вердиктом не считается;
  * противоречивые вердикты по одному критерию — ошибка, а не «первый найденный»;
  * доказательство — непустая ссылка после вердикта; прочерки и заглушки доказательством не являются;
  * локальный файл доказательства проверяется на существование, но его существование не доказывает
    выполнение проверки — содержание оценивает человек или исполнитель.
"""
from __future__ import annotations

import re
from pathlib import Path

VERDICTS = ("PASS", "FAIL", "UNVERIFIED")
CRITERION_ID_RE = re.compile(r"\b(?:FR|AC)-\d{3}\b")
AC_ID_RE = re.compile(r"\bAC-\d{3}\b")
PLACEHOLDER_RE = re.compile(r"<[^>\n]{2,}>")
# Значения, которые не являются доказательством.
NOT_EVIDENCE = {"", "-", "—", "–", "нет", "n/a", "na", "none", "todo", "tbd", "не проверялось",
                "не выполнялось", "неизвестно", "ожидается"}
REFERENCE_PREFIXES = ("http://", "https://", "mr", "commit", "sha", "журнал", "вывод", "ссылка")
CRITERIA_SOURCES = ("proposal.md", "specs.md", "intent.md")


def filled(text: str) -> bool:
    """Заполнен ли документ: в нём не осталось плейсхолдеров шаблона."""
    return bool(text.strip()) and not PLACEHOLDER_RE.search(text)


def declared_criteria(documents: dict[str, str]) -> dict:
    """Критерии приёмки из документов заказа.

    `declared` — идентификаторы из заполненных документов; `undeclared` — идентификаторы, которые
    встречаются только в незаполненных документах: их нельзя потерять при приёмке.
    """
    declared: set[str] = set()
    unfilled: set[str] = set()
    for name in CRITERIA_SOURCES:
        text = documents.get(name)
        if not isinstance(text, str) or not text.strip():
            continue
        found = set(AC_ID_RE.findall(text))
        if filled(text):
            declared |= found
        else:
            unfilled |= found
    return {"declared": sorted(declared), "undeclared": sorted(unfilled - declared)}


def evidence_view(cell: str, base_dir: Path | None = None) -> dict:
    """Разбор доказательства: ссылка, вид и наличие локального файла."""
    value = cell.strip()
    if value.lower() in NOT_EVIDENCE or PLACEHOLDER_RE.search(value):
        return {"ref": value, "kind": "empty", "exists": None}
    lowered = value.lower()
    if lowered.startswith(REFERENCE_PREFIXES):
        return {"ref": value, "kind": "reference", "exists": None}
    if base_dir is not None and ("/" in value or "." in value):
        candidate = (base_dir / value.split()[0]).resolve()
        try:
            candidate.relative_to(base_dir.resolve())
            inside = True
        except ValueError:
            inside = False
        if inside:
            return {"ref": value, "kind": "file", "exists": candidate.exists()}
        return {"ref": value, "kind": "reference", "exists": None}
    return {"ref": value, "kind": "reference", "exists": None}


def parse_verdicts(text: str, base_dir: Path | None = None) -> dict:
    """Вердикты из таблицы отчёта.

    Возвращает строки по идентификаторам, противоречия, дубликаты и строки без доказательства.
    """
    rows: dict[str, dict] = {}
    conflicts: list[dict] = []
    duplicates: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped.startswith("|") or PLACEHOLDER_RE.search(stripped):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        index = next((position for position, cell in enumerate(cells) if cell in VERDICTS), None)
        if index is None:
            continue
        verdict = cells[index]
        tail = " ".join(cell for cell in cells[index + 1:] if cell)
        evidence = evidence_view(tail, base_dir)
        for ident in sorted(set(CRITERION_ID_RE.findall(stripped))):
            entry = {"verdict": verdict, "evidence": evidence, "line": number}
            previous = rows.get(ident)
            if previous is None:
                rows[ident] = entry
                continue
            # Противоречия и дубликаты считаются по критериям приёмки: одно требование может
            # встречаться в строках нескольких критериев.
            if not ident.startswith("AC-"):
                continue
            if previous["verdict"] != verdict:
                conflicts.append({"id": ident, "verdicts": sorted({previous["verdict"], verdict}),
                                  "lines": sorted({previous["line"], number})})
            else:
                duplicates.append(ident)
    return {"rows": rows, "conflicts": conflicts, "duplicates": sorted(set(duplicates))}


def acceptance(documents: dict[str, str], report_text: str, base_dir: Path | None = None) -> dict:
    """Приёмка по критериям: что объявлено, что подтверждено и что мешает принять заказ."""
    declared = declared_criteria(documents)
    parsed = parse_verdicts(report_text, base_dir)
    criteria = []
    for ident in declared["declared"]:
        row = parsed["rows"].get(ident)
        verdict = row["verdict"] if row else "MISSING"
        evidence = row["evidence"] if row else {"ref": "", "kind": "empty", "exists": None}
        confirmed = (verdict == "PASS" and evidence["kind"] != "empty"
                     and evidence["exists"] is not False)
        criteria.append({"id": ident, "verdict": verdict, "evidence": evidence, "confirmed": confirmed})
    opened = [item for item in criteria if not item["confirmed"]]
    problems: list[str] = []
    if not declared["declared"]:
        problems.append("критерии приёмки не объявлены в заполненных документах заказа")
    if declared["undeclared"]:
        problems.append("критерии есть только в незаполненных документах: " + ", ".join(declared["undeclared"]))
    if not filled(report_text or ""):
        problems.append("отчёт заказа не заполнен")
    for conflict in parsed["conflicts"]:
        problems.append(f"противоречивые вердикты {conflict['id']}: {' и '.join(conflict['verdicts'])}")
    for ident in parsed["duplicates"]:
        problems.append(f"дублирующиеся строки вердикта {ident}")
    for item in opened:
        detail = item["verdict"] if item["verdict"] != "MISSING" else "нет вердикта"
        if item["verdict"] == "PASS" and item["evidence"]["kind"] == "empty":
            detail = "PASS без доказательства"
        elif item["verdict"] == "PASS" and item["evidence"]["exists"] is False:
            detail = "PASS: файл доказательства не найден"
        problems.append(f"открыт критерий {item['id']}: {detail}")
    complete = not problems
    return {"declared": declared["declared"], "undeclared": declared["undeclared"], "criteria": criteria,
            "open": opened, "conflicts": parsed["conflicts"], "duplicates": parsed["duplicates"],
            "problems": problems, "complete": complete, "report": filled(report_text or "")}


def describe_open(items: list[dict]) -> str:
    """Открытые критерии одной строкой."""
    parts = []
    for item in items:
        detail = item["verdict"] if item["verdict"] != "MISSING" else "нет вердикта"
        if item["verdict"] == "PASS" and item["evidence"]["kind"] == "empty":
            detail = "PASS без доказательства"
        elif item["verdict"] == "PASS" and item["evidence"]["exists"] is False:
            detail = "PASS: доказательство не найдено"
        parts.append(f"{item['id']}={detail}")
    return ", ".join(parts)


def order_gate(state_view: dict, acceptance_view: dict | None = None) -> dict:
    """Единое решение о завершённости заказа: состояние исполнения плюс критерии приёмки.

    `state_view` — плоская сводка состояния исполнения: `mandatoryOpen`, `openBlockers`,
    `activeAssignments`, `pendingDecisions`, `planReady`, `status`.
    """
    problems: list[str] = []
    status = state_view.get("status")
    if status in ("cancelled",):
        problems.append("заказ отменён: завершение невозможно")
    if not state_view.get("planReady"):
        problems.append("план заказа не зафиксирован: обязательные пункты не определены")
    for item in state_view.get("mandatoryOpen", []):
        problems.append(f"незакрытый обязательный пункт {item}")
    for item in state_view.get("openBlockers", []):
        problems.append(f"открытое препятствие {item}")
    for item in state_view.get("activeAssignments", []):
        problems.append(f"активное поручение {item}")
    for item in state_view.get("pendingDecisions", []):
        problems.append(f"ожидается решение заказчика {item}")
    if acceptance_view is not None:
        for problem in acceptance_view.get("problems", []):
            problems.append(problem)
    return {"ok": not problems, "problems": problems}
