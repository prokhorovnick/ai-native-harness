import copy
import unittest
from check_contracts import check_task, check_acceptance


def task():
    return {
        "id": "T1", "goal": "Перезагрузить стенд", "scope": "vm-1",
        "route": "infra", "owner": "developer", "criteria": ["Служба доступна"],
        "inputs": [], "output": "Отчёт проверки", "stop": "2 попытки / 2 часа",
        "design": {"path": "design/reboot.md", "version": "1", "author": "designer",
                   "scope": "vm-1", "applicability_evidence": "IP, UUID и версия совпадают",
                   "unresolved": []},
    }


class Contracts(unittest.TestCase):
    def test_valid_infrastructure_task(self):
        self.assertEqual(check_task(task()), [])

    def test_no_trivial_bypass(self):
        value = task()
        value.pop("design")
        value["trivial"] = True
        self.assertIn("design:required", check_task(value))

    def test_path_alone_is_not_a_design(self):
        value = task()
        value["design"] = {"path": "anything.md"}
        self.assertIn("design:author", check_task(value))
        self.assertIn("design:missing:applicability_evidence", check_task(value))

    def test_open_question_blocks_execution(self):
        value = task()
        value["design"]["unresolved"] = ["Какая ВМ?"]
        self.assertIn("design:unresolved", check_task(value))

    def test_research_does_not_require_change_design(self):
        value = task()
        value.update(route="research", owner="designer")
        value.pop("design")
        self.assertEqual(check_task(value), [])

    def test_harness_has_direct_route(self):
        value = task()
        value.update(route="harness", owner="methodologist")
        value.pop("design")
        self.assertEqual(check_task(value), [])

    def test_success_needs_evidence_and_coverage(self):
        result = {"task_id": "T1", "status": "accepted", "criteria": []}
        self.assertIn("result:coverage", check_acceptance(task(), result))
        result["criteria"] = [{"criterion": "Служба доступна", "verdict": "passed"}]
        self.assertIn("result:evidence", check_acceptance(task(), result))
        result["criteria"][0]["evidence"] = "checks/service.txt"
        self.assertEqual(check_acceptance(task(), result), [])

    def test_unverified_is_not_success(self):
        result = {"task_id": "T1", "status": "accepted", "criteria": [
            {"criterion": "Служба доступна", "verdict": "unverified"}]}
        self.assertIn("result:false_success", check_acceptance(task(), result))
        partial = copy.deepcopy(result)
        partial["status"] = "blocked"
        self.assertEqual(check_acceptance(task(), partial), [])

    def test_duplicate_evidence_does_not_cover_missing_criterion(self):
        entry = {"criterion": "Служба доступна", "verdict": "passed", "evidence": "log"}
        result = {"task_id": "T1", "status": "accepted", "criteria": [entry, entry]}
        self.assertIn("result:coverage", check_acceptance(task(), result))


if __name__ == "__main__":
    unittest.main()
