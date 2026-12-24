"""Проверка ссылок и сверка ранбуков со скриптами: репозиторий, установленная копия, испорченные фикстуры."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "methodologist" / "methodologist-harness-guard" / "scripts"


def run(script: str, *args: str) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *args, "--json"], capture_output=True, text=True, timeout=180)
    return json.loads(proc.stdout)


def make_tree(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class RepositoryTest(unittest.TestCase):
    def test_references_and_contracts(self):
        references = run("check_references.py", "--root", str(ROOT))
        self.assertTrue(references["ok"], references["errors"][:10])
        self.assertGreaterEqual(references["skills"], 29)
        contracts = run("check_script_contracts.py", "--root", str(ROOT))
        self.assertTrue(contracts["ok"], contracts["errors"][:10])
        self.assertGreaterEqual(contracts["runbooks"], 10)

    def test_installed_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            target = project / ".opencode"
            shutil.copytree(ROOT / "agents", target / "agents")
            shutil.copytree(ROOT / "skills", target / "skills", ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.pyc"))
            for script in ("check_references.py", "check_script_contracts.py"):
                data = run(script, "--installed", str(project))
                self.assertTrue(data["ok"], f"{script}: {data['errors'][:10]}")


class CorruptedFixturesTest(unittest.TestCase):
    def kinds(self, script: str, root: Path) -> set[str]:
        return {error["kind"] for error in run(script, "--root", str(root))["errors"]}

    def test_broken_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {
                "skills/a/SKILL.md": "---\nname: a\n---\n# A\nСм. `references/missing.md`, `b/references/guide.md`, `c/references/x.md`, `deploy.md`.\n",
                "skills/a/references/guide.md": "См. `references/other.md` и `scripts/tool.py`.\n",
                "skills/b/SKILL.md": "---\nname: b\n---\n# B\n",
                "skills/b/references/guide.md": "См. `missing.md`.\n",
            })
            self.assertEqual(self.kinds("check_references.py", root), {"local", "unknown-skill", "bare"})

    def test_script_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {
                "skills/a/SKILL.md": "---\nname: a\n---\n# A\n",
                "skills/a/scripts/tool.py": "import argparse\nap = argparse.ArgumentParser()\nap.add_argument('--name', required=True)\nfor flag in ('--cpu', '--ram-mb'):\n    ap.add_argument(flag, type=int)\n",
                "skills/a/references/runbooks/deploy.md": "# Ранбук\n\n### Шаг 1. Запуск\n\n- Команда: `python3 scripts/tool.py --name x --cpu 2 --disk-mb 10`\n",
            })
            self.assertEqual(self.kinds("check_script_contracts.py", root), {"unknown-flag"})
            make_tree(root, {"skills/a/references/runbooks/deploy.md": "# Ранбук\n\n### Шаг 1. Запуск\n\n- Команда: `python3 scripts/absent.py --name x`\n"})
            self.assertEqual(self.kinds("check_script_contracts.py", root), {"missing-script"})
            make_tree(root, {"skills/a/references/runbooks/deploy.md": "# Ранбук\n\n### Шаг 1. Запуск\n\n- Команда: `python3 scripts/tool.py --name x --cpu 2 --ram-mb 4`\n"})
            self.assertEqual(self.kinds("check_script_contracts.py", root), set())


if __name__ == "__main__":
    unittest.main()
