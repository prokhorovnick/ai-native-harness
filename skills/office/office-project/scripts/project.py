#!/usr/bin/env python3
"""Параметры проекта: обнаружение структуры, профиль и проверка готовности.

Операции:
    detect  — определить стек, систему сборки, репозиторий, конвейер, документацию и предложить профиль;
    init    — создать `.harness/project.json` из указанного файла или предложения detect;
    show    — показать текущий профиль, его соответствие схеме и состояние окружений;
    doctor  — проверить профиль, окружения, инструменты, репозиторий, конвейер и стенды.

Скрипт не выполняет команды проекта и не меняет окружение: он читает файлы и опрашивает известные
инструменты (`--version`). Команды из профиля и окружений — данные, они не запускаются. Профиль и
окружения проверяются по схемам до любых действий. Результат — JSON; код возврата 0, если нет блокеров.

Использование:
    python3 office-project/scripts/project.py detect [--root .]
    python3 office-project/scripts/project.py init [--root .] [--profile <файл>] [--force]
    python3 office-project/scripts/project.py show [--root .]
    python3 office-project/scripts/project.py doctor [--root .] [--build] [--ci] [--stand <ОС>]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PROFILE_REL = Path(".harness") / "project.json"
ENV_DIR_REL = Path(".harness") / "environments"
STATE_REL = Path(".harness") / "state"
REFERENCES = Path(__file__).resolve().parent.parent / "references"
PROJECT_SCHEMA = REFERENCES / "project.schema.json"
ENV_SCHEMA = REFERENCES / "environment.schema.json"
PLATFORMS = ("linux", "android", "ios", "windows", "macos")
STAND_OS = {"linux": "linux", "windows": "windows", "macos": "macos", "android": "linux", "ios": "macos"}
JS_STACKS = ("javascript", "typescript")
PACKAGE_MANAGERS = (("package-lock.json", "npm"), ("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"),
                    ("bun.lockb", "bun"), ("bun.lock", "bun"))
MANAGERS = tuple(name for _, name in PACKAGE_MANAGERS)
# Маркер корня → стек, система сборки, инструменты, команды по умолчанию.
STACKS = (
    ("Cargo.toml", "rust", "cargo", ("rustc", "cargo"),
     {"test": "cargo test", "build": "cargo build", "lint": "cargo clippy --all-targets", "format": "cargo fmt --check"}),
    ("package.json", "javascript", "npm", ("node",), {}),
    ("pyproject.toml", "python", "pip", ("python3",), {"test": "python3 -m unittest discover -s tests"}),
    ("setup.py", "python", "setuptools", ("python3",), {"test": "python3 -m unittest discover -s tests"}),
    ("requirements.txt", "python", "pip", ("python3",), {}),
    ("CMakeLists.txt", "cpp", "cmake", ("cmake",),
     {"build": "cmake -S . -B build && cmake --build build", "test": "ctest --test-dir build"}),
    ("go.mod", "go", "go", ("go",), {"test": "go test ./...", "build": "go build ./..."}),
    ("pom.xml", "java", "maven", ("java",), {"test": "mvn test", "build": "mvn package"}),
    ("build.gradle", "java", "gradle", ("java",), {"test": "gradle test", "build": "gradle build"}),
    ("build.gradle.kts", "java", "gradle", ("java",), {"test": "gradle test", "build": "gradle build"}),
    ("pubspec.yaml", "flutter", "flutter", ("flutter",), {"test": "flutter test", "build": "flutter build"}),
)
MARKERS = {marker for marker, *_ in STACKS}
SKIP_DIRS = {"node_modules", "target", "build", "dist", "vendor", "venv", ".venv", "__pycache__", "coverage"}
LOCKS = {
    "rust": ("Cargo.lock",),
    "go": ("go.sum",),
    "python": ("uv.lock", "poetry.lock", "pdm.lock", "requirements.txt"),
    "javascript": tuple(lock for lock, _ in PACKAGE_MANAGERS),
    "typescript": tuple(lock for lock, _ in PACKAGE_MANAGERS),
}
CI_PATHS = {"gitea-actions": (Path(".gitea") / "workflows",), "github-actions": (Path(".github") / "workflows",),
            "gitlab-ci": (Path(".gitlab-ci.yml"),)}
VERSION_RE = re.compile(r"(\d+(?:\.\d+)*)")
CLAUSE_RE = re.compile(r"^(>=|<=|==|!=|~=|>|<|=|\^|~)?\s*v?(\d+(?:\.\d+)*)?(\.\*|\.x)?(?:-[0-9A-Za-z._-]+)?$")

A_PROFILE_INIT = "Создать профиль: `project.py init --profile <файл>`; без полного набора полей скрипт профиль не пишет."
A_PROFILE_FIX = "Исправить профиль по схеме `references/project.schema.json`; скрипт профиль не меняет."
A_ENV_MISSING = "Описать окружение в `.harness/environments/<id>.json` и указать его в профиле либо убрать id из `environments`."
A_ENV_FIX = "Исправить файл окружения по схеме `references/environment.schema.json`."
A_ENV_UNREFERENCED = "Добавить id в `environments` профиля или удалить файл."
A_STACK = "Уточнить `development.stack` в профиле и путь к файлу сборки."
A_TOOL = "Установить версию, совместимую с требованием, либо изменить требование в профиле; скрипт окружение не меняет."
A_TOOL_UNKNOWN = "Уточнить требование к версии в профиле или проекте и повторить проверку."
A_REPO = "Клонировать репозиторий проекта или указать корень с `.git`."
A_REMOTE = "Добавить remote в репозитории или исправить `repositories` в профиле."
A_CI = "Создать конвейер выбранного провайдера или изменить `ci.provider` в профиле."
A_CI_NONE = "Профиль не требует CI: убрать `--ci` или задать провайдера в профиле."
A_CI_UNKNOWN = "Задать `ci.provider` в профиле."
A_BUILD = "Указать команду сборки в `development.commands.build`."
A_STAND_MATRIX = "Платформа не входит в матрицу проекта: убрать требование стенда или изменить `platforms` по решению designer."
A_STAND_ENV = "Описать стенд в `.harness/environments/<id>.json` (kind=stand, platform=<ОС>) и указать его в `environments` профиля."
A_STAND_ACCESS = "Указать `host` и `access` стенда в файле окружения."
A_LOCK = "Создать lock-файл менеджером пакетов: без него сборка не воспроизводима."
A_HOSTING_UNKNOWN = "Задать `hosting.organization` и `hosting.private` в профиле."
A_PRODUCT_REPO = "Создать продуктовый репозиторий: `sdd.py product init`; он хранит знания продукта и историю заказов."


def emit(payload: dict) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok") else 1


def read_json(path: Path) -> tuple[object | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "файл не найден"
    except (OSError, json.JSONDecodeError) as error:
        return None, str(error)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def validate(instance: object, schema: dict, path: str = "$") -> list[str]:
    """Минимальный валидатор JSON Schema: type, required, properties, additionalProperties, enum, pattern,
    items, minItems, uniqueItems, minimum."""
    errors: list[str] = []
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(instance, dict):
            return [f"{path}: ожидается объект"]
        for name in schema.get("required", []):
            if name not in instance:
                errors.append(f"{path}.{name}: обязательное поле")
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for name, value in instance.items():
            if name in properties:
                errors += validate(value, properties[name], f"{path}.{name}")
            elif extra is False:
                errors.append(f"{path}.{name}: неизвестное поле")
            elif isinstance(extra, dict):
                errors += validate(value, extra, f"{path}.{name}")
    elif expected == "array":
        if not isinstance(instance, list):
            return [f"{path}: ожидается массив"]
        if len(instance) < schema.get("minItems", 0):
            errors.append(f"{path}: нужно не меньше {schema['minItems']} элементов")
        if schema.get("uniqueItems") and len({json.dumps(item, sort_keys=True) for item in instance}) != len(instance):
            errors.append(f"{path}: повторяющиеся элементы")
        for index, item in enumerate(instance):
            errors += validate(item, schema.get("items", {}), f"{path}[{index}]")
    elif expected == "string":
        if not isinstance(instance, str):
            return [f"{path}: ожидается строка"]
        if "enum" in schema and instance not in schema["enum"]:
            errors.append(f"{path}: значение «{instance}» не из списка {schema['enum']}")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: значение «{instance}» не проходит шаблон {schema['pattern']}")
    elif expected in ("integer", "number"):
        if isinstance(instance, bool) or not isinstance(instance, (int, float)):
            return [f"{path}: ожидается число"]
        if expected == "integer" and not isinstance(instance, int):
            errors.append(f"{path}: ожидается целое число")
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: значение меньше {schema['minimum']}")
    elif expected == "boolean" and not isinstance(instance, bool):
        errors.append(f"{path}: ожидается логическое значение")
    return errors


def load_profile(root: Path) -> tuple[dict | None, list[str], str | None]:
    profile, read_error = read_json(root / PROFILE_REL)
    if profile is None:
        return None, [], read_error
    if not isinstance(profile, dict):
        return None, [], "профиль должен быть объектом JSON"
    schema, schema_error = read_json(PROJECT_SCHEMA)
    if not isinstance(schema, dict):
        return profile, [], f"схема профиля недоступна: {schema_error}"
    return profile, validate(profile, schema), None


def slugify(name: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    return slug if re.fullmatch(r"[a-z][a-z0-9-]{1,30}", slug) else fallback


def package_manager(directory: Path) -> str:
    for lock, name in PACKAGE_MANAGERS:
        if (directory / lock).is_file():
            return name
    return "npm"


def python_build_system(directory: Path) -> str:
    if (directory / "uv.lock").is_file():
        return "uv"
    if (directory / "poetry.lock").is_file() or "[tool.poetry]" in read_text(directory / "pyproject.toml"):
        return "poetry"
    if (directory / "pdm.lock").is_file():
        return "pdm"
    if (directory / "setup.py").is_file():
        return "setuptools"
    return "pip"


def stack_of(directory: Path) -> dict | None:
    for marker, name, build, tools, commands in STACKS:
        if not (directory / marker).is_file():
            continue
        if name == "javascript":
            package = read_json(directory / marker)[0]
            package = package if isinstance(package, dict) else {}
            manager = package_manager(directory)
            scripts = package.get("scripts") if isinstance(package.get("scripts"), dict) else {}
            return {"stack": "typescript" if (directory / "tsconfig.json").is_file() else "javascript",
                    "buildSystem": manager, "tools": ["node", manager], "marker": marker,
                    "commands": {key: f"{manager} run {key}" for key in ("test", "build", "lint", "format") if key in scripts}}
        if name == "python":
            build = python_build_system(directory)
        return {"stack": name, "buildSystem": build, "tools": list(tools), "commands": dict(commands), "marker": marker}
    return None


def find_components(root: Path) -> list[dict]:
    found: list[dict] = []
    for marker, *_ in STACKS:
        for path in sorted(root.glob(f"*/{marker}")) + sorted(root.glob(f"*/*/{marker}")):
            parts = path.relative_to(root).parts[:-1]
            if any(part in SKIP_DIRS or part.startswith(".") for part in parts):
                continue
            info = stack_of(path.parent)
            relative = str(path.parent.relative_to(root))
            if info and not any(item["path"] == relative for item in found):
                found.append({"path": relative, "marker": marker, "stack": info["stack"], "buildSystem": info["buildSystem"]})
    return sorted(found, key=lambda item: item["path"])


def git_directory(root: Path) -> Path | None:
    dot = root / ".git"
    if dot.is_dir():
        return dot
    if dot.is_file():
        text = read_text(dot).strip()
        if text.startswith("gitdir:"):
            target = (root / text.split(":", 1)[1].strip()).resolve()
            if target.is_dir():
                return target
    return None


def git_info(root: Path) -> dict:
    info: dict = {"repository": False, "remotes": {}, "branch": None}
    git = git_directory(root)
    if git is None:
        return info
    info["repository"] = True
    common = git
    commondir = git / "commondir"
    if commondir.is_file():
        candidate = (git / read_text(commondir).strip()).resolve()
        if candidate.is_dir():
            common = candidate
    config = common / "config"
    if config.is_file():
        current = None
        for line in read_text(config).splitlines():
            section = re.match(r'\s*\[remote\s+"([^"]+)"\]', line)
            if section:
                current = section.group(1)
                continue
            if line.strip().startswith("["):
                current = None
                continue
            if current:
                match = re.match(r"\s*url\s*=\s*(\S+)", line)
                if match:
                    info["remotes"][current] = match.group(1)
    head = git / "HEAD"
    if head.is_file():
        content = read_text(head).strip()
        info["branch"] = content.rsplit("/", 1)[-1] if content.startswith("ref:") else content[:12]
    return info


def provider_of(url: str) -> str:
    """Провайдер по первому ярлыку хоста: угадываются только общеизвестные имена, остальное — `other`."""
    match = re.search(r"://(?:[^@/]+@)?([^/:]+)", url) or re.match(r"[^@]+@([^:]+):", url)
    label = match.group(1).lower().split(".")[0] if match else ""
    return label if label in ("github", "gitlab", "gitea") else "other"


def find_product_repository(root: Path, product_id: str | None = None) -> Path | None:
    """Каталог продуктового репозитория: `product-<id>` с паспортом `product.yaml`."""
    if product_id:
        candidate = root / f"product-{product_id}"
        return candidate if (candidate / "product.yaml").is_file() else None
    for child in sorted(root.iterdir()) if root.is_dir() else []:
        if child.is_dir() and child.name.startswith("product-") and (child / "product.yaml").is_file():
            return child
    return None


def detect(root: Path) -> dict:
    stack = stack_of(root)
    components = [] if stack else find_components(root)
    git = git_info(root)
    remote = "origin" if "origin" in git["remotes"] else (next(iter(git["remotes"]), None) or "origin")
    provider = provider_of(git["remotes"][remote]) if git["remotes"] else "other"
    product_repo = find_product_repository(root)
    proposed: dict = {
        "product": {"id": slugify(root.name, "project"), "name": root.name},
        "profile": "custom",
        "repositories": [{"role": "product", "provider": provider, "remote": remote,
                          "defaultBranch": git["branch"] or "main"}],
        "development": {"stack": (stack or {}).get("stack", "other"), "buildSystem": (stack or {}).get("buildSystem", "other"),
                        "commands": (stack or {}).get("commands", {})},
        "platforms": [],
    }
    notes = ["матрица платформ не определяется автоматически: уточнить требования и заполнить platforms",
             "тип профиля (existing/library/desktop/mobile/web/distributed/custom) выбирает designer"]
    if stack and stack["commands"]:
        notes.append("команды предложены по стеку: сверить с проектом")
    if provider == "other":
        notes.append("провайдер репозитория не определён по адресу: уточнить")
    if stack is None and components:
        proposed["components"] = [{"id": slugify(Path(item["path"]).name, "component"), "path": item["path"],
                                   "stack": item["stack"], "buildSystem": item["buildSystem"]} for item in components]
        notes.append("обнаружены компоненты в подкаталогах: определить основной стек и состав компонентов")
    if product_repo is not None:
        proposed["product"]["docsRepository"] = product_repo.name
        notes.append(f"продуктовый репозиторий {product_repo.name}: продуктовые знания ведутся в нём")
    return {"ok": True, "operation": "detect", "root": str(root), "detected": {
        "stack": stack, "components": components, "git": git,
        "productRepository": str(product_repo) if product_repo else None,
        "ci": {name: all((root / part).exists() for part in parts) for name, parts in CI_PATHS.items()},
        "docs": {"knowledge": (root / "knowledge.md").is_file(), "design": (root / "design").is_dir(),
                 "readme": (root / "README.md").is_file()},
        "profile_exists": (root / PROFILE_REL).is_file()}, "proposed": proposed, "notes": notes}


def parse_version(text: str) -> tuple[int, ...] | None:
    match = VERSION_RE.search(text)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def clause_ok(installed: tuple[int, ...], clause: str) -> bool | None:
    clause = clause.strip()
    if not clause or clause in ("*", "x", "latest"):
        return None
    match = CLAUSE_RE.match(clause)
    if not match or not match.group(2):
        return None
    operator = match.group(1) or "=="
    required = tuple(int(part) for part in match.group(2).split("."))
    wildcard = bool(match.group(3))
    size = max(len(installed), len(required))
    left = installed + (0,) * (size - len(installed))
    right = required + (0,) * (size - len(required))
    if operator == ">=":
        return left >= right
    if operator == ">":
        return left > right
    if operator == "<=":
        return left <= right
    if operator == "<":
        return left < right
    if operator in ("==", "="):
        return installed[:len(required)] == required
    if operator == "^":
        if left < right:
            return False
        return installed[0] == required[0] if required[0] > 0 else installed[:2] == required[:2]
    if operator in ("~", "~="):
        if left < right:
            return False
        keep = max(len(required) - 1, 1)
        return installed[:keep] == required[:keep]
    return None


def satisfies(installed: tuple[int, ...] | None, requirement: str) -> bool | None:
    """Сравнение установленной версии с требованием. None — требование не разобрано."""
    if installed is None:
        return None
    clauses = [clause for clause in re.split(r"\s*,\s*|\s+(?=[<>=^~!])", requirement.strip()) if clause]
    if not clauses:
        return None
    verdict = True
    for clause in clauses:
        result = clause_ok(installed, clause)
        if result is None:
            return None
        verdict = verdict and result
    return verdict


def project_requirements(root: Path, stack: str | None) -> dict[str, tuple[str, str]]:
    """Требования к инструментам из настроек проекта: инструмент → (требование, источник)."""
    requirements: dict[str, tuple[str, str]] = {}
    if stack == "rust":
        for name in ("rust-toolchain.toml", "rust-toolchain"):
            path = root / name
            if not path.is_file():
                continue
            text = read_text(path)
            match = re.search(r'^\s*channel\s*=\s*["\']([^"\']+)["\']', text, re.M)
            channel = match.group(1) if match else next(
                (line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith(("#", "["))), None)
            if channel:
                requirements["rustc"] = (channel, name)
                requirements["cargo"] = (channel, name)
            break
    elif stack in JS_STACKS:
        package = read_json(root / "package.json")[0]
        if isinstance(package, dict):
            engines = package.get("engines")
            if isinstance(engines, dict) and isinstance(engines.get("node"), str):
                requirements["node"] = (engines["node"], "package.json: engines.node")
            volta = package.get("volta")
            if "node" not in requirements and isinstance(volta, dict) and isinstance(volta.get("node"), str):
                requirements["node"] = (volta["node"], "package.json: volta.node")
        if "node" not in requirements and (root / ".nvmrc").is_file():
            first = next((line.strip() for line in read_text(root / ".nvmrc").splitlines() if line.strip()), None)
            if first:
                requirements["node"] = (first, ".nvmrc")
    elif stack == "python":
        path = root / "pyproject.toml"
        if path.is_file():
            match = re.search(r'^\s*requires-python\s*=\s*["\']([^"\']+)["\']', read_text(path), re.M)
            if match:
                requirements["python3"] = (match.group(1), "pyproject.toml: requires-python")
        if "python3" not in requirements and (root / ".python-version").is_file():
            first = next((line.strip() for line in read_text(root / ".python-version").splitlines() if line.strip()), None)
            if first:
                requirements["python3"] = (first, ".python-version")
    elif stack == "go":
        path = root / "go.mod"
        if path.is_file():
            text = read_text(path)
            match = re.search(r"^toolchain\s+go(\S+)", text, re.M) or re.search(r"^go\s+(\d+(?:\.\d+)*)", text, re.M)
            if match:
                requirements["go"] = (match.group(1), "go.mod")
    return requirements


def check(name: str, status: str, detail: str, source: object, action: str | None = None) -> dict:
    item = {"name": name, "status": status, "detail": detail, "source": str(source)}
    if action:
        item["action"] = action
    return item


def tool_check(tool: str, requirement: str | None, requirement_source: str | None) -> dict:
    path = shutil.which(tool)
    if path is None:
        detail = "инструмент не найден в PATH"
        if requirement:
            detail += f"; требуется {requirement} ({requirement_source})"
        return check(f"tool:{tool}", "missing", detail, "PATH", A_TOOL)
    try:
        proc = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10)
        output = (proc.stdout or proc.stderr).strip()
    except (OSError, subprocess.SubprocessError) as error:
        return check(f"tool:{tool}", "unknown", f"не удалось опросить версию: {error}", path, A_TOOL_UNKNOWN)
    line = output.splitlines()[0][:160] if output else ""
    if requirement is None:
        return check(f"tool:{tool}", "ready", f"{line}; требование проекта не задано", path)
    installed = parse_version(line)
    if installed is None:
        return check(f"tool:{tool}", "unknown", f"версия не распознана: «{line}»; требуется {requirement} ({requirement_source})",
                     path, A_TOOL_UNKNOWN)
    verdict = satisfies(installed, requirement)
    if verdict is None:
        return check(f"tool:{tool}", "unknown", f"требование «{requirement}» ({requirement_source}) не разобрано; установлено «{line}»",
                     path, A_TOOL_UNKNOWN)
    if verdict:
        return check(f"tool:{tool}", "ready", f"{line}; требование {requirement} ({requirement_source})", path)
    return check(f"tool:{tool}", "incompatible", f"установлено «{line}», требуется {requirement} ({requirement_source})", path, A_TOOL)


def environment_checks(root: Path, profile: dict) -> tuple[list[dict], dict[str, dict]]:
    checks: list[dict] = []
    data_by_id: dict[str, dict] = {}
    referenced = profile.get("environments") if isinstance(profile.get("environments"), list) else []
    directory = root / ENV_DIR_REL
    schema, schema_error = read_json(ENV_SCHEMA)
    if not isinstance(schema, dict):
        checks.append(check("environment-schema", "incompatible", f"схема окружения недоступна: {schema_error}", ENV_SCHEMA, A_ENV_FIX))
        return checks, data_by_id
    for env_id in referenced:
        if not isinstance(env_id, str):
            continue
        path = directory / f"{env_id}.json"
        if not path.is_file():
            checks.append(check(f"environment:{env_id}", "missing", "файл окружения не найден", path, A_ENV_MISSING))
            continue
        data, read_error = read_json(path)
        if not isinstance(data, dict):
            checks.append(check(f"environment:{env_id}", "incompatible", f"файл не прочитан: {read_error}", path, A_ENV_FIX))
            continue
        errors = validate(data, schema)
        if not errors and data.get("id") != env_id:
            errors.append(f"$.id: «{data.get('id')}» не совпадает с именем файла")
        if errors:
            checks.append(check(f"environment:{env_id}", "incompatible", "; ".join(errors[:8]), path, A_ENV_FIX))
            continue
        data_by_id[env_id] = data
        checks.append(check(f"environment:{env_id}", "ready",
                            f"kind={data['kind']}, platform={data['platform']}, host={data.get('host', '—')}", path))
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            if path.stem not in referenced:
                checks.append(check(f"environment:{path.stem}", "unknown", "файл не указан в профиле", path, A_ENV_UNREFERENCED))
    return checks, data_by_id


def stack_entry(stack: str | None) -> tuple | None:
    if stack in JS_STACKS:
        stack = "javascript"
    return next((item for item in STACKS if item[1] == stack), None)


def stand_check(root: Path, stand: str, profile: dict, environments: dict[str, dict]) -> dict:
    name = f"stand:{stand}"
    if stand not in PLATFORMS:
        return check(name, "incompatible", f"неизвестная платформа; допустимы {', '.join(PLATFORMS)}", PROFILE_REL, A_STAND_MATRIX)
    platforms = profile.get("platforms") if isinstance(profile.get("platforms"), list) else []
    matrix = {item.get("platform") for item in platforms if isinstance(item, dict)}
    if stand not in matrix:
        return check(name, "incompatible", "платформа не входит в матрицу проекта", PROFILE_REL, A_STAND_MATRIX)
    machine = STAND_OS[stand]
    matches = [(env_id, data) for env_id, data in environments.items()
               if data.get("kind") == "stand" and data.get("platform") == machine]
    if not matches:
        return check(name, "missing", f"стенд не описан: нет окружения kind=stand, platform={machine}", root / ENV_DIR_REL, A_STAND_ENV)
    env_id, data = matches[0]
    source = root / ENV_DIR_REL / f"{env_id}.json"
    if not data.get("host") or data.get("access") in (None, "none"):
        return check(name, "incompatible", f"у стенда `{env_id}` не указаны host или access", source, A_STAND_ACCESS)
    return check(name, "ready",
                 f"стенд `{env_id}`: host {data['host']}, доступ {data['access']}; состояние проверяется инструментами стенда",
                 source)


def doctor(root: Path, build: bool, ci: bool, stand: str | None) -> dict:
    checks: list[dict] = []
    profile, errors, read_error = load_profile(root)
    if profile is None:
        checks.append(check("profile", "missing", f"{PROFILE_REL}: {read_error}", root / PROFILE_REL, A_PROFILE_INIT))
        profile = {}
    elif errors:
        checks.append(check("profile", "incompatible", "; ".join(errors[:8]), root / PROFILE_REL, A_PROFILE_FIX))
    else:
        checks.append(check("profile", "ready", "профиль соответствует схеме", root / PROFILE_REL))
    env_checks, environments = environment_checks(root, profile)
    checks += env_checks
    development = profile.get("development") if isinstance(profile.get("development"), dict) else {}
    stack = development.get("stack")
    entry = stack_entry(stack)
    if stack in (None, "other") or entry is None:
        checks.append(check("stack", "unknown", "стек не определён профилем", root / PROFILE_REL, A_STACK))
    else:
        marker = entry[0]
        if (root / marker).is_file():
            checks.append(check("stack", "ready", f"файл сборки {marker}", root / marker))
        else:
            checks.append(check("stack", "missing", f"в корне проекта нет файла сборки {marker}", root / marker, A_STACK))
        pins = development.get("versions") if isinstance(development.get("versions"), dict) else {}
        declared = project_requirements(root, stack)
        tools = list(entry[3])
        if stack in JS_STACKS:
            manager = development.get("buildSystem") if development.get("buildSystem") in MANAGERS else package_manager(root)
            tools = ["node", manager]
        for tool in tools:
            if isinstance(pins.get(tool), str):
                requirement, requirement_source = pins[tool], "профиль"
            elif tool in declared:
                requirement, requirement_source = declared[tool]
            else:
                requirement, requirement_source = None, None
            checks.append(tool_check(tool, requirement, requirement_source))
        locks = LOCKS.get(stack, ())
        present = [lock for lock in locks if (root / lock).is_file()]
        if present:
            checks.append(check("lock", "ready", f"lock-файл {present[0]}", root / present[0]))
        elif locks:
            checks.append(check("lock", "unknown", f"lock-файл не найден ({', '.join(locks)})", root, A_LOCK))
    components = profile.get("components") if isinstance(profile.get("components"), list) else []
    for component in components:
        if not isinstance(component, dict):
            continue
        component_entry = stack_entry(component.get("stack"))
        path = root / str(component.get("path", ""))
        marker = component_entry[0] if component_entry else None
        if marker is None:
            checks.append(check(f"component:{component.get('id')}", "unknown", f"стек {component.get('stack')} не распознан", path, A_STACK))
        elif (path / marker).is_file():
            checks.append(check(f"component:{component.get('id')}", "ready", f"файл сборки {marker}", path / marker))
        else:
            checks.append(check(f"component:{component.get('id')}", "missing", f"нет файла сборки {marker}", path / marker, A_STACK))
    git = git_info(root)
    repositories = profile.get("repositories") if isinstance(profile.get("repositories"), list) else []
    product_repo_entry = next((item for item in repositories if isinstance(item, dict) and item.get("role") == "product"),
                              repositories[0] if repositories and isinstance(repositories[0], dict) else None)
    product_id = (profile.get("product") or {}).get("id") if isinstance(profile.get("product"), dict) else None
    docs_repository = find_product_repository(root, product_id)
    hosting = profile.get("hosting") if isinstance(profile.get("hosting"), dict) else {}
    if hosting:
        # Продуктовая организация объявлена: продуктовый репозиторий обязателен.
        if docs_repository is not None:
            checks.append(check("product-repository", "ready",
                                f"продуктовый репозиторий {docs_repository.name}", docs_repository / "product.yaml"))
        else:
            checks.append(check("product-repository", "missing", "продуктовый репозиторий не найден в корне проекта",
                                root, A_PRODUCT_REPO))
        checks.append(check("hosting-organization", "ready",
                            f"организация {hosting.get('organization')}, приватность: {hosting.get('private', True)}",
                            root / PROFILE_REL))
    elif hosting:
        checks.append(check("hosting-organization", "unknown", "организация хостинга не задана профилем",
                            root / PROFILE_REL, A_HOSTING_UNKNOWN))
    if not git["repository"]:
        checks.append(check("repository", "missing", "в корне проекта нет `.git`", root / ".git", A_REPO))
    else:
        remote = (product_repo_entry or {}).get("remote", "origin")
        if remote in git["remotes"]:
            checks.append(check("repository", "ready", f"ветка {git['branch'] or '—'}, remote {remote} → {git['remotes'][remote]}",
                                root / ".git"))
        else:
            checks.append(check("repository", "incompatible", f"remote `{remote}` не настроен; есть: {', '.join(git['remotes']) or 'нет'}",
                                root / ".git", A_REMOTE))
    ci_profile = profile.get("ci") if isinstance(profile.get("ci"), dict) else {}
    provider = ci_profile.get("provider")
    if ci or provider not in (None, "none"):
        if provider == "none":
            checks.append(check("ci", "incompatible", "профиль не требует CI", root / PROFILE_REL, A_CI_NONE))
        elif provider is None:
            checks.append(check("ci", "unknown", "провайдер CI не задан профилем", root / PROFILE_REL, A_CI_UNKNOWN))
        else:
            paths = CI_PATHS.get(provider, ())
            found = [path for path in paths if (root / path).exists()]
            if found:
                checks.append(check("ci", "ready", f"{provider}: {found[0]}", root / found[0]))
            else:
                checks.append(check("ci", "missing", f"{provider}: нет {', '.join(str(path) for path in paths)}", root, A_CI))
    if build:
        commands = development.get("commands") if isinstance(development.get("commands"), dict) else {}
        if isinstance(commands.get("build"), str) and commands["build"].strip():
            checks.append(check("build-command", "ready", "команда сборки задана профилем (не выполняется)", root / PROFILE_REL))
        else:
            checks.append(check("build-command", "missing", "в профиле нет команды сборки", root / PROFILE_REL, A_BUILD))
    if stand:
        checks.append(stand_check(root, stand, profile, environments))
    blockers = [item["name"] for item in checks if item["status"] in ("missing", "incompatible")]
    statuses = {item["status"] for item in checks}
    status = ("incompatible" if "incompatible" in statuses else "missing" if "missing" in statuses
              else "unknown" if "unknown" in statuses else "ready")
    limit = ci_profile.get("maxActiveStands")
    explicit = isinstance(limit, int) and not isinstance(limit, bool)
    limits = {"maxActiveStands": limit if explicit else 1, "source": "profile" if explicit else "default"}
    platforms = profile.get("platforms") if isinstance(profile.get("platforms"), list) else []
    return {"ok": not blockers, "operation": "doctor", "root": str(root), "status": status, "checks": checks,
            "blockers": blockers, "limits": limits,
            "summary": {"product": (profile.get("product") or {}).get("id") if isinstance(profile.get("product"), dict) else None,
                        "profile": profile.get("profile"), "stack": stack,
                        "platforms": [item.get("platform") for item in platforms if isinstance(item, dict)]}}


def init(root: Path, profile_file: str | None, force: bool) -> dict:
    target = root / PROFILE_REL
    if target.exists() and not force:
        return {"ok": False, "operation": "init", "status": "refused",
                "detail": f"{PROFILE_REL} уже существует; для замены укажи --force", "profile": None}
    if profile_file:
        profile, read_error = read_json(Path(profile_file))
        if not isinstance(profile, dict):
            return {"ok": False, "operation": "init", "status": "missing",
                    "detail": f"профиль не прочитан: {read_error}", "profile": None}
    else:
        profile = detect(root)["proposed"]
    schema, schema_error = read_json(PROJECT_SCHEMA)
    errors = validate(profile, schema) if isinstance(schema, dict) else [f"схема профиля недоступна: {schema_error}"]
    if errors:
        return {"ok": False, "operation": "init", "status": "incompatible", "detail": "; ".join(errors[:8]),
                "proposed": profile, "profile": None}
    target.parent.mkdir(parents=True, exist_ok=True)
    state = root / STATE_REL
    state.mkdir(parents=True, exist_ok=True)
    gitignore = state / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text("*\n!.gitignore\n", encoding="utf-8")
    target.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    notes = [f"окружение `{env_id}` указано в профиле, но файла {ENV_DIR_REL / (env_id + '.json')} нет"
             for env_id in profile.get("environments", []) if not (root / ENV_DIR_REL / f"{env_id}.json").is_file()]
    return {"ok": True, "operation": "init", "status": "ready", "path": str(target), "profile": profile, "notes": notes}


def show(root: Path) -> dict:
    profile, errors, read_error = load_profile(root)
    if profile is None:
        return {"ok": False, "operation": "show", "status": "missing", "detail": f"{PROFILE_REL}: {read_error}", "profile": None}
    environments, _ = environment_checks(root, profile)
    return {"ok": not errors, "operation": "show", "status": "incompatible" if errors else "ready",
            "detail": "; ".join(errors[:8]) or None, "profile": profile, "environments": environments}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("operation", choices=("detect", "init", "show", "doctor"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--profile", default=None, help="файл профиля для init")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--ci", action="store_true")
    parser.add_argument("--stand", default=None)
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if args.operation == "detect":
        return emit(detect(root))
    if args.operation == "init":
        return emit(init(root, args.profile, args.force))
    if args.operation == "show":
        return emit(show(root))
    return emit(doctor(root, args.build, args.ci, args.stand))


if __name__ == "__main__":
    raise SystemExit(main())
