#!/usr/bin/env python3
"""agent-team status line for Claude Code.

Claude Code gives a status line command the session's plan usage (the 5-hour
and 7-day rate-limit windows, on Pro, Max and Ultra plans) and its estimated
cost. This records those figures for the live board, then:

- runs the status line you had before agent-team was installed, with the same
  input, and prints its output unchanged; or
- if you didn't have one, prints a short agent-team line while a run is active
  in this repository, and nothing otherwise.

It never fails loudly: if anything goes wrong it just prints what it can.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE / "statusline-previous.json"


def record(data):
    limits = data.get("rate_limits") or {}
    five, seven = limits.get("five_hour"), limits.get("seven_day")
    cost = (data.get("cost") or {}).get("total_cost_usd")
    if not (five or seven or cost is not None):
        return
    key = json.dumps({"five": five, "seven": seven, "cost": cost, "session": data.get("session_id")}, sort_keys=True)
    last = HERE / "usage-last.json"
    if last.is_file() and last.read_text() == key:
        return  # unchanged since the last update
    last.write_text(key)
    sample = {"ts": round(time.time(), 3), "five": five, "seven": seven, "cost": cost,
              "session": data.get("session_id")}
    fd = os.open(HERE / "usage.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(sample, separators=(",", ":")) + "\n").encode())
    finally:
        os.close(fd)


def own_line(data):
    """A short line about the active run, if there is one."""
    cwd = (data.get("workspace") or {}).get("current_dir") or data.get("cwd") or os.getcwd()
    for d in [Path(cwd), *Path(cwd).parents]:
        cur = d / ".agent-team" / "runs" / "current"
        if cur.is_file():
            run = cur.parent / cur.read_text().strip()
            if not (run / "events.jsonl").is_file() or (run / "finished").exists():
                return ""
            sys.path.insert(0, str(HERE))
            import run_board
            state = run_board.fold(run_board.load_events(run))
            running = sum(1 for j in state["jobs"] if j["status"] == "running")
            units = state["units"]
            passed = sum(1 for u in units if run_board.unit_view(u, state["jobs"])["status"] == "passed")
            title = (state["start"] or {}).get("title", "run")
            return f"agent-team ▸ {title} · {passed}/{len(units)} units passed · {running} running"
    return ""


def main():
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    try:
        record(data)
    except Exception:
        pass
    try:
        previous = json.loads(PREVIOUS.read_text()).get("statusLine") if PREVIOUS.is_file() else None
        command = (previous or {}).get("command")
        if command:
            out = subprocess.run(command, shell=True, input=raw, capture_output=True, text=True, timeout=10)
            sys.stdout.write(out.stdout)
            return
        line = own_line(data)
        if line:
            print(line)
    except Exception:
        pass


if __name__ == "__main__":
    main()
