#!/usr/bin/env python3
"""Проверка office-hire (W7.04): чистый проект, повторная установка, обновление со старой версии,
разные абсолютные пути, чужие файлы и профиль, удаление устаревших файлов только по lock, откат.

Установщик — `platform/office/bin/office-hire` из репозитория ядра (ai-native-deploy).
Харнесс подаётся локальным клоном с двумя ветками: `old` (прежняя версия + управляемый файл,
которого нет в новой) и `new` (текущая версия).

Запуск: python3 tests/office_hire_check.py [--out docs/processes/w7-04-office-hire.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = Path(os.environ.get("OFFICE_HIRE_BIN", "/data/projects/ai-native-deploy/platform/office/bin/office-hire"))
OLD_REF = os.environ.get("OFFICE_HIRE_OLD_REF", "b6b71f6")
LEGACY_SKILL = "skills/office/office-legacy/SKILL.md"


def run(command: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=600)


def tree(target: Path) -> dict[str, str]:
    """Относительный путь → sha256 содержимого для всех файлов каталога."""
    result = {}
    for item in sorted(target.rglob("*")):
        if item.is_file():
            result[str(item.relative_to(target))] = hashlib.sha256(item.read_bytes()).hexdigest()
    return result


def hire(project: Path, ref: str, remote: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"OFFICE_HARNESS_URL": str(remote), "OFFICE_PROJECT_DIR": str(project)})
    return run([str(INSTALLER), ref], cwd=project, env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print(("✓" if ok else "✗"), name, ("— " + detail) if detail else "", flush=True)

    with tempfile.TemporaryDirectory(prefix="w7-04-") as tmp:
        base = Path(tmp)
        remote = base / "harness-remote"
        run(["git", "clone", "-q", str(ROOT), str(remote)])
        run(["git", "config", "user.name", "w7-04"], cwd=remote)
        run(["git", "config", "user.email", "w7-04@example.invalid"], cwd=remote)
        run(["git", "branch", "-f", "new", "HEAD"], cwd=remote)
        run(["git", "checkout", "-q", "-B", "old", OLD_REF], cwd=remote)
        legacy = remote / LEGACY_SKILL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("---\nname: office-legacy\ndescription: Устаревший скилл прежней версии.\n---\n\n# Office legacy\n", encoding="utf-8")
        run(["git", "add", "-A"], cwd=remote)
        run(["git", "commit", "-q", "-m", "test: устаревший управляемый файл"], cwd=remote)
        old_tree = {k: v for k, v in tree(remote).items() if k.startswith(("agents/", "skills/", "automation/"))}
        run(["git", "checkout", "-q", "new"], cwd=remote)
        new_tree = {k: v for k, v in tree(remote).items() if k.startswith(("agents/", "skills/", "automation/"))}
        check("ветка old содержит устаревший управляемый файл", LEGACY_SKILL in old_tree and LEGACY_SKILL not in new_tree)

        # 1. Чистый проект
        clean = base / "clean"
        clean.mkdir()
        result = hire(clean, "new", remote)
        target = clean / ".opencode"
        installed = tree(target)
        expected = {k.replace("agents/", "agents/", 1): v for k, v in new_tree.items()}
        managed = {k: v for k, v in installed.items() if k != "harness.lock"}
        check("чистый проект: установлены все файлы харнесса", result.returncode == 0 and managed == expected,
              f"файлов {len(managed)} из {len(expected)}")
        agents = sorted(p.stem for p in (target / "agents").glob("*.md"))
        check("чистый проект: семь ролей", agents == ["designer", "developer", "meta", "methodologist", "monitoring", "pm", "reverse-engineer"], ", ".join(agents))
        lock = (target / "harness.lock").read_text(encoding="utf-8").split()
        check("lock перечисляет установленные файлы", sorted(lock) == sorted(new_tree), f"{len(lock)} записей")
        check("чистый проект: кроме управляемых файлов и lock ничего нет", set(installed) - set(expected) == {"harness.lock"})

        # 2. Повторная установка
        before = tree(target)
        result = hire(clean, "new", remote)
        check("повторная установка идемпотентна", result.returncode == 0 and tree(target) == before and "изменённых файлов" not in result.stdout)

        # 3. Чужие файлы и профиль
        foreign_skill = target / "skills" / "my-skill" / "SKILL.md"
        foreign_skill.parent.mkdir(parents=True)
        foreign_skill.write_text("---\nname: my-skill\ndescription: Чужой скилл проекта.\n---\n", encoding="utf-8")
        command = target / "commands" / "x.md"
        command.parent.mkdir(parents=True)
        command.write_text("# чужой файл\n", encoding="utf-8")
        profile = clean / ".harness" / "project.json"
        profile.parent.mkdir(parents=True)
        profile.write_text('{"product": {"id": "demo"}}\n', encoding="utf-8")
        readme = clean / "README.md"
        readme.write_text("чужой README\n", encoding="utf-8")
        foreign_before = {str(p): tree(p) if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in (foreign_skill, command, profile, readme)}
        result = hire(clean, "new", remote)
        foreign_after = {str(p): tree(p) if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in (foreign_skill, command, profile, readme)}
        check("чужие файлы и профиль не тронуты", result.returncode == 0 and foreign_before == foreign_after)
        check("чужой скилл не попал в lock", "skills/my-skill/SKILL.md" not in (target / "harness.lock").read_text(encoding="utf-8"))

        # 4. Обновление со старой версии
        upgrade = base / "upgrade"
        upgrade.mkdir()
        result = hire(upgrade, "old", remote)
        up_target = upgrade / ".opencode"
        check("установка старой версии", result.returncode == 0 and (up_target / "skills" / "office" / "office-legacy" / "SKILL.md").is_file())
        stale_foreign = up_target / "skills" / "office" / "office-legacy" / "extra.md"
        stale_foreign.write_text("чужой файл внутри устаревшего каталога\n", encoding="utf-8")
        keep = up_target / "skills" / "office" / "office-plans" / "SKILL.md"
        keep_before = hashlib.sha256(keep.read_bytes()).hexdigest()
        result = hire(upgrade, "new", remote)
        up_tree = tree(up_target)
        check("обновление: устаревший управляемый файл удалён", not (up_target / "skills" / "office" / "office-legacy" / "SKILL.md").exists()
              and "удалён skills/office/office-legacy/SKILL.md" in result.stdout)
        check("обновление: чужой файл в устаревшем каталоге сохранён", stale_foreign.is_file())
        check("обновление: общий управляемый файл приведён к новой версии",
              hashlib.sha256(keep.read_bytes()).hexdigest() != keep_before or keep_before == new_tree["skills/office/office-plans/SKILL.md"])
        check("обновление: состав управляемых файлов равен новой версии",
              {k: v for k, v in up_tree.items() if k != "harness.lock" and k != "skills/office/office-legacy/extra.md"} == expected)

        # 5. Разные абсолютные пути
        other = Path("/data/projects/w7-04-tmp/проект б")
        if other.exists():
            shutil.rmtree(other)
        other.mkdir(parents=True)
        result = hire(other, "new", remote)
        check("установка по другому абсолютному пути (кириллица и пробел)", result.returncode == 0 and tree(other / ".opencode") == installed)
        shutil.rmtree(other.parent)

        # 6. Откат в изолированной копии
        isolated = base / "isolated"
        shutil.copytree(clean, isolated)
        result = hire(isolated, "old", remote)
        iso_target = isolated / ".opencode"
        iso_tree = tree(iso_target)
        old_expected = {k: v for k, v in old_tree.items()}
        managed_after = {k: v for k, v in iso_tree.items() if k != "harness.lock" and not k.startswith("skills/my-skill/") and not k.startswith("commands/")}
        check("откат: управляемые файлы равны старой версии", result.returncode == 0 and managed_after == old_expected,
              f"файлов {len(managed_after)} из {len(old_expected)}")
        check("откат: чужой скилл и команда сохранены", (iso_target / "skills" / "my-skill" / "SKILL.md").is_file() and (iso_target / "commands" / "x.md").is_file())
        check("откат: профиль на месте", (isolated / ".harness" / "project.json").is_file())

    summary = {"installer": str(INSTALLER), "old_ref": OLD_REF, "checks": checks,
               "passed": sum(1 for item in checks if item["ok"]), "total": len(checks)}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": summary["passed"], "total": summary["total"]}, ensure_ascii=False))
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
