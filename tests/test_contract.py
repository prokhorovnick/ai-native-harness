"""Единый контракт плана, поручения, решения и вердикта: шаблоны, текст и JSON."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "office" / "office-process" / "scripts" / "contract.py"
sys.path.insert(0, str(SCRIPT.parent))
from contract import parse_text, render_text, template, validate  # noqa: E402

TASK = {
    "id": "T-014", "route": "product", "owner": "developer", "scale": "small",
    "goal": "Неизвестный город обрабатывается корректно", "scope": ["модуль weather", "без изменения контракта API"],
    "criteria": ["Пустой и неизвестный город возвращают понятную ошибку", "Существующие тесты проходят"],
    "inputs": [{"path": "design/weather.md", "revision": "r1"}],
    "design": {"path": "design/weather.md", "revision": "r1", "author": "designer"},
    "output": "код, регрессионный тест, ссылка на MR", "stop": {"attempts": 2, "hours": 2},
    "plan": {"id": "P-014", "step": "S2"}, "panel": "available",
}
PLAN = {
    "title": "Исправить обработку неизвестного города", "route": "product", "goal": "Неизвестный город обрабатывается корректно",
    "scope": "модуль weather", "criteria": ["регрессионный тест проходит"], "stop": "2 попытки на гипотезу, 2 часа",
    "steps": [{"id": "S1", "text": "Проектирование: проверить применимость решения → результат: design/weather.md", "done": False},
              {"id": "S2", "text": "Реализация: исправить обработку → по решению: design/weather.md", "done": False},
              {"id": "S3", "text": "Приёмка: критерии по тестам", "done": False}],
    "panel": "available",
}
SOLUTION = {
    "id": "D-008", "revision": "r1", "path": "design/weather.md", "author": "designer", "scale": "small",
    "applicability": "изменение поведения одного обработчика без смены контракта",
    "staleWhen": ["изменение формата ответа", "переход на другую версию зависимости"],
    "factCheck": "сверить формат ответа в коде и тестах", "unresolved": [], "covers": ["Неизвестный город обрабатывается корректно"],
}
VERDICT = {
    "taskId": "T-014", "status": "accepted",
    "criteria": [{"criterion": "Пустой и неизвестный город возвращают понятную ошибку", "verdict": "passed", "evidence": "tests/test_service.py"},
                 {"criterion": "Существующие тесты проходят", "verdict": "passed", "evidence": "unittest: OK"}],
}


def run(*args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True, timeout=60)
    if not proc.stdout.strip():
        raise AssertionError(f"нет вывода: {proc.stderr[-500:]}")
    return proc.returncode, json.loads(proc.stdout)


def text_of(model: dict, *changes: tuple[str, str]) -> str:
    text = render_text("task", model)
    for old, new in changes:
        text = text.replace(old, new)
    return text


class ContractTest(unittest.TestCase):
    def test_text_and_json_are_one_contract(self):
        parsed = parse_text("task", render_text("task", TASK))
        self.assertEqual(validate("task", parsed), [])
        self.assertEqual(validate("task", {**TASK, "_source": "json"}), [])
        for key in ("id", "route", "owner", "scale", "goal", "scope", "criteria", "output", "stop", "plan", "panel"):
            self.assertEqual(parsed[key], TASK[key], key)
        self.assertEqual(parsed["inputs"], TASK["inputs"])
        self.assertEqual(parsed["design"], TASK["design"])
        self.assertEqual(validate("plan", parse_text("plan", render_text("plan", PLAN))), [])
        self.assertEqual(validate("plan", {**PLAN, "_source": "json"}), [])
        self.assertEqual(validate("solution", parse_text("solution", render_text("solution", SOLUTION))), [])
        self.assertEqual(validate("solution", {**SOLUTION, "_source": "json"}), [])
        task = {**TASK, "_source": "json"}
        self.assertEqual(validate("verdict", parse_text("verdict", render_text("verdict", VERDICT)), task), [])
        self.assertEqual(validate("verdict", {**VERDICT, "_source": "json"}, task), [])

    def test_templates(self):
        for kind in ("plan", "task", "solution", "verdict"):
            data = template(kind)
            self.assertEqual(data["kind"], kind)
            self.assertIn("<", data["text"])
            self.assertIsInstance(data["json"], dict)
        harness = template("task", route="harness")["json"]
        self.assertEqual((harness["basis"], "design" in harness), ("harness", False))
        research_plan = template("plan", route="research")
        self.assertEqual(research_plan["json"]["basis"], "research")
        self.assertNotIn("Проектирование", research_plan["text"])

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "task.md"
            source.write_text(render_text("task", TASK), encoding="utf-8")
            code, data = run("check", "task", "--file", str(source))
            self.assertEqual((code, data["ok"], data["source"]), (0, True, "text"))
            code, model = run("to-json", "task", "--file", str(source))
            self.assertEqual(code, 0)
            target = Path(tmp) / "task.json"
            target.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
            code, data = run("check", "task", "--json", str(target))
            self.assertEqual((code, data["ok"]), (0, True))
            self.assertEqual(data["model"]["plan"], {"id": "P-014", "step": "S2"})
            proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "to-text", "task", "--json", str(target)],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0)
            back = Path(tmp) / "back.md"
            back.write_text(proc.stdout, encoding="utf-8")
            code, data = run("check", "task", "--file", str(back))
            self.assertEqual((code, data["ok"]), (0, True))

    def test_panel_modes(self):
        self.assertEqual(validate("task", parse_text("task", text_of(TASK))), [])
        unavailable = text_of(TASK, ("План: P-014 / шаг S2", "План: нет"), ("Панель: доступна", "Панель: недоступна"))
        self.assertEqual(validate("task", parse_text("task", unavailable)), [])
        invented = text_of(TASK, ("Панель: доступна", "Панель: недоступна"))
        self.assertIn("панель недоступна: в поле «План» только «нет», без идентификатора и пояснений", validate("task", parse_text("task", invented)))
        explained = text_of(TASK, ("План: P-014 / шаг S2", "План: нет (план текстом в pm/plan.md)"), ("Панель: доступна", "Панель: недоступна"))
        self.assertIn("панель недоступна: в поле «План» только «нет», без идентификатора и пояснений", validate("task", parse_text("task", explained)))
        inline = text_of(TASK, ("Панель: доступна", "Панель: доступна. План: P-014 / шаг S2"))
        self.assertIn("поле не с начала строки: «План» — каждое поле отдельной строкой", validate("task", parse_text("task", inline)))
        placeholder = text_of(TASK, ("План: P-014 / шаг S2", "План: <plan-id>"))
        self.assertIn("нет ссылки на этап: «План: <id> / шаг <S…>»", validate("task", parse_text("task", placeholder)))
        bad_step = text_of(TASK, ("План: P-014 / шаг S2", "План: P-014 / шаг 2"))
        self.assertIn("шаг плана указан неверно: «2»", validate("task", parse_text("task", bad_step)))
        missing = text_of(TASK, ("План: P-014 / шаг S2\n", ""), ("Панель: доступна\n", ""))
        self.assertIn("не указан режим панели: «Панель: доступна» или «Панель: недоступна»", validate("task", parse_text("task", missing)))

    def test_rights_scale_and_fields(self):
        rights = text_of(TASK, ("Цель: Неизвестный город обрабатывается корректно", "Цель: Неизвестный город обрабатывается корректно\nПрава: shell"))
        self.assertIn("документ не может расширять права: «Права»", validate("task", parse_text("task", rights)))
        noted = text_of(TASK, ("- design/weather.md (r1)", "- design/weather.md (r1) — решение этапа"))
        self.assertEqual(validate("task", parse_text("task", noted)), [])
        self.assertEqual(parse_text("task", noted)["inputs"], [{"path": "design/weather.md", "revision": "r1"}])

    def test_no_inputs_marker_is_accepted(self):
        def inputs_line(line: str) -> str:
            return text_of(TASK, ("- design/weather.md (r1)", line))
        # У первого поручения входов нет: пометка означает пустой список, а не артефакт без версии.
        for line in ("- нет", "- отсутствуют", "- отсутствуют (новый продукт; профиля ещё нет)", "- не требуется"):
            text = inputs_line(line)
            self.assertEqual(validate("task", parse_text("task", text)), [], line)
            self.assertEqual(parse_text("task", text)["inputs"], [], line)
        self.assertEqual(validate("task", {**TASK, "inputs": [{"path": "отсутствуют", "revision": None}], "_source": "json"}), [])
        # настоящий артефакт без версии по-прежнему отклоняется
        self.assertIn("без версии", validate("task", parse_text("task", inputs_line("- design/weather.md")))[0])

    def test_inputs_must_be_versioned_artifacts(self):
        def inputs_line(line: str) -> str:
            return text_of(TASK, ("- design/weather.md (r1)", line))
        # Версия есть, пояснение после неё через двоеточие или тире допустимо.
        request = inputs_line("- Запрос заказчика (v1): «простейшее клиент-серверное приложение; нужны код и автотесты»")
        self.assertEqual(validate("task", parse_text("task", request)), [])
        self.assertEqual(parse_text("task", request)["inputs"], [{"path": "Запрос заказчика", "revision": "v1"}])
        no_version = inputs_line("- design/weather.md")
        self.assertIn("вход «design/weather.md» без версии: укажите версию в скобках", validate("task", parse_text("task", no_version)))
        no_version = inputs_line("- design/weather.md (актуальная)")
        self.assertIn("вход «design/weather.md» без версии: укажите версию в скобках", validate("task", parse_text("task", no_version)))
        no_version = inputs_line("- Запрос заказчика: «текст без версии»")
        self.assertIn("без версии", validate("task", parse_text("task", no_version))[0])
        self.assertEqual(validate("task", parse_text("task", inputs_line("- design/weather.md (v2)"))), [])
        allowed = text_of(TASK, ("Цель: Неизвестный город обрабатывается корректно", "Цель: Неизвестный город обрабатывается корректно\nПравило остановки: 2 попытки, 2 часа"))
        self.assertEqual(validate("task", parse_text("task", allowed)), [])
        self.assertIn("неизвестное поле «tools»", validate("task", {**TASK, "tools": ["shell"], "_source": "json"}))
        self.assertIn("неизвестный масштаб «tiny»", validate("task", {**TASK, "scale": "tiny", "_source": "json"}))
        self.assertIn("неизвестный масштаб «tiny»", validate("task", parse_text("task", text_of(TASK, ("Масштаб: small", "Масштаб: tiny")))))
        without = text_of(TASK, ("Срок и лимит: 2 попытки, 2 часа\n", ""))
        self.assertIn("нет поля «Срок и лимит»", validate("task", parse_text("task", without)))
        empty = text_of(TASK, ("Цель: Неизвестный город обрабатывается корректно", "Цель: нет"))
        self.assertIn("поле «Цель» пустое", validate("task", parse_text("task", empty)))
        secret = text_of(TASK, ("Ожидаемый результат: код, регрессионный тест, ссылка на MR", "Ожидаемый результат: token=ghp_abcdefghijklmnopqrstuvwxyz1234"))
        self.assertIn("в поручении найдено похожее на секрет значение", validate("task", parse_text("task", secret)))
        no_version = text_of(TASK, ("- design/weather.md (r1)\nРешение", "- design/weather.md\nРешение"))
        self.assertIn("вход «design/weather.md» без версии: укажите версию в скобках", validate("task", parse_text("task", no_version)))

    def test_solution_and_plan_rules(self):
        self.assertIn("нет поля «Устаревает при»", validate("solution", {**SOLUTION, "staleWhen": [], "_source": "json"}))
        self.assertIn("решение с открытыми вопросами неприменимо", validate("solution", {**SOLUTION, "unresolved": ["Какой формат?"], "_source": "json"}))
        self.assertIn("решение подписывает designer", validate("solution", {**SOLUTION, "author": "developer", "_source": "json"}))
        self.assertIn("«Версия» должна быть указана явно", validate("solution", {**SOLUTION, "revision": "без версии", "_source": "json"}))
        plan_text = render_text("plan", PLAN)
        self.assertEqual(validate("plan", parse_text("plan", plan_text)), [])
        no_ids = parse_text("plan", plan_text.replace("S1 ", "").replace("S2 ", "").replace("S3 ", ""))
        self.assertEqual(len([error for error in validate("plan", no_ids) if "шаг без идентификатора" in error]), 3)
        duplicates = parse_text("plan", plan_text.replace("- [ ] S2 ", "- [ ] S1 "))
        self.assertIn("идентификаторы шагов повторяются", validate("plan", duplicates))
        research = parse_text("plan", plan_text.replace("Маршрут: product", "Маршрут: research"))
        self.assertIn("для маршрута «research» нужно «Основание: research»", validate("plan", research))

    def test_verdict_rules(self):
        task = {**TASK, "_source": "json"}
        self.assertEqual(validate("verdict", {**VERDICT, "_source": "json"}, task), [])
        short = {**VERDICT, "criteria": VERDICT["criteria"][:1], "_source": "json"}
        self.assertIn("вердикт должен быть на каждый критерий поручения", validate("verdict", short, task))
        no_evidence = {**VERDICT, "criteria": [{**VERDICT["criteria"][0], "evidence": ""}, VERDICT["criteria"][1]], "_source": "json"}
        self.assertIn("критерий «Пустой и неизвестный город возвращают понятную ошибку» принят без доказательства",
                      validate("verdict", no_evidence, task))
        unverified = {**VERDICT, "criteria": [{**VERDICT["criteria"][0], "verdict": "unverified"}, VERDICT["criteria"][1]], "_source": "json"}
        self.assertIn("статус «accepted» при непройденном критерии", validate("verdict", unverified, task))
        self.assertEqual(validate("verdict", {**unverified, "status": "partial"}, task), [])
        self.assertIn("вердикт относится к другому поручению", validate("verdict", {**VERDICT, "taskId": "T-1", "_source": "json"}, task))
        text = parse_text("verdict", render_text("verdict", VERDICT))
        self.assertEqual(text["criteria"][0]["verdict"], "passed")
        self.assertEqual(text["criteria"][0]["evidence"], "tests/test_service.py")


if __name__ == "__main__":
    unittest.main()
