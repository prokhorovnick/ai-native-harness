"""Авто-выключение Linux-стенда (manage-linux-idle-shutdown.sh) на фикстурах.

Скрипт запускается с переопределёнными путями и командой выключения; время активности
и файл keepalive задаются так, будто с момента события прошло нужное число секунд.
"""
import json
import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "infra" / "infra-stand-linux" / "scripts" / "guest" / "manage-linux-idle-shutdown.sh"
SSH_LINE = "ESTAB 0 0 10.0.0.1:22 10.0.0.2:5000"


class IdleShutdownTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.state = self.base / "state"
        self.off = self.base / "poweroff"
        self.config = self.base / "idle.json"
        self.write_config()

    def write_config(self, **overrides):
        config = {"idle_minutes": 30, "cpu_threshold_percent": 100000, "grace_seconds": 60,
                  "keepalive_fresh_seconds": 180, "check_x_idle": False}
        config.update(overrides)
        self.config.write_text(json.dumps(config), encoding="utf-8")

    def run_script(self, ssh=False):
        """Запустить скрипт; ss, wall и shutdown подменяются экспортированными функциями bash."""
        env = dict(os.environ)
        env.update({
            "MANAGE_LINUX_IDLE_CONFIG": str(self.config),
            "MANAGE_LINUX_STATE_DIR": str(self.state),
            "MANAGE_LINUX_POWER_OFF": f"echo poweroff >> '{self.off}'",
            "IDLE_TEST_SSH": SSH_LINE if ssh else "",
        })
        prelude = (
            'ss() { [ -n "$IDLE_TEST_SSH" ] && printf "%s\\n" "$IDLE_TEST_SSH"; return 0; }\n'
            'wall() { return 0; }\n'
            'shutdown() { return 0; }\n'
            'export -f ss wall shutdown\n'
            f'exec bash "{SCRIPT}"\n'
        )
        return subprocess.run(["bash", "-c", prelude], env=env, capture_output=True, text=True, timeout=60)

    def set_state(self, last_age=None, keepalive_age=None, pending_age=None):
        """Записать состояние так, будто события произошли указанное число секунд назад."""
        self.state.mkdir(parents=True, exist_ok=True)
        now = int(time.time())
        if last_age is not None:
            (self.state / "last-activity").write_text(str(now - last_age))
        if keepalive_age is not None:
            path = self.state / "keepalive"
            path.write_text("", encoding="utf-8")
            os.utime(path, (now - keepalive_age, now - keepalive_age))
        if pending_age is not None:
            (self.state / "shutdown-pending").write_text(str(now - pending_age))

    def read_last(self):
        return int((self.state / "last-activity").read_text().strip())

    def assert_idle(self, result, expected):
        match = re.search(r"idle (\d+)s / threshold (\d+)s", result.stdout)
        self.assertIsNotNone(match, result.stdout)
        self.assertLessEqual(abs(int(match.group(1)) - expected), 2)
        self.assertEqual(int(match.group(2)), 1800)

    def assert_no_poweroff(self):
        self.assertFalse(self.off.exists(), "выключение не должно было произойти")

    # --- свежий keepalive ---

    def test_fresh_keepalive_records_its_own_time_not_now(self):
        self.set_state(last_age=5000, keepalive_age=60)
        stamp = int(os.stat(self.state / "keepalive").st_mtime)
        result = self.run_script()
        # касание не считается текущей активностью: порог простоя проверяется сразу
        self.assertNotIn("activity detected", result.stdout)
        self.assertEqual(self.read_last(), stamp)
        self.assertFalse((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    def test_fresh_keepalive_cancels_pending(self):
        self.set_state(last_age=1900, keepalive_age=10, pending_age=10)
        result = self.run_script()
        self.assertIn("cancelling", result.stdout)
        self.assertFalse((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    def test_keepalive_freshness_window_comes_from_config(self):
        self.write_config(keepalive_fresh_seconds=30)
        self.set_state(last_age=600, keepalive_age=60)
        result = self.run_script()
        self.assertNotIn("activity detected", result.stdout)
        self.assert_idle(result, 600)
        self.assertFalse((self.state / "shutdown-pending").exists())

    def test_stale_keepalive_does_not_reset_idle(self):
        self.set_state(last_age=600, keepalive_age=600)
        stamp = self.read_last()
        result = self.run_script()
        self.assert_idle(result, 600)
        self.assertEqual(self.read_last(), stamp)
        self.assertFalse((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    def test_stale_keepalive_does_not_extend_old_activity(self):
        self.set_state(last_age=2000, keepalive_age=400)
        result = self.run_script()
        self.assertIn("idle threshold reached", result.stdout)
        self.assertTrue((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    # --- порог и окно отмены ---

    def test_threshold_schedules_shutdown_without_poweroff(self):
        self.set_state(last_age=1800, keepalive_age=1800)
        result = self.run_script()
        self.assertIn("idle threshold reached: shutdown in 60 s", result.stdout)
        self.assertTrue((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    def test_grace_window_then_poweroff(self):
        self.set_state(last_age=1900, keepalive_age=1900, pending_age=61)
        result = self.run_script()
        self.assertIn("no activity in grace window: powering off", result.stdout)
        self.assertEqual(self.off.read_text().strip(), "poweroff")

    def test_pending_within_grace_waits(self):
        self.set_state(last_age=1900, pending_age=10)
        result = self.run_script()
        match = re.search(r"shutdown pending: (\d+)s of 60s grace elapsed", result.stdout)
        self.assertIsNotNone(match, result.stdout)
        self.assertLessEqual(abs(int(match.group(1)) - 10), 2)
        self.assertTrue((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    # --- живая активность ---

    def test_live_activity_resets_idle_to_now(self):
        self.set_state(last_age=5000)
        before = int(time.time())
        result = self.run_script(ssh=True)
        self.assertIn("activity detected ( ssh-tcp)", result.stdout)
        self.assertGreaterEqual(self.read_last(), before)
        self.assert_no_poweroff()

    def test_live_activity_cancels_pending(self):
        self.set_state(last_age=1900, pending_age=10)
        result = self.run_script(ssh=True)
        self.assertIn("cancelling", result.stdout)
        self.assertFalse((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    # --- итоговая последовательность ---

    def test_poweroff_comes_threshold_plus_grace_after_last_touch(self):
        # касание «сердцебиения» при старом счётчике: активность — время касания, а не момент проверки
        self.set_state(last_age=5000, keepalive_age=100)
        stamp = int(os.stat(self.state / "keepalive").st_mtime)
        self.run_script()
        self.assertEqual(self.read_last(), stamp)
        # через 4 минуты файл уже не свежий: простой считается от касания
        self.set_state(last_age=240, keepalive_age=240)
        result = self.run_script()
        self.assert_idle(result, 240)
        self.assertFalse((self.state / "shutdown-pending").exists())
        # через 30 минут после касания — порог
        self.set_state(last_age=1800, keepalive_age=1800)
        result = self.run_script()
        self.assertIn("idle threshold reached", result.stdout)
        # через 31 минуту после касания (окно отмены истекло) — выключение, а не через 61 минуту
        self.set_state(last_age=1861, keepalive_age=1861, pending_age=61)
        result = self.run_script()
        self.assertIn("powering off", result.stdout)
        self.assertEqual(self.off.read_text().strip(), "poweroff")


if __name__ == "__main__":
    unittest.main()
