"""Авто-выключение macOS-стенда (manage-macos-idle-shutdown.sh) на фикстурах.

Скрипт запускается с переопределёнными путями и командой выключения; системные пробы
(ioreg, netstat, sysctl, stat, plutil, wall) подменяются экспортированными функциями bash,
а время активности и файл keepalive задаются так, будто с момента события прошло нужное число секунд.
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
SCRIPT = ROOT / "skills" / "infra" / "infra-stand-macos" / "scripts" / "guest" / "manage-macos-idle-shutdown.sh"
SSH_LINE = "tcp4       0      0  10.0.0.1.22         10.0.0.2.5000       ESTABLISHED"

PLUTIL = """plutil() {
  python3 -c '
import json, sys
key = sys.argv[sys.argv.index("-extract") + 1]
data = json.load(open(sys.argv[-1]))
if key not in data:
    sys.exit(1)
print(data[key])
' "$@"
}"""

PRELUDE = "\n".join([
    'ioreg() { printf \'    "HIDIdleTime" = %d\\n\' "$(( $(date +%s) * 1000000000 - IDLE_TEST_HID_NS ))"; }',
    'netstat() { [ -n "$IDLE_TEST_SSH" ] && printf \'%s\\n\' "$IDLE_TEST_SSH"; return 0; }',
    'sysctl() { case "$2" in hw.ncpu) echo "${IDLE_TEST_CORES:-4}";; esac; }',
    'ps() { printf "%s\\n" "${IDLE_TEST_PS:-root 0.0}"; }',
    'stat() { command stat -c %Y "$3"; }',
    PLUTIL,
    'wall() { return 0; }',
    'export -f ioreg netstat sysctl stat plutil wall ps',
    f'exec bash "{SCRIPT}"',
])


class IdleShutdownMacosTest(unittest.TestCase):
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
                  "keepalive_fresh_seconds": 180}
        config.update(overrides)
        self.config.write_text(json.dumps(config), encoding="utf-8")

    def run_script(self, *, ssh=False, hid_idle=3600, load=0.10, cores=4, config=True, ps_output="root 0.0"):
        env = dict(os.environ)
        env.update({
            "MANAGE_MACOS_IDLE_CONFIG": str(self.config) if config else str(self.base / "missing.json"),
            "MANAGE_MACOS_STATE_DIR": str(self.state),
            "MANAGE_MACOS_POWER_OFF": f"echo poweroff >> '{self.off}'",
            "IDLE_TEST_SSH": SSH_LINE if ssh else "",
            # момент последнего ввода в наносекундах: «сейчас» минус время простоя
            "IDLE_TEST_HID_NS": str((int(time.time()) - int(hid_idle)) * 1000000000),
            "IDLE_TEST_LOAD": str(load),
            "IDLE_TEST_CORES": str(cores),
            "IDLE_TEST_PS": ps_output,
        })
        return subprocess.run(["bash", "-c", PRELUDE], env=env, capture_output=True, text=True, timeout=60)

    def set_state(self, last_age=None, keepalive_age=None, pending_age=None, keepalive=True):
        """Записать состояние так, будто события произошли указанное число секунд назад.

        Файл keepalive по умолчанию старый (того же возраста, что и последняя активность):
        скрипт создаёт отсутствующий файл заново и счёл бы его свежим касанием.
        """
        self.state.mkdir(parents=True, exist_ok=True)
        now = int(time.time())
        if last_age is not None:
            (self.state / "last-activity").write_text(str(now - last_age))
        if keepalive and last_age is not None:
            age = last_age if keepalive_age is None else keepalive_age
            path = self.state / "keepalive"
            path.write_text("", encoding="utf-8")
            os.utime(path, (now - age, now - age))
        if pending_age is not None:
            (self.state / "shutdown-pending").write_text(str(now - pending_age))

    def active_file(self, pid):
        self.state.mkdir(parents=True, exist_ok=True)
        path = self.state / "active" / "run-1-2"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(pid), encoding="utf-8")
        return path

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
        self.assertIn("activity detected ( ssh-vnc-tcp)", result.stdout)
        self.assertGreaterEqual(self.read_last(), before)
        self.assert_no_poweroff()

    def test_live_activity_cancels_pending(self):
        self.set_state(last_age=1900, pending_age=10)
        result = self.run_script(ssh=True)
        self.assertIn("cancelling", result.stdout)
        self.assertFalse((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    def test_recent_input_counts_as_live_activity(self):
        self.set_state(last_age=5000)
        result = self.run_script(hid_idle=5)
        self.assertRegex(result.stdout, r"activity detected \( hid-idle\(\ds\)")
        self.assert_no_poweroff()

    def test_old_input_does_not_count(self):
        self.set_state(last_age=600)
        result = self.run_script(hid_idle=120)
        self.assert_idle(result, 600)
        self.assert_no_poweroff()

    def test_work_cpu_above_threshold_counts_as_live_activity(self):
        # Сборка под ci: 300 % одного ядра при 4 ядрах и пороге 70 % (280 %) — живая работа.
        self.write_config(cpu_threshold_percent=70)
        result = self.run_script(ps_output="ci 250.0\ntester 50.0\nroot 900.0", cores=4)
        self.assertIn("work-cpu", result.stdout)
        self.assertNotIn("idle ", result.stdout)

    def test_work_cpu_below_threshold_does_not_count(self):
        self.write_config(cpu_threshold_percent=70)
        result = self.run_script(ps_output="ci 40.0\ntester 3.0\nroot 900.0", cores=4)
        self.assertNotIn("work-cpu", result.stdout)

    def test_system_daemons_do_not_keep_machine_on(self):
        # Регрессия: системные демоны (tccd, apfsd, sandboxd) держат загрузку системы выше порога часами.
        # Рабочие процессы ci и tester при этом простаивают — стенд должен выключаться.
        self.write_config(cpu_threshold_percent=70)
        self.set_state(last_age=31 * 60)
        result = self.run_script(ps_output="root 153.0\nci 0.0\ntester 0.0", cores=4)
        self.assertIn("idle threshold reached", result.stdout)
        self.assertFalse(self.off.exists())

    def test_active_file_with_live_pid_holds_machine(self):
        self.set_state(last_age=5000)
        path = self.active_file(os.getpid())
        result = self.run_script()
        self.assertIn("activity detected ( run-lock(run-1-2)", result.stdout)
        self.assertTrue(path.exists())
        self.assert_no_poweroff()

    def test_stale_active_file_is_removed(self):
        self.set_state(last_age=600)
        finished = subprocess.Popen(["sleep", "30"])
        finished.kill()
        finished.wait()
        path = self.active_file(finished.pid)
        result = self.run_script()
        self.assert_idle(result, 600)
        self.assertFalse(path.exists())

    # --- конфигурация ---

    def test_missing_config_keeps_machine_on(self):
        self.set_state(last_age=5000, pending_age=100)
        result = self.run_script(config=False)
        self.assertIn("watchdog idle", result.stdout)
        self.assertTrue((self.state / "shutdown-pending").exists())
        self.assert_no_poweroff()

    def test_keepalive_file_is_created_writable_for_other_users(self):
        self.set_state(last_age=10, keepalive=False)
        self.run_script()
        mode = os.stat(self.state / "keepalive").st_mode & 0o777
        self.assertEqual(mode, 0o666)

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
