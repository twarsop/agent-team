#!/usr/bin/env python3
"""Live board for agent-team runs.

  run_board.py start <plan.md>        begin a run (the governor calls this)
  run_board.py finish [--status S]    end the current run (done, stopped or failed)
  run_board.py watch [--once] [--no-color] [--repo PATH]
                                      show the live board for the current repository

Worker activity is recorded by run_hook.py, which Claude Code calls when the
governor starts or finishes an agent. The board reads those events and redraws
once a second. Standard library only; Python 3.8+.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROLES = [("implementer", "build"), ("tester", "test"), ("unit-reviewer", "review")]
SPINNER = "◐◓◑◒"


# ---------- locating runs ----------

def repo_root(start="."):
    try:
        out = subprocess.run(["git", "-C", str(start), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip())
    except OSError:
        pass
    return Path(start).resolve()


def runs_dir(root):
    return root / ".agent-team" / "runs"


def current_run(root):
    cur = runs_dir(root) / "current"
    if not cur.is_file():
        return None
    run = runs_dir(root) / cur.read_text().strip()
    return run if (run / "events.jsonl").is_file() else None


def append(run_dir, event):
    event["ts"] = round(time.time(), 3)
    line = (json.dumps(event, separators=(",", ":")) + "\n").encode()
    fd = os.open(run_dir / "events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def load_validator():
    for d in (HERE, HERE.parent / "planner"):
        if (d / "validate_plan.py").is_file():
            sys.path.insert(0, str(d))
            import validate_plan
            return validate_plan
    sys.exit("can't find validate_plan.py next to run_board.py")


# ---------- commands ----------

def cmd_start(plan_path):
    plan = Path(plan_path).resolve()
    if not plan.is_file():
        sys.exit(f"no plan at {plan_path}")
    text = plan.read_text(encoding="utf-8")
    errors, _, summary = load_validator().validate(text)
    if errors:
        sys.exit("plan has errors; run validate_plan.py on it first")
    root = repo_root(plan.parent)
    rd = runs_dir(root)
    rd.mkdir(parents=True, exist_ok=True)
    (rd / ".gitignore").write_text("*\n")  # run logs are local, not project history

    old = current_run(root)
    if old and not (old / "finished").exists():
        append(old, {"e": "run_finish", "status": "abandoned"})
        (old / "finished").write_text("abandoned\n")

    title = re.search(r"^# Plan:\s*(.+)$", text, re.M)
    run_id = time.strftime("%Y-%m-%d-%H%M%S")
    run = rd / run_id
    run.mkdir()
    try:
        plan_rel = str(plan.relative_to(root))
    except ValueError:
        plan_rel = str(plan)
    append(run, {
        "e": "run_start",
        "run": run_id,
        "plan": plan_rel,
        "title": title.group(1).strip() if title else plan.stem,
        "units": summary["unit_details"],
    })
    (rd / "current").write_text(run_id + "\n")
    print(f"Run {run_id} started for {plan_rel}.")
    print("Watch it live in another terminal, from this repository:")
    print("  agent-team watch      (or: python3 ~/.agent-team/run_board.py watch)")


def cmd_finish(status):
    root = repo_root()
    run = current_run(root)
    if not run:
        sys.exit("no active run")
    if (run / "finished").exists():
        print("run already finished")
        return
    append(run, {"e": "run_finish", "status": status})
    (run / "finished").write_text(status + "\n")
    print(f"Run {run.name} finished: {status}.")


# ---------- state ----------

def load_events(run):
    events = []
    with open(run / "events.jsonl", encoding="utf-8") as f:
        for line in f:
            try:
                events.append(json.loads(line))
            except ValueError:
                pass  # a partial line while a hook is mid-write
    return events


def fold(events):
    state = {"start": None, "finish": None, "jobs": [], "units": []}
    by_id, by_agent, early_stops = {}, {}, {}

    def finish_job(job, verdict, resolved=None, ms=None, ts=None):
        if job["status"] == "done":
            return
        job.update(status="done", end=ts)
        job["verdict"] = verdict or job.get("verdict")
        job["resolved"] = resolved or job.get("resolved")
        if ms:
            job["ms"] = ms

    for ev in events:
        e = ev.get("e")
        if e == "run_start":
            state["start"] = ev
            state["units"] = ev.get("units", [])
        elif e == "run_finish":
            state["finish"] = ev
        elif e == "agent_start":
            job = {"id": ev.get("id"), "role": ev.get("role"), "unit": ev.get("unit"),
                   "model": ev.get("model"), "start": ev["ts"], "status": "running",
                   "verdict": None, "resolved": None, "ms": None, "end": None}
            state["jobs"].append(job)
            if job["id"]:
                by_id[job["id"]] = job
        elif e in ("agent_bg", "agent_end"):
            job = by_id.get(ev.get("id"))
            if not job:
                continue
            agent = ev.get("agent")
            if ev.get("resolved"):
                job["resolved"] = ev["resolved"]
            if agent:
                by_agent[agent] = job
            if e == "agent_end":
                finish_job(job, ev.get("verdict"), ev.get("resolved"), ev.get("ms"), ev["ts"])
            elif agent in early_stops:
                stop = early_stops.pop(agent)
                finish_job(job, stop.get("verdict"), ts=stop["ts"])
        elif e == "agent_stop":
            job = by_agent.get(ev.get("agent"))
            if job:
                finish_job(job, ev.get("verdict"), ts=ev["ts"])
            else:
                early_stops[ev.get("agent")] = ev
    return state


def base_unit(unit):
    return (unit or "").split("-fix")[0]


def unit_view(unit, jobs):
    mine = [j for j in jobs if base_unit(j["unit"]) == unit["id"]]
    builds = [j for j in mine if j["role"] == "implementer"]
    round_start = builds[-1]["start"] if builds else 0
    stages = {}
    for role, _ in ROLES:
        cands = [j for j in mine if j["role"] == role and (role == "implementer" or j["start"] >= round_start)]
        stages[role] = cands[-1] if cands else None
    review = stages["unit-reviewer"]
    build = stages["implementer"]
    if not mine:
        status = "waiting"
    elif any(j["status"] == "running" for j in mine):
        status = "running"
    elif review and review["status"] == "done" and review["verdict"] == "PASS":
        status = "passed"
    elif review and review["verdict"] == "FAIL":
        status = "failed"
    elif build and build["verdict"] == "BLOCKED":
        status = "blocked"
    else:
        status = "in progress"
    return {"stages": stages, "status": status, "round": max(0, len(builds) - 1)}


# ---------- rendering ----------

class Paint:
    CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33",
             "blue": "34", "magenta": "35", "cyan": "36", "grey": "90"}

    def __init__(self, on):
        self.on = on

    def __call__(self, text, *styles):
        if not self.on or not styles:
            return text
        codes = ";".join(self.CODES[s] for s in styles)
        return f"\x1b[{codes}m{text}\x1b[0m"


def short_model(name):
    name = (name or "").lower()
    for m in ("opus", "sonnet", "haiku", "fable"):
        if m in name:
            return m
    return name[:6] or "?"


MODEL_COLOUR = {"opus": "magenta", "sonnet": "green", "haiku": "cyan", "fable": "blue"}


def fmt_dur(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}m{seconds % 60:02d}" if seconds < 3600 else f"{seconds // 3600}h{seconds % 3600 // 60:02d}"


def job_seconds(job, now):
    if job["status"] == "running":
        return now - job["start"]
    if job.get("ms"):
        return job["ms"] / 1000
    return (job.get("end") or now) - job["start"]


def visible_len(s):
    return len(re.sub(r"\x1b\[[0-9;]*m", "", s))


def pad(s, width):
    return s + " " * max(0, width - visible_len(s))


def stage_cell(label, job, now, p):
    if not job:
        return pad(p(f"{label} ·", "grey"), 24)
    model = short_model(job.get("resolved") or job.get("model"))
    m = p(f"{model:<6}", MODEL_COLOUR.get(model, "bold"))
    dur = fmt_dur(job_seconds(job, now))
    if job["status"] == "running":
        sym = p(SPINNER[int(now * 4) % 4], "yellow", "bold")
    elif job["verdict"] in ("FAIL", "BLOCKED"):
        sym = p("✖", "red", "bold")
    else:
        sym = p("✔", "green")
    if label == "review" and job["status"] == "done" and job["verdict"] in ("PASS", "FAIL"):
        sym = p(job["verdict"], "green" if job["verdict"] == "PASS" else "red", "bold")
    return pad(f"{label} {sym} {m} {p(dur, 'dim')}", 24)


def render(state, now, p, width=120):
    start = state["start"] or {}
    jobs = state["jobs"]
    fin = state["finish"]
    lines = []
    elapsed = fmt_dur(((fin or {}).get("ts") or now) - start.get("ts", now))
    run_status = (fin or {}).get("status", "running")
    status_col = {"running": "yellow", "done": "green"}.get(run_status, "red")
    lines.append(p(" agent-team ▸ ", "bold") + p(start.get("title", "?"), "bold"))
    lines.append(p(f" {start.get('plan', '')} · run {start.get('run', '')} · {elapsed} · ", "dim")
                 + p(run_status, status_col, "bold"))
    lines.append("")

    views = {u["id"]: unit_view(u, jobs) for u in state["units"]}
    passed = {uid for uid, v in views.items() if v["status"] == "passed"}
    waves = sorted({u["wave"] for u in state["units"] if u.get("wave") is not None})
    for w in waves:
        units = [u for u in state["units"] if u["wave"] == w]
        sts = [views[u["id"]]["status"] for u in units]
        if all(s == "passed" for s in sts):
            badge = p("✔ done", "green")
        elif all(s == "waiting" for s in sts):
            badge = p("· waiting", "grey")
        elif any(s in ("failed", "blocked") for s in sts) and not any(s == "running" for s in sts):
            badge = p("✖ needs fixes", "red")
        else:
            badge = p("● in progress", "yellow")
        lines.append(f" {p(f'WAVE {w}', 'bold')} {badge}")
        for u in units:
            v = views[u["id"]]
            name = u["name"] if len(u["name"]) <= 26 else u["name"][:25] + "…"
            head = f"   {pad(p(u['id'], 'bold'), 4)} {pad(name, 27)}"
            if v["status"] == "waiting":
                missing = [d for d in u.get("deps", []) if d not in passed]
                note = f"waiting for {', '.join(missing)}" if missing else "queued"
                lines.append(head + p(note, "grey"))
                continue
            cells = " ".join(stage_cell(label, v["stages"][role], now, p) for role, label in ROLES)
            extra = p(f" round {v['round'] + 1}", "yellow") if v["round"] else ""
            lines.append(head + cells + extra)
        lines.append("")

    finals = [j for j in jobs if (j["unit"] or "").upper() == "FINAL" or j["role"] == "final-reviewer"]
    if finals:
        last = finals[-1]
        count = f" attempt {len(finals)}" if len(finals) > 1 else ""
        lines.append(f" {p('FINAL REVIEW', 'bold')}{count}  " + stage_cell("review", last, now, p))
    else:
        lines.append(f" {p('FINAL REVIEW', 'bold')} {p('· waiting', 'grey')}")

    known = {u["id"] for u in state["units"]}
    stray = [j for j in jobs if base_unit(j["unit"]) not in known and j not in finals]
    if stray:
        lines.append(p(f" {len(stray)} agent(s) without a Unit: line in their brief", "grey"))

    running = [j for j in jobs if j["status"] == "running"]
    done = [j for j in jobs if j["status"] == "done"]

    def tally(js):
        counts = {}
        for j in js:
            m = short_model(j.get("resolved") or j.get("model"))
            counts[m] = counts.get(m, 0) + 1
        return ", ".join(p(f"{m} ×{n}", MODEL_COLOUR.get(m, "bold")) for m, n in sorted(counts.items())) or "none"

    lines.append("")
    lines.append(f" {p('now', 'bold')} {len(running)} running: {tally(running)}    "
                 f"{p('finished', 'bold')} {len(done)}: {tally(done)}")
    return lines


def cmd_watch(once, color, repo):
    root = repo_root(repo or ".")
    p = Paint(color)
    out = sys.stdout
    if not once:
        out.write("\x1b[?25l")  # hide cursor
    try:
        while True:
            run = current_run(root)
            now = time.time()
            if run:
                lines = render(fold(load_events(run)), now, p, shutil.get_terminal_size((120, 40)).columns)
            else:
                lines = [p(" agent-team", "bold"),
                         f" No run yet in {root}.",
                         " The board starts when the governor begins executing a plan."]
            frame = "\n".join(lines) + "\n"
            if once:
                out.write(frame)
                return
            out.write("\x1b[H\x1b[J" + frame)
            out.flush()
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if not once:
            out.write("\x1b[?25h\n")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "start" and len(rest) == 1:
        cmd_start(rest[0])
    elif cmd == "finish":
        status = rest[rest.index("--status") + 1] if "--status" in rest else "done"
        cmd_finish(status)
    elif cmd == "watch":
        repo = rest[rest.index("--repo") + 1] if "--repo" in rest else None
        color = "--no-color" not in rest and sys.stdout.isatty()
        cmd_watch("--once" in rest, color, repo)
    else:
        print(__doc__.strip())
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
