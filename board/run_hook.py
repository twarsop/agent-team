#!/usr/bin/env python3
"""Claude Code hook that records agent-team worker activity for the live board.

Installed for PreToolUse and PostToolUse on the Agent tool, and for SubagentStart
and SubagentStop. Besides start/finish, it records where each agent's transcript
is, so the board can total the tokens each model used.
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
ISSUE_RE = re.compile(r"^\s*[-*]\s*\[(blocker|major|minor)\]", re.M | re.I)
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


def parse_issues(text):
    """Count a unit reviewer's or the final reviewer's findings by severity, from lines like `- [major] file:line ...`."""
    counts = {}
    for m in ISSUE_RE.finditer(text or ""):
        sev = m.group(1).lower()
        counts[sev] = counts.get(sev, 0) + 1
    return counts or None


def save_findings(run_dir, key, text):
    """Keep a failed review's full findings in the run's journal, so an interrupted run
    can be resumed with the details of what needs fixing."""
    if parse_verdict(text) != "FAIL" or not key:
        return None
    journal = run_dir / "journal"
    journal.mkdir(exist_ok=True)
    name = "findings-" + re.sub(r"[^A-Za-z0-9_-]", "_", str(key)) + ".md"
    (journal / name).write_text((text or "")[:20000])
    return name


def response_text(resp):
    parts = resp.get("content") or []
    if isinstance(parts, str):
        return parts
    return "\n".join(p.get("text", "") for p in parts if isinstance(p, dict))


def agent_key(agent_id):
    key = str(agent_id or "")
    return (key[len("agent-"):] if key.startswith("agent-") else key) or None


def subagent_transcript(data, agent_id):
    """Subagent transcripts live in <session transcript without .jsonl>/subagents/agent-<id>.jsonl."""
    main = data.get("transcript_path")
    key = agent_key(agent_id)
    if not main or not key:
        return None
    main = os.path.expanduser(main)
    base = main[:-len(".jsonl")] if main.endswith(".jsonl") else main
    return os.path.join(base, "subagents", f"agent-{key}.jsonl")


def note_governor(run_dir, data, governor):
    """Record the governor's own transcript, so its tokens count too."""
    if data.get("agent_type") != governor:
        return
    if data.get("agent_id"):  # the governor is running as a subagent
        path = subagent_transcript(data, data["agent_id"])
    else:  # the governor is the main session (claude --agent governor)
        path = os.path.expanduser(data.get("transcript_path") or "")
    if path:
        append(run_dir, {"e": "gov", "path": path})


def handle(data):
    run_dir = find_run(data.get("cwd") or os.getcwd())
    if not run_dir:
        return
    config = json.loads((HERE / "team.json").read_text())
    team, governor = config["workers"], config["governor"]
    event = data.get("hook_event_name")

    if event in ("PreToolUse", "PostToolUse") and data.get("tool_name") == "Agent":
        tool_input = data.get("tool_input") or {}
        role = tool_input.get("subagent_type", "")
        if role not in team:
            return
        if event == "PreToolUse":
            note_governor(run_dir, data, governor)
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
                "path": subagent_transcript(data, resp.get("agentId")),
            })
        else:
            text = response_text(resp)
            append(run_dir, {
                "e": "agent_end",
                "id": data.get("tool_use_id"),
                "agent": agent_key(resp.get("agentId")),
                "resolved": resp.get("resolvedModel"),
                "findings": save_findings(run_dir, data.get("tool_use_id"), text),
                "verdict": parse_verdict(text),
                "issues": parse_issues(response_text(resp)),
                "ms": resp.get("totalDurationMs"),
                "path": subagent_transcript(data, resp.get("agentId")),
                # Usage of the final request only: a fallback if the transcript can't be read.
                "usage": resp.get("usage") if isinstance(resp.get("usage"), dict) else None,
            })

    elif event == "SubagentStart" and data.get("agent_type") in team:
        # Lets the board count a running agent's tokens before it finishes.
        append(run_dir, {
            "e": "agent_seen",
            "agent": agent_key(data.get("agent_id")),
            "role": data.get("agent_type"),
            "path": subagent_transcript(data, data.get("agent_id")),
        })

    elif event == "SubagentStop" and data.get("agent_type") in team:
        path = data.get("agent_transcript_path")
        append(run_dir, {
            "e": "agent_stop",
            "agent": agent_key(data.get("agent_id")),
            "verdict": parse_verdict(data.get("last_assistant_message")),
            "issues": parse_issues(data.get("last_assistant_message")),
            "findings": save_findings(run_dir, "agent-" + str(agent_key(data.get("agent_id"))),
                                      data.get("last_assistant_message")),
            "path": os.path.expanduser(path) if path else subagent_transcript(data, data.get("agent_id")),
        })


def main():
    try:
        handle(json.load(sys.stdin))
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
