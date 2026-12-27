"""Реестр покрытия требований и контрольные фикстуры."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COVERAGE = ROOT / "tests" / "coverage.json"
FIXTURES = ROOT / "tests" / "fixtures"

EXPECTED_COUNTS = {"P": 91, "S": 6, "U": 5, "A": 4, "N": 12, "E": 10}
ID_PATTERN = re.compile(r"^(P0[1-8]-\d\d|S0[1-6]-\d\d|U\d\d|A\d\d|N\d\d|E\d\d)$")
BP_PATTERN = re.compile(r"^BP\d\d$")
ALLOWED_STATUS = {"planned", "implemented", "verified", "blocked"}


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(COVERAGE.read_text(encoding="utf-8"))
        self.ids = self.data["ids"]

    def test_ids_are_unique_and_complete(self):
        ids = [item["id"] for item in self.ids]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 128)
        counts = {}
        for item_id in ids:
            self.assertRegex(item_id, ID_PATTERN)
            counts[item_id[0]] = counts.get(item_id[0], 0) + 1
        self.assertEqual(counts, EXPECTED_COUNTS)

    def test_entries_are_well_formed(self):
        for item in self.ids:
            self.assertIn(item["kind"], {"scenario", "unit", "live"}, item["id"])
            self.assertIn(item["status"], ALLOWED_STATUS, item["id"])
            self.assertTrue(item["title"].strip(), item["id"])
            for bp in item["bp"]:
                self.assertRegex(bp, BP_PATTERN, item["id"])

    def test_existing_scenarios_exist_and_no_orphans(self):
        scenarios = {path.stem for path in (ROOT / "tests" / "scenarios").glob("*.json")}
        referenced = set()
        for item in self.ids:
            for name in item["existing"]:
                self.assertIn(name, scenarios, f"{item['id']}: {name}")
                referenced.add(name)
            for check in item.get("checks", []):
                if not check.startswith(("tests/", "doc:", "zephyr:")):
                    self.assertIn(check, scenarios, f"{item['id']}: {check}")
                    referenced.add(check)
        self.assertEqual(scenarios - referenced, set())

    def test_every_id_has_checks(self):
        for item in self.ids:
            self.assertTrue(item.get("checks"), f"{item['id']}: нет проверок")
            for name in item["existing"]:
                self.assertTrue((ROOT / "tests" / "scenarios" / f"{name}.json").is_file(), f"{item['id']}: {name}")

    def test_checks_resolve(self):
        sys.path.insert(0, str(ROOT / "tests"))
        loader = unittest.TestLoader()
        zephyr = Path("/data/projects/zephyr")
        for item in self.ids:
            for check in item["checks"]:
                if check.startswith("tests/"):
                    path, cls, method = check.split("::")
                    module = __import__(path.split("/")[-1][:-3])
                    # Ссылка на несуществующий метод недопустима: загрузчик создаёт объект ошибки,
                    # который нельзя принять за найденный тест.
                    self.assertTrue(hasattr(module, cls), f"{check}: нет класса {cls}")
                    self.assertTrue(hasattr(getattr(module, cls), method), f"{check}: нет метода {method}")
                    suite = loader.loadTestsFromName(method, getattr(module, cls))
                    self.assertEqual(suite.countTestCases(), 1, check)
                    self.assertTrue(any(isinstance(item, unittest.TestCase) for item in suite), check)
                elif check.startswith("doc:"):
                    self.assertTrue((ROOT / check[4:]).exists(), check)
                elif check.startswith("zephyr:"):
                    if zephyr.is_dir():
                        self.assertTrue((zephyr / check[7:]).exists(), check)
                else:
                    self.assertTrue((ROOT / "tests" / "scenarios" / f"{check}.json").is_file(), check)

    def test_process_ids_follow_the_process_map(self):
        for item in self.ids:
            if item["id"][0] == "P":
                self.assertEqual(item["process"], item["id"][:3], item["id"])
            elif item["id"][0] == "S":
                self.assertEqual(item["process"], item["id"][:3], item["id"])
            else:
                self.assertEqual(item["process"], item["id"][0], item["id"])


class FixturesTest(unittest.TestCase):
    def test_profiles_are_valid_json(self):
        for name in ("minimal", "web", "mobile", "broken"):
            data = json.loads((FIXTURES / "profiles" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertIn("product", data)

    def test_contract_fixtures(self):
        valid = json.loads((FIXTURES / "contracts" / "task-valid.json").read_text(encoding="utf-8"))
        self.assertEqual(valid["design"]["author"], "designer")
        for name in ("task-no-design", "task-empty-criteria", "task-bad-owner", "task-unresolved"):
            broken = json.loads((FIXTURES / "contracts" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertNotEqual(broken, valid, name)
        verdict = json.loads((FIXTURES / "contracts" / "verdict-valid.json").read_text(encoding="utf-8"))
        self.assertEqual({item["criterion"] for item in verdict["criteria"]}, set(valid["criteria"]))

    def test_python_fixture_passes_its_tests(self):
        import subprocess
        import sys

        project = FIXTURES / "projects" / "python-service"
        proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=project,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_javascript_fixture_passes_its_tests(self):
        import shutil
        import subprocess

        if shutil.which("node") is None:
            self.skipTest("нет node")
        project = FIXTURES / "projects" / "js-app"
        proc = subprocess.run(["node", "--test", "test/"], cwd=project, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_no_fixture_contains_project_specific_values(self):
        forbidden = re.compile(r"(?i)\b(aidi|iadi|broker-vm|calc-desktop|nj3-llm|kz-llm)\b|(?:31\.57\.19|93\.183\.72|78\.140\.245|188\.227\.59)\.")
        for path in FIXTURES.rglob("*"):
            if path.is_file():
                self.assertIsNone(forbidden.search(path.read_text(encoding="utf-8", errors="ignore")), str(path))


if __name__ == "__main__":
    unittest.main()
