"""Автономное ведение заказа: политика, препятствия, состояние исполнения, приёмка и возобновление."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "office" / "office-autonomy" / "scripts" / "autonomy.py"


def run(*args: str) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True, timeout=120)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise AssertionError(f"вывод не разобран: {proc.stdout[:400]} {proc.stderr[:400]}")


def details(envelope: dict) -> dict:
    return {item["name"]: item["detail"] for item in envelope["checks"]}


def statuses(envelope: dict) -> dict:
    return {item["name"]: item["status"] for item in envelope["checks"]}


def codes(envelope: dict) -> list[str]:
    return [item["code"] for item in envelope.get("blockers", [])]


PROPOSAL = """# Заказ

## Функциональные требования

### FR-001. Заказы

Пользователь видит заказы.

- Критерий приёмки AC-001: список заказов открывается
- Критерий приёмки AC-002: заказ создаётся
"""

REPORT = """# Отчёт

## Реализованные требования

| Требование | Критерий | Задача | Вердикт | Доказательство |
|---|---|---|---|---|
| FR-001 | AC-001 | T-001 | PASS | evidence/one.log |
| FR-001 | AC-002 | T-001 | PASS | evidence/two.log |
"""


class AutonomyTestCase(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.state = self.root / ".harness" / "autonomy" / "order" / "state.json"

    def profile(self, **autonomy: object) -> None:
        (self.root / ".harness").mkdir(parents=True, exist_ok=True)
        (self.root / ".harness" / "project.json").write_text(
            json.dumps({"product": {"id": "delivery", "name": "Delivery"}, "autonomy": autonomy}), encoding="utf-8")

    def cli(self, group: str, action: str, *args: str, apply: bool = False, task: str = "T-01") -> dict:
        command = [group, action, "--root", str(self.root), "--state", str(self.state), *args]
        if (group, action) in {("state", "init"), ("state", "update"), ("state", "transition"),
                               ("state", "checkpoint"), ("state", "recover")}:
            command += ["--task-id", task]
            if apply:
                command.append("--apply")
        return run(*command)

    def init(self, order: str = "2026-12-01_order") -> dict:
        envelope = self.cli("state", "init", "--order", order, apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        return envelope

    def update(self, *args: str, apply: bool = True) -> dict:
        return self.cli("state", "update", *args, apply=apply)

    def read_state(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))

    def plan(self, *items: str) -> None:
        """Зарегистрировать пункты и зафиксировать план."""
        for item in items:
            envelope = self.update(*item.split())
            self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(self.update("--plan-ready")["status"], "ok")

    def order_dir(self, proposal: str = PROPOSAL, report: str = REPORT, evidence: bool = True) -> Path:
        directory = self.root / "features" / "order"
        (directory / "evidence").mkdir(parents=True, exist_ok=True)
        (directory / "proposal.md").write_text(proposal, encoding="utf-8")
        (directory / "report.md").write_text(report, encoding="utf-8")
        if evidence:
            (directory / "evidence" / "one.log").write_text("ok", encoding="utf-8")
            (directory / "evidence" / "two.log").write_text("ok", encoding="utf-8")
        return directory


class PolicyTests(AutonomyTestCase):

    def test_defaults(self):
        envelope = run("policy", "show", "--root", str(self.root))
        self.assertEqual(envelope["status"], "ok", envelope)
        detail = details(envelope)
        self.assertEqual(detail["policy:startExistingStands"], "разрешено")
        self.assertEqual(detail["policy:createPaidResources"], "запрещено без решения заказчика")

    def test_profile_can_only_narrow(self):
        self.profile(startExistingStands=False, createPaidResources=True)
        envelope = run("policy", "show", "--root", str(self.root))
        detail = details(envelope)
        self.assertEqual(detail["policy:startExistingStands"], "запрещено без решения заказчика")
        self.assertEqual(detail["policy:createPaidResources"], "запрещено без решения заказчика")
        self.assertIn("профиль не расширяет полномочия", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_customer_grant_widens_with_basis_and_scope(self):
        self.init()
        envelope = self.update("--grant", "createPaidResources", "--grant-scope", "тестовый стенд",
                               "--grant-basis", "согласовано в чате", "--grant-ref", "решение заказчика")
        self.assertEqual(envelope["status"], "ok", envelope)
        policy = run("policy", "show", "--root", str(self.root), "--state", str(self.state))
        self.assertEqual(details(policy)["policy:createPaidResources"], "разрешено")

    def test_grant_without_basis_does_not_work(self):
        self.init()
        envelope = self.update("--grant", "createPaidResources", "--grant-scope", "тестовый стенд")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("grant-incomplete", codes(envelope))

    def test_unknown_policy_key_is_reported(self):
        self.profile(doAnything=True)
        envelope = run("policy", "show", "--root", str(self.root))
        self.assertIn("неизвестный ключ", json.dumps(envelope["checks"], ensure_ascii=False))


class BlockerTests(AutonomyTestCase):

    def classify(self, code: str, *args: str) -> dict:
        return run("blocker", "classify", "--root", str(self.root), "--code", code, *args)

    def test_stand_offline_is_resolved_without_customer(self):
        envelope = self.classify("stand-offline")
        self.assertEqual(envelope["status"], "ok", envelope)
        detail = details(envelope)
        self.assertEqual((detail["owner"], detail["zone"], detail["requires-customer"]), ("developer", "auto", "нет"))

    def test_paid_resource_requires_customer(self):
        envelope = self.classify("paid-resource")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("customer-decision", codes(envelope))

    def test_policy_forbids_stand_start(self):
        self.profile(startExistingStands=False)
        envelope = self.classify("stand-offline")
        self.assertEqual(details(envelope)["zone"], "customer")

    def test_unknown_code_does_not_stop_the_order(self):
        envelope = self.classify("что-то-новое")
        self.assertEqual(envelope["status"], "ok")
        self.assertEqual(statuses(envelope)["registry"], "blocked")
        self.assertEqual(details(envelope)["owner"], "pm")

    def test_exhausted_series_allows_new_hypothesis(self):
        envelope = self.classify("test-failure", "--attempts", "2", "--limit", "2")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("сменить причину", details(envelope)["action"])

    def test_series_from_state_are_used(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--item", "S1", "--blocker", "test-failure", "--hypothesis", "ошибка конфигурации", "--attempt")
        self.update("--item", "S1", "--attempt")
        envelope = run("blocker", "classify", "--root", str(self.root), "--state", str(self.state),
                       "--code", "test-failure")
        self.assertEqual(details(envelope)["attempts"], "2 из 2")
        self.assertIn("сменить причину", details(envelope)["action"])


class StateTests(AutonomyTestCase):

    def test_init_without_apply_creates_nothing(self):
        envelope = self.cli("state", "init", "--order", "2026-12-01_order")
        self.assertEqual(envelope["status"], "dry-run")
        self.assertFalse(self.state.exists())

    def test_init_is_idempotent(self):
        self.init()
        envelope = self.cli("state", "init", "--order", "2026-12-01_order", apply=True)
        self.assertEqual(envelope["status"], "ok")
        self.assertIn("не перезаписано", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_empty_order_is_not_finished(self):
        self.init()
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "plan")
        self.assertEqual(details(decision)["finish"], "нет")
        verdict = self.cli("state", "can-finish")
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("order-incomplete", codes(verdict))

    def test_plan_ready_requires_items(self):
        self.init()
        envelope = self.update("--plan-ready")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("plan-empty", codes(envelope))

    def test_dependent_item_is_not_independent_work(self):
        self.init()
        self.plan("--item S1 --title БД --owner developer", "--item S2 --title Миграции --owner developer --depends-on S1",
                  "--item S3 --title UI --owner developer")
        self.update("--item", "S1", "--blocker", "external-wait", "--hypothesis", "ждём запуск")
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "wait-external")
        self.assertEqual(details(decision)["independent"], "S3")
        ready = self.cli("state", "ready")
        self.assertIn("ready:S3", details(ready))
        self.assertIn("зависимости: S1", details(ready)["waiting:S2"])

    def test_fixable_blocker_is_first_action(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer", "--item S2 --title Проверка --owner developer")
        self.update("--item", "S2", "--blocker", "stand-offline", "--hypothesis", "стенд выключен")
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "recover")
        self.assertIn("stand-offline", details(decision)["next-defined"])
        self.assertEqual(details(decision)["independent"], "S1")

    def test_active_assignment_means_waiting(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--assignment", "T-01", "--assignment-item", "S1", "--assignment-owner", "developer")
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "wait-agent")

    def test_customer_blocker_does_not_finish_order(self):
        self.init()
        self.plan("--item S1 --title Нагрузка --owner developer")
        self.update("--item", "S1", "--blocker", "paid-resource", "--hypothesis", "нужен сервер")
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "ask-customer")
        self.assertEqual(details(decision)["requires-customer"], "да")
        self.assertEqual(details(decision)["finish"], "нет")

    def test_pending_decision_keeps_order_open(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer", "--item S2 --title Проверка --owner developer")
        self.update("--item", "S1", "--item-status", "done", "--evidence", "evidence/one.log")
        self.update("--item", "S2", "--item-status", "done", "--evidence", "evidence/two.log")
        self.update("--decision", "D-1", "--question", "какой домен использовать?")
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "ask-customer")
        verdict = self.cli("state", "can-finish")
        self.assertEqual(verdict["status"], "blocked")

    def test_mandatory_downgrade_requires_basis(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = self.update("--item", "S1", "--mandatory", "no")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("mandatory-basis", codes(envelope))
        envelope = self.update("--item", "S1", "--mandatory", "no", "--basis", "заказчик исключил пункт")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertTrue(self.read_state()["items"][0]["waived"])

    def test_cancelling_item_requires_basis(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = self.update("--item", "S1", "--item-status", "cancelled")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("cancel-basis", codes(envelope))

    def test_mandatory_item_cannot_close_without_evidence(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = self.update("--item", "S1", "--item-status", "done")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("evidence-missing", codes(envelope))
        envelope = self.update("--item", "S1", "--item-status", "done", "--evidence", "evidence/one.log")
        self.assertEqual(envelope["status"], "ok", envelope)

    def test_attempts_survive_hypothesis_rename(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--item", "S1", "--blocker", "test-failure", "--hypothesis", "ошибка конфигурации", "--attempt")
        self.update("--item", "S1", "--hypothesis", "ошибка окружения", "--attempt")
        blocker = self.read_state()["blockers"][0]
        self.assertEqual(blocker["series"][0]["attempts"], 2)
        self.assertEqual(blocker["series"][0]["hypothesis"], "ошибка окружения")

    def test_new_series_requires_exhaustion_and_basis(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--item", "S1", "--blocker", "test-failure", "--hypothesis", "первая", "--attempt")
        envelope = self.update("--item", "S1", "--new-hypothesis", "--hypothesis", "вторая")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("series-not-exhausted", codes(envelope))
        self.update("--item", "S1", "--attempt")
        envelope = self.update("--item", "S1", "--new-hypothesis", "--hypothesis", "вторая")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("series-basis", codes(envelope))
        envelope = self.update("--item", "S1", "--new-hypothesis", "--hypothesis", "вторая",
                               "--basis", "другая причина: журнал показывает ошибку сети")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(len(self.read_state()["blockers"][0]["series"]), 2)

    def test_series_limit_escalates_to_customer(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--item", "S1", "--blocker", "test-failure", "--hypothesis", "первая")
        for _ in range(2):
            self.update("--item", "S1", "--attempt")
        for index in range(2, 4):
            envelope = self.update("--item", "S1", "--new-hypothesis", "--hypothesis", f"серия-{index}",
                                   "--basis", "другая причина по журналу")
            self.assertEqual(envelope["status"], "ok", envelope)
            for _ in range(2):
                self.update("--item", "S1", "--attempt")
        blocker = self.read_state()["blockers"][0]
        self.assertEqual(len(blocker["series"]), 3)
        envelope = self.update("--item", "S1", "--new-hypothesis", "--hypothesis", "ещё одна",
                               "--basis", "ещё одна причина")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("series-limit", codes(envelope))
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "ask-customer")

    def test_resolving_blocker_keeps_history(self):
        self.init()
        self.plan("--item S1 --title Проверка --owner developer")
        self.update("--item", "S1", "--blocker", "stand-offline", "--hypothesis", "выключен", "--attempt")
        self.update("--item", "S1", "--resolve-blocker", "--basis", "стенд запущен")
        state = self.read_state()
        self.assertEqual(state["blockers"][0]["status"], "resolved")
        self.assertEqual(state["blockers"][0]["series"][0]["attempts"], 1)
        self.assertEqual(state["items"][0]["status"], "open")

    def test_update_without_changes_is_blocked(self):
        self.init()
        envelope = self.update()
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("nothing-to-update", codes(envelope))

    def test_expected_revision_conflict(self):
        self.init()
        state = self.read_state()
        envelope = self.update("--item", "S1", "--title", "Реализация", "--owner", "developer",
                               "--expected-revision", str(state["revision"] + 5))
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("state-invalid", codes(envelope))

    def test_journal_records_events(self):
        self.init()
        self.update("--item", "S1", "--title", "Реализация", "--owner", "developer")
        journal = self.state.parent / "events.jsonl"
        events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([event["event"] for event in events], ["init", "update"])
        self.assertTrue(all("revision" in event for event in events))

    def broken_state(self, **changes: object) -> None:
        state = self.read_state()
        state.update(changes)
        self.state.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    def test_cycle_is_not_saved(self):
        self.init()
        self.assertEqual(self.update("--item", "S1", "--title", "A", "--owner", "developer")["status"], "ok")
        self.assertEqual(self.update("--item", "S2", "--title", "B", "--owner", "developer",
                                     "--depends-on", "S1")["status"], "ok")
        envelope = self.update("--item", "S1", "--depends-on", "S2")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("state-invalid", codes(envelope))
        self.assertEqual(len(self.read_state()["items"]), 2)

    def test_unknown_dependency_is_not_saved(self):
        self.init()
        envelope = self.update("--item", "S1", "--title", "A", "--owner", "developer", "--depends-on", "S9")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("state-invalid", codes(envelope))

    def test_validate_detects_cycle_in_file(self):
        self.init()
        self.plan("--item S1 --title A --owner developer")
        state = self.read_state()
        state["items"].append({**state["items"][0], "id": "S2", "dependsOn": ["S1"]})
        state["items"][0]["dependsOn"] = ["S2"]
        self.state.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        envelope = self.cli("state", "validate")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("цикл зависимостей", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_validate_detects_unknown_status(self):
        self.init()
        self.plan("--item S1 --title A --owner developer")
        self.broken_state(status="finished")
        envelope = self.cli("state", "validate")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("неизвестное значение", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_checkpoint_and_recover(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.assertEqual(self.cli("state", "checkpoint", apply=True)["status"], "ok")
        broken = self.read_state()
        broken["items"][0]["status"] = "unknown"
        self.state.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.cli("state", "validate")["status"], "blocked")
        envelope = self.cli("state", "recover", apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(self.read_state()["items"][0]["status"], "open")

    def test_missing_state_is_blocked(self):
        envelope = self.cli("state", "next")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("state-invalid", codes(envelope))


class AcceptanceTests(AutonomyTestCase):

    def ready_order(self) -> None:
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--item", "S1", "--item-status", "done", "--evidence", "evidence/one.log")

    def test_can_finish_requires_order_artifacts(self):
        self.ready_order()
        verdict = self.cli("state", "can-finish")
        self.assertEqual(verdict["status"], "ok", verdict)

    def test_open_criterion_blocks_finish(self):
        self.ready_order()
        directory = self.order_dir(report=REPORT.replace("| FR-001 | AC-002 | T-001 | PASS | evidence/two.log |",
                                                          "| FR-001 | AC-002 | T-001 | UNVERIFIED | не проверялось |"))
        verdict = self.cli("state", "can-finish", "--order-dir", str(directory))
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("открыт критерий AC-002", json.dumps(verdict["checks"], ensure_ascii=False))

    def test_conflicting_verdicts_block_finish(self):
        self.ready_order()
        report = REPORT + "| FR-001 | AC-002 | T-001 | FAIL | evidence/two.log |\n"
        directory = self.order_dir(report=report)
        verdict = self.cli("state", "can-finish", "--order-dir", str(directory))
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("противоречивые вердикты AC-002", json.dumps(verdict["checks"], ensure_ascii=False))

    def test_dash_is_not_evidence(self):
        self.ready_order()
        report = REPORT.replace("evidence/two.log", "—")
        directory = self.order_dir(report=report)
        verdict = self.cli("state", "can-finish", "--order-dir", str(directory))
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("PASS без доказательства", json.dumps(verdict["checks"], ensure_ascii=False))

    def test_missing_evidence_file_blocks_finish(self):
        self.ready_order()
        directory = self.order_dir(evidence=False)
        verdict = self.cli("state", "can-finish", "--order-dir", str(directory))
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("файл доказательства не найден", json.dumps(verdict["checks"], ensure_ascii=False))

    def test_criteria_only_in_unfilled_document_block_finish(self):
        self.ready_order()
        directory = self.order_dir(proposal=PROPOSAL.replace("список заказов открывается", "<плейсхолдер>"))
        verdict = self.cli("state", "can-finish", "--order-dir", str(directory))
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("незаполненных документах", json.dumps(verdict["checks"], ensure_ascii=False))

    def test_confirmed_order_can_be_accepted(self):
        self.ready_order()
        directory = self.order_dir()
        verdict = self.cli("state", "can-finish", "--order-dir", str(directory))
        self.assertEqual(verdict["status"], "ok", verdict)
        envelope = self.cli("state", "transition", "--to", "verifying", "--order-dir", str(directory), apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        envelope = self.cli("state", "transition", "--to", "accepted", "--order-dir", str(directory), apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(self.read_state()["status"], "accepted")


class TransitionTests(AutonomyTestCase):

    def test_cancelled_order_stops(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = self.cli("state", "transition", "--to", "cancelled", apply=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("bad-transition", codes(envelope))
        envelope = self.cli("state", "transition", "--to", "cancelled", "--basis", "заказчик отменил", apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        decision = self.cli("state", "next")
        self.assertEqual(details(decision)["kind"], "stop")
        self.assertEqual(details(decision)["finish"], "нет")

    def test_terminal_order_does_not_transition(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.cli("state", "transition", "--to", "cancelled", "--basis", "отмена", apply=True)
        envelope = self.cli("state", "transition", "--to", "running", apply=True)
        self.assertEqual(envelope["status"], "blocked")

    def test_accepted_requires_readiness(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = self.cli("state", "transition", "--to", "accepted", apply=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("bad-transition", codes(envelope))

    def test_running_requires_plan(self):
        self.init()
        envelope = self.cli("state", "transition", "--to", "running", apply=True)
        self.assertEqual(envelope["status"], "blocked")


class ResumeTests(AutonomyTestCase):

    def test_resume_when_work_is_available(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = self.cli("resume", "check")
        self.assertEqual(details(envelope)["resume"], "resume")

    def test_wait_when_manager_is_active(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        envelope = run("resume", "check", "--root", str(self.root), "--state", str(self.state), "--manager-active")
        self.assertEqual(details(envelope)["resume"], "wait")

    def test_wait_when_agent_works(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.update("--assignment", "T-01", "--assignment-item", "S1")
        envelope = self.cli("resume", "check")
        self.assertEqual(details(envelope)["resume"], "wait")

    def test_stop_when_customer_decision_is_required(self):
        self.init()
        self.plan("--item S1 --title Нагрузка --owner developer")
        self.update("--item", "S1", "--blocker", "paid-resource", "--hypothesis", "нужен сервер")
        envelope = self.cli("resume", "check")
        self.assertEqual(details(envelope)["resume"], "stop")

    def test_stop_for_cancelled_order(self):
        self.init()
        self.plan("--item S1 --title Реализация --owner developer")
        self.cli("state", "transition", "--to", "cancelled", "--basis", "отмена", apply=True)
        envelope = self.cli("resume", "check")
        self.assertEqual(details(envelope)["resume"], "stop")


class UsageTests(AutonomyTestCase):

    def test_unknown_operation_is_usage_error(self):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "state", "unknown"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 64)

    def test_missing_operation_is_usage_error(self):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 64)

    def test_envelope_follows_common_contract(self):
        envelope = run("policy", "show", "--root", str(self.root))
        self.assertEqual(envelope["contract"], "harness-cli/1")
        for field in ("taskId", "operation", "status", "duration", "retryability", "dryRun",
                      "checks", "evidence", "artifacts", "changes", "blockers", "commands", "limits"):
            self.assertIn(field, envelope)


if __name__ == "__main__":
    unittest.main()
