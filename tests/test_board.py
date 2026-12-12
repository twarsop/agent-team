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


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.home.mkdir()
        # Copy the source without .git so the global install doesn't touch this repo's hooks.
        self.src = self.tmp / "src"
        shutil.copytree(ROOT, self.src, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.env = dict(os.environ, HOME=str(self.home))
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

    def start(self):
        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "start", str(self.plan)],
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
        self.assertEqual(json.loads(self.support("team.json").read_text())["final-reviewer"], "opus")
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

        for u in ("U1", "U2"):
            self.agent(f"{u}-b", "implementer", u, "STATUS: DONE")
            self.agent(f"{u}-t", "tester", u, "RESULT: PASS")
        self.agent("U1-r", "unit-reviewer", "U1", "VERDICT: PASS")
        self.agent("U2-r", "unit-reviewer", "U2", "VERDICT: FAIL\n- [major] x")
        out = self.board()
        self.assertIn("review PASS sonnet", out)
        self.assertIn("review FAIL", out)
        self.assertIn("needs fixes", out)
        self.assertIn("waiting for U2", out)

        self.agent("U2-b2", "implementer", "U2-fix1")  # still running
        out = self.board()
        self.assertIn("round 2", out)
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
        out = self.board()
        self.assertIn("FINAL REVIEW", out)
        self.assertIn("review PASS opus", out)

        r = subprocess.run([sys.executable, str(self.support("run_board.py")), "finish", "--status", "stopped"],
                           cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        events = next((self.repo / ".agent-team/runs").glob("*/events.jsonl"))
        before = events.read_text()
        self.agent("late", "tester", "U3", "RESULT: PASS")  # after finish: not recorded
        self.assertEqual(events.read_text(), before)
        self.assertIn("stopped", self.board())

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

    def test_new_run_abandons_unfinished_one(self):
        self.cli("install", "--global")
        self.start()
        first = (self.repo / ".agent-team/runs/current").read_text().strip()
        import time
        time.sleep(1.1)  # run ids are per second
        self.start()
        self.assertTrue((self.repo / ".agent-team/runs" / first / "finished").exists())
        self.assertNotEqual((self.repo / ".agent-team/runs/current").read_text().strip(), first)


if __name__ == "__main__":
    unittest.main()
