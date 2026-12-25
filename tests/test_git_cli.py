"""Операции developer-git на временных репозиториях: status, sync, start, check."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "developer" / "developer-git" / "scripts" / "git.py"
TASK = {"id": "T-1", "route": "product", "owner": "developer", "goal": "Изменить приложение", "scope": ["src"]}


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check, timeout=60)


def run(work: Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args, "--root", str(work)], capture_output=True, text=True, timeout=120)
    if not proc.stdout.strip():
        raise AssertionError(f"нет вывода: {proc.stderr[-600:]}")
    return proc.returncode, json.loads(proc.stdout)


def checks(data: dict) -> dict[str, str]:
    return {item["name"]: item["status"] for item in data["checks"]}


def changes(data: dict) -> set[tuple[str, str]]:
    return {(item["path"], item["action"]) for item in data["changes"]}


class GitCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.remote = self.base / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True, timeout=60)
        subprocess.run(["git", "--git-dir", str(self.remote), "symbolic-ref", "HEAD", "refs/heads/main"], check=True, timeout=60)
        self.work = self.base / "work"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(self.work)], check=True, timeout=60)
        git(self.work, "config", "user.name", "Developer")
        git(self.work, "config", "user.email", "developer@office.local")
        git(self.work, "checkout", "-q", "-b", "main")
        (self.work / "src").mkdir()
        (self.work / "src" / "app.py").write_text("print('v1')\n", encoding="utf-8")
        (self.work / "README.md").write_text("# Проект\n", encoding="utf-8")
        (self.work / ".gitignore").write_text(".harness/state/\n", encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "chore: init")
        git(self.work, "push", "-q", "-u", "origin", "main")
        self.task = self.base / "task.json"
        self.task.write_text(json.dumps(TASK), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def commit(self, path: str, text: str, message: str = "feat: change", author: str | None = None) -> None:
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        git(self.work, "add", "--", path)
        args = ["commit", "-q", "-m", message]
        if author:
            args = ["-c", f"user.email={author}", "-c", "user.name=Other", *args]
        git(self.work, *args)

    def push_from_another_clone(self, path: str, text: str) -> None:
        other = self.base / f"other-{path.replace('/', '-')}"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(other)], check=True, timeout=60)
        git(other, "config", "user.name", "Other")
        git(other, "config", "user.email", "other@office.local")
        target = other / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        git(other, "add", "--", path)
        git(other, "commit", "-q", "-m", "feat: remote change")
        git(other, "push", "-q", "origin", "main")

    def test_status_clean(self):
        code, data = run(self.work, "status", "--task", str(self.task))
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(data["operation"], "git.status")
        self.assertEqual(data["taskId"], "T-1")
        found = checks(data)
        for name in ("remote", "branch", "base", "upstream", "conflicts", "scope"):
            self.assertEqual(found[name], "ok", name)
        self.assertEqual(data["changes"], [])

    def test_status_changes_scope_and_conflicts(self):
        (self.work / "src" / "app.py").write_text("print('v2')\n", encoding="utf-8")
        (self.work / "src" / "new.py").write_text("print('new')\n", encoding="utf-8")
        (self.work / "README.md").write_text("# Проект\n\nИзменено.\n", encoding="utf-8")
        git(self.work, "add", "--", "README.md")
        code, data = run(self.work, "status", "--task", str(self.task))
        self.assertEqual(code, 1)
        self.assertEqual(checks(data)["scope"], "failed")
        self.assertEqual(changes(data), {("src/app.py", "unstaged"), ("src/new.py", "untracked"), ("README.md", "staged")})
        self.assertIn("README.md", next(item["detail"] for item in data["checks"] if item["name"] == "scope"))
        code, data = run(self.work, "status", "--scope", "src", "--scope", "README.md")
        self.assertEqual((code, checks(data)["scope"]), (0, "ok"))
        code, data = run(self.work, "status")
        self.assertEqual(checks(data)["scope"], "skipped")
        git(self.work, "stash", "-q", "-u")
        git(self.work, "switch", "-q", "-c", "other")
        self.commit("src/app.py", "print('other')\n")
        git(self.work, "switch", "-q", "main")
        self.commit("src/app.py", "print('main')\n")
        git(self.work, "merge", "other", check=False)
        code, data = run(self.work, "status")
        self.assertEqual(checks(data)["conflicts"], "failed")
        self.assertIn(("src/app.py", "conflict"), changes(data))

    def test_sync_fast_forward_diverged_and_dirty(self):
        self.push_from_another_clone("src/remote.py", "print('remote')\n")
        code, data = run(self.work, "sync", "--task-id", "T-1")
        self.assertEqual((code, data["status"], data["dryRun"]), (0, "dry-run", True))
        self.assertEqual(checks(data)["up-to-date"], "info")
        self.assertEqual(self.work.joinpath("src", "remote.py").exists(), False)
        code, data = run(self.work, "sync", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["status"], data["retryability"]), (0, "ok", "no"))
        self.assertTrue(self.work.joinpath("src", "remote.py").is_file())
        code, data = run(self.work, "sync", "--task-id", "T-1", "--apply")
        self.assertEqual((code, checks(data)["up-to-date"]), (0, "ok"))
        self.commit("src/local.py", "print('local')\n")
        self.push_from_another_clone("src/second.py", "print('second')\n")
        code, data = run(self.work, "sync", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "diverged")
        git(self.work, "reset", "-q", "--hard", "origin/main")
        self.push_from_another_clone("src/third.py", "print('third')\n")
        (self.work / "src" / "dirty.py").write_text("print('dirty')\n", encoding="utf-8")
        git(self.work, "add", "--", "src/dirty.py")
        code, data = run(self.work, "sync", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "dirty-worktree")
        code, data = run(self.work, "sync", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "task-id-missing")

    def test_start_branch(self):
        code, data = run(self.work, "start", "--task", str(self.task))
        self.assertEqual((code, data["status"]), (0, "dry-run"))
        self.assertEqual(git(self.work, "branch", "--show-current").stdout.strip(), "main")
        self.push_from_another_clone("src/remote.py", "print('remote')\n")
        code, data = run(self.work, "start", "--task", str(self.task), "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(git(self.work, "branch", "--show-current").stdout.strip(), "task/T-1")
        self.assertTrue(self.work.joinpath("src", "remote.py").is_file())
        code, data = run(self.work, "start", "--task", str(self.task), "--apply")
        self.assertEqual(data["blockers"][0]["code"], "branch-exists")
        code, data = run(self.work, "start", "--task-id", "T-2", "--branch", "bad;name", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "bad-branch-name")
        code, data = run(self.work, "start", "--task-id", "T-2", "--branch", "main", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "branch-is-base")
        (self.work / "src" / "dirty.py").write_text("print('dirty')\n", encoding="utf-8")
        git(self.work, "add", "--", "src/dirty.py")
        code, data = run(self.work, "start", "--task-id", "T-2", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "dirty-worktree")

    def test_check(self):
        (self.work / "src" / "app.py").write_text("print('v2')\n", encoding="utf-8")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertEqual(code, 1)
        self.assertEqual(checks(data)["base-branch"], "failed")
        git(self.work, "switch", "-q", "-c", "task/T-1")
        self.commit("src/app.py", "print('v2')\n")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertEqual((code, data["status"]), (0, "ok"))
        for name in ("base-branch", "foreign-commits", "scope", "secrets", "conflicts"):
            self.assertEqual(checks(data)[name], "ok", name)
        self.commit("src/app.py", "print('v3')\n", author="someone@example.org")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertEqual((code, checks(data)["foreign-commits"]), (1, "failed"))
        self.commit("docs/notes.md", "# заметки\n")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertEqual((code, checks(data)["scope"]), (1, "failed"))
        self.commit("src/token.py", "token = get_token(user)\n")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertEqual(checks(data)["secrets"], "ok")
        self.commit("src/leak.py", "TOKEN = 'ghp_" + "a" * 30 + "'\n")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "secret-in-diff")
        code, data = run(self.work, "check", "--task", str(self.task))
        self.assertNotIn("ghp_", json.dumps(data, ensure_ascii=False))

    def test_repository_and_remote_problems(self):
        empty = self.base / "empty"
        empty.mkdir()
        code, data = run(empty, "status")
        self.assertEqual((code, data["status"]), (2, "blocked"))
        self.assertEqual(data["blockers"][0]["code"], "not-a-repository")
        git(self.work, "remote", "rename", "origin", "upstream")
        code, data = run(self.work, "status")
        self.assertEqual((code, checks(data)["remote"]), (1, "failed"))
        code, data = run(self.work, "status", "--remote", "upstream")
        self.assertEqual(checks(data)["remote"], "ok")
        code, data = run(self.work, "status", "--remote", "bad;remote")
        self.assertEqual(data["blockers"][0]["code"], "bad-remote-or-base")


if __name__ == "__main__":
    unittest.main()
