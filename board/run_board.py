#!/usr/bin/env python3
"""Live board for agent-team runs.

  run_board.py start <plan.md> [--fresh]
                                      begin a run and open the live board (the governor calls this);
                                      refuses if the plan's last run was interrupted, unless --fresh
  run_board.py resume <plan.md>       reopen the plan's interrupted run and print where it got to
  run_board.py refresh-report <report.md> [--run RUN]
                                      recompute a report's Run statistics (default: the latest run)
  run_board.py checkpoint <what> <status> [note...]
                                      record progress in the run's journal (what: a unit such as U2,
                                      wave-1, final or run)
  run_board.py finish [--status S] [--report FILE]
                                      end the current run (done, stopped or failed); with a
                                      report, show it on the board and append run statistics
  run_board.py watch [--once] [--no-color] [--repo PATH]
                                      show the live board in this terminal
  run_board.py serve [--port N] [--repo PATH] [--opened-by-claude] [--idle-exit SECONDS]
                                      serve the live board as a web page (default port 4787)

When a run starts, the board opens by itself: in a tmux split pane if Claude Code
is running inside tmux, otherwise in your browser. If Claude already opened the
board (in the desktop app's Browser pane), nothing else opens. Choose with
[board] open = "auto" | "browser" | "tmux" | "none" in .agent-team/config.toml,
or the AGENT_TEAM_BOARD environment variable.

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
sys.path.insert(0, str(HERE))
from parsing import parse_issues, parse_units, parse_verdict, transcript_texts  # noqa: E402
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

def cmd_start(plan_path, fresh=False):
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

    try:
        plan_rel = str(plan.relative_to(root))
    except ValueError:
        plan_rel = str(plan)
    interrupted = resumable_run(root, plan_rel)
    if interrupted and not fresh:
        print(f"This plan's last run ({interrupted.name}) didn't finish. Resume it with:")
        print(f"  python3 {Path(__file__).resolve()} resume {plan_rel}")
        print("or start over with: start --fresh (the interrupted run's progress is then set aside).")
        sys.exit(3)

    old = current_run(root)
    if old and not (old / "finished").exists():
        append(old, {"e": "run_finish", "status": "abandoned"})
        (old / "finished").write_text("abandoned\n")
    if interrupted and fresh and interrupted != old and not (interrupted / "finished").exists():
        append(interrupted, {"e": "run_finish", "status": "abandoned"})
        (interrupted / "finished").write_text("abandoned\n")

    title = re.search(r"^# Plan:\s*(.+)$", text, re.M)
    base_id = time.strftime("%Y-%m-%d-%H%M%S")
    run_id, n = base_id, 1
    while True:  # two runs can start in the same second
        run = rd / run_id
        try:
            run.mkdir()
            break
        except FileExistsError:
            n += 1
            run_id = f"{base_id}-{n}"
    append(run, {
        "e": "run_start",
        "limits": run_limits(root),
        "run": run_id,
        "plan": plan_rel,
        "title": title.group(1).strip() if title else plan.stem,
        "units": summary["unit_details"],
    })
    (rd / "current").write_text(run_id + "\n")
    print(f"Run {run_id} started for {plan_rel}.")
    print(open_viewer(root))


# ---------- opening the board automatically ----------

DEFAULT_PORT = 4787
# The board server keeps running while a run is active or a board page is open (open pages
# poll every second; background tabs at least once a minute). Once the run has finished and
# no page has polled for this long, it stops.
IDLE_EXIT = 180


def open_mode(root):
    mode = os.environ.get("AGENT_TEAM_BOARD", "").strip().lower()
    cfg = root / ".agent-team" / "config.toml"
    if not mode and cfg.is_file():
        m = re.search(r'^\s*\[board\][^\[]*?^\s*open\s*=\s*"(\w+)"', cfg.read_text(), re.M | re.S)
        mode = m.group(1).lower() if m else ""
    return mode if mode in ("auto", "browser", "tmux", "none") else "auto"


def server_info(root):
    """The board server for this repository, if one is running."""
    f = runs_dir(root) / "server.json"
    try:
        info = json.loads(f.read_text())
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/state.json", timeout=1) as r:
            if json.loads(r.read()).get("repo") == str(root):
                return info
    except Exception:
        pass
    return None


def ensure_server(root):
    """Return (info, started): the running board server, starting one in the background if needed."""
    info = server_info(root)
    if info:
        return info, False
    log = open(runs_dir(root) / "server.log", "ab")
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "serve", "--repo", str(root),
                      "--idle-exit", str(IDLE_EXIT)],
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    for _ in range(50):
        time.sleep(0.1)
        info = server_info(root)
        if info:
            return info, True
    return None, False


def tmux_pane_alive(pane):
    out = subprocess.run(["tmux", "list-panes", "-a", "-F", "#{pane_id}"], capture_output=True, text=True)
    return out.returncode == 0 and pane in out.stdout.split()


def open_viewer(root):
    mode = open_mode(root)
    if mode == "none":
        return "Live board: off. Run `agent-team watch` or `agent-team watch --web` to see it."

    in_tmux = bool(os.environ.get("TMUX")) and shutil.which("tmux")
    if mode == "tmux" or (mode == "auto" and in_tmux):
        if not in_tmux:
            return "Live board: Claude Code isn't running inside tmux; run `agent-team watch` to see it."
        pane_file = runs_dir(root) / "tmux_pane"
        if pane_file.is_file() and tmux_pane_alive(pane_file.read_text().strip()):
            return "Live board: following this run in the tmux pane beside you."
        cmd = f'"{sys.executable}" "{Path(__file__).resolve()}" watch --repo "{root}"'
        out = None
        for size in (["-l", "45%"], ["-p", "45"]):  # -l N% needs tmux 3.1+; -p works on older versions
            out = subprocess.run(["tmux", "split-window", "-h", "-d", *size, "-P", "-F", "#{pane_id}", cmd],
                                 capture_output=True, text=True)
            if out.returncode == 0:
                break
        if out.returncode == 0:
            pane_file.write_text(out.stdout.strip() + "\n")
            return "Live board: opened in a tmux pane beside you."
        return "Live board: couldn't open a tmux pane; run `agent-team watch` to see it."

    info, started = ensure_server(root)
    if not info:
        return "Live board: couldn't start the board server; run `agent-team watch` to see it."
    url = f"http://127.0.0.1:{info['port']}"
    if info.get("opened_by_claude"):
        return f"Live board: already open in the Browser pane ({url})."
    if not started:
        return f"Live board: the board already open at {url} has switched to this run."
    import webbrowser
    try:
        opened = webbrowser.open(url, new=2)
    except Exception:
        opened = False
    if opened:
        return f"Live board: opened in your browser at {url}."
    return f"Live board: open {url} in a browser to watch."


# ---------- checkpoints and resuming ----------

def run_meta(run):
    try:
        return next(e for e in load_events(run) if e.get("e") == "run_start")
    except (StopIteration, OSError):
        return None


def resumable_run(root, plan_rel):
    """The plan's most recent run, if it didn't finish successfully."""
    rd = runs_dir(root)
    if not rd.is_dir():
        return None
    for run in sorted((d for d in rd.iterdir() if (d / "events.jsonl").is_file()), reverse=True):
        meta = run_meta(run)
        if not meta or meta.get("plan") != plan_rel:
            continue
        status = (run / "finished").read_text().strip() if (run / "finished").exists() else None
        return None if status == "done" else run
    return None


def cmd_checkpoint(what, status, note):
    run = current_run(repo_root())
    if not run or (run / "finished").exists():
        sys.exit("no active run to checkpoint")
    journal = run / "journal"
    journal.mkdir(exist_ok=True)
    entry = {"ts": round(time.time(), 3), "what": what, "status": status, "note": note}
    with open(journal / "checkpoints.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    print(f"Checkpoint: {what} {status}.")


def load_checkpoints(run):
    f = run / "journal" / "checkpoints.jsonl"
    out = []
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def resume_summary(run, root):
    """Where an interrupted run got to, written for the governor to carry on from."""
    state = load_state(run)
    start = state["start"] or {}
    jobs = state["jobs"]
    cps = load_checkpoints(run)
    latest = {}
    for c in cps:
        latest[c["what"]] = c
    last_ts = max([j["start"] for j in jobs] + [j["end"] for j in jobs if j.get("end")] + [c["ts"] for c in cps]
                  + [start.get("ts", 0)])
    ago = fmt_dur(time.time() - last_ts)
    lines = [f"Resuming run {start.get('run')} of {start.get('plan')}.",
             f"Started {time.strftime('%Y-%m-%d %H:%M', time.localtime(start.get('ts', 0)))}; "
             f"last activity {time.strftime('%H:%M', time.localtime(last_ts))} ({ago} ago).", ""]
    limits = dict({"max_fix_rounds": 3, "max_final_reviews": 2}, **(start.get("limits") or {}))

    def findings_for(job):
        name = job.get("findings")
        f = run / "journal" / name if name else None
        return f.read_text(encoding="utf-8").strip() if f and f.is_file() else None

    lines.append("## Units")
    for u in state["units"]:
        v = unit_view(u, jobs)
        mine = [j for j in jobs if in_unit(j, u["id"])]
        cp = latest.get(u["id"])
        head = f"- {u['id']} {u['name']} (wave {u['wave']}): "
        if cp:
            head += f"checkpoint '{cp['status']}'" + (f": {cp['note']}" if cp.get("note") else "")
            head += f". From the agents' records: {v['status']}, fix round {v['round']} of {limits['max_fix_rounds']}."
        elif not mine:
            head += "not started."
        else:
            head += f"no checkpoint; from the agents' records: {v['status']}, fix round {v['round']} of {limits['max_fix_rounds']}."
            if v["status"] == "passed":
                head += " Confirm it was merged before relying on it."
        lines.append(head)
        reviews = [j for j in mine if j["role"] == "unit-reviewer" and j["status"] == "done"]
        if reviews and reviews[-1]["verdict"] == "FAIL":
            text = findings_for(reviews[-1])
            lines.append("  Latest review failed. Its findings:" if text else
                         "  Latest review failed; its findings weren't saved.")
            if text:
                lines += ["    " + l for l in text.splitlines()]
    finals = [j for j in jobs if j["role"] == "final-reviewer" and j["status"] == "done"]
    lines += ["", "## Final review"]
    if not finals:
        lines.append("Not run yet." + (f" Checkpoint: {latest['final']['status']}." if "final" in latest else ""))
    else:
        lines.append(f"{len(finals)} of {limits['max_final_reviews']} attempts; latest {finals[-1]['verdict'] or 'unknown'}.")
        if finals[-1]["verdict"] == "FAIL" and findings_for(finals[-1]):
            lines += ["    " + l for l in findings_for(finals[-1]).splitlines()]

    lost = [j for j in jobs if j["status"] == "running"]
    lines += ["", "## Agents cut off by the interruption"]
    if lost:
        lines.append("These were still running when the run stopped. Their work may be partial: check what they "
                     "changed and redo the step.")
        lines += [f"- {j['role']} for {j['unit'] or 'unknown unit'}, started "
                  f"{time.strftime('%H:%M', time.localtime(j['start']))}" for j in lost]
    else:
        lines.append("None.")
    other = [c for c in cps if c["what"] not in {u["id"] for u in state["units"]} | {"final"}]
    if other:
        lines += ["", "## Other checkpoints"]
        lines += [f"- {c['what']} {c['status']}" + (f": {c['note']}" if c.get("note") else "") for c in other[-10:]]
    lines += ["", "## Before carrying on",
              "- Check the repository's state: `git status`, `git log --oneline -10` and `git worktree list`. "
              "Merge or discard leftover worktrees as the checkpoints indicate.",
              "- Carry on from here. Don't redo units that are passed and merged."]
    return "\n".join(lines)


def cmd_resume(plan_path):
    plan = Path(plan_path).resolve()
    root = repo_root(plan.parent)
    try:
        plan_rel = str(plan.relative_to(root))
    except ValueError:
        plan_rel = str(plan)
    run = resumable_run(root, plan_rel)
    if not run:
        print(f"No interrupted run for {plan_rel}. Start it with: run_board.py start {plan_rel}")
        sys.exit(1)
    if (run / "finished").exists():
        (run / "finished").unlink()
    append(run, {"e": "run_resume"})
    (runs_dir(root) / "current").write_text(run.name + "\n")
    print(resume_summary(run, root))
    print("")
    print(open_viewer(root))


def run_limits(root):
    """Fix-round limits for this run: installed defaults, overridden by the repo's config,
    as the governor applies them."""
    limits = {"max_fix_rounds": 3, "max_final_reviews": 2}
    try:
        limits.update(json.loads((HERE / "team.json").read_text()).get("limits") or {})
    except (OSError, ValueError):
        pass
    cfg = root / ".agent-team" / "config.toml"
    if cfg.is_file():
        text = cfg.read_text()
        for key in limits:
            m = re.search(rf"^\s*{key}\s*=\s*(\d+)", text, re.M)
            if m:
                limits[key] = int(m.group(1))
    return limits


def cmd_refresh_report(report, run_id=None):
    """Recompute a report's Run statistics, for example after a fix to how the board
    reads agents' results."""
    path = Path(report).resolve()
    if not path.is_file():
        sys.exit(f"no report at {report}")
    root = repo_root(path.parent)
    run = runs_dir(root) / run_id if run_id else current_run(root)
    if not run or not (run / "events.jsonl").is_file():
        sys.exit("can't find the run's records; pass --run <run id> (a folder in .agent-team/runs/)")
    path.write_text(with_run_stats(path.read_text(encoding="utf-8"), snapshot(root, run=run)), encoding="utf-8")
    snap = snapshot(root, run=run)
    print(f"Refreshed the run statistics in {path.name} from run {run.name}: "
          f"{snap['stats']['units_passed']} of {snap['stats']['units_total']} units passed.")


def cmd_finish(status, report=None):
    root = repo_root()
    run = current_run(root)
    if not run:
        sys.exit("no active run")
    if (run / "finished").exists():
        print("run already finished")
        return
    event = {"e": "run_finish", "status": status}
    report_path = None
    if not report:
        report = find_report(root, run)
        if report:
            print(f"Found this run's report: {Path(report).relative_to(root)}")
    if report:
        report_path = Path(report).resolve()
        if not report_path.is_file():
            sys.exit(f"no report at {report}")
        try:
            event["report"] = str(report_path.relative_to(root))
        except ValueError:
            event["report"] = str(report_path)
    append(run, event)
    (run / "finished").write_text(status + "\n")
    print(f"Run {run.name} finished: {status}.")
    if status == "done" and (run / "journal").exists():
        shutil.rmtree(run / "journal")  # the run completed, so its resume journal isn't needed
    elif status != "done":
        print("Its journal is kept, so it can be resumed: run_board.py resume <plan>.")
    if report_path:
        text = report_path.read_text(encoding="utf-8")
        report_path.write_text(with_run_stats(text, snapshot(root)), encoding="utf-8")
        print(f"Report: {event['report']} (run statistics added; it's on the live board too).")


STATS_HEADING = "## Run statistics"


def find_report(root, run):
    """The newest <plan>-report-*.md written since the run started, if the governor
    closed the run without naming its report."""
    start = next((e for e in load_events(run) if e.get("e") == "run_start"), None)
    if not start or not start.get("plan"):
        return None
    plan = root / start["plan"]
    found = sorted((p for p in plan.parent.glob(plan.stem + "-report-*.md") if p.stat().st_mtime >= start["ts"] - 1),
                   key=lambda p: p.stat().st_mtime)
    return str(found[-1]) if found else None


def _cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
    return out


def _when(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "—"


def _severity_text(counts):
    parts = [f"{counts[s]} {s}" for s in SEVERITIES if counts.get(s)]
    return ", ".join(parts) or "none"


def _stage_text(st):
    if st["state"] == "none":
        return "—"
    if st["state"] == "running":
        mark = "running"
    elif st["state"] == "fail":
        mark = "✖"
    else:
        mark = "✔"
    return f"{mark} {st.get('model', '')} {fmt_dur(st['secs'])}".strip()


def with_run_stats(text, snap):
    """Add (or refresh) the Run statistics section at the end of a report: everything the
    live board shows, so the stored report is a complete record of the run."""
    st = snap["stats"]
    plan = st.get("plan") or {}
    tok = st["tokens"]
    final = snap.get("final")
    found = {s: 0 for s in SEVERITIES}
    for w in snap["waves"]:
        for u in w["units"]:
            for s in SEVERITIES:
                found[s] += u["issues"]["found"].get(s, 0)
    if final:
        for s in SEVERITIES:
            found[s] += final["issues"]["found"].get(s, 0)
    agent_secs = sum(m["secs"] for m in snap["models"])
    running = st["agents_running"]

    overview = [
        ("Status", snap["status"]),
        ("Started", _when(snap.get("started_at"))),
        ("Finished", _when(snap.get("ended_at"))),
        ("Time", fmt_dur(snap["elapsed"])),
        ("Units passed", f"{st['units_passed']} of {st['units_total']}, in {st['waves_total']} wave{'s' if st['waves_total'] != 1 else ''}"),
        ("Final review", ("passed" if st["final_passed"] else "not passed")
                         + (f", attempt {final['attempts']} of {final['max_attempts']}" if final else ", not run")),
        ("Fix rounds", str(st["fix_rounds"])),
        ("Issues found", f"{sum(found.values())} ({_severity_text(found)})"),
        ("Issues still open", str(st["issues_open"])),
        ("Agents", f"{st['agents_finished']} finished" + (f", {running} still running" if running else "")),
        ("Agent time", f"{fmt_dur(agent_secs)} in total across agents"),
        ("Tokens", f"{fmt_tokens(tok['total'])} (output {fmt_tokens(tok['output'])}, input {fmt_tokens(tok['input'])}, "
                   f"cache read {fmt_tokens(tok['cache_read'])}, cache write {fmt_tokens(tok['cache_write'])})"
                   + ("" if st["tokens_exact"] else ", partly estimated")),
    ]
    if plan.get("cost") is not None:
        overview.append(("Estimated cost", f"≈ ${plan['cost']:.2f} at list prices"))

    lines = [STATS_HEADING, "", "_Added by agent-team from the run's live board. Times are local._", "",
             "### Overview", ""] + _table(["Measure", "Value"], overview)

    unit_rows = []
    for w in snap["waves"]:
        for u in w["units"]:
            result = {"waiting": "not started"}.get(u["status"], u["status"])
            open_ = u["issues"]["open"]
            unit_rows.append([f"{u['id']} {u['name']}", w["wave"], result, u["fix_rounds"],
                              _severity_text(u["issues"]["found"]),
                              ", ".join(f"{n} {s}" for s, n in open_.items()) or "none",
                              fmt_tokens(u["tokens"])] + [_stage_text(s) for s in u["stages"]])
    lines += ["", "### Units", ""] + _table(
        ["Unit", "Wave", "Result", "Fix rounds", "Issues found", "Open", "Tokens", "Build", "Test", "Review"], unit_rows)

    lines += ["", "### Final review", ""]
    if final:
        open_ = final["issues"]["open"]
        lines += _table(["Attempts", "Result", "Issues found", "Open", "Model and time"],
                        [[f"{final['attempts']} of {final['max_attempts']}", "passed" if st["final_passed"] else "not passed",
                          _severity_text(final["issues"]["found"]),
                          ", ".join(f"{n} {s}" for s, n in open_.items()) or "none", _stage_text(final)]])
    else:
        lines.append("Not run.")

    if snap["models"]:
        lines += ["", "### Models", ""] + _table(
            ["Model", "Tokens", "Share", "Output", "Input", "Cache read", "Cache write", "Agents", "Agent time", "Roles"],
            [[m["model"], fmt_tokens(m["total"]), f"{m['share']}%", fmt_tokens(m["tokens"]["output"]),
              fmt_tokens(m["tokens"]["input"]), fmt_tokens(m["tokens"]["cache_read"]),
              fmt_tokens(m["tokens"]["cache_write"]), m["agents"], fmt_dur(m["secs"]) if m["agents"] else "—",
              ", ".join(m["roles"])] for m in snap["models"]])

    lines += ["", "### Plan usage", ""]
    windows = [("Session (5-hour)", plan.get("five_hour")), ("Week (7-day)", plan.get("seven_day"))]
    if any(w for _, w in windows):
        rows = []
        for name, w in windows:
            if not w:
                rows.append([name, "—", "—", "—", "not recorded"])
                continue
            start = f"{w['start']:.1f}%" if w.get("start") is not None else "—"
            delta = f"+{w['delta']:.1f}%" if w.get("delta") is not None else "—"
            rows.append([name, start, f"{w['now']:.1f}%", delta, _when(w.get("resets_at"))])
        lines += _table(["Limit", "At start", "At end", "Used by this run", "Resets"], rows)
    else:
        lines.append("Not recorded. Plan usage comes from agent-team's status line, on Pro, Max and Ultra plans.")

    section = "\n".join(lines) + "\n"
    if STATS_HEADING in text:
        before = text[:text.index(STATS_HEADING)]
        rest = text[text.index(STATS_HEADING) + len(STATS_HEADING):]
        nxt = re.search(r"^## ", rest, re.M)
        return before + section + ("\n" + rest[nxt.start():] if nxt else "")
    return text.rstrip("\n") + "\n\n" + section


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
    state = {"start": None, "finish": None, "jobs": [], "units": [], "gov_path": None}
    by_id, by_agent, early_stops = {}, {}, {}

    def note_findings(job, name):
        if name and not job.get("findings"):
            job["findings"] = name

    def finish_job(job, verdict, resolved=None, ms=None, ts=None, issues=None):
        if job["status"] != "done":
            job.update(status="done", end=ts)
        job["verdict"] = job.get("verdict") or verdict
        job["issues"] = job.get("issues") or issues
        job["resolved"] = resolved or job.get("resolved")
        if ms:
            job["ms"] = ms

    def bind(job, agent, path):
        """Attach a subagent id and transcript to a job. A firm binding (from the
        Agent tool's own result) overrides a guess made at SubagentStart."""
        if not agent:
            return
        other = by_agent.get(agent)
        if other is not None and other is not job:
            other["agent"], other["path"] = None, None
        if job.get("agent") and job["agent"] != agent:
            by_agent.pop(job["agent"], None)
        job["agent"] = agent
        job["path"] = path or job.get("path")
        by_agent[agent] = job

    for ev in events:
        e = ev.get("e")
        if e == "run_start":
            state["start"] = ev
            state["units"] = ev.get("units", [])
        elif e == "run_finish":
            state["finish"] = ev
        elif e == "run_resume":
            state["finish"] = None
            state["resumes"] = state.get("resumes", 0) + 1
        elif e == "gov":
            state["gov_path"] = ev.get("path")
        elif e == "agent_start":
            units = ev.get("units") or ([ev["unit"]] if ev.get("unit") else [])
            job = {"id": ev.get("id"), "role": ev.get("role"), "unit": units[0] if units else None, "units": units,
                   "model": ev.get("model"), "start": ev["ts"], "status": "running",
                   "verdict": None, "resolved": None, "ms": None, "end": None,
                   "agent": None, "path": None, "fallback": None, "issues": None}
            state["jobs"].append(job)
            if job["id"]:
                by_id[job["id"]] = job
        elif e == "agent_seen":
            # Best guess: the oldest running job of this role that has no subagent yet.
            if ev.get("agent") in by_agent:
                continue
            for job in state["jobs"]:
                if job["role"] == ev.get("role") and job["status"] == "running" and not job.get("agent"):
                    bind(job, ev.get("agent"), ev.get("path"))
                    break
        elif e in ("agent_bg", "agent_end"):
            job = by_id.get(ev.get("id"))
            if not job:
                continue
            agent = ev.get("agent")
            if ev.get("resolved"):
                job["resolved"] = ev["resolved"]
            bind(job, agent, ev.get("path"))
            note_findings(job, ev.get("findings"))
            if e == "agent_end":
                if ev.get("usage"):
                    job["fallback"] = ev["usage"]
                stop = early_stops.pop(agent, None)
                note_findings(job, (stop or {}).get("findings"))
                finish_job(job, ev.get("verdict") or (stop or {}).get("verdict"), ev.get("resolved"),
                           ev.get("ms"), ev["ts"], ev.get("issues") or (stop or {}).get("issues"))
                if stop and stop.get("path"):
                    job["path"] = job["path"] or stop["path"]
            elif agent in early_stops:
                stop = early_stops.pop(agent)
                if stop.get("path"):
                    job["path"] = stop["path"]
                finish_job(job, stop.get("verdict"), ts=stop["ts"], issues=stop.get("issues"))
        elif e == "agent_stop":
            job = by_agent.get(ev.get("agent"))
            if job:
                note_findings(job, ev.get("findings"))
                if ev.get("path"):
                    job["path"] = ev["path"]
                finish_job(job, ev.get("verdict"), ts=ev["ts"], issues=ev.get("issues"))
            else:
                early_stops[ev.get("agent")] = ev
    return state


# ---------- token and plan usage ----------

TOKEN_FIELDS = (("input", "input_tokens"), ("output", "output_tokens"),
                ("cache_write", "cache_creation_input_tokens"), ("cache_read", "cache_read_input_tokens"))
_TRANSCRIPTS = {}


def zero_tokens():
    return {k: 0 for k, _ in TOKEN_FIELDS}


def add_tokens(acc, usage):
    for k, src in TOKEN_FIELDS:
        acc[k] += int(usage.get(src) or usage.get(k) or 0)
    return acc


def token_total(acc):
    return sum(acc.values())


def iso_ts(value):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def transcript_tokens(path, since=None):
    """{model: token counts} for one transcript. Read incrementally and cached, so
    re-reading a growing transcript every second only parses the new lines."""
    if not path or not os.path.isfile(path):
        return None
    cache = _TRANSCRIPTS.setdefault((path, since), {"offset": 0, "msgs": {}})
    size = os.path.getsize(path)
    if size < cache["offset"]:
        cache.update(offset=0, msgs={})
    with open(path, "rb") as f:
        f.seek(cache["offset"])
        chunk = f.read()
    end = chunk.rfind(b"\n")
    if end >= 0:
        for line in chunk[:end].splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") if isinstance(rec, dict) else None
            if rec.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                continue
            if since and (iso_ts(rec.get("timestamp")) or since) < since:
                continue
            model = msg.get("model") or ""
            if model.startswith("<"):  # synthetic messages carry no real usage
                continue
            # A response is written as several lines with the same message id; count it once.
            cache["msgs"][msg.get("id") or rec.get("uuid") or id(rec)] = (model, msg["usage"])
        cache["offset"] += end + 1
    totals = {}
    for model, usage in cache["msgs"].values():
        add_tokens(totals.setdefault(short_model(model), zero_tokens()), usage)
    return totals


def job_tokens(job):
    """(model -> tokens, exact?) for one agent."""
    found = transcript_tokens(job.get("path"))
    if found is not None:
        return found, True
    if job.get("fallback"):
        model = short_model(job.get("resolved") or job.get("model"))
        return {model: add_tokens(zero_tokens(), job["fallback"])}, False
    return {}, job["status"] == "running"


def load_usage_samples():
    f = Path.home() / ".agent-team" / "usage.jsonl"
    samples = []
    if f.is_file():
        for line in f.read_text().splitlines():
            try:
                samples.append(json.loads(line))
            except ValueError:
                pass
    return samples


def window_usage(samples, key, start, end):
    """Current use of one plan window, and how much it grew during the run."""
    seq = [s for s in samples if isinstance(s.get(key), dict) and s[key].get("used_percentage") is not None]
    if not seq:
        return None
    cur = seq[-1]
    before = [s for s in seq if s["ts"] <= start]
    base = before[-1] if before else next((s for s in seq if s["ts"] >= start), None)
    delta = None
    if base is not None:
        delta, prev = 0.0, base
        for s in seq[seq.index(base) + 1:]:
            if end and s["ts"] > end:
                break
            if s[key].get("resets_at") != prev[key].get("resets_at"):
                delta += s[key]["used_percentage"]  # the window reset during the run
            else:
                delta += s[key]["used_percentage"] - prev[key]["used_percentage"]
            prev = s
        delta = round(delta, 1)
    return {"now": round(cur[key]["used_percentage"], 1), "resets_at": cur[key].get("resets_at"),
            "delta": delta, "updated": cur["ts"],
            "start": round(base[key]["used_percentage"], 1) if base is not None else None}


def plan_usage(start, end):
    samples = load_usage_samples()
    if not samples:
        return None
    five = window_usage(samples, "five", start, end)
    seven = window_usage(samples, "seven", start, end)
    cost = None
    costs = [s for s in samples if s.get("cost") is not None]
    if costs:
        cur = costs[-1]
        same = [s for s in costs if s.get("session") == cur.get("session") and s["ts"] <= start]
        later = [s for s in costs if s.get("session") == cur.get("session") and s["ts"] >= start]
        base = same[-1] if same else (later[0] if later else None)
        if base is not None:
            cost = round(cur["cost"] - base["cost"], 2)
    if not five and not seven and cost is None:
        return None
    return {"five_hour": five, "seven_day": seven, "cost": cost}


def base_unit(unit):
    return (unit or "").split("-fix")[0]


def in_unit(job, uid):
    """Whether a job worked on a unit. A brief can name several units (`Units: U2, U3`)."""
    return any(base_unit(u) == uid for u in job.get("units") or [])


def is_final(job):
    return job["role"] == "final-reviewer" or any((u or "").upper() == "FINAL" for u in job.get("units") or [])


_REPAIRED = {}


def repair_jobs(jobs):
    """Fill in what the hook couldn't read when the agent ran: a verdict written in an
    unexpected format, or a brief whose unit line wasn't recognised. Re-reads the
    agent's transcript, so runs recorded before a parser fix correct themselves."""
    for j in jobs:
        need_verdict = j["status"] == "done" and not j.get("verdict")
        need_units = not j.get("units")
        if not (need_verdict or need_units) or not j.get("path") or not os.path.isfile(j["path"]):
            continue
        key = (j["path"], os.path.getmtime(j["path"]))
        if key not in _REPAIRED:
            _REPAIRED[key] = transcript_texts(j["path"])
        brief, reply = _REPAIRED[key]
        if need_verdict:
            j["verdict"] = parse_verdict(reply)
            if j["role"] in ("unit-reviewer", "final-reviewer") and not j.get("issues"):
                j["issues"] = parse_issues(reply)
        if need_units:
            j["units"] = parse_units(brief)
            j["unit"] = j["units"][0] if j["units"] else None
    return jobs


def load_state(run):
    state = fold(load_events(run))
    repair_jobs(state["jobs"])
    return state


def unit_view(unit, jobs):
    mine = [j for j in jobs if in_unit(j, unit["id"])]
    builds = [j for j in mine if j["role"] == "implementer"]
    round_start = builds[-1]["start"] if builds else 0
    stages = {}
    for role, _ in ROLES:
        cands = [j for j in mine if j["role"] == role and (role == "implementer" or j["start"] >= round_start)]
        stages[role] = cands[-1] if cands else None
    review = stages["unit-reviewer"]
    build = stages["implementer"]
    # A unit passes when every stage (build, test, review) of its latest round is ticked:
    # finished, and not FAIL or BLOCKED. A wave passes when all its units pass.
    marks = {role: stage_mark(job) for role, job in stages.items()}
    if not mine:
        status = "waiting"
    elif any(j["status"] == "running" for j in mine):
        status = "running"
    elif all(m == "tick" for m in marks.values()):
        status = "passed"
    elif build and build["verdict"] == "BLOCKED":
        status = "blocked"
    elif "cross" in marks.values():
        status = "failed"
    else:
        status = "in progress"
    reviews = [j for j in mine if j["role"] == "unit-reviewer" and j["status"] == "done"]
    issues = review_issues(reviews)
    issues["fixing"] = bool(issues["open"]) and build is not None and reviews and build["start"] > reviews[-1]["start"]
    return {"stages": stages, "status": status, "round": max(0, len(builds) - 1), "issues": issues}


SEVERITIES = ("blocker", "major", "minor")


def review_issues(reviews):
    """Issue counts from a sequence of reviews: everything found so far, and what's still open
    (the blockers and majors from the latest review, if it failed). Minors never fail a review,
    so they're reported as notes rather than open issues."""
    found = {s: 0 for s in SEVERITIES}
    for r in reviews:
        for s, n in (r.get("issues") or {}).items():
            if s in found:
                found[s] += n
    last = reviews[-1] if reviews else None
    last_issues = (last or {}).get("issues") or {}
    open_ = {s: last_issues.get(s, 0) for s in ("blocker", "major")} if last and last["verdict"] == "FAIL" else {}
    if last and last["verdict"] == "FAIL" and not any(open_.values()):
        open_ = {"unspecified": 1}  # failed, but its findings weren't in the expected format
    return {"found": found, "open": {s: n for s, n in open_.items() if n},
            "notes": last_issues.get("minor", 0) if last else 0}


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


FAMILIES = ("opus", "sonnet", "haiku", "fable", "mythos")


def short_model(name):
    """A model's display name with its version when known: 'claude-opus-5-6' -> 'opus 5.6',
    'claude-sonnet-4-5-20250929' -> 'sonnet 4.5', 'claude-3-5-haiku-20241022' -> 'haiku 3.5'.
    A bare alias such as 'opus' (before the agent has said which model it ran on) stays as it is."""
    name = (name or "").lower().strip()
    if name.startswith("<"):
        return "?"
    for fam in FAMILIES:
        if fam not in name:
            continue
        parts = [x for x in re.split(r"[-_.\s@\[\]]+", name) if x and x != "claude"]
        i = parts.index(fam) if fam in parts else -1
        # A version is the short numbers after the family (new IDs) or before it (old IDs);
        # long numbers are dates and are dropped.
        after = [x for x in parts[i + 1:] if x.isdigit() and len(x) <= 2] if i >= 0 else []
        before = [x for x in parts[:max(i, 0)] if x.isdigit() and len(x) <= 2]
        ver = ".".join((after or before)[:2])
        return f"{fam} {ver}" if ver else fam
    return name[:12] or "?"


def model_family(name):
    return (name or "").split(" ")[0]


MODEL_COLOUR = {}  # models aren't colour-coded; colour is kept for the Council and the crews


def fmt_dur(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}m{seconds % 60:02d}" if seconds < 3600 else f"{seconds // 3600}h{seconds % 3600 // 60:02d}"


def fmt_tokens(n):
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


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


# ---------- snapshot (shared by the terminal and web boards) ----------

def stage_mark(job):
    """None (not started), "running", "cross" (FAIL or BLOCKED) or "tick" (finished otherwise)."""
    if not job:
        return None
    if job["status"] == "running":
        return "running"
    return "cross" if job.get("verdict") in ("FAIL", "BLOCKED") else "tick"


def stage_view(job, now):
    mark = stage_mark(job)
    if mark is None:
        return {"state": "none"}
    st = {"running": "running", "cross": "fail", "tick": "pass"}[mark]
    return {"state": st, "model": job.get("seen") or short_model(job.get("resolved") or job.get("model")),
            "secs": int(job_seconds(job, now)), "verdict": job["verdict"]}


def load_report(root, fin):
    rel = (fin or {}).get("report")
    if not rel:
        return None
    path = Path(rel) if os.path.isabs(rel) else root / rel
    try:
        return {"path": rel, "markdown": path.read_text(encoding="utf-8")}
    except OSError:
        return {"path": rel, "markdown": None}


def governor_view(state, views, finals, gov_tokens, now, run):
    """What the governor is doing, from what its agents are doing and its checkpoints."""
    jobs = state["jobs"]
    fin = state["finish"]
    running = [j for j in jobs if j["status"] == "running"]
    crew_running = [j for j in running if j["role"] != "final-reviewer"]
    waves = sorted({u["wave"] for u in state["units"] if u.get("wave") is not None})
    pending_waves = [w for w in waves if any(views[u["id"]]["status"] != "passed"
                                              for u in state["units"] if u["wave"] == w)]
    if fin:
        activity = {"done": "finished: report written", "stopped": "stopped: decision needed",
                    "failed": "finished: criteria unmet", "abandoned": "set aside"}.get(fin.get("status"), "finished")
        status = "done" if fin.get("status") == "done" else "stopped"
    elif any(j["role"] == "final-reviewer" for j in running):
        activity, status = "waiting on the final review", "running"
    elif crew_running:
        waves_now = sorted({u["wave"] for j in crew_running for u in state["units"]
                            if in_unit(j, u["id"]) and u.get("wave") is not None})
        where = f" in wave {', '.join(map(str, waves_now))}" if waves_now else ""
        n = len(crew_running)
        activity, status = f"directing {n} crew agent{'s' if n != 1 else ''}{where}", "running"
    elif not jobs:
        activity, status = "reading the plan and briefing the first crews", "running"
    elif not pending_waves and not finals:
        activity, status = "preparing the final review", "running"
    elif finals and stage_mark(finals[-1]) == "tick":
        activity, status = "writing the report", "running"
    else:
        activity, status = "deciding the next step", "running"

    model = None
    if gov_tokens:
        model = max(gov_tokens, key=lambda m: token_total(gov_tokens[m]))
    else:
        try:
            model = short_model(json.loads((HERE / "team.json").read_text()).get("governor_model")) or None
        except (OSError, ValueError):
            model = None
    cps = load_checkpoints(run)
    last = cps[-1] if cps else None
    totals = zero_tokens()
    for counts in (gov_tokens or {}).values():
        add_tokens(totals, counts)
    return {
        "status": status, "activity": activity, "model": model,
        "secs": int(((fin or {}).get("ts") or now) - (state["start"] or {}).get("ts", now)),
        "tokens": token_total(totals),
        "briefs": len(jobs),
        "fix_rounds": sum(v["round"] for v in views.values()) + max(0, len(finals) - 1),
        "checkpoints": len(cps),
        "last_checkpoint": dict(last, ago=int(now - last["ts"])) if last else None,
    }


def snapshot(root, now=None, run=None):
    """Everything both boards show, as plain data (for the current run, or the one given)."""
    now = now or time.time()
    run = run or current_run(root)
    if not run:
        return {"run": None, "repo": str(root)}
    state = load_state(run)
    start, fin, jobs = state["start"] or {}, state["finish"], state["jobs"]
    run_start = start.get("ts", now)
    run_end = (fin or {}).get("ts")
    views = {u["id"]: unit_view(u, jobs) for u in state["units"]}
    limits = dict({"max_fix_rounds": 3, "max_final_reviews": 2}, **(start.get("limits") or {}))

    # Tokens: every worker's transcript, plus the governor's own since the run began.
    models, exact = {}, True
    for j in jobs:
        per_model, ok = job_tokens(j)
        exact = exact and ok
        j["tokens"] = token_total({k: sum(v[k] for v in per_model.values()) for k, _ in TOKEN_FIELDS}) if per_model else 0
        # The model the agent actually ran on (from its transcript) when known, else what was asked for.
        planned = (max(per_model, key=lambda m: token_total(per_model[m])) if per_model
                   else short_model(j.get("resolved") or j.get("model")))
        j["seen"] = planned
        for m in per_model or {planned: zero_tokens()}:
            row = models.setdefault(m, {"model": m, "roles": set(), "agents": 0, "running": 0, "secs": 0,
                                        "tokens": zero_tokens()})
            if per_model:
                add_tokens(row["tokens"], per_model[m])
        row = models.setdefault(planned, {"model": planned, "roles": set(), "agents": 0, "running": 0, "secs": 0,
                                          "tokens": zero_tokens()})
        row["roles"].add(j["role"])
        row["agents"] += 1
        row["running"] += j["status"] == "running"
        row["secs"] += job_seconds(j, now)
    gov = transcript_tokens(state.get("gov_path"), since=run_start) if state.get("gov_path") else None
    for m, counts in (gov or {}).items():
        row = models.setdefault(m, {"model": m, "roles": set(), "agents": 0, "running": 0, "secs": 0,
                                    "tokens": zero_tokens()})
        row["roles"].add("governor")
        add_tokens(row["tokens"], counts)
    # An agent that hasn't replied yet is only known by its alias ("sonnet"). Don't give that its own
    # row when the same family's actual version is already listed; it moves there on its first reply.
    versioned = {model_family(m) for m in models if " " in m}
    models = {m: r for m, r in models.items()
              if token_total(r["tokens"]) or " " in m or m not in versioned}
    totals = zero_tokens()
    for row in models.values():
        add_tokens(totals, row["tokens"])
    grand = token_total(totals) or 1
    model_rows = []
    order = {"opus": 0, "sonnet": 1, "haiku": 2}
    for row in sorted(models.values(), key=lambda r: (order.get(model_family(r["model"]), 9), r["model"])):
        model_rows.append(dict(row, roles=sorted(row["roles"]), secs=int(row["secs"]),
                               total=token_total(row["tokens"]),
                               share=round(100 * token_total(row["tokens"]) / grand)))
    passed = {uid for uid, v in views.items() if v["status"] == "passed"}

    waves = []
    for w in sorted({u["wave"] for u in state["units"] if u.get("wave") is not None}):
        units = [u for u in state["units"] if u["wave"] == w]
        sts = [views[u["id"]]["status"] for u in units]
        if all(s == "passed" for s in sts):
            status = "done"
        elif all(s == "waiting" for s in sts):
            status = "waiting"
        elif any(s in ("failed", "blocked") for s in sts) and "running" not in sts:
            status = "needs fixes"
        else:
            status = "in progress"
        rows = []
        for u in units:
            v = views[u["id"]]
            missing = [d for d in u.get("deps", []) if d not in passed]
            unit_jobs = [j for j in jobs if in_unit(j, u["id"])]
            rows.append({
                "fix_rounds": v["round"], "max_fix_rounds": limits["max_fix_rounds"],
                "issues": v["issues"],
                "id": u["id"], "name": u["name"], "covers": u.get("covers", []),
                "tokens": sum(j.get("tokens", 0) for j in unit_jobs),
                "status": v["status"], "round": v["round"] + 1,
                "waiting_for": missing if v["status"] == "waiting" else [],
                "stages": [dict(stage_view(v["stages"][role], now), label=label) for role, label in ROLES],
            })
        waves.append({"wave": w, "status": status, "units": rows})

    finals = [j for j in jobs if is_final(j)]
    known = {u["id"] for u in state["units"]}

    def tally(js):
        counts = {}
        for j in js:
            m = j.get("seen") or short_model(j.get("resolved") or j.get("model"))
            counts[m] = counts.get(m, 0) + 1
        return dict(sorted(counts.items()))

    return {
        "run": start.get("run"), "repo": str(root), "title": start.get("title", "?"),
        "plan": start.get("plan", ""), "status": (fin or {}).get("status", "running"),
        "elapsed": int(((fin or {}).get("ts") or now) - start.get("ts", now)),
        "started_at": start.get("ts"), "ended_at": (fin or {}).get("ts"),
        "resumes": state.get("resumes", 0),
        "waves": waves,
        "governor": governor_view(state, views, finals, gov, now, run),
        "final": dict(stage_view(finals[-1], now), label="final", attempts=len(finals),
                      max_attempts=limits["max_final_reviews"],
                      issues=review_issues([j for j in finals if j["status"] == "done"])) if finals else None,
        "stray": sum(1 for j in jobs if not any(in_unit(j, k) for k in known) and j not in finals),
        "running": tally([j for j in jobs if j["status"] == "running"]),
        "finished": tally([j for j in jobs if j["status"] == "done"]),
        "stats": {
            "issues_open": sum(sum(v["issues"]["open"].values()) for v in views.values())
                           + (sum(review_issues([j for j in finals if j["status"] == "done"])["open"].values()) if finals else 0),
            "issues_found": sum(sum(v["issues"]["found"].values()) for v in views.values())
                            + (sum(review_issues([j for j in finals if j["status"] == "done"])["found"].values()) if finals else 0),
            "fix_rounds": sum(v["round"] for v in views.values()) + max(0, len(finals) - 1),
            "units_total": len(state["units"]),
            "units_passed": len(passed),
            "waves_total": len(waves),
            "wave_now": next((w["wave"] for w in waves if w["status"] != "done"), None),
            "final_passed": bool(finals) and stage_mark(finals[-1]) == "tick",
            "agents_running": sum(1 for j in jobs if j["status"] == "running"),
            "agents_finished": sum(1 for j in jobs if j["status"] == "done"),
            "tokens": dict(totals, total=token_total(totals)),
            "tokens_exact": exact,
            "plan": plan_usage(run_start, run_end),
        },
        "models": model_rows,
        "report": load_report(root, fin),
        "now": now,
    }


# ---------- terminal board ----------

def stage_cell(st, now, p):
    label = st["label"]
    if st["state"] == "none":
        return pad(p(f"{label} ·", "grey"), 28)
    model = st["model"]
    m = p(f"{model:<10}", MODEL_COLOUR.get(model, "bold"))
    sym = {"running": p(SPINNER[int(now * 4) % 4], "yellow", "bold"),
           "fail": p("✖", "red", "bold"), "pass": p("✔", "green"), "done": p("✔", "green")}[st["state"]]
    return pad(f"{label} {sym} {m} {p(fmt_dur(st['secs']), 'dim')}", 28)


def issue_text(issues, p):
    """e.g. '2 open (1 blocker, 1 major) · fixing' or '3 found'."""
    if not issues:
        return ""
    open_, found = issues["open"], sum(issues["found"].values())
    if open_:
        detail = ", ".join(f"{n} {s}" for s, n in open_.items())
        text = p(f"{sum(open_.values())} open ({detail})", "red", "bold")
        if issues.get("fixing"):
            text += p(" · fixing", "yellow")
        return text
    parts = []
    serious = issues["found"]["blocker"] + issues["found"]["major"]
    if serious:
        parts.append(f"{serious} blocker/major found, none open")
    if issues.get("notes"):
        parts.append(f"{issues['notes']} minor note{'s' if issues['notes'] != 1 else ''}")
    return p(" · ".join(parts), "dim") if parts else ""


def render(snap, p):
    now = snap["now"]
    status_col = {"running": "yellow", "done": "green"}.get(snap["status"], "red")
    lines = [p(" agent-team ▸ ", "bold") + p(snap["title"], "bold"),
             p(f" {snap['plan']} · run {snap['run']} · {fmt_dur(snap['elapsed'])} · ", "dim")
             + p(snap["status"], status_col, "bold")
             + (p(f" · resumed ×{snap['resumes']}", "yellow") if snap.get("resumes") else ""), ""]
    st = snap["stats"]
    plan = st.get("plan") or {}
    five, seven = plan.get("five_hour"), plan.get("seven_day")
    session = "n/a"
    if five:
        session = f"{five['now']:.0f}%" + (f" (+{five['delta']:.0f}% this run)" if five.get("delta") is not None else "")
    parts = [
        p("time ", "dim") + p(fmt_dur(snap["elapsed"]), "bold"),
        p("units ", "dim") + p(f"{st['units_passed']}/{st['units_total']} passed", "bold"),
        p("issues ", "dim") + p(f"{st['issues_open']} open", "red" if st["issues_open"] else "bold")
        + p(f" · {st['issues_found']} found · {st['fix_rounds']} fix round{'s' if st['fix_rounds'] != 1 else ''}", "dim"),
        p("agents ", "dim") + p(f"{st['agents_running']} running", "yellow" if st["agents_running"] else "bold")
        + p(f" · {st['agents_finished']} done", "dim"),
        p("tokens ", "dim") + p(fmt_tokens(st["tokens"]["total"]), "bold"),
        p("5h session ", "dim") + p(session, "bold"),
    ]
    if seven:
        parts.append(p("week ", "dim") + p(f"{seven['now']:.0f}%", "bold"))
    lines.insert(2, " " + p("  │  ", "grey").join(parts))
    for i, m in enumerate(snap["models"]):
        lines.insert(3 + i, f"   {pad(p(m['model'], 'bold'), 11)} {pad(fmt_tokens(m['total']) + ' tokens', 15)}"
                            + p(f"{m['share']}% of all tokens", "dim"))
    g = snap.get("governor")
    if g:
        col = {"running": "yellow", "done": "green"}.get(g["status"], "red")
        mark = SPINNER[int(now * 4) % 4] if g["status"] == "running" else ("✔" if g["status"] == "done" else "■")
        model = p(f" {g['model']}", MODEL_COLOUR.get(g["model"], "bold")) if g.get("model") else ""
        lines.append(f" {p('GOVERNOR', 'bold')}{p(' (Council)', 'dim')}  {p(mark + ' ' + g['activity'], col, 'bold')}{model}"
                     + p(f"  {g['briefs']} briefs · {g['fix_rounds']} fix rounds · {fmt_tokens(g['tokens'])} tokens", "dim"))
        if g.get("last_checkpoint"):
            c = g["last_checkpoint"]
            lines.append(p(f"   last checkpoint: {c['what']} {c['status']} · {fmt_dur(c['ago'])} ago"
                           + (f" · {c['note']}" if c.get("note") else ""), "grey"))
        lines.append("")
    badges = {"done": p("✔ done", "green"), "waiting": p("· waiting", "grey"),
              "needs fixes": p("✖ needs fixes", "red"), "in progress": p("● in progress", "yellow")}
    for w in snap["waves"]:
        crews = f"{len(w['units'])} crew{'s' if len(w['units']) != 1 else ''}"
        lines.append(f" {p('WAVE ' + str(w['wave']), 'bold')} {p('· ' + crews, 'dim')} {badges[w['status']]}")
        for u in w["units"]:
            name = u["name"] if len(u["name"]) <= 26 else u["name"][:25] + "…"
            head = f"   {pad(p(u['id'], 'bold'), 4)} {pad(name, 27)}"
            if u["status"] == "waiting":
                note = f"waiting for {', '.join(u['waiting_for'])}" if u["waiting_for"] else "queued"
                lines.append(head + p(note, "grey"))
                continue
            cells = " ".join(stage_cell(st, now, p) for st in u["stages"])
            extra = p(f" fix {u['fix_rounds']}/{u['max_fix_rounds']}", "yellow") if u["fix_rounds"] else ""
            it = issue_text(u["issues"], p)
            extra += ("  " + it) if it else ""
            lines.append(head + cells + extra)
        lines.append("")
    final = snap["final"]
    if final:
        count = f" attempt {final['attempts']}/{final['max_attempts']}" if final["attempts"] > 1 else ""
        it = issue_text(final["issues"], p)
        lines.append(f" {p('FINAL REVIEW', 'bold') + p(' (Council)', 'dim')}{count}  " + stage_cell(final, now, p) + (("  " + it) if it else ""))
    else:
        lines.append(f" {p('FINAL REVIEW', 'bold') + p(' (Council)', 'dim')} {p('· waiting', 'grey')}")
    if snap["stray"]:
        lines.append(p(f" {snap['stray']} agent(s) without a Unit: line in their brief", "grey"))

    def tally(counts):
        return ", ".join(p(f"{m} ×{n}", MODEL_COLOUR.get(m, "bold")) for m, n in counts.items()) or "none"

    if snap.get("report"):
        lines += ["", f" {p('REPORT', 'bold')} {snap['report']['path']}"]
    lines += ["", f" {p('now', 'bold')} {sum(snap['running'].values())} running: {tally(snap['running'])}    "
                  f"{p('finished', 'bold')} {sum(snap['finished'].values())}: {tally(snap['finished'])}"]
    return lines


def cmd_watch(once, color, repo):
    root = repo_root(repo or ".")
    p = Paint(color)
    out = sys.stdout
    if not once:
        out.write("\x1b[?25l")  # hide cursor
    try:
        while True:
            snap = snapshot(root)
            if snap["run"]:
                lines = render(snap, p)
            else:
                lines = [p(" agent-team", "bold"), f" No run yet in {root}.",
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


# ---------- web board ----------

def cmd_serve(repo, port, opened_by_claude=False, idle_exit=0):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    root = repo_root(repo or ".")
    page = (HERE / "board.html").read_bytes()
    last_seen = [time.time()]  # when a board page last asked for an update

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/state.json":
                if "viewer=1" in self.path:
                    last_seen[0] = time.time()
                body, ctype = json.dumps(snapshot(root)).encode(), "application/json"
            elif self.path.split("?")[0] in ("/", "/index.html"):
                body, ctype = page, "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = None
    for candidate in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            break
        except OSError:
            continue
    if not server:
        sys.exit(f"no free port between {port} and {port + 19}")
    port = server.server_address[1]
    rd = runs_dir(root)
    rd.mkdir(parents=True, exist_ok=True)
    (rd / ".gitignore").write_text("*\n")
    info_file = rd / "server.json"
    info_file.write_text(json.dumps({"pid": os.getpid(), "port": port, "repo": str(root),
                                     "opened_by_claude": opened_by_claude}) + "\n")
    print(f"Board: http://127.0.0.1:{port}  (watching {root}; Ctrl+C to stop)", flush=True)

    if idle_exit:
        import threading

        def reaper():
            """Stop only when no run is active and nobody has the board open."""
            started = time.time()
            while True:
                time.sleep(min(15, max(1, idle_exit / 2)))
                run = current_run(root)
                if run and not (run / "finished").exists():
                    continue
                since = (run / "finished").stat().st_mtime if run else started
                if time.time() - max(since, started, last_seen[0]) > idle_exit:
                    server.shutdown()
                    return

        threading.Thread(target=reaper, daemon=True).start()
    import signal

    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)  # clean up server.json when stopped with kill too
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if json.loads(info_file.read_text()).get("pid") == os.getpid():
                info_file.unlink()
        except Exception:
            pass


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "start" and [a for a in rest if not a.startswith("--")]:
        cmd_start([a for a in rest if not a.startswith("--")][0], fresh="--fresh" in rest)
    elif cmd == "refresh-report" and rest:
        run_id = rest[rest.index("--run") + 1] if "--run" in rest else None
        cmd_refresh_report([a for a in rest if not a.startswith("--") and a != run_id][0], run_id)
    elif cmd == "resume" and len(rest) == 1:
        cmd_resume(rest[0])
    elif cmd == "checkpoint" and len(rest) >= 2:
        cmd_checkpoint(rest[0], rest[1], " ".join(rest[2:]))
    elif cmd == "finish":
        status = rest[rest.index("--status") + 1] if "--status" in rest else "done"
        report = rest[rest.index("--report") + 1] if "--report" in rest else None
        cmd_finish(status, report)
    elif cmd == "serve":
        repo = rest[rest.index("--repo") + 1] if "--repo" in rest else None
        port = int(rest[rest.index("--port") + 1]) if "--port" in rest else DEFAULT_PORT
        idle = int(rest[rest.index("--idle-exit") + 1]) if "--idle-exit" in rest else 0
        cmd_serve(repo, port, "--opened-by-claude" in rest, idle)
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
