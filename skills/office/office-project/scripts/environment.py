#!/usr/bin/env python3
"""Подготовка окружения к работе: осмотр, план, подъём существующего стенда, ожидание и проверка.

Операции:
    inspect     — что известно об окружении и его фактическом состоянии; стенды не будятся;
    plan        — упорядоченный план действий с владельцем и проверяемым условием; ничего не выполняет;
    ensure      — поднять существующий выключенный стенд, если это разрешено политикой;
    wait-ready  — дождаться готовности канала стенда;
    verify      — проверить фактическую готовность стенда;
    recover     — сопоставить факт неготовности с кодом препятствия и следующим действием.

Правила безопасности:
  * состояние стенда, которое не получено или неизвестно, не приводит к запуску;
  * переходные состояния (сборка, перезагрузка, ошибка) не приводят к повторному запуску;
  * предел одновременно активных стендов проверяется до включения;
  * профиль проекта может только сужать политику: платные ресурсы, production и необратимые операции
    не выполняются;
  * команды проекта не выполняются: скрипт планирует и делегирует, кроме безопасного подъёма стенда.

Использование:
    python3 office-project/scripts/environment.py inspect [--root .] [--env <id>]
    python3 office-project/scripts/environment.py plan --env <id>
    python3 office-project/scripts/environment.py ensure --env <id> --task-id T-1 --apply
    python3 office-project/scripts/environment.py wait-ready --env <id> --wait 120
    python3 office-project/scripts/environment.py verify --env <id>
    python3 office-project/scripts/environment.py recover --env <id>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli  # noqa: E402

import execution_blockers  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
STAND = ROOT / "skills" / "infra" / "infra-stand" / "scripts" / "stand.py"
ACTIVE = {"ACTIVE", "active", "RUNNING", "running"}
TRANSITIONAL = {"BUILD", "BUILDING", "REBOOT", "REBOOTING", "STARTING", "PROVISIONING", "ERROR", "ERRORS"}
OFF = {"SHUTOFF", "SHUT_OFF", "STOPPED", "OFF", "SUSPENDED"}


def read_json(path: Path) -> tuple[object, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "файл не найден"
    except (OSError, json.JSONDecodeError) as error:
        return None, f"файл не прочитан: {error}"


def load_profile(op) -> tuple[dict, list[str]]:
    profile, error = read_json(op.root / ".harness" / "project.json")
    if error or not isinstance(profile, dict):
        op.blocker("profile-missing", "профиль проекта недоступен", "создать профиль: `project.py init`")
        op.note("error", "info", error or "профиль не объект")
        op.guard()
    return profile, []


def environments(op, profile: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for env_id in profile.get("environments") or []:
        if not isinstance(env_id, str):
            continue
        data, error = read_json(op.root / ".harness" / "environments" / f"{env_id}.json")
        if error or not isinstance(data, dict):
            result[env_id] = {"id": env_id, "error": error or "описание не объект"}
            continue
        result[env_id] = {"id": env_id, "kind": data.get("kind"), "platform": data.get("platform"),
                          "host": data.get("host"), "access": data.get("access"), "error": None}
    return result


def policy_of(profile: dict) -> tuple[dict, list[str]]:
    return execution_blockers.load_policy(profile.get("autonomy"))


def max_active_stands(profile: dict) -> int:
    ci = profile.get("ci")
    value = ci.get("maxActiveStands") if isinstance(ci, dict) else None
    return value if isinstance(value, int) and value > 0 else 1


def stand_call(op, *args: str) -> dict:
    """Вызов CLI стендов по пути: разбор JSON-ответа и фиксация команды в конверте."""
    result = op.run([sys.executable, "-B", str(STAND), "--root", str(op.root), *args], capture=True, timeout=op.timeout)
    payload: dict = {}
    if result.stdout:
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            payload = {"ok": False, "error": "ответ стенда не разобран"}
    payload.setdefault("ok", result.ok)
    payload["_exitCode"] = result.exit_code
    payload["_timedOut"] = result.timed_out
    return payload


def stand_state(payload: dict) -> tuple[str, str]:
    """Состояние стенда из ответа: `active`, `off`, `transitional`, `unknown` и сырое значение."""
    if not payload.get("ok"):
        return "unknown", str(payload.get("error") or "состояние не получено")
    data = payload.get("result")
    if isinstance(data, dict):
        raw = data.get("status") or data.get("state")
    else:
        raw = data
    if not isinstance(raw, str) or not raw:
        return "unknown", "состояние не указано"
    upper = raw.upper()
    if upper in ACTIVE or data is True:
        return "active", raw
    if upper in OFF:
        return "off", raw
    if upper in TRANSITIONAL:
        return "transitional", raw
    return "unknown", raw


def active_count(op) -> tuple[int, list[str]]:
    payload = stand_call(op, "list")
    stands = payload.get("stands") if isinstance(payload.get("stands"), list) else []
    active = []
    for item in stands:
        if isinstance(item, dict):
            state, _ = stand_state(item)
            if state == "active":
                active.append(str(item.get("stand")))
    return len(active), active


def env_or_block(op, args, envs: dict[str, dict]) -> dict:
    env = envs.get(args.env or "")
    if env is None:
        op.blocker("environment-unknown", f"окружение «{args.env}» не описано в профиле",
                   "описать окружение в `.harness/environments/<id>.json` и указать его в профиле")
        op.guard()
    return env


def op_inspect(op, args) -> None:
    profile, _ = load_profile(op)
    envs = environments(op, profile)
    policy, notes = policy_of(profile)
    op.check("profile", True, "профиль прочитан")
    op.note("policy:startExistingStands", "info", "разрешено" if policy["startExistingStands"] else "запрещено")
    for note in notes:
        op.note("policy-source", "info", note)
    op.note("max-active-stands", "info", str(max_active_stands(profile)))
    selected = {args.env: envs[args.env]} if args.env and args.env in envs else envs
    if args.env and args.env not in envs:
        op.blocker("environment-unknown", f"окружение «{args.env}» не описано в профиле",
                   "описать окружение в `.harness/environments/<id>.json`")
        op.guard()
    for env_id, env in selected.items():
        if env.get("error"):
            op.check(f"environment:{env_id}", False, str(env["error"]))
            continue
        op.note(f"environment:{env_id}", "info",
                f"kind={env.get('kind')}, platform={env.get('platform')}, access={env.get('access')}")
        if env.get("kind") != "stand":
            op.note(f"state:{env_id}", "info", "не стенд: состояние не проверяется")
            continue
        payload = stand_call(op, "status", env_id)
        state, raw = stand_state(payload)
        op.note(f"state:{env_id}", "info", f"{state} ({raw})")
        if state == "unknown":
            op.blocker("environment-not-ready", f"состояние стенда {env_id} не получено",
                       "диагностировать мост и состояние ресурса; запуск не выполнять")
    op.guard()


def plan_steps(env: dict, policy: dict, state: str, raw: str, active: int, limit: int) -> list[dict]:
    """Упорядоченные шаги подготовки окружения с владельцем и условием проверки."""
    steps: list[dict] = []
    if env.get("error"):
        return [{"action": "исправить описание окружения", "owner": "developer",
                 "condition": "файл окружения проходит проверку схемы"}]
    if env.get("kind") != "stand":
        steps.append({"action": "подготовить окружение по решению designer и профилю проекта",
                      "owner": "developer", "condition": "проверки окружения из профиля выполнены"})
        return steps
    if state == "unknown":
        steps.append({"action": "диагностировать состояние стенда и мост управления", "owner": "developer",
                      "condition": "состояние стенда получено и распознано"})
        return steps
    if state == "transitional":
        steps.append({"action": f"дождаться завершения переходного состояния ({raw})", "owner": "developer",
                      "condition": "стенд в состоянии активен или выключен"})
        return steps
    if state == "active":
        steps.append({"action": "проверить готовность канала и сервисов стенда", "owner": "developer",
                      "condition": "команда готовности на стенде выполнена успешно"})
        return steps
    if not policy["startExistingStands"]:
        steps.append({"action": "запросить у заказчика разрешение на запуск существующего стенда",
                      "owner": "pm", "condition": "разрешение заказчика записано"})
        return steps
    if active >= limit:
        steps.append({"action": "остановить неиспользуемый стенд или согласовать предел активных стендов",
                      "owner": "pm", "condition": f"активных стендов меньше {limit}"})
        return steps
    steps.append({"action": "включить существующий стенд", "owner": "developer",
                  "condition": "стенд активен и отвечает на проверку готовности"})
    steps.append({"action": "дождаться готовности канала и сервисов", "owner": "developer",
                  "condition": "команда готовности на стенде выполнена успешно"})
    return steps


def op_plan(op, args) -> None:
    profile, _ = load_profile(op)
    envs = environments(op, profile)
    env = env_or_block(op, args, envs)
    policy, _ = policy_of(profile)
    state, raw = "unknown", "состояние не проверялось"
    active, limit = 0, max_active_stands(profile)
    if env.get("kind") == "stand" and not env.get("error"):
        state, raw = stand_state(stand_call(op, "status", env["id"]))
        active, _ = active_count(op)
    steps = plan_steps(env, policy, state, raw, active, limit)
    op.check("plan", bool(steps), f"шагов: {len(steps)}")
    for index, step in enumerate(steps, start=1):
        op.note(f"step:{index}", "info", f"{step['action']} — владелец {step['owner']}; условие: {step['condition']}")
    op.note("state", "info", f"{state} ({raw})")


def op_ensure(op, args) -> None:
    profile, _ = load_profile(op)
    envs = environments(op, profile)
    env = env_or_block(op, args, envs)
    policy, notes = policy_of(profile)
    for note in notes:
        op.note("policy-source", "info", note)
    if env.get("error"):
        op.blocker("environment-not-ready", f"описание окружения {env['id']} недоступно",
                   "исправить описание окружения")
        op.guard()
    if env.get("kind") != "stand":
        op.blocker("environment-not-ready", f"окружение {env['id']} не является стендом",
                   "подготовить окружение по решению designer и профилю проекта")
        op.guard()
    if not policy["startExistingStands"]:
        op.blocker("permission-missing", "политика проекта запрещает запуск существующих стендов",
                   "запросить у заказчика разрешение или изменить политику решением заказчика")
        op.guard()
    state, raw = stand_state(stand_call(op, "status", env["id"]))
    if state == "unknown":
        op.blocker("environment-not-ready", f"состояние стенда {env['id']} не получено: запуск не выполнялся",
                   "диагностировать мост и состояние ресурса")
        op.guard()
    if state == "transitional":
        op.blocker("external-wait", f"стенд {env['id']} в переходном состоянии ({raw}): повторный запуск не выполнялся",
                   "дождаться завершения перехода: `environment.py wait-ready`")
        op.guard()
    if state == "active":
        op.check("stand", True, f"стенд {env['id']} уже активен")
        op.note("noop", "info", "запуск не требуется")
        return
    active, names = active_count(op)
    limit = max_active_stands(profile)
    if active >= limit:
        op.blocker("environment-not-ready",
                   f"предел активных стендов достигнут ({active} из {limit}): {', '.join(names) or 'активные стенды'}",
                   "остановить неиспользуемый стенд или согласовать предел с заказчиком")
        op.guard()
    if op.dry_run:
        op.note("dry-run", "info", f"стенд {env['id']} будет включён")
        return
    payload = stand_call(op, "ensure", env["id"])
    if not payload.get("ok"):
        op.blocker("stand-offline", f"стенд {env['id']} не запущен", "диагностировать причину отказа запуска")
        op.guard()
    op.check("stand", True, f"стенд {env['id']} включён")
    op.note("next", "info", "дождаться готовности: `environment.py wait-ready`")


def op_wait_ready(op, args) -> None:
    profile, _ = load_profile(op)
    envs = environments(op, profile)
    env = env_or_block(op, args, envs)
    if env.get("kind") != "stand":
        op.blocker("environment-not-ready", f"окружение {env['id']} не является стендом",
                   "подготовить окружение по решению designer и профилю проекта")
        op.guard()
    policy, _ = policy_of(profile)
    state, raw = stand_state(stand_call(op, "status", env["id"]))
    if state == "unknown":
        op.blocker("environment-not-ready", f"состояние стенда {env['id']} не получено: ожидание не начато",
                   "диагностировать мост и состояние ресурса")
        op.guard()
    if state == "transitional":
        op.blocker("external-wait", f"стенд {env['id']} в переходном состоянии ({raw}): повторный запуск не выполнялся",
                   "дождаться завершения перехода и повторить")
        op.guard()
    if state == "off":
        if not policy["startExistingStands"]:
            op.blocker("permission-missing", "политика проекта запрещает запуск существующих стендов",
                       "запросить у заказчика разрешение или изменить политику решением заказчика")
            op.guard()
        active, names = active_count(op)
        limit = max_active_stands(profile)
        if active >= limit:
            op.blocker("environment-not-ready",
                       f"предел активных стендов достигнут ({active} из {limit}): {', '.join(names) or 'активные стенды'}",
                       "остановить неиспользуемый стенд или согласовать предел с заказчиком")
            op.guard()
    if op.dry_run:
        op.note("dry-run", "info", f"ожидание готовности стенда {env['id']} не начато")
        return
    payload = stand_call(op, "ready", env["id"], "--wait", str(args.wait))
    attempts = payload.get("attempts")
    if payload.get("ok"):
        op.check("ready", True, f"стенд {env['id']} готов")
        op.note("attempts", "info", str(attempts if attempts is not None else 1))
        return
    op.check("ready", False, "готовность не подтверждена")
    op.note("attempts", "info", str(attempts if attempts is not None else 1))
    op.blocker("external-wait", f"стенд {env['id']} не ответил на проверку готовности",
               "продолжить независимую работу и повторить проверку позже")


def op_verify(op, args) -> None:
    profile, _ = load_profile(op)
    envs = environments(op, profile)
    env = env_or_block(op, args, envs)
    if env.get("kind") != "stand":
        op.blocker("environment-not-ready", f"окружение {env['id']} не является стендом",
                   "подготовить окружение по решению designer и профилю проекта")
        op.guard()
    payload = stand_call(op, "verify", env["id"])
    checks = payload.get("checks") if isinstance(payload.get("checks"), list) else []
    for item in checks:
        if isinstance(item, dict):
            op.check(f"stand:{item.get('name')}", bool(item.get("ok")), str(item.get("detail") or ""))
    op.check("verified", bool(payload.get("ok")), "стенд проверен" if payload.get("ok") else "проверка не пройдена")
    if not payload.get("ok"):
        op.blocker("environment-not-ready", f"стенд {env['id']} не прошёл проверку готовности",
                   "устранить причину: `environment.py recover`")


def op_recover(op, args) -> None:
    profile, _ = load_profile(op)
    envs = environments(op, profile)
    env = env_or_block(op, args, envs)
    policy, _ = policy_of(profile)
    if env.get("error"):
        op.check("diagnosis", False, str(env["error"]))
        op.note("code", "info", "environment-not-ready")
        op.note("owner", "info", "developer")
        op.note("action", "info", "исправить описание окружения и повторить проверку")
        return
    if env.get("kind") != "stand":
        op.check("diagnosis", True, "окружение не является стендом")
        op.note("code", "info", "environment-not-ready")
        op.note("owner", "info", "developer")
        op.note("action", "info", "подготовить окружение по решению designer и профилю проекта")
        return
    payload = stand_call(op, "status", env["id"])
    state, raw = stand_state(payload)
    if state == "unknown":
        code, owner, action = "office-tool-unavailable", "meta", "восстановить мост управления стендом"
    elif state == "transitional":
        code, owner, action = "external-wait", "pm", "дождаться завершения перехода и продолжить независимую работу"
    elif state == "off" and not policy["startExistingStands"]:
        code, owner, action = "permission-missing", "pm", "запросить у заказчика разрешение на запуск стенда"
    elif state == "off":
        code, owner, action = "stand-offline", "developer", "включить существующий стенд и дождаться готовности"
    else:
        probe = stand_call(op, "ready", env["id"], "--wait", "0")
        if probe.get("ok"):
            code, owner, action = "environment-not-ready", "developer", "проверить сервисы стенда по профилю"
        else:
            code, owner, action = "external-wait", "developer", "дождаться готовности канала и повторить проверку"
    decision = execution_blockers.classify(code, policy)
    op.check("diagnosis", True, f"{state} ({raw})")
    op.note("code", "info", code)
    op.note("owner", "info", decision["owner"])
    op.note("zone", "info", decision["zone"])
    op.note("action", "info", action)
    if decision["requiresCustomer"]:
        op.blocker("customer-decision", f"препятствие «{code}» требует решения заказчика", action)


def add_arguments(parser) -> None:
    parser.add_argument("--env", default=None, help="идентификатор окружения из профиля проекта")
    parser.add_argument("--wait", type=float, default=0.0, help="секунды ожидания готовности канала")


HANDLERS = {"inspect": op_inspect, "plan": op_plan, "ensure": op_ensure, "wait-ready": op_wait_ready,
            "verify": op_verify, "recover": op_recover}
MUTATING = ("ensure", "wait-ready")


def main() -> int:
    return cli("environment", lambda op, args: HANDLERS[args.command](op, args),
               mutating=MUTATING, description=__doc__, subcommands=tuple(HANDLERS), arguments=add_arguments)


if __name__ == "__main__":
    raise SystemExit(main())
