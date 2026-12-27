#!/usr/bin/env python3
"""Решения по заказу: следующее действие, возможность завершения и допустимые переходы.

Решение вычисляется детерминированно по состоянию и политике. Правила:
  * отменённый и принятый заказ не порождают новых действий;
  * заказ без зафиксированного плана не считается завершённым и не выполняется;
  * устранимое препятствие важнее ожидания: сначала восстановление, затем работа;
  * зависимая задача не попадает в независимую работу;
  * ожидание решения заказчика не завершает заказ и не теряется;
  * принятие возможно только при закрытых обязательных пунктах, отсутствии открытых препятствий,
    активных поручений, ожидающих решений и при подтверждённых критериях приёмки.
"""
from __future__ import annotations

import execution_acceptance
import execution_graph
import execution_limits
import execution_state


def state_view(state: dict) -> dict:
    """Плоская сводка состояния для единого решения о завершённости."""
    items = state.get("items", [])
    return {
        "status": state.get("status"),
        "planReady": bool(state.get("planReady")) and bool(items),
        "mandatoryOpen": [item["id"] for item in items
                          if item.get("mandatory") and item.get("status") not in ("done", "cancelled")],
        "openBlockers": [entry["id"] for entry in state.get("blockers", []) if entry.get("status") == "open"],
        "activeAssignments": [entry["id"] for entry in state.get("assignments", []) if entry.get("status") == "active"],
        "pendingDecisions": [entry["id"] for entry in state.get("decisions", []) if entry.get("status") == "pending"],
    }


def open_blocker_decisions(state: dict, policy: dict) -> list[dict]:
    limits = state.get("limits") if isinstance(state.get("limits"), dict) else {}
    decisions = []
    for blocker in state.get("blockers", []):
        if not isinstance(blocker, dict) or blocker.get("status") != "open":
            continue
        decisions.append(execution_limits.blocker_decision(blocker, policy, limits))
    return decisions


def next_action(state: dict, policy: dict) -> dict:
    """Следующее действие, владелец, независимая работа и предлагаемое состояние заказа."""
    status = state.get("status")
    if status == "cancelled":
        return {"kind": "stop", "action": "заказ отменён: новые действия не выполняются", "owner": "pm",
                "independent": [], "requiresCustomer": False, "finish": False, "status": "cancelled",
                "blockers": []}
    if status == "accepted":
        return {"kind": "stop", "action": "заказ принят: публикация и итоговый отчёт", "owner": "pm",
                "independent": [], "requiresCustomer": False, "finish": True, "status": "accepted",
                "blockers": []}
    items = state.get("items", [])
    if not state.get("planReady") or not items:
        return {"kind": "plan", "action": "зафиксировать план: зарегистрировать обязательные пункты и зависимости",
                "owner": "pm", "independent": [], "requiresCustomer": False, "finish": False,
                "status": "initializing", "blockers": []}
    ready = [item["id"] for item in execution_graph.ready_items(state)]
    decisions = open_blocker_decisions(state, policy)
    fixable = [row for row in decisions if not row["requiresCustomer"] and row["class"] != "external-wait"]
    external = [row for row in decisions if row["class"] == "external-wait"]
    customer = [row for row in decisions if row["requiresCustomer"]]
    pending = [entry["id"] for entry in state.get("decisions", []) if entry.get("status") == "pending"]
    active = [entry["id"] for entry in state.get("assignments", []) if entry.get("status") == "active"]
    requires_customer = bool(customer or pending)
    if fixable:
        first = fixable[0]
        return {"kind": "recover", "owner": first["owner"],
                "action": f"устранить препятствие {first['code']} пункта {first['item']}: {first['action']}",
                "independent": ready, "requiresCustomer": requires_customer, "finish": False,
                "status": "recovering", "blockers": decisions}
    if active:
        return {"kind": "wait-agent", "owner": "pm",
                "action": "дождаться результата поручения: " + ", ".join(active),
                "independent": ready, "requiresCustomer": requires_customer, "finish": False,
                "status": "waiting-agent", "blockers": decisions}
    if external:
        first = external[0]
        return {"kind": "wait-external", "owner": first["owner"],
                "action": f"дождаться внешней операции по пункту {first['item']}: {first['action']}",
                "independent": ready, "requiresCustomer": requires_customer, "finish": False,
                "status": "waiting-external", "blockers": decisions}
    if ready:
        item = next(item for item in items if item["id"] == ready[0])
        return {"kind": "execute", "owner": item.get("owner", "pm"),
                "action": f"выполнить пункт {item['id']}: {item.get('title', item['id'])}",
                "independent": ready[1:], "requiresCustomer": requires_customer, "finish": False,
                "status": "running", "blockers": decisions}
    if customer or pending:
        subject = customer[0] if customer else None
        action = (f"запросить решение заказчика по {subject['code']} пункта {subject['item']}: {subject['action']}"
                  if subject else "запросить решение заказчика по открытым вопросам: " + ", ".join(pending))
        return {"kind": "ask-customer", "owner": "pm", "action": action, "independent": [],
                "requiresCustomer": True, "finish": False, "status": "waiting-customer", "blockers": decisions}
    return {"kind": "accept", "owner": "pm", "action": "проверить приёмку и принять заказ", "independent": [],
            "requiresCustomer": False, "finish": True, "status": "verifying", "blockers": decisions}


def can_finish(state: dict, policy: dict, acceptance_view: dict | None = None) -> dict:
    """Можно ли завершить заказ: единое решение по состоянию и критериям приёмки."""
    view = state_view(state)
    gate = execution_acceptance.order_gate(view, acceptance_view)
    return {"ok": gate["ok"], "problems": gate["problems"], "view": view,
            "blockers": open_blocker_decisions(state, policy)}


def transition_errors(state: dict, target: str, *, basis: str | None = None,
                      acceptance_view: dict | None = None, policy: dict | None = None) -> list[str]:
    """Ошибки перехода между состояниями исполнения заказа."""
    errors: list[str] = []
    current = state.get("status")
    if target not in execution_state.ORDER_STATUSES:
        return [f"неизвестное состояние {target}"]
    if current in execution_state.TERMINAL:
        return [f"заказ в состоянии {current}: переходы не выполняются"]
    if target == "cancelled":
        if not str(basis or "").strip():
            errors.append("отмена заказа требует основания: решения заказчика или его прямого указания")
        return errors
    if current == "initializing" and target not in ("running", "verifying"):
        errors.append(f"из состояния initializing нельзя перейти в {target}")
    if target in ("running", "verifying", "recovering", "waiting-agent", "waiting-external") \
            and not (state.get("planReady") and state.get("items")):
        errors.append("план заказа не зафиксирован: сначала зарегистрировать обязательные пункты")
    if target == "accepted":
        verdict = can_finish(state, policy or {}, acceptance_view)
        if not verdict["ok"]:
            errors.extend(verdict["problems"])
    return errors
