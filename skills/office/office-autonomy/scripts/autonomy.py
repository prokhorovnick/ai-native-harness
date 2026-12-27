#!/usr/bin/env python3
"""Автономное ведение заказа: политика решений, препятствия, состояние исполнения и возобновление.

Операции:
    policy show        — действующая политика автономных действий;
    blocker classify   — класс препятствия, владелец, действие и зона решения;
    state init         — создать состояние исполнения заказа;
    state validate     — проверить структуру, ссылки и зависимости состояния;
    state show         — показать состояние, пункты, препятствия и поручения;
    state update       — зафиксировать пункт, препятствие, попытку, поручение, решение или разрешение;
    state next         — определить следующее действие и независимую работу;
    state ready        — показать готовые к работе и ожидающие пункты;
    state can-finish   — единое решение о завершённости заказа;
    state transition   — сменить состояние исполнения с проверкой правил;
    state checkpoint   — сохранить контрольную точку состояния;
    state recover      — восстановить состояние из последней корректной контрольной точки;
    resume check       — нужно ли возобновлять работу по заказу.

Скрипт не выполняет работу исполнителей и не обращается к сети: он считает решения и хранит состояние.
Логика вынесена в `automation/execution_*.py`, чтобы ею пользовались и другие скиллы.

Использование:
    python3 office-autonomy/scripts/autonomy.py policy show --root .
    python3 office-autonomy/scripts/autonomy.py blocker classify --code stand-offline
    python3 office-autonomy/scripts/autonomy.py state init --state .harness/autonomy/order/state.json --order <id> --task-id T-1 --apply
    python3 office-autonomy/scripts/autonomy.py state update --state <файл> --item S2 --item-status blocked --blocker stand-offline --attempt --task-id T-2 --apply
    python3 office-autonomy/scripts/autonomy.py state next --state <файл>
    python3 office-autonomy/scripts/autonomy.py state can-finish --state <файл> --order-dir <каталог заказа>
    python3 office-autonomy/scripts/autonomy.py state transition --state <файл> --to accepted --order-dir <каталог заказа> --task-id T-9 --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli  # noqa: E402

import execution_acceptance  # noqa: E402
import execution_blockers  # noqa: E402
import execution_decisions  # noqa: E402
import execution_graph  # noqa: E402
import execution_limits  # noqa: E402
import execution_resume  # noqa: E402
import execution_state  # noqa: E402
from execution_state import StateError  # noqa: E402

DEFAULT_STATE = ".harness/autonomy/order/state.json"


# --- вспомогательное ---

def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def profile_autonomy(root: Path) -> tuple[object, list[str]]:
    notes: list[str] = []
    path = root / ".harness" / "project.json"
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ["профиль проекта отсутствует: действуют значения по умолчанию"]
    except (OSError, json.JSONDecodeError) as error:
        return None, [f"профиль проекта не прочитан ({error}): действуют значения по умолчанию"]
    if not isinstance(profile, dict):
        return None, ["профиль проекта не объект: действуют значения по умолчанию"]
    stands = profile.get("ci", {}).get("maxActiveStands") if isinstance(profile.get("ci"), dict) else None
    if stands is not None:
        notes.append(f"предел одновременно активных стендов: {stands}")
    return profile.get("autonomy"), notes


def policy_of(op, state: dict | None = None) -> tuple[dict, list[str]]:
    autonomy, notes = profile_autonomy(op.root)
    grants = state.get("grants") if isinstance(state, dict) else None
    policy, policy_notes = execution_blockers.load_policy(autonomy, grants)
    return policy, notes + policy_notes


def load_state(op, args) -> dict | None:
    try:
        return execution_state.load(args.state)
    except StateError as error:
        op.blocker("state-invalid", str(error), "проверить: `autonomy.py state validate`; восстановить: `state recover`")
        op.guard()
        return None


def order_dir_of(op, args, state: dict) -> Path | None:
    value = args.order_dir or (state.get("artifacts") or {}).get("orderDir")
    if not value:
        return None
    candidate = Path(value)
    return candidate if candidate.is_absolute() else (op.root / candidate)


def acceptance_of(op, args, state: dict) -> dict | None:
    directory = order_dir_of(op, args, state)
    if directory is None or not directory.is_dir():
        return None
    documents = {name: read_text(directory / name) for name in execution_acceptance.CRITERIA_SOURCES}
    report = read_text(directory / "report.md")
    return execution_acceptance.acceptance(documents, report, base_dir=directory)


def find_item(state: dict, item_id: str) -> dict | None:
    for item in state["items"]:
        if item.get("id") == item_id:
            return item
    return None


def open_blockers_of(state: dict, item_id: str) -> list[dict]:
    return [entry for entry in state["blockers"] if entry.get("item") == item_id and entry.get("status") == "open"]


def next_blocker_id(state: dict) -> str:
    numbers = [int(entry["id"].split("-", 1)[1]) for entry in state["blockers"]
               if isinstance(entry.get("id"), str) and entry["id"].startswith("B-") and entry["id"][2:].isdigit()]
    return f"B-{(max(numbers) + 1) if numbers else 1:03d}"


def split_ids(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.replace(";", ",").split(",") if part.strip()]


# --- политика и препятствия ---

def op_policy_show(op, args) -> None:
    state = None
    if args.state and Path(args.state).is_file():
        try:
            state = execution_state.load(args.state)
        except StateError:
            state = None
    policy, notes = policy_of(op, state)
    op.check("policy", True, "политика определена")
    for key in execution_blockers.DEFAULT_POLICY:
        op.note(f"policy:{key}", "info", "разрешено" if policy[key] else "запрещено без решения заказчика")
    for note in notes:
        op.note("source", "info", note)


def op_blocker_classify(op, args) -> None:
    state = None
    if args.state and Path(args.state).is_file():
        try:
            state = execution_state.load(args.state)
        except StateError:
            state = None
    policy, _ = policy_of(op, state)
    attempts, limit = args.attempts, args.limit
    exhausted, new_allowed = args.attempts >= args.limit, True
    if state is not None:
        for entry in state["blockers"]:
            if entry.get("code") == args.code and entry.get("status") == "open":
                status = execution_blockers.series_status(entry, state["limits"])
                attempts, limit = status["attempts"], status["limit"]
                exhausted, new_allowed = status["exhausted"], status["newSeriesAllowed"]
                break
    decision = execution_blockers.classify(args.code, policy, attempts=attempts, limit=limit,
                                           exhausted=exhausted, new_series_allowed=new_allowed)
    op.check("classified", True, f"{decision['code']}: {decision['class']}")
    op.note("registry", "info" if decision["known"] else "blocked",
            "код есть в реестре" if decision["known"] else "кода нет в реестре: владельца назначает PM")
    op.note("owner", "info", decision["owner"])
    op.note("zone", "info", decision["zone"])
    op.note("action", "info", decision["action"])
    op.note("requires-customer", "info", "да" if decision["requiresCustomer"] else "нет")
    op.note("attempts", "info", f"{decision['attempts']} из {limit}")
    if decision["policy"]:
        op.note("policy", "info", f"{decision['policy']}: "
                f"{'разрешено' if policy.get(decision['policy']) else 'запрещено без решения заказчика'}")
    if decision["requiresCustomer"]:
        op.blocker("customer-decision", f"препятствие «{args.code}» требует решения заказчика", decision["action"])


# --- состояние ---

def op_state_init(op, args) -> None:
    path = Path(args.state)
    if path.exists() and not args.force:
        op.check("state", True, f"состояние уже есть: {path}")
        op.note("idempotent", "info", "существующее состояние не перезаписано")
        return
    state = execution_state.new_state(args.order, args.phase or "researching")
    if op.dry_run:
        op.note("dry-run", "info", f"будет создано состояние {path}")
        return
    try:
        with execution_state.locked(path):
            execution_state.save(path, state, event={"event": "init"})
    except StateError as error:
        op.blocker("state-invalid", str(error), "исправить параметры создания состояния")
        op.guard()
        return
    op.check("state", True, str(path))
    op.note("order", "info", args.order)
    op.note("status", "info", state["status"])


def op_state_validate(op, args) -> None:
    path = Path(args.state)
    if not path.is_file():
        op.blocker("state-missing", f"состояние не найдено: {path}", "создать: `autonomy.py state init`")
        op.guard()
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        op.check("state", False, f"состояние не прочитано: {error}")
        op.blocker("state-invalid", "состояние не прочитано", "восстановить: `autonomy.py state recover`")
        op.guard()
        return
    problems = execution_state.validate(data)
    op.check("state", not problems, "; ".join(problems[:5]) or "состояние корректно")
    if problems:
        op.blocker("state-invalid", "состояние невалидно", "исправить или восстановить: `autonomy.py state recover`")
        op.guard()
    op.note("revision", "info", str(data.get("revision")))
    op.note("status", "info", str(data.get("status")))


def op_state_show(op, args) -> None:
    state = load_state(op, args)
    op.check("state", True, str(args.state))
    op.note("order", "info", str(state.get("orderId")))
    op.note("revision", "info", str(state.get("revision")))
    op.note("phase", "info", str(state.get("phase")))
    op.note("status", "info", str(state.get("status")))
    op.note("plan-ready", "info", "да" if state.get("planReady") else "нет")
    for item in state["items"]:
        op.note(f"item:{item['id']}", "info",
                f"{item['status']}, владелец {item.get('owner')}, обязательный: {'да' if item.get('mandatory') else 'нет'}, "
                f"зависимости: {', '.join(item.get('dependsOn') or []) or 'нет'}, попыток: {item.get('attempts', 0)}")
    for entry in state["blockers"]:
        status = execution_blockers.series_status(entry, state["limits"])
        op.note(f"blocker:{entry['id']}", "info",
                f"{entry['code']}, пункт {entry['item']}, {entry['status']}, серий: {status['series']}, "
                f"попыток в текущей: {status['attempts']} из {status['limit']}")
    for entry in state["assignments"]:
        op.note(f"assignment:{entry['id']}", "info", f"{entry['status']}, пункт {entry.get('item')}")
    for entry in state["decisions"]:
        op.note(f"decision:{entry['id']}", "info", f"{entry['status']}: {entry.get('question')}")
    limits = execution_limits.limits_view(state)
    op.note("limits", "info", f"попыток на гипотезу: {limits['attemptsPerHypothesis']}, серий: {limits['maxHypothesisSeries']}")
    op.evidence("state", args.state, "состояние исполнения заказа")


def apply_update(op, args, state: dict) -> dict:
    """Применение изменений к состоянию; возвращает описание события для журнала."""
    event: dict = {"event": "update"}
    if args.phase:
        state["phase"] = args.phase
    if args.plan_ready is not None:
        if args.plan_ready and not state["items"]:
            op.blocker("plan-empty", "план нельзя зафиксировать: нет зарегистрированных пунктов",
                       "добавить пункты: `--item <id> --title ... --owner ...`")
        else:
            state["planReady"] = args.plan_ready
    if args.next:
        state["nextAction"] = args.next
    if args.requires_customer is not None:
        state["requiresCustomer"] = args.requires_customer
    if args.order_dir:
        state["artifacts"] = {**(state.get("artifacts") or {}), "orderDir": args.order_dir}
    if args.decision:
        entry = next((row for row in state["decisions"] if row["id"] == args.decision), None)
        if entry is None:
            if not args.question:
                op.blocker("decision-question", "новое решение требует текста вопроса", "указать `--question`")
            else:
                state["decisions"].append({"id": args.decision, "question": args.question, "status": "pending",
                                           "answer": None, "ref": None})
                event["decision"] = args.decision
        elif args.answer:
            entry["status"] = "answered"
            entry["answer"] = args.answer
            entry["ref"] = args.decision_ref
            event["decision"] = args.decision
        else:
            op.blocker("decision-unknown", f"решение {args.decision} уже зарегистрировано",
                       "для ответа указать `--answer`")
    if args.grant:
        if not (args.grant_scope and args.grant_basis and args.grant_ref):
            op.blocker("grant-incomplete", "разрешение требует область, основание и ссылку",
                       "указать `--grant-scope`, `--grant-basis`, `--grant-ref`")
        else:
            state["grants"].append({"operation": args.grant, "scope": args.grant_scope,
                                    "basis": args.grant_basis, "ref": args.grant_ref})
            event["grant"] = args.grant
    if args.assignment:
        entry = next((row for row in state["assignments"] if row["id"] == args.assignment), None)
        if entry is None:
            if args.assignment_item and not find_item(state, args.assignment_item):
                op.blocker("assignment-item", f"поручение ссылается на неизвестный пункт {args.assignment_item}",
                           "зарегистрировать пункт")
            else:
                state["assignments"].append({"id": args.assignment, "item": args.assignment_item,
                                             "owner": args.assignment_owner or "developer", "status": "active"})
                event["assignment"] = args.assignment
        else:
            if args.assignment_status:
                entry["status"] = args.assignment_status
            if args.assignment_item:
                entry["item"] = args.assignment_item
            event["assignment"] = args.assignment
    if args.item:
        item = find_item(state, args.item)
        if item is None:
            item = {"id": args.item, "title": args.title or args.item, "owner": args.owner or "pm",
                    "mandatory": True, "status": "open", "dependsOn": [], "criteria": [], "attempts": 0,
                    "blockers": [], "assignment": None, "basis": None, "evidence": [], "waived": False}
            state["items"].append(item)
            event["item"] = args.item
        for field, value in (("title", args.title), ("owner", args.owner)):
            if value:
                item[field] = value
        if args.depends_on is not None:
            item["dependsOn"] = split_ids(args.depends_on)
        if args.criteria is not None:
            item["criteria"] = split_ids(args.criteria)
        if args.mandatory is not None:
            mandatory = args.mandatory == "yes"
            if item.get("mandatory") and not mandatory:
                if not args.basis:
                    op.blocker("mandatory-basis", "снятие обязательности требует основания",
                               "указать `--basis`")
                else:
                    item["mandatory"] = False
                    item["waived"] = True
                    item["basis"] = args.basis
            else:
                item["mandatory"] = mandatory
        if args.basis and not args.mandatory:
            item["basis"] = args.basis
        if args.item_status:
            if args.item_status == "cancelled" and not args.basis:
                op.blocker("cancel-basis", "отмена пункта требует основания", "указать `--basis`")
            elif args.item_status == "done" and item.get("mandatory") and not (args.evidence or item.get("evidence")):
                op.blocker("evidence-missing", "обязательный пункт нельзя закрыть без доказательства",
                           "указать `--evidence <ссылка>`")
            else:
                item["status"] = args.item_status
                if args.evidence:
                    item["evidence"] = split_ids(args.evidence)
        elif args.evidence:
            item["evidence"] = split_ids(args.evidence)
        pending = open_blockers_of(state, args.item)
        entry = None
        if args.blocker:
            entry = next((row for row in pending if row["code"] == args.blocker), None)
            if entry is None:
                entry = {"id": next_blocker_id(state), "item": args.item, "code": args.blocker, "status": "open",
                         "series": [{"hypothesis": args.hypothesis, "basis": args.basis, "attempts": 0}],
                         "resolvedBy": None}
                state["blockers"].append(entry)
                event["blocker"] = entry["id"]
        elif args.new_hypothesis or args.hypothesis or args.attempt or args.resolve_blocker:
            if len(pending) > 1:
                op.blocker("ambiguous-blocker", "у пункта несколько открытых препятствий",
                           "указать `--blocker <код>`")
            elif pending:
                entry = pending[0]
            elif args.new_hypothesis or args.resolve_blocker:
                op.blocker("no-open-blocker", "у пункта нет открытого препятствия",
                           "зарегистрировать: `--blocker <код>`")
        if entry is not None:
            limits = state["limits"]
            series = execution_blockers.current_series(entry)
            if args.new_hypothesis:
                status = execution_blockers.series_status(entry, limits)
                if not status["exhausted"]:
                    op.blocker("series-not-exhausted", "новая серия открывается только после исчерпания текущей",
                               f"попыток в текущей серии: {status['attempts']} из {status['limit']}")
                elif not status["newSeriesAllowed"]:
                    op.blocker("series-limit", "число серий гипотез исчерпано",
                               "предъявить доказательства и согласовать лимит с заказчиком")
                elif not args.basis:
                    op.blocker("series-basis", "новая серия требует основания", "указать `--basis`")
                else:
                    entry["series"].append({"hypothesis": args.hypothesis, "basis": args.basis, "attempts": 0})
                    series = execution_blockers.current_series(entry)
            elif args.hypothesis:
                # Переименование гипотезы счётчик не сбрасывает: меняется описание текущей серии.
                series["hypothesis"] = args.hypothesis
            if args.attempt:
                if not series.get("hypothesis") and not series.get("basis"):
                    op.blocker("attempt-without-hypothesis", "попытка без гипотезы и основания",
                               "указать `--hypothesis` или `--basis`")
                series["attempts"] = int(series.get("attempts", 0)) + 1
                item["attempts"] = int(item.get("attempts", 0)) + 1
            if item["status"] not in ("done", "cancelled"):
                item["status"] = "blocked"
            item["blockers"] = [row["id"] for row in open_blockers_of(state, args.item)]
        elif args.attempt:
            item["attempts"] = int(item.get("attempts", 0)) + 1
        if args.resolve_blocker:
            for row in open_blockers_of(state, args.item):
                row["status"] = "resolved"
                row["resolvedBy"] = args.basis or "устранено"
            item["blockers"] = []
            if item["status"] == "blocked":
                item["status"] = "open"
            event["resolved"] = args.item
    if not (args.item or args.phase or args.plan_ready is not None or args.next or args.requires_customer is not None
            or args.order_dir or args.decision or args.grant or args.assignment):
        op.blocker("nothing-to-update", "не передано ни одного изменения",
                   "указать --item, --phase, --plan-ready, --next, --decision, --grant или --assignment")
    return event


def op_state_update(op, args) -> None:
    path = Path(args.state)
    try:
        with execution_state.locked(path):
            state = execution_state.load(path)
            event = apply_update(op, args, state)
            if op.blockers:
                op.guard()
            if op.dry_run:
                op.note("dry-run", "info", "состояние не изменено")
                return
            execution_state.save(path, state, expected_revision=args.expected_revision, event=event)
    except StateError as error:
        op.blocker("state-invalid", str(error), "проверить: `autonomy.py state validate`")
        op.guard()
        return
    op.check("state", True, str(path))
    op.note("revision", "info", str(state.get("revision")))


def op_state_next(op, args) -> None:
    state = load_state(op, args)
    policy, _ = policy_of(op, state)
    decision = execution_decisions.next_action(state, policy)
    op.check("next-defined", bool(decision["action"]), decision["action"])
    op.note("kind", "info", decision["kind"])
    op.note("owner", "info", decision["owner"])
    op.note("status", "info", decision["status"])
    op.note("requires-customer", "info", "да" if decision["requiresCustomer"] else "нет")
    op.note("independent", "info", ", ".join(decision["independent"]) or "нет")
    op.note("finish", "info", "да" if decision["finish"] else "нет")
    for row in decision["blockers"]:
        op.note(f"blocker:{row.get('blocker')}", "info",
                f"{row['code']}, пункт {row.get('item')}, зона {row['zone']}, попыток {row['attempts']}")
    op.evidence("state", args.state, "состояние исполнения заказа")


def op_state_ready(op, args) -> None:
    state = load_state(op, args)
    ready = execution_graph.ready_items(state)
    waiting = execution_graph.waiting_items(state)
    op.check("ready", True, f"готово к работе: {len(ready)}")
    for item in ready:
        op.note(f"ready:{item['id']}", "info", f"{item.get('title', item['id'])} — владелец {item.get('owner')}")
    for row in waiting:
        op.note(f"waiting:{row['id']}", "info", "; ".join(row["reasons"]))
    for chain in execution_graph.cycles(state["items"]):
        op.note("cycle", "blocked", " → ".join(chain))


def op_state_can_finish(op, args) -> None:
    state = load_state(op, args)
    policy, _ = policy_of(op, state)
    view = acceptance_of(op, args, state)
    verdict = execution_decisions.can_finish(state, policy, view)
    op.check("mandatory-items", not verdict["view"]["mandatoryOpen"],
             ", ".join(verdict["view"]["mandatoryOpen"]) or "все обязательные пункты закрыты")
    op.check("blockers", not verdict["view"]["openBlockers"],
             ", ".join(verdict["view"]["openBlockers"]) or "открытых препятствий нет")
    op.check("assignments", not verdict["view"]["activeAssignments"],
             ", ".join(verdict["view"]["activeAssignments"]) or "активных поручений нет")
    op.check("decisions", not verdict["view"]["pendingDecisions"],
             ", ".join(verdict["view"]["pendingDecisions"]) or "решений заказчика не ожидается")
    if view is not None:
        op.check("acceptance", view["complete"], "; ".join(view["problems"]) or "критерии подтверждены")
    if not verdict["ok"]:
        op.blocker("order-incomplete", "заказ нельзя завершить: есть незакрытые обязательства",
                   "продолжить: `autonomy.py state next`")
        op.guard()
    op.note("next", "info", "принять заказ: `autonomy.py state transition --to accepted`")


def op_state_transition(op, args) -> None:
    path = Path(args.state)
    try:
        with execution_state.locked(path):
            state = execution_state.load(path)
            policy, _ = policy_of(op, state)
            view = acceptance_of(op, args, state)
            errors = execution_decisions.transition_errors(state, args.to, basis=args.basis,
                                                           acceptance_view=view, policy=policy)
            if errors:
                for error in errors:
                    op.check("transition", False, error)
                op.blocker("bad-transition", f"переход {state['status']} → {args.to} не разрешён",
                           "продолжить работу: `autonomy.py state next`")
                op.guard()
            if op.dry_run:
                op.note("dry-run", "info", f"состояние будет: {state['status']} → {args.to}")
                return
            previous = state["status"]
            state["status"] = args.to
            execution_state.save(path, state, expected_revision=args.expected_revision,
                                 event={"event": "transition", "from": previous, "to": args.to})
    except StateError as error:
        op.blocker("state-invalid", str(error), "проверить: `autonomy.py state validate`")
        op.guard()
        return
    op.check("transition", True, f"{previous} → {args.to}")
    op.note("revision", "info", str(state.get("revision")))


def op_state_checkpoint(op, args) -> None:
    path = Path(args.state)
    try:
        state = execution_state.load(path)
    except StateError as error:
        op.blocker("state-invalid", str(error), "проверить: `autonomy.py state validate`")
        op.guard()
        return
    if op.dry_run:
        op.note("dry-run", "info", "контрольная точка не создана")
        return
    target = execution_state.checkpoint(path, state)
    op.check("checkpoint", True, str(target))
    op.artifact(target)


def op_state_recover(op, args) -> None:
    path = Path(args.state)
    directory = path.parent / "checkpoints"
    candidates = sorted(directory.glob("revision-*.json")) if directory.is_dir() else []
    if not candidates:
        op.blocker("checkpoint-missing", "контрольных точек нет", "создать: `autonomy.py state checkpoint`")
        op.guard()
        return
    restored = None
    for candidate in reversed(candidates):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not execution_state.validate(data):
            restored = (candidate, data)
            break
    if restored is None:
        op.blocker("checkpoint-invalid", "нет пригодной контрольной точки", "восстановить состояние вручную")
        op.guard()
        return
    candidate, data = restored
    if op.dry_run:
        op.note("dry-run", "info", f"будет восстановлено из {candidate}")
        return
    try:
        with execution_state.locked(path):
            current = None
            if path.is_file():
                try:
                    current = execution_state.load(path)
                except StateError:
                    current = None
            if current is not None and current.get("revision", 0) > data.get("revision", 0) and not args.force:
                op.blocker("recover-newer", "текущее состояние новее контрольной точки",
                           "указать `--force`, если откат действительно нужен")
                op.guard()
            data["revision"] = max(int(data.get("revision", 0)), int((current or {}).get("revision", 0)))
            execution_state.save(path, data, event={"event": "recover", "from": str(candidate)})
    except StateError as error:
        op.blocker("state-invalid", str(error), "контрольная точка непригодна")
        op.guard()
        return
    op.check("recovered", True, str(candidate))
    op.note("revision", "info", str(data.get("revision")))


def op_resume_check(op, args) -> None:
    state = load_state(op, args)
    policy, _ = policy_of(op, state)
    decision = execution_resume.resume_decision(state, policy, manager_active=args.manager_active,
                                                event=args.event)
    op.check("resume", True, decision["action"])
    op.note("reason", "info", decision["reason"])
    op.note("key", "info", decision["key"])
    if decision.get("next"):
        op.note("next", "info", decision["next"])
    if decision.get("independent"):
        op.note("independent", "info", ", ".join(decision["independent"]))


def add_arguments(parser) -> None:
    parser.add_argument("--state", default=DEFAULT_STATE, help="файл состояния исполнения")
    parser.add_argument("--order", default="order", help="идентификатор заказа")
    parser.add_argument("--order-dir", default=None, help="каталог артефактов заказа для проверки критериев")
    parser.add_argument("--code", default=None, help="код препятствия")
    parser.add_argument("--attempts", type=int, default=0, help="попытки по препятствию")
    parser.add_argument("--limit", type=int, default=2, help="лимит попыток на гипотезу")
    parser.add_argument("--phase", default=None, choices=execution_state.PHASES, help="этап заказа")
    parser.add_argument("--plan-ready", dest="plan_ready", action="store_true", default=None,
                        help="план зафиксирован")
    parser.add_argument("--next", default=None, help="следующее действие словами")
    parser.add_argument("--requires-customer", dest="requires_customer", action="store_true", default=None)
    parser.add_argument("--no-requires-customer", dest="requires_customer", action="store_false")
    parser.add_argument("--item", default=None, help="идентификатор пункта плана")
    parser.add_argument("--title", default=None, help="название пункта")
    parser.add_argument("--owner", default=None, help="роль-владелец пункта")
    parser.add_argument("--mandatory", choices=("yes", "no"), default=None, help="обязательный пункт")
    parser.add_argument("--item-status", choices=execution_state.ITEM_STATUSES, default=None, help="статус пункта")
    parser.add_argument("--depends-on", default=None, help="зависимости пункта через запятую")
    parser.add_argument("--criteria", default=None, help="критерии приёмки пункта через запятую")
    parser.add_argument("--evidence", default=None, help="ссылки на доказательства через запятую")
    parser.add_argument("--basis", default=None, help="основание: отмена, снятие обязательности, новая серия")
    parser.add_argument("--blocker", default=None, help="код препятствия пункта")
    parser.add_argument("--hypothesis", default=None, help="проверяемая гипотеза")
    parser.add_argument("--new-hypothesis", action="store_true", help="открыть новую серию попыток")
    parser.add_argument("--attempt", action="store_true", help="зафиксировать попытку")
    parser.add_argument("--resolve-blocker", action="store_true", help="отметить препятствия пункта устранёнными")
    parser.add_argument("--assignment", default=None, help="идентификатор поручения")
    parser.add_argument("--assignment-item", default=None, help="пункт поручения")
    parser.add_argument("--assignment-owner", default=None, help="владелец поручения")
    parser.add_argument("--assignment-status", choices=execution_state.ASSIGNMENT_STATUSES, default=None)
    parser.add_argument("--decision", default=None, help="идентификатор решения заказчика")
    parser.add_argument("--question", default=None, help="вопрос заказчику")
    parser.add_argument("--answer", default=None, help="ответ заказчика")
    parser.add_argument("--decision-ref", default=None, help="ссылка на источник ответа")
    parser.add_argument("--grant", default=None, help="операция, на которую заказчик дал разрешение")
    parser.add_argument("--grant-scope", default=None, help="область действия разрешения")
    parser.add_argument("--grant-basis", default=None, help="основание разрешения")
    parser.add_argument("--grant-ref", default=None, help="ссылка на решение заказчика")
    parser.add_argument("--to", default=None, help="новое состояние исполнения заказа")
    parser.add_argument("--expected-revision", type=int, default=None, help="ожидаемая версия состояния")
    parser.add_argument("--manager-active", action="store_true", help="управляющий процесс уже работает")
    parser.add_argument("--event", default=None, help="событие, вызвавшее проверку возобновления")
    parser.add_argument("--force", action="store_true", help="пересоздать или откатить состояние")


HANDLERS = {
    ("policy", "show"): op_policy_show,
    ("blocker", "classify"): op_blocker_classify,
    ("state", "init"): op_state_init,
    ("state", "validate"): op_state_validate,
    ("state", "show"): op_state_show,
    ("state", "update"): op_state_update,
    ("state", "next"): op_state_next,
    ("state", "ready"): op_state_ready,
    ("state", "can-finish"): op_state_can_finish,
    ("state", "transition"): op_state_transition,
    ("state", "checkpoint"): op_state_checkpoint,
    ("state", "recover"): op_state_recover,
    ("resume", "check"): op_resume_check,
}
MUTATING = {("state", "init"), ("state", "update"), ("state", "transition"), ("state", "checkpoint"),
            ("state", "recover")}
GROUPS = ("policy", "blocker", "state", "resume")


def main() -> int:
    """Два уровня операций: `autonomy.py <группа> <операция> [параметры]`."""
    argv = sys.argv[1:]
    if len(argv) < 2 or argv[0] not in GROUPS:
        print("autonomy.py: ожидается операция вида `policy show`, `blocker classify`, `state next`, `resume check`",
              file=sys.stderr)
        return 64
    group, action = argv[0], argv[1]
    if (group, action) not in HANDLERS:
        print(f"autonomy.py: неизвестная операция «{group} {action}»", file=sys.stderr)
        return 64
    sys.argv = [sys.argv[0]] + argv[2:]
    handler = HANDLERS[(group, action)]
    return cli(f"autonomy.{group}-{action}", lambda op, args: handler(op, args),
               mutating=(group, action) in MUTATING, description=__doc__, subcommands=(), arguments=add_arguments)


if __name__ == "__main__":
    raise SystemExit(main())
