"""Скрипт реестров исследования: связность, покрытие, очередь, пакет передачи."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("reverse_validate", ROOT / "skills" / "reverse" / "reverse-registries" / "scripts" / "validate.py")
validate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate)

PLAIN = "| ID | Название | Источник | Граница | Неизвестно |\n|---|---|---|---|---|\n"
STATUS = "| ID | Название | Источник | Граница | Неизвестно | Статус |\n|---|---|---|---|---|---|\n"
CALLERS = "| ID | Название | Источник | Граница | Неизвестно | Статус | Вызывающие |\n|---|---|---|---|---|---|---|\n"
USES = "| ID | Название | Источник | Граница | Неизвестно | Статус | Обработчики |\n|---|---|---|---|---|---|---|\n"
EVIDENCE = "| ID | Что | Источник | Тип доказательства | Граница | Ограничения |\n|---|---|---|---|---|---|\n"
HEADER = PLAIN


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def registry(root: Path, name: str, rows: list[str], header: str = HEADER) -> None:
    write(root / "registries" / f"{name}.md", header + "".join(row + "\n" for row in rows))


def full_research(root: Path) -> None:
    registry(root, "surfaces", ["| S-001 | Главное окно | ev_1 | — | — |"])
    registry(root, "elements", ["| E-0001 | Кнопка входа | ev_1 | — | — |"])
    registry(root, "handlers", ["| H-0001 | Вход | ev_1 | — | — |"])
    registry(root, "functions", ["| F-00001 | login | ev_1 | — | — | описана |"], STATUS)
    registry(root, "use-cases", ["| UC-001 | Вход | ev_1 | — | — | готово | H-0001 |"], USES)
    registry(root, "evidence", ["| EV-00001 | Снимок | файл | статическое | — | — |"], EVIDENCE)


class CheckTest(unittest.TestCase):
    def test_consistent_registries_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            self.assertEqual(validate.check(root), [])

    def test_broken_reference_and_duplicate_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "functions", ["| F-00001 | login | ev_1 | — | — | описана | — |",
                                         "| F-00001 | login | ev_1 | — | — | описана | — |",
                                         "| F-00002 | join | ev_1 | — | — | описана | H-9999 |"], CALLERS)
            errors = validate.check(root)
            self.assertTrue(any("повторяется" in item for item in errors), errors)
            self.assertTrue(any("H-9999" in item for item in errors), errors)

    def test_unknown_without_boundary_and_uncovered_handler(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "handlers", ["| H-0001 | Вход | ev_1 | — | — |", "| H-0002 | Выход | ev_1 | | неизв. |"])
            errors = validate.check(root)
            self.assertTrue(any("без границы поиска" in item for item in errors), errors)
            self.assertTrue(any("H-0002 не покрыт" in item for item in errors), errors)

    def test_wrong_id_format_and_status_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "functions", ["| F-1 | login | ev_1 | — | — | сделано |"], STATUS)
            errors = validate.check(root)
            self.assertTrue(any("не по формату" in item for item in errors), errors)
            self.assertTrue(any("статус не из перечня" in item for item in errors), errors)


class CoverageTest(unittest.TestCase):
    def test_coverage_counts_unknown_and_queue_as_not_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "functions", ["| F-00001 | a | ev_1 | — | — | описана |",
                                         "| F-00002 | b | ev_1 | — | — | в очереди |",
                                         "| F-00003 | c | ev_1 | — | — | неизвестна |",
                                         "| F-00004 | d | ev_1 | — | — | описана |"], STATUS)
            report = validate.coverage(root, 0.95, 0.05)
            item = report["registries"]["functions"]
            self.assertEqual((item["total"], item["covered"], item["unknown"]), (4, 2, 2))
            self.assertFalse(item["passes"])
            self.assertFalse(report["ok"])

    def test_coverage_passes_for_complete_registries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            report = validate.coverage(root, 0.95, 0.05)
            self.assertTrue(report["ok"], report)


class QueueTest(unittest.TestCase):
    def args(self, action: str, **kwargs):
        import argparse
        base = dict(action=action, id=None, depends=None, owner=None, state=None, reason=None,
                    lease_minutes=60, max_parallel=None, max_attempts=3, now="2026-12-26T10:00:00Z")
        base.update(kwargs)
        return argparse.Namespace(**base)

    def test_dependencies_parallel_limit_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            validate.queue_command(root, self.args("add", id="P-01"))
            validate.queue_command(root, self.args("add", id="P-02", depends="P-01"))
            validate.queue_command(root, self.args("add", id="P-03"))
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-a", max_parallel=1)), 0)
            # P-02 ждёт P-01, а лимит параллельности исчерпан: доступной задачи нет
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b", max_parallel=1)), 3)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b", max_parallel=2)), 0)  # берёт P-03
            self.assertEqual(validate.queue_command(root, self.args("release", id="P-01", owner="ses-b")), 2)  # чужая задача
            self.assertEqual(validate.queue_command(root, self.args("done", id="P-01", owner="ses-a")), 0)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b", max_parallel=2)), 0)  # теперь P-02
            tasks = {task["id"]: task for task in validate.load_queue(root)}
            self.assertEqual(tasks["P-02"]["owner"], "ses-b")
            self.assertEqual(tasks["P-03"]["state"], "running")

    def test_expired_lease_returns_task_and_attempts_are_limited(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            validate.queue_command(root, self.args("add", id="P-01", max_attempts=1))
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-a")), 0)
            later = self.args("take", owner="ses-b")
            later.now = "2026-12-26T12:00:00Z"
            self.assertEqual(validate.queue_command(root, later), 3)  # аренда истекла, но попытки исчерпаны
            task = validate.load_queue(root)[0]
            self.assertEqual(task["state"], "failed")
            self.assertEqual(task["stale"], 1)


class HandoffTest(unittest.TestCase):
    def build(self, root: Path) -> None:
        package = root / "handoff"
        for name in ("README.md", "traceability.md", "gaps.md"):
            write(package / name, "# ok\n")
        for section in validate.HANDOFF_SECTIONS:
            write(package / section / "content.md", "# ok\n")
        write(package / "traceability.md",
              "| ID | Требование | Источник | Статус |\n|---|---|---|---|\n| REQ-01 | Вход | UC-001 | подтверждено |\n")

    def test_complete_package_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root)
            self.assertEqual(validate.handoff(root), [])

    def test_forbidden_materials_and_missing_sections_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root)
            write(root / "handoff" / "ui" / "logo.png", "binary")
            write(root / "handoff" / "functional" / "content.md", "псевдокод: sub_140012a0(0x7ff7a1b2c3)\n")
            (root / "handoff" / "fixtures" / "content.md").unlink()
            errors = validate.handoff(root)
            self.assertTrue(any("ресурс оригинала" in item for item in errors), errors)
            self.assertTrue(any("декомпиляции" in item for item in errors), errors)
            self.assertTrue(any("fixtures" in item for item in errors), errors)


if __name__ == "__main__":
    unittest.main()
