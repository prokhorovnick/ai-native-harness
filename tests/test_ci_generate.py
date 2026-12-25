"""Генератор конвейера (developer-ci/scripts/ci_generate.py): профиль, workflow, скрипты."""
import copy
import json
import py_compile
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "developer" / "developer-ci" / "scripts" / "ci_generate.py"
TEMPLATES = SCRIPT.parent / "ci_templates"
sys.path.insert(0, str(SCRIPT.parent))
import ci_generate as gen  # noqa: E402

PROFILE = {
    "product": {"id": "demo", "name": "Demo"},
    "profile": "distributed",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main",
                      "secret": "GIT_TOKEN"}],
    "development": {"stack": "rust", "buildSystem": "cargo",
                    "commands": {"build": "cargo build --release", "test": "cargo test",
                                 "lint": "cargo clippy --all-targets", "format": "cargo fmt --check"}},
    "platforms": [
        {"platform": "linux", "architectures": ["x86_64"], "artifact": "demo-linux-x86_64.tar.gz"},
        {"platform": "windows", "architectures": ["x86_64"], "artifact": "demo-windows-x86_64.zip"},
        {"platform": "macos", "architectures": ["x86_64"], "artifact": "demo-macos-x86_64.tar.gz"},
        {"platform": "android", "architectures": ["aarch64", "x86_64"], "artifact": "demo-android-arm64.apk"},
        {"platform": "ios", "architectures": ["x86_64"], "artifact": "demo-ios-simulator-x86_64.app.zip"},
    ],
    "environments": ["tools", "stand-linux", "stand-windows", "stand-macos"],
    "ci": {"provider": "gitea-actions", "maxActiveStands": 1},
}


def profile_with(**changes):
    data = copy.deepcopy(PROFILE)
    for key, value in changes.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    return data


class ProfileValidationTest(unittest.TestCase):
    def test_valid_profile_has_no_errors(self):
        self.assertEqual(gen.validate_profile(PROFILE, {}), [])

    def test_unknown_platform_rejected(self):
        data = profile_with(platforms=[{"platform": "freebsd", "architectures": ["x86_64"], "artifact": "a.tar.gz"}])
        self.assertTrue(any("недопустимая платформа" in item for item in gen.validate_profile(data, {})))

    def test_unknown_architecture_rejected(self):
        data = profile_with(platforms=[{"platform": "linux", "architectures": ["riscv64"], "artifact": "a.tar.gz"}])
        self.assertTrue(any("недопустимые архитектуры" in item for item in gen.validate_profile(data, {})))

    def test_empty_release_matrix_rejected(self):
        data = profile_with(platforms=[{"platform": "linux", "architectures": [], "artifact": "a.tar.gz"}])
        self.assertTrue(any("матрица релиза пуста" in item for item in gen.validate_profile(data, {})))

    def test_missing_artifact_rejected_unless_product_overrides(self):
        data = profile_with(platforms=[{"platform": "linux", "architectures": ["x86_64"]}])
        self.assertTrue(any("не задано имя артефакта" in item for item in gen.validate_profile(data, {})))
        self.assertEqual(gen.validate_profile(data, {"artifacts": {"linux": "demo-linux-x86_64.tar.gz"}}), [])

    def test_missing_platform_runner_rejected(self):
        data = profile_with(environments=["tools", "stand-linux", "stand-macos"])
        errors = gen.validate_profile(data, {})
        self.assertTrue(any("ci-windows" in item for item in errors))

    def test_guard_and_publish_runner_required(self):
        data = profile_with(environments=["tools", "stand-windows", "stand-macos"],
                            platforms=[{"platform": "windows", "architectures": ["x86_64"], "artifact": "a.zip"}])
        self.assertTrue(any("guard и publish" in item for item in gen.validate_profile(data, {})))

    def test_provider_must_be_gitea_actions(self):
        data = profile_with(ci={"provider": "github-actions", "maxActiveStands": 1})
        self.assertTrue(any("gitea-actions" in item for item in gen.validate_profile(data, {})))

    def test_build_and_test_commands_required(self):
        data = profile_with(development={"stack": "rust", "buildSystem": "cargo", "commands": {"lint": "cargo clippy"}})
        errors = gen.validate_profile(data, {})
        self.assertTrue(any("commands.build" in item for item in errors))
        self.assertTrue(any("commands.test" in item for item in errors))


class GenerateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        (self.repo / ".harness").mkdir()
        self.write_profile(PROFILE)

    def write_profile(self, data):
        (self.repo / ".harness" / "project.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args, "--repo", str(self.repo)],
                              capture_output=True, text=True, timeout=120)

    def test_generate_validate_and_idempotence(self):
        first = self.cli("generate")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(len(json.loads(first.stdout)["changed"]), 2 + len(gen.SCRIPTS))
        second = self.cli("generate")
        self.assertEqual(json.loads(second.stdout)["changed"], [])
        self.assertEqual(self.cli("generate", "--check").returncode, 0)
        validated = self.cli("validate")
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertTrue(json.loads(validated.stdout)["ok"])

    def test_manual_edit_is_detected(self):
        self.cli("generate")
        path = self.repo / ".gitea" / "workflows" / "ci.yml"
        path.write_text(path.read_text(encoding="utf-8") + "# правка вручную\n", encoding="utf-8")
        self.assertEqual(self.cli("validate").returncode, 2)
        self.assertEqual(self.cli("generate", "--check").returncode, 1)

    def test_jobs_match_matrix_and_hosts(self):
        self.cli("generate")
        check = gen.parse_jobs((self.repo / ".gitea" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
        release = gen.parse_jobs((self.repo / ".gitea" / "workflows" / "release.yml").read_text(encoding="utf-8"))
        expected = {"guard", "build-linux", "build-windows", "build-macos", "build-android", "build-ios"}
        self.assertEqual(set(check), expected)
        self.assertEqual(set(release), expected | {"publish"})
        self.assertEqual(check["build-android"]["runs-on"], "ci-linux")
        self.assertEqual(check["build-ios"]["runs-on"], "ci-macos")
        self.assertEqual(check["build-windows"]["runs-on"], "ci-windows")
        self.assertEqual(check["guard"]["runs-on"], "ci-linux")
        self.assertEqual(release["publish"]["runs-on"], "ci-linux")
        self.assertEqual(set(release["publish"]["needs"]), expected)

    def test_only_needed_jobs_are_generated(self):
        self.write_profile(profile_with(
            platforms=[{"platform": "linux", "architectures": ["x86_64"], "artifact": "demo-linux-x86_64.tar.gz"}],
            environments=["tools", "stand-linux"]))
        self.assertEqual(self.cli("generate").returncode, 0)
        check = gen.parse_jobs((self.repo / ".gitea" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
        self.assertEqual(set(check), {"guard", "build-linux"})

    def test_actions_are_pinned_by_sha(self):
        self.cli("generate")
        pins = gen.actions()
        allowed = {f"{pins['upload']['repo']}@{pins['upload']['sha']}", f"{pins['download']['repo']}@{pins['download']['sha']}"}
        for name in ("ci.yml", "release.yml"):
            text = (self.repo / ".gitea" / "workflows" / name).read_text(encoding="utf-8")
            uses = re.findall(r"^\s*uses:\s*(\S+)\s*$", text, flags=re.M)
            self.assertTrue(uses)
            self.assertTrue(set(uses) <= allowed, uses)
            for item in uses:
                self.assertRegex(item.rsplit("@", 1)[1], r"^[0-9a-f]{40}$")

    def test_templates_compile(self):
        with tempfile.TemporaryDirectory() as out:
            for name in gen.SCRIPTS:
                py_compile.compile(str(TEMPLATES / name), cfile=str(Path(out) / (name + "c")), doraise=True)


if __name__ == "__main__":
    unittest.main()
