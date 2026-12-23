#!/usr/bin/env python3
"""Прогон задачи со скиллом и без него: ответ, файлы, токены, время.

Прогон идёт в отдельном каталоге через сервер OpenCode (scripts/oc_client.py).
Со скиллом — копия скилла лежит в `<каталог>/.opencode/skills/`, без скилла —
каталог пуст. Разница в поведении и есть предмет бенчмарка.

Использование:
    python3 scripts/run_task.py --prompt "..." --skill-path skills/pm-dod \
        --out /tmp/skill-evals/pm-dod/iteration-1/eval-0/with_skill/run-1 \
        --eval-id 0 --eval-name "критерии приёмки"
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import oc_client  # noqa: E402


def save_outputs(workdir: Path, run_dir: Path, result: dict, prompt: str) -> None:
    """Складывает в `outputs/` ответ модели и всё, что она создала в каталоге."""
    outputs = run_dir / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)

    lines = ["## Запрос", "", prompt, "", "## Ответ", "", result.get("text", "") or "(пусто)"]
    if result.get("full_text") and result.get("full_text") != result.get("text"):
        lines += ["", "## Ход работы (полный текст)", "", result["full_text"]]
    if result.get("skills_used"):
        lines += ["", "## Сработавшие скиллы", "", ", ".join(result["skills_used"])]
    (outputs / "transcript.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (outputs / "response.md").write_text(result.get("text", "") or "", encoding="utf-8")

    for item in sorted(workdir.iterdir()):
        if item.name == ".opencode":
            continue
        target = outputs / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        elif item.is_file() and item.name != "transcript.md":
            shutil.copy2(item, target)


def _eval_dir(run_dir: Path) -> Path:
    """Каталог кейса: `iteration-N/eval-K/<конфигурация>/run-M` → `iteration-N/eval-K`."""
    parent = run_dir.parent
    if parent.parent.name.startswith("eval-"):
        return parent.parent
    return parent


def main() -> int:
    parser = argparse.ArgumentParser(description="Прогон задачи со скиллом или без")
    parser.add_argument("--prompt", required=True, help="Текст задачи")
    parser.add_argument("--skill-path", action="append", default=None,
                        help="Каталог скилла; можно указать несколько раз")
    parser.add_argument("--skills-from", default=None,
                        help="Каталог, из которого копируются все скиллы: каждый подкаталог с SKILL.md")
    parser.add_argument("--agents-path", default=None,
                        help="Каталог с файлами ролей агентов: копируются в .opencode/agents/ прогона")
    parser.add_argument("--stop-on-tool", action="append", default=None,
                        help="Остановить прогон, когда вызван этот инструмент (можно несколько раз)")
    parser.add_argument("--keep-session", action="store_true", help="Не удалять сессию прогона")
    parser.add_argument("--out", required=True, help="Каталог прогона")
    parser.add_argument("--workdir", default=None, help="Временный каталог прогона (по умолчанию — рядом с --out)")
    parser.add_argument("--model", default=None, help="provider/id; по умолчанию — модель текущей сессии")
    parser.add_argument("--agent", default="build")
    parser.add_argument("--timeout", type=float, default=300, help="Таймаут прогона, с")
    parser.add_argument("--permissions", default="workdir", choices=["read-only", "workdir", "full"])
    parser.add_argument("--attach-skill", dest="attach_skill", action="store_true", default=True,
                        help="передать скилл прогону явно (по умолчанию — да, если задан --skill-path)")
    parser.add_argument("--no-attach-skill", dest="attach_skill", action="store_false",
                        help="не передавать скилл: оставить его только в списке — так меряется срабатывание")
    parser.add_argument("--eval-id", type=int, default=None)
    parser.add_argument("--eval-name", default=None)
    args = parser.parse_args()

    run_dir = Path(args.out).expanduser().resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    workdir = Path(args.workdir).resolve() if args.workdir else run_dir / ".work"

    skills = []
    for item in args.skill_path or []:
        skills.append(Path(item).expanduser().resolve())
    if args.skills_from:
        base = Path(args.skills_from).expanduser().resolve()
        for entry in sorted(path.parent for path in base.rglob("SKILL.md")):
            if not any(part.startswith(".") or part in ("node_modules", "__pycache__") for part in entry.parts):
                skills.append(entry)
    skills = skills or None
    agents = [Path(args.agents_path).expanduser().resolve()] if args.agents_path else None
    attach = [skill.name for skill in skills] if (skills and args.attach_skill) else None
    try:
        result = oc_client.run(
            args.prompt,
            workdir,
            skills=skills,
            model=args.model,
            agent=args.agent,
            timeout=args.timeout,
            permissions=args.permissions,
            attach_skills=attach,
            stop_on_tool=args.stop_on_tool,
            agents=agents,
            keep_session=args.keep_session,
        )
    except oc_client.OcError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    save_outputs(Path(result.get("workdir") or workdir), run_dir, result, args.prompt)

    tokens = result.get("tokens") or {}
    total_tokens = sum(
        int(value or 0)
        for key, value in tokens.items()
        if isinstance(value, (int, float))
    )
    duration = float(result.get("duration_seconds") or 0)
    timing = {
        "total_tokens": total_tokens,
        "duration_ms": int(duration * 1000),
        "total_duration_seconds": round(duration, 2),
    }
    (run_dir / "timing.json").write_text(json.dumps(timing, ensure_ascii=False, indent=2), encoding="utf-8")

    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "prompt": args.prompt,
                "agent": args.agent,
                "session_id": result.get("session_id"),
                "skill_path": [str(skill) for skill in skills] if skills else None,
                "agents_path": [str(item) for item in agents] if agents else None,
                "attached_skills": attach or [],
                "skills_used": result.get("skills_used", []),
                "tools": [tool.get("name") for tool in result.get("tools", [])],
                "tool_calls": result.get("tools", []),
                "tokens": tokens,
                "duration_seconds": duration,
                "stopped_early": result.get("stopped_early", False),
                "error": result.get("error"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    metadata = {
        "eval_id": args.eval_id,
        "eval_name": args.eval_name or f"eval-{args.eval_id}",
        "prompt": args.prompt,
        "assertions": [],
    }
    payload = json.dumps(metadata, ensure_ascii=False, indent=2)
    # Метаданные нужны в двух местах: агрегатор ищет их в каталоге кейса,
    # просмотр результатов — в каталоге конфигурации.
    for target in (_eval_dir(run_dir), run_dir.parent):
        path = target / "eval_metadata.json"
        if not path.exists():
            path.write_text(payload, encoding="utf-8")

    shutil.rmtree(workdir, ignore_errors=True)
    for retry in workdir.parent.glob(f"{workdir.name}-r*"):
        shutil.rmtree(retry, ignore_errors=True)
    print(json.dumps(timing, ensure_ascii=False))
    print(f"Сработавшие скиллы: {', '.join(result.get('skills_used', [])) or 'нет'}", file=sys.stderr)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
