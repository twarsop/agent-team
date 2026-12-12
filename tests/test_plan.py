"""Tests for the plan validator and planner installation. Run: python3 -m unittest discover tests"""
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = runpy.run_path(str(ROOT / "planner/validate_plan.py"))
validate, write_diagram = MOD["validate"], MOD["write_diagram"]
EXAMPLE = (ROOT / "planner/2026-12-11-1030-password-reset.md").read_text()


def errors_for(text, ready=False):
    return validate(text, require_ready=ready)[0]


class ValidatorTests(unittest.TestCase):
    def test_example_is_valid_and_ready(self):
        errors, _, summary = validate(EXAMPLE, require_ready=True)
        self.assertEqual(errors, [])
        self.assertEqual(summary["units"], 3)
        self.assertEqual(summary["waves"], {1: ["U1", "U2"], 2: ["U3"]})

    def test_draft_fails_ready_check(self):
        text = EXAMPLE.replace("Status: ready", "Status: draft")
        self.assertEqual(errors_for(text), [])
        self.assertIn("Status is not 'ready'", errors_for(text, ready=True))

    def test_uncovered_and_unverified_criterion(self):
        text = EXAMPLE.replace("- AC-5: Reset", "- AC-6: Admins get an audit log entry\n- AC-5: Reset")
        errs = errors_for(text)
        self.assertIn("AC-6 isn't covered by any unit", errs)
        self.assertIn("AC-6 has no verification item tagged [AC-6]", errs)

    def test_same_wave_ownership_clash(self):
        text = EXAMPLE.replace("- Owns: `src/middleware/reset-rate-limit.ts`",
                               "- Owns: `src/services/`, `src/middleware/reset-rate-limit.ts`")
        self.assertTrue(any("both in wave 1" in e for e in errors_for(text)))

    def test_dependency_must_be_earlier_wave(self):
        text = EXAMPLE.replace("- Wave: 2", "- Wave: 1").replace(
            "- Owns: `src/routes/password-reset.ts`", "- Owns: `src/routes/password-reset.ts`")
        self.assertTrue(any("must be in an earlier wave" in e for e in errors_for(text)))

    def test_unit_needs_run_item(self):
        text = EXAMPLE.replace("  - run: `npm test -- reset-rate-limit` → all tests pass\n", "")
        self.assertIn("U2: needs at least one 'run' verification item", errors_for(text))

    def test_run_item_needs_command_and_expectation(self):
        text = EXAMPLE.replace("  - run: `npm run lint` → exits 0", "  - run: lint it")
        self.assertTrue(any("run item needs a `command`" in e for e in errors_for(text)))

    def test_tag_outside_unit_covers(self):
        text = EXAMPLE.replace("  - check: [AC-5] emails are normalised", "  - check: [AC-1] emails are normalised")
        self.assertIn("U2: verify item tags AC-1, which this unit doesn't Cover", errors_for(text))

    def test_diagram_matches_units(self):
        _, _, s = validate(EXAMPLE)
        self.assertIn("U1 --> U3", s["diagram"])
        self.assertIn('subgraph W2["Wave 2"]', s["diagram"])
        renamed = EXAMPLE.replace("### U2: Rate limiter for reset requests", "### U2: Rate limiter")
        self.assertTrue(any("Execution diagram is out of date" in e for e in errors_for(renamed)))

    def test_write_diagram_inserts_and_is_idempotent(self):
        start = EXAMPLE.index("## Execution diagram")
        end = EXAMPLE.index("## Units")
        bare = EXAMPLE[:start] + EXAMPLE[end:]
        self.assertEqual(errors_for(bare), [])  # optional while drafting
        self.assertTrue(any("missing section '## Execution diagram'" in e for e in errors_for(bare, ready=True)))
        once = write_diagram(bare, validate(bare)[2]["diagram"])
        self.assertLess(once.index("## Execution diagram"), once.index("## Units"))
        self.assertEqual(errors_for(once, ready=True), [])
        self.assertEqual(write_diagram(once, validate(once)[2]["diagram"]), once)

    def test_diagram_escapes_labels_and_keeps_wave_order(self):
        text = EXAMPLE.replace("### U2: Rate limiter for reset requests", '### U2: "Rate" <limiter>')
        d = validate(text)[2]["diagram"]
        self.assertIn("#quot;Rate#quot; #lt;limiter#gt;", d)
        no_deps = EXAMPLE.replace("- Depends on: U1, U2", "- Depends on: none")
        self.assertIn("W1 ~~~ W2", validate(no_deps)[2]["diagram"])

    def test_verification_approach_required(self):
        start = EXAMPLE.index("## Verification approach")
        end = EXAMPLE.index("## Units")
        self.assertIn("missing section '## Verification approach'", errors_for(EXAMPLE[:start] + EXAMPLE[end:]))
        empty = EXAMPLE[:start] + "## Verification approach\n\n" + EXAMPLE[end:]
        self.assertIn("Verification approach has no '- topic: decision' lines", errors_for(empty))

    def test_missing_fields_and_sections(self):
        text = EXAMPLE.replace("- Brief: Add middleware", "- Notes: Add middleware")
        self.assertIn("U2: missing '- Brief:'", errors_for(text))
        self.assertIn("missing section '## Final verification'",
                      errors_for(EXAMPLE.replace("## Final verification", "## Wrap up")))

    def test_cli_exit_codes(self):
        cli = [sys.executable, str(ROOT / "bin/agent-team"), "validate-plan"]
        ok = subprocess.run(cli + [str(ROOT / "planner/2026-12-11-1030-password-reset.md"), "--ready"], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertNotIn("file name", ok.stdout)
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(EXAMPLE.replace("Format: agent-team-plan/1", ""))
        bad = subprocess.run(cli + [f.name], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("doesn't follow YYYY-MM-DD-HHMM-<slug>.md", bad.stdout)
        Path(f.name).unlink()


class PlannerInstallTests(unittest.TestCase):
    def test_skills_and_validator_installed(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            r = subprocess.run([sys.executable, str(ROOT / "bin/agent-team"), "install", d],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            skills = ["agent-team-plan", "agent-team-run", "plan-assemble", "plan-decompose", "plan-recon", "plan-scope", "plan-verify"]
            base = repo / ".claude/skills"
            self.assertEqual(sorted(p.name for p in base.iterdir()), skills)
            skill = (base / "plan-verify/SKILL.md").read_text()
            self.assertTrue(skill.startswith("---\nname: plan-verify\n"))
            installed = repo / ".agent-team/validate_plan.py"
            check = subprocess.run([sys.executable, str(installed), str(repo / ".agent-team/example-plan.md"), "--ready"],
                                   capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stdout)
            self.assertIn("Get a valid plan", (repo / ".claude/agents/governor.md").read_text())


if __name__ == "__main__":
    unittest.main()
