"""Управление лабораториями: идемпотентность, границы, отказ от остановки при неизвестной очереди."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("reverse_lab", ROOT / "skills" / "reverse" / "reverse-lab" / "scripts" / "lab.py")
lab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lab)


def args(**kwargs):
    import argparse
    base = dict(research_id="telemost", prefix="re", flavor="highload-4", image="Debian-13-amd64", network="Internet-01",
                keypair="re-lab", secgroup="re-lab", ssh_user="debian", ssh_key="/keys/id_ed25519", wait=600.0, project_dir=None,
                allow_foreign_secgroup=False, secgroup_reason=None, as_user=None, no_queue=False)
    base.update(kwargs)
    return argparse.Namespace(**base)


def done(stdout: str = "", code: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], code, stdout, "")


class ProvisionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "labs.json"
        self.original = (lab.STATE, lab.LOCK, lab.cloud, lab.wait_ssh, lab.ssh, lab.journal_path)
        lab.STATE = self.state
        lab.LOCK = self.state.with_suffix(".lock")
        lab.journal_path = lambda: self.state.with_name("created.json")
        self.calls: list[tuple] = []
        self.servers: list[dict] = []
        self.create_result = (0, {"id": "uuid-1", "ipv4": ["10.0.0.5"], "status": "ACTIVE"})
        self.auth_result = (0, {"project": "p"})
        self.marker = "telemost"

        def cloud(*arguments, **kwargs):
            self.calls.append(arguments)
            if arguments[0] == "auth":
                return self.auth_result
            if arguments[0] == "inspect":
                return 0, {"servers": self.servers}
            if arguments[0] == "create":
                return self.create_result
            return 0, {}

        lab.cloud = cloud
        lab.wait_ssh = lambda item, attempts=30, pause=0: True
        lab.ssh = lambda item, command, timeout=60: done(self.marker)
        self.addCleanup(self.restore)

    def restore(self):
        lab.STATE, lab.LOCK, lab.cloud, lab.wait_ssh, lab.ssh, lab.journal_path = self.original

    def creates(self) -> list[tuple]:
        return [call for call in self.calls if call[0] == "create"]

    def test_provision_records_lab_and_never_duplicates(self):
        self.assertEqual(lab.provision(args()), 0)
        record = json.loads(self.state.read_text(encoding="utf-8"))["telemost"]
        self.assertEqual(record["name"], "re-telemost")
        self.assertEqual((record["server_id"], record["ip"], record["ssh"]), ("uuid-1", "10.0.0.5", "ok"))
        self.assertEqual(len(self.creates()), 1)
        self.assertIn("--user-data", self.creates()[0])
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(len(self.creates()), 1)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["server_id"], "uuid-1")

    def test_uuid_is_saved_before_ssh_wait(self):
        lab.wait_ssh = lambda item, attempts=30, pause=0: False
        self.assertEqual(lab.provision(args()), 4)
        record = json.loads(self.state.read_text(encoding="utf-8"))["telemost"]
        self.assertEqual((record["server_id"], record["ssh"]), ("uuid-1", "pending"))
        lab.wait_ssh = lambda item, attempts=30, pause=0: True
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(len(self.creates()), 1)

    def test_invalid_research_id_is_rejected(self):
        self.assertEqual(lab.provision(args(research_id="Telemost/1")), 2)
        self.assertFalse(self.state.exists())

    def test_foreign_secgroup_requires_explicit_reason(self):
        self.assertEqual(lab.provision(args(secgroup="zephyr-stand")), 2)
        self.assertEqual(lab.provision(args(secgroup="zephyr-stand", allow_foreign_secgroup=True)), 2)
        self.assertEqual(self.creates(), [])
        self.assertEqual(lab.provision(args(secgroup="zephyr-stand", allow_foreign_secgroup=True, secgroup_reason="квота групп")), 0)
        record = json.loads(self.state.read_text(encoding="utf-8"))["telemost"]
        self.assertEqual(record["secgroup_foreign_reason"], "квота групп")

    def test_cloud_unavailable_blocks_creation(self):
        self.auth_result = (1, {"error": "auth failed"})
        self.assertEqual(lab.provision(args()), 1)
        self.assertEqual(self.creates(), [])
        self.assertFalse(self.state.exists())

    def test_corrupt_state_blocks_creation(self):
        self.state.write_text("{не json", encoding="utf-8")
        with self.assertRaises(SystemExit):
            lab.provision(args())
        self.assertEqual(self.creates(), [])

    def test_existing_foreign_server_is_not_adopted(self):
        self.servers = [{"name": "re-telemost", "id": "uuid-9", "ipv4": ["10.0.0.9"], "status": "ACTIVE"}]
        self.marker = "other-research"
        self.assertEqual(lab.provision(args()), 2)
        self.assertEqual(self.creates(), [])
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), {})

    def test_existing_own_server_is_adopted(self):
        self.servers = [{"name": "re-telemost", "id": "uuid-9", "ipv4": ["10.0.0.9"], "status": "ACTIVE"}]
        lab.journal_path().write_text(json.dumps(["uuid-9"]), encoding="utf-8")
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(self.creates(), [])
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["server_id"], "uuid-9")

    def test_marker_content_is_exact(self):
        self.assertIn('content: "telemost"', lab.user_data("telemost"))
        self.assertNotIn("\\n", lab.user_data("telemost"))

    def test_string_address_from_cloud_is_accepted(self):
        self.create_result = (3, {"exists": True, "id": "uuid-1", "status": "ACTIVE", "ipv4": "10.0.0.5"})
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["ip"], "10.0.0.5")
        self.assertEqual(len(self.creates()), 1)

    def test_invalid_address_is_resolved_by_name(self):
        self.create_result = (0, {"id": "uuid-1", "ipv4": "не адрес"})
        self.servers = [{"name": "re-telemost", "id": "uuid-1", "ipv4": ["10.0.0.7"], "status": "ACTIVE"}]
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["ip"], "10.0.0.7")

    def test_stale_record_is_reconciled_without_duplicate(self):
        lab.save_state({"telemost": {"research_id": "telemost", "name": "re-telemost", "prefix": "re", "server_id": "uuid-1",
                                     "ip": "3", "ssh": "pending", "ssh_user": "debian", "ssh_key": "/keys/id", "owned": True}})
        self.servers = [{"name": "re-telemost", "id": "uuid-1", "ipv4": ["10.0.0.5"], "status": "ACTIVE"}]
        self.assertEqual(lab.provision(args()), 0)
        record = json.loads(self.state.read_text(encoding="utf-8"))["telemost"]
        self.assertEqual((record["ip"], record["ssh"]), ("10.0.0.5", "ok"))
        self.assertEqual(self.creates(), [])

    def test_record_with_foreign_name_is_not_updated(self):
        lab.save_state({"telemost": {"research_id": "telemost", "name": "re-telemost", "prefix": "re", "server_id": "uuid-1",
                                     "ip": "10.0.0.5", "ssh": "ok", "ssh_user": "debian", "ssh_key": "/keys/id"}})
        self.servers = [{"name": "other-stand", "id": "uuid-1", "ipv4": ["10.0.0.9"], "status": "ACTIVE"}]
        self.assertEqual(lab.provision(args()), 2)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["ip"], "10.0.0.5")

    def test_uncertain_creation_is_resolved_by_name(self):
        self.create_result = (4, {"error": "timeout"})
        self.servers = [{"name": "re-telemost", "id": "uuid-7", "ipv4": ["10.0.0.7"], "status": "ACTIVE"}]
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["server_id"], "uuid-7")


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "labs.json"
        lab.STATE = self.state
        lab.save_state({"telemost": {"research_id": "telemost", "name": "re-telemost", "prefix": "re", "server_id": "uuid-1",
                                     "ip": "10.0.0.5", "ssh_user": "debian", "ssh_key": "/keys/id", "checkpoint_dir": lab.CHECKPOINT_DIR,
                                     "research_user": "researcher"}})
        self.cloud_calls: list[tuple] = []
        lab.cloud = lambda *a, **k: self.cloud_calls.append(a) or (0, {})

    def project(self, queue: str | None) -> str:
        project = Path(self.tmp.name) / "project"
        project.mkdir(exist_ok=True)
        if queue is not None:
            (project / "queue.json").write_text(queue, encoding="utf-8")
        return str(project)

    def test_stop_is_refused_when_queue_state_is_unknown(self):
        self.assertEqual(lab.power(args(), "off"), 2)
        self.assertEqual(lab.power(args(project_dir=self.project("{не json")), "off"), 2)
        self.assertEqual(self.cloud_calls, [])

    def test_stop_is_refused_while_tasks_run(self):
        self.assertEqual(lab.power(args(project_dir=self.project(json.dumps([{"id": "P-01", "state": "running"}]))), "off"), 2)
        self.assertEqual(self.cloud_calls, [])

    def test_stop_is_allowed_without_active_tasks(self):
        self.assertEqual(lab.power(args(project_dir=self.project(json.dumps([{"id": "P-01", "state": "done"}]))), "off"), 0)
        self.assertEqual(lab.power(args(no_queue=True), "off"), 0)
        self.assertEqual(len(self.cloud_calls), 2)

    def test_mcp_config_runs_analysis_as_unprivileged_user(self):
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(lab.mcp_config(args()), 0)
        config = json.loads(buffer.getvalue())["mcp"]["servers"]["rea-telemost"]
        self.assertEqual(config["type"], "local")
        self.assertFalse(config["codemode"])
        self.assertEqual(config["command"][0], "ssh")
        self.assertTrue(any(item.endswith("runuser -u researcher --") for item in config["command"]), config["command"])
        self.assertEqual(config["command"][-2:], ["/usr/local/bin/rea", "mcp"])
        self.assertIn(f"REA_GHIDRA_CHECKPOINT_DIR={lab.CHECKPOINT_DIR}", config["command"])
        self.assertIn(f"REA_GHIDRA_STARTUP_TIMEOUT_MS={lab.STARTUP_TIMEOUT_MS}", config["command"])
        self.assertNotIn("bash", config["command"])

    def test_run_uses_research_user_and_passes_command(self):
        import contextlib
        import io
        import sys
        seen = []
        lab.ssh = lambda item, command, timeout=3600: seen.append(command) or done()
        argv = sys.argv
        sys.argv = ["lab.py", "run", "--research-id", "telemost", "--", "uname -sr"]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(lab.main(), 0)
        finally:
            sys.argv = argv
        self.assertEqual(len(seen), 1)
        self.assertIn("runuser -u researcher", seen[0])
        self.assertIn("uname -sr", seen[0])

    def test_transfer_directions_use_local_and_remote_paths(self):
        import contextlib
        import io
        seen = []
        original = lab.subprocess.run
        lab.subprocess.run = lambda cmd, **kwargs: seen.append(cmd) or done()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(lab.transfer(args(local="/local/file", remote="/remote/file"), "upload"), 0)
                self.assertEqual(lab.transfer(args(local="/local/file", remote="/remote/file"), "download"), 0)
        finally:
            lab.subprocess.run = original
        self.assertEqual(seen[0][-2:], ["/local/file", "debian@10.0.0.5:/remote/file"])
        self.assertEqual(seen[1][-2:], ["debian@10.0.0.5:/remote/file", "/local/file"])

    def test_cli_argument_order_for_upload_and_download(self):
        import contextlib
        import io
        import sys
        seen = []
        original = lab.subprocess.run
        lab.subprocess.run = lambda cmd, **kwargs: seen.append(cmd) or done()
        argv = sys.argv
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                sys.argv = ["lab.py", "upload", "--research-id", "telemost", "/local/file", "/remote/file"]
                self.assertEqual(lab.main(), 0)
                sys.argv = ["lab.py", "download", "--research-id", "telemost", "/remote/file", "/local/file"]
                self.assertEqual(lab.main(), 0)
        finally:
            sys.argv = argv
            lab.subprocess.run = original
        self.assertEqual(seen[0][-2:], ["/local/file", "debian@10.0.0.5:/remote/file"])
        self.assertEqual(seen[1][-2:], ["debian@10.0.0.5:/remote/file", "/local/file"])

    def test_no_delete_or_recreate_command_exists(self):
        source = (ROOT / "skills" / "reverse" / "reverse-lab" / "scripts" / "lab.py").read_text(encoding="utf-8")
        for forbidden in ('"delete"', '"recreate"', '"destroy"'):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
