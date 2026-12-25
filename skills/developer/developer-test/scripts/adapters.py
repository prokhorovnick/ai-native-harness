#!/usr/bin/env python3
"""Адаптеры стеков для `developer-test`: команды операций и область влияния изменений.

Адаптер отвечает на два вопроса:
  * какие команды выполнять для операции (`fmt`, `lint`, `test`, `build`, `smoke`) — из профиля проекта
    или по умолчанию стека;
  * какие проверки запускать для изменённых файлов (`test --changed`); если область влияния определить
    нельзя, возвращается полный набор.

Команды профиля разбираются в список аргументов без оболочки: конструкции оболочки отклоняются.
"""
from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

SHELL_OPERATORS = {";", "&&", "||", "|", "&", ">", ">>", "<", "<<", "(", ")", "|&", ";;", "&>", ">&", "<&"}
SHELL_SUBSTITUTION = re.compile(r"\$\(|`|\$\{")
PACKAGE_MANAGERS = (("package-lock.json", "npm"), ("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"),
                    ("bun.lockb", "bun"), ("bun.lock", "bun"))


def split_command(text: object) -> list[str] | None:
    """Команда профиля → список аргументов. None — команда пуста или содержит конструкции оболочки.

    Операторы оболочки (`;`, `&&`, `|`, перенаправления) и подстановки отклоняются; символы внутри кавычек
    остаются данными аргумента.
    """
    if not isinstance(text, str) or not text.strip() or "\n" in text:
        return None
    try:
        argv = list(shlex.shlex(text, posix=True, punctuation_chars=True))
    except ValueError:
        return None
    if not argv or any(token in SHELL_OPERATORS for token in argv) or any(SHELL_SUBSTITUTION.search(token) for token in argv):
        return None
    return argv


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass
class Step:
    argv: list[str]
    label: str
    cwd: Path


class Adapter:
    """Базовый адаптер: команды из профиля, область влияния не определяется."""

    name = "profile"

    def __init__(self, root: Path, development: dict):
        self.root = root
        self.development = development if isinstance(development, dict) else {}
        commands = self.development.get("commands")
        self.profile_commands = commands if isinstance(commands, dict) else {}
        self.metadata: dict | None = None

    def profile_step(self, operation: str) -> list[Step] | None:
        """Шаг из команды профиля; None — команда не задана."""
        argv = split_command(self.profile_commands.get(operation))
        if argv is None:
            return None
        return [Step(argv=argv, label=f"{operation}: {argv[0]}", cwd=self.root)]

    def steps(self, operation: str, changed: list[str] | None = None) -> tuple[list[Step] | None, str]:
        """Шаги операции и пояснение. None — операция не задана ни профилем, ни адаптером."""
        step = self.profile_step(operation)
        if step is not None:
            note = "команда из профиля проекта" if changed is None else "область влияния не определяется: полный набор"
            return step, note
        return None, "команда не задана профилем проекта"

    def unsafe(self) -> str | None:
        """Команда профиля с конструкциями оболочки, если такая есть."""
        for operation, command in self.profile_commands.items():
            if isinstance(command, str) and command.strip() and split_command(command) is None:
                return f"{operation}: {command}"
        return None


class CargoAdapter(Adapter):
    name = "cargo"
    DEFAULTS = {"test": "cargo test", "build": "cargo build", "lint": "cargo clippy --all-targets", "format": "cargo fmt --check"}
    OPERATIONS = {"test": "test", "build": "build", "lint": "lint", "fmt": "format"}

    def steps(self, operation: str, changed: list[str] | None = None) -> tuple[list[Step] | None, str]:
        step = self.profile_step(operation)
        if step is not None:
            return step, "команда из профиля проекта" if changed is None else "область влияния не определяется: полный набор"
        key = self.OPERATIONS.get(operation)
        if key is None:
            return None, "операция не поддержана адаптером Cargo"
        if operation == "test" and changed is not None:
            packages, note = affected_cargo_packages(self.root, changed, self.metadata)
            if packages:
                return [Step(argv=["cargo", "test", "--package", name], label=f"test: {name}", cwd=self.root) for name in packages], note
        argv = split_command(self.DEFAULTS[key])
        return [Step(argv=argv, label=f"{operation}: cargo", cwd=self.root)], "полный набор"


def affected_cargo_packages(root: Path, changed: list[str], metadata: dict | None) -> tuple[list[str], str]:
    """Пакеты для проверки: изменённые и зависящие от них. Пустой список — область влияния не определена."""
    packages = [item for item in metadata.get("packages", []) if isinstance(item, dict)] if isinstance(metadata, dict) else []
    members = {item.get("name") for item in packages if item.get("name")}
    if not packages:
        return [], "метаданные Cargo недоступны: полный набор"
    roots = {item.get("name"): Path(str(item.get("manifest_path", ""))).parent for item in packages}
    direct: set[str] = set()
    for path in changed:
        target = root / path
        owner = next((name for name, directory in roots.items() if target == directory or directory in target.parents), None)
        if owner is None:
            return [], f"файл `{path}` не относится к пакету рабочей области: полный набор"
        direct.add(owner)
    if not direct:
        return [], "изменённых пакетов нет: полный набор"
    dependents: set[str] = set(direct)
    added = True
    while added:
        added = False
        for item in packages:
            name = item.get("name")
            deps = {dep.get("name") for dep in item.get("dependencies", []) if isinstance(dep, dict)}
            if name not in dependents and deps & dependents:
                dependents.add(name)
                added = True
    if len(members) <= 1:
        return [], "в рабочей области один пакет: полный набор"
    return sorted(dependents), f"затронутые пакеты: {', '.join(sorted(dependents))}"


class JsAdapter(Adapter):
    name = "js"
    OPERATIONS = {"test": "test", "build": "build", "lint": "lint", "fmt": "format"}

    def manager(self) -> str:
        declared = self.development.get("buildSystem")
        if declared in {name for _, name in PACKAGE_MANAGERS}:
            return str(declared)
        for lock, name in PACKAGE_MANAGERS:
            if (self.root / lock).is_file():
                return name
        return "npm"

    def scripts(self) -> dict:
        return read_json(self.root / "package.json").get("scripts") or {}

    def steps(self, operation: str, changed: list[str] | None = None) -> tuple[list[Step] | None, str]:
        step = self.profile_step(operation)
        if step is not None:
            return step, "команда из профиля проекта" if changed is None else "область влияния не определяется: полный набор"
        script = self.OPERATIONS.get(operation)
        if script is None:
            return None, "операция не поддержана адаптером JS/TS"
        if script not in self.scripts():
            return None, f"скрипт `{script}` не описан в package.json"
        manager = self.manager()
        if operation == "test" and changed is not None:
            names, note = affected_workspaces(self.root, changed)
            packages = workspace_packages(self.root)
            if names:
                steps = []
                for name in names:
                    if "test" not in (read_json(packages[name] / "package.json").get("scripts") or {}):
                        continue
                    if manager == "npm":
                        argv = ["npm", "run", "test", f"--workspace={name}"]
                    elif manager == "pnpm":
                        argv = ["pnpm", "--filter", name, "run", "test"]
                    elif manager == "yarn":
                        argv = ["yarn", "workspace", name, "run", "test"]
                    else:
                        argv = ["bun", "run", "--filter", name, "test"]
                    steps.append(Step(argv=argv, label=f"test: {name}", cwd=self.root))
                if steps:
                    return steps, note
        return [Step(argv=[manager, "run", script], label=f"{operation}: {manager} run {script}", cwd=self.root)], "полный набор"


def workspace_packages(root: Path) -> dict[str, Path]:
    """Пакеты рабочей области: имя → каталог. Пусто — рабочей области нет или её не удалось прочитать."""
    package = read_json(root / "package.json")
    patterns = package.get("workspaces")
    if isinstance(patterns, dict):
        patterns = patterns.get("packages")
    if not isinstance(patterns, list):
        return {}
    found: dict[str, Path] = {}
    for pattern in patterns:
        if not isinstance(pattern, str):
            continue
        for directory in sorted(root.glob(pattern.rstrip("/"))):
            if (directory / "package.json").is_file():
                name = read_json(directory / "package.json").get("name")
                if isinstance(name, str):
                    found[name] = directory
    return found


def affected_workspaces(root: Path, changed: list[str]) -> tuple[list[str], str]:
    packages = workspace_packages(root)
    if not packages:
        return [], "рабочая область не описана: полный набор"
    direct: set[str] = set()
    for path in changed:
        target = root / path
        owner = next((name for name, directory in packages.items() if target == directory or directory in target.parents), None)
        if owner is None:
            return [], f"файл `{path}` не относится к пакету рабочей области: полный набор"
        direct.add(owner)
    if not direct:
        return [], "изменённых пакетов нет: полный набор"
    dependents = set(direct)
    added = True
    while added:
        added = False
        for name, directory in packages.items():
            manifest = read_json(directory / "package.json")
            deps = set(manifest.get("dependencies") or {}) | set(manifest.get("devDependencies") or {})
            if name not in dependents and deps & dependents:
                dependents.add(name)
                added = True
    return sorted(dependents), f"затронутые пакеты: {', '.join(sorted(dependents))}"


class PythonAdapter(Adapter):
    name = "python"

    def framework(self) -> str:
        pyproject = (self.root / "pyproject.toml").read_text(encoding="utf-8", errors="ignore") if (self.root / "pyproject.toml").is_file() else ""
        if "[tool.pytest" in pyproject or any((self.root / name).is_file() for name in ("pytest.ini", "conftest.py", "tox.ini")):
            return "pytest"
        return "unittest"

    def runner(self) -> list[str]:
        if self.framework() == "pytest":
            return ["python3", "-m", "pytest"]
        if (self.root / "tests").is_dir():
            return ["python3", "-m", "unittest", "discover", "-s", "tests"]
        return ["python3", "-m", "unittest"]

    def steps(self, operation: str, changed: list[str] | None = None) -> tuple[list[Step] | None, str]:
        step = self.profile_step(operation)
        if step is not None:
            return step, "команда из профиля проекта" if changed is None else "область влияния не определяется: полный набор"
        if operation != "test":
            return None, "команда не задана профилем проекта"
        runner = self.runner()
        if changed is not None:
            tests, note = python_tests_for(self.root, changed)
            if tests:
                argv = ["python3", "-m", "pytest", *tests] if self.framework() == "pytest" else ["python3", "-m", "unittest", *tests]
                return [Step(argv=argv, label="test: изменённые", cwd=self.root)], note
        return [Step(argv=runner, label="test: полный набор", cwd=self.root)], "полный набор"


def python_tests_for(root: Path, changed: list[str]) -> tuple[list[str], str]:
    """Тесты для изменённых файлов Python. Пустой список — область влияния не определена."""
    tests: set[str] = set()
    for path in changed:
        target = root / path
        if target.suffix != ".py":
            return [], f"файл `{path}` не Python: полный набор"
        stem = target.stem
        if stem.startswith("test_") or stem.endswith("_test"):
            tests.add(path)
            continue
        candidates = set()
        for pattern in (f"tests/test_{stem}.py", f"tests/**/test_{stem}.py", f"**/test_{stem}.py", f"**/{stem}_test.py"):
            candidates |= {item.relative_to(root).as_posix() for item in root.glob(pattern) if item.is_file()}
        if not candidates:
            return [], f"для `{path}` нет теста: полный набор"
        tests |= candidates
    return sorted(tests), f"тесты изменённых файлов: {', '.join(sorted(tests))}"


class CMakeAdapter(Adapter):
    name = "cmake"

    def steps(self, operation: str, changed: list[str] | None = None) -> tuple[list[Step] | None, str]:
        step = self.profile_step(operation)
        if step is not None:
            return step, "команда из профиля проекта" if changed is None else "область влияния не определяется: полный набор"
        if operation not in ("build", "test"):
            return None, "команда не задана профилем проекта"
        steps: list[Step] = []
        if not (self.root / "build" / "CMakeCache.txt").is_file():
            steps.append(Step(argv=["cmake", "-S", ".", "-B", "build"], label="build: configure", cwd=self.root))
        if operation == "build":
            steps.append(Step(argv=["cmake", "--build", "build"], label="build: compile", cwd=self.root))
        else:
            steps.append(Step(argv=["ctest", "--test-dir", "build", "--output-on-failure"], label="test: ctest", cwd=self.root))
        return steps, "полный набор"


ADAPTERS = {"rust": CargoAdapter, "javascript": JsAdapter, "typescript": JsAdapter, "python": PythonAdapter, "cpp": CMakeAdapter}


def adapter_for(stack: object, root: Path, development: dict) -> Adapter:
    """Адаптер по стеку; для прочих стеков — только команды профиля."""
    factory = ADAPTERS.get(stack) if isinstance(stack, str) else None
    if factory is CMakeAdapter and not (root / "CMakeLists.txt").is_file():
        factory = None
    return (factory or Adapter)(root, development)
