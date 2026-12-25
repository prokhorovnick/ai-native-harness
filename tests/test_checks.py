"""Проверка чекеров плана и поручения на фикстурах."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "office" / "office-process" / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_task = load("check_task")
check_plan = load("check_plan")

GOOD_TASK = """# Перезагрузить стенд
ID: T-01
Маршрут: infra
Исполнитель: developer
Цель: вернуть стенд в рабочее состояние
Границы: только vm-1, без изменения конфигурации
Критерии приёмки:
- Служба отвечает на health-check
Входы:
- Профиль стенда (v1)
Решение designer: design/reboot-vm1.md (v2)
Ожидаемый результат: отчёт с выводом проверки
Срок и лимит: 2 попытки, 2 часа
План: P-01 / шаг S2
Панель: доступна
"""

GOOD_PLAN = """# Задача
Маршрут: product
Цель: показывать погоду по выбранному городу
Границы: один экран, один сервис
Критерии приёмки: сценарий выбора города проходит
Правило остановки: 2 попытки на гипотезу, 2 часа
## Steps
- [ ] S1 Проектирование: решение по компонентам → результат: design/solution.md
- [ ] S2 Реализация: сервис и экран → по решению: design/solution.md
"""


class TaskChecks(unittest.TestCase):
    def test_good_task_passes(self):
        self.assertEqual(check_task.check(GOOD_TASK), [])

    def test_missing_fields(self):
        errors = check_task.check(GOOD_TASK.replace("Срок и лимит: 2 попытки, 2 часа\n", ""))
        self.assertIn("нет поля «Срок и лимит»", errors)

    def test_empty_field_is_error(self):
        errors = check_task.check(GOOD_TASK.replace("Цель: вернуть стенд в рабочее состояние", "Цель: нет"))
        self.assertIn("поле «Цель» пустое", errors)

    def test_developer_without_design_is_error(self):
        errors = check_task.check(GOOD_TASK.replace("Решение designer: design/reboot-vm1.md (v2)\n", ""))
        self.assertIn("для реализации product/infra нужно поле «Решение designer»", errors)

    def test_trivial_flag_does_not_replace_design(self):
        text = GOOD_TASK.replace("Решение designer: design/reboot-vm1.md (v2)", "Решение designer: нет\nТривиально: да")
        self.assertIn("для реализации product/infra нужно поле «Решение designer»", check_task.check(text))

    def test_design_needs_file_and_version(self):
        text = GOOD_TASK.replace("design/reboot-vm1.md (v2)", "перезагрузка")
        errors = check_task.check(text)
        self.assertIn("«Решение designer» должно ссылаться на файл артефакта", errors)
        text = GOOD_TASK.replace("(v2)", "(без версии)")
        self.assertIn("«Решение designer» должно указывать версию артефакта", check_task.check(text))

    def test_unknown_route_and_owner(self):
        errors = check_task.check(GOOD_TASK.replace("Маршрут: infra", "Маршрут: ops").replace("Исполнитель: developer", "Исполнитель: architect"))
        self.assertIn("неизвестный маршрут «ops»", errors)
        self.assertIn("неизвестный исполнитель «architect»", errors)

    def test_criteria_must_be_list(self):
        text = GOOD_TASK.replace("Критерии приёмки:\n- Служба отвечает на health-check", "Критерии приёмки: служба отвечает")
        self.assertIn("критерии приёмки должны быть списком проверяемых фактов", check_task.check(text))

    def test_harness_route_needs_basis(self):
        text = GOOD_TASK.replace("Маршрут: infra", "Маршрут: harness").replace("Исполнитель: developer", "Исполнитель: methodologist")
        text = text.replace("Решение designer: design/reboot-vm1.md (v2)\n", "")
        self.assertIn("для маршрута «harness» нужно «Основание: harness»", check_task.check(text))
        self.assertEqual(check_task.check(text.replace("Входы:", "Основание: harness\nВходы:")), [])

    def test_secret_is_rejected(self):
        text = GOOD_TASK.replace("Цель: вернуть стенд в рабочее состояние", "Цель: token=ghp_abcdefghijklmnopqrstuvwxyz1234")
        self.assertIn("в поручении найдено похожее на секрет значение", check_task.check(text))

    def test_variable_reference_is_not_secret(self):
        text = GOOD_TASK.replace("Цель: вернуть стенд в рабочее состояние", "Цель: использовать OS_PASSWORD=$OS_PASSWORD из хранилища")
        self.assertEqual(check_task.check(text), [])


class PlanChecks(unittest.TestCase):
    def test_good_plan_passes(self):
        self.assertEqual(check_plan.check(GOOD_PLAN), [])

    def test_implementation_without_design(self):
        text = GOOD_PLAN.replace("- [ ] S1 Проектирование: решение по компонентам → результат: design/solution.md\n", "")
        self.assertIn("есть «Реализация», но нет этапа «Проектирование»", check_plan.check(text))

    def test_implementation_before_design(self):
        lines = GOOD_PLAN.splitlines()
        first = next(index for index, line in enumerate(lines) if line.startswith("- [ ] S1"))
        second = next(index for index, line in enumerate(lines) if line.startswith("- [ ] S2"))
        lines[first], lines[second] = lines[second], lines[first]
        self.assertIn("«Реализация» стоит раньше «Проектирования»", check_plan.check("\n".join(lines)))

    def test_implementation_needs_reference(self):
        text = GOOD_PLAN.replace(" → по решению: design/solution.md", "")
        self.assertTrue(any("без ссылки на решение" in e for e in check_plan.check(text)))

    def test_no_steps(self):
        text = GOOD_PLAN.split("## Steps")[0]
        self.assertIn("нет раздела «## Steps» — панель не увидит шаги", check_plan.check(text))
        self.assertIn("нет шагов вида «- [ ] …»", check_plan.check(text))

    def test_research_route_needs_basis(self):
        text = GOOD_PLAN.replace("Маршрут: product", "Маршрут: research")
        self.assertIn("для маршрута «research» нужно «Основание: research»", check_plan.check(text))

    def test_secret_is_rejected(self):
        text = GOOD_PLAN.replace("Цель: показывать погоду по выбранному городу", "Цель: api_key=AKIAIOSFODNN7EXAMPLE")
        self.assertIn("в плане найдено похожее на секрет значение", check_plan.check(text))


if __name__ == "__main__":
    unittest.main()
