#!/usr/bin/env python3
"""Лимиты исполнения заказа: уровни, попытки по сериям гипотез и состояние исчерпания.

Лимит ограничивает конкретное действие, а не весь заказ: исчерпание попыток по одной причине не означает
остановку работы. Счётчик попыток хранится в состоянии и не обнуляется между сессиями.
"""
from __future__ import annotations

import execution_blockers

LEVELS = ("operation", "hypothesis", "assignment", "stage", "order")


def limits_view(state: dict) -> dict:
    """Сводка лимитов: действующие значения, серии попыток и исчерпанные препятствия."""
    limits = state.get("limits") if isinstance(state.get("limits"), dict) else {}
    rows = []
    exhausted = []
    for blocker in state.get("blockers", []):
        if not isinstance(blocker, dict) or blocker.get("status") != "open":
            continue
        status = execution_blockers.series_status(blocker, limits)
        row = {"blocker": blocker.get("id"), "item": blocker.get("item"), "code": blocker.get("code"), **status}
        rows.append(row)
        if status["exhausted"] and not status["newSeriesAllowed"]:
            exhausted.append(blocker.get("id"))
    return {"limits": dict(limits), "series": rows, "exhausted": exhausted,
            "attemptsPerHypothesis": int(limits.get("attemptsPerHypothesis", 2)),
            "maxHypothesisSeries": int(limits.get("maxHypothesisSeries", 3))}


def blocker_decision(blocker: dict, policy: dict, limits: dict) -> dict:
    """Классификация препятствия с учётом его серий попыток."""
    status = execution_blockers.series_status(blocker, limits)
    decision = execution_blockers.classify(
        blocker.get("code", ""), policy, attempts=status["attempts"], limit=status["limit"],
        exhausted=status["exhausted"], new_series_allowed=status["newSeriesAllowed"])
    decision.update({"blocker": blocker.get("id"), "item": blocker.get("item"),
                     "series": status["series"], "newSeriesAllowed": status["newSeriesAllowed"],
                     "total": status["total"]})
    return decision


def exhausted_blockers(state: dict) -> list[str]:
    return limits_view(state)["exhausted"]
