"""Общий контракт CLI: конверт, коды возврата, таймаут, dry-run, журнал и маскирование."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT_DIR = ROOT / "automation"

HELPER = r'''
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from contract import cli

ROOT = Path(sys.argv[2])
MODE = sys.argv[3]
sys.argv = [sys.argv[0]] + sys.argv[4:]
PY = sys.executable


def handle(op, args):
    """Тестовая операция."""
    if MODE == "ok":
        result = op.run([PY, "-c", "print('hello')"], label="hello", capture=True)
        op.check("hello", result.ok and (result.stdout or "").strip() == "hello", result.stdout or "")
    elif MODE == "failed":
        op.check("check", False, "проверка не прошла")
    elif MODE == "blocked":
        op.blocker("no-remote", "remote не настроен", "добавить remote")
    elif MODE == "timeout":
        op.run([PY, "-c", "import time, pathlib, sys; time.sleep(3); pathlib.Path(sys.argv[1]).write_text('late')",
                str(ROOT / "late.txt")], label="slow", timeout=0.5)
    elif MODE == "mutate":
        target = ROOT / "out.txt"
        op.change("out.txt", "создать")
        if op.dry_run:
            op.note("target", "info", "файл не записан: dry-run")
            return
        op.guard()
        target.write_text("written", encoding="utf-8")
        op.mutated = True
        op.artifact(target)
        op.check("target", True, "файл записан")
    elif MODE == "limit":
        result = op.run([PY, "-c", "print('x' * 20000)"], label="big")
        op.check("big", result.ok, "вывод получен")
    elif MODE == "secret":
        code = ("import os; print(os.environ['MY_TOKEN']); print('https://user:pass@example.com'); "
                "print('ghp_' + 'a' * 30); print('password=hunter2hunter2')")
        result = op.run([PY, "-c", code], label="secret")
        op.check("secret", result.ok, "вывод получен")
    elif MODE == "argv":
        result = op.run([PY, "-c", "import sys; print(sys.argv[1])", "; touch injected"], label="argv", capture=True)
        op.check("argv", result.ok, result.stdout or "")
    elif MODE == "missing":
        result = op.run(["definitely-not-a-tool-xyz"], label="missing")
        if result.error:
            op.blocker("tool-missing", result.error, "установить инструмент")
    elif MODE == "oversized":
        op.run([PY, "-c", "print('y' * 50000)"], label="huge")
    elif MODE == "internal":
        raise RuntimeError("boom")
    elif MODE == "many":
        for index in range(10):
            op.run([PY, "-c", f"print('line {index}: ' + 'z' * 3000)"], label=f"cmd-{index}")
        op.check("all", True, "десять команд")


if __name__ == "__main__":
    raise SystemExit(cli("demo." + MODE, handle, mutating=MODE == "mutate"))
'''


def run(mode: str, root: Path, *args: str, env: dict | None = None) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(root / "helper.py"), str(CONTRACT_DIR), str(root), mode, "--root", str(root), *args],
                          capture_output=True, text=True, timeout=120, env=dict(os.environ, **(env or {})))
    return proc.returncode, json.loads(proc.stdout)


class ContractTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "helper.py").write_text(HELPER, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_envelope_and_ok(self):
        code, data = run("ok", self.root, "--task-id", "T-1")
        self.assertEqual(code, 0)
        self.assertEqual(data["contract"], "harness-cli/1")
        self.assertEqual(data["taskId"], "T-1")
        self.assertEqual(data["operation"], "demo.ok")
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["retryability"], "yes")
        self.assertFalse(data["dryRun"])
        self.assertGreaterEqual(data["duration"], 0)
        self.assertEqual([item["status"] for item in data["checks"]], ["ok"])
        self.assertEqual(data["blockers"], [])
        self.assertEqual(data["commands"][0]["exitCode"], 0)
        self.assertTrue(data["evidence"][0]["ref"].endswith("01-hello.out"))
        self.assertRegex(data["evidence"][0]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(set(data["limits"]), {"outputMaxChars", "envelopeMaxChars", "captureMaxBytes", "logMaxBytes", "timeoutSeconds"})

    def test_failed_blocked_and_internal(self):
        code, data = run("failed", self.root)
        self.assertEqual((code, data["status"], data["retryability"]), (1, "failed", "yes"))
        code, data = run("blocked", self.root)
        self.assertEqual((code, data["status"], data["retryability"]), (2, "blocked", "after-action"))
        self.assertEqual(data["blockers"][0]["action"], "добавить remote")
        code, data = run("internal", self.root)
        self.assertEqual((code, data["status"]), (70, "failed"))
        self.assertEqual(data["blockers"][0]["code"], "internal-error")
        self.assertIn("boom", data["blockers"][0]["message"])

    def test_usage_error(self):
        proc = subprocess.run([sys.executable, "-B", str(self.root / "helper.py"), str(CONTRACT_DIR), str(self.root), "ok", "--unknown"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 64)
        self.assertIn("ошибка использования", proc.stderr)

    def test_timeout_kills_process_group(self):
        started = time.monotonic()
        code, data = run("timeout", self.root)
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertEqual((code, data["status"]), (3, "timeout"))
        self.assertTrue(data["commands"][0]["timedOut"])
        self.assertEqual(data["commands"][0]["exitCode"], -9)
        time.sleep(3.2)
        self.assertFalse((self.root / "late.txt").exists())

    def test_dry_run_and_apply(self):
        code, data = run("mutate", self.root, "--task-id", "T-2")
        self.assertEqual((code, data["status"], data["dryRun"], data["retryability"]), (0, "dry-run", True, "yes"))
        self.assertFalse((self.root / "out.txt").exists())
        self.assertEqual(data["changes"], [{"path": "out.txt", "action": "создать"}])
        code, data = run("mutate", self.root, "--task-id", "T-2", "--apply")
        self.assertEqual((code, data["status"], data["dryRun"], data["retryability"]), (0, "ok", False, "no"))
        self.assertEqual((self.root / "out.txt").read_text(encoding="utf-8"), "written")
        self.assertEqual(data["artifacts"][0]["path"], "out.txt")
        self.assertRegex(data["artifacts"][0]["sha256"], r"^[0-9a-f]{64}$")
        (self.root / "out.txt").unlink()
        code, data = run("mutate", self.root, "--apply")
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "task-id-missing")
        self.assertFalse((self.root / "out.txt").exists())

    def test_limited_output_and_protected_log(self):
        code, data = run("limit", self.root, "--task-id", "T-3")
        self.assertEqual(code, 0)
        command = data["commands"][0]
        self.assertTrue(command["truncated"])
        self.assertEqual(len(command["tail"]), data["limits"]["outputMaxChars"])
        log = self.root / command["logs"]["out"]
        self.assertEqual(len(log.read_text(encoding="utf-8").strip()), 20000)
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(log.parent.stat().st_mode), 0o700)
        self.assertEqual((self.root / ".harness" / "state" / ".gitignore").read_text(encoding="utf-8"), "*\n!.gitignore\n")
        result = self.root / ".harness" / "state" / "T-3" / "demo-limit" / "result.json"
        self.assertEqual(json.loads(result.read_text(encoding="utf-8"))["status"], "ok")
        self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o600)

    def test_envelope_budget_keeps_last_commands(self):
        code, data = run("many", self.root, "--task-id", "T-4")
        self.assertEqual(code, 0)
        total = sum(len(item["tail"]) for item in data["commands"])
        self.assertLessEqual(total, data["limits"]["envelopeMaxChars"])
        self.assertTrue(data["commands"][-1]["tail"].startswith("line 9"))
        self.assertTrue(data["commands"][0]["truncated"])

    def test_secret_masking(self):
        code, data = run("secret", self.root, "--task-id", "T-5", env={"MY_TOKEN": "supersecretvalue123"})
        self.assertEqual(code, 0)
        text = data["commands"][0]["tail"] + (self.root / data["commands"][0]["logs"]["out"]).read_text(encoding="utf-8")
        for forbidden in ("supersecretvalue123", "user:pass@", "ghp_aaaa", "hunter2hunter2"):
            self.assertNotIn(forbidden, text)
        self.assertIn("[secret]", text)

    def test_arguments_are_not_shell(self):
        code, data = run("argv", self.root, "--task-id", "T-6")
        self.assertEqual(code, 0)
        self.assertEqual(data["commands"][0]["tail"].strip(), "; touch injected")
        self.assertFalse((self.root / "injected").exists())

    def test_missing_tool_and_oversized_output(self):
        code, data = run("missing", self.root, "--task-id", "T-7")
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "tool-missing")
        self.assertIsNone(data["commands"][0]["exitCode"])
        code, data = run("oversized", self.root, "--task-id", "T-8", env={"HARNESS_CLI_LOG_MAX_BYTES": "10000"})
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "output-too-large")


if __name__ == "__main__":
    unittest.main()
