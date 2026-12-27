#!/usr/bin/env python3
"""Финал сравнения производительности: таблица сценариев, целевые показатели, раздел 6 отчёта.

Запуск:
    python3 /tmp/opencode/w7/finalize_perf.py \
        --baseline /tmp/opencode/runs/w12-baseline-m31/report.json \
        --current /tmp/opencode/runs/g-perf/report.json \
        --conditions "..." --head eccfe78
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "docs/processes/w12-05-comparison.md")
    parser.add_argument("--report", type=Path, default=ROOT / "docs/processes/w7-07-report.md")
    parser.add_argument("--conditions", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args()

    result = subprocess.run(
        ["python3", "-B", "tests/compare_baseline.py", "--baseline", str(args.baseline),
         "--current", str(args.current), "--out", str(args.out), "--conditions", args.conditions],
        cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        print("compare_baseline failed:", result.stdout, result.stderr)
        return 1
    print("compare_baseline:", result.stdout.strip())

    targets_cmd = ["python3", "-B", "tests/perf_targets.py", "--baseline", str(args.baseline),
                   "--current", str(args.current)]
    for item in args.exclude:
        targets_cmd += ["--exclude", item]
    targets = subprocess.run(targets_cmd, cwd=ROOT, capture_output=True, text=True)
    if targets.returncode != 0:
        print("perf_targets failed:", targets.stdout, targets.stderr)
        return 1

    text = args.out.read_text(encoding="utf-8")
    # Заголовок документа: раздел сравнения волны W12, а не прежний номер W7.05.
    text = text.replace("# W7.05 — сравнение с W0", "# W12.08 — сравнение производительности с W0", 1)
    if "## Целевые показатели" not in text:
        text = text.rstrip("\n") + "\n\n" + targets.stdout.strip() + "\n"
    args.out.write_text(text, encoding="utf-8")
    print("записано:", args.out)

    # Раздел 6 итогового отчёта: числа целевых показателей измеряемого прогона.
    report = args.report.read_text(encoding="utf-8")
    block = targets.stdout.strip().splitlines()
    start = block.index("## Целевые показатели")
    # Раздел «Целевые показатели» до следующего заголовка: в нём таблица парного сравнения.
    section = block[start:]
    for index, line in enumerate(section[1:], start=1):
        if line.startswith("## "):
            section = section[:index]
            break
    # Берём первую таблицу раздела: заголовок, разделитель и строки показателей.
    keep: list[str] = []
    for line in section:
        if line.startswith("|"):
            keep.append(line)
        elif keep:
            break
    new_section = "\n".join(keep)
    excluded_note = ""
    for item in args.exclude:
        scenario_id, _, reason = item.partition("=")
        excluded_note += f"\nСквозной сценарий {scenario_id} в парные суммы не входит: {reason}.\n"
    pattern = re.compile(r"(## 6\. Замеры до и после\n\n)(.*?)(?=\n## 7\.)", re.S)
    if not pattern.search(report):
        print("раздел 6 не найден в отчёте")
        return 1
    body = (
        f"`docs/processes/w12-05-comparison.md`: шесть сценариев W7.05 на `minimax/MiniMax-M3.1-Flash`, "
        f"один прогон на сценарий, последовательно. Дерево `ref:511bba1` (W0) → итоговое дерево (HEAD {args.head}). "
        f"Условия прогона: {args.conditions}.\n\n"
        f"Сравнение парное: в суммы входят только сценарии, измеренные чисто в обоих прогонах. "
        f"Стороны измеряли разный набор сценариев, поэтому сумма «по всем» смешивала изменение и состав набора.\n\n"
        f"{new_section}\n{excluded_note}\n"
        "Суммы — по чистым прогонам; инфраструктурные сбои исключены. Один прогон на сценарий показывает порядок "
        "величины, а не статистическую значимость. На прежней модели (`zai/glm-5.3-flash`) сравнение было другим: "
        "время −5 %, входные токены +56 %, выходные −19 % (`w7-05-comparison.md`).\n"
    )
    report = pattern.sub(lambda m: m.group(1) + body, report, count=1)
    args.report.write_text(report, encoding="utf-8")
    print("обновлён раздел 6:", args.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
