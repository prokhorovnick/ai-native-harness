"""Поставка общей CLI: стандартная библиотека, объявленные Node-инструменты, shell-скрипты."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "methodologist" / "methodologist-harness-guard" / "scripts" / "check_cli_supply.py"
MANIFEST = {
    "cli": {
        "node_tools": [{"path": "skills/demo/scripts/tool.mjs", "why": "платформенный инструмент"}],
        "external_modules": [{"path": "skills/demo/scripts/builder.py", "modules": ["os_cloud"], "why": "модуль сборщика"}],
    }
}


def run(root: Path) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root), "--json"], capture_output=True, text=True, timeout=120)
    return json.loads(proc.stdout)


def make(tmp: str, files: dict[str, str], manifest: dict | None = None) -> Path:
    root = Path(tmp)
    (root / "skills" / "demo" / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "tree.json").write_text(json.dumps(manifest or MANIFEST), encoding="utf-8")
    for name, content in files.items():
        path = root / "skills" / "demo" / "scripts" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def rules(data: dict) -> set[tuple[str, str, str]]:
    return {(Path(item["file"]).name, item["rule"], item["value"]) for item in data["errors"]}


class SupplyTest(unittest.TestCase):
    def test_supply_is_clean(self):
        data = run(ROOT)
        self.assertTrue(data["ok"], data["errors"][:10])
        self.assertGreater(data["info"]["python"], 40)
        self.assertGreater(data["info"]["node"], 10)
        self.assertGreater(data["info"]["shell"], 3)

    def test_good_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make(tmp, {"tool.mjs": "console.log(1)\n", "helper.py": "VALUE = 1\n",
                              "main.py": "import json\nfrom helper import VALUE\nprint(json, VALUE)\n",
                              "builder.py": "import os_cloud\nprint(os_cloud)\n", "run.sh": "#!/bin/bash\necho ok\n"})
            data = run(root)
            self.assertTrue(data["ok"], data["errors"])
            self.assertEqual(data["info"]["python"], 3)
            self.assertEqual(data["info"]["node"], 1)

    def test_bad_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make(tmp, {"tool.mjs": "", "main.py": "import requests\nimport yaml\n",
                              "paths.py": "import os\nfrom pathlib import Path\np = os.path.join('a', '/b')\nq = Path('a') / '/c'\n",
                              "run.sh": "echo no shebang\n", "extra.mjs": "console.log(2)\n", "broken.py": "def (:\n"})
            found = rules(run(root))
            self.assertIn(("main.py", "import", "requests"), found)
            self.assertIn(("main.py", "import", "yaml"), found)
            self.assertIn(("paths.py", "abs-join", "os.path.join(…, '/b')"), found)
            self.assertIn(("paths.py", "abs-join", "Path(…) / '/c'"), found)
            self.assertIn(("run.sh", "shebang", "shell-скрипт без shebang"), found)
            self.assertIn(("extra.mjs", "node-unlisted", "Node-инструмент не объявлен в cli.node_tools"), found)
            self.assertIn("syntax", {rule for _, rule, _ in found})

    def test_manifest_and_shell_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = {"cli": {"node_tools": [{"path": "skills/demo/scripts/missing.mjs", "why": "файла нет"},
                                              {"path": "skills/demo/scripts/tool.mjs"},
                                              {"path": "skills/demo/scripts/tool.mjs", "why": "ok"}]}}
            root = make(tmp, {"tool.mjs": "", "run.sh": "#!/bin/bash\r\necho\r\n"}, manifest=manifest)
            found = rules(run(root))
            self.assertIn(("tree.json", "node-declared", "запись node_tools без path или why"), found)
            self.assertIn(("tree.json", "node-missing", "skills/demo/scripts/missing.mjs"), found)
            self.assertIn(("run.sh", "crlf", "shell-скрипт с CRLF"), found)
            self.assertFalse(any(rule == "node-unlisted" for _, rule, _ in found))

    def test_tracked_node_modules_and_compiled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make(tmp, {"main.py": "print(1)\n"})
            subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
            for name in ("node_modules/pkg/index.js", "__pycache__/main.cpython-313.pyc"):
                path = root / "skills" / "demo" / "scripts" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "-C", tmp, "add", "-A", "skills"], check=True)
            found = rules(run(root))
            self.assertIn(("index.js", "node-modules", "каталог node_modules в поставке"), found)
            self.assertIn(("main.cpython-313.pyc", "compiled", "скомпилированный файл в поставке"), found)


if __name__ == "__main__":
    unittest.main()
