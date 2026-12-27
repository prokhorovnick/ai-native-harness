"""Управление лабораториями: идемпотентность, границы, отказ от остановки при активных задачах."""
import importlib.util
import json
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
                keypair="re-lab", secgroup="re-lab", ssh_user="debian", ssh_key="/keys/id_ed25519", wait=600.0, project_dir=None)
    base.update(kwargs)
    return argparse.Namespace(**base)


class ProvisionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "labs.json"
        self.original = (lab.STATE, lab.cloud, lab.wait_ssh, lab.ssh)
        lab.STATE = self.state
        lab.cloud = lambda *a, **k: (0, {"id": "uuid-1", "ipv4": ["10.0.0.5"], "status": "ACTIVE"})
        lab.wait_ssh = lambda item, attempts=30, pause=0: True
        lab.ssh = lambda item, command, timeout=60: None
        self.addCleanup(self.restore)

    def restore(self):
        lab.STATE, lab.cloud, lab.wait_ssh, lab.ssh = self.original

    def test_provision_records_lab_and_never_duplicates(self):
        self.assertEqual(lab.provision(args()), 0)
        record = json.loads(self.state.read_text(encoding="utf-8"))["telemost"]
        self.assertEqual(record["name"], "re-telemost")
        self.assertEqual((record["server_id"], record["ip"], record["prefix"]), ("uuid-1", "10.0.0.5", "re"))
        calls = []
        lab.cloud = lambda *a, **k: calls.append(a) or (0, {"id": "uuid-2", "ipv4": ["10.0.0.6"]})
        self.assertEqual(lab.provision(args()), 0)
        self.assertEqual(calls, [])
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["server_id"], "uuid-1")

    def test_invalid_research_id_is_rejected(self):
        self.assertEqual(lab.provision(args(research_id="Telemost/1")), 2)
        self.assertFalse(self.state.exists())

    def test_unreachable_ssh_keeps_record_and_returns_4(self):
        lab.wait_ssh = lambda item, attempts=30, pause=0: False
        self.assertEqual(lab.provision(args()), 4)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["telemost"]["server_id"], "uuid-1")


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "labs.json"
        lab.STATE = self.state
        lab.save_state({"telemost": {"research_id": "telemost", "name": "re-telemost", "prefix": "re", "server_id": "uuid-1",
                                     "ip": "10.0.0.5", "ssh_user": "debian", "ssh_key": "/keys/id", "checkpoint_dir": lab.CHECKPOINT_DIR}})

    def test_stop_is_refused_while_tasks_run(self):
        project = Path(self.tmp.name) / "project"
        project.mkdir()
        (project / "queue.json").write_text(json.dumps([{"id": "P-01", "state": "running"}]), encoding="utf-8")
        calls = []
        lab.cloud = lambda *a, **k: calls.append(a) or (0, {})
        self.assertEqual(lab.power(args(project_dir=str(project)), "off"), 2)
        self.assertEqual(calls, [])

    def test_stop_is_allowed_without_active_tasks(self):
        project = Path(self.tmp.name) / "project"
        project.mkdir()
        (project / "queue.json").write_text(json.dumps([{"id": "P-01", "state": "done"}]), encoding="utf-8")
        lab.cloud = lambda *a, **k: (0, {})
        self.assertEqual(lab.power(args(project_dir=str(project)), "off"), 0)

    def test_mcp_config_is_local_ssh_without_code_mode(self):
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(lab.mcp_config(args()), 0)
        config = json.loads(buffer.getvalue())["mcp"]["servers"]["rea-telemost"]
        self.assertEqual(config["type"], "local")
        self.assertFalse(config["codemode"])
        self.assertEqual(config["command"][0], "ssh")
        self.assertEqual(config["command"][-2:], ["/usr/local/bin/rea", "mcp"])
        self.assertIn(f"REA_GHIDRA_CHECKPOINT_DIR={lab.CHECKPOINT_DIR}", config["command"])
        self.assertIn("REA_GHIDRA_STARTUP_TIMEOUT_MS=1800000", config["command"])
        self.assertNotIn("bash", config["command"])

    def test_run_passes_command_to_ssh(self):
        import contextlib
        import io
        import subprocess
        import sys
        seen = []
        lab.ssh = lambda item, command, timeout=3600: seen.append(command) or subprocess.CompletedProcess([], 0, "", "")
        argv = sys.argv
        sys.argv = ["lab.py", "run", "--research-id", "telemost", "--", "uname -sr"]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(lab.main(), 0)
        finally:
            sys.argv = argv
        self.assertEqual(seen, ["uname -sr"])

    def test_transfer_directions_use_local_and_remote_paths(self):
        import contextlib
        import io
        import subprocess
        seen = []
        original = lab.subprocess.run
        lab.subprocess.run = lambda cmd, **kwargs: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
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
        import subprocess
        import sys
        seen = []
        original = lab.subprocess.run
        lab.subprocess.run = lambda cmd, **kwargs: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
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
