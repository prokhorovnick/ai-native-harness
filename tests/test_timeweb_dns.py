"""Проверки scripts/dns.py (infra-domains) на поддельном API: plan, apply, verify, идемпотентность."""
import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "infra" / "infra-domains" / "scripts" / "dns.py"
spec = importlib.util.spec_from_file_location("dns", SCRIPT)
dns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dns)


class FakeApi:
    def __init__(self, subdomains=(), records=()):
        self.subdomains = list(subdomains)
        self.records = [dict(item) for item in records]
        self.calls = []

    def __call__(self, method, path, token, body=None, timeout=30.0):
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/api/v1/domains/"):
            return 200, {"domain": {"subdomains": [{"name": name} for name in self.subdomains]}}
        if method == "GET" and path.endswith("/dns-records"):
            return 200, {"dns_records": self.records}
        if method == "POST" and "/subdomains/" in path:
            self.subdomains.append(path.rsplit("/", 1)[-1])
            return 201, {}
        if method == "POST" and path.endswith("/dns-records"):
            self.records.append({"id": f"r{len(self.records) + 1}", "type": body["type"], "value": body["value"]})
            return 201, {}
        if method == "PATCH":
            record = next(item for item in self.records if str(item["id"]) == path.rsplit("/", 1)[-1])
            record["value"] = body["value"]
            return 200, {}
        raise AssertionError(f"неожиданный вызов {method} {path}")


def run(fake, *args, token=True):
    import os
    original = dns.call
    dns.call = fake
    if token:
        os.environ["REGISTRAR_TOKEN"] = "test-token"
    else:
        os.environ.pop("REGISTRAR_TOKEN", None)
        os.environ.pop("TIMEWEB_TOKEN", None)
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = dns.main(list(args))
            except SystemExit as error:
                code = error.code
    finally:
        dns.call = original
    return code, json.loads(out.getvalue()) if out.getvalue().strip() else None, err.getvalue()


ARGS = ("--domain", "example.ru", "--subdomain", "app", "--type", "A", "--value", "203.0.113.10")


class DnsTest(unittest.TestCase):
    def test_plan_changes_nothing(self):
        fake = FakeApi()
        code, data, _ = run(fake, "plan", *ARGS)
        self.assertEqual(code, 0)
        self.assertEqual([call[0] for call in fake.calls], ["GET", "GET"])
        self.assertEqual([(item["action"], item["state"]) for item in data["actions"]], [("subdomain", "create"), ("record", "create")])

    def test_apply_is_idempotent_and_updates_existing(self):
        fake = FakeApi(subdomains=["app"], records=[{"id": "r1", "type": "A", "value": "203.0.113.9"}, {"id": "r2", "type": "TXT", "value": "v=spf1"}])
        code, data, _ = run(fake, "plan", *ARGS)
        self.assertEqual([(item["action"], item["state"]) for item in data["actions"]], [("subdomain", "exists"), ("record", "update")])
        code, data, _ = run(fake, "apply", *ARGS)
        self.assertEqual((code, data["noop"]), (0, False))
        self.assertEqual(fake.records[0]["value"], "203.0.113.10")
        self.assertEqual(len(fake.records), 2)
        before = len(fake.calls)
        code, data, _ = run(fake, "apply", *ARGS)
        self.assertEqual((code, data["noop"]), (0, True))
        self.assertEqual(len(fake.calls) - before, 2)  # только чтение

    def test_verify_api_and_resolver(self):
        fake = FakeApi(subdomains=["app"], records=[{"id": "r1", "type": "A", "value": "203.0.113.10"}])
        code, data, _ = run(fake, "verify", *ARGS)
        self.assertEqual((code, data["ok"], data["api"]), (0, True, True))
        original = dns.resolver_values
        dns.resolver_values = lambda fqdn, record_type, resolver: (["203.0.113.10"], None)
        try:
            code, data, _ = run(fake, "verify", *ARGS, "--resolver", "8.8.8.8")
            self.assertEqual((code, data["ok"], data["resolver"]["ok"]), (0, True, True))
        finally:
            dns.resolver_values = original
        code, data, _ = run(fake, "verify", "--domain", "example.ru", "--subdomain", "app", "--value", "203.0.113.99")
        self.assertEqual((code, data["ok"]), (1, False))

    def test_missing_token_and_arguments(self):
        code, _, err = run(FakeApi(), "inspect", "--domain", "example.ru", token=False)
        self.assertEqual(code, 2)
        self.assertIn("REGISTRAR_TOKEN", err)
        code, _, _ = run(FakeApi(), "plan", "--domain", "example.ru")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
