"""Триггерные наборы скиллов: полнота, формат и соответствие доступам.

Каждый активный скилл дерева обязан иметь набор `tests/skills/<id>/trigger-set.json`
с положительными и близкими отрицательными запросами; домен скилла должен быть
доступен хотя бы одной роли из `agents/`.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts"))

import run_trigger_evals  # noqa: E402

TREE = json.loads((ROOT / "skills" / "tree.json").read_text(encoding="utf-8"))
ACTIVE = [item for item in TREE["skills"] if item.get("status") == "active"]
DOMAINS = TREE.get("domains") or {}
ROLES = {path.stem for path in (ROOT / "agents").glob("*.md")}


class TriggerSetsTest(unittest.TestCase):
    def test_every_active_skill_has_a_set(self):
        missing = [item["id"] for item in ACTIVE if not (ROOT / "tests" / "skills" / item["id"] / "trigger-set.json").is_file()]
        self.assertEqual(missing, [], f"нет триггерного набора: {missing}")

    def test_sets_have_positive_and_negative_queries(self):
        for item in ACTIVE:
            path = ROOT / "tests" / "skills" / item["id"] / "trigger-set.json"
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(skill=item["id"]):
                self.assertIsInstance(data, list)
                self.assertGreaterEqual(len(data), 6)
                queries = [row.get("query") for row in data]
                self.assertTrue(all(isinstance(query, str) and query.strip() for query in queries))
                self.assertEqual(len(set(queries)), len(queries), "дубликаты запросов в наборе")
                flags = {row.get("should_trigger") for row in data}
                self.assertEqual(flags, {True, False}, "нужны и положительные, и отрицательные запросы")
                self.assertGreaterEqual(sum(1 for row in data if row["should_trigger"]), 2)
                self.assertGreaterEqual(sum(1 for row in data if not row["should_trigger"]), 2)

    def test_skill_domain_is_available_to_roles(self):
        for item in ACTIVE:
            with self.subTest(skill=item["id"]):
                domain = DOMAINS.get(item.get("domain"))
                self.assertIsNotNone(domain, f"домен {item.get('domain')} не описан в дереве")
                roles = set(domain.get("roles") or [])
                self.assertTrue(roles, "у домена нет ролей")
                self.assertLessEqual(roles, ROLES, "роль домена отсутствует в agents/")

    def test_runner_resolves_every_skill(self):
        for item in ACTIVE:
            with self.subTest(skill=item["id"]):
                path = run_trigger_evals.skill_path(item["id"])
                self.assertIsNotNone(path, f"раннер не находит скилл {item['id']}")
                self.assertTrue((path / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
