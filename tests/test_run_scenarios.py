"""Возобновление прогона сценариев: условия прогона и пригодность сохранённой трассы."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import run_scenarios as scenarios  # noqa: E402


def trace(model: str) -> dict:
    return {"model": model, "agent_registered": True, "stopped_early": False, "error": None, "duration_seconds": 1.0,
            "tokens": {}, "skills_used": [], "isolation": {"violations": []}, "tools": [], "children": [],
            "deliveries": [], "artifacts": [], "syntax": [], "text": "", "full_text": ""}


class ConditionsTest(unittest.TestCase):
    def _root(self, tmp: str) -> Path:
        root = Path(tmp)
        (root / "skills" / "office").mkdir(parents=True)
        (root / "agents").mkdir()
        (root / "skills" / "office" / "SKILL.md").write_text("one", encoding="utf-8")
        (root / "agents" / "pm.md").write_text("pm", encoding="utf-8")
        return root

    def test_tree_id_changes_with_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            first = scenarios.tree_id(root, "current")
            (root / "skills" / "office" / "SKILL.md").write_text("two", encoding="utf-8")
            self.assertNotEqual(first, scenarios.tree_id(root, "current"))

    def test_conditions_cover_model_and_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            scenario = root / "S.json"
            scenario.write_text('{"id": "S"}', encoding="utf-8")
            base = scenarios.conditions(root, scenario, "current", "provider/model")
            self.assertEqual(base, scenarios.conditions(root, scenario, "current", "provider/model"))
            self.assertNotEqual(base, scenarios.conditions(root, scenario, "current", "provider/other"))
            scenario.write_text('{"id": "S", "timeout": 60}', encoding="utf-8")
            self.assertNotEqual(base, scenarios.conditions(root, scenario, "current", "provider/model"))

    def test_stale_reason(self):
        current = {"tree": "t", "model": "m", "scenario": "s", "harness": "h"}
        self.assertEqual(scenarios.stale_reason(dict(current), current), "")
        self.assertEqual(scenarios.stale_reason(None, current), "условия прогона не записаны")
        self.assertEqual(scenarios.stale_reason(dict(current, model="other"), current), "изменены: модель")
        self.assertEqual(scenarios.stale_reason(dict(current, tree="x", harness="y"), current), "изменены: дерево, оснастка")


class ResumeTest(unittest.TestCase):
    def _prepare(self, tmp: str, saved_model: str | None) -> tuple[Path, Path, Path]:
        root = Path(tmp)
        (root / "tests" / "scenarios").mkdir(parents=True)
        (root / "skills").mkdir()
        (root / "agents").mkdir()
        scenario_path = root / "tests" / "scenarios" / "S01.json"
        scenario_path.write_text('{"id": "S01", "assert": []}', encoding="utf-8")
        out = root / "out"
        run_dir = out / "S01" / "run-1"
        run_dir.mkdir(parents=True)
        (run_dir / "trace.json").write_text(json.dumps(trace("old")), encoding="utf-8")
        if saved_model is not None:
            current = scenarios.conditions(root, scenario_path, "current", saved_model)
            (run_dir / "conditions.json").write_text(json.dumps(current), encoding="utf-8")
        return root, scenario_path, out

    def _run(self, root: Path, scenario_path: Path, out: Path, model: str) -> dict:
        return scenarios.run_one({"id": "S01", "assert": []}, "current", out, model, 1, True, scenario_path, root)

    def test_same_conditions_reuse_existing_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, scenario_path, out = self._prepare(tmp, "m")
            original = scenarios.runner.run_scenario
            scenarios.runner.run_scenario = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("прогон не должен запускаться"))
            try:
                result = self._run(root, scenario_path, out, "m")
            finally:
                scenarios.runner.run_scenario = original
            self.assertTrue(result["passed"])
            self.assertFalse(result["infra"])
            self.assertNotIn("stale", result)

    def test_changed_model_reruns_and_records_conditions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, scenario_path, out = self._prepare(tmp, "m")
            calls: list[str] = []

            def fake(scenario: dict, tree: str, run_dir: Path, model: str | None) -> dict:
                calls.append(str(model))
                (run_dir / "trace.json").write_text(json.dumps(trace(str(model))), encoding="utf-8")
                return trace(str(model))

            original = scenarios.runner.run_scenario
            scenarios.runner.run_scenario = fake
            try:
                result = self._run(root, scenario_path, out, "new")
            finally:
                scenarios.runner.run_scenario = original
            self.assertEqual(calls, ["new"])
            self.assertEqual(result["stale"], "изменены: модель")
            saved = json.loads((out / "S01" / "run-1" / "conditions.json").read_text(encoding="utf-8"))
            self.assertEqual(saved, scenarios.conditions(root, scenario_path, "current", "new"))

    def test_missing_conditions_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, scenario_path, out = self._prepare(tmp, None)
            original = scenarios.runner.run_scenario
            scenarios.runner.run_scenario = lambda scenario, tree, run_dir, model: trace(str(model))
            try:
                result = self._run(root, scenario_path, out, "m")
            finally:
                scenarios.runner.run_scenario = original
            self.assertEqual(result["stale"], "условия прогона не записаны")


if __name__ == "__main__":
    unittest.main()
