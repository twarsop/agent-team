#!/usr/bin/env python3
"""Claude Code hook that records agent-team worker activity for the live board.

Installed for PreToolUse and PostToolUse on the Agent tool, and for SubagentStop.
It only records anything while a run is active in the current repository
(.agent-team/runs/current exists) and only for agent-team agents. It never
blocks or fails a tool call: every error is swallowed and it always exits 0.

Each event is one small JSON line appended to the run's events.jsonl, so
parallel hooks don't need locking.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
UNIT_RE = re.compile(r"^\s*Unit:\s*(U\d+(?:-fix\d+)?|FINAL)\b", re.M | re.I)
UNIT_FALLBACK_RE = re.compile(r"\b(U\d+(?:-fix\d+)?)\b")
VERDICT_RE = re.compile(r"^\s*(VERDICT|RESULT|STATUS)\s*:\s*(PASS|FAIL|DONE|BLOCKED)\b", re.M | re.I)


def find_run(cwd):
    for d in [Path(cwd), *Path(cwd).parents]:
        current = d / ".agent-team" / "runs" / "current"
        if current.is_file():
            run_dir = current.parent / current.read_text().strip()
            active = (run_dir / "events.jsonl").is_file() and not (run_dir / "finished").exists()
            return run_dir if active else None
    return None


def append(run_dir, event):
    event["ts"] = round(time.time(), 3)
    line = (json.dumps(event, separators=(",", ":")) + "\n").encode()
    fd = os.open(run_dir / "events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)  # one small write per event, so appends don't interleave
    finally:
        os.close(fd)


def parse_unit(prompt, description):
    m = UNIT_RE.search(prompt or "")
    if m:
        return m.group(1).upper() if m.group(1).upper() == "FINAL" else m.group(1)
    m = UNIT_FALLBACK_RE.search(description or "")
    return m.group(1) if m else None


def parse_verdict(text):
    m = VERDICT_RE.search(text or "")
    return m.group(2).upper() if m else None


def response_text(resp):
    parts = resp.get("content") or []
    if isinstance(parts, str):
        return parts
    return "\n".join(p.get("text", "") for p in parts if isinstance(p, dict))


def agent_key(agent_id):
    key = str(agent_id or "")
    return (key[len("agent-"):] if key.startswith("agent-") else key) or None


def handle(data):
    run_dir = find_run(data.get("cwd") or os.getcwd())
    if not run_dir:
        return
    team = json.loads((HERE / "team.json").read_text())
    event = data.get("hook_event_name")

    if event in ("PreToolUse", "PostToolUse") and data.get("tool_name") == "Agent":
        tool_input = data.get("tool_input") or {}
        role = tool_input.get("subagent_type", "")
        if role not in team:
            return
        if event == "PreToolUse":
            append(run_dir, {
                "e": "agent_start",
                "id": data.get("tool_use_id"),
                "role": role,
                "unit": parse_unit(tool_input.get("prompt"), tool_input.get("description")),
                "model": tool_input.get("model") or team[role],
                "desc": (tool_input.get("description") or "")[:80],
            })
            return
        resp = data.get("tool_response")
        if not isinstance(resp, dict):
            resp = {"content": str(resp or "")}
        if resp.get("status") == "async_launched":
            append(run_dir, {
                "e": "agent_bg",
                "id": data.get("tool_use_id"),
                "agent": agent_key(resp.get("agentId")),
                "resolved": resp.get("resolvedModel"),
            })
        else:
            append(run_dir, {
                "e": "agent_end",
                "id": data.get("tool_use_id"),
                "agent": agent_key(resp.get("agentId")),
                "resolved": resp.get("resolvedModel"),
                "verdict": parse_verdict(response_text(resp)),
                "ms": resp.get("totalDurationMs"),
            })

    elif event == "SubagentStop" and data.get("agent_type") in team:
        append(run_dir, {
            "e": "agent_stop",
            "agent": agent_key(data.get("agent_id")),
            "verdict": parse_verdict(data.get("last_assistant_message")),
        })


def main():
    try:
        handle(json.load(sys.stdin))
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
