"""Клиент сервера OpenCode: переоткрытие адреса при отказе соединения."""
import errno
import importlib.util
import json
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "oc_client", ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts" / "oc_client.py")
oc_client = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc_client)


class _Response:
    def __init__(self, payload: str):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload.encode()


class ServerPasswordTest(unittest.TestCase):
    def test_live_server_environment_wins_over_inherited_value(self):
        import os
        import subprocess
        import sys
        import time
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                 env={**os.environ, "OPENCODE_SERVER_PASSWORD": "proc-value"})
        try:
            # Дочерний процесс до exec сохраняет окружение родителя: ждём, пока появится своё.
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    if b"proc-value" in Path(f"/proc/{child.pid}/environ").read_bytes():
                        break
                except OSError:
                    pass
                time.sleep(0.02)
            original = oc_client._server_pids
            oc_client._server_pids = lambda: [child.pid]
            os.environ["OPENCODE_SERVER_PASSWORD"] = "env-value"
            try:
                self.assertEqual(oc_client.server_password(), "proc-value")
            finally:
                oc_client._server_pids = original
                os.environ.pop("OPENCODE_SERVER_PASSWORD", None)
        finally:
            child.terminate()
            child.wait(timeout=10)


class ApiRetryTest(unittest.TestCase):
    def setUp(self):
        self.original = (oc_client.urllib.request.urlopen, oc_client._auth_header,
                         oc_client._server_port_from_processes, oc_client._info_ok, oc_client._SERVER_URL_CACHE)
        oc_client._auth_header = lambda: "Basic test"
        oc_client._SERVER_URL_CACHE = "http://127.0.0.1:4096"
        oc_client._server_port_from_processes = lambda: 46753
        oc_client._info_ok = lambda base: base.endswith(":46753")

    def tearDown(self):
        (oc_client.urllib.request.urlopen, oc_client._auth_header, oc_client._server_port_from_processes,
         oc_client._info_ok, oc_client._SERVER_URL_CACHE) = self.original

    def test_connection_refused_rediscovers_and_retries_once(self):
        calls = []

        def fake_urlopen(request, timeout=0):
            calls.append(request.full_url)
            if ":4096" in request.full_url:
                raise urllib.error.URLError(OSError(errno.ECONNREFUSED, "Connection refused"))
            return _Response(json.dumps({"ok": True}))

        oc_client.urllib.request.urlopen = fake_urlopen
        self.assertEqual(oc_client.api("GET", "/api/info"), {"ok": True})
        self.assertEqual(calls, ["http://127.0.0.1:4096/api/info", "http://127.0.0.1:46753/api/info"])
        self.assertEqual(oc_client.server_url(), "http://127.0.0.1:46753")

    def test_read_timeout_is_not_retried(self):
        calls = []

        def fake_urlopen(request, timeout=0):
            calls.append(request.full_url)
            raise urllib.error.URLError(TimeoutError("timed out"))

        oc_client.urllib.request.urlopen = fake_urlopen
        with self.assertRaises(oc_client.OcError):
            oc_client.api("POST", "/api/session/x/message", {"text": "hi"})
        self.assertEqual(len(calls), 1)


class SessionMessagesTest(unittest.TestCase):
    def test_follows_cursor_and_sorts_by_time(self):
        pages = {
            "/api/session/s1/message?order=asc": {
                "data": [{"id": "m1", "time": {"created": 2}}, {"id": "m2", "time": {"created": 3}}],
                "cursor": {"next": "CUR"}},
            "/api/session/s1/message?cursor=CUR": {
                "data": [{"id": "m3", "time": {"created": 4}}, {"id": "m2", "time": {"created": 3}}],
                "cursor": {"next": ""}},
        }
        calls = []
        original = oc_client.api

        def fake(method, path, body=None, timeout=300):
            calls.append(path)
            return pages[path]

        oc_client.api = fake
        try:
            items = oc_client.session_messages("s1")
        finally:
            oc_client.api = original
        self.assertEqual([item["id"] for item in items], ["m1", "m2", "m3"])
        self.assertEqual(calls, ["/api/session/s1/message?order=asc", "/api/session/s1/message?cursor=CUR"])

    def test_looping_cursor_stops_after_repeated_page(self):
        page = {"data": [{"id": "m1", "time": {"created": 1}}], "cursor": {"next": "CUR"}}
        calls = []
        original = oc_client.api

        def fake(method, path, body=None, timeout=300):
            calls.append(path)
            return page

        oc_client.api = fake
        try:
            items = oc_client.session_messages("s1")
        finally:
            oc_client.api = original
        self.assertEqual([item["id"] for item in items], ["m1"])
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
