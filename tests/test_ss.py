"""Проверка scripts/ss.py на поддельном транспорте: валидация, цена, дубль, тело запроса, секреты."""
import importlib.util
import io
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SS_PATH = next(path for path in (ROOT / "skills" / "infra" / "infra-serverspace" / "scripts" / "ss.py",
                                ROOT / "infra" / "infra-serverspace" / "scripts" / "ss.py") if path.exists())
spec = importlib.util.spec_from_file_location("ss", SS_PATH)
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

LOCATION = {"id": "ds1", "allow_creating_servers": True, "cpu_quantity_options": [1, 2], "ram_size_options": [1024, 2048],
            "system_volume_min": 25600, "bandwidth_min": 30, "bandwidth_max": 200}
IMAGE = {"id": "Debian-12.14.0-X64", "location_id": "ds1", "allow_ssh_keys": True}


class Fake:
    def __init__(self, servers=None, price=450.0, task_states=("InProgress", "Completed")):
        self.calls = []
        self.servers = list(servers or [])
        self.price_value = price
        self.task_states = list(task_states)
        self.task_calls = 0
        self.keys = []

    def __call__(self, method, url, token=None, body=None, timeout=60.0):
        self.calls.append((method, url, body))
        path = url.split("/api/v1", 1)[1]
        if path == "/project":
            return {"balance": 1000, "currency": "RUB", "state": "Active"}, {}
        if path == "/locations":
            return {"locations": [LOCATION]}, {}
        if path == "/images":
            return {"images": [IMAGE]}, {}
        if path == "/ssh-keys" and method == "GET":
            return {"ssh_keys": self.keys}, {}
        if path == "/ssh-keys" and method == "POST":
            item = {"id": 5, "name": body["name"], "public_key": body["public_key"]}
            self.keys.append(item)
            return item, {}
        if path == "/servers" and method == "GET":
            return {"servers": self.servers}, {}
        if path == "/servers" and method == "POST":
            self.servers.append({"id": "srv-1", "name": body["name"], "state": "New", "location_id": body["location_id"], "nics": []})
            return {"task_id": 77}, {}
        if path == "/servers/price":
            return {"price": self.price_value}, {}
        if path.startswith("/tasks/"):
            state = self.task_states[min(self.task_calls, len(self.task_states) - 1)]
            self.task_calls += 1
            return {"task": {"id": 77, "is_completed": state}}, {}
        if path.startswith("/servers/") and method == "GET":
            server = dict(self.servers[0])
            server.update({"state": "Active", "nics": [{"ip_address": "203.0.113.10"}], "password": "root-secret"})
            return {"server": server}, {}
        if method == "DELETE":
            self.servers.clear()
            return {"task_id": 78}, {}
        if "/power/" in path:
            return {"task_id": 79}, {}
        raise AssertionError(f"неожиданный вызов {method} {path}")


def run(argv, fake, token="k-secret"):
    original_http, original_env = ss.http, ss.os.environ.get("SERVERSPACE_TOKEN")
    ss.http = fake
    ss.os.environ["SERVERSPACE_TOKEN"] = token
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = ss.main(argv)
            except SystemExit as exit_error:
                code = exit_error.code
    finally:
        ss.http = original_http
        if original_env is None:
            ss.os.environ.pop("SERVERSPACE_TOKEN", None)
        else:
            ss.os.environ["SERVERSPACE_TOKEN"] = original_env
    return code, out.getvalue(), err.getvalue()


BASE = ["--version", "ru", "--json"]
CREATE = ["create", "--name", "demo-tools", "--location", "ds1", "--image", "Debian-12.14.0-X64",
          "--cpu", "1", "--ram-mb", "1024", "--disk-mb", "25600", "--bandwidth-mbps", "30", "--prefix", "demo-"]


class Create(unittest.TestCase):
    def test_happy_path(self):
        fake = Fake()
        code, out, err = run(BASE + CREATE + ["--ssh-key-id", "5", "--tag", "demo"], fake)
        self.assertEqual(code, ss.EXIT_OK)
        post = next(call for call in fake.calls if call[0] == "POST" and call[1].endswith("/servers"))
        body = post[2]
        self.assertEqual(body["backup"], None)
        self.assertEqual(body["ssh_key_ids"], [5])
        self.assertEqual(body["volumes"], [{"name": "boot", "size_mb": 25600}])
        self.assertEqual(body["networks"], [{"bandwidth_mbps": 30}])
        self.assertEqual(body["applications"], [])
        self.assertIn('"ipv4": "203.0.113.10"', out)
        self.assertNotIn("root-secret", out + err)
        self.assertNotIn("k-secret", out + err)

    def test_price_limit(self):
        fake = Fake(price=1500.0)
        code, out, err = run(BASE + CREATE, fake)
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertIn("выше предела", err)
        self.assertFalse(any(call[0] == "POST" and call[1].endswith("/servers") for call in fake.calls))
        code, out, err = run(BASE + CREATE + ["--allow-expensive"], Fake(price=1500.0))
        self.assertEqual(code, ss.EXIT_OK)

    def test_validation(self):
        cases = {
            "диск меньше минимума": ["--disk-mb", "10240"],
            "канал не кратен 10": ["--bandwidth-mbps", "35"],
            "канал вне границ": ["--bandwidth-mbps", "300"],
            "cpu не из опций": ["--cpu", "3"],
            "ram не из опций": ["--ram-mb", "4096"],
        }
        for name, override in cases.items():
            argv = list(CREATE)
            for index, token in enumerate(argv):
                if token == override[0]:
                    argv[index + 1] = override[1]
            code, out, err = run(BASE + argv, Fake())
            self.assertEqual(code, ss.EXIT_GUARD, name)
            self.assertFalse(any(call[0] == "POST" and call[1].endswith("/servers") for call in Fake().calls), name)

    def test_prefix_guard(self):
        code, out, err = run(BASE + ["create", "--name", "broker-vm", "--location", "ds1", "--image", "Debian-12.14.0-X64",
                                     "--cpu", "1", "--ram-mb", "1024", "--disk-mb", "25600", "--bandwidth-mbps", "30",
                                     "--prefix", "demo-"], Fake())
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertIn("не начинается с префикса", err)

    def test_no_duplicate(self):
        fake = Fake(servers=[{"id": "srv-0", "name": "demo-tools", "state": "Active", "location_id": "ds1", "nics": []}])
        code, out, err = run(BASE + CREATE, fake)
        self.assertEqual(code, ss.EXIT_EXISTS)
        self.assertFalse(any(call[0] == "POST" and call[1].endswith("/servers") for call in fake.calls))

    def test_failed_task_is_reported(self):
        fake = Fake(task_states=("Failed",))
        code, out, err = run(BASE + CREATE, fake)
        self.assertEqual(code, ss.EXIT_API)
        self.assertIn("Failed", out)

    def test_unknown_location_and_image(self):
        code, out, err = run(BASE + ["create", "--name", "demo-tools", "--location", "am2", "--image", "Debian-12.14.0-X64",
                                     "--cpu", "1", "--ram-mb", "1024", "--disk-mb", "25600", "--bandwidth-mbps", "30",
                                     "--prefix", "demo-"], Fake())
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertIn("локация", err)
        code, out, err = run(BASE + ["create", "--name", "demo-tools", "--location", "ds1", "--image", "нет",
                                     "--cpu", "1", "--ram-mb", "1024", "--disk-mb", "25600", "--bandwidth-mbps", "30",
                                     "--prefix", "demo-"], Fake())
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertIn("образ", err)

    def test_dry_run_sends_nothing(self):
        fake = Fake()
        code, out, err = run(BASE + ["--dry-run"] + CREATE, fake)
        self.assertEqual(code, ss.EXIT_OK)
        self.assertEqual(fake.calls, [])
        self.assertIn("DRY-RUN", out)


class Delete(unittest.TestCase):
    def test_confirm_and_prefix(self):
        fake = Fake(servers=[{"id": "srv-1", "name": "demo-tools", "state": "Active", "location_id": "ds1", "nics": []}])
        code, out, err = run(BASE + ["delete", "--id", "srv-1", "--prefix", "demo-"], fake)
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertIn("--confirm", err)
        code, out, err = run(BASE + ["delete", "--id", "srv-1", "--prefix", "demo-", "--confirm"], fake)
        self.assertEqual(code, ss.EXIT_OK)
        foreign = Fake(servers=[{"id": "srv-9", "name": "broker-vm", "state": "Active", "location_id": "ds1", "nics": []}])
        code, out, err = run(BASE + ["delete", "--id", "srv-9", "--prefix", "demo-", "--confirm"], foreign)
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertFalse(any(call[0] == "DELETE" for call in foreign.calls))


class SshKey(unittest.TestCase):
    def test_key_is_added_once(self):
        fake = Fake()
        key = Path("/tmp/opencode/w3/tests/_key.pub")
        key.parent.mkdir(parents=True, exist_ok=True)  # каталог мог быть очищен
        key.write_text("ssh-ed25519 AAAA test\n", encoding="utf-8")
        argv = BASE + ["ssh-key-add", "--name", "demo", "--public-key-file", str(key)]
        code, out, err = run(argv, fake)
        self.assertEqual(code, ss.EXIT_OK)
        self.assertIn('"exists": false', out)
        code, out, err = run(argv, fake)
        self.assertEqual(code, ss.EXIT_OK)
        self.assertIn('"exists": true', out)
        self.assertEqual(len([call for call in fake.calls if call[0] == "POST" and call[1].endswith("/ssh-keys")]), 1)
        key.unlink()


class Token(unittest.TestCase):
    def test_missing_token_is_refused(self):
        fake = Fake()
        original_http = ss.http
        ss.http = fake
        ss.os.environ.pop("SERVERSPACE_TOKEN", None)
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = ss.main(BASE + ["project"])
        finally:
            ss.http = original_http
        self.assertEqual(code, ss.EXIT_GUARD)
        self.assertIn("нет ключа API", err.getvalue())


if __name__ == "__main__":
    unittest.main()
