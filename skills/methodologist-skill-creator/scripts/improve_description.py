#!/usr/bin/env python3
"""Новое описание скилла по результатам триггер-бенчмарка.

Upstream вызывал `claude -p`; здесь модель зовётся через сервер OpenCode
(scripts/oc_client.py) — так же, как прогоняются проверки срабатывания.

Использование:
    python3 scripts/improve_description.py --eval-results eval.json --skill-path <скилл>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import oc_client  # noqa: E402
from utils import parse_skill_md  # noqa: E402

DESCRIPTION_LIMIT = 1024
WORKDIR_ROOT = Path("/tmp/skill-creator-improve")


def _call_model(prompt: str, model: str | None, agent: str, timeout: float) -> str:
    """Просит модель ответить. Ответ — текст последнего сообщения ассистента."""
    workdir = WORKDIR_ROOT / uuid.uuid4().hex
    try:
        result = oc_client.run(
            prompt,
            workdir,
            model=model,
            agent=agent,
            timeout=timeout,
            permissions="read-only",
        )
    finally:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)
    if not result.get("ok"):
        raise oc_client.OcError(f"модель не ответила: {result.get('error')}")
    return result.get("text", "")


def build_prompt(
    skill_name: str,
    skill_content: str,
    current_description: str,
    eval_results: dict,
    history: list[dict],
    test_results: dict | None = None,
) -> str:
    """Промпт модели: новое описание по провалившимся запросам."""
    failed = [row for row in eval_results["results"] if row["should_trigger"] and not row["pass"]]
    false_triggers = [row for row in eval_results["results"] if not row["should_trigger"] and not row["pass"]]

    train_score = f"{eval_results['summary']['passed']}/{eval_results['summary']['total']}"
    if test_results:
        scores_summary = f"train {train_score}, test {test_results['summary']['passed']}/{test_results['summary']['total']}"
    else:
        scores_summary = f"train {train_score}"

    prompt = f"""Ты оптимизируешь описание скилла «{skill_name}» для OpenCode. Скилл — это папка с файлом SKILL.md: модель видит название и описание в списке доступных скиллов и решает по описанию, открыть ли скилл. Если открыла — читает SKILL.md, где подробности, правила и ссылки на дополнительные файлы.

Описание — единственное, по чему модель решает, нужен скилл или нет. Цель: описание должно срабатывать на подходящих запросах и не срабатывать на посторонних.

Текущее описание:
<current_description>
"{current_description}"
</current_description>

Текущие результаты ({scores_summary}):
<scores_summary>
"""
    if failed:
        prompt += "НЕ СРАБОТАЛО (должно было сработать):\n"
        for row in failed:
            prompt += f'  - "{row["query"]}" (сработало {row["triggers"]}/{row["runs"]})\n'
        prompt += "\n"

    if false_triggers:
        prompt += "СРАБОТАЛО ЛИШНЕЕ (не должно было):\n"
        for row in false_triggers:
            prompt += f'  - "{row["query"]}" (сработало {row["triggers"]}/{row["runs"]})\n'
        prompt += "\n"

    if history:
        prompt += "ПРЕДЫДУЩИЕ ПОПЫТКИ (не повторяй — попробуй другую структуру):\n\n"
        for attempt in history:
            train = f"{attempt.get('train_passed', attempt.get('passed', 0))}/{attempt.get('train_total', attempt.get('total', 0))}"
            test = (
                f"{attempt.get('test_passed')}/{attempt.get('test_total')}"
                if attempt.get("test_passed") is not None
                else "?"
            )
            prompt += f'<attempt train={train} test={test}>\n'
            prompt += f'Описание: "{attempt["description"]}"\n'
            if attempt.get("results"):
                prompt += "Результаты на train:\n"
                for row in attempt["results"]:
                    status = "PASS" if row["pass"] else "FAIL"
                    prompt += f'  [{status}] "{row["query"][:80]}" (сработало {row["triggers"]}/{row["runs"]})\n'
            if attempt.get("note"):
                prompt += f'Заметка: {attempt["note"]}\n'
            prompt += "</attempt>\n\n"

    prompt += f"""</scores_summary>

Текст скилла (для контекста, что скилл делает):
<skill_content>
{skill_content}
</skill_content>

По провалам напиши новое описание. «По провалам» — тонкая формулировка: не хотим подстроиться под конкретные запросы, а хотим обобщить. Поэтому НЕ надо превращать описание в длинный перечень частных запросов, на которые скилл должен или не должен срабатывать. Обобщай до широких категорий намерения и ситуаций: так description переживёт и будущие формулировки, и не раздуется.

Ориентиры:
1. Без переобучения — иначе описание перестанет работать на других запросах.
2. Описание попадает в контекст при каждом запросе — оно должно быть коротким. 100–200 слов, жёсткий предел {DESCRIPTION_LIMIT} символов, обрезается лишнее.

Что работает:
- Формулируй от лица пользователя: «Используй, когда…», а не «Этот скилл делает…».
- Описывай намерение пользователя, а не устройство скилла.
- Описание конкурирует с другими скиллами за внимание модели — сделай его узнаваемым.
- Несколько итераций подряд не меняют результат — меняй формулировки и структуру.

Ответь только новым описанием в тегах <new_description>...</new_description>, без пояснений."""

    return prompt


def improve_description(
    skill_name: str,
    skill_content: str,
    current_description: str,
    eval_results: dict,
    history: list[dict],
    model: str | None = None,
    agent: str = "build",
    timeout: float = 300,
    test_results: dict | None = None,
    log_dir: Path | None = None,
    iteration: int | None = None,
) -> str:
    """Возвращает новое описание скилла."""
    prompt = build_prompt(
        skill_name, skill_content, current_description, eval_results, history, test_results
    )
    text = _call_model(prompt, model, agent, timeout)
    description = _extract(text)

    transcript: dict = {
        "iteration": iteration,
        "prompt": prompt,
        "response": text,
        "parsed_description": description,
        "char_count": len(description),
        "over_limit": len(description) > DESCRIPTION_LIMIT,
    }

    if len(description) > DESCRIPTION_LIMIT:
        shorten_prompt = (
            f"{prompt}\n\n---\n\nПредыдущая попытка дала описание в {len(description)} символов — "
            f"это больше предела в {DESCRIPTION_LIMIT}:\n\n\"{description}\"\n\n"
            f"Перепиши его короче, сохрани главные слова намерения и охват. "
            f"Ответь только новым описанием в тегах <new_description>."
        )
        shorten_text = _call_model(shorten_prompt, model, agent, timeout)
        shortened = _extract(shorten_text)
        transcript["rewrite_response"] = shorten_text
        transcript["rewrite_description"] = shortened
        description = shortened

    transcript["final_description"] = description

    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"improve_iter_{iteration if iteration is not None else 'unknown'}.json"
        log_file.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")

    return description


def _extract(text: str) -> str:
    match = re.search(r"<new_description>(.*?)</new_description>", text, re.DOTALL)
    if match:
        return match.group(1).strip().strip('"')
    return text.strip().strip('"')


def main() -> int:
    parser = argparse.ArgumentParser(description="Новое описание скилла по результатам бенчмарка")
    parser.add_argument("--eval-results", required=True, help="JSON результатов run_eval.py")
    parser.add_argument("--skill-path", required=True, help="Каталог скилла")
    parser.add_argument("--history", default=None, help="JSON предыдущих попыток")
    parser.add_argument("--model", default=None, help="provider/id; по умолчанию — модель текущей сессии")
    parser.add_argument("--agent", default="build")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--out", default=None, help="Куда сохранить новое описание")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    eval_results = json.loads(Path(args.eval_results).read_text(encoding="utf-8"))
    history = []
    if args.history and Path(args.history).exists():
        history = json.loads(Path(args.history).read_text(encoding="utf-8"))
    name, description, content = parse_skill_md(Path(args.skill_path))

    new_description = improve_description(
        skill_name=name,
        skill_content=content,
        current_description=description,
        eval_results=eval_results,
        history=history,
        model=args.model,
        agent=args.agent,
        timeout=args.timeout,
    )

    print(new_description)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(new_description, encoding="utf-8")
        print(f"Сохранено: {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
