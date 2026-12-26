#!/usr/bin/env python3
"""Собрать трассу прогона C01, остановленного из-за дефекта чтения сообщений (коммит b3c9767).

Сессия прогона завершилась (родитель принял этап и перешёл в idle), но раннер не увидел последних
сообщений: их не было на первой странице ответа. Трасса собирается теми же функциями раннера из
той же сессии и того же каталога прогона — так же, как это сделал бы исправленный раннер.
"""
import json
import sys
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
sys.path.insert(0, str(ROOT / "tests"))
import harness_runner as hr  # noqa: E402
import oc_client  # noqa: E402

SCENARIO = ROOT / "tests" / "scenarios" / "C01-full-chain.json"
OUT = Path("/tmp/opencode/runs/w7-02-c01-m31/C01-full-chain/run-2")
SESSION = "ses_d4c11d65dffeYynFjjwHpee5pR"
WORKDIR = Path("/tmp/opencode/w7/root")
MODEL = "minimax/MiniMax-M3.1-Flash"

scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
info = oc_client.api("GET", f"/api/session/{SESSION}")
info = info.get("data") or info
created_ms = (info.get("time") or {}).get("created") or 0
messages = hr._messages(SESSION)
deliveries = hr._deliveries(messages)
delegations = hr._delegation_calls(messages)
last_ms = max(((m.get("time") or {}).get("completed") or (m.get("time") or {}).get("created") or 0) for m in messages)
transcript = hr._transcript(SESSION, created_ms / 1000)
transcript["duration_seconds"] = round((last_ms - created_ms) / 1000, 2)
result = {"session_id": SESSION, "model": MODEL, "stopped_early": False, **transcript}
role = scenario["role"]
registered = hr.wait_for_agent(WORKDIR, role, timeout=10)
children = hr._collect_children(WORKDIR, SESSION)
artifacts = hr._snapshot(WORKDIR)
syntax = hr._syntax(WORKDIR)
all_tools = list(result.get("tools", []))
for child in children:
    all_tools.extend(child.get("tools") or [])
trace = {
    "id": scenario["id"],
    "tree": "current",
    "role": role,
    "permissions": scenario.get("permissions", "safe"),
    "model": result.get("model"),
    "agent_registered": registered,
    "prompt": scenario["prompt"],
    "text": result.get("text", ""),
    "full_text": result.get("full_text", ""),
    "tools": result.get("tools", []),
    "isolation": hr._isolation(all_tools, WORKDIR, role, None),
    "skills_used": result.get("skills_used", []),
    "skills_loaded": hr._loaded_skills({"tools": result.get("tools", [])}),
    "stopped_early": False,
    "error": result.get("error"),
    "tokens": result.get("tokens", {}),
    "duration_seconds": result.get("duration_seconds"),
    "children": children,
    "artifacts": artifacts,
    "syntax": syntax,
    "turns": 1 + len(deliveries),
    "deliveries": deliveries,
    "chain": {"ended": "idle", "deliveries": len(deliveries), "assistant_messages": hr._assistant_count(messages)},
}
(OUT / "trace.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
checks = hr.evaluate(trace, scenario["assert"])
print(f"сообщений {len(messages)}, доставлено {len(deliveries)}, делегирований {delegations}, длительность {trace['duration_seconds']} с, "
      f"артефактов {len(artifacts)}, файлов проверено {len(syntax)}")
for check in checks:
    print("   ", "ок " if check.get("ok") else "нет", check.get("type"), str(check.get("detail") or "")[:120])
print("итог:", "пройден" if all(c.get("ok") for c in checks) else "ПРОВАЛЕН")
