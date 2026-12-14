"""Tests for resuming an interrupted run. Run: python3 -m unittest discover tests

Uses a fake HOME and a throwaway repo."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "planner" / "2026-12-11-1030-password-reset.md"


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.home.mkdir()
        src = self.tmp / "src"
        shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.env = dict(os.environ, HOME=str(self.home), AGENT_TEAM_BOARD="none")
        subprocess.run([sys.executable, str(src / "bin/agent-team"), "install", "--global"], env=self.env,
                       check=True, capture_output=True)
        self.repo = self.tmp / "repo"
        (self.repo / ".agent-team/plans").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.plan = self.repo / ".agent-team/plans" / EXAMPLE.name
        shutil.copy(EXAMPLE, self.plan)
        self.board = self.home / ".agent-team/run_board.py"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def rb(self, *args, ok=True):
        r = subprocess.run([sys.executable, str(self.board), *args], cwd=self.repo, env=self.env,
                           capture_output=True, text=True)
        if ok and r.returncode != 0:
            raise AssertionError(r.stdout + r.stderr)
        return r

    def hook(self, d):
        d.setdefault("cwd", str(self.repo))
        subprocess.run([sys.executable, str(self.home / ".agent-team/run_hook.py")], input=json.dumps(d),
                       text=True, env=self.env, check=True)

    def agent(self, tid, role, unit, text=None):
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                   "tool_input": {"subagent_type": role, "prompt": f"Unit: {unit}\n", "description": unit}})
        if text:
            self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": tid,
                       "tool_input": {"subagent_type": role},
                       "tool_response": {"status": "completed", "agentId": tid, "content": [{"type": "text", "text": text}]}})

    def interrupted_run(self):
        """A run that dies while U2's fix is being built."""
        self.rb("start", str(self.plan))
        for u in ("U1", "U2"):
            self.agent(f"{u}b", "implementer", u, "STATUS: DONE")
            self.agent(f"{u}t", "tester", u, "RESULT: PASS")
        self.agent("U1r", "unit-reviewer", "U1", "VERDICT: PASS")
        self.rb("checkpoint", "U1", "passed")
        self.rb("checkpoint", "U1", "merged")
        self.agent("U2r", "unit-reviewer", "U2",
                   "VERDICT: FAIL\nFINDINGS:\n- [major] src/rate.ts:14: emails not normalised; lower-case and trim them")
        self.rb("checkpoint", "U2", "fixing", "round 1: normalise emails")
        self.agent("U2b2", "implementer", "U2-fix1")  # still running when the run dies
        return (self.repo / ".agent-team/runs/current").read_text().strip()

    def test_resume_after_interruption(self):
        run = self.interrupted_run()
        journal = self.repo / ".agent-team/runs" / run / "journal"
        self.assertTrue((journal / "checkpoints.jsonl").exists())
        self.assertTrue(any(journal.glob("findings-*.md")))

        r = self.rb("start", str(self.plan), ok=False)  # the governor starts again after the crash
        self.assertEqual(r.returncode, 3)
        self.assertIn("didn't finish", r.stdout)

        out = self.rb("resume", str(self.plan)).stdout
        self.assertIn(f"Resuming run {run}", out)
        self.assertIn("U1 Reset token service (wave 1): checkpoint 'merged'", out)
        self.assertIn("U2 Rate limiter for reset requests (wave 1): checkpoint 'fixing': round 1: normalise emails", out)
        self.assertIn("[major] src/rate.ts:14: emails not normalised", out)
        self.assertIn("- implementer for U2-fix1", out)
        self.assertIn("U3 Reset endpoints (wave 2): not started.", out)
        self.assertEqual((self.repo / ".agent-team/runs/current").read_text().strip(), run)

        board = subprocess.run([sys.executable, str(self.board), "watch", "--once", "--no-color"], cwd=self.repo,
                               env=self.env, capture_output=True, text=True).stdout
        self.assertIn("running · resumed ×1", board)

        # Carry on, then finish: the journal is removed.
        self.agent("U2b3", "implementer", "U2-fix1", "STATUS: DONE")
        self.rb("finish", "--status", "done")
        self.assertFalse(journal.exists())
        self.assertEqual(self.rb("resume", str(self.plan), ok=False).returncode, 1)  # nothing to resume
        self.rb("start", str(self.plan))  # and a new run starts normally

    def test_runs_started_in_the_same_second_get_distinct_ids(self):
        self.rb("start", str(self.plan))
        first = (self.repo / ".agent-team/runs/current").read_text().strip()
        self.rb("finish")
        (self.repo / ".agent-team/runs" / (first + "-x")).mkdir()  # unrelated folder: ignored
        # Force a clash by pre-creating the next second's folders too.
        import datetime
        for s in range(0, 3):
            ts = (datetime.datetime.now() + datetime.timedelta(seconds=s)).strftime("%Y-%m-%d-%H%M%S")
            (self.repo / ".agent-team/runs" / ts).mkdir(exist_ok=True)
        self.rb("start", str(self.plan))
        second = (self.repo / ".agent-team/runs/current").read_text().strip()
        self.assertNotEqual(first, second)
        self.assertRegex(second, r"-\d{6}-\d+$")

    def test_stopped_run_keeps_journal_and_can_resume(self):
        run = self.interrupted_run()
        out = self.rb("finish", "--status", "stopped").stdout
        self.assertIn("can be resumed", out)
        self.assertTrue((self.repo / ".agent-team/runs" / run / "journal").exists())
        self.assertIn(f"Resuming run {run}", self.rb("resume", str(self.plan)).stdout)

    def test_start_fresh_sets_the_old_run_aside(self):
        old = self.interrupted_run()
        time.sleep(1.1)  # run ids are per second
        self.rb("start", str(self.plan), "--fresh")
        new = (self.repo / ".agent-team/runs/current").read_text().strip()
        self.assertNotEqual(new, old)
        self.assertEqual((self.repo / ".agent-team/runs" / old / "finished").read_text().strip(), "abandoned")


if __name__ == "__main__":
    unittest.main()
