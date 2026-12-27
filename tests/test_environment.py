"""Подготовка окружения (office-project/scripts/environment.py) на поддельном MCP-мосте стендов."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "office" / "office-project" / "scripts" / "environment.py"
sys.path.insert(0, str(ROOT / "tests"))

from test_stand_cli import FAKE_BRIDGE  # noqa: E402

PROFILE = {
    "product": {"id": "zephyr", "name": "Zephyr"}, "profile": "distributed",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main"}],
    "development": {"stack": "rust", "buildSystem": "cargo", "commands": {}},
    "platforms": [{"platform": "linux", "architectures": ["x86_64"]}],
    "environments": ["stand-linux", "dev"],
    "ci": {"provider": "gitea-actions", "maxActiveStands": 1},
}


class EnvironmentTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.project = self.base / "project"
        (self.project / ".harness" / "environments").mkdir(parents=True)
        (self.project / ".harness" / "project.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        (self.project / ".harness" / "environments" / "stand-linux.json").write_text(
            json.dumps({"id": "stand-linux", "kind": "stand", "platform": "linux", "host": "zephyr-vm-linux",
                        "access": "ssh"}), encoding="utf-8")
        (self.project / ".harness" / "environments" / "dev.json").write_text(
            json.dumps({"id": "dev", "kind": "dev", "platform": "linux", "access": "ssh"}), encoding="utf-8")
        bridge = self.base / "share" / "manage-linux" / "bridge"
        bridge.mkdir(parents=True)
        (bridge / "server.mjs").write_text(FAKE_BRIDGE, encoding="utf-8")
        self.log = self.base / "calls.log"

    def write_profile(self, **changes):
        profile = dict(PROFILE)
        profile.update(changes)
        (self.project / ".harness" / "project.json").write_text(json.dumps(profile), encoding="utf-8")

    def run_cli(self, command, *args, state="SHUTOFF", ssh_fail=False, status_fail=False, apply=False):
        env = dict(os.environ, STAND_BRIDGE_ROOT=str(self.base / "share"), STAND_CONFIG_ROOT=str(self.base / "config"),
                   FAKE_BRIDGE_LOG=str(self.log), FAKE_BRIDGE_STATE=state, FAKE_BRIDGE_HOST="zephyr-vm-linux",
                   FAKE_BRIDGE_IDLE="30", FAKE_BRIDGE_SILENT="0", FAKE_BRIDGE_SSH="fail" if ssh_fail else "ok",
                   FAKE_BRIDGE_STATUS="fail" if status_fail else "ok")
        command_line = [sys.executable, "-B", str(SCRIPT), command, "--root", str(self.project), *args]
        if command in ("ensure", "wait-ready"):
            command_line += ["--task-id", "T-01"]
            if apply:
                command_line.append("--apply")
        proc = subprocess.run(command_line, capture_output=True, text=True, env=env, timeout=180)
        self.assertTrue(proc.stdout.strip(), proc.stderr[-800:])
        return json.loads(proc.stdout)

    def calls(self):
        return self.log.read_text(encoding="utf-8").split() if self.log.exists() else []

    def notes(self, envelope):
        return {item["name"]: item["detail"] for item in envelope["checks"]}

    def blockers(self, envelope):
        return [item["code"] for item in envelope.get("blockers", [])]

    def test_inspect_does_not_wake_stands(self):
        envelope = self.run_cli("inspect")
        self.assertEqual(envelope["status"], "ok", envelope)
        # Стенд не будится: только чтение состояния; окружение `dev` стендом не является.
        self.assertEqual(self.calls(), ["vm_status"])
        self.assertIn("state:stand-linux", self.notes(envelope))
        self.assertEqual(self.notes(envelope)["policy:startExistingStands"], "разрешено")

    def test_inspect_reports_unknown_state(self):
        envelope = self.run_cli("inspect", "--env", "stand-linux", status_fail=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("environment-not-ready", self.blockers(envelope))
        self.assertEqual(self.calls(), ["vm_status"])

    def test_plan_lists_steps_with_owner_and_condition(self):
        envelope = self.run_cli("plan", "--env", "stand-linux")
        self.assertEqual(envelope["status"], "ok", envelope)
        detail = self.notes(envelope)
        self.assertIn("владелец developer", detail["step:1"])
        self.assertIn("условие:", detail["step:1"])
        self.assertEqual(self.calls(), ["vm_status", "vm_status"])

    def test_plan_for_non_stand_delegates(self):
        envelope = self.run_cli("plan", "--env", "dev")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("designer", self.notes(envelope)["step:1"])
        self.assertEqual(self.calls(), [])

    def test_ensure_starts_existing_stand(self):
        envelope = self.run_cli("ensure", "--env", "stand-linux", apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("vm_start", self.calls())

    def test_ensure_is_dry_run_without_apply(self):
        envelope = self.run_cli("ensure", "--env", "stand-linux")
        self.assertEqual(envelope["status"], "dry-run")
        self.assertNotIn("vm_start", self.calls())

    def test_ensure_respects_policy(self):
        self.write_profile(autonomy={"startExistingStands": False})
        envelope = self.run_cli("ensure", "--env", "stand-linux", apply=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("permission-missing", self.blockers(envelope))
        self.assertNotIn("vm_start", self.calls())

    def test_ensure_does_not_start_when_state_unknown(self):
        envelope = self.run_cli("ensure", "--env", "stand-linux", apply=True, status_fail=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("environment-not-ready", self.blockers(envelope))
        self.assertEqual(self.calls(), ["vm_status"])

    def test_ensure_does_not_restart_transitional_stand(self):
        envelope = self.run_cli("ensure", "--env", "stand-linux", apply=True, state="BUILD")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("external-wait", self.blockers(envelope))
        self.assertNotIn("vm_start", self.calls())

    def test_ensure_does_not_exceed_active_limit(self):
        envelope = self.run_cli("ensure", "--env", "stand-linux", apply=True, state="ACTIVE")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("уже активен", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_ensure_rejects_non_stand_environment(self):
        envelope = self.run_cli("ensure", "--env", "dev", apply=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("environment-not-ready", self.blockers(envelope))

    def test_wait_ready_reports_attempts(self):
        envelope = self.run_cli("wait-ready", "--env", "stand-linux", "--wait", "0.2", apply=True)
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(self.notes(envelope)["attempts"], "1")

    def test_wait_ready_is_dry_run_without_apply(self):
        envelope = self.run_cli("wait-ready", "--env", "stand-linux", "--wait", "0.2")
        self.assertEqual(envelope["status"], "dry-run")
        self.assertNotIn("vm_start", self.calls())

    def test_wait_ready_blocks_when_channel_is_down(self):
        envelope = self.run_cli("wait-ready", "--env", "stand-linux", "--wait", "0.2", apply=True, ssh_fail=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("external-wait", self.blockers(envelope))

    def test_wait_ready_does_not_restart_transitional_stand(self):
        envelope = self.run_cli("wait-ready", "--env", "stand-linux", "--wait", "0.2", apply=True, state="REBOOT")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("external-wait", self.blockers(envelope))
        self.assertNotIn("vm_start", self.calls())

    def test_wait_ready_respects_policy(self):
        self.write_profile(autonomy={"startExistingStands": False})
        envelope = self.run_cli("wait-ready", "--env", "stand-linux", "--wait", "0.2", apply=True)
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("permission-missing", self.blockers(envelope))
        self.assertNotIn("vm_start", self.calls())

    def test_verify_checks_stand(self):
        envelope = self.run_cli("verify", "--env", "stand-linux", state="ACTIVE")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("stand:active", self.notes(envelope))

    def test_verify_blocks_when_stand_is_off(self):
        envelope = self.run_cli("verify", "--env", "stand-linux")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("environment-not-ready", self.blockers(envelope))

    def test_recover_maps_offline_stand(self):
        envelope = self.run_cli("recover", "--env", "stand-linux")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(self.notes(envelope)["code"], "stand-offline")
        self.assertEqual(self.notes(envelope)["owner"], "developer")

    def test_recover_maps_unknown_state_to_meta(self):
        envelope = self.run_cli("recover", "--env", "stand-linux", status_fail=True)
        self.assertEqual(self.notes(envelope)["code"], "office-tool-unavailable")
        self.assertEqual(self.notes(envelope)["owner"], "meta")

    def test_recover_maps_transitional_to_wait(self):
        envelope = self.run_cli("recover", "--env", "stand-linux", state="REBOOT")
        self.assertEqual(self.notes(envelope)["code"], "external-wait")

    def test_profile_cannot_widen_policy(self):
        self.write_profile(autonomy={"createPaidResources": True})
        envelope = self.run_cli("inspect")
        detail = json.dumps(envelope["checks"], ensure_ascii=False)
        self.assertIn("профиль не расширяет полномочия", detail)

    def test_unknown_environment_is_blocked(self):
        envelope = self.run_cli("plan", "--env", "нет-такого")
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("environment-unknown", self.blockers(envelope))

    def test_envelope_follows_common_contract(self):
        envelope = self.run_cli("inspect")
        self.assertEqual(envelope["contract"], "harness-cli/1")
        for field in ("taskId", "operation", "status", "duration", "retryability", "dryRun",
                      "checks", "evidence", "artifacts", "changes", "blockers", "commands", "limits"):
            self.assertIn(field, envelope)


if __name__ == "__main__":
    unittest.main()
