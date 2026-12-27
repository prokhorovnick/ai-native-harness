"""Сессия REA через MCP: схемы, таймауты, ошибки ответа, закрытие только своей цели."""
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
    "import json, os, sys, time",
    "TOOLS = [",
    "    {'name': 'open_binary', 'inputSchema': {'required': ['path'], 'properties': {'path': {}, 'provider_id': {}}}},",
    "    {'name': 'binary_session', 'inputSchema': {'properties': {}}},",
    "    {'name': 'binary_overview', 'inputSchema': {'properties': {}}},",
    "    {'name': 'search_strings', 'inputSchema': {'required': ['pattern'], 'properties': {'pattern': {}, 'detail': {}}}},",
    "    {'name': 'export_evidence_bundle', 'inputSchema': {'required': ['path'], 'properties': {'path': {}}}},",
    "    {'name': 'close_binary', 'inputSchema': {'properties': {}}},",
    "]",
    "silent = os.environ.get('FAKE_SILENT') == '1'",
    "empty = os.environ.get('FAKE_EMPTY') == '1'",
    "opened = os.environ.get('FAKE_OPEN') == '1'",
    "log = open(os.environ['FAKE_LOG'], 'a', encoding='utf-8')",
    "for line in sys.stdin:",
    "    line = line.strip()",
    "    if not line.startswith('{'):",
    "        continue",
    "    message = json.loads(line)",
    "    method = message.get('method')",
    "    if silent and method == 'tools/call':",
    "        time.sleep(600)",
    "    if method == 'initialize':",
    "        result = {'protocolVersion': '2025-06-18', 'serverInfo': {'name': 'fake', 'version': '0'}}",
    "    elif method == 'tools/list':",
    "        result = {'tools': TOOLS}",
    "    elif method == 'tools/call':",
    "        params = message['params']",
    "        name = params['name']",
    "        args = params.get('arguments', {})",
    "        log.write(name + ' ' + json.dumps(args) + chr(10))",
    "        log.flush()",
    "        if name == 'export_evidence_bundle' and 'fail' in args.get('path', ''):",
    "            result = {'isError': True, 'content': [{'type': 'text', 'text': 'export failed'}]}",
    "        elif empty and name == 'binary_overview':",
    "            result = {'content': []}",
    "        elif name == 'open_binary':",
    "            opened = True",
    "            result = {'content': [{'type': 'text', 'text': json.dumps({'result': {'path': args['path'], 'sha256': 'abc'}})}]}",
    "        elif name == 'binary_session':",
    "            result = {'content': [{'type': 'text', 'text': json.dumps({'result': {'open': opened}})}]}",
    "        elif name == 'search_strings' and args.get('pattern') == 'boom':",
    "            result = {'content': [{'type': 'text', 'text': json.dumps({'error': {'code': 'provider_timeout'}})}]}",
    "        elif name == 'close_binary':",
    "            opened = False",
    "            result = {'content': [{'type': 'text', 'text': json.dumps({'result': None})}]}",
    "        else:",
    "            result = {'content': [{'type': 'text', 'text': json.dumps({'result': {'tool': name}})}]}",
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
        self.config = root / "server.json"
        self.config.write_text(json.dumps({"mcp": {"servers": {"rea-test": {"type": "local", "command": ["python3", str(self.server)]}}}}), encoding="utf-8")
        self.out = root / "out"
        for name in ("FAKE_SILENT", "FAKE_EMPTY", "FAKE_OPEN"):
            os.environ.pop(name, None)
        os.environ["FAKE_LOG"] = str(self.calls)

    def run_plan(self, plan: dict, out: Path | None = None):
        return session.run(session.load_server(self.config, None), plan, out or self.out)

    def calls_made(self) -> list[str]:
        return [line.split(" ", 1)[0] for line in self.calls.read_text(encoding="utf-8").splitlines()]

    def test_full_plan_runs_and_closes_own_target(self):
        code, log = self.run_plan({
            "open": {"path": "/tmp/app.exe", "provider_id": "ghidra"},
            "steps": [{"tool": "binary_overview", "args": {}}, {"tool": "search_strings", "args": {"pattern": "goloom"}}],
            "export": "/tmp/bundle.json",
        })
        self.assertEqual(code, 0, log)
        self.assertEqual(self.calls_made(), ["open_binary", "binary_overview", "search_strings", "export_evidence_bundle", "close_binary"])
        state = json.loads((self.out / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["opened"], {"path": "/tmp/app.exe", "sha256": "abc"})
        self.assertTrue(state["closed"])
        self.assertFalse(state["failed"])

    def test_wrong_argument_name_is_rejected_before_call(self):
        code, log = self.run_plan({"steps": [{"tool": "search_strings", "args": {"pattern": "goloom", "query": "goloom"}}]})
        self.assertEqual(code, 3)
        self.assertTrue(any("неизвестные параметры" in line for line in log), log)
        self.assertEqual(self.calls_made(), [])

    def test_missing_required_argument_and_unknown_tool(self):
        _, log = self.run_plan({"steps": [{"tool": "search_strings", "args": {}}]})
        self.assertTrue(any("нет обязательных параметров" in line for line in log), log)
        _, log = self.run_plan({"steps": [{"tool": "no_such_tool", "args": {}}]})
        self.assertTrue(any("не найден" in line for line in log), log)

    def test_tool_error_stops_scenario_and_closes_target(self):
        code, _ = self.run_plan({
            "open": {"path": "/tmp/app.exe"},
            "steps": [{"tool": "search_strings", "args": {"pattern": "boom"}}, {"tool": "binary_overview", "args": {}}],
            "export": "/tmp/bundle.json",
        })
        self.assertEqual(code, 3)
        self.assertEqual(self.calls_made(), ["open_binary", "search_strings", "close_binary"])

    def test_silent_server_is_bounded_by_timeout(self):
        os.environ["FAKE_SILENT"] = "1"
        started = session.time.monotonic()
        code, log = self.run_plan({"steps": [{"tool": "binary_overview", "args": {}, "timeout": 0.3}]})
        self.assertEqual(code, 3)
        self.assertLess(session.time.monotonic() - started, 15)
        self.assertTrue(any("таймаут" in line for line in log), log)

    def test_empty_answer_is_an_error(self):
        os.environ["FAKE_EMPTY"] = "1"
        code, log = self.run_plan({"steps": [{"tool": "binary_overview", "args": {}}]})
        self.assertEqual(code, 3)
        self.assertTrue(any("пустой ответ" in line for line in log), log)

    def test_export_error_is_reported(self):
        code, log = self.run_plan({"open": {"path": "/tmp/app.exe"}, "export": "/tmp/fail.json"})
        self.assertEqual(code, 3)
        self.assertTrue(any("export_evidence_bundle" in line and "ошибку" in line for line in log), log)
        self.assertIn("close_binary", self.calls_made())

    def test_foreign_target_is_not_closed(self):
        code, log = self.run_plan({"steps": [{"tool": "binary_overview", "args": {}}]})
        self.assertEqual(code, 0, log)
        self.assertNotIn("close_binary", self.calls_made())

    def test_rerun_does_not_open_the_same_target_twice(self):
        plan = {"open": {"path": "/tmp/app.exe"}, "steps": [{"tool": "binary_overview", "args": {}}]}
        self.assertEqual(self.run_plan(plan)[0], 0)
        os.environ["FAKE_OPEN"] = "1"
        code, log = self.run_plan(plan)
        self.assertEqual(code, 0, log)
        self.assertTrue(any("повторное открытие пропущено" in line for line in log), log)
        self.assertEqual(self.calls_made().count("open_binary"), 1)

    def test_dead_server_is_reported_without_traceback(self):
        code, log = session.run({"command": ["python3", "-c", "pass"]}, {"steps": [{"tool": "binary_overview", "args": {}}]}, self.out)
        self.assertEqual(code, 3)
        self.assertTrue(any("сервер" in line for line in log), log)

    def test_missing_server_name_is_an_error(self):
        with self.assertRaises(session.SessionError):
            session.load_server(self.config, "rea-other")


if __name__ == "__main__":
    unittest.main()
