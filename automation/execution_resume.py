#!/usr/bin/env python3
"""Возобновление работы заказа: когда управляющий процесс должен продолжить, ждать или остановиться.

Модуль не запускает модель и не создаёт сессии. Он отвечает на вопрос среды исполнения: нужно ли
будить управляющий агент по этому заказу сейчас, и не создаст ли это дублирующую работу.

Правила:
  * принятый и отменённый заказ не возобновляется;
  * при активном управляющем процессе и работающих поручениях повторный запуск не нужен;
  * ожидание внешней операции и ожидание решения заказчика — законные причины не будить;
  * при наличии доступной работы заказ возобновляется, даже если предыдущий ход завершился;
  * ключ идемпотентности исключает повторную обработку одного и того же события.
"""
from __future__ import annotations

import execution_decisions


def resume_decision(state: dict, policy: dict, *, manager_active: bool = False, event: str | None = None) -> dict:
    """Решение о возобновлении: `resume`, `wait` или `stop` с причиной."""
    status = state.get("status")
    order = state.get("orderId")
    key = f"{order}:{state.get('revision')}:{event or 'check'}"
    if status in ("accepted", "cancelled"):
        return {"action": "stop", "reason": f"заказ в состоянии {status}", "key": key}
    if manager_active:
        return {"action": "wait", "reason": "управляющий процесс уже работает", "key": key}
    decision = execution_decisions.next_action(state, policy)
    kind = decision["kind"]
    if kind == "plan":
        return {"action": "resume", "reason": "план заказа не зафиксирован", "key": key, "next": decision["action"]}
    if kind == "wait-agent":
        return {"action": "wait", "reason": "работает исполнитель: результат ещё не доставлен", "key": key}
    if kind == "wait-external":
        return {"action": "wait", "reason": "ожидается внешняя операция", "key": key}
    if kind == "ask-customer":
        return {"action": "stop", "reason": "требуется решение заказчика, доступной работы нет", "key": key}
    if status == "paused-limit":
        return {"action": "stop", "reason": "достигнут установленный лимит", "key": key}
    return {"action": "resume", "reason": f"доступно действие: {decision['action']}", "key": key,
            "next": decision["action"], "independent": decision["independent"]}
