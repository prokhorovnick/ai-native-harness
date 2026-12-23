"""Проверки scripts/cloud/timeweb_dns.py без сети и без токена."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tests" / "cloud" / "timeweb_dns.py"


class TimewebDnsTest(unittest.TestCase):
    def test_dry_run_without_token(self):
        env = {k: v for k, v in os.environ.items() if k != "TIMEWEB_TOKEN"}
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--dry-run", "--domain", "prokhorovnick.ru",
             "--subdomain", "aidi", "--ip", "31.57.19.251"],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["fqdn"], "aidi.prokhorovnick.ru")
        self.assertEqual(data["ip"], "31.57.19.251")
        self.assertTrue(data["token_path"].endswith(".config/ai-native-secrets/timeweb.token"))

    def test_missing_token_is_an_error(self):
        env = {k: v for k, v in os.environ.items() if k != "TIMEWEB_TOKEN"}
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--domain", "prokhorovnick.ru",
             "--subdomain", "aidi", "--ip", "31.57.19.251"],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("TIMEWEB_TOKEN", result.stderr)


if __name__ == "__main__":
    unittest.main()
