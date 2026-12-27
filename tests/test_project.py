"""Параметры проекта: обнаружение, профиль, окружения и проверка готовности."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "office" / "office-project" / "scripts" / "project.py"
FIXTURES = ROOT / "tests" / "fixtures" / "projects"

VALID = {
    "product": {"id": "zephyr", "name": "Zephyr"},
    "profile": "web",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main", "secret": "GIT_TOKEN"}],
    "development": {"stack": "python", "buildSystem": "pip",
                    "commands": {"test": "python3 -m unittest discover -s tests", "build": "python3 -m build"}},
    "platforms": [{"platform": "linux", "architectures": ["x86_64"], "artifact": "zephyr-linux-x86_64.tar.gz"}],
    "environments": ["stand-linux"],
    "ci": {"provider": "gitea-actions", "maxActiveStands": 1},
    "budget": {"currency": "RUB", "monthlyLimit": 20000},
    "secrets": [{"name": "GIT_TOKEN", "store": "office"}],
}
ENV_STAND = {
    "id": "stand-linux", "kind": "stand", "platform": "linux", "host": "zephyr-vm-linux", "access": "ssh",
    "secrets": [{"name": "OS_PASSWORD", "store": "office"}],
    "checks": [{"name": "runner", "command": "systemctl is-active gitea-runner"}],
}


def run(*args: str, cwd: Path | None = None, script: Path = SCRIPT) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(script), *args], cwd=cwd, capture_output=True, text=True, timeout=120)
    return json.loads(proc.stdout)


def copy_fixture(name: str, tmp: str) -> Path:
    target = Path(tempfile.mkdtemp(prefix=name + "-", dir=tmp)) / name
    shutil.copytree(FIXTURES / name, target)
    return target


def init_git(project: Path, remote: str = "origin", url: str = "https://gitea.example/zephyr", branch: str = "main") -> None:
    (project / ".git").mkdir(exist_ok=True)
    (project / ".git" / "config").write_text(f'[remote "{remote}"]\n\turl = {url}\n', encoding="utf-8")
    (project / ".git" / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")


def write_profile(project: Path, profile: dict | None = None, envs: dict | None = None) -> None:
    (project / ".harness").mkdir(exist_ok=True)
    (project / ".harness" / "project.json").write_text(json.dumps(profile or VALID), encoding="utf-8")
    directory = project / ".harness" / "environments"
    for env_id, data in ({"stand-linux": ENV_STAND} if envs is None else envs).items():
        directory.mkdir(exist_ok=True)
        (directory / f"{env_id}.json").write_text(json.dumps(data), encoding="utf-8")


def snapshot(directory: Path) -> dict[str, bytes]:
    return {str(path.relative_to(directory)): path.read_bytes() for path in sorted(directory.rglob("*")) if path.is_file()}


def statuses(data: dict) -> dict[str, str]:
    return {item["name"]: item["status"] for item in data["checks"]}


class DetectTest(unittest.TestCase):
    def test_stacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            expected = {"python-service": ("python", "pip"), "js-app": ("javascript", "npm"),
                        "cpp-lib": ("cpp", "cmake"), "rust-cli": ("rust", "cargo")}
            for name, (stack, build) in expected.items():
                data = run("detect", "--root", str(copy_fixture(name, tmp)))
                self.assertTrue(data["ok"])
                self.assertEqual(data["detected"]["stack"]["stack"], stack, name)
                self.assertEqual(data["detected"]["stack"]["buildSystem"], build, name)
            scripts = run("detect", "--root", str(copy_fixture("js-app", tmp)))["detected"]["stack"]["commands"]
            self.assertEqual(scripts, {"test": "npm run test", "build": "npm run build"})

    def test_package_managers_and_typescript(self):
        with tempfile.TemporaryDirectory() as tmp:
            for lock, manager in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun")):
                project = copy_fixture("js-app", tmp)
                (project / "package-lock.json").unlink()
                (project / lock).write_text("", encoding="utf-8")
                stack = run("detect", "--root", str(project))["detected"]["stack"]
                self.assertEqual(stack["buildSystem"], manager)
                self.assertEqual(stack["tools"], ["node", manager])
                self.assertEqual(stack["commands"]["build"], f"{manager} run build")
            (project / "tsconfig.json").write_text("{}\n", encoding="utf-8")
            self.assertEqual(run("detect", "--root", str(project))["detected"]["stack"]["stack"], "typescript")

    def test_empty_and_monorepo(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = run("detect", "--root", str(copy_fixture("empty", tmp)))
            self.assertIsNone(empty["detected"]["stack"])
            self.assertEqual(empty["proposed"]["platforms"], [])
            self.assertEqual(empty["proposed"]["development"]["stack"], "other")
            self.assertTrue(any("матрица платформ" in note for note in empty["notes"]))
            monorepo = run("detect", "--root", str(copy_fixture("monorepo", tmp)))
            self.assertIsNone(monorepo["detected"]["stack"])
            self.assertEqual([(item["path"], item["stack"]) for item in monorepo["detected"]["components"]],
                             [("packages/api", "python"), ("packages/web", "javascript")])
            self.assertEqual([item["id"] for item in monorepo["proposed"]["components"]], ["api", "web"])

    def test_git_ci_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            (project / ".gitea" / "workflows").mkdir(parents=True)
            (project / "knowledge.md").write_text("# Знание\n", encoding="utf-8")
            for url, provider in (("https://gitea.example/zephyr", "gitea"), ("https://github.com/acme/zephyr.git", "github"),
                                  ("git@gitlab.com:acme/zephyr.git", "gitlab"), ("https://git.example.ru/acme/zephyr.git", "other")):
                init_git(project, url=url)
                data = run("detect", "--root", str(project))
                self.assertEqual(data["detected"]["git"]["remotes"], {"origin": url})
                self.assertEqual(data["detected"]["git"]["branch"], "main")
                self.assertEqual(data["proposed"]["repositories"][0]["provider"], provider, url)
                self.assertTrue(data["detected"]["ci"]["gitea-actions"])
                self.assertTrue(data["detected"]["docs"]["knowledge"])
                self.assertEqual(any("провайдер" in note for note in data["notes"]), provider == "other")

    def test_detect_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("monorepo", tmp)
            init_git(project)
            before = snapshot(project)
            run("detect", "--root", str(project))
            self.assertEqual(snapshot(project), before)


class ProfileTest(unittest.TestCase):
    def test_init_refuses_incomplete_and_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            (project / "knowledge.md").write_text("# Знание\n", encoding="utf-8")
            first = run("init", "--root", str(project))
            self.assertFalse(first["ok"])
            self.assertEqual(first["status"], "incompatible")
            self.assertIn("platforms", first["detail"])
            self.assertFalse((project / ".harness" / "project.json").exists())
            source = Path(tmp) / "profile.json"
            source.write_text(json.dumps(VALID), encoding="utf-8")
            created = run("init", "--root", str(project), "--profile", str(source))
            self.assertTrue(created["ok"], created)
            self.assertTrue(any("stand-linux" in note for note in created["notes"]))
            self.assertTrue((project / ".harness" / "state" / ".gitignore").is_file())
            before = (project / ".harness" / "project.json").read_bytes()
            again = run("init", "--root", str(project), "--profile", str(source))
            self.assertEqual(again["status"], "refused")
            self.assertEqual((project / ".harness" / "project.json").read_bytes(), before)
            forced = run("init", "--root", str(project), "--profile", str(source), "--force")
            self.assertTrue(forced["ok"])
            self.assertEqual((project / ".harness" / "project.json").read_bytes(), before)
            self.assertEqual(run("show", "--root", str(project))["profile"], VALID)
            self.assertEqual((project / "knowledge.md").read_text(encoding="utf-8"), "# Знание\n")

    def test_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("empty", tmp)
            broken = json.loads(json.dumps(VALID))
            broken["product"]["id"] = "Zephyr!"
            broken["platforms"][0]["platform"] = "symbian"
            broken["platforms"][0]["architectures"] = []
            broken["ci"]["maxActiveStands"] = 0
            broken["extra"] = 1
            source = Path(tmp) / "broken.json"
            source.write_text(json.dumps(broken), encoding="utf-8")
            data = run("init", "--root", str(project), "--profile", str(source))
            self.assertFalse(data["ok"])
            for fragment in ("product.id", "platforms[0].platform", "platforms[0].architectures", "maxActiveStands", "extra"):
                self.assertIn(fragment, data["detail"])
            self.assertFalse((project / ".harness").exists())

    def test_profile_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("empty", tmp)
            profiles = FIXTURES.parent / "profiles"
            for name in ("minimal", "web", "mobile"):
                data = run("init", "--root", str(project), "--profile", str(profiles / f"{name}.json"), "--force")
                self.assertTrue(data["ok"], (name, data.get("detail")))
            broken = run("init", "--root", str(project), "--profile", str(profiles / "broken.json"), "--force")
            self.assertFalse(broken["ok"])
            for fragment in ("product.id", "product.name", "repositories", "platforms", "maxActiveStands", "extra"):
                self.assertIn(fragment, broken["detail"])

    def test_environment_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            write_profile(project, envs={})
            shown = run("show", "--root", str(project))
            self.assertTrue(shown["ok"])
            self.assertEqual(shown["environments"][0]["status"], "missing")
            write_profile(project, envs={"stand-linux": {**ENV_STAND, "id": "other"}})
            shown = run("show", "--root", str(project))
            self.assertEqual(shown["environments"][0]["status"], "incompatible")
            self.assertIn("$.id", shown["environments"][0]["detail"])
            write_profile(project, envs={"stand-linux": {**ENV_STAND, "access": "telnet"}})
            shown = run("show", "--root", str(project))
            self.assertEqual(shown["environments"][0]["status"], "incompatible")
            self.assertIn("$.access", shown["environments"][0]["detail"])
            write_profile(project, envs={"stand-linux": ENV_STAND, "prod": {"id": "prod", "kind": "prod", "platform": "linux"}})
            shown = run("show", "--root", str(project))
            self.assertEqual({item["name"]: item["status"] for item in shown["environments"]},
                             {"environment:stand-linux": "ready", "environment:prod": "unknown"})


class IsolationTest(unittest.TestCase):
    def test_same_name_projects_are_isolated(self):
        # Два проекта с одинаковым относительным именем: профили, окружения и состояние не смешиваются.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            projects = {}
            for parent, product, host in (("alpha", "alpha", "alpha-vm-linux"), ("beta", "beta", "beta-vm-linux")):
                target = base / parent / "service"
                shutil.copytree(FIXTURES / "python-service", target)
                init_git(target, url=f"https://gitea.example/{product}")
                profile = json.loads(json.dumps(VALID))
                profile["product"] = {"id": product, "name": product.title()}
                profile["ci"] = {"provider": "gitea-actions", "maxActiveStands": 2 if product == "alpha" else 1}
                write_profile(target, profile=profile, envs={"stand-linux": {**ENV_STAND, "host": host}})
                (target / ".harness" / "state").mkdir()
                (target / ".harness" / "state" / "marker.txt").write_text(product, encoding="utf-8")
                projects[product] = target
            before = {name: snapshot(path) for name, path in projects.items()}
            for product, path in projects.items():
                shown = run("show", "--root", str(path))
                self.assertTrue(shown["ok"], shown)
                self.assertEqual(shown["profile"]["product"]["id"], product)
                self.assertEqual(shown["profile"]["environments"], ["stand-linux"])
                doctor = run("doctor", "--root", str(path), "--stand", "linux")
                self.assertEqual(doctor["root"], str(path))
                self.assertEqual(doctor["limits"]["maxActiveStands"], 2 if product == "alpha" else 1)
                self.assertEqual(statuses(doctor)["stand:linux"], "ready")
            after = {name: snapshot(path) for name, path in projects.items()}
            self.assertEqual(before, after)
            self.assertEqual((projects["alpha"] / ".harness" / "state" / "marker.txt").read_text(encoding="utf-8"), "alpha")
            self.assertEqual((projects["beta"] / ".harness" / "state" / "marker.txt").read_text(encoding="utf-8"), "beta")


class DoctorTest(unittest.TestCase):
    def test_missing_profile_and_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            data = run("doctor", "--root", str(project), "--build")
            self.assertFalse(data["ok"])
            for blocker in ("profile", "build-command", "repository"):
                self.assertIn(blocker, data["blockers"])
            found = statuses(data)
            self.assertEqual(found["stack"], "unknown")
            self.assertEqual(found["repository"], "missing")
            self.assertNotIn("tool:python3", found)
            self.assertEqual(data["limits"], {"maxActiveStands": 1, "source": "default"})
            for item in data["checks"]:
                if item["status"] != "ready":
                    self.assertTrue(item.get("action"), item)

    def test_ready_profile_and_stand_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            (project / "requirements.txt").write_text("# зависимости закреплены\n", encoding="utf-8")
            init_git(project)
            (project / ".gitea" / "workflows").mkdir(parents=True)
            write_profile(project)
            data = run("doctor", "--root", str(project), "--build", "--ci", "--stand", "linux")
            self.assertTrue(data["ok"], data)
            self.assertEqual(data["status"], "ready")
            self.assertEqual(data["limits"], {"maxActiveStands": 1, "source": "profile"})
            self.assertEqual(data["summary"]["platforms"], ["linux"])
            for stand in ("windows", "android", "symbian"):
                outside = run("doctor", "--root", str(project), "--stand", stand)
                self.assertFalse(outside["ok"])
                self.assertIn(f"stand:{stand}", outside["blockers"])
                self.assertEqual(statuses(outside)[f"stand:{stand}"], "incompatible")

    def test_hosting_and_product_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            init_git(project)
            write_profile(project)
            data = run("doctor", "--root", str(project))
            self.assertNotIn("hosting-organization", statuses(data))
            profile = json.loads(json.dumps(VALID))
            profile["hosting"] = {"provider": "gitea", "organization": "zephyr", "private": True}
            write_profile(project, profile=profile)
            data = run("doctor", "--root", str(project))
            self.assertEqual(statuses(data)["hosting-organization"], "ready")
            self.assertEqual(statuses(data)["product-repository"], "missing")
            self.assertIn("product-repository", data["blockers"])
            repository = project / "product-zephyr"
            repository.mkdir()
            (repository / "product.yaml").write_text("schema_version: 1\n", encoding="utf-8")
            data = run("doctor", "--root", str(project))
            self.assertEqual(statuses(data)["product-repository"], "ready")
            self.assertNotIn("product-repository", data["blockers"])

    def test_detect_finds_product_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            repository = project / "product-zephyr"
            repository.mkdir()
            (repository / "product.yaml").write_text("schema_version: 1\n", encoding="utf-8")
            data = run("detect", "--root", str(project))
            self.assertTrue(data["detected"]["productRepository"].endswith("product-zephyr"))
            self.assertEqual(data["proposed"]["product"]["docsRepository"], "product-zephyr")

    def test_stand_environment_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            init_git(project)
            write_profile(project, envs={})
            data = run("doctor", "--root", str(project), "--stand", "linux")
            self.assertEqual(statuses(data)["stand:linux"], "missing")
            self.assertEqual(statuses(data)["environment:stand-linux"], "missing")
            write_profile(project, envs={"stand-linux": {key: value for key, value in ENV_STAND.items() if key != "host"}})
            data = run("doctor", "--root", str(project), "--stand", "linux")
            self.assertEqual(statuses(data)["stand:linux"], "incompatible")
            profile = json.loads(json.dumps(VALID))
            profile["platforms"].append({"platform": "android", "architectures": ["x86_64"]})
            write_profile(project, profile=profile)
            data = run("doctor", "--root", str(project), "--stand", "android")
            self.assertEqual(statuses(data)["stand:android"], "ready")

    def test_version_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            init_git(project)
            profile = json.loads(json.dumps(VALID))
            profile["development"]["versions"] = {"python3": "2.7"}
            write_profile(project, profile=profile, envs={})
            data = run("doctor", "--root", str(project))
            tool = next(item for item in data["checks"] if item["name"] == "tool:python3")
            self.assertEqual(tool["status"], "incompatible")
            self.assertIn("профиль", tool["detail"])
            write_profile(project, envs={})
            tool = next(item for item in run("doctor", "--root", str(project))["checks"] if item["name"] == "tool:python3")
            self.assertEqual(tool["status"], "ready")
            self.assertIn("pyproject.toml", tool["detail"])
            profile["development"]["versions"] = {"python3": "stable"}
            write_profile(project, profile=profile, envs={})
            tool = next(item for item in run("doctor", "--root", str(project))["checks"] if item["name"] == "tool:python3")
            self.assertEqual(tool["status"], "unknown")
            write_profile(project, envs={})
            pyproject = project / "pyproject.toml"
            pyproject.write_text(pyproject.read_text(encoding="utf-8").replace(">=3.11", ">=3.99"), encoding="utf-8")
            tool = next(item for item in run("doctor", "--root", str(project))["checks"] if item["name"] == "tool:python3")
            self.assertEqual(tool["status"], "incompatible")
            self.assertIn("pyproject.toml", tool["detail"])

    def test_no_command_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            init_git(project)
            (project / ".gitea" / "workflows").mkdir(parents=True)
            marker = Path(tmp) / "executed"
            profile = json.loads(json.dumps(VALID))
            profile["development"]["commands"]["build"] = f"touch {marker}"
            profile["development"]["commands"]["test"] = f"touch {marker}"
            env = {**ENV_STAND, "checks": [{"name": "marker", "command": f"touch {marker}"}]}
            write_profile(project, profile=profile, envs={"stand-linux": env})
            data = run("doctor", "--root", str(project), "--build", "--ci", "--stand", "linux")
            self.assertFalse(marker.exists())
            self.assertEqual(statuses(data)["build-command"], "ready")

    def test_ci_and_repository_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("python-service", tmp)
            profile = json.loads(json.dumps(VALID))
            del profile["ci"]
            write_profile(project, profile=profile, envs={})
            self.assertEqual(statuses(run("doctor", "--root", str(project)))["repository"], "missing")
            init_git(project, remote="upstream")
            self.assertEqual(statuses(run("doctor", "--root", str(project)))["repository"], "incompatible")
            init_git(project)
            self.assertEqual(statuses(run("doctor", "--root", str(project)))["repository"], "ready")
            self.assertEqual(statuses(run("doctor", "--root", str(project), "--ci"))["ci"], "unknown")
            profile["ci"] = {"provider": "none"}
            write_profile(project, profile=profile, envs={})
            self.assertEqual(statuses(run("doctor", "--root", str(project), "--ci"))["ci"], "incompatible")
            profile["ci"] = {"provider": "gitea-actions", "maxActiveStands": 2}
            write_profile(project, profile=profile, envs={})
            data = run("doctor", "--root", str(project), "--ci")
            self.assertEqual(statuses(data)["ci"], "missing")
            self.assertEqual(data["limits"], {"maxActiveStands": 2, "source": "profile"})
            (project / ".gitea" / "workflows").mkdir(parents=True)
            self.assertEqual(statuses(run("doctor", "--root", str(project), "--ci"))["ci"], "ready")

    def test_typescript_stack(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("js-app", tmp)
            (project / "tsconfig.json").write_text("{}\n", encoding="utf-8")
            init_git(project)
            profile = json.loads(json.dumps(VALID))
            profile["development"] = {"stack": "typescript", "buildSystem": "npm",
                                      "commands": {"build": "npm run build", "test": "npm run test"}}
            write_profile(project, profile=profile, envs={})
            found = statuses(run("doctor", "--root", str(project), "--build"))
            self.assertEqual(found["stack"], "ready")
            self.assertEqual(found["lock"], "ready")
            self.assertEqual(found["tool:node"], "ready")
            self.assertEqual(found["tool:npm"], "ready")
            self.assertEqual(found["build-command"], "ready")

    def test_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("monorepo", tmp)
            init_git(project)
            profile = json.loads(json.dumps(VALID))
            profile["development"] = {"stack": "other", "buildSystem": "other", "commands": {}}
            profile["components"] = [
                {"id": "api", "path": "packages/api", "stack": "python"},
                {"id": "web", "path": "packages/web", "stack": "javascript"},
                {"id": "jobs", "path": "packages/jobs", "stack": "go"},
            ]
            write_profile(project, profile=profile, envs={})
            found = statuses(run("doctor", "--root", str(project)))
            self.assertEqual(found["component:api"], "ready")
            self.assertEqual(found["component:web"], "ready")
            self.assertEqual(found["component:jobs"], "missing")
            self.assertEqual(found["stack"], "unknown")

    def test_installed_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            installed = base / "skills" / "office" / "office-project" / "scripts" / "project.py"
            installed.parent.mkdir(parents=True)
            shutil.copytree(SCRIPT.parent.parent, installed.parent.parent, dirs_exist_ok=True)
            project = copy_fixture("python-service", tmp)
            data = run("detect", "--root", str(project), script=installed)
            self.assertEqual(data["detected"]["stack"]["stack"], "python")


if __name__ == "__main__":
    unittest.main()
