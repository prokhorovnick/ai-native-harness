"""Проверка scripts/save-env-secret.mjs: атомарная запись и сохранение остальных ключей."""
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "office" / "office-secrets" / "scripts" / "save-env-secret.mjs"


class SaveEnvSecretTest(unittest.TestCase):
    def test_saves_key_and_preserves_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "environment.json"
            path.write_text(json.dumps({"version": 1, "user": {"secrets": {"GIT_TOKEN": "keep"}}}))
            path.chmod(0o600)
            env = dict(os.environ, REGISTRAR_TOKEN="new-token-value")
            result = subprocess.run(
                ["node", str(SCRIPT), "--key", "REGISTRAR_TOKEN", "--file", str(path)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("new-token-value", result.stdout + result.stderr)
            data = json.loads(path.read_text())
            self.assertEqual(data["user"]["secrets"], {"GIT_TOKEN": "keep", "REGISTRAR_TOKEN": "new-token-value"})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_missing_value_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "environment.json"
            env = {k: v for k, v in os.environ.items() if k != "REGISTRAR_TOKEN"}
            result = subprocess.run(
                ["node", str(SCRIPT), "--key", "REGISTRAR_TOKEN", "--file", str(path)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
