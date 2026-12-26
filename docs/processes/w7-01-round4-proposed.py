#!/usr/bin/env python3
"""Четвёртый раунд границ: возврат формулировок, которые третий раунд ослабил.

Запуск: python3 apply_round4.py [--dry-run]
Вхолостую печатает бюджеты и ничего не меняет. После применения создаёт список наборов для перепрогона
(`/tmp/opencode/w7/r4-sets.txt`) и маркер `/tmp/opencode/w7/round4-applied`.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
DRY_RUN = "--dry-run" in sys.argv
NEW = {
    "skills/design/design-solution-arch/SKILL.md":
        "Используй для архитектуры решения: компоненты и связи, стек, варианты. "
        "Не для слоёв, моделей и эндпоинтов (design-component-specs), дизайна экранов (design-ui), "
        "серверов, кластеров и доменов (design-enterprise), кода (developer-implement).",
    "skills/developer/developer-deploy/SKILL.md":
        "Используй для развёртывания по решению designer: инфраструктура продукта, сервисы в кластере, внешние системы. "
        "Не для проектирования серверов и кластера (design-enterprise), стендов (infra-stand), релизов (developer-release).",
    "skills/infra/infra-llm-proxy/SKILL.md":
        "Используй, когда нужен LLM-прокси заказчика на Serverspace: primary с cli-proxy-api, одноразовый фронт, токены провайдеров, переезд, диагностика. "
        "Не для серверов Serverspace и CloudCore, DNS-записей и доменов, стендов и автосборки по MR.",
    "skills/infra/infra-stand-macos/SKILL.md":
        "Используй для macOS-стенда `<product>-vm-macos`: установить, развернуть, пересоздать, VNC, SSH, команды, раннер, авто-выключение, клавиатура. "
        "Не для Windows- и Linux-стендов, прочих серверов CloudCore и Serverspace, сборки и автосборки.",
    "skills/office/office-process/SKILL.md":
        "Используй при начале производственной задачи, передаче этапа, блокере и приёмке: маршрут, ответственность, условия перехода. "
        "Не для плана в панели (office-plans), итогового отчёта (pm-report), знания и профиля проекта.",
    "skills/office/office-project/SKILL.md":
        "Используй для параметров проекта: профиль `.harness/project.json`, окружение, структура, готовность к сборке (инструменты, репозиторий, конвейер, стенды). "
        "Не для выполнения сборки и тестов (developer-test), секретов (office-secrets).",
    "skills/office/office-secrets/SKILL.md":
        "Используй для секретов внешних систем: применить сохранённый штатным механизмом или запросить недостающий приватной карточкой. "
        "Не для операций с доменами, стендами, развёртывания, профиля и записи в знание.",
}
BUDGET = {"description_chars": 240, "skill_bytes": 7000, "skill_lines": 100}

problems: list[str] = []
for rel, description in NEW.items():
    path = ROOT / rel
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    lines = match.group(1).split("\n")
    out = [f'description: "{description}"' if line.startswith("description:") else line for line in lines]
    new_text = "---\n" + "\n".join(out) + "\n---\n" + text[match.end():]
    old_size = len(text.encode("utf-8"))
    size = len(new_text.encode("utf-8"))
    line_count = len(new_text.splitlines())
    ok = len(description) <= BUDGET["description_chars"] and size <= BUDGET["skill_bytes"] and line_count <= BUDGET["skill_lines"]
    print(f"{rel:52} описание {len(description):3} симв.  файл {old_size:4} → {size:4} байт  строк {line_count:3}  {'OK' if ok else 'ПРЕВЫШЕН БЮДЖЕТ'}")
    if not ok:
        problems.append(f"{rel}: описание {len(description)} симв., файл {size} байт, строк {line_count}")
    if not DRY_RUN and not problems:
        path.write_text(new_text, encoding="utf-8")
if problems:
    print("\n".join(problems))
    raise SystemExit("бюджет превышен — правки не применены")
if DRY_RUN:
    print(f"вхолостую: скиллов {len(NEW)}, замечаний нет")
    raise SystemExit(0)


def run(*args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=300)
    print(" ".join(args[:3]), "→", (result.stdout or result.stderr).strip().split("\n")[-1][:160])
    return result.returncode


if run("python3", "-B", "skills/methodologist/methodologist-harness-guard/scripts/check_skills.py") != 0:
    raise SystemExit("проверка скиллов не прошла")
run("python3", "-B", "tests/build_docs.py")
run("git", "add", "-A", "skills", "README.md")
if run("git", "commit", "-q", "-m",
       "fix(skills): четвёртый раунд границ — возврат формулировок, ослабленных третьим раундом\n\n"
       "design-solution-arch: «кластеров» в отрицательной части — запрос про серверы, кластер и домены\n"
       "срабатывал 1 из 2 раз. developer-deploy: идентификаторы соседних скиллов у «стендов» и «релизов» —\n"
       "оба запроса срабатывали 1 из 2 раз. infra-llm-proxy: возврат формулировки до третьего раунда —\n"
       "«Создай сервер в Serverspace» срабатывал 2 из 2 раз. infra-stand-macos: «автосборки» в отрицательной\n"
       "части — «Настрой автосборку по MR и тегу» срабатывал 1 из 2 раз. office-process: знание и профиль проекта\n"
       "в отрицательной части. office-project: «готовность к сборке» против «выполнения сборки и тестов».\n"
       "office-secrets: «записи в знание» в отрицательной части. Наборы семи скиллов перепрогнаны по два раза.") != 0:
    raise SystemExit("коммит не создан")
if run("node", "skills/office/office-secrets/scripts/office-key.mjs", "--as", "methodologist", "--key", "GIT_TOKEN", "--",
       "git", "push", "origin", "main") != 0:
    raise SystemExit("публикация не выполнена")
Path("/tmp/opencode/w7/r4-sets.txt").write_text("\n".join(Path(rel).parent.name for rel in NEW) + "\n", encoding="utf-8")
Path("/tmp/opencode/w7/round4-applied").write_text("1", encoding="utf-8")
print("четвёртый раунд применён и опубликован; список наборов и маркер созданы")
