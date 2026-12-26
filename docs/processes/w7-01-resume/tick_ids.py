#!/usr/bin/env python3
"""Отметить в плане ID реестра, подтверждённые прогоном покрытия."""
import json
from pathlib import Path

coverage = json.loads(Path("/data/projects/ai-native-harness/docs/processes/w7-02-coverage.json").read_text(encoding="utf-8"))
plan = Path("/home/openchamber/.opencode/plan/ai-native-harness-refactor.md")
text = plan.read_text(encoding="utf-8")
ticked, left = [], []
for row in coverage["rows"]:
    old = f"- [ ] {row['id']} "
    if row["verdict"] == "пройден" and old in text:
        text = text.replace(old, f"- [x] {row['id']} ", 1)
        ticked.append(row["id"])
    elif row["verdict"] != "пройден":
        left.append((row["id"], row["verdict"]))
if not text.endswith("\n"):
    text += "\n"
plan.write_text(text, encoding="utf-8")
print("отмечено:", len(ticked), "| не подтверждены:", left)
