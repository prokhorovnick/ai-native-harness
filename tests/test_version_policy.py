"""Политика версий и статусов в инструкциях: испорченные фикстуры и допустимые исключения."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "methodologist" / "methodologist-harness-guard" / "scripts" / "check_version_policy.py"


def run(root: Path) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root), "--json"], capture_output=True, text=True, timeout=120)
    return json.loads(proc.stdout)


def make_tree(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class FixturesTest(unittest.TestCase):
    def rules(self, files: dict[str, str]) -> dict[str, int]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, files)
            counts: dict[str, int] = {}
            for error in run(root)["errors"]:
                counts[error["rule"]] = counts.get(error["rule"], 0) + 1
            return counts

    def test_versions_and_statuses_are_reported(self):
        counts = self.rules({
            "agents/pm.md": "Версия Node.js v26.15.1 и Gitea 28.5.0; образец 1.100.1.\nПроверено ✅ 2026-12-24.\n",
            "skills/a/SKILL.md": "Xcode 16.4 (16F6), SDK 18.5; redroid 13.0.0.\n",
            "skills/a/references/guide.md": "Проверено 20.12.2026 📄.\n",
        })
        self.assertEqual(counts.get("version3"), 3)
        self.assertEqual(counts.get("tool_version"), 5)
        self.assertEqual(counts.get("status_marker"), 2)
        self.assertEqual(counts.get("run_date"), 2)

    def test_allowed_text(self):
        counts = self.rules({
            "agents/pm.md": "Версия — из тега `vX.Y.Z`, например `v1.2.3`; SemVer, патч-тег `v1.2.4`.\n",
            "skills/a/SKILL.md": "Сборка `x86_64-linux-android`; HTTP/1.1; TLS 1.2; адрес 127.0.0.1 и 203.0.113.10; MTU 1400.\n"
                                 "Обозначения статуса: ✅ — проверено; 📄 — не проверялось.\n",
            "skills/a/scripts/tool.py": "VERSION = '1.2.3'  # Node.js v26.15.1\n",
            "skills/a/templates/ci.yml": "env:\n  VERSION: 1.100.1\n",
            "skills/a/references/schemas.md": "Пример: 2026-01-15T10:30:00Z\n",
        })
        self.assertEqual(counts, {})

    def test_semver_examples_with_v_are_allowed(self):
        counts = self.rules({"skills/a/SKILL.md": "Теги `v0.1.0`, `v1.10.0`, `v1.3.0-rc.1` не используются.\n"})
        self.assertEqual(counts, {})


class SupplyTest(unittest.TestCase):
    def test_supply_has_no_versions_or_statuses(self):
        data = run(ROOT)
        self.assertTrue(data["ok"], data["errors"][:15])
        self.assertGreater(data["files"], 80)


if __name__ == "__main__":
    unittest.main()
