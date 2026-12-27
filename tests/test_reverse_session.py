"""Сессия REA через MCP: проверка схем, закрытие цели в любом исходе."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("rea_session", ROOT / "skills" / "reverse" / "reverse-lab" / "scripts" / "rea_session.py")
session = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(session)

FAKE_SERVER = "\n".join([
    "import json, os, sys",
    "TOOLS = [",
    "    {'name': 'open_binary', 'inputSchema': {'required': ['path'], 'properties': {'path': {}, 'provider_id': {}}}},",
    "    {'name': 'binary_overview', 'inputSchema': {'properties': {}}},",
    "    {'name': 'search_strings', 'inputSchema': {'required': ['pattern'], 'properties': {'pattern': {}, 'detail': {}}}},",
    "    {'name': 'export_evidence_bundle', 'inputSchema': {'required': ['path'], 'properties': {'path': {}}}},",
    "    {'name': 'close_binary', 'inputSchema': {'properties': {}}},",
    "]",
    "log = open(os.environ['FAKE_LOG'], 'a', encoding='utf-8')",
    "for line in sys.stdin:",
    "    line = line.strip()",
    "    if not line.startswith('{'):",
    "        continue",
    "    message = json.loads(line)",
    "    method = message.get('method')",
    "    if method == 'initialize':",
    "        result = {'protocolVersion': '2025-06-18', 'serverInfo': {'name': 'fake', 'version': '0'}}",
    "    elif method == 'tools/list':",
    "        result = {'tools': TOOLS}",
    "    elif method == 'tools/call':",
    "        params = message['params']",
    "        log.write(params['name'] + ' ' + json.dumps(params.get('arguments', {})) + chr(10))",
    "        log.flush()",
    "        if params['name'] == 'search_strings' and params['arguments'].get('pattern') == 'boom':",
    "            text = json.dumps({'error': {'code': 'provider_timeout'}})",
    "        else:",
    "            text = json.dumps({'result': {'tool': params['name']}})",
    "        result = {'content': [{'type': 'text', 'text': text}]}",
    "    else:",
    "        continue",
    "    if 'id' in message:",
    "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': result}) + chr(10))",
    "        sys.stdout.flush()",
    "",
])


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.server = root / "fake_server.py"
        self.server.write_text(FAKE_SERVER, encoding="utf-8")
        self.calls = root / "calls.log"
        os.environ["FAKE_LOG"] = str(self.calls)
        self.config = root / "server.json"
        self.config.write_text(json.dumps({"mcp": {"servers": {"rea-test": {"type": "local", "command": ["python3", str(self.server)]}}}}), encoding="utf-8")
        self.out = root / "out"
        self.plan = root / "plan.json"

    def run_plan(self, plan: dict):
        self.plan.write_text(json.dumps(plan), encoding="utf-8")
        return session.run(session.load_server(self.config, None), plan, self.out)

    def calls_made(self) -> list[str]:
        return [line.split(" ", 1)[0] for line in self.calls.read_text(encoding="utf-8").splitlines()]

    def test_full_plan_runs_and_closes_target(self):
        code, log = self.run_plan({
            "open": {"path": "/tmp/app.exe", "provider_id": "ghidra"},
            "steps": [{"tool": "binary_overview", "args": {}}, {"tool": "search_strings", "args": {"pattern": "goloom"}}],
            "export": "/tmp/bundle.json",
        })
        self.assertEqual(code, 0, log)
        self.assertEqual(self.calls_made(), ["open_binary", "binary_overview", "search_strings", "export_evidence_bundle", "close_binary"])
        self.assertTrue((self.out / "02-binary_overview.json").is_file())
        self.assertIn("цель закрыта", log)

    def test_wrong_argument_name_is_rejected_before_call(self):
        code, log = self.run_plan({"steps": [{"tool": "search_strings", "args": {"pattern": "goloom", "query": "goloom"}}]})
        self.assertEqual(code, 3)
        self.assertTrue(any("неизвестные параметры" in line for line in log), log)
        self.assertEqual(self.calls_made(), ["close_binary"])

    def test_missing_required_argument_and_unknown_tool(self):
        _, log = self.run_plan({"steps": [{"tool": "search_strings", "args": {}}]})
        self.assertTrue(any("нет обязательных параметров" in line for line in log), log)
        _, log = self.run_plan({"steps": [{"tool": "no_such_tool", "args": {}}]})
        self.assertTrue(any("не найден" in line for line in log), log)

    def test_tool_error_is_reported_and_target_still_closed(self):
        code, _ = self.run_plan({"steps": [{"tool": "search_strings", "args": {"pattern": "boom"}}]})
        self.assertEqual(code, 3)
        self.assertIn("close_binary", self.calls_made())

    def test_dead_server_is_reported_without_traceback(self):
        dead = {"command": ["python3", "-c", "pass"]}
        code, log = session.run(dead, {"steps": [{"tool": "binary_overview", "args": {}}]}, self.out)
        self.assertEqual(code, 3)
        self.assertTrue(any("сервер" in line for line in log), log)

    def test_missing_server_name_is_an_error(self):
        with self.assertRaises(session.SessionError):
            session.load_server(self.config, "rea-other")


if __name__ == "__main__":
    unittest.main()
