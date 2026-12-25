"""Генератор конвейера (developer-ci/scripts/ci_generate.py): профиль, workflow, скрипты."""
import ast
import copy
import json
import os
import py_compile
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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


class TemplateCommonTest(unittest.TestCase):
    """Общий модуль шаблонов: имена артефактов, область кэша, поиск секретов."""

    def test_templates_support_python_39(self):
        # На macOS-стенде системный python3 — 3.9: аннотации с «|» без future-импорта падают при определении функции.
        for name in gen.SCRIPTS:
            source = (TEMPLATES / name).read_text(encoding="utf-8")
            tree = ast.parse(source, feature_version=(3, 9))
            body = tree.body
            docstring = isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str)
            first = body[1] if docstring else body[0]
            self.assertIsInstance(first, ast.ImportFrom, f"{name}: нет from __future__ import annotations")
            self.assertEqual(first.module, "__future__", name)
            self.assertIn("annotations", [alias.name for alias in first.names], name)
            self.assertFalse(any(isinstance(node, ast.Match) for node in ast.walk(tree)), f"{name}: match не поддерживается Python 3.9")

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ci_common_template", TEMPLATES / "common.py")
        self.common = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.common)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        (base / ".harness").mkdir()
        (base / "ci").mkdir()
        (base / ".harness" / "project.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        (base / "ci" / "product.json").write_text(
            json.dumps({"artifacts": {"android": {"aarch64": "demo-android-arm64.apk"}}}), encoding="utf-8")
        self.common.PROFILE = base / ".harness" / "project.json"
        self.common.PRODUCT = base / "ci" / "product.json"

    def test_artifact_names_keep_compound_extensions(self):
        common = self.common
        self.assertEqual(common.artifact_name("linux", "x86_64", "v1.2.3"), "demo-linux-x86_64-v1.2.3-release.tar.gz")
        self.assertEqual(common.artifact_name("windows", "x86_64", "v1.2.3"), "demo-windows-x86_64-v1.2.3-release.zip")
        self.assertEqual(common.artifact_name("android", "aarch64", "v1.2.3"), "demo-android-arm64-v1.2.3-release.apk")
        self.assertEqual(common.artifact_name("ios", "x86_64", "v1.2.3"),
                         "demo-ios-simulator-x86_64-v1.2.3-release.app.zip")

    def test_check_artifact_uses_check_kind(self):
        with mock.patch.dict(os.environ, {"GITHUB_REF_NAME": "feature/x"}):
            self.assertEqual(self.common.artifact_name("linux", "x86_64"), "demo-linux-x86_64-v0.0.0-check.tar.gz")

    def test_invalid_tag_rejected(self):
        with self.assertRaises(self.common.Failure):
            self.common.artifact_name("linux", "x86_64", "v1.2")

    def test_cache_scope_separates_pull_requests(self):
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/42/head",
                                          "GITHUB_REPOSITORY": "owner/repo", "CI_CACHE_DIR": self.tmp.name}):
            self.assertTrue(str(self.common.cache_root()).endswith("owner-repo/pr-42"))
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "push", "GITHUB_REPOSITORY": "owner/repo",
                                          "CI_CACHE_DIR": self.tmp.name}):
            self.assertTrue(str(self.common.cache_root()).endswith("owner-repo/main"))

    def test_secret_scan_detects_private_key(self):
        path = Path(self.tmp.name) / "leak.txt"
        path.write_text("-----BEGIN RSA PRIVATE KEY-----\nabc\n", encoding="utf-8")
        with self.assertRaises(self.common.Failure):
            self.common.scan_secrets([path])

    def test_prune_removes_stale_scopes_only_from_main(self):
        base = Path(self.tmp.name) / "cache" / "owner-repo"
        stale = base / "pr-1"
        fresh = base / "pr-2"
        for item in (stale, fresh):
            item.mkdir(parents=True)
        old = time.time() - 20 * 86400
        os.utime(stale, (old, old))
        env = {"GITHUB_REPOSITORY": "owner/repo", "CI_CACHE_DIR": str(Path(self.tmp.name) / "cache")}
        with mock.patch.dict(os.environ, {**env, "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/3/head"}):
            self.common.prune_cache()
            self.assertTrue(stale.exists())
        with mock.patch.dict(os.environ, {**env, "GITHUB_EVENT_NAME": "push"}):
            self.common.prune_cache()
            self.assertFalse(stale.exists())
            self.assertTrue(fresh.exists())


if __name__ == "__main__":
    unittest.main()
