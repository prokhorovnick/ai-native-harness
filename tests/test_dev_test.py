"""Скилл developer-test: план и запуск проверок проекта, область влияния изменений."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "developer" / "developer-test" / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "projects"
sys.path.insert(0, str(SCRIPTS))
from adapters import affected_cargo_packages, affected_workspaces  # noqa: E402


def run(work: Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / "test.py"), *args, "--root", str(work)],
                          capture_output=True, text=True, timeout=300)
    if not proc.stdout.strip():
        raise AssertionError(f"нет вывода: {proc.stderr[-800:]}")
    return proc.returncode, json.loads(proc.stdout)


def profile(stack: str, build: str, commands: dict | None = None, **extra) -> dict:
    data = {
        "product": {"id": "zephyr", "name": "Zephyr"},
        "profile": "library",
        "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main"}],
        "development": {"stack": stack, "buildSystem": build, "commands": commands or {}},
        "platforms": [{"platform": "linux", "architectures": ["x86_64"]}],
    }
    data.update(extra)
    return data


def project(tmp: str, name: str, data: dict, git: bool = False) -> Path:
    target = Path(tempfile.mkdtemp(prefix=name + "-", dir=tmp)) / name
    shutil.copytree(FIXTURES / name, target)
    (target / ".harness").mkdir()
    (target / ".harness" / "project.json").write_text(json.dumps(data), encoding="utf-8")
    if git:
        subprocess.run(["git", "init", "-q", "-b", "main", str(target)], check=True, timeout=60)
        subprocess.run(["git", "-C", str(target), "add", "-A"], check=True, timeout=60)
        subprocess.run(["git", "-C", str(target), "-c", "user.name=Developer", "-c", "user.email=developer@office.local",
                        "commit", "-q", "-m", "chore: init"], check=True, timeout=60)
    return target


def checks(data: dict) -> dict[str, str]:
    return {item["name"]: item["status"] for item in data["checks"]}


def planned(data: dict) -> list[str]:
    return [item["path"] for item in data["changes"]]


class DeveloperTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_plan_and_run_python(self):
        work = project(self.tmp, "python-service", profile("python", "pip"))
        code, data = run(work, "plan")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertIn("python3 -m unittest discover -s tests", planned(data))
        self.assertEqual(checks(data)["lint"], "skipped")
        self.assertEqual(checks(data)["build"], "skipped")
        code, data = run(work, "test")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(checks(data)["test"], "ok")
        self.assertTrue(data["evidence"])
        code, data = run(work, "verify")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertEqual(checks(data)["test"], "ok")
        self.assertEqual(checks(data)["fmt"], "skipped")

    def test_failing_test_is_failed(self):
        work = project(self.tmp, "python-service", profile("python", "pip"))
        (work / "tests" / "test_fail.py").write_text("import unittest\n\n\nclass FailTest(unittest.TestCase):\n    def test_fail(self):\n        self.assertTrue(False)\n", encoding="utf-8")
        code, data = run(work, "test")
        self.assertEqual((code, data["status"]), (1, "failed"))
        self.assertEqual(checks(data)["test"], "failed")
        self.assertEqual(data["blockers"], [])
        log = work / data["commands"][-1]["logs"]["err"]
        self.assertIn("FAIL", log.read_text(encoding="utf-8"))
        self.assertIn("FAIL", data["commands"][-1]["tail"])

    def test_js_uses_project_package_manager(self):
        work = project(self.tmp, "js-app", profile("javascript", "npm"))
        code, data = run(work, "plan")
        self.assertIn("npm run test", planned(data))
        self.assertIn("npm run build", planned(data))
        self.assertEqual(checks(data)["lint"], "skipped")
        work = project(self.tmp, "js-app", profile("javascript", "pnpm"))
        (work / "package-lock.json").unlink()
        (work / "pnpm-lock.yaml").write_text("", encoding="utf-8")
        code, data = run(work, "plan", "test")
        self.assertEqual(planned(data), ["pnpm run test"])
        if shutil.which("npm") and shutil.which("node"):
            work = project(self.tmp, "js-app", profile("javascript", "npm"))
            code, data = run(work, "test")
            self.assertEqual((code, data["status"]), (0, "ok"))

    def test_cargo_and_cmake_plans(self):
        work = project(self.tmp, "rust-cli", profile("rust", "cargo"))
        code, data = run(work, "plan")
        self.assertIn("cargo test", planned(data))
        self.assertIn("cargo clippy --all-targets", planned(data))
        self.assertIn("cargo fmt --check", planned(data))
        code, data = run(work, "plan", "test", "--changed")
        self.assertEqual(planned(data), ["cargo test"])
        if shutil.which("cargo") is None:
            code, data = run(work, "test")
            self.assertEqual((code, data["status"], data["blockers"][0]["code"]), (2, "blocked", "tool-missing"))
        work = project(self.tmp, "cpp-lib", profile("cpp", "cmake"))
        code, data = run(work, "plan", "build")
        self.assertEqual(planned(data), ["cmake -S . -B build", "cmake --build build"])
        code, data = run(work, "plan", "test")
        self.assertEqual(planned(data), ["cmake -S . -B build", "ctest --test-dir build --output-on-failure"])
        metadata = {"packages": [
            {"name": "core", "manifest_path": "/repo/core/Cargo.toml", "dependencies": []},
            {"name": "app", "manifest_path": "/repo/app/Cargo.toml", "dependencies": [{"name": "core"}]},
        ]}
        self.assertEqual(affected_cargo_packages(Path("/repo"), ["core/src/lib.rs"], metadata)[0], ["app", "core"])
        self.assertEqual(affected_cargo_packages(Path("/repo"), ["README.md"], metadata)[0], [])
        self.assertEqual(affected_cargo_packages(Path("/repo"), ["core/src/lib.rs"], None)[0], [])

    def test_unsupported_stack_unsafe_command_and_profile(self):
        work = project(self.tmp, "python-service", profile("go", "go"))
        code, data = run(work, "test")
        self.assertEqual((code, data["status"], data["blockers"][0]["code"]), (2, "blocked", "unsupported-stack"))
        data = profile("go", "go", {"test": "go test ./...", "build": "go build ./..."})
        work = project(self.tmp, "python-service", data)
        code, data = run(work, "plan", "test")
        self.assertEqual(planned(data), ["go test ./..."])
        work = project(self.tmp, "python-service", profile("python", "pip", {"test": "python3 -m unittest && echo ok"}))
        code, data = run(work, "test")
        self.assertEqual((code, data["status"], data["blockers"][0]["code"]), (2, "blocked", "unsafe-command"))
        empty = Path(tempfile.mkdtemp(dir=self.tmp))
        code, data = run(empty, "test")
        self.assertEqual(data["blockers"][0]["code"], "profile-missing")

    def test_changed_scope_python_and_components(self):
        work = project(self.tmp, "python-service", profile("python", "pip"), git=True)
        (work / "weather" / "service.py").write_text("# изменено\n", encoding="utf-8")
        code, data = run(work, "test", "--changed")
        self.assertEqual(planned(data), [])
        self.assertEqual(data["commands"][-1]["argv"], ["python3", "-m", "unittest", "tests/test_service.py"])
        (work / "weather" / "extra.py").write_text("# без теста\n", encoding="utf-8")
        code, data = run(work, "test", "--changed")
        self.assertEqual(data["commands"][-1]["argv"], ["python3", "-m", "unittest", "discover", "-s", "tests"])
        (work / "weather" / "extra.py").unlink()
        data = profile("other", "other", components=[
            {"id": "api", "path": "packages/api", "stack": "python"},
            {"id": "web", "path": "packages/web", "stack": "javascript", "buildSystem": "npm"},
        ])
        work = project(self.tmp, "monorepo", data, git=True)
        code, data = run(work, "plan", "test")
        self.assertEqual(planned(data), ["python3 -m unittest", "npm run test"])
        (work / "packages" / "web" / "src" / "index.mjs").write_text("// изменено\n", encoding="utf-8")
        code, data = run(work, "plan", "test", "--changed")
        self.assertEqual(planned(data), ["npm run test"])
        self.assertIn("api: без изменений", next(item["detail"] for item in data["checks"] if item["name"] == "test"))
        if shutil.which("npm") and shutil.which("node"):
            code, data = run(work, "test", "--changed")
            self.assertEqual((code, data["status"]), (0, "ok"))
            programs = [item["argv"][0] for item in data["commands"]]
            self.assertEqual((programs.count("npm"), "python3" in programs), (1, False))

    def test_timeout_and_plan_does_not_execute(self):
        marker = Path(self.tmp) / "marker"
        work = project(self.tmp, "python-service", profile("python", "pip", {"test": f"python3 -c \"open('{marker}', 'w').close()\""}))
        code, data = run(work, "plan", "test")
        self.assertEqual(code, 0)
        self.assertFalse(marker.exists())
        code, data = run(work, "test")
        self.assertEqual((code, data["status"]), (0, "ok"))
        self.assertTrue(marker.exists())
        work = project(self.tmp, "python-service", profile("python", "pip", {"test": "python3 -c \"import time; time.sleep(30)\""}))
        code, data = run(work, "test", "--timeout", "1")
        self.assertEqual((code, data["status"]), (3, "timeout"))
        self.assertTrue(data["commands"][-1]["timedOut"])

    def test_js_workspace_impact(self):
        work = Path(tempfile.mkdtemp(dir=self.tmp))
        (work / "packages" / "a" / "src").mkdir(parents=True)
        (work / "packages" / "b" / "src").mkdir(parents=True)
        (work / "package.json").write_text(json.dumps({"name": "root", "workspaces": ["packages/*"]}), encoding="utf-8")
        (work / "packages" / "a" / "package.json").write_text(json.dumps({"name": "a", "dependencies": {"b": "*"}}), encoding="utf-8")
        (work / "packages" / "b" / "package.json").write_text(json.dumps({"name": "b"}), encoding="utf-8")
        self.assertEqual(affected_workspaces(work, ["packages/b/src/index.js"])[0], ["a", "b"])
        self.assertEqual(affected_workspaces(work, ["packages/a/src/index.js"])[0], ["a"])
        self.assertEqual(affected_workspaces(work, ["README.md"])[0], [])


if __name__ == "__main__":
    unittest.main()
