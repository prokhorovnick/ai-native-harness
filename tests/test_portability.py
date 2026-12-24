"""Проверка переносимости: испорченные фикстуры и сама поставка харнесса."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "methodologist" / "methodologist-harness-guard" / "scripts" / "check_portability.py"
MARKERS = ROOT / "tests" / "portability-markers.txt"


def load():
    spec = importlib.util.spec_from_file_location("check_portability", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_portability = load()


def run(root: Path, markers: Path | None = MARKERS) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root), "--json"] + (["--markers", str(markers)] if markers else []),
                          capture_output=True, text=True, timeout=120)
    return json.loads(proc.stdout)


def make_tree(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class CorruptedFixturesTest(unittest.TestCase):
    def rules(self, root: Path) -> set[str]:
        return {error["rule"] for error in run(root)["errors"]}

    def test_public_ip_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {"skills/a/SKILL.md": "Стенд: 203.0.113.7 и 198.51.100.4\nВерсия: 17.0.21.1\n"})
            self.assertEqual(self.rules(root), {"public_ip"})

    def test_domain_in_url_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {"skills/a/SKILL.md": "API: https://api.example.com/v1 и https://api.vendor-host.net/v2\n"
                                                "Домен: shop.vendor-host.net и docs.vendor-host.net\n"})
            self.assertEqual(self.rules(root), {"domain"})

    def test_reserved_and_allowed_values_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {"skills/a/SKILL.md": "Локально: http://127.0.0.1:4096, http://10.0.0.5, https://api.timeweb.cloud\n"
                                                "Резолвер: dig @8.8.8.8 example.com; файлы: scripts/cc.py, README.md, knowledge.md\n"
                                                "Внутреннее имя: primary.llm.internal; офис: /home/openchamber/.config/opencode/x.json\n"})
            self.assertEqual(self.rules(root), set())

    def test_uuid_email_secret_and_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {"skills/a/SKILL.md": "UUID 123e4567-e89b-12d3-a456-426614174000, почта dev@vendor-host.net\n"
                                                "Путь /root/builder/x.iso, токен ghp_abcdefghijklmnopqrstuvwxyz012345\n"})
            self.assertEqual(self.rules(root), {"uuid", "email", "abs_path", "secret"})

    def test_project_markers_and_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            markers = root / "markers.txt"
            markers.write_text("# комментарий\noldproject\n!README.md\n", encoding="utf-8")
            make_tree(root, {"skills/a/SKILL.md": "Стенд oldproject-vm-linux\n", "README.md": "Репозиторий oldproject\n"})
            data = run(root, markers)
            self.assertEqual(len(data["errors"]), 1)
            self.assertEqual(data["errors"][0]["rule"], "project_marker")
            self.assertEqual(data["errors"][0]["file"], "skills/a/SKILL.md")

    def test_code_files_check_quoted_hosts_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {"skills/a/scripts/x.py": "import os.path\nURL = 'https://api.vendor-host.net/v1'\nHOST = \"db.vendor-host.net\"\n"
                                                      "p = os.path.join(ROOT, 'x')\nprocess.stderr.write('ok')\n"})
            self.assertEqual(self.rules(root), {"domain"})

    def test_standard_uuids_and_placeholders_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_tree(root, {"skills/a/config.plist": "7C436110-AB2A-4BBB-A880-FE41995C9F82 00000000-0000-0000-0000-000000000000\n"
                                                      "https://os-api.<домен>/identity/v3 https://…\n"})
            self.assertEqual(self.rules(root), set())


class SupplyTest(unittest.TestCase):
    def test_supply_is_portable(self):
        data = run(ROOT)
        self.assertTrue(data["ok"], data["errors"][:20])
        self.assertGreater(data["files"], 150)
        self.assertGreaterEqual(data["markers"], 5)

    def test_fixtures_are_portable(self):
        data = run(ROOT, None)
        self.assertTrue(data["ok"], data["errors"][:20])


if __name__ == "__main__":
    unittest.main()
