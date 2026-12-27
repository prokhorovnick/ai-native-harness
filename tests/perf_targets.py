#!/usr/bin/env python3
"""Целевые показатели производительности: парное сравнение прогона с базовым.

Считает суммы по чистым прогонам и печатает таблицу «было → стало» с целями заказчика
(время −40 %, входные и выходные токены −30 %, вызовы инструментов −30 %).

Сравнение парное: в суммы входят только сценарии, измеренные чисто в обоих прогонах.
Если взять все сценарии по отдельности, более дорогой набор сценариев одной стороны
попадёт в сумму и сравнение покажет разницу из-за состава, а не из-за изменений.

Запуск:
    python3 tests/perf_targets.py --baseline docs/migration/baseline/report.json \
        --current /tmp/opencode/runs/g-perf/report.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

# Порядок и цель из W12 плана: время −40 %, входные токены −30 %, выходные токены −30 %,
# вызовы инструментов −30 %.
TARGETS = [
    ("duration", "Время, с", 0.60, "−40 %"),
    ("input", "Входные токены", 0.70, "−30 %"),
    ("output", "Выходные токены", 0.70, "−30 %"),
    ("tool_calls", "Вызовы инструментов", 0.70, "−30 %"),
]
EXTRA = [
    ("reasoning", "Рассуждения"),
    ("cache", "Кэш (чтение)"),
    ("turns", "Ходы PM"),
]


def trace_metrics(path: Path | None) -> dict:
    """Метрики трассы: вызовы инструментов вместе с дочерними сессиями, ходы PM."""
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    tools = len(data.get("tools") or []) + sum(len(child.get("tools") or []) for child in data.get("children") or [])
    chain = data.get("chain") or {}
    return {"tool_calls": tools, "turns": data.get("turns"), "assistant_messages": chain.get("assistant_messages")}


def clean_runs(report: dict, report_path: Path) -> dict:
    """Чистые прогоны отчёта с метриками трассы, по идентификатору сценария."""
    out: dict = {}
    for item in report.get("results", []):
        if item.get("infra"):
            continue
        trace = Path(item["trace"]) if item.get("trace") else report_path.parent / f"{item['id']}.trace.json"
        tokens = item.get("tokens") or {}
        out[item["id"]] = {
            "duration": item.get("duration_seconds"),
            "input": tokens.get("input"),
            "output": tokens.get("output"),
            "reasoning": tokens.get("reasoning"),
            "cache": (tokens.get("cache") or {}).get("read"),
            "passed": item.get("passed"),
            **trace_metrics(trace),
        }
    return out


def totals(runs: dict, ids: list[str]) -> dict:
    out = {key: 0.0 for key, _, _, _ in TARGETS}
    for key, _ in EXTRA:
        out[key] = 0.0
    out["passed"] = 0
    out["clean"] = 0
    for scenario_id in ids:
        run = runs.get(scenario_id)
        if run is None:
            continue
        out["clean"] += 1
        out["passed"] += 1 if run.get("passed") else 0
        for key, _, _, _ in TARGETS:
            value = run.get(key)
            if isinstance(value, (int, float)):
                out[key] += value
        for key, _ in EXTRA:
            value = run.get(key)
            if isinstance(value, (int, float)):
                out[key] += value
    return out


def fmt(value: float, digits: int = 0) -> str:
    return f"{value:,.{digits}f}".replace(",", " ")


def delta(before: float, after: float) -> str:
    return f"{(after - before) / before:+.0%}".replace("-", "−") if before else "—"


def reached(before: float, after: float, goal: float) -> str:
    return "да" if before and after <= before * goal else "нет"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--exclude", action="append", default=[],
                        help="сценарий, исключённый из парных сумм (с причиной в формате id=причина)")
    args = parser.parse_args()
    base_report = json.loads(args.baseline.read_text(encoding="utf-8"))
    cur_report = json.loads(args.current.read_text(encoding="utf-8"))
    base = clean_runs(base_report, args.baseline)
    cur = clean_runs(cur_report, args.current)

    excluded: dict[str, str] = {}
    for item in args.exclude:
        scenario_id, _, reason = item.partition("=")
        excluded[scenario_id] = reason or "исключён из парных сумм"

    paired = [sid for sid in base if sid in cur and sid not in excluded]
    base_only = sorted(set(base) - set(cur))
    cur_only = sorted(set(cur) - set(base))

    b = totals(base, paired)
    c = totals(cur, paired)
    b_all = totals(base, sorted(base))
    c_all = totals(cur, sorted(cur))

    lines = ["## Целевые показатели", ""]
    lines += [
        f"Парное сравнение: {len(paired)} сценариев, измеренных чисто в обоих прогонах "
        f"({', '.join(paired)}). Суммы — по этим сценариям, инфраструктурные сбои исключены.",
        "",
        "| Показатель | W0 | Итог | Изменение | Цель | Достигнуто |",
        "|---|---|---|---|---|---|",
    ]
    for key, name, goal, target in TARGETS:
        before, after = b[key], c[key]
        lines.append(
            f"| {name} | {fmt(before, 1 if key == 'duration' else 0)} | {fmt(after, 1 if key == 'duration' else 0)} | "
            f"{delta(before, after)} | {target} | {reached(before, after, goal)} |"
        )
    for key, name in EXTRA:
        before, after = b[key], c[key]
        lines.append(f"| {name} | {fmt(before)} | {fmt(after)} | {delta(before, after)} | — | — |")
    lines.append(
        f"| Пройдено сценариев (чистых) | {b['passed']} из {b['clean']} | {c['passed']} из {c['clean']} | — | — | — |"
    )
    lines += [
        "",
        "## Суммы по всем измеренным сценариям",
        "",
        "Стороны измеряли разный набор сценариев, поэтому сумма «по всем» смешивает изменение "
        "и состав набора. Приведена для сопоставления с прежним отчётом.",
        "",
        "| Показатель | W0 | Итог | Изменение |",
        "|---|---|---|---|",
    ]
    for key, name, _, _ in TARGETS:
        before, after = b_all[key], c_all[key]
        digits = 1 if key == "duration" else 0
        lines.append(f"| {name} | {fmt(before, digits)} | {fmt(after, digits)} | {delta(before, after)} |")
    lines.append(f"| Пройдено сценариев (чистых) | {b_all['passed']} из {b_all['clean']} | {c_all['passed']} из {c_all['clean']} | — |")
    lines += ["", "## Состав измерения", ""]
    lines.append(f"- Общих сценариев: {len(paired)} — {', '.join(paired)}.")
    if base_only:
        lines.append(f"- Только в базовом прогоне: {', '.join(base_only)} — в сумму парного сравнения не входит.")
    if cur_only:
        lines.append(f"- Только в текущем прогоне: {', '.join(cur_only)} — в сумму парного сравнения не входит.")
    for scenario_id in base_only:
        reason = "инфраструктурный сбой" if scenario_id in {
            item["id"] for item in base_report.get("results", []) if item.get("infra")
        } else "нет чистого прогона"
        lines.append(f"- {scenario_id}: базовый прогон — {reason}; метрики не измерены.")
    for scenario_id, reason in excluded.items():
        before = base.get(scenario_id, {})
        after = cur.get(scenario_id, {})
        lines.append(
            f"- {scenario_id}: исключён из парных сумм — {reason}. "
            f"База: {before.get('duration')} с, входных {before.get('input')}; "
            f"итог: {after.get('duration')} с, входных {after.get('input')}."
        )
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
