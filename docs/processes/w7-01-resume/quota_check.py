#!/usr/bin/env python3
"""Признак исчерпанной квоты провайдера в файлах шага, появившихся после метки начала.

Использование: quota_check.py <файл-метка> <каталог шага>
Код возврата 0 — квота исчерпана (не меньше трёх сбоев с признаком квоты либо все прогоны шага сбоят по квоте), 1 — нет.
"""
import json
import sys
from pathlib import Path

MARKERS = ("usage limit", "quota", "rate limit", "rate_limit", "too many requests", "429", "квота")
stamp = Path(sys.argv[1]).stat().st_mtime


def has_quota(value: object) -> bool:
    text = json.dumps(value, ensure_ascii=False).lower()
    return any(marker in text for marker in MARKERS)


hits = 0
total = 0
for path in Path(sys.argv[2]).rglob("*.json"):
    try:
        if path.stat().st_mtime < stamp:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        continue
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        for row in data["rows"]:
            for run in row.get("runs") or []:
                total += 1
                if has_quota(run.get("error")):
                    hits += 1
            for key in ("autonomous_error", "explicit_error"):
                if key in row:
                    total += 1
                    if has_quota(row.get(key)):
                        hits += 1
    elif isinstance(data, dict) and isinstance(data.get("results"), list):
        for result in data["results"]:
            total += 1
            if result.get("infra") and has_quota(result.get("error")):
                hits += 1
print(f"сбоев с признаком квоты: {hits} из {total}")
sys.exit(0 if hits >= 3 or (hits and hits == total) else 1)
