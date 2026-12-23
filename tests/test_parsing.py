"""Tests for reading verdicts and units, and for repairing a run from transcripts.
Run: python3 -m unittest discover tests"""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
P = runpy.run_path(str(ROOT / "board" / "parsing.py"))
EXAMPLE = ROOT / "planner" / "2026-12-11-1030-password-reset.md"


class ParserTests(unittest.TestCase):
    def test_verdicts(self):
        cases = {
            "VERDICT: PASS": "PASS",
            "**VERDICT:** PASS\n\nFINDINGS: none": "PASS",
            "VERDICT: **PASS**": "PASS",
            "## Verdict: PASSED": "PASS",
            "- Verdict — FAIL\n- [major] a.py:1: x": "FAIL",
            "Summary first.\n\nFinal verdict: pass": "PASS",
            "RESULT: FAIL": "FAIL",
            "**PASS**\n\nAll criteria met.": "PASS",
            "STATUS: DONE": "DONE",
            "Status - blocked": "BLOCKED",
            "The verdict is that it mostly works.": None,
            "": None,
        }
        for text, expected in cases.items():
            self.assertEqual(P["parse_verdict"](text), expected, text)

    def test_units(self):
        cases = {
            "Unit: U3\nBuild it": ["U3"],
            "**Unit:** U3-fix1\n": ["U3-fix1"],
            "Units: U2, U3 and U4\n": ["U2", "U3", "U4"],
            "# Unit - u5\n": ["U5"],
            "Unit: FINAL\n": ["FINAL"],
            "Unit tests: run them all\nWork on U3 later": [],
        }
        for text, expected in cases.items():
            self.assertEqual(P["parse_units"](text), expected, text)
        self.assertEqual(P["parse_units"]("no unit line", "U2 tester"), ["U2"])


class ModelNameTests(unittest.TestCase):
    def test_model_names_keep_their_version(self):
        board = runpy.run_path(str(ROOT / "board" / "run_board.py"), run_name="not_main")
        cases = {"claude-opus-5-6": "opus 5.6", "claude-opus-5-5": "opus 5.5",
                 "claude-sonnet-4-5-20250929": "sonnet 4.5", "claude-3-5-haiku-20241022": "haiku 3.5",
                 "claude-opus-5-6[1m]": "opus 5.6", "opus": "opus", "": "?"}
        for name, expected in cases.items():
            self.assertEqual(board["short_model"](name), expected, name)


class BoardTests(unittest.TestCase):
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
        self.A = self.home / ".agent-team"
        self.main = self.home / ".claude/projects/p/sess.jsonl"
        self.sub = self.home / ".claude/projects/p/sess/subagents"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def hook(self, d):
        d.setdefault("cwd", str(self.repo))
        d.setdefault("transcript_path", str(self.main))
        subprocess.run([sys.executable, str(self.A / "run_hook.py")], input=json.dumps(d), text=True,
                       env=self.env, check=True)

    def agent(self, tid, role, brief, reply):
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                   "tool_input": {"subagent_type": role, "prompt": brief, "description": role}})
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": tid,
                   "tool_input": {"subagent_type": role},
                   "tool_response": {"status": "completed", "agentId": tid,
                                     "content": [{"type": "text", "text": reply}]}})

    def snapshot(self):
        out = subprocess.run([sys.executable, "-c",
                              "import json,sys; sys.path.insert(0, sys.argv[1]); import run_board as b; "
                              "print(json.dumps(b.snapshot(b.repo_root(sys.argv[2]))))", str(self.A), str(self.repo)],
                             env=self.env, capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def statuses(self, snap):
        return {u["id"]: u["status"] for w in snap["waves"] for u in w["units"]}

    def test_formatting_variations_still_pass_units(self):
        subprocess.run([sys.executable, str(self.A / "run_board.py"), "start", str(self.plan)], cwd=self.repo,
                       env=self.env, check=True, capture_output=True)
        # U1: bold verdict. U2 and U3 share one review that names both units.
        self.agent("b1", "implementer", "**Unit:** U1\nBuild", "**STATUS:** DONE")
        self.agent("t1", "tester", "Unit: U1\nTest", "**RESULT:** PASS")
        self.agent("r1", "unit-reviewer", "Unit: U1\nReview", "**VERDICT:** PASS\n\nAll good.")
        self.agent("b2", "implementer", "Unit: U2\nBuild", "STATUS: DONE")
        self.agent("b3", "implementer", "Unit: U3\nBuild", "STATUS: DONE")
        self.agent("t23", "tester", "Units: U2, U3\nTest both", "Result - pass")
        self.agent("r23", "unit-reviewer", "Units: U2, U3\nReview both", "Verdict — PASSED")
        self.assertEqual(self.statuses(self.snapshot()), {"U1": "passed", "U2": "passed", "U3": "passed"})

    def test_unit_passes_when_every_stage_is_ticked(self):
        """The screenshot case: a unit reviewer whose reply has no verdict line at all still
        gets a tick, and a unit with build, test and review all ticked passes; a cross fails it."""
        subprocess.run([sys.executable, str(self.A / "run_board.py"), "start", str(self.plan)], cwd=self.repo,
                       env=self.env, check=True, capture_output=True)
        self.agent("b1", "implementer", "Unit: U1\nBuild", "Done, the fixture is captured.")
        self.agent("t1", "tester", "Unit: U1\nTest", "Tests run.")
        self.agent("r1", "unit-reviewer", "Unit: U1\nReview", "Looks good to me, nothing to flag.")
        self.agent("b2", "implementer", "Unit: U2\nBuild", "STATUS: DONE")
        self.agent("t2", "tester", "Unit: U2\nTest", "RESULT: FAIL")
        self.agent("r2", "unit-reviewer", "Unit: U2\nReview", "VERDICT: PASS")
        snap = self.snapshot()
        units = {u["id"]: u for w in snap["waves"] for u in w["units"]}
        self.assertEqual([s["state"] for s in units["U1"]["stages"]], ["pass", "pass", "pass"])
        self.assertEqual(units["U1"]["status"], "passed")
        self.assertEqual([s["state"] for s in units["U2"]["stages"]], ["pass", "fail", "pass"])
        self.assertEqual(units["U2"]["status"], "failed")
        self.assertEqual(snap["waves"][0]["status"], "needs fixes")
        self.agent("b2b", "implementer", "Unit: U2\nFix", "STATUS: DONE")
        self.agent("t2b", "tester", "Unit: U2\nTest", "RESULT: PASS")
        self.agent("r2b", "unit-reviewer", "Unit: U2\nReview", "VERDICT: PASS")
        snap = self.snapshot()
        self.assertEqual(self.statuses(snap)["U2"], "passed")
        self.assertEqual(snap["waves"][0]["status"], "done")

    def test_repairs_old_records_from_transcripts(self):
        """A run recorded before the parser fix: no verdict and no unit in the events,
        but the agent's transcript has both."""
        subprocess.run([sys.executable, str(self.A / "run_board.py"), "start", str(self.plan)], cwd=self.repo,
                       env=self.env, check=True, capture_output=True)
        run = self.repo / ".agent-team/runs" / (self.repo / ".agent-team/runs/current").read_text().strip()
        self.sub.mkdir(parents=True)
        events = []
        for tid, role, brief, reply in (("x1", "implementer", "Unit: U1\nBuild", "STATUS: DONE"),
                                        ("x3", "tester", "Unit: U1\nTest", "All tests pass."),
                                        ("x2", "unit-reviewer", "**Unit:** U1\nReview", "**VERDICT:** PASS")):
            path = self.sub / f"agent-{tid}.jsonl"
            path.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": brief}}) + "\n"
                            + json.dumps({"type": "assistant", "message": {"id": tid, "model": "claude-sonnet-4-5",
                                          "content": [{"type": "text", "text": reply}],
                                          "usage": {"input_tokens": 1, "output_tokens": 1}}}) + "\n")
            events += [{"e": "agent_start", "id": tid, "role": role, "unit": None, "model": "sonnet", "ts": 1e9},
                       {"e": "agent_end", "id": tid, "agent": tid, "verdict": None, "path": str(path), "ts": 1e9 + 1}]
        with open(run / "events.jsonl", "a") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events))
        snap = self.snapshot()
        self.assertEqual(self.statuses(snap)["U1"], "passed")
        self.assertEqual(snap["stats"]["units_passed"], 1)

        report = self.plan.with_name(self.plan.stem + "-report-2026-12-18-1200.md")
        report.write_text("# Report\n\n## Run statistics\n\n| Units passed | 0 of 3 |\n")
        r = subprocess.run([sys.executable, str(self.A / "run_board.py"), "refresh-report", str(report)],
                           cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 of 3 units passed", r.stdout)
        text = report.read_text()
        self.assertEqual(text.count("## Run statistics"), 1)
        self.assertIn("| Units passed | 1 of 3, in 2 waves |", text)


if __name__ == "__main__":
    unittest.main()
