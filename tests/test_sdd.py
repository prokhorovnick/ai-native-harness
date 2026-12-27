"""Артефакты продуктового заказа: регистрация, комплектность, трассировка, переходы и восстановление."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "office" / "office-sdd" / "scripts" / "sdd.py"


def run(*args: str, cwd: Path | None = None) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, timeout=120)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise AssertionError(f"вывод не разобран: {proc.stdout[:400]} {proc.stderr[:400]}")


def checks(envelope: dict) -> dict:
    return {item["name"]: item["status"] for item in envelope["checks"]}


def details(envelope: dict) -> dict:
    return {item["name"]: item["detail"] for item in envelope["checks"]}


class SddTestCase(unittest.TestCase):
    """Общая подготовка: каталог проекта с продуктом."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def make_product(self, product_id: str = "delivery") -> Path:
        envelope = run("product", "init", "--root", str(self.root), "--id", product_id,
                       "--name", "Delivery", "--task-id", "T-01", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)
        return self.root / f"product-{product_id}"

    def make_order(self, order_id: str = "2026-12-01_ui-refactoring", scale: str = "medium",
                   order_type: str = "feature", product: str = "delivery", ui: bool = False) -> Path:
        self.make_product(product)
        args = ["order", "create", "--root", str(self.root), "--id", order_id, "--scale", scale,
                "--type", order_type, "--product", product, "--task-id", "T-01", "--apply"]
        if ui:
            args.append("--ui")
        envelope = run(*args)
        self.assertEqual(envelope["status"], "ok", envelope)
        base = "features" if order_type == "feature" else "reverse"
        return self.root / f"product-{product}" / base / order_id

    def intent(self, order: Path, **fields: str) -> None:
        path = order / "intent.md"
        text = path.read_text(encoding="utf-8")
        head, _, body = text.partition("\n---\n")
        lines = [line for line in head.splitlines() if not any(
            line.startswith(f"{key}:") for key in fields)]
        lines += [f"{key}: {value}" for key, value in fields.items()]
        path.write_text("\n".join(lines) + "\n---\n" + body, encoding="utf-8")

    def fill(self, path: Path) -> None:
        """Заполнить документ: плейсхолдеры шаблона заменяются текстом."""
        text = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"<[^>\n]{2,}>", "уточнено", text), encoding="utf-8")

    def report(self, order: Path, rows: list[tuple[str, str, str]]) -> None:
        """Отчёт заказа с вердиктами: (критерий, вердикт, доказательство).

        Ссылки на локальные файлы доказательств создаются, чтобы отчёт был проверяемым.
        """
        lines = ["# Отчёт о реализации", "", "## Реализованные требования", "",
                 "| Требование | Критерий | Задача | Вердикт | Доказательство |", "|---|---|---|---|---|"]
        for criterion, verdict, evidence in rows:
            lines.append(f"| FR-001 | {criterion} | T-001 | {verdict} | {evidence} |")
            if "/" in evidence or "." in evidence:
                target = order / evidence.split()[0]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"доказательство {criterion}\n", encoding="utf-8")
        lines += ["", "## Актуализация знаний продукта", "", "обоснование: применимых изменений нет",
                  "", "## Вердикт", "", "принято"]
        (order / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def accepted_order(self) -> Path:
        """Заказ с заполненной постановкой и отчётом, где все критерии подтверждены."""
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "evidence/two.log")])
        return order


class ProductTests(SddTestCase):

    def test_init_creates_passport_and_structure(self):
        product = self.make_product()
        self.assertTrue((product / "product.yaml").is_file())
        self.assertTrue((product / "README.md").is_file())
        for sub in ("features", "reverse", "adr", "docs"):
            self.assertTrue((product / sub).is_dir(), sub)
        envelope = run("product", "detect", "--root", str(self.root))
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(checks(envelope)["product-repository"], "ok")

    def test_init_is_idempotent(self):
        self.make_product()
        envelope = run("product", "init", "--root", str(self.root), "--id", "delivery",
                       "--name", "Delivery", "--task-id", "T-01", "--apply")
        self.assertEqual(envelope["status"], "ok")
        self.assertNotIn("created", str(envelope["changes"]))

    def test_init_rejects_bad_id(self):
        envelope = run("product", "init", "--root", str(self.root), "--id", "Продукт",
                       "--task-id", "T-01", "--apply")
        self.assertEqual(envelope["status"], "blocked")
        self.assertTrue(envelope["blockers"])

    def test_init_without_apply_changes_nothing(self):
        envelope = run("product", "init", "--root", str(self.root), "--id", "delivery", "--task-id", "T-01")
        self.assertEqual(envelope["status"], "dry-run")
        self.assertFalse((self.root / "product-delivery").exists())

    def test_doctor_reports_missing_passport(self):
        (self.root / "product-delivery").mkdir()
        envelope = run("product", "doctor", "--root", str(self.root))
        self.assertEqual(envelope["status"], "failed")
        self.assertIn("passport", checks(envelope))

    def test_doctor_passes_complete_product(self):
        self.make_product()
        envelope = run("product", "doctor", "--root", str(self.root))
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(checks(envelope)["private"], "ok")


class OrderTests(SddTestCase):

    def test_create_creates_full_kit_for_medium(self):
        order = self.make_order()
        for name in ("intent.md", "proposal.md", "specs.md", "tasks.md", "report.md"):
            self.assertTrue((order / name).is_file(), name)

    def test_create_creates_short_kit_for_small(self):
        order = self.make_order(order_id="2026-12-05_fix-order-status", scale="small")
        for name in ("intent.md", "specs.md", "report.md"):
            self.assertTrue((order / name).is_file(), name)
        self.assertFalse((order / "proposal.md").exists())
        self.assertFalse((order / "tasks.md").exists())

    def test_create_writes_frontmatter(self):
        order = self.make_order()
        text = (order / "intent.md").read_text(encoding="utf-8")
        self.assertIn("schema_version: 1", text)
        self.assertIn("id: 2026-12-01_ui-refactoring", text)
        self.assertIn("status: received", text)
        self.assertIn("scale: medium", text)

    def test_create_is_idempotent(self):
        order = self.make_order()
        before = (order / "intent.md").read_text(encoding="utf-8")
        envelope = run("order", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--scale", "medium", "--type", "feature", "--product", "delivery",
                       "--task-id", "T-01", "--apply")
        self.assertEqual(envelope["status"], "ok")
        self.assertEqual((order / "intent.md").read_text(encoding="utf-8"), before)

    def test_create_rejects_bad_id(self):
        self.make_product()
        envelope = run("order", "create", "--root", str(self.root), "--id", "2026-12-01_UI Refactoring",
                       "--product", "delivery", "--task-id", "T-01", "--apply")
        self.assertEqual(envelope["status"], "blocked")

    def test_create_without_product_is_blocked(self):
        envelope = run("order", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--task-id", "T-01", "--apply")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "product-repository-missing")

    def test_list_reports_orders(self):
        self.make_order()
        self.make_order(order_id="2026-12-05_fix-order-status", scale="small")
        envelope = run("order", "list", "--root", str(self.root), "--product", "delivery")
        self.assertEqual(envelope["status"], "ok")
        notes = [item["detail"] for item in envelope["checks"] if item["name"].startswith("order:")]
        self.assertEqual(len(notes), 2)

    def test_show_reports_missing_order(self):
        self.make_product()
        envelope = run("order", "show", "--root", str(self.root), "--id", "2026-12-01_none",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "order-missing")


class ValidateTests(SddTestCase):

    def test_validate_passes_complete_order(self):
        order = self.make_order()
        proposal = order / "proposal.md"
        proposal.write_text(proposal.read_text(encoding="utf-8")
                            .replace("### FR-001. <Название требования>",
                                     "### FR-001. Требование\n\nПользователь видит заказы."),
                            encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)

    def test_validate_reports_missing_document(self):
        order = self.make_order()
        (order / "tasks.md").unlink()
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertNotIn("document:tasks.md", checks(envelope))
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--stage", "ready")
        self.assertEqual(envelope["status"], "failed", envelope)
        self.assertEqual(checks(envelope)["document:tasks.md"], "failed")

    def test_validate_ready_gate_blocks_without_specs(self):
        order = self.make_order()
        (order / "specs.md").unlink()
        (order / "tasks.md").unlink()
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--ready")
        self.assertEqual(envelope["status"], "failed", envelope)
        self.assertEqual(checks(envelope)["ready-for-implementation"], "failed")

    def test_validate_ready_gate_passes_with_specs(self):
        self.make_order()
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--ready")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(checks(envelope)["ready-for-implementation"], "ok")

    def test_validate_requires_prototype_for_ui_order(self):
        self.make_order(ui=True)
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "failed")
        self.assertEqual(checks(envelope)["prototype"], "failed")

    def test_validate_accepts_prototype_when_present(self):
        order = self.make_order(ui=True)
        prototype = order / "prototype"
        prototype.mkdir()
        (prototype / "index.html").write_text("<!doctype html><title>p</title>", encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(checks(envelope).get("prototype"), "ok")

    def test_validate_detects_requirement_without_criteria(self):
        order = self.make_order()
        proposal = order / "proposal.md"
        text = proposal.read_text(encoding="utf-8")
        for line in ("- Критерий приёмки AC-001: <проверяемое утверждение>\n",
                     "- Критерий приёмки AC-002: <проверяемое утверждение>\n"):
            text = text.replace(line, "")
        proposal.write_text(text, encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(checks(envelope).get("criteria-cover"), "failed")

    def test_validate_accepts_requirement_with_one_criteria(self):
        order = self.make_order()
        proposal = order / "proposal.md"
        text = proposal.read_text(encoding="utf-8")
        proposal.write_text(text.replace("- Критерий приёмки AC-002: <проверяемое утверждение>\n", ""),
                            encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(checks(envelope).get("criteria-cover"), "ok")


class AdvanceTests(SddTestCase):

    def test_advance_moves_forward(self):
        order = self.make_order()
        envelope = run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--status", "clarifying", "--task-id", "T-02", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("status: clarifying", (order / "intent.md").read_text(encoding="utf-8"))

    def test_advance_rejects_illegal_transition(self):
        self.make_order()
        envelope = run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--status", "accepted", "--task-id", "T-02", "--apply")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "bad-transition")

    def test_advance_allows_back_to_design(self):
        order = self.make_order()
        run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
            "--product", "delivery", "--status", "clarifying", "--task-id", "T-02", "--apply")
        run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
            "--product", "delivery", "--status", "designing", "--task-id", "T-03", "--apply")
        envelope = run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--status", "researching", "--task-id", "T-04", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)

    def test_advance_without_apply_keeps_state(self):
        order = self.make_order()
        envelope = run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--status", "clarifying", "--task-id", "T-02")
        self.assertEqual(envelope["status"], "dry-run")
        self.assertIn("status: received", (order / "intent.md").read_text(encoding="utf-8"))


class ResumeTests(SddTestCase):

    def test_resume_reports_state_and_next_step(self):
        self.make_order()
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("received", details["declared"])
        self.assertTrue(details["actual"])

    def test_resume_finds_single_active_order_without_id(self):
        order = self.make_order()
        (order / "specs.md").write_text("# Спецификация\n", encoding="utf-8")
        envelope = run("order", "resume", "--root", str(self.root), "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("2026-12-01_ui-refactoring", details["order"])
        self.assertIn("designing", details["actual"])

    def test_resume_derives_state_from_artifacts(self):
        order = self.make_order()
        (order / "specs.md").write_text("# Спецификация\n", encoding="utf-8")
        (order / "tasks.md").write_text("# План реализации\n", encoding="utf-8")
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("ready", details["actual"])

    def test_resume_detects_accepted_order(self):
        self.accepted_order()
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("accepted", details["actual"])

    def test_resume_does_not_accept_unverified_criterion(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "UNVERIFIED", "не проверялось")])
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("verifying", details["actual"])
        self.assertIn("AC-002", details["action"])

    def test_resume_does_not_accept_failed_criterion(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "FAIL", "evidence/two.log")])
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("verifying", details["actual"])

    def test_resume_does_not_accept_verdict_without_evidence(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "")])
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("verifying", details["actual"])

    def test_resume_does_not_accept_missing_verdict(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log")])
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("verifying", details["actual"])
        self.assertIn("AC-002", details["action"])

    def test_resume_does_not_accept_report_without_declared_criteria(self):
        order = self.make_order()
        self.report(order, [("AC-001", "PASS", "evidence/one.log")])
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("verifying", details["actual"])
        self.assertIn("объявить критерии", details["action"])

    def test_resume_does_not_count_placeholder_report_as_accepted(self):
        order = self.make_order()
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertNotIn("accepted", details["actual"])

    def test_resume_detects_missing_order(self):
        self.make_product()
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_none",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "blocked")

    def test_resume_lists_missing_documents(self):
        order = self.make_order()
        (order / "report.md").unlink()
        envelope = run("order", "resume", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        details = {item["name"]: item["detail"] for item in envelope["checks"]}
        self.assertIn("report.md", details["missing"])


class ArtifactTests(SddTestCase):

    def test_artifact_create_adds_missing_document(self):
        order = self.make_order()
        (order / "tasks.md").unlink()
        envelope = run("artifact", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--name", "tasks.md", "--task-id", "T-05", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertTrue((order / "tasks.md").is_file())

    def test_artifact_create_keeps_existing_document(self):
        order = self.make_order()
        (order / "tasks.md").write_text("свой текст", encoding="utf-8")
        envelope = run("artifact", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--name", "tasks.md", "--task-id", "T-05", "--apply")
        self.assertEqual(envelope["status"], "ok")
        self.assertEqual((order / "tasks.md").read_text(encoding="utf-8"), "свой текст")

    def test_artifact_validate_reports_missing_document(self):
        self.make_order()
        envelope = run("artifact", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--name", "proposal.md")
        self.assertEqual(envelope["status"], "ok", envelope)

    def test_artifact_validate_checks_frontmatter_of_intent(self):
        order = self.make_order()
        envelope = run("artifact", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--name", "intent.md")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(checks(envelope)["frontmatter:id"], "ok")

    def test_artifact_validate_reports_missing_frontmatter(self):
        order = self.make_order()
        (order / "intent.md").write_text("без метаданных", encoding="utf-8")
        envelope = run("artifact", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--name", "intent.md")
        self.assertEqual(envelope["status"], "failed")
        self.assertEqual(checks(envelope)["frontmatter:id"], "failed")


class ReverseTests(SddTestCase):

    def test_reverse_order_lives_in_reverse_directory(self):
        order = self.make_order(order_id="2026-12-10_delivery-app", order_type="reverse")
        self.assertTrue(order.is_dir())
        self.assertIn("reverse", str(order))

    def test_reverse_order_keeps_shared_kit(self):
        order = self.make_order(order_id="2026-12-10_delivery-app", order_type="reverse")
        for name in ("intent.md", "proposal.md", "specs.md", "tasks.md", "report.md"):
            self.assertTrue((order / name).is_file(), name)


class UsageTests(SddTestCase):

    def test_unknown_operation_is_usage_error(self):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "product", "unknown"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 64)

    def test_missing_operation_is_usage_error(self):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 64)

    def test_envelope_follows_common_contract(self):
        envelope = run("order", "list", "--root", str(self.root))
        self.assertEqual(envelope["contract"], "harness-cli/1")
        for field in ("taskId", "operation", "status", "duration", "retryability", "dryRun",
                      "checks", "evidence", "artifacts", "changes", "blockers", "commands", "limits"):
            self.assertIn(field, envelope)


class PassportTests2(unittest.TestCase):
    """Паспорт продукта: только известные по факту сведения."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_passport_has_no_placeholders(self):
        envelope = run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
                      "--description", "Сервис доставки заказов", "--org", "delivery", "--task-id", "T-1", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)
        text = (self.root / "product-delivery" / "product.yaml").read_text(encoding="utf-8")
        self.assertIn("name: Delivery", text)
        self.assertIn("description: Сервис доставки заказов", text)
        self.assertIn("organization: delivery", text)
        self.assertNotIn("<за", text)
        self.assertNotIn("example", text)

    def test_passport_lists_only_product_repository(self):
        run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
            "--org", "delivery", "--task-id", "T-1", "--apply")
        text = (self.root / "product-delivery" / "product.yaml").read_text(encoding="utf-8")
        self.assertIn("name: product-delivery", text)
        self.assertNotIn("delivery-api", text)
        self.assertNotIn("delivery-web", text)

    def test_passport_takes_host_from_profile(self):
        (self.root / ".harness").mkdir()
        (self.root / ".harness" / "project.json").write_text(json.dumps({
            "product": {"id": "delivery", "name": "Delivery"},
            "hosting": {"provider": "gitea", "host": "https://gitea.example", "organization": "delivery"},
        }), encoding="utf-8")
        run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
            "--task-id", "T-1", "--apply")
        text = (self.root / "product-delivery" / "product.yaml").read_text(encoding="utf-8")
        self.assertIn("host: https://gitea.example", text)
        self.assertIn("organization: delivery", text)


class IdentifierTests(unittest.TestCase):
    """Коллизия идентификатора и выбор заказа при нескольких активных."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
            "--org", "delivery", "--task-id", "T-1", "--apply")

    def order(self, order_id: str, scale: str = "medium"):
        envelope = run("order", "create", "--root", str(self.root), "--id", order_id, "--scale", scale,
                       "--type", "feature", "--product", "delivery", "--task-id", "T-1", "--apply")
        return envelope

    def test_collision_allocates_suffix(self):
        self.order("2026-12-01_ui-refactoring")
        envelope = run("order", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--scale", "medium", "--type", "feature", "--product", "delivery", "--new",
                       "--task-id", "T-1", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("выделен", details(envelope)["identifier"])
        self.assertTrue((self.root / "product-delivery" / "features" / "2026-12-01_ui-refactoring-2").is_dir())

    def test_same_order_is_continuation(self):
        self.order("2026-12-01_ui-refactoring")
        envelope = self.order("2026-12-01_ui-refactoring")
        self.assertIn("уже зарегистрирован", details(envelope)["order"])

    def test_resume_picks_latest_of_several_active(self):
        self.order("2026-12-01_ui-refactoring")
        self.order("2026-12-05_fix-order-status", scale="small")
        envelope = run("order", "resume", "--root", str(self.root), "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("2026-12-05_fix-order-status", details(envelope)["order"])


class StageTests(unittest.TestCase):
    """Комплект проверяется по этапу: будущие документы не требуются."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
            "--org", "delivery", "--task-id", "T-1", "--apply")
        run("order", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring", "--scale", "medium",
            "--type", "feature", "--product", "delivery", "--task-id", "T-1", "--apply")

    def test_missing_proposal_blocks_designing_stage(self):
        order = self.root / "product-delivery" / "features" / "2026-12-01_ui-refactoring"
        (order / "proposal.md").unlink()
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--stage", "designing")
        self.assertEqual(envelope["status"], "failed", envelope)
        self.assertEqual(checks(envelope)["document:proposal.md"], "failed")

    def test_later_documents_are_reported_as_info(self):
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("появятся на своём этапе", details(envelope)["later-documents"])

    def test_small_order_can_be_extended(self):
        envelope = run("order", "create", "--root", str(self.root), "--id", "2026-12-05_small", "--scale", "small",
                       "--type", "feature", "--product", "delivery", "--task-id", "T-1", "--apply")
        self.assertEqual(envelope["status"], "ok", envelope)
        for name in ("proposal.md", "tasks.md"):
            envelope = run("artifact", "create", "--root", str(self.root), "--id", "2026-12-05_small",
                           "--product", "delivery", "--name", name, "--task-id", "T-1", "--apply")
            self.assertEqual(envelope["status"], "ok", envelope)


class PrototypeAccessibilityTests(unittest.TestCase):
    """Прототип обязан учитывать доступность: фокус и reduced motion."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
            "--org", "delivery", "--task-id", "T-1", "--apply")
        run("order", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring", "--scale", "medium",
            "--type", "feature", "--product", "delivery", "--ui", "--task-id", "T-1", "--apply")
        self.order = self.root / "product-delivery" / "features" / "2026-12-01_ui-refactoring"

    def test_prototype_without_accessibility_markers_fails(self):
        (self.order / "prototype").mkdir()
        (self.order / "prototype" / "index.html").write_text("<html><body>экран</body></html>", encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "failed", envelope)
        self.assertEqual(checks(envelope)["prototype-accessibility"], "failed")

    def test_prototype_with_markers_passes(self):
        (self.order / "prototype").mkdir()
        (self.order / "prototype" / "index.html").write_text(
            "<style>:focus{outline:2px solid}@media (prefers-reduced-motion:reduce){*{transition:none}}</style>",
            encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(checks(envelope)["prototype-accessibility"], "ok")


class RegistrationTests(unittest.TestCase):
    """R18: структура, созданная в обход инструмента, обнаруживается на проверке."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        run("product", "init", "--root", str(self.root), "--id", "delivery", "--name", "Delivery",
            "--org", "delivery", "--task-id", "T-1", "--apply")
        run("order", "create", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring", "--scale", "medium",
            "--type", "feature", "--product", "delivery", "--task-id", "T-1", "--apply")
        self.order = self.root / "product-delivery" / "features" / "2026-12-01_ui-refactoring"

    def test_registered_order_passes(self):
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(checks(envelope)["registered"], "ok")
        self.assertEqual(checks(envelope)["unexpected-artifacts"], "ok")

    def test_manual_structure_is_detected(self):
        (self.order / "plan.md").write_text("# План\n", encoding="utf-8")
        (self.order / "assignments").mkdir()
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "failed", envelope)
        self.assertEqual(checks(envelope)["unexpected-artifacts"], "failed")
        self.assertIn("plan.md", details(envelope)["unexpected-artifacts"])
        self.assertIn("assignments/", details(envelope)["unexpected-artifacts"])

    def test_order_without_metadata_is_detected(self):
        (self.order / "intent.md").write_text("# Заказ\n\nТекст без метаданных.\n", encoding="utf-8")
        envelope = run("order", "validate", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "failed", envelope)
        self.assertEqual(checks(envelope)["registered"], "failed")


class AcceptanceTests(SddTestCase):
    """Приёмка заказа: критерий подтверждён только вердиктом PASS с доказательством."""

    def verifying_order(self, order_id: str = "2026-12-01_ui-refactoring", scale: str = "medium") -> Path:
        order = self.make_order(order_id=order_id, scale=scale)
        if (order / "proposal.md").is_file():
            self.fill(order / "proposal.md")
        else:
            self.fill(order / "specs.md")
        self.intent(order, status="verifying")
        return order

    def advance(self, order_id: str, status: str) -> dict:
        return run("order", "advance", "--root", str(self.root), "--id", order_id, "--product", "delivery",
                   "--status", status, "--task-id", "T-09", "--apply")

    def test_advance_blocks_acceptance_with_unverified_criterion(self):
        order = self.verifying_order()
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "UNVERIFIED", "не проверялось")])
        envelope = self.advance("2026-12-01_ui-refactoring", "accepted")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "acceptance-incomplete")
        self.assertEqual(checks(envelope)["acceptance"], "failed")
        self.assertIn("status: verifying", (order / "intent.md").read_text(encoding="utf-8"))

    def test_advance_blocks_acceptance_without_declared_criteria(self):
        order = self.make_order()
        self.intent(order, status="verifying")
        self.report(order, [("AC-001", "PASS", "evidence/one.log")])
        envelope = self.advance("2026-12-01_ui-refactoring", "accepted")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "acceptance-incomplete")

    def test_advance_accepts_when_every_criterion_is_confirmed(self):
        order = self.verifying_order()
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "evidence/two.log")])
        envelope = self.advance("2026-12-01_ui-refactoring", "accepted")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("status: accepted", (order / "intent.md").read_text(encoding="utf-8"))

    def test_remaining_lists_open_criteria(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "UNVERIFIED", "не проверялось")])
        envelope = run("order", "remaining", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertEqual(details(envelope)["criteria"], "объявлено: 2, подтверждено: 1")
        self.assertEqual(checks(envelope)["criterion:AC-002"], "blocked")
        self.assertEqual(details(envelope)["finish"], "нет")

    def test_remaining_reports_finish_when_everything_is_confirmed(self):
        self.accepted_order()
        envelope = run("order", "remaining", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(details(envelope)["finish"], "да")

    def test_next_proposes_verification_of_open_criteria(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log")])
        envelope = run("order", "next", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("AC-002", details(envelope)["next-defined"])
        self.assertEqual(details(envelope)["owner"], "developer")

    def test_next_proposes_acceptance_when_everything_is_confirmed(self):
        self.accepted_order()
        envelope = run("order", "next", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertIn("заказ принят", details(envelope)["next-defined"])

    def test_can_accept_blocks_on_open_criteria(self):
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "FAIL", "evidence/two.log")])
        envelope = run("order", "can-accept", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "acceptance-incomplete")
        self.assertEqual(checks(envelope)["criteria-confirmed"], "failed")

    def test_can_accept_passes_for_confirmed_order(self):
        self.accepted_order()
        envelope = run("order", "can-accept", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)

    def test_small_order_takes_criteria_from_specs(self):
        order = self.verifying_order(order_id="2026-12-05_fix-order-status", scale="small")
        self.report(order, [("AC-001", "PASS", "evidence/one.log")])
        envelope = run("order", "can-accept", "--root", str(self.root), "--id", "2026-12-05_fix-order-status",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)
        self.assertIn("status: verifying", (order / "intent.md").read_text(encoding="utf-8"))


class StrictAcceptanceTests(SddTestCase):
    """Единые правила приёмки: доказательства, противоречия и незаполненные документы."""

    def prepared(self) -> Path:
        order = self.make_order()
        self.fill(order / "proposal.md")
        self.intent(order, status="verifying")
        return order

    def can_accept(self, order_id: str = "2026-12-01_ui-refactoring") -> dict:
        return run("order", "can-accept", "--root", str(self.root), "--id", order_id, "--product", "delivery")

    def test_conflicting_verdicts_block_acceptance(self):
        order = self.prepared()
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "evidence/two.log")])
        text = (order / "report.md").read_text(encoding="utf-8")
        (order / "report.md").write_text(
            text + "| FR-001 | AC-002 | T-001 | FAIL | evidence/two.log |\n", encoding="utf-8")
        envelope = self.can_accept()
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("противоречивые вердикты AC-002", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_dash_is_not_evidence(self):
        order = self.prepared()
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "—")])
        envelope = self.can_accept()
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("PASS без доказательства", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_missing_evidence_file_blocks_acceptance(self):
        order = self.prepared()
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "evidence/two.log")])
        (order / "evidence" / "two.log").unlink()
        envelope = self.can_accept()
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("файл доказательства не найден", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_criteria_in_unfilled_document_block_acceptance(self):
        order = self.prepared()
        text = (order / "proposal.md").read_text(encoding="utf-8")
        (order / "proposal.md").write_text(text + "\n- Критерий приёмки AC-003: <не заполнено>\n", encoding="utf-8")
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "evidence/two.log")])
        envelope = self.can_accept()
        self.assertEqual(envelope["status"], "blocked")
        self.assertIn("незаполненных документах", json.dumps(envelope["checks"], ensure_ascii=False))

    def test_advance_blocks_acceptance_with_conflicting_verdicts(self):
        order = self.prepared()
        self.report(order, [("AC-001", "PASS", "evidence/one.log"), ("AC-002", "PASS", "evidence/two.log")])
        text = (order / "report.md").read_text(encoding="utf-8")
        (order / "report.md").write_text(
            text + "| FR-001 | AC-001 | T-001 | FAIL | evidence/one.log |\n", encoding="utf-8")
        envelope = run("order", "advance", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery", "--status", "accepted", "--task-id", "T-09", "--apply")
        self.assertEqual(envelope["status"], "blocked")
        self.assertEqual(envelope["blockers"][0]["code"], "acceptance-incomplete")

    def test_blockers_lists_open_criteria_and_documents(self):
        order = self.prepared()
        (order / "tasks.md").unlink()
        self.report(order, [("AC-001", "PASS", "evidence/one.log")])
        envelope = run("order", "blockers", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "failed")
        detail = json.dumps(envelope["checks"], ensure_ascii=False)
        self.assertIn("нет документа tasks.md", detail)
        self.assertIn("открыт критерий AC-002", detail)

    def test_blockers_reports_clean_order(self):
        order = self.accepted_order()
        self.intent(order, status="accepted")
        envelope = run("order", "blockers", "--root", str(self.root), "--id", "2026-12-01_ui-refactoring",
                       "--product", "delivery")
        self.assertEqual(envelope["status"], "ok", envelope)


if __name__ == "__main__":
    unittest.main()
