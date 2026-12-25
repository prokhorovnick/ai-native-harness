import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_contracts import check_task, check_acceptance  # noqa: E402


def task():
    return {
        "id": "T1", "route": "infra", "owner": "developer", "scale": "small",
        "goal": "Перезагрузить стенд", "scope": ["vm-1"], "criteria": ["Служба доступна"],
        "inputs": [], "output": "Отчёт проверки", "stop": {"attempts": 2, "hours": 2},
        "design": {"path": "design/reboot.md", "revision": "v1", "author": "designer"},
        "plan": {"id": "P-1", "step": "S2"}, "panel": "available",
    }


class Contracts(unittest.TestCase):
    def test_valid_infrastructure_task(self):
        self.assertEqual(check_task(task()), [])

    def test_no_trivial_bypass(self):
        value = task()
        value.pop("design")
        value["trivial"] = True
        errors = check_task(value)
        self.assertIn("для реализации product/infra нужно поле «Решение designer»", errors)
        self.assertIn("неизвестное поле «trivial»", errors)

    def test_path_alone_is_not_a_design(self):
        value = task()
        value["design"] = {"path": "anything.md"}
        errors = check_task(value)
        self.assertIn("решение designer должен подготовить designer", errors)
        self.assertIn("«Решение designer» должно указывать версию артефакта", errors)

    def test_open_question_blocks_execution(self):
        value = task()
        value["design"]["unresolved"] = ["Какая ВМ?"]
        self.assertIn("решение с открытыми вопросами неприменимо", check_task(value))

    def test_task_does_not_expand_rights(self):
        value = task()
        value["permissions"] = ["shell"]
        self.assertIn("неизвестное поле «permissions»", check_task(value))

    def test_inputs_must_be_versioned_artifacts(self):
        value = task()
        value["inputs"] = [{"path": "design/reboot.md", "revision": "актуальная"}]
        self.assertIn("без версии", check_task(value)[0])
        value["inputs"] = [{"path": "design/reboot.md", "revision": "v1"}]
        self.assertEqual(check_task(value), [])

    def test_panel_unavailable_does_not_invent_plan(self):
        value = task()
        value["panel"] = "unavailable"
        self.assertIn("панель недоступна: в поле «План» только «нет», без идентификатора и пояснений", check_task(value))
        value["plan"] = None
        self.assertEqual(check_task(value), [])

    def test_research_does_not_require_change_design(self):
        value = task()
        value.update(route="research", owner="designer", basis="research")
        value.pop("design")
        self.assertEqual(check_task(value), [])

    def test_harness_has_direct_route(self):
        value = task()
        value.update(route="harness", owner="methodologist", basis="harness")
        value.pop("design")
        self.assertEqual(check_task(value), [])

    def test_success_needs_evidence_and_coverage(self):
        result = {"taskId": "T1", "status": "accepted", "criteria": []}
        self.assertIn("вердикт должен быть на каждый критерий поручения", check_acceptance(task(), result))
        result["criteria"] = [{"criterion": "Служба доступна", "verdict": "passed"}]
        self.assertIn("критерий «Служба доступна» принят без доказательства", check_acceptance(task(), result))
        result["criteria"][0]["evidence"] = "checks/service.txt"
        self.assertEqual(check_acceptance(task(), result), [])

    def test_unverified_is_not_success(self):
        result = {"taskId": "T1", "status": "accepted", "criteria": [
            {"criterion": "Служба доступна", "verdict": "unverified"}]}
        self.assertIn("статус «accepted» при непройденном критерии", check_acceptance(task(), result))
        partial = copy.deepcopy(result)
        partial["status"] = "blocked"
        self.assertEqual(check_acceptance(task(), partial), [])

    def test_duplicate_evidence_does_not_cover_missing_criterion(self):
        entry = {"criterion": "Служба доступна", "verdict": "passed", "evidence": "log"}
        result = {"taskId": "T1", "status": "accepted", "criteria": [entry, entry]}
        errors = check_acceptance(task(), result)
        self.assertIn("критерии в вердикте повторяются", errors)
        self.assertIn("вердикт должен быть на каждый критерий поручения", errors)

    def test_verdict_for_another_task(self):
        result = {"taskId": "T2", "status": "blocked", "criteria": [
            {"criterion": "Служба доступна", "verdict": "failed", "evidence": "log"}]}
        self.assertIn("вердикт относится к другому поручению", check_acceptance(task(), result))


if __name__ == "__main__":
    unittest.main()
