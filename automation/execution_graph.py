#!/usr/bin/env python3
"""Граф задач заказа: зависимости, циклы, готовые к работе и заблокированные пункты.

Модуль работает с плоскими данными состояния и ничего не читает и не пишет: его используют проверка
состояния и вычисление следующего действия.
"""
from __future__ import annotations

TERMINAL_ITEM = ("done", "cancelled")


def item_map(items: list[dict]) -> dict[str, dict]:
    return {item["id"]: item for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)}


def dependencies(item: dict) -> list[str]:
    value = item.get("dependsOn")
    return [name for name in value if isinstance(name, str)] if isinstance(value, list) else []


def cycles(items: list[dict]) -> list[list[str]]:
    """Циклы зависимостей: список замкнутых цепочек идентификаторов."""
    graph = {name: dependencies(item) for name, item in item_map(items).items()}
    found: list[list[str]] = []
    state: dict[str, int] = {}

    def walk(node: str, path: list[str]) -> None:
        state[node] = 1
        for neighbour in graph.get(node, []):
            if neighbour not in graph:
                continue
            if state.get(neighbour) == 1:
                start = path.index(neighbour) if neighbour in path else 0
                found.append(path[start:] + [neighbour])
            elif state.get(neighbour) is None:
                walk(neighbour, path + [neighbour])
        state[node] = 2

    for name in graph:
        if state.get(name) is None:
            walk(name, [name])
    return found


def unmet_dependencies(items: list[dict], item: dict) -> list[str]:
    """Зависимости пункта, которые ещё не закрыты."""
    known = item_map(items)
    unmet = []
    for name in dependencies(item):
        dependency = known.get(name)
        if dependency is None or dependency.get("status") not in TERMINAL_ITEM:
            unmet.append(name)
    return unmet


def open_blockers(state: dict, item_id: str) -> list[dict]:
    return [entry for entry in state.get("blockers", [])
            if entry.get("item") == item_id and entry.get("status") == "open"]


def active_assignment(state: dict, item_id: str) -> dict | None:
    for entry in state.get("assignments", []):
        if entry.get("item") == item_id and entry.get("status") == "active":
            return entry
    return None


def ready_items(state: dict) -> list[dict]:
    """Пункты, которые можно выполнять сейчас: открыты, без препятствий и с закрытыми зависимостями."""
    items = state.get("items", [])
    ready = []
    for item in items:
        if item.get("status") != "open":
            continue
        if open_blockers(state, item["id"]) or active_assignment(state, item["id"]):
            continue
        if unmet_dependencies(items, item):
            continue
        ready.append(item)
    return ready


def waiting_items(state: dict) -> list[dict]:
    """Пункты, которые ждут зависимостей, исполнителя или препятствия."""
    items = state.get("items", [])
    waiting = []
    for item in items:
        if item.get("status") not in ("open", "in-progress", "blocked"):
            continue
        reasons = []
        if unmet_dependencies(items, item):
            reasons.append("зависимости: " + ", ".join(unmet_dependencies(items, item)))
        if open_blockers(state, item["id"]):
            reasons.append("препятствия: " + ", ".join(entry["code"] for entry in open_blockers(state, item["id"])))
        if active_assignment(state, item["id"]):
            reasons.append("поручение: " + str(active_assignment(state, item["id"])["id"]))
        if reasons:
            waiting.append({"id": item["id"], "reasons": reasons})
    return waiting


def dependents(items: list[dict], item_id: str) -> list[str]:
    return [item["id"] for item in items if item_id in dependencies(item)]
