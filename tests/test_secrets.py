"""Секреты: права ролей, механизм ключей и проектные ключи (S02-01)."""
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "office" / "office-secrets" / "scripts"
STORAGE = "/home/openchamber/.config/openchamber/environment.json"
VALUE = "s3cr3t-value-0123456789"


def load_checker():
    path = ROOT / "skills" / "methodologist" / "methodologist-harness-guard" / "scripts" / "check_harness.py"
    spec = importlib.util.spec_from_file_location("check_harness", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_node(script: str, args: list[str], home: Path, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key != "OPENCODE_SESSION_ID"}
    env["HOME"] = str(home)
    return subprocess.run(["node", str(SCRIPTS / script), *args], env=env, cwd=cwd or home, capture_output=True, text=True, timeout=60)


def write_storage(home: Path, user: dict | None = None, projects: dict | None = None) -> None:
    path = home / ".config" / "openchamber" / "environment.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "user": {"secrets": user or {}}}
    if projects is not None:
        data["projects"] = projects
    path.write_text(json.dumps(data), encoding="utf-8")


class RoleRulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = load_checker()

    def rules(self, role: str) -> list[dict]:
        text = (ROOT / "agents" / f"{role}.md").read_text(encoding="utf-8")
        frontmatter = self.checker.parse_frontmatter(text)[0]
        return self.checker.parse_permissions(frontmatter)

    def test_agents_do_not_read_secret_stores(self):
        for role in ("pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"):
            rules = self.rules(role)
            for action in ("read", "grep", "glob"):
                self.assertEqual(self.checker.effective_effect(rules, action, STORAGE), "deny", f"{role}: {action} хранилища")
                self.assertEqual(self.checker.effective_effect(rules, action, "/home/openchamber/.config/manage-linux/secrets.json"), "deny", role)
            for command in (f"cat {STORAGE}", "jq -r .user.secrets " + STORAGE, "cat /home/openchamber/.config/manage-linux/secrets.json",
                            "python3 -c 'print(open(\"/home/openchamber/.config/openchamber/environment.json\").read())'"):
                self.assertEqual(self.checker.effective_effect(rules, "shell", command), "deny", f"{role}: {command}")

    def test_key_mechanism_stays_available(self):
        mech = f"node {ROOT}/skills/office/office-secrets/scripts/office-key.mjs --as developer --key GIT_TOKEN -- git push origin main"
        for role in ("pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"):
            self.assertNotEqual(self.checker.effective_effect(self.rules(role), "shell", mech), "deny", role)

    def test_service_script_with_secrets_argument_stays_available(self):
        command = "python3 infra-cloudcore/scripts/cc.py --secrets ~/.config/manage-linux/secrets.json auth"
        self.assertNotEqual(self.checker.effective_effect(self.rules("developer"), "shell", command), "deny")

    def test_monitoring_cannot_read_office_config(self):
        rules = self.rules("monitoring")
        for action in ("read", "grep", "glob"):
            self.assertEqual(self.checker.effective_effect(rules, action, "/home/openchamber/.config/opencode/opencode.jsonc"), "deny")
            self.assertEqual(self.checker.effective_effect(rules, action, "/home/openchamber/.local/share/opencode/opencode.db"), "deny")
        self.assertEqual(self.checker.effective_effect(rules, "shell", "cat /home/openchamber/.local/share/opencode/opencode.db"), "deny")


class HarnessWriteProtectionTest(RoleRulesTest):
    """Правила `shell` не дают править файлы харнесса командами оболочки (W9.06)."""

    ROLES = ("pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer")

    def test_shell_cannot_write_harness_files(self):
        commands = [
            "echo x > .opencode/agents/pm.md",
            "echo x >agents/pm.md",
            "cat x >> skills/pm/pm-process/SKILL.md",
            "tee .opencode/skills/office/office-process/SKILL.md",
            "tee -a agents/pm.md",
            "cp /tmp/x .opencode/agents/pm.md",
            "mv /tmp/x agents/pm.md",
            "rm -rf .opencode/skills",
            "rm -rf skills",
            "install /tmp/x automation/x.py",
            "rsync -a /tmp/x skills/",
            "ln -s /tmp/x .opencode/agents/pm.md",
            "patch agents/pm.md < /tmp/p.diff",
            "truncate -s 0 skills/pm/pm-process/SKILL.md",
            "sed -i s/a/b/ skills/pm/pm-process/SKILL.md",
            "perl -i -pe s/a/b/ agents/pm.md",
            "dd if=/dev/zero of=.opencode/agents/pm.md",
            "python3 -c \"open('.opencode/agents/pm.md','w').write('x')\"",
            "node -e \"require('fs').writeFileSync('agents/pm.md','x')\"",
            "bash -c 'echo x > agents/pm.md'",
            "git checkout -- agents/pm.md",
            "git restore skills/pm/pm-process/SKILL.md",
            "git rm agents/pm.md",
            "git mv agents/pm.md agents/pm2.md",
            "echo x > opencode.jsonc",
        ]
        for role in self.ROLES:
            rules = self.rules(role)
            for command in commands:
                self.assertEqual(self.checker.effective_effect(rules, "shell", command), "deny", f"{role}: {command}")

    def test_harness_scripts_stay_runnable(self):
        allowed = [
            "python3 .opencode/skills/office/office-process/scripts/contract.py template task --route product --scale small",
            "python3 /tmp/opencode/w7/root/.opencode/skills/office/office-process/scripts/check_task.py -",
            "node .opencode/skills/office/office-secrets/scripts/office-key.mjs --as developer --key GIT_TOKEN -- git push origin main",
            "git status --short",
            "git add skills/",
            "ls .opencode/skills",
            "cat .opencode/agents/pm.md",
        ]
        for role in ("pm", "designer", "developer"):
            rules = self.rules(role)
            for command in allowed:
                self.assertNotEqual(self.checker.effective_effect(rules, "shell", command), "deny", f"{role}: {command}")


class OfficeKeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_missing_storage_and_key(self):
        result = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--", "node", "-e", "0"], self.home)
        self.assertEqual(result.returncode, 4, result.stderr)
        write_storage(self.home)
        result = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--", "node", "-e", "0"], self.home)
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_value_only_in_environment_and_masked(self):
        write_storage(self.home, {"TEST_KEY": VALUE})
        result = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--env", "TOKEN", "--", "node", "-e", "process.stdout.write(process.env.TOKEN)"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[secret:TEST_KEY]", result.stdout)
        self.assertNotIn(VALUE, result.stdout + result.stderr)
        audit = (self.home / ".local" / "state" / "office-keys" / "audit.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(VALUE, audit)
        self.assertIn('"key":"TEST_KEY"', audit.replace(" ", ""))

    def test_refusals(self):
        write_storage(self.home, {"TEST_KEY": VALUE})
        value_in_args = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--", "node", "-e", "0", VALUE], self.home)
        self.assertEqual(value_in_args.returncode, 2)
        storage_in_args = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--", "cat", STORAGE], self.home)
        self.assertEqual(storage_in_args.returncode, 2)
        force = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--", "git", "push", "--force", "origin", "main"], self.home)
        self.assertEqual(force.returncode, 2)
        usage = run_node("office-key.mjs", ["--as", "developer", "--key", "TEST_KEY", "--"], self.home)
        self.assertEqual(usage.returncode, 2)

    def test_project_key_is_not_taken_from_another_project(self):
        project = self.home / "project"
        project.mkdir()
        other = self.home / "other"
        other.mkdir()
        key = "path_" + base64.b64encode(str(other).encode()).decode()
        write_storage(self.home, projects={key: {"secrets": {"SERVERSPACE_TOKEN": VALUE}}})
        result = run_node("project-office-key.mjs", ["--", "node", "-e", "process.stdout.write(process.env.SERVERSPACE_TOKEN)"], self.home, cwd=project)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertNotIn(VALUE, result.stdout + result.stderr)
        own = "path_" + base64.b64encode(str(project).encode()).decode()
        write_storage(self.home, projects={key: {"secrets": {"SERVERSPACE_TOKEN": VALUE}}, own: {"secrets": {"SERVERSPACE_TOKEN": "own-value-987654321"}}})
        result = run_node("project-office-key.mjs", ["--", "node", "-e", "process.stdout.write(process.env.SERVERSPACE_TOKEN)"], self.home, cwd=project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[secret:SERVERSPACE_TOKEN]", result.stdout)
        self.assertNotIn(VALUE, result.stdout + result.stderr)

    def test_project_key_serves_git_and_refuses_force(self):
        project = self.home / "project"
        project.mkdir()
        own = "path_" + base64.b64encode(str(project).encode()).decode()
        write_storage(self.home, projects={own: {"secrets": {"ZEPHYR_GIT_TOKEN": VALUE}}})
        # временный каталог вне /tmp: системный /tmp смонтирован без права исполнения
        fake = Path(tempfile.mkdtemp(prefix="secrets-test-", dir=ROOT))
        self.addCleanup(shutil.rmtree, fake, True)
        (fake / "git").write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\nprintf 'prompt=%s\\n' \"$GIT_TERMINAL_PROMPT\"\n"
                                  "printf 'token=%s\\n' \"$ZEPHYR_GIT_TOKEN\"\n", encoding="utf-8")
        (fake / "git").chmod(0o755)
        env = {key: value for key, value in os.environ.items() if key != "OPENCODE_SESSION_ID"}
        env["HOME"] = str(self.home)
        env["PATH"] = f"{fake}{os.pathsep}{env.get('PATH', '')}"
        script = str(SCRIPTS / "project-office-key.mjs")
        result = subprocess.run(["node", script, "ZEPHYR_GIT_TOKEN", "--", "git", "push", "origin", "main"],
                                env=env, cwd=project, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("credential.helper=", result.stdout)
        self.assertIn("prompt=0", result.stdout)
        self.assertIn("token=[secret:ZEPHYR_GIT_TOKEN]", result.stdout)
        self.assertNotIn(VALUE, result.stdout + result.stderr)
        for args in (["git", "push", "--force", "origin", "main"], ["git", "-c", "core.sshCommand=x", "fetch"],
                     ["git", "push", "-f", "origin", "main"]):
            refused = subprocess.run(["node", script, "ZEPHYR_GIT_TOKEN", "--", *args], env=env, cwd=project,
                                     capture_output=True, text=True, timeout=60)
            self.assertEqual(refused.returncode, 2, args)
            self.assertNotIn(VALUE, refused.stdout + refused.stderr)


if __name__ == "__main__":
    unittest.main()
