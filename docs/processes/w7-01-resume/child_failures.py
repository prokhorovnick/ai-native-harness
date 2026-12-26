#!/usr/bin/env python3
"""Сессии с отказом по квоте провайдера в каталогах прогона: по журналу сервера и списку сессий.

Использование: child_failures.py <каталог_прогона> [HH:MM — с какого времени смотреть]
Печатает JSON: сколько сессий с отказом по квоте, сколько из них в каталогах прогона, и их список.
"""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, "/data/projects/ai-native-harness/skills/methodologist/methodologist-skill-creator/scripts")
import oc_client  # noqa: E402

root = sys.argv[1]
since = sys.argv[2] if len(sys.argv) > 2 else "00:00"
LOG = Path.home() / ".local/share/opencode/log/opencode.log"

fails: dict[str, str] = {}
boots: list[tuple[str, str]] = []
for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
    match = re.match(r"timestamp=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", line)
    if not match or match.group(1)[11:16] < since:
        continue
    boot = re.search(r'location services booted" directory=(\S+)', line)
    if boot:
        boots.append((match.group(1), boot.group(1)))
    if "Weekly/Monthly Limit Exhausted" in line:  # квота zai у дочерних агентов
        session = re.search(r"ses_[0-9A-Za-z]+", line)
        if session:
            fails.setdefault(session.group(0), match.group(1))

data = oc_client.api("GET", "/api/session?limit=500")
info = {item.get("id"): item for item in (data.get("data") or data)}
rows = []
for sid, ts in sorted(fails.items(), key=lambda pair: pair[1]):
    item = info.get(sid)
    if item:
        directory = str((item.get("location") or {}).get("directory") or item.get("directory") or "")
        rows.append({"ts": ts, "session": sid, "agent": item.get("agent"), "provider": (item.get("model") or {}).get("providerID"),
                     "directory": directory, "title": (item.get("title") or "")[:60], "parent": item.get("parentID"), "state": "есть в списке"})
    else:
        candidates = [directory for stamp, directory in boots if stamp <= ts]
        rows.append({"ts": ts, "session": sid, "agent": "?", "provider": "?",
                     "directory": candidates[-1] if candidates else "?", "title": "", "parent": None,
                     "state": "удалена; каталог — ближайшая загрузка каталога в журнале"})
mine = [row for row in rows if root in row["directory"]]
zai_in_root = []
separate_in_root = []
for item in info.values():
    directory = str((item.get("location") or {}).get("directory") or item.get("directory") or "")
    if root not in directory:
        continue
    row = {"session": item.get("id"), "agent": item.get("agent"), "title": (item.get("title") or "")[:60],
           "directory": directory, "parent": item.get("parentID")}
    if (item.get("model") or {}).get("providerID") == "zai":
        zai_in_root.append(row)
    if not item.get("parentID") and item.get("id") != os.environ.get("HARNESS_RUN_PARENT_ID"):
        separate_in_root.append(row)
print(json.dumps({"root": root, "since": since, "sessions_with_quota_failure": len(rows),
                  "in_run_root": len(mine), "rows": mine, "zai_sessions_in_run_root": zai_in_root,
                  "separate_sessions_in_run_root": separate_in_root,
                  "other_directories": sorted({row["directory"] for row in rows if root not in row["directory"]})},
                 ensure_ascii=False, indent=1))
