#!/usr/bin/env python3
"""Артефакты продуктового заказа: регистрация, проверка и переходы.

Операции:
    product init     — создать паспорт продукта и структуру репозитория;
    product detect   — определить продукт и продуктовый репозиторий в корне проекта;
    product doctor   — проверить паспорт, репозиторий и состав компонентов;
    order create     — зарегистрировать заказ и создать его каталог с шаблонами;
    order list       — перечислить заказы с их состоянием;
    order show       — показать заказ и состояние его артефактов;
    order validate   — проверить комплектность документов и трассировку;
    order advance    — перевести заказ в следующее состояние по контракту;
    order resume     — определить состояние заказа по фактическим артефактам;
    artifact create  — создать недостающий документ заказа из шаблона;
    artifact validate — проверить документ заказа.

Скрипт работает с файлами: он не обращается к сети и не публикует ничего. Публикация — `developer-git`.

Использование:
    python3 office-sdd/scripts/sdd.py product detect --root .
    python3 office-sdd/scripts/sdd.py product init --root . --id delivery --name "Delivery" --org delivery
    python3 office-sdd/scripts/sdd.py order create --root . --id 2026-12-01_ui-refactoring --scale medium --type feature
    python3 office-sdd/scripts/sdd.py order list --root .
    python3 office-sdd/scripts/sdd.py order validate --root . --id 2026-12-01_ui-refactoring
    python3 office-sdd/scripts/sdd.py order advance --root . --id 2026-12-01_ui-refactoring --status designing
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli  # noqa: E402

SKILL = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL / "templates"
PRODUCT_DIR = "product-{id}"
PRODUCT_REL = "docs"  # заменяется на путь к продуктовому репозиторию
FEATURES_REL = "features"
REVERSE_REL = "reverse"
ID_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_([a-z0-9]+(?:-[a-z0-9]+)*)$")
SCALES = ("small", "medium", "large")
TYPES = ("feature", "reverse")
STATUSES = ("received", "clarifying", "researching", "designing", "ready", "implementing",
            "verifying", "accepted", "blocked", "cancelled")
TERMINAL = ("accepted", "cancelled")
# Переходы контракта: состояние → состояния, в которые переход разрешён.
TRANSITIONS = {
    "received": ("clarifying", "cancelled", "blocked"),
    "clarifying": ("researching", "designing", "cancelled", "blocked"),
    "researching": ("designing", "cancelled", "blocked"),
    "designing": ("ready", "researching", "cancelled", "blocked"),
    "ready": ("implementing", "designing", "cancelled", "blocked"),
    "implementing": ("verifying", "designing", "cancelled", "blocked"),
    "verifying": ("accepted", "implementing", "cancelled", "blocked"),
    "blocked": ("received", "clarifying", "researching", "designing", "ready", "implementing", "verifying", "cancelled"),
    "accepted": ("cancelled",),
    "cancelled": (),
}
# Обязательный документ по состоянию.
REQUIRED_BY_STATUS = {
    "received": ("intent.md",),
    "clarifying": ("intent.md",),
    "researching": ("intent.md",),
    "designing": ("intent.md", "specs.md"),
    "ready": ("intent.md", "proposal.md", "specs.md", "tasks.md"),
    "implementing": ("intent.md", "proposal.md", "specs.md", "tasks.md"),
    "verifying": ("intent.md", "proposal.md", "specs.md", "tasks.md", "evidence"),
    "accepted": ("intent.md", "proposal.md", "specs.md", "tasks.md", "report.md"),
}
# Комплект документов по масштабу: обязательные файлы заказа.
KIT = {
    "small": ("intent.md", "specs.md", "report.md"),
    "medium": ("intent.md", "proposal.md", "specs.md", "tasks.md", "report.md"),
    "large": ("intent.md", "proposal.md", "specs.md", "tasks.md", "report.md"),
}
FR_RE = re.compile(r"\bFR-(\d{3})\b")
AC_RE = re.compile(r"\bAC-(\d{3})\b")
TASK_RE = re.compile(r"\bT-(\d{3})\b")
VERDICT_RE = re.compile(r"\b(PASS|FAIL|UNVERIFIED)\b")
# Строка вердикта: идентификатор требования или критерия, вердит в своей колонке и без плейсхолдеров.
VERDICT_ROW_RE = re.compile(r"^\|.*\b(?:FR|AC)-\d{3}\b.*\|\s*(?:PASS|FAIL|UNVERIFIED)\s*\|.*$", re.M)
# Плейсхолдер шаблона: незаполненное место документа.
PLACEHOLDER_RE = re.compile(r"<[^>\n]{2,}>")
FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)


# --- вспомогательное ---

def parse_frontmatter(text: str) -> tuple[dict, str]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    data: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, _, value = line.partition(":")
            data[key.strip()] = value.strip().strip('"').strip("'")
    return data, match.group(2)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def product_repo(root: Path, product_id: str | None = None) -> Path | None:
    """Продуктовый репозиторий: каталог `product-<id>` рядом с корнем проекта."""
    if product_id:
        candidate = root / PRODUCT_DIR.format(id=product_id)
        return candidate if candidate.is_dir() else None
    for child in sorted(root.iterdir()) if root.is_dir() else []:
        if child.is_dir() and child.name.startswith("product-"):
            return child
    return None

def load_product_yaml(path: Path) -> dict:
    """Чтение `product.yaml`: только плоская структура, без внешних модулей."""
    text = read_text(path)
    data: dict = {}
    current_section: str | None = None
    current_item: dict | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if indent == 0 and stripped.endswith(":") and ":" in stripped:
            current_section = stripped[:-1].strip()
            data[current_section] = [] if current_section == "repositories" else {}
            current_item = None
            continue
        if indent == 0 and ":" in stripped:
            key, _, value = stripped.partition(":")
            data[key.strip()] = value.strip().strip('"').strip("'")
            current_section = None
            current_item = None
            continue
        if current_section == "repositories" and stripped.startswith("- "):
            current_item = {}
            data[current_section].append(current_item)
            stripped = stripped[2:].strip()
        if current_item is not None and ":" in stripped:
            key, _, value = stripped.partition(":")
            current_item[key.strip()] = value.strip().strip('"').strip("'")
            continue
        if current_section and isinstance(data.get(current_section), dict) and ":" in stripped:
            key, _, value = stripped.partition(":")
            data[current_section][key.strip()] = value.strip().strip('"').strip("'")
    return data


def unlinked_requirements(proposal_text: str) -> list[str]:
    """Требования, у которых в своём разделе нет критерия приёмки.

    Связь проверяется по разделу требования: текст от заголовка `### FR-001` до следующего
    заголовка любого уровня. Итоговая таблица критериев в конце документа такую связь
    не подтверждает.
    """
    orphan: list[str] = []
    for match in re.finditer(r"^###\s+(FR-\d{3})\b", proposal_text, flags=re.M):
        tail = proposal_text[match.end():]
        stop = re.search(r"^#{1,6}\s", tail, flags=re.M)
        body = tail[:stop.start()] if stop else tail
        if not AC_RE.search(body):
            orphan.append(match.group(1)[3:])
    return sorted(orphan)


def order_dir(root: Path, order_id: str, order_type: str, product: Path | None = None) -> Path:
    base = FEATURES_REL if order_type == "feature" else REVERSE_REL
    parent = product if product else root
    return parent / base / order_id


def resolve_product(root: Path, product_id: str | None = None) -> Path | None:
    """Продуктовый репозиторий: корень проекта, если это он, иначе каталог `product-<id>` рядом."""
    if (root / "product.yaml").is_file():
        return root
    if product_id:
        candidate = root / PRODUCT_DIR.format(id=product_id)
        return candidate if candidate.is_dir() else None
    return product_repo(root)


def order_meta(root: Path, order_id: str, product: Path | None = None) -> dict | None:
    """Метаданные заказа из `intent.md`; None — заказ не найден."""
    parent = product if product else root
    for base in (FEATURES_REL, REVERSE_REL):
        directory = parent / base / order_id
        intent = directory / "intent.md"
        if not intent.is_file():
            continue
        data, _ = parse_frontmatter(read_text(intent))
        return {"id": data.get("id", order_id), "type": data.get("type", "feature" if base == FEATURES_REL else "reverse"),
                "scale": data.get("scale", "medium"), "status": data.get("status", "received"),
                "product": data.get("product"), "created": data.get("created"), "ui": data.get("ui", "false"),
                "path": str(directory), "dir": directory}
    return None


def all_orders(root: Path, product: Path | None = None) -> list[dict]:
    found: list[dict] = []
    parent = product if product else root
    for base, kind in ((FEATURES_REL, "feature"), (REVERSE_REL, "reverse")):
        directory = parent / base
        if not directory.is_dir():
            continue
        for child in sorted(directory.iterdir()):
            if not child.is_dir() or not ID_RE.match(child.name):
                continue
            data, _ = parse_frontmatter(read_text(child / "intent.md"))
            found.append({"id": data.get("id", child.name), "type": data.get("type", kind),
                          "scale": data.get("scale", "medium"), "status": data.get("status", "received"),
                          "product": data.get("product"), "created": data.get("created"),
                          "ui": data.get("ui", "false"),
                          "path": str(child), "dir": child})
    return found


def kit_for(order: dict) -> tuple[str, ...]:
    """Комплект документов: по масштабу; для reverse уточняется наличие реализации."""
    scale = order.get("scale", "medium")
    kit = KIT.get(scale, KIT["medium"])
    if order.get("type") == "reverse":
        directory = order["dir"]
        if (directory / "as-is").is_dir() or (directory / "as-is.md").is_file():
            kit = tuple(item for item in kit if item != "proposal.md") + ("proposal.md",)
    return kit


def document_state(order: dict) -> dict:
    """Фактическое состояние заказа по наличию документов."""
    directory: Path = order["dir"]
    present = sorted(item.name for item in directory.glob("*.md")) if directory.is_dir() else []
    for extra in ("as-is", "evidence", "prototype", "diagrams"):
        if (directory / extra).is_dir():
            present.append(extra + "/")
    kit = kit_for(order)
    missing = [item for item in kit if item not in present and not any(
        item == name.rstrip("/") or name.startswith(item.rstrip("/") + "/") for name in present)]
    return {"present": present, "required": list(kit), "missing": missing}


# --- операции ---

def op_product_detect(op, args) -> None:
    root = op.root
    profile_path = root / ".harness" / "project.json"
    product_id = None
    if profile_path.is_file():
        try:
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            product_id = (profile.get("product") or {}).get("id")
        except (OSError, json.JSONDecodeError):
            profile = {}
    else:
        profile = {}
    repository = product_repo(root, product_id)
    if profile_path.is_file():
        op.check("profile", True, str(profile_path))
    else:
        op.note("profile", "info", "профиль проекта не найден: заполнить через office-project")
    op.check("product-repository", repository is not None,
             str(repository) if repository else "продуктовый репозиторий не найден в корне проекта")
    if repository:
        passport = repository / "product.yaml"
        data = load_product_yaml(passport) if passport.is_file() else {}
        op.check("passport", passport.is_file(), str(passport) if passport.is_file() else "product.yaml не найден")
        op.artifact(passport) if passport.is_file() else None
        op.note("components", "info", f"компонентов в паспорте: {len(data.get('repositories') or [])}")
    op.evidence("detect", str(root), "обнаружение продукта в корне проекта")


def op_product_init(op, args) -> None:
    root = op.root
    if not args.id or not re.match(r"^[a-z][a-z0-9-]{1,30}$", args.id):
        op.blocker("bad-product-id", f"идентификатор продукта «{args.id}» неверен",
                   "использовать строчные латинские буквы, цифры и дефис")
        op.guard()
        return
    repository = root / PRODUCT_DIR.format(id=args.id)
    # Проектом может быть сам клон продукта: тогда инициализация идёт на месте, а не вложенным каталогом.
    target = root if (root / "product.yaml").is_file() or root.name == repository.name else repository
    passport = target / "product.yaml"
    if target.exists():
        # Каталог уже есть: это подключение существующего клона — паспорт и разделы достраиваются.
        created = []
        if not passport.is_file():
            if op.dry_run:
                op.note("dry-run", "info", f"был бы создан {passport}")
                return
            passport.write_text(read_text(TEMPLATES / "product" / "product.yaml").replace("example", args.id)
                                .replace("<краткое назначение продукта>", args.name or args.id), encoding="utf-8")
            op.change(str(passport), "created")
            created.append(passport)
        readme = target / "README.md"
        if not readme.is_file():
            if op.dry_run:
                op.note("dry-run", "info", f"был бы создан {readme}")
                return
            readme.write_text(read_text(TEMPLATES / "product" / "README.md").replace("<Продукт>", args.name or args.id),
                              encoding="utf-8")
            op.change(str(readme), "created")
            created.append(readme)
        for sub in (FEATURES_REL, REVERSE_REL, "adr", "docs"):
            directory = target / sub
            if directory.is_dir():
                continue
            if op.dry_run:
                op.note("dry-run", "info", f"был бы создан {directory}")
                return
            directory.mkdir(parents=True, exist_ok=True)
            op.change(str(directory), "created")
        for item in created:
            op.artifact(item)
        op.check("product-repository", True, f"каталог есть: {target}")
        op.note("idempotent", "info", "существующий клон не перезаписан; недостающие файлы достроены")
        return
    if op.dry_run:
        op.note("dry-run", "info", f"будет создан {target}")
        return
    target.mkdir(parents=True, exist_ok=False)
    for sub in (FEATURES_REL, REVERSE_REL, "adr", "docs"):
        (target / sub).mkdir(parents=True, exist_ok=True)
    passport = target / "product.yaml"
    template = read_text(TEMPLATES / "product" / "product.yaml")
    passport.write_text(template.replace("example", args.id).replace("<краткое назначение продукта>", args.name or args.id),
                        encoding="utf-8")
    readme = target / "README.md"
    readme.write_text(read_text(TEMPLATES / "product" / "README.md").replace("<Продукт>", args.name or args.id),
                       encoding="utf-8")
    op.change(str(passport), "created")
    op.change(str(readme), "created")
    op.artifact(passport)
    op.artifact(readme)
    op.check("product-repository", True, str(target))
    op.note("organization", "info", f"организацию и удалённые репозитории создаёт developer-git: {args.org or args.id}")


def op_product_doctor(op, args) -> None:
    root = op.root
    repository = product_repo(root, args.product)
    if repository is None:
        op.check("product-repository", False, "продуктовый репозиторий не найден")
        op.note("action", "info", "создать продукт: `sdd.py product init --id <id> --apply`")
        return
    passport = repository / "product.yaml"
    data = load_product_yaml(passport)
    product = data.get("product") if isinstance(data.get("product"), dict) else {}
    hosting = data.get("hosting") if isinstance(data.get("hosting"), dict) else {}
    repositories = data.get("repositories") if isinstance(data.get("repositories"), list) else []
    op.check("passport", passport.is_file(), str(passport))
    op.check("product-id", bool(product.get("id")), str(product.get("id") or "идентификатор не задан"))
    op.check("organization", bool(hosting.get("organization")), str(hosting.get("organization") or "организация не задана"))
    op.check("private", hosting.get("private") is not False, "приватность: " + str(hosting.get("private", True)))
    op.check("components", bool(repositories), f"компонентов в паспорте: {len(repositories)}")
    for sub in ("features", "reverse", "adr", "docs"):
        op.note(f"dir:{sub}", "info", f"{sub}: {'есть' if (repository / sub).is_dir() else 'нет'}")
    op.evidence("doctor", str(repository), "проверка паспорта продукта")


def op_order_create(op, args) -> None:
    root = op.root
    match = ID_RE.match(args.id or "")
    if not match:
        op.blocker("bad-order-id", f"идентификатор заказа «{args.id}» неверен",
                   "формат: YYYY-MM-DD_english-kebab-case")
        op.guard()
        return
    if args.scale not in SCALES:
        op.blocker("bad-scale", f"масштаб «{args.scale}» неверен", "допустимы: " + ", ".join(SCALES))
        op.guard()
        return
    if args.type not in TYPES:
        op.blocker("bad-type", f"тип «{args.type}» неверен", "допустимы: " + ", ".join(TYPES))
        op.guard()
        return
    product = resolve_product(root, args.product)
    if product is None:
        op.check("product-repository", False, "продуктовый репозиторий не найден")
        op.blocker("product-repository-missing", "в корне проекта нет каталога product-<id> с product.yaml",
                   "создать продукт: `sdd.py product init --id <id> --apply`")
        op.guard()
        return
    directory = order_dir(root, args.id, args.type, product)
    if directory.exists():
        op.check("order", True, f"заказ уже зарегистрирован: {directory}")
        op.note("idempotent", "info", "существующий заказ не перезаписан; продолжение — в этом же каталоге")
        return
    if op.dry_run:
        op.note("dry-run", "info", f"будет создан {directory}")
        return
    directory.mkdir(parents=True, exist_ok=False)
    kit = "small" if args.scale == "small" else "feature"
    files = {"intent.md", "specs.md", "report.md"} if args.scale == "small" else \
            {"intent.md", "proposal.md", "specs.md", "tasks.md", "report.md"}
    for name in sorted(files):
        template = TEMPLATES / kit / name
        if not template.is_file():
            continue
        target = directory / name
        target.write_text(read_text(template), encoding="utf-8")
        op.change(str(target), "created")
        op.artifact(target)
    intent = directory / "intent.md"
    data, _ = parse_frontmatter(read_text(intent))
    updates = {"schema_version": "1", "id": args.id, "type": args.type, "scale": args.scale,
               "status": "received", "created": args.created or match.group(1),
               "ui": "true" if args.ui else "false"}
    if args.product:
        updates["product"] = args.product
    if data:
        body = read_text(intent)
        head = "---\n" + "".join(f"{key}: {value}\n" for key, value in updates.items()) + "---\n"
        body = FRONTMATTER_RE.sub(lambda _m: head, body, count=1)
        intent.write_text(body, encoding="utf-8")
        op.artifact(intent)
    branch = f"{'feature' if args.type == 'feature' else 'reverse'}/{args.id}"
    op.check("order", True, str(directory))
    op.note("branch", "info", f"ветка заказа: {branch}")
    op.note("publish", "info", "публикация — developer-git: коммит и push в ветку заказа")


def op_order_list(op, args) -> None:
    product = resolve_product(op.root, args.product)
    orders = all_orders(op.root, product)
    op.check("orders", True, f"заказов: {len(orders)}")
    for item in orders:
        op.note(f"order:{item['id']}", "info",
                f"{item['id']} — {item['status']}, {item['scale']}, {item['type']}: {item['path']}")


def find_order(root: Path, product: Path | None, order_id: str | None) -> dict | None:
    """Заказ по идентификатору; без него — единственный активный (не принятый и не отменённый)."""
    if order_id:
        return order_meta(root, order_id, product)
    active = [item for item in all_orders(root, product) if item.get("status") not in TERMINAL]
    if len(active) == 1:
        return active[0]
    return None


def op_order_show(op, args) -> None:
    product = resolve_product(op.root, args.product)
    order = find_order(op.root, product, args.id)
    if order is None:
        op.check("order", False, f"заказ «{args.id}» не найден")
        op.blocker("order-missing", f"заказ «{args.id}» не найден", "создать: `sdd.py order create`")
        op.guard()
        return
    state = document_state(order)
    op.check("order", True, order["path"])
    op.note("status", "info", order.get("status", "received"))
    op.note("present", "info", ", ".join(state["present"]) or "нет документов")
    op.note("missing", "info" if not state["missing"] else "blocked",
            ", ".join(state["missing"]) or "комплект полон")
    op.evidence("order", order["path"], f"заказ {order['id']}")


def op_order_validate(op, args) -> None:
    product = resolve_product(op.root, args.product)
    order = find_order(op.root, product, args.id)
    if order is None:
        op.check("order", False, f"заказ «{args.id}» не найден")
        op.blocker("order-missing", f"заказ «{args.id}» не найден", "создать: `sdd.py order create`")
        op.guard()
        return
    directory: Path = order["dir"]
    state = document_state(order)
    for name in state["required"]:
        ok = name not in state["missing"]
        op.check(f"document:{name}", ok, "на месте" if ok else "отсутствует")
    intent_text = read_text(directory / "intent.md")
    proposal_text = read_text(directory / "proposal.md")
    specs_text = read_text(directory / "specs.md")
    tasks_text = read_text(directory / "tasks.md")
    report_text = read_text(directory / "report.md")
    requirements = set(FR_RE.findall(proposal_text))
    criteria = set(AC_RE.findall(proposal_text))
    tasks = set(TASK_RE.findall(tasks_text))
    if requirements:
        op.check("requirements", bool(criteria), f"требований FR: {len(requirements)}, критериев AC: {len(criteria)}")
        orphan = unlinked_requirements(proposal_text)
        op.check("criteria-cover", not orphan, "каждое требование связано с критерием" if not orphan
                 else "без критерия: " + ", ".join(f"FR-{item}" for item in orphan))
    else:
        op.note("requirements", "info", "FR не найдены в proposal.md")
    if tasks:
        op.note("tasks", "info", f"задач: {len(tasks)}")
    if report_text:
        verdicts = set(VERDICT_RE.findall(report_text))
        op.check("verdicts", bool(verdicts), "вердикты: " + (", ".join(sorted(verdicts)) or "нет"))
    scale = order.get("scale", "medium")
    ui_needed = args.ui or order.get("ui") == "true"
    if ui_needed:
        has_prototype = (directory / "prototype" / "index.html").is_file()
        op.check("prototype", has_prototype, "прототип на месте" if has_prototype else "прототип обязателен")
    else:
        op.note("prototype", "info", "заказ не объявляет интерфейс: прототип не обязателен")
    if scale != "small" and not proposal_text:
        op.check("proposal", False, "proposal.md обязателен для medium и large")
    op.evidence("validate", order["path"], f"проверка заказа {order['id']}")


def op_order_advance(op, args) -> None:
    product = resolve_product(op.root, args.product)
    order = find_order(op.root, product, args.id)
    if order is None:
        op.check("order", False, f"заказ «{args.id}» не найден")
        op.blocker("order-missing", f"заказ «{args.id}» не найден", "создать: `sdd.py order create`")
        op.guard()
        return
    current = order.get("status", "received")
    target = args.status
    if target not in STATUSES:
        op.blocker("bad-status", f"состояние «{target}» неизвестно", "допустимы: " + ", ".join(STATUSES))
        op.guard()
        return
    if target not in TRANSITIONS.get(current, ()):
        op.blocker("bad-transition", f"переход {current} → {target} не разрешён",
                   "разрешено: " + (", ".join(TRANSITIONS.get(current, ())) or "нет"))
        op.guard()
        return
    directory: Path = order["dir"]
    intent = directory / "intent.md"
    data, _ = parse_frontmatter(read_text(intent))
    if data:
        body = read_text(intent)
        match = FRONTMATTER_RE.match(body)
        if match:
            head = re.sub(r"^status: .*$", f"status: {target}", match.group(1), flags=re.M)
            updated = f"---\n{head}\n---\n{match.group(2)}"
        else:
            updated = body
        if op.dry_run:
            op.note("dry-run", "info", f"состояние будет: {current} → {target}")
            return
        intent.write_text(updated, encoding="utf-8")
        op.change(str(intent), "updated")
        op.artifact(intent)
    op.check("transition", True, f"{current} → {target}")
    op.note("publish", "info", "после перехода — коммит и push в ветку заказа: developer-git")


def filled(path: Path) -> bool:
    """Заполнен ли документ: в нём не осталось плейсхолдеров шаблона."""
    if not path.is_file():
        return False
    return not PLACEHOLDER_RE.search(read_text(path))


def actual_state(order: dict) -> str:
    """Состояние заказа по фактическим артефактам.

    Порядок — по контракту заказа: заполненный артефакт следующего состояния означает, что предыдущее
    пройдено. Незаполненный шаблон этапом не считается. `report.md` с заполненными вердиктами означает
    приёмку.
    """
    directory: Path = order["dir"]
    evidence = (directory / "evidence").is_dir()
    if filled(directory / "report.md"):
        report = read_text(directory / "report.md")
        rows = [line for line in VERDICT_ROW_RE.findall(report) if "<" not in line]
        return "accepted" if rows else "verifying"
    if evidence:
        return "verifying"
    if filled(directory / "tasks.md"):
        return "ready"
    if filled(directory / "specs.md"):
        return "designing"
    if filled(directory / "proposal.md"):
        return "clarifying"
    return "received"


def op_order_resume(op, args) -> None:
    product = resolve_product(op.root, args.product)
    order = find_order(op.root, product, args.id)
    if order is None:
        op.check("order", False, f"заказ «{args.id}» не найден")
        op.blocker("order-missing", f"заказ «{args.id}» не найден", "создать: `sdd.py order create`")
        op.guard()
        return
    directory: Path = order["dir"]
    state = document_state(order)
    declared = order.get("status", "received")
    actual = actual_state(order)
    op.check("order", True, order["path"])
    op.note("declared", "info", f"объявлено: {declared}")
    op.note("actual", "info", f"по факту: {actual}")
    op.note("missing", "info" if not state["missing"] else "blocked", ", ".join(state["missing"]) or "комплект полон")
    op.note("next", "info", f"следующий этап: {actual}")
    op.evidence("resume", order["path"], f"состояние заказа {order['id']}")


def op_artifact_create(op, args) -> None:
    product = resolve_product(op.root, args.product)
    order = find_order(op.root, product, args.id)
    if order is None:
        op.check("order", False, f"заказ «{args.id}» не найден")
        op.blocker("order-missing", f"заказ «{args.id}» не найден", "создать: `sdd.py order create`")
        op.guard()
        return
    name = args.name
    if not name.endswith(".md"):
        name += ".md"
    directory: Path = order["dir"]
    target = directory / name
    if target.exists():
        op.check("artifact", True, f"документ уже есть: {target}")
        op.note("idempotent", "info", "существующий документ не перезаписан")
        return
    kit = "small" if order.get("scale") == "small" else "feature"
    template = TEMPLATES / kit / name
    if not template.is_file():
        op.blocker("no-template", f"нет шаблона для «{name}»",
                   f"доступные шаблоны: {', '.join(sorted(item.name for item in (TEMPLATES / kit).glob('*.md')))}")
        op.guard()
        return
    if op.dry_run:
        op.note("dry-run", "info", f"будет создан {target}")
        return
    target.write_text(read_text(template), encoding="utf-8")
    op.change(str(target), "created")
    op.artifact(target)
    op.check("artifact", True, str(target))


def op_artifact_validate(op, args) -> None:
    product = resolve_product(op.root, args.product)
    order = find_order(op.root, product, args.id)
    if order is None:
        op.check("order", False, f"заказ «{args.id}» не найден")
        op.blocker("order-missing", f"заказ «{args.id}» не найден", "создать: `sdd.py order create`")
        op.guard()
        return
    directory: Path = order["dir"]
    name = args.name if args.name.endswith(".md") else args.name + ".md"
    target = directory / name
    if not target.is_file():
        op.check("document", False, f"нет файла {name}")
        op.blocker("document-missing", f"в заказе нет «{name}»", f"создать: `sdd.py artifact create --name {name}`")
        op.guard()
        return
    text = read_text(target)
    op.check("document", True, str(target))
    op.check("not-empty", bool(text.strip()), "файл не пуст")
    headings = re.findall(r"^##\s+(.+)$", text, flags=re.M)
    op.note("headings", "info", f"разделов: {len(headings)}")
    if name == "intent.md":
        data, body = parse_frontmatter(text)
        for field in ("schema_version", "id", "type", "scale", "status", "created"):
            op.check(f"frontmatter:{field}", bool(data.get(field)), str(data.get(field) or "нет"))
        op.check("frontmatter:product", bool(data.get("product")), str(data.get("product") or "продукт не указан"))
    if name == "report.md":
        verdicts = set(VERDICT_RE.findall(text))
        op.check("verdicts", bool(verdicts), "вердикты: " + (", ".join(sorted(verdicts)) or "нет"))
        for section in ("Актуализация знаний продукта", "Вердикт"):
            op.check(f"section:{section}", section in text, section)
    op.evidence("artifact", str(target), f"проверка {name} заказа {order['id']}")


def add_arguments(parser) -> None:
    parser.add_argument("--id", default=None, help="идентификатор заказа или продукта")
    parser.add_argument("--name", default=None, help="название документа или продукта")
    parser.add_argument("--org", default=None, help="организация хостинга")
    parser.add_argument("--product", default=None, help="идентификатор продукта")
    parser.add_argument("--scale", default="medium", choices=SCALES, help="масштаб заказа")
    parser.add_argument("--type", default="feature", choices=TYPES, help="тип заказа")
    parser.add_argument("--status", default=None, choices=STATUSES, help="новое состояние заказа")
    parser.add_argument("--created", default=None, help="дата регистрации заказа")
    parser.add_argument("--ui", action="store_true", help="заказ затрагивает интерфейс")


HANDLERS = {
    ("product", "detect"): op_product_detect,
    ("product", "init"): op_product_init,
    ("product", "doctor"): op_product_doctor,
    ("order", "create"): op_order_create,
    ("order", "list"): op_order_list,
    ("order", "show"): op_order_show,
    ("order", "validate"): op_order_validate,
    ("order", "advance"): op_order_advance,
    ("order", "resume"): op_order_resume,
    ("artifact", "create"): op_artifact_create,
    ("artifact", "validate"): op_artifact_validate,
}
MUTATING = {("product", "init"), ("order", "create"), ("order", "advance"), ("artifact", "create")}
GROUPS = ("product", "order", "artifact")


def main() -> int:
    """Два уровня операций: `sdd.py <группа> <операция> [параметры]`.

    Разбор группы и операции — до общего разбора контракта: он принимает одну позиционную команду.
    """
    argv = sys.argv[1:]
    if len(argv) < 2 or argv[0] not in GROUPS:
        print("sdd.py: ожидается операция вида `product detect`, `order create`, `artifact validate`",
              file=sys.stderr)
        return 64
    group, action = argv[0], argv[1]
    if (group, action) not in HANDLERS:
        print(f"sdd.py: неизвестная операция «{group} {action}»", file=sys.stderr)
        return 64
    sys.argv = [sys.argv[0]] + argv[2:]
    handler = HANDLERS[(group, action)]
    return cli(f"sdd.{group}-{action}", lambda op, args: handler(op, args),
               mutating=(group, action) in MUTATING,
               description=__doc__, subcommands=(), arguments=add_arguments)


if __name__ == "__main__":
    raise SystemExit(main())
