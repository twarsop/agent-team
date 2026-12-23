"""Tests for token counting, plan usage and the status line.
Run: python3 -m unittest discover tests

Uses a fake HOME, so nothing touches your real Claude Code settings.
"""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOARD = runpy.run_path(str(ROOT / "board" / "run_board.py"))


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def write_transcript(path, messages):
    """messages: (id, model, usage, ts). Each is written twice, as Claude Code does for multi-block replies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        for mid, model, usage, ts in messages:
            for _ in range(2):
                f.write(json.dumps({"type": "assistant", "timestamp": iso(ts),
                                    "message": {"id": mid, "model": model, "usage": usage}}) + "\n")
        f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")


U = {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 300, "cache_creation_input_tokens": 40}


class TokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_transcript_tokens_dedupes_and_filters(self):
        t = self.tmp / "t.jsonl"
        now = time.time()
        write_transcript(t, [("m1", "claude-opus-4-5", U, now - 100), ("m2", "claude-opus-4-5", U, now),
                             ("m3", "claude-sonnet-4-5", U, now), ("m4", "<synthetic>", U, now)])
        totals = BOARD["transcript_tokens"](str(t))
        self.assertEqual(totals["opus 4.5"], {"input": 20, "output": 40, "cache_write": 80, "cache_read": 600})
        self.assertEqual(totals["sonnet 4.5"]["output"], 20)
        self.assertNotIn("<synthe", "".join(totals))
        since = BOARD["transcript_tokens"](str(t), since=now - 50)
        self.assertEqual(since["opus 4.5"]["output"], 20)  # m1 was before the run
        # Incremental: new lines are picked up on the next read.
        write_transcript(t, [("m5", "claude-sonnet-4-5", U, now)])
        self.assertEqual(BOARD["transcript_tokens"](str(t))["sonnet 4.5"]["output"], 40)
        self.assertIsNone(BOARD["transcript_tokens"](str(self.tmp / "missing.jsonl")))

    def test_window_usage_across_reset(self):
        start = 1000.0
        s = lambda ts, pct, reset: {"ts": ts, "five": {"used_percentage": pct, "resets_at": reset}}
        samples = [s(900, 20, 5000), s(1100, 30, 5000), s(1200, 95, 5000), s(1300, 4, 9000), s(1400, 10, 9000)]
        w = BOARD["window_usage"](samples, "five", start, None)
        self.assertEqual(w["now"], 10)
        self.assertEqual(w["delta"], 85.0)  # 20 -> 95 (+75), then reset, 4 -> 10 (+10)
        self.assertEqual(BOARD["window_usage"](samples, "five", start, 1250)["delta"], 75.0)
        self.assertIsNone(BOARD["window_usage"]([], "five", start, None))


class StatusLineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.src = self.tmp / "src"
        shutil.copytree(ROOT, self.src, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.env = dict(os.environ, HOME=str(self.home), AGENT_TEAM_BOARD="none")
        self.settings = self.home / ".claude/settings.json"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args):
        r = subprocess.run([sys.executable, str(self.src / "bin/agent-team"), *args], env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def statusline(self, payload):
        script = self.home / ".agent-team/statusline.py"
        return subprocess.run([sys.executable, str(script)], input=json.dumps(payload), env=self.env,
                              capture_output=True, text=True).stdout

    def test_wraps_existing_status_line_and_restores_it(self):
        self.settings.parent.mkdir(parents=True)
        mine = {"type": "command", "command": "cat > /dev/null; echo my-status", "padding": 2}
        self.settings.write_text(json.dumps({"statusLine": mine, "theme": "dark"}))
        self.cli("install", "--global")
        data = json.loads(self.settings.read_text())
        self.assertIn("statusline.py", data["statusLine"]["command"])
        self.assertEqual(data["statusLine"]["padding"], 2)
        self.cli("install", "--global")  # re-install keeps the saved original
        payload = {"session_id": "s1", "cost": {"total_cost_usd": 0.5},
                   "rate_limits": {"five_hour": {"used_percentage": 12.5, "resets_at": 2000000000}}}
        self.assertEqual(self.statusline(payload).strip(), "my-status")
        self.statusline(payload)  # unchanged figures aren't recorded twice
        lines = (self.home / ".agent-team/usage.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["five"]["used_percentage"], 12.5)
        self.cli("uninstall", "--global")
        self.assertEqual(json.loads(self.settings.read_text()), {"statusLine": mine, "theme": "dark"})

    def test_no_previous_status_line(self):
        self.cli("install", "--global")
        self.assertEqual(self.statusline({"session_id": "s1"}), "")  # no run active: prints nothing
        self.cli("uninstall", "--global")
        self.assertFalse(self.settings.exists())

    def test_can_be_turned_off(self):
        cfg = self.home / ".agent-team/config.toml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("[board]\nstatusline = false\n")
        self.cli("install", "--global")
        self.assertNotIn("statusLine", json.loads(self.settings.read_text()))

    def test_board_reports_tokens_and_plan_usage(self):
        """End to end: hooks with real transcript paths, status line samples, then the snapshot."""
        self.cli("install", "--global")
        repo = self.tmp / "repo"
        (repo / ".agent-team/plans").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        plan = repo / ".agent-team/plans" / "2026-12-11-1030-password-reset.md"
        shutil.copy(ROOT / "planner/2026-12-11-1030-password-reset.md", plan)
        main = self.home / ".claude/projects/p/sess.jsonl"
        sub = self.home / ".claude/projects/p/sess/subagents"
        A = self.home / ".agent-team"
        status = {"session_id": "sess", "cost": {"total_cost_usd": 1.0},
                  "rate_limits": {"five_hour": {"used_percentage": 20, "resets_at": 2000000000}}}
        self.statusline(status)
        write_transcript(main, [("g0", "claude-opus-4-5", U, time.time() - 3600)])  # before the run
        time.sleep(0.05)
        subprocess.run([sys.executable, str(A / "run_board.py"), "start", str(plan)], cwd=repo, env=self.env,
                       check=True, capture_output=True)

        def hook(d):
            d.update(cwd=str(repo), transcript_path=str(main))
            subprocess.run([sys.executable, str(A / "run_hook.py")], input=json.dumps(d), text=True, env=self.env, check=True)

        write_transcript(main, [("g1", "claude-opus-4-5", U, time.time() + 1)])
        hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "t1", "agent_type": "governor",
              "tool_input": {"subagent_type": "implementer", "prompt": "Unit: U1\n", "description": "U1"}})
        hook({"hook_event_name": "SubagentStart", "agent_type": "implementer", "agent_id": "agent-x1"})
        write_transcript(sub / "agent-x1.jsonl", [("s1", "claude-sonnet-4-5", U, time.time()),
                                                  ("s2", "claude-sonnet-4-5", U, time.time())])
        snap = BOARD["snapshot"](BOARD["repo_root"](str(repo)))
        self.assertEqual(snap["waves"][0]["units"][0]["tokens"], 2 * 370)  # counted while still running
        self.assertEqual(snap["waves"][0]["units"][0]["stages"][0]["model"], "sonnet 4.5")  # not the "sonnet" alias
        # A second agent that hasn't replied yet doesn't add a stray "sonnet" row.
        hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "t2", "agent_type": "governor",
              "tool_input": {"subagent_type": "implementer", "prompt": "Unit: U2\n", "description": "U2"}})
        snap = BOARD["snapshot"](BOARD["repo_root"](str(repo)))
        self.assertEqual(sorted(m["model"] for m in snap["models"]), ["opus 4.5", "sonnet 4.5"])
        hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "t1", "agent_type": "governor",
              "tool_input": {"subagent_type": "implementer"},
              "tool_response": {"status": "completed", "agentId": "x1", "resolvedModel": "claude-sonnet-4-5",
                                "content": [{"type": "text", "text": "STATUS: DONE"}], "totalDurationMs": 1000}})
        status["rate_limits"]["five_hour"]["used_percentage"] = 26
        status["cost"]["total_cost_usd"] = 1.75
        self.statusline(status)

        env_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)  # the board reads plan usage from ~/.agent-team
        try:
            snap = BOARD["snapshot"](BOARD["repo_root"](str(repo)))
        finally:
            os.environ["HOME"] = env_home
        models = {m["model"]: m for m in snap["models"]}
        self.assertEqual(models["sonnet 4.5"]["total"], 740)
        self.assertEqual(models["opus 4.5"]["total"], 370)  # governor, only since the run started
        self.assertIn("governor", models["opus 4.5"]["roles"])
        self.assertEqual(snap["stats"]["tokens"]["total"], 1110)
        self.assertTrue(snap["stats"]["tokens_exact"])
        self.assertEqual(snap["stats"]["plan"]["five_hour"]["delta"], 6.0)
        self.assertEqual(snap["stats"]["plan"]["cost"], 0.75)


if __name__ == "__main__":
    unittest.main()
