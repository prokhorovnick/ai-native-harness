"""Операции developer-git на временных репозиториях: status, sync, start, check."""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "developer" / "developer-git" / "scripts" / "git.py"
TASK = {"id": "T-1", "route": "product", "owner": "developer", "goal": "Изменить приложение", "scope": ["src"]}


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check, timeout=60)


def run(work: Path, *args: str, env: dict | None = None) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args, "--root", str(work)], capture_output=True, text=True,
                          timeout=120, env=dict(os.environ, **(env or {})))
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


SHIM = r"""
import { execFile } from 'node:child_process';
const sep = process.argv.indexOf('--');
const key = process.argv[process.argv.indexOf('--key') + 1];
const command = process.argv.slice(sep + 1);
const child = execFile(command[0], command.slice(1), {
  env: { ...process.env, [key]: process.env.MOCK_GIT_TOKEN },
  stdio: ['ignore', 'pipe', 'pipe'],
}, (error, stdout, stderr) => {
  process.stdout.write(stdout ?? '');
  process.stderr.write(stderr ?? '');
  process.exitCode = typeof error?.code === 'number' ? error.code : (error ? 1 : 0);
});
child.stdin.end();
"""

PROFILE = {
    "product": {"id": "zephyr", "name": "Zephyr"},
    "profile": "web",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main", "secret": "GIT_TOKEN"}],
    "development": {"stack": "python", "buildSystem": "pip", "commands": {}},
    "platforms": [{"platform": "linux", "architectures": ["x86_64"]}],
    "secrets": [{"name": "GIT_TOKEN", "store": "office"}],
}
VERDICT = {"taskId": "T-1", "status": "accepted",
           "criteria": [{"criterion": "Поведение исправлено", "verdict": "passed", "evidence": "tests/test_app.py"}]}


class MockGitea:
    """Макет Gitea: JSON API и статическая раздача голого репозитория для получения по dumb HTTP."""

    def __init__(self, root: Path, owner: str, repo: str, bare: Path, token: str):
        self.root, self.owner, self.repo, self.bare, self.token = root, owner, repo, bare, token
        self.pulls: dict[int, dict] = {}
        self.requests: list[tuple[str, str]] = []
        self.status = {"state": "success", "statuses": []}
        self.fail: dict | None = None
        self.next_number = 1
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def refresh(self) -> None:
        subprocess.run(["git", "--git-dir", str(self.bare), "update-server-info"], check=True, timeout=60)

    def head_sha(self, branch: str) -> str:
        proc = subprocess.run(["git", "--git-dir", str(self.bare), "rev-parse", "--verify", f"refs/heads/{branch}"],
                              capture_output=True, text=True, timeout=60)
        return proc.stdout.strip() if proc.returncode == 0 else ""

    def sync_head(self, pull: dict) -> None:
        """Голова MR следует за веткой, как на сервере."""
        sha = self.head_sha(pull["head"]["ref"])
        if sha:
            pull["head"]["sha"] = sha

    def route(self, handler, method: str, path: str, query: dict, body: dict) -> None:
        prefix = f"/api/v1/repos/{self.owner}/{self.repo}"
        if not path.startswith(prefix):
            return handler.send_json(404, {"message": "not found"})
        rest = path[len(prefix):]
        if self.fail and self.fail.get("method") == method and rest == self.fail.get("path"):
            return handler.send_json(int(self.fail["code"]), {"message": "internal error"})
        match = re.match(r"^/pulls/(\d+)$", rest)
        if method == "GET" and rest == "/pulls":
            state = (query.get("state") or ["open"])[0]
            for item in self.pulls.values():
                self.sync_head(item)
            return handler.send_json(200, [item for item in self.pulls.values() if state == "all" or item["state"] == state])
        if method == "POST" and rest == "/pulls":
            number = self.next_number
            self.next_number += 1
            pull = {"number": number, "state": "open", "merged": False, "mergeable": True, "title": body.get("title"),
                    "body": body.get("body"), "head": {"ref": body.get("head"), "sha": self.head_sha(str(body.get("head")))},
                    "base": {"ref": body.get("base")},
                    "html_url": f"http://127.0.0.1:{self.port}/{self.owner}/{self.repo}/pulls/{number}"}
            self.pulls[number] = pull
            return handler.send_json(201, pull)
        if method == "GET" and match:
            pull = self.pulls.get(int(match.group(1)))
            if pull:
                self.sync_head(pull)
            return handler.send_json(200, pull) if pull else handler.send_json(404, {"message": "not found"})
        match = re.match(r"^/pulls/(\d+)/merge$", rest)
        if method == "POST" and match:
            pull = self.pulls.get(int(match.group(1)))
            if not pull:
                return handler.send_json(404, {"message": "not found"})
            if body.get("head_commit_sha") != pull["head"]["sha"]:
                return handler.send_json(409, {"message": "head has changed"})
            pull["state"], pull["merged"] = "merged", True
            return handler.send_json(200, {})
        if method == "GET" and re.match(r"^/commits/[0-9a-f]{7,40}/status$", rest):
            return handler.send_json(200, self.status)
        return handler.send_json(404, {"message": "not found"})

    def _handler(self):
        server = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(server.root), **kwargs)

            def log_message(self, *args):
                pass

            def send_json(self, code: int, payload: object) -> None:
                data = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _api(self, method: str) -> None:
                server.requests.append((method, self.path))
                if self.headers.get("Authorization") != f"token {server.token}":
                    return self.send_json(401, {"message": "unauthorized"})
                parsed = urllib.parse.urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                server.route(self, method, parsed.path, urllib.parse.parse_qs(parsed.query), body)

            def do_GET(self):
                if self.path.startswith("/api/v1/"):
                    return self._api("GET")
                return super().do_GET()

            def do_POST(self):
                if self.path.startswith("/api/v1/"):
                    return self._api("POST")
                return self.send_error(405)

        return Handler


@unittest.skipUnless(shutil.which("node"), "нужен node для макета механизма секретов")
class SubmitTest(unittest.TestCase):
    """commit, push, mr, submit, merge на временном репозитории и макете Gitea."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.remote = self.base / "remotes" / "zephyr" / "zephyr.git"
        self.remote.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True, timeout=60)
        subprocess.run(["git", "--git-dir", str(self.remote), "symbolic-ref", "HEAD", "refs/heads/main"], check=True, timeout=60)
        self.server = MockGitea(self.base / "remotes", "zephyr", "zephyr", self.remote, token="test-token")
        self.addCleanup(self.server.stop)
        self.url = f"http://127.0.0.1:{self.server.port}/zephyr/zephyr.git"
        self.work = self.base / "work"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(self.work)], check=True, timeout=60)
        git(self.work, "config", "user.name", "Developer")
        git(self.work, "config", "user.email", "developer@office.local")
        git(self.work, "checkout", "-q", "-b", "main")
        (self.work / "src").mkdir()
        (self.work / "src" / "app.py").write_text("print('v1')\n", encoding="utf-8")
        (self.work / "README.md").write_text("# Проект\n", encoding="utf-8")
        (self.work / ".gitignore").write_text(".harness/\nskills/\n", encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "chore: init")
        git(self.work, "remote", "set-url", "origin", self.url)
        git(self.work, "remote", "set-url", "--push", "origin", str(self.remote))
        git(self.work, "push", "-q", "-u", "origin", "main")
        self.server.refresh()
        (self.work / ".harness").mkdir()
        (self.work / ".harness" / "project.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        shim = self.work / "skills" / "office" / "office-secrets" / "scripts" / "office-key.mjs"
        shim.parent.mkdir(parents=True)
        shim.write_text(SHIM, encoding="utf-8")
        self.task = self.base / "task.json"
        self.task.write_text(json.dumps(TASK), encoding="utf-8")
        self.verdict = self.base / "verdict.json"
        self.verdict.write_text(json.dumps(VERDICT), encoding="utf-8")
        self.env = {"MOCK_GIT_TOKEN": "test-token"}

    def run_op(self, *args: str, env: dict | None = None) -> tuple[int, dict]:
        self.server.refresh()  # временный каталог смонтирован без права исполнения: хук не сработает
        return run(self.work, *args, env=env or self.env)

    def head(self) -> str:
        return git(self.work, "rev-parse", "HEAD").stdout.strip()

    def remote_head(self, branch: str) -> str:
        return self.server.head_sha(branch)

    def task_branch(self) -> None:
        git(self.work, "switch", "-q", "-c", "task/T-1")

    def change(self, path: str, text: str) -> None:
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def test_commit_selective_index_and_message(self):
        self.task_branch()
        self.change("src/app.py", "print('v2')\n")
        self.change("src/new.py", "print('new')\n")
        self.change("README.md", "# Проект\n\nИзменено.\n")
        git(self.work, "add", "--", "README.md")
        before = self.head()
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города")
        self.assertEqual((code, data["status"]), (0, "dry-run"))
        self.assertEqual(self.head(), before)
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города", "--apply")
        self.assertEqual((code, data["status"], data["retryability"]), (0, "ok", "no"))
        self.assertNotEqual(self.head(), before)
        committed = git(self.work, "show", "--name-only", "--format=", "HEAD").stdout.split()
        self.assertEqual(sorted(committed), ["src/app.py", "src/new.py"])
        self.assertEqual(git(self.work, "log", "-1", "--format=%s").stdout.strip(), "fix(app): обработка неизвестного города")
        self.assertIn("README.md", git(self.work, "diff", "--cached", "--name-only").stdout)
        self.assertIn(("README.md", "staged"), changes(self.run_op("status", "--task", str(self.task))[1]))
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города", "--apply")
        self.assertEqual((code, checks(data)["nothing-to-commit"]), (0, "ok"))
        self.change("src/app.py", "print('v2b')\n")
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "исправил", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "bad-commit-message")
        code, data = self.run_op("commit", "--task", str(self.task), "--file", "README.md", "--message", "docs: описание", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "out-of-scope")
        code, data = self.run_op("commit", "--task", str(self.task), "--apply")
        self.assertEqual(data["blockers"][0]["code"], "message-missing")
        self.change("src/leak.py", "TOKEN = 'ghp_" + "b" * 30 + "'\n")
        head = self.head()
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "feat(app): токен", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "secret-in-diff"))
        self.assertEqual(self.head(), head)
        (self.work / "src" / "leak.py").unlink()
        git(self.work, "checkout", "-q", "--", ".")
        git(self.work, "switch", "-q", "main")
        self.change("src/app.py", "print('main')\n")
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "fix(app): правка", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "precheck-failed")
        self.assertEqual(checks(data)["branch"], "failed")

    def test_push_checks_remote_and_resumes(self):
        self.task_branch()
        self.change("src/app.py", "print('v2')\n")
        git(self.work, "add", "--", "src/app.py")
        git(self.work, "commit", "-q", "-m", "fix(app): правка")
        head = self.head()
        code, data = self.run_op("push", "--task-id", "T-1")
        self.assertEqual((code, data["status"]), (0, "dry-run"))
        self.assertEqual(self.remote_head("task/T-1"), "")
        code, data = self.run_op("push", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(self.remote_head("task/T-1"), head)
        self.assertEqual(git(self.work, "rev-parse", "--abbrev-ref", "task/T-1@{upstream}").stdout.strip(), "origin/task/T-1")
        code, data = self.run_op("push", "--task-id", "T-1", "--apply")
        self.assertEqual((code, checks(data)["up-to-date"]), (0, "ok"))
        self.assertFalse(data["dryRun"])
        other = self.base / "other"
        subprocess.run(["git", "clone", "-q", "-b", "task/T-1", str(self.remote), str(other)], check=True, timeout=60)
        git(other, "config", "user.name", "Other")
        git(other, "config", "user.email", "other@office.local")
        (other / "src" / "app.py").write_text("print('other')\n", encoding="utf-8")
        git(other, "commit", "-qam", "fix(app): чужая правка")
        git(other, "push", "-q", "origin", "task/T-1")
        self.server.refresh()
        self.change("src/app.py", "print('v3')\n")
        git(self.work, "commit", "-qam", "fix(app): ещё правка")
        code, data = self.run_op("push", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "remote-ahead"))
        git(self.work, "switch", "-q", "main")
        code, data = self.run_op("push", "--task-id", "T-1", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "on-base-branch")

    def test_mr_creates_and_reuses(self):
        self.task_branch()
        self.change("src/app.py", "print('v2')\n")
        git(self.work, "commit", "-qam", "fix(app): обработка неизвестного города")
        self.run_op("push", "--task-id", "T-1", "--apply")
        code, data = self.run_op("mr", "--task-id", "T-1")
        self.assertEqual((code, data["status"]), (0, "dry-run"))
        self.assertEqual(self.server.pulls, {})
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(len(self.server.pulls), 1)
        pull = self.server.pulls[1]
        self.assertEqual((pull["head"]["ref"], pull["base"]["ref"], pull["title"]), ("task/T-1", "main", "fix(app): обработка неизвестного города"))
        self.assertIn("T-1", pull["body"])
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual((code, checks(data)["mr-exists"]), (0, "ok"))
        self.assertEqual(len(self.server.pulls), 1)
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply", env={"MOCK_GIT_TOKEN": "wrong"})
        self.assertEqual(data["blockers"][0]["code"], "api-rejected")
        self.assertEqual(len(self.server.pulls), 1)
        profile = json.loads((self.work / ".harness" / "project.json").read_text(encoding="utf-8"))
        profile["repositories"][0]["provider"] = "github"
        (self.work / ".harness" / "project.json").write_text(json.dumps(profile), encoding="utf-8")
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual(data["blockers"][0]["code"], "provider-unsupported")

    def test_submit_resumes_after_interruption(self):
        self.task_branch()
        self.change("src/app.py", "print('v2')\n")
        code, data = self.run_op("submit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города")
        self.assertEqual((code, data["status"]), (0, "dry-run"))
        self.assertEqual((self.remote_head("task/T-1"), self.server.pulls), ("", {}))
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города", "--apply")
        self.assertEqual(code, 0)
        head = self.head()
        code, data = self.run_op("submit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города", "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(self.head(), head)
        self.assertEqual(self.remote_head("task/T-1"), head)
        self.assertEqual(len(self.server.pulls), 1)
        code, data = self.run_op("submit", "--task", str(self.task), "--message", "fix(app): обработка неизвестного города", "--apply")
        self.assertEqual((code, checks(data)["mr-exists"]), (0, "ok"))
        self.assertEqual((len(self.server.pulls), self.head()), (1, head))
        self.change("src/app.py", "print('v3')\n")
        code, data = self.run_op("submit", "--task", str(self.task), "--message", "fix(app): уточнение", "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(len(self.server.pulls), 1)
        self.assertEqual(self.remote_head("task/T-1"), self.head())
        self.assertEqual(self.server.pulls[1]["head"]["sha"], self.head())

    def test_merge_is_protected(self):
        self.task_branch()
        self.change("src/app.py", "print('v2')\n")
        code, data = self.run_op("submit", "--task", str(self.task), "--message", "fix(app): правка", "--apply")
        self.assertEqual(code, 0)
        base = ("merge", "--mr", "1", "--confirm", "1", "--task-id", "T-1")
        code, data = self.run_op(*base, "--apply")
        self.assertEqual(data["blockers"][0]["code"], "verdict-required")
        bad = dict(VERDICT, criteria=[{"criterion": "Поведение исправлено", "verdict": "unverified", "evidence": ""}])
        (self.base / "bad-verdict.json").write_text(json.dumps(bad), encoding="utf-8")
        code, data = self.run_op(*base, "--verdict", str(self.base / "bad-verdict.json"), "--apply")
        self.assertEqual(data["blockers"][0]["code"], "verdict-not-accepted")
        code, data = self.run_op("merge", "--mr", "1", "--task-id", "T-1", "--verdict", str(self.verdict), "--apply")
        self.assertEqual(data["blockers"][0]["code"], "confirm-mismatch")
        code, data = self.run_op(*base, "--verdict", str(self.verdict))
        self.assertEqual((code, data["status"]), (0, "dry-run"))
        self.assertFalse(self.server.pulls[1]["merged"])
        self.server.status = {"state": "pending", "statuses": []}
        code, data = self.run_op("merge", "--mr", "1", "--confirm", "1", "--task-id", "T-1", "--verdict", str(self.verdict), "--apply")
        self.assertEqual(data["blockers"][0]["code"], "checks-not-green")
        self.server.status = {"state": "success", "statuses": []}
        self.change("src/app.py", "print('v3')\n")
        git(self.work, "commit", "-qam", "fix(app): после MR")
        code, data = self.run_op("merge", "--mr", "1", "--confirm", "1", "--task-id", "T-1", "--verdict", str(self.verdict), "--apply")
        self.assertEqual(data["blockers"][0]["code"], "head-mismatch")
        git(self.work, "reset", "-q", "--hard", "HEAD~1")
        code, data = self.run_op("merge", "--mr", "1", "--confirm", "1", "--task-id", "T-1", "--verdict", str(self.verdict), "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertTrue(self.server.pulls[1]["merged"])
        code, data = self.run_op("merge", "--mr", "1", "--confirm", "1", "--task-id", "T-1", "--verdict", str(self.verdict), "--apply")
        self.assertEqual((code, checks(data)["merged"]), (0, "ok"))

    def test_failures_and_repeated_calls(self):
        self.task_branch()
        self.change("src/app.py", "print('v2')\n")
        head = self.head()
        first = self.run_op("status", "--task", str(self.task))[1]
        second = self.run_op("status", "--task", str(self.task))[1]
        self.assertEqual((first["changes"], first["checks"]), (second["changes"], second["checks"]))
        self.assertEqual(self.head(), head)
        git(self.work, "config", "--unset", "user.email")
        git(self.work, "config", "--unset", "user.name")
        code, data = self.run_op("commit", "--task", str(self.task), "--message", "fix(app): правка", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "commit-failed"))
        self.assertEqual(self.head(), head)
        git(self.work, "config", "user.name", "Developer")
        git(self.work, "config", "user.email", "developer@office.local")
        git(self.work, "remote", "set-url", "origin", str(self.base / "missing.git"))
        code, data = self.run_op("push", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "fetch-failed"))
        git(self.work, "remote", "set-url", "origin", self.url)
        git(self.work, "remote", "set-url", "--push", "origin", str(self.base / "missing.git"))
        code, data = self.run_op("push", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "push-failed"))
        git(self.work, "remote", "set-url", "--push", "origin", str(self.remote))
        self.run_op("commit", "--task", str(self.task), "--message", "fix(app): правка", "--apply")
        self.run_op("push", "--task-id", "T-1", "--apply")
        self.server.fail = {"method": "POST", "path": "/pulls", "code": 500}
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "api-rejected"))
        self.assertEqual(self.server.pulls, {})
        self.server.fail = None
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(len(self.server.pulls), 1)
        self.server.stop()
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "api-failed"))

    def test_secret_unavailable(self):
        self.task_branch()
        profile = json.loads((self.work / ".harness" / "project.json").read_text(encoding="utf-8"))
        del profile["repositories"][0]["secret"]
        (self.work / ".harness" / "project.json").write_text(json.dumps(profile), encoding="utf-8")
        code, data = self.run_op("mr", "--task-id", "T-1", "--apply")
        self.assertEqual((code, data["blockers"][0]["code"]), (2, "secret-unavailable"))
        self.assertEqual(self.server.requests, [])


if __name__ == "__main__":
    unittest.main()

