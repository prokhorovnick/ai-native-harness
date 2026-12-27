"""Реестры исследования, покрытие, очередь заданий и пакет передачи."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "reverse" / "reverse-registries" / "scripts" / "validate.py"
_spec = importlib.util.spec_from_file_location("reverse_validate", SCRIPT)
validate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate)

SPECIAL = {
    "functions": {"Статус": "описана"},
    "use-cases": {"Статус": "готово", "Обработчики": "H-0001"},
    "nfr": {"Статус": "выполнено"},
    "evidence": {"Тип доказательства": "статическое"},
    "unknowns": {"Статус": "закрыт", "Чем закрыть": "EV-00001"},
    "elements": {"Обработчик": "H-0001"},
}


def row_for(name: str, ident: str) -> str:
    columns = ["ID"] + sorted(validate.REQUIRED_COLUMNS[name]) + ["Источник", "Неизвестно"]
    if name == "unknowns":
        columns.append("Чем закрыть")
    values = []
    for column in columns:
        if column == "ID":
            values.append(ident)
        elif column == "Источник":
            values.append("EV-00001")
        elif column == "Неизвестно":
            values.append("—")
        else:
            values.append(SPECIAL.get(name, {}).get(column, "значение"))
    return "| " + " | ".join(values) + " |"


def registry(root: Path, name: str, rows: list[str]) -> None:
    columns = ["ID"] + sorted(validate.REQUIRED_COLUMNS[name]) + ["Источник", "Неизвестно"]
    if name == "unknowns":
        columns.append("Чем закрыть")
    path = root / "registries" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("| " + " | ".join(columns) + " |\n|" + "---|" * len(columns) + "\n" + "".join(row + "\n" for row in rows), encoding="utf-8")


def full_research(root: Path, profile: str = "L5") -> None:
    for name in validate.required_registries(profile):
        prefix, digits = validate.REGISTRIES[name]
        registry(root, name, [row_for(name, f"{prefix}-{'1'.zfill(digits)}")])


def run(*args: str) -> tuple[int, dict]:
    process = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    return process.returncode, json.loads(process.stdout)


class FalsePositiveTest(unittest.TestCase):
    """Проверки, которые раньше принимали пустое и несвязанное исследование."""

    def test_empty_registries_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "registries").mkdir()
            for command in ("check", "coverage"):
                code, report = run(command, str(root))
                self.assertEqual(code, 1, command)
                self.assertFalse(report["ok"], command)
            code, report = run("check", str(root))
            self.assertTrue(any("нет каталога реестров" in item or "нет обязательного реестра" in item for item in report["errors"]), report)

    def test_dangling_references_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "registries").mkdir()
            (root / "registries" / "modules.md").write_text(
                "| ID | Название | Тип | Путь в поставке | Назначение | Источник | Неизвестно |\n|---|---|---|---|---|---|---|\n"
                "| MOD-001 | Главный модуль | исполняемый файл | app.exe | ядро | EV-99999 | — |\n"
                "| MOD-002 | Модуль | библиотека | lib.dll | связь | EV-99999 | — |\n",
                encoding="utf-8",
            )
            for command in ("check", "coverage"):
                code, report = run(command, str(root))
                self.assertEqual(code, 1, command)
            code, report = run("check", str(root))
            self.assertTrue(any("нет обязательного реестра evidence" in item for item in report["errors"]), report)
            self.assertTrue(any("источник не разрешается" in item for item in report["errors"]), report)

    def test_reference_to_missing_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "modules", [row_for("modules", "MOD-001").replace("| значение |", "| значение | S-999 |", 1)])
            errors = validate.check(root)
            self.assertTrue(any("S-999" in item for item in errors), errors)

    def test_incomplete_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root, "L1")
            errors = validate.check(root, "L5")
            self.assertTrue(any("нет обязательного реестра functions" in item for item in errors), errors)
            self.assertEqual(validate.check(root, "L1"), [])

    def test_empty_row_and_question_mark_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "modules", ["| MOD-001 | | | | | | — |", row_for("modules", "MOD-002").replace("| значение |", "| ? |", 1)])
            errors = validate.check(root)
            self.assertTrue(any("пустая строка" in item for item in errors), errors)
            self.assertTrue(any("знаком вопроса" in item for item in errors), errors)

    def test_missing_column_and_unresolvable_source_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            (root / "registries" / "functions.md").write_text("| ID | Имя и адрес | Статус | Источник | Неизвестно |\n|---|---|---|---|---|\n| F-00001 | f | описана | EV-00001 | — |\n", encoding="utf-8")
            registry(root, "modules", [row_for("modules", "MOD-001").replace("EV-00001", "файл-без-пути")])
            errors = validate.check(root)
            self.assertTrue(any("нет обязательных колонок" in item for item in errors), errors)
            self.assertTrue(any("источник не разрешается" in item for item in errors), errors)

    def test_external_source_prefix_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "modules", [row_for("modules", "MOD-001").replace("EV-00001", "хранилище:research/evidence/dump.txt")])
            self.assertEqual(validate.check(root, "L5", ("хранилище:",)), [])


class CoverageTest(unittest.TestCase):
    def test_complete_research_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            self.assertEqual(validate.check(root), [])
            report = validate.coverage(root, 0.95, 0.05)
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["open_unknowns"], [])

    def test_unknown_and_queue_count_as_not_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "functions", [
                row_for("functions", "F-00001"),
                row_for("functions", "F-00002").replace("описана", "в очереди"),
                row_for("functions", "F-00003").replace("описана", "неизвестна"),
                row_for("functions", "F-00004"),
            ])
            report = validate.coverage(root, 0.95, 0.05)
            item = report["registries"]["functions"]
            self.assertEqual((item["total"], item["covered"], item["unknown"]), (4, 2, 2))
            self.assertFalse(item["passes"])
            self.assertFalse(report["ok"])

    def test_open_unknown_blocks_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "unknowns", [row_for("unknowns", "U-001").replace("закрыт", "открыт")])
            report = validate.coverage(root, 0.95, 0.05)
            self.assertEqual(report["open_unknowns"], ["U-001"])
            self.assertFalse(report["ok"])

    def test_closed_unknown_without_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "unknowns", [row_for("unknowns", "U-001").replace("| EV-00001 | — |", "| EV-00001 | — | — |")])
            errors = validate.check(root)
            self.assertTrue(any("без источника закрытия" in item for item in errors), errors)

    def test_uncovered_handler_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "handlers", [row_for("handlers", "H-0001"), row_for("handlers", "H-0002")])
            errors = validate.check(root)
            self.assertTrue(any("H-0002 не покрыт" in item for item in errors), errors)

    def test_coverage_fails_when_check_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_research(root)
            registry(root, "modules", [row_for("modules", "MOD-001"), row_for("modules", "MOD-001")])
            report = validate.coverage(root, 0.95, 0.05)
            self.assertFalse(report["ok"])
            self.assertTrue(any("повторяется" in item for item in report["errors"]), report)


class QueueTest(unittest.TestCase):
    def args(self, action: str, **kwargs):
        import argparse
        base = dict(action=action, id=None, depends=None, owner=None, state=None, reason=None, lease_minutes=60,
                    max_parallel=None, max_heavy=None, heavy=False, max_attempts=3, now="2026-12-26T10:00:00Z")
        base.update(kwargs)
        return argparse.Namespace(**base)

    def test_dependencies_limits_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            validate.queue_command(root, self.args("add", id="P-01"))
            validate.queue_command(root, self.args("add", id="P-02", depends="P-01"))
            validate.queue_command(root, self.args("add", id="P-03"))
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-a", max_parallel=1)), 0)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b", max_parallel=1)), 3)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b", max_parallel=2)), 0)
            self.assertEqual(validate.queue_command(root, self.args("release", id="P-01", owner="ses-b")), 2)
            self.assertEqual(validate.queue_command(root, self.args("renew", id="P-01", owner="ses-a")), 0)
            self.assertEqual(validate.queue_command(root, self.args("done", id="P-01", owner="ses-a")), 0)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b", max_parallel=2)), 0)
            tasks = {task["id"]: task for task in validate.load_queue(root)}
            self.assertEqual(tasks["P-02"]["owner"], "ses-b")
            self.assertEqual(tasks["P-03"]["state"], "running")

    def test_expired_owner_cannot_close_and_attempts_are_limited(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            validate.queue_command(root, self.args("add", id="P-01", max_attempts=1))
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-a")), 0)
            later = self.args("done", id="P-01", owner="ses-a")
            later.now = "2026-12-26T12:00:00Z"
            self.assertEqual(validate.queue_command(root, later), 2)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="ses-b")), 3)
            task = validate.load_queue(root)[0]
            self.assertEqual((task["state"], task["stale"]), ("failed", 1))

    def test_cycle_and_heavy_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            validate.queue_command(root, self.args("add", id="P-01", depends="P-02"))
            self.assertEqual(validate.queue_command(root, self.args("add", id="P-02", depends="P-01")), 2)
            validate.queue_command(root, self.args("add", id="P-10", heavy=True))
            validate.queue_command(root, self.args("add", id="P-11", heavy=True))
            self.assertEqual(validate.queue_command(root, self.args("take", owner="a", heavy=True, max_heavy=1)), 0)
            self.assertEqual(validate.queue_command(root, self.args("take", owner="b", heavy=True, max_heavy=1)), 3)

    def test_parallel_processes_never_share_a_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            validate.queue_command(root, self.args("add", id="P-01"))
            command = [sys.executable, str(SCRIPT), "queue", str(root), "take", "--owner"]
            first = subprocess.Popen(command + ["ses-a"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            second = subprocess.Popen(command + ["ses-b"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            codes = sorted([first.wait(timeout=60), second.wait(timeout=60)])
            self.assertEqual(codes, [0, 3])
            task = validate.load_queue(root)[0]
            self.assertEqual(task["state"], "running")
            self.assertIn(task["owner"], {"ses-a", "ses-b"})

    def test_queue_file_stays_valid_after_concurrent_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index in range(20):
                validate.queue_command(root, self.args("add", id=f"P-{index:02d}"))
            processes = [subprocess.Popen([sys.executable, str(SCRIPT), "queue", str(root), "take", "--owner", f"ses-{index}", "--max-parallel", "20"],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for index in range(6)]
            for process in processes:
                process.wait(timeout=60)
            tasks = validate.load_queue(root)
            self.assertEqual(len(tasks), 20)
            owners = [task["owner"] for task in tasks if task["state"] == "running"]
            self.assertEqual(len(owners), len(set(owners)))
            self.assertLessEqual(len(owners), 6)


class HandoffTest(unittest.TestCase):
    TEXT = ("Описание раздела пакета передачи: требования, наблюдаемое поведение и ожидаемые результаты, "
            "достаточные для проектирования и реализации без доступа к материалам оригинала. ")

    def build(self, root: Path) -> None:
        package = root / "handoff"
        for section in validate.HANDOFF_SECTIONS:
            (package / section).mkdir(parents=True, exist_ok=True)
            (package / section / "content.md").write_text("# Раздел\n\n" + self.TEXT, encoding="utf-8")
        (package / "fixtures" / "sample.json").write_text('{"kind": "ack"}', encoding="utf-8")
        (package / "README.md").write_text("# Пакет\n\n" + self.TEXT, encoding="utf-8")
        (package / "gaps.md").write_text("# Пробелы\n\n- Не изучено: X.\n", encoding="utf-8")
        (package / "independent-review.md").write_text("# Независимое чтение\n\nЧитал проектировщик без доступа к лаборатории. " + self.TEXT + "\n\n## Пробелы\n\n- Нет сведений о Y.\n", encoding="utf-8")
        (package / "functional" / "requirements.md").write_text("# Требования\n\n" + self.TEXT + "\n| ID | Требование |\n|---|---|\n| FR-01 | Вход |\n| FR-02 | Звонок |\n", encoding="utf-8")
        (package / "traceability.md").write_text(
            "# Трассировка\n\n" + self.TEXT + "\n| ID | Требование | Источник | Статус |\n|---|---|---|---|\n"
            "| REQ-01 | Вход | FR-01 | подтверждено |\n| REQ-02 | Звонок | FR-02 | выведено |\n",
            encoding="utf-8",
        )

    def test_complete_package_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root)
            self.assertEqual(validate.handoff(root), [])

    def test_leaks_and_gaps_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root)
            package = root / "handoff"
            (package / "ui" / "logo.png").write_bytes(b"\x89PNG")
            (package / "functional" / "content.md").write_text("# Раздел\n\nпсевдокод: sub_140012a0(0x7ff7a1b2c3)\n", encoding="utf-8")
            (package / "behavior" / "content.md").write_text("# Раздел\n\nСм. [внешнее](https://example.com/x) и [своё](missing.md). TODO\n", encoding="utf-8")
            (package / "data" / "link.md").symlink_to(package / "README.md")
            (package / "independent-review.md").unlink()
            (package / "traceability.md").write_text(
                "# Трассировка\n\n" + self.TEXT + "\n| ID | Требование | Источник | Статус |\n|---|---|---|---|\n| REQ-01 | Вход | FR-01 | подтверждено |\n",
                encoding="utf-8",
            )
            errors = validate.handoff(root)
            for marker in ("двоичный", "декомпиляции", "внешняя ссылка", "не разрешается", "символическая ссылка", "independent-review.md", "FR-02"):
                self.assertTrue(any(marker in item for item in errors), (marker, errors))


if __name__ == "__main__":
    unittest.main()
