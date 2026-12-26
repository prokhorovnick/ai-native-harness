"""Свежесть сгенерированных документов: дерево скиллов и раздел состава в README."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tests" / "build_docs.py"


class BuildDocsTest(unittest.TestCase):
    def test_generated_docs_match_manifest(self):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--check"], capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
