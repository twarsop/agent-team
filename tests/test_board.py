"""Tests for the live run board: hook installation and a simulated run.
Run: python3 -m unittest discover tests

Uses a fake HOME and throwaway repos, so nothing touches your real settings.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin" / "agent-team"
EXAMPLE = ROOT / "planner" / "2026-12-11-1030-password-reset.md"


def runpy_board():
    import runpy
    return runpy.run_path(str(ROOT / "board" / "run_board.py"))


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.home.mkdir()
        # Copy the source without .git so the global install doesn't touch this repo's hooks.
        self.src = self.tmp / "src"
        shutil.copytree(ROOT, self.src, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        # Never open real browsers or tmux panes from tests.
        self.env = dict(os.environ, HOME=str(self.home), AGENT_TEAM_BOARD="none")
        self.env.pop("TMUX", None)
        self.repo = self.tmp / "repo"
        (self.repo / ".agent-team/plans").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.plan = self.repo / ".agent-team/plans" / EXAMPLE.name
        shutil.copy(EXAMPLE, self.plan)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args, cwd=None, ok=True):
        r = subprocess.run([sys.executable, str(self.src / "bin/agent-team"), *args],
                           cwd=cwd, env=self.env, capture_output=True, text=True)
        if ok and r.returncode != 0:
            raise AssertionError(r.stdout + r.stderr)
        return r

    def support(self, name):
        return self.home / ".agent-team" / name

    def hook(self, payload):
        payload.setdefault("cwd", str(self.repo))
        r = subprocess.run([sys.executable, str(self.support("run_hook.py"))], input=json.dumps(payload),
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")

    def agent(self, tid, role, unit, verdict=None, model="claude-sonnet-4-5"):
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                   "tool_input": {"subagent_type": role, "prompt": f"Unit: {unit}\nDo it", "description": unit}})
        if verdict:
            self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": tid,
                       "tool_input": {"subagent_type": role},
                       "tool_response": {"status": "completed", "agentId": tid, "resolvedModel": model,
                                         "content": [{"type": "text", "text": verdict}], "totalDurationMs": 61000}})

    def board(self):
        return self.cli("watch", "--once", "--no-color", cwd=self.repo).stdout

    def start(self, *extra):
        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "start", str(self.plan), *extra],
                           cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    # --- installation ---

    def test_hooks_merge_into_existing_settings(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        mine = {"model": "opus", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "lint.sh"}]}]}}
        settings.write_text(json.dumps(mine))
        self.cli("install", "--global")
        self.cli("install", "--global")  # re-install must not duplicate hooks
        data = json.loads(settings.read_text())
        self.assertEqual(data["model"], "opus")
        pre = data["hooks"]["PreToolUse"]
        self.assertEqual(pre[0]["matcher"], "Bash")
        self.assertEqual(sum("run_hook.py" in h["hooks"][0]["command"] for h in pre), 1)
        self.assertIn(str(self.support("run_hook.py")), pre[1]["hooks"][0]["command"])
        self.assertIn("SubagentStop", data["hooks"])
        team = json.loads(self.support("team.json").read_text())
        self.assertEqual(team["workers"]["final-reviewer"], "opus")
        self.assertEqual(team["governor"], "governor")
        self.assertIn("statusline.py", data["statusLine"]["command"])
        self.cli("uninstall", "--global")
        self.assertEqual(json.loads(settings.read_text()), mine)

    def test_repo_install_uses_project_dir(self):
        self.cli("install", str(self.repo))
        data = json.loads((self.repo / ".claude/settings.json").read_text())
        cmd = data["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
        self.assertIn("$CLAUDE_PROJECT_DIR/.agent-team/run_hook.py", cmd)
        self.cli("uninstall", str(self.repo))
        self.assertFalse((self.repo / ".claude/settings.json").exists())

    # --- a simulated run ---

    def test_simulated_run(self):
        self.cli("install", "--global")
        self.assertIn("No run yet", self.board())
        self.start()
        self.assertTrue((self.repo / ".agent-team/runs/.gitignore").exists())
        out = self.board()
        self.assertIn("Add password reset by email", out)
        self.assertIn("waiting for U1, U2", out)
        self.assertIn("GOVERNOR (Council)", out)
        self.assertIn("reading the plan and briefing the first crews", out)

        for u in ("U1", "U2"):
            self.agent(f"{u}-b", "implementer", u, "STATUS: DONE")
            self.agent(f"{u}-t", "tester", u, "RESULT: PASS")
        self.agent("U1-r", "unit-reviewer", "U1", "VERDICT: PASS")
        self.agent("U2-r", "unit-reviewer", "U2", "VERDICT: FAIL\nFINDINGS:\n- [blocker] a.py:1: x\n- [major] b.py:2: y\n- [minor] c.py:3: z")
        out = self.board()
        self.assertIn("review PASS sonnet", out)
        self.assertIn("review FAIL", out)
        self.assertIn("needs fixes", out)
        self.assertIn("2 open (1 blocker, 1 major)", out)
        self.assertIn("issues 2 open · 3 found · 0 fix rounds", out)
        self.assertIn("waiting for U2", out)

        self.agent("U2-b2", "implementer", "U2-fix1")  # still running
        out = self.board()
        self.assertIn("directing 1 crew agent in wave 1", out)
        self.assertIn("fix 1/3", out)
        self.assertIn("· fixing", out)
        self.assertIn("1 running", out)
        self.assertIn("in progress", out)

        # Unrelated agents and junk input are ignored without errors.
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "x",
                   "tool_input": {"subagent_type": "Explore", "prompt": "look around"}})
        r = subprocess.run([sys.executable, str(self.support("run_hook.py"))], input="{not json",
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)

        # A background agent finishes through SubagentStop.
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "bg",
                   "tool_input": {"subagent_type": "final-reviewer", "prompt": "Unit: FINAL\nReview", "description": "final"}})
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "bg",
                   "tool_input": {"subagent_type": "final-reviewer"},
                   "tool_response": {"status": "async_launched", "agentId": "abc", "resolvedModel": "claude-opus-4-5"}})
        self.hook({"hook_event_name": "SubagentStop", "agent_type": "final-reviewer", "agent_id": "agent-abc",
                   "last_assistant_message": "VERDICT: PASS"})
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "U2-b2",
                   "tool_input": {"subagent_type": "implementer"},
                   "tool_response": {"status": "completed", "agentId": "U2-b2", "resolvedModel": "claude-sonnet-4-5",
                                     "content": [{"type": "text", "text": "STATUS: DONE"}]}})
        self.agent("U2-t2", "tester", "U2-fix1", "RESULT: PASS")
        self.agent("U2-r2", "unit-reviewer", "U2-fix1", "VERDICT: PASS\n- [minor] c.py:3: z")
        out = self.board()
        self.assertIn("2 blocker/major found, none open · 1 minor note", out)
        self.assertIn("issues 0 open · 4 found · 1 fix round", out)
        self.assertIn("FINAL REVIEW", out)
        self.assertIn("final PASS opus", out)

        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "finish", "--status", "stopped"],
                           cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        events = next((self.repo / ".agent-team/runs").glob("*/events.jsonl"))
        before = events.read_text()
        self.agent("late", "tester", "U3", "RESULT: PASS")  # after finish: not recorded
        self.assertEqual(events.read_text(), before)
        out = self.board()
        self.assertIn("stopped", out)
        self.assertIn("stopped: decision needed", out)

    def test_web_board(self):
        import socket
        import urllib.request
        self.cli("install", "--global")
        self.start()
        self.agent("U1-b", "implementer", "U1", "STATUS: DONE")
        self.agent("U2-b", "implementer", "U2")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen([sys.executable, str(self.src / "bin/agent-team"), "watch", "--web",
                                 "--port", str(port), "--repo", str(self.repo)],
                                env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            line = proc.stdout.readline()
            self.assertIn("Board: http://127.0.0.1:", line)
            url = line.split()[1]
            snap = json.loads(urllib.request.urlopen(url + "/state.json", timeout=5).read())
            self.assertEqual(snap["title"], "Add password reset by email")
            units = {u["id"]: u for w in snap["waves"] for u in w["units"]}
            self.assertEqual(units["U1"]["stages"][0]["state"], "done")
            self.assertEqual(units["U2"]["stages"][0]["state"], "running")
            self.assertEqual(units["U3"]["waiting_for"], ["U1", "U2"])
            self.assertEqual(snap["running"], {"sonnet": 1})
            page = urllib.request.urlopen(url + "/", timeout=5).read().decode()
            self.assertIn("<!DOCTYPE html>", page)
            self.assertIn("state.json", page)
            with self.assertRaises(Exception):
                urllib.request.urlopen(url + "/../../etc/passwd", timeout=5)
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def fake_browser(self):
        log = self.tmp / "opened.txt"
        script = self.tmp / "fake-browser.sh"
        script.write_text(f'#!/bin/sh\necho "$1" >> "{log}"\n')
        script.chmod(0o755)
        return dict(self.env, AGENT_TEAM_BOARD="auto", BROWSER=f"{script} %s"), log

    def run_start(self, env, *extra):
        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "start", str(self.plan), *extra],
                           cwd=self.repo, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def stop_server(self):
        info = self.repo / ".agent-team/runs/server.json"
        if info.exists():
            os.kill(json.loads(info.read_text())["pid"], 15)
            import time
            for _ in range(50):
                if not info.exists():
                    break
                time.sleep(0.1)

    def wait_for(self, path):
        import time
        for _ in range(50):
            if path.exists() and path.read_text().strip():
                return path.read_text()
            time.sleep(0.1)
        return ""

    def test_board_opens_automatically_in_browser(self):
        import time
        import urllib.request
        self.cli("install", "--global")
        env, log = self.fake_browser()
        try:
            out = self.run_start(env)
            self.assertIn("Live board: opened in your browser at http://127.0.0.1:", out)
            url = self.wait_for(log).strip()
            self.assertTrue(url.startswith("http://127.0.0.1:"))
            snap = json.loads(urllib.request.urlopen(url + "/state.json", timeout=5).read())
            self.assertEqual(snap["title"], "Add password reset by email")
            # The next run reuses the open board instead of opening another tab.
            time.sleep(1.1)
            out = self.run_start(env, "--fresh")
            self.assertIn("has switched to this run", out)
            self.assertEqual(log.read_text().count("http"), 1)
        finally:
            self.stop_server()
        self.assertFalse((self.repo / ".agent-team/runs/server.json").exists())

    def test_board_already_opened_by_claude(self):
        self.cli("install", "--global")
        env, log = self.fake_browser()
        proc = subprocess.Popen([sys.executable, str(self.support("run_board.py")), "serve", "--repo", str(self.repo),
                                 "--port", "47870", "--opened-by-claude"], env=env, stdout=subprocess.PIPE, text=True)
        try:
            self.assertIn("Board:", proc.stdout.readline())
            out = self.run_start(env)
            self.assertIn("already open in the Browser pane", out)
            self.assertFalse(log.exists())
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_server_stops_after_run_finishes(self):
        import time
        self.cli("install", "--global")
        self.start()
        proc = subprocess.Popen([sys.executable, str(self.support("run_board.py")), "serve", "--repo", str(self.repo),
                                 "--port", "47880", "--idle-exit", "1"], env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            self.assertIn("Board:", proc.stdout.readline())
            time.sleep(2.5)
            self.assertIsNone(proc.poll())  # run still active: keeps serving
            subprocess.run([sys.executable, str(self.support("run_board.py")), "finish"], cwd=self.repo,
                           env=self.env, check=True, capture_output=True)
            proc.wait(timeout=10)  # stops by itself shortly after the run finishes
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        self.assertFalse((self.repo / ".agent-team/runs/server.json").exists())

    def test_server_stays_up_while_board_is_open(self):
        import time
        import urllib.request
        self.cli("install", "--global")
        self.start()
        proc = subprocess.Popen([sys.executable, str(self.support("run_board.py")), "serve", "--repo", str(self.repo),
                                 "--port", "47890", "--idle-exit", "2"], env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            url = proc.stdout.readline().split()[1]
            subprocess.run([sys.executable, str(self.support("run_board.py")), "finish"], cwd=self.repo,
                           env=self.env, check=True, capture_output=True)
            # An open board polls with viewer=1: the server keeps running well past the idle limit.
            for _ in range(12):
                urllib.request.urlopen(url + "/state.json?viewer=1", timeout=5).read()
                time.sleep(0.5)
            self.assertIsNone(proc.poll())
            # Other requests (like a new run checking for a server) don't count as an open board.
            urllib.request.urlopen(url + "/state.json", timeout=5).read()
            proc.wait(timeout=10)  # board closed: stops shortly after
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)

    def test_board_modes(self):
        self.cli("install", "--global")
        self.assertIn("Live board: off", self.run_start(self.env))
        cfg = self.repo / ".agent-team/config.toml"
        cfg.write_text('[settings]\nmax_parallel = 2\n\n[board]\nopen = "tmux"\n')
        import time
        time.sleep(1.1)
        out = self.run_start(dict(self.env, AGENT_TEAM_BOARD=""), "--fresh")
        self.assertIn("isn't running inside tmux", out)
        self.assertFalse((self.repo / ".agent-team/runs/server.json").exists())

    def test_finish_with_report(self):
        self.cli("install", "--global")
        self.start()
        self.agent("U1-b", "implementer", "U1", "STATUS: DONE")
        self.agent("U1-r", "unit-reviewer", "U1", "VERDICT: FAIL\n- [major] a.py:1: x")
        report = self.plan.with_name(self.plan.stem + "-report-2026-12-12-2006.md")
        report.write_text("# Report: Add password reset by email\n\n## Not done\nU1 still failing.\n")
        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "finish", "--status", "failed",
                            "--report", str(report)], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("run statistics added", r.stdout)
        text = report.read_text()
        self.assertTrue(text.startswith("# Report: Add password reset by email"))
        self.assertIn("## Run statistics", text)
        self.assertIn("| Status | failed |", text)
        self.assertIn("| Issues found | 1 (1 major) |", text)
        self.assertIn("| Issues still open | 1 |", text)
        self.assertIn("| Units passed | 0 of 3, in 2 waves |", text)
        for heading in ("### Overview", "### Units", "### Final review", "### Models", "### Plan usage"):
            self.assertIn(heading, text)
        self.assertIn("| U1 Reset token service | 1 | failed | 0 | 1 major | 1 major |", text)
        self.assertIn("| U3 Reset endpoints | 2 | not started |", text)
        self.assertIn("FAIL sonnet", text)
        # Refreshing the statistics replaces the section rather than adding a second one.
        board = runpy_board()
        again = board["with_run_stats"](text, board["snapshot"](board["repo_root"](str(self.repo))))
        self.assertEqual(again.count("## Run statistics"), 1)
        snap_now = board["snapshot"](board["repo_root"](str(self.repo)))
        self.assertIsInstance(snap_now["started_at"], float)
        self.assertIsInstance(snap_now["ended_at"], float)
        self.assertGreaterEqual(snap_now["ended_at"], snap_now["started_at"])
        self.assertIsInstance(snap_now["finished"], dict)  # per-model tally keeps its own key
        self.assertIn(f"REPORT .agent-team/plans/{report.name}", self.board())
        snap = json.loads(subprocess.run([sys.executable, "-c",
            "import json,sys; sys.path.insert(0, sys.argv[1]); import run_board as b; "
            "print(json.dumps(b.snapshot(b.repo_root(sys.argv[2]))['report']))",
            str(self.support("")), str(self.repo)], env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(snap["path"], f".agent-team/plans/{report.name}")
        self.assertIn("U1 still failing.", snap["markdown"])

    def test_finish_finds_the_report_itself(self):
        """If the governor closes the run without --report, the newest report for the plan is used."""
        self.cli("install", "--global")
        self.start()
        old = self.plan.with_name(self.plan.stem + "-report-2026-01-01-0900.md")
        old.write_text("# Report: an earlier run\n")
        os.utime(old, (0, 0))  # written before this run started
        new = self.plan.with_name(self.plan.stem + "-report-2026-12-12-2006.md")
        new.write_text("# Report: this run\n")
        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "finish"], cwd=self.repo,
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Found this run's report", r.stdout)
        self.assertIn("## Run statistics", new.read_text())
        self.assertNotIn("Run statistics", old.read_text())

    def test_new_run_abandons_unfinished_one(self):
        self.cli("install", "--global")
        self.start()
        first = (self.repo / ".agent-team/runs/current").read_text().strip()
        import time
        time.sleep(1.1)  # run ids are per second
        self.start("--fresh")
        self.assertTrue((self.repo / ".agent-team/runs" / first / "finished").exists())
        self.assertNotEqual((self.repo / ".agent-team/runs/current").read_text().strip(), first)


if __name__ == "__main__":
    unittest.main()
