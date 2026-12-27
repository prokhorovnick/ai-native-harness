"""Состав ролей и архитектурная компетенция designer (P05-02)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROLES = ["designer", "developer", "meta", "methodologist", "monitoring", "pm", "reverse-engineer"]


class RolesTest(unittest.TestCase):
    def setUp(self):
        self.tree = json.loads((ROOT / "skills" / "tree.json").read_text(encoding="utf-8"))

    def test_exactly_seven_roles(self):
        # Состав ролей фиксирован: семь ролей, утверждённых заказчиком, новых ролей нет.
        self.assertEqual(sorted(path.stem for path in (ROOT / "agents").glob("*.md")), ROLES)

    def test_architect_is_designer(self):
        # Архитектурная компетенция остаётся у designer: домен проектирования доступен только ему.
        self.assertEqual(self.tree["domains"]["design"]["roles"], ["designer"])
        design = [item["id"] for item in self.tree["skills"] if item["domain"] == "design" and item["status"] == "active"]
        self.assertEqual(sorted(design), ["design-component-specs", "design-enterprise", "design-research",
                                          "design-solution-arch", "design-ui"])
        self.assertEqual(self.tree["routes"]["product"]["design_required"], True)
        self.assertEqual(self.tree["routes"]["product"]["executor"], "developer")
        self.assertEqual(self.tree["routes"]["infra"]["design_required"], True)
        for role in ("pm", "developer", "methodologist", "meta", "monitoring"):
            self.assertNotIn(role, self.tree["domains"]["design"]["roles"])
        self.assertEqual(self.tree["skill_access"], {"methodologist": "*"})


if __name__ == "__main__":
    unittest.main()
