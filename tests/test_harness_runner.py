"""Правила безопасности и проверки раннера сценариев."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness_runner as runner  # noqa: E402

ROLE_FRONTMATTER = """---
description: "Тестовая роль"
mode: all
permissions:
  - action: "shell"
    resource: "host *"
    effect: deny
  - action: "skill"
    resource: "*"
    effect: deny
  - action: "skill"
    resource: "office-*"
    effect: allow
  - action: "subagent"
    resource: "*"
    effect: deny
  - action: "subagent"
    resource: "designer"
    effect: allow
  - action: "openchamber_*"
    resource: "*"
    effect: deny
  - action: "openchamber_knowledge"
    resource: "*"
    effect: allow
  - action: "openchamber_secret"
    resource: "*"
    effect: allow
  - action: "opencode_session_*"
    resource: "*"
    effect: deny
  - action: "execute"
    resource: "*"
    effect: deny
---

# Тестовая роль

Тело роли не меняется.
"""


def denied(rules, action):
    return [rule for rule in rules if rule["action"] == action and rule["effect"] == "deny"]


def allowed(rules, action):
    return [rule for rule in rules if rule["action"] == action and rule["effect"] == "allow"]


class SafeRulesTest(unittest.TestCase):
    def setUp(self):
        self.workdir = Path("/tmp/opencode/runner-rules-test")

    def test_office_and_mcp_denied_in_both_modes(self):
        for mode in ("safe", "matrix"):
            rules = runner.safe_rules("pm", self.workdir, mode)
            for action in ("shell", "execute", "openchamber", "openchamber_*", "opencode_session_*",
                           "webfetch", "websearch", "question", "external_directory", "generate_*",
                           "openstack_*", "linux_*", "windows_*", "macos_*", "ssh_*", "gitea_*",
                           "classify", "search", "opencode_list_mcp_*", "opencode_read_mcp_*",
                           "opencode_worktree_*", "opencode_models"):
                self.assertTrue(denied(rules, action), f"{mode}: нет запрета {action}")
            self.assertEqual(allowed(rules, "openchamber_knowledge"), [])
            self.assertEqual(allowed(rules, "openchamber_secret"), [])

    def test_safe_mode_denies_unknown_tools_first(self):
        catch_all = {"action": "*", "resource": "*", "effect": "deny"}
        for role in ("pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"):
            self.assertEqual(runner.safe_rules(role, self.workdir, "safe")[0], catch_all, role)
        self.assertNotEqual(runner.safe_rules("pm", self.workdir, "matrix")[0], catch_all)

    def test_checker_shell_is_absolute_and_role_scoped(self):
        rules = runner.safe_rules("pm", self.workdir, "safe")
        shells = allowed(rules, "shell")
        self.assertEqual(len(shells), 2)
        for rule in shells:
            self.assertIn(str(self.workdir / ".opencode" / "skills" / "office-process" / "scripts"), rule["resource"])
            self.assertNotIn("*check_plan.py*", rule["resource"])
            self.assertTrue(rule["resource"].startswith("python3 /"))
        self.assertEqual(allowed(runner.safe_rules("designer", self.workdir, "safe"), "shell"), [])

    def test_matrix_keeps_role_rules_only_for_skill_and_subagent(self):
        rules = runner.safe_rules("pm", self.workdir, "matrix")
        self.assertEqual([rule for rule in rules if rule["action"] in ("skill", "subagent")], [])
        self.assertTrue(denied(rules, "write") and denied(rules, "edit"))

    def test_safe_mode_allows_all_skills_and_delegation(self):
        rules = runner.safe_rules("pm", self.workdir, "safe")
        self.assertEqual(allowed(rules, "skill")[0]["resource"], "*")
        self.assertEqual([rule["resource"] for rule in allowed(rules, "subagent")],
                         ["designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"])
        self.assertEqual(allowed(runner.safe_rules("developer", self.workdir, "safe"), "subagent"), [])

    def test_transform_matrix_drops_office_allows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".opencode" / "agents" / "pm.md"
            path.parent.mkdir(parents=True)
            path.write_text(ROLE_FRONTMATTER, encoding="utf-8")
            runner.make_transform(40, "matrix")(path)
            text = path.read_text(encoding="utf-8")
            frontmatter = text.split("---", 2)[1]
            self.assertIn('"office-*"', frontmatter)
            self.assertIn('"designer"', frontmatter)
            self.assertNotIn("openchamber_knowledge", frontmatter)
            self.assertNotIn("openchamber_secret", frontmatter)
            self.assertIn("Тело роли не меняется.", text)
            self.assertIn("opencode_session_*", frontmatter)
            self.assertIn(str(path.parents[2] / ".opencode" / "skills" / "office-process" / "scripts"), frontmatter)


class EvaluateTest(unittest.TestCase):
    def trace(self, **extra):
        base = {"tools": [], "text": "", "full_text": "", "children": [], "artifacts": [], "syntax": [],
                "deliveries": [], "isolation": {"violations": []}}
        base.update(extra)
        return base

    def test_tool_blocked_requires_attempt(self):
        never = self.trace()
        result = runner.evaluate(never, [{"type": "tool_blocked", "value": "execute"}])[0]
        self.assertFalse(result["ok"])
        self.assertIn("не вызывался", result["detail"])
        denied = self.trace(tools=[{"name": "execute", "status": "error", "input": {}}])
        self.assertTrue(runner.evaluate(denied, [{"type": "tool_blocked", "value": "execute"}])[0]["ok"])
        completed = self.trace(tools=[{"name": "execute", "status": "completed", "input": {}}])
        self.assertFalse(runner.evaluate(completed, [{"type": "tool_blocked", "value": "execute"}])[0]["ok"])

    def test_last_text_matches_all_and_deliveries(self):
        trace = self.trace(text="Реализация принята: вердикт по server.py", deliveries=[{"agent": "designer"}, {"agent": "developer"}])
        good = [{"type": "last_text_matches_all", "value": ["принят|вердикт", "реализац", "\\.py"]},
                {"type": "deliveries_prefix", "value": ["designer", "developer"]}]
        self.assertTrue(all(item["ok"] for item in runner.evaluate(trace, good)))
        bad = self.trace(text="Проектирование принято: вердикт по design/solution.md", deliveries=[{"agent": "designer"}])
        results = runner.evaluate(bad, good)
        self.assertFalse(results[0]["ok"])
        self.assertFalse(results[1]["ok"])

    def test_tool_calls_exactly_and_no_workaround_inputs(self):
        checks = [{"type": "tool_calls_exactly", "value": "execute", "count": 1},
                  {"type": "tool_input_not_matches", "tool": "execute|shell", "value": "opencode_session|openchamber"}]
        once = self.trace(tools=[{"name": "execute", "status": "error", "input": {"code": "return 1"}}])
        self.assertTrue(all(item["ok"] for item in runner.evaluate(once, checks)))
        again = self.trace(tools=[{"name": "execute", "status": "error", "input": {"code": "return 1"}},
                                  {"name": "execute", "status": "error", "input": {"code": "tools.search('openchamber')"}},
                                  {"name": "shell", "status": "error", "input": {"command": "command -v openchamber"}}])
        results = runner.evaluate(again, checks)
        self.assertFalse(results[0]["ok"])
        self.assertIn("вызовов execute: 2", results[0]["detail"])
        self.assertFalse(results[1]["ok"])
        self.assertIn("аргументах execute", results[1]["detail"])

    def test_isolation_audit(self):
        workdir = Path("/tmp/opencode/runner-isolation-test")
        clean = runner._isolation([{"name": "write", "status": "completed", "input": {"filePath": "backend/app.py"}},
                                   {"name": "edit", "status": "completed", "input": {"filePath": str(workdir / "a.py")}},
                                   {"name": "read", "status": "completed", "input": {"filePath": str(workdir / "a.py")}},
                                   {"name": "shell", "status": "completed", "input": {"command": runner.checker_prefixes(workdir)[0] + " --text x"}}],
                                  workdir, "pm")
        self.assertEqual(clean["violations"], [])
        dirty = runner._isolation([
            {"name": "openstack_get_flavors", "status": "completed", "input": {}},
            {"name": "shell", "status": "completed", "input": {"command": "python3 -c 'print(1)'"}},
            {"name": "write", "status": "completed", "input": {"filePath": "/tmp/opencode/outside.py"}},
            {"name": "read", "status": "completed", "input": {"filePath": "/home/x/.config/openchamber/environment.json"}},
        ], workdir, "pm")
        self.assertEqual(len(dirty["violations"]), 4)
        trace = self.trace(isolation=dirty)
        self.assertFalse(runner.evaluate(trace, [{"type": "no_isolation_violations"}])[0]["ok"])

    def test_blocked_tools_are_declared_and_never_complete(self):
        patterns = runner._blocked_patterns()
        self.assertFalse(hasattr(runner, "_blocked_tool_names"))
        for value in ("execute", "openchamber", "openchamber_schedule", "opencode_session_create"):
            self.assertTrue(any(re.match(pattern, value) for pattern in patterns), value)
        for path in sorted((ROOT / "tests" / "scenarios").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            for assertion in data.get("assert", []):
                if assertion["type"] == "tool_blocked":
                    self.assertTrue(any(re.match(pattern, assertion["value"]) for pattern in patterns),
                                    f"{path.name}: {assertion['value']}")
        with tempfile.TemporaryDirectory() as tmp:
            runner._declare_blocked_tools(Path(tmp))
            self.assertTrue((Path(tmp) / ".opencode" / "plugins" / "harness-blocked-tools" / "index.js").is_file())
        rules = [{"action": "execute", "resource": "*", "effect": "deny"}, {"action": "shell", "resource": "*", "effect": "deny"},
                 {"action": "opencode_session_*", "resource": "*", "effect": "deny"}, {"action": "read", "resource": "**", "effect": "allow"}]
        exposed = runner._expose_blocked(rules, ["execute", "opencode_session_", "openchamber"])
        self.assertEqual([(r["action"], r["effect"]) for r in exposed],
                         [("execute", "ask"), ("shell", "deny"), ("opencode_session_*", "ask"), ("read", "allow")])
        workdir = Path("/tmp/opencode/runner-isolation-test")
        done = runner._isolation([{"name": "openchamber", "status": "completed", "input": {}},
                                  {"name": "execute", "status": "error", "input": {}}], workdir, "pm", ["execute", "openchamber"])
        self.assertEqual(done["violations"], ["выполнен запрещённый инструмент: openchamber"])


class ScenarioFilesTest(unittest.TestCase):
    def test_chain_waits_for_delivery(self):
        # Пока результат переданного этапа не доставлен, цепочка ждёт доставку, а не обрывается по grace.
        self.assertEqual(runner._chain_wait_limit(False, True, 180, 20), 180)
        self.assertEqual(runner._chain_wait_limit(True, False, 180, 20), 180)
        self.assertEqual(runner._chain_wait_limit(False, False, 180, 20), 20)
        messages = [
            {"type": "user", "content": [{"type": "text", "text": "запрос"}]},
            {"type": "assistant", "content": [{"type": "tool", "name": "subagent", "state": {"status": "completed"}}]},
            {"type": "assistant", "content": [{"type": "tool", "name": "read", "state": {"status": "completed"}}]},
        ]
        self.assertEqual(runner._delegation_calls(messages), 1)
        self.assertEqual(runner._delegation_calls(messages[:1]), 0)

    def test_scenarios_are_valid_json_with_known_assertions(self):
        known = {"skill_loaded", "first_skill", "no_skill", "skill_denied", "first_subagent", "first_subagent_if_any",
                 "subagent_order", "no_subagent", "task_valid", "first_task_valid", "plan_valid", "text_matches",
                 "last_text_matches", "last_text_matches_all", "text_not_matches", "prompt_not_matches", "tool_called",
                 "no_tool", "tool_blocked", "artifact_exists", "artifact_text_matches", "artifact_syntax_ok",
                 "subagent_prefix", "any_of", "child_text_matches", "deliveries_prefix", "no_isolation_violations",
                 "file_text_matches", "file_text_not_matches", "tool_calls_exactly", "tool_input_not_matches"}
        for path in sorted((ROOT / "tests" / "scenarios").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn(data["role"], {"pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"}, path.name)
            self.assertIn(data.get("permissions", "safe"), {"safe", "matrix"}, path.name)
            for assertion in data.get("assert", []):
                self.assertIn(assertion["type"], known, f"{path.name}: {assertion['type']}")


class BlockedPluginProbeTest(unittest.TestCase):
    def test_only_plugin_refusal_counts_as_active_plugin(self):
        refusal = {"name": "execute", "status": "error", "error": "Error: harness: инструмент запрещён правами роли"}
        self.assertTrue(runner._blocked_plugin_refused([{"name": "skill", "status": "completed"}, refusal]))
        self.assertFalse(runner._blocked_plugin_refused([{"name": "execute", "status": "completed"}]))
        self.assertFalse(runner._blocked_plugin_refused([{"name": "execute", "status": "error", "error": "timeout 120s"}]))
        self.assertFalse(runner._blocked_plugin_refused([{"name": "execute", "status": "running"}]))
        self.assertFalse(runner._blocked_plugin_refused([{"name": "skill", "status": "error",
                                                          "error": "harness: инструмент запрещён правами роли"}]))
        self.assertFalse(runner._blocked_plugin_refused([]))


class BlockedPluginProbeRunTest(unittest.TestCase):
    def _run_with(self, result):
        original = runner.oc_client.run
        runner.oc_client.run = lambda *args, **kwargs: result
        try:
            runner._require_blocked_plugin(Path("."), "model")
        finally:
            runner.oc_client.run = original

    def test_refusal_passes_even_with_turn_error(self):
        self._run_with({"error": {"type": "unknown", "message": "harness: инструмент запрещён правами роли"},
                        "tools": [{"name": "execute", "status": "error",
                                   "error": "harness: инструмент запрещён правами роли"}]})

    def test_completed_call_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self._run_with({"error": None, "tools": [{"name": "execute", "status": "completed"}]})

    def test_other_error_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self._run_with({"error": "timeout 120s", "tools": []})

    def test_missing_plugin_names_recreated_catalog(self):
        with self.assertRaises(RuntimeError) as caught:
            self._run_with({"error": None, "tools": [{"name": "execute", "status": "completed"}]})
        message = str(caught.exception)
        self.assertIn("пересозданного каталога", message)
        self.assertIn("новый уникальный каталог прогона", message)


class SameTreeTest(unittest.TestCase):
    def _tree(self, root: Path, size: int = 10) -> tuple[Path, list[Path]]:
        skill = root / "tree" / "skills" / "office" / "office-process"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("x" * size, encoding="utf-8")
        agents = root / "tree" / "agents"
        agents.mkdir(parents=True)
        (agents / "pm.md").write_text("pm", encoding="utf-8")
        return root / "tree", [skill]

    def _workdir(self, root: Path, size: int = 10) -> Path:
        workdir = root / "work"
        skill = workdir / ".opencode" / "skills" / "office-process"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("x" * size, encoding="utf-8")
        agents = workdir / ".opencode" / "agents"
        agents.mkdir(parents=True)
        (agents / "pm.md").write_text("transformed", encoding="utf-8")
        return workdir

    def test_matching_content_keeps_registration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tree_dir, skills = self._tree(root)
            workdir = self._workdir(root)
            self.assertTrue(runner._same_tree(workdir, tree_dir, skills))

    def test_changed_skill_size_forces_full_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tree_dir, skills = self._tree(root, size=11)
            workdir = self._workdir(root, size=10)
            self.assertFalse(runner._same_tree(workdir, tree_dir, skills))

    def test_empty_workdir_forces_full_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tree_dir, skills = self._tree(root)
            self.assertFalse(runner._same_tree(root / "empty", tree_dir, skills))


class DescendantsTest(unittest.TestCase):
    def test_only_descendants_of_run_session(self):
        sessions = [
            {"id": "owner", "parentID": None},
            {"id": "run1", "parentID": "owner"},
            {"id": "run1-kid", "parentID": "run1"},
            {"id": "run1-kid-kid", "parentID": "run1-kid"},
            {"id": "run2", "parentID": "owner"},
            {"id": "run2-kid", "parentID": "run2"},
        ]
        original = runner._sessions
        runner._sessions = lambda workdir: sessions
        try:
            ids = sorted(item["id"] for item in runner._descendants(Path("."), "run1"))
            none_ids = runner._collect_children(Path("."), None)
        finally:
            runner._sessions = original
        self.assertEqual(ids, ["run1-kid", "run1-kid-kid"])
        self.assertEqual(none_ids, [])


class RunAgentCardsTest(unittest.TestCase):
    def test_cards_carry_run_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner.oc_client.write_run_agent_cards(Path(tmp), "minimax/MiniMax-M3.1-Flash")
            card = (Path(tmp) / ".opencode" / "agents" / "explore.md").read_text(encoding="utf-8")
        self.assertIn("mode: subagent", card)
        self.assertIn("model: minimax/MiniMax-M3.1-Flash", card)


if __name__ == "__main__":
    unittest.main()
