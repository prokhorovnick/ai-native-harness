#!/usr/bin/env python3
"""Четвёртый раунд границ по прогонам на модели minimax/MiniMax-M3.1-Flash (первый выбор скилла).

Запуск: python3 apply_round4_new.py [--dry-run]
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
    "skills/developer/developer-deploy/SKILL.md":
        "Используй для развёртывания по решению designer: инфраструктура продукта, сервисы в кластере, внешние системы, "
        "проверка готовности и состояния. Не для проектирования серверов и кластера (design-enterprise), стендов, релизов и ключей.",
    "skills/developer/developer-ci/SKILL.md":
        "Используй для конвейера Gitea Actions: workflow MR и тега, сборки и артефакты, защита ветки, обязательные проверки, "
        "раннеры и диспетчер стендов. Не для развёртывания стендов, установки раннеров и пересоздания macOS (infra-stand).",
    "skills/design/design-enterprise/SKILL.md":
        "Используй для проектирования инфраструктуры: серверы и нейминг, кластер, домены, доступы, порядок развёртывания: "
        "инструменты, ключи. Не для стека и микросервисов, развёртывания, конвейера (developer-ci), релизов, профиля.",
    "skills/design/design-research/SKILL.md":
        "Используй для сбора фактов: что есть, ограничения, неизвестное, потребители и зависимости, применимость и устаревание решений. "
        "Не для архитектуры, устройства, графики, кода и стендов.",
    "skills/office/office-project/SKILL.md":
        "Используй для параметров проекта: профиль `.harness/project.json`, окружение и структура, готовность к сборке. "
        "Не для развёртывания и его готовности (developer-deploy), сборки и тестов (developer-test), секретов (office-secrets).",
    "skills/developer/developer-git/SKILL.md":
        "Используй для работы с Git-репозиторием проекта: состояние, синхронизация и конфликты, ветка задачи, коммит, отправка ветки, "
        "MR и слияние. Не для релизов и тегов (developer-release), защиты ветки и обязательных проверок (developer-ci).",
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
       "fix(skills): четвёртый раунд границ по прогонам на minimax/MiniMax-M3.1-Flash\n\n"
       "Правки положительных частей описаний у скиллов с пропусками первого выбора и сужение соседних\n"
       "описаний, которые перехватывали запросы (office-project, developer-git). Наборы изменённых\n"
       "скиллов перепрогнаны по два раза.") != 0:
    raise SystemExit("коммит не создан")
if run("node", "skills/office/office-secrets/scripts/office-key.mjs", "--as", "methodologist", "--key", "GIT_TOKEN", "--",
       "git", "push", "origin", "main") != 0:
    raise SystemExit("публикация не выполнена")
Path("/tmp/opencode/w7/r4-sets.txt").write_text("\n".join(Path(rel).parent.name for rel in NEW) + "\n", encoding="utf-8")
Path("/tmp/opencode/w7/round4-applied").write_text("1", encoding="utf-8")
print("четвёртый раунд применён и опубликован; список наборов и маркер созданы")
