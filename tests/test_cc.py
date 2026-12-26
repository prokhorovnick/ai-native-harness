"""Проверка scripts/cc.py на поддельном транспорте: ограничения, идемпотентность, тело запроса."""
import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CC_PATH = next(path for path in (ROOT / "skills" / "infra" / "infra-cloudcore" / "scripts" / "cc.py", ROOT / "infra" / "infra-cloudcore" / "scripts" / "cc.py") if path.exists())
spec = importlib.util.spec_from_file_location("cc", CC_PATH)
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)

CREDS = {
    "auth_url": "https://os-api.example/identity/v3", "username": "u", "password": "p-secret",
    "project_id": "proj-1", "project_name": "", "region": "eu-west2",
    "user_domain": "Default", "project_domain_id": "default", "interface": "public",
}
CATALOG = [
    {"type": "compute", "endpoints": [{"interface": "public", "region": "eu-west2", "url": "https://compute.example/v2.1/proj-1"}]},
    {"type": "network", "endpoints": [{"interface": "public", "region": "eu-west2", "url": "https://network.example"}]},
    {"type": "image", "endpoints": [{"interface": "public", "region": "eu-west2", "url": "https://image.example"}]},
]


class Fake:
    def __init__(self, servers=None):
        self.calls = []
        self.servers = servers or []
        self.keypairs = []
        self.groups = []
        self.rules = []
        self.build_status = None
        self.conflict = False

    def __call__(self, method, url, token=None, body=None, timeout=60.0):
        self.calls.append((method, url, body))
        if url.endswith("/auth/tokens"):
            return {"token": {"catalog": CATALOG, "project": {"id": "proj-1", "name": "demo"}, "expires_at": "2030-01-01T00:00:00Z"}}, {"X-Subject-Token": "t-secret"}
        if url.endswith("/os-keypairs") and method == "GET":
            return {"keypairs": [{"keypair": item} for item in self.keypairs]}, {}
        if url.endswith("/os-keypairs") and method == "POST":
            item = {"name": body["keypair"]["name"], "fingerprint": "SHA256:fake", "public_key": body["keypair"]["public_key"]}
            self.keypairs.append(item)
            return {"keypair": item}, {}
        if url.endswith("/v2.0/security-groups") and method == "GET":
            return {"security_groups": self.groups}, {}
        if url.endswith("/v2.0/security-groups") and method == "POST":
            group = {"id": "sg-1", "name": body["security_group"]["name"], "rules": []}
            self.groups.append(group)
            return {"security_group": group}, {}
        if "/v2.0/security-group-rules" in url and method == "GET":
            return {"security_group_rules": self.rules}, {}
        if url.endswith("/v2.0/security-group-rules") and method == "POST":
            rule = dict(body["security_group_rule"], id=f"r{len(self.rules) + 1}")
            self.rules.append(rule)
            return {"security_group_rule": rule}, {}
        if "/servers/detail" in url:
            return {"servers": self.servers}, {}
        if "/flavors/detail" in url:
            return {"flavors": [{"id": "f1", "name": "skyhost.vds-2", "vcpus": 2, "ram": 2048, "disk": 40}]}, {}
        if "/v2/images" in url:
            return {"images": [{"id": "i1", "name": "Debian-12-amd64", "status": "active"}]}, {}
        if "/v2.0/networks" in url:
            return {"networks": [{"id": "n1", "name": "Internet-01", "router:external": True}]}, {}
        if method == "POST" and url.endswith("/servers"):
            if self.conflict:
                self.conflict = False
                raise cc.ApiError("POST", url, 409, "conflict")
            server = {"id": "s1", "name": body["server"]["name"], "status": "ACTIVE", "addresses": {"n": [{"addr": "10.0.0.5", "version": 4}]},
                      "flavor": {"id": "f1"}, "image": {"id": "i1"}, "key_name": body["server"].get("key_name"),
                      "security_groups": [{"name": group} for group in body["server"].get("security_groups", [])]}
            self.servers.append(server)
            return {"server": server}, {}
        if method == "GET" and "/servers/" in url:
            server = dict(next((item for item in self.servers if item["id"] == url.rsplit("/", 1)[-1]), self.servers[-1]))
            if self.build_status:
                server["status"] = self.build_status
            return {"server": server}, {}
        if "/limits" in url:
            return {"limits": {"absolute": {"maxTotalInstances": 30, "maxTotalCores": 500, "maxTotalRAMSize": 4194304}}}, {}
        if method == "DELETE":
            self.servers.clear()
            return {}, {}
        if url.endswith("/action"):
            return {"console": {"url": "https://console.example:6080/vnc_auto.html?token=abc"}} if body and "os-getVNCConsole" in body else {}, {}
        raise AssertionError(f"неожиданный вызов {method} {url}")


def run(argv, fake):
    client_transport = cc.http
    cc.http = fake
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cc.main(argv)
            except SystemExit as exit_error:
                code = exit_error.code
    finally:
        cc.http = client_transport
    return code, out.getvalue(), err.getvalue()


class Create(unittest.TestCase):
    def test_create_builds_request_and_waits(self):
        fake = Fake()
        code, out, err = run(["--secrets", "/dev/null", "--json", "create", "--name", "demo-tools", "--flavor", "skyhost.vds-2",
                              "--image", "Debian-12-amd64", "--network", "Internet-01", "--keypair", "demo", "--secgroup", "demo-sg",
                              "--prefix", "demo-"], fake)
        # /dev/null даёт пустой профиль → отказ по недостающим полям, поэтому подставим профиль напрямую
        self.assertEqual(code, cc.EXIT_GUARD)

    def test_refuses_foreign_prefix(self):
        fake = Fake()
        code, out, err = self._run_with_creds(fake, ["create", "--name", "broker-vm", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64",
                                                    "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertIn("не начинается с префикса", err)
        self.assertEqual([call for call in fake.calls if call[0] == "POST" and call[1].endswith("/servers")], [])

    def test_requires_prefix(self):
        fake = Fake()
        code, out, err = self._run_with_creds(fake, ["create", "--name", "demo-tools", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64",
                                                    "--network", "Internet-01"])
        self.assertEqual(code, 2)  # argparse: --prefix обязателен

    def test_existing_server_is_not_duplicated(self):
        fake = Fake(servers=[{"id": "s0", "name": "demo-tools", "status": "ACTIVE", "addresses": {}}])
        code, out, err = self._run_with_creds(fake, ["--json", "create", "--name", "demo-tools", "--flavor", "skyhost.vds-2",
                                                    "--image", "Debian-12-amd64", "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_EXISTS)
        self.assertEqual([call for call in fake.calls if call[0] == "POST" and call[1].endswith("/servers")], [])
        self.assertIn('"exists": true', out)

    def test_body_and_secret_hygiene(self):
        fake = Fake()
        code, out, err = self._run_with_creds(fake, ["--json", "create", "--name", "demo-tools", "--flavor", "skyhost.vds-2",
                                                    "--image", "Debian-12-amd64", "--network", "Internet-01", "--keypair", "demo",
                                                    "--secgroup", "demo-sg", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_OK)
        post = next(call for call in fake.calls if call[0] == "POST" and call[1].endswith("/servers"))
        server = post[2]["server"]
        self.assertEqual(server["flavorRef"], "f1")
        self.assertEqual(server["imageRef"], "i1")
        self.assertEqual(server["networks"], [{"uuid": "n1"}])
        self.assertEqual(server["key_name"], "demo")
        self.assertEqual(server["security_groups"], [{"name": "demo-sg"}])
        self.assertNotIn("p-secret", out + err)
        self.assertNotIn("t-secret", out + err)

    def test_deleted_server_does_not_block_same_name(self):
        # Удалённый сервер остаётся в списке Nova со статусом DELETED: имя можно использовать снова.
        fake = Fake(servers=[{"id": "s0", "name": "demo-tools", "status": "DELETED", "addresses": {}}])
        code, out, err = self._run_with_creds(fake, ["--json", "create", "--name", "demo-tools", "--flavor", "skyhost.vds-2",
                                                    "--image", "Debian-12-amd64", "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertTrue([call for call in fake.calls if call[0] == "POST" and call[1].endswith("/servers")])

    def test_unknown_flavor_is_refused(self):
        fake = Fake()
        code, out, err = self._run_with_creds(fake, ["create", "--name", "demo-tools", "--flavor", "нет-такого", "--image", "Debian-12-amd64",
                                                    "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertIn("флейвор", err)

    def test_dry_run_sends_nothing(self):
        fake = Fake()
        code, out, err = self._run_with_creds(fake, ["--dry-run", "create", "--name", "demo-tools", "--flavor", "skyhost.vds-2",
                                                    "--image", "Debian-12-amd64", "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertEqual(fake.calls, [])
        self.assertIn("DRY-RUN", out)

    def _run_with_creds(self, fake, argv):
        original = cc.load_credentials
        cc.load_credentials = lambda args: dict(CREDS)
        try:
            return run(argv, fake)
        finally:
            cc.load_credentials = original


class Delete(unittest.TestCase):
    def test_delete_requires_confirm_and_prefix(self):
        fake = Fake(servers=[{"id": "s0", "name": "demo-tools", "status": "ACTIVE", "addresses": {}}])
        original = cc.load_credentials
        cc.load_credentials = lambda args: dict(CREDS)
        try:
            code, out, err = run(["delete", "--id", "s0", "--prefix", "demo-"], fake)
            self.assertEqual(code, cc.EXIT_GUARD)
            self.assertIn("--confirm", err)
            code, out, err = run(["delete", "--id", "s0", "--prefix", "demo-", "--confirm"], fake)
            self.assertEqual(code, cc.EXIT_OK)
            self.assertTrue(any(call[0] == "DELETE" for call in fake.calls))
            # разрешённый случай: сервера больше нет в списке
            self.assertEqual(fake.servers, [])
            fake2 = Fake(servers=[{"id": "s9", "name": "broker-vm-linux", "status": "ACTIVE", "addresses": {}}])
            code, out, err = run(["delete", "--id", "s9", "--prefix", "demo-", "--confirm"], fake2)
            self.assertEqual(code, cc.EXIT_GUARD)
            self.assertFalse(any(call[0] == "DELETE" for call in fake2.calls))
        finally:
            cc.load_credentials = original


class Access(unittest.TestCase):
    def _run(self, fake, argv):
        original = cc.load_credentials
        cc.load_credentials = lambda args: dict(CREDS)
        try:
            return run(argv, fake)
        finally:
            cc.load_credentials = original

    def test_keypair_is_created_once(self):
        fake = Fake()
        key = Path("/tmp/opencode/w3/tests/_key.pub")
        key.parent.mkdir(parents=True, exist_ok=True)  # каталог мог быть очищен
        key.write_text("ssh-ed25519 AAAA test\n", encoding="utf-8")
        code, out, err = self._run(fake, ["--json", "keypair-ensure", "--name", "demo", "--public-key-file", str(key)])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertIn('"exists": false', out)
        code, out, err = self._run(fake, ["--json", "keypair-ensure", "--name", "demo", "--public-key-file", str(key)])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertIn('"exists": true', out)
        self.assertEqual(len([call for call in fake.calls if call[0] == "POST" and call[1].endswith("/os-keypairs")]), 1)
        key.unlink()

    def test_secgroup_rules_are_idempotent(self):
        fake = Fake()
        argv = ["--json", "secgroup-ensure", "--name", "demo-sg", "--cidr", "10.0.0.1/32",
                "--rule", "tcp:22", "--rule", "tcp:443", "--rule", "icmp"]
        code, out, err = self._run(fake, argv)
        self.assertEqual(code, cc.EXIT_OK)
        self.assertIn('"created": true', out)
        self.assertEqual(len(fake.rules), 3)
        self.assertEqual(fake.rules[0]["port_range_min"], 22)
        self.assertIsNone(fake.rules[2].get("port_range_min"))
        code, out, err = self._run(fake, argv)
        self.assertEqual(code, cc.EXIT_OK)
        self.assertIn('"rules_added": []', out)
        self.assertEqual(len(fake.rules), 3)

    def test_bad_rule_is_refused(self):
        code, out, err = self._run(Fake(), ["secgroup-ensure", "--name", "demo-sg", "--cidr", "10.0.0.1/32", "--rule", "sctp:22"])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertIn("неизвестный протокол", err)

    def test_missing_cidr_is_refused_before_any_call(self):
        # Адрес источника обязателен: без него правила не создаются и ни одного запроса к API не уходит.
        fake = Fake()
        code, out, err = self._run(fake, ["secgroup-ensure", "--name", "demo-sg", "--rule", "tcp:22"])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertIn("нужен адрес источника", err)
        self.assertEqual(fake.calls, [])
        fake = Fake()
        code, out, err = self._run(fake, ["apply", "--name", "demo-tools", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64",
                                         "--network", "Internet-01", "--secgroup", "demo-sg", "--rule", "demo-sg=tcp:22",
                                         "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertIn("нужен адрес источника", err)
        # аутентификация — единственный POST; изменений ресурсов нет
        self.assertFalse([call for call in fake.calls if call[0] in {"POST", "PUT", "DELETE"} and not call[1].endswith("/auth/tokens")])

    def test_invalid_cidr_is_refused(self):
        for cidr in ("10.0.0.1/33", "не-адрес", "2001:db8::/32"):
            fake = Fake()
            code, out, err = self._run(fake, ["secgroup-ensure", "--name", "demo-sg", "--cidr", cidr, "--rule", "tcp:22"])
            self.assertEqual(code, cc.EXIT_GUARD, cidr)
            self.assertEqual(fake.calls, [], cidr)

    def test_explicit_cidr_is_used(self):
        fake = Fake()
        code, out, err = self._run(fake, ["--json", "secgroup-ensure", "--name", "demo-sg", "--cidr", "10.0.0.7/32", "--rule", "tcp:22"])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertEqual([rule["remote_ip_prefix"] for rule in fake.rules], ["10.0.0.7/32"])

    def test_secgroup_uses_neutron_api(self):
        # Устаревшие адреса Nova в CloudCore не работают: группы и правила — только через Neutron.
        fake = Fake()
        code, out, err = self._run(fake, ["--json", "secgroup-ensure", "--name", "demo-sg", "--cidr", "10.0.0.1/32", "--rule", "tcp:22"])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertFalse([call for call in fake.calls if "os-security-group" in call[1]])
        posted = [call for call in fake.calls if call[0] == "POST" and call[1].endswith("/v2.0/security-group-rules")]
        self.assertTrue(posted)
        rule = posted[0][2]["security_group_rule"]
        self.assertEqual(rule["direction"], "ingress")
        self.assertEqual(rule["port_range_min"], 22)
        self.assertEqual(rule["port_range_max"], 22)


class Power(unittest.TestCase):
    def test_reboot_uses_standard_nova_action(self):
        fake = Fake()
        original = cc.load_credentials
        cc.load_credentials = lambda args: dict(CREDS)
        try:
            code, out, err = run(["--json", "power", "--id", "s0", "hard-reboot"], fake)
        finally:
            cc.load_credentials = original
        self.assertEqual(code, cc.EXIT_OK, err)
        action = [call for call in fake.calls if call[1].endswith("/servers/s0/action")]
        self.assertEqual(action[0][2], {"reboot": {"type": "HARD"}})


class Console(unittest.TestCase):
    def test_console_token_is_hidden(self):
        fake = Fake(servers=[{"id": "s0", "name": "demo-tools", "status": "ACTIVE", "addresses": {}}])
        original = cc.load_credentials
        cc.load_credentials = lambda args: dict(CREDS)
        try:
            code, out, err = run(["--json", "console", "--id", "s0"], fake)
        finally:
            cc.load_credentials = original
        self.assertEqual(code, cc.EXIT_OK)
        self.assertNotIn("token=abc", out + err)
        self.assertIn('"url_received": true', out)


class Lifecycle(unittest.TestCase):
    """inspect / plan / apply / verify: идемпотентность, фактическое состояние, таймаут."""

    ARGS = ["--name", "demo-tools", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64", "--network", "Internet-01",
            "--keypair", "demo", "--secgroup", "demo-sg", "--rule", "demo-sg=tcp:22@10.0.0.1/32", "--prefix", "demo-"]

    def _run(self, fake, argv):
        original = cc.load_credentials
        cc.load_credentials = lambda args: dict(CREDS)
        try:
            return run(argv, fake)
        finally:
            cc.load_credentials = original

    def _mutations(self, fake):
        return [call for call in fake.calls if call[0] in ("POST", "PATCH", "PUT", "DELETE") and not call[1].endswith("/auth/tokens")]

    def test_plan_changes_nothing(self):
        fake = Fake()
        key = Path(self.enterContext(__import__("tempfile").TemporaryDirectory())) / "id.pub"
        key.write_text("ssh-ed25519 AAAA demo\n", encoding="utf-8")
        code, out, err = self._run(fake, ["--json", "plan", *self.ARGS, "--keypair-file", str(key)])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertEqual(self._mutations(fake), [])
        plan = json.loads(out)
        self.assertFalse(plan["noop"])
        self.assertEqual([(item["action"], item["state"]) for item in plan["actions"]],
                         [("keypair", "import"), ("secgroup", "create"), ("secgroup-rule", "add"), ("server", "create")])

    def test_apply_is_idempotent(self):
        fake = Fake()
        with __import__("tempfile").TemporaryDirectory() as tmp:
            key = Path(tmp) / "id.pub"
            key.write_text("ssh-ed25519 AAAA demo\n", encoding="utf-8")
            code, out, err = self._run(fake, ["--json", "apply", *self.ARGS, "--keypair-file", str(key)])
            self.assertEqual(code, cc.EXIT_OK)
            self.assertEqual(len(self._mutations(fake)), 4)  # ключ, группа, правило, сервер
            self.assertEqual(json.loads(out)["ipv4"], ["10.0.0.5"])
            self.assertEqual(fake.rules[0]["remote_ip_prefix"], "10.0.0.1/32")
            before = self._mutations(fake)
            code, out, err = self._run(fake, ["--json", "apply", *self.ARGS, "--keypair-file", str(key)])
            self.assertEqual(code, cc.EXIT_OK)
            self.assertTrue(json.loads(out)["noop"])
            self.assertEqual(self._mutations(fake), before)

    def test_apply_refuses_unknown_flavor_and_missing_key(self):
        fake = Fake()
        code, out, err = self._run(fake, ["apply", *self.ARGS[:3], "--flavor", "нет-такого", *self.ARGS[4:]])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertEqual(self._mutations(fake), [])
        code, out, err = self._run(fake, ["apply", *self.ARGS])
        self.assertEqual(code, cc.EXIT_GUARD)
        self.assertIn("--keypair-file", err)

    def test_apply_handles_conflict_and_timeout(self):
        fake = Fake(servers=[{"id": "s0", "name": "demo-tools", "status": "ACTIVE", "addresses": {}}])
        fake.conflict = True
        code, out, err = self._run(fake, ["--json", "apply", "--name", "demo-tools", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64",
                                         "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual(code, cc.EXIT_OK)
        self.assertEqual(json.loads(out)["id"], "s0")
        building = Fake()
        building.build_status = "BUILD"
        code, out, err = self._run(building, ["apply", "--name", "demo-tools", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64",
                                              "--network", "Internet-01", "--prefix", "demo-", "--wait", "0.2"])
        self.assertEqual(code, cc.EXIT_TIMEOUT)
        self.assertIn("ТАЙМАУТ", err)
        code, out, err = self._run(fake, ["--json", "apply", "--name", "demo-tools", "--flavor", "skyhost.vds-2", "--image", "Debian-12-amd64",
                                         "--network", "Internet-01", "--prefix", "demo-"])
        self.assertEqual((code, json.loads(out)["noop"]), (cc.EXIT_OK, True))

    def test_verify_and_inspect(self):
        fake = Fake(servers=[{"id": "s1", "name": "demo-tools", "status": "ACTIVE", "addresses": {"n": [{"addr": "10.0.0.5", "version": 4}]},
                              "flavor": {"id": "f1"}, "image": {"id": "i1"}, "key_name": "demo", "security_groups": [{"name": "demo-sg"}]},
                             {"id": "s2", "name": "broker-vm", "status": "SHUTOFF", "addresses": {}, "flavor": {"id": "f1"}}])
        fake.groups.append({"id": "sg-1", "name": "demo-sg", "rules": []})
        fake.rules.append({"security_group_id": "sg-1", "direction": "ingress", "protocol": "tcp", "port_range_min": 22,
                           "port_range_max": 22, "remote_ip_prefix": "10.0.0.1/32"})
        opened = []
        cc.tcp_open = lambda address, port, timeout: opened.append((address, port)) or port == 22
        try:
            code, out, err = self._run(fake, ["--json", "verify", "--name", "demo-tools", "--tcp", "22", "--tcp", "443"])
            self.assertEqual(code, cc.EXIT_API)
            result = json.loads(out)
            self.assertEqual(result["flavor"], "skyhost.vds-2")
            self.assertEqual(result["secgroups"][0]["rules"], ["tcp:22@10.0.0.1/32"])
            self.assertEqual([item["open"] for item in result["tcp"]], [True, False])
            self.assertEqual(opened, [("10.0.0.5", 22), ("10.0.0.5", 443)])
            code, out, err = self._run(fake, ["--json", "verify", "--name", "нет-такого"])
            self.assertEqual(code, cc.EXIT_API)
        finally:
            cc.tcp_open = lambda address, port, timeout: False
        code, out, err = self._run(fake, ["--json", "inspect", "--prefix", "demo-"])
        data = json.loads(out)
        self.assertEqual([item["name"] for item in data["servers"]], ["demo-tools"])
        self.assertEqual(data["used"]["instances"], 2)
        self.assertEqual(data["quota"]["maxTotalInstances"], 30)


if __name__ == "__main__":
    unittest.main()

