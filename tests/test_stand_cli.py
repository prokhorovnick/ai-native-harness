"""CLI стендов (infra-stand/scripts/stand.py) на поддельном MCP-мосте."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "infra" / "infra-stand" / "scripts" / "stand.py"

FAKE_BRIDGE = r"""
import fs from 'node:fs';
import readline from 'node:readline';
const LOG = process.env.FAKE_BRIDGE_LOG;
const SILENT = process.env.FAKE_BRIDGE_SILENT === '1';
let state = process.env.FAKE_BRIDGE_STATE || 'SHUTOFF';
const HOST = process.env.FAKE_BRIDGE_HOST || 'zephyr-vm-linux';
const IDLE = process.env.FAKE_BRIDGE_IDLE || '30';
const SSH_FAIL = process.env.FAKE_BRIDGE_SSH === 'fail';
const STATUS_FAIL = process.env.FAKE_BRIDGE_STATUS === 'fail';
function text(obj, isError = false) {
  return { content: [{ type: 'text', text: typeof obj === 'string' ? obj : JSON.stringify(obj) }], ...(isError ? { isError: true } : {}) };
}
const rl = readline.createInterface({ input: process.stdin });
rl.on('line', (line) => {
  let msg;
  try { msg = JSON.parse(line); } catch { return; }
  if (msg.method === 'initialize') {
    process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion: '2024-11-05', capabilities: {}, serverInfo: { name: 'fake', version: '1' } } }) + '\n');
    return;
  }
  if (msg.id === undefined || msg.method !== 'tools/call' || SILENT) return;
  const name = msg.params.name;
  const args = msg.params.arguments || {};
  fs.appendFileSync(LOG, name + '\n');
  let result;
  if (name.endsWith('vm_status')) {
    if (STATUS_FAIL) { result = text('status unavailable', true); }
    else result = text({ status: state, ip: '10.0.0.5', ssh_ready: !SSH_FAIL });
  }
  else if (name.endsWith('vm_start')) { state = 'ACTIVE'; result = text({ status: state }); }
  else if (name.endsWith('vm_stop')) { state = 'SHUTOFF'; result = text({ status: state }); }
  else if (name === 'run' || name === 'PowerShell') {
    const command = args.command || '';
    if (SSH_FAIL) {
      fs.appendFileSync(LOG, 'ssh-fail\n');
      process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: text({ exit_code: 255, stdout: '', stderr: 'ssh: connect to host 10.0.0.5 port 22: Connection refused' }, true) }) + '\n');
      return;
    }
    let out = 'ok\n';
    if (command.includes('hostname') || command.includes('COMPUTERNAME')) out = HOST + '\n';
    else if (command.includes('idle-shutdown.json')) out = JSON.stringify({ idle_minutes: Number(IDLE) });
    result = text({ exit_code: 0, stdout: out, stderr: '' });
  } else if (name === 'upload' || name === 'download') result = text({ ok: true, local_path: args.local_path, remote_path: args.remote_path });
  else if (name === 'screenshot') { fs.writeFileSync(args.path, 'jpegdata'); result = text({ path: args.path }); }
  else if (name === 'Screenshot') { result = { content: [{ type: 'image', data: Buffer.from('jpegdata').toString('base64'), mimeType: 'image/jpeg' }] }; }
  else result = text('unknown tool', true);
  process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result }) + '\n');
});
"""

PROFILE = {
    "product": {"id": "zephyr", "name": "Zephyr"}, "profile": "distributed",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main"}],
    "development": {"stack": "rust", "buildSystem": "cargo", "commands": {}},
    "platforms": [{"platform": "linux", "architectures": ["x86_64"]}],
    "environments": ["stand-linux", "stand-windows"],
}


class StandCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.project = self.base / "project"
        (self.project / ".harness" / "environments").mkdir(parents=True)
        (self.project / ".harness" / "project.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        for env_id, platform, host in (("stand-linux", "linux", "zephyr-vm-linux"), ("stand-windows", "windows", "zephyr-vm-windows")):
            (self.project / ".harness" / "environments" / f"{env_id}.json").write_text(
                json.dumps({"id": env_id, "kind": "stand", "platform": platform, "host": host, "access": "ssh"}), encoding="utf-8")
            bridge = self.base / "share" / f"manage-{platform}" / "bridge"
            bridge.mkdir(parents=True)
            (bridge / "server.mjs").write_text(FAKE_BRIDGE, encoding="utf-8")
        self.log = self.base / "calls.log"

    def run_cli(self, *args: str, state: str = "SHUTOFF", host: str = "zephyr-vm-linux", idle: str = "30", silent: bool = False,
                ssh_fail: bool = False, status_fail: bool = False):
        env = dict(os.environ, STAND_BRIDGE_ROOT=str(self.base / "share"), STAND_CONFIG_ROOT=str(self.base / "config"),
                   FAKE_BRIDGE_LOG=str(self.log), FAKE_BRIDGE_STATE=state, FAKE_BRIDGE_HOST=host, FAKE_BRIDGE_IDLE=idle,
                   FAKE_BRIDGE_SILENT="1" if silent else "0", FAKE_BRIDGE_SSH="fail" if ssh_fail else "ok",
                   FAKE_BRIDGE_STATUS="fail" if status_fail else "ok")
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.project), *args], capture_output=True, text=True, env=env, timeout=120)
        self.assertTrue(proc.stdout.strip(), proc.stderr[-500:])
        return proc.returncode, json.loads(proc.stdout)

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").split() if self.log.exists() else []

    def test_list_and_status_never_wake(self):
        code, data = self.run_cli("list")
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertEqual(self.calls(), ["vm_status", "vm_status"])
        self.assertEqual([item["stand"] for item in data["stands"]], ["stand-linux", "stand-windows"])
        self.log.unlink()
        code, data = self.run_cli("status", "stand-linux")
        self.assertEqual((code, data["result"]["status"]), (0, "SHUTOFF"))
        self.assertEqual(self.calls(), ["vm_status"])

    def test_ensure_starts_only_when_off(self):
        code, data = self.run_cli("ensure", "stand-linux")
        self.assertEqual((code, data["ok"], data["noop"]), (0, True, False))
        self.assertEqual(self.calls(), ["vm_status", "vm_start"])
        self.log.unlink()
        code, data = self.run_cli("ensure", "stand-linux", state="ACTIVE")
        self.assertEqual((code, data["ok"], data["noop"]), (0, True, True))
        self.assertEqual(self.calls(), ["vm_status"])

    def test_ensure_does_not_start_when_state_is_unknown(self):
        code, data = self.run_cli("ensure", "stand-linux", status_fail=True)
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertIn("состояние стенда не получено", data["error"])
        self.assertEqual(self.calls(), ["vm_status"])

    def test_ready_waits_for_channel(self):
        code, data = self.run_cli("ready", "stand-linux", "--wait", "0.3", ssh_fail=True)
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertGreaterEqual(data["attempts"], 2)
        self.assertIn("Connection refused", json.dumps(data["probe"], ensure_ascii=False))
        self.log.unlink()
        code, data = self.run_cli("ready", "stand-linux", "--wait", "0.3")
        self.assertEqual((code, data["ok"], data["attempts"]), (0, True, 1))

    def test_ready_does_not_start_active_stand(self):
        code, data = self.run_cli("ready", "stand-linux", state="ACTIVE")
        self.assertEqual((code, data["ok"], data["noop"]), (0, True, True))
        self.assertEqual(self.calls(), ["vm_status", "run"])

    def test_ready_does_not_start_when_state_is_unknown(self):
        code, data = self.run_cli("ready", "stand-linux", status_fail=True)
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertEqual(self.calls(), ["vm_status"])

    def test_start_ready_stop_and_run(self):
        code, data = self.run_cli("ready", "stand-linux")
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertEqual(self.calls(), ["vm_status", "vm_start", "run"])
        self.log.unlink()
        code, data = self.run_cli("run", "stand-linux", "--as-root", "--", "echo", "hi")
        self.assertEqual((code, data["result"]["stdout"].strip()), (0, "ok"))
        self.log.unlink()
        code, data = self.run_cli("stop", "stand-linux")
        self.assertEqual((code, data["result"]["status"]), (0, "SHUTOFF"))
        self.assertEqual(self.calls(), ["vm_stop"])

    def test_files_and_screenshot(self):
        code, data = self.run_cli("upload", "stand-linux", "/tmp/a", "/home/tester/a")
        self.assertEqual((code, data["result"]["remote_path"]), (0, "/home/tester/a"))
        code, data = self.run_cli("download", "stand-linux", "/home/tester/a", "/tmp/a")
        self.assertEqual((code, data["result"]["local_path"]), (0, "/tmp/a"))
        out = self.base / "shot.jpg"
        code, data = self.run_cli("screenshot", "stand-linux", "--out", str(out))
        self.assertEqual((code, data["bytes"]), (0, 8))
        code, data = self.run_cli("upload", "stand-windows", "/tmp/a", "C:/a")
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertIn("scp", data["error"])
        code, data = self.run_cli("upload", "stand-linux", "/tmp/a")
        self.assertEqual((code, data["ok"]), (1, False))

    def test_verify_identity_power_and_screen(self):
        code, data = self.run_cli("verify", "stand-linux", "--out", str(self.base / "v.jpg"), state="ACTIVE")
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertEqual([item["name"] for item in data["checks"]], ["active", "identity", "idle-shutdown", "screen"])
        code, data = self.run_cli("verify", "stand-linux", state="ACTIVE", host="broker-vm-linux")
        self.assertEqual((code, data["ok"], data["checks"][1]["ok"]), (1, False, False))
        code, data = self.run_cli("verify", "stand-linux", state="ACTIVE", idle="60")
        self.assertEqual((code, data["ok"], data["checks"][2]["ok"]), (1, False, False))
        code, data = self.run_cli("verify", "stand-linux")
        self.assertEqual((code, data["ok"], data["checks"][0]["ok"]), (1, False, False))
        self.log.unlink()
        code, data = self.run_cli("verify", "stand-windows", "--out", str(self.base / "w.jpg"), state="ACTIVE", host="zephyr-vm-windows")
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertIn("PowerShell", self.calls())

    def test_active_without_ssh_is_not_ready(self):
        # ACTIVE не означает готовность: канал SSH проверен, отказ показан, готовность не заявлена.
        code, data = self.run_cli("ready", "stand-linux", state="ACTIVE", ssh_fail=True)
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertIn("Connection refused", json.dumps(data["probe"], ensure_ascii=False))
        self.assertIn("ssh-fail", self.calls())
        code, data = self.run_cli("verify", "stand-linux", state="ACTIVE", ssh_fail=True)
        self.assertEqual((code, data["ok"]), (1, False))
        checks = {item["name"]: item for item in data["checks"]}
        self.assertTrue(checks["active"]["ok"])
        self.assertFalse(checks["identity"]["ok"])
        self.assertIn("Connection refused", checks["identity"]["detail"])

    def test_errors(self):
        code, data = self.run_cli("status", "нет-такого")
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertEqual(data["known"], ["stand-linux", "stand-windows"])
        (self.base / "share" / "manage-linux" / "bridge" / "server.mjs").unlink()
        code, data = self.run_cli("status", "stand-linux")
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertIn("мост не найден", data["error"])
        (self.base / "share" / "manage-linux" / "bridge" / "server.mjs").write_text(FAKE_BRIDGE, encoding="utf-8")
        code, data = self.run_cli("status", "stand-linux", "--timeout", "1", silent=True)
        self.assertEqual((code, data["ok"]), (1, False))
        self.assertIn("таймаут", data["error"])
        code, data = self.run_cli("run", "stand-linux")
        self.assertEqual((code, data["ok"]), (1, False))


if __name__ == "__main__":
    unittest.main()
