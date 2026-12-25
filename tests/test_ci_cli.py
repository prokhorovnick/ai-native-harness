"""Инструмент CI (developer-ci/scripts/ci.py): диагноз, ожидание, журналы, артефакты, повтор."""
import argparse
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
# Инструмент загружается по пути: имя `contract` в общем прогоне уже занято офисным контрактом.
_spec = importlib.util.spec_from_file_location("developer_ci_cli", ROOT / "skills" / "developer" / "developer-ci" / "scripts" / "ci.py")
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)
Blocked, Operation = ci.Blocked, ci.Operation

TOKEN = "tok_secret_value_1234567890"


def job(job_id, name, status="completed", conclusion="success", labels=None, runner="r1"):
    return {"id": job_id, "name": name, "status": status, "conclusion": conclusion,
            "labels": labels or ["ci-linux"], "runner_name": runner,
            "html_url": f"https://gitea.example.com/o/r/actions/runs/1/jobs/{job_id}"}


def run(status="completed", conclusion="success", run_id=1):
    return {"id": run_id, "status": status, "conclusion": conclusion, "head_sha": "abc123"}


class FakeApi:
    def __init__(self, current, jobs, logs=None, artifacts=None, runners=None):
        self.current, self.jobs = current, jobs
        self.logs, self.artifacts, self.runners = logs or {}, artifacts or [], runners
        self.calls = []
        self.token = TOKEN

    def get(self, path, raw=False):
        self.calls.append(("GET", path))
        if path.endswith("/actions/runs?limit=50"):
            return {"workflow_runs": [self.current]}
        if path.endswith("/jobs"):
            return {"jobs": self.jobs}
        if "/jobs/" in path and path.endswith("/logs"):
            return self.logs[int(path.split("/jobs/")[1].split("/")[0])].encode()
        if path.endswith("/artifacts"):
            return {"artifacts": self.artifacts}
        if "/artifacts/" in path and path.endswith("/zip"):
            return b"PK\x03\x04zip-bytes"
        if path.endswith("/runners"):
            if self.runners is None:
                raise ci.ApiError("GET /runners -> HTTP 403")
            return {"runners": self.runners}
        if "/actions/runs/" in path:
            return self.current
        raise AssertionError(path)

    def post(self, path):
        self.calls.append(("POST", path))
        return {}


class CiCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def args(self, command, **kwargs):
        base = dict(command=command, repo="o/r", run=1, sha=None, job=None, url="http://gitea.example.com",
                    token_env="GITEA_TOKEN", interval=0.01, tail=50, download=None, max=1, timeout=0.05)
        base.update(kwargs)
        return argparse.Namespace(**base)

    def call(self, command, api, dry_run=False, **kwargs):
        op = Operation(f"ci.{command}", root=self.tmp.name, task_id="T-1", dry_run=dry_run)
        with mock.patch.object(ci, "make_api", return_value=api):
            try:
                ci.handle(op, self.args(command, **kwargs))
            except Blocked:
                pass
        return op.envelope()

    def details(self, envelope):
        return " | ".join(item["detail"] for item in envelope["checks"])

    # --- status и wait ---

    def test_status_lists_jobs(self):
        api = FakeApi(run(), [job(1, "guard"), job(2, "linux", conclusion="failure"), job(3, "macos", status="queued", conclusion=None, labels=["ci-macos"])])
        envelope = self.call("status", api)
        self.assertEqual(envelope["status"], "ok")
        text = self.details(envelope)
        self.assertIn("guard: passed", text)
        self.assertIn("linux: failed", text)
        self.assertIn("macos: queued", text)

    def test_status_by_sha(self):
        api = FakeApi(run(), [job(1, "guard")])
        envelope = self.call("status", api, run=None, sha="abc123")
        self.assertEqual(envelope["status"], "ok")
        self.assertIn(("GET", "/repos/o/r/actions/runs?limit=50"), api.calls)

    def test_wait_times_out_without_failure(self):
        api = FakeApi(run(status="in_progress", conclusion=None), [job(1, "guard", status="in_progress", conclusion=None)])
        envelope = self.call("wait", api)
        self.assertEqual(envelope["status"], "timeout")
        self.assertIn("не завершён", self.details(envelope))

    def test_wait_completed_run_fails_on_failed_job(self):
        api = FakeApi(run(conclusion="failure"), [job(1, "guard"), job(2, "linux", conclusion="failure")],
                      logs={2: 'CI-REPORT {"job": "build-linux", "status": "failed", "category": "code", "error": "cargo build"}\n'})
        envelope = self.call("wait", api)
        self.assertEqual(envelope["status"], "failed")
        self.assertIn("ошибка кода", self.details(envelope))

    # --- failures и диагноз ---

    def test_failures_classifies_environment_and_saves_clean_log(self):
        log = (f"token {TOKEN}\n"
               'CI-REPORT {"job": "build-linux", "status": "failed", "category": "environment", "error": "не найден браузер"}\n')
        api = FakeApi(run(conclusion="failure"), [job(1, "guard"), job(2, "linux", conclusion="failure")], logs={2: log})
        envelope = self.call("failures", api)
        self.assertEqual(envelope["status"], "failed")
        self.assertIn("сбой стенда", self.details(envelope))
        self.assertNotIn(TOKEN, json.dumps(envelope, ensure_ascii=False))
        reference = envelope["evidence"][0]["ref"]
        saved = (Path(self.tmp.name) / reference).read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, saved)
        self.assertIn("[secret]", saved)

    def test_failures_classifies_test_failure(self):
        log = ('CI-REPORT {"job": "guard", "status": "failed", "category": "code", '
               '"error": "команда завершилась с кодом 101: cargo test --all-targets"}\n')
        api = FakeApi(run(conclusion="failure"), [job(1, "guard", conclusion="failure")], logs={1: log})
        self.assertIn("тесты не прошли", self.details(self.call("failures", api)))

    def test_failures_classifies_access_failure(self):
        log = 'CI-REPORT {"job": "guard", "status": "failed", "category": "access", "error": "HTTP 403"}\n'
        api = FakeApi(run(conclusion="failure"), [job(1, "guard", conclusion="failure")], logs={1: log})
        self.assertIn("нет доступа", self.details(self.call("failures", api)))

    def test_failures_without_report_uses_log_markers(self):
        api = FakeApi(run(conclusion="failure"), [job(1, "guard", conclusion="failure")],
                      logs={1: "error: could not compile `zephyr-core`\n"})
        self.assertIn("ошибка сборки", self.details(self.call("failures", api)))

    def test_failures_reports_none(self):
        api = FakeApi(run(), [job(1, "guard")])
        envelope = self.call("failures", api)
        self.assertEqual(envelope["status"], "ok")
        self.assertIn("проваленных заданий нет", self.details(envelope))

    def test_cancelled_jobs_are_not_failures(self):
        api = FakeApi(run(conclusion="cancelled"), [job(1, "guard"), job(2, "macos", conclusion="cancelled")])
        envelope = self.call("failures", api)
        self.assertEqual(envelope["status"], "ok")
        text = self.details(envelope)
        self.assertIn("macos: отменено", text)
        self.assertIn("есть ожидающие или отменённые", text)

    def test_queue_without_runner_is_stand_problem(self):
        api = FakeApi(run(status="in_progress", conclusion=None),
                      [job(1, "guard"), job(2, "macos", status="queued", conclusion=None, labels=["ci-macos"])],
                      runners=[{"labels": [{"name": "ci-linux"}]}])
        envelope = self.call("failures", api)
        self.assertEqual(envelope["status"], "ok")
        self.assertIn("нет раннера с меткой ci-macos", self.details(envelope))

    def test_timeout_and_cancel_are_distinguished(self):
        api = FakeApi(run(conclusion="failure"),
                      [job(1, "a", conclusion="timed_out"), job(2, "b", conclusion="cancelled")])
        text = self.details(self.call("failures", api))
        self.assertIn("таймаут", text)
        self.assertIn("отменено", text)

    # --- logs и artifacts ---

    def test_logs_tail_is_clean(self):
        api = FakeApi(run(), [job(1, "guard")], logs={1: f"line one\nAuthorization: token {TOKEN}\nlast line\n"})
        envelope = self.call("logs", api, job=1)
        self.assertEqual(envelope["status"], "ok")
        self.assertIn("last line", self.details(envelope))
        self.assertNotIn(TOKEN, json.dumps(envelope, ensure_ascii=False))

    def test_artifacts_download(self):
        api = FakeApi(run(), [job(1, "guard")],
                      artifacts=[{"id": 7, "name": "check-linux", "size_in_bytes": 10, "expires_at": "2027-01-01"}])
        target = Path(self.tmp.name) / "artifacts"
        envelope = self.call("artifacts", api, download=str(target))
        self.assertEqual(envelope["status"], "ok")
        self.assertTrue((target / "check-linux.zip").is_file())
        self.assertEqual(len(envelope["artifacts"]), 1)
        self.assertEqual(len(envelope["artifacts"][0]["sha256"]), 64)

    # --- retry ---

    def test_retry_dry_run_apply_and_limit(self):
        api = FakeApi(run(conclusion="failure"), [job(1, "guard"), job(2, "linux", conclusion="failure")])
        dry = self.call("retry", api, dry_run=True, job=2)
        self.assertEqual(dry["status"], "dry-run")
        self.assertIn("будет перезапущено", self.details(dry))
        self.assertEqual([call for call in api.calls if call[0] == "POST"], [])
        applied = self.call("retry", api, job=2)
        self.assertEqual(applied["status"], "ok")
        self.assertIn(("POST", "/repos/o/r/actions/runs/1/jobs/2/rerun"), api.calls)
        limited = self.call("retry", api, job=2)
        self.assertEqual(limited["status"], "blocked")
        self.assertEqual(limited["blockers"][0]["code"], "retry-limit")

    def test_retry_blocked_while_run_is_active(self):
        api = FakeApi(run(status="in_progress", conclusion=None), [job(2, "linux", status="in_progress", conclusion=None)])
        envelope = self.call("retry", api, job=2)
        self.assertEqual(envelope["blockers"][0]["code"], "run-active")

    def test_retry_blocked_for_passed_job(self):
        api = FakeApi(run(), [job(1, "guard")])
        envelope = self.call("retry", api, job=1)
        self.assertEqual(envelope["blockers"][0]["code"], "job-not-failed")

    # --- конфигурация ---

    def test_missing_token_blocks(self):
        op = Operation("ci.status", root=self.tmp.name, task_id="T-1")
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(Blocked):
                ci.handle(op, self.args("status"))
        self.assertEqual(op.envelope()["blockers"][0]["code"], "api")
        self.assertIn("нет токена", op.envelope()["blockers"][0]["message"])

    def test_invalid_repo_blocks(self):
        op = Operation("ci.status", root=self.tmp.name, task_id="T-1")
        for repo in ("../etc", "a/../b", ".hidden/x", "owner", "owner/name/extra"):
            op = Operation("ci.status", root=self.tmp.name, task_id="T-1")
            with self.assertRaises(Blocked):
                ci.handle(op, self.args("status", repo=repo))
            self.assertEqual(op.envelope()["blockers"][0]["code"], "repo", repo)


if __name__ == "__main__":
    unittest.main()
