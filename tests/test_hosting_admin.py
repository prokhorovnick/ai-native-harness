"""Хостинг продукта в Gitea: организация, репозиторий, клон — на поддельном API."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "developer" / "developer-git" / "scripts" / "hosting_admin.py"

PROFILE = {
    "product": {"id": "delivery", "name": "Delivery"},
    "profile": "web",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin",
                       "defaultBranch": "main", "secret": "GIT_TOKEN"}],
    "development": {"stack": "python", "buildSystem": "pip", "commands": {}},
    "platforms": [{"platform": "linux", "architectures": ["x86_64"], "artifact": "a.tar.gz"}],
    "hosting": {"provider": "gitea", "organization": "delivery", "private": True},
    "secrets": [{"name": "GIT_TOKEN", "store": "office"}],
}


class FakeGitea:
    """Поддельный API Gitea: организации, репозитории, ветки."""

    def __init__(self) -> None:
        self.orgs: dict[str, dict] = {}
        self.repos: dict[str, dict] = {}
        self.branches: dict[str, set[str]] = {}
        self.calls: list[tuple[str, str, object]] = []
        self.org_error = 0
        self.repo_error = 0
        self.server = http.server.HTTPServer(("127.0.0.1", 0), self.handler())
        self.host, self.port = self.server.server_address
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def handler(self):
        gitea = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):  # тишина
                return

            def _send(self, code: int, payload: object) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                parts = [item for item in parsed.path.split("/") if item]
                gitea.calls.append(("GET", parsed.path, None))
                if parts[:3] == ["api", "v1", "user"] and "orgs" in parts:
                    self._send(200, list(gitea.orgs.values()))
                    return
                if parts[:3] == ["api", "v1", "orgs"] and len(parts) == 5 and parts[4] == "repos":
                    owner = parts[3]
                    self._send(200, [item for item in gitea.repos.values() if item["owner"] == owner])
                    return
                if parts[:3] == ["api", "v1", "repos"] and len(parts) == 5:
                    key = f"{parts[3]}/{parts[4]}"
                    if key not in gitea.repos:
                        self._send(404, {"message": "not found"})
                        return
                    self._send(200, gitea.repos[key])
                    return
                self._send(404, {"message": "not found"})

            def do_POST(self):  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                parts = [item for item in parsed.path.split("/") if item]
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                gitea.calls.append(("POST", parsed.path, body))
                if parts[:3] == ["api", "v1", "orgs"] and len(parts) == 3:
                    if gitea.org_error:
                        self._send(gitea.org_error, {"message": "denied"})
                        return
                    name = body.get("username")
                    if name in gitea.orgs:
                        self._send(409, {"message": "already exists"})
                        return
                    gitea.orgs[name] = {"username": name, "private": body.get("visibility") == "private",
                                         "html_url": f"{gitea.url()}/{name}"}
                    self._send(201, gitea.orgs[name])
                    return
                if parts[:3] == ["api", "v1", "orgs"] and len(parts) == 5 and parts[4] == "repos":
                    if gitea.repo_error:
                        self._send(gitea.repo_error, {"message": "denied"})
                        return
                    owner, name = parts[3], body.get("name")
                    key = f"{owner}/{name}"
                    if key in gitea.repos:
                        self._send(409, {"message": "already exists"})
                        return
                    gitea.repos[key] = {"full_name": key, "owner": owner, "name": name,
                                        "private": bool(body.get("private")), "default_branch": body.get("default_branch"),
                                        "html_url": f"{gitea.url()}/{key}"}
                    self._send(201, gitea.repos[key])
                    return
                self._send(404, {"message": "not found"})

        return Handler


class HostingAdminTest(unittest.TestCase):

    def setUp(self) -> None:
        self.gitea = FakeGitea()
        self.addCleanup(self.gitea.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.root / ".harness").mkdir()
        (self.root / ".harness" / "project.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, timeout=60)
        subprocess.run(["git", "-C", str(self.root), "remote", "add", "origin",
                        f"{self.gitea.url()}/delivery/product-delivery.git"], check=True, timeout=60)
        self.key = self.root / "fake-key.sh"
        self.key.write_text("#!/bin/sh\nexport GIT_TOKEN=token-value\n", encoding="utf-8")
        self.key.chmod(0o755)
        self.secrets = self.root / "skills" / "office" / "office-secrets" / "scripts"
        self.secrets.mkdir(parents=True)
        (self.secrets / "office-key.mjs").write_text(
            "import {execFileSync} from 'node:child_process';\n"
            "const i=process.argv.indexOf('--');\n"
            "const key=process.argv[process.argv.indexOf('--key')+1];\n"
            "process.env[key]='token-value';\n"
            "const r=execFileSync(process.argv[i+1],process.argv.slice(i+2),{env:process.env,encoding:'utf8'});\n"
            "process.stdout.write(r);\n", encoding="utf-8")

    def call(self, *args: str, expect_code: int | None = None) -> dict:
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args, "--root", str(self.root)],
                              capture_output=True, text=True, timeout=120)
        if not proc.stdout.strip():
            raise AssertionError(f"нет вывода: {proc.stderr[-600:]}")
        data = json.loads(proc.stdout)
        if expect_code is not None:
            self.assertEqual(proc.returncode, expect_code, data)
        return data

    def checks(self, data: dict) -> dict:
        return {item["name"]: item["status"] for item in data["checks"]}

    def test_org_creates_private_organization(self):
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply", expect_code=0)
        self.assertEqual(self.checks(data)["organization"], "ok")
        self.assertIn("delivery", self.gitea.orgs)
        self.assertTrue(self.gitea.orgs["delivery"]["private"])

    def test_org_is_idempotent(self):
        self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply")
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply")
        self.assertEqual(self.checks(data)["organization"], "ok")
        self.assertEqual(len(self.gitea.orgs), 1)

    def test_org_dry_run_creates_nothing(self):
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1")
        self.assertEqual(data["status"], "dry-run")
        self.assertEqual(self.gitea.orgs, {})

    def test_org_reports_permission_denied(self):
        self.gitea.org_error = 403
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply", expect_code=2)
        self.assertEqual(data["status"], "blocked")
        self.assertTrue(data["blockers"])

    def test_org_rejects_bad_name(self):
        data = self.call("org", "--organization", "Delivery Org", "--task-id", "T-1", "--apply", expect_code=2)
        self.assertEqual(data["blockers"][0]["code"], "bad-organization")

    def test_repo_creates_private_repository(self):
        self.gitea.orgs["delivery"] = {"username": "delivery", "private": True}
        data = self.call("repo", "--organization", "delivery", "--name", "product-delivery",
                        "--task-id", "T-1", "--apply", expect_code=0)
        self.assertEqual(self.checks(data)["repository"], "ok")
        self.assertTrue(self.gitea.repos["delivery/product-delivery"]["private"])

    def test_repo_is_idempotent(self):
        self.gitea.orgs["delivery"] = {"username": "delivery", "private": True}
        self.call("repo", "--organization", "delivery", "--name", "product-delivery", "--task-id", "T-1", "--apply")
        data = self.call("repo", "--organization", "delivery", "--name", "product-delivery",
                        "--task-id", "T-1", "--apply")
        self.assertEqual(self.checks(data)["repository"], "ok")
        self.assertEqual(len(self.gitea.repos), 1)

    def test_repo_refuses_public_repository(self):
        self.gitea.repos["delivery/product-delivery"] = {"full_name": "delivery/product-delivery",
                                                         "owner": "delivery", "name": "product-delivery",
                                                         "private": False, "default_branch": "main"}
        data = self.call("repo", "--organization", "delivery", "--name", "product-delivery",
                        "--task-id", "T-1", "--apply", expect_code=2)
        self.assertEqual(data["blockers"][0]["code"], "repository-public")

    def test_repo_rejects_bad_name(self):
        data = self.call("repo", "--organization", "delivery", "--name", "Product_Delivery",
                        "--task-id", "T-1", "--apply", expect_code=2)
        self.assertEqual(data["blockers"][0]["code"], "bad-repository-name")

    def test_status_lists_repositories(self):
        self.gitea.orgs["delivery"] = {"username": "delivery", "private": True}
        self.gitea.repos["delivery/product-delivery"] = {"full_name": "delivery/product-delivery",
                                                         "owner": "delivery", "name": "product-delivery",
                                                         "private": True, "default_branch": "main"}
        data = self.call("status", "--organization", "delivery")
        self.assertEqual(self.checks(data)["organization"], "ok")
        self.assertEqual(self.checks(data)["repositories"], "ok")

    def test_status_without_organization_is_informational(self):
        profile = dict(PROFILE)
        profile.pop("hosting")
        (self.root / ".harness" / "project.json").write_text(json.dumps(profile), encoding="utf-8")
        data = self.call("status")
        self.assertEqual(data["status"], "ok")

    def test_secret_missing_blocks_operation(self):
        profile = json.loads(json.dumps(PROFILE))
        profile["secrets"] = []
        profile["repositories"][0].pop("secret")
        (self.root / ".harness" / "project.json").write_text(json.dumps(profile), encoding="utf-8")
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply", expect_code=2)
        self.assertEqual(data["blockers"][0]["code"], "secret-unavailable")

    def test_secret_mechanism_found_in_installed_copy(self):
        """Механизм секретов ищется и в установленной копии `.opencode/` (R15)."""
        installed = self.root / ".opencode" / "skills" / "office" / "office-secrets" / "scripts"
        installed.mkdir(parents=True)
        for name in ("office-key.mjs", "project-office-key.mjs"):
            source = self.secrets / name
            if source.is_file():
                shutil.copy2(source, installed / name)
        shutil.rmtree(self.secrets)
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply", expect_code=0)
        self.assertEqual(self.checks(data)["organization"], "ok")

    def test_host_from_profile_is_used_without_remote(self):
        """Адрес хостинга берётся из профиля, когда remote нет (R14)."""
        profile = json.loads((self.root / ".harness" / "project.json").read_text(encoding="utf-8"))
        profile["hosting"]["host"] = f"http://127.0.0.1:{self.gitea.port}/api/v1"
        (self.root / ".harness" / "project.json").write_text(json.dumps(profile), encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "remote", "remove", "origin"], check=False, timeout=60)
        data = self.call("org", "--organization", "delivery", "--task-id", "T-1", "--apply", expect_code=0)
        self.assertEqual(self.checks(data)["organization"], "ok")

    def test_envelope_follows_common_contract(self):
        data = self.call("status", "--organization", "delivery")
        self.assertEqual(data["contract"], "harness-cli/1")
        for field in ("taskId", "operation", "status", "duration", "retryability", "dryRun",
                      "checks", "evidence", "artifacts", "changes", "blockers", "commands", "limits"):
            self.assertIn(field, data)


if __name__ == "__main__":
    unittest.main()
