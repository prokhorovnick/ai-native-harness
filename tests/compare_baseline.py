#!/usr/bin/env python3
"""Сравнение прогона сценариев с базовым прогоном W0 (W7.05).

Читает два отчёта `tests/run_scenarios.py` и строит таблицу «было → стало» по итогу, длительности,
токенам и набору скиллов. Метрика, которой нет в одном из отчётов или единственный чистый прогон
которой отсутствует, помечается как «не измерено» — сравнение не подменяется нулями.

Запуск:
    python3 tests/compare_baseline.py --baseline docs/migration/baseline/report.json \
        --current /tmp/opencode/runs/w7-05/report.json --out docs/processes/w7-05-comparison.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

METRICS = [
    ("duration_seconds", "Длительность, с"),
    ("input", "Входные токены"),
    ("output", "Выходные токены"),
    ("reasoning", "Рассуждения"),
    ("cache", "Кэш (чтение)"),
    ("tool_calls", "Вызовы инструментов"),
    ("turns", "Ходы PM"),
    ("assistant_messages", "Сообщений модели PM"),
]
NOT_MEASURED = "не измерено"


def trace_metrics(path: Path | None) -> dict:
    """Метрики из трассы: вызовы инструментов с дочерними сессиями, ходы, сообщения модели PM."""
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    tools = len(data.get("tools") or []) + sum(len(child.get("tools") or []) for child in data.get("children") or [])
    chain = data.get("chain") or {}
    return {"tool_calls": tools, "turns": data.get("turns"), "assistant_messages": chain.get("assistant_messages")}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def clean_run(report: dict, scenario_id: str) -> dict | None:
    runs = [item for item in report.get("results", []) if item.get("id") == scenario_id and not item.get("infra")]
    return runs[0] if runs else None


def with_trace(report: dict, report_path: Path, scenario_id: str) -> dict | None:
    """Чистый прогон, дополненный метриками трассы (базовая трасса лежит рядом с отчётом)."""
    run = clean_run(report, scenario_id)
    if run is None:
        return None
    trace = Path(run["trace"]) if run.get("trace") else report_path.parent / f"{scenario_id}.trace.json"
    return {**run, **trace_metrics(trace)}


def value(run: dict | None, metric: str):
    if run is None:
        return None
    if metric == "duration_seconds":
        return run.get("duration_seconds")
    tokens = run.get("tokens") or {}
    if metric == "cache":
        return (tokens.get("cache") or {}).get("read")
    if metric in {"tool_calls", "turns", "assistant_messages"}:
        return run.get(metric)
    return tokens.get(metric)


def cell(before, after, as_time: bool) -> str:
    if before is None or after is None:
        return NOT_MEASURED
    delta = (after - before) / before * 100 if before else 0.0
    if as_time:
        return f"{before:.1f} → {after:.1f} ({delta:+.0f} %)"
    return f"{before} → {after} ({delta:+.0f} %)"


def status(run: dict | None) -> str:
    if run is None:
        return NOT_MEASURED
    return "пройден" if run.get("passed") else "провален"


def skills(run: dict | None) -> str:
    if run is None:
        return NOT_MEASURED
    return ", ".join(run.get("skills_used") or []) or "—"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--conditions", default="", help="строка об условиях прогона: ресурсы, кэши, параллелизм")
    args = parser.parse_args()
    baseline, current = load(args.baseline), load(args.current)
    ids = []
    for item in baseline.get("table", []):
        ids.append(item["id"])
    for item in current.get("table", []):
        if item["id"] not in ids:
            ids.append(item["id"])

    lines = ["# W7.05 — сравнение с W0", "",
             f"- Базовый прогон: дерево `{baseline.get('tree')}`, модель `{baseline.get('model')}`, "
             f"сценариев {baseline.get('scenarios')}, прогонов {baseline.get('runs')}, чистых {baseline.get('clean_runs')}, "
             f"инфра-сбоев {baseline.get('infra_failures')}.",
             f"- Текущий прогон: дерево `{current.get('tree')}`, модель `{current.get('model')}`, "
             f"сценариев {current.get('scenarios')}, прогонов {current.get('runs')}, чистых {current.get('clean_runs')}, "
             f"инфра-сбоев {current.get('infra_failures')}."]
    if args.conditions:
        lines.append(f"- Условия: {args.conditions}")
    lines += ["", "| Сценарий | Итог | " + " | ".join(name for _, name in METRICS) + " | Скиллы |",
              "|---|---|" + "---|" * (len(METRICS) + 1)]

    unmeasured = []
    passed_before = passed_after = 0
    for scenario_id in ids:
        before, after = with_trace(baseline, args.baseline, scenario_id), with_trace(current, args.current, scenario_id)
        row = [scenario_id, f"{status(before)} → {status(after)}"]
        for metric, name in METRICS:
            first, second = value(before, metric), value(after, metric)
            if first is None or second is None:
                unmeasured.append(f"{scenario_id}: {name}")
            row.append(cell(first, second, metric == "duration_seconds"))
        row.append(f"{skills(before)} → {skills(after)}")
        lines.append("| " + " | ".join(row) + " |")
        passed_before += 1 if before and before.get("passed") else 0
        passed_after += 1 if after and after.get("passed") else 0

    lines += ["", "## Итог", "",
              f"- Пройдено сценариев: было {passed_before}, стало {passed_after} (из {len(ids)}).",
              "- Один прогон на сценарий: разница длительности и токенов показывает порядок величины, а не статистическую значимость; "
              "на длительность влияет задержка провайдера модели.",
              "- Длительность и токены сравнимы только при одинаковой модели, тех же задачах, ресурсах и кэшах; "
              "условия прогона указаны выше.",
              "- Вызовы инструментов считаны по трассам вместе с дочерними сессиями; сообщения модели PM сохранены только "
              "для сквозного сценария C01 — в остальных трассах W0 этого счётчика нет."]
    lines += ["", "## Не измерено", ""]
    lines += [f"- {item}" for item in unmeasured] or ["- Нет: все метрики таблицы измерены в обоих прогонах."]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"записано: {args.out}; сценариев {len(ids)}; не измерено метрик {len(unmeasured)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
