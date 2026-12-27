#!/usr/bin/env python3
"""Препятствия и политика автономных действий: реестр, классификация, серии попыток.

Политика по умолчанию разрешает обратимые действия внутри заказа и запрещает расходы, production и
необратимые операции. Профиль проекта может только сужать её. Расширение возможно лишь по записанному
решению заказчика с основанием и ссылкой: проектный файл сам по себе полномочий не даёт.

Попытки считаются по паре «пункт + код препятствия» и по серии гипотез. Переименование гипотезы счётчик
не сбрасывает: новая серия открывается только с основанием, а число серий ограничено.
"""
from __future__ import annotations

ZONES = ("auto", "office", "customer")
DEFAULT_POLICY = {
    "startExistingStands": True,
    "startProjectServices": True,
    "prepareIsolatedEnvironment": True,
    "installProjectDependencies": True,
    "publishBranches": True,
    "createPaidResources": False,
    "allowProductionChanges": False,
    "allowIrreversibleOperations": False,
}
# Ключи, которые нельзя включить настройкой проекта: только решением заказчика.
WIDENABLE = ("createPaidResources", "allowProductionChanges", "allowIrreversibleOperations")
BLOCKERS = {
    "stand-offline": {"class": "recoverable", "owner": "developer", "policy": "startExistingStands",
                      "action": "включить существующий стенд и дождаться готовности"},
    "service-not-running": {"class": "recoverable", "owner": "developer", "policy": "startProjectServices",
                            "action": "запустить сервис проекта по профилю и проверить готовность"},
    "environment-not-ready": {"class": "recoverable", "owner": "developer", "policy": "prepareIsolatedEnvironment",
                              "action": "проверить окружение и устранить недостающее в границах заказа"},
    "dependency-missing": {"class": "dependency", "owner": "developer", "policy": "installProjectDependencies",
                           "action": "установить зависимости проекта из lock-файла"},
    "tool-missing": {"class": "dependency", "owner": "developer", "policy": "installProjectDependencies",
                     "action": "подготовить инструмент в окружении задачи; невозможно — вопрос designer"},
    "test-failure": {"class": "implementation", "owner": "developer",
                     "action": "исправить дефект и повторить проверку"},
    "build-failure": {"class": "implementation", "owner": "developer",
                      "action": "исправить сборку и повторить проверку"},
    "publish-failed": {"class": "implementation", "owner": "developer", "policy": "publishBranches",
                       "action": "сверить состояние ветки и повторить публикацию"},
    "spec-contradiction": {"class": "design", "owner": "designer", "zone": "office",
                           "action": "передать вопрос designer: противоречие спецификации"},
    "design-outdated": {"class": "design", "owner": "designer", "zone": "office",
                        "action": "обновить решение designer и пересмотреть затронутые задачи"},
    "harness-defect": {"class": "office", "owner": "methodologist", "zone": "office",
                       "action": "поручить methodologist исправить инструкцию или инструмент"},
    "office-tool-unavailable": {"class": "office", "owner": "meta", "zone": "office",
                                "action": "поручить meta восстановить инструмент офиса"},
    "panel-unavailable": {"class": "accounting", "owner": "pm", "zone": "auto",
                          "action": "вести план текстом с пометкой недоступности панели"},
    "external-wait": {"class": "external-wait", "owner": "pm", "zone": "auto",
                      "action": "дождаться события и продолжить независимую работу"},
    "secret-missing": {"class": "authorization", "owner": "pm", "zone": "customer",
                       "action": "запросить секрет через office-secrets; нет — вопрос заказчику"},
    "permission-missing": {"class": "authorization", "owner": "pm", "zone": "customer",
                           "action": "запросить у заказчика право на действие"},
    "paid-resource": {"class": "business", "owner": "pm", "policy": "createPaidResources",
                      "action": "согласовать расходы с заказчиком"},
    "irreversible-operation": {"class": "authorization", "owner": "pm", "policy": "allowIrreversibleOperations",
                               "action": "получить явное разрешение заказчика на операцию"},
    "production-change": {"class": "authorization", "owner": "pm", "policy": "allowProductionChanges",
                          "action": "согласовать изменение production с заказчиком"},
    "scope-change": {"class": "business", "owner": "pm", "zone": "customer",
                     "action": "согласовать изменение цели или объёма"},
    "limit-exhausted": {"class": "exhausted", "owner": "pm", "zone": "customer",
                        "action": "предъявить доказательства и согласовать лимит"},
}
UNCLASSIFIED = {"class": "unclassified", "owner": "pm", "zone": "office",
                "action": "определить владельца и способ устранения; заказ не останавливать"}


def load_policy(profile_autonomy: object, grants: object = None) -> tuple[dict, list[str]]:
    """Действующая политика: значения по умолчанию, сужение профилем и решения заказчика.

    Профиль может только запрещать. Ключи из `WIDENABLE` включаются лишь решением заказчика, у которого
    есть основание и ссылка на источник.
    """
    policy = dict(DEFAULT_POLICY)
    notes: list[str] = []
    if isinstance(profile_autonomy, dict):
        for key, value in profile_autonomy.items():
            if key not in DEFAULT_POLICY:
                notes.append(f"неизвестный ключ политики: {key}")
            elif not isinstance(value, bool):
                notes.append(f"значение {key} не логическое: оставлено по умолчанию")
            elif value and not DEFAULT_POLICY[key]:
                notes.append(f"профиль не расширяет полномочия: {key} остаётся запрещённым")
            else:
                policy[key] = value
        notes.append("политика уточнена профилем проекта")
    else:
        notes.append("раздел autonomy отсутствует: действуют значения по умолчанию")
    for grant in grants if isinstance(grants, list) else []:
        if not isinstance(grant, dict):
            continue
        operation = grant.get("operation")
        if operation not in WIDENABLE:
            notes.append(f"разрешение {operation} не относится к расширяемым полномочиям")
            continue
        if not str(grant.get("basis") or "").strip() or not str(grant.get("ref") or "").strip():
            notes.append(f"разрешение {operation} без основания и ссылки не действует")
            continue
        if str(grant.get("scope") or "").strip() == "":
            notes.append(f"разрешение {operation} без области действия не действует")
            continue
        policy[operation] = True
        notes.append(f"разрешение заказчика действует: {operation} ({grant.get('scope')})")
    return policy, notes


def series_of(blocker: dict) -> list[dict]:
    value = blocker.get("series")
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def current_series(blocker: dict) -> dict | None:
    rows = series_of(blocker)
    return rows[-1] if rows else None


def attempts_total(blocker: dict) -> int:
    return sum(int(row.get("attempts", 0)) for row in series_of(blocker))


def series_status(blocker: dict, limits: dict) -> dict:
    """Состояние попыток: текущая серия, исчерпание и возможность открыть новую серию."""
    limit = int(limits.get("attemptsPerHypothesis", 2))
    max_series = int(limits.get("maxHypothesisSeries", 3))
    rows = series_of(blocker)
    last = rows[-1] if rows else None
    attempts = int(last.get("attempts", 0)) if last else 0
    exhausted = attempts >= limit
    new_allowed = len(rows) < max_series
    return {"attempts": attempts, "limit": limit, "series": len(rows), "maxSeries": max_series,
            "exhausted": exhausted, "newSeriesAllowed": new_allowed, "total": attempts_total(blocker)}


def classify(code: str, policy: dict, *, attempts: int = 0, limit: int = 2,
             exhausted: bool = False, new_series_allowed: bool = True) -> dict:
    """Решение по препятствию: класс, владелец, зона, действие и необходимость заказчика."""
    entry = BLOCKERS.get(code)
    if entry is None:
        return {"code": code, "known": False, "class": UNCLASSIFIED["class"], "owner": UNCLASSIFIED["owner"],
                "zone": UNCLASSIFIED["zone"], "action": UNCLASSIFIED["action"], "policy": None,
                "attempts": attempts, "exhausted": exhausted, "requiresCustomer": False}
    zone = entry.get("zone")
    policy_key = entry.get("policy")
    if policy_key is not None:
        zone = "auto" if policy.get(policy_key, DEFAULT_POLICY[policy_key]) else "customer"
    action = entry["action"]
    if exhausted:
        if new_series_allowed:
            action = (f"попытки по гипотезе исчерпаны ({attempts} из {limit}): "
                      "сменить причину и записать основание новой серии")
        else:
            zone = "customer"
            action = "серии гипотез исчерпаны: предъявить доказательства и согласовать лимит"
    return {"code": code, "known": True, "class": entry["class"], "owner": entry["owner"], "zone": zone,
            "action": action, "policy": policy_key, "attempts": attempts, "exhausted": exhausted,
            "requiresCustomer": zone == "customer"}
